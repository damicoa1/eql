import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / ".agents/skills/eql/scripts"
sys.path.insert(0, str(SCRIPTS))
import campaign
import conjectures
import eql
import lemmas
import proof
import research

GOAL = "∀ n : Nat, n + 5 ≤ 2 ^ n + 6"
NEXT = "∀ k : Nat, k + 2 ≤ 2 ^ k + 4"
BOUND = "∀ n : Nat, n ≤ 2 ^ n"


def answer(left="n", relation="≤", right="2 ^ n"):
    return {
        "done": True,
        "message": {"content": json.dumps({"left": left, "relation": relation, "right": right})},
    }


class StatementTests(unittest.TestCase):
    def test_restricted_statements(self):
        for invalid in [
            "n ≤ 3 := by sorry",
            "n = 1\n#eval 1",
            "n = v",
            "n = n --",
            "n = n; admit",
            "n = 9 ^ 9 ^ 9",
            "n = 1000000",
            "n = n.length",
            "n = n = n",
            "n = (((0)",
            "n = _",
            "",
            123,
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                conjectures.candidate(GOAL, invalid)
        self.assertEqual(conjectures.candidate(GOAL, "n ≤ 2 ^ n"), BOUND)
        self.assertEqual(conjectures.key(BOUND), conjectures.key("∀ (x : Nat), (2^x ≥ x)"))
        self.assertNotEqual(conjectures.key(BOUND), conjectures.key("∀ x : Int, x ≤ 2 ^ x"))

    def test_arithmetic_only_guides_proposals(self):
        samples = conjectures.observations("∀ n : Nat, n - 2 = 0")
        self.assertEqual([s["holds"] for s in samples], [True, True, True, False, False])
        self.assertEqual(conjectures.observations("∀ n : Nat, n / 3 = 1"), [])
        self.assertFalse(conjectures.observations("∀ n : Int, n - 2 = 0")[0]["holds"])
        self.assertEqual(
            next(conjectures.suggest("∀ n : Nat, (n*n+n+1) % 2 ≠ 0")), "(n*n+n+1) % 2 = 1"
        )

    def test_library_deduplication_and_damaged_import(self):
        rows = [{"statement": s} for s in (BOUND, "∀ x : Nat, 2 ^ x ≥ x", NEXT, "∀ n : Int, n < 2")]
        self.assertEqual(lemmas.ranked(NEXT, rows), rows[:1])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lemmas.json"
            for data in (
                dict(lemmas.pack(rows[:1]), sha256="bad"),
                lemmas.pack([{"statement": "∀ n : Nat, n = n := by sorry"}]),
                dict(lemmas.pack(rows[:1]), source="malicious"),
            ):
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    lemmas.external(path)


class NotebookTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.db = self.folder / "db.sqlite"
        self.enterContext(patch.object(lemmas.prior_art, "progress"))
        self.install = self.enterContext(
            patch.object(proof, "installation", return_value=self.folder)
        )
        self.tags = self.enterContext(
            patch.object(research, "installed", return_value={"local": "abc"})
        )
        self.api = self.enterContext(patch.object(research, "local_api", return_value=answer()))
        self.check = self.enterContext(patch.object(proof, "check", side_effect=self.fake))
        self.cli(
            "init",
            "--question",
            "private notebook",
            "--scope",
            "private scope",
            "--success",
            "proof",
            "--budget",
            1,
        )
        self.cli("propose", "private claim", "--approach", "test")

    def cli(self, *args):
        ns = eql.arguments().parse_args([str(self.db), *map(str, args)])
        result = eql.run(ns)
        return json.loads(result) if "--json" in args else result

    def learn(self, *args):
        return self.cli("learn", *args, "--json")

    def fake(self, root, source, expect, effect):
        name, statement, _ = proof.parse(source)
        self.assertEqual(statement, proof.target(expect, effect))
        result = {
            "theorem": name,
            "statement": statement,
            "expect": expect,
            "effect": effect,
            "sha256": hashlib.sha256(source.encode()).hexdigest(),
        }
        if (
            statement == "∀ n : Nat, n = n"
            or (name == "auxiliary" and "n + 7" not in statement)
            or f"have auxiliary : {BOUND} :=" in source
        ):
            return dict(result, status="verified", axioms=[], nanoda="passed")
        return dict(result, status="rejected", diagnostic="lean · line 4 · grind failed")

    def test_only_helpful_candidates_promoted_and_reused(self):
        self.api.side_effect = [answer("n + 7"), answer("n", "=", "n"), answer()]
        data = self.learn(GOAL, "--model", "local", "--hypothesis", 1)
        self.assertEqual(
            [a["status"] for a in data["attempts"]], ["rejected", "insufficient", "useful"]
        )
        self.assertEqual(data["result"]["evidence"], 1)
        entries = self.cli("lemmas", "--json")
        self.assertEqual([e["statement"] for e in entries], [BOUND])
        self.assertIn("K1", self.cli("lemmas", "--search", "2 ^"))
        self.assertIn("1 of 1", self.cli("report"))
        payload = self.api.call_args.args[2]["messages"][-1]["content"]
        self.assertNotIn("private", payload)
        self.assertIn("insufficient", payload)
        self.assertIn("left side", payload)
        self.install.reset_mock()
        self.assertEqual(self.learn("--resume", 1), data)
        self.install.assert_not_called()
        self.tags.reset_mock()
        reused = self.learn(NEXT, "--model", "local")
        self.assertEqual(reused["attempts"][0]["origin"], "library")
        self.assertEqual(reused["attempts"][0]["lemma"], 1)
        self.assertNotEqual(reused["attempts"][0]["verification"], entries[0]["verification"])
        self.tags.assert_not_called()
        self.assertEqual(self.api.call_count, 3)
        self.assertEqual(self.cli("lemmas", "--json"), entries)
        with self.assertRaisesRegex(ValueError, "budget"):
            self.learn(GOAL, "--hypothesis", 1)

    def test_timeout_is_not_a_failed_tactic(self):
        def timeout(*args):
            result = self.fake(*args)
            result["diagnostic"] = "lean exceeded 20 seconds"
            return result

        self.check.side_effect = timeout
        data = self.learn(GOAL, "--model", "local")
        self.assertEqual(data["state"], "inconclusive")
        self.api.assert_not_called()
        self.assertEqual(self.cli("lemmas", "--json"), [])

    def test_direct_success_never_awards_lemma(self):
        data = self.learn("∀ n : Nat, n = n", "--model", "local")
        self.assertEqual(data["state"], "verified")
        self.assertEqual(data["attempts"], [])
        self.assertEqual(self.cli("lemmas", "--json"), [])
        self.api.assert_not_called()

    def test_repair_inherits_target_and_link(self):
        self.cli("verify", "--auto", "--expect", GOAL, "--hypothesis", 1)
        result = self.learn("--from-verification", 1)
        self.assertEqual(result["config"]["expect"], GOAL)
        self.assertEqual(result["config"]["hypothesis"], 1)
        self.assertEqual(result["result"]["evidence"], 1)
        self.assertEqual(result["attempts"][0]["origin"], "offline")
        with self.assertRaisesRegex(ValueError, "inherits"):
            self.learn("--from-verification", 1, "--effect", "challenges")

    def test_rejections_pause_resume_and_limits(self):
        self.api.side_effect = [
            answer("n", "=", "n; sorry"),
            answer("2 ^ n + 6", "≥", "n + 5"),
            TimeoutError(),
        ]
        first = self.learn(GOAL, "--model", "local", "--steps", 1, "--attempts", 3)
        self.assertEqual(first["state"], "paused")
        self.assertEqual(first, self.learn("--status", 1))
        with self.assertRaisesRegex(ValueError, "overridden"):
            self.learn("--resume", 1, "--attempts", 4)
        self.tags.return_value = {"local": "changed"}
        with self.assertRaisesRegex(ValueError, "changed"):
            self.learn("--resume", 1)
        self.tags.return_value = {"local": "abc"}
        result = self.learn("--resume", 1)
        self.assertEqual(result["state"], "exhausted")
        self.assertEqual(self.check.call_count, 1)
        self.assertEqual(self.api.call_count, 3)
        self.assertEqual(self.cli("lemmas", "--json"), [])

    def test_interrupt_does_not_repeat_inference(self):
        self.api.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.learn(GOAL, "--model", "local", "--model-calls", 1)
        done = self.learn("--resume", 1)
        self.assertEqual(done["attempts"][0]["status"], "interrupted")
        self.assertEqual(done["attempts"][1]["origin"], "offline")
        self.assertEqual(self.api.call_count, 1)
        self.assertEqual(done["state"], "verified")

    def test_atomic_rollback_and_provenance(self):
        self.api.side_effect = [answer("n", "=", "n"), answer()]
        self.learn(GOAL, "--model", "local", "--steps", 1, "--hypothesis", 1)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("""CREATE TRIGGER abort_insert BEFORE INSERT ON lemma
                BEGIN SELECT RAISE(ABORT,'write failure'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "write failure"):
            self.learn("--resume", 1)
        self.assertEqual(self.cli("lemmas", "--json"), [])
        self.assertIn("0 of 1", self.cli("report"))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DROP TRIGGER abort_insert")
        saved = self.learn("--resume", 1)
        self.assertEqual(saved["state"], "verified")
        self.assertEqual(self.api.call_count, 2)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "UPDATE verification SET source='changed' WHERE id=?",
                (saved["result"]["verification"],),
            )
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.cli("lemmas")

    def test_scope_bounds_and_concurrent_coordinator(self):
        for args in [
            (GOAL, "--attempts", 11),
            (GOAL, "--model-calls", 1),
            (GOAL, "--model", "local", "--model-calls", 7),
            ("True",),
        ]:
            with self.assertRaises(ValueError):
                self.learn(*args)
        with campaign.exclusive(self.db), self.assertRaisesRegex(ValueError, "active"):
            self.learn(GOAL)
        self.check.assert_not_called()


class LiveLibraryTests(unittest.TestCase):
    def test_independent_lean_checks_and_transfer(self):
        try:
            proof.installation()
        except ValueError as error:
            self.skipTest(str(error))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)

            def run(*args):
                result = subprocess.run(
                    [sys.executable, SCRIPTS / "eql.py", *args],
                    text=True,
                    capture_output=True,
                    check=False,
                    timeout=120,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result.stdout

            original = path / "original.sqlite"
            data = json.loads(run("learn", GOAL, "--database", original, "--json"))
            self.assertEqual(data["baseline"]["status"], "rejected")
            self.assertEqual(data["attempts"][0]["statement"], BOUND)
            self.assertEqual(data["state"], "verified")
            run(original, "export", path / "report")
            self.assertTrue((path / "report/R1.json").is_file())
            library = path / "report/lemmas.json"
            later = path / "later.sqlite"
            second = json.loads(
                run(
                    "learn",
                    NEXT,
                    "--database",
                    later,
                    "--library",
                    library,
                    "--attempts",
                    "1",
                    "--json",
                )
            )
            self.assertEqual(second["attempts"][0]["origin"], "import")
            self.assertEqual(second["state"], "verified")
            for v in (second["attempts"][0]["verification"], second["result"]["verification"]):
                result = json.loads(run(later, "recheck", str(v), "--json"))
                self.assertEqual(result["status"], "verified")
                self.assertIn("no errors", result["nanoda"])
