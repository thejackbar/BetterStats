// The Mid Season Review carousel (SR1 to SR11). One season read, put through the editor's own seasonPost
// (seasonReviewPost.js) at ten rows a list, the most a club can ask for, so every list is at its fullest.
import React from 'react'
import { pal, club } from './base.jsx'
import { SEASON_COMPONENTS } from '../../src/social/season-review-templates.jsx'
import { seasonPost, LOOKS, SLIDES } from '../../src/social/seasonReviewPost.js'
void React

const NAMES = ['Sam Smith', 'Jo Jones', 'Alex Pemberton-Whitlock', 'Chris Ng', 'Dale Ray', 'Eli Moss', 'Finn Hart', 'Gus Lee', 'Hugo Park', 'Ian Bell', 'Jack Quinn', 'Kai Tran']
const pid = (i) => `p${i}`
const DATA = {
  period: { start: '2026-09-01', end: null, last: '2026-12-16', key: '2026-09-01:now', season_start: '2026-09-01' },
  grades: [
    { key: 'a', name: 'A Grade', played: 8, won: 6, lost: 2, drawn: 0, tied: 0, no_result: 0, form: ['W', 'W', 'L', 'W', 'W', 'W'], win_pct: 75 },
    { key: 'b', name: 'B Grade', played: 7, won: 3, lost: 3, drawn: 1, tied: 0, no_result: 0, form: ['L', 'W', 'D', 'L', 'W', 'W'], win_pct: 50 },
    { key: 'c', name: 'C Grade Saturday Turf Competition', played: 6, won: 1, lost: 5, drawn: 0, tied: 0, no_result: 0, form: ['L', 'L', 'W', 'L', 'L', 'L'], win_pct: 17 },
    { key: 'd', name: 'Under 15 Division 2', played: 6, won: 4, lost: 1, drawn: 0, tied: 0, no_result: 1, form: ['W', 'N', 'W', 'L', 'W', 'W'], win_pct: 80 },
  ],
  picked: [],
  club: { games: 27, won: 14, lost: 11, drawn: 1, tied: 0, no_result: 1, win_pct: 56, runs: 12345, fours: 1640, sixes: 188, fifties: 29, hundreds: 4, wickets: 390, maidens: 161, five_fors: 6, catches: 220, stumpings: 19, run_outs: 24 },
  batting: NAMES.map((n, i) => ({ player_id: pid(i), name: n, innings: 9, runs: 1020 - i * 70, not_outs: 1, hs: 154 - i * 7, hs_not_out: i === 0, fours: 40, sixes: 6, fifties: 2, hundreds: 1, ducks: 0, average: 127.5 - i * 6, strike_rate: 101.2 })),
  bowling: NAMES.map((n, i) => ({ player_id: pid(i), name: n, spells: 9, wickets: 34 - i * 2, runs: 300, balls: 400, maidens: 6, five_fors: 1, average: 8.82 + i, economy: 4.5, overs: '106.4', best: `${7 - (i % 4)}/110` })),
  fielding: NAMES.map((n, i) => ({ player_id: pid(i), name: n, catches: 18 - i, catches_wk: 0, stumpings: i === 2 ? 14 : 0, run_outs: 3, dismissals: 21 - i + (i === 2 ? 14 : 0) })),
  top_scores: NAMES.map((n, i) => ({ player_id: pid(i), name: n, runs: 154 - i * 8, balls: 121, not_out: i % 3 === 0, grade: 'A Grade', opp: 'Subiaco-Floreat 1st XI', date: '2026-11-07' })),
  best_bowling: NAMES.map((n, i) => ({ player_id: pid(i), name: n, wickets: 7 - Math.floor(i / 2), runs: 110 + i, overs: '10.0', grade: 'B Grade', opp: 'Gosnells 2nd XI', date: '2026-10-17' })),
  months: [{ month: '2026-09', games: 4, runs: 2100, wickets: 48 }, { month: '2026-10', games: 9, runs: 4400, wickets: 140 }, { month: '2026-11', games: 9, runs: 3900, wickets: 130 }, { month: '2026-12', games: 5, runs: 1945, wickets: 72 }],
  players: 41,
  milestones: NAMES.slice(0, 8).map((n, i) => ({ player_id: pid(i), name: n, type: ['runs', 'wickets', 'matches', 'catches'][i % 4], value: [5000, 250, 150, 100][i % 4], date: '2026-11-07' })),
}
const season = seasonPost(DATA, { headline: 'Top four in two grades and a hundred at Lathlain' }, { rows: 10 })
const team = { name: club.name, logo: club.logo, mono: club.mono }

// Every slide in its default look under its own id, and in each other look under
// `<id>~<look>` (SR4~podium), the second designs a club can pick under Data.
const base = Object.entries(SEASON_COMPONENTS).map(([id, C], i, all) =>
  [id, [C, { palette: pal, team, season, templateId: id, page: i, pages: all.length }]])
const alts = SLIDES.flatMap(sl => (LOOKS[sl.key] || []).slice(1).map(([look]) => {
  const C = SEASON_COMPONENTS[sl.id]
  const own = { ...season, slides: { ...season.slides, [sl.key]: { ...season.slides[sl.key], look } } }
  return [`${sl.id}~${look}`, [C, { palette: pal, team, season: own, templateId: sl.id, page: 0, pages: 11 }]]
}))
// A club with sixteen teams (Applecross, December 2026): every grade is on the slide, in both looks.
const SIXTEEN = ['2nd Grade', '4th Grade', '5th Grade', '6th Grade', '7th Grade', 'One Day Grade 3', 'One Day Grade 4',
  'One Day Grade 5', 'One Day Grade 6 Black', 'One Day Grade 6 Gold', 'PNM Floors Colts T20', 'PSWL South A', 'PSWL South B',
  'Twenty20 Div 1', 'Twenty20 Div 2', 'Twenty20 Div 3'].map((name, i) => ({
  key: `g${i}`, name, order: i + 1, played: 7 + (i % 3), won: i % 5, lost: 7 - (i % 5), drawn: 0, tied: 0, no_result: 0,
  form: ['W', 'L', 'L', 'W', 'L'], win_pct: Math.round(100 * (i % 5) / 7),
}))
const many = seasonPost({ ...DATA, grades: SIXTEEN }, { headline: '' }, { rows: 10 })
const grades16 = ['rings', 'table'].map((look) => {
  const own = { ...many, slides: { ...many.slides, grades: { ...many.slides.grades, look } } }
  return [`SR3~${look}~16`, [SEASON_COMPONENTS.SR3, { palette: pal, team, season: own, templateId: 'SR3', page: 2, pages: 11 }]]
})
export const FIXTURES = Object.fromEntries([...base, ...alts, ...grades16])
