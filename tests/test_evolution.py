import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / ".agents/skills/eql/scripts"
sys.path.insert(0, str(SCRIPTS))
import campaign
import eql
import evolution
import experiments as ex
import genetics
import research

SAMPLE = ROOT / "examples/sequence.json"


class ObjectiveTests(unittest.TestCase):
    def test_interpreters_and_arithmetic_bound(self):
        inputs = [(-2,), (-1,), (0,), (1,), (2,)]
        for program in ("x x * x + 1 +", "x abs 2 -", "x 3 - mod3", "2 x -", "-3"):
            self.assertEqual(
                ex.values(program, "x", inputs), [ex.scalar(program, x) for (x,) in inputs]
            )
        with self.assertRaises(OverflowError):
            ex.values("x x * x *", "x", [(10000,)])

    def test_malformed_expressions(self):
        for program in (
            "",
            "x y +",
            "3 *",
            "x x",
            "x import",
            "__import__('os')",
            "x " + "abs " * 31,
            "1e10",
            True,
        ):
            with self.assertRaises(ValueError):
                ex.spans(program, "x")

    def test_invalid_splits_and_line_checks(self):
        for test in ([[1, 2]], [[2, True]], [[1.5, 2]], [[2, 10**10]], [], [[2, 3], [2, 4]]):
            with self.assertRaises(ValueError):
                ex.validate_dataset({"train": [[1, 2]], "test": test})
        for points in ([[0, 0, 0]] * 2, [[0, 0, 3]], [[0, 0, 0], [1, 2, 0], [2, 1, 0]]):
            with self.assertRaises(ValueError):
                ex.check_cap(points, 3)

    def test_held_out_overflow_does_not_change_winner(self):
        spec = {"task": "fit", "data": {"train": [[1, 1]], "test": [[10000, 0]]}}
        self.assertIsNone(
            ex.certificate({"program": "x x * x *", "fitness": 0}, spec)["test_error"]
        )

    def test_model_never_sees_test_or_executable_tokens(self):
        spec = {
            "task": "fit",
            "data": {"train": [[3, 12]], "test": [[971, 908977]]},
            "model": "test",
            "variables": "x",
        }
        parent = [{"program": "x", "fitness": -1}]
        tokens = {"a": "A", "op1": "*", "b": "x", "op2": "+", "c": "1", "transform": "identity"}

        def answer():
            return {"done": True, "message": {"content": json.dumps(tokens)}}

        with patch.object(research, "local_api", return_value=answer()) as api:
            self.assertEqual(genetics.propose(spec, parent), "x x * 1 +")
            self.assertNotIn("908977", str(api.call_args))
        tokens["c"] = "open('file')"
        with (
            patch.object(research, "local_api", return_value=answer()),
            self.assertRaises(ValueError),
        ):
            genetics.propose(spec, parent)


class EvolutionWorkflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = self.folder / "book.sqlite"
        self.enterContext(patch.object(evolution.prior_art, "progress"))
        self.cli("init", "--question", "search", "--scope", "finite", "--success", "improve")

    def cli(self, *args):
        parsed = eql.arguments().parse_args([str(self.db), *map(str, args)])
        out = eql.run(parsed)
        return json.loads(out) if "--json" in args else out

    def evolve(self, *args):
        return self.cli("evolve", *args, "--json")

    def test_replay_and_resume_same_trajectory(self):
        first = self.evolve("cap-set", "--dimension", 3, "--generations", 10, "--steps", 2)
        self.assertIsNone(first["certificate"])
        self.assertEqual(first["state"], "paused")
        self.assertEqual(self.evolve("status"), first)
        with self.assertRaises(ValueError):
            self.evolve("replay")
        full = self.evolve("resume")
        self.assertEqual(self.evolve("resume"), full)
        fresh = self.evolve("cap-set", "--dimension", 3, "--generations", 10)
        for key in ["changes", "best", "lineage", "duplicates", "certificate"]:
            self.assertEqual(full[key], fresh[key])
        self.assertEqual(full["changes"][0]["fitness"], 8)
        self.assertEqual(full["best"]["fitness"], 9)
        self.assertEqual(full["certificate"]["triples_checked"], 84)
        self.assertTrue(self.evolve("replay", 1)["replayed"])

    def test_selection_does_not_depend_on_withheld_data(self):
        changed = self.folder / "changed.json"
        data = json.loads(SAMPLE.read_text())
        data["test"][0][1] += 50
        changed.write_text(json.dumps(data))
        a = self.evolve("fit", "--data", SAMPLE)
        self.evolve("fit", "--data", changed, "--steps", 5)
        changed.unlink()
        b = self.evolve("resume")
        self.assertEqual(a["changes"], b["changes"])
        self.assertEqual(a["lineage"], b["lineage"])
        self.assertEqual(a["best"]["fitness"], 0)
        self.assertEqual(a["certificate"]["test_error"], 0)
        self.assertEqual(b["certificate"]["test_error"], 50)
        self.assertTrue(self.evolve("replay")["replayed"])

    def test_lineage_unique_candidates_and_non_regression(self):
        data = self.evolve("cap-set", "--generations", 12)
        folder = self.folder / "results"
        self.cli("export", folder)
        archive = json.loads((folder / "X1.json").read_text())
        self.assertIn(data["formula"], (folder / "report.md").read_text())
        trial_by_id = {}
        seen = set()
        scores = []
        previous = []
        for g in archive["generations"]:
            for trial in g["trials"]:
                self.assertNotIn(trial["program"], seen)
                self.assertTrue(set(trial["parents"]).issubset(previous))
                trial_by_id[trial["id"]] = trial
                seen.add(trial["program"])
            previous = g["survivors"]
            self.assertEqual(len({trial_by_id[i]["behavior"] for i in previous}), len(previous))
            scores.append(trial_by_id[previous[0]]["fitness"])
        self.assertEqual(scores, sorted(scores))
        self.assertGreater(scores[-1], scores[0])
        for points in combinations(data["certificate"]["points"], 3):
            self.assertTrue(any(sum(axis) % 3 for axis in zip(*points)))

    def test_model_attempt_limit_and_offline_replay(self):
        with (
            patch.object(research, "installed", return_value={"local": "v1"}),
            patch.object(genetics, "propose", side_effect=["x y - z *", TimeoutError]) as model,
        ):
            first = self.evolve(
                "cap-set",
                "--dimension",
                3,
                "--model",
                "local",
                "--model-calls",
                2,
                "--generations",
                5,
                "--steps",
                2,
            )
            self.assertEqual(len(first["proposals"]), 1)
            self.assertEqual(first["proposals"][0]["status"], "fitness 9")
            done = self.evolve("resume")
            self.assertEqual(done["proposals"][1]["error"], "TimeoutError")
            self.assertEqual(model.call_count, 2)
        folder = self.folder / "export"
        self.cli("export", folder)
        with patch.object(research, "local_api", side_effect=AssertionError):
            self.assertTrue(self.evolve("replay")["replayed"])
            self.assertIn("matched", evolution.replay_file(folder / "X1.json"))

    def test_interrupted_proposal_is_not_requested_twice(self):
        with (
            patch.object(research, "installed", return_value={"local": "v1"}),
            patch.object(genetics, "propose", side_effect=KeyboardInterrupt) as model,
        ):
            with self.assertRaises(KeyboardInterrupt):
                self.evolve("cap-set", "--model", "local", "--generations", 2)
            resumed = self.evolve("resume")
            self.assertEqual(resumed["proposals"][0]["error"], "interrupted request")
            model.assert_called_once()
            self.assertTrue(self.evolve("replay")["replayed"])

    def test_limits_lock_and_bad_id(self):
        for args in (
            ("--model-calls", 2),
            ("--population", 129),
            ("--generations", 201),
            ("--population", 100, "--generations", 101),
            ("--hypothesis", 99),
        ):
            with self.assertRaises(ValueError):
                self.evolve("cap-set", *args)
        with campaign.exclusive(self.db), self.assertRaises(ValueError):
            self.evolve("cap-set")

    def test_campaign_receives_completed_matching_experiment_only(self):
        self.cli("propose", "claim", "--approach", "test")
        self.cli("propose", "other", "--approach", "test")
        self.evolve("fit", "--hypothesis", 1, "--data", SAMPLE, "--steps", 1)
        with closing(sqlite3.connect(self.db)) as db:
            db.row_factory = sqlite3.Row
            campaign.schema(db)
            self.assertNotIn("experiment", campaign.snapshot(db, 1, 2))
            self.evolve("resume")
            self.assertNotIn("experiment", campaign.snapshot(db, 2, 2))
            self.assertEqual(campaign.snapshot(db, 1, 2)["experiment"]["id"], 1)
        self.assertIn("0 of 8", self.cli("report"))

    def test_detects_rewritten_archive_or_history(self):
        self.evolve("fit", "--data", SAMPLE, "--generations", 2)
        folder = self.folder / "out"
        self.cli("export", folder)
        path = folder / "X1.json"
        archive = json.loads(path.read_text())
        archive["generations"][1]["trials"][0]["fitness"] = 10000
        path.write_text(json.dumps(archive))
        with self.assertRaises(ValueError):
            evolution.replay_file(path)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE generation SET payload='{}' WHERE number=1")
        with self.assertRaises(ValueError):
            self.evolve("replay")

    def test_launcher(self):
        launch = [str(ROOT / "eql"), "evolve", "fit", "--data", str(SAMPLE), "--json"]
        proc = subprocess.run(launch, cwd=self.folder, check=True, capture_output=True, text=True)
        data = json.loads(proc.stdout)
        self.assertTrue((self.folder / data["notebook"]).is_file())
        self.assertEqual(data["state"], "complete")
