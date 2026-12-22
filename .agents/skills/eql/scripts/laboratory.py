"""Run a blind, budgeted investigation on an optional simulator or local measurements."""

import hashlib
import json
import math
import secrets
import shlex
import tempfile
from pathlib import Path

import campaign
import data_cli
import data_selection
import instruments
import noisy
import prior_art
import scientist
import workspace

VERSION = 1


def options(parser, standalone=False):
    sub = parser.add_subparsers(dest="operation", required=True)
    for name, description in (
        ("create", "prepare a new lab notebook without running it"),
        ("run", "start or resume an investigation"),
        ("status", "inspect the saved record offline"),
        ("replay", "reproduce the decisions and measurements"),
        ("reveal", "inspect the synthetic law after the final test"),
    ):
        if not standalone and name == "create":
            continue
        p = sub.add_parser(name, help=description)
        if standalone:
            p.add_argument(
                "--database",
                type=Path,
                required=name not in ("create", "run"),
                help="lab notebook path",
            )
        if standalone and name in ("create", "run"):
            choice = p.add_mutually_exclusive_group()
            choice.add_argument(
                "--physics",
                choices=instruments.PHYSICS,
                help="choose a classical system. Default selects a hidden family",
            )
            choice.add_argument(
                "--universe", choices=["random"], help="generate a nonlinear system"
            )
            choice.add_argument(
                "--data", type=Path, help="local measurements file, directory or @dataset"
            )
            data_cli.options(p)
            p.add_argument(
                "--tolerance",
                type=float,
                help="fit noisy --data readings with this absolute prediction error limit",
            )
            p.add_argument("--seed", type=int, help="reproducible unsigned 64-bit simulation seed")
            p.add_argument(
                "--budget", type=int, help="total observations including validation (default 14)"
            )
        if name == "run":
            p.add_argument(
                "--blind", action="store_true", help="keep the law hidden (always enabled)"
            )
            p.add_argument(
                "--visual",
                action="store_true",
                help="open a private local browser session with live playback",
            )
            p.add_argument(
                "--no-open",
                action="store_true",
                help="print the visual URL without opening the browser",
            )
            p.add_argument("--steps", type=int, help="pause after this many new measurements")
        p.add_argument("--json", action="store_true")


def validate_run(args):
    if args.steps is not None and args.steps < 1:
        raise ValueError("choose a positive number of steps")
    if getattr(args, "no_open", False) and not args.visual:
        raise ValueError("--no-open requires --visual")


def prepare(args, create):
    args.action = "lab"
    if args.operation not in ("create", "run"):
        return
    if args.operation == "run":
        validate_run(args)
    if args.operation == "run" and args.database and args.database.exists():
        if data_selection.selected(args) or any(
            v is not None
            for v in (
                args.physics,
                args.universe,
                args.data,
                args.seed,
                args.budget,
                args.tolerance,
            )
        ):
            raise ValueError("resume with the original configuration or choose a new notebook")
        return
    if data_selection.selected(args) and not args.data:
        raise ValueError("column, table and sheet selection requires --data")
    if args.tolerance is not None:
        if not args.data:
            raise ValueError("--tolerance requires --data")
        if not math.isfinite(args.tolerance) or not 0 < args.tolerance <= 1e6:
            raise ValueError("choose a finite positive --tolerance up to 1000000")
    if args.data:
        if args.seed is not None:
            raise ValueError("--seed applies only to simulated systems")
        if data_selection.legacy(args):
            spec = instruments.dataset(args.data)
        else:
            data, origin = data_selection.extract(args)
            instruments.Table(data)
            spec = {"kind": "table", "data": data, "origin": origin}
        if args.tolerance is not None:
            spec["tolerance"] = args.tolerance
        reserve = len(spec["data"]["test"])
    else:
        seed = secrets.randbits(64) if args.seed is None else args.seed
        spec = instruments.simulation(args.physics or args.universe or "classical", seed)
        reserve = len(instruments.Physics.tests) + len(instruments.Physics.trajectories)
    budget = args.budget if args.budget is not None else max(14, reserve + 6)
    if not reserve < budget <= 64:
        raise ValueError(
            f"choose a total budget from {reserve + 1} to 64 including {reserve} reserved checks"
        )
    if (
        "tolerance" in spec
        and min(budget - reserve, len(spec["data"]["train"])) < noisy.MIN_READINGS
    ):
        raise ValueError(
            f"noisy fitting needs at least {noisy.MIN_READINGS} training inputs and a budget of at least {noisy.MIN_READINGS + reserve}"
        )
    args.lab_spec = spec
    args.lab_budget = budget
    if not args.database:
        workspace.state_dir().mkdir(exist_ok=True)
        args.database = (
            Path(tempfile.mkdtemp(prefix="lab-", dir=workspace.state_dir())) / "notebook.sqlite"
        )
    args.question = "Which equation predicts the response of this system?"
    args.scope = (
        "Blind measurement laboratory. Only the selected observations are available for fitting."
    )
    args.success = (
        "Freeze one equation before checking unseen inputs. Report every prediction error."
    )
    args.budget = 8
    create(args)


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode()).hexdigest()


