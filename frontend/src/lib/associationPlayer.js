// BetterAssociation player spotlight: the ONE reading of a player the page
// (pages/admin/AssociationPlayers.jsx), the CSV download and the Player
// Spotlight posts (social/player-spotlight-templates.jsx) share, so a figure
// cannot read one way on the page and another on a post.
//
// A player is one or more profiles, `club_id:participant_id`. Several profiles
// are a TEMPORARY merge: they travel in the address (`?p=a:1,b:2`) and are read
// as one player by GET /admin/association/player. Nothing is saved, and no
// club's own records change (services/association_players.py).

export const MAX_PROFILES = 10

// A merge across two or more clubs is the player's association record: their
// career at each club (`career.by_club`) added together.
export const clubCount = (data) => data?.career?.clubs || new Set((data?.profiles || []).map(p => p.club_id)).size
export const acrossClubs = (data) => clubCount(data) > 1
export const careerTotalLabel = (data) => (acrossClubs(data)
  ? `Association career (${clubCount(data)} clubs)`
  : data?.merged ? 'Merged career' : 'Career')

export const profileKey = (clubId, pid) => `${String(clubId || '').toLowerCase()}:${String(pid || '').toLowerCase()}`

export function parseProfiles(raw) {
  const out = []
  for (const part of String(raw || '').split(',')) {
    const [c, p] = part.split(':')
    if (c && p) {
      const k = profileKey(c, p)
      if (!out.includes(k)) out.push(k)
    }
  }
  return out
}

export const profilesParam = (keys) => (keys || []).filter(Boolean).join(',')

// 'Sam Smith' -> { first: 'Sam', last: 'Smith' }
export function splitName(name) {
  const words = String(name || '').trim().split(/\s+/).filter(Boolean)
  if (words.length < 2) return { first: '', last: words[0] || '' }
  return { first: words.slice(0, -1).join(' '), last: words[words.length - 1] }
}

const num = (v) => (v === null || v === undefined ? null : Number(v))
const fixed = (v, d = 2) => (v === null || v === undefined ? null : Number(v).toFixed(d))

// The columns a record is shown and downloaded under. `get` returns null where
// the figure cannot be worked out; the page shows a dash and the CSV a blank.
export const BATTING = [
  { key: 'matches', label: 'Mat', long: 'Matches', get: (r) => num(r.matches) },
  { key: 'inns', label: 'Inns', long: 'Innings', get: (r) => num(r.inns) },
  { key: 'not_outs', label: 'NO', long: 'Not outs', get: (r) => num(r.not_outs) },
  { key: 'runs', label: 'Runs', long: 'Runs', get: (r) => num(r.runs) },
  { key: 'hs', label: 'HS', long: 'High score', get: (r) => r.hs_text || null },
  { key: 'bat_avg', label: 'Ave', long: 'Batting average', get: (r) => fixed(r.bat_avg) },
  { key: 'bat_sr', label: 'SR', long: 'Strike rate', get: (r) => fixed(r.bat_sr) },
  { key: 'fifties', label: '50s', long: 'Fifties', get: (r) => num(r.fifties) },
  { key: 'hundreds', label: '100s', long: 'Hundreds', get: (r) => num(r.hundreds) },
  { key: 'fours', label: '4s', long: 'Fours', get: (r) => num(r.fours) },
  { key: 'sixes', label: '6s', long: 'Sixes', get: (r) => num(r.sixes) },
]
export const BOWLING = [
  { key: 'overs', label: 'Overs', long: 'Overs', get: (r) => r.overs || null },
  { key: 'maidens', label: 'Mdns', long: 'Maidens', get: (r) => num(r.maidens) },
  { key: 'bowl_runs', label: 'Runs', long: 'Runs conceded', get: (r) => num(r.bowl_runs) },
  { key: 'wickets', label: 'Wkts', long: 'Wickets', get: (r) => num(r.wickets) },
  { key: 'best', label: 'Best', long: 'Best bowling', get: (r) => r.best_text || null },
  { key: 'bowl_avg', label: 'Ave', long: 'Bowling average', get: (r) => fixed(r.bowl_avg) },
  { key: 'econ', label: 'Econ', long: 'Economy', get: (r) => fixed(r.econ) },
  { key: 'bowl_sr', label: 'SR', long: 'Bowling strike rate', get: (r) => fixed(r.bowl_sr, 1) },
  { key: 'five_fors', label: '5WI', long: 'Five wicket hauls', get: (r) => num(r.five_fors) },
]
export const FIELDING = [
  { key: 'catches', label: 'Ct', long: 'Catches', get: (r) => num(r.catches) },
  { key: 'stumpings', label: 'St', long: 'Stumpings', get: (r) => num(r.stumpings) },
  { key: 'run_outs', label: 'RO', long: 'Run outs', get: (r) => num(r.run_outs) },
]

export const show = (v) => (v === null || v === undefined || v === '' ? '–' : String(v))

// The record a scope reads: the career total, or one cricket year's total.
export function recordOf(data, scope) {
  if (!data) return null
  if (scope === 'season') return data.season?.total || null
  return data.career?.total || null
}

