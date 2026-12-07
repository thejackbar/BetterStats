import { useState, useEffect, useMemo, useCallback } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../lib/api'
import { useAuth } from '../../contexts/AuthContext'
import { useToast } from '../../contexts/ToastContext'
import BetterStatsLayout from '../../components/admin/BetterStatsLayout'
import MatchLinkFinder from '../../components/admin/MatchLinkFinder'
import { Button, Badge, Note, TextInput } from '../../components/admin/ui'

// What one person did on the card, in a line: "33* (41) · 4/18 (7.2) · 2 ct, 1 ro".
function figuresLine(p) {
  const parts = []
  for (const b of p.batting || []) {
    if (b.did_not_bat) { parts.push('DNB'); continue }
    const notOut = (b.how_out || '').toLowerCase().includes('not out') || (b.how_out || '').toLowerCase().includes('retired')
    parts.push(`${b.runs}${notOut ? '*' : ''}${b.balls != null ? ` (${b.balls})` : ''}`)
  }
  for (const w of p.bowling || []) {
    parts.push(`${w.wickets ?? 0}/${w.runs ?? 0}${w.overs != null ? ` (${w.overs})` : ''}`)
  }
  const f = p.fielding || {}
  const fl = [f.catches ? `${f.catches} ct` : null, f.run_outs ? `${f.run_outs} ro` : null, f.stumpings ? `${f.stumpings} st` : null].filter(Boolean)
  if (fl.length) parts.push(fl.join(', '))
  return parts.length ? parts.join(' · ') : 'Named, no figures on the card'
}

const STATUS = {
  stored: { label: 'Counted', tone: 'calm' },
  missing: { label: 'Stats missing', tone: 'warn' },
  fill_in: { label: 'Fill-in', tone: 'accent' },
  hidden: { label: 'Hidden', tone: 'calm' },
}

