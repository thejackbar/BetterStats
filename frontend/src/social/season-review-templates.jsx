// Mid Season Review posts (clubs): a carousel of slides, each its own layout, in
// the spirit of a year-in-review: one idea per slide, a big number, and the figure
// drawn as a chart (rings, bars, a month-by-month column chart).
//
//   SR1 Cover            SR5 Wicket Takers    SR9  Season Pulse
//   SR2 By the Numbers   SR6 Safe Hands       SR10 Player of the Half
//   SR3 Results by Grade SR7 Best Knocks      SR11 Milestones
//   SR4 Run Makers       SR8 Best Spells
//
// Every slide reads one `season` object (social/seasonReviewPost.seasonPost), the
// same reading the review page shows. The editor can render any slide under any SR
// id with `slide`, which is how the carousel draws its pages.
//
// Lists are sized from the number of rows and the canvas height (`fitRows`), never
// a fixed row height, so turning the row count up or switching to a shorter post
// still fits; a story gets taller rows, not more air. Colours come from the club
// palette, type from the club display font, textures follow the post's look.
// Charts are plain divs and SVG strokes (no backdrop-filter), which the PNG export
// paints exactly as the canvas does. Outline type is hollowText.jsx, never a stroke.
//
// Each slide has more than one look (seasonReviewPost.LOOKS) and its own heading
// and row count, all from `season.slides[key]`.
import { GrainSVG as Grain, Halftone, ClubLogo } from './cricket-templates'
import { aspectOf, pick, grow } from './postAspect'
import { LayerRoot } from './postLayers'
import { usePostLook } from './postLook'
import { pc, registerParts, colorPart } from './layoutParts'
import { FitLine } from './kit'
import { EDGE } from './postTokens'
import { FONT, WEIGHT, MONO, readable } from './design-templates'
import { glowColor } from './card-kit'
import { SLIDES, SLIDE_IDS, slideOf, slideByKey, fmt, monthLabel, dayText, milestoneText, defaultTitle, lookOf } from './seasonReviewPost'
import { Hollow } from './hollowText'

const BODY = "'Inter', sans-serif"
const up = (s) => String(s ?? '').toUpperCase()
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v))

function hex(c) {
  const m = /^#?([0-9a-f]{6})/i.exec(String(c || ''))
  if (!m) return [128, 128, 128]
  const n = parseInt(m[1], 16)
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
}
function mix(a, b, t) {
  const x = hex(a), y = hex(b)
  return '#' + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, '0')).join('')
}

// ── Geometry ──────────────────────────────────────────────────────────────
// Safe top and bottom (a story's ends sit under the app's own bars), the
// masthead, and the footer strip where the sponsor grid goes.
function frame(width, height) {
  const A = aspectOf(width, height)
  const top = pick(A, { square: 40, portrait: 54, story: 190 })
  const bottom = pick(A, { square: 26, portrait: 40, story: 220 })
  const footH = grow(height, 78, 0.04)
  const headH = grow(height, 188, 0.1)
  const bodyTop = top + headH
  const bodyBottom = height - bottom - footH - pick(A, { square: 22, portrait: 30, story: 40 })
  return { A, top, bottom, footH, headH, bodyTop, bodyBottom, bodyH: bodyBottom - bodyTop }
}

function slotSR(width = 1080, height = 1080) {
  const F = frame(width, height)
  return { x: EDGE, y: height - F.bottom - F.footH, w: Math.min(560, width - EDGE * 2 - 300), h: F.footH, pad: 6, gap: 18, panel: 'light' }
}

// Row height for `n` rows in `h` pixels, with the type sizes that go with it.
function fitRows(n, h, gap = 10, least = 36) {
  const rowH = Math.max(least, (h - gap * Math.max(0, n - 1)) / Math.max(1, n))
  return { rowH, gap, name: clamp(Math.round(rowH * 0.36), 20, 56), fig: clamp(Math.round(rowH * 0.56), 24, 96), sub: clamp(Math.round(rowH * 0.17), 12, 22) }
}

// ── Shared pieces (plain functions returning the element: each a layer) ────
function backdrop({ pal, width, height, glow, look }) {
  return (
    <div data-layer="Backdrop glow" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
      <div style={{ position: 'absolute', width: width * 1.1, height: width * 1.1, right: -width * 0.45, top: -width * 0.5, borderRadius: '50%', background: `radial-gradient(circle at 50% 50%, ${glow}cc 0%, ${glow}55 35%, ${glow}00 70%)` }} />
      <div style={{ position: 'absolute', width: width * 0.9, height: width * 0.9, left: -width * 0.45, bottom: -width * 0.35, borderRadius: '50%', background: `radial-gradient(circle at 50% 50%, ${pal.accent}55 0%, ${pal.accent}00 68%)` }} />
      {look.texture ? (
        <div style={{ position: 'absolute', inset: 0, opacity: 0.07, backgroundImage: `repeating-linear-gradient(0deg, ${pal.ink} 0 1px, transparent 1px 54px), repeating-linear-gradient(90deg, ${pal.ink} 0 1px, transparent 1px 54px)` }} />
      ) : null}
      <div style={{ position: 'absolute', left: 0, right: 0, top: 0, height: Math.round(height * 0.004) + 6, background: `linear-gradient(90deg, ${pal.accent}, ${glow})` }} />
    </div>
  )
}

function masthead({ pal, F, width, title1, title2, season, page, pages, parts, kicker }) {
  const big = pick(F.A, { square: 92, portrait: 104, story: 116 })
  const count = pages > 1 ? `${String(page + 1).padStart(2, '0')} / ${String(pages).padStart(2, '0')}` : ''
  return (
    <div data-layer="Masthead" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.top, height: F.headH, display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', paddingBottom: 18, boxSizing: 'border-box' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 20 }}>
        <FitLine size={16} style={{ fontFamily: MONO, letterSpacing: 3, fontWeight: 700, color: pc(parts, 'roundColor', pal.accent) }}>{`// ${up(kicker || 'Mid season review')}`}</FitLine>
        {count ? <div data-testid="sr-count" style={{ fontFamily: MONO, fontSize: 16, letterSpacing: 2, color: pal.ink, opacity: 0.75, flexShrink: 0, whiteSpace: 'nowrap' }}>{count}</div> : null}
      </div>
      <FitLine size={big} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 0.9, letterSpacing: -1, marginTop: 10, color: pc(parts, 'title1Color', pal.ink) }}>
        {up(title1)}{title2 ? <span style={{ color: pc(parts, 'title2Color', readable(pal.accent, pal.primary, pal.ink)) }}>{`${title1 ? ' ' : ''}${up(title2)}`}</span> : null}
      </FitLine>
      <FitLine size={18} style={{ fontFamily: MONO, letterSpacing: 1.5, marginTop: 12, color: pal.ink, opacity: 0.7 }}>{up([season.scope, season.periodText].filter(Boolean).join('  ·  '))}</FitLine>
    </div>
  )
}

function footer({ pal, F, width, height, team, parts }) {
  return (
    <div data-layer="Footer" style={{ position: 'absolute', left: EDGE, right: EDGE, bottom: F.bottom, height: F.footH, display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: 14, borderTop: `2px solid ${pc(parts, 'ruleColor', `${pal.ink}33`)}`, boxSizing: 'border-box' }}>
      <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: 26, color: pal.ink, textAlign: 'right', maxWidth: 260, lineHeight: 1, overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis' }}>{up(team.name || team.fullName)}</div>
      <ClubLogo src={team.logo || null} monogram={team.monogram} color={pal.ink} size={Math.round(F.footH * 0.78)} shape="shield" />
    </div>
  )
}

