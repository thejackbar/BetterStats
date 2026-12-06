import { useState, useEffect, useCallback, useMemo } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../lib/api'
import { useToast } from '../../contexts/ToastContext'
import { PbSpinner } from '../../lib/presskit'
import BetterStatsLayout from '../../components/admin/BetterStatsLayout'
import MatchLinkFinder from '../../components/admin/MatchLinkFinder'
import { Button, Badge, Note, Select, Checkbox } from '../../components/admin/ui'

const uniq = xs => [...new Set(xs.filter(Boolean))]

// The captain cell. No captain: "Add" opens a picker of the club's players on that game's card,
// with the BetterSelect team sheet's captain first when there is one. A captain the card names can
// be changed when it is wrong (a correction, which wins over the card). A typed captain can be
// changed or cleared; clearing a correction puts the card's captain back.
function CaptainCell({ g, onSave, onClear, busy }) {
  const [open, setOpen] = useState(false)
  const [pick, setPick] = useState('')
  const options = useMemo(() => {
    const s = g.suggested
    const rest = g.players.filter(p => !s || p.id !== s.id)
    return s ? [s, ...rest] : rest
  }, [g])

  if (!open && g.captain) {
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        <span className="text-pb-text">{g.captain.name}</span>
        {g.replaces_card
          ? <Badge toneKey="accent">Corrected</Badge>
          : <Badge toneKey="accent">Typed</Badge>}
        {g.replaces_card && g.card_captain && (
          <span className="text-[12px] text-pb-faint" data-testid="captain-card-was">Scorecard says {g.card_captain}</span>
        )}
        <Button size="sm" variant="quiet" disabled={busy} onClick={() => { setPick(g.captain.id); setOpen(true) }}>Change</Button>
        <Button size="sm" variant="quiet" disabled={busy} onClick={() => onClear(g)} data-testid="captain-clear"
                title={g.replaces_card ? "Go back to the scorecard's captain" : undefined}>
          {g.replaces_card ? 'Undo' : 'Clear'}
        </Button>
      </span>
    )
  }
  if (!open && g.card_captain) {
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        <span className="text-pb-text">{g.card_captain}</span>
        <Badge toneKey="calm">Scorecard</Badge>
        <Button size="sm" variant="soft" disabled={busy} onClick={() => { setPick(''); setOpen(true) }} data-testid="captain-correct"
                title="The scorecard names the wrong captain">
          Change
        </Button>
      </span>
    )
  }
  if (!open) {
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        <Button size="sm" variant="soft" onClick={() => { setPick(g.suggested?.id || ''); setOpen(true) }} data-testid="captain-add">Add</Button>
        {g.suggested && (
          <Button size="sm" variant="quiet" disabled={busy} onClick={() => onSave(g, g.suggested.id)} data-testid="captain-use-sheet"
                  title="The captain on the BetterSelect team sheet for this game">
            Use {g.suggested.name}
          </Button>
        )}
      </span>
    )
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Select value={pick} onChange={e => setPick(e.target.value)} aria-label="Captain" className="min-w-0 max-w-[220px]" data-testid="captain-pick">
        <option value="">Pick the captain</option>
        {options.map(p => (
          <option key={p.id} value={p.id}>
            {p.name}{g.suggested && p.id === g.suggested.id ? ' (team sheet)' : ''}{g.card_captain_id && p.id === g.card_captain_id ? ' (scorecard)' : ''}
          </option>
        ))}
      </Select>
      <Button size="sm" variant="primary" disabled={busy || !pick} onClick={async () => { if (await onSave(g, pick)) setOpen(false) }} data-testid="captain-save">
        {busy ? 'Saving…' : 'Save'}
      </Button>
      <Button size="sm" variant="quiet" onClick={() => setOpen(false)}>Cancel</Button>
    </span>
  )
}

function GameRow({ g, onSave, onClear, busy }) {
  return (
    <tr className="pb-hairline-t align-top" data-testid="captain-row" data-game-id={g.game_id}>
      <td className="py-2.5 pl-4 pr-3 font-mono text-pb-dim whitespace-nowrap">{g.played_at || '—'}</td>
      <td className="py-2.5 pr-3 text-pb-dim min-w-0 break-words">{g.grade}</td>
      <td className="py-2.5 pr-3 text-pb-text min-w-0 break-words">{g.home_team || '?'}</td>
      <td className="py-2.5 pr-3 text-pb-text min-w-0 break-words">{g.away_team || '?'}</td>
      <td className="py-2.5 pr-3 min-w-0"><CaptainCell g={g} onSave={onSave} onClear={onClear} busy={busy === g.game_id} /></td>
      <td className="py-2.5 pr-4 text-right whitespace-nowrap">
        <Link to={`/games/${g.game_id}`} target="_blank" rel="noopener" className="text-[12.5px] text-pb-faint hover:text-pb-accent-ink underline" data-testid="captain-game-link">
          View game
        </Link>
      </td>
    </tr>
  )
}

