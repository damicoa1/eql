import argparse
import json
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import ExitStack, closing
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/eql/scripts"))
import eql
import laboratory
import native
import visual_lab


class VisualTests(unittest.TestCase):
    def setUp(self):
        self.stack = self.enterContext(ExitStack())
        self.enterContext(patch.object(laboratory.prior_art, "progress"))
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = tmp / "lab.sqlite"
        self.data = ROOT / "examples/lab.json"

    def create(self, *options):
        parser = argparse.ArgumentParser()
        laboratory.options(parser, standalone=True)
        args = parser.parse_args(["run", "--json", "--database", str(self.path), *options])
        laboratory.prepare(args, eql.create)
        return args

    def session(self, *options, limit=None):
        self.create(*options)
        db = self.enterContext(closing(sqlite3.connect(self.path, check_same_thread=False)))
        spec, state = laboratory.load(db)
        return visual_lab.Session(db, spec, state, limit, self.stack, threading.Event())

    def test_visual_is_opt_in_on_both_cli_routes(self):
        with patch.object(visual_lab, "serve") as serve, patch.object(native, "build") as rust:
            args = self.create("--data", str(self.data), "--steps", "1")
            self.assertEqual(len(json.loads(eql.run(args))["training"]), 1)
            serve.assert_not_called()
            serve.side_effect = lambda db, args, spec, state, stop: state
            eql.run(self.create("--visual", "--no-open"))
            args = eql.arguments().parse_args(
                [str(self.path), "lab", "run", "--visual", "--no-open"]
            )
            eql.run(args)
            self.assertEqual(serve.call_count, 2)
            rust.assert_not_called()

    def test_no_open_requires_visual_before_creating_notebook(self):
        with self.assertRaisesRegex(ValueError, "--visual"):
            self.create("--no-open")
        self.assertFalse(self.path.exists())

    def test_table_step_limits_and_blind_snapshot(self):
        with patch.object(native, "build", side_effect=AssertionError("unexpected Rust")):
            s = self.session("--data", str(self.data), limit=4)
            self.assertEqual(s.public()["rounds"], [])
            for i in range(8):
                s.step(i)
                s.step(i)
            view = s.public()
            self.assertEqual(view["revision"], 4)
            self.assertEqual(len(view["rounds"]), 4)
            self.assertFalse(view["canStep"])
            self.assertEqual(view["validation"], [])
            self.assertTrue(view["predictions"])
            self.assertTrue(all("value" not in r for r in view["predictions"]))
            self.assertNotIn("data", view)
            self.assertNotIn("commitment", view)
            self.assertEqual(laboratory.load(s.db)[1], s.state)
            with self.assertRaises(ValueError):
                s.reveal()
            s.limit = None
            while s.can_step:
                s.step(s.revision)
            self.assertEqual(s.public()["outcome"], "matched")
            self.assertEqual(s.public()["paths"], [])
            with self.assertRaises(ValueError):
                s.reveal()

    def test_failed_save_restores_checkpoint(self):
        s = self.session("--data", str(self.data))
        with (
            patch.object(laboratory, "save", side_effect=sqlite3.OperationalError("disk full")),
            self.assertRaises(sqlite3.OperationalError),
        ):
            s.step(0)
        self.assertEqual(s.public()["revision"], 0)
        s.step(0)
        self.assertEqual(s.revision, 1)

    def test_html_embeds_data_as_text(self):
        html = visual_lab.page(snapshot={"output": "</script><script>oops()"})
        self.assertNotIn(b"<script>oops()", html)
        self.assertIn(b"\\u003c/script>", html)
        self.assertNotIn(b"__APP__", html)
        self.assertNotIn(b"__SNAPSHOT__", html)

    def test_local_http_capability_origin_revision_and_close(self):
        s = self.session("--data", str(self.data))
        server = self.enterContext(visual_lab.Server(s))
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        headers = {"Origin": server.origin, "X-Eql": "lab", "X-Revision": "0"}

        def request(action, status=200, method="POST", prefix=server.prefix, **overrides):
            with closing(HTTPConnection(server.host, timeout=3)) as client:
                client.request(method, prefix + action, headers={**headers, **overrides})
                response = client.getresponse()
                self.assertEqual(response.status, status)
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                self.assertIn(
                    "frame-ancestors 'none'", response.getheader("Content-Security-Policy")
                )
                return response.read()

        self.assertIn(server.nonce.encode(), request("", method="GET"))
        request("step", 403, method="GET")
        request("step", 404, prefix="/")
        request("step", 404, Host="example.com")
        request("step", 403, Origin="https://example.com")
        request("step", 403, **{"X-Eql": ""})
        request("step", 400, **{"X-Revision": "-1"})
        request("reveal", 409)
        self.assertEqual(json.loads(request("state"))["revision"], 0)
        self.assertEqual(json.loads(request("step"))["revision"], 1)
        self.assertEqual(json.loads(request("step"))["revision"], 1)
        self.assertIn(b'"revision": 1', request("snapshot"))
        request("close")
        self.assertTrue(s.closed)

    @unittest.skipUnless(shutil.which("rustc"), "Rust unavailable")
    def test_reconstructed_paths_do_not_change_the_blind_run(self):
        s = self.session("--universe", "random", "--seed", "0")
        with self.assertRaises(ValueError):
            s.reveal()
        self.assertIsNone(s.source)
        while s.can_step:
            s.step(s.revision)
            view = s.public()
            self.assertNotIn("seed", view)
            self.assertNotIn("reveal", view)
            self.assertEqual(
                len(view["paths"]), sum(r["kind"] == "trajectory" for r in view["validation"])
            )
        self.assertEqual(len(view["paths"]), 2)
        for path, row in zip(view["paths"], view["validation"][-2:], strict=True):
            self.assertEqual(len(path["observed"]), 33)
            self.assertEqual(path["observed"][0], row["input"][:2])
            self.assertEqual(path["observed"][-1], row["value"])
            self.assertEqual(path["predicted"][-1], row["prediction"])
        self.assertEqual(view["rounds"][1]["rejectCount"], 14)
        self.assertTrue(s.reveal()["same"])
        self.assertNotIn("seed", s.public()["reveal"])
        self.assertNotIn("reveal", laboratory.load(s.db)[1])
        args = eql.arguments().parse_args([str(self.path), "lab", "replay", "--json"])
        self.assertTrue(json.loads(eql.run(args))["replayed"])
