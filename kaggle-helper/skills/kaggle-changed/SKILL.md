---
name: kaggle-changed
description: 前回確認したときから insights.md が変わった Kaggle の discussion と notebook を一覧し、確認が済んだら印を進める。"前回から変わった資料", "まだ見ていない資料", "確認の印を進める", "kaggle-changed" などで起動。
compatibility: uv と git が必要
argument-hint: "[--mark <印のファイル>] [diff <ディレクトリ> ... | mark <commit>]"
allowed-tools:
  - "Bash(uv run ${CLAUDE_PLUGIN_ROOT}/skills/kaggle-changed/scripts/changed.py *)"
  - Read
user-invocable: true
---

# kaggle-changed Skill

`kaggle/` 以下の資料 (`kaggle-analyze` skill が分析した discussion と notebook) のうち、前回確認したときから `insights.md` が変わったものを一覧する。何度かに分けて取り込んだものを、後でまとめて読むときに使う。

引数: $ARGUMENTS

どこまで確認したかは、印のファイル (既定は `kaggle/reviewed.md`) の `reviewed:` に、commit で記録する。その commit の時点の `insights.md` までを確認した、という意味である。別の目的で別の印を持ちたいときは、`--mark <ファイル>` を付ける。

取得と分析はしない。分析が済んでいないものは `kaggle-analyze` skill が調べる。

## Instructions

引数が無ければ、一覧だけを行う。`diff` があれば差分を出し、`mark` があれば印を進める。`--mark` があれば、どのコマンドでも `changed.py` のすぐ後に付ける。

### 一覧する

```bash
uv run ${CLAUDE_PLUGIN_ROOT}/skills/kaggle-changed/scripts/changed.py list
```

1 行目は全体、2 行目からは 1 件ごとの JSON である。

```json
{"from": "b1f0...", "to": "60c9...", "changed": 2, "uncommitted": 1}
{"dir": "kaggle/notebooks/145952068_slug", "kind": "notebook", "state": "updated", "insightsBytes": 9120, "uncommitted": false}
{"dir": "kaggle/discussions/760095_title", "kind": "discussion", "state": "new", "insightsBytes": 3051, "uncommitted": true}
```

- `from`: 印の commit。`null` は印がまだ無く、全件が `new` になる
- `to`: 今の HEAD。確認が済んだら、印をこの commit に進める
- `state`: `new` は印の時点で `insights.md` が無かったもの、`updated` は変わったもの
- `uncommitted`: `insights.md` の変更がまだ commit されていない。印は commit なので、これを確認しても、次の一覧にまた出る

`取得:`、`公開スコア:`、`監査:` の行と `## 監査` の節だけの違いは、変化に数えない。同じ内容の取り直しと監査で変わるものだからである。監査の `要確認` は、取り込みの報告で確かめる。

一覧の結果として、`new` と `updated` に分けて資料のディレクトリを示し、`from` と `to`、`uncommitted` の件数を添える。ほかの skill から呼ばれたときも同じものを返す。

### 差分を読む

```bash
uv run ${CLAUDE_PLUGIN_ROOT}/skills/kaggle-changed/scripts/changed.py diff <ディレクトリ> [<ディレクトリ> ...]
```

`updated` の資料で、印からの `insights.md` の差分を読む。`new` の資料は `insights.md` を直接読む。

### 印を進める

一覧に出た資料の確認が済んだと、ユーザーか呼んだ skill が示したときだけ行う。一覧を出しただけでは進めない。一部の資料だけを確認したときも進めない。

```bash
uv run ${CLAUDE_PLUGIN_ROOT}/skills/kaggle-changed/scripts/changed.py mark <commit>
```

commit には、確認した一覧の `to` を渡す。確認している間に増えた commit を飛ばさないよう、`HEAD` は渡さない。一覧の `to` が分からなければ、進めずにそのことを返す。

印のファイルは git で管理する。commit はしないので、書き換えたことを伝える。

## Examples

### 前回から変わった資料を確かめて、印を進める

```
ユーザ: 前回から変わった資料は?

手順:
1. list を実行し、new と updated に分けて示す

ユーザ: 全部見たので印を進めて

手順:
1. 示した一覧の to を渡して mark を実行し、kaggle/reviewed.md を書き換えたことを伝える
```

## Troubleshooting

### `reviewed: の commit ... がこのリポジトリに無い`

原因: 印の commit が rebase などで無くなったか、浅い clone で取得されていない。
対処: 印を自分で書き換えず、ユーザーに伝える。履歴が浅いだけなら `git fetch --unshallow` で直る。
