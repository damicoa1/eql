"""Optional local research sessions. No command is evaluated by a shell."""

import argparse
import json
import math
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from http.client import HTTPException
from pathlib import Path

import agent_reports
import benchmarks
import campaign
import onboarding
import private_store
import research
import workspace
from papers import clean
from terminal_ui import Terminal

SCHEMA = """CREATE TABLE IF NOT EXISTS session (
    id INTEGER PRIMARY KEY, updated TEXT, body TEXT, checksum TEXT
)"""
COMMANDS = {
    "/demo": "Recover five equations offline",
    "/fit": "Fit and test a sequence, e.g. /fit 4 2 6 16 32",
    "/chart": "Plot numbers or the latest experiment",
    "/models": "List installed local models",
    "/model": "Choose a model for this session",
    "/team": "Ask two researchers, two reviewers and a synthesizer",
    "/agents": "Inspect the latest team and its token counts",
    "/details": "Expand the latest result or a numbered turn",
    "/usage": "Show tokens, API cost and elapsed time",
    "/history": "Show the turns in this session",
    "/sessions": "List this project's sessions",
    "/resume": "Reopen a session by number",
    "/new": "Start a fresh session",
    "/help": "Filter commands, e.g. /help mod",
    "/exit": "Leave the session",
}


def store(**options):
    return private_store.catalog(
        workspace.state_dir() / "chats" / "sessions.catalog", SCHEMA, **options
    )


def sessions():
    with store() as db:
        rows = (
            db.execute(
                "SELECT id, updated, json_extract(body,'$.turns[0].question') FROM session ORDER BY updated DESC, id DESC LIMIT 50"
            ).fetchall()
            if db
            else []
        )
    for number, updated, title in rows:
        print(f"  #{number}  {updated[:16]}  {clean(title)[:52]}")
    if not rows:
        print("  No sessions yet. Try /demo.")


def numbers(values, minimum=1):
    parts = values.split()
    if not minimum <= len(parts) <= 32:
        raise ValueError(f"enter {minimum}–32 space-separated measurements")
    result = [float(x) for x in parts]
    if any(not math.isfinite(x) or abs(x) > 1e6 for x in result):
        raise ValueError("measurements must be finite and within ±1000000")
    return result


def chart(values):
    if not values:
        raise ValueError("try /chart 1 4 9 16 or run /demo")
    low, high = min(values), max(values)
    ramp = "▁▂▃▄▅▆▇█" if Terminal().unicode else ".:-=+*#@"
    plot = "".join(ramp[round(7 * (x - low) / (high - low or 1))] for x in values)
    return f"{plot}   min {low:g}   max {high:g}   n={len(values)}"


def fit(values):
    c, first, second = values[:3]
    a = (second - 2 * first + c) / 2
    b = first - c - a

    def predict(x):
        return a * x * x + b * x + c

    rows = [f"x={x}   observed {y:g}   predicted {predict(x):g}" for x, y in enumerate(values)]
    miss = next((x for x, y in enumerate(values) if x >= 3 and abs(y - predict(x)) > 1e-8), None)
    terms = []
    for coef, symbol in ((a, "x²"), (b, "x"), (c, "")):
        if coef:
            magnitude = "" if symbol and abs(coef) == 1 else f"{abs(coef):.10g}"
            sign = (" - " if terms else "-") if coef < 0 else (" + " if terms else "")
            terms.append(sign + magnitude + symbol)
    result = "y = " + ("".join(terms) or "0")
    if miss is not None:
        result += f"   Rejected at x={miss}. Expected {predict(miss):g}, observed {values[miss]:g}."
    else:
        result += f" · {len(values) - 3} extra checks · Next {predict(len(values)):.10g}"
    return result, rows


def complete(prefix, index):
    matches = [cmd + " " for cmd in COMMANDS if prefix.startswith("/") and cmd.startswith(prefix)]
    return matches[index] if index < len(matches) else None


