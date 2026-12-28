// ─────────────────────────────────────────────────────────────────────────────
// DL30 Squad Cards (lineup), after a club's own FIRST XI poster:
//
//   - the side's name huge across the top, every word but the last in the
//     accent and the last ("XI") in white, the crest in the top right corner;
//   - one card per player in rows of four (the last row centred): a gradient
//     card with a thin light edge, the shirt number top left, C or WK top right,
//     the player's cut-out standing on a solid name bar with the head out of the
//     top of the card, "B. PRIGG" in the bar;
//   - an optional stream line ("WATCH LIVE ON ..."), then the match in three
//     centred lines: VS opponent | @ground, competition | date, time;
//   - the sponsor logos in a row across the foot with no panel behind them;
//   - the ground runs from the club's primary at the top to the accent at the
//     foot, with faint diagonal lines over it.
//
// Nothing here is that club's: colours come from the palette (primary ground,
// accent title, name bars and lower ground), fonts from --social-display-font.
// A player with no shirt number gets no number (never a made-up one). A plain
// photo (not a cut-out) stays inside its card: only a picture with a clear
// background puts the head out of the top, because a square photo standing out
// of the card shows its own backdrop.
//
// Same rules as design-templates.jsx: every root child carries data-layer, the
// sponsor row stays clear (the layout calls the slot function it exports),
// photos go through FramedImage so the post's photo look reaches them.
// ─────────────────────────────────────────────────────────────────────────────
import { useEffect, useState } from 'react'
import { AutoFitText, ClubLogo, CreditMark, MilestoneBadge } from './cricket-templates'
import { aspectOf, pick } from './postAspect'
import { LayerRoot } from './postLayers'
import { niceName } from './card-kit'
import { pc, pt, registerParts, colorPart, textPart } from './layoutParts'
import { usePostLook } from './postLook'
import FramedImage from './FramedImage'
import { mixHex } from './crestColour'
import { realComp } from './postText'
import { FitLine } from './kit'
import { resolver, upper, FONT, WEIGHT, MONO } from './design-templates'

// WCAG contrast between two 6-digit hexes (anything else reads as mid grey).
const lum = (hex) => {
  const m = /^#?([0-9a-f]{6})/i.exec(String(hex || ''))
  if (!m) return 0.2
  const n = parseInt(m[1], 16)
  const ch = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4) }
  return 0.2126 * ch((n >> 16) & 255) + 0.7152 * ch((n >> 8) & 255) + 0.0722 * ch(n & 255)
}
const contrastRatio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05) }
import { creditSize } from './postTokens'

// ── Geometry ─────────────────────────────────────────────────────────────────
// Measured off the reference (1598 x 2000): the cards are 282 wide and 343 tall,
// the name bar is a fifth of the card, the head stands 13% of the card above it,
// rows are 427 apart, the margins are 9% of the width and the gaps 3.6%.
const CARD_RATIO = 343 / 282
const BAR = 0.21
const POP = 0.13
const ROW_GAP = 0.115 // under a card, before the next row's heads, as a share of the card height

function geom(width, height) {
  const A = aspectOf(width, height)
  const f = pick(A, { square: 0.86, portrait: 1, story: 1.04 })
  const top = pick(A, { square: 34, portrait: 56, story: 200 })
  const bottom = pick(A, { square: 22, portrait: 32, story: 230 })
  const slotH = Math.round(pick(A, { square: 62, portrait: 76, story: 84 }))
  const slotY = height - bottom - slotH
  return { A, f, top, bottom, slotH, slotY }
}

// The sponsor row: the whole width inside the margins, no panel (the poster has
// the logos straight on the ground).
export const squadCardsSlot = (width, height) => {
  const g = geom(width, height)
  const x = Math.round(width * 0.08)
  return { x, y: g.slotY, w: width - x * 2, h: g.slotH, pad: 4, gap: Math.round(width * 0.03), panel: 'none' }
}

