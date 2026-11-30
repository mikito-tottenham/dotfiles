#!/usr/bin/env python3
"""Google スライドが「拡大しても掠れない形」になっているかを Slides API で検査する（読み取り専用）。

usage: check_gslides.py <profile> <presentationId> [--pptx 変換元.pptx] [--json-out path]
  <profile> は gws-account のプロファイル名。素の gws は使わない。

不合格（exit 1）になるもの:
- 文字（textRun）が 1 文字も無いスライド（文字ごと画像になっている）
- 背景が画像のスライド（pageBackgroundFill.stretchedPictureFill）
- ページの 80% 以上を覆う画像（--max-image-cover で変更）
- --pptx 指定時: スライド数、またはスライドごとの文字数（空白を除く）が変換元と一致しない

書体と用紙サイズは参考として表示する。枠からのはみ出しや重なりは API では分からないので、
全ページを編集画面で目で見ること（更新直後の /preview は古い描画を返すことがある）。
exit code: 0 = 合格 / 1 = 不合格あり / 2 = 使い方・取得エラー
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import zipfile
from collections import Counter
from xml.etree import ElementTree as ET

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def nchars(s: str) -> int:
    return len(re.sub(r"\s+", "", s))


def fetch(profile: str, pid: str) -> dict:
    r = subprocess.run(
        ["gws-account", profile, "slides", "presentations", "get", "--params", json.dumps({"presentationId": pid})],
        capture_output=True, text=True, timeout=300)
    start = r.stdout.find("{")
    if r.returncode != 0 or start < 0:
        raise RuntimeError((r.stderr.strip() or r.stdout.strip())[-300:])
    return json.loads(r.stdout[start:])


def text_runs(text: dict | None):
    for te in (text or {}).get("textElements", []):
        tr = te.get("textRun")
        if tr:
            yield tr.get("content", ""), tr.get("style", {}).get("fontFamily")


def walk(elements: list[dict]):
    """(kind, payload) を返す: ('text', (content, font)) / ('image', element)"""
    for el in elements or []:
        if "elementGroup" in el:
            yield from walk(el["elementGroup"].get("children", []))
        if "shape" in el:
            for t in text_runs(el["shape"].get("text")):
                yield "text", t
        if "table" in el:
            for row in el["table"].get("tableRows", []):
                for cell in row.get("tableCells", []):
                    for t in text_runs(cell.get("text")):
                        yield "text", t
        if "image" in el:
            yield "image", el


def area(el: dict) -> float:
    size, tf = el.get("size", {}), el.get("transform", {})
    w = size.get("width", {}).get("magnitude", 0) * abs(tf.get("scaleX", 1))
    h = size.get("height", {}).get("magnitude", 0) * abs(tf.get("scaleY", 1))
    return w * h


def pptx_counts(path: str) -> list[int]:
    with zipfile.ZipFile(path) as z:
        rels = {r.get("Id"): r.get("Target")
                for r in ET.fromstring(z.read("ppt/_rels/presentation.xml.rels")).iter(PR + "Relationship")}
        pres = ET.fromstring(z.read("ppt/presentation.xml"))
        out = []
        for sld in pres.iter(P + "sldId"):
            target = rels[sld.get(R + "id")].lstrip("/")
            name = target if target.startswith("ppt/") else "ppt/" + target
            root = ET.fromstring(z.read(name))
            out.append(sum(nchars(t.text or "") for t in root.iter(A + "t")))
        return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("profile")
    ap.add_argument("presentation_id")
    ap.add_argument("--pptx", help="変換元の PPTX（スライドごとの文字数を照合する）")
    ap.add_argument("--max-image-cover", type=float, default=0.8, help="画像がページを覆う割合の上限（既定 0.8）")
    ap.add_argument("--json-out")
    a = ap.parse_args()

    try:
        pres = fetch(a.profile, a.presentation_id)
        src = pptx_counts(a.pptx) if a.pptx else None
    except Exception as e:  # noqa: BLE001
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    ps = pres.get("pageSize", {})
    page_area = ps.get("width", {}).get("magnitude", 0) * ps.get("height", {}).get("magnitude", 0)
    slides = pres.get("slides", [])
    fonts: Counter = Counter()
    fails: list[str] = []
    rows = []
    print(f"title: {pres.get('title')}")
    print(f"page: {ps.get('width', {}).get('magnitude', 0) / 12700:.1f} x {ps.get('height', {}).get('magnitude', 0) / 12700:.1f} pt"
          f" / slides: {len(slides)}")
    if src is not None and len(src) != len(slides):
        fails.append(f"スライド数が変換元と違う（PPTX {len(src)} / Google スライド {len(slides)}）")
    for i, s in enumerate(slides, 1):
        chars, images, cover = 0, 0, 0.0
        for kind, payload in walk(s.get("pageElements", [])):
            if kind == "text":
                n = nchars(payload[0])
                chars += n
                if n:
                    fonts[payload[1] or "(既定)"] += n
            else:
                images += 1
                if page_area:
                    cover = max(cover, area(payload) / page_area)
        bg = "stretchedPictureFill" in s.get("pageProperties", {}).get("pageBackgroundFill", {})
        expect = src[i - 1] if src is not None and i <= len(src) else None
        notes = []
        if chars == 0:
            notes.append("文字が無い")
        if bg:
            notes.append("背景が画像")
        if cover >= a.max_image_cover:
            notes.append(f"画像がページの {cover:.0%} を覆う")
        if expect is not None and expect != chars:
            notes.append(f"文字数が変換元と違う（PPTX {expect}）")
        for n in notes:
            fails.append(f"slide {i}: {n}")
        rows.append({"slide": i, "chars": chars, "pptx_chars": expect, "images": images,
                     "max_image_cover": round(cover, 3), "background_image": bg, "fail": notes})
        print(f"slide {i:>2}: chars={chars}" + (f" pptx={expect}" if expect is not None else "")
              + f" images={images} " + ("NG " + " / ".join(notes) if notes else "OK"))
    print("fonts: " + (", ".join(f"{k}={v}" for k, v in fonts.most_common()) or "なし"))
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump({"presentation_id": a.presentation_id, "title": pres.get("title"), "slides": rows,
                       "fonts": dict(fonts), "fails": fails}, f, ensure_ascii=False, indent=1)
    if fails:
        print(f"[done] NG {len(fails)} 件")
        for x in fails:
            print("  - " + x)
        return 1
    print("[done] OK（はみ出し・重なりは編集画面で全ページを目で見ること）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
