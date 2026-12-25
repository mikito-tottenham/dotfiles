---
title: "Skill Install Manifest"
updated_at: 2026-12-25
---

# Skill Install Manifest

> **正本は `scripts/skill-lists.sh`（`claude_skills` / `codex_skills` / `third_party_pins`）で、通常は `chezmoi apply` が配備する**（root の `run_onchange_after_deploy-skills.sh.tmpl` → `scripts/deploy-skills`。ADR-0073）。この文書の install 行は手動復旧用の写しであり、`scripts/deploy-skills` の preflight が `skill-lists.sh` との一致を検査する（不一致なら配備せず exit 1）。skill を増減・pin 更新するときは両方を同じ変更で更新すること。dry-run は `scripts/deploy-skills --dry-run`。

`chezmoi apply` が使えない環境で手動復旧するときは、以下の一覧どおり `gh skill install` を実行する。

> **install は必ず `chezmoi source-path` が返す root で実行すること。** 各行の `.` はその root（この環境では ghq 配下の dotfiles checkout）を指す。`~/.local/share/chezmoi` など別 clone や worktree から実行すると、配備コピーの `metadata.local-path` が編集中の正本と別の checkout を指す stale install になる（2026-09-15 に 43 件検出）。実行前に `cd "$(chezmoi source-path)"` し、配備後は `skill-manager` の `doctor`（`source_drift` カテゴリ）で `SOURCE_PATH_STALE` が無いことを確認する。

> 既存の配備コピーを更新するときは、`gh skill install -f` が正本から消えたファイルを配備先に残す（2026-10-23 実測。`first_party_sync` が stale を報告）ため、`rm -rf <配備先>/<skill>` してから install すること。手動の `rm -rf` では、install が失敗するとその skill が配備先から消える。`scripts/deploy-skills` は旧コピーを消さずに配備先の隣の一時ディレクトリ（`<配備先>.deploy-swap.XXXXXX/`）へどかしてから install し、成功したら消し、失敗したら戻す（ADR-0073 の 2026-12-24 追記）。

将来 `gh` 側に manifest 機能が入ったら、そちらへ移行を検討する。

クラウドの ephemeral 環境（Claude Code on the web / Codex cloud）では、`scripts/bootstrap-web`（Claude は SessionStart hook 経由）が **web で復元可能なサブセット**を自動再インストールする（ADR-0045・ADR-0058）。サブセットは「first-party 全部（必須）＋ 公開 third-party のうち取得できたもの（best-effort）」で、manifest 全体とは一致しない。first-party の欠落は bootstrap を失敗させ、third-party の取得失敗は skip して継続する。bootstrap-web の期待リストと pin は `scripts/skill-lists.sh` を source して使うため、個別に編集しない。bootstrap-web は `chezmoi apply` に `DOTFILES_SKIP_SKILL_DEPLOY=1` を付け、ローカル用の run_onchange 配備を走らせない。

## クラウドで再現する CLI と MCP

クラウドでは skill のほかに CLI と MCP も `scripts/bootstrap-web` が再現する。MCP の正本は `bootstrap-web` の `mcp_servers` 配列、CLI の正本は `bootstrap-web` の導入処理で、`scripts/verify-cloud-parity` の `CLI_*` を同期させる。増減したときは、この節も合わせて更新する。

- CLI（`bootstrap-web` が導入）: `jq` `rg` `codex` `gemini` `ghq` `gh` `gws` `copilot` `op`
- CLI（chezmoi が `dot_local/bin` から配置。`verify-cloud-parity` は有無だけを見る）: `opmaterialize` `oprun` `ghrun` `gws-account` `slack-account` `slack-fetch-message` `calendar-acl`
- MCP（`claude mcp add --scope user`）: `mfc_ca`（http）、`chatwork`（stdio。ローカルは taskell-management の `bin/sync-mcp-secrets.py` が token 付きで登録し、起動時に 1Password を呼ばない。クラウドは `bootstrap-web` が `oprun` 経由で登録する。ADR-0082）
- 対象外: `pencil`（ローカルアプリ依存）。claude.ai コネクタはクラウドホストがセッションへ渡すため、script で再現する必要が無い
- これらが通信するホストの allowlist は `docs/web-session-runner-setup.md` の Network access 節に列挙する（ADR-0068）

## First-party publisher skills

`chezmoi source-path` の root を install source にして実行する。

### Claude Code

