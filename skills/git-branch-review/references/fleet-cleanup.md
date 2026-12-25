---
title: Fleet cleanup — repo 横断のブランチ / PR / worktree 棚卸しと削除
updated_at: 2026-12-25
source: ~/Claude/.context/2026-09-26-branch-pr-cleanup の scan.py / plan.py / delete_local.py / verify_remote.py を汎用化。fleet_remove_worktrees.py は ~/Claude/.context/2026-12-25-branch-fleet-b の remove_session_worktrees.py / remove_temp_worktrees.py をまとめたもの
---

# Fleet cleanup

複数 repo のブランチ・PR・worktree を棚卸しし、計画 → 承認 → 実行の順で整理する手順。script はすべて `scripts/` にあり、標準ライブラリと `git`、`ghrun gh` だけを使う。

## 守ること

- `.claude/worktrees/` 配下は Claude Desktop セッションの作業場所。その worktree と、そこで checkout 中のブランチは、既定では消さない（worktree が消えたセッションは、そのままでは再開できない）。計画・ローカル削除・リモート削除の script（`fleet_plan.py` / `fleet_delete_local.py` / `fleet_verify_remote.py`）は常に除外する。リモートブランチは同じ GitHub repo のどの checkout（`duplicate_of` の checkout や旧 slug の checkout を含む）のセッション worktree で checkout 中でも除外する
- worktree を消すのは、ユーザーがチャットで範囲（種別と、動きのない日数）を明示した場合だけ。セッション用は、先にアプリの片付け機能（Claude Desktop なら `mcp__ccd_host__clean_up_worktrees`。30 / 60 / 90 日以上動きのないセッションが対象）を使い、それで残った分を手順 7 の `fleet_remove_worktrees.py` で消す。`.context` に単発の script を書かない
- 直近 24h に動き（コミット、checkout、未コミットの編集）のある worktree と main checkout で checkout 中のブランチも、リモート削除の対象から外す（`fleet_common.RECENT_HOURS`）
- squash マージ済みは祖先判定では検出できない。マージ済み PR の head SHA との一致（scan 時に `merged_pr_heads` として記録）か、merge しても tree が変わらないことで判定する
- 削除・クローズ・マージ・push はユーザーの明示承認を区分ごとに取ってから実行する。承認範囲外の区分（他者のブランチ、未マージの残骸、古い PR のクローズなど）は提案に留める
- 削除系コマンドは `&&`・`;`・パイプで連結せず、1 コマンドずつ単独で実行する（連結すると permission の allow が効かず auto mode classifier に止められる）。classifier に拒否された操作を別の道具で迂回しない
- gh は `ghrun gh` で呼ぶ。401 や token 欠落のときは Agent から再生成せず、ユーザーに通常のターミナルで `ghrun --refresh` を依頼する
- 古い PR をマージする前に、ADR など連番ファイルの番号が default 側と重ならないか確認する（計画の D 区分）

## 手順

成果物は作業 worktree の `.context/<YYYY-MM-DD>-branch-fleet/` に置く（以下 `$D`）。各 Step の JSON / Markdown が次 Step へ進む条件になる。

1. 棚卸し（読み取り専用）

   ```bash
   python3 <skill>/scripts/fleet_scan.py --root "$(ghq root)" --root ~/ghq --out "$D/01-scan.json" [--prune]
   ```

   - `--root` は repo 1 つ、ghq root（host/owner/repo の 3 階層）、`~/Claude/repos` のような symlink 置き場のいずれでもよい。`~/Claude/ghq` と旧配置の `~/ghq` を両方渡すと、後に出た同じ GitHub repo の checkout は `duplicate_of` になり、リモート側の集計は 1 回だけになる
   - 同じ repo かどうかは、origin URL の slug を `ghrun gh repo view` で GitHub 上の現在の owner/name に解決して判定する（`slug`。origin URL のままの値は `origin_slug`）。転送・リネーム前の slug を origin に持つ checkout も `duplicate_of` になる。解決に失敗した checkout は `slug_error` を残して origin の slug のまま扱い、ログに出す。`--no-pr` では解決しない
   - 既定では fetch しない。最新化するなら `--fetch`、`upstream gone` を正確に出すなら `--prune`（remote-tracking ref の掃除だけでブランチは消さない）
   - 他社・チームの外部 repo は `--exclude <slug>` で外す
2. 計画（読み取り専用）

   ```bash
   python3 <skill>/scripts/fleet_plan.py --scan "$D/01-scan.json" --out-dir "$D" [--me <自分の author email の一部>]
   ```

   `02-plan.md` の区分: A ローカルのマージ済み / B リモートのマージ済み（自分・他者）/ C open PR / D 連番衝突 / E PR 無しの未マージリモート / F PR クローズ済みの未マージ / G 未 push のローカル / H dirty な作業ツリー / I 消えた worktree の登録 / J 保護対象 / K スキャン失敗

   J には、B から外したリモートのマージ済みブランチが入る: 同じ GitHub repo の全 checkout を通じてセッション worktree で checkout 中のもの（`kept_in_session_worktree`）と、直近 24h に動きのある worktree / main checkout で checkout 中のもの（`kept_recent_worktree`）。B の各項目は `checkouts`（その repo の全 checkout の path）を持ち、手順 5 の再検証が使う。`last_activity` の無い古い scan では worktree の最終コミット日（`last`）で判定し、前日以降なら直近として扱う
