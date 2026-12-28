# c4-diagram

[C4 モデル](https://c4model.com/)でソフトウェアアーキテクチャ図を作成・レビューするプラグイン。
図は Mermaid の `flowchart` で描き、実際に描画した画像を見て、重なりやはみ出しを直す。

## Skills

| Skill | Description |
|-------|-------------|
| [`c4-diagram`](skills/c4-diagram/SKILL.md) | コンテキスト図、コンテナ図、配置図などの作成とレビュー |

## 使い方

```
この設計メモから C4 図を描いて
このリポジトリのアーキテクチャ図を描いて
docs/architecture.md の構成図をレビューして
```

- 指定がなければ、コンテキスト図とコンテナ図の 2 枚を描く
- コードベースから描くときは、要素と矢印ごとに根拠のファイルと行を示し、推測と区別する
- レビューでは、重要な順の指摘と修正版の図を返す

## 描画の確認

`scripts/render.py` は、Markdown 内の Mermaid をヘッドレス Chrome で描画し、PNG に保存する。
Python 3、Chrome または Chromium、ネットワーク接続が必要になる。Mermaid 本体は CDN から読み込み、図の内容は外部に送らない。
これらがない環境でも図は作れるが、描画は確認されない。

## Installation

```
/plugin install c4-diagram@pokutuna-plugins
```

## 出典とライセンス

C4 モデルの考え方は、Simon Brown による [c4model.com](https://c4model.com/) に基づく。
同サイトは [Creative Commons Attribution 4.0 International License](https://creativecommons.org/licenses/by/4.0/) で提供されている。

- [`references/checklist.md`](skills/c4-diagram/references/checklist.md) は [Software architecture diagram review checklist](https://c4model.com/diagrams/checklist) の日本語訳で、補足を加えている
- `SKILL.md` の図と要素の説明は、同サイトの内容を要約し、判定例や Mermaid での書き方などを加えたもの

上の 2 つのファイルは CC BY 4.0 で、それ以外は MIT License で提供する。

このプラグインは Simon Brown および c4model.com とは無関係で、承認を受けたものではない。
