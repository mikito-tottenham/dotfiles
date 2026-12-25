---
title: "Deploy, Retire, and Sync Distributed Skills Through chezmoi apply"
date: 2026-10-23
worked_at: 2026-10-23 JST
agent_model: "Claude Fable 5.1 (claude-fable-5-1)"
status: proposed
related_adr: ["0045", "0058", "0069", "0072"]
updated_at: 2026-12-25
updated_by_agent_model: "Claude Fable 5.2 (claude-fable-5-2)"
---

# ADR 0073: 配布 skill の配備・撤去・Codex 同期を `chezmoi apply` で完了させる

## Context

first-party skill（`skills/`）と公開 third-party skill の配備は、`docs/skills-install-manifest.md` の
`gh skill install` 一覧を人が（または Agent がその場で書いた script が）実行する docs-only 運用だった。
AGENTS.md は「新しいマシン向けの復元情報は当面 script 化せず manifest を正本」とし、自動化はクラウドの
ephemeral 環境（`scripts/bootstrap-web`、ADR-0045・ADR-0058）に限っていた。

この運用で次の問題が繰り返し出た。

1. **配備漏れと stale。** 2026-10-03（ADR-0069）と 2026-10-23（ADR-0072）の Skill 棚卸しで、撤去済み skill が
   3 配備先（`~/.claude/skills`・`~/.agents/skills`・`~/.codex/skills`）に残り、`gh skill install -f` が正本から消えた
   ファイルを配備先に残すため `first_party_sync` が stale を報告した。2026-10-23 は再 install 後に 4 skill を
   `rm -rf` してやり直し、`metadata.local-path` が別 worktree を指す配備コピーも 2 本見つかった。
2. **ローカルだけ手動。** クラウドは `bootstrap-web` が `chezmoi apply` に続けて skill を復元するのに、
   ローカルは `chezmoi apply` を実行しても skill が揃わず、「apply は済んだが skill は古い」状態が起きた。
3. **同期箇所が 3 つ。** 期待リストが `bootstrap-web` の配列、`verify-cloud-parity` の `THIRD_PARTY_SKILLS`、
   manifest の install 行に分かれ、増減のたびに 3 箇所を手で合わせていた。

一方で、chezmoi には `run_onchange_` script があり、include した内容の hash が変わったときだけ再実行される
（前例: `run_onchange_after_bootstrap-repo-sync.sh.tmpl`）。配備機構そのものは `gh skill install --from-local`
のまま使える。

## Decision

1. **期待リストの正本を `scripts/skill-lists.sh` に一本化する。** `claude_skills` / `codex_skills`（配列名は従来どおり）と
   third-party の pin `third_party_pins`（`owner/repo|commit sha|path|name`）だけを定義する sourced ファイルとし、
   `scripts/bootstrap-web`・`scripts/verify-cloud-parity`・`scripts/deploy-skills` が source する。
   `bootstrap-web` の他の挙動（`cp -a` による first-party 配置、third-party の best-effort 取得、status.json）は変えない。
2. **ローカルの標準配備は `chezmoi apply` とする。** root の `run_onchange_after_deploy-skills.sh.tmpl` が
   `scripts/deploy-skills` を `exec` する。再実行トリガは 3 つの hash（`scripts/skill-lists.sh`、`scripts/deploy-skills`、
   `git ls-files -s skills` の出力）で、skill のリスト・配備 script・`skills/` ツリーの内容のどれかが変わったときだけ走る。
   `git ls-files -s` は index の blob hash を列挙するので commit / stage 済みの変更で発火し、未 stage の作業ツリー変更は
   拾わない。作業ツリー全体を毎 apply 走査する案（`find` + `sha256sum`）は数百ファイルの読み込みが常時乗るため採らず、
   未 stage の確認は `scripts/deploy-skills` の直接実行で行う。
