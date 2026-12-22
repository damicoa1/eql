"""Finite measurement interface. Only the controller has access to these adapters."""

import hashlib
import itertools
import json
import math
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

PHYSICS = ("classical", "motion", "oscillator", "damped", "gravity")
SOURCE = Path(__file__).with_name("physics.rs")


class Instrument(Protocol):
    controls: tuple[str, ...]
    output: str
    candidates: tuple[tuple[float, ...], ...]
    tests: tuple[tuple[float, ...], ...]

    def measure(self, point: tuple[float, ...]) -> float: ...


class Dynamics(Instrument, Protocol):
    trajectories: tuple[tuple[float, float, float], ...]

    def endpoint(self, point: tuple[float, float, float]) -> tuple[float, float]: ...


def number(value):
    if type(value) not in (int, float) or not -1e6 <= value <= 1e6:
        raise ValueError("expected a finite numeric reading of magnitude at most 1,000,000")
    return float(value)


class Table:
    """An offline instrument. The learner never receives this table or the test labels."""

    def __init__(self, data):
        if not isinstance(data, dict) or set(data) != {"controls", "output", "train", "test"}:
            raise ValueError("expected controls, output, train and test")
        controls = data["controls"]
        if not isinstance(controls, list) or not 1 <= len(controls) <= 2:
            raise ValueError("provide one or two control names")
        names = [*controls, data["output"]]
        if not all(
            isinstance(n, str) and re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,15}", n) for n in names
        ) or len(set(names)) != len(names):
            raise ValueError("choose distinct short variable names")
        self.controls = tuple(controls)
        self.output = data["output"]
        self._values = {}

        def split(rows, minimum, maximum):
            if not isinstance(rows, list) or not minimum <= len(rows) <= maximum:
                raise ValueError("provide 4–128 training rows and 1–16 held-out rows")
            points = []
            for row in rows:
                if not isinstance(row, list) or len(row) != len(controls) + 1:
                    raise ValueError("each row must contain the controls followed by the reading")
                point = tuple(map(number, row[:-1]))
                if point in self._values or any(abs(z) > 1000 for z in point):
                    raise ValueError(
                        "use distinct inputs across both splits with magnitude at most 1000"
                    )
                self._values[point] = number(row[-1])
                points.append(point)
            return tuple(points)

        self.candidates = split(data["train"], 4, 128)
        self.tests = split(data["test"], 1, 16)

    def measure(self, point):
        if point not in self._values:
            raise ValueError("unavailable measurement")
        return self._values[point]


def dataset(path):
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("provide a local JSON table up to 64 KiB")
    data = json.loads(path.read_text(encoding="utf-8"))
    Table(data)
    return {"kind": "table", "data": data}


def simulation(mode, seed):
    if mode not in (*PHYSICS, "random") or type(seed) is not int or not 0 <= seed < 2**64:
        raise ValueError("expected a supported physics mode and an unsigned 64-bit seed")
    return {
        "kind": "physics",
        "mode": mode,
        "seed": seed,
        "source": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
    }


class Physics:
    controls = ("x", "v")
    output = "a"
    candidates = tuple(
        itertools.product(
            (1.0, -2.0, 0.5, -1.0, 2.0, 3.0, -3.0, -0.5), (1.0, -1.0, 2.0, -2.0, 0.0, 0.5, -0.5)
        )
    )
    tests = ((1.25, -0.25), (-1.75, 1.25), (2.25, 0.75))
    trajectories = ((2.0, 0.25, 0.375), (-2.5, 0.5, 0.75))

    def __init__(self, binary, spec):
        self._binary = binary
        self._init = f"{spec['mode']} {spec['seed']}"

    def _request(self, verb, point):
        query = " ".join([verb, *map(str, point)])
        try:
            result = subprocess.run(
                [str(self._binary)],
                input=f"{self._init}\n{query}\n",
                text=True,
                capture_output=True,
                timeout=5,
                check=True,
                start_new_session=True,
                cwd=self._binary.parent,
                env={"LC_ALL": "C"},
            )
        except subprocess.SubprocessError as error:
            raise ValueError(
                "physics worker failed. Resume from the last committed reading."
            ) from error
        return result.stdout.split()

    def measure(self, point):
        if point not in self.candidates and point not in self.tests:
            raise ValueError("unavailable measurement")
        (value,) = self._request("measure", point)
        return number(float(value))

    def endpoint(self, point):
        if point not in self.trajectories:
            raise ValueError("unavailable trajectory")
        x, v = self._request("endpoint", point)
        return number(float(x)), number(float(v))

    def trace(self, point):
        if point not in self.trajectories:
            raise ValueError("unavailable trajectory")
        values = self._request("trace", point)
        if len(values) != 66:
            raise ValueError("incomplete simulator trace")
        return [
            [number(float(x)), number(float(v))]
            for x, v in zip(values[::2], values[1::2], strict=True)
        ]

    def reveal(self):
        family, *fields = self._request("reveal", ())
        if family not in (*PHYSICS, "random") or len(fields) != 6:
            raise ValueError("invalid reveal")
        c, k, b, h, d, g = map(float, fields)
        terms = {"1": c, "x": -k, "v": -b, "x^3": -h, "v*abs(v)": -d, "sign(x)/x^2": -g}
        if not all(math.isfinite(v) for v in terms.values()):
            raise ValueError("invalid coefficients")
        return family, {t: v for t, v in terms.items() if v}


@contextmanager
def connect(spec, *, visual=False):
    if spec["kind"] == "table":
        yield Table(spec["data"])
        return
    if spec["kind"] != "physics" or spec != simulation(spec["mode"], spec["seed"]):
        raise ValueError("physics source or version changed. Restore it before replay.")
    import native

    with native.build("visual_worker.rs" if visual else "physics.rs") as binary:
        yield Physics(binary, spec)
