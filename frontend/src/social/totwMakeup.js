// Team of the week: picking a team to a make-up (four batters, a keeper, three
// all-rounders, three bowlers) instead of simply taking the best performers.
//
// The pool comes ranked best first from `GET /admin/social/totw`, and every
// entry carries the `kind` seat it earned that week (WK, BAT, AR, BOWL; see
// `social_rounds._totw_kind`). A seat is filled from the top of the ranking, so
// the team is still "the best of each", never a lesser player taken to fit.
//
// Pure functions, no React: the picker below is what the editor, the phone
// quick-post and the verification script all call.

export const MAKEUP_KINDS = ['WK', 'BAT', 'AR', 'BOWL']

// A team of the week is 6 to 14 players, 11 unless the club says otherwise.
export const TOTW_MIN = 6
export const TOTW_MAX = 14
export const TOTW_DEFAULT = 11

export const MAKEUP_LABELS = {
  WK: 'Wicketkeeper',
  BAT: 'Batters',
  AR: 'All-rounders',
  BOWL: 'Bowlers',
  ANY: 'Best of the rest',
}

// The same shape BetterFantasyCricket asks for. 4 + 1 + 3 + 3 = 11.
export const FANTASY_MAKEUP = { WK: 1, BAT: 4, AR: 3, BOWL: 3, ANY: 0 }

// Scarce seats first, so a keeper or an all-rounder is never used up as a
// batter before their own seat is filled.
const FILL_ORDER = ['WK', 'AR', 'BAT', 'BOWL']

export function makeupSize(counts) {
  return [...MAKEUP_KINDS, 'ANY'].reduce((n, k) => n + Math.max(0, Number(counts?.[k]) || 0), 0)
}

// How many of each seat the pool can supply at most, so the editor can say
// "3 batters asked for, 2 played".
export function poolKinds(pool) {
  const out = { WK: 0, BAT: 0, AR: 0, BOWL: 0 }
  for (const p of pool || []) if (out[p.kind] != null) out[p.kind] += 1
  return out
}

// Fill the make-up from the ranked pool.
//   picks   the chosen players, best performance first (pool order)
//   short   {WK: 1, ...} seats the pool could not fill, by kind
//   missing how many seats in total went unfilled by kind and were backfilled
//           with the next best player of any kind (or left empty if the pool ran out)
//   wanted  the team size asked for
// A seat the pool cannot fill is a warning, not a refusal: a round with no
// recorded keeper still gets a team, with the next best performer in the gap.
//
// `cap` (association workspaces): the most players one club may have. A seat
// is filled from players whose club is under the cap first; only when the pool
// cannot fill it that way does it reach past the cap (the server has already
// ordered the pool so clubs take turns there). 0 or absent is no cap.
export function pickMakeup(pool, counts, cap = 0) {
  const ranked = pool || []
  const taken = new Set()
  const short = {}
  const perClub = {}
  const clubOf = (p) => p.clubId || p.club || ''
  const fits = (p) => !cap || (perClub[clubOf(p)] || 0) < cap
  const take = (i) => { taken.add(i); const k = clubOf(ranked[i]); perClub[k] = (perClub[k] || 0) + 1 }
  for (const kind of FILL_ORDER) {
    const want = Math.max(0, Number(counts?.[kind]) || 0)
    let got = 0
    for (const strict of cap ? [true, false] : [false]) {
      for (let i = 0; i < ranked.length && got < want; i++) {
        if (!taken.has(i) && ranked[i].kind === kind && (!strict || fits(ranked[i]))) { take(i); got += 1 }
      }
    }
    if (got < want) short[kind] = want - got
  }
  const gap = (Math.max(0, Number(counts?.ANY) || 0)) + Object.values(short).reduce((a, b) => a + b, 0)
  let filled = 0
  for (const strict of cap ? [true, false] : [false]) {
    for (let i = 0; i < ranked.length && filled < gap; i++) {
      if (!taken.has(i) && (!strict || fits(ranked[i]))) { take(i); filled += 1 }
    }
  }
  const picks = [...taken].sort((a, b) => a - b).map(i => ranked[i])
  return { picks, short, wanted: makeupSize(counts) }
}

// One plain sentence for what could not be filled, '' when nothing is short.
export function shortfallText(short, pickedCount, wanted) {
  const parts = Object.entries(short || {}).map(([k, n]) => `${n} ${n === 1 ? singular(k) : MAKEUP_LABELS[k].toLowerCase()}`)
  const missing = Math.max(0, (wanted || 0) - (pickedCount || 0))
  if (!parts.length && !missing) return ''
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0]
  const base = list ? `Short by ${list} this week, so the next best performers fill those places.` : ''
  const gap = missing ? ` Only ${pickedCount} players are in the pool for a team of ${wanted}.` : ''
  return `${base}${gap}`.trim()
}

function singular(kind) {
  return { WK: 'wicketkeeper', BAT: 'batter', AR: 'all-rounder', BOWL: 'bowler' }[kind] || kind.toLowerCase()
}

