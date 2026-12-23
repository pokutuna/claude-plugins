---
name: kaggle-analyze
description: kaggle-fetch で取得した Kaggle の discussion と notebook を分析し、insights.md を書く。取り直したものは、前回の分析からの差分だけを反映する。"discussion を分析", "notebook を分析", "取り込んだものを分析", "kaggle-analyze" などで起動。
argument-hint: "[discussion URL | notebook URL | user/slug | kaggle/ 以下のディレクトリ] ..."
allowed-tools:
  - "Bash(uv run ${CLAUDE_PLUGIN_ROOT}/skills/kaggle-analyze/scripts/pending.py *)"
  - "Bash(uv run ${CLAUDE_PLUGIN_ROOT}/skills/kaggle-analyze/scripts/pending.py)"
  - "Bash(uv run ${CLAUDE_PLUGIN_ROOT}/skills/kaggle-audit/scripts/scan.py *)"
  - Read
  - Write
  - Edit
user-invocable: true
---

# kaggle-analyze Skill

`kaggle-fetch` skill が保存した discussion と notebook を読み、分析結果を `insights.md` に書く。分析はこのセッションのモデルで行う。

引数: $ARGUMENTS

`insights.md` の `取得:` 行は、どの取得まで分析したかの記録である。取得したファイル (discussion は `discussion.md`、notebook は `source.md`) の `取得:` 行と同じなら、分析は済んでいる。
取り直したものは、`kaggle-fetch` が前回分析した取得からの差分を `changes.diff` に残す。分析ではそれを読み、変わったところだけを `insights.md` に反映する。

notebook では、コードを手元や Kaggle で実行してよいかの監査も行う。`kaggle-fetch` が残した走査の結果 (`audit-scan.md`) を読み、`insights.md` の `監査:` の行と `## 監査` の節に判断を書く。

## Instructions

### Step 1: 対象を決める

引数をすべて渡して、次を実行する。引数が無ければ、引数なしで実行する。

```bash
uv run ${CLAUDE_PLUGIN_ROOT}/skills/kaggle-analyze/scripts/pending.py [引数...]
```

引数が無いときは、`kaggle/` 以下の取得済みのもののうち、分析か監査が済んでいないものだけが出る。出力は 1 件ごとに 1 行の JSON である。

```json
{"target": "...", "dir": "kaggle/notebooks/145952068_santa-2026-starter-notebook", "kind": "notebook", "mode": "diff", "changes": 42, "insightsBytes": 9120, "audit": "needed"}
```

`mode` ごとに次のように扱う。

- `new`: `insights.md` が無い。分析する
- `diff`: `changes.diff` (`changes` 行) に前回の分析からの差分がある。分析する
- `full`: `insights.md` が古いが、差分の基準が分からない。分析する
- `unchanged`: 取り直したが、内容は変わっていなかった。スクリプトが `insights.md` の `取得:` 行 (notebook は `公開スコア:` 行も) を書き換え済み。分析しない
- `trivial`: 変化が分析に影響しないものだけだった。notebook はタイトル、slug、Markdown セルの中の数字だけ、discussion は votes と順位の表示だけの変化である。`unchanged` と同じく、スクリプトが書き換え済み。分析しない
- `done`: 分析は済んでいる。分析しない
- `invalid`: `insights.md` が `URL:` で始まらない。分析せず、報告する
- `unfetched`: 取得したものが無い。先に `kaggle-fetch` skill で取得し、取得できたら同じ引数で Step 1 をやり直す

`audit` は、`mode` とは別に、notebook の監査の状態を示す。

- `needed`: 今のコードの監査が済んでいない。`mode` が `done`、`unchanged`、`trivial` でも、監査だけを行う。それ以外の `mode` では、分析と一緒に監査も行う
- `問題なし`、`要確認`、`該当なし`: 監査は済んでいる
- `null`: discussion か、監査の対象にならないもの (走査を始める前に取得した notebook など)。`mode` が `new` の notebook は、分析のときに監査も行う

分析も監査もするものが無ければ、その旨と、`unchanged` と `trivial` の件数を伝えて終える。

### Step 2: 分析する

分析の手順と、`insights.md` のテンプレートは、種類ごとに次のファイルにある。既存の `insights.md` の直し方もここにある。

