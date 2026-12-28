import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../../lib/api'

// All Clubs, Super Admin: rebuild the kept public-page answers (home boards, Leaderboard, Records, StatLab
// reports, player pages) for a chosen set of clubs. The server builds one club at a time.
//
// The set is "a group, narrowed by a search, minus the clubs unticked in the list". The group is independent
// of the page's own filters, so a Super Admin does not have to clear those first.

const DAY = 86400000
const INPUT_CLS = 'w-full bg-pb-surface2 border pb-hairline rounded px-2 py-1.5 text-pb-text text-sm focus:outline-none focus:border-pb-accent'
const norm = (s) => (s || '').toString().toLowerCase()

// `info` is the page's own clubTrialInfo(club), so "current trial" and "expired" mean the same here as on the
// page's trial chips.
export const REBUILD_GROUPS = [
  { key: 'all', label: 'All clubs in the list', test: () => true },
  { key: 'trialing', label: 'Current trials', hint: 'A trial that has not expired',
    test: (c, info) => info?.kind === 'trialing' || info?.kind === 'ending_soon' },
  { key: 'ending_soon', label: 'Trials ending soon', hint: 'Within 3 days',
    test: (c, info) => info?.kind === 'ending_soon' },
  { key: 'expired', label: 'Expired trials', test: (c, info) => info?.kind === 'expired' },
  { key: 'subscribed', label: 'Subscribed to BetterStats', hint: 'BetterStats subscription is active (paid)',
    test: (c) => (c.module_subscriptions || []).some((s) => s.module === 'core' && s.status === 'active') },
  { key: 'archived', label: 'Archived clubs', test: (c) => !!c.archived_at },
  { key: 'never', label: 'Never built', hint: 'Nothing kept yet for the public pages',
    test: (c) => !c.public_pages_built_at },
  { key: 'stale', label: 'Not built in the last week', hint: 'Never built, or built more than seven days ago. That is normal for a club that has not played since',
    test: (c) => !c.public_pages_built_at || Date.now() - new Date(c.public_pages_built_at).getTime() > 7 * DAY },
  { key: 'midweek', label: 'Regular mid-week games', hint: 'Played on Monday to Thursday in at least three of the last six weeks, so the Sunday and Monday syncs leave results waiting',
    test: (c) => !!c.fixture_spread?.needs_midweek_sync },
  { key: 'recent', label: 'Admin active in the last 30 days', hint: 'Clubs people are using now',
    test: (c) => !!c.last_active_at && Date.now() - new Date(c.last_active_at).getTime() < 30 * DAY },
]

// The next 02:00 on the browser's clock that is at least an hour away, as a datetime-local value.
const pad = (n) => String(n).padStart(2, '0')
const toLocalInput = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
export const next2am = (now = new Date()) => {
  const d = new Date(now)
  d.setHours(2, 0, 0, 0)
  if (d.getTime() <= now.getTime() + 3600000) d.setDate(d.getDate() + 1)
  return toLocalInput(d)
}
const ZONE = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone } catch { return '' } })()
const STATUS_LABEL = { pending: 'Waiting', running: 'Running', done: 'Done', cancelled: 'Cancelled', interrupted: 'Cut short', skipped: 'Missed' }

const fmtWhen = (iso) => (iso ? new Date(iso).toLocaleString('en-AU', { dateStyle: 'short', timeStyle: 'short' }) : 'never')

