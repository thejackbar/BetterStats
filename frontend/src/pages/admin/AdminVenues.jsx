import { useState, useEffect, useCallback, useMemo } from 'react'
import { api } from '../../lib/api'
import { useToast } from '../../contexts/ToastContext'
import { PbSpinner } from '../../lib/presskit'
import BetterStatsLayout from '../../components/admin/BetterStatsLayout'
import MatchLinkFinder from '../../components/admin/MatchLinkFinder'
import { Button, Badge, Note, SearchInput, TextInput, SectionHeading, SegButtons, Select } from '../../components/admin/ui'

const when = iso => {
  if (!iso) return ''
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })
}

// The name to offer for a merge: what the busiest ticked ground already shows as.
function suggestName(rows) {
  const best = [...rows].sort((a, b) => b.games - a.games)[0]
  return best ? best.name : ''
}

function VenueRow({ row, ticked, onTick, onUndo, busy }) {
  const renamed = row.merge_id && row.name !== row.spelling
  return (
    <tr className="pb-hairline-t" data-testid="venue-row" data-spelling={row.spelling}>
      <td className="py-2.5 pl-4 pr-2 w-8">
        <input type="checkbox" aria-label={`Pick ${row.spelling}`} checked={ticked}
               onChange={e => onTick(row.spelling, e.target.checked)} className="accent-pb-accent cursor-pointer" />
      </td>
      <td className="py-2.5 pr-3 text-pb-text min-w-0 break-words">{row.spelling}</td>
      <td className="py-2.5 pr-3 min-w-0 break-words">
        {renamed
          ? <span className="inline-flex flex-wrap items-center gap-2"><span className="text-pb-text">{row.name}</span><Badge toneKey="accent">Merged</Badge></span>
          : <span className="text-pb-faint">As spelt</span>}
      </td>
      <td className="py-2.5 pr-3 text-right font-mono text-pb-dim">{row.games}</td>
      <td className="py-2.5 pr-4 text-right">
        {row.merge_id
          ? <Button size="sm" variant="quiet" disabled={busy === row.merge_id} onClick={() => onUndo(row.merge_id, row.spelling)}>Undo</Button>
          : null}
      </td>
    </tr>
  )
}

// The ground cell for one game: the typed ground (Change or Clear), or Add, which opens a box that
// lists the club's grounds as you type and takes a new one.
function GroundCell({ g, knownNames, onSave, onClear, busy }) {
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState('')
  const open = () => { setValue(g.venue || ''); setEditing(true) }
  async function save() {
    const v = value.trim()
    if (!v) return
    if (await onSave(g, v)) setEditing(false)
  }
  if (editing) {
    return (
      <span className="flex flex-wrap items-center gap-1.5" data-testid="ground-editor">
        <TextInput autoFocus value={value} onChange={e => setValue(e.target.value)} list="known-venues"
                   placeholder="Type or pick a ground" aria-label={`Ground for the game on ${g.played_at || 'an unknown date'}`}
                   onKeyDown={e => { if (e.key === 'Enter') save(); if (e.key === 'Escape') setEditing(false) }}
                   className="min-w-0 w-full sm:w-[220px]" data-testid="ground-input" />
        <Button size="sm" variant="primary" disabled={busy === g.game_id || !value.trim()} onClick={save} data-testid="ground-save">Save</Button>
        <Button size="sm" variant="quiet" onClick={() => setEditing(false)}>Cancel</Button>
      </span>
    )
  }
  if (g.venue) {
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        <span className="text-pb-text">{g.venue}</span><Badge toneKey="accent">Typed</Badge>
        <Button size="sm" variant="quiet" onClick={open}>Change</Button>
        <Button size="sm" variant="quiet" disabled={busy === g.game_id} onClick={() => onClear(g)}>Clear</Button>
      </span>
    )
  }
  if (g.card_venue) {
    // The card names a ground. It can be wrong, so Change lets the club type the right one.
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        <span className="text-pb-text" data-testid="ground-card-name">{g.card_venue}</span><Badge toneKey="calm">On the scorecard</Badge>
        <Button size="sm" variant="quiet" onClick={open} data-testid="ground-change-card">Change</Button>
      </span>
    )
  }
  return <Button size="sm" variant="soft" onClick={open} data-testid="ground-add">Add</Button>
}