3. **`scripts/deploy-skills` は冪等で、次を 1 回で行う。**
   - preflight: `gh` の有無（無ければ導入手順を出して exit 1）と、manifest の install 行集合（first-party 2 agent 分と
     third-party の `--pin` 行）が `skill-lists.sh` と一致すること。不一致なら差分を出して配備せず exit 1 する
     （**manifest 一致ゲート**。skill-manager の doctor は manifest の install 行を期待値に使うため、両者がずれたまま
     配備すると doctor が誤報する）。
   - 撤去: 3 配備先の first-party 由来ディレクトリ（`SKILL.md` の `metadata.local-path` が source root の `skills/` 配下、
     または manifest の「撤去済み」見出し・撤去表に載る名前）のうち現在の一覧に無いものを
     `~/.local/share/skill-retired/<YYYY-MM-DD>/{claude-skills,agents-skills,codex-skills}/` へ `mv` する。削除はしない
     （ADR-0069 決定 1）。`local-path` が無い skill（third-party、Codex 同梱の `.system` / `hatch-pet` 等）と、
     `local-path` が source 外を指す skill（別 publisher 由来）は触らず、後者はログに残す。
   - first-party: 配備先の既存ディレクトリを `rm -rf` してから、source root を cwd にして
     `gh skill install . <skill> --from-local --agent <agent> --scope user -f` を実行する。Codex は `~/.agents/skills` に
     入るので `rsync -a --delete` で `~/.codex/skills` へ同期する。agent ごとに 1 件、配備コピーの `metadata.local-path`
     が source root 配下を指すことを確認する。
   - third-party: `third_party_pins` どおり `gh skill install <owner/repo> <path> --pin <sha> --agent <agent> --scope user -f`
     を実行する。配備コピーの `metadata.github-pinned` が同じ SHA なら skip する（ネットワークも使わない）。
     当初案の「commit SHA で取得して `--from-local`」は、配備コピーに `local-path` が注入されて doctor の
     `source_drift` / `retired_skills` が `SOURCE_PATH_STALE` / `FIRST_PARTY_NOT_IN_SOURCE` を報告するため採らない。
     公開 repo の `--pin` 取得は GitHub 認証無しで動くことを実測した（2026-10-23、`GH_CONFIG_DIR` を空にして確認）。
   - 完了時に installed / retired / skipped / failed の件数を出し、失敗があれば exit 1 する。最後に
     `skills/skill-manager/scripts/executable_doctor.sh` の実行を案内する（実行はしない）。
   - 進捗はすべて stdout にログする（開始・対象数・各 skill・退避・完了・失敗。secret は含まない）。
4. **素の `gh` を呼ぶ例外。** 共通ルールは `gh` を `ghrun gh` 経由にするが、`deploy-skills` が使う `gh skill install` は
   `--from-local` も公開 repo の `--pin` 取得も GitHub 認証を要求しない。1Password がロックされていても
   `chezmoi apply` を止めないため、`bootstrap-web` と同じく素の `gh` を呼ぶ。`gh` の remote 操作をこの script に
   足すときはこの例外を見直す。
5. **二重実行防止。** `bootstrap-web` は `chezmoi apply` に `DOTFILES_SKIP_SKILL_DEPLOY=1` を付け、run_onchange 側は
   `CLAUDE_CODE_REMOTE=true` または `DOTFILES_SKIP_SKILL_DEPLOY=1` なら skip（exit 0）する。クラウドの skill 配備は
   引き続き `bootstrap-web` が担う。
6. **`gh` 不在時は exit 1。** run_onchange script は `gh` が無ければ WARN ではなく exit 1 で `chezmoi apply` を失敗させる。
   chezmoi は run_onchange の実行済み状態を script が成功したときだけ記録するので、exit 0 で抜けると `gh` 導入後も
   次の apply で再実行されず「apply は通ったが skill は未配備」が固定化する。exit 1 なら `gh` 導入後の apply で
   自動的に再試行される。新しいマシンの手順は `brew bundle`（Brewfile に `gh`）を `chezmoi apply` より先に実行する
   順へ README を改める。
7. **文書。** AGENTS.md の「当面 script 化せず」を撤回し、ローカルの標準配備を `chezmoi apply`、手動を
   `scripts/deploy-skills`、増減時の同期箇所を `scripts/skill-lists.sh` と manifest（install 行と撤去表）の 2 箇所に改める。
   manifest の install 行は手動復旧用の写しとして残す。

## Consequences

- **初回 apply の順序。** 新しいマシンでは `gh` が無いと `chezmoi apply` が deploy-skills で失敗する。README の
  手順を `brew bundle` → `chezmoi apply` の順に改めた。既存マシンでマージ直後に `chezmoi apply` すると、
  run_onchange が初回実行され、first-party 40 件（Claude 20 / Codex 20）を再 install する。
- **`chezmoi apply` の実行時間。** 配備が走る回は `gh skill install` 40 回と rsync 20 回で数秒〜十数秒増える。
  hash が変わらない回は run_onchange が走らないので増えない。
