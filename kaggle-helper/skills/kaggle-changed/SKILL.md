---
name: kaggle-changed
description: 前回確認したときから insights.md が変わった Kaggle の discussion と notebook を一覧し、確認が済んだら印を進める。"前回から変わった資料", "まだ見ていない資料", "確認の印を進める", "kaggle-changed" などで起動。
compatibility: git 2.30 以降が必要
argument-hint: "[--mark <印のファイル>] [diff <ディレクトリ> ... | mark <commit>]"
allowed-tools:
  - "Bash(git rev-parse *)"
  - "Bash(git diff *)"
  - Read
  - Write
  - Edit
user-invocable: true
---

# kaggle-changed Skill

`kaggle/` 以下の資料 (`kaggle-analyze` skill が分析した discussion と notebook) のうち、前回確認したときから `insights.md` が変わったものを一覧する。何度かに分けて取り込んだものを、後でまとめて読むときに使う。

引数: $ARGUMENTS

どこまで確認したかは、印のファイル (既定はリポジトリのルートの `kaggle/reviewed.md`) に commit で記録する。その commit の時点の `insights.md` までを確認した、という意味である。`--mark <ファイル>` があれば、そのファイルを印に使う。

```markdown
---
reviewed: <commit>
date: <YYYY-MM-DD>
---

`kaggle/` の資料を、どの commit の `insights.md` まで確認したかの印。`kaggle-changed` skill が読み書きする。
```

比べるのは commit 済みのものだけで、まだ commit していない変更は一覧に出ない。取得と分析はしない。

## Instructions

引数が無ければ、一覧だけを行う。`diff` があれば差分を出し、`mark` があれば印を進める。

### 一覧する

印のファイルの `reviewed:` を読み、`git rev-parse HEAD` で今の commit を調べて、次を実行する。印のファイルが無ければ、`<印>` を空のツリー `4b825dc642cb6eb9a060e54bf8d69288fbee4904` にする。全件が新しいものとして出る。

```bash
git diff --numstat --summary --no-renames --diff-filter=AM -I'^(取得|公開スコア):' <印> <今の commit> -- ':(top)kaggle/*/*/insights.md'
```

`create mode` の行にあるものが新しい資料、それ以外が変わった資料である。`-I` は、同じ内容の取り直しで変わる行だけの違いを除く。

新しい資料と変わった資料に分けてディレクトリを示し、印の commit と今の commit を添える。ほかの skill から呼ばれたときも同じものを返す。

### 差分を読む

変わった資料は、一覧と同じ 2 つの commit の間の差分を読む。新しい資料は `insights.md` を直接読む。

```bash
git diff -I'^(取得|公開スコア):' <印> <今の commit> -- ':(top)<ディレクトリ>/insights.md' ...
```

### 印を進める

一覧に出た資料の確認が済んだと、ユーザーか呼んだ skill が示したときだけ行う。一覧を出しただけでは進めない。一部の資料だけを確認したときも進めない。

印のファイルの `reviewed:` を、確認した一覧の「今の commit」に、`date:` を今日の日付に書き換える。ファイルが無ければ上の形で作る。確認している間に増えた commit を飛ばさないよう、HEAD を調べ直して使わない。一覧の commit が分からなければ、進めずにそのことを返す。

印のファイルは git で管理する。commit はしないので、書き換えたことを伝える。

## Examples

### 前回から変わった資料を確かめて、印を進める

```
ユーザ: 前回から変わった資料は?

手順:
1. 印の commit と HEAD の間を比べ、新しいものと変わったものに分けて示す

ユーザ: 全部見たので印を進めて

手順:
1. 一覧で使った HEAD の commit を kaggle/reviewed.md に書き、書き換えたことを伝える
```

## Troubleshooting

### `fatal: bad revision` か `fatal: bad object` が出る

原因: 印の commit が rebase などで無くなったか、浅い clone で取得されていない。
対処: 印が無いものとして全件を出したり、印を自分で書き換えたりせず、ユーザーに伝える。履歴が浅いだけなら `git fetch --unshallow` で直る。
