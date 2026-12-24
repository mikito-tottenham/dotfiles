---
name: deliverable-closeout
description: Close out finished work and deliverables in one pass: commit and push to the default branch (PR only if the repo needs one), ask once for the Drive upload, save final PDF/Office outputs to the org's Drive via gws-account with md5 de-duplication, add Drive links to the repository index, and end with a copy-paste URL list. Also audits Drive links and index coverage read-only. Use when asked to 締めて, PRして, GHへ入れて, Driveに入れてリンク貼って, 成果物をDriveに保存して, 索引にリンクを追加して, そのままコピペできるリンクで, 成果物を棚卸し, or リンク切れを確認.
---

# Deliverable Closeout

作業の締めを途中で止まらずに終わらせるための手順。commit と既定ブランチへの push（PR 経由と定められたリポでは PR 作成・マージ）は作業指示が承認を兼ねるため確認を挟まず、承認が必要な Drive 保存だけを 1 回まとめて提示し、承認後に実行する。

## 正本と前提

- Drive 保存先・対象外・重複判定のルールは作業ルートの `AGENTS.md` の「成果物（PDF / pptx / docx / xlsx）の Drive 保存」節を毎回読み直し、repo の AGENTS.md / README に明示された置き場があればそちらを優先する（どちらにも無ければユーザーに確認する）。gws は `gws-account <profile> ...` で実行し、profile の対応と再認証は `gws-cli-runner` の `references/account-profiles.md`、Drive の API 形は同 `references/drive.md` に従う。MCP の Drive コネクタは別アカウント接続のことがあるため使わない
- commit・push・PR 作成・マージの規則（ブランチや worktree を作らず既定ブランチへ直接 push する原則、PR 経由にする条件、作業指示が承認を兼ねる範囲、チェック完了と `mergeStateStatus` が `CLEAN` の確認、状態変更コマンドの単独実行、`ghrun gh`、禁止操作）は agents-common.md の git / PR / マージ節（ADR-0065 / ADR-0071 / ADR-0088）を正本とし、ここでは再掲しない。ユーザーが「コミットまで」「PR まで」などと範囲を限ったらそれに従う
- 中間成果物は作業 worktree の `.context/<YYYY-MM-DD>-closeout/`（以下 `$D`）に置き、各 Step の artifact を次 Step へ進む条件にする

## Workflow

1. **対象の確定**（`$D/00-targets.md`）
   - `git status --short --branch` と `git branch --show-current` で対象ブランチを確認する（並行セッションが同じ checkout を使うことがある）。ブランチは切らず、HEAD も切り替えない。対象リポの指示ファイルが PR 経由と定めている場合だけ、agents-common のとおり一時 worktree に作業ブランチを作る
   - この作業で意図して変更したファイルだけを列挙する。他セッションの変更や無関係な差分は含めない
   - 成果物ファイルは `scripts/deliverable_inventory.py --root <repo> --out $D/01-inventory.json` で列挙し、最終版と対象外（`.context/` の途中版、外部から受領した原本、worktree / バックアップの重複）を分ける。件数が多い分類は agent-orchestrator の role 解決でサブエージェントへ渡してよい
2. **検証・commit・push**
   - テスト、リンクチェック、秘密情報・実名の混入確認を済ませてから、パスを明示して stage し commit する（`git add -A` は使わない）。確認は挟まない
   - 続けて `git -C <repo> push origin <既定ブランチ>` を単独で実行し、結果を確かめてから次へ進む。PR 経由のリポでは `git -C <worktree> push -u origin <branch>` → `ghrun gh pr create ...` をそれぞれ単独で実行する
3. **Drive 保存計画**（承認前に済ませる読み取り作業）
   - 組織 → profile → 保存先を正本ルールから決め、`$D/10-upload-plan.json` を作る（形式は `references/upload-plan.md`）
   - 重複判定用に `scripts/drive_index.py --profile <p> --out $D/drive-index-<p>.json`（共有ドライブは `--drive-id`）を取り、フォルダ規約は `scripts/drive_ls.py` で確かめる
   - `scripts/drive_upload.py --plan $D/10-upload-plan.json --results $D/11-upload-dryrun.json --index $D/drive-index-<p>.json --dry-run` で、新規アップロード・既存リンク流用・conflict を分ける
