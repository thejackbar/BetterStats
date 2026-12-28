import { useState } from 'react'
import { Link } from 'react-router-dom'
import { reviewPerformers, defaultHeadlines, reviewLists, ROW_LISTS, ROW_FIELDS } from '../../../social/roundReviewPost'
import { pulledComps, LEADER_TABLES } from '../../../lib/performanceRound'

// The Round Review Data step (Association Socials): pick a round saved in the
// Performance Tracker and the grades to show, then what the open layout needs
// (headlines, a player, a leaderboard, milestone filters, a ladder). Figures
// always come from the round as the tracker read it; only the words are typed.
const INPUT = 'w-full min-w-0 bg-pb-surface2 border pb-hairline rounded px-2.5 py-1.5 text-sm text-pb-text'
const LABEL = 'font-mono text-[10px] tracking-wide2 text-pb-faint block mb-1'
const CHIP = (on) => `px-2 py-1 rounded-full border text-xs ${on ? 'border-pb-accent text-pb-accent' : 'pb-hairline text-pb-faint'}`

const SCOPES = [['match', 'In the match'], ['season', 'Season'], ['career', 'Career']]
const STATS = [['batting', 'Batting'], ['bowling', 'Bowling'], ['fielding', 'Fielding'], ['games', 'Games']]

function toggle(list, all, key) {
  const cur = list || all
  const next = cur.includes(key) ? cur.filter(k => k !== key) : [...cur, key]
  return next.length === all.length ? undefined : next
}

// One line of a row as the picker lists it.
function rowSummary(list, r) {
  if (list === 'results' || list === 'fixtures') {
    const mid = list === 'results' ? `${r.homeScore || ''} v ${r.awayScore || ''}` : 'v'
    return [`${r.home || ''} ${mid} ${r.away || ''}`.replace(/\s+/g, ' ').trim(), list === 'results' ? r.margin : r.when]
  }
  if (list === 'milestones') return [`${r.name || 'New milestone'}: ${r.title || ''}`, [r.club, r.detail].filter(Boolean).join(' · ')]
  if (list === 'board') return [`${r.name || 'New row'} ${r.value || ''}`, r.club]
  return [`${r.name || 'New row'} ${r.figure || ''}`, [r.team, r.opp ? `v ${r.opp}` : ''].filter(Boolean).join(' ')]
}

let ownSeq = 0
const newId = () => `${Date.now().toString(36)}${(ownSeq++).toString(36)}`

