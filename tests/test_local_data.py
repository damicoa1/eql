import argparse
import importlib.util
import json
import math
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir, closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / ".agents/skills/eql/scripts"
sys.path.insert(0, str(SCRIPTS))
import data_cli
import data_profile
import data_selection
import data_store
import evolution
import orchestration

EXAMPLE = ROOT / "examples/measurements.csv"


class LocalDataTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))

    def cli(self, *args, status=0):
        tool = subprocess.run(
            [sys.executable, str(SCRIPTS / "eql.py"), *map(str, args)],
            check=False,
            text=True,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(tool.returncode, status, tool.stderr)
        self.assertNotIn("Traceback", tool.stderr)
        return json.loads(tool.stdout) if "--json" in args and tool.stdout else tool.stdout

    def data(self, *args):
        return data_cli.run(data_cli.parser().parse_args(list(map(str, args))))

    def file(self, body, name="rows.csv"):
        path = Path(name)
        path.write_text(body, encoding="utf-8")
        return path

    def test_profile_types_missing_mixed_duplicate_invalid_and_preview(self):
        file = self.file('\ufefft,n,label\n1,1,"east,1"\n2,3,west\n2,3,west\n3,,\n4,NaN,12\n')
        result = self.cli("data", "validate", file, "--json", status=1)
        self.assertEqual(result["duplicates"], 1)
        self.assertFalse(result["valid"])
        x, y, label = result["columns"]
        self.assertEqual(x["type"], "integer")
        self.assertEqual(label["type"], "mixed")
        self.assertEqual((y["numeric"], y["invalid"], y["missing"]), (3, 1, 1))
        self.assertAlmostEqual(y["mean"], 7 / 3)
        self.assertAlmostEqual(y["stddev"], math.sqrt(8 / 9))
        self.assertEqual(self.data("preview", file, "--limit", 1)["rows"], [["1", "1", "east,1"]])
        self.assertFalse(Path(".eql").exists())

    def test_json_jsonl_and_tsv_folder_order(self):
        root = Path("input")
        root.mkdir()
        self.file('[{"x":1,"y":2}]', "input/01.json")
        self.file('{"y":4,"x":3}\n{"x":5,"y":6}\n', "input/02.jsonl")
        self.file("y\tx\n8\t7\n", "input/03.tsv")
        self.file("ignored", "input/file.txt")
        self.file("ignored", "input/.hidden.csv")
        self.assertEqual(self.data("preview", root)["rows"], [[1, 2], [3, 4], [5, 6], ["7", "8"]])
        self.file("x,z\n1,2", "input/wrong.csv")
        with self.assertRaisesRegex(ValueError, "different columns"):
            self.data("add", root)
        self.assertFalse(data_store.listing())

    def test_malformed_inputs_fail_before_registration(self):
        for text, ext in [
            ("x,x\n0,1", "csv"),
            ("x,y\n0,1,2", "csv"),
            ("x,y\n", "csv"),
            ("a,\n1,2", "csv"),
            ('{"x":1,"x":2}', "jsonl"),
            ('{"x": []}', "ndjson"),
            ('[{"x":2},{"y":3}]', "json"),
            ('[{"x":NaN}]', "json"),
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.data("add", self.file(text, "bad." + ext))
        self.assertFalse(data_store.listing())

    def test_sqlite_table_selection_is_read_only(self):
        file = Path("source.db")
        with closing(sqlite3.connect(file)) as db, db:
            db.execute('CREATE TABLE "odd table"(a,b)')
            db.execute("CREATE TABLE other(x)")
            db.execute('INSERT INTO "odd table" VALUES(1,2)')
        before = file.read_bytes()
        for flags in [[], ["--table", 'odd table"; DROP TABLE other;--']]:
            with self.assertRaisesRegex(ValueError, "Available choices"):
                self.data("inspect", file, *flags)
        self.assertEqual(self.data("preview", file, "--table", "odd table")["rows"], [[1, 2]])
        entry = self.data("add", file, "--table", "odd table")
        self.assertEqual(entry["rows"], 1)
        self.assertEqual(before, file.read_bytes())
        self.assertEqual(self.data("preview", "@source")["rows"], [[1, 2]])

    def test_versions_are_immutable_deduplicated_and_checked(self):
        p = self.file("x,y\n1,2\n3,4")
        initial = self.data("add", p)
        self.assertEqual(self.data("add", p), initial)
        self.assertEqual(self.data("add", p, "--name", "mirror")["sha256"], initial["sha256"])
        p.write_text("x,y,z\n1,2,a\n3,6,b")
        new = self.data("add", p)
        self.assertEqual(new["version"], 2)
        p.unlink()
        usage = self.data("usage")
        self.assertEqual((usage["versions"], usage["snapshots"], usage["rows"]), (3, 2, 4))
        self.assertEqual(self.cli("data", "--json")["datasets"][0]["name"], "mirror")
        self.assertEqual(self.data("preview", "@rows:1")["rows"][1], ["3", "4"])
        delta = self.data("diff", "@rows:1", "@rows")
        self.assertEqual(delta["added"], ["z"])
        self.assertEqual(delta["changed"]["y"]["mean"], [3, 4])
        snap = data_store.location(new["sha256"])
        self.assertFalse(snap.stat().st_mode & 0o077)
        snap.write_text("changed")
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            self.data("profile", "@rows")

    def test_large_selection_is_deterministic_target_blind_and_bounded(self):
        def extract(delta):
            path = self.file(
                "id,x,target\n" + "".join(f"tag,{i},{i * 2 + delta}\n" for i in range(1000))
            )
            return data_selection.extract(
                argparse.Namespace(data=path, inputs=["x"], output="target")
            )

        a, first = extract(1)
        b, second = extract(-3)
        self.assertNotEqual(first["sha256"], second["sha256"])
        self.assertEqual(first["selected_rows"], second["selected_rows"])
        self.assertEqual([len(a[k]) for k in ("train", "test")], [128, 16])
        self.assertFalse({v[0] for v in a["train"]} & {v[0] for v in b["test"]})
        self.assertEqual(first["rows"], 1000)

    def test_no_cross_split_duplicates_or_implicit_missing_inputs(self):
        for bad in ["1,7,test", "-0,1,test", "5,2,valid", "6,,test", "7,no,test", "9,inf,test"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                data_selection.extract(
                    argparse.Namespace(data=self.file("x,y,split\n1,2,train\n0,0,train\n" + bad))
                )
        self.cli("lab", "run", "--inputs", "x", status=1)
        self.assertFalse(Path(".eql").exists())

    def test_lab_replay_and_export_survive_source_deletion(self):
        path = Path("private-source.csv")
        shutil.copy(EXAMPLE, path)
        entry = self.cli("data", "add", path, "--name", "trial", "--json")
        path.unlink()
        db = "demo.sqlite"
        paused = self.cli(
            "lab",
            "run",
            "--data",
            "@trial",
            "--tolerance",
            0.05,
            "--steps",
            6,
            "--database",
            db,
            "--json",
        )
        self.assertEqual(paused["origin"]["dataset"], "@trial:1")
        self.assertEqual(paused["origin"]["sha256"], entry["sha256"])
        self.assertEqual(paused["origin"]["selected_rows"]["test"], [11, 12, 13, 14])
        self.assertEqual(paused["validation"], [])
        self.assertNotIn("private-source", str(paused))
        self.assertTrue(all("value" not in r for r in paused["predictions"]))
        self.cli("lab", "run", "--database", db, "--output", "y", status=1)
        shutil.rmtree(data_store.data_root())
        complete = self.cli(db, "lab", "run", "--json")
        self.assertEqual(complete["outcome"], "matched")
        self.assertTrue(self.cli(db, "lab", "replay", "--json")["replayed"])
        self.cli(db, "export", "out")
        self.assertIn(entry["sha256"], Path("out/report.md").read_text())

    def test_integer_fitting_uses_the_same_projection(self):
        p = self.file(
            "code,t,value,split\n"
            + "".join(f"id,{i},{i * i + 1},{'train' if i < 5 else 'test'}\n" for i in range(-4, 7))
        )
        args = ["--data", str(p), "--inputs", "t", "--output", "value"]
        parser = argparse.ArgumentParser()
        orchestration.options(parser, int, True)
        spec = orchestration.prepare(parser.parse_args(["Fit", "--offline", *args]), "Fit")[
            "experiment"
        ]
        self.assertEqual(spec["data"]["test"], [[5, 26], [6, 37]])
        self.assertEqual(spec["origin"]["rows"], 11)
        self.assertEqual(
            evolution.prepare(evolution.standalone(int).parse_args(["fit", *args]))["data"],
            spec["data"],
        )
        with self.assertRaises(ValueError):
            data_selection.extract(argparse.Namespace(data=EXAMPLE), integer=True)

    @unittest.skipUnless(shutil.which("rustc"), "Rust unavailable")
    def test_rust_and_python_statistics_agree(self):
        p = self.file("t,note,f\n1,a,4\n2,,1.1\n3,c,-7.3\n4,d,\n")
        self.assertEqual(data_profile.scan(p, rust=True), data_profile.scan(p))

    @unittest.skipUnless(
        importlib.util.find_spec("openpyxl") and importlib.util.find_spec("defusedxml"),
        "optional XLSX dependencies",
    )
    def test_spreadsheet_selection_and_rejected_formulas(self):
        import openpyxl

        book = openpyxl.Workbook()
        tab = book.active
        tab.append(["x", "y"])
        tab.append([1, 2])
        bad = book.create_sheet("calculated")
        bad.append(["x", "y"])
        bad.append([1, "=A2*2"])
        book.save("a.xlsx")
        book.close()
        self.assertEqual(self.data("preview", "a.xlsx", "--sheet", "Sheet")["rows"], [[1, 2]])
        with self.assertRaisesRegex(ValueError, "formulas"):
            self.data("profile", "a.xlsx", "--sheet", "calculated")

    @unittest.skipUnless(importlib.util.find_spec("pyarrow"), "optional Arrow dependency")
    def test_parquet_and_arrow_ipc(self):
        import pyarrow as pa
        import pyarrow.parquet as pq

        t = pa.table({"x": [1, 2, 3], "y": [1.25, None, 3.75]})
        pq.write_table(t, "sample.parquet")
        with pa.ipc.new_file("sample.arrow", t.schema) as writer:
            writer.write_table(t)
        a = self.data("profile", "sample.arrow")
        self.assertEqual(a, self.data("profile", "sample.parquet"))
        self.assertEqual(a["columns"][1]["mean"], 2.5)
