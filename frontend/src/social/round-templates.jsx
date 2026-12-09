// Fixtures roundups, single-match results & results roundups — ES-module port of
// the BetterSocials "Fixtures & Results" design set. All render at 1080×1080 and
// share the cricket-templates palette shape ({ primary, secondary, accent, ink })
// + the --social-display-font var (set by the Post Designer wrapper), so they
// drop straight into the existing Style controls and PNG export.
//
// Shared visual primitives (grain/halftone/stripes/club logo) come from
// cricket-templates; the few extra atoms this set needs (Slab, Kicker, Bug,
// SponsorFooter, AutoFit, Monogram) are defined locally.
import { RowForm } from './pastMeetings'
import { useRef, useState, useLayoutEffect } from 'react'
import { GrainSVG as Grain, Halftone, Stripes, ClubLogo, BrandLockup, CreditMark } from './cricket-templates'
import { aspectOf, pick, share, grow } from './postAspect'
import { LayerRoot } from './postLayers'
import { pc, pt, inkOn, registerParts, colorPart, textPart, picked as partPicked } from './layoutParts'
import { clubOfTeamName } from './clubNames'
import { usePostLook } from './postLook'

const DISPLAY = "var(--social-display-font, 'Anton', sans-serif)"
const MONO = "'JetBrains Mono', monospace"
const BODY = "'Inter', sans-serif"

// Win / loss / tie coding — fixed semantics, independent of palette accent.
const WIN = '#2fd07a'
const LOSS = '#ff5d6c'
// A game still being played: neither a win nor a loss yet.
const LIVE = '#f5b942'
const isLive = (r) => r.outcome === 'LIVE'
const TIE = '#9aa0b4'

// ── Local atoms ──────────────────────────────────────────────────────────────
function Monogram({ text = '?', size = 56, fg, bg, ring, logo }) {
  if (logo) {
    return <img src={logo} alt={text} style={{
      width: size, height: size, borderRadius: '50%', objectFit: 'contain', flexShrink: 0,
      border: ring ? `2px solid ${ring}` : 'none', background: bg,
    }} />
  }
  return (
    <div style={{
      width: size, height: size, borderRadius: '50%', flexShrink: 0,
      background: bg, border: ring ? `2px solid ${ring}` : 'none',
      display: 'grid', placeItems: 'center', color: fg,
      fontFamily: DISPLAY, fontSize: size * 0.4, letterSpacing: 0.5, lineHeight: 1,
    }}>{text}</div>
  )
}

// An association workspace's crest: the picture alone (no disc, ring or clip),
// since its library has already taken the background off and trimmed it, so
// the crest fills the room it is given. No logo falls back to the monogram.
function Crest({ logo, mono, size, fg, bg, ring }) {
  if (logo) return <img src={logo} alt={mono || 'crest'} style={{ width: size, height: size, objectFit: 'contain', flexShrink: 0, display: 'block' }} />
  return <Monogram text={mono || '?'} size={size} fg={fg} bg={bg} ring={ring} />
}

// How big a workspace row's crests are: a share of the row's own height, so a
// five-match round gets big crests and a ten-match one still fits.
function rowCrest(bodyH, n, share = 0.62, min = 50, max = 124) {
  return Math.round(Math.max(min, Math.min(max, (bodyH / Math.max(1, n)) * share)))
}

function Slab({ children, bg, fg, size = 20, style = {} }) {
  return (
    <span style={{
      display: 'inline-block', padding: '7px 15px', background: bg, color: fg,
      fontFamily: DISPLAY, fontSize: size, letterSpacing: 3, lineHeight: 1, whiteSpace: 'nowrap', ...style,
    }}>{children}</span>
  )
}

function Kicker({ children, color, size = 13, style = {} }) {
  return <div style={{ fontFamily: MONO, fontSize: size, letterSpacing: 2, color, ...style }}>{children}</div>
}

function Bug({ ink }) {
  return <CreditMark ink={ink} h={40} />
}

// The strip along the foot of a roundup post. It no longer draws the sponsor
// logos: the club's sponsor grid is a block the editor drops into a slot the
// layout keeps clear (sponsorSlots.js), and logos drawn here as well would show
// twice. This strip is that slot's home. Its left side is left empty for the
// grid and the platform credit sits at the right, so a post with no sponsor
// reads as a clean footer rather than a hole.
// `h` is the canvas height, so the strip keeps a share of a taller post.
export const FOOT_BUG_W = 64
export function footerSlot(width = 1080, height = 1080) {
  const padV = grow(height, 22, 0.09)
  const slotH = grow(height, 50, 0.09)
  const left = 56
  return { x: left, y: height - padV - slotH, w: width - left * 2 - FOOT_BUG_W - 22, h: slotH, pad: 4, panel: 'none' }
}
export function SponsorFooter({ palette, showBug = true, h = 1080 }) {
  const { ink } = palette
  const slotH = grow(h, 50, 0.09)
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 22, width: '100%', height: slotH }}>
      <div style={{ flex: 1 }} />
      {showBug && <Bug ink={ink} />}
    </div>
  )
}

// Shrink-to-single-line headline.
function AutoFit({ children, max, min = 24, style = {}, deps = [] }) {
  const ref = useRef(null)
  const [size, setSize] = useState(max)
  useLayoutEffect(() => {
    const node = ref.current; const parent = node && node.parentElement
    if (!node || !parent) return
    const fit = () => {
      let next = max; node.style.fontSize = next + 'px'; let guard = 0
      // The node's own box, not the parent's — `clientWidth` includes padding,
      // so text inside a padded parent could overflow by that much undetected.
      // See the same note on AutoFitText in cricket-templates.jsx.
      const boxW = () => Math.min(node.clientWidth > 0 ? node.clientWidth : parent.clientWidth, parent.clientWidth)
      while (guard++ < 400 && next > min && node.scrollWidth > boxW() + 0.5) {
        next -= 1; node.style.fontSize = next + 'px'
      }
      setSize(next)
    }
    fit()
    if (typeof document !== 'undefined' && document.fonts && document.fonts.status !== 'loaded') {
      document.fonts.ready.then(fit)
    }
  }, [max, min, ...deps]) // eslint-disable-line react-hooks/exhaustive-deps
  return <div ref={ref} style={{ fontSize: size, whiteSpace: 'nowrap', ...style }}>{children}</div>
}

// A label that may wrap onto a second line but must never cut a word: steps the
// size down until the longest word fits the column ("TWENTY20" in a wide club
// font is wider than a 150px grade column, and was clipped to "TWENTY2").
function WordFit({ children, max, min = 12, style = {} }) {
  const ref = useRef(null)
  const [size, setSize] = useState(max)
  useLayoutEffect(() => {
    const node = ref.current
    if (!node) return
    const fit = () => {
      let next = max; node.style.fontSize = next + 'px'; let guard = 0
      while (guard++ < 200 && next > min && node.scrollWidth > node.clientWidth + 0.5) {
        next -= 1; node.style.fontSize = next + 'px'
      }
      setSize(next)
    }
    fit()
    if (typeof document !== 'undefined' && document.fonts && document.fonts.status !== 'loaded') document.fonts.ready.then(fit)
  }, [max, min, children])
  return <div ref={ref} style={{ ...style, fontSize: size, overflow: 'hidden', overflowWrap: 'normal' }}>{children}</div>
}

// "BY 7 WICKETS" as "7 WKTS", "BY 23 RUNS" as "23 RUNS", for a column too narrow
// for the long form. Anything else is left as it came.
export function compactMargin(m) {
  const s = String(m || '').trim()
  const k = s.match(/^(?:won\s+)?by\s+(\d+)\s+(wickets?|wkts?|runs?)\b(.*)$/i)
  if (!k) return s
  const n = Number(k[1])
  const unit = /^w/i.test(k[2]) ? (n === 1 ? 'WKT' : 'WKTS') : (n === 1 ? 'RUN' : 'RUNS')
  return `${k[1]} ${unit}${k[3]}`.trim()
}

// ── Designing this family for 4:5 and 9:16 ───────────────────────────────────
// All nineteen are the same three parts: a masthead, a body of rows or cards,
// and the sponsor strip. Reflowed, the body absorbs the WHOLE of the extra
// height — which is right for the rows and wrong for everything else: the
// masthead ends up a tenth of a story post and the sponsor strip a hairline
// along the bottom, so the design reads as a square with a stretched middle.
//
// `roundScale` is the vocabulary each template designs against. The masthead
// and the footer take a fraction of the extra height rather than all or none of
// it, and the row type steps up so a fixture in a 200px slot is not set at the
// size it was in a 60px one. Every multiplier is 1 and every `grow` is exact at
// 1080, so the square output is byte-for-byte what it was.
function roundScale(width, height) {
  const A = aspectOf(width, height)
  return {
    A,
    // Where the body starts, from the header height the square was drawn with.
    head: (at1080) => grow(height, at1080, 0.16),
    // What the body leaves clear for the sponsor strip.
    foot: grow(height, 150, 0.18),
    // Row and figure type.
    row: pick(A, { square: 1, portrait: 1.12, story: 1.3 }),
    big: pick(A, { square: 1, portrait: 1.16, story: 1.4 }),
  }
}
// Round a scaled type size — every call site is `sz(N)`, so a template reads as
// the square sizes it was designed at rather than a column of arithmetic.
const sz = (mult) => (n) => Math.round(n * mult)

// A block the square top-anchors at its NATURAL height, which a taller canvas
// stretches and centres instead. Gated, and that gate is load-bearing: giving a
// 300px medallion a 420px box and centring it moves it down 60px, and pinning a
// block that sat at `top: 700` to `bottom: 240` only lands in the same place if
// its height happens to be exactly 140. Both are a changed square, however well
// they read on a story — measured by shooting all 48 squares on both builds and
// comparing byte for byte, which is what found this.
const anchor = (A, sq, tall) => (A === 'square' ? sq : tall)

// The one shell every roundup template is drawn in, and so the one place the
// post's real size lands. Each of these layouts is a top-anchored header, a
// top-AND-bottom-anchored body and a bottom-anchored footer, so the body is
// what absorbs a taller canvas — the rows simply get more room, which is what
// a fixture list at 4:5 should do.
// One shell for all 19 roundup templates, so per-element layers reach every one
// of them from here rather than template by template.
function Post({ palette, children, w = 1080, h = 1080, style = {} }) {
  return (
    <LayerRoot style={{
      width: w, height: h, position: 'relative', overflow: 'hidden',
      background: palette.primary, color: palette.ink, fontFamily: BODY, ...style,
    }}>{children}</LayerRoot>
  )
}

// Club / opponent shield mark — real logo when available, else monogram shield.
function Shield({ logo, monogram, color, size = 74 }) {
  return <ClubLogo src={logo || null} monogram={monogram} color={color} size={size} shape="shield" />
}

// An association workspace's round is a whole grade (services/social_competition.py):
// every row is marked `neutral`, the home team stands where a club's own grade
// would (`grade`, with `homeLogo` and `homeMono`), and nothing is one club's.
// So a W/L round record, a HOME / AWAY word and the club crest beside a row's
// first side are left out or swapped for the home side. A club's rows carry no
// `neutral`, so its posts draw exactly what they drew before.
const isNeutral = (rows) => (rows || []).some(r => r && r.neutral)
const compOf = (meta) => (meta.comp && meta.comp !== 'COMPETITION' ? meta.comp : '')
const haWord = (r, home) => (r && r.neutral ? '' : home ? 'HOME' : 'AWAY')
function firstSide(r, club) {
  return r && r.neutral
    ? { name: r.home || r.grade, logo: r.homeLogo || null, mono: r.homeMono || '' }
    : { name: club.name, logo: club.logo, mono: club.mono }
}
// An association workspace's result row (`neutral`): neither side is ours, so
// there is no WON or LOST. Both sides are named with their crest and score, and
// the winner is picked out in the accent with a WIN tag; the other side is
// dimmed. A tie, no result or a game in play tags nobody. `o` carries the sizes
// and colours of the layout drawing it. A plain function, not a component, so
// the row stays one element of the layout.
function neutralWinner(r) {
  if (isLive(r)) return null
  return r.winnerSide || (r.outcome === 'W' ? 'home' : r.outcome === 'L' ? 'away' : null)
}
function neutralSide(r, side, o) {
  const won = neutralWinner(r) === side
  const lost = neutralWinner(r) && !won
  const name = side === 'home' ? (r.home || r.grade) : r.opp
  const score = side === 'home' ? r.us : r.them
  const logo = side === 'home' ? r.homeLogo : r.oppLogo
  const mono = side === 'home' ? r.homeMono : r.oppMono
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12, minWidth: 0, opacity: lost ? 0.62 : 1 }}>
      <Crest logo={logo} mono={mono} size={o.crest} fg={o.ink} bg={`${o.ink}14`} ring={`${o.ink}33`} />
      <div style={{ minWidth: 0, flex: 1 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
          <span style={{ fontFamily: DISPLAY, fontSize: o.nameF, letterSpacing: 0.5, lineHeight: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: won ? o.win : o.nameColor }}>{name}</span>
          {won ? <span style={{ fontFamily: DISPLAY, fontSize: Math.round(o.nameF * 0.62), letterSpacing: 1, padding: '3px 8px', background: o.win, color: o.onWin, flexShrink: 0, whiteSpace: 'nowrap', lineHeight: 1 }}>WIN</span> : null}
        </div>
        <div style={{ fontFamily: DISPLAY, fontSize: o.scoreF, letterSpacing: -0.5, lineHeight: 1, marginTop: 4, color: o.scoreColor }}>{score}</div>
      </div>
    </div>
  )
}
// A workspace row's tag where a club row says WON or LOST: the winner's
// monogram and WIN, or NR with no winner. `short` is for the W / L boxes.
function neutralTag(r, short = false) {
  const side = neutralWinner(r)
  if (!side) return 'NR'
  const mono = (side === 'home' ? r.homeMono : r.oppMono) || ''
  return short ? (mono || 'W') : `${mono} WIN`.trim()
}
// The tie, no result or in-play word for a row with no winner, else the margin.
function neutralNote(r) {
  if (isLive(r)) return 'IN PLAY'
  if (!neutralWinner(r)) return r.resultLabel || r.margin || 'NO RESULT'
  return r.margin || ''
}

function record(rows) {
  const w = rows.filter(r => r.outcome === 'W').length
  const l = rows.filter(r => r.outcome === 'L').length
  return { w, l }
}
function outcomeBits(r) {
  const tied = r.winner === 'tie'
  const won = r.winner === 'us'
  const winnerName = tied ? '' : (won ? r.us.name : r.them.name)
  const line = tied ? (r.resultLabel || 'MATCH TIED') : `${winnerName} WIN ${r.margin || ''}`.trim()
  return { tied, won, winnerName, line }
}

// Round, date and the competition when the club has typed one. The editor fills an
// empty competition with the word COMPETITION, which is left out here rather than
// printed on a header that never carried it.
function kickParts(meta) {
  const comp = meta.comp && meta.comp !== 'COMPETITION' ? meta.comp : ''
  return [meta.round, meta.date, comp].filter(Boolean).join(' · ')
}

// Header meta strip — grade (RS1 feedback) takes the competition slot when set
// (for a single match the grade is the headline label), then round · date [· venue].
function headLine(r, withVenue = false) {
  const parts = [r.grade || r.comp, r.round, r.date]
  if (withVenue) parts.push(r.venue)
  return parts.filter((v, i, a) => v && a.indexOf(v) === i).join(' · ')
}

// ── Sponsor slots for fixtures and single results (FX1-6, RS1-6) ─────────────
// These twelve keep the club's sponsor grid in the HEADER. The club lockup (name,
// SAT FIXTURES, shield) is cut to the shield alone and the room that frees goes to
// a wide sponsor panel beside it, with next to no padding so the logos stay big.
// `barGeo` (and `hypeGeo` / `ticketGeo` for the two layouts that are not a plain
// header) is the ONE answer for where that panel is: SPONSOR_SLOTS at the foot of
// this file hands it to the editor and the layout reserves exactly the same box, so
// the space and the grid cannot drift apart. The strip along the foot is now only
// the platform credit, so the body takes that height back.
const SLOT_LOOK = { pad: 8, gap: 14, panel: 'light' }

function barGeo(width = 1080, height = 1080, rule = true) {
  const A = aspectOf(width, height)
  const h = grow(height, 188, 0.1)
  const shield = pick(A, { square: 100, portrait: 108, story: 120 })
  const w = pick(A, { square: 420, portrait: 440, story: 440 })
  const sh = pick(A, { square: 120, portrait: 130, story: 150 })
  return { A, h, rule, shield, slot: { x: width - 56 - shield - 22 - w, y: Math.round((h - (rule ? 3 : 0) - sh) / 2), w, h: sh, ...SLOT_LOOK } }
}

// The header every plain layout shares: `left` is the template's own title block,
// then the sponsor panel's reserved box, then the club shield. A plain function
// returning a div (not a component) so it is one layer in the stack like the div it
// replaced. `rule` is the accent line under it.
function topBar({ pal, width, height, team, left, rule = true, parts }) {
  const g = barGeo(width, height, rule)
  return (
    <div style={{ position: 'absolute', left: 0, right: 0, top: 0, height: g.h, boxSizing: 'border-box', padding: '0 56px', display: 'flex', alignItems: 'center', gap: 22, borderBottom: rule ? `3px solid ${pc(parts, 'headerRule', pal.accent)}` : 'none', background: pc(parts, 'headerBg', undefined) }}>
      <div style={{ flex: 1, minWidth: 0 }}>{left}</div>
      <div style={{ width: g.slot.w, height: g.slot.h, flexShrink: 0 }} />
      <Shield logo={team.logo} monogram={team.mono} color={pal.ink} size={g.shield} />
    </div>
  )
}

// The foot strip is only the platform credit now, so it is short and the body
// reaches down to it. `bodyEnd` is how far above the canvas bottom a body stops.
const creditH = (height) => grow(height, 62, 0.03)
const bodyEnd = (height) => creditH(height) + grow(height, 22, 0.04)
function creditStrip(pal, height, parts) {
  return (
    <div style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: creditH(height), boxSizing: 'border-box', padding: '0 56px', background: pc(parts, 'footerBg', pal.primary), borderTop: `2px solid ${pc(parts, 'footerRule', pal.accent)}`, display: 'flex', alignItems: 'center', justifyContent: 'flex-end' }}>
      <Bug ink={pal.ink} />
    </div>
  )
}

// FX2 draws its header on a tilted accent band, so it has its own geometry. The
// band's height is chosen so the two-line title always sits inside it; `bandLow`
// is the lowest point of its bottom edge (the left end, where it slants down).
function hypeGeo(width = 1080, height = 1080) {
  const A = aspectOf(width, height)
  const shield = 116
  const w = pick(A, { square: 420, portrait: 440, story: 440 })
  const h = pick(A, { square: 120, portrait: 124, story: 132 })
  const band = pick(A, { square: 330, portrait: 350, story: 382 })
  const fs = pick(A, { square: 96, portrait: 104, story: 116 })
  return { A, shield, band, fs, bandLow: Math.round(12.5 + 1.0036 * band), slot: { x: width - 56 - shield - 24 - w, y: 50, w, h, ...SLOT_LOOK } }
}

// RS6 is a ticket with no header, so the panel sits in the margin under it, centred
// and as wide as the logos need. The ticket stops above the panel's row. `count`
// only changes the panel's width, never its row, so a layout can reserve the row
// without knowing how many sponsors there are.
function ticketGeo(width = 1080, height = 1080, count = 3) {
  const A = aspectOf(width, height)
  const sh = pick(A, { square: 120, portrait: 130, story: 140 })
  const m = grow(height, 48, 0.04)
  const w = count <= 1 ? 420 : count === 2 ? 620 : 840
  const y = height - m - sh
  return { A, ticketTop: grow(height, 92, 0.12), ticketBottom: y - 26, slot: { x: Math.round((width - w) / 2), y, w, h: sh, ...SLOT_LOOK } }
}

// What SPONSOR_SLOTS hands the editor for FX1-6 and RS1-6. `Bare` is a header with
// no accent rule under it (FX3, FX5, RS4), which only moves the panel by 1.5px.
const slotBar = (w, h) => barGeo(w, h, true).slot
const slotBarBare = (w, h) => barGeo(w, h, false).slot
const slotHype = (w, h) => hypeGeo(w, h).slot
const slotTicket = (w, h, count) => ticketGeo(w, h, count).slot

// ═══════════════════════════════ FIXTURES ROUNDUP ═══════════════════════════