- **部分 apply との関係。** repo の CLAUDE.md は Agent に「対象 target を明示した apply」を求めている。target を
  明示した apply では run_onchange は走らないため、Agent が skill だけを配備するときは `chezmoi apply --include=scripts`
  か `scripts/deploy-skills` を使う。
- **対話プロンプトの既知事項。** `chezmoi status` が `MM` を示す target（2026-10-23 時点で `.gemini/settings.json`・
  `.qwen/settings.json`・`.ssh/config`。アプリ側が書き換えた設定）があると、引数なしの `chezmoi apply` は上書き確認の
  対話プロンプトになる。run_onchange はファイル適用の後に走るので、プロンプトを中断すると skill 配備まで届かない。
  `scripts/chezmoi-drift` で差分を解消してから apply するか、`--include=scripts` で script だけ走らせる。
- **third-party はネットワーク前提。** pin が一致していれば skip するが、pin を上げた直後の apply は github.com への
  匿名取得が必要で、オフラインでは失敗して exit 1 になる（再実行で回復する）。
- **lock ファイルは触らない。** 撤去済み third-party の `~/.agents/.skill-lock.json` エントリ整理は従来どおり手動
  （manifest の退避手順）。`--from-local` の install は lock に記録されないため、first-party には影響が無い。
- **`git ls-files -s` への依存。** source dir が git 管理外（clone でない配置）だと template の `output` が失敗して
  apply が止まる。chezmoi の source は git clone が前提（README）で、この repo では該当しない。

## Verification

- `bash -n` と `shellcheck -x`: `scripts/skill-lists.sh`・`scripts/deploy-skills`・`scripts/bootstrap-web`・
  `scripts/verify-cloud-parity`、および `chezmoi execute-template` で展開した run_onchange script
- `DEPLOY_SKILLS_SOURCE=<worktree> scripts/deploy-skills --dry-run`: preflight 一致、first-party 40 件の install 計画、
  third-party 4 件（2 skill × 2 agent）の pin 一致 skip、失敗 0
- `HOME` を一時ディレクトリに向けた dry-run: `local-path` が source 配下の未掲載 skill と撤去表の skill は退避対象、
  `local-path` の無い同梱 skill と現行 third-party は対象外になることを確認
- `chezmoi execute-template --source <worktree>`: 3 つの hash と `exec` 行が展開され、`chezmoistate.boltdb` の更新時刻は
  変わらない。`chezmoi managed --include=scripts` に `deploy-skills.sh` が出る（`.chezmoiignore` の `scripts` は
  `scripts/` ディレクトリの話で root の run_onchange には掛からない）。`chezmoi apply --dry-run --include=scripts` で
  実行対象として表示される
- `scripts/verify-cloud-parity --quiet` が `skill-lists.sh` から配列を読み、ローカル実環境で MISSING 0
- `scripts/adr-number-check`、`scripts/docs-link-check`
- マージ後にローカルで `chezmoi apply`（または `--include=scripts`）を実行し、deploy-skills のサマリが failed 0、
  `skills/skill-manager/scripts/executable_doctor.sh` で `first_party_sync` / `retired_skills` / `source_drift` が pass
  であることを確認する（本 ADR 作成時点では dry-run のみ。実機配備は未実施）

## 追記（2026-12-24）: install が失敗した skill の旧コピーを配備先に残す

決定 3 の first-party と third-party にある「配備先の既存ディレクトリを `rm -rf` してから install する」を、この追記で置き換える。

### 経緯

- `scripts/deploy-skills` は、配備先の既存ディレクトリを `rm -rf` してから `gh skill install` を実行していた。install が失敗すると、その skill は直して再配備するまで配備先から消える。
- 2026-12-24、`deliverable-closeout` の frontmatter が不正な YAML になった状態で配備し、Claude Code と Codex の配備先からこの skill が約 3 分間消えた（ADR-0089 の追記）。
- third-party の pin 取得にも同じ `rm -rf` が 2 か所あった。こちらはネットワークや GitHub API の上限で失敗しうる。

### 決定

