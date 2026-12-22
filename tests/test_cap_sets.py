import subprocess
import sys
import tempfile
import unittest
from itertools import combinations
from pathlib import Path

from examples import cap_sets


class CapSetTests(unittest.TestCase):
    def test_checker_agrees_with_modular_definition_on_all_triples(self):
        for triple in combinations(cap_sets.POINTS, 3):
            expected = all(sum(axis) % 3 == 0 for axis in zip(*triple))
            self.assertEqual(cap_sets.line(*triple), expected)

    def test_invalid_candidates(self):
        for bad in [[(0, 0, 3)], [(0, 0, 0)] * 2, [(0, 1, i) for i in range(3)]]:
            with self.assertRaises(ValueError):
                cap_sets.validate(bad)

    def test_greedy_trap_and_upper_bound(self):
        run = cap_sets.experiment()
        self.assertEqual(len(run["baseline"]), 8)
        for p in set(cap_sets.POINTS) - set(run["baseline"]):
            with self.assertRaises(ValueError):
                cap_sets.validate(run["baseline"] + [p])
        self.assertEqual(len(run["witness"]), 9)
        self.assertEqual(run["triples"], 84)
        self.assertEqual(run["target"], 10)
        self.assertIsNone(run["larger"])
        # Positive control for the same exhaustive algorithm.
        found, _ = cap_sets.find_cap(9)
        self.assertEqual(cap_sets.validate(found), 84)

    def test_demo_can_be_rerun_and_replayed_from_export(self):
        script = Path(cap_sets.__file__).with_name("run_demo.py")
        with tempfile.TemporaryDirectory() as d:
            for _ in range(2):
                subprocess.run([sys.executable, script], check=True, cwd=d, capture_output=True)
            runs = list(Path(d).glob(".eql/cap-sets-*"))
            self.assertEqual(len(runs), 2)
            for run in runs:
                folder = run / "evidence/E1"
                output = subprocess.check_output([sys.executable, "cap_sets.py"], cwd=folder)
                self.assertEqual(output, (folder / "results.json").read_bytes())
                self.assertTrue((run / "notebook.sqlite").is_file())


if __name__ == "__main__":
    unittest.main()
