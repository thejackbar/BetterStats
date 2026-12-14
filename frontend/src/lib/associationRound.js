// BetterAssociation's round pick, shared by the Round Tracker and the Post
// Designer. Pure helpers; the picker is components/association/AssociationRoundPicker.

// The grade reference a weekend pull hands every existing reader. The backend
// (services/social_competition.resolve_round) reads `week` as "every match in
// this grade, Monday to Sunday", whatever round each match is filed under.
export function weekLink(gradeId, monday) {
  return `https://play.cricket.com.au/grade/${gradeId}?week=${monday}`
}

// Group chips: the kinds of grade an association runs, read from the name. Only
// a narrowing aid: a grade in no group is "Grades".
export const GRADE_GROUPS = [
  ['t20', 'T20'],
  ['oneday', 'One Day'],
  ['junior', 'Junior'],
  ['women', 'Women'],
  ['grade', 'Grades'],
]
export function gradeGroupOf(name) {
  const n = String(name || '').toLowerCase()
  if (/\bt\s?20\b|twenty\s?20/.test(n)) return 't20'
  if (/\bcolts?\b|junior|youth|\bu\s?\d{2}\b|under\s?\d{2}/.test(n)) return 'junior'
  if (/one\s?day|limited\s?overs/.test(n)) return 'oneday'
  if (/women|female|girls/.test(n)) return 'women'
  return 'grade'
}

// The pick lives in this browser, tagged with the workspace it belongs to, so a
// super admin moving between workspaces never opens one on another's grades.
const KEY = 'bs_assoc_pick'
const EMPTY = { sourceId: null, grades: null, weekAhead: null, weekDone: null, season: null }
export function readPick(orgId) {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || 'null')
    if (v && v.org === orgId) return { ...EMPTY, ...v.pick }
  } catch { /* a convenience only */ }
  return { ...EMPTY }
}
export function writePick(orgId, pick) {
  try { localStorage.setItem(KEY, JSON.stringify({ org: orgId, pick })) } catch { /* a convenience only */ }
}

// Rows pulled from several grades, grouped into one slide per grade in pull
// order. Each row carries `slide` ({key, comp, round}) from the pull. Null when
// the rows hold fewer than two grades, so a single-grade post is unchanged.
//
// A row typed in by hand carries no `slide`: it joins the slide before it (the
// first slide when it comes first), so adding a row never collapses the slides.
export function gradeSlides(rows) {
  const list = rows || []
  if (!list.some(r => r?.slide?.key)) return null
  const order = []
  const by = new Map()
  const loose = []
  let last = null
  for (const r of list) {
    const s = r?.slide
    if (!s?.key) {
      if (last) by.get(last).rows.push(r)
      else loose.push(r)
      continue
    }
    if (!by.has(s.key)) { by.set(s.key, { key: s.key, comp: s.comp || '', round: s.round || '', rows: [] }); order.push(s.key) }
    by.get(s.key).rows.push(r)
    last = s.key
  }
  if (loose.length) by.get(order[0]).rows.unshift(...loose)
  return order.length > 1 ? order.map(k => by.get(k)) : null
}
