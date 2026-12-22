"""Build optional, bundled Rust helpers in a private temporary directory."""

import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

import experiments


@contextmanager
def build(source):
    if source not in ("cap_score.rs", "physics.rs", "visual_worker.rs", "data_profile.rs"):
        raise ValueError("unknown native helper")
    compiler = shutil.which("rustc")
    if not compiler:
        raise ValueError(f"{source} requires rustc on PATH")
    with tempfile.TemporaryDirectory(prefix="eql-rust-") as folder:
        binary = Path(folder) / "worker"
        try:
            subprocess.run(
                [
                    compiler,
                    "--edition=2021",
                    "-O",
                    str(Path(__file__).with_name(source)),
                    "-o",
                    str(binary),
                ],
                check=True,
                timeout=60,
            )
        except subprocess.SubprocessError as exc:
            raise ValueError(f"could not build {source}") from exc
        yield binary


@contextmanager
def scorer(dimension):
    if dimension not in (3, 4, 5):
        raise ValueError("Rust scoring requires a cap-set experiment in dimensions 3–5")
    with (
        build("cap_score.rs") as binary,
        subprocess.Popen(
            [str(binary), str(dimension)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,
        ) as worker,
    ):

        def score(programs):
            if not programs:
                return []
            if len(programs) > 128:
                raise ValueError("use at most 128 candidates per batch")
            for program in programs:
                experiments.spans(program, experiments.VARIABLES[:dimension])
            worker.stdin.write("|".join(" ".join(p.split()) for p in programs) + "\n")
            worker.stdin.flush()
            fields = worker.stdout.readline().rstrip("\n").split("|")
            if len(fields) != len(programs) + 1 or fields.pop() != "":
                raise ValueError("incomplete Rust response")
            results = []
            for value in fields:
                if value == "overflow":
                    results.append(None)
                else:
                    witness = tuple(map(int, value.split()))
                    if (
                        not witness
                        or witness[0] < 0
                        or witness[-1] >= 3**dimension
                        or tuple(sorted(set(witness))) != witness
                    ):
                        raise ValueError("invalid Rust witness")
                    results.append((len(witness), witness))
            return results

        try:
            yield score
        finally:
            worker.terminate()
