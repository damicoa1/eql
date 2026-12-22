"""Run offline eql benchmarks and retain the measurements and evidence."""

import argparse
import hashlib
import json
import os
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

import benchmark_cases as cases
import experiments as ex
import genetics
import native
import papers
import prior_art
import probes
import proof
import workspace

HERE = Path(__file__).resolve().parent
VERSION = 1
SUITES = ("proofs", "rediscovery", "novelty", "speed")


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def theorem(folder, name):
    question, target, expected = cases.PROOFS[name]
    path = folder / (name + ".sqlite")
    env = {**os.environ, "EQL_MODEL": ""}
    command = [
        sys.executable,
        str(HERE / "eql.py"),
        "research",
        question,
        "--offline",
        "--database",
        str(path),
        "--json",
    ]
    with (folder / (name + ".log")).open("x") as log:
        child = subprocess.run(
            command,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=log,
            timeout=180,
            check=False,
        )
    if child.returncode:
        raise ValueError(f"research exited {child.returncode}. See {name}.log")
    run = json.loads(child.stdout)
    actual = run["outcome"]
    if run["state"] != "complete":
        raise ValueError("incomplete research run")
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        attempts = (
            db.execute("SELECT count(*) FROM verification").fetchone()[0] if proof.exists(db) else 0
        )
        if actual in ("proved", "refuted"):
            row = db.execute(
                "SELECT * FROM verification WHERE id=?", (run["verification"],)
            ).fetchone()
            if row is None:
                raise ValueError("missing verification record")
            result = proof.load(row)
            effect = "supports" if actual == "proved" else "challenges"
            if (
                result["status"] != "verified"
                or result["effect"] != effect
                or result["statement"] != proof.target(target, effect)
                or not result["evidence"]
                or result["evidence"] != run.get("evidence")
                or not any(e["stage"] == "recheck" for e in run["events"])
            ):
                raise ValueError("missing or mismatched theorem evidence")
            (folder / (name + ".lean")).write_text(row["source"], encoding="utf-8")
    return {
        "expected": expected,
        "actual": actual,
        "passed": actual == expected and run.get("goal") == target,
        "question": question,
        "goal": run.get("goal"),
        "target": target,
        "checks": attempts,
        "false_positive": expected == "refuted" and actual == "proved",
        "witness": run.get("witness"),
        "notebook": path.name,
        "steps": [e["stage"] for e in run["events"]],
    }


def rediscover(name):
    simulate = cases.WORLDS[name]
    train = [[x, simulate(x)] for x in range(6)]
    programs, trials = probes.search(train)
    plan = probes.plan(programs, [-1, 6, -2, 7, -3, 8, -4, 9])
    x = plan["input"] if plan else None
    observed = simulate(x) if x is not None else None
    chosen = probes.select(plan, observed)
    # These points are disjoint from both training and all allowed measurements.
    tests = [-20, -13, -10, -7, -5, 10, 11, 13, 17, 20]

    def grade(program):
        if program is None:
            return []
        results = []
        for t in tests:
            try:
                value = ex.scalar(program, t)
            except OverflowError:
                value = None
            results.append({"x": t, "prediction": value, "observed": simulate(t)})
        return results

    def exact(rows):
        return bool(rows) and all(r["prediction"] == r["observed"] for r in rows)

    before = grade(programs[0] if programs else None)
    after = grade(chosen)
    return {
        "expected": "exact holdout",
        "actual": "exact holdout" if exact(after) else "miss",
        "passed": exact(after),
        "baseline_passed": exact(before),
        "trials": trials,
        "train": train,
        "measurement": x,
        "observed": observed,
        "plan": plan,
        "fits": len(programs),
        "formula": ex.formula(chosen, "x") if chosen else None,
        "program": chosen,
        "holdout": after,
        "baseline_program": programs[0] if programs else None,
        "baseline_holdout": before,
    }


def screen(name):
    claim, expected = cases.NOVELTY[name]
    corpus = [
        {
            "title": title,
            "abstract": summary,
            "published": published,
            "indexes": ["case notes"],
            "authors": "",
            "doi": "",
            "url": f"https://arxiv.org/abs/{key}",
        }
        for key, (title, published, summary) in cases.PAPERS.items()
    ]
    ranked = papers.rank(claim, corpus, papers.queries(claim, []))
    top = ranked[0] if ranked else None
    hit = top["url"].rsplit("/", 1)[-1] if top else None
    flag = hit if top and top["signal"] != "topic overlap" else None
    return {
        "expected": expected,
        "actual": flag,
        "passed": flag == expected,
        "claim": claim,
        "first": hit,
        "signal": top["signal"] if top else "none",
        "false_positive": expected is None and flag is not None,
    }


