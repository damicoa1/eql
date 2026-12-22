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
import adaptive
import agent_evals
import campaign
import eql
import evaluation_cases as suite
import research


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(patch.dict(os.environ, {"EQL_MODEL": ""}))
        self.models = {"base:latest": "a", "pro:latest": "b"}
        self.enterContext(patch.object(research, "available_models", return_value=self.models))
        self.api = self.enterContext(patch.object(research, "local_api", side_effect=self.respond))
        self.answers = {c.id: c.accepted[-1] for c in suite.CASES}
        self.confidence = 80

    def respond(self, endpoint, timeout, body):
        self.assertEqual(endpoint, "chat")
        self.assertEqual(body["options"]["temperature"], 0)
        self.assertEqual(body["options"]["num_predict"], 256)
        self.assertNotIn("tools", body)
        system, question = body["messages"]
        self.assertEqual(system["content"], suite.SYSTEM)
        case = next(c for c in suite.CASES if c.question == question["content"])
        for field in ("accepted", "explanation", "private notebook", "prior_work", "selection"):
            self.assertNotIn(field, json.dumps(body))
        return {
            "done": True,
            "message": {
                "content": json.dumps(
                    {"answer": self.answers[case.id], "confidence": self.confidence}
                )
            },
            "prompt_eval_count": 20,
            "eval_count": 5,
        }

    def cli(self, *args):
        out = io.StringIO()
        with patch.object(sys, "argv", ["eql", *map(str, args)]), redirect_stdout(out):
            eql.main()
        return json.loads(out.getvalue()) if "--json" in args else out.getvalue()

    def evaluate(self, *args):
        return self.cli("eval", *args, "--json")

    def plan(self, *options):
        return self.cli(
            "investigate", "Question", "--swarm", "adaptive", "--plan", *options, "--json"
        )["settings"]

    def reply(self, stage, model, messages, settings):
        self.assertNotIn("B1", str(messages))
        self.assertNotIn("brier", str(messages))
        self.assertNotIn("accepted", str(messages))
        result = dict.fromkeys(research.FIELDS[stage], "proposal")
        if stage == "review":
            result["decision"] = "plausible"
        return result, {}

    def test_case_keys_and_strict_response_types(self):
        cases = {c.id: c for c in suite.CASES}
        self.assertEqual(len(cases), 12)
        self.assertEqual(
            [cases["R" + str(i)].accepted[0] for i in range(1, 5)],
            [45 + 38 - (80 - 12), 12000 * 9 // 16, 3 + 3, 90 * 100 // 180],
        )
        self.assertEqual([cases["D" + str(i)].accepted[0] for i in range(1, 5)], [2, 4, 1, 3])
        self.assertEqual(cases["C1"].accepted, (0,))
        self.assertEqual(cases["C2"].accepted, (12,))
        self.assertEqual(
            cases["C3"].accepted,
            tuple(
                n
                for n in range(1, 31)
                if any((n * n + n + 11) % d == 0 for d in range(2, n * n + n + 11))
            ),
        )
        self.assertEqual(cases["C4"].accepted, (0,))
        for answer, confidence in ((True, 90), ("2", 90), (2, 0.5), (2, True), (2, 101), (2, -1)):
            with self.assertRaises(ValueError):
                suite.parse(
                    {
                        "done": True,
                        "message": {
                            "content": json.dumps({"answer": answer, "confidence": confidence})
                        },
                    }
                )

    def test_blind_pause_resume_calibration_regrade_and_cost(self):
        self.assertEqual(self.evaluate(), [])
        self.assertFalse(agent_evals.catalog_path().exists())
        self.answers["R1"] = -1
        partial = self.evaluate("run", "--model", "pro", "--steps", "3")
        self.assertEqual(partial["state"], "paused")
        self.assertEqual(partial["overall"]["correct"], 2)
        self.assertEqual(agent_evals.catalog_path().stat().st_mode & 0o777, 0o600)
        with self.assertRaises(SystemExit):
            self.evaluate("use", "B1")
        final = self.evaluate("resume", "B1")
        self.assertEqual(final["overall"]["correct"], 11)
        self.assertAlmostEqual(final["overall"]["brier"], (11 * 0.04 + 0.64) / 12)
        self.assertAlmostEqual(final["overall"]["calibration_gap"], 0.8 - 11 / 12)
        self.assertEqual(final["domains"]["counterexamples"]["correct"], 4)
        self.assertNotIn("cases", final)
        self.models.clear()
        self.assertEqual(final, self.evaluate("resume", "B1"))
        shown = self.evaluate("show", "b1", "--rates", "1", "10")
        self.assertEqual(len(shown["cases"]), 12)
        self.assertFalse(shown["cases"][0]["correct"])
        self.assertEqual(shown["usage"]["tokens"], 300)
        self.assertEqual(shown["usage"]["api_usd"], 0)
        self.assertAlmostEqual(shown["usage"]["estimate_usd"], 0.00084)
        self.assertIn("Brier", self.cli("eval", "show", "B1"))
        self.assertEqual(self.api.call_count, 12)
        self.assertEqual(self.evaluate("usage")["usage"]["tokens"], 300)
        self.assertEqual(self.cli("usage", "--json")["totals"]["calls"], 0)

    def test_no_witness_strategy_cannot_hide_behind_half_credit(self):
        self.answers.update(dict.fromkeys(("C1", "C2", "C3", "C4"), 0))
        card = self.evaluate("run", "--model", "pro")
        counters = card["domains"]["counterexamples"]
        self.assertEqual(counters["correct"], 2)
        self.assertEqual(counters["witnesses"], {"correct": 0, "attempted": 2})
        self.assertEqual(counters["true_claims"], {"correct": 2, "attempted": 2})
        self.assertIn("Witnesses found 0/2", self.cli("eval"))

    def test_digest_pinning_lock_and_integrity(self):
        self.evaluate("run", "--model", "pro", "--steps", "1")
        self.models["pro:latest"] = "replacement"
        with self.assertRaises(SystemExit):
            self.evaluate("resume", "B1")
        self.models["pro:latest"] = "b"
        with (
            campaign.exclusive(agent_evals.catalog_path().parent / "B1"),
            self.assertRaises(SystemExit),
        ):
            self.evaluate("resume", "B1")
        self.assertEqual(self.api.call_count, 1)
        self.evaluate("resume", "B1")
        self.evaluate("use", "B1")
        with patch.object(suite, "SUITE", "changed"), self.assertRaises(SystemExit):
            self.evaluate("show", "B1")
        with closing(sqlite3.connect(agent_evals.catalog_path())) as db, db:
            db.execute("UPDATE evaluation SET payload='{}'")
        with self.assertRaises(SystemExit):
            self.plan()
        self.evaluate("disable", "B1")
        self.assertEqual(agent_evals.profiles(), {})

    def test_failed_response_never_guides_selection(self):
        self.api.side_effect = None
        self.api.return_value = {"done": True, "done_reason": "length", "eval_count": 256}
        with self.assertRaises(SystemExit):
            self.evaluate("run", "--model", "pro", "--steps", "1")
        self.api.side_effect = self.respond
        with self.assertRaises(SystemExit):
            self.evaluate("resume", "B1")
        result = self.evaluate("show", "B1", "--rates", "1", "1")
        self.assertEqual(result["state"], "incomplete")
        self.assertEqual(result["overall"]["valid"], 11)
        self.assertEqual(result["usage"]["output_tokens"], 311)
        self.assertIsNone(result["usage"]["estimate_usd"])
        self.assertAlmostEqual(result["overall"]["brier"], 0.04)
        with self.assertRaises(SystemExit):
            self.evaluate("use", "B1")
        self.evaluate("run", "--model", "base")
        with self.assertRaises(SystemExit):
            self.evaluate("compare", "B1", "B2")

    def test_interrupted_reservation_is_not_repeated(self):
        self.api.side_effect = KeyboardInterrupt
        with self.assertRaises(SystemExit):
            self.evaluate("run", "--model", "pro")
        self.assertEqual(self.evaluate("show", "B1")["state"], "pending")
        self.api.side_effect = self.respond
        with self.assertRaises(SystemExit):
            self.evaluate("resume", "B1")
        self.assertEqual(self.api.call_count, 12)
        self.assertEqual(self.evaluate("usage")["usage"]["interrupted"], 1)
        self.assertEqual(self.evaluate("show", "B1")["cases"][1]["case"], "R2")

    def test_only_enabled_profiles_change_adaptive_routing_and_resume_is_frozen(self):
        original = self.plan()
        self.evaluate("run", "--model", "pro")
        self.assertEqual(self.plan(), original)
        self.evaluate("use", "B1")
        selected = self.plan()
        self.assertEqual(selected["model"], "pro:latest")
        self.assertEqual(self.plan("--model", "base")["model"], "base")
        self.assertEqual(
            selected["selection"]["Analytical"]["research"]["evaluation"]["domain"], "reasoning"
        )
        self.assertEqual(
            selected["selection"]["Analytical"]["review"]["evaluation"]["domain"], "counterexamples"
        )
        self.assertEqual(
            selected["selection"]["Coordinator"]["synthesis"]["evaluation"]["domain"], "overall"
        )
        self.assertNotIn("accepted", str(selected))
        with patch.object(research, "generate", side_effect=self.reply):
            self.cli(
                "investigate",
                "Question",
                "--swarm",
                "adaptive",
                "--database",
                "new.sqlite",
                "--steps",
                "1",
            )
            self.evaluate("disable", "B1")
            self.assertEqual(self.plan(), original)
            resumed = self.cli("new.sqlite", "resume", "--json")
            self.assertEqual(resumed["settings"]["selection"], selected["selection"])
            self.assertEqual(
                self.cli("new.sqlite", "agent", "A1", "--json")["agents"][0]["evaluation"]["id"],
                "B1",
            )
            with patch.object(
                agent_evals, "profiles", side_effect=AssertionError("unexpected routing")
            ):
                self.cli("new.sqlite", "run", "--swarm", "auto", "--model", "base")
        self.assertEqual(self.api.call_count, 12)

    def test_role_specific_comparison_replacement_and_untested_fallback(self):
        self.confidence = 100
        for case in suite.CASES:
            self.answers[case.id] = case.accepted[0] if case.domain == "design" else -1
        self.evaluate("run", "--model", "base")
        self.evaluate("use", "B1")
        route = self.plan()["selection"]["Analytical"]["research"]
        self.assertIn("unevaluated", route["reason"])
        self.assertEqual(route["evaluated_alternative"]["id"], "B1")
        self.answers = {c.id: c.accepted[0] if c.domain != "design" else -1 for c in suite.CASES}
        self.evaluate("run", "--model", "pro")
        self.evaluate("use", "B2")
        comparison = self.evaluate("compare", "B1", "B2")
        self.assertEqual([c["overall"]["correct"] for c in comparison], [4, 8])
        self.assertEqual(self.plan()["model"], "pro:latest")
        cfg = {
            "_pool": adaptive.pool(type("Args", (), {"model": None, "review_model": None}), None),
            "tokens": 384,
        }
        adaptive.configure(cfg, {"loop": "active"})
        self.assertEqual(cfg["model"], "base:latest")
        self.assertEqual(
            cfg["selection"][adaptive.LOOP]["research"]["evaluation"]["domain"], "design"
        )
        self.evaluate("run", "--model", "pro")
        self.evaluate("use", "B3")
        self.assertEqual(agent_evals.profiles()["b"]["id"], "B3")
        self.assertFalse(self.evaluate("show", "B2")["enabled"])
        self.models["pro:latest"] = "replaced"
        self.assertNotIn(
            "evaluation", self.plan("--model", "pro")["selection"]["Analytical"]["research"]
        )

    def test_evaluate_saved_agent_uses_only_pinned_model(self):
        with patch.object(research, "generate", side_effect=self.reply):
            self.cli(
                "investigate",
                "private notebook",
                "--model",
                "base",
                "--review-model",
                "pro",
                "--database",
                "old.sqlite",
            )
        before = Path("old.sqlite").read_bytes()
        result = self.evaluate(
            "run", "--agent", "r1", "--campaign", "1", "--database", "old.sqlite"
        )
        self.assertEqual(result["model"], "pro")
        self.assertEqual(result["agent"]["stage"], "review")
        self.assertNotIn("private notebook", str(result))
        self.assertEqual(before, Path("old.sqlite").read_bytes())
        self.models["pro:latest"] = "different"
        with self.assertRaises(SystemExit):
            self.evaluate("run", "--agent", "r1", "--database", "old.sqlite")
        self.assertEqual(self.api.call_count, 12)

    def test_bad_options_never_generate(self):
        for argv in (
            ["--model", "unknown"],
            ["--model", "base", "--rates", "-1", "1"],
            ["--model", "base", "--timeout", "601"],
            ["--agent", "a1"],
            ["--database", "file"],
        ):
            with self.assertRaises(SystemExit):
                self.evaluate("run", *argv)
        self.assertFalse(agent_evals.catalog_path().exists())
        self.api.assert_not_called()
