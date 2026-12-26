# Claude Code と Codex の hook の挙動

ターミナルのペインで動く Claude Code と Codex の状態を、hook で外部から把握できるかを調べた記録である。2026-12-23 に macOS 上で実際に動かして観測したことと、公式ドキュメントに書かれていることを分けて示す。

## 調査の条件

イベントを調べた試行の条件は次のとおりである。待機中のセッションを起こす試行の条件は、該当する節に書く。

| 項目 | Claude Code | Codex |
|---|---|---|
| バージョン | 2.1.356 | 0.179.0 |
| モデル | haiku | gpt-6.3-astra (effort は low) |
| 権限 | `--permission-mode default` | `-s read-only -a on-request`、ユーザー設定で `approvals_reviewer = "auto_review"` |
| hook の登録方法 | `--settings` で JSON ファイルを渡す | `-c` で設定を渡し、`--dangerously-bypass-hook-trust` を付ける |
| 試行回数 | 1 回 | 4 回 |

どちらも `rex split` で開いたペインで、最初のプロンプトを引数に付けて対話モードで起動した。hook には、受け取った JSON の一部と環境変数を時刻付きでファイルに追記するスクリプトを登録した。

## 観測した結果

### 届いたイベント

シェルコマンドの実行を 1 回依頼したときのイベントは次のとおりである。時刻は、最初のイベントからの経過秒数で示す。

| イベント | Claude Code | Codex |
|---|---|---|
| `SessionStart` | 0 秒 | 0 秒 |
| `UserPromptSubmit` | 0 秒 | 0 秒 |
| `PermissionRequest` | 2 秒 | 6 秒 |
| `PostToolUse` | 32 秒 | 9 秒 |
| `Stop` | 33 秒 | 12 秒 |
| `SessionEnd` | 39 秒 (ペインを閉じたとき) | 届かなかった |

`PermissionRequest` から `PostToolUse` までの間、Claude Code の画面には承認を求めるダイアログが、Codex の画面には自動レビュー中であることを示す `Reviewing approval request` が表示されていた。Codex では、人が操作しなくても `PermissionRequest` が発火し、そのまま実行に進んだ。

`Interrupt` の hook は Codex にだけ登録したが、中断の操作はしていない。Claude Code の `StopFailure` と `Notification` は登録していない。

### hook が受け取る値

- `Stop` の `last_assistant_message` には、どちらも最後の返答の本文が入っていた
- Claude Code の `Stop` の `background_tasks` は空の配列だった。バックグラウンド作業がある場合は「バックグラウンドのサブエージェント」を参照
- ペインの起動時に設定した環境変数と、Rex が設定する `REX_BLOCK` は、どちらの hook からも読めた

### hook を実行するプロセス

Claude Code と、`--no-daemon` を付けずに起動した Codex について、hook の親プロセスを調べた。どちらも、ペインで動いているエージェント本体のプロセスだった。

Codex には共有のバックグラウンドサーバー (daemon) があり、調査中も動いていたが、hook はそこからは実行されなかった。このときは `-c` などのオプションを付けていた。`-m` だけを付けて起動した場合は daemon から実行された (「Codex の `hooks.json` に登録した hook」を参照)。

### サンドボックス

Codex を read-only のサンドボックスで動かした場合も、hook のスクリプトは作業ディレクトリの外にあるファイルへ書き込めた。

### ペインを閉じたとき

`rex block close` でペインを閉じると、Claude Code では `SessionEnd` が届いた。Codex では 4 つのペインを閉じたが、どれからも届かなかった。

別の試行で、`codex app-server` を起動し、`codex --remote` で接続した Codex (gpt-6-luna) のペインを閉じた。このときは、サーバーに残ったセッションの `SessionEnd` が 62 秒後に届いた。`reason` は `other` だった。普段の daemon では試していない。

### 起動中の Codex への追加の指示