1. 既存の配備コピーは消さず、配備先の隣の一時ディレクトリ `<配備先>.deploy-swap.XXXXXX/`（`~/.claude/skills.deploy-swap.XXXXXX/` など。`mktemp -d` で作る）へ `mv` してから install する。install が成功したら一時ディレクトリごと消す。失敗したら、install が残した書きかけを消して旧コピーを配備先へ戻す。first-party と third-party の両方に適用する。
2. 一時ディレクトリは skills/ の外に置く。中に置くと、どかしたコピーが skill として二重に読まれるおそれがある。
3. 「正本から消えたファイルが配備先に残らない」性質は変えない。install の前に旧コピーをどかすので、`gh skill install -f` は従来どおり何も無い配備先へ書く。
4. 失敗の扱いは変えない。失敗は WARN と件数、exit 1 で示し、失敗の行に「旧コピーを配備先に残した」を添える。旧コピーが残っても配備は不完全で、正本と配備先はずれたままである。原因を直して再実行する。
5. 入れ替えの途中で止められた場合（Ctrl-C、`kill`）も、EXIT trap で旧コピーを戻す。`kill -9` や電源断では戻せない。一時ディレクトリが残っていれば、次の実行が WARN で知らせる。自動では消さず、戻しもしない。
6. 旧コピーを戻せなかった場合（書きかけを消せないなど）は、一時ディレクトリを残し、失敗の行に戻し方（`<一時ディレクトリ>/<skill> -> <配備先>/<skill>`）を出す。
7. `--dry-run` は `rm -rf` ではなく `mv` の予定を表示する。

### 採らなかった案

- install の前に `scripts/skill-quick-validate` を通す案。検出できるのは frontmatter の不正だけで、ネットワークや `gh` 側の失敗には効かない。Python への依存も増える。frontmatter の不正は commit 前の validator（ADR-0089 の追記で検査を足した）で止める。
- `gh skill install --dir` で別の場所へ入れてから差し替える案。`--agent <agent> --scope user` での配備と同じ結果になるかを確かめる必要があり、配備機構そのものを変えることになるので見送った。

### 検証

- 一時 HOME と `DEPLOY_SKILLS_SOURCE` で、first-party 2 本・third-party 1 本の小さな source を配備する試験を bash 3.2 と 5.3 で実行し、65 項目すべてが通った。first-party は本物の `gh` を使った。third-party の取得は偽の `gh` で成功と失敗をまねた（下の「わかったこと」を参照）。
  - 修正前の script: frontmatter を壊した skill を配備すると exit 1 になり、配備先のディレクトリが空になる（不具合の再現）。
  - 修正後: 同じ操作で exit 1・failed 2 になり、配備先の旧コピーは `diff -r` で配備前と一致し、一時ディレクトリは残らない。
  - 成功時: 配備先に置いた「正本に無いファイル」が install 後に消える（first-party、third-party とも）。
  - third-party の取得失敗: 旧コピーが配備前と一致し、書きかけは残らない。
  - install の途中で SIGTERM / SIGINT: 旧コピーが配備前と一致し、exit 143 / 130 で終わる。
  - 旧コピーを戻せない場合: 戻し方が失敗の行に出て、旧コピーは一時ディレクトリに残る。次の `--dry-run` が WARN で知らせ、消さない。
  - `--dry-run`: `mv` の予定を表示し、配備先を変えない。
- `bash -n`（3.2 / 5.3）と `shellcheck -x scripts/deploy-skills`。警告は修正前からある SC2088 の 2 件だけである。
- 実環境で `scripts/deploy-skills --dry-run`: `mv` の予定 38 件、failed 0。
- 実環境への配備（failed 0 の確認）は push の後に行う。この追記の作成時点では未実施である。

### わかったこと（未対処）

- 認証の無い一時 HOME で third-party の skill 1 本（26 ファイル）を 2 agent 分取得したところ、2 回目の途中で `HTTP 403: API rate limit exceeded` になった（取得前の消費量は未確認）。失敗したのは個々のファイル（blob）の取得で、`gh skill install` はファイルごとに GitHub API を呼んでいるとみられる。決定 4 の「認証なしで動く」は 1 回の取得では成り立つが、pin を上げた直後に複数の skill を 2 agent 分取り直すと、匿名の上限に当たりうる。この追記の変更で、その場合も旧コピーは残る。（2026-12-25 その 2 の追記で対処した。）
- 撤去表の行が 1 つも無い manifest では、`retired_patterns` の `grep` が不一致で終わり、`set -o pipefail` のため script がメッセージを出さずに exit 1 する（試験用の最小 manifest で観測）。実際の manifest には撤去表があるので、現状では起きない。（2026-12-25 の追記で対処した。）

## 追記（2026-12-25）: 撤去済みの宣言が無い manifest で黙って終了する不具合を直す

