import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../lib/api'
import AssociationLayout from '../../components/admin/AssociationLayout'
import { gradeGroupOf, GRADE_GROUPS } from '../../lib/associationRound'

// BetterAssociation's home: the association pages this workspace follows. Each
// is a play.cricket.com.au association page saved once (routers/association.py);
// its grades come from Cricket Australia, and the ticks here are the grades the
// Round Tracker and the Post Designer start with. A saved page is archived,
// never deleted.

const INPUT = 'w-full min-w-0 bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text'
const CHIP = 'px-2.5 py-1 rounded-full border text-xs transition-colors'

// Module level: a component declared in render remounts on every keystroke.
function SourceCard({ source, onChanged, onArchived }) {
  const [name, setName] = useState(source.name)
  const [grades, setGrades] = useState(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState('')
  const [open, setOpen] = useState(false)

  useEffect(() => { setName(source.name) }, [source.name])
  useEffect(() => {
    if (!open || grades) return
    api.associationGrades(source.id)
      .then(d => setGrades(d))
      .catch(e => setError(e.message || 'Could not read the grades'))
  }, [open, grades, source.id])

  const list = grades?.grades || []
  const picks = source.grade_picks || []
  // No ticks saved means every grade.
  const isOn = (id) => !picks.length || picks.includes(id)

  const savePicks = async (next) => {
    setSaving('Saving…')
    try {
      const all = list.map(g => g.id)
      const kept = all.filter(id => next.includes(id))
      const row = await api.associationUpdateSource(source.id, { grade_picks: kept.length === all.length ? [] : kept })
      onChanged(row)
      setSaving('Saved')
    } catch (e) { setSaving(''); setError(e.message || 'Could not save') }
  }
  const toggle = (id) => {
    const cur = list.map(g => g.id).filter(isOn)
    savePicks(cur.includes(id) ? cur.filter(x => x !== id) : [...cur, id])
  }
  const rename = async () => {
    const v = name.trim()
    if (!v || v === source.name) { setName(source.name); return }
    try { onChanged(await api.associationUpdateSource(source.id, { name: v })) } catch (e) { setError(e.message || 'Could not rename') }
  }
  const archive = async () => {
    if (!window.confirm(`Take ${source.name} off the list? Rounds already tracked keep their figures.`)) return
    try { await api.associationArchiveSource(source.id); onArchived(source.id) } catch (e) { setError(e.message || 'Could not archive') }
  }

  const season = (grades?.seasons || []).find(s => s.id === grades?.season_id)
  const groups = GRADE_GROUPS.filter(([k]) => list.some(g => gradeGroupOf(g.name) === k))

  return (
    <section className="rounded border pb-hairline bg-pb-surface p-4" data-testid="assoc-source">
      <div className="flex flex-wrap items-center gap-2">
        <input value={name} onChange={(e) => setName(e.target.value)} onBlur={rename} onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }}
          aria-label="Association name"
          className="bg-transparent text-base font-semibold text-pb-text min-w-0 flex-1 basis-48 border-b border-transparent hover:border-pb-hairline focus:border-pb-accent outline-none" />
        <a href={source.url} target="_blank" rel="noreferrer" className="font-mono text-[10px] text-pb-faint hover:text-pb-text">PLAY.CRICKET ↗</a>
        <button type="button" className="btn-ghost !px-2.5 !py-1 !text-xs" onClick={archive}>Archive</button>
      </div>
      <button type="button" onClick={() => setOpen(o => !o)} aria-expanded={open}
        className="mt-2 text-xs text-pb-dim hover:text-pb-text flex items-center gap-1">
        <span className={`transition-transform ${open ? 'rotate-90' : ''}`} aria-hidden="true">▶</span>
        {picks.length ? `${picks.length} grades ticked` : 'Every grade ticked'}: choose which grades start ticked
      </button>
      {open && (
        <div className="mt-3">
          {!grades && !error && <p className="font-mono text-[10px] text-pb-faint">Reading the grades from play.cricket.com.au…</p>}
          {grades && !list.length && <p className="text-sm text-pb-dim">Cricket Australia lists no grades for this association this season.</p>}
          {list.length > 0 && (
            <>
              <p className="text-[11px] text-pb-faint mb-2">{season ? `${season.name}. ` : ''}Ticked grades start ticked on the Round Tracker and in the Post Designer. You can still change them there for one weekend.</p>
              <div className="flex flex-wrap gap-1.5 mb-2">
                <button type="button" className={`${CHIP} pb-hairline text-pb-dim`} onClick={() => savePicks(list.map(g => g.id))}>Tick all</button>
                {groups.length > 1 && groups.map(([k, label]) => {
                  const ids = list.filter(g => gradeGroupOf(g.name) === k).map(g => g.id)
                  const allOn = ids.every(isOn)
                  const cur = list.map(g => g.id).filter(isOn)
                  return (
                    <button key={k} type="button" className={`${CHIP} ${allOn ? 'border-pb-accent text-pb-accent' : 'pb-hairline text-pb-faint'}`}
                      onClick={() => savePicks(allOn ? cur.filter(id => !ids.includes(id)) : [...new Set([...cur, ...ids])])}>
                      {label} <span className="font-mono text-[10px] opacity-70">{ids.length}</span>
                    </button>
                  )
                })}
                {saving && <span className="font-mono text-[10px] text-pb-faint self-center">{saving.toUpperCase()}</span>}
              </div>
              <div className="flex flex-wrap gap-1.5" data-testid="assoc-source-grades">
                {list.map(g => (
                  <button key={g.id} type="button" aria-pressed={isOn(g.id)} onClick={() => toggle(g.id)}
                    className={`${CHIP} ${isOn(g.id) ? 'border-pb-accent text-pb-accent bg-pb-surface2' : 'pb-hairline text-pb-faint line-through decoration-1'}`}>
                    {g.name}
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
      )}
      {error && <p className="text-[11px] text-red-500 mt-2" role="alert">{error}</p>}
    </section>
  )
}

export default function AssociationHome() {
  const [sources, setSources] = useState(null)
  const [url, setUrl] = useState('')
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState('')
  const [note, setNote] = useState('')

  useEffect(() => {
    api.associationSources().then(d => setSources(d?.sources || [])).catch(e => { setSources([]); setError(e.message) })
  }, [])

  const add = async () => {
    const v = url.trim()
    if (!v) return
    setAdding(true)
    setError('')
    setNote('')
    try {
      const row = await api.associationAddSource(v)
      setSources(list => (list.some(s => s.id === row.id) ? list : [...list, row]))
      setNote(row.existing ? `${row.name} is already saved.` : `Saved ${row.name}. Its name came from the link, so rename it if it reads wrong.`)
      setUrl('')
    } catch (e) { setError(e.message || 'Could not save that page') } finally { setAdding(false) }
  }

  return (
    <AssociationLayout title="Associations">
      <div className="max-w-4xl mx-auto flex flex-col gap-4">
        <section className="rounded border pb-hairline bg-pb-surface p-4">
          <h2 className="text-base font-semibold text-pb-text mb-1">Add an association</h2>
          <p className="text-xs text-pb-dim mb-3">Open the association on play.cricket.com.au (its Grades tab) and copy the address. Every grade it runs comes through, so a weekend is a few ticks, never a link per grade.</p>
          <div className="flex flex-wrap sm:flex-nowrap gap-2">
            <input className={`${INPUT} font-mono flex-1 basis-64`} value={url} onChange={(e) => setUrl(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') add() }} aria-label="Association page link"
              placeholder="https://play.cricket.com.au/club/…/…?tab=grades" />
            <button type="button" className="btn-primary !px-3 !py-1.5 !text-xs shrink-0" onClick={add} disabled={adding || !url.trim()} data-testid="assoc-add">
              {adding ? 'Checking…' : 'Save'}
            </button>
          </div>
          {note && <p className="text-[11px] text-pb-dim mt-2" data-testid="assoc-note">{note}</p>}
          {error && <p className="text-[11px] text-red-500 mt-2" role="alert">{error}</p>}
        </section>

        {sources === null && <p className="font-mono text-[10px] text-pb-faint">Loading…</p>}
        {sources?.map(s => (
          <SourceCard key={s.id} source={s}
            onChanged={(row) => setSources(list => list.map(x => (x.id === row.id ? row : x)))}
            onArchived={(id) => setSources(list => list.filter(x => x.id !== id))} />
        ))}

        {sources?.length > 0 && (
          <section className="rounded border pb-hairline bg-pb-surface p-4 flex flex-wrap items-center gap-3">
            <div className="flex-1 min-w-0 basis-64">
              <h2 className="text-base font-semibold text-pb-text">This weekend</h2>
              <p className="text-xs text-pb-dim">Pull a weekend across your grades in the Round Tracker, or go straight to a post. Both start on the same grades and weekend.</p>
            </div>
            <Link to="/admin/performance" className="btn-primary !px-3 !py-1.5 !text-xs">Round Tracker</Link>
            <Link to="/admin/social-post" className="btn-ghost border pb-hairline !px-3 !py-1.5 !text-xs">Post Designer</Link>
          </section>
        )}
      </div>
    </AssociationLayout>
  )
}
