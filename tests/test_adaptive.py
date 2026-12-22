import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/eql/scripts"))
import adaptive
import eql
import research
import scientific_memory


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(patch.dict(os.environ, {"EQL_MODEL": ""}))
        self.models = {
            "local:latest": "a",
            "second:latest": "b",
            "third:latest": "c",
            "cloud:latest": "d",
            "embedding:latest": "e",
        }
        self.enterContext(patch.object(research, "available_models", return_value=self.models))
        self.enterContext(
            patch.object(research, "local_api", side_effect=AssertionError("unexpected network"))
        )
        self.model = self.enterContext(patch.object(research, "generate", side_effect=self.reply))
        self.decision = "plausible"

    def reply(self, stage, model, messages, settings, **options):
        output = dict.fromkeys(research.FIELDS[stage], "branch response")
        if stage == "review":
            output["decision"] = self.decision
        if "choices" in options:
            key, allowed = options["choices"]
            output[key] = allowed[0]
        return output, {"prompt_eval_count": 100, "eval_count": 80}

    def cli(self, *argv):
        out = io.StringIO()
        with patch.object(sys, "argv", ["eql", *map(str, argv)]), redirect_stdout(out):
            eql.main()
        return json.loads(out.getvalue()) if "--json" in argv else out.getvalue()

    def plan(self, question, *args):
        return self.cli("investigate", question, "--swarm", "adaptive", "--plan", "--json", *args)

    def seed(self):
        self.cli(
            "old.sqlite",
            "init",
            "--question",
            "Private past topic",
            "--scope",
            "Private scope",
            "--success",
            "Test",
        )
        for _ in range(3):
            self.cli(
                "old.sqlite", "run", "--model", "second", "--review-model", "third", "--agents", "2"
            )
            for agent, score in [("A1", "5"), ("A2", "1")]:
                self.cli("old.sqlite", "rate", agent, score, "--note", "Private rating note")
        self.cli("memory", "add", "old.sqlite")
        self.model.reset_mock()

    def test_preview_is_local_read_only_and_task_sensitive(self):
        plan = self.plan("Is every odd integer divisible by four?", "--max-calls", "6")
        self.assertEqual(plan["roles"], ["Invariants", "Counterexample"])
        self.assertEqual(plan["researcher_limit"], 2)
        self.assertEqual(
            self.plan("Construct an example with noise")["roles"], ["Constructive", "Assumptions"]
        )
        self.assertEqual(self.plan("Find the largest number")["roles"][0], "Extremal")
        self.assertFalse(Path(".eql").exists())
        self.model.assert_not_called()
        with self.assertRaises(SystemExit):
            self.cli("investigate", "Test", "--plan")
        with self.assertRaises(SystemExit):
            self.plan("Test", "--max-calls", "4")
        for name in ("absent", "cloud", "embedding"):
            with self.assertRaises(SystemExit):
                self.plan("Test", "--model", name)
        self.models.clear()
        with self.assertRaises(SystemExit):
            self.plan("Test")
        self.model.assert_not_called()

    def test_history_routes_each_stage_and_actual_usage_without_prompt_leakage(self):
        self.seed()
        plan = self.plan("Question")
        saved = self.cli(
            "investigate",
            "Question",
            "--database",
            "new.sqlite",
            "--swarm",
            "adaptive",
            "--max-calls",
            "5",
            "--parallel",
            "1",
            "--usage",
            "full",
            "--json",
        )
        self.assertEqual(plan["settings"]["selection"], saved["settings"]["selection"])
        self.assertEqual(saved["memory"]["roles"], ["Analytical", "Counterexample"])
        expected = [
            "second:latest",
            "local:latest",
            "third:latest",
            "third:latest",
            "second:latest",
        ]
        self.assertEqual([call.args[1] for call in self.model.call_args_list], expected)
        self.assertEqual(
            [call.args[3]["tokens"] for call in self.model.call_args_list],
            [256, 512, 256, 256, 256],
        )
        for call in self.model.call_args_list:
            for private in ("Private", "selection", "rating note", "old.sqlite", "prior_work"):
                self.assertNotIn(private, str(call.args[2]))
        self.assertNotIn("Private", str(saved))
        self.assertEqual(saved["usage_report"]["models"]["second:latest"]["calls"], 2)
        agents = self.cli("new.sqlite", "agents", "--json")["agents"]
        self.assertEqual([a["model"] for a in agents], expected)
        self.assertEqual([a["digest"] for a in agents], ["b", "a", "c", "c", "b"])
        self.assertEqual(agents[0]["output_limit"], 256)
        self.assertIn("5.00/5", agents[0]["selection_reason"])
        self.assertIn("Adaptive selection", self.cli("new.sqlite", "report"))
        self.assertEqual(
            self.cli("new.sqlite", "logs", "--agent", "A2", "--json")["events"][0]["model"],
            "local:latest",
        )
        self.cli("memory", "add", "new.sqlite")
        self.assertEqual(
            [a["model"] for a in self.cli("memory", "show", "M2", "--json")["agents"]], expected
        )

    def test_pins_defaults_digest_changes_and_mode_isolation(self):
        self.seed()
        pinned = self.plan(
            "Question", "--model", "local", "--review-model", "second", "--tokens", "160"
        )
        cfg = pinned["settings"]
        self.assertEqual(cfg["digests"], {"local": "a", "second": "b"})
        self.assertEqual(cfg["selection"]["Coordinator"]["synthesis"]["model"], "local")
        self.assertEqual(cfg["selection"]["Counterexample"]["review"]["tokens"], 160)
        self.models["second:latest"] = "new-version"
        self.assertEqual(self.plan("Question")["settings"]["model"], "local:latest")
        with patch.dict(os.environ, {"EQL_MODEL": "third"}):
            self.assertEqual(self.plan("Question")["settings"]["model"], "third:latest")
        with patch.object(
            scientific_memory, "performance", side_effect=AssertionError("unexpected routing")
        ):
            for args in ([], ["--swarm", "auto"], ["--swarm", "2"]):
                data = self.cli("old.sqlite", "run", "--model", "local", *args, "--json")
                self.assertNotIn("selection", data["settings"])

    def test_paused_delegation_freezes_models_history_and_budget(self):
        self.seed()
        self.decision = "challenged"
        first = self.cli(
            "investigate",
            "Design an algorithm",
            "--database",
            "run.sqlite",
            "--swarm",
            "adaptive",
            "--steps",
            "4",
            "--max-calls",
            "7",
            "--json",
        )
        self.assertEqual(first["memory"]["roles"], ["Constructive", "Counterexample"])
        self.cli("memory", "forget", "M1")
        with patch.object(
            scientific_memory, "performance", side_effect=AssertionError("read live history")
        ):
            final = self.cli("run.sqlite", "resume", "--json")
        self.assertEqual(final["settings"]["selection"], first["settings"]["selection"])
        self.assertEqual(len(final["attempts"]), 7)
        self.assertEqual(final["attempts"][-1]["stage"], "synthesis")
        self.assertEqual(len(final["settings"]["delegations"]), 1)
        self.assertEqual(final["attempts"][:4], first["attempts"])
        self.assertEqual(self.cli("run.sqlite", "resume", "--json"), final)
        self.assertEqual(self.model.call_count, 7)

    def test_digest_drift_blocks_resume_and_failed_attempt_counts(self):
        self.decision = "unresolved"
        self.model.side_effect = TimeoutError()
        with self.assertRaises(SystemExit):
            self.cli(
                "investigate",
                "Question",
                "--swarm",
                "adaptive",
                "--max-calls",
                "7",
                "--parallel",
                "1",
                "--database",
                "retry.sqlite",
            )
        self.model.side_effect = self.reply
        self.models["local:latest"] = "replaced"
        with self.assertRaises(SystemExit):
            self.cli("retry.sqlite", "resume")
        self.assertEqual(self.model.call_count, 1)
        self.models["local:latest"] = "a"
        final = self.cli("retry.sqlite", "resume", "--json")
        self.assertEqual(len(final["attempts"]), 6)
        self.assertEqual(final["settings"]["delegations"], [])
        self.assertEqual(final["state"], "complete")

    def test_explore_preserves_isolated_roles_and_loop_keeps_holdout_private(self):
        example = ROOT / "examples/loop.csv"
        data = self.cli("explore", example, "--swarm", "adaptive", "--max-calls", "5", "--json")
        self.assertEqual(data["campaign"]["memory"]["roles"], ["Patterns", "Anomalies"])
        self.model.reset_mock()
        loop = self.cli(
            "loop",
            example,
            "--output",
            "y",
            "--swarm",
            "adaptive",
            "--budget",
            "4",
            "--max-calls",
            "4",
            "--database",
            "loop.sqlite",
            "--json",
        )
        self.assertEqual(self.model.call_count, 4)
        self.assertIn(adaptive.LOOP, loop["selection"])
        for call in self.model.call_args_list:
            data = json.loads(call.args[2][1]["content"])
            for key in ("selection", "test", "final", "prior_work"):
                self.assertNotIn(key, data)
        self.assertIn("Adaptive selection", self.cli("loop.sqlite", "status"))
        self.assertIn("Adaptive selection", self.cli("loop.sqlite", "loop"))
        self.assertTrue(self.cli("loop.sqlite", "loop", "--replay", "--json")["replayed"])
        self.assertEqual(self.model.call_count, 4)

    def test_research_only_selects_a_panel_when_needed(self):
        first = self.cli(
            "research",
            "Which clouds form unusual patterns?",
            "--database",
            "research.sqlite",
            "--offline",
            "--swarm",
            "adaptive",
            "--steps",
            "2",
            "--json",
        )
        self.assertEqual(first["next"], "campaign")
        self.model.assert_not_called()
        with self.assertRaises(SystemExit):
            self.cli("research.sqlite", "research", "--resume", "1", "--swarm", "adaptive")
        result = self.cli("research.sqlite", "research", "--resume", "1", "--json")
        self.assertEqual(result["children"]["campaign"], 1)
        self.assertEqual(result["outcome"], "provisional")
        self.assertEqual(self.model.call_count, 5)
        self.assertEqual(
            self.cli("research.sqlite", "status", "--json")["settings"]["swarm"], "adaptive"
        )
        self.assertIn("Adaptive panel", self.cli("research.sqlite", "research", "--status", "1"))

    def test_efficiency_breaks_ties_and_partial_usage_is_not_free(self):
        stats = {
            "assignments": 4,
            "calls": 4,
            "completed": 4,
            "failed": 0,
            "rated": 0,
            "mean_rating": None,
            "tokens": 1000,
            "incomplete_usage": 0,
            "missing_time": 0,
            "call_seconds": 2,
            "peak_output_tokens": 100,
        }

        def score(**kwargs):
            return adaptive.assess("x", "digest", dict(stats, **kwargs), 512)

        self.assertGreater(score()["score"], score(tokens=8000, call_seconds=100)["score"])
        self.assertGreater(score()["score"], score(incomplete_usage=4, missing_time=4)["score"])
        self.assertLess(score(completed=1, failed=3)["score"], 0)
        self.assertEqual(score(incomplete_usage=1)["tokens"], 512)
        self.assertEqual(score()["tokens"], 256)
