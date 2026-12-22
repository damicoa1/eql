"use client";

import { useRef, useState } from "react";
import { Euler, Vector3 } from "three";
import { buildCap, check, grid } from "@/lib/cap-set";

const winner = buildCap(true);
const runs = [buildCap(false), winner, [...winner, 13]];
const edges = grid.flatMap((p, i) =>
  p.flatMap((v, d) => (v === 0 ? [[i, i + 2 * 3 ** (2 - d)]] : [])),
);

// Three's rotation, followed by a perspective projection onto a small SVG.
// Keep this usable on devices without WebGL and avoid a second GPU context.
function project(angle: number) {
  const rotation = new Euler(0.38, (angle * Math.PI) / 180, 0);
  return grid.map(([x, y, z], i) => {
    const v = new Vector3(x - 1, y - 1, z - 1).applyEuler(rotation);
    const scale = 8 / (8 - v.z);
    return { i, x: 132 + v.x * 68 * scale, y: 125 - v.y * 68 * scale, scale };
  });
}

export function CapSet() {
  const [step, setStep] = useState(1);
  const [angle, setAngle] = useState(-32);
  const drag = useRef(0);
  const points = runs[step];
  const { triples, lines } = check(points);
  const dots = project(angle);
  const invalid = lines.flat();
  return (
    <div className="capExperiment">
      <div className="cube">
        <svg
          viewBox="0 0 264 250"
          tabIndex={0}
          role="slider"
          aria-label="Rotate the grid"
          aria-valuemin={-180}
          aria-valuemax={180}
          aria-valuenow={angle}
          aria-valuetext={angle + " degrees"}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            drag.current = e.clientX - angle;
          }}
          onPointerMove={(e) => {
            if (e.currentTarget.hasPointerCapture(e.pointerId))
              setAngle(
                (((Math.round(e.clientX - drag.current) % 360) + 540) % 360) -
                  180,
              );
          }}
          onKeyDown={(e) => {
            const keys: Record<string, number> = {
              ArrowLeft: angle - 10,
              ArrowDown: angle - 10,
              ArrowRight: angle + 10,
              ArrowUp: angle + 10,
              Home: -180,
              End: 180,
            };
            if (Object.hasOwn(keys, e.key)) {
              e.preventDefault();
              setAngle(Math.max(-180, Math.min(180, keys[e.key])));
            }
          }}
        >
          <defs>
            <radialGradient id="pearl" cx=".32" cy=".25" r=".78">
              <stop stopColor="white" />
              <stop offset=".48" stopColor="#caffde" />
              <stop offset=".88" stopColor="#57b481" />
              <stop offset="1" stopColor="#a4f8cc" />
            </radialGradient>
            <radialGradient id="graphite" cx=".38" cy=".22" r=".8">
              <stop stopColor="#e6e5e2" />
              <stop offset=".78" stopColor="#434343" />
              <stop offset="1" stopColor="#999" />
            </radialGradient>
          </defs>
          {edges.map(([a, b]) => (
            <line
              key={a + "-" + b}
              x1={dots[a].x}
              y1={dots[a].y}
              x2={dots[b].x}
              y2={dots[b].y}
              stroke="#ffffff4a"
            />
          ))}
          {lines.map(([a, b]) => (
            <line
              key={a}
              x1={dots[a].x}
              y1={dots[a].y}
              x2={dots[b].x}
              y2={dots[b].y}
              stroke="var(--signal)"
              strokeWidth="2.5"
            />
          ))}
          {dots
            .slice()
            .sort((a, b) => a.scale - b.scale)
            .map(({ i, x, y, scale }) => {
              const active = points.includes(i),
                fail = invalid.includes(i);
              return (
                <circle
                  key={i}
                  className={active ? "litDot" : ""}
                  cx={x}
                  cy={y}
                  r={(active ? 8.7 : 4.2) * scale}
                  fill={
                    fail ? "#101010" : active ? "url(#pearl)" : "url(#graphite)"
                  }
                  stroke={fail ? "var(--signal)" : "none"}
                  strokeWidth="2.5"
                  style={{ color: "#83ffba77" }}
                />
              );
            })}
        </svg>
        <span>↔ Drag to rotate</span>
      </div>
      <div className="capControls">
        <div
          className="switcher"
          role="group"
          aria-label="Change the point arrangement"
        >
          {["First try", "Best run", "Add one"].map((name, i) => (
            <button
              key={name}
              aria-pressed={step === i}
              onClick={() => setStep(i)}
            >
              {name}
            </button>
          ))}
        </div>
        <div aria-live="polite">
          <strong>{points.length} points</strong>
          <span>
            {triples} triples checked · {lines.length} lines
          </span>
          <p>
            {
              [
                "The first rule fills a corner. Can a different order do better?",
                "By changing the order, eql made room for a ninth point. Try adding one more.",
                "The center point completes two lines. That rules it out.",
              ][step]
            }
          </p>
        </div>
      </div>
    </div>
  );
}