- **不具合。** `retired_patterns` は、撤去済みの見出しと撤去表を `grep | sed` で読む。撤去表の行が 1 つも無い manifest では、表の `grep` が一致なし（1）で終わる。`set -o pipefail` でその 1 が代入 `RETIRED_PATTERNS="$(retired_patterns)"` まで伝わり、`set -e` で script が終了していた。メッセージは出ない。見出しの宣言だけがある manifest でも同じである。実際の manifest には撤去表があるので、これまで表に出なかった。
- **対処。** `grep` の一致なし（1）を成功として扱う。2 以上（manifest を読めないなど）は失敗のままにし、`manifest の撤去済み宣言を読めなかった` と出して exit 1 する。見出しと表のどちらの `grep` が失敗しても止まるよう、2 つを `&&` でつないだ。正規表現は変えていない。
- **検証。** 一時 HOME の試験 27 項目が bash 3.2 と 5.3 で通った。
  - 修正前: 宣言の無い manifest と、見出しの宣言だけの manifest で exit 1 になり、ERROR も WARN も出ない（再現）。撤去表だけの manifest は exit 0。
  - 修正後: 宣言の無い manifest で exit 0・撤去 0 件・failed 0。宣言していない skill は退避されない。見出しだけ・表だけ・両方の manifest で、宣言した skill だけが退避される。
  - `grep` が 2 を返す場合（偽の `grep` でまねた）: ERROR を出して exit 1 し、撤去の走査へ進まない。
  - 実際の manifest では、修正の前後で `retired_patterns` の出力が同一（18 件）で、実環境の `--dry-run` のログも同一だった。
  - 2026-12-24 の追記の試験 65 項目も、bash 3.2 と 5.3 で通る。
- 実環境への配備はやり直していない。`--dry-run` で修正の前後の動きが同じことを確かめた。

## 追記（2026-12-25 その 2）: third-party の取得を skill 1 本につき 1 回にする

### 実測

- `gh skill install <owner/repo> <path> --pin <sha>` は、ファイルごとに GitHub API を呼ぶ。`GH_DEBUG=api` で数えると、取得 1 回のリクエストは natural-japanese（26 ファイル）で 35 回、japanese-business-writing（6 ファイル）で 15 回だった。pin の解決で 404 になる 2 回は上限の対象にならず、対象になるのは 33 回と 13 回である（`X-Ratelimit-Used` の増え方で確認）。
- 認証なしのリクエストは `X-Ratelimit-Limit: 60` だった。上限に当たったときのエラーは IP アドレスを名指しする。
- これまでの script は、同じ skill を Claude Code 用と Codex 用に 1 回ずつ取得していた。現在の 2 本では上限の対象が 92 回になり、認証なしでは 1 回の実行で入りきらない。2026-12-24 の追記の失敗はこれである。
- 2 つの agent 向けに取得した結果は同じ内容だった（`diff -r` で差分なし）。`~/.agents/.skill-lock.json` は agent ではなく skill 名ごとの 1 エントリで、2 回目の取得は `updatedAt` を書き換えるだけだった。
- 配備済みのコピーには、実行時の生成物（`__pycache__`）が入っていることがある。

### 決定

1. third-party の取得は、1 回の実行につき skill 1 本あたり 1 回にする。Claude Code 用を `gh skill install` で取得したら、Codex 用はその取得したばかりのコピーを `cp -Rp` で複製する。入れ替えは 2026-12-24 の追記と同じで、複製が失敗したら旧コピーを戻す。
2. 複製元にするのは、同じ実行で取得したコピーだけである。前から置いてあるコピーは、実行時の生成物を含みうるので複製元にしない。Claude Code 用の pin が一致していて Codex 用だけ入れ直す場合は、従来どおり `gh skill install` で取得する。
3. 認証の経路は変えない（決定 4 のとおり素の `gh`）。`gh` は環境変数 `GH_TOKEN` があれば使うので、token を付けたいときは `ghrun scripts/deploy-skills` と実行する。
4. 取得が API の上限で失敗したときは、失敗の行に対処（枠が戻ってから再実行する、または `ghrun` を付けて再実行する）を出す。それ以外の取得失敗には、従来どおり `(network?)` を添える。
5. `--dry-run` は複製の予定（`cp -Rp`）を表示する。

これで、現在の 2 本を 2 agent 分入れるときの上限の対象は 92 回から 46 回になり、認証なしの 60 回に収まる。

### 残る制約

- 余裕は 14 回である。third-party skill を足すと、認証なしでは再び入りきらなくなりうる（上限の対象は、実測した 2 本ではどちらも「ファイル数 + 7」回だった）。その場合も、入った skill は次の実行で skip されるので、枠が戻ってから再実行すれば残りが入る。`ghrun` を付けた場合の上限は 5,000 回だった。（旧コピーが無い状態で取得が途中で失敗した skill は、書きかけが pin 一致で skip されて残りが入らなかった。その 4 の追記で直した。）
- 同じ IP からほかの認証なしのリクエストがあると、枠はその分減る。