3. 承認を取る: `02-plan.md` の区分ごとの件数と代表例を示し、「どの区分を実行するか」をまとめて 1 回で聞く。承認された区分だけを次へ進める
4. ローカルブランチ削除（区分 A）

   ```bash
   python3 <skill>/scripts/fleet_delete_local.py --plan "$D/02-plan.json" --out "$D/03-local-delete.json"            # dry-run
   python3 <skill>/scripts/fleet_delete_local.py --plan "$D/02-plan.json" --out "$D/03-local-delete.json" --execute  # 承認後
   ```

   削除直前に tip 不変・どの worktree でも checkout されていない・default に取り込み済みを再検証し、外れたものは skip する。`03-local-delete.json` に full SHA が残るので `git -C <path> branch <branch> <full_tip>` で復元できる。`--repo` で承認された repo に絞れる
5. リモートブランチ削除（区分 B、承認がある repo だけ）

   ```bash
   python3 <skill>/scripts/fleet_verify_remote.py --plan "$D/02-plan.json" --out "$D/05-remote-verified.json"
   ```

   この script は削除しない。plan の `checkouts` にある全 checkout の worktree を実行時に読み直し、セッション worktree か直近 24h に動きのある worktree で checkout 中のブランチを skip する。`checkouts` の無い古い plan や読めない checkout がある repo はコマンドを出さずに skip するので、fleet_plan.py を再実行する。出力の `CMD` 行（repo ごとの `git -C <path> push origin --delete ...`）をユーザーに示し、承認後に 1 行ずつ単独で実行する。実行後に open PR 数を確認し、巻き添えのクローズが無いことを確かめる
6. worktree の登録掃除（区分 I）は `git -C <repo> worktree prune --dry-run` で確認してから、承認後に repo ごとに単独実行する
7. worktree の削除（ユーザーが範囲を明示した場合だけ。計画の区分には入らない）

   ```bash
   python3 <skill>/scripts/fleet_remove_worktrees.py --scan "$D/01-scan.json" --kind session --min-idle-days 7 --out "$D/06-worktrees-dryrun.json"   # dry-run
   python3 <skill>/scripts/fleet_remove_worktrees.py --execute --dry-run-result "$D/06-worktrees-dryrun.json" --out "$D/06-worktrees-result.json"  # 承認後
   ```

   - `--kind session` は `.claude/worktrees/` 配下、`--kind temp` は Agent が作ったそれ以外の worktree（`.context/wt/<branch>` など）。`~/.codex/worktrees/` と main checkout は候補にしない。`--min-idle-days` はユーザーが示した日数で、1 未満は受け付けない。`--repo` で repo を絞れる
   - dry-run はその種別の worktree を全件並べ、消せるもの（`would remove`）と skip の理由を出す。この一覧の件数と内訳をユーザーに示して承認を取る。`--execute` は dry-run で `would remove` だったものだけを対象にし、消す直前に同じ検査をやり直す（dry-run の後で条件を満たすようになったものは消さない）
   - 検査: 登録済みで lock されていない / HEAD・ブランチ・tip が scan から不変 / default に取り込み済み（祖先、tree が変わらない、マージ済み PR の head と一致のいずれか）/ git 上の動き（コミット、checkout、未コミットの編集）が指定日数以上前 / その path の Claude Code の会話記録（`~/.claude/projects/` の jsonl）の更新が指定日数以上前か記録なし / cwd にしているプロセスなし（`lsof`。使えないときは何も消さずに止まる）/ 追跡ファイルの編集なし
   - git 管理外のファイル（untracked と ignored）は、消す前に `$D/wt-backup/<repo>__<kind>__<フォルダ名>.tar.gz` へ保存する。合計が `--max-backup-mb`（既定 300）を超える worktree は skip するので、中身を見て上限を上げるか見送るかを決める
   - 復元: `git -C <repo> worktree add <worktree> -b <branch> <tip>` のあと、そのフォルダで tar を展開する（path・full SHA・tar の場所は result JSON）
   - リモートブランチには触れない。worktree が無くなって空いたマージ済みのリモートブランチは、手順 1・2・5 をやり直して消す
   - この script や `fleet_common.py` を変えたら `python3 <skill>/scripts/fleet_remove_worktrees_selftest.py --work-dir "$D"` を実行し、すべて ok になることを確かめる（使い捨ての repo で dry-run・削除・復元を試す。実在の repo と GitHub には触れない）
8. 結果を `$D/04-result.md` にまとめる: 承認範囲、実施件数、skip 理由、見送り項目、復元方法

## PR のマージ・クローズ

- マージはユーザーが PR を指定して指示した場合だけ、`ghrun gh pr merge <n> -R <slug> --match-head-commit <sha> --<merge|squash|rebase>` を 1 件ずつ単独で実行する。方式は repo の設定と既存運用に合わせる
- auto mode classifier が `Merge Without Review` などで拒否したら再試行も迂回もせず、拒否された PR を列挙してユーザーに渡す
- クローズは提案に留め、明示承認があった PR だけを単独コマンドで閉じる

## repo の取り込みと日常同期

- 新しい repo は `ghq root` 配下に置く（`ghq root` が期待する root を返すことを確認してから `ghq get`。環境固有の後処理、例えば `repos/` への symlink 追加は、その環境の指示ファイルに従う）
- push 権限のある repo の定期的な fast-forward 追従は dotfiles 管理の `repo-sync`（`~/.local/bin/repo-sync`、LaunchAgent で毎時実行）が担う。clean かつ fast-forward 可能なものだけ pull し、dirty / ahead / diverged は ATTENTION として報告するので、その一覧を棚卸しの入力にしてよい
