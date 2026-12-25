---
name: kaggle-code-submit
description: Kaggle のコードコンペ (インターネット無効の notebook 提出) に、推論コード、依存の wheel、モデルを同梱して、再現できる形で提出する。deps notebook でイメージに無いパッケージだけを固定して持ち込み、提出 notebook を push 前に検査し、CLI で提出する。"コードコンペに提出", "オフライン提出", "deps を作る", "wheel を同梱", "kernel push", "kaggle-code-submit" などで起動。
compatibility: kaggle CLI (認証済み、コードコンペの提出には 1.7.3 以降、--wait には 2.2.5 以降)、uv が必要
argument-hint: "[提出 notebook のディレクトリ]"
allowed-tools:
  - "Bash(uv run ${CLAUDE_PLUGIN_ROOT}/skills/kaggle-code-submit/scripts/check_kernel.py *)"
  - "Bash(kaggle kernels status *)"
  - "Bash(kaggle kernels output *)"
  - "Bash(kaggle datasets status *)"
  - "Bash(kaggle competitions submission-limits *)"
  - "Bash(kaggle competitions submissions *)"
  - Read
  - Edit
  - Write
user-invocable: true
---

# kaggle-code-submit Skill

コードコンペの提出を、4 つの資産に分けて CLI で回す。smly の「効率的なコードコンペティションの作業フロー」(2024-10) の構成に、その後に入った CLI の機能と、オフライン依存の固定を足したもの。

引数: $ARGUMENTS

## 構成

| 資産 | 種類 | 中身 |
|---|---|---|
| codes | Dataset | 推論コード。`kaggle datasets version -p codes -m "<git sha>" -r zip` で上げる |
| deps | notebook (internet on) | `assets/build_deps.py` を実行し、wheel と lock を出力する |
| models | Kaggle Models | 重み。`model_sources` に `owner/model/framework/variation/<version>` まで書いて固定する |
| sub | notebook (internet off) | 提出用。上の 3 つを付けて推論だけ行う |

リポジトリに既に別の構成があれば、それに従う。ディレクトリ名は問わない。

## 手順

### Step 1: sub の kernel-metadata.json を整える

- `enable_internet` は false と明記する
- `competition_sources` にコンペを入れる
- `machine_shape` で GPU を明記する (例 `NvidiaTeslaT4`)。P100 は廃止され、T4 に振り替えられる
- deps と同じイメージに固定する (エディタの Session options の Environment を元の環境にする、または `docker_image`)
- `id` の slug は title から作られるものと一致させ、title は 50 文字以内にする
- ipynb には `metadata.kernelspec` を入れる

### Step 2: deps を作る

[オフライン依存の管理](references/offline-deps.md) を読み、`assets/build_deps.py` を deps notebook の唯一のセルにする。`REQUIREMENTS` に追加のパッケージを書く。イメージにあるパッケージは落とさず、版も変えない。置き換えが要るものだけ `ALLOW_UPGRADE` に書く。

deps notebook のアクセラレータとイメージは sub と揃える。

### Step 3: sub の最初のセルに依存の導入を置く

`assets/install_deps.py` の中身を、sub の最初のセルにそのまま貼る。どの import よりも前に置く。lock と違う版、欠けた wheel、`pip check` の新しい問題があれば例外で止まる。

### Step 4: 推論コードを再実行に耐える形にする

- 入力のパスは直書きせず、探して解決する。コンペのデータの下を再帰的に走査しない
- `KAGGLE_IS_COMPETITION_RERUN` で採点のための再実行を判定する
- `HF_HUB_OFFLINE=1` を設定し、Hugging Face のモデルは `local_files_only=True` で読む
- `submission.csv` を早めに書き、段階ごとに上書きする
- 制限時間の 10〜15% を残して打ち切る
- 捕まえない例外は、原因の出ない Scoring Error になる。任意の段階は try で包み、失敗をログに出す

`kaggle-tools` プラグインが入っていれば、その `kaggle-code-competitions` skill に従う。Step 4 の項目の根拠と補助のライブラリがある (下の「併用するもの」)。

### Step 5: push の前に検査する

```bash
uv run ${CLAUDE_PLUGIN_ROOT}/skills/kaggle-code-submit/scripts/check_kernel.py <sub のディレクトリ>
uv run ${CLAUDE_PLUGIN_ROOT}/skills/kaggle-code-submit/scripts/check_kernel.py --role deps <deps のディレクトリ>
```

ERROR が出たら直す。WARN は理由を読んで、直すか、直さない理由をユーザーに伝える。

### Step 6: 上げる順番を守って push する

1. codes と models を先に版上げする。`kaggle datasets status <owner>/<slug>` で準備ができてから次に進む。kernel は push の時点の最新版を付ける
2. deps を変えたときは deps を push し、完了を待つ
3. `kaggle kernels push -p <sub>` を実行する。push はユーザーの了承を得てから行う (GPU の枠を使い、実行中の run を止める)
4. `kaggle kernels status <owner>/<sub>` で COMPLETE を待ち、`kaggle kernels output <owner>/<sub> -p <dir>` でログを読む。`ImportError`、`FileNotFoundError`、fallback の跡が無いことを確かめる

### Step 7: 提出する

1. `kaggle competitions submission-limits <comp>` で残りの回数を見る
2. ユーザーの了承を得てから提出する。提出は 1 回ごとに枠を使う

   ```bash
   kaggle competitions submit <comp> -k <owner>/<sub> -v <版> -f submission.csv -m "<git sha>" --wait
   ```

   `-k`、`-v`、`-f` は 3 つ揃えて渡す。`-f` は notebook の出力のファイル名である
3. 失敗の理由が CLI に出ないとき (COMPLETE でスコアが空など) は、Web の Submissions のページで見るようユーザーに伝える
4. コードの SHA、deps の lock、モデルの版、kernel の版、スコアを 1 行の記録に残す

## してはいけないこと

- 提出を自動で再試行しない
- オンラインの `pip install` を sub に残さない
- 提出済みの kernel が付けている Dataset を、確かめずに版上げしない
- Kaggle Secrets を前提にしない。CLI で push するたびに紐付けが外れる
- 実行中の run があるのに push しない。新しい push は実行中の run を止める

## 併用するもの

- [yassineAlouini/kaggle-tools](https://github.com/yassineAlouini/kaggle-tools) (MIT) の `kaggle-code-competitions` skill。AIMO3、BirdCLEF 2026 などの失敗から作られた、再実行に耐えるための規則と補助ライブラリ (`kaggle_tools`、`kt check`) がある。複製せずプラグインとして入れる: `/plugin marketplace add yassineAlouini/kaggle-tools` の後に `/plugin install kaggle-tools@kaggle-tools`。その skill の「既定の GPU は P100」という記述は古く、今は T4 に振り替えられる
- Kaggle 公式の CLI の skill ([Kaggle/kaggle-cli の skills/](https://github.com/Kaggle/kaggle-cli/tree/main/skills))。コマンドの書式はこれと `kaggle <command> --help` を正とする

## Examples

```
/kaggle-code-submit                       # 手順に沿って、足りないものを確かめながら進める
/kaggle-code-submit kaggle/sub            # sub を検査してから push と提出に進む
「deps を作り直して」                       # Step 2 だけを行う
```
