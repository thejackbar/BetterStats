// The Mid Season Review: the ONE reading of a club's season so far, used by the
// review page (pages/admin/AdminSeasonReview.jsx) and the carousel posts
// (social/season-review-templates.jsx), so the page and a post can never rank the
// season two ways.
//
// `data` is GET /admin/season-review (services/season_review.py): every figure is
// read live from the club's games. `notes` is what the club saved for the period
// (headline, notes, the featured player, rows taken off a list). `opts` is the
// editor's: how many rows a list slide shows, which slides are in the carousel.

export const SLIDES = [
  { key: 'cover', id: 'SR1', name: 'Cover', desc: 'The season so far, one big number' },
  { key: 'numbers', id: 'SR2', name: 'By the Numbers', desc: 'Club totals as tiles' },
  { key: 'grades', id: 'SR3', name: 'Results by Grade', desc: 'Win rings and form per grade' },
  { key: 'batting', id: 'SR4', name: 'Run Makers', desc: 'Most runs, as bars' },
  { key: 'bowling', id: 'SR5', name: 'Wicket Takers', desc: 'Most wickets, as bars' },
  { key: 'fielding', id: 'SR6', name: 'Safe Hands', desc: 'Most dismissals in the field' },
  { key: 'knocks', id: 'SR7', name: 'Best Knocks', desc: 'Highest scores' },
  { key: 'spells', id: 'SR8', name: 'Best Spells', desc: 'Best bowling figures' },
  { key: 'pulse', id: 'SR9', name: 'Season Pulse', desc: 'Runs and wickets month by month' },
  { key: 'star', id: 'SR10', name: 'Standout Player', desc: 'One player, their season in figures' },
  { key: 'milestones', id: 'SR11', name: 'Milestones', desc: 'Career marks reached this season' },
]
export const SLIDE_IDS = SLIDES.map(s => s.id)
export const slideOf = (id) => SLIDES.find(s => s.id === id) || SLIDES[0]
export const slideByKey = (key) => SLIDES.find(s => s.key === key)

// Rows a list slide shows: start at 5 with room to breathe; the layouts size every
// row from the count and the canvas height, so more rows or a shorter post still fit.
export const ROWS_MIN = 3
export const ROWS_MAX = 10
export const ROWS_DEFAULT = 5
// The slides that are a list and take a row count of their own.
export const ROW_SLIDES = ['batting', 'bowling', 'fielding', 'knocks', 'spells', 'milestones']

// Each slide can be drawn more than one way; the first look is the default.
export const LOOKS = {
  cover: [['stack', 'Stacked title'], ['figures', 'Three big numbers']],
  numbers: [['tiles', 'Tiles'], ['hero', 'One big number']],
  grades: [['rings', 'Win rings'], ['table', 'Ladder table']],
  batting: [['bars', 'Bars'], ['podium', 'Podium']],
  bowling: [['bars', 'Bars'], ['podium', 'Podium']],
  fielding: [['bars', 'Bars'], ['podium', 'Podium']],
  knocks: [['cards', 'Cards'], ['podium', 'Podium']],
  spells: [['cards', 'Cards'], ['podium', 'Podium']],
  pulse: [['columns', 'Columns'], ['line', 'Line']],
  star: [['rings', 'Rings'], ['wall', 'Stat wall']],
  milestones: [['rows', 'Rows'], ['grid', 'Grid']],
}
export const lookOf = (key, look) => ((LOOKS[key] || []).some(([k]) => k === look) ? look : (LOOKS[key] || [[null]])[0][0])

// Grades on the post: by the club's own grade order, or best win rate first.
export const GRADE_SORTS = [['grade', 'By grade'], ['win', 'By win rate']]

// What the period is, for titles that would read wrong otherwise ("the half" is
// only right for a season so far).
export function periodKind(period) {
  if (!period?.start) return 'season'
  if (period.end) return 'custom'
  if (period.season_start && period.start === period.season_start) return 'season'
  if (/^\d{4}-01-01$/.test(period.start)) return 'year'
  return 'custom'
}

// Heading for each slide, in two parts (the second in the accent colour).
export function defaultTitle(key, period) {
  const kind = periodKind(period)
  const year = String(period?.start || '').slice(0, 4)
  switch (key) {
    case 'cover': return kind === 'season' ? ['Mid season', 'Review'] : kind === 'year' ? [year, 'So far'] : ['Season', 'Review']
    case 'star': return kind === 'season' ? ['Player of', 'the season'] : kind === 'year' ? ['Player of', year] : ['Standout', 'player']
    default: return {
      numbers: ['By the', 'numbers'], grades: ['Results by', 'grade'], batting: ['Run', 'makers'], bowling: ['Wicket', 'takers'],
      fielding: ['Safe', 'hands'], knocks: ['Best', 'knocks'], spells: ['Best', 'spells'], pulse: ['Season', 'pulse'], milestones: ['Milestones', 'reached'],
    }[key] || ['', '']
  }
}

