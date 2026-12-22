import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / ".agents/skills/eql/scripts"
sys.path.insert(0, str(SCRIPTS))
import campaign
import eql
import papers
import research


def response(stage, model, messages, settings):
    data = json.loads(messages[-1]["content"])
    if stage == "research":
        proposal = "private branch " + ("A" if "lemma" in messages[0]["content"] else "B")
        return {
            "candidate": proposal,
            "argument": "possible derivation",
            "next_test": "try zero",
        }, {}
    if stage == "review":
        return {
            "decision": "challenged",
            "critique": data["proposal"]["candidate"],
            "next_test": "bound it",
        }, {}
    return {"answer": "unresolved", "limitations": "cases missed", "next_test": "check zero"}, {}


class CampaignTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "test.sqlite"
        self.cli(
            "init",
            "--question",
            "All squares positive?",
            "--scope",
            "Integers",
            "--success",
            "Proof",
        )
        self.run_args = ["run", "--agents", "2", "--model", "local", "--json"]
        self.mock_installed = self.enterContext(
            patch.object(research, "installed", return_value={"local": "abc"})
        )
        self.model = self.enterContext(patch.object(research, "generate", side_effect=response))
        self.enterContext(patch.object(campaign.prior_art, "progress"))

    def cli(self, *args):
        parsed = eql.arguments().parse_args([str(self.db), *args])
        value = eql.run(parsed)
        return json.loads(value) if "--json" in args else value

    def test_parallel_isolation_and_adversarial_barriers(self):
        barrier = threading.Barrier(2, timeout=5)

        def generate(stage, model, messages, settings):
            if stage != "synthesis":
                barrier.wait()
            return response(stage, model, messages, settings)

        self.model.side_effect = generate
        data = self.cli(*self.run_args, "--review-model", "referee")
        self.assertEqual(data["state"], "complete")
        calls = self.model.call_args_list
        self.assertEqual(
            [c.args[0] for c in calls], ["research", "research", "review", "review", "synthesis"]
        )
        for call in calls[:2]:
            self.assertNotIn("private branch", str(call))
        for call in calls[2:4]:
            self.assertEqual(call.args[1], "referee")
            self.assertEqual(str(call.args[2]).count("private branch"), 1)
        self.assertIn("private branch A", str(calls[-1]))
        self.assertIn("private branch B", str(calls[-1]))
        self.assertIn("challenged", str(calls[-1]))
        self.assertIn("0 of 8", self.cli("report"))

    def test_resume_reuses_frozen_context_and_completed_work(self):
        paused = self.cli(*self.run_args, "--steps", "1")
        self.assertEqual(paused["state"], "paused")
        self.cli("source", "https://example.org", "Added later")
        done = self.cli("resume", "1", "--json")
        self.assertEqual(done["memory"], paused["memory"])
        self.assertEqual(done["attempts"][0], paused["attempts"][0])
        self.assertEqual(self.cli("resume", "--json"), done)
        self.assertEqual(self.model.call_count, 5)
        new = self.cli(*self.run_args, "--steps", "1")
        self.assertEqual(new["memory"]["previous_unverified"]["campaign"], 1)
        self.assertEqual(new["memory"]["sources"][0]["note"], "Added later")
        self.assertEqual(self.cli("status", "1", "--json"), done)
        folder = self.db.parent / "export"
        self.cli("export", str(folder))
        self.assertIn("cases missed", (folder / "report.md").read_text())

    def test_context_is_scoped_to_hypothesis_and_prior_art(self):
        self.cli("propose", "all positive", "--approach", "direct")
        self.cli("propose", "all negative", "--approach", "direct")
        self.cli("check", "2", "challenges", "wrong target", "--method", "one", "--kind", "example")
        self.cli("check", "1", "challenges", "zero", "--method", "multiply", "--kind", "argument")
        log = [{"index": "test", "query": "positive", "accepted": 1, "returned": 1}]
        paper = papers.paper("Positive integers", "All positive", ["A"], "2000", "10.1234/test", "")
        with patch.object(papers, "collect", return_value=([dict(paper, indexes=["test"])], log)):
            self.cli("prior-art", "1", "--query", "positive")
        self.cli("compare", "1", "1", "partial", "--locator", "p. 1", "--reason", "Limited domain")
        memory = self.cli(*self.run_args, "--hypothesis", "1", "--steps", "1")["memory"]
        self.assertEqual(len(memory["checks"]), 1)
        self.assertEqual(memory["checks"][0]["finding"], "zero")
        self.assertEqual(memory["literature"]["papers"][0]["review"], "Limited domain")

    def test_partial_failure_resume_only_retries_failed_work(self):
        def generate(stage, model, messages, settings):
            if "lemma" in messages[0]["content"]:
                raise TimeoutError
            return response(stage, model, messages, settings)

        self.model.side_effect = generate
        failed = self.cli(*self.run_args)
        self.assertEqual(failed["done"], 1)
        self.assertEqual(failed["state"], "needs attention")
        self.model.side_effect = response
        done = self.cli("resume", "--json")
        self.assertEqual(done["state"], "complete")
        self.assertEqual(len(done["attempts"]), 6)
        self.assertEqual(done["attempts"][2]["role"], "Analytical")

    def test_charged_interruption_and_attempt_cap(self):
        self.cli(*self.run_args, "--steps", "1", "--max-calls", "5")
        db = sqlite3.connect(self.db)
        with db:
            db.execute("UPDATE attempt SET output=NULL,finished=NULL")
        db.close()
        data = self.cli("resume", "--json")
        self.assertEqual(data["state"], "budget exhausted")
        self.assertIn("Interrupted", data["attempts"][0]["error"])
        self.cli("resume")
        self.assertEqual(self.model.call_count, 5)

    def test_lock_and_changed_model(self):
        self.cli(*self.run_args, "--steps", "1")
        with campaign.exclusive(self.db), self.assertRaises(ValueError):
            self.cli("resume")
        self.mock_installed.return_value = {"local": "changed"}
        with self.assertRaises(ValueError):
            self.cli("resume")
        self.assertEqual(self.model.call_count, 1)

    def test_invalid_inputs_never_generate(self):
        for bad in [
            ("--hypothesis", "1"),
            ("--max-calls", "3"),
            ("--tokens", "50000"),
            ("--timeout", "610"),
        ]:
            with self.assertRaises(ValueError):
                self.cli(*self.run_args, *bad)
        self.model.assert_not_called()

    def test_ctrl_c_drains_current_batch_before_pause(self):
        original = campaign.dispatch
        with patch.object(campaign, "dispatch") as send:

            def pause(db, data, jobs, completed):
                campaign.signal.raise_signal(campaign.signal.SIGINT)
                return original(db, data, jobs, completed)

            send.side_effect = pause
            data = self.cli(*self.run_args)
        self.assertEqual(data["state"], "paused")
        self.assertEqual(data["done"], 2)
        self.assertEqual(self.cli("resume", "--json")["done"], 5)

    def test_reads_live_state_without_spending_calls(self):
        self.cli(*self.run_args, "--steps", "1")
        db = sqlite3.connect(self.db)
        with db:
            db.execute("UPDATE attempt SET finished=NULL,output=NULL")
        db.close()
        with campaign.exclusive(self.db):
            self.assertEqual(self.cli("status", "--json")["state"], "running")
        self.assertEqual(self.cli("status", "--json")["state"], "interrupted")
        self.assertEqual(self.model.call_count, 1)


