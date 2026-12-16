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
// Charts are plain divs and SVG strokes (no filters, no backdrop-filter), which the
// PNG export paints exactly as the canvas does.
import { GrainSVG as Grain, Halftone, ClubLogo } from './cricket-templates'
import { aspectOf, pick, grow } from './postAspect'
import { LayerRoot } from './postLayers'
import { usePostLook } from './postLook'
import { pc, registerParts, colorPart } from './layoutParts'
import { FitLine } from './kit'
import { EDGE } from './postTokens'
import { FONT, WEIGHT, MONO, readable } from './design-templates'
import { glowColor } from './card-kit'
import { SLIDES, SLIDE_IDS, slideOf, slideByKey, fmt, monthLabel, dayText, milestoneText } from './seasonReviewPost'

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
function fitRows(n, h, gap = 10) {
  const rowH = Math.max(36, (h - gap * Math.max(0, n - 1)) / Math.max(1, n))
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
      <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: big, lineHeight: 0.9, letterSpacing: -1, marginTop: 10, color: pc(parts, 'title1Color', pal.ink), whiteSpace: 'nowrap', overflow: 'hidden' }}>
        {up(title1)}{title2 ? <span style={{ color: pc(parts, 'title2Color', readable(pal.accent, pal.primary, pal.ink)) }}>{` ${up(title2)}`}</span> : null}
      </div>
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

function CoverBody({ s, pal, F, width, glow, parts, team }) {
  const c = s.club || {}
  const ringSize = pick(F.A, { square: 300, portrait: 360, story: 420 })
  const giant = pick(F.A, { square: 168, portrait: 188, story: 210 })
  const headTop = F.top + pick(F.A, { square: 40, portrait: 70, story: 60 })
  return (
    <>
      <div data-layer="Cover title" style={{ position: 'absolute', left: EDGE, right: EDGE, top: headTop }}>
        <div style={{ fontFamily: MONO, fontSize: 18, letterSpacing: 4, fontWeight: 700, color: pc(parts, 'roundColor', pal.accent) }}>{up(`// ${s.periodText || 'the season so far'}`)}</div>
        <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: giant, lineHeight: 0.84, letterSpacing: -2, marginTop: 18, color: pc(parts, 'title1Color', pal.ink) }}>{up(s.title || 'Mid season')}</div>
        <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: giant, lineHeight: 0.84, letterSpacing: -2, color: 'transparent', WebkitTextStroke: `3px ${pc(parts, 'title2Color', readable(pal.accent, pal.primary, pal.ink))}` }}>{s.title ? '' : 'REVIEW'}</div>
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
        <div data-layer="Headline band" style={{ position: 'absolute', left: EDGE, right: EDGE, top: headTop + giant * 1.68 + 110, display: 'flex' }}>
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