const NAT = new Intl.Collator('en', { numeric: true, sensitivity: 'base' })
export function sortGrades(grades, how) {
  const list = [...(grades || [])]
  if (how === 'win') {
    return list.sort((a, b) => (b.win_pct ?? -1) - (a.win_pct ?? -1) || b.played - a.played || NAT.compare(a.name, b.name))
  }
  const other = (g) => (g.name === 'Other games' ? 1 : 0)
  return list.sort((a, b) => other(a) - other(b) || (a.order ?? 1e9) - (b.order ?? 1e9) || (a.junior ? 1 : 0) - (b.junior ? 1 : 0) || NAT.compare(a.name, b.name))
}

// One slide's settings: what the club saved for it (notes.slides), over the
// editor's defaults. Rows only matter on a list slide.
export function slideSettings(notes, key, rowsDefault = ROWS_DEFAULT, period = null) {
  const own = ((notes || {}).slides || {})[key] || {}
  const rows = Number(own.rows)
  const [d1, d2] = defaultTitle(key, period)
  const legacyCover = key === 'cover' && String((notes || {}).title || '').trim()
  return {
    rows: rows >= ROWS_MIN && rows <= ROWS_MAX ? rows : rowsDefault,
    ownRows: rows >= ROWS_MIN && rows <= ROWS_MAX,
    look: lookOf(key, own.look),
    sort: own.sort === 'win' ? 'win' : 'grade',
    t1: typeof own.t1 === 'string' ? own.t1 : (legacyCover || d1),
    t2: typeof own.t2 === 'string' ? own.t2 : (legacyCover ? '' : d2),
    d1, d2,
  }
}

// The lists a club can take a row off (the page and the Data step), keyed by player
// for leaders and by player and date for a single performance.
export const LISTS = {
  batting: (r) => r.player_id,
  bowling: (r) => r.player_id,
  fielding: (r) => r.player_id,
  knocks: (r) => `${r.player_id}:${r.date}:${r.runs}`,
  spells: (r) => `${r.player_id}:${r.date}:${r.wickets}/${r.runs}`,
  milestones: (r) => `${r.player_id}:${r.type}:${r.value}`,
}

// ── Periods ────────────────────────────────────────────────────────────────
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

export function seasonStart(today = new Date()) {
  const y = today.getMonth() >= 6 ? today.getFullYear() : today.getFullYear() - 1
  return `${y}-09-01`
}

// The choices the page offers: this cricket season (from 1 September), the whole
// calendar year, or from a date the club picks.
export function periodChoices(today = new Date()) {
  const s = seasonStart(today)
  const y = today.getFullYear()
  return [
    { key: 'season', label: `This season (${s.slice(0, 4)}/${String(Number(s.slice(0, 4)) + 1).slice(2)})`, start: s, end: '' },
    { key: 'year', label: `All of ${y}`, start: `${y}-01-01`, end: '' },
    { key: 'custom', label: 'From a date', start: '', end: '' },
  ]
}

export const periodKey = (start, end) => `${start}:${end || 'now'}`

function parseDay(v) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(v || '')
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null
}
export function dayText(v, withYear = false) {
  const d = parseDay(v)
  return d ? d.toLocaleDateString('en-AU', { day: 'numeric', month: 'short', ...(withYear ? { year: 'numeric' } : null) }) : ''
}
export function periodText(period) {
  if (!period?.start) return ''
  const to = period.end ? dayText(period.end, true) : 'today'
  return `${dayText(period.start, true)} to ${to}`
}
export const monthLabel = (ym) => {
  const d = parseDay(`${ym}-01`)
  return d ? d.toLocaleDateString('en-AU', { month: 'short' }) : ym
}

// ── Reading ────────────────────────────────────────────────────────────────
export const fmt = (n) => (n === null || n === undefined || n === '' ? '' : Number(n).toLocaleString('en-AU'))

// One number that says how much a player gave the side: runs, twenty a wicket, ten
// a dismissal in the field. Only used to suggest the standout player; the club
// picks whoever it likes and the page says how the suggestion was made.
export const IMPACT_RULE = 'Runs, plus 20 a wicket and 10 a catch, stumping or run out'
export function impactRanking(data) {
  if (!data) return []
  const by = {}
  const get = (r) => (by[r.player_id] ||= { player_id: r.player_id, name: r.name, runs: 0, wickets: 0, dismissals: 0, bat: null, bowl: null, field: null })
  for (const b of data.batting || []) Object.assign(get(b), { runs: b.runs, bat: b })
  for (const w of data.bowling || []) Object.assign(get(w), { wickets: w.wickets, bowl: w })
  for (const f of data.fielding || []) Object.assign(get(f), { dismissals: f.dismissals, field: f })
  return Object.values(by)
    .map(p => ({ ...p, impact: p.runs + 20 * p.wickets + 10 * p.dismissals }))
    .sort((a, b) => b.impact - a.impact || a.name.localeCompare(b.name))
}