### 採らなかった案

- third-party の取得だけ `ghrun gh` にする案。token のファイルが無い環境（新しいマシン）では結局認証なしになる。また、token が失効していると、認証なしなら通る取得まで失敗する見込みである（未検証）。配備が token の状態に左右されないという決定 4 の利点を残した。
- git で取得して `--from-local` で入れる案。決定 3 に書いたとおり、配備コピーに `local-path` が入って doctor が誤報する。

### 検証

- 一時 HOME の試験 95 項目が bash 3.2 と 5.3 で通った（third-party の取得は偽の `gh`）。2026-12-24 の 65 項目に、次を足した。
  - 2 agent とも入れ直す場合、取得は 1 回だけで、Codex 用は Claude Code 用と同じ内容になる。
  - Claude Code 用の pin が一致している場合、Codex 用は取得する。Claude Code 側に置いた `__pycache__` は Codex 側へ入らない。
  - 複製が失敗した場合、exit 1・failed 1 で、Codex 用の旧コピーは配備前と一致する。取得し直しはしない。
  - API の上限の失敗には対処が出て、通信の失敗は `(network?)` のままである。
  - `--dry-run` は `cp -Rp` の予定を表示し、`gh` を呼ばない。
- 認証なしの一時 HOME と本物の `gh` で、実際の 2 本を 2 agent 分配備した: exit 0、failed 0。続けて認証なしで 1 本を取得すると（対象 13 回）、最後の応答が `X-Ratelimit-Used: 59` だったので、配備の消費は 46 回である。
- 枠が残り 1 回の状態で同じ配備を実行した: exit 1、failed 4 で、4 行すべてに対処が出た。続けて `ghrun` で token を付けて実行すると、exit 0、failed 0 だった。
- 撤去の試験 27 項目、`bash -n`（3.2 / 5.3）、`shellcheck -x`（警告は以前からある SC2088 の 2 件だけ）。実環境の `--dry-run` のログは修正の前後で同一だった（third-party は pin が一致していて skip される）。
- 実環境への配備はやり直していない。（その 3 の追記のとおり、同じ日にやり直した。）

## 追記（2026-12-25 その 3）: 試験を repo に入れる

### 経緯

2026-12-24 からの 3 つの修正（旧コピーを残す、撤去済みの宣言が無い manifest、third-party の取得を 1 回にする）は、git 管理外の `.context/` に置いた試験 script で確かめていた。そのままでは、次に `scripts/deploy-skills` を変える人が同じ確認をできない。撤去済みの宣言の不具合は、この試験を書いている途中で偶然見つかったものである。

### 決定

1. 試験を `scripts/deploy-skills-selftest` として repo に入れる。`scripts/deploy-skills` を変えたら実行する（`AGENTS.md` に記載）。
2. 試験は `HOME` と `DEPLOY_SKILLS_SOURCE` を `.context/deploy-skills-selftest/` の下へ向けて、試験用の正本と配備先で script を動かす。実際の配備先には触れない。
3. GitHub へは接続しない。third-party の取得（`--pin`）は偽の `gh` がまね、first-party の install（`--from-local`）だけ本物の `gh` へ渡す。正本の skill と third-party の pin は試験用に作り、repo の実際の skill や pin には依存しない。
4. 引数なしでは、PATH 上の bash と `/bin/bash` の版が違えば両方で実行する（macOS では 5.x と 3.2）。
5. 通らない項目があるときは exit 1 とし、ログを見られるように一時ディレクトリを残す。すべて通ったら消す。
6. root で実行すると、権限（`chmod`）で失敗をまねる 2 つの場面（複製の失敗、旧コピーを戻せない場合）は SKIP と表示して飛ばす。root は権限を無視するので、まねられない。
7. 修正前の script で不具合を再現する項目は入れない（修正前の script を repo に置かないため）。

### 採らなかった案

- CI で実行する案。この repo には workflow が無く、試験には本物の `gh`（`gh skill`）が要る。必要になったら別に決める。
- commit の hook で実行する案。実行に 20 秒ほどかかり、`scripts/deploy-skills` を変えないコミットにも掛かる。

### 検証

