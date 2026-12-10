---
title: 書き出し経路と検品
updated: "2026-11-30"
source: 業務 repo 群の marp-slides Skill・build_proposal.py・build_pdf.sh・bin/pptx-*
---

# 書き出し経路と検品

正本は Markdown（または差し込みデータ + テンプレート）に置き、PDF / PPTX / HTML は生成物として扱う。経路を選ぶ前に `scripts/preflight_doc_toolchain.py --route <route>` を実行する。

## 経路の選び方

| 求められている形 | 経路 | 備考 |
|---|---|---|
| スライド（PDF で送付） | Marp | repo に Marp の仕組み（`slides/<deck>/deck.md`、`theme.css`、npm scripts）があればそれに従う |
| PowerPoint | built-in の pptx Skill | Marp の既定の `--pptx` は各ページが 1 枚の画像になり、拡大すると掠れ、文字も編集できないので使わない（編集可能な出力は Marp の実験的機能で LibreOffice が要る） |
| Google スライド（Drive のリンクで共有） | 編集可能な PPTX を作り、Google スライドへ変換して Drive に保存 | 共有するスライド資料の最終版はこれにする（PDF の Drive プレビューは拡大すると掠れる）。画像を貼っただけのスライドにしない。手順と PPTX の組み方は下の「Google スライド」 |
| 文書型の提案書（A4 縦） | Markdown → pandoc → HTML → PDF | 表・長文が中心の場合 |
| 同じ型を複数の顧客へ | 差し込みデータ + 固定テンプレート | 下の「差し込み型」 |

## Marp

- 構成は `slides/<deck>/{README.md, deck.md, theme.css, assets/, dist/}`。`deck.md` と `theme.css` が正本。
- 書き出し: `marp deck.md --html -o dist/index.html`、`marp deck.md --pdf -o dist/deck.pdf`。PPTX は pptx Skill で作る。repo の npm scripts があればそちらを使う。
- PDF / PPTX の書き出しには Chromium 系ブラウザが要る。Chrome / Edge が無い環境では `CHROME_PATH` にブラウザ実行ファイルを指定する。
- 日本語フォントは、静的 TrueType のフォントファイル（BIZ UDPゴシック / BIZ UDP明朝など。SIL OFL。Regular と Bold の両方）を repo に置き、`theme.css` の `@font-face` で読み込む（`marp` には `--allow-local-files` を付ける）。`font-family` はその書体だけにし、ヒラギノ・游ゴシック・Noto Sans JP / CJK を fallback に並べない。Chromium はこれらの CFF・可変フォントと、Bold の実体が無い太字を Type 3 フォントとして PDF に埋め込み、Acrobat・Chrome・Drive のプレビューで文字が細く掠れる。フォントを読めない環境では、掠れる PDF を出さずに失敗させる。
- 画像は `assets/` に置いて相対参照する。生成画像に文字を入れず、文字は Marp 側で書く。図解は SVG か HTML / CSS で組み、PNG / JPEG にしない。写真は配置サイズで 200ppi 以上、スクリーンショットは 2 倍以上の倍率で撮った PNG を 288ppi 以上で使う（共通ルール「成果物の鮮明さ」）。

## Google スライド

Drive のリンクで共有するスライド資料は、この経路で Google スライドにする。2026-11-28 に A4 横 6 ページの資料で実測し、文字数・書体（BIZ UDPゴシック）・用紙サイズ・表はそのまま変換された。

1. 編集可能な PPTX を作る。正本が HTML か Marp のときは `uv run scripts/html_to_native_pptx.py <slides.html | deck.md> -o <out>.pptx` で組み直す（下の「HTML / Marp から PPTX へ」）。それ以外は built-in の pptx Skill や python-pptx で、文字をテキストボックス・図形・表に入れて作る。どちらも `doc-grill` の `scripts/check_sharpness.py deck.pptx` を通す。
2. `deliverable-closeout` の `scripts/gslides_convert.py --profile <p> --pptx deck.pptx --name "<名前>" --folder-id <保存先フォルダ>` で Google スライドにする。先に `--dry-run` で保存先と同名の有無を確かめる。同名の Google スライドがあるときは何も作らず止まる。作り直した PPTX で同じリンクのまま入れ替えるときだけ `--file-id <id>` を使う。保存先と承認の扱いは `deliverable-closeout` の手順に従い、共有設定は変えない。
3. `doc-grill` の `scripts/check_gslides.py <p> <id> --pptx deck.pptx` が exit 0 であることを確かめる（文字の無いスライド、背景画像、全面の画像、変換元との文字数の不一致で不合格）。
4. 編集画面（`/edit`）で全ページを目で見る。はみ出しと重なりは API では分からない。入れ替えた直後の `/preview` は古い描画を返すことがあるので、確認に使わない。

PPTX を手で組むときに守ること（Google スライドへの変換でずれた点。`html_to_native_pptx.py` は 1 行ずつ折り返しなしで置くので、この点は起きない）:

