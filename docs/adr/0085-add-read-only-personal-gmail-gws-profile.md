---
title: "Add a Read-Only Personal Gmail Profile to gws-account"
date: 2026-10-05
worked_at: 2026-10-05 JST
agent_model: "Claude Opus 5.5 (claude-opus-5-5)"
status: accepted
related_adr: ["0048", "0055", "0060", "0063"]
updated_at: 2026-12-22
updated_by_agent_model: "Claude Opus 5.6 (claude-opus-5-6)"
---

# ADR 0085: 個人 Gmail を読み取り専用の gws-account プロファイル `bail` として追加する

## Context

経費の証憑（領収書メールと添付 PDF）の多くは代表の個人 Gmail（gmail.com）に届く。2026-10 の amicitia リポジトリの経費作業では、個人 Gmail を Chrome の画面操作でしか読めず、遅いうえに取りこぼしが起きた。

既存の 4 プロファイル（taskell / ges-claude / twinplanet / amicitia）の OAuth クライアントは、どれも所属組織の Internal 設定である。gmail.com のアカウントでログインすると `403 org_internal` になるため、個人 Gmail を CLI から読む経路が無かった。

前提として、次の 2 点がある。

- OAuth 同意画面の User type（Internal / External）はプロジェクト単位の設定で、1 つのプロジェクトに両方は置けない。
- gws は config dir の `client_secret.json` にある `project_id` を quota project として API に送る（`docs/web-session-runner-setup.md` の gws 節）。ログインするアカウントがそのプロジェクトを使えないと 403 になる。

amicitia の経費 skill（expense-receipt-ingest）は、個人 Gmail 側の処理を「送信元アカウント内で完結する Apps Script と共有フォルダ」で行う方針をとっている。

## Decision

> 2026-12-15 の追記で、3 の有効化する API、4 のスコープ、6 の用途の限定を置き換えた。下の「初期設定の手順」と「確認手順」も、スコープと API に関する部分は追記のほうを正とする。
>
> 2026-12-22 の追記で、3 の公開ステータス（テスト → 本番）と、5 の `credentials.json` を登録しない決まりを置き換えた。手順 5・10 と「7 日後以降」の記述も、追記のほうを正とする。

1. プロファイル名を `bail`、config dir を `~/.config/gws/accounts/bail/` とする。`gws-account` ラッパーは変更しない。プロファイル名を引数で受ける既存の仕組みで足りる。
2. GCP プロジェクトは、個人 Gmail アカウント自身が所有する新規プロジェクト（組織なし）にする。既存プロジェクトには足さない。
3. OAuth 同意画面は External、公開ステータスは「テスト」、テストユーザーは本人の個人 Gmail だけにする。クライアントの種類はデスクトップ アプリ、有効にする API は Gmail API だけにする。
4. スコープは `https://www.googleapis.com/auth/gmail.readonly` だけにし、`auth login --scopes` で毎回明示する。`drive.readonly` は付けない。添付 PDF は Gmail API（`users.messages.attachments.get`）で取得でき、Drive を読む用途が無いため。読み取り専用はラッパーではなく OAuth スコープで担保する（書き込み API は Google 側で拒否される）。
5. secret の扱い:
   - `client_secret.json` は `opmaterialize add` で 1Password（`Dotfiles Secrets` / `Secrets Manifest`）に登録し、他のマシンでは `opmaterialize restore` で配置する。
   - `credentials.json` は export せず、1Password にも登録しない。テスト公開の refresh token は 7 日で失効するため、保存しても復元時には使えない。失効前の token を 1Password と cloud セッションへ広げるだけになる。
   - ログイン状態は、`auth login` が作る machine-local の `credentials.enc` にだけ置く。これは他のプロファイルと同じ扱いである（ADR-0048）。
6. 用途は Gmail の検索と、メッセージ・添付ファイルの取得に限る。証憑を Drive へ取り込む流れ（個人 Gmail の Apps Script → 共有フォルダ → amicitia）は、引き続き amicitia の経費 skill が持つ。`bail` プロファイルでは書き込みをしない。
7. 失効したときの復旧は、同じプロファイルでの再ログインだけとする。別プロファイルで代わりに読まない（ADR-0048）。

## 検討した代替案

- **既存プロジェクト（例: amicitia）にクライアントを足す**: User type がプロジェクト単位のため、そのプロジェクトを External に変える必要がある。既存プロファイルの設定を変えてしまうので採らない。
- **公開ステータスを「本番」（未確認のまま）にする**: 7 日での失効が無くなり、再ログインの手間は減る。一方で、同意のたびに未確認アプリの警告を越える必要があり、個人のメール全体を読める refresh token が長く有効なまま残る。token の寿命を短く保つことを優先し、まずテストで運用する。再ログインの負担が大きければ見直す。
- **`drive.readonly` も付ける**: 今回の用途に要らないので付けない。