function GameRow({ g, ticked, onTick, onSave, onClear, busy, knownNames }) {
  return (
    <tr className="pb-hairline-t" data-testid="nogame-row" data-game-id={g.game_id}>
      <td className="py-2.5 pl-4 pr-2 w-8">
        <input type="checkbox" aria-label={`Pick the game on ${g.played_at || 'an unknown date'}`} checked={ticked}
               onChange={e => onTick(g.game_id, e.target.checked)} className="accent-pb-accent cursor-pointer" />
      </td>
      <td className="py-2.5 pr-3 font-mono text-pb-dim whitespace-nowrap">{g.played_at || '—'}</td>
      <td className="py-2.5 pr-3 text-pb-dim min-w-0 break-words">{g.grade}</td>
      <td className="py-2.5 pr-3 text-pb-text min-w-0 break-words">{g.home_team || '?'}</td>
      <td className="py-2.5 pr-3 text-pb-text min-w-0 break-words">{g.away_team || '?'}</td>
      <td className="py-2.5 pr-3 min-w-0">
        <GroundCell g={g} knownNames={knownNames} onSave={onSave} onClear={onClear} busy={busy} />
      </td>
      <td className="py-2.5 pr-4 text-right whitespace-nowrap">
        <a href={`/games/${g.game_id}`} target="_blank" rel="noopener noreferrer" className="text-[12.5px] text-pb-dim hover:text-pb-accent"
           data-testid="game-link" aria-label={`Open the game on ${g.played_at || 'an unknown date'} in a new tab`}>Open ↗</a>
      </td>
    </tr>
  )
}

// The one game a pasted link found. Whatever the card says, the club can set the ground: a typed
// ground wins over the card for the club, and Clear puts the card's ground back.
function FoundVenueGame({ g, knownNames, onChanged, reload }) {
  const toast = useToast()
  const [busy, setBusy] = useState(null)
  async function save(x, v) {
    setBusy(x.game_id)
    try {
      await api.fillGameVenues([x.game_id], v, { override: true })
      toast.success('Ground saved'); reload(); onChanged(); return true
    } catch (e) { toast.error(e.message); return false } finally { setBusy(null) }
  }
  async function clear(x) {
    setBusy(x.game_id)
    try { await api.clearGameVenue(x.game_id); toast.success('Typed ground cleared'); reload(); onChanged() }
    catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }
  return (
    <>
      <p className="text-[13px] text-pb-text mb-2" data-testid="found-title">
        {g.played_at || '—'} · {g.grade} · {g.home_team || '?'} v {g.away_team || '?'}
        {' '}<a href={`/games/${g.game_id}`} target="_blank" rel="noopener noreferrer" className="text-[12.5px] text-pb-dim hover:text-pb-accent">Open ↗</a>
      </p>
      <div className="flex flex-wrap items-center gap-2 text-[13px]" data-testid="found-ground">
        <span className="text-pb-dim">Ground:</span>
        <GroundCell g={g} knownNames={knownNames} onSave={save} onClear={clear} busy={busy} />
      </div>
      {g.venue && g.card_venue && (
        <p className="mt-2 text-[12px] text-pb-faint" data-testid="found-replaces">
          This replaces {g.card_venue}, which the scorecard names. Clear it to go back to the scorecard.
        </p>
      )}
    </>
  )
}

const yearOf = g => (g.played_at || '').slice(0, 4)
const distinct = (games, f) => [...new Set(games.map(f).filter(Boolean))].sort((a, b) => a.localeCompare(b))

