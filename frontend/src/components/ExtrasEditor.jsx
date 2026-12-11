import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import { PbSpinner } from '../lib/presskit'

// A club types the extras for an innings of a synced match whose Cricket Australia card has them missing or
// wrong (the book says 125, the card says 96 with no extras). The typed figure replaces the card's on this
// club's scorecard and in its team records. Nothing about any player changes.

const PARTS = [
  ['byes', 'Byes'],
  ['leg_byes', 'Leg byes'],
  ['wides', 'Wides'],
  ['no_balls', 'No balls'],
  ['penalties', 'Penalties'],
]
const str = v => (v == null ? '' : String(v))
const num = v => (v === '' || v == null ? null : Number(v))
const inputCls = 'w-full min-w-0 px-2 py-1.5 rounded bg-pb-surface2 border border-pb-hairline text-sm text-pb-text'

function draftFrom(inn) {
  const t = inn.typed
  const d = { extras_total: str(t?.extras_total) }
  for (const [k] of PARTS) d[k] = str(t?.[k])
  return d
}

function InningsExtras({ gameId, inn, onChanged }) {
  const [draft, setDraft] = useState(() => draftFrom(inn))
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const [note, setNote] = useState(null)

  useEffect(() => { setDraft(draftFrom(inn)) }, [inn])

  const split = PARTS.map(([k]) => num(draft[k])).filter(v => v != null && !Number.isNaN(v))
  const extras = split.length ? split.reduce((a, b) => a + b, 0) : num(draft.extras_total)
  const total = extras != null && !Number.isNaN(extras) ? inn.bat_runs + extras : null
  const cardTotal = inn.bat_runs + (inn.card_extras ?? 0)

  async function run(fn) {
    setBusy(true); setErr(null); setNote(null)
    try {
      const res = await fn()
      onChanged(res.innings)
      setNote(res.summary)
    } catch (e) {
      setErr(e.message || 'That did not save.')
    } finally {
      setBusy(false)
    }
  }

  const save = () => run(() => {
    const body = { extras_total: num(draft.extras_total) }
    for (const [k] of PARTS) body[k] = num(draft[k])
    return api.saveExtras(gameId, inn.innings_number, body)
  })
  const reset = () => {
    if (!window.confirm("Remove the extras you typed for this innings and show Cricket Australia's figure again?")) return
    run(() => api.resetExtras(gameId, inn.innings_number))
  }

  return (
    <div data-testid={`extras-innings-${inn.innings_number}`}>
      <p className="text-xs text-pb-dim mb-2">
        {inn.batting_team ? <span className="text-pb-text font-semibold">{inn.batting_team}. </span> : null}
        Batters scored {inn.bat_runs}. Cricket Australia has {inn.card_extras ?? 'no'} extras, so the card reads {cardTotal}.
      </p>
      {inn.typed?.batting_changed && (
        <p className="text-[11px] text-pb-amber mb-2">
          The batting on the card has changed since these extras were saved ({inn.typed.saved_bat_runs} then, {inn.bat_runs} now).
          Save again to bring the team records up to date.
        </p>
      )}
      <div className="grid grid-cols-3 sm:grid-cols-6 gap-2 items-end">
        {PARTS.map(([k, label]) => (
          <label key={k} className="block min-w-0">
            <span className="block font-mono text-[9px] tracking-wide2 text-pb-faintest mb-1 uppercase">{label}</span>
            <input type="number" min="0" inputMode="numeric" className={inputCls} value={draft[k]}
              onChange={e => setDraft(d => ({ ...d, [k]: e.target.value }))} />
          </label>
        ))}
        <label className="block min-w-0">
          <span className="block font-mono text-[9px] tracking-wide2 text-pb-faintest mb-1 uppercase">Total</span>
          <input type="number" min="0" inputMode="numeric" className={inputCls}
            value={split.length ? String(extras) : draft.extras_total} disabled={split.length > 0}
            onChange={e => setDraft(d => ({ ...d, extras_total: e.target.value }))} />
        </label>
      </div>
      <p className="text-[11px] text-pb-faint mt-2">
        Fill in the split if your book has it, or just the total.
        {total != null && <> The innings will read <span className="text-pb-text font-semibold">{total}</span>.</>}
      </p>
      <div className="flex flex-wrap items-center gap-3 mt-3">
        <button type="button" onClick={save} disabled={busy || extras == null}
          className="px-3 py-1.5 rounded font-mono text-[10px] tracking-wide2 font-semibold disabled:opacity-50"
          style={{ background: 'var(--pb-accent)', color: 'var(--pb-on-accent)' }}>
          {busy ? 'SAVING…' : 'SAVE EXTRAS'}
        </button>
        {inn.typed && (
          <button type="button" onClick={reset} disabled={busy}
            className="font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-red">
            USE CRICKET AUSTRALIA&apos;S FIGURE
          </button>
        )}
      </div>
      {note && <p className="text-[11px] text-pb-faint mt-2">{note}</p>}
      {err && <p className="text-[11px] text-pb-red mt-2">{err}</p>}
    </div>
  )
}

export default function ExtrasEditor({ gameId, onClose, onSaved }) {
  const [state, setState] = useState({ loading: true, innings: [], error: null })
  const [changed, setChanged] = useState(false)

  useEffect(() => {
    let alive = true
    api.getExtrasEditor(gameId)
      .then(d => { if (alive) setState({ loading: false, innings: d.innings || [], error: null }) })
      .catch(e => { if (alive) setState({ loading: false, innings: [], error: e.message }) })
    return () => { alive = false }
  }, [gameId])

  function replace(innings) {
    setChanged(true)
    setState(s => ({ ...s, innings }))
  }

  const close = () => (changed ? onSaved() : onClose())

  return (
    <div className="fixed inset-0 z-50 flex items-start sm:items-center justify-center bg-black/60 px-4 py-6 overflow-y-auto" onClick={close}>
      <div className="pb-card w-full max-w-xl p-5" onClick={e => e.stopPropagation()} data-testid="extras-editor">
        <p className="font-mono text-[10px] tracking-wide3 text-pb-faint mb-2">EDIT EXTRAS</p>
        <p className="text-xs text-pb-faint mb-4">
          Where Cricket Australia&apos;s card is missing the extras or has them wrong, enter them from your scorebook.
          Your figure shows on your club&apos;s scorecard and counts in your team records. Players&apos; figures do not change.
        </p>

        {state.loading && <div className="py-6 flex justify-center"><PbSpinner /></div>}
        {state.error && <p className="text-pb-red text-sm">{state.error}</p>}

        {state.innings.map(inn => (
          <div key={inn.innings_number} className="mb-6 last:mb-0">
            {state.innings.length > 1 && (
              <p className="font-mono text-[10px] tracking-wide2 text-pb-faintest mb-2 uppercase">Innings {inn.innings_number}</p>
            )}
            <InningsExtras gameId={gameId} inn={inn} onChanged={replace} />
          </div>
        ))}

        <div className="flex justify-end mt-5">
          <button type="button" onClick={close}
            className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text">
            {changed ? 'DONE' : 'CLOSE'}
          </button>
        </div>
      </div>
    </div>
  )
}