// The rows of one list: tick a row off the post, retype its words, or add a
// row of your own. "Clear all" leaves a blank list to add your own to.
function RowsEditor({ list, label, max, rows, pick, onPick }) {
  const [open, setOpen] = useState(null)
  const spec = ROW_FIELDS[list]
  const hide = new Set(pick.hide || [])
  const edits = pick.edits || {}
  const added = pick.added || []
  const set = (patch) => onPick({ ...pick, ...patch })
  const shown = rows.filter(r => !hide.has(r.rowKey)).length + added.length
  const flip = (key) => {
    const next = hide.has(key) ? [...hide].filter(k => k !== key) : [...hide, key]
    set({ hide: next })
  }
  const editRow = (key, field, value, orig) => {
    const cur = { ...(edits[key] || {}) }
    if (value === String(orig ?? '')) delete cur[field]
    else cur[field] = value
    const next = { ...edits }
    if (Object.keys(cur).length) next[key] = cur
    else delete next[key]
    set({ edits: next })
  }
  const editOwn = (id, field, value) => set({ added: added.map(a => (a.id === id ? { ...a, [field]: value } : a)) })
  const addOwn = () => {
    const id = newId()
    set({ added: [...added, { id }] })
    setOpen(`own:${id}`)
  }
  const fields = (r, own) => (
    <div className="grid grid-cols-2 gap-1.5 pt-1.5">
      {spec.fields.map(([f, flabel]) => {
        const val = own ? (r[f] || '') : (edits[r.rowKey]?.[f] ?? String(r[f] ?? ''))
        return (
          <label key={f} className="min-w-0"><span className={LABEL}>{flabel.toUpperCase()}</span>
            <input className={INPUT} value={val} aria-label={`${flabel}, ${label}`}
              onChange={(e) => (own ? editOwn(r.id, f, e.target.value) : editRow(r.rowKey, f, e.target.value, r[f]))} />
          </label>
        )
      })}
    </div>
  )
  return (
    <div className="flex flex-col gap-1.5" data-testid={`rv-rows-${list}`}>
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-[10px] tracking-wide2 text-pb-faint">{label.toUpperCase()} ON THE POST</span>
        <span className={`text-[11px] ${shown > max ? 'text-red-500' : 'text-pb-faint'}`}>{shown} of {max} spaces</span>
      </div>
      <div className="flex flex-wrap gap-1">
        {rows.length > 0 && <button type="button" className={CHIP(false)} onClick={() => set({ hide: rows.map(r => r.rowKey) })}>Clear all</button>}
        {hide.size > 0 && <button type="button" className={CHIP(false)} onClick={() => set({ hide: [] })}>Show all</button>}
        {(Object.keys(edits).length > 0 || added.length > 0) && (
          <button type="button" className={CHIP(false)} onClick={() => { set({ edits: {}, added: [] }); setOpen(null) }}>Undo typing</button>
        )}
      </div>
      <ul className="flex flex-col gap-1 max-h-80 overflow-y-auto pr-0.5">
        {rows.length === 0 && added.length === 0 && <li className="text-[11px] text-pb-dim">None in this round with these picks.</li>}
        {rows.map(r => {
          const on = !hide.has(r.rowKey)
          const [line1, line2] = rowSummary(list, { ...r, ...(edits[r.rowKey] || {}) })
          const isOpen = open === r.rowKey
          return (
            <li key={r.rowKey} className={`rounded border pb-hairline px-2 py-1.5 ${on ? '' : 'opacity-50'}`}>
              <div className="flex items-start gap-2 min-w-0">
                <input type="checkbox" checked={on} onChange={() => flip(r.rowKey)} className="mt-0.5 w-4 h-4 shrink-0" aria-label={`Show ${line1}`} />
                <button type="button" className="flex-1 min-w-0 text-left" onClick={() => setOpen(isOpen ? null : r.rowKey)} aria-expanded={isOpen}>
                  <span className="block text-xs text-pb-text truncate">{line1}{edits[r.rowKey] ? ' · edited' : ''}</span>
                  {line2 ? <span className="block text-[11px] text-pb-faint truncate">{line2}</span> : null}
                </button>
                <button type="button" className="text-[11px] text-pb-faint underline shrink-0" onClick={() => setOpen(isOpen ? null : r.rowKey)}>{isOpen ? 'Done' : 'Edit'}</button>
              </div>
              {isOpen && fields(r, false)}
            </li>
          )
        })}
        {added.map(a => {
          const [line1, line2] = rowSummary(list, a)
          const isOpen = open === `own:${a.id}`
          return (
            <li key={a.id} className="rounded border border-pb-accent/50 px-2 py-1.5">
              <div className="flex items-start gap-2 min-w-0">
                <button type="button" className="flex-1 min-w-0 text-left" onClick={() => setOpen(isOpen ? null : `own:${a.id}`)} aria-expanded={isOpen}>
                  <span className="block text-xs text-pb-text truncate">{line1} · yours</span>
                  {line2 ? <span className="block text-[11px] text-pb-faint truncate">{line2}</span> : null}
                </button>
                <button type="button" className="text-[11px] text-pb-faint underline shrink-0" onClick={() => setOpen(isOpen ? null : `own:${a.id}`)}>{isOpen ? 'Done' : 'Edit'}</button>
                <button type="button" className="text-[11px] text-red-500 underline shrink-0" onClick={() => set({ added: added.filter(x => x.id !== a.id) })}>Remove</button>
              </div>
              {isOpen && fields(a, true)}
            </li>
          )
        })}
      </ul>
      {spec.add && (
        <button type="button" className="self-start text-xs px-2.5 py-1.5 rounded border pb-hairline text-pb-text" onClick={addOwn}>+ Add a row</button>
      )}
      {shown > max && <span className="text-[11px] text-red-500">Only the first {max} fit. Untick some to choose which.</span>}
    </div>
  )
}

// The masthead's top-right corner on every Round Review layout: the workspace's
// name and crest. Shown in the Content step. Off, retyped or crest-only lasts
// for this editor session, across rounds and layouts.
export const CORNER_KEYS = ['cornerOff', 'cornerNameOff', 'cornerCrestOff', 'cornerText']

