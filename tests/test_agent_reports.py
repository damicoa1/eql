import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import chdir, closing
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / ".agents/skills/eql/scripts"
sys.path.insert(0, str(SCRIPTS))
import agent_reports
import campaign
import eql
import research


class AgentTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(tmp))
        self.db = Path(".eql/test.sqlite")
        self.db.parent.mkdir()
        self.cli("init", "--question", "Question", "--scope", "Scope", "--success", "Evidence")
        self.enterContext(patch.object(campaign.prior_art, "progress"))
        self.enterContext(
            patch.object(
                research, "available_models", return_value={"m:latest": "abc", "r:latest": "def"}
            )
        )
        self.model = self.enterContext(patch.object(research, "generate", side_effect=self.reply))
        self.decision = "challenged"

    def reply(self, stage, model, messages, settings):
        output = {k: "private result" for k in research.FIELDS[stage]}
        if stage == "review":
            output["decision"] = self.decision
        return output, {"prompt_eval_count": 100, "eval_count": 30}

    def cli(self, *argv):
        args = eql.arguments().parse_args([str(self.db), *argv])
        result = eql.run(args)
        return json.loads(result) if "--json" in argv else result

    def run_team(self, *args):
        return self.cli("run", "--model", "m", "--review-model", "r", *args, "--json")

    def test_fixed_team_and_default_report_are_unchanged(self):
        data = self.run_team()
        self.assertNotIn("usage_report", data)
        self.assertEqual(data["done"], 7)
        self.assertNotIn("swarm", data["settings"])
        self.assertEqual(self.run_team("--swarm", "2")["done"], 5)
        usage = self.cli("usage", "--brief", "--json")
        self.assertEqual(usage["campaign_count"], 2)
        self.assertEqual(usage["totals"]["tokens"], 12 * 130)
        self.assertNotIn("campaigns", usage)
        self.assertEqual(self.cli("usage", "--campaign", "1", "--json")["totals"]["calls"], 7)

    def test_auto_team_allocates_and_resumes_without_repeating_work(self):
        first = self.run_team("--swarm", "auto", "--agents", "4", "--steps", "5", "--usage", "full")
        self.assertEqual(
            first["memory"]["roles"], ["Analytical", "Counterexample", "Computational"]
        )
        self.assertEqual(first["usage_report"]["completed"], 5)
        self.assertNotIn("private result", str(self.model.call_args_list[4].args[2]))
        self.decision = "plausible"
        final = self.cli("resume", "--json", "--usage")
        self.assertEqual(final["total"], 7)
        self.assertEqual(final["attempts"][:5], first["attempts"])
        self.assertEqual(final["usage_report"]["totals"]["tokens"], 7 * 130)
        self.assertEqual(self.model.call_count, 7)
        events = self.cli("logs", "--agent", "A3", "--json")["events"]
        self.assertEqual([e["event"] for e in events], ["assigned", "started", "complete"])
        self.assertEqual(events[0]["reason"], "challenged")

    def test_adaptation_preserves_synthesis_and_respects_caps(self):
        self.decision = "unresolved"
        limited = self.run_team("--swarm", "auto", "--max-calls", "7")
        self.assertEqual(limited["memory"]["roles"][-1], "Decomposition")
        self.assertEqual(limited["done"], 7)
        self.assertEqual(limited["attempts"][-1]["stage"], "synthesis")
        self.decision = "plausible"
        self.assertEqual(self.run_team("--swarm")["total"], 5)
        with self.assertRaises(ValueError):
            self.run_team("--swarm", "2", "--agents", "2")

    def test_report_totals_and_agent_identifiers(self):
        self.run_team("--agents", "2", "--tokens", "400", "--timeout", "42")
        before = self.db.read_bytes()
        usage = self.cli("usage", "--full", "--rates", "1", "2", "--json")
        self.assertEqual(usage["models"]["m"]["calls"], 3)
        self.assertEqual(usage["models"]["r"]["calls"], 2)
        self.assertEqual(usage["totals"]["api_usd"], 0)
        self.assertAlmostEqual(usage["totals"]["estimate_usd"], 0.0008)
        agent = self.cli("agent", "r1", "--json")["agents"][0]
        self.assertEqual(
            (agent["model"], agent["digest"], agent["output_limit"], agent["timeout_seconds"]),
            ("r", "def", 400, 42),
        )
        self.assertEqual(agent["review_decision"], "challenged")
        self.assertEqual(
            [a["id"] for a in self.cli("agents", "--json")["agents"]],
            ["A1", "A2", "R1", "R2", "S1"],
        )
        self.assertNotIn("private result", self.cli("logs"))
        self.assertIn("private result", self.cli("agent", "a1", "--full"))
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(self.model.call_count, 5)
        with self.assertRaises(ValueError):
            self.cli("logs", "--agent", "A3")
        with self.assertRaises(ValueError):
            self.cli("usage", "--rates", "nan", "4")

    def test_private_rating_history_with_checked_evidence_link(self):
        self.run_team("--agents", "2", "--steps", "1")
        for agent in ("R1", "A8"):
            with self.assertRaises(ValueError):
                self.cli("rate", agent, "1", "--note", "too early")
        with self.assertRaises(ValueError):
            self.cli("rate", "A1", "3", "--note", "missing", "--evidence", "9")
        self.cli("propose", "Claim", "--approach", "A")
        self.cli("check", "1", "supports", "OK", "--kind", "example", "--method", "hand check")
        self.cli("rate", "A1", "4", "--note", "private feedback", "--evidence", "1")
        self.cli("rate", "A1", "5", "--note", "revisited")
        record = self.cli("agent", "A1", "--json")
        self.assertEqual([r["score"] for r in record["agents"][0]["ratings"]], [4, 5])
        self.assertEqual(record["agents"][0]["ratings"][0]["evidence"], 1)
        self.cli("resume")
        self.run_team("--steps", "1")
        self.assertNotIn("private feedback", str(self.model.call_args_list))
        self.assertNotIn("private feedback", self.cli("report"))
        self.assertIn("private feedback", self.cli("status", "1", "--usage", "full"))

    def test_missing_counts_and_retry_kept_separate(self):
        self.model.side_effect = TimeoutError()
        self.run_team("--agents", "2", "--parallel", "1")
        self.model.side_effect = self.reply
        self.cli("resume")
        summary = self.cli("usage", "--rates", "1", "2", "--json")
        self.assertEqual(summary["retries"], 1)
        totals = summary["totals"]
        self.assertEqual((totals["calls"], totals["failed"], totals["incomplete_usage"]), (6, 1, 1))
        self.assertIsNone(totals["estimate_usd"])
        self.assertEqual(totals["tokens"], 650)
        self.assertIn("partial", self.cli("usage"))

    def test_rejected_output_still_records_tokens(self):
        self.model.side_effect = None
        with (
            patch.object(research, "generate", REAL_GENERATE),
            patch.object(
                research,
                "local_api",
                return_value={
                    "done": True,
                    "message": {"content": "invalid"},
                    "prompt_eval_count": 231,
                    "eval_count": 77,
                },
            ),
        ):
            self.run_team("--steps", "1")
        totals = self.cli("usage", "--json")["totals"]
        self.assertEqual((totals["failed"], totals["tokens"]), (1, 308))

    def test_interrupted_and_running_time_are_unknown(self):
        self.run_team("--steps", "1")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE attempt SET finished=NULL,output=NULL,usage=NULL")
        with (
            campaign.exclusive(self.db),
            patch.object(agent_reports.time, "sleep", side_effect=KeyboardInterrupt),
            patch("builtins.print"),
        ):
            self.assertEqual(self.cli("usage", "--json")["totals"]["running"], 1)
            self.assertIn("Stopped watching", self.cli("agents", "--watch"))
        totals = self.cli("usage", "--json")["totals"]
        self.assertEqual(totals["interrupted"], 1)
        self.assertIsNone(totals["tokens"])
        self.assertIsNone(totals["call_seconds"])
        self.cli("resume")
        self.assertEqual(self.cli("usage", "--json")["totals"]["missing_time"], 1)

    def test_history_skips_copies_and_bad_files(self):
        self.run_team("--steps", "2")
        shutil.copyfile(self.db, self.db.with_name("copy.db"))
        self.db.with_name("invalid.sqlite").write_text("not a database")
        history, copies, skipped = agent_reports.history(None, None)
        self.assertEqual((len(history), copies, len(skipped)), (1, 1, 1))
        self.assertEqual(agent_reports.summarize(history, False)["totals"]["calls"], 2)

    def test_setup_persists_only_by_request(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIn("m:latest", agent_reports.setup([]))
            self.assertFalse(campaign.model_file().exists())
            with self.assertRaises(ValueError):
                agent_reports.setup(["--model", "missing"])
            agent_reports.setup(["--model", "m"])
            result = self.cli("run", "--steps", "1", "--json")
            self.assertEqual(result["settings"]["model"], "m")

    def test_overlap_is_not_billed_as_extra_elapsed_time(self):
        calls = [
            {
                "started": f"2026-01-01T00:00:{s:02d}+00:00",
                "finished": f"2026-01-01T00:00:{e:02d}+00:00",
                "seconds": e - s,
            }
            for s, e in [(0, 10), (1, 3), (7, 12), (18, 20)]
        ]
        self.assertEqual(agent_reports.active_seconds(calls), 14)


REAL_GENERATE = research.generate