// Rows of up to four, shared out as evenly as the count allows with the longer
// rows on top (eleven is 4, 4, 3 as on the poster; thirteen is 4, 3, 3, 3, never
// a lone card at the foot). Each row is centred. A square post with more than
// twelve goes to five a row so the cards stay big enough to read.
export function cardRows(n, A) {
  const cols = A === 'square' && n > 12 ? 5 : 4
  const count = Math.max(1, Math.ceil(n / cols))
  const base = Math.floor(n / count)
  const extra = n - base * count
  const rows = Array.from({ length: count }, (_, i) => base + (i < extra ? 1 : 0)).filter((r) => r > 0)
  return { cols, rows }
}

// ── Cut-out check ───────────────────────────────────────────────────────────
// A picture is a cut-out when its top corners are see-through. Read once per
// address (the canvas and the export node share the answer), from an 8 x 8
// copy. Until it is read, or when it cannot be read, the photo stays in its card.
const CUTOUT = new Map()
function readCutout(src) {
  return new Promise((resolve) => {
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => {
      try {
        const c = document.createElement('canvas')
        c.width = 8; c.height = 8
        const ctx = c.getContext('2d')
        ctx.drawImage(img, 0, 0, 8, 8)
        const d = ctx.getImageData(0, 0, 8, 8).data
        const a = (x, y) => d[(y * 8 + x) * 4 + 3]
        resolve(a(0, 0) < 16 && a(7, 0) < 16)
      } catch { resolve(false) }
    }
    img.onerror = () => resolve(false)
    img.src = src
  })
}
function useCutout(src) {
  const [, bump] = useState(0)
  const known = src ? CUTOUT.get(src) : false
  useEffect(() => {
    if (!src || CUTOUT.has(src)) return
    let live = true
    CUTOUT.set(src, undefined)
    readCutout(src).then((v) => { CUTOUT.set(src, v); if (live) bump((n) => n + 1) })
    return () => { live = false }
  }, [src])
  // A read started by another card and still running: look again when it lands.
  useEffect(() => {
    if (!src || known !== undefined) return
    const t = setInterval(() => { if (CUTOUT.get(src) !== undefined) { clearInterval(t); bump((n) => n + 1) } }, 120)
    return () => clearInterval(t)
  }, [src, known])
  return known === true
}

// "B. PRIGG": the first initial and the surname.
function cardName(p) {
  const first = niceName(p?.first || '').trim()
  const last = niceName(p?.last || '').trim()
  if (!last) return upper(first)
  return upper(first ? `${first[0]}. ${last}` : last)
}
const roleTag = (p) => [p.captain ? 'C' : p.viceCaptain ? 'VC' : '', p.keeper ? 'WK' : ''].filter(Boolean).join(' · ')

