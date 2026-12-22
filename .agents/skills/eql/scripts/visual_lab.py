"""Optional, loopback-only view of a single lab notebook."""

import json
import secrets
import sqlite3
import time
import webbrowser
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import instruments
import laboratory
import noisy
import prior_art
import scientist

ASSETS = Path(__file__).with_name("visual")
IDLE_SECONDS = 15 * 60


def page(nonce="", snapshot=None):
    def read(name):
        return (ASSETS / name).read_text(encoding="utf-8")

    data = json.dumps(snapshot, allow_nan=False).replace("<", "\\u003c")
    return (
        read("index.html")
        .replace("__STYLE__", read("studio.css"))
        .replace("__APP__", read("studio.js"))
        .replace("__NONCE__", nonce)
        .replace("__SNAPSHOT__", data)
    ).encode()


def candidates(names, output, rows, previous, tolerance=None):
    """Reconstruct the displayed contenders solely from this prefix of the transcript."""
    if tolerance is not None:
        fits = noisy.candidates(names, rows, tolerance)
        return [f["model"] for f in fits], {
            "count": len(fits),
            "active": [
                {"equation": scientist.equation(f["model"], output), "terms": f["model"]}
                for f in fits[:3]
            ],
            "bestError": fits[0]["loo_max_error"] if fits else None,
        }
    models = scientist.hypotheses(names, rows)
    rejected = []
    if rows:
        last = rows[-1]
        features = scientist.features(names, last["input"])
        for model in previous:
            y = scientist.evaluate(model, features)
            if not scientist.close(y, last["value"]):
                rejected.append({"equation": scientist.equation(model, output), "prediction": y})
    return models, {
        "count": len(models),
        "rejectCount": len(rejected),
        "rejected": rejected[:5],
        "active": [{"equation": scientist.equation(m, output), "terms": m} for m in models[:6]],
    }


def fitted_values(state):
    """Draw the frozen regression without touching any reserved labels."""
    names, model = state["controls"], state["model"]

    def predict(point):
        return scientist.evaluate(model, scientist.features(names, point))

    fitted = [predict(row["input"]) for row in state["training"]]
    curve = []
    if len(names) == 1:
        xs = [r["input"][0] for r in state["training"] + state["predictions"]]
        lo, hi = min(xs), max(xs)
        # Never connect a singular inverse-square term across zero.
        if not (lo <= 0 <= hi and any(k.startswith("sign(") for k in model)):
            for i in range(161):
                x = lo + (hi - lo) * i / 160
                y = predict([x])
                if y is None:
                    return fitted, []
                curve.append([x, y])
    return fitted, curve


