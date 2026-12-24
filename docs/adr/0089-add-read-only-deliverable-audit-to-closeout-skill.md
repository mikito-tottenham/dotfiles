---
title: "deliverable-closeout に成果物のリンク・索引の棚卸し（読み取り専用）を足す"
date: 2026-12-24
worked_at: 2026-12-24 JST
agent_model: "Claude Fable 5.2 (claude-fable-5-2)"
status: accepted
related_adr: ["0048", "0069", "0072", "0073"]
updated_at: 2026-12-24
updated_by_agent_model: "Claude Fable 5.2 (claude-fable-5-2)"
---

# ADR 0089: deliverable-closeout に成果物のリンク・索引の棚卸し（読み取り専用）を足す

## Context

2026-12-24 に、作業ルート配下の複数組織のリポジトリと Google Drive を対象に、成果物のリンク・索引・版の棚卸しを読み取りだけで行った（文書中の Drive リンク延べ 3,887 件、重複を除いて生存確認した ID 1,331 件）。そのとき作業ルートの `.context/` に使い捨ての script を 4 本作った。

- リンクの生存確認（`drive files get`。404 を「削除済みか権限なし」と記録する）
- 届かなかった ID を他組織の profile で読み直す再確認
- フォルダ一覧の取得（ファイルの path の復元用）
- リポジトリの成果物 × Drive の一覧 × 索引のリンクの突き合わせ

同じ棚卸しは今後も繰り返す。共通ルールは、反復手順を対応する Skill へ反映することと、`.context` に script を作り直さないことを求めている。使い捨ての script には次の問題があり、そのままでは skill に置けなかった。

1. リポジトリ名 → profile の対応、組織名、成果物フォルダ名、マシン固有の path が埋め込まれていた。本リポジトリは公開なので置けない。
2. リンクの抽出は場当たりのコマンドで行っていて、script に残っていなかった。
3. `gws_common.gws()` は失敗を 3 回まで待機付きで再試行して例外にする。棚卸しでは 404 は失敗ではなく答えで、そのまま使うと届かない ID 1 件ごとに 9 秒待つ。
4. Drive の一覧を取っていない profile の成果物が、すべて「Drive に無い」と分類された。

## Decision

1. 棚卸し（audit）を `skills/deliverable-closeout/` に足す。別の skill にはしない。Drive の一覧取得・成果物の列挙・`gws-account` 呼び出しを締めの手順と共有し、結果を直す作業（Drive 保存の承認、索引への追記）が締めの Workflow そのものだからである。skill の本数を増やさない方針（ADR-0072）にも合う。
2. script を 4 本足す。
   - `scripts/audit_links.py`: リポジトリ文書から Drive リンクを抽出し、リポジトリの profile で生存確認する
   - `scripts/audit_links_recheck.py`: 届かなかった ID を他の profile で読み直す
   - `scripts/drive_folders.py`: フォルダ一覧を取る
   - `scripts/audit_crosscheck.py`: ローカルのファイルだけを読んで突き合わせる
3. リポジトリ → profile の対応と成果物フォルダの名前は、`.context/` に置く設定 JSON で渡す。script と文書に、組織名・顧客名・メールアドレス・Drive の ID を書かない。
4. `gws_common.py` に、例外を投げない 1 回呼び出しの `gws_try()` を足す。アップロードの経路も使う `gws()` は変えない。生存確認は 404 と 403 を答えとして記録して再試行せず、rate limit・5xx・timeout だけを 3 回まで再試行する。
5. 判定を誤らせないための決まりを script に持たせる。
   - 404 を「削除」と記録しない（`not_found_or_no_access`）。Drive は「削除済み」と「このアカウントから見えない」を区別しない
   - 入力（成果物の列挙、Drive の一覧、フォルダ一覧）が足りないリポジトリ・profile は分類せず、理由と一緒に `skipped` に載せる
   - 決着しなかった ID（`error`）が残れば exit 1、設定や認証の不備は検査の前に exit 2 で止める（profile ごとに 1 回の preflight）
