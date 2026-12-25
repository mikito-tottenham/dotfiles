---
title: "ADR 0025: skill 一覧は source-aware identity で集約する"
status: accepted
date: 2026-04-20
worked_at: 2026-04-20 09:26 JST
agent_model: GPT-5 Codex
updated_at: 2026-12-25
updated_by_agent_model: "Claude Fable 5.2 (claude-fable-5-2)"
---

# ADR 0025: skill 一覧は source-aware identity で集約する

## Context

Claude Code と Codex の両方で、session に渡される skill catalog には複数ソースの skill が混在する。
少なくとも次の source が存在する。

- user / global skill
- project skill
- plugin / marketplace skill
- Codex `.system` skill

Claude Code では plugin skill が namespaced に見えるケースがある一方、
context usage や一部ログでは bare name に見えることもある。
Codex 側の session log でも、同名 skill が複数回 `Available skills` に含まれる記録がある。

この状況で bare skill name だけを key にして一覧を平坦化すると、
実在する複数 entry の区別が消え、collision の見落としや誤った優先判定につながる。

## Decision

- `skill-manager` の skill inventory は source-aware identity で集約する。
- inventory の単位は bare skill name ではなく、少なくとも source type と source identity を含む。
- plugin / marketplace skill は、host が namespace を提供する場合はその namespace を保持する。
- 同じ bare skill name が複数 source に存在する場合、黙って 1 つに畳み込まず collision として扱う。
- 自動優先を持つのは Codex `.system` collision のみとし、それ以外は source を見える形で併記する。

## Consequences

- plugin skill と user/project skill の重名を見落としにくくなる。
- host ごとの見え方が違っても、`skill-manager` 側では provenance を保った inventory を返せる。
- inventory 出力は `bare_name`、`display_name`、`source_type`、`source_id`、`identity`、`collisions` などの source-aware field を前提に扱う。
- 将来 `plugin-collision` や `source-preferred` 系の診断を追加しやすくなる。
- 単純な `name -> one entry` のデータモデルは使えなくなるため、一覧・doctor・表示側は source-aware な key で扱う必要がある。

## 追記（2026-12-25）: collision は、同じ host の catalog に並ぶ source どうしに限る

### 経緯

「同じ bare skill name が複数 source に存在する場合は collision として扱う」という決定を、`list` と doctor は host を区別せずに当てていた。Claude Code の plugin の skill と Codex の plugin の skill は、同じ session の catalog に並ばない。それでも名前が同じなら collision に数えていた。実環境では、Claude Code に入れた文書用 plugin の `pdf` と、Codex に同梱の plugin の `pdf` が、この理由で報告されていた。

ADR-0026 の追記で、Codex 側の manifest の `skills` が配列でも読めるようにした。host を区別しないままだと、Claude Code と Codex の両方に入れた同じ plugin の skill が、すべて collision になる。

### 決定

- source の種類ごとに、その skill が現れる host を決める。Claude Code の plugin は Claude Code だけ、Codex の plugin と `.system` は Codex だけとする。user / project の skill は両方の host に現れるものとする（両方へ配備する運用であり、これまでの判定を変えないため）。
- 同じ host に 2 つ以上の source が並ぶ bare name だけを collision とする。報告する member も、その host で並ぶものに限る。
- `.system` を優先する扱い（`system-preferred`）は変えない。

### 影響

- Claude Code の plugin の skill と、Codex の plugin または `.system` の skill が同名でも、報告しなくなる。
- user / project の skill と、plugin または `.system` の skill が同名のときは、従来どおり報告する。
- 同じ host の中の重なりは、中身が同じでも畳み込まず、従来どおり報告する。

### 検証

- 作り物の環境（`SKILL_MANAGER_CLAUDE_HOME` などを一時フォルダへ向けた）で、修正前と修正後の doctor を同じ入力に当てた。
  - 修正前は報告し、修正後は報告しない: Claude Code の plugin と Codex の plugin の同名、Claude Code の plugin と Codex の `.system` の同名。
  - 修正の前後とも報告する: Codex の 2 つの plugin の同名、user の skill と Claude Code の plugin の同名、user の skill と Codex の `.system` の同名（`system-preferred`）。
  - 修正後だけ報告する: user の skill と、`skills` を配列で宣言した Codex の plugin の skill の同名。修正前は配列を読めず、Codex 側の skill が見えていなかった。
- 実環境では、修正の前後とも `pdf` と `visualize` の 2 件が報告される。どちらも、Codex の中で 2 つの plugin が同じ名前の skill を持つという内容になった。修正前の `pdf` は、Claude Code の plugin と Codex の plugin を並べた報告だった。
