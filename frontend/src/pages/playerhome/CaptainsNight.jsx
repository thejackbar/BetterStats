// The captain's after-the-game sheet: the side has just played, everyone is sitting around, and
// the captain marks who is in for next week on the spot. It draws ONLY for the player who
// captained a squad's side that has just played (the server decides, on every read and every tap),
// and nothing at all for anybody else, or when the club has no PIN on the link.
//
// Read on its own (like the nets card), so a failure here never breaks the page. A tap shows the
// new answer straight away and goes back to the old one, with the server's sentence, if the
// server says no. Tapping the answer that is already there takes it back (No response).
// Declared at module level, never inside a render function.
import { useState, useEffect, useCallback } from 'react'
import { api } from '../../lib/api'
import { AVAILABILITY } from '../../lib/availability'
import { Section } from './ui'

const WHO = {
  self: 'Their own answer',
  captain: 'Marked by the captain',
  admin: 'Set by the club',
}

function tally(players, date) {
  const t = { AVAILABLE: 0, MAYBE: 0, UNAVAILABLE: 0, NONE: 0 }
  for (const p of players) {
    const s = p.answers?.[date]?.status
    if (s === 'AVAILABLE' || s === 'MAYBE' || s === 'UNAVAILABLE') t[s] += 1
    else t.NONE += 1
  }
  return t
}

function AnswerButton({ status, active, disabled, onPick }) {
  const meta = AVAILABILITY[status]
  return (
    <button type="button" disabled={disabled} onClick={() => onPick(status)}
      data-captain-answer={status} aria-pressed={active}
      className="min-h-[44px] rounded-lg border text-[13px] font-semibold px-1 disabled:opacity-60"
      style={active
        ? { background: `color-mix(in srgb, ${meta.cssVar} 18%, transparent)`, borderColor: meta.cssVar, color: meta.cssVar }
        : { borderColor: 'var(--pb-hairline)', color: 'var(--pb-dim)' }}>
      {meta.label}
    </button>
  )
}

function PlayerRow({ p, date, allowMaybe, busy, onPick }) {
  const a = p.answers?.[date]
  const status = a?.status && a.status !== 'NO_RESPONSE' ? a.status : null
  const statuses = allowMaybe ? ['AVAILABLE', 'MAYBE', 'UNAVAILABLE'] : ['AVAILABLE', 'UNAVAILABLE']
  return (
    <div data-captain-player={p.name} className="py-2.5 border-t pb-hairline first:border-t-0 min-w-0">
      <div className="flex items-baseline justify-between gap-2 min-w-0 mb-1.5">
        <span className="font-semibold text-[14px] min-w-0 truncate">{p.name}</span>
        <span className="text-[11.5px] text-pb-faint shrink-0" data-captain-who>
          {status ? (WHO[a.source] || WHO.admin) : 'No answer yet'}
        </span>
      </div>
      <div className={`grid gap-2 ${allowMaybe ? 'grid-cols-3' : 'grid-cols-2'}`}>
        {statuses.map((s) => (
          <AnswerButton key={s} status={s} active={status === s} disabled={busy}
            onPick={(next) => onPick(p, status === next ? 'NO_RESPONSE' : next)} />
        ))}
      </div>
    </div>
  )
}

export default function CaptainsNight({ token }) {
  const [sheet, setSheet] = useState(null)
  const [dateIx, setDateIx] = useState(0)
  const [busy, setBusy] = useState({})
  const [error, setError] = useState(null)

  useEffect(() => {
    let alive = true
    api.availPublicCaptain(token)
      .then((d) => { if (alive) setSheet(d?.captain || null) })
      .catch(() => { if (alive) setSheet(null) })
    return () => { alive = false }
  }, [token])

  const pick = useCallback(async (player, status) => {
    const date = sheet?.dates?.[dateIx]?.date
    if (!date) return
    const key = `${player.player_id}:${date}`
    const before = player.answers?.[date]
    const put = (answer) => setSheet((s) => s && ({
      ...s,
      players: s.players.map((p) => {
        if (p.player_id !== player.player_id) return p
        const answers = { ...p.answers }
        if (answer) answers[date] = answer; else delete answers[date]
        return { ...p, answers }
      }),
    }))
    setError(null)
    setBusy((b) => ({ ...b, [key]: true }))
    put({ status, source: 'captain' })
    try {
      await api.availPublicCaptainSet(token, { date, player_id: player.player_id, status })
    } catch (e) {
      put(before || null)
      setError(e?.message || 'That did not save. Try again.')
    } finally {
      setBusy((b) => { const n = { ...b }; delete n[key]; return n })
    }
  }, [sheet, dateIx, token])

  if (!sheet) return null
  const dates = sheet.dates || []
  const cur = dates[Math.min(dateIx, Math.max(dates.length - 1, 0))]
  const t = cur ? tally(sheet.players, cur.date) : null

  return (
    <Section title="Next week, from the team">
      <div data-captains-night>
        <div className="text-[13px] text-pb-dim mb-2.5">
          {cur
            ? <>You captained {sheet.squad.name}. Mark who is in for <b>{cur.label}</b>. Tap an answer again to take it back.</>
            : <>You captained {sheet.squad.name}. There is no game fixtured after it yet, so there is nothing to mark.</>}
        </div>
        {dates.length > 1 && (
          <div className="grid grid-cols-2 gap-2 mb-2.5" role="tablist">
            {dates.map((d, i) => (
              <button key={d.date} type="button" role="tab" aria-selected={i === dateIx} data-captain-date={d.date}
                onClick={() => setDateIx(i)}
                className="min-h-[44px] rounded-lg border text-[12.5px] font-semibold px-2 min-w-0"
                style={i === dateIx
                  ? { background: 'color-mix(in srgb, var(--pb-accent) 14%, transparent)', borderColor: 'var(--pb-accent)', color: 'var(--pb-text)' }
                  : { borderColor: 'var(--pb-hairline)', color: 'var(--pb-dim)' }}>
                <span className="block truncate">{d.label}</span>
                {d.opponent && <span className="block truncate text-[11px] font-normal text-pb-faint">v {d.opponent}</span>}
              </button>
            ))}
          </div>
        )}
        {error && (
          <div role="alert" data-captain-error className="rounded-lg px-3 py-2 mb-2.5 text-[13px]"
            style={{ background: 'color-mix(in srgb, var(--pb-red) 12%, transparent)', color: 'var(--pb-red)' }}>
            {error}
          </div>
        )}
        {cur && (
          <>
            <div className="font-mono text-[10.5px] uppercase tracking-wide2 text-pb-faint mb-1" data-captain-tally>
              {t.AVAILABLE} in · {t.MAYBE > 0 || sheet.allow_maybe ? `${t.MAYBE} maybe · ` : ''}{t.UNAVAILABLE} out · {t.NONE} to go
            </div>
            <div>
              {sheet.players.map((p) => (
                <PlayerRow key={p.player_id} p={p} date={cur.date} allowMaybe={!!sheet.allow_maybe}
                  busy={!!busy[`${p.player_id}:${cur.date}`]} onPick={pick} />
              ))}
            </div>
          </>
        )}
      </div>
    </Section>
  )
}