4. **Drive 保存の承認**（1 回だけ提示する。Drive に保存する成果物が無ければ Step 4〜6 は飛ばす）
   - 次の形で示し、明示の承認を待つ。承認はここに書いた操作だけに効く。内容が変わったり項目が増えたりしたら、その分だけ改めて承認を取る

     ```text
     承認をお願いしたい操作
     - Drive 保存: 新規 N 件（<profile> / <保存先フォルダ>）、既存リンク流用 M 件、conflict K 件（上書きしない）
     （承認後、<索引ファイル> に Drive リンク N+M 行を追加して commit し、既定ブランチへ push します。PR 経由のリポでは同じブランチへ push し、PR <URL> に載ります）
     ```
5. **Drive 保存の実行**（承認後、1 コマンドずつ）
   - `scripts/drive_upload.py --plan ... --results $D/12-upload-results.json --index ...` を単独で実行し、結果を確かめてから次へ進む
   - auto mode classifier に拒否されたら再試行も別の道具での迂回もせず、拒否された操作と理由を報告して止まる
   - 銀行口座などの個人情報を含む書類のアップロードが PII として拒否された場合は、その書類を保留にしてユーザーに確認する。MCP コネクタ・ブラウザ・別 profile での代替アップロードはしない
   - `conflict` / `md5-mismatch` / `error` は上書き・再送せず、ユーザーの判断を待つ
6. **索引へのリンク追記**
   - 既存の出力索引、無ければ `docs/` の索引ファイル + README から 1 行。書式と実名の扱いは `references/upload-plan.md` の「repo 索引の書式」と repo の AGENTS.md に従う
   - `scripts/check_links.py --worktree <repo> [--forbidden-file $D/forbidden.txt]` で相対リンク・Drive URL 件数・禁止語・秘密情報らしき語を確認し、commit して push を単独で実行する
7. **マージ**（PR 経由のリポだけ。既定ブランチへ直接 push した場合は飛ばす）
   - `ghrun gh pr checks <number> --repo <slug> --watch` でチェックの完了を待ち、`ghrun gh pr view <number> --repo <slug> --json mergeStateStatus` が `CLEAN` なら、リポで許可されている方式で `ghrun gh pr merge <number> --repo <slug> --merge|--squash|--rebase` を単独で実行する（CI の無いリポはコンフリクトが無ければ可）
   - `CLEAN` にならない、またはユーザーが「PR まで」などと範囲を限った場合はマージせず、理由を報告に書く。`--admin`・`--auto`・`--delete-branch` は使わない
   - マージを確認したら、agents-common のとおり、この作業で自分が作った一時 worktree とローカルブランチを削除する。リモートのブランチは消さない
8. **URL 一覧で締める**
   - 最終返答の末尾に、そのままコピペできる一覧を付ける: push した commit（PR 経由なら PR URL とマージ結果）、Drive リンク（`scripts/drive_upload.py --results $D/12-upload-results.json --links` の出力）、commit ハッシュ、保留・未実施の項目とその理由
   - 実行結果は `$D/90-result.md`（task / phase_or_step / created_at の Front Matter 付き）に残す

## 棚卸し（audit）

リポジトリ文書中の Drive リンクが実物に届くか、成果物が Drive と索引の両方にあるかを、読み取りだけで確かめる手順。締めとは別に、複数のリポジトリをまとめて点検するときに使う。Drive もリポジトリも変更しない。直す作業（索引への追記、Drive 保存）は結果をユーザーに見せてから、上の Workflow で行う。設定と結果の形式は `references/audit.md`、作業ディレクトリは `.context/<YYYY-MM-DD>-audit/`（以下 `$D`）。

