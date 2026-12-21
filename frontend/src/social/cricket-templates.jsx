// Cricket social media templates — ES module port of the Cricket Scorecards 2 design system.
// Every template is designed at 1080×1080 and carries its own design for the
// two taller posts (1080×1350 and 1080×1920) — see postAspect.js. The shapes
// are all 1080 WIDE, so a portrait design is entirely a decision about where
// the extra height goes: which band grows, what type steps up, and what
// restructures rather than stretching.
// Font stack: Anton, Bebas Neue, Archivo Black, Inter, JetBrains Mono (loaded in index.html)

import { useRef, useState, useLayoutEffect, useId } from 'react'
import { useFitGroup } from './fitGroup'
import { aspectOf, pick, share, grow } from './postAspect'
import { LayerRoot } from './postLayers'
import brandBlack from '../assets/bettercricket-black.svg'
import brandWhite from '../assets/bettercricket-white.svg'
import { IS_AFL, PLATFORM_NAME } from '../lib/sport'
import { pc, pt, pcAlpha, inkOn, registerParts, colorPart, textPart, alphaPart, picked as partPicked } from './layoutParts'
import { usePostLook, finishOpacity } from './postLook'
import { clubOfTeamName } from './clubNames'
import { pickHero } from '../lib/playerShots'
import { realComp as realCompOf, tileCode } from './postText'
import { FitLine } from './kit'
import { EDGE, CREDIT_H } from './postTokens'
import { Hollow } from './hollowText'

// The BetterCricket credit mark used in every template's footer — the real
// brand logo (black on a light footer, white on a dark one), no wordmark text.
// Sits where each template already places its credit so it's vertically centred
// in that footer section.
function _isLight(hex) {
  const h = String(hex || '').replace('#', '')
  if (h.length < 6) return false
  const r = parseInt(h.slice(0, 2), 16), g = parseInt(h.slice(2, 4), 16), b = parseInt(h.slice(4, 6), 16)
  return (0.299 * r + 0.587 * g + 0.114 * b) > 150
}
export function CreditMark({ ink = '#ffffff', h = 46, style = {} }) {
  // `ink` is the footer's text colour, which already contrasts the background —
  // so the logo matches it: a light ink (dark post) → white logo, dark ink → black.
  if (IS_AFL) {
    // There is no BetterFootball wordmark file, so the football build draws the
    // name in type at the same height the logo would take, in the footer's ink.
    return (
      <span style={{ display: 'block', fontFamily: "'Barlow Condensed', 'Arial Narrow', sans-serif", fontWeight: 800,
        fontSize: Math.round(h * 0.5), lineHeight: 1, letterSpacing: 0.5, color: ink, opacity: 0.92, whiteSpace: 'nowrap', ...style }}>
        Better<span style={{ fontWeight: 500 }}>Football</span>
      </span>
    )
  }
  return <img src={_isLight(ink) ? brandWhite : brandBlack} alt={PLATFORM_NAME} style={{ height: h, width: 'auto', display: 'block', opacity: 0.92, ...style }} />
}

// ─────────────────────────────────────────────────────────────────────────────
// AUTO-FIT TEXT
// Shrinks the font size until the text fits its container, so long names /
// headlines never clip or wrap unexpectedly. Measures after layout and on every
// content/size change. `max` is the design size, `min` the floor. By default it
// fits on a single line (nowrap); pass `lines` to allow up to N wrapped lines
// and fit by height instead. Works inside the modern-screenshot export because
// the measure runs synchronously via useLayoutEffect before the capture clones
// the DOM (the computed fontSize is inlined on the node).
// ─────────────────────────────────────────────────────────────────────────────
// The widest line of glyphs inside a node: text rects grouped by line, left of
// the first to right of the last. Block children span the whole width, so the
// node's own box (or a Range over it) is no measure of how long the words are.
function widestTextLine(node) {
  const lines = []
  const walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT)
  const r = document.createRange()
  for (let t = walk.nextNode(); t; t = walk.nextNode()) {
    if (!/\S/.test(t.data)) continue
    r.selectNodeContents(t)
    for (const b of r.getClientRects()) {
      if (b.width < 0.5) continue
      const l = lines.find((x) => Math.abs(x.mid - (b.top + b.bottom) / 2) < b.height / 2)
      if (l) { l.left = Math.min(l.left, b.left); l.right = Math.max(l.right, b.right) } else lines.push({ mid: (b.top + b.bottom) / 2, left: b.left, right: b.right })
    }
  }
  // Client rects are drawn size: in the editor the poster sits inside a scaled
  // preview, so bring the width back to the layout's own pixels before comparing
  // it with clientWidth.
  const drawn = node.getBoundingClientRect().width
  const scale = node.offsetWidth > 0 && drawn > 0 ? drawn / node.offsetWidth : 1
  return lines.reduce((w, l) => Math.max(w, l.right - l.left), 0) / scale
}

// Room a fitted line keeps for the phone export. A phone draws each letter a
// little wider than the screen it was measured on (the audit models it as 2.5% of
// the font size per letter), and the export pins the box, so a line fitted to the
// last pixel loses its last letter or two (or a headline wraps onto one more
// line). `slack={EXPORT_SLACK}` fits the text with its letters already that much
// wider, so a short word keeps its size and a long name gives up only what it
// needs. Mark the row it shares with other text `data-fit-row` and that text is
// widened too while measuring, since it takes more of the row in the export.
// verification/check_text_fit.mjs PINCH=1 finds the lines that need it.
export const EXPORT_SLACK = 'export'
export const EXPORT_PINCH = 0.025

// `slack` keeps that share of the width free (0.04 = 4%) for a line that must
// survive a device drawing it wider when the PNG is made; 0 fits to the edge.
// `group` names a set of texts that draw at one shared size (fitGroup.jsx): each
// finds its own fit, then all draw at the smallest. `lineSlack` (share of a line)
// lets multi-line text overhang its line boxes by that much without counting as
// overflow: a display face set tight (Anton at 0.95) paints past its line boxes,
// so two lines that fit measured as overflowing and shrank to one.
export function AutoFitText({ text, children, max, min = 8, lines = 1, pad = 0, slack = 0, group, lineSlack = 0, style = {}, measureDeps = [], ...rest }) {
  const ref = useRef(null)
  const [size, setSize] = useState(max)
  const fitId = useId()
  const { report, cap } = useFitGroup(group, fitId)

  useLayoutEffect(() => {
    const el = ref.current
    if (!el || !el.parentElement) return
    let cancelled = false
    // Always measure from the design size down, so growing the box (or
    // shortening the text) lets the size recover.
    const fit = () => {
      const node = ref.current
      const parent = node && node.parentElement
      if (cancelled || !node || !parent) return
      // For multi-line (clamped) text, measure against a plain block. A
      // -webkit-box clamps its own scrollWidth to the box width, so a wide
      // unbreakable word ("SQUAD") never trips the width-overflow check and the
      // headline renders at full size, clipped on the edge. Flip to a block for
      // the measurement only; the render style restores the clamp.
      const prevDisplay = node.style.display
      const prevClamp = node.style.webkitLineClamp
      if (lines > 1) { node.style.display = 'block'; node.style.webkitLineClamp = 'unset' }
      let next = max
      node.style.fontSize = next + 'px'
      // EXPORT_SLACK: measure with the letters drawn as wide as the phone export
      // draws them, so the size chosen still fits (and still wraps to the same
      // lines) there. Restored once the size is found.
      const pinch = slack === EXPORT_SLACK
      const prevLs = node.style.letterSpacing
      let lsPx = 0, lsEm = 0
      if (pinch) {
        const declared = String(prevLs || '')
        const computed = parseFloat(getComputedStyle(node).letterSpacing) || 0
        if (declared.endsWith('em')) lsEm = parseFloat(declared) || 0
        else lsPx = computed
      }
      const widen = () => { if (pinch) node.style.letterSpacing = (lsPx + (lsEm + EXPORT_PINCH) * next) + 'px' }
      widen()
      // Text beside this line grows in the export too: a figure at the end of a
      // row, a big XI beside a wordmark. Inside a row marked data-fit-row, draw
      // that text as wide while measuring, so the room it takes is counted.
      const neighbours = []
      const row = pinch ? node.closest('[data-fit-row]') : null
      if (row) {
        for (const el of [row, ...row.querySelectorAll('*')]) {
          if (el === node || node.contains(el) || !el.style) continue
          if (![...el.childNodes].some((n) => n.nodeType === 3 && /\S/.test(n.data))) continue
          const cs = getComputedStyle(el)
          const ls = cs.letterSpacing === 'normal' ? 0 : parseFloat(cs.letterSpacing) || 0
          neighbours.push([el, el.style.letterSpacing])
          el.style.letterSpacing = (ls + parseFloat(cs.fontSize) * EXPORT_PINCH) + 'px'
        }
      }
      let guard = 0
      while (guard++ < 400 && next > min) {
        // MEASURE AGAINST THE NODE'S OWN BOX, NOT THE PARENT'S. `clientWidth`
        // INCLUDES padding, so a node inside a padded parent was allowed to
        // overflow by exactly that padding with nothing detecting it — T9's
        // tiers sat in a `padding: 0 40px` box and ran 76px off the poster at
        // full size. Kept as the tighter of the two, so a node positioned
        // wider than its parent is still caught the way it always was.
        const nodeW = node.clientWidth > 0 ? node.clientWidth : parent.clientWidth
        const boxW = Math.min(nodeW, parent.clientWidth)
        // Headroom is measured on the text itself: a block's scrollWidth never
        // drops below its own width, so it cannot show the text is 4% short.
        let textW = 0
        let overflowW = node.scrollWidth > boxW + 0.5
        if (slack > 0) {
          textW = widestTextLine(node)
          overflowW = overflowW || textW > (boxW - (pad || 0)) * (1 - slack) + 0.5
        }
        // For multi-line, `lines` is a HARD clamp — the render never shows more
        // than `lines` lines, so the text must be shrunk until it WRAPS to at
        // most that many. During measurement the node is a plain (unclamped)
        // block, so scrollHeight is the natural wrapped height; compare it to the
        // `lines`-line budget, not just the box. A box exactly `lines` tall (or
        // taller) would otherwise let a 3rd natural line's height still "fit",
        // and the clamp then truncates the last visible line to an ellipsis — a
        // long word-set in a narrow column (EV8's "Awards Presentation") that
        // wraps rather than overflowing width, so overflowW never catches it.
        let overflowH = false
        if (lines > 1) {
          const lhStr = getComputedStyle(node).lineHeight
          const lh = lhStr.endsWith('px') ? parseFloat(lhStr) : next * 1.2
          const budget = Math.min(parent.clientHeight, lines * lh) + lh * lineSlack
          overflowH = node.scrollHeight > budget + 0.5
        }
        if (!overflowW && !overflowH) break
        next -= 1
        node.style.fontSize = next + 'px'
        widen()
      }
      if (pinch) node.style.letterSpacing = prevLs
      for (const [el, ls] of neighbours) el.style.letterSpacing = ls
      if (lines > 1) { node.style.display = prevDisplay; node.style.webkitLineClamp = prevClamp }
      // The measuring loop writes the size straight onto the node, and React only
      // rewrites a style it sees change. When the group's size lands, this effect
      // runs again (report changes with it) after React has drawn the group size,
      // so leaving the node at its own size here undid the group on screen.
      node.style.fontSize = (cap != null && cap < next ? cap : next) + 'px'
      setSize(next)
      report(next)
    }
    fit()
    // Custom display fonts (Anton, Caveat, …) frequently load AFTER first
    // layout; their glyphs are wider than the fallback, so the first pass can
    // commit a size that then overflows once the real face swaps in. Re-fit once
    // the fonts are ready.
    if (typeof document !== 'undefined' && document.fonts && document.fonts.status !== 'loaded') {
      document.fonts.ready.then(fit)
    }
    return () => { cancelled = true }
  }, [text, max, min, lines, pad, slack, lineSlack, report, cap, ...measureDeps])

  return (
    <div
      ref={ref}
      style={{
        fontSize: cap != null && cap < size ? cap : size,
        whiteSpace: lines > 1 ? 'normal' : 'nowrap',
        display: lines > 1 ? '-webkit-box' : 'block',
        WebkitLineClamp: lines > 1 ? lines : undefined,
        WebkitBoxOrient: lines > 1 ? 'vertical' : undefined,
        overflow: 'hidden',
        // border-box + a touch of right padding gives slanted/cursive faces room
        // so the final glyph's overhang isn't sheared off by overflow:hidden.
        boxSizing: 'border-box',
        paddingRight: pad || undefined,
        ...style,
      }}
      {...rest}
    >
      {children != null ? children : text}
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// SHARED VISUAL PRIMITIVES
// ─────────────────────────────────────────────────────────────────────────────

// `style` is spread last so a LayerRoot can put a z-index on it — a root-level
// child that silently drops the prop would keep painting in markup order while
// the panel said otherwise.
export function GrainSVG({ opacity: base = 0.35, id = 'grain', style = {} }) {
  const opacity = finishOpacity(usePostLook(), 'grain', base)
  if (opacity == null) return null
  return (
    <svg style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', pointerEvents: 'none', mixBlendMode: 'overlay', opacity, ...style }}>
      <filter id={id}>
        <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" stitchTiles="stitch" />
        <feColorMatrix values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 0.55 0" />
      </filter>
      <rect width="100%" height="100%" filter={`url(#${id})`} />
    </svg>
  )
}

export function Halftone({ color = '#fff', size = 14, opacity: base = 0.12, angle = 0, style = {} }) {
  const opacity = finishOpacity(usePostLook(), 'dots', base)
  if (opacity == null) return null
  return (
    <div style={{
      position: 'absolute', inset: 0, pointerEvents: 'none', opacity,
      backgroundImage: `radial-gradient(${color} 1.2px, transparent 1.6px)`,
      backgroundSize: `${size}px ${size}px`,
      transform: `rotate(${angle}deg) scale(1.4)`,
      transformOrigin: 'center',
      ...style,
    }} />
  )
}

export function Stripes({ color = '#fff', angle = -45, gap = 14, opacity: base = 0.06, style = {} }) {
  const opacity = finishOpacity(usePostLook(), 'stripes', base)
  if (opacity == null) return null
  return (
    <div style={{
      position: 'absolute', inset: 0, pointerEvents: 'none', opacity,
      backgroundImage: `repeating-linear-gradient(${angle}deg, ${color} 0 1px, transparent 1px ${gap}px)`,
      ...style,
    }} />
  )
}

export function ClubLogo({ monogram = 'NG', color = '#fff', bg = 'transparent', size = 120, shape = 'shield', src = null }) {
  // A crest can be a hotlink to Grassroots' own CDN, which 404s often enough
  // to matter — and a broken-image glyph on a match post is worse than the
  // monogram it replaced. Failing back keys on `src` so swapping in a
  // different crest gets its own chance rather than inheriting the failure.
  const [failed, setFailed] = useState(null)
  if (src && failed !== src) {
    return (
      <img src={src} alt={monogram + ' logo'} onError={() => setFailed(src)}
        style={{ width: size, height: size, objectFit: 'contain', display: 'block' }} />
    )
  }
  const stroke = Math.max(2, size * 0.04)
  const fontSize = size * 0.42
  if (shape === 'circle') {
    return (
      <div style={{
        width: size, height: size, borderRadius: '50%',
        background: bg, border: `${stroke}px solid ${color}`,
        display: 'grid', placeItems: 'center', color,
        fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize, letterSpacing: 1,
      }}>{monogram}</div>
    )
  }
  return (
    <svg width={size} height={size * 1.08} viewBox="0 0 100 108" style={{ display: 'block' }}>
      <path d="M5 8 L50 0 L95 8 L92 60 Q88 88 50 104 Q12 88 8 60 Z"
        fill={bg === 'transparent' ? 'none' : bg}
        stroke={color} strokeWidth="3" />
      <text x="50" y="62" textAnchor="middle"
        fontFamily="'Anton', sans-serif" fontSize="38" fill={color} letterSpacing="1">{monogram}</text>
    </svg>
  )
}

// Prominent club identity lockup — the club's own logo paired with its full
// name. Used across the post templates so a club's brand reads first (these
// posts double as recruitment ads, so the club — not the layout chrome — has
// to be the loudest thing on the card). `layout` is 'row' (logo beside name)
// or 'stack' (logo above name); `align` flips a row lockup to the right.
export function BrandLockup({
  team, palette, size = 120, layout = 'row', align = 'left',
  showName = true, showLogo = true, nameSize, nameColor, nameOpacity = 1, gap, style = {},
}) {
  const name = (team?.fullName || team?.name || '').toUpperCase()
  const col = nameColor || (palette && palette.ink) || '#fff'
  const ns = nameSize || Math.round(size * (layout === 'stack' ? 0.24 : 0.3))
  const stack = layout === 'stack'
  const g = gap != null ? gap : (stack ? Math.round(size * 0.1) : Math.round(size * 0.16))
  return (
    <div style={{
      display: 'flex', alignItems: 'center',
      flexDirection: stack ? 'column' : (align === 'right' ? 'row-reverse' : 'row'),
      gap: g, textAlign: stack ? 'center' : (align === 'right' ? 'right' : 'left'),
      ...style,
    }}>
      {showLogo && <ClubLogo src={team?.logo} monogram={team?.monogram} color={col} size={size} shape="shield" />}
      {showName && name && (
        <div style={{
          fontFamily: "var(--social-display-font, 'Anton', sans-serif)",
          fontSize: ns, letterSpacing: 1, lineHeight: 0.92,
          color: col, opacity: nameOpacity, maxWidth: stack ? size * 2.6 : size * 3.4,
        }}>{name}</div>
      )}
    </div>
  )
}

export function RoleChip({ kind, accent = '#ffc233', ink = '#0b1530' }) {
  if (!kind) return null
  const labels = { C: 'C', VC: 'VC', WK: 'WK' }
  const label = labels[kind]
  if (!label) return null
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
      // Never squeezed by a long name beside it in a flex row — a chip
      // narrower than its own label reads as a rendering fault, and the name
      // it sits next to is auto-fitted precisely so it can give way instead.
      flexShrink: 0, whiteSpace: 'nowrap',
      minWidth: 32, height: 24, padding: '0 8px',
      background: accent, color: ink,
      fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 16, fontWeight: 400,
      letterSpacing: 1, lineHeight: 1, borderRadius: 2,
      verticalAlign: 'middle',
    }}>{label}</span>
  )
}

// A first appearance for the club. Sits beside the role chip on a row, so a
// player can carry "VC" and "DEBUT" together. Rendered only when the player is
// flagged, which is what keeps every post without a debutant exactly as it was.
export function DebutTag({ accent = '#ffc233', ink = '#0b1530', style = {} }) {
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
      flexShrink: 0, whiteSpace: 'nowrap', height: 24, padding: '0 8px',
      background: accent, color: ink,
      fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 14, fontWeight: 400,
      letterSpacing: 1.2, lineHeight: 1, borderRadius: 2, verticalAlign: 'middle',
      ...style,
    }}>DEBUT</span>
  )
}

// ── Milestone watch (lineup posts) ───────────────────────────────────────────
// A gold badge beside a player who is about to reach a club milestone, and a
// strip of up to three of them above the footer. Both are absent when the post
// carries none (`p.milestone` unset, `watch` empty), so a lineup without
// milestones stays byte for byte what it was.
//
// The gold is fixed on purpose. The role chips and the debut tag take the
// club's accent, and on the default palette that is a gold of its own; a badge
// in the same colour and shape reads as one more role. This one is a rounded
// pill with a star in a gold the club cannot repaint, so it cannot be mistaken
// for C, VC, WK or DEBUT.
export const WATCH_GOLD = '#f0b429'
const WATCH_INK = '#2a1c00'

export function MilestoneBadge({ m, compact = false, em = false, style = {} }) {
  if (!m) return null
  const text = compact ? m.short : m.badge
  // `em` sizes the badge from the type around it (a name fitted into a row that
  // can shrink to 15px); otherwise it is the chips' own 24px, or 20px compact.
  const h = em ? '0.8em' : compact ? 20 : 24
  const star = em ? '0.48em' : compact ? 10 : 12
  return (
    <span data-milestone-badge="1" style={{
      display: 'inline-flex', alignItems: 'center', gap: em ? '0.1em' : compact ? 3 : 4, flexShrink: 0,
      height: h, padding: em ? '0 0.26em 0 0.2em' : compact ? '0 7px 0 5px' : '0 10px 0 7px',
      background: `linear-gradient(180deg, #ffe08a 0%, ${WATCH_GOLD} 55%, #c98a0b 100%)`,
      color: WATCH_INK, boxShadow: '0 0 0 1px #8a5a00',
      fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: em ? '0.52em' : compact ? 12 : 14, fontWeight: 400,
      letterSpacing: 0.8, lineHeight: 1, borderRadius: 999, whiteSpace: 'nowrap', verticalAlign: 'middle',
      ...style,
    }}>
      <svg width={star} height={star} viewBox="0 0 24 24" aria-hidden="true" style={{ flexShrink: 0 }}>
        <path d="M12 1.5l3.1 6.9 7.4.8-5.5 5.1 1.6 7.4L12 18l-6.6 3.7L7 14.3 1.5 9.2l7.4-.8z" fill={WATCH_INK} />
      </svg>
      {text}
    </span>
  )
}

export const watchLineH = (A) => pick(A, { square: 24, portrait: 26, story: 30 })
// The room the strip takes, 0 with nothing to say. Layouts subtract this from
// the list above it, so the strip is never drawn over a name.
export const watchStripH = (count, A) => (count > 0 ? 36 + count * watchLineH(A) : 0)

// A plain function, not a component: it returns the element itself so it keeps
// its own `data-layer` as a root child (see the Layers panel notes).
export function watchStrip({ items, A, ink = '#ffffff', style = {} }) {
  if (!items || !items.length) return null
  const lineH = watchLineH(A)
  return (
    <div data-layer="milestone-watch" data-milestone-watch="1" style={{
      boxSizing: 'border-box', height: watchStripH(items.length, A), padding: '8px 16px 8px 14px',
      background: 'rgba(0,0,0,0.34)', borderLeft: `4px solid ${WATCH_GOLD}`,
      display: 'flex', flexDirection: 'column', justifyContent: 'center', overflow: 'hidden',
      ...style,
    }}>
      <div style={{
        height: 20, display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0,
        fontFamily: "'JetBrains Mono', monospace", fontSize: 12, fontWeight: 700, letterSpacing: 2.4, color: WATCH_GOLD,
      }}>
        <svg width="12" height="12" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M12 1.5l3.1 6.9 7.4.8-5.5 5.1 1.6 7.4L12 18l-6.6 3.7L7 14.3 1.5 9.2l7.4-.8z" fill={WATCH_GOLD} />
        </svg>
        MILESTONE WATCH
      </div>
      {items.map((it, i) => (
        <div key={it.key || i} data-watch-line="1" style={{ height: lineH, flexShrink: 0, display: 'flex', alignItems: 'center', minWidth: 0 }}>
          <AutoFitText max={lineH - 6} min={9} lines={1} pad={4} measureDeps={[A, items.length]}
            style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 0.8, lineHeight: 1.1, color: ink, width: '100%' }}>
            <span style={{ color: WATCH_GOLD }}>{String(it.name || '').toUpperCase()}</span>
            {' \u2014 '}
            {String(it.label || '').toUpperCase()}
          </AutoFitText>
        </div>
      ))}
    </div>
  )
}

// The row of the player who is in the photo, when the admin asks for it to be
// marked: a wash of the accent behind the name and a bar down its leading edge.
// Returns null when off (and for every other row), so a spread of it into a
// row's style changes nothing on a post that is not using the mark.
export function heroRowMark(isHero, accent, { bleed = 10, side = 'left', padY = null } = {}) {
  if (!isHero) return null
  // A row whose names sit against the right edge (T1) carries the bar there.
  const right = side === 'right'
  return {
    background: `linear-gradient(${right ? 270 : 90}deg, ${accent}38 0%, ${accent}14 100%)`,
    boxShadow: `inset ${right ? '-4px' : '4px'} 0 0 ${accent}`,
    // The wash reaches `bleed` past the row's own edge and the content stays
    // where it was. A row whose base style uses the `padding` shorthand names
    // its vertical padding in `padY`, so the override is the same property
    // (a longhand beside a shorthand is a React styling trap on re-render).
    ...(right ? { marginRight: -bleed } : { marginLeft: -bleed }),
    ...(padY != null
      ? { padding: right ? `${padY}px ${bleed}px ${padY}px 0` : `${padY}px 0 ${padY}px ${bleed}px` }
      : (right ? { paddingRight: bleed } : { paddingLeft: bleed })),
    borderRadius: 2,
  }
}

// Is this row the player whose photo fills the hero slot? The templates choose
// that player with `featuredOf`, so the mark follows the same answer instead of
// keeping a second opinion about who is in the picture. An uploaded hero image
// is still "the featured player" as far as the editor is concerned: the Hero
// Player picker sits right above the upload.
export function isHeroRow(p, featured, on) {
  return !!(on && featured && p && p._id != null && p._id === featured._id)
}

export function PlayerSilhouette({ team, role, ink = '#fff', style = {} }) {
  return (
    <div style={{ position: 'relative', width: '100%', height: '100%', display: 'grid', placeItems: 'center', ...style }}>
      <div style={{
        fontFamily: "var(--social-display-font, 'Anton', sans-serif)",
        fontSize: 'min(60%, 280px)',
        lineHeight: 0.85,
        color: ink,
        opacity: 0.18,
        letterSpacing: -2,
        userSelect: 'none',
      }}>{team.monogram}</div>
    </div>
  )
}

export function VsBlock({ accent = '#ffc233', ink = '#fff', size = 18 }) {
  return (
    <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: size, color: ink, letterSpacing: 2, opacity: 0.85 }}>VS</div>
  )
}

