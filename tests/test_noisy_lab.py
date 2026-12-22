import argparse
import copy
import json
import math
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/eql/scripts"))
import eql
import instruments
import laboratory
import native
import noisy
import visual_lab

EXAMPLE = ROOT / "examples/noisy-lab.json"
TABLE = json.loads(EXAMPLE.read_text())


def investigate(data, tolerance=0.05):
    spec = {"kind": "table", "data": data, "tolerance": tolerance}
    state = laboratory.initial(spec, 14)
    return laboratory.advance(state, instruments.Table(data), lambda _: None, verbose=False)


class FitTests(unittest.TestCase):
    def test_leave_one_out_matches_independent_refits(self):
        x = [-5, -2, -1, 0, 1, 2, 7]
        y = [-5.5, -2.2, -1, 0.4, 1.5, 2.5, 7.9]
        result = noisy.fit({"1": [1] * len(x), "x": x}, y, ["1", "x"])
        errors = []
        for i in range(len(x)):
            u, v = x[:i] + x[i + 1 :], y[:i] + y[i + 1 :]
            mx, my = sum(u) / len(u), sum(v) / len(v)
            slope = sum((a - mx) * (b - my) for a, b in zip(u, v, strict=True)) / sum(
                (a - mx) ** 2 for a in u
            )
            errors.append(y[i] - (my + slope * (x[i] - mx)))
        self.assertAlmostEqual(result["loo_rmse"], math.hypot(*errors) / math.sqrt(len(x)))
        self.assertAlmostEqual(result["loo_max_error"], max(map(abs, errors)))

    def test_rank_and_indispensable_rows(self):
        for z in ([2, 4, 6, 8], [2, 4, 6, 8 + 1e-12], [0, 0, 0, 1]):
            self.assertIsNone(noisy.fit({"x": [1, 2, 3, 4], "z": z}, [1, 2, 3, 4], ["x", "z"]))

    def test_two_controls_and_interaction(self):
        points = [(-3, 1), (1, 3), (1, -2), (2, 2), (-2, -3), (0, 2), (2, -3), (-3, -2), (3, -1)]
        data = {
            "controls": ["p", "q"],
            "output": "r",
            "train": [[x, z, 2 * x * z + 0.001 * (-1) ** i] for i, (x, z) in enumerate(points)],
            "test": [[1, 2, 4.01], [-3, -3, 17.99]],
        }
        state = investigate(data)
        self.assertEqual(state["outcome"], "matched")
        self.assertEqual(list(state["model"]), ["p*q"])
        self.assertAlmostEqual(state["model"]["p*q"], 2, places=3)
        fitted, curve = visual_lab.fitted_values(state)
        self.assertEqual(len(fitted), len(state["training"]))
        self.assertFalse(curve)

    def test_ambiguous_fits_and_unsupported_readings_do_not_open_holdouts(self):
        positive = {
            "controls": ["x"],
            "output": "y",
            "train": [[i, 3 * i] for i in range(1, 9)],
            "test": [[-3, -9]],
        }
        result = investigate(positive)
        self.assertEqual(result["outcome"], "unresolved")
        self.assertEqual(len(result["alternatives"]), 2)
        self.assertFalse(result["validation"])
        self.assertNotIn("model", result)
        rejected = investigate(TABLE, 1e-6)
        self.assertEqual(rejected["outcome"], "unresolved")
        self.assertFalse(rejected["alternatives"])
        self.assertFalse(rejected["validation"])

    def test_active_experiment_separates_predictions(self):
        choice = noisy.choose(["x"], [(9,), (-3,), (-1,)], [], [{"x": 1}, {"abs(x)": 1}], 0.05)
        self.assertEqual(choice["input"], [-3])

    def test_holdouts_cannot_change_fit_and_failures_remain_visible(self):
        good = investigate(TABLE)
        bad = copy.deepcopy(TABLE)
        bad["test"][0][-1] += 10
        failed = investigate(bad)
        for key in ("training", "fit", "model", "freeze_hash", "predictions"):
            self.assertEqual(good[key], failed[key])
        self.assertEqual(failed["outcome"], "falsified")
        self.assertEqual(len(failed["validation"]), 4)
        self.assertGreater(failed["test_rmse"], 4)

    def test_limit_is_absolute_and_inclusive(self):
        source = instruments.Table(dict(TABLE, test=[[5, 100000], [6, 100000]]))
        for delta, expected in [(0.001, True), (0.002, False)]:
            row = laboratory.test_prediction(
                source,
                {"tolerance": 0.0011},
                {"kind": "reading", "input": [5], "prediction": 100000 + delta},
            )
            self.assertEqual(row["passed"], expected)
        row = laboratory.test_prediction(
            source, {"tolerance": 0.5}, {"kind": "reading", "input": [6], "prediction": 99999.5}
        )
        self.assertTrue(row["passed"])


class NotebookTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "run.sqlite"
        self.enterContext(patch.object(laboratory.prior_art, "progress"))
        self.enterContext(
            patch.object(native, "build", side_effect=AssertionError("unexpected Rust"))
        )

    def lab(self, *args):
        parser = argparse.ArgumentParser()
        laboratory.options(parser, standalone=True)
        args = parser.parse_args([*map(str, args), "--database", str(self.path), "--json"])
        laboratory.prepare(args, eql.create)
        return json.loads(eql.run(args))

    def test_invalid_options_leave_no_database(self):
        for value in ["nan", "inf", 0, -1, 1000001]:
            with self.assertRaises(ValueError):
                self.lab("run", "--data", EXAMPLE, "--tolerance", value)
        with self.assertRaisesRegex(ValueError, "requires --data"):
            self.lab("create", "--tolerance", 0.1)
        with self.assertRaisesRegex(ValueError, "training inputs"):
            self.lab("run", "--data", EXAMPLE, "--tolerance", 0.1, "--budget", 9)
        self.assertFalse(self.path.exists())

    def test_freeze_pause_resume_report_export_and_replay(self):
        paused = self.lab("run", "--data", EXAMPLE, "--steps", 6, "--tolerance", 0.05)
        self.assertEqual(paused["tolerance"], 0.05)
        self.assertEqual(len(paused["predictions"]), 4)
        self.assertFalse(paused["validation"])
        self.assertNotIn("test_rmse", paused)
        self.assertLess(paused["fit"]["loo_max_error"], 0.05)
        self.assertEqual(set(paused["model"]), {"1", "x^2"})
        with self.assertRaisesRegex(ValueError, "original configuration"):
            self.lab("run", "--tolerance", 1)
        result = self.lab("run")
        self.assertEqual(result["freeze_hash"], paused["freeze_hash"])
        self.assertEqual(result["outcome"], "matched")
        self.assertAlmostEqual(result["test_rmse"], 0.0135625, places=6)
        self.assertTrue(self.lab("replay")["replayed"])
        self.assertEqual(result, self.lab("status"))
        out = self.path.parent / "export"
        eql.run(eql.arguments().parse_args([str(self.path), "export", str(out)]))
        self.assertIn("leave-one-out RMSE", (out / "report.md").read_text())
        self.assertEqual(json.loads((out / "lab.json").read_text())["fit"], result["fit"])

    def test_visual_prefix_does_not_consult_held_out_values(self):
        self.lab("create", "--data", EXAMPLE, "--tolerance", 0.05)
        with closing(sqlite3.connect(self.path)) as db, ExitStack() as stack:
            s = visual_lab.Session(db, *laboratory.load(db), 6, stack, threading.Event())
            for i in range(6):
                s.step(i)
                view = s.public()
                self.assertFalse(view["validation"])
                self.assertNotIn("test_rmse", view)
                if i < 5:
                    self.assertNotIn("curve", view)
            self.assertEqual(view["rounds"][-1]["count"], 1)
            self.assertEqual(len(view["fitted"]), 6)
            self.assertTrue(view["curve"])
            self.assertTrue(all("value" not in row for row in view["predictions"]))
            self.assertNotIn("data", view)
            self.assertFalse(view["canStep"])


if __name__ == "__main__":
    unittest.main()
