import { useParams, useSearchParams, Link, useNavigate } from 'react-router-dom'
import { useState, useEffect, useMemo } from 'react'
import { api } from '../lib/api'
import { PbSpinner, Card, ResultPill } from '../lib/presskit'
import { useNameFormat } from '../lib/nameFormat'
import { fmtOvers, oversToBalls, ballsToOvers } from '../lib/cricketFormat'
import { useAuth } from '../contexts/AuthContext'
import CardReviewBar from '../components/admin/cardReview/CardReviewBar'
import { CAP } from '../lib/capabilities'
import { useClubTheme } from '../hooks/useClubTheme'
import { rememberClubSlug, readClubSlug } from '../lib/clubSlug'
import PremiershipBanner from '../components/PremiershipBanner'
import PremiersTick from '../components/PremiersTick'
import TeamBadge from '../components/TeamBadge'
import FallOfWicketsEditor from '../components/FallOfWicketsEditor'
import ExtrasEditor from '../components/ExtrasEditor'
import DismissalEditor from '../components/DismissalEditor'
import HatTrickPanel from '../components/HatTrickPanel'
import { NotPlayedNote, TeamListPanel } from '../components/admin/GameExclusions'
import HiddenFillInNames from '../components/admin/HiddenFillInNames'
import { MatchStatsExclusion } from '../components/admin/StatExclusions'

// Cricket overs are base-6: 3.4 + 2.3 = 6.1 (3 ov 4 balls + 2 ov 3 balls = 6 ov 1 ball)
function sumOversBalls(bowlingRows) {
  let totalBalls = 0
  for (const r of bowlingRows) {
    if (r.overs == null) continue
    const whole = Math.floor(r.overs)
    const balls = Math.round((r.overs - whole) * 10)
    totalBalls += whole * 6 + balls
  }
  return totalBalls
}

function ballsToOversStr(balls) {
  if (!balls) return null
  return `${Math.floor(balls / 6)}.${balls % 6}`
}

// Extras breakdown, e.g. "(11Wd, 11NB, 2LB, 7B, 24PR)" — labels and order
// match play.cricket (wides, no-balls, leg-byes, byes, penalty runs). Only the
// components we actually hold and that are non-zero are shown; returns '' when
// there's no breakdown at all (older or DB-fallback data carries just the
// combined total).
function extrasBreakdownStr(bd) {
  if (!bd) return ''
  const parts = [
    [bd.wides, 'Wd'],
    [bd.no_balls, 'NB'],
    [bd.leg_byes, 'LB'],
    [bd.byes, 'B'],
    [bd.penalties, 'PR'],
  ]
    .filter(([v]) => v != null && v > 0)
    .map(([v, l]) => `${v}${l}`)
  return parts.length ? `(${parts.join(', ')})` : ''
}

// Runs/wickets format: 224/6. All out (10 wkts or null wkts) = just runs.
function fmtScore(runs, wickets) {
  if (runs == null) return null
  if (wickets == null || wickets >= 10) return `${runs}`
  return `${runs}/${wickets}`
}

// Shorten "Firstname Lastname" → "F Lastname" in dismissal strings.
// caughtBehind: when the dismissal was a catch by the keeper. The live
// dismissalText already carries the standard dagger (†) before the keeper's
// name; when we only have the stored short code ("c"), the flag lets us still
// mark it "(wk)" so caught-behind shows even without a live fetch.
function fmtDismissal(text, caughtBehind) {
  if (!text) return '—'
  let out = text.replace(/\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b/g, match => {
    const words = match.trim().split(/\s+/)
    return `${words[0][0]} ${words[words.length - 1]}`
  })
  if (caughtBehind && !out.includes('†')) out = `${out} (wk)`
  return out
}

// Words that turn up in half the team names in any competition, so sharing one
// says nothing about WHICH club a name belongs to. Grading a name by word
// overlap without stripping these marked both sides of
// "Warwick Greenwood CC Senior Men F Grade" v "LCC Senior Men F" as the winner,
// on the strength of the single word "senior".
const GENERIC_TEAM_WORDS = new Set([
  'the', 'and', 'of', 'cc', 'ccc', 'cca', 'jcc', 'xi', 'xis', 'ii', 'iii', 'iv',
  'a', 'b', 'c', 'd', 'e', 'f', 'g', 'h',
  'cricket', 'club', 'clubs', 'team', 'teams', 'sport', 'sports', 'sporting',
  'association', 'assoc', 'league', 'competition', 'comp', 'premier', 'premiers',
  'senior', 'seniors', 'junior', 'juniors', 'man', 'men', 'mens', 'woman',
  'women', 'womens', 'ladies', 'girls', 'boys', 'mixed',
  'grade', 'grades', 'division', 'divisions', 'div', 'section', 'pool', 'group',
  'under', 'over', 'colts', 'masters', 'veterans', 'vets', 'open', 'social',
  'indoor', 'turf', 'synthetic', 'reserve', 'reserves',
  'first', 'firsts', 'second', 'seconds', 'third', 'thirds', 'fourth', 'fourths',
  'fifth', 'fifths', 'sixth', 'sixths', 'seventh', 'eighth', 'ninth', 'tenth',
  '1st', '2nd', '3rd', '4th', '5th', '6th', '7th', '8th', '9th', '10th', '11th',
  '12th', 'day', 'twenty20', 't20', 'one',
])