function PlayerCard({ p, x, y, w, h, bar, barInk, cardTop, cardBottom, edge, ink, team, resolve, f }) {
  const pop = Math.round(h * POP)
  const barH = Math.round(h * BAR)
  const photoH = h - barH
  const cut = useCutout(p.headshot)
  const num = String(p.number || '').trim()
  const tag = roleTag(p)
  const corner = Math.round(h * 0.075)
  const cornerFont = Math.max(12, Math.round(h * 0.085))
  const nameSize = Math.round(barH * 0.72)
  return (
    <div data-player-card="1" style={{ position: 'absolute', left: x, top: y, width: w, height: h }}>
      <div style={{ position: 'absolute', inset: 0, background: `linear-gradient(180deg, ${cardTop} 0%, ${cardBottom} 100%)`, boxShadow: `inset 0 0 0 ${Math.max(1, Math.round(1.5 * f))}px ${edge}` }} />
      {num && <div data-card-number="1" style={{ position: 'absolute', left: corner, top: corner * 0.8, fontFamily: MONO, fontWeight: 500, fontSize: cornerFont, letterSpacing: Math.round(cornerFont * 0.12), color: ink, lineHeight: 1, whiteSpace: 'nowrap', zIndex: 3 }}>#{num}</div>}
      {tag && <div data-card-role="1" style={{ position: 'absolute', right: corner, top: corner * 0.8, fontFamily: MONO, fontWeight: 700, fontSize: cornerFont, letterSpacing: Math.round(cornerFont * 0.1), color: ink, lineHeight: 1, whiteSpace: 'nowrap', zIndex: 3 }}>{tag}</div>}
      {p.headshot ? (
        cut ? (
          <div style={{ position: 'absolute', left: 0, top: -pop, width: w, height: photoH + pop, zIndex: 2 }}>
            <FramedImage item={{ w, h: photoH + pop, fit: 'contain', objPos: 'center bottom' }} src={p.headshot} resolve={resolve} />
          </div>
        ) : (
          <div style={{ position: 'absolute', left: 0, top: 0, width: w, height: photoH, overflow: 'hidden', zIndex: 2 }}>
            <FramedImage item={{ w, h: photoH, fit: 'cover', objPos: 'center top' }} src={p.headshot} resolve={resolve} />
          </div>
        )
      ) : (
        <div style={{ position: 'absolute', left: 0, top: 0, width: w, height: photoH, display: 'grid', placeItems: 'center', opacity: 0.85 }}>
          <ClubLogo src={team.logo} monogram={team.monogram} color={ink} size={Math.round(Math.min(w, photoH) * 0.55)} shape="shield" />
        </div>
      )}
      <div style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: barH, background: bar, color: barInk, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: Math.round(barH * 0.12), padding: `0 ${Math.round(w * 0.05)}px`, boxSizing: 'border-box', zIndex: 4 }}>
        <FitLine group="name" size={nameSize} style={{ flex: '0 1 auto', minWidth: 0, lineHeight: 1, textAlign: 'center' }}>{cardName(p)}</FitLine>
        {p.milestone && <span style={{ flexShrink: 0, fontSize: Math.round(nameSize * 0.9), lineHeight: 1 }}><MilestoneBadge m={p.milestone} em compact /></span>}
      </div>
    </div>
  )
}

// The colour the ground starts from: on the club's own palette (its accent is one
// of the club's colours) the club's other colour, as the poster has maroon over
// blue; on any other palette that palette's own background.
export function groundTopOf(palette, clubColours = []) {
  const acc = String(palette.accent || '').toLowerCase()
  const mine = clubColours.map((c) => String(c).toLowerCase())
  if (acc && mine.includes(acc)) {
    const other = mine.find((c) => c !== acc)
    if (other) return other
  }
  return palette.primary || '#741048'
}