// Games whose scorecard names no ground (a source dropped it). The club types it in: it is kept
// apart from the game, so a resync cannot wipe it, and the card's own ground wins if it returns.
// Add sets one game; the filters narrow the list (a grade, a home side, a run of years) so
// "Select all shown" and one Save can set a whole run of games at once.
function MissingVenues({ knownNames, onChanged, mode = 'missing' }) {
  const typedMode = mode === 'typed'
  const toast = useToast()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [f, setF] = useState({ grade: '', home: '', away: '', from: '', to: '' })
  const [picked, setPicked] = useState({})
  const [venue, setVenue] = useState('')
  const [saving, setSaving] = useState(false)
  const [busy, setBusy] = useState(null)

  const load = useCallback(() => {
    api.gamesMissingVenue().then(d => { setData(d); setError(null) }).catch(e => setError(e.message))
  }, [])
  useEffect(() => { load() }, [load])

  // One list, two tabs: games still with no ground, and games the club has typed one for.
  const games = (data?.games || []).filter(g => typedMode ? !!g.venue : !g.venue)
  const grades = useMemo(() => distinct(games, g => g.grade), [games])
  const homes = useMemo(() => distinct(games, g => g.home_team), [games])
  const aways = useMemo(() => distinct(games, g => g.away_team), [games])
  const years = useMemo(() => distinct(games, yearOf), [games])
  const shown = games.filter(g =>
    (!f.grade || g.grade === f.grade) && (!f.home || g.home_team === f.home) && (!f.away || g.away_team === f.away)
    && (!f.from || yearOf(g) >= f.from) && (!f.to || yearOf(g) <= f.to))
  const filtered = Object.values(f).some(Boolean)
  const setFilter = (k, v) => { setF(x => ({ ...x, [k]: v })); setPicked({}) }
  const pickedIds = Object.keys(picked)
  const tick = (id, on) => setPicked(p => { const n = { ...p }; if (on) n[id] = true; else delete n[id]; return n })
  const allShownPicked = shown.length > 0 && shown.every(g => picked[g.game_id])
  const tickAll = on => setPicked(p => { const n = { ...p }; shown.forEach(g => { if (on) n[g.game_id] = true; else delete n[g.game_id] }); return n })

  async function fill(ids, v) {
    const r = await api.fillGameVenues(ids, v)
    const skipped = (r.skipped_card_has_venue || []).length
    toast.success(`Ground set for ${r.saved} game${r.saved === 1 ? '' : 's'}${skipped ? `. ${skipped} already had one on the scorecard, so were left as they are` : ''}`)
    load(); onChanged?.()
  }
  async function saveTicked() {
    if (!pickedIds.length || !venue.trim()) return
    setSaving(true)
    try { await fill(pickedIds, venue.trim()); setPicked({}); setVenue('') }
    catch (e) { toast.error(e.message) } finally { setSaving(false) }
  }
  async function saveOne(g, v) {
    setBusy(g.game_id)
    try { await fill([g.game_id], v); return true }
    catch (e) { toast.error(e.message); return false } finally { setBusy(null) }
  }
  async function clearTicked() {
    setSaving(true)
    try {
      for (const id of pickedIds) await api.clearGameVenue(id)
      toast.success(`Typed ground cleared for ${pickedIds.length} game${pickedIds.length === 1 ? '' : 's'}`)
      setPicked({}); load(); onChanged?.()
    } catch (e) { toast.error(e.message); load() } finally { setSaving(false) }
  }
  async function clear(g) {
    setBusy(g.game_id)
    try { await api.clearGameVenue(g.game_id); toast.success('Typed ground cleared'); load(); onChanged?.() }
    catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }

  if (error) return <Note toneKey="block">{error}</Note>
  if (!data) return <PbSpinner message="Finding games with no ground…" />
  if (!data.no_venue_on_card) return <Note toneKey="calm">Every game on the site has a ground on its scorecard.</Note>
  if (typedMode && !data.typed) return <Note toneKey="calm">No grounds typed in yet. Games you set on the Games with no ground tab show here, so you can change or clear one.</Note>

  const pick = (label, k, options, testid) => (
    <Select value={f[k]} onChange={e => setFilter(k, e.target.value)} aria-label={label} className="w-full sm:w-auto sm:max-w-[220px]" data-testid={testid}>
      <option value="">{label}: any</option>
      {options.map(o => <option key={o} value={o}>{o}</option>)}
    </Select>
  )

  return (
    <>
      <p className="max-w-[760px] text-[13.5px] text-pb-dim mb-3" data-testid="nogame-counts">
        {typedMode
          ? <>{data.typed} game{data.typed === 1 ? ' has' : 's have'} a ground typed in. Change or clear one here if it went in wrong, or
            narrow the list, select all and set a different ground for them in one go.</>
          : <>{data.no_venue_on_card - data.typed} game{data.no_venue_on_card - data.typed === 1 ? ' has' : 's have'} no ground yet. Press Add on a game
            to set its ground, or narrow the list (a grade, the home side, a run of years), select all and set them in one go.
            What you type is kept apart from the scorecard, so a resync will not wipe it, and it counts ahead of the
            scorecard. If a scorecard names the wrong ground, paste that game's link above to change it.</>}
        {(data.games || []).length < data.no_venue_on_card ? ` Showing the newest ${(data.games || []).length} games.` : ''}
      </p>
      <div className="flex flex-wrap items-center gap-2 mb-2" data-testid="nogame-filters">
        {pick('Grade', 'grade', grades, 'filter-grade')}
        {pick('Home', 'home', homes, 'filter-home')}
        {pick('Away', 'away', aways, 'filter-away')}
        {pick('From', 'from', years, 'filter-from')}
        {pick('To', 'to', years, 'filter-to')}
        {filtered && <Button size="sm" variant="quiet" onClick={() => { setF({ grade: '', home: '', away: '', from: '', to: '' }); setPicked({}) }}>Clear filters</Button>}
      </div>
      <div className="flex flex-wrap items-center gap-3 mb-3">
        <span className="text-[12.5px] text-pb-faint" data-testid="nogame-shown">{shown.length} game{shown.length === 1 ? '' : 's'} shown</span>
        {shown.length > 0 && !allShownPicked && <Button size="sm" variant="soft" onClick={() => tickAll(true)} data-testid="select-all">Select all {shown.length} shown</Button>}
      </div>
      {pickedIds.length > 0 && (
        <div className="sticky top-2 z-10 mb-3 rounded-xl border border-pb-hairline2 bg-pb-surface p-3 flex flex-wrap items-center gap-2" data-testid="fill-bar">
          <span className="text-[13px] text-pb-dim">Ground for {pickedIds.length} game{pickedIds.length === 1 ? '' : 's'}</span>
          <TextInput value={venue} onChange={e => setVenue(e.target.value)} list="known-venues" placeholder="Type or pick a ground"
                     aria-label="Ground" className="min-w-0 flex-1 sm:max-w-[360px]" data-testid="fill-venue" />
          <Button variant="primary" size="sm" disabled={saving || !venue.trim()} onClick={saveTicked} data-testid="fill-go">{saving ? 'Saving…' : 'Save'}</Button>
          {typedMode && <Button variant="quiet" size="sm" disabled={saving} onClick={clearTicked} data-testid="clear-ticked">Clear their grounds</Button>}
          <Button variant="quiet" size="sm" onClick={() => setPicked({})}>Untick all</Button>
        </div>
      )}
      <div className="overflow-x-auto rounded-xl border border-pb-hairline bg-pb-surface">
        <table className="w-full text-[13px]" data-testid="nogame-table">
          <thead>
            <tr className="text-left font-mono text-[10px] uppercase tracking-[0.1em] text-pb-faint">
              <th className="py-2.5 pl-4 pr-2">
                <input type="checkbox" aria-label="Pick every game shown" checked={allShownPicked}
                       onChange={e => tickAll(e.target.checked)} className="accent-pb-accent cursor-pointer" />
              </th>
              <th className="py-2.5 pr-3 font-medium">Date</th>
              <th className="py-2.5 pr-3 font-medium">Grade</th>
              <th className="py-2.5 pr-3 font-medium">Home</th>
              <th className="py-2.5 pr-3 font-medium">Away</th>
              <th className="py-2.5 pr-3 font-medium">Ground</th>
              <th className="py-2.5 pr-4" />
            </tr>
          </thead>
          <tbody>
            {shown.map(g => <GameRow key={g.game_id} g={g} ticked={!!picked[g.game_id]} onTick={tick} onSave={saveOne} onClear={clear} busy={busy} knownNames={knownNames} />)}
          </tbody>
        </table>
        {shown.length === 0 && <div className="px-4 py-3 text-[12.5px] text-pb-faint">{filtered ? 'No game matches those filters.' : typedMode ? 'No grounds typed in yet.' : 'Every game has a ground now. Change one on the Games with a ground tab.'}</div>}
      </div>
    </>
  )
}

// Words that name a team, grade or format rather than the club, dropped before two opposition
// names are compared for a suggestion ("Curtin Victoria Park CC 5th XI (OD3 Red)" reads as
// "curtin victoria park"). Only a suggestion: nothing merges until the club ticks and presses Merge.
const TEAM_WORDS = new Set(['cc', 'cricket', 'club', 'inc', 'the', 'xi', 'xis', 'grade', 'grades', 'one', 'day', 'oneday',
  't20', 'twenty20', 'turf', 'mens', 'womens', 'seniors', 'juniors', 'red', 'blue', 'white', 'green', 'gold', 'black',
  'firsts', 'seconds', 'thirds', 'fourths', 'fifths', 'a', 'b', 'c', 'd'])
function clubCore(name) {
  const words = String(name || '').toLowerCase()
    .replace(/\([^)]*\)/g, ' ')
    .replace(/[^a-z0-9 ]+/g, ' ')
    .split(/\s+/)
    .filter(w => w && !TEAM_WORDS.has(w) && !/^\d+(st|nd|rd|th|s)?$/.test(w) && !/^(od|t|g|div)\d+[a-z]?$/.test(w))
  return words.join(' ')
}

