---
title: "Taskell の Cloudflare D1 読み取りトークンを materialize して Touch ID を止める（d1run）"
date: 2026-12-04
agent_model: "Claude Fable 5.2 (claude-fable-5-2)"
status: accepted
updated_at: 2026-12-04
updated_by_agent_model: "Claude Fable 5.2 (claude-fable-5-2)"
---

# ADR 0083: Taskell の Cloudflare D1 読み取りトークンを materialize して Touch ID を止める（d1run）

## Context

2026-12-04 に、Taskell の 1Password（`taskell.1password.com`。個人の `my.1password.com` とは別の
アカウント）を 1Password アプリに追加した。追加後も `OP_ACCOUNT` は個人アカウントに固定されており、
`~/.config/op/dotfiles.env` の参照 6 件が今までどおり解決できることを確かめた。

Taskell 側で端末から使う鍵は、同日の時点で保管庫 `Agent Vault (Taskell)` の 1 件だけだった。
taskell-ai/marketing-automation が D1 を読むための Cloudflare API トークン
（`taskell-marketing-automation-d1-read`、権限は D1 の Read だけ）である。同リポの手引きは
`op run --account taskell.1password.com --env-file .context/cf-read.env -- ...` で渡す手順で、
呼ぶたびに 1Password の認可（Touch ID）が要る。認可が tty 単位・10 分で失効するのは 1Password CLI の
固定仕様で、設定では変えられない（ADR-0063 の Context）。

ユーザーから「Taskell 側も、指紋認証の頻度を個人側と同じようにできるだけ下げてほしい」という依頼が
あった。この端末ではまだこのトークンを使っておらず、Touch ID も出ていなかったので、使い始めてから
入れる案を示したが、ユーザーは今入れることを選んだ。

1Password アプリのロック設定（自動ロック、Touch ID、パスワードの再入力の間隔）はアプリ全体で 1 つで、
アカウントごとには分かれない。Taskell 側だけに足す設定は無かった。

## Decision

- **このトークンだけを materialize し、`op` の呼び出しから外す。** 新しいラッパー `~/.local/bin/d1run` は
  `~/.config/op/injected/taskell-cf-d1-read.env`（0600）を読んで `CLOUDFLARE_API_TOKEN` と
  `CLOUDFLARE_ACCOUNT_ID` を export し、コマンドを exec する。1Password には触れない。
- **`d1run --refresh` を唯一の生成経路とする。** `OP_ACCOUNT=taskell.1password.com` と
  `OP_DOTFILES_ENV_FILE=~/.config/op/taskell-cf-d1-read.env` を付けて `oprun` を呼び、一時ファイル経由で
  原子的に置き換える。Touch ID はこの 1 回だけになる。
- **参照は `~/.config/op/taskell-cf-d1-read.env` に置く。** 中身は `op://` の参照とアカウント ID の 2 行で、
  marketing-automation の手引きにある `.context/cf-read.env` と同じ。git には入れない（ADR-0036）。
- **暗黙の fallback は入れない。** 生成物が無ければ exit 66 で `d1run --refresh` を案内して失敗する。
  認証エラーを検知して自動で `op` に取りに行く処理も入れない（ADR-0063 と同じ）。
- `OP_ACCOUNT` の既定（個人アカウント）と `Dotfiles Secrets` の置き場所は変えない。

### 採用しなかった案

- **`ghrun` を汎用化して両方を扱う**: アカウント、参照ファイル、変数名、値の検査がすべて違う。
  1 件のために既存の `ghrun` と git credential helper の経路を変えるのは影響が大きい。
- **トークンを個人アカウントの `Dotfiles Secrets` にも置く**: 同じ秘密の二重保存になる
  （`docs/1password-item-conventions.md` の禁止事項）。
- **Taskell 側の鍵をまとめてキャッシュする仕組みを作る**: 対象は今 1 件だけで、要望の範囲を超える。
  増えたら同じ考え方を個別に広げる。

## Consequences

- `d1run python3 scripts/d1_read.py "..."` のように呼ぶと、Touch ID なしで D1 を読める。1Password が
  ロック中でも動く。
- **トレードオフ**: トークンがディスク上（0600、同一ユーザーの全プロセスから読める）に常駐する。
  権限は D1 の Read だけで書き込みはできないが、同じ Cloudflare アカウントの D1（営業の記録を含む）は
  読める。1Password がロック中は読めない、という保護は失われる。
- marketing-automation の手引きの呼び出し方（`op run --account ...`）とは、この端末だけ入口が違う。
  手引き側は変えていない。同リポの「入口（`scripts/d1_read.py`）を通す」決まりは変わらない。
- 1Password 側でトークンを作り直すと生成物が stale になり、Cloudflare が認証エラーを返す。そのときは
  ユーザーが通常のターミナルで `d1run --refresh` を実行する。
- 対象はローカルだけ。クラウド環境には Taskell の 1Password が無いため、`bootstrap-web` と
  `verify-cloud-parity` には足していない。

## Verification

2026-12-04 に以下を実施した。

- `shellcheck dot_local/bin/executable_d1run`: 問題なし
- 偽の `oprun` を使ったテスト 20 件（1Password には触れない）を `LC_ALL=ja_JP.UTF-8` と `C` の両方で実行: すべて通過。生成物が無いときの exit 66 と案内、
  参照ファイルが無いときの exit 66、`--refresh` の生成と 0600、一時ファイルが残らないこと、`oprun` へ
  Taskell のアカウント・参照ファイル・no-masking を渡すこと、子プロセスへの export、終了コードの引き継ぎ、
  不正な文字のトークンと空のアカウント ID の拒否、失敗時に既存の生成物を保つこと。
- 同日の追記: 初版は、ユーザーのターミナル（UTF-8 ロケール）で `d1run --refresh` が
  `op_account�: unbound variable` で止まった。メッセージの中で変数名の直後に全角の括弧を続けており、
  UTF-8 ロケールの sh（bash 3.2）がその先頭バイトを変数名の一部として読んだためである。Agent の Bash は
  ロケールが空（C 相当）で、初版のテストでは再現しなかった。該当行を `${...}` で区切り、UTF-8 ロケールでの
  `--refresh` をテストに足した。修正前の版は `LC_ALL=ja_JP.UTF-8` で 7 件落ちることも確かめた。
