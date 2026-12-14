import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import { useAuth } from '../contexts/AuthContext'
import { CAP } from '../lib/capabilities'

// A club admin ticks a hat-trick against one of the club's bowlers in this match. A scorecard cannot show a
// hat-trick (it needs the order of the balls), so it is recorded here, as the player's Hat Trick honour
// linked to this match (services/match_honours.py). Only bowlers who took three wickets in an innings are
// listed. Hidden for anyone who cannot manage awards or manual entries, and for a match not the club's.
export default function HatTrickPanel({ gameId, onChanged }) {
  const { user, hasCapability } = useAuth()
  const allowed = !!user?.club_id && (hasCapability(CAP.MANAGE_AWARDS) || hasCapability(CAP.MANAGE_MANUAL_ENTRIES))
  const [state, setState] = useState(null)
  const [busy, setBusy] = useState(null)
  const [err, setErr] = useState(null)

  useEffect(() => {
    if (!allowed) return undefined
    let live = true
    api.getHatTricks(gameId)
      .then(s => { if (live) setState(s) })
      .catch(() => { if (live) setState(null) })
    return () => { live = false }
  }, [allowed, gameId])

  if (!allowed || !state || !state.bowlers?.length) return null

  async function toggle(b, on) {
    const mark = v => setState(s => ({ ...s, bowlers: s.bowlers.map(x => (x.player_id === b.player_id ? { ...x, hat_trick: v } : x)) }))
    setBusy(b.player_id); setErr(null)
    mark(on)   // the box shows the tick at once; the server's answer replaces it, or a refusal puts it back
    try {
      const s = await api.setHatTrick(gameId, b.player_id, on)
      setState(s)
      onChanged?.()
    } catch (e) {
      mark(!on)
      setErr(e.message || 'That did not save.')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div data-testid="hat-trick-panel" className="pb-card p-5 mt-4">
      <p className="font-mono text-[10px] tracking-wide3 text-pb-faint mb-1">HAT-TRICKS</p>
      <p className="text-[11px] text-pb-faint mb-3">
        Tick a bowler who took a hat-trick in this match. It is added to their honours as a Hat Trick.
      </p>
      <div className="flex flex-col gap-2">
        {state.bowlers.map(b => (
          <label key={b.player_id} className="flex items-center gap-2 text-[13px] text-pb-dim">
            <input type="checkbox" checked={!!b.hat_trick} disabled={busy === b.player_id}
              data-testid={`hat-trick-${b.player_id}`}
              onChange={e => toggle(b, e.target.checked)} />
            <span className="text-pb-text">{b.name}</span>
            <span className="font-mono text-[11px] text-pb-faint">best {b.best} wickets in an innings</span>
          </label>
        ))}
      </div>
      {err && <p className="text-[11px] text-pb-red mt-2">{err}</p>}
    </div>
  )
}
