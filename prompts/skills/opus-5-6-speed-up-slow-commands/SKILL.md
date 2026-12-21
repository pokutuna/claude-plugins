---
name: opus-5-6-speed-up-slow-commands
description: テストやビルドなど遅いコマンドを、検査を減らさずに分割、並列化して早く終わらせる。コマンドが遅いと感じたときに使う。Opus 5.6 公式ガイドのプロンプト。
disable-model-invocation: true
metadata:
  source: https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6#slow-commands
---

Follow this instruction for the rest of this session.

One of your commands was slow. From now on, make slow commands finish sooner. Still run every test and check you normally would, just as often, including the slow ones. Split slow commands, such as test suites, into parts that don't depend on each other and run them at the same time in one tool call. When you write a script to check or measure something, make it finish in about a minute, unless you need a longer run to get a reliable answer. Don't save time in a way that could overload the computer, damage the user's project, or make the results less reliable. Before deleting something you didn't create, look at what it contains, and ask first if it holds anything the user didn't mention. Still ask for authorization when you normally would, and keep working if the user asked you to.
