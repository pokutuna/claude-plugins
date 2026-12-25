# kaggle-helper

Kaggle のコンペの discussion と公開 notebook を取り込み、分析とコードの監査の結果を残す Claude Code プラグイン。コードコンペの提出と、オフラインで使う依存の固定も扱う。

## Skills

| Skill | やること | 書くもの |
|-------|----------|----------|
| `kaggle-fetch` | 指定した discussion と notebook を取得して保存する。分析はしない。Sonnet の subagent で動く | `kaggle/` 以下の取得したファイル |
| `kaggle-analyze` | 取得したファイルを読んで分析する。このセッションのモデルで動き、2 件以上なら 1 件ずつ subagent で並列に分析する | `insights.md` |
| `kaggle-audit` | 取り込んだ notebook のコードを監査する。引数を渡すと、取り込みを通らない公開のコード (データセットに同梱のソース、GitHub のリポジトリなど) を監査する | `audit.md` (引数を渡したときは結果を返すだけ) |
| `kaggle-updates` | 開催中のコンペで最近更新されたものを一覧し、未取得と更新ありのものを選んで、`kaggle-fetch`、`kaggle-analyze`、`kaggle-audit` を順に呼ぶ | (呼んだ skill が書く) |
| `kaggle-changed` | 前回確認したときから `insights.md` が変わった資料を一覧する。確認が済んだら印を進める | `kaggle/reviewed.md` (印を進めたとき) |
| `meta-kaggle` | 終了済みのコンペの discussion とチームの情報を、Meta Kaggle のデータセットから検索する | `~/.meta-kaggle/` のデータ |
| `kaggle-code-submit` | コードコンペに、推論コード、依存の wheel、モデルを同梱して提出する。push の前に notebook を検査する | 提出用と deps 用の notebook (assets のスクリプトを使う) |

```
kaggle-updates ── 一覧して選ぶ
   │
   ├─> kaggle-fetch ──── 取得する ──> discussion.md, source.md など
   │
   ├─> kaggle-analyze ── 分析する ──> insights.md
   │
   └─> kaggle-audit ──── 監査する ──> audit.md
```

`kaggle-fetch`、`kaggle-analyze`、`kaggle-audit` は単独でも使える。`kaggle-updates` は一覧と選択だけを行い、取得、分析、監査はそれぞれを単独で実行したときと同じになる。`kaggle-analyze` に未取得のものを渡すと、先に `kaggle-fetch` で取得する。引数なしで実行すると、分析が済んでいないものをすべて分析する。

## 取り直したものの扱い

同じ notebook や discussion を何度も取り直す使い方を前提にしている。

- 「更新あり」になるのは、notebook は版が変わったとき、discussion はコメントが増えたときだけである。votes だけの変化では取り直さない
- 取り直すと、前回分析した取得からの差分が `changes.diff` に残る。分析はこの差分から始め、変わったところだけを `insights.md` に反映する。前回までの記述は残す
- 内容が変わっていないものと、分析に影響しない変化だけのものは、`insights.md` の `取得:` 行だけを書き換える。notebook のタイトル、slug、Markdown セルの中の数字だけの変化と、discussion の votes と順位の表示だけの変化は、`kaggle-analyze` のスクリプトが判定して書き換え、分析の subagent を起動しない。コードのセルが 1 行でも変わっていれば、分析に回す
- `insights.md` の `取得:` 行は、どの取得まで分析したかの記録である。取得したファイルの `取得:` 行と違うものが、分析の対象になる

## コードの監査

公開のコードを手元や Kaggle で実行する前に、明らかに不審なもの (認証情報の読み取り、外部への送信、難読化など) を見つけるための確認である。安全を保証するものではない。

取り込んだ notebook には、分析の `insights.md` とは別に、必ず `audit.md` がある。1 行目に監査の状態と、監査したコードのハッシュが書かれている。

- `未監査`: 当たった行があり、まだ判断していない
- `要確認`: 不審なものがある。理由は `## 判断` の節にある
- `問題なし`: 当たった行を判断し、不審なものが無かった
- `該当なし`: 走査で当たった行が無かった

`kaggle-fetch` が取得のたびにコードを走査して `audit.md` を書き、`kaggle-updates` が取り込みの最後に `kaggle-audit` を呼んで、`未監査` をすべて判断する。`audit.md` の無い古い notebook や、コードが変わった notebook も `未監査` として拾うので、監査していないものが混ざったまま残らない。Markdown セルや出力だけの変化では、やり直さない。

`kaggle-fetch` を単独で使ったときは、`/kaggle-audit` を引数なしで実行すれば、`未監査` のものがまとめて監査される。

## 変わった資料をまとめて確認する

取り込みは 1 日に何度も行い、読むのは後でまとめて、という使い方のために、`kaggle-changed` がある。どの commit の `insights.md` まで確認したかを `kaggle/reviewed.md` に印として残し、それより後に変わった資料だけを一覧する。

- 印が動くのは、確認が済んだと伝えたときだけである。一覧を出しただけでは動かない
- 内容の変わらない取り直しは、変化に数えない
- 比べるのは commit 済みのものだけなので、`kaggle/` を git で管理している必要がある。まだ commit していない変更は、commit した後の一覧に出る

一覧した資料をどう使うか (アイデアの記録に反映するなど) は、この plugin では決めない。リポジトリの skill から呼ぶときは、`--mark <ファイル>` で用途ごとに別の印を持てる。