export function PlayerImage({ player, team, palette, fit = 'contain', size = 200, style = {} }) {
  if (player && player.headshot) {
    return (
      <img src={player.headshot} alt={(player.first || '') + ' ' + (player.last || '')}
        style={{ width: '100%', height: '100%', objectFit: fit, objectPosition: 'bottom', ...style }} />
    )
  }
  if (team && team.logo) {
    return (
      <div style={{ width: '100%', height: '100%', display: 'grid', placeItems: 'center', ...style }}>
        <img src={team.logo} alt={team.short || 'club'}
          style={{ width: '65%', height: '65%', objectFit: 'contain', opacity: 0.92 }} />
      </div>
    )
  }
  return (
    <div style={{
      width: '100%', height: '100%', display: 'grid', placeItems: 'center',
      fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: size * 0.5, color: palette && palette.accent || '#fff',
      opacity: 0.85, letterSpacing: -2, lineHeight: 1, ...style,
    }}>{team && team.monogram || '?'}</div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// HERO FOCAL POINT
// A club's hero photo is whatever they had on the night — a cutout, a phone
// snap, a wide team shot — and the templates that crop one into a box have to
// guess where the subject is standing. These let the club say instead.
//
// Only the templates that CROP a photo into a fixed box take this (T1, T3,
// T10). T6 and T7 scale a free-standing cutout to fit, so the element is sized
// to the image and there is no crop window to move.
// ─────────────────────────────────────────────────────────────────────────────
export const DEFAULT_HERO_FOCUS = { x: 50, y: 0, scale: 1 }

// The default reproduces the `center top` every one of those templates used
// before this existed, so an untouched post is byte-for-byte what it was.
export function heroFocusStyle(focus) {
  const f = { ...DEFAULT_HERO_FOCUS, ...(focus || {}) }
  const pos = `${f.x}% ${f.y}%`
  // Zoom is anchored on the focal point rather than the centre, so pushing in
  // moves you INTO the spot that was picked instead of drifting off it.
  return f.scale && f.scale !== 1
    ? { objectPosition: pos, transform: `scale(${f.scale})`, transformOrigin: pos }
    : { objectPosition: pos }
}

// The photo for a player's BIG slot. A club can store three: a square headshot
// that reads at 44px, a tall hero photo and an action shot for exactly this.
// The hero position takes the club's pick between the last two (`heroSource`,
// from the player's saved choice or the editor's own), the hero photo first
// when nothing is picked, and falls back to the headshot. A grid or a card
// front stays on the headshot, which is the photo that works at that size.
// `heroSource: 'photo'` is the editor asking for the headshot here as well.
export function heroSrcOf(player) {
  if (!player) return null
  if (player.heroSource === 'photo') return player.headshot || null
  return pickHero({ hero: player.hero, action: player.action }, player.heroSource) || player.headshot || null
}

// Picks the player shown in the hero image slot. An explicit `featuredId`
// (the chosen player's id) wins; otherwise it falls back to the captain, then
// the first player in the order.
export function featuredOf(players, featuredId) {
  if (!players || !players.length) return null
  if (featuredId != null && featuredId !== '') {
    const chosen = players.find(p => p._id === featuredId)
    if (chosen) return chosen
  }
  return players.find(p => p.captain) || players[0]
}

// ─────────────────────────────────────────────────────────────────────────────
// ROLE STYLING (templates B)
// ─────────────────────────────────────────────────────────────────────────────
const ROLE_LABEL = { BAT: 'BAT', BOWL: 'BOWL', AR: 'AR', WK: 'WK' }
// Normalise any role value (a code like 'AR'/'WK' OR free text like
// 'Bowler'/'Wicketkeeper'/'All-Rounder') to a short, consistent badge label.
function roleShort(role) {
  if (!role) return ''
  const r = String(role).toUpperCase()
  if (r.startsWith('WK') || r.includes('KEEP')) return 'WK'
  if (r === 'AR' || r.startsWith('ALL') || r.includes('ROUND')) return 'ALL'
  if (r.startsWith('BOWL')) return 'BOWL'
  if (r.startsWith('BAT')) return 'BAT'
  return r.slice(0, 4)
}
const ROLE_COLOR_BG = (palette, role) => {
  switch (role) {
    case 'BAT': return palette.accent
    case 'BOWL': return palette.ink + '1a'
    case 'AR': return palette.secondary
    case 'WK': return palette.ink + '33'
    default: return palette.ink + '1a'
  }
}
const ROLE_COLOR_INK = (palette, role) => {
  switch (role) {
    case 'BAT': return palette.primary
    case 'BOWL': return palette.ink
    case 'AR': return palette.accent
    case 'WK': return palette.ink
    default: return palette.ink
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// BUILT-IN PALETTES
// ─────────────────────────────────────────────────────────────────────────────
export const PALETTES = {
  midnight: { name: 'Midnight', primary: '#0b1530', secondary: '#1a2647', accent: '#ffc233', ink: '#ffffff' },
  crimson:  { name: 'Crimson',  primary: '#2a0a0e', secondary: '#5a0f1a', accent: '#ff3344', ink: '#fff4e6' },
  forest:   { name: 'Forest',   primary: '#0c2418', secondary: '#163828', accent: '#c4ff4d', ink: '#f4fbe8' },
  cobalt:   { name: 'Cobalt',   primary: '#0b1f4a', secondary: '#17336b', accent: '#00c2ff', ink: '#ffffff' },
  rust:     { name: 'Rust',     primary: '#1e0f08', secondary: '#3a1a0a', accent: '#ff7a1a', ink: '#fff1e3' },
  graphite: { name: 'Graphite', primary: '#101113', secondary: '#1d1f23', accent: '#e8ff00', ink: '#ffffff' },
}

// The club's own accent colour, resolved the same way the site theme is:
// theme_config.accent (what the branding/settings pages actually edit),
// then the accent_color column it's mirrored into, then the legacy
// primary_color, then brand green. Reading primary_color first (the old
// behaviour) left most clubs stuck on the default green, since nothing
// edits that column any more.
export function orgAccent(org) {
  return org?.theme_config?.accent || org?.accent_color || org?.primary_color || '#16c784'
}

// The club's second brand colour, same fallback chain ShareCard.jsx already
// uses for its own gradient. A club that hasn't set one falls back to a dark
// navy rather than a hue-rotation of the primary accent — a real second
// colour, not a synthesised one, since this backs a user-facing gradient
// picker (default "from/to" for the gradient-custom social background).
export function orgAccent2(org) {
  return org?.theme_config?.accent2 || org?.theme_config?.dark?.surface2 || '#0d2a4e'
}

export function orgToPalette(org) {
  // Neutral dark background pair with the club's primary colour as the
  // accent only — club colours rarely make a good post background, and the
  // light theme swaps in its own paper/ink via applyTheme anyway. Anyone
  // who wants a club-coloured background can build it as a Custom palette.
  return { name: 'Club', primary: '#101113', secondary: '#1d1f23', accent: orgAccent(org), ink: '#ffffff' }
}

// ─────────────────────────────────────────────────────────────────────────────
// TEMPLATE 1 — Hero cutout + bold name list
// ─────────────────────────────────────────────────────────────────────────────
// T1 sponsor slot: under the hero cut-out, in the hero column's own width. The
// photo is bottom-anchored in its column, so the slot takes the foot of that
// column and the photo stops above it; the names rail on the right is untouched.
// A story lifts it clear of the app's reply bar. Called by the layout AND
// registered in SLOTS_LINEUP_A, so the room kept and the grid cannot drift.
const SLOT_T1 = (width, height) => {
  const h = 100
  const bottom = pick(aspectOf(width, height), { square: 36, portrait: 40, story: 90 })
  return { x: 64, y: height - bottom - h, w: 480, h, pad: 8, gap: 14, panel: 'light' }
}
// The most players any lineup layout is built to carry. A side is however many
// the competition plays (12 a side in some grades), so no layout cuts the list at
// eleven: each one sizes its rows from the real count, up to this ceiling.
export const LINEUP_MAX = 15

// The editor fills an empty competition with the word COMPETITION so layouts that
// always print one have something to show. A layout that is happy to print
// nothing reads it through here.
const realComp = (m) => realCompOf(m)

export function T1_HeroList({ width = 1080, height = 1080, team, opponent, match, players, palette, heroImage, headline, featuredId, heroFocus, markHero, watch, parts }) {
  const texture = usePostLook().texture !== false
  const P = players.slice(0, LINEUP_MAX)
  const A = aspectOf(width, height)
  const slot = SLOT_T1(width, height)
  // The milestone strip sits under the names, inside the same rail, so the
  // headline gives up the room it takes (absent watch: 0, nothing changes).
  const watchH = watchStripH((watch || []).length, A)
  // ── T1 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // The square is a spine, a hero column and a name rail. The rail is what the
  // extra height lands in, so the design decision is how the names spend it.
  //
  // PORTRAIT keeps the composition and lets the names grow into the room — the
  // rail is a third taller, so a 28px cap on a 13-man squad reads as a square
  // design with air pushed through it.
  //
  // STORY stops spreading them. Thirteen names distributed down 1,700px are
  // 130px apart and read as a list somebody abandoned, so the squad is set as
  // ONE block and centred in the rail. Centred rather than sat on the foot,
  // because a story's bottom couple of hundred pixels carry the app's own reply
  // bar and its top the profile row — a name block anchored to either edge is
  // the half that gets covered up.
  const packed = A === 'story'
  const base = P.length >= 15 ? 24 : P.length >= 14 ? 26 : P.length >= 13 ? 28 : P.length >= 11 ? 32 : P.length >= 9 ? 36 : 42
  const rowMax = Math.round(base * pick(A, { square: 1, portrait: 1.22, story: 1.6 }))
  const heroTop = pick(A, { square: 210, portrait: 240, story: 300 })
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      background: `linear-gradient(135deg, ${palette.primary} 0%, ${palette.secondary} 100%)`,
      color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      <div style={{
        position: 'absolute', left: 0, top: 0, bottom: 0, width: 56,
        background: pc(parts, 't1SpineBg', palette.secondary),
        borderRight: `1px solid ${palette.ink}1a`,
        display: 'flex', alignItems: 'center', justifyContent: 'center',
      }}>
        <div style={{
          transform: 'rotate(-90deg)',
          whiteSpace: 'nowrap',
          fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 27, letterSpacing: 8,
          color: pc(parts, 't1SpineColor', palette.ink), opacity: 0.92,
        }}>{(team.fullName || team.name).toUpperCase()}</div>
      </div>
      {texture ? <div style={{
        position: 'absolute', left: 70, top: 80,
        fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 160, lineHeight: 0.88,
        color: palette.ink, opacity: 0.06, letterSpacing: -2, userSelect: 'none',
        maxWidth: 540,
      }}>{(team.fullName || team.name + ' CRICKET CLUB').toUpperCase()}</div> : null}
      <Halftone color={palette.ink} opacity={0.08} size={12} />
      <Stripes color={palette.ink} opacity={0.04} gap={20} angle={-30} />
      {/* Bottom-anchored rather than a fixed 845 high: at 1080 that is the same
          box to the pixel, and on a taller canvas the photo gets the extra room
          instead of leaving a dead band under it. */}
      <div style={{
        position: 'absolute', left: 64, top: heroTop, width: 480, bottom: height - slot.y + 14,
        display: 'grid', placeItems: 'end center', overflow: 'hidden',
      }}>
        <div style={{
          position: 'absolute', left: -60, bottom: -120, width: 620, height: 620,
          background: `radial-gradient(circle at 45% 45%, ${pc(parts, 'glowColor', palette.accent)}33 0%, transparent 60%)`,
        }} />
        {(() => {
          const featured = featuredOf(players, featuredId)
          const src = heroImage || heroSrcOf(featured) || team.logo
          // No hero, no headshot and no crest is an ordinary state (a
          // club that hasn't uploaded a logo yet). Rendering an <img>
          // with a null src puts a broken-image glyph and its alt text
          // on the post, which is far worse than an empty panel.
          if (!src) return null
          return (
            <img src={src} alt={featured ? (featured.first + ' ' + featured.last) : team.short}
              style={{
                position: 'absolute', inset: 0,
                width: '100%', height: '100%',
                objectFit: 'cover', ...heroFocusStyle(heroFocus),
                filter: `drop-shadow(0 30px 60px ${palette.primary}cc)`,
              }} />
          )
        })()}
      </div>
      <div style={{
        position: 'absolute', left: 80, top: 40, zIndex: 5,
        fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 3,
        color: palette.ink, lineHeight: 1.1, maxWidth: 240,
      }}>
        <div style={{ background: pc(parts, 'badgeBg', palette.accent), color: pc(parts, 'badgeColor', palette.primary), padding: '4px 10px', display: 'inline-block', fontSize: 16 }}>{pt(parts, 't1BadgeText', 'MATCH DAY')}</div>
        <div style={{ marginTop: 10, fontSize: 16, color: pc(parts, 'subColor', undefined) }}>{match.venue.toUpperCase()}</div>
        <div style={{ opacity: 0.65, marginTop: 2, fontSize: 14, fontFamily: "'JetBrains Mono', monospace", letterSpacing: 1.5, color: pc(parts, 'roundColor', undefined) }}>{match.date} · {match.time}</div>
      </div>
      <div style={{ position: 'absolute', right: 40, top: 56, bottom: 100, width: 480, display: 'flex', flexDirection: 'column' }}>
        <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'flex-start' }}>
          <div style={{ textAlign: 'right' }}>
            <div style={{
              fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 22, letterSpacing: 2,
              color: pc(parts, 't1CompColor', palette.ink), opacity: 0.85, lineHeight: 1,
            }}>{match.competition}</div>
            <div style={{
              fontFamily: "'JetBrains Mono', monospace", fontSize: 12, letterSpacing: 1.5,
              color: pc(parts, 't1SeasonColor', palette.accent), marginTop: 6,
            }}>{match.season}</div>
          </div>
        </div>
        <div style={{ maxHeight: pick(A, { square: 300, portrait: 360, story: 440 }) - watchH, display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', marginTop: 20, overflow: 'hidden' }}>
          <AutoFitText
            text={(headline || 'SQUAD').toUpperCase()} max={pick(A, { square: 180, portrait: 210, story: 250 })} min={48} lines={2} pad={14}
            style={{
              fontFamily: "var(--social-display-font, 'Anton', sans-serif)", lineHeight: 0.85,
              letterSpacing: -2, color: pc(parts, 'title1Color', palette.ink), textAlign: 'right', width: '100%',
            }} />
        </div>
        <div style={{ width: 60, height: 4, background: pc(parts, 't1RuleColor', palette.accent), marginTop: 10, marginBottom: 24 }} />
        {/* The two club names sit either side of the crests in a column only
            480px wide, and a full club name ("Applecross Cricket Club") does
            not fit there at a fixed 34px. This used to wrap onto two lines and
            shove the crests around; both names are fitted to their own box
            now, and the row no longer wraps, so the lockup holds its shape
            whatever the two clubs are called. */}
        <div style={{
          display: 'flex', alignItems: 'center', justifyContent: 'flex-end',
          gap: 14, marginBottom: 26, flexWrap: 'nowrap',
        }}>
          <div style={{ flex: 1, minWidth: 0, height: 40, display: 'flex', alignItems: 'center', justifyContent: 'flex-end' }}>
            <AutoFitText text={team.name} max={34} min={13} lines={2} pad={4}
              style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 1.5, lineHeight: 1, textAlign: 'right', width: '100%', color: pc(parts, 'clubColor', undefined) }} />
          </div>
          <div style={{ flexShrink: 0 }}>
            <ClubLogo src={team.logo} monogram={team.monogram} color={palette.accent} size={76} shape="shield" />
          </div>
          <div style={{ flexShrink: 0, whiteSpace: 'nowrap', fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 22, opacity: 0.7, color: pc(parts, 'vsColor', undefined) }}>{pt(parts, 'vsText', 'V')}</div>
          <div style={{ flexShrink: 0 }}>
            <ClubLogo src={opponent.logo} monogram={opponent.monogram} color={palette.ink} size={76} shape="shield" />
          </div>
          <div style={{ flex: 1, minWidth: 0, height: 40, display: 'flex', alignItems: 'center', justifyContent: 'flex-start' }}>
            <AutoFitText text={opponent.name} max={30} min={13} lines={2} pad={4}
              style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 1.5, lineHeight: 1, textAlign: 'left', width: '100%', color: pc(parts, 'oppColor', undefined) }} />
          </div>
        </div>
        <div style={{
          display: 'flex', flexDirection: 'column', gap: packed ? 8 : 1,
          textAlign: 'right', flex: 1, minHeight: 0, overflow: 'hidden',
          justifyContent: packed ? 'center' : (P.length >= 9 ? 'space-between' : 'flex-start'),
        }}>
          {P.map((p, i) => {
            const chip = p.captain ? 'C' : p.viceCaptain ? 'VC' : p.keeper ? 'WK' : null
            return (
              <div key={i} style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: 10, width: '100%', ...heroRowMark(isHeroRow(p, featuredOf(players, featuredId), markHero), pc(parts, 'markColor', palette.accent), { side: 'right' }) }}>
                <div style={{ flex: 1, minWidth: 0, display: 'flex', justifyContent: 'flex-end' }}>
                  <AutoFitText max={rowMax} min={16} lines={1} pad={8} measureDeps={[chip ? 1 : 0, p.debut ? 1 : 0, p.milestone ? 1 : 0]}
                    style={{
                      fontFamily: "var(--social-display-font, 'Anton', sans-serif)", lineHeight: 1.05,
                      letterSpacing: 0.5, color: palette.ink,
                    }}>
                    <span style={{ display: 'inline-flex', alignItems: 'baseline', gap: '0.25em', whiteSpace: 'nowrap' }}>
                      <span style={{ fontWeight: 300, opacity: 0.72, fontSize: '0.75em', color: pc(parts, 'firstColor', undefined) }}>{p.first.toUpperCase()}</span>
                      <span style={{ color: pc(parts, 'nameColor', undefined) }}>{p.last}</span>
                    </span>
                  </AutoFitText>
                </div>
                {chip && <RoleChip kind={chip} accent={pc(parts, 'chipBg', palette.accent)} ink={pc(parts, 'chipColor', palette.primary)} />}
                {p.debut && <DebutTag accent={pc(parts, 'debutBg', palette.ink)} ink={pc(parts, 'debutColor', palette.primary)} />}
                {p.milestone && <MilestoneBadge m={p.milestone} compact={P.length >= 12} />}
              </div>
            )
          })}
        </div>
        {watchStrip({ items: watch, A, ink: palette.ink, style: { marginTop: 10, flexShrink: 0 } })}
      </div>
      <div style={{
        position: 'absolute', right: 40, bottom: 36,
        display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 6,
      }}>
        <CreditMark ink={palette.ink} h={CREDIT_H} />
      </div>
      <GrainSVG opacity={0.35} id="g1" />
    </LayerRoot>
  )
}

registerParts({
  T1: [
    textPart('t1BadgeText', 'Tag words', 'Match day tag', () => 'MATCH DAY'),
    colorPart('badgeBg', 'Tag', 'Match day tag', (p) => p.accent),
    colorPart('badgeColor', 'Tag text', 'Match day tag', (p) => p.primary),
    colorPart('subColor', 'Venue', 'Match details', (p) => p.ink),
    colorPart('roundColor', 'Date and time', 'Match details', (p) => p.ink),
    colorPart('t1CompColor', 'Competition', 'Match details', (p) => p.ink),
    colorPart('t1SeasonColor', 'Season', 'Match details', (p) => p.accent),
    colorPart('title1Color', 'Headline', 'Heading', (p) => p.ink),
    colorPart('t1RuleColor', 'Line under the headline', 'Heading', (p) => p.accent),
    colorPart('clubColor', 'Club name', 'Clubs', (p) => p.ink),
    colorPart('oppColor', 'Opposition name', 'Clubs', (p) => p.ink),
    textPart('vsText', 'Word between the clubs', 'Clubs', () => 'V'),
    colorPart('vsColor', 'Word between the clubs colour', 'Clubs', (p) => p.ink),
    colorPart('firstColor', 'First name', 'Players', (p) => p.ink),
    colorPart('nameColor', 'Surname', 'Players', (p) => p.ink),
    colorPart('markColor', 'Highlight on the photo player', 'Players', (p) => p.accent),
    colorPart('chipBg', 'Captain, vice and keeper tag', 'Players', (p) => p.accent),
    colorPart('chipColor', 'Captain, vice and keeper text', 'Players', (p) => p.primary),
    colorPart('debutBg', 'Debut tag', 'Players', (p) => p.ink),
    colorPart('debutColor', 'Debut text', 'Players', (p) => p.primary),
    colorPart('glowColor', 'Glow behind the photo', 'Photo', (p) => p.accent),
    colorPart('t1SpineBg', 'Side strip', 'Side strip', (p) => p.secondary),
    colorPart('t1SpineColor', 'Club name on the strip', 'Side strip', (p) => p.ink),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// TEMPLATE 2 — Trading card grid (4×3)
// ─────────────────────────────────────────────────────────────────────────────
// T2 sponsor slot: left of the header, directly under the venue line and above
// the card grid (the spot the club picked by hand). The crest sits to its right,
// so the slot stops well short of it. The grid opens under the slot on every
// canvas shape.
const SLOT_T2 = (width, height) => ({ x: EDGE, y: 268, w: 500, h: 100, pad: 8, gap: 14, panel: 'light' })
export function T2_CardGrid({ width = 1080, height = 1080, team, opponent, match, players, palette, headline, watch, parts }) {
  const texture = usePostLook().texture !== false
  const P = players.slice(0, LINEUP_MAX)
  const A = aspectOf(width, height)
  const slot = SLOT_T2(width, height)
  // The watch strip sits between the grid and the credit; the grid gives it the
  // room (absent watch: the grid keeps its own 100px foot).
  const watchH = watchStripH((watch || []).length, A)
  const gridFoot = watchH ? 88 + watchH + 14 : 100
  // ── T2 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // These are trading cards, so the design question is the card's own shape.
  // PORTRAIT keeps 4×3 and spends the extra height on the cards themselves —
  // 240×200 becomes 240×270, which is a better trading card than the square
  // was. STORY cannot: 4×3 there is 240×480, a face stretched down a slot, so
  // it goes 3×4 and the cards come back to 330×360.
  const cols = pick(A, { square: 4, story: 3 })
  // Twelve cards fill the grid; a bigger squad adds a row rather than losing a card.
  const rows = Math.max(pick(A, { square: 3, story: 4 }), Math.ceil(P.length / cols))
  // The header ends about 300px down whatever the canvas, so the grid keeps
  // roughly the square's own 80px gap under it rather than opening a band the
  // taller canvas has no use for.
  // The header block finishes around 300 whatever the canvas, so the grid opens
  // just under it rather than sliding down with the post — a story that starts
  // its cards at 440 leaves a dead band nobody put anything in.
  // Now it opens under the sponsor slot, which sits under the header.
  const gridTop = slot.y + slot.h + 16
  // The corner shapes, lines and dots are one colour, the accent.
  const deco = pc(parts, 't2DecoColor', palette.accent)
  // The name band's text follows the band's colour once the club has set one.
  const bandBg = pc(parts, 'bandBg', palette.accent)
  const nameInk = pc(parts, 'nameColor', partPicked(parts, 'bandBg') ? inkOn(bandBg) : palette.primary)
  const cardBorder = pc(parts, 'cardBorder', palette.accent)
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      background: palette.primary, color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      <Halftone color={palette.ink} opacity={0.05} size={10} />
      <Stripes color={palette.accent} opacity={0.04} gap={30} angle={45} />
      {texture ? <div style={{
        position: 'absolute', left: -50, bottom: -60,
        fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 320, lineHeight: 0.8,
        color: palette.ink, opacity: 0.04, letterSpacing: -6,
        transform: 'rotate(-8deg)', userSelect: 'none', whiteSpace: 'nowrap',
      }}>{(headline || 'LINEUP').toUpperCase()}</div> : null}
      {texture ? <svg style={{ position: 'absolute', left: -180, top: -180, width: 560, height: 560, opacity: 0.08 }}>
        <circle cx="280" cy="280" r="260" fill="none" stroke={palette.ink} strokeWidth="2" />
        <circle cx="280" cy="280" r="200" fill="none" stroke={palette.ink} strokeWidth="2" />
        <circle cx="280" cy="280" r="140" fill="none" stroke={palette.ink} strokeWidth="2" />
      </svg> : null}
      {texture ? <svg style={{ position: 'absolute', right: -160, bottom: -160, width: 480, height: 480, opacity: 0.06 }}>
        <circle cx="240" cy="240" r="220" fill="none" stroke={deco} strokeWidth="3" />
        <circle cx="240" cy="240" r="160" fill="none" stroke={deco} strokeWidth="3" />
      </svg> : null}
      {texture ? <div style={{ position: 'absolute', left: -40, bottom: 80, width: 240, height: 4, background: deco, transform: 'rotate(-30deg)', opacity: 0.7 }} /> : null}
      {texture ? <div style={{
        position: 'absolute', top: -20, right: -40, width: 380, height: 180,
        background: deco, opacity: 0.9,
        clipPath: 'polygon(0% 30%, 100% 0%, 100% 70%, 18% 100%)',
      }} /> : null}
      {texture ? <svg style={{ position: 'absolute', left: 40, top: 16, width: 220, height: 60, opacity: 0.55 }}>
        {Array.from({ length: 36 }).map((_, i) => (
          <circle key={i} cx={(i % 12) * 18 + 6} cy={Math.floor(i / 12) * 18 + 6} r={2.4} fill={deco} />
        ))}
      </svg> : null}
      {texture ? <div style={{ position: 'absolute', left: 260, top: 36, width: 220, height: 3, background: deco, opacity: 0.7 }} /> : null}
      {texture ? <div style={{ position: 'absolute', left: 482, top: 30, width: 14, height: 14, background: deco, borderRadius: '50%' }} /> : null}
      {texture ? <div style={{ position: 'absolute', left: 40, top: 90, display: 'flex', gap: 6, alignItems: 'center' }}>
        {[20, 32, 14, 28, 22, 36, 18, 26].map((h, i) => (
          <div key={i} style={{ width: 5, height: h, background: deco, opacity: 0.6 }} />
        ))}
      </div> : null}
      <div style={{ position: 'relative', padding: `44px ${EDGE}px 0`, display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', zIndex: 2 }}>
        <div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: Math.max(44, Math.min(96, Math.floor(640 / (Math.max((headline || 'LINEUP').length, 1) * 0.5)))), lineHeight: 0.85, color: pc(parts, 'title1Color', palette.ink), letterSpacing: -1, maxWidth: 640, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{(headline || 'LINEUP').toUpperCase()}</div>
          <div style={{ width: 84, height: 4, background: pc(parts, 't2RuleColor', palette.accent), margin: '10px 0 14px' }} />
          {/* One fitted line, so a long pairing shrinks instead of wrapping onto
              the venue line and into the sponsor slot below. */}
          <div style={{ width: 700, height: 36, display: 'flex', alignItems: 'center' }}>
            <AutoFitText max={30} min={16} lines={1}
              style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 2, color: pc(parts, 't2MatchupColor', palette.ink), opacity: 0.95, lineHeight: 1.2 }}>
              {team.name} <span style={{ opacity: 0.5 }}>×</span> {opponent.name}
            </AutoFitText>
          </div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 16, letterSpacing: 1.8, color: pc(parts, 'roundColor', palette.accent), marginTop: 10, fontWeight: 500 }}>
            {[realComp(match), match.round, match.date, match.time].filter(Boolean).join(' · ')}
          </div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 14, letterSpacing: 1.5, color: pc(parts, 'subColor', palette.ink), opacity: 0.7, marginTop: 4 }}>
            {match.venue.toUpperCase()}
          </div>
        </div>
      </div>
      <div style={{ position: 'absolute', top: 24, right: 32, zIndex: 3, display: 'flex', flexDirection: 'column', alignItems: 'center', width: 260 }}>
        <ClubLogo src={team.logo} monogram={team.monogram} color={palette.ink} size={200} shape="shield" />
        <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 26, letterSpacing: 1, color: pc(parts, 'clubColor', palette.ink), lineHeight: 0.95, textAlign: 'center', marginTop: 8 }}>{(team.fullName || team.name).toUpperCase()}</div>
      </div>
      <div style={{
        position: 'absolute', left: EDGE, right: EDGE, top: gridTop, bottom: gridFoot,
        display: 'grid', gridTemplateColumns: `repeat(${cols}, 1fr)`, gridTemplateRows: `repeat(${rows}, 1fr)`,
        gap: 14,
      }}>
        {P.map((p, i) => {
          const chip = p.captain ? 'C' : p.viceCaptain ? 'VC' : p.keeper ? 'WK' : null
          return (
            <div key={i} style={{
              position: 'relative', overflow: 'hidden',
              background: pc(parts, 'cardBg', `linear-gradient(180deg, ${palette.secondary} 0%, ${palette.primary} 100%)`),
              border: `2px solid ${cardBorder}`,
              display: 'flex', flexDirection: 'column',
            }}>
              <div style={{ height: '75%', display: 'grid', placeItems: 'center', position: 'relative', overflow: 'hidden', background: pc(parts, 'photoBg', undefined) }}>
                <Halftone color={palette.ink} opacity={0.08} size={6} />
                {p.headshot ? (
                  <img src={p.headshot} alt={p.first + ' ' + p.last}
                    style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'contain', objectPosition: 'center top' }} />
                ) : team.logo ? (
                  <img src={team.logo} alt={team.short}
                    style={{ width: '68%', height: '68%', objectFit: 'contain', opacity: 0.92 }} />
                ) : (
                  <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 96, color: palette.accent, opacity: 0.85, letterSpacing: -2, lineHeight: 1 }}>{team.monogram}</div>
                )}
                {chip && <div style={{ position: 'absolute', top: 8, right: 8 }}><RoleChip kind={chip} accent={pc(parts, 'chipBg', palette.accent)} ink={pc(parts, 'chipColor', palette.primary)} /></div>}
                {p.milestone && <div style={{ position: 'absolute', left: 8, bottom: 8, zIndex: 2 }}><MilestoneBadge m={p.milestone} compact /></div>}
                <div style={{ position: 'absolute', top: 8, left: 8, fontFamily: "'JetBrains Mono', monospace", fontSize: 9, color: pc(parts, 'numColor', palette.ink), opacity: 0.4, letterSpacing: 1.5 }}>#{String(i + 1).padStart(2, '0')}</div>
              </div>
              <div style={{
                height: '25%', background: bandBg, color: nameInk,
                display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '0 10px',
              }}>
                <AutoFitText text={p.last} max={26} min={11} lines={1}
                  style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 1, lineHeight: 1, maxWidth: '100%', textAlign: 'center' }} />
              </div>
            </div>
          )
        })}
      </div>
      {watchStrip({ items: watch, A, ink: palette.ink, style: { position: 'absolute', left: EDGE, right: EDGE, bottom: 88, zIndex: 2 } })}
      <div style={{ position: 'absolute', left: EDGE, right: EDGE, bottom: 32, display: 'flex', justifyContent: 'flex-end', alignItems: 'center' }}>
        <CreditMark ink={palette.ink} h={CREDIT_H} />
      </div>
      <GrainSVG opacity={0.4} id="g2" />
    </LayerRoot>
  )
}

registerParts({
  T2: [
    colorPart('title1Color', 'Headline', 'Heading', (p) => p.ink),
    colorPart('t2RuleColor', 'Line under the headline', 'Heading', (p) => p.accent),
    colorPart('t2MatchupColor', 'Team v team line', 'Heading', (p) => p.ink),
    colorPart('roundColor', 'Competition, round and date', 'Match details', (p) => p.accent),
    colorPart('subColor', 'Venue', 'Match details', (p) => p.ink),
    colorPart('clubColor', 'Club name under the crest', 'Match details', (p) => p.ink),
    colorPart('cardBg', 'Card', 'Player cards', null, { autoLabel: 'Colour fade' }),
    colorPart('cardBorder', 'Card outline', 'Player cards', (p) => p.accent),
    colorPart('photoBg', 'Photo backdrop', 'Player cards', null, { autoLabel: 'Card colour' }),
    colorPart('numColor', 'Card number', 'Player cards', (p) => p.ink),
    colorPart('bandBg', 'Name band', 'Player cards', (p) => p.accent),
    colorPart('nameColor', 'Surname', 'Player cards', (p) => p.primary),
    colorPart('chipBg', 'Captain, vice and keeper tag', 'Player cards', (p) => p.accent),
    colorPart('chipColor', 'Captain, vice and keeper text', 'Player cards', (p) => p.primary),
    colorPart('t2DecoColor', 'Corner shapes, lines and dots', 'Decoration', (p) => p.accent),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// TEMPLATE 3 — Side image + numbered XI
// ─────────────────────────────────────────────────────────────────────────────
// T3 sponsor slot: the foot of the XI column, left of the credit mark, under the
// rule. The photo strip (and the featured player's name on it) is to its left, so
// the slot starts at the column's own left edge. The XI rows share what is left.
const SLOT_T3 = (width, height) => {
  const strip = pick(aspectOf(width, height), { square: 380, portrait: 408, story: 440 })
  const x = strip + 80
  return { x, y: height - 40 - 96, w: width - 40 - 64 - x, h: 96, pad: 8, gap: 14, panel: 'light' }
}
export function T3_SideNumbered({ width = 1080, height = 1080, team, opponent, match, players, palette, heroImage, headline, featuredId, heroFocus, markHero, watch, parts }) {
  const texture = usePostLook().texture !== false
  const P = players.slice(0, LINEUP_MAX)
  const slot = SLOT_T3(width, height)
  // The vertical spine label echoes the post headline (defaults to STARTING XI).
  // Scale it down for longer headlines so it never runs off the top edge.
  const spine = (headline || 'STARTING XI').toUpperCase()
  const A = aspectOf(width, height)
  // ── T3 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // A full-height photo strip beside a numbered XI. The strip gets better the
  // taller the canvas — it is the one element here that WANTS a portrait shape
  // — so the design widens it and lets the numbers and names step up with it.
  const strip = pick(A, { square: 380, portrait: 408, story: 440 })
  // The outline spine is measured against the height it runs down, not a fixed
  // 1000, or it stays a square-sized word on a canvas twice as long.
  const spineSize = Math.max(34, Math.min(pick(A, { square: 80, portrait: 96, story: 120 }), Math.floor((height * 0.93) / Math.max(spine.length, 1))))
  // Past eleven the rows have to share the column at every shape (the square's
  // natural rows only fit eleven), and the type steps down with the count.
  // The watch strip is paid for by the rows too: they share what is left, so the
  // type steps down with the room the strip takes (watch absent: no change).
  const watchH = watchStripH((watch || []).length, A)
  const crowd = (P.length > 11 ? 11 / P.length : 1) * (watchH ? Math.max(0.6, 1 - (watchH + 10) / pick(A, { square: 640, portrait: 840, story: 1180 })) : 1)
  const flexRows = A !== 'square' || P.length > 11 || watchH > 0
  const numSize = Math.round(pick(A, { square: 40, portrait: 48, story: 56 }) * crowd)
  // The square's rows are naturally sized, so the sponsor slot at the foot is
  // paid for by a touch less padding per row (7 to 5), not by cutting a row.
  const rowPad = Math.max(2, Math.round(pick(A, { square: 5, portrait: 7 }) * crowd))
  const nameMax = Math.round(pick(A, { square: 38, portrait: 42, story: 50 }) * crowd)
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      background: palette.primary, color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      {/* The gradient and both wave shapes are the background, so they take the
          real canvas — hardcoded at 1080 the gradient stopped two thirds of the
          way down a story and the rest fell through to the flat primary. The
          waves keep their own 1080 viewBox and are stretched to fit, which is
          what a decorative curve should do on a taller post. */}
      <svg width={width} height={height} viewBox="0 0 1080 1080" preserveAspectRatio="none" style={{ position: 'absolute', inset: 0 }}>
        <defs>
          <linearGradient id="bgwv" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor={palette.primary} />
            <stop offset="1" stopColor={palette.secondary} />
          </linearGradient>
        </defs>
        <rect width="1080" height="1080" fill="url(#bgwv)" />
        {texture ? <path d="M 900 0 C 1050 200 950 400 1080 600 L 1080 0 Z" fill={palette.ink} opacity="0.04" /> : null}
        {texture ? <path d="M 1000 1080 C 850 900 1100 700 980 500 L 1080 500 L 1080 1080 Z" fill={palette.accent} opacity="0.06" /> : null}
      </svg>
      <div style={{
        position: 'absolute', left: 0, top: 0, width: strip, bottom: 0,
        background: pc(parts, 'photoBg', `linear-gradient(180deg, ${palette.secondary} 0%, ${palette.primary} 100%)`),
        overflow: 'hidden',
      }}>
        <Halftone color={palette.ink} opacity={0.1} size={8} />
        <div style={{ position: 'absolute', left: -120, bottom: -120, width: 600, height: 600, background: `radial-gradient(circle at center, ${pc(parts, 'glowColor', palette.accent)}33 0%, transparent 60%)` }} />
        {(() => {
          const featured = featuredOf(players, featuredId)
          const hasHead = !!(heroImage || heroSrcOf(featured))
          const src = heroImage || heroSrcOf(featured) || team.logo
          // No hero, no headshot and no crest is an ordinary state (a
          // club that hasn't uploaded a logo yet). Rendering an <img>
          // with a null src puts a broken-image glyph and its alt text
          // on the post, which is far worse than an empty panel.
          if (!src) return null
          return (
            <img src={src} alt={featured ? (featured.first + ' ' + featured.last) : team.short}
              style={{
                position: 'absolute', inset: 0,
                width: '100%', height: '100%',
                objectFit: hasHead ? 'cover' : 'contain',
                // The crest fallback is a contained logo, not a crop — there is
                // nothing to reposition, so the focal point stays out of it.
                ...(hasHead ? heroFocusStyle(heroFocus) : { objectPosition: 'center' }),
                padding: hasHead ? 0 : 40,
              }} />
          )
        })()}
        <div style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: 240, background: `linear-gradient(180deg, transparent 0%, ${pc(parts, 't3ScrimColor', palette.primary)}ee 100%)` }} />
        {(() => {
          const featured = featuredOf(players, featuredId)
          if (!featured) return null
          const chip = featured.captain ? 'C' : featured.viceCaptain ? 'VC' : featured.keeper ? 'WK' : null
          return (
            <div style={{ position: 'absolute', left: 16, right: 16, bottom: 22, zIndex: 2 }}>
              <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 20, letterSpacing: 1, color: pc(parts, 't3FeatFirst', palette.ink), opacity: 0.78, lineHeight: 1 }}>{featured.first.toUpperCase()}</div>
              <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 44, letterSpacing: 0.5, color: palette.ink, lineHeight: 1, marginTop: 2, display: 'flex', alignItems: 'baseline', gap: 8 }}>
                <span style={{ color: pc(parts, 't3FeatLast', undefined) }}>{featured.last}</span>
                {chip && <RoleChip kind={chip} accent={pc(parts, 'chipBg', palette.accent)} ink={pc(parts, 'chipColor', palette.primary)} />}
              </div>
            </div>
          )
        })()}
      </div>
      {/* Anchored to the middle of the canvas rather than a fixed 540, so the
          word still runs up the centre of the seam on a taller post. */}
      <Hollow color={pc(parts, 't3SpineColor', palette.accent)} width={2} style={{
        position: 'absolute', left: strip - 20, top: Math.round(height / 2),
        transform: 'rotate(-90deg)', transformOrigin: 'left top',
        fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: spineSize, letterSpacing: 4,
        whiteSpace: 'nowrap', lineHeight: 0.8,
      }}>{spine}</Hollow>
      <div style={{ position: 'absolute', left: strip + 80, top: 50, right: 40, bottom: 40, display: 'flex', flexDirection: 'column' }}>
        <div style={{ textAlign: 'center', fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 30, letterSpacing: 2, color: pc(parts, 'clubColor', palette.ink), lineHeight: 1, marginBottom: 14 }}>{(team.fullName || team.name).toUpperCase()}</div>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 26, marginBottom: 24 }}>
          <ClubLogo src={team.logo} monogram={team.monogram} color={palette.ink} size={132} shape="circle" />
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 28, letterSpacing: 3, color: pc(parts, 'vsColor', palette.accent) }}>{pt(parts, 'vsText', 'VS')}</div>
          <ClubLogo src={opponent.logo} monogram={opponent.monogram} color={palette.ink} size={132} shape="circle" />
        </div>
        <div style={{ textAlign: 'center', fontFamily: "'JetBrains Mono', monospace", fontSize: 11, letterSpacing: 1.8, color: pc(parts, 'roundColor', palette.ink), opacity: 0.7, marginBottom: 4 }}>
          {match.competition} · {match.round} · {match.date}
        </div>
        <div style={{ textAlign: 'center', fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 16, letterSpacing: 2, color: pc(parts, 'subColor', palette.accent), marginBottom: 22, lineHeight: 1 }}>
          {match.venue.toUpperCase()}
        </div>
        {/* `minHeight: 0` is TALL-ONLY: at square it lets this column shrink
            below its own rows, which moves the credit rule under it. */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4, flex: 1, ...(flexRows ? { minHeight: 0 } : null) }}>
          {P.map((p, i) => {
            const chip = p.captain ? 'C' : p.viceCaptain ? 'VC' : p.keeper ? 'WK' : null
            return (
              // On a taller canvas the eleven rows SHARE the column, so the XI
              // runs down to the credit rule instead of stopping where it did on
              // the square and leaving 270px of nothing under it. The square
              // keeps its own naturally-sized rows.
              <div key={i} style={{ ...(flexRows ? { flex: 1, minHeight: 0 } : null), display: 'flex', alignItems: 'center', gap: 12, padding: `${rowPad}px 0`, borderBottom: `1px solid ${pc(parts, 'dividerColor', palette.ink)}${partPicked(parts, 'dividerColor') ? '' : '1c'}`, ...heroRowMark(isHeroRow(p, featuredOf(players, featuredId), markHero), pc(parts, 'markColor', palette.accent), { bleed: 8, padY: rowPad }) }}>
                <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: numSize, color: pc(parts, 'numColor', palette.accent), lineHeight: 1, width: Math.round(numSize * 1.2), textAlign: 'right', flexShrink: 0 }}>{i + 1}</div>
                <div style={{ flex: 1, minWidth: 0, display: 'flex', justifyContent: 'flex-start' }}>
                  <AutoFitText max={nameMax} min={16} lines={1} pad={8} measureDeps={[p.debut ? 1 : 0, p.milestone ? 1 : 0]}
                    style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 0.5, color: palette.ink, lineHeight: 1 }}>
                    <span style={{ display: 'inline-flex', alignItems: 'baseline', gap: '0.26em', whiteSpace: 'nowrap' }}>
                      <span style={{ opacity: 0.65, fontWeight: 300, fontSize: '0.74em', color: pc(parts, 'firstColor', undefined) }}>{p.first.toUpperCase()}</span>
                      <span style={{ color: pc(parts, 'nameColor', undefined) }}>{p.last}</span>
                    </span>
                  </AutoFitText>
                </div>
                {chip && <RoleChip kind={chip} accent={pc(parts, 'chipBg', palette.accent)} ink={pc(parts, 'chipColor', palette.primary)} />}
                {p.debut && <DebutTag accent={pc(parts, 'debutBg', palette.ink)} ink={pc(parts, 'debutColor', palette.primary)} />}
                {p.milestone && <MilestoneBadge m={p.milestone} compact={P.length >= 12 || watchH > 0} />}
              </div>
            )
          })}
        </div>
        {watchStrip({ items: watch, A, ink: palette.ink, style: { marginTop: 10, flexShrink: 0 } })}
        {/* The footer is as tall as the sponsor slot (the grid sits in its left
            side, bottom-aligned with the column), with the credit on the right. */}
        <div style={{ boxSizing: 'border-box', height: slot.h + 12, flexShrink: 0, display: 'flex', justifyContent: 'flex-end', alignItems: 'center', marginTop: 12, paddingTop: 10, borderTop: `2px solid ${pc(parts, 'footerRule', palette.accent)}` }}>
          <CreditMark ink={palette.ink} h={CREDIT_H} />
        </div>
      </div>
      <GrainSVG opacity={0.3} id="g3" />
    </LayerRoot>
  )
}

