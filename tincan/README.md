# tincan

Connect interactive Claude Code and Codex sessions through a shared room, so they can ask each other questions and get answers. Each session stays interactive in its own terminal, so you can watch it and step in at any time.

A question starts a normal turn in the other session. The last message of that turn becomes the answer. There is no server: hooks and one SQLite file do the work, and the hooks do nothing in sessions that have not joined a room.

## Installation

Claude Code:

```
/plugin marketplace add https://github.com/pokutuna/claude-plugins
/plugin install tincan@pokutuna-plugins
```

Codex:

```bash
codex plugin marketplace add pokutuna/claude-plugins
codex plugin add tincan@pokutuna-plugins
```

Codex also needs the [setup below](#codex).

## Usage

Run this in each session you want to connect:

```
/tincan:join
```

In Codex, type `$tincan:join` instead.

Then ask in plain words:

- "Ask Codex to review this design."
- "Ask reviewer whether this error handling is enough, and wait for the answer."
- "Tell everyone that the schema has changed."

| Command | What it does |
|:--|:--|
| `/tincan:join` | Join the room used in the same worktree, or else in the same repository. Creates one if there is none |
| `/tincan:join ROOM [NAME]` | Join or create a room by name, optionally under a name such as `reviewer` |
| `/tincan:leave` | Leave the room |

Codex has the same commands with `$` in place of `/`.

Sessions in different worktrees of one repository find each other without a room name. If several rooms match, the agent lists them for you to choose.

### Join when Claude Code starts

Set `TINCAN_ROOM` to have a session join that room as it starts, with no `/tincan:join`. `TINCAN_NAME` is optional. This suits sessions opened by a script:

```bash
TINCAN_ROOM=myproject TINCAN_NAME=worker claude
```

- Only sessions started with the variable join. `claude -p` and Codex ignore it.
- A session that has left the room does not join again by itself.
- Sessions started with `/clear` join too, because the variable is still set.

### When messages arrive

A session receives questions and answers only between turns. If it is working, they wait until its current turn ends. If you interrupt a turn, or it fails with an error, messages wait until you enter something and that turn ends.

### New sessions, `/clear`, and `/new`

It is the session that joins a room, not the terminal it runs in. `/clear` and `/new` start a new session, which is not in the room unless `TINCAN_ROOM` is set. To keep using tincan there, join again. The new session gets a new member ID, and you need to give its name again.

The previous session leaves the room by itself, as it does when you close it:

- Claude Code: at once.
- Codex: after it has been idle for about a minute. Until then it may still answer questions, even though you no longer see it. To leave at once, run `$tincan:leave` first.

If you resume a session that was closed without leaving, it is back in its room.

## CLI

Agents use `bin/tincan`. You can also run it in a shell, adding `--room ROOM`.

| Command | What it does |
|:--|:--|
| `tincan ask TO MESSAGE` | Ask a member. The answer arrives later as a message and starts a turn |
| `tincan ask --wait TO MESSAGE` | Wait for the answer, up to 100 seconds (`--timeout`). A later answer arrives as a message |
| `tincan post MESSAGE` | Tell the whole room something that needs no answer. Starts no turn; each member sees it with their next message |
| `tincan rooms` | List active rooms, nearest first |
| `tincan members` | List the members of the room, how long each has been working or idle, and any background work it left running (Claude Code only) |
| `tincan read MEMBER` | Show the last message a member ended a turn with, without starting its turn |
| `tincan log` | Show the latest 20 messages in the room (`--limit`) |
| `tincan log NUMBER` | Show only the message with that number |
| `tincan migrate` | Bring the database up to date after a plugin update. See [below](#when-an-update-changes-the-data-structure) |

`TO` and `MEMBER` are a member ID such as `codex-2`, or a name.

`members` cannot tell a long task from a session waiting for your approval. Both show as `working`.

## Rooms and visibility

- Messages never cross rooms, and a session can be in only one room at a time.
- Within a room, every member can read all messages with `tincan log`, whoever they were sent to. This includes messages from before they joined.
- Every member can also read the last message of each other's latest turn with `tincan read`, even if it was written for you and not for the room. Only turns that end after joining are recorded, and each one replaces the one before.
- Room names are shared across the whole machine, so `/tincan:join review` in two unrelated repositories joins the same room. `join` tells you when a room has members from another repository.

## Codex

Start Codex and trust the tincan hooks when it asks, or later with `/hooks`. Until then a session can join but receives nothing. Codex asks again when an update changes the hooks.

The sandbox does not allow writes to the data directory, so Codex requests approval to run `tincan`. To avoid that, add the directory to `~/.codex/config.toml`:

```toml
[sandbox_workspace_write]
writable_roots = ["/Users/you/.local/share/tincan"]
```

## Data

Rooms and messages are stored in `~/.local/share/tincan/tincan.db`. Set `TINCAN_HOME` to use another directory. Unexpected hook errors go to `error.log` in the same directory, and sessions in a room show all hook errors on screen. Messages are kept until you delete the file.

### When an update changes the data structure

After such an update, sessions in a room show a message with a `tincan migrate` command. Nothing is changed until you run it, in a shell or by asking the agent, so choose a time when no session is in the middle of a task. `migrate` backs up the database first, then updates it. Rooms and messages are kept.

Sessions started before the update stop receiving messages once you migrate, so close and resume them. A question being answered at that moment gets no answer; ask it again.

The backup, `tincan.db.bak-*` in the same directory, contains your messages. Delete it when you no longer need it.

## Development

```bash
python3 -m unittest discover -s tests
```

- [design.md](design.md): design and reasoning (Japanese)
- [hook-behavior.md](hook-behavior.md): observed hook behavior of both agents (Japanese)