```bash
cd "$(chezmoi source-path)"
gh skill install . codex-cli-runner --from-local --agent claude-code --scope user
gh skill install . grok-cli-runner --from-local --agent claude-code --scope user
gh skill install . agent-orchestrator --from-local --agent claude-code --scope user
gh skill install . skill-manager --from-local --agent claude-code --scope user
gh skill install . handoff --from-local --agent claude-code --scope user
gh skill install . dads-design --from-local --agent claude-code --scope user
gh skill install . repo-evaluator --from-local --agent claude-code --scope user
gh skill install . op-cli-runner --from-local --agent claude-code --scope user
gh skill install . gws-cli-runner --from-local --agent claude-code --scope user
gh skill install . meeting-minutes --from-local --agent claude-code --scope user
gh skill install . meeting-prep-brief --from-local --agent claude-code --scope user
gh skill install . doc-grill --from-local --agent claude-code --scope user
gh skill install . client-proposal-pack --from-local --agent claude-code --scope user
gh skill install . deliverable-closeout --from-local --agent claude-code --scope user
gh skill install . git-branch-review --from-local --agent claude-code --scope user
gh skill install . pdf-extract --from-local --agent claude-code --scope user
gh skill install . contract-review --from-local --agent claude-code --scope user
gh skill install . expense-to-ledger --from-local --agent claude-code --scope user
gh skill install . task-sweep --from-local --agent claude-code --scope user
```

### Codex

> `gh skill install --agent codex` は `~/.agents/skills/`（universal 先）に書き、`~/.codex/skills/` には書かない（2026-09-15 実測、gh skill preview）。Codex は両方を読むので、同じ skill を `~/.codex/skills/` にも置くと一覧に二重に出る（2026-12-16 実測）。`~/.codex/skills/` へはコピーしないこと（ADR-0087）。


```bash
cd "$(chezmoi source-path)"
gh skill install . claude-cli-runner --from-local --agent codex --scope user
gh skill install . grok-cli-runner --from-local --agent codex --scope user
gh skill install . agent-orchestrator --from-local --agent codex --scope user
gh skill install . skill-manager --from-local --agent codex --scope user
gh skill install . handoff --from-local --agent codex --scope user
gh skill install . dads-design --from-local --agent codex --scope user
gh skill install . repo-evaluator --from-local --agent codex --scope user
gh skill install . op-cli-runner --from-local --agent codex --scope user
gh skill install . gws-cli-runner --from-local --agent codex --scope user
gh skill install . meeting-minutes --from-local --agent codex --scope user
gh skill install . meeting-prep-brief --from-local --agent codex --scope user
gh skill install . doc-grill --from-local --agent codex --scope user
gh skill install . client-proposal-pack --from-local --agent codex --scope user
gh skill install . deliverable-closeout --from-local --agent codex --scope user
gh skill install . git-branch-review --from-local --agent codex --scope user
gh skill install . pdf-extract --from-local --agent codex --scope user
gh skill install . contract-review --from-local --agent codex --scope user
gh skill install . expense-to-ledger --from-local --agent codex --scope user
gh skill install . task-sweep --from-local --agent codex --scope user
```

### 変更履歴（first-party）