class Session:
    def __init__(self, db, spec, state, limit, stack, stop):
        self.db, self.spec, self.state = db, spec, state
        self.stack, self.stop = stack, stop
        self.source = None
        self.start = self.revision
        self.limit = limit
        self.revealed = None
        self.traces = {}
        self.rounds = []
        self.models = []
        self.closed = False

    @property
    def revision(self):
        return len(self.state["training"]) + len(self.state["validation"])

    @property
    def can_step(self):
        return self.state["phase"] != "done" and (
            self.limit is None or self.revision - self.start < self.limit
        )

    def instrument(self):
        if self.source is None:
            self.source = self.stack.enter_context(instruments.connect(self.spec, visual=True))
        return self.source

    def step(self, revision):
        if self.can_step and revision == self.revision:
            try:
                laboratory.advance(
                    self.state,
                    self.instrument(),
                    lambda row: laboratory.save(self.db, row),
                    1,
                    self.stop,
                )
            except Exception:
                # Only committed measurements count, even if the client retries.
                _, self.state = laboratory.load(self.db)
                raise

    def reveal(self):
        if self.state["state"] != "complete" or self.state["instrument"] != "physics":
            raise ValueError("Only a completed physics investigation can be revealed.")
        if self.revealed is None:
            family, terms = self.instrument().reveal()
            self.revealed = {
                "family": family,
                "equation": scientist.equation(terms),
                "same": terms == self.state.get("model"),
            }
        return self.revealed

    def trace(self, row):
        point = tuple(row["input"])
        if point not in self.traces:
            actual = self.instrument().trace(point)
            if actual[-1] != row["value"]:
                raise ValueError("The plotted endpoint disagrees with the saved measurement.")
            x, v, t = point
            predicted = [
                scientist.forecast(self.state["model"], x, v, t * i / 32) for i in range(33)
            ]
            if predicted[-1] != row["prediction"]:
                raise ValueError("The predicted endpoint differs from the saved forecast.")
            self.traces[point] = {"observed": actual, "predicted": predicted}
        return self.traces[point]

    def public(self):
        state = self.state
        # Explicit allowlist. Keep the private configuration and unqueried data off the wire.
        view = {
            k: state[k]
            for k in (
                "instrument",
                "budget",
                "controls",
                "output",
                "state",
                "outcome",
                "phase",
                "equation",
                "model",
                "freeze_hash",
                "reason",
                "training",
                "validation",
                "alternatives",
                "predictions",
                "tolerance",
                "fit",
                "test_rmse",
            )
            if k in state
        }
        rows = state["training"]
        while len(self.rounds) < len(rows):
            self.models, info = candidates(
                state["controls"],
                state["output"],
                rows[: len(self.rounds) + 1],
                self.models,
                state.get("tolerance"),
            )
            self.rounds.append(info)
        view.update(rounds=self.rounds, revision=self.revision, canStep=self.can_step)
        view["paths"] = [
            self.trace(row) for row in state["validation"] if row["kind"] == "trajectory"
        ]
        if "fit" in state:
            view["fitted"], view["curve"] = fitted_values(state)
        if self.revealed:
            view["reveal"] = self.revealed
        return view


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # The URL contains a session capability.

    def send(self, content, kind="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            f"default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'nonce-{self.server.nonce}'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(content)

    def dispatch(self):
        server = self.server
        if self.headers.get("Host") != server.host or not self.path.startswith(server.prefix):
            return self.send(b"{}", status=404)
        action = self.path[len(server.prefix) :]
        if self.command == "GET" and not action:
            return self.send(page(server.nonce), "text/html")
        if (
            self.command != "POST"
            or self.headers.get("Origin") != server.origin
            or self.headers.get("X-Eql") != "lab"
            or self.headers.get("Transfer-Encoding")
            or self.headers.get("Content-Length", "0") != "0"
        ):
            return self.send(b"{}", status=403)
        session = server.session
        server.last = time.monotonic()
        if action == "step":
            rev = self.headers.get("X-Revision", "")
            if not rev.isascii() or not rev.isdigit() or len(rev) > 3:
                return self.send(b"{}", status=400)
            session.step(int(rev))
        elif action == "reveal":
            if session.state["state"] != "complete" or session.state["instrument"] != "physics":
                return self.send(b"{}", status=409)
            session.reveal()
        elif action == "snapshot":
            return self.send(page(snapshot=session.public()), "text/html")
        elif action == "close":
            session.closed = True
            return self.send(b"{}")
        elif action != "state":
            return self.send(b"{}", status=404)
        return self.send(json.dumps(session.public(), allow_nan=False).encode())

    def do_GET(self):
        try:
            self.dispatch()
        except (BrokenPipeError, ConnectionResetError):
            return
        except (OSError, ValueError, sqlite3.Error) as exc:
            prior_art.progress(f"Visual lab · {exc}")
            self.send(
                b'{"error":"The operation failed. Check the terminal and retry."}', status=500
            )

    do_POST = do_GET


class Server(HTTPServer):
    def __init__(self, session):
        super().__init__(("127.0.0.1", 0), Handler)
        self.timeout = 0.25
        self.session = session
        self.host = "127.0.0.1:" + str(self.server_port)
        self.origin = "http://" + self.host
        self.prefix = "/" + secrets.token_urlsafe(24) + "/"
        self.nonce = secrets.token_urlsafe(18)
        self.last = time.monotonic()

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(2)
        return sock, addr


def serve(db, args, spec, state, stop):
    with ExitStack() as stack:
        session = Session(db, spec, state, args.steps, stack, stop)
        server = stack.enter_context(Server(session))
        url = server.origin + server.prefix
        prior_art.progress(
            f"Visual lab · {url}\nNotebook · {args.database}\nEnd with Ctrl-C or the browser exit button. Idle sessions expire after 15 minutes."
        )
        if not args.no_open:
            try:
                webbrowser.open(url)
            except webbrowser.Error:
                prior_art.progress("Open the local link above.")
        while (
            not (stop.is_set() or session.closed) and time.monotonic() - server.last < IDLE_SECONDS
        ):
            server.handle_request()
        return session.state