`codex queue --thread <セッション ID> --message <本文>` を実行すると、`--no-daemon` で起動して入力待ちになっていた TUI が、送った本文を新しい指示として処理した。このときも `UserPromptSubmit` と `Stop` が届いた。

### 待機中のセッションを外部から起こす

Claude Code (haiku) と Codex (gpt-6-luna、`-s workspace-write`、`--no-daemon`) を 2 つずつ起動し、入力待ちのセッションに外部からメッセージを届けた。

| 項目 | Claude Code | Codex |
|---|---|---|
| 方法 | `asyncRewake` を付けた hook を `SessionStart` と `Stop` に登録し、メッセージのファイルができたら終了コード 2 で終わらせる | `codex queue` で送る |
| 届いてからターンが始まるまで | 1 秒以内 | 約 4〜10 秒 |
| `UserPromptSubmit` の `prompt` | `<task-notification>` と `<system-reminder>` に囲まれた本文 | 送った本文そのまま |
| `Stop` の `last_assistant_message` | メッセージへの返答 | メッセージへの返答 |
| 作業中に届けた場合 | 実行中のターンが終わったあと、次のターンで処理した | 同じ |
| 入力欄に書きかけの文がある場合 | ターンが始まり、文は残った | 同じ |

Claude Code では、続けて 2 回目以降のメッセージも処理し、前の返答の内容を踏まえて答えた。画面には `Stop hook feedback` と表示され、メッセージの本文は表示されなかった。同じ hook をプラグインの `hooks/hooks.json` に書き、`--plugin-dir` で読み込んだ場合も動いた。

作業中の Claude Code に届けた試行では、待ち受けの hook が `Stop` で起動し直すまで、メッセージはファイルのまま残っていた。待ち受けの hook が動いている状態で、作業中に終了コード 2 を返した場合の挙動は試していない。

### 作業中の入力

Claude Code (haiku) と Codex (gpt-6-luna) に時間のかかるコマンドを実行させ、その間にペインへ追加の指示を入力した。どちらも、ターンの途中で `UserPromptSubmit` がもう一度届き、`Stop` は最後に 1 回だけ届いた。Codex では、2 つの `UserPromptSubmit` と `Stop` の `turn_id` が同じだった。

### バックグラウンドのサブエージェント

Claude Code (haiku) に、バックグラウンドのサブエージェントを起動してすぐにターンを終えるよう指示した。

- 最初の `Stop` の `background_tasks` に、`type` が `subagent`、`status` が `running` の項目が入っていた
- サブエージェントが終わると、結果を `<agent-message>` で囲んだ `prompt` で `UserPromptSubmit` が届き、次のターンが始まった。そのターンの `Stop` では `background_tasks` が空だった
- 実行中のサブエージェントをユーザーが `ctrl+x ctrl+k` で止めると、停止を知らせる通知で次のターンが始まり、`Stop` が届いた

2026-12-26 に Claude Code 2.1.358 (haiku) で、`description` を付けたシェルをバックグラウンドで動かしたままターンを終えさせた。`Stop` の `background_tasks` には、`type` が `shell` で、付けた `description` を持つ項目だけが入っていた。同時に動いていた tincan の待ち受けの hook は入っていなかった。

### 待ち受けで始まったターンの `stop_hook_active`

Claude Code (haiku) で、`Stop` に登録した `asyncRewake` の hook から始まったターンの `Stop` では、`stop_hook_active` が最初から `true` だった。ユーザーの入力で始まったターンでは `false` だった。別の `Stop` hook がターンを続けさせた場合は、続ける前と後の 2 回 `Stop` が届いた。

### 中断とエラー

- 作業中に `esc` で中断すると、Claude Code (haiku) と Codex (gpt-6-luna) のどちらでも `Interrupt` が届いた
- Codex で、モデルの接続先が 400 を返してターンがエラーで終わった場合は、`UserPromptSubmit` のあと、`Stop` も `Interrupt` も届かなかった
- Codex で、モデルの接続先につながらない場合は、1 分間再接続を待ち続けた。その間に届いた hook はなかった

