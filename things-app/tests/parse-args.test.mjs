// Argument rules: every malformed command line fails before Things is
// contacted, with exit 1, nothing on stdout, and the rule's message.

import { test } from "node:test";
import assert from "node:assert/strict";
import { loadThings } from "./helpers/load-things.mjs";

const MISSING_NAME =
  "Missing value for --name (use --name=VALUE for a value that starts with --)";

// [rule, argv, message]
const ARGUMENT_ERRORS = [
  ["unknown command", ["nosuch"], "Unknown command: nosuch"],
  ["unknown option", ["create", "t", "--today"], "Unknown option: --today"],
  [
    "option the command does not take",
    ["today", "--project", "P"],
    "Option --project is not supported by 'today'",
  ],
  [
    "option given twice",
    ["create", "t", "--notes", "a", "--notes", "b"],
    "Option --notes is given more than once",
  ],
  [
    "value on a flag",
    ["update", "ID", "--inbox=yes"],
    "Option --inbox does not take a value",
  ],
  ["value missing at the end", ["update", "ID", "--name"], MISSING_NAME],
  [
    "value missing before another option",
    ["update", "ID", "--name", "--inbox"],
    MISSING_NAME,
  ],
  [
    "value missing before an --opt=VALUE",
    ["update", "ID", "--name", "--due=2026-12-24"],
    MISSING_NAME,
  ],
  [
    "value missing before an unknown --option",
    ["update", "ID", "--name", "--bogus"],
    MISSING_NAME,
  ],
  ["empty value", ["update", "ID", "--when", ""], "Empty value for --when"],
  [
    "whitespace-only value",
    ["update", "ID", "--name", " "],
    "Empty value for --name",
  ],
  [
    "--when that is not today, anytime, or a date",
    ["update", "ID", "--when", "tomorrow"],
    "Invalid value for --when: tomorrow (expected today, anytime, or YYYY-MM-DD)",
  ],
  [
    "--due that is not a real date",
    ["update", "ID", "--due", "2026-02-31"],
    'Invalid value for --due: 2026-02-31 (expected YYYY-MM-DD, or "" to remove the due date)',
  ],
  [
    "--offset below 0",
    ["today", "--offset", "-1"],
    "Invalid value for --offset: -1 (expected an integer, 0 or more)",
  ],
  [
    "--limit below 1",
    ["today", "--limit", "0"],
    "Invalid value for --limit: 0 (expected an integer, 1 or more)",
  ],
  [
    "blank item in a tag list",
    ["update", "ID", "--add-tags", "a,,b"],
    "Invalid value for --add-tags: a,,b (expected comma-separated tag names)",
  ],
  [
    "too many arguments",
    ["complete", "ID", "extra"],
    "Too many arguments for 'complete': \"extra\"",
  ],
  ["missing argument", ["create"], "Missing <title> for 'create'"],
  [
    "whitespace-only argument",
    ["create", " "],
    "Empty <title> for 'create'",
  ],
  [
    "--project with --area",
    ["create", "t", "--project", "P", "--area", "A"],
    "--project and --area cannot be used together",
  ],
  [
    "all three destinations",
    ["update", "ID", "--area", "A", "--inbox", "--project", "P"],
    "--project, --area, and --inbox cannot be used together",
  ],
  [
    "--tags with --add-tags",
    ["update", "ID", "--tags", "a", "--add-tags", "b"],
    "--tags and --add-tags cannot be used together",
  ],
  [
    "--tags with --remove-tags",
    ["update", "ID", "--tags", "a", "--remove-tags", "b"],
    "--tags and --remove-tags cannot be used together",
  ],
  [
    "--inbox with --when",
    ["update", "ID", "--inbox", "--when", "today"],
    "--inbox and --when cannot be used together",
  ],
  [
    "a tag both added and removed (any case)",
    ["update", "ID", "--add-tags", "Foo, bar", "--remove-tags", "FOO"],
    "--add-tags and --remove-tags both name: Foo",
  ],
  [
    "update without anything to change",
    ["update", "ID"],
    "'update' needs at least one option to change",
  ],
  [
    "search without a query or a tag",
    ["search", "--include-done"],
    "'search' needs a <query>, --tag <name>, or both",
  ],
];

for (const [rule, argv, message] of ARGUMENT_ERRORS) {
  test(`argument error: ${rule}`, () => {
    const things = loadThings();

    const result = things.run(...argv);

    assert.equal(result.exitCode, 1);
    assert.equal(result.stdout, "");
    assert.equal(result.stderr.split("\n")[0], "Error: " + message);
    assert.equal(things.contacted(), false);
  });
}

test("--opt=VALUE passes a value that starts with --", () => {
  const { opts } = loadThings().parseArgs([
    "update",
    "ID",
    "--name=--due=2026-12-24",
  ]);
  assert.equal(opts.name, "--due=2026-12-24");
});

test("arguments after -- are positional, even ones that look like options", () => {
  const { positional } = loadThings().parseArgs([
    "create",
    "--",
    "- task",
  ]);
  assert.deepEqual(positional, ["- task"]);
});

test("a value may start with a single dash", () => {
  const { opts } = loadThings().parseArgs([
    "create",
    "t",
    "--notes",
    "- item",
  ]);
  assert.equal(opts.notes, "- item");
});

test("--notes and --tags accept blank values (to clear them)", () => {
  const { opts } = loadThings().parseArgs([
    "update",
    "ID",
    "--notes",
    " ",
    "--tags",
    " ",
  ]);
  assert.equal(opts.notes, " ");
  assert.deepEqual(opts.tags, []);
});

for (const value of ["", " "]) {
  test(`--due ${JSON.stringify(value)} is accepted (to remove the due date)`, () => {
    const { opts } = loadThings().parseArgs(["update", "ID", "--due", value]);
    assert.equal(opts.due.date, null);
  });
}

test("tag lists are split on commas and trimmed", () => {
  const { opts } = loadThings().parseArgs([
    "update",
    "ID",
    "--add-tags",
    " a ,b",
  ]);
  assert.deepEqual(opts.addTags, ["a", "b"]);
});

for (const [value, kind] of [
  ["today", "today"],
  ["anytime", "anytime"],
  ["2026-02-28", "date"],
]) {
  test(`--when accepts ${value}`, () => {
    const { opts } = loadThings().parseArgs(["update", "ID", "--when", value]);
    assert.equal(opts.when.kind, kind);
  });
}

test("--offset 0 and --limit 1 are the smallest accepted values", () => {
  const { opts } = loadThings().parseArgs([
    "today",
    "--offset",
    "0",
    "--limit",
    "1",
  ]);
  assert.equal(opts.offset, 0);
  assert.equal(opts.limit, 1);
});

test("--help wins over argument errors and runs nothing", () => {
  const things = loadThings();

  const result = things.run("create", "--bogus", "--help");

  assert.equal(result.exitCode, 0);
  assert.match(result.stdout, /^Usage: things\.js/);
  assert.equal(things.contacted(), false);
});

test("--help after -- is an argument, not a request for help", () => {
  const parsed = loadThings().parseArgs(["create", "--", "--help"]);
  assert.deepEqual(parsed.positional, ["--help"]);
});