def keyboard():
    if not sys.stdin.isatty():
        return
    try:
        import readline
    except ImportError:
        return
    readline.set_completer_delims(" \t\n")
    readline.set_completer(complete)
    edit = getattr(readline, "backend", "") == "editline" or "libedit" in (readline.__doc__ or "")
    readline.parse_and_bind("bind ^I rl_complete" if edit else "tab: complete")


def display(text):
    return "\n".join(clean(line) for line in text.splitlines())


def observe(data, number):
    agents = agent_reports.team(data, [], None)
    agent = next(a for a in agents if any(t["id"] == number for t in a["attempts"]))
    active = " ".join(a["id"] for a in agents if a["state"] == "running")
    label = agent["stage"] + " · " + agent["role"]
    tokens = agent["usage"]["tokens"]
    state = agent["state"] + (f" · {tokens} tok" if tokens is not None else "")
    # Update on committed checkpoints. No polling or inferred token counts.
    if agent["state"] != "running":
        measured = [
            a["usage"]["tokens"]
            for a in agents
            if a["state"] == "complete" and a["usage"]["tokens"] is not None
        ]
        if measured:
            state += "  " + chart(measured).split()[0]
    bar = "".join(
        {"complete": "#", "running": ">", "failed": "!"}.get(a["state"], ".") for a in agents
    )
    print(
        f"  [{bar}] {data['done']}/{data['total']}  {agent['id']}  {clean(label)}  {state}"
        + (f"  |  live {active}" if active else ""),
        flush=True,
    )


