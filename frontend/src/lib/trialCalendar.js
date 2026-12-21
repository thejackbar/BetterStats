// The Trial Summary's Calendar view (Better HQ > Reporting): the date rules, as pure functions, so the
// screen and its checks read the same code. Every date is a 'YYYY-MM-DD' Perth calendar day, the
// zone the server counts in (services/trial_calendar.py), so no browser time zone ever moves a bar.

const DAY_MS = 86400000

const parse = (iso) => {
  const [y, m, d] = iso.split('-').map(Number)
  return Date.UTC(y, m - 1, d)
}
const fmtIso = (ms) => new Date(ms).toISOString().slice(0, 10)

export const addDays = (iso, n) => fmtIso(parse(iso) + n * DAY_MS)
export const diffDays = (a, b) => Math.round((parse(b) - parse(a)) / DAY_MS)
/** Monday is 0, Sunday is 6. */
export const weekday = (iso) => (new Date(parse(iso)).getUTCDay() + 6) % 7
export const isWeekend = (iso) => weekday(iso) >= 5
export const startOfWeek = (iso) => addDays(iso, -weekday(iso))
export const startOfMonth = (iso) => `${iso.slice(0, 7)}-01`
export const daysInMonth = (iso) => {
  const [y, m] = iso.split('-').map(Number)
  return new Date(Date.UTC(y, m, 0)).getUTCDate()
}
export const addMonths = (iso, n) => {
  const [y, m] = iso.split('-').map(Number)
  const d = new Date(Date.UTC(y, m - 1 + n, 1))
  return fmtIso(d.getTime())
}
export const range = (from, to) => {
  const out = []
  for (let d = from; d <= to; d = addDays(d, 1)) out.push(d)
  return out
}

const LONG = new Intl.DateTimeFormat('en-AU', { timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'short' })
const MONTH = new Intl.DateTimeFormat('en-AU', { timeZone: 'UTC', month: 'long', year: 'numeric' })
const FULL = new Intl.DateTimeFormat('en-AU', { timeZone: 'UTC', weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
const WD = new Intl.DateTimeFormat('en-AU', { timeZone: 'UTC', weekday: 'short' })
export const fmtDay = (iso) => LONG.format(new Date(parse(iso)))
export const fmtMonth = (iso) => MONTH.format(new Date(parse(iso)))
export const fmtFull = (iso) => FULL.format(new Date(parse(iso)))
export const fmtWeekday = (iso) => WD.format(new Date(parse(iso)))
export const dayOfMonth = (iso) => Number(iso.slice(8, 10))

/** Today in Perth, from an instant (the server's `today` wins when the payload has one). */
export function perthToday(instant = new Date()) {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Australia/Perth', year: 'numeric', month: '2-digit', day: '2-digit' })
    .format(instant)
}

/** The days a view covers. A month reads whole weeks (Monday to Sunday) so the grid's leading and
 *  trailing days have data; the timeline shows only the month's own days. */
export function viewWindow(view, cursor) {
  if (view === 'day') return { start: cursor, end: cursor }
  if (view === 'week') {
    const start = startOfWeek(cursor)
    return { start, end: addDays(start, 6) }
  }
  const first = startOfMonth(cursor)
  const last = addDays(first, daysInMonth(first) - 1)
  return { start: startOfWeek(first), end: addDays(startOfWeek(last), 6) }
}

export function stepCursor(view, cursor, n) {
  if (view === 'month') return addMonths(cursor, n)
  return addDays(cursor, n * (view === 'week' ? 7 : 1))
}

const dayEvents = (cal, iso) => cal?.days?.[iso] || null
export const hasEvents = (cal, iso) => {
  const d = dayEvents(cal, iso)
  return !!d && (d.emails?.length > 0 || d.steps?.length > 0 || !!d.activity)
}

/** What a club's bar is on a day:
 *   'past'  a day of the trial up to today (every day of a trial that has finished),
 *   'left'  a day still to run,
 *   'after' a day after the trial ended on which something still happened (usually the "trial
 *           ended" email), drawn as a dotted box so the email is not lost,
 *   null    no bar.
 *  An open-ended trial runs up to today and has no days still to run: there is no end to count to. */
export function barKind(cal, iso, today) {
  const t = cal?.trial
  if (!t?.start || iso < t.start) return null
  if (t.end && iso > t.end) return iso <= today && hasEvents(cal, iso) ? 'after' : null
  if (!t.end) return iso <= today ? 'past' : null
  return iso <= today ? 'past' : 'left'
}

/** The colour a club's bar takes, from the list's own status. */
export function toneOf(club) {
  if (club.status === 'trial_ended') return 'ended'
  if (['paying'].includes(club.status)) return 'paid'
  if (club.ending_soon) return 'soon'
  if (['paused', 'archived', 'no_modules'].includes(club.status)) return 'muted'
  return 'running'
}

/** Day N of the trial (the start is day 1) and the trial's length in days. */
export function dayNumber(cal, iso) {
  const t = cal?.trial
  if (!t?.start) return null
  return diffDays(t.start, iso) + 1
}
export function trialLength(cal) {
  const t = cal?.trial
  return t?.start && t?.end ? diffDays(t.start, t.end) : null
}

/** The name an email goes by in a hint: a campaign step's step name or template name, whichever is
 *  shorter (both when they differ); a one-off email's name, else its subject. */
export function emailTitle(e) {
  if (e.kind === 'one_off') return e.name || e.subject || 'Untitled email'
  const names = [e.step_name, e.template_name].filter(Boolean)
  if (!names.length) return e.sequence_name || 'Campaign step'
  return names.reduce((a, b) => (b.length < a.length ? b : a))
}

/** The one line under a club's name: where its trial stands today. */
export function statusLine(club, cal, today) {
  const t = cal?.trial || {}
  if (club.status === 'paying') return t.end ? `Paying · trial ran to ${fmtDay(t.end)}` : 'Paying'
  if (club.status === 'trial_ended') return t.end ? `Trial ended ${fmtDay(t.end)}, not converted` : 'Trial ended'
  if (club.status === 'paused' || club.status === 'archived') return club.status === 'paused' ? 'Paused' : 'Archived'
  if (!t.start) return 'No trial dates on record'
  if (today < t.start) return `Starts ${fmtDay(t.start)}${t.end ? ` · ${trialLength(cal)} days` : ''}`
  if (!t.end) return `Day ${dayNumber(cal, today)} · no end date set`
  const left = diffDays(today, t.end)
  const len = trialLength(cal)
  if (left < 0) return `Trial ended ${fmtDay(t.end)}`
  return `Day ${Math.min(dayNumber(cal, today), len)} of ${len} · ${left === 0 ? 'ends today' : `${left} ${left === 1 ? 'day' : 'days'} left`}`
}

/** The clubs a period shows: those with a bar on any of its days, in the list's own order. */
export function clubsInPeriod(clubs, calendar, days, today) {
  return clubs.filter((c) => {
    const cal = calendar?.clubs?.[c.org_id]
    return cal && days.some((d) => barKind(cal, d, today))
  })
}
