# 採点の再実行に耐える

提出すると、保存した notebook がインターネットの無い新しいコンテナで、隠しテストに対してもう一度実行される。対話の実行や Save で通っても、再実行で落ちることがある。ここに、その落ち方と避け方をまとめる。

## 再実行の環境

- `KAGGLE_IS_COMPETITION_RERUN=1` が設定される。インターネットは無く、環境は毎回まっさら
- 捕まえない例外は、トレースバックの無い Scoring Error になる。素の `assert` も同じ
- 隠しテストは公開のサンプルより大きいことが多い。時間は本番の件数で見積もる

## 入力のパス

マウントの形はノートブックとスクリプトで違い、時期によっても変わった。直書きせず、候補を順に探し、見つからなければ試した候補をすべて出して止める。

| 対象 | 候補 |
|---|---|
| コンペのデータ | `/kaggle/input/competitions/<slug>/`、`/kaggle/input/<slug>/` |
| Dataset | `/kaggle/input/datasets/<owner>/<slug>/`、`/kaggle/input/<slug>/` |
| Model | `/kaggle/input/models/<owner>/<model>/<framework>/<variation>/<version>/`、`/kaggle/input/<model>/<framework>/<variation>/<version>/` |
| 書き込み先 | `/kaggle/working/` (と `/kaggle/tmp`) |

`/kaggle/input` の下を再帰的に走査しない。コンペのデータが 10 万件規模だと、それだけで数分かかる。

## 提出ファイル

- `/kaggle/working/submission.csv` (コンペが指定する形式) に書く。無いと提出のボタンが押せない
- 段階ごとに書く。まず事前分布などの最低限の予測で書き、段階が終わるたびに上書きする。後の段階で落ちても、時間切れになっても、採点できるファイルが残る。上書きは一時ファイルに書いてから置き換える
- 行の順序と列は `test.csv` の ID から作り、`sample_submission.csv` の列と照らす。行ごとに代入するループは件数の 2 乗の時間がかかることがあるので、まとめて組み立てる

## 握りつぶしの罠

任意の段階は try で包み、失敗しても先に進めるようにする。ただし、握りつぶした失敗に気づかないと、劣化した予測で提出してしまう。wheel が欠けて ImportError を捕まえ、一様な予測を書いて 0.5 になった例がある。

- 握りつぶすときは、何が失敗して何で代えたかを必ずログに出す
- Save の実行のログで `ImportError`、`FileNotFoundError`、代替の跡を探してから提出する
- 依存の導入は握りつぶさず、`assets/install_deps.py` のように例外で止める

## 時間

- 制限時間の 10〜15% を残す。採点のマシンによって速さが違い、同じコードが一度通って次は時間切れになることがある
- 打ち切りの判断は測った経過時間で行う。推測の値で決めた打ち切りが毎回発動し、いちばん効く段階を落としていた例がある
- 準備にかかる時間 (モデルの読み込みなど) と、1 件あたりの時間を分けて測る

## GPU とメモリ

- `machine_shape` で GPU を明記する。P100 は廃止され、T4 に振り替えられる。現行の torch は P100 の世代向けのカーネルを持たない
- GPU で学習したモデルをそのまま pickle で持ち込まない。重みや配列で持ち込み、実行時のデバイスで読み込む
- メモリ不足で強制終了されると、例外として捕まえられない。大きいモデルの CPU での代替は、段階ごと飛ばす

## 止まらないカーネル

`multiprocessing.Pool` の初期化関数が例外を出すと、ワーカーが作り直され続け、GPU の枠を何時間も使い続けることがある。

- プールを作る前に、初期化に要るものを確かめる
- ワーカーの初期化で例外を捕まえて保存し、タスクの関数から親に投げ直す。初期化関数の戻り値は捨てられる
- リハーサルでは `faulthandler.dump_traceback_later(秒, exit=True)` を仕掛け、`finally` で `faulthandler.cancel_dump_traceback_later()` を呼んで外す

## 他の notebook の出力

- `kernel_sources` で付けた notebook の出力は、その notebook の最後の実行の時点で固まっている。隠しテストに対して再計算されない。他の notebook の予測を混ぜる作りにしない。混ぜるなら、両方の処理を提出 notebook の中で実行する
- wheel、トークナイザ、重みのような静的なものは `kernel_sources` でよい
- notebook を `dataset_sources` に書くとマウントされない。種類に合った欄に書く

## リハーサル

新しいモデルを提出する前に、train の一部をテストの形に並べ直した偽の入力で、提出 notebook を通して実行する。

- 偽の入力は、明示的な設定で選んだときだけ使う。提出する版では無効にしておく
- 大きい件数のものを含め、準備と 1 件あたりの時間を分けて測り、隠しテストの件数での時間を見積もる
- 予測は、手元で同じアンサンブルを実行した結果と比べる。OOF とは比べない。fold のモデルはそのデータの一部で学習しているので、OOF とは本来ずれる
- 比べるときの許容差は、自分のパイプラインで測って決める

## 大きい出力

数 GB の出力のダウンロードは途中で切れることがある。大きさとチェックサムを確かめてから使う。

## 出典

この節は、次の資料を読み、自分たちの言葉で書き直したものである。どの資料も実行時には参照しない。

- [yassineAlouini/kaggle-tools](https://github.com/yassineAlouini/kaggle-tools) の `skills/kaggle-code-competitions/SKILL.md`、コミット `b7ecbf8` (2026-12-03)、MIT ライセンス。AIMO3、BirdCLEF 2026、RSNA Knee 2026 などでの失敗例
- [Kaggle/kaggle-cli](https://github.com/Kaggle/kaggle-cli) の `skills/references/kernels.md`: 廃止されたアクセラレータの振り替え
- [Qiita: Kaggleのコード提出入門](https://qiita.com/atsushi11o7/items/ed451092350f227fdc84): 隠しテストの失敗の理由が CLI に出ないこと
