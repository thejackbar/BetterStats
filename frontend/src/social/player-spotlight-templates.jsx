// Player Spotlight posts (BetterAssociation): one player of a club in the
// association, their career or one season, read on the Player Spotlight page
// (pages/admin/AssociationPlayers.jsx).
//
//   PS1 Player Card        name, club crest, four headline figures, one detail line
//   PS2 Stat Sheet         batting, bowling and fielding, the main columns of each
//   PS3 Season Breakdown   each competition season in the year, with the total
//
// The editor builds one `spotlight` object (spotlightPost in
// lib/associationPlayer.js) and every layout reads only that, so the page, the
// download and the post name the same figures. A merged player (several
// profiles, a temporary merge) is just one player here.
//
// Same frame as the Round Review posts: a masthead, a body and the sponsor
// strip, on the workspace palette and display font, every element a layer.
import { GrainSVG as Grain, Halftone, Stripes, ClubLogo, AutoFitText, EXPORT_SLACK } from './cricket-templates'
import { pick } from './postAspect'
import { LayerRoot } from './postLayers'
import { slotTW, bandFrame, bandFooter } from './totw-templates'
import { pc, registerParts, colorPart } from './layoutParts'
import { FitLine } from './kit'
import { EDGE } from './postTokens'
import { BATTING, BOWLING, FIELDING, show } from '../lib/associationPlayer'

const DISPLAY = "var(--social-display-font, 'Anton', sans-serif)"
const MONO = "'JetBrains Mono', monospace"
const BODY = "'Inter', sans-serif"

export const SPOTLIGHT_MAX_ROWS = 6

const up = (s) => String(s || '').toUpperCase()

function Crest({ src, name, size, pal }) {
  if (src) return <img src={src} alt={name || 'crest'} style={{ width: size, height: size, objectFit: 'contain', flexShrink: 0, display: 'block' }} />
  const mono = up(name).split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('') || '?'
  return (
    <div style={{ width: size, height: size, flexShrink: 0, borderRadius: '50%', display: 'grid', placeItems: 'center', background: `${pal.ink}14`, border: `2px solid ${pal.accent}`, boxSizing: 'border-box', fontFamily: DISPLAY, fontSize: Math.round(size * 0.38), color: pal.ink }}>{mono}</div>
  )
}

function empty(pal) {
  return (
    <div style={{ flex: 1, display: 'grid', placeItems: 'center', border: `2px dashed ${pal.ink}33`, fontFamily: DISPLAY, fontSize: 34, letterSpacing: 2, color: pal.ink, opacity: 0.6, textAlign: 'center', padding: 24, width: '100%', boxSizing: 'border-box' }}>
      PICK A PLAYER IN PLAYER SPOTLIGHT
    </div>
  )
}

// Plain function returning its root `div`, called inline, so it takes a z-index.
// The top-right corner is the workspace's name and crest, as on Round Review.
function masthead({ pal, team, sp, title1, title2, width, big, parts }) {
  const cornerName = team.fullName || team.name
  return (
    <div data-layer="Masthead" style={{
      position: 'absolute', left: 0, right: 0, top: 0, padding: `44px ${EDGE}px 26px`,
      display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 24, width, boxSizing: 'border-box',
    }}>
      <div style={{ minWidth: 0 }}>
        <FitLine size={15} style={{ fontFamily: MONO, letterSpacing: 3, color: pc(parts, 'roundColor', pal.accent), fontWeight: 600 }}>{`// ${up(sp.kicker)}`}</FitLine>
        <div style={{ fontFamily: DISPLAY, fontSize: big, letterSpacing: -1, lineHeight: 0.86, marginTop: 8, color: pc(parts, 'title1Color', undefined), whiteSpace: 'nowrap' }}>
          {up(title1)}{title2 ? <span style={{ color: pc(parts, 'title2Color', pal.accent) }}>{` ${up(title2)}`}</span> : null}
        </div>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexShrink: 0 }}>
        {cornerName ? <div style={{ fontFamily: DISPLAY, fontSize: 26, letterSpacing: 0.5, lineHeight: 0.95, maxWidth: 230, textAlign: 'right', color: pc(parts, 'clubColor', undefined) }}>{cornerName}</div> : null}
        <ClubLogo src={team.logo || null} monogram={team.monogram} color={pal.ink} size={100} shape="shield" />
      </div>
    </div>
  )
}

