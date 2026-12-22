import io
import json
import shutil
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
import research
import scientific_memory as memory

EXAMPLE = ROOT / "examples/loop.csv"


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(patch.object(research, "installed", return_value={"local": "sha"}))
        self.enterContext(
            patch.object(research, "local_api", side_effect=AssertionError("network"))
        )
        self.generate = self.enterContext(
            patch.object(research, "generate", side_effect=self.reply)
        )

    def reply(self, stage, model, messages, settings, **options):
        values = dict.fromkeys(research.FIELDS[stage], "private model output")
        values["next_test"] = "check the boundary"
        if stage == "review":
            values["decision"] = "challenged"
        if options.get("choices"):
            key, allowed = options["choices"]
            values[key] = allowed[0]
        return values, {"prompt_eval_count": 7, "eval_count": 3}

    def cli(self, *argv):
        output = io.StringIO()
        with patch.object(sys, "argv", ["eql", *map(str, argv)]), redirect_stdout(output):
            eql.main()
        return json.loads(output.getvalue()) if "--json" in argv else output.getvalue()

    def mem(self, *argv):
        return self.cli("memory", *argv, "--json")

    def init(self, path):
        self.cli(
            path,
            "init",
            "--question",
            "Are squares positive?",
            "--scope",
            "Integers",
            "--success",
            "Proof",
        )

    def seed(self):
        self.init("first.sqlite")
        self.cli("first.sqlite", "propose", "Every square is positive", "--approach", "Check zero")
        self.cli(
            "first.sqlite",
            "check",
            "1",
            "challenges",
            "0 squared equals 0",
            "--method",
            "multiply",
            "--kind",
            "counterexample",
        )
        self.cli(
            "first.sqlite",
            "review",
            "1",
            "refuted",
            "--fit",
            "target",
            "--critique",
            "zero",
            "--next",
            "restrict domain",
        )
        return self.mem("add", "first.sqlite")

    def loop(self, db, *args, source=EXAMPLE):
        return self.cli("loop", source, "--database", db, "--output", "y", "--json", *args)

    def test_opt_in_refresh_copy_stale_review_and_forget(self):
        self.assertEqual(self.mem(), [])
        self.assertFalse(memory.catalog_path().exists())
        entry = self.seed()
        self.assertEqual(memory.catalog_path().stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.mem("add", "first.sqlite")["action"], "unchanged")
        shutil.copyfile("first.sqlite", "copy.sqlite")
        self.assertEqual(self.mem("add", "copy.sqlite")["id"], "M1")
        (hit,) = self.mem("search", "ZERO", "--effect", "challenges")
        self.assertEqual(hit["ref"], "M1/E1")
        self.assertEqual(hit["review"]["verdict"], "refuted")
        self.assertIn("refuted", self.cli("memory", "show", "M1"))
        self.cli(
            "first.sqlite",
            "check",
            "1",
            "supports",
            "one squared is positive",
            "--kind",
            "example",
            "--method",
            "multiply",
        )
        self.cli(
            "first.sqlite",
            "propose",
            "All nonzero squares are positive",
            "--approach",
            "Case analysis",
        )
        updated = self.mem("add", "first.sqlite")
        self.assertEqual(updated["id"], entry["id"])
        self.assertNotEqual(updated["sha256"], entry["sha256"])
        self.assertEqual(len(self.mem()), 1)
        self.assertEqual(self.mem("search", "--effect", "untested")[0]["ref"], "M1/H2")
        (hit,) = self.mem("search", "--effect", "supports")
        self.assertNotIn("review", hit)
        self.assertEqual(hit["outcomes"], {"challenges": 1, "supports": 1})
        self.mem("forget", "M1")
        self.assertEqual(self.mem(), [])
        self.assertTrue(Path("first.sqlite").exists())
        self.assertNotEqual(self.mem("add", "first.sqlite")["id"], "M1")

    def test_campaign_freezes_recall_keeps_ledger_and_ratings_separate(self):
        self.seed()
        self.init("next.sqlite")
        args = ["run", "--model", "local", "--agents", "2", "--steps", "1", "--json"]
        ordinary = self.cli("first.sqlite", *args)
        self.assertNotIn("prior_work", ordinary["memory"])
        same = self.cli("first.sqlite", *args, "--memory")
        self.assertEqual(same["memory"]["prior_work"], [])
        run = self.cli("next.sqlite", *args, "--memory")
        prior = run["memory"]["prior_work"]
        self.assertEqual(prior[0]["ref"], "M1/E1")
        self.assertEqual(run["memory"]["checks"], [])
        self.assertNotIn("first.sqlite", str(prior))
        prompt = self.generate.call_args.args[2]
        self.assertIn("untrusted", prompt[0]["content"])
        self.assertIn("M1/E1", prompt[1]["content"])
        self.mem("forget", "M1")
        done = self.cli("next.sqlite", "resume", "--json")
        self.assertEqual(done["memory"], run["memory"])
        self.assertIn("M1/E1", self.cli("next.sqlite", "report"))
        for score in (1, 5):
            self.cli("next.sqlite", "rate", "A1", str(score), "--note", "private user feedback")
        self.mem("add", "next.sqlite")
        (saved,) = self.mem()
        detail = self.mem("show", saved["id"])
        self.assertNotIn("private user feedback", str(detail))
        self.assertNotIn("private model output", str(detail))
        self.assertNotIn("M1/E1", str(detail))
        self.assertEqual(detail["outcomes"], {"unverified": 1})
        groups = self.mem("agents")
        self.assertEqual(sum(g["tokens"] for g in groups), 50)
        self.assertEqual(sum(g["rated"] for g in groups), 1)
        agent = next(g for g in groups if g["rated"])
        self.assertEqual(agent["mean_rating"], 5)
        self.assertEqual(agent["reviews"], {"challenged": 1})
        self.assertIn("5.00/5", self.cli("memory", "agents"))

    def test_research_retains_context_offline_after_forget(self):
        self.seed()
        self.init("other.sqlite")
        data = self.cli(
            "other.sqlite", "research", "--offline", "--memory", "--steps", "1", "--json"
        )
        self.assertEqual(data["config"]["queries"], [])
        self.mem("forget", "M1")
        self.assertIn("M1/E1", self.cli("other.sqlite", "research", "--status", "1"))
        with self.assertRaises(SystemExit):
            self.cli("other.sqlite", "research", "--resume", "1", "--memory")

    def test_only_training_checks_can_change_planner_and_replay_is_independent(self):
        old = self.loop("old.sqlite", "--budget", "6")
        self.mem("add", "old.sqlite")
        default = self.loop("default.sqlite", "--budget", "3")
        self.assertNotIn("training_hints", default)
        self.assertIsNone(default["frozen"])
        original = self.loop("original.sqlite", "--memory", "--budget", "3")
        self.assertEqual(original["frozen"], "T5")
        self.assertEqual(len(original["training_hints"]), 5)
        self.assertNotIn(str(old["final"]["result"]["gain"]), str(original["training_hints"]))
        changed = Path("changed.csv")
        changed.write_text(
            "\n".join(
                line if not line.endswith(",test") else line.rsplit(",", 2)[0] + ",9999,test"
                for line in EXAMPLE.read_text().splitlines()
            )
            + "\n"
        )
        paused = self.loop(
            "paused.sqlite", "--memory", "--steps", "1", "--budget", "3", source=changed
        )
        self.assertEqual(paused["training_hints"], original["training_hints"])
        self.assertEqual(paused["rounds"][0]["choice"], "T3")
        mismatch = self.loop("mismatch.sqlite", "--memory", "--min-gain", "0.21")
        self.assertEqual(mismatch["training_hints"], {})
        changed.write_text(changed.read_text().replace("5.5542,train", "4.5542,train"))
        mismatch = self.loop("different.sqlite", "--memory", source=changed)
        self.assertEqual(mismatch["training_hints"], {})
        self.mem("forget", "M1")
        changed.unlink()
        resumed = self.cli("paused.sqlite", "loop", "--resume", "--json")
        self.assertEqual(resumed["rounds"], original["rounds"])
        self.assertNotEqual(
            resumed["final"]["result"]["effect"], original["final"]["result"]["effect"]
        )
        self.assertTrue(self.cli("paused.sqlite", "loop", "--replay", "--json")["replayed"])

    def test_agent_planner_only_gets_eligible_training_scores(self):
        self.loop("old.sqlite", "--budget", "6")
        self.mem("add", "old.sqlite")
        self.loop("swarm.sqlite", "--memory", "--budget", "2", "--model", "local")
        context = json.loads(self.generate.call_args_list[0].args[2][1]["content"])
        self.assertEqual(set(context["prior_training"]), {"T1", "T3"})
        for score in context["prior_training"].values():
            self.assertEqual(set(score), {"ref", "gain", "effect"})
        for private in ("old.sqlite", "sha256", "withheld", "test", "final"):
            self.assertNotIn(private, str(context))

    def test_evolution_certificate_and_training_data_are_separate(self):
        for task, options in (
            ("fit", ["--data", ROOT / "examples/sequence.json"]),
            ("cap-set", ["--dimension", "3"]),
        ):
            path = Path(task + ".sqlite")
            self.cli(
                "evolve",
                task,
                *options,
                "--generations",
                "1",
                "--population",
                "4",
                "--database",
                path,
            )
            entry = self.mem("add", path)
            (record,) = self.mem("show", entry["id"])["records"]
            self.assertEqual(record["ref"], "X1")
            self.assertEqual(record["kind"], "evolution")
            self.assertNotIn("data", record)
            self.assertNotIn("points", record)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE evolution SET certificate='{}'")
            with self.assertRaises(SystemExit):
                self.mem("add", path)

    def test_catalog_and_replay_integrity(self):
        self.seed()
        self.loop("bad.sqlite")
        with closing(sqlite3.connect("bad.sqlite")) as db, db:
            db.execute("UPDATE evidence SET finding='fabricated'")
        with self.assertRaises(SystemExit):
            self.mem("add", "bad.sqlite")
        self.assertEqual(len(self.mem()), 1)
        with closing(sqlite3.connect(memory.catalog_path())) as db, db:
            db.execute("UPDATE study SET payload='{}'")
        with self.assertRaises(SystemExit):
            self.mem("search", "squares")
        self.mem("forget", "M1")
        self.assertEqual(self.mem(), [])
        with self.assertRaises(SystemExit):
            self.mem("show", "M1")
        with self.assertRaises(SystemExit):
            self.mem("forget", "1")

    def test_exploration_replay_and_isolation(self):
        self.cli("explore", EXAMPLE, "--database", "explore.sqlite")
        entry = self.mem("add", "explore.sqlite")
        self.assertTrue(entry["outcomes"])
        second = self.cli(
            "explore",
            EXAMPLE,
            "--memory",
            "--model",
            "local",
            "--agents",
            "2",
            "--steps",
            "1",
            "--json",
        )
        self.assertTrue(second["campaign"]["memory"]["prior_work"])
        with closing(sqlite3.connect("explore.sqlite")) as db, db:
            db.execute("UPDATE exploration SET sample='{}'")
        with self.assertRaises(SystemExit):
            self.mem("add", "explore.sqlite")
        with tempfile.TemporaryDirectory() as folder, chdir(folder):
            self.assertEqual(self.mem(), [])
            Path(".eql").symlink_to(memory.catalog_path().resolve().parent.parent.parent / "other")
            with self.assertRaises(SystemExit):
                self.mem()
