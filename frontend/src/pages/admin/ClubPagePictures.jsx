import { useEffect, useState } from 'react'
import { api } from '../../lib/api'

// All Clubs, Super Admin: draw (or redraw) the picture of each club's live home page, the one trial
// email 01 embeds. It acts on the list the page is showing right now, so the page's own filters are the
// way to choose clubs. The server draws one club at a time in the background and this polls it.

const STATUS_LABEL = { drawn: 'Drawn', waiting: 'Waiting for data', failed: 'Failed' }
const STATUS_COLOR = { drawn: 'var(--pb-accent)', waiting: 'var(--pb-faint)', failed: 'var(--pb-red)' }

export default function ClubPagePictures({ clubs }) {
  const [bulk, setBulk] = useState(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [skipped, setSkipped] = useState([])

  // Pick up a run that is already going (a page reload mid-run).
  useEffect(() => {
    let live = true
    api.superClubPagePicturesStatus().then((b) => { if (live) setBulk(b) }).catch(() => {})
    return () => { live = false }
  }, [])

  // Poll while a list is running.
  useEffect(() => {
    if (!bulk?.running) return undefined
    const t = setInterval(() => {
      api.superClubPagePicturesStatus().then(setBulk).catch(() => {})
    }, 3000)
    return () => clearInterval(t)
  }, [bulk?.running])

  const count = clubs.length
  const running = !!bulk?.running

  const start = async () => {
    if (!count || running) return
    const ok = window.confirm(
      `Draw the home page picture for ${count} club${count === 1 ? '' : 's'}?\n\n`
      + 'Each club is drawn again even if it already has a picture. They are drawn one after another in the background. '
      + 'Clubs that are archived, behind a Draft PIN or have no games yet are skipped.',
    )
    if (!ok) return
    setBusy(true)
    setNote('')
    setSkipped([])
    try {
      const r = await api.superBuildClubPagePictures(clubs.map((c) => c.id))
      setBulk(r.bulk)
      setSkipped(r.skipped || [])
      setNote(r.started
        ? `Started: ${r.queued} club${r.queued === 1 ? '' : 's'}${r.skipped?.length ? `, ${r.skipped.length} skipped` : ''}.`
        : (r.reason || 'Nothing was started.'))
    } catch (err) {
      setNote(err.message || 'Could not start drawing.')
    } finally {
      setBusy(false)
    }
  }

  const cancel = async () => {
    try {
      const r = await api.superCancelClubPagePictures()
      setBulk(r.bulk)
      setNote('Stopping after the club being drawn now.')
    } catch (err) {
      setNote(err.message || 'Could not cancel.')
    }
  }

  const total = bulk?.total || 0
  const done = bulk?.done || 0
  const pct = total ? Math.min(100, Math.round((done / total) * 100)) : 0
  const showPanel = running || (bulk && bulk.total > 0) || skipped.length > 0

  return (
    <div className="mb-3" data-testid="club-page-pictures">
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={start}
          disabled={!count || busy || running}
          title="Draw, or redraw, the picture of each listed club's live home page, as used in trial email 01"
          data-testid="club-page-pictures-button"
          className="px-3 py-1.5 rounded font-mono text-[10px] tracking-wide2 border pb-hairline text-pb-faint hover:text-pb-text transition-colors disabled:opacity-50"
        >
          {busy ? 'Starting…' : running ? 'Drawing…' : `Build home page pictures (${count})`}
        </button>
        {note && <span className="font-mono text-[11px]" style={{ color: 'var(--pb-accent)' }}>{note}</span>}
      </div>

      {showPanel && (
        <div className="mt-2 p-3 rounded border pb-hairline bg-pb-surface2 font-mono text-[11px] text-pb-faint" data-testid="club-page-pictures-progress">
          {bulk && bulk.total > 0 && (
            <>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                <span className="text-pb-text">
                  {running ? `Drawing ${Math.min(done + 1, total)} of ${total}` : bulk.cancel ? `Stopped at ${done} of ${total}` : `Finished ${done} of ${total}`}
                  {running && bulk.current ? `: ${bulk.current}` : ''}
                </span>
                <span>{bulk.drawn} drawn</span>
                <span>{bulk.waiting} waiting for data</span>
                <span style={bulk.failed ? { color: 'var(--pb-red)' } : undefined}>{bulk.failed} failed</span>
                {running && (
                  <button type="button" onClick={cancel} className="underline hover:text-pb-text">Cancel</button>
                )}
              </div>
              <div className="mt-2 h-2 rounded bg-pb-bg overflow-hidden" role="progressbar" aria-label="Drawing progress"
                aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
                <div className="h-full" style={{ width: `${pct}%`, background: 'var(--pb-accent)' }} />
              </div>
            </>
          )}
          {bulk?.error && (
            <div className="mt-2" style={{ color: 'var(--pb-red)' }}>Stopped: {bulk.error}</div>
          )}
          {skipped.length > 0 && (
            <details className="mt-2">
              <summary className="cursor-pointer">{skipped.length} skipped</summary>
              <ul className="mt-1 max-h-40 overflow-y-auto">
                {skipped.map((s) => (
                  <li key={s.ref} className="truncate">{s.name || s.ref}: {s.why}</li>
                ))}
              </ul>
            </details>
          )}
          {bulk?.results?.length > 0 && (
            <details className="mt-2" open={!running && bulk.failed + bulk.waiting > 0}>
              <summary className="cursor-pointer">Results (last {bulk.results.length})</summary>
              <ul className="mt-1 max-h-48 overflow-y-auto">
                {[...bulk.results].reverse().map((r) => (
                  <li key={r.org_id} className="flex gap-2 min-w-0">
                    <span className="shrink-0 w-32" style={{ color: STATUS_COLOR[r.status] }}>{STATUS_LABEL[r.status] || r.status}</span>
                    <span className="min-w-0 truncate"><span className="text-pb-text">{r.name || r.slug}</span>{r.detail ? `: ${r.detail}` : ''}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}
    </div>
  )
}