1. **設定**: 対象リポジトリと profile の対応、成果物を置く Drive フォルダの名前を `$D/audit-config.json` に書く。対応は作業ルートの `AGENTS.md` のアカウント境界の表から写す（script には埋め込んでいない）
2. **リンク抽出と生存確認**: `scripts/audit_links.py --config $D/audit-config.json --out $D/20-link-check.json`。件数だけ先に見るなら `--extract-only`
3. **他 profile での再確認**: `scripts/audit_links_recheck.py --in $D/20-link-check.json --out $D/21-link-recheck.json`。届かなかった ID を他組織の profile で読み直し、別組織の Drive にあるだけのリンクを切り分ける
4. **Drive 一覧との突き合わせ**: repo ごとに `scripts/deliverable_inventory.py --root <repo> --out $D/inv/<repo>.json`、profile ごとに `scripts/drive_index.py` と `scripts/drive_folders.py`（共有ドライブは `--drive-id`）を取り、`scripts/audit_crosscheck.py --config $D/audit-config.json --dir $D --out $D/30-crosscheck.json` を実行する。成果物ごとの「Drive にあり索引にもある / Drive にあるが索引に無い / Drive に無い」、成果物フォルダにあって索引に無いファイル、版が並ぶファイル群が出る
5. **結果の読み方**（状態と分類の一覧は `references/audit.md`）
   - 404（`not_found_or_no_access`）を削除と断定しない。Drive は「削除済み」と「このアカウントから見えない」を同じ 404 で返すので、「届かない」と報告し、書かれている場所の文脈（他メンバーのリンク、会議の自動メモなど）を添える
   - 別組織の Drive にあるリンク（`other_profile`）は、索引や本文にその旨の明記があるかを見る。明記があれば問題なし、無ければ置き場の誤りか注記漏れとして報告する
   - `error` が残ったらやり直してから読む。`skipped` に載った repo / profile は入力が足りず判定していないので、「Drive に無い」と読まない
   - 「索引に無い」はファイルそのものへのリンクの有無で決まる。フォルダのリンクだけを載せる領域や文章での言及は拾えないので、索引を開いて確かめてから漏れと判断する

## してはいけないこと

- 承認の前に Drive 書き込みをする、または 1 回の承認を列挙外の操作や次回作業へ広げる
- チェックが未完了・失敗、または `CLEAN` でない PR をマージする
- ブランチ削除・アーカイブなど、依頼されていない後片付けをする（PR 経由の作業で自分が作った一時 worktree とローカルブランチの削除は除く）
- 作業ブランチや worktree を切る、HEAD を切り替える（PR 経由と定められたリポとユーザーの指示がある場合を除く）
- Drive の共有設定を変える。ファイルはフォルダの権限をそのまま継承させる
- ローカルの原本を削除・移動する
- 顧客・取引先・個人の実名、メールアドレス、口座、金額を repo の索引やコミットメッセージに書く（repo 文書が実名を許す領域を除く）

## Scripts

すべて Python 標準ライブラリだけで動き、進捗と失敗を標準出力にログする。Drive 呼び出しは `gws-account` 経由で、失敗は 3 回まで待機付きで再試行し、最後のエラーを記録する。棚卸しの生存確認だけは、404 / 403 を失敗ではなく答えとして記録し、再試行しない。

| script | 用途 | 副作用 |
|---|---|---|
| `scripts/deliverable_inventory.py` | 成果物の列挙（git 状態・md5） | なし |
| `scripts/drive_index.py` | Drive のファイル一覧（md5 付き） | なし |
| `scripts/drive_ls.py` | フォルダ直下の確認 | なし |
| `scripts/drive_upload.py` | 計画に沿ったアップロード、`--dry-run`、`--links` | 承認後のみフォルダ作成・アップロード |
| `scripts/gslides_convert.py` | 編集可能な PPTX を Google スライドに変換して保存（`--folder-id` で新規、`--file-id` で同じリンクのまま入れ替え、`--dry-run`） | 承認後のみ作成・入れ替え。同名があれば作らず exit 3。共有設定は変えない |
| `scripts/check_links.py` | 索引追記の検査 | なし |
| `scripts/audit_links.py` | 棚卸し: 文書中の Drive リンクの抽出と生存確認（`--extract-only` で抽出だけ） | なし |
| `scripts/audit_links_recheck.py` | 棚卸し: 届かなかった ID を他 profile で再確認 | なし |
| `scripts/drive_folders.py` | 棚卸し: フォルダ一覧（ファイルの path の復元用） | なし |
| `scripts/audit_crosscheck.py` | 棚卸し: 成果物 × Drive 一覧 × 索引のリンクの突き合わせ（ローカルのファイルだけを読む） | なし |
