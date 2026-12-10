// Task lists: the paging footer and which labels a one-line task omits.

import { test } from "node:test";
import assert from "node:assert/strict";
import { loadThings } from "./helpers/load-things.mjs";
import { fakeThings } from "./helpers/fake-things.mjs";

function inboxOf(count) {
  const todos = [];
  for (let i = 1; i <= count; i++) todos.push({ id: "T" + i, name: "task " + i });
  return fakeThings({ todos });
}

function lastLine(text) {
  const lines = text.split("\n");
  return lines[lines.length - 1];
}

for (const [label, count, args, footer] of [
  ["a page", 5, ["--offset", "1", "--limit", "2"], "_Showing 2–3 of 5 tasks_"],
  ["an empty list", 0, [], "_Showing 0 of 0 tasks_"],
  ["an offset past the end", 5, ["--offset", "5"], "_Showing 0 of 5 tasks_"],
]) {
  test(`footer for ${label}`, () => {
    const { stdout } = loadThings(inboxOf(count)).run("inbox", ...args);
    assert.equal(lastLine(stdout), footer);
  });
}

const PROJECT_AND_AREA = {
  projects: [{ id: "P1", name: "Proj" }],
  areas: ["Area"],
  todos: [
    { id: "T1", name: "in project", project: "Proj", area: "Area" },
    { id: "T2", name: "in area", area: "Area" },
  ],
};

test("a project list leaves out Project: on each line", () => {
  const { stdout } = loadThings(fakeThings(PROJECT_AND_AREA)).run(
    "project",
    "Proj",
  );
  assert.match(stdout, /^- in project \[ID: T1\]$/m);
});

test("an area list leaves out Area: but keeps Project:", () => {
  const { stdout } = loadThings(fakeThings(PROJECT_AND_AREA)).run(
    "area",
    "Area",
  );
  assert.match(stdout, /^- in project \(Project: Proj\) \[ID: T1\]$/m);
  assert.match(stdout, /^- in area \[ID: T2\]$/m);
});
