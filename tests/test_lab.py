import argparse
import copy
import json
import math
import os
import shutil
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
import campaign
import eql
import instruments
import laboratory
import native
import scientist

TABLE = json.loads((ROOT / "examples/lab.json").read_text())


class ProtocolTests(unittest.TestCase):
    def test_validation_disjoint_and_finite(self):
        for data in [
            dict(TABLE, controls=["x", "x"]),
            dict(TABLE, output="x"),
            dict(TABLE, controls=["x;import"]),
            dict(TABLE, test=[[1, 9]]),
            dict(TABLE, test=[[5, float("nan")]]),
            dict(TABLE, test=[[True, 0]]),
            dict(TABLE, test=[[1001, 0]]),
            dict(TABLE, test=[]),
            dict(TABLE, test=[[5, 1], [5, 1]]),
            dict(TABLE, train=[[1, 1]]),
        ]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                instruments.Table(data)

    def test_analytic_predictions_and_energy(self):
        q, v = scientist.forecast({"x": -1}, 1.0, 0.0, 0.75)
        self.assertAlmostEqual(q, math.cos(0.75), places=7)
        self.assertAlmostEqual(v, -math.sin(0.75), places=7)
        self.assertAlmostEqual(scientist.energy({"x": -1}, q, v), 0.5, places=7)
        self.assertAlmostEqual(scientist.energy({"sign(x)/x^2": -1}, -2.0, 0), -0.5)
        self.assertIsNone(scientist.energy({"v": -1}, q, v))
        self.assertIsNone(
            scientist.evaluate({"sign(x)/x^2": -2}, scientist.features(("x",), (0.0,)))
        )

    def test_adapter_keeps_predictions_frozen_before_first_test(self):
        checkpoints = []

        class Recorder:
            controls = ("z",)
            output = "f"
            candidates = tuple((float(i),) for i in (-4, -3, -2, -1, 1, 2, 3, 4))
            tests = ((8.0,), (-9.0,))

            def measure(self, point):
                if point in self.tests:
                    assert checkpoints[-1]["phase"] == "validate"
                    assert len(checkpoints[-1]["predictions"]) == 2
                    assert checkpoints[-1]["freeze_hash"]
                return 4 * point[0]

        state = laboratory.initial(
            {"kind": "table", "data": {"controls": ["z"], "output": "f"}}, 10
        )
        run = laboratory.advance(
            state, Recorder(), lambda s: checkpoints.append(copy.deepcopy(s)), verbose=False
        )
        self.assertEqual(run["outcome"], "matched")
        self.assertEqual(run["model"], {"z": 4.0})
        self.assertEqual(len({c["freeze_hash"] for c in checkpoints if "freeze_hash" in c}), 1)

    def test_ambiguous_data_does_not_consult_holdout(self):
        data = {
            "controls": ["z"],
            "output": "y",
            "train": [[i, i] for i in range(1, 8)],
            "test": [[-1, 1]],
        }
        state = laboratory.initial({"kind": "table", "data": data}, 8)
        run = laboratory.advance(state, instruments.Table(data), lambda _: None, verbose=False)
        self.assertEqual(run["outcome"], "unresolved")
        self.assertEqual(run["validation"], [])
        self.assertNotIn("model", run)

    def test_symmetric_readings_retain_the_competing_law(self):
        data = {
            "controls": ["z"],
            "output": "f",
            "train": [[n, 4 * n] for n in (-3, -2, -1, 1, 2, 3)],
            "test": [[4, 16]],
        }
        state = laboratory.initial({"kind": "table", "data": data}, 10)
        laboratory.advance(state, instruments.Table(data), lambda _: None, verbose=False)
        self.assertEqual(state["outcome"], "unresolved")
        self.assertEqual(len(state["alternatives"]), 2)
        self.assertIn("f = 4 z", state["alternatives"])
        self.assertFalse(state["validation"])

    def test_active_choice_uses_disagreement(self):
        decision = scientist.choose(
            ("x",),
            [(9.0,), (-2.0,)],
            [{"input": [1.0], "value": 1.0}],
            [{"x": 1.0}, {"abs(x)": 1.0}],
        )
        self.assertEqual(decision["input"], [-2.0])


class NotebookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "test.sqlite"
        self.data = Path(tmp.name) / "data.json"
        self.data.write_text(json.dumps(TABLE))
        self.enterContext(patch.object(laboratory.prior_art, "progress"))
        self.compiler = self.enterContext(
            patch.object(native, "build", side_effect=AssertionError("unexpected Rust use"))
        )

    def lab(self, *args):
        parser = argparse.ArgumentParser()
        laboratory.options(parser, standalone=True)
        parsed = parser.parse_args([*map(str, args), "--database", str(self.db), "--json"])
        laboratory.prepare(parsed, eql.create)
        return json.loads(eql.run(parsed))

    def cli(self, *args):
        return eql.run(eql.arguments().parse_args([str(self.db), *map(str, args)]))

    def test_snapshot_pause_replay_export_and_no_rust(self):
        initial = self.lab("create", "--data", self.data)
        self.data.unlink()
        self.assertEqual(initial, self.lab("status"))
        first = self.lab("run", "--steps", 2)
        self.assertEqual(len(first["training"]), 2)
        with self.assertRaisesRegex(ValueError, "finish"):
            self.lab("reveal")
        paused = self.lab("run", "--steps", 2)
        self.assertEqual(paused["phase"], "validate")
        self.assertEqual(paused["validation"], [])
        result = self.lab("run")
        self.assertEqual(result["freeze_hash"], paused["freeze_hash"])
        self.assertEqual(result["training"][:2], first["training"])
        self.assertEqual(result["model"], {"1": 1.0, "x": 1.5})
        self.assertEqual(result["outcome"], "matched")
        self.assertEqual(result, self.lab("run"))
        self.assertTrue(self.lab("replay")["replayed"])
        self.assertEqual(result, self.lab("status"))
        with self.assertRaisesRegex(ValueError, "no simulator"):
            self.lab("reveal")
        export = self.db.parent / "export"
        self.cli("export", export)
        record = json.loads((export / "lab.json").read_text())
        self.assertEqual(record["training"], result["training"])
        self.assertNotIn("data", record)
        self.assertIn("1 of 8", self.cli("report"))
        self.assertIn("3/3 withheld", self.cli("report"))
        self.compiler.assert_not_called()

    def test_failed_test_is_never_used_to_refit(self):
        bad = copy.deepcopy(TABLE)
        bad["test"][0][1] += 3
        self.data.write_text(json.dumps(bad))
        run = self.lab("run", "--data", self.data)
        self.assertEqual(run["outcome"], "falsified")
        self.assertEqual(run["model"], {"1": 1.0, "x": 1.5})
        self.assertEqual(len(run["validation"]), 3)
        self.assertEqual(run["validation"][0]["error"], 3.0)
        self.assertIn("challenges", self.cli("report"))
        self.assertTrue(self.lab("replay")["replayed"])

    def test_budget_and_refusal_to_replace_configuration(self):
        with self.assertRaises(ValueError):
            self.lab("create", "--data", self.data, "--budget", 3)
        self.assertFalse(self.db.exists())
        result = self.lab("run", "--data", self.data, "--budget", 5)
        self.assertEqual(result["outcome"], "unresolved")
        self.assertEqual(len(result["training"]), 2)
        self.assertFalse(result["validation"])
        self.assertNotIn("record", result)
        with self.assertRaises(ValueError):
            self.lab("run", "--physics", "motion")
        with self.assertRaises(FileExistsError):
            self.lab("create")
        self.assertEqual(self.lab("status"), result)

    def test_failed_adapter_resumes_without_resampling(self):
        self.lab("create", "--data", self.data)
        original = instruments.Table.measure
        seen = []

        def fail(table, point):
            if seen:
                raise ValueError("offline")
            seen.append(point)
            return original(table, point)

        with (
            patch.object(instruments.Table, "measure", fail),
            self.assertRaisesRegex(ValueError, "offline"),
        ):
            self.lab("run")
        self.assertEqual(len(self.lab("status")["training"]), 1)
        self.assertEqual(self.lab("run")["outcome"], "matched")

    def test_checksum_and_lock(self):
        self.lab("create", "--data", self.data)
        with campaign.exclusive(self.db), self.assertRaisesRegex(ValueError, "active"):
            self.lab("run")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE lab_session SET record='{}'")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.lab("run")

    def test_synthetic_configuration_is_private_and_setup_is_lazy(self):
        state = self.lab("create", "--universe", "random", "--seed", 777)
        self.assertNotIn("seed", state)
        self.assertNotIn("mode", state)
        self.assertNotIn("777", self.cli("report"))
        self.compiler.assert_not_called()
        with self.assertRaisesRegex(ValueError, "finish"):
            self.lab("reveal")

    def test_existing_workflows_do_not_require_rust(self):
        for args in [
            ["research", "Unanswered question", "--offline"],
            ["lab", "run", "--data", str(self.data)],
        ]:
            result = subprocess.run(
                [
                    sys.executable,
                    SCRIPTS / "eql.py",
                    *args,
                    "--database",
                    self.db.parent / (args[0] + ".sqlite"),
                    "--json",
                ],
                capture_output=True,
                text=True,
                env={**os.environ, "PATH": "", "EQL_MODEL": ""},
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["state"], "complete")


@unittest.skipUnless(shutil.which("rustc"), "Rust lab needs rustc")
class RustTests(unittest.TestCase):
    def test_blind_dynamics_and_reveal(self):
        with native.build("physics.rs") as binary:
            for mode in (*instruments.PHYSICS, "random"):
                with self.subTest(mode=mode):
                    spec = instruments.simulation(mode, 0)
                    source = instruments.Physics(binary, spec)
                    state = laboratory.initial(spec, 14)
                    with patch.object(
                        source, "reveal", side_effect=AssertionError("unexpected reveal")
                    ):
                        laboratory.advance(state, source, lambda _: None, verbose=False)
                    self.assertEqual(state["outcome"], "matched")
                    self.assertEqual(len(state["validation"]), 5)
                    self.assertEqual(state["model"], source.reveal()[1])
                    self.assertLessEqual(len(state["training"]) + len(state["validation"]), 14)
                    if mode == "oscillator":
                        self.assertLess(abs(state["validation"][-1]["energy_change"]), 1e-9)
                    with self.assertRaises(ValueError):
                        source.measure((0.0, 1.0))
                    self.assertTrue(all(row["passed"] for row in state["validation"]))
            invalid = subprocess.run(
                [binary],
                input="gravity 0\nmeasure NaN 0\n",
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(invalid.returncode, 0)

    def test_modified_source_rejected(self):
        spec = instruments.simulation("motion", 9)
        spec["source"] = "changed"
        with self.assertRaisesRegex(ValueError, "source"), instruments.connect(spec):
            self.fail("unreachable")