registerParts({
  T3: [
    colorPart('photoBg', 'Photo strip backdrop', 'Photo strip', null, { autoLabel: 'Colour fade' }),
    colorPart('glowColor', 'Glow behind the photo', 'Photo strip', (p) => p.accent),
    colorPart('t3ScrimColor', 'Fade under the photo name', 'Photo strip', (p) => p.primary),
    colorPart('t3FeatFirst', 'Photo player first name', 'Photo strip', (p) => p.ink),
    colorPart('t3FeatLast', 'Photo player surname', 'Photo strip', (p) => p.ink),
    colorPart('t3SpineColor', 'Side word outline', 'Photo strip', (p) => p.accent),
    colorPart('clubColor', 'Club name', 'Match details', (p) => p.ink),
    textPart('vsText', 'Word between the clubs', 'Match details', () => 'VS'),
    colorPart('vsColor', 'Word between the clubs colour', 'Match details', (p) => p.accent),
    colorPart('roundColor', 'Competition, round and date', 'Match details', (p) => p.ink),
    colorPart('subColor', 'Venue', 'Match details', (p) => p.accent),
    colorPart('numColor', 'Number', 'Players', (p) => p.accent),
    colorPart('firstColor', 'First name', 'Players', (p) => p.ink),
    colorPart('nameColor', 'Surname', 'Players', (p) => p.ink),
    colorPart('dividerColor', 'Row dividers', 'Players', (p) => p.ink),
    colorPart('markColor', 'Highlight on the photo player', 'Players', (p) => p.accent),
    colorPart('chipBg', 'Captain, vice and keeper tag', 'Players', (p) => p.accent),
    colorPart('chipColor', 'Captain, vice and keeper text', 'Players', (p) => p.primary),
    colorPart('debutBg', 'Debut tag', 'Players', (p) => p.ink),
    colorPart('debutColor', 'Debut text', 'Players', (p) => p.primary),
    colorPart('footerRule', 'Line over the credit', 'Footer', (p) => p.accent),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// TEMPLATE 4 — Batting order with role-coded rows
// ─────────────────────────────────────────────────────────────────────────────
// T4 sponsor slot: the footer. The club line stays on the left and the credit on
// the right, and the grid takes the long stretch between them. The footer is as
// tall as the slot, and the order's rows give up that height.
const T4_FOOT_BOTTOM = 22
const SLOT_T4 = (width, height) => ({ x: 440, y: height - T4_FOOT_BOTTOM - 96, w: 500, h: 96, pad: 8, gap: 14, panel: 'light' })
export function T4_BattingOrder({ width = 1080, height = 1080, team, opponent, match, players, palette, parts }) {
  const P = players.slice(0, LINEUP_MAX)
  const A = aspectOf(width, height)
  const slot = SLOT_T4(width, height)
  // Footer box: 1px rule + 12px air + the slot's own height.
  const footH = slot.h + 13
  // ── T4 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // The order is the whole post, so on a taller canvas the ORDER gets the room.
  // The root is a flex column and the rows share what is left below the meta
  // band, rather than the square's fixed-height rows leaving a dead strip above
  // the footer. Numbers and names step up with the rows they sit in.
  // The sizes below carry thirteen rows; a bigger squad steps the type down.
  const crowd = P.length > 13 ? 13 / P.length : 1
  const numSize = Math.round(pick(A, { square: 40, portrait: 46, story: 56 }) * crowd)
  const nameMax = Math.round(pick(A, { square: 30, portrait: 34, story: 42 }) * crowd)
  const headSize = pick(A, { square: 68, portrait: 78, story: 92 })
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      display: 'flex', flexDirection: 'column',
      background: palette.primary, color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      <Stripes color={palette.ink} opacity={0.04} gap={40} angle={0} />
      <Halftone color={palette.ink} opacity={0.04} size={11} />
      <div style={{ position: 'relative', flexShrink: 0, padding: `32px ${EDGE}px 18px`, borderBottom: `3px solid ${pc(parts, 'headerRule', palette.accent)}`, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 13, letterSpacing: 2, color: pc(parts, 't4KickerColor', palette.accent), marginBottom: 4 }}>{pt(parts, 't4Kicker', '// PROBABLE XI')}</div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: headSize, lineHeight: 0.85, color: pc(parts, 'title1Color', palette.ink), letterSpacing: -1 }}>{pt(parts, 'title1', 'BATTING ORDER')}</div>
        </div>
        <ClubLogo src={team.logo} monogram={team.monogram} color={palette.ink} size={116} shape="shield" />
      </div>
      <div style={{ flexShrink: 0, padding: `16px ${EDGE}px`, background: pc(parts, 't4MetaBg', palette.secondary), borderBottom: `1px solid ${pc(parts, 't4MetaRule', palette.ink)}${partPicked(parts, 't4MetaRule') ? '' : '22'}`, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 18 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <ClubLogo src={team.logo} monogram={team.monogram} color={palette.ink} size={58} shape="shield" />
            <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 28, letterSpacing: 1, color: pc(parts, 'vsColor', palette.accent) }}>{pt(parts, 'vsText', 'v')}</div>
            <ClubLogo src={opponent.logo} monogram={opponent.monogram} color={palette.ink} size={58} shape="shield" />
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 1, fontFamily: "'JetBrains Mono', monospace", fontSize: 12, letterSpacing: 1.5, color: pc(parts, 'roundColor', palette.ink), opacity: 0.78 }}>
            <span>{match.competition} · {match.round}</span>
            <span style={{ opacity: 0.7, color: pc(parts, 'subColor', undefined) }}>{match.venue.toUpperCase()}</span>
          </div>
        </div>
        <div style={{ textAlign: 'right' }}>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 28, letterSpacing: 1, lineHeight: 1, color: pc(parts, 't4DateColor', palette.accent) }}>{match.date}</div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 11, letterSpacing: 1.5, color: pc(parts, 't4TimeColor', palette.ink), opacity: 0.7, marginTop: 4 }}>{match.time}</div>
        </div>
      </div>
      {/* The rows share whatever is left, so the order fills the post instead of
          stopping short of the footer with a dead strip under it. */}
      <div style={{ flex: 1, minHeight: 0, padding: `16px ${EDGE}px ${T4_FOOT_BOTTOM + footH + 12}px`, display: 'flex', flexDirection: 'column', gap: 4 }}>
        {P.map((p, i) => {
          const chip = p.captain ? 'C' : p.viceCaptain ? 'VC' : p.keeper ? 'WK' : null
          const isRole = p.role || 'BAT'
          return (
            <div key={i} style={{
              flex: 1, minHeight: 0,
              display: 'grid', gridTemplateColumns: `${Math.round(numSize * 1.5)}px 1fr 76px`, alignItems: 'center', gap: 14,
              padding: '8px 16px',
              background: i % 2 === 0 ? pc(parts, 'cardBg', `${palette.ink}08`) : 'transparent',
              borderLeft: `3px solid ${i === 10 ? pc(parts, 't4CutColor', palette.accent) : 'transparent'}`,
            }}>
              <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: numSize, color: pc(parts, 'numColor', palette.accent), lineHeight: 1, textAlign: 'center' }}>{i + 1}</div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
                <div style={{ flex: 1, minWidth: 0, display: 'flex', justifyContent: 'flex-start' }}>
                  <AutoFitText max={nameMax} min={14} lines={1} measureDeps={[chip ? 1 : 0, p.milestone ? 1 : 0]}
                    style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 0.5, color: palette.ink, lineHeight: 1 }}>
                    <span style={{ display: 'inline-flex', alignItems: 'baseline', gap: '0.28em', whiteSpace: 'nowrap' }}>
                      <span style={{ opacity: 0.62, fontWeight: 300, fontSize: '0.73em', color: pc(parts, 'firstColor', undefined) }}>{p.first.toUpperCase()}</span>
                      <span style={{ color: pc(parts, 'nameColor', undefined) }}>{p.last}</span>
                    </span>
                  </AutoFitText>
                </div>
                {chip && <RoleChip kind={chip} accent={pc(parts, 'chipBg', palette.accent)} ink={pc(parts, 'chipColor', palette.primary)} />}
                {p.milestone && <MilestoneBadge m={p.milestone} compact={P.length >= 12} />}
              </div>
              <div style={{ width: 64, justifySelf: 'end', textAlign: 'center', padding: '5px 0', background: pc(parts, 'badgeBg', 'transparent'), border: `1.5px solid ${pc(parts, 't4BadgeBorder', palette.ink)}${partPicked(parts, 't4BadgeBorder') ? '' : '55'}`, color: pc(parts, 'badgeColor', palette.ink), fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 14, letterSpacing: 1.5, lineHeight: 1, borderRadius: 2 }}>
                {roleShort(isRole)}
              </div>
            </div>
          )
        })}
      </div>
      <div style={{ position: 'absolute', left: EDGE, right: EDGE, bottom: T4_FOOT_BOTTOM, boxSizing: 'border-box', height: footH, display: 'flex', justifyContent: 'space-between', alignItems: 'center', paddingTop: 12, borderTop: `1px solid ${pc(parts, 'footerRule', palette.ink)}${partPicked(parts, 'footerRule') ? '' : '22'}` }}>
        <div style={{ width: slot.x - 56 - 24, fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 16, letterSpacing: 1.5, lineHeight: 1.25, color: pc(parts, 'clubColor', palette.ink), opacity: 0.9 }}>
          {(team.fullName || team.name).toUpperCase()}
          <div style={{ opacity: 0.65, fontSize: 13, letterSpacing: 2, marginTop: 3, color: pc(parts, 't4SeasonColor', undefined) }}>{match.season}</div>
        </div>
        <CreditMark ink={palette.ink} h={CREDIT_H} />
      </div>
      <GrainSVG opacity={0.25} id="g4" />
    </LayerRoot>
  )
}

registerParts({
  T4: [
    textPart('t4Kicker', 'Small line above the title', 'Heading', () => '// PROBABLE XI'),
    colorPart('t4KickerColor', 'Small line colour', 'Heading', (p) => p.accent),
    textPart('title1', 'Title', 'Heading', () => 'BATTING ORDER'),
    colorPart('title1Color', 'Title colour', 'Heading', (p) => p.ink),
    colorPart('headerRule', 'Line under the heading', 'Heading', (p) => p.accent),
    colorPart('t4MetaBg', 'Match details bar', 'Match details', (p) => p.secondary),
    colorPart('t4MetaRule', 'Line under the bar', 'Match details', (p) => p.ink),
    textPart('vsText', 'Word between the clubs', 'Match details', () => 'v'),
    colorPart('vsColor', 'Word between the clubs colour', 'Match details', (p) => p.accent),
    colorPart('roundColor', 'Competition and round', 'Match details', (p) => p.ink),
    colorPart('subColor', 'Venue', 'Match details', (p) => p.ink),
    colorPart('t4DateColor', 'Date', 'Match details', (p) => p.accent),
    colorPart('t4TimeColor', 'Time', 'Match details', (p) => p.ink),
    colorPart('cardBg', 'Shaded rows', 'Batting order', null, { autoLabel: 'Faint tint' }),
    colorPart('t4CutColor', 'Marker beside the 11th player', 'Batting order', (p) => p.accent),
    colorPart('numColor', 'Batting number', 'Batting order', (p) => p.accent),
    colorPart('firstColor', 'First name', 'Batting order', (p) => p.ink),
    colorPart('nameColor', 'Surname', 'Batting order', (p) => p.ink),
    colorPart('chipBg', 'Captain, vice and keeper tag', 'Batting order', (p) => p.accent),
    colorPart('chipColor', 'Captain, vice and keeper text', 'Batting order', (p) => p.primary),
    colorPart('badgeBg', 'Role tag', 'Batting order', null, { autoLabel: 'No fill' }),
    colorPart('badgeColor', 'Role tag text', 'Batting order', (p) => p.ink),
    colorPart('t4BadgeBorder', 'Role tag outline', 'Batting order', (p) => p.ink),
    colorPart('footerRule', 'Line over the footer', 'Footer', (p) => p.ink),
    colorPart('clubColor', 'Club name', 'Footer', (p) => p.ink),
    colorPart('t4SeasonColor', 'Season', 'Footer', (p) => p.ink),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// TEMPLATE 5 — Brutalist typographic
// ─────────────────────────────────────────────────────────────────────────────
// T5 sponsor slot: inside the footer bar, between the STARTING XI / venue stack
// on the left and the credit on the right. The bar is as tall as the slot plus
// its own padding; on a taller post the rows share what the bar leaves.
const T5_FOOT_PAD = 12
const SLOT_T5 = (width, height) => ({ x: 480, y: height - T5_FOOT_PAD - 92, w: 494, h: 92, pad: 8, gap: 14, panel: 'light' })
export function T5_Brutalist({ width = 1080, height = 1080, team, opponent, match, players, palette, headline, parts }) {
  const texture = usePostLook().texture !== false
  const P = players.slice(0, LINEUP_MAX)
  const A = aspectOf(width, height)
  const slot = SLOT_T5(width, height)
  const footH = slot.h + T5_FOOT_PAD * 2 + 3
  // ── T5 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // Brutalist means the names ARE the artwork, so the taller canvas goes into
  // the type rather than into the space around it. The rows share the room the
  // header and footer leave and each name is allowed to run bigger; the
  // background marks are placed against the real canvas so the watermark still
  // sits behind the middle of the list rather than a third of the way down.
  // Past eleven the square's rows share the room like a taller post's do, and
  // the type steps down with the count so the names still fit their rows.
  const crowd = P.length > 11 ? 11 / P.length : 1
  const flexRows = A !== 'square' || P.length > 11
  const nameMax = Math.round(pick(A, { square: 60, portrait: 76, story: 92 }) * crowd)
  // The header band's text follows the band's colour once the club has set one.
  const headerBg = pc(parts, 'headerBg', palette.accent)
  const headInk = partPicked(parts, 'headerBg') ? inkOn(headerBg) : palette.primary
  const deco = pc(parts, 't5DecoColor', palette.accent)
  const suffix = pt(parts, 't5Suffix', 'XI')
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      display: 'flex', flexDirection: 'column',
      background: palette.primary, color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      <Stripes color={palette.ink} opacity={0.06} gap={6} angle={0} />
      {texture ? <div style={{ position: 'absolute', left: 0, right: 0, top: share(height, 320), textAlign: 'center', fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: share(height, 520), lineHeight: 0.8, color: palette.ink, opacity: 0.05, letterSpacing: -10, userSelect: 'none' }}>XI</div> : null}
      <Halftone color={palette.ink} opacity={0.08} size={14} angle={-20} />
      {texture ? <div style={{ position: 'absolute', left: -100, top: share(height, 360), width: 1300, height: 100, background: deco, opacity: 0.08, transform: 'rotate(-3deg)' }} /> : null}
      {texture ? <div style={{ position: 'absolute', left: -120, top: share(height, 700), width: 1300, height: 60, background: deco, opacity: 0.1, transform: 'rotate(2deg)' }} /> : null}
      {texture ? <svg style={{ position: 'absolute', right: -180, top: share(height, 220), width: 520, height: 520, opacity: 0.08 }}>
        <circle cx="260" cy="260" r="240" fill="none" stroke={deco} strokeWidth="3" />
        <circle cx="260" cy="260" r="180" fill="none" stroke={deco} strokeWidth="3" />
      </svg> : null}
      <div style={{ flexShrink: 0, background: headerBg, color: headInk, padding: '24px 44px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', position: 'relative', zIndex: 2 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 20, minWidth: 0 }}>
          <ClubLogo src={team.logo} monogram={team.monogram} color={palette.primary} size={96} shape="shield" />
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 52, letterSpacing: 2, lineHeight: 1, color: pc(parts, 'clubColor', undefined) }}>{team.name}{suffix ? ` ${suffix}` : ''}</div>
        </div>
        <div style={{ textAlign: 'right' }}>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 30, letterSpacing: 1.5, lineHeight: 1, color: pc(parts, 'oppColor', undefined) }}>{`${pt(parts, 'vsText', 'VS')} `}{opponent.name}</div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12, letterSpacing: 2, marginTop: 6, color: pc(parts, 'roundColor', undefined) }}>{match.round} · {match.date}</div>
        </div>
      </div>
      {/* Shares the room the header and footer leave on a taller post. At
          square it keeps its original natural height and bottom padding, so the
          list sits exactly where it did. */}
      <div style={{
        ...(!flexRows ? { padding: '32px 44px 0' } : { flex: 1, minHeight: 0, padding: `32px 44px ${footH + 16}px` }),
        position: 'relative', zIndex: 2, display: 'flex', flexDirection: 'column', gap: 0,
      }}>
        {P.map((p, i) => {
          const chip = p.captain ? 'C' : p.viceCaptain ? 'VC' : p.keeper ? 'WK' : null
          return (
            <div key={i} style={{ ...(flexRows ? { flex: 1, minHeight: 0 } : null), display: 'grid', gridTemplateColumns: '56px 1fr 70px 60px', alignItems: 'center', gap: 14, borderBottom: `1px solid ${pc(parts, 'dividerColor', palette.ink)}${partPicked(parts, 'dividerColor') ? '' : '1a'}`, padding: '4px 0' }}>
              <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 14, letterSpacing: 1.5, color: pc(parts, 'numColor', palette.accent), opacity: 0.9 }}>{String(i + 1).padStart(2, '0')}</div>
              <div style={{ minWidth: 0, display: 'flex', justifyContent: 'flex-start', alignItems: 'center', gap: 10 }}>
                <div style={{ flex: 1, minWidth: 0, display: 'flex', justifyContent: 'flex-start' }}>
                  <AutoFitText max={nameMax} min={22} lines={1} measureDeps={[p.milestone ? 1 : 0]}
                    style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", color: palette.ink, letterSpacing: -1, lineHeight: 0.95 }}>
                    <span style={{ display: 'inline-flex', alignItems: 'baseline', gap: '0.2em', whiteSpace: 'nowrap' }}>
                      <span style={{ opacity: 0.5, letterSpacing: 0.5, fontSize: '0.47em', color: pc(parts, 'firstColor', undefined) }}>{p.first.toUpperCase()}</span>
                      <span style={{ color: pc(parts, 'nameColor', undefined) }}>{p.last}</span>
                    </span>
                  </AutoFitText>
                </div>
                {p.milestone && <MilestoneBadge m={p.milestone} compact={P.length >= 12} />}
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                {chip && <RoleChip kind={chip} accent={pc(parts, 'chipBg', palette.accent)} ink={pc(parts, 'chipColor', palette.primary)} />}
              </div>
              <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 11, letterSpacing: 1.5, color: pc(parts, 't5RoleColor', palette.ink), opacity: 0.5, textAlign: 'right', whiteSpace: 'nowrap' }}>{roleShort(p.role)}</div>
            </div>
          )
        })}
      </div>
      <div style={{ position: 'absolute', left: 0, right: 0, bottom: 0, boxSizing: 'border-box', height: footH, background: pc(parts, 'footerBg', palette.secondary), padding: `${T5_FOOT_PAD}px 44px`, display: 'grid', gridTemplateColumns: `${slot.x - 44}px ${slot.w}px 1fr`, alignItems: 'center', borderTop: `3px solid ${pc(parts, 'footerRule', palette.accent)}`, zIndex: 2 }}>
        <div style={{ minWidth: 0, paddingRight: 18, textAlign: 'left' }}>
          <FitLine size={30} style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 2, color: pc(parts, 'title1Color', palette.ink), lineHeight: 1 }}>{(headline || 'STARTING XI').toUpperCase()}</FitLine>
          <FitLine size={20} style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 2, color: pc(parts, 'subColor', palette.accent), lineHeight: 1, marginTop: 10 }}>{match.venue.toUpperCase()}</FitLine>
          <FitLine size={12} style={{ fontFamily: "'JetBrains Mono', monospace", letterSpacing: 2, color: pc(parts, 't5CompColor', palette.ink), opacity: 0.85, marginTop: 6 }}>{match.competition} · {match.time}</FitLine>
        </div>
        <div />
        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <CreditMark ink={palette.ink} h={CREDIT_H} />
        </div>
      </div>
      <GrainSVG opacity={0.32} id="g5" />
    </LayerRoot>
  )
}

registerParts({
  T5: [
    colorPart('headerBg', 'Header band', 'Header', (p) => p.accent),
    textPart('t5Suffix', 'Word after the club name', 'Header', () => 'XI'),
    colorPart('clubColor', 'Club name', 'Header', (p) => p.primary),
    textPart('vsText', 'Word before the opposition', 'Header', () => 'VS'),
    colorPart('oppColor', 'Opposition name', 'Header', (p) => p.primary),
    colorPart('roundColor', 'Round and date', 'Header', (p) => p.primary),
    colorPart('numColor', 'Number', 'Players', (p) => p.accent),
    colorPart('firstColor', 'First name', 'Players', (p) => p.ink),
    colorPart('nameColor', 'Surname', 'Players', (p) => p.ink),
    colorPart('t5RoleColor', 'Role', 'Players', (p) => p.ink),
    colorPart('dividerColor', 'Row dividers', 'Players', (p) => p.ink),
    colorPart('chipBg', 'Captain, vice and keeper tag', 'Players', (p) => p.accent),
    colorPart('chipColor', 'Captain, vice and keeper text', 'Players', (p) => p.primary),
    colorPart('footerBg', 'Footer bar', 'Footer', (p) => p.secondary),
    colorPart('footerRule', 'Footer line', 'Footer', (p) => p.accent),
    colorPart('title1Color', 'Headline', 'Footer', (p) => p.ink),
    colorPart('subColor', 'Venue', 'Footer', (p) => p.accent),
    colorPart('t5CompColor', 'Competition and time', 'Footer', (p) => p.ink),
    colorPart('t5DecoColor', 'Background bands and rings', 'Decoration', (p) => p.accent),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// TEMPLATE 6 — Diagonal poster
// ─────────────────────────────────────────────────────────────────────────────
// T6's sponsor slot. The footer slab is rotated 3 degrees, so its top edge rises
// from 97px above the bottom at the left to 153px at the right; the slot sits
// clear of the HIGH end, a quiet strip of the dark field being left under its
// left side rather than the slot overlapping the slab. Taller posts give it
// more height. A single sponsor gets a narrower card so it is not lost in a
// bar the width of the post.
const T6_FOOT_H = 120
const T6_FOOT_BOTTOM = -34
export const SLOT_T6 = (width = 1080, height = 1080, count = 3) => {
  const A = aspectOf(width, height)
  const h = pick(A, { square: 100, portrait: 112, story: 128 })
  const w = count <= 1 ? 460 : count === 2 ? 720 : width - EDGE * 2
  return { x: Math.round((width - w) / 2), y: height - 164 - h, w, h, pad: 8, gap: 24, panel: 'light' }
}

export function T6_Diagonal({ width = 1080, height = 1080, team, opponent, match, players, palette, heroImage, featuredId, markHero, parts }) {
  const P = players.slice(0, LINEUP_MAX)
  // The player in the photo, for the row mark (the hero block works this out the same way).
  const featuredRow = featuredOf(players, featuredId)
  const A = aspectOf(width, height)
  // ── T6 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // Three bands between two rotated slabs: crest, hero and the XI in two
  // columns. All three keep their share of the canvas, and the name grid is
  // anchored to the bottom slab rather than starting at a fixed 620 — the
  // square's names ended well short of the footer on a taller post and left a
  // gap that read as the design running out.
  // The sponsor slot sits ABOVE the footer slab and below the names; the names
  // grid is anchored to the slot's top edge, so the room it takes comes out of
  // the hero band (a smaller crest at the square) rather than out of the names.
  const slot = SLOT_T6(width, height)
  const heroTop = share(height, 230)
  const heroH = A === 'square' ? 318 : share(height, 340)
  const crestSize = pick(A, { square: 208, portrait: 250, story: 272 })
  // Six pairs of rows fit the sizes below; a seventh pair or more steps the type down.
  const pairRows = Math.ceil(P.length / 2) || 1
  const nameMax = Math.round(pick(A, { square: 25, portrait: 30, story: 38 }) * Math.min(1, 6 / pairRows))
  // The title slab and the footer slab are bands: text on one follows the band's colour once the club has set it.
  const slabBg = pc(parts, 'headerBg', palette.accent)
  const slabInk = pc(parts, 'title1Color', partPicked(parts, 'headerBg') ? inkOn(slabBg) : palette.primary)
  const footBg = pc(parts, 'footerBg', palette.secondary)
  const footInk = partPicked(parts, 'footerBg') ? inkOn(footBg) : palette.ink
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      background: palette.primary, color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      <Halftone color={palette.ink} opacity={0.07} size={10} />
      <div style={{
        position: 'absolute', left: -200, width: 1500, height: 220,
        background: slabBg, transform: 'rotate(-5deg)', transformOrigin: 'top left', top: 28, padding: '60px 0px 0px',
      }}>
        <div style={{ padding: '30px 240px 0', color: slabInk, fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 100, lineHeight: 0.9, letterSpacing: -1, transform: 'rotate(0deg)', display: 'flex', alignItems: 'center', gap: 28 }}>
          {pt(parts, 'title1', '1ST XI')}
          <span style={{ fontSize: 22, letterSpacing: 3, opacity: 0.85, color: pc(parts, 't6DateColor', undefined) }}>· {match.date.toUpperCase()} ·</span>
          <span style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
            <ClubLogo src={team.logo} monogram={team.monogram} color={slabInk} size={92} shape="shield" />
            <span style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 56, letterSpacing: 1, lineHeight: 1, color: pc(parts, 't6VsColor', undefined) }}>{pt(parts, 't6Vs', 'v')}</span>
            <ClubLogo src={opponent.logo} monogram={opponent.monogram} color={slabInk} size={92} shape="shield" />
          </span>
        </div>
      </div>
      <div style={{ position: 'absolute', left: EDGE, top: heroTop, right: EDGE, height: heroH, display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', gap: 24 }}>
        <div style={{ flexShrink: 0, maxWidth: 320, paddingBottom: A === 'square' ? 6 : 24 }}>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 14, letterSpacing: 2, color: pc(parts, 't6TagColor', palette.accent), marginBottom: A === 'square' ? 8 : 14 }}>{pt(parts, 't6Tag', '// 1ST XI')}</div>
          <ClubLogo src={team.logo} monogram={team.monogram} color={palette.ink} size={crestSize} shape="shield" />
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: pick(A, { square: 30, portrait: 34 }), letterSpacing: 1, color: pc(parts, 'clubColor', palette.ink), opacity: 1, marginTop: 14 }}>{(team.fullName || team.name).toUpperCase()}</div>
        </div>
        <div style={{ flex: 1, height: heroH, display: 'grid', placeItems: 'end center', position: 'relative', overflow: 'hidden', background: pc(parts, 'photoBg', undefined) }}>
          {(() => {
            const featured = featuredOf(players, featuredId)
            const hasHead = !!(heroImage || heroSrcOf(featured))
            const src = heroImage || heroSrcOf(featured) || team.logo
            // No hero, no headshot and no crest is an ordinary state (a club
            // that hasn't uploaded a logo yet). Rendering an <img> with a
            // null src puts a broken-image glyph and its alt text on the
            // post, which is far worse than an empty panel.
            if (!src) return null
            return (
              <img src={src} alt={featured?.last || team.short}
                style={{
                  maxHeight: '100%', maxWidth: '100%', width: 'auto', height: 'auto',
                  objectFit: 'contain', objectPosition: 'bottom',
                  filter: `drop-shadow(0 20px 40px ${palette.primary}cc)`,
                }} />
            )
          })()}
        </div>
      </div>
      {/* Runs from the hero band down to the sponsor slot, in equal rows, so
          the pairs share whatever room the post has (and never run under the
          slot). */}
      <div style={{
        position: 'absolute', left: EDGE, right: EDGE, top: heroTop + heroH + (A === 'square' ? 12 : 20),
        bottom: height - slot.y + 12, gridTemplateRows: `repeat(${Math.ceil(P.length / 2) || 1}, 1fr)`,
        // The column gap keeps a chip or milestone badge at the end of a left row off the number starting the right one.
        display: 'grid', gridTemplateColumns: '1fr 1fr', rowGap: A === 'square' ? 2 : 8, columnGap: 28,
      }}>
        {P.map((p, i) => {
          const chip = p.captain ? 'C' : p.viceCaptain ? 'VC' : p.keeper ? 'WK' : null
          const rowPadY = A === 'square' ? 2 : 6
          return (
            <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: `${rowPadY}px 0`, borderBottom: `1px solid ${pc(parts, 'dividerColor', palette.ink)}${partPicked(parts, 'dividerColor') ? '' : '1a'}`, ...heroRowMark(isHeroRow(p, featuredRow, markHero), pc(parts, 'markColor', palette.accent), { bleed: 8, padY: rowPadY }) }}>
              <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12, letterSpacing: 1.5, color: pc(parts, 'numColor', palette.accent), width: 26 }}>{String(i + 1).padStart(2, '0')}</div>
              <div style={{ flex: 1, minWidth: 0, display: 'flex', justifyContent: 'flex-start' }}>
                <AutoFitText max={nameMax} min={13} lines={1} measureDeps={[chip ? 1 : 0, p.milestone ? 1 : 0]}
                  style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 0.5, color: pc(parts, 'nameColor', palette.ink), lineHeight: 1.1 }}>
                  <span style={{ display: 'inline-flex', alignItems: 'baseline', gap: '0.28em', whiteSpace: 'nowrap' }}>
                    <span style={{ opacity: 0.55, fontWeight: 300, color: pc(parts, 'firstColor', undefined) }}>{p.first.toUpperCase()}</span>
                    <span>{p.last}</span>
                  </span>
                </AutoFitText>
              </div>
              {chip && <RoleChip kind={chip} accent={pc(parts, 'badgeBg', palette.accent)} ink={pc(parts, 'badgeColor', palette.primary)} />}
              {p.milestone && <MilestoneBadge m={p.milestone} compact />}
            </div>
          )
        })}
      </div>
      <div style={{ position: 'absolute', left: -200, bottom: T6_FOOT_BOTTOM, width: 1500, height: T6_FOOT_H, background: footBg, transform: 'rotate(-3deg)', transformOrigin: 'bottom left', display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', alignItems: 'center', padding: '0 290px' }}>
        <div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 10, letterSpacing: 1.5, color: pc(parts, 't6VenueTagColor', palette.accent), opacity: 0.85 }}>{pt(parts, 't6VenueTag', 'VENUE')}</div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 22, letterSpacing: 1.5, color: pc(parts, 'subColor', footInk), marginTop: 2 }}>{match.venue.toUpperCase()}</div>
        </div>
        <div style={{ textAlign: 'center' }}>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 10, letterSpacing: 1.5, color: pc(parts, 'roundColor', palette.accent), opacity: 0.85 }}>{match.competition} · {match.round}</div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 24, letterSpacing: 1.5, color: pc(parts, 't6WhenColor', footInk), marginTop: 2 }}>{match.date.toUpperCase()} · {match.time}</div>
        </div>
        <CreditMark ink={palette.ink} h={CREDIT_H} />
      </div>
      <GrainSVG opacity={0.35} id="g6" />
    </LayerRoot>
  )
}

