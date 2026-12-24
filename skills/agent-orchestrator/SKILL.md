---
name: agent-orchestrator
description: "Plan and coordinate delegated work across agents and runners. Use when splitting independent work packages, selecting role routes through rules/model_registry.yaml, or managing delegated execution. Use when asked to 司令塔として進める, オーケストレーションする, マルチモデルで分担する, Codexへ委譲する, or Claudeへ委譲する. Also use to audit orchestration boundaries (self vs Self-Elision, runner ownership, explicit fallback) or to tune AGENTS.md / CLAUDE.md / skill / prompt text for a current model generation (委譲境界を監査, モデル向けに調整)."
---

# Agent Orchestrator

Claude Code / Codex いずれかの親エージェントが、委譲すると決めた作業を role に分類し、
resolver の解決結果に従って runner skill または同 provider の subagent へ委譲する。

既定の実行者は親である。委譲するのは、親 AI の正規指示ファイル(AGENTS-common の
委譲条項)が定める条件(文脈の切り離し・並列化・ツールや指示の分離・独立レビュー・
別利用枠でのコスト優位)に当たる作業だけで、役割分担だけを理由に委譲しない。
委譲した作業は成果物を `.context/` に観測可能な形で残し、レビューと再実行を可能にする。

## Model resolution

**正本**: `rules/model_registry.yaml`(この skill ディレクトリ内)。

- role → provider / model / effort / 実行モードの解決はすべて registry を読む。
  この SKILL.md 本文や委譲 prompt にモデル名・effort を書き写さない
  (本文中にモデル名が現れる場合は非正本の例示にすぎない)。
- skill 固有の割り当てが必要な場合は `skills.<skill>.roles.<role>` を追加し、
  グローバル `roles` を既定として扱う。
- registry の変更は dotfiles repo の正本を編集し、`gh skill install` で再配備する。

### Parent-relative resolution

- 解決は 2 段で行う: (1) `provider: parent` の role は親自身の provider キーへ
  置換する(規則の正本: registry `provider_resolution`)。(2) 確定した provider と
  親の異同で実行モードを決める(正本: `providers.*.self_elision`)。
  親と同じ provider へは親 provider の subagent 機構、異なる provider へは
  対応する cli_runner を使う。
- 解決した model が親と同じ場合は registry `model_elision` に従い、文脈の切り離し・
  並列化・ツールや指示の分離・独立レビューのどれにも当たらなければ親が直接実行する。

## Workflow

1. **分類 (self)**: 依頼をワークパッケージに分解し、委譲条件に当たるパッケージにだけ
   registry の role を 1 つ割り当てる。迷ったら `use_for` の記述で選ぶ。委譲条件に
   当たらないパッケージは親が直接実行する(委譲の固定費が実行コストを上回るため)。

   逆に、実行ループの兆候(同種ツール呼び出しの連続。閾値・例外は AGENTS.md の
   反復スクリプト化ルールに従う)を検出したパッケージは、親でターン実行を続けず、
   スクリプト化(スクリプト生成は worker へ委譲可)または worker role への委譲へ
   切り替える。
2. **解決 (self)**: `rules/model_registry.yaml` を読み、role の
   provider / mode / model / effort を確定する。`tier: dynamic` の role は、
   registry の `tiers` を**統一軸(目安)**としてタスク内容から柔軟に推論する:
   - 判断に迷う、またはモデル特性の差が効きそうな場合は
     `references/model-profiles.md` を読んで判断材料にする(いつ読んでもよい)
   - 目安: 迷ったら 1 段下の tier から。同 tier 内は registry の既定に寄せ、
     Claude Code のハーネスが必要な実行やモデル特性が合う場合は claude 列
   - 選んだ tier・列と理由を一言で artifact または報告に残す。目安から
     逸脱した場合は逸脱理由も残す(監査可能性のため)
   - 委譲の実測で得た知見(得意・不得意・失敗パターン)は
     model-profiles.md の実測メモへ追記し、恒久的な傾向は registry へ昇格する