## コードコンペの提出

`kaggle-code-submit` は、推論コード (Dataset)、依存の wheel (deps notebook)、重み (Kaggle Models)、提出用の notebook の 4 つに分けて、CLI で提出する。

- deps notebook では `assets/build_deps.py` を実行する。イメージに入っているパッケージを制約にして、新しく入るものだけを wheel にし、`kaggle-deps-lock.txt` に固定する。torch などのプリインストールのパッケージを置き換えない
- 提出用の notebook では、最初のセルに `assets/install_deps.py` を貼る。lock と違う版や欠けた wheel があれば、例外で止める
- push の前に `scripts/check_kernel.py` で `kernel-metadata.json` と notebook を検査する
- 採点の再実行に耐えるための規則は、公開されているスキルなどを読んで、`references/rerun.md` に書き直してある。他人のプラグインやライブラリは入れず、実行時にも読まない

詳しくは [オフライン依存の管理](skills/kaggle-code-submit/references/offline-deps.md) と [採点の再実行に耐える](skills/kaggle-code-submit/references/rerun.md) にある。

## 使い方

```
/kaggle-updates                            # 直近 7 日の更新を選んで取り込む
/kaggle-updates 2026-11-18 notebook 取得だけ
/kaggle-updates 2026-11-24T09:00           # 指定した日時以降の更新を取り込む
/kaggle-fetch https://www.kaggle.com/code/<user>/<slug>
/kaggle-analyze                            # 未分析のものをまとめて分析する
/kaggle-audit                              # 取り込んだ notebook のうち、未監査のものを監査する
/kaggle-audit vendor/some-solver           # 持ち込んだコードを、実行する前に監査する
/kaggle-changed                            # 前回の確認から変わった資料を一覧する
/meta-kaggle                               # 終了済みのコンペの上位解法を調べる
/kaggle-code-submit kaggle/sub             # 提出用の notebook を検査し、push と提出に進む
```

`kaggle-updates` は、候補が 10 件を超えると上位 10 件を選ぶ。discussion は votes 順に選び、notebook は公開スコア上位と votes 上位から交互に選ぶ。votes がそのコンペの 20 位以上のものは、10 件を超えても加える (上限 30 件)。

## 手元の状況を伝える

分析は、対象のディレクトリのファイルだけを読んで行い、リポジトリのほかの場所 (wiki、記録、データなど) は読まない。notebook の参考度を、自分たちの取り組みに照らして決めさせたいときは、`kaggle/kaggle-helper.md` の `## 手元の状況` に書いておく。`kaggle-analyze` がこの節の本文を、分析の依頼に添えて渡す。ファイルが無ければ、参考度は notebook の内容だけで決まる。

書くのは、参考度を決めるのに要ることだけにし、20 行以内に収める。分析のたびに渡されるので、長いとそのぶん消費が増える。スクリプトや skill は書き換えないので、状況が変わったら自分で直す。

```markdown
## 手元の状況

- 最良の公開スコア: 128,350 (2026-11-24)。公開の解の統合に、自前の局所探索を重ねている
- 効かなかったこと: 公開の解どうしの継ぎ合わせ (CP-SAT で、短くならないことを確かめた)
- 知りたいこと: 最初の target までの命令を減らす手法、GPU を使う探索の計算量の目安
```

`kaggle/kaggle-helper.md` は、kaggle-helper の設定を置く場所でもある。ほかの設定は、今後ここに節を足して置く。

## 保存先

実行したリポジトリの `kaggle/` 以下に保存する。

```
kaggle/
  kaggle-helper.md         # 手元の状況。ユーザーが書く。無くてもよい
  reviewed.md              # どこまで確認したかの印。kaggle-changed で印を進めると書かれる
  discussions/<ID>_<タイトル>/
    discussion.md          # 本文とコメント
    insights.md            # 分析
    changes.diff           # 前回分析した取得からの差分
  notebooks/<KERNEL ID>_<SLUG>/
    <SLUG>.ipynb           # notebook
    kernel-metadata.json   # kernel id とデータソース
    source.md              # 出力を除き、長い行とセルを切り詰めたコード
    comments.md            # コメント
    audit.md               # コードの監査の状態、判断、走査で当たった行
    listing.json           # kaggle-updates の一覧で読んだ版、スコア、実行日時
    outputs/               # 実行の出力とログ。--outputs を付けたときだけ (git 管理外)
    insights.md            # 分析
    changes.diff           # 前回分析した取得からの差分
```

notebook のディレクトリは kernel id で探すので、作者がタイトルを変えて slug が変わっても、同じディレクトリに保存する。名前の slug は最初に取得したときのままである。

notebook の出力は、`kaggle-fetch` に `--outputs` を付けたとき (`kaggle-updates` では `出力も`) だけ、`kaggle kernels output` で取得する。同じ名前のファイルは上書きし、前回の実行にだけあったファイルは残る。

ページは、ログインしていないヘッドレスのブラウザで読む。参加者だけが見られる discussion などを取るときは、`--extension` を付けると、Playwright の拡張機能を通してユーザーの Chrome で読む。

## Prerequisites

- kaggle CLI (`pip install kaggle`): 認証済みであること
- playwright-cli: 一覧、discussion のページ、notebook のコメントの取得に使う
- uv: Python スクリプトの実行に使う

## Installation

```
/plugin install kaggle-helper@pokutuna-plugins
```