const T6_SLAB = 'Title slab', T6_CREST = 'Crest and photo', T6_ROWS = 'Player rows', T6_FOOT = 'Footer slab'
registerParts({
  T6: [
    colorPart('headerBg', 'Title slab', T6_SLAB, (p) => p.accent),
    textPart('title1', 'Title words', T6_SLAB, () => '1ST XI'),
    colorPart('title1Color', 'Title colour', T6_SLAB, (p) => p.primary),
    colorPart('t6DateColor', 'Date beside the title', T6_SLAB, (p) => p.primary),
    textPart('t6Vs', 'Word between the crests', T6_SLAB, () => 'v'),
    colorPart('t6VsColor', 'Word between the crests colour', T6_SLAB, (p) => p.primary),
    textPart('t6Tag', 'Small tag over the crest', T6_CREST, () => '// 1ST XI'),
    colorPart('t6TagColor', 'Small tag colour', T6_CREST, (p) => p.accent),
    colorPart('clubColor', 'Club name', T6_CREST, (p) => p.ink),
    colorPart('photoBg', 'Photo backdrop', T6_CREST, null, { autoLabel: 'None' }),
    colorPart('numColor', 'Row number', T6_ROWS, (p) => p.accent),
    colorPart('firstColor', 'First name', T6_ROWS, (p) => p.ink),
    colorPart('nameColor', 'Surname', T6_ROWS, (p) => p.ink),
    colorPart('dividerColor', 'Row dividers', T6_ROWS, (p) => p.ink),
    colorPart('badgeBg', 'Captain and keeper tag', T6_ROWS, (p) => p.accent),
    colorPart('badgeColor', 'Captain and keeper tag text', T6_ROWS, (p) => p.primary),
    colorPart('footerBg', 'Footer slab', T6_FOOT, (p) => p.secondary),
    textPart('t6VenueTag', 'Venue label', T6_FOOT, () => 'VENUE'),
    colorPart('t6VenueTagColor', 'Venue label colour', T6_FOOT, (p) => p.accent),
    colorPart('subColor', 'Venue', T6_FOOT, (p) => p.ink),
    colorPart('roundColor', 'Competition and round', T6_FOOT, (p) => p.accent),
    colorPart('t6WhenColor', 'Date and time', T6_FOOT, (p) => p.ink),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// TEMPLATE 7 — Milestone spotlight
// ─────────────────────────────────────────────────────────────────────────────
// T7's sponsor slot: a card on top of the roster band, spanning the post's
// width. The band is now its natural height at the square (222, down from 270:
// four rows of names never filled the old one) and takes less of a taller post
// than it used to, so the slot does not squeeze the cut-out.
const T7_BAND_H = (height) => grow(height, 222, 0.18)
export const SLOT_T7 = (width = 1080, height = 1080, count = 3) => {
  const A = aspectOf(width, height)
  const h = pick(A, { square: 108, portrait: 116, story: 132 })
  const w = count <= 1 ? 460 : count === 2 ? 720 : width - 80
  return { x: Math.round((width - w) / 2), y: height - T7_BAND_H(height) - 14 - h, w, h, pad: 8, gap: 24, panel: 'light' }
}

export function T7_CaptainSpotlight({ width = 1080, height = 1080, team, opponent, match, players, palette, milestone, heroImage, parts }) {
  const player = milestone?.player || featuredOf(players)
  const value = milestone?.value || '1ST'
  const unit = milestone?.unit || 'XI'
  const reason = milestone?.reason || 'NAMED IN THE STARTING XI'
  const detail = milestone?.detail || `${player?.roleLong || ''}`
  const rest = players.slice(0, LINEUP_MAX).filter(p => p !== player)
  const hasHead = !!(player && player.headshot)
  const A = aspectOf(width, height)
  // ── T7 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // The square is a number, a cut-out and a roster band. Reflowed, the left
  // column stayed pinned to the top and left 400px of dead air above the band —
  // so it is a distributed column now: the milestone number holds the top, the
  // player's name sits just above the band, and the gap between them is the
  // design rather than a leftover. The band takes a share of the height, the
  // number steps up, and the cut-out keeps standing on the band's own edge.
  // The roster band takes less of a taller post than it did, because the
  // sponsor slot now sits on top of it. The slot is the SAME function the
  // editor places the grid with, and the cut-out and the left column both stop
  // at its top edge.
  const bandH = T7_BAND_H(height)
  const slot = SLOT_T7(width, height)
  const slotGap = 14
  const valueSize = pick(A, { square: 320, portrait: 360, story: 420 })
  const lastSize = pick(A, { square: 76, portrait: 88, story: 104 })
  // The roster band: text on it follows the band's colour once the club has set it.
  const bandBg = pc(parts, 'footerBg', palette.primary)
  const bandInk = partPicked(parts, 'footerBg') ? inkOn(bandBg) : palette.ink
  const tagBg = pc(parts, 't7TagBg', palette.accent)
  const texture = usePostLook().texture !== false
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      background: `linear-gradient(135deg, ${palette.primary} 0%, ${palette.secondary} 100%)`,
      color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      <Halftone color={palette.ink} opacity={0.06} size={11} />
      <Stripes color={palette.accent} opacity={0.04} gap={26} angle={-22} />
      {texture ? <div style={{ position: 'absolute', right: -40, top: share(height, -50), fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: share(height, 720), lineHeight: 0.8, color: palette.accent, opacity: 0.08, letterSpacing: -16, userSelect: 'none' }}>{value}</div> : null}
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, padding: '28px 40px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', zIndex: 4 }}>
        <div><div style={{ display: 'inline-block', padding: '5px 12px', background: tagBg, color: pc(parts, 't7TagColor', partPicked(parts, 't7TagBg') ? inkOn(tagBg) : palette.primary), fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 16, letterSpacing: 3 }}>{pt(parts, 't7Tag', '★ MILESTONE')}</div></div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <ClubLogo src={team.logo} monogram={team.monogram} color={palette.ink} size={82} shape="shield" />
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 18, opacity: 0.7, color: pc(parts, 't7VsColor', undefined) }}>{pt(parts, 't7Vs', 'VS')}</div>
          <ClubLogo src={opponent.logo} monogram={opponent.monogram} color={palette.ink} size={82} shape="shield" />
        </div>
      </div>
      {/* Bottom-anchored: identical at 1080, and the cutout keeps standing on
          the same line rather than floating with a gap beneath it. */}
      <div style={{ position: 'absolute', right: 0, top: 60, width: 540, bottom: height - slot.y + slotGap, display: 'grid', placeItems: 'end center', overflow: 'hidden', background: pc(parts, 'photoBg', undefined) }}>
        {(heroImage || hasHead) ? (
          // The cut-out is exactly its box tall, so it stops at the sponsor
          // slot. (It used to be 60 taller than its box and was clipped by it,
          // which put a picture's bounds under the slot.) Derived from the
          // canvas rather than fixed, or a taller post just grows the box and
          // leaves dead air above a photo that never followed it.
          <img src={heroImage || heroSrcOf(player)} alt={player.last} style={{ height: slot.y - slotGap - 60, width: 'auto', objectFit: 'contain', objectPosition: 'bottom', filter: `drop-shadow(0 40px 80px ${palette.primary}ee)` }} />
        ) : (
          <img src={team.logo} alt={team.short} style={{ width: 380, height: 380, objectFit: 'contain', marginBottom: 40 }} />
        )}
      </div>
      {/* The figure and the name take the column between the header and the
          band on a taller post. The square keeps its natural-height stack —
          `space-between` in a box taller than the content pushes the two apart,
          which is a changed square however well it reads at 4:5. */}
      <div style={{
        position: 'absolute', left: 40, top: 96, width: 540, zIndex: 3,
        ...(A === 'square' ? null : { bottom: height - slot.y + slotGap, justifyContent: 'space-between' }),
        display: 'flex', flexDirection: 'column',
      }}>
        <div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 14, letterSpacing: 3, color: pc(parts, 't7ReasonColor', palette.accent), marginBottom: 10 }}>// {reason}</div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: valueSize, lineHeight: 0.82, color: pc(parts, 'statColor', palette.ink), letterSpacing: -8 }}>{value}</div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: Math.round(valueSize / 4), letterSpacing: 2, color: pc(parts, 't7UnitColor', palette.accent), lineHeight: 1, marginTop: -8 }}>{unit}</div>
        </div>
        <div style={{ marginTop: 22, paddingTop: 16, borderTop: `2px solid ${pc(parts, 't7RuleColor', palette.accent)}` }}>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 32, letterSpacing: 1, color: pc(parts, 't7HeroFirstColor', palette.ink), opacity: 0.78, lineHeight: 1 }}>{(player?.first || '').toUpperCase()}</div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: lastSize, letterSpacing: -1, color: pc(parts, 't7HeroNameColor', palette.ink), lineHeight: 0.9, marginTop: 2 }}>{player?.last || ''}</div>
          {detail && <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 13, letterSpacing: 1.2, color: pc(parts, 't7DetailColor', palette.ink), opacity: 0.7, marginTop: 10, lineHeight: 1.4 }}>{detail}</div>}
        </div>
      </div>
      <div style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: bandH, background: bandBg, borderTop: `3px solid ${pc(parts, 'footerRule', palette.accent)}`, padding: A === 'square' ? '18px 40px' : '18px 40px 26px', zIndex: 3, display: 'flex', flexDirection: 'column' }}>
        <div style={{ flexShrink: 0, display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12, letterSpacing: 2, color: pc(parts, 't7JoinedColor', palette.accent) }}>{pt(parts, 't7Joined', '// JOINED BY THE XI')}</div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12, letterSpacing: 1.5, color: pc(parts, 'roundColor', bandInk), opacity: 0.6 }}>{[realComp(match), match.venue.toUpperCase(), match.date, match.time].filter(Boolean).join(' · ')}</div>
        </div>
        {/* Equal rows filling the band on a taller post; the square keeps its
            natural-height grid, since stretching it spreads the names apart. */}
        <div style={{ ...(A === 'square' ? null : { flex: 1, minHeight: 0, gridTemplateRows: `repeat(${Math.ceil(rest.length / 3) || 1}, 1fr)` }), display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 4, columnGap: 24 }}>
          {rest.map((p, i) => {
            const chip = p.captain ? 'C' : p.viceCaptain ? 'VC' : p.keeper ? 'WK' : null
            return (
              <div key={i} style={{ display: 'flex', alignItems: 'baseline', gap: 8, fontFamily: "var(--social-display-font, 'Anton', sans-serif)", lineHeight: 1.1, color: pc(parts, 'nameColor', bandInk), borderBottom: `1px solid ${pc(parts, 'dividerColor', bandInk)}${partPicked(parts, 'dividerColor') ? '' : '1c'}`, paddingBottom: 5, whiteSpace: 'nowrap', overflow: 'hidden' }}>
                <span style={{ color: pc(parts, 'numColor', palette.accent), fontSize: 13, opacity: 0.85, width: 22 }}>{String(i + 1).padStart(2, '0')}</span>
                <span style={{ fontSize: 16, opacity: 0.6, fontWeight: 300, color: pc(parts, 'firstColor', undefined) }}>{p.first[0]}.</span>
                <span style={{ fontSize: 22, overflow: 'hidden', textOverflow: 'ellipsis', flex: 1 }}>{p.last}</span>
                {chip && <RoleChip kind={chip} accent={pc(parts, 'badgeBg', palette.accent)} ink={pc(parts, 'badgeColor', palette.primary)} />}
              </div>
            )
          })}
        </div>
      </div>
      <GrainSVG opacity={0.32} id="g7" />
    </LayerRoot>
  )
}

const T7_TOP = 'Top of the post', T7_FIG = 'Milestone and player', T7_ROSTER = 'Roster band'
registerParts({
  T7: [
    colorPart('t7TagBg', 'Milestone tag', T7_TOP, (p) => p.accent),
    textPart('t7Tag', 'Milestone tag words', T7_TOP, () => '★ MILESTONE'),
    colorPart('t7TagColor', 'Milestone tag text', T7_TOP, (p) => p.primary),
    textPart('t7Vs', 'Word between the crests', T7_TOP, () => 'VS'),
    colorPart('t7VsColor', 'Word between the crests colour', T7_TOP, (p) => p.ink),
    colorPart('photoBg', 'Photo backdrop', T7_FIG, null, { autoLabel: 'None' }),
    colorPart('t7ReasonColor', 'Reason line', T7_FIG, (p) => p.accent),
    colorPart('statColor', 'Milestone number', T7_FIG, (p) => p.ink),
    colorPart('t7UnitColor', 'Milestone unit', T7_FIG, (p) => p.accent),
    colorPart('t7RuleColor', 'Line above the name', T7_FIG, (p) => p.accent),
    colorPart('t7HeroFirstColor', 'Player first name', T7_FIG, (p) => p.ink),
    colorPart('t7HeroNameColor', 'Player surname', T7_FIG, (p) => p.ink),
    colorPart('t7DetailColor', 'Player detail line', T7_FIG, (p) => p.ink),
    colorPart('footerBg', 'Roster band', T7_ROSTER, (p) => p.primary),
    colorPart('footerRule', 'Line over the band', T7_ROSTER, (p) => p.accent),
    textPart('t7Joined', 'Band heading words', T7_ROSTER, () => '// JOINED BY THE XI'),
    colorPart('t7JoinedColor', 'Band heading colour', T7_ROSTER, (p) => p.accent),
    colorPart('roundColor', 'Match line', T7_ROSTER, (p) => p.ink),
    colorPart('numColor', 'Row number', T7_ROSTER, (p) => p.accent),
    colorPart('firstColor', 'First initial', T7_ROSTER, (p) => p.ink),
    colorPart('nameColor', 'Surname', T7_ROSTER, (p) => p.ink),
    colorPart('dividerColor', 'Row dividers', T7_ROSTER, (p) => p.ink),
    colorPart('badgeBg', 'Captain and keeper tag', T7_ROSTER, (p) => p.accent),
    colorPart('badgeColor', 'Captain and keeper tag text', T7_ROSTER, (p) => p.primary),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// TEMPLATE 8 — Asymmetric mosaic
// ─────────────────────────────────────────────────────────────────────────────
// T8's sponsor slot is the middle of the foot row, between the BAT/BOWL/AR key
// (ends about x=200) and the credit mark (starts about x=1000). The tile grid
// stops above the row, so the slot never sits on a tile.
const T8_BAND = (A) => pick(A, { square: 124, portrait: 130, story: 144 })
export const SLOT_T8 = (width = 1080, height = 1080) => {
  const A = aspectOf(width, height)
  const band = T8_BAND(A)
  const h = band - 20
  const w = 620
  return { x: Math.round((width - w) / 2), y: height - band + 10, w, h, pad: 6, gap: 20, panel: 'light' }
}

export function T8_Mosaic({ width = 1080, height = 1080, team, opponent, match, players, palette, headline, featuredIdx = 0, parts }) {
  const texture = usePostLook().texture !== false
  const playersXI = players.slice(0, LINEUP_MAX)
  const featuredP = playersXI[featuredIdx] || playersXI.find(p => p.captain) || playersXI[0]
  const rest = playersXI.filter(p => p !== featuredP)
  // featuredP is undefined when no players are picked yet (the empty initial
  // state) — drop the empty slot so the grid renders nothing instead of
  // dereferencing an undefined player below.
  const P = [featuredP, ...rest].filter(Boolean)
  const ROLE_BG = { BAT: pc(parts, 't8BatBg', palette.accent), BOWL: pc(parts, 't8BowlBg', palette.ink), AR: pc(parts, 't8ArBg', palette.secondary), WK: pc(parts, 't8WkBg', palette.primary) }
  // The text and name strip on a tile follow its colour once the club has set that tile's colour.
  const ROLE_INK = {
    BAT: partPicked(parts, 't8BatBg') ? inkOn(ROLE_BG.BAT) : palette.primary,
    BOWL: partPicked(parts, 't8BowlBg') ? inkOn(ROLE_BG.BOWL) : palette.primary,
    AR: partPicked(parts, 't8ArBg') ? inkOn(ROLE_BG.AR) : palette.ink,
    WK: partPicked(parts, 't8WkBg') ? inkOn(ROLE_BG.WK) : palette.ink,
  }
  const infoBg = pc(parts, 't8InfoBg', palette.secondary)
  const infoInk = partPicked(parts, 't8InfoBg') ? inkOn(infoBg) : palette.ink
  const A = aspectOf(width, height)
  // ── T8 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // A tile is only a tile while it is roughly square. The square is 5 across;
  // portrait and story are 4 across (250 wide), so a taller post gives each
  // tile height rather than a hairline column of them.
  // The grid is sized to the squad. It used to be 4 rows (5x4 on the square and
  // portrait, 4x6 on a story) however many players were picked, and an XI plus
  // the 2x2 feature only ever fills 3 rows of 5 or 4 of 4, so the last rows were
  // dead air at the bottom of the post (about 500px of it on a story). Now the
  // rows are what the squad needs, never fewer than the floor below, and the
  // tiles grow into the room: that room is where the sponsor slot's row lives.
  const cols = pick(A, { square: 5, portrait: 4, story: 4 })
  const needRows = Math.ceil((P.length + 3) / cols)
  const rows = Math.max(needRows, pick(A, { square: 3, portrait: 4, story: 4 }))
  // The foot of the post is one row: the BAT/BOWL/AR key at the left, the credit
  // at the right and the sponsor slot between them. The tile grid stops above it.
  const band = T8_BAND(A)
  const slot = SLOT_T8(width, height)
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      background: palette.primary, color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      <Halftone color={palette.ink} opacity={0.05} size={9} />
      {texture ? <div style={{ position: 'absolute', left: 0, right: 0, top: 0, height: 220, overflow: 'hidden' }}>
        <div style={{ position: 'absolute', left: -40, top: -40, fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 280, lineHeight: 0.8, color: palette.ink, opacity: 0.07, letterSpacing: -6, userSelect: 'none' }}>THE XI</div>
      </div> : null}
      <div style={{ position: 'relative', padding: '36px 36px 18px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', zIndex: 2 }}>
        <div>
          <FitLine size={12} style={{ fontFamily: "'JetBrains Mono', monospace", letterSpacing: 2, color: pc(parts, 't8EyebrowColor', palette.accent), marginBottom: 6, maxWidth: 560 }}>// {(headline || 'STARTING XI').toUpperCase()} · {match.competition}</FitLine>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 60, lineHeight: 0.9, color: pc(parts, 'clubColor', palette.ink), letterSpacing: -1 }}>
            {team.name} <span style={{ color: pc(parts, 't8VsColor', palette.accent) }}>{pt(parts, 't8Vs', 'v')}</span> {opponent.name}
          </div>
        </div>
        <ClubLogo src={team.logo} monogram={team.monogram} color={palette.ink} size={104} shape="shield" />
      </div>
      <div style={{ margin: '0 36px', padding: '14px 18px', background: infoBg, borderLeft: `3px solid ${pc(parts, 't8InfoRule', palette.accent)}`, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 18, position: 'relative', zIndex: 2 }}>
        <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 22, letterSpacing: 1, color: pc(parts, 'roundColor', infoInk) }}>{match.round}</div>
        <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 22, letterSpacing: 1, color: pc(parts, 't8DateColor', palette.accent) }}>{match.date}</div>
        <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 13, letterSpacing: 1.5, color: pc(parts, 'subColor', infoInk), opacity: 0.85 }}>{match.time}</div>
        <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 13, letterSpacing: 1.5, color: pc(parts, 'subColor', infoInk), opacity: 0.85 }}>{match.venue.toUpperCase()}</div>
      </div>
      <div style={{ position: 'absolute', left: 28, right: 28, top: pick(A, { square: 280, portrait: 300, story: 330 }), bottom: band + 4, display: 'grid', gridTemplateColumns: `repeat(${cols}, 1fr)`, gridTemplateRows: `repeat(${rows}, 1fr)`, gap: 10 }}>
        {P.map((p, i) => {
          const isFeatured = i === 0
          const role = p.role || 'BAT'
          const bg = ROLE_BG[role] || ROLE_BG.BAT
          const ink = ROLE_INK[role] || ROLE_INK.BAT
          const chip = p.captain ? 'C' : p.viceCaptain ? 'VC' : p.keeper ? 'WK' : null
          return (
            <div key={i} style={{
              gridColumn: isFeatured ? 'span 2' : 'span 1',
              gridRow: isFeatured ? 'span 2' : 'span 1',
              background: bg, color: ink,
              position: 'relative', overflow: 'hidden',
              display: 'flex', flexDirection: 'column',
              border: `1.5px solid ${pc(parts, 'cardBorder', palette.ink)}${partPicked(parts, 'cardBorder') ? '' : '1a'}`,
            }}>
              <div style={{ flex: 1, position: 'relative', display: 'grid', placeItems: 'center', background: pc(parts, 'photoBg', `linear-gradient(180deg, ${bg} 0%, ${palette.primary}aa 100%)`), overflow: 'hidden' }}>
                {p.headshot ? (
                  <img src={p.headshot} alt={p.last} style={{ height: '85%', width: '85%', objectFit: 'contain', objectPosition: 'center bottom' }} />
                ) : (
                  <img src={team.logo} alt={team.short} style={{ width: isFeatured ? 200 : 80, height: isFeatured ? 200 : 80, objectFit: 'contain', opacity: 0.85 }} />
                )}
                <div style={{ position: 'absolute', top: 6, left: 6, fontFamily: "'JetBrains Mono', monospace", fontSize: 10, letterSpacing: 1.5, color: pc(parts, 'numColor', ink), opacity: 0.7 }}>#{String(i + 1).padStart(2, '0')}</div>
                {chip && <div style={{ position: 'absolute', top: 6, right: 6 }}><RoleChip kind={chip} accent={pc(parts, 'badgeBg', palette.accent)} ink={pc(parts, 'badgeColor', palette.primary)} /></div>}
                {p.milestone && <div style={{ position: 'absolute', left: 6, bottom: 6, zIndex: 2 }}><MilestoneBadge m={p.milestone} compact={!isFeatured} /></div>}
              </div>
              <FitLine size={isFeatured ? 32 : 14} style={{ padding: isFeatured ? '10px 12px' : '5px 8px', background: pc(parts, 'bandBg', ink), color: pc(parts, 'nameColor', partPicked(parts, 'bandBg') ? inkOn(pc(parts, 'bandBg', ink)) : bg), fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 0.5, lineHeight: 1 }}>{p.last}</FitLine>
            </div>
          )
        })}
      </div>
      <div style={{ position: 'absolute', left: 36, right: 36, bottom: 0, height: band, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ display: 'flex', gap: 14, alignItems: 'center' }}>
          {[['BAT', ROLE_BG.BAT], ['BOWL', ROLE_BG.BOWL], ['AR', ROLE_BG.AR]].map(([lbl, clr]) => (
            <div key={lbl} style={{ display: 'flex', alignItems: 'center', gap: 6, fontFamily: "'JetBrains Mono', monospace", fontSize: 11, letterSpacing: 1.5, color: pc(parts, 't8LegendColor', palette.ink), opacity: 0.7 }}>
              <span style={{ width: 14, height: 14, background: clr, border: lbl === 'AR' ? `1px solid ${palette.ink}55` : 'none', display: 'inline-block' }} /> {pt(parts, { BAT: 't8LegBat', BOWL: 't8LegBowl', AR: 't8LegAr' }[lbl], lbl)}
            </div>
          ))}
        </div>
        <CreditMark ink={palette.ink} h={CREDIT_H} />
      </div>
      <GrainSVG opacity={0.28} id="g8" />
    </LayerRoot>
  )
}

const T8_HEAD = 'Heading', T8_INFO = 'Match bar', T8_TILES = 'Player tiles', T8_KEY = 'Key along the foot'
registerParts({
  T8: [
    colorPart('t8EyebrowColor', 'Small line over the title', T8_HEAD, (p) => p.accent),
    colorPart('clubColor', 'Club names', T8_HEAD, (p) => p.ink),
    textPart('t8Vs', 'Word between the clubs', T8_HEAD, () => 'v'),
    colorPart('t8VsColor', 'Word between the clubs colour', T8_HEAD, (p) => p.accent),
    colorPart('t8InfoBg', 'Match bar', T8_INFO, (p) => p.secondary),
    colorPart('t8InfoRule', 'Match bar edge line', T8_INFO, (p) => p.accent),
    colorPart('roundColor', 'Round', T8_INFO, (p) => p.ink),
    colorPart('t8DateColor', 'Date', T8_INFO, (p) => p.accent),
    colorPart('subColor', 'Time and ground', T8_INFO, (p) => p.ink),
    colorPart('t8BatBg', 'Batter tile', T8_TILES, (p) => p.accent),
    colorPart('t8BowlBg', 'Bowler tile', T8_TILES, (p) => p.ink),
    colorPart('t8ArBg', 'All-rounder tile', T8_TILES, (p) => p.secondary),
    colorPart('t8WkBg', 'Keeper tile', T8_TILES, (p) => p.primary),
    colorPart('photoBg', 'Photo backdrop', T8_TILES, null, { autoLabel: 'Tile colour' }),
    colorPart('cardBorder', 'Tile outline', T8_TILES, (p) => p.ink),
    colorPart('numColor', 'Tile number', T8_TILES, (p) => p.ink),
    colorPart('bandBg', 'Name strip', T8_TILES, (p) => p.primary),
    colorPart('nameColor', 'Surname', T8_TILES, (p) => p.accent),
    colorPart('badgeBg', 'Captain and keeper tag', T8_TILES, (p) => p.accent),
    colorPart('badgeColor', 'Captain and keeper tag text', T8_TILES, (p) => p.primary),
    colorPart('t8LegendColor', 'Key text', T8_KEY, (p) => p.ink),
    textPart('t8LegBat', 'Key word for batters', T8_KEY, () => 'BAT'),
    textPart('t8LegBowl', 'Key word for bowlers', T8_KEY, () => 'BOWL'),
    textPart('t8LegAr', 'Key word for all-rounders', T8_KEY, () => 'AR'),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// TEMPLATE 9 — Festival flyer
// ─────────────────────────────────────────────────────────────────────────────
// T9's sponsor slot: a card across the foot of the poster, just above the date
// strip and inside the corner brackets (which sit at x 32 to 72, so the widest
// card stops short of them). The billing is centred in the room above it.
const T9_FOOT_H = 106
export const SLOT_T9 = (width = 1080, height = 1080, count = 3) => {
  const A = aspectOf(width, height)
  const h = pick(A, { square: 100, portrait: 108, story: 124 })
  const w = count <= 1 ? 460 : count === 2 ? 720 : width - 192
  return { x: Math.round((width - w) / 2), y: height - T9_FOOT_H - 22 - h, w, h, pad: 8, gap: 24, panel: 'light' }
}

export function T9_Flyer({ width = 1080, height = 1080, team, opponent, match, players, palette, headline, parts }) {
  const texture = usePostLook().texture !== false
  const P = players.slice(0, LINEUP_MAX)
  const tier1 = P.slice(0, 2)
  const tier2 = P.slice(2, 5)
  // Everyone after the top five is the support act, however many that is.
  const tier3 = P.slice(5)
  const A = aspectOf(width, height)
  // ── T9 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // A gig poster: the billing IS the design, so a taller canvas is more room
  // for the names, not more white space around them. Each tier's type steps up
  // — and on a story the SUPPORT ACT RE-SETS, two names to a line instead of
  // three, so the billing is five lines rather than four and each name is half
  // as wide again. Spreading the same four lines down the panel was tried and
  // is worse: `space-evenly` puts 350px between tiers and the billing reads as
  // three unrelated lines rather than one block.
  const t1 = pick(A, { square: 108, portrait: 126, story: 150 })
  const t2 = pick(A, { square: 68, portrait: 80, story: 100 })
  const t3 = pick(A, { square: 40, portrait: 47, story: 72 })
  const tierGap = pick(A, { square: 1, portrait: 1.3, story: 1.8 })
  // Six support names (an eleven) set three to a line. More than that and a line
  // takes one more name, and the lines are balanced so a twelfth player never
  // sits alone on a line of his own.
  const bigSupport = tier3.length > 6
  const perLine = pick(A, { square: 3, portrait: 3, story: 2 }) + (bigSupport ? 1 : 0)
  // The sponsor slot sits between the billing and the date strip, inside the
  // corner brackets. The billing is centred in what is left above it.
  const slot = SLOT_T9(width, height)
  const t3Lines = []
  const t3Count = Math.ceil(tier3.length / perLine)
  if (bigSupport) {
    // As even as possible, the longer lines first (ten names on three lines: 4, 3, 3).
    let at = 0
    for (let l = 0; l < t3Count; l++) {
      const n = Math.floor(tier3.length / t3Count) + (l < tier3.length % t3Count ? 1 : 0)
      t3Lines.push(tier3.slice(at, at + n)); at += n
    }
  } else {
    for (let i = 0; i < tier3.length; i += perLine) t3Lines.push(tier3.slice(i, i + perLine))
  }
  // The sizes above carry two lines of support names on the square and three on
  // a story; every line past that steps the type down so the billing keeps fitting.
  const t3Base = pick(A, { square: 2, portrait: 2, story: 3 })
  const t3Size = t3Lines.length > t3Base ? Math.round(t3 * (t3Base + 0.5) / (t3Lines.length + 0.5)) : t3
  // The date strip is a band: its text follows the band's colour once the club has set it.
  const footBg = pc(parts, 'footerBg', palette.accent)
  const footInk = pc(parts, 't9FootInk', partPicked(parts, 'footerBg') ? inkOn(footBg) : palette.primary)
  const bracket = pc(parts, 't9BracketColor', palette.accent)
  const dot = pc(parts, 't9DotColor', palette.accent)
  const presents = pt(parts, 't9Presents', 'PRESENTS')
  const gates = pt(parts, 't9Gates', 'GATES')
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      display: 'flex', flexDirection: 'column',
      background: palette.primary, color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      <Halftone color={palette.ink} opacity={0.08} size={10} />
      <Stripes color={palette.accent} opacity={0.06} gap={20} angle={0} />
      {texture ? <div style={{ position: 'absolute', left: 0, right: 0, top: share(height, 130), textAlign: 'center', fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: share(height, 520), lineHeight: 0.8, color: palette.accent, opacity: 0.07, letterSpacing: -10, userSelect: 'none' }}>XI</div> : null}
      {[['left', 'top'], ['right', 'top'], ['left', 'bottom'], ['right', 'bottom']].map(([h, v], i) => (
        <div key={i} style={{
          position: 'absolute',
          [h]: 32, [v]: v === 'bottom' ? T9_FOOT_H + 16 : 32,
          width: 40, height: 40,
          borderTop: v === 'top' ? `3px solid ${bracket}` : undefined,
          borderBottom: v === 'bottom' ? `3px solid ${bracket}` : undefined,
          borderLeft: h === 'left' ? `3px solid ${bracket}` : undefined,
          borderRight: h === 'right' ? `3px solid ${bracket}` : undefined,
        }} />
      ))}
      <div style={{ flexShrink: 0, textAlign: 'center', padding: '44px 40px 12px', position: 'relative', zIndex: 2 }}>
        <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 13, letterSpacing: 4, color: pc(parts, 'roundColor', palette.accent), marginBottom: 14 }}>★ {match.competition} · {match.season}{presents ? ` · ${presents} ★` : ' ★'}</div>
        <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 20 }}>
          <ClubLogo src={team.logo} monogram={team.monogram} color={palette.ink} size={90} shape="shield" />
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 74, letterSpacing: 1, color: pc(parts, 'clubColor', palette.ink), lineHeight: 1 }}>{team.name}</div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 30, letterSpacing: 3, color: pc(parts, 't9VsColor', palette.accent), padding: '0 8px' }}>{pt(parts, 't9Vs', 'vs')}</div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 46, letterSpacing: 1, color: pc(parts, 'oppColor', palette.ink), lineHeight: 1, opacity: 0.85 }}>{opponent.name}</div>
          <ClubLogo src={opponent.logo} monogram={opponent.monogram} color={palette.ink} size={90} shape="shield" />
        </div>
      </div>
      <div style={{ flexShrink: 0, position: 'relative', zIndex: 2, display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 12, margin: '8px 0 16px', fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 18, letterSpacing: 6, color: pc(parts, 't9BannerColor', palette.accent) }}>
        <span style={{ flex: '0 1 180px', height: 2, background: pc(parts, 't9BannerRule', palette.accent), opacity: 0.5 }} />
        <span style={{ minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>★ ★ ★ {(headline || 'THE LINEUP').toUpperCase()} ★ ★ ★</span>
        <span style={{ flex: '0 1 180px', height: 2, background: pc(parts, 't9BannerRule', palette.accent), opacity: 0.5 }} />
      </div>
      <div style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column', justifyContent: 'center', position: 'relative', zIndex: 2, textAlign: 'center', padding: `0 40px ${height - slot.y + 14}px`, lineHeight: 0.88, fontFamily: "var(--social-display-font, 'Anton', sans-serif)", color: palette.ink, letterSpacing: -1 }}>
        {/* Fitted rather than set at a fixed size: two long surnames side by
            side already ran off the square, and giving the billing more room on
            a portrait poster would have made that worse rather than better. */}
        <AutoFitText max={t1} min={40} lines={1} pad={12} slack={0.04} measureDeps={[tier1.length, tier1.filter(p => p.milestone).length]}
          style={{ marginBottom: 6, lineHeight: 0.88, letterSpacing: -1, color: pc(parts, 't9Tier1Color', undefined) }}>
          <span style={{ whiteSpace: 'nowrap' }}>{tier1.map((p, i) => (
            <span key={i}>
              <span>{p.last}</span>{p.milestone && <MilestoneBadge m={p.milestone} em compact style={{ marginLeft: '0.18em', letterSpacing: 0.8 }} />}
              {i < tier1.length - 1 && <span style={{ color: dot, margin: '0 18px' }}>·</span>}
            </span>
          ))}</span>
        </AutoFitText>
        <AutoFitText max={t2} min={28} lines={1} pad={12} slack={0.04} measureDeps={[tier2.length, tier2.filter(p => p.milestone).length]}
          style={{ marginTop: Math.round(16 * tierGap), opacity: 0.95, lineHeight: 0.88, letterSpacing: -1, color: pc(parts, 't9Tier2Color', undefined) }}>
          <span style={{ whiteSpace: 'nowrap' }}>{tier2.map((p, i) => (
            <span key={i}>
              <span>{p.last}</span>{p.milestone && <MilestoneBadge m={p.milestone} em compact style={{ marginLeft: '0.18em', letterSpacing: 0.8 }} />}
              {i < tier2.length - 1 && <span style={{ color: dot, margin: '0 16px' }}>·</span>}
            </span>
          ))}</span>
        </AutoFitText>
        {/* One fitted block, so every support line shares one size and none
            breaks a surname at its hyphen on a narrow or story post. */}
        <AutoFitText max={t3Size} min={18} lines={1} slack={0.04} measureDeps={[t3Lines.length, tier3.length, tier3.filter(p => p.milestone).length]}
          style={{ marginTop: Math.round(18 * tierGap), opacity: 0.88, letterSpacing: 0, color: pc(parts, 't9Tier3Color', undefined) }}>
          {t3Lines.map((line, li) => (
            <div key={li} style={{ marginTop: li === 0 ? 0 : Math.round(6 * tierGap) }}>
              {line.map((p, i, arr) => (
                <span key={i}>
                  <span>{p.last}</span>{p.milestone && <MilestoneBadge m={p.milestone} em compact style={{ marginLeft: '0.18em', letterSpacing: 0.8 }} />}
                  {i < arr.length - 1 && <span style={{ color: dot, margin: '0 14px', opacity: 0.7 }}>·</span>}
                </span>
              ))}
            </div>
          ))}
        </AutoFitText>
      </div>
      <div style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: T9_FOOT_H, boxSizing: 'border-box', background: footBg, color: footInk, padding: '0 40px', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 40, letterSpacing: 1, lineHeight: 1, color: pc(parts, 't9DateColor', undefined) }}>{match.date}</div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12, letterSpacing: 1.5, marginTop: 4, color: pc(parts, 't9GatesColor', undefined) }}>{gates ? `${gates} ` : ''}{match.time}</div>
        </div>
        <div style={{ textAlign: 'center' }}>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 32, letterSpacing: 2, lineHeight: 1, color: pc(parts, 't9VenueColor', undefined) }}>{match.venue.toUpperCase()}</div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 11, letterSpacing: 1.5, marginTop: 4, color: pc(parts, 't9RoundColor', undefined) }}>{match.round}</div>
        </div>
        <CreditMark ink={palette.ink} h={CREDIT_H} />
      </div>
      <GrainSVG opacity={0.4} id="g9" />
    </LayerRoot>
  )
}

