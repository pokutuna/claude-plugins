---
name: things-app
description: Create and update private personal todos in the Things 3 app. "things" などで起動。
argument-hint: "today | inbox | search [<query>] [--tag <name>] | tags | create <title> [...] | update <id> [...] | complete <id>"
compatibility: macOS with Things 3 installed
allowed-tools: "Bash(${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js *)"
---

# Things 3

Read and update tasks in Things 3.
Requires macOS with Things 3 installed.

## Script

All commands use a single executable script. It has a shebang so **always execute it directly** — never prefix with `osascript` or `node`:

```
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js --help
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js <command> [options]
```

`--help` / `-h` prints the full command reference and never executes anything, even after a command (`create --help` is safe).

## Typical Workflows

### Inbox の仕分け
1. `inbox` でタスク一覧を取得
2. 各タスクを適切な project/area に振り分け、期日やタグを設定
3. 今日やるものは `--when today` で Today に移動

```bash
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js inbox
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js update "タスクID" --project "プロジェクト名" --when "2026-04-10" --due "2026-04-16"
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js update "タスクID" --area "エリア名" --add-tags "tag1" --when today
```

### Today のタスク処理
1. `today` で今日のタスク一覧を確認し、ユーザーに共有する
2. ユーザーと会話しながらタスクを進め、完了したら `complete` で消化
3. 今日やらないものは `--when anytime` か `--when YYYY-MM-DD` で Today から外す

```bash
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js today
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js complete "タスクID"
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js update "タスクID" --when anytime
```

### タスク作成
1. ユーザーの依頼や会話の中で出てきた TODO を `create` で登録
2. project/area/tags/when/due を適切に設定して仕分け済みの状態で作る

```bash
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js create "タスク名" --project "プロジェクト名" --when "2026-04-15" --due "2026-04-21"
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js create "タスク名" --area "エリア名" --tags "tag1, tag2" --when today
```

### タスクの検索とタグの確認
1. 既存のタスクを探すときは `search` でキーワードやタグから絞り込む
2. タグを付ける前に `tags` で既存のタグ名を確認する (存在しないタグはエラーになる)

```bash
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js search "キーワード"
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js search --tag "tag1" --include-done
${CLAUDE_PLUGIN_ROOT}/skills/things-app/scripts/things.js tags
```

## Key Behaviors

- To-dos are referred to by ID, shown in list output as `[ID: ...]`. `detail`, `update`, `complete`, `cancel`, `reopen`, and `delete` take an ID only. A project ID is rejected: projects are referred to by name.
- Projects, areas, and tags are referred to by name, the same way in every command (`project`, `area`, `search --tag`, `--project`, `--area`, `--tags`, `--add-tags`, `--remove-tags`). The name must match one existing item exactly, ignoring case. A name that matches nothing, or that several items share, is an error. Tags are never created: check names with `tags` first.
- `--when` sets when the task is scheduled: `today` moves it to the Today list, `anytime` moves it to the Anytime list, and `YYYY-MM-DD` schedules it for that date (it appears in Today on that date). `--due` takes `YYYY-MM-DD`. Only real dates are accepted (`tomorrow` and `2026-02-31` fail).
- Default destination for `create` is Inbox. `--project`, `--area`, and (in `update`) `--inbox` choose the destination; only one of them can be given. `--inbox` cannot be combined with `--when`.
- `update` changes only the options given. `--tags` replaces all tags (`--tags ""` removes them); `--add-tags` and `--remove-tags` change some tags and can be used together, but not with `--tags`. `--notes ""` clears the notes, and `--due ""` removes the due date.
- Every input either takes effect or fails with an error. Argument errors (unknown or unsupported options, an option given twice, conflicting options, missing, empty, or malformed values, missing or extra arguments) fail before Things is contacted. An unknown ID, project, area, or tag fails before anything is written. A to-do in the Trash cannot be changed.
- If a write fails partway, the message lists what was applied, what failed and why, and what was not applied. If `create` fails after the to-do was made, the message shows its ID: do not run `create` again (it would add a duplicate); finish with `update <id>`.
- Errors go to stderr as `Error: <message>` with exit status 1, and nothing is printed to stdout. Argument errors also show the command's usage.
- To pass a value that starts with `--`, write `--name=--draft`. Arguments after `--` are positional, so `create -- "- task"` creates a title starting with `-`.
- Update/status/delete commands modify actual tasks — always confirm with the user before running.
- `search [<query>] [--tag <name>]` matches the query against task names and notes (case-insensitive), and `--tag` keeps tasks that carry that tag directly. It needs a query, a tag, or both; both together must match. Lists and `search` show open tasks only unless `--include-done`. Completed to-dos that have moved to the Logbook do not appear in lists or search results, even with `--include-done`.
- `tags` lists tags, with child tags indented under their parent.
- Paging: use `--offset` and `--limit` for large lists (e.g. inbox, search).

## Output Format

### List (one-line per task)

```
# Today

- タスク名 (Today, When: 2025-01-15, Due: 2025-01-21, Project: プロジェクト名, has notes) #tag1, #tag2 [ID: abc123]

_Showing 1–30 of 45 tasks_
```

- Task name. If title is empty, shows `(note) first 20 chars...` from notes
- Parentheses: Today flag, when date, due date, done/canceled status, `Project: <name>` or `Area: <name>`, `has notes`
  - A task in a project shows only `Project:`. A task directly in an area shows `Area:`
  - `project <name>` omits `Project:` and `area <name>` omits `Area:` (every line would be the same)
  - `has notes` appears when the notes are not empty, except when the notes are already shown as the name
- Tags as `#tag`
- `[ID: ...]` for use with detail/update commands
- The heading uses the project or area name as Things spells it. When the page has no tasks, the footer reads `_Showing 0 of N tasks_`.

`search` uses the same lines under `# Search: <query> #<tag>`, always showing `Project:` / `Area:`.

### Tags

```
# Tags

- 親タグ
  - 子タグ
- タグ
```

### Detail

```
タスク名

ID: abc123
Status: open
In Trash: Yes
Today: Yes
When: 2025-01-15
Due: 2025-01-21
Tags: #tag1, #tag2
Project: プロジェクト名
Area: エリア名

Notes:
ノート内容
```

`In Trash: Yes` appears only for a to-do in the Trash.

### Write results

```
Created: タスク名 [ID: abc123]
Updated: タスク名 [ID: abc123] (name, notes, when → today)
Completed: タスク名 [ID: abc123]
Deleted: タスク名 [ID: abc123] (moved to Trash)
```

`cancel` and `reopen` print `Canceled:` and `Reopened:`. A to-do without a name shows `(untitled)`.