function emptyBox(pal, F, text) {
  return (
    <div data-layer="Nothing yet" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: F.bodyH, display: 'grid', placeItems: 'center', border: `2px dashed ${pal.ink}44`, fontFamily: FONT, fontWeight: WEIGHT, fontSize: 40, color: pal.ink, opacity: 0.7, textAlign: 'center', padding: 30, boxSizing: 'border-box' }}>
      {up(text)}
    </div>
  )
}

// A ring that fills to `value` (0 to 1), drawn with an SVG stroke.
function Ring({ size, value, stroke, color, track, children }) {
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const v = clamp(Number(value) || 0, 0, 1)
  return (
    <div style={{ position: 'relative', width: size, height: size, flexShrink: 0 }}>
      <svg width={size} height={size} style={{ display: 'block' }}>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={track} strokeWidth={stroke} />
        {v > 0 ? <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round"
          strokeDasharray={`${(c * v).toFixed(2)} ${c.toFixed(2)}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} /> : null}
      </svg>
      <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', textAlign: 'center' }}>{children}</div>
    </div>
  )
}
Ring.displayName = 'SeasonRing'

const FORM_FILL = (pal) => ({ W: pal.accent, L: `${pal.ink}33`, D: `${pal.ink}88`, T: `${pal.ink}88` })
function FormChips({ form = [], pal, size }) {
  const fill = FORM_FILL(pal)
  return (
    <div style={{ display: 'flex', gap: Math.round(size * 0.18), flexShrink: 0 }}>
      {form.map((f, i) => (
        <div key={i} style={{ width: size, height: size, borderRadius: Math.round(size * 0.22), background: fill[f] || `${pal.ink}22`, color: f === 'W' ? readable(pal.primary, pal.accent, '#000') : pal.ink, display: 'grid', placeItems: 'center', fontFamily: MONO, fontWeight: 700, fontSize: Math.round(size * 0.5) }}>{f}</div>
      ))}
    </div>
  )
}
FormChips.displayName = 'SeasonFormChips'

// ── Slides ────────────────────────────────────────────────────────────────

function CoverBody({ s, pal, F, width, glow, parts, team, cfg }) {
  const c = s.club || {}
  const ringSize = pick(F.A, { square: 300, portrait: 360, story: 420 })
  const giant = pick(F.A, { square: 168, portrait: 188, story: 210 })
  const headTop = F.top + pick(F.A, { square: 40, portrait: 70, story: 60 })
  return (
    <>
      <div data-layer="Cover title" style={{ position: 'absolute', left: EDGE, right: EDGE, top: headTop }}>
        <div style={{ fontFamily: MONO, fontSize: 18, letterSpacing: 4, fontWeight: 700, color: pc(parts, 'roundColor', pal.accent) }}>{up(`// ${s.periodText || 'the season so far'}`)}</div>
        {cfg.t1 ? <FitLine size={giant} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 0.84, letterSpacing: -2, marginTop: 18, color: pc(parts, 'title1Color', pal.ink) }}>{up(cfg.t1)}</FitLine> : null}
        {cfg.t2 ? (
          <Hollow color={pc(parts, 'title2Color', readable(pal.accent, pal.primary, pal.ink))} width={3} style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: giant, lineHeight: 0.84, letterSpacing: -2, whiteSpace: 'nowrap' }}>{up(cfg.t2)}</Hollow>
        ) : null}
        <FitLine size={22} style={{ fontFamily: MONO, letterSpacing: 2, marginTop: 18, color: pal.ink, opacity: 0.75 }}>{up(s.scope)}</FitLine>
      </div>
      <div data-layer="Win ring" style={{ position: 'absolute', right: EDGE, bottom: F.bottom + F.footH + pick(F.A, { square: 34, portrait: 80, story: 120 }) }}>
        <Ring size={ringSize} value={(c.win_pct ?? 0) / 100} stroke={Math.round(ringSize * 0.09)} color={pc(parts, 'barColor', pal.accent)} track={`${pal.ink}1f`}>
          <div>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: Math.round(ringSize * 0.3), lineHeight: 0.9, color: pal.ink }}>{c.win_pct ?? '–'}{c.win_pct !== null && c.win_pct !== undefined ? <span style={{ fontSize: Math.round(ringSize * 0.14) }}>%</span> : null}</div>
            <div style={{ fontFamily: MONO, fontSize: Math.round(ringSize * 0.05), letterSpacing: 2, color: pal.ink, opacity: 0.75, marginTop: 6 }}>WIN RATE</div>
          </div>
        </Ring>
      </div>
      <div data-layer="Cover figures" style={{ position: 'absolute', left: EDGE, bottom: F.bottom + F.footH + pick(F.A, { square: 40, portrait: 86, story: 130 }), display: 'flex', flexDirection: 'column', gap: pick(F.A, { square: 14, portrait: 22, story: 28 }), maxWidth: width - EDGE * 2 - ringSize - 30 }}>
        {[['Games', c.games], ['Runs', c.runs], ['Wickets', c.wickets]].map(([k, v]) => (
          <div key={k}>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: pick(F.A, { square: 64, portrait: 74, story: 84 }), lineHeight: 0.9, color: pal.ink }}>{fmt(v || 0)}</div>
            <div style={{ fontFamily: MONO, fontSize: 15, letterSpacing: 3, color: pc(parts, 'statColor', pal.accent), marginTop: 2 }}>{up(k)}</div>
          </div>
        ))}
      </div>
      {s.headline ? (
        <div data-layer="Headline band" style={{ position: 'absolute', left: EDGE, right: EDGE, top: headTop + giant * ((cfg.t1 ? 0.84 : 0) + (cfg.t2 ? 0.84 : 0)) + 110, display: 'flex' }}>
          <div style={{ background: pc(parts, 'bandBg', pal.accent), color: pc(parts, 'bandInk', readable(pal.primary, pal.accent, '#000')), fontFamily: FONT, fontWeight: WEIGHT, fontSize: 30, letterSpacing: 1, padding: '10px 18px', lineHeight: 1.05, maxWidth: '100%', boxSizing: 'border-box' }}>{up(s.headline)}</div>
        </div>
      ) : null}
    </>
  )
}

const TILE_SETS = {
  square: ['games', 'win_pct', 'runs', 'wickets', 'sixes', 'hundreds', 'five_fors', 'catches'],
  portrait: ['games', 'win_pct', 'runs', 'wickets', 'fours', 'sixes', 'fifties', 'hundreds', 'five_fors', 'catches'],
  story: ['games', 'win_pct', 'runs', 'wickets', 'fours', 'sixes', 'fifties', 'hundreds', 'five_fors', 'maidens', 'catches', 'players'],
}
const TILE_LABEL = {
  games: 'Games played', win_pct: 'Win rate', runs: 'Runs scored', wickets: 'Wickets taken', fours: 'Fours', sixes: 'Sixes',
  fifties: 'Fifties', hundreds: 'Hundreds', five_fors: 'Five-wicket hauls', maidens: 'Maidens', catches: 'Catches', players: 'Players used',
}

