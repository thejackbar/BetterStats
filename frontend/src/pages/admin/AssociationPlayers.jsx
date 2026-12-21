import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../../lib/api'
import AssociationLayout from '../../components/admin/AssociationLayout'
import {
  BATTING, BOWLING, FIELDING, MAX_PROFILES, acrossClubs, careerTotalLabel, csvFileName, parseProfiles, playerCsv,
  profileKey, profilesParam, show,
} from '../../lib/associationPlayer'

// BetterAssociation Player Spotlight: pick a club in the association, pick one
// of its players, read their career or one season, and make posts from it.
//
// Everything is Cricket Australia's public record (routers/association.py,
// services/association_players.py). A player with more than one profile can be
// merged for this page: the profiles travel in the address (?p=a:1,b:2) and the
// server reads them as one. That merge is temporary: it is never saved, and no
// club's own records change. Downloading or making a post takes the merged
// player with it.
//
// The address holds the whole state (club, p, view, year), so a page can be
// reloaded or shared and opens on the same player.
//
// Other clubs: Cricket Australia gives a person one participant id whichever
// club they play for, so the player's own profile at another club of the
// association is found exactly (GET /admin/association/player/elsewhere).
// Names that could be theirs are listed apart, as a guess to check. Adding
// either is the same temporary merge; across clubs it is the player's
// association record, shown club by club.

const INPUT = 'w-full min-w-0 bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text'
const CARD = 'rounded border pb-hairline bg-pb-surface p-4'
const POLL_MS = 5000
const POLL_MAX = 36

const POSTS = [
  { template: 'PS1', label: 'Player card' },
  { template: 'PS2', label: 'Stat sheet' },
  { template: 'PS3', label: 'Season breakdown', season: true },
]

function Crest({ src, name, size = 28 }) {
  if (src) return <img src={src} alt="" className="shrink-0 object-contain" style={{ width: size, height: size }} />
  const mono = String(name || '').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase() || '?'
  return (
    <span className="shrink-0 rounded-full border pb-hairline grid place-items-center font-mono text-[10px] text-pb-dim"
      style={{ width: size, height: size }} aria-hidden="true">{mono}</span>
  )
}

function ClubPicker({ clubs, error, loading, noSources, failed, onPick }) {
  const [q, setQ] = useState('')
  const shown = (clubs || []).filter(c => !q.trim() || `${c.name} ${c.short}`.toLowerCase().includes(q.trim().toLowerCase()))
  return (
    <section className={CARD} data-testid="club-picker">
      <h2 className="text-base font-semibold text-pb-text mb-1">Pick a club</h2>
      <p className="text-xs text-pb-dim mb-3">Every club with a side in your associations this season, in the grades you ticked. A club on BetterCricket is read from its own records, the way its public stats show them. The rest come from play.cricket.com.au.</p>
      {loading && <p className="font-mono text-[10px] text-pb-faint">Reading the grades…</p>}
      {error && <p className="text-[11px] text-red-500" role="alert">{error}</p>}
      {noSources && (
        <p className="text-xs text-pb-dim">Save an association first under <Link to="/admin/association" className="underline text-pb-text">Associations</Link>, then its clubs show here.</p>
      )}
      {!loading && !noSources && clubs && clubs.length === 0 && !error && (
        <p className="text-xs text-pb-dim">No clubs came through. The ticked grades may have no matches drawn yet.</p>
      )}
      {clubs && clubs.length > 0 && (
        <>
          <input className={`${INPUT} mb-3`} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search clubs" aria-label="Search clubs" />
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
            {shown.map(c => (
              <button key={c.id} type="button" onClick={() => onPick(c.id)} data-testid="club-option"
                className="flex items-center gap-3 rounded border pb-hairline px-3 py-2 text-left hover:border-pb-accent min-w-0">
                <Crest src={c.logo} name={c.short} size={32} />
                <span className="min-w-0 flex-1">
                  <span className="block text-sm text-pb-text truncate">{c.short}</span>
                  <span className="block font-mono text-[10px] text-pb-faint truncate">{c.grades.map(g => g.name).join(' · ')}</span>
                  {c.on_bettercricket && <span className="block font-mono text-[9px] tracking-wide text-pb-accent" data-testid="on-bettercricket">ON BETTERCRICKET</span>}
                </span>
              </button>
            ))}
          </div>
        </>
      )}
      {failed?.length > 0 && (
        <p className="text-[11px] text-pb-faint mt-3">Could not read {failed.join(', ')} just now, so clubs only in {failed.length === 1 ? 'that grade' : 'those grades'} may be missing.</p>
      )}
    </section>
  )
}

