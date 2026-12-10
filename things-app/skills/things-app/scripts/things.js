#!/usr/bin/env osascript -l JavaScript

// Things 3 JXA bridge — read & update tasks as Markdown

ObjC.import("Foundation");
ObjC.import("stdlib");

// ---------------------------------------------------------------------------
// Things connection (resolved lazily, so argument errors never touch Things)
// ---------------------------------------------------------------------------

// Prefer the app name (respects wherever the user installed it); fall back to
// the default bundle path when name resolution is unavailable (e.g. sandbox).
const APP_PATH = "/Applications/Things3.app";

// Built-in lists, by their IDs (their names depend on the language, their
// order on the Things version).
const LIST_INBOX = "TMInboxListSource";
const LIST_TODAY = "TMTodayListSource";
const LIST_ANYTIME = "TMNextListSource";
const LIST_TRASH = "TMTrashListSource";

let _things = null;
function things() {
  if (!_things) {
    try {
      const byName = Application("Things3");
      byName.version(); // force resolution
      _things = { app: byName, spec: "Things3" };
    } catch (e) {
      _things = { app: Application(APP_PATH), spec: APP_PATH };
    }
  }
  return _things;
}

function thingsApp() {
  return things().app;
}

function builtinList(listId) {
  return thingsApp().lists.byId(listId);
}

// Today ID set, fetched once per run
let _todayIdSet = null;
function todayIdSet() {
  if (!_todayIdSet) {
    _todayIdSet = {};
    const ids = builtinList(LIST_TODAY).toDos.id();
    for (let i = 0; i < ids.length; i++) _todayIdSet[ids[i]] = true;
  }
  return _todayIdSet;
}

// ---------------------------------------------------------------------------
// Errors (the only way errors are made) and output
// ---------------------------------------------------------------------------

// usageFor: a command name to append that command's usage, "*" for the full
// usage, or undefined for the message alone.
function cliError(message, usageFor) {
  const e = new Error(message);
  e.usageFor = usageFor;
  return e;
}

function errorText(e) {
  if (e.usageFor === "*") return e.message + "\n\n" + usage();
  const def = e.usageFor ? lookup(COMMANDS, e.usageFor) : undefined;
  if (def) {
    return (
      e.message +
      "\n\n" +
      commandUsage(e.usageFor, def, "Usage: things.js ") +
      "\nRun things.js --help for all commands."
    );
  }
  return e.message;
}

function writeStderr(text) {
  const s = $.NSString.alloc.initWithUTF8String(text);
  $.NSFileHandle.fileHandleWithStandardError.writeData(
    s.dataUsingEncoding($.NSUTF8StringEncoding),
  );
}