function NumbersBody({ s, pal, F, width, glow, parts }) {
  const keys = TILE_SETS[F.A] || TILE_SETS.square
  const rows = keys.length / 2
  const gap = 14
  const tileH = (F.bodyH - gap * (rows - 1)) / rows
  const val = (k) => (k === 'players' ? s.players : k === 'win_pct' ? (s.club.win_pct ?? null) : s.club[k])
  return (
    <div data-layer="Number tiles" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: F.bodyH, display: 'grid', gridTemplateColumns: '1fr 1fr', gridAutoRows: tileH, gap }}>
      {keys.map((k, i) => {
        const v = val(k)
        const hero = i < 2
        return (
          <div key={k} style={{ position: 'relative', overflow: 'hidden', borderRadius: 18, padding: '0 22px', display: 'flex', flexDirection: 'column', justifyContent: 'center', boxSizing: 'border-box',
            background: hero ? `linear-gradient(135deg, ${pc(parts, 'barColor', pal.accent)}, ${glow})` : `${pal.ink}0f`, border: hero ? 'none' : `1px solid ${pal.ink}22` }}>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: clamp(Math.round(tileH * 0.5), 34, 110), lineHeight: 0.92, color: hero ? readable(pal.primary, pal.accent, '#000') : pal.ink, whiteSpace: 'nowrap' }}>
              {v === null || v === undefined ? '–' : fmt(v)}{k === 'win_pct' && v !== null && v !== undefined ? '%' : ''}
            </div>
            <div style={{ fontFamily: MONO, fontSize: clamp(Math.round(tileH * 0.11), 12, 18), letterSpacing: 2, marginTop: 6, color: hero ? readable(pal.primary, pal.accent, '#000') : pc(parts, 'statColor', pal.accent), opacity: hero ? 0.85 : 1, whiteSpace: 'nowrap' }}>{up(TILE_LABEL[k])}</div>
          </div>
        )
      })}
    </div>
  )
}

// Every grade the club played in the period: a club with sixteen teams gets
// sixteen rows. Past GRADE_COL_AT the rows go two to a line.
const GRADE_COL_AT = 8
function GradesBody({ s, pal, F, parts }) {
  const list = s.grades
  if (!list.length) return emptyBox(pal, F, 'No games in this period yet')
  const cols = list.length > GRADE_COL_AT ? 2 : 1
  const R = fitRows(Math.ceil(list.length / cols), F.bodyH, cols > 1 ? 10 : 12, 30)
  // Name over its P W L line, sized to the row: the shared floors (20 and 12)
  // are taller than a row at sixteen grades.
  const nameF = clamp(Math.round(R.rowH * 0.36), 14, 56)
  const subF = clamp(Math.round(R.rowH * 0.18), 10, 22)
  const ring = Math.round(R.rowH * 0.8)
  const chips = cols > 1 ? clamp(Math.round(R.rowH * 0.24), 12, 26) : clamp(Math.round(R.rowH * 0.3), 18, 40)
  return (
    <div data-layer="Grade rows" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: F.bodyH, display: 'grid', gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gridAutoRows: R.rowH, gap: R.gap, alignContent: 'start' }}>
      {list.map(g => (
        <div key={g.key} style={{ height: R.rowH, display: 'flex', alignItems: 'center', gap: cols > 1 ? 12 : 20, padding: cols > 1 ? '0 12px' : '0 18px', borderRadius: 16, background: `${pal.ink}0d`, border: `1px solid ${pal.ink}1f`, minWidth: 0, boxSizing: 'border-box' }}>
          <Ring size={ring} value={(g.win_pct ?? 0) / 100} stroke={Math.max(6, Math.round(ring * 0.12))} color={pc(parts, 'barColor', pal.accent)} track={`${pal.ink}22`}>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: Math.round(ring * 0.3), color: pal.ink }}>{g.win_pct ?? '–'}{g.win_pct !== null && g.win_pct !== undefined ? <span style={{ fontSize: Math.round(ring * 0.16) }}>%</span> : null}</div>
          </Ring>
          <div style={{ flex: '1 1 auto', minWidth: 0 }}>
            <FitLine group="grade" size={nameF} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 1, color: pc(parts, 'nameColor', pal.ink) }}>{up(g.name)}</FitLine>
            <div style={{ fontFamily: MONO, fontSize: subF, letterSpacing: 1.5, color: pal.ink, opacity: 0.75, marginTop: 4, whiteSpace: 'nowrap' }}>
              {`P${g.played}  W${g.won}  L${g.lost}${g.drawn ? `  D${g.drawn}` : ''}${g.tied ? `  T${g.tied}` : ''}${g.no_result ? `  NR${g.no_result}` : ''}`}
            </div>
          </div>
          <FormChips form={cols > 1 ? g.form.slice(-3) : g.form} pal={pal} size={chips} />
        </div>
      ))}
    </div>
  )
}

// A leaderboard as bars: the longest is the leader, every bar to scale.
function BarsBody({ rows, pal, F, parts, glow, value, sub, unit, empty }) {
  if (!rows.length) return emptyBox(pal, F, empty)
  const R = fitRows(rows.length, F.bodyH, 12)
  const max = Math.max(1, ...rows.map(value))
  return (
    <div data-layer="Leader bars" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: F.bodyH, display: 'flex', flexDirection: 'column', gap: R.gap }}>
      {rows.map((r, i) => {
        const pct = Math.max(0.04, value(r) / max)
        const lead = i === 0
        return (
          <div key={r.player_id || i} style={{ height: R.rowH, display: 'flex', alignItems: 'center', gap: 16, minWidth: 0 }}>
            <div style={{ width: Math.round(R.rowH * 0.62), flexShrink: 0, fontFamily: MONO, fontWeight: 700, fontSize: R.sub + 4, color: lead ? pc(parts, 'statColor', pal.accent) : pal.ink, opacity: lead ? 1 : 0.6 }}>{String(i + 1).padStart(2, '0')}</div>
            <div style={{ flex: '1 1 auto', minWidth: 0, position: 'relative', height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
              <div style={{ position: 'absolute', left: 0, top: '8%', bottom: '8%', width: `${(pct * 100).toFixed(1)}%`, borderRadius: Math.round(R.rowH * 0.18),
                background: lead ? `linear-gradient(90deg, ${pc(parts, 'barColor', pal.accent)}, ${glow})` : `linear-gradient(90deg, ${pal.ink}2b, ${pal.ink}12)` }} />
              <div style={{ position: 'relative', padding: `0 ${Math.round(R.rowH * 0.22)}px`, minWidth: 0 }}>
                <FitLine group="name" size={R.name} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 1, color: lead ? readable(pal.primary, pal.accent, pal.ink) : pc(parts, 'nameColor', pal.ink) }}>{up(r.name)}</FitLine>
                {sub(r) ? <FitLine group="sub" size={R.sub} style={{ fontFamily: MONO, letterSpacing: 1, marginTop: 3, color: lead ? readable(pal.primary, pal.accent, pal.ink) : pal.ink, opacity: 0.8 }}>{up(sub(r))}</FitLine> : null}
              </div>
            </div>
            <div style={{ flexShrink: 0, textAlign: 'right', minWidth: Math.round(R.fig * 1.4) }}>
              <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: R.fig, lineHeight: 0.9, color: pal.ink, whiteSpace: 'nowrap' }}>{fmt(value(r))}</div>
              {i === 0 ? <div style={{ fontFamily: MONO, fontSize: clamp(R.sub - 2, 11, 16), letterSpacing: 2, color: pc(parts, 'statColor', pal.accent), whiteSpace: 'nowrap' }}>{up(unit)}</div> : null}
            </div>
          </div>
        )
      })}
    </div>
  )
}

