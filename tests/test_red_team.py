import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import chdir, closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/eql/scripts"))
import eql
import experiment_loop
import red_team
import research


class RedTeamTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(patch.dict(os.environ, {"EQL_MODEL": ""}))
        self.models = {"local:latest": "a", "ref:latest": "b", "critic:latest": "c"}
        self.enterContext(patch.object(research, "available_models", return_value=self.models))
        self.enterContext(
            patch.object(research, "local_api", side_effect=AssertionError("network"))
        )
        self.model = self.enterContext(patch.object(research, "generate", side_effect=self.reply))
        self.review = "plausible"
        self.objection = "objection"
        self.witness = "none"
        self.db = Path("study.sqlite")

    def reply(self, stage, model, messages, settings):
        if stage == "research":
            result = {
                "candidate": "agent conjecture",
                "argument": "initial argument",
                "next_test": "verify",
            }
        elif stage == "review":
            result = {"decision": self.review, "critique": "referee only", "next_test": "challenge"}
        elif stage == "red_team":
            result = {
                "decision": self.objection,
                "critique": "independent objection",
                "witness": self.witness,
                "next_test": "replicate",
            }
        else:
            result = {
                "answer": "synthesis only",
                "limitations": "uncertain",
                "next_test": "inspect",
            }
        return result, {"prompt_eval_count": 50, "eval_count": 15}

    def cli(self, *args):
        out = io.StringIO()
        with patch.object(sys, "argv", ["eql", *map(str, args)]), redirect_stdout(out):
            eql.main()
        return json.loads(out.getvalue()) if "--json" in args else out.getvalue()

    def investigate(self, *options, question="∀ n : Nat, n ≤ 8"):
        return self.cli(
            "investigate",
            question,
            "--database",
            self.db,
            "--model",
            "local",
            "--agents",
            "2",
            "--parallel",
            "1",
            "--json",
            *options,
        )

    def test_stages_are_isolated_and_synthesis_cannot_hide_a_computed_objection(self):
        self.objection = "no_objection"
        self.witness = "n=3"
        data = self.investigate(
            "--red-team", "--review-model", "ref", "--red-team-model", "critic", "--usage", "full"
        )
        self.assertEqual(data["state"], "complete")
        calls = self.model.call_args_list
        self.assertEqual(
            [c.args[0] for c in calls],
            ["research"] * 2 + ["review"] * 2 + ["red_team"] * 3 + ["synthesis"],
        )
        for call in calls[:4]:
            self.assertNotIn("red_team", str(call.args[2]))
        for call in calls[4:7]:
            self.assertEqual(call.args[1], "critic")
            self.assertNotIn("referee only", str(call.args[2]))
            self.assertNotIn("independent objection", str(call.args[2]))
            self.assertNotIn("n=3", str(call.args[2]))
        self.assertIn("agent conjecture", str(calls[4].args[2]))
        self.assertNotIn("agent conjecture", str(calls[6].args[2]))
        context = json.loads(calls[-1].args[2][1]["content"])["red_team"]
        self.assertEqual(context["counterexample"]["input"], {"n": 9})
        self.assertEqual(len(context["reviews"]), 3)
        audit = data["red_team"]
        self.assertEqual(audit["status"], "counterexample to arithmetic target")
        self.assertTrue(audit["reviews"][0]["witness_check"]["holds"])
        self.assertEqual(data["usage_report"]["models"]["critic"]["calls"], 3)
        report = self.cli(self.db, "report")
        self.assertIn("Computed counterexample", report)
        self.assertIn("0 of 8", report)
        events = self.cli(self.db, "logs", "--agent", "RT2", "--json")["events"]
        self.assertEqual([e["event"] for e in events], ["started", "complete"])
        self.cli(self.db, "rate", "RT2", "4", "--note", "private")
        self.assertEqual(
            self.cli(self.db, "agent", "RT2", "--json")["agents"][0]["ratings"][0]["score"], 4
        )
        self.cli(self.db, "export", "archive")
        self.assertIn("independent objection", Path("archive/report.md").read_text())

    def test_valid_agent_witness_can_extend_search_without_running_supplied_code(self):
        self.witness = "n=11"
        result = self.investigate("--red-team", "light", question="∀ n : Nat, n * n ≤ 100")
        audit = result["red_team"]
        self.assertIsNone(audit["checks"]["arithmetic"]["counterexample"])
        self.assertEqual(audit["counterexample"]["left"], 121)
        self.assertEqual(audit["counterexample"]["right"], 100)
        for text in ("n=-1", "n=1,n=12", "m=99", "n=1000000", "n=2**99", "n=__import__('os')"):
            self.assertIsNone(red_team.check_witness("∀ n : Nat, n ≤ 10", text))
        self.assertIsNone(red_team.arithmetic("An arbitrary scientific idea", "deep"))
        self.assertTrue(red_team.check_witness("∀ a b : Int, a ≤ b", "b=-4,a=-5")["holds"])

    def test_divisibility_preserves_domain_and_first_counterexample(self):
        question = "Is the sum of two odd integers always divisible by four?"
        self.witness = "a=1,b=1"
        audit = self.investigate("--red-team", "light", question=question)["red_team"]
        self.assertEqual(audit["counterexample"]["input"], {"a": 0, "b": 0})
        self.assertEqual(audit["reviews"][0]["witness_check"]["left"], 2)
        even = red_team.arithmetic(question.replace("four", "2"), "deep")
        self.assertIsNone(even["counterexample"])
        self.assertGreaterEqual(even["tested"], 256)
        self.assertIsNone(red_team.arithmetic(question.replace("odd", "positive odd"), "standard"))

    def test_offline_checks_are_read_only_and_bound_to_hypothesis(self):
        self.cli(
            self.db,
            "init",
            "--question",
            "Other topic",
            "--scope",
            "finite",
            "--success",
            "explain",
        )
        self.cli(self.db, "propose", "∀ n : Nat, n ≤ 40", "--approach", "boundary")
        before = self.db.read_bytes()
        data = self.cli(self.db, "red-team", "--hypothesis", "1", "--checks-only", "--json")
        self.assertEqual(data["counterexample"]["input"], {"n": 41})
        self.assertEqual(before, self.db.read_bytes())
        self.model.assert_not_called()
        self.assertIn("No applicable", self.cli(self.db, "red-team", "--checks-only"))

    def test_adaptive_reserves_room_before_expansion_and_resumes_in_order(self):
        self.review = "challenged"
        plan = self.cli(
            "investigate",
            "Question",
            "--swarm",
            "adaptive",
            "--red-team",
            "--plan",
            "--max-calls",
            "10",
            "--json",
        )
        self.assertEqual(plan["researcher_limit"], 3)
        self.model.assert_not_called()
        partial = self.cli(
            "investigate",
            "Question",
            "--swarm",
            "adaptive",
            "--red-team",
            "--max-calls",
            "10",
            "--steps",
            "7",
            "--database",
            self.db,
            "--red-team-model",
            "critic",
            "--json",
        )
        self.assertEqual(len(partial["settings"]["delegations"]), 1)
        self.assertEqual(partial["red_team"]["calls"], 1)
        self.assertEqual(partial["red_team"]["status"], "incomplete")
        self.models["critic:latest"] = "changed"
        with self.assertRaises(SystemExit):
            self.cli(self.db, "resume")
        self.models["critic:latest"] = "c"
        final = self.cli(self.db, "resume", "--json")
        self.assertEqual(final["state"], "complete")
        self.assertEqual(len(final["attempts"]), 10)
        self.assertEqual(final["attempts"][:7], partial["attempts"])
        self.assertEqual(final["red_team"]["status"], "needs review")
        self.assertEqual(final["attempts"][-1]["stage"], "synthesis")
        self.assertEqual(self.cli(self.db, "resume", "--json"), final)
        self.assertEqual(self.model.call_count, 10)

    def test_failed_challenges_charge_cap_and_cannot_be_skipped(self):
        def fail(stage, *args):
            if stage == "red_team":
                raise TimeoutError()
            return self.reply(stage, *args)

        self.model.side_effect = fail
        with self.assertRaises(SystemExit):
            self.investigate("--red-team", "light", "--red-team-calls", "2")
        self.assertEqual(self.cli(self.db, "status", "--json")["state"], "needs attention")
        with self.assertRaises(SystemExit):
            self.cli(self.db, "resume", "--json")
        result = self.cli(self.db, "status", "--json")
        self.assertEqual(result["state"], "budget exhausted")
        self.assertEqual(result["red_team"]["calls"], 2)
        self.assertEqual(result["red_team"]["status"], "incomplete")
        self.assertNotIn("synthesis", [a["stage"] for a in result["attempts"]])
        self.assertEqual(self.model.call_count, 6)

    def test_deep_standalone_review_targets_a_saved_synthesis(self):
        base = self.investigate(question="Could this effect be confounded?")
        self.assertNotIn("red_team", base)
        self.assertEqual(base["total"], 5)
        self.model.reset_mock()
        self.objection = "no_objection"
        data = self.cli(
            self.db,
            "red-team",
            "--campaign",
            "1",
            "--intensity",
            "deep",
            "--model",
            "critic",
            "--json",
        )
        self.assertEqual(data["total"], 5)
        self.assertEqual(data["red_team"]["status"], "no objection raised")
        self.assertTrue(all(c.args[0] == "red_team" for c in self.model.call_args_list))
        self.assertIn("synthesis only", str(self.model.call_args_list[0].args[2]))
        self.assertNotIn("synthesis only", str(self.model.call_args_list[2].args[2]))
        self.assertEqual(base, self.cli(self.db, "status", "1", "--json"))
        self.assertIn("Challenging synthesis C1", self.cli(self.db, "status", "2"))

    def test_exploration_and_loop_replay_detect_tampering(self):
        for command in ("explore", "loop"):
            db = Path(command + ".sqlite")
            self.cli(command, ROOT / "examples/loop.csv", "--database", db, "--output", "y")
            checks = self.cli(db, "red-team", "--checks-only", "--json")
            self.assertIn("matched", checks["checks"]["replays"][0])
            with closing(sqlite3.connect(db)) as conn, conn:
                if command == "loop":
                    self.assertIn("Decimal cross-check", checks["checks"]["replays"][1])
                    sample, state = experiment_loop.load(conn)
                    state["final"]["result"]["rmse"] += 1
                    with self.assertRaisesRegex(ValueError, "disagrees with saved rmse"):
                        red_team.crosscheck_holdout(sample, state)
                conn.execute("UPDATE evidence SET finding='forged'")
            with self.assertRaises(SystemExit):
                self.cli(db, "red-team", "--checks-only")
        self.model.assert_not_called()

    def test_explore_red_team_sees_aggregates_and_no_source_path(self):
        data = self.cli(
            "explore",
            ROOT / "examples/loop.csv",
            "--red-team",
            "light",
            "--model",
            "local",
            "--agents",
            "2",
            "--json",
        )
        self.assertTrue(data["campaign"]["red_team"]["checks"]["replays"])
        messages = next(c.args[2] for c in self.model.call_args_list if c.args[0] == "red_team")
        self.assertNotIn("loop.csv", str(messages))
        self.assertNotIn("5.5542", str(messages))

    def test_research_challenge_precedes_novelty_and_is_separate_from_evidence(self):
        data = self.cli(
            "research",
            "What explains these colors?",
            "--offline",
            "--red-team",
            "light",
            "--red-team-model",
            "critic",
            "--database",
            self.db,
            "--json",
        )
        self.assertEqual(data["outcome"], "open")
        self.assertEqual(data["red_team"]["status"], "needs review")
        self.assertEqual(data["children"]["red_team"], 1)
        self.assertEqual(data["events"][-2]["stage"], "red_team")
        self.assertEqual(self.model.call_count, 1)
        self.assertEqual(self.cli(self.db, "research", "--status", "1", "--json"), data)
        with self.assertRaises(SystemExit):
            self.cli(self.db, "research", "--resume", "1", "--red-team")

    def test_research_resume_checks_challenger_digest_before_first_attempt(self):
        partial = self.cli(
            "research",
            "Why?",
            "--offline",
            "--red-team",
            "light",
            "--red-team-model",
            "critic",
            "--steps",
            "2",
            "--database",
            self.db,
            "--json",
        )
        self.assertEqual(partial["next"], "red_team")
        self.models["critic:latest"] = "different"
        with self.assertRaises(SystemExit):
            self.cli(self.db, "research", "--resume", "1")
        self.model.assert_not_called()
        self.models["critic:latest"] = "c"
        result = self.cli(self.db, "research", "--resume", "1", "--json")
        self.assertEqual(result["state"], "complete")
        self.assertEqual(result["red_team"]["calls"], 1)

    def test_no_silent_budget_overrun_or_invalid_decisions(self):
        for opts in (
            ["--red-team", "deep", "--max-calls", "9"],
            ["--red-team", "--red-team-calls", "2"],
            ["--red-team-model", "critic"],
            ["--red-team", "--red-team-model", "remote-cloud"],
        ):
            with self.assertRaises(SystemExit):
                self.investigate(*opts)
        self.model.assert_not_called()
        response = {
            "done": True,
            "message": {
                "content": json.dumps(
                    {
                        "decision": "proved",
                        "critique": "yes",
                        "witness": "none",
                        "next_test": "done",
                    }
                )
            },
        }
        with self.assertRaises(ValueError):
            research.parse_response("red_team", response)