// ---------------------------------------------------------------------------
// AppleScript helper — JXA move/status/delete don't work directly
// ---------------------------------------------------------------------------
function runAS(script) {
  const sh = Application.currentApplication();
  sh.includeStandardAdditions = true;
  // Inside shell single quotes, ' is written as '\'' (close, escaped ', reopen).
  return sh.doShellScript(
    "osascript -e '" + script.replace(/'/g, "'\\''") + "'",
  );
}

function thingsAS(body) {
  return runAS('tell application "' + escapeAS(things().spec) + '" to ' + body);
}

function escapeAS(s) {
  return s.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
}

function todoRef(taskId) {
  return '(to do id "' + escapeAS(taskId) + '")';
}

// ---------------------------------------------------------------------------
// Serialize
// ---------------------------------------------------------------------------

function formatDate(d) {
  var y = d.getFullYear();
  var m = ("0" + (d.getMonth() + 1)).slice(-2);
  var day = ("0" + d.getDate()).slice(-2);
  return y + "-" + m + "-" + day;
}

// Single to-do, one Apple Event per property. Used by `detail` only.
function serializeTask(t) {
  let whenDate = "";
  try {
    const w = t.activationDate();
    if (w) whenDate = formatDate(w);
  } catch (e) {}

  let dueDate = "";
  try {
    const d = t.dueDate();
    if (d) dueDate = formatDate(d);
  } catch (e) {}

  let projName = "";
  try {
    projName = t.project().name();
  } catch (e) {}

  let areaName = "";
  try {
    areaName = t.area().name();
  } catch (e) {}

  return {
    id: t.id(),
    name: t.name(),
    status: t.status(),
    notes: t.notes() || "",
    whenDate: whenDate,
    dueDate: dueDate,
    tagNames: t.tagNames() || "",
    projectName: projName,
    areaName: areaName,
    isToday: !!todayIdSet()[t.id()],
  };
}

// Every to-do in an element-array specifier (e.g. app.lists.byId(id).toDos).
// Calling a property on the specifier returns the values for all elements in a
// single Apple Event, so the number of events does not grow with the list.
// project/area names come back as null for to-dos that have none.
// Each column is a separate event, so the IDs are read again at the end: if
// the list was reordered in between, rows would carry another to-do's values.
function fetchTodos(spec) {
  const ids = spec.id();
  const cols = {
    name: spec.name(),
    status: spec.status(),
    notes: spec.notes(),
    tagNames: spec.tagNames(),
    whenDate: spec.activationDate(),
    dueDate: spec.dueDate(),
    projectName: spec.project.name(),
    areaName: spec.area.name(),
  };
  const idsAfter = spec.id();
  let consistent = idsAfter.length === ids.length;
  for (const k in cols) {
    if (cols[k].length !== ids.length) consistent = false;
  }
  for (let i = 0; consistent && i < ids.length; i++) {
    if (idsAfter[i] !== ids[i]) consistent = false;
  }
  if (!consistent) {
    throw cliError(
      "The list changed while it was being read. Run the command again.",
    );
  }
  const today = todayIdSet();
  const tasks = [];
  for (let i = 0; i < ids.length; i++) {
    tasks.push({
      id: ids[i],
      name: cols.name[i] || "",
      status: cols.status[i],
      notes: cols.notes[i] || "",
      whenDate: cols.whenDate[i] ? formatDate(cols.whenDate[i]) : "",
      dueDate: cols.dueDate[i] ? formatDate(cols.dueDate[i]) : "",
      tagNames: cols.tagNames[i] || "",
      projectName: cols.projectName[i] || "",
      areaName: cols.areaName[i] || "",
      isToday: !!today[ids[i]],
    });
  }
  return tasks;
}

// ---------------------------------------------------------------------------
// Markdown formatters
// ---------------------------------------------------------------------------

function displayName(t) {
  if (t.name) return t.name;
  if (t.notes) {
    var first = t.notes.split("\n")[0];
    return "(note) " + (first.length > 20 ? first.slice(0, 20) + "..." : first);
  }
  return "(untitled)";
}

function formatTags(tagNames) {
  if (!tagNames) return "";
  return tagNames
    .split(", ")
    .map(function (t) {
      return "#" + t;
    })
    .join(", ");
}

// omit: "project" or "area" drops that label (every line in the list shares it)
function taskOneline(t, omit) {
  const parts = [];
  if (t.isToday) parts.push("Today");
  if (t.whenDate) parts.push("When: " + t.whenDate);
  if (t.dueDate) parts.push("Due: " + t.dueDate);
  if (t.status === "completed") parts.push("done");
  else if (t.status === "canceled") parts.push("canceled");
  if (t.projectName) {
    if (omit !== "project") parts.push("Project: " + t.projectName);
  } else if (t.areaName) {
    if (omit !== "area") parts.push("Area: " + t.areaName);
  }
  // A title-less task already shows its notes as the name
  if (t.name && t.notes) parts.push("has notes");

  let line = "- " + displayName(t);
  if (parts.length) line += " (" + parts.join(", ") + ")";
  const tags = formatTags(t.tagNames);
  if (tags) line += " " + tags;
  line += " [ID: " + t.id + "]";
  return line;
}

function taskDetail(t, inTrash) {
  const lines = [displayName(t), ""];
  lines.push("ID: " + t.id);
  lines.push("Status: " + t.status);
  if (inTrash) lines.push("In Trash: Yes");
  lines.push("Today: " + (t.isToday ? "Yes" : "No"));
  if (t.whenDate) lines.push("When: " + t.whenDate);
  if (t.dueDate) lines.push("Due: " + t.dueDate);
  if (t.tagNames) lines.push("Tags: " + formatTags(t.tagNames));
  if (t.projectName) lines.push("Project: " + t.projectName);
  if (t.areaName) lines.push("Area: " + t.areaName);
  if (t.notes) {
    lines.push("");
    lines.push("Notes:");
    lines.push(t.notes);
  }
  return lines.join("\n");
}

function formatTaskList(title, tasks, total, offset, omit) {
  const lines = ["# " + title, ""];
  if (tasks.length === 0) {
    lines.push("_(no tasks)_");
  } else {
    for (const t of tasks) lines.push(taskOneline(t, omit));
  }
  lines.push("");
  if (tasks.length === 0) {
    lines.push("_Showing 0 of " + total + " tasks_");
  } else {
    lines.push(
      "_Showing " +
        (offset + 1) +
        "–" +
        (offset + tasks.length) +
        " of " +
        total +
        " tasks_",
    );
  }
  return lines.join("\n");
}

// Name of a to-do for command results
function resultName(name) {
  return name || "(untitled)";
}

// ---------------------------------------------------------------------------
// Name and ID resolution (runs before anything is written to Things)
// ---------------------------------------------------------------------------

// kind: "project" | "area" | "tag". Things matches names exactly, ignoring
// case. Returns the name as Things spells it.
function resolveName(kind, name) {
  const app = thingsApp();
  const collection =
    kind === "project" ? app.projects : kind === "area" ? app.areas : app.tags;
  const found = collection.whose({ name: name }).name();
  if (found.length === 0) throw cliError("No " + kind + " named: " + name);
  if (found.length > 1) {
    throw cliError(
      found.length +
        " " +
        kind +
        "s are named: " +
        name +
        ". A " +
        kind +
        " whose name is shared cannot be specified by name.",
    );
  }
  return found[0];
}

// Canonical names for a list of tag names, without duplicates.
function resolveTags(names) {
  const out = [];
  for (const n of names) {
    const canonical = resolveName("tag", n);
    if (out.indexOf(canonical) < 0) out.push(canonical);
  }
  return out;
}

// errAENoSuchObject: the Apple Event error for a specifier that matches nothing.
const ERR_NO_SUCH_OBJECT = -1728;

// False only when Things says the object does not exist; any other failure
// (e.g. a timeout) is thrown, so a check that could not run never passes.
function exists(spec) {
  try {
    spec.id();
    return true;
  } catch (e) {
    if (e.errorNumber === ERR_NO_SUCH_OBJECT) return false;
    throw e;
  }
}

// Every command that takes a to-do ID goes through here.
function requireTodo(taskId, forWrite) {
  const app = thingsApp();
  const todo = app.toDos.byId(taskId);
  if (!exists(todo)) throw cliError("No to-do found with ID: " + taskId);
  // app.toDos.byId also resolves project IDs
  if (exists(app.projects.byId(taskId))) {
    throw cliError(
      "ID " +
        taskId +
        " is a project, not a to-do. Projects are referred to by name (e.g. `project <name>`).",
    );
  }
  // Without the Trash list, every to-do would look like it is not in the Trash.
  if (app.lists.id().indexOf(LIST_TRASH) < 0) {
    throw cliError(
      "Things has no list with ID " +
        LIST_TRASH +
        ". This version of Things is not supported by things.js.",
    );
  }
  const inTrash = exists(builtinList(LIST_TRASH).toDos.byId(taskId));
  if (forWrite && inTrash) {
    throw cliError("To-do " + taskId + " is in the Trash.");
  }
  return { todo: todo, inTrash: inTrash };
}

// ---------------------------------------------------------------------------
// Writes: a list of [label, fn] run in order, stopping at the first failure
// ---------------------------------------------------------------------------

function runSteps(steps) {
  const applied = [];
  for (let i = 0; i < steps.length; i++) {
    try {
      steps[i][1]();
    } catch (e) {
      return {
        applied: applied,
        failed: steps[i][0] + " (" + e.message + ")",
        pending: steps.slice(i + 1).map(function (s) {
          return s[0];
        }),
      };
    }
    applied.push(steps[i][0]);
  }
  return { applied: applied, failed: null, pending: [] };
}

// The report of a write that stopped partway, shared by create and update:
// " (applied: a, b), but failed at: X (reason). Not applied: Y."
function failureReport(result) {
  let text =
    " (applied: " +
    (result.applied.length ? result.applied.join(", ") : "none") +
    "), but failed at: " +
    result.failed +
    ".";
  if (result.pending.length) {
    text += " Not applied: " + result.pending.join(", ") + ".";
  }
  return text;
}

// Destination (project / area / inbox), then when. Shared by create and update.
function placementSteps(todo, taskId, target, when) {
  const steps = [];
  if (target.project) {
    steps.push([
      "project → " + target.project,
      function () {
        thingsAS(
          "set project of " +
            todoRef(taskId) +
            ' to project "' +
            escapeAS(target.project) +
            '"',
        );
      },
    ]);
  } else if (target.area) {
    steps.push([
      "area → " + target.area,
      function () {
        thingsAS(
          "move " +
            todoRef(taskId) +
            ' to area "' +
            escapeAS(target.area) +
            '"',
        );
      },
    ]);
  } else if (target.inbox) {
    steps.push(["inbox", moveToListFn(taskId, LIST_INBOX)]);
  }
  if (when) {
    const label = "when → " + when.text;
    if (when.kind === "today") {
      steps.push([label, moveToListFn(taskId, LIST_TODAY)]);
    } else if (when.kind === "anytime") {
      steps.push([label, moveToListFn(taskId, LIST_ANYTIME)]);
    } else {
      steps.push([
        label,
        function () {
          thingsApp().schedule(todo, { for: when.date });
        },
      ]);
    }
  }
  return steps;
}

function moveToListFn(taskId, listId) {
  return function () {
    thingsAS(
      "move " + todoRef(taskId) + ' to list id "' + escapeAS(listId) + '"',
    );
  };
}

// ---------------------------------------------------------------------------
// CLI definition: options and commands (the single source for parsing,
// validation, and usage)
// ---------------------------------------------------------------------------

// Real calendar date in YYYY-MM-DD, as a local Date; undefined otherwise.
function parseDate(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!m) return undefined;
  const y = parseInt(m[1], 10);
  const mo = parseInt(m[2], 10) - 1;
  const d = parseInt(m[3], 10);
  const date = new Date(y, mo, d);
  if (
    date.getFullYear() !== y ||
    date.getMonth() !== mo ||
    date.getDate() !== d
  ) {
    return undefined;
  }
  return date;
}