def exists(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='lab_session'"
    ).fetchone()


def record_result(db, state):
    """Link a single finite check to the notebook, in the same transaction as completion."""
    claim = f"The equation `{state['equation']}` predicts the reserved lab measurements within tolerance."
    if "tolerance" in state:
        claim = f"The equation `{state['equation']}` predicts each reserved reading with absolute error at most {state['tolerance']}."
    db.execute(
        "INSERT INTO hypothesis(claim,approach) VALUES (?,?) ON CONFLICT(claim) DO NOTHING",
        (claim, "Fit from selected observations, then freeze every prediction before testing."),
    )
    h = db.execute("SELECT id FROM hypothesis WHERE claim=?", (claim,)).fetchone()[0]
    passed = sum(t["passed"] for t in state["validation"])
    count = len(state["validation"])
    effect = "supports" if passed == count else "challenges"
    e = db.execute(
        """INSERT INTO evidence(hypothesis,kind,effect,method,finding)
           SELECT ?,'numerical',?,?,? WHERE (SELECT count(*) FROM evidence)<(SELECT budget FROM problem)""",
        (
            h,
            effect,
            "Reproduce with lab replay in this notebook.",
            f"{passed}/{count} withheld predictions matched. {state['reason']}",
        ),
    )
    if e.rowcount:
        state["record"] = {"hypothesis": h, "evidence": e.lastrowid}


def save(db, state):
    with db:
        if state["outcome"] in ("matched", "falsified") and "record" not in state:
            record_result(db, state)
        db.execute(
            "UPDATE lab_session SET record=?,checksum=? WHERE id=1",
            (json.dumps(state, allow_nan=False), digest(state)),
        )


def initial(spec, budget):
    state = {
        "version": VERSION,
        "instrument": spec["kind"],
        "budget": budget,
        "state": "paused",
        "outcome": "pending",
        "training": [],
        "validation": [],
        "phase": "explore",
    }
    if spec["kind"] == "physics":
        state.update(controls=list(instruments.Physics.controls), output="a")
    else:
        state.update(controls=spec["data"]["controls"], output=spec["data"]["output"])
    if "origin" in spec:
        state["origin"] = spec["origin"]
    if "tolerance" in spec:
        state["tolerance"] = spec["tolerance"]
    state["commitment"] = digest(spec)
    return state


def start(db, spec, budget):
    state = initial(spec, budget)
    with db:
        db.execute(
            "CREATE TABLE lab_session(id INTEGER PRIMARY KEY,config TEXT,record TEXT,checksum TEXT)"
        )
        db.execute("INSERT INTO lab_session(id,config) VALUES(1,?)", (json.dumps(spec),))
        save(db, state)
    return state


def load(db):
    row = (
        exists(db)
        and db.execute("SELECT config,record,checksum FROM lab_session WHERE id=1").fetchone()
    )
    if not row:
        raise ValueError("no lab session in this notebook. Start with eql lab create")
    spec, state = json.loads(row[0]), json.loads(row[1])
    if (
        digest(state) != row[2]
        or digest(spec) != state["commitment"]
        or state["version"] != VERSION
    ):
        raise ValueError("lab checkpoint checksum or version mismatch")
    return spec, state


def finish(state, outcome, reason):
    state.update(state="complete", phase="done", outcome=outcome, reason=reason)


def frozen_digest(state, model, tests):
    payload = [model, tests]
    if "tolerance" in state:
        payload.append(state["tolerance"])
    return digest(payload)


def freeze(state, source, model):
    # Store every prediction together before requesting even one withheld response.
    tests = [
        {
            "kind": "reading",
            "input": list(p),
            "prediction": scientist.evaluate(model, scientist.features(source.controls, p)),
        }
        for p in source.tests
    ]
    for p in getattr(source, "trajectories", ()):
        tests.append(
            {"kind": "trajectory", "input": list(p), "prediction": scientist.forecast(model, *p)}
        )
    state.update(
        phase="validate",
        model=model,
        equation=scientist.equation(model, source.output),
        predictions=tests,
        freeze_hash=frozen_digest(state, model, tests),
    )


