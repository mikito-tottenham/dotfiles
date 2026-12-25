---
title: "ADR 0026: skill-manager は Codex plugin inventory と health check も扱う"
status: accepted
date: 2026-04-20
worked_at: 2026-04-20 10:12 JST
agent_model: GPT-5 Codex
updated_at: 2026-12-25
updated_by_agent_model: "Claude Fable 5.2 (claude-fable-5-2)"
---

# ADR 0026: skill-manager は Codex plugin inventory と health check も扱う

## Context

Codex 0.121.0 では marketplace と plugin cache が実装されており、
実際の skill availability には direct install だけでなく plugin-provided skill も含まれる。

このため `skill-manager` が direct install と Claude marketplace だけを見ていると、
Codex 側で実際に使える機能の棚卸しが不完全になる。

また Codex CLI には現時点で `marketplace list` 相当の inventory コマンドがなく、
実状態を確認するには少なくとも次を読む必要がある。

- `~/.codex/config.toml`
- `~/.codex/plugins/cache/*/*/*/.codex-plugin/plugin.json`
- `~/.codex/.tmp/bundled-marketplaces/*/.agents/plugins/marketplace.json`

## Decision

- `skill-manager` の責務に Codex plugin inventory と health check を含める。
- Codex plugin の control plane は `~/.codex/config.toml` と marketplace metadata とみなす。
- Codex plugin の realized state は `~/.codex/plugins/cache` とみなす。
- plugin が提供する skill は `codex_plugin` source として source-aware inventory に含める。
- Codex plugin は direct install skill と同一視せず、別 source として collision 判定に載せる。

## Consequences

- `list` は Codex plugin の `enabled` / `configured` / `cached` / `available` を返せる。
- `doctor` は Codex plugin config, cache, `skills`, `apps`, `mcpServers` の欠落を検出できる。
- Codex plugin 由来 skill と direct install skill の重名を区別して扱える。
- plugin lifecycle は `gh skill` / `skills.sh` の lifecycle と混線させずに管理できる。

## 追記（2026-12-25）: plugin の検査を、Codex と Claude Code が実際に読む形に合わせる

### 経緯

doctor は毎回 fail 4 件・warn 17 件を出していた。`~/.codex` と `~/.claude/plugins` の実物と読み比べると、fail 3 件と warn 15 件は、状態は正常なのに doctor が読めていないだけだった。

- **manifest の置き場所。** Codex は、Claude Code の marketplace から入れた plugin を `.claude-plugin/plugin.json` のまま cache に置くことがある。doctor は `.codex-plugin/plugin.json` がある revision だけを cache とみなしていたので、有効で cache もある plugin 2 つを `CODEX_PLUGIN_CACHE_MISSING`（fail）にしていた。Codex 0.167.0 の本体には、manifest の置き場所として `.codex-plugin`・`.claude-plugin`・`.cursor-plugin` の 3 つが並んでいる。`codex plugin list --json` も、この 2 つを installed・enabled と返した。
- **`skills` が配列の manifest。** Claude Code の marketplace から入れた plugin の `.codex-plugin/plugin.json` には、`skills` が path の配列で書かれているものがある。doctor は配列を文字列に変えて 1 本の path として扱い、`CODEX_PLUGIN_SKILLS_MISSING`（fail）にしていた。配列の path はどれも実在した。
- **遠隔のカタログから入れた plugin。** cache の `openai-curated-remote` の下にある plugin は、`config.toml` にも local の marketplace にも現れない。それぞれの plugin のフォルダには、Codex が書いた `.codex-remote-plugin-install.json`（`remote_plugin_id` を持つ）がある。doctor はこの目印を知らず、13 件を `CODEX_PLUGIN_CACHE_UNTRACKED`（warn）にしていた。
- **`skills` を書かない Claude Code の plugin。** marketplace の entry に `skills` が無い plugin を `PLUGIN_SKILLS_UNDEFINED`（warn）にしていた。`skills` は省略でき、省略しても plugin の `skills/` は読まれる（Claude Code の plugins reference）。手元の公式 marketplace の定義では、316 件のうち 313 件が `skills` を書いていない。
- **`agents/openai.yaml`。** project の skill にこのファイルがあるだけで `OPENAI_YAML_NOT_VALIDATED`（warn）を出していた。doctor が中身を検査していないことの表明で、ファイルを消さない限り消えない。