// Comma-separated names; every item must be non-blank.
function parseNameList(value) {
  const items = value.split(",").map(function (s) {
    return s.replace(/^\s+|\s+$/g, "");
  });
  for (const item of items) if (!item) return undefined;
  return items;
}

// Options. `value: true` takes a value; `parse` returns undefined when the
// value is invalid, described by `expected`. Only `allowEmpty` options accept a
// blank value.
const OPTIONS = {
  "--include-done": { key: "includeDone" },
  "--offset": {
    key: "offset",
    value: true,
    expected: "an integer, 0 or more",
    parse: function (v) {
      return /^\d+$/.test(v) ? parseInt(v, 10) : undefined;
    },
  },
  "--limit": {
    key: "limit",
    value: true,
    expected: "an integer, 1 or more",
    parse: function (v) {
      return /^\d+$/.test(v) && parseInt(v, 10) >= 1
        ? parseInt(v, 10)
        : undefined;
    },
  },
  "--tag": { key: "tag", value: true },
  "--name": { key: "name", value: true },
  "--notes": { key: "notes", value: true, allowEmpty: true },
  "--tags": {
    key: "tags",
    value: true,
    allowEmpty: true,
    expected: "comma-separated tag names",
    parse: function (v) {
      return /^\s*$/.test(v) ? [] : parseNameList(v);
    },
  },
  "--add-tags": {
    key: "addTags",
    value: true,
    expected: "comma-separated tag names",
    parse: parseNameList,
  },
  "--remove-tags": {
    key: "removeTags",
    value: true,
    expected: "comma-separated tag names",
    parse: parseNameList,
  },
  "--when": {
    key: "when",
    value: true,
    expected: "today, anytime, or YYYY-MM-DD",
    parse: function (v) {
      if (v === "today" || v === "anytime") return { kind: v, text: v };
      const date = parseDate(v);
      return date ? { kind: "date", text: v, date: date } : undefined;
    },
  },
  "--due": {
    key: "due",
    value: true,
    allowEmpty: true,
    expected: 'YYYY-MM-DD, or "" to remove the due date',
    parse: function (v) {
      if (isBlank(v)) return { text: "none", date: null };
      const date = parseDate(v);
      return date ? { text: v, date: date } : undefined;
    },
  },
  "--project": { key: "project", value: true },
  "--area": { key: "area", value: true },
  "--inbox": { key: "inbox" },
};

