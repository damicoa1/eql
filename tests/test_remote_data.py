"""Offline provider fixtures exercise the real CLI, readers and private catalog."""

import argparse
import io
import json
import os
import ssl
import sys
import tempfile
import unittest
from contextlib import chdir, nullcontext, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/eql/scripts"))
import data_cli
import data_objects
import data_remote
import data_selection
import data_store
import data_tables

CSV = (ROOT / "examples/measurements.csv").read_bytes()
S3 = "s3://dataset-bucket/results/test.csv"
GS = "gs://dataset-bucket/results/test.csv"
BQ = "bigquery://sample-project/readings/trial"
PG = "postgres://public/trial"


class Connectors(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.client = self.enterContext(patch.object(data_objects, "client"))
        self.cloud = self.client.return_value

    def data(self, *args):
        return data_cli.run(data_cli.parser().parse_args(args))

    def object(self, content=CSV, **kwargs):
        result = {"Body": io.BytesIO(content), "ContentLength": len(content), "ETag": '"01abc"'}
        result.update(kwargs)
        self.cloud.get_object.return_value = result
        return result["Body"]

    def test_setup_no_credentials_or_client_needed(self):
        with patch.dict(os.environ, {"EQL_POSTGRES_URL": "secret"}):
            for name in [*data_remote.DRIVERS, "postgresql", "gcs"]:
                info = self.data("setup", name)
                self.assertIn(info["example"], data_cli.render("setup", info))
                self.assertNotIn("secret", json.dumps(info))
        self.client.assert_not_called()

    def test_invalid_uris_and_options_do_not_fetch(self):
        for value in [
            "postgres://user:pass@host/table",
            "s3://user@bucket/path.csv",
            "gs://dataset-bucket/data.csv?signature=secret",
            "gs://bad/../a.csv",
            "s3://bucket/%00.csv",
            "s3://bucket/file.sh",
            "bigquery://project/schema/a%20b",
            "mysql://db/items;DELETE",
            "supabase://public/table/extra",
            "postgres://public/a.b",
        ]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.data("add", value)
        for args in [
            (S3, "--max-rows", "2"),
            (S3, "--columns", "x"),
            (PG, "--revision", "1"),
            (PG, "--table", "trial"),
            (PG, "--columns", "a,(SELECT now())"),
            (PG, "--max-rows", "0"),
            (BQ,),
            (PG, "--auth"),
            (S3, "--ref", "main"),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.data("add", *args)
        self.client.assert_not_called()
        self.assertEqual(data_store.listing(), [])

    def test_s3_version_pinning_and_offline_reuse(self):
        for version, index in [("v1", 1), ("v1", 1), ("v2", 2)]:
            body = self.object(VersionId=version)
            result = self.data("add", S3, "--auth", "--revision", version)
            self.assertTrue(body.closed)
            self.assertEqual(result["version"], index)
            self.assertIn(version, result["source"])
            self.assertEqual(self.cloud.get_object.call_args.kwargs["VersionId"], version)
        self.client.assert_called_with("s3", True)
        self.client.reset_mock()
        self.assertEqual(self.data("usage")["snapshots"], 1)
        self.assertTrue(self.data("validate", "@test:1")["valid"])
        table, origin = data_selection.extract(argparse.Namespace(data="@test:1"))
        self.assertEqual(len(table["test"]), 4)
        self.assertNotIn("dataset-bucket", json.dumps(origin))
        self.client.assert_not_called()
        local = Path("source.csv")
        local.write_bytes(CSV)
        self.assertEqual(self.data("add", str(local), "--name", "test")["version"], 3)

    def test_s3_etag_and_no_implicit_auth(self):
        self.object()
        added = self.data("add", S3)
        self.client.assert_called_with("s3", False)
        self.assertIn("etag:01abc", added["source"])
        self.object()
        diff = self.data("diff", "@test", S3, "--revision", "etag:01abc")
        self.assertTrue(diff["same"])
        self.assertEqual(self.cloud.get_object.call_args.kwargs["IfMatch"], '"01abc"')
        self.assertIn(S3, data_cli.render("diff", diff))

    def test_size_and_revision_errors_do_not_publish_partial_data(self):
        for size in [0, 1, len(CSV) + 1, data_remote.MAX_BYTES + 1]:
            body = self.object(ContentLength=size)
            with self.assertRaises(ValueError):
                self.data("add", S3)
            self.assertTrue(body.closed)
        self.object(VersionId="changed")
        with self.assertRaisesRegex(ValueError, "revision"):
            self.data("add", S3, "--revision", "expected")
        self.assertEqual(data_store.listing(), [])

    def test_gcs_pins_generation_and_checks_size(self):
        blob = self.cloud.bucket.return_value.get_blob.return_value
        blob.size = len(CSV)
        blob.generation = 32
        blob.download_to_file.side_effect = lambda stream, **kw: stream.write(CSV)
        result = self.data("inspect", GS, "--revision", "32")
        self.assertEqual(result["rows"], 14)
        self.assertEqual(blob.download_to_file.call_args.kwargs["if_generation_match"], 32)
        self.assertEqual(blob.download_to_file.call_args.kwargs["checksum"], "crc32c")
        self.client.assert_called_with("gs", False)
        with self.assertRaisesRegex(ValueError, "generation"):
            self.data("add", GS, "--revision", "31")
        blob.size += 1
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.data("add", GS)
        self.assertFalse(Path(".eql").exists())

    def test_browse_prefix_and_limit(self):
        self.cloud.list_objects_v2.return_value = {
            "Contents": [{"Key": "a b.csv", "Size": 16}, {"Key": "abc.csv", "Size": 24}]
        }
        result = self.data("browse", "s3://dataset-bucket/a", "--limit", "1")
        self.assertTrue(result["more"])
        self.assertEqual(result["entries"][0]["uri"], "s3://dataset-bucket/a%20b.csv")
        self.assertEqual(self.cloud.list_objects_v2.call_args.kwargs["MaxKeys"], 2)
        self.cloud.list_blobs.return_value = [SimpleNamespace(name="d/e.json", size=600)]
        result = self.data("browse", "gs://dataset-bucket/d/", "--auth")
        self.assertIn("gs://dataset-bucket/d/e.json", data_cli.render("browse", result))
        self.client.assert_called_with("gs", True)

    def test_errors_are_redacted(self):
        self.client.side_effect = RuntimeError("secret password")
        out = io.StringIO()
        with self.assertRaises(SystemExit), redirect_stdout(out):
            data_cli.main(["preview", GS, "--auth", "--json"])
        self.assertNotIn("secret", out.getvalue())
        self.assertIn("setup gs", json.loads(out.getvalue())["error"])
        with (
            patch.dict(os.environ, {"EQL_POSTGRES_URL": "not_a_secret_uri"}),
            self.assertRaisesRegex(ValueError, "EQL_POSTGRES_URL") as err,
        ):
            self.data("add", PG)
        self.assertNotIn("not_a_secret_uri", str(err.exception))

    def test_database_options_verify_remote_tls(self):
        for driver in ("mysql", "supabase", "postgres"):
            key = "EQL_" + driver.upper() + "_URL"
            scheme = "mysql" if driver == "mysql" else "postgresql"
            value = f"{scheme}://reader:x%23y@example.org/db"
            with patch.dict(os.environ, {key: value}):
                options = data_tables.connection_options(driver, "db")
                self.assertEqual(options["password"], "x#y")
                if driver == "mysql":
                    self.assertTrue(options["ssl"].check_hostname)
                    self.assertEqual(options["ssl"].verify_mode, ssl.CERT_REQUIRED)
                    self.assertFalse(options["local_infile"])
                    with self.assertRaises(ValueError):
                        data_tables.connection_options(driver, "other")
                else:
                    self.assertEqual(options["sslmode"], "verify-full")
            with (
                patch.dict(os.environ, {key: value + "?sslmode=disable"}),
                self.assertRaises(ValueError),
            ):
                data_tables.connection_options(driver, "db")

    def test_database_read_only_and_rollback(self):
        for kind in ["mysql", "supabase", "postgres"]:
            driver = "pymysql" if kind == "mysql" else "psycopg"
            module = MagicMock()
            conn = module.connect.return_value
            control = conn.cursor.return_value.__enter__.return_value
            with (
                patch.dict(sys.modules, {driver: module}),
                patch.object(data_tables, "connection_options", return_value={}),
                self.assertRaises(RuntimeError),
                data_tables.database(data_remote.parse(f"{kind}://lab/test")),
            ):
                raise RuntimeError("cancel")
            self.assertIn("READ ONLY", control.execute.call_args_list[0].args[0])
            conn.rollback.assert_called_once()
            conn.close.assert_called_once()

    def test_sql_projection_cap_and_stable_snapshot(self):
        cursor = MagicMock()
        cursor.description = [("x",), ("y",)]
        with patch.object(data_tables, "database", return_value=nullcontext(cursor)):
            for rows in [[(2, 4), (1, 2)], [(1, 2), (2, 4)]]:
                cursor.__iter__.return_value = rows
                result = self.data("add", PG, "--columns", "x,y", "--max-rows", "2")
                self.assertEqual(result["version"], 1)
                self.assertEqual(
                    cursor.execute.call_args.args,
                    ('SELECT "x", "y" FROM "public"."trial" LIMIT %s', (3,)),
                )
            with self.assertRaisesRegex(ValueError, "exceeds"):
                self.data("add", PG, "--max-rows", "1")
            cursor.__iter__.return_value = [(1, 2)]
            self.data("preview", "mysql://lab/trials", "--limit", "1")
            self.assertIn("`lab`.`trials`", cursor.execute.call_args.args[0])
            self.assertEqual(cursor.execute.call_args.args[1], (1,))
            cursor.__iter__.return_value = [(1, b"binary")]
            with self.assertRaisesRegex(ValueError, "scalar"):
                self.data("add", PG)
        self.assertEqual(self.data("usage")["versions"], 1)

    def test_bigquery_reads_rows_without_sql_jobs(self):
        with patch.object(data_tables, "bigquery") as make:
            client = make.return_value
            table = client.get_table.return_value
            table.table_type = "TABLE"
            table.schema = [
                SimpleNamespace(name=k, mode="NULLABLE", field_type="INT64")
                for k in ["x", "y", "hidden"]
            ]
            client.list_rows.return_value = [{"x": 1, "y": 2}]
            result = self.data("preview", BQ, "--auth", "--columns", "y,x", "--limit", "1")
            self.assertEqual(result["rows"], [[2, 1]])
            opts = client.list_rows.call_args.kwargs
            self.assertEqual(opts["max_results"], 1)
            self.assertEqual([f.name for f in opts["selected_fields"]], ["x", "y"])
            client.query.assert_not_called()
            table.table_type = "VIEW"
            with self.assertRaisesRegex(ValueError, "native"):
                self.data("add", BQ, "--auth")
            client.close.assert_called()

    def test_bigquery_sdk_tabledata_transport(self):
        try:
            from google.auth.credentials import AnonymousCredentials
            from google.cloud import bigquery
        except ImportError:
            self.skipTest("optional BigQuery driver")
        client = bigquery.Client(project="sample-project", credentials=AnonymousCredentials())
        table = {
            "tableReference": {
                "projectId": "sample-project",
                "datasetId": "readings",
                "tableId": "trial",
            },
            "type": "TABLE",
            "schema": {
                "fields": [{"name": "x", "type": "INTEGER"}, {"name": "y", "type": "STRING"}]
            },
        }
        page = {"totalRows": "1", "rows": [{"f": [{"v": "3"}, {"v": "blue"}]}]}
        with (
            patch.object(data_tables, "bigquery", return_value=client),
            patch.object(client, "_call_api", side_effect=[table, page]) as api,
        ):
            result = self.data("preview", BQ, "--auth", "--columns", "y,x")
            self.assertEqual(result["rows"], [["blue", 3]])
            self.assertTrue(api.call_args.kwargs["path"].endswith("/tables/trial/data"))
            self.assertEqual(api.call_args.kwargs["method"], "GET")