// ── A team's shape, as the Round Tracker hands it to the post ────────────────
// `{ mode, size, makeup, cap }`: `mode` 'best' takes the top `size` of the pool,
// 'makeup' fills so many of each seat; `cap` is the most players one club may
// have (association workspaces, 0 is none; the pool is pulled with it).
// The Round Tracker shows the team with `pickTeam` and opens the post with the
// same shape on the link, and the editor picks with `pickTeam` again from the
// same pool, so the page and the post always name the same players.

export const SHAPE_PRESETS = [
  { key: 'fantasy', label: 'Fantasy mix', makeup: { WK: 1, BAT: 4, AR: 3, BOWL: 3, ANY: 0 } },
  { key: 'batting', label: 'Batting heavy', makeup: { WK: 1, BAT: 5, AR: 2, BOWL: 3, ANY: 0 } },
  { key: 'bowling', label: 'Bowling heavy', makeup: { WK: 1, BAT: 3, AR: 2, BOWL: 5, ANY: 0 } },
  { key: 'open', label: 'Keeper and the best ten', makeup: { WK: 1, BAT: 0, AR: 0, BOWL: 0, ANY: 10 } },
]

export const DEFAULT_SHAPE = { mode: 'makeup', size: TOTW_DEFAULT, makeup: { ...FANTASY_MAKEUP }, cap: 0 }

const clampSize = (n) => Math.max(TOTW_MIN, Math.min(TOTW_MAX, Math.round(Number(n)) || TOTW_DEFAULT))

// Any stored or linked shape made whole: an unknown mode is a make-up, a seat
// count is 0 to 14, a size 6 to 14, a cap 0 to 11.
export function cleanShape(raw) {
  const r = raw && typeof raw === 'object' ? raw : {}
  const makeup = {}
  for (const k of [...MAKEUP_KINDS, 'ANY']) {
    const n = Math.round(Number(r.makeup?.[k]))
    makeup[k] = Number.isFinite(n) ? Math.max(0, Math.min(TOTW_MAX, n)) : (r.makeup ? 0 : FANTASY_MAKEUP[k])
  }
  const cap = Math.round(Number(r.cap))
  return {
    mode: r.mode === 'best' ? 'best' : 'makeup',
    size: r.size == null ? TOTW_DEFAULT : clampSize(r.size),
    makeup,
    cap: Number.isFinite(cap) ? Math.max(0, Math.min(11, cap)) : 0,
  }
}

// The team off a ranked pool: { picks, short, wanted }, as pickMakeup.
export function pickTeam(pool, shape) {
  const s = cleanShape(shape)
  if (s.mode === 'best') {
    const picks = (pool || []).slice(0, s.size)
    return { picks, short: {}, wanted: s.size }
  }
  return pickMakeup(pool, s.makeup, s.cap)
}

// 'WK1.BAT4.AR3.BOWL3.ANY0' and back, for the post link.
export function makeupParam(makeup) {
  return [...MAKEUP_KINDS, 'ANY'].map(k => `${k}${Math.max(0, Number(makeup?.[k]) || 0)}`).join('.')
}

export function parseMakeup(text) {
  const out = {}
  for (const part of String(text || '').split('.')) {
    const m = /^(WK|BAT|AR|BOWL|ANY)(\d{1,2})$/.exec(part)
    if (m) out[m[1]] = Number(m[2])
  }
  return Object.keys(out).length ? out : null
}

// The link a Round Tracker hands the editor: `totw` is the grades' references,
// space separated (the same reading an association's weekend pull makes).
export function shapeParams(shape) {
  const s = cleanShape(shape)
  return {
    totwMode: s.mode,
    totwSize: s.mode === 'best' ? String(s.size) : '',
    totwMakeup: s.mode === 'makeup' ? makeupParam(s.makeup) : '',
    totwCap: s.cap ? String(s.cap) : '',
  }
}

export function shapeFromParams(q) {
  if (!q || !q.get('totwMode')) return null
  const makeup = parseMakeup(q.get('totwMakeup'))
  return cleanShape({
    mode: q.get('totwMode'),
    size: q.get('totwSize') || undefined,
    makeup: makeup || undefined,
    cap: q.get('totwCap') || 0,
  })
}

// The one-line performance under a name on a team-of-the-week post. Only what
// happened: a batter's 0 next to a five-for is noise, so a zero block is left
// out. A player whose only contribution WAS a duck or a wicketless spell gets
// that line rather than a blank one.
export function totwLine(pl) {
  const { batting: bat, bowling: bowl, fielding: fld } = pl || {}
  const parts = []
  if (bat && bat.r > 0) parts.push(`${bat.r}${bat.notOut ? '*' : ''} (${bat.b})`)
  if (bowl && bowl.w > 0) parts.push(`${bowl.w}/${bowl.r}`)
  if (fld) {
    if (fld.catches > 0) parts.push(`${fld.catches} ct`)
    if (fld.stumpings > 0) parts.push(`${fld.stumpings} st`)
    if (fld.run_outs > 0) parts.push(`${fld.run_outs} ro`)
  }
  if (!parts.length && bat) parts.push(`${bat.r}${bat.notOut ? '*' : ''} (${bat.b})`)
  if (!parts.length && bowl) parts.push(`${bowl.w}/${bowl.r}`)
  return parts.join(' · ')
}
