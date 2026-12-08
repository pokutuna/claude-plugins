---
name: find-implicit-state-machines
description: 暗黙の状態機械をアプリ全体から洗い出させ、到達できる矛盾した状態と、明示的にすべきかを報告させる。コードは直さない。
disable-model-invocation: true
metadata:
  source: https://x.com/steveruizok/status/2116552016218710389
---

find all of the implicit state machines in my app

Sweep every area of the app; do not stop after the first few candidates. For each one, report where it lives, the values that encode its state, its states and transitions, and any combination of values that should be impossible but can be reached.

Do not change code. For each candidate, recommend whether to make it explicit (one state value with a defined set of transitions) or leave it as is, and say why. A two-phase state with one owner, no async step, and no invalid combination can stay as is.
