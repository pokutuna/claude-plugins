// An in-memory stand-in for the parts of Things 3 that things.js uses:
// the JXA object model and the AppleScript commands it sends through
// doShellScript. Every change to Things is appended to `writes`.

// IDs of the built-in lists, as Things 3.25 lists them.
const INBOX = "TMInboxListSource";
const TODAY = "TMTodayListSource";
const ANYTIME = "TMNextListSource";
const TRASH = "TMTrashListSource";
const LIST_IDS = [
  INBOX,
  TODAY,
  "tomorrow",
  ANYTIME,
  "TMCalendarListSource",
  "TMSomedayListSource",
  "later-projects",
  "TMLogbookListSource",
  TRASH,
];

// errAENoSuchObject, what Things throws for a specifier that matches nothing.
const ERR_NO_SUCH_OBJECT = -1728;

// projects: [{ id, name }]; areas, tags: names; todos: partial to-do records
// (`list` is a built-in list ID). listIds: the built-in lists that exist.
// failOn(write) returns true to make that write fail.
// failLookup(where, id) returns true to make a lookup by ID fail with an error
// other than "no such object"; where is "todo", "project", or "trash".
export function fakeThings({
  projects = [],
  areas = [],
  tags = [],
  todos = [],
  failOn = () => false,
  failLookup = () => false,
  listIds = LIST_IDS,
} = {}) {
  const world = {
    todos: todos.map((t) => ({
      name: "",
      notes: "",
      status: "open",
      tagNames: "",
      when: null,
      due: null,
      project: null,
      area: null,
      list: INBOX,
      trashed: false,
      ...t,
    })),
    writes: [],
  };

  function write(op, id, value, apply) {
    const w = { op, id, value };
    if (failOn(w)) throw new Error("simulated failure");
    world.writes.push(w);
    apply();
  }

  function missing() {
    return {
      id() {
        const e = new Error("Can't get object.");
        e.errorNumber = ERR_NO_SUCH_OBJECT;
        throw e;
      },
    };
  }

  // A lookup by ID, which fails as failLookup asks.
  function lookup(where, id, find) {
    if (failLookup(where, id)) {
      return {
        id() {
          const e = new Error("AppleEvent timed out.");
          e.errorNumber = -1712;
          throw e;
        },
      };
    }
    return find();
  }

  function todoSpec(rec) {
    const spec = {
      id: () => rec.id,
      status: () => rec.status,
      activationDate: () => rec.when,
      project() {
        if (!rec.project) throw new Error("no project");
        return { name: () => rec.project };
      },
      area() {
        if (!rec.area) throw new Error("no area");
        return { name: () => rec.area };
      },
    };
    // JXA style: t.name() reads, t.name = v writes.
    for (const [key, field] of [
      ["name", "name"],
      ["notes", "notes"],
      ["tagNames", "tagNames"],
      ["dueDate", "due"],
    ]) {
      Object.defineProperty(spec, key, {
        get: () => () => rec[field],
        set: (v) =>
          write(key, rec.id, v, () => {
            rec[field] = v;
          }),
      });
    }
    return spec;
  }

  function todoCollection(filter, where) {
    const items = () => world.todos.filter(filter);
    const column = (field) => () => items().map((t) => t[field]);
    return {
      id: column("id"),
      name: column("name"),
      status: column("status"),
      notes: column("notes"),
      tagNames: column("tagNames"),
      activationDate: column("when"),
      dueDate: column("due"),
      project: { name: column("project") },
      area: { name: column("area") },
      byId(id) {
        return lookup(where, id, () => {
          const rec = items().find((t) => t.id === id);
          return rec ? todoSpec(rec) : missing();
        });
      },
    };
  }

  // Things matches names exactly, ignoring case.
  function named(names, extra) {
    return {
      name: () => names.slice(),
      whose: ({ name }) => ({
        name: () => names.filter((n) => n.toLowerCase() === name.toLowerCase()),
      }),
      ...extra,
    };
  }

  const lists = {
    id: () => listIds.slice(),
    byId(listId) {
      if (listIds.indexOf(listId) < 0) {
        return { ...missing(), toDos: { byId: () => missing() } };
      }
      return {
        id: () => listId,
        toDos: todoCollection(
          (t) =>
            listId === TRASH ? t.trashed : !t.trashed && t.list === listId,
          listId === TRASH ? "trash" : "list",
        ),
      };
    },
  };

  const visible = todoCollection((t) => !t.trashed);
  const app = {
    version: () => "3.25",
    lists,
    toDos: {
      ...visible,
      // Like Things, byId also finds to-dos in the Trash and projects.
      byId(id) {
        return lookup("todo", id, () => {
          const rec = world.todos.find((t) => t.id === id);
          if (rec) return todoSpec(rec);
          const project = projects.find((p) => p.id === id);
          return project ? { id: () => project.id } : missing();
        });
      },
    },
    projects: named(
      projects.map((p) => p.name),
      {
        byId(id) {
          return lookup("project", id, () => {
            const project = projects.find((p) => p.id === id);
            return project ? { id: () => project.id } : missing();
          });
        },
        byName: (name) => ({
          toDos: todoCollection((t) => !t.trashed && t.project === name),
        }),
      },
    ),
    areas: named(areas, {
      byName: (name) => ({
        toDos: todoCollection((t) => !t.trashed && t.area === name),
      }),
    }),
    tags: named(tags),
    make({ withProperties: p }) {
      const rec = {
        id: "NEW" + (world.todos.length + 1),
        name: p.name || "",
        notes: p.notes || "",
        status: "open",
        tagNames: p.tagNames || "",
        when: null,
        due: p.dueDate || null,
        project: null,
        area: null,
        list: INBOX,
        trashed: false,
      };
      write("make", rec.id, p, () => world.todos.push(rec));
      return todoSpec(rec);
    },
    schedule(todo, { for: date }) {
      const rec = world.todos.find((t) => t.id === todo.id());
      write("schedule", rec.id, date, () => {
        rec.when = date;
        rec.list = "tomorrow";
      });
    },
  };

  // AppleScript sent as: osascript -e 'tell application "Things3" to ...'
  const COMMANDS = [
    [
      /^set project of \(to do id "(.+?)"\) to project "(.+)"$/,
      "project",
      (rec, v) => {
        rec.project = v;
      },
    ],
    [
      /^move \(to do id "(.+?)"\) to area "(.+)"$/,
      "area",
      (rec, v) => {
        rec.area = v;
        rec.project = null;
      },
    ],
    [
      /^move \(to do id "(.+?)"\) to list id "(.+)"$/,
      "list",
      (rec, v) => {
        rec.list = v;
        if (v === INBOX) rec.project = rec.area = null;
        if (v === TODAY) rec.when = new Date();
        if (v === ANYTIME) rec.when = null;
      },
    ],
    [
      /^delete due date of \(to do id "(.+?)"\)()$/,
      "delete due date",
      (rec) => {
        rec.due = null;
      },
    ],
    [
      /^set status of \(to do id "(.+?)"\) to (\w+)$/,
      "status",
      (rec, v) => {
        rec.status = v;
      },
    ],
    [
      /^delete \(to do id "(.+?)"\)()$/,
      "delete",
      (rec) => {
        rec.trashed = true;
      },
    ],
  ];

  function shell(cmd) {
    const m = /^osascript -e 'tell application "Things3" to (.*)'$/s.exec(cmd);
    if (!m) throw new Error("unexpected shell command: " + cmd);
    for (const [pattern, op, apply] of COMMANDS) {
      const c = pattern.exec(m[1]);
      if (!c) continue;
      const rec = world.todos.find((t) => t.id === c[1]);
      write(op, c[1], c[2], () => apply(rec, c[2]));
      return "";
    }
    throw new Error("unexpected AppleScript: " + m[1]);
  }

  return { app, shell, world };
}

// The operations written to Things, in order.
export function writtenOps(fake) {
  return fake.world.writes.map((w) => w.op);
}
