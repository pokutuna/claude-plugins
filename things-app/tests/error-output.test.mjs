// What follows the error message on stderr: the command's usage for argument
// errors, the full usage for an unknown command, nothing for other errors.

import { test } from "node:test";
import assert from "node:assert/strict";
import { loadThings } from "./helpers/load-things.mjs";
import { fakeThings } from "./helpers/fake-things.mjs";

test("an argument error shows that command's usage and points to --help", () => {
  const { stderr } = loadThings().run("update", "ID");

  assert.match(stderr, /\nUsage: things\.js update <id> /);
  assert.match(stderr, /\nRun things\.js --help for all commands\.\n$/);
  assert.doesNotMatch(stderr, /\bcreate <title>/);
});

test("an unknown command shows the usage of every command", () => {
  const { stderr } = loadThings().run("nosuch");

  assert.match(stderr, /\n {2}create +<title>/);
  assert.match(stderr, /\n {2}update +<id>/);
});

test("an error found in Things shows the message only", () => {
  const things = loadThings(fakeThings());

  const result = things.run("detail", "NOSUCH");

  assert.equal(result.exitCode, 1);
  assert.equal(result.stdout, "");
  assert.equal(result.stderr, "Error: No to-do found with ID: NOSUCH\n");
});
