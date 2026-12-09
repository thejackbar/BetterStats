// How the Trial Summary (Better HQ > Reporting) orders its rows: a column and a direction, chosen by
// clicking a column heading. Pure functions, so the screen and its checks read the same code.
//
// THE RULE: a column sorts by what that column SHOWS, never by a value it does not show. The Trial ends
// column reads
//   * a running trial (on trial, or paying with a running add-on trial): `trial_ends_at`;
//   * an ended trial: `trial_ended_at` (the latest module trial to lapse);
//   * anything else (no trial, open-ended, paused): a dash or "No end date set".
// Running and ended trials sort together as one run of dates. Before this, only a running trial carried a
// sort key and every other row tied, so ended trials sat in the order the server sent them (newest
// sign-up), not in order of when their trial ended.
//
// A club with nothing to sort on (no date, no sign-up on record) is ALWAYS last, whichever direction is
// chosen: flipping the direction reverses the dated rows, it does not bring the blank ones to the top.

const ms = (iso) => {
  const t = iso ? Date.parse(iso) : NaN
  return Number.isNaN(t) ? null : t
}

/** The date the Trial ends column shows for a club, and whether that trial is still running.
 *  `ms` is null when the column shows no date (dash, or "No end date set"). */
export function trialEndOf(c) {
  if (c.status === 'on_trial' || (c.status === 'paying' && c.trial_ends_at)) return { ms: ms(c.trial_ends_at), running: true }
  if (c.status === 'trial_ended' && c.trial_ended_at) return { ms: ms(c.trial_ended_at), running: false }
  return { ms: null, running: false }
}

const num = (x, y) => x - y
const text = (x, y) => x.localeCompare(y, 'en', { sensitivity: 'base', numeric: true })

/** The sortable columns, in table order. `value` is what the column is sorted on (null = nothing to sort
 *  on, so last); `compare` orders two non-null values ascending. */
export const SORT_COLUMNS = {
  club: { label: 'Club', value: (c) => (c.name || '').trim() || null, compare: text },
  signed_up: { label: 'Signed up', value: (c) => ms(c.signed_up_at), compare: num },
  trial_end: { label: 'Trial ends', value: (c) => trialEndOf(c).ms, compare: num },
  // Fewest active days first when ascending; clubs level on days, the fewer page views first.
  activity: {
    label: 'Activity',
    value: (c) => [c.activity?.active_days || 0, c.activity?.views || 0],
    compare: (x, y) => (x[0] - y[0]) || (x[1] - y[1]),
  },
}

/** What the page opens on: Trial ends, latest date first. */
export const DEFAULT_SORT = { key: 'trial_end', dir: 'desc' }

/** The sort after a click on `key`'s heading: the same column flips direction, a new column starts
 *  ascending. */
export function nextSort(current, key) {
  if (current && current.key === key) return { key, dir: current.dir === 'asc' ? 'desc' : 'asc' }
  return { key, dir: 'asc' }
}

/** A sorted copy of `clubs`. Ties fall back to club name, A to Z, so the order never depends on the order the
 *  server sent (a club sorted by name falls back to newest sign-up instead). */
export function sortClubs(clubs, sort = DEFAULT_SORT) {
  const col = SORT_COLUMNS[sort.key] || SORT_COLUMNS[DEFAULT_SORT.key]
  const sign = sort.dir === 'asc' ? 1 : -1
  const byName = SORT_COLUMNS.club
  const tie = (a, b) => {
    if (col === byName) return SORT_COLUMNS.signed_up.compare(ms(b.signed_up_at) ?? -Infinity, ms(a.signed_up_at) ?? -Infinity) || 0
    return byName.compare(byName.value(a) || '', byName.value(b) || '')
  }
  return clubs.slice().sort((a, b) => {
    const x = col.value(a), y = col.value(b)
    if ((x == null) !== (y == null)) return x == null ? 1 : -1
    if (x != null) {
      const d = col.compare(x, y)
      if (d) return sign * d
    }
    return tie(a, b)
  })
}