## Consequences

- 個人 Gmail の検索と、添付 PDF を含むメッセージの取得を、`gws-account bail ...` で行えるようになる。
- 最後のログインから 7 日を過ぎると、再ログイン（ブラウザでの同意 1 回）が要る。経費作業の頻度では、作業のたびに 1 回になる見込み。
- cloud セッションでは `bail` を使えない。1Password から復元されるのは `client_secret.json` だけで、token が無いため。
- 再ログインで `--scopes` を省くと書き込みできるスコープを要求しうるため、`skills/gws-cli-runner/references/account-profiles.md` と `SKILL.md` に、指定したスコープでログインし直すことを明記した。

## 初期設定の手順（ユーザー作業）

認証の操作とクレデンシャルの入力・保存はユーザーが行う。Agent は代行しない。

### A. Google Cloud Console（ブラウザ）

1. https://console.cloud.google.com/ を開き、右上のアカウントが**個人 Gmail**であることを確認する。業務アカウントで操作しない。
2. 新しいプロジェクトを作る（名前の例: `gws-cli-bail`、場所は「組織なし」）。
3. 「API とサービス」→「ライブラリ」で **Gmail API** だけを有効にする。
4. 「Google Auth Platform」→「使ってみる（Get started）」で同意画面を作る。
   - アプリ名: 自分で見分けられる名前（例: `gws-cli-bail`）
   - ユーザー サポートメール・連絡先: 個人 Gmail
   - 対象（Audience）: **外部（External）**
5. 「対象（Audience）」の画面で次を確認・設定する。
   - 公開ステータスが「テスト」のままであること。「アプリを公開」は押さない。
   - 「テストユーザー」に個人 Gmail を 1 件だけ追加する。
6. 「データアクセス（Data access）」→「スコープを追加または削除」で `https://www.googleapis.com/auth/gmail.readonly` だけを追加して保存する。審査が必要と表示されても、テスト公開のままなら申請しない。
7. 「クライアント（Clients）」→「クライアントを作成」で、アプリケーションの種類を**デスクトップ アプリ**にして作成する。作成直後のダイアログで **JSON をダウンロード**する（閉じると secret を再表示できない）。

### B. Mac のターミナル

8. JSON をプロファイル dir に置く。ファイル名は実際にダウンロードしたものを指定する。`~/Downloads` には他のプロファイルの `client_secret_*.json` が残っていることがあるため、ワイルドカードを使わない。

   ```bash
   mkdir -p ~/.config/gws/accounts/bail
   chmod 700 ~/.config/gws/accounts/bail
   cp ~/Downloads/<ダウンロードしたファイル名>.json ~/.config/gws/accounts/bail/client_secret.json
   chmod 600 ~/.config/gws/accounts/bail/client_secret.json
   jq -r '.installed.project_id' ~/.config/gws/accounts/bail/client_secret.json
   ```

   最後のコマンドで、手順 2 のプロジェクト ID が出ることを確かめる。

9. `client_secret.json` を 1Password に登録し、元のダウンロードファイルを消す。

   ```bash
   opmaterialize add ~/.config/gws/accounts/bail/client_secret.json
   opmaterialize diff
   rm ~/Downloads/<ダウンロードしたファイル名>.json
   ```

   `opmaterialize diff` では、`bail/client_secret.json` の行が `unchanged` であることを確かめる。

10. ログインする。必ずフォアグラウンドで、`--scopes` を付けて実行する。

    ```bash
    gws-account bail auth login --scopes https://www.googleapis.com/auth/gmail.readonly
    ```

    - ブラウザのアカウント選択で個人 Gmail を選ぶ。
    - 「Google はこのアプリを確認していません」と出たら、アプリ名が手順 4 で付けた名前であることを確かめてから「続行」を押す。
    - 許可する権限が「メールの閲覧」だけであること（送信・削除・管理が含まれないこと）を確かめてから許可する。
    - `auth export` は実行しない（`credentials.json` を作らない）。

## 確認手順

ユーザーが初期設定を終えたら、次の読み取り操作で確認する。Agent が実行してよい。

```bash
gws-account bail auth status 2>/dev/null | jq '{token_valid, scopes}'
gws-account bail gmail users getProfile --params '{"userId":"me"}' | jq -r '.emailAddress'
gws-account bail gmail users messages list --params '{"userId":"me","q":"from:email.apple.com","maxResults":1}'
```

期待する結果:

