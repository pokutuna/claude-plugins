// Commands against a fake Things: how names and IDs are resolved, the order
// in which changes are written, and what is reported when a write fails.

import { test } from "node:test";
import assert from "node:assert/strict";
import { loadThings } from "./helpers/load-things.mjs";
import { fakeThings, writtenOps } from "./helpers/fake-things.mjs";

function world(options = {}) {
  return fakeThings({
    projects: [{ id: "P1", name: "Proj" }],
    areas: ["Area"],
    tags: ["Errand", "Home"],
    todos: [
      { id: "T1", name: "open to-do", tagNames: "Errand" },
      { id: "T9", name: "trashed to-do", trashed: true },
    ],
    ...options,
  });
}

function firstLine(text) {
  return text.split("\n")[0];
}

// --- Names ---------------------------------------------------------------

test("a project name that matches nothing is an error", () => {
  const { stderr } = loadThings(world()).run("project", "Nope");
  assert.equal(firstLine(stderr), "Error: No project named: Nope");
});

test("a name matches ignoring case and is shown as Things spells it", () => {
  const { stdout } = loadThings(world()).run("project", "PROJ");
  assert.equal(firstLine(stdout), "# Project: Proj");
});

test("a name that several items share cannot be used", () => {
  const fake = world({ tags: ["dup", "Dup"] });

  const { stderr } = loadThings(fake).run("search", "--tag", "dup");

  assert.match(firstLine(stderr), /^Error: 2 tags are named: dup\b/);
});

test("search --tag finds to-dos by the tag's name as Things spells it", () => {
  const { stdout } = loadThings(world()).run("search", "--tag", "errand");
  assert.match(stdout, /\[ID: T1\]/);
});

// --- IDs -----------------------------------------------------------------

for (const argv of [
  ["update", "P1", "--name", "x"],
  ["complete", "P1"],
  ["cancel", "P1"],
  ["reopen", "P1"],
  ["delete", "P1"],
  ["detail", "P1"],
]) {
  test(`${argv[0]} rejects a project ID`, () => {
    const fake = world();

    const { stderr } = loadThings(fake).run(...argv);

    assert.match(stderr, /^Error: ID P1 is a project, not a to-do\./);
    assert.deepEqual(writtenOps(fake), []);
  });
}

for (const argv of [
  ["update", "T9", "--name", "x"],
  ["complete", "T9"],
  ["cancel", "T9"],
  ["reopen", "T9"],
  ["delete", "T9"],
]) {
  test(`${argv[0]} refuses a to-do in the Trash`, () => {
    const fake = world();

    const { stderr } = loadThings(fake).run(...argv);

    assert.equal(stderr, "Error: To-do T9 is in the Trash.\n");
    assert.deepEqual(writtenOps(fake), []);
  });
}

for (const where of ["project", "trash"]) {
  test(`a write stops when the ${where} check cannot be read`, () => {
    const fake = world({ failLookup: (w, id) => w === where && id === "T1" });

    const { exitCode, stderr } = loadThings(fake).run("complete", "T1");

    assert.equal(exitCode, 1);
    assert.equal(stderr, "Error: AppleEvent timed out.\n");
    assert.deepEqual(writtenOps(fake), []);
  });
}

test("a write stops when Things has no Trash list", () => {
  const fake = world({
    listIds: ["TMInboxListSource", "TMTodayListSource", "TMNextListSource"],
  });

  const { exitCode, stderr } = loadThings(fake).run("complete", "T1");

  assert.equal(exitCode, 1);
  assert.match(stderr, /^Error: Things has no list with ID TMTrashListSource\./);
  assert.deepEqual(writtenOps(fake), []);
});

test("detail shows a to-do in the Trash", () => {
  const { stdout } = loadThings(world()).run("detail", "T9");
  assert.match(stdout, /\nIn Trash: Yes\n/);
});

// --- Writes --------------------------------------------------------------

