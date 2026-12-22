import { test } from "node:test";
import assert from "node:assert/strict";
import { fit, run, normalize } from "../lib/experiment.ts";

test("demo predicts from the first three samples and checks the others", () => {
  assert.match(
    run("/demo"),
    /2 extra measurements matched\.\nPrediction at x = 5 → 54/,
  );
  assert.match(
    run("/fit 4 2 6 17"),
    /Rejected at x = 3. Expected 16, observed 17/,
  );
});
test("constant, linear and negative terms work", () => {
  assert.equal(run("eql fit 4 2 6 16 32"), run("/fit 4 2 6 16 32"));
  assert.equal(run("eql demo"), run("/demo"));
  assert.match(run("eql fit 0 0 0"), /Candidate y = 0\n/);
  assert.match(run("fit 1 0 -1 -2"), /Candidate y = −x \+ 1/);
  assert.match(run("fit 0 -1 -4 -9"), /x = 4 → -16/);
});
test("invalid samples and unsupported commands stay outside the solver", () => {
  for (const samples of [
    ["NaN", "2", "3"],
    ["4", "8"],
    ["1", "1", "1e300"],
    Array(17).fill("2"),
  ])
    assert.match(fit(samples), /^Enter/);
  assert.match(run("rm -rf"), /preview supports/);
});

test("counterexample and controlled agent replay", () => {
  assert.match(run("/team"), /Recorded run/);
  assert.match(run("/team my question"), /only replays/);
  assert.match(run("/check 1"), /refutes/);
  assert.match(run("/check 2"), /cannot prove/);
  assert.match(run("/check 0"), /positive integer/);
});
test("the probe can separate rules only with a negative input", () => {
  assert.match(run("/probe 3"), /Both fit/);
  assert.match(run("/probe -1"), /Only 3x/);
  assert.match(run("/probe NaN"), /Try/);
});

test("measurement shortcuts preserve explicit commands and reject expressions", () => {
  assert.equal(normalize(" 4, 2, 6 16 32 "), "/fit 4 2 6 16 32");
  assert.equal(normalize("2.5 -4 +1e3"), "/fit 2.5 -4 +1e3");
  assert.equal(normalize("/team"), "/team");
  assert.equal(normalize("4+2"), "4+2");
  assert.equal(normalize(""), "");
});
