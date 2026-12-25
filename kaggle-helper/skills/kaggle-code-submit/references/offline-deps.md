# オフライン依存の管理

提出の採点はインターネットの無いコンテナで、保存した notebook をもう一度実行する。依存はすべて事前に持ち込む。ここでは、何がどう壊れるかと、`assets/` のスクリプトがそれをどう防ぐかを書く。

## 壊れ方と対策

| 壊れ方 | 原因 | 対策 |
|---|---|---|
| ある日突然 import できない、挙動が変わる | Kaggle のイメージは約 2 週間ごとに更新される。提出 notebook が最新のイメージで動き、wheel を作ったときのイメージと食い違う | deps と提出の両方を同じイメージに固定する (Session options の Environment を元の環境にする、または `docker_image`)。上げるときは deps を作り直してから一緒に上げる |
| torch などプリインストールのパッケージが別の版に置き換わる | `pip download` はイメージに入っているものを考慮せず、依存をすべて落とす。Dependency Manager も同じで、制約ファイルを使わない | イメージの `pip list --format=freeze` を制約にして、新しく入るものだけを特定する (`build_deps.py`) |
| wheel が肥大化する | 同上。torch や CUDA ライブラリまで落ちる | 同上。追加分だけを `--no-deps` で落とす |
| オフライン側でビルドに失敗する | sdist しか無いパッケージは、インストール時に setuptools などを取りに行く | deps 側で `pip wheel --no-deps` を使い wheel にしておく |
| GPU 拡張 (flash-attn、vLLM など) が ABI エラー | torch、CUDA、Python の版の組み合わせが合わない | 提出と同じ GPU とイメージの deps notebook で wheel を作る。既製の wheel を使うなら 3 つの版を合わせ、入れた後に import まで確かめる |
| 欠けた wheel に気づかず、劣化した処理で提出される | ImportError を try で握りつぶして fallback している | `install_deps.py` は件数、版、`pip check` の新しい問題のどれかがあれば例外で止める |
| deps の版が勝手に進む | `kernel_sources` は常に最新版を指す | deps を Dataset にしてエディタのサイドバーで版を Pin する。または、依存のリストが変わるたびに別名の deps notebook を作る |
| CPU と GPU で入るものが違う | CPU 用と GPU 用でイメージが別 | deps と提出のアクセラレータを揃える |

## 手順 (`assets/build_deps.py`)

1. deps notebook を、提出 notebook と同じアクセラレータ、同じ Environment で作り、internet を on にする。
2. `pip list --format=freeze` でイメージの状態を `base-freeze.txt` に残す。`pip check` が最初から出す問題も `base-pip-check.txt` に残す (Kaggle のイメージは最初からいくつか出す)。
3. `base-freeze.txt` を制約にして `pip install --dry-run --report report.json` を実行する。入っているパッケージは report に出ず、制約によってイメージの版のまま残る。要求がイメージの版と合わなければ、ここで失敗する。置き換えてよいものだけ `ALLOW_UPGRADE` に書く。
4. report の `install` を `kaggle-deps-lock.txt` に `name==version` で書き出す。これが追加分の完全なリストになる。
5. 追加分だけを `pip download --no-deps` で落とし、git などの直接指定は `pip wheel --no-deps` で wheel にする。sdist も wheel にする。
6. 同じ notebook で `pip install --no-index --no-deps wheels/*.whl` を実行し、`pip check` が新しい問題を出さないことを確かめる。

提出 notebook では `assets/install_deps.py` を最初のセルに置く。`/kaggle/input` の下から `kaggle-deps-lock.txt` を探し、wheel を入れ、lock との照合と `pip check` を行う。

この流れ (イメージを制約にした dry-run、`--no-deps` での取得、オフラインでの導入、sdist の wheel 化、衝突の検出) は pip 26.2 の venv で確かめた。Kaggle の上ではまだ確かめていない。

## Dependency Manager を使う場合

Kaggle の Dependency Manager (エディタの Add-ons → Install Dependencies) でも、internet 無しの提出に依存を持ち込める。commit のたびに wheel とインストールスクリプトの入った notebook が自動で付き、本体の前に実行される。

- 書けるのは `pip install` の行だけで、`-r` も uninstall も使えない。
- 各行を `pip download` に変換して取得し、実行時は各行をそのまま `pip install` する。制約は使わないので、プリインストールのパッケージが置き換わることがある。`bitsandbytes==0.45.5` が torch 2.6.0 を 2.7.0 に置き換えた報告がある。主要なパッケージは同じ行で版を固定する (`pip install pkg torch==<イメージの版>`)。
- Save and Run が終わる前に提出すると ModuleNotFoundError になった報告がある。終わってから提出する。
- 外部 URL の wheel は、提出時にタイムアウトした報告がある。

手軽だが、上の対策の多くが効かない。依存が少なく、プリインストールのパッケージに触らないときに向く。

## 出典

- [Kaggle Notebooks のドキュメント](https://www.kaggle.com/docs/notebooks#modifying-a-notebook-specific-environment): イメージの更新頻度、Environment の固定、Dependency Manager
- [Kaggle Packages のドキュメント](https://www.kaggle.com/docs/packages): Dataset の版の Pin
- [Package Collection Script](https://www.kaggle.com/code/packagemanager/package-collection-script/notebook): Dependency Manager の実体
- [Introducing Package Manager](https://www.kaggle.com/discussions/product-announcements/532336) とそのコメント
- [2kkkkk のメモ](https://2kkkkk.github.io/OneNotes/Kaggle/Drawing%20with%20llms/给kaggle的反馈.htm): Dependency Manager が torch を置き換えた例
- [yassineAlouini/kaggle-tools](https://github.com/yassineAlouini/kaggle-tools) のコミット `b7ecbf8` (2026-12-03): 欠けた wheel を例外にする、版をイメージに合わせる
- [carlesoctav/mykaggle](https://github.com/carlesoctav/mykaggle): イメージに入っているものを除いた wheelhouse

どの資料も実行時には参照しない。`assets/` のスクリプトは、これらを読んだうえで自分たちで書いたものである。
