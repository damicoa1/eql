"use client";
import { useState, useRef, useEffect } from "react";
import Link from "next/link";
import { Copy } from "./actions";
import { Field } from "./field";
import { normalize, run, parse, replay, sample, solve } from "@/lib/experiment";

const examples = [
  ["Predict a value", "/fit 4 2 6 16 32", "M3 17l6-6 4 4 8-10m-6 0h6v6"],
  [
    "Compare rules",
    "/probe -2",
    "M4 5h3c6 0 4 14 10 14h3m-3-3 3 3-3 3M4 19h3c6 0 4-14 10-14h3m-3-3 3 3-3 3",
  ],
  [
    "Replay a team",
    "/team",
    "M12 9a3 3 0 1 0 0-6 3 3 0 1 0 0 6ZM5 21a3 3 0 1 0 0-6 3 3 0 1 0 0 6Zm14 0a3 3 0 1 0 0-6 3 3 0 1 0 0 6ZM6 15l4-6m4 0 4 6M8 18h8",
  ],
  [
    "Find an error",
    "/fit 4 2 6 17 32",
    "M16 16l5 5M18 10A8 8 0 1 1 2 10a8 8 0 1 1 16 0M10 6v5m0 2v1",
  ],
] as const;
const commands = [
  "/fit ",
  "/demo",
  "/team",
  "/probe ",
  "/check ",
  "/help",
  "/clear",
];
function Plot({ data }: { data: NonNullable<ReturnType<typeof solve>> }) {
  const { values, predict, mismatch, format } = data;
  const [hover, setHover] = useState<number | null>(null);
  const end = values.length - (mismatch >= 0 ? 1 : 0);
  const curve = Array.from({ length: end * 12 + 1 }, (_, i) => predict(i / 12));
  const high = Math.max(...values, ...curve),
    low = Math.min(...values, ...curve);
  const x = (i: number) => 12 + (i / end) * 234,
    y = (v: number) =>
      high === low ? 61 : 104 - ((v - low) / (high - low)) * 85;
  const path = (start: number, last: number) =>
    curve
      .slice(start * 12, last * 12 + 1)
      .map((v, i) => (i ? "L" : "M") + x(start + i / 12) + "," + y(v))
      .join(" ");
  const index = hover ?? (mismatch >= 0 ? mismatch : end);
  const points = mismatch >= 0 ? values : [...values, predict(end)];
  return (
    <div className="plot">
      <svg
        viewBox="0 0 260 122"
        role="img"
        aria-label={
          "Data and fitted curve. " +
          points.map((v, i) => "x " + i + " value " + format(v)).join(", ")
        }
      >
        {[20, 48, 76, 104].map((v) => (
          <path
            key={v}
            d={"M10 " + v + "h238"}
            stroke="#ffffff26"
            strokeDasharray="2 3"
          />
        ))}
        <path
          d={path(0, values.length - 1)}
          className="drawCurve"
          pathLength={1}
          stroke="#dedede"
          strokeWidth="1.6"
          fill="none"
        />
        {mismatch < 0 && (
          <path
            className="forecast"
            d={path(end - 1, end)}
            stroke="var(--signal)"
            strokeDasharray="4 4"
            fill="none"
            strokeWidth="1.5"
          />
        )}
        {points.map((v, i) => (
          <g
            key={i}
            onPointerEnter={() => setHover(i)}
            onPointerLeave={() => setHover(null)}
          >
            <circle
              cx={x(i)}
              cy={y(v)}
              r={i === index ? 5 : 3.5}
              stroke={i === mismatch ? "var(--signal)" : "#101010"}
              strokeWidth={i === mismatch ? 2.4 : 1.4}
              fill={
                i === mismatch
                  ? "#101010"
                  : i === values.length
                    ? "var(--signal)"
                    : "#fff"
              }
            />
            <circle cx={x(i)} cy={y(v)} r={10} fill="transparent" />
          </g>
        ))}
      </svg>
      <span>
        x = {index} &nbsp; y = {format(points[index])}
      </span>
    </div>
  );
}

function exampleTitle(command: string) {
  const { op, args } = parse(command);
  if (command === examples[3][1]) return "Which value breaks the pattern?";
  if (op === "fit" && solve(args))
    return "What comes after " + args.join(", ") + "?";
  if (op === "team" && args.length === 0)
    return "Is n² > n for every positive integer?";
  if (op === "probe") return "Which rule fits the readings?";
  return command;
}

