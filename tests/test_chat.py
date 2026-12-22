import io
import os
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/eql/scripts"))
import chat
import eql
import research


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.dict(os.environ, EQL_MODEL=""))
        self.api = self.enterContext(
            patch.object(research, "local_api", side_effect=AssertionError("unexpected model call"))
        )
        self.enterContext(
            patch.object(research, "available_models", return_value={"local:latest": "digest"})
        )

    def run_chat(self, lines, *argv):
        with redirect_stdout(io.StringIO()) as out, patch.object(sys, "stdin", io.StringIO(lines)):
            chat.main(list(argv), eql.create, eql.required, eql.positive)
        return out.getvalue()

    def test_offline_session(self):
        self.assertIn("No sessions", self.run_chat("", "--list"))
        self.assertFalse(Path(".eql").exists())
        text = self.run_chat("/fit 4 2 6 16 32\n/fit 4 2 6 17\n/chart\n/demo\n/details\n/exit\n")
        self.assertIn("Next 54", text)
        self.assertIn("Rejected at x=3", text)
        self.assertIn("5/5 rules", text)
        self.assertIn("signed-response", text)
        self.assertIn("#1", self.run_chat("", "--list"))
        previous = self.run_chat("/history\n/details 1\n/new\n/resume 1\n", "--resume", "1")
        self.assertIn("x=4 observed 32", previous)
        self.assertIn("/fit 4 2 6 17", previous)
        self.api.assert_not_called()

    def test_model_context_and_cost(self):
        self.api.side_effect = None
        self.api.return_value = {
            "done": True,
            "message": {"content": "hello\033[2J"},
            "prompt_eval_count": 10,
            "eval_count": 3,
        }
        text = self.run_chat("/model local\nFirst?\nSecond?\n/usage\n")
        self.assertIn("26 tokens · $0.00 API", text)
        self.assertNotIn("\033", text)
        self.assertEqual(self.api.call_args.args[2]["messages"][1]["content"], "First?")

    def test_team(self):
        results = {
            "research": {"candidate": "no", "argument": "1=1", "next_test": "2"},
            "review": {"decision": "plausible", "critique": "correct", "next_test": "2"},
            "synthesis": {"answer": "No, take n=1", "limitations": "integers", "next_test": "2"},
        }

        def generate(stage, *args, **kwargs):
            return results[stage], {"prompt_eval_count": 12, "eval_count": 3}

        with patch.object(research, "generate", side_effect=generate):
            text = self.run_chat(
                "/team Does n² exceed n?\n/agents\n/details\n/usage\n", "--model", "local"
            )
        for term in ("live A1 A2", "[#####]", "No, take n=1", "75 tokens", "Tokens by agent"):
            self.assertIn(term, text)
        self.assertEqual(len(list(Path(".eql").glob("campaign-*/notebook.sqlite"))), 1)

    def test_errors_and_completion(self):
        self.assertEqual(chat.complete("/det", 0), "/details ")
        text = self.run_chat("/fit 1 nan 2\n/team example\n/not-real\n/chart 2 2\n")
        for term in ("finite", "pick a local model", "unknown command", "min 2"):
            self.assertIn(term, text)

    def test_conflict(self):
        self.run_chat("/fit 1 2 3\n")
        stale = chat.Session()
        stale.resume(1)
        self.run_chat("/fit 3 4 5\n", "--resume", "1")
        with self.assertRaisesRegex(ValueError, "changed"):
            stale.save(stale.turns[0])