export function FixtureList({ palette: pal, width = 1080, height = 1080, meta = {}, fixtures = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const rows = fixtures
  const texture = usePostLook().texture !== false
  const bandBg = pc(parts, 'bandBg', pal.accent)
  const title = pt(parts, 'title1', 'FIXTURES')
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.035} gap={26} angle={0} />
      {texture ? <div style={{ position: 'absolute', right: -40, bottom: 60, fontFamily: DISPLAY, fontSize: 560, lineHeight: 0.8, color: pc(parts, 'ghostColor', pal.ink), opacity: 0.04, letterSpacing: -16, userSelect: 'none' }}>{(meta.round || '').replace(/[^0-9]/g, '') ? 'R' + (meta.round || '').replace(/[^0-9]/g, '') : ''}</div> : null}
      {topBar({ pal, width, height, parts, team: { logo: club.logo, mono: club.mono }, left: (
        <>
          {title ? <Slab bg={bandBg} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(bandBg) : pal.primary)} size={30} style={{ padding: '9px 18px' }}>{title}</Slab> : null}
          <Kicker color={pc(parts, 'roundColor', pal.accent)} size={14} style={{ marginTop: 14 }}>{`// ${meta.round} · ${meta.date} · ${meta.comp}`}</Kicker>
        </>
      ) })}
      <div style={{ position: 'absolute', left: 56, right: 56, top: barGeo(width, height).h + 8, bottom: bodyEnd(height), display: 'flex', flexDirection: 'column' }}>
        {rows.map((r, i) => {
          const home = r.ha === 'H'
          // A workspace row names two clubs, so its crests carry the row: sized
          // from the row's height and drawn bare. A club row is as it was.
          const cs = r.neutral ? rowCrest(height - barGeo(width, height).h - 8 - bodyEnd(height), rows.length) : 50
          const crestArgs = { fg: pc(parts, 'crestColor', pal.ink), bg: pc(parts, 'crestBg', `${pal.ink}12`), ring: pc(parts, 'crestRing', `${pal.ink}33`) }
          return (
            <div key={i} style={{ flex: 1, display: 'grid', gridTemplateColumns: `${pick(S.A, { square: 162, portrait: 178, story: 204 })}px minmax(0,1fr) 206px`, alignItems: 'center', gap: 18, borderBottom: i < rows.length - 1 ? `1px solid ${pc(parts, 'dividerColor', `${pal.ink}1a`)}` : 'none' }}>
              <div>
                <div style={{ width: 30, height: 4, background: pc(parts, 'fx1TickColor', pal.accent), marginBottom: 8 }} />
                <div style={{ fontFamily: DISPLAY, fontSize: t(30), letterSpacing: 0.5, lineHeight: 0.95, color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</div>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 16, minWidth: 0 }}>
                {r.neutral ? <Crest logo={r.homeLogo} mono={r.homeMono} size={cs} {...crestArgs} /> : null}
                <span style={{ fontFamily: DISPLAY, fontSize: 20, letterSpacing: 2, color: home ? pc(parts, 'homeColor', pal.accent) : pc(parts, 'awayColor', pal.ink), opacity: home ? 1 : 0.55, width: 40, flexShrink: 0, textAlign: r.neutral ? 'center' : undefined }}>{home || meta.allVs ? 'VS' : '@'}</span>
                {r.neutral
                  ? <Crest logo={r.oppLogo} mono={r.oppMono} size={cs} {...crestArgs} />
                  : <Monogram text={r.oppMono} logo={r.oppLogo} size={50} {...crestArgs} />}
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div style={{ fontFamily: DISPLAY, fontSize: t(31), letterSpacing: 0.5, lineHeight: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>{r.opp}<RowForm past={r.past} size={20} /></div>
                  <div style={{ fontFamily: MONO, fontSize: 11, letterSpacing: 1.5, color: pc(parts, 'haColor', pal.ink), opacity: 0.55, marginTop: 4 }}>{haWord(r, home)}</div>
                </div>
              </div>
              <div style={{ textAlign: 'right' }}>
                <div style={{ fontFamily: DISPLAY, fontSize: t(27), letterSpacing: 1, lineHeight: 1, color: pc(parts, 'timeColor', pal.accent), whiteSpace: 'nowrap' }}>{r.time}</div>
                <div style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 1.5, color: pc(parts, 'venueColor', pal.ink), opacity: 0.7, marginTop: 5, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.venue}</div>
              </div>
            </div>
          )
        })}
      </div>
      {creditStrip(pal, height, parts)}
      <Grain opacity={0.3} id="fl-g" />
    </Post>
  )
}
registerParts({
  FX1: [
    textPart('title1', 'Title words', 'Heading', () => 'FIXTURES'),
    colorPart('title1Color', 'Title text colour', 'Heading', (p) => p.primary),
    colorPart('bandBg', 'Title label background', 'Heading', (p) => p.accent),
    colorPart('roundColor', 'Round, date and competition line', 'Heading', (p) => p.accent),
    colorPart('headerBg', 'Header bar', 'Header and footer', null, { autoLabel: 'Background colour' }),
    colorPart('headerRule', 'Line under the header', 'Header and footer', (p) => p.accent),
    colorPart('footerBg', 'Footer bar', 'Header and footer', (p) => p.primary),
    colorPart('footerRule', 'Line over the footer', 'Header and footer', (p) => p.accent),
    colorPart('ghostColor', 'Big faint round number', 'Background', (p) => p.ink),
    colorPart('dividerColor', 'Lines between rows', 'Rows', null, { autoLabel: 'Soft line' }),
    colorPart('fx1TickColor', 'Small bar above the grade', 'Rows', (p) => p.accent),
    colorPart('gradeColor', 'Grade', 'Rows', (p) => p.ink),
    colorPart('homeColor', 'VS mark (home games)', 'Rows', (p) => p.accent),
    colorPart('awayColor', '@ mark (away games)', 'Rows', (p) => p.ink),
    colorPart('crestColor', 'Opposition badge letters', 'Opposition', (p) => p.ink),
    colorPart('crestBg', 'Opposition badge fill', 'Opposition', null, { autoLabel: 'Soft tint' }),
    colorPart('crestRing', 'Opposition badge ring', 'Opposition', null, { autoLabel: 'Soft ring' }),
    colorPart('nameColor', 'Opposition name', 'Opposition', (p) => p.ink),
    colorPart('haColor', 'Home or Away word', 'Opposition', (p) => p.ink),
    colorPart('timeColor', 'Start time', 'Time and ground', (p) => p.accent),
    colorPart('venueColor', 'Ground', 'Time and ground', (p) => p.ink),
  ],
})

export function FixtureHype({ palette: pal, width = 1080, height = 1080, meta = {}, fixtures = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const G = hypeGeo(width, height)
  const rows = fixtures
  const roundNum = (meta.round || '').replace(/[^0-9]/g, '') || '9'
  const texture = usePostLook().texture !== false
  const bandBg = pc(parts, 'bandBg', pal.accent)
  // Everything on the tilted band is the background colour until the band itself is recoloured.
  const bandInk = partPicked(parts, 'bandBg') ? inkOn(bandBg) : pal.primary
  const head1 = pt(parts, 'title1', 'THIS')
  const head2 = pt(parts, 'title2', 'SATURDAY')
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.07} size={10} />
      {/* The ghost round number starts below the sponsor panel, so no text sits under it. */}
      {texture ? <div style={{ position: 'absolute', right: -90, top: share(height, 150) + 70, fontFamily: DISPLAY, fontSize: share(height, 900), lineHeight: 0.7, color: pc(parts, 'ghostColor', pal.accent), opacity: 0.1, letterSpacing: -20, userSelect: 'none' }}>{roundNum}</div> : null}
      <div style={{ position: 'absolute', left: -200, width: 1600, top: 30, height: G.band, background: bandBg, transform: 'rotate(-5deg)', transformOrigin: 'top left' }} />
      <div style={{ position: 'absolute', left: 56, top: 70, zIndex: 3, display: 'flex', flexDirection: 'column', alignItems: 'flex-start' }}>
        <div style={{ fontFamily: MONO, fontSize: 15, letterSpacing: 3, color: pc(parts, 'roundColor', bandInk), fontWeight: 700, maxWidth: G.slot.x - 56 - 20, marginBottom: 6 }}>{`// ${meta.round} · ${meta.comp}`}</div>
        {head1 ? <div style={{ fontFamily: DISPLAY, fontSize: G.fs, lineHeight: 0.86, letterSpacing: -1, color: pc(parts, 'title1Color', bandInk) }}>{head1}</div> : null}
        {head2 ? <div style={{ fontFamily: DISPLAY, fontSize: G.fs, lineHeight: 0.86, letterSpacing: -1, color: pc(parts, 'title2Color', bandInk) }}>{head2}</div> : null}
      </div>
      {/* The sponsor panel (G.slot) is left clear between the title and the shield; the date sits under it. */}
      <div style={{ position: 'absolute', right: width - (G.slot.x + G.slot.w), top: G.slot.y + G.slot.h + 10, zIndex: 3, fontFamily: DISPLAY, fontSize: pick(G.A, { square: 26, portrait: 28, story: 30 }), letterSpacing: 1, color: pc(parts, 'dateColor', bandInk), opacity: 0.85, whiteSpace: 'nowrap' }}>{meta.date}</div>
      <div style={{ position: 'absolute', right: 56, top: G.slot.y, zIndex: 3 }}>
        <Shield logo={club.logo} monogram={club.mono} color={bandInk} size={G.shield} />
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: G.bandLow + 30, bottom: grow(height, 108, 0.03), display: 'flex', flexDirection: 'column', gap: 0 }}>
        {rows.map((r, i) => {
          const home = r.ha === 'H'
          return (
            <div key={i} style={{ flex: 1, display: 'grid', gridTemplateColumns: `52px ${pick(S.A, { square: 150, portrait: 166, story: 196 })}px minmax(0,1fr) 184px`, alignItems: 'center', gap: 20, padding: '0 6px', borderTop: `2px solid ${pc(parts, 'dividerColor', `${pal.ink}22`)}` }}>
              <div style={{ fontFamily: MONO, fontSize: 22, letterSpacing: 1, color: pc(parts, 'numColor', pal.accent) }}>{String(i + 1).padStart(2, '0')}</div>
              <div style={{ fontFamily: DISPLAY, fontSize: t(30), letterSpacing: 0.5, lineHeight: 0.95, color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</div>
              <div style={{ minWidth: 0, display: 'flex', alignItems: 'center', gap: 14 }}>
                <span style={{ fontFamily: DISPLAY, fontSize: 22, letterSpacing: 1, color: home ? pc(parts, 'homeColor', pal.accent) : pc(parts, 'awayColor', pal.ink), opacity: home ? 1 : 0.5, flexShrink: 0, whiteSpace: 'nowrap' }}>{home || meta.allVs ? 'V' : '@'}</span>
                <div style={{ flex: 1, minWidth: 0, fontFamily: DISPLAY, fontSize: t(38), letterSpacing: 0.5, lineHeight: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>{r.opp}</div><RowForm past={r.past} size={24} />
              </div>
              <div style={{ textAlign: 'right' }}>
                <div style={{ fontFamily: DISPLAY, fontSize: 26, color: pc(parts, 'timeColor', pal.ink), lineHeight: 1, whiteSpace: 'nowrap' }}>{r.time}</div>
                <div style={{ fontFamily: MONO, fontSize: 11, letterSpacing: 1.2, color: pc(parts, 'venueColor', pal.ink), opacity: 0.6, marginTop: 4, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.venue} · {home ? 'H' : 'A'}</div>
              </div>
            </div>
          )
        })}
      </div>
      {texture ? <div style={{ position: 'absolute', left: -200, bottom: -28, width: 1600, height: 84, background: pc(parts, 'footerBg', pal.secondary), transform: 'rotate(-2deg)', transformOrigin: 'bottom left' }} /> : null}
      <div style={{ position: 'absolute', left: 56, right: 56, bottom: 22, zIndex: 3, display: 'flex', justifyContent: 'flex-end' }}>
        <Bug ink={pal.ink} />
      </div>
      <Grain opacity={0.32} id="fh-g" />
    </Post>
  )
}
registerParts({
  FX2: [
    textPart('title1', 'Title, first line', 'Heading', () => 'THIS'),
    colorPart('title1Color', 'Title, first line colour', 'Heading', (p) => p.primary),
    textPart('title2', 'Title, second line', 'Heading', () => 'SATURDAY'),
    colorPart('title2Color', 'Title, second line colour', 'Heading', (p) => p.primary),
    colorPart('roundColor', 'Round and competition line', 'Heading', (p) => p.primary),
    colorPart('dateColor', 'Date', 'Heading', (p) => p.primary),
    colorPart('bandBg', 'Tilted title band', 'Heading', (p) => p.accent),
    colorPart('ghostColor', 'Big faint round number', 'Background', (p) => p.accent),
    colorPart('footerBg', 'Tilted strip along the bottom', 'Background', (p) => p.secondary),
    colorPart('dividerColor', 'Lines between rows', 'Rows', null, { autoLabel: 'Soft line' }),
    colorPart('numColor', 'Row number', 'Rows', (p) => p.accent),
    colorPart('gradeColor', 'Grade', 'Rows', (p) => p.ink),
    colorPart('homeColor', 'V mark (home games)', 'Rows', (p) => p.accent),
    colorPart('awayColor', '@ mark (away games)', 'Rows', (p) => p.ink),
    colorPart('nameColor', 'Opposition name', 'Rows', (p) => p.ink),
    colorPart('timeColor', 'Start time', 'Rows', (p) => p.ink),
    colorPart('venueColor', 'Ground', 'Rows', (p) => p.ink),
  ],
})

export function FixtureGrid({ palette: pal, width = 1080, height = 1080, meta = {}, fixtures = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const rows = fixtures
  const title = pt(parts, 'title1', 'FIXTURES')
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={12} />
      <Stripes color={pal.accent} opacity={0.03} gap={30} angle={-18} />
      {topBar({ pal, width, height, parts, rule: false, team: { logo: club.logo, mono: club.mono }, left: (
        <>
          {title ? <div style={{ fontFamily: DISPLAY, fontSize: pick(S.A, { square: 76, portrait: 76, story: 70 }), letterSpacing: -1, lineHeight: 0.9, color: pc(parts, 'title1Color', undefined) }}>{title}</div> : null}
          <Kicker color={pc(parts, 'roundColor', pal.accent)} size={15} style={{ marginTop: 8 }}>{`// ${meta.round} · ${meta.comp}`}</Kicker>
          <div style={{ fontFamily: DISPLAY, fontSize: 22, color: pc(parts, 'dateColor', pal.accent), marginTop: 6 }}>{meta.date}</div>
        </>
      ) })}
      <div style={{ position: 'absolute', left: 56, right: 56, top: barGeo(width, height, false).h + 4, bottom: bodyEnd(height), display: 'grid', gridTemplateColumns: '1fr 1fr', gridTemplateRows: `repeat(${Math.max(3, Math.ceil(rows.length / 2))}, 1fr)`, gap: 18 }}>
        {rows.map((r, i) => {
          const home = r.ha === 'H'
          const tagBg = home ? pc(parts, 'badgeBg', pal.accent) : pc(parts, 'awayBadgeBg', `${pal.ink}1a`)
          const tagInk = home
            ? pc(parts, 'badgeColor', partPicked(parts, 'badgeBg') ? inkOn(tagBg) : pal.primary)
            : pc(parts, 'awayBadgeColor', partPicked(parts, 'awayBadgeBg') ? inkOn(tagBg) : pal.ink)
          return (
            <div key={i} style={{ position: 'relative', background: pc(parts, 'cardBg', pal.secondary), borderTop: `3px solid ${pc(parts, 'cardBorder', pal.accent)}`, padding: '20px 24px', display: 'flex', flexDirection: 'column', justifyContent: 'space-between', overflow: 'hidden' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div style={{ fontFamily: DISPLAY, fontSize: t(30), letterSpacing: 0.5, lineHeight: 1, whiteSpace: 'nowrap', color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</div>
                {r.neutral ? null : <span style={{ fontFamily: MONO, fontSize: 11, letterSpacing: 1.5, padding: '4px 9px', borderRadius: 3, background: tagBg, color: tagInk, fontWeight: 700, flexShrink: 0, whiteSpace: 'nowrap' }}>{home ? 'HOME' : 'AWAY'}</span>}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
                {r.neutral
                  ? <Crest logo={r.homeLogo} mono={r.homeMono} size={84} fg={pc(parts, 'crestColor', pal.ink)} bg={pc(parts, 'crestBg', `${pal.ink}14`)} ring={pc(parts, 'crestRing', `${pal.ink}33`)} />
                  : <Shield logo={firstSide(r, club).logo} monogram={firstSide(r, club).mono} color={pal.ink} size={46} />}
                <span style={{ fontFamily: DISPLAY, fontSize: 22, color: pc(parts, 'vsColor', pal.accent), opacity: 0.9 }}>v</span>
                {r.neutral
                  ? <Crest logo={r.oppLogo} mono={r.oppMono} size={84} fg={pc(parts, 'crestColor', pal.ink)} bg={pc(parts, 'crestBg', `${pal.ink}14`)} ring={pc(parts, 'crestRing', `${pal.ink}33`)} />
                  : <Monogram text={r.oppMono} logo={r.oppLogo} size={46} fg={pc(parts, 'crestColor', pal.ink)} bg={pc(parts, 'crestBg', `${pal.ink}14`)} ring={pc(parts, 'crestRing', `${pal.ink}33`)} />}
                <div style={{ fontFamily: DISPLAY, fontSize: t(28), letterSpacing: 0.5, lineHeight: 0.95, minWidth: 0, flex: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>{r.opp}<RowForm past={r.past} size={18} /></div>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', borderTop: `1px solid ${pc(parts, 'dividerColor', `${pal.ink}1a`)}`, paddingTop: 12 }}>
                <div style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 1.2, color: pc(parts, 'venueColor', pal.ink), opacity: 0.7 }}>{r.venue}</div>
                <div style={{ fontFamily: DISPLAY, fontSize: 26, color: pc(parts, 'timeColor', pal.ink), lineHeight: 1 }}>{r.time}</div>
              </div>
            </div>
          )
        })}
      </div>
      {creditStrip(pal, height, parts)}
      <Grain opacity={0.3} id="fg-g" />
    </Post>
  )
}
registerParts({
  FX3: [
    textPart('title1', 'Title word', 'Heading', () => 'FIXTURES'),
    colorPart('title1Color', 'Title colour', 'Heading', (p) => p.ink),
    colorPart('roundColor', 'Round and competition line', 'Heading', (p) => p.accent),
    colorPart('dateColor', 'Date', 'Heading', (p) => p.accent),
    colorPart('headerBg', 'Header bar', 'Header and footer', null, { autoLabel: 'Background colour' }),
    colorPart('footerBg', 'Footer bar', 'Header and footer', (p) => p.primary),
    colorPart('footerRule', 'Line over the footer', 'Header and footer', (p) => p.accent),
    colorPart('cardBg', 'Match card', 'Cards', (p) => p.secondary),
    colorPart('cardBorder', 'Line across the top of a card', 'Cards', (p) => p.accent),
    colorPart('gradeColor', 'Grade', 'Cards', (p) => p.ink),
    colorPart('badgeBg', 'HOME tag', 'Cards', (p) => p.accent),
    colorPart('badgeColor', 'HOME tag text', 'Cards', (p) => p.primary),
    colorPart('awayBadgeBg', 'AWAY tag', 'Cards', null, { autoLabel: 'Soft tint' }),
    colorPart('awayBadgeColor', 'AWAY tag text', 'Cards', (p) => p.ink),
    colorPart('vsColor', 'Small v between the clubs', 'Cards', (p) => p.accent),
    colorPart('crestColor', 'Opposition badge letters', 'Cards', (p) => p.ink),
    colorPart('crestBg', 'Opposition badge fill', 'Cards', null, { autoLabel: 'Soft tint' }),
    colorPart('crestRing', 'Opposition badge ring', 'Cards', null, { autoLabel: 'Soft ring' }),
    colorPart('nameColor', 'Opposition name', 'Cards', (p) => p.ink),
    colorPart('dividerColor', 'Line above the ground and time', 'Cards', null, { autoLabel: 'Soft line' }),
    colorPart('venueColor', 'Ground', 'Cards', (p) => p.ink),
    colorPart('timeColor', 'Start time', 'Cards', (p) => p.ink),
  ],
})

export function FixtureBoard({ palette: pal, width = 1080, height = 1080, meta = {}, fixtures = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const rows = fixtures
  const cols = `${pick(S.A, { square: 150, portrait: 150, story: 184 })}px minmax(0,1fr) 122px 184px`
  const bandBg = pc(parts, 'bandBg', pal.accent)
  const title = pt(parts, 'title1', 'FIXTURES')
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.05} size={11} />
      {topBar({ pal, width, height, parts, team: { logo: club.logo, mono: club.mono }, left: (
        <>
          {title ? <Slab bg={bandBg} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(bandBg) : pal.primary)} size={30} style={{ padding: '9px 18px' }}>{title}</Slab> : null}
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={14} style={{ marginTop: 14, opacity: 0.72 }}>{`// ${meta.round} · ${meta.date} · ${meta.comp}`}</Kicker>
        </>
      ) })}
      <div style={{ position: 'absolute', left: 56, right: 56, top: barGeo(width, height).h + 8, display: 'grid', gridTemplateColumns: cols, gap: 18, padding: '0 14px 10px', borderBottom: `1px solid ${pc(parts, 'fx4HeadLine', `${pal.ink}22`)}` }}>
        {[pt(parts, 'fx4ColGrade', 'GRADE'), pt(parts, 'fx4ColMatch', 'MATCH'), pt(parts, 'fx4ColTime', 'TIME'), pt(parts, 'fx4ColGround', 'GROUND')].map((h, i) => (
          <div key={i} style={{ fontFamily: MONO, fontSize: 11, letterSpacing: 1.8, color: pc(parts, 'fx4LabelColor', pal.ink), opacity: 0.5, textAlign: i >= 2 ? 'right' : 'left' }}>{h}</div>
        ))}
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: barGeo(width, height).h + 54, bottom: bodyEnd(height), display: 'flex', flexDirection: 'column' }}>
        {rows.map((r, i) => {
          const home = r.ha === 'H'
          return (
            <div key={i} style={{ flex: 1, display: 'grid', gridTemplateColumns: cols, gap: 18, alignItems: 'center', padding: '0 14px', background: i % 2 ? pc(parts, 'cardBg', `${pal.ink}08`) : 'transparent' }}>
              <div style={{ fontFamily: DISPLAY, fontSize: t(26), letterSpacing: 0.5, lineHeight: 0.92, color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, minWidth: 0 }}>
                <span style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1, color: home ? pc(parts, 'homeColor', pal.accent) : pc(parts, 'awayColor', pal.ink), opacity: home ? 1 : 0.5, flexShrink: 0, width: 22 }}>{home || meta.allVs ? 'VS' : '@'}</span>
                <span style={{ fontFamily: DISPLAY, fontSize: t(28), letterSpacing: 0.5, flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>{r.opp}</span><RowForm past={r.past} size={20} />
                {r.neutral ? null : <span style={{ fontFamily: MONO, fontSize: 10, letterSpacing: 1.2, padding: '2px 7px', borderRadius: 3, border: `1px solid ${pc(parts, 'fx4TagBorder', `${pal.ink}30`)}`, color: pc(parts, 'haColor', pal.ink), opacity: 0.6, flexShrink: 0 }}>{home ? 'HOME' : 'AWAY'}</span>}
              </div>
              <div style={{ fontFamily: MONO, fontSize: 20, fontWeight: 700, letterSpacing: 0.5, color: pc(parts, 'timeColor', pal.accent), textAlign: 'right', whiteSpace: 'nowrap' }}>{r.time}</div>
              <div style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 1, color: pc(parts, 'venueColor', pal.ink), opacity: 0.7, textAlign: 'right', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.venue}</div>
            </div>
          )
        })}
      </div>
      {creditStrip(pal, height, parts)}
      <Grain opacity={0.3} id="fb-g" />
    </Post>
  )
}
registerParts({
  FX4: [
    textPart('title1', 'Title words', 'Heading', () => 'FIXTURES'),
    colorPart('title1Color', 'Title text colour', 'Heading', (p) => p.primary),
    colorPart('bandBg', 'Title label background', 'Heading', (p) => p.accent),
    colorPart('roundColor', 'Round, date and competition line', 'Heading', (p) => p.ink),
    colorPart('headerBg', 'Header bar', 'Header and footer', null, { autoLabel: 'Background colour' }),
    colorPart('headerRule', 'Line under the header', 'Header and footer', (p) => p.accent),
    colorPart('footerBg', 'Footer bar', 'Header and footer', (p) => p.primary),
    colorPart('footerRule', 'Line over the footer', 'Header and footer', (p) => p.accent),
    textPart('fx4ColGrade', 'Column title, grade', 'Column titles', () => 'GRADE'),
    textPart('fx4ColMatch', 'Column title, match', 'Column titles', () => 'MATCH'),
    textPart('fx4ColTime', 'Column title, time', 'Column titles', () => 'TIME'),
    textPart('fx4ColGround', 'Column title, ground', 'Column titles', () => 'GROUND'),
    colorPart('fx4LabelColor', 'Column title colour', 'Column titles', (p) => p.ink),
    colorPart('fx4HeadLine', 'Line under the column titles', 'Column titles', null, { autoLabel: 'Soft line' }),
    colorPart('cardBg', 'Shaded rows', 'Rows', null, { autoLabel: 'Soft tint' }),
    colorPart('gradeColor', 'Grade', 'Rows', (p) => p.ink),
    colorPart('homeColor', 'VS mark (home games)', 'Rows', (p) => p.accent),
    colorPart('awayColor', '@ mark (away games)', 'Rows', (p) => p.ink),
    colorPart('nameColor', 'Opposition name', 'Rows', (p) => p.ink),
    colorPart('haColor', 'Home or Away tag text', 'Rows', (p) => p.ink),
    colorPart('fx4TagBorder', 'Home or Away tag outline', 'Rows', null, { autoLabel: 'Soft outline' }),
    colorPart('timeColor', 'Start time', 'Rows', (p) => p.accent),
    colorPart('venueColor', 'Ground', 'Rows', (p) => p.ink),
  ],
})

export function FixtureHeadline({ palette: pal, width = 1080, height = 1080, meta = {}, fixtures = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const b = sz(S.big)
  const rows = fixtures
  const feat = rows[0] || { grade: '', opp: '', oppMono: '', ha: 'H', time: '', venue: '' }
  const rest = rows.slice(1)
  const fHome = feat.ha === 'H'
  const fFirst = firstSide(feat, club)
  // The feature panel keeps its share of a taller post, and the list under it
  // takes what is left, so a story is not a square with a gap at the bottom.
  const headB = barGeo(width, height, false).h + 8
  const panelH = pick(S.A, { square: 426, portrait: 520, story: 900 })
  const crest = pick(S.A, { square: 150, portrait: 170, story: 230 })
  const bandBg = pc(parts, 'bandBg', pal.accent)
  const title = pt(parts, 'title1', 'FIXTURES')
  const featureLabel = pt(parts, 'fx5FeatureText', 'FEATURE MATCH')
  const alsoLabel = pt(parts, 'fx5AlsoText', 'ALSO ON')
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.03} gap={28} angle={0} />
      {topBar({ pal, width, height, parts, team: { logo: club.logo, mono: club.mono }, rule: false, left: (
        <>
          {title ? <Slab bg={bandBg} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(bandBg) : pal.primary)} size={26} style={{ padding: '8px 16px' }}>{title}</Slab> : null}
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={13} style={{ marginTop: 12, opacity: 0.72 }}>{`// ${kickParts(meta)}`}</Kicker>
        </>
      ) })}
      <div style={{ position: 'absolute', left: 56, right: 56, top: headB, height: panelH, boxSizing: 'border-box', background: pc(parts, 'cardBg', pal.secondary), borderTop: `3px solid ${pc(parts, 'cardBorder', pal.accent)}`, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', padding: 24 }}>
        <Kicker color={pc(parts, 'fx5FeatureColor', pal.accent)} size={13} style={{ marginBottom: 22 }}>{`// ${featureLabel ? featureLabel + ' · ' : ''}${feat.neutral ? compOf(meta) : feat.grade}`}</Kicker>
        <div style={{ display: 'flex', alignItems: 'center', gap: 44 }}>
          <div style={{ textAlign: 'center', width: 280 }}>
            <Shield logo={fFirst.logo} monogram={fFirst.mono} color={pal.ink} size={crest} />
            <div style={{ fontFamily: DISPLAY, fontSize: 30, letterSpacing: 0.5, marginTop: 12, color: pc(parts, 'clubColor', undefined) }}>{fFirst.name}</div>
          </div>
          <div style={{ fontFamily: DISPLAY, fontSize: b(60), color: pc(parts, 'vsColor', pal.accent), letterSpacing: 1 }}>{pt(parts, 'fx5VsText', 'VS')}</div>
          <div style={{ textAlign: 'center', width: 280 }}>
            <Shield logo={feat.oppLogo} monogram={feat.oppMono} color={pal.ink} size={crest} />
            <AutoFit max={30} min={16} style={{ fontFamily: DISPLAY, letterSpacing: 0.5, marginTop: 12, textAlign: 'center', color: pc(parts, 'nameColor', undefined) }} deps={[feat.opp]}>{feat.opp}</AutoFit>
            <div style={{ display: 'flex', justifyContent: 'center', marginTop: 8 }}><RowForm past={feat.past} size={22} style={{ marginLeft: 0 }} /></div>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 26, marginTop: 26, fontFamily: MONO, fontSize: 14, letterSpacing: 1.5, color: pal.ink, opacity: 0.85, alignItems: 'center' }}>
          <span style={{ color: pc(parts, 'timeColor', pal.accent), fontWeight: 700 }}>{feat.time}</span><span style={{ opacity: 0.4 }}>·</span><span style={{ color: pc(parts, 'venueColor', undefined) }}>{feat.venue}</span>{feat.neutral ? null : <><span style={{ opacity: 0.4 }}>·</span><span style={{ color: pc(parts, 'haColor', undefined) }}>{fHome ? 'HOME' : 'AWAY'}</span></>}
        </div>
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: headB + panelH + 28, bottom: bodyEnd(height), display: 'flex', flexDirection: 'column' }}>
        <Kicker color={pc(parts, 'fx5AlsoColor', pal.ink)} size={12} style={{ opacity: 0.55, marginBottom: 12 }}>{`// ${alsoLabel ? alsoLabel + ' ' : ''}${meta.date}`}</Kicker>
        <div style={{ ...(S.A === 'square' ? null : { flex: 1, minHeight: 0, gridAutoRows: '1fr' }), display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: '6px 34px' }}>
          {rest.map((r, i) => {
            const home = r.ha === 'H'
            return (
              <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '7px 0', borderBottom: `1px solid ${pc(parts, 'dividerColor', `${pal.ink}14`)}` }}>
                <span style={{ fontFamily: DISPLAY, fontSize: t(19), width: 104, flexShrink: 0, lineHeight: 1, color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</span>
                <span style={{ fontFamily: MONO, fontSize: 11, color: home ? pc(parts, 'homeColor', pal.accent) : pc(parts, 'awayColor', pal.ink), opacity: home ? 1 : 0.5, flexShrink: 0, whiteSpace: 'nowrap' }}>{home || meta.allVs ? 'v' : '@'}</span>
                <span style={{ fontFamily: DISPLAY, fontSize: t(20), flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>{r.opp}</span><RowForm past={r.past} size={16} />
                <span style={{ fontFamily: MONO, fontSize: 12, color: pc(parts, 'fx5ListTimeColor', pal.accent), flexShrink: 0, whiteSpace: 'nowrap' }}>{r.time}</span>
              </div>
            )
          })}
        </div>
      </div>
      {creditStrip(pal, height, parts)}
      <Grain opacity={0.3} id="fhd-g" />
    </Post>
  )
}
registerParts({
  FX5: [
    textPart('title1', 'Title words', 'Heading', () => 'FIXTURES'),
    colorPart('title1Color', 'Title text colour', 'Heading', (p) => p.primary),
    colorPart('bandBg', 'Title label background', 'Heading', (p) => p.accent),
    colorPart('roundColor', 'Round, date and competition line', 'Heading', (p) => p.ink),
    colorPart('headerBg', 'Header bar', 'Header and footer', null, { autoLabel: 'Background colour' }),
    colorPart('footerBg', 'Footer bar', 'Header and footer', (p) => p.primary),
    colorPart('footerRule', 'Line over the footer', 'Header and footer', (p) => p.accent),
    colorPart('cardBg', 'Feature match panel', 'Feature match', (p) => p.secondary),
    colorPart('cardBorder', 'Line across the top of the panel', 'Feature match', (p) => p.accent),
    textPart('fx5FeatureText', 'Feature match label', 'Feature match', () => 'FEATURE MATCH'),
    colorPart('fx5FeatureColor', 'Feature match label colour', 'Feature match', (p) => p.accent),
    colorPart('clubColor', 'Club name', 'Feature match', (p) => p.ink),
    textPart('fx5VsText', 'Word between the clubs', 'Feature match', () => 'VS'),
    colorPart('vsColor', 'Word between the clubs colour', 'Feature match', (p) => p.accent),
    colorPart('nameColor', 'Opposition name', 'Feature match', (p) => p.ink),
    colorPart('timeColor', 'Start time', 'Feature match', (p) => p.accent),
    colorPart('venueColor', 'Ground', 'Feature match', (p) => p.ink),
    colorPart('haColor', 'Home or Away word', 'Feature match', (p) => p.ink),
    textPart('fx5AlsoText', 'List heading', 'Other matches', () => 'ALSO ON'),
    colorPart('fx5AlsoColor', 'List heading colour', 'Other matches', (p) => p.ink),
    colorPart('dividerColor', 'Lines between rows', 'Other matches', null, { autoLabel: 'Soft line' }),
    colorPart('gradeColor', 'Grade', 'Other matches', (p) => p.ink),
    colorPart('homeColor', 'v mark (home games)', 'Other matches', (p) => p.accent),
    colorPart('awayColor', '@ mark (away games)', 'Other matches', (p) => p.ink),
    colorPart('fx5ListTimeColor', 'Start time in the list', 'Other matches', (p) => p.accent),
  ],
})

