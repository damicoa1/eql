"""Offline coverage of the connector, from HTTP responses to the saved experiment."""

import argparse
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/eql/scripts"))
import data_cli
import data_github as gh
import data_selection
import data_store

COMMIT = "a" * 40
TREE = "b" * 40
CSV = (ROOT / "examples/measurements.csv").read_bytes()
URI = "github://team/private/sample.csv"
PIN = f"https://github.com/team/private/blob/{COMMIT}/sample.csv"


class Response(io.BytesIO):
    def __init__(self, body, status=200):
        super().__init__(body if isinstance(body, bytes) else json.dumps(body).encode())
        self.status = status
        self.length = None  # exercise the streaming limit even without Content-Length

    def getheader(self, name):
        return "0" if name == "X-RateLimit-Remaining" else None


def file(data=CSV, **overrides):
    blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False)
    return dict(
        {
            "path": "sample.csv",
            "mode": "100644",
            "type": "blob",
            "size": len(data),
            "sha": blob.hexdigest(),
        },
        **overrides,
    )


def tree(*entries, sha=TREE, truncated=False):
    return Response({"tree": entries, "truncated": truncated, "sha": sha})


def head(commit=COMMIT):
    return Response([{"sha": commit, "commit": {"tree": {"sha": TREE}}}])


class GitHubDataTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.connection = self.enterContext(patch.object(gh, "HTTPSConnection"))
        self.conn = self.connection.return_value
        self.enterContext(patch.dict(os.environ, {gh.TOKEN: "test_secret"}))

    def responses(self, *responses):
        self.conn.getresponse.side_effect = responses

    def serve(self, data=CSV, commit=COMMIT):
        self.responses(head(commit), tree(file(data)), Response(data))

    def data(self, *args):
        return data_cli.run(data_cli.parser().parse_args(args))

    def test_authenticated_import_verifies_origin_and_works_offline(self):
        self.serve()
        added = self.data("add", URI, "--auth", "--ref", "release/one")
        self.assertEqual(added["source"], PIN)
        self.assertEqual(added["name"], "sample")
        self.assertEqual(
            self.conn.request.call_args_list[0].args[1],
            "/repos/team/private/commits?per_page=1&sha=release%2Fone",
        )
        for call in self.connection.call_args_list:
            self.assertEqual(call.args[0], "api.github.com")
        for call in self.conn.request.call_args_list:
            self.assertEqual(call.args[0], "GET")
            self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer test_secret")
        self.assertEqual(
            self.conn.request.call_args.args[1], "/repos/team/private/git/blobs/" + file()["sha"]
        )
        self.connection.reset_mock()
        self.assertTrue(self.data("validate", "@sample:1")["valid"])
        _, origin = data_selection.extract(argparse.Namespace(data="@sample:1"))
        self.assertEqual(origin["github_commit"], COMMIT)
        self.assertNotIn("private", json.dumps(origin))
        self.assertIn(COMMIT, " ".join(data_selection.description(origin)))
        self.assertNotIn("test_secret", json.dumps(data_store.listing()))
        self.connection.assert_not_called()

    def test_public_links_and_preview_leave_no_snapshot(self):
        for url in [
            PIN,
            "https://raw.githubusercontent.com/team/private/main/sample.csv",
            "https://raw.githubusercontent.com/team/private/refs/heads/main/sample.csv",
        ]:
            self.serve()
            r = self.data("preview", url, "--limit", "1")
            self.assertEqual(len(r["rows"]), 1)
            self.assertEqual(r["github"]["source"], PIN)
            self.assertIn(PIN, data_cli.render("preview", r))
        self.assertFalse(Path(".eql").exists())
        for call in self.conn.request.call_args_list:
            self.assertNotIn("Authorization", call.kwargs["headers"])

    def test_versions_diff_and_shared_storage(self):
        for commit, version in [(COMMIT, 1), (COMMIT, 1), ("f" * 40, 2)]:
            self.serve(commit=commit)
            self.assertEqual(self.data("add", URI)["version"], version)
        self.assertEqual(self.data("usage")["snapshots"], 1)
        self.serve(b"x,y\n1,2\n")
        result = self.data("diff", "@sample:1", URI)
        self.assertFalse(result["same"])
        self.assertEqual(result["github"]["other"], PIN)
        self.assertEqual(result["rows"], [14, 1])

    def test_nested_browse_and_pinned_url(self):
        folder = {"path": "results", "type": "tree", "mode": "040000", "sha": "c" * 40}
        item = file(path="my results.csv")
        self.responses(
            head(),
            tree(folder),
            tree(
                item,
                file(path="link.csv", mode="120000"),
                file(path="run.py"),
                folder,
                sha=folder["sha"],
            ),
        )
        r = self.data("github", "team/private/results")
        self.assertEqual([e["name"] for e in r["entries"]], ["my results.csv", "results"])
        self.assertIn("folder", data_cli.render("github", r))
        link = r["entries"][0]["url"]
        self.assertTrue(link.endswith("/results/my%20results.csv"))
        self.responses(head(), tree(folder), tree(item, sha=folder["sha"]), Response(CSV))
        self.assertEqual(self.data("add", link, "--name", "results")["source"], link)

    def test_rejects_invalid_addresses_before_network(self):
        for url in [
            "https://github.com.example.org/a/b/blob/main/data.csv",
            "https://user:pass@github.com/a/b/blob/main/data.csv",
            URI + "?token=secret",
            URI + "#line",
            "github://org/repo/%2e%2e/x.csv",
            "github://org/repo/a%2fb.csv",
            "github://org/repo/%00.csv",
            "github://org/repo/code.py",
            "github://org/repo/",
            "file:///tmp/test.csv",
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.data("add", url)
        with self.assertRaises(ValueError):
            self.data("add", PIN, "--ref", "other")
        with self.assertRaises(ValueError):
            self.data("add", "local.csv", "--auth")
        with patch.dict(os.environ, {gh.TOKEN: ""}), self.assertRaisesRegex(ValueError, gh.TOKEN):
            self.data("add", URI, "--auth")
        self.connection.assert_not_called()

    def test_http_failure_has_no_redirect_or_server_body_in_output(self):
        for code, message in [
            (302, "redirect"),
            (403, "rate limit"),
            (404, "revision"),
            (502, "502"),
        ]:
            self.conn.reset_mock()
            self.responses(Response(b"test_secret", code))
            out = io.StringIO()
            with redirect_stdout(out), self.assertRaises(SystemExit):
                data_cli.main(["add", URI, "--json", "--auth"])
            self.assertIn(message, json.loads(out.getvalue())["error"])
            self.assertNotIn("test_secret", out.getvalue())
            self.assertEqual(self.conn.request.call_count, 1)
        self.responses(TimeoutError("test_secret"))
        with self.assertRaisesRegex(ValueError, "connection"):
            self.data("add", URI)

    def test_corruption_limits_and_unsupported_git_objects(self):
        for responses, message in [
            ([head("f" * 40)], "different commit"),
            ([head(), tree(file(), truncated=True)], "incomplete"),
            ([head(), tree()], "path not found"),
            ([head(), tree(file(mode="120000"))], "regular"),
            ([head(), tree(file(mode="160000", type="commit"))], "regular"),
            ([head(), tree(file(size=gh.MAX_FILE + 1))], "64 MiB"),
            ([head(), tree(file()), Response(CSV[:-1])], "blob check"),
            ([head(), tree(file()), Response(CSV.upper())], "blob check"),
            ([head(), tree(file()), Response(CSV + b"!")], "allowed size"),
            ([Response(b"not JSON")], "metadata"),
        ]:
            self.responses(*responses)
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.data("add", PIN)
        self.serve(b"version https://git-lfs.github.com/spec/v1\noid sha256:123")
        with self.assertRaisesRegex(ValueError, "LFS"):
            self.data("add", URI)
        self.serve(b"x,y\n1,2,3")
        with self.assertRaisesRegex(ValueError, "fields"):
            self.data("add", URI)
        self.assertEqual(data_store.listing(), [])