// One performance per card: the big figure on the left, who and against whom.
function CardsBody({ rows, pal, F, parts, glow, figure, line, empty }) {
  if (!rows.length) return emptyBox(pal, F, empty)
  const R = fitRows(rows.length, F.bodyH, 12)
  const figW = Math.round(R.fig * 2.9)
  return (
    <div data-layer="Performance cards" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: F.bodyH, display: 'flex', flexDirection: 'column', gap: R.gap }}>
      {rows.map((r, i) => (
        <div key={i} style={{ height: R.rowH, display: 'flex', alignItems: 'stretch', borderRadius: 16, overflow: 'hidden', background: `${pal.ink}0d`, border: `1px solid ${pal.ink}1f`, minWidth: 0 }}>
          <div style={{ width: figW, flexShrink: 0, display: 'grid', placeItems: 'center', background: i === 0 ? `linear-gradient(135deg, ${pc(parts, 'barColor', pal.accent)}, ${glow})` : `${pal.ink}12` }}>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: R.fig, lineHeight: 0.9, color: i === 0 ? readable(pal.primary, pal.accent, '#000') : pal.ink, whiteSpace: 'nowrap' }}>{figure(r)}</div>
          </div>
          <div style={{ flex: '1 1 auto', minWidth: 0, padding: `0 ${Math.round(R.rowH * 0.25)}px`, display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
            <FitLine group="name" size={R.name} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 1, color: pc(parts, 'nameColor', pal.ink) }}>{up(r.name)}</FitLine>
            <FitLine group="sub" size={R.sub} style={{ fontFamily: MONO, letterSpacing: 1, marginTop: 4, color: pal.ink, opacity: 0.75 }}>{up(line(r))}</FitLine>
          </div>
        </div>
      ))}
    </div>
  )
}

function PulseBody({ s, pal, F, parts, glow }) {
  const months = s.months.slice(-8)
  if (!months.length) return emptyBox(pal, F, 'No games in this period yet')
  const maxR = Math.max(1, ...months.map(m => m.runs))
  const maxW = Math.max(1, ...months.map(m => m.wickets))
  const labelH = 64
  const chartH = F.bodyH - labelH - 70
  const best = months.reduce((a, m) => (m.runs > a.runs ? m : a), months[0])
  return (
    <>
      <div data-layer="Pulse summary" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: 60, display: 'flex', gap: 36, alignItems: 'baseline' }}>
        <div style={{ fontFamily: MONO, fontSize: 18, letterSpacing: 2, color: pal.ink, opacity: 0.8 }}>{`BIGGEST MONTH: `}<span style={{ color: pc(parts, 'statColor', pal.accent), fontWeight: 700 }}>{up(monthLabel(best.month))} · {fmt(best.runs)} RUNS</span></div>
      </div>
      <div data-layer="Month chart" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop + 70, height: chartH + labelH, display: 'flex', gap: 18, alignItems: 'flex-end' }}>
        {months.map(m => {
          const h = Math.max(6, Math.round(chartH * 0.82 * m.runs / maxR))
          const dot = Math.round(chartH * 0.82 * m.wickets / maxW)
          const isBest = m === best
          return (
            <div key={m.month} style={{ flex: 1, minWidth: 0, height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', alignItems: 'center', position: 'relative' }}>
              <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: 30, color: pal.ink, marginBottom: 8, whiteSpace: 'nowrap' }}>{fmt(m.runs)}</div>
              <div style={{ width: '100%', height: h, borderRadius: '14px 14px 4px 4px', background: isBest ? `linear-gradient(180deg, ${glow}, ${pc(parts, 'barColor', pal.accent)})` : `${pal.ink}26`, position: 'relative' }}>
                {m.wickets ? (
                  <div style={{ position: 'absolute', left: '50%', bottom: Math.min(h - 10, dot) , transform: 'translate(-50%, 50%)', minWidth: 44, height: 44, borderRadius: 22, background: pal.primary, border: `3px solid ${pc(parts, 'statColor', pal.accent)}`, display: 'grid', placeItems: 'center', fontFamily: MONO, fontWeight: 700, fontSize: 16, color: pal.ink, boxSizing: 'border-box', padding: '0 6px' }}>{m.wickets}</div>
                ) : null}
              </div>
              <div style={{ height: labelH, display: 'grid', placeItems: 'center', fontFamily: MONO, fontSize: 18, letterSpacing: 2, color: pal.ink, opacity: 0.8 }}>{up(monthLabel(m.month))}</div>
            </div>
          )
        })}
      </div>
      <div data-layer="Chart key" style={{ position: 'absolute', right: EDGE, top: F.bodyTop + 4, display: 'flex', gap: 18, fontFamily: MONO, fontSize: 14, letterSpacing: 1.5, color: pal.ink, opacity: 0.8 }}>
        <span>▮ RUNS</span><span style={{ color: pc(parts, 'statColor', pal.accent) }}>● WICKETS</span>
      </div>
    </>
  )
}

function StarBody({ s, pal, F, width, parts, glow }) {
  const p = s.star
  if (!p) return emptyBox(pal, F, 'No player figures in this period yet')
  const ring = pick(F.A, { square: 220, portrait: 250, story: 290 })
  const nameSize = pick(F.A, { square: 110, portrait: 124, story: 140 })
  const tiles = [
    ['Runs', fmt(p.runs)], ['Average', p.average ?? '–'], ['Best score', p.hs ?? '–'],
    ['Wickets', fmt(p.wickets)], ['Best bowling', p.best ?? '–'], ['Dismissals', fmt(p.dismissals)],
  ]
  const tileTop = F.bodyTop + nameSize * 1.9 + ring + 40
  return (
    <>
      <div data-layer="Player name" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop }}>
        <FitLine size={Math.round(nameSize * 0.5)} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 0.95, color: pal.ink, opacity: 0.85 }}>{up(p.first)}</FitLine>
        <FitLine size={nameSize} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 0.9, letterSpacing: -1, color: pc(parts, 'title2Color', readable(pal.accent, pal.primary, pal.ink)) }}>{up(p.last)}</FitLine>
      </div>
      <div data-layer="Share rings" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop + nameSize * 1.6, display: 'flex', gap: 40, alignItems: 'center' }}>
        {[['Of the club’s runs', p.runShare], ['Of the club’s wickets', p.wicketShare]].map(([label, v]) => (
          <div key={label} style={{ display: 'flex', alignItems: 'center', gap: 18, minWidth: 0 }}>
            <Ring size={ring} value={v} stroke={Math.round(ring * 0.1)} color={pc(parts, 'barColor', pal.accent)} track={`${pal.ink}1f`}>
              <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: Math.round(ring * 0.3), color: pal.ink, lineHeight: 0.9 }}>{Math.round((v || 0) * 100)}<span style={{ fontSize: Math.round(ring * 0.15) }}>%</span></div>
            </Ring>
            <div style={{ fontFamily: MONO, fontSize: 16, letterSpacing: 2, color: pal.ink, opacity: 0.8, maxWidth: 140 }}>{up(label)}</div>
          </div>
        ))}
      </div>
      <div data-layer="Player figures" style={{ position: 'absolute', left: EDGE, right: EDGE, top: tileTop, bottom: F.bottom + F.footH + 20, display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 12 }}>
        {tiles.map(([k, v], i) => (
          <div key={k} style={{ borderRadius: 14, background: i === 0 ? `linear-gradient(135deg, ${pc(parts, 'barColor', pal.accent)}, ${glow})` : `${pal.ink}0f`, display: 'flex', flexDirection: 'column', justifyContent: 'center', padding: '0 16px', minHeight: 0 }}>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: 52, lineHeight: 0.95, color: i === 0 ? readable(pal.primary, pal.accent, '#000') : pal.ink, whiteSpace: 'nowrap' }}>{v}</div>
            <div style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 2, color: i === 0 ? readable(pal.primary, pal.accent, '#000') : pc(parts, 'statColor', pal.accent), whiteSpace: 'nowrap' }}>{up(k)}</div>
          </div>
        ))}
      </div>
    </>
  )
}