class LocalModelTests(unittest.TestCase):
    def test_local_models_only(self):
        models = {
            "models": [
                {"name": "one:latest", "digest": "v1"},
                {"name": "two:latest", "digest": "v2", "remote_host": "example.org"},
            ]
        }
        with patch.object(research, "local_api", return_value=models):
            self.assertEqual(research.installed(["one"]), {"one": "v1"})
            for name in ["two", "one-cloud", "http://example.org", "absent"]:
                with self.assertRaises(ValueError):
                    research.installed([name])

    def test_invalid_or_truncated_responses_are_not_used(self):
        for text in [
            "[]",
            "{}",
            '{"decision":"verified","critique":"x","next_test":"y"}',
            "bad JSON",
        ]:
            with (
                patch.object(
                    research, "local_api", return_value={"done": True, "message": {"content": text}}
                ),
                self.assertRaises(ValueError),
            ):
                research.generate("review", "local", [], {"timeout": 1, "tokens": 256})
        with (
            patch.object(
                research, "local_api", return_value={"done": True, "done_reason": "length"}
            ),
            self.assertRaises(ValueError),
        ):
            research.generate("research", "local", [], {"timeout": 1, "tokens": 256})

    def test_generation_has_bounded_output_and_no_tools(self):
        output = {
            "decision": "unresolved",
            "critique": "Check the assumptions",
            "next_test": "Test one",
        }
        data = {"done": True, "message": {"content": json.dumps(output)}, "eval_count": 33}
        with patch.object(research, "local_api", return_value=data) as api:
            result, usage = research.generate("review", "local", [], {"tokens": 320, "timeout": 9})
        self.assertEqual(result, output)
        self.assertEqual(usage["eval_count"], 33)
        endpoint, timeout, body = api.call_args.args
        self.assertEqual((endpoint, timeout), ("chat", 9))
        self.assertEqual(body["options"]["num_predict"], 320)
        self.assertNotIn("tools", body)
