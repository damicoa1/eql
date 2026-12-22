"""Check a single closed theorem with Lean and independently type-check its export with Nanoda."""

import hashlib
import json
import os
import platform
import re
import resource
import shutil
import subprocess
import sys
import tempfile
from itertools import dropwhile
from pathlib import Path

import campaign
import evolution
import experiments
import workspace

VERSION = "4.37.0"
AXIOMS = ["propext", "Classical.choice", "Quot.sound"]
MAX_SOURCE = 64 * 1024
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent.parent if HERE.parent.parent.name == "skills" else HERE.parent
HEADER = re.compile(r"theorem ([A-Za-z][A-Za-z0-9_]*) *: *(.+?) *:= *by\b(.*)")
# Keep the format small and reviewable. This is a filter for trusted local proofs,
# not a security boundary for hostile Lean code.
FORBIDDEN = re.compile(
    r"\b(?:sorry|admit|sorryAx|native_decide|run_\w+|elab\w*|by_elab|unsafe|"
    r"axiom|opaque|def|theorem|lemma|instance|import|initialize|macro\w*|syntax|"
    r"set_option|where|with_reducible_and_instances|implemented_by|extern|"
    r"command|deriving|open|namespace|section|end|notation|attribute|local|"
    r"inductive|structure|class|example|partial|abbrev|mutual|builtin_initialize)\b"
)


def validate(text):
    if (
        re.search(r"[^a-zA-Z0-9_ '.,:(){}\[\]+*/%<>=!^|;@\-∀∃→←↔¬∧∨≠≤≥∣⟨⟩·ℕℤλ]", text)
        or any(x in text for x in ("--", "/-", "-/"))
        or FORBIDDEN.search(text)
    ):
        raise ValueError("use plain Std proof syntax without commands, comments or admissions")


def target(expect, effect):
    if not expect or len(expect) > 16384 or ":=" in expect:
        raise ValueError("provide a closed, one-line Lean proposition with --expect")
    validate(expect)
    return f"¬ ({expect})" if effect == "challenges" else expect


def parse(source):
    lines = source.strip().split("\n")
    if lines[0].strip() == "import Std":
        lines = lines[1:]
    lines = list(dropwhile(lambda line: not line.strip(), lines))
    match = HEADER.fullmatch(lines[0]) if lines else None
    if not match or match[1] == "EqlChecked":
        raise ValueError("expected one theorem NAME : PROPOSITION := by with an indented proof")
    name, statement, first = match.groups()
    target(statement, "supports")
    validate(first)
    for line in lines[1:]:
        if line.strip() and not line.startswith(" "):
            raise ValueError("only one theorem is allowed, indent its proof with spaces")
        validate(line)
    return name, statement, "import Std\n\n" + "\n".join(lines) + "\n"


def fit_proof(db, key):
    """Translate the validated winning formula and both finite data splits to Lean."""
    run = evolution.read(db, key)
    if run["spec"]["task"] != "fit" or not run["certificate"]:
        raise ValueError("choose a completed formula experiment")
    data = experiments.validate_dataset(run["spec"]["data"])
    evolution.replay(run)
    program = run["history"][-1]["pool"][0]["program"]
    experiments.spans(program, "x")
    stack = []
    for token in program.split():
        if token in experiments.BINARY:
            b, a = stack.pop(), stack.pop()
            stack.append(f"({a} {token} {b})")
        elif token == "abs":
            stack.append(f"(Int.ofNat (Int.natAbs {stack.pop()}))")
        elif token == "mod3":
            stack.append(f"({stack.pop()} % 3)")
        else:
            stack.append(f"({token})" if token.startswith("-") else token)
    xs, ys = zip(*(data["train"] + data["test"]))
    var = "x" if "x" in program.split() else "_"
    statement = f"List.map (fun {var} : Int => ({stack[0]} : Int)) {list(xs)} = {list(ys)}"
    return f"import Std\n\ntheorem fitX{key} : {statement} := by decide\n"


def read(args):
    if args.auto:
        statement = target(args.expect, args.effect)
        return (
            f"import Std\n\ntheorem candidate : {statement} := by\n"
            "  first | rfl | decide | omega | grind\n"
        )
    if not args.file.is_file() or args.file.is_symlink():
        raise ValueError("provide a regular Lean source file")
    with args.file.open("rb") as handle:
        data = handle.read(MAX_SOURCE + 1)
    if len(data) > MAX_SOURCE:
        raise ValueError("proof exceeds 64 KiB")
    return data.decode("utf-8").replace("\r\n", "\n")


