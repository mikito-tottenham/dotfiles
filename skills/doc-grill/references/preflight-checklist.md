# 送付前検品チェックリスト

社外に出す文書の最終ゲート。収束後、送付・アップロードの前に通し、結果を `.context/<task>/90-preflight.md` に書く。1 項目でも不合格なら「送付可」としない。送付・アップロード・共有設定の変更はこのチェックの範囲外で、ユーザーの明示指示を受けて別に行う。

## 結果の型

```markdown
---
task: <task>
phase_or_step: 90-preflight
created_at: <YYYY-MM-DD>
target: <検品したファイルの path>
source_of_truth: <正本の path と commit / 更新時刻>
---

| # | 項目 | 結果 | 確認方法 | 備考 |
|---|---|---|---|---|
| 1 | ファイル形式 | 合格 / 不合格 / 対象外 | | |

判定: 送付可 / 不可（理由）
```

## 1. ファイル形式

- 依頼された形式（pdf / pptx / docx / xlsx など）で出力されている
- 最新の正本から生成している。正本の更新時刻・commit と派生物の生成時刻を比べる
- ファイル名が repo や組織の規約に沿っている（下書きに付ける接頭辞の要否など）
- 開ける。ページ数・スライド数が想定どおり
- 正本の本文が派生物に欠けずに入っている。PPTX は `markitdown deck.pptx > .context/<task>/deck.md` のあと `scripts/pptx_text_coverage.py <原稿.md> .context/<task>/deck.md --section '## 本文'` で照合する（exit 1 = MISSING あり）。見出しと本文が別のテキストボックスに分かれると欠落に見えるので、内容の欠落だけを見る
- ページ数・文字数: `pypdf` でページ数とテキスト抽出を確かめ、はみ出し（ページ数の想定外の増加）を見つける

## 2. 日本語フォント

- PDF: `pdffonts <file>.pdf` で、日本語フォントが埋め込まれている（`emb` が yes）ことと、意図しない代替フォントが無いことを確かめる
- 画像にして目で見る: `pdftoppm -jpeg -r 110 <file>.pdf <outdir>/page` で各ページを画像にし、文字化け（豆腐）、代替フォントへの置き換え、はみ出し、改行位置の崩れを確かめる
- pptx / docx は PDF に書き出してから上の 2 つを行う。PPTX は同梱の `scripts/render_pptx.sh <deck.pptx> [keynote|soffice]` で `render/deck.pdf` と `render/slide-NN.jpg` を作れる（macOS の既定は Keynote、それ以外は LibreOffice）。macOS で PowerPoint を AppleScript から開くと、ファイルアクセス許可のダイアログで止まることがある。Keynote で開く場合は、Keynote のコンテナ（`~/Library/Containers/com.apple.iWork.Keynote/Data/tmp/`）にコピーしてから開くと書き出せた（2026-09-11 観測、script はこれを行う）。Keynote の描画は書体・行送りが近似なので、余白に 1 割ほどの余裕を見る
- repo に描画用の script があれば、そちらを優先する

## 3. 拡大時の鮮明さ

- `scripts/check_sharpness.py <file>.pdf <file>.pptx` が exit 0 である。不合格になるのは、PDF の Type 3 フォント・未埋め込みフォント（Acrobat・Chrome・Drive のプレビューで文字が細く掠れる）、文字が無く画像だけのページ・スライド（文字ごと画像化されている）、配置サイズで 200ppi 未満の写真（JPEG）、288ppi 未満の可逆形式の画像（PNG など。スクリーンショットや図版）
- 不合格のときは派生物を加工せず、正本と書き出し経路を直す。Type 3 フォントは、テーマや CSS のフォントを静的 TrueType（BIZ UDPゴシック / BIZ UDP明朝など。Regular と Bold の実体）の `@font-face` に替え、ヒラギノ・游ゴシック・Noto Sans JP / CJK と fallback の列挙を外して作り直す。文字・表・図解を文字データとベクター（HTML / CSS、SVG、Office のテキストボックスや図形）で組み直し、写真は解像度の足りる素材に差し替えるか小さく配置する。スクリーンショットは 2 倍以上の倍率で撮り直す
- 写真が主役のページなど意図した例外だけ `--allow-image-only` / `--min-ppi <n>` / `--min-ppi-lossless <n>` を使い、理由を備考に書く
- docx は PDF に書き出してから同じ検査をする
- 目でも確かめる: `pdftoppm -r 400 -f <n> -l <n> -png <file>.pdf <outdir>/zoom` で図のあるページを拡大し、文字と線の縁がにじんでいないことを見る。スクリーンショットの中の文字は、下限を満たしていても拡大すればぼけるので、読ませたい文字が画像の中だけに無いことも見る
- Google スライドで渡す資料は `scripts/check_gslides.py <profile> <presentationId> [--pptx <変換元>.pptx]` が exit 0 である。不合格になるのは、文字（`textRun`）の無いスライド、背景が画像のスライド、ページの 8 割以上を覆う画像、変換元の PPTX と一致しないスライド数・文字数。はみ出しと重なりは検査できないので、編集画面（`/edit`）で全ページを見る。入れ替えた直後の `/preview` は古い描画を返すことがあるので使わない
- 拡大しての確認は PDF ビューア（ブラウザの PDF 表示、macOS のプレビュー、Acrobat）か上の `pdftoppm` で行う。Google Drive のプレビューは PDF を 1 ページあたり横 3,200px までの画像に変換して表示し、Retina 相当の画面では 200% を超えると合格した PDF でも掠れるので、合否に使わない（dotfiles ADR-0080 追記）

## 4. 顧客に出せない文言

- 内輪の表現、社内の略語、作業者の視点の言い回し（例: 自社を「実験台」と表現する類）
- 保証・断定の表現（必ず、確実に、100% など）で、根拠が無いもの
- 裁定で保留にした論点が、確約の表現になっていないか
- 相手の行為の書き方、敬語の誤り（`japanese-business-writing` で確かめる）
- 相手に伝えた条件・範囲を超える約束
- repo の文言ルールの禁止表現

## 5. 機密・内部メモの混入

- 残ってはいけない作業用の印: `要確認`、`TODO`、`TBD`、`〔`、`［要`、`FIXME`、`xx` などのプレースホルダ
- 内部の path や作業痕跡: `.context/`、`/Users/`、repo 名、branch 名、ADR 番号
- AI の作業メモ: モデル名、エージェント名、「レビュー指摘」「裁定」などの工程の語
- 他の顧客・案件の名称、関係者の実名、金額、連絡先のうち、この相手に出してよいと確認できないもの
- Office ファイルの隠れた情報:
  - pptx: 発表者ノート（`ppt/notesSlides/`）、コメント（`ppt/comments/`、`ppt/commentAuthors.xml`）、非表示スライド
  - docx: 変更履歴（`word/document.xml` の `w:ins` / `w:del`）、コメント（`word/comments.xml`）
  - 共通: 作成者などのプロパティ（`docProps/core.xml`）
  - 確認例: `unzip -l <file>` で該当パーツの有無を見て、`unzip -p <file> <part>` で中身を見る
- PDF のテキスト（`pdftotext`）と Office のテキスト（markitdown など）に対して、上の語を `rg` で検索する

## 6. 送付物一式

- 同時に送る文書（送付メール、質問リスト、案内文）も同じ検品を通した
- 送付メールの本文は `japanese-business-writing` で確かめた
- 添付の数・ファイル名が送付メールの記述と一致している
