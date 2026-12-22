"""Bounded, read-only snapshots of database tables. No user-supplied SQL."""

import json
import re
import ssl
import time
from contextlib import closing, contextmanager
from urllib.parse import unquote, urlsplit
from uuid import UUID

import data_sources
import workspace
from data_remote import MAX_BYTES, RemoteError, identifier


def connection_options(kind, scope):
    var = f"EQL_{kind.upper()}_URL"
    value = workspace.setting(var, "")
    mysql = kind == "mysql"
    try:
        uri = urlsplit(value)
        hostname = uri.hostname
        port = uri.port or (3306 if mysql else 5432)
        database = unquote(uri.path[1:])
        valid = (
            uri.scheme in (("mysql",) if mysql else ("postgres", "postgresql"))
            and hostname
            and re.fullmatch("[a-zA-Z0-9._:-]+", hostname)
            and uri.username
            and uri.password
            and value.isprintable()
            and not uri.fragment
            and re.fullmatch("[a-zA-Z0-9_.-]+", database)
            and uri.port != 0
        )
    except ValueError:
        valid = False
    if not valid:
        raise RemoteError(
            f"set {var} to a read-only connection URL with user, password, host and database"
        )
    if mysql and scope != database:
        raise RemoteError("use the MySQL database named in EQL_MYSQL_URL")
    local = hostname in ("127.0.0.1", "::1") and uri.query == "sslmode=disable"
    if not local and uri.query not in ("", "sslmode=verify-full"):
        raise RemoteError(
            "only sslmode=verify-full is accepted remotely. Configure a CA file separately"
        )
    ca = workspace.setting(f"EQL_{kind.upper()}_CA")
    options = {
        "host": hostname,
        "port": port,
        "user": unquote(uri.username),
        "password": unquote(uri.password),
        "connect_timeout": 10,
    }
    if mysql:
        options.update(
            database=database,
            read_timeout=25,
            write_timeout=10,
            local_infile=False,
            ssl_disabled=local,
            ssl=None if local else ssl.create_default_context(cafile=ca),
        )
    else:
        options.update(
            dbname=database, sslmode="disable" if local else "verify-full", prepare_threshold=None
        )
        if not local:
            options["sslrootcert"] = ca or "system"
    return options


@contextmanager
def database(target):
    options = connection_options(target.kind, target.scope)
    mysql = target.kind == "mysql"
    if mysql:
        import pymysql

        conn = pymysql.connect(**options, cursorclass=pymysql.cursors.SSCursor)
    else:
        import psycopg

        conn = psycopg.connect(**options)
    with closing(conn):
        try:
            with conn.cursor() as control:
                if mysql:
                    control.execute("START TRANSACTION READ ONLY")
                else:
                    control.execute("SET TRANSACTION READ ONLY")
                    control.execute("SET LOCAL statement_timeout = '20s'")
                    control.execute("SET LOCAL search_path = pg_catalog")
            with conn.cursor() if mysql else conn.cursor(name="eql_snapshot") as cursor:
                yield cursor
        finally:
            conn.rollback()


def bigquery(target, auth):
    if not auth:
        raise RemoteError("BigQuery requires --auth and Google Application Default Credentials")
    from google.cloud import bigquery

    return bigquery.Client(project=target.scope.split("/")[0])


def browse(target, args):
    n = args.limit + 1
    if target.kind == "bigquery":
        with closing(bigquery(target, args.auth)) as client:
            tables = client.list_tables(
                target.scope.replace("/", "."), max_results=n, timeout=20, retry=None
            )
            names = [t.table_id for t in tables if t.table_type == "TABLE"]
    else:
        with database(target) as cursor:
            cursor.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = %s AND table_type = 'BASE TABLE' "
                "ORDER BY table_name LIMIT %s",
                (target.scope, n),
            )
            names = [row[0] for row in cursor]
    return [{"uri": target.uri + name} for name in names if identifier(name)]