- 2026-09-15: `opus-4-8-tuning` と `gpt-5-5-tuning` を `model-tuning` 1 本に統合（旧世代の差分は `skills/model-tuning/references/legacy-*.md`）。`opus-4-7-tuning` は ADR-0053 で退役済みのため repo からも削除。`external-report` を登録。
- 2026-10-03: 2026-10 の Skill 棚卸し（ADR-0069）に基づき 11 本を登録した。`agent-env-parity`（WP1）、`meeting-minutes-ingest` / `doc-grill`（WP2）、`deliverable-closeout`（WP3）、`client-proposal-pack` / `meeting-prep-brief` / `auth-preflight`（WP4）、`contract-review` / `pdf-extract` / `expense-to-ledger` / `multi-account-scheduling`（WP5）。既存では `git-branch-review` に Fleet Mode（`scripts/fleet_*.py`、`references/fleet-cleanup.md`）を追加し、`skill-manager` の `doctor` に `retired_skills` / `first_party_sync` を追加した
- 2026-10-03: ADR-0062 で撤去済みの 6 skill（`gws-drive` / `gws-drive-upload` / `gws-shared` / `grill-me` / `opus-4-8-tuning` / `gpt-5-5-tuning`）が `~/.claude/skills` / `~/.agents/skills` / `~/.codex/skills` に残っていたため、削除せず `~/.local/share/skill-retired/2026-10-03/` へ退避した（18 件。`~/.agents/.skill-lock.json` の該当 4 エントリも、backup を取ってから外した）。続けて `~/.codex/skills` を上記 Codex 節の手順（install → rsync）で再同期した
- 2026-10-03: `pdf-extract` の script は兄弟 skill `codex-cli-runner` を呼ぶが、Codex の一覧には `codex-cli-runner` を入れていない。Codex 親では script を使わず自分で抽出する（SKILL.md の「Codex 親の場合」節。model_registry の Self-Elision）
- 2026-10-23: 2026-10 の Skill 統合（ADR-0072）で first-party を 33 本 + 未マージ 1 本 → 21 本（Claude Code / Codex 各 20 本。差分は codex-cli-runner / claude-cli-runner）にした。統合 2 件（5 本 → 2 本）: `code-evaluator` + `docs-evaluator` + `docs-entrypoint-check` → `repo-evaluator`、`soundcore-minutes` + `meeting-minutes-ingest` → `meeting-minutes`。吸収 5 件: `auth-preflight` → `op-cli-runner`、`multi-account-scheduling` → `gws-cli-runner`、`external-report` → `doc-grill`、`agent-env-parity` → `skill-manager`（`parity` コマンド）、`ghq-repo-placement` → `agents-common.md` の 1 行。削除 5 件: `gemini-cli-runner` / `copilot-cli-runner` / `agent-orchestration-evaluator` / `model-tuning` / `ai-usage-coach`（固有内容は `agent-orchestrator` の references へ移設）。`task-sweep`（ADR-0070、未マージ worktree）は会社固有値を repo 側 profile に分離して取り込んだ。`onepassword-secret-materialize` は `op-cli-runner` への吸収を見送り維持（別セッションがラッパーを編集中）。撤去 15 本の記録は下記「撤去済み（first-party）」
- 2026-10-23: ADR-0072 で見送った `onepassword-secret-materialize` を `op-cli-runner` へ吸収した（ADR-0076）。本文は `skills/op-cli-runner/references/materialize.md`、script は `skills/op-cli-runner/scripts/opmaterialize` へ移し、`~/.local/bin/opmaterialize` の探索先も `op-cli-runner` に改めた（旧 path へのフォールバックは置かない）。repo ローカルの同名 skill（`.claude/skills/`）は publisher 版の旧版で固有手順が無かったため削除した。first-party は 21 本 → 20 本（Claude Code / Codex 各 19 本）
- 2026-12-16: Codex の配備先を `~/.agents/skills` だけにした（ADR-0087）。`~/.codex/skills` にあった同名コピーは `scripts/deploy-skills` が `~/.local/share/skill-retired/<date>/codex-skills/` へ退避する。上の履歴にある rsync の手順は使わない

### 撤去済み（first-party）

ADR-0072（2026-10-23）で撤去した 15 本（統合 5 + 吸収 5 + 削除 5）と、ADR-0076（同日）で吸収した 1 本。配備先に残っているコピーは削除せず `~/.local/share/skill-retired/2026-10-23/` へ退避する（2026-10-03 の手順と同じ。ADR-0069 決定 1）。