def executable():
    arch = {"arm64": "aarch64", "aarch64": "aarch64", "x86_64": ""}.get(platform.machine())
    suffix = f"_{arch}" if arch else ""
    tag = platform.system().lower() + suffix
    local = workspace.state_dir(ROOT) / "toolchains" / f"lean-{VERSION}-{tag}" / "bin" / "lean"
    executable = workspace.setting("EQL_LEAN") or (
        local if local.is_file() else shutil.which("lean")
    )
    return executable


def installation():
    tool = executable()
    if not tool:
        raise ValueError(f"install Lean {VERSION} or set EQL_LEAN to its lean binary")
    # Resolve elan's proxy to the actual toolchain, then isolate it from project imports.
    try:
        prefix = subprocess.run(
            [tool, "--print-prefix"],
            env={**os.environ, "ELAN_TOOLCHAIN": f"leanprover/lean4:v{VERSION}"},
            capture_output=True,
            timeout=10,
            text=True,
            check=True,
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError) as error:
        raise ValueError(f"cannot locate Lean {VERSION} via {tool}") from error
    root = Path(prefix)
    if not root.is_absolute() or not all(
        (root / "bin" / binary).is_file() for binary in ("lean", "leanexport", "nanoda_bin")
    ):
        raise ValueError(f"need a full Lean {VERSION} release with leanexport and nanoda_bin")
    return root


def limits():
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 << 20, 64 << 20))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def run_tool(root, folder, tool, *args, output=None):
    command = [str(root / "bin" / tool), *args]
    if sys.platform == "darwin":
        profile = (
            "(version 1)(deny default)(allow process-exec)(allow file-read*)"
            '(allow sysctl-read)(allow mach-lookup)(allow file-write* (subpath (param "WORK")))'
        )
        command = ["/usr/bin/sandbox-exec", "-D", f"WORK={folder}", "-p", profile, *command]
    env = {
        "PATH": str(root / "bin"),
        "LEAN_SYSROOT": str(root),
        "LEAN_PATH": str(folder),
        "HOME": str(folder),
        "TMPDIR": str(folder),
        "LANG": "en_US.UTF-8",
    }
    with (
        tempfile.TemporaryFile(dir=folder) as errors,
        (folder / (output or "output")).open("w+b") as log,
    ):
        try:
            result = subprocess.run(
                command,
                cwd=folder,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=errors,
                check=False,
                timeout=20,
                preexec_fn=limits,
            )
        except subprocess.TimeoutExpired as error:
            raise ValueError(f"{tool} exceeded 20 seconds") from error
        errors.seek(0)
        stderr = errors.read(2000).decode(errors="replace").strip()
        if log.tell() > 65536 and not output:
            raise ValueError(f"{tool} returned excessive diagnostics")
        log.seek(0)
        stdout = "" if output else log.read().decode(errors="replace").strip()
        if stderr or result.returncode:
            message = stderr or stdout or f"exit {result.returncode}"
            if tool == "lean" and stdout.startswith("{") and not stderr:
                message = (
                    "\n".join(
                        f"line {m['pos']['line']} · {m['data']}"
                        for m in map(json.loads, stdout.splitlines())
                        if m.get("severity") == "error"
                    )
                    or message
                )
            raise ValueError(f"{tool} · {message[:1800]}")
        return stdout


def audit(messages):
    info = json.loads(messages)
    if not isinstance(info, dict) or info.get("severity") != "information":
        raise ValueError("missing axiom audit")
    data = info.get("data", "")
    if data == "'EqlChecked' does not depend on any axioms":
        return []
    match = re.fullmatch(r"'EqlChecked' depends on axioms: \[(.+)\]", data)
    if not match:
        raise ValueError("unexpected axiom audit")
    axioms = match[1].split(", ")
    if set(axioms) - set(AXIOMS):
        raise ValueError(f"unapproved axioms · {', '.join(axioms)}")
    return axioms


