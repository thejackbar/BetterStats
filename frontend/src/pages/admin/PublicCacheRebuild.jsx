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
  { key: 'stale', label: 'Not built in the last day', hint: 'Never built, or the newest answer is over 24 hours old',
    test: (c) => !c.public_pages_built_at || Date.now() - new Date(c.public_pages_built_at).getTime() > DAY },
  { key: 'recent', label: 'Admin active in the last 30 days', hint: 'Clubs people are using now',
    test: (c) => !!c.last_active_at && Date.now() - new Date(c.last_active_at).getTime() < 30 * DAY },
]

const fmtWhen = (iso) => (iso ? new Date(iso).toLocaleString('en-AU', { dateStyle: 'short', timeStyle: 'short' }) : 'never')

export default function PublicCacheRebuild({ clubs, trialInfo, showArchived, setShowArchived, onFinished }) {
  const [group, setGroup] = useState('all')
  const [search, setSearch] = useState('')
  const [skipped, setSkipped] = useState(() => new Set())
  const [bulk, setBulk] = useState(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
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
  useEffect(() => {
    if (!bulk?.running) return undefined
    const t = setInterval(() => {
      api.superPublicCachesBulkStatus().then(setBulk).catch(() => {})
    }, 3000)
    return () => clearInterval(t)
  }, [bulk?.running])
  useEffect(() => {
    if (wasRunning.current && bulk && !bulk.running) onFinished?.()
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

  const nameOf = (id) => clubs.find((c) => c.id === id)?.name || id
  const running = !!bulk?.running
  const failed = (bulk?.results || []).filter((r) => r.failures > 0)

  return (
    <div className="pb-card bg-pb-surface p-4 mb-5" data-testid="public-cache-rebuild">
      <h2 className="font-display font-bold text-base text-pb-text">Rebuild public pages</h2>
      <p className="font-mono text-[10px] text-pb-faintest mt-1 mb-3">
        Rebuilds the kept answers behind each club's home page, Leaderboard, Records, shared StatLab reports and
        player pages. Clubs are built one at a time, so a long list is a long background job.
      </p>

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

      {bulk && (bulk.running || bulk.finished_at) && (
        <div className="mt-3 font-mono text-[11px] text-pb-faint" data-testid="rebuild-progress">
          {bulk.running
            ? `Building ${Math.min(bulk.done + 1, bulk.total)} of ${bulk.total}: ${nameOf(bulk.current)}`
            : `Finished ${bulk.done} of ${bulk.total} club${bulk.total === 1 ? '' : 's'} at ${fmtWhen(new Date(bulk.finished_at * 1000).toISOString())}.`}
          {failed.length > 0 && (
            <div className="text-pb-red mt-1">
              Some pages did not build for: {failed.map((r) => nameOf(r.org_id)).join(', ')}. Run those again later.
            </div>
          )}
        </div>
      )}
    </div>
  )
}
