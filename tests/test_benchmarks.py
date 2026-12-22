import argparse
import json
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / ".agents/skills/eql/scripts"
sys.path.insert(0, str(SCRIPTS))
import benchmarks
import conjectures
import experiments
import genetics
import native
import papers
import probes


class MeasurementTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / "examples/probe.json").read_text())

    def test_blind_twins_choose_same_input_before_reveal(self):
        a, b = (benchmarks.rediscover(key) for key in ("signed-response", "magnitude-response"))
        self.assertEqual(a["train"], b["train"])
        self.assertEqual(a["plan"], b["plan"])
        self.assertEqual(a["baseline_program"], b["baseline_program"])
        self.assertNotEqual(a["observed"], b["observed"])
        self.assertNotEqual(a["program"], b["program"])
        for result in (a, b):
            self.assertTrue(result["passed"])
            self.assertEqual(len(result["holdout"]), 10)
            observed = {row[0] for row in result["train"]} | {result["measurement"]}
            self.assertTrue(observed.isdisjoint({row["x"] for row in result["holdout"]}))

    def test_no_probe_for_consensus_or_unsupported_case(self):
        self.assertIsNone(probes.plan([], [-1]))
        self.assertIsNone(probes.plan(["x", "x abs"], [2, 4])["input"])
        self.assertIsNone(probes.select(probes.plan(["x", "x abs"], [-1]), 100))
        self.assertEqual(probes.select(probes.plan(["x", "x abs"], [-1]), -1), "x")

    def test_choose_best_worst_case_and_collapse_duplicates(self):
        plan = probes.plan(["x", "x abs", "x 0 +", "x x *", "x x * abs"], [0, 1, -2])
        self.assertEqual(plan["input"], -2)
        self.assertEqual(len(plan["predictions"]), 3)

    def test_reveal_only_the_suggested_measurement(self):
        plan = probes.advise(self.data)["plan"]
        measured = probes.advise(self.data, [plan["input"], 900])
        self.assertEqual(measured["survivors"], [])
        self.assertIn("failed", probes.render(measured))
        with self.assertRaises(ValueError):
            probes.advise(self.data, [30, 1])
        for candidates in ([], [0], [-1, -1], [True], [10001], list(range(65))):
            with self.subTest(candidates=candidates), self.assertRaises(ValueError):
                probes.advise(dict(self.data, candidates=candidates))

    def test_cli(self):
        output = subprocess.check_output(
            [
                sys.executable,
                SCRIPTS / "eql.py",
                "probe",
                ROOT / "examples/probe.json",
                "--json",
            ],
            text=True,
        )
        self.assertEqual(json.loads(output), probes.advise(self.data))


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(benchmarks.prior_art, "progress"))

    def suite(self, folder, suite="novelty", compare=None):
        return benchmarks.run(
            argparse.Namespace(suite=suite, output=self.root / folder, rust=False, compare=compare)
        )

    def test_independent_offline_run_and_comparison(self):
        with (
            patch.object(papers, "collect", side_effect=AssertionError("public network")),
            patch.object(
                benchmarks.subprocess, "run", side_effect=AssertionError("unexpected child")
            ),
        ):
            first = self.suite("first")
            source = self.root / "first/results.json"
            self.assertEqual(first, json.loads(source.read_text()))
            next_run = self.suite("second", compare=source)
        self.assertEqual(next_run["comparison"]["regressions"], [])
        self.assertEqual(next_run["comparison"]["improvements"], [])
        self.assertEqual(len((self.root / "first/cases.jsonl").read_text().splitlines()), 9)
        self.assertIn("false alerts", (self.root / "first/report.md").read_text())
        with self.assertRaises(FileExistsError):
            self.suite("first")
        with self.assertRaisesRegex(ValueError, "different benchmark"):
            self.suite("other", "rediscovery", compare=source)
        self.assertFalse((self.root / "other").exists())

    def test_cases_graded_individually_even_when_total_unchanged(self):
        baseline = self.suite("base")
        baseline["cases"][0]["passed"] = True
        baseline["cases"][1]["passed"] = False
        current = json.loads(json.dumps(baseline))
        passing = next(r for r in current["cases"] if r["passed"])
        failing = next(r for r in current["cases"] if not r["passed"])
        passing["passed"] = False
        failing["passed"] = True
        delta = benchmarks.compare(current, baseline)
        self.assertEqual(delta["regressions"], [passing["id"]])
        self.assertEqual(delta["improvements"], [failing["id"]])
        baseline["cases"].pop()
        with self.assertRaises(ValueError):
            benchmarks.compare(current, baseline)

    def test_proof_worker_failure_and_offline_boundary(self):
        with patch.object(benchmarks.subprocess, "run", side_effect=OSError("no tool")) as execute:
            data = self.suite("broken", "proofs")
        self.assertEqual(data["metrics"]["errors"], 6)
        self.assertEqual(data["metrics"]["passed"], 0)
        for call in execute.call_args_list:
            self.assertEqual(call.kwargs["env"]["EQL_MODEL"], "")
            self.assertIn("--offline", call.args[0])
            self.assertNotIn("--expect", call.args[0])
            self.assertNotIn("--model", call.args[0])

    def test_boundary_search_generalizes_beyond_initial_sample(self):
        for goal, witness in (("∀ n : Nat, n ≤ 73", 74), ("∀ x : Int, x + 20 ≥ 0", -21)):
            values = conjectures.observations(goal, boundaries=True)
            self.assertTrue(
                any(not row["holds"] and witness in row["input"].values() for row in values)
            )
            self.assertLessEqual(len(values), 32)

    def test_qualifier_and_quantity_differences(self):
        self.assertTrue(
            papers.conflicting_terms("height with noise", set(), "height without noise")
        )
        self.assertTrue(papers.conflicting_terms("measure 75.4", {"75.4"}, "measure 57"))
        self.assertFalse(papers.conflicting_terms("with noise", set(), "with noise"))
        self.assertFalse(benchmarks.screen("reversed")["false_positive"])
        self.assertTrue(benchmarks.screen("context")["passed"])

    def test_compiler_missing(self):
        with (
            patch.object(shutil, "which", return_value=None),
            self.assertRaisesRegex(ValueError, "rustc"),
            native.scorer(3),
        ):
            self.fail("unreachable")


@unittest.skipUnless(shutil.which("rustc"), "Rust comparison requires rustc")
class NativeTests(unittest.TestCase):
    def test_identical_witnesses_including_ties_overflow_modulo_and_invalid_input(self):
        rng = random.Random(21)
        for dimension in (3, 4, 5):
            variables = experiments.VARIABLES[:dimension]
            programs = [
                "0",
                "x -5 * mod3",
                "x abs",
                "x y - abs z *",
                " ".join(["5"] * 14 + ["*"] * 13),
            ]
            for _ in range(60):
                tokens = genetics.tree(rng, variables, 4)
                if len(tokens) <= 31:
                    programs.append(" ".join(tokens))
            spec = {"task": "cap-set", "dimension": dimension}
            with native.scorer(dimension) as score:
                results = score(programs)
                self.assertIsNone(results[4])
                for program, value in zip(programs, results, strict=True):
                    try:
                        self.assertEqual(value, experiments.evaluate(program, spec))
                    except OverflowError:
                        self.assertIsNone(value)
                self.assertEqual(score([]), [])
                for invalid in (["bad"], ["x|y"], ["x"] * 129):
                    with self.assertRaises(ValueError):
                        score(invalid)
