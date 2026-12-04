import { useState, useEffect, useCallback, useMemo } from 'react'
import { api } from '../../lib/api'
import { useToast } from '../../contexts/ToastContext'
import { PbSpinner } from '../../lib/presskit'
import BetterStatsLayout from '../../components/admin/BetterStatsLayout'
import { Button, Badge, Note, SearchInput, TextInput, SectionHeading, SegButtons, Select, Checkbox } from '../../components/admin/ui'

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

function GameRow({ g, ticked, onTick, onClear, busy }) {
  return (
    <tr className="pb-hairline-t" data-testid="nogame-row" data-game-id={g.game_id}>
      <td className="py-2.5 pl-4 pr-2 w-8">
        <input type="checkbox" aria-label={`Pick the game on ${g.played_at || 'an unknown date'}`} checked={ticked}
               onChange={e => onTick(g.game_id, e.target.checked)} className="accent-pb-accent cursor-pointer" />
      </td>
      <td className="py-2.5 pr-3 font-mono text-pb-dim whitespace-nowrap">{g.played_at || '—'}</td>
      <td className="py-2.5 pr-3 text-pb-dim min-w-0 break-words">{g.grade}</td>
      <td className="py-2.5 pr-3 text-pb-text min-w-0 break-words">{g.home_team || '?'} v {g.away_team || '?'}</td>
      <td className="py-2.5 pr-3 min-w-0 break-words">
        {g.venue
          ? <span className="inline-flex flex-wrap items-center gap-2"><span className="text-pb-text">{g.venue}</span><Badge toneKey="accent">Typed</Badge></span>
          : <span className="text-pb-faint">None</span>}
      </td>
      <td className="py-2.5 pr-4 text-right">
        {g.venue ? <Button size="sm" variant="quiet" disabled={busy === g.game_id} onClick={() => onClear(g)}>Clear</Button> : null}
      </td>
    </tr>
  )
}

