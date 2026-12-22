import { test } from "node:test";
import assert from "node:assert/strict";
import { buildCap, check } from "../lib/cap-set.ts";

test("the cap-set display reproduces the CLI's seed 1 certificate", () => {
  assert.deepEqual(check(buildCap(false)), { triples: 56, lines: [] });
  const points = buildCap(true);
  assert.deepEqual(points, [4, 5, 7, 8, 9, 12, 16, 17, 21]);
  assert.deepEqual(check(points), { triples: 84, lines: [] });
  assert.deepEqual(check([...points, 13]), {
    triples: 120,
    lines: [
      [5, 21, 13],
      [9, 17, 13],
    ],
  });
});