// One fill-in's Add form: as a new player under the name on the card (editable), or linked to a
// player the club already holds.
function AddFillIn({ p, players, busy, onAdd, onCancel }) {
  const [name, setName] = useState(p.name || '')
  const [query, setQuery] = useState('')
  const [linkTo, setLinkTo] = useState(null)
  const matches = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return []
    return players.filter(x => (x.display_name || x.name || '').toLowerCase().includes(q)).slice(0, 8)
  }, [query, players])

  return (
    <div className="mt-2 rounded-lg border border-pb-hairline bg-pb-surface2 p-3 text-[13px]" data-testid="fillin-form">
      <label className="block text-pb-dim mb-1" htmlFor={`fi-name-${p.participant_id}`}>Name for the new player</label>
      <TextInput id={`fi-name-${p.participant_id}`} value={name} onChange={e => setName(e.target.value)}
                 disabled={!!linkTo} className="w-full max-w-[360px] mb-3" data-testid="fillin-name" />
      <p className="text-pb-dim mb-1">Or, if they are already one of your players under another record:</p>
      {linkTo ? (
        <div className="flex flex-wrap items-center gap-2 mb-3" data-testid="fillin-linked">
          <span className="text-pb-text">Add to {linkTo.display_name || linkTo.name}</span>
          <Button size="sm" variant="quiet" onClick={() => { setLinkTo(null); setQuery('') }}>Clear</Button>
        </div>
      ) : (
        <div className="relative mb-3 max-w-[360px]">
          <TextInput value={query} onChange={e => setQuery(e.target.value)} placeholder="Search your players"
                     aria-label="Search your players" className="w-full" data-testid="fillin-search" />
          {matches.length > 0 && (
            <ul className="absolute z-10 top-full left-0 right-0 mt-1 rounded-lg border border-pb-hairline bg-pb-surface max-h-48 overflow-y-auto">
              {matches.map(x => (
                <li key={x.id}>
                  <button type="button" onClick={() => { setLinkTo(x); setQuery('') }} data-testid="fillin-pick"
                          className="block w-full text-left px-3 py-2 hover:bg-pb-surface2">{x.display_name || x.name}</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="primary" disabled={busy || (!linkTo && !name.trim())} data-testid="fillin-save"
                onClick={() => onAdd(p, { name: name.trim(), existing_player_id: linkTo?.id || null })}>
          {busy ? 'Adding…' : linkTo ? `Add to ${linkTo.display_name || linkTo.name}` : 'Add as a new player'}
        </Button>
        <Button size="sm" variant="quiet" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  )
}

function PersonRow({ p, players, busy, open, setOpen, onAdd }) {
  const st = STATUS[p.status] || STATUS.stored
  return (
    <li className="pb-hairline-b last:border-b-0 px-3 py-2.5" data-testid="fillin-row" data-status={p.status}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="text-pb-text min-w-0 break-words">
          {p.player_id ? <Link to={`/players/${p.player_id}`} target="_blank" rel="noopener" className="hover:underline">{p.player_name || p.name}</Link> : p.name}
        </span>
        <Badge toneKey={st.tone}>{st.label}</Badge>
        <span className="font-mono text-[12px] text-pb-dim min-w-0 break-words" data-testid="fillin-figures">{figuresLine(p)}</span>
        <span className="ml-auto">
          {p.status === 'fill_in' && !open && (
            <Button size="sm" variant="soft" onClick={() => setOpen(p.participant_id)} data-testid="fillin-add">Add their stats</Button>
          )}
          {p.status === 'missing' && (
            <Button size="sm" variant="soft" disabled={busy} onClick={() => onAdd(p, {})} data-testid="fillin-attach">
              {busy ? 'Adding…' : 'Add their stats'}
            </Button>
          )}
        </span>
      </div>
      {p.status === 'fill_in' && open && (
        <AddFillIn p={p} players={players} busy={busy} onAdd={onAdd} onCancel={() => setOpen(null)} />
      )}
    </li>
  )
}

function FoundGame({ g, players, reload }) {
  const toast = useToast()
  const [open, setOpen] = useState(null)
  const [busy, setBusy] = useState(null)
  const [clash, setClash] = useState(null)

  async function add(p, extra, confirm = false) {
    setBusy(p.participant_id)
    try {
      const r = await api.addFillInStats({
        game_id: g.game_id, participant_id: p.participant_id, ...extra, confirm_same_day_clash: confirm,
      })
      toast.success(r.merged ? `Added to ${r.player_name}` : `${r.player_name}'s figures added`)
      setOpen(null)
      setClash(null)
      reload()
    } catch (e) {
      if (e.detail?.code === 'same_day_clash') setClash({ p, extra, message: e.message })
      else toast.error(e.message)
    } finally { setBusy(null) }
  }

  const fillIns = g.players.filter(p => p.status === 'fill_in' || p.status === 'missing').length
  return (
    <>
      <p className="text-[13px] text-pb-text mb-2" data-testid="found-title">
        {g.played_at || '—'} · {g.grade} · {g.home_team || '?'} v {g.away_team || '?'}
        {' '}<Link to={`/games/${g.game_id}`} target="_blank" rel="noopener" className="text-[12.5px] text-pb-faint hover:text-pb-accent-ink underline">View game</Link>
      </p>
      <p className="text-[12.5px] text-pb-dim mb-2" data-testid="fillin-summary">
        {fillIns
          ? `Your side from the scorecard. ${fillIns} ${fillIns === 1 ? 'person isn\'t' : 'people aren\'t'} in your stats for this game yet.`
          : 'Everyone on your side of this scorecard is already in your stats.'}
      </p>
      {clash && (
        <div className="mb-2" data-testid="fillin-clash">
          <Note toneKey="warn">
            {clash.message}
            <span className="flex flex-wrap gap-2 mt-2">
              <Button size="sm" variant="primary" disabled={!!busy} onClick={() => add(clash.p, clash.extra, true)} data-testid="fillin-clash-confirm">Add anyway</Button>
              <Button size="sm" variant="quiet" onClick={() => setClash(null)}>Cancel</Button>
            </span>
          </Note>
        </div>
      )}
      <ul className="rounded-lg border border-pb-hairline" data-testid="fillin-list">
        {g.players.map(p => (
          <PersonRow key={p.participant_id + p.team} p={p} players={players} busy={busy === p.participant_id}
                     open={open === p.participant_id} setOpen={setOpen} onAdd={add} />
        ))}
      </ul>
    </>
  )
}

// Fill-in players: someone on the club's team sheet for a game whom the club holds no record for.
// The match page shows their line from the live card, but their runs, wickets and catches are in
// nobody's stats until they are added here (backend: services/fill_in_stats.py).
export default function AdminFillIns() {
  const { user } = useAuth()
  const [orgId, setOrgId] = useState(user?.club_id || null)
  const [players, setPlayers] = useState([])

  useEffect(() => {
    if (user?.club_id) setOrgId(user.club_id)
    else api.adminGetSettings().then(s => setOrgId(s.id)).catch(() => {})
  }, [user])
  useEffect(() => {
    if (orgId) api.listPlayers(orgId, { includeHidden: true }).then(setPlayers).catch(() => {})
  }, [orgId])
  const lookup = useCallback(link => api.fillInLookup(link), [])

  return (
    <BetterStatsLayout title="Fill-in Players" caption="Add a fill-in's figures from one game">
      <p className="max-w-[760px] text-[13.5px] text-pb-dim mb-3">
        A fill-in shows on the match page, but their runs, wickets and catches don't count in your stats until
        they are one of your players. Paste the match link, then press Add their stats beside them. You can add
        them as a new player or, if they already play for you under another record, add the game to that player.
        The figures come from the Cricket Australia scorecard, so a resync or Full Rebuild keeps them.
      </p>
      <MatchLinkFinder purpose="fillin" lookup={lookup}
                       label="Paste a match link from play.cricket.com.au, PlayHQ or your BetterCricket site.">
        {(g, reload) => <FoundGame g={g} players={players} reload={reload} />}
      </MatchLinkFinder>
    </BetterStatsLayout>
  )
}