function MilestonesBody({ s, pal, F, parts, glow }) {
  const rows = s.milestones
  if (!rows.length) return emptyBox(pal, F, 'No career milestones in this period yet')
  const R = fitRows(rows.length, F.bodyH, 12)
  return (
    <div data-layer="Milestone rows" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: F.bodyH, display: 'flex', flexDirection: 'column', gap: R.gap }}>
      {rows.map((m, i) => {
        const t = milestoneText(m)
        return (
          <div key={i} style={{ height: R.rowH, display: 'flex', alignItems: 'center', gap: 22, padding: `0 ${Math.round(R.rowH * 0.25)}px`, borderRadius: 16, background: `${pal.ink}0d`, borderLeft: `8px solid ${pc(parts, 'barColor', pal.accent)}`, minWidth: 0, boxSizing: 'border-box' }}>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: R.fig, lineHeight: 0.9, color: pc(parts, 'statColor', readable(pal.accent, pal.primary, pal.ink)), whiteSpace: 'nowrap', flexShrink: 0 }}>{t.value}</div>
            <div style={{ flex: '1 1 auto', minWidth: 0 }}>
              <FitLine group="name" size={R.name} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 1, color: pc(parts, 'nameColor', pal.ink) }}>{up(m.name)}</FitLine>
              <FitLine group="sub" size={R.sub} style={{ fontFamily: MONO, letterSpacing: 1, marginTop: 4, color: pal.ink, opacity: 0.75 }}>{up(`${t.unit} · ${dayText(m.date)}`)}</FitLine>
            </div>
          </div>
        )
      })}
    </div>
  )
}


// ── Second looks ──────────────────────────────────────────────────────────

// Cover, three big numbers: the title small at the top, then games, runs and
// wickets each across the full width with a rule between.
function CoverFiguresBody({ s, pal, F, width, glow, parts, cfg }) {
  const c = s.club || {}
  const titleSize = pick(F.A, { square: 96, portrait: 110, story: 124 })
  const top = F.top + pick(F.A, { square: 40, portrait: 60, story: 50 })
  const figTop = top + titleSize * 0.9 + 70 + (s.headline ? 70 : 0)
  const figBottom = F.bottom + F.footH + pick(F.A, { square: 26, portrait: 40, story: 60 })
  const items = [['Games', c.games, c.win_pct !== null && c.win_pct !== undefined ? `${c.win_pct}% won` : ''], ['Runs', c.runs, c.hundreds ? `${c.hundreds} hundreds` : `${fmt(c.sixes || 0)} sixes`], ['Wickets', c.wickets, c.five_fors ? `${c.five_fors} five-fors` : `${fmt(c.maidens || 0)} maidens`]]
  return (
    <>
      <div data-layer="Cover title" style={{ position: 'absolute', left: EDGE, right: EDGE, top }}>
        <div style={{ fontFamily: MONO, fontSize: 18, letterSpacing: 4, fontWeight: 700, color: pc(parts, 'roundColor', pal.accent) }}>{up(`// ${s.periodText || 'the season so far'}  ·  ${s.scope}`)}</div>
        <FitLine size={titleSize} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 0.9, letterSpacing: -1, marginTop: 14, color: pc(parts, 'title1Color', pal.ink) }}>
          {up(cfg.t1)}{cfg.t2 ? <span style={{ color: pc(parts, 'title2Color', readable(pal.accent, pal.primary, pal.ink)) }}>{`${cfg.t1 ? ' ' : ''}${up(cfg.t2)}`}</span> : null}
        </FitLine>
        {s.headline ? (
          <div data-layer="Headline band" style={{ display: 'flex', marginTop: 18 }}>
            <div style={{ background: pc(parts, 'bandBg', pal.accent), color: readable(pal.primary, pal.accent, '#000'), fontFamily: FONT, fontWeight: WEIGHT, fontSize: 28, letterSpacing: 1, padding: '8px 16px', lineHeight: 1.05, maxWidth: '100%', boxSizing: 'border-box' }}>{up(s.headline)}</div>
          </div>
        ) : null}
      </div>
      <div data-layer="Big numbers" style={{ position: 'absolute', left: EDGE, right: EDGE, top: figTop, bottom: figBottom, display: 'flex', flexDirection: 'column' }}>
        {items.map(([k, v, note], i) => (
          <div key={k} style={{ flex: 1, minHeight: 0, display: 'flex', alignItems: 'center', gap: 24, borderTop: i ? `2px solid ${pal.ink}22` : 'none' }}>
            <div style={{ flex: '1 1 auto', minWidth: 0 }}>
              <FitLine size={pick(F.A, { square: 150, portrait: 180, story: 220 })} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 0.86, letterSpacing: -2, color: i === 1 ? pc(parts, 'barColor', pal.accent) : pal.ink }}>{fmt(v || 0)}</FitLine>
            </div>
            <div style={{ flexShrink: 0, textAlign: 'right' }}>
              <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: 40, lineHeight: 1, color: pal.ink }}>{up(k)}</div>
              {note ? <div style={{ fontFamily: MONO, fontSize: 16, letterSpacing: 2, marginTop: 6, color: pc(parts, 'statColor', pal.accent), whiteSpace: 'nowrap' }}>{up(note)}</div> : null}
            </div>
          </div>
        ))}
      </div>
    </>
  )
}

// By the numbers, one big number: runs as the hero, the rest in a strip.
function NumbersHeroBody({ s, pal, F, parts, glow }) {
  const c = s.club || {}
  const heroH = Math.round(F.bodyH * 0.5)
  const rest = [['Games', c.games], ['Win rate', c.win_pct === null || c.win_pct === undefined ? '–' : `${c.win_pct}%`], ['Wickets', c.wickets], ['Hundreds', c.hundreds], ['Five-fors', c.five_fors], ['Catches', c.catches]]
  const gap = 12
  const cellH = (F.bodyH - heroH - 24 - gap) / 2
  return (
    <>
      <div data-layer="Hero number" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: heroH, borderRadius: 22, overflow: 'hidden', background: `linear-gradient(135deg, ${pc(parts, 'barColor', pal.accent)}, ${glow})`, display: 'flex', flexDirection: 'column', justifyContent: 'center', padding: '0 34px', boxSizing: 'border-box' }}>
        <div style={{ fontFamily: MONO, fontSize: 18, letterSpacing: 3, fontWeight: 700, color: readable(pal.primary, pal.accent, '#000'), opacity: 0.85 }}>RUNS SCORED</div>
        <FitLine size={Math.round(heroH * 0.62)} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 0.86, letterSpacing: -3, color: readable(pal.primary, pal.accent, '#000') }}>{fmt(c.runs || 0)}</FitLine>
        <div style={{ fontFamily: MONO, fontSize: 18, letterSpacing: 2, color: readable(pal.primary, pal.accent, '#000'), opacity: 0.85, whiteSpace: 'nowrap' }}>{up(`${fmt(c.fours || 0)} fours · ${fmt(c.sixes || 0)} sixes · ${fmt(c.fifties || 0)} fifties`)}</div>
      </div>
      <div data-layer="Number tiles" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop + heroH + 24, height: F.bodyH - heroH - 24, display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gridAutoRows: cellH, gap }}>
        {rest.map(([k, v]) => (
          <div key={k} style={{ borderLeft: `4px solid ${pc(parts, 'barColor', pal.accent)}`, padding: '0 16px', display: 'flex', flexDirection: 'column', justifyContent: 'center', minWidth: 0 }}>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: clamp(Math.round(cellH * 0.5), 32, 96), lineHeight: 0.92, color: pal.ink, whiteSpace: 'nowrap' }}>{typeof v === 'number' ? fmt(v) : (v ?? '–')}</div>
            <div style={{ fontFamily: MONO, fontSize: clamp(Math.round(cellH * 0.12), 12, 18), letterSpacing: 2, color: pc(parts, 'statColor', pal.accent), whiteSpace: 'nowrap' }}>{up(k)}</div>
          </div>
        ))}
      </div>
    </>
  )
}