// Four headline figures for a card: the ones that say most about this player.
// Matches first; a bowler then leads with wickets, a batter with runs. A figure
// that is nought gives way to one the player has (high score, average, fifties),
// so a batter's card does not carry two empty tiles.
export function headline(rec) {
  if (!rec) return []
  const has = (v) => v !== null && v !== undefined && v !== '' && Number(v) !== 0
  const bowler = (rec.wickets || 0) * 25 > (rec.runs || 0)
  const pool = [
    ...(bowler ? [['Wickets', rec.wickets], ['Runs', rec.runs]] : [['Runs', rec.runs], ['Wickets', rec.wickets]]),
    ['Catches', rec.catches],
    ['High score', rec.hs_text],
    ['Best', rec.wickets ? rec.best_text : null],
    ['Average', bowler ? (rec.bowl_avg != null ? Number(rec.bowl_avg).toFixed(2) : null) : (rec.bat_avg != null ? Number(rec.bat_avg).toFixed(2) : null)],
    ['Hundreds', rec.hundreds],
    ['Fifties', rec.fifties],
  ]
  const out = [{ label: 'Matches', value: show(rec.matches) }]
  // The lead figure always shows, even at nought; the rest only when the player has them.
  out.push({ label: pool[0][0], value: show(pool[0][1]) })
  for (const [label, v] of pool.slice(1)) {
    if (out.length >= 4) break
    if (has(v)) out.push({ label, value: show(v) })
  }
  return out
}

// A short line under the headline figures: high score, average, best bowling.
export function detailLine(rec) {
  if (!rec) return ''
  const bits = []
  if (rec.hs_text) bits.push(`HS ${rec.hs_text}`)
  if (rec.bat_avg !== null && rec.bat_avg !== undefined) bits.push(`AVE ${Number(rec.bat_avg).toFixed(2)}`)
  if (rec.best_text && rec.wickets) bits.push(`BEST ${rec.best_text}`)
  if (rec.econ !== null && rec.econ !== undefined && rec.wickets) bits.push(`ECON ${Number(rec.econ).toFixed(2)}`)
  return bits.join(' · ')
}

// What a Player Spotlight post draws. The editor builds it once from the read
// and every layout reads only this.
export function spotlightPost(data, { scope = 'career', title = '', kicker = '' } = {}) {
  if (!data) return { empty: true }
  const rec = recordOf(data, scope)
  const { first, last } = splitName(data.name)
  const clubs = [...new Set((data.profiles || []).map(p => p.club).filter(Boolean))]
  const year = data.season?.year || ''
  const scopeWord = scope === 'season' ? `${year.replace('-', '/')} SEASON` : 'CAREER'
  return {
    empty: !rec,
    name: data.name || '', first, last,
    club: clubs.join(' / '), crestName: data.club || clubs[0] || '', logo: data.logo || null, colour: data.colour || null,
    scope, scopeWord, year,
    title, kicker: kicker || [scopeWord, clubs.join(' / ')].filter(Boolean).join(' · '),
    rec, headline: headline(rec), detail: detailLine(rec),
    rows: scope === 'season'
      ? (data.season?.rows || []).map(r => ({ label: r.season, club: r.club, rec: r }))
      : acrossClubs(data)
        ? (data.career?.by_club || []).map(c => ({ label: c.club_name || c.club, club: c.club, rec: c }))
        : (data.profiles || []).length > 1
          ? (data.profiles || []).filter(p => p.career).map(p => ({ label: p.club_name || p.club, club: p.club, rec: p.career }))
          : [],
  }
}

// ── CSV ──────────────────────────────────────────────────────────────────────
const csvCell = (v) => {
  const s = v === null || v === undefined ? '' : String(v)
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}
const COLS = [...BATTING, ...BOWLING, ...FIELDING]

// Where a line's figures come from: a club on BetterCricket is read from its
// own records, every other club from play.cricket.com.au.
export const SOURCE_NAME = { club: 'Club records on BetterCricket', ca: 'play.cricket.com.au' }

export function sourceName(...sources) {
  return [...new Set(sources.filter(Boolean))].sort().map(s => SOURCE_NAME[s] || s).join(' + ')
}

export function playerCsv(data) {
  if (!data) return ''
  const head = ['Player', 'Section', 'Club', 'Season', ...COLS.map(c => c.long), 'Source']
  const lines = [head]
  const all = sourceName(...(data.profiles || []).map(p => p.source))
  const row = (section, club, season, rec, src = all) => [data.name || '', section, club || '', season || '', ...COLS.map(c => (rec ? c.get(rec) : null)), src]
  // A merge keeps each profile's own line above the merged one, so the sheet
  // shows what was added together.
  if (data.merged) for (const p of data.profiles || []) lines.push(row('Career (one profile)', p.club_name || p.club, '', p.career, sourceName(p.source)))
  if (acrossClubs(data)) for (const c of data.career?.by_club || []) lines.push(row('Career at this club', c.club_name || c.club, '', c, sourceName(c.source)))
  if (data.career?.total) lines.push(row(acrossClubs(data) ? 'Association career' : data.merged ? 'Career (profiles merged)' : 'Career', (data.profiles || []).map(p => p.club).filter((c, i, a) => a.indexOf(c) === i).join(' / '), '', data.career.total))
  for (const r of data.season?.rows || []) lines.push(row('Season', r.club, r.season, r, sourceName(r.source)))
  if (data.season?.total) lines.push(row(`Season ${data.season.year} total`, '', data.season.year, data.season.total))
  return lines.map(l => l.map(csvCell).join(',')).join('\n') + '\n'
}

export function csvFileName(data) {
  const base = String(data?.name || 'player').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'player'
  return `${base}${data?.merged ? '-merged' : ''}-stats.csv`
}
