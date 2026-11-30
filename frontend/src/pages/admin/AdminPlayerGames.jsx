import { useState, useEffect, useMemo } from 'react'
import { useNavigate, useParams, useSearchParams, Link } from 'react-router-dom'
import { api } from '../../lib/api'
import { PbSpinner } from '../../lib/presskit'
import BetterStatsLayout from '../../components/admin/BetterStatsLayout'
import { Button, Badge, Note, SectionHeading } from '../../components/admin/ui'

const TH = 'px-3 py-2 text-left font-mono text-[10px] uppercase tracking-[0.12em] text-pb-faint whitespace-nowrap'
const fmtDate = d => {
  if (!d) return ''
  const [y, m, day] = String(d).slice(0, 10).split('-')
  return `${day}/${m}/${y}`
}

// Pick a player by typing part of the name. The list is the club's own (the admin players list).
function PlayerSearch({ players, onPick }) {
  const [q, setQ] = useState('')
  const matches = useMemo(() => {
    const t = q.trim().toLowerCase()
    return t.length < 2 ? [] : players.filter(p => (p.display_name || p.name || '').toLowerCase().includes(t)).slice(0, 10)
  }, [players, q])
  return (
    <div className="mb-5 max-w-[520px]">
      <label className="block font-mono text-[10px] uppercase tracking-[0.12em] text-pb-faint mb-1" htmlFor="pg-player">Player</label>
      <input
        id="pg-player" type="search" value={q} onChange={e => setQ(e.target.value)} autoComplete="off"
        placeholder="Type part of a name, for example Roberts"
        className="w-full rounded-lg border border-pb-hairline2 bg-pb-surface px-3 py-2 text-[14px] text-pb-text"
        data-testid="player-search"
      />
      {matches.length > 0 && (
        <ul className="mt-1 rounded-lg border border-pb-hairline bg-pb-surface" data-testid="player-matches">
          {matches.map(p => (
            <li key={p.id}>
              <button type="button" onClick={() => onPick(p.id)} data-testid="player-match"
                className="block w-full px-3 py-2 text-left text-[13.5px] text-pb-text hover:bg-pb-surface2">
                {p.display_name || p.name}
              </button>
            </li>
          ))}
        </ul>
      )}
      {q.trim().length >= 2 && matches.length === 0 && (
        <p className="mt-1 text-[12.5px] text-pb-dim">No player at the club matches that.</p>
      )}
    </div>
  )
}

