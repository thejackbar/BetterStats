// Fixtures for the Design layouts (DL1 to DL30) and the Round Review layouts (RV1 to RV9), which had none,
// so check_text_fit.mjs never rendered them. Each reuses the data its kind already has in the other fixture
// files (a lineup, an announcement, a player of the match, a toss, a single result, a fixtures or results
// roundup, a milestone set, a team of the week) and adds what only it needs: standings and a round review.
import React from 'react'
import { pal, team, opponent, match, LOGO, PHOTO } from './base.jsx'
import { FIXTURES as LA } from './fix_lineup_a.jsx'
import { FIXTURES as AN } from './fix_announce.jsx'
import { FIXTURES as FX } from './fix_fixtures.jsx'
import { FIXTURES as RR } from './fix_results.jsx'
import { FIXTURES as RS } from './fix_results_single.jsx'
import { FIXTURES as EB } from './fix_events_b.jsx'
import { FIXTURES as TW } from './fix_totw.jsx'
import { MatchDayV, GamedayEcho, GameDayCard, SquadCollage, FinalScoreV, FixturesEcho, ResultsEcho, ColourPopSpotlight, ColourPopAnnounce } from '../../src/social/design-templates.jsx'
import { SignedStamp, QuoteCard, Birthday, SquadUpdate, Countdown, StatHero, CoinToss, BigNumber, TheOval, SplitFinal, NumberedList } from '../../src/social/design-templates-2.jsx'
import { DesignLadder, HeadToHead, StatLeaders } from '../../src/social/design-templates-3.jsx'
import { CleanMatchDay, CleanFinal, CleanSpotlight, CleanPlayerOfMatch, CleanFixtures, CleanResults } from '../../src/social/minimal-templates.jsx'
import { SquadCards } from '../../src/social/squad-cards-template.jsx'
import { ReviewWrap, ReviewPerformers, ReviewPlayer, ReviewMatch, ReviewResults, ReviewLeaders, ReviewMilestones, ReviewLadder, ReviewFixtures } from '../../src/social/round-review-templates.jsx'
void React

const lineup = LA.T1[1]
const announce = AN.C1[1]
const motm = AN.C3[1]
const toss = AN.C2[1]
const single = RS.RS1[1]
const fixtures = FX.FX1[1]
const results = RR.RR1[1]
const ms = EB.MS1[1]
const totw = TW.TW1[1]
const heroes = lineup.players.slice(0, 7).map((p) => ({ ...p, photo: PHOTO, hero: PHOTO }))

const clubs = ['HOME CC', 'SOUTH PERTH', 'FREMANTLE MOSMAN PARK', 'SCARBOROUGH', 'WEST PERTH', 'CLAREMONT-NEDLANDS', 'MIDLAND-GUILDFORD', 'BAYSWATER-MORLEY']
const ladderRows = clubs.map((n, i) => ({
  rank: i + 1, team_name: n, is_club: i === 0, logo: LOGO,
  played: 9, won: 8 - i, lost: 1 + i, points: 48 - i * 6, cells: [9, 8 - i, 1 + i, 48 - i * 6],
}))
const standings = {
  status: 'ok', grade: 'PREMIER T20', view: 'LADDER', columns: ['P', 'W', 'L', 'PTS'], rows: ladderRows,
  us: ladderRows[0], them: ladderRows[2],
  leaders: {
    status: 'ok', title: 'RUN SCORERS', unit: 'RUNS', scope: '2025/26 · PREMIER T20',
    rows: ['T. FOX-DEAN', 'I. WIJESINGHE', 'K. VERDONK', 'R. VAN DER MERWE', 'A. MANDOLE'].map((name, i) => ({ name, value: String(512 - i * 61), sub: `${9 - i} INN · AVG ${(64 - i * 5).toFixed(2)} · HS ${121 - i * 9}`, photo: PHOTO })),
  },
}

