import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../../lib/api'
import AdminLayout from '../../components/admin/AdminLayout'
import { DEFAULT_SORT, SORT_COLUMNS, nextSort, sortClubs } from '../../lib/trialSummarySort'
import TrialSummaryCalendar from './TrialSummaryCalendar'

// Better HQ > Reporting > Trial Summary. One row per club that signed up or went on a trial
// (services/trial_summary.py): when it signed up, what it is trialling, how much its own people
// have used the platform, and when the trial ends. Read only; every figure is read fresh.

const STATUS = {
  on_trial: { label: 'On trial', cls: 'border-sky-500/40 text-sky-300 bg-sky-500/10' },
  paying: { label: 'Paying', cls: 'border-emerald-500/40 text-emerald-300 bg-emerald-500/10' },
  trial_ended: { label: 'Trial ended', cls: 'border-red-500/40 text-red-300 bg-red-500/10' },
  paused: { label: 'Paused', cls: 'border-pb-hairline text-pb-dim' },
  archived: { label: 'Archived', cls: 'border-pb-hairline text-pb-faint' },
  no_modules: { label: 'No modules', cls: 'border-pb-hairline text-pb-faint' },
}

const FROM_LABEL = {
  registration: 'the date they registered',
  trial_start: 'their first trial start (no registration on record)',
  first_module: 'their first module (no registration or trial start on record)',
}
const CONTACT_LABEL = {
  club_admin: 'Club admin',
  club_directory: 'From the Club Directory (no club member has an email)',
  club_settings: "The club's contact email",
}

// Chips, in the order someone working through trials would use them.
const CHIPS = [
  { key: 'active', label: 'Current', test: (c) => !['archived', 'paused'].includes(c.status) },
  { key: 'ending_soon', label: 'Ending soon', test: (c) => c.ending_soon },
  { key: 'on_trial', label: 'On trial', test: (c) => c.status === 'on_trial' },
  { key: 'new', label: 'Signed up this week', test: (c, now) => c.signed_up_at && now - new Date(c.signed_up_at) <= 7 * 86400000 },
  { key: 'repeat', label: 'Registered again', test: (c) => (c.registrations?.count || 0) > 1 },
  { key: 'trial_ended', label: 'Trial ended', test: (c) => c.status === 'trial_ended' },
  { key: 'paying', label: 'Paying', test: (c) => c.status === 'paying' },
  { key: 'all', label: 'All, including paused and archived', test: () => true },
]

const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' }) : null)
const fmtShort = (iso) => (iso ? new Date(iso).toLocaleDateString('en-AU', { day: 'numeric', month: 'short' }) : null)
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
const areaName = (a) => a.replace(/[-_]/g, ' ').replace(/^\w/, (ch) => ch.toUpperCase())

function daysAgo(iso, now) {
  if (!iso) return null
  const d = Math.floor((now - new Date(iso)) / 86400000)
  return d <= 0 ? 'today' : d === 1 ? 'yesterday' : `${d} days ago`
}

function TrialEnd({ c, now }) {
  if (c.status === 'on_trial' || (c.status === 'paying' && c.trial_ends_at)) {
    if (c.trial_open_ended && !c.trial_ends_at) return <span className="text-pb-dim">No end date set</span>
    const left = c.days_left
    return (
      <span>
        <span className="text-pb-text">{fmtDate(c.trial_ends_at)}</span>
        <span data-testid="trial-days-left" className={`block text-[11px] ${c.ending_soon ? 'text-amber-300 font-medium' : 'text-pb-faint'}`}>
          {left <= 0 ? 'ends today' : `${plural(left, 'day')} left`}{c.status === 'paying' ? ' on an add-on trial' : ''}
        </span>
      </span>
    )
  }
  if (c.status === 'trial_ended' && c.trial_ended_at) {
    return (
      <span>
        <span className="text-pb-dim">{fmtDate(c.trial_ended_at)}</span>
        <span className="block text-[11px] text-red-300">ended {daysAgo(c.trial_ended_at, now)}</span>
      </span>
    )
  }
  return <span className="text-pb-faint">–</span>
}