| skill | 撤去日 | 理由 | 統合先 / 移設先 | 再導入条件 |
|---|---|---|---|---|
| `code-evaluator` | 2026-10-23 | `docs-evaluator` と Core Rules / Workflow / Mutation Guard が同文 | `repo-evaluator`（`code:*` モード） | `repo-evaluator` の SKILL.md が description 予算（500 文字）に収まらなくなった場合 |
| `docs-evaluator` | 2026-10-23 | 同上 | `repo-evaluator`（`docs:*` モード） | 同上 |
| `docs-entrypoint-check` | 2026-10-23 | `docs-evaluator` の部分集合。呼出 0 | `repo-evaluator` の entrypoint-check / bootstrap モード | 同上 |
| `soundcore-minutes` | 2026-10-23 | 後工程の `meeting-minutes-ingest` と常に対で使われる | `meeting-minutes`（`references/soundcore-retrieval.md`） | Soundcore 以外の録音ソースが増え、取得と議事録化を分ける必要が出た場合 |
| `meeting-minutes-ingest` | 2026-10-23 | 同上 | `meeting-minutes` | 同上 |
| `auth-preflight` | 2026-10-23 | 呼出 0。症状表は共通ルール・gws Runbook と同文 | `op-cli-runner`（`references/preflight.md`、`scripts/auth_preflight.py`） | 1Password 以外の認証系が主経路になった場合 |
| `multi-account-scheduling` | 2026-10-23 | 呼出 1。ACL 手順は `gws-cli-runner` と同文 | `gws-cli-runner`（`references/calendar.md`、`scripts/free_slots.py`） | gws 以外のカレンダー provider を跨ぐ必要が出た場合 |
| `external-report` | 2026-10-23 | 呼出 0。送付前検品は `doc-grill` が担う | `doc-grill`（`references/external-report-standard.md`） | 外部報告書の雛形が `doc-grill` の検品ゲートと分離して必要になった場合 |
| `agent-env-parity` | 2026-10-23 | ルーティング文書のみで固有ロジック無し | `skill-manager` の `parity` コマンド | 検査対象が skill-manager の範囲（skill / 設定 / クラウド）を超えた場合 |
| `ghq-repo-placement` | 2026-10-23 | 共通ルールの ghq 規則と重複 | `.chezmoitemplates/agents-common.md` の 1 行 | ghq 以外の配置規則（monorepo / vendor 管理）が必要になった場合 |
| `gemini-cli-runner` | 2026-10-23 | 呼出 0。model_registry が Gemini を route に使わない（2026-07-25 判断） | なし（CLI の導入は `bootstrap-web` に残す） | model_registry で Gemini を route に戻した場合 |
| `copilot-cli-runner` | 2026-10-23 | 呼出 0。固有ロジックほぼ無し | なし（CLI の導入は `bootstrap-web` に残す） | Copilot CLI を role の provider として採用した場合 |
| `agent-orchestration-evaluator` | 2026-10-23 | 呼出 0。監査専用 | `agent-orchestrator/references/orchestration-invariants.md` | オーケストレーション監査を独立 role として回す場合 |
| `model-tuning` | 2026-10-23 | 呼出 0。検証済み reference が 1 世代分のみ | `agent-orchestrator/references/model-profiles.md` | 複数世代の tuning 差分を比較運用する場合 |
| `ai-usage-coach` | 2026-10-23 | 呼出 1。最大サイズで evaluator 3 本に依存 | `agent-orchestrator` references（Promotion Candidate Score）。`scripts/ai-usage-aggregate.py` は dotfiles `scripts/` に残置 | 利用ログの定期レビューを運用に組み込んだ場合 |
| `onepassword-secret-materialize` | 2026-10-23 | `op-cli-runner` と担当範囲（`op` 実行と `opmaterialize`）が重なり、`op-cli-runner` 側が復元方針を参照するだけだった。ADR-0072 ではラッパー編集中のため見送り | `op-cli-runner`（`references/materialize.md`、`scripts/opmaterialize`） | secret-backed file の運用が `op` 以外のバックエンドを持つなど、`op-cli-runner` と分ける必要が出た場合 |

退避手順（配備先 3 箇所。`~/.agents/.skill-lock.json` は backup を取ってから該当エントリを外す）:

```bash
d="$HOME/.local/share/skill-retired/2026-10-23"
for s in code-evaluator docs-evaluator docs-entrypoint-check soundcore-minutes meeting-minutes-ingest \
         auth-preflight multi-account-scheduling external-report agent-env-parity ghq-repo-placement \
         gemini-cli-runner copilot-cli-runner agent-orchestration-evaluator model-tuning ai-usage-coach \
         onepassword-secret-materialize; do
  for base in "$HOME/.claude/skills" "$HOME/.agents/skills" "$HOME/.codex/skills"; do
    tag="$(basename "$(dirname "$base")")"   # .claude / .agents / .codex
    [ -d "$base/$s" ] && mkdir -p "$d/$tag" && mv "$base/$s" "$d/$tag/$s"
  done
done
cp "$HOME/.agents/.skill-lock.json" "$d/skill-lock.json.bak"
```

退避後は manifest どおり `gh skill install` をやり直し、`skill-manager` の `doctor` で `retired_skills` / `first_party_sync` が NO_ISSUES であることを確認する。2026-10-23 以降は `scripts/deploy-skills`（`chezmoi apply` 経由）がこの表と撤去済み見出しを読み、該当ディレクトリを同じ退避先へ自動で mv する（`~/.agents/.skill-lock.json` の整理は引き続き手動）。

## Third-party external skills

