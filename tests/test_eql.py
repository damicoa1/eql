import hashlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".agents/skills/eql/scripts/eql.py"


class NotebookTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.database = self.folder / "run.sqlite"

    def call(self, *args, ok=True):
        result = subprocess.run(
            [sys.executable, SCRIPT, self.database, *args],
            check=False,
            capture_output=True,
            text=True,
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr)
        return result.stdout if ok else result.stderr

    def begin(self, limit=4):
        self.call(
            "init",
            "--question",
            "All squares positive?",
            "--scope",
            "Integers",
            "--success",
            "Proof or counterexample",
            "--budget",
            str(limit),
        )
        self.call(
            "propose", "Every integer square is positive.", "--approach", "Check boundary cases."
        )

    def check(self, *args, ok=True):
        return self.call(
            "check",
            "1",
            "supports",
            "1² = 1",
            "--kind",
            "example",
            "--method",
            "Multiply 1 by itself",
            *args,
            ok=ok,
        )

    def review(self, verdict, fit="target", ok=True):
        return self.call(
            "review",
            "1",
            verdict,
            "--fit",
            fit,
            "--critique",
            "Check domain",
            "--next",
            "Try zero",
            ok=ok,
        )

    def test_missing_file_and_bad_init(self):
        self.call("report", ok=False)
        self.call("init", "--question", "  ", "--scope", "x", "--success", "y", ok=False)
        self.assertFalse(self.database.exists())

    def test_scope_survives_restart_and_overwrite_attempt(self):
        self.begin()
        original = self.call("report")
        self.call("init", "--question", "New?", "--scope", "new", "--success", "new", ok=False)
        self.assertEqual(self.call("report"), original)

    def test_only_existing_parents(self):
        self.begin()
        self.call("propose", "Child", "--approach", "x", "--parent", "2", ok=False)
        self.call("propose", "Child", "--approach", "x", "--parent", "1")
        self.assertIn("revision of H1", self.call("report"))

    def test_checks_have_to_exist_and_fit(self):
        self.begin()
        self.review("supported", ok=False)
        self.check()
        self.review("refuted", ok=False)
        self.review("supported", fit="mismatch", ok=False)
        self.review("open", fit="mismatch")

    def test_new_evidence_invalidates_an_old_review(self):
        self.begin()
        self.check()
        self.review("open")
        self.call(
            "check",
            "1",
            "challenges",
            "0² = 0",
            "--kind",
            "counterexample",
            "--method",
            "Multiply zero by zero",
        )
        report = self.call("report")
        self.assertIn("needs review", report)
        self.assertIn("Past review", report)
        self.review("supported", ok=False)
        self.review("refuted")
        self.assertIn("H1 · refuted", self.call("report"))

    def test_numerical_miss_is_not_a_refutation(self):
        self.begin()
        self.call(
            "check",
            "1",
            "challenges",
            "Roundoff",
            "--kind",
            "numerical",
            "--method",
            "Floating point",
        )
        self.review("refuted", ok=False)

    def test_snapshot_export_survives_changes_to_original(self):
        self.begin()
        source = self.folder / "test.txt"
        data = b"original content"
        source.write_bytes(data)
        self.check("--file", source)
        source.write_bytes(b"changed")
        destination = self.folder / "archive"
        self.call("export", destination)
        self.assertEqual((destination / "E1/test.txt").read_bytes(), data)
        report = (destination / "report.md").read_text(encoding="utf-8")
        self.assertEqual(self.call("report"), report)
        self.assertIn(hashlib.sha256(data).hexdigest(), report)
        self.call("export", destination, ok=False)

    def test_tampered_snapshot_is_rejected(self):
        self.begin()
        source = self.folder / "old.txt"
        source.write_bytes(b"original")
        self.check("--file", source)
        db = sqlite3.connect(self.database)
        self.addCleanup(db.close)
        with db:
            db.execute("UPDATE artifact SET content=?", (b"changed",))
        self.call("export", self.folder / "bad", ok=False)
        self.assertFalse((self.folder / "bad/E1/old.txt").exists())

    def test_failed_attachment_rolls_back_budget_and_check(self):
        self.begin(limit=1)
        source = self.folder / "input"
        source.write_bytes(b"x" * (2 * 1024 * 1024 + 1))
        self.check("--file", source, ok=False)
        self.check("--file", self.folder / "missing", ok=False)
        self.assertIn("E1", self.check())
        self.assertIn("exhausted", self.check(ok=False))
        self.review("open")

    def test_concurrent_writes_respect_budget(self):
        self.begin(limit=1)
        command = [
            sys.executable,
            SCRIPT,
            self.database,
            "check",
            "1",
            "inconclusive",
            "Sample",
            "--kind",
            "example",
            "--method",
            "Manual",
        ]
        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(
                    lambda _: subprocess.run(command, check=False, capture_output=True), range(2)
                )
            )
        self.assertEqual(sorted(r.returncode for r in results), [0, 1])
        self.assertIn("1 of 1", self.call("report"))

    def test_source_is_local_data(self):
        self.begin()
        self.call("source", "file:///tmp/unrelated", "x", ok=False)
        self.call("source", "https://example.org/paper", "Unreviewed")
        self.assertIn("https://example.org/paper", self.call("report"))


if __name__ == "__main__":
    unittest.main()
