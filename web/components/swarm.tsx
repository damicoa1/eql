"use client";
import { useState } from "react";
import Link from "next/link";
import { Copy } from "./actions";
import { CaseFigure } from "./case-figure";
import { swarmCommand } from "@/lib/swarm";

const studies = [
  {
    domain: "Game engines",
    title: "Why does my game slow down so fast?",
    story:
      "We wrote a Rust loop that checks every pair of objects for collisions. Double the crowd from 500 to 1,000 and the work nearly quadruples.",
    evidence:
      "eql learned the pattern from ten scenes and predicted the number of checks in four bigger ones. Try changing the crowd size.",
    command: "eql explore pairs.csv --output checks",
    file: "pairs.csv",
    question:
      "My Rust game engine checks every pair of objects for collisions. How could I cut the work without missing a hit? Design a benchmark.",
  },
  {
    domain: "Chip manufacturing",
    title: "Which wafers deserve a second look?",
    story:
      "Imagine you make chips. Two wafers have a lot more failed tests than usual. Would you have caught them before the next batch?",
    evidence:
      "We gave eql 36 simulated inspection records. It used the first 24 to learn what’s typical and flagged wafers 26 and 27 in the remaining 12. Select a wafer to inspect it.",
    command: "eql explore wafers.csv --output failed_tests",
    file: "wafers.csv",
    question:
      "Two wafers out of twelve had unusually high test failures. How can I tell a manufacturing defect from a problem with the test equipment?",
  },
  {
    domain: "Physics",
    title: "Could you rediscover gravity from four readings?",
    story:
      "We put eql in a simulation and hid the rule that moves an object. It chose where to measure, then worked out that doubling the distance cuts the pull to a quarter.",
    evidence:
      "We checked the rule on five new tests, including two paths through space. It passed all five. Move the planet to see the relationship.",
    command: "eql lab run --physics gravity --seed 23",
    question:
      "A simulated object feels a quarter of the pull at twice the distance. What new measurement could rule out an inverse square law?",
  },
];
function CodeLine({ text, label }: { text: string; label: string }) {
  return (
    <div className="copyLine">
      <code>{text}</code>
      <Copy key={text} text={text} label={label} />
    </div>
  );
}

export function Swarm({ counts }: { counts: number[] }) {
  const [selected, pick] = useState(0);
  const [questions, edit] = useState(studies.map((s) => s.question));
  const [plan, preview] = useState(true);
  const [limit, restrict] = useState(5);
  const current = studies[selected];
  const command = swarmCommand(questions[selected], limit, plan);
  return (
    <>
      <section
        className="casebook"
        id="features"
        aria-labelledby="case-heading"
      >
        <h2 id="case-heading">What could you figure out?</h2>
        <div className="caseNav" role="group" aria-label="Choose an experiment">
          {studies.map((item, i) => (
            <button
              key={item.domain}
              aria-pressed={selected === i}
              onClick={() => pick(i)}
            >
              {item.domain}
            </button>
          ))}
        </div>
        <div className="caseBody" key={current.domain}>
          <div className="caseCopy">
            <h3>{current.title}</h3>
            <p>{current.story}</p>
            <p>{current.evidence}</p>
            <CodeLine text={current.command} label="Copy experiment command" />
            <div className="downloads">
              {current.file ? (
                <a href={"/examples/" + current.file} download>
                  Download {current.file} ↓
                </a>
              ) : (
                <Link href="/docs/lab">Explore the physics lab →</Link>
              )}
              {selected === 0 && (
                <a href="/examples/pairs.rs" download>
                  Rust source ↓
                </a>
              )}
            </div>
          </div>
          <CaseFigure index={selected} counts={counts} />
        </div>
      </section>
      <section id="swarm" aria-labelledby="swarm-heading">
        <div className="swarmPitch">
          <h2 id="swarm-heading">Build a swarm.</h2>
          <p>
            Start with two AI researchers. Each gets a reviewer. If someone
            spots a problem, eql can bring in another specialist. A final agent
            weighs the arguments and suggests the next test.
          </p>
          <p>
            They run on your machine. You can{" "}
            <Link href="/docs/usage">see every assignment</Link>, how long it
            took, and how many tokens it used.
          </p>
          <Link href="/examples#features" className="replayLink">
            See a five-agent example →
          </Link>
        </div>
        <div className="builder">
          <div className="builderTop">
            <label htmlFor="question">Your question</label>
            <select
              value={selected}
              onChange={(e) => pick(Number(e.target.value))}
              aria-label="Choose a starting question"
            >
              {studies.map((s, i) => (
                <option key={s.domain} value={i}>
                  {s.domain}
                </option>
              ))}
            </select>
          </div>
          <textarea
            id="question"
            maxLength={360}
            value={questions[selected]}
            rows={4}
            placeholder="What would you like to investigate?"
            onChange={(e) =>
              edit(
                questions.map((q, i) => (i === selected ? e.target.value : q)),
              )
            }
          />
          <div className="roster">
            <label htmlFor="max-researchers">
              Up to{" "}
              <select
                id="max-researchers"
                value={limit}
                onChange={(e) => restrict(Number(e.target.value))}
              >
                {[2, 3, 5, 8].map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>{" "}
              researchers
            </label>
            <div aria-hidden className="people">
              {Array.from({ length: limit }, (_, i) => (
                <svg
                  key={i}
                  width="24"
                  height="26"
                  viewBox="0 0 24 26"
                  stroke="currentColor"
                  fill="none"
                  strokeWidth="1.4"
                >
                  <circle cx="12" cy="8" r="4" />
                  <path d="M4 22v-1a8 6 0 0 1 16 0v1z" />
                </svg>
              ))}
            </div>
          </div>
          <div
            role="group"
            className="commandMode"
            aria-label="Select CLI action"
          >
            <button onClick={() => preview(true)} aria-pressed={plan}>
              Preview team
            </button>
            <button onClick={() => preview(false)} aria-pressed={!plan}>
              Run research
            </button>
          </div>
          {command ? (
            <CodeLine text={command} label="Copy swarm command" />
          ) : (
            <p role="status">
              Enter a plain-text question to build your command.
            </p>
          )}
          <p>
            Copy this into your terminal with{" "}
            <Link href="/docs/installation">eql</Link> and a{" "}
            <Link href="/docs/models">local model</Link> installed.{" "}
            {plan
              ? "Preview lists the team without generating answers."
              : "This starts the agents and saves a notebook on your machine."}
          </p>
        </div>
      </section>
    </>
  );
}