export function FixtureSchedule({ palette: pal, width = 1080, height = 1080, meta = {}, fixtures = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const toMin = (t) => {
    const m = String(t || '').trim().match(/(\d{1,2}):(\d{2})\s*(AM|PM)?/i)
    if (!m) return 9999
    let h = +m[1]; const mm = +m[2]; const ap = (m[3] || '').toUpperCase()
    if (ap === 'PM' && h !== 12) h += 12; if (ap === 'AM' && h === 12) h = 0
    return h * 60 + mm
  }
  const rows = [...fixtures].sort((a, b) => toMin(a.time) - toMin(b.time))
  const bandBg = pc(parts, 'bandBg', pal.accent)
  const title = pt(parts, 'title1', 'MATCH-DAY')
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      {topBar({ pal, width, height, parts, team: { logo: club.logo, mono: club.mono }, left: (
        <>
          {title ? <Slab bg={bandBg} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(bandBg) : pal.primary)} size={28} style={{ padding: '9px 17px' }}>{title}</Slab> : null}
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={14} style={{ marginTop: 14, opacity: 0.72 }}>{`// ${meta.round} · ${meta.date} · ${meta.comp}`}</Kicker>
        </>
      ) })}
      <div style={{ position: 'absolute', left: 56, right: 56, top: barGeo(width, height).h + 10, bottom: bodyEnd(height) }}>
        <div style={{ position: 'absolute', left: 158, top: 12, bottom: 12, width: 2, background: pc(parts, 'dividerColor', `${pal.ink}22`) }} />
        <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
          {rows.map((r, i) => {
            const home = r.ha === 'H'
            return (
              <div key={i} style={{ flex: 1, display: 'flex', alignItems: 'center', position: 'relative' }}>
                <div style={{ width: 150, textAlign: 'right', paddingRight: 26, fontFamily: DISPLAY, fontSize: t(32), color: pc(parts, 'timeColor', pal.accent), lineHeight: 1, flexShrink: 0 }}>{String(r.time || '').replace(' ', '')}</div>
                <div style={{ width: 16, height: 16, borderRadius: '50%', background: pc(parts, 'fx6DotColor', pal.accent), border: `3px solid ${pc(parts, 'fx6DotRing', pal.primary)}`, zIndex: 2, flexShrink: 0 }} />
                <div style={{ flex: 1, minWidth: 0, paddingLeft: 26, display: 'flex', alignItems: 'center', gap: 14 }}>
                  <span style={{ fontFamily: DISPLAY, fontSize: 26, width: 132, flexShrink: 0, lineHeight: 0.95, color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</span>
                  <span style={{ fontFamily: MONO, fontSize: 13, color: home ? pc(parts, 'homeColor', pal.accent) : pc(parts, 'awayColor', pal.ink), opacity: home ? 1 : 0.5, flexShrink: 0, width: 24 }}>{home || meta.allVs ? 'VS' : '@'}</span>
                  <span style={{ fontFamily: DISPLAY, fontSize: t(30), flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>{r.opp}</span><RowForm past={r.past} size={20} />
                  <span style={{ fontFamily: MONO, fontSize: 12, color: pc(parts, 'venueColor', pal.ink), opacity: 0.6, flexShrink: 0, whiteSpace: 'nowrap' }}>{r.neutral ? r.venue : <>{r.venue} · {home ? 'H' : 'A'}</>}</span>
                </div>
              </div>
            )
          })}
        </div>
      </div>
      {creditStrip(pal, height, parts)}
      <Grain opacity={0.3} id="fsch-g" />
    </Post>
  )
}
registerParts({
  FX6: [
    textPart('title1', 'Title words', 'Heading', () => 'MATCH-DAY'),
    colorPart('title1Color', 'Title text colour', 'Heading', (p) => p.primary),
    colorPart('bandBg', 'Title label background', 'Heading', (p) => p.accent),
    colorPart('roundColor', 'Round, date and competition line', 'Heading', (p) => p.ink),
    colorPart('headerBg', 'Header bar', 'Header and footer', null, { autoLabel: 'Background colour' }),
    colorPart('headerRule', 'Line under the header', 'Header and footer', (p) => p.accent),
    colorPart('footerBg', 'Footer bar', 'Header and footer', (p) => p.primary),
    colorPart('footerRule', 'Line over the footer', 'Header and footer', (p) => p.accent),
    colorPart('dividerColor', 'Line down the timeline', 'Timeline', null, { autoLabel: 'Soft line' }),
    colorPart('timeColor', 'Start time', 'Timeline', (p) => p.accent),
    colorPart('fx6DotColor', 'Timeline dot', 'Timeline', (p) => p.accent),
    colorPart('fx6DotRing', 'Timeline dot outline', 'Timeline', (p) => p.primary),
    colorPart('gradeColor', 'Grade', 'Matches', (p) => p.ink),
    colorPart('homeColor', 'VS mark (home games)', 'Matches', (p) => p.accent),
    colorPart('awayColor', '@ mark (away games)', 'Matches', (p) => p.ink),
    colorPart('nameColor', 'Opposition name', 'Matches', (p) => p.ink),
    colorPart('venueColor', 'Ground', 'Matches', (p) => p.ink),
  ],
})

// ════════════════════════════════ SINGLE RESULT ═════════════════════════════

// What the club can set on the six single-result layouts (Brand, "This layout's elements").
// RS1 to RS6 share the keys they have in common, so a heading band, a team name or a win
// colour picked on one is still there on its neighbour. A key with an rs<N> prefix is
// that layout's own.
const RS_HEAD = 'Heading', RS_TEAMS = 'Teams and scores', RS_RESULT = 'Result line', RS_POTM = 'Player of the match', RS_FOOT = 'Footer'
const rsHeading = (rule) => [
  textPart('title1', 'Heading word', RS_HEAD, () => 'RESULT'),
  colorPart('title1Color', 'Heading word colour', RS_HEAD, (p) => p.primary),
  colorPart('bandBg', 'Heading band', RS_HEAD, (p) => p.accent),
  colorPart('roundColor', 'Round and date line', RS_HEAD, (p) => p.ink),
  colorPart('headerBg', 'Header bar', RS_HEAD, null, { autoLabel: 'No fill' }),
  ...(rule ? [colorPart('headerRule', 'Line under the header', RS_HEAD, (p) => p.accent)] : []),
]
const rsPotm = (chip) => [
  colorPart('potmBg', chip ? 'Player of the match chip' : 'Player of the match bar', RS_POTM, chip ? null : (p) => p.secondary, chip ? { autoLabel: 'Soft tint' } : undefined),
  colorPart('potmRule', chip ? 'Chip outline' : 'Line beside the bar', RS_POTM, (p) => p.accent),
  textPart('potmLabel', 'Label word', RS_POTM, () => '★ POTM'),
  colorPart('potmLabelColor', 'Label colour', RS_POTM, (p) => p.accent),
  colorPart('potmNameColor', 'Player name', RS_POTM, (p) => p.ink),
  colorPart('potmLineColor', 'Runs and wickets line', RS_POTM, (p) => p.ink),
]
const rsFooter = () => [
  colorPart('footerBg', 'Footer bar', RS_FOOT, (p) => p.primary),
  colorPart('footerRule', 'Footer line', RS_FOOT, (p) => p.accent),
]
// The result panel RS3 and RS5 share: a "MATCH RESULT" label over the result line.
const rsResultPanel = () => [
  colorPart('resultBg', 'Result panel', RS_RESULT, (p) => p.secondary),
  colorPart('resultRule', 'Line beside the panel', RS_RESULT, (p) => p.accent),
  textPart('resultLabel', 'Label words', RS_RESULT, () => '// MATCH RESULT'),
  colorPart('resultLabelColor', 'Label colour', RS_RESULT, (p) => p.accent),
  colorPart('resultLineColor', 'Result line', RS_RESULT, (p) => p.ink),
]

export function ResultMarginHero({ palette: pal, width = 1080, height = 1080, result: r, sponsors, parts }) {
  const texture = usePostLook().texture !== false
  const S = roundScale(width, height)
  const b = sz(S.big)
  const { won, winnerName, tied } = outcomeBits(r)
  const bigWord = pt(parts, 'rs1Word', tied ? (r.resultWord || 'TIE') : 'WIN')
  // The player-of-the-match bar sits just above the credit strip; the score boxes sit above it.
  const potmB = creditH(height) + grow(height, 18, 0.1)
  const band = pc(parts, 'bandBg', pal.accent)
  const winC = pc(parts, 'winColor', pal.accent)
  const lossC = pc(parts, 'lossColor', pal.ink)
  const ringC = pc(parts, 'markRing', pal.ink)
  const markC = pc(parts, 'markColor', pal.ink)
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.04} gap={28} angle={-20} />
      {texture ? <div style={{ position: 'absolute', left: -60, bottom: -40, fontFamily: DISPLAY, fontSize: share(height, 760), lineHeight: 0.72, color: pal.accent, opacity: 0.08, letterSpacing: -20, userSelect: 'none' }}>{won ? 'W' : tied ? 'T' : 'L'}</div> : null}
      {topBar({ pal, width, height, parts, team: { logo: r.us.logo, mono: r.us.mono }, left: (
        <>
          <Slab bg={band} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary)} size={26} style={{ padding: '8px 16px' }}>{pt(parts, 'title1', 'RESULT')}</Slab>
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={13} style={{ marginTop: 12, opacity: 0.72 }}>{headLine(r)}</Kicker>
        </>
      ) })}
      <div style={{ position: 'absolute', left: 56, right: 56, top: barGeo(width, height).h + 56, ...anchor(S.A, null, { bottom: potmB + 148 + 180, justifyContent: 'center' }), display: 'flex', flexDirection: 'column' }}>
        <div style={{ fontFamily: DISPLAY, fontSize: b(60), letterSpacing: 2, color: pc(parts, 'rs1WinnerColor', pal.ink), opacity: 0.55, lineHeight: 1 }}>{winnerName}</div>
        <AutoFit max={b(260)} min={120} style={{ fontFamily: DISPLAY, color: pc(parts, 'rs1WordColor', pal.ink), letterSpacing: -4, lineHeight: 0.82, marginTop: 2 }} deps={[bigWord]}>{bigWord}</AutoFit>
        <div style={{ fontFamily: DISPLAY, fontSize: b(92), letterSpacing: 1, color: pc(parts, 'rs1MarginColor', pal.accent), lineHeight: 1, marginTop: 4 }}>{r.margin}</div>
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, ...anchor(S.A, { top: 700 }, { bottom: potmB + 148 }), display: 'grid', gridTemplateColumns: '1fr auto 1fr', alignItems: 'center', gap: 22 }}>
        <div style={{ padding: '18px 22px', background: won ? `${winC}1f` : `${lossC}0c`, border: `2px solid ${won ? winC : lossC + '22'}`, display: 'flex', alignItems: 'center', gap: 16 }}>
          <Monogram text={r.us.mono} logo={r.us.logo} size={56} fg={markC} bg={`${pal.ink}14`} ring={`${ringC}33`} />
          <div>
            <div style={{ fontFamily: DISPLAY, fontSize: 22, letterSpacing: 1, lineHeight: 1, whiteSpace: 'nowrap', color: pc(parts, 'nameColor', undefined) }}>{r.us.name}</div>
            <div style={{ fontFamily: DISPLAY, fontSize: 52, letterSpacing: -0.5, lineHeight: 1, marginTop: 4, color: pc(parts, 'statColor', undefined) }}>{r.us.score} <span style={{ fontSize: 22, opacity: 0.6, color: pc(parts, 'subColor', undefined) }}>({r.us.overs})</span></div>
          </div>
        </div>
        <div style={{ fontFamily: DISPLAY, fontSize: 40, letterSpacing: 1, color: pc(parts, 'vsColor', pal.accent) }}>v</div>
        <div style={{ padding: '18px 22px', background: !won && !tied ? `${winC}1f` : `${lossC}0c`, border: `2px solid ${!won && !tied ? winC : lossC + '22'}`, display: 'flex', alignItems: 'center', gap: 16, justifyContent: 'flex-end', textAlign: 'right' }}>
          <div>
            <div style={{ fontFamily: DISPLAY, fontSize: 22, letterSpacing: 1, lineHeight: 1, whiteSpace: 'nowrap', color: pc(parts, 'nameColor', undefined) }}>{r.them.name}</div>
            <div style={{ fontFamily: DISPLAY, fontSize: 52, letterSpacing: -0.5, lineHeight: 1, marginTop: 4, color: pc(parts, 'statColor', undefined) }}>{r.them.score} <span style={{ fontSize: 22, opacity: 0.6, color: pc(parts, 'subColor', undefined) }}>({r.them.overs})</span></div>
          </div>
          <Monogram text={r.them.mono} logo={r.them.logo} size={56} fg={markC} bg={`${pal.ink}14`} ring={`${ringC}33`} />
        </div>
      </div>
      {(r.potm.first || r.potm.last) && (
        <div style={{ position: 'absolute', left: 0, right: 0, bottom: potmB, padding: '0 56px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16, padding: '14px 20px', background: pc(parts, 'potmBg', pal.secondary), borderLeft: `4px solid ${pc(parts, 'potmRule', pal.accent)}` }}>
            <span style={{ fontFamily: DISPLAY, fontSize: 16, letterSpacing: 2, color: pc(parts, 'potmLabelColor', pal.accent), whiteSpace: 'nowrap', flexShrink: 0 }}>{pt(parts, 'potmLabel', '★ POTM')}</span>
            <span style={{ fontFamily: DISPLAY, fontSize: 28, letterSpacing: 0.5, whiteSpace: 'nowrap', flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'potmNameColor', undefined) }}>{r.potm.first} {r.potm.last}</span>
            <span style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1, color: pc(parts, 'potmLineColor', pal.ink), opacity: 0.75, whiteSpace: 'nowrap', flexShrink: 0 }}>{r.potm.line}</span>
          </div>
        </div>
      )}
      {creditStrip(pal, height, parts)}
      <Grain opacity={0.3} id="rmh-g" />
    </Post>
  )
}
registerParts({
  RS1: [
    ...rsHeading(true),
    textPart('rs1Word', 'Big word (WIN or TIE)', 'Big result', () => 'WIN'),
    colorPart('rs1WordColor', 'Big word colour', 'Big result', (p) => p.ink),
    colorPart('rs1WinnerColor', 'Winning team name', 'Big result', (p) => p.ink),
    colorPart('rs1MarginColor', 'Margin', 'Big result', (p) => p.accent),
    colorPart('winColor', 'Winning team box', RS_TEAMS, (p) => p.accent),
    colorPart('lossColor', 'Losing or tied team box', RS_TEAMS, (p) => p.ink),
    colorPart('markRing', 'Club badge ring', RS_TEAMS, (p) => p.ink),
    colorPart('markColor', 'Club badge letters', RS_TEAMS, (p) => p.ink),
    colorPart('nameColor', 'Team name', RS_TEAMS, (p) => p.ink),
    colorPart('statColor', 'Score', RS_TEAMS, (p) => p.ink),
    colorPart('subColor', 'Overs', RS_TEAMS, (p) => p.ink),
    colorPart('vsColor', 'The v between the teams', RS_TEAMS, (p) => p.accent),
    ...rsPotm(false),
    ...rsFooter(),
  ],
})