// Games whose scorecard names no ground (a source dropped it). The club types it in: it is kept
// apart from the game, so a resync cannot wipe it, and the card's own ground wins if it returns.
function MissingVenues({ knownNames, onChanged }) {
  const toast = useToast()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [season, setSeason] = useState('')
  const [hideTyped, setHideTyped] = useState(true)
  const [picked, setPicked] = useState({})
  const [venue, setVenue] = useState('')
  const [saving, setSaving] = useState(false)
  const [busy, setBusy] = useState(null)

  const load = useCallback(() => {
    api.gamesMissingVenue().then(d => { setData(d); setError(null) }).catch(e => setError(e.message))
  }, [])
  useEffect(() => { load() }, [load])

  const games = data?.games || []
  const seasons = useMemo(() => [...new Set(games.map(g => g.season).filter(Boolean))], [games])
  const shown = games.filter(g => (!season || g.season === season) && (!hideTyped || !g.venue))
  const pickedIds = Object.keys(picked)
  const tick = (id, on) => setPicked(p => { const n = { ...p }; if (on) n[id] = true; else delete n[id]; return n })
  const allShownPicked = shown.length > 0 && shown.every(g => picked[g.game_id])
  const tickAll = on => setPicked(p => { const n = { ...p }; shown.forEach(g => { if (on) n[g.game_id] = true; else delete n[g.game_id] }); return n })

  async function save() {
    if (!pickedIds.length || !venue.trim()) return
    setSaving(true)
    try {
      const r = await api.fillGameVenues(pickedIds, venue.trim())
      const skipped = (r.skipped_card_has_venue || []).length
      toast.success(`Ground set for ${r.saved} game${r.saved === 1 ? '' : 's'}${skipped ? `. ${skipped} already had one on the scorecard, so were left as they are` : ''}`)
      setPicked({}); setVenue(''); load(); onChanged?.()
    } catch (e) { toast.error(e.message) } finally { setSaving(false) }
  }
  async function clear(g) {
    setBusy(g.game_id)
    try { await api.clearGameVenue(g.game_id); toast.success('Typed ground cleared'); load(); onChanged?.() }
    catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }

  if (error) return <Note toneKey="block">{error}</Note>
  if (!data) return <PbSpinner message="Finding games with no ground…" />
  if (!data.no_venue_on_card) return <Note toneKey="calm">Every game on the site has a ground on its scorecard.</Note>

  return (
    <>
      <p className="max-w-[760px] text-[13.5px] text-pb-dim mb-3" data-testid="nogame-counts">
        {data.no_venue_on_card} game{data.no_venue_on_card === 1 ? ' has' : 's have'} no ground on the scorecard. {data.typed} {data.typed === 1 ? 'has' : 'have'} a
        ground typed in. Tick the games played at one ground, type it and press Save. What you type is kept apart from the
        scorecard, so a resync will not wipe it, and if the scorecard ever names the ground again, the scorecard wins.
        {games.length < data.no_venue_on_card ? ` Showing the newest ${games.length}.` : ''}
      </p>
      <div className="flex flex-wrap items-center gap-3 mb-3">
        {seasons.length > 1 && (
          <Select value={season} onChange={e => setSeason(e.target.value)} aria-label="Season" className="max-w-[220px]" data-testid="nogame-season">
            <option value="">Every season</option>
            {seasons.map(sn => <option key={sn} value={sn}>{sn}</option>)}
          </Select>
        )}
        <Checkbox checked={hideTyped} onChange={setHideTyped}>Hide games with a ground typed in</Checkbox>
      </div>
      {pickedIds.length > 0 && (
        <div className="sticky top-2 z-10 mb-3 rounded-xl border border-pb-hairline2 bg-pb-surface p-3 flex flex-wrap items-center gap-2" data-testid="fill-bar">
          <span className="text-[13px] text-pb-dim">Ground for {pickedIds.length} game{pickedIds.length === 1 ? '' : 's'}</span>
          <TextInput value={venue} onChange={e => setVenue(e.target.value)} list="known-venues" placeholder="Type or pick a ground"
                     aria-label="Ground" className="min-w-0 flex-1 sm:max-w-[360px]" data-testid="fill-venue" />
          <datalist id="known-venues">{knownNames.map(n => <option key={n} value={n} />)}</datalist>
          <Button variant="primary" size="sm" disabled={saving || !venue.trim()} onClick={save} data-testid="fill-go">{saving ? 'Saving…' : 'Save'}</Button>
          <Button variant="quiet" size="sm" onClick={() => setPicked({})}>Clear</Button>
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
              <th className="py-2.5 pr-3 font-medium">Match</th>
              <th className="py-2.5 pr-3 font-medium">Ground</th>
              <th className="py-2.5 pr-4" />
            </tr>
          </thead>
          <tbody>
            {shown.map(g => <GameRow key={g.game_id} g={g} ticked={!!picked[g.game_id]} onTick={tick} onClear={clear} busy={busy} />)}
          </tbody>
        </table>
        {shown.length === 0 && <div className="px-4 py-3 text-[12.5px] text-pb-faint">Nothing left to fill here. Untick "Hide games with a ground typed in" to change one.</div>}
      </div>
    </>
  )
}

// One ground can reach us spelt two ways ("WACA", "W.A.C.A. Ground"), and venue records then split
// it in two. Tick the spellings that are the same ground, give it one name and merge. The games
// keep the card's spelling: the merge is how the site reads it, and Undo puts it back.
export default function AdminVenues() {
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
  const [tab, setTab] = useState('spellings')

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

  const verb = pickedRows.length === 1 ? 'Rename' : 'Merge'
  const live = history.filter(h => !h.undone)

  return (
    <BetterStatsLayout title="Venues" caption="One ground, one name">
      <div className="mb-4">
        <SegButtons
          tabs={[{ key: 'spellings', label: 'Spellings' }, { key: 'missing', label: 'Games with no ground' }]}
          value={tab} onChange={setTab} />
      </div>
      {tab === 'missing' && <MissingVenues knownNames={[...new Set(rows.map(r => r.name))].sort()} onChanged={load} />}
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
