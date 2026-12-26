"""python3 -m unittest discover -s tincan/tests"""
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

BIN = str(pathlib.Path(__file__).resolve().parent.parent / "bin" / "tincan")


# The structure of 0.1.8, before the DB recorded its version. Do not update it; migrations start from here
SCHEMA_0 = """
CREATE TABLE IF NOT EXISTS rooms (
  name TEXT PRIMARY KEY,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
  room TEXT NOT NULL,
  id TEXT NOT NULL,
  name TEXT,
  kind TEXT NOT NULL,
  session_id TEXT NOT NULL,
  joined INTEGER NOT NULL,
  state TEXT NOT NULL,
  cwd TEXT NOT NULL,
  worktree TEXT NOT NULL,
  repo TEXT,
  pid INTEGER,
  listener INTEGER,
  answering INTEGER,
  turn TEXT,
  seen INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (room, id),
  UNIQUE (room, session_id)
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  room TEXT NOT NULL,
  sender TEXT NOT NULL,
  recipient TEXT NOT NULL,
  type TEXT NOT NULL,
  body TEXT NOT NULL,
  reply_to INTEGER,
  created_at REAL NOT NULL,
  delivered_at REAL,
  waiting_until REAL NOT NULL DEFAULT 0,
  parent INTEGER
);
CREATE INDEX IF NOT EXISTS messages_recipient ON messages (room, recipient, delivered_at);
CREATE INDEX IF NOT EXISTS messages_reply ON messages (reply_to);
"""


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = pathlib.Path(os.path.realpath(self._tmp.name))
        self.procs = []
        self.addCleanup(self.stop)
        fake = self.tmp / "path"
        fake.mkdir()
        # Stands in for codex queue. Fails while the file broken exists; otherwise writes the message to queued
        (fake / "codex").write_text(f"""#!/bin/sh
cd "{self.tmp}"
if [ -e broken ]; then touch failed; exit 1; fi
printf "%s" "$5" > queued.tmp && mv queued.tmp queued
""")
        (fake / "codex").chmod(0o755)
        self.path = f"{fake}:{os.environ['PATH']}"
        self.repo = self.git_repo("proj")

    def stop(self):
        for sid in ("A", "B", "C", "D"):
            self.run_as(sid, "leave", check=False)
        for p in self.procs:
            p.wait(5)
            for f in (p.stdin, p.stdout, p.stderr):
                f and f.close()

    def git_repo(self, name):
        d = self.tmp / name
        d.mkdir()
        self.git(d, "init", "-q")
        self.git(d, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x")
        return d

    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    def env(self, sid, codex=False):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT", "CODEX_THREAD_ID", "TINCAN_ROOM", "TINCAN_NAME")}
        env.update(TINCAN_HOME=str(self.tmp / "home"), PATH=self.path)
        if sid:
            env["CODEX_THREAD_ID" if codex else "CLAUDE_CODE_SESSION_ID"] = sid
        return env

    def popen(self, sid, *args, cwd=None, codex=False):
        p = subprocess.Popen([BIN, *args], cwd=cwd or self.repo, env=self.env(sid, codex), text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.procs.append(p)
        return p

    def run_as(self, sid, *args, cwd=None, codex=False, check=True):
        r = subprocess.run([BIN, *args], cwd=cwd or self.repo, env=self.env(sid, codex), text=True, capture_output=True, timeout=30)
        if check:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def hook(self, sid, event, command="hook", **data):
        p = self.popen(None, command)
        p.stdin.write(json.dumps({"session_id": sid, "hook_event_name": event, "cwd": str(self.repo), **data}))
        p.stdin.close()
        p.stdin = None
        if command == "hook":
            self.assertEqual(p.wait(10), 0)
        return p

    def idle(self, sid, **data):
        """End the turn and start listening."""
        self.hook(sid, "Stop", **data)
        return self.hook(sid, "Stop", "listen")

    def answer(self, sid, delivered, body):
        self.hook(sid, "UserPromptSubmit", prompt=delivered)
        return self.idle(sid, last_assistant_message=body)

    def agent_that_ran_hook(self, sid, event):
        """Start a process that stands in for the agent: it runs one hook and stays alive."""
        shell = self.tmp / "path" / "codex-agent"
        shell.symlink_to("/bin/bash")
        data = json.dumps({"session_id": sid, "hook_event_name": event, "cwd": str(self.repo)})
        p = subprocess.Popen([str(shell), "-c", 'printf %s "$1" | "$0" hook; echo done; read _', BIN, data],
                             env=self.env(None), text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.procs.append(p)
        self.addCleanup(p.kill)
        self.assertEqual(p.stdout.readline(), "done\n")
        return p

    def received(self, listener):
        """Return the message the listener received."""
        self.assertEqual(listener.wait(10), 2)
        return listener.stderr.read()

    def until(self, cond, message="timeout"):
        end = time.time() + 15
        while time.time() < end:
            if cond():
                return
            time.sleep(0.1)
        self.fail(message)

    def assertNoHookError(self):
        log = self.tmp / "home" / "error.log"
        self.assertFalse(log.exists(), log.exists() and log.read_text())


class JoinTest(Base):
    def test_join_without_name_finds_room_across_worktrees(self):
        other = self.tmp / "proj-feature"
        self.git(self.repo, "worktree", "add", "-q", str(other))
        self.assertIn("room proj as claude-1", self.run_as("A", "join").stdout)
        self.assertIn("[same repository]", self.run_as("B", "rooms", cwd=other).stdout)
        self.assertIn("room proj as codex-2", self.run_as("B", "join", cwd=other, codex=True).stdout)

    def test_same_worktree_is_preferred_over_same_repo(self):
        other = self.tmp / "proj-feature"
        self.git(self.repo, "worktree", "add", "-q", str(other))
        self.run_as("A", "join", "main-room")
        self.run_as("B", "join", "feature-room", cwd=other)
        out = self.run_as("C", "join", cwd=other).stdout
        self.assertIn("room feature-room as claude-2", out)
        self.assertIn("main-room  [same repository]", out)

    def test_several_candidates_are_listed_without_joining(self):
        self.run_as("A", "join", "one")
        self.run_as("B", "join", "two")
        r = self.run_as("C", "join", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("one", r.stderr)
        self.assertIn("two", r.stderr)
        self.assertIn("has not joined a room", self.run_as("C", "leave", check=False).stderr)

    def test_unrelated_repo_gets_its_own_room(self):
        (self.tmp / "x").mkdir()
        same_name = self.git_repo("x/proj")
        self.run_as("A", "join")
        self.assertIn("room proj-2 as", self.run_as("B", "join", cwd=same_name).stdout)

    def test_rejoin_keeps_id_and_name(self):
        self.run_as("A", "join", "r", "reviewer")
        self.run_as("A", "leave")
        self.run_as("B", "join", "r")
        self.assertIn("claude-1 (reviewer)", self.run_as("A", "join", "r").stdout)

    def test_name_shared_by_two_members_needs_an_id(self):
        self.run_as("A", "join", "r")
        self.run_as("B", "join", "r", "reviewer")
        self.run_as("C", "join", "r", "reviewer")
        r = self.run_as("A", "ask", "reviewer", "どちら?", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("claude-2", r.stderr)
        self.assertIn("claude-3", r.stderr)
        self.assertNotIn("どちら?", self.run_as("A", "log").stdout)

    def test_joining_again_keeps_undelivered_posts(self):
        self.run_as("A", "join", "r")
        self.run_as("B", "join", "r")
        self.run_as("A", "post", "締め切りは金曜")
        self.run_as("B", "join", "r", "reviewer")
        to_b = self.idle("B")
        self.run_as("A", "ask", "reviewer", "q")
        self.assertIn("締め切りは金曜", self.received(to_b))

    def test_warns_about_members_of_another_repo(self):
        other = self.git_repo("other")
        self.assertNotIn("another repository", self.run_as("A", "join", "review").stdout)
        self.assertNotIn("another repository", self.run_as("B", "join", "review").stdout)
        self.assertIn("members from another repository: claude-1, claude-2", self.run_as("C", "join", "review", cwd=other).stdout)


    def test_warns_until_codex_hook_runs(self):
        self.run_as("A", "join")
        self.assertIn("/hooks", self.run_as("B", "join", codex=True).stdout)
        self.assertIn("/hooks", self.run_as("A", "ask", "codex-2", "q").stderr)
        self.hook("B", "UserPromptSubmit", prompt="x")
        self.assertEqual("", self.run_as("A", "ask", "codex-2", "q").stderr)


class JoinAtStartTest(Base):
    def start(self, sid, command="hook", source="startup", **env):
        p = subprocess.Popen([BIN, command], cwd=self.repo, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env={**self.env(sid), "CLAUDE_CODE_ENTRYPOINT": "cli", "TINCAN_ROOM": "r", **env})
        self.procs.append(p)
        p.stdin.write(json.dumps({"session_id": sid, "hook_event_name": "SessionStart", "source": source, "cwd": str(self.repo)}))
        p.stdin.close()
        p.stdin = None
        if command == "hook":
            self.assertEqual(p.wait(10), 0)
        return p

    def test_session_started_with_a_room_can_be_asked_at_once(self):
        listener = self.start("A", "listen")  # it may run before the hook
        time.sleep(1)
        self.assertIn("You are in room r as claude-1 (worker)", self.start("A", TINCAN_NAME="worker").stdout.read())
        self.run_as(None, "ask", "--room", "r", "worker", "状況は?")
        self.assertIn("状況は?", self.received(listener))
        self.assertNoHookError()

    def test_session_that_left_does_not_join_again(self):
        self.start("A")
        self.run_as("A", "leave")
        for source in ("compact", "resume"):
            self.assertEqual(self.start("A", source=source).stdout.read(), "")
        self.assertIn("has not joined a room", self.run_as("A", "members", check=False).stderr)

    def test_agents_started_inside_the_session_do_not_join(self):
        self.start("A")
        self.assertEqual(self.start("B", CLAUDE_CODE_ENTRYPOINT="sdk-cli").stdout.read(), "")
        self.assertEqual(self.start("C", CLAUDE_CODE_SESSION_ID="A").stdout.read(), "")  # Codex inherits the ID of the outer Claude Code
        out = self.run_as("A", "members").stdout
        self.assertIn("claude-1", out)
        self.assertNotIn("-2", out)

    def test_failure_to_open_the_db_is_shown_to_the_user(self):
        self.run_as("B", "join")
        db = sqlite3.connect(self.tmp / "home" / "tincan.db")
        self.addCleanup(db.close)
        db.execute("PRAGMA user_version = 0")
        self.assertIn("tincan migrate", json.loads(self.start("A").stdout.read())["systemMessage"])

    def test_unusable_name_is_shown_to_the_user(self):
        out = json.loads(self.start("A", TINCAN_NAME="claude-9").stdout.read())
        self.assertIn("reserved", out["systemMessage"])
        self.assertIn("has not joined a room", self.run_as("A", "members", check=False).stderr)


class RoomIsolationTest(Base):
    def test_rooms_do_not_share_messages(self):
        for sid, room, name in (("A", "r1", "lead"), ("B", "r1", "reviewer"), ("C", "r2", "lead"), ("D", "r2", "reviewer")):
            self.run_as(sid, "join", room, name)
        to_b, to_d = self.idle("B"), self.idle("D")
        self.run_as("A", "post", "r1 の連絡")
        self.run_as("C", "post", "r2 の連絡")
        self.run_as("C", "ask", "reviewer", "r2 の質問")
        self.assertEqual(to_d.wait(10), 2)
        delivered = to_d.stderr.read()
        self.assertIn("r2 の連絡", delivered)
        self.assertNotIn("r1", delivered)
        time.sleep(2)
        self.assertIsNone(to_b.poll())
        self.assertNotIn("r2", self.run_as("A", "log").stdout)
        self.assertNotIn("r1", self.run_as("C", "log").stdout)
        self.assertEqual(self.run_as("A", "log", "--room", "r2", check=False).returncode, 1)
        self.assertNotIn("claude-3", self.run_as("A", "members").stdout)


class AskTest(Base):
    def setUp(self):
        super().setUp()
        self.run_as("A", "join", "r")
        self.run_as("B", "join", "r", "reviewer")

    def ask_until_b_starts_answering(self):
        listener = self.idle("B")
        ask = self.popen("A", "ask", "--wait", "reviewer", "質問")
        self.hook("B", "UserPromptSubmit", prompt=self.received(listener))
        return ask

    def test_waiting_ask_gets_the_last_message_of_the_turn(self):
        listener = self.idle("B")
        ask = self.popen("A", "ask", "--wait", "reviewer", "穴は?")
        self.assertEqual(listener.wait(10), 2)
        delivered = listener.stderr.read()
        self.assertIn("Question from claude-1", delivered)
        self.answer("B", f"<task-notification>{delivered}</task-notification>", "ない")
        self.assertEqual(ask.wait(10), 0)
        self.assertEqual(ask.stdout.read(), "ない\n")
        self.assertNoHookError()

    def test_answer_wakes_the_asker_and_is_not_sent_back(self):
        to_b = self.idle("B")
        self.run_as("A", "ask", "reviewer", "調べて")
        self.assertEqual(to_b.wait(10), 2)
        to_a = self.idle("A")
        self.answer("B", to_b.stderr.read(), "調べた")
        self.assertEqual(to_a.wait(10), 2)
        delivered = to_a.stderr.read()
        self.assertIn("Answer from claude-2 (reviewer) (reply to #1)", delivered)
        self.answer("A", delivered, "了解")
        self.assertNotIn("了解", self.run_as("A", "log").stdout)

    def test_log_marks_questions_not_yet_delivered_to_the_reader(self):
        self.run_as("A", "ask", "reviewer", "q1")
        self.assertIn("not delivered yet", self.run_as("B", "log").stdout)
        self.assertNotIn("not delivered yet", self.run_as("A", "log").stdout)
        self.assertEqual(self.idle("B").wait(10), 2)
        self.assertNotIn("not delivered yet", self.run_as("B", "log").stdout)

    def test_log_shows_one_message_of_the_room_by_number(self):
        self.run_as("C", "join", "other")
        self.run_as("A", "post", "一つ目")
        self.run_as("A", "post", "二つ目\n続き")
        self.run_as("C", "post", "別のルーム")
        out = self.run_as("B", "log", "2").stdout
        self.assertIn("二つ目\n続き", out)
        self.assertNotIn("一つ目", out)
        r = self.run_as("B", "log", "3", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("別のルーム", r.stdout + r.stderr)

    def test_post_starts_no_turn_and_comes_with_the_next_message(self):
        to_b = self.idle("B")
        self.run_as("A", "post", "キー名は name に決めた")
        self.run_as("B", "post", "B 自身の連絡")
        time.sleep(2)
        self.assertIsNone(to_b.poll())
        self.run_as("A", "ask", "reviewer", "q1")
        self.assertEqual(to_b.wait(10), 2)
        first = to_b.stderr.read()
        self.assertIn("- claude-1: キー名は name に決めた", first)
        self.assertNotIn("B 自身の連絡", first)
        to_b = self.answer("B", first, "a1")
        self.run_as("A", "ask", "reviewer", "q2")
        self.assertEqual(to_b.wait(10), 2)
        self.assertNotIn("キー名", to_b.stderr.read())

    def test_interrupting_a_turn_does_not_fail_a_question_it_only_quotes(self):
        self.run_as("C", "join", "r")
        self.run_as("B", "ask", "claude-3", "先に聞きたいこと")
        to_b, to_c = self.idle("B"), self.idle("C")
        self.run_as("A", "ask", "reviewer", "紹介文を書いて")
        self.hook("B", "UserPromptSubmit", prompt=self.received(to_b))
        self.run_as("B", "ask", "claude-1", "製品名は?")
        to_b = self.idle("B", last_assistant_message="確認中")
        self.answer("C", self.received(to_c), "[tincan #2] とは別の話")  # #2 is A's question
        self.hook("B", "UserPromptSubmit", prompt=self.received(to_b))
        self.hook("B", "Interrupt")
        self.assertNotIn("could not answer", self.run_as("A", "log").stdout)

    def test_answer_is_held_until_the_question_back_is_answered(self):
        to_b = self.idle("B")
        self.run_as("A", "ask", "reviewer", "紹介文を書いて")
        self.assertEqual(to_b.wait(10), 2)
        self.hook("B", "UserPromptSubmit", prompt=to_b.stderr.read())
        self.run_as("B", "ask", "claude-1", "製品名は?")
        to_b = self.idle("B", last_assistant_message="確認中")
        to_a = self.idle("A")
        self.assertEqual(to_a.wait(10), 2)
        asked = to_a.stderr.read()
        self.assertIn("製品名は?", asked)
        to_a = self.answer("A", asked, "ミズナラ帳")
        self.assertEqual(to_b.wait(10), 2)
        self.answer("B", to_b.stderr.read(), "ミズナラ帳で書こう")
        self.assertEqual(to_a.wait(10), 2)
        self.assertIn("ミズナラ帳で書こう", to_a.stderr.read())
        self.assertNotIn("確認中", self.run_as("A", "log").stdout)

    def test_held_answer_resumes_when_the_question_back_fails(self):
        self.run_as("C", "join", "r")
        to_b = self.idle("B")
        self.run_as("A", "ask", "reviewer", "調べて")
        self.assertEqual(to_b.wait(10), 2)
        self.hook("B", "UserPromptSubmit", prompt=to_b.stderr.read())
        self.run_as("B", "ask", "claude-3", "知ってる?")
        to_b = self.idle("B", last_assistant_message="確認中")
        self.run_as("C", "leave")
        self.assertEqual(to_b.wait(10), 2)
        to_a = self.idle("A")
        self.answer("B", to_b.stderr.read(), "わからなかった")
        self.assertEqual(to_a.wait(10), 2)
        self.assertIn("わからなかった", to_a.stderr.read())

    def test_timed_out_ask_is_delivered_later(self):
        to_b = self.idle("B")
        self.assertIn("has not been cancelled", self.run_as("A", "ask", "--wait", "--timeout", "1", "reviewer", "遅い?").stdout)
        self.assertEqual(to_b.wait(10), 2)
        to_a = self.idle("A")
        self.answer("B", to_b.stderr.read(), "遅くなった回答")
        self.assertIn("遅くなった回答", self.received(to_a))

    def test_busy_member_is_not_interrupted(self):
        listener = self.idle("B")
        self.hook("B", "UserPromptSubmit", prompt="ユーザーの依頼")
        self.run_as("A", "ask", "reviewer", "あとで")
        time.sleep(2)
        self.assertIsNone(listener.poll())
        new = self.idle("B", last_assistant_message="ユーザーへの返答")
        # Either the old or the new listener may receive it, but it must arrive only once
        self.until(lambda: 2 in (listener.poll(), new.poll()))
        time.sleep(2)
        self.assertNotEqual((listener.poll(), new.poll()), (2, 2))
        self.assertNotIn("ユーザーへの返答", self.run_as("A", "log").stdout)

    def test_listener_starting_after_the_next_turn_does_not_interrupt_it(self):
        self.hook("B", "Stop")
        self.hook("B", "UserPromptSubmit", prompt="たまっていた入力")
        listener = self.hook("B", "Stop", "listen")
        self.run_as("A", "ask", "reviewer", "あとで")
        time.sleep(2)
        self.assertIsNone(listener.poll())

    def test_listener_starting_after_session_end_exits(self):
        self.hook("B", "Stop")
        self.hook("B", "SessionEnd")
        self.assertEqual(self.hook("B", "Stop", "listen").wait(10), 0)

    def test_interrupted_turn_is_reported_to_the_asker(self):
        ask = self.ask_until_b_starts_answering()
        self.hook("B", "Interrupt")
        self.assertEqual(ask.wait(10), 1)
        self.assertIn("the turn was interrupted", ask.stdout.read())

    def test_api_error_is_reported_to_the_asker(self):
        ask = self.ask_until_b_starts_answering()
        self.hook("B", "StopFailure")
        self.assertEqual(ask.wait(10), 1)
        self.assertIn("API error", ask.stdout.read())

    def test_leaving_is_reported_to_the_asker(self):
        ask = self.ask_until_b_starts_answering()
        self.run_as("B", "leave")
        self.assertEqual(ask.wait(10), 1)
        self.assertIn("it left the room", ask.stdout.read())

    def test_dead_recipient_is_reported_to_an_asker_who_did_not_wait(self):
        agent = self.agent_that_ran_hook("B", "Stop")
        to_b = self.hook("B", "Stop", "listen")
        self.run_as("A", "ask", "reviewer", "調べて")
        self.received(to_b)
        to_a = self.idle("A")
        agent.kill()
        agent.wait(5)
        self.assertIn("no longer running", self.received(to_a))

    def test_recipient_that_joined_again_before_dying_is_reported(self):
        agent = self.agent_that_ran_hook("B", "Stop")
        self.run_as("B", "join", "r")
        self.run_as("A", "ask", "reviewer", "調べて")
        to_a = self.idle("A")
        agent.kill()
        agent.wait(5)
        self.assertIn("no longer running", self.received(to_a))

    def test_asking_a_member_whose_turn_was_interrupted_warns(self):
        self.assertNotIn("was interrupted or failed", self.run_as("A", "ask", "reviewer", "1").stderr)
        self.hook("B", "Interrupt")
        self.assertIn("was interrupted or failed", self.run_as("A", "ask", "reviewer", "2").stderr)

    def test_recipient_leaving_while_the_question_is_saved_is_an_error(self):
        db = sqlite3.connect(self.tmp / "home" / "tincan.db", isolation_level=None)
        db.execute("BEGIN IMMEDIATE")
        ask = self.popen("A", "ask", "reviewer", "いる?")  # blocks after checking the recipient, before saving
        time.sleep(1)
        db.execute("UPDATE members SET joined = 0 WHERE name = 'reviewer'")
        db.execute("COMMIT")
        db.close()
        self.assertEqual(ask.wait(10), 1)
        self.assertIn("is not an active member", ask.stderr.read())

    def test_input_during_the_turn_does_not_lose_the_answer(self):
        ask = self.ask_until_b_starts_answering()
        self.hook("B", "UserPromptSubmit", prompt="表記も見て")
        self.idle("B", last_assistant_message="回答です")
        self.assertEqual(ask.communicate(timeout=10)[0], "回答です\n")

    def test_question_being_answered_fails_when_the_session_restarts(self):
        ask = self.ask_until_b_starts_answering()
        self.hook("B", "SessionStart", source="resume")
        self.assertEqual(ask.wait(10), 1)
        self.assertIn("was restarted", ask.stdout.read())

    def test_answer_is_held_while_a_subagent_is_running(self):
        ask = self.ask_until_b_starts_answering()
        self.idle("B", last_assistant_message="調査を始めました", background_tasks=[{"id": "1", "type": "subagent", "status": "running"}])
        self.hook("B", "UserPromptSubmit", prompt="<agent-message>結果</agent-message>")
        self.idle("B", last_assistant_message="調査の結果です", background_tasks=[])
        self.assertEqual(ask.communicate(timeout=10)[0], "調査の結果です\n")

    def test_background_shell_does_not_hold_the_answer(self):
        ask = self.ask_until_b_starts_answering()
        self.idle("B", last_assistant_message="回答です", background_tasks=[{"id": "1", "type": "shell", "status": "running"}])
        self.assertEqual(ask.communicate(timeout=10)[0], "回答です\n")

    def test_next_question_waits_until_the_held_answer_is_sent(self):
        self.run_as("C", "join", "r")
        ask = self.ask_until_b_starts_answering()
        to_b = self.idle("B", last_assistant_message="調査中", background_tasks=[{"id": "1", "type": "subagent", "status": "running"}])
        self.run_as("C", "ask", "reviewer", "次の質問")
        time.sleep(2)
        self.assertIsNone(to_b.poll())
        self.hook("B", "UserPromptSubmit", prompt="<agent-message>結果</agent-message>")
        new = self.idle("B", last_assistant_message="調査の結果です")
        self.assertEqual(ask.communicate(timeout=10)[0], "調査の結果です\n")
        self.until(lambda: 2 in (to_b.poll(), new.poll()))  # the old listener may receive it instead

    def test_new_listener_replaces_the_old_one(self):
        old = self.idle("B")
        time.sleep(0.5)
        new = self.idle("B")
        self.assertEqual(old.wait(10), 0)
        self.run_as("A", "ask", "reviewer", "だれ?")
        self.assertEqual(new.wait(10), 2)

    def test_idle_member_without_listener_is_an_error(self):
        self.hook("B", "Stop")
        self.assertIn("not listening", self.run_as("A", "ask", "--wait", "reviewer", "聞こえる?", check=False).stderr)

    def test_session_end_removes_the_member_until_resumed(self):
        listener = self.idle("B")
        time.sleep(0.5)
        self.hook("B", "SessionEnd")
        self.assertEqual(listener.wait(10), 0)
        self.assertIn("is not an active member", self.run_as("A", "ask", "--wait", "reviewer", "いる?", check=False).stderr)
        resumed = self.hook("B", "SessionStart", "listen", source="resume")
        time.sleep(0.5)
        self.hook("B", "SessionStart", source="resume")
        self.run_as("A", "ask", "reviewer", "戻った?")
        self.assertEqual(resumed.wait(10), 2)

    def test_compaction_keeps_the_question_being_answered(self):
        listener = self.idle("B")
        ask = self.popen("A", "ask", "--wait", "reviewer", "長い話")
        self.assertEqual(listener.wait(10), 2)
        self.hook("B", "UserPromptSubmit", prompt=listener.stderr.read())
        self.hook("B", "SessionStart", source="compact")
        self.idle("B", last_assistant_message="終わり")
        self.assertEqual(ask.wait(10), 0)
        self.assertEqual(ask.stdout.read(), "終わり\n")

    def test_codex_member_is_reached_through_queue(self):
        self.run_as("C", "join", "r", "cx", codex=True)
        self.assertEqual(self.idle("C").wait(10), 0)  # the hook returns at once and the listener goes on in the background
        ask = self.popen("A", "ask", "--wait", "cx", "Codex?")
        queued = self.tmp / "queued"
        self.until(lambda: queued.exists() or ask.poll() is not None)
        self.assertTrue(queued.exists(), ask.poll() is not None and ask.communicate())
        self.answer("C", queued.read_text(), "はい")
        self.assertEqual(ask.wait(10), 0)
        self.assertEqual(ask.stdout.read(), "はい\n")
        self.run_as("C", "leave", codex=True)
        self.assertNoHookError()

    def codex_answering(self):
        """Have C (Codex) answering A's question in turn t1."""
        self.run_as("C", "join", "r", "cx", codex=True)
        self.idle("C")
        self.run_as("A", "ask", "cx", "調べて")
        self.until((self.tmp / "queued").exists)
        self.hook("C", "UserPromptSubmit", prompt=(self.tmp / "queued").read_text(), turn_id="t1")

    def test_chat_after_a_failed_codex_turn_is_not_sent_as_the_answer(self):
        self.codex_answering()
        self.hook("C", "UserPromptSubmit", prompt="別の話", turn_id="t2")  # no Stop arrives for t1
        self.idle("C", last_assistant_message="別の返答")
        self.assertIn("the turn ended with an error", self.received(self.idle("A")))
        self.assertNotIn("別の返答", self.run_as("A", "log").stdout)
        self.run_as("C", "leave", codex=True)

    def test_input_during_a_codex_turn_does_not_lose_the_answer(self):
        self.codex_answering()
        self.hook("C", "UserPromptSubmit", prompt="表記も見て", turn_id="t1")
        self.idle("C", last_assistant_message="回答です")
        self.assertIn("回答です", self.received(self.idle("A")))
        self.run_as("C", "leave", codex=True)

    def test_answer_and_posts_survive_a_failed_codex_queue(self):
        self.run_as("C", "join", "r", "cx", codex=True)
        self.run_as("C", "ask", "claude-1", "キー名は?", codex=True)
        self.run_as("B", "post", "締め切りは金曜")
        delivered = self.received(self.idle("A"))
        (self.tmp / "broken").touch()
        self.idle("C")
        self.answer("A", delivered, "name です")
        self.until((self.tmp / "failed").exists)
        (self.tmp / "broken").unlink()
        self.until((self.tmp / "queued").exists)
        queued = (self.tmp / "queued").read_text()
        self.assertIn("name です", queued)
        self.assertIn("締め切りは金曜", queued)
        self.run_as("C", "leave", codex=True)

    def test_nul_in_the_body_does_not_stop_delivery_to_codex(self):
        self.run_as("C", "join", "r", "cx", codex=True)
        self.idle("C")
        self.popen("A", "ask", "cx", "-").communicate("前\0後", timeout=10)
        self.until((self.tmp / "queued").exists)
        self.assertIn("前後", (self.tmp / "queued").read_text())
        self.run_as("C", "leave", codex=True)

    def test_leaving_before_the_listener_starts_is_not_an_error(self):
        self.run_as("B", "leave")
        self.assertEqual(self.popen(None, "deliver", "B", str(os.getpid()), "Stop").wait(10), 0)
        self.assertNoHookError()

    def test_user_can_ask_from_a_shell(self):
        listener = self.idle("B")
        self.assertIn("--room", self.run_as(None, "ask", "--wait", "reviewer", "x", check=False).stderr)
        self.run_as(None, "ask", "--room", "r", "reviewer", "x")
        self.assertEqual(listener.wait(10), 2)
        self.assertIn("Question from the user", listener.stderr.read())


class StatusTest(Base):
    def setUp(self):
        super().setUp()
        self.run_as("A", "join", "r")
        self.run_as("B", "join", "r", "worker")

    def line(self, member="claude-2"):
        return next(l for l in self.run_as("A", "members").stdout.splitlines() if member in l)

    def rewind(self, seconds):
        """Make everything recorded so far look that much older."""
        db = sqlite3.connect(self.tmp / "home" / "tincan.db")
        with db:
            db.execute("UPDATE members SET state_at = state_at - ?, reply_at = reply_at - ?", (seconds, seconds))
        db.close()

    def test_members_shows_how_long_a_member_has_waited_and_for_what(self):
        self.hook("B", "Stop", last_assistant_message="x", background_tasks=[
            {"type": "shell", "status": "running", "description": "Wait for\nthe job"}, {"type": "monitor", "command": "tail -f log"}])
        self.rewind(10 * 3600 + 46 * 60)
        self.assertIn('idle 10h46m, background: shell "Wait for the job", monitor "tail -f log"  ', self.line())
        self.hook("B", "UserPromptSubmit", prompt="x")
        self.assertRegex(self.line(), r"working \ds  /")
        self.hook("B", "Stop", last_assistant_message="x", background_tasks=[])
        self.assertRegex(self.line(), r"idle \ds  /")

    def test_background_work_is_forgotten_when_the_session_restarts(self):
        self.hook("B", "Stop", background_tasks=[{"type": "shell", "description": "job"}])
        self.hook("B", "SessionStart", source="resume")
        self.assertNotIn("background", self.line())

    def test_read_shows_the_last_message_without_sending_anything(self):
        r = self.run_as("A", "read", "worker", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("has been recorded yet", r.stderr)
        self.hook("B", "Stop", last_assistant_message="4 時頃に終わる見込み")
        self.rewind(7200)
        self.hook("B", "UserPromptSubmit", prompt="続けて")
        out = self.run_as("A", "read", "worker").stdout
        self.assertIn("4 時頃に終わる見込み", out)
        self.assertRegex(out, r"\(2h0m ago\), now working")
        self.assertIn("No messages yet", self.run_as("A", "log").stdout)

    def test_read_tells_an_answer_from_an_interim_reply(self):
        to_b = self.idle("B")
        self.run_as("A", "ask", "worker", "q")
        self.hook("B", "UserPromptSubmit", prompt=self.received(to_b))
        self.hook("B", "Stop", last_assistant_message="調査中", background_tasks=[{"type": "subagent"}])
        out = self.run_as("A", "read", "worker").stdout
        self.assertIn("調査中", out)
        self.assertNotIn("answer to", out)
        self.hook("B", "UserPromptSubmit", prompt="result")
        self.hook("B", "Stop", last_assistant_message="完了")
        out = self.run_as("A", "read", "worker").stdout
        self.assertIn("answer to #1 from claude-1", out)
        self.assertIn("完了", out)

    def test_interrupted_turn_keeps_the_previous_message(self):
        self.hook("B", "Stop", last_assistant_message="前の返答")
        self.hook("B", "UserPromptSubmit", prompt="x")
        self.hook("B", "Interrupt")
        out = self.run_as("A", "read", "worker").stdout
        self.assertIn("前の返答", out)
        self.assertIn("now paused", out)

    def test_other_rooms_cannot_be_read(self):
        self.run_as("C", "join", "other")
        self.hook("C", "Stop", last_assistant_message="secret")
        r = self.run_as("A", "read", "claude-1", "--room", "other", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("secret", r.stdout + r.stderr)


class ListenIntervalTest(Base):
    """How often a listener checks the DB."""

    def setUp(self):
        super().setUp()
        loader = importlib.machinery.SourceFileLoader("tincan_cli", BIN)
        self.cli = importlib.util.module_from_spec(importlib.util.spec_from_loader("tincan_cli", loader))
        with mock.patch.object(sys, "dont_write_bytecode", True):
            loader.exec_module(self.cli)
        self.cli.HOME = self.tmp / "home"
        self.cli.DB = self.cli.HOME / "tincan.db"

    def sleeps(self, sid, count):
        """Return the seconds sid's listener passed to its first count sleeps."""
        class Enough(Exception):
            pass
        waited = []

        def sleep(seconds):
            waited.append(seconds)
            if len(waited) == count:
                raise Enough
        db = self.cli.connect()
        self.addCleanup(db.close)
        with mock.patch.object(self.cli.time, "sleep", sleep), self.assertRaises(Enough):
            self.cli.deliver(db, self.cli.member_of(db, sid), os.getpid(), "Stop")
        return waited

    def test_interval_grows_to_the_limit_and_restarts_with_each_listener(self):
        self.run_as("A", "join", "r")
        self.hook("A", "Stop")
        waited = self.sleeps("A", 10)
        self.assertEqual(waited[0], 0.3)
        self.assertEqual(waited, sorted(waited))
        self.assertLess(waited[1], 1)
        self.assertEqual(waited[-2:], [3, 3])
        self.assertEqual(self.sleeps("A", 1), [0.3])

    def test_failed_codex_queue_is_retried_without_the_longer_interval(self):
        self.run_as("A", "join", "r")
        self.run_as("C", "join", "r", codex=True)
        self.run_as("C", "ask", "claude-1", "q", codex=True)
        self.answer("A", self.received(self.idle("A")), "a")
        self.hook("C", "Stop")
        with mock.patch.object(self.cli, "codex_queue", return_value="broken"):
            self.assertEqual(self.sleeps("C", 6), [1, 0.3, 2, 0.3, 4, 0.3])


class DatabaseTest(Base):
    def test_only_the_owner_can_read_the_messages(self):
        self.run_as("A", "join")
        home = self.tmp / "home"
        self.assertEqual([oct(p.stat().st_mode & 0o777) for p in (home, home / "tincan.db")], ["0o700", "0o600"])

    def old_db(self):
        """Create a DB as 0.1.8 left it, with session A in room r, and return a connection to it."""
        home = self.tmp / "home"
        home.mkdir()
        db = sqlite3.connect(home / "tincan.db", isolation_level=None)
        self.addCleanup(db.close)
        db.executescript(SCHEMA_0)
        db.execute("INSERT INTO rooms VALUES ('r', 1)")
        db.execute("INSERT INTO members (room, id, kind, session_id, joined, state, cwd, worktree) VALUES ('r', 'claude-1', 'claude', 'A', 1, 'idle', '/x', '/x')")
        db.execute("INSERT INTO messages (room, sender, recipient, type, body, created_at) VALUES ('r', 'claude-1', 'all', 'post', '記録', 1)")
        return db

    def structure(self, db):
        tables = {t: sorted(r[1:] for r in db.execute(f"PRAGMA table_info({t})")) for t in ("rooms", "members", "messages")}
        return tables, sorted(db.execute("SELECT name, sql FROM sqlite_master WHERE type = 'index'"), key=str), db.execute("PRAGMA user_version").fetchone()

    def shown(self, sid, event="UserPromptSubmit"):
        out = self.hook(sid, event).stdout.read()
        return json.loads(out)["systemMessage"] if out else ""

    def test_old_db_is_left_alone_until_the_user_migrates_it(self):
        db = self.old_db()
        db.execute("UPDATE members SET listener = ?", (os.getpid(),))
        before = list(db.iterdump())
        r = self.run_as("A", "members", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("tincan migrate", r.stderr)
        self.assertRegex(self.shown("A"), r"TINCAN_HOME=\S+/home \S+/tincan migrate")
        self.assertEqual("", self.shown("not-joined"))
        self.assertFalse((self.tmp / "home" / "error.log").exists())
        self.assertEqual(before, list(db.iterdump()))

        self.assertIn("r: claude-1", self.run_as(None, "migrate").stdout)
        self.assertEqual((None,), db.execute("SELECT listener FROM members").fetchone())  # the old listener stops
        self.assertEqual("", self.shown("A"))
        self.assertIn("claude-1  working", self.run_as("A", "members").stdout)
        self.assertIn("記録", self.run_as("A", "log").stdout)
        [backup] = (self.tmp / "home").glob("tincan.db.bak-*")
        self.assertEqual(oct(backup.stat().st_mode & 0o777), "0o600")
        saved = sqlite3.connect(backup)
        self.addCleanup(saved.close)
        self.assertEqual(before, list(saved.iterdump()))
        self.assertIn("No migration is needed", self.run_as("A", "migrate").stdout)

    def test_migrated_db_has_the_same_structure_as_a_new_one(self):
        old = self.old_db()
        self.run_as(None, "migrate")
        migrated = self.structure(old)
        (self.tmp / "home").rename(self.tmp / "old")
        self.run_as("A", "join")
        new = sqlite3.connect(self.tmp / "home" / "tincan.db")
        self.addCleanup(new.close)
        self.assertEqual(migrated, self.structure(new))

    def test_failed_migration_changes_nothing(self):
        db = self.old_db()
        db.execute("ALTER TABLE members ADD COLUMN reply_to INTEGER")  # makes the last statement fail
        before = self.structure(db)
        r = self.run_as(None, "migrate", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("left as it was", r.stderr)
        self.assertEqual(before, self.structure(db))

    def test_session_running_an_older_version_is_told_to_resume(self):
        self.run_as("A", "join")
        db = sqlite3.connect(self.tmp / "home" / "tincan.db")
        self.addCleanup(db.close)
        db.execute("PRAGMA user_version = 999")
        self.assertIn("resume it", self.shown("A", "Stop"))
        self.assertIn("resume it", self.run_as("A", "migrate", check=False).stderr)

    def test_other_hook_errors_are_shown_too(self):
        self.run_as("A", "join")
        db = sqlite3.connect(self.tmp / "home" / "tincan.db")
        self.addCleanup(db.close)
        db.execute("CREATE TRIGGER broken BEFORE UPDATE ON members BEGIN SELECT RAISE(ABORT, 'disk problem'); END")
        self.assertIn("disk problem", self.shown("A"))
        self.assertIn("disk problem", (self.tmp / "home" / "error.log").read_text())
        db.execute("DROP TRIGGER broken")

    def test_connects_while_another_process_writes_new_db(self):
        home = self.tmp / "home"
        home.mkdir(exist_ok=True)
        db = sqlite3.connect(home / "tincan.db", isolation_level=None)
        db.execute("BEGIN IMMEDIATE")
        p = self.popen(None, "rooms")
        time.sleep(0.7)
        still_waiting = p.poll() is None
        db.execute("COMMIT")
        db.close()
        _, err = p.communicate(timeout=30)
        self.assertEqual((still_waiting, p.returncode), (True, 0), err)


class NotJoinedTest(Base):
    def test_hooks_do_nothing_before_joining(self):
        self.assertEqual(self.hook("A", "Stop", "listen").wait(10), 0)
        self.assertFalse((self.tmp / "home").exists())
        self.run_as("B", "join", "r")
        self.hook("A", "UserPromptSubmit", prompt="x")
        self.assertEqual(self.hook("A", "Stop", "listen").wait(10), 0)
        self.assertNotIn("claude-2", self.run_as("B", "members").stdout)
        self.assertNoHookError()


if __name__ == "__main__":
    unittest.main()