### 新しい会話の開始

- Claude Code で `/clear` を実行すると、前のセッション ID で `SessionEnd` が届き、セッション ID が変わった
- Claude Code では、新しいセッションの `SessionStart` も、前のセッションの `SessionEnd` と同じ秒に届いた。`source` は `clear` だった
- Codex (gpt-6-luna) で `/new` を実行した直後は、前の会話の `SessionEnd` は届かなかった。`codex queue` で前の会話に送ったメッセージは処理され、`Stop` に回答が入ったが、新しい会話の画面には表示されなかった
- Codex では、`/new` と `/clear` のどちらでも、約 60 秒後に前のセッションの `SessionEnd` が届いた。`/new` は、`--no-daemon` を付けた場合と、`codex app-server` に接続した場合の両方で確かめた。`/clear` は `--no-daemon` を付けた場合だけ試した
- Codex の新しいセッションの `SessionStart` は、最初の入力を送ったときに届いた。`source` は、`/new` では `startup`、`/clear` では `clear` だった
- どちらのエージェントでも、`SessionStart` の入力に、前のセッションの ID を示す項目はなかった

Codex 0.179.0 のソースでは、どのクライアントでも開かれていない待機中のセッションを終了するまでの時間を `thread_unload_delay_secs` で設定でき、既定値は 60 秒である。

### `No such file` を含むメッセージ

公式ドキュメントには、`Stop` などの hook で標準出力が空のとき、標準エラー出力に `No such file` か `can't open` が含まれると、スクリプトがないとみなして終了コード 2 を無視すると書かれている。`Stop` に登録した `asyncRewake` の hook から、`No such file or directory` を含む本文を標準エラー出力に書いて終了コード 2 で終わらせると、無視されずにターンが始まった。

### Codex のシェルコマンドと hook の権限の違い

`workspace-write` のサンドボックスで、Codex にシェルコマンドを実行させた結果は次のとおりである。

- ホームディレクトリ直下へのファイル作成は `Operation not permitted` で失敗した
- `/tmp` へのファイル作成は成功した
- `codex queue` は `failed to start embedded app server: Operation not permitted` で失敗した
- `--add-dir` で許可したディレクトリにある、WAL モードの SQLite データベースには書き込めた
- 環境変数 `CODEX_THREAD_ID` と `CODEX_SESSION_ID` に、セッション ID が入っていた

一方、`SessionStart` の hook から `nohup` で起動したプロセスは、hook の終了後も動き続け、`codex queue` でそのセッションにメッセージを送れた。

### Codex の `hooks.json` に登録した hook

`~/.codex/hooks.json` に `SessionStart`、`UserPromptSubmit`、`Stop` の hook を追加し、gpt-6-luna で 3 つのセッションを起動した。A と B は `--no-daemon` を付け、C は付けていない。hook は、セッションが参加済みと記録されているときだけ、配達用のプロセスを起動する。

- 最初の起動時に、追加した 3 件の確認を求められた。信頼すると `config.toml` の `hooks.state` にハッシュが記録され、あとから起動した B と C では確認を求められずに hook が動いた
- `SessionStart` は、起動した時点では届かず、最初の入力を送ったときに `UserPromptSubmit` と同時に届いた
- 動作中のセッションが、シェルコマンドで自分を参加済みと記録すると、そのターンの `Stop` で配達用のプロセスが起動した。その後に `codex queue` で送った質問は 3 つのセッションすべてで処理され、回答が `Stop` の `last_assistant_message` に入った
- 送ってからターンが始まるまでは、A と C が約 1〜2 秒、B が約 10 秒だった
- 参加済みの記録をなくすと、配達用のプロセスは終了した

`--no-daemon` の有無で、次の違いがあった。