function normaliseTeamName(s) {
  return (s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()
}

// The words that actually identify a club, i.e. everything a competition's
// team names DON'T have in common. Empty when a name is nothing but generic
// words, which reads as "no evidence" rather than "matches everything".
function distinctiveTeamWords(s) {
  return normaliseTeamName(s)
    .split(' ')
    .filter(w => w && !AGE_TOKEN.test(w) && !GENERIC_TEAM_WORDS.has(w))
}

// A number, or an age band: "60s", "o60", "u14". Every side in an Over 60s or
// Under 14s competition carries it, so it says nothing about which club a name
// belongs to. Left distinctive, "Mt Gambier Over 60s" and "Portland Over 60s"
// read as the same club and the header filed one side's score under the other.
const AGE_TOKEN = /^[uo]?\d+s?$/

// How strongly two team-name strings look like the same club. 0 = no evidence.
// Word-level, never String.includes(), which would give false positives:
// "ross" ⊂ "applecross".
function teamMatchScore(a, b) {
  if (!a || !b) return 0
  const an = normaliseTeamName(a)
  const bn = normaliseTeamName(b)
  if (an && an === bn) return 100
  const bSet = new Set(distinctiveTeamWords(b))
  return distinctiveTeamWords(a).filter(w => bSet.has(w)).length
}

// A match has one winner, so the two sides are judged against each other
// rather than each on its own — whichever name the winning side's name fits
// better takes it, and a tie (including two zeroes) marks neither. Judging
// them independently is what let both teams show a WON badge at once.
function winnerSide(winner, teamA, teamB) {
  if (!winner) return null
  const a = teamMatchScore(winner, teamA)
  const b = teamMatchScore(winner, teamB)
  if (a === b) return null
  return a > b ? 'a' : 'b'
}

// Split the innings between the two sides. A two-day match gives each side
// TWO innings (1 and 3 are one team, 2 and 4 the other), so nothing here can
// assume "innings 1 = team A, innings 2 = team B and that's the lot" — that
// assumption is what dropped the second innings of a two-innings game off
// this page entirely. Sides are keyed on the batting team's own name rather
// than on odd/even position, so a follow-on (where one side bats twice in a
// row) still files each innings under whoever actually batted.
function splitSides(inningsData) {
  const a = [], b = []
  const nameA = inningsData[0]?.battingTeam || ''
  const same = (x, y) => !!x && !!y && normaliseTeamName(x) === normaliseTeamName(y)
  for (const inn of inningsData) {
    // No name recorded → fall back to alternating, which is right for the
    // ordinary case and no worse than guessing for anything else.
    if (!inn.battingTeam || !nameA) {
      (inningsData.indexOf(inn) % 2 === 0 ? a : b).push(inn)
      continue
    }
    const other = b[0]?.battingTeam
    // The same name, spelled the same way, is the same side. That settles
    // almost every card, since both names come off the one match record.
    if (same(inn.battingTeam, nameA)) { a.push(inn); continue }
    if (same(inn.battingTeam, other)) { b.push(inn); continue }
    // Spelled differently: judge the two sides against each other. With only
    // one side seen so far a single shared word is not enough to call it the
    // same team, or every innings of a match between two "Over 60s" sides
    // lands on one side.
    const sameAsA = teamMatchScore(inn.battingTeam, nameA)
    if (other) {
      (sameAsA > teamMatchScore(inn.battingTeam, other) ? a : b).push(inn)
    } else {
      const words = distinctiveTeamWords(inn.battingTeam)
      const aWords = new Set(distinctiveTeamWords(nameA))
      const allShared = words.length > 0 && words.every(w => aWords.has(w))
      ;(allShared ? a : b).push(inn)
    }
  }
  return { a, b, nameA, nameB: b[0]?.battingTeam || '' }
}

// Whether the side that batted first is the AWAY team. Both sides are judged
// against both teams, so a name that fits neither (the club's own name on a
// side the match calls "Portland Over 60s") is placed by the other one fitting.
// Judging only "does side B look more like the home team than side A" read a
// tie as "side A is home", which put the away side's score under the home
// team whenever the away side batted first.
function sidesSwapped(nameA, nameB, homeTeam, awayTeam) {
  const fit = teamMatchScore
  const asIs = fit(nameA, homeTeam) + fit(nameB, awayTeam)
  const swapped = fit(nameA, awayTeam) + fit(nameB, homeTeam)
  return swapped > asIs
}

function sideRuns(side) {
  const scored = side.filter(i => i.runs != null)
  return scored.length ? scored.reduce((s, i) => s + i.runs, 0) : null
}

// "Won by N wickets" (chasing side won), "won by N runs" (defending side won),
// or "by an innings and N runs" — derived from the innings totals themselves,
// since the backend stores no pre-written margin string. Works off each side's
// AGGREGATE, so a two-innings match is judged on both innings the way cricket
// actually scores it, not on the first two alone.
function marginText(game, inningsData) {
  if (!game.winning_team || inningsData.length < 2) return null
  const { a, b, nameA, nameB } = splitSides(inningsData)
  if (!a.length || !b.length) return null

  const side = winnerSide(game.winning_team, nameA, nameB)
  if (!side) return null
  const winner = side === 'a' ? a : b
  const loser = side === 'a' ? b : a
  const winnerRuns = sideRuns(winner)
  const loserRuns = sideRuns(loser)
  if (winnerRuns == null || loserRuns == null) return null

  // An innings victory: the winner batted once, the loser twice, and one
  // innings still outscored both of theirs.
  if (winner.length < loser.length && winnerRuns > loserRuns) {
    const by = winnerRuns - loserRuns
    return `won by an innings and ${by} run${by === 1 ? '' : 's'}`
  }

  // Batted last and still had wickets standing → a chase, so the margin is
  // wickets in hand rather than runs.
  const last = inningsData[inningsData.length - 1]
  if (winner.includes(last) && last.wickets != null && last.wickets < 10) {
    const left = 10 - last.wickets
    if (left > 0) return `won by ${left} wicket${left === 1 ? '' : 's'}`
  }

  const diff = Math.abs(winnerRuns - loserRuns)
  return diff > 0 ? `won by ${diff} run${diff === 1 ? '' : 's'}` : null
}

// A club crest pulled live from Grassroots (nested under a GR team's
// owningOrganisation.logoUrl — the grade-level "team" itself carries no
// logo, only its parent club does) or, for our own side, our own uploaded
// org logo. Neither is guaranteed present, and a hotlinked CA/Cloudinary URL
// can 404 — falls back to an initials badge either way, same as BetterSocials'
// share-card templates do for the same reason.
// Small accent-green pill marking the winning side — echoed in both the
// header and each team's own card, so the winner reads at a glance no
// matter where on the page you're looking (not just the very top).
function WinnerTag() {
  return (
    <span
      className="inline-flex items-center gap-1 font-mono text-[9px] tracking-wide2 font-bold px-1.5 py-0.5 rounded-sm"
      style={{ color: 'var(--pb-positive)', background: 'rgba(34,197,94,0.15)', border: '1px solid rgba(34,197,94,0.3)' }}
    >
      ✓ WON
    </span>
  )
}

const RESULT_CODES = new Set(['WIN', 'LOSS', 'DRAW', 'TIE', 'NO_RESULT', 'N/R'])

function MatchHeader({ game, innings }) {
  const dateStr = game.played_at
    ? new Date(game.played_at).toLocaleDateString('en-AU', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })
    : null
  const venue = game.venue || game.ground || null

  const inningsData = innings.map(inn => {
    const t = (game.innings_totals || {})[inn.num] || {}
    // A side that never batted (a drawn two-day game, a forfeit) has an
    // innings entry of its own marked did_not_bat: no score, no overs.
    if (t.did_not_bat) {
      return { ...inn, runs: null, wickets: null, oversStr: '', rr: null, didNotBat: true, battingTeam: t.batting_team || '', logoUrl: t.logo_url || null, clubSlug: t.club_slug || null }
    }
    const batsRuns = t.runs ?? inn.batting.reduce((s, r) => s + (r.runs ?? 0), 0)
    const runs = batsRuns != null ? batsRuns + (t.extras ?? 0) : null
    const wickets = t.runs != null ? t.wickets : inn.batting.filter(r => !r.not_out && r.dismissal_type).length
    // Innings-level overs from the feed when we have it (correct even for an
    // innings CA only recorded as a total, with no bowling rows to sum); the
    // summed bowling figures are the fallback.
    const balls = t.overs != null ? oversToBalls(t.overs) : sumOversBalls(inn.bowling)
    const oversStr = ballsToOversStr(balls)
    const rr = (runs != null && balls > 0) ? (runs / (balls / 6)).toFixed(2) : null
    return { ...inn, runs, wickets, oversStr, rr, battingTeam: t.batting_team || '', logoUrl: t.logo_url || null, clubSlug: t.club_slug || null }
  })
  // A margin in wickets depends on who batted last, so a match whose scorebook
  // never recorded the batting order draws none rather than a guessed one.
  const orderKnown = game.innings_order_known !== false
  const margin = orderKnown ? marginText(game, inningsData) : null
  // A match imported with no home or away side names the club and the
  // opposition, and does not call either of them home.
  const homeAwayKnown = game.home_away_known !== false
  const competition = [game.grade?.name, game.season?.name].filter(Boolean).join(' · ')

  // The header is deliberately home/away, NOT batting order — this is the
  // one place on the page that answers "who's playing", so it stays fixed
  // regardless of who won the toss. (The team cards further down the page
  // are the opposite: always ordered 1st-innings-batted left, 2nd right —
  // see their own "INNINGS 1"/"INNINGS 2" labels, unchanged by this.)
  // Matched via battingTeam since the away side bats first as often as home
  // does, so innings array order alone can't place them.
  // Each side carries ALL of its innings, not just one — in a two-day match a
  // team bats twice and the header reads "30 & 124", the way a scorecard is
  // written. Taking inningsData[0]/[1] here is what used to hide half a
  // two-innings game.
  const homeTeam = game.home_team || ''
  const awayTeam = game.away_team || ''
  const { a: sideA, b: sideB } = splitSides(inningsData)
  let homeInns = sideA, awayInns = sideB
  // `sideA.length`, NOT `sideB.length`: a match where only ONE side batted (a drawn two-day game, a
  // forfeit, a rain-shortened card) still has to say WHICH side it was. The check used to be skipped
  // unless both sides had an innings, which filed the lone innings under the home team whoever batted:
  // Payneham 3 v Eastern Suburbs 2 showed Eastern Suburbs' 320 and crest against Payneham 3. A name
  // that fits neither team leaves it as it was (sidesSwapped needs the away team to fit better).
  if (sideA.length && (homeTeam || awayTeam) && sidesSwapped(sideA[0]?.battingTeam, sideB[0]?.battingTeam, homeTeam, awayTeam)) {
    homeInns = sideB
    awayInns = sideA
  }
  const winner = (game.winning_team || '').trim()
  const side = winnerSide(winner, homeTeam, awayTeam)
  // A hand-entered result is the club's own sentence ("Lost By 30 Runs"),
  // written from their side. In the neutral centre of the header it sat right
  // beside an unnamed "won by 30 runs" and read as a contradiction, so when
  // the winner and margin are known the header names the winner instead.
  const sentenceResult = !!game.result && !RESULT_CODES.has(game.result)
  const homeWon = side === 'a'
  const awayWon = side === 'b'

  const Side = ({ label, teamName, inns = [], won, align }) => {
    // "30 & 124" — a side's innings read as one score line, which is how a
    // two-innings card is written and the only way both fit on the header.
    const scores = inns.map(i => fmtScore(i.runs, i.wickets)).filter(s => s != null)
    // Overs/RR only make sense against a single innings; on a two-innings
    // match the per-innings cards below carry them instead.
    const single = inns.length === 1 ? inns[0] : null
    const didNotBat = inns.length > 0 && inns.every(i => i.didNotBat)
    return (
      <div
        className={`px-3 sm:px-6 py-4 flex flex-col ${align === 'right' ? 'items-end text-right' : 'items-start text-left'} gap-1`}
        style={won ? { background: 'rgba(34,197,94,0.06)' } : undefined}
      >
        <div className="font-mono text-[9px] tracking-wide3 text-pb-faintest">{label}</div>
        <div className={`flex items-center gap-2.5 ${align === 'right' ? 'flex-row-reverse' : ''}`}>
          <TeamBadge name={teamName} logoUrl={inns[0]?.logoUrl} size={32} />
          <div className="font-display font-bold text-[14px] sm:text-[18px] text-pb-text tracking-tight leading-tight">
            <ClubName slug={inns[0]?.clubSlug} name={teamName || '—'} />
          </div>
          {won && <WinnerTag />}
        </div>
        {scores.length > 0 && (
          <div
            className={`font-mono font-bold leading-none ${scores.length > 1 ? 'text-[20px] sm:text-[28px]' : 'text-[26px] sm:text-[38px]'}`}
            style={{ color: won ? 'var(--pb-positive)' : 'var(--pb-dim)' }}
          >
            {scores.join(' & ')}
          </div>
        )}
        {didNotBat && (
          <div className="font-mono text-[11px] text-pb-faint tracking-wide2" data-testid="side-did-not-bat">Did not bat</div>
        )}
        {single?.oversStr && (
          <div className="font-mono text-[10px] text-pb-faint tracking-wide2">
            {single.oversStr} overs{single.rr ? ` · RR ${single.rr}` : ''}
          </div>
        )}
      </div>
    )
  }

  return (
    <div className="pb-card overflow-hidden mb-5">
      {competition && (
        <div className="px-5 pt-3 font-mono text-[10px] tracking-wide3 text-pb-faint">{competition}</div>
      )}
      <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2 sm:gap-4 px-2 sm:px-4 py-1">
        <Side label={homeAwayKnown ? 'HOME' : ''} teamName={homeTeam} inns={homeInns} won={homeWon} align="left" />
        <div className="flex flex-col items-center justify-center gap-1.5 px-2 min-w-[90px] sm:min-w-[130px]">
          {!sentenceResult && <ResultPill result={game.result || 'N/R'} />}
          {margin && winner ? (
            <div className="font-mono text-[10px] text-pb-dim text-center leading-snug" data-testid="match-margin">
              <span className="text-pb-text font-bold">{winner}</span> {margin}
            </div>
          ) : sentenceResult ? (
            <ResultPill result={game.result} />
          ) : margin ? (
            <div className="font-mono text-[10px] text-pb-faint text-center leading-snug">{margin}</div>
          ) : null}
          {(dateStr || venue) && (
            <div className="font-mono text-[9px] tracking-wide2 text-pb-faintest text-center mt-1">
              {dateStr}{venue ? <><br />{venue}</> : ''}
            </div>
          )}
        </div>
        <Side label={homeAwayKnown ? 'AWAY' : ''} teamName={awayTeam} inns={awayInns} won={awayWon} align="right" />
      </div>
    </div>
  )
}