def speed():
    # Score identical batches. Timings include validation, serialization and IPC.
    spec = {
        "task": "cap-set",
        "dimension": 5,
        "variables": ex.VARIABLES,
        "seed": 1,
        "population": 96,
    }
    batches = []
    cache = set()
    pool = []
    for n in range(41):
        generation = genetics.generation(spec, n, pool, None, cache)
        pool = generation["pool"]
        if n:
            batches.append([trial["program"] for trial in generation["trials"]])

    def reference(batch):
        results = []
        for program in batch:
            try:
                results.append(ex.evaluate(program, spec))
            except OverflowError:
                results.append(None)
        return results

    times = {"python": [], "rust": []}
    start = time.perf_counter()
    with native.scorer(5) as rust:
        if reference(batches[0]) != rust(batches[0]):
            raise ValueError("native warmup mismatch")
        setup = time.perf_counter() - start
        for i in range(3):
            engines = [("python", reference), ("rust", rust)]
            if i % 2:
                engines.reverse()
            results = {}
            for label, score in engines:
                start = time.perf_counter()
                results[label] = [score(batch) for batch in batches]
                times[label].append(time.perf_counter() - start)
            if results["python"] != results["rust"]:
                raise ValueError("native and Python witnesses differ")
    ratio = statistics.median(times["python"]) / statistics.median(times["rust"])
    return {
        "passed": True,
        "expected": "identical witnesses",
        "actual": "identical witnesses",
        "trials": sum(map(len, batches)),
        "seconds": times,
        "speedup": ratio,
        "setup_seconds": setup,
        "input_sha256": digest(batches),
        "result_sha256": digest(results["python"]),
        "compiler": subprocess.check_output(["rustc", "--version"], text=True, timeout=10).strip(),
    }


def summarize(rows):
    def group(suite):
        return [r for r in rows if r["suite"] == suite and "error" not in r]

    proofs = group("proofs")
    fits = group("rediscovery")
    literature = group("novelty")
    positives = [r for r in literature if r["expected"]]
    negatives = [r for r in literature if not r["expected"]]
    return {
        "passed": sum(r["passed"] for r in rows),
        "total": len(rows),
        "errors": sum("error" in r for r in rows),
        "proved": sum(r["passed"] and r["actual"] == "proved" for r in proofs),
        "true_targets": sum(r["expected"] == "proved" for r in proofs),
        "refuted": sum(r["passed"] and r["actual"] == "refuted" for r in proofs),
        "false_targets": sum(r["expected"] == "refuted" for r in proofs),
        "false_proofs": sum(r["false_positive"] for r in proofs),
        "open": sum(r["actual"] == "open" for r in proofs),
        "verification_attempts": sum(r["checks"] for r in proofs),
        "rediscovered": sum(r["passed"] for r in fits),
        "before_probe": sum(r["baseline_passed"] for r in fits),
        "simulations": len(fits),
        "measurements": sum(r["measurement"] is not None for r in fits),
        "top_one": sum(r["first"] == r["expected"] for r in positives),
        "alerts_correct": sum(r["passed"] for r in positives),
        "precedents": len(positives),
        "false_alerts": sum(r["false_positive"] for r in negatives),
        "controls": len(negatives),
        "trials": sum(r.get("trials", 0) for r in fits),
        "wall_seconds": round(sum(r["wall_seconds"] for r in rows), 4),
        "cpu_seconds": round(sum(r["cpu_seconds"] for r in rows), 4),
    }


def compare(current, baseline):
    if baseline.get("manifest") != current["manifest"]:
        raise ValueError("different benchmark cases or settings. Choose a matching baseline")
    prior = {row["id"]: row for row in baseline["cases"]}
    if (
        len(prior) != len(baseline["cases"])
        or any(type(r["passed"]) is not bool for r in prior.values())
        or set(prior) != {r["id"] for r in current["cases"]}
    ):
        raise ValueError("incomplete benchmark baseline")
    return {
        "baseline_passed": sum(r["passed"] for r in prior.values()),
        "regressions": [
            r["id"] for r in current["cases"] if prior[r["id"]]["passed"] and not r["passed"]
        ],
        "improvements": [
            r["id"] for r in current["cases"] if not prior[r["id"]]["passed"] and r["passed"]
        ],
        "wall_delta": current["metrics"]["wall_seconds"] - baseline["metrics"]["wall_seconds"],
    }


