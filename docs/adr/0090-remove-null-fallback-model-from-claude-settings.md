---
title: "Claude Code の settings.json から fallbackModel: null を外す"
date: 2026-12-25
worked_at: 2026-12-25 JST
agent_model: "Claude Fable 5.2 (claude-fable-5-2)"
status: accepted
related_adr: ["0054", "0075", "0086"]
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

settings.json が読み込まれなくなっても、気づく仕組みが無い。CLI の更新でキーの型が変わると、同じことがまた起きる。settings.json を CLI に読ませる検査を、skill-manager の doctor か `scripts/chezmoi-drift` に足す案がある。この変更では入れていない。
