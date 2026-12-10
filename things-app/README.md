# things-app

Read and update tasks in [Things 3](https://culturedcode.com/things/) via JXA (JavaScript for Automation).

## Requirements

- macOS with Things 3 installed

## Features

- List tasks from Today, Inbox, projects, and areas, with each task's project/area and whether it has notes
- Search tasks by text in their name and notes, by tag, or both
- List tags with their parent/child structure
- View task details (status, due date, tags, notes, whether it is in the Trash, etc.)
- Create new tasks with notes, schedule, due dates, existing tags, and project/area assignment
- Update tasks (title, notes, schedule, due date, tags, project, area, Inbox)
- Complete, cancel, reopen, and delete tasks
- Check arguments before contacting Things, and IDs and project/area/tag names before writing; if a write fails partway, report what was and was not applied

## Commands

| Command | Description |
|---------|-------------|
| `today` | Show today's tasks |
| `inbox` | Show inbox tasks |
| `projects` | List all projects and areas |
| `project <name>` | Show tasks in a project |
| `area <name>` | Show tasks in an area |
| `search [<query>] [--tag <name>]` | Search tasks by name/notes text and/or tag |
| `tags` | List tags with their parent/child structure |
| `detail <id>` | Show task details |
| `create <title>` | Create a new task |
| `update <id>` | Update task properties |
| `complete <id>` | Mark as done |
| `cancel <id>` | Mark as canceled |
| `reopen <id>` | Reopen completed/canceled task |
| `delete <id>` | Move to Trash |

List commands and `search` support `--include-done`, `--offset N`, and `--limit N`.

`create` supports `--notes`, `--tags`, `--when`, `--due`, and one of `--project` / `--area`.

`update` supports `--name`, `--notes`, `--tags` (or `--add-tags` / `--remove-tags`), `--when`, `--due`, and one of `--project` / `--area` / `--inbox`.

`--when` takes `today`, `anytime`, or `YYYY-MM-DD`; `--due` takes `YYYY-MM-DD` (`--due ""` removes the due date). To-dos are given by ID; projects, areas, and tags by name (case-insensitive, must exist).

## Installation

```
/plugin install things-app@pokutuna-plugins
```

## Development

Run the tests from the repository root with `node --test 'things-app/tests/*.test.mjs'` (Node 24, no dependencies).
The tests never touch Things: they load `things.js` with stand-ins for the JXA globals and run commands against an in-memory fake of Things.