function careerNote(status, club) {
  if (!status || status.status === 'ready') return null
  if (status.status === 'failed') return `Cricket Australia's full record for ${club} could not be read just now. This season's players are listed; try again shortly for the rest.`
  return `Reading ${club}'s full record from play.cricket.com.au. This season's players are listed already; everyone else arrives in about a minute.`
}

function PlayerPicker({ data, loading, error, selected, onPick, onMergeGroup, compact = false }) {
  const [q, setQ] = useState('')
  const [all, setAll] = useState(false)
  const players = data?.players || []
  const term = q.trim().toLowerCase()
  const filtered = players.filter(p => !term || p.name.toLowerCase().includes(term))
  const limit = term || all ? 300 : 40
  const shown = filtered.slice(0, limit)
  const byPid = Object.fromEntries(players.map(p => [p.pid, p]))
  const note = data?.source === 'club'
    ? `${data?.club?.short || 'This club'} is on BetterCricket, so these are its own records: its merges, the history it has added, and only the players it shows publicly.`
    : careerNote(data?.career, data?.club?.short)
  return (
    <div data-testid="player-picker">
      {loading && <p className="font-mono text-[10px] text-pb-faint">Reading the club's players…</p>}
      {error && <p className="text-[11px] text-red-500" role="alert">{error}</p>}
      {note && <p className="text-[11px] text-pb-dim mb-2" data-testid="career-note">{note}</p>}
      {!compact && data?.similar?.length > 0 && (
        <div className="rounded border pb-hairline bg-pb-surface2 p-3 mb-3" data-testid="similar">
          <p className="text-xs text-pb-text mb-2">These may be one person with more than one profile. Check, then open them merged.</p>
          <ul className="flex flex-col gap-1.5">
            {data.similar.slice(0, 8).map(gp => (
              <li key={gp.pids.join()} className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-pb-text min-w-0">
                  {gp.pids.map(pid => {
                    const p = byPid[pid]
                    const m = p?.career?.matches
                    return `${p?.name || pid}${m ? ` (${m} games)` : ''}`
                  }).join(' and ')}
                </span>
                <span className="font-mono text-[10px] text-pb-faint">{gp.reason.toUpperCase()}</span>
                <button type="button" className="btn-ghost border pb-hairline !px-2 !py-0.5 !text-[11px]" onClick={() => onMergeGroup(gp.pids)}
                  data-testid="open-merged">Open merged</button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {players.length > 0 && (
        <input className={`${INPUT} mb-2`} value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Search ${players.length} players`} aria-label="Search players" />
      )}
      <ul className="divide-y pb-hairline">
        {shown.map(p => {
          const on = selected?.includes(p.pid)
          const s = p.season?.[0]
          return (
            <li key={p.pid}>
              <button type="button" onClick={() => onPick(p.pid)} data-testid="player-option" aria-pressed={on}
                className={`w-full flex items-center gap-3 px-2 py-2 text-left hover:bg-pb-surface2 min-w-0 ${on ? 'text-pb-accent' : 'text-pb-text'}`}>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm truncate">{p.name}</span>
                  <span className="block font-mono text-[10px] text-pb-faint truncate">
                    {p.career ? `${p.career.matches} games · ${p.career.runs} runs · ${p.career.wickets} wkts` : 'This season only so far'}
                  </span>
                </span>
                {p.season?.length > 0 && (
                  <span className="shrink-0 font-mono text-[10px] text-pb-dim text-right">
                    {p.season.map(x => x.grade).join(' · ')}{s ? <span className="block text-pb-faint">{`${s.runs} runs · ${s.wickets} wkts`}</span> : null}
                  </span>
                )}
              </button>
            </li>
          )
        })}
      </ul>
      {!term && !all && filtered.length > limit && (
        <button type="button" className="mt-2 font-mono text-[10px] text-pb-faint hover:text-pb-text" onClick={() => setAll(true)}>
          {`SHOW ALL ${filtered.length}`}
        </button>
      )}
    </div>
  )
}

function StatTable({ title, cols, rows }) {
  return (
    <div className="min-w-0">
      <h3 className="font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">{title}</h3>
      <div className="overflow-x-auto">
        <table className="w-full text-xs tabular-nums">
          <thead>
            <tr className="text-pb-faint">
              <th className="text-left font-normal py-1 pr-3"> </th>
              {cols.map(c => <th key={c.key} className="text-right font-normal py-1 px-1.5" title={c.long}>{c.label}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className={`border-t pb-hairline ${r.total ? 'font-semibold text-pb-text' : 'text-pb-dim'}`}>
                <td className="text-left py-1 pr-3 whitespace-nowrap">{r.label}</td>
                {cols.map(c => <td key={c.key} className="text-right py-1 px-1.5">{r.rec ? show(c.get(r.rec)) : '–'}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function StatBlock({ rows }) {
  return (
    <div className="flex flex-col gap-4" data-testid="stat-block">
      <StatTable title="Batting" cols={BATTING} rows={rows} />
      <StatTable title="Bowling" cols={BOWLING} rows={rows} />
      <StatTable title="Fielding" cols={FIELDING} rows={rows} />
    </div>
  )
}

function download(name, body) {
  const url = URL.createObjectURL(new Blob([body], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// Add another profile to the merge: from the same club's list, or another club's.
function AddProfile({ clubs, homeClub, keys, onAdd, onClose }) {
  const [club, setClub] = useState(homeClub)
  const [list, setList] = useState({ data: null, error: '', loading: true })
  useEffect(() => {
    if (!club) return
    let live = true
    setList({ data: null, error: '', loading: true })
    api.associationClubPlayers(club)
      .then(d => { if (live) setList({ data: d, error: '', loading: false }) })
      .catch(e => { if (live) setList({ data: null, error: e.message || 'Could not read that club', loading: false }) })
    return () => { live = false }
  }, [club])
  const taken = keys.filter(k => k.startsWith(`${club}:`)).map(k => k.split(':')[1])
  return (
    <div className="rounded border pb-hairline bg-pb-surface2 p-3" data-testid="add-profile">
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <span className="text-xs text-pb-text">Merge another profile from</span>
        <select className="bg-pb-surface border pb-hairline rounded px-2 py-1 text-xs text-pb-text min-w-0" value={club}
          onChange={(e) => setClub(e.target.value)} aria-label="Club to merge from">
          {(clubs || []).map(c => <option key={c.id} value={c.id}>{c.short}</option>)}
        </select>
        <button type="button" className="ml-auto font-mono text-[10px] text-pb-faint hover:text-pb-text" onClick={onClose}>CLOSE</button>
      </div>
      <div className="max-h-72 overflow-y-auto">
        <PlayerPicker data={list.data} loading={list.loading} error={list.error} selected={taken} compact
          onPick={(pid) => { if (!taken.includes(pid)) onAdd(profileKey(club, pid)) }} onMergeGroup={() => {}} />
      </div>
    </div>
  )
}

const ELSE_POLL_MAX = 60

function OtherClubRow({ r, canAdd, onAdd }) {
  return (
    <li className="flex items-center gap-2 py-1.5 border-t pb-hairline first:border-t-0" data-testid="elsewhere-row">
      <Crest src={r.logo} name={r.club} size={22} />
      <div className="min-w-0 flex-1">
        <div className="text-sm text-pb-text truncate">{r.name || 'Player'} <span className="text-pb-faint">· {r.club}</span></div>
        {r.source === 'club' && <div className="font-mono text-[9px] tracking-wide text-pb-accent">CLUB RECORD ON BETTERCRICKET</div>}
        <div className="font-mono text-[10px] text-pb-faint">
          {[`${r.matches ?? 0} games`, r.runs ? `${r.runs} runs` : '', r.wickets ? `${r.wickets} wkts` : ''].filter(Boolean).join(', ')}
        </div>
      </div>
      <button type="button" disabled={!canAdd} onClick={() => onAdd([r.key])} aria-label={`Add ${r.name || 'this profile'} at ${r.club}`}
        className="font-mono text-[10px] text-pb-accent hover:underline disabled:text-pb-faint disabled:no-underline shrink-0">+ ADD</button>
    </li>
  )
}

// The player at the association's other clubs. Reads the career cache only,
// until the person asks to check the clubs not read yet; then it keeps
// starting the next paced batch until every club is read (bounded).
function OtherClubs({ pKey, room, onAdd }) {
  const [state, setState] = useState({ data: null, error: '', loading: true })
  // How many times the person asked to check the unread clubs; 0 is never, so
  // nothing is read from play.cricket until they ask. It survives adding a
  // profile: the clubs being read are the association's, not the player's.
  const [asked, setAsked] = useState(0)
  const polls = useRef(0)

  useEffect(() => {
    if (!pKey) return undefined
    let live = true
    let timer = null
    polls.current = 0
    const load = (read) => {
      api.associationPlayerElsewhere(pKey, read).then((d) => {
        if (!live) return
        setState({ data: d, error: '', loading: false })
        const c = d?.clubs || {}
        const left = (c.reading?.length || 0) + (c.waiting?.length || 0)
        if (asked && left && polls.current < ELSE_POLL_MAX) {
          polls.current += 1
          // Start the next batch once the last one is done.
          timer = setTimeout(() => load(!c.reading?.length && !!c.waiting?.length), POLL_MS)
        }
      }).catch((e) => { if (live) setState({ data: null, error: e.message || 'Could not look at the other clubs', loading: false }) })
    }
    setState(s => ({ ...s, loading: true }))
    load(asked > 0)
    return () => { live = false; clearTimeout(timer) }
  }, [pKey, asked])

  const d = state.data
  const c = d?.clubs || {}
  const unchecked = (c.total || 0) - (c.checked || 0)
  const busy = (c.reading?.length || 0) > 0 || (asked > 0 && (c.waiting?.length || 0) > 0)
  const same = d?.same || []
  const similar = d?.similar || []
  return (
    <div className="rounded border pb-hairline bg-pb-surface2/40 p-3 mb-3" data-testid="elsewhere">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
        <span className="font-mono text-[10px] tracking-wide2 text-pb-faint">OTHER CLUBS IN THE ASSOCIATION</span>
        {d && c.total > 0 && (
          <span className="font-mono text-[10px] text-pb-faint" data-testid="elsewhere-coverage">
            {`Checked ${c.checked} of ${c.total} clubs`}
          </span>
        )}
      </div>
      {state.loading && !d && <p className="font-mono text-[10px] text-pb-faint">Looking…</p>}
      {state.error && <p className="text-[11px] text-pb-red" role="alert">{state.error}</p>}
      {d && (
        <>
          {same.length > 0 && (
            <div className="mt-2" data-testid="elsewhere-same">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs text-pb-text">The same play.cricket profile at {same.length === 1 ? 'another club' : `${same.length} other clubs`}</p>
                {same.length > 1 && (
                  <button type="button" disabled={room < same.length} onClick={() => onAdd(same.map(r => r.key))}
                    className="btn-primary !px-2.5 !py-1 !text-xs" data-testid="elsewhere-add-all">Add all {same.length}</button>
                )}
              </div>
              <ul className="mt-1">{same.map(r => <OtherClubRow key={r.key} r={r} canAdd={room > 0} onAdd={onAdd} />)}</ul>
            </div>
          )}
          {similar.length > 0 && (
            <div className="mt-3" data-testid="elsewhere-similar">
              <p className="text-xs text-pb-text">A different profile with a name like theirs</p>
              <p className="text-[11px] text-pb-faint">These may be someone else. Check the games and clubs before you add one.</p>
              <ul className="mt-1">{similar.map(r => <OtherClubRow key={r.key} r={r} canAdd={room > 0} onAdd={onAdd} />)}</ul>
              {d.more > 0 && <p className="font-mono text-[10px] text-pb-faint mt-1">and {d.more} more with that surname</p>}
            </div>
          )}
          {!same.length && !similar.length && (
            <p className="text-[11px] text-pb-dim mt-1" data-testid="elsewhere-none">
              {c.checked ? `No other profile for ${d.names?.[0] || 'this player'} at the ${c.checked} club${c.checked === 1 ? '' : 's'} checked so far.` : 'No other club has been checked yet.'}
            </p>
          )}
          {room <= 0 && (same.length > 0 || similar.length > 0) && (
            <p className="text-[11px] text-pb-faint mt-2">{`At most ${MAX_PROFILES} profiles can be read together. Take one out to add another.`}</p>
          )}
          {unchecked > 0 && (
            <div className="flex flex-wrap items-center gap-2 mt-3 pt-2 border-t pb-hairline">
              {busy ? (
                <p className="text-[11px] text-pb-dim" data-testid="elsewhere-reading">
                  {`Reading ${unchecked} club${unchecked === 1 ? '' : 's'}' records from play.cricket.com.au, a batch at a time. This can take a few minutes; the list fills in as each one lands.`}
                </p>
              ) : (
                <>
                  <p className="text-[11px] text-pb-dim">{`${unchecked} club${unchecked === 1 ? ' has' : 's have'} not been read yet.`}</p>
                  <button type="button" className="btn-ghost border pb-hairline !px-2.5 !py-1 !text-xs" onClick={() => setAsked(n => n + 1)}
                    data-testid="elsewhere-check">Check the other {unchecked} club{unchecked === 1 ? '' : 's'}</button>
                </>
              )}
            </div>
          )}
          {c.failed?.length > 0 && <p className="text-[11px] text-pb-faint mt-2">{`Could not read ${c.failed.join(', ')} just now.`}</p>}
        </>
      )}
    </div>
  )
}

export default function AssociationPlayers() {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const clubId = params.get('club') || ''
  const keys = useMemo(() => parseProfiles(params.get('p')), [params])
  const view = params.get('view') === 'season' ? 'season' : 'career'
  const year = params.get('year') || ''

  const [clubs, setClubs] = useState({ list: null, error: '', loading: true, noSources: false, failed: [] })
  const [roster, setRoster] = useState({ data: null, error: '', loading: false })
  const [player, setPlayer] = useState({ data: null, error: '', loading: false })
  const [adding, setAdding] = useState(false)
  const pollRoster = useRef(0)
  const pollPlayer = useRef(0)

  const setQuery = useCallback((patch) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === undefined || v === '') next.delete(k)
      else next.set(k, v)
    }
    setParams(next)
  }, [params, setParams])

  useEffect(() => {
    api.associationClubs()
      .then(d => setClubs({ list: d.clubs || [], error: '', loading: false, noSources: !!d.no_sources, failed: d.failed || [] }))
      .catch(e => setClubs({ list: [], error: e.message || 'Could not read the clubs', loading: false, noSources: false, failed: [] }))
  }, [])

  const club = (clubs.list || []).find(c => c.id === clubId) || null

  // The club's players. While its career record is being read, look again every
  // few seconds (bounded), so the rest of the list arrives on its own.
  useEffect(() => {
    if (!clubId) { setRoster({ data: null, error: '', loading: false }); return undefined }
    let live = true
    let timer = null
    pollRoster.current = 0
    const load = () => {
      api.associationClubPlayers(clubId).then((d) => {
        if (!live) return
        setRoster({ data: d, error: '', loading: false })
        if (d?.career?.status === 'pending' && pollRoster.current < POLL_MAX) {
          pollRoster.current += 1
          timer = setTimeout(load, POLL_MS)
        }
      }).catch((e) => { if (live) setRoster({ data: null, error: e.message || 'Could not read the players', loading: false }) })
    }
    setRoster({ data: null, error: '', loading: true })
    load()
    return () => { live = false; clearTimeout(timer) }
  }, [clubId])

  const pKey = profilesParam(keys)
  useEffect(() => {
    if (!pKey) { setPlayer({ data: null, error: '', loading: false }); return undefined }
    let live = true
    let timer = null
    pollPlayer.current = 0
    const load = () => {
      api.associationPlayer(pKey, view === 'season' ? year : '').then((d) => {
        if (!live) return
        setPlayer({ data: d, error: '', loading: false })
        if (d?.career?.status === 'pending' && pollPlayer.current < POLL_MAX) {
          pollPlayer.current += 1
          timer = setTimeout(load, POLL_MS)
        }
      }).catch((e) => { if (live) setPlayer({ data: null, error: e.message || 'Could not read that player', loading: false }) })
    }
    setPlayer(s => ({ ...s, error: '', loading: true }))
    load()
    return () => { live = false; clearTimeout(timer) }
  }, [pKey, view, year])

  // Season view with no year picked: the newest the clubs hold.
  const years = player.data?.years || []
  useEffect(() => {
    if (view === 'season' && !year && years.length) setQuery({ year: years[0] })
  }, [view, year, years, setQuery])

  const pickClub = (id) => setQuery({ club: id, p: null, year: null, view: null })
  const pickPlayer = (pid) => { setAdding(false); setQuery({ p: profileKey(clubId, pid) }) }
  const openMerged = (pids) => setQuery({ p: profilesParam(pids.slice(0, MAX_PROFILES).map(pid => profileKey(clubId, pid))) })
  const addProfile = (k) => { if (keys.length < MAX_PROFILES && !keys.includes(k)) setQuery({ p: profilesParam([...keys, k]) }) }
  const addProfiles = (ks) => setQuery({ p: profilesParam([...keys, ...ks.filter(k => !keys.includes(k))].slice(0, MAX_PROFILES)) })
  const removeProfile = (k) => setQuery({ p: profilesParam(keys.filter(x => x !== k)) || null })

  const d = player.data
  const makePost = (template) => {
    const q = new URLSearchParams({ template, p: pKey, scope: view })
    if (view === 'season' && year) q.set('year', year)
    navigate(`/admin/social-post?${q.toString()}`)
  }

  // Across clubs: one row a club (the player's history), then the association
  // total. Within one club: each profile, then the merged total.
  const careerRows = !d ? [] : [
    ...(acrossClubs(d)
      ? (d.career?.by_club || []).map(c => ({ label: `${c.club_name || c.club}${c.profiles > 1 ? ` (${c.profiles} profiles)` : ''}`, rec: c }))
      : d.merged ? (d.profiles || []).map(p => ({ label: `${p.name || 'Profile'} · ${p.club}`, rec: p.career })) : []),
    { label: careerTotalLabel(d), rec: d.career?.total, total: true },
  ]
  const seasonRows = !d?.season ? [] : [
    ...(d.season.rows || []).map(r => ({ label: `${r.season} · ${r.club}`, rec: r })),
    ...(d.season.total ? [{ label: `${String(d.season.year || '').replace('-', '/')} total`, rec: d.season.total, total: true }] : []),
  ]

  return (
    <AssociationLayout title="Player Spotlight" caption="Pick a club and a player, read their career or a season, and make a post">
      <div className="max-w-5xl mx-auto flex flex-col gap-4">
        {!clubId && (
          <ClubPicker clubs={clubs.list} error={clubs.error} loading={clubs.loading} noSources={clubs.noSources}
            failed={clubs.failed} onPick={pickClub} />
        )}

        {clubId && (
          <section className={CARD}>
            <div className="flex items-center gap-3 mb-3 min-w-0">
              <Crest src={club?.logo} name={club?.short} size={36} />
              <div className="min-w-0 flex-1">
                <h2 className="text-base font-semibold text-pb-text truncate" data-testid="club-name">{club?.short || roster.data?.club?.short || 'Club'}</h2>
                {club && <p className="font-mono text-[10px] text-pb-faint truncate">{club.grades.map(g => g.name).join(' · ')}</p>}
              </div>
              <button type="button" className="btn-ghost border pb-hairline !px-2.5 !py-1 !text-xs shrink-0" onClick={() => setQuery({ club: null, p: null, year: null, view: null })}
                data-testid="change-club">Change club</button>
            </div>
            {!keys.length && (
              <PlayerPicker data={roster.data} loading={roster.loading} error={roster.error} selected={[]}
                onPick={pickPlayer} onMergeGroup={openMerged} />
            )}
            {keys.length > 0 && (
              <button type="button" className="font-mono text-[10px] text-pb-faint hover:text-pb-text" onClick={() => setQuery({ p: null, year: null, view: null })}
                data-testid="change-player">← ALL {String(club?.short || 'CLUB').toUpperCase()} PLAYERS</button>
            )}
          </section>
        )}

        {keys.length > 0 && (
          <section className={CARD} data-testid="player-card">
            {player.loading && !d && <p className="font-mono text-[10px] text-pb-faint">Reading the player…</p>}
            {player.error && <p className="text-[11px] text-red-500" role="alert">{player.error}</p>}
            {d && (
              <>
                <div className="flex flex-wrap items-start gap-3 mb-3">
                  <Crest src={d.logo} name={d.club} size={48} />
                  <div className="min-w-0 flex-1 basis-48">
                    <h2 className="text-xl font-semibold text-pb-text" data-testid="player-name">{d.name || 'Player'}</h2>
                    <p className="font-mono text-[10px] text-pb-faint">{[...new Set((d.profiles || []).map(p => p.club))].join(' / ')}</p>
                  </div>
                  <div className="flex flex-wrap gap-2 shrink-0">
                    <button type="button" className="btn-ghost border pb-hairline !px-2.5 !py-1 !text-xs" data-testid="download-csv"
                      disabled={!d.career?.total && !d.season?.total}
                      onClick={() => download(csvFileName(d), playerCsv(d))}>Download CSV</button>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1.5 mb-2" data-testid="profiles">
                  <span className="font-mono text-[10px] text-pb-faint mr-1">{keys.length > 1 ? 'PROFILES MERGED' : 'PROFILE'}</span>
                  {(d.profiles || []).map(p => (
                    <span key={p.key} className="inline-flex items-center gap-1.5 rounded-full border pb-hairline pl-2.5 pr-1.5 py-0.5 text-xs text-pb-text">
                      {`${p.name || 'Not read yet'} · ${p.club}${p.career ? ` · ${p.career.matches} games` : ''}`}
                      <span className="font-mono text-[9px] tracking-wide text-pb-faint" data-testid="profile-source">{p.source === 'club' ? 'CLUB RECORD' : 'PLAY.CRICKET'}</span>
                      {keys.length > 1 && (
                        <button type="button" aria-label={`Take ${p.name || 'this profile'} out of the merge`} onClick={() => removeProfile(p.key)}
                          className="text-pb-faint hover:text-pb-text px-1">×</button>
                      )}
                    </span>
                  ))}
                  {keys.length < MAX_PROFILES && !adding && (
                    <button type="button" className="font-mono text-[10px] text-pb-accent hover:underline ml-1" onClick={() => setAdding(true)}
                      data-testid="merge-another">+ MERGE ANOTHER PROFILE</button>
                  )}
                </div>
                {keys.length > 1 && (
                  <p className="text-[11px] text-pb-dim mb-3" data-testid="merge-note">
                    A temporary merge: these profiles are read as one player on this page, in the download and in posts made from here. Nothing is saved, and nothing changes in any club's records.
                  </p>
                )}
                <OtherClubs pKey={pKey} room={MAX_PROFILES - keys.length} onAdd={addProfiles} />
                {adding && (
                  <div className="mb-3">
                    <AddProfile clubs={clubs.list} homeClub={clubId || keys[0].split(':')[0]} keys={keys}
                      onAdd={(k) => { addProfile(k); setAdding(false) }} onClose={() => setAdding(false)} />
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-2 border-t pb-hairline pt-3 mb-3">
                  <div className="inline-flex rounded border pb-hairline overflow-hidden" role="group" aria-label="Figures to show">
                    {[['career', 'Career'], ['season', 'Season']].map(([k, label]) => (
                      <button key={k} type="button" aria-pressed={view === k} onClick={() => setQuery({ view: k === 'career' ? null : k })}
                        className={`px-3 py-1 text-xs ${view === k ? 'bg-pb-surface2 text-pb-accent' : 'text-pb-faint'}`}>{label}</button>
                    ))}
                  </div>
                  {view === 'season' && (
                    <select className="bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-xs text-pb-text" value={year}
                      onChange={(e) => setQuery({ year: e.target.value })} aria-label="Season" data-testid="year-picker">
                      {!years.length && <option value="">No seasons</option>}
                      {years.map(y => <option key={y} value={y}>{y.replace('-', '/')}</option>)}
                    </select>
                  )}
                  {player.loading && <span className="font-mono text-[10px] text-pb-faint">READING…</span>}
                </div>

                {view === 'career' && (
                  <>
                    {d.career?.status === 'pending' && (
                      <p className="text-[11px] text-pb-dim mb-2" data-testid="career-pending">
                        Reading the full record for {d.career.pending.join(', ')} from play.cricket.com.au. The figures fill in on their own in about a minute.
                      </p>
                    )}
                    <StatBlock rows={careerRows} />
                    <p className="text-[11px] text-pb-faint mt-3">{d.career?.lens}</p>
                  </>
                )}
                {view === 'season' && (
                  <>
                    {d.season?.error === 'no_seasons' && <p className="text-[11px] text-pb-dim mb-2">No season in that year for these clubs.</p>}
                    {d.season && !d.season.error && !d.season.rows?.length && (
                      <p className="text-[11px] text-pb-dim mb-2" data-testid="season-empty">No figures for this player in {String(d.season.year).replace('-', '/')}.</p>
                    )}
                    {seasonRows.length > 0 && <StatBlock rows={seasonRows} />}
                    {d.season?.failed?.length > 0 && (
                      <p className="text-[11px] text-pb-faint mt-2">Could not read {d.season.failed.join(', ')} just now, so the total may be short.</p>
                    )}
                    <p className="text-[11px] text-pb-faint mt-3">Every season the club holds in that cricket year (July to June), all grades, as play.cricket.com.au has them.</p>
                  </>
                )}

                <div className="border-t pb-hairline pt-3 mt-4 flex flex-wrap items-center gap-2" data-testid="make-posts">
                  <span className="text-xs text-pb-text mr-1">Make a post{view === 'season' && year ? ` (${year.replace('-', '/')} season)` : ' (career)'}</span>
                  {POSTS.filter(p => !p.season || view === 'season').map(p => (
                    <button key={p.template} type="button" className="btn-primary !px-3 !py-1.5 !text-xs" onClick={() => makePost(p.template)}
                      disabled={view === 'season' ? !d.season?.total : !d.career?.total}>{p.label}</button>
                  ))}
                </div>
              </>
            )}
          </section>
        )}
      </div>
    </AssociationLayout>
  )
}
