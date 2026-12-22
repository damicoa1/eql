// The first and winning point priorities from eql evolve cap-set --dimension 3 --seed 1.
// Coordinates are ternary digits, so the index is also the CLI's dictionary order.
export const grid = Array.from({ length: 27 }, (_, i) => [
  Math.floor(i / 9),
  Math.floor(i / 3) % 3,
  i % 3,
]);

export function check(points: number[]) {
  const lines: number[][] = [];
  let triples = 0;
  for (const [i, a] of points.entries()) {
    for (let j = i + 1; j < points.length; j++) {
      for (let k = j + 1; k < points.length; k++) {
        triples++;
        const b = points[j],
          c = points[k];
        if (grid[a].every((v, d) => (v + grid[b][d] + grid[c][d]) % 3 === 0))
          lines.push([a, b, c]);
      }
    }
  }
  return { triples, lines };
}

export function buildCap(evolved: boolean) {
  const priority = (i: number) => {
    const [x, y, z] = grid[i];
    return evolved ? (y - x) * z : 0;
  };
  const order = grid.map((_, i) => i).sort((a, b) => priority(b) - priority(a));
  const selected: number[] = [];
  for (const point of order) {
    if (!check([...selected, point]).lines.length) selected.push(point);
  }
  return selected.sort((a, b) => a - b);
}