function Result({
  full,
  command,
  execute,
}: {
  full: boolean;
  command: string;
  execute: (cmd: string) => void;
}) {
  const { op, args } = parse(command);
  const data =
    op === "fit" || op === "demo" ? solve(op === "demo" ? sample : args) : null;
  if (data) {
    const { values, mismatch, predict, rule, format } = data;
    const rejected = mismatch >= 0;
    return (
      <>
        <div className={"analysis" + (rejected ? " reject" : "")}>
          <div>
            <span className="smallLabel">
              {rejected
                ? "Mismatch at x = " + mismatch
                : "Predicted next value"}
            </span>
            <b>
              {rejected
                ? format(values[mismatch]) + " ≠ " + format(predict(mismatch))
                : format(predict(values.length))}
            </b>
            <p>y = {rule}</p>
          </div>
          <Plot data={data} />
        </div>
        <details
          onToggle={(e) => {
            if (e.currentTarget.open)
              e.currentTarget.scrollIntoView({ block: "nearest" });
          }}
        >
          <summary>
            {rejected
              ? "Candidate rejected"
              : values.length === 3
                ? "No unseen checks"
                : values.length === 4
                  ? "1 check passed"
                  : values.length - 3 + " checks passed"}
          </summary>
          <div>
            <code>{command}</code>
            <br />
            The first three points define a quadratic. Each later point tests
            it.
          </div>
          {values.slice(3).map((v, i) => (
            <div key={i}>
              x = {i + 3} · expected {format(predict(i + 3))} · observed{" "}
              {format(v)}
            </div>
          ))}
        </details>
      </>
    );
  }
  if (op === "team" && !args.length)
    return (
      <div className="teamRun">
        <div className="smallLabel">
          Recorded session · qwen2.5-coder:14b · 91.3s
        </div>
        <p>
          {full && "Is n² > n for every positive integer? "}No. At n = 1, both
          sides equal 1.
        </p>
        {replay.map(([id, role, tokens, time]) => (
          <div key={id} className="agent">
            <b>{id}</b>
            {role}
            <i style={{ width: (tokens / 807) * 100 + "%" }} />
            {tokens} tok<span>{time}s</span>
          </div>
        ))}
        <button
          className="inlineRun verify"
          onClick={() => execute("/check 1")}
        >
          Check n = 1 →
        </button>
        <details
          onToggle={(e) => {
            if (e.currentTarget.open)
              e.currentTarget.scrollIntoView({ block: "nearest" });
          }}
        >
          <summary>5 tasks · 2,730 tokens · $0.00 API</summary>Both reviewers
          challenged the proposals. One overlooked “positive” in the question.
          The final answer identified n = 1 as a counterexample.
        </details>
      </div>
    );
  return (
    <div className="response">
      {op === "probe" && (
        <>Both 3x and 3|x| fit the values at x = 0…5.{"\n\n"}</>
      )}
      {run(command)}
      {op === "probe" && (
        <div>
          {[-2, 0, 2].map((n) => (
            <button
              key={n}
              className="inlineRun"
              onClick={() => execute("/probe " + n)}
            >
              Try x = {n}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function Demo() {
  return <Terminal />;
}
export function Terminal({ full = false }: { full?: boolean }) {
  const [history, setHistory] = useState<string[]>([]);
  const serial = useRef(0);
  const [entries, setEntries] = useState<{ id: number; command: string }[]>(
    full ? [] : [{ id: 0, command: examples[0][1] }],
  );
  const [position, setPosition] = useState(0);
  const [value, setValue] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const consoleArea = useRef<HTMLDivElement>(null);
  const suggestions = /^\/\w*$/.test(value)
    ? commands.filter((cmd) => cmd.startsWith(value) && cmd !== value)
    : [];
  useEffect(() => {
    const area = consoleArea.current!;
    area.scrollTop =
      area.lastElementChild instanceof HTMLElement
        ? area.lastElementChild.offsetTop
        : 0;
  }, [entries]);
  useEffect(() => {
    if (full) input.current?.focus();
  }, [full]);
  function execute(line: string) {
    const command = normalize(line);
    if (!command) return;
    setHistory((h) => [command, ...h].slice(0, 100));
    const entry = { id: ++serial.current, command };
    setEntries((items) =>
      /^\/?clear$/i.test(command) ? [] : [...items, entry].slice(-60),
    );
    setPosition(0);
    setValue("");
    if (matchMedia("(pointer:fine)").matches)
      input.current?.focus({ preventScroll: true });
  }
  return (
    <div className={"labStage" + (full ? " expanded" : "")}>
      {!full && <Field experiment={entries.at(-1)?.id ?? 0} />}
      <section className="labWindow" aria-label="Interactive research terminal">
        <div className="labBar">
          <div className="lights" aria-hidden>
            <i />
            <i />
            <i />
          </div>
          <span>
            eql <em>/</em>{" "}
            {parse(entries.at(-1)?.command || "").op === "team"
              ? "agent replay"
              : "browser lab"}
          </span>
          <div className="tools">
            <Copy
              label="Copy last command"
              text={entries.at(-1)?.command || "/help"}
            />
            <Link
              href={full ? "/" : "/try"}
              title={full ? "Home" : "Open full lab"}
              aria-label={full ? "Home" : "Open full lab"}
            >
              <svg
                width="16"
                height="16"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.3"
              >
                <path
                  d={
                    full
                      ? "M2 6h4V2M14 10h-4v4M6 6 2 2m8 8 4 4"
                      : "M9 3h4v4M8.7 7.3 13 3M7 13H3V9m0 4 4.3-4.3"
                  }
                />
              </svg>
            </Link>
          </div>
        </div>
        <div
          className="transcript"
          ref={consoleArea}
          role="log"
          aria-label="Experiment output"
        >
          {!entries.length && (
            <div className="labWelcome">
              <b>= &nbsp; eql</b>
              <p>Try an example or enter your own measurements.</p>
              {examples.map(([label, cmd]) => (
                <button key={cmd} onClick={() => execute(cmd)}>
                  {cmd} <span>{label}</span>
                </button>
              ))}
            </div>
          )}
          {entries.map(({ command, id }) => (
            <div className="entryBlock" key={id}>
              <div className="asked">
                <span>›</span> {full ? command : exampleTitle(command)}
              </div>
              <Result full={full} command={command} execute={execute} />
            </div>
          ))}
        </div>
        <form
          className="labInput"
          onSubmit={(e) => {
            e.preventDefault();
            execute(value);
          }}
        >
          {suggestions.length > 0 && (
            <div className="suggestions">
              {suggestions.map((cmd) => (
                <button
                  type="button"
                  key={cmd}
                  onClick={() => {
                    setValue(cmd);
                    input.current?.focus();
                  }}
                >
                  {cmd}
                </button>
              ))}
            </div>
          )}
          <span>›</span>
          <input
            value={value}
            ref={input}
            aria-label="Terminal command"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder={
              full ? "Type / for commands" : "Enter numbers or type /"
            }
            maxLength={240}
            onChange={(e) => {
              setValue(e.target.value);
              setPosition(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                setValue("");
                input.current?.blur();
              }
              if (e.key === "Tab" && !e.shiftKey && suggestions.length === 1) {
                e.preventDefault();
                setValue(suggestions[0]);
              }
              if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
              e.preventDefault();
              const index = Math.max(
                0,
                Math.min(
                  history.length,
                  position + (e.key === "ArrowUp" ? 1 : -1),
                ),
              );
              setValue(history[index - 1] || "");
              setPosition(index);
            }}
          />
          <button disabled={!value.trim()} aria-label="Run command">
            ↵
          </button>
        </form>
        {full && (
          <div className="labStatus">
            <i /> Browser preview <span>·</span> Local calculations{" "}
            <button onClick={() => execute("/help")}>/help</button>
          </div>
        )}
      </section>
      {!full && (
        <div className="prompts" role="group" aria-label="Run an example">
          {examples.map(([label, cmd, path]) => (
            <button
              key={cmd}
              className="prompt"
              aria-pressed={entries.at(-1)?.command === cmd}
              onClick={() => execute(cmd)}
            >
              <svg
                width="17"
                height="17"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden
              >
                <path d={path} />
              </svg>
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
