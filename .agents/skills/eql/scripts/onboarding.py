"""First-run checks and a small offline equation demonstration."""

import argparse
import importlib.util
import json
import platform
import shutil
import sqlite3
import sys
from pathlib import Path

import benchmarks
import campaign
import proof
import research
from terminal_ui import Terminal, display_path

VERSION = "1.0.0"
HERE = Path(__file__).resolve().parent
ASSETS = (
    "Planner.lean",
    "physics.rs",
    "cap_score.rs",
    "data_profile.rs",
    "visual_worker.rs",
    "visual/index.html",
    "visual/studio.js",
    "visual/studio.css",
    "../SKILL.md",
    "../agents/openai.yaml",
)


def doctor(argv):
    parser = argparse.ArgumentParser(
        prog="eql doctor",
        description="Check the installation offline. No credentials or private notebook contents are displayed.",
    )
    parser.add_argument("--ollama", action="store_true", help="also check the local model service")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    missing = [asset for asset in ASSETS if not (HERE / asset).is_file()]
    required = {
        "python_3_11": sys.version_info >= (3, 11),
        "sqlite": bool(sqlite3.sqlite_version),
        "package_files": not missing,
    }
    optional = {name: bool(shutil.which(name)) for name in ("rustc", "ollama", "lean")}
    optional.update(
        {
            name: importlib.util.find_spec(name) is not None
            for name in ("pyexpat", "openpyxl", "defusedxml", "pyarrow")
        }
    )
    optional["lean"] = bool(proof.executable())
    info = {
        "version": VERSION,
        "platform": platform.system(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "required": required,
        "optional": optional,
        "missing_files": missing,
    }
    if args.ollama:
        try:
            models = research.available_models()
            default = campaign.default_model()
            configured = default if not default or ":" in default else default + ":latest"
            info["ollama"] = {
                "reachable": True,
                "local_models": len(models),
                "default_available": configured in models if configured else None,
            }
        except (OSError, ValueError):
            info["ollama"] = {"reachable": False}
    ok = all(required.values()) and info.get("ollama", {}).get("reachable", True)
    info["ok"] = ok
    if args.json:
        print(json.dumps(info, indent=2))
    else:
        show_checks(info)
    if not ok:
        raise SystemExit(1)


def demo(argv):
    parser = argparse.ArgumentParser(
        prog="eql demo",
        description="Recover hidden equations and test ten unseen inputs per case offline.",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    data = benchmarks.run(
        argparse.Namespace(suite="rediscovery", output=None, rust=False, compare=None), quiet=True
    )
    passed = sum(bool(case["passed"]) for case in data["cases"])
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        show_demo(data)
    if passed != len(data["cases"]):
        raise SystemExit(1)


def show_checks(info):
    ui = Terminal()
    ui.heading("System check", "v" + info["version"])
    system = "macOS" if info["platform"] == "Darwin" else info["platform"]
    versions = ui.dot.join([system, "Python " + info["python"], "SQLite " + info["sqlite"]])
    if ui.width < len(versions) + 7:
        versions = versions.replace(ui.dot, "\n       ", 1)
    print(ui.dim("       " + versions))
    print()
    required = info["required"]
    ready = all(required.values())
    print("  " + ui.mark(ready) + "  " + ui.bold("Core ready" if ready else "Core incomplete"))
    if not ready:
        missing = list(info["missing_files"])
        if not required["python_3_11"]:
            missing.append("Python 3.11+")
        if not required["sqlite"]:
            missing.append("SQLite")
        for item in missing:
            print("     Missing " + item)

    if "ollama" in info:
        service = info["ollama"]
        online = service["reachable"]
        status = (
            f"Ollama online, {service['local_models']} local models"
            if online
            else "Ollama offline. Start the service and run eql setup."
        )
        print("  " + ui.mark(online) + "  " + status)
        if service.get("default_available") is False:
            print("     Default model unavailable. Run eql setup.")

    print("\n  " + ui.bold("Optional tools"))
    for label, tools in (
        ("Local models", ("ollama",)),
        ("Native benchmarks", ("rustc",)),
        ("XML parsing", ("pyexpat",)),
        ("Proof verification", ("lean",)),
        ("Excel import", ("openpyxl", "defusedxml")),
        ("Parquet import", ("pyarrow",)),
    ):
        missing = [name for name in tools if not info["optional"][name]]
        status = "needs " + ", ".join(missing) if missing else ", ".join(tools) + " found"
        row = "  " + ui.mark(not missing, optional=True) + "  "
        if ui.width >= 26 + len(status):
            print(row + f"{label:<21}" + ui.dim(status))
        else:
            print(row + label + "\n     " + ui.dim(status))
    if ready:
        print("\n  " + ui.bold("eql demo") + ui.dim("  Run the offline example"))
    print()


def equation(case):
    """Typeset products as c x^p |x|^q. Preserve other expressions verbatim."""
    if not case.get("program"):
        return "unresolved"
    stack = []
    for token in case["program"].split():
        if token == "x":
            stack.append((1, 1, 0))
        elif token == "*":
            a, p, q = stack.pop()
            b, r, s = stack.pop()
            stack.append((a * b, p + r, q + s))
        elif token == "abs":
            a, p, q = stack.pop()
            stack.append((abs(a), 0, p + q))
        elif token.lstrip("-").isdigit():
            stack.append((int(token), 0, 0))
        else:
            return case["formula"]
    a, p, q = stack.pop()
    factors = [name + (f"^{n}" if n > 1 else "") for name, n in (("x", p), ("|x|", q)) if n]
    if a != 1 or not factors:
        factors.insert(0, str(a))
    return " ".join(factors)


def show_demo(data):
    ui = Terminal()
    cases, metrics = data["cases"], data["metrics"]
    arrow = " → " if ui.unicode else " -> "
    ui.heading("Hidden equations", "offline")
    print(
        ui.dim("  Six examples per rule")
        if ui.width < 57
        else ui.dim("       Six examples per rule" + ui.dot + "Ten unseen tests each")
    )
    print()
    wide = ui.width >= 61
    if wide:
        print(ui.dim(f"     {'Rule':<21}{'Equation':<14}{'Extra (x, y)':<15}Unseen"))
    else:
        print(ui.dim(f"     {'Equation':<14}Unseen"))
    for case in cases:
        checks = case.get("holdout", [])
        hits = sum(r["prediction"] == r["observed"] for r in checks)
        score = f"{hits}/{len(checks)}" if checks else "error" if "error" in case else "miss"
        row = "  " + ui.mark(case["passed"]) + "  "
        if wide:
            row += f"{case['id'].replace('-', ' ').capitalize():<21}"
        formula = equation(case)
        if ui.unicode:
            formula = formula.replace("^2", "²").replace("^3", "³")
        row += ui.bold(f"{formula:<14}")
        if wide:
            point = (
                f"({case['measurement']}, {case['observed']})"
                if case.get("measurement") is not None
                else "none"
            )
            row += ui.dim(f"{point:<15}")
        print(row + score)
    total = len(cases)
    result = f"{metrics['passed']}/{total} cases passed"
    print()
    if metrics["errors"]:
        print("  " + ui.bold(result) + ui.dot + f"{metrics['errors']} errors")
    else:
        summary = f"{metrics['before_probe']}/{total}" + arrow + result
        probes = f"{metrics['measurements']} extra measurements"
        sep = ui.dot if ui.width >= len(summary + ui.dot + probes) + 2 else "\n  "
        print("  " + ui.bold(summary) + ui.dim(sep + probes))
    report = Path(data["folder"]) / "report.md"
    if report.is_relative_to(Path.cwd()):
        report = report.relative_to(Path.cwd())
    path = display_path(report)
    prefix = ui.dim("Report  ") if ui.width >= len(path) + 10 else ""
    print("  " + prefix + path + "\n")
