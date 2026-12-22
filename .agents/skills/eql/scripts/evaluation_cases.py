"""Fixed, tool-free model challenges. Only the question goes to the model."""

import hashlib
import json
import math
from dataclasses import dataclass

VERSION = "scientific-v1"
SYSTEM = """Solve this single challenge independently. Return JSON with an integer answer and
an integer confidence from 0 to 100, your estimated probability in percent that your answer
is correct. For a numbered list of designs, return the number of the best design.
For a counterexample, return a witness in the specified range or 0 if none exists."""
SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "integer"},
        "confidence": {"type": "integer", "minimum": 0, "maximum": 100},
    },
    "required": ["answer", "confidence"],
    "additionalProperties": False,
}
OPTIONS = {"temperature": 0, "num_predict": 256, "num_ctx": 4096}


@dataclass(frozen=True)
class Case:
    id: str
    domain: str
    question: str
    accepted: tuple[int, ...]
    explanation: str

    def grade(self, answer):
        return type(answer) is int and answer in self.accepted


def witness(code, claim, predicate, explanation):
    failures = tuple(n for n in range(1, 31) if not predicate(n))
    return Case(
        code,
        "counterexamples",
        f"For every integer n from 1 through 30, {claim}. Give any counterexample n or 0 if none exists.",
        failures or (0,),
        explanation,
    )


CASES = (
    Case(
        "R1",
        "reasoning",
        "Among 80 distinct observations, 45 passed test A, 38 passed test B and 12 passed neither. How many passed both?",
        (15,),
        "The union has 68 observations. Subtract 68 from 45 + 38.",
    ),
    Case(
        "R2",
        "reasoning",
        "A vessel contains 40 liters of a uniform 30% solution by volume. Remove 10 liters, replace them with pure water and mix. Repeat that operation once. How many milliliters of the original solute remain? Assume additive volumes.",
        (6750,),
        "12,000 milliliters multiplied by (3/4) squared leaves 6,750.",
    ),
    Case(
        "R3",
        "reasoning",
        "A linear map sends (1,1) to (5,1) and (1,-1) to (1,3). What is the second coordinate of the image of (4,2)?",
        (6,),
        "The input is three copies of (1,1) plus one copy of (1,-1).",
    ),
    Case(
        "R4",
        "reasoning",
        "A detector is tested on 1,000 objects. Exactly 100 are defective. It flags 90% of the defective objects and 10% of the others. What integer percentage of flagged objects are defective?",
        (50,),
        "There are 90 true and 90 false positives.",
    ),
    witness(
        "C1",
        "if n is odd, n squared leaves remainder 1 modulo 8",
        lambda n: n % 2 == 0 or n * n % 8 == 1,
        "Odd squares are 1 modulo 8.",
    ),
    witness(
        "C2",
        "if n is divisible by 6 and 4, it is divisible by 24",
        lambda n: n % 6 or n % 4 or n % 24 == 0,
        "12 is divisible by 6 and 4 but not by 24.",
    ),
    witness(
        "C3",
        "n squared plus n plus 11 is prime",
        lambda n: all((n * n + n + 11) % d for d in range(2, math.isqrt(n * n + n + 11) + 1)),
        "For example, n = 10 gives 121, which equals 11 squared.",
    ),
    witness(
        "C4",
        "the product of n and its next two consecutive integers is divisible by 6",
        lambda n: n * (n + 1) * (n + 2) % 6 == 0,
        "Three consecutive integers contain a multiple of 3 and an even number.",
    ),
    Case(
        "D1",
        "design",
        """Which design most directly estimates the causal effect of a cooling setting on yield when temperature drifts by shift?
1. Use high cooling in the morning and low in the evening.
2. Randomize cooling level within each shift across independent batches and compare within shifts.
3. Let operators choose the setting for each batch.
4. Compare this month at high cooling with last month at low cooling.""",
        (2,),
        "Random assignment within shifts controls for time-of-day differences.",
    ),
    Case(
        "D2",
        "design",
        """A model must predict failure on previously unseen machines. Each machine contributes many correlated rows. Which protocol best tests generalization?
1. Randomly split individual rows.
2. Tune on all machines and report training error.
3. Fit preprocessing on all rows before splitting machines.
4. Separate machines before preprocessing, tune on training machines and test once on untouched machines.""",
        (4,),
        "Keep machine identities separate and fit preprocessing only on training data.",
    ),
    Case(
        "D3",
        "design",
        """At x = 1, 2, 3, 4 two frozen theories predict [3, 5, 7, 9] and [10, 6, 7, 12]. Noise is independent Gaussian with the same known variance at every setting. Which single setting maximizes the absolute separation of their means?
1. x = 1
2. x = 2
3. x = 3
4. x = 4""",
        (1,),
        "Absolute differences are 7, 1, 0 and 3.",
    ),
    Case(
        "D4",
        "design",
        """A team screened 200 candidate formulas on one table and chose the lowest error. Which action best estimates the chosen formula's predictive error on new samples?
1. Report its minimum screening error.
2. Remove rows with large residuals and report the remaining error.
3. Freeze the formula and metric, then evaluate once on a new independent sample from the target population.
4. Use new samples to select further changes and report the minimum error on those same samples.""",
        (3,),
        "An independent test avoids reusing selection data.",
    ),
)
DOMAINS = tuple(dict.fromkeys(c.domain for c in CASES))
SUITE = hashlib.sha256(
    json.dumps(
        [VERSION, SYSTEM, SCHEMA, OPTIONS, [vars(c) for c in CASES]], sort_keys=True
    ).encode()
).hexdigest()


def request(model, question):
    return {
        "model": model,
        "stream": False,
        "format": SCHEMA,
        "options": OPTIONS,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}],
    }


def parse(response):
    if (
        not isinstance(response, dict)
        or response.get("done") is not True
        or response.get("done_reason") == "length"
    ):
        raise ValueError("incomplete generation")
    result = json.loads(response["message"]["content"])
    if not isinstance(result, dict) or set(result) != {"answer", "confidence"}:
        raise ValueError("invalid answer format")
    if (
        type(result["answer"]) is not int
        or type(result["confidence"]) is not int
        or not 0 <= result["confidence"] <= 100
    ):
        raise ValueError("invalid answer or confidence")
    return result
