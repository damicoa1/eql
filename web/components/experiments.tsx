"use client";

import { useState } from "react";
import { replay } from "@/lib/experiment";
import sample from "@/public/examples/noisy-lab.json";

const assignments = [
  "Look for a general argument that explains what happens when you square n.",
  "Look for a single positive integer that breaks the rule.",
  "Check the first argument for missing cases or shaky assumptions.",
  "Make sure the suggested counterexample fits the question.",
  "No. Square 1 and you get 1 right back. That’s enough to settle it.",
];

export function Agents() {
  const [active, select] = useState(4);
  const [, role, tokens, time] = replay[active];
  return (
    <div className="agentExperiment">
      <div
        className="nodes"
        role="group"
        aria-label="Explore the recorded agent team"
      >
        <svg viewBox="0 0 300 100" preserveAspectRatio="none" aria-hidden>
          {[25, 75].map((y, i) => (
            <path
              key={i}
              d={`M33 ${y} H142 C205 ${y} 192 50 267 50`}
              className={active === 4 || active % 2 === i ? "route" : ""}
            />
          ))}
        </svg>
        {replay.map(([id, role], i) => (
          <button
            key={id}
            aria-pressed={active === i}
            aria-label={id + " " + role}
            onClick={() => select(i)}
          >
            {id}
          </button>
        ))}
      </div>
      <div aria-live="polite" className="agentDetail">
        <div>
          <b>{role}</b>
          <span>
            {tokens} tokens · {time}s
          </span>
        </div>
        <p>{assignments[active]}</p>
      </div>
      <small>Recorded · qwen2.5-coder:14b · 91.3s</small>
    </div>
  );
}

const works = [
  [
    "The ternary Goldbach conjecture is true",
    "1312.7748v2",
    "2013",
    "Helfgott proved it. Here’s the paper to cite.",
  ],
  [
    "The ternary Goldbach problem",
    "1404.2224v2",
    "2014",
    "A later account by the same author. Easy to mistake for the original.",
  ],
];
export function Papers() {
  const [active, select] = useState(0);
  const [title, id, year, note] = works[active];
  return (
    <div className="paperExperiment">
      <div className="deck" aria-live="polite">
        <a key={id} href={"https://arxiv.org/abs/" + id}>
          <small>
            arXiv · {year} <span aria-hidden>↗</span>
          </small>
          <b>{title}</b>
          <span>H. A. Helfgott</span>
        </a>
      </div>
      <div
        className="switcher"
        role="group"
        aria-label="Compare the two papers"
      >
        {["Original proof", "Later overview"].map((name, i) => (
          <button
            key={name}
            aria-pressed={active === i}
            onClick={() => select(i)}
          >
            {name}
          </button>
        ))}
      </div>
      <p aria-live="polite">{note}</p>
    </div>
  );
}

// Frozen by the CLI using six readings from noisy-lab.json at tolerance 0.05.
const predict = (x: number) => 0.9975463306 + 0.5000963677 * x * x;
const px = (x: number) => 20 + (x + 4) * 49;
const py = (y: number) => 146 - y * 11.6;
const curve = Array.from({ length: 86 }, (_, i) => {
  const x = i / 10 - 4;
  return [px(x), py(predict(x))].join(",");
}).join(" ");

export function Measurements() {
  const [active, select] = useState(3);
  const [x, y] = sample.test[active];
  const expected = predict(x);
  const error = Math.abs(y - expected);
  return (
    <div className="measurementExperiment">
      <div className="measurementPlot">
        <svg aria-hidden viewBox="0 0 456 155">
          {[0, 3, 6, 9].map((v) => (
            <path
              key={v}
              d={`M4 ${py(v)} H452`}
              stroke="#ffffff28"
              strokeDasharray="2 4"
            />
          ))}
          <polyline
            points={curve}
            fill="none"
            stroke="#ddd"
            strokeWidth="1.6"
          />
          <path
            d={`M${px(x)} ${py(y)} V146`}
            stroke="var(--signal)"
            strokeDasharray="4 3"
          />
          {[0, 1, 2, 5, 6, 3].map((i) => (
            <circle
              key={i}
              cx={px(sample.train[i][0])}
              cy={py(sample.train[i][1])}
              r="3.6"
              fill="#fff"
              stroke="#111"
            />
          ))}
        </svg>
        {sample.test.map(([v, reading], i) => (
          <button
            key={v}
            style={{
              left: (px(v) / 456) * 100 + "%",
              top: (py(reading) / 155) * 100 + "%",
            }}
            aria-label={"Test reading at x = " + v}
            aria-pressed={active === i}
            onClick={() => select(i)}
          />
        ))}
      </div>
      <dl aria-live="polite">
        {[
          ["Input", x],
          ["Predicted", expected.toFixed(4)],
          ["Measured", y],
          ["Error", error.toFixed(4)],
        ].map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <small>
        All four predictions were within 0.05.{" "}
        <a href="/examples/noisy-lab.json" download>
          Get the data ↓
        </a>
      </small>
    </div>
  );
}
