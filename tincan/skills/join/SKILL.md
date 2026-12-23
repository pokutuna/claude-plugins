---
name: join
description: このセッションを tincan のルームに参加させ、ほかの Claude Code や Codex のセッションと質問し合えるようにする。"/tincan:join" で起動。
disable-model-invocation: true
argument-hint: "[ROOM] [NAME]"
allowed-tools:
  - "Bash(${CLAUDE_PLUGIN_ROOT}/bin/tincan *)"
---

次のコマンドを実行する。

```bash
${CLAUDE_PLUGIN_ROOT}/bin/tincan join $ARGUMENTS
```

- コマンドの引数は、ユーザーが指定した ROOM と NAME にする。指定がなければ何も付けない
- 参加できたら、ルーム名、自分の ID、ほかのメンバーをユーザーに短く伝え、ターンを終える。出力された使い方は、以後のやり取りで使う
- ルームの候補が複数表示されたら、ユーザーに選んでもらい、選ばれた名前を付けて実行し直す
- 頼まれていない質問をほかのメンバーに送らない

Codex では、コマンドの `/bin/tincan` より前の部分を、この SKILL.md の 2 つ上のディレクトリ (プラグインのルート) の絶対パスに置き換えて実行する。

## Examples

- `/tincan:join`: 同じワークツリー、同じリポジトリの順にルームを探して参加する。なければリポジトリ名のルームを作る
- `/tincan:join review`: ルーム `review` に参加する。なければ作る
- `/tincan:join review reviewer`: 名前を `reviewer` にして参加する
