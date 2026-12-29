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
新しく入る人向けに、このシステムの構成を説明するページを作って
スライドに貼るコンテナ図がほしい
docs/architecture.md の構成図をレビューして
```

- 指定がなければ、コンテキスト図とコンテナ図の 2 枚を描く
- 図は依頼に合わせて、返答に載せる Mermaid、文書への書き込み、解説付きの Markdown ページ、PNG または SVG の画像のどれかで渡す
- 図には確かめられた事実だけを描き、確かめられなかったものは図の外に書く
- コードベースから描くときは、要素と矢印ごとに根拠のファイルと行を示す
- レビューでは、重要な順の指摘と修正版の図を返す

## 描画の確認と画像の出力

[merman](https://github.com/Latias94/merman) の CLI を使う。ブラウザもネットワーク接続も要らず、図の内容は外部に送らない。

```bash
brew install merman-cli
```

macOS 以外では、[merman-cli のインストール方法](https://github.com/Latias94/merman/tree/main/crates/merman-cli#install)を参照する。
入っていなくても Mermaid の図は作れるが、描画は確認されず、画像も出力できない。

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