def test_prediction(source, state, query):
    point = tuple(query["input"])
    prediction = query["prediction"]
    if query["kind"] == "reading":
        value = instruments.number(source.measure(point))
        result = {
            "value": value,
            "passed": scientist.close(prediction, value),
            "error": None if prediction is None else abs(prediction - value),
        }
        if "tolerance" in state:
            result["passed"] = result["error"] is not None and result["error"] <= state["tolerance"]
    else:
        value = [instruments.number(z) for z in source.endpoint(point)]
        error = (
            None
            if prediction is None
            else max(abs(a - b) for a, b in zip(prediction, value, strict=True))
        )
        result = {"value": value, "error": error, "passed": error is not None and error <= 1e-6}
        start = scientist.energy(state["model"], *point[:2])
        end = scientist.energy(state["model"], *value)
        if start is not None and end is not None:
            result["energy_change"] = end - start
    return {**query, **result}


def advance(
    state, source: instruments.Instrument, save_record, steps=None, stop=None, verbose=True
):
    rows = state["training"]
    checks = state["validation"]
    reserve = len(source.tests) + len(getattr(source, "trajectories", ()))
    limit = state["budget"] - reserve
    while state["phase"] != "done":
        if stop and stop.is_set():
            break
        if state["phase"] == "explore":
            if "tolerance" in state:
                choice = noisy.decision(
                    source.controls, source.candidates, rows, limit, state["tolerance"]
                )
            else:
                choice = scientist.decision(source.controls, source.candidates, rows, limit)
            if "stop" in choice:
                state["alternatives"] = [
                    scientist.equation(m, source.output) for m in choice.get("alternatives", [])
                ]
                finish(state, "unresolved", choice["stop"])
                save_record(state)
                break
            if "freeze" in choice:
                if "fit" in choice:
                    state["fit"] = choice["fit"]
                freeze(state, source, choice["freeze"])
                save_record(state)
                if verbose:
                    prior_art.progress(
                        f"Frozen · {state['equation']} · {reserve} predictions committed"
                    )
                continue
        if steps == 0:
            break
        if len(rows) + len(checks) >= state["budget"]:
            raise ValueError("measurement budget exhausted")
        if state["phase"] == "explore":
            entry = choice["measure"]
            point = tuple(entry["input"])
            if (
                point not in source.candidates
                or point in source.tests
                or any(entry["input"] == r["input"] for r in rows)
            ):
                raise ValueError("invalid measurement request")
            entry["value"] = instruments.number(source.measure(point))
            rows.append(entry)
            if verbose:
                prior_art.progress(
                    f"M{len(rows)} · {point} → {entry['value']:.8g} · {entry['reason']}"
                )
        elif state["phase"] == "validate":
            if frozen_digest(state, state["model"], state["predictions"]) != state["freeze_hash"]:
                raise ValueError("frozen predictions changed")
            entry = test_prediction(source, state, state["predictions"][len(checks)])
            checks.append(entry)
            if verbose:
                prior_art.progress(
                    f"T{len(checks)} · {entry['kind']} · "
                    + ("matched" if entry["passed"] else "failed")
                )
            if len(checks) == reserve:
                if "tolerance" in state:
                    errors = [r["error"] for r in checks]
                    state["test_rmse"] = (
                        math.hypot(*errors) / math.sqrt(len(errors)) if None not in errors else None
                    )
                if all(test["passed"] for test in checks):
                    finish(
                        state,
                        "matched",
                        "All withheld predictions matched within tolerance. This is finite evidence.",
                    )
                else:
                    finish(
                        state,
                        "falsified",
                        "At least one withheld prediction failed. The equation was not refitted.",
                    )
        else:
            raise ValueError("unknown lab phase")
        save_record(state)
        if steps is not None:
            steps -= 1
    return state


