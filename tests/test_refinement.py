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
import eql
import proof
import refinement
import research

GOAL = "∀ xs ys : List Nat, (xs ++ ys).length = ys.length + xs.length"


def answer(steps):
    return {"done": True, "message": {"content": json.dumps({"steps": steps})}}


class StrategyTests(unittest.TestCase):
    def test_tactic_language(self):
        for invalid in (
            [],
            ["rfl"] * 9,
            ["sorry"],
            ["native_decide"],
            ["exact sorryAx"],
            ["simp\n  admit"],
            ["rw [Nat.mul_comm] --"],
            ["intro h\n#eval 7"],
            ["simp [Nat.add_comm, run_tac]"],
            ["apply IO.println"],
            [None],
        ):
            with self.subTest(steps=invalid), self.assertRaises(ValueError):
                refinement.source("True", invalid)
        steps = ["intros", "rw [Nat.add_comm]", "simp [Nat.add_mul, Nat.mul_add]"]
        self.assertEqual(proof.parse(refinement.source(GOAL, steps))[1], GOAL)

    def test_feedback_repairs(self):
        for previous, diagnostic, expected in (
            (["simp"], "unsolved goals", ["simp", "omega"]),
            (["simp", "omega"], "No goals to be solved", ["simp"]),
            (["rfl"], "Expected the goal to be a binary relation", ["intros", "rfl"]),
        ):
            attempt = {"model_call": False}
            refinement.plan(
                {"goal": GOAL}, [{"steps": previous, "diagnostic": diagnostic}], attempt
            )
            self.assertEqual(attempt["steps"], expected)

    def test_full_budget_no_repeats(self):
        history = [{"steps": ["simp"]}]
        for _ in range(12):
            attempt = {"model_call": False}
            refinement.plan({"goal": "False"}, history, attempt)
            self.assertNotIn(attempt["steps"], [a["steps"] for a in history])
            refinement.validate(attempt["steps"])
            history.append(attempt)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "db.sqlite"
        self.enterContext(patch.object(refinement.prior_art, "progress"))
        self.tools = self.enterContext(patch.object(proof, "installation", return_value=self.root))
        self.model = self.enterContext(
            patch.object(research, "installed", return_value={"local": "hash"})
        )
        self.api = self.enterContext(
            patch.object(research, "local_api", return_value=answer(["grind"]))
        )
        self.check = self.enterContext(patch.object(proof, "check", side_effect=self.fake_check))
        self.cli(
            "init",
            "--question",
            "private question",
            "--scope",
            "lists",
            "--success",
            "Proof",
            "--budget",
            1,
        )
        self.cli("propose", "private hypothesis", "--approach", "induction")

    def cli(self, *args):
        parsed = eql.arguments().parse_args([str(self.db), *map(str, args)])
        result = eql.run(parsed)
        return json.loads(result) if "--json" in args else result

    def search(self, *args):
        return self.cli("prove", *args, "--json")

    @staticmethod
    def fake_check(root, source, expect, effect):
        name, statement, _ = proof.parse(source)
        result = {
            "theorem": name,
            "statement": statement,
            "expect": expect,
            "effect": effect,
            "sha256": hashlib.sha256(source.encode()).hexdigest(),
        }
        if source.endswith(":= by\n  grind\n"):
            return dict(result, status="verified", axioms=[], nanoda="passed")
        return dict(result, status="rejected", diagnostic="unsolved goals · residual")

    def test_model_repair_and_atomic_evidence(self):
        first = self.search(GOAL, "--model", "local", "--steps", 1, "--hypothesis", 1)
        self.assertEqual(first["state"], "paused")
        self.assertEqual(self.search("--status", 1), first)
        self.api.assert_not_called()
        result = self.search("--resume", 1)
        self.assertEqual(result["state"], "verified")
        self.assertEqual(result["attempts"][-1]["evidence"], 1)
        self.assertEqual(result["attempts"][-1]["origin"], "model")
        payload = self.api.call_args.args[2]["messages"][-1]["content"]
        self.assertIn("residual", payload)
        self.assertNotIn("private", payload)
        self.assertEqual(json.loads(payload)["target"], GOAL)
        self.tools.reset_mock()
        self.assertEqual(self.search("--resume", 1), result)
        self.tools.assert_not_called()
        self.assertEqual(self.api.call_count, 1)
        self.assertIn("1 of 1", self.cli("report"))
        with self.assertRaisesRegex(ValueError, "budget exhausted"):
            self.search(GOAL, "--hypothesis", 1)
        self.cli("export", self.root / "export")
        exported = json.loads((self.root / "export/P1.json").read_text())
        self.assertEqual(exported["attempts"], result["attempts"])
        self.assertTrue((self.root / "export/V2/Proof.lean").exists())

    def test_invalid_repeated_and_offline_fallbacks(self):
        self.api.side_effect = [answer(["sorry"]), answer(["simp"]), TimeoutError()]
        result = self.search(
            GOAL, "--model", "local", "--attempts", 5, "--model-calls", 3, "--hypothesis", 1
        )
        self.assertEqual(result["state"], "exhausted")
        self.assertEqual(self.api.call_count, 3)
        self.assertEqual(len(result["attempts"]), 5)
        self.assertTrue(all(a.get("feedback") for a in result["attempts"][1:4]))
        self.assertNotIn("sorry", str(self.check.call_args_list))
        self.assertEqual(self.search("--resume", 1), result)
        self.assertIn("0 of 1", self.cli("report"))

    def test_hard_stop_and_model_budget(self):
        self.api.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.search(GOAL, "--model", "local", "--model-calls", 1, "--attempts", 3)
        self.assertEqual(self.search("--status", 1)["state"], "interrupted")
        resumed = self.search("--resume", 1)
        self.assertEqual(resumed["attempts"][1]["status"], "interrupted")
        self.assertEqual(self.api.call_count, 1)
        self.assertEqual(len(resumed["attempts"]), 3)

    def test_settings_and_lock(self):
        for args in [
            (GOAL, "--attempts", 13),
            (GOAL, "--model-calls", 2),
            (GOAL, "--model", "local", "--attempts", 2, "--model-calls", 2),
        ]:
            with self.assertRaises(ValueError):
                self.search(*args)
        with campaign.exclusive(self.db), self.assertRaisesRegex(ValueError, "active"):
            self.search(GOAL)
        self.search(GOAL, "--steps", 1, "--model", "local")
        with self.assertRaisesRegex(ValueError, "overridden"):
            self.search("--resume", 1, "--attempts", 2)
        self.model.return_value = {"local": "different"}
        with self.assertRaisesRegex(ValueError, "changed"):
            self.search("--resume", 1)
        self.api.assert_not_called()

    def test_repair_inherits_pinned_negation(self):
        original = self.search(
            "False", "--effect", "challenges", "--hypothesis", 1, "--attempts", 1
        )
        self.assertEqual(original["state"], "exhausted")
        result = self.search("--from-verification", 1, "--model", "local", "--attempts", 1)
        self.assertEqual(result["config"]["goal"], "¬ (False)")
        self.assertEqual(result["config"]["hypothesis"], 1)
        self.assertEqual(result["state"], "verified")
        self.assertIn("formal · challenges", self.cli("report"))
        with self.assertRaisesRegex(ValueError, "rejected"):
            self.search("--from-verification", 2)
        with self.assertRaisesRegex(ValueError, "inherits"):
            self.search("--from-verification", 1, "--effect", "supports")

    def test_rollback_failed_checkpoint(self):
        self.search(GOAL, "--steps", 1, "--hypothesis", 1, "--model", "local")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("""CREATE TRIGGER reject_success BEFORE UPDATE ON proof_search
                WHEN NEW.attempts LIKE '%verified%' BEGIN SELECT RAISE(ABORT,'write failed'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "write failed"):
            self.search("--resume", 1)
        self.assertIn("0 of 1", self.cli("report"))
        self.assertNotIn("V2 · verified", self.cli("report"))


class LiveSearchTests(unittest.TestCase):
    def test_real_cli_resume_and_exhaustion(self):
        try:
            proof.installation()
        except ValueError as exc:
            self.skipTest(str(exc))
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "test.sqlite"

            def run(*args, code=0):
                process = subprocess.run(
                    [sys.executable, SCRIPTS / "eql.py", *args, "--json"],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=100,
                )
                self.assertEqual(process.returncode, code, process.stderr)
                return json.loads(process.stdout)

            first = run("prove", GOAL, "--steps", "1", "--database", db)
            self.assertEqual(first["state"], "paused")
            second = run(db, "prove", "--resume", "1")
            self.assertEqual(second["state"], "verified")
            self.assertEqual(second["attempts"][1]["steps"], ["simp", "omega"])
            self.assertIn("no errors", second["attempts"][1]["nanoda"])
            self.assertEqual(run(db, "recheck", "2")["status"], "verified")
            unresolved = run(db, "prove", "False", "--attempts", "2", code=1)
            self.assertEqual(unresolved["state"], "exhausted")