def render(report):
    m = report["metrics"]
    lines = [
        "# eql benchmark",
        "",
        f"**{m['passed']}/{m['total']} passed** · {m['errors']} execution errors · {m['wall_seconds']:.2f}s elapsed · {m['cpu_seconds']:.2f}s CPU",
        "",
        f"Python {report['python']} · {report['platform']} · seed 1 · offline · no model calls",
        "",
    ]
    if "proofs" in report["suites"]:
        lines.extend(
            [
                f"**Formal checks** · {m['proved']}/{m['true_targets']} true targets proved · {m['refuted']}/{m['false_targets']} false targets refuted · {m['false_proofs']} false proofs · {m['open']} open · {m['verification_attempts']} verifier attempts before rechecks",
                "",
            ]
        )
    if "rediscovery" in report["suites"]:
        lines.extend(
            [
                f"**Simulated laws** · {m['before_probe']}/{m['simulations']} exact before probing → {m['rediscovered']}/{m['simulations']} after {m['measurements']} extra readings across {m['trials']} candidate trials.",
                "Each case has six training rows and ten unseen checks. Exact means every unseen prediction matched. This is a finite test.",
                "",
            ]
        )
    if "novelty" in report["suites"]:
        lines.extend(
            [
                f"**Paper screening** · {m['top_one']}/{m['precedents']} correct first results · {m['alerts_correct']}/{m['precedents']} correct alerts · {m['false_alerts']}/{m['controls']} false alerts.",
                "Offline ranking uses four paraphrased paper summaries. An alert means close wording. Priority and claim equivalence need review.",
                "",
            ]
        )
    if "comparison" in report:
        delta = report["comparison"]
        lines.extend(
            [
                f"**Comparison** · {delta['baseline_passed']} → {m['passed']} passed · {delta['wall_delta']:+.2f}s · regressions {', '.join(delta['regressions']) or 'none'} · improvements {', '.join(delta['improvements']) or 'none'}",
                "",
            ]
        )
    lines.extend(["| Case | Result | Observation | Time |", "|---|---|---|---:|"])
    for r in report["cases"]:
        state = "pass" if r["passed"] else "error" if "error" in r else "miss"
        if "error" in r:
            detail = r["error"].replace("|", " ").replace("\n", " ")[:180]
        elif r["suite"] == "proofs":
            unit = "attempt" if r["checks"] == 1 else "attempts"
            detail = f"{r['actual']} · expected {r['expected']} · {r['checks']} verifier {unit}"
            if r.get("witness"):
                detail += " · " + ", ".join(f"{k} = {v}" for k, v in r["witness"].items())
            if r["actual"] in ("proved", "refuted"):
                detail += f" · [proof]({r['id']}.lean)"
        elif r["suite"] == "rediscovery":
            probe = (
                f"x = {r['measurement']} gave {r['observed']}"
                if r["measurement"] is not None
                else "no extra reading"
            )
            detail = f"{probe} · `{r['formula']}`"
        elif r["suite"] == "speed":
            detail = f"{r['trials']} identical scores and witnesses · Rust {r['speedup']:.2f}× Python throughput"
        else:
            detail = f"alert {r['actual'] or 'none'} · expected {r['expected'] or 'none'}"
        lines.append(f"| {r['id']} | {state} | {detail} | {r['wall_seconds']:.3f}s |")
    for r in report["cases"]:
        if "speedup" in r:
            py, rs = [statistics.median(r["seconds"][lang]) for lang in ("python", "rust")]
            lines.extend(
                [
                    "",
                    "## Cap-set scoring",
                    "",
                    f"Median of three runs on the same 5D batches · Python {py:.4f}s · Rust {rs:.4f}s. Rust build and warmup took {r['setup_seconds']:.3f}s separately. Scope excludes candidate generation, proof checking and persistence.",
                ]
            )
    if "proofs" in report["suites"]:
        lines.extend(["", "## Formal targets", ""])
        for r in report["cases"]:
            if r["suite"] == "proofs" and "error" not in r:
                lines.append(
                    f"- **{r['id']}** · `{r['target']}` · [notebook]({r['notebook']}) · [trace]({r['id']}.log)"
                )
    if "rediscovery" in report["suites"]:
        lines.extend(
            [
                "",
                "## Choosing the next measurement",
                "",
                "For each simulation, group exact fits by predictions on the allowed inputs. Choose the input that minimizes the largest group remaining after one observation.",
                "",
            ]
        )
        for r in report["cases"]:
            if r.get("measurement") is not None:
                outcomes = sorted({p["prediction"] for p in r["plan"]["predictions"]})
                lines.append(
                    f"- **{r['id']}** · {r['fits']} exact fits · at x = {r['measurement']} they predict {outcomes}. The simulator returned {r['observed']}."
                )
    if "novelty" in report["suites"]:
        lines.extend(["", "## Paper cases", ""])
        for r in report["cases"]:
            if "claim" in r:
                lines.append(
                    f"- **{r['id']}** · {r['claim']} Ranked first · {r['first'] or 'no result'}."
                )
        lines.extend(["", "### Source papers", ""])
        for key, (title, _, _) in cases.PAPERS.items():
            lines.append(f"- [{key} · {title}](https://arxiv.org/abs/{key})")
    lines.extend(
        [
            "",
            "[Machine-readable results](results.json) · case details, outcomes, resource costs and provenance.",
        ]
    )
    return "\n".join(lines) + "\n"