export function RoundReviewCorner({ opts, onOpts, defaultName }) {
  const on = !opts.cornerOff
  return (
    <div className="flex flex-col gap-2" data-testid="rv-corner-controls">
      <label className="flex items-center gap-2 text-sm text-pb-text">
        <input type="checkbox" className="w-4 h-4" checked={on} onChange={(e) => onOpts({ cornerOff: !e.target.checked })} />
        Show the name and crest in the top right
      </label>
      {on && (
        <>
          <label className="flex items-center gap-2 text-sm text-pb-text">
            <input type="checkbox" className="w-4 h-4" checked={!opts.cornerNameOff} onChange={(e) => onOpts({ cornerNameOff: !e.target.checked })} />
            Show the name
          </label>
          {!opts.cornerNameOff && (
            <>
              <label className="min-w-0"><span className={LABEL}>TOP RIGHT TEXT</span>
                <input className={INPUT} value={opts.cornerText || ''} placeholder={defaultName || 'Workspace name'} aria-label="Top right text"
                  onChange={(e) => onOpts({ cornerText: e.target.value })} />
              </label>
              <span className="text-[11px] text-pb-faint">Leave blank for {defaultName ? `“${defaultName}”` : 'the workspace name'}.</span>
            </>
          )}
          <label className="flex items-center gap-2 text-sm text-pb-text">
            <input type="checkbox" className="w-4 h-4" checked={!opts.cornerCrestOff} onChange={(e) => onOpts({ cornerCrestOff: !e.target.checked })} />
            Show the crest
          </label>
        </>
      )}
      {!on && <span className="text-[11px] text-pb-faint">The top right is empty on every Round Review layout until you tick this again.</span>}
    </div>
  )
}