// The activity cell: one plain line on use, one on what they used, one on when.
function Activity({ c, now, recentDays }) {
  const a = c.activity || {}
  if (!a.views) {
    return (
      <span data-testid="activity" className="text-pb-faint">
        {c.last_login_at ? `Signed in ${daysAgo(c.last_login_at, now)}, has not opened the admin since` : 'Has not used the admin yet'}
      </span>
    )
  }
  return (
    <span data-testid="activity" className="text-pb-dim">
      <span className="text-pb-text">Active {plural(a.active_days, 'day')}</span>
      {' '}({a.active_days_recent} in the last {recentDays}) · {plural(a.views, 'page view')} · {plural(a.active_people, 'person', 'people')}
      {a.top_areas?.length > 0 && (
        <span className="block text-[11px] text-pb-faint">Mostly {a.top_areas.map((t) => areaName(t.area)).join(', ')}</span>
      )}
      <span className="block text-[11px] text-pb-faint">Last active {daysAgo(a.last_active_at, now)}</span>
    </span>
  )
}

function Modules({ c }) {
  if (!c.modules?.length) return <span className="text-pb-faint">–</span>
  return (
    <span className="flex flex-wrap gap-1">
      {c.modules.map((m) => (
        <span key={m.module} title={m.status === 'trial_expired' ? 'Trial ended' : m.status === 'subscribed' ? 'Paid' : 'On trial'}
          className={`px-1.5 py-0.5 rounded border font-mono text-[10px] whitespace-nowrap ${
            m.status === 'subscribed' ? 'border-emerald-500/40 text-emerald-300'
              : m.status === 'trial_expired' ? 'border-pb-hairline text-pb-faint line-through'
                : 'border-sky-500/40 text-sky-300'}`}>
          {m.name}{m.status === 'subscribed' ? ' (paid)' : ''}
        </span>
      ))}
    </span>
  )
}

