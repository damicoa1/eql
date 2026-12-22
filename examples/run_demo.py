"""Build a fresh research notebook using the same CLI a skill user would run."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / ".agents/skills/eql/scripts/eql.py"
EXPERIMENT = HERE / "cap_sets.py"
sys.path.insert(0, str(TOOL.parent))
from workspace import state_dir


def main():
    base = state_dir()
    base.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="cap-sets-", dir=base))
    db = folder / "notebook.sqlite"
    print(f"Notebook at {db}", flush=True)

    def log(*args):
        subprocess.run([sys.executable, TOOL, db, *args], check=True)

    log(
        "init",
        "--question",
        "How many points can we choose from a 3 × 3 × 3 grid without a line?",
        "--scope",
        "Use coordinates 0, 1, 2 with arithmetic modulo 3. A line consists of three "
        "distinct points summing to zero in every coordinate. This is a known benchmark.",
        "--success",
        "Exhibit a valid set of size k and rule out every set of size k + 1.",
        "--budget",
        "4",
    )
    log(
        "source",
        "https://www.math.ucdavis.edu/~anne/WQ2023/set_game.pdf#page=13",
        "Hillary Fairbanks, Proposition 9, gives the known maximum in three dimensions. "
        "This run tests whether we can reproduce it.",
    )
    log(
        "propose",
        "The first greedy set, taking points in dictionary order, is optimal.",
        "--approach",
        "Build the set, then challenge it by varying which point comes first.",
    )
    log(
        "propose",
        "Changing the order can beat the first greedy set.",
        "--approach",
        "Move one point at a time to the front. Keep an ordering only when it improves the score.",
    )

    output = subprocess.check_output([sys.executable, EXPERIMENT])
    results = folder / "results.json"
    results.write_bytes(output)
    data = json.loads(output)
    baseline, witness = len(data["baseline"]), data["witness"]
    size = len(witness)
    if size <= baseline or data["larger"] is not None:
        raise RuntimeError(
            "the experiment no longer supports the demo narrative. Inspect results.json"
        )

    log(
        "check",
        "1",
        "inconclusive",
        f"The first pass selected {baseline} points. No further point fits without moving another.",
        "--kind",
        "example",
        "--method",
        f"Run `python3 cap_sets.py` in exported E1 with Python {sys.version.split()[0]}. "
        "Compare the JSON with results.json. All checks use this deterministic run.",
        "--file",
        EXPERIMENT,
        "--file",
        results,
    )
    trial = data["scores"].index(size)
    log(
        "check",
        "2",
        "supports",
        f"Trial {trial} reached {size} points, up from {baseline}. "
        f"The checker inspected all {data['triples']} triples. None formed a line.\n\n"
        + " ".join("`" + "".join(map(str, p)) + "`" for p in witness),
        "--kind",
        "example",
        "--method",
        "Inspect scores and witness in E1. The generator blocks modular pair completions. "
        "The checker instead looks for triples whose values in each coordinate are all equal or all distinct.",
    )
    log(
        "check",
        "1",
        "challenges",
        f"E2 exhibits {size} admissible points. This contradicts the claimed maximum of {baseline}.",
        "--kind",
        "counterexample",
        "--method",
        "Compare baseline and witness in E1 using the E2 test.",
    )
    log(
        "review",
        "1",
        "refuted",
        "--fit",
        "target",
        "--critique",
        "A set can resist every single addition while a different set is larger.",
        "--next",
        "Use the better construction as a lower bound.",
    )
    log(
        "review",
        "2",
        "supported",
        "--fit",
        "step",
        "--critique",
        "The witness has distinct in-domain points. Sampling orders leaves the upper bound open.",
        "--next",
        "Look for a larger set without assuming any greedy order.",
    )
    log(
        "propose",
        f"The maximum is {size}.",
        "--parent",
        "1",
        "--approach",
        f"Combine E2 with an exhaustive search for {size + 1} points.",
    )
    log(
        "check",
        "3",
        "supports",
        f"No set of size {size + 1} survived. The search visited {data['nodes']:,} recursion nodes.",
        "--kind",
        "exhaustive",
        "--method",
        "Inspect find_cap in E1. It enumerates sets in increasing index order, removing only "
        "points that complete a line with a chosen pair. A branch stops when too few candidates remain.",
    )
    log(
        "review",
        "3",
        "supported",
        "--fit",
        "target",
        "--critique",
        f"E2 attains {size}. Any larger set would contain a valid subset of size {size + 1}, "
        "which E4 excludes. This is a finite computational reproduction. Both checks share "
        "the coordinate test and neither constitutes a machine-checked formal proof.",
        "--next",
        "The benchmark is complete. Use a different search strategy before scaling the dimension.",
    )
    log("export", folder / "evidence")


if __name__ == "__main__":
    main()
