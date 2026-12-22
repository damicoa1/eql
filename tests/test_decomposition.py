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
import decomposition
import eql
import proof
import research


def branch(goal, *children):
    return {
        "goal": goal,
        "rule": "and" if children else "search",
        "arity": 0,
        "children": list(children),
    }


def message(tree):
    return json.dumps({"severity": "information", "data": json.dumps(tree)})


class GraphTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "book.sqlite"
        self.enterContext(patch.object(decomposition.prior_art, "progress"))
        self.enterContext(patch.object(proof, "installation", return_value=self.root))
        self.tree = branch("A ∧ (B ∧ A)", branch("A"), branch("B ∧ A", branch("B"), branch("A")))
        self.planner = self.enterContext(
            patch.object(proof, "run_tool", return_value=message(self.tree))
        )
        self.check = self.enterContext(patch.object(proof, "check", side_effect=self.fake_check))
        self.rejected = set()
        self.cli(
            "init", "--question", "test", "--scope", "test", "--success", "proof", "--budget", 1
        )
        self.cli("propose", self.tree["goal"], "--approach", "split")

    def fake_check(self, root, source, expect, effect):
        name, statement, _ = proof.parse(source)
        self.assertEqual(statement, proof.target(expect, effect))
        result = {
            "expect": expect,
            "effect": effect,
            "theorem": name,
            "statement": statement,
            "sha256": hashlib.sha256(source.encode()).hexdigest(),
        }
        if statement in self.rejected:
            return dict(result, status="rejected", diagnostic="no progress")
        return dict(result, status="verified", nanoda="accepted", axioms=[])

    def cli(self, *args):
        parsed = eql.arguments().parse_args([str(self.db), *map(str, args)])
        result = eql.run(parsed)
        return json.loads(result) if "--json" in args else result

    def split(self, *args):
        return self.cli("decompose", *args, "--json")

    def test_shared_leaf_pause_resume_and_export(self):
        first = self.split(self.tree["goal"], "--hypothesis", 1, "--plan-only")
        self.assertEqual([n["depends"] for n in first["nodes"]], [[], [], [2, 1], [1, 3]])
        self.check.assert_not_called()
        self.assertEqual(self.split("--status", 1), first)
        part = self.split("--resume", 1, "--steps", 3)
        self.assertEqual(part["nodes"][-1]["state"], "ready")
        self.assertIn("0 of 1", self.cli("report"))
        done = self.split("--resume", 1)
        self.assertEqual(done["state"], "verified")
        self.assertEqual(done["nodes"][-1]["evidence"], 1)
        self.assertEqual(done, self.split("--resume", 1))
        self.assertEqual(self.check.call_count, 4)
        self.assertEqual(self.planner.call_count, 1)
        self.assertIn("1 of 1", self.cli("report"))
        self.cli("export", self.root / "out")
        saved = json.loads((self.root / "out/D1.json").read_text())
        self.assertEqual(saved["nodes"], done["nodes"])
        source = (self.root / "out/V4/Proof.lean").read_text()
        self.assertEqual(source.count("have part1 :"), 1)
        self.assertIn("exact And.intro part2 part1", source)
        self.assertIn("exact And.intro part1 part3", source)

    def test_exhaustion_blocks_only_dependents(self):
        self.rejected.add("A")
        run = self.split(self.tree["goal"], "--attempts", 1, "--hypothesis", 1)
        self.assertEqual(
            [n["state"] for n in run["nodes"]], ["exhausted", "verified", "blocked", "blocked"]
        )
        self.assertEqual(self.check.call_count, 2)
        self.assertEqual(run, self.split("--resume", 1))
        self.assertIn("0 of 1", self.cli("report"))

    def test_rejected_assembly_never_becomes_evidence(self):
        self.rejected.add(self.tree["goal"])
        data = self.split(self.tree["goal"], "--hypothesis", 1)
        self.assertEqual(data["state"], "rejected")
        self.assertIn("0 of 1", self.cli("report"))
        self.assertIn("H1 · untested", self.cli("report"))

    def test_shared_model_cap_and_settings(self):
        with patch.object(research, "installed", return_value={"local": "digest"}):
            self.split(self.tree["goal"], "--model", "local", "--model-calls", 3, "--plan-only")
        self.assertEqual(
            [self.cli("prove", "--status", i, "--json")["config"]["calls"] for i in [1, 2]], [2, 1]
        )
        with self.assertRaisesRegex(ValueError, "overridden"):
            self.split("--resume", 1, "--attempts", 6)
        with campaign.exclusive(self.db), self.assertRaisesRegex(ValueError, "active"):
            self.split("--resume", 1)
        with self.assertRaisesRegex(ValueError, "model calls"):
            self.split(self.tree["goal"], "--model", "local", "--attempts", 2, "--model-calls", 3)

    def test_tampered_dependency(self):
        self.split(self.tree["goal"], "--steps", 2)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE verification SET source='changed' WHERE id=1")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.split("--resume", 1)
        self.assertEqual(self.check.call_count, 2)

    def test_cycle_rejected(self):
        data = self.split(self.tree["goal"], "--plan-only")
        data["nodes"][-1]["depends"] = [4, 1]
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE decomposition SET nodes=?", (json.dumps(data["nodes"]),))
        with self.assertRaisesRegex(ValueError, "dependencies"):
            self.split("--resume", 1)
        self.check.assert_not_called()

    def test_single_goal_and_repair_target(self):
        self.planner.return_value = message(branch("False"))
        self.rejected.add("¬ (False)")
        self.cli(
            "verify", "--auto", "--expect", "False", "--effect", "challenges", "--hypothesis", 1
        )
        self.rejected.clear()
        data = self.split("--from-verification", 1)
        self.assertEqual(data["config"]["goal"], "¬ (False)")
        self.assertEqual(data["config"]["starting_verification"], 1)
        self.assertEqual(data["nodes"][0]["evidence"], 1)
        self.assertIn("formal · challenges", self.cli("report"))

    def test_commit_failure_preserves_children(self):
        self.split(self.tree["goal"], "--steps", 3, "--hypothesis", 1)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("""CREATE TRIGGER stop BEFORE UPDATE ON decomposition
                        BEGIN SELECT RAISE(ABORT,'failed write'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "failed write"):
            self.split("--resume", 1)
        self.assertIn("0 of 1", self.cli("report"))
        self.assertEqual(self.split("--status", 1)["nodes"][-1]["state"], "ready")
        self.assertNotIn("V4 · verified", self.cli("report"))


class LiveGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.tools = proof.installation()
        except ValueError as exc:
            raise unittest.SkipTest(str(exc)) from exc

    def test_elaborated_scopes(self):
        for goal, rules in [
            ("∀ m n : Nat, m ≤ n → (m ≤ n ∧ (m = n ↔ n = m))", ["iff", "and"]),
            ("∀ xs : List Nat, xs.reverse.reverse = xs", ["list"]),
            ("∀ n : Int, n ≤ n + 1", ["sign"]),
            ("¬ (True ∨ False)", ["not_or"]),
            ("∃ n : Nat, n = 1 ∧ n > 0", []),
        ]:
            with self.subTest(goal=goal):
                nodes = decomposition.plan(self.tools, goal)
                self.assertEqual([n["rule"] for n in nodes if n["depends"]], rules)
                self.assertEqual(nodes[-1]["goal"], goal)
                if "iff" in rules:
                    self.assertTrue(all("m ≤ n →" in n["goal"] for n in nodes))
        with self.assertRaises(ValueError):
            decomposition.plan(self.tools, "∀ n : Nat, n +")

    def test_live_induction_and_export_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "book.sqlite"
            goal = "∀ n : Nat, (n * n + n + 1) % 2 = 1"

            def call(*args):
                run = subprocess.run(
                    [sys.executable, SCRIPTS / "eql.py", *args],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    check=False,
                )
                self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
                return run.stdout

            first = json.loads(call("decompose", goal, "--database", db, "--steps", "1", "--json"))
            self.assertEqual(first["state"], "paused")
            done = json.loads(call(db, "decompose", "--resume", "1", "--json"))
            self.assertEqual(done["nodes"][0], first["nodes"][0])
            final = done["nodes"][-1]
            self.assertEqual((final["rule"], final["state"]), ("nat", "verified"))
            folder = Path(tmp) / "export"
            call(db, "export", folder)
            source = folder / f"V{final['verification']}" / "Proof.lean"
            self.assertIn("induction x with", source.read_text())
            self.assertIn(
                "verified",
                call("verify", source, "--expect", goal, "--database", Path(tmp) / "fresh.sqlite"),
            )