// Options that cannot appear together (checked when 2+ of a group are given).
const CONFLICTS = [
  ["--project", "--area", "--inbox"],
  ["--tags", "--add-tags"],
  ["--tags", "--remove-tags"],
  ["--inbox", "--when"],
];

const PAGING = ["--include-done", "--offset", "--limit"];
const PAGING_USAGE = "[--include-done] [--offset N] [--limit N]";

// Per command: positional arguments, options, usage lines (continuation lines
// are aligned under the first argument), an optional extra check that returns
// an error message, and the function that runs it.
const COMMANDS = {
  today: {
    args: [],
    options: PAGING,
    usage: [PAGING_USAGE],
    run: function (p, o) {
      return cmdList("Today", builtinList(LIST_TODAY).toDos, null, o);
    },
  },
  inbox: {
    args: [],
    options: PAGING,
    usage: [PAGING_USAGE],
    run: function (p, o) {
      return cmdList("Inbox", builtinList(LIST_INBOX).toDos, null, o);
    },
  },
  project: {
    args: [{ name: "name" }],
    options: PAGING,
    usage: ["<name> " + PAGING_USAGE],
    run: function (p, o) {
      const name = resolveName("project", p[0]);
      return cmdList(
        "Project: " + name,
        thingsApp().projects.byName(name).toDos,
        "project",
        o,
      );
    },
  },
  area: {
    args: [{ name: "name" }],
    options: PAGING,
    usage: ["<name> " + PAGING_USAGE],
    run: function (p, o) {
      const name = resolveName("area", p[0]);
      return cmdList(
        "Area: " + name,
        thingsApp().areas.byName(name).toDos,
        "area",
        o,
      );
    },
  },
  search: {
    args: [{ name: "query", optional: true }],
    options: ["--tag"].concat(PAGING),
    usage: [
      "[<query>] [--tag <name>] " + PAGING_USAGE,
      "(query: case-insensitive match on name and notes; needs <query>, --tag, or both)",
    ],
    check: function (p, o) {
      if (p[0] === undefined && o.tag === undefined) {
        return "'search' needs a <query>, --tag <name>, or both";
      }
      return null;
    },
    run: function (p, o) {
      return cmdSearch(p[0], o);
    },
  },
  detail: {
    args: [{ name: "id" }],
    options: [],
    usage: ["<id>"],
    run: function (p) {
      return cmdDetail(p[0]);
    },
  },
  projects: {
    args: [],
    options: [],
    usage: ["(list projects and areas)"],
    run: function () {
      return cmdProjects();
    },
  },
  tags: {
    args: [],
    options: [],
    usage: ["(list tags with their parent/child structure)"],
    run: function () {
      return cmdTags();
    },
  },
  create: {
    args: [{ name: "title" }],
    options: ["--notes", "--tags", "--when", "--due", "--project", "--area"],
    usage: [
      '<title> [--notes T] [--tags "a, b"] [--when W] [--due D]',
      "[--project P | --area A]",
    ],
    run: function (p, o) {
      return cmdCreate(p[0], o);
    },
  },
  update: {
    args: [{ name: "id" }],
    options: [
      "--name",
      "--notes",
      "--tags",
      "--add-tags",
      "--remove-tags",
      "--when",
      "--due",
      "--project",
      "--area",
      "--inbox",
    ],
    usage: [
      '<id> [--name T] [--notes T] [--tags "a, b" | --add-tags "a, b" --remove-tags "c"]',
      "[--when W] [--due D] [--project P | --area A | --inbox]",
    ],
    check: function (p, o, given) {
      return given.length === 0
        ? "'update' needs at least one option to change"
        : null;
    },
    run: function (p, o) {
      return cmdUpdate(p[0], o);
    },
  },
  complete: statusCommand("completed"),
  cancel: statusCommand("canceled"),
  reopen: statusCommand("open"),
  delete: {
    args: [{ name: "id" }],
    options: [],
    usage: ["<id>"],
    run: function (p) {
      return cmdDelete(p[0]);
    },
  },
};

