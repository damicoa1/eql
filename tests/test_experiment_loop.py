import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import chdir, closing, redirect_stderr
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/eql/scripts"))
import campaign
import eql
import experiment_loop
import loop_stats
import research

EXAMPLE = ROOT / "examples/loop.csv"


class LoopTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.api = self.enterContext(
            patch.object(research, "local_api", side_effect=AssertionError("unexpected model call"))
        )
        self.db = Path("test.sqlite")

    def start(self, *options, source=EXAMPLE):
        parser = experiment_loop.standalone(eql.required, eql.positive)
        args = parser.parse_args([str(source), "--database", str(self.db), "--json", *options])
        return json.loads(experiment_loop.start(args, eql.create))

    def cli(self, *args):
        result = eql.run(eql.arguments().parse_args([str(self.db), *args]))
        return json.loads(result) if "--json" in args else result

    def loop(self, *args):
        return self.cli("loop", *args, "--json")

    def file(self, train, test):
        path = Path("data.csv")
        path.write_text(
            "a,b,split\n"
            + "".join(
                f"{x},{y},{s}\n" for s, rows in [("train", train), ("test", test)] for x, y in rows
            )
        )
        return path

    def test_closed_loop_pauses_before_one_final_test_and_replays_without_source(self):
        source = Path("local.csv")
        source.write_bytes(EXAMPLE.read_bytes())
        with patch.object(loop_stats, "validate", wraps=loop_stats.validate) as validate:
            first = self.start("--steps", "1", "--budget", "6", source=source)
            self.assertEqual(first["state"], "searching")
            self.assertIsNone(first["final"])
            source.unlink()
            frozen = self.loop("--resume", "--steps", "4")
            self.assertEqual(frozen["state"], "frozen")
            self.assertEqual(frozen["frozen"], "T5")
            self.assertEqual(len({r["choice"] for r in frozen["rounds"]}), 5)
            validate.assert_not_called()
            final = self.loop("--resume")
            self.assertEqual(final["state"], "complete")
            self.assertEqual(final["final"]["choice"], frozen["frozen"])
            self.assertGreater(final["final"]["result"]["gain"], 0.96)
            self.assertEqual(self.loop("--resume"), final)
            self.assertEqual(validate.call_count, 1)
        self.assertTrue(self.loop("--replay")["replayed"])
        self.assertIn("6 of 6", self.cli("report"))
        self.cli("export", "out")
        self.assertEqual(json.loads(Path("out/loop.json").read_text())["rounds"], final["rounds"])
        self.assertNotIn("sample", final)
        self.api.assert_not_called()

    def test_holdout_changes_cannot_steer_research(self):
        train = [(x, x * x + 1) for x in range(-8, 9)]
        trials = []
        for multiplier in [1, -1]:
            self.db = Path(f"trial-{multiplier}.sqlite")
            trial = self.start(
                "--budget",
                "10",
                source=self.file(train, [(x, multiplier * x * x + 1) for x in (9, 10, 11)]),
            )
            self.assertEqual(trial["rounds"][0]["direction"], "curve")
            self.assertEqual(trial["frozen"], "T2")
            self.assertEqual(len(trial["rounds"]), 2)
            trials.append(trial)
        self.assertEqual(trials[0]["rounds"], trials[1]["rounds"])
        self.assertEqual(
            [t["final"]["result"]["effect"] for t in trials], ["supports", "challenges"]
        )

    def test_no_qualifying_model_leaves_holdout_unused(self):
        with patch.object(loop_stats, "validate", side_effect=AssertionError("leaked test labels")):
            result = self.start("--min-gain", "1", "--budget", "4")
            self.assertIsNone(result["final"])
            self.assertIsNone(result["frozen"])
            self.assertIn("Holdout unused", result["reason"])
            self.assertTrue(self.loop("--replay")["replayed"])

    def test_duplicate_and_incomplete_test_rows_cannot_pass(self):
        path = self.file([(x, 3 * x) for x in range(12)], [(3, 9), (12, 36), (12, 36), (1, "")])
        result = self.start(source=path)["final"]["result"]
        self.assertEqual(result["n"], 1)
        self.assertEqual(result["effect"], "inconclusive")

    def test_invalid_limits_fail_before_notebook_creation(self):
        for flags in [
            ("--budget", "1"),
            ("--min-gain", "nan"),
            ("--max-calls", "4"),
            ("--min-test", "1025"),
            ("--output", "missing"),
            ("--swarm", "auto", "--tokens", "1"),
        ]:
            with self.subTest(opts=flags), self.assertRaises(ValueError):
                self.start(*flags)
        with self.assertRaises(ValueError):
            self.start(source="gs://private/secret.csv")
        self.assertFalse(self.db.exists())

    def test_tamper_detection_and_exclusive_lock(self):
        self.start("--steps", "1")
        with campaign.exclusive(self.db), self.assertRaisesRegex(ValueError, "another coordinator"):
            self.loop("--resume")
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE evidence SET finding='forged'")
        with self.assertRaisesRegex(ValueError, "E1"):
            self.loop("--resume")
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE experiment_loop SET sample='{}'")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.loop("--replay")

    def models(self):
        self.enterContext(
            patch.object(research, "installed", return_value={"planner": "a", "critic": "b"})
        )
        self.api.side_effect = self.respond

    def respond(self, endpoint, timeout, payload):
        self.assertEqual(endpoint, "chat")
        fields = payload["format"]["properties"]
        context = json.loads(payload["messages"][1]["content"])
        for secret in ("test.sqlite", "loop.csv", "sha256", "holdout_value"):
            self.assertNotIn(secret, str(context))
        self.assertNotIn("test", context)
        if "candidate" in fields:
            self.assertEqual(payload["model"], "planner")
            menu = fields["candidate"]["enum"]
            self.assertEqual(menu, list(context["menu"]))
            if context["recent"]:
                self.assertEqual(context["recent"][-1]["direction"], "combine")
                self.assertEqual(menu[0], "T5")
            choice = "T5" if "T5" in menu else "T3"
            result = {
                "candidate": choice,
                "argument": "Alternative prediction",
                "next_test": "Compare inputs",
            }
        else:
            self.assertEqual(payload["model"], "critic")
            self.assertIn("folds", context)
            result = {
                "decision": "challenged",
                "critique": "Try another input",
                "next_test": "combine",
            }
        return {
            "done": True,
            "message": {"content": json.dumps(result)},
            "prompt_eval_count": 50,
            "eval_count": 20,
        }

    def test_agents_choose_experiments_from_a_bounded_menu_and_resume(self):
        self.models()
        partial = self.start(
            "--model",
            "planner",
            "--review-model",
            "critic",
            "--steps",
            "1",
            "--budget",
            "8",
            "--max-calls",
            "5",
            "--usage",
        )
        self.assertEqual(partial["usage_report"]["totals"]["calls"], 2)
        self.assertEqual(partial["rounds"][0]["choice"], "T3")
        with self.assertRaisesRegex(ValueError, "loop --resume"):
            self.cli("resume")
        result = self.loop("--resume", "--usage")
        self.assertEqual(result["limit"], 2)
        self.assertEqual(result["frozen"], "T5")
        self.assertEqual(result["usage_report"]["totals"]["tokens"], 280)
        self.assertEqual(self.cli("usage", "--json")["totals"]["calls"], 4)
        self.assertIn("R2", self.cli("agents"))
        self.assertIn("critic", self.cli("logs"))
        self.assertIn("challenged", self.cli("report"))
        self.assertTrue(self.loop("--replay")["replayed"])
        self.loop("--resume")
        self.assertEqual(self.api.call_count, 4)

    def test_invalid_model_reply_charged_with_deterministic_fallback(self):
        self.models()

        def invalid(*args):
            raw = self.respond(*args)
            raw["message"]["content"] = (
                raw["message"]["content"].replace("T3", "arbitrary()").replace("combine", "unknown")
            )
            return raw

        self.api.side_effect = invalid
        result = self.start(
            "--model", "planner", "--review-model", "critic", "--max-calls", "2", "--usage"
        )
        self.assertTrue(result["rounds"][0]["fallback"])
        self.assertEqual(result["rounds"][0]["choice"], "T1")
        self.assertEqual(result["usage_report"]["totals"]["failed"], 2)
        self.assertEqual(result["usage_report"]["totals"]["tokens"], 140)
        self.assertTrue(self.loop("--replay")["replayed"])

    def test_interruption_reuses_reserved_calls(self):
        self.models()

        def interrupt(endpoint, timeout, payload):
            if payload["model"] == "critic":
                raise KeyboardInterrupt
            return self.respond(endpoint, timeout, payload)

        self.api.side_effect = interrupt
        with self.assertRaises(KeyboardInterrupt):
            self.start("--model", "planner", "--review-model", "critic", "--max-calls", "2")
        self.assertEqual(self.loop()["rounds"], [])
        self.api.side_effect = AssertionError("no calls left")
        result = self.loop("--resume", "--usage")
        self.assertEqual(result["rounds"][0]["choice"], "T3")
        self.assertTrue(result["rounds"][0]["fallback"])
        self.assertEqual(result["usage_report"]["totals"]["interrupted"], 1)
        self.assertTrue(self.loop("--replay")["replayed"])
