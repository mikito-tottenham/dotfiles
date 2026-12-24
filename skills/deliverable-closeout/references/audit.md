---
title: 成果物のリンク・索引の棚卸し（設定と結果の形式）
updated_at: 2026-12-24
source: 2026-12-24 の棚卸しで使い捨てにした script 4 本を汎用化
---

# 成果物のリンク・索引の棚卸し（設定と結果の形式）

読み取りだけの検査。Drive へは `files get` / `files list` / `about get` しか呼ばず、リポジトリも Drive も変更しない。直す作業（索引への追記、Drive への保存）は検査結果をユーザーに見せた後の別の作業で、Drive への保存は SKILL.md の Workflow の承認を通す。

## 設定（`$D/audit-config.json`）

```json
{
  "task": "<task>",
  "phase_or_step": "00-audit-config",
  "created_at": "<ISO8601>",
  "repos": [
    {"name": "<repo>", "root": "/abs/path/to/repo", "profile": "<gws-account profile>"}
  ],
  "deliverable_areas": {
    "<gws-account profile>": ["Claude Code 成果物", "<成果物フォルダ名>"]
  }
}
```

- `repos` は検査するリポジトリと、そのリポジトリが属する組織の profile。対応は作業ルートの `AGENTS.md` のアカウント境界の表から写す。表に無いリポジトリは入れず、対象外として報告に書く
- `deliverable_areas` は profile ごとの「成果物を置くフォルダ」の名前。Drive 上のフォルダ path（`親/子/孫`）にこの文字列を含むファイルを、索引に載っているべき成果物として扱う。保存先の規約（作業ルートの `AGENTS.md` と repo 文書）から決める。書かなかった profile は Drive 側の検査を飛ばす
- 設定には repo 名・profile・フォルダ名が入るので `.context/` に置き、git 管理下へ写さない

## `$D` に置くファイル

| ファイル | 作る script | 備考 |
|---|---|---|
| `20-link-check.json` | `audit_links.py` | リンクの抽出と生存確認 |
| `21-link-recheck.json` | `audit_links_recheck.py` | 届かなかった ID を他 profile で読み直した結果 |
| `inv/<repo 名>.json` | `deliverable_inventory.py --root <repo> --out ...` | repo 名は設定の `name` と同じにする |
| `drive-index-<profile>-<範囲>.json` | `drive_index.py` | マイドライブと、成果物を置く共有ドライブ（`--drive-id`）ごとに 1 本。Google スライドなどネイティブ形式も索引の対象なら `--all-mimes` |
| `drive-folders-<profile>-<範囲>.json` | `drive_folders.py` | 上と同じ範囲で取る。無いとフォルダ path を復元できず、Drive 側の検査が飛ぶ |
| `30-crosscheck.json` | `audit_crosscheck.py` | 突き合わせの結果。標準出力に件数の要約が出る |

`audit_crosscheck.py` は `drive-index-*.json` と `drive-folders-*.json` を、ファイル名ではなく中の `profile` で束ねる。`<範囲>` は区別できれば何でもよい（`my`、共有ドライブの略称など）。

## リンクの状態（`20-link-check.json` の `results`、`30-crosscheck.json` の `links`）

| status | 意味 | 読み方 |
|---|---|---|
| `ok` | その repo の profile で読める | 対応不要 |
| `trashed` | ゴミ箱にある | 索引から外すか、復元するかをユーザーに確認 |
| `other_profile` | repo の profile では読めず、別の profile で読める | 別組織の Drive にある資料。索引や本文にその旨（どの組織の Drive か）が書いてあれば問題なし。書いていなければ、置き場の誤りか注記漏れとして報告 |
| `not_found_or_no_access` | Drive が 404 を返した | **削除と断定しない**。Drive は「削除済み」と「このアカウントから見えない」を区別せず 404 を返す。他メンバーの個人ドライブのファイル、共有を外されたファイル、会議の自動メモなどが同じ形になる。`where`（ファイル:行）で文脈を読み、「届かない」と報告する |
| `forbidden` | 403（権限なし） | 同上。存在はするが読めない |
| `error` | 3 回試して決着しなかった（rate limit、5xx、timeout） | 結果を読む前にやり直す。script は exit 1 で終わる |
| `not_checked` | `--extract-only` で抽出だけした | 生存確認はしていない |

`no_id` は Drive の ID を取り出せなかった URL（公開フォームの `/d/e/...` など）で、生存確認の対象外。

他の profile でも読めなかった ID は `21-link-recheck.json` の `still_unresolved` に残る。どの profile でも読めないことは削除の証拠にならない（検査に使った profile の外にあるだけのことがある）。共有 Vault のように他メンバーのリンクが多い repo は、件数だけ報告して個別の判定を保留にする。

## 成果物の分類（`30-crosscheck.json` の `repos.<repo>.files[].class`）

| class | 意味 |
|---|---|
| `drive_and_index` | Drive にあり（md5 か名前が一致）、その repo の文書からそのファイルへのリンクがある |
| `drive_not_indexed` | 同じ md5 のファイルが Drive にあるが、repo からのリンクが無い |
| `name_only_not_indexed` | 同名のファイルが Drive にあるが中身（md5）が違う、または Google 形式に変換済み。リンクも無い。版の食い違いを疑う |
| `not_in_drive` | Drive の一覧に md5 も名前も一致が無い |

読むときの注意:

- 「リンクがある」はファイルそのものの ID で判定する。索引がフォルダのリンクだけを載せる領域（実名を書かない決まりの領域など）と、文章で言及しているだけのファイルは `drive_not_indexed` に出るので、索引を開いて確かめてから漏れと判断する
- 外部から受領した原本（領収書、受領資料）と `.context/` の途中版は Drive 保存・索引の対象外（作業ルートの `AGENTS.md`）。`deliverable_inventory.py --include-context` を付けた場合や、受領物を置く repo では、`drive_not_indexed` / `not_in_drive` の大半がこれに当たる
- `git` が `tracked` の PDF / Office は「成果物を git に入れない」決まりに反していないかを別に確かめる（`git_tracked` に件数が出る）
- `version_families` は、日付と版を表す語（v2、最終、draft、のコピー など）を除くと同じ名前になるファイルの組。版の並びの候補で、別の文書がまとまることもある
- `skipped` に載った repo / profile は入力が足りず判定していない。「Drive に無い」と読まない

## Drive 側（`30-crosscheck.json` の `drive.<profile>`）

- `unreferenced`: 成果物フォルダにあり、検査したどの repo の文書からもリンクされていないファイル。索引の漏れの候補
- `dup_md5`: 同じ中身が 2 か所以上にある。`same_name_same_folder`: 同じフォルダに同名が並ぶ
- 一覧は `drive_index.py` を取った範囲に限られる。取っていない共有ドライブのファイルは出ない

## 報告

件数は `audit_crosscheck.py` の要約をそのまま使い、個別の行は `30-crosscheck.json` から必要な一覧だけを取り出して示す（JSON 全体を読み込まない）。報告には、検査した repo と profile、対象外にした repo とその理由、`skipped`、やり直しが要る `error` の有無を必ず含める。ファイル名・フォルダ名に実名が入ることがあるので、結果は `.context/` と返答にだけ書き、git 管理下の文書へ写すときは repo の実名ルールに従う。
