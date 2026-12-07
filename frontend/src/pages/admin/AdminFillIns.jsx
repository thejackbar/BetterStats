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
  linked: { label: 'Linked', tone: 'accent' },
}

// The player search shared by Add (link a fill-in) and Link (a hidden player).
function PlayerSearch({ players, onPick, testid = 'fillin-search' }) {
  const [query, setQuery] = useState('')
  const matches = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return []
    return players.filter(x => (x.display_name || x.name || '').toLowerCase().includes(q)).slice(0, 8)
  }, [query, players])
  return (
    <div className="relative mb-3 max-w-[360px]">
      <TextInput value={query} onChange={e => setQuery(e.target.value)} placeholder="Search your players"
                 aria-label="Search your players" className="w-full" data-testid={testid} />
      {matches.length > 0 && (
        <ul className="absolute z-10 top-full left-0 right-0 mt-1 rounded-lg border border-pb-hairline bg-pb-surface max-h-48 overflow-y-auto">
          {matches.map(x => (
            <li key={x.id}>
              <button type="button" onClick={() => { onPick(x); setQuery('') }} data-testid="fillin-pick"
                      className="block w-full text-left px-3 py-2 hover:bg-pb-surface2">{x.display_name || x.name}</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

// Link a hidden player (named ******** on the card) to one of the club's players. Cricket
// Australia hides who they are, so the club picks the person; the spot they batted in tells them apart.
function LinkHidden({ p, players, busy, onLink, onCancel }) {
  const [linkTo, setLinkTo] = useState(null)
  return (
    <div className="mt-2 rounded-lg border border-pb-hairline bg-pb-surface2 p-3 text-[13px]" data-testid="hidden-form">
      <p className="text-pb-dim mb-2">
        Cricket Australia hides this player's name. If you know who batted at {p.bat_order}, pick them and this game counts for them.
        {!p.only_hidden && ' Your side had more than one hidden player, so only their batting is added: the card doesn\'t say whose the hidden bowling and catches were.'}
      </p>
      {linkTo ? (
        <div className="flex flex-wrap items-center gap-2 mb-3" data-testid="hidden-picked">
          <span className="text-pb-text">{linkTo.display_name || linkTo.name}</span>
          <Button size="sm" variant="quiet" onClick={() => setLinkTo(null)}>Clear</Button>
        </div>
      ) : <PlayerSearch players={players} onPick={setLinkTo} testid="hidden-search" />}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="primary" disabled={busy || !linkTo} onClick={() => onLink(p, linkTo)} data-testid="hidden-save">
          {busy ? 'Linking…' : linkTo ? `Link to ${linkTo.display_name || linkTo.name}` : 'Link'}
        </Button>
        <Button size="sm" variant="quiet" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  )
}

// One fill-in's Add form: as a new player under the name on the card (editable), or linked to a
// player the club already holds.
function AddFillIn({ p, players, busy, onAdd, onCancel }) {
  const [name, setName] = useState(p.name || '')
  const [linkTo, setLinkTo] = useState(null)

  return (
    <div className="mt-2 rounded-lg border border-pb-hairline bg-pb-surface2 p-3 text-[13px]" data-testid="fillin-form">
      <label className="block text-pb-dim mb-1" htmlFor={`fi-name-${p.participant_id}`}>Name for the new player</label>
      <TextInput id={`fi-name-${p.participant_id}`} value={name} onChange={e => setName(e.target.value)}
                 disabled={!!linkTo} className="w-full max-w-[360px] mb-3" data-testid="fillin-name" />
      <p className="text-pb-dim mb-1">Or, if they are already one of your players under another record:</p>
      {linkTo ? (
        <div className="flex flex-wrap items-center gap-2 mb-3" data-testid="fillin-linked">
          <span className="text-pb-text">Add to {linkTo.display_name || linkTo.name}</span>
          <Button size="sm" variant="quiet" onClick={() => setLinkTo(null)}>Clear</Button>
        </div>
      ) : <PlayerSearch players={players} onPick={setLinkTo} />}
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

function PersonRow({ p, players, busy, open, setOpen, onAdd, onLink, onRemove }) {
  const st = STATUS[p.status] || STATUS.stored
  return (
    <li className="pb-hairline-b last:border-b-0 px-3 py-2.5" data-testid="fillin-row" data-status={p.status}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="text-pb-text min-w-0 break-words">
          {p.status === 'linked' ? (
            <>******** <span className="text-pb-dim">(batted {p.bat_order}) is </span>
              <Link to={`/players/${p.player_id}`} target="_blank" rel="noopener" className="hover:underline">{p.player_name}</Link></>
          ) : p.player_id ? <Link to={`/players/${p.player_id}`} target="_blank" rel="noopener" className="hover:underline">{p.player_name || p.name}</Link>
            : p.slot ? <>******** <span className="text-pb-dim">(batted {p.bat_order})</span></> : p.name}
        </span>
        <Badge toneKey={st.tone}>{st.label}</Badge>
        <span className="font-mono text-[12px] text-pb-dim min-w-0 break-words" data-testid="fillin-figures">{figuresLine(p)}</span>
        <span className="ml-auto">
          {p.status === 'fill_in' && !open && (
            <Button size="sm" variant="soft" onClick={() => setOpen(p.participant_id)} data-testid="fillin-add">Add their stats</Button>
          )}
          {p.status === 'hidden' && p.slot && !open && (
            <Button size="sm" variant="soft" onClick={() => setOpen(p.participant_id)} data-testid="hidden-link">Link to a player</Button>
          )}
          {p.status === 'linked' && (
            <Button size="sm" variant="quiet" disabled={busy} onClick={() => onRemove(p.link_id, p.player_name)} data-testid="hidden-remove">
              {busy ? 'Removing…' : 'Remove'}
            </Button>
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
      {p.status === 'hidden' && open && (
        <LinkHidden p={p} players={players} busy={busy} onLink={onLink} onCancel={() => setOpen(null)} />
      )}
    </li>
  )
}

function FoundGame({ g, players, reload, onLinksChanged }) {
  const toast = useToast()
  const [open, setOpen] = useState(null)
  const [busy, setBusy] = useState(null)
  const [clash, setClash] = useState(null)

  async function link(p, who, confirm = false) {
    setBusy(p.participant_id)
    try {
      const r = await api.linkHiddenFillIn({ game_id: g.game_id, slot: p.slot, player_id: who.id, confirm_same_day_clash: confirm })
      toast.success(`This game now counts for ${r.player_name}`)
      setOpen(null); setClash(null); reload(); onLinksChanged()
    } catch (e) {
      if (e.detail?.code === 'same_day_clash') setClash({ p, who, message: e.message })
      else toast.error(e.message)
    } finally { setBusy(null) }
  }
  async function remove(linkId, name) {
    if (!window.confirm(`Take this game off ${name}? The figures the link added are removed.`)) return
    setBusy(`link-${linkId}`)
    try { await api.removeHiddenFillInLink(linkId); toast.success('Link removed'); reload(); onLinksChanged() }
    catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }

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
              <Button size="sm" variant="primary" disabled={!!busy} data-testid="fillin-clash-confirm"
                      onClick={() => clash.who ? link(clash.p, clash.who, true) : add(clash.p, clash.extra, true)}>
                {clash.who ? 'Link anyway' : 'Add anyway'}
              </Button>
              <Button size="sm" variant="quiet" onClick={() => setClash(null)}>Cancel</Button>
            </span>
          </Note>
        </div>
      )}
      <ul className="rounded-lg border border-pb-hairline" data-testid="fillin-list">
        {g.players.map(p => (
          <PersonRow key={p.participant_id + p.team} p={p} players={players}
                     busy={busy === p.participant_id || (p.link_id && busy === `link-${p.link_id}`)}
                     open={open === p.participant_id} setOpen={setOpen} onAdd={add} onLink={link} onRemove={remove} />
        ))}
      </ul>
    </>
  )
}

// Every hidden player the club has linked, so a link can be taken off later (say the player
// registers) without finding the match link again.
function HiddenLinks({ links, onRemoved }) {
  const toast = useToast()
  const [busy, setBusy] = useState(null)
  if (!links?.length) return null
  async function remove(l) {
    if (!window.confirm(`Take ${l.home_team || '?'} v ${l.away_team || '?'} off ${l.player_name}? The figures the link added are removed.`)) return
    setBusy(l.id)
    try { await api.removeHiddenFillInLink(l.id); toast.success('Link removed'); onRemoved() }
    catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }
  return (
    <section className="mt-6" data-testid="hidden-links">
      <h2 className="text-[14px] text-pb-text mb-1">Hidden players you've linked</h2>
      <p className="text-[12.5px] text-pb-dim mb-2 max-w-[760px]">
        Each one counts a game the scorecard shows as ******** for the player you picked. Remove takes the figures off
        them again. If the scorecard later names the player, the sync counts the game for them itself and the link
        adds nothing more.
      </p>
      <ul className="rounded-lg border border-pb-hairline">
        {links.map(l => (
          <li key={l.id} className="pb-hairline-b last:border-b-0 px-3 py-2.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]" data-testid="hidden-link-row">
            <span className="font-mono text-pb-dim">{l.played_at || '—'}</span>
            <span className="text-pb-dim">{l.grade}</span>
            <span className="text-pb-text min-w-0 break-words">{l.home_team || '?'} v {l.away_team || '?'}</span>
            <span className="text-pb-dim">batted {l.bat_order}:</span>
            <Link to={`/players/${l.player_id}`} target="_blank" rel="noopener" className="text-pb-text hover:underline">{l.player_name}</Link>
            <span className="ml-auto flex gap-2">
              <Link to={`/games/${l.game_id}`} target="_blank" rel="noopener" className="text-[12.5px] text-pb-faint hover:text-pb-accent-ink underline">View game</Link>
              <Button size="sm" variant="quiet" disabled={busy === l.id} onClick={() => remove(l)} data-testid="hidden-link-remove">
                {busy === l.id ? 'Removing…' : 'Remove'}
              </Button>
            </span>
          </li>
        ))}
      </ul>
    </section>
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
  const [links, setLinks] = useState([])
  const loadLinks = useCallback(() => { api.hiddenFillInLinks().then(d => setLinks(d.links || [])).catch(() => {}) }, [])
  useEffect(() => { loadLinks() }, [loadLinks])

  return (
    <BetterStatsLayout title="Fill-in Players" caption="Add a fill-in's figures from one game">
      <p className="max-w-[760px] text-[13.5px] text-pb-dim mb-3">
        A fill-in shows on the match page, but their runs, wickets and catches don't count in your stats until
        they are one of your players. Paste the match link, then press Add their stats beside them. You can add
        them as a new player or, if they already play for you under another record, add the game to that player.
        A player the scorecard hides as ******** can be linked to the player you know it was. The figures come from
        the Cricket Australia scorecard, so a resync or Full Rebuild keeps them.
      </p>
      <MatchLinkFinder purpose="fillin" lookup={lookup}
                       label="Paste a match link from play.cricket.com.au, PlayHQ or your BetterCricket site.">
        {(g, reload) => <FoundGame g={g} players={players} reload={reload} onLinksChanged={loadLinks} />}
      </MatchLinkFinder>
      <HiddenLinks links={links} onRemoved={loadLinks} />
    </BetterStatsLayout>
  )
}
