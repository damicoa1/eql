// Use first and second differences to fit equally spaced samples.
// Only the first three values are used to fit the candidate.
export function solve(input: string[]) {
  const values = input.map(Number);
  if (
    input.length < 3 ||
    input.length > 16 ||
    !values.every((n) => Number.isFinite(n) && Math.abs(n) <= 1e6)
  )
    return null;
  const [c, y1, y2] = values;
  const a = (y2 - 2 * y1 + c) / 2;
  const b = y1 - c - a;
  const predict = (x: number) => a * x * x + b * x + c;
  const format = (n: number) => String(Number(n.toPrecision(10)));
  const equation = [
    [a, "x²"],
    [b, "x"],
    [c, ""],
  ] as const;
  const rule =
    equation
      .filter(([n]) => n !== 0)
      .map(
        ([n, s], i) =>
          (i ? (n < 0 ? " − " : " + ") : n < 0 ? "−" : "") +
          (s && Math.abs(n) === 1 ? "" : format(Math.abs(n))) +
          s,
      )
      .join("") || "0";
  const mismatch = values.findIndex(
    (y, x) => x > 2 && Math.abs(y - predict(x)) > 1e-8,
  );
  return { values, mismatch, predict, rule, format };
}

export function fit(input: string[]) {
  const solution = solve(input);
  if (!solution)
    return "Enter 3–16 numbers between -1000000 and 1000000. Try /fit 4 2 6 16";
  const { values, mismatch, predict, rule, format } = solution;
  if (mismatch >= 0)
    return (
      "Candidate y = " +
      rule +
      "\nRejected at x = " +
      mismatch +
      ". Expected " +
      format(predict(mismatch)) +
      ", observed " +
      values[mismatch] +
      "."
    );
  return [
    "Candidate y = " + rule,
    values.length > 3
      ? values.length - 3 + " extra measurements matched."
      : "Three samples determine this quadratic fit. No extra checks.",
    "Prediction at x = " +
      values.length +
      " → " +
      format(predict(values.length)),
  ].join("\n");
}
export const sample = ["4", "2", "6", "16", "32"];
// Timings and reported usage from an isolated local five-agent eql chat session.
export const replay = [
  ["A1", "Analytical", 395, 43.26],
  ["A2", "Counterexample", 385, 28.31],
  ["R1", "Review A1", 594, 18.61],
  ["R2", "Review A2", 549, 31.6],
  ["S1", "Synthesis", 807, 16.35],
] as const;

// The preview accepts plain, equally spaced measurements as well as slash commands.
export function normalize(line: string) {
  const typed = line.trim();
  const values = typed.split(/[\s,]+/);
  if (
    values.every((value) =>
      /^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(value),
    )
  ) {
    return "/fit " + values.join(" ");
  }
  return typed;
}

export function parse(line: string) {
  const [op, ...args] = line
    .trim()
    .toLowerCase()
    .replace(/^eql\s+/, "")
    .replace(/^\//, "")
    .split(/\s+/);
  return { op, args };
}

export function run(line: string) {
  const { op, args } = parse(line);
  switch (op) {
    case "help":
    case "--help":
      return "/fit 4 2 6 16 32    Fit a rule and predict the next value\n/demo               Run the sample sequence\n/probe -2           Separate two competing equations\n/team               Replay a local agent experiment\n/check 1            Test n² > n for one positive integer\n/clear              Clear the screen\n↑ ↓                 Recall commands";
    case "check": {
      const n = Number(args[0]);
      if (args.length !== 1 || !Number.isSafeInteger(n) || n < 1 || n > 1000000)
        return "Try /check 1 with a positive integer up to 1000000.";
      return n * n > n
        ? n +
            "² = " +
            n * n +
            " > " +
            n +
            ". One match cannot prove a universal claim."
        : n +
            "² = " +
            n * n +
            ". The strict inequality fails. One counterexample refutes the claim.";
    }
    case "team":
      return args.length
        ? "The browser only replays the saved /team example. Ask your own question with eql chat locally."
        : "Recorded run · qwen2.5-coder:14b · 2,730 tokens · 91.3s\nIs n² > n for every positive integer?\nNo. At n = 1 the two sides are equal.";
    case "probe": {
      const x = Number(args[0] ?? -2);
      if (args.length > 1 || !Number.isFinite(x) || Math.abs(x) > 1e6)
        return "Try /probe -2 with a number between -1000000 and 1000000.";
      return (
        "At x = " +
        x +
        ", 3x predicts " +
        3 * x +
        " and 3|x| predicts " +
        3 * Math.abs(x) +
        ".\nSimulated reading → " +
        3 * x +
        ". " +
        (x < 0 ? "Only 3x matches." : "Both fit. Try a negative input.")
      );
    }
    case "demo":
      return "Measurements at x = 0…4 → 4, 2, 6, 16, 32\n" + fit(sample);
    case "fit":
      return fit(args);
    default:
      return "This preview supports local examples. Run /help for commands.";
  }
}