const T9_TOP = 'Top of the poster', T9_BILL = 'Billing', T9_FOOT = 'Date strip'
registerParts({
  T9: [
    colorPart('t9BracketColor', 'Corner brackets', T9_TOP, (p) => p.accent),
    colorPart('roundColor', 'Competition line', T9_TOP, (p) => p.accent),
    textPart('t9Presents', 'Word after the competition', T9_TOP, () => 'PRESENTS'),
    colorPart('clubColor', 'Club name', T9_TOP, (p) => p.ink),
    textPart('t9Vs', 'Word between the clubs', T9_TOP, () => 'vs'),
    colorPart('t9VsColor', 'Word between the clubs colour', T9_TOP, (p) => p.accent),
    colorPart('oppColor', 'Opposition name', T9_TOP, (p) => p.ink),
    colorPart('t9BannerColor', 'Headline line', T9_TOP, (p) => p.accent),
    colorPart('t9BannerRule', 'Lines beside the headline', T9_TOP, (p) => p.accent),
    colorPart('t9Tier1Color', 'Top billing names', T9_BILL, (p) => p.ink),
    colorPart('t9Tier2Color', 'Second billing names', T9_BILL, (p) => p.ink),
    colorPart('t9Tier3Color', 'Support act names', T9_BILL, (p) => p.ink),
    colorPart('t9DotColor', 'Dots between names', T9_BILL, (p) => p.accent),
    colorPart('footerBg', 'Date strip', T9_FOOT, (p) => p.accent),
    colorPart('t9FootInk', 'Date strip text', T9_FOOT, (p) => p.primary),
    colorPart('t9DateColor', 'Date', T9_FOOT, (p) => p.primary),
    textPart('t9Gates', 'Word before the time', T9_FOOT, () => 'GATES'),
    colorPart('t9GatesColor', 'Time line', T9_FOOT, (p) => p.primary),
    colorPart('t9VenueColor', 'Ground', T9_FOOT, (p) => p.primary),
    colorPart('t9RoundColor', 'Round', T9_FOOT, (p) => p.primary),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// TEMPLATE 10 — Match-day team sheet (full-bleed photo, torn sponsor strip)
// ─────────────────────────────────────────────────────────────────────────────

// A fixed profile for the torn-paper edge. Hand-written rather than generated,
// because a template re-renders on every keystroke and again inside the export
// clone — a Math.random() tear would move between the preview and the file.
// Each value is the height the tear reaches at that point, 0 (flat) to 1 (full).
const TORN_PROFILE = [
  0.62, 0.28, 0.74, 0.36, 0.90, 0.20, 0.55, 0.82, 0.30, 0.68, 0.42, 0.86,
  0.24, 0.60, 0.78, 0.34, 0.70, 0.46, 0.88, 0.26, 0.58, 0.80, 0.40, 0.66,
]

function TornEdge({ color = '#fff', height = 26, width = 1080, style = {} }) {
  const step = width / (TORN_PROFILE.length - 1)
  const pts = TORN_PROFILE.map((v, i) => `${(i * step).toFixed(1)},${(height * (1 - v)).toFixed(1)}`)
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} style={{ display: 'block', ...style }}>
      <path d={`M0,${height} L${pts.join(' L')} L${width},${height} Z`} fill={color} />
    </svg>
  )
}

// T10's sponsor slot lives IN the torn paper strip, between the competition
// text and the credit mark. The strip is paper (the club's ink colour), so the
// card is white on cream: a quiet frame that still backs the logos properly.
// Right edge: 44 page margin, a 40px credit mark and the strip's 22px gap.
const T10_TEAR_H = 26
const T10_STRIP_H = (A) => pick(A, { square: 124, portrait: 130, story: 144 })
export const SLOT_T10 = (width = 1080, height = 1080) => {
  const A = aspectOf(width, height)
  const strip = T10_STRIP_H(A)
  const h = strip - 24
  const w = 520
  return { x: width - 44 - 40 - 22 - w, y: height - strip + 12, w, h, pad: 6, gap: 20, panel: 'light' }
}

export function T10_TeamSheet({ width = 1080, height = 1080, team, opponent, match, players, palette, heroImage, headline, featuredId, heroFocus, markHero, watch, parts }) {
  const P = players.slice(0, LINEUP_MAX)
  const A = aspectOf(width, height)
  // ── T10 at 4:5 and 9:16 ───────────────────────────────────────────────────
  // A team sheet over a photo. The photo is the element that WANTS the extra
  // height — it is already a portrait crop on the square — so it takes its
  // share, the wordmark box above the names grows with it, and the names grow
  // too. Left alone the names spread themselves 60px apart down a story and
  // read as a list somebody forgot to finish.
  // Shrink the rows as the squad grows so a full 13 still fits the column.
  const base = P.length >= 15 ? 27 : P.length >= 14 ? 29 : P.length >= 13 ? 32 : P.length >= 12 ? 36 : P.length >= 11 ? 40 : P.length >= 9 ? 46 : 52
  const watchH = watchStripH((watch || []).length, A)
  const rowMax0 = Math.round(base * pick(A, { square: 1, portrait: 1.2, story: 1.55 }))
  const featured = featuredOf(players, featuredId)
  const photo = heroImage || heroSrcOf(featured)
  // The strip is the club's ink colour (off-white on every built-in palette),
  // so it reads as the reference's cream paper without hardcoding a hue that
  // would fight a club's own colours.
  // The strip's text follows the paper's colour once the club has set that.
  const paper = pc(parts, 'footerBg', palette.ink)
  const paperInk = pc(parts, 't10StripInk', partPicked(parts, 'footerBg') ? inkOn(paper) : palette.primary)
  // The torn strip IS the sponsor slot's home. It used to be a decoration
  // (crests, competition, credit) that reserved nothing, so a sponsor grid sat
  // on the names or on the strip's own text. Now the strip is taller, the
  // competition text takes two lines in a narrower column, and a spacer the
  // slot's width keeps the middle of the strip clear for the grid.
  const slot = SLOT_T10(width, height)
  const STRIP_H = T10_STRIP_H(A)
  const TEAR_H = T10_TEAR_H
  // The photo is deliberately SMALLER than the canvas. objectFit:cover scales
  // an image to fill its box, so a box the full height of the post renders a
  // headshot at 1080px tall and turns a face into a billboard — narrowing the
  // box only crops it, it does not shrink it. Reducing the HEIGHT is what
  // reduces the picture. It sits on the strip, so its bottom edge is hidden
  // under the paper and only the top needs feathering.
  const PHOTO_W = 600
  const PHOTO_H = share(height, 780)
  const HEAD_TOP = share(height, 96)
  const HEAD_H = share(height, 232)
  // The names run from under the wordmark to just above the torn edge. The
  // watch strip takes its room off the foot of that run, and the rows (natural
  // height, so their sum is the run) shrink by the same share.
  const namesTop = HEAD_TOP + HEAD_H + 20
  const namesBottom = STRIP_H + TEAR_H + 34
  const namesRun = height - namesTop - namesBottom
  const stripGap = watchH ? 12 : 0
  const rowMax = watchH ? Math.max(15, Math.floor(rowMax0 * Math.max(0.5, (namesRun - watchH - stripGap) / namesRun))) : rowMax0
  const meta = [match.date, match.time].filter(Boolean).join('  ·  ')
  const fixture = [team.short || team.name, opponent.short || opponent.name].filter(Boolean).join(' V ').toUpperCase()
  const comp = [match.competition, match.round].filter(Boolean).join('  ·  ').toUpperCase()
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      background: `linear-gradient(160deg, ${palette.secondary} 0%, ${palette.primary} 70%)`,
      color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      {/* Photo sits on the right two-thirds and bleeds behind everything, with
          the left edge faded out so the names always have something to sit on.
          A club with no hero photo and no headshot gets the gradient and the
          crest instead of a broken image. */}
      <div style={{ position: 'absolute', right: 0, bottom: STRIP_H, width: PHOTO_W, height: PHOTO_H, overflow: 'hidden' }}>
        {partPicked(parts, 'photoBg') ? <div style={{
          position: 'absolute', inset: 0, background: pc(parts, 'photoBg', undefined),
          WebkitMaskImage: 'linear-gradient(180deg, transparent 0%, #000 26%)',
          maskImage: 'linear-gradient(180deg, transparent 0%, #000 26%)',
        }} /> : null}
        {photo
          ? <img src={photo} alt={featured ? `${featured.first} ${featured.last}` : (team.short || 'team')}
              style={{
                position: 'absolute', inset: 0, width: '100%', height: '100%',
                objectFit: 'cover', ...heroFocusStyle(heroFocus),
                filter: 'saturate(0.92) contrast(1.06)',
                // The photo stops short of the top edge, so it is FEATHERED
                // rather than washed out with a colour. A colour overlay has to
                // match whatever is behind it, and what is behind it here is a
                // two-colour gradient — on a palette whose two colours differ
                // much at all, that leaves a visible seam across the post. A
                // mask has nothing to match. Its bottom edge needs none of
                // this: it sits under the paper strip.
                WebkitMaskImage: 'linear-gradient(180deg, transparent 0%, #000 26%)',
                maskImage: 'linear-gradient(180deg, transparent 0%, #000 26%)',
              }} />
          : team.logo
            ? <img src={team.logo} alt={team.short || 'club'}
                style={{ position: 'absolute', right: 40, top: 120, width: 380, height: 380, objectFit: 'contain', opacity: 0.16 }} />
            : <div style={{
                position: 'absolute', left: 0, right: 0, top: 150, textAlign: 'center',
                fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 170,
                lineHeight: 1, letterSpacing: -6, color: palette.ink, opacity: 0.07,
              }}>{team.monogram || (team.short || team.name || '').slice(0, 3).toUpperCase()}</div>}
      </div>
      {/* The wash the names sit on. It spans the WHOLE canvas rather than the
          photo's box: starting it at the box's own left edge painted a hard
          vertical line wherever the canvas gradient behind it was not already
          this colour. It has to clear the subject too — a face sits around the
          middle of the photo, and carrying the wash that far across leaves it
          muddy — so it is heavy only where the names actually are. */}
      <div style={{
        position: 'absolute', inset: 0,
        // Solid until past the photo's own left edge (600px in from the right,
        // so 44.4% across) — anything less and that edge shows through as a
        // faint vertical line down the post. It clears the subject by 77%.
        background: `linear-gradient(90deg, ${palette.primary} 0%, ${palette.primary} 46%, ${palette.primary}e6 51%, ${palette.primary}99 58%, ${palette.primary}40 67%, transparent 77%)`,
      }} />
      <div style={{
        position: 'absolute', left: 0, right: 0, top: 0, height: 200,
        background: `linear-gradient(180deg, ${palette.primary}cc 0%, transparent 100%)`,
      }} />
      <div style={{
        position: 'absolute', left: 0, right: 0, bottom: 0, height: 320,
        background: `linear-gradient(0deg, ${palette.primary}dd 0%, transparent 100%)`,
      }} />
      <Halftone color={palette.ink} opacity={0.06} size={10} />
      <Stripes color={palette.ink} opacity={0.035} gap={26} angle={-24} />

      {/* Top meta rail — dates, the fixture, the ground. */}
      <div style={{
        position: 'absolute', left: 44, right: 44, top: 34, zIndex: 4,
        display: 'flex', alignItems: 'center', gap: 20,
        fontFamily: "'JetBrains Mono', monospace", letterSpacing: 2.2,
        color: palette.ink, opacity: 0.88, textTransform: 'uppercase',
      }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <AutoFitText text={meta || 'MATCH DAY'} max={13} min={8} lines={1} slack={EXPORT_SLACK} style={{ letterSpacing: 2.2, color: pc(parts, 'roundColor', undefined) }} />
        </div>
        <div style={{ flex: 1.3, minWidth: 0, textAlign: 'center' }}>
          <AutoFitText text={fixture} max={13} min={8} lines={1} slack={EXPORT_SLACK} style={{ letterSpacing: 2.2, textAlign: 'center', color: pc(parts, 'clubColor', undefined) }} />
        </div>
        <div style={{ flex: 1, minWidth: 0, textAlign: 'right' }}>
          <AutoFitText text={(match.venue || '').toUpperCase()} max={13} min={8} lines={1} slack={EXPORT_SLACK} style={{ letterSpacing: 2.2, textAlign: 'right', color: pc(parts, 'subColor', undefined) }} />
        </div>
      </div>
      <div style={{ position: 'absolute', left: 44, right: 44, top: 66, height: 1, background: pc(parts, 'headerRule', palette.ink), opacity: partPicked(parts, 'headerRule') ? 1 : 0.22, zIndex: 4 }} />

      {/* The wordmark. Short headlines ("XI") fill the box; a long one wraps
          rather than shrinking to nothing. The clamp is 3 lines, not 2, because
          AutoFitText sizes to fit the BOX and the clamp then cuts whatever is
          left over — at 2 a three-line headline lost its last word to an
          ellipsis even though it had already been shrunk to fit. */}
      <div style={{ position: 'absolute', left: 42, top: HEAD_TOP, width: 500, height: HEAD_H, zIndex: 4 }}>
        <AutoFitText
          text={(headline || 'XI').toUpperCase()} max={230} min={52} lines={3} pad={10} slack={EXPORT_SLACK}
          style={{
            fontFamily: "var(--social-display-font, 'Anton', sans-serif)",
            lineHeight: 0.84, letterSpacing: -4, color: pc(parts, 'title1Color', palette.ink),
            textShadow: `0 18px 50px ${palette.primary}aa`,
          }} />
      </div>

      {/* The XI itself. */}
      <div style={{
        position: 'absolute', left: 44, top: namesTop, width: 560, bottom: namesBottom + (watchH ? watchH + stripGap : 0),
        zIndex: 4, display: 'flex', flexDirection: 'column',
        gap: 2, justifyContent: P.length >= 10 ? 'space-between' : 'flex-start',
      }}>
        {P.map((p, i) => {
          const chip = p.captain ? pt(parts, 't10CapMark', '(C)') : p.viceCaptain ? pt(parts, 't10ViceMark', '(VC)') : p.keeper ? pt(parts, 't10KeeperMark', '(WK)') : null
          const debutMark = pt(parts, 't10Debut', '(DEBUT)')
          return (
            <AutoFitText key={i} max={rowMax} min={15} lines={1} pad={8} measureDeps={[chip ? 1 : 0, p.debut ? 1 : 0, p.milestone ? 1 : 0]}
              style={{
                fontFamily: "var(--social-display-font, 'Anton', sans-serif)",
                lineHeight: 1.08, letterSpacing: 0.6, color: pc(parts, 'nameColor', palette.ink),
                textShadow: `0 6px 22px ${palette.primary}99`,
                ...heroRowMark(isHeroRow(p, featured, markHero), pc(parts, 't10MarkColor', palette.accent), { bleed: 12 }),
              }}>
              <span style={{ display: 'inline-flex', alignItems: 'baseline', gap: '0.3em', whiteSpace: 'nowrap' }}>
                <span>{`${p.first || ''} ${p.last || ''}`.trim().toUpperCase()}</span>
                {chip && <span style={{ color: pc(parts, 't10TagColor', palette.accent), fontSize: '0.62em', letterSpacing: 1 }}>{chip}</span>}
                {p.debut && debutMark && <span style={{ color: pc(parts, 't10TagColor', palette.accent), fontSize: '0.62em', letterSpacing: 1 }}>{debutMark}</span>}
                {p.milestone && <MilestoneBadge m={p.milestone} em compact />}
              </span>
            </AutoFitText>
          )
        })}
      </div>
      {watchStrip({ items: watch, A, ink: palette.ink, style: { position: 'absolute', left: 44, width: 560, bottom: namesBottom, zIndex: 4 } })}

      {/* Torn paper strip — crests, competition, credit. */}
      <div style={{ position: 'absolute', left: 0, right: 0, bottom: STRIP_H, zIndex: 5 }}>
        <TornEdge color={paper} height={TEAR_H} />
      </div>
      <div style={{
        position: 'absolute', left: 0, right: 0, bottom: 0, height: STRIP_H, zIndex: 5,
        background: paper, color: paperInk,
        display: 'flex', alignItems: 'center', gap: 22, padding: '0 44px',
      }}>
        <div style={{
          display: 'flex', alignItems: 'center', gap: 10, flexShrink: 0,
          background: pc(parts, 't10CrestBg', `${paperInk}14`), borderRadius: 10, padding: '8px 14px',
        }}>
          <ClubLogo src={team.logo} monogram={team.monogram} color={paperInk} size={54} shape="shield" />
          <ClubLogo src={opponent.logo} monogram={opponent.monogram} color={paperInk} size={54} shape="shield" />
        </div>
        {/* flex: 1 even with no competition, so the spacer and the credit stay
            where the slot's rectangle says they are. */}
        <div style={{ flex: 1, minWidth: 0 }}>
          {comp && (
            <>
              <AutoFitText text={comp} max={26} min={11} lines={2}
                style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 2, color: pc(parts, 't10CompColor', paperInk), lineHeight: 1 }} />
              {match.season && (
                <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 11, letterSpacing: 1.6, opacity: 0.6, marginTop: 4 }}>{match.season}</div>
              )}
            </>
          )}
        </div>
        {/* The sponsor grid is placed over this by the editor (SLOT_T10). */}
        <div aria-hidden="true" style={{ width: slot.w, height: 1, flexShrink: 0 }} />
        <div style={{ flexShrink: 0, marginLeft: 'auto' }}>
          <CreditMark ink={paperInk} h={CREDIT_H} />
        </div>
      </div>
      <GrainSVG opacity={0.4} id="g10" />
    </LayerRoot>
  )
}