export default function RoundReviewControls({ layout, rounds, round, status, opts, season, onPickRound, onOpts }) {
  if (rounds === null) return <p className="text-[11px] text-pb-dim">Reading your tracked rounds…</p>
  if (!rounds.length) {
    return (
      <p className="text-[11px] text-pb-dim leading-relaxed">
        No rounds tracked yet. <Link to="/admin/performance" className="underline">Open the Performance Tracker</Link>, add a grade from a match link and pull the round.
      </p>
    )
  }
  const comps = round ? pulledComps(round.data) : []
  const keys = opts.grades && opts.grades.length ? opts.grades : null
  const perf = round ? reviewPerformers(round, null, keys) : []
  const headlines = Array.isArray(opts.headlines) ? opts.headlines : (round ? defaultHeadlines(round, keys) : [])
  const ladders = comps.filter(c => (c.pull.ladder || []).length)
  const rowLists = round ? (ROW_LISTS[layout] || []) : []
  const lists = rowLists.length ? reviewLists(round, opts, null, season) : {}
  const pickOf = (list) => (opts.rows || {})[list] || {}
  const setPick = (list, next) => onOpts({ rows: { ...(opts.rows || {}), [list]: next } })
  return (
    <div className="flex flex-col gap-3" data-testid="round-review-controls">
      <label className="min-w-0"><span className={LABEL}>ROUND</span>
        <select className={INPUT} value={round?.id || ''} onChange={(e) => onPickRound(e.target.value)} aria-label="Tracked round">
          {!round && <option value="">Pick a round</option>}
          {rounds.map(r => <option key={r.id} value={r.id}>{r.round_label || 'Untitled round'}{r.round_date ? ` · ${r.round_date}` : ''}</option>)}
        </select>
      </label>
      {status && <p className="text-[11px] text-red-500">{status}</p>}
      {round && (
        <>
          {comps.length > 1 && layout !== 'RV8' && (
            <div>
              <span className={LABEL}>GRADES ON THE POST</span>
              <div className="flex flex-wrap gap-1" role="group" aria-label="Grades on the post">
                {comps.map(c => {
                  const on = !keys || keys.includes(c.key)
                  return <button key={c.key} type="button" aria-pressed={on} className={CHIP(on)}
                    onClick={() => onOpts({ grades: toggle(keys, comps.map(x => x.key), c.key) })}>{c.name}</button>
                })}
              </div>
            </div>
          )}
          <label className="min-w-0"><span className={LABEL}>HEADING (OPTIONAL)</span>
            <input className={INPUT} value={opts.title || ''} placeholder="Leave blank for the layout's own" onChange={(e) => onOpts({ title: e.target.value })} />
          </label>
          {layout === 'RV1' && (
            <>
              <label className="min-w-0"><span className={LABEL}>HEADLINES (ONE PER LINE)</span>
                <textarea className={INPUT} rows={5} value={headlines.join('\n')} aria-label="Round wrap headlines"
                  onChange={(e) => onOpts({ headlines: e.target.value.split('\n') })} />
              </label>
              {Array.isArray(opts.headlines) && (
                <button type="button" className="self-start text-[11px] text-pb-faint underline" onClick={() => onOpts({ headlines: null })}>Use the round's own headlines</button>
              )}
              <label className="min-w-0"><span className={LABEL}>CALL TO ACTION</span>
                <input className={INPUT} value={opts.cta || ''} placeholder="Full wrap on the podcast this week" onChange={(e) => onOpts({ cta: e.target.value })} />
              </label>
            </>
          )}
          {layout === 'RV3' && (
            <label className="min-w-0"><span className={LABEL}>PLAYER OF THE ROUND</span>
              <select className={INPUT} value={opts.potrKey || perf[0]?.key || ''} onChange={(e) => onOpts({ potrKey: e.target.value })} aria-label="Player of the round">
                {perf.map(p => <option key={p.key} value={p.key}>{p.name} ({p.team}) {p.line}, {p.comp}</option>)}
              </select>
            </label>
          )}
          {layout === 'RV6' && (
            <label className="min-w-0"><span className={LABEL}>LEADERBOARD</span>
              <select className={INPUT} value={opts.board || 'runs'} onChange={(e) => onOpts({ board: e.target.value })} aria-label="Leaderboard">
                {LEADER_TABLES.map(([label, key]) => <option key={key} value={key}>{label}</option>)}
              </select>
              {!season && <span className="text-[11px] text-pb-dim">Reading the season…</span>}
            </label>
          )}
          {layout === 'RV7' && (
            <div className="flex flex-col gap-2">
              <span className={LABEL}>MILESTONES TO SHOW</span>
              <div className="flex flex-wrap gap-1" role="group" aria-label="Milestone kind">
                {SCOPES.map(([k, label]) => <button key={k} type="button" aria-pressed={!opts.scopes || opts.scopes.includes(k)} className={CHIP(!opts.scopes || opts.scopes.includes(k))}
                  onClick={() => onOpts({ scopes: toggle(opts.scopes, SCOPES.map(x => x[0]), k) })}>{label}</button>)}
              </div>
              <div className="flex flex-wrap gap-1" role="group" aria-label="Milestone stat">
                {STATS.map(([k, label]) => <button key={k} type="button" aria-pressed={!opts.stats || opts.stats.includes(k)} className={CHIP(!opts.stats || opts.stats.includes(k))}
                  onClick={() => onOpts({ stats: toggle(opts.stats, STATS.map(x => x[0]), k) })}>{label}</button>)}
              </div>
              {!season && <span className="text-[11px] text-pb-dim">Reading season and career milestones…</span>}
              <span className="text-[11px] text-pb-faint">Up to eight fit on the post: career marks, hundreds and hat-tricks come first. Untick any below, retype them, or clear all and add your own.</span>
            </div>
          )}
          {layout === 'RV8' && ladders.length > 0 && (
            <label className="min-w-0"><span className={LABEL}>LADDER</span>
              <select className={INPUT} value={opts.ladder || ladders[0].key} onChange={(e) => onOpts({ ladder: e.target.value })} aria-label="Ladder">
                {ladders.map(c => <option key={c.key} value={c.key}>{c.name}</option>)}
              </select>
            </label>
          )}
          {rowLists.map(([list, label, max]) => (
            <RowsEditor key={list} list={list} label={label} max={max} rows={lists[list] || []} pick={pickOf(list)} onPick={(next) => setPick(list, next)} />
          ))}
          <p className="text-[11px] text-pb-faint leading-relaxed">Scores, figures and crests come from the round as the tracker read it. Pull it again there to update them. Rows you untick, retype or add stay on this round's posts until you open another round or reload.</p>
        </>
      )}
    </div>
  )
}