// One line per season: the games listed, how many of them count, and what the profile reads.
function SeasonLines({ seasons, active, onPick }) {
  return (
    <section className="mb-6" data-testid="season-lines">
      <SectionHeading>Seasons</SectionHeading>
      <p className="mt-1 mb-3 text-[12.5px] text-pb-dim max-w-[760px]">
        "Count" is the games in the list below that count toward his Matches. "Profile" is what his profile reads for the season.
        They can differ when Cricket Australia's season total credits games we hold no scorecard for.
      </p>
      <div className="overflow-x-auto rounded-xl border border-pb-hairline bg-pb-surface">
        <table className="w-full min-w-[420px] text-[13px]">
          <thead>
            <tr className="border-b border-pb-hairline">
              <th className={TH}>Season</th><th className={`${TH} text-right`}>Listed</th>
              <th className={`${TH} text-right`}>Count</th><th className={`${TH} text-right`}>Profile</th><th className={TH} />
            </tr>
          </thead>
          <tbody>
            {seasons.map(s => (
              <tr key={s.season} className="border-b border-pb-hairline last:border-0" data-testid="season-line"
                data-differs={s.differs ? 'true' : undefined}>
                <td className="px-3 py-2">
                  <button type="button" onClick={() => onPick(active === s.season ? '' : s.season)}
                    className={`underline-offset-2 hover:underline ${active === s.season ? 'font-semibold text-pb-accent-ink' : 'text-pb-text'}`}>
                    {s.season}
                  </button>
                </td>
                <td className="px-3 py-2 text-right font-mono">{s.listed}</td>
                <td className="px-3 py-2 text-right font-mono">{s.counted}</td>
                <td className="px-3 py-2 text-right font-mono">{s.profile ?? '–'}</td>
                <td className="px-3 py-2">
                  {s.differs && <Badge toneKey="warn">Profile {s.profile > s.counted ? 'is higher by' : 'is lower by'} {Math.abs(s.profile - s.counted)}</Badge>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function GamesTable({ games, showSeason }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-pb-hairline bg-pb-surface" data-testid="games-table">
      <table className="w-full min-w-[860px] text-[13px]">
        <thead>
          <tr className="border-b border-pb-hairline">
            <th className={TH}>Date</th>
            {showSeason && <th className={TH}>Season</th>}
            <th className={TH}>Grade</th><th className={TH}>Opposition</th><th className={TH}>Result</th>
            <th className={TH}>Batting</th><th className={TH}>Bowling</th><th className={TH}>Fielding</th>
            <th className={TH}>Counts</th>
          </tr>
        </thead>
        <tbody>
          {games.map(g => (
            <tr key={`${g.game_id}`} className={`border-b border-pb-hairline last:border-0 align-top ${g.counts ? '' : 'bg-pb-surface2/40'}`}
              data-testid="game-row" data-counts={g.counts ? 'yes' : 'no'}>
              <td className="px-3 py-2 font-mono whitespace-nowrap">{fmtDate(g.date)}</td>
              {showSeason && <td className="px-3 py-2 whitespace-nowrap">{g.season}</td>}
              <td className="px-3 py-2">{g.grade}</td>
              <td className="px-3 py-2">
                {g.opposition}
                <div className="text-[11px] text-pb-faint">{g.source_label}</div>
              </td>
              <td className="px-3 py-2">{g.result || ''}</td>
              <td className="px-3 py-2">{g.batting.map((b, i) => <div key={i}>{b.text}</div>)}</td>
              <td className="px-3 py-2 font-mono">{g.bowling.map((w, i) => <div key={i}>{w.text}</div>)}</td>
              <td className="px-3 py-2">{g.fielding_text}</td>
              <td className="px-3 py-2 min-w-[210px]">
                <Badge toneKey={g.counts ? 'ok' : 'block'}><span data-testid="counts-badge">{g.counts ? 'Counts' : 'Does not count'}</span></Badge>
                <div className="mt-1 text-[11.5px] leading-snug text-pb-dim" data-testid="why">{g.why}</div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function AdminPlayerGames() {
  const { playerId } = useParams()
  const navigate = useNavigate()
  const [search, setSearch] = useSearchParams()
  const season = search.get('season') || ''
  const [players, setPlayers] = useState([])
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => { api.adminListPlayers().then(p => setPlayers((p || []).filter(x => x.is_player !== false))).catch(() => {}) }, [])
  useEffect(() => {
    if (!playerId) { setData(null); return }
    let live = true
    setLoading(true); setError(null)
    api.playerGames(playerId, season)
      .then(d => { if (live) setData(d) })
      .catch(e => { if (live) { setData(null); setError(e.message) } })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [playerId, season])

  const pickSeason = s => setSearch(s ? { season: s } : {})
  const counted = data ? data.games.filter(g => g.counts).length : 0
  const header = { title: 'Player games', caption: data ? data.player.name : 'Reconcile a player against your records' }

  return (
    <BetterStatsLayout
      {...header}
      actions={playerId && data
        ? <Button as="a" href={api.playerGamesExportUrl(playerId, season)} data-testid="export-link">Download the spreadsheet</Button>
        : <Button as={Link} to="/admin/card-review">Card review</Button>}
    >
      <p className="mb-5 max-w-[760px] text-[13.5px] text-pb-dim">
        Every game a player is credited with or named in, with what he did and whether it counts toward his Matches. Use it to
        reconcile against a scorebook: pick a season, and a game that does not count shows why. Nothing here changes any figure.
      </p>
      <PlayerSearch players={players} onPick={id => navigate(`/admin/player-games/${id}`)} />
      {loading && <PbSpinner message="Reading his games…" />}
      {error && <Note toneKey="block">{error}</Note>}
      {data && !loading && (
        <>
          <SeasonLines seasons={data.seasons} active={season} onPick={pickSeason} />
          <div className="mb-2 flex flex-wrap items-center gap-3">
            <SectionHeading>{season ? season : 'All seasons'}</SectionHeading>
            <span className="font-mono text-[11px] text-pb-dim" data-testid="game-totals">
              {data.games.length} listed, {counted} count{data.games.length - counted > 0 ? `, ${data.games.length - counted} do not` : ''}
            </span>
            {season && <Button size="sm" onClick={() => pickSeason('')}>Show every season</Button>}
          </div>
          {data.games.length === 0
            ? <Note toneKey="calm">No games for this player{season ? ' in that season' : ''}.</Note>
            : <GamesTable games={data.games} showSeason={!season} />}
        </>
      )}
    </BetterStatsLayout>
  )
}