function statusCommand(status) {
  return {
    args: [{ name: "id" }],
    options: [],
    usage: ["<id>"],
    run: function (p) {
      return cmdSetStatus(p[0], status);
    },
  };
}

// Table lookup by own key only, so "constructor" or "toString" is not a hit.
function lookup(table, key) {
  return Object.prototype.hasOwnProperty.call(table, key)
    ? table[key]
    : undefined;
}

function isHelp(arg) {
  return arg === "--help" || arg === "-h";
}

// Empty means blank: "" or whitespace only.
function isBlank(value) {
  return /^\s*$/.test(value);
}

function joinNames(names) {
  if (names.length <= 2) return names.join(" and ");
  return names.slice(0, -1).join(", ") + ", and " + names[names.length - 1];
}

// Parses and validates argv without touching Things.
function parseArgs(argv) {
  const cmd = argv[0] === undefined ? "help" : argv[0];
  const sep = argv.indexOf("--");
  const beforeSep = sep < 0 ? argv : argv.slice(0, sep);
  // Help wins over everything else and never runs the command.
  if (cmd === "help" || beforeSep.some(isHelp)) return { help: true };

  const def = lookup(COMMANDS, cmd);
  if (!def) throw cliError("Unknown command: " + cmd, "*");
  function fail(message) {
    throw cliError(message, cmd);
  }

  const opts = { includeDone: false, offset: 0, limit: 30 };
  const given = [];
  const positional = [];

  for (let i = 1; i < argv.length; i++) {
    let arg = argv[i];
    if (arg === "--") {
      positional.push.apply(positional, argv.slice(i + 1));
      break;
    }
    let inlineValue;
    const eq = arg.indexOf("=");
    if (arg.slice(0, 2) === "--" && eq > 2) {
      inlineValue = arg.slice(eq + 1);
      arg = arg.slice(0, eq);
    }
    const spec = lookup(OPTIONS, arg);
    if (!spec) {
      if (arg.charAt(0) === "-") fail("Unknown option: " + arg);
      positional.push(argv[i]);
      continue;
    }
    if (def.options.indexOf(arg) < 0) {
      fail("Option " + arg + " is not supported by '" + cmd + "'");
    }
    if (given.indexOf(arg) >= 0)
      fail("Option " + arg + " is given more than once");
    given.push(arg);

    if (!spec.value) {
      if (inlineValue !== undefined)
        fail("Option " + arg + " does not take a value");
      opts[spec.key] = true;
      continue;
    }
    let value = inlineValue;
    if (value === undefined) {
      // A separate value may start with a single "-" (e.g. a note "- item"),
      // but not with "--"; --opt=VALUE passes such a value.
      const next = argv[i + 1];
      if (next === undefined || next.slice(0, 2) === "--" || isHelp(next)) {
        fail(
          "Missing value for " +
            arg +
            " (use " +
            arg +
            "=VALUE for a value that starts with --)",
        );
      }
      value = next;
      i++;
    }
    if (isBlank(value) && !spec.allowEmpty) fail("Empty value for " + arg);
    if (spec.parse) {
      const parsed = spec.parse(value);
      if (parsed === undefined) {
        fail(
          "Invalid value for " +
            arg +
            ": " +
            value +
            " (expected " +
            spec.expected +
            ")",
        );
      }
      opts[spec.key] = parsed;
    } else {
      opts[spec.key] = value;
    }
  }

  if (positional.length > def.args.length) {
    let message =
      "Too many arguments for '" +
      cmd +
      "': " +
      positional
        .slice(def.args.length)
        .map(function (a) {
          return JSON.stringify(a);
        })
        .join(" ");
    if (cmd === "search") {
      message +=
        '. Quote a multi-word query as one argument (search "pay rent")';
    }
    fail(message);
  }
  for (let i = 0; i < def.args.length; i++) {
    const a = def.args[i];
    if (positional[i] === undefined) {
      if (!a.optional) fail("Missing <" + a.name + "> for '" + cmd + "'");
    } else if (isBlank(positional[i])) {
      fail("Empty <" + a.name + "> for '" + cmd + "'");
    }
  }

  for (const group of CONFLICTS) {
    const present = group.filter(function (o) {
      return given.indexOf(o) >= 0;
    });
    if (present.length >= 2) {
      fail(joinNames(present) + " cannot be used together");
    }
  }
  if (opts.addTags && opts.removeTags) {
    const removing = opts.removeTags.map(function (s) {
      return s.toLowerCase();
    });
    const both = opts.addTags.filter(function (s) {
      return removing.indexOf(s.toLowerCase()) >= 0;
    });
    if (both.length) {
      fail("--add-tags and --remove-tags both name: " + both.join(", "));
    }
  }
  if (def.check) {
    const message = def.check(positional, opts, given);
    if (message) fail(message);
  }
  return { cmd: cmd, def: def, positional: positional, opts: opts };
}