export function ResultBroadcast({ palette: pal, width = 1080, height = 1080, result: r, sponsors, parts }) {
  const S = roundScale(width, height)
  const b = sz(S.big)
  const { won, tied, line } = outcomeBits(r)
  // RS2 feedback: the top performers were clipping at the bottom. The whole body
  // is now a single flex column (header→footer) so the team rows shrink and the
  // performers grow to fill — they can never run off the bottom regardless of how
  // many rows come back, and the performers are enlarged to be the focus.
  // `t` is the team in TeamRow, so the two scaled sizes are resolved first.
  const rowName = b(38)
  const rowScore = b(58)
  const band = pc(parts, 'bandBg', pal.accent)
  const winC = pc(parts, 'winColor', pal.accent)
  const lossC = pc(parts, 'lossColor', pal.ink)
  const badge = pc(parts, 'badgeBg', pal.accent)
  const TeamRow = ({ t, isWinner }) => (
    <div style={{ display: 'flex', alignItems: 'center', gap: 20, padding: '15px 24px', background: isWinner ? `${winC}1a` : `${lossC}08`, borderLeft: `6px solid ${isWinner ? winC : lossC + '22'}` }}>
      <Monogram text={t.mono} logo={t.logo} size={60} fg={pc(parts, 'markColor', pal.ink)} bg={`${pal.ink}14`} ring={`${pc(parts, 'markRing', pal.ink)}40`} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontFamily: DISPLAY, fontSize: rowName, letterSpacing: 0.5, lineHeight: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>{t.name}</div>
        <div style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 1.5, color: pc(parts, 'subColor', pal.ink), opacity: 0.6, marginTop: 5 }}>{t.overs} OVERS</div>
      </div>
      {isWinner && <span style={{ fontFamily: DISPLAY, fontSize: 15, letterSpacing: 2, color: pc(parts, 'badgeColor', partPicked(parts, 'badgeBg') ? inkOn(badge) : pal.primary), background: badge, padding: '4px 11px' }}>{pt(parts, 'winTagWord', 'WON')}</span>}
      <div style={{ fontFamily: DISPLAY, fontSize: rowScore, letterSpacing: -1, lineHeight: 1, color: pc(parts, 'statColor', undefined) }}>{t.score}</div>
    </div>
  )
  const Col = ({ title, items, accent }) => (
    <div>
      <div style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 1.8, color: pc(parts, 'rs2ColTitle', pal.ink), opacity: 0.55, marginBottom: 6 }}>{title}</div>
      {items.map((p, i) => (
        <div key={i} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 10, padding: '6px 0', borderBottom: `1px solid ${pc(parts, 'dividerColor', pal.ink)}14`, fontFamily: DISPLAY }}>
          <span style={{ fontSize: 27, letterSpacing: 0.5, flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'perfNameColor', undefined) }}>{p.n}</span>
          <span style={{ fontSize: 21, color: accent, letterSpacing: 0.5, whiteSpace: 'nowrap', flexShrink: 0 }}>{p.l}</span>
        </div>
      ))}
    </div>
  )
  const tall = S.A !== 'square'
  const Performers = ({ mono, color, lineColor, bat, bowl }) => (
    <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column' }}>
      <div style={{ fontFamily: DISPLAY, fontSize: b(25), letterSpacing: 2, color, marginBottom: 12, flexShrink: 0 }}>{mono}{` · ${pt(parts, 'rs2PerfWord', 'TOP PERFORMERS')}`}</div>
      {/* Pushed apart to fill the panel on a taller post. At square the two
          columns keep their original fixed 14px gap — stretching them there
          lets the box shrink past its own content and the BOWLING heading
          disappears altogether. */}
      <div style={{ ...(tall ? { flex: 1, minHeight: 0, justifyContent: 'space-between' } : null), display: 'flex', flexDirection: 'column', gap: 14 }}>
        <Col title="BATTING" items={bat} accent={lineColor} />
        <Col title="BOWLING" items={bowl} accent={lineColor} />
      </div>
    </div>
  )
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={10} />
      <Stripes color={pal.accent} opacity={0.03} gap={30} angle={0} />
      {topBar({ pal, width, height, parts, team: { logo: r.us.logo, mono: r.us.mono }, left: (
        <>
          <Slab bg={band} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary)} size={26} style={{ padding: '8px 16px' }}>{pt(parts, 'title1', 'RESULT')}</Slab>
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={12} style={{ marginTop: 11, opacity: 0.72 }}>{headLine(r, true)}</Kicker>
        </>
      ) })}
      <div style={{ position: 'absolute', left: 56, right: 56, top: barGeo(width, height).h + 18, bottom: bodyEnd(height), display: 'flex', flexDirection: 'column' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 9, flexShrink: 0 }}>
          <TeamRow t={r.us} isWinner={won} />
          <div style={{ textAlign: 'center', fontFamily: DISPLAY, fontSize: 24, letterSpacing: 3, color: pc(parts, 'resultLineColor', pal.accent) }}>{line}</div>
          <TeamRow t={r.them} isWinner={!won && !tied} />
        </div>
        <div style={{ flex: 1, minHeight: 0, display: 'flex', gap: 40, marginTop: 28, overflow: 'hidden' }}>
          <Performers mono={r.us.mono} color={pc(parts, 'rs2UsHead', pal.accent)} lineColor={pc(parts, 'rs2UsLine', pal.accent)} bat={r.topBat.us} bowl={r.topBowl.us} />
          <Performers mono={r.them.mono} color={pc(parts, 'rs2ThemHead', pal.ink)} lineColor={pc(parts, 'rs2ThemLine', pal.ink)} bat={r.topBat.them} bowl={r.topBowl.them} />
        </div>
        {(r.potm.first || r.potm.last) && (
          <div style={{ flexShrink: 0, display: 'flex', alignItems: 'center', gap: 16, padding: '14px 20px', background: pc(parts, 'potmBg', pal.secondary), borderLeft: `4px solid ${pc(parts, 'potmRule', pal.accent)}`, marginTop: 16 }}>
            <span style={{ fontFamily: DISPLAY, fontSize: 16, letterSpacing: 2, color: pc(parts, 'potmLabelColor', pal.accent), whiteSpace: 'nowrap', flexShrink: 0 }}>{pt(parts, 'potmLabel', '★ POTM')}</span>
            <span style={{ fontFamily: DISPLAY, fontSize: 28, letterSpacing: 0.5, whiteSpace: 'nowrap', flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'potmNameColor', undefined) }}>{r.potm.first} {r.potm.last}</span>
            <span style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1, color: pc(parts, 'potmLineColor', pal.ink), opacity: 0.75, whiteSpace: 'nowrap', flexShrink: 0 }}>{r.potm.line}</span>
          </div>
        )}
      </div>
      {creditStrip(pal, height, parts)}
      <Grain opacity={0.3} id="rb-g" />
    </Post>
  )
}
registerParts({
  RS2: [
    ...rsHeading(true),
    colorPart('winColor', 'Winning team row', RS_TEAMS, (p) => p.accent),
    colorPart('lossColor', 'Losing or tied team row', RS_TEAMS, (p) => p.ink),
    colorPart('markRing', 'Club badge ring', RS_TEAMS, (p) => p.ink),
    colorPart('markColor', 'Club badge letters', RS_TEAMS, (p) => p.ink),
    colorPart('nameColor', 'Team name', RS_TEAMS, (p) => p.ink),
    colorPart('subColor', 'Overs', RS_TEAMS, (p) => p.ink),
    colorPart('statColor', 'Score', RS_TEAMS, (p) => p.ink),
    textPart('winTagWord', 'Winner tag word', RS_TEAMS, () => 'WON'),
    colorPart('badgeBg', 'Winner tag', RS_TEAMS, (p) => p.accent),
    colorPart('badgeColor', 'Winner tag text', RS_TEAMS, (p) => p.primary),
    colorPart('resultLineColor', 'Result line', RS_RESULT, (p) => p.accent),
    textPart('rs2PerfWord', 'Performers heading words', 'Top performers', () => 'TOP PERFORMERS'),
    colorPart('rs2UsHead', 'Our heading', 'Top performers', (p) => p.accent),
    colorPart('rs2UsLine', 'Our runs and wickets', 'Top performers', (p) => p.accent),
    colorPart('rs2ThemHead', 'Their heading', 'Top performers', (p) => p.ink),
    colorPart('rs2ThemLine', 'Their runs and wickets', 'Top performers', (p) => p.ink),
    colorPart('rs2ColTitle', 'Batting and bowling labels', 'Top performers', (p) => p.ink),
    colorPart('perfNameColor', 'Player names', 'Top performers', (p) => p.ink),
    colorPart('dividerColor', 'Lines between players', 'Top performers', (p) => p.ink),
    ...rsPotm(false),
    ...rsFooter(),
  ],
})

export function ResultVersusColumns({ palette: pal, width = 1080, height = 1080, result: r, sponsors, parts }) {
  const S = roundScale(width, height)
  const b = sz(S.big)
  const { won, tied, line } = outcomeBits(r)
  // `t` is the team inside Column, so the scaled size is resolved out here
  // rather than shadowed by the parameter.
  const bigF = b(96)
  const band = pc(parts, 'bandBg', pal.accent)
  const winC = pc(parts, 'winColor', pal.accent)
  const lossC = pc(parts, 'lossColor', pal.ink)
  const badge = pc(parts, 'badgeBg', pal.accent)
  const Column = ({ t, isWinner }) => (
    <div style={{ flex: 1, position: 'relative', background: isWinner ? `${winC}16` : 'transparent', border: `2px solid ${isWinner ? winC : lossC + '1f'}`, padding: '28px 26px', display: 'flex', flexDirection: 'column' }}>
      {isWinner && <div style={{ position: 'absolute', top: -15, left: 26, padding: '4px 12px', background: badge, color: pc(parts, 'badgeColor', partPicked(parts, 'badgeBg') ? inkOn(badge) : pal.primary), fontFamily: DISPLAY, fontSize: 15, letterSpacing: 2 }}>{pt(parts, 'winTagWord', 'WINNER')}</div>}
      <Shield logo={t.logo} monogram={t.mono} color={pc(parts, 'markColor', pal.ink)} size={76} />
      <div style={{ fontFamily: DISPLAY, fontSize: 30, letterSpacing: 0.5, lineHeight: 1, marginTop: 16, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>{t.name}</div>
      <div style={{ fontFamily: DISPLAY, fontSize: bigF, letterSpacing: -2, lineHeight: 0.95, marginTop: 6, color: pc(parts, 'statColor', undefined) }}>{t.score}</div>
      <div style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1.5, color: pc(parts, 'subColor', pal.ink), opacity: 0.6 }}>{t.overs} OVERS</div>
      <div style={{ marginTop: 22, paddingTop: 16, borderTop: `1px solid ${pc(parts, 'dividerColor', pal.ink)}22` }}>
        <div style={{ fontFamily: MONO, fontSize: 11, letterSpacing: 1.8, color: pc(parts, 'rs3PerfHead', pal.accent), marginBottom: 8 }}>{pt(parts, 'rs3PerfWord', 'TOP BAT · TOP BOWL')}</div>
        {[t.bat[0], t.bowl[0]].filter(Boolean).map((p, i) => (
          <div key={i} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 10, padding: '5px 0', fontFamily: DISPLAY }}>
            <span style={{ fontSize: 24, letterSpacing: 0.5, flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'perfNameColor', undefined) }}>{p.n}</span>
            <span style={{ fontSize: 18, color: pc(parts, 'rs3PerfLine', pal.ink), opacity: 0.85, whiteSpace: 'nowrap', flexShrink: 0 }}>{p.l}</span>
          </div>
        ))}
      </div>
    </div>
  )
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.035} gap={26} angle={-22} />
      {topBar({ pal, width, height, parts, team: { logo: r.us.logo, mono: r.us.mono }, rule: false, left: (
        <>
          <Slab bg={band} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary)} size={28} style={{ padding: '9px 17px' }}>{pt(parts, 'title1', 'RESULT')}</Slab>
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={13} style={{ marginTop: 12, opacity: 0.72 }}>{headLine(r)}</Kicker>
        </>
      ) })}
      {/* One column from header to credit strip: the two team columns take what the
          result panel leaves, so the panel (taller with a POTM chip) can never cover them. */}
      <div style={{ position: 'absolute', left: 56, right: 56, top: barGeo(width, height, false).h + 14, bottom: bodyEnd(height), display: 'flex', flexDirection: 'column', gap: 18 }}>
        <div style={{ flex: 1, minHeight: 0, display: 'flex', alignItems: 'stretch', gap: 0 }}>
          <Column t={{ ...r.us, bat: r.topBat.us, bowl: r.topBowl.us }} isWinner={won} />
          <div style={{ width: 90, display: 'grid', placeItems: 'center' }}>
            <div style={{ fontFamily: DISPLAY, fontSize: 56, letterSpacing: 1, color: pc(parts, 'vsColor', pal.accent) }}>{pt(parts, 'rs3VsWord', 'VS')}</div>
          </div>
          <Column t={{ ...r.them, bat: r.topBat.them, bowl: r.topBowl.them }} isWinner={!won && !tied} />
        </div>
        <div style={{ flexShrink: 0, padding: '18px 26px 22px', background: pc(parts, 'resultBg', pal.secondary), borderLeft: `4px solid ${pc(parts, 'resultRule', pal.accent)}`, textAlign: 'center' }}>
          <Kicker color={pc(parts, 'resultLabelColor', pal.accent)} size={12} style={{ marginBottom: 8 }}>{pt(parts, 'resultLabel', `// MATCH RESULT`)}</Kicker>
          <div style={{ fontFamily: DISPLAY, fontSize: b(44), letterSpacing: 0, lineHeight: 1.02, color: pc(parts, 'resultLineColor', undefined) }}>{line}</div>
          {(r.potm.first || r.potm.last) && (
            <div style={{ display: 'inline-flex', alignItems: 'center', gap: 14, marginTop: 14, padding: '10px 20px', background: pc(parts, 'potmBg', `${pal.ink}10`), border: `1.5px solid ${pc(parts, 'potmRule', pal.accent)}` }}>
              <span style={{ fontFamily: DISPLAY, fontSize: 20, letterSpacing: 2, color: pc(parts, 'potmLabelColor', pal.accent), whiteSpace: 'nowrap' }}>{pt(parts, 'potmLabel', '★ POTM')}</span>
              <span style={{ fontFamily: DISPLAY, fontSize: 30, letterSpacing: 0.5, whiteSpace: 'nowrap', color: pc(parts, 'potmNameColor', undefined) }}>{r.potm.first} {r.potm.last}</span>
              <span style={{ fontFamily: MONO, fontSize: 16, letterSpacing: 1, color: pc(parts, 'potmLineColor', pal.ink), opacity: 0.8, whiteSpace: 'nowrap' }}>{r.potm.line}</span>
            </div>
          )}
        </div>
      </div>
      {creditStrip(pal, height, parts)}
      <Grain opacity={0.3} id="rvc-g" />
    </Post>
  )
}
registerParts({
  RS3: [
    ...rsHeading(false),
    colorPart('winColor', 'Winning team box', RS_TEAMS, (p) => p.accent),
    colorPart('lossColor', 'Losing or tied team box', RS_TEAMS, (p) => p.ink),
    textPart('winTagWord', 'Winner tag word', RS_TEAMS, () => 'WINNER'),
    colorPart('badgeBg', 'Winner tag', RS_TEAMS, (p) => p.accent),
    colorPart('badgeColor', 'Winner tag text', RS_TEAMS, (p) => p.primary),
    colorPart('markColor', 'Club badge letters', RS_TEAMS, (p) => p.ink),
    colorPart('nameColor', 'Team name', RS_TEAMS, (p) => p.ink),
    colorPart('statColor', 'Score', RS_TEAMS, (p) => p.ink),
    colorPart('subColor', 'Overs', RS_TEAMS, (p) => p.ink),
    textPart('rs3VsWord', 'Word between the teams', RS_TEAMS, () => 'VS'),
    colorPart('vsColor', 'Word between the teams colour', RS_TEAMS, (p) => p.accent),
    textPart('rs3PerfWord', 'Performers label words', 'Top performers', () => 'TOP BAT · TOP BOWL'),
    colorPart('rs3PerfHead', 'Performers label', 'Top performers', (p) => p.accent),
    colorPart('perfNameColor', 'Player names', 'Top performers', (p) => p.ink),
    colorPart('rs3PerfLine', 'Runs and wickets', 'Top performers', (p) => p.ink),
    colorPart('dividerColor', 'Line above the performers', 'Top performers', (p) => p.ink),
    ...rsResultPanel(),
    ...rsPotm(true),
    ...rsFooter(),
  ],
})

export function ResultStar({ palette: pal, width = 1080, height = 1080, result: r, sponsors, parts }) {
  const texture = usePostLook().texture !== false
  const S = roundScale(width, height)
  const b = sz(S.big)
  const p = r.potm
  const { winnerName, tied, line } = outcomeBits(r)
  const initials = (p.first[0] || '') + (p.last[0] || '')
  // The result bar sits just above the credit strip; the stat boxes sit above it.
  const barB = creditH(height) + grow(height, 18, 0.1)
  const band = pc(parts, 'bandBg', pal.accent)
  const starBg = pc(parts, 'rs4StarBg', pal.accent)
  const batBg = pc(parts, 'rs4BatBg', pal.accent)
  const bowlBg = pc(parts, 'rs4BowlBg', `${pal.ink}0c`)
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.04} gap={28} angle={-22} />
      {texture ? <div style={{ position: 'absolute', left: -30, bottom: share(height, 110), fontFamily: DISPLAY, fontSize: share(height, 360), lineHeight: 0.8, color: pal.ink, opacity: 0.05, letterSpacing: -8, userSelect: 'none', whiteSpace: 'nowrap' }}>{p.last}</div> : null}
      {topBar({ pal, width, height, parts, team: { logo: r.us.logo, mono: r.us.mono }, rule: false, left: (
        <>
          <Slab bg={band} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary)} size={26} style={{ padding: '8px 16px' }}>{pt(parts, 'title1', 'RESULT')}</Slab>
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={13} style={{ marginTop: 12, opacity: 0.72 }}>{headLine(r)}</Kicker>
        </>
      ) })}
      <div style={{ position: 'absolute', left: 56, right: 56, top: barGeo(width, height, false).h + 42, ...anchor(S.A, null, { bottom: barB + 148 + 190 }), display: 'flex', alignItems: 'center', gap: 44 }}>
        <div style={{ width: b(300), height: b(300), borderRadius: '50%', border: `4px solid ${pc(parts, 'rs4PhotoBorder', pal.accent)}`, background: pc(parts, 'photoBg', `${pal.accent}14`), display: 'grid', placeItems: 'center', fontFamily: DISPLAY, fontSize: 150, color: pc(parts, 'rs4InitialsColor', pal.ink), letterSpacing: 2, flexShrink: 0, overflow: 'hidden' }}>
          {p.photo
            ? <img src={p.photo} alt={`${p.first} ${p.last}`} style={{ width: '100%', height: '100%', objectFit: 'cover', objectPosition: 'top' }} />
            : (initials || '★')}
        </div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <Slab bg={starBg} fg={pc(parts, 'rs4StarColor', partPicked(parts, 'rs4StarBg') ? inkOn(starBg) : pal.primary)} size={17} style={{ padding: '6px 12px' }}>{pt(parts, 'rs4StarWord', '★ STAR OF THE DAY')}</Slab>
          <div style={{ fontFamily: DISPLAY, fontSize: 44, letterSpacing: 1, opacity: 0.7, lineHeight: 1, marginTop: 18, color: pc(parts, 'firstColor', undefined) }}>{(p.first || '').toUpperCase()}</div>
          <AutoFit max={b(116)} min={48} deps={[p.last]} style={{ fontFamily: DISPLAY, letterSpacing: -1, lineHeight: 0.86, color: pc(parts, 'nameColor', undefined) }}>{p.last}</AutoFit>
          <div style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 2, color: pc(parts, 'rs4RoleColor', pal.accent), marginTop: 8 }}>{p.role}</div>
        </div>
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, ...anchor(S.A, { top: 576 }, { bottom: barB + 148 }), display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        {[['BATTING', p.bat], ['BOWLING', p.bowl]].map(([lab, val], i) => (
          <div key={i} style={{ padding: '16px 22px', background: i === 0 ? batBg : bowlBg, border: `1.5px solid ${pc(parts, 'cardBorder', pal.accent)}`, color: i === 0 ? pc(parts, 'rs4BatColor', partPicked(parts, 'rs4BatBg') ? inkOn(batBg) : pal.primary) : pc(parts, 'rs4BowlColor', partPicked(parts, 'rs4BowlBg') ? inkOn(bowlBg) : pal.ink) }}>
            <div style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 2, opacity: 0.75 }}>{lab}</div>
            <div style={{ fontFamily: DISPLAY, fontSize: b(54), lineHeight: 0.95, letterSpacing: -0.5, marginTop: 4 }}>{val || '—'}</div>
          </div>
        ))}
      </div>
      <div style={{ position: 'absolute', left: 0, right: 0, bottom: barB, padding: '0 56px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14, padding: '14px 20px', background: pc(parts, 'resultBg', pal.secondary), borderLeft: `4px solid ${pc(parts, 'resultRule', pal.accent)}` }}>
          <span style={{ fontFamily: DISPLAY, fontSize: 24, letterSpacing: 0.5, whiteSpace: 'nowrap', flexShrink: 0, color: pc(parts, 'resultLineColor', undefined) }}>{tied ? (r.resultLabel || 'MATCH TIED') : line}</span>
          <span style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1, color: pc(parts, 'statColor', pal.ink), opacity: 0.7, marginLeft: 'auto', whiteSpace: 'nowrap', flexShrink: 0 }}>{r.us.mono} {r.us.score} · {r.them.mono} {r.them.score}</span>
        </div>
      </div>
      {creditStrip(pal, height, parts)}
      <Grain opacity={0.3} id="rst-g" />
    </Post>
  )
}
registerParts({
  RS4: [
    ...rsHeading(false),
    colorPart('photoBg', 'Photo backdrop', 'Player photo', null, { autoLabel: 'Soft tint' }),
    colorPart('rs4PhotoBorder', 'Photo ring', 'Player photo', (p) => p.accent),
    colorPart('rs4InitialsColor', 'Initials when there is no photo', 'Player photo', (p) => p.ink),
    textPart('rs4StarWord', 'Tag words', 'Player', () => '★ STAR OF THE DAY'),
    colorPart('rs4StarBg', 'Tag', 'Player', (p) => p.accent),
    colorPart('rs4StarColor', 'Tag text', 'Player', (p) => p.primary),
    colorPart('firstColor', 'First name', 'Player', (p) => p.ink),
    colorPart('nameColor', 'Surname', 'Player', (p) => p.ink),
    colorPart('rs4RoleColor', 'Role', 'Player', (p) => p.accent),
    colorPart('rs4BatBg', 'Batting box', 'Batting and bowling boxes', (p) => p.accent),
    colorPart('rs4BatColor', 'Batting box text', 'Batting and bowling boxes', (p) => p.primary),
    colorPart('rs4BowlBg', 'Bowling box', 'Batting and bowling boxes', null, { autoLabel: 'Soft tint' }),
    colorPart('rs4BowlColor', 'Bowling box text', 'Batting and bowling boxes', (p) => p.ink),
    colorPart('cardBorder', 'Box outline', 'Batting and bowling boxes', (p) => p.accent),
    colorPart('resultBg', 'Result bar', RS_RESULT, (p) => p.secondary),
    colorPart('resultRule', 'Line beside the bar', RS_RESULT, (p) => p.accent),
    colorPart('resultLineColor', 'Result line', RS_RESULT, (p) => p.ink),
    colorPart('statColor', 'Scores', RS_RESULT, (p) => p.ink),
    ...rsFooter(),
  ],
})