| 項目 | `--no-daemon` あり (A、B) | なし (C) |
|---|---|---|
| hook の親プロセス | ペインで動く Codex 本体 | daemon (`codex app-server`) |
| ペインを閉じたあとの配達用プロセス | 終了した (B で確認) | 動き続けた |
| ペインを閉じたあとに送った質問 | 試していない | ターンが始まり、回答が `Stop` に届いた |

### Codex のサンドボックスへの書き込み先の追加

`codex exec` で、`/tmp` を書き込み先から外し、作業ディレクトリの外にファイルを作らせた。指定なしでは `Operation not permitted` で失敗し、`-c` で `sandbox_workspace_write.writable_roots` にそのディレクトリを指定すると成功した。

### Codex のプラグインに同梱した hook

`.codex-plugin/plugin.json` の `hooks` に `./hooks/codex.json` を指定したプラグインを、ローカルのマーケットプレイスから `codex plugin add` で入れた。

- `--dangerously-bypass-hook-trust` を付けて起動すると、同梱した `UserPromptSubmit`、`Stop`、`SessionEnd` の hook が動いた。コマンドに書いた `${PLUGIN_ROOT}` は、インストール先のパスに置き換わった
- 付けずに起動すると、`Hooks need review` と表示され、同梱した 7 件の確認を求められた。`esc` で飛ばすと hook は動かず、プラグインのスキルは使えた
- スキルの本文にある `${CLAUDE_PLUGIN_ROOT}` は置き換わらず、軽いモデル (`gpt-6-luna`) は空の環境変数として実行して失敗した。置き換え方を本文に書くと成功した
- `sandbox_mode = "workspace-write"`、`approval_policy = "on-request"`、`approvals_reviewer = "auto_review"` の設定で、ホームディレクトリの下に書き込むコマンドを実行させると、自動レビューの承認を経て成功した。ターン全体で 12 秒かかった

## ドキュメントの記載

次の内容は公式ドキュメントで確認したもので、実際には試していない。

### Claude Code

出典は [Hooks reference](https://code.claude.com/docs/en/hooks) である。

- `Notification` の `permission_prompt` は、承認のダイアログが出てから約 6 秒間キー入力がないと発火する。`PermissionRequest` は承認を求める時点で発火する
- サンドボックス内のコマンドによるネットワーク接続の承認では、`PermissionRequest` は発火しない。`permission_prompt` は発火する
- `Stop` はユーザーが中断した場合には発火せず、`Interrupt` が発火する。API エラーで終わった場合は `StopFailure` が発火する
- `Stop` の `background_tasks` には、実行中のバックグラウンド作業が入る

### Codex

出典は [Hooks](https://developers.openai.com/codex/hooks) である。

- 管理者が配布したものを除き、hook はユーザーが確認して信頼するまで実行されない。内容が変わると、再び確認が必要になる
- プラグインに hook を同梱できる。同梱した hook にも確認が必要である
- `PermissionRequest` は承認を求める直前に発火し、hook から許可または拒否を返せる
- `SessionEnd` は、Codex を通常の方法で終了したときや、どのクライアントでも開かれていない会話が 30 分間使われなかったときなどに発火する。0.179.0 で観測した時間は約 60 秒だった (「新しい会話の開始」を参照)
- API エラーでターンが終わったことを知らせる、`StopFailure` に当たるイベントは載っていない

## 確かめていないこと

- Codex のプラグインに同梱した `SessionStart` と `Interrupt` の hook が動くか
- `asyncRewake` を付けた hook の `timeout` の上限。86400 秒を指定したが、その時間までは待っていない
- Codex の hook が daemon から実行される詳しい条件と、その場合に渡される環境変数
- 普段の daemon で動く Codex のペインを閉じたあと、`SessionEnd` が届くか。`codex app-server` を別に起動した場合だけ確かめた
- Codex で自動レビューを使わず、人が承認する場合のイベント
- 承認を拒否した場合のイベント
- Claude Code の `AskUserQuestion` で回答を待っている間のイベント
- herdr や tmux のペインで動かした場合の挙動