// Results by grade as a ladder table: P W L D/NR and a win-rate bar.
function GradesTableBody({ s, pal, F, parts, glow }) {
  const list = s.grades
  if (!list.length) return emptyBox(pal, F, 'No games in this period yet')
  const headH = 40
  const many = list.length > 10
  const R = fitRows(list.length, F.bodyH - headH - 8, many ? 3 : 8, 24)
  const num = clamp(Math.round(R.rowH * (many ? 0.5 : 0.42)), 16, 52)
  const nameT = many ? clamp(Math.round(R.rowH * 0.55), 14, 40) : R.name
  const col = Math.round(num * 1.5)
  const barW = Math.max(150, Math.round(num * 4.2))
  const cell = { width: col, flexShrink: 0, textAlign: 'center', whiteSpace: 'nowrap' }
  return (
    <div data-layer="Grade rows" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: F.bodyH, display: 'flex', flexDirection: 'column', gap: R.gap }}>
      <div style={{ height: headH, display: 'flex', alignItems: 'center', gap: 10, padding: '0 18px', fontFamily: MONO, fontSize: 15, letterSpacing: 2, color: pc(parts, 'statColor', pal.accent), borderBottom: `2px solid ${pal.ink}33` }}>
        <div style={{ flex: '1 1 auto' }}>GRADE</div>
        <div style={cell}>P</div><div style={cell}>W</div><div style={cell}>L</div><div style={cell}>D/NR</div>
        <div style={{ width: barW, flexShrink: 0, textAlign: 'right', whiteSpace: 'nowrap' }}>WIN RATE</div>
      </div>
      {list.map((g, i) => (
        <div key={g.key} style={{ height: R.rowH, display: 'flex', alignItems: 'center', gap: 10, padding: '0 18px', borderRadius: 12, background: i % 2 ? 'transparent' : `${pal.ink}0b`, minWidth: 0, boxSizing: 'border-box' }}>
          <div style={{ flex: '1 1 auto', minWidth: 0 }}>
            <FitLine group="grade" size={nameT} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 1, color: pc(parts, 'nameColor', pal.ink) }}>{up(g.name)}</FitLine>
          </div>
          {[g.played, g.won, g.lost, (g.drawn || 0) + (g.tied || 0) + (g.no_result || 0)].map((v, k) => (
            <div key={k} style={{ ...cell, fontFamily: FONT, fontWeight: WEIGHT, fontSize: num, lineHeight: 1, color: k === 1 ? pc(parts, 'statColor', pal.accent) : pal.ink }}>{v}</div>
          ))}
          <div style={{ width: barW, flexShrink: 0, display: 'flex', alignItems: 'center', gap: 10 }}>
            <div style={{ flex: 1, height: Math.round(num * 0.36), borderRadius: 99, background: `${pal.ink}1f`, overflow: 'hidden' }}>
              <div style={{ width: `${clamp(g.win_pct ?? 0, 0, 100)}%`, height: '100%', borderRadius: 99, background: `linear-gradient(90deg, ${pc(parts, 'barColor', pal.accent)}, ${glow})` }} />
            </div>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: Math.round(num * 0.8), color: pal.ink, minWidth: Math.round(num * 1.7), textAlign: 'right', whiteSpace: 'nowrap' }}>{g.win_pct === null || g.win_pct === undefined ? '–' : `${g.win_pct}%`}</div>
          </div>
        </div>
      ))}
    </div>
  )
}

// A podium for any list: first, second and third as steps, the rest below.
function PodiumBody({ rows, pal, F, parts, glow, figure, sub, unit, empty }) {
  if (!rows.length) return emptyBox(pal, F, empty)
  const podium = rows.slice(0, 3)
  const rest = rows.slice(3)
  const podH = rest.length ? Math.round(F.bodyH * (rest.length > 4 ? 0.56 : 0.64)) : F.bodyH
  const order = podium.length === 3 ? [1, 0, 2] : podium.length === 2 ? [1, 0] : [0]
  const steps = [1, 0.78, 0.62]
  const gap = 16
  const restRows = Math.ceil(rest.length / 2)
  const R = restRows ? fitRows(restRows, F.bodyH - podH - 24, 10) : null
  return (
    <>
      <div data-layer="Podium" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: podH, display: 'flex', alignItems: 'flex-end', gap }}>
        {order.map(i => {
          const r = podium[i]
          const blockH = Math.round(podH * 0.62 * steps[i])
          const lead = i === 0
          return (
            <div key={i} style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', height: '100%' }}>
              <div style={{ textAlign: 'center', padding: '0 6px', marginBottom: 12 }}>
                <FitLine group="podname" size={lead ? 40 : 32} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 1, color: pc(parts, 'nameColor', pal.ink), textAlign: 'center' }}>{up(r.name)}</FitLine>
                <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: lead ? clamp(Math.round(podH * 0.2), 60, 140) : clamp(Math.round(podH * 0.15), 46, 104), lineHeight: 0.95, color: lead ? pc(parts, 'statColor', readable(pal.accent, pal.primary, pal.ink)) : pal.ink, whiteSpace: 'nowrap', marginTop: 6 }}>{figure(r)}</div>
                {sub(r) ? <FitLine group="podsub" size={16} style={{ fontFamily: MONO, letterSpacing: 1, color: pal.ink, opacity: 0.75, textAlign: 'center', marginTop: 4 }}>{up(sub(r))}</FitLine> : null}
              </div>
              <div style={{ height: blockH, borderRadius: '18px 18px 0 0', background: lead ? `linear-gradient(180deg, ${glow}, ${pc(parts, 'barColor', pal.accent)})` : `linear-gradient(180deg, ${pal.ink}30, ${pal.ink}10)`, display: 'grid', placeItems: 'center' }}>
                <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: Math.round(blockH * 0.5), lineHeight: 1, color: lead ? readable(pal.primary, pal.accent, '#000') : pal.ink, opacity: lead ? 1 : 0.7 }}>{i + 1}</div>
              </div>
            </div>
          )
        })}
      </div>
      {R ? (
        <div data-layer="Leader bars" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop + podH + 24, height: F.bodyH - podH - 24, display: 'grid', gridTemplateColumns: '1fr 1fr', gridAutoRows: R.rowH, columnGap: 24, rowGap: R.gap, gridAutoFlow: 'column', gridTemplateRows: `repeat(${restRows}, ${R.rowH}px)` }}>
          {rest.map((r, k) => (
            <div key={k} style={{ display: 'flex', alignItems: 'center', gap: 12, minWidth: 0, borderBottom: `1px solid ${pal.ink}22` }}>
              <div style={{ fontFamily: MONO, fontWeight: 700, fontSize: clamp(R.sub + 2, 13, 20), color: pal.ink, opacity: 0.6, flexShrink: 0 }}>{String(k + 4).padStart(2, '0')}</div>
              <div style={{ flex: '1 1 auto', minWidth: 0 }}>
                <FitLine group="restname" size={clamp(Math.round(R.rowH * 0.42), 18, 34)} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 1, color: pc(parts, 'nameColor', pal.ink) }}>{up(r.name)}</FitLine>
              </div>
              <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: clamp(Math.round(R.rowH * 0.5), 20, 44), color: pal.ink, whiteSpace: 'nowrap', flexShrink: 0 }}>{figure(r)}</div>
            </div>
          ))}
        </div>
      ) : null}
      {unit ? <div data-layer="Unit" style={{ position: 'absolute', right: EDGE, top: F.bodyTop - 4, fontFamily: MONO, fontSize: 14, letterSpacing: 2, color: pc(parts, 'statColor', pal.accent) }}>{up(unit)}</div> : null}
    </>
  )
}