- `scripts/deploy-skills-selftest`: bash 5.3 と 3.2 のそれぞれで 111 項目が通った（計 23 秒）。`shellcheck -x` の警告なし。
- 修正前の 3 つの版の script に当てると、どれも exit 1 になった。通らない項目は、旧コピーを残す修正の前の版で 45、撤去の修正の前の版で 24、取得を 1 回にする修正の前の版で 11 だった。
- root での SKIP は、root で実行していないので確かめていない。
- あわせて、`scripts/deploy-skills` に以前からあった `shellcheck` の警告 2 件（SC2088。表示用の文字列の `~`）を、理由を書いて無効にした。`shellcheck -x scripts/deploy-skills` は警告なしになった。
- その 2 の変更の後、実環境へ配備し直した: exit 0、installed 38 / skipped 4 / failed 0。

## 追記（2026-12-25 その 4）: 書きかけの配備コピーを pin 一致で飛ばさない

### 経緯

- 「pin の変わっていない third-party skill を取得し直さないようにする」という依頼で調べた。この動きは決定 3 のとおり当初からある（配備コピーの `metadata.github-pinned` が同じ SHA なら skip する）。pin が一致する状態の配備が GitHub API を使わないことは、これまで数えていなかったので、この追記で数えた（下の「実測」）。
- skip の判定が見るのは、配備コピーの `SKILL.md` に同じ pin が書いてあることだけである。一方、`gh` 2.103.3 の installer（`internal/skills/installer/installer.go` の `installSkill`）は、ファイルを 1 つ取得するたびに配備先へ書き、`SKILL.md` には取得の途中でも pin を入れる。途中で失敗しても、書いた分は消さない。現在の 2 本は、上流の一覧の先頭が `SKILL.md` である。取得が途中で失敗・中断すると、pin の入った書きかけが配備先に残る。
- 旧コピーがある場合は、2026-12-24 の追記の入れ替えが書きかけを消して旧コピーを戻す。旧コピーが無い場合（新しいマシン、third-party skill を足した直後、一時 HOME）は、書きかけがそのまま残っていた。次の実行はそれを pin 一致として skip し、ファイルの欠けた skill が配備されたままになる。ログには `skip ... (pinned ...)` としか出ない。
- API の上限で失敗するのは blob の取得の途中なので、上限に当たった skill はちょうどこの場合に当たる。その 2 の「残る制約」に書いた「枠が戻ってから再実行すれば残りが入る」は、旧コピーが無いときには成り立っていなかった。

### 実測

- **pin が一致する配備は API を使わない。** 実際の正本を、pin の一致する third-party のコピーを置いた一時 HOME へ 2 回続けて配備し、`gh` の起動と API リクエストを数えた（`gh` を包む script で `GH_DEBUG=api` の出力を集めた）。どちらの回も、`gh` の起動は 38 回ですべて `--from-local`、`--pin` は 0 回、API リクエストは 0 回だった。ログには、飛ばした 4 件が `skip <agent> <skill> (pinned <sha の先頭 7 桁>)` と出る。
- **書きかけが残る。** 認証なしの一時 HOME と本物の `gh` で、japanese-business-writing（6 ファイル）の取得を、配備先に `SKILL.md` が現れた直後に SIGTERM で止めた。この追記の前の script では、配備先に `SKILL.md` だけ（1 ファイル）が残り、その中に pin が入っていた。続けて `--dry-run` を実行すると `skip claude-code japanese-business-writing (pinned e4b1700)` と出た。
- **測り方。** `curl https://api.github.com/rate_limit` の残り回数の差では測れなかった。同じ時間帯に、`gh` の応答の `X-Ratelimit-Used` は 32〜45（1 回だけ 7）で、`curl` の応答は 1〜2 だった。認証なしの枠は出口の IP アドレスごとで、この回線では 1 つにまとまっていない。回数は `GH_DEBUG=api` が出すリクエストの行で数える。

### 決定

1. pin が一致する配備コピーを skip する動きは変えない。写し（pin ごとのキャッシュ）などの新しい状態は作らない。
2. 旧コピーが無い配備先への install が失敗したら、install が残した書きかけを消す。first-party の install、third-party の取得、Codex 用の複製に共通である（`swap_install`）。失敗の行に「書きかけを配備先から消した」を添える。消せなかったときは、消す場所を失敗の行に出す。
3. install の途中で止められた場合（Ctrl-C、`kill`）も、EXIT trap で書きかけを消し、WARN で知らせる。
4. install の前から配備先にディレクトリ以外のもの（ファイル、切れた symlink）があるときは、失敗してもそれを消さない。
5. 旧コピーがある場合の動き（失敗したら旧コピーを戻す）と、`--dry-run` の表示は変えない。

