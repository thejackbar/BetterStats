import { useEffect, useId, useState } from 'react'
import { api } from '../lib/api'
import { PbSpinner } from '../lib/presskit'

// A club types how one of its batters was out, for a synced match whose Cricket Australia card has the
// how-out blank or wrong (older MyCricket and PlayHQ cards often left it empty). The typed line shows on
// this club's scorecard and counts in its stats: a batter out for 0 becomes a duck, a bowled counts as
// bowled. Whether the batter was out stays as the card has it, and the catches and wickets the card
// credits do not change.

const inputCls = 'w-full min-w-0 px-2 py-1.5 rounded bg-pb-surface2 border border-pb-hairline text-sm text-pb-text'
const labelCls = 'block font-mono text-[9px] tracking-wide2 text-pb-faintest mb-1 uppercase'

function draftFrom(b) {
  const t = b.typed
  return {
    method: t?.method || '',
    fielder_name: t?.fielder_name || '',
    bowler_name: t?.bowler_name || '',
    caught_behind: !!t?.caught_behind,
  }
}

function previewLine(d, methods) {
  const m = methods.find(x => x.key === d.method)
  if (!m) return null
  const f = m.fielder ? d.fielder_name.trim() : ''
  const b = m.bowler ? d.bowler_name.trim() : ''
  const fk = f && d.caught_behind && d.method === 'c' ? `†${f}` : f
  switch (d.method) {
    case 'c': return fk && b ? `c ${fk} b ${b}` : fk ? `c ${fk}` : b ? `caught b ${b}` : 'caught'
    case 'c&b': return b ? `c & b ${b}` : 'caught and bowled'
    case 'b': return b ? `b ${b}` : 'bowled'
    case 'lbw': return b ? `lbw b ${b}` : 'lbw'
    case 'st': return f && b ? `st ${f} b ${b}` : f ? `st ${f}` : b ? `stumped b ${b}` : 'stumped'
    case 'run out': return f ? `run out (${f})` : 'run out'
    case 'hit wicket': return b ? `hit wicket b ${b}` : 'hit wicket'
    default: return m.label.toLowerCase()
  }
}

function BatterRow({ gameId, inningsNumber, batter, methods, listId, onChanged }) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(() => draftFrom(batter))
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)

  useEffect(() => { setDraft(draftFrom(batter)) }, [batter])

  const m = methods.find(x => x.key === draft.method)
  const preview = previewLine(draft, methods)
  const shown = batter.typed?.line || batter.card_text

  async function run(fn) {
    setBusy(true); setErr(null)
    try {
      const res = await fn()
      onChanged(res)
      setOpen(false)
    } catch (e) {
      setErr(e.message || 'That did not save.')
    } finally {
      setBusy(false)
    }
  }

  const save = () => run(() => api.saveDismissal(gameId, inningsNumber, batter.batting_position, {
    method: draft.method,
    fielder_name: m?.fielder ? (draft.fielder_name.trim() || null) : null,
    bowler_name: m?.bowler ? (draft.bowler_name.trim() || null) : null,
    caught_behind: draft.method === 'c' ? draft.caught_behind : null,
  }))
  const reset = () => {
    if (!window.confirm(`Remove the how-out you typed for ${batter.name} and show Cricket Australia's line again?`)) return
    run(() => api.resetDismissal(gameId, inningsNumber, batter.batting_position))
  }

  return (
    <li className="py-2.5 pb-hairline-t first:border-t-0" data-testid={`dismissal-row-${inningsNumber}-${batter.batting_position}`}>
      <div className="flex items-start gap-3">
        <span className="font-mono text-[11px] text-pb-faintest w-5 shrink-0 pt-0.5">{batter.batting_position}</span>
        <div className="flex-1 min-w-0">
          <p className="text-sm text-pb-text font-semibold truncate">
            {batter.name} <span className="font-mono text-[11px] text-pb-faint font-normal">{batter.runs ?? '—'}{batter.balls != null ? ` (${batter.balls})` : ''}</span>
          </p>
          <p className="font-mono text-[11px] mt-0.5 break-words">
            {shown
              ? <span className="text-pb-faint">{shown}</span>
              : <span className="text-pb-amber">Blank on the card</span>}
            {batter.typed && <span className="text-pb-faintest ml-1.5">(club)</span>}
          </p>
        </div>
        {!open && (
          <button type="button" onClick={() => setOpen(true)} data-testid="dismissal-edit"
            className="font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-accent shrink-0 pt-0.5">
            {batter.typed || batter.card_blank ? 'EDIT' : 'CORRECT'}
          </button>
        )}
      </div>

      {open && (
        <div className="mt-3 ml-8">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 items-end">
            <label className="block min-w-0">
              <span className={labelCls}>How out</span>
              <select className={inputCls} value={draft.method} aria-label="How out"
                onChange={e => setDraft(d => ({ ...d, method: e.target.value }))}>
                <option value="">Pick one</option>
                {methods.map(x => <option key={x.key} value={x.key}>{x.label}</option>)}
              </select>
            </label>
            {m?.fielder && (
              <label className="block min-w-0">
                <span className={labelCls}>{draft.method === 'st' ? 'Keeper' : 'Fielder'}</span>
                <input className={inputCls} list={listId} value={draft.fielder_name} maxLength={60} aria-label="Fielder"
                  onChange={e => setDraft(d => ({ ...d, fielder_name: e.target.value }))} />
              </label>
            )}
            {m?.bowler && (
              <label className="block min-w-0">
                <span className={labelCls}>Bowler</span>
                <input className={inputCls} list={listId} value={draft.bowler_name} maxLength={60} aria-label="Bowler"
                  onChange={e => setDraft(d => ({ ...d, bowler_name: e.target.value }))} />
              </label>
            )}
          </div>
          {draft.method === 'c' && (
            <label className="flex items-center gap-2 mt-2 text-xs text-pb-dim">
              <input type="checkbox" checked={draft.caught_behind}
                onChange={e => setDraft(d => ({ ...d, caught_behind: e.target.checked }))} />
              Caught by the keeper
            </label>
          )}
          <p className="text-[11px] text-pb-faint mt-2">
            {preview
              ? <>Will read <span className="text-pb-text font-mono">{preview}</span>. Names are optional.</>
              : 'Pick how the batter was out. Names are optional.'}
          </p>
          <div className="flex flex-wrap items-center gap-3 mt-2">
            <button type="button" onClick={save} disabled={busy || !draft.method}
              className="px-3 py-1.5 rounded font-mono text-[10px] tracking-wide2 font-semibold disabled:opacity-50"
              style={{ background: 'var(--pb-accent)', color: 'var(--pb-on-accent)' }}>
              {busy ? 'SAVING…' : 'SAVE'}
            </button>
            <button type="button" onClick={() => { setOpen(false); setDraft(draftFrom(batter)); setErr(null) }} disabled={busy}
              className="font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text">
              CANCEL
            </button>
            {batter.typed && (
              <button type="button" onClick={reset} disabled={busy}
                className="font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-red">
                USE CRICKET AUSTRALIA&apos;S LINE
              </button>
            )}
          </div>
          {err && <p className="text-[11px] text-pb-red mt-2">{err}</p>}
        </div>
      )}
    </li>
  )
}

