import { useState, useEffect, useCallback } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../lib/api'
import { useAuth } from '../../contexts/AuthContext'
import { CAP } from '../../lib/capabilities'

// Manual Entries' Fill-in Players tab: every game where the club added a fill-in's figures from the
// Cricket Australia scorecard (Fill-in Players screen, or Claim on the match page), and every hidden
// ******** player it linked. A record, not an editor: adding happens on the Fill-in Players screen.
// Remove is offered for a live hidden link, with Show name / Hide name for whether the match page
// shows the player's own name in place of ******** (never for a person who asked to be hidden); a
// fill-in added to an existing player is an ordinary merge, undone on Merge Players.

const HOW = {
  new: 'Added as a new player',
  attached: 'Missing figures added',
  linked: 'Added to an existing player',
  hidden: 'Hidden player linked',
}

function countsLine(a) {
  const parts = []
  if (a?.batting) parts.push(`${a.batting} batting`)
  if (a?.bowling) parts.push(`${a.bowling} bowling`)
  if (a?.fielding) parts.push(`${a.fielding} fielding`)
  return parts.length ? parts.join(', ') : 'Appearance only'
}

const fmtDate = iso => (iso ? iso.slice(0, 10) : '—')

export default function FillInRecords() {
  const { hasCapability } = useAuth()
  const canRemove = hasCapability(CAP.MANAGE_PLAYERS)
  const [rows, setRows] = useState(null)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(null)

  const load = useCallback(() => {
    api.fillInRecords().then(d => { setRows(d.records || []); setErr(null) }).catch(e => setErr(e.message))
  }, [])
  useEffect(() => { load() }, [load])

  async function remove(r) {
    if (!window.confirm(`Take ${r.home_team || '?'} v ${r.away_team || '?'} off ${r.player_name}? The figures the link added are removed.`)) return
    setBusy(r.id)
    try { await api.removeHiddenFillInLink(r.id); load() } catch (e) { setErr(e.message) } finally { setBusy(null) }
  }

  async function toggleName(r) {
    setBusy(r.id)
    try { await api.setHiddenFillInShowName(r.id, !r.show_name); load() } catch (e) { setErr(e.message) } finally { setBusy(null) }
  }

  return (
    <div className="bg-pb-surface border pb-hairline rounded-lg p-4" data-testid="fillin-records">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
        <h3 className="text-base font-semibold text-pb-text">Fill-in players added from scorecards</h3>
        <Link to="/admin/fill-ins" className="inline-flex items-center px-3 py-1.5 border pb-hairline text-pb-text text-xs rounded hover:bg-pb-surface2">
          Add a fill-in's figures
        </Link>
      </div>
      <p className="text-xs text-pb-faint mb-3 max-w-[760px]">
        Games where a fill-in's runs, wickets and catches were added to your stats from the Cricket Australia scorecard,
        and hidden ******** players linked to the player they were. A resync or Full Rebuild keeps them. Remove takes a
        hidden link's figures off again; a fill-in added to an existing player is undone on Merge Players. Show name
        puts a linked player's name on the scorecard in place of ********. A player who asked for their name to be
        hidden always stays hidden.
      </p>
      {err && <p className="text-sm text-red-400 mb-2">{err}</p>}
      {rows === null && !err && <p className="text-sm text-pb-faint">Loading…</p>}
      {rows?.length === 0 && <p className="text-sm text-pb-faint" data-testid="fillin-records-empty">No fill-in figures have been added yet.</p>}
      {rows?.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead>
              <tr className="text-left font-mono text-[10px] uppercase tracking-[0.1em] text-pb-faint">
                <th className="py-2 pr-3 font-medium">Date</th>
                <th className="py-2 pr-3 font-medium">Game</th>
                <th className="py-2 pr-3 font-medium">On the card</th>
                <th className="py-2 pr-3 font-medium">Counted for</th>
                <th className="py-2 pr-3 font-medium">How</th>
                <th className="py-2 pr-3 font-medium">Added</th>
                <th className="py-2 font-medium" />
              </tr>
            </thead>
            <tbody>
              {rows.map(r => (
                <tr key={`${r.source}-${r.id}`} className={`pb-hairline-t align-top ${r.removed_at ? 'opacity-60' : ''}`}
                    data-testid="fillin-record" data-kind={r.kind} data-removed={r.removed_at ? 'yes' : 'no'}>
                  <td className="py-2 pr-3 font-mono text-pb-dim whitespace-nowrap">{fmtDate(r.played_at)}</td>
                  <td className="py-2 pr-3 min-w-0 break-words">
                    <span className="text-pb-text">{r.home_team || '?'} v {r.away_team || '?'}</span>
                    {r.grade && <span className="block text-[12px] text-pb-faint">{r.grade}</span>}
                  </td>
                  <td className="py-2 pr-3 text-pb-dim whitespace-nowrap">
                    {r.sheet_name}{r.kind === 'hidden' && r.bat_order != null ? (r.innings_number === 0 ? " (didn't bat)" : ` (batted ${r.bat_order})`) : ''}
                  </td>
                  <td className="py-2 pr-3 min-w-0 break-words">
                    {r.player_id
                      ? <Link to={`/players/${r.player_id}`} target="_blank" rel="noopener" className="text-pb-text hover:underline">{r.player_name}</Link>
                      : <span className="text-pb-faint">{r.player_name || 'Player removed'}</span>}
                  </td>
                  <td className="py-2 pr-3 text-pb-dim">
                    {HOW[r.kind] || r.kind}
                    <span className="block text-[12px] text-pb-faint">{countsLine(r.added)}</span>
                    {r.kind === 'hidden' && !r.removed_at && (
                      <span className="block text-[12px] text-pb-faint" data-testid="fillin-record-name-state">
                        {r.privacy_hidden
                          ? 'Asked to be hidden: scorecard shows ********'
                          : r.show_name ? 'Name shown on the scorecard' : 'Scorecard shows ********'}
                      </span>
                    )}
                  </td>
                  <td className="py-2 pr-3 text-[12px] text-pb-faint whitespace-nowrap">
                    {fmtDate(r.created_at)}{r.by ? ` by ${r.by}` : ''}
                    {r.removed_at && <span className="block text-pb-dim" data-testid="fillin-record-removed">Removed {fmtDate(r.removed_at)}</span>}
                  </td>
                  <td className="py-2 text-right whitespace-nowrap">
                    <Link to={`/games/${r.game_id}`} target="_blank" rel="noopener" className="text-[12px] text-pb-faint hover:text-pb-accent-ink underline mr-3">View game</Link>
                    {r.kind === 'hidden' && !r.removed_at && canRemove && !r.privacy_hidden && (
                      <button type="button" disabled={busy === r.id} onClick={() => toggleName(r)} data-testid="fillin-record-show-name"
                              aria-pressed={!!r.show_name}
                              className="inline-flex items-center px-3 py-1.5 mr-2 border pb-hairline text-pb-text text-xs rounded hover:bg-pb-surface2 disabled:opacity-40">
                        {r.show_name ? 'Hide name' : 'Show name'}
                      </button>
                    )}
                    {r.kind === 'hidden' && !r.removed_at && canRemove && (
                      <button type="button" disabled={busy === r.id} onClick={() => remove(r)} data-testid="fillin-record-remove"
                              className="inline-flex items-center px-3 py-1.5 border border-red-400/40 text-red-300 text-xs rounded hover:bg-red-500/10 disabled:opacity-40">
                        {busy === r.id ? 'Removing…' : 'Remove'}
                      </button>
                    )}
                    {r.kind === 'linked' && (
                      <Link to="/admin/merge" className="text-[12px] text-pb-faint hover:text-pb-accent-ink underline">Merge Players</Link>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
