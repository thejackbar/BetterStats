// How a post words its small facts: the competition, the round and date line,
// dates and times, and an opposition's name. One copy for every layout, so a
// fix here reaches every post that prints the same thing.

// The editor fills an empty competition with this word so a layout that always
// prints one has something to show. As data it means "none".
export const COMP_PLACEHOLDER = 'COMPETITION'

// The competition as data, or '' when there is none. Takes the string or a
// match / meta object (`competition` or `comp`).
export function realComp(v) {
  const s = v && typeof v === 'object' ? (v.competition ?? v.comp) : v
  const t = String(s || '').trim()
  return t && t.toUpperCase() !== COMP_PLACEHOLDER ? t : ''
}

// "ROUND 9 · SAT 12 DEC · PREMIER T20": the parts that hold something, joined.
// A placeholder competition, an empty part or a literal "undefined" is dropped,
// so the line never prints a gap, a stray dot or the word COMPETITION.
export function metaLine(parts, sep = ' · ') {
  return parts
    .map((p) => String(p ?? '').trim())
    .filter((p) => p && p !== 'undefined' && p !== 'null' && p.toUpperCase() !== COMP_PLACEHOLDER)
    .join(sep)
}

const DAYS = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT']
const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC']

// "2026-12-12" (or "2026-12-12T…") -> "Sat 12 Dec". Anything that is not an ISO
// day is returned as typed: a club writes its own dates ("SAT 30 MAY").
export function postDate(v) {
  const s = String(v || '').trim()
  const m = s.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ,].*)?$/)
  if (!m) return s
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
  if (Number.isNaN(d.getTime())) return s
  const day = DAYS[d.getDay()]
  return `${day[0]}${day.slice(1).toLowerCase()} ${d.getDate()} ${MONTHS[d.getMonth()][0]}${MONTHS[d.getMonth()].slice(1).toLowerCase()}`
}

// "12:30" or "12:30:00" or "13:05" -> "12:30 PM" / "1:05 PM". Text that already
// carries AM/PM, or is not a clock time, is returned as typed.
export function postTime(v) {
  const s = String(v || '').trim()
  const m = s.match(/^(\d{1,2}):(\d{2})(?::\d{2})?$/)
  if (!m) return s
  const h = Number(m[1])
  if (h > 23) return s
  const h12 = h % 12 === 0 ? 12 : h % 12
  return `${h12}:${m[2]} ${h < 12 ? 'AM' : 'PM'}`
}

// An opposition named the way Cricket Australia names a side often carries its
// grade after a dash: "Kalamunda 4th XI - OD3", "SMCC 8th XI - One Day Grade 4".
// A roundup row prints the grade in its own column, so the part after the dash
// only repeats it and pushes the name off the row. The dash must have spaces on
// both sides, so a hyphenated club ("Fox-Dean Park") is untouched.
export function dropGradeAfterDash(name) {
  const s = String(name || '')
  const i = s.search(/\s[-–—]\s/)
  if (i <= 0) return s
  const head = s.slice(0, i).trim()
  return head || s
}

// The letters for a small square tile (a team's initials). A short code of four
// characters or fewer stands as it is; anything longer ("HOME CRICKET CLUB", or a
// name typed into the short-name field) becomes up to three initials, so it never
// wraps out of the tile.
export function tileCode(v) {
  const s = String(v ?? '').trim()
  if (s.length <= 4) return s.toUpperCase()
  return s.split(/[\s.\-]+/).filter(Boolean).slice(0, 3).map((w) => w[0]).join('').toUpperCase()
}