6. 棚卸しは Drive にもリポジトリにも書き込まない。直す作業は結果をユーザーに見せた後の別の作業とし、Drive 保存は既存の承認（SKILL.md の Workflow）を通す。

## 元の script から変えた点

- Drive 側の「索引に無い」を、同じ profile のリポジトリからのリンクではなく、検査した全リポジトリからのリンクで判定する（別組織のリポジトリの索引が載せているファイルを漏れと数えないため）。
- 版の並びを探すときの日付の年を 2025〜2027 に固定しない。
- リンクの出現箇所に行番号を持たせ、届かなかったリンクを「ファイル:行」で引けるようにした。

## Consequences

- SKILL.md の説明文に棚卸しのトリガー（「成果物を棚卸し」「リンク切れを確認」）を足した。500 字の目安に収めるため、英語の説明を詰めた（497 字）。
- 「索引にある」はファイルそのものの ID へのリンクで判定する。フォルダのリンクだけを載せる領域や、文章での言及は拾えない。読み方は `references/audit.md` に書き、判定の自動化は見送った。
- 設定 JSON には repo 名・profile・フォルダ名が入るので、`.context/` に置き git 管理下へ写さない。
- 配備は `scripts/deploy-skills`（ADR-0073）。skill の増減は無いので `scripts/skill-lists.sh` と `docs/skills-install-manifest.md` は変えない。

## Verification

- 4 本の `--help` が動く。
- 小さなリポジトリ 1 つで、実際の `gws-account` を使って試運転した（Drive は読み取りのみ）。
  - 文書 32 ファイルから Drive リンク 7 件（ID 7 件）。届く 6 件、届かない 1 件。他の profile で読み直しても届かず、未解決 1 件。使い捨ての script による同日の再照合（7 件中 6 件届く）と一致した。
  - Drive の一覧 1,094 件、フォルダ 93 件。成果物フォルダの 6 件はすべて索引からリンクされていた。
  - ローカルの成果物は `.context/` の外に 0 本。分類の経路を確かめるために `--include-context` を付けた 141 本では、Drive にあり索引にもある 6、Drive にあるが索引に無い 125、Drive に無い 10。
- 偽の `gws-account` を PATH に置いて、500 と rate limit（3 回再試行して `error`、exit 1）、403（再試行なし）、認証の不備（preflight で exit 2）、別の profile で読める ID（`other_profile`）、ゴミ箱（`trashed`）、入力不足（`skipped`）を確かめた。
- `scripts/skill-quick-validate skills/deliverable-closeout`、`scripts/docs-link-check`、`scripts/adr-number-check --staged` が通る。

## 追記（2026-12-24、配備で見つかった不具合）

- 初回の配備で、`gh skill install` が `deliverable-closeout` の frontmatter を不正な YAML として拒否した（`mapping values are not allowed in this context`）。説明文を 500 字に収めるために書き直したとき、引用符なしの値に「`in one pass: commit ...`」とコロン＋空白を入れたのが原因である。`scripts/skill-quick-validate` は 1 つ目のコロンで分けるだけなので、これを通していた。
- `scripts/deploy-skills` は入れ直す前に配備先のディレクトリを消す。そのため install が失敗した skill は、直して再配備するまで配備先から消える。今回も `deliverable-closeout` が Claude Code と Codex の配備先から一時的に消えた。
- 対処: 説明文からコロン＋空白を除いた。`scripts/skill-quick-validate` に、引用符なしの値に `: ` を含む frontmatter をエラーにする検査を足した（壊れた版を拒否し、既存の 22 skill は通ることを確認）。
- 残した課題: `scripts/deploy-skills` が install の失敗時に旧コピーを残さない点は変えていない。（同日、ADR-0073 の追記で対処した。install が失敗した skill の旧コピーは配備先に残る。）