function InningsDismissals({ gameId, inn, methods, onChanged, showHeading }) {
  const listId = `dismissal-names-${useId().replace(/:/g, '')}`
  // Blank lines first: they are why the club opened this.
  const batters = [...inn.batters].sort((a, b) =>
    (Number(b.card_blank && !b.typed) - Number(a.card_blank && !a.typed)) || (a.batting_position - b.batting_position))
  const blanks = inn.batters.filter(b => b.card_blank && !b.typed).length
  return (
    <div data-testid={`dismissals-innings-${inn.innings_number}`}>
      {showHeading && (
        <p className="font-mono text-[10px] tracking-wide2 text-pb-faintest mb-1 uppercase">Innings {inn.innings_number}</p>
      )}
      <p className="text-xs text-pb-dim mb-1">
        {inn.batting_team ? <span className="text-pb-text font-semibold">{inn.batting_team}. </span> : null}
        {inn.batters.length === 0
          ? 'Nobody was out in this innings.'
          : blanks > 0
            ? `${blanks} of ${inn.batters.length} dismissals have no how-out on the card.`
            : `${inn.batters.length} dismissals.`}
      </p>
      <datalist id={listId}>
        {(inn.names || []).map(n => <option key={n} value={n} />)}
      </datalist>
      <ul>
        {batters.map(b => (
          <BatterRow key={b.batting_position} gameId={gameId} inningsNumber={inn.innings_number} batter={b}
            methods={methods} listId={listId} onChanged={onChanged} />
        ))}
      </ul>
    </div>
  )
}

export default function DismissalEditor({ gameId, onClose, onSaved }) {
  const [state, setState] = useState({ loading: true, innings: [], methods: [], error: null })
  const [changed, setChanged] = useState(false)
  const [note, setNote] = useState(null)

  useEffect(() => {
    let alive = true
    api.getDismissalEditor(gameId)
      .then(d => { if (alive) setState({ loading: false, innings: d.innings || [], methods: d.methods || [], error: null }) })
      .catch(e => { if (alive) setState(s => ({ ...s, loading: false, error: e.message })) })
    return () => { alive = false }
  }, [gameId])

  function replace(res) {
    setChanged(true)
    setNote(res.summary || null)
    setState(s => ({ ...s, innings: res.innings || [], methods: res.methods || s.methods }))
  }

  const close = () => (changed ? onSaved() : onClose())

  return (
    <div className="fixed inset-0 z-50 flex items-start sm:items-center justify-center bg-black/60 px-4 py-6 overflow-y-auto" onClick={close}>
      <div className="pb-card w-full max-w-xl p-5" onClick={e => e.stopPropagation()} data-testid="dismissal-editor">
        <p className="font-mono text-[10px] tracking-wide3 text-pb-faint mb-2">EDIT HOW OUT</p>
        <p className="text-xs text-pb-faint mb-4">
          Where Cricket Australia&apos;s card has a how-out blank or wrong, enter it from your scorebook. It shows on
          your club&apos;s scorecard and counts in your stats, so a batter out for 0 counts as a duck. Whether a batter
          was out stays as the card has it, and the catches and wickets on the card do not change.
        </p>

        {state.loading && <div className="py-6 flex justify-center"><PbSpinner /></div>}
        {state.error && <p className="text-pb-red text-sm">{state.error}</p>}
        {!state.loading && !state.error && state.innings.length === 0 && (
          <p className="text-sm text-pb-faint">Your club did not bat in this match, so there is nothing to edit.</p>
        )}

        {state.innings.map(inn => (
          <div key={inn.innings_number} className="mb-6 last:mb-0">
            <InningsDismissals gameId={gameId} inn={inn} methods={state.methods} onChanged={replace}
              showHeading={state.innings.length > 1} />
          </div>
        ))}

        {note && <p className="text-[11px] text-pb-faint mt-3" data-testid="dismissal-note">{note}</p>}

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
