# prompts

定型プロンプトを skill として置き、`/prompts:<name>` で現在のセッションに差し込む Claude Code プラグイン。
Anthropic 公式のモデル別プロンプトガイドからの抜粋のほか、出典を問わず手元で使い回すプロンプトを置く。

## Skills

| Skill | Description |
|-------|-------------|
| [`prompts-discovery`](skills/prompts-discovery/SKILL.md) | 求める振る舞いや困っている挙動に合うプロンプトを、このプラグインの skill から探して提案する |

以下の skill は `disable-model-invocation: true` で、ユーザーが呼び出したときだけ働く。本文は出典のプロンプトを原文の言語のまま載せている。`report-like-git-commit` は、出典のプロンプトに複数の報告の並べ方を書き足している。`find-implicit-state-machines` は、見つけた状態機械の報告の仕方と、明示的にすべきかの判断を書き足している。

### Claude Fable 5.2

出典: [Prompting Claude Fable 5.2](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2)

| Skill | Description |
|-------|-------------|
| [`fable-5-2-finish-the-whole-task`](skills/fable-5-2-finish-the-whole-task/SKILL.md) | 作業が残っているのにターンを終える、続けるか尋ねて止まる、ありふれたエラーで止まる、を減らす |
| [`fable-5-2-say-who-owns-the-code`](skills/fable-5-2-say-who-owns-the-code/SKILL.md) | コードの所有者は自分だと伝え、重複の統合など構造の改善をさせる。頼んでいない変更や token が増える |
| [`fable-5-2-signal-intent`](skills/fable-5-2-signal-intent/SKILL.md) | 着手前に一行で予告し、作業中は短く報告し、最後にそれだけで読める要約を書かせる |
| [`fable-5-2-make-reports-easy-to-follow`](skills/fable-5-2-make-reports-easy-to-follow/SKILL.md) | 作業を見ていない読者に向けて、結論を先に、平易な短文で報告を書かせる |

### Claude Opus 5.6

出典: [Prompting Claude Opus 5.6](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6)。`limit-testing` と `critique-and-refine` は公式ブログの [Getting the most out of Opus 5.6](https://claude.dev/blog/getting-the-most-out-of-opus-5-6/)

| Skill | Description |
|-------|-------------|
| [`opus-5-6-keep-research-focused`](skills/opus-5-6-keep-research-focused/SKILL.md) | 調査で読む量を絞り、必要な箇所だけを狭く検索させる。コーディングでは使わない |
| [`opus-5-6-progress-updates`](skills/opus-5-6-progress-updates/SKILL.md) | 着手前に計画を伝え、大きな区切り、計画変更、遅い処理の開始時に短く報告させる。Sonnet 5.6 のガイドにも同じプロンプトがある |
| [`opus-5-6-reduce-unnecessary-check-ins`](skills/opus-5-6-reduce-unnecessary-check-ins/SKILL.md) | 軽微な副作用や他のエージェントの警告で止まらず、頼んだ作業を終わらせる。他の指示に従いにくくなることがある |
| [`opus-5-6-speed-up-slow-commands`](skills/opus-5-6-speed-up-slow-commands/SKILL.md) | 遅いコマンドを、検査を減らさずに分割、並列化して早く終わらせる |
| [`opus-5-6-full-detail-in-written-work`](skills/opus-5-6-full-detail-in-written-work/SKILL.md) | レビューや調査の文書で、論点を省かずに書かせる。出力が長くなり token が増える |
| [`opus-5-6-limit-testing`](skills/opus-5-6-limit-testing/SKILL.md) | 変更箇所のテストと全体のテストを 1 回ずつに抑え、頼んでいない作業は一覧に留めさせる |
| [`opus-5-6-critique-and-refine`](skills/opus-5-6-critique-and-refine/SKILL.md) | 動く初版の後、見た目の確認と修正を重ね、サブエージェントの批評を受けてもう一巡させる。時間がかかる |

### Claude Sonnet 5.6

出典: [Prompting Claude Sonnet 5.6](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-sonnet-5-6)

| Skill | Description |
|-------|-------------|
| [`sonnet-5-6-limit-questions`](skills/sonnet-5-6-limit-questions/SKILL.md) | 不明点は妥当な案を選んで進め、何を選んだかを報告させる。聞くべき場面で推測したり、頼んでいない編集をしたりしやすくなる |
| [`sonnet-5-6-limit-questions-and-changes`](skills/sonnet-5-6-limit-questions-and-changes/SKILL.md) | `limit-questions` に加えて、変更を頼んだことを満たす最小限にし、ほかの変更は提案に留めさせる。小さな修正も省かれることがある |
| [`sonnet-5-6-limit-long-web-research`](skills/sonnet-5-6-limit-long-web-research/SKILL.md) | Web 検索を少数ずつに抑え、各論点によい出典が揃ったら答えを書かせる |
| [`sonnet-5-6-complete-final-reports`](skills/sonnet-5-6-complete-final-reports/SKILL.md) | 作業報告に、すべての変更と、失敗、仮定、未読、未検証の重要事項を書かせる。報告は長くなる |

### Claude Opus 5.5

出典: [Prompting Claude Opus 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-5)

| Skill | Description |
|-------|-------------|
| [`opus-5-5-unattended-agentic-runs`](skills/opus-5-5-unattended-agentic-runs/SKILL.md) | 途中で止まる 4 つの終わり方を名指しで禁止し、無人で最後まで走らせる。人が応答できる場面では使わない |
| [`opus-5-5-explore-context-in-multi-app-workflows`](skills/opus-5-5-explore-context-in-multi-app-workflows/SKILL.md) | 手を動かす前に、タスクが明示していない資料も含めて関係しそうなものを広く調べさせる |
| [`opus-5-5-time-signals`](skills/opus-5-5-time-signals/SKILL.md) | 時間が大事だと伝え、避けられる時間を使わず並列に進めさせる |
| [`opus-5-5-frontend-design-defaults`](skills/opus-5-5-frontend-design-defaults/SKILL.md) | フロントエンドの既定スタイルを名指しで禁止する。引数で禁止するスタイルを足せる |

### その他

| Skill | Description | 出典 |
|-------|-------------|------|
| [`read-for-inspiration`](skills/read-for-inspiration/SKILL.md) | 方向性を決める前に本やエッセイを読ませ、そこから着想を得させる | [@fabianstelzer](https://x.com/fabianstelzer/status/2121876478304415929) |
| [`report-like-git-commit`](skills/report-like-git-commit/SKILL.md) | 報告を Git コミットのように端的に書かせ、複数の報告は冒頭に各報告の1行目を並べさせる | [@knshtyk](https://x.com/knshtyk/status/2124768808686727170) |
| [`review-whole-project`](skills/review-whole-project/SKILL.md) | プロジェクト全体を点検させ、確信のある問題は直させ、残りは一覧させる | [@alexalbert__](https://x.com/alexalbert__/status/2119884951550386671) |
| [`find-implicit-state-machines`](skills/find-implicit-state-machines/SKILL.md) | 暗黙の状態機械をアプリ全体から洗い出させ、到達できる矛盾した状態と、明示的にすべきかを報告させる。コードは直さない | [@steveruizok](https://x.com/steveruizok/status/2116552016218710389) |

## Installation

```
/plugin install prompts@pokutuna-plugins
```