// A side's name, linked to its club's BetterCricket page when the backend
// names one (`innings_totals[n].club_slug`: the viewing club, or the other
// side when it is a BetterCricket club too). Plain text otherwise.
function ClubName({ slug, name }) {
  if (!slug) return <>{name}</>
  return (
    <Link to={`/${slug}`} className="hover:text-pb-accent transition-colors" data-testid="club-link">
      {name}
    </Link>
  )
}

// A fill-in (borrowed player, or a CA-redacted junior) has no linked player_id.
// Flagged by the backend as `is_fill_in` so it can't be confused with an
// ordinary missing-name row.
function FillInBadge() {
  return (
    <span
      className="ml-1.5 align-middle font-mono text-[9px] tracking-wide2 px-1.5 py-0.5 rounded border border-pb-amber/30 text-pb-amber whitespace-nowrap"
      title="Not a registered club player — filled in for this game"
    >
      FILL-IN
    </span>
  )
}

// Admin-only affordance next to a genuine fill-in (never a redacted row —
// there's no identity to claim there). Opens the claim modal in the parent.
function ClaimButton({ row, onClaim }) {
  if (!row.is_fill_in || !row.grassroots_participant_id) return null
  return (
    <button
      type="button"
      onClick={() => onClaim(row)}
      className="ml-1.5 align-middle font-mono text-[9px] tracking-wide2 px-1.5 py-0.5 rounded border border-pb-hairline2 text-pb-faint hover:text-pb-accent hover:border-pb-accent/30 transition-colors whitespace-nowrap"
      title="Promote this fill-in to a real player"
    >
      CLAIM
    </button>
  )
}

