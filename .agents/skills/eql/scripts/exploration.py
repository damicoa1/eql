"""Screen a local dataset, check frozen hypotheses and optionally run a local agent panel."""

import argparse
import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import agent_reports
import campaign
import data_cli
import exploration_stats as stats
import prior_art
import research
import workspace


def options(parser):
    parser.add_argument(
        "--replay", action="store_true", help="recompute the stored numerical checks offline"
    )
    parser.add_argument("--json", action="store_true")


def standalone(required, positive):
    parser = argparse.ArgumentParser(prog="eql explore", description=__doc__)
    parser.add_argument("source", help="local file, folder or @dataset[:version]")
    parser.add_argument("--database", type=Path, help="new notebook path")
    parser.add_argument(
        "--budget", type=positive, default=5, help="maximum numerical checks, 1–20 (default 5)"
    )
    parser.add_argument("--columns", help="select up to 12 columns in order, separated by commas")
    parser.add_argument("--output", help="focus predictions and anomaly tests on one column")
    parser.add_argument(
        "--min-gain",
        type=float,
        default=0.2,
        help="required relative RMSE reduction, 0–1 (default 0.2)",
    )
    parser.add_argument(
        "--min-test",
        type=positive,
        default=3,
        help="minimum usable withheld observations (default 3)",
    )
    data_cli.selectors(parser)
    campaign.options(parser, required, positive)
    return parser


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def save(db, data, result):
    raw = encode(data)
    db.execute("BEGIN IMMEDIATE")
    db.execute("CREATE TABLE exploration(sample TEXT, digest TEXT, result TEXT)")
    db.execute(
        "INSERT INTO exploration VALUES (?,?,?)",
        (raw, hashlib.sha256(raw.encode()).hexdigest(), encode(result)),
    )
    for check in result["checks"]:
        h = db.execute(
            "INSERT INTO hypothesis(claim,approach) VALUES (?,?)",
            (prior_art.text(check["claim"]), prior_art.text(check["method"])),
        ).lastrowid
        db.execute(
            "INSERT INTO evidence(hypothesis,kind,effect,method,finding) VALUES (?,'numerical',?,?,?)",
            (h, check["effect"], prior_art.text(check["method"]), check["finding"]),
        )


def exists(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='exploration'"
    ).fetchone()


def load(db, replay=False):
    if not exists(db):
        raise ValueError("this notebook has no dataset exploration")
    result = json.loads(db.execute("SELECT result FROM exploration").fetchone()[0])
    if replay:
        raw, digest = db.execute("SELECT sample,digest FROM exploration").fetchone()
        if hashlib.sha256(raw.encode()).hexdigest() != digest:
            raise ValueError("exploration sample failed its checksum")
        rebuilt = stats.evaluate(json.loads(raw))
        if rebuilt != result:
            raise ValueError("recomputed checks differ from the saved exploration")
        for i, check in enumerate(rebuilt["checks"], 1):
            row = db.execute(
                """SELECT h.claim,h.approach,e.effect,e.method,e.finding FROM hypothesis h
                JOIN evidence e ON e.hypothesis=h.id WHERE h.id=? AND e.id=? AND e.kind='numerical'""",
                (i, i),
            ).fetchone()
            method = prior_art.text(check["method"])
            if not row or tuple(row) != (
                prior_art.text(check["claim"]),
                method,
                check["effect"],
                method,
                check["finding"],
            ):
                raise ValueError(f"saved evidence E{i} differs from replay")
        result["replayed"] = True
    return result


def context(db):
    """Supply bounded aggregates only, excluding raw rows, source paths and credentials."""
    result = load(db)
    checks = []
    for i, c in enumerate(result["checks"][:6], 1):
        checks.append(
            {
                "evidence": i,
                "kind": c["kind"],
                "test_flagged_row_ids": c.get("examples", []),
                "training_loo_rmse": c["model"]["alternatives"] if "model" in c else None,
                "claim": c["claim"][:220],
                "method": c["method"][:300],
                "finding": c["finding"],
                "effect": c["effect"],
            }
        )
    return {
        "train": result["train"],
        "test": result["test"],
        "split": result["origin"]["split"],
        "screened_pairs": result["screened"],
        "min_test": result["min_test"],
        "columns": [
            {
                "name": k[:60],
                **{key: value for key, value in v.items() if key != "examples"},
                "training_flagged_row_ids": v.get("examples", []),
            }
            for k, v in result["columns"].items()
        ],
        "checks": checks,
        "total_checks": len(result["checks"]),
    }