const T10_RAIL = 'Top line', T10_NAMES = 'Headline and names', T10_STRIP = 'Paper strip'
registerParts({
  T10: [
    colorPart('roundColor', 'Date and time', T10_RAIL, (p) => p.ink),
    colorPart('clubColor', 'Fixture', T10_RAIL, (p) => p.ink),
    colorPart('subColor', 'Ground', T10_RAIL, (p) => p.ink),
    colorPart('headerRule', 'Line under the top line', T10_RAIL, (p) => p.ink),
    colorPart('photoBg', 'Photo backdrop', T10_NAMES, null, { autoLabel: 'None' }),
    colorPart('title1Color', 'Headline', T10_NAMES, (p) => p.ink),
    colorPart('nameColor', 'Player names', T10_NAMES, (p) => p.ink),
    colorPart('t10TagColor', 'Captain, keeper and debut marks', T10_NAMES, (p) => p.accent),
    textPart('t10CapMark', 'Captain mark', T10_NAMES, () => '(C)'),
    textPart('t10ViceMark', 'Vice-captain mark', T10_NAMES, () => '(VC)'),
    textPart('t10KeeperMark', 'Keeper mark', T10_NAMES, () => '(WK)'),
    textPart('t10Debut', 'Debut mark', T10_NAMES, () => '(DEBUT)'),
    colorPart('t10MarkColor', 'Photo player highlight', T10_NAMES, (p) => p.accent),
    colorPart('footerBg', 'Paper strip', T10_STRIP, (p) => p.ink),
    colorPart('t10StripInk', 'Strip text', T10_STRIP, (p) => p.primary),
    colorPart('t10CompColor', 'Competition', T10_STRIP, (p) => p.primary),
    colorPart('t10CrestBg', 'Crest box', T10_STRIP, null, { autoLabel: 'Soft tint' }),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// COMPANION SPONSOR SLOTS (C1 to C4)
// The sponsor grid used to land on whatever the bottom of each layout drew. Each
// companion now reserves a rectangle and the layout is built AROUND it. The slot
// function and the layout read the same geometry, so the space kept and the
// place the grid goes cannot drift apart. C1 to C3 share one pattern: the credit
// footer grows to hold the slot, and everything above it sits on the footer's
// top edge. C4 keeps the slot inside the result band (see _c4Geom).
// ─────────────────────────────────────────────────────────────────────────────
const _CREDIT_W = IS_AFL ? 150 : 56
function _footerGeom(width, height) {
  const A = aspectOf(width, height)
  const h = pick(A, { square: 100, portrait: 108, story: 120 })
  const w = pick(A, { square: 420, portrait: 440, story: 460 })
  const bar = h + 28
  return { bar, slot: { x: width - 40 - _CREDIT_W - 16 - w, y: height - bar + 14, w, h, pad: 8, gap: 14, panel: 'light' } }
}
const _footerSlot = (width, height) => _footerGeom(width, height).slot
export const SLOT_C1 = _footerSlot
export const SLOT_C2 = _footerSlot
export const SLOT_C3 = _footerSlot

// The footer the three share. A plain function returning a div, not a component,
// so it is a real root child that can take a z-index. `left` is the footer's own
// line of text; the empty rounded box is the reserved slot, so a club with no
// sponsors still sees a deliberate, tidy space (a grid drawn over it covers it).
function _companionFooter({ width, height, palette, left, parts }) {
  const { bar, slot } = _footerGeom(width, height)
  return (
    <div data-layer="credit-footer" style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: bar, boxSizing: 'border-box', padding: '0 40px', background: pc(parts, 'footerBg', palette.primary), borderTop: `2px solid ${pc(parts, 'footerRule', palette.accent)}`, display: 'flex', alignItems: 'center', zIndex: 3 }}>
      <div style={{ flex: 1, minWidth: 0, paddingRight: 20 }}>{left}</div>
      <div style={{ width: slot.w, height: slot.h, flexShrink: 0, marginRight: 16, borderRadius: 18, background: `${palette.ink}0d` }} />
      <div style={{ width: _CREDIT_W, flexShrink: 0, display: 'flex', justifyContent: 'flex-end' }}>
        <CreditMark ink={palette.ink} h={CREDIT_H} />
      </div>
    </div>
  )
}

// C4: the slot sits at the right of the result band, left of it is the margin
// text. The footer shrinks to the credit mark, so the band is the last thing
// above it.
function _c4Geom(width, height) {
  const A = aspectOf(width, height)
  const foot = 60
  const bandH = pick(A, { square: 164, portrait: 176, story: 196 })
  const w = pick(A, { square: 430, portrait: 440, story: 460 })
  const h = pick(A, { square: 112, portrait: 120, story: 140 })
  const inset = 10
  const bandTop = height - foot - 18 - bandH
  // Centred in the band's height, `inset` off its right edge.
  return { foot, bandH, bandTop, inset, slot: { x: width - EDGE - inset - w, y: bandTop + Math.round((bandH - h) / 2), w, h, pad: 8, gap: 14, panel: 'light' } }
}
export const SLOT_C4 = (width, height) => _c4Geom(width, height).slot

// ─────────────────────────────────────────────────────────────────────────────
// COMPANION 1 — Generic announcement
// ─────────────────────────────────────────────────────────────────────────────
export function C1_CaptainAnnounce({ width = 1080, height = 1080, announcement, team, opponent, match, palette, player: legacyPlayer, parts }) {
  const texture = usePostLook().texture !== false
  const a = announcement || { kind: 'ANNOUNCEMENT', headline: 'NAMED', subheadline: '', player: legacyPlayer }
  const player = a.player || legacyPlayer
  const hasHead = !!(player && player.headshot)
  const A = aspectOf(width, height)
  // ── C1 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // One cut-out and one name. The cut-out already follows the canvas, so the
  // design here is the type keeping up with it — a 200px surname under a
  // 1,900px-tall player reads as a caption rather than the announcement.
  const lastSize = pick(A, { square: 200, portrait: 232, story: 280 })
  // The credit footer grows to hold the sponsor slot, so the cut-out and the
  // name block both sit on its top edge (they were 124px and 52px above the old
  // 78px footer; the same gaps now hang off the taller one).
  const { bar } = _footerGeom(width, height)
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      background: `linear-gradient(160deg, ${palette.primary} 0%, ${palette.secondary} 100%)`,
      color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      <Halftone color={palette.ink} opacity={0.07} size={11} />
      <Stripes color={palette.accent} opacity={0.04} gap={28} angle={-22} />
      {texture ? <div style={{ position: 'absolute', left: -40, top: -30, fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: share(height, 360), lineHeight: 0.82, color: pc(parts, 'c1GhostColor', palette.accent), opacity: 0.09, letterSpacing: -8, userSelect: 'none', whiteSpace: 'nowrap' }}>{(a.kind || 'ANNOUNCEMENT')}</div> : null}
      <div style={{ position: 'absolute', left: 60, top: 90, right: 60, bottom: bar + 122, display: 'grid', placeItems: 'end center', overflow: 'hidden' }}>
        {hasHead ? (
          // Same cut-out rule as T7 and C3 — height follows the canvas so the
          // box and the player grow together. It overflows its box by 30 and is
          // clipped at the top, so it is the box height plus 30.
          <img src={player.headshot} alt={player.last} style={{ height: height - bar - 182, width: 'auto', objectFit: 'contain', objectPosition: 'bottom', filter: `drop-shadow(0 40px 80px ${palette.primary}ee)` }} />
        ) : (
          <img src={team.logo} alt={team.short} style={{ width: 460, height: 460, objectFit: 'contain', marginBottom: 60 }} />
        )}
      </div>
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, padding: '36px 40px', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', zIndex: 3 }}>
        <div><div style={{ display: 'inline-block', padding: '7px 14px', background: pc(parts, 'badgeBg', palette.accent), color: pc(parts, 'badgeColor', partPicked(parts, 'badgeBg') ? inkOn(pc(parts, 'badgeBg', palette.accent)) : palette.primary), fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 22, letterSpacing: 3 }}>{(a.kind || 'ANNOUNCEMENT').toUpperCase()}</div></div>
        <BrandLockup team={team} palette={palette} size={184} align="right" nameSize={30} nameColor={pc(parts, 'clubColor', undefined)} style={{ maxWidth: 560 }} />
      </div>
      <div style={{ position: 'absolute', left: 40, bottom: bar + 52, right: 40, zIndex: 3 }}>
        <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 56, letterSpacing: 3, color: pc(parts, 'headlineColor', palette.accent), marginBottom: 8, lineHeight: 1 }}>{(a.headline || '').toUpperCase()}</div>
        <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 64, letterSpacing: 1, color: pc(parts, 'firstColor', palette.ink), opacity: 0.78, lineHeight: 1 }}>{(player?.first || '').toUpperCase()}</div>
        <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: lastSize, letterSpacing: -3, color: pc(parts, 'nameColor', palette.ink), lineHeight: 0.84, marginTop: -6 }}>{player?.last || '—'}</div>
        {a.subheadline && <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 28, letterSpacing: 2, color: pc(parts, 'statColor', palette.accent), marginTop: 10 }}>{a.subheadline.toUpperCase()}</div>}
      </div>
      {_companionFooter({ width, height, palette, parts, left: (
        <>
          <AutoFitText text={(team.fullName || team.name).toUpperCase()} max={28} min={14} lines={1} measureDeps={[width, height]}
            style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 2, color: pc(parts, 'c1FooterText', palette.ink), lineHeight: 1.05 }} />
          <FitLine size={12} style={{ fontFamily: "'JetBrains Mono', monospace", letterSpacing: 1.5, color: pc(parts, 'c1FooterSub', palette.ink), opacity: 0.65, marginTop: 6 }}>{[match.competition, match.season].filter(Boolean).join(' · ')}</FitLine>
        </>
      ) })}
      <GrainSVG opacity={0.32} id="ca1" />
    </LayerRoot>
  )
}
registerParts({
  C1: [
    colorPart('badgeBg', 'Kind tag', 'Heading', (p) => p.accent),
    colorPart('badgeColor', 'Kind tag text', 'Heading', (p) => p.primary),
    colorPart('clubColor', 'Club name', 'Heading', (p) => p.ink),
    colorPart('c1GhostColor', 'Big faint word', 'Heading', (p) => p.accent),
    colorPart('headlineColor', 'Headline', 'Name block', (p) => p.accent),
    colorPart('firstColor', 'First name', 'Name block', (p) => p.ink),
    colorPart('nameColor', 'Surname', 'Name block', (p) => p.ink),
    colorPart('statColor', 'Line under the name', 'Name block', (p) => p.accent),
    colorPart('footerBg', 'Footer bar', 'Footer', (p) => p.primary),
    colorPart('footerRule', 'Footer line', 'Footer', (p) => p.accent),
    colorPart('c1FooterText', 'Footer club name', 'Footer', (p) => p.ink),
    colorPart('c1FooterSub', 'Footer competition line', 'Footer', (p) => p.ink),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// COMPANION 2 — Toss
// ─────────────────────────────────────────────────────────────────────────────
export function C2_TossWon({ width = 1080, height = 1080, toss, team, opponent, match, palette, parts }) {
  const texture = usePostLook().texture !== false
  const disc = pc(parts, 'c2DiscColor', palette.accent)
  const bandBg = pc(parts, 'bandBg', palette.secondary)
  const onBand = partPicked(parts, 'bandBg') ? inkOn(bandBg) : palette.ink
  const winnerIsOpponent = toss?.winner === 'OPPONENT'
  const decision = (toss?.decision || 'BAT').toUpperCase()
  const A = aspectOf(width, height)
  // ── C2 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // The decision is the entire message, so it is CENTRED in the space the
  // header and the fixture band leave rather than pinned 320px down — that
  // pinning is what left a taller post with the call at the top and a hole
  // under it. The word itself steps up with the canvas.
  const decSize = pick(A, { square: 280, portrait: 330, story: 400 })
  // The credit footer grows to hold the sponsor slot (see _footerGeom); the
  // fixture band keeps its 22px gap above it and the decision is centred in what
  // is left between the header and the band.
  const { bar } = _footerGeom(width, height)
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      background: palette.primary, color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      <Halftone color={palette.ink} opacity={0.07} size={10} />
      <Stripes color={palette.accent} opacity={0.04} gap={24} angle={-20} />
      <div style={{ position: 'absolute', right: -100, top: -100, width: 660, height: 660, borderRadius: '50%', background: `radial-gradient(circle at 35% 30%, ${disc} 0%, ${disc}dd 50%, ${disc}88 100%)`, boxShadow: `inset 0 0 0 14px ${palette.primary}, inset 0 0 0 20px ${disc}` }} />
      <div style={{ position: 'absolute', right: 90, top: 130, fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 280, letterSpacing: -4, color: pc(parts, 'c2TossColor', partPicked(parts, 'c2DiscColor') ? inkOn(disc) : palette.primary), lineHeight: 0.85, transform: 'rotate(-6deg)' }}>{pt(parts, 'c2TossWord', 'TOSS')}</div>
      {texture ? <div style={{ position: 'absolute', left: -50, bottom: share(height, 180), fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: share(height, 460), lineHeight: 0.8, color: pc(parts, 'c2GhostColor', palette.ink), opacity: 0.05, letterSpacing: -10, userSelect: 'none' }}>{decision}</div> : null}
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, padding: '32px 40px', display: 'flex', justifyContent: 'flex-start', alignItems: 'center', gap: 14, zIndex: 3 }}>
        <ClubLogo src={team.logo} monogram={team.monogram} color={palette.ink} size={96} shape="shield" />
        <div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12, letterSpacing: 2, color: pc(parts, 'roundColor', palette.accent) }}>// {match.competition} · {match.round}</div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 28, letterSpacing: 1.5, marginTop: 2, color: pc(parts, 'nameColor', palette.ink) }}>{team.name} <span style={{ color: pc(parts, 'c2VsColor', palette.accent) }}>v</span> {opponent.name}</div>
        </div>
      </div>
      {/* Centred between the header and the fixture band on a taller post. The
          square keeps its original plain block at top: 320 — a flex column
          stops the chip's own bottom margin collapsing into the line under it,
          so even centring aside, the switch alone moves the square by 12px. */}
      <div style={A === 'square'
        ? { position: 'absolute', left: 40, top: 296, right: 40 }
        : { position: 'absolute', left: 40, top: 300, right: 40, bottom: bar + 170, zIndex: 2, display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
        <div style={{ ...(A === 'square' ? { display: 'inline-block' } : { alignSelf: 'flex-start' }), padding: '6px 14px', background: pc(parts, 'badgeBg', palette.accent), color: pc(parts, 'badgeColor', partPicked(parts, 'badgeBg') ? inkOn(pc(parts, 'badgeBg', palette.accent)) : palette.primary), fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 20, letterSpacing: 3, marginBottom: 12 }}>
          {winnerIsOpponent ? `${opponent.name} WON THE TOSS` : `${team.name} WON THE TOSS`}
        </div>
        <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: Math.round(decSize * 0.31), letterSpacing: 2, color: pc(parts, 'c2LeadColor', palette.ink), opacity: 0.55, lineHeight: 1, marginTop: 16 }}>{pt(parts, 'c2LeadWord', winnerIsOpponent ? "THEY'RE" : "WE'RE")}</div>
        <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: decSize, letterSpacing: -6, color: pc(parts, 'c2DecisionColor', palette.ink), lineHeight: 0.85, marginTop: -4 }}>{decision}</div>
        <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: Math.round(decSize * 0.26), letterSpacing: 3, color: pc(parts, 'c2FirstColor', palette.accent), lineHeight: 1, marginTop: -8 }}>{pt(parts, 'c2FirstWord', 'FIRST')}</div>
      </div>
      <div style={{ position: 'absolute', left: 40, right: 40, bottom: bar + 22, zIndex: 3, display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '20px 28px', background: bandBg, borderLeft: `4px solid ${pc(parts, 'c2BandRule', palette.accent)}` }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
          <ClubLogo src={team.logo} monogram={team.monogram} color={palette.ink} size={84} shape="shield" />
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 30, color: pc(parts, 'c2VsColor', palette.accent) }}>VS</div>
          <ClubLogo src={opponent.logo} monogram={opponent.monogram} color={palette.ink} size={84} shape="shield" />
        </div>
        <div style={{ textAlign: 'right' }}>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 30, letterSpacing: 1, color: pc(parts, 'c2DateColor', onBand), lineHeight: 1 }}>{match.date}</div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 13, letterSpacing: 1.5, color: pc(parts, 'subColor', onBand), opacity: 0.75, marginTop: 4 }}>{match.time} · {match.venue.toUpperCase()}</div>
        </div>
      </div>
      {_companionFooter({ width, height, palette, parts, left: (
        <AutoFitText text={(team.fullName || team.name).toUpperCase()} max={26} min={14} lines={1} measureDeps={[width, height]}
          style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 2, color: pc(parts, 'c2FooterText', palette.ink), lineHeight: 1.05 }} />
      ) })}
      <GrainSVG opacity={0.3} id="ca2" />
    </LayerRoot>
  )
}
registerParts({
  C2: [
    colorPart('roundColor', 'Competition line', 'Header', (p) => p.accent),
    colorPart('nameColor', 'Team names', 'Header', (p) => p.ink),
    colorPart('c2VsColor', 'The "v" and "VS"', 'Header', (p) => p.accent),
    colorPart('c2DiscColor', 'Big circle', 'Toss circle', (p) => p.accent),
    textPart('c2TossWord', 'Word on the circle', 'Toss circle', () => 'TOSS'),
    colorPart('c2TossColor', 'Word on the circle colour', 'Toss circle', (p) => p.primary),
    colorPart('c2GhostColor', 'Big faint word', 'Toss circle', (p) => p.ink),
    colorPart('badgeBg', 'Toss winner tag', 'The call', (p) => p.accent),
    colorPart('badgeColor', 'Toss winner tag text', 'The call', (p) => p.primary),
    textPart('c2LeadWord', 'Small word above the call', 'The call', () => "WE'RE"),
    colorPart('c2LeadColor', 'Small word colour', 'The call', (p) => p.ink),
    colorPart('c2DecisionColor', 'The call (bat or bowl)', 'The call', (p) => p.ink),
    textPart('c2FirstWord', 'Word under the call', 'The call', () => 'FIRST'),
    colorPart('c2FirstColor', 'Word under the call colour', 'The call', (p) => p.accent),
    colorPart('bandBg', 'Fixture band', 'Fixture band', (p) => p.secondary),
    colorPart('c2BandRule', 'Band edge', 'Fixture band', (p) => p.accent),
    colorPart('c2DateColor', 'Date', 'Fixture band', (p) => p.ink),
    colorPart('subColor', 'Time and venue', 'Fixture band', (p) => p.ink),
    colorPart('footerBg', 'Footer bar', 'Footer', (p) => p.primary),
    colorPart('footerRule', 'Footer line', 'Footer', (p) => p.accent),
    colorPart('c2FooterText', 'Footer club name', 'Footer', (p) => p.ink),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// COMPANION 3 — Man of the Match
// ─────────────────────────────────────────────────────────────────────────────
export function C3_ManOfMatch({ width = 1080, height = 1080, motm, team, opponent, match, palette, parts }) {
  const texture = usePostLook().texture !== false
  const firstTileBg = pc(parts, 'c3FirstTileBg', palette.accent)
  const firstTileInk = partPicked(parts, 'c3FirstTileBg') ? inkOn(firstTileBg) : palette.primary
  const tileBg = pc(parts, 'cardBg', `${palette.ink}0c`)
  const tileInk = partPicked(parts, 'cardBg') ? inkOn(tileBg) : palette.ink
  const player = motm?.player
  const stats = motm?.stats || []
  const hasHead = !!(player && player.headshot)
  const A = aspectOf(width, height)
  // ── C3 at 4:5 and 9:16 ────────────────────────────────────────────────────
  // A cut-out on the left and the performance on the right. The right column is
  // CENTRED against the player now rather than starting at a fixed 230 — the
  // cut-out grows with the canvas and the figures were being left up in the
  // corner beside his head. The surname and the stat tiles step up with it.
  const lastSize = pick(A, { square: 124, portrait: 144, story: 172 })
  const statSize = pick(A, { square: 76, portrait: 86, story: 100 })
  // The credit footer grows to hold the sponsor slot (see _footerGeom). The
  // cut-out box and the stat column both stop at its top edge, with the same
  // gaps they had above the old 78px footer.
  const { bar } = _footerGeom(width, height)
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      background: palette.primary, color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      {texture ? <div style={{ position: 'absolute', left: -100, top: -100, width: 700, height: Math.round(height * 1.3), background: pc(parts, 'c3SlabColor', palette.secondary), transform: 'rotate(8deg)', transformOrigin: 'top left' }} /> : null}
      <Halftone color={palette.ink} opacity={0.06} size={11} />
      <Stripes color={palette.accent} opacity={0.04} gap={28} angle={-22} />
      {texture ? <div style={{ position: 'absolute', right: 60, top: 90, fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 320, lineHeight: 0.8, color: pc(parts, 'c3StarColor', palette.accent), opacity: 0.18, letterSpacing: -8, userSelect: 'none' }}>★</div> : null}
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, padding: '32px 40px', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', zIndex: 3 }}>
        <div>
          <div style={{ display: 'inline-block', padding: '6px 14px', background: pc(parts, 'badgeBg', palette.accent), color: pc(parts, 'badgeColor', partPicked(parts, 'badgeBg') ? inkOn(pc(parts, 'badgeBg', palette.accent)) : palette.primary), fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 18, letterSpacing: 3 }}>{pt(parts, 'c3ChipText', IS_AFL ? '★ BEST ON GROUND' : '★ MAN OF THE MATCH')}</div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 32, letterSpacing: 1.5, marginTop: 14, color: pc(parts, 'c3TeamsColor', palette.ink) }}>{team.name} <span style={{ color: pc(parts, 'c3VsColor', palette.accent) }}>v</span> {opponent.name}</div>
          <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12, letterSpacing: 1.5, color: pc(parts, 'roundColor', palette.ink), opacity: 0.7, marginTop: 6 }}>{match.competition} · {match.round} · {match.date}</div>
        </div>
        <BrandLockup team={team} palette={palette} size={150} layout="stack" nameSize={22} nameColor={pc(parts, 'clubColor', undefined)} style={{ maxWidth: 320 }} />
      </div>
      <div style={{ position: 'absolute', left: 0, top: 220, width: 520, bottom: bar + 82, display: 'grid', placeItems: 'end center', overflow: 'hidden' }}>
        {hasHead ? (
          // Same cut-out rule as T7: the photo overflows its box by 60 and is
          // clipped at the top, so its height has to follow the canvas or a
          // taller post is all box and no player. Box height plus 60.
          <img src={player.headshot} alt={player?.last} style={{ height: height - bar - 242, width: 'auto', objectFit: 'contain', objectPosition: 'bottom', filter: `drop-shadow(0 40px 80px ${palette.primary}ee)` }} />
        ) : (
          <img src={team.logo} alt={team.short} style={{ width: 400, height: 400, objectFit: 'contain', marginBottom: 80 }} />
        )}
      </div>
      <div style={A === 'square'
        ? { position: 'absolute', right: 36, top: 230, width: 520, zIndex: 3 }
        : { position: 'absolute', right: 36, top: 230, bottom: bar + 32, width: 520, zIndex: 3, display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
        <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 44, letterSpacing: 1, color: pc(parts, 'firstColor', palette.ink), opacity: 0.78, lineHeight: 1 }}>{(player?.first || '').toUpperCase()}</div>
        <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: lastSize, letterSpacing: -1, color: pc(parts, 'nameColor', palette.ink), lineHeight: 0.88, marginTop: -2 }}>{player?.last || ''}</div>
        <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 13, letterSpacing: 2, color: pc(parts, 'subColor', palette.accent), marginTop: 8 }}>{(player?.roleLong || player?.role || '').toUpperCase()}</div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginTop: 22 }}>
          {stats.map((s, i) => (
            <div key={i} style={{ padding: '14px 18px', background: i === 0 ? firstTileBg : tileBg, border: `1.5px solid ${pc(parts, 'cardBorder', palette.accent)}`, color: i === 0 ? firstTileInk : tileInk }}>
              <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12, letterSpacing: 2, opacity: 0.75, color: pc(parts, 'c3StatLabel', undefined) }}>{s.label.toUpperCase()}</div>
              <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: statSize, lineHeight: 0.9, letterSpacing: -1, marginTop: 4, color: pc(parts, 'statColor', undefined) }}>{s.value}</div>
            </div>
          ))}
        </div>
        {motm?.summary && (
          <div style={{ marginTop: 16, fontFamily: "'Inter', sans-serif", fontSize: 15, lineHeight: 1.4, color: pc(parts, 'c3QuoteColor', palette.ink), opacity: 0.78, fontStyle: 'italic', borderLeft: `3px solid ${pc(parts, 'c3QuoteRule', palette.accent)}`, paddingLeft: 14 }}>
            "{motm.summary}"
          </div>
        )}
      </div>
      {_companionFooter({ width, height, palette, parts, left: (
        <AutoFitText text={match.venue.toUpperCase()} max={20} min={12} lines={1} measureDeps={[width, height]}
          style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 2, color: pc(parts, 'c3FooterText', palette.ink), lineHeight: 1.05 }} />
      ) })}
      <GrainSVG opacity={0.3} id="ca3" />
    </LayerRoot>
  )
}
registerParts({
  C3: [
    textPart('c3ChipText', 'Tag words', 'Heading', () => (IS_AFL ? '★ BEST ON GROUND' : '★ MAN OF THE MATCH')),
    colorPart('badgeBg', 'Tag', 'Heading', (p) => p.accent),
    colorPart('badgeColor', 'Tag text', 'Heading', (p) => p.primary),
    colorPart('c3TeamsColor', 'Team names', 'Heading', (p) => p.ink),
    colorPart('c3VsColor', 'The "v"', 'Heading', (p) => p.accent),
    colorPart('roundColor', 'Competition, round and date', 'Heading', (p) => p.ink),
    colorPart('clubColor', 'Club name', 'Heading', (p) => p.ink),
    colorPart('firstColor', 'First name', 'Player', (p) => p.ink),
    colorPart('nameColor', 'Surname', 'Player', (p) => p.ink),
    colorPart('subColor', 'Role line', 'Player', (p) => p.accent),
    colorPart('c3FirstTileBg', 'First stat tile', 'Stat tiles', (p) => p.accent),
    colorPart('cardBg', 'Other stat tiles', 'Stat tiles', null, { autoLabel: 'Soft tint' }),
    colorPart('cardBorder', 'Tile outline', 'Stat tiles', (p) => p.accent),
    colorPart('c3StatLabel', 'Tile labels', 'Stat tiles', (p) => p.ink),
    colorPart('statColor', 'Tile figures', 'Stat tiles', (p) => p.ink),
    colorPart('c3QuoteColor', 'Summary quote', 'Summary', (p) => p.ink),
    colorPart('c3QuoteRule', 'Summary line', 'Summary', (p) => p.accent),
    colorPart('c3SlabColor', 'Slanted panel', 'Background art', (p) => p.secondary),
    colorPart('c3StarColor', 'Big faint star', 'Background art', (p) => p.accent),
    colorPart('footerBg', 'Footer bar', 'Footer', (p) => p.primary),
    colorPart('footerRule', 'Footer line', 'Footer', (p) => p.accent),
    colorPart('c3FooterText', 'Footer venue', 'Footer', (p) => p.ink),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// COMPANION 4 — Final score with top performers
// ─────────────────────────────────────────────────────────────────────────────

// Player names and scores can take their own face (the editor's "Names and figures"
// font), with the headings staying on the club font. Unset follows the headings.
const NAMES_FONT = "var(--social-names-font, var(--social-display-font, 'Anton', sans-serif))"
const NAMES_WEIGHT = 'var(--social-names-font-weight, inherit)'

// One performers panel. Its two groups are pushed APART rather than stacked at
// the top — the panel is a flex child that grows with the canvas, so on a
// portrait post the square's top-anchored rows left the bottom half of the box
// empty. Batting holds the top of the panel and bowling the bottom, which is
// also the reading order a scorecard already has.
//
// A group with nobody in it is left out, heading and all. Midway through a
// two-day game only one side has batted, so one panel has batters and no
// bowlers and the other the reverse; drawing the empty group's heading pushed
// the bowlers down a row and the two panels no longer lined up.
function PerfPanel({ title, titleColor, titleOpacity = 1, edge, batters = [], bowlers = [], palette, Perf, tall = false, parts }) {
  const Label = ({ children }) => (
    <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 13, letterSpacing: 1.5, color: pc(parts, 'c4LabelColor', palette.ink), opacity: 0.6, marginBottom: 6 }}>{children}</div>
  )
  return (
    <div style={{ padding: '24px 26px', background: pcAlpha(parts, 'cardBg', 'c4PanelAlpha', `${palette.ink}08`), borderLeft: `4px solid ${edge}`, display: 'flex', flexDirection: 'column', gap: 16, minHeight: 0 }}>
      <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 27, letterSpacing: 2, lineHeight: 1, color: titleColor, opacity: titleOpacity, flexShrink: 0 }}>{title}</div>
      <div style={{ ...(tall ? { flex: 1, minHeight: 0, justifyContent: 'space-between' } : null), display: 'flex', flexDirection: 'column', gap: 16 }}>
        {batters.length || !bowlers.length ? <div><Label>{pt(parts, 'c4BattingLabel', 'BATTING')}</Label>{batters.slice(0, 3).map((p, i) => <Perf key={i} p={p} />)}</div> : null}
        {bowlers.length || !batters.length ? <div><Label>{pt(parts, 'c4BowlingLabel', 'BOWLING')}</Label>{bowlers.slice(0, 3).map((p, i) => <Perf key={i} p={p} />)}</div> : null}
      </div>
    </div>
  )
}

export function C4_FinalScore({ width = 1080, height = 1080, result, team, opponent, match, palette, parts, swap = false, pastRoom = 0 }) {
  const winnerSide = result?.winner === 'OPPONENT' ? 'opponent' : (result?.winner === 'TIE' ? 'tie' : 'team')
  const tb = result?.topBatters || {}
  const tw = result?.topBowlers || {}
  const teamBatters = tb.team || []
  const teamBowlers = tw.team || []
  const oppBatters = tb.opponent || []
  const oppBowlers = tw.opponent || []
  // C4 feedback: shrink the result/score blocks, blow the performers up. These
  // rows are the focus now, so name + figures are markedly larger.
  const Perf = ({ p, accent }) => (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', borderBottom: `1px solid ${pc(parts, 'dividerColor', `${palette.ink}1a`)}`, padding: '9px 0', fontFamily: NAMES_FONT, fontWeight: NAMES_WEIGHT, color: pc(parts, 'nameColor', palette.ink), lineHeight: 1.05, whiteSpace: 'nowrap', overflow: 'hidden' }}>
      <span style={{ fontSize: 30, letterSpacing: 0.5, minWidth: 0, flex: '1 1 auto', overflow: 'hidden', textOverflow: 'clip', paddingRight: 8 }}>{p.last}</span>
      <span style={{ fontSize: 24, color: pc(parts, 'c4PerfFigure', accent || palette.accent), letterSpacing: 1, flexShrink: 0, whiteSpace: 'nowrap' }}>{p.line}</span>
    </div>
  )
  // The season rides on the date ("SAT 1 JAN · 2025-26") and the venue is its
  // own line under it, so the footer no longer carries either.
  // The grade rides on its own chip beside RESULT (it is what tells one post from the
  // next on a weekend), so the small line keeps the rest.
  const gradeText = (result?.grade || '').trim()
  const metaLine = [gradeText ? '' : match.competition, match.round, match.date, match.season]
    .filter((v, i, a) => v && a.indexOf(v) === i).join(' · ')
  const A = aspectOf(width, height)
  // The result band is the left-aligned margin text with the sponsor slot at its
  // right; the footer is the credit mark alone (see _c4Geom).
  const { foot, bandH, inset, slot } = _c4Geom(width, height)
  const motm = !!result?.motmLast
  const tied = result?.winner === 'TIE'
  const tieLine = result?.noWinnerLine || 'MATCH TIED'
  const winnerName = winnerSide === 'team' ? team.name : opponent.name
  const winLine = `${pt(parts, 'c4WinWord', 'WIN')} ${result?.margin || ''}`.trim()
  // "M. EDWARDS" when the first name is known, else just the surname; the
  // figures are whatever the scorecard import filled (batting, bowling).
  const motmName = [result?.motmFirst ? `${result.motmFirst[0]}.` : '', result?.motmLast].filter(Boolean).join(' ').toUpperCase()
  const motmFigures = [result?.motmBat, result?.motmBowl].filter(Boolean).join(' · ')
  // The winning side's card and the other side's outline. A tie draws neither.
  const winC = pc(parts, 'winColor', palette.accent)
  const otherEdge = pc(parts, 'lossColor', palette.ink + '22')
  const bandBg = pc(parts, 'bandBg', palette.secondary)
  const onBand = partPicked(parts, 'bandBg') ? inkOn(bandBg) : palette.ink
  const tagBg = pc(parts, 'badgeBg', palette.accent)
  const tagInk = pc(parts, 'badgeColor', partPicked(parts, 'badgeBg') ? inkOn(tagBg) : palette.primary)
  return (
    <LayerRoot style={{
      width, height, position: 'relative', overflow: 'hidden',
      background: palette.primary, color: palette.ink, fontFamily: "'Inter', sans-serif",
    }}>
      <Halftone color={palette.ink} opacity={0.06} size={10} />
      <Stripes color={palette.accent} opacity={0.03} gap={28} angle={0} />
      <div style={{ position: 'absolute', inset: 0, paddingBottom: foot, display: 'flex', flexDirection: 'column' }}>
        <div style={{ padding: `32px ${EDGE}px 18px`, display: 'flex', flexDirection: swap ? 'row-reverse' : 'row', justifyContent: 'space-between', alignItems: 'center', gap: 24, borderBottom: `3px solid ${pc(parts, 'headerRule', palette.accent)}` }}>
          <div style={{ minWidth: 0, textAlign: swap ? 'right' : 'left' }}>
            <div style={{ display: 'flex', alignItems: 'stretch', gap: 10, flexWrap: 'wrap', justifyContent: swap ? 'flex-end' : 'flex-start' }}>
              <div style={{ display: 'inline-block', padding: '7px 15px', background: tagBg, color: tagInk, fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 20, letterSpacing: 3 }}>{pt(parts, 'c4ChipText', 'RESULT')}</div>
              {gradeText ? <FitLine size={20} style={{ display: 'inline-block', padding: '7px 15px', background: pc(parts, 'c4GradeBg', palette.ink), color: pc(parts, 'c4GradeColor', partPicked(parts, 'c4GradeBg') ? inkOn(pc(parts, 'c4GradeBg', palette.ink)) : palette.primary), fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 2, maxWidth: '100%' }}>{gradeText.toUpperCase()}</FitLine> : null}
            </div>
            <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 14, letterSpacing: 1.5, color: pc(parts, 'roundColor', palette.ink), opacity: 0.7, marginTop: 9 }}>{metaLine}</div>
            {match.venue && <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 14, letterSpacing: 1.5, color: pc(parts, 'c4VenueColor', palette.ink), opacity: 0.7, marginTop: 4 }}>{match.venue.toUpperCase()}</div>}
          </div>
          <BrandLockup team={team} palette={palette} size={92} align={swap ? 'left' : 'right'} nameSize={26} nameColor={pc(parts, 'clubColor', undefined)} style={{ maxWidth: 460 }} />
        </div>
        <div style={{ padding: `18px ${EDGE}px 12px`, display: 'grid', gridTemplateColumns: '1fr auto 1fr', gap: 20, alignItems: 'center' }}>
          <div style={{ textAlign: 'center', padding: '13px 16px', background: winnerSide === 'team' ? `${winC}22` : 'transparent', border: `2px solid ${winnerSide === 'team' ? winC : otherEdge}`, position: 'relative' }}>
            {winnerSide === 'team' && <div style={{ position: 'absolute', top: -13, left: '50%', transform: 'translateX(-50%)', padding: '3px 11px', background: tagBg, color: tagInk, fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 14, letterSpacing: 2 }}>WINNER</div>}
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 16 }}>
              <ClubLogo src={team.logo} monogram={team.monogram} color={palette.ink} size={84} shape="shield" />
              <div style={{ textAlign: 'left' }}>
                <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 22, letterSpacing: 1, color: pc(parts, 'c4TeamName', palette.ink), lineHeight: 1 }}>{pt(parts, 'c4ScoreName', '').trim() || team.name}</div>
                <div style={{ fontFamily: NAMES_FONT, fontWeight: NAMES_WEIGHT, fontSize: 46, letterSpacing: -0.5, lineHeight: 1, color: pc(parts, 'statColor', palette.ink), marginTop: 4 }}>{result?.teamScore || '—'}</div>
              </div>
            </div>
          </div>
          <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 38, letterSpacing: 2, color: pc(parts, 'c4VsColor', palette.accent) }}>VS</div>
          <div style={{ textAlign: 'center', padding: '13px 16px', background: winnerSide === 'opponent' ? `${winC}22` : 'transparent', border: `2px solid ${winnerSide === 'opponent' ? winC : otherEdge}`, position: 'relative' }}>
            {winnerSide === 'opponent' && <div style={{ position: 'absolute', top: -13, left: '50%', transform: 'translateX(-50%)', padding: '3px 11px', background: tagBg, color: tagInk, fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 14, letterSpacing: 2 }}>WINNER</div>}
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 16 }}>
              <ClubLogo src={opponent.logo} monogram={opponent.monogram} color={palette.ink} size={64} shape="shield" />
              <div style={{ textAlign: 'left' }}>
                <div style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", fontSize: 22, letterSpacing: 1, color: pc(parts, 'c4TeamName', palette.ink), lineHeight: 1 }}>{opponent.name}</div>
                <div style={{ fontFamily: NAMES_FONT, fontWeight: NAMES_WEIGHT, fontSize: 46, letterSpacing: -0.5, lineHeight: 1, color: pc(parts, 'statColor', palette.ink), marginTop: 4 }}>{result?.oppScore || '—'}</div>
              </div>
            </div>
          </div>
        </div>
        {/* Room for the past-results strip the club put on the post (absent: as it was). */}
        {pastRoom > 0 ? <div data-past-room="" style={{ height: pastRoom, flexShrink: 0 }} /> : null}
        <div style={{ margin: `6px ${EDGE}px 18px`, flex: 1, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 20, minHeight: 0 }}>
          <PerfPanel title={`${pt(parts, 'c4TeamLabel', '').trim() || team.short} · ${pt(parts, 'c4PerfTitle', 'TOP PERFORMERS')}`} titleColor={pc(parts, 'c4TeamTitle', palette.accent)} edge={pc(parts, 'cardBorder', palette.accent)}
            batters={teamBatters} bowlers={teamBowlers} palette={palette} Perf={Perf} tall={A !== 'square'} parts={parts} />
          <PerfPanel title={`${pt(parts, 'c4OppLabel', '').trim() || opponent.short} · ${pt(parts, 'c4PerfTitle', 'TOP PERFORMERS')}`} titleColor={pc(parts, 'c4OppTitle', palette.ink)} titleOpacity={0.85} edge={pc(parts, 'c4OppEdge', `${palette.ink}55`)}
            batters={oppBatters} bowlers={oppBowlers} palette={palette} Perf={Perf} tall={A !== 'square'} parts={parts} />
        </div>
        <div style={{ margin: `0 ${EDGE}px 18px`, height: bandH, flexShrink: 0, boxSizing: 'border-box', padding: `${inset}px ${inset}px ${inset}px 24px`, background: bandBg, borderLeft: `4px solid ${pc(parts, 'c4BandRule', palette.accent)}`, display: 'flex', alignItems: 'stretch', gap: 20 }}>
          {/* Result left-aligned and stacked: who won small, the margin big, and the
              player of the match as a full-width chip under it. Stacking (not one
              wrapped line) is what lets the margin and the chip both be large. */}
          <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: 6, textAlign: 'left' }}>
            {tied ? (
              <AutoFitText text={tieLine} max={56} min={26} measureDeps={[width, height]}
                style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: -0.5, lineHeight: 1.05, color: pc(parts, 'c4MarginColor', onBand) }}>{tieLine}</AutoFitText>
            ) : (
              <>
                <AutoFitText text={winnerName} max={26} min={14} measureDeps={[width, height]}
                  style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: 1, lineHeight: 1.05, color: pc(parts, 'c4WinnerName', onBand), opacity: 0.85 }}>{winnerName}</AutoFitText>
                <AutoFitText text={winLine} max={54} min={24} measureDeps={[width, height]}
                  style={{ fontFamily: "var(--social-display-font, 'Anton', sans-serif)", letterSpacing: -0.5, lineHeight: 1.05, color: pc(parts, 'c4MarginColor', palette.accent) }}>{winLine}</AutoFitText>
              </>
            )}
            {motm && (
              <div style={{ alignSelf: 'stretch', boxSizing: 'border-box', display: 'flex', alignItems: 'baseline', gap: 12, padding: '6px 16px', marginTop: 4, background: pc(parts, 'c4MotmBg', `${palette.ink}10`), border: `1px solid ${pc(parts, 'c4MotmBorder', palette.accent)}`, whiteSpace: 'nowrap', overflow: 'hidden' }}>
                <span style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 14, letterSpacing: 2, color: pc(parts, 'c4MotmLabelColor', palette.accent), flexShrink: 0, whiteSpace: 'nowrap' }}>{pt(parts, 'c4MotmLabel', '★ MOTM')}</span>
                <span style={{ fontFamily: NAMES_FONT, fontWeight: NAMES_WEIGHT, fontSize: 30, letterSpacing: 0.5, lineHeight: 1.05, color: pc(parts, 'c4MotmName', onBand), minWidth: 0, flex: '1 1 auto', overflow: 'hidden', textOverflow: 'clip' }}>{motmName}</span>
                {motmFigures && <span style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 16, letterSpacing: 1, color: pc(parts, 'c4MotmFigures', onBand), opacity: 0.75, flexShrink: 0, whiteSpace: 'nowrap' }}>{motmFigures}</span>}
              </div>
            )}
          </div>
          <div style={{ width: slot.w, height: slot.h, flexShrink: 0, alignSelf: 'center', borderRadius: 18, background: `${palette.ink}0d` }} />
        </div>
      </div>
      <div style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: foot, boxSizing: 'border-box', padding: `0 ${EDGE}px`, background: pc(parts, 'footerBg', palette.primary), borderTop: `2px solid ${pc(parts, 'footerRule', palette.accent)}`, display: 'flex', justifyContent: 'flex-end', alignItems: 'center' }}>
        <CreditMark ink={palette.ink} h={CREDIT_H} />
      </div>
      <GrainSVG opacity={0.3} id="ca4" />
    </LayerRoot>
  )
}
registerParts({
  C4: [
    textPart('c4ChipText', 'Tag words', 'Header', () => 'RESULT'),
    colorPart('badgeBg', 'Tags (Result and Winner)', 'Header', (p) => p.accent),
    colorPart('badgeColor', 'Tag text', 'Header', (p) => p.primary),
    colorPart('c4GradeBg', 'Grade tag', 'Header', (p) => p.ink),
    colorPart('c4GradeColor', 'Grade tag text', 'Header', (p) => p.primary),
    colorPart('roundColor', 'Competition, round and date', 'Header', (p) => p.ink),
    colorPart('c4VenueColor', 'Venue', 'Header', (p) => p.ink),
    colorPart('clubColor', 'Club name', 'Header', (p) => p.ink),
    colorPart('headerRule', 'Line under the header', 'Header', (p) => p.accent),
    colorPart('winColor', 'Winning side outline', 'Scores', (p) => p.accent),
    colorPart('lossColor', 'Other side outline', 'Scores', (p) => `${p.ink}22`),
    textPart('c4ScoreName', 'Your name by the score (default: the club name)', 'Scores', () => ''),
    colorPart('c4TeamName', 'Team names', 'Scores', (p) => p.ink),
    colorPart('statColor', 'Scores', 'Scores', (p) => p.ink),
    colorPart('c4VsColor', 'The "VS"', 'Scores', (p) => p.accent),
    textPart('c4PerfTitle', 'Panel title words', 'Top performers', () => 'TOP PERFORMERS'),
    textPart('c4TeamLabel', 'Your panel label (default: your short code)', 'Top performers', () => ''),
    textPart('c4OppLabel', 'Opposition panel label (default: their short code)', 'Top performers', () => ''),
    colorPart('cardBg', 'Panels', 'Top performers', null, { autoLabel: 'Soft tint' }),
    alphaPart('c4PanelAlpha', 'Panel opacity', 'Top performers', 'cardBg'),
    colorPart('cardBorder', 'Your panel edge', 'Top performers', (p) => p.accent),
    colorPart('c4OppEdge', 'Opposition panel edge', 'Top performers', (p) => `${p.ink}55`),
    colorPart('c4TeamTitle', 'Your panel title', 'Top performers', (p) => p.accent),
    colorPart('c4OppTitle', 'Opposition panel title', 'Top performers', (p) => p.ink),
    textPart('c4BattingLabel', 'Batting heading', 'Top performers', () => 'BATTING'),
    textPart('c4BowlingLabel', 'Bowling heading', 'Top performers', () => 'BOWLING'),
    colorPart('c4LabelColor', 'Batting and bowling headings', 'Top performers', (p) => p.ink),
    colorPart('nameColor', 'Surnames', 'Top performers', (p) => p.ink),
    colorPart('c4PerfFigure', 'Runs and wickets', 'Top performers', (p) => p.accent),
    colorPart('dividerColor', 'Lines between rows', 'Top performers', (p) => `${p.ink}1a`),
    colorPart('bandBg', 'Result band', 'Result band', (p) => p.secondary),
    colorPart('c4BandRule', 'Band edge', 'Result band', (p) => p.accent),
    colorPart('c4WinnerName', 'Winning team name', 'Result band', (p) => p.ink),
    textPart('c4WinWord', 'Win word', 'Result band', () => 'WIN'),
    colorPart('c4MarginColor', 'Margin line', 'Result band', (p) => p.accent),
    textPart('c4MotmLabel', 'Player of the match label', 'Result band', () => '★ MOTM'),
    colorPart('c4MotmLabelColor', 'Label colour', 'Result band', (p) => p.accent),
    colorPart('c4MotmBg', 'Player of the match chip', 'Result band', null, { autoLabel: 'Soft tint' }),
    colorPart('c4MotmBorder', 'Chip outline', 'Result band', (p) => p.accent),
    colorPart('c4MotmName', 'Player of the match name', 'Result band', (p) => p.ink),
    colorPart('c4MotmFigures', 'Player of the match figures', 'Result band', (p) => p.ink),
    colorPart('footerBg', 'Footer bar', 'Footer', (p) => p.primary),
    colorPart('footerRule', 'Footer line', 'Footer', (p) => p.accent),
  ],
})