// Season pulse as a line: runs as a filled line, wickets as a second, dashed.
function PulseLineBody({ s, pal, F, width, parts, glow }) {
  const months = s.months.slice(-12)
  if (!months.length) return emptyBox(pal, F, 'No games in this period yet')
  const W = width - EDGE * 2
  const labelH = 54
  const top = 110
  const H = F.bodyH - top - labelH
  const maxR = Math.max(1, ...months.map(m => m.runs))
  const maxW = Math.max(1, ...months.map(m => m.wickets))
  const n = months.length
  const x = (i) => (n === 1 ? W / 2 : 40 + (i * (W - 80)) / (n - 1))
  const yR = (v) => H - (H * 0.86 * v) / maxR
  const yW = (v) => H - (H * 0.86 * v) / maxW
  const line = months.map((m, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${yR(m.runs).toFixed(1)}`).join(' ')
  const area = `${line} L${x(n - 1).toFixed(1)},${H} L${x(0).toFixed(1)},${H} Z`
  const wline = months.map((m, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${yW(m.wickets).toFixed(1)}`).join(' ')
  const best = months.reduce((a, m) => (m.runs > a.runs ? m : a), months[0])
  const stroke = pc(parts, 'barColor', pal.accent)
  const gid = 'srpulse'
  return (
    <>
      <div data-layer="Pulse summary" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, display: 'flex', gap: 40 }}>
        {[['Runs', s.club.runs], ['Wickets', s.club.wickets], ['Best month', `${monthLabel(best.month)}`]].map(([k, v]) => (
          <div key={k}>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: 54, lineHeight: 0.9, color: pal.ink, whiteSpace: 'nowrap' }}>{typeof v === 'number' ? fmt(v) : up(v)}</div>
            <div style={{ fontFamily: MONO, fontSize: 14, letterSpacing: 2, color: pc(parts, 'statColor', pal.accent) }}>{up(k)}</div>
          </div>
        ))}
      </div>
      <div data-layer="Month chart" style={{ position: 'absolute', left: EDGE, top: F.bodyTop + top, width: W, height: H + labelH }}>
        <svg width={W} height={H} style={{ display: 'block', overflow: 'visible' }}>
          <defs>
            <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={stroke} stopOpacity="0.55" />
              <stop offset="100%" stopColor={stroke} stopOpacity="0" />
            </linearGradient>
          </defs>
          {[0.25, 0.5, 0.75, 1].map(t => <line key={t} x1="0" x2={W} y1={H - H * 0.86 * t} y2={H - H * 0.86 * t} stroke={pal.ink} strokeOpacity="0.12" strokeWidth="1" />)}
          <path d={area} fill={`url(#${gid})`} />
          <path d={line} fill="none" stroke={stroke} strokeWidth="6" strokeLinejoin="round" strokeLinecap="round" />
          <path d={wline} fill="none" stroke={pal.ink} strokeOpacity="0.7" strokeWidth="3" strokeDasharray="10 10" strokeLinejoin="round" />
          {months.map((m, i) => <circle key={m.month} cx={x(i)} cy={yR(m.runs)} r={m === best ? 14 : 9} fill={pal.primary} stroke={stroke} strokeWidth="5" />)}
        </svg>
        {months.map((m, i) => (
          <div key={m.month} style={{ position: 'absolute', left: x(i), top: yR(m.runs) - 56, transform: 'translateX(-50%)', fontFamily: FONT, fontWeight: WEIGHT, fontSize: n > 8 ? 22 : 30, color: pal.ink, whiteSpace: 'nowrap' }}>{fmt(m.runs)}</div>
        ))}
        {months.map((m, i) => (
          <div key={`l${m.month}`} style={{ position: 'absolute', left: x(i), top: H + 14, transform: 'translateX(-50%)', fontFamily: MONO, fontSize: 18, letterSpacing: 2, color: pal.ink, opacity: 0.8, whiteSpace: 'nowrap' }}>{up(monthLabel(m.month))}</div>
        ))}
      </div>
      <div data-layer="Chart key" style={{ position: 'absolute', right: EDGE, top: F.bodyTop + 8, display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 6, fontFamily: MONO, fontSize: 14, letterSpacing: 1.5, color: pal.ink, opacity: 0.85 }}>
        <span style={{ color: stroke }}>━ RUNS</span><span>┅ WICKETS</span>
      </div>
    </>
  )
}

// The standout player as a stat wall: the name huge, then the figures with no boxes.
function StarWallBody({ s, pal, F, width, parts, glow }) {
  const p = s.star
  if (!p) return emptyBox(pal, F, 'No player figures in this period yet')
  const nameSize = pick(F.A, { square: 150, portrait: 170, story: 190 })
  const cells = [
    ['Runs', fmt(p.runs)], ['Wickets', fmt(p.wickets)], ['Dismissals', fmt(p.dismissals)],
    ['Average', p.average ?? '–'], ['Best score', p.hs ?? '–'], ['Best bowling', p.best ?? '–'],
  ]
  const wallTop = F.bodyTop + nameSize * 1.45 + 60
  return (
    <>
      <div data-layer="Player name" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop }}>
        <FitLine size={Math.round(nameSize * 0.42)} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 0.95, color: pal.ink, opacity: 0.85 }}>{up(p.first)}</FitLine>
        <FitLine size={nameSize} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 0.88, letterSpacing: -2, color: pc(parts, 'title2Color', readable(pal.accent, pal.primary, pal.ink)) }}>{up(p.last)}</FitLine>
        <div style={{ fontFamily: MONO, fontSize: 18, letterSpacing: 2, color: pal.ink, opacity: 0.8, marginTop: 14, whiteSpace: 'nowrap' }}>{up(`${Math.round((p.runShare || 0) * 100)}% of the club's runs · ${Math.round((p.wicketShare || 0) * 100)}% of its wickets`)}</div>
      </div>
      <div data-layer="Player figures" style={{ position: 'absolute', left: EDGE, right: EDGE, top: wallTop, bottom: F.bottom + F.footH + 24, display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gridTemplateRows: 'auto auto', alignContent: 'start', rowGap: pick(F.A, { square: 28, portrait: 44, story: 64 }) }}>
        {cells.map(([k, v], i) => (
          <div key={k} style={{ borderTop: `3px solid ${i < 3 ? pc(parts, 'barColor', pal.accent) : `${pal.ink}33`}`, padding: '14px 10px 0 0', minWidth: 0, minHeight: 0 }}>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: pick(F.A, { square: 76, portrait: 92, story: 108 }), lineHeight: 0.9, color: pal.ink, whiteSpace: 'nowrap' }}>{v}</div>
            <div style={{ fontFamily: MONO, fontSize: 14, letterSpacing: 2, color: pc(parts, 'statColor', pal.accent), marginTop: 6, whiteSpace: 'nowrap' }}>{up(k)}</div>
          </div>
        ))}
      </div>
    </>
  )
}