def render(state):
    rows = state["training"]
    checks = state["validation"]
    lines = [
        f"## Measurement lab · {state['state']} · {state['outcome']}",
        "",
        f"{state['instrument']} · {len(rows) + len(checks)}/{state['budget']} measurements · {len(rows)} for fitting · {len(checks)} for validation",
        "",
    ]
    if "origin" in state:
        lines.extend(data_selection.description(state["origin"]))
    if "controls" in state:
        lines.extend([f"Inputs · {', '.join(state['controls'])} → {state['output']}", ""])
    if "tolerance" in state:
        lines.extend([f"**Noisy data** · absolute error limit {state['tolerance']}", ""])
        if "fit" in state:
            fit = state["fit"]
            lines.extend(
                [
                    f"Training RMSE · {fit['rmse']:.6g} · leave-one-out RMSE {fit['loo_rmse']:.6g} · largest leave-one-out error {fit['loo_max_error']:.6g}",
                    "",
                ]
            )
        if "test_rmse" in state:
            score = state["test_rmse"]
            lines.extend(
                ["Withheld RMSE · " + (f"{score:.6g}" if score is not None else "undefined"), ""]
            )
    if "equation" in state:
        lines.extend([f"**Frozen equation** · `{state['equation']}`", ""])
    if state.get("reason"):
        lines.extend([state["reason"], ""])
    if state.get("alternatives"):
        lines.extend(["**Candidate equations** · up to five examples", ""])
        lines.extend(f"- `{eq}`" for eq in state["alternatives"])
        lines.append("")
    if "record" in state:
        lines.extend(
            [
                f"Numerical evidence · H{state['record']['hypothesis']} · E{state['record']['evidence']}",
                "",
            ]
        )
    if rows:
        lines.extend(["### Experiments", "", "| Input | Reading | Decision |", "|---|---:|---|"])
        for r in rows:
            lines.append(f"| {r['input']} | {r['value']:.9g} | {r['reason']} |")
        lines.append("")
    if checks:
        lines.extend(
            [
                "### Withheld predictions",
                "",
                "| Type | Input | Predicted | Measured | Absolute error | Result |",
                "|---|---|---|---|---:|---|",
            ]
        )

        def display(value):
            if value is None:
                return "undefined"
            if isinstance(value, list):
                return ", ".join(f"{z:.8g}" for z in value)
            return f"{value:.8g}"

        for r in checks:
            lines.append(
                f"| {r['kind']} | {r['input']} | {display(r['prediction'])} | {display(r['value'])} | {display(r['error'])} | {'pass' if r['passed'] else 'fail'} |"
            )
        lines.append("")
        if state["instrument"] == "physics":
            lines.extend(
                [
                    "Trajectory inputs are initial position, velocity and elapsed time. Outputs are final position and velocity. Error is the larger absolute difference.",
                    "",
                ]
            )
            changes = [abs(r["energy_change"]) for r in checks if "energy_change" in r]
            if changes:
                lines.extend(
                    [
                        f"Maximum absolute energy change under the fitted law · {max(changes):.3g} in simulation units.",
                        "",
                    ]
                )
    if "reveal" in state:
        actual = state["reveal"]
        lines.extend(
            [
                f"**Simulator** · {actual['family']} · seed {actual['seed']} · `{actual['equation']}`",
                "",
            ]
        )
    if state.get("replayed"):
        lines.append("Replayed every choice, measurement and prediction successfully.")
    return "\n".join(lines).rstrip()


def execute(db, args):
    op = args.operation
    if op == "run":
        validate_run(args)
    if op == "status":
        _, state = load(db)
        if state["state"] == "paused" and campaign.active(db):
            state["state"] = "running"
    else:
        with campaign.exclusive(args.database), campaign.pause_on_interrupt() as stop:
            spec, state = load(db)
            if op == "run" and getattr(args, "visual", False):
                import visual_lab

                state = visual_lab.serve(db, args, spec, state, stop)
            elif op == "run" and state["state"] != "complete":
                prior_art.progress(f"Lab · {args.database} · blind")
                with instruments.connect(spec) as source:
                    advance(state, source, lambda s: save(db, s), args.steps, stop)
            elif op in ("replay", "reveal"):
                if state["state"] != "complete":
                    raise ValueError("finish the blind investigation before replay or reveal")
                if op == "reveal" and spec["kind"] != "physics":
                    raise ValueError("a recorded table has no simulator law to reveal")
                with instruments.connect(spec) as source:
                    if op == "replay":
                        again = initial(spec, state["budget"])
                        advance(again, source, lambda _: None, stop=stop, verbose=False)
                        if stop.is_set():
                            raise KeyboardInterrupt
                        if again != {k: v for k, v in state.items() if k != "record"}:
                            raise ValueError(
                                "lab replay differs from saved measurements or decisions"
                            )
                        state["replayed"] = True
                    else:
                        family, terms = source.reveal()
                        state["reveal"] = {
                            "seed": spec["seed"],
                            "family": family,
                            "equation": scientist.equation(terms),
                        }
    if args.json:
        return json.dumps({**state, "database": str(args.database)}, ensure_ascii=False, indent=2)
    output = render(state) + f"\n\nNotebook · {args.database}"
    if state["state"] == "paused":
        output += f"\nContinue with ./eql {shlex.quote(str(args.database))} lab run --blind"
    return output


def report(db):
    if not exists(db):
        return []
    return [render(load(db)[1]), ""]


def export(db, folder):
    if exists(db):
        state = load(db)[1]
        (folder / "lab.json").write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