export function ResultInningsBars({ palette: pal, width = 1080, height = 1080, result: r, sponsors, parts }) {
  const S = roundScale(width, height)
  const b = sz(S.big)
  const { won, tied, line } = outcomeBits(r)
  const runs = (s) => parseInt(String(s).includes('/') ? String(s).split('/')[1] : s, 10) || 0
  const oversNum = (o) => { const [a, b] = String(o).split('.').map(Number); return (a || 0) + (b || 0) / 6 }
  const usR = runs(r.us.score), themR = runs(r.them.score)
  const maxR = Math.max(usR, themR, 1)
  const usRR = oversNum(r.us.overs) ? (usR / oversNum(r.us.overs)).toFixed(2) : '0.00'
  const themRR = oversNum(r.them.overs) ? (themR / oversNum(r.them.overs)).toFixed(2) : '0.00'
  // RS5 feedback: make the innings bars a far bigger part of the image — taller
  // track, larger score, and the run total set inside the filled portion.
  const nameF = b(40)
  const scoreF = b(64)
  const valF = b(56)
  // POTM bar just above the credit strip; the result panel above it; the bars above that.
  const potmB = creditH(height) + grow(height, 18, 0.1)
  const band = pc(parts, 'bandBg', pal.accent)
  const winC = pc(parts, 'winColor', pal.accent)
  const lossC = pc(parts, 'lossColor', pal.ink)
  const badge = pc(parts, 'badgeBg', pal.accent)
  const usBar = pc(parts, 'rs5UsBar', pal.accent)
  const Bar =({ t, val, rr, win, fill, fillInk }) => (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 16, minWidth: 0, flex: 1 }}>
          <Monogram text={t.mono} logo={t.logo} size={58} fg={pc(parts, 'markColor', pal.ink)} bg={`${pal.ink}14`} ring={win ? winC : `${lossC}40`} />
          <span style={{ fontFamily: DISPLAY, fontSize: nameF, letterSpacing: 0.5, flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>{t.name}</span>
          {win && <span style={{ fontFamily: DISPLAY, fontSize: 16, letterSpacing: 2, color: pc(parts, 'badgeColor', partPicked(parts, 'badgeBg') ? inkOn(badge) : pal.primary), background: badge, padding: '4px 11px', flexShrink: 0, whiteSpace: 'nowrap' }}>{pt(parts, 'winTagWord', 'WON')}</span>}
        </div>
        <span style={{ fontFamily: DISPLAY, fontSize: scoreF, letterSpacing: -1, lineHeight: 1, flexShrink: 0, whiteSpace: 'nowrap', marginLeft: 16, color: pc(parts, 'statColor', undefined) }}>{t.score}</span>
      </div>
      <div style={{ height: grow(height, 104, 0.14), background: `${pc(parts, 'rs5Track', pal.ink)}10`, position: 'relative', overflow: 'hidden' }}>
        <div style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: `${Math.max((val / maxR) * 100, 14)}%`, background: fill, display: 'flex', alignItems: 'center', justifyContent: 'flex-end' }}>
          <span style={{ fontFamily: DISPLAY, fontSize: valF, lineHeight: 1, letterSpacing: -1, color: fillInk, padding: '0 22px', whiteSpace: 'nowrap' }}>{val}</span>
        </div>
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontFamily: MONO, fontSize: 14, letterSpacing: 1, color: pc(parts, 'subColor', pal.ink), opacity: 0.7, marginTop: 10 }}>
        <span>{t.overs} OVERS</span><span>RUN RATE {rr}</span>
      </div>
    </div>
  )
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.03} gap={30} angle={0} />
      {topBar({ pal, width, height, parts, team: { logo: r.us.logo, mono: r.us.mono }, left: (
        <>
          <Slab bg={band} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary)} size={28} style={{ padding: '9px 17px' }}>{pt(parts, 'title1', 'RESULT')}</Slab>
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={13} style={{ marginTop: 12, opacity: 0.72 }}>{headLine(r, true)}</Kicker>
        </>
      ) })}
      <div style={{ position: 'absolute', left: 56, right: 56, top: barGeo(width, height).h + 30, ...anchor(S.A, null, { bottom: potmB + 248, justifyContent: 'center' }), display: 'flex', flexDirection: 'column', gap: 56 }}>
        <Bar t={r.us} val={usR} rr={usRR} win={won} fill={usBar} fillInk={pc(parts, 'rs5UsBarText', partPicked(parts, 'rs5UsBar') ? inkOn(usBar) : pal.primary)} />
        <Bar t={r.them} val={themR} rr={themRR} win={!won && !tied} fill={`${pc(parts, 'rs5ThemBar', pal.ink)}55`} fillInk={pc(parts, 'rs5ThemBarText', pal.ink)} />
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, ...anchor(S.A, { top: 720 }, { bottom: potmB + 148 }), padding: '16px 26px', background: pc(parts, 'resultBg', pal.secondary), borderLeft: `4px solid ${pc(parts, 'resultRule', pal.accent)}`, textAlign: 'center' }}>
        <Kicker color={pc(parts, 'resultLabelColor', pal.accent)} size={12} style={{ marginBottom: 6 }}>{pt(parts, 'resultLabel', `// MATCH RESULT`)}</Kicker>
        <div style={{ fontFamily: DISPLAY, fontSize: b(42), letterSpacing: 0, lineHeight: 1.02, color: pc(parts, 'resultLineColor', undefined) }}>{line}</div>
      </div>
      {(r.potm.first || r.potm.last) && (
        <div style={{ position: 'absolute', left: 0, right: 0, bottom: potmB, padding: '0 56px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16, padding: '14px 20px', background: pc(parts, 'potmBg', pal.secondary), borderLeft: `4px solid ${pc(parts, 'potmRule', pal.accent)}` }}>
            <span style={{ fontFamily: DISPLAY, fontSize: 16, letterSpacing: 2, color: pc(parts, 'potmLabelColor', pal.accent), whiteSpace: 'nowrap', flexShrink: 0 }}>{pt(parts, 'potmLabel', '★ POTM')}</span>
            <span style={{ fontFamily: DISPLAY, fontSize: 28, letterSpacing: 0.5, whiteSpace: 'nowrap', flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'potmNameColor', undefined) }}>{r.potm.first} {r.potm.last}</span>
            <span style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1, color: pc(parts, 'potmLineColor', pal.ink), opacity: 0.75, whiteSpace: 'nowrap', flexShrink: 0 }}>{r.potm.line}</span>
          </div>
        </div>
      )}
      {creditStrip(pal, height, parts)}
      <Grain opacity={0.3} id="rib-g" />
    </Post>
  )
}
registerParts({
  RS5: [
    ...rsHeading(true),
    colorPart('rs5UsBar', 'Our bar', 'Innings bars', (p) => p.accent),
    colorPart('rs5UsBarText', 'Our runs on the bar', 'Innings bars', (p) => p.primary),
    colorPart('rs5ThemBar', 'Their bar', 'Innings bars', (p) => p.ink),
    colorPart('rs5ThemBarText', 'Their runs on the bar', 'Innings bars', (p) => p.ink),
    colorPart('rs5Track', 'Empty part of the bar', 'Innings bars', (p) => p.ink),
    colorPart('winColor', 'Winning team badge ring', RS_TEAMS, (p) => p.accent),
    colorPart('lossColor', 'Losing or tied team badge ring', RS_TEAMS, (p) => p.ink),
    colorPart('markColor', 'Club badge letters', RS_TEAMS, (p) => p.ink),
    colorPart('nameColor', 'Team name', RS_TEAMS, (p) => p.ink),
    colorPart('statColor', 'Score', RS_TEAMS, (p) => p.ink),
    colorPart('subColor', 'Overs and run rate', RS_TEAMS, (p) => p.ink),
    textPart('winTagWord', 'Winner tag word', RS_TEAMS, () => 'WON'),
    colorPart('badgeBg', 'Winner tag', RS_TEAMS, (p) => p.accent),
    colorPart('badgeColor', 'Winner tag text', RS_TEAMS, (p) => p.primary),
    ...rsResultPanel(),
    ...rsPotm(false),
    ...rsFooter(),
  ],
})

export function ResultTicket({ palette: pal, width = 1080, height = 1080, result: r, sponsors, parts }) {
  const S = roundScale(width, height)
  const b = sz(S.big)
  const { won, tied, line } = outcomeBits(r)
  // `t` is the team in the row map below, so the two scaled sizes are resolved
  // before it shadows the helper.
  const tName = b(38)
  const tScore = b(62)
  // The ticket stops above the sponsor panel's row, which `ticketGeo` owns.
  const T = ticketGeo(width, height)
  const winC = pc(parts, 'winColor', pal.accent)
  const lossC = pc(parts, 'lossColor', pal.ink)
  const badge = pc(parts, 'badgeBg', pal.accent)
  const dash = pc(parts, 'rs6DashColor', pal.accent)
  const notch =(side) => ({ position: 'absolute', [side]: -17, top: '50%', transform: 'translateY(-50%)', width: 32, height: 32, borderRadius: '50%', background: pc(parts, 'rs6NotchColor', pal.primary) })
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.04} gap={26} angle={-20} />
      <div style={{ position: 'absolute', left: 80, right: 80, top: T.ticketTop, bottom: height - T.ticketBottom, background: pc(parts, 'cardBg', pal.secondary), border: `2px solid ${pc(parts, 'cardBorder', pal.accent)}`, display: 'flex', flexDirection: 'column' }}>
        <div style={{ padding: '24px 36px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: `2px dashed ${dash}66`, position: 'relative' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16, minWidth: 0 }}>
            <Shield logo={r.us.logo} monogram={r.us.mono} color={pc(parts, 'markColor', pal.ink)} size={88} />
            <div style={{ minWidth: 0 }}>
              <div style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 3, color: pc(parts, 'rs6TicketColor', pal.accent) }}>{pt(parts, 'rs6TicketWord', 'MATCH TICKET · RESULT')}</div>
              <div style={{ fontFamily: DISPLAY, fontSize: 30, letterSpacing: 1, lineHeight: 0.95, marginTop: 6, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'clubColor', undefined) }}>{r.us.name}</div>
              <div style={{ fontFamily: DISPLAY, fontSize: 20, letterSpacing: 1, opacity: 0.7, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'rs6GradeColor', undefined) }}>{r.grade || r.comp}</div>
            </div>
          </div>
          <div style={{ textAlign: 'right', fontFamily: MONO, fontSize: 12, letterSpacing: 1.5, color: pc(parts, 'roundColor', pal.ink), opacity: 0.72, lineHeight: 1.7, flexShrink: 0, marginLeft: 16 }}>{r.round}<br />{r.date}<br />{r.venue}</div>
          <div style={notch('left')} /><div style={notch('right')} />
        </div>
        <div style={{ flex: 1, padding: '28px 36px', display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: 16 }}>
          {[[r.us, won], [r.them, !won && !tied]].map(([t, win], i) => (
            <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 20 }}>
              <Monogram text={t.mono} logo={t.logo} size={62} fg={pc(parts, 'markColor', pal.ink)} bg={`${pal.ink}14`} ring={win ? winC : `${lossC}40`} />
              <span style={{ fontFamily: DISPLAY, fontSize: tName, letterSpacing: 0.5, flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', opacity: win ? 1 : 0.85, color: pc(parts, 'nameColor', undefined) }}>{t.name}</span>
              {win && <span style={{ fontFamily: DISPLAY, fontSize: 14, letterSpacing: 2, color: pc(parts, 'badgeColor', partPicked(parts, 'badgeBg') ? inkOn(badge) : pal.primary), background: badge, padding: '4px 10px', flexShrink: 0, whiteSpace: 'nowrap' }}>{pt(parts, 'winTagWord', 'WON')}</span>}
              <span style={{ fontFamily: DISPLAY, fontSize: tScore, letterSpacing: -1, lineHeight: 1, flexShrink: 0, whiteSpace: 'nowrap', color: pc(parts, 'statColor', undefined) }}>{t.score}</span>
            </div>
          ))}
          <div style={{ marginTop: 8, paddingTop: 18, borderTop: `1px solid ${pc(parts, 'dividerColor', pal.ink)}1a`, textAlign: 'center' }}>
            <div style={{ fontFamily: DISPLAY, fontSize: b(46), letterSpacing: 0, color: pc(parts, 'resultLineColor', undefined) }}>{line}</div>
            {(r.potm.first || r.potm.last) && <div style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1.5, color: pc(parts, 'rs6PotmColor', pal.ink), opacity: 0.75, marginTop: 8 }}>{pt(parts, 'potmLabel', '★ POTM') + ' · '}{r.potm.first} {r.potm.last} · {r.potm.line}</div>}
          </div>
        </div>
        <div style={{ padding: '16px 36px', borderTop: `2px dashed ${dash}66`, display: 'flex', justifyContent: 'space-between', alignItems: 'center', position: 'relative' }}>
          <div style={notch('left')} /><div style={notch('right')} />
          <div style={{ display: 'flex', gap: 3, alignItems: 'center', height: 40 }}>
            {Array.from({ length: 30 }).map((_, i) => (<div key={i} style={{ width: i % 4 === 0 ? 4 : 2, height: 30, background: pc(parts, 'rs6BarcodeColor', pal.ink), opacity: 0.8 }} />))}
          </div>
          <div style={{ fontFamily: DISPLAY, fontSize: 16, letterSpacing: 2, color: pc(parts, 'rs6AdmitColor', pal.ink), opacity: 0.85 }}>{pt(parts, 'rs6AdmitWord', 'BETTERCRICKET · ADMIT ONE')}</div>
        </div>
      </div>
      <Grain opacity={0.3} id="rtk-g" />
    </Post>
  )
}
registerParts({
  RS6: [
    colorPart('cardBg', 'Ticket', 'Ticket', (p) => p.secondary),
    colorPart('cardBorder', 'Ticket outline', 'Ticket', (p) => p.accent),
    colorPart('rs6DashColor', 'Tear-off lines', 'Ticket', (p) => p.accent),
    colorPart('rs6NotchColor', 'Notches in the edge', 'Ticket', (p) => p.primary),
    textPart('rs6TicketWord', 'Ticket label words', 'Ticket top', () => 'MATCH TICKET · RESULT'),
    colorPart('rs6TicketColor', 'Ticket label', 'Ticket top', (p) => p.accent),
    colorPart('clubColor', 'Club name', 'Ticket top', (p) => p.ink),
    colorPart('rs6GradeColor', 'Grade', 'Ticket top', (p) => p.ink),
    colorPart('roundColor', 'Round, date and ground', 'Ticket top', (p) => p.ink),
    colorPart('markColor', 'Club badge letters', RS_TEAMS, (p) => p.ink),
    colorPart('winColor', 'Winning team badge ring', RS_TEAMS, (p) => p.accent),
    colorPart('lossColor', 'Losing or tied team badge ring', RS_TEAMS, (p) => p.ink),
    colorPart('nameColor', 'Team name', RS_TEAMS, (p) => p.ink),
    colorPart('statColor', 'Score', RS_TEAMS, (p) => p.ink),
    textPart('winTagWord', 'Winner tag word', RS_TEAMS, () => 'WON'),
    colorPart('badgeBg', 'Winner tag', RS_TEAMS, (p) => p.accent),
    colorPart('badgeColor', 'Winner tag text', RS_TEAMS, (p) => p.primary),
    colorPart('dividerColor', 'Line above the result', RS_RESULT, (p) => p.ink),
    colorPart('resultLineColor', 'Result line', RS_RESULT, (p) => p.ink),
    textPart('potmLabel', 'Player of the match label', RS_POTM, () => '★ POTM'),
    colorPart('rs6PotmColor', 'Player of the match line', RS_POTM, (p) => p.ink),
    colorPart('rs6BarcodeColor', 'Barcode', 'Ticket foot', (p) => p.ink),
    textPart('rs6AdmitWord', 'Ticket foot words', 'Ticket foot', () => 'BETTERCRICKET · ADMIT ONE'),
    colorPart('rs6AdmitColor', 'Ticket foot text', 'Ticket foot', (p) => p.ink),
  ],
})

// ── Results roundup sponsor slot (RR1 to RR7) ────────────────────────────────
// The sponsor grid gets a bar of its own rather than a corner of a thin strip.
// The strip along the foot is as tall as the grid needs (a logo reads at about
// 90px, not the 50px it had), the body stops above it, and `slotRR` is the ONE
// function both the layout and SPONSOR_SLOTS call, so the room the layout keeps
// and the place the editor puts the grid cannot drift apart. `count` only sets
// how wide the white panel is: one logo gets a short panel, three get the bar.
// The layout reserves the widest (3). RR3 keeps its grid up under the title
// instead (`slotRR3`) and its footer is the credit mark alone.
const RR_PANEL_W = [0, 380, 600, 882]
const rrPadV = (height) => grow(height, 12, 0.02)
function slotRR(width = 1080, height = 1080, count = 3) {
  const slotH = grow(height, 96, 0.06)
  const room = width - 56 * 2 - FOOT_BUG_W - 22
  return {
    x: 56, y: height - rrPadV(height) - slotH,
    w: Math.min(room, RR_PANEL_W[Math.max(1, Math.min(3, count))]), h: slotH,
    pad: 8, gap: 20, panel: 'light',
  }
}
// How tall the footer strip is, and how much the body leaves clear above it.
function rrFoot(width, height) {
  const s = slotRR(width, height, 3)
  const strip = height - s.y + rrPadV(height) + 2
  return { strip, reserve: strip + grow(height, 16, 0.03) }
}
// The strip itself: the club's primary, the accent rule, the credit mark at the
// right. The left is the sponsor slot, left empty for the grid.
function rrFooter(pal, width, height, parts) {
  return (
    <div style={{
      position: 'absolute', left: 0, right: 0, bottom: 0, height: rrFoot(width, height).strip, boxSizing: 'border-box',
      padding: '0 56px', display: 'flex', alignItems: 'center', justifyContent: 'flex-end',
      background: pc(parts, 'footerBg', pal.primary), borderTop: `2px solid ${pc(parts, 'footerRule', pal.accent)}`,
    }}>
      <Bug ink={pal.ink} />
    </div>
  )
}

// RR3 (Weekend Wrap): the grid sits in a row of its own under the title, so the
// footer strip is the credit mark alone and gives its height back to the rows.
const RR3_PANEL_W = [0, 400, 620, 968]
function slotRR3(width = 1080, height = 1080, count = 3) {
  const big = roundScale(width, height).big
  // Kicker, then two lines of the title at 0.85 line height (see ResultsRecord).
  const titleBottom = 48 + 21 + 6 + 2 * Math.round(Math.round(110 * big) * 0.85)
  return {
    x: 56, y: titleBottom + 20, w: Math.min(width - 112, RR3_PANEL_W[Math.max(1, Math.min(3, count))]),
    h: grow(height, 100, 0.05), pad: 8, gap: 20, panel: 'light',
  }
}
function rr3Strip(height) {
  const strip = 40 + 2 * grow(height, 14, 0.02) + 2
  return { strip, reserve: strip + grow(height, 16, 0.03) }
}

// ═══════════════════════════════ RESULTS ROUNDUP ════════════════════════════

// What the club can set on RR1 to RR7 (Brand, "This layout's elements"). One family: a key means the same
// thing on every layout here, so a title word or a win colour carries from one layout to the next.
//   gradeColor  the grade name        statColor  our score, or the score line
//   nameColor   the opposition        subColor   the small margin line
//   defColor    the word DEF / LOST TO on a win (a loss draws it in the loss colour)
const RR_HEAD = 'Heading', RR_REC = 'Round record', RR_ROWS = 'Result rows', RR_WL = 'Wins and losses', RR_FOOT = 'Footer'
const RRP = {
  title1: textPart('title1', 'Title word', RR_HEAD, () => 'RESULTS'),
  title1Slab: colorPart('title1Color', 'Title word colour', RR_HEAD, (p) => p.primary),
  title1Ink: colorPart('title1Color', 'Title word colour', RR_HEAD, (p) => p.ink),
  bandBg: colorPart('bandBg', 'Title label background', RR_HEAD, (p) => p.accent),
  roundInk: colorPart('roundColor', 'Round and date line', RR_HEAD, (p) => p.ink),
  roundAccent: colorPart('roundColor', 'Round and date line', RR_HEAD, (p) => p.accent),
  club: colorPart('clubColor', 'Club name', RR_HEAD, (p) => p.ink),
  headerBg: colorPart('headerBg', 'Header bar', RR_HEAD, null, { autoLabel: 'None' }),
  headerRule: colorPart('headerRule', 'Header line', RR_HEAD, (p) => p.accent),
  win: colorPart('winColor', 'Win colour', RR_WL, () => WIN),
  loss: colorPart('lossColor', 'Loss colour', RR_WL, () => LOSS),
  badge: colorPart('badgeColor', 'Text on the win and loss tags', RR_WL, (p) => p.primary),
  recLabel: textPart('recordLabel', 'Round record label', RR_REC, () => 'ROUND RECORD'),
  recLabelColor: colorPart('recordLabelColor', 'Round record label colour', RR_REC, (p) => p.ink),
  grade: colorPart('gradeColor', 'Grade', RR_ROWS, (p) => p.ink),
  stat: colorPart('statColor', 'Our score', RR_ROWS, (p) => p.ink),
  name: colorPart('nameColor', 'Opposition', RR_ROWS, (p) => p.ink),
  sub: colorPart('subColor', 'Margin', RR_ROWS, (p) => p.ink),
  divider: colorPart('dividerColor', 'Row dividers', RR_ROWS, (p) => p.ink),
  defColor: colorPart('defColor', 'Beat word on a win', RR_ROWS, (p) => p.ink),
  oppScore: colorPart('oppScoreColor', 'Opposition score', RR_ROWS, (p) => p.ink),
  vs: colorPart('vsColor', 'The v between scores', RR_ROWS, (p) => p.accent),
  crestBg: colorPart('crestBg', 'Team badge backdrop', RR_ROWS, null, { autoLabel: 'Soft tint' }),
  crestColor: colorPart('crestColor', 'Team badge letters', RR_ROWS, (p) => p.ink),
  footerBg: colorPart('footerBg', 'Footer bar', RR_FOOT, (p) => p.primary),
  footerRule: colorPart('footerRule', 'Footer line', RR_FOOT, (p) => p.accent),
}
// A faint line or fill: the layout's own ink at its own alpha, or the club's pick as picked.
const rrFaint = (parts, key, base, alpha) => (partPicked(parts, key) ? pc(parts, key, base) : `${base}${alpha}`)
// Text on a win or loss fill: the layout's own colour, unless the club picked that fill, then whichever reads on it.
const rrOnFill = (parts, key, fill, own) => pc(parts, 'badgeColor', partPicked(parts, key) ? inkOn(fill) : own)