const isClubId = k => /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(k || '')
// The row the server keeps: one with a Cricket Australia club id, else the one with most games.
const keptRow = rows => [...rows].sort((a, b) => (isClubId(b.key) - isClubId(a.key)) || (b.games - a.games))[0]

function OppositionRow({ row, ticked, onTick, onUndo, busy }) {
  return (
    <tr className="pb-hairline-t" data-testid="opp-row" data-key={row.key}>
      <td className="py-2.5 pl-4 pr-2 w-8">
        <input type="checkbox" aria-label={`Pick ${row.name}`} checked={ticked}
               onChange={e => onTick(row.key, e.target.checked)} className="accent-pb-accent cursor-pointer" />
      </td>
      <td className="py-2.5 pr-3 text-pb-text min-w-0 break-words">{row.name}</td>
      <td className="py-2.5 pr-3 min-w-0 break-words">
        {row.merge_id
          ? <span className="inline-flex flex-wrap items-center gap-2"><span className="text-pb-text">{row.shows_as}</span><Badge toneKey="accent">{row.kept ? 'Kept' : 'Merged'}</Badge></span>
          : <span className="text-pb-faint">As named</span>}
      </td>
      <td className="py-2.5 pr-3 text-right font-mono text-pb-dim">{row.games}</td>
      <td className="py-2.5 pr-3 font-mono text-pb-dim whitespace-nowrap hidden sm:[display:table-cell]">{row.last_played ? row.last_played.slice(0, 10) : ''}</td>
      <td className="py-2.5 pr-4 text-right">
        {row.merge_id
          ? <Button size="sm" variant="quiet" disabled={busy === row.key} onClick={() => onUndo(row)}>Undo</Button>
          : null}
      </td>
    </tr>
  )
}