- 書体は `a:latin` と `a:ea` の両方に同じ名前（BIZ UDPGothic など Google スライドにある書体）を指定する。
- 行送りを固定（pt 指定）した段落の中で改行（`a:br`）しない。変換後に行が重なる。改行は段落を分ける。
- 図形の中の文字は既定で中央寄せになる。左寄せにしたい段落には揃えを明示する。
- 枠の高さは文字に合わせて伸びず、折り返しは見積もりより早い。枠の高さに 1 行ぶん以上の余裕を取り、1 行の文字数は 1 割ほど少なく見積もる。
- 表の行は文字に合わせて伸び、下にあるものと重なる。表の下は余白を取るか、表をページの最後に置く。
- 文字の途中に図形（丸いラベルなど）は置けない。色付きの文字にするか、別の枠に分ける。

### HTML / Marp から PPTX へ

`scripts/html_to_native_pptx.py` は、Chromium 系ブラウザ（Brave / Chrome / Edge）を headless で開いて印刷用のレイアウトで描画し、要素の位置・背景・枠線と、文字の 1 行ごとの位置・書体・色を読み取って、PPTX の図形とテキストボックスに置き直す。資料ごとの CSS やクラス名に依存しないので、どの repo の HTML / Marp にも使える。HTML のスクリーンショットや PDF を画像にして貼らない。

```bash
uv run <skill-dir>/scripts/html_to_native_pptx.py slides.html -o .context/<task>/deck.pptx --font-dir <BIZ UD の .ttf があるフォルダ>
uv run <skill-dir>/scripts/html_to_native_pptx.py slides/<deck>/deck.md -o .context/<task>/deck.pptx   # Marp。theme は同じフォルダの theme.css
```

- 依存は `uv`（playwright と python-pptx を script が宣言している）と Chromium 系ブラウザ。Marp が入力のときは Marp CLI も要る。
- 書体: Google スライドに無い書体（ヒラギノ・游ゴシックなど）は BIZ UDPGothic に置き換えてから位置を測る。その書体をブラウザが使えないと失敗するので、`--font-dir` に .ttf のあるフォルダを渡す。BIZ UDPGothic / BIZ UDPMincho / Noto Sans JP など Google スライドにある書体はそのまま使う。
- 用紙は CSS の `@page`（size と margin）から決める。スライドは「ほかの section に含まれない section」で、違う資料は `--slide-selector` を渡す。
- 終了コードが 1 のときは、HTML と PPTX で文字数が合わないスライドがある。`<out>.report.json` と標準出力の警告を読む。
- 文字にならないもの（警告が出る）: インライン SVG・canvas・SVG 画像・WebP は 4 倍で撮った PNG になる。撮るときは、その図に重なっている文字・図形と下の地色を写さない（地は透明になり、重なりは別の要素として入る）。文字を含む図は、HTML 側を図形と文字（HTML / CSS）で組み直す。グラデーションは最初の色のベタ塗り、CSS の三角形（border で作る矢印）は四角になる。影・重なり順は再現しない。
- 表は表ではなく、図形と 1 行ずつのテキストボックスになる。Google スライドで文章を打ち直す用途には向かない（直すのは正本の HTML / Marp で、作り直して入れ替える）。
- Marp CLI が `require is not defined in ES module scope` で落ちるときは、入っている版が Node の版に合っていない。Marp CLI を更新するか、`--marp-cmd "npx @marp-team/marp-cli@latest"` のように動く版を指定する。

2026-11-30 に 4 つの repo の 46 本（HTML 14 本、Marp 32 本、476 ページ）を変換し、全ページで文字数が HTML と一致した。Google スライドでの見た目は HTML の A4 横 6 ページの資料で確かめた（はみ出し・重なりなし）。

## pandoc → PDF（文書型）

```bash
pandoc draft.md -s --embed-resources --css style.css --metadata title="<タイトル>" -o .context/<task>/draft.html
# Chromium 系で PDF 化（ヘッダ・フッタなし）
"<browser>" --headless=new --disable-gpu --no-pdf-header-footer --print-to-pdf=dist/draft.pdf .context/<task>/draft.html
```

- `style.css` のフォントは Marp と同じ条件にする（静的 TrueType を `@font-face` で読み込み、fallback を並べない）。Noto CJK は Type 3 になるので PDF 用には使わない。
- wkhtmltopdf を使う場合は `LANG=C.UTF-8` を付け、`--enable-local-file-access` を指定する。

## 差し込み型（複数顧客へ同じ型）

`build_proposal.py` の型を一般化したもの。

- 共通の固定部はテンプレート 1 つだけに置き、顧客ごとの差し込み部（事実と出典、確認事項、ユースケース）は `content.json` などのデータに分ける。顧客間で固定部がずれる事故を構造で防ぐ。
- 置換後に `{{` が残っていたら失敗させる。
- 警告表示（「社内ドラフト・承認前」など）は差し込みで厳しくすることだけを許し、緩める差し込みを受け付けない。
- 出力は HTML / Markdown / PDF の 3 つ。Markdown 版の Front Matter に正本データとテンプレートの path を書く。

## 検品

描画の目視、日本語フォントの埋め込み、拡大時の鮮明さ（`check_sharpness.py`）、原稿との本文照合、ページ数、対外表現の確認、Google スライドの検査（`check_gslides.py`）は `doc-grill` の `references/preflight-checklist.md` を全項目通す。描画用の `render_pptx.sh` と照合用の `pptx_text_coverage.py` は `doc-grill` の `scripts/` にある。ここには再掲しない。

提案資料で特に見る点: 他の顧客名・内部計画値・社内向けの言い回し・目標値と実績値の混同・出典の無い数値。