- discussion: `${CLAUDE_PLUGIN_ROOT}/skills/kaggle-analyze/references/discussion.md`
- notebook: `${CLAUDE_PLUGIN_ROOT}/skills/kaggle-analyze/references/notebook.md`。監査の基準は `${CLAUDE_PLUGIN_ROOT}/skills/kaggle-audit/references/criteria.md`

分析で読むのは、上の手順と基準のファイル、対象のディレクトリのファイルと、notebook では次の手元の状況だけである。リポジトリのほかの場所を調べて、手元の状況を補ったりしない。

- 手元の状況: リポジトリのルートの `kaggle/kaggle-helper.md` に `## 手元の状況` の節があれば、その本文。notebook の参考度を決めるときに使う。無ければ、手元の状況は無しで分析する

対象が 1 件のときは、そのファイルを読み、自分で分析して `insights.md` を書く。

対象が 2 件以上のときは、1 件ごとに Agent ツールで subagent を起動し、並列に分析させる。subagent は自分で `insights.md` を書き、要点 1 行だけを返す。

- `subagent_type` は `general-purpose` にし、`model` は指定しない。このセッションのモデルが使われる
- 同時に起動するのは 5 件までにする。それより多ければ、終わった分から次を起動する
- 途中で、1 件ごとの報告やファイルの確認をしない。完了の通知を待つだけにし、ScheduleWakeup などで待ち合わせを仕掛けない
- プロンプトは次の文面をそのまま使い、`<種類>`、`<手順のファイル>`、`<ディレクトリ>` を埋める。`監査:` の行は notebook のときだけ残し、`<監査の基準のファイル>` と `<走査のスクリプト>` (`${CLAUDE_PLUGIN_ROOT}/skills/kaggle-audit/scripts/scan.py`) を絶対パスで埋める。監査だけを行うもの (`audit` が `needed` で、`mode` が `done`、`unchanged`、`trivial`) では、`監査:` の行の後に `今回は監査だけを行い、分析は書き換えない。` の行を足す。`手元の状況:` の行は、notebook で手元の状況があるときだけ残し、その本文をそのまま続ける。それ以外は行ごと消す。空欄を残さない

```
Kaggle の <種類> を分析し、結果を insights.md に書く。手順とテンプレートは <手順のファイル> にある。最初にそのファイルを読み、それに従うこと。
対象のディレクトリ: <リポジトリのルートの絶対パス>/<ディレクトリ>
監査: 基準は <監査の基準のファイル>、走査のスクリプトは <走査のスクリプト>
手元の状況: <kaggle/kaggle-helper.md の「手元の状況」の本文>
書き終えたら、要点 1 行だけを最終応答として返すこと。監査が「要確認」なら、その場所と理由をもう 1 行で返す。既存の insights.md を直したときは、今回の変化の要点を書く。変化が分析に影響せず、取得: の行だけを書き換えたときは、そう書く。書けなかったときは、その理由を返す。
```

### Step 3: 確かめて報告する

全件が終わったら、Step 2 で分析したディレクトリをすべて引数にして、`pending.py` を 1 回だけ実行する。`mode` が `done` でないものは分析に、`audit` が `needed` のものは監査に失敗している。

次を 1 度だけ報告する。報告する内容はこれですべてである。

- 監査が `要確認` のもの。最初に書く。場所 (セルと行)、コードが何をするか、なぜ不審かを添え、ユーザーが判断するまでそのコードを実行しないことを伝える。無ければ書かない
- 分析した件ごとに、`insights.md` のパスと要点 1 行。監査だけを行ったものは、その件数
- `unchanged` と `trivial` だった件数
- 失敗した件とその理由 (Step 3 で `done` にならなかったもの、`audit` が `needed` のままのもの、`invalid` だったもの)

## Examples

### 取得済みで分析がまだのものをまとめて分析する

```
ユーザ: 取り込んだものを分析して

手順:
1. 引数なしで pending.py を実行し、分析が済んでいないものを出す
2. new、diff、full のものを 1 件ずつ subagent で分析させる。diff のものは changes.diff から読ませる
3. 分析したディレクトリで pending.py を実行して確かめ、要点を報告する
```

### 1 件を取得から分析まで行う

```
ユーザ: /kaggle-analyze https://www.kaggle.com/code/ozertuu/santa-2026-starter-notebook

手順:
1. pending.py が unfetched を返すので、kaggle-fetch で取得し、pending.py をやり直す
2. new なので、references/notebook.md に従って自分で分析し、insights.md を書く
```