// The player's name: first name small over a big surname, with their club.
function nameBlock({ pal, sp, parts, max, bodyW }) {
  return (
    <div data-layer="Name" style={{ position: 'relative', minWidth: 0 }}>
      {sp.first ? <div style={{ fontFamily: DISPLAY, fontSize: Math.round(max * 0.32), letterSpacing: 2, lineHeight: 1, opacity: 0.85, color: pc(parts, 'firstColor', undefined) }}>{up(sp.first)}</div> : null}
      <AutoFitText text={up(sp.last || sp.name)} max={max} min={40} lines={1}
        style={{ fontFamily: DISPLAY, letterSpacing: -2, lineHeight: 0.9, color: pc(parts, 'nameColor', undefined), maxWidth: bodyW }} />
      {sp.club ? <div style={{ fontFamily: MONO, fontSize: 20, letterSpacing: 2.5, fontWeight: 700, marginTop: 8, color: pc(parts, 'subColor', pal.ink), opacity: 0.8, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{up(sp.club)}</div> : null}
    </div>
  )
}

const titles = (sp, a, b) => (sp.title ? [sp.title, ''] : [a, b])

// ═══════════════════════════════════════════════════════════════════════════
// PS1 — Player card
// ═══════════════════════════════════════════════════════════════════════════
export function SpotlightCard({ palette: pal, width = 1080, height = 1080, team = {}, spotlight: sp = {}, parts }) {
  const F = bandFrame(width, height)
  const bodyW = width - EDGE * 2
  const crest = pick(F.A, { square: 300, portrait: 380, story: 480 })
  const tiles = sp.headline || []
  const tileH = pick(F.A, { square: 150, portrait: 170, story: 200 })
  const [t1, t2] = titles(sp, 'PLAYER', 'SPOTLIGHT')
  return (
    <LayerRoot style={{ width, height, position: 'relative', overflow: 'hidden', background: pal.primary, color: pal.ink, fontFamily: BODY }}>
      <Halftone color={pal.ink} opacity={0.06} size={11} />
      <Stripes color={pal.accent} opacity={0.035} gap={28} angle={45} />
      {masthead({ pal, team, sp, title1: t1, title2: t2, width, big: pick(F.A, { square: 74, portrait: 84, story: 96 }), parts })}
      <div data-layer="Player" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.top, bottom: F.bottom, display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', gap: 18 }}>
        {sp.empty ? empty(pal) : (
          <>
            <div data-layer="Club crest" style={{ position: 'absolute', right: 0, top: 0, opacity: 0.95 }}>
              <Crest src={sp.logo} name={sp.crestName || sp.club} size={crest} pal={pal} />
            </div>
            {nameBlock({ pal, sp, parts, max: pick(F.A, { square: 150, portrait: 170, story: 200 }), bodyW })}
            <div data-layer="Figures" style={{ position: 'relative', display: 'grid', gridTemplateColumns: `repeat(${Math.max(1, tiles.length)}, 1fr)`, gap: 12 }}>
              {tiles.map((t, i) => (
                <div key={i} style={{ height: tileH, boxSizing: 'border-box', background: pc(parts, 'cardBg', pal.secondary), border: `2px solid ${pc(parts, 'cardBorder', pal.accent)}`, display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: 'center', minWidth: 0, padding: '6px 8px' }}>
                  <AutoFitText text={t.value} max={Math.round(tileH * 0.52)} min={24} lines={1} slack={EXPORT_SLACK}
                    style={{ fontFamily: DISPLAY, lineHeight: 1, color: pc(parts, 'statColor', pal.accent), maxWidth: '100%', textAlign: 'center' }} />
                  <div style={{ fontFamily: MONO, fontSize: 15, letterSpacing: 2.5, fontWeight: 700, marginTop: 8, color: pc(parts, 'subColor', pal.ink), opacity: 0.8, whiteSpace: 'nowrap' }}>{up(t.label)}</div>
                </div>
              ))}
            </div>
            {sp.detail ? (
              <div data-layer="Detail" style={{ position: 'relative', alignSelf: 'flex-start', background: pc(parts, 'bandBg', pal.accent), color: pc(parts, 'bandInk', pal.primary), padding: '12px 22px', fontFamily: DISPLAY, fontSize: pick(F.A, { square: 34, portrait: 38, story: 44 }), letterSpacing: 1, lineHeight: 1, maxWidth: '100%', boxSizing: 'border-box', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{up(sp.detail)}</div>
            ) : null}
          </>
        )}
      </div>
      {bandFooter({ pal, width, height, parts })}
      <Grain opacity={0.3} id="ps1-g" />
    </LayerRoot>
  )
}

// ═══════════════════════════════════════════════════════════════════════════
// PS2 — Stat sheet: batting, bowling, fielding
// ═══════════════════════════════════════════════════════════════════════════
const SHEET = {
  batting: ['matches', 'inns', 'runs', 'hs', 'bat_avg', 'bat_sr', 'fifties', 'hundreds'],
  bowling: ['overs', 'wickets', 'best', 'bowl_avg', 'econ', 'five_fors'],
  fielding: ['catches', 'stumpings', 'run_outs'],
}
const colsOf = (all, keys) => keys.map(k => all.find(c => c.key === k)).filter(Boolean)

function SheetRow({ label, cols, rec, pal, parts, valMax }) {
  return (
    <div style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
      <div style={{ fontFamily: MONO, fontSize: 16, letterSpacing: 3, fontWeight: 700, color: pc(parts, 'roundColor', pal.accent), paddingBottom: 6, borderBottom: `3px solid ${pc(parts, 'ruleColor', pal.accent)}`, flexShrink: 0 }}>{up(label)}</div>
      <div style={{ flex: 1, minHeight: 0, display: 'grid', gridTemplateColumns: `repeat(${cols.length}, 1fr)`, alignItems: 'center' }}>
        {cols.map(c => (
          <div key={c.key} style={{ minWidth: 0, textAlign: 'center', padding: '0 4px' }}>
            <AutoFitText text={show(c.get(rec))} max={valMax} min={18} lines={1} slack={EXPORT_SLACK}
              style={{ fontFamily: DISPLAY, lineHeight: 1, color: pc(parts, 'statColor', undefined), maxWidth: '100%', textAlign: 'center' }} />
            <div style={{ fontFamily: MONO, fontSize: 13, letterSpacing: 1.5, fontWeight: 700, marginTop: 6, opacity: 0.7, color: pc(parts, 'subColor', undefined), whiteSpace: 'nowrap' }}>{up(c.label)}</div>
          </div>
        ))}
      </div>
    </div>
  )
}

export function SpotlightSheet({ palette: pal, width = 1080, height = 1080, team = {}, spotlight: sp = {}, parts }) {
  const F = bandFrame(width, height)
  const rec = sp.rec
  const bowled = rec && ((rec.wickets || 0) > 0 || !!rec.overs)
  const sections = [
    ['Batting', colsOf(BATTING, SHEET.batting)],
    ...(bowled ? [['Bowling', colsOf(BOWLING, SHEET.bowling)]] : []),
    ['Fielding', colsOf(FIELDING, SHEET.fielding)],
  ]
  const nameMax = pick(F.A, { square: 84, portrait: 100, story: 120 })
  const valMax = pick(F.A, { square: 54, portrait: 60, story: 70 })
  const crest = pick(F.A, { square: 120, portrait: 140, story: 170 })
  const [t1, t2] = titles(sp, sp.scope === 'season' ? 'SEASON' : 'CAREER', 'STATS')
  return (
    <LayerRoot style={{ width, height, position: 'relative', overflow: 'hidden', background: pal.primary, color: pal.ink, fontFamily: BODY }}>
      <Halftone color={pal.ink} opacity={0.05} size={12} />
      {masthead({ pal, team, sp, title1: t1, title2: t2, width, big: pick(F.A, { square: 74, portrait: 84, story: 96 }), parts })}
      <div data-layer="Stats" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.top, bottom: F.bottom, display: 'flex', flexDirection: 'column', gap: 22 }}>
        {sp.empty ? empty(pal) : (
          <>
            <div data-layer="Name" data-fit-row style={{ display: 'flex', alignItems: 'center', gap: 20, flexShrink: 0, minWidth: 0 }}>
              <Crest src={sp.logo} name={sp.crestName || sp.club} size={crest} pal={pal} />
              <div style={{ flex: 1, minWidth: 0 }}>
                <AutoFitText text={up(sp.name)} max={nameMax} min={30} lines={1}
                  style={{ fontFamily: DISPLAY, letterSpacing: -1, lineHeight: 0.95, color: pc(parts, 'nameColor', undefined), maxWidth: '100%' }} />
                <div style={{ fontFamily: MONO, fontSize: 18, letterSpacing: 2, fontWeight: 700, marginTop: 6, opacity: 0.8, color: pc(parts, 'subColor', undefined), whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{up([sp.club, sp.scopeWord].filter(Boolean).join(' · '))}</div>
              </div>
            </div>
            {sections.map(([label, cols]) => (
              <SheetRow key={label} label={label} cols={cols} rec={rec} pal={pal} parts={parts} valMax={valMax} />
            ))}
          </>
        )}
      </div>
      {bandFooter({ pal, width, height, parts })}
      <Grain opacity={0.3} id="ps2-g" />
    </LayerRoot>
  )
}

// ═══════════════════════════════════════════════════════════════════════════
// PS3 — Season breakdown: each competition season in the year, then the total
// ═══════════════════════════════════════════════════════════════════════════
function figures(rec) {
  if (!rec) return ''
  const bits = [`${rec.runs || 0} RUNS`]
  if (rec.wickets) bits.push(`${rec.wickets} WKTS`)
  if (rec.catches) bits.push(`${rec.catches} CT`)
  return bits.join(' · ')
}

export function SpotlightSeasons({ palette: pal, width = 1080, height = 1080, team = {}, spotlight: sp = {}, parts }) {
  const F = bandFrame(width, height)
  const rows = (sp.rows || []).slice(0, SPOTLIGHT_MAX_ROWS)
  const n = rows.length + (sp.rec ? 1 : 0)
  const bodyH = height - F.top - F.bottom - 150
  const rowH = Math.max(60, Math.min(150, Math.floor(bodyH / Math.max(1, n))))
  const nameMax = Math.max(20, Math.min(42, Math.round(rowH * 0.34)))
  const figMax = Math.max(20, Math.min(46, Math.round(rowH * 0.36)))
  const [t1, t2] = titles(sp, sp.scope === 'season' ? (sp.year || '').replace('-', '/') : 'CAREER', 'BREAKDOWN')
  return (
    <LayerRoot style={{ width, height, position: 'relative', overflow: 'hidden', background: pal.primary, color: pal.ink, fontFamily: BODY }}>
      <Halftone color={pal.ink} opacity={0.05} size={12} />
      {masthead({ pal, team, sp, title1: t1, title2: t2, width, big: pick(F.A, { square: 74, portrait: 84, story: 96 }), parts })}
      <div data-layer="Rows" style={{ position: 'absolute', left: EDGE, right: EDGE, top: F.top, bottom: F.bottom, display: 'flex', flexDirection: 'column', gap: 16 }}>
        {sp.empty ? empty(pal) : (
          <>
            <div data-layer="Name" data-fit-row style={{ display: 'flex', alignItems: 'center', gap: 18, flexShrink: 0, minWidth: 0, height: 120 }}>
              <Crest src={sp.logo} name={sp.crestName || sp.club} size={110} pal={pal} />
              <AutoFitText text={up(sp.name)} max={80} min={28} lines={1}
                style={{ fontFamily: DISPLAY, letterSpacing: -1, lineHeight: 0.95, color: pc(parts, 'nameColor', undefined), flex: 1, minWidth: 0 }} />
            </div>
            <div style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column', borderTop: `3px solid ${pc(parts, 'ruleColor', pal.accent)}` }}>
              {rows.map((r, i) => (
                <div key={i} data-fit-row style={{ height: rowH, flexShrink: 0, display: 'flex', alignItems: 'center', gap: 16, borderBottom: `1px solid ${pc(parts, 'dividerColor', `${pal.ink}1f`)}`, minWidth: 0 }}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <AutoFitText text={up(r.label)} max={nameMax} min={14} lines={1} slack={EXPORT_SLACK}
                      style={{ fontFamily: DISPLAY, letterSpacing: 0.5, lineHeight: 1, color: pc(parts, 'subColor', undefined), maxWidth: '100%' }} />
                    <div style={{ fontFamily: MONO, fontSize: Math.max(11, Math.round(nameMax * 0.4)), letterSpacing: 1, opacity: 0.65, marginTop: 4, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                      {up([r.club, r.rec?.matches ? `${r.rec.matches} GAMES` : ''].filter(Boolean).join(' · '))}
                    </div>
                  </div>
                  <div style={{ fontFamily: DISPLAY, fontSize: figMax, lineHeight: 1, color: pc(parts, 'statColor', pal.accent), flexShrink: 0, whiteSpace: 'nowrap' }}>{figures(r.rec)}</div>
                </div>
              ))}
              {sp.rec ? (
                <div data-layer="Total" data-fit-row style={{ height: rowH, flexShrink: 0, display: 'flex', alignItems: 'center', gap: 16, minWidth: 0, background: pc(parts, 'bandBg', pal.accent), color: pc(parts, 'bandInk', pal.primary), padding: '0 18px', boxSizing: 'border-box' }}>
                  <div style={{ flex: 1, minWidth: 0, fontFamily: DISPLAY, fontSize: nameMax, letterSpacing: 1, whiteSpace: 'nowrap' }}>{rows.length ? 'TOTAL' : up(sp.scopeWord)}</div>
                  <div style={{ fontFamily: DISPLAY, fontSize: figMax, lineHeight: 1, flexShrink: 0, whiteSpace: 'nowrap' }}>{figures(sp.rec)}</div>
                </div>
              ) : null}
            </div>
          </>
        )}
      </div>
      {bandFooter({ pal, width, height, parts })}
      <Grain opacity={0.3} id="ps3-g" />
    </LayerRoot>
  )
}

const P_HEAD = 'Heading', P_BODY = 'Body', P_FOOT = 'Footer'
const headParts = () => [
  colorPart('roundColor', 'Small lines (scope, labels)', P_HEAD, (p) => p.accent),
  colorPart('title1Color', 'Heading', P_HEAD, (p) => p.ink),
  colorPart('title2Color', 'Second half of the heading', P_HEAD, (p) => p.accent),
  colorPart('clubColor', 'Workspace name', P_HEAD, (p) => p.ink),
]
const footParts = () => [
  colorPart('footerBg', 'Footer bar', P_FOOT, (p) => p.primary),
  colorPart('footerRule', 'Footer line', P_FOOT, (p) => p.accent),
]
registerParts({
  PS1: [...headParts(),
    colorPart('firstColor', 'First name', P_BODY, (p) => p.ink),
    colorPart('nameColor', 'Surname', P_BODY, (p) => p.ink),
    colorPart('subColor', 'Club and figure labels', P_BODY, (p) => p.ink),
    colorPart('cardBg', 'Figure tiles', P_BODY, (p) => p.secondary),
    colorPart('cardBorder', 'Figure tile outline', P_BODY, (p) => p.accent),
    colorPart('statColor', 'Figures', P_BODY, (p) => p.accent),
    colorPart('bandBg', 'Detail band', P_BODY, (p) => p.accent),
    colorPart('bandInk', 'Text on the detail band', P_BODY, (p) => p.primary),
    ...footParts()],
  PS2: [...headParts(),
    colorPart('nameColor', 'Player name', P_BODY, (p) => p.ink),
    colorPart('subColor', 'Club line and column labels', P_BODY, (p) => p.ink),
    colorPart('ruleColor', 'Line under each section', P_BODY, (p) => p.accent),
    colorPart('statColor', 'Figures', P_BODY, (p) => p.ink),
    ...footParts()],
  PS3: [...headParts(),
    colorPart('nameColor', 'Player name', P_BODY, (p) => p.ink),
    colorPart('subColor', 'Season names', P_BODY, (p) => p.ink),
    colorPart('statColor', 'Figures', P_BODY, (p) => p.accent),
    colorPart('ruleColor', 'Line over the rows', P_BODY, (p) => p.accent),
    colorPart('dividerColor', 'Row dividers', P_BODY, (p) => p.ink),
    colorPart('bandBg', 'Total band', P_BODY, (p) => p.accent),
    colorPart('bandInk', 'Text on the total band', P_BODY, (p) => p.primary),
    ...footParts()],
})

Crest.displayName = 'SpotlightCrest'
SheetRow.displayName = 'SpotlightSheetRow'
SpotlightCard.displayName = 'SpotlightCard'
SpotlightSheet.displayName = 'SpotlightSheet'
SpotlightSeasons.displayName = 'SpotlightSeasons'

// Same sponsor strip as the team of the week, so the room kept is the same.
export const SPONSOR_SLOTS = { PS1: slotTW, PS2: slotTW, PS3: slotTW }