const perf = (i) => ({ name: ['Tom Fox-Dean', 'Isuru Wijesinghe', 'Kurt Verdonk', 'Ruan van der Merwe'][i % 4], team: '1ST GRADE', opp: 'SOUTH PERTH', comp: 'PREMIER T20', logo: LOGO })
const review = {
  round: 'ROUND 9', date: 'SAT 12 DEC', comps: 'PREMIER T20 · ONE DAY GRADE 3', title: 'ROUND 9 WRAP', cta: 'FULL SCORES IN THE APP',
  headlines: ['1st Grade chase down 245 with four overs to spare', 'Fox-Dean 121 off 98', 'Women win their fourth straight'],
  scores: Array.from({ length: 6 }, (_, i) => ({ ...perf(i), figure: `${121 - i * 14}${i % 2 ? '*' : ''} (${98 - i * 9})` })),
  bowling: Array.from({ length: 6 }, (_, i) => ({ ...perf(i + 1), figure: `${5 - (i % 4)}/${22 + i * 4}` })),
  potr: { first: 'Tom', last: 'Fox-Dean', name: 'Tom Fox-Dean', team: '1ST GRADE', opp: 'SOUTH PERTH', comp: 'PREMIER T20', line: '121 (98) · 2/27', logo: LOGO, key: 'p1' },
  ahead: [{ comp: 'PREMIER T20', home: 'HOME CC', away: 'FREMANTLE MOSMAN PARK', homeRank: 1, awayRank: 3, homeLogo: LOGO, awayLogo: LOGO, when: 'Sat 19 Dec 12:30 PM', venue: 'JOHN McMILLAN PARK, APPLECROSS' }],
  results: Array.from({ length: 6 }, (_, i) => ({ comp: ['PREMIER T20', 'ONE DAY GRADE 3', 'ONE DAY GRADE 6 BLACK'][i % 3], home: 'HOME CC', away: clubs[i + 1], homeScore: `${245 - i * 12}/${4 + (i % 5)}`, awayScore: `${231 - i * 10}/10`, homeLogo: LOGO, awayLogo: LOGO, winner: i % 3 ? 'home' : 'away', margin: i % 3 ? `BY ${14 + i} RUNS` : 'BY 4 WICKETS' })),
  board: { key: 'runs', label: 'Most runs', rows: standings.leaders.rows.map((r) => ({ name: r.name, club: 'HOME CC', logo: LOGO, value: r.value, sub: r.sub })) },
  milestones: Array.from({ length: 4 }, (_, i) => ({ name: perf(i).name, club: 'HOME CC', detail: '1ST GRADE V SOUTH PERTH', title: ['1,000 CAREER RUNS', '100 WICKETS', '50 GAMES', 'MAIDEN HUNDRED'][i], scope: 'club', stat: 'runs', logo: LOGO })),
  ladder: { comp: 'PREMIER T20', rows: ladderRows.map((r) => ({ rank: r.rank, team: r.team_name, logo: LOGO, played: r.played, won: r.won, lost: r.lost, points: r.points })) },
  fixtures: Array.from({ length: 6 }, (_, i) => ({ comp: 'PREMIER T20', home: 'HOME CC', away: clubs[i + 1], homeLogo: LOGO, awayLogo: LOGO, homeRank: '1st', awayRank: `${i + 2}th`, when: 'Sat 19 Dec 12:30 PM', venue: 'JOHN McMILLAN PARK', pick: i === 0, bye: false })),
  nextRound: 'ROUND 10',
}
const rv = { palette: pal, team, review }

export const FIXTURES = {
  DL1: [MatchDayV, { ...lineup, homeColour: '#c8102e', awayColour: '#1a4eb8' }],
  DL2: [GamedayEcho, lineup],
  DL8: [GameDayCard, lineup],
  DL9: [SquadCollage, { ...lineup, heroes }],
  // The collage rearranges for one to seven players: one fixture for each count.
  DL9n1: [SquadCollage, { ...lineup, heroes: heroes.slice(0, 1) }],
  DL9n2: [SquadCollage, { ...lineup, heroes: heroes.slice(0, 2) }],
  DL9n3: [SquadCollage, { ...lineup, heroes: heroes.slice(0, 3) }],
  DL9n4: [SquadCollage, { ...lineup, heroes: heroes.slice(0, 4) }],
  DL9n5: [SquadCollage, { ...lineup, heroes: heroes.slice(0, 5) }],
  DL9n6: [SquadCollage, { ...lineup, heroes: heroes.slice(0, 6) }],
  DL20: [NumberedList, lineup],
  DL24: [CleanMatchDay, lineup],
  // Shirt numbers on every card; a squad of thirteen (rows of 4, 3, 3, 3) and of fifteen (five a row on a square).
  DL30: [SquadCards, { ...lineup, clubColours: ['#741048', pal.accent], headline: '1ST XI', players: lineup.players.map((p, i) => ({ ...p, number: String([35, 33, 26, 34, 20, 19, 68, 1, 14, 22, 16, 7, 9, 4, 3][i]) })) }],
  DL30n13: [SquadCards, { ...lineup, players: Array.from({ length: 13 }, (_, i) => ({ ...lineup.players[i % lineup.players.length], _id: `y${i}` })) }],
  DL30n15: [SquadCards, { ...lineup, players: Array.from({ length: 15 }, (_, i) => ({ ...lineup.players[i % lineup.players.length], _id: `x${i}`, number: String(i + 1) })) }],
  DL6: [ColourPopSpotlight, motm],
  DL7: [ColourPopAnnounce, announce],
  DL10: [SignedStamp, announce],
  DL11: [QuoteCard, announce],
  DL12: [Birthday, announce],
  DL13: [SquadUpdate, announce],
  DL14: [Countdown, { ...announce, announcement: { ...announce.announcement, headline: '7', subheadline: 'DAYS TO GO' } }],
  DL15: [StatHero, motm],
  DL26: [CleanSpotlight, announce],
  DL27: [CleanPlayerOfMatch, motm],
  DL16: [CoinToss, toss],
  DL3: [FinalScoreV, single],
  DL19: [SplitFinal, single],
  DL25: [CleanFinal, single],
  DL4: [FixturesEcho, fixtures],
  DL28: [CleanFixtures, fixtures],
  DL5: [ResultsEcho, results],
  DL29: [CleanResults, results],
  DL21: [DesignLadder, { palette: pal, team, standings }],
  DL22: [HeadToHead, { palette: pal, team, opponent, match, standings }],
  DL23: [StatLeaders, { palette: pal, team, standings }],
  DL18: [TheOval, totw],
  DL17: [BigNumber, { palette: pal, team, milestones: ms.milestones || [], milestoneMeta: ms.meta || ms.milestoneMeta || {} }],
  RV1: [ReviewWrap, rv], RV2: [ReviewPerformers, rv], RV3: [ReviewPlayer, rv], RV4: [ReviewMatch, rv], RV5: [ReviewResults, rv],
  RV6: [ReviewLeaders, rv], RV7: [ReviewMilestones, rv], RV8: [ReviewLadder, rv], RV9: [ReviewFixtures, rv],
}