function splitName(name) {
  const parts = String(name || '').trim().split(/\s+/)
  if (parts.length < 2) return { first: '', last: parts[0] || '' }
  return { first: parts.slice(0, -1).join(' '), last: parts[parts.length - 1] }
}

export function milestoneText(m) {
  const v = m.type === 'runs' ? fmt(m.value) : String(m.value)
  const unit = { runs: 'career runs', wickets: 'career wickets', catches: 'career catches', matches: 'club games' }[m.type] || String(m.type || '')
  return { value: v, unit }
}

const kept = (list, rows, notes) => {
  const hide = new Set(((notes || {}).hide || {})[list] || [])
  return rows.filter(r => !hide.has(LISTS[list](r)))
}

// Everything a slide draws, from one review. A list is cut to `rows` here, after
// the rows the club took off, so a post never shows a row the page hid.
export function seasonPost(data, notes = {}, opts = {}) {
  const n = Math.max(ROWS_MIN, Math.min(ROWS_MAX, Number(opts.rows) || ROWS_DEFAULT))
  if (!data) return { empty: true, rows: n }
  const club = data.club || {}
  const picked = new Set(data.picked || [])
  const grades = (data.grades || []).filter(g => !picked.size || picked.has(g.key))
  const ranking = impactRanking(data)
  const starRow = ranking.find(p => p.player_id === notes.star) || ranking[0] || null
  const star = starRow ? {
    ...splitName(starRow.name), name: starRow.name, player_id: starRow.player_id, impact: starRow.impact,
    picked: !!notes.star && starRow.player_id === notes.star,
    runs: starRow.bat?.runs ?? 0, innings: starRow.bat?.innings ?? 0, average: starRow.bat?.average ?? null,
    hs: starRow.bat ? `${starRow.bat.hs}${starRow.bat.hs_not_out ? '*' : ''}` : null, strike_rate: starRow.bat?.strike_rate ?? null,
    wickets: starRow.bowl?.wickets ?? 0, best: starRow.bowl?.best ?? null, economy: starRow.bowl?.economy ?? null,
    dismissals: starRow.field?.dismissals ?? 0,
    // Their share of the club's runs and wickets, for the rings.
    runShare: club.runs ? (starRow.bat?.runs || 0) / club.runs : 0,
    wicketShare: club.wickets ? (starRow.bowl?.wickets || 0) / club.wickets : 0,
  } : null
  const slides = Object.fromEntries(SLIDES.map(sl => [sl.key, slideSettings(notes, sl.key, n, data.period)]))
  const top = (list, rows) => kept(list, rows || [], notes).slice(0, slides[list].rows)
  const gradeNames = grades.map(g => g.name)
  return {
    rows: n,
    slides,
    title: String(notes.title || '').trim(),
    headline: String(notes.headline || '').trim(),
    period: data.period || {},
    periodText: periodText(data.period),
    scope: picked.size ? gradeNames.join(' · ') : 'All grades',
    club, players: data.players || 0,
    grades: sortGrades(grades, slides.grades.sort),
    batting: top('batting', data.batting),
    bowling: top('bowling', data.bowling),
    fielding: top('fielding', data.fielding),
    knocks: top('knocks', data.top_scores),
    spells: top('spells', data.best_bowling),
    milestones: top('milestones', data.milestones),
    months: data.months || [],
    star,
  }
}

// Does this slide have anything to draw? An empty one is left out of the carousel
// to begin with (the club can still add it) and says why on the canvas.
export function slideHasData(post, key) {
  if (!post || post.empty) return false
  switch (key) {
    case 'cover': case 'numbers': return (post.club?.games || 0) > 0
    case 'grades': return post.grades.length > 0
    case 'pulse': return post.months.length > 0
    case 'star': return !!post.star
    default: return (post[key] || []).length > 0
  }
}

export const defaultDeck = (post) => SLIDES.filter(s => slideHasData(post, s.key)).map(s => s.key)

// What the page's Make post buttons open: the editor on the Mid Season Review tab,
// on this slide, with the same period and grades.
export function postLink({ slide, start, end, grades, rows }) {
  const q = new URLSearchParams()
  q.set('template', (slideByKey(slide) || SLIDES[0]).id)
  if (start) q.set('srStart', start)
  if (end) q.set('srEnd', end)
  if (grades && grades.length) q.set('srGrades', grades.join(','))
  if (rows) q.set('srRows', String(rows))
  return `/admin/social-post?${q.toString()}`
}

export function todayIso() { return iso(new Date()) }
