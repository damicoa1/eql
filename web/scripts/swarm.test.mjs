import { test } from "node:test";
import assert from "node:assert/strict";
import { swarmCommand } from "../lib/swarm.ts";
test("swarm preview and run commands separate flags and shell-quote the question", () => {
  assert.equal(
    swarmCommand("  Are we\nthere?  ", 5, true),
    "eql investigate --swarm adaptive --agents 5 --plan -- 'Are we there?'",
  );
  assert.equal(
    swarmCommand("--help isn't $HOME", 3, false),
    "eql investigate --swarm adaptive --agents 3 --usage -- '--help isn'\\''t $HOME'",
  );
  for (const value of ["", "   ", "a".repeat(361), "abc\u202ed", "\u0000"])
    assert.equal(swarmCommand(value, 2, true), "");
  assert.equal(swarmCommand("hello", 42, false), "");
});