// The one game a pasted link found, whatever its card says. A card that names the wrong captain can
// be corrected here: the correction wins over the card until it is undone.
function FoundGame({ g, onSave, onClear, busy, reload }) {
  const head = (
    <p className="text-[13px] text-pb-text mb-2" data-testid="found-title">
      {g.played_at || '—'} · {g.grade} · {g.home_team || '?'} v {g.away_team || '?'}
      {' '}<Link to={`/games/${g.game_id}`} target="_blank" rel="noopener" className="text-[12.5px] text-pb-faint hover:text-pb-accent-ink underline">View game</Link>
    </p>
  )
  if (!g.players.length) {
    return <>{head}<Note toneKey="warn">None of your players are on this game's scorecard (usually a washout with no team sheet), so there is nobody to pick.</Note></>
  }
  return (
    <>
      {head}
      <div className="flex flex-wrap items-center gap-2 text-[13px]" data-testid="found-captain">
        <span className="text-pb-dim">Captain:</span>
        <CaptainCell g={g} busy={busy === g.game_id}
                     onSave={async (x, p) => { const ok = await onSave(x, p); if (ok) reload(); return ok }}
                     onClear={async x => { await onClear(x); reload() }} />
      </div>
    </>
  )
}

// Games whose scorecard names no captain for the club. Older cards often have no captain flag, so
// captain records, StatLab's captain filter and BetterIQ's captaincy table leave those games out
// until a captain is picked here.
export default function AdminCaptains() {
  const toast = useToast()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [season, setSeason] = useState('')
  const [grade, setGrade] = useState('')
  const [home, setHome] = useState('')
  const [away, setAway] = useState('')
  const [hideTyped, setHideTyped] = useState(true)
  const [busy, setBusy] = useState(null)

  const load = useCallback(() => {
    api.gamesMissingCaptain().then(d => { setData(d); setError(null) }).catch(e => setError(e.message))
  }, [])
  useEffect(() => { load() }, [load])

  const games = useMemo(() => data?.games || [], [data])
  const seasons = useMemo(() => uniq(games.map(g => g.season)), [games])
  const grades = useMemo(() => uniq(games.map(g => g.grade)).sort(), [games])
  const homes = useMemo(() => uniq(games.map(g => g.home_team)).sort(), [games])
  const aways = useMemo(() => uniq(games.map(g => g.away_team)).sort(), [games])
  const shown = games.filter(g => (!season || g.season === season) && (!grade || g.grade === grade)
    && (!home || g.home_team === home) && (!away || g.away_team === away) && (!hideTyped || !g.captain))

  async function save(g, playerId) {
    setBusy(g.game_id)
    try {
      const r = await api.setGameCaptain(g.game_id, playerId)
      toast.success(r.status === 'card'
        ? `Back to the scorecard: ${r.captain.name} is captain`
        : r.replaces_card ? `${r.captain.name} saved as captain in place of the scorecard's` : `${r.captain.name} saved as captain`)
      load()
      return true
    } catch (e) { toast.error(e.message); return false } finally { setBusy(null) }
  }
  async function clear(g) {
    setBusy(g.game_id)
    try {
      await api.clearGameCaptain(g.game_id)
      toast.success(g.replaces_card ? `Back to the scorecard: ${g.card_captain || 'its captain'} is captain` : 'Typed captain cleared')
      load()
    }
    catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }

  const filtered = season || grade || home || away

  return (
    <BetterStatsLayout title="Captains" caption="A captain for every game">
      <p className="max-w-[760px] text-[13.5px] text-pb-dim mb-3" data-testid="captain-correct-help">
        Scorecard named the wrong captain? Paste the match link below and press Change. Your pick is used in
        place of the scorecard's in captain records, StatLab and BetterIQ, and a resync will not undo it.
        Undo puts the scorecard's captain back.
      </p>
      <MatchLinkFinder purpose="captain">
        {(g, reload) => <FoundGame g={g} onSave={save} onClear={clear} busy={busy} reload={reload} />}
      </MatchLinkFinder>
      {error && <Note toneKey="block">{error}</Note>}
      {!error && !data && <PbSpinner message="Finding games with no captain…" />}
      {data && !data.missing && (
        <Note toneKey="calm">Every game with your players on the scorecard has a captain.</Note>
      )}
      {data && data.corrected > 0 && (
        <p className="max-w-[760px] text-[13.5px] text-pb-dim mb-3" data-testid="captain-corrected-count">
          {data.corrected} game{data.corrected === 1 ? ' has' : 's have'} a captain corrected here in place of the one the scorecard names.
          {!data.missing ? ' They are listed below.' : ''}
        </p>
      )}
      {data && (data.missing > 0 || data.corrected > 0) && (
        <>
          {data.missing > 0 && <p className="max-w-[760px] text-[13.5px] text-pb-dim mb-3" data-testid="captain-counts">
            {data.missing} game{data.missing === 1 ? ' has' : 's have'} no captain on the scorecard, so captain records, the
            StatLab captain filter and BetterIQ leave {data.missing === 1 ? 'it' : 'them'} out. {data.typed} {data.typed === 1 ? 'has' : 'have'} a
            captain picked here. Press Add and pick from the players on that game's card. A pick for a synced game is kept
            apart from the scorecard, so a resync will not wipe it, and if the scorecard ever names a captain, the scorecard wins.
            A pick for a hand-entered game is saved on the game, the same as its editor.
            {data.games.length < data.missing ? ` Showing the newest ${data.games.length}.` : ''}
          </p>}
          <div className="flex flex-wrap items-center gap-3 mb-3">
            {seasons.length > 1 && (
              <Select value={season} onChange={e => setSeason(e.target.value)} aria-label="Season" className="max-w-[200px]" data-testid="captain-season">
                <option value="">Every season</option>
                {seasons.map(x => <option key={x} value={x}>{x}</option>)}
              </Select>
            )}
            {grades.length > 1 && (
              <Select value={grade} onChange={e => setGrade(e.target.value)} aria-label="Grade" className="max-w-[200px]" data-testid="captain-grade">
                <option value="">Every grade</option>
                {grades.map(x => <option key={x} value={x}>{x}</option>)}
              </Select>
            )}
            <Select value={home} onChange={e => setHome(e.target.value)} aria-label="Home team" className="max-w-[220px]" data-testid="captain-home">
              <option value="">Any home team</option>
              {homes.map(x => <option key={x} value={x}>{x}</option>)}
            </Select>
            <Select value={away} onChange={e => setAway(e.target.value)} aria-label="Away team" className="max-w-[220px]" data-testid="captain-away">
              <option value="">Any away team</option>
              {aways.map(x => <option key={x} value={x}>{x}</option>)}
            </Select>
            <Checkbox checked={hideTyped} onChange={setHideTyped}>Hide games with a captain picked</Checkbox>
            <span className="text-[12px] text-pb-faint" data-testid="captain-shown">{shown.length} shown</span>
          </div>
          <div className="overflow-x-auto rounded-xl border border-pb-hairline bg-pb-surface">
            <table className="w-full text-[13px]" data-testid="captain-table">
              <thead>
                <tr className="text-left font-mono text-[10px] uppercase tracking-[0.1em] text-pb-faint">
                  <th className="py-2.5 pl-4 pr-3 font-medium">Date</th>
                  <th className="py-2.5 pr-3 font-medium">Grade</th>
                  <th className="py-2.5 pr-3 font-medium">Home</th>
                  <th className="py-2.5 pr-3 font-medium">Away</th>
                  <th className="py-2.5 pr-3 font-medium">Captain</th>
                  <th className="py-2.5 pr-4" />
                </tr>
              </thead>
              <tbody>
                {shown.map(g => <GameRow key={g.game_id} g={g} onSave={save} onClear={clear} busy={busy} />)}
              </tbody>
            </table>
            {shown.length === 0 && (
              <div className="px-4 py-3 text-[12.5px] text-pb-faint">
                {filtered ? 'No game matches those filters.' : 'Nothing left to pick here.'}
                {hideTyped ? ' Untick "Hide games with a captain picked" to change one.' : ''}
              </div>
            )}
          </div>
          {data.no_players > 0 && (
            <p className="mt-3 text-[12px] text-pb-faint" data-testid="captain-no-players">
              {data.no_players} more game{data.no_players === 1 ? ' has' : 's have'} none of your players on the scorecard (usually a washout
              with no team sheet), so there is nobody to pick and {data.no_players === 1 ? 'it is' : 'they are'} left off this list.
            </p>
          )}
        </>
      )}
    </BetterStatsLayout>
  )
}