export function ResultsList({ palette: pal, width = 1080, height = 1080, meta = {}, results = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const rows = results
  const rec = record(rows)
  const neutral = isNeutral(rows)
  const win = pc(parts, 'winColor', WIN)
  const loss = pc(parts, 'lossColor', LOSS)
  const band = pc(parts, 'bandBg', pal.accent)
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.03} gap={28} angle={0} />
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, padding: '44px 56px 28px', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', borderBottom: `3px solid ${pc(parts, 'headerRule', pal.accent)}`, background: pc(parts, 'headerBg', undefined) }}>
        <div>
          <Slab bg={band} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary)} size={30} style={{ padding: '9px 18px' }}>{pt(parts, 'title1', 'RESULTS')}</Slab>
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={14} style={{ marginTop: 14, opacity: 0.72 }}>{`// ${kickParts(meta)}`}</Kicker>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
          <div style={{ textAlign: 'right' }}>
            <div style={{ fontFamily: DISPLAY, fontSize: 30, letterSpacing: 0.5, lineHeight: 0.95, maxWidth: 320, color: pc(parts, 'clubColor', undefined) }}>{club.full || club.name}</div>
            <div style={{ fontFamily: DISPLAY, fontSize: 36, letterSpacing: 0.5, lineHeight: 1, whiteSpace: 'nowrap', marginTop: 4 }}>{neutral ? compOf(meta) : <><span style={{ color: win }}>{rec.w}W</span> · <span style={{ color: loss }}>{rec.l}L</span></>}</div>
            <div style={{ fontFamily: MONO, fontSize: 11, letterSpacing: 2, color: pc(parts, 'recordLabelColor', pal.ink), opacity: 0.6, marginTop: 4 }}>{neutral ? 'ALL RESULTS' : pt(parts, 'recordLabel', 'ROUND RECORD')}</div>
          </div>
          <Shield logo={club.logo} monogram={club.mono} color={pal.ink} size={110} />
        </div>
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: S.head(200), bottom: rrFoot(width, height).reserve, display: 'flex', flexDirection: 'column' }}>
        {(() => {
          // Scale type down as the grade count climbs so a full Saturday (9–10
          // grades, some with long two-line names) never clips off the bottom.
          const n = rows.length || 1
          const gradeF = t(n >= 9 ? 19 : n >= 7 ? 22 : n >= 5 ? 25 : 28)
          const scoreF = t(n >= 9 ? 23 : n >= 7 ? 26 : 30)
          const oppF = t(n >= 9 ? 17 : n >= 7 ? 19 : 22)
          const badgeF = t(n >= 9 ? 16 : 20)
          const bar = t(n >= 9 ? 38 : 52)
          const bodyH = height - S.head(200) - rrFoot(width, height).reserve
          const nOpts = {
            crest: rowCrest(bodyH, n, 0.5, 40, 96), nameF: oppF + 2, scoreF, ink: pal.ink,
            win: pc(parts, 'winColor', pal.accent), onWin: rrOnFill(parts, 'winColor', pc(parts, 'winColor', pal.accent), pal.primary),
            nameColor: pc(parts, 'nameColor', undefined), scoreColor: pc(parts, 'statColor', pal.ink),
          }
          return rows.map((r, i) => {
            const w = r.outcome === 'W'
            const lv = isLive(r)
            const c = lv ? LIVE : w ? win : loss
            if (r.neutral) {
              return (
                <div key={i} style={{ flex: 1, minHeight: 0, overflow: 'hidden', display: 'grid', gridTemplateColumns: '6px minmax(0,1fr) 30px minmax(0,1fr) 170px', alignItems: 'center', gap: 14, borderBottom: i < rows.length - 1 ? `1px solid ${rrFaint(parts, 'dividerColor', pal.ink, '1a')}` : 'none' }}>
                  <div style={{ width: 6, height: bar, background: lv ? LIVE : pal.accent }} />
                  {neutralSide(r, 'home', nOpts)}
                  <span style={{ fontFamily: DISPLAY, fontSize: badgeF, color: pc(parts, 'vsColor', pal.accent), textAlign: 'center' }}>V</span>
                  {neutralSide(r, 'away', nOpts)}
                  <span style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1, color: lv ? LIVE : pc(parts, 'subColor', pal.ink), opacity: lv ? 1 : 0.75, textAlign: 'right', lineHeight: 1.35 }}>{neutralNote(r)}</span>
                </div>
              )
            }
            return (
              <div key={i} style={{ flex: 1, minHeight: 0, overflow: 'hidden', display: 'grid', gridTemplateColumns: '6px 172px minmax(0,1fr) 210px', alignItems: 'center', gap: 14, borderBottom: i < rows.length - 1 ? `1px solid ${rrFaint(parts, 'dividerColor', pal.ink, '1a')}` : 'none' }}>
                <div style={{ width: 6, height: bar, background: c }} />
                <WordFit max={gradeF} style={{ fontFamily: DISPLAY, letterSpacing: 0.5, lineHeight: 0.95, color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</WordFit>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
                  <span style={{ fontFamily: DISPLAY, fontSize: scoreF, letterSpacing: -0.5, color: pc(parts, 'statColor', pal.ink), opacity: w ? 1 : 0.85, flexShrink: 0, whiteSpace: 'nowrap' }}>{r.us}</span>
                  <span style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 1.5, color: c, fontWeight: 700, flexShrink: 0, whiteSpace: 'nowrap' }}>{lv ? 'V' : w ? 'DEF' : 'DEF BY'}</span>
                  <span style={{ fontFamily: DISPLAY, fontSize: oppF, letterSpacing: 0.5, lineHeight: 1, flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', opacity: 0.85, color: pc(parts, 'nameColor', undefined) }}>{r.opp} {r.them}</span><RowForm past={r.past} size={18} />
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, justifyContent: 'flex-end' }}>
                  <span style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 1, color: pc(parts, 'subColor', pal.ink), opacity: 0.6, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{compactMargin(r.margin)}</span>
                  <span style={{ fontFamily: DISPLAY, fontSize: badgeF, letterSpacing: 1, color: rrOnFill(parts, lv ? 'liveColor' : w ? 'winColor' : 'lossColor', c, pal.primary), background: c, padding: '5px 12px', minWidth: 64, textAlign: 'center', flexShrink: 0, whiteSpace: 'nowrap' }}>{lv ? 'LIVE' : w ? 'WON' : 'LOST'}</span>
                </div>
              </div>
            )
          })
        })()}
      </div>
      {rrFooter(pal, width, height, parts)}
      <Grain opacity={0.3} id="rl-g" />
    </Post>
  )
}

registerParts({
  RR1: [
    RRP.title1, RRP.title1Slab, RRP.bandBg, RRP.roundInk, RRP.club, RRP.headerBg, RRP.headerRule,
    RRP.win, RRP.loss, RRP.recLabel, RRP.recLabelColor,
    RRP.grade, RRP.stat, RRP.name, RRP.sub, RRP.divider, RRP.badge,
    RRP.footerBg, RRP.footerRule,
  ],
})

// Weekend Wrap, plus each grade's top 2 run scorers & top 2 wicket takers for
// our club (r.topBat / r.topBowl, up to 2 {name, line} entries each, from the
// match scorecard) or, with perfSide 'them', for the opposition (r.oppTopBat /
// r.oppTopBowl). A grade with no performer data yet (manually-added row, or a
// pull from before the opposition's lists existed) just renders its header line.
export function perfKeys(side) {
  return side === 'them' ? { bat: 'oppTopBat', bowl: 'oppTopBowl' } : { bat: 'topBat', bowl: 'topBowl' }
}
export function ResultsListLeaders({ palette: pal, width = 1080, height = 1080, meta = {}, results = [], club = {}, sponsors, perfSide = 'us', parts }) {
  const rows = results
  const neutral = isNeutral(rows)
  // A workspace row leads with the match's best from BOTH sides (leadBat /
  // leadBowl, each tagged with its side); "Players shown" is a club's choice.
  const keys = neutral ? { bat: 'leadBat', bowl: 'leadBowl' } : perfKeys(perfSide)
  const who = !neutral && perfSide === 'them' ? 'OPPOSITION ' : ''
  const S = roundScale(width, height)
  const t = sz(S.row)
  const rec = record(rows)
  const win = pc(parts, 'winColor', WIN)
  const loss = pc(parts, 'lossColor', LOSS)
  const band = pc(parts, 'bandBg', pal.accent)
  const n = rows.length || 1
  const gradeF = t(n >= 8 ? 20 : n >= 6 ? 24 : n >= 4 ? 28 : 32)
  const scoreF = t(n >= 8 ? 23 : n >= 6 ? 27 : n >= 4 ? 32 : 36)
  const oppF = t(n >= 8 ? 15 : n >= 6 ? 18 : n >= 4 ? 21 : 23)
  const badgeF = t(n >= 8 ? 13 : n >= 6 ? 15 : 18)
  const nameF = t(n >= 8 ? 16 : n >= 6 ? 18 : 20)
  const lineF = t(n >= 8 ? 15 : n >= 6 ? 17 : 19)
  const bar = t(n >= 8 ? 36 : n >= 6 ? 46 : 60)
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.03} gap={28} angle={0} />
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, padding: '40px 56px 24px', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', borderBottom: `3px solid ${pc(parts, 'headerRule', pal.accent)}`, background: pc(parts, 'headerBg', undefined) }}>
        <div>
          <Slab bg={band} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary)} size={28} style={{ padding: '8px 16px' }}>{pt(parts, 'title1', 'RESULTS')}</Slab>
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={13} style={{ marginTop: 12, opacity: 0.72 }}>{`// ${kickParts(meta)}`}</Kicker>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <div style={{ textAlign: 'right' }}>
            <div style={{ fontFamily: DISPLAY, fontSize: 26, letterSpacing: 0.5, lineHeight: 0.95, maxWidth: 280, color: pc(parts, 'clubColor', undefined) }}>{club.full || club.name}</div>
            <div style={{ fontFamily: DISPLAY, fontSize: 32, letterSpacing: 0.5, lineHeight: 1, whiteSpace: 'nowrap', marginTop: 3 }}>{neutral ? compOf(meta) : <><span style={{ color: win }}>{rec.w}W</span> · <span style={{ color: loss }}>{rec.l}L</span></>}</div>
            <div style={{ fontFamily: MONO, fontSize: 10, letterSpacing: 2, color: pc(parts, 'recordLabelColor', pal.ink), opacity: 0.6, marginTop: 3 }}>{neutral ? 'ALL RESULTS' : pt(parts, 'recordLabel', 'ROUND RECORD')}</div>
          </div>
          <Shield logo={club.logo} monogram={club.mono} color={pal.ink} size={96} />
        </div>
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: S.head(180), bottom: rrFoot(width, height).reserve, display: 'flex', flexDirection: 'column' }}>
        <div style={{ display: 'grid', gridTemplateColumns: neutral ? '6px 1fr 1fr' : '150px 1fr 1fr', gap: 12, marginBottom: 8 }}>
          <div />
          <Kicker color={pc(parts, 'rr7HeadingColor', pal.ink)} size={12} style={{ opacity: 0.55 }}>{who}{pt(parts, 'rr7BatHeading', 'TOP RUN SCORERS')}</Kicker>
          <Kicker color={pc(parts, 'rr7HeadingColor', pal.ink)} size={12} style={{ opacity: 0.55 }}>{who}{pt(parts, 'rr7BowlHeading', 'TOP WICKET TAKERS')}</Kicker>
        </div>
        {rows.map((r, i) => {
          const w = r.outcome === 'W'
          const lv = isLive(r)
          const c = lv ? LIVE : w ? win : loss
          const bats = (r[keys.bat] || []).filter((p) => p && (p.name || p.line))
          const bowls = (r[keys.bowl] || []).filter((p) => p && (p.name || p.line))
          // A leader's own side, as a small crest beside their name (workspace rows only).
          const tagOf = (p) => (r.neutral && p.team
            ? <Crest logo={p.team === 'home' ? r.homeLogo : r.oppLogo} mono={p.team === 'home' ? r.homeMono : r.oppMono} size={Math.round(nameF * 1.25)} fg={pal.ink} bg={`${pal.ink}14`} ring={`${pal.ink}33`} />
            : null)
          const bodyH = height - S.head(180) - rrFoot(width, height).reserve
          const nOpts = {
            crest: rowCrest(bodyH, n, 0.34, 36, 76), nameF: oppF + 2, scoreF: Math.round(scoreF * 0.85), ink: pal.ink,
            win: pc(parts, 'winColor', pal.accent), onWin: rrOnFill(parts, 'winColor', pc(parts, 'winColor', pal.accent), pal.primary),
            nameColor: pc(parts, 'nameColor', undefined), scoreColor: pc(parts, 'statColor', pal.ink),
          }
          return (
            <div key={i} style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: 6, borderBottom: i < rows.length - 1 ? `1px solid ${rrFaint(parts, 'dividerColor', pal.ink, '1a')}` : 'none' }}>
              {r.neutral ? (
                <div style={{ display: 'grid', gridTemplateColumns: '6px minmax(0,1fr) 28px minmax(0,1fr) 170px', alignItems: 'center', gap: 12 }}>
                  <div style={{ width: 6, height: bar, background: lv ? LIVE : pal.accent }} />
                  {neutralSide(r, 'home', nOpts)}
                  <span style={{ fontFamily: DISPLAY, fontSize: badgeF + 2, color: pc(parts, 'vsColor', pal.accent), textAlign: 'center' }}>V</span>
                  {neutralSide(r, 'away', nOpts)}
                  <span style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1, color: lv ? LIVE : pc(parts, 'subColor', pal.ink), opacity: lv ? 1 : 0.75, textAlign: 'right', lineHeight: 1.35 }}>{neutralNote(r)}</span>
                </div>
              ) : (
              <div style={{ display: 'grid', gridTemplateColumns: '6px 150px minmax(0,1fr) 190px', alignItems: 'center', gap: 12 }}>
                <div style={{ width: 6, height: bar, background: c }} />
                <WordFit max={gradeF} style={{ fontFamily: DISPLAY, letterSpacing: 0.5, lineHeight: 0.95, color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</WordFit>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                  <span style={{ fontFamily: DISPLAY, fontSize: scoreF, letterSpacing: -0.5, color: pc(parts, 'statColor', pal.ink), opacity: w ? 1 : 0.85, flexShrink: 0, whiteSpace: 'nowrap' }}>{r.us}</span>
                  <span style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1.2, color: c, fontWeight: 700, flexShrink: 0, whiteSpace: 'nowrap' }}>{lv ? 'V' : w ? 'DEF' : 'DEF BY'}</span>
                  <span style={{ fontFamily: DISPLAY, fontSize: oppF, letterSpacing: 0.5, lineHeight: 1, flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', opacity: 0.85, color: pc(parts, 'nameColor', undefined) }}>{r.opp} {r.them}</span><RowForm past={r.past} size={18} />
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, justifyContent: 'flex-end' }}>
                  <span style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1, color: pc(parts, 'subColor', pal.ink), opacity: 0.6, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{compactMargin(r.margin)}</span>
                  <span style={{ fontFamily: DISPLAY, fontSize: badgeF, letterSpacing: 1, color: rrOnFill(parts, lv ? 'liveColor' : w ? 'winColor' : 'lossColor', c, pal.primary), background: c, padding: '5px 12px', minWidth: 60, textAlign: 'center', flexShrink: 0, whiteSpace: 'nowrap' }}>{lv ? 'LIVE' : w ? 'WON' : 'LOST'}</span>
                </div>
              </div>
              )}
              {(bats.length > 0 || bowls.length > 0) && (
                <div style={{ display: 'grid', gridTemplateColumns: r.neutral ? '6px 1fr 1fr' : '150px 1fr 1fr', gap: 12, paddingLeft: 0 }}>
                  <div />
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                    {bats.map((p, k) => (
                      <div key={k} style={{ display: 'flex', alignItems: r.neutral ? 'center' : 'baseline', gap: 6, minWidth: 0 }}>
                        {tagOf(p) || <span style={{ fontFamily: MONO, fontSize: lineF - 1, color: pc(parts, 'rr7BulletColor', pal.accent), flexShrink: 0, whiteSpace: 'nowrap' }}>▸</span>}
                        <span style={{ fontFamily: DISPLAY, fontSize: nameF, letterSpacing: 0.3, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'rr7PlayerColor', undefined) }}>{p.name}</span>
                        <span style={{ fontFamily: MONO, fontSize: lineF, color: pc(parts, 'rr7LineColor', pal.ink), opacity: 0.7, flexShrink: 0, whiteSpace: 'nowrap' }}>{p.line}</span>
                      </div>
                    ))}
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                    {bowls.map((p, k) => (
                      <div key={k} style={{ display: 'flex', alignItems: r.neutral ? 'center' : 'baseline', gap: 6, minWidth: 0 }}>
                        {tagOf(p) || <span style={{ fontFamily: MONO, fontSize: lineF - 1, color: pc(parts, 'rr7BulletColor', pal.accent), flexShrink: 0, whiteSpace: 'nowrap' }}>▸</span>}
                        <span style={{ fontFamily: DISPLAY, fontSize: nameF, letterSpacing: 0.3, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'rr7PlayerColor', undefined) }}>{p.name}</span>
                        <span style={{ fontFamily: MONO, fontSize: lineF, color: pc(parts, 'rr7LineColor', pal.ink), opacity: 0.7, flexShrink: 0, whiteSpace: 'nowrap' }}>{p.line}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )
        })}
      </div>
      {rrFooter(pal, width, height, parts)}
      <Grain opacity={0.3} id="rll-g" />
    </Post>
  )
}

registerParts({
  RR7: [
    RRP.title1, RRP.title1Slab, RRP.bandBg, RRP.roundInk, RRP.club, RRP.headerBg, RRP.headerRule,
    RRP.win, RRP.loss, RRP.recLabel, RRP.recLabelColor,
    RRP.grade, RRP.stat, RRP.name, RRP.sub, RRP.divider, RRP.badge,
    textPart('rr7BatHeading', 'Left column heading', 'Top performers', () => 'TOP RUN SCORERS'),
    textPart('rr7BowlHeading', 'Right column heading', 'Top performers', () => 'TOP WICKET TAKERS'),
    colorPart('rr7HeadingColor', 'Column headings colour', 'Top performers', (p) => p.ink),
    colorPart('rr7BulletColor', 'Arrow beside a player', 'Top performers', (p) => p.accent),
    colorPart('rr7PlayerColor', 'Player names', 'Top performers', (p) => p.ink),
    colorPart('rr7LineColor', 'Runs and wickets', 'Top performers', (p) => p.ink),
    RRP.footerBg, RRP.footerRule,
  ],
})

export function ResultsScoreboard({ palette: pal, width = 1080, height = 1080, meta = {}, results = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const b = sz(S.big)
  const rows = results
  const rec = record(rows)
  const neutral = isNeutral(rows)
  const win = pc(parts, 'winColor', WIN)
  const loss = pc(parts, 'lossColor', LOSS)
  const texture = usePostLook().texture !== false
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={12} />
      <Stripes color={pal.accent} opacity={0.03} gap={30} angle={-18} />
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, padding: '44px 56px 26px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', background: pc(parts, 'headerBg', undefined) }}>
        <div>
          <div style={{ fontFamily: DISPLAY, fontSize: b(76), letterSpacing: -1, lineHeight: 0.9, color: pc(parts, 'title1Color', undefined) }}>{pt(parts, 'title1', 'RESULTS')}</div>
          <Kicker color={pc(parts, 'roundColor', pal.accent)} size={15} style={{ marginTop: 8 }}>{`// ${kickParts(meta)}`}</Kicker>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <div style={{ textAlign: 'right' }}>
            <div style={{ fontFamily: DISPLAY, fontSize: 30, letterSpacing: 0.5, lineHeight: 0.95, maxWidth: 300, color: pc(parts, 'clubColor', undefined) }}>{club.full || club.name}</div>
            <div style={{ fontFamily: DISPLAY, fontSize: 28, marginTop: 4 }}>{neutral ? compOf(meta) : <><span style={{ color: win }}>{rec.w}W</span> · <span style={{ color: loss }}>{rec.l}L</span></>}</div>
          </div>
          <Shield logo={club.logo} monogram={club.mono} color={pal.ink} size={100} />
        </div>
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: S.head(188), bottom: rrFoot(width, height).reserve, display: 'grid', gridTemplateColumns: '1fr 1fr', gridTemplateRows: `repeat(${Math.max(3, Math.ceil(rows.length / 2))}, 1fr)`, gap: 24 }}>
        {rows.map((r, i) => {
          const w = r.outcome === 'W'
          const lv = isLive(r)
          const c = lv ? LIVE : r.neutral ? pal.accent : w ? win : loss
          return (
            <div key={i} style={{ position: 'relative', background: pc(parts, 'cardBg', pal.secondary), border: `1px solid ${rrFaint(parts, 'cardBorder', pal.ink, '22')}`, borderTop: `3px solid ${c}`, borderRadius: 4, padding: '18px 24px', display: 'flex', flexDirection: 'column', justifyContent: 'space-between', overflow: 'hidden' }}>
              {texture ? <div style={{ position: 'absolute', right: 14, bottom: 8, fontFamily: DISPLAY, fontSize: 120, lineHeight: 1, color: c, opacity: 0.09, letterSpacing: -6, userSelect: 'none' }}>{lv || r.neutral ? '' : w ? 'W' : 'L'}</div> : null}
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10, position: 'relative' }}>
                <div style={{ fontFamily: DISPLAY, fontSize: t(26), letterSpacing: 0.5, lineHeight: 0.95, minWidth: 0, overflow: 'hidden', paddingRight: 2, color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</div>
                <span style={{ fontFamily: DISPLAY, fontSize: 16, letterSpacing: 1.5, padding: '4px 11px', background: c, color: rrOnFill(parts, lv ? 'liveColor' : w ? 'winColor' : 'lossColor', c, pal.primary), flexShrink: 0, whiteSpace: 'nowrap' }}>{lv ? 'LIVE' : r.neutral ? neutralTag(r) : w ? 'WON' : 'LOST'}</span>
              </div>
              <div style={{ position: 'relative' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                  {r.neutral
                    ? <Crest logo={r.homeLogo} mono={r.homeMono} size={64} fg={pc(parts, 'crestColor', pal.ink)} bg={pc(parts, 'crestBg', `${pal.ink}14`)} ring={pc(parts, 'crestRing', `${pal.ink}33`)} />
                    : <Monogram text={firstSide(r, club).mono} logo={firstSide(r, club).logo} size={40} fg={pc(parts, 'crestColor', pal.ink)} bg={pc(parts, 'crestBg', `${pal.ink}14`)} ring={pc(parts, 'crestRing', `${pal.ink}33`)} />}
                  <span style={{ fontFamily: DISPLAY, fontSize: t(32), letterSpacing: -0.5, color: pc(parts, 'statColor', undefined) }}>{r.us}</span>
                  <span style={{ fontFamily: DISPLAY, fontSize: t(18), color: pc(parts, 'vsColor', pal.accent), opacity: 0.8 }}>v</span>
                  <span style={{ fontFamily: DISPLAY, fontSize: t(32), letterSpacing: -0.5, opacity: 0.85, color: pc(parts, 'oppScoreColor', undefined) }}>{r.them}</span>
                  {r.neutral
                    ? <Crest logo={r.oppLogo} mono={r.oppMono} size={64} fg={pc(parts, 'crestColor', pal.ink)} bg={pc(parts, 'crestBg', `${pal.ink}14`)} ring={pc(parts, 'crestRing', `${pal.ink}33`)} />
                    : <Monogram text={r.oppMono} logo={r.oppLogo} size={40} fg={pc(parts, 'crestColor', pal.ink)} bg={pc(parts, 'crestBg', `${pal.ink}14`)} ring={pc(parts, 'crestRing', `${pal.ink}33`)} />}
                </div>
                <div style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 1.2, color: pc(parts, 'subColor', pal.ink), opacity: 0.65, marginTop: 10 }}>{r.opp} · {r.margin}<RowForm past={r.past} size={14} /></div>
              </div>
            </div>
          )
        })}
      </div>
      {rrFooter(pal, width, height, parts)}
      <Grain opacity={0.3} id="rsb-g" />
    </Post>
  )
}

