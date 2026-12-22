import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import chdir, closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/eql/scripts"))
import data_store
import eql
import exploration
import exploration_stats
import research

EXAMPLE = ROOT / "examples/measurements.csv"


class ExplorationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.object(exploration.prior_art, "progress"))
        self.api = self.enterContext(
            patch.object(research, "local_api", side_effect=AssertionError("unexpected model call"))
        )
        self.db = Path("trial.sqlite")

    def args(self, source, *opts):
        parser = exploration.standalone(eql.required, eql.positive)
        return parser.parse_args([str(source), "--database", str(self.db), "--json", *opts])

    def start(self, source, *opts):
        return json.loads(exploration.start(self.args(source, *opts), eql.create))

    def cli(self, *args):
        result = eql.run(eql.arguments().parse_args([str(self.db), *args]))
        return json.loads(result) if "--json" in args else result

    def file(self, lines):
        p = Path("source.csv")
        p.write_text("\n".join(lines) + "\n")
        return p

    def test_numeric_screen_replay_after_source_and_snapshot_removal(self):
        entry = data_store.add(EXAMPLE, "noisy")
        run = self.start("@noisy", "--budget", "1")
        self.assertEqual(run["origin"]["dataset"], "@noisy:1")
        self.assertEqual(run["origin"]["sha256"], entry["sha256"])
        self.assertEqual((run["train"], run["test"]), (10, 4))
        self.assertEqual(len(run["checks"]), 1)
        check = run["checks"][0]
        self.assertEqual((check["effect"], check["model"]["degree"]), ("supports", 2))
        self.assertGreater(check["gain"], 0.99)
        self.assertIn("1 of 1", self.cli("report"))
        data_store.location(entry["sha256"]).unlink()
        self.assertTrue(self.cli("explore", "--replay", "--json")["replayed"])
        self.cli("export", "saved")
        exported = json.loads(Path("saved/exploration.json").read_text())
        self.assertEqual(exported["checks"], run["checks"])
        self.assertNotIn("sample", exported)
        self.assertIn("Dataset exploration", Path("saved/report.md").read_text())
        self.api.assert_not_called()

    def test_demo_exposes_a_failed_proxy_and_unusual_sensor(self):
        result = self.start(ROOT / "examples/exploration.csv", "--budget", "5")
        self.assertEqual(len(result["checks"]), 5)
        signal, proxy, _, sensor, _ = result["checks"]
        self.assertGreater(signal["gain"], 0.99)
        self.assertLess(proxy["gain"], 0)
        self.assertEqual(proxy["effect"], "challenges")
        self.assertEqual(result["columns"]["sensor"]["examples"], [6])
        self.assertEqual(sensor["examples"], [28])
        with closing(sqlite3.connect(self.db)) as db:
            context = exploration.context(db)
            self.assertEqual(context["columns"][3]["training_flagged_row_ids"], [6])
            self.assertEqual(context["checks"][3]["test_flagged_row_ids"], [28])
            self.assertNotIn("examples", context["columns"][3])

    def test_training_choices_invariant_to_withheld_values(self):
        training = ["x,y,split", *[f"{i},{2 * i + 3},train" for i in range(15)]]
        plans = []
        for k in [2, -50]:
            file = self.file([*training, *[f"{i},{k * i + 3},test" for i in range(15, 20)]])
            data = exploration_stats.sample(self.args(file))
            plans.append(exploration_stats.plan(data))
        self.assertEqual(*plans)
        out = self.start(file, "--budget", "1")["checks"][0]
        self.assertEqual(out["model"]["degree"], 1)
        self.assertEqual(out["effect"], "challenges")
        self.assertLess(out["gain"], 0.2)

    def test_exact_repeats_cannot_manufacture_validation(self):
        file = self.file(["x,y", *[f"{i},{i + 1}" for i in range(9)], "1,2", "1,2", "2,3"])
        run = self.start(file, "--output", "y")
        check = run["checks"][0]
        self.assertEqual(check["duplicates"], 3)
        self.assertEqual(check["effect"], "inconclusive")
        self.assertEqual(check["n"], 0)

    def test_anomalies_missing_and_text_columns(self):
        file = self.file(
            [
                "name,y",
                *[f"private,{x}" for x in ["1", "", 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 1000]],
            ]
        )
        run = self.start(file)
        self.assertEqual(run["columns"]["y"]["excluded"], 1)
        self.assertEqual(run["checks"][0]["examples"], [15])
        self.assertEqual(run["checks"][0]["effect"], "supports")
        self.assertNotIn(b"private", self.db.read_bytes())

    def test_ordered_sample_capacity_and_focus(self):
        file = self.file(["y,id,x", *[f"{i + 1},{i},{i}" for i in range(6000)]])
        first = exploration_stats.sample(self.args(file, "--columns", "y,x", "--output", "y"))
        second = exploration_stats.sample(self.args(file, "--columns", "y,x", "--output", "y"))
        self.assertEqual(first, second)
        self.assertEqual(len(first["train"]) + len(first["test"]), 4096)
        self.assertLess(first["train"][-1][0], first["test"][0][0])
        check = exploration_stats.evaluate(first)["checks"][0]
        self.assertEqual(check["model"]["x"], 1)
        self.assertIn("x predicts y", check["claim"])

    def test_bad_inputs_fail_without_notebook(self):
        for opts in [
            ("--min-gain", "nan"),
            ("--budget", "21"),
            ("--columns", "x,x"),
            ("--min-test", "9"),
            ("--output", "unknown"),
        ]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.start(EXAMPLE, *opts)
        for source in ["gs://bucket/trial.csv", self.file(["v", *(["text"] * 16)])]:
            with self.assertRaises(ValueError):
                self.start(source)
        self.assertFalse(self.db.exists())

    def test_tamper_detection(self):
        self.start(EXAMPLE)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE evidence SET effect='challenges' WHERE id=1")
        with self.assertRaisesRegex(ValueError, "E1"):
            self.cli("explore", "--replay")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE exploration SET sample='{}'")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.cli("explore", "--replay")

    def test_swarm_uses_aggregates_resumes_and_accounts(self):
        def response(stage, model, messages, config):
            prompt = json.loads(messages[-1]["content"])
            self.assertIn("exploration", prompt["notebook"])
            self.assertNotIn("hidden_text", str(messages))
            self.assertNotIn("trial.sqlite", str(messages))
            if stage == "research":
                self.assertNotIn("proposal", prompt)
                if "exclusively on unusual" in messages[0]["content"]:
                    self.assertNotIn("predicts", messages[1]["content"])
                    self.assertTrue(
                        all(
                            check["kind"] == "anomaly"
                            for check in prompt["notebook"]["exploration"]["checks"]
                        )
                    )
                result = {"candidate": "a guess", "argument": "see E1", "next_test": "replicate"}
            elif stage == "review":
                result = {
                    "decision": "challenged",
                    "critique": "small sample",
                    "next_test": "more data",
                }
            else:
                result = {
                    "answer": "inconclusive",
                    "limitations": "few rows",
                    "next_test": "replicate",
                }
            return result, {"prompt_eval_count": 20, "eval_count": 10}

        file = self.file(["x,y,label", *[f"{i},{i * i},hidden_text" for i in range(20)]])
        with (
            patch.dict(os.environ, {"EQL_MODEL": ""}),
            patch.object(research, "available_models", return_value={"local:latest": "123"}),
            patch.object(research, "generate", side_effect=response) as calls,
        ):
            result = self.start(
                file, "--swarm", "auto", "--steps", "2", "--usage", "--max-calls", "7"
            )
            self.assertEqual(result["campaign"]["state"], "paused")
            self.assertEqual(result["usage_report"]["totals"]["tokens"], 60)
            file.unlink()
            done = self.cli("resume", "--json")
            self.assertEqual(done["state"], "complete")
            self.assertEqual(done["memory"]["roles"], ["Patterns", "Anomalies", "Confounding"])
            self.assertEqual(calls.call_count, 7)
            self.assertEqual(self.cli("usage", "--json")["totals"]["tokens"], 210)
            self.assertIn("Confounding", self.cli("agents"))
            self.assertIn("A1 · started", self.cli("logs"))
            self.assertIn("inconclusive", self.cli("report"))
            self.assertEqual(self.cli("explore", "--replay", "--json")["checks"], result["checks"])
            self.assertEqual(calls.call_count, 7)
