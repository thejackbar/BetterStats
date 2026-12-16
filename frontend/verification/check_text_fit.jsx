// Browser side of check_text_fit.mjs: renders one BetterPosts layout from the layout-parts fixtures, optionally
// with long real-world names swapped in (STRESS), and audits the text on it. See check_text_fit.mjs.
import React from 'react'
import { createRoot } from 'react-dom/client'
import { flushSync } from 'react-dom'
import { FIXTURES } from './layout_parts/index.jsx'
import { exportNodeToPng, releaseTextBoxes, getEmbeddedFontCss } from '../src/social/exportImage.js'
import { domToPng } from 'modern-screenshot'

// Long names a real club posts: a sponsor-named grade, a sponsor-named opposition, hyphenated surnames, not-out
// scores with balls, bowling figures with overs. Keyed on the prop name, so every layout's data gets the same.
const LONG = {
  grade: ['PNM FLOORS COLTS T20', 'TWENTY20 DIV 1', 'PSWL SOUTH A', 'PSWL SOUTH B', 'SUNDAY 3RD GRADE', 'UNDER 15 DIVISION 2'],
  opp: ['GRANEX TRADE WHITFORDS COLTS', 'FREMANTLE MOSMAN PARK PIRATES', 'PHOENIX CRICKET CLUB', 'SOUTH PERTH CRICKET CLUB'],
  venue: ['JOHN McMILLAN PARK, APPLECROSS', 'RICHARDSON PARK NORTH OVAL'],
  margin: ['BY 1 WICKET', 'BY 4 WICKETS', 'BY 7 WICKETS', 'BY 123 RUNS'],
  name: ['T. FOX-DEAN', 'I. WIJESINGHE', 'K. VERDONK', 'A. MANDOLE', 'C. BLUETT', 'G. CAMARDA'],
  line: ['45* (55)', '3/18 (4.0)', '138 (121)', '2/27 (4.0)', '7/110 (10.0)'],
  short: ['T. FOX-DEAN', 'I. WIJESINGHE', 'R. VAN DER MERWE'],
  last: ['FOX-DEAN', 'WIJESINGHE', 'VAN DER MERWE'],
}
function stress(v, key, i = 0) {
  if (Array.isArray(v)) return v.map((x, k) => stress(x, key, k))
  if (v && typeof v === 'object' && !React.isValidElement(v)) {
    const out = {}
    for (const [k, x] of Object.entries(v)) out[k] = stress(x, k, i)
    return out
  }
  if (typeof v === 'string' && LONG[key] && !/^data:|^#/.test(v)) return LONG[key][i % LONG[key].length]
  return v
}

const host = document.getElementById('root')
const pinchHost = document.getElementById('pinch')
const root = createRoot(host)
window.__ids = Object.keys(FIXTURES)
window.__sizes = (id) => (FIXTURES[id][2] && FIXTURES[id][2].sizes) || null
window.__render = (id, w, h, long) => {
  const [C, props0] = FIXTURES[id]
  const props = long ? { ...props0, ...stress(props0, '') } : props0
  // Palette and functions stay as they were.
  if (long) for (const k of ['palette', 'sponsors', 'club', 'clubMark']) if (props0[k]) props[k] = props0[k]
  host.style.width = w + 'px'; host.style.height = h + 'px'
  flushSync(() => root.render(<C key={`${id}${w}${h}${long}`} width={w} height={h} {...props} />))
}

// What a reader would call broken, measured on the laid-out page:
//   OVERLAP  two runs of text from different elements share pixels
//   WRAP     a figure (runs, wickets, overs, a score) broke over two lines
//   CLIPPED  text cut off by its box with no ellipsis
//   OUTSIDE  text past the edge of the post
// and as INFO, how many runs of text are shortened with an ellipsis.
window.__audit = (which) => {
  const post = which === 'pinch' ? pinchHost.firstElementChild : host.firstElementChild
  const top = post.parentElement
  const P = post.getBoundingClientRect()
  const runs = []
  const visible = (el) => {
    for (let e = el; e && e !== top; e = e.parentElement) {
      const cs = getComputedStyle(e)
      if (cs.visibility === 'hidden' || cs.display === 'none' || Number(cs.opacity) < 0.12) return false
    }
    return true
  }
  const walker = document.createTreeWalker(post, NodeFilter.SHOW_TEXT)
  for (let t = walker.nextNode(); t; t = walker.nextNode()) {
    const text = t.textContent.replace(/\s+/g, ' ').trim()
    if (!text) continue
    const el = t.parentElement
    if (el.closest('svg') || !visible(el)) continue
    // Hollow outline type and a lone big glyph (a star, a quote mark) are drawn to sit behind or under other text.
    const cs0 = getComputedStyle(el)
    const fill = cs0.webkitTextFillColor || cs0.color
    if (/rgba\(.*,\s*0\)$|transparent/.test(fill) || /rgba\(.*,\s*0\)$|transparent/.test(cs0.color)) continue
    // Outline-only type (hollowText.jsx) is painted solid and cut to an outline by a filter: the same role.
    if (el.closest('[data-hollow]')) continue
    if (text.length <= 2 && !/[A-Za-z0-9]/.test(text) && parseFloat(cs0.fontSize) >= 60) continue
    const range = document.createRange(); range.selectNodeContents(t)
    const rects = [...range.getClientRects()].filter((r) => r.width > 1 && r.height > 1)
    if (!rects.length) continue
    // A line box is the union of the rects that share a vertical band.
    const lines = []
    for (const r of rects) {
      const l = lines.find((x) => Math.abs(x.top - r.top) < r.height * 0.5)
      if (l) { l.left = Math.min(l.left, r.left); l.right = Math.max(l.right, r.right); l.bottom = Math.max(l.bottom, r.bottom) } else lines.push({ left: r.left, right: r.right, top: r.top, bottom: r.bottom })
    }
    const raw = lines.map((l) => ({ ...l })) // before any clipping, for the CLIPPED check
    // The text's glyph band, not its line box: a 0.9 line-height row legitimately has touching boxes.
    // Clipped to every box that hides overflow: an ellipsis run measures at its full length.
    for (let e = el; e && e !== post; e = e.parentElement) {
      const c = getComputedStyle(e)
      if (c.overflowX === 'visible' && c.overflowY === 'visible') continue
      const b = e.getBoundingClientRect()
      for (const l of lines) { l.left = Math.max(l.left, b.left); l.right = Math.min(l.right, b.right); l.top = Math.max(l.top, b.top); l.bottom = Math.min(l.bottom, b.bottom) }
    }
    for (let k = lines.length - 1; k >= 0; k--) if (lines[k].right - lines[k].left < 1 || lines[k].bottom - lines[k].top < 1) lines.splice(k, 1)
    if (!lines.length) continue
    const fs = parseFloat(getComputedStyle(el).fontSize)
    const ink = lines.map((l) => { const mid = (l.top + l.bottom) / 2; return { ...l, top: mid - fs * 0.36, bottom: mid + fs * 0.36 } })
    runs.push({ t, el, text, lines: ink, raw, nLines: lines.length, fs })
  }
  const out = []
  // Elements whose job is to sit on top of another run (the hollow copy of a headline over its filled copy).
  // A faint backdrop word (data-fit-backdrop) is meant to have text over it.
  const backdrop = (x) => !!x.el.closest('[data-fit-backdrop]')
  const layered = (a, b) => a.text === b.text || backdrop(a) || backdrop(b)
  const clip = (s) => (s.length > 34 ? s.slice(0, 33) + '…' : s)
  // Where a finding is: the nearest named layer, and with DEBUG_FIT the clipping box itself.
  const where = (e) => {
    const layer = e.closest('[data-layer]')
    const name = layer ? ` in "${layer.getAttribute('data-layer')}"` : ''
    return window.__debugFit ? `${name} <${e.tagName.toLowerCase()} style="${(e.getAttribute('style') || '').slice(0, 220)}">` : name
  }
  for (let i = 0; i < runs.length; i++) {
    for (let j = i + 1; j < runs.length; j++) {
      const a = runs[i], b = runs[j]
      if (a.el === b.el || a.el.contains(b.el) || b.el.contains(a.el) || layered(a, b)) continue
      for (const la of a.lines) for (const lb of b.lines) {
        const w = Math.min(la.right, lb.right) - Math.max(la.left, lb.left)
        const h = Math.min(la.bottom, lb.bottom) - Math.max(la.top, lb.top)
        if (w > 3 && h > Math.min(a.fs, b.fs) * 0.2) out.push(`OVERLAP "${clip(a.text)}" / "${clip(b.text)}" (${Math.round(w)}x${Math.round(h)} at ${Math.round(la.left - P.left)},${Math.round(la.top - P.top)})`)
      }
    }
  }
  const FIGURE = /^[\d*/().,\s\-–]+$|^\d+\/\d+|^\d+\*?\s*\(/
  for (const r of runs) {
    if (r.nLines > 1 && FIGURE.test(r.text)) out.push(`WRAP "${clip(r.text)}" over ${r.nLines} lines`)
    for (const l of r.lines) if (l.right > P.right + 2 || l.left < P.left - 2 || l.bottom > P.bottom + 2 || l.top < P.top - 2) { out.push(`OUTSIDE "${clip(r.text)}"`); break }
  }
  let ellipsis = 0
  const seen = new Set()
  for (const r of runs) {
    for (let e = r.el; e && e !== post; e = e.parentElement) {
      const cs = getComputedStyle(e)
      if (cs.overflow === 'visible' && cs.overflowX === 'visible') continue
      if (seen.has(e)) break
      seen.add(e)
      const over = e.scrollWidth > e.clientWidth + 1
      // Clipped means this text's own lines run past the clipping box. A box whose
      // scroll width is wider only because of decoration placed off its edge (a
      // glow, an icon at right: -130) cuts nothing off the text inside it.
      const box = e.getBoundingClientRect()
      // Rotated, tilted or skewed text (a side label, a stamp, a slanted title) is
      // measured in its own frame: its scroll width against its box, both along the
      // line. Viewport rects of a turned run mix in its height and would read a
      // 12-degree stamp or a skewX(-8deg) headline as cut.
      let turned = false
      for (let x = r.el; x && x !== post && !turned; x = x.parentElement) {
        const m = getComputedStyle(x).transform
        const v = m && m !== 'none' ? m.match(/matrix\(([^)]+)\)/) : null
        if (v) { const [a, b, c, d] = v[1].split(',').map(Number); turned = Math.abs(a - 1) > 0.001 || Math.abs(b) > 0.001 || Math.abs(c) > 0.001 || Math.abs(d - 1) > 0.001 }
      }
      const cut = turned
        ? Math.max(0, e.scrollWidth - e.clientWidth)
        : Math.max(0, ...r.raw.map((l) => Math.max(l.right - box.right, box.left - l.left)))
      if (over && cs.textOverflow === 'ellipsis') ellipsis++
      else if (cut > 1 && e.clientWidth > 0) out.push(`CLIPPED "${clip(r.text)}" (${Math.round(cut)}px cut)${where(e)}`)
      break
    }
  }
  return { problems: [...new Set(out)], ellipsis }
}

// The real PNG export (modern-screenshot, the club fonts inlined), as a data URL: the post is laid out again
// inside an SVG foreignObject, which is where a line that only just fits on screen can break.
window.__export = async (w, h) => {
  const blob = await exportNodeToPng(host.firstElementChild, { width: w, height: h, scale: 1, download: false })
  return await new Promise((r) => { const fr = new FileReader(); fr.onload = () => r(fr.result); fr.readAsDataURL(blob) })
}

// The export as a phone makes it, without a phone: a copy of the post with every box pinned to the width and
// height it measured on screen (what modern-screenshot does to its clone), the shipped release applied unless
// `raw`, and then every run of text drawn 2.5% wider. Audit it with __audit('pinch').
window.__pinch = (raw, grow = 0.025) => {
  const src = host.firstElementChild
  const copy = src.cloneNode(true)
  const a = [src, ...src.querySelectorAll('*')], b = [copy, ...copy.querySelectorAll('*')]
  const css = a.map((e) => { const c = getComputedStyle(e); return { w: c.width, h: c.height, ls: c.letterSpacing, fs: parseFloat(c.fontSize), bs: c.boxSizing } })
  b.forEach((e, i) => { if (e.style && css[i].w !== 'auto') { e.style.width = css[i].w; e.style.height = css[i].h; e.style.boxSizing = css[i].bs } })
  if (!raw) releaseTextBoxes(src, copy)
  b.forEach((e, i) => {
    if (!e.style || ![...e.childNodes].some((n) => n.nodeType === 3 && /\S/.test(n.data))) return
    const ls = css[i].ls === 'normal' ? 0 : parseFloat(css[i].ls)
    e.style.letterSpacing = (ls + css[i].fs * grow) + 'px'
  })
  pinchHost.style.width = host.style.width; pinchHost.style.height = host.style.height
  pinchHost.replaceChildren(copy)
}

// The same export with and without the release, for proving the release changes nothing where the text fits.
window.__exportPair = async (w, h) => {
  const node = host.firstElementChild
  let font
  try { font = { cssText: await getEmbeddedFontCss() } } catch { /* system fonts */ }
  const o = { width: w, height: h, scale: 1, backgroundColor: '#080808', font }
  const raw = await domToPng(node, o)
  const rel = await domToPng(node, { ...o, onCloneNode: (c) => releaseTextBoxes(node, c) })
  return [raw, rel]
}
