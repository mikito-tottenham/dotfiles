---
title: "Align Codex and Claude Workspace Layout"
date: 2026-12-16
worked_at: 2026-12-16 JST
agent_model: "Claude Fable 5.2 (claude-fable-5-2)"
status: accepted
related_adr: ["0045", "0058", "0073", "0076"]
---

# ADR 0087: Codex と Claude Code で、読み込む指示・skill・リポジトリの置き場を揃える

## Context

2026-12-16 にユーザーから、Codex と Claude Code で使い勝手が違う、2 台の Mac で構成が同じか見直してほしいと依頼があった。1 台目を実測し、次の 3 つを確認した。

1. **repo-sync が、使っていない ghq root を更新していた。** ghq root は `~/.zshenv.local`（machine-local）の `GHQ_ROOT` だけで `~/Claude/ghq` に向けていた。launchd は zsh の設定を読まないため、repo-sync は ghq の既定の `~/ghq` を root とみなし、そこへ clone して追従させていた。もう 1 つの走査先 `~/Claude` は深さ 4 までしか見ないので、`~/Claude/ghq/github.com/<owner>/<repo>` には届かない。普段使う checkout は 1 つも追従していなかった。
2. **Codex は git root より上の `AGENTS.md` を読まない。** `codex debug prompt-input` で確かめると、`~/Claude` 直下では `~/Claude/AGENTS.md` が入るが、その配下のリポジトリで起動すると入らない。組織とアカウントの対応表が抜け、アカウントの取り違えにつながる。
3. **Codex の skill の見え方が違う。** `~/.agents/skills` と `~/.codex/skills` の両方に同じ skill を置いていた（ADR-0073）ため、一覧に二重に出ていた。また、リポジトリ専用の skill を `.claude/skills/` だけに置いたリポでは、Codex から見えない。

## Decision

1. `GHQ_ROOT` の既定値を `dot_zshenv` に置く。`~/Claude` があり、`~/.zshenv.local` などで未設定のときだけ `~/Claude/ghq` にする。repo-sync の LaunchAgent には、同じ条件で `GHQ_ROOT` を環境変数として渡す。
2. repo-sync は、同じ GitHub リポジトリの checkout が複数あっても全部を追従の対象にする。従来は走査で先に見つかった 1 つだけで、普段使う側が漏れることがあった。自動更新の条件（追跡ファイルの変更なし、fast-forward のみ）は変えない。
3. Codex のグローバル指示に「`~/Claude` 配下では最初に `~/Claude/AGENTS.md` を読む」を足す。対応表の中身は、このリポジトリが公開のため書かない。
4. Codex の skill の配備先を `~/.agents/skills` だけにする。`gh skill install --agent codex` の書き込み先と同じ。`scripts/deploy-skills` は、`~/.codex/skills` の同名コピーを削除せず `~/.local/share/skill-retired/<date>/codex-skills/` へ退避する。Codex 同梱の skill（`.system` など）は触らない。`bootstrap-web`・`verify-cloud-parity`・`opmaterialize` のラッパー・skill-manager の `doctor` も同じ配備先に合わせる。ADR-0073 の「`~/.codex/skills` へ rsync する」はこの決定で置き換える。
5. リポジトリ専用の skill は `.claude/skills/` を正本とし、`.agents/skills/` に相対 symlink を置く（ADR-0076 決定 4 を、共通ルールとして全リポに広げる）。グローバルと同名のもの、Claude Code 専用のもの、リポの指示がミラーを禁じている場合は置かない。

## Alternatives Considered

- **Codex の `project_root_markers` を変えて `~/Claude` を root にする**: worktree で起動すると、本体の checkout と worktree の `AGENTS.md` が両方入る。リポの指示が `project_doc_max_bytes` の上限にかかるおそれもある。
- **対応表を共通ルールへ移す**: 公開リポジトリに組織と非公開リポの対応が載る。
- **`~/.codex/skills` を残して `~/.agents/skills` をやめる**: `gh skill install` の書き込み先と逆になり、install のたびに移す処理が要る。
- **`repo-sync` に root を直書きする**: 対話シェルの `ghq get` と食い違う余地が残る。

## Consequences

- `~/ghq` は更新されなくなる。未 push の作業が残っている checkout があるため、自動では消さない。整理はユーザーの指示を受けて行う。
- `~/Claude/AGENTS.md` と `~/Claude/README.md` は引き続き git 管理外で、マシン間で自動では揃わない。
- Codex には Claude Code の hook（コマンド連結の防止、マージ判定、ブラウザの制限、artifact gate）に当たるものがまだ無い。この ADR では扱わない。