def cpu():
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system


def run(args, *, quiet=False):
    suites = list(SUITES[:3]) if args.suite == "all" else [args.suite]
    if args.rust and args.suite != "all":
        raise ValueError("use --rust with the full suite or choose --suite speed")
    if args.rust:
        suites.append("speed")
    folder = args.output
    manifest = digest([VERSION, suites, (HERE / "benchmark_cases.py").read_text(encoding="utf-8")])
    baseline = None
    if args.compare:
        if not args.compare.is_file() or args.compare.stat().st_size > 4_000_000:
            raise ValueError("provide a previous results.json file up to 4 MB")
        baseline = json.loads(args.compare.read_text(encoding="utf-8"))
        if not isinstance(baseline, dict) or baseline.get("manifest") != manifest:
            raise ValueError("different benchmark cases or settings. Choose a matching baseline")
    if folder:
        folder.mkdir(mode=0o700, parents=True)
    else:
        workspace.state_dir().mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="benchmark-", dir=workspace.state_dir()))
    report = {
        "version": VERSION,
        "manifest": manifest,
        "suites": suites,
        "folder": str(folder),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "lean": proof.VERSION,
        "code": digest(
            {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in HERE.iterdir()
                if p.suffix in (".py", ".rs", ".lean")
            }
        ),
        "seed": 1,
        "cases": [],
    }
    jobs = {
        "proofs": (cases.PROOFS, lambda name: theorem(folder, name)),
        "rediscovery": (cases.WORLDS, rediscover),
        "novelty": (cases.NOVELTY, screen),
        "speed": (["cap-set-5d"], lambda _: speed()),
    }
    if not quiet:
        prior_art.progress(f"Benchmark · {folder}")
    for suite in suites:
        names, measure = jobs[suite]
        for name in names:
            if not quiet:
                prior_art.progress(f"{suite} · {name}")
            start, initial_cpu = time.perf_counter(), cpu()
            try:
                result = measure(name)
            except (
                ValueError,
                KeyError,
                OSError,
                sqlite3.Error,
                subprocess.SubprocessError,
            ) as exc:
                result = {"passed": False, "error": str(exc)}
            result.update(
                id=name,
                suite=suite,
                wall_seconds=round(time.perf_counter() - start, 6),
                cpu_seconds=round(cpu() - initial_cpu, 5),
            )
            report["cases"].append(result)
            with (folder / "cases.jsonl").open("a", encoding="utf-8") as log:
                print(json.dumps(result, ensure_ascii=False), file=log)
    report["metrics"] = summarize(report["cases"])
    if baseline:
        try:
            report["comparison"] = compare(report, baseline)
        except (KeyError, TypeError) as exc:
            raise ValueError("invalid baseline report") from exc
    (folder / "results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (folder / "report.md").write_text(render(report), encoding="utf-8")
    return report


def main(argv):
    parser = argparse.ArgumentParser(
        prog="eql benchmark",
        description=__doc__,
        epilog="For a paired model comparison use eql benchmark teams --help.",
    )
    parser.add_argument(
        "--suite",
        choices=("all", *SUITES),
        default="all",
        help="all runs proofs, rediscovery and novelty. Speed requires rustc",
    )
    parser.add_argument(
        "--rust", action="store_true", help="include the optional Python/Rust comparison"
    )
    parser.add_argument("--output", type=Path, help="fresh results directory")
    parser.add_argument("--compare", type=Path, help="previous results.json from the same suite")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = run(args)
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render(report))
    prior_art.progress(f"Report · {report['folder']}/report.md")
    if (
        report["metrics"]["errors"]
        or report["metrics"]["false_proofs"]
        or report.get("comparison", {}).get("regressions")
    ):
        raise SystemExit(1)
