// BetterSelect — the player's own page (public, no login).
//
// Reached via a per-club magic link (/playerdash/:token, which the older /avail/:token still opens) pinned in a group chat or a
// QR. Pick your name, prove it's you with the last 4 digits of your mobile, and
// land on one dashboard: your photo and squads, the next games to answer
// (Available / Maybe / Unavailable), and whichever cards the club has turned on
// (votes, selected sides, training, ladder, season, fantasy, fees, fines).
// A signed cookie keeps you verified (~30 days); "Not you?" clears it.
//
// White-labelled from the club's own colours; the only dependency on the rest of
// the app is the shared availability colour map so a player's chips match the
// admin matrix exactly.
import { useState, useEffect, useMemo, useRef, useCallback } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { api } from '../lib/api'
import { formatPlayerName, nameMatchesSearch } from '../lib/nameFormat'
import { AvailabilityEditor, ALL_CHOICES, unansweredNextWeek } from './playerhome/AvailabilityEditor'
import Group, { useOpenSections } from './playerhome/Group'
import DetailsModal from './playerhome/DetailsModal'
import RegisterFlow from './playerhome/RegisterFlow'
import CardsSummary from './playerhome/CardsSummary'
import PlayerCardsApp from './playercards/PlayerCardsApp'
import KitApp from './teamwear/KitApp'
import TeamwearCard, { teamwearSummary } from './playerhome/TeamwearCard'
import FantasyCard, { fmtLockShort, nextDeadline, ordinal } from './playerhome/FantasyCard'
import PlayerHero from './playerhome/PlayerHero'
import NetsToday, { netsSummary } from './playerhome/NetsToday'
import CaptainsNight from './playerhome/CaptainsNight'
import SeasonDashboard from './playerhome/SeasonDashboard'
import CustomCard from './playerhome/CustomCard'
import PayOnline, { watchPayment } from './playerhome/PayOnline'
import { Muted, Section, fmtShort, money } from './playerhome/ui'


function ClubHeader({ club, hasAvailability = true }) {
  const initials = (club?.name || 'Club').split(' ').map((w) => w[0]).join('').slice(0, 3).toUpperCase()
  return (
    <div className="flex flex-col items-center text-center gap-3 mb-6">
      {club?.slug && (
        <a href={`/${club.slug}`} data-back-to-site className="self-start text-[13px] font-semibold text-pb-dim hover:text-pb-text">
          <span aria-hidden="true">←</span> Back to BetterCricket
        </a>
      )}
      {club?.logo_url
        ? <img src={club.logo_url} alt="" className="w-16 h-16 rounded-xl object-contain bg-pb-surface2 p-1" />
        : <span className="w-16 h-16 rounded-xl flex items-center justify-center font-display font-bold text-xl" style={{ background: 'var(--pb-accent)', color: 'var(--pb-on-accent)' }}>{initials}</span>}
      <div>
        <div className="font-display font-bold text-xl leading-tight">{club?.name || 'Your player page'}</div>
        <div className="font-mono text-[11px] tracking-wide2 text-pb-faint mt-1">{hasAvailability ? 'SET YOUR AVAILABILITY' : 'YOUR PLAYER PAGE'}</div>
      </div>
    </div>
  )
}

// The PIN step's answer to "who is this trying to log in as?". Players who typed
// their own mobile and were refused had very often tapped somebody else's name
// (or arrived on a link that had someone else picked), so the name is the
// biggest thing on the screen and the label names whose mobile is wanted.
function SigningInAs({ player, club, onSwitch }) {
  const shownName = formatPlayerName(player?.display_name, club?.player_name_format)
  const initials = (shownName || '?').trim().split(/\s+/).filter(Boolean)
    .map((w) => w[0]).slice(0, 2).join('').toUpperCase() || '?'
  return (
    <div data-signing-in-as className="rounded-2xl border-2 p-4 mb-4 text-center"
      style={{ borderColor: 'var(--pb-accent)', background: 'color-mix(in srgb, var(--pb-accent) 8%, transparent)' }}>
      <div className="font-mono text-[11px] tracking-wide2 text-pb-faint uppercase mb-3">You are logging in as</div>
      <span aria-hidden="true" className="mx-auto mb-2 w-14 h-14 rounded-2xl flex items-center justify-center font-display font-bold text-xl"
        style={{ background: 'var(--pb-accent)', color: 'var(--pb-on-accent)' }}>{initials}</span>
      <div data-signing-in-name className="font-display font-bold text-3xl leading-tight break-words">{shownName}</div>
      <button type="button" onClick={onSwitch} data-not-you
        className="mt-4 w-full py-2.5 rounded-xl border pb-hairline bg-pb-surface2 text-sm font-semibold hover:text-pb-accent transition-colors">
        This isn’t me. Pick a different name
      </button>
    </div>
  )
}

function Banner({ tone = 'error', children }) {
  if (!children) return null
  const color = tone === 'error' ? 'var(--pb-red)' : tone === 'ok' ? 'var(--pb-positive)' : 'var(--pb-amber)'
  return (
    <div className="rounded-lg px-3.5 py-2.5 mb-4 text-sm" style={{ background: `color-mix(in srgb, ${color} 12%, transparent)`, color, border: `1px solid color-mix(in srgb, ${color} 35%, transparent)` }}>
      {children}
    </div>
  )
}

// ─── The modules of the player's own page ───
// Each one is a Section the club can turn on or off in BetterSelect. They are
// declared here, at module level, and picked by key from the server's list.

