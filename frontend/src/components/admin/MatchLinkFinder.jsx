import { useState, useCallback } from 'react'
import { api } from '../../lib/api'
import { Button, Note, TextInput } from './ui'

// "Paste a match link" box for the Captains and Venues screens. A play.cricket.com.au or
// BetterCricket link finds that game straight away. A PlayHQ link carries a different match id, so
// it lists the club's games in that grade and season to pick from. `children(game, reload)` draws
// the found game, so each screen edits it with its own cell. `lookup(link)` replaces the shared
// match lookup for a screen with its own (Fill-in Players reads the live team sheet).
export default function MatchLinkFinder({ purpose, children, lookup, label }) {
  const [link, setLink] = useState('')
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState(null)

  const look = useCallback(async (value) => {
    const v = (value || '').trim()
    if (!v) return
    setBusy(true)
    try { setRes(await (lookup ? lookup(v) : api.matchLookup(v, purpose))) }
    catch (e) { setRes({ kind: 'unknown', message: e.message }) }
    finally { setBusy(false) }
  }, [purpose, lookup])
  const reload = useCallback(() => { if (res?.kind === 'game') look(res.game.game_id) }, [res, look])

  return (
    <div className="mb-5 rounded-xl border border-pb-hairline bg-pb-surface p-3" data-testid="match-finder">
      <label htmlFor={`match-link-${purpose}`} className="block text-[13px] text-pb-dim mb-2">
        {label || 'Paste a match link from play.cricket.com.au, PlayHQ or your BetterCricket site to fix that one game.'}
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <TextInput id={`match-link-${purpose}`} value={link} onChange={e => setLink(e.target.value)}
                   onKeyDown={e => { if (e.key === 'Enter') look(link) }}
                   placeholder="https://play.cricket.com.au/match/…" className="min-w-0 flex-1 sm:max-w-[520px]"
                   data-testid="match-link" />
        <Button size="sm" variant="primary" disabled={busy || !link.trim()} onClick={() => look(link)} data-testid="match-find">
          {busy ? 'Finding…' : 'Find'}
        </Button>
        {res && <Button size="sm" variant="quiet" onClick={() => { setRes(null); setLink('') }}>Close</Button>}
      </div>
      {res?.kind === 'unknown' && <div className="mt-3"><Note toneKey="warn">{res.message}</Note></div>}
      {res?.kind === 'choose' && (
        <div className="mt-3" data-testid="match-choices">
          <p className="text-[12.5px] text-pb-dim mb-2">{res.message}</p>
          <ul className="max-h-[320px] overflow-y-auto rounded-lg border border-pb-hairline">
            {res.matches.map(m => (
              <li key={m.game_id} className="pb-hairline-b last:border-b-0">
                <button type="button" onClick={() => look(m.game_id)} data-testid="match-choice"
                        className="w-full text-left px-3 py-2 text-[13px] hover:bg-pb-surface2 flex flex-wrap gap-x-3 gap-y-0.5">
                  <span className="font-mono text-pb-dim">{m.played_at || '—'}</span>
                  <span className="text-pb-dim">{m.grade}</span>
                  <span className="text-pb-text min-w-0 break-words">{m.home_team || '?'} v {m.away_team || '?'}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {res?.kind === 'game' && <div className="mt-3" data-testid="match-found">{children(res.game, reload)}</div>}
    </div>
  )
}