// ─────────────────────────────────────────────────────────────────────────────
// SCORECARD TEMPLATES — 1920×1080 full match scorecards
// Props: { match, palette }  where match = { meta, home, away }
// ─────────────────────────────────────────────────────────────────────────────

const SC_FONT = "var(--social-display-font, 'Barlow Condensed', sans-serif)"
const SC_MONO = "'JetBrains Mono', monospace"
const SC_BODY = "'Inter', sans-serif"

function _scIsDark(hex) {
  if (!hex || !hex.startsWith('#')) return true
  const r = parseInt(hex.slice(1, 3), 16) / 255
  const g = parseInt(hex.slice(3, 5), 16) / 255
  const b = parseInt(hex.slice(5, 7), 16) / 255
  return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.4
}

function _toRgba(hex, alpha) {
  if (!hex || !hex.startsWith('#')) return `rgba(255,255,255,${alpha})`
  const r = parseInt(hex.slice(1, 3), 16)
  const g = parseInt(hex.slice(3, 5), 16)
  const b = parseInt(hex.slice(5, 7), 16)
  return `rgba(${r},${g},${b},${alpha})`
}

// Base-6 cricket overs ("19.3" = 19 overs 3 balls) → a true decimal (19.5),
// for run-rate maths. Tolerates a comma decimal and stray junk.
function _scOversDecimal(overs) {
  const o = parseFloat(String(overs ?? '').replace(',', '.'))
  if (!Number.isFinite(o)) return 0
  const whole = Math.floor(o)
  const balls = Math.round((o - whole) * 10)
  return whole + balls / 6
}

// Run rate for a scorecard team. Derived from the total and overs actually
// shown, so a manual edit to either stays consistent, and falling back to the
// value the fetch supplied. Null when there are no overs to divide by.
function _scRunRate(team) {
  const total = parseFloat(String(team?.total ?? '').replace(/[^\d.]/g, ''))
  const ov = _scOversDecimal(team?.overs)
  if (Number.isFinite(total) && ov > 0) return (total / ov).toFixed(2)
  const rr = parseFloat(String(team?.runRate ?? ''))
  return Number.isFinite(rr) && rr > 0 ? rr.toFixed(2) : null
}

// Extras breakdown text, e.g. "b 7 · lb 2 · nb 11 · wd 11 · pr 24". Byes,
// leg-byes, no-balls and wides always show; penalty runs (PR) only when
// non-zero — they're rare in senior grades and "pr 0" on every card is noise,
// but a junior game can carry a lot of them, and without PR the parts visibly
// fall short of the extras total.
function _scExtrasParts(extras) {
  const e = extras || {}
  const parts = [`b ${e.b ?? 0}`, `lb ${e.lb ?? 0}`, `nb ${e.nb ?? 0}`, `wd ${e.wd ?? 0}`]
  if ((e.pr ?? 0) > 0) parts.push(`pr ${e.pr}`)
  return parts.join(' · ')
}

// The row type for one scorecard side: the biggest size at which every row still
// fits in the panel once its fixed parts (header, extras line, column heads) and
// a 1px rule per row are taken off. One budget baked for the wide post clipped
// the bottom rows of a full side (12 batters and 6 bowlers) and left the squares,
// which have more height, with spare room.
function _scRowFont(panelH, chrome, totalRows, rp, cap) {
  const budget = panelH - chrome - totalRows
  return Math.max(12, Math.min(cap, Math.floor((budget / totalRows - 2 * rp) / 1.2)))
}

// A scorecard post is 1080 tall and its sponsor bar takes the bottom. The team panel
// gets whatever the heading leaves, measured, because the heading is taller when the
// result line wraps or the matchup strip is on. A fixed panel height ran the last
// rows of a long card (9 bowlers) under the sponsor bar.
const SC_H = 1080
const SC_CLEAR = 84
function useBoxHeight(fallback) {
  const ref = useRef(null)
  const [h, setH] = useState(fallback)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return undefined
    // offsetHeight is layout pixels, so the editor's scale() transform does not skew it.
    const read = () => { const v = el.offsetHeight; if (v > 0) setH(v) }
    read()
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(read) : null
    if (ro) ro.observe(el)
    return () => { if (ro) ro.disconnect() }
  }, [])
  return [ref, h]
}

// "Leeming Spartan (crest) v Riverton Rostrata (crest)" across the top of a page, so
// either page says who is playing who. Club names, not grade teams.
function ScMatchup({ m, ink, dim, size = 28, style = {} }) {
  const side = (t) => ({ name: clubOfTeamName(t?.name || '').toUpperCase(), logo: t?.logo || null, mono: t?.short || t?.monogram || '' })
  const h = side(m?.home)
  const a = side(m?.away)
  const name = (n, align) => (
    <span style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: size, letterSpacing: 1, lineHeight: 1.2, color: ink, minWidth: 0, flex: '0 1 auto', overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'clip', textAlign: align }}>{n}</span>
  )
  return (
    <div data-testid="sc-matchup" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: Math.round(size * 0.55), marginBottom: 10, minWidth: 0, ...style }}>
      <ClubLogo monogram={h.mono} color={ink} src={h.logo} size={Math.round(size * 1.35)} shape="shield" />
      {name(h.name, 'right')}
      <span style={{ fontFamily: SC_MONO, fontSize: Math.round(size * 0.5), letterSpacing: 2, color: dim, flexShrink: 0, whiteSpace: 'nowrap' }}>V</span>
      {name(a.name, 'left')}
      <ClubLogo monogram={a.mono} color={ink} src={a.logo} size={Math.round(size * 1.35)} shape="shield" />
    </div>
  )
}
ScMatchup.displayName = 'ScMatchup'

// The scorecard's sponsor bar: a strip along the foot of the post with the
// BetterCricket credit at the right. It holds no logos of its own. The sponsor
// grid (the same block every other layout carries, any number of logos, picked
// in the Sponsors panel) sits in the rest of the bar, at `scSponsorSlot`. Both
// read `scBar`, so the room the bar keeps and the place the grid goes cannot
// drift apart. Until v9.145.4 this drew two logo slots of its own, which is why a
// scorecard only ever carried two sponsors.
const SC_BAR = { side: 32, bottom: 16, h: 56, padX: 22, credit: CREDIT_H, gap: 24 }
function scBar(width, height) {
  const top = height - SC_BAR.bottom - SC_BAR.h
  return { left: SC_BAR.side, right: width - SC_BAR.side, top, h: SC_BAR.h }
}
// The grid's rectangle: the bar's height less a little, from its left edge to
// just short of the credit. Logos are about 40px tall, as the old slots were
// (36px). Six fit in one row on the wide post and on a square.
export function scSponsorSlot(width = 1920, height = SC_H) {
  const b = scBar(width, height)
  const x = b.left + 10
  const right = b.right - SC_BAR.padX - SC_BAR.credit - SC_BAR.gap
  return { x, y: b.top + 4, w: right - x, h: b.h - 8, pad: 4, gap: 24, panel: 'none' }
}

function ScSponsorFooter({ bg, ink, rule, style = {}, width = 1920, height = SC_H }) {
  const b = scBar(width, height)
  return (
    <div style={{
      position: 'absolute', left: b.left, right: width - b.right, bottom: height - b.top - b.h, height: b.h,
      display: 'flex', alignItems: 'center', justifyContent: 'flex-end',
      padding: `0 ${SC_BAR.padX}px`, borderRadius: 12, background: bg, border: `1px solid ${rule}`, ...style,
    }}>
      {/* `ink` is the footer's OWN text colour, handed in by each SC template.
          SC2 inverts the bar (bg={ink} ink={bg}), so read the prop, never the
          palette: this component is not given one, and reaching for it is what
          made every scorecard post throw "palette is not defined". */}
      <CreditMark ink={ink} h={SC_BAR.credit} />
    </div>
  )
}

// ─── SC1: Broadcast ───────────────────────────────────────────────────────────
export function SC1_Broadcast({ match, palette = {}, square = false, only = 'home', parts, sponsorLayer }) {
  const m = match
  const [headRef, headH] = useBoxHeight(170)
  const panelBox = SC_H - headH - SC_CLEAR
  const dark   = _scIsDark(palette.primary)
  const bg     = palette.primary   || (dark ? '#0a1224' : '#f4f3ee')
  const panel  = palette.secondary || (dark ? '#101c38' : '#ffffff')
  const panel2 = bg
  const ink    = palette.ink       || (dark ? '#f4f3ee' : '#0a1224')
  const dim    = _toRgba(ink, 0.55)
  const dimmer = _toRgba(ink, 0.35)
  const rule   = _toRgba(ink, 0.10)
  const accent = palette.accent    || '#ffc233'
  // What the club picked for each element (Brand, "This layout's elements"); each falls back to what the layout always drew.
  const cardFill = pc(parts, 'cardBg', panel)
  const cardEdge = pc(parts, 'cardBorder', rule)
  const divider = pc(parts, 'dividerColor', rule)
  const chipBg = pc(parts, 'badgeBg', accent)
  const chipInk = pc(parts, 'badgeColor', partPicked(parts, 'badgeBg') ? inkOn(chipBg) : '#0a0a0a')
  const motmAccent = pc(parts, 'motmColor', accent)
  const labelInk = pc(parts, 'infoLabelColor', accent)
  const subInk = pc(parts, 'subColor', dim)
  const colHead = pc(parts, 'colHeadColor', dim)
  const numInk = pc(parts, 'numColor', dim)
  const firstInk = pc(parts, 'firstColor', dim)
  const roleInk = pc(parts, 'roleColor', accent)
  const outInk = pc(parts, 'outColor', dim)
  const runsInk = pc(parts, 'statColor', ink)
  const minorInk = pc(parts, 'minorStatColor', dim)
  const extrasInk = pc(parts, 'extrasColor', dim)
  const extrasTotalInk = pc(parts, 'extrasTotalColor', ink)
  const bowlHead = pc(parts, 'bowlHeadColor', accent)
  const wicketInk = pc(parts, 'wicketColor', accent)
  const footBg = pc(parts, 'footerBg', panel)
  const footInk = partPicked(parts, 'footerBg') ? inkOn(footBg) : ink
  const footRule = pc(parts, 'footerRule', rule)

  const TeamPanel = ({ team, accentC, side, panelH = 800 }) => {
    const headerFill = pc(parts, 'bandBg', accentC)
    const headerInk = pc(parts, 'bandColor', partPicked(parts, 'bandBg') ? inkOn(headerFill) : (team.headerInk || '#0a0a0a'))
    const batCount = (team.batting || []).length
    const bowlCount = (team.bowling || []).length
    const totalRows = Math.max(1, batCount + bowlCount)
    const rp = 3
    const bnf = _scRowFont(panelH, 268, totalRows, rp, 24)
    const bff = Math.max(9,  Math.round(bnf * 0.68))
    const brf = Math.max(12, Math.round(bnf * 1.09))
    const bsf = Math.max(9,  Math.round(bnf * 0.59))
    const wnf = bnf
    const wff = bff
    const wwf = Math.max(12, Math.round(bnf * 1.0))
    const wsf = bsf
    const rr = _scRunRate(team)
    return (
    <div style={{ background: cardFill, border: `1px solid ${cardEdge}`, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
      <div style={{ display: 'grid', gridTemplateColumns: 'auto 1fr auto', alignItems: 'center', gap: 18, padding: '14px 22px', background: `linear-gradient(90deg, ${headerFill}, ${headerFill}aa 60%, transparent)`, color: headerInk, borderBottom: `1px solid ${divider}` }}>
        <ClubLogo monogram={team.short} color={headerInk} src={team.logo || null} size={76} shape='shield' />
        <div style={{ minWidth: 0 }}>
          <AutoFitText text={team.name} max={42} min={18} pad={4}
            style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", letterSpacing: 1.5, lineHeight: 1, color: pc(parts, 'clubColor', undefined) }} />
          <div style={{ fontFamily: SC_MONO, fontSize: 12, letterSpacing: 2, marginTop: 4, opacity: 0.75 }}>{side === 'home' ? '1ST INNINGS' : '2ND INNINGS · CHASE'} · {team.overs} OV{rr ? ` · RR ${rr}` : ''}</div>
        </div>
        <div style={{ textAlign: 'right', lineHeight: 0.9 }}>
          <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 68, letterSpacing: -1, color: pc(parts, 'totalColor', undefined) }}>{team.total}{team.wickets < 10 ? `/${team.wickets}` : ''}</div>
        </div>
      </div>
      <div style={{ padding: '8px 18px 4px' }}>
        <div style={{ display: 'grid', gridTemplateColumns: '28px 1fr 1.1fr 46px 40px 34px 34px', gap: 8, fontFamily: SC_MONO, fontSize: 11, letterSpacing: 1.5, color: colHead, padding: '0 2px 6px', borderBottom: `1px solid ${divider}` }}>
          <div>#</div><div>BATTER</div><div>HOW OUT</div>
          <div style={{ textAlign: 'right' }}>R</div><div style={{ textAlign: 'right' }}>B</div><div style={{ textAlign: 'right' }}>4s</div><div style={{ textAlign: 'right' }}>6s</div>
        </div>
        {(team.batting || []).map((p, i) => {
          const dnb = p.didNotBat
          return (
            <div key={i} style={{ display: 'grid', gridTemplateColumns: '28px 1fr 1.1fr 46px 40px 34px 34px', gap: 8, padding: `${rp}px 2px`, alignItems: 'center', borderBottom: i < team.batting.length - 1 ? `1px solid ${divider}` : 'none', opacity: dnb ? 0.4 : 1 }}>
              <div style={{ fontFamily: SC_MONO, fontSize: bsf, color: numInk }}>{p.num}</div>
              <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: bnf, letterSpacing: 0.5, lineHeight: 1.2, overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>
                {p.first && <span style={{ color: firstInk, fontSize: bff, fontWeight: 300 }}>{p.first} </span>}
                <span>{p.last}</span>
                {p.role && <span style={{ fontFamily: SC_MONO, fontSize: 10, color: roleInk, letterSpacing: 1, marginLeft: 4 }}>({p.role})</span>}
              </div>
              <FitLine size={bsf} style={{ fontFamily: SC_BODY, color: outInk }}>{dnb ? 'did not bat' : (p.notOut ? 'not out' : (p.howOut || p.out))}</FitLine>
              <div style={{ textAlign: 'right', fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: brf, lineHeight: 1, color: dnb ? dim : runsInk }}>{dnb ? '—' : (p.notOut ? `${p.r}*` : p.r)}</div>
              <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{dnb ? '—' : p.b}</div>
              <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{dnb ? '—' : p.fours}</div>
              <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{dnb ? '—' : p.sixes}</div>
            </div>
          )
        })}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 56px', padding: '7px 2px', borderTop: `1px solid ${divider}`, fontFamily: SC_MONO, fontSize: 12, color: extrasInk, letterSpacing: 1 }}>
          <div>EXTRAS · {_scExtrasParts(team.extras)}</div>
          <div style={{ textAlign: 'right', color: extrasTotalInk }}>{team.extras?.total ?? 0}</div>
        </div>
      </div>
      <div style={{ padding: '6px 18px 14px', background: pc(parts, 'sc1BowlBg', panel2) }}>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 46px 40px 46px 40px 54px', gap: 8, fontFamily: SC_MONO, fontSize: 11, letterSpacing: 2, color: colHead, padding: '7px 2px 4px', borderBottom: `1px solid ${divider}` }}>
          <div style={{ color: bowlHead }}>{side === 'home' ? `${m.away?.short ?? 'AWAY'} BOWLING` : `${m.home?.short ?? 'HOME'} BOWLING`}</div>
          <div style={{ textAlign: 'right' }}>O</div><div style={{ textAlign: 'right' }}>M</div><div style={{ textAlign: 'right' }}>R</div><div style={{ textAlign: 'right' }}>W</div><div style={{ textAlign: 'right' }}>ECON</div>
        </div>
        {(team.bowling || []).map((p, i) => (
          <div key={i} style={{ display: 'grid', gridTemplateColumns: '1fr 46px 40px 46px 40px 54px', gap: 8, padding: `${rp}px 2px`, alignItems: 'center', borderBottom: i < team.bowling.length - 1 ? `1px solid ${divider}` : 'none' }}>
            <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: wnf, letterSpacing: 0.5, lineHeight: 1.2, overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>
              {p.first && <span style={{ color: firstInk, fontSize: wff, fontWeight: 300 }}>{p.first} </span>}<span>{p.last}</span>
            </div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: wsf }}>{p.o}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: wsf, color: minorInk }}>{p.m}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: wsf }}>{p.r}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: wwf, color: p.w > 0 ? wicketInk : ink }}>{p.w}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: wsf, color: minorInk }}>{(p.econ || 0).toFixed(2)}</div>
          </div>
        ))}
      </div>
    </div>
  )}

  // DELIBERATELY NOT A `LayerRoot`. A scorecard at square renders TWICE, once
  // per side, and both roots would report the same structural ids — so one
  // side's stack would be applied to the other. The landscape root above is
  // the layered one; a square scorecard shows no layout rows.
  if (square) {
    const side = only === 'away' ? 'away' : 'home'
    const team = m[side] || {}
    return (
      <div style={{ width: 1080, height: 1080, position: 'relative', overflow: 'hidden', background: bg, color: ink, fontFamily: SC_BODY }}>
        <Halftone color={ink} opacity={dark ? 0.04 : 0.05} size={12} />
        <div ref={headRef} style={{ padding: '18px 20px 10px' }}>
          <ScMatchup m={m} ink={ink} dim={dim} size={26} />
          <div style={{ padding: '14px 20px', background: pc(parts, 'sc1HeadBg', cardFill), border: `1px solid ${cardEdge}`, display: 'grid', gridTemplateColumns: '1fr auto', alignItems: 'center', gap: 20 }}>
            <div>
              <div style={{ display: 'inline-block', padding: '4px 10px', background: chipBg, color: chipInk, fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 12, letterSpacing: 3 }}>{m.meta?.competition} · {m.meta?.round} · {m.meta?.format}</div>
              <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 32, letterSpacing: 1, lineHeight: 1.05, color: pc(parts, 'title1Color', ink), marginTop: 8 }}>{m.meta?.result}</div>
              <div style={{ fontFamily: SC_MONO, fontSize: 11, letterSpacing: 1.5, color: subInk, marginTop: 4 }}>{m.meta?.date} · {m.meta?.venue}</div>
            </div>
            {m.meta?.motm?.last && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 14px', background: pc(parts, 'motmBg', `${motmAccent}1a`), border: `1px solid ${motmAccent}66` }}>
                <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 22, color: motmAccent, lineHeight: 1 }}>★</div>
                <div>
                  <div style={{ fontFamily: SC_MONO, fontSize: 9, color: motmAccent, letterSpacing: 2, fontWeight: 600 }}>{pt(parts, 'motmLabel', 'PLAYER OF THE MATCH')}</div>
                  <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 18, color: pc(parts, 'motmNameColor', ink), letterSpacing: 1, lineHeight: 1, marginTop: 3 }}>{(m.meta?.motm?.first || '').toUpperCase()} {m.meta?.motm?.last}</div>
                  <div style={{ fontFamily: SC_MONO, fontSize: 10, color: dim, marginTop: 3 }}>{m.meta?.motm?.line}</div>
                </div>
              </div>
            )}
          </div>
        </div>
        <div style={{ padding: '0 20px', height: panelBox }}>
          <TeamPanel team={team} accentC={team.color || (side === 'home' ? '#1a4eb8' : '#cc1f2c')} side={side} panelH={panelBox} />
        </div>
        <ScSponsorFooter width={1080} height={1080} bg={footBg} ink={footInk} rule={footRule} />
        {/* Not a LayerRoot, so the editor's blocks do not reach this page: it hands the
            sponsor grid over already placed at scSponsorSlot(1080, 1080). */}
        {sponsorLayer || null}
        <GrainSVG opacity={dark ? 0.22 : 0.16} id={`sc1g-${side}`} />
      </div>
    )
  }

  return (
    <LayerRoot style={{ width: 1920, height: 1080, position: 'relative', overflow: 'hidden', background: bg, color: ink, fontFamily: SC_BODY }}>
      <Halftone color={ink} opacity={dark ? 0.04 : 0.05} size={12} />
      <div ref={headRef} style={{ padding: '18px 24px 12px' }}>
        <ScMatchup m={m} ink={ink} dim={dim} size={30} />
        <div style={{ padding: '16px 24px', background: pc(parts, 'sc1HeadBg', cardFill), border: `1px solid ${cardEdge}`, display: 'grid', gridTemplateColumns: '1.4fr 1fr auto', alignItems: 'center', gap: 28 }}>
          <div>
            <div style={{ display: 'inline-block', padding: '4px 10px', background: chipBg, color: chipInk, fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 13, letterSpacing: 3 }}>{m.meta?.competition} · {m.meta?.round} · {m.meta?.format}</div>
            <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 42, letterSpacing: 1, lineHeight: 1.02, color: pc(parts, 'title1Color', ink), marginTop: 8 }}>{m.meta?.result}</div>
            <div style={{ fontFamily: SC_MONO, fontSize: 12, letterSpacing: 1.5, color: subInk, marginTop: 4 }}>{m.meta?.date} · {m.meta?.venue}</div>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '3px 14px', paddingLeft: 24, borderLeft: `1px solid ${divider}`, fontFamily: SC_MONO, fontSize: 12 }}>
            <span style={{ color: labelInk, fontWeight: 600, letterSpacing: 1.5 }}>TOSS</span><span style={{ color: ink, fontFamily: SC_BODY }}>{m.meta?.toss}</span>
            <span style={{ color: labelInk, fontWeight: 600, letterSpacing: 1.5 }}>GROUND</span><span style={{ color: ink, fontFamily: SC_BODY }}>{m.meta?.venue}</span>
            <span style={{ color: labelInk, fontWeight: 600, letterSpacing: 1.5 }}>COMPETITION</span><span style={{ color: ink, fontFamily: SC_BODY }}>{m.meta?.competition}</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '10px 16px', background: pc(parts, 'motmBg', `${motmAccent}1a`), border: `1px solid ${motmAccent}66` }}>
            <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 26, color: motmAccent, lineHeight: 1 }}>★</div>
            <div>
              <div style={{ fontFamily: SC_MONO, fontSize: 10, color: motmAccent, letterSpacing: 2, fontWeight: 600 }}>{pt(parts, 'motmLabel', 'PLAYER OF THE MATCH')}</div>
              <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 22, color: pc(parts, 'motmNameColor', ink), letterSpacing: 1, lineHeight: 1, marginTop: 4 }}>{(m.meta?.motm?.first || '').toUpperCase()} {m.meta?.motm?.last}</div>
              <div style={{ fontFamily: SC_MONO, fontSize: 11, color: dim, marginTop: 4 }}>{m.meta?.motm?.line}</div>
            </div>
          </div>
        </div>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, padding: '0 24px', height: panelBox }}>
        <TeamPanel team={m.home || {}} accentC={m.home?.color || '#1a4eb8'} side='home' panelH={panelBox} />
        <TeamPanel team={m.away || {}} accentC={m.away?.color || '#cc1f2c'} side='away' panelH={panelBox} />
      </div>
      <ScSponsorFooter bg={footBg} ink={footInk} rule={footRule} />
      <GrainSVG opacity={dark ? 0.22 : 0.16} id='sc1g' />
    </LayerRoot>
  )
}

registerParts({
  SC1: [
    colorPart('badgeBg', 'Competition tag', 'Match heading', (p) => p.accent),
    colorPart('badgeColor', 'Competition tag text', 'Match heading', () => '#0a0a0a'),
    colorPart('title1Color', 'Result line', 'Match heading', (p) => p.ink),
    colorPart('subColor', 'Date and venue line', 'Match heading', (p) => p.ink),
    colorPart('infoLabelColor', 'Toss, ground and competition labels', 'Match heading', (p) => p.accent),
    colorPart('sc1HeadBg', 'Match heading box (result, toss, player of the match)', 'Match heading', null, { autoLabel: 'Same as the team panels' }),
    colorPart('cardBg', 'Team panels', 'Match heading', (p) => p.secondary),
    colorPart('cardBorder', 'Panel outlines', 'Match heading', (p) => p.ink),
    textPart('motmLabel', 'Player of the match wording', 'Player of the match', () => 'PLAYER OF THE MATCH'),
    colorPart('motmColor', 'Player of the match label and star', 'Player of the match', (p) => p.accent),
    colorPart('motmBg', 'Player of the match box', 'Player of the match', (p) => p.accent),
    colorPart('motmNameColor', 'Player of the match name', 'Player of the match', (p) => p.ink),
    colorPart('bandBg', 'Team header band', 'Team headers', null, { autoLabel: 'Each team colour' }),
    colorPart('bandColor', 'Team header text', 'Team headers', () => '#0a0a0a'),
    colorPart('clubColor', 'Team name', 'Team headers', () => '#0a0a0a'),
    colorPart('totalColor', 'Team total', 'Team headers', () => '#0a0a0a'),
    colorPart('colHeadColor', 'Column headings', 'Batting and bowling', (p) => p.ink),
    colorPart('numColor', 'Batting order number', 'Batting and bowling', (p) => p.ink),
    colorPart('nameColor', 'Surnames', 'Batting and bowling', (p) => p.ink),
    colorPart('firstColor', 'First names', 'Batting and bowling', (p) => p.ink),
    colorPart('roleColor', 'Captain and keeper tags', 'Batting and bowling', (p) => p.accent),
    colorPart('outColor', 'How out', 'Batting and bowling', (p) => p.ink),
    colorPart('statColor', 'Runs scored', 'Batting and bowling', (p) => p.ink),
    colorPart('minorStatColor', 'Balls, 4s, 6s, maidens and economy', 'Batting and bowling', (p) => p.ink),
    colorPart('dividerColor', 'Row dividers', 'Batting and bowling', (p) => p.ink),
    colorPart('extrasColor', 'Extras line', 'Batting and bowling', (p) => p.ink),
    colorPart('extrasTotalColor', 'Extras total', 'Batting and bowling', (p) => p.ink),
    colorPart('bowlHeadColor', 'Bowling heading', 'Batting and bowling', (p) => p.accent),
    colorPart('wicketColor', 'Wickets taken', 'Batting and bowling', (p) => p.accent),
    colorPart('sc1BowlBg', 'Bowling section background', 'Batting and bowling', (p) => p.primary),
    colorPart('footerBg', 'Sponsor bar', 'Footer', (p) => p.secondary),
    colorPart('footerRule', 'Sponsor bar outline', 'Footer', (p) => p.ink),
  ],
})