registerParts({
  RR2: [
    RRP.title1, RRP.title1Ink, RRP.roundAccent, RRP.club, RRP.headerBg,
    RRP.win, RRP.loss, RRP.badge,
    colorPart('cardBg', 'Card background', RR_ROWS, (p) => p.secondary),
    colorPart('cardBorder', 'Card outline', RR_ROWS, (p) => p.ink),
    RRP.grade, RRP.stat, RRP.oppScore, RRP.vs, colorPart('subColor', 'Opposition and margin line', RR_ROWS, (p) => p.ink),
    RRP.crestBg, RRP.crestColor, colorPart('crestRing', 'Team badge outline', RR_ROWS, null, { autoLabel: 'Soft outline' }),
    RRP.footerBg, RRP.footerRule,
  ],
})

export function ResultsRecord({ palette: pal, width = 1080, height = 1080, meta = {}, results = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const b = sz(S.big)
  const rows = results
  const rec = record(rows)
  const neutral = isNeutral(rows)
  const slot = slotRR3(width, height, 3)
  const rr3Foot = rr3Strip(height)
  const win = pc(parts, 'winColor', WIN)
  const loss = pc(parts, 'lossColor', LOSS)
  const texture = usePostLook().texture !== false
  const band = pc(parts, 'bandBg', pal.accent)
  const onBand = partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary
  const title1 = pt(parts, 'title1', 'WEEKEND')
  const title2 = pt(parts, 'title2', 'WRAP')
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.07} size={10} />
      <Stripes color={pal.accent} opacity={0.04} gap={26} angle={-20} />
      {texture && !neutral ? <div style={{ position: 'absolute', right: -50, top: slot.y + slot.h + 8, fontFamily: DISPLAY, fontSize: share(height, 620), lineHeight: 0.74, color: pal.ink, opacity: 0.05, letterSpacing: -18, userSelect: 'none' }}>{rec.w}–{rec.l}</div> : null}
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, padding: '48px 56px 30px', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', background: pc(parts, 'headerBg', undefined) }}>
        <div>
          <Kicker color={pc(parts, 'roundColor', pal.accent)} size={15}>{`// ${kickParts(meta)}`}</Kicker>
          <div style={{ fontFamily: DISPLAY, fontSize: b(110), letterSpacing: -2, lineHeight: 0.85, marginTop: 6 }}>{partPicked(parts, 'title1Color') ? <span style={{ color: pc(parts, 'title1Color', undefined) }}>{title1}</span> : title1}<br />{partPicked(parts, 'title2Color') ? <span style={{ color: pc(parts, 'title2Color', undefined) }}>{title2}</span> : title2}</div>
        </div>
        {/* The club is a crest here: its name is already in the record strip, and the room it took goes to the sponsor slot below the title. */}
        <Shield logo={club.logo} monogram={club.mono} color={pal.ink} size={124} />
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: slot.y + slot.h + 16, bottom: rr3Foot.reserve, display: 'flex', flexDirection: 'column', gap: 26 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 26, padding: '20px 28px', background: band, flexShrink: 0 }}>
          <div style={{ fontFamily: DISPLAY, fontSize: pick(S.A, { square: 58, portrait: 62, story: 64 }), letterSpacing: -1, lineHeight: 1, color: pc(parts, 'rr3WinsColor', onBand), whiteSpace: 'nowrap', flexShrink: 0 }}>{neutral ? `${rows.length} ${rows.length === 1 ? 'RESULT' : 'RESULTS'}` : `${rec.w} ${pt(parts, 'rr3WinsWord', 'WINS')}`}</div>
          {neutral ? null : <div style={{ width: 3, height: 52, background: pc(parts, 'rr3BandRule', onBand), opacity: 0.4, flexShrink: 0 }} />}
          {neutral ? null : <div style={{ fontFamily: DISPLAY, fontSize: pick(S.A, { square: 58, portrait: 62, story: 64 }), letterSpacing: -1, lineHeight: 1, color: pc(parts, 'rr3LossesColor', onBand), opacity: 0.6, whiteSpace: 'nowrap', flexShrink: 0 }}>{rec.l}{` ${pt(parts, 'rr3LossesWord', 'LOSSES')}`}</div>}
          <div style={{ marginLeft: 'auto', fontFamily: MONO, fontSize: 12, letterSpacing: 2, color: pc(parts, 'rr3NoteColor', onBand), textAlign: 'right', lineHeight: 1.5, flexShrink: 0 }}>{neutral ? compOf(meta) || club.full : club.full}<br />{meta.season}</div>
        </div>
        <div style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
          {rows.map((r, i) => {
            const w = r.outcome === 'W'
            const lv = isLive(r)
            const c = lv ? LIVE : r.neutral ? pal.accent : w ? win : loss
            return (
              <div key={i} style={{ flex: 1, display: 'flex', alignItems: 'center', gap: 18, borderBottom: i < rows.length - 1 ? `1px solid ${rrFaint(parts, 'dividerColor', pal.ink, '1a')}` : 'none' }}>
                <span style={{ fontFamily: DISPLAY, fontSize: 18, letterSpacing: 1, color: rrOnFill(parts, lv ? 'liveColor' : w ? 'winColor' : 'lossColor', c, pal.primary), background: c, width: 44, height: 32, display: 'grid', placeItems: 'center', flexShrink: 0 }}>{lv ? 'LV' : r.neutral ? neutralTag(r, true) : w ? 'W' : 'L'}</span>
                <div style={{ width: 150, fontFamily: DISPLAY, fontSize: t(26), letterSpacing: 0.5, flexShrink: 0, color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</div>
                <div style={{ flex: 1, minWidth: 0, fontFamily: DISPLAY, fontSize: t(24), letterSpacing: 0.5, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>
                  <span style={{ color: w ? pc(parts, 'defColor', pal.ink) : c }}>{lv || r.neutral ? 'V' : w ? 'DEF' : 'LOST TO'}</span> {r.opp}<RowForm past={r.past} size={18} />
                </div>
                <div style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1, color: pc(parts, 'statColor', pal.ink), opacity: 0.7, flexShrink: 0, whiteSpace: 'nowrap' }}>{r.us} v {r.them}</div>
                <div style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 1, color: c, width: 130, textAlign: 'right', flexShrink: 0 }}>{r.margin}</div>
              </div>
            )
          })}
        </div>
      </div>
      <div style={{
        position: 'absolute', left: 0, right: 0, bottom: 0, height: rr3Foot.strip, boxSizing: 'border-box', padding: '0 56px',
        display: 'flex', alignItems: 'center', justifyContent: 'flex-end', background: pc(parts, 'footerBg', pal.primary), borderTop: `2px solid ${pc(parts, 'footerRule', pal.accent)}`,
      }}>
        <Bug ink={pal.ink} />
      </div>
      <Grain opacity={0.32} id="rr-g" />
    </Post>
  )
}

registerParts({
  RR3: [
    textPart('title1', 'First word', RR_HEAD, () => 'WEEKEND'),
    colorPart('title1Color', 'First word colour', RR_HEAD, (p) => p.ink),
    textPart('title2', 'Second word', RR_HEAD, () => 'WRAP'),
    colorPart('title2Color', 'Second word colour', RR_HEAD, (p) => p.ink),
    RRP.roundAccent, RRP.headerBg,
    colorPart('bandBg', 'Record band', 'Record band', (p) => p.accent),
    colorPart('rr3WinsColor', 'Wins count', 'Record band', (p) => p.primary),
    textPart('rr3WinsWord', 'Wins word', 'Record band', () => 'WINS'),
    colorPart('rr3LossesColor', 'Losses count', 'Record band', (p) => p.primary),
    textPart('rr3LossesWord', 'Losses word', 'Record band', () => 'LOSSES'),
    colorPart('rr3BandRule', 'Line between the counts', 'Record band', (p) => p.primary),
    colorPart('rr3NoteColor', 'Club and season note', 'Record band', (p) => p.primary),
    RRP.win, RRP.loss, RRP.badge,
    RRP.grade, RRP.name, RRP.defColor, RRP.stat, RRP.divider,
    RRP.footerBg, RRP.footerRule,
  ],
})

export function ResultsHeadline({ palette: pal, width = 1080, height = 1080, meta = {}, results = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const b = sz(S.big)
  const rows = results
  const rec = record(rows)
  const neutral = isNeutral(rows)
  const win = pc(parts, 'winColor', WIN)
  const loss = pc(parts, 'lossColor', LOSS)
  const band = pc(parts, 'bandBg', pal.accent)
  const f = rows[0] || { grade: '', opp: '', oppMono: '', us: '', them: '', outcome: 'W', margin: '' }
  const rest = rows.slice(1)
  const fw = f.outcome === 'W'
  const flv = isLive(f)
  const fc = flv ? LIVE : f.neutral ? pal.accent : fw ? win : loss
  // A taller post gives the feature card a little more room, so a long club name that wraps to a third line still sits inside it.
  const lift = pick(S.A, { square: 0, portrait: 16, story: 56 })
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.03} gap={28} angle={0} />
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, padding: '44px 56px 22px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', background: pc(parts, 'headerBg', undefined) }}>
        <div>
          <Slab bg={band} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary)} size={26} style={{ padding: '8px 16px' }}>{pt(parts, 'title1', 'RESULTS')}</Slab>
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={13} style={{ marginTop: 12, opacity: 0.72 }}>{`// ${kickParts(meta)}`}</Kicker>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <div style={{ textAlign: 'right' }}>
            <div style={{ fontFamily: DISPLAY, fontSize: 28, letterSpacing: 0.5, lineHeight: 0.95, maxWidth: 280, color: pc(parts, 'clubColor', undefined) }}>{club.full || club.name}</div>
            <div style={{ fontFamily: DISPLAY, fontSize: 32, whiteSpace: 'nowrap', marginTop: 4 }}>{neutral ? compOf(meta) : <><span style={{ color: win }}>{rec.w}W</span> · <span style={{ color: loss }}>{rec.l}L</span></>}</div>
          </div>
          <Shield logo={club.logo} monogram={club.mono} color={pal.ink} size={104} />
        </div>
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: S.head(196), height: S.head(560) - S.head(196) - 24 + lift, background: pc(parts, 'cardBg', pal.secondary), borderTop: `3px solid ${fc}`, padding: '26px 32px', display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 2, color: pc(parts, 'rr4FeatureColor', pal.accent) }}>{`// ${pt(parts, 'rr4FeatureWord', 'FEATURE')} · ${f.neutral ? compOf(meta) : f.grade}`}</span>
          <span style={{ fontFamily: DISPLAY, fontSize: 18, letterSpacing: 2, color: rrOnFill(parts, flv ? 'liveColor' : fw ? 'winColor' : 'lossColor', fc, pal.primary), background: fc, padding: '5px 12px' }}>{flv ? 'LIVE' : f.neutral ? neutralTag(f) : fw ? 'WON' : 'LOST'}</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 26, marginTop: 22 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
            <Monogram text={firstSide(f, club).mono} logo={firstSide(f, club).logo} size={66} fg={pc(parts, 'crestColor', pal.ink)} bg={pc(parts, 'crestBg', `${pal.ink}14`)} ring={fw ? pc(parts, 'rr4WinnerRing', pal.accent) : pc(parts, 'crestRing', `${pal.ink}40`)} />
            <span style={{ fontFamily: DISPLAY, fontSize: b(64), letterSpacing: -1, lineHeight: 1, color: pc(parts, 'statColor', undefined) }}>{f.us}</span>
          </div>
          <span style={{ fontFamily: DISPLAY, fontSize: 34, color: pc(parts, 'vsColor', pal.accent) }}>v</span>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
            <span style={{ fontFamily: DISPLAY, fontSize: b(64), letterSpacing: -1, lineHeight: 1, opacity: 0.85, color: pc(parts, 'oppScoreColor', undefined) }}>{f.them}</span>
            <Monogram text={f.oppMono} logo={f.oppLogo} size={66} fg={pc(parts, 'crestColor', pal.ink)} bg={pc(parts, 'crestBg', `${pal.ink}14`)} ring={!fw && !flv ? pc(parts, 'rr4WinnerRing', pal.accent) : pc(parts, 'crestRing', `${pal.ink}40`)} />
          </div>
        </div>
        <div style={{ textAlign: 'center', fontFamily: DISPLAY, fontSize: b(40), letterSpacing: 0, marginTop: 20, lineHeight: 1, color: pc(parts, 'rr4SummaryColor', undefined) }}>{firstSide(f, club).name} {flv || f.neutral ? 'V' : fw ? 'DEF' : 'LOST TO'} {f.opp} {f.margin}</div>
        <div style={{ display: 'flex', justifyContent: 'center', marginTop: 12 }}><RowForm past={f.past} size={24} style={{ marginLeft: 0 }} /></div>
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: S.head(560) + lift, bottom: rrFoot(width, height).reserve }}>
        <Kicker color={pc(parts, 'rr4OtherColor', pal.ink)} size={12} style={{ opacity: 0.55, marginBottom: 8 }}>{`// ${pt(parts, 'rr4OtherWord', 'OTHER RESULTS')}`}</Kicker>
        <div style={{ display: 'flex', flexDirection: 'column' }}>
          {rest.map((r, i) => {
            const w = r.outcome === 'W'
            const lv = isLive(r)
            const c = lv ? LIVE : r.neutral ? pal.accent : w ? win : loss
            return (
              <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 14, padding: '9px 0', borderBottom: `1px solid ${rrFaint(parts, 'dividerColor', pal.ink, '14')}` }}>
                <span style={{ fontFamily: DISPLAY, fontSize: 16, letterSpacing: 1, color: rrOnFill(parts, lv ? 'liveColor' : w ? 'winColor' : 'lossColor', c, pal.primary), background: c, width: 40, height: 28, display: 'grid', placeItems: 'center', flexShrink: 0 }}>{lv ? 'LV' : r.neutral ? neutralTag(r, true) : w ? 'W' : 'L'}</span>
                <span style={{ fontFamily: DISPLAY, fontSize: 22, width: 132, flexShrink: 0, lineHeight: 1, color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</span>
                <span style={{ fontFamily: DISPLAY, fontSize: 22, flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}><span style={{ color: w ? pc(parts, 'defColor', pal.ink) : c }}>{lv ? 'v' : w ? 'def' : 'lost to'}</span> {r.opp}</span><RowForm past={r.past} size={18} />
                <span style={{ fontFamily: MONO, fontSize: 12, color: pc(parts, 'statColor', pal.ink), opacity: 0.65, flexShrink: 0, whiteSpace: 'nowrap' }}>{r.us} v {r.them}</span>
                <span style={{ fontFamily: MONO, fontSize: 12, color: c, width: 124, textAlign: 'right', flexShrink: 0 }}>{r.margin}</span>
              </div>
            )
          })}
        </div>
      </div>
      {rrFooter(pal, width, height, parts)}
      <Grain opacity={0.3} id="rhd-g" />
    </Post>
  )
}

registerParts({
  RR4: [
    RRP.title1, RRP.title1Slab, RRP.bandBg, RRP.roundInk, RRP.club, RRP.headerBg,
    RRP.win, RRP.loss, RRP.badge,
    colorPart('cardBg', 'Feature card', 'Feature result', (p) => p.secondary),
    textPart('rr4FeatureWord', 'Feature label word', 'Feature result', () => 'FEATURE'),
    colorPart('rr4FeatureColor', 'Feature label', 'Feature result', (p) => p.accent),
    colorPart('statColor', 'Our score', 'Feature result', (p) => p.ink),
    RRP.oppScore, RRP.vs,
    colorPart('rr4SummaryColor', 'Summary line', 'Feature result', (p) => p.ink),
    RRP.crestBg, RRP.crestColor,
    colorPart('crestRing', 'Team badge outline', 'Feature result', null, { autoLabel: 'Soft outline' }),
    colorPart('rr4WinnerRing', 'Winner badge outline', 'Feature result', (p) => p.accent),
    textPart('rr4OtherWord', 'Other results heading', 'Other results', () => 'OTHER RESULTS'),
    colorPart('rr4OtherColor', 'Other results heading colour', 'Other results', (p) => p.ink),
    RRP.grade, RRP.name, RRP.defColor, colorPart('dividerColor', 'Row dividers', 'Other results', (p) => p.ink),
    RRP.footerBg, RRP.footerRule,
  ],
})