これで、script が入れた third-party のコピーが配備先にあれば、それは install が最後まで終わったものになる（下の「残る制約」を除く）。

### 残る制約

- `kill -9` や電源断では書きかけを消せない。pin の入った書きかけが残ると、次の実行は skip する。旧コピーがある場合と違って一時ディレクトリが残らないので、WARN も出ない。third-party skill のファイルが欠けている疑いがあるときは、配備先の `<skill>` ディレクトリを消してから再実行する。
- 手動で `gh skill install --pin` を実行して途中で失敗した場合も、同じ書きかけが残る（manifest に注意書きを足した）。
- pin が一致していれば中身は確かめない。配備の後に書き換えられたコピーは、従来どおり検出しない。
- 片方の agent のコピーだけが無い・pin が違う場合は、従来どおりその agent 用に取得する（その 2 の決定 2）。

### 採らなかった案

- pin ごとの写しを `~/.cache` などに持ち、そこから複製する案。pin が一致していれば元から取得しないので、取得が減るのは「片方の agent のコピーだけを入れ直す」「pin を前の値へ戻す」場合に限られる。新しいマシンや一時 HOME には写しが無い。状態の置き場所と、写しが正しいかの検査が増えるわりに、減る取得が少ない。
- skip の前に配備コピーの中身を上流と照合する案（`metadata.github-tree-sha` を使う）。`SKILL.md` に注入された metadata を取り除く処理と、実行時の生成物（`__pycache__`）の除外が要る。上流の一覧を取りに行けば API を使う。
- install が終わった目印を書く案。配備コピーの中に置けば配布物でないファイルが増え、外に置けば状態の置き場所が増える。

### 検証

- `scripts/deploy-skills-selftest`: bash 5.3 と 3.2 のそれぞれで 153 項目が通った（計 27 秒）。その 3 の 111 項目に、次の 42 項目を足した。偽の `gh` は、本物と同じく、取得の失敗・中断の前に pin の入った `SKILL.md` を書くようにした。
  - 旧コピーが無い状態で取得が API の上限で失敗する: exit 1、failed 2 で、2 つの配備先に書きかけが残らない。失敗の行に「書きかけを配備先から消した」と上限の対処が出る。
  - 旧コピーが無い取得の途中で SIGTERM / SIGINT: 書きかけが残らず、「中断されたため書きかけを配備先から消した」と出る。
  - 失敗の次の実行: skip せずに取得し（1 回）、2 つの配備先に中身が揃う。
  - その次の実行: `gh` で取得せず、飛ばした skill と pin がログに出て、配備コピーは変わらない。
  - 旧コピーが無い状態で Codex 用の複製が失敗する: Codex 用の書きかけが残らない。原因を除いて再実行すると入る。
  - 書きかけを消せない場合: 消す場所が失敗の行に出る。
- この追記の前の script に同じ試験を当てると、17 項目が通らない（書きかけが残り、次の実行が skip する）。
- 本物の `gh`（認証なしの一時 HOME）: 「実測」と同じ止め方で、exit 143、WARN が出て、配備先に書きかけは残らなかった。続く実行で取得して 6 ファイルが 2 つの配備先に入り、その次の実行は 2 件とも skip した。
- 実環境で 2 回続けて配備した: どちらも exit 0、installed 38 / skipped 4 / failed 0。`ghrun gh api rate_limit` の `core.used` は、配備の前、1 回目の後、2 回目の後で 2 のまま変わらなかった。この追記の前の script でも同じで、10 のままだった。
- 実環境の third-party の配備コピー 4 つは、上流のファイル一覧と一致していた（余分は `__pycache__` だけ）。
- `bash -n`（3.2 / 5.3）、`shellcheck -x scripts/deploy-skills scripts/deploy-skills-selftest` は警告なし。

### わかったこと（未対処）

- この Mac の実 HOME では、素の `gh` が macOS のキーチェーンの項目で認証されていて、上限は 5,000 回/時だった（`gh` の実体を直接呼んで確認した）。決定 4 は「認証を要求しない」ことを理由に素の `gh` を呼ぶが、実 HOME での取得には token が付く。認証なしの 60 回/時が効くのは、その項目が無い HOME（一時 HOME、新しいマシン）である。キーチェーンの項目の扱いは ADR-0063（認証は 1Password 経由）に関わるので、ここでは変えていない。