export default function PublicCacheRebuild({ clubs, trialInfo, showArchived, setShowArchived, onFinished }) {
  const [group, setGroup] = useState('all')
  const [search, setSearch] = useState('')
  const [skipped, setSkipped] = useState(() => new Set())
  const [bulk, setBulk] = useState(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [runAt, setRunAt] = useState(() => next2am())
  const [schedules, setSchedules] = useState([])
  const [schedBusy, setSchedBusy] = useState(false)
  const [schedNote, setSchedNote] = useState('')
  const wasRunning = useRef(false)

  const counts = useMemo(() => {
    const out = {}
    for (const g of REBUILD_GROUPS) out[g.key] = clubs.filter((c) => g.test(c, trialInfo(c))).length
    return out
  }, [clubs, trialInfo])

  const candidates = useMemo(() => {
    const g = REBUILD_GROUPS.find((x) => x.key === group) || REBUILD_GROUPS[0]
    const q = norm(search).trim()
    return clubs.filter((c) => {
      if (!g.test(c, trialInfo(c))) return false
      if (!q) return true
      return norm(`${c.name} ${c.short_name || ''} ${c.slug || ''}`).includes(q)
    })
  }, [clubs, group, search, trialInfo])

  const chosen = candidates.filter((c) => !skipped.has(c.id))

  const pickGroup = (key) => {
    setGroup(key)
    setSkipped(new Set())
    setNote('')
    // Archived clubs are only fetched when the page's "Show archived" is on.
    if (key === 'archived' && !showArchived) setShowArchived(true)
  }
  const toggleOne = (id) =>
    setSkipped((s) => {
      const n = new Set(s)
      if (n.has(id)) n.delete(id)
      else n.add(id)
      return n
    })
  const tickAll = () => setSkipped((s) => { const n = new Set(s); candidates.forEach((c) => n.delete(c.id)); return n })
  const tickNone = () => setSkipped((s) => { const n = new Set(s); candidates.forEach((c) => n.add(c.id)); return n })

  // Pick up a run that is already going (a page reload mid-run), and poll while one is.
  useEffect(() => {
    let live = true
    api.superPublicCachesBulkStatus().then((b) => { if (live) setBulk(b) }).catch(() => {})
    return () => { live = false }
  }, [])
  // Poll for as long as the panel is open: every 3 s during a run, every 10 s otherwise, so a scheduled run
  // that starts while the Super Admin is looking appears without a reload.
  useEffect(() => {
    const t = setInterval(() => {
      api.superPublicCachesBulkStatus().then(setBulk).catch(() => {})
    }, bulk?.running ? 3000 : 10000)
    return () => clearInterval(t)
  }, [bulk?.running])
  // While a run is going, keep the schedule list's own progress current too.
  useEffect(() => {
    if (!bulk?.running) return undefined
    loadSchedules()
    const t = setInterval(loadSchedules, 5000)
    return () => clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bulk?.running])
  useEffect(() => {
    if (wasRunning.current && bulk && !bulk.running) { onFinished?.(); loadSchedules() }
    wasRunning.current = !!bulk?.running
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bulk?.running])

  const start = async () => {
    if (!chosen.length) return
    const ok = window.confirm(
      `Rebuild the public pages of ${chosen.length} club${chosen.length === 1 ? '' : 's'}?\n\n`
      + 'They are built one after another in the background. Visitors keep seeing the old answers until each new one is ready.',
    )
    if (!ok) return
    setBusy(true)
    setNote('')
    try {
      const r = await api.superRebuildPublicCaches(chosen.map((c) => c.id))
      setBulk(r.bulk)
      setNote(r.started
        ? `Started: ${r.queued} club${r.queued === 1 ? '' : 's'}${r.skipped ? `, ${r.skipped} not found` : ''}.`
        : 'A rebuild is already running. Wait for it to finish or cancel it first.')
    } catch (err) {
      setNote(err.message || 'Could not start the rebuild.')
    } finally {
      setBusy(false)
    }
  }
  const cancel = async () => {
    try {
      const r = await api.superCancelPublicCachesBulk()
      setBulk(r.bulk)
      setNote('Cancelling after the club being built now.')
    } catch (err) {
      setNote(err.message || 'Could not cancel.')
    }
  }

  const loadSchedules = () =>
    api.superListPublicCacheSchedules().then((r) => setSchedules(r?.items || [])).catch(() => {})
  useEffect(() => {
    loadSchedules()
    const t = setInterval(loadSchedules, 30000)
    return () => clearInterval(t)
  }, [])

  const groupLabel = () => {
    const g = REBUILD_GROUPS.find((x) => x.key === group) || REBUILD_GROUPS[0]
    const q = search.trim()
    const unticked = candidates.length - chosen.length
    return `${g.label}${q ? ` matching "${q}"` : ''}${unticked ? `, ${unticked} unticked` : ''}`
  }
  const schedule = async () => {
    if (!chosen.length) return
    const when = new Date(runAt)
    if (!runAt || Number.isNaN(when.getTime())) { setSchedNote('Pick a date and time.'); return }
    if (when.getTime() < Date.now() + 60000) { setSchedNote('Pick a time at least a minute from now.'); return }
    setSchedBusy(true)
    setSchedNote('')
    try {
      const r = await api.superSchedulePublicCaches(chosen.map((c) => c.id), when.toISOString(), groupLabel())
      setSchedNote(`Scheduled ${r.clubs} club${r.clubs === 1 ? '' : 's'} for ${fmtWhen(r.run_at)}.`)
      loadSchedules()
    } catch (err) {
      setSchedNote(err.message || 'Could not schedule the rebuild.')
    } finally {
      setSchedBusy(false)
    }
  }
  const cancelSchedule = async (id) => {
    try {
      await api.superCancelPublicCacheSchedule(id)
      setSchedNote('Schedule cancelled.')
    } catch (err) {
      setSchedNote(err.message || 'Could not cancel that schedule.')
    }
    loadSchedules()
  }

  const nameOf = (id) => clubs.find((c) => c.id === id)?.name || id
  const running = !!bulk?.running
  // Inside the club being built. Best: the server's own fraction (units done across Records, Leaderboard, StatLab and
  // player pages, plus the queries inside a Records build). Next: which step it is on. Last: whole clubs only.
  const step = bulk?.running ? bulk.step : null
  const clubFraction = bulk?.running && typeof bulk.club_fraction === 'number' ? bulk.club_fraction : null
  const inClub = clubFraction != null
    ? clubFraction
    : (step ? Math.max(0, step.index - 1) / Math.max(step.of, 1) : 0)
  const fraction = bulk ? Math.min(1, (bulk.done + inClub) / Math.max(bulk.total, 1)) : 0
  const activeParts = bulk?.running && Array.isArray(bulk.parts)
    ? bulk.parts.filter((p) => p.state === 'building' && p.total > 0) : []
  const quiet = bulk?.running && typeof bulk.since_progress === 'number' ? Math.floor(bulk.since_progress) : null
  const pct = Math.floor(fraction * 100)
  const secs = (n) => (n >= 60 ? `${Math.floor(n / 60)} min ${Math.floor(n % 60)} s` : `${Math.floor(n)} s`)
  const failed = (bulk?.results || []).filter((r) => r.failures > 0)

  return (
    <div className="pb-card bg-pb-surface p-4 mb-5" data-testid="public-cache-rebuild">
      <h2 className="font-display font-bold text-base text-pb-text">Rebuild public pages</h2>
      <p className="font-mono text-[10px] text-pb-faintest mt-1 mb-3">
        Rebuilds the kept answers behind each club's home page, Leaderboard, Records, shared StatLab reports and
        player pages. Clubs are built one at a time, so a long list is a long background job.
      </p>

      {bulk && (bulk.running || bulk.finished_at) && (
        <div className="mb-3 p-3 rounded border pb-hairline bg-pb-surface2 font-mono text-[11px] text-pb-faint" data-testid="rebuild-progress">
          {bulk.running ? (
            <>
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                <span className="text-pb-text">
                  {`Building ${Math.min(bulk.done + 1, bulk.total)} of ${bulk.total}: ${nameOf(bulk.current)}`}
                </span>
                <span className="whitespace-nowrap">
                  {`${pct}% done`}
                  {bulk.failed > 0 ? `, ${bulk.failed} with failed pages` : ''}
                </span>
              </div>
              <div className="mt-2 h-2 rounded bg-pb-bg overflow-hidden" role="progressbar" aria-label="Rebuild progress"
                aria-valuemin={0} aria-valuemax={bulk.total} aria-valuenow={bulk.done}>
                <div className="h-full rounded transition-all duration-500"
                  style={{ width: `${pct}%`, background: 'var(--pb-accent)' }} />
              </div>
              {step && (
                <div className="mt-1.5" data-testid="rebuild-step">
                  {`Step ${step.index} of ${step.of}: ${step.label}${step.detail ? `, now on ${step.detail}` : ''} (${secs(step.seconds)}`}
                  {bulk.club_seconds != null ? `, ${secs(bulk.club_seconds)} on this club)` : ')'}
                </div>
              )}
              {activeParts.length > 0 && (
                <div className="mt-1" data-testid="rebuild-parts">
                  {activeParts.map((p) => `${p.label} ${p.done} of ${p.total}`).join(', ')}
                </div>
              )}
              {quiet != null && (
                <div className="mt-1" data-testid="rebuild-heartbeat">
                  {quiet < 3 ? 'Moving now.' : `Last progress ${secs(quiet)} ago.`}
                  {quiet >= 120 ? ' A single big step can take a few minutes; if this keeps climbing, check the backend logs.' : ''}
                </div>
              )}
              {bulk.cancel && <div className="mt-1.5">Stopping after the club being built now.</div>}
            </>
          ) : (
            `Finished ${bulk.done} of ${bulk.total} club${bulk.total === 1 ? '' : 's'} at ${fmtWhen(new Date(bulk.finished_at * 1000).toISOString())}.`
          )}
          {failed.length > 0 && (
            <div className="text-pb-red mt-1">
              Some pages did not build for: {failed.map((r) => nameOf(r.org_id)).join(', ')}. Run those again later.
            </div>
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-1.5 mb-3">
        {REBUILD_GROUPS.map((g) => (
          <button key={g.key} type="button" onClick={() => pickGroup(g.key)} title={g.hint || ''}
            className={`px-2.5 py-1 rounded font-mono text-[10px] border transition-colors ${
              group === g.key ? 'border-pb-accent text-pb-text' : 'border-pb-hairline text-pb-faint hover:text-pb-text'
            }`}>
            {g.label} ({counts[g.key] ?? 0})
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2 mb-2">
        <input value={search} onChange={(e) => setSearch(e.target.value)}
          placeholder="Search clubs by name or address"
          aria-label="Search clubs to rebuild" className={`${INPUT_CLS} sm:max-w-sm`} />
        <button type="button" onClick={tickAll} className="font-mono text-[10px] text-pb-faint hover:text-pb-text underline">Tick all shown</button>
        <button type="button" onClick={tickNone} className="font-mono text-[10px] text-pb-faint hover:text-pb-text underline">Untick all shown</button>
      </div>

      <div className="border pb-hairline rounded max-h-56 overflow-y-auto" data-testid="rebuild-club-list">
        {candidates.length === 0 && (
          <div className="px-3 py-3 font-mono text-[11px] text-pb-faint">
            {group === 'archived' && !showArchived ? 'Loading archived clubs…' : 'No clubs match.'}
          </div>
        )}
        {candidates.map((c) => (
          <label key={c.id} className="flex items-center gap-2 px-3 py-1.5 hover:bg-pb-surface2 cursor-pointer min-w-0">
            <input type="checkbox" checked={!skipped.has(c.id)} onChange={() => toggleOne(c.id)} />
            <span className="text-pb-text text-sm truncate min-w-0">{c.name}</span>
            <span className="font-mono text-[10px] text-pb-faintest whitespace-nowrap">/{c.slug}</span>
            {c.archived_at && <span className="font-mono text-[9px] uppercase text-pb-red whitespace-nowrap">Archived</span>}
            {c.fixture_spread?.needs_midweek_sync && (
              <span className="font-mono text-[9px] uppercase text-pb-faint whitespace-nowrap"
                title={`${c.fixture_spread.midweek} games on Monday to Thursday in the last ${c.fixture_spread.window_days} days, ${c.fixture_spread.weekend} at the weekend`}>
                Mid-week
              </span>
            )}
            <span className="ml-auto font-mono text-[10px] text-pb-faint whitespace-nowrap" title="When this club's newest kept public-page answer was built">
              {fmtWhen(c.public_pages_built_at)}
            </span>
          </label>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-3 mt-3">
        <button type="button" onClick={start} disabled={busy || running || chosen.length === 0}
          className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 font-semibold text-pb-bg disabled:opacity-50"
          style={{ background: 'var(--pb-accent)' }}>
          {busy ? 'STARTING…' : `REBUILD ${chosen.length} CLUB${chosen.length === 1 ? '' : 'S'}`}
        </button>
        {running && (
          <button type="button" onClick={cancel}
            className="px-3 py-2 rounded font-mono text-[10px] tracking-wide2 border pb-hairline text-pb-faint hover:text-pb-text">
            CANCEL
          </button>
        )}
        {note && <span className="font-mono text-[11px]" style={{ color: 'var(--pb-accent)' }}>{note}</span>}
      </div>

      <div className="mt-4 pt-3 border-t pb-hairline" data-testid="rebuild-schedule">
        <div className="font-mono text-[10px] text-pb-faint mb-1.5">Or schedule it for later{ZONE ? ` (times are ${ZONE})` : ''}</div>
        <div className="flex flex-wrap items-center gap-2">
          <input type="datetime-local" value={runAt} onChange={(e) => setRunAt(e.target.value)}
            aria-label="Rebuild at" className={`${INPUT_CLS} sm:max-w-[14rem]`} />
          <button type="button" onClick={() => setRunAt(next2am())}
            className="font-mono text-[10px] text-pb-faint hover:text-pb-text underline">Next 2am</button>
          <button type="button" onClick={schedule} disabled={schedBusy || chosen.length === 0}
            className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 font-semibold border pb-hairline text-pb-text hover:border-pb-faint disabled:opacity-50">
            {schedBusy ? 'SCHEDULING…' : `SCHEDULE ${chosen.length} CLUB${chosen.length === 1 ? '' : 'S'}`}
          </button>
          {schedNote && <span className="font-mono text-[11px]" style={{ color: 'var(--pb-accent)' }}>{schedNote}</span>}
        </div>
        {schedules.length > 0 && (
          <ul className="mt-3 space-y-1.5" data-testid="schedule-list">
            {schedules.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-pb-faint min-w-0">
                <span className="text-pb-text whitespace-nowrap">{fmtWhen(s.run_at)}</span>
                <span className="whitespace-nowrap">{s.clubs} club{s.clubs === 1 ? '' : 's'}</span>
                <span className="truncate min-w-0 max-w-full" title={s.label}>{s.label}</span>
                <span className={`px-1.5 py-0.5 rounded border pb-hairline whitespace-nowrap ${s.status === 'running' ? 'text-pb-text' : ''}`}>
                  {STATUS_LABEL[s.status] || s.status}{s.status === 'running' ? ` ${s.done}/${s.total}` : ''}
                  {s.status === 'done' && s.total ? ` ${s.done}/${s.total}` : ''}
                </span>
                {s.failed_clubs > 0 && <span className="text-pb-red whitespace-nowrap">{s.failed_clubs} with failed pages</span>}
                {s.note && <span className="w-full text-pb-faintest">{s.note}</span>}
                {s.status === 'pending' && (
                  <button type="button" onClick={() => cancelSchedule(s.id)}
                    className="underline hover:text-pb-text">Cancel</button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

    </div>
  )
}
