import argparse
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
import eql
import proof

CLAIM = "∀ n : Int, 0 < n → ∃ a b c : Int, a^2 + b^2 + c^2 = n"
SOURCE = ROOT / "examples/three_squares.lean"


class ProofTests(unittest.TestCase):
    def test_restricted_format(self):
        for code in (
            "import Mathlib\ntheorem a : True := by trivial",
            "theorem a : True := by sorry",
            "theorem a : True := by exact sorryAx True true",
            "theorem a : True := by admit",
            "theorem a : True := by native_decide",
            "theorem a : True := by run_tac pure ()",
            "theorem a : True := by trivial\n  #eval 1",
            "theorem a : True := by trivial\n  axiom lie : False",
            "theorem a : True := by trivial\ntheorem b : True := by trivial",
            "theorem a : True := by trivial -- hidden",
            "theorem EqlChecked : True := by decide",
        ):
            with self.subTest(code=code), self.assertRaises(ValueError):
                proof.parse(code)
        self.assertEqual(proof.parse(SOURCE.read_text())[1], f"¬ ({CLAIM})")

    def test_audit_fails_closed(self):
        for text in (
            "'EqlChecked' depends on axioms: [sorryAx]",
            "'EqlChecked' depends on axioms: [propext, Lean.trustCompiler]",
            "'other' does not depend on any axioms",
        ):
            with self.assertRaises(ValueError):
                proof.audit(json.dumps({"severity": "information", "data": text}))

    def test_secondary_check_mandatory(self):
        messages = json.dumps(
            {"severity": "information", "data": "'EqlChecked' does not depend on any axioms"}
        )
        for final in ["", "Checked 0 declarations with no errors", ValueError("timeout")]:
            with patch.object(
                proof,
                "run_tool",
                side_effect=[f"Lean (version {proof.VERSION}, test)", messages, "", final],
            ):
                result = proof.check(
                    Path("/unused"), "theorem test : True := by trivial", None, "supports"
                )
                self.assertEqual(result["status"], "rejected")

    def test_no_manual_formal_entries(self):
        args = [
            "eql",
            "notebook",
            "check",
            "1",
            "supports",
            "claim",
            "--kind",
            "formal",
            "--method",
            "no",
        ]
        with patch.object(sys, "argv", args), patch("sys.stderr"), self.assertRaises(SystemExit):
            eql.arguments().parse_args()

    def test_missing_target_or_tool(self):
        with self.assertRaisesRegex(ValueError, "--expect"):
            proof.prepare(
                argparse.Namespace(auto=True, expect=None, hypothesis=None, effect="supports")
            )
        with (
            patch.dict("os.environ", EQL_LEAN="/no/such/lean"),
            self.assertRaisesRegex(ValueError, "cannot locate Lean"),
        ):
            proof.installation()

    def test_timeout(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("subprocess.run", side_effect=subprocess.TimeoutExpired("lean", 20)),
            self.assertRaisesRegex(ValueError, "exceeded"),
        ):
            proof.run_tool(Path(folder), Path(folder), "lean")

    def test_integrity(self):
        with self.assertRaisesRegex(ValueError, "checksum"):
            proof.load({"id": 1, "source": "changed", "result": '{"sha256": "invalid"}'})


class LiveProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            proof.installation()
        except ValueError as error:
            raise unittest.SkipTest(str(error)) from error

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.db = self.path / "notebook.sqlite"

    def cli(self, *args, success=True):
        run = subprocess.run(
            [sys.executable, SCRIPTS / "eql.py", *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=75,
        )
        self.assertEqual(run.returncode, 0 if success else 1, run.stdout + run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        return run.stdout or run.stderr

    def init(self, budget=2):
        self.cli(
            self.db,
            "init",
            "--question",
            "Three squares?",
            "--scope",
            "Integers",
            "--success",
            "Proof",
            "--budget",
            str(budget),
        )
        self.cli(
            self.db,
            "propose",
            "Every positive integer is a sum of three integer squares.",
            "--approach",
            "Try 7",
        )

    def test_formal_refutation_export_and_replay(self):
        self.init(1)
        linked = [
            self.db,
            "verify",
            SOURCE,
            "--hypothesis",
            "1",
            "--effect",
            "challenges",
            "--expect",
            CLAIM,
        ]
        result = json.loads(self.cli(*linked, "--json"))
        self.assertEqual((result["status"], result["evidence"]), ("verified", 1))
        self.assertIn("Nanoda", self.cli(self.db, "recheck", "1"))
        self.assertIn("budget exhausted", self.cli(*linked, success=False))
        self.assertIn("needs review", self.cli(self.db, "report"))
        self.cli(
            self.db,
            "review",
            "1",
            "refuted",
            "--fit",
            "target",
            "--critique",
            "7 is positive",
            "--next",
            "Stop",
        )
        folder = self.path / "export"
        self.cli(self.db, "export", folder)
        self.assertEqual((folder / "V1/Proof.lean").read_bytes(), SOURCE.read_bytes())
        self.assertEqual(
            json.loads((folder / "V1/verification.json").read_text())["statement"], f"¬ ({CLAIM})"
        )
        report = (folder / "report.md").read_text()
        self.assertIn("H1 · refuted", report)
        self.assertIn("V1 · verified", report)
        self.assertIn("1 of 1", report)

    def test_mismatch_and_failed_proof_are_not_evidence(self):
        self.init()
        options = ["--hypothesis", "1", "--expect", CLAIM, "--json"]
        for file, reason in ((SOURCE, "does not match"), (self.path / "bad.lean", "lean ·")):
            if file != SOURCE:
                file.write_text(f"theorem wrong : {CLAIM} := by rfl")
            data = json.loads(self.cli(self.db, "verify", file, *options, success=False))
            self.assertIn(reason, data["diagnostic"])
            self.assertIsNone(data["evidence"])
        report = self.cli(self.db, "report")
        self.assertIn("V2 · rejected", report)
        self.assertIn("H1 · untested", report)
        self.assertIn("0 of 2", report)
        self.cli(self.db, "verify", SOURCE, *options, "--effect", "challenges")
        self.assertIn(
            "target changed",
            self.cli(
                self.db, "verify", "--auto", "--hypothesis", "1", "--expect", "True", success=False
            ),
        )
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE verification SET source='different' WHERE id=3")
        self.assertIn("checksum", self.cli(self.db, "recheck", "3", success=False))

    def test_auto_standalone(self):
        result = json.loads(
            self.cli(
                "verify",
                "--auto",
                "--expect",
                "∀ a b : Nat, a + b = b + a",
                "--database",
                self.db,
                "--json",
            )
        )
        self.assertEqual(result["status"], "verified")
        self.assertIsNone(result["evidence"])
        self.assertIn("V1 · verified", self.cli(self.db, "report"))
        self.assertIn(
            "rejected", self.cli(self.db, "verify", "--auto", "--expect", "False", success=False)
        )

    def test_inexact_fit(self):
        run = {
            "spec": {"task": "fit", "data": {"train": [[-4, 1]], "test": [[2, 0]]}},
            "certificate": {"complete": True},
            "history": [{"pool": [{"program": "x abs mod3"}]}],
        }
        with (
            patch.object(proof.evolution, "read", return_value=run),
            patch.object(proof.evolution, "replay"),
        ):
            source = proof.fit_proof(None, 1)
        result = proof.check(proof.installation(), source, None, "supports")
        self.assertEqual(result["status"], "rejected")
        self.assertIn("is false", result["diagnostic"])

    def test_phase_four_fit(self):
        self.cli(
            "evolve",
            "fit",
            "--data",
            ROOT / "examples/sequence.json",
            "--seed",
            "1",
            "--database",
            self.db,
        )
        data = json.loads(self.cli(self.db, "verify", "--fit", "1", "--json"))
        self.assertEqual(data["experiment"], 1)
        self.assertEqual(data["axioms"], [])
        self.assertIn("12]", data["statement"])
        self.assertIn("157]", data["statement"])
        self.assertIn("training and test samples only", self.cli(self.db, "report"))