// Milestones as a two-column grid of cards.
function MilestonesGridBody({ s, pal, F, parts, glow }) {
  const rows = s.milestones
  if (!rows.length) return emptyBox(pal, F, 'No career milestones in this period yet')
  const lines = Math.ceil(rows.length / 2)
  const R = fitRows(lines, F.bodyH, 14)
  return (
    <div data-layer="Milestone rows" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: F.bodyH, display: 'grid', gridTemplateColumns: '1fr 1fr', gridTemplateRows: `repeat(${lines}, ${R.rowH}px)`, gap: R.gap }}>
      {rows.map((m, i) => {
        const t = milestoneText(m)
        const lead = i === 0
        return (
          <div key={i} style={{ borderRadius: 18, padding: `0 ${Math.round(R.rowH * 0.16)}px`, display: 'flex', flexDirection: 'column', justifyContent: 'center', minWidth: 0, boxSizing: 'border-box',
            background: lead ? `linear-gradient(135deg, ${pc(parts, 'barColor', pal.accent)}, ${glow})` : `${pal.ink}0f`, border: lead ? 'none' : `1px solid ${pal.ink}22` }}>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: clamp(Math.round(R.rowH * 0.36), 30, 110), lineHeight: 0.9, color: lead ? readable(pal.primary, pal.accent, '#000') : pc(parts, 'statColor', readable(pal.accent, pal.primary, pal.ink)), whiteSpace: 'nowrap' }}>{t.value}</div>
            <FitLine group="msunit" size={clamp(Math.round(R.rowH * 0.1), 12, 20)} style={{ fontFamily: MONO, letterSpacing: 1.5, color: lead ? readable(pal.primary, pal.accent, '#000') : pal.ink, opacity: 0.8, marginTop: 4 }}>{up(`${t.unit} · ${dayText(m.date)}`)}</FitLine>
            <FitLine group="msname" size={clamp(Math.round(R.rowH * 0.2), 18, 52)} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 1, marginTop: 6, color: lead ? readable(pal.primary, pal.accent, '#000') : pc(parts, 'nameColor', pal.ink) }}>{up(m.name)}</FitLine>
          </div>
        )
      })}
    </div>
  )
}

// ── The layout ────────────────────────────────────────────────────────────
// The heading and look of one slide: the club's own (season.slides) or the default.
function slideCfg(s, key) {
  const own = (s.slides || {})[key] || {}
  const [d1, d2] = defaultTitle(key, s.period)
  return { look: lookOf(key, own.look), t1: typeof own.t1 === 'string' ? own.t1 : d1, t2: typeof own.t2 === 'string' ? own.t2 : d2 }
}

export function SeasonReview({ palette: pal = {}, width = 1080, height = 1080, team = {}, season = {}, slide, templateId, page = 0, pages = 1, parts }) {
  const look = usePostLook()
  const key = slide || slideOf(templateId).key
  const F = frame(width, height)
  const glow = glowColor(pal, mix)
  const s = { scope: '', periodText: '', club: {}, grades: [], batting: [], bowling: [], fielding: [], knocks: [], spells: [], milestones: [], months: [], ...season }
  const cfg = slideCfg(s, key)
  const { t1, t2, look: lk } = cfg
  const common = { s, pal, F, width, height, glow, parts, team, cfg }
  const LIST = {
    batting: { rows: s.batting, value: r => r.runs, unit: 'runs', empty: 'No runs in this period yet',
      sub: r => [`${r.innings} inns`, r.average !== null && r.average !== undefined ? `avg ${r.average}` : 'no outs', `hs ${r.hs}${r.hs_not_out ? '*' : ''}`].join(' · ') },
    bowling: { rows: s.bowling, value: r => r.wickets, unit: 'wickets', empty: 'No wickets in this period yet',
      sub: r => [`${r.overs} ov`, r.average !== null && r.average !== undefined ? `avg ${r.average}` : null, r.best ? `best ${r.best}` : null].filter(Boolean).join(' · ') },
    fielding: { rows: s.fielding, value: r => r.dismissals, unit: 'dismissals', empty: 'No catches in this period yet',
      sub: r => [`${r.catches} ct`, r.stumpings ? `${r.stumpings} st` : null, r.run_outs ? `${r.run_outs} ro` : null].filter(Boolean).join(' · ') },
    knocks: { rows: s.knocks, empty: 'No innings in this period yet',
      figure: r => `${r.runs}${r.not_out ? '*' : ''}`, line: r => [r.balls ? `${r.balls} balls` : null, r.opp ? `v ${r.opp}` : null, r.grade, dayText(r.date)].filter(Boolean).join(' · ') },
    spells: { rows: s.spells, empty: 'No wickets in this period yet',
      figure: r => `${r.wickets}/${r.runs}`, line: r => [r.overs ? `${r.overs} ov` : null, r.opp ? `v ${r.opp}` : null, r.grade, dayText(r.date)].filter(Boolean).join(' · ') },
  }
  let body
  if (LIST[key]) {
    const L = LIST[key]
    const figure = L.figure || (r => fmt(L.value(r)))
    if (lk === 'podium') body = PodiumBody({ ...common, ...L, figure, sub: L.sub || L.line })
    else if (L.figure) body = CardsBody({ ...common, ...L })
    else body = BarsBody({ ...common, ...L })
  } else {
    switch (key) {
      case 'cover': body = lk === 'figures' ? CoverFiguresBody(common) : CoverBody(common); break
      case 'numbers': body = lk === 'hero' ? NumbersHeroBody(common) : NumbersBody(common); break
      case 'grades': body = lk === 'table' ? GradesTableBody(common) : GradesBody(common); break
      case 'pulse': body = lk === 'line' ? PulseLineBody(common) : PulseBody(common); break
      case 'star': body = lk === 'wall' ? StarWallBody(common) : StarBody(common); break
      case 'milestones': body = lk === 'grid' ? MilestonesGridBody(common) : MilestonesBody(common); break
      default: body = null
    }
  }
  return (
    <LayerRoot style={{ width, height, position: 'relative', overflow: 'hidden', background: pal.primary, color: pal.ink, fontFamily: BODY }}>
      {backdrop({ pal, width, height, glow, look })}
      <Halftone color={pal.ink} opacity={0.05} size={10} />
      {key === 'cover' ? null : masthead({ pal, F, width, title1: t1, title2: t2, season: s, page, pages, parts })}
      {key === 'cover' && pages > 1 ? (
        <div data-layer="Swipe" style={{ position: 'absolute', right: EDGE, top: F.top + 4, fontFamily: MONO, fontSize: 16, letterSpacing: 3, color: pal.ink, opacity: 0.8 }}>{`SWIPE  →  ${pages - 1} MORE`}</div>
      ) : null}
      {body}
      {footer({ pal, F, width, height, team, parts })}
      <Grain opacity={0.25} id="sr-g" />
    </LayerRoot>
  )
}
SeasonReview.displayName = 'SeasonReview'

// One registry component per slide, so each has its own tile, layers and parts.
const byId = {}
for (const sl of SLIDES) {
  const C = (props) => <SeasonReview {...props} templateId={sl.id} />
  C.displayName = `SeasonReview${sl.id}`
  byId[sl.id] = C
}
export const SEASON_COMPONENTS = byId

const P_HEAD = 'Heading'
const P_BODY = 'Figures'
// Each slide lists only the colours it draws: a control that changes nothing is a bug report waiting.
const NAMED = new Set(['grades', 'batting', 'bowling', 'fielding', 'knocks', 'spells', 'milestones'])
// bandBg: the cover's headline band (both cover looks).
const parts = (key) => [
  colorPart('roundColor', 'Small lines (labels)', P_HEAD, (p) => p.accent),
  colorPart('title1Color', 'Heading', P_HEAD, (p) => p.ink),
  colorPart('title2Color', 'Second half of the heading', P_HEAD, (p) => p.accent),
  NAMED.has(key) ? colorPart('nameColor', 'Player and grade names', P_BODY, (p) => p.ink) : null,
  colorPart('statColor', 'Figure labels', P_BODY, (p) => p.accent),
  colorPart('barColor', 'Bars, rings and highlights', P_BODY, (p) => p.accent),
  key === 'cover' ? colorPart('bandBg', 'Headline band', P_BODY, (p) => p.accent) : null,
  colorPart('ruleColor', 'Footer line', 'Footer', (p) => p.ink),
].filter(Boolean)
registerParts(Object.fromEntries(SLIDE_IDS.map(id => [id, parts(slideOf(id).key)])))

export const SPONSOR_SLOTS = Object.fromEntries(SLIDE_IDS.map(id => [id, slotSR]))
export { slideByKey }