// ---------------------------------------------------------------------------
// Usage (built from COMMANDS)
// ---------------------------------------------------------------------------

// width: column where the arguments start (the command name is padded to it)
function commandUsage(cmd, def, prefix, width) {
  let head = prefix + cmd + " ";
  while (head.length < prefix.length + (width || 0)) head += " ";
  let pad = "";
  for (let i = 0; i < head.length; i++) pad += " ";
  return def.usage
    .map(function (line, i) {
      return (i === 0 ? head : pad) + line;
    })
    .join("\n");
}

function usage() {
  const lines = [
    "Usage: things.js <command> [options]",
    "       things.js --help | -h",
    "",
    "Commands:",
  ];
  for (const cmd in COMMANDS) {
    lines.push(commandUsage(cmd, COMMANDS[cmd], "  ", 12));
  }
  lines.push(
    "",
    "Values:",
    "  W           today (Today list) | anytime (Anytime list) | YYYY-MM-DD (scheduled date)",
    '  D           YYYY-MM-DD, or "" to remove the due date',
    "  --offset N  Skip the first N tasks (integer, 0 or more; default 0)",
    "  --limit N   Show at most N tasks (integer, 1 or more; default 30)",
    "",
    "Notes:",
    "  Each command accepts only the options listed for it, each at most once.",
    "  Projects, areas, and tags are given by name (case-insensitive) and must exist.",
    "  --opt=VALUE passes a value that starts with -- (e.g. --name=--draft).",
    '  Arguments after -- are positional (e.g. create -- "- task").',
    "  --help, -h  Show this help (works with any command; never runs it)",
  );
  return lines.join("\n");
}

