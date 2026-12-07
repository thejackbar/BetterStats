import { useEffect, useState } from 'react'
import { api } from '../../lib/api'

// On the match page, for a club admin: hidden (********) players on this card that the club linked to
// one of its players on Fill-in Players. Each has a switch to show that player's own name on this
// scorecard in place of ********. Off by default. A person who asked for their name to be hidden is
// never named, and the switch says so. Backed by /admin/fill-ins/game-links and
// /admin/fill-ins/links/{id}/show-name (services/fill_in_stats.py).

const BTN = 'shrink-0 px-3 py-1.5 rounded border pb-hairline font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text hover:bg-pb-surface2 disabled:opacity-40'

function ordinal(n) {
  const s = ['th', 'st', 'nd', 'rd']
  const v = n % 100
  return n + (s[(v - 20) % 10] || s[v] || s[0])
}

export default function HiddenFillInNames({ gameId, onChanged }) {
  const [links, setLinks] = useState([])
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)

  const load = () => api.hiddenFillInGameLinks(gameId)
    .then(d => setLinks(d.links || []))
    .catch(() => setLinks([]))

  useEffect(() => { load() }, [gameId]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!links.length) return null

  const toggle = async (link) => {
    setBusy(link.id)
    setError(null)
    try {
      await api.setHiddenFillInShowName(link.id, !link.show_name)
      await load()
      onChanged?.()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="pb-card p-5 mb-4" data-testid="hidden-fill-in-names">
      <p className="font-mono text-[10px] tracking-wide3 text-pb-faint mb-1">HIDDEN FILL-INS ON THIS CARD</p>
      <p className="text-xs text-pb-faint mb-3">
        Only club admins see this. Cricket Australia shows these players as ********. You have linked them to one of
        your players, so you can show that player&apos;s name on this scorecard instead. This is separate from a player
        who asked for their name to be hidden: their name always stays hidden.
      </p>
      {error && <p className="text-pb-red text-sm mb-2" role="alert">{error}</p>}
      <ul>
        {links.map(l => (
          <li key={l.id} className="flex flex-wrap items-center gap-3 py-2 border-t pb-hairline" data-testid="hidden-fill-in-row">
            <div className="min-w-0 flex-1">
              <p className="text-sm text-pb-text">
                ******** {l.innings_number === 0 ? 'who didn\u2019t bat' : `batting ${ordinal(l.bat_order)}`}
                {l.privacy_hidden
                  ? <span className="text-pb-faint"> is linked to a player who asked for their name to be hidden</span>
                  : <> is <span className="font-semibold">{l.player_name}</span></>}
              </p>
              <p className="text-xs text-pb-faint" data-testid="hidden-fill-in-state">
                {l.privacy_hidden
                  ? 'Their name can’t be shown on a scorecard.'
                  : l.show_name ? 'Their name shows on this scorecard.' : 'This scorecard shows ********.'}
              </p>
            </div>
            {!l.privacy_hidden && (
              <button type="button" className={BTN} disabled={busy === l.id} onClick={() => toggle(l)}
                aria-pressed={l.show_name} data-testid="hidden-fill-in-toggle">
                {l.show_name ? 'HIDE NAME' : 'SHOW NAME'}
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