// One team's whole card: badge + innings label + team name + score, its
// batting table with extras inline, then — nested in the same card, the way
// BetterSocials' SC3 Dashboard share-image template lays it out — the
// bowling figures of whichever team bowled at them, labelled by that
// opponent's name. Two of these side by side is the whole scorecard.
function TeamCard({ label, teamName, opponentName, won = false, batting = [], bowling = [], inningsTotal, fmtName = n => n, canManage = false, onClaim, onEditExtras = null, hatTrickIds = [] }) {
  const batted = batting
    .filter(r => !r.did_not_bat)
    .sort((a, b) => (a.batting_position ?? 999) - (b.batting_position ?? 999))
  const dnb = batting.filter(r => r.did_not_bat)
  if (!batted.length && !dnb.length && !bowling.length) return null
  // This side never batted in the match: its players are listed, nothing is scored.
  const sideDidNotBat = inningsTotal?.did_not_bat === true

  const extras = inningsTotal?.extras ?? null
  const batsRuns = inningsTotal?.runs ?? batted.reduce((s, r) => s + (r.runs ?? 0), 0)
  const total = batsRuns != null ? batsRuns + (extras ?? 0) : null
  const wickets = inningsTotal?.runs != null
    ? inningsTotal.wickets
    : batted.filter(r => !r.not_out && r.dismissal_type).length
  const score = sideDidNotBat ? null : fmtScore(total, wickets)
  // Overs faced = the innings' own overs from the feed when present, else the
  // sum of the opponent's bowling figures bowled at this team.
  const innOvers = inningsTotal?.overs
  const totalBalls = innOvers != null ? oversToBalls(innOvers) : sumOversBalls(bowling)
  const oversStr = sideDidNotBat ? '' : ballsToOversStr(totalBalls)
  // Clean overs display (no trailing ".0") + run rate for the total row.
  // Empty when there are no overs at all, so the total row just shows the score.
  const oversDisplay = totalBalls > 0
    ? (innOvers != null ? fmtOvers(innOvers) : ballsToOvers(totalBalls))
    : ''
  const runRate = (total != null && totalBalls > 0) ? (total / (totalBalls / 6)).toFixed(2) : null
  const extrasStr = extrasBreakdownStr(inningsTotal?.extras_breakdown)

  return (
    <div className="pb-card overflow-hidden">
      {/* Card header: badge + innings label + team name, score on the right */}
      <div
        className={`px-5 pt-4 pb-3 pb-hairline-b flex items-center justify-between gap-4 ${won ? '' : 'bg-pb-surface2/20'}`}
        style={won ? { background: 'rgba(34,197,94,0.06)' } : undefined}
      >
        <div className="flex items-center gap-3 min-w-0">
          <TeamBadge name={teamName} logoUrl={inningsTotal?.logo_url} size={36} />
          <div className="min-w-0">
            <div className="font-mono text-[9px] tracking-wide3 text-pb-faintest">
              {label}{oversStr ? ` · ${oversStr} OV` : ''}
            </div>
            <div className="flex items-center gap-2 min-w-0">
              <div className="font-display font-bold text-[16px] sm:text-[18px] tracking-tight text-pb-text leading-tight truncate">
                <ClubName slug={inningsTotal?.club_slug} name={teamName} />
              </div>
              {won && <WinnerTag />}
            </div>
          </div>
        </div>
        {sideDidNotBat && (
          <div className="font-mono text-[11px] tracking-wide2 text-pb-faint shrink-0" data-testid="card-did-not-bat">DID NOT BAT</div>
        )}
        {score != null && (
          <div className="font-mono font-bold text-[22px] sm:text-[26px] pb-num leading-none shrink-0" style={{ color: won ? 'var(--pb-positive)' : 'var(--pb-accent)' }}>
            {score}
          </div>
        )}
      </div>

      {/* Batting table */}
      {(batted.length > 0 || dnb.length > 0) && (
        <div className="overflow-x-auto [&::-webkit-scrollbar]:hidden" style={{ scrollbarWidth: 'none' }}>
          <table className="w-full text-[13px]">
            <thead>
              <tr className="font-mono text-[10px] tracking-wide3 text-left bg-pb-surface2/30" style={{ color: 'var(--pb-faintest)' }}>
                <th className="font-medium py-2 pl-5 pr-3">BATTER</th>
                <th className="font-medium py-2 pr-3 text-left max-sm:hidden">DISMISSAL</th>
                <th className="font-medium py-2 px-3 text-right w-12" style={{ color: 'var(--pb-accent)' }}>R</th>
                <th className="font-medium py-2 px-2 text-right w-10">B</th>
                <th className="font-medium py-2 px-2 text-right w-8 max-md:hidden">4s</th>
                <th className="font-medium py-2 pr-4 text-right w-8 max-md:hidden">6s</th>
              </tr>
            </thead>
            <tbody>
              {batted.map((row, i) => (
                <tr key={i} className={`${i ? 'pb-hairline-t' : ''} hover:bg-pb-surface2`}>
                  <td className="py-2 pl-5 pr-3 whitespace-nowrap">
                    {row.player_id
                      ? <Link to={`/players/${row.player_id}`} className="text-pb-text font-semibold hover:text-pb-accent transition-colors">{fmtName(row.player_name) || '—'}</Link>
                      : <span className="text-pb-text font-semibold">{fmtName(row.player_name) || '—'}</span>
                    }
                    {row.is_fill_in && <FillInBadge />}
                    {canManage && <ClaimButton row={row} onClaim={onClaim} />}
                  </td>
                  <td className="py-2 pr-5 font-mono text-[12px] whitespace-nowrap max-sm:hidden" style={{ color: 'var(--pb-faint)' }}>
                    {row.not_out ? 'not out' : fmtDismissal(row.dismissal_type, row.caught_behind)}
                    {row.dismissal_corrected && (
                      <span className="text-pb-faintest ml-1.5" title="Entered by the club from its scorebook">(club)</span>
                    )}
                  </td>
                  <td className="py-2 px-3 text-right w-12">
                    <span
                      className="font-mono font-bold text-[14px] pb-num"
                      style={{ color: row.runs >= 100 ? 'var(--pb-amber)' : row.runs >= 50 ? 'var(--pb-accent)' : undefined }}
                    >
                      {row.runs ?? '—'}
                    </span>
                    {row.not_out && <span className="text-pb-accent text-[11px]">*</span>}
                  </td>
                  <td className="py-2 px-2 font-mono text-[12px] text-pb-faint text-right w-10">{row.balls ?? '—'}</td>
                  <td className="py-2 px-2 font-mono text-[12px] text-right w-8 max-md:hidden" style={{ color: 'var(--pb-faint)' }}>{row.fours ?? '—'}</td>
                  <td className="py-2 pr-4 font-mono text-[12px] text-right w-8 max-md:hidden" style={{ color: 'var(--pb-faint)' }}>{row.sixes ?? '—'}</td>
                </tr>
              ))}
              {dnb.map((row, i) => (
                <tr key={`dnb-${i}`} className="pb-hairline-t hover:bg-pb-surface2">
                  <td className="py-2 pl-5 pr-3 whitespace-nowrap">
                    {row.player_id
                      ? <Link to={`/players/${row.player_id}`} className="text-pb-text font-semibold hover:text-pb-accent transition-colors">{fmtName(row.player_name) || '—'}</Link>
                      : <span className="text-pb-text font-semibold">{fmtName(row.player_name) || '—'}</span>
                    }
                    {row.is_fill_in && <FillInBadge />}
                    {canManage && <ClaimButton row={row} onClaim={onClaim} />}
                  </td>
                  <td className="py-2 pr-5 font-mono text-[12px] italic max-sm:hidden" style={{ color: 'var(--pb-faintest)' }}>did not bat</td>
                  <td className="py-2 px-3 font-mono text-[12px] text-pb-faintest text-right">—</td>
                  <td className="py-2 px-2 font-mono text-[12px] text-pb-faintest text-right">—</td>
                  <td className="py-2 px-2 font-mono text-[12px] text-pb-faintest text-right max-md:hidden">—</td>
                  <td className="py-2 pr-4 font-mono text-[12px] text-pb-faintest text-right max-md:hidden">—</td>
                </tr>
              ))}
            </tbody>
            {!sideDidNotBat && <tfoot>
              {((extras != null && extras > 0) || onEditExtras) && (
                <tr className="pb-hairline-t" data-testid="extras-row">
                  <td className="py-1.5 pl-5 pr-3 font-mono text-[11px] text-pb-faint" colSpan={2}>
                    Extras
                    {extrasStr && <span className="text-pb-faintest ml-1.5">{extrasStr}</span>}
                    {inningsTotal?.extras_corrected && (
                      <span className="text-pb-faintest ml-1.5" title="Entered by the club from its scorebook">(club figure)</span>
                    )}
                    {onEditExtras && (
                      <button type="button" onClick={onEditExtras} data-testid="edit-extras" aria-label="Edit extras"
                        className="ml-2 font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-accent transition-colors">
                        EDIT
                      </button>
                    )}
                  </td>
                  <td className="py-1.5 px-3 font-mono text-[13px] text-pb-faint text-right">{extras ?? 0}</td>
                  <td colSpan={3} />
                </tr>
              )}
              <tr className="pb-hairline-t bg-pb-surface2/20">
                <td colSpan={2} className="py-2 pl-5 pr-3 align-middle">
                  <div className="font-mono text-[10px] tracking-wide2 text-pb-faint">BATTING TOTAL</div>
                  {oversDisplay && (
                    <div className="font-mono text-[10px] text-pb-faintest mt-0.5">
                      {oversDisplay} overs{runRate ? ` · RR ${runRate}` : ''}
                    </div>
                  )}
                </td>
                <td className="py-2 px-3 font-mono font-bold text-pb-text text-right pb-num">{score ?? '—'}</td>
                <td colSpan={3} />
              </tr>
            </tfoot>}
          </table>
        </div>
      )}

      {/* Bowling table — the OPPONENT's figures bowling at this team, nested
          in the same card so a team's whole showing (bat + bowl faced) reads
          together, rather than split into a separate row of cards. */}
      {bowling.length > 0 && (
        <>
          <div className="px-5 pt-3 pb-1.5 pb-hairline-t bg-pb-surface2/10">
            <span className="font-mono text-[9px] tracking-wide3 text-pb-faintest">
              {(opponentName || 'OPPONENT').toUpperCase()} BOWLING
            </span>
          </div>
          <div className="overflow-x-auto [&::-webkit-scrollbar]:hidden" style={{ scrollbarWidth: 'none' }}>
            <table className="w-full text-[13px]">
              <thead>
                <tr className="font-mono text-[10px] tracking-wide3 text-left bg-pb-surface2/30" style={{ color: 'var(--pb-faintest)' }}>
                  <th className="font-medium py-2 pl-5">BOWLER</th>
                  <th className="font-medium py-2 px-3 text-right" style={{ color: 'var(--pb-text)' }}>O</th>
                  <th className="font-medium py-2 px-3 text-right max-sm:hidden">M</th>
                  <th className="font-medium py-2 px-3 text-right" style={{ color: 'var(--pb-text)' }}>R</th>
                  <th className="font-medium py-2 px-3 text-right" style={{ color: 'var(--pb-accent)' }}>W</th>
                  <th className="font-medium py-2 px-3 text-right max-sm:hidden">ECON</th>
                  <th className="font-medium py-2 px-3 text-right max-md:hidden">WD</th>
                  <th className="font-medium py-2 pr-5 text-right max-md:hidden">NB</th>
                </tr>
              </thead>
              <tbody>
                {bowling.map((row, i) => (
                  <tr key={i} className={`${i ? 'pb-hairline-t' : ''} hover:bg-pb-surface2`}>
                    <td className="py-2 pl-5 whitespace-nowrap">
                      {row.player_id
                        ? <Link to={`/players/${row.player_id}`} className="text-pb-text font-semibold hover:text-pb-accent transition-colors">{fmtName(row.player_name) || '—'}</Link>
                        : <span className="text-pb-text font-semibold">{fmtName(row.player_name) || '—'}</span>
                      }
                      {row.is_fill_in && <FillInBadge />}
                      {row.player_id && hatTrickIds.includes(row.player_id) && (
                        <span data-testid="hat-trick-tag" className="ml-1.5 font-mono text-[9px] tracking-wide2 px-1.5 py-0.5 rounded"
                          style={{ color: 'var(--pb-amber)', border: '1px solid currentColor' }}>HAT-TRICK</span>
                      )}
                      {canManage && <ClaimButton row={row} onClaim={onClaim} />}
                    </td>
                    <td className="py-2 px-3 font-mono font-semibold text-[13px] text-right" style={{ color: 'var(--pb-text)' }}>{fmtOvers(row.overs)}</td>
                    <td className="py-2 px-3 font-mono text-[12px] text-right max-sm:hidden" style={{ color: 'var(--pb-faint)' }}>{row.maidens ?? 0}</td>
                    <td className="py-2 px-3 font-mono font-semibold text-[13px] text-right" style={{ color: 'var(--pb-text)' }}>{row.runs ?? '—'}</td>
                    <td className="py-2 px-3 text-right">
                      <span
                        className="font-mono font-bold text-[13px] pb-num"
                        style={{ color: row.wickets >= 5 ? 'var(--pb-amber)' : row.wickets >= 3 ? 'var(--pb-accent)' : 'var(--pb-text)' }}
                      >
                        {row.wickets ?? 0}
                      </span>
                    </td>
                    <td className="py-2 px-3 font-mono text-[12px] text-right max-sm:hidden" style={{ color: 'var(--pb-faint)' }}>
                      {row.economy != null ? Number(row.economy).toFixed(2) : '—'}
                    </td>
                    <td className="py-2 px-3 font-mono text-[12px] text-right max-md:hidden" style={{ color: 'var(--pb-faint)' }}>{row.wides ?? 0}</td>
                    <td className="py-2 pr-5 font-mono text-[12px] text-right max-md:hidden" style={{ color: 'var(--pb-faint)' }}>{row.no_balls ?? 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}

// A fielding line is a per-player TALLY, not a per-wicket record. A scorebook
// (and the archive imports built from one) says how many catches a player took
// in the match, never which batter each one dismissed, so the dismissal text on
// the card reads a bare "c". This is where those catches are read from.
//
// `catches` is meant to include keeper catches, but an imported row can carry
// its keeper catches in `catches_wk` alone, so the larger of the two is the
// total taken. Only the columns somebody actually has a figure in are drawn.
function FieldingSection({ fielding = [], fmtName = n => n }) {
  const rows = fielding
    .map(f => {
      const wk = f.catches_wk || 0
      return {
        ...f,
        wk,
        total: Math.max(f.catches || 0, wk),
        st: f.stumpings || 0,
        ro: f.run_outs || 0,
      }
    })
    .filter(f => f.total + f.st + f.ro > 0)
    .sort((a, b) => (b.total + b.st + b.ro) - (a.total + a.st + a.ro)
      || String(a.player_name || '').localeCompare(String(b.player_name || '')))
  if (!rows.length) return null
  const cols = [
    { key: 'total', label: 'CATCHES' },
    { key: 'wk', label: 'CT (WK)' },
    { key: 'st', label: 'STUMPINGS' },
    { key: 'ro', label: 'RUN OUTS' },
  ].filter(c => rows.some(r => r[c.key] > 0))
  return (
    <div data-testid="fielding-section" className="pb-card overflow-hidden mt-4">
      <div className="px-5 py-3 pb-hairline-b">
        <p className="font-mono text-[10px] tracking-wide3 text-pb-faint">FIELDING</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="font-mono text-[10px] tracking-wide2 text-pb-faint">
              <th className="text-left font-normal px-5 py-2">PLAYER</th>
              {cols.map(c => (
                <th key={c.key} className="text-right font-normal px-4 py-2">{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={`${r.player_id || r.player_name}-${i}`} className="pb-hairline-t">
                <td className="px-5 py-2 text-pb-text">
                  {r.player_id ? (
                    <Link to={`/players/${r.player_id}`} className="hover:text-pb-accent transition-colors">
                      {fmtName(r.player_name || '')}
                    </Link>
                  ) : (
                    <span>{fmtName(r.player_name || '')}</span>
                  )}
                </td>
                {cols.map(c => (
                  <td key={c.key} className="px-4 py-2 text-right font-mono pb-num text-pb-text">
                    {r[c.key] > 0 ? r[c.key] : <span className="text-pb-faintest">—</span>}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function FallOfWicketsSection({ fow = [], fmtName = n => n, inningsTotals = {}, onEdit = null }) {
  if (!fow.length && !onEdit) return null
  const byInnings = fow.reduce((acc, f) => {
    const k = f.innings_number; if (!acc[k]) acc[k] = []; acc[k].push(f); return acc
  }, {})
  return (
    <div className="pb-card p-5 mt-4">
      <div className="flex items-center justify-between gap-3 mb-3">
        <p className="font-mono text-[10px] tracking-wide3 text-pb-faint">FALL OF WICKETS</p>
        {onEdit && (
          <button type="button" onClick={onEdit}
            className="font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-accent transition-colors">
            {fow.length ? 'EDIT' : 'ADD'}
          </button>
        )}
      </div>
      {!fow.length && <p className="text-xs text-pb-faint">No fall of wickets was recorded for this match.</p>}
      {Object.entries(byInnings).map(([inn, items]) => {
        const wickets = (inningsTotals || {})[inn]?.wickets
        return (
        <div key={inn} className="mb-3 last:mb-0">
          {Object.keys(byInnings).length > 1 && (
            <p className="font-mono text-[10px] tracking-wide2 text-pb-faintest mb-2 uppercase">Innings {inn}</p>
          )}
          <div className="flex flex-wrap gap-2">
            {items.map((f, i) => (
              <div key={i} className="bg-pb-surface border pb-hairline rounded px-2.5 py-1 text-xs">
                <span className="font-mono font-bold pb-num" style={{ color: 'var(--pb-accent)' }}>{f.score_at_fall ?? '?'}</span>
                <span className="text-pb-faint mx-1">-</span>
                <span className="font-mono text-pb-text">{f.wicket_number}</span>
                {f.player_name && (
                  f.player_id ? (
                    <Link to={`/players/${f.player_id}`} className="text-pb-faint ml-1.5 hover:text-pb-accent transition-colors">
                      {fmtName(f.player_name)}
                    </Link>
                  ) : (
                    <span className="text-pb-faint ml-1.5">{fmtName(f.player_name)}</span>
                  )
                )}
              </div>
            ))}
          </div>
          {wickets > items.length && (
            <p className="text-[11px] text-pb-faintest mt-2">
              {items.length} of {wickets} wickets recorded. Partnerships are only worked out for the wickets the figures settle.
            </p>
          )}
        </div>
        )
      })}
    </div>
  )
}

function PartnershipsSection({ partnerships = [], fmtName = n => n }) {
  if (!partnerships.length) return null
  const byInnings = partnerships.reduce((acc, p) => {
    const k = p.innings_number; if (!acc[k]) acc[k] = []; acc[k].push(p); return acc
  }, {})
  return (
    <div className="pb-card overflow-hidden mt-4">
      <div className="px-5 py-3 pb-hairline-b">
        <p className="font-mono text-[10px] tracking-wide3 text-pb-faint">PARTNERSHIPS</p>
      </div>
      {Object.entries(byInnings).map(([inn, items]) => (
        <div key={inn}>
          {Object.keys(byInnings).length > 1 && (
            <p className="font-mono text-[10px] tracking-wide2 text-pb-faintest px-5 pt-3 pb-1 uppercase">Innings {inn}</p>
          )}
          <div className="overflow-x-auto pb-scroll">
            <table className="w-full text-[13px]">
              <thead>
                <tr className="text-pb-faintest font-mono text-[10px] tracking-wide3 text-left bg-pb-surface2/30">
                  <th className="font-medium py-2.5 pl-5">WKT</th>
                  <th className="font-medium py-2.5">BATTERS</th>
                  <th className="font-medium py-2.5 pr-5 text-right" style={{ color: 'var(--pb-accent)' }}>RUNS</th>
                </tr>
              </thead>
              <tbody>
                {items.map((p, i) => (
                  <tr key={i} className={i ? 'pb-hairline-t' : ''}>
                    <td className="py-2 pl-5 font-mono text-pb-faint">{p.wicket_number}</td>
                    <td className="py-2 px-3 text-pb-dim text-xs">
                      <span className="flex flex-wrap gap-3">
                        {(p.batter1_name || p.batter1_id) && (
                          <span>
                            {p.batter1_id
                              ? <Link to={`/players/${p.batter1_id}`} className="hover:text-pb-accent transition-colors">{fmtName(p.batter1_name)}</Link>
                              : p.batter1_name
                                ? <span>{fmtName(p.batter1_name)}</span>
                                : <span className="text-pb-faintest italic">Unknown</span>}
                            {p.batter1_is_fill_in && <FillInBadge />}
                            {p.batter1_runs != null && <span className="text-pb-faint ml-1">({p.batter1_runs})</span>}
                          </span>
                        )}
                        {(p.batter2_name || p.batter2_id) && (
                          <span>
                            {p.batter2_id
                              ? <Link to={`/players/${p.batter2_id}`} className="hover:text-pb-accent transition-colors">{fmtName(p.batter2_name)}</Link>
                              : p.batter2_name
                                ? <span>{fmtName(p.batter2_name)}</span>
                                : <span className="text-pb-faintest italic">Unknown</span>}
                            {p.batter2_is_fill_in && <FillInBadge />}
                            {p.batter2_runs != null && <span className="text-pb-faint ml-1">({p.batter2_runs})</span>}
                          </span>
                        )}
                      </span>
                    </td>
                    <td className="py-2 pr-5 font-mono font-bold text-pb-text text-right pb-num"
                        title={p.is_unbroken ? 'Unbroken: no wicket ended this partnership' : undefined}>
                      {p.runs ?? '—'}{p.is_unbroken && p.runs != null ? '*' : ''}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  )
}

// Promote a scorecard fill-in into a real player: edit the name, optionally
// match it to an existing player (merges into them instead of creating a
// new row), and an optional free-text reference note — e.g. a pasted PlayHQ
// profile URL kept purely for the club's own record-keeping. That URL is NOT
// parsed or verified: PlayHQ's player pages are a client-rendered app with no
// documented public lookup API, so there's no reliable way to resolve it to
// a real identity automatically.
function ClaimFillInModal({ row, gameId, existingPlayers, onClose, onSaved }) {
  const [name, setName] = useState(row.player_name || '')
  const [query, setQuery] = useState('')
  const [matchedId, setMatchedId] = useState('')
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [err, setErr] = useState(null)
  // The claim went through but this game's figures were not stored: say why before closing.
  const [statsNote, setStatsNote] = useState(null)

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return []
    return (existingPlayers || [])
      .filter(p => (p.display_name || p.name || '').toLowerCase().includes(q))
      .slice(0, 8)
  }, [query, existingPlayers])

  const matchedPlayer = (existingPlayers || []).find(p => p.id === matchedId)

  async function save() {
    if (!name.trim()) { setErr('Name is required'); return }
    setSaving(true)
    setErr(null)
    try {
      const res = await api.claimFillIn({
        grassroots_participant_id: row.grassroots_participant_id,
        name: name.trim(),
        existing_player_id: matchedId || null,
        reference_note: note.trim() || null,
        // Stores this game's figures for them too, not just the player record.
        game_id: gameId || null,
      })
      if (res?.game_stats && !res.game_stats.stored) setStatsNote(res.game_stats.note)
      else onSaved()
    } catch (e) {
      setErr(e.message || 'Failed to claim this fill-in')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4" onClick={onClose}>
      <div className="pb-card w-full max-w-md p-5" onClick={e => e.stopPropagation()}>
        <p className="font-mono text-[10px] tracking-wide3 text-pb-faint mb-3">CLAIM FILL-IN</p>

        <label className="block font-mono text-[10px] text-pb-faintest mb-1">Name</label>
        <input
          value={name}
          onChange={e => setName(e.target.value)}
          className="w-full mb-3 px-3 py-2 rounded bg-pb-surface2 border border-pb-hairline text-sm text-pb-text"
        />

        <label className="block font-mono text-[10px] text-pb-faintest mb-1">
          Is this actually an existing player? (optional)
        </label>
        {matchedPlayer ? (
          <div className="flex items-center justify-between mb-3 px-3 py-2 rounded bg-pb-surface2 border border-pb-hairline text-sm">
            <span>{matchedPlayer.display_name || matchedPlayer.name}</span>
            <button type="button" onClick={() => { setMatchedId(''); setQuery('') }}
              className="font-mono text-[10px] text-pb-faint hover:text-pb-text">CLEAR</button>
          </div>
        ) : (
          <div className="relative mb-3">
            <input
              value={query}
              onChange={e => setQuery(e.target.value)}
              placeholder="Search players…"
              className="w-full px-3 py-2 rounded bg-pb-surface2 border border-pb-hairline text-sm text-pb-text"
            />
            {matches.length > 0 && (
              <div className="absolute z-10 top-full left-0 right-0 mt-1 pb-card overflow-hidden max-h-48 overflow-y-auto">
                {matches.map(p => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => { setMatchedId(p.id); setQuery('') }}
                    className="block w-full text-left px-3 py-2 text-sm hover:bg-pb-surface2"
                  >
                    {p.display_name || p.name}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        <label className="block font-mono text-[10px] text-pb-faintest mb-1">
          Reference note (optional — e.g. a pasted PlayHQ profile link, for your own records only)
        </label>
        <textarea
          value={note}
          onChange={e => setNote(e.target.value)}
          rows={2}
          className="w-full mb-3 px-3 py-2 rounded bg-pb-surface2 border border-pb-hairline text-sm text-pb-text"
        />

        {err && <p className="text-pb-red text-xs mb-3">{err}</p>}
        {statsNote && (
          <p className="text-xs text-pb-dim mb-3" data-testid="claim-stats-note">
            Player saved. {statsNote}
          </p>
        )}

        {statsNote ? (
          <div className="flex justify-end">
            <button type="button" onClick={onSaved}
              className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 font-semibold"
              style={{ background: 'var(--pb-accent)', color: 'var(--pb-on-accent)' }}>
              DONE
            </button>
          </div>
        ) : (
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose}
            className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text">
            CANCEL
          </button>
          <button type="button" onClick={save} disabled={saving}
            className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 font-semibold disabled:opacity-50"
            style={{ background: 'var(--pb-accent)', color: 'var(--pb-on-accent)' }}>
            {saving ? 'SAVING…' : matchedId ? 'MERGE INTO PLAYER' : 'CREATE PLAYER'}
          </button>
        </div>
        )}
      </div>
    </div>
  )
}

export default function MatchScorecard() {
  const { gameId } = useParams()
  const [searchParams] = useSearchParams()
  const orgId = searchParams.get('org')
  const navigate = useNavigate()
  const [game, setGame] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [orgData, setOrgData] = useState(null)
  const fmtName = useNameFormat(orgData)
  const { hasCapability, user } = useAuth()
  const canManage = hasCapability(CAP.MANAGE_PLAYERS)
  // Typing the fall of wickets Cricket Australia is missing: a synced match only (an uploaded card is
  // edited from Manual entries).
  const canEditFow = hasCapability(CAP.MANAGE_MANUAL_ENTRIES)
  const [editingFow, setEditingFow] = useState(false)
  const [editingExtras, setEditingExtras] = useState(false)
  const [editingDismissals, setEditingDismissals] = useState(false)
  const [notPlayedKey, setNotPlayedKey] = useState(0)
  const [premiersKey, setPremiersKey] = useState(0)
  const [claimTarget, setClaimTarget] = useState(null)
  const [existingPlayers, setExistingPlayers] = useState([])
  const side = () => orgId || readClubSlug() || user?.club_id || undefined

  useEffect(() => {
    // Always DB-first → Grassroots fallback for live/unsynced (api.getScorecard);
    // the old PlayHQ Partner path (when ?org was present) is retired. ?org is
    // still read below purely for club name-formatting.
    // Whose side to read the match from: the club in the link, else the club the
    // visitor was last browsing. The server only honours it for a club that
    // played in the game, so a stale one is ignored rather than trusted.
    // A signed-in club member who came from neither (an admin screen remembers no club) reads it
    // from their own club's side: a shared fixture is otherwise read from whichever club synced it
    // first, and that club's side shows none of this club's own corrections or hat-tricks.
    api.getScorecard(gameId, side())
      .then(setGame)
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }, [gameId, user?.club_id])

  // The owning club: from the scorecard payload itself when the game is ours
  // in the DB, else the legacy ?org= param some links still carry. Drives name
  // formatting AND the club's white-label theme (colours + fonts) — scorecard
  // links rarely carry ?org=, so without the payload id this page always wore
  // the default BetterStats look even for a fully-themed club.
  const effectiveOrgId = game?.organisation_id || orgId
  useEffect(() => {
    if (effectiveOrgId) api.getOrg(effectiveOrgId).then(setOrgData).catch(() => {})
  }, [effectiveOrgId])
  useClubTheme(orgData)
  // The scorecard URL carries no club slug, so tell the sponsor list which club this is.
  useEffect(() => { rememberClubSlug(orgData?.slug) }, [orgData?.slug])

  useEffect(() => {
    // Only a club admin can even open the claim modal, and the roster list is
    // only needed once they do — skip the fetch entirely otherwise.
    if (canManage) api.adminListPlayers().then(setExistingPlayers).catch(() => {})
  }, [canManage])

  if (loading) return <PbSpinner message="Loading scorecard…" />
  if (error) return (
    <div className="min-h-screen bg-pb-bg text-pb-text flex items-center justify-center">
      <p className="text-pb-red font-mono text-sm">Error: {error}</p>
    </div>
  )
  if (!game) return null

  const inningsNums = [...new Set([
    ...(game.batting || []).map(r => r.innings_number || 1),
    ...(game.bowling || []).map(r => r.innings_number || 1),
    ...(game.opp_batting || []).map(r => r.innings_number || 1),
    ...(game.opp_bowling || []).map(r => r.innings_number || 1),
    // Include innings that exist only as a recorded total (a hand-entered
    // opposition innings with no itemised batters and no bowling rows of ours),
    // else its score would never render.
    ...Object.keys(game.innings_totals || {}).map(k => Number(k) || 1),
  ])].sort((a, b) => a - b)

  const orderKnown = game.innings_order_known !== false
  const innings = inningsNums.map(num => ({
    num,
    batting: [
      ...(game.batting || []).filter(r => (r.innings_number || 1) === num),
      ...(game.opp_batting || []).filter(r => (r.innings_number || 1) === num),
    ],
    bowling: [
      ...(game.bowling || []).filter(r => (r.innings_number || 1) === num),
      ...(game.opp_bowling || []).filter(r => (r.innings_number || 1) === num),
    ],
  }))

  // One card per innings the match actually had. A two-day game has four, and
  // taking only innings[0] and innings[1] here is what hid the second innings
  // of both sides — the backend has always returned all of them.
  // Never fall back to home_team/away_team by innings index — the away team bats
  // first as often as the home team does, so that guess is frequently backwards.
  const cards = innings.map((inn, i) => {
    const t = (game.innings_totals || {})[inn.num] || {}
    return {
      ...inn,
      total: t,
      battingTeam: t.batting_team || '',
      teamName: t.batting_team || `INNINGS ${i + 1}`,
      // Numbered only when the order is known: "Innings 1" is a claim about
      // who batted first that an imported scorebook cannot back.
      label: t.did_not_bat ? 'NO INNINGS' : (orderKnown ? `INNINGS ${i + 1}` : 'INNINGS'),
    }
  })
  const orderKnownNote = !orderKnown && cards.length > 1
  // Which of the two sides each card belongs to, by the same rule the header
  // uses, so the WON badge is decided once for the match and a team's two
  // innings can never disagree about it.
  const { a: cardsA, nameA, nameB } = splitSides(cards)
  const wonSide = winnerSide(game.winning_team, nameA, nameB)
  const opponentOf = c => (cardsA.includes(c) ? nameB : nameA)

  return (
    <div className="min-h-screen bg-pb-bg text-pb-text">
      <CardReviewBar gameId={gameId} />
      <main className="max-w-[1300px] mx-auto px-4 sm:px-6 py-6 sm:py-8">
        <button
          onClick={() => navigate(-1)}
          className="flex items-center gap-1.5 font-mono text-[11px] tracking-wide2 text-pb-faint hover:text-pb-text transition-colors mb-5"
        >
          ← BACK
        </button>

        <MatchHeader game={game} innings={innings} />

        {/* The club this card is read from left the match out of its players' stats (a friendly, a
            pre-season cup), and an admin of a club that played in it can exclude it or count it again. */}
        <MatchStatsExclusion
          gameId={gameId}
          excluded={!!game.stats_excluded}
          clubName={orgData?.name}
          adminClubName={user?.club_name}
          canEdit={canEditFow}
          onChanged={() => api.getScorecard(gameId, side()).then(setGame).catch(() => {})}
        />

        <PremiershipBanner gameId={gameId} orgId={effectiveOrgId} refreshKey={premiersKey} />
        <PremiersTick gameId={gameId} onChanged={() => setPremiersKey(k => k + 1)} />

        {/* A hidden (********) player the club linked to one of its players: an admin can show the name here. */}
        {canManage && !game.is_manual && (
          <HiddenFillInNames
            gameId={gameId}
            onChanged={() => api.getScorecard(gameId, side()).then(setGame).catch(() => {})}
          />
        )}

        {orderKnownNote && (
          <p data-testid="innings-order-note" className="-mt-2 mb-4 text-[12px] text-pb-dim">
            The scorebook this match came from records both innings but not which side batted first,
            so the innings are shown club first.
          </p>
        )}

        {innings.length === 0 ? (
          <Card>
            <div className="py-12 text-center text-pb-faint">No scorecard data available for this match.</div>
          </Card>
        ) : (
          <div className={`grid gap-4 ${cards.length > 1 ? 'grid-cols-1 lg:grid-cols-2' : 'grid-cols-1'}`}>
            {/* Each innings gets its own card: that side's batting, then —
                nested underneath — the opponent's bowling figures from bowling
                at them. Two columns, so a two-innings match reads as one
                column per team (innings 1 and 3 above each other, 2 and 4
                beside them). */}
            {cards.map(c => (
              <TeamCard
                key={c.num}
                label={c.label}
                teamName={c.teamName}
                opponentName={opponentOf(c)}
                won={!!wonSide && wonSide === (cardsA.includes(c) ? 'a' : 'b')}
                batting={c.batting}
                bowling={c.bowling}
                inningsTotal={c.total}
                fmtName={fmtName}
                canManage={canManage}
                onClaim={setClaimTarget}
                onEditExtras={canEditFow && !game.is_manual ? () => setEditingExtras(true) : null}
                hatTrickIds={game.hat_trick_player_ids || []}
              />
            ))}
          </div>
        )}

        {/* A how-out the synced card left blank or has wrong, typed from the club's scorebook. */}
        {canEditFow && !game.is_manual && innings.length > 0 && (
          <p className="mt-3 text-[12px] text-pb-dim" data-testid="edit-dismissals-line">
            How-out blank or wrong on the card?{' '}
            <button type="button" onClick={() => setEditingDismissals(true)} data-testid="edit-dismissals"
              className="font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-accent transition-colors">
              EDIT HOW OUT
            </button>
          </p>
        )}

        <FieldingSection fielding={game.fielding ?? []} fmtName={fmtName} />
        <HatTrickPanel
          gameId={gameId}
          onChanged={() => api.getScorecard(gameId, side()).then(setGame).catch(() => {})}
        />
        <FallOfWicketsSection
          fow={game.fall_of_wickets ?? []}
          fmtName={fmtName}
          inningsTotals={game.innings_totals}
          onEdit={canEditFow && !game.is_manual ? () => setEditingFow(true) : null}
        />
        <PartnershipsSection partnerships={game.partnerships ?? []} fmtName={fmtName} />
        <NotPlayedNote gameId={gameId} fmtName={fmtName} refreshKey={notPlayedKey} />
        {/* A club admin marks a player named for this match who did not play it (synced match only). */}
        {canEditFow && !game.is_manual && (
          <TeamListPanel gameId={gameId} onChanged={() => setNotPlayedKey(k => k + 1)} />
        )}
      </main>

      {editingFow && (
        <FallOfWicketsEditor
          gameId={gameId}
          onClose={() => setEditingFow(false)}
          onSaved={() => {
            setEditingFow(false)
            api.getScorecard(gameId, side()).then(setGame).catch(() => {})
          }}
        />
      )}

      {editingExtras && (
        <ExtrasEditor
          gameId={gameId}
          onClose={() => setEditingExtras(false)}
          onSaved={() => {
            setEditingExtras(false)
            api.getScorecard(gameId, side()).then(setGame).catch(() => {})
          }}
        />
      )}

      {editingDismissals && (
        <DismissalEditor
          gameId={gameId}
          onClose={() => setEditingDismissals(false)}
          onSaved={() => {
            setEditingDismissals(false)
            api.getScorecard(gameId, side()).then(setGame).catch(() => {})
          }}
        />
      )}

      {claimTarget && (
        <ClaimFillInModal
          row={claimTarget}
          gameId={gameId}
          existingPlayers={existingPlayers}
          onClose={() => setClaimTarget(null)}
          onSaved={() => {
            setClaimTarget(null)
            api.getScorecard(gameId, side()).then(setGame).catch(() => {})
          }}
        />
      )}
    </div>
  )
}