// ---------------------------------------------------------------------------
// Commands
// ---------------------------------------------------------------------------

// tasks: output of fetchTodos. match: optional extra filter.
function cmdList(title, spec, omit, opts, match) {
  const matched = fetchTodos(spec).filter(function (t) {
    if (!opts.includeDone && t.status !== "open") return false;
    return match ? match(t) : true;
  });
  const page = matched.slice(opts.offset, opts.offset + opts.limit);
  return formatTaskList(title, page, matched.length, opts.offset, omit);
}

function cmdSearch(query, opts) {
  const tag = opts.tag !== undefined ? resolveName("tag", opts.tag) : null;
  const q = query !== undefined ? query.toLowerCase() : "";
  const title = [];
  if (query !== undefined) title.push(query);
  if (tag) title.push("#" + tag);
  return cmdList(
    "Search: " + title.join(" "),
    thingsApp().toDos,
    null,
    opts,
    function (t) {
      if (
        q &&
        t.name.toLowerCase().indexOf(q) < 0 &&
        t.notes.toLowerCase().indexOf(q) < 0
      ) {
        return false;
      }
      if (tag && (!t.tagNames || t.tagNames.split(", ").indexOf(tag) < 0)) {
        return false;
      }
      return true;
    },
  );
}

function cmdDetail(taskId) {
  const found = requireTodo(taskId, false);
  return taskDetail(serializeTask(found.todo), found.inTrash);
}

function cmdProjects() {
  const app = thingsApp();
  const areaNames = app.areas.name();
  const projects = app.projects;
  const projNames = projects.name();
  const projStatus = projects.status();
  const projArea = projects.area.name();
  const lines = ["# Projects & Areas", ""];

  lines.push("## Areas");
  lines.push("");
  if (areaNames.length === 0) {
    lines.push("_(none)_");
  } else {
    for (let i = 0; i < areaNames.length; i++) {
      lines.push("- " + areaNames[i]);
    }
  }

  lines.push("");
  lines.push("## Projects");
  lines.push("");
  if (projNames.length === 0) {
    lines.push("_(none)_");
  } else {
    for (let i = 0; i < projNames.length; i++) {
      let suffix = "";
      if (projStatus[i] !== "open") suffix += " (" + projStatus[i] + ")";
      if (projArea[i]) suffix += " [" + projArea[i] + "]";
      lines.push("- " + projNames[i] + suffix);
    }
  }
  return lines.join("\n");
}

function cmdTags() {
  const tags = thingsApp().tags;
  const ids = tags.id();
  const names = tags.name();
  const parents = tags.parentTag.id();
  const known = {};
  for (let i = 0; i < ids.length; i++) known[ids[i]] = true;
  const children = {};
  const roots = [];
  for (let i = 0; i < ids.length; i++) {
    const p = parents[i];
    if (p && known[p]) (children[p] = children[p] || []).push(i);
    else roots.push(i);
  }

  const lines = ["# Tags", ""];
  if (ids.length === 0) {
    lines.push("_(none)_");
    return lines.join("\n");
  }
  function walk(i, depth) {
    let indent = "";
    for (let d = 0; d < depth; d++) indent += "  ";
    lines.push(indent + "- " + names[i]);
    for (const c of children[ids[i]] || []) walk(c, depth + 1);
  }
  for (const r of roots) walk(r, 0);
  return lines.join("\n");
}

// Resolves --project / --area / --inbox to { project, area, inbox }.
function resolveTarget(opts) {
  return {
    project:
      opts.project !== undefined ? resolveName("project", opts.project) : null,
    area: opts.area !== undefined ? resolveName("area", opts.area) : null,
    inbox: !!opts.inbox,
  };
}