3. **委譲**:
   - `mode: cli_runner` → provider 対応の runner skill を **必ず読み込み**、その契約に
     従って実行する。runner が prompt file / stream log / timeout / expected artifact /
     summary / failure report を所有する。runner のコマンド詳細をこの skill や
     委譲 prompt に複製しない。registry が model / effort を指定する role では、
     runner のモデル指定オプションでその値を渡す(`null` は省略)。
   - `mode: agent_tool` → 親 provider の subagent 機構(Claude Code: Agent tool、
     Codex: custom agent)で起動する。registry の `subagent` は custom agent 名、
     `model` / `effort` は各ハーネスが対応する指定へ使う(省略すると親・ハーネス既定へ
     落ち tier 未適用になるため、registry が tier を持つ role では必ず明示する)。
   - `mode: self` → 親が直接行う(既定。委譲条件に当たらない作業すべて)。
4. **検査 (self)**: 各委譲の期待 artifact が実体化しているか、runner の summary が
   success かを確認する。runner の成功は「実行と artifact 実体化」だけを保証する。
   内容の品質判断は親の責務として必ず中身を読む。
5. **統合・報告 (self)**: 成果を統合し、採否を裁定し、ユーザーへ報告する。
   委譲先に統合・最終報告・他 worker 成果物の閲覧をさせない(明示した場合を除く)。

## Delegation prompt contract

委譲 prompt(runner の `prompt.md` / subagent prompt)には最低限これを含める:

- role と担当範囲、作業ディレクトリ
- 目的・背景・制約(委譲先は親の会話コンテキストを持たない前提で書く)
- 期待 artifact のパスと成功条件
- 許可する副作用(既定: 指定 artifact の生成以外の変更禁止)
- 証拠ルール(推測と事実の区別、参照したファイル/URL の明記)
- blocked 時の報告方法(勝手に仕様を発明せず blocked を明示する)

## Artifacts

- Phase / Step を持つ作業は AGENTS.md の artifact gate に従い
  `.context/<task-or-date>/<nn>-<phase-name>.(md|json)` を作ってから遷移する。
- 並列ワークパッケージは `.context/<task>/wp<n>-<name>/` に分ける。
- 外部 CLI へ並列委譲するときは、先に 1 本だけ起動して認証と利用枠を確かめてから
  残りを起動する(2026-12-24 に Codex へ 8 本を同時に委譲し、全件が利用枠超過で失敗した)。
- 各 runner run は runner 契約どおり `.context/<task>/`(または wp ディレクトリ)配下に
  ログ一式を残す。証拠 artifact は手編集しない。

## Failure handling

- runner 失敗時はまず `summary.json` の `failure_reasons` と `failure.md` を読み、
  原因を分類してから対処する(timeout / auth / モデル指定ミス / artifact 未生成 など)。
- 委譲先が blocked を報告した、または成果物が品質不足のときは、**tier を 1 段昇格して
  再委譲**する(能力不足が原因の場合)。原因が prompt の情報不足なら同 tier で
  prompt を直して再委譲する。昇格したことと理由を報告に残す。
- 委譲失敗を理由に**親が黙って worker role を代行しない**。fallback は
  「tier 昇格して再委譲」「ユーザーへ blocked 報告」のように明示的に選び、報告に残す。
- エラーを迂回して進めた場合の bypass remediation review(恒久対策レビュー)は、
  親 AI の正規指示ファイル(AGENTS-common)の規則を正本とし、発動条件と整理項目は
  そこに従う。本 skill では再定義しない。

## References

- `references/model-profiles.md`: tier ladder 上のモデル特性、実行経路の差、
  指示文書・prompt を現行モデル世代へ合わせる典型修正パターン(A〜L)と世代差分。
  `tier: dynamic` の判断時、または AGENTS.md / SKILL.md / prompt のモデル世代棚卸し時に読む。
- `references/orchestration-invariants.md`: 委譲境界の不変条件(self ≠ Self-Elision、
  runner 所有権、暗黙 fallback 禁止、coverage-first finding)と、反復する無駄を
  恒久化するかを決める Promotion Candidate Score。orchestration 文書や委譲 prompt を
  監査・修正するとき、恒久対策レビューで durable home を選ぶときに読む。

## 発動

- この skill の明示呼び出し(またはオーケストレーション要求の検出)でフル稼働する。
- 常時の委譲判断基準は親 AI の正規指示ファイル(Claude Code:
  `~/.claude/CLAUDE.md`、Codex: `~/.codex/AGENTS.md`)側のルールが担い、そこから
  本 skill と registry を参照する。両者が矛盾した場合は registry を正とする。