for (const argv of [
  ["update", "T1", "--name", "x", "--add-tags", "Errand, Nope"],
  ["update", "T1", "--name", "x", "--project", "Nope"],
  ["create", "t", "--area", "Nope"],
  ["create", "t", "--tags", "Nope"],
]) {
  test(`nothing is written when a name is unknown: ${argv.join(" ")}`, () => {
    const fake = world();

    const { exitCode, stderr } = loadThings(fake).run(...argv);

    assert.equal(exitCode, 1);
    assert.match(stderr, /^Error: No (project|area|tag) named: Nope\n$/);
    assert.deepEqual(writtenOps(fake), []);
  });
}

test("update writes properties, then the destination, then when", () => {
  const fake = world();

  const { stdout } = loadThings(fake).run(
    "update", "T1",
    "--when", "today",
    "--area", "area",
    "--notes", "n",
    "--name", "renamed",
  );

  assert.deepEqual(writtenOps(fake), ["name", "notes", "area", "list"]);
  assert.equal(fake.world.todos[0].list, "TMTodayListSource");
  assert.equal(
    stdout,
    "Updated: renamed [ID: T1] (name, notes, area → Area, when → today)",
  );
});

test("update --due \"\" removes the due date", () => {
  const fake = world({
    todos: [{ id: "T1", name: "dated", due: new Date(2026, 11, 31) }],
  });

  const { stdout } = loadThings(fake).run("update", "T1", "--due", "");

  assert.deepEqual(writtenOps(fake), ["delete due date"]);
  assert.equal(fake.world.todos[0].due, null);
  assert.equal(stdout, "Updated: dated [ID: T1] (due → none)");
});

test("create --due \"\" makes a to-do without a due date", () => {
  const fake = world();

  loadThings(fake).run("create", "new", "--due", "");

  // Things rejects a missing value for the due date, so none is sent.
  assert.deepEqual(fake.world.writes[0].value, { name: "new" });
});

test("create makes the to-do with its properties, then moves it, then schedules it", () => {
  const fake = world();

  const { stdout } = loadThings(fake).run(
    "create", "new",
    "--when", "2026-12-24",
    "--project", "proj",
    "--tags", "errand, HOME",
  );

  assert.deepEqual(writtenOps(fake), ["make", "project", "schedule"]);
  assert.equal(fake.world.writes[0].value.tagNames, "Errand, Home");
  assert.match(stdout, /^Created: new \[ID: NEW\d+\]$/);
});

test("a failed update step reports what was applied, what failed, and what was not, then stops", () => {
  const fake = world({ failOn: (w) => w.op === "area" });

  const { exitCode, stderr } = loadThings(fake).run(
    "update", "T1",
    "--name", "renamed",
    "--notes", "n",
    "--area", "Area",
    "--when", "today",
  );

  assert.equal(exitCode, 1);
  assert.equal(
    stderr,
    "Error: Updated: renamed [ID: T1] (applied: name, notes), but failed at: " +
      "area → Area (simulated failure). Not applied: when → today.\n",
  );
  assert.deepEqual(writtenOps(fake), ["name", "notes"]);
});

test("a failed create step reports like update, gives the new ID, and says to finish with update", () => {
  const fake = world({ failOn: (w) => w.op === "schedule" });

  const { stderr } = loadThings(fake).run(
    "create", "new",
    "--project", "Proj",
    "--when", "2026-12-24",
  );

  const id = fake.world.writes[0].id;
  assert.match(
    stderr,
    new RegExp(
      `^Error: Created: new \\[ID: ${id}\\] \\(applied: project → Proj\\), ` +
        "but failed at: when → 2026-12-24 \\(simulated failure\\)\\. Do not run create again",
    ),
  );
  assert.doesNotMatch(stderr, /Not applied/);
  assert.match(stderr, new RegExp("finish with `update " + id + "`"));
  assert.deepEqual(writtenOps(fake), ["make", "project"]);
});