// Games the player can still vote on and has not, then (for reference) the votes
// they have already cast with who they gave 3, 2 and 1 to. Each to-cast game links
// to its ballot on the vote page (which asks for their PIN once); a cast vote on a
// game still open links to the same ballot to change it.
function VotesModule({ data, club }) {
  const fmt = (n) => formatPlayerName(n, club?.player_name_format)
  const due = data.votes || []
  const cast = data.votes_cast || []
  return (
    <Section title={due.length ? 'Votes to cast' : 'Your votes'}>
      {due.length > 0 && (
        <div data-votes>
          {due.map((v) => (
            <div key={`${v.medal}-${v.fixture_id}`} className="flex items-center gap-3 py-2 border-t pb-hairline first:border-t-0" data-vote-due={v.fixture_id}>
              <div className="min-w-0 flex-1">
                <div className="text-sm font-semibold truncate">{v.round ? `${v.round} · ` : ''}vs {v.opponent || 'TBC'}</div>
                <div className="text-[12px] text-pb-faint">
                  {v.medal}{v.date ? ` · played ${fmtShort(v.date)}` : ''}{v.closes_on ? ` · voting closes ${fmtShort(v.closes_on)}` : ''}
                </div>
              </div>
              <a href={v.link} className="shrink-0 px-3.5 py-2 rounded-lg text-[13px] font-semibold"
                style={{ background: 'var(--pb-accent)', color: 'var(--pb-on-accent)' }}>Vote</a>
            </div>
          ))}
        </div>
      )}
      {cast.length > 0 && (
        <div className={due.length ? 'mt-4' : ''} data-votes-cast>
          {due.length > 0 && <div className="font-mono text-[10px] uppercase tracking-wide2 text-pb-faint mb-1">Already cast</div>}
          {cast.map((c) => (
            <div key={`${c.medal}-${c.fixture_id}`} className="py-2 border-t pb-hairline first:border-t-0" data-vote-cast={c.fixture_id}>
              <div className="text-sm font-semibold truncate">{c.round ? `${c.round} · ` : ''}vs {c.opponent || 'TBC'}</div>
              <div className="text-[12px] text-pb-faint">{c.medal}{c.date ? ` · played ${fmtShort(c.date)}` : ''}</div>
              {c.picks.length === 0
                ? <div className="text-[12.5px] text-pb-faint mt-1">No picks recorded.</div>
                : (
                  <div className="mt-1.5 flex flex-col gap-0.5">
                    {c.picks.map((pk, i) => (
                      <div key={i} className="flex items-baseline gap-2 text-[13px]" data-pick>
                        <span className="font-mono font-bold w-5 text-right shrink-0" style={{ color: 'var(--pb-accent)' }}>{pk.points ?? ''}</span>
                        <div className="min-w-0">
                          <div className="truncate">{fmt(pk.name)}</div>
                          {pk.stats && <div className="text-[11px] leading-snug text-pb-faint" data-pick-stats>{pk.stats}</div>}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              {c.open && c.link && (
                <a href={c.link} data-change-vote className="inline-block text-[12px] underline text-pb-dim mt-1.5">
                  Change my votes{c.closes_on ? ` (until ${fmtShort(c.closes_on)})` : ''}
                </a>
              )}
            </div>
          ))}
        </div>
      )}
    </Section>
  )
}

// The three small Selection facts (squad, the side you are picked in, training) as
// one block of short rows instead of three cards. The squad row only speaks when
// there is something to explain: your squads are already under your name at the top.
function GlanceRow({ id, label, children }) {
  return (
    <div className="flex gap-3 py-1.5 text-[13px]" data-glance-row={id}>
      <div className="w-[74px] shrink-0 font-mono text-[10px] uppercase tracking-wide2 text-pb-faint pt-[3px]">{label}</div>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  )
}

function SelectionGlance({ data, modules }) {
  const has = (k) => modules.includes(k)
  const selected = data.selected || []
  const t = data.training || { upcoming: [], attended_8_weeks: 0 }
  const squadNote = !data.squads_visible
    ? 'Your club has not turned on squad names for this page.'
    : (data.squads || []).length === 0 ? 'You are not in a squad yet. Your club will add you.' : null
  const side = (s) => [
    fmtShort(s.date),
    `${s.team_name ? `${s.team_name} ` : ''}${s.home_away === 'AWAY' ? 'at' : 'vs'} ${s.opponent_name || s.label || 'TBC'}`,
    s.start_time || null,
  ].filter(Boolean).join(' · ')
  return (
    <Section title="At a glance">
      {has('squad') && squadNote && <GlanceRow id="squad" label="Squad"><span className="text-pb-faint">{squadNote}</span></GlanceRow>}
      {has('selected') && (
        <GlanceRow id="selected" label="Selected">
          {selected.length === 0
            ? <span className="text-pb-faint" data-no-selection>Not selected yet. Sides show once your selectors lock them.</span>
            : (
              <div className="flex flex-col gap-0.5">
                {selected.slice(0, 3).map((s) => (
                  <div key={s.fixture_id || `${s.date}-${s.opponent_name}`} data-selected-side>
                    {side(s)}
                    {(s.is_captain || s.is_wicket_keeper) && (
                      <span className="font-semibold" style={{ color: 'var(--pb-accent)' }}>
                        {' · '}{[s.is_captain && 'Captain', s.is_wicket_keeper && 'Keeper'].filter(Boolean).join(' and ')}
                      </span>
                    )}
                  </div>
                ))}
                {selected.length > 3 && <span className="text-pb-faint">+{selected.length - 3} more</span>}
              </div>
            )}
        </GlanceRow>
      )}
      {has('training') && (
        <GlanceRow id="training" label="Training">
          {t.upcoming.length === 0
            ? <span className="text-pb-faint">No nets listed for you yet.</span>
            : <div>{fmtShort(t.upcoming[0].date)} · {t.upcoming[0].label || 'Nets'}{t.upcoming.length > 1 ? <span className="text-pb-faint"> · +{t.upcoming.length - 1} more</span> : null}</div>}
          <div className="text-[12px] text-pb-faint">
            {t.attended_8_weeks > 0
              ? `${t.attended_8_weeks} session${t.attended_8_weeks === 1 ? '' : 's'} in the last eight weeks${t.last_attended ? `, last ${fmtShort(t.last_attended)}` : ''}`
              : 'None in the last eight weeks'}
          </div>
        </GlanceRow>
      )}
    </Section>
  )
}

// The ladder asks Cricket Australia, which the rest of the page does not, so the
// page loads it on its own (see MyPage) and nothing else waits on it.
function LadderModule({ state }) {
  return (
    <Section title="Ladder">
      {state.status === 'loading' && <Muted>Loading the ladder…</Muted>}
      {state.status === 'failed' && <Muted>The ladder could not load right now. Try again in a minute.</Muted>}
      {state.status === 'ok' && state.ladders.length === 0 && <Muted data-no-ladder>No ladder is linked to your team yet.</Muted>}
      {state.ladders.map((l) => (
        <div key={l.team} className="mb-3 last:mb-0" data-ladder={l.team}>
          <div className="text-[13px] font-semibold mb-1.5">{l.team}{l.grade ? <span className="text-pb-faint font-normal"> · {l.grade}</span> : null}</div>
          <table className="w-full text-[12.5px]">
            <thead>
              <tr className="text-pb-faint font-mono text-[9.5px] uppercase tracking-wide2">
                <th className="text-left font-normal w-6">#</th>
                <th className="text-left font-normal">Team</th>
                {l.columns.map((c) => <th key={c.id} className="text-right font-normal w-9">{c.heading}</th>)}
              </tr>
            </thead>
            <tbody>
              {l.rows.map((r, i) => (
                <tr key={`${r.team_name}-${i}`} data-mine={r.is_club ? 'yes' : 'no'}
                  className={r.is_club ? 'font-bold' : 'text-pb-dim'}
                  style={r.is_club ? { background: 'color-mix(in srgb, var(--pb-accent) 12%, transparent)' } : undefined}>
                  <td className="py-1 pl-1">{r.rank ?? ''}</td>
                  <td className="py-1 pr-2 truncate max-w-[160px]">{r.team_name}</td>
                  {l.columns.map((c) => <td key={c.id} className="py-1 text-right">{r.stats[c.id] ?? ''}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </Section>
  )
}

// What the player has paid, newest first, across seasons. Five show, the rest open on a tap.
function PaymentsList({ payments }) {
  const [all, setAll] = useState(false)
  if (!payments || payments.length === 0) return null
  const shown = all ? payments : payments.slice(0, 5)
  // The season is only worth saying when the payments span more than one.
  const manySeasons = new Set(payments.map((p) => p.season)).size > 1
  return (
    <div className="mt-3" data-fee-payments>
      <div className="font-mono text-[10px] uppercase tracking-wide2 text-pb-faint mb-1">Fees paid</div>
      {shown.map((p, i) => (
        <div key={`${p.date}-${i}`} className="flex items-baseline gap-3 py-1.5 border-t pb-hairline first:border-t-0 text-[13px]" data-fee-payment>
          <span className="w-[84px] shrink-0 text-pb-faint">{p.date ? fmtShort(p.date) : 'No date'}</span>
          <span className="min-w-0 flex-1 truncate">
            {p.kind}{p.method ? ` · ${p.method}` : ''}
            {manySeasons && p.season ? <span className="text-pb-faint"> · {p.season}</span> : null}
          </span>
          <span className="shrink-0 font-semibold">{money(p.amount)}</span>
        </div>
      ))}
      {payments.length > 5 && (
        <button type="button" data-fee-payments-more onClick={() => setAll((v) => !v)} className="text-[12px] text-pb-faint underline mt-1">
          {all ? 'Show fewer' : `Show all ${payments.length} payments`}
        </button>
      )}
    </div>
  )
}

function FeesModule({ data }) {
  const f = data.fees
  return (
    <Section title="Fees">
      {!f || !f.on_record ? <Muted data-no-fees>No fees are recorded for you this season yet. Ask your club if you think that is wrong.</Muted> : (
        <>
          <div className="flex items-baseline justify-between gap-3">
            <span className="text-sm text-pb-dim">{f.total_outstanding > 0 ? 'You owe' : 'Nothing owing'}</span>
            <span className="font-display font-bold text-[22px]" style={{ color: f.total_outstanding > 0 ? 'var(--pb-amber)' : 'var(--pb-positive)' }}>
              {money(f.total_outstanding)}
            </span>
          </div>
          {f.total_outstanding > 0 && (f.membership_outstanding > 0 || f.match_fee_outstanding > 0) && (
            <div className="text-[12.5px] text-pb-dim mt-1.5">
              {[f.membership_outstanding > 0 && `Membership ${money(f.membership_outstanding)}`, f.match_fee_outstanding > 0 && `Match fees ${money(f.match_fee_outstanding)}`].filter(Boolean).join(' · ')}
            </div>
          )}
          {f.credit > 0 && <div className="text-[12.5px] text-pb-dim mt-1.5">You are {money(f.credit)} in credit.</div>}
          <div className="text-[11.5px] text-pb-faintest mt-2">{f.season ? `${f.season}. ` : ''}Paid so far {money(f.total_paid)}.</div>
          <PaymentsList payments={f.payments} />
        </>
      )}
      {/* With card payment on offer the bank details live under "How to pay", behind Manual transfer. */}
      {!data.pay_online && (!f?.on_record || f.total_outstanding > 0) && <FeesHowToPay pay={f?.how_to_pay} />}
    </Section>
  )
}

// How to pay the club's fees, as the club set it in BetterStats > Player Dashboard: bank
// details to copy, a pay-online button and any other way (cash at the bar). Says plainly
// when the club has not added any, rather than leaving the player guessing.
function FeesHowToPay({ pay, title = 'How to pay' }) {
  const p = pay || {}
  const rows = PAY_LABELS.filter(([k]) => p[k])
  const any = rows.length > 0 || p.pay_online_url || p.other_instructions
  return (
    <div className="mt-3 rounded-lg p-3" style={{ background: 'var(--pb-surface2)' }} data-fees-how-to-pay>
      <div className="font-mono text-[10px] uppercase tracking-wide2 text-pb-faint mb-1">{title}</div>
      {!any && <div className="text-[12.5px] text-pb-faint">Your club has not added payment details yet. Ask your treasurer how to pay.</div>}
      {rows.map(([k, label]) => <CopyRow key={k} label={label} value={p[k]} />)}
      {p.pay_online_url && (
        <a href={p.pay_online_url} target="_blank" rel="noopener noreferrer" data-fees-pay-online
          className="mt-2 flex w-full items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-[14px] font-semibold"
          style={{ background: 'var(--pb-accent)', color: 'var(--pb-on-accent)' }}>
          <span className="min-w-0 truncate">{p.pay_online_label || 'Pay online'}</span><span aria-hidden="true">↗</span>
        </a>
      )}
      {p.other_instructions && <div className="text-[12.5px] text-pb-dim mt-2 whitespace-pre-line" data-fees-other>{p.other_instructions}</div>}
    </div>
  )
}

function CopyRow({ label, value }) {
  const [done, setDone] = useState(false)
  const copy = async () => {
    try { await navigator.clipboard.writeText(value); setDone(true); setTimeout(() => setDone(false), 1500) } catch { /* the value is on screen to type */ }
  }
  return (
    <div className="flex items-center justify-between gap-3 py-1.5 border-t pb-hairline first:border-t-0 text-sm">
      <div className="min-w-0">
        <div className="font-mono text-[9.5px] uppercase tracking-wide2 text-pb-faint">{label}</div>
        <div className="font-semibold break-all">{value}</div>
      </div>
      <button type="button" onClick={copy} className="shrink-0 text-[12px] underline text-pb-faint">{done ? 'Copied' : 'Copy'}</button>
    </div>
  )
}

const PAY_LABELS = [
  ['payid', 'PayID'], ['payid_name', 'Name that shows'], ['account_name', 'Account name'],
  ['bsb', 'BSB'], ['account_number', 'Account number'], ['reference_hint', 'Reference'],
]

// A squad's fines payment details (PayID, bank transfer), as its fines master set them.
function FinesHowTo({ f, title = 'How to pay' }) {
  const pay = f.how_to_pay || {}
  const hasPay = PAY_LABELS.some(([k]) => pay[k]) || pay.other_instructions
  return (
    <div className="mt-3 rounded-lg p-3" style={{ background: 'var(--pb-surface2)' }} data-how-to-pay>
      <div className="font-mono text-[10px] uppercase tracking-wide2 text-pb-faint mb-1">{title}</div>
      {hasPay ? (
        <>
          {PAY_LABELS.filter(([k]) => pay[k]).map(([k, label]) => <CopyRow key={k} label={label} value={pay[k]} />)}
          {pay.other_instructions && <div className="text-[12.5px] text-pb-dim mt-1.5">{pay.other_instructions}</div>}
        </>
      ) : <div className="text-[12.5px] text-pb-faint">Your fines master has not added payment details yet. Ask them how to pay.</div>}
    </div>
  )
}

// What sits under Manual transfer when the club takes card payments: the bank details for whatever the player
// owes, fees and each squad's fines, named so they are not mixed up.
function ManualTransfer({ data }) {
  const f = data.fees
  const feesOwing = f?.on_record && f.total_outstanding > 0
  const fines = (data.fines || []).filter((x) => x.owing > 0)
  if (!feesOwing && fines.length === 0) return null
  return (
    <div data-manual-details>
      {feesOwing && <FeesHowToPay pay={f.how_to_pay} title="Fees" />}
      {fines.map((x) => <FinesHowTo key={x.squad} f={x} title={`Fines: ${x.squad}`} />)}
    </div>
  )
}

function FinesBlock({ f, online }) {
  return (
    <div className="mb-4 last:mb-0" data-fines-squad={f.squad}>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-sm text-pb-dim">{f.owing > 0 ? `You owe the ${f.squad} fines pot` : f.owing < 0 ? 'You are in credit' : 'You are all square'}</span>
        <span className="font-display font-bold text-[22px]" style={{ color: f.owing > 0 ? 'var(--pb-amber)' : 'var(--pb-positive)' }}>
          {money(Math.abs(f.owing))}
        </span>
      </div>
      <div className="text-[12px] text-pb-faint mt-0.5">Fined {money(f.fined)} · paid {money(f.paid)}</div>

      {f.weeks.length > 0 && (
        <div className="mt-3">
          <div className="font-mono text-[10px] uppercase tracking-wide2 text-pb-faint mb-1">Week by week</div>
          {f.weeks.map((w) => (
            <div key={w.date} className="py-1.5 border-t pb-hairline first:border-t-0">
              <div className="flex justify-between gap-3 text-sm"><span>{fmtShort(w.date)}</span><span className="font-semibold">{money(w.total)}</span></div>
              <div className="text-[12px] text-pb-faint">{w.items.map((i) => `${i.reason} ${money(i.amount)}${i.note ? ` (${i.note})` : ''}`).join(' · ')}</div>
            </div>
          ))}
        </div>
      )}
      {f.weeks.length === 0 && <div className="text-[12.5px] text-pb-faint mt-2">No fines yet.</div>}

      {f.payments.length > 0 && (
        <div className="text-[12.5px] text-pb-dim mt-3">
          Your payments: {f.payments.map((p) => `${money(p.amount)} on ${fmtShort(p.date)}`).join(', ')}
        </div>
      )}

      {!online && f.owing > 0 && <FinesHowTo f={f} />}
      <div className="text-[11.5px] text-pb-faintest mt-2">In the pot so far: {money(f.pot)}.</div>
    </div>
  )
}

function FinesModule({ data }) {
  return (
    <Section title="Fines">
      {(data.fines || []).map((f) => <FinesBlock key={f.squad} f={f} online={!!data.pay_online} />)}
    </Section>
  )
}

// The sections of the page. Each holds the club's modules that belong to it, in the
// club's own order; a section with none drops out. Availability always shows for a club
// with BetterSelect, because the answer buttons are in it.
const GROUPS = {
  availability: { title: 'Availability', keys: [] },
  selection: { title: 'Selection', keys: ['squad', 'selected', 'training', 'ladder'] },
  cards: { title: 'Player Cards', keys: ['cards'], hideTitle: true },
  fantasy: { title: 'Fantasy', keys: ['fantasy'], hideTitle: true },
  stats: { title: 'Stats', keys: ['season'] },
  voting: { title: 'Voting', keys: ['votes'], hideTitle: true },
  kit: { title: 'Teamwear', keys: ['teamwear'], hideTitle: true },
  admin: { title: 'Club admin', keys: ['fees', 'fines'] },
}

// The order the sections are read in, one grid of equal cells: two across on a wide screen,
// one on a phone. It follows the week: answer Availability, then see the Selection it feeds;
// the two games on top of the club (Player Cards, Fantasy); how you went (Stats) and what you
// thought (Voting); then the housekeeping. A club without a section just has fewer cells, and
// the rest fill in behind it, so four sections make a 2x2 and seven make three rows and one.
const ORDER = ['availability', 'selection', 'cards', 'fantasy', 'stats', 'voting', 'kit', 'admin']

// Put the grid's cells in the club's order. Anything the order does not name goes after
// it, in the order it came in (the standard sections, then the club's own cards).
export function sortByLayout(cells, layout) {
  if (!Array.isArray(layout) || !layout.length) return cells
  const at = new Map(layout.map((id, i) => [id, i]))
  return cells
    .map((c, i) => ({ c, rank: at.has(c.key) ? at.get(c.key) : layout.length + i }))
    .sort((a, b) => a.rank - b.rank)
    .map((x) => x.c)
}

// The Selection modules drawn together as one block of short rows.
const GLANCE = ['squad', 'selected', 'training']

const AMBER = 'var(--pb-amber)'
const GREEN = 'var(--pb-positive)'

// One line per section, from data the page already holds, shown even when the
// section is closed. Left empty rather than made up when there is nothing true to say.
function summaryFor(id, { me, data, ladder, cardsReady, nets }) {
  if (id === 'availability') {
    const n = unansweredNextWeek(me)
    if (n > 0) return { text: `${n} to answer`, tone: AMBER }
    return (me.dates || []).length ? { text: 'All answered', tone: GREEN } : { text: 'No games to answer yet' }
  }
  if (id === 'cards') {
    const n = cardsReady ?? data?.cards?.ready
    if (n == null) return {}
    if (n > 0) return { text: n === 1 ? '1 pack to open' : `${n} packs to open`, tone: AMBER }
    const w = data?.cards?.swaps_waiting || 0
    return w > 0 ? { text: w === 1 ? '1 swap request' : `${w} swap requests`, tone: AMBER } : { text: 'Card book' }
  }
  if (!data) return {}
  if (id === 'selection') {
    // Tonight's nets come first: it is the thing that is time sensitive.
    const tonight = netsSummary(nets ?? data.nets)
    if (tonight.text) return tonight
    const side = (data.selected || [])[0]
    if (side) return { text: `Selected ${fmtShort(side.date)} ${side.home_away === 'AWAY' ? 'at' : 'vs'} ${side.opponent_name || side.label || 'TBC'}`, tone: GREEN }
    return (data.modules || []).includes('selected') ? { text: 'Not selected yet' } : {}
  }
  if (id === 'admin') {
    const fees = data.fees?.on_record ? data.fees.total_outstanding : null
    const fines = (data.fines || []).length ? data.fines.reduce((a, f) => a + Math.max(f.owing, 0), 0) : null
    if (fees === null && fines === null) return {}
    const owing = (fees || 0) + (fines || 0)
    return owing > 0 ? { text: `${money(owing)} owing`, tone: AMBER } : { text: 'All square', tone: GREEN }
  }
  if (id === 'kit') return teamwearSummary(data.teamwear)
  if (id === 'voting') {
    const n = (data.votes || []).length
    if (n > 0) return { text: n === 1 ? '1 vote to cast' : `${n} votes to cast`, tone: AMBER }
    return (data.votes_cast || []).length ? { text: 'Up to date', tone: GREEN } : {}
  }
  if (id === 'stats') {
    const s = data.season
    return s ? { text: `${s.matches} ${s.matches === 1 ? 'match' : 'matches'} · ${s.runs} runs · ${s.wickets} wkts` } : { text: 'No games yet' }
  }
  if (id === 'fantasy') {
    const f = data.fantasy
    const next = f && nextDeadline(f.deadlines)
    if (!next) return {}
    const rank = f.team && f.team.built && f.team.rank ? ` · ${ordinal(f.team.rank)}` : ''
    return next.locked
      ? { text: `${next.name || `Round ${next.number}`} locked${rank}` }
      : { text: `Locks ${fmtLockShort(next.lock_at)}${rank}`, tone: AMBER }
  }
  return {}
}

// The player's own page: who they are, then collapsible sections (Selection with the
// answer buttons, Club admin, Voting, Stats, Fantasy). Only their own data, behind
// the same PIN cookie as the availability answers. The answers live in the page's own
// state (`availability` is the editor, built by the parent so a tap saves from here);
// the rest arrives in one call. A phone gets one column, a wide screen two.
function MyPage({ token, me, club, availability, onSwitch, prefetch }) {
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  const [ladder, setLadder] = useState({ status: 'loading', ladders: [] })
  const sections = useOpenSections()
  const [showDetails, setShowDetails] = useState(false)
  const [notice, setNotice] = useState(null) // {text, tone} after a save
  const [ranks, setRanks] = useState(null) // club ranks for the season shown; read once, when Stats opens
  const [cardsReady, setCardsReady] = useState(null) // packs to open, kept current as the player opens them
  const [netsLive, setNetsLive] = useState(null) // tonight's nets, kept current by the nets card so the Selection header can say where you bat
  // Back from a card payment page (`?paid=<provider>&payment=<id>`): read that payment back until the
  // provider has settled it, say what happened, and read what they owe again. Nothing here records
  // money; the server does, once, whichever of the webhook or this read-back sees it first.
  useEffect(() => {
    let q
    try { q = new URLSearchParams(window.location.search) } catch { return undefined }
    const id = q.get('payment')
    if (!id || !q.get('paid')) return undefined
    let alive = true
    setNotice('Checking your payment…')
    watchPayment(token, id).then(async (status) => {
      if (!alive) return
      try { window.history.replaceState(null, '', window.location.pathname) } catch { /* the address bar is cosmetic */ }
      if (status === 'paid') {
        try { const d = await api.availPublicProfile(token); if (alive) setData(d) } catch { /* the old figures stay */ }
        setNotice('Payment received. Thank you, your balance is updated.')
      } else if (status === 'expired') {
        setNotice('That payment page expired before it was paid. Nothing was charged.')
      } else {
        setNotice('We have not heard back from the payment page yet. If you were charged, your balance updates within a few minutes.')
      }
    })
    return () => { alive = false }
  }, [token])
  useEffect(() => {
    let alive = true
    // The first read is the one the page started with its other two; later reads are fresh.
    let early = prefetch?.current || null
    if (prefetch) prefetch.current = null
    const load = () => {
      const first = early; early = null
      const read = first ? first.then((d) => d || api.availPublicProfile(token)) : api.availPublicProfile(token)
      return read.then((d) => { if (alive) setData(d) }).catch(() => { if (alive) setFailed(true) })
    }
    load()
    // Coming back with the browser's Back button restores this page as it was, so a vote
    // cast in between would still read as due. Read it again when that happens.
    const onShow = (e) => { if (e.persisted) load() }
    window.addEventListener('pageshow', onShow)
    return () => { alive = false; window.removeEventListener('pageshow', onShow) }
  }, [token])

  // A server that doesn't send the list is the page as it was before clubs could choose.
  const modules = data ? (data.modules ?? ['squad', 'selected', 'training']) : []
  const wantsLadder = modules.includes('ladder')
  useEffect(() => {
    if (!wantsLadder) return undefined
    let alive = true
    api.availPublicLadder(token)
      .then((d) => { if (alive) setLadder({ status: 'ok', ladders: d.ladders || [] }) })
      .catch(() => { if (alive) setLadder({ status: 'failed', ladders: [] }) })
    return () => { alive = false }
  }, [token, wantsLadder])

  // Rankings read the club's leaderboards, so they are fetched only once Stats is open.
  const wantsRanks = modules.includes('season') && !!data?.season && sections.isOpen('stats')
  useEffect(() => {
    if (!wantsRanks || ranks) return undefined
    let alive = true
    api.availPublicRanks(token)
      .then((d) => { if (alive) setRanks(d.ranks || { ranks: {} }) })
      .catch(() => { if (alive) setRanks({ ranks: {} }) })
    return () => { alive = false }
  }, [token, wantsRanks, ranks])

  const render = (key) => {
    switch (key) {
      case 'cards': return <CardsSummary key={key} token={token} club={club} swapsWaiting={data?.cards?.swaps_waiting || 0} onReady={setCardsReady} />
      case 'votes': return <VotesModule key={key} data={data} club={club} />
      case 'ladder': return <LadderModule key={key} state={ladder} />
      case 'season': return <SeasonDashboard key={key} data={data} ranks={ranks} />
      case 'fantasy': return <FantasyCard key={key} data={data} />
      case 'fees': return <FeesModule key={key} data={data} />
      case 'fines': return <FinesModule key={key} data={data} />
      case 'teamwear': return <TeamwearCard key={key} token={token} data={data} />
      default: return null
    }
  }

  // The profile call names the squads the club lets players see; until it lands the
  // availability call already carries them, so the hero does not wait.
  const squads = data ? (data.squads || []) : (me.squads || [])
  const shown = ORDER
    .map((id) => ({ id, ...GROUPS[id], mods: modules.filter((m) => GROUPS[id].keys.includes(m)) }))
    .filter((g) => (g.id === 'availability' ? me.has_availability !== false : g.mods.length > 0))
  const allOpen = shown.every((g) => sections.isOpen(g.id))
  // The grid: the built-in sections and the club's own cards, in the order the club set
  // (`data.layout`). A card the order does not name keeps its standard place after the rest.
  const cells = sortByLayout([
    ...shown.map((g) => ({ key: g.id, group: g })),
    ...(data?.custom_modules || []).map((m) => ({ key: `custom:${m.id}`, custom: m })),
  ], data?.layout)

  return (
    <div data-my-page>
      {club?.slug && (
        <a href={`/${club.slug}`} data-back-to-site
          className="inline-flex items-center gap-1.5 mb-3 text-[13px] font-semibold text-pb-dim hover:text-pb-text">
          <span aria-hidden="true">←</span> Back to BetterCricket
        </a>
      )}
      <PlayerHero club={club} player={data?.player || me.player} squads={squads} selected={data?.selected || []} onSwitch={onSwitch}
        onUpdateDetails={data?.can_update_details ? () => { setNotice(null); setShowDetails(true) } : null} />
      {notice && (
        <div role="status" data-details-notice className="rounded-lg px-3.5 py-2.5 mb-3 text-sm flex items-start gap-3"
          style={{ background: 'color-mix(in srgb, var(--pb-positive) 12%, transparent)', color: 'var(--pb-positive)', border: '1px solid color-mix(in srgb, var(--pb-positive) 35%, transparent)' }}>
          <span className="min-w-0 flex-1">{notice}</span>
          <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss" className="shrink-0 opacity-70 hover:opacity-100">✕</button>
        </div>
      )}
      {showDetails && (
        <DetailsModal token={token} onClose={() => setShowDetails(false)}
          onSaved={({ phoneChanged }) => {
            setShowDetails(false)
            setNotice(phoneChanged
              ? 'Your details are saved. Your PIN is now the last 4 digits of your new mobile.'
              : 'Your details are saved. Your club will see the change.')
          }} />
      )}
      {failed && <div className="text-sm text-pb-faint mb-3" data-profile-failed>The rest of your page could not load. Reload to try again.</div>}
      {!data && !failed && <div className="text-sm text-pb-faint mb-3" data-profile-loading>Loading your page…</div>}
      <div className="flex justify-end mb-2">
        <button type="button" data-toggle-all onClick={() => sections.setAll(shown.map((g) => g.id), !allOpen)}
          className="text-[12px] text-pb-faint underline">{allOpen ? 'Collapse all' : 'Expand all'}</button>
      </div>
      {/* items-start: opening one section never stretches the closed one beside it. */}
      <div className="grid gap-3 md:grid-cols-2 items-start" data-groups>
        {cells.map(({ group: g, custom, key }) => {
          if (custom) return <CustomCard key={key} token={token} m={custom} />
          const { text, tone } = summaryFor(g.id, { me, data, ladder, cardsReady, nets: netsLive })
          return (
            <Group key={g.id} id={g.id} hideTitle={g.hideTitle}
              title={g.id === 'fantasy' && data?.fantasy?.name ? data.fantasy.name : g.title}
              summary={text} tone={tone} open={sections.isOpen(g.id)} onToggle={sections.toggle}>
              {g.id === 'availability' && availability({ selected: data?.selected || [] })}
              {g.id === 'selection' && data && modules.includes('training') && <NetsToday token={token} initial={data.nets} onSessions={setNetsLive} />}
              {g.id === 'selection' && data && <CaptainsNight token={token} />}
              {g.id === 'selection' && data && g.mods.some((m) => GLANCE.includes(m)) && <SelectionGlance data={data} modules={modules} />}
              {g.mods.filter((m) => !GLANCE.includes(m)).map(render)}
              {g.id === 'admin' && data?.pay_online && <PayOnline token={token} offer={data.pay_online} manual={<ManualTransfer data={data} />} />}
            </Group>
          )
        })}
      </div>
    </div>
  )
}

export default function PublicAvailability() {
  const { token, '*': rest } = useParams()
  // /playerdash/:token is the dashboard; /playerdash/:token/cards and what is under it is the Player Cards page.
  const inCards = rest === 'cards' || (rest || '').startsWith('cards/')
  // /playerdash/:token/kit is the Teamwear page (order kit, see and pay orders).
  const inKit = rest === 'kit'
  // Arriving from the voting page: `?player=<id>` has them already picked, so it is
  // only the PIN left to type. (`?tab=mine` on older links is ignored: there is one page now.)
  const [searchParams, setSearchParams] = useSearchParams()
  // Read once. The address bar is then cleaned (below), so a link copied from it
  // is the plain club link and never has one player picked for the next person.
  const playerParam = useRef(searchParams.get('player') || '').current
  useEffect(() => {
    if (!searchParams.has('player') && !searchParams.has('tab')) return
    const next = new URLSearchParams(searchParams)
    next.delete('player'); next.delete('tab')
    setSearchParams(next, { replace: true })
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  const autoPicked = useRef(false)
  const profileRef = useRef(null) // the profile read started with the page, for MyPage to use once
  const [step, setStep] = useState('loading') // loading | pick | pin | register | weekend | dead
  const [club, setClub] = useState(null)
  const [requirePin, setRequirePin] = useState(true)
  const [hasAvailability, setHasAvailability] = useState(true) // false for a club without BetterSelect: no games to answer
  const [registrationOpen, setRegistrationOpen] = useState(false) // "Can't find your name?" lets people add themselves
  const [players, setPlayers] = useState([])
  const [search, setSearch] = useState('')
  const [chosen, setChosen] = useState(null) // {id, display_name, has_phone}
  const [pin, setPin] = useState('')
  const [verifying, setVerifying] = useState(false)
  const [error, setError] = useState('')
  const [me, setMe] = useState(null) // {player, dates, availability}
  const [savingDate, setSavingDate] = useState(null)
  const [savedDate, setSavedDate] = useState(null)
  const pinRef = useRef(null)
  // A club that has switched Maybe off offers only Available and Unavailable.
  const choices = me?.allow_maybe === false ? ALL_CHOICES.filter((c) => c !== 'MAYBE') : ALL_CHOICES

  // White-label: re-point --pb-accent (and its rgb form, used by a few tints) to
  // the club's colour for this page only. Falls back to the brand green.
  const accent = club?.accent_color || club?.primary_color || null

  const enterWeekend = useCallback(async () => {
    try {
      const data = await api.availPublicMe(token)
      setMe(data)
      if (data.club) setClub((c) => c || data.club)
      setStep('weekend')
      setError('')
    } catch (e) {
      // Cookie missing/expired — fall back to picking a name.
      setStep('pick')
    }
  }, [token])

  // Load branding + roster, and resume an existing verified session if present.
  useEffect(() => {
    let alive = true
    // The three reads do not depend on each other, so they go out together instead of one
    // after another (the page used to wait for the club list, then for who is signed in,
    // then for the profile). A device that is not signed in simply gets a 401 on the last
    // two. The profile is handed to MyPage through a ref, which uses it once.
    const landingP = api.availPublicLanding(token)
    const meP = api.availPublicMe(token).then((d) => ({ ok: true, d }), () => ({ ok: false }))
    profileRef.current = api.availPublicProfile(token).catch(() => null)
    landingP
      .then(async (d) => {
        const mine = await meP
        if (!alive) return
        setClub(d.club)
        setRequirePin(d.require_pin)
        setHasAvailability(d.has_availability !== false)
        setRegistrationOpen(d.registration_open === true)
        setPlayers(d.players || [])
        // Already verified on this device? Jump straight to the weekend.
        if (mine.ok) { setMe(mine.d); setStep('weekend') } else { profileRef.current = null; setStep('pick') }
      })
      .catch(() => { if (alive) setStep('dead') })
    return () => { alive = false }
  }, [token])

  useEffect(() => { if (step === 'pin' && pinRef.current) pinRef.current.focus() }, [step])

  // A page left open in a group chat goes stale: once a game starts it is no
  // longer offered. Re-read when the tab comes back into view, unless a save is
  // in flight (the answer on screen is newer than the server's).
  const savingRef = useRef(null)
  useEffect(() => { savingRef.current = savingDate }, [savingDate])
  useEffect(() => {
    if (step !== 'weekend') return undefined
    const onVisible = () => {
      if (document.visibilityState !== 'visible' || savingRef.current) return
      api.availPublicMe(token).then((d) => { if (!savingRef.current) setMe(d) }).catch(() => {})
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [step, token])

  const fmtName = (n) => formatPlayerName(n, club?.player_name_format)
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return players
    return players.filter((p) => nameMatchesSearch(p.display_name, q))
  }, [players, search])

  const pickPlayer = async (p) => {
    setChosen(p)
    setPin('')
    setError('')
    if (requirePin) {
      setStep('pin')
      return
    }
    // No PIN required — verify with the name alone.
    await doVerify(p, '')
  }

  const doVerify = async (player, pinValue) => {
    setVerifying(true)
    setError('')
    try {
      await api.availPublicVerify(token, player.id, pinValue)
      await enterWeekend()
    } catch (e) {
      setError(e.message || 'That didn’t match. Please try again.')
    } finally {
      setVerifying(false)
    }
  }

  // From the voting page with ?player=<id>: pick that player once, on the name
  // step, so they land on the PIN box instead of searching for themselves.
  useEffect(() => {
    if (step !== 'pick' || !playerParam || autoPicked.current) return
    const p = players.find((x) => x.id === playerParam)
    if (p) { autoPicked.current = true; pickPlayer(p) }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, playerParam, players])

  const submitPin = (e) => {
    e.preventDefault()
    if (!chosen || pin.length < 4) return
    doVerify(chosen, pin)
  }

  const switchPlayer = async () => {
    try { await api.availPublicSwitch(token) } catch {}
    setMe(null); setChosen(null); setPin(''); setSearch(''); setError('')
    setStep('pick')
  }

  const setAnswer = async (d, status) => {
    const prev = me
    // Optimistic — reflect the tap immediately.
    setMe((m) => ({ ...m, availability: { ...(m.availability || {}), [d]: { status, source: 'self' } } }))
    setSavingDate(d)
    try {
      await api.availPublicSet(token, { date: d, status })
      setSavedDate(d)
      setTimeout(() => setSavedDate((cur) => (cur === d ? null : cur)), 1600)
    } catch (e) {
      setMe(prev) // roll back
      setError(e.message || 'Couldn’t save — please try again.')
    } finally {
      setSavingDate((cur) => (cur === d ? null : cur))
    }
  }

  // Both weeks of a two-day game in one tap. `statuses` is [week 1, week 2] (a
  // lone status means the same for both). Two writes, one per date (the store is
  // per date), each rolled back on its own if it fails.
  const setBoth = async (pair, statuses) => {
    const dates = [pair.day1, pair.day2]
    const per = Array.isArray(statuses) ? statuses : [statuses, statuses]
    const prior = Object.fromEntries(dates.map((d) => [d, me.availability?.[d]]))
    setMe((m) => ({ ...m, availability: { ...(m.availability || {}), ...Object.fromEntries(dates.map((d, i) => [d, { status: per[i], source: 'self' }])) } }))
    setSavingDate(pair.key)
    const results = await Promise.allSettled(dates.map((d, i) => api.availPublicSet(token, { date: d, status: per[i] })))
    const failed = dates.filter((_, i) => results[i].status === 'rejected')
    if (failed.length) {
      setMe((m) => {
        const av = { ...(m.availability || {}) }
        for (const d of failed) { if (prior[d]) av[d] = prior[d]; else delete av[d] }
        return { ...m, availability: av }
      })
      const first = results.find((r) => r.status === 'rejected')
      setError((first?.reason && first.reason.message) || 'Couldn’t save both weeks. Please try again.')
    } else {
      setSavedDate(pair.key)
      setTimeout(() => setSavedDate((cur) => (cur === pair.key ? null : cur)), 1600)
    }
    setSavingDate((cur) => (cur === pair.key ? null : cur))
  }

  if (step === 'weekend' && me && inKit) {
    return (
      <div className="min-h-screen bg-pb-bg text-pb-text" style={accent ? { '--pb-accent': accent } : undefined}>
        <KitApp token={token} club={club} />
      </div>
    )
  }

  if (step === 'weekend' && me && inCards) {
    return (
      <div className="min-h-screen bg-pb-bg text-pb-text" style={accent ? { '--pb-accent': accent } : undefined}>
        <PlayerCardsApp token={token} club={club} me={me} onSwitch={switchPlayer} />
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-pb-bg text-pb-text" style={accent ? { '--pb-accent': accent } : undefined}>
      {/* The dashboard opens out on a wide screen; the name and PIN steps stay a phone-width column. */}
      <div className={`${step === 'weekend' ? 'max-w-md md:max-w-5xl' : 'max-w-md'} mx-auto px-4 py-6 sm:py-10`}>
        {step === 'loading' && (
          <div className="py-24 text-center text-pb-faint text-sm">Loading…</div>
        )}

        {step === 'dead' && (
          <div className="py-20 text-center">
            <div className="text-3xl mb-3">🔗</div>
            <div className="font-display font-bold text-lg">This link isn’t active</div>
            <p className="text-pb-faint text-sm mt-2">It may have been turned off or replaced. Ask your club for the current availability link.</p>
          </div>
        )}

        {(step === 'pick' || step === 'pin' || step === 'register') && <ClubHeader club={club} hasAvailability={hasAvailability} />}

        {/* Step 1 — pick your name */}
        {step === 'pick' && (
          <div>
            <h1 className="font-display font-bold text-xl text-center mb-1">Who are you?</h1>
            <p className="text-center text-pb-faint text-sm mb-4">Tap your own name in the list. Your mobile number is checked against that name, so it has to be yours.</p>
            <input
              autoFocus
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search your name…"
              className="w-full bg-pb-surface2 border pb-hairline rounded-xl px-4 py-3 text-base focus:outline-none focus:border-pb-accent mb-3"
            />
            <div className="rounded-xl border pb-hairline overflow-hidden divide-y divide-pb-hairline max-h-[55vh] overflow-y-auto">
              {filtered.length === 0 && (
                <div className="px-4 py-6 text-center text-pb-faint text-sm">No players match “{search}”.</div>
              )}
              {filtered.map((p) => (
                <button
                  key={p.id}
                  onClick={() => pickPlayer(p)}
                  className="w-full flex items-center justify-between gap-3 px-4 py-3 text-left hover:bg-pb-surface2 transition-colors"
                >
                  <span className="text-[15px] font-medium">{fmtName(p.display_name)}</span>
                  {requirePin && !p.has_phone
                    ? <span className="font-mono text-[10px] text-pb-faintest uppercase shrink-0">no mobile</span>
                    : <span className="text-pb-faintest shrink-0">→</span>}
                </button>
              ))}
            </div>
            {registrationOpen ? (
              <div className="mt-5 text-center">
                <button type="button" onClick={() => { setError(''); setStep('register') }} data-cant-find
                  className="w-full py-3 rounded-xl border pb-hairline font-semibold text-sm hover:bg-pb-surface2 transition-colors">
                  Can’t find your name? Register
                </button>
                <p className="text-pb-faintest text-[11px] mt-2">Past players, parents, volunteers and supporters welcome. No mobile on file? Ask your club admin.</p>
              </div>
            ) : (
              <p className="text-center text-pb-faintest text-[11px] mt-5">
                Can’t find yourself, or no mobile on file? Ask your club admin.
              </p>
            )}
          </div>
        )}

        {/* Can't find your name: claim an older record, or add yourself */}
        {step === 'register' && (
          <RegisterFlow token={token} requirePin={requirePin} initialQuery={search} fmtName={fmtName}
            onSignedIn={enterWeekend} onBack={() => setStep('pick')} />
        )}

        {/* Step 2 — prove it's you */}
        {step === 'pin' && chosen && (
          <form onSubmit={submitPin}>
            <SigningInAs player={chosen} club={club} onSwitch={switchPlayer} />
            {error && (
              <Banner>
                <div>{error}</div>
                <div className="mt-1.5 font-semibold">
                  You are logging in as {fmtName(chosen.display_name)}. If that is not you, pick your own name.
                </div>
              </Banner>
            )}
            {!chosen.has_phone ? (
              <div className="text-center text-pb-faint text-sm py-4">
                There’s no mobile number on file for {fmtName(chosen.display_name)} yet. Ask your club admin to add it, or to set your availability for you.
              </div>
            ) : (
              <>
                <label className="block text-center text-sm font-semibold mb-2">
                  Enter the last 4 digits of <span style={{ color: 'var(--pb-accent)' }}>{fmtName(chosen.display_name)}’s</span> mobile
                </label>
                <input
                  ref={pinRef}
                  value={pin}
                  onChange={(e) => setPin(e.target.value.replace(/\D/g, '').slice(0, 4))}
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  placeholder="••••"
                  className="w-full text-center tracking-[0.6em] text-2xl font-mono bg-pb-surface2 border pb-hairline rounded-xl px-4 py-3.5 focus:outline-none focus:border-pb-accent"
                />
                <button
                  type="submit"
                  disabled={pin.length < 4 || verifying}
                  className="w-full mt-4 py-3.5 rounded-xl font-semibold text-pb-bg transition disabled:opacity-50"
                  style={{ background: 'var(--pb-accent)' }}
                >
                  {verifying ? 'Checking…' : `Log in as ${fmtName(chosen.display_name)}`}
                </button>
              </>
            )}
          </form>
        )}

        {/* Step 3 — your page: who you are, the next games to answer, and the club's cards */}
        {step === 'weekend' && me && (
          <div>
            <Banner>{error}</Banner>
            <MyPage
              prefetch={profileRef}
              token={token}
              me={me}
              club={club}
              onSwitch={switchPlayer}
              availability={(extra) => (
                <AvailabilityEditor
                  me={me}
                  choices={choices}
                  savingDate={savingDate}
                  savedDate={savedDate}
                  onAnswer={setAnswer}
                  onBoth={setBoth}
                  {...extra}
                />
              )}
            />
          </div>
        )}

        {step !== 'loading' && step !== 'dead' && (
          <div className="text-center mt-10">
            <span className="font-mono text-[10px] tracking-wide2 text-pb-faintest uppercase">Powered by BetterCricket</span>
          </div>
        )}
      </div>
    </div>
  )
}
