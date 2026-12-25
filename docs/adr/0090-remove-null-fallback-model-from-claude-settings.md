---
title: "Claude Code の settings.json から fallbackModel: null を外す"
date: 2026-12-25
worked_at: 2026-12-25 JST
agent_model: "Claude Fable 5.2 (claude-fable-5-2)"
status: accepted
related_adr: ["0054", "0075", "0086"]
updated_at: 2026-12-25
updated_by_agent_model: "Claude Fable 5.2 (claude-fable-5-2)"
---

# ADR 0090: Claude Code の settings.json から fallbackModel: null を外す

## Context

`dot_claude/settings.json` には、2026-07-26 のコミット 4daf715 で `"fallbackModel": null` を入れていた。意図は「下位モデルへの暗黙のフォールバックを無効にする」ことだった。

2026-12-25 に、Claude Code がこの settings.json を丸ごと読み込んでいないことを確かめた。

- 現在の CLI は `fallbackModel` を文字列の配列として検証し、null を受け付けない
- 検証に落ちた settings ファイルは、全体が無効になる。CLI は起動時に標準エラーへ次を出す
  - 2.1.311（Homebrew。ターミナル用）: `These settings files did not load, so nothing in them is in effect, including hooks and permission rules.` / `(fallbackModel): Expected array, but received null`
  - 2.1.355（Claude Desktop が使う CLI）: `These settings did not load, so nothing in them is in effect, including hooks, permission rules and sandbox settings, …` / 同じ指摘
- このため、ユーザー設定に書いた hook（`git_chain_guard.py`、`gh_merge_allow.py`、`browser_gate.py`、`context_guard.py`、`phase_artifact_hook.py` の呼び出し）、permission rule、`permissions.defaultMode`、`statusLine`、`enabledPlugins`、`effortLevel`、`attribution` が、どれも効いていなかった

いつから読み込まれていなかったかは特定していない。分かっているのは次の 2 点である。

- 2026-11-24 のセッション記録に、同じエラーが残っている
- `browser_gate.py`（2026-12-14 配備、ADR-0086）は状態を `~/.cache/claude-browser-gate/` へ書くが、2026-12-25 時点でこのフォルダが存在しない。配備後、一度も動いていない

この指摘は CLI の標準エラーに出る。settings.json を CLI が読み込めるかを確かめる検査は、このリポジトリに無い。

## Decision

1. `dot_claude/settings.json` から `"fallbackModel": null` の行を外す。空の配列（`[]`）にはしない。
2. 外しても元の意図は保たれる。CLI 2.1.311 の実装では、フォールバック先は CLI の `--fallback-model` か settings の配列があるときだけ決まり、どちらも無ければフォールバックしない。キーを書かないでおけば、今後このキーの型が変わっても検証に落ちない。
3. 実機の `~/.claude/settings.json` への反映は、ユーザーが `chezmoi apply ~/.claude/settings.json` で行う。Agent は実行しない。反映すると Agent 自身の hook と permission mode が変わるためである。
4. 配備済みのファイルにある `"switchModelsOnFlag": true` は source へ足さない。アプリの設定画面が書いたキーで、CLI 2.1.311 の既定値も true である。apply で消えても動きは変わらない。この値を false にするかどうかは、ユーザーの判断に残す（4daf715 のコミットメッセージは、safeguard が働いたときの自動モデル切替をオフにする意図を書いている）。

## Consequences

- apply して Claude Code を起動し直すと、settings.json の中身がすべて効き始める。hook と permission rule のほか、`permissions.defaultMode: bypassPermissions` と、空文字の `attribution`（コミットと PR に署名行を付けない）も含む。
- 読み込まれていなかった期間、ユーザー設定の hook に任せた動き（ADR-0054 のコンテキスト長の警告、ADR-0075 の自分の PR のマージ許可、ADR-0086 のブラウザを開く前の確認）は働いていなかった。
- この期間に Agent が作ったコミットには、既定の署名行が付いたものがある。

## Verification

settings.json を一時の `CLAUDE_CONFIG_DIR` へ写し、環境変数を空にして `claude -p` を起動した。CLI は設定を検証した後、認証が無いので API を呼ばずに止まる。実際の `~/.claude` には触れていない。

| 対象 | CLI 2.1.311 | CLI 2.1.355 |
|---|---|---|
| 配備済みの `~/.claude/settings.json`（null あり） | 読み込めない | 読み込めない |
| 変更前の `dot_claude/settings.json`（null あり） | 読み込めない | 読み込めない |
| 行を外した `dot_claude/settings.json` | 読み込めた | 読み込めた |
| `"fallbackModel": []` にした版 | 読み込めた | 読み込めた |

- `scripts/chezmoi-drift --check-ignore`: 問題なし
- `chezmoi diff ~/.claude/settings.json`: `fallbackModel` の行と `switchModelsOnFlag` の行が消える差分だけ
- 他の AI の設定（`dot_codex`、`dot_qwen`、`dot_gemini`）に相当するキーは無い。`dot_claude/settings.json` に、ほかに null を値に持つキーは無い

確かめていないこと:

