---
name: leave
description: このセッションを tincan のルームから退出させる。"/tincan:leave" で起動。
disable-model-invocation: true
allowed-tools:
  - "Bash(${CLAUDE_PLUGIN_ROOT}/bin/tincan *)"
---

次のコマンドを実行し、結果をユーザーに短く伝える。

```bash
${CLAUDE_PLUGIN_ROOT}/bin/tincan leave
```

Codex では、コマンドの `/bin/tincan` より前の部分を、この SKILL.md の 2 つ上のディレクトリ (プラグインのルート) の絶対パスに置き換えて実行する。

## Examples

- `/tincan:leave`: 参加中のルームから退出する。回答していない質問があれば、質問した側に退出したことが伝わる
