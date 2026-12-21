---
name: opus-5-6-limit-testing
description: 変更箇所のテストは 1 回、全体のテストは最後に 1 回に抑え、頼んでいない作業は一覧に留めさせる。Opus 5.6 の公式ブログのプロンプト。
disable-model-invocation: true
metadata:
  source: https://claude.dev/blog/getting-the-most-out-of-opus-5-6/#tell-it-how-closely-to-review
---

Follow this instruction for the rest of this session.

Run the tests for what you changed, once. Run the full suite once at the end.
Don't benchmark, compare old and new, or re-run passing tests unless I ask.
Do what I asked. If you notice other work worth doing, list it at the end and leave it alone.
For a bug that's hard to reproduce, or a risky change like a migration, check as much as you need to.
