#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright>=1.40", "python-pptx>=1.0"]
# ///
"""HTML / Marp のスライドを、文字がテキストのままの PPTX に組み直す（Google スライド変換の前段）。

usage:
  uv run html_to_native_pptx.py <slides.html | deck.md> -o <out.pptx> [options]

仕組み: Chromium 系ブラウザ（Brave / Chrome / Edge / Chromium）を headless で開き、印刷用の
レイアウトで各スライドを描画して、要素の位置・背景・枠線と、文字の 1 行ごとの位置・書体・色を読み取る。
それを PPTX の図形とテキストボックス（1 行 = 1 個、折り返しなし）に置き直す。資料ごとの CSS や
クラス名には依存しない。スクリーンショットは貼らない。

- 入力が Marp の Markdown（Front Matter に `marp: true`）のときは `marp --html` で HTML にしてから読む。
  theme は --theme、無ければ同じフォルダの theme.css を使う。
- スライドは「ほかの section に含まれない section」。違う資料は --slide-selector で指定する。
- 用紙は CSS の @page（size と margin）から決める。@page が無ければ section の大きさを使う。
- 書体: Google スライドに無い書体（ヒラギノなど）は --fallback-font（既定 BIZ UDPGothic）に置き換えて
  から位置を測る。その書体をブラウザが使えないときは失敗する（--font-dir に .ttf を置いたフォルダを
  渡すと読み込む）。黙って別の書体で測ることはしない。
- 文字にできないもの: インライン SVG・canvas・SVG 画像は 4 倍で撮った PNG になる（警告を出す）。
  撮るときは、その図に重なっているほかの要素（文字・図形）と下の地色を写さない（地は透明になる）。
  重なりと地色は別の要素として入る。
  CSS のグラデーションは最初の色のベタ塗りになる。counters() を使う擬似要素の文字は入らない。
  影・変形（transform）・重なり順（z-index）は再現しない。表は表ではなく図形と文字になる。

出力: PPTX と、<out>.report.json（スライドごとの文字数と警告）。
exit code: 0 = 作成（警告は標準出力と report に出る）/ 1 = 文字数が HTML と合わないスライドがある / 2 = 失敗
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

T0 = time.time()
GOOGLE_FONTS = [
    "BIZ UDPGothic", "BIZ UDGothic", "BIZ UDPMincho", "BIZ UDMincho", "Noto Sans JP", "Noto Serif JP",
    "M PLUS 1p", "M PLUS Rounded 1c", "Zen Kaku Gothic New", "Zen Maru Gothic", "Zen Old Mincho",
    "Sawarabi Gothic", "Sawarabi Mincho", "Kosugi", "Kosugi Maru", "Shippori Mincho",
    "Arial", "Roboto", "Roboto Mono", "Inter", "Georgia", "Times New Roman", "Courier New", "Verdana",
    "Trebuchet MS", "Lato", "Montserrat", "Open Sans", "Source Sans Pro", "Source Code Pro", "Poppins",
]
BROWSERS = [
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
]
PX = 9525  # EMU per CSS px (96dpi)


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S} +{time.time() - T0:5.1f}s] {msg}", flush=True)


JS_PAGE_INFO = r"""
() => {
  const unit = (v) => {
    const m = /^(-?[\d.]+)(px|in|mm|cm|pt)?$/.exec(v.trim());
    if (!m) return null;
    const k = {px: 1, in: 96, mm: 96 / 25.4, cm: 96 / 2.54, pt: 96 / 72}[m[2] || 'px'];
    return parseFloat(m[1]) * k;
  };
  const named = {a4: [793.7, 1122.5], a3: [1122.5, 1587.4], a5: [559.4, 793.7], letter: [816, 1056], b5: [665.2, 944.9]};
  let page = null;
  const scan = (rules) => {
    for (const r of rules) {
      if (r instanceof CSSPageRule) {
        const size = r.style.getPropertyValue('size').trim().toLowerCase();
        if (!size) continue;
        const toks = size.split(/\s+/);
        let w = null, h = null;
        const nums = toks.map(unit).filter((x) => x !== null);
        const nm = toks.find((t) => named[t]);
        if (nums.length >= 2) { w = nums[0]; h = nums[1]; }
        else if (nums.length === 1) { w = h = nums[0]; }
        else if (nm) { [w, h] = named[nm]; }
        if (w === null) continue;
        if (toks.includes('landscape') && w < h) [w, h] = [h, w];
        if (toks.includes('portrait') && w > h) [w, h] = [h, w];
        const mg = ['margin-top', 'margin-right', 'margin-bottom', 'margin-left'].map((p) => unit(r.style.getPropertyValue(p) || '0') || 0);
        page = {w, h, mt: mg[0], mr: mg[1], mb: mg[2], ml: mg[3]};
      } else if (r.cssRules && (!(r instanceof CSSMediaRule) || /print|all/.test(r.conditionText) || window.matchMedia(r.conditionText).matches)) {
        scan(r.cssRules);
      }
    }
  };
  for (const ss of document.styleSheets) { try { scan(ss.cssRules); } catch (e) { /* cross-origin */ } }
  return page;
}
"""

JS_EXTRACT = r"""
async (opt) => {
  const warn = {};
  const W = (k) => { warn[k] = (warn[k] || 0) + 1; };
  await Promise.all([...document.fonts].map((f) => f.load().catch(() => null)));
  await document.fonts.ready;

  // ---- slides
  let slides;
  if (opt.selector) slides = [...document.querySelectorAll(opt.selector)];
  else slides = [...document.querySelectorAll('section')].filter((s) => !s.parentElement.closest('section') && !s.hasAttribute('data-marpit-advanced-background'));
  slides = slides.filter((s) => getComputedStyle(s).display !== 'none' && s.getBoundingClientRect().width > 0);
  if (!slides.length) return {error: 'スライドが見つからない（--slide-selector で指定する）'};

  // ---- fonts
  const probe = document.createElement('span');
  probe.textContent = 'mmmmmmmmmwwwwwあいう永国0123';
  probe.style.cssText = 'position:absolute;left:-9999px;top:0;font-size:64px;white-space:nowrap;visibility:hidden';
  document.body.appendChild(probe);
  const wOf = (ff) => { probe.style.fontFamily = ff; return probe.getBoundingClientRect().width; };
  const base = {monospace: wOf('monospace'), serif: wOf('serif')};
  const avail = {};
  const available = (f) => {
    if (!(f in avail)) avail[f] = wOf(`"${f}", monospace`) !== base.monospace || wOf(`"${f}", serif`) !== base.serif;
    return avail[f];
  };
  const generic = new Set(['serif', 'sans-serif', 'monospace', 'system-ui', 'cursive', 'fantasy', 'ui-sans-serif', 'ui-serif', 'ui-monospace', '-apple-system', 'blinkmacsystemfont', 'emoji', 'math']);
  const usedCache = {};
  const usedFamily = (stack) => {
    if (stack in usedCache) return usedCache[stack];
    let out = null;
    for (const raw of stack.split(',')) {
      const f = raw.trim().replace(/^["']|["']$/g, '');
      if (!f || generic.has(f.toLowerCase())) continue;
      if (available(f)) { out = f; break; }
    }
    return (usedCache[stack] = out);
  };
  const allowed = new Set(opt.allowFonts.map((f) => f.toLowerCase()));
  const replaced = {};
  const fixFonts = (root) => {
    for (const el of [root, ...root.querySelectorAll('*')]) {
      if (el.closest('svg') && el.tagName.toLowerCase() !== 'section' && !el.closest('foreignObject')) continue;
      const u = usedFamily(getComputedStyle(el).fontFamily);
      if (opt.forceFont || !u || !allowed.has(u.toLowerCase())) {
        if (u !== opt.fallbackFont) {
          replaced[u || '(総称)'] = (replaced[u || '(総称)'] || 0) + 1;
          el.style.setProperty('font-family', `"${opt.fallbackFont}"`, 'important');
        }
      }
    }
  };
  const needFallback = () => slides.some((s) => [s, ...s.querySelectorAll('*')].some((el) => {
    const u = usedFamily(getComputedStyle(el).fontFamily);
    return opt.forceFont || !u || !allowed.has(u.toLowerCase());
  }));
  if (needFallback() && !available(opt.fallbackFont)) {
    probe.remove();
    return {error: `置き換え先の書体 "${opt.fallbackFont}" をブラウザが使えない。--font-dir に .ttf のあるフォルダを渡すか、書体を入れる`};
  }
  slides.forEach(fixFonts);

  // ---- pseudo elements -> real spans
  const st = document.createElement('style');
  st.textContent = '[data-np-b]::before{content:none!important}[data-np-a]::after{content:none!important}';
  document.head.appendChild(st);
  const pending = [];
  const counterMaps = {};
  const counterValue = (name, el) => {
    if (!(name in counterMaps)) {
      const m = new Map();
      let v = 0;
      const has = (str, re) => { const x = re.exec(str || ''); return x ? (x[1] !== undefined ? parseInt(x[1], 10) : null) : undefined; };
      const esc = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      const re = new RegExp('(?:^|\\s)' + esc + '(?:\\s+(-?\\d+))?(?=\\s|$)');
      for (const e of document.querySelectorAll('*')) {
        const cs = getComputedStyle(e);
        const rs = has(cs.counterReset, re);
        if (rs !== undefined) v = rs === null ? 0 : rs;
        const st = has(cs.counterSet, re);
        if (st !== undefined) v = st === null ? 0 : st;
        const inc = has(cs.counterIncrement, re);
        if (inc !== undefined) v += inc === null ? 1 : inc;
        m.set(e, v);
      }
      counterMaps[name] = m;
    }
    return counterMaps[name].get(el) ?? 0;
  };
  for (const s of slides) {
    for (const el of [s, ...s.querySelectorAll('*')]) {
      if (el.namespaceURI !== 'http://www.w3.org/1999/xhtml') continue;
      for (const ps of ['::before', '::after']) {
        const cs = getComputedStyle(el, ps);
        const c = cs.content;
        if (!c || c === 'none' || c === 'normal') continue;
        if (cs.display === 'none') continue;
        let text = '';
        if (/counters\(/.test(c)) W('counters() を使う擬似要素の文字は入らない');
        for (const m of c.matchAll(/"((?:[^"\\]|\\.)*)"|counter\(\s*([^,)\s]+)\s*(?:,\s*([^)\s]+)\s*)?\)/g)) {
          if (m[2] !== undefined) {
            const v = counterValue(m[2], el);
            if (m[3] && !/^decimal/.test(m[3])) W('counter() の番号の種類は数字に置き換え');
            text += m[3] === 'decimal-leading-zero' ? String(v).padStart(2, '0') : String(v);
          } else text += m[1].replace(/\\([0-9a-fA-F]{1,6}) ?/g, (_, h) => String.fromCodePoint(parseInt(h, 16))).replace(/\\(.)/g, '$1');
        }
        const props = {};
        for (const p of cs) props[p] = cs.getPropertyValue(p);
        pending.push({el, ps, text, props});
      }
    }
  }
  for (const {el, ps, text, props} of pending) {
    const sp = document.createElement('span');
    sp.textContent = text;
    for (const p in props) { if (p !== 'content') sp.style.setProperty(p, props[p]); }
    sp.setAttribute('data-np-pseudo', '1');
    if (ps === '::before') { el.setAttribute('data-np-b', '1'); el.prepend(sp); }
    else { el.setAttribute('data-np-a', '1'); el.append(sp); }
  }
  if (pending.length) slides.forEach(fixFonts);
  await document.fonts.ready;
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));

  // ---- helpers
  const parseColor = (s) => {
    const m = /rgba?\(([^)]+)\)/.exec(s || '');
    if (!m) return {r: 0, g: 0, b: 0, a: 0};
    const p = m[1].split(/[,\s/]+/).filter(Boolean).map(parseFloat);
    return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1};
  };
  const blend = (c, under, a) => ({r: c.r * a + under.r * (1 - a), g: c.g * a + under.g * (1 - a), b: c.b * a + under.b * (1 - a)});
  const hex = (c) => [c.r, c.g, c.b].map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('');
  const isWs = (ch) => /^\s$/.test(ch) && ch !== '　';
  const blockOf = (el) => {
    let e = el;
    while (e && e.nodeType === 1) {
      const d = getComputedStyle(e).display;
      if (d !== 'inline' && d !== 'contents') return e;
      e = e.parentElement;
    }
    return el;
  };
  let picId = 0;

  const result = [];
  const bodyBg = parseColor(getComputedStyle(document.body).backgroundColor);
  const htmlBg = parseColor(getComputedStyle(document.documentElement).backgroundColor);
  const white = {r: 255, g: 255, b: 255};
  const pageUnder = blend(bodyBg, blend(htmlBg, white, htmlBg.a), bodyBg.a);

  for (const S of slides) {
    const sr = S.getBoundingClientRect();
    const k = S.offsetWidth ? sr.width / S.offsetWidth : 1;
    const ox = opt.page ? sr.left - opt.page.ml * k : sr.left;
    const oy = opt.page ? sr.top - opt.page.mt * k : sr.top;
    const X = (v) => (v - ox) / k, Y = (v) => (v - oy) / k, L = (v) => v / k;
    const items = [];
    const frags = [];
    const markers = [];

    const textNode = (node, pel, pcs, under, op) => {
      if (pcs.visibility !== 'visible') return;
      const data = node.data;
      if (!data.trim() && !/　/.test(data)) { if (!/pre/.test(pcs.whiteSpace)) { /* spaces between inline runs are measured below */ } }
      const col = parseColor(pcs.color);
      const size = parseFloat(pcs.fontSize);
      const deco = pcs.textDecorationLine || '';
      const style = {
        size, bold: parseInt(pcs.fontWeight, 10) >= 600, italic: pcs.fontStyle === 'italic' || pcs.fontStyle.startsWith('oblique'),
        color: hex(blend(col, under, col.a * op)), family: usedFamily(pcs.fontFamily) || opt.fallbackFont,
        underline: deco.includes('underline'), strike: deco.includes('line-through'),
        ls: pcs.letterSpacing === 'normal' ? 0 : parseFloat(pcs.letterSpacing) || 0,
      };
      const tt = pcs.textTransform;
      const block = blockOf(pel);
      const range = document.createRange();
      let cur = null, i = 0;
      for (const ch of data) {
        const start = i; i += ch.length;
        range.setStart(node, start); range.setEnd(node, i);
        const rs = range.getClientRects();
        if (!rs.length) continue;
        const rc = rs[0];
        if (rc.width === 0 && rc.height === 0) continue;
        if (isWs(ch) && rc.width === 0) continue;
        let out = isWs(ch) ? ' ' : ch;
        if (tt === 'uppercase') out = out.toUpperCase(); else if (tt === 'lowercase') out = out.toLowerCase();
        if (cur && Math.abs(rc.top - cur.top) < 1.5 && rc.left >= cur.right - 2) {
          cur.chars.push({ch: out, l: rc.left, r: rc.right}); cur.right = rc.right;
        } else {
          cur = {t: 'frag', block, pel, style, top: rc.top, bottom: rc.bottom, right: rc.right, chars: [{ch: out, l: rc.left, r: rc.right}]};
          frags.push(cur); items.push(cur);
          for (const m of markers) {
            if (!m.done && m.el.contains(node)) {
              m.done = true;
              const mw = m.size * (m.text.length > 1 ? 0.62 * m.text.length : 1) ;
              items.push({t: 'text', marker: true, x: X(rc.left - mw - m.size * 0.35), y: Y(rc.top), w: L(mw + m.size * 0.3), h: L(rc.bottom - rc.top),
                          runs: [{text: m.text, size: m.size, bold: false, italic: false, color: m.color, family: style.family, underline: false, strike: false, ls: 0}]});
            }
          }
        }
      }
    };

    const visit = (el, under, op) => {
      const cs = getComputedStyle(el);
      if (cs.display === 'none') return;
      const op2 = op * parseFloat(cs.opacity || '1');
      if (op2 < 0.02) return;
      const tag = el.tagName.toLowerCase();
      const r = el.getBoundingClientRect();
      const vis = cs.visibility === 'visible' && r.width > 0 && r.height > 0;
      const box = {x: X(r.left), y: Y(r.top), w: L(r.width), h: L(r.height)};
      if (['svg', 'canvas', 'img', 'video', 'picture', 'iframe', 'object'].includes(tag)) {
        if (!vis) return;
        if (tag === 'img') {
          const src = el.currentSrc || el.src || '';
          if (/\.svg(\?|#|$)/i.test(src) || src.startsWith('data:image/svg')) { el.setAttribute('data-np-pic', ++picId); items.push({t: 'shot', id: picId, kind: 'SVG 画像', ...box}); }
          else { el.setAttribute('data-np-pic', ++picId); items.push({t: 'img', id: picId, src, ...box}); }
        } else if (tag === 'svg' || tag === 'canvas') {
          el.setAttribute('data-np-pic', ++picId); items.push({t: 'shot', id: picId, kind: tag === 'svg' ? 'インライン SVG' : 'canvas', ...box});
        } else W(`<${tag}> は入らない`);
        return;
      }
      if (cs.transform && cs.transform !== 'none' && !/^matrix\(1, 0, 0, 1, /.test(cs.transform)) W('transform（回転・拡大）は見た目の位置だけ反映');
      let u = under;
      if (vis) {
        const bg = parseColor(cs.backgroundColor);
        const bi = cs.backgroundImage || 'none';
        let fill = null;
        if (bg.a > 0) fill = blend(bg, under, bg.a * op2);
        if (bi.includes('gradient')) {
          const g = parseColor(bi);
          if (g.a > 0) { fill = blend(g, fill || under, g.a * op2); W('グラデーションは最初の色のベタ塗り'); }
        } else if (bi.startsWith('url(')) {
          const m = /url\("?([^")]+)"?\)/.exec(bi);
          if (m && !/\.svg(\?|#|$)/i.test(m[1]) && !m[1].startsWith('data:image/svg')) { items.push({t: 'img', src: m[1], ...box}); W('背景画像は枠いっぱいに引き伸ばして配置'); }
          else W('SVG の背景画像は入らない');
        }
        const rad = (v) => { const m = /^([\d.]+)(px|%)/.exec(v); return m ? (m[2] === '%' ? Math.min(r.width, r.height) * parseFloat(m[1]) / 100 : parseFloat(m[1])) : 0; };
        const radius = L(Math.max(rad(cs.borderTopLeftRadius), rad(cs.borderBottomRightRadius)));
        const sides = ['Top', 'Right', 'Bottom', 'Left'].map((sd) => {
          const w = parseFloat(cs[`border${sd}Width`]) || 0, stl = cs[`border${sd}Style`], c = parseColor(cs[`border${sd}Color`]);
          return (w > 0 && stl !== 'none' && stl !== 'hidden' && c.a > 0) ? {w, style: stl, color: hex(blend(c, fill || under, c.a * op2))} : null;
        });
        const uniform = sides.every((s) => s && s.w === sides[0].w && s.color === sides[0].color && s.style === sides[0].style);
        if (fill || uniform) {
          items.push({t: 'rect', ...box, fill: fill ? hex(fill) : null, radius,
                      line: uniform ? {w: L(sides[0].w), color: sides[0].color, dash: /dash|dot/.test(sides[0].style)} : null});
        }
        if (!uniform) {
          const [t, rt, b, l] = sides;
          if (t) items.push({t: 'rect', x: box.x, y: box.y, w: box.w, h: L(t.w), fill: t.color, radius: 0, line: null});
          if (b) items.push({t: 'rect', x: box.x, y: box.y + box.h - L(b.w), w: box.w, h: L(b.w), fill: b.color, radius: 0, line: null});
          if (l) items.push({t: 'rect', x: box.x, y: box.y, w: L(l.w), h: box.h, fill: l.color, radius: 0, line: null});
          if (rt) items.push({t: 'rect', x: box.x + box.w - L(rt.w), y: box.y, w: L(rt.w), h: box.h, fill: rt.color, radius: 0, line: null});
        }
        if (fill) u = fill;
      }
      if (cs.display === 'list-item' && cs.listStyleType !== 'none') {
        const ms = getComputedStyle(el, '::marker');
        const mc = parseColor(ms.color || cs.color);
        const type = cs.listStyleType;
        let text = '•';
        if (/decimal|alpha|roman|cjk|hiragana|katakana/.test(type)) {
          const p = el.parentElement;
          const sibs = [...p.children].filter((c) => c.tagName === 'LI');
          const n = (p.start || 1) + sibs.indexOf(el);
          text = type === 'decimal-leading-zero' ? String(n).padStart(2, '0') + '.' : n + '.';
          if (!/^decimal/.test(type)) W('番号付きリストの記号は数字に置き換え');
        } else if (type === 'circle') text = '◦'; else if (type === 'square') text = '▪';
        markers.push({el, text, size: parseFloat(ms.fontSize || cs.fontSize), color: hex(blend(mc, u, mc.a * op2)), done: false});
      }
      for (const ch of el.childNodes) {
        if (ch.nodeType === 3) textNode(ch, el, cs, u, op2);
        else if (ch.nodeType === 1) visit(ch, u, op2);
      }
    };
    visit(S, pageUnder, 1);

    // ---- frags -> lines
    const lines = [];
    for (const f of frags) {
      let ln = null;
      for (let j = lines.length - 1; j >= 0 && j >= lines.length - 40; j--) {
        const c = lines[j];
        if (c.block !== f.block) continue;
        const ov = Math.min(c.bottom, f.bottom) - Math.max(c.top, f.top);
        if (ov > 0.6 * Math.min(c.bottom - c.top, f.bottom - f.top)) { ln = c; break; }
      }
      if (!ln) { ln = {block: f.block, top: f.top, bottom: f.bottom, frags: [], anchor: f}; lines.push(ln); }
      ln.frags.push(f); ln.top = Math.min(ln.top, f.top); ln.bottom = Math.max(ln.bottom, f.bottom);
    }
    const anchorOut = new Map();
    for (const ln of lines) {
      const chars = [];
      for (const f of ln.frags) for (const c of f.chars) chars.push({...c, style: f.style});
      chars.sort((a, b) => a.l - b.l);
      const segs = [];
      let seg = [];
      for (const c of chars) {
        if (seg.length && c.l - seg[seg.length - 1].r > 0.6 * c.style.size) { segs.push(seg); seg = []; }
        seg.push(c);
      }
      if (seg.length) segs.push(seg);
      const outs = [];
      for (let sg of segs) {
        while (sg.length && sg[0].ch === ' ') sg = sg.slice(1);
        while (sg.length && sg[sg.length - 1].ch === ' ') sg = sg.slice(0, -1);
        if (!sg.length) continue;
        const runs = [];
        for (const c of sg) {
          const last = runs[runs.length - 1];
          if (last && last._s === c.style) last.text += c.ch; else runs.push({_s: c.style, text: c.ch, ...c.style});
        }
        runs.forEach((r) => delete r._s);
        outs.push({t: 'text', x: X(sg[0].l), y: Y(ln.top), w: L(sg[sg.length - 1].r - sg[0].l), h: L(ln.bottom - ln.top), runs});
      }
      anchorOut.set(ln.anchor, outs);
    }
    const out = [];
    for (const it of items) {
      if (it.t === 'frag') { if (anchorOut.has(it)) out.push(...anchorOut.get(it)); }
      else out.push(it);
    }
    const domChars = (S.innerText || '').replace(/\s+/g, '').length;
    result.push({w: opt.page ? opt.page.w : L(sr.width), h: opt.page ? opt.page.h : L(sr.height),
                 contentH: L(sr.height), bg: hex(pageUnder), domChars, items: out});
  }
  probe.remove();
  return {slides: result, warn, replaced};
}
"""


def find_browser(arg: str | None) -> str:
    cands = [arg] if arg else BROWSERS + [shutil.which(n) or "" for n in ("chromium", "google-chrome", "brave-browser", "microsoft-edge")]
    for c in cands:
        if c and Path(c).is_file():
            return c
    raise RuntimeError("Chromium 系ブラウザが見つからない（--browser に実行ファイルを指定する）")


def marp_to_html(md: Path, theme: str | None, out_dir: Path, marp_cmd: str) -> Path:
    import shlex

    base_cmd = shlex.split(marp_cmd)
    if not (shutil.which(base_cmd[0]) or Path(base_cmd[0]).is_file()):
        raise RuntimeError(f"{base_cmd[0]} が無い（Marp CLI を入れるか、--marp-cmd で指定するか、HTML を入力にする）")
    th = Path(theme) if theme else md.parent / "theme.css"
    html = out_dir / f"{md.stem}.marp.html"
    cmd = [*base_cmd, str(md), "--html", "--allow-local-files", "--no-stdin", "-o", str(html)]
    if th.is_file():
        cmd += ["--theme", str(th)]
    log(f"marp: {md.name} -> {html.name} theme={'あり' if th.is_file() else 'なし'}")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    if r.returncode != 0 or not html.is_file():
        err = [ln for ln in (r.stderr + r.stdout).splitlines() if re.search(r"Error|error|ERR", ln)]
        raise RuntimeError("marp が失敗（--marp-cmd で別の marp を指定できる）: " + (err[0] if err else (r.stderr.strip() or r.stdout.strip())[-200:])[:300])
    s = html.read_text(encoding="utf-8")
    base = f'<base href="{md.parent.resolve().as_uri()}/">'
    s = s.replace("<head>", "<head>" + base, 1) if "<head>" in s else base + s
    html.write_text(s, encoding="utf-8")
    return html


def font_face_css(font_dir: str | None) -> str:
    if not font_dir:
        return ""
    css = []
    for f in sorted(Path(font_dir).glob("*.[to]tf")):
        stem = f.stem
        m = re.match(r"(.+?)[-_ ]?(Regular|Bold|Medium|Light)?$", stem)
        fam_raw, weight = m.group(1), (m.group(2) or "Regular")
        fam = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", fam_raw)  # BIZUDPGothic -> BIZUDPGothic (handled below)
        fam = {"BIZUDPGothic": "BIZ UDPGothic", "BIZUDGothic": "BIZ UDGothic", "BIZUDPMincho": "BIZ UDPMincho",
               "BIZUDMincho": "BIZ UDMincho", "NotoSansJP": "Noto Sans JP", "NotoSerifJP": "Noto Serif JP"}.get(fam_raw, fam)
        w = {"Regular": 400, "Bold": 700, "Medium": 500, "Light": 300}[weight]
        css.append(f'@font-face{{font-family:"{fam}";font-weight:{w};src:url("{f.resolve().as_uri()}")}}')
    return "".join(css)


JS_SHOT_ISOLATE = r"""
(id) => {
  // 図を画像にする間だけ、図とその子孫のほかを見えなくし、ページの地色も透明にする。
  // 図に重なる文字・図形と、図の下の地色は、別の要素として PPTX に入る。画像に写し込むと、
  // 文字は二重になり、地色は図の下にある別の図を隠す。
  const el = document.querySelector(`[data-np-pic="${id}"]`);
  if (!el) return 0;
  let root = el;
  while (root.parentElement && root.parentElement !== document.body) root = root.parentElement;
  const saved = [];
  const set = (x, prop, val) => {
    saved.push([x, prop, x.style.getPropertyValue(prop), x.style.getPropertyPriority(prop)]);
    x.style.setProperty(prop, val, 'important');
  };
  const targets = [root, ...root.querySelectorAll('*')].filter(x => x !== el && !el.contains(x)
    && getComputedStyle(x).visibility !== 'hidden');
  const elVisible = getComputedStyle(el).visibility !== 'hidden';
  for (const x of targets) set(x, 'visibility', 'hidden');
  if (elVisible) set(el, 'visibility', 'visible');
  for (const x of [document.documentElement, document.body]) set(x, 'background', 'transparent');
  window.__npShotSaved = saved;
  return targets.length;
}
"""

JS_SHOT_RESTORE = r"""
() => {
  for (const [x, prop, v, pr] of (window.__npShotSaved || []).reverse()) {
    if (v) x.style.setProperty(prop, v, pr); else x.style.removeProperty(prop);
  }
  window.__npShotSaved = [];
}
"""


def shot_png(page, pic_id) -> bytes:
    """図だけを 4 倍の PNG に撮る。重なっているほかの要素（文字・図形）と下の地色は写さない。"""
    page.evaluate(JS_SHOT_ISOLATE, str(pic_id))
    try:
        return page.locator(f'[data-np-pic="{pic_id}"]').screenshot(type="png", omit_background=True)
    finally:
        page.evaluate(JS_SHOT_RESTORE)


def build(data: dict, page, out: Path, base_dir: Path) -> tuple[list[dict], list[str]]:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.dml import MSO_LINE
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Emu, Pt

    slides = data["slides"]
    W = max(s["w"] for s in slides)
    H = max(s["h"] for s in slides)
    warns: list[str] = []
    if len({(round(s["w"]), round(s["h"])) for s in slides}) > 1:
        warns.append("スライドの大きさがそろっていない（最大の大きさに合わせた）")
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(int(W * PX)), Emu(int(H * PX))
    blank = prs.slide_layouts[6]
    E = lambda v: Emu(int(round(v * PX)))  # noqa: E731
    rows = []
    for n, s in enumerate(slides, 1):
        sl = prs.slides.add_slide(blank)
        fill = sl.background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor.from_string(s["bg"].upper())
        chars = shots = imgs = 0
        for it in s["items"]:
            if it["w"] <= 0 or it["h"] <= 0:
                continue
            if it["t"] == "rect":
                r = it["radius"]
                if r >= min(it["w"], it["h"]) / 2 - 0.5 and abs(it["w"] - it["h"]) < 1:
                    shp = sl.shapes.add_shape(MSO_SHAPE.OVAL, E(it["x"]), E(it["y"]), E(it["w"]), E(it["h"]))
                elif r > 0.5:
                    shp = sl.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, E(it["x"]), E(it["y"]), E(it["w"]), E(it["h"]))
                    shp.adjustments[0] = min(0.5, r / min(it["w"], it["h"]))
                else:
                    shp = sl.shapes.add_shape(MSO_SHAPE.RECTANGLE, E(it["x"]), E(it["y"]), E(it["w"]), E(it["h"]))
                shp.shadow.inherit = False
                if it["fill"]:
                    shp.fill.solid()
                    shp.fill.fore_color.rgb = RGBColor.from_string(it["fill"].upper())
                else:
                    shp.fill.background()
                if it["line"]:
                    shp.line.color.rgb = RGBColor.from_string(it["line"]["color"].upper())
                    shp.line.width = E(max(it["line"]["w"], 0.5))
                    if it["line"]["dash"]:
                        shp.line.dash_style = MSO_LINE.DASH
                else:
                    shp.line.fill.background()
            elif it["t"] == "text":
                tb = sl.shapes.add_textbox(E(it["x"]), E(it["y"]), E(it["w"] * 1.08 + 6), E(it["h"]))
                tf = tb.text_frame
                tf.word_wrap = False
                tf.auto_size = MSO_AUTO_SIZE.NONE
                tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                p = tf.paragraphs[0]
                p.alignment = PP_ALIGN.LEFT
                for run in it["runs"]:
                    r_ = p.add_run()
                    r_.text = run["text"]
                    f = r_.font
                    f.size = Pt(round(run["size"] * 0.75, 2))
                    f.bold, f.italic = run["bold"], run["italic"]
                    if run["underline"]:
                        f.underline = True
                    f.color.rgb = RGBColor.from_string(run["color"].upper())
                    f.name = run["family"]
                    rpr = r_._r.get_or_add_rPr()
                    ea = OxmlElement("a:ea")
                    ea.set("typeface", run["family"])
                    rpr.find(qn("a:latin")).addnext(ea)
                    if run["strike"]:
                        rpr.set("strike", "sngStrike")
                    if run["ls"]:
                        rpr.set("spc", str(int(round(run["ls"] * 75))))
                    if not it.get("marker"):
                        chars += len(re.sub(r"\s+", "", run["text"]))
            elif it["t"] == "img":
                src = it["src"]
                try:
                    if src.startswith("data:"):
                        blob = io.BytesIO(base64.b64decode(src.split(",", 1)[1]))
                    elif src.startswith("file:"):
                        blob = unquote(urlparse(src).path)
                    elif re.match(r"https?:", src):
                        raise ValueError("外部 URL の画像は取り込まない")
                    else:
                        blob = str((base_dir / unquote(src)).resolve())
                    sl.shapes.add_picture(blob, E(it["x"]), E(it["y"]), E(it["w"]), E(it["h"]))
                    imgs += 1
                except Exception as e:  # noqa: BLE001
                    if it.get("id") and "unsupported image format" in str(e):
                        png = shot_png(page, it["id"])
                        sl.shapes.add_picture(io.BytesIO(png), E(it["x"]), E(it["y"]), E(it["w"]), E(it["h"]))
                        shots += 1
                        warns.append(f"slide {n}: PPTX に入らない形式の画像（{Path(src).suffix or '不明'}）を 4 倍の PNG に撮り直した")
                    else:
                        warns.append(f"slide {n}: 画像を入れられなかった（{str(e)[:80]}）")
            elif it["t"] == "shot":
                png = shot_png(page, it["id"])
                sl.shapes.add_picture(io.BytesIO(png), E(it["x"]), E(it["y"]), E(it["w"]), E(it["h"]))
                shots += 1
                warns.append(f"slide {n}: {it['kind']}を画像にした（文字を含むなら図形と文字で組み直す）")
        limit = s["h"] - ((page_margins["mt"] + page_margins["mb"]) if page_margins else 0)
        if s["contentH"] > limit + 2:
            warns.append(f"slide {n}: 内容が用紙に収まっていない（高さ {s['contentH']:.0f}px / 用紙 {limit:.0f}px）")
        rows.append({"slide": n, "chars": chars, "dom_chars": s["domChars"], "images": imgs, "rasterized": shots})
        log(f"slide {n}/{len(slides)}: chars={chars} dom={s['domChars']} items={len(s['items'])} images={imgs} rasterized={shots}")
    prs.save(str(out))
    return rows, warns


page_margins: dict | None = None


def main() -> int:
    global page_margins
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="スライドの HTML、または Marp の Markdown")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--theme", help="Marp の theme.css（既定: 入力と同じフォルダの theme.css）")
    ap.add_argument("--marp-cmd", default="marp", help="Marp CLI の呼び方（例: \"npx @marp-team/marp-cli\"）")
    ap.add_argument("--slide-selector", help="スライドの CSS セレクタ（既定: ほかの section に含まれない section）")
    ap.add_argument("--media", choices=["print", "screen"], default="print")
    ap.add_argument("--viewport", help="@page が無いときの表示幅x高さ（既定 1280x720）", default="1280x720")
    ap.add_argument("--fallback-font", default="BIZ UDPGothic", help="Google スライドに無い書体の置き換え先")
    ap.add_argument("--force-font", action="store_true", help="すべての文字を --fallback-font にする")
    ap.add_argument("--allow-font", action="append", default=[], help="そのまま使う書体を追加（Google スライドにあるもの）")
    ap.add_argument("--font-dir", help="置き換え先の書体の .ttf があるフォルダ")
    ap.add_argument("--browser", help="Chromium 系ブラウザの実行ファイル")
    a = ap.parse_args()

    src = Path(a.source).resolve()
    out = Path(a.out).resolve()
    if not src.is_file():
        print(f"入力が無い: {src}", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        html = src
        if src.suffix.lower() == ".md":
            html = marp_to_html(src, a.theme, out.parent, a.marp_cmd)
        exe = find_browser(a.browser)
        log(f"start source={src.name} browser={Path(exe).name} media={a.media}")
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            br = pw.chromium.launch(executable_path=exe, headless=True)
            vw, vh = (int(x) for x in a.viewport.lower().split("x"))
            ctx = br.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=4)
            page = ctx.new_page()
            page.goto(html.as_uri(), wait_until="load", timeout=120000)
            page.emulate_media(media=a.media)
            css = font_face_css(a.font_dir)
            if css:
                page.add_style_tag(content=css)
            pg = page.evaluate(JS_PAGE_INFO) if a.media == "print" else None
            if pg:
                page_margins = pg
                page.set_viewport_size({"width": max(200, round(pg["w"] - pg["ml"] - pg["mr"])),
                                        "height": max(200, round(pg["h"] - pg["mt"] - pg["mb"]))})
                log(f"page: {pg['w']:.0f}x{pg['h']:.0f}px margin={pg['mt']:.0f}/{pg['mr']:.0f}/{pg['mb']:.0f}/{pg['ml']:.0f}")
            else:
                log(f"page: @page なし。section の大きさを使う（表示幅 {vw}px）")
            page.wait_for_timeout(300)
            data = page.evaluate(JS_EXTRACT, {"selector": a.slide_selector, "page": pg, "fallbackFont": a.fallback_font,
                                              "forceFont": a.force_font, "allowFonts": GOOGLE_FONTS + a.allow_font})
            if data.get("error"):
                raise RuntimeError(data["error"])
            if data["replaced"]:
                log("書体の置き換え → " + a.fallback_font + ": " + ", ".join(f"{k}（{v} 要素）" for k, v in data["replaced"].items()))
            rows, warns = build(data, page, out, html.parent)
            br.close()
    except Exception as e:  # noqa: BLE001
        log(f"failed: {e}")
        return 2

    warns = [f"{k}（{v} か所）" for k, v in data["warn"].items()] + warns
    mismatch = [r for r in rows if r["chars"] != r["dom_chars"]]
    for r in mismatch:
        warns.append(f"slide {r['slide']}: 文字数が HTML と違う（PPTX {r['chars']} / HTML {r['dom_chars']}）")
    report = out.with_suffix(".report.json")
    report.write_text(json.dumps({"source": str(src), "out": str(out), "slides": rows, "warnings": warns,
                                  "fonts_replaced": data["replaced"]}, ensure_ascii=False, indent=1), encoding="utf-8")
    for w in warns:
        log("warn: " + w)
    log(f"done slides={len(rows)} chars={sum(r['chars'] for r in rows)} warnings={len(warns)} out={out} report={report.name}")
    return 1 if mismatch else 0


if __name__ == "__main__":
    raise SystemExit(main())