### 決定

1. Codex の cache は、revision のフォルダに 3 つの manifest のどれかがあれば cache とみなす。
2. manifest の `skills` は、path 1 本でも path の配列でも受ける。配列は 1 本ずつ実在を確かめ、無い path を `CODEX_PLUGIN_SKILLS_MISSING` として報告する。`apps`・`mcpServers` が path ではない値（manifest に直接書いた object など）のときは、path として検査しない。
3. 有効でも marketplace の定義にも無い cache は、remote install の目印（空でない `remote_plugin_id`）があれば `CODEX_PLUGIN_REMOTE_INSTALLED`（pass）とする。目印が無ければ、従来どおり `CODEX_PLUGIN_CACHE_UNTRACKED`（warn）とする。
4. Claude Code の marketplace の entry に `skills` が無い plugin は、installPath があれば `PLUGIN_OK` とする。`list` が同じ理由で付けていた warning もやめる。
5. `OPENAI_YAML_NOT_VALIDATED` は warn ではなく pass として記録だけ残す。

同名の skill の扱い（collision）の見直しは ADR-0025 の追記に書いた。

### 採らなかった案

- **marketplace 名（`openai-curated-remote`）で判定する案。** 名前ではなく Codex が書いた目印で判定すれば、同じ名前のフォルダへ手で置いた cache を見逃さない。
- **`skills` を宣言しない plugin の `skills/` を棚卸しに含める案。** Claude Code は既定の `skills/` を読むが、Codex が既定で読むかは確かめていない。`list` と collision が数える skill は、従来どおり manifest が宣言したものだけにした。宣言の無い plugin の skill どうしの重なりは、引き続き検出しない。
- **`agents/openai.yaml` の検査を doctor に実装する案。** doctor は YAML parser を持たない。手書きの検査を足すと、新しい誤検出の元になる。
- **summary に `info` の区分を足す案。** 出力の形（`pass` / `warn` / `fail`）が変わるのでやめた。

### 検証

配備の前に、正本の script で確かめた結果である。

- 実環境の doctor は、修正前が pass 130 / warn 17 / fail 4、修正後が pass 147 / warn 4 / fail 1 だった。warn 4 件のうち 2 件は、正本を変えたので配備先が古いという `FIRST_PARTY_CONTENT_STALE` である。registry・source_drift・source_branch・retired_skills・deprecated_commands・codex_presence・agents_integrity の結果は、修正の前後で同一だった。
- 残った fail 1 件は実際の不整合である。Claude Code の `installed_plugins.json` が指す cache のフォルダが無い（`PLUGIN_INSTALL_PATH_MISSING`）。doctor は直さず、利用者が plugin を入れ直す。
- 残りの warn 2 件は、Codex の cache の中で同じ名前の skill が 2 つの plugin にあるという報告で、実物と合っている。
- 作り物の環境（`SKILL_MANAGER_CLAUDE_HOME` などを一時フォルダへ向けた）で、修正前と修正後の doctor を同じ入力に当てた。
  - 修正後に pass へ変わる: `.claude-plugin` だけ・`.cursor-plugin` だけの cache、`skills` の配列がすべて実在する plugin、`mcpServers` を object で書いた plugin、目印のある遠隔 install、`skills` を書かない Claude Code の plugin。
  - 修正後も fail のまま: cache のフォルダが無い plugin、manifest が 1 つも無い revision、`skills` の配列の 1 本が無い plugin、`skills` の path（文字列）が無い plugin、Claude Code の installPath が無い plugin、列挙した skill の `SKILL.md` が無い plugin。
  - 修正後も warn のまま: 目印の無い cache、`remote_plugin_id` が空白の目印。
- `scripts/skill-quick-validate skills/skill-manager` は exit 0 だった。
- この試験の script は `.context/` に置いたもので、repo には入れていない。
