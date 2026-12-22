---
title: gws-account プロファイル運用
updated_at: 2026-12-15
source: 旧 agents-common.md「Google Workspace (gws) アカウント運用」節から移設（ADR-0062）
---

# gws-account プロファイル運用

常時ルール（agents-common.md に残る下限ルール）: gws は必ず `gws-account <profile> ...` で実行し、素の `gws` はアカウント境界のある作業で使わない（ADR-0048）。実メールアドレスは git 管理下の文書やコミットメッセージに書かない。

## プロファイル対応（この環境）

| profile | 組織 | 備考 |
|---|---|---|
| `taskell` | taskell.ai | Taskell Management 共有ドライブを含む |
| `ges-claude` | yoake-entertainment.jp | Claude の MCP コネクタ（Gmail / Drive / Calendar / Slack）と同じアカウント |
| `twinplanet` | twinplanet.co.jp | TWIN PLANET 作業 |
| `amicitia` | amicitia.jp | 個人 Gmail のカレンダーに owner 権限を持つ |
| `bail` | 個人 Gmail（gmail.com） | Gmail・Drive・Calendar・Docs・Sheets・Slides（ADR-0085、2026-12-15 追記で読み取り専用をやめた） |

- 実メールアドレスは `gws-account <profile> auth status` の `user` フィールドで実行時に確認する
- 個人 Gmail は `bail` で操作する。個人カレンダーは `bail` で直接操作でき、`amicitia` 経由（owner 権限、2026-09-09 実測）でも操作できる

## `bail`（個人 Gmail）

- ほかのプロファイルと同じく、書き込み（送信・ラベル変更・削除・Drive の作成や共有など）はユーザーが指示した操作だけにする。証憑を Drive へ取り込む流れは、引き続き作業リポジトリの skill（amicitia の経費 skill）が持つ
- ログインは `gws-account bail auth login` で行い、スコープの選択画面では既定の 9 個をすべて選んだまま確定する。有効な API は Gmail・Drive・Calendar・Docs・Sheets・Slides で、Tasks と Pub/Sub は使うときに GCP プロジェクト `gws-bail-claude` で有効にする
- OAuth クライアントは External・公開ステータス「本番」（Google の確認は未申請。2026-12-22 に「テスト」から変更）で、7 日ごとの失効は無い。6 か月使わない、パスワードを変える、アクセスを取り消す、のいずれかで失効する。`invalid_grant` になったら、`gws-account bail auth login` を実行するマシンの名前を添えて、ブラウザで個人 Gmail を選ぶようユーザーに依頼する。他のプロファイルで代わりに読まない
- `auth status` に `user` が出ない場合、アカウントは `gws-account bail gmail users getProfile --params '{"userId":"me"}'` の `emailAddress` で確認する
- `client_secret.json` と `credentials.json` は、ほかのプロファイルと同じく 1Password（`Secrets Manifest`）に登録してある。別のマシンでは再ログインせず `opmaterialize restore` で配置する。再ログインしたときは `auth export --unmasked` で `credentials.json` を作り直し、`opmaterialize add` で更新する（手順は dotfiles の `docs/web-session-runner-setup.md`）
- 初期設定と OAuth クライアントの作り直しは ADR-0085 の手順に従う。有効にする API とスコープは同 ADR の 2026-12-15 追記、公開ステータスと `credentials.json` の扱いは 2026-12-22 追記を正とする

## 再認証

- `bail` 以外の各プロファイルの OAuth クライアントは所属組織の internal 設定。別組織のアカウントを選ぶと `403 org_internal` になる。他環境（Manzoku）の作業アカウントはこの環境のブラウザでは選択できないため、リポジトリ文書に書かれた作業アカウント名をそのまま再ログイン先として案内しない
- 再認証をユーザーへ依頼する前に、`gws-account <profile> auth status` で有効な別プロファイル（`token_valid`）による代替可否を確認する。1 プロファイルの失効は全プロファイルの失効ではない。ただし別アカウントへの自動切り替えを復旧経路にしない
- 依頼するときは、対象プロファイル（`gws-account <profile> auth login` の形まで）と、ブラウザのアカウント選択画面で選ぶべきメールアドレスを明示する

## カレンダー共有 ACL

- `calendar-acl plan` で差分を確認してから `calendar-acl apply` で変更する。`gws calendar acl` の直接実行や Web UI での個別変更を混ぜない
- ポリシー実値は 1Password 管理で `opmaterialize restore` で復元する（ADR-0059）
- 外部宛 ACL は `acl list` で実効 role を再確認する