1. `token_valid` が `true`。`scopes` に `https://www.googleapis.com/auth/gmail.readonly` があり、`gmail.modify` / `gmail.send` / `gmail.compose` / `https://mail.google.com/` / `drive` が無い。
2. `emailAddress` が個人 Gmail である。表示されたアドレスは git 管理下の文書やコミットメッセージに書かない（ADR-0060）。
3. `messages` が 1 件返る。

7 日後以降は `token_valid` が `false` になる。そのときは手順 10 をもう一度行い、上の確認をやり直す。

## 追記（2026-12-15）: 読み取り専用をやめ、Gmail 以外の API にも使う

- ユーザーの決定（2026-12-15）: `bail` を Gmail の読み取り専用に限らず、ほかのプロファイルと同じ広さで使う。きっかけは「すべての Google アカウントにアクセスできないのか」という問いである。初期設定が済んでいなかったため、`bail` の config dir は空のままだった。
- 今回の設定は次のとおり。Google Cloud Console の操作は、ユーザーのチャットでの承認を受けて Agent が Claude in Chrome で行った。ユーザーデータに関するポリシーへの同意と OAuth の許可はユーザーが行った。
  - プロジェクト `gws-bail-claude`（組織なし、個人 Gmail が所有）。
  - 同意画面は External・テスト。テストユーザーは本人の個人 Gmail だけ。ここは Decision 3 と変わらない。
  - 有効にした API: Gmail、Drive、Calendar、Docs、Sheets、Slides。
  - クライアントの種類はデスクトップ アプリ（名前 `gws-cli bail`）。
- スコープは、`--scopes` を付けない `gws-account bail auth login` の選択画面で既定の 9 個をすべて選んだ。`drive`、`spreadsheets`、`gmail.modify`、`calendar`、`documents`、`presentations`、`tasks`、`pubsub`、`cloud-platform` である。Tasks API と Pub/Sub API は有効にしていない。使うときに有効にする。
- 置き換えるのは Decision 3 の「有効にする API は Gmail API だけ」、Decision 4 のスコープ、Decision 6 の用途の限定と「書き込みをしない」の 3 点である。書き込みは、ほかのプロファイルと同じく、ユーザーが指示した操作だけに限る（共通ルール）。
- 次の点は変えない。
  - Decision 1・2・7。
  - テスト公開。refresh token は最後のログインから 7 日で失効する。
  - Decision 5。`client_secret.json` だけを 1Password に置き、`credentials.json` は export しない。
- 個人カレンダーは `bail` で直接操作できるようになった。`amicitia` 経由の経路（owner 権限）も残る。
- 確認結果（2026-12-15）: `auth status` は `token_valid: true`。Gmail の `users.getProfile`、Drive の `files.list`、Calendar の `calendarList.list` がいずれも成功した。
- 初期設定の途中で、`opmaterialize add` の不具合が見つかった。op 2.42.0 では `op item edit` に JSON を `<` のリダイレクトで渡しても反映されず、項目に中身が入らないまま manifest も更新されなかった。`--template` で渡すように直し、手順 9 の `opmaterialize diff` で `bail/client_secret.json` が `unchanged` になることを確認した。

## 追記（2026-12-22）: 公開ステータスを「本番」にし、`credentials.json` を 1Password に登録する

- ユーザーの決定（2026-12-22）: `bail` をほかのアカウントと同じ設定にし、すべての Mac から使えるようにする。7 日ごとの失効で、急ぎのメールを読めないことが起きたのがきっかけである。
- 公開ステータスを「テスト」から「本番」に変えた。Google の確認は申請していないので、同意のときに未確認アプリの警告が出る。公開するには、ブランディングの画面でホームページ、プライバシーポリシー、承認済みドメインを登録する必要があった。未登録の間は「アプリを公開」を押せない。
- テストのときに発行した refresh token は 7 日で失効するので、変更後に 1 回ログインし直した。
- `auth export --unmasked` で `credentials.json` を作り、`opmaterialize add` で登録した。別のマシンは `opmaterialize restore` で配置し、ログインはしない。cloud セッションの復元対象にもなる。
- 置き換えるのは、Decision 3 の公開ステータス、Decision 5 の `credentials.json` を登録しない決まり、2026-12-15 追記の「変えない」に挙げたテスト公開と Decision 5 の 3 点である。Decision 1・2・7 は変えない。
- 受け入れるリスク: 個人のメールと Drive を読み書きできる refresh token が、長く有効なまま 1Password と各マシン、cloud セッションに置かれる。漏れた疑いがあるときは、Google アカウントの「サードパーティ製のアプリとサービス」でアクセスを取り消す。
- 確認結果（2026-12-22）: 再ログイン後、Gmail の `users.getProfile` が成功した。`opmaterialize diff` で `bail` の 2 ファイルが `unchanged` になった。2 台目の Mac と cloud セッションでの復元は未確認である。