- apply 後の実機での動作（hook が実際に呼ばれること）。apply はユーザーが行う
- null を入れた当時の CLI が、null をどう扱っていたか

## 残る課題

settings.json が読み込まれなくなっても、気づく仕組みが無い。CLI の更新でキーの型が変わると、同じことがまた起きる。settings.json を CLI に読ませる検査を、skill-manager の doctor か `scripts/chezmoi-drift` に足す案がある。この変更では入れていない（同日の追記で doctor に足した）。

## 追記（2026-12-25）: doctor に読み込み検査を足し、実機へ反映した

作業した Agent のモデル: Claude Fable 5.2 (claude-fable-5-2)

### 決めたこと

skill-manager の `doctor` に `claude_settings` の検査を足した。インストール済みの Claude Code の版ごとに、`~/.claude/settings.json` を受け付けるかを尋ねる。

1. 尋ね方は `claude doctor` にする。settings.json を一時の `CLAUDE_CONFIG_DIR` へ写し、認証情報を持たない環境で実行して、出力の `Invalid settings` の節を読む。`claude doctor` はセッションを始めないので、設定の hook・`apiKeyHelper`・`statusLine` を実行しない（3 つの版で、印を書くコマンドを仕込んで確認）。上の Verification で使った `claude -p` は、設定を読み込めた場合に SessionStart の hook を実行するので、検査には使わない。
2. 版ごとに尋ねる。対象は `PATH` の `claude` と、Claude Desktop が持つコピー（`~/Library/Application Support/Claude/claude-code*/` 配下）で、同じ版は 1 回にまとめる。schema は版ごとに違い、Desktop の CLI は先に更新されるためである。
3. 検査そのものを確かめる。わざと壊した設定（`{"permissions": 5}`）を同じ CLI に読ませ、指摘されなければ pass にせず `SETTINGS_CHECK_UNVERIFIED`（warn）にする。`claude doctor` の出力の形が変わったときに、黙って pass し続けないためである。
4. 配備済みのファイルに加えて、chezmoi が管理していて中身が違うときは、`chezmoi apply` が書く状態（`chezmoi cat`）も尋ねる。Agent は自分の settings.json を apply できないので、source を直した時点で読み込めることを確かめられるようにする。
5. キーチェーンに触れさせない。必ず失敗する `security` の代役を `PATH` の先頭に置き、`HOME` は実際のホームのままにする。
6. `dot_claude/settings.json` を変えたらコミット前にこの検査を通す決まりを、`AGENTS.md` の「リポジトリ管理ルール」に足した（同日、ユーザーの承認を得て追加）。

### 5 の経緯

最初の実装と試験は、`HOME` も一時フォルダへ向けていた。`claude doctor` は `security` コマンドで認証情報を探し、キーチェーンへの書き込みを試す。仮の `HOME` にはログインキーチェーンが無いため、macOS が作成の許可（`system.keychain.create.loginkc`）を求めるダイアログを、実行のたびにユーザーの画面へ出した。12:04〜12:09 に 18 件である。別のセッションが authd のログから原因を特定した。

3 つの版とも `security` を `PATH` から探すことを、呼び出しを記録する代役で確かめた（1 回の実行で 3〜4 回呼ばれる）。代役を置いた後は、authd のキーチェーン要求は 0 件である。`HOME` を実際のホームに戻したのは、将来の版が代役を通らなくなった場合でも、キーチェーン作成のダイアログにはならないようにするためである。

### 実機への反映

ユーザーが 12:15 に、対象をこの 1 ファイルに限った `chezmoi apply` を実行した（別のセッションの報告では、上書きの確認が対話で通らなかったため `--force` を付けている）。その後の `doctor` は、2.1.311・2.1.355・2.1.358 の 3 つとも `SETTINGS_LOAD_OK` を返した。作業中のセッションでも、ユーザー設定の PreToolUse hook（`phase_artifact_hook.py` の警告）が出るようになった。

### 確認

- 偽の CLI を使う試験（`.context/` に置いた script、63 項目）: 正しい設定、null、同じ版の重複、版ごとに判定が分かれる場合、canary を指摘しない CLI、異常終了、`--version` の失敗、CLI なし、source と配備済みの差の 3 通り、渡る環境変数と `PATH`、読めないファイル、timeout
- 本物の CLI 3 つの版に fixture を読ませる試験（16 項目）: 空の設定は pass、null・壊れた JSON・`"hooks": "x"` は fail
- 実機の `doctor`: 反映前は配備済みが 3 つの版で fail、source が pass。反映後は 3 つの版で pass。所要は 5〜6 秒（それまでの doctor は 0.5 秒）
- `scripts/skill-quick-validate skills/skill-manager`: 通過

### 残る制約

- `doctor` を実行しなければ気づけない。定期実行や apply 時の自動実行は入れていない。`AGENTS.md` の決まりは、source を変える Agent が実行することに頼っている
- Claude Desktop の CLI の置き場は、アプリの実装に合わせた glob である。置き場が変わると、`PATH` の `claude` だけを尋ねる
- `claude doctor` は、認証なしで API のホストへ到達確認の通信をする
- 試験は repo に入れていない