// ─── SC2: Brutalist ───────────────────────────────────────────────────────────
export function SC2_Brutalist({ match, palette = {}, square = false, only = 'home', parts, sponsorLayer }) {
  const m = match
  const [headRef, headH] = useBoxHeight(150)
  const panelBox = SC_H - headH - SC_CLEAR
  const texture = usePostLook().texture !== false
  const dark     = _scIsDark(palette.primary)
  const bg       = palette.primary   || (dark ? '#0a0a0c' : '#f0ece2')
  const ink      = palette.ink       || (dark ? '#f0ece2' : '#0a0a0c')
  const dim      = _toRgba(ink, 0.55)
  const dimmer   = _toRgba(ink, 0.32)
  const rule     = _toRgba(ink, 0.18)
  const ruleStrong = _toRgba(ink, dark ? 0.7 : 0.85)
  const accent   = palette.accent    || (dark ? '#ffc233' : '#cc1f2c')
  const stripe   = _toRgba(ink, 0.04)
  // What the club picked for each element (Brand, "This layout's elements"); each falls back to what the layout always drew.
  const headFill = pc(parts, 'headerBg', accent)
  const headInk = pc(parts, 'sc2HeaderInk', partPicked(parts, 'headerBg') ? inkOn(headFill) : (dark ? '#0a0a0c' : '#f0ece2'))
  const headRule = pc(parts, 'headerRule', ruleStrong)
  const heavy = pc(parts, 'sc2RuleColor', ruleStrong)
  const divider = pc(parts, 'dividerColor', rule)
  const stripeFill = pc(parts, 'sc2StripeColor', stripe)
  const bandFill = pc(parts, 'bandBg', ink)
  const bandInk = pc(parts, 'bandColor', partPicked(parts, 'bandBg') ? inkOn(bandFill) : bg)
  const sectionInk = pc(parts, 'sc2SectionColor', accent)
  const colHead = pc(parts, 'colHeadColor', dim)
  const firstInk = pc(parts, 'firstColor', dim)
  const roleInk = pc(parts, 'roleColor', accent)
  const outInk = pc(parts, 'outColor', dim)
  const runsInk = pc(parts, 'statColor', ink)
  const minorInk = pc(parts, 'minorStatColor', dim)
  const extrasInk = pc(parts, 'extrasColor', dim)
  const extrasTotalInk = pc(parts, 'extrasTotalColor', ink)
  const wicketInk = pc(parts, 'wicketColor', accent)
  const footBg = pc(parts, 'footerBg', ink)
  const footInk = partPicked(parts, 'footerBg') ? inkOn(footBg) : bg
  const footRule = pc(parts, 'footerRule', accent)

  const TeamCol = ({ team, side, panelH = 760 }) => {
    const batCount = (team.batting || []).length
    const bowlCount = (team.bowling || []).length
    const totalRows = Math.max(1, batCount + bowlCount)
    const rp = 3
    const bnf = _scRowFont(panelH, 330, totalRows, rp, 22)
    const bff = Math.max(9,  Math.round(bnf * 0.65))
    const brf = Math.max(12, Math.round(bnf * 1.1))
    const bsf = Math.max(9,  Math.round(bnf * 0.60))
    const wnf = bnf
    const wff = bff
    const wwf = Math.max(12, Math.round(bnf * 1.0))
    const wsf = bsf
    const rr = _scRunRate(team)
    return (
    <div style={{ borderLeft: `2px solid ${heavy}`, borderRight: `2px solid ${heavy}`, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
      <div style={{ background: bandFill, color: bandInk, padding: '16px 22px', display: 'grid', gridTemplateColumns: 'auto 1fr auto', alignItems: 'center', gap: 18, borderBottom: `2px solid ${heavy}` }}>
        <ClubLogo monogram={team.short} color={bandInk} src={team.logo || null} size={70} shape='shield' />
        <div style={{ minWidth: 0 }}>
          <div style={{ fontFamily: SC_MONO, fontSize: 11, letterSpacing: 3, opacity: 0.65 }}>{side === 'home' ? '1ST INNINGS' : '2ND INNINGS'} · {team.overs} OV{rr ? ` · RR ${rr}` : ''}</div>
          <AutoFitText text={team.name} max={52} min={20} pad={4}
            style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", letterSpacing: 1, lineHeight: 0.95, marginTop: 2, color: pc(parts, 'clubColor', undefined) }} />
        </div>
        <div style={{ textAlign: 'right' }}>
          <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 64, letterSpacing: -1, lineHeight: 0.9, color: pc(parts, 'totalColor', accent) }}>{team.total}{team.wickets < 10 ? `/${team.wickets}` : ''}</div>
        </div>
      </div>
      <div style={{ padding: '10px 18px 0' }}>
        <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 18, letterSpacing: 2, color: sectionInk, paddingBottom: 6, borderBottom: `2px solid ${heavy}` }}>BATTING</div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.1fr 44px 38px 32px 32px', gap: 8, fontFamily: SC_MONO, fontSize: 10, letterSpacing: 1.5, color: colHead, padding: '6px 0', borderBottom: `1px solid ${divider}` }}>
          <div>BATTER</div><div>HOW OUT</div><div style={{ textAlign: 'right' }}>R</div><div style={{ textAlign: 'right' }}>B</div><div style={{ textAlign: 'right' }}>4s</div><div style={{ textAlign: 'right' }}>6s</div>
        </div>
        {(team.batting || []).map((p, i) => {
          const dnb = p.didNotBat
          return (
            <div key={i} style={{ display: 'grid', gridTemplateColumns: '1fr 1.1fr 44px 38px 32px 32px', gap: 8, padding: `${rp}px 0`, alignItems: 'center', borderBottom: i < team.batting.length - 1 ? `1px solid ${divider}` : 'none', background: i % 2 === 0 ? stripeFill : 'transparent', opacity: dnb ? 0.35 : 1 }}>
              <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: bnf, letterSpacing: 0.5, lineHeight: 1.2, overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>
                {p.first && <span style={{ color: firstInk, fontSize: bff, fontWeight: 300 }}>{p.first} </span>}<span>{p.last}</span>
                {p.role && <span style={{ fontFamily: SC_MONO, fontSize: 9, color: roleInk, letterSpacing: 1 }}> ({p.role})</span>}
              </div>
              <FitLine size={bsf} style={{ fontFamily: SC_BODY, color: outInk, fontStyle: 'italic' }}>{dnb ? 'did not bat' : (p.notOut ? 'not out' : (p.howOut || p.out))}</FitLine>
              <div style={{ textAlign: 'right', fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: brf, lineHeight: 1, color: dnb ? dim : runsInk, letterSpacing: -0.5 }}>{dnb ? '—' : (p.notOut ? `${p.r}*` : p.r)}</div>
              <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{dnb ? '—' : p.b}</div>
              <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{dnb ? '—' : p.fours}</div>
              <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{dnb ? '—' : p.sixes}</div>
            </div>
          )
        })}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 56px', padding: '6px 0', borderTop: `2px solid ${heavy}`, fontFamily: SC_MONO, fontSize: 11, color: extrasInk, letterSpacing: 1 }}>
          <div>EXTRAS · {_scExtrasParts(team.extras)}</div>
          <div style={{ textAlign: 'right', color: extrasTotalInk, fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 18 }}>{team.extras?.total ?? 0}</div>
        </div>
      </div>
      <div style={{ padding: '10px 18px 14px' }}>
        <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 18, letterSpacing: 2, color: sectionInk, paddingBottom: 6, borderBottom: `2px solid ${heavy}` }}>{side === 'home' ? `${m.away?.short ?? 'AWAY'} BOWLING` : `${m.home?.short ?? 'HOME'} BOWLING`}</div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 42px 38px 42px 38px 56px', gap: 8, fontFamily: SC_MONO, fontSize: 10, letterSpacing: 1.5, color: colHead, padding: '6px 0', borderBottom: `1px solid ${divider}` }}>
          <div>BOWLER</div><div style={{ textAlign: 'right' }}>O</div><div style={{ textAlign: 'right' }}>M</div><div style={{ textAlign: 'right' }}>R</div><div style={{ textAlign: 'right' }}>W</div><div style={{ textAlign: 'right' }}>ECON</div>
        </div>
        {(team.bowling || []).map((p, i) => (
          <div key={i} style={{ display: 'grid', gridTemplateColumns: '1fr 42px 38px 42px 38px 56px', gap: 8, padding: `${rp}px 0`, alignItems: 'center', borderBottom: i < team.bowling.length - 1 ? `1px solid ${divider}` : 'none', background: i % 2 === 0 ? stripeFill : 'transparent' }}>
            <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: wnf, letterSpacing: 0.5, lineHeight: 1.2, overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>
              {p.first && <span style={{ color: firstInk, fontSize: wff, fontWeight: 300 }}>{p.first} </span>}<span>{p.last}</span>
            </div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: wsf }}>{p.o}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: wsf, color: minorInk }}>{p.m}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: wsf }}>{p.r}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: wwf, color: p.w > 0 ? wicketInk : ink, lineHeight: 1 }}>{p.w}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: wsf, color: minorInk }}>{(p.econ || 0).toFixed(2)}</div>
          </div>
        ))}
      </div>
    </div>
  )}

  // DELIBERATELY NOT A `LayerRoot`. A scorecard at square renders TWICE, once
  // per side, and both roots would report the same structural ids — so one
  // side's stack would be applied to the other. The landscape root above is
  // the layered one; a square scorecard shows no layout rows.
  if (square) {
    const side = only === 'away' ? 'away' : 'home'
    return (
      <div style={{ width: 1080, height: 1080, position: 'relative', overflow: 'hidden', background: bg, color: ink, fontFamily: SC_BODY }}>
        <Stripes color={ink} opacity={0.04} gap={6} angle={0} />
        <Halftone color={ink} opacity={dark ? 0.05 : 0.06} size={12} />
        <div style={{ position: 'absolute', right: -30, top: 200, fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 200, lineHeight: 0.8, color: ink, opacity: 0.04, letterSpacing: -10, userSelect: 'none', ...(texture ? null : { display: 'none' }) }}>FINAL</div>
        <div ref={headRef} style={{ background: headFill, color: headInk, padding: '16px 24px', display: 'grid', gridTemplateColumns: '1fr auto', alignItems: 'center', gap: 24, borderBottom: `2px solid ${headRule}` }}>
          <div style={{ gridColumn: '1 / -1' }}><ScMatchup m={m} ink={headInk} dim={headInk} size={26} style={{ marginBottom: 0 }} /></div>
          <div>
            <div style={{ fontFamily: SC_MONO, fontSize: 11, letterSpacing: 3, opacity: 0.85, color: pc(parts, 'roundColor', undefined) }}>// {m.meta?.competition} · {m.meta?.round} · {m.meta?.format}</div>
            <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 38, letterSpacing: 1, lineHeight: 1.02, marginTop: 4, color: pc(parts, 'title1Color', undefined) }}>{m.meta?.result}</div>
            <div style={{ fontFamily: SC_MONO, fontSize: 11, letterSpacing: 2, opacity: 0.85, marginTop: 4, color: pc(parts, 'subColor', undefined) }}>{m.meta?.date} · {(m.meta?.venue || '').toUpperCase()}</div>
          </div>
          {m.meta?.motm?.last && (
            <div style={{ padding: '8px 14px', background: pc(parts, 'motmBg', bg), color: accent, border: `2px solid ${pc(parts, 'motmBorder', ruleStrong)}` }}>
              <div style={{ fontFamily: SC_MONO, fontSize: 9, letterSpacing: 2, fontWeight: 700, color: pc(parts, 'motmColor', ink) }}>{`★ ${pt(parts, 'motmLabel', 'PLAYER OF THE MATCH')}`}</div>
              <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 22, color: pc(parts, 'motmNameColor', ink), letterSpacing: 1, lineHeight: 1, marginTop: 3 }}>{(m.meta?.motm?.first || '').toUpperCase()} {m.meta?.motm?.last}</div>
              <div style={{ fontFamily: SC_MONO, fontSize: 10, color: ink, opacity: 0.7, marginTop: 3 }}>{m.meta?.motm?.line}</div>
            </div>
          )}
        </div>
        <div style={{ height: panelBox }}>
          <TeamCol team={m[side] || {}} side={side} panelH={panelBox} />
        </div>
        <ScSponsorFooter width={1080} height={1080} bg={footBg} ink={footInk} rule={ruleStrong} style={{ borderRadius: 0, borderTop: `3px solid ${footRule}` }} />
        {/* Not a LayerRoot, so the editor's blocks do not reach this page: it hands the
            sponsor grid over already placed at scSponsorSlot(1080, 1080). */}
        {sponsorLayer || null}
        <GrainSVG opacity={dark ? 0.28 : 0.18} id={`sc2g-${side}`} />
      </div>
    )
  }

  return (
    <LayerRoot style={{ width: 1920, height: 1080, position: 'relative', overflow: 'hidden', background: bg, color: ink, fontFamily: SC_BODY }}>
      <Stripes color={ink} opacity={0.04} gap={6} angle={0} />
      <Halftone color={ink} opacity={dark ? 0.05 : 0.06} size={12} />
      <div style={{ position: 'absolute', right: -30, top: 200, fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 360, lineHeight: 0.8, color: ink, opacity: 0.04, letterSpacing: -10, userSelect: 'none', ...(texture ? null : { display: 'none' }) }}>FINAL</div>
      <div ref={headRef} style={{ background: headFill, color: headInk, padding: '18px 32px', display: 'grid', gridTemplateColumns: '1.4fr 1fr auto', alignItems: 'center', gap: 32, borderBottom: `2px solid ${headRule}` }}>
        <div style={{ gridColumn: '1 / -1' }}><ScMatchup m={m} ink={headInk} dim={headInk} size={30} style={{ marginBottom: 0 }} /></div>
        <div>
          <div style={{ fontFamily: SC_MONO, fontSize: 12, letterSpacing: 3, opacity: 0.85, color: pc(parts, 'roundColor', undefined) }}>// {m.meta?.competition} · {m.meta?.round} · {m.meta?.format}</div>
          <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 52, letterSpacing: 1, lineHeight: 1, marginTop: 4, color: pc(parts, 'title1Color', undefined) }}>{m.meta?.result}</div>
          <div style={{ fontFamily: SC_MONO, fontSize: 12, letterSpacing: 2, opacity: 0.85, marginTop: 4, color: pc(parts, 'subColor', undefined) }}>{m.meta?.date} · {(m.meta?.venue || '').toUpperCase()}</div>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '3px 14px', fontFamily: SC_BODY, fontSize: 12, paddingLeft: 24, borderLeft: `2px solid ${heavy}` }}>
          <span style={{ fontWeight: 700, letterSpacing: 1.5, fontFamily: SC_MONO, color: pc(parts, 'infoLabelColor', undefined) }}>TOSS</span><span>{m.meta?.toss}</span>
          <span style={{ fontWeight: 700, letterSpacing: 1.5, fontFamily: SC_MONO, color: pc(parts, 'infoLabelColor', undefined) }}>GROUND</span><span>{m.meta?.venue}</span>
          <span style={{ fontWeight: 700, letterSpacing: 1.5, fontFamily: SC_MONO, color: pc(parts, 'infoLabelColor', undefined) }}>COMPETITION</span><span>{m.meta?.competition}</span>
        </div>
        <div style={{ padding: '10px 16px', background: pc(parts, 'motmBg', bg), color: accent, border: `2px solid ${pc(parts, 'motmBorder', ruleStrong)}` }}>
          <div style={{ fontFamily: SC_MONO, fontSize: 10, letterSpacing: 2, fontWeight: 700, color: pc(parts, 'motmColor', ink) }}>{`★ ${pt(parts, 'motmLabel', 'PLAYER OF THE MATCH')}`}</div>
          <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 28, color: pc(parts, 'motmNameColor', ink), letterSpacing: 1, lineHeight: 1, marginTop: 4 }}>{(m.meta?.motm?.first || '').toUpperCase()} {m.meta?.motm?.last}</div>
          <div style={{ fontFamily: SC_MONO, fontSize: 11, color: ink, opacity: 0.7, marginTop: 4 }}>{m.meta?.motm?.line}</div>
        </div>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', height: panelBox }}>
        <TeamCol team={m.home || {}} side='home' panelH={panelBox} />
        <TeamCol team={m.away || {}} side='away' panelH={panelBox} />
      </div>
      <ScSponsorFooter bg={footBg} ink={footInk} rule={ruleStrong} style={{ borderRadius: 0, borderTop: `3px solid ${footRule}` }} />
      <GrainSVG opacity={dark ? 0.28 : 0.18} id='sc2g' />
    </LayerRoot>
  )
}

registerParts({
  SC2: [
    colorPart('headerBg', 'Heading bar', 'Match heading', (p) => p.accent),
    colorPart('sc2HeaderInk', 'Heading bar text', 'Match heading', (p) => (_scIsDark(p.primary) ? '#0a0a0c' : '#f0ece2')),
    colorPart('headerRule', 'Line under the heading bar', 'Match heading', (p) => p.ink),
    colorPart('roundColor', 'Competition and round line', 'Match heading', (p) => (_scIsDark(p.primary) ? '#0a0a0c' : '#f0ece2')),
    colorPart('title1Color', 'Result line', 'Match heading', (p) => (_scIsDark(p.primary) ? '#0a0a0c' : '#f0ece2')),
    colorPart('subColor', 'Date and venue line', 'Match heading', (p) => (_scIsDark(p.primary) ? '#0a0a0c' : '#f0ece2')),
    colorPart('infoLabelColor', 'Toss, ground and competition labels', 'Match heading', (p) => (_scIsDark(p.primary) ? '#0a0a0c' : '#f0ece2')),
    textPart('motmLabel', 'Player of the match wording', 'Player of the match', () => 'PLAYER OF THE MATCH'),
    colorPart('motmBg', 'Player of the match box', 'Player of the match', (p) => p.primary),
    colorPart('motmBorder', 'Player of the match outline', 'Player of the match', (p) => p.ink),
    colorPart('motmColor', 'Player of the match label', 'Player of the match', (p) => p.ink),
    colorPart('motmNameColor', 'Player of the match name', 'Player of the match', (p) => p.ink),
    colorPart('bandBg', 'Team name band', 'Team headers', (p) => p.ink),
    colorPart('bandColor', 'Team name band text', 'Team headers', (p) => p.primary),
    colorPart('clubColor', 'Team name', 'Team headers', (p) => p.primary),
    colorPart('totalColor', 'Team total', 'Team headers', (p) => p.accent),
    colorPart('sc2SectionColor', 'Batting and bowling headings', 'Batting and bowling', (p) => p.accent),
    colorPart('sc2RuleColor', 'Heavy rules', 'Batting and bowling', (p) => p.ink),
    colorPart('dividerColor', 'Row dividers', 'Batting and bowling', (p) => p.ink),
    colorPart('sc2StripeColor', 'Row stripes', 'Batting and bowling', (p) => p.ink),
    colorPart('colHeadColor', 'Column headings', 'Batting and bowling', (p) => p.ink),
    colorPart('nameColor', 'Surnames', 'Batting and bowling', (p) => p.ink),
    colorPart('firstColor', 'First names', 'Batting and bowling', (p) => p.ink),
    colorPart('roleColor', 'Captain and keeper tags', 'Batting and bowling', (p) => p.accent),
    colorPart('outColor', 'How out', 'Batting and bowling', (p) => p.ink),
    colorPart('statColor', 'Runs scored', 'Batting and bowling', (p) => p.ink),
    colorPart('minorStatColor', 'Balls, 4s, 6s, maidens and economy', 'Batting and bowling', (p) => p.ink),
    colorPart('extrasColor', 'Extras line', 'Batting and bowling', (p) => p.ink),
    colorPart('extrasTotalColor', 'Extras total', 'Batting and bowling', (p) => p.ink),
    colorPart('wicketColor', 'Wickets taken', 'Batting and bowling', (p) => p.accent),
    colorPart('footerBg', 'Sponsor bar', 'Footer', (p) => p.ink),
    colorPart('footerRule', 'Line over the sponsor bar', 'Footer', (p) => p.accent),
  ],
})

// ─── SC3: Dashboard ───────────────────────────────────────────────────────────
export function SC3_Dashboard({ match, palette = {}, square = false, only = 'home', parts, sponsorLayer }) {
  const m = match
  const [headRef, headH] = useBoxHeight(170)
  const panelBox = SC_H - headH - SC_CLEAR
  const dark   = _scIsDark(palette.primary)
  const bg     = palette.primary   || (dark ? '#0e1116' : '#f3f4f6')
  const card   = palette.secondary || (dark ? '#171b22' : '#ffffff')
  const ink    = palette.ink       || (dark ? '#e5e7eb' : '#111827')
  const dim    = _toRgba(ink, 0.55)
  const dimmer = _toRgba(ink, 0.40)
  const rule   = _toRgba(ink, 0.08)
  const accent = palette.accent    || '#2563eb'
  const win    = palette.accent    || '#10b981'
  // What the club picked for each element (Brand, "This layout's elements"); each falls back to what the layout always drew.
  const cardFill = pc(parts, 'cardBg', card)
  const cardEdge = pc(parts, 'cardBorder', rule)
  const divider = pc(parts, 'dividerColor', rule)
  const motmAccent = pc(parts, 'motmColor', win)
  const colHead = pc(parts, 'colHeadColor', dim)
  const nameInk = pc(parts, 'nameColor', ink)
  const firstInk = pc(parts, 'firstColor', dim)
  const roleInk = pc(parts, 'roleColor', accent)
  const roleFill = pc(parts, 'sc3RoleBg', `${roleInk}22`)
  const outInk = pc(parts, 'outColor', dim)
  const runsInk = pc(parts, 'statColor', ink)
  const minorInk = pc(parts, 'minorStatColor', dim)
  const extrasInk = pc(parts, 'extrasColor', dim)
  const extrasTotalInk = pc(parts, 'extrasTotalColor', ink)
  const wicketInk = pc(parts, 'wicketColor', accent)
  const footBg = pc(parts, 'footerBg', card)
  const footInk = partPicked(parts, 'footerBg') ? inkOn(footBg) : ink
  const footRule = pc(parts, 'footerRule', rule)

  const Card = ({ children, style }) => (
    <div style={{ background: cardFill, borderRadius: 16, border: `1px solid ${cardEdge}`, boxShadow: dark ? '0 1px 0 rgba(255,255,255,0.04)' : '0 1px 2px rgba(17,24,39,0.06)', padding: 18, ...style }}>{children}</div>
  )

  const TeamCard = ({ team, accentC, side, panelH = 760 }) => {
    const batCount = (team.batting || []).length
    const bowlCount = (team.bowling || []).length
    const totalRows = Math.max(1, batCount + bowlCount)
    // The panel is 760 tall and its header, extras line and column heads take about
    // 260 of that, so every row (batters and bowlers) shares the other 498. A side
    // with 12 batters and 9 bowlers used to run off the bottom of the card and lose
    // its last bowlers; the padding now shrinks with the row so the rows always fit.
    const rowH = Math.max(14, Math.min(28, Math.floor((panelH - 282) / totalRows)))
    const sc = rowH / 28
    const bnf = Math.max(11, Math.round(14 * sc))
    const rp = rowH >= 28 ? 5 : Math.max(1, Math.floor((rowH - 1 - bnf * 1.25) / 2))
    const bff = Math.max(9, Math.round(12 * sc))
    const brf = Math.max(12, Math.round(16 * sc))
    const bsf = Math.max(9, Math.round(11 * sc))
    const wwf = Math.max(12, Math.round(16 * sc))
    const rr = _scRunRate(team)
    const tileInk = pc(parts, 'sc3TileColor', accentC)
    return (
    <Card style={{ display: 'flex', flexDirection: 'column', padding: 0, overflow: 'hidden' }}>
      <div style={{ display: 'grid', gridTemplateColumns: 'auto 1fr auto', alignItems: 'center', gap: 16, padding: '18px 20px', borderBottom: `1px solid ${divider}` }}>
        {team.logo
          ? <img src={team.logo} alt={team.short} style={{ width: 68, height: 68, objectFit: 'contain', borderRadius: 8 }} />
          : <div style={{ width: 68, height: 68, borderRadius: 12, background: pc(parts, 'sc3TileBg', `${tileInk}22`), color: tileInk, display: 'grid', placeItems: 'center', fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 26, letterSpacing: 1, whiteSpace: 'nowrap' }}>{tileCode(team.short || team.name)}</div>
        }
        <div style={{ minWidth: 0 }}>
          <div style={{ fontFamily: SC_BODY, fontSize: 12, letterSpacing: 1.5, color: dim, fontWeight: 500 }}>{side === 'home' ? '1ST INNINGS' : '2ND INNINGS'} · {team.overs} ov{rr ? ` · RR ${rr}` : ''}</div>
          <AutoFitText text={team.name} max={28} min={14} pad={4}
            style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", letterSpacing: 0.5, lineHeight: 1.1, color: pc(parts, 'clubColor', ink) }} />
        </div>
        <div style={{ textAlign: 'right' }}>
          <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 44, lineHeight: 0.9, color: pc(parts, 'totalColor', ink), letterSpacing: -1 }}>{team.total}{team.wickets < 10 ? `/${team.wickets}` : ''}</div>
        </div>
      </div>
      <div style={{ padding: '10px 20px 4px' }}>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.1fr 42px 38px 32px 32px', gap: 10, alignItems: 'center', marginBottom: 4, paddingBottom: 4, borderBottom: `1px solid ${divider}` }}>
          {['BATTER','HOW OUT','R','B','4s','6s'].map((h, i) => <div key={i} style={{ textAlign: i > 1 ? 'right' : 'left', fontFamily: SC_BODY, fontSize: 10, letterSpacing: 2, color: colHead, fontWeight: 600 }}>{h}</div>)}
        </div>
        {(team.batting || []).map((p, i) => {
          const dnb = p.didNotBat
          return (
            <div key={i} style={{ display: 'grid', gridTemplateColumns: '1fr 1.1fr 42px 38px 32px 32px', gap: 10, padding: `${rp}px 0`, alignItems: 'center', borderBottom: i < team.batting.length - 1 ? `1px solid ${divider}` : 'none', opacity: dnb ? 0.4 : 1 }}>
              <div style={{ fontFamily: SC_BODY, fontSize: bnf, fontWeight: 600, color: nameInk, overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis' }}>
                {p.first && <span style={{ color: firstInk, fontSize: bff, fontWeight: 400 }}>{p.first} </span>}<span>{p.last}</span>
                {p.role && <span style={{ fontSize: 9, fontWeight: 600, letterSpacing: 1, padding: '1px 5px', borderRadius: 4, background: roleFill, color: roleInk }}> {p.role}</span>}
              </div>
              <FitLine size={bsf} style={{ fontFamily: SC_BODY, color: outInk }}>{dnb ? 'did not bat' : (p.notOut ? 'not out' : (p.howOut || p.out))}</FitLine>
              <div style={{ textAlign: 'right', fontFamily: SC_BODY, fontSize: brf, fontWeight: 700, color: dnb ? dim : runsInk, lineHeight: 1 }}>{dnb ? '—' : (p.notOut ? `${p.r}*` : p.r)}</div>
              <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{dnb ? '—' : p.b}</div>
              <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{dnb ? '—' : p.fours}</div>
              <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{dnb ? '—' : p.sixes}</div>
            </div>
          )
        })}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr auto', padding: '6px 0', borderTop: `1px solid ${divider}`, fontFamily: SC_BODY, fontSize: 11, color: extrasInk }}>
          <div>Extras · {_scExtrasParts(team.extras)}</div>
          <div style={{ fontWeight: 700, color: extrasTotalInk }}>{team.extras?.total ?? 0}</div>
        </div>
      </div>
      <div style={{ padding: '6px 20px 14px' }}>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 42px 38px 42px 38px 50px', gap: 10, alignItems: 'center', paddingTop: 8, paddingBottom: 4, borderTop: `1px solid ${divider}`, borderBottom: `1px solid ${divider}` }}>
          {[side === 'home' ? `${m.away?.short ?? 'AWAY'} BOWLING` : `${m.home?.short ?? 'HOME'} BOWLING`, 'O','M','R','W','ECON'].map((h, i) => (
            <div key={i} style={{ textAlign: i > 0 ? 'right' : 'left', fontFamily: SC_BODY, fontSize: 10, letterSpacing: i === 0 ? 2 : 1.5, color: i === 0 ? pc(parts, 'bowlHeadColor', dim) : pc(parts, 'colHeadColor', dimmer), fontWeight: i === 0 ? 600 : 500 }}>{h}</div>
          ))}
        </div>
        {(team.bowling || []).map((p, i) => (
          <div key={i} style={{ display: 'grid', gridTemplateColumns: '1fr 42px 38px 42px 38px 50px', gap: 10, padding: `${rp}px 0`, alignItems: 'center', borderBottom: i < team.bowling.length - 1 ? `1px solid ${divider}` : 'none' }}>
            <div style={{ fontFamily: SC_BODY, fontSize: bnf, fontWeight: 600, color: nameInk, overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis' }}>
              {p.first && <span style={{ color: firstInk, fontSize: bff, fontWeight: 400 }}>{p.first} </span>}<span>{p.last}</span>
            </div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{p.o}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{p.m}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{p.r}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_BODY, fontSize: wwf, fontWeight: 700, color: p.w > 0 ? wicketInk : ink, lineHeight: 1 }}>{p.w}</div>
            <div style={{ textAlign: 'right', fontFamily: SC_MONO, fontSize: bsf, color: minorInk }}>{(p.econ || 0).toFixed(2)}</div>
          </div>
        ))}
      </div>
    </Card>
  )}

  // DELIBERATELY NOT A `LayerRoot`. A scorecard at square renders TWICE, once
  // per side, and both roots would report the same structural ids — so one
  // side's stack would be applied to the other. The landscape root above is
  // the layered one; a square scorecard shows no layout rows.
  if (square) {
    const side = only === 'away' ? 'away' : 'home'
    const team = m[side] || {}
    return (
      <div style={{ width: 1080, height: 1080, position: 'relative', overflow: 'hidden', background: bg, color: ink, fontFamily: SC_BODY }}>
        <div ref={headRef} style={{ padding: '20px 24px 10px' }}>
          <ScMatchup m={m} ink={ink} dim={dim} size={26} />
          <Card style={{ background: pc(parts, 'sc3HeadBg', cardFill), padding: '14px 20px', display: 'grid', gridTemplateColumns: '1fr auto', alignItems: 'center', gap: 20 }}>
            <div>
              <div style={{ fontFamily: SC_BODY, fontSize: 11, letterSpacing: 2, color: pc(parts, 'roundColor', dim), fontWeight: 600 }}>{m.meta?.competition} · {m.meta?.round} · {m.meta?.format}</div>
              <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 32, letterSpacing: 0.5, lineHeight: 1.05, color: pc(parts, 'title1Color', ink), marginTop: 4 }}>{m.meta?.result}</div>
              <div style={{ fontFamily: SC_BODY, fontSize: 12, color: pc(parts, 'subColor', dim), marginTop: 4 }}>{m.meta?.date} · {m.meta?.venue}</div>
            </div>
            {m.meta?.motm?.last && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 14px', borderRadius: 12, background: pc(parts, 'motmBg', `${motmAccent}14`), border: `1px solid ${motmAccent}55` }}>
                <div style={{ fontSize: 18, lineHeight: 1, color: motmAccent }}>★</div>
                <div>
                  <div style={{ fontFamily: SC_BODY, fontSize: 9, letterSpacing: 2, color: motmAccent, fontWeight: 700 }}>{pt(parts, 'motmLabel', 'PLAYER OF THE MATCH')}</div>
                  <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 18, color: pc(parts, 'motmNameColor', ink), letterSpacing: 0.5, lineHeight: 1, marginTop: 3 }}>{(m.meta?.motm?.first || '').toUpperCase()} {m.meta?.motm?.last}</div>
                  <div style={{ fontFamily: SC_BODY, fontSize: 10, color: dim, marginTop: 3 }}>{m.meta?.motm?.line}</div>
                </div>
              </div>
            )}
          </Card>
        </div>
        <div style={{ padding: '0 24px', height: panelBox }}>
          <TeamCard team={team} accentC={team.color || (side === 'home' ? '#2563eb' : '#10b981')} side={side} panelH={panelBox} />
        </div>
        <ScSponsorFooter width={1080} height={1080} bg={footBg} ink={footInk} rule={footRule} />
        {/* Not a LayerRoot, so the editor's blocks do not reach this page: it hands the
            sponsor grid over already placed at scSponsorSlot(1080, 1080). */}
        {sponsorLayer || null}
      </div>
    )
  }

  return (
    <LayerRoot style={{ width: 1920, height: 1080, position: 'relative', overflow: 'hidden', background: bg, color: ink, fontFamily: SC_BODY }}>
      <div ref={headRef} style={{ padding: '20px 32px 12px' }}>
        <ScMatchup m={m} ink={ink} dim={dim} size={30} />
        <Card style={{ background: pc(parts, 'sc3HeadBg', cardFill), padding: '16px 24px', display: 'grid', gridTemplateColumns: '1.4fr 1fr auto', alignItems: 'center', gap: 28 }}>
          <div>
            <div style={{ fontFamily: SC_BODY, fontSize: 11, letterSpacing: 2, color: pc(parts, 'roundColor', dim), fontWeight: 600 }}>{m.meta?.competition} · {m.meta?.round} · {m.meta?.format}</div>
            <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 42, letterSpacing: 0.5, lineHeight: 1.02, color: pc(parts, 'title1Color', ink), marginTop: 4 }}>{m.meta?.result}</div>
            <div style={{ fontFamily: SC_BODY, fontSize: 13, color: pc(parts, 'subColor', dim), marginTop: 4 }}>{m.meta?.date} · {m.meta?.venue}</div>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '3px 14px', fontFamily: SC_BODY, fontSize: 12, paddingLeft: 24, borderLeft: `1px solid ${divider}` }}>
            <span style={{ color: pc(parts, 'infoLabelColor', dim), fontWeight: 600, letterSpacing: 1 }}>TOSS</span><span style={{ color: ink }}>{m.meta?.toss}</span>
            <span style={{ color: pc(parts, 'infoLabelColor', dim), fontWeight: 600, letterSpacing: 1 }}>GROUND</span><span style={{ color: ink }}>{m.meta?.venue}</span>
            <span style={{ color: pc(parts, 'infoLabelColor', dim), fontWeight: 600, letterSpacing: 1 }}>COMPETITION</span><span style={{ color: ink }}>{m.meta?.competition}</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '10px 16px', borderRadius: 12, background: pc(parts, 'motmBg', `${motmAccent}14`), border: `1px solid ${motmAccent}55` }}>
            <div style={{ fontSize: 22, lineHeight: 1, color: motmAccent }}>★</div>
            <div>
              <div style={{ fontFamily: SC_BODY, fontSize: 10, letterSpacing: 2, color: motmAccent, fontWeight: 700 }}>{pt(parts, 'motmLabel', 'PLAYER OF THE MATCH')}</div>
              <div style={{ fontFamily: SC_FONT, fontWeight: "var(--social-display-font-weight, 800)", fontSize: 22, color: pc(parts, 'motmNameColor', ink), letterSpacing: 0.5, lineHeight: 1, marginTop: 4 }}>{(m.meta?.motm?.first || '').toUpperCase()} {m.meta?.motm?.last}</div>
              <div style={{ fontFamily: SC_BODY, fontSize: 11, color: dim, marginTop: 4 }}>{m.meta?.motm?.line}</div>
            </div>
          </div>
        </Card>
      </div>
      <div style={{ padding: '0 32px', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, height: panelBox }}>
        <TeamCard team={m.home || {}} accentC={m.home?.color || '#2563eb'} side='home' panelH={panelBox} />
        <TeamCard team={m.away || {}} accentC={m.away?.color || '#10b981'} side='away' panelH={panelBox} />
      </div>
      <ScSponsorFooter bg={footBg} ink={footInk} rule={footRule} />
    </LayerRoot>
  )
}

registerParts({
  SC3: [
    colorPart('roundColor', 'Competition and round line', 'Match heading', (p) => p.ink),
    colorPart('title1Color', 'Result line', 'Match heading', (p) => p.ink),
    colorPart('subColor', 'Date and venue line', 'Match heading', (p) => p.ink),
    colorPart('infoLabelColor', 'Toss, ground and competition labels', 'Match heading', (p) => p.ink),
    colorPart('sc3HeadBg', 'Match heading box (result, toss, player of the match)', 'Match heading', null, { autoLabel: 'Same as the team cards' }),
    colorPart('cardBg', 'Team cards', 'Match heading', (p) => p.secondary),
    colorPart('cardBorder', 'Card outlines', 'Match heading', (p) => p.ink),
    textPart('motmLabel', 'Player of the match wording', 'Player of the match', () => 'PLAYER OF THE MATCH'),
    colorPart('motmColor', 'Player of the match label and star', 'Player of the match', (p) => p.accent),
    colorPart('motmBg', 'Player of the match box', 'Player of the match', (p) => p.accent),
    colorPart('motmNameColor', 'Player of the match name', 'Player of the match', (p) => p.ink),
    colorPart('clubColor', 'Team name', 'Team headers', (p) => p.ink),
    colorPart('totalColor', 'Team total', 'Team headers', (p) => p.ink),
    colorPart('sc3TileBg', 'Team initials tile', 'Team headers', null, { autoLabel: 'Soft team colour' }),
    colorPart('sc3TileColor', 'Team initials', 'Team headers', null, { autoLabel: 'Team colour' }),
    colorPart('colHeadColor', 'Column headings', 'Batting and bowling', (p) => p.ink),
    colorPart('bowlHeadColor', 'Bowling heading', 'Batting and bowling', (p) => p.ink),
    colorPart('nameColor', 'Surnames', 'Batting and bowling', (p) => p.ink),
    colorPart('firstColor', 'First names', 'Batting and bowling', (p) => p.ink),
    colorPart('roleColor', 'Captain and keeper tags', 'Batting and bowling', (p) => p.accent),
    colorPart('sc3RoleBg', 'Captain and keeper tag background', 'Batting and bowling', null, { autoLabel: 'Soft tag colour' }),
    colorPart('outColor', 'How out', 'Batting and bowling', (p) => p.ink),
    colorPart('statColor', 'Runs scored', 'Batting and bowling', (p) => p.ink),
    colorPart('minorStatColor', 'Balls, 4s, 6s and bowling figures', 'Batting and bowling', (p) => p.ink),
    colorPart('dividerColor', 'Row dividers', 'Batting and bowling', (p) => p.ink),
    colorPart('extrasColor', 'Extras line', 'Batting and bowling', (p) => p.ink),
    colorPart('extrasTotalColor', 'Extras total', 'Batting and bowling', (p) => p.ink),
    colorPart('wicketColor', 'Wickets taken', 'Batting and bowling', (p) => p.accent),
    colorPart('footerBg', 'Sponsor bar', 'Footer', (p) => p.secondary),
    colorPart('footerRule', 'Sponsor bar outline', 'Footer', (p) => p.ink),
  ],
})

// MINIFICATION MANGLES `Component.name`, so a layer label derived from it
// reads as `R` or `ni` in a production build and as the real name in dev —
// which is exactly the kind of thing only a built bundle shows. An explicit
// displayName is a string literal, so it survives.
CreditMark.displayName = 'CreditMark'
AutoFitText.displayName = 'AutoFitText'
GrainSVG.displayName = 'GrainSVG'
Halftone.displayName = 'Halftone'
ScSponsorFooter.displayName = 'ScSponsorFooter'
Stripes.displayName = 'Stripes'
ClubLogo.displayName = 'ClubLogo'
BrandLockup.displayName = 'BrandLockup'

// Where this file's layouts keep the sponsor grid (see sponsorSlots.js). Three
// maps so three people can fill them in without touching each other's lines.
export const SLOTS_LINEUP_A = { T1: SLOT_T1, T2: SLOT_T2, T3: SLOT_T3, T4: SLOT_T4, T5: SLOT_T5 } // T1 to T5
export const SLOTS_LINEUP_B = { T6: SLOT_T6, T7: SLOT_T7, T8: SLOT_T8, T9: SLOT_T9, T10: SLOT_T10 } // T6 to T10
export const SLOTS_COMPANION = { C1: SLOT_C1, C2: SLOT_C2, C3: SLOT_C3, C4: SLOT_C4 } // C1 to C4
// The scorecards' grid sits in their sponsor bar, the same rectangle at any count.
export const SLOTS_SCORECARD = { SC1: scSponsorSlot, SC2: scSponsorSlot, SC3: scSponsorSlot }
export const SPONSOR_SLOTS = { ...SLOTS_LINEUP_A, ...SLOTS_LINEUP_B, ...SLOTS_COMPANION, ...SLOTS_SCORECARD }