export function SquadCards({ width = 1080, height = 1080, team = {}, opponent = {}, match = {}, players = [], palette = {}, headline, parts, clubColours }) {
  const texture = usePostLook().texture !== false
  const g = geom(width, height)
  const { f, A } = g
  const resolve = resolver(palette)
  const ink = '#ffffff'
  const accent = palette.accent || '#1a63f0'
  const primary = groundTopOf(palette, clubColours)
  const groundTop = pc(parts, 'dl30GroundTop', primary)
  const groundFoot = pc(parts, 'dl30GroundFoot', accent)
  // The poster's blue on maroon is a low contrast pair that still reads at this
  // size, so the accent is kept unless it all but vanishes into the ground.
  const title = pc(parts, 'dl30Title', contrastRatio(accent, groundTop) >= 1.5 ? accent : ink)
  const bar = pc(parts, 'dl30Bar', accent)
  const barInk = '#ffffff'
  const cardTop = pc(parts, 'dl30CardTop', mixHex(accent, primary, 0.3))
  const cardBottom = pc(parts, 'dl30CardBottom', mixHex(primary, accent, 0.35))
  const edge = `${ink}59`

  // The side's name: every word but the last in the title colour, the last in white.
  const words = upper(String(pt(parts, 'dl30Heading', '') || headline || 'FIRST XI').trim()).split(/\s+/).filter(Boolean)
  const lead = words.length > 1 ? words.slice(0, -1).join(' ') : words[0] || ''
  const tail = words.length > 1 ? words[words.length - 1] : ''

  const marginX = Math.round(width * 0.093)
  const crest = Math.round(pick(A, { square: 96, portrait: 118, story: 128 }) * f)
  const titleTop = g.top + Math.round(pick(A, { square: 10, portrait: 30, story: 20 }))
  const titleH = Math.round(pick(A, { square: 92, portrait: 118, story: 132 }) * f)

  // The match: three lines on a tall post as the poster has them, two on a square.
  const vs = opponent.name ? `VS ${opponent.name}` : 'VS OPPONENT'
  const at = match.venue ? `@${match.venue}` : ''
  const comp = realComp(match)
  const lines = A === 'square'
    ? [[vs, at].filter(Boolean).join(' | '), [comp, match.date, match.time].filter(Boolean).join(' | ')]
    : [[vs, at].filter(Boolean).join(' | '), [comp, match.date].filter(Boolean).join(' | '), match.time || '']
  const shown = lines.map(upper).filter(Boolean)
  const stream = upper(pt(parts, 'dl30Stream', '').trim())
  const lineH = Math.round(pick(A, { square: 34, portrait: 44, story: 50 }) * f)
  const streamH = stream ? Math.round(lineH * 0.8) : 0
  const footH = shown.length * lineH + streamH + (streamH ? Math.round(10 * f) : 0)
  const footY = g.slotY - Math.round(14 * f) - footH

  // The grid fills what is left, cards at the poster's shape, the head room on
  // top counted in.
  const n = players.length
  const { cols, rows } = cardRows(Math.max(1, n), A)
  const gridTop = titleTop + titleH + Math.round(pick(A, { square: 14, portrait: 34, story: 50 }) * f)
  const gridBottom = footY - Math.round(pick(A, { square: 14, portrait: 24, story: 40 }) * f)
  const gap = Math.round(width * pick(A, { square: 0.03, portrait: 0.036, story: 0.036 }))
  const byWidth = (width - marginX * 2 - gap * (cols - 1)) / cols
  const nr = rows.length
  const byHeight = (gridBottom - gridTop) / (nr + (nr - 1) * (ROW_GAP + POP) + POP) / CARD_RATIO
  const cw = Math.floor(Math.min(byWidth, byHeight))
  const ch = Math.round(cw * CARD_RATIO)
  // A tall post with room to spare spends some of it between the rows rather
  // than leaving it all above and below the grid.
  const spare = (gridBottom - gridTop) - (nr * ch + (nr - 1) * ch * (ROW_GAP + POP) + ch * POP)
  const spread = nr > 1 && A !== 'square' ? Math.min(Math.max(0, spare) / (nr + 1), ch * 0.22) : 0
  const pitch = Math.round(ch * (1 + ROW_GAP + POP) + spread)
  const used = nr * ch + (nr - 1) * (pitch - ch) + Math.round(ch * POP)
  const firstY = gridTop + Math.round((gridBottom - gridTop - used) / 2) + Math.round(ch * POP)
  const cards = []
  let k = 0
  rows.forEach((count, r) => {
    const rowW = count * cw + (count - 1) * gap
    const x0 = Math.round((width - rowW) / 2)
    for (let c = 0; c < count && k < n; c += 1, k += 1) cards.push({ p: players[k], x: x0 + c * (cw + gap), y: firstY + r * pitch })
  })

  return (
    <LayerRoot style={{ width, height, position: 'relative', overflow: 'hidden', background: `linear-gradient(180deg, ${groundTop} 0%, ${groundTop} 30%, ${mixHex(groundTop, groundFoot, 0.5)} 62%, ${groundFoot} 100%)`, color: ink, fontFamily: FONT, fontWeight: WEIGHT }}>
      {texture && <div data-layer="Diagonal lines" style={{ position: 'absolute', inset: 0, background: `repeating-linear-gradient(120deg, ${ink}00 0, ${ink}00 ${Math.round(9 * f)}px, ${ink}0d ${Math.round(9 * f)}px, ${ink}0d ${Math.round(11 * f)}px)`, pointerEvents: 'none' }} />}
      <div data-layer="Title" style={{ position: 'absolute', left: marginX + Math.round(crest * 0.2), right: marginX + Math.round(crest * 0.2), top: titleTop, height: titleH }}>
        <AutoFitText max={titleH} min={36} lines={1} slack={0.04} measureDeps={[lead, tail, width, height]} style={{ textAlign: 'center', lineHeight: 1, whiteSpace: 'nowrap', letterSpacing: Math.round(2 * f) }}>
          <span style={{ color: title }}>{lead}</span>{tail ? <span style={{ color: ink }}>{` ${tail}`}</span> : null}
        </AutoFitText>
      </div>
      <div data-layer="Club logo" style={{ position: 'absolute', right: Math.round(width * 0.018), top: Math.max(14, g.top - Math.round(pick(A, { square: 16, portrait: 30, story: 0 }))) }}>
        <ClubLogo src={team.logo} monogram={team.monogram} color={ink} size={crest} shape="shield" />
      </div>
      <div data-layer="Player cards" style={{ position: 'absolute', left: 0, top: 0, width, height, pointerEvents: 'none' }}>
        {cards.map(({ p, x, y }, i) => (
          <PlayerCard key={p._id || i} p={p} x={x} y={y} w={cw} h={ch} bar={bar} barInk={barInk} cardTop={cardTop} cardBottom={cardBottom} edge={edge} ink={ink} team={team} resolve={resolve} f={f} />
        ))}
        {!n && <div style={{ position: 'absolute', left: 0, right: 0, top: gridTop + (gridBottom - gridTop) / 2 - 20, textAlign: 'center', fontFamily: MONO, fontSize: 22, letterSpacing: 2, opacity: 0.8 }}>PICK THE TEAM IN PLAYERS</div>}
      </div>
      <div data-layer="Match details" style={{ position: 'absolute', left: marginX * 0.6, right: marginX * 0.6, top: footY, height: footH, textAlign: 'center' }}>
        {stream && <div data-stream-line="1" style={{ height: streamH, marginBottom: Math.round(10 * f), display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <FitLine size={Math.round(streamH * 0.72)} style={{ fontStyle: 'italic', letterSpacing: 1, opacity: 0.92, paddingRight: '0.1em' }}>{stream}</FitLine>
        </div>}
        {shown.map((t, i) => (
          <div key={i} style={{ height: lineH, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <FitLine group="detail" size={Math.round(lineH * 0.86)} style={{ lineHeight: 1, letterSpacing: 1 }}>{t}</FitLine>
          </div>
        ))}
      </div>
      <div data-layer="Platform credit" style={{ position: 'absolute', right: 24, bottom: Math.max(6, g.bottom - 18), pointerEvents: 'none' }}><CreditMark ink={ink} h={creditSize(f)} /></div>
    </LayerRoot>
  )
}
SquadCards.displayName = 'SquadCards'

registerParts({
  DL30: [
    textPart('dl30Heading', 'Title (blank uses the Headline)', 'Words', () => ''),
    textPart('dl30Stream', 'Line above the match (for example WATCH LIVE ON ...)', 'Words', () => ''),
    colorPart('dl30Title', 'Title, all but the last word', 'Colours', (p) => p.accent || '#1a63f0'),
    colorPart('dl30Bar', 'Name bars', 'Cards', (p) => p.accent || '#1a63f0'),
    colorPart('dl30CardTop', 'Card, top', 'Cards', (p) => mixHex(p.accent || '#1a63f0', p.primary || '#741048', 0.3)),
    colorPart('dl30CardBottom', 'Card, bottom', 'Cards', (p) => mixHex(p.primary || '#741048', p.accent || '#1a63f0', 0.35)),
    colorPart('dl30GroundTop', 'Background, top', 'Background', (p) => p.primary || '#741048'),
    colorPart('dl30GroundFoot', 'Background, foot', 'Background', (p) => p.accent || '#1a63f0'),
  ],
})

export const SPONSOR_SLOTS = { DL30: squadCardsSlot }