class Session:
    def __init__(self, model=None):
        self.model = model
        self.id = self.checksum = None
        self.turns = []
        self.ui = Terminal()

    def resume(self, number):
        with store() as db:
            row = (
                db.execute("SELECT * FROM session WHERE id=?", (int(number),)).fetchone()
                if db
                else None
            )
        if not row:
            raise ValueError("session not found. Use /sessions")
        if private_store.digest(row["body"]) != row["checksum"]:
            raise ValueError("session checksum mismatch")
        body = json.loads(row["body"])
        self.id, self.checksum = row["id"], row["checksum"]
        self.model, self.turns = body["model"], body["turns"]

    def save(self, turn):
        if len(self.turns) >= 200:
            raise ValueError("session full. Use /new")
        raw = private_store.encode({"model": self.model, "turns": [*self.turns, turn]})
        digest = private_store.digest(raw)
        with store(create=True, write=True) as db:
            values = (campaign.stamp(), raw, digest)
            if self.id is None:
                number = db.execute(
                    "INSERT INTO session(updated,body,checksum) VALUES(?,?,?)", values
                ).lastrowid
            else:
                number = self.id
                if not db.execute(
                    "UPDATE session SET updated=?,body=?,checksum=? WHERE id=? AND checksum=?",
                    (*values, number, self.checksum),
                ).rowcount:
                    raise ValueError("session changed in another terminal. Use /resume to reload")
        self.id, self.checksum = number, digest
        self.turns.append(turn)

    def status(self):
        total = sum(t["tokens"] or 0 for t in self.turns)
        partial = "+" if any(t["partial"] for t in self.turns) else ""
        elapsed = sum(t["seconds"] for t in self.turns)
        return f"#{self.id or 'new'} · {clean(self.model) or 'offline'} · {total:,}{partial} tokens · $0.00 API · {elapsed:.1f}s"

    def choose(self):
        if not self.model:
            raise ValueError("pick a local model with /models then /model NAME. Try /demo offline")
        return self.model

    def ask(self, question):
        model = self.choose()
        research.installed([model])
        messages = [
            {
                "role": "system",
                "content": "You are eql, a research assistant. Distinguish conjectures from evidence. Give concise, checkable explanations. You have no tools. Never claim to have searched papers or run an experiment.",
            }
        ]
        for turn in self.turns[-6:]:
            messages.extend(
                [
                    {"role": "user", "content": turn["question"][:800]},
                    {"role": "assistant", "content": turn["answer"][:1200]},
                ]
            )
        messages.append({"role": "user", "content": question})
        print(self.ui.dim(f"  Asking {clean(model)} locally…"), flush=True)
        response = research.local_api(
            "chat",
            180,
            {
                "model": model,
                "messages": messages,
                "stream": False,
                "options": {"num_ctx": 8192, "num_predict": 768, "temperature": 0.2},
            },
        )
        message = response.get("message") if isinstance(response, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip() or not response.get("done"):
            raise ValueError("local model returned no answer")
        counts = [agent_reports.token(response.get(k)) for k in ("prompt_eval_count", "eval_count")]
        answer = display(content)[:12000]
        if response.get("done_reason") == "length":
            answer += "\n[output limit reached]"
        return {
            "answer": answer,
            "tokens": sum(x or 0 for x in counts),
            "partial": None in counts,
            "details": [
                f"Local model · {model}",
                f"Input {counts[0]} · Output {counts[1]}",
                "Model response · unverified",
            ],
        }

    def team(self, question, create, required, positive):
        if not question:
            raise ValueError("use /team followed by a question")
        args = campaign.standalone(required, positive).parse_args(
            ["--model=" + self.choose(), "--agents", "2", "--", question]
        )
        args.preflight = campaign.preflight(args)
        args.database = (
            Path(tempfile.mkdtemp(prefix="campaign-", dir=workspace.state_dir()))
            / "notebook.sqlite"
        )
        args.action, args.budget, args.hypothesis = "run", 8, None
        create(args)
        print("  Notebook ·", args.database, flush=True)
        with closing(agent_reports.connect(args.database, write=True)) as db:
            data = campaign.execute(db, args, observe=observe)
        agents = agent_reports.team(data, [], None)
        stats = agent_reports.totals([t for a in agents for t in a["attempts"]], None)
        summary = next(
            (a["output"] for a in data["attempts"] if a["stage"] == "synthesis" and a["output"]),
            None,
        )
        answer = summary["answer"] if summary else f"Campaign {data['state']}. See /details."
        rows = [
            f"{a['id']}  {a['stage']} · {a['role']} · {a['state']} · {agent_reports.count(a['usage']['tokens'])} tokens · {agent_reports.duration(a['usage']['call_seconds'])}"
            for a in agents
        ]
        return {
            "answer": answer,
            "details": campaign.output(data, args).splitlines(),
            "agents": rows,
            "values": [
                a["usage"]["tokens"]
                for a in agents
                if a["attempts"] and a["usage"]["tokens"] is not None
            ],
            "tokens": stats["tokens"],
            "partial": bool(stats["incomplete_usage"]),
        }

    def handle(self, line, callbacks):
        if len(line) > 3000:
            raise ValueError("use at most 3000 characters")
        operation, _, value = line.partition(" ")
        cmd = operation.lower() if line.startswith("/") else ""
        value = value.strip()
        if cmd in ("/exit", "/quit"):
            return False
        if cmd in ("/help", "/"):
            for name, hint in COMMANDS.items():
                if value.lower() in name + " " + hint.lower():
                    print(f"  {self.ui.bold(name.ljust(12))}  {hint}")
        elif cmd == "/models":
            print(
                "  "
                + ("\n  ".join(map(clean, research.available_models())) or "No models installed")
            )
        elif cmd == "/model":
            research.installed([value])
            self.model = value
            print("  Selected", clean(value))
        elif cmd == "/usage":
            print("  Session total ·", self.status())
            for i, t in enumerate(self.turns, 1):
                print(
                    f"  {i}  {clean(t['model']) or 'offline'} · {t['tokens']} tokens · {t['seconds']:.2f}s"
                )
        elif cmd == "/history":
            for i, t in enumerate(self.turns, 1):
                print(f"  {i}  {clean(t['question'])[:80]}\n     {clean(t['answer'])[:100]}")
        elif cmd == "/sessions":
            sessions()
        elif cmd in ("/new", "/resume"):
            if cmd == "/new":
                self.__init__(self.model)
            else:
                self.resume(value)
                self.show(len(self.turns))
        elif cmd == "/details":
            self.show(int(value) if value else len(self.turns), full=True)
        elif cmd == "/agents":
            team = next((t for t in reversed(self.turns) if "agents" in t), None)
            if team:
                print(display("\n".join(team["agents"])))
                if team["values"]:
                    print("  Tokens by agent  " + chart(team["values"]))
            else:
                print("  Start with /team QUESTION")
        elif cmd == "/chart" and not value:
            print(
                "  "
                + chart(next((t["values"] for t in reversed(self.turns) if t.get("values")), []))
            )
        elif cmd and cmd not in ("/demo", "/fit", "/chart", "/team"):
            raise ValueError("unknown command. Type /help or press Tab after /")
        else:
            if len(self.turns) >= 200:
                raise ValueError("session full. Use /new")
            start = time.monotonic()
            turn = {"question": line, "tokens": 0, "partial": False, "model": None, "details": []}
            if cmd == "/demo":
                data = benchmarks.run(
                    argparse.Namespace(suite="rediscovery", output=None, rust=False, compare=None),
                    quiet=True,
                )
                metrics = data["metrics"]
                turn.update(
                    answer=f"{metrics['passed']}/{metrics['total']} rules recovered · {metrics['measurements']} extra measurements",
                    values=[metrics["before_probe"], metrics["passed"]],
                    details=[
                        f"{r['id']}   {onboarding.equation(r)}   {len(r.get('holdout', []))} tests   {'passed' if r['passed'] else 'miss'}"
                        for r in data["cases"]
                    ]
                    + [str(Path(data["folder"]) / "report.md")],
                )
            elif cmd == "/fit":
                turn["values"] = numbers(value, 3)
                turn["answer"], turn["details"] = fit(turn["values"])
            elif cmd == "/chart":
                turn.update(answer="Measurements", values=numbers(value))
            elif cmd == "/team":
                workspace.state_dir().mkdir(mode=0o700, exist_ok=True)
                turn.update(self.team(value, *callbacks), model=self.model)
            else:
                turn.update(self.ask(line), model=self.model)
            turn["seconds"] = time.monotonic() - start
            self.save(turn)
            self.show(len(self.turns))
        return True

    def show(self, n, full=False):
        if not 1 <= n <= len(self.turns):
            raise ValueError("choose a turn from /history")
        t = self.turns[n - 1]
        print(self.ui.bold(f"  eql · {n}") + (" · model output, unverified" if t["model"] else ""))
        print("  " + display(t["answer"]).replace("\n", "\n  "))
        if t.get("values"):
            print("  " + chart(t["values"]))
        if full:
            print("  " + display("\n".join(t["details"])).replace("\n", "\n  "))
        elif t["details"]:
            print(self.ui.dim(f"  /details {n}  Expand result"))


def main(argv, create, required, positive):
    parser = argparse.ArgumentParser(prog="eql chat", description=__doc__)
    parser.add_argument("--model", help="installed Ollama model")
    parser.add_argument("--resume", type=positive, metavar="ID")
    parser.add_argument("--list", action="store_true", help="list project sessions and exit")
    args = parser.parse_args(argv)
    if args.list:
        sessions()
        return
    session = Session(campaign.default_model())
    if args.resume:
        session.resume(args.resume)
    if args.model:
        session.model = args.model
    if not session.ui.unicode and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    keyboard()
    session.ui.heading("Research session", "local")
    print("  /demo  ·  /fit  ·  /team  ·  /help  ·  /exit")
    print(session.ui.dim("  Saved locally after each turn. Type / and press Tab for commands."))
    if args.resume:
        session.show(len(session.turns))
    while True:
        try:
            print("\n  " + session.ui.dim(session.status()))
            line = clean(input("  › " if session.ui.unicode else "  > "))
            if line and not session.handle(line, (create, required, positive)):
                break
        except EOFError:
            break
        except KeyboardInterrupt:
            print("\n  Interrupted. Use /exit to leave.")
        except (ValueError, OSError, HTTPException, sqlite3.Error, OverflowError) as exc:
            print("  ! " + clean(exc))
