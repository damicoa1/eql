"""Local readers. Each yields a header followed by rows of scalar values."""

import csv
import json
import math
import sqlite3
from contextlib import closing
from datetime import date, time
from decimal import Decimal
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

DELIMITED = {".csv": ",", ".tsv": "\t"}
DATABASES = {".sqlite", ".sqlite3", ".db"}
COLUMNAR = {".parquet", ".arrow", ".feather"}
FORMATS = set(DELIMITED) | DATABASES | COLUMNAR | {".json", ".jsonl", ".ndjson", ".xlsx"}
MAX_JSON = 16 * 1024 * 1024
MAX_ROW = 4 * 1024 * 1024


def header(values):
    if not 1 <= len(values) <= 512:
        raise ValueError("expected between 1 and 512 columns")
    if any(
        not isinstance(v, str) or not v.strip() or len(v) > 256 or not v.isprintable()
        for v in values
    ):
        raise ValueError("column names must be nonempty printable text up to 256 characters")
    names = [v.strip() for v in values]
    if len(set(names)) != len(names):
        raise ValueError("duplicate column names")
    return names


def scalar(value):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite number")
        return value
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, Decimal) and value.is_finite():
        return str(value)
    raise ValueError("expected flat scalar values, without nested data or binary objects")


def object_fields(pairs):
    fields = dict(pairs)
    if len(pairs) != len(fields):
        raise ValueError("duplicate JSON field")
    return fields


def json_document(path):
    if path.stat().st_size > MAX_JSON:
        raise ValueError("JSON documents over 16 MiB must be converted to JSONL")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=object_fields)
    except RecursionError as exc:
        raise ValueError("expected a flat JSON table") from exc


def json_lines(path):
    with path.open("rb") as stream:
        line = 0
        while raw := stream.readline(MAX_ROW + 1):
            line += 1
            if len(raw) > MAX_ROW:
                raise ValueError(f"line {line} exceeds 4 MiB")
            if raw.strip():
                try:
                    yield json.loads(raw.decode("utf-8-sig"), object_pairs_hook=object_fields)
                except (ValueError, RecursionError) as exc:
                    raise ValueError(f"invalid JSON at line {line}") from exc


def records(rows):
    fields = None
    for index, record in enumerate(rows, 1):
        if not isinstance(record, dict):
            raise TypeError(f"row {index} must be a JSON object")
        if fields is None:
            fields = list(record)
            yield fields
        if record.keys() != set(fields):
            raise ValueError(f"row {index} has different JSON fields")
        yield [record[k] for k in fields]


def json_rows(path):
    obj = json_document(path)
    if isinstance(obj, list):
        yield from records(obj)
    elif isinstance(obj, dict) and set(obj) in (
        {"train", "test"},
        {"controls", "output", "train", "test"},
    ):
        controls = obj.get("controls", ["x"])
        if not isinstance(controls, list):
            raise TypeError("expected a controls array")
        yield [*controls, obj.get("output", "y"), "split"]
        for split in ("train", "test"):
            if not isinstance(obj[split], list):
                raise TypeError(f"expected an array for {split}")
            for row in obj[split]:
                if not isinstance(row, list):
                    raise TypeError(f"invalid {split} row")
                yield [*row, split]
    else:
        raise ValueError("expected an array of flat JSON objects or a eql train/test table")


def choose(names, requested, flag):
    if requested in names:
        return requested
    if len(names) == 1 and requested is None:
        return names[0]
    choices = ", ".join(repr(n) for n in names[:20]) or "(none)"
    raise ValueError(f"select a source with {flag}. Available choices · {choices}")


def database_rows(path, table):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        names = [
            r[1]
            for r in db.execute("PRAGMA main.table_list")
            if r[2] == "table" and not r[1].startswith("sqlite_")
        ]
        name = choose(sorted(names), table, "--table")
        quoted = name.replace('"', '""')
        cursor = db.execute(f'SELECT * FROM main."{quoted}"')
        yield [d[0] for d in cursor.description]
        yield from cursor


def workbook(path, sheet):
    try:
        import openpyxl
    except ImportError as exc:
        raise ValueError("XLSX requires openpyxl and defusedxml. See ./eql data setup") from exc
    if not openpyxl.DEFUSEDXML:
        raise ValueError("XLSX requires defusedxml. See ./eql data setup")
    with ZipFile(path) as archive:
        if sum(entry.file_size for entry in archive.infolist()) > 512 * 1024**2:
            raise ValueError("XLSX exceeds 512 MiB uncompressed")
    with closing(openpyxl.load_workbook(path, read_only=True, keep_links=False)) as book:
        tab = book[choose(book.sheetnames, sheet, "--sheet")]
        for row in tab.iter_rows():
            if any(c.data_type in ("f", "e") for c in row):
                raise ValueError("export spreadsheet formulas and errors as plain values first")
            yield [c.value for c in row]


def columnar(path):
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise ValueError("Parquet and Arrow require pyarrow. See ./eql data setup") from exc
    with pa.memory_map(str(path), "r") as stream:
        if path.suffix.lower() == ".parquet":
            table = pq.ParquetFile(stream)
            yield table.schema_arrow.names
            batches = table.iter_batches(batch_size=4096)
        else:
            table = pa.ipc.open_file(stream)
            yield table.schema.names
            batches = (table.get_batch(i) for i in range(table.num_record_batches))
        for batch in batches:
            yield from zip(*(c.to_pylist() for c in batch.columns), strict=True)


def read_file(path, table, sheet):
    ext = path.suffix.lower()
    if table is not None and ext not in DATABASES:
        raise ValueError("--table requires a SQLite file")
    if sheet is not None and ext != ".xlsx":
        raise ValueError("--sheet requires an XLSX file")
    if ext in DELIMITED:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            yield from csv.reader(stream, delimiter=DELIMITED[ext], strict=True)
    elif ext == ".json":
        yield from json_rows(path)
    elif ext in (".jsonl", ".ndjson"):
        yield from records(json_lines(path))
    elif ext in DATABASES:
        yield from database_rows(path, table)
    elif ext == ".xlsx":
        yield from workbook(path, sheet)
    elif ext in COLUMNAR:
        yield from columnar(path)
    else:
        raise ValueError("unsupported file format. See ./eql data --help")


def files(path):
    if path.is_file():
        return [path]
    if path.is_dir():
        paths = sorted(
            p
            for p in path.iterdir()
            if not p.name.startswith((".", "~$"))
            and not p.is_symlink()
            and p.is_file()
            and p.suffix.lower() in FORMATS
        )
        if paths:
            return paths
    raise ValueError("expected a local file or folder containing supported data files")


def rows(path, table=None, sheet=None):
    names = None
    for file in files(Path(path)):
        try:
            with closing(read_file(file, table, sheet)) as stream:
                columns = header(next(stream, []))
                if names is None:
                    names = columns
                    yield names
                elif set(columns) != set(names):
                    raise ValueError("folder members have different columns")
                order = [columns.index(k) for k in names]
                count = 0
                for count, row in enumerate(stream, 1):
                    if len(row) != len(names):
                        raise ValueError(
                            f"row {count} has {len(row)} fields, expected {len(names)}"
                        )
                    yield [scalar(row[j]) for j in order]
                if not count:
                    raise ValueError("no data rows")
        except (
            OSError,
            sqlite3.Error,
            csv.Error,
            ValueError,
            RecursionError,
            BadZipFile,
            ParseError,
            NotImplementedError,
            KeyError,
            TypeError,
        ) as exc:
            raise ValueError(f"{file.name} · {exc}") from exc