function GradesBody({ s, pal, F, parts }) {
  const list = s.grades.slice(0, 10)
  if (!list.length) return emptyBox(pal, F, 'No games in this period yet')
  const R = fitRows(list.length, F.bodyH, 12)
  const ring = Math.round(R.rowH * 0.8)
  return (
    <div data-layer="Grade rows" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.bodyTop, height: F.bodyH, display: 'flex', flexDirection: 'column', gap: R.gap }}>
      {list.map(g => (
        <div key={g.key} style={{ height: R.rowH, display: 'flex', alignItems: 'center', gap: 20, padding: '0 18px', borderRadius: 16, background: `${pal.ink}0d`, border: `1px solid ${pal.ink}1f`, minWidth: 0, boxSizing: 'border-box' }}>
          <Ring size={ring} value={(g.win_pct ?? 0) / 100} stroke={Math.max(6, Math.round(ring * 0.12))} color={pc(parts, 'barColor', pal.accent)} track={`${pal.ink}22`}>
            <div style={{ fontFamily: FONT, fontWeight: WEIGHT, fontSize: Math.round(ring * 0.3), color: pal.ink }}>{g.win_pct ?? '–'}{g.win_pct !== null && g.win_pct !== undefined ? <span style={{ fontSize: Math.round(ring * 0.16) }}>%</span> : null}</div>
          </Ring>
          <div style={{ flex: '1 1 auto', minWidth: 0 }}>
            <FitLine group="grade" size={R.name} style={{ fontFamily: FONT, fontWeight: WEIGHT, lineHeight: 1, color: pc(parts, 'nameColor', pal.ink) }}>{up(g.name)}</FitLine>
            <div style={{ fontFamily: MONO, fontSize: R.sub, letterSpacing: 1.5, color: pal.ink, opacity: 0.75, marginTop: 4, whiteSpace: 'nowrap' }}>
              {`P${g.played}  W${g.won}  L${g.lost}${g.drawn ? `  D${g.drawn}` : ''}${g.tied ? `  T${g.tied}` : ''}${g.no_result ? `  NR${g.no_result}` : ''}`}
            </div>
          </div>
          <FormChips form={g.form} pal={pal} size={clamp(Math.round(R.rowH * 0.3), 18, 40)} />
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

// ── The layout ────────────────────────────────────────────────────────────
const TITLES = {
  numbers: ['By the', 'numbers'], grades: ['Results by', 'grade'], batting: ['Run', 'makers'], bowling: ['Wicket', 'takers'],
  fielding: ['Safe', 'hands'], knocks: ['Best', 'knocks'], spells: ['Best', 'spells'], pulse: ['Season', 'pulse'],
  star: ['Player of', 'the half'], milestones: ['Milestones', 'reached'],
}

export function SeasonReview({ palette: pal = {}, width = 1080, height = 1080, team = {}, season = {}, slide, templateId, page = 0, pages = 1, parts }) {
  const look = usePostLook()
  const key = slide || slideOf(templateId).key
  const F = frame(width, height)
  const glow = glowColor(pal, mix)
  const s = { scope: '', periodText: '', club: {}, grades: [], batting: [], bowling: [], fielding: [], knocks: [], spells: [], milestones: [], months: [], ...season }
  const [t1, t2] = TITLES[key] || ['', '']
  const common = { s, pal, F, width, height, glow, parts, team }
  let body
  switch (key) {
    case 'cover': body = CoverBody(common); break
    case 'numbers': body = NumbersBody(common); break
    case 'grades': body = GradesBody(common); break
    case 'batting': body = BarsBody({ ...common, rows: s.batting, value: r => r.runs, unit: 'runs', empty: 'No runs in this period yet',
      sub: r => [`${r.innings} inns`, r.average !== null && r.average !== undefined ? `avg ${r.average}` : 'no outs', `hs ${r.hs}${r.hs_not_out ? '*' : ''}`].join(' · ') }); break
    case 'bowling': body = BarsBody({ ...common, rows: s.bowling, value: r => r.wickets, unit: 'wickets', empty: 'No wickets in this period yet',
      sub: r => [`${r.overs} ov`, r.average !== null && r.average !== undefined ? `avg ${r.average}` : null, r.best ? `best ${r.best}` : null].filter(Boolean).join(' · ') }); break
    case 'fielding': body = BarsBody({ ...common, rows: s.fielding, value: r => r.dismissals, unit: 'dismissals', empty: 'No catches in this period yet',
      sub: r => [`${r.catches} ct`, r.stumpings ? `${r.stumpings} st` : null, r.run_outs ? `${r.run_outs} ro` : null].filter(Boolean).join(' · ') }); break
    case 'knocks': body = CardsBody({ ...common, rows: s.knocks, empty: 'No innings in this period yet',
      figure: r => `${r.runs}${r.not_out ? '*' : ''}`, line: r => [r.balls ? `${r.balls} balls` : null, r.opp ? `v ${r.opp}` : null, r.grade, dayText(r.date)].filter(Boolean).join(' · ') }); break
    case 'spells': body = CardsBody({ ...common, rows: s.spells, empty: 'No wickets in this period yet',
      figure: r => `${r.wickets}/${r.runs}`, line: r => [r.overs ? `${r.overs} ov` : null, r.opp ? `v ${r.opp}` : null, r.grade, dayText(r.date)].filter(Boolean).join(' · ') }); break
    case 'pulse': body = PulseBody(common); break
    case 'star': body = StarBody(common); break
    case 'milestones': body = MilestonesBody(common); break
    default: body = null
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
