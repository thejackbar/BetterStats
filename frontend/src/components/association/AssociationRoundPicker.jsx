import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../lib/api'
import { useAuth } from '../../contexts/AuthContext'
import { gradeGroupOf, GRADE_GROUPS, readPick, writePick, weekLink } from '../../lib/associationRound'

// BetterAssociation's one way to say "this weekend, these grades": pick a saved
// association, tick its grades (chips, a search box and group chips to narrow
// them), pick a weekend, then Pull all. The weekend reaches every existing
// reader as one grade reference per ticked grade (lib/associationRound.weekLink,
// backend social_competition.resolve_round), so the Round Tracker and every post
// read the same matches.
//
// `mode` is 'ahead' (fixtures, lineups: defaults to the coming weekend, counts
// matches to play) or 'done' (results and the rest: the last weekend played,
// counts results). `onPull({ grades: [{id, name, link}], week, label, source })`
// does the reading; the picker only gathers what to read. The pick is kept in
// this browser, tagged with the workspace, so every screen opens on it.

const CHIP = 'px-2.5 py-1 rounded-full border text-xs transition-colors'
const on = 'border-pb-accent text-pb-accent bg-pb-surface2'
const off = 'pb-hairline text-pb-faint'

export default function AssociationRoundPicker({ mode = 'done', onPull, busy = false, pullLabel = 'Pull all', status = null, compact = false }) {
  const { user } = useAuth()
  const orgId = user?.club_id || ''
  const [sources, setSources] = useState(null)
  const [error, setError] = useState('')
  const [pick, setPickState] = useState(() => readPick(orgId))
  const [gradeData, setGradeData] = useState(null) // { seasons, season_id, grades } for the picked source
  const [weeks, setWeeks] = useState(null) // the weeks payload, or 'loading'
  const [filter, setFilter] = useState('')
  const [open, setOpen] = useState(!compact)
  const weeksTimer = useRef(null)
  // Each mode keeps its own weekend: fixtures look ahead, results look back.
  const WK = mode === 'ahead' ? 'weekAhead' : 'weekDone'

  const setPick = (fn) => setPickState(prev => {
    const next = typeof fn === 'function' ? fn(prev) : fn
    writePick(orgId, next)
    return next
  })

  useEffect(() => {
    api.associationSources()
      .then(d => {
        const list = d?.sources || []
        setSources(list)
        if (list.length && !list.some(s => s.id === pick.sourceId)) {
          setPick(p => ({ ...p, sourceId: list[0].id, grades: null, weekAhead: null, weekDone: null }))
        }
      })
      .catch(e => { setSources([]); setError(e.message || 'Could not read your associations') })
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const source = (sources || []).find(s => s.id === pick.sourceId) || null

  // The source's grades for the season picked (the current season by default).
  useEffect(() => {
    if (!source) { setGradeData(null); return undefined }
    let dead = false
    setGradeData('loading')
    api.associationGrades(source.id, pick.season || '')
      .then(d => {
        if (dead) return
        setGradeData(d)
        const ids = (d.grades || []).map(g => g.id)
        // First visit (or the season changed): the source's saved ticks, else every grade.
        setPick(p => {
          if (Array.isArray(p.grades) && p.grades.some(g => ids.includes(g))) return { ...p, grades: p.grades.filter(g => ids.includes(g)) }
          const saved = (source.grade_picks || []).filter(g => ids.includes(g))
          return { ...p, grades: saved.length ? saved : ids, weekAhead: null, weekDone: null }
        })
      })
      .catch(e => { if (!dead) { setGradeData(null); setError(e.message || 'Could not read the grades') } })
    return () => { dead = true }
  }, [source?.id, pick.season]) // eslint-disable-line react-hooks/exhaustive-deps

  const grades = gradeData && gradeData !== 'loading' ? gradeData.grades || [] : []
  const ticked = Array.isArray(pick.grades) ? pick.grades : []
  const tickedKey = ticked.join(',')

  // The weekends the ticked grades play; re-read shortly after the ticks settle.
  useEffect(() => {
    if (weeksTimer.current) clearTimeout(weeksTimer.current)
    if (!ticked.length) { setWeeks(null); return undefined }
    setWeeks('loading')
    let dead = false
    weeksTimer.current = setTimeout(() => {
      api.associationWeeks(ticked)
        .then(d => {
          if (dead) return
          setWeeks(d)
          const want = mode === 'ahead' ? d.next_week : d.last_week
          setPick(p => ((d.weeks || []).some(w => w.week === p[WK]) ? p : { ...p, [WK]: want }))
        })
        .catch(e => { if (!dead) { setWeeks(null); setError(e.message || 'Could not read the weekends') } })
    }, 350)
    return () => { dead = true; if (weeksTimer.current) clearTimeout(weeksTimer.current) }
  }, [tickedKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const groups = useMemo(() => {
    const seen = new Map()
    for (const g of grades) {
      const k = gradeGroupOf(g.name)
      seen.set(k, (seen.get(k) || 0) + 1)
    }
    return GRADE_GROUPS.filter(([k]) => seen.has(k)).map(([k, label]) => ({ key: k, label, count: seen.get(k) }))
  }, [grades])

  const q = filter.trim().toLowerCase()
  const shown = q ? grades.filter(g => g.name.toLowerCase().includes(q)) : grades
  const toggle = (id) => setPick(p => {
    const cur = Array.isArray(p.grades) ? p.grades : []
    return { ...p, grades: cur.includes(id) ? cur.filter(x => x !== id) : [...cur, id] }
  })
  const setMany = (ids, value) => setPick(p => {
    const cur = new Set(Array.isArray(p.grades) ? p.grades : [])
    for (const id of ids) { if (value) cur.add(id); else cur.delete(id) }
    // Keep the association's own order, so pulls and slides follow it.
    return { ...p, grades: grades.map(g => g.id).filter(id => cur.has(id)) }
  })
  const groupIds = (k) => grades.filter(g => gradeGroupOf(g.name) === k).map(g => g.id)
  const groupOn = (k) => groupIds(k).every(id => ticked.includes(id))

  const weekList = weeks && weeks !== 'loading' ? weeks.weeks || [] : []
  const week = weekList.find(w => w.week === pick[WK]) || null
  const playing = week ? grades.filter(g => ticked.includes(g.id) && week.grades?.[g.id]) : []
  const idle = week ? grades.filter(g => ticked.includes(g.id) && !week.grades?.[g.id]) : []

  const pull = () => {
    if (!week || !playing.length) return
    onPull?.({
      week: week.week, label: week.label, source,
      grades: playing.map(g => ({
        id: g.id, name: g.name, link: weekLink(g.id, week.week),
        round: (mode === 'ahead' ? week.grades[g.id].round : week.grades[g.id].result_round) || '',
      })),
    })
  }

  if (sources === null) return <p className="font-mono text-[10px] text-pb-faint">Loading your associations…</p>
  if (!sources.length) {
    return (
      <div className="text-[12px] text-pb-dim" data-testid="assoc-picker-empty">
        Save your association's page on play.cricket.com.au once and every grade is a tick away.{' '}
        <Link to="/admin/association" className="text-pb-accent hover:underline">Add an association</Link>
        {error ? <p className="text-red-500 text-[11px] mt-1">{error}</p> : null}
      </div>
    )
  }

  const summary = `${source?.name || 'Association'} · ${ticked.length} of ${grades.length} grades${week ? ` · ${week.label}` : ''}`
  const weekCount = (w) => (mode === 'ahead'
    ? `${Object.keys(w.grades || {}).length} grades · ${w.ahead} to play`
    : `${Object.keys(w.grades || {}).length} grades · ${w.done + w.live} played`)

  return (
    <div className="flex flex-col gap-2.5" data-testid="assoc-picker">
      {compact && (
        <button type="button" onClick={() => setOpen(o => !o)} aria-expanded={open}
          className="flex items-center gap-1.5 text-left text-[12px] text-pb-dim hover:text-pb-text min-w-0">
          <span className={`transition-transform ${open ? 'rotate-90' : ''}`} aria-hidden="true">▶</span>
          <span className="truncate">{summary}</span>
        </button>
      )}

      {open && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            {sources.length > 1 ? (
              <select value={pick.sourceId || ''} aria-label="Association"
                onChange={(e) => setPick(p => ({ ...p, sourceId: e.target.value, grades: null, weekAhead: null, weekDone: null, season: null }))}
                className="bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-sm text-pb-text max-w-full min-w-0">
                {sources.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            ) : <span className="text-sm font-medium text-pb-text truncate min-w-0">{source?.name}</span>}
            {gradeData && gradeData !== 'loading' && (gradeData.seasons || []).length > 1 && (
              <select value={gradeData.season_id || ''} aria-label="Season"
                onChange={(e) => setPick(p => ({ ...p, season: e.target.value, grades: null, weekAhead: null, weekDone: null }))}
                className="bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-xs text-pb-dim">
                {gradeData.seasons.slice(0, 6).map(s => <option key={s.id} value={s.id}>{s.name}{s.current ? ' (current)' : ''}</option>)}
              </select>
            )}
            <Link to="/admin/association" className="ml-auto font-mono text-[10px] text-pb-faint hover:text-pb-text">MANAGE</Link>
          </div>

          {gradeData === 'loading' && <p className="font-mono text-[10px] text-pb-faint">Reading the grades from play.cricket.com.au…</p>}
          {gradeData && gradeData !== 'loading' && !grades.length && (
            <p className="text-[12px] text-pb-dim">Cricket Australia lists no grades for this association in that season.</p>
          )}

          {grades.length > 0 && (
            <div className="flex flex-col gap-2" data-testid="assoc-grades">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-mono text-[9px] tracking-wide2 text-pb-faint uppercase mr-1">Grades</span>
                <button type="button" className={`${CHIP} ${ticked.length === grades.length ? on : off}`} onClick={() => setMany(grades.map(g => g.id), true)}>All</button>
                <button type="button" className={`${CHIP} ${off}`} onClick={() => setMany(grades.map(g => g.id), false)}>None</button>
                {groups.length > 1 && groups.map(g => (
                  <button key={g.key} type="button" aria-pressed={groupOn(g.key)} data-testid={`assoc-group-${g.key}`}
                    onClick={() => setMany(groupIds(g.key), !groupOn(g.key))}
                    className={`${CHIP} ${groupOn(g.key) ? on : off}`}>
                    {g.label} <span className="font-mono text-[10px] opacity-70">{g.count}</span>
                  </button>
                ))}
                {grades.length > 8 && (
                  <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Find a grade" aria-label="Find a grade"
                    className="ml-auto w-32 min-w-0 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-xs text-pb-text" />
                )}
              </div>
              <div className="flex flex-wrap gap-1.5" role="group" aria-label="Grades to pull">
                {shown.map(g => {
                  const isOn = ticked.includes(g.id)
                  const idleHere = week && isOn && !week.grades?.[g.id]
                  return (
                    <button key={g.id} type="button" aria-pressed={isOn} onClick={() => toggle(g.id)} data-testid="assoc-grade-chip"
                      title={idleHere ? 'No matches that weekend' : undefined}
                      className={`${CHIP} ${isOn ? on : `${off} line-through decoration-1`} ${idleHere ? 'opacity-60' : ''}`}>
                      {g.name}
                    </button>
                  )
                })}
                {!shown.length && <span className="text-[11px] text-pb-faint">No grade matches "{filter}".</span>}
              </div>
            </div>
          )}

          {ticked.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[9px] tracking-wide2 text-pb-faint uppercase">Weekend</span>
              {weeks === 'loading' && <span className="font-mono text-[10px] text-pb-faint">Reading the draw…</span>}
              {weekList.length > 0 && (
                <select value={pick[WK] || ''} aria-label="Weekend" data-testid="assoc-week"
                  onChange={(e) => setPick(p => ({ ...p, [WK]: e.target.value }))}
                  className="bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-sm text-pb-text min-w-0 max-w-full">
                  {weekList.map(w => (
                    <option key={w.week} value={w.week}>
                      {w.label}{w.week === weeks.next_week && mode === 'ahead' ? ' (next)' : ''}{w.week === weeks.last_week && mode === 'done' ? ' (last played)' : ''} · {weekCount(w)}
                    </option>
                  ))}
                </select>
              )}
              {weeks && weeks !== 'loading' && !weekList.length && <span className="text-[12px] text-pb-dim">No matches in the draw for these grades.</span>}
            </div>
          )}

          {week && idle.length > 0 && (
            <p className="text-[11px] text-pb-faint" data-testid="assoc-idle">Not playing that weekend: {idle.map(g => g.name).join(', ')}.</p>
          )}
          {weeks && weeks !== 'loading' && (weeks.failed || []).length > 0 && (
            <p className="text-[11px] text-amber-600">Cricket Australia did not answer for {weeks.failed.length} grade{weeks.failed.length === 1 ? '' : 's'}. Try again shortly.</p>
          )}
          {error && <p className="text-[11px] text-red-500" role="alert">{error}</p>}

          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={pull} disabled={busy || !week || !playing.length} data-testid="assoc-pull"
              className="px-3 py-1.5 rounded text-xs font-mono tracking-wide2 disabled:opacity-50"
              style={{ background: 'var(--pb-accent)', color: 'var(--pb-on-accent, var(--pb-bg))' }}>
              {busy ? 'Pulling…' : `${pullLabel}${playing.length ? ` (${playing.length})` : ''}`}
            </button>
            {status ? <span className="font-mono text-[10px] text-pb-faint" data-testid="assoc-status">{status}</span> : null}
          </div>
        </>
      )}
    </div>
  )
}
