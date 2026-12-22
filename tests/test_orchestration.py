import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / ".agents/skills/eql/scripts"
sys.path.insert(0, str(SCRIPTS))
import assessment
import campaign
import eql
import orchestration
import papers
import proof
import research

GOAL = "∀ n : Nat, n ≤ 2"
PARITY = "Is n² + n + 1 odd for every natural number n?"


def checked(root, source, expect, effect):
    theorem, statement, _ = proof.parse(source)
    return {
        "theorem": theorem,
        "statement": statement,
        "expect": expect,
        "effect": effect,
        "sha256": hashlib.sha256(source.encode()).hexdigest(),
        "status": "verified",
        "axioms": [],
        "nanoda": "passed",
    }


def translation(body):
    return {"done": True, "message": {"content": json.dumps({"domain": "Nat", "comparison": body})}}


class ResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "notebook.sqlite"
        self.enterContext(patch.dict(os.environ, {"EQL_MODEL": ""}))
        self.enterContext(patch.object(campaign.prior_art, "progress"))
        self.lookup = self.enterContext(
            patch.object(papers, "collect", side_effect=AssertionError("unexpected public query"))
        )
        self.api = self.enterContext(
            patch.object(research, "local_api", return_value=translation("n ≤ 2"))
        )
        self.installed = self.enterContext(
            patch.object(research, "installed", return_value={"local": "hash"})
        )
        self.enterContext(patch.object(proof, "installation", return_value=self.db.parent))
        self.check = self.enterContext(patch.object(proof, "check", side_effect=checked))
        self.cli(
            "init",
            "--question",
            "Unpublished question?",
            "--scope",
            "Integers",
            "--success",
            "Proof",
            "--budget",
            1,
        )

    def cli(self, *args):
        parsed = eql.arguments().parse_args([str(self.db), *map(str, args)])
        output = eql.run(parsed)
        return json.loads(output) if "--json" in args else output

    def investigate(self, *args):
        return self.cli("research", *args, "--json")

    def test_pause_resume_and_recheck_once(self):
        paused = self.investigate("--expect", GOAL, "--steps", 3)
        self.assertEqual(paused["next"], "challenge")
        self.assertEqual(paused["witness"], {"n": 3})
        self.check.assert_not_called()
        self.assertEqual(paused, self.investigate("--status", 1))
        self.assertEqual(self.investigate("--resume", 1, "--steps", 1)["next"], "recheck")
        done = self.investigate("--resume", 1)
        self.assertEqual(done["outcome"], "refuted")
        self.assertEqual(done["claim"], f"¬ ({GOAL})")
        self.assertEqual(done, self.investigate("--resume", 1))
        self.assertEqual(self.check.call_count, 2)
        self.assertEqual(self.investigate("--expect", "∀ n : Nat, n ≤ n")["outcome"], "open")
        self.assertIn("1 of 1", self.cli("report"))
        self.lookup.assert_not_called()
        self.api.assert_not_called()

    def test_unverified_witness_and_failed_recheck_stay_open(self):
        def reject(*args):
            return {**checked(*args), "status": "rejected", "diagnostic": "timeout"}

        self.check.side_effect = reject
        self.assertEqual(self.investigate("--expect", GOAL)["outcome"], "open")
        self.assertIn("0 of 1", self.cli("report"))
        self.check.side_effect = checked
        self.investigate("--expect", GOAL, "--steps", 4)
        self.check.side_effect = reject
        result = self.investigate("--resume", 2)
        self.assertEqual(result["outcome"], "open")
        self.assertNotIn("claim", result)

    def test_private_search_and_local_comparison_on_negation(self):
        item = papers.paper(
            "Public inequality",
            "A sample abstract",
            ["A. Author"],
            "2012-01-01",
            "10.1234/example",
            "",
        )
        item["indexes"] = ["Crossref"]
        self.lookup.side_effect = None
        self.lookup.return_value = (
            [item],
            [
                {"index": "Crossref", "query": "public inequality", "accepted": 1, "returned": 1},
                {"index": "arXiv", "query": "public inequality", "error": "timeout"},
            ],
        )
        comparison = {"relation": "same", "reason": "<script>", "excerpt": "A sample abstract"}
        with patch.object(assessment, "compare", return_value=comparison) as compare:
            data = self.investigate("--query", "public inequality", "--model", "local")
            self.assertEqual(self.lookup.call_args.args[0], ["public inequality"])
            self.assertEqual(data["outcome"], "refuted")
            compare.assert_called_once_with("local", f"¬ ({GOAL})", "A sample abstract")
            self.assertIn("Possible precedent", data["novelty"])
            self.assertIn("Coverage incomplete", data["novelty"])
            self.assertIn("Public inequality", self.cli("research", "--status", 1))
            self.assertNotIn("<script>", self.cli("report"))
            self.investigate("--resume", 1)
            self.assertEqual(compare.call_count, 1)

    def test_untrusted_translation_falls_back_to_review_without_running_code(self):
        self.api.return_value = translation("n = n := by sorry")

        def reply(stage, *args):
            return {key: "a proposal" for key in research.FIELDS[stage]}, {}

        with patch.object(research, "generate", side_effect=reply) as generate:
            data = self.investigate("--offline", "--model", "local")
        self.assertEqual(generate.call_count, 5)
        self.assertEqual(data["outcome"], "provisional")
        self.assertNotIn("goal", data)
        self.check.assert_not_called()
        self.assertIn("0 of 1", self.cli("report"))

    def test_review_can_lead_back_to_a_formal_challenge(self):
        self.api.side_effect = [translation("invalid"), translation("n ≤ 2")]

        def reply(stage, *args):
            return {key: "try the proposed bound" for key in research.FIELDS[stage]}, {}

        with patch.object(research, "generate", side_effect=reply):
            result = self.investigate("--offline", "--model", "local")
        self.assertEqual(result["outcome"], "refuted")
        self.assertEqual(result["goal"], GOAL)
        self.assertEqual(result["children"], {"campaign": 1})
        self.assertIn("formalize", [e["stage"] for e in result["events"]])
        self.assertEqual(self.api.call_count, 2)

    def test_interruption_reserves_inference_and_settings(self):
        def interrupt(*args):
            self.assertEqual(self.investigate("--status", 1)["state"], "running")
            raise KeyboardInterrupt

        self.api.side_effect = interrupt
        with self.assertRaises(KeyboardInterrupt):
            self.investigate("--model", "local", "--offline")
        self.assertEqual(self.investigate("--status", 1)["state"], "interrupted")
        with self.assertRaises(ValueError):
            self.investigate("--resume", 1, "--query", "public term")
        self.installed.return_value = {"local": "different"}
        with self.assertRaisesRegex(ValueError, "changed"):
            self.investigate("--resume", 1)
        self.installed.return_value = {"local": "hash"}
        self.assertEqual(self.investigate("--resume", 1, "--steps", 1)["next"], "campaign")
        self.assertEqual(self.api.call_count, 1)

    def test_offline_unsupported_and_export(self):
        result = self.investigate("--offline")
        self.assertEqual(result["outcome"], "open")
        folder = self.db.parent / "export"
        self.cli("export", folder)
        payload = json.loads((folder / "I1.json").read_text())
        self.assertEqual(payload["events"], result["events"])
        self.assertIn("Novelty unassessed", (folder / "report.md").read_text())
        with self.assertRaisesRegex(ValueError, "unknown investigation"):
            self.investigate("--status", 2)
        with campaign.exclusive(self.db), self.assertRaisesRegex(ValueError, "active"):
            self.investigate()

    def test_fit_uses_snapshot_and_separate_finite_check(self):
        path = self.db.parent / "data.json"
        path.write_bytes((ROOT / "examples/sequence.json").read_bytes())
        self.investigate("--data", path, "--steps", 2)
        path.unlink()
        result = self.investigate("--resume", 1)
        self.assertEqual(result["outcome"], "finite fit")
        self.assertEqual(result["errors"], {"train": 0, "test": 0})
        self.assertNotIn("evidence", result)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM evidence").fetchone()[0], 0)

    def test_cap_set_replay_and_recovery(self):
        with patch.object(orchestration.evolution, "advance"):
            paused = self.investigate("--dimension", 3)
        self.assertEqual(paused["children"], {"experiment": 1})
        done = self.investigate("--resume", 1)
        self.assertEqual(done["children"], paused["children"])
        self.assertEqual(done["outcome"], "lower bound")
        self.assertIn("Optimality remains open", done["reason"])

    def test_safe_default_public_terms(self):
        args = Namespace(
            question=PARITY,
            expect=None,
            offline=False,
            query=None,
            data=None,
            dimension=None,
            model=None,
        )
        self.assertTrue(orchestration.prepare(args, PARITY)["queries"])
        self.assertFalse(orchestration.prepare(args, GOAL)["queries"])
        args.offline = True
        self.assertFalse(orchestration.prepare(args, PARITY)["queries"])
        self.assertEqual(
            orchestration.prepare(args, "Construct a cap set in dimension 3")["experiment"][
                "dimension"
            ],
            3,
        )
        self.assertIn("≠ 0", orchestration.arithmetic(PARITY))
        self.assertEqual(orchestration.arithmetic("Is n <= 2 for every natural number n?"), GOAL)
        self.assertIsNone(orchestration.arithmetic("Is n - 2 odd for every natural number n?"))
        self.assertIsNone(orchestration.arithmetic("Is n odd for every positive integer n?"))


class LiveTests(unittest.TestCase):
    def test_real_challenge_and_induction_after_failed_learning(self):
        try:
            proof.installation()
        except ValueError as error:
            self.skipTest(str(error))
        with tempfile.TemporaryDirectory() as temp:

            def cli(*args):
                result = subprocess.run(
                    [sys.executable, SCRIPTS / "eql.py", *args, "--json"],
                    env={**os.environ, "EQL_MODEL": ""},
                    capture_output=True,
                    text=True,
                    timeout=150,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)

            path = Path(temp) / "test.sqlite"
            rejected = cli("research", GOAL, "--offline", "--database", path)
            self.assertEqual(rejected["outcome"], "refuted")
            paused = cli(
                path, "research", "--expect", "∀ n : Nat, (n * n + n + 1) % 2 = 1", "--steps", "4"
            )
            self.assertEqual(paused["next"], "decompose")
            accepted = cli(path, "research", "--resume", "2")
            self.assertEqual(accepted["outcome"], "proved")
            self.assertEqual(accepted["evidence"], 2)