// A column heading that sorts the table. Declared here, not inside the page, so it is not remounted on every render.
function SortHeader({ col, sort, onSort }) {
  const on = sort.key === col
  return (
    <th className="px-3 py-2.5" aria-sort={on ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
      <button type="button" data-testid={`trial-sort-${col}`} data-sort-dir={on ? sort.dir : ''} onClick={() => onSort(col)}
        title={`Sort by ${SORT_COLUMNS[col].label.toLowerCase()}`}
        className={`inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-wide2 hover:text-pb-text ${on ? 'text-pb-text' : ''}`}>
        {SORT_COLUMNS[col].label}
        <span aria-hidden="true" className={on ? '' : 'opacity-30'}>{on ? (sort.dir === 'asc' ? '▲' : '▼') : '↕'}</span>
      </button>
    </th>
  )
}

// Where the club is: town and state, whichever of the two we know.
const placeOf = (c) => [c.town, c.state].filter(Boolean).join(', ')

// The CLUB cell's admin block: who runs the club here, whether PlayHQ lists them on the committee, and how
// many club admin users there are. Never guesses: with no listed committee to check against, it says so.
function ClubAdmin({ c }) {
  const a = c.admin
  const email = c.admin_email
  return (
    <span className="block mt-1.5 text-[11px]" title={CONTACT_LABEL[c.contact_source] || 'No contact on record'}>
      {a?.name || c.admin_name
        ? <span data-testid="trial-admin-name" className="block text-pb-dim">{a?.name || c.admin_name}</span>
        : null}
      {a?.name && a.role && (
        <span data-testid="trial-admin-role" title="A role PlayHQ lists for this club" className="block text-emerald-300">{a.role}</span>
      )}
      {a?.name && !a.role && a.on_committee === false && (
        <span data-testid="trial-admin-role" title="PlayHQ lists a committee for this club and this admin is not on it" className="block text-amber-300">
          Possibly not a committee member
        </span>
      )}
      {a?.name && !a.role && a.on_committee == null && (
        <span data-testid="trial-admin-role" title="PlayHQ lists no committee for this club, so there is nothing to check against" className="block text-pb-faint">
          No committee listed to check
        </span>
      )}
      {email
        ? <a href={`mailto:${email}`} className="text-pb-faint hover:underline break-all">{email}</a>
        : <span className="text-pb-faint">No contact on record</span>}
      {c.contact_source === 'club_directory' && <span className="block text-[10px] text-pb-faint">from the Club Directory</span>}
      {a && (
        <span data-testid="trial-admin-count" className={`block ${a.count === 0 ? 'text-amber-300' : 'text-pb-faint'}`}>
          {a.count === 0 ? 'No club admin users yet' : plural(a.count, 'club admin user')}
        </span>
      )}
    </span>
  )
}

// The SIGNED UP cell's repeat flag: a club that registered, let its trial run out and registered again.
function Repeat({ c }) {
  const r = c.registrations
  if (!r || r.count < 2) return null
  return (
    <span data-testid="trial-repeat" title={`Registered on ${(r.at || []).map(fmtDate).join(', ')}`}>
      <span className="mt-1 inline-block rounded border border-amber-500/50 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
        Registered {r.count} times
      </span>
      <span className="block text-[11px] text-amber-300/80">latest {fmtDate(r.latest_at)}</span>
    </span>
  )
}

// The ACTIVITY cell's background lines: how much history the club holds and where it came from, how far
// through setup it is, and whether it has loaded its players' emails and mobiles.
function Background({ c }) {
  const h = c.history, st = c.setup, d = c.data || {}
  const loaded = (d.players_with_email || 0) > 0 || (d.players_with_mobile || 0) > 0
  return (
    <span className="block mt-1 text-[11px] text-pb-faint">
      {h && (
        <span data-testid="trial-history" className="block">
          {h.seasons === 0
            ? 'No season history yet'
            : `${plural(h.seasons, 'season')} of history: ${h.synced} from PlayHQ, ${h.manual} entered or imported`}
        </span>
      )}
      {st && st.total > 0 && <span data-testid="trial-setup" className="block">Setup: {st.done} of {plural(st.total, 'step')} done</span>}
      <span data-testid="trial-contacts" className={`block ${loaded ? '' : 'text-pb-faint'}`}>
        {loaded
          ? `Player contacts: ${plural(d.players_with_email || 0, 'email')} · ${plural(d.players_with_mobile || 0, 'mobile')}`
          : 'No player emails or mobiles loaded'}
        {(d.emails_imported || 0) > 0 ? ` · ${d.emails_imported} imported to Comms` : ''}
      </span>
    </span>
  )
}

export default function SuperTrialSummary() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [chip, setChip] = useState('active')
  const [sort, setSort] = useState(DEFAULT_SORT)
  const [q, setQ] = useState('')
  // List or Calendar, and the calendar's view, layout and date, live in the address so a link opens the same view.
  const [params, setParams] = useSearchParams()
  const view = params.get('view') === 'calendar' ? 'calendar' : 'list'
  const calView = ['month', 'week', 'day'].includes(params.get('cal')) ? params.get('cal') : 'month'
  const calLayout = params.get('layout') === 'grid' ? 'grid' : 'timeline'
  const calDate = /^\d{4}-\d{2}-\d{2}$/.test(params.get('date') || '') ? params.get('date') : null
  const [focus, setFocus] = useState(null)
  const setParam = (changes) => setParams((cur) => {
    const next = new URLSearchParams(cur)
    Object.entries(changes).forEach(([k, v]) => (v == null ? next.delete(k) : next.set(k, v)))
    return next
  }, { replace: true })
  const openInList = (orgId) => { setFocus(orgId); setParam({ view: null }) }

  useEffect(() => {
    api.superTrialSummary()
      .then((d) => { setData(d); setError('') })
      .catch((e) => setError(e.message || 'Could not load the trial summary.'))
  }, [])

  const now = useMemo(() => (data?.generated_at ? new Date(data.generated_at) : new Date()), [data])
  const clubs = useMemo(() => data?.clubs || [], [data])
  const counts = useMemo(() => Object.fromEntries(CHIPS.map((ch) => [ch.key, clubs.filter((c) => ch.test(c, now)).length])), [clubs, now])
  const shown = useMemo(() => {
    const test = CHIPS.find((ch) => ch.key === chip)?.test || (() => true)
    const needle = q.trim().toLowerCase()
    return sortClubs(clubs.filter((c) => test(c, now) && (!needle || (c.name || '').toLowerCase().includes(needle))), sort)
  }, [clubs, chip, sort, q, now])
  const recentDays = data?.recent_days || 7

  // A club opened from the calendar: bring its row into view and mark it for a moment.
  useEffect(() => {
    if (!focus || view !== 'list') return undefined
    const row = document.getElementById(`trial-row-${focus}`)
    if (row) row.scrollIntoView({ block: 'center' })
    const t = setTimeout(() => setFocus(null), 2500)
    return () => clearTimeout(t)
  }, [focus, view, shown])

  return (
    <AdminLayout>
      <div className="max-w-[1400px] mx-auto p-4 sm:p-6">
        <div className="mb-5">
          <h1 className="text-xl font-semibold text-pb-text">Trial Summary</h1>
          <p className="text-sm text-pb-dim mt-1">
            Every club that signed up or went on a trial: when, what it is trialling, how much its own people have used
            the platform, and when the trial ends.
          </p>
          <p className="text-xs text-pb-faint mt-2 max-w-3xl">
            Activity counts signed-in page views by the club&rsquo;s own people, never our team. &ldquo;Ending soon&rdquo; is
            {' '}{data?.ending_soon_days ?? 3} days or fewer, the same window as the trial emails and the All Clubs page.
          </p>
        </div>

        {error && <p className="text-sm text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-4 py-3 mb-4">{error}</p>}

        <div className="flex flex-wrap items-center gap-1.5 mb-3">
          <span className="inline-flex rounded-lg border border-pb-hairline overflow-hidden mr-2" role="group" aria-label="View">
            {[['list', 'List'], ['calendar', 'Calendar']].map(([k, label]) => (
              <button key={k} type="button" data-testid={`trial-view-${k}`} aria-pressed={view === k}
                onClick={() => setParam({ view: k === 'calendar' ? 'calendar' : null })}
                className={`px-3 py-1 text-xs ${view === k ? 'bg-pb-surface2 text-pb-text' : 'text-pb-dim hover:text-pb-text'}`}>{label}</button>
            ))}
          </span>
          {CHIPS.map((ch) => (
            <button key={ch.key} type="button" data-testid={`trial-chip-${ch.key}`} aria-pressed={chip === ch.key} onClick={() => setChip(ch.key)}
              className={`px-2 py-1 rounded-full border font-mono text-[10px] ${chip === ch.key ? 'border-pb-accent bg-pb-accent/15 text-pb-text' : 'border-pb-hairline text-pb-dim hover:border-pb-dim'}`}>
              {ch.label} <span data-testid={`trial-chip-count-${ch.key}`} className="opacity-70">{data ? counts[ch.key] : ''}</span>
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2 mb-4">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search club name" data-testid="trial-search"
            className="w-full sm:w-auto sm:flex-1 sm:min-w-[220px] bg-pb-surface2 border pb-hairline rounded px-3 py-1.5 text-pb-text text-sm focus:outline-none focus:border-pb-accent" />
        </div>

        {!data && !error && <p className="text-sm text-pb-dim">Loading&hellip;</p>}
        {data && clubs.length === 0 && (
          <div className="pb-card p-8 text-center text-sm text-pb-dim" data-testid="trial-empty">No club has signed up or started a trial yet.</div>
        )}
        {data && clubs.length > 0 && shown.length === 0 && (
          <div className="pb-card p-6 text-center text-sm text-pb-dim" data-testid="trial-no-match">No club matches those filters.</div>
        )}

        {view === 'calendar' && data && shown.length > 0 && (
          <TrialSummaryCalendar clubs={shown} view={calView} layout={calLayout} cursor={calDate}
            onChange={(c) => setParam({ ...('cal' in c ? { cal: c.cal === 'month' ? null : c.cal } : {}),
              ...('layout' in c ? { layout: c.layout === 'timeline' ? null : c.layout } : {}),
              ...('date' in c ? { date: c.date } : {}) })}
            onOpenClub={openInList} />
        )}

        {view === 'list' && shown.length > 0 && (
          <div className="pb-card overflow-x-auto" data-testid="trial-table">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left font-mono text-[10px] tracking-wide2 uppercase text-pb-faint border-b pb-hairline">
                  <SortHeader col="club" sort={sort} onSort={(k) => setSort((cur) => nextSort(cur, k))} />
                  <SortHeader col="signed_up" sort={sort} onSort={(k) => setSort((cur) => nextSort(cur, k))} />
                  <th className="px-3 py-2.5">Modules</th>
                  <SortHeader col="trial_end" sort={sort} onSort={(k) => setSort((cur) => nextSort(cur, k))} />
                  <SortHeader col="activity" sort={sort} onSort={(k) => setSort((cur) => nextSort(cur, k))} />
                </tr>
              </thead>
              <tbody>
                {shown.map((c) => (
                  <tr key={c.org_id} id={`trial-row-${c.org_id}`} data-testid="trial-row" data-focused={focus === c.org_id ? 'true' : undefined}
                    className={`border-b pb-hairline align-top hover:bg-pb-surface2/40 ${focus === c.org_id ? 'bg-violet-500/15' : c.ending_soon ? 'bg-amber-500/5' : ''}`}>
                    <td className="px-3 py-2.5 min-w-[180px] max-w-[260px]">
                      <span className="block font-medium text-pb-text">
                        {c.slug ? <a href={`/${c.slug}`} target="_blank" rel="noopener noreferrer" className="hover:underline">{c.name}</a> : c.name}
                      </span>
                      <span data-testid="trial-status" className={`mt-1 inline-block px-1.5 py-0.5 rounded-full border font-mono text-[9px] uppercase whitespace-nowrap ${STATUS[c.status]?.cls || ''}`}>
                        {STATUS[c.status]?.label || c.status}
                      </span>
                      {placeOf(c) && <span data-testid="trial-place" className="block mt-1 text-[11px] text-pb-faint">{placeOf(c)}</span>}
                      <ClubAdmin c={c} />
                    </td>
                    <td className="px-3 py-2.5 min-w-[130px] max-w-[190px]" title={c.signed_up_from ? `Dated from ${FROM_LABEL[c.signed_up_from]}` : 'No sign-up date on record'}>
                      <span className="block text-pb-text whitespace-nowrap">{fmtDate(c.signed_up_at) || 'Unknown'}</span>
                      <span className="block text-[11px] text-pb-faint">{c.signup_channel}{c.origin?.label ? ` · ${c.origin.label}` : ''}</span>
                      <Repeat c={c} />
                    </td>
                    <td className="px-3 py-2.5 min-w-[150px]"><Modules c={c} /></td>
                    <td className="px-3 py-2.5 whitespace-nowrap"><TrialEnd c={c} now={now} /></td>
                    <td className="px-3 py-2.5 min-w-[240px]">
                      <Activity c={c} now={now} recentDays={recentDays} />
                      <span data-testid="trial-data" className="block mt-1 text-[11px] text-pb-faint">
                        {plural(c.data?.players || 0, 'player')} · {plural(c.data?.games || 0, 'game')} ·{' '}
                        {c.data?.last_sync_at ? `synced ${fmtShort(c.data.last_sync_at)}` : 'never synced'}
                        {c.data?.last_sync_status === 'error' ? ' · last sync failed' : ''}
                      </span>
                      <Background c={c} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && <p className="font-mono text-[10px] text-pb-faintest mt-3">{shown.length} of {clubs.length} clubs{view === 'calendar' ? ' match the filters; the calendar shows those whose trial falls in this period' : ''}</p>}
      </div>
    </AdminLayout>
  )
}