def render(result):
    origin = result["origin"]
    lines = [
        "## Dataset exploration",
        "",
        f"{origin['dataset']} · {origin['rows']:,} source rows · SHA-256 `{origin['sha256']}`",
        "",
        f"{result['train']:,} training · {result['test']:,} withheld · {origin['split']} split · {result['screened']} pairs screened",
        f"{len(result['checks'])}/{result['budget']} checks · minimum gain {result['min_gain']:.1%} · minimum test count {result['min_test']}",
        "",
    ]
    if result.get("replayed"):
        lines.extend(["Offline replay matched the saved sample and evidence.", ""])
    # Keep every measured outcome visible even if the optional synthesis misses one.
    names = list(result["columns"])
    lines.extend(["### Numerical summary", ""])
    for i, c in enumerate(result["checks"], 1):
        if c["kind"] == "prediction":
            m = c["model"]
            pair = prior_art.text(f"{names[m['x']]} → {names[m['y']]}")
            detail = f"RMSE gain {c['gain']:.1%}" if "gain" in c else "gain unavailable"
            lines.append(f"- E{i} · {pair} · {detail} · {c['effect']}")
        else:
            lines.append(
                f"- E{i} · {prior_art.text(c['column'])} · flagged {c['flags']} of {c['n']} withheld observations · {c['effect']}"
            )
    lines.append("")
    lines.extend(["### Training observations", ""])
    for name, column in result["columns"].items():
        detail = f"{column['usable']} usable · {column['excluded']} excluded"
        if "median" in column:
            detail += f" · median {column['median']:.6g} · flagged {column['flags']}"
            if column["examples"]:
                detail += " · training row IDs " + ", ".join(map(str, column["examples"]))
        else:
            detail += " · insufficient numeric readings"
        lines.append(f"- {prior_art.text(name)} · {detail}")
    lines.extend(["", "### Withheld checks", ""])
    for i, c in enumerate(result["checks"], 1):
        lines.extend(
            [
                f"**E{i} · {c['effect']}**  ",
                prior_art.text(c["claim"]),
                "",
                c["finding"],
                "",
                prior_art.text(c["method"]),
                "",
            ]
        )
        if "model" in c:
            m = c["model"]
            scores = ", ".join(
                f"{'line' if d == '1' else 'quadratic'} {error:.5g}"
                for d, error in m["alternatives"].items()
            )
            lines.extend(
                [
                    f"Training leave-one-out RMSE · {scores} · mean {m['baseline_loo_rmse']:.5g} · {c['duplicates']} repeated test pairs excluded",
                    "",
                ]
            )
        elif c["examples"]:
            lines.extend(["Flagged test row IDs · " + ", ".join(map(str, c["examples"])), ""])
    if not any(c["kind"] == "prediction" for c in result["checks"]):
        lines.extend(["No predictive model cleared the training screen.", ""])
    lines.extend(
        [
            "Exploratory results only. No causal or novelty claim. Replicate on fresh data before drawing conclusions.",
            "",
        ]
    )
    return "\n".join(lines)


def report(db):
    return [render(load(db)), ""] if exists(db) else []


def export(db, folder):
    if exists(db):
        (folder / "exploration.json").write_text(
            json.dumps(load(db), indent=2, allow_nan=False), encoding="utf-8"
        )


def choose_model(args):
    if not args.model:
        args.model = workspace.setting("EQL_MODEL")
    if not args.model and campaign.model_file().is_file():
        args.model = campaign.model_file().read_text(encoding="utf-8").strip()
    if not args.model:
        models = research.available_models()
        if not models:
            raise ValueError("no installed local models. Run ./eql setup or omit the panel options")
        args.model = min(models, key=lambda m: ("coder" not in m.lower(), m))


def panel(args):
    import generations
    import red_team

    generations.controls(args)
    challenges = red_team.settings(args)
    if args.tournament and args.memory:
        raise ValueError("omit --memory to keep withheld results out of dataset tournaments")
    if not (
        args.swarm
        or args.model
        or args.agents
        or args.review_model
        or challenges
        or args.tournament
    ):
        if args.steps or args.max_calls or args.usage or getattr(args, "memory", False):
            raise ValueError("use --swarm auto or --model NAME for campaign options")
        return False
    if args.swarm != "adaptive":
        choose_model(args)
    args.preflight = campaign.preflight(args)
    args.hypothesis = None
    return True


def execute(db, args):
    result = load(db, args.replay)
    if args.json:
        return json.dumps(dict(result, notebook=str(args.database)), indent=2, allow_nan=False)
    return render(result) + f"\nNotebook · {args.database}"


def start(args, create):
    if not 1 <= args.budget <= 20 or not 0 < args.min_gain <= 1 or not 1 <= args.min_test <= 1024:
        raise ValueError("choose 1–20 checks, 0 < --min-gain ≤ 1 and 1–1024 for --min-test")
    if "://" in args.source:
        raise ValueError("register the remote source with data add, then explore @name:version")
    if args.database and args.database.exists():
        raise ValueError("choose a new notebook or inspect the existing one with NOTEBOOK explore")
    data = stats.sample(args)
    result = stats.evaluate(data)
    agents = panel(args)
    args.question = "Which patterns and unusual observations in this dataset warrant replication?"
    args.scope = "Explore numeric training columns. Compare frozen hypotheses with the withheld observations. Check alternatives, leakage and distribution shifts."
    args.success = "Report finite predictive gains and anomaly flags with limitations and propose a fresh test."
    if not args.database:
        workspace.state_dir().mkdir(exist_ok=True)
        args.database = (
            Path(tempfile.mkdtemp(dir=workspace.state_dir(), prefix="explore-")) / "notebook.sqlite"
        )
    create(args)
    with closing(sqlite3.connect(args.database)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            save(db, data, result)
        prior_art.progress(f"Notebook · {args.database}")
        text = render(result)
        if agents:
            args.action = "run"
            run = campaign.execute(db, args)
            args.failed = run["state"] in ("budget exhausted", "needs attention")
            if args.json:
                result["campaign"] = run
                if args.usage:
                    result["usage_report"] = agent_reports.single(
                        args.database, run, args.usage == "full"
                    )
            else:
                return text + "\n" + campaign.output(run, args)
        if args.json:
            return json.dumps(dict(result, notebook=str(args.database)), indent=2, allow_nan=False)
        return text + f"\nNotebook · {args.database}"