function cmdCreate(title, opts) {
  // Resolve every name before writing, so a bad option never leaves a
  // half-configured to-do behind.
  const target = resolveTarget(opts);
  const tags = opts.tags !== undefined ? resolveTags(opts.tags) : [];

  const props = { name: title };
  if (opts.notes) props.notes = opts.notes;
  if (tags.length) props.tagNames = tags.join(", ");
  if (opts.due && opts.due.date) props.dueDate = opts.due.date;

  // Omit `at` so the task lands at the TOP of Inbox (UI shows newest first).
  // Specifying `at: builtinList(LIST_INBOX)` appends to the bottom instead.
  // Inbox is the default destination anyway; the steps below move it.
  const app = thingsApp();
  const t = app.make({ new: "toDo", withProperties: props });
  const id = t.id();

  // Move to project/area after creation (creating directly in area causes Someday)
  const result = runSteps(placementSteps(t, id, target, opts.when));
  const head = "Created: " + title + " [ID: " + id + "]";
  if (result.failed) {
    throw cliError(
      head +
        failureReport(result) +
        " Do not run create again (it would add a duplicate); finish with `update " +
        id +
        "`.",
    );
  }
  return head;
}

function cmdUpdate(taskId, opts) {
  const t = requireTodo(taskId, true).todo;
  const target = resolveTarget(opts);
  const tags = opts.tags !== undefined ? resolveTags(opts.tags) : null;
  const addTags = opts.addTags !== undefined ? resolveTags(opts.addTags) : null;
  const removeTags =
    opts.removeTags !== undefined ? resolveTags(opts.removeTags) : null;

  const steps = [];
  if (opts.name !== undefined) {
    steps.push([
      "name",
      function () {
        t.name = opts.name;
      },
    ]);
  }
  if (opts.notes !== undefined) {
    steps.push([
      "notes",
      function () {
        t.notes = opts.notes;
      },
    ]);
  }
  if (opts.due) {
    steps.push([
      "due → " + opts.due.text,
      function () {
        // Setting the due date to missing value fails (-1700); delete works.
        if (opts.due.date) t.dueDate = opts.due.date;
        else thingsAS("delete due date of " + todoRef(taskId));
      },
    ]);
  }
  if (tags) {
    steps.push([
      "tags",
      function () {
        t.tagNames = tags.join(", ");
      },
    ]);
  }
  if (addTags) {
    steps.push([
      "tags (added)",
      function () {
        const current = t.tagNames() ? t.tagNames().split(", ") : [];
        for (const n of addTags) if (current.indexOf(n) < 0) current.push(n);
        t.tagNames = current.join(", ");
      },
    ]);
  }
  if (removeTags) {
    steps.push([
      "tags (removed)",
      function () {
        const current = t.tagNames() ? t.tagNames().split(", ") : [];
        t.tagNames = current
          .filter(function (n) {
            return removeTags.indexOf(n) < 0;
          })
          .join(", ");
      },
    ]);
  }
  const result = runSteps(
    steps.concat(placementSteps(t, taskId, target, opts.when)),
  );

  let name;
  try {
    name = t.name();
  } catch (e) {
    name = "";
  }
  const head = "Updated: " + resultName(name) + " [ID: " + taskId + "]";
  if (result.failed) {
    throw cliError(head + failureReport(result));
  }
  return head + " (" + result.applied.join(", ") + ")";
}

function cmdSetStatus(taskId, status) {
  const t = requireTodo(taskId, true).todo;
  const name = t.name();
  thingsAS("set status of " + todoRef(taskId) + " to " + status);
  const labels = {
    completed: "Completed",
    canceled: "Canceled",
    open: "Reopened",
  };
  return labels[status] + ": " + resultName(name) + " [ID: " + taskId + "]";
}

function cmdDelete(taskId) {
  const t = requireTodo(taskId, true).todo;
  const name = t.name();
  thingsAS("delete " + todoRef(taskId));
  return (
    "Deleted: " + resultName(name) + " [ID: " + taskId + "] (moved to Trash)"
  );
}

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------

function run(argv) {
  try {
    const parsed = parseArgs(argv);
    if (parsed.help) return usage();
    return parsed.def.run(parsed.positional, parsed.opts);
  } catch (e) {
    writeStderr("Error: " + errorText(e) + "\n");
    $.exit(1);
  }
}
