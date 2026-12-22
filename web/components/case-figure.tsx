import { useState } from "react";

// An isometric sketch of a game level. The dots are illustrative scene objects.
// Draw only the links to a single object, not the full half-million pairs.
function terrain(x: number, y: number) {
  const hill =
    34 * Math.sin(x * 4.7 + 2.1 * y) * Math.cos(y * 4.1 - 1) +
    19 * Math.cos(y * 6 - 2 * x);
  return [310 + (x - y) * 145, 154 + (x + y) * 58 - hill];
}
function samples(i: number) {
  const fract = (v: number) => 2 * (v - Math.floor(v)) - 1;
  return terrain(fract(i * 0.754877666), fract(i * 0.569840296));
}
const level = Array.from({ length: 2 }, (_, d) =>
  Array.from({ length: 31 }, (_, i) =>
    Array.from({ length: 61 }, (_, j) => {
      const a = i / 15 - 1,
        b = j / 30 - 1;
      const [x, y] = d ? terrain(a, b) : terrain(b, a);
      return (j ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1);
    }).join(""),
  ),
)
  .flat()
  .join("");
const locations = Array.from({ length: 1000 }, (_, i) => samples(i + 1));
const dots = locations.map(
  ([x, y]) => "M" + x.toFixed(1) + " " + y.toFixed(1) + "h.1",
);

function Collision({ n }: { n: number }) {
  return (
    <svg viewBox="0 0 620 325" aria-hidden>
      <defs>
        <linearGradient id="ground" x2="0" y2="1">
          <stop stopColor="var(--signal)" stopOpacity=".1" />
          <stop offset=".45" stopColor="var(--signal)" stopOpacity=".45" />
          <stop offset="1" stopColor="var(--signal)" stopOpacity=".14" />
        </linearGradient>
      </defs>
      <path d={level} stroke="url(#ground)" fill="none" strokeWidth=".75" />
      <path
        d={dots.slice(0, n).join("")}
        stroke="#e2ffed"
        strokeWidth="2.7"
        strokeLinecap="round"
      />
      <g stroke="var(--signal)" fill="none" strokeWidth=".8" opacity=".57">
        {locations.slice(0, n / 16).map(([x, y], i) => (
          <path
            key={i}
            d={`M310 100 Q${(x + 310) / 2} ${Math.min(100, y) - 40} ${x} ${y}`}
          />
        ))}
      </g>
      <circle
        cx="310"
        cy="100"
        r="5"
        fill="#f0fff7"
        style={{ filter: "drop-shadow(0 0 10px var(--signal))" }}
      />
    </svg>
  );
}

function Gravity({ radius }: { radius: number }) {
  return (
    <svg viewBox="0 0 620 325" aria-hidden>
      <defs>
        <radialGradient id="sun">
          <stop stopColor="var(--signal)" stopOpacity=".86" />
          <stop offset="1" stopColor="var(--signal)" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="rock" cx=".1" cy=".4">
          <stop stopColor="#fff" />
          <stop offset=".48" stopColor="#9cb4a6" />
          <stop offset="1" stopColor="#19231d" />
        </radialGradient>
      </defs>
      <g transform="translate(310 160) rotate(-16)">
        {[1, 2, 3, 4].map((i) => (
          <ellipse
            key={i}
            rx={i * 70}
            ry={i * 30}
            fill="none"
            stroke={i === radius ? "var(--signal)" : "#ffffff33"}
            strokeDasharray={i === radius ? "0" : "3 5"}
          />
        ))}
        <circle r="120" fill="url(#sun)" />
        <circle
          r="32"
          fill="#dcffeb"
          style={{ filter: "drop-shadow(0 0 8px var(--signal))" }}
        />
        <circle
          cx={radius * 70}
          cy="0"
          r="13"
          fill="url(#rock)"
          stroke="var(--signal)"
          strokeOpacity=".5"
        />
      </g>
    </svg>
  );
}

// Each tile is one wafer, positioned by row number, with the measured count.
function Wafers({
  row,
  choose,
  counts,
}: {
  row: number;
  choose: (i: number) => void;
  counts: number[];
}) {
  return (
    <div className="waferGrid">
      {counts.map((count, i) => (
        <button
          key={i}
          aria-label={"Wafer " + (i + 1) + ", " + count + " failed tests"}
          aria-pressed={i === row}
          onClick={() => choose(i)}
          style={{
            backgroundColor: `color-mix(in srgb, var(--signal) ${count * 0.9}%, transparent)`,
          }}
        >
          {count}
        </button>
      ))}
    </div>
  );
}

export function CaseFigure({
  index,
  counts,
}: {
  index: number;
  counts: number[];
}) {
  const [count, setCount] = useState(index === 0 ? 1000 : index === 1 ? 25 : 2);
  const game = index === 0,
    wafer = index === 1;
  return (
    <div className="caseFigure">
      {game ? (
        <Collision n={count} />
      ) : wafer ? (
        <Wafers row={count} counts={counts} choose={setCount} />
      ) : (
        <Gravity radius={count} />
      )}
      <div className="plotControl">
        <label htmlFor="scene-count">
          {game
            ? count + " objects"
            : wafer
              ? "Wafer " + (count + 1)
              : "Distance ×" + count}
        </label>
        <input
          type="range"
          aria-label={
            game
              ? "Objects in the scene"
              : wafer
                ? "Wafer number"
                : "Distance multiplier"
          }
          min={game ? 100 : 1}
          max={game ? 1000 : wafer ? counts.length : 4}
          step={game ? 100 : 1}
          id="scene-count"
          value={wafer ? count + 1 : count}
          onChange={(e) => setCount(Number(e.target.value) - (wafer ? 1 : 0))}
        />
        <output htmlFor="scene-count">
          {game
            ? ((count * (count - 1)) / 2).toLocaleString("en-US") + " checks"
            : wafer
              ? counts[count] + " failed tests"
              : (count === 1 ? "Full" : "1/" + count ** 2) + " pull"}
        </output>
      </div>
    </div>
  );
}
