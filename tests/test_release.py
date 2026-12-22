import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from contextlib import chdir, closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/eql/scripts"))
import campaign
import eql
import papers
import research
import team_bench
import terminal_ui


class Cli(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.api = self.enterContext(
            patch.object(research, "local_api", side_effect=AssertionError("unexpected request"))
        )
        self.models = self.enterContext(
            patch.object(research, "available_models", return_value={"local:latest": "digest"})
        )

    def invoke(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["eql", *argv]),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            try:
                eql.main()
                status = 0
            except SystemExit as exc:
                status = exc.code
        self.assertEqual(status, code, err.getvalue())
        self.error = err.getvalue()
        return out.getvalue()

    def data(self, *argv, code=0):
        return json.loads(self.invoke(*argv, "--json", code=code))


def reply(answer=None):
    body = (
        {"candidate": "try 7", "argument": "substitute", "next_test": "check 0"}
        if answer is None
        else {"answer": answer, "confidence": 80}
    )
    return {
        "done": True,
        "message": {"content": json.dumps(body)},
        "prompt_eval_count": 5,
        "eval_count": 3,
    }


class PairedTests(Cli):
    start = ("benchmark", "teams", "--model", "local", "--run", "--cases", "P1,P2")
    resume = ("benchmark", "teams", "--resume", "1")

    def test_preview_and_limits(self):
        self.assertEqual(self.data("benchmark", "teams")["limit"], 16)
        for flags in (
            ("--max-calls", "7"),
            ("--timeout", "601"),
            ("--cases", "P1,P1"),
            ("--cases", "ZZ"),
        ):
            self.invoke(*self.start, *flags, code=2)
        self.models.assert_not_called()
        self.assertFalse(team_bench.catalog_path().exists())

    def test_blind_prompts_order_and_cost(self):
        self.api.side_effect = [
            reply(5),
            reply(),
            reply(),
            reply(54),
            reply(),
            reply(),
            reply(0),
            reply(607),
        ]
        run = self.data(*self.start)
        self.assertEqual(run["state"], "complete")
        self.assertEqual(
            run["summary"],
            {"pairs": 2, "solo_correct": 1, "team_correct": 1, "rescued": 1, "regressed": 1},
        )
        self.assertEqual(run["costs"]["team"]["tokens"], 48)
        calls = [call.args[2] for call in self.api.call_args_list]
        for i in (0, 7):
            self.assertEqual(
                calls[i]["messages"][1]["content"],
                team_bench.CASES["P1" if i == 0 else "P2"].question,
            )
        for i in (3, 6):
            query = json.loads(calls[i]["messages"][1]["content"])
            self.assertEqual(len(query["suggestions"]), 2)
            self.assertEqual(set(query), {"question", "suggestions"})
        self.assertNotIn("try 7", str(calls[2]))
        self.assertNotIn("3x²", str(calls))
        self.assertEqual(self.data(*self.resume), run)
        self.assertEqual(self.api.call_count, 8)

    def test_paused_model_pin_and_checksum(self):
        self.api.side_effect = [reply(54)]
        self.assertEqual(self.data(*self.start, "--steps", "1")["state"], "paused")
        self.models.return_value = {"local:latest": "changed"}
        self.invoke(*self.resume, code=1)
        self.assertIn("model changed", self.error)
        with team_bench.catalog(write=True) as db:
            db.execute("UPDATE paired SET payload='{}'")
        self.invoke("benchmark", "teams", "--show", "1", code=1)
        self.assertIn("checksum", self.error)
        self.assertEqual(self.api.call_count, 1)

    def test_bad_advice_is_charged_and_pair_excluded(self):
        self.api.side_effect = [
            reply(54),
            reply(1),
            reply(),
            reply(54),
            reply(),
            reply(),
            reply(607),
            reply(607),
        ]
        run = self.data(*self.start, code=1)
        self.assertEqual(run["excluded"], ["P1"])
        run = self.data(*self.resume, code=1)
        self.assertEqual(run["state"], "incomplete")
        self.assertEqual(run["summary"]["pairs"], 1)
        self.assertEqual(run["costs"]["team"]["tokens"], 48)
        self.assertEqual(self.data("benchmark", "teams", "--show", "1"), run)
        self.assertEqual(self.api.call_count, 8)

    def test_interrupted_call_never_repeats(self):
        with patch.object(team_bench, "ask", side_effect=KeyboardInterrupt):
            self.invoke(*self.start, code=130)
        self.api.side_effect = [reply()]
        run = self.data(*self.resume, "--steps", "1")
        self.assertEqual(run["attempts"][0]["state"], "interrupted")
        self.assertEqual(run["costs"]["solo"]["missing_tokens"], 1)
        self.assertEqual(run["attempts"][1]["role"], "Analytical")
        self.assertEqual(self.api.call_count, 1)


class RecoveryTests(Cli):
    def notebook(self):
        self.invoke(
            "a.sqlite",
            "init",
            "--question",
            "positive?",
            "--scope",
            "squares",
            "--success",
            "counterexample",
        )
        self.invoke("a.sqlite", "propose", "positive", "--approach", "check zero")
        Path("record").write_text("0")
        self.invoke(
            "a.sqlite",
            "check",
            "1",
            "challenges",
            "zero",
            "--method",
            "square zero",
            "--kind",
            "example",
            "--file",
            "record",
        )

    def test_offline_snapshot_and_no_replace(self):
        self.notebook()
        with campaign.exclusive(Path("a.sqlite")):
            self.invoke("a.sqlite", "backup", "save", code=1)
            self.assertIn("coordinator", self.error)
        info = self.data("a.sqlite", "backup", "save")
        self.assertEqual(info["attachments"], 1)
        self.invoke("a.sqlite", "backup", "save", code=1)
        self.invoke("restore", "save", "a.sqlite", code=1)
        self.assertEqual(self.data("restore", "save", "copy")["sha256"], info["sha256"])
        self.assertEqual(self.data("copy", "health"), self.data("a.sqlite", "health"))
        for name in ("copy", "save"):
            self.assertEqual(Path(name).stat().st_mode & 0o077, 0)

    def test_tampered_attachment_and_linked_notebooks(self):
        self.notebook()
        Path("soft").symlink_to("a.sqlite")
        self.invoke("soft", "health", code=1)
        os.link("a.sqlite", "hard")
        self.invoke("a.sqlite", "health", code=1)
        Path("hard").unlink()
        with closing(sqlite3.connect("a.sqlite")) as db, db:
            db.execute("UPDATE artifact SET content=x'01'")
        self.invoke("a.sqlite", "backup", "bad", code=1)
        self.assertIn("attachment checksum", self.error)
        self.assertFalse(Path("bad").exists())

    def test_reject_archive_tampering_and_stale_sidecar(self):
        self.notebook()
        self.invoke("a.sqlite", "backup", "save")
        Path("copy-wal").touch()
        self.invoke("restore", "save", "copy", code=1)
        self.assertIn("sidecar", self.error)
        Path("copy-wal").unlink()
        with zipfile.ZipFile("save") as archive:
            manifest = archive.read("manifest.json")
        with zipfile.ZipFile("bad", "w") as archive:
            archive.writestr("manifest.json", manifest)
            archive.writestr("notebook.sqlite", b"tampered")
        self.invoke("restore", "bad", "copy", code=1)
        self.assertIn("checksum", self.error)
        with zipfile.ZipFile("bad", "a") as archive:
            archive.writestr("../escape", "bad")
        self.invoke("restore", "bad", "copy", code=1)
        self.assertIn("unexpected archive", self.error)
        self.assertFalse(Path("copy").exists())

    def test_replay_after_restore(self):
        self.data(
            "explore",
            str(ROOT / "examples/measurements.csv"),
            "--database",
            "a.sqlite",
            "--budget",
            "1",
        )
        self.invoke("a.sqlite", "backup", "save")
        self.invoke("restore", "save", "copy")
        self.assertTrue(self.data("copy", "explore", "--replay")["replayed"])


class OnboardingTests(Cli):
    def test_short_welcome_and_full_help(self):
        home = self.invoke()
        self.assertLessEqual(len(home.splitlines()), 14)
        self.assertIn("eql menu", home)
        self.assertIn("eql --help", home)
        self.assertNotIn("--tournament", home)
        self.assertIn("--tournament", self.invoke("--help"))
        self.assertNotIn("\033", home)
        self.assertEqual(list(Path.cwd().iterdir()), [])

    def test_menu_pipe_and_dispatch(self):
        with patch.object(terminal_ui, "_choose", side_effect=AssertionError("interactive")):
            options = self.invoke("menu")
            for command, _ in terminal_ui.ACTIONS:
                self.assertIn("eql " + command, options)
        with patch.object(terminal_ui, "menu", return_value="doctor"):
            self.assertIn("Core ready", self.invoke("menu"))
        with patch.object(terminal_ui, "menu", return_value=None):
            self.assertEqual(self.invoke("menu"), "")
        self.models.assert_not_called()

    def test_terminal_settings(self):
        with (
            patch.dict(os.environ, TERM="xterm", NO_COLOR=""),
            patch.object(sys.stdout, "isatty", return_value=True),
        ):
            self.assertIn("\033", terminal_ui.Terminal().bold("eql"))
            os.environ["NO_COLOR"] = "1"
            self.assertEqual(terminal_ui.Terminal().bold("eql"), "eql")
            os.environ.update(TERM="dumb", NO_COLOR="")
            self.assertFalse(terminal_ui.Terminal().style)
        self.assertNotIn("\033", terminal_ui.display_path("dir\033[2J"))

    def test_doctor_tool_status(self):
        with patch("onboarding.importlib.util.find_spec", return_value=None):
            text = self.invoke("doctor")
        self.assertIn("Core ready", text)
        self.assertIn("Excel import", text)
        self.assertIn("needs openpyxl, defusedxml", text)
        self.models.assert_not_called()
        self.models.side_effect = OSError("private detail")
        text = self.invoke("doctor", "--ollama", code=1)
        self.assertIn("Ollama offline", text)
        self.assertNotIn("private detail", text)

    def test_demo_shows_real_results_once(self):
        text = self.invoke("demo")
        self.assertEqual(self.error, "")
        self.assertEqual(text.count("10/10"), 5)
        self.assertIn("3 |x|", text)
        self.assertIn("(-2, -6)", text)
        self.assertIn("3/5 → 5/5 cases passed", text)
        self.assertIn("4 extra measurements", text)
        self.assertTrue(Path(text.split("Report  ")[-1].strip()).is_file())
        self.data("demo")
        self.assertEqual(self.error, "")

    def test_failed_demo_is_visible(self):
        with patch("benchmarks.rediscover", side_effect=ValueError("bad case")):
            text = self.invoke("demo", code=1)
        self.assertIn("0/5 cases passed", text)
        self.assertIn("5 errors", text)

    def test_offline_defaults(self):
        self.assertIn("1.0.0", self.invoke("--version"))
        self.assertTrue(self.data("doctor")["ok"])
        cases = self.data("demo")["cases"]
        self.assertEqual(sum(r["passed"] for r in cases), 5)
        self.models.assert_not_called()

    def test_optional_model_diagnostic(self):
        self.models.side_effect = OSError("private detail")
        data = self.data("doctor", "--ollama", code=1)
        self.assertFalse(data["ollama"]["reachable"])
        self.assertNotIn("private detail", str(data))

    def test_dataset_scope(self):
        self.assertTrue(
            papers.conflicting_terms(
                "A classifier was tested on glacier scans.",
                {"glacier", "scans"},
                "A classifier was tested on leaf samples.",
            )
        )
        self.assertFalse(
            papers.conflicting_terms(
                "A classifier was tested on glacier scans.",
                {"scans"},
                "A classifier was tested on glacier images.",
            )
        )


class EqlCompatibilityTests(Cli):
    def test_workspace_selection_keeps_previous_projects_intact(self):
        from data_store import data_root
        from workspace import state_dir

        self.assertEqual(state_dir(), Path(".eql"))
        previous = Path(".discovery")
        previous.mkdir()
        (previous / "agent-model").write_text("local")
        with patch.dict(os.environ, {"EQL_MODEL": ""}):
            self.assertEqual(campaign.default_model(), "local")
        self.assertEqual(data_root(), previous / "data")
        self.assertEqual(team_bench.catalog_path().parent.parent, previous)
        self.assertFalse(Path(".eql").exists())
        Path(".eql").mkdir()
        self.assertEqual(data_root(), Path(".eql/data"))
        self.assertEqual((previous / "agent-model").read_text(), "local")

    def test_environment_precedence(self):
        from workspace import setting

        with patch.dict(os.environ, {"DISCOVERY_MODEL": "old"}, clear=True):
            self.assertEqual(setting("EQL_MODEL"), "old")
            os.environ["EQL_MODEL"] = "new"
            self.assertEqual(setting("EQL_MODEL"), "new")
            os.environ["EQL_MODEL"] = ""
            self.assertEqual(setting("EQL_MODEL"), "")

    def test_previous_backup_and_lemma_format(self):
        import lemmas

        self.invoke("book.sqlite", "init", "--question", "Q", "--scope", "S", "--success", "OK")
        self.invoke("book.sqlite", "backup", "new.zip")
        with zipfile.ZipFile("new.zip") as current, zipfile.ZipFile("old.zip", "w") as legacy:
            manifest = json.loads(current.read("manifest.json"))
            self.assertEqual(manifest["format"], "eql-notebook-v1")
            manifest["format"] = "discovery-notebook-v1"
            legacy.writestr("manifest.json", json.dumps(manifest))
            legacy.writestr("notebook.sqlite", current.read("notebook.sqlite"))
        self.invoke("restore", "old.zip", "copy.sqlite")
        self.assertEqual(self.data("copy.sqlite", "health")["integrity"], "ok")
        bundle = lemmas.pack([])
        self.assertEqual(bundle["format"], "eql-lemmas-v1")
        bundle["format"] = "discovery-lemmas-v1"
        path = Path("lemmas.json")
        path.write_text(json.dumps(bundle))
        self.assertEqual(lemmas.external(path), [])