third-party external skill はここへ追加で列挙する。有効な skill は先頭に、撤去済み skill は撤去記録と再導入条件として後ろに残す。撤去済み skill がまだ `~/.claude/skills` / `~/.agents/skills` / `~/.codex/skills` に残っている場合は `gh skill remove <name> --agent <agent> --scope user` で外すか、`~/.local/share/skill-retired/<date>/` へ退避（移動）する。

### `natural-japanese`

- upstream: [coji/natural-japanese `skills/natural-japanese`](https://github.com/coji/natural-japanese/tree/main/skills/natural-japanese)（MIT）
- pin: `9a78a42964096da509b8f3e011f0085a5f080151`（main HEAD, 2026-09-04。v1.5.0 以降の「読者層の特定」step を含む）
- status: 有効（2026-09-23 導入、ADR-0066）。Claude Code / Codex の user scope
- reason: 対外文書（提案書・報告書・スライド）の構成・読みやすさ・AI 臭と翻訳調の除去。国内の公開 skill で設計の質が最も高く、書き換えすぎと捏造の歯止めを持つ
- 注意:
  - メールの型と敬語は扱わない。そこは `japanese-business-writing` が担う
  - lint 系 scripts は `uv run`（PEP 723、`sudachipy` を初回に PyPI から取得）が前提。`uv` の無い環境では skill の規定どおり `references/manual-checklist.md` で代替される
  - `scripts/semantic.py` は `sentence-transformers` / `torch` と約 1GB のモデル取得、`trust_remote_code=True` を伴う。opt-in のため既定では動かないが、実行させないこと
  - 中間ファイルを scratchpad / `mktemp -d` に置いて完了時に削除する指示は、共通ルール（`.context/` 利用・artifact 保持）が下限として優先される

### `japanese-business-writing`

- upstream: [RobTar97/japanese-writing-skills `skills/japanese-business-writing`](https://github.com/RobTar97/japanese-writing-skills/tree/main/skills/japanese-business-writing)（MIT）
- pin: `e4b1700464219c60da786f005a061bccffbbd4e3`（main HEAD, 2026-08-06）
- status: 有効（2026-09-23 導入、ADR-0066）。Claude Code / Codex の user scope
- reason: 社外メール・チャットの作法、敬語（尊敬語・謙譲語Ⅰ/Ⅱ・丁寧語）と内/外の切り替え、丁寧さの 3 段階、事実・約束を捏造しない truth ledger。`natural-japanese` が扱わない対外連絡を補う
- 注意: ★0 の新しい repo のため、pin 更新時は SKILL.md と `references/` を全文レビューしてから上げる。同 repo の `natural-japanese-writing` / `japanese-product-localization` は重複・用途外のため入れない

#### Claude Code / Codex install（`natural-japanese` / `japanese-business-writing` 共通）

```bash
gh skill install coji/natural-japanese skills/natural-japanese --pin 9a78a42964096da509b8f3e011f0085a5f080151 --agent claude-code --scope user
gh skill install coji/natural-japanese skills/natural-japanese --pin 9a78a42964096da509b8f3e011f0085a5f080151 --agent codex --scope user
gh skill install RobTar97/japanese-writing-skills skills/japanese-business-writing --pin e4b1700464219c60da786f005a061bccffbbd4e3 --agent claude-code --scope user
gh skill install RobTar97/japanese-writing-skills skills/japanese-business-writing --pin e4b1700464219c60da786f005a061bccffbbd4e3 --agent codex --scope user
```

> 上の 4 行を認証なしで続けて実行すると、GitHub API の上限（60 回/時）に当たる（上限の対象は 1 行あたり 33 回または 13 回、合計 92 回。2026-12-25 実測）。手動で実行するときは `ghrun gh skill install ...` と token を付けること。`scripts/deploy-skills` は skill 1 本につき 1 回だけ取得し、Codex 用は取得したコピーを複製する（合計 46 回。ADR-0073 の 2026-12-25 その 2 の追記）。
>
> `gh skill install --pin` は取得できたファイルから順に配備先へ書き、`SKILL.md` には取得の途中でも pin を入れる。途中で失敗・中断すると、pin の入った書きかけが配備先に残り、`scripts/deploy-skills` はそれを pin 一致として skip する。手動の install が途中で失敗したときは、`<配備先>/<skill>` を消してからやり直すこと。`scripts/deploy-skills` 自身の install が失敗・中断したときは、script が旧コピーを戻すか、旧コピーが無ければ書きかけを消す（ADR-0073 の 2026-12-25 その 4 の追記）。

pin を上げるとき、skill を追加・削除するときは、この節と `scripts/skill-lists.sh` の `third_party_pins` を同時に更新する（`scripts/deploy-skills` の preflight が一致を検査する。`bootstrap-web` / `verify-cloud-parity` は `skill-lists.sh` を読むので個別更新は不要）。`scripts/deploy-skills` は配備コピーの `metadata.github-pinned` が同じ SHA なら skip し（GitHub へ接続しない）、違えば旧コピーを一時ディレクトリへどかしてから上記と同じ `gh skill install --pin` を実行する（公開 repo の匿名取得で、GitHub 認証は不要）。

### `gws-*`（撤去済み）

- upstream: [googleworkspace/cli `skills/`](https://github.com/googleworkspace/cli/tree/main/skills)
- status: **撤去済み（2026-09-15）**。`gws-shared` / `gws-drive` / `gws-drive-upload` は first-party の `gws-cli-runner` に吸収した
- reason: upstream 本文が素の `gws auth login` を案内しており、この環境の「gws は常に `gws-account <profile>` 経由」ルール（ADR-0048）と衝突する。認証・アカウント境界を持つ `gws-cli-runner` を唯一の入口にする
- prerequisite（継続）: `googleworkspace-cli` 自体は `gws-cli-runner` が使うため引き続き必要。macOS は `Brewfile`、web セッションは `scripts/bootstrap-web` が GitHub release（`v0.22.5`, gnu build）から導入する
- 再導入条件: upstream skill が `gws-account` 相当のプロファイル指定を前提にするか、`gws-cli-runner` が upstream の per-service 手順を wrap しきれなくなった場合に再検討する。再導入時は pin を `googleworkspace-cli` のバージョンに揃える

### `empirical-prompt-tuning`

- upstream: [mizchi/chezmoi-dotfiles `dot_claude/skills/empirical-prompt-tuning/SKILL.md`](https://github.com/mizchi/chezmoi-dotfiles/blob/main/dot_claude%2Fskills%2Fempirical-prompt-tuning%2FSKILL.md)
- status: **unavailable (upstream removed)**。2026-06-19 時点で upstream raw URL が HTTP 404 を返し、`mizchi/chezmoi-dotfiles` main から削除されている。
- 復元可否: 現在は復元不可。`scripts/bootstrap-web`（web サブセット）の対象外であり、グローバルにもインストールされていない前提で扱う。
- install mode: fetch upstream `SKILL.md`, stage it locally, then install with `gh skill --from-local`
- reason: upstream repo is not a publisher-layout repo, so direct `gh skill install OWNER/REPO skill` is unavailable
- update note: upstream が復活したら下記 refresh 手順で再導入し、status を戻すこと。それまで refresh 手順は失敗する。

#### Claude Code / Codex refresh

`chezmoi source-path` の root で実行する。

```bash
mkdir -p .context/skill-bootstrap/empirical-prompt-tuning/skills/empirical-prompt-tuning
curl -L --fail --silent --show-error \
  'https://raw.githubusercontent.com/mizchi/chezmoi-dotfiles/main/dot_claude/skills/empirical-prompt-tuning/SKILL.md' \
  -o .context/skill-bootstrap/empirical-prompt-tuning/skills/empirical-prompt-tuning/SKILL.md
gh skill install ./.context/skill-bootstrap/empirical-prompt-tuning empirical-prompt-tuning --from-local --agent claude-code --scope user --force
gh skill install ./.context/skill-bootstrap/empirical-prompt-tuning empirical-prompt-tuning --from-local --agent codex --scope user --force
```

### `grill-me`（撤去済み）

- upstream: [mattpocock/skills `skills/productivity/grill-me`](https://github.com/mattpocock/skills/tree/main/skills/productivity/grill-me)
- status: **撤去済み（2026-09-15）**。Claude Code は built-in `anthropic-skills:grill-me` で代替し、Codex は代替なし
- reason: upstream 本文が `/grilling` 参照のみの stub で、単体では機能しない。Claude 側は同名 built-in と `/grill-me` の解決が曖昧になり、Codex 側は壊れた stub に当たる
- 再導入条件: upstream が `grilling` 本体を同梱するか、Codex 側で複数解釈の確認フローが必要になった場合に、`gh skill preview mattpocock/skills grill-me` で本文を確認してから判断する
