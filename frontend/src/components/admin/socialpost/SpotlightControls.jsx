import { Link } from 'react-router-dom'
import { acrossClubs, profilesParam } from '../../../lib/associationPlayer'

// The Player Spotlight post type's Data step (BetterAssociation). The player is
// picked on the Player Spotlight page and arrives here in the address (?p=,
// one or more profiles: several are a temporary merge, never saved). Here the
// person chooses career or one season, and may retype the heading.
//
// `sp` is the editor's spotlight state: { profiles, scope, year, title, data, status }.
export default function SpotlightControls({ sp, onPatch }) {
  const d = sp.data
  const years = d?.years || []
  const back = sp.profiles.length
    ? `/admin/association/players?${new URLSearchParams({ club: sp.profiles[0].split(':')[0], p: profilesParam(sp.profiles), ...(sp.scope === 'season' ? { view: 'season', year: sp.year } : {}) }).toString()}`
    : '/admin/association/players'
  if (!sp.profiles.length) {
    return (
      <div data-testid="spotlight-controls">
        <p className="text-xs text-pb-dim">Pick a club and a player in <Link to="/admin/association/players" className="underline text-pb-text">Player Spotlight</Link>, then press a Make a post button there. The player comes through here with their figures.</p>
      </div>
    )
  }
  return (
    <div className="flex flex-col gap-3" data-testid="spotlight-controls">
      <div className="min-w-0">
        <div className="text-sm text-pb-text truncate" data-testid="spotlight-name">{d?.name || (sp.status === 'loading' ? 'Reading…' : 'Player')}</div>
        {d && (
          <div className="font-mono text-[10px] text-pb-faint">
            {(d.profiles || []).map(p => p.club).filter((c, i, a) => a.indexOf(c) === i).join(' / ')}
            {d.merged ? ` · ${d.profiles.length} PROFILES MERGED FOR THIS POST${acrossClubs(d) ? ' (ASSOCIATION RECORD)' : ''}` : ''}
          </div>
        )}
        {sp.status && sp.status !== 'loading' && sp.status !== 'ok' && <p className="text-[11px] text-red-500 mt-1" role="alert">{sp.status}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded border pb-hairline overflow-hidden" role="group" aria-label="Figures on the post">
          {[['career', 'Career'], ['season', 'Season']].map(([k, label]) => (
            <button key={k} type="button" aria-pressed={sp.scope === k}
              onClick={() => onPatch({ scope: k, ...(k === 'season' && !sp.year && years[0] ? { year: years[0] } : null) })}
              className={`px-3 py-1 text-xs ${sp.scope === k ? 'bg-pb-surface2 text-pb-accent' : 'text-pb-faint'}`}>{label}</button>
          ))}
        </div>
        {sp.scope === 'season' && (
          <select className="bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-xs text-pb-text" value={sp.year || ''}
            onChange={(e) => onPatch({ year: e.target.value })} aria-label="Season">
            {!years.length && <option value="">No seasons</option>}
            {years.map(y => <option key={y} value={y}>{y.replace('-', '/')}</option>)}
          </select>
        )}
      </div>
      {d?.career?.status === 'pending' && sp.scope === 'career' && (
        <p className="text-[11px] text-pb-dim">The full career record is still being read from play.cricket.com.au. It fills in on its own shortly.</p>
      )}
      {d?.merged && (
        <p className="text-[11px] text-pb-faint">The profiles are added together for this post only. No club's records change.</p>
      )}
      <label className="block">
        <span className="font-mono text-[10px] tracking-wide2 text-pb-faint block mb-1">HEADING (OPTIONAL)</span>
        <input className="w-full min-w-0 bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text" value={sp.title || ''}
          onChange={(e) => onPatch({ title: e.target.value })} placeholder="Leave blank for the layout's own" />
      </label>
      <Link to={back} className="font-mono text-[10px] text-pb-faint hover:text-pb-text">← CHANGE PLAYER</Link>
    </div>
  )
}