def select_columns(value):
    if value is None:
        return []
    names = value.split(",")
    if len(names) > 512 or len(names) != len(set(names)) or not all(map(identifier, names)):
        raise RemoteError("use --columns with comma-separated unique simple column names")
    return names


def sql_rows(target, columns, limit):
    mysql = target.kind == "mysql"
    mark = "`" if mysql else '"'

    def quoted(name):
        if not identifier(name):
            raise RemoteError("invalid database identifier")
        return mark + name + mark

    fields = ", ".join(map(quoted, columns)) or "*"
    table = quoted(target.scope) + "." + quoted(target.path)
    hint = "/*+ MAX_EXECUTION_TIME(20000) */ " if mysql else ""
    with database(target) as cursor:
        cursor.execute(f"SELECT {hint}{fields} FROM {table} LIMIT %s", (limit,))
        yield [c[0] for c in cursor.description]
        yield from cursor


def bq_rows(target, columns, limit, auth):
    with closing(bigquery(target, auth)) as client:
        table = client.get_table(
            (target.scope + "/" + target.path).replace("/", "."), timeout=15, retry=None
        )
        if table.table_type != "TABLE":
            raise RemoteError("select a native BigQuery table")
        fields = {field.name: field for field in table.schema}
        if any(name not in fields for name in columns):
            raise RemoteError("unknown BigQuery column")
        names = columns or list(fields)
        # Ask for native schema order and project the requested order by name.
        selected = [field for name, field in fields.items() if name in names]
        if any(
            f.mode == "REPEATED" or f.field_type in ("RECORD", "STRUCT", "BYTES", "JSON")
            for f in selected
        ):
            raise RemoteError("select flat scalar BigQuery fields using --columns")
        yield names
        rows = client.list_rows(
            table,
            selected_fields=selected,
            max_results=limit,
            page_size=min(limit, 500),
            timeout=20,
            retry=None,
        )
        for row in rows:
            yield [row[name] for name in names]


def fetch(target, path, args):
    columns = select_columns(args.columns)
    preview = args.operation == "preview"
    cap = args.limit if preview else args.max_rows if args.max_rows is not None else 10000
    if not 1 <= cap <= 100000:
        raise RemoteError("choose --max-rows between 1 and 100000")
    limit = cap if preview else cap + 1
    source = (
        bq_rows(target, columns, limit, args.auth)
        if target.kind == "bigquery"
        else sql_rows(target, columns, limit)
    )
    rows = []
    total = 0
    deadline = time.monotonic() + 90
    with closing(source):
        names = next(source)
        try:
            names = data_sources.header(names)
        except ValueError:
            raise RemoteError("select up to 512 distinct columns with printable names") from None
        for row in source:
            if len(rows) >= cap:
                raise RemoteError(
                    f"table exceeds {cap} rows. Raise --max-rows up to 100000 or use a smaller table"
                )
            if time.monotonic() > deadline:
                raise RemoteError("table read timed out. Choose a smaller table")
            try:
                record = {
                    k: str(v) if isinstance(v, UUID) else data_sources.scalar(v)
                    for k, v in zip(names, row, strict=True)
                }
                raw = (
                    json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                    + "\n"
                ).encode()
            except (TypeError, ValueError):
                raise RemoteError(
                    "select flat scalar columns with finite values using --columns"
                ) from None
            total += len(raw)
            if len(raw) > data_sources.MAX_ROW or total > MAX_BYTES:
                raise RemoteError(
                    "table exceeds 64 MiB or a row exceeds 4 MiB. Select fewer columns"
                )
            rows.append(raw)
    if not rows:
        raise RemoteError("the table returned no visible rows")
    # Databases need not return rows in a stable order. Canonicalize complete snapshots locally.
    if not preview:
        rows.sort()
    with path.open("wb") as stream:
        stream.writelines(rows)
    return target.uri + (" · columns " + ",".join(columns) if columns else "")