def check(root, source, expect, effect):
    result = {
        "created": campaign.stamp(),
        "status": "rejected",
        "sha256": hashlib.sha256(source.encode()).hexdigest(),
        "expect": expect,
        "effect": effect,
    }
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp).resolve()
        version = run_tool(root, folder, "lean", "--version")
        if not version.startswith(f"Lean (version {VERSION},"):
            raise ValueError(f"need Lean {VERSION}, found {version}")
        result["lean"] = version
        result["version"] = VERSION
        try:
            name, statement, code = parse(source)
            result.update(theorem=name, statement=statement)
            goal = target(expect, effect) if expect else statement
            if " ".join(statement.split()) != " ".join(goal.split()):
                raise ValueError(f"theorem does not match the expected target · {goal}")
            # Re-elaborate the requested goal and audit this binding, including its dependencies.
            code += f"\ntheorem EqlChecked : ({goal}) := @{name}\n#print axioms EqlChecked\n"
            (folder / "Proof.lean").write_text(code, encoding="utf-8")
            result["axioms"] = audit(
                run_tool(
                    root,
                    folder,
                    "lean",
                    "--json",
                    "-j1",
                    "-M1024",
                    "-DautoImplicit=false",
                    "-DwarningAsError=true",
                    "-o",
                    "Proof.olean",
                    "Proof.lean",
                )
            )
            run_tool(root, folder, "leanexport", "Proof", "--", "EqlChecked", output="proof.export")
            config = {
                "export_file_path": "proof.export",
                "permitted_axioms": AXIOMS,
                "unpermitted_axiom_hard_error": True,
                "nat_extension": True,
                "string_extension": True,
                "pp_declars": ["EqlChecked"],
                "pp_output_path": "statement.txt",
                "print_success_message": True,
            }
            (folder / "statement.txt").touch()
            (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
            checked = run_tool(root, folder, "nanoda_bin", "config.json")
            if not re.fullmatch(r"Checked [1-9]\d* declarations? with no errors", checked):
                raise ValueError(f"Nanoda check incomplete · {checked[:400]}")
            with (folder / "statement.txt").open(encoding="utf-8") as handle:
                if not re.match(r"theorem EqlChecked(?:\.\{|\s|:)", handle.read(80)):
                    raise ValueError("Nanoda did not report the requested theorem")
            result.update(status="verified", nanoda=checked)
        except ValueError as error:
            result["diagnostic"] = str(error)
    return result


def options(parser, positive, standalone=False):
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("file", type=Path, nargs="?", help="trusted local Std theorem (.lean)")
    mode.add_argument("--auto", action="store_true", help="try rfl, decide, omega and grind")
    parser.add_argument(
        "--expect", help="closed Lean proposition, required for --auto or --hypothesis"
    )
    parser.add_argument(
        "--effect",
        choices=("supports", "challenges"),
        default="supports",
        help="challenges requires the negation of --expect",
    )
    parser.add_argument("--json", action="store_true")
    if standalone:
        parser.add_argument("--database", type=Path, help="new notebook path")
    else:
        mode.add_argument(
            "--fit",
            type=positive,
            metavar="X",
            help="verify a completed formula on all saved inputs",
        )
        parser.add_argument("--hypothesis", type=positive, help="record success as formal evidence")


def prepare(args, db=None):
    if getattr(args, "fit", None):
        if args.expect or args.hypothesis or args.effect != "supports":
            raise ValueError(
                "--fit checks finite samples only. Use it without a hypothesis or target."
            )
        args.source = fit_proof(db, args.fit)
        args.root = installation()
        return
    if args.expect:
        args.expect = args.expect.strip()
    if args.auto or args.hypothesis or args.effect == "challenges" or args.expect is not None:
        target(args.expect, args.effect)
    args.source = read(args)
    args.root = installation()


def exists(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='verification'"
    ).fetchone()


def load(row):
    result = json.loads(row["result"])
    if hashlib.sha256(row["source"].encode()).hexdigest() != result.get("sha256"):
        raise ValueError(f"V{row['id']} proof checksum mismatch")
    return dict(
        result, verification=row["id"], hypothesis=row["hypothesis"], evidence=row["evidence"]
    )


def repair_target(db, args):
    """A new proof search or decomposition must keep the original rejected target."""
    if args.effect or args.hypothesis:
        raise ValueError("a repair inherits the original target, effect and hypothesis")
    key = args.from_verification
    row = exists(db) and db.execute("SELECT * FROM verification WHERE id=?", (key,)).fetchone()
    if not row:
        raise ValueError(f"unknown verification V{key}")
    old = load(row)
    if old["status"] != "rejected" or "experiment" in old:
        raise ValueError("choose a rejected theorem verification")
    args.expect = old["expect"] or old.get("statement")
    args.effect, args.hypothesis = old["effect"], old["hypothesis"]
    return row, old


def available(db, args, budget):
    if not args.hypothesis:
        return
    if not db.execute("SELECT 1 FROM hypothesis WHERE id=?", (args.hypothesis,)).fetchone():
        raise ValueError(f"unknown hypothesis H{args.hypothesis}")
    used, maximum = budget(db)
    if used >= maximum:
        raise ValueError("check budget exhausted")
    if exists(db):
        row = db.execute(
            "SELECT * FROM verification WHERE hypothesis=? AND evidence IS NOT NULL ORDER BY id LIMIT 1",
            (args.hypothesis,),
        ).fetchone()
        if row and load(row)["expect"].split() != args.expect.split():
            raise ValueError("formal target changed. Propose a revised hypothesis first.")


def verify(db, args, budget):
    if not hasattr(args, "source"):
        prepare(args, db)
    available(db, args, budget)
    result = check(args.root, args.source, args.expect, args.effect)
    if getattr(args, "fit", None):
        result["experiment"] = args.fit
    db.execute("BEGIN IMMEDIATE")
    db.execute("""CREATE TABLE IF NOT EXISTS verification(
        id INTEGER PRIMARY KEY, hypothesis INTEGER REFERENCES hypothesis,
        evidence INTEGER UNIQUE REFERENCES evidence, source TEXT NOT NULL, result TEXT NOT NULL)""")
    available(db, args, budget)
    key = db.execute(
        "INSERT INTO verification(hypothesis,source,result) VALUES (?,?,?)",
        (args.hypothesis, args.source, json.dumps(result, ensure_ascii=False)),
    ).lastrowid
    evidence = None
    if args.hypothesis and result["status"] == "verified":
        evidence = db.execute(
            "INSERT INTO evidence(hypothesis,kind,effect,method,finding) VALUES (?,'formal',?,?,?)",
            (
                args.hypothesis,
                args.effect,
                f"Lean and Nanoda · V{key} · recheck {key}",
                f"V{key} verifies `{result['statement']}`. Review the translation against H{args.hypothesis}.",
            ),
        ).lastrowid
        db.execute("UPDATE verification SET evidence=? WHERE id=?", (evidence, key))
    result.update(verification=key, evidence=evidence, hypothesis=args.hypothesis)
    return result


def recheck(db, key):
    row = exists(db) and db.execute("SELECT * FROM verification WHERE id=?", (key,)).fetchone()
    if not row:
        raise ValueError(f"unknown verification V{key}")
    previous = load(row)
    result = check(installation(), row["source"], previous["expect"], previous["effect"])
    if "experiment" in previous:
        result["experiment"] = previous["experiment"]
    result.update(
        verification=key,
        hypothesis=row["hypothesis"],
        evidence=row["evidence"],
        previous=previous["status"],
    )
    return result


def render(result):
    key = result["verification"]
    heading = f"V{key} · {result['status']}"
    if result.get("previous"):
        heading += f" · recheck of {result['previous']} attempt"
    if result["hypothesis"]:
        heading += f" · H{result['hypothesis']}"
    if result["evidence"]:
        heading += f" · E{result['evidence']} · {result['effect']}"
    if "experiment" in result:
        heading += f" · X{result['experiment']} · training and test samples only"
    lines = [heading]
    if "statement" in result:
        lines.append(f"{result['theorem']} · `{result['statement']}`")
    if result["expect"] and result["effect"] == "challenges":
        lines.append(f"Original target · `{result['expect']}`")
    if "nanoda" in result:
        lines.extend(
            [
                f"Lean {result.get('version', VERSION)} · axioms · "
                + (", ".join(result["axioms"]) or "none"),
                f"Nanoda · {result['nanoda']}",
            ]
        )
    else:
        lines.append("    " + result["diagnostic"].replace("\n", "\n    "))
    return "\n\n".join(lines)


def execute(db, args, budget):
    result = (
        recheck(db, args.verification) if args.action == "recheck" else verify(db, args, budget)
    )
    args.rejected = result["status"] != "verified"
    result["database"] = str(args.database)
    return json.dumps(result, ensure_ascii=False, indent=2) if args.json else render(result)


def report(db):
    if not exists(db):
        return []
    lines = [
        "## Formal verification",
        "",
        "Review each statement against the question. Rejected attempts provide no evidence.",
        "",
    ]
    for row in db.execute("SELECT * FROM verification ORDER BY id"):
        result = load(row)
        lines.extend(
            [
                f"### {render(result)}",
                "",
                f"Snapshot `V{row['id']}/Proof.lean` · SHA-256 `{result['sha256']}`",
                "",
            ]
        )
    return lines


def export(db, folder):
    if not exists(db):
        return
    for row in db.execute("SELECT * FROM verification ORDER BY id"):
        result = load(row)
        dest = folder / f"V{int(row['id'])}"
        dest.mkdir()
        (dest / "Proof.lean").write_text(row["source"], encoding="utf-8")
        (dest / "verification.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