export function ResultsBoard({ palette: pal, width = 1080, height = 1080, meta = {}, results = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const rows = results
  const rec = record(rows)
  const neutral = isNeutral(rows)
  const win = pc(parts, 'winColor', WIN)
  const loss = pc(parts, 'lossColor', LOSS)
  const band = pc(parts, 'bandBg', pal.accent)
  const cols = '140px minmax(0,1fr) 184px 86px'
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.05} size={11} />
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, padding: '44px 56px 22px', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', borderBottom: `3px solid ${pc(parts, 'headerRule', pal.accent)}`, background: pc(parts, 'headerBg', undefined) }}>
        <div>
          <Slab bg={band} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary)} size={30} style={{ padding: '9px 18px' }}>{pt(parts, 'title1', 'RESULTS')}</Slab>
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={14} style={{ marginTop: 14, opacity: 0.72 }}>{`// ${kickParts(meta)}`}</Kicker>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <div style={{ textAlign: 'right' }}>
            <div style={{ fontFamily: DISPLAY, fontSize: 28, letterSpacing: 0.5, lineHeight: 0.95, maxWidth: 280, color: pc(parts, 'clubColor', undefined) }}>{club.full || club.name}</div>
            <div style={{ fontFamily: DISPLAY, fontSize: 32, whiteSpace: 'nowrap', marginTop: 4 }}>{neutral ? compOf(meta) : <><span style={{ color: win }}>{rec.w}W</span> · <span style={{ color: loss }}>{rec.l}L</span></>}</div>
          </div>
          <Shield logo={club.logo} monogram={club.mono} color={pal.ink} size={104} />
        </div>
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: S.head(196), display: 'grid', gridTemplateColumns: cols, gap: 18, padding: '0 14px 10px', borderBottom: `1px solid ${rrFaint(parts, 'dividerColor', pal.ink, '22')}` }}>
        {[pt(parts, 'rr5GradeHead', 'GRADE'), pt(parts, 'rr5ResultHead', 'RESULT'), pt(parts, 'rr5ScoreHead', 'SCORE'), ''].map((h, i) => (
          <div key={i} style={{ fontFamily: MONO, fontSize: 11, letterSpacing: 1.8, color: pc(parts, 'rr5HeadingColor', pal.ink), opacity: 0.5, textAlign: i === 2 ? 'right' : i === 3 ? 'center' : 'left' }}>{h}</div>
        ))}
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: S.head(242), bottom: rrFoot(width, height).reserve, display: 'flex', flexDirection: 'column' }}>
        {rows.map((r, i) => {
          const w = r.outcome === 'W'
          const lv = isLive(r)
          const c = lv ? LIVE : r.neutral ? pal.accent : w ? win : loss
          return (
            <div key={i} style={{ flex: 1, display: 'grid', gridTemplateColumns: cols, gap: 18, alignItems: 'center', padding: '0 14px', background: i % 2 ? rrFaint(parts, 'cardBg', pal.ink, '08') : 'transparent' }}>
              <div style={{ fontFamily: DISPLAY, fontSize: t(26), letterSpacing: 0.5, lineHeight: 0.92, color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</div>
              <div style={{ minWidth: 0 }}>
                <div style={{ fontFamily: DISPLAY, fontSize: t(24), letterSpacing: 0.5, lineHeight: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}><span style={{ color: w ? pc(parts, 'defColor', pal.ink) : c }}>{lv || r.neutral ? 'V' : w ? 'DEF' : 'LOST TO'}</span> {r.opp}<RowForm past={r.past} size={18} /></div>
                <div style={{ fontFamily: MONO, fontSize: 11, letterSpacing: 1, color: c, marginTop: 4 }}>{r.margin}</div>
              </div>
              <div style={{ fontFamily: MONO, fontSize: 17, letterSpacing: 0.5, color: pc(parts, 'statColor', pal.ink), opacity: 0.85, textAlign: 'right', whiteSpace: 'nowrap' }}>{r.us} v {r.them}</div>
              <div style={{ display: 'flex', justifyContent: 'center' }}>
                <span style={{ fontFamily: DISPLAY, fontSize: 18, letterSpacing: 1, color: rrOnFill(parts, lv ? 'liveColor' : w ? 'winColor' : 'lossColor', c, pal.primary), background: c, width: 60, textAlign: 'center', padding: '5px 0' }}>{lv ? 'LIVE' : r.neutral ? neutralTag(r) : w ? 'WON' : 'LOST'}</span>
              </div>
            </div>
          )
        })}
      </div>
      {rrFooter(pal, width, height, parts)}
      <Grain opacity={0.3} id="rbd-g" />
    </Post>
  )
}

registerParts({
  RR5: [
    RRP.title1, RRP.title1Slab, RRP.bandBg, RRP.roundInk, RRP.club, RRP.headerBg, RRP.headerRule,
    RRP.win, RRP.loss, RRP.badge,
    textPart('rr5GradeHead', 'Grade column heading', 'Table', () => 'GRADE'),
    textPart('rr5ResultHead', 'Result column heading', 'Table', () => 'RESULT'),
    textPart('rr5ScoreHead', 'Score column heading', 'Table', () => 'SCORE'),
    colorPart('rr5HeadingColor', 'Column headings colour', 'Table', (p) => p.ink),
    colorPart('dividerColor', 'Line under the column headings', 'Table', (p) => p.ink),
    colorPart('cardBg', 'Shading on every second row', 'Table', null, { autoLabel: 'Soft tint' }),
    RRP.grade, RRP.name, RRP.defColor, RRP.stat,
    RRP.footerBg, RRP.footerRule,
  ],
})

export function ResultsSplit({ palette: pal, width = 1080, height = 1080, meta = {}, results = [], club = {}, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const b = sz(S.big)
  const rows = results
  const wins = rows.filter(r => r.outcome === 'W')
  const losses = rows.filter(r => r.outcome === 'L')
  const inPlay = rows.filter(isLive)
  const win = pc(parts, 'winColor', WIN)
  const loss = pc(parts, 'lossColor', LOSS)
  const band = pc(parts, 'bandBg', pal.accent)
  const Side = ({ title, items, color, count, fillKey }) => (
    <div style={{ flex: 1, minWidth: 0, background: `${color}12`, border: `2px solid ${color}`, display: 'flex', flexDirection: 'column' }}>
      <div style={{ padding: '16px 22px', background: color, color: rrOnFill(parts, fillKey, color, pal.primary), display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <span style={{ fontFamily: DISPLAY, fontSize: b(30), letterSpacing: 1 }}>{title}</span>
        <span style={{ fontFamily: DISPLAY, fontSize: b(42), letterSpacing: -1, lineHeight: 1 }}>{count}</span>
      </div>
      <div style={{ flex: 1, minWidth: 0, padding: '8px 22px' }}>
        {items.map((r, i) => (
          <div key={i} style={{ minWidth: 0, padding: '14px 0', borderBottom: i < items.length - 1 ? `1px solid ${rrFaint(parts, 'dividerColor', pal.ink, '1a')}` : 'none' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
              <span style={{ fontFamily: DISPLAY, fontSize: t(22), letterSpacing: 0.5, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: pc(parts, 'gradeColor', undefined) }}>{r.grade}</span>
              <span style={{ fontFamily: MONO, fontSize: 11, letterSpacing: 1, color: pc(parts, 'subColor', pal.ink), opacity: 0.5, marginLeft: 'auto', flexShrink: 0, whiteSpace: 'nowrap' }}>{r.margin}</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, marginTop: 4, minWidth: 0 }}>
              <span style={{ fontFamily: DISPLAY, fontSize: t(26), letterSpacing: 0.5, flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: pc(parts, 'nameColor', undefined) }}>{r.opp}</span><RowForm past={r.past} size={18} />
              <span style={{ fontFamily: MONO, fontSize: 12, color: pc(parts, 'statColor', pal.ink), opacity: 0.7, flexShrink: 0, whiteSpace: 'nowrap' }}>{r.us} v {r.them}</span>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.03} gap={28} angle={0} />
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, padding: '44px 56px 24px', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', borderBottom: `3px solid ${pc(parts, 'headerRule', pal.accent)}`, background: pc(parts, 'headerBg', undefined) }}>
        <div>
          <Slab bg={band} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary)} size={30} style={{ padding: '9px 18px' }}>{pt(parts, 'title1', 'RESULTS')}</Slab>
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={14} style={{ marginTop: 14, opacity: 0.72 }}>{`// ${kickParts(meta)} · ${pt(parts, 'rr6Tagline', 'HOW THE GRADES WENT')}`}</Kicker>
        </div>
        <BrandLockup team={{ name: club.full || club.name, fullName: club.full, monogram: club.mono, logo: club.logo }} palette={pal} size={110} layout="row" align="right" nameSize={34} nameColor={pc(parts, 'clubColor', undefined)} />
      </div>
      <div style={{ position: 'absolute', left: 56, right: 56, top: S.head(200), bottom: rrFoot(width, height).reserve, display: 'flex', gap: 22, alignItems: 'stretch' }}>
        <Side title={pt(parts, 'rr6WonTitle', 'WON')} items={wins} color={win} count={wins.length} fillKey="winColor" />
        <Side title={pt(parts, 'rr6LostTitle', 'LOST')} items={losses} color={loss} count={losses.length} fillKey="lossColor" />
        {inPlay.length ? <Side title={pt(parts, 'rr6LiveTitle', 'IN PLAY')} items={inPlay} color={LIVE} count={inPlay.length} fillKey="liveColor" /> : null}
      </div>
      {rrFooter(pal, width, height, parts)}
      <Grain opacity={0.3} id="rsp-g" />
    </Post>
  )
}

registerParts({
  RR6: [
    RRP.title1, RRP.title1Slab, RRP.bandBg, RRP.roundInk,
    textPart('rr6Tagline', 'Line after the round', RR_HEAD, () => 'HOW THE GRADES WENT'),
    RRP.club, RRP.headerBg, RRP.headerRule,
    RRP.win, RRP.loss,
    textPart('rr6WonTitle', 'Left column title', RR_WL, () => 'WON'),
    textPart('rr6LostTitle', 'Right column title', RR_WL, () => 'LOST'),
    textPart('rr6LiveTitle', 'Games in progress column title', RR_WL, () => 'IN PLAY'),
    colorPart('badgeColor', 'Text on the two column bars', RR_WL, (p) => p.primary),
    RRP.grade, colorPart('subColor', 'Margin', RR_ROWS, (p) => p.ink), RRP.name, colorPart('statColor', 'Score', RR_ROWS, (p) => p.ink), RRP.divider,
    RRP.footerBg, RRP.footerRule,
  ],
})

// ── Default sample data (Post Designer seeds these so a fresh tab previews well;
//    users edit the rows). Fictional WA grade-cricket flavour. ────────────────
export const DEFAULT_FIXTURES = [
  { grade: '1ST XI', opp: 'SUBIACO-FLOREAT', oppMono: 'SUB', ha: 'H', time: '12:30 PM', venue: 'TOMPKINS PARK' },
  { grade: '2ND XI', opp: 'WILLETTON', oppMono: 'WIL', ha: 'A', time: '12:30 PM', venue: 'BURRENDAH RES' },
  { grade: '3RD XI', opp: 'GOSNELLS', oppMono: 'GOS', ha: 'H', time: '1:00 PM', venue: 'OVAL 2' },
  { grade: '4TH XI', opp: 'MELVILLE', oppMono: 'MEL', ha: 'A', time: '1:00 PM', venue: 'TOMATO LAKE' },
  { grade: 'T20', opp: 'BAYSWATER', oppMono: 'BAY', ha: 'H', time: '5:30 PM', venue: 'TOMPKINS PARK' },
  { grade: "WOMEN'S 1ST", opp: 'FREMANTLE', oppMono: 'FRE', ha: 'H', time: '11:00 AM', venue: 'STEVENS RES' },
]
export const DEFAULT_RESULTS = [
  { grade: '1ST XI', opp: 'SUBIACO-FLOREAT', oppMono: 'SUB', us: '6/188', them: '184', outcome: 'W', margin: 'BY 4 WICKETS',
    topBat: [{ name: 'J. BARENDSE', line: '64 (71)' }, { name: 'T. MCNAMEE', line: '39 (58)' }],
    topBowl: [{ name: 'A. ALLISON', line: '4/29 (9.4)' }, { name: 'S. ROBERTS', line: '2/26 (8)' }],
    oppTopBat: [{ name: 'M. KELLY', line: '71 (88)' }, { name: 'D. PRICE', line: '34 (49)' }],
    oppTopBowl: [{ name: 'T. HUGHES', line: '3/44 (10)' }, { name: 'R. COLE', line: '2/51 (9)' }] },
  { grade: '2ND XI', opp: 'WILLETTON', oppMono: 'WIL', us: '176', them: '9/201', outcome: 'L', margin: 'BY 25 RUNS',
    topBat: [{ name: 'C. MURRAY', line: '52 (64)' }, { name: 'B. PAYNE', line: '31 (40)' }],
    topBowl: [{ name: 'D. GOODMAN', line: '3/38 (10)' }, { name: 'R. HALL', line: '2/45 (9)' }],
    oppTopBat: [{ name: 'S. GRANT', line: '66 (72)' }, { name: 'P. NOLAN', line: '41 (50)' }],
    oppTopBowl: [{ name: 'J. WEBB', line: '4/32 (10)' }, { name: 'L. FORD', line: '2/40 (9)' }] },
  { grade: '3RD XI', opp: 'GOSNELLS', oppMono: 'GOS', us: '3/142', them: '139', outcome: 'W', margin: 'BY 7 WICKETS',
    topBat: [{ name: 'J. ROBSON', line: '48 (63)' }, { name: 'K. SHEJWAL', line: '43 (58)' }],
    topBowl: [{ name: 'M. FERNANDO', line: '3/25 (9)' }, { name: 'L. DIXON', line: '3/31 (8)' }],
    oppTopBat: [{ name: 'B. ADAMS', line: '38 (61)' }, { name: 'C. LANE', line: '27 (44)' }],
    oppTopBowl: [{ name: 'G. SHAW', line: '2/36 (9)' }, { name: 'O. REID', line: '1/39 (8)' }] },
  { grade: '4TH XI', opp: 'MELVILLE', oppMono: 'MEL', us: '154', them: '4/192', outcome: 'L', margin: 'BY 38 RUNS',
    topBat: [{ name: 'H. WAHID', line: '29 (33)' }, { name: 'N. DEGRUSSA', line: '22 (30)' }],
    topBowl: [{ name: 'C. THIRD', line: '2/40 (9)' }, { name: 'J. ALLEN', line: '1/28 (7)' }],
    oppTopBat: [{ name: 'F. DEAN', line: '78 (82)' }, { name: 'K. ORR', line: '44 (51)' }],
    oppTopBowl: [{ name: 'W. PARK', line: '3/29 (10)' }, { name: 'E. HILL', line: '2/33 (9)' }] },
  { grade: 'T20', opp: 'BAYSWATER', oppMono: 'BAY', us: '5/176', them: '8/164', outcome: 'W', margin: 'BY 12 RUNS',
    topBat: [{ name: 'J. BARENDSE', line: '58 (39)' }, { name: 'T. MCNAMEE', line: '27 (21)' }],
    topBowl: [{ name: 'A. ALLISON', line: '3/22 (4)' }, { name: 'S. ROBERTS', line: '2/31 (4)' }],
    oppTopBat: [{ name: 'N. BELL', line: '49 (37)' }, { name: 'H. COX', line: '31 (24)' }],
    oppTopBowl: [{ name: 'V. LONG', line: '2/28 (4)' }, { name: 'I. WARD', line: '2/35 (4)' }] },
  { grade: "WOMEN'S 1ST", opp: 'FREMANTLE', oppMono: 'FRE', us: '4/138', them: '135', outcome: 'W', margin: 'BY 6 WICKETS',
    topBat: [{ name: 'C. MURRAY', line: '46 (55)' }, { name: 'B. PAYNE', line: '33 (42)' }],
    topBowl: [{ name: 'D. GOODMAN', line: '2/19 (7)' }, { name: 'R. HALL', line: '2/24 (6)' }],
    oppTopBat: [{ name: 'A. FOX', line: '44 (58)' }, { name: 'M. DAY', line: '29 (40)' }],
    oppTopBowl: [{ name: 'S. KING', line: '2/22 (8)' }, { name: 'T. LOWE', line: '1/30 (7)' }] },
]

// MINIFICATION MANGLES `Component.name`, so a layer label derived from it
// reads as `R` or `ni` in a production build and as the real name in dev —
// which is exactly the kind of thing only a built bundle shows. An explicit
// displayName is a string literal, so it survives.
Monogram.displayName = 'Monogram'
Slab.displayName = 'Slab'
Kicker.displayName = 'Kicker'
Bug.displayName = 'Bug'
SponsorFooter.displayName = 'SponsorFooter'
AutoFit.displayName = 'AutoFit'
Shield.displayName = 'Shield'

// ═══════════════════════════ RS9: MATCH SUMMARY ═══════════════════════════════
// A broadcast-style summary: each side gets a score bar, with its batters on the left
// and, on the right, the bowlers who bowled AGAINST it, so a reader can see who
// bowled to whom without knowing the club. A side's `topBowl` is the bowling of the
// innings that side FIELDED (see the scorecard rule), so the bowlers under a side's
// batting are the OTHER side's list.

// "84* (96)" -> { runs: '84*', balls: '96' }; a line with no balls leaves balls blank.
function splitBat(line) {
  const m = String(line || '').match(/^\s*(\d+\*?)\s*(?:\((\d+)\))?\s*$/)
  return m ? { runs: m[1], balls: m[2] || '' } : { runs: String(line || ''), balls: '' }
}
// "3/14" -> { w: '3', r: '14' }
function splitBowl(line) {
  const m = String(line || '').match(/^\s*(\d+)\s*\/\s*(\d+)/)
  return m ? { w: m[1], r: m[2] } : { w: String(line || ''), r: '' }
}

export function ResultSummary({ palette: pal, width = 1080, height = 1080, result: r, sponsors, parts }) {
  const S = roundScale(width, height)
  const t = sz(S.row)
  const { won, tied, line } = outcomeBits(r)
  const band = pc(parts, 'bandBg', pal.accent)
  const barBg = pc(parts, 'rs9BarBg', pal.ink)
  const barInk = pc(parts, 'rs9BarInk', partPicked(parts, 'rs9BarBg') ? inkOn(barBg) : pal.primary)
  const scoreInk = pc(parts, 'rs9ScoreColor', partPicked(parts, 'rs9BarBg') ? inkOn(barBg) : pal.primary)
  const colHead = pc(parts, 'rs9ColHead', pal.ink)
  const nameInk = pc(parts, 'nameColor', pal.ink)
  const figInk = pc(parts, 'statColor', pal.ink)
  const rule = pc(parts, 'dividerColor', pal.ink)
  const wordBat = pt(parts, 'rs9BatWord', 'BATTING')
  const wordBowl = pt(parts, 'rs9BowlWord', 'BOWLING')
  const Row = ({ name, a, b, last }) => (
    <div style={{ flex: 1, minHeight: 0, maxHeight: t(104), display: 'grid', gridTemplateColumns: 'minmax(0,1fr) 64px 64px', gap: 10, alignItems: 'center', padding: `${t(4)}px 0`, borderBottom: last ? 'none' : `1px solid ${rule}1a`, fontFamily: DISPLAY, lineHeight: 1.05 }}>
      <span style={{ fontSize: t(27), letterSpacing: 0.5, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: nameInk }}>{name}</span>
      <span style={{ fontSize: t(27), textAlign: 'right', color: figInk }}>{a}</span>
      <span style={{ fontSize: t(22), textAlign: 'right', color: figInk, opacity: 0.7 }}>{b}</span>
    </div>
  )
  const Head = ({ a, b, c }) => (
    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr) 64px 64px', gap: 10, fontFamily: MONO, fontSize: 11, letterSpacing: 1.6, color: colHead, opacity: 0.6, paddingBottom: 6, borderBottom: `1px solid ${rule}33` }}>
      <span>{a}</span><span style={{ textAlign: 'right' }}>{b}</span><span style={{ textAlign: 'right' }}>{c}</span>
    </div>
  )
  const Side = ({ team, other, bat, bowl, winner }) => (
    <div style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div style={{ flexShrink: 0, display: 'flex', alignItems: 'center', gap: 16, padding: '12px 20px', background: barBg, borderLeft: winner ? `8px solid ${pc(parts, 'winColor', pal.accent)}` : `8px solid ${pal.ink}22` }}>
        <Monogram text={team.mono} logo={team.logo} size={t(58)} fg={barInk} bg="transparent" ring={`${barInk}55`} />
        <span style={{ flex: 1, minWidth: 0, fontFamily: DISPLAY, fontSize: t(String(team.name || '').length > 26 ? 30 : 40), letterSpacing: 0.5, lineHeight: 1, color: barInk, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{team.name}</span>
        {team.overs ? <span style={{ fontFamily: MONO, fontSize: 14, letterSpacing: 1.5, color: barInk, opacity: 0.7, flexShrink: 0, whiteSpace: 'nowrap' }}>{team.overs} OVERS</span> : null}
        <span style={{ fontFamily: DISPLAY, fontSize: t(48), letterSpacing: -0.5, lineHeight: 1, color: scoreInk, flexShrink: 0, whiteSpace: 'nowrap' }}>{team.score}</span>
      </div>
      <div style={{ flex: 1, minHeight: 0, display: 'grid', gridTemplateColumns: 'minmax(0,1fr) minmax(0,1fr)', gap: 36, padding: '0 6px' }}>
        <div style={{ minWidth: 0, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
          <Head a={wordBat} b="R" c="B" />
          {bat.slice(0, 3).map((p, i) => { const f = splitBat(p.l); return <Row key={i} name={p.n} a={f.runs} b={f.balls} last={i === Math.min(bat.length, 3) - 1} /> })}
        </div>
        <div style={{ minWidth: 0, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
          <Head a={`${other.mono || other.name} ${wordBowl}`} b="W" c="R" />
          {bowl.slice(0, 3).map((p, i) => { const f = splitBowl(p.l); return <Row key={i} name={p.n} a={f.w} b={f.r} last={i === Math.min(bowl.length, 3) - 1} /> })}
        </div>
      </div>
    </div>
  )
  return (
    <Post palette={pal} w={width} h={height}>
      <Halftone color={pal.ink} opacity={0.06} size={10} />
      <Stripes color={pal.accent} opacity={0.03} gap={30} angle={0} />
      {topBar({ pal, width, height, parts, team: { logo: r.us.logo, mono: r.us.mono }, left: (
        <>
          <Slab bg={band} fg={pc(parts, 'title1Color', partPicked(parts, 'bandBg') ? inkOn(band) : pal.primary)} size={t(28)} style={{ padding: '8px 16px' }}>{pt(parts, 'title1', 'MATCH SUMMARY')}</Slab>
          <Kicker color={pc(parts, 'roundColor', pal.ink)} size={12} style={{ marginTop: 11, opacity: 0.72 }}>{`${clubOfTeamName(r.us.name)} V ${clubOfTeamName(r.them.name)}${headLine(r, false) ? ` · ${headLine(r, false)}` : ''}`}</Kicker>
        </>
      ) })}
      <div style={{ position: 'absolute', left: 56, right: 56, top: barGeo(width, height).h + 22, bottom: bodyEnd(height), display: 'flex', flexDirection: 'column', gap: 22 }}>
        <Side team={r.us} other={r.them} bat={r.topBat.us} bowl={r.topBowl.them} winner={won} />
        <Side team={r.them} other={r.us} bat={r.topBat.them} bowl={r.topBowl.us} winner={!won && !tied} />
        <div style={{ flexShrink: 0, padding: '14px 22px', background: pc(parts, 'resultBg', barBg), color: pc(parts, 'resultLineColor', barInk), borderLeft: `8px solid ${pc(parts, 'resultRule', pal.accent)}` }}>
          <div style={{ fontFamily: DISPLAY, fontSize: t(38), letterSpacing: 0.5, lineHeight: 1.05 }}>{line}</div>
          {(r.potm.first || r.potm.last) ? <div style={{ fontFamily: MONO, fontSize: 14, letterSpacing: 1.5, opacity: 0.75, marginTop: 6 }}>{`${pt(parts, 'potmLabel', '★ POTM')} ${[r.potm.first && `${r.potm.first[0]}.`, r.potm.last].filter(Boolean).join(' ')}${r.potm.line ? ` · ${r.potm.line}` : ''}`}</div> : null}
        </div>
      </div>
      {creditStrip(pal, height, parts)}
      <Grain opacity={0.3} id="rs9-g" />
    </Post>
  )
}
registerParts({
  RS9: [
    textPart('title1', 'Heading words', RS_HEAD, () => 'MATCH SUMMARY'),
    colorPart('title1Color', 'Heading word colour', RS_HEAD, (p) => p.primary),
    colorPart('bandBg', 'Heading band', RS_HEAD, (p) => p.accent),
    colorPart('roundColor', 'Teams, grade and round line', RS_HEAD, (p) => p.ink),
    colorPart('headerBg', 'Header bar', RS_HEAD, null, { autoLabel: 'No fill' }),
    colorPart('headerRule', 'Line under the header', RS_HEAD, (p) => p.accent),
    colorPart('rs9BarBg', 'Team bars', RS_TEAMS, (p) => p.ink),
    colorPart('rs9BarInk', 'Team bar name and overs', RS_TEAMS, (p) => p.primary),
    colorPart('rs9ScoreColor', 'Team bar score', RS_TEAMS, (p) => p.primary),
    colorPart('winColor', 'Winning side edge', RS_TEAMS, (p) => p.accent),
    textPart('rs9BatWord', 'Batting heading word', 'Performers', () => 'BATTING'),
    textPart('rs9BowlWord', 'Bowling heading word', 'Performers', () => 'BOWLING'),
    colorPart('rs9ColHead', 'Column headings', 'Performers', (p) => p.ink),
    colorPart('nameColor', 'Player names', 'Performers', (p) => p.ink),
    colorPart('statColor', 'Runs, balls, wickets and runs against', 'Performers', (p) => p.ink),
    colorPart('dividerColor', 'Lines between rows', 'Performers', (p) => p.ink),
    colorPart('resultBg', 'Result bar', RS_RESULT, null, { autoLabel: 'Same as the team bars' }),
    colorPart('resultRule', 'Line beside the result bar', RS_RESULT, (p) => p.accent),
    colorPart('resultLineColor', 'Result line', RS_RESULT, (p) => p.primary),
    textPart('potmLabel', 'Player of the match label', RS_POTM, () => '★ POTM'),
    ...rsFooter(),
  ],
})
ResultSummary.displayName = 'ResultSummary'

// Where this file's layouts keep the sponsor grid (see sponsorSlots.js).
// Baseline for every roundup layout: the strip along the foot. A layout that has
// a better place for the grid (a header, a free corner) replaces its entry AND
// stops drawing the strip's sponsor area in the same change.
const _foot = (w, h) => footerSlot(w, h)
export const SPONSOR_SLOTS = {
  FX1: slotBar, FX2: slotHype, FX3: slotBarBare, FX4: slotBar, FX5: slotBarBare, FX6: slotBar,
  RS1: slotBar, RS2: slotBar, RS3: slotBar, RS4: slotBarBare, RS5: slotBar, RS6: slotTicket, RS9: slotBar,
  RR1: slotRR, RR2: slotRR, RR3: slotRR3, RR4: slotRR, RR5: slotRR, RR6: slotRR, RR7: slotRR,
}