// One opposition club can reach us under two names, one from each feed. The player profile's
// table against each opponent and BetterIQ then list it twice. Tick the names that are the one
// club and merge them. The games keep their names: the merge is how the site reads them.
function OppositionNames() {
  const toast = useToast()
  const [rows, setRows] = useState([])
  const [history, setHistory] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [search, setSearch] = useState('')
  const [picked, setPicked] = useState({})
  const [name, setName] = useState('')
  const [nameTouched, setNameTouched] = useState(false)
  const [saving, setSaving] = useState(false)
  const [busy, setBusy] = useState(null)

  const load = useCallback(() => {
    setLoading(true)
    Promise.all([api.listOpposition(), api.oppositionMergeHistory()])
      .then(([o, h]) => { setRows(Array.isArray(o) ? o : []); setHistory(Array.isArray(h) ? h : []); setError(null) })
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])

  const pickedRows = useMemo(() => rows.filter(r => picked[r.key]), [rows, picked])
  useEffect(() => { if (!nameTouched) { const k = keptRow(pickedRows); setName(k ? k.shows_as : '') } }, [pickedRows, nameTouched])

  // Names that read as the same club once team and grade words are dropped, not yet one club.
  const suggestions = useMemo(() => {
    const groups = {}
    rows.forEach(r => { const c = clubCore(r.name); if (c) (groups[c] = groups[c] || []).push(r) })
    return Object.entries(groups)
      .filter(([, rs]) => rs.length > 1 && new Set(rs.map(r => r.merged_into || r.key)).size > 1)
      .map(([core, rs]) => ({ core, rows: rs }))
      .sort((a, b) => b.rows.reduce((n, r) => n + r.games, 0) - a.rows.reduce((n, r) => n + r.games, 0))
  }, [rows])

  const shown = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return rows
    return rows.filter(r => r.name.toLowerCase().includes(q) || r.shows_as.toLowerCase().includes(q))
  }, [rows, search])

  const tick = (key, on) => setPicked(p => { const n = { ...p }; if (on) n[key] = true; else delete n[key]; return n })
  const clear = () => { setPicked({}); setNameTouched(false); setName('') }
  const review = g => { setPicked(Object.fromEntries(g.rows.map(r => [r.key, true]))); setNameTouched(false); setSearch('') }

  async function merge() {
    if (!pickedRows.length || !name.trim()) return
    setSaving(true)
    try {
      const res = await api.mergeOpposition(pickedRows.map(r => r.key), name.trim())
      toast.success(pickedRows.length === 1 ? `Now shows as ${res.name}` : `${pickedRows.length} names now show as ${res.name}`)
      clear(); load()
    } catch (e) { toast.error(e.message) } finally { setSaving(false) }
  }
  async function undo(row) {
    setBusy(row.key)
    try {
      const res = await api.undoOppositionMerge(row.key)
      toast.success(res.whole_merge ? `${row.shows_as} is split back into its names` : `${row.name} shows as named again`)
      load()
    } catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }

  const verb = pickedRows.length === 1 ? 'Rename' : 'Merge'
  const kept = keptRow(pickedRows)

  return (
    <>
      <p className="max-w-[760px] text-[13.5px] text-pb-dim mb-4">
        The same opposition club can come through under two names, for example a club name from one source and a team
        name such as "5th XI (OD3 Red)" from another. Player profiles and BetterIQ then list it twice. Tick the names
        that are the one club, give it the name you want and press Merge. Tick one to rename it. The scorecards keep
        their names, so Undo puts any merge back.
      </p>
      {error && <Note toneKey="block">{error}</Note>}
      {loading && rows.length === 0 && <PbSpinner message="Loading your opposition…" />}
      {!loading && !error && rows.length === 0 && <Note toneKey="calm">No opposition yet. A club shows here once a game against it is on the site.</Note>}

      {suggestions.length > 0 && (
        <div className="mb-4 rounded-xl border border-pb-hairline bg-pb-surface p-3" data-testid="opp-suggestions">
          <div className="text-[12.5px] text-pb-dim mb-2">These look like the same club under more than one name. Check them before you merge.</div>
          <ul className="flex flex-col gap-1.5">
            {suggestions.slice(0, 12).map(g => (
              <li key={g.core} className="flex flex-wrap items-center gap-2 text-[13px]" data-testid="opp-suggestion">
                <span className="text-pb-text min-w-0 break-words">{g.rows.map(r => r.name).join(', ')}</span>
                <Button size="sm" variant="quiet" onClick={() => review(g)}>Tick these</Button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {rows.length > 0 && (
        <>
          <div className="flex flex-wrap items-center gap-3 mb-3">
            <SearchInput value={search} onChange={setSearch} placeholder="Find an opposition club" data-testid="opp-search" />
            <span className="text-[12px] text-pb-faint">{rows.length} names, {rows.filter(r => r.merge_id && !r.kept).length} merged</span>
          </div>

          {pickedRows.length > 0 && (
            <div className="sticky top-2 z-10 mb-3 rounded-xl border border-pb-hairline2 bg-pb-surface p-3 flex flex-wrap items-center gap-2" data-testid="opp-merge-bar">
              <span className="text-[13px] text-pb-dim">{verb} {pickedRows.length === 1 ? pickedRows[0].name : `${pickedRows.length} names`} as</span>
              <TextInput value={name} onChange={e => { setName(e.target.value); setNameTouched(true) }}
                         aria-label="Club name" className="min-w-0 flex-1 sm:max-w-[360px]" data-testid="opp-merge-name" />
              <Button variant="primary" size="sm" disabled={saving || !name.trim()} onClick={merge} data-testid="opp-merge-go">{saving ? 'Saving…' : verb}</Button>
              <Button variant="quiet" size="sm" onClick={clear}>Clear</Button>
              {pickedRows.length > 1 && kept && isClubId(kept.key) && (
                <span className="basis-full text-[12px] text-pb-faint" data-testid="opp-kept-note">
                  Kept as {kept.name}, the one Cricket Australia knows as a club, so BetterIQ can still scout their current players.
                </span>
              )}
            </div>
          )}

          <div className="overflow-x-auto rounded-xl border border-pb-hairline bg-pb-surface">
            <table className="w-full text-[13px]" data-testid="opp-table">
              <thead>
                <tr className="text-left font-mono text-[10px] uppercase tracking-[0.1em] text-pb-faint">
                  <th className="py-2.5 pl-4 pr-2" />
                  <th className="py-2.5 pr-3 font-medium">On the scorecard</th>
                  <th className="py-2.5 pr-3 font-medium">Shows as</th>
                  <th className="py-2.5 pr-3 font-medium text-right">Games</th>
                  <th className="py-2.5 pr-3 font-medium hidden sm:[display:table-cell]">Last met</th>
                  <th className="py-2.5 pr-4" />
                </tr>
              </thead>
              <tbody>
                {shown.map(r => <OppositionRow key={r.key} row={r} ticked={!!picked[r.key]} onTick={tick} onUndo={undo} busy={busy} />)}
              </tbody>
            </table>
            {shown.length === 0 && <div className="px-4 py-3 text-[12.5px] text-pb-faint">No opposition matches "{search}".</div>}
          </div>
        </>
      )}

      {history.length > 0 && (
        <div className="mt-8">
          <SectionHeading>Merge history</SectionHeading>
          <ul className="mt-2 text-[13px] text-pb-dim" data-testid="opp-history">
            {history.map(h => (
              <li key={h.id} className="py-1.5 pb-hairline-b flex flex-wrap items-center gap-2">
                <span className={h.undone ? 'line-through text-pb-faint' : ''}>{h.name} → {h.shows_as}</span>
                <span className="text-[11.5px] text-pb-faintest">{when(h.merged_at)}{h.undone ? ', undone' : ''}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  )
}

// One ground can reach us spelt two ways ("WACA", "W.A.C.A. Ground"), and venue records then split
// it in two. Tick the spellings that are the same ground, give it one name and merge. The games
// keep the card's spelling: the merge is how the site reads it, and Undo puts it back.
function VenuesPage({ defaultTab = 'missing' }) {
  const toast = useToast()
  const [rows, setRows] = useState([])
  const [history, setHistory] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [search, setSearch] = useState('')
  const [picked, setPicked] = useState({})
  const [name, setName] = useState('')
  const [nameTouched, setNameTouched] = useState(false)
  const [saving, setSaving] = useState(false)
  const [busy, setBusy] = useState(null)
  const [tab, setTab] = useState(defaultTab)
  const [listKey, setListKey] = useState(0)

  const load = useCallback(() => {
    setLoading(true)
    Promise.all([api.listVenues(), api.venueMergeHistory()])
      .then(([v, h]) => { setRows(Array.isArray(v) ? v : []); setHistory(Array.isArray(h) ? h : []); setError(null) })
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])

  const pickedRows = useMemo(() => rows.filter(r => picked[r.spelling]), [rows, picked])
  useEffect(() => { if (!nameTouched) setName(suggestName(pickedRows)) }, [pickedRows, nameTouched])

  const shown = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return rows
    return rows.filter(r => r.spelling.toLowerCase().includes(q) || r.name.toLowerCase().includes(q))
  }, [rows, search])

  const tick = (key, on) => setPicked(p => { const n = { ...p }; if (on) n[key] = true; else delete n[key]; return n })
  const clear = () => { setPicked({}); setNameTouched(false); setName('') }

  async function merge() {
    if (!pickedRows.length || !name.trim()) return
    setSaving(true)
    try {
      const res = await api.mergeVenues(pickedRows.map(r => r.spelling), name.trim())
      toast.success(pickedRows.length === 1 ? `Now shows as ${res.name}` : `${pickedRows.length} venues now show as ${res.name}`)
      clear()
      load()
    } catch (e) { toast.error(e.message) } finally { setSaving(false) }
  }

  async function undo(mergeId, spelling) {
    setBusy(mergeId)
    try {
      await api.undoVenueMerge(mergeId)
      toast.success(`${spelling} shows as spelt again`)
      load()
    } catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }

  const knownNames = useMemo(() => [...new Set(rows.map(r => r.name))].sort(), [rows])
  const verb = pickedRows.length === 1 ? 'Rename' : 'Merge'
  const live = history.filter(h => !h.undone)

  return (
    <BetterStatsLayout title="Venues" caption="One ground, one name">
      <div className="mb-4">
        <SegButtons
          tabs={[{ key: 'missing', label: 'Games with no ground' }, { key: 'typed', label: 'Games with a ground' }, { key: 'spellings', label: 'Spellings' }]}
          value={tab} onChange={setTab} />
      </div>
      {(tab === 'missing' || tab === 'typed') && (
        <>
          <datalist id="known-venues">{knownNames.map(n => <option key={n} value={n} />)}</datalist>
          <MatchLinkFinder purpose="venue">
            {(g, reload) => <FoundVenueGame g={g} knownNames={knownNames} reload={reload}
                                            onChanged={() => { load(); setListKey(k => k + 1) }} />}
          </MatchLinkFinder>
          <MissingVenues key={`${tab}-${listKey}`} mode={tab} knownNames={knownNames} onChanged={load} />
        </>
      )}
      {tab === 'spellings' && <>
      <p className="max-w-[760px] text-[13.5px] text-pb-dim mb-4">
        Scorecards sometimes spell the same ground two ways, and venue records then count it twice. Tick the spellings that are
        the same ground, give it the name you want and press Merge. Tick one to rename it. The scorecards keep their own
        spelling, so Undo puts any merge back. StatLab, player profiles and BetterIQ use the new name within a few minutes.
      </p>
      {error && <Note toneKey="block">{error}</Note>}
      {loading && rows.length === 0 && <PbSpinner message="Loading your venues…" />}
      {!loading && !error && rows.length === 0 && <Note toneKey="calm">No venues yet. A ground shows here once a game played there is on the site.</Note>}

      {rows.length > 0 && (
        <>
          <div className="flex flex-wrap items-center gap-3 mb-3">
            <SearchInput value={search} onChange={setSearch} placeholder="Find a venue" data-testid="venue-search" />
            <span className="text-[12px] text-pb-faint">{rows.length} spellings, {live.length} merged</span>
          </div>

          {pickedRows.length > 0 && (
            <div className="sticky top-2 z-10 mb-3 rounded-xl border border-pb-hairline2 bg-pb-surface p-3 flex flex-wrap items-center gap-2" data-testid="merge-bar">
              <span className="text-[13px] text-pb-dim">{verb} {pickedRows.length === 1 ? pickedRows[0].spelling : `${pickedRows.length} venues`} as</span>
              <TextInput value={name} onChange={e => { setName(e.target.value); setNameTouched(true) }}
                         aria-label="Venue name" className="min-w-0 flex-1 sm:max-w-[360px]" data-testid="merge-name" />
              <Button variant="primary" size="sm" disabled={saving || !name.trim()} onClick={merge} data-testid="merge-go">{saving ? 'Saving…' : verb}</Button>
              <Button variant="quiet" size="sm" onClick={clear}>Clear</Button>
            </div>
          )}

          <div className="overflow-x-auto rounded-xl border border-pb-hairline bg-pb-surface">
            <table className="w-full text-[13px]" data-testid="venue-table">
              <thead>
                <tr className="text-left font-mono text-[10px] uppercase tracking-[0.1em] text-pb-faint">
                  <th className="py-2.5 pl-4 pr-2" />
                  <th className="py-2.5 pr-3 font-medium">On the scorecard</th>
                  <th className="py-2.5 pr-3 font-medium">Shows as</th>
                  <th className="py-2.5 pr-3 font-medium text-right">Games</th>
                  <th className="py-2.5 pr-4" />
                </tr>
              </thead>
              <tbody>
                {shown.map(r => <VenueRow key={r.spelling} row={r} ticked={!!picked[r.spelling]} onTick={tick} onUndo={undo} busy={busy} />)}
              </tbody>
            </table>
            {shown.length === 0 && <div className="px-4 py-3 text-[12.5px] text-pb-faint">No venue matches "{search}".</div>}
          </div>
        </>
      )}

      </>}
      {tab === 'spellings' && history.length > 0 && (
        <div className="mt-8">
          <SectionHeading>Merge history</SectionHeading>
          <ul className="mt-2 text-[13px] text-pb-dim" data-testid="venue-history">
            {history.map(h => (
              <li key={h.id} className="py-1.5 pb-hairline-b flex flex-wrap items-center gap-2">
                <span className={h.undone ? 'line-through text-pb-faint' : ''}>{h.spelling} → {h.name}</span>
                <span className="text-[11.5px] text-pb-faintest">{when(h.merged_at)}{h.undone ? ', undone' : ''}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </BetterStatsLayout>
  )
}

// Two admin pages from one file: /admin/venues (the three ground tabs) and /admin/opposition.
export default function AdminVenues({ defaultTab = 'missing' }) {
  if (defaultTab === 'opposition') {
    return (
      <BetterStatsLayout title="Opposition" caption="One club, one name">
        <OppositionNames />
      </BetterStatsLayout>
    )
  }
  return <VenuesPage defaultTab={defaultTab} />
}
