# dotfiles

[chezmoi](https://www.chezmoi.io/) で管理する dotfiles。

配布 skill は `chezmoi apply` が `scripts/deploy-skills` 経由で配備し、期待リストは `scripts/skill-lists.sh`、手動復旧用の一覧は [docs/skills-install-manifest.md](docs/skills-install-manifest.md) です。

Claude Code on the web（クラウドセッション）で runner CLI と 1Password secret を再現する手順は [docs/web-session-runner-setup.md](docs/web-session-runner-setup.md) を参照します。

## セットアップ (新しいマシン)

git も Homebrew も入っていない完全に新しい Mac では、Terminal で以下を実行します。
Homebrew の installer が必要に応じて Command Line Tools を要求します。

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" && \
if [ -x /opt/homebrew/bin/brew ]; then
  eval "$(/opt/homebrew/bin/brew shellenv)"
elif [ -x /usr/local/bin/brew ]; then
  eval "$(/usr/local/bin/brew shellenv)"
else
  echo "Homebrew が見つかりません" >&2
  exit 1
fi && \
brew install git chezmoi && \
DOTFILES_SOURCE="$HOME/Claude/ghq/github.com/mikito-tottenham/dotfiles" && \
mkdir -p "$(dirname "$DOTFILES_SOURCE")" "$HOME/.config/chezmoi" && \
git clone https://github.com/mikito-tottenham/dotfiles.git "$DOTFILES_SOURCE" && \
printf 'sourceDir = "%s"\n' "$DOTFILES_SOURCE" >"$HOME/.config/chezmoi/chezmoi.toml" && \
brew bundle --file="$DOTFILES_SOURCE/Brewfile" && \
chezmoi apply && \
"$DOTFILES_SOURCE/scripts/bootstrap-workspace"
```

`brew bundle` を `chezmoi apply` より先に実行します。`chezmoi apply` は配布 skill の配備（`scripts/deploy-skills`）に Brewfile の `gh` を使い、無い場合は失敗して止まります（ADR-0073）。

既に Homebrew が入っている場合は、以下だけで復元できます。

```bash
# git と chezmoi をインストール
brew install git chezmoi

# dotfiles repo を ghq checkout の配置へ clone し、chezmoi source として設定（ADR-0056）
DOTFILES_SOURCE="$HOME/Claude/ghq/github.com/mikito-tottenham/dotfiles"
mkdir -p "$(dirname "$DOTFILES_SOURCE")" "$HOME/.config/chezmoi"
git clone https://github.com/mikito-tottenham/dotfiles.git "$DOTFILES_SOURCE"
printf 'sourceDir = "%s"\n' "$DOTFILES_SOURCE" >"$HOME/.config/chezmoi/chezmoi.toml"

# Homebrew パッケージを復元（chezmoi apply の skill 配備が gh を使うため先に入れる）
brew bundle --file="$DOTFILES_SOURCE/Brewfile"

# dotfiles を適用（run_onchange script が配布 skill を ~/.claude/skills などへ配備する）
chezmoi apply

# 必要なら 1Password secret reference を設定
mkdir -p ~/.config/op
cp ~/.config/op/dotfiles.env.example ~/.config/op/dotfiles.env
chmod 600 ~/.config/op/dotfiles.env
$EDITOR ~/.config/op/dotfiles.env

# 1Password にサインイン後、secret-backed file を復元
opmaterialize restore

# GitHub 用 token を materialize（gh / git push が Touch ID なしで動く。ADR-0063）
ghrun --refresh

# Slack 用 token を保存（slack-account が Touch ID なしで動く。ADR-0082）
slack-account --refresh

# Taskell の Cloudflare D1 読み取りトークンを materialize（使う端末だけ。ADR-0083）
# 先に ~/.config/op/taskell-cf-d1-read.env へ op:// の参照とアカウント ID の 2 行を書く
d1run --refresh

# Chatwork MCP の token を配る（ADR-0082）。Codex はこのコマンド、Claude Code / Claude Desktop は
# taskell-management の checkout で op run --env-file="$HOME/.config/op/dotfiles.env" -- python3 bin/sync-mcp-secrets.py
codex-chatwork-sync

# project に依存しない workspace repo を clone / pull
"$DOTFILES_SOURCE/scripts/bootstrap-workspace"
```

配布 skill と third-party external skill は `chezmoi apply` の run_onchange script（`run_onchange_after_deploy-skills.sh.tmpl` → `scripts/deploy-skills`）が `gh skill install` で配備・撤去・Codex 同期まで行います（ADR-0073）。期待リストの正本は `scripts/skill-lists.sh`、手動復旧用の `gh skill install` 一覧は [docs/skills-install-manifest.md](docs/skills-install-manifest.md) です。

### サブエージェントの復元

`personal` や `tech` などのサブエージェントは skill ではなく、Claude Code / Codex の private agent 定義として管理します。
定義ファイルや private secretary の facts / assets は git に入れず、1Password の `Secrets Manifest` から `opmaterialize restore` で復元します。

新しいマシンでは 1Password にサインインして `opmaterialize restore` を実行した後、サブエージェント関連 target を再 apply します。

```bash
opmaterialize restore

chezmoi apply --parent-dirs \
  ~/.claude/agents \
  ~/.codex/agents \
  ~/.config/private-secretary
```

復元確認:

```bash
test -r ~/.claude/agents/personal.md
test -r ~/.claude/agents/biz.md
test -r ~/.claude/agents/tech.md
test -r ~/.codex/agents/personal.toml
test -r ~/.codex/agents/biz.toml
test -r ~/.codex/agents/tech.toml
test -r ~/.config/private-secretary/facts.jsonl
```

更新手順と source / target 対応は [docs/adr/0039-restore-private-agent-definitions-from-1password.md](docs/adr/0039-restore-private-agent-definitions-from-1password.md) を参照してください。

`scripts/bootstrap-workspace` は `ghq` が利用できる場合は `ghq root` 配下に
`mikito-tottenham/workspace` を clone / fast-forward pull します。
`ghq` がない場合は `~/workspace/github.com/mikito-tottenham/workspace` を fallback とします。
古い Conductor 配下の clone は移行期間の互換として残し、新規 bootstrap の標準にはしません。

## 日常の操作

```bash
# dotfile の変更を chezmoi に反映
chezmoi add ~/.zshrc

# 差分を確認
chezmoi diff

# 変更をコミット
chezmoi cd
git add -A && git commit -m "update dotfiles"
git push
```

### chezmoi 管理外の変更を検出 (`chezmoi-drift`)

ツールやアプリが dotfile を直接変更した場合のケア:

```bash
# source と .chezmoiignore の不整合を確認
scripts/chezmoi-drift --check-ignore

# 差分のあるファイルを確認
scripts/chezmoi-drift

# 外部の変更を chezmoi ソースに取り込む
scripts/chezmoi-drift --apply

# chezmoi ソースの状態に戻す
scripts/chezmoi-drift --restore
```

### Worktree での AI 編集

Conductor などのツールが git worktree を立ち上げて dotfiles を編集する際、`setup.sh` が自動実行されます。このスクリプトは chezmoi ソースとの差分を検出し、編集前にドリフトがあれば警告します。

## 主なファイル

### chezmoi で配備するファイル

| 実ファイル | 用途 |
|---------|------|
| `.zshrc` | Zsh 設定 |
| `.zshenv` | Zsh の local override と 1Password env file path 設定 |
| `.zprofile` | Zsh ログイン時初期化 (Homebrew, `rbenv`) |
| `.profile` | 汎用プロファイル |
| `.gitconfig` | Git 設定 |
| `.config/git/ignore` | グローバル gitignore |
| `.config/op/dotfiles.env.example` | 1Password secret reference 用 dotenv 例 |
| `.local/bin/env` | PATH 設定スクリプト |
| `.local/bin/oprun` | `op run --env-file` 用ラッパー |
| `.local/bin/ghrun` | materialize 済み GitHub token で `gh` / git credential helper を実行するラッパー（`--refresh` で 1Password から再生成） |
| `.local/bin/d1run` | materialize 済みの Taskell の Cloudflare D1 読み取りトークンでコマンドを実行するラッパー（`--refresh` で Taskell の 1Password から再生成。ADR 0083） |
| `.local/bin/opmaterialize` | `op-cli-runner` skill 同梱の `scripts/opmaterialize` を呼び出すラッパー |
| `.local/bin/slack-fetch-message` | Slack の message permalink を Web API で読み Markdown / JSON 出力する read-only CLI |
| `.local/bin/slack-account` | Slack Web API をプロファイル（ワークスペース）単位で分離して呼ぶ CLI。token は環境変数 `SLACK_<PROFILE>_TOKEN`、無ければ `~/.config/op/injected/slack.env`（`--refresh` で 1Password から生成）から読む（ADR 0061 / 0082） |
| `.local/bin/claude-github-daily-sync` | `~/Claude/repos` の symlink 先を、clean で upstream の祖先のときだけ ff-only で日次同期し、`--verify` で結果を突合する（Codex automation から実行。ADR 0069） |
| `.claude/CLAUDE.md` | Claude Code グローバル設定 |
| `.claude/settings.json` | Claude Code 設定 |
| `.claude/hooks/git_chain_guard.py` | `gh pr merge` / `git merge` / `git push` が他コマンドと連結されていれば警告する PreToolUse hook（ブロックしない。ADR 0069） |
| `.claude/hooks/gh_merge_allow.py` | 単独の `ghrun gh pr merge <番号>` を、PR が OPEN・CLEAN・自分の PR のときだけ許可する PreToolUse hook（ADR 0075） |
| `.claude/hooks/browser_gate.py` | ブラウザで外部サイトを開く呼び出しを、1 セッションにつきサービス群ごとに 1 回だけ止めて CLI / API などの経路を案内する PreToolUse hook（ADR 0086） |
| `.claude/hooks/phase_artifact_hook.py` | artifact gate。repo ローカルの gate が無い repo では warn で動く（ADR 0016 追補） |
| `.codex/AGENTS.md` | Codex エージェント設定 |
| `.codex/config.toml` | Codex モデル・プロジェクト設定 |
| `.codex/hooks.json` | Codex のグローバル hook（context guard と、クラウドでの `opmaterialize restore`）。artifact gate は repo ローカルに置く（ADR 0016） |
| `.codex/hooks/context_guard.py` | Codex の transcript から直近のコンテキスト量を読み、handoff 閾値を超えたら警告する UserPromptSubmit hook |
| `.qwen/QWEN.md` | Qwen ユーザー設定 |
| `.qwen/settings.json` | Qwen モデルプロバイダー設定 |

### repo ローカルで管理するファイル

| パス | 用途 |
|---------|------|
| `Brewfile` | Homebrew パッケージ復元 manifest |
| `./.claude/skills/` | このリポジトリ専用の Claude Code スキル |
| `skills/` | `gh skill --from-local` で配布する publisher 形式の first-party skill |
| `docs/` | 運用ルール、ADR、補助ドキュメント |
| `scripts/` | repo 運用スクリプト |
| `scripts/deploy-skills-selftest` | `scripts/deploy-skills` の試験。一時 HOME で動かし、実際の配備先と GitHub には触れない |
| `scripts/skill-manager-doctor-selftest` | skill-manager の doctor（`claude_settings` の検査）の試験。偽の CLI で動かし、実際の `~/.claude` と Claude Code には触れない |
| `scripts/adr-number-check` | ADR 番号の重複検査。commit 時は repo ローカルの Claude / Codex hook が新規の衝突だけを止める |

### chezmoi ソースとの主な対応

| 実ファイル | chezmoi ソース |
|-----------|----------------|
| `.claude/CLAUDE.md` | `dot_claude/CLAUDE.md` |
| `.claude/settings.json` | `dot_claude/settings.json` |
| `.codex/AGENTS.md` | `dot_codex/AGENTS.md.tmpl`（共通ルールは `.chezmoitemplates/agents-common.md`） |
| `.codex/config.toml` | `dot_codex/create_private_config.toml.tmpl`（`create_` は target が無いときだけ作り、既存の設定は上書きしない） |
| `.codex/hooks.json` | `dot_codex/hooks.json.tmpl` |
| `.codex/hooks/*.py` | `dot_codex/hooks/executable_*.py` |
| `.config/op/dotfiles.env.example` | `dot_config/private_op/dotfiles.env.example` |
| `.local/bin/oprun` | `dot_local/bin/executable_oprun` |
| `.local/bin/ghrun` | `dot_local/bin/executable_ghrun` |
| `.local/bin/d1run` | `dot_local/bin/executable_d1run` |
| `.local/bin/opmaterialize` | `dot_local/bin/executable_opmaterialize` |
| `.local/bin/slack-fetch-message` | `dot_local/bin/executable_slack-fetch-message` |
| `.local/bin/slack-account` | `dot_local/bin/executable_slack-account` |
| `.local/bin/claude-github-daily-sync` | `dot_local/bin/executable_claude-github-daily-sync` |
| `.claude/hooks/*.py` | `dot_claude/hooks/executable_*.py` |
| `.qwen/QWEN.md` | `dot_qwen/QWEN.md` |
| `.qwen/settings.json` | `dot_qwen/settings.json` |

`dot_` はドットファイル化です。`private_` はファイル名変換ではなく、target の group / world 権限を外す属性です。
`./.claude/skills/` は repo ローカル運用とし、chezmoi ではホームディレクトリへ配備しません。配布する first-party skill は `skills/` を正本とし、`gh skill install --from-local` で `~/.claude/skills/` と `~/.agents/skills/`（Codex 用）へ入れます。
詳細は [chezmoi-knowledge/SKILL.md](.claude/skills/chezmoi-knowledge/SKILL.md) と [semantics.md](.claude/skills/chezmoi-knowledge/references/semantics.md) を参照してください。

## シークレット管理

API キーなどのシークレット実値は 1Password に保存し、CLI では `op://...` secret reference 経由で受け渡します。
`~/.config/op/dotfiles.env` は `op run --env-file` 用の管理外 dotenv とし、実値ではなく secret reference だけを書きます。
1Password に項目を作るときの保管庫・種類・名前・フィールド名の型は [docs/1password-item-conventions.md](docs/1password-item-conventions.md) に従います。

```bash
mkdir -p ~/.config/op
cp ~/.config/op/dotfiles.env.example ~/.config/op/dotfiles.env
chmod 600 ~/.config/op/dotfiles.env
$EDITOR ~/.config/op/dotfiles.env

# 例: GEMINI_API_KEY を必要とするコマンドを 1Password 経由で実行
oprun gemini --help

# 例: SLACK_API_TOKEN (dotfiles.env に op:// 参照) を必要とする Slack 読み取り CLI
oprun slack-fetch-message 'https://<ws>.slack.com/archives/<CHANNEL>/p<16桁>'

# 例: Slack ワークスペースをプロファイルで選んで操作 (SLACK_<PROFILE>_TOKEN を dotfiles.env に op:// 参照)
# token は最初とローテート後に 1 回だけ 1Password から保存し (Touch ID 1 回)、普段は保存先から読む (ADR-0082)
slack-account --refresh
slack-account taskell auth status

# 直接読む必要がある単発処理
op read 'op://<vault>/<item>/<field>'
```

`oprun` は `$OP_DOTFILES_ENV_FILE` があればそのファイルを、なければ `~/.config/op/dotfiles.env` を使って `op run --env-file` を実行します。
`OP_ACCOUNT` は既定で `my.1password.com` を使います。
`opmaterialize` は `$OP_DOTFILES_MATERIALIZE_VAULT` があればその Vault を、なければ `Dotfiles Secrets` を使います。
`~/.local/bin/opmaterialize` はグローバルにインストールされた `op-cli-runner` skill の `scripts/opmaterialize` を呼び出す薄いラッパーです（配備先に無ければ `chezmoi source-path` 配下の `skills/op-cli-runner/scripts/opmaterialize`）。
`~/.zshenv.local` は secret の置き場ではなく、マシン固有の非 secret local override に限定します。

### Secret-backed file の配置

VPN 設定のようにファイルとして必要な secret は、repo に実値や個別 item 名を置かず、1Password の `Secrets Manifest`（`Dotfiles Secrets` では既定で Secure Note）に生成ルールを保存します。
新しいマシンでは 1Password にサインインした後に以下を実行します。

```bash
opmaterialize diff
opmaterialize restore
```

`Secrets Manifest` は tab-separated 形式で、列は `type`、`item`、`out_path`、`mode`、`vault` です。
`type` は `field`（Secure Note の `content` フィールド。既定。`OP_DOTFILES_MATERIALIZE_FIELD_LABEL` で上書き可）または `document`（1Password Document）で、`restore`/`diff` は両対応です。`Dotfiles Secrets` の既定は `field` 方式です。
`vault` は任意で、不要な場合は `-` にします。
`opmaterialize` は実行時だけ manifest を取得し、処理後にローカルコピーを削除します。

```tsv
# type	item	out_path	mode	vault
document	<VPN Document Item>	$HOME/.config/wireguard/<vpn-name>.conf	0600	-
```

既存ファイルと内容が同じなら何もしません。
`opmaterialize diff` は secret の内容を表示せず、`missing`、`changed`、`unchanged` だけを表示します。
差分がある場合は終了ステータス `1` になります。
内容が変わっている場合は誤上書きを避けて停止するため、置き換える場合だけ明示的に実行します。

```bash
opmaterialize restore --force
```

ローカルにある secret-backed file を 1Password の指定 Vault に保存し、`Secrets Manifest` に登録する場合は `add` を使います。
`--out-path` を省略すると現在の絶対パスを `$HOME/...` 形式に正規化して登録します。
`--item` を省略すると `dotfiles:<out-path>` が 1Password の item 名になります。
`add` は manifest の方式に合わせて登録します。`Dotfiles Secrets` のような field 方式の manifest（Secure Note）では、Secure Note の `content` フィールドと manifest の `field` 行を登録します（`jq` が必要）。詳細は ADR 0048 と op-cli-runner skill の `references/materialize.md` を参照。

```bash
opmaterialize add "$HOME/.config/wireguard/example.conf"

# dotenv 形式の secret reference ファイルも同じ仕組みで復元対象にできる
opmaterialize add "$HOME/.config/op/dotfiles.env"
```
