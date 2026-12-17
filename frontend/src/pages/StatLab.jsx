import { useParams, useSearchParams, useNavigate, Link } from 'react-router-dom'
import { useState, useEffect, useCallback, useMemo, useRef } from 'react'
import { useClub } from '../hooks/useClub'
import { useClubData } from '../hooks/useClubData'
import { useClubTheme } from '../hooks/useClubTheme'
import { useAuth } from '../contexts/AuthContext'
import { api } from '../lib/api'
import { nameMatchesSearch } from '../lib/nameFormat'
import Dropdown from '../components/Dropdown'
import ClubInactive from './ClubInactive'
import ClubPinGate from './ClubPinGate'
import { Label, Card, Btn, PageHeader, PbSpinner } from '../lib/presskit'
import { fmt2, fmtCount, fmtOvers, formatSeason } from '../lib/cricketFormat'
import {
  GRADE_CATEGORIES, CATEGORY_LABELS, MATCH_FORMATS, FORMAT_LABELS, scopeNote,
} from '../lib/gradeCategories'
import { useSectionNames } from '../lib/sectionNames'

// ─── Static config ────────────────────────────────────────────────────────────

const TARGETS = [
  { key: 'player_career',    label: 'Player career',     shape: 'aggregate', dim: 'player' },
  { key: 'player_season',    label: 'Player season',     shape: 'aggregate', dim: 'player_season' },
  { key: 'player_grade',     label: 'Player by grade',   shape: 'aggregate', dim: 'player_grade' },
  { key: 'family_career',    label: 'Family career',     shape: 'aggregate', dim: 'family' },
  { key: 'family_season',    label: 'Family by season',  shape: 'aggregate', dim: 'family_season' },
  { key: 'family_grade',     label: 'Family by grade',   shape: 'aggregate', dim: 'family_grade' },
  { key: 'innings_list',     label: 'Innings list',      shape: 'list',      dim: 'innings' },
  { key: 'spell_list',       label: 'Bowling spells',    shape: 'list',      dim: 'spell' },
  { key: 'match_list',       label: 'Match list',        shape: 'list',      dim: 'match' },
  { key: 'team_innings_list', label: 'Team innings',     shape: 'list',      dim: 'team_innings' },
  { key: 'partnership_list', label: 'Partnerships',      shape: 'list',      dim: 'partnership' },
]

// What each tab is, and which filters mean anything for it. The tabs used to
// only swap the target underneath; the filter panel stayed identical, so half
// of it did nothing on half of them (a dismissal on a bowling spell, a player
// attribute on a match list, an opposition on a family career). Each entry is
// read straight off what the backend query for that target actually applies:
//   player  — the one-player picker (context.player_id)
//   attrs   — player attributes and the captain/keeper flags (player-level)
//   innings — dismissal and batting position (per-innings)
//   match   — 'all' match filters, 'season_scope' (season + grade/match type),
//             or 'scope' (grade/match type only — a family career has no games)
//   perPlayer — the "Per player" cap (context.per_player): at most N rows per
//             player, taken in the sort order (statlab.PER_PLAYER_TARGETS)
//   noCompetition — the report sums SEASON TOTALS, which belong to no grade and so to no
//             competition (a competition is a property of a grade). The Competition filter
//             is not offered and is dropped on switching to it: a pick would empty the
//             table rather than split it. Family by grade and the player targets answer it.
const TARGET_GUIDE = {
  player_career:     { blurb: 'One row per player, totalled across their whole career.', player: true,  attrs: true,  innings: true,  match: 'all' },
  player_season:     { blurb: 'One row per player per season, so you can find the best single seasons.', player: true,  attrs: true,  innings: true,  match: 'all', perPlayer: true },
  player_grade:      { blurb: 'One row per player per grade, to compare how someone went in each grade.', player: true,  attrs: true,  innings: true,  match: 'all', perPlayer: true },
  family_career:     { blurb: 'One row per family, adding up every member\'s career.', player: false, attrs: false, innings: false, match: 'scope', noCompetition: true },
  family_season:     { blurb: 'One row per family per season.', player: false, attrs: false, innings: false, match: 'season_scope', noCompetition: true },
  family_grade:      { blurb: 'One row per family per grade.', player: false, attrs: true,  innings: true,  match: 'all' },
  innings_list:      { blurb: 'Every individual batting innings, one row each.', player: true,  attrs: true,  innings: true,  match: 'all', perPlayer: true },
  spell_list:        { blurb: 'Every individual bowling spell, one row each.', player: true,  attrs: true,  innings: false, match: 'all', perPlayer: true, spells: true },
  match_list:        { blurb: 'Every club match, with both teams\' totals and the margin.', player: true,  attrs: false, innings: false, match: 'all' },
  team_innings_list: { blurb: 'Every team innings, ours and the opposition\'s.', player: false, attrs: false, innings: false, match: 'all' },
  partnership_list:  { blurb: 'Every partnership, one row per stand.', player: true,  attrs: false, innings: false, match: 'all' },
}
const FULL_GUIDE = { player: false, attrs: true, innings: true, match: 'all' }
// What the player picker's search box says for each target — the filter reads
// differently on a list of matches than on a list of careers.
const PLAYER_FILTER_HINT = {
  match_list: 'Only the matches this player played in.',
  partnership_list: 'Only stands this player was part of.',
}

const PLAYER_KEYS = ['player_id', 'player_name']
const ATTR_KEYS = ['captain_only', 'keeper_only', 'gender', 'overseas', 'player_role',
  'award_category', 'award_subcategory', 'award_name', 'office_bearer', 'family_id']
const INNINGS_KEYS = ['dismissals', 'dismissal', 'position_min', 'position_max']
const SCOPE_KEYS = ['categories', 'formats', 'competitions']
const SEASON_KEYS = ['season_ids', 'season_id']

// Drop the context a target cannot use, so switching tabs never leaves a
// hidden filter scoping the results (or a chip naming one that does nothing).
function pruneContext(ctx, guide, derived = null) {
  const out = { ...(ctx || {}) }
  const drop = (keys) => keys.forEach(k => { delete out[k] })
  if (derived !== 'bowler_fielder_dismissals') drop(['fielder_role'])
  if (derived !== 'win_rate_together') drop(['min_games'])
  if (derived || !guide.perPlayer) drop(['per_player'])
  if (!guide.player) drop(PLAYER_KEYS)
  if (!guide.spells) drop(['plausible_only'])
  if (!guide.attrs) drop(ATTR_KEYS)
  if (!guide.innings) drop(INNINGS_KEYS)
  if (guide.noCompetition) drop(['competitions'])
  if (guide.match !== 'all') {
    const keep = new Set([...SCOPE_KEYS, ...(guide.match === 'season_scope' ? SEASON_KEYS : []),
      ...PLAYER_KEYS, ...ATTR_KEYS, ...INNINGS_KEYS])
    Object.keys(out).forEach(k => { if (!keep.has(k)) delete out[k] })
  }
  return out
}

// Keep only the filter rows the new target has the field for.
function pruneTree(node, valid) {
  if (!node) return node
  if (node.type === 'leaf') return (!node.field || valid.has(node.field)) ? node : null
  return { ...node, clauses: (node.clauses || []).map(c => pruneTree(c, valid)).filter(Boolean) }
}

// Display labels for every metric. `label` is the full name shown in the
// query builder (pickers, sort menus, filter chips). `short` is an optional
// abbreviation used in tight spots like results-table column headers.
const METRIC_LABELS = {
  matches: { label: 'Matches', short: 'M', decimal: false },
  seasons_played: { label: 'Seasons Played', short: 'Seasons', decimal: false },
  batting_innings: { label: 'Batting Innings', short: 'Inns', decimal: false },
  runs: { label: 'Runs', short: 'Runs', decimal: false },
  not_outs: { label: 'Not Outs', short: 'NO', decimal: false },
  balls_faced: { label: 'Balls Faced', short: 'Balls', decimal: false },
  batting_average: { label: 'Batting Average', short: 'Avg', decimal: true },
  batting_strike_rate: { label: 'Batting Strike Rate', short: 'SR', decimal: true },
  high_score: { label: 'High Score', short: 'HS', decimal: false },
  fifties: { label: 'Fifties', short: '50s', decimal: false },
  hundreds: { label: 'Hundreds', short: '100s', decimal: false },
  ducks: { label: 'Ducks', short: 'Ducks', decimal: false },
  fours: { label: 'Fours', short: '4s', decimal: false },
  sixes: { label: 'Sixes', short: '6s', decimal: false },
  bowling_innings: { label: 'Bowling Spells', short: 'Spells', decimal: false },
  wickets: { label: 'Wickets', short: 'Wkts', decimal: false },
  overs: { label: 'Overs', short: 'Overs', decimal: true },
  runs_conceded: { label: 'Runs Conceded', short: 'R Conc', decimal: false },
  bowling_average: { label: 'Bowling Average', short: 'Bowl Avg', decimal: true },
  bowling_economy: { label: 'Economy Rate', short: 'Econ', decimal: true },
  bowling_strike_rate: { label: 'Bowling Strike Rate', short: 'Bowl SR', decimal: true },
  five_wicket_innings: { label: 'Five-Wicket Innings', short: '5w', decimal: false },
  maidens: { label: 'Maidens', short: 'Mdns', decimal: false },
  best_bowling_wickets: { label: 'Best Bowling (Wickets)', short: 'BBW', decimal: false },
  catches: { label: 'Catches', short: 'Ct', decimal: false },
  catches_wk: { label: 'WK Catches', short: 'Ct (wk)', decimal: false },
  catches_non_wk: { label: 'Catches (outfield)', short: 'Ct (of)', decimal: false },
  run_outs: { label: 'Run Outs', short: 'RO', decimal: false },
  stumpings: { label: 'Stumpings', short: 'St', decimal: false },
  balls: { label: 'Balls Faced', short: 'Balls', decimal: false },
  strike_rate: { label: 'Strike Rate', short: 'SR', decimal: true },
  batting_position: { label: 'Batting Position', short: 'Pos', decimal: false },
  innings_number: { label: 'Innings Number', short: 'Inn#', decimal: false },
  economy: { label: 'Economy Rate', short: 'Econ', decimal: true },
  wides: { label: 'Wides', short: 'Wd', decimal: false },
  no_balls: { label: 'No-Balls', short: 'NB', decimal: false },
  team_runs: { label: 'Team Runs (For)', short: 'For', decimal: false },
  team_wickets: { label: 'Team Wickets (For)', short: 'Wkts For', decimal: false },
  opp_runs: { label: 'Opposition Runs', short: 'Against', decimal: false },
  opp_wickets: { label: 'Opposition Wickets', short: 'Wkts Agst', decimal: false },
  margin_runs: { label: 'Win/Loss Margin (Runs)', short: 'Margin', decimal: false },
  wicket_number: { label: 'Wicket Number', short: 'Wkt #', decimal: false },
  batter1_runs: { label: 'Batter 1 Runs', short: 'B1 R', decimal: false },
  batter2_runs: { label: 'Batter 2 Runs', short: 'B2 R', decimal: false },
  member_count: { label: 'Members', short: 'Members', decimal: false },
  played_at: { label: 'Date', short: 'Date', decimal: false },
  match_runs: { label: 'Match Runs (Both Sides)', short: 'Match', decimal: false },
  target: { label: 'Target Chased', short: 'Target', decimal: false },
  is_chase: { label: 'Successful Chase (1 = yes)', short: 'Chase', decimal: false },
  is_defended: { label: 'Total Defended (1 = yes)', short: 'Defended', decimal: false },
  won: { label: 'Batting Side Won (1 = yes)', short: 'Won', decimal: false },
  won_by_runs: { label: 'Won By (Runs, batting first)', short: 'By runs', decimal: false },
  won_by_wickets: { label: 'Won By (Wickets, chasing)', short: 'By wkts', decimal: false },
}

const OPERATORS = [
  { key: 'gte', label: 'at least' },
  { key: 'gt',  label: 'more than' },
  { key: 'eq',  label: 'exactly' },
  { key: 'lte', label: 'at most' },
  { key: 'lt',  label: 'less than' },
  { key: 'ne',  label: 'not equal' },
]

const PRESET_GROUPS = [
  {
    key: 'popular', label: 'Popular', defaultOpen: true,
    items: [
      { type: 'preset', label: 'Top run aggregates',          target: 'player_career',    sortBy: 'runs',                sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Top run scores',              target: 'innings_list',     sortBy: 'runs',                sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Top batting averages',        target: 'player_career',    sortBy: 'batting_average',     sortDir: 'desc', filters: [{ field: 'batting_innings', op: 'gte', value: '20' }], context: {} },
      { type: 'preset', label: 'Top batting strike rates',    target: 'player_career',    sortBy: 'batting_strike_rate', sortDir: 'desc', filters: [{ field: 'balls_faced', op: 'gte', value: '500' }], context: {} },
      { type: 'preset', label: 'Most runs in a season',       target: 'player_season',    sortBy: 'runs',                sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Top partnerships',            target: 'partnership_list', sortBy: 'runs',                sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Top wicket takers',           target: 'player_career',    sortBy: 'wickets',             sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Best bowling in an innings',  target: 'spell_list',       sortBy: 'wickets',             sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Top bowling averages',        target: 'player_career',    sortBy: 'bowling_average',     sortDir: 'asc',  filters: [{ field: 'wickets', op: 'gte', value: '20' }], context: {} },
      { type: 'preset', label: 'Most wickets in a season',    target: 'player_season',    sortBy: 'wickets',             sortDir: 'desc', filters: [], context: {} },
      { type: 'derived', key: 'catches_stumpings',            label: 'Top catches & stumpings',  description: 'Combined catches + stumpings per player.' },
      { type: 'preset', label: 'Most matches played',         target: 'player_career',    sortBy: 'matches',             sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Top all-rounders',            target: 'player_career',    sortBy: 'runs',                sortDir: 'desc', filters: [{ field: 'runs', op: 'gte', value: '500' }, { field: 'wickets', op: 'gte', value: '50' }], context: {} },
    ],
  },
  {
    key: 'season', label: 'Season Honours', defaultOpen: false,
    items: [
      { type: 'preset', label: 'Top run aggregates by season',     target: 'player_season', sortBy: 'runs',            sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Top batting averages by season',   target: 'player_season', sortBy: 'batting_average', sortDir: 'desc', filters: [{ field: 'batting_innings', op: 'gte', value: '10' }], context: {} },
      { type: 'preset', label: 'Top wicket aggregates by season',  target: 'player_season', sortBy: 'wickets',         sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Top bowling averages by season',   target: 'player_season', sortBy: 'bowling_average', sortDir: 'asc',  filters: [{ field: 'wickets', op: 'gte', value: '10' }], context: {} },
      { type: 'preset', label: 'Most matches in a season',         target: 'player_season', sortBy: 'matches',         sortDir: 'desc', filters: [], context: {} },
    ],
  },
  {
    key: 'families', label: 'Families', defaultOpen: false,
    items: [
      { type: 'preset', label: 'Most runs by family (career)',      target: 'family_career', sortBy: 'runs',     sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Most wickets by family (career)',   target: 'family_career', sortBy: 'wickets',  sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Most matches by family (career)',   target: 'family_career', sortBy: 'matches',  sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Most catches by family (career)',   target: 'family_career', sortBy: 'catches',  sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Family runs by season',             target: 'family_season', sortBy: 'runs',     sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Family wickets by season',          target: 'family_season', sortBy: 'wickets',  sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Family matches by season',          target: 'family_season', sortBy: 'matches',  sortDir: 'desc', filters: [], context: {} },
      { type: 'derived', key: 'family_partnerships',               label: 'Partnerships by family members', description: 'Every partnership between two members of the same family, biggest first.' },
    ],
  },
  {
    key: 'batting', label: 'Batting', defaultOpen: false,
    items: [
      // Aggregates
      { type: 'preset', label: 'Top run aggregates',           target: 'player_career', sortBy: 'runs',                sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Top run scores',               target: 'innings_list',  sortBy: 'runs',                sortDir: 'desc', filters: [], context: {} },
      { type: 'derived', key: 'top_scores_by_position',        label: 'Top run scores by batting position', description: 'Best individual score at each position 1-11.' },
      { type: 'preset', label: 'Top batting averages',         target: 'player_career', sortBy: 'batting_average',     sortDir: 'desc', filters: [{ field: 'batting_innings', op: 'gte', value: '20' }], context: {} },
      { type: 'preset', label: 'Top batting average in a season', target: 'player_season', sortBy: 'batting_average',  sortDir: 'desc', filters: [{ field: 'batting_innings', op: 'gte', value: '10' }], context: {} },
      { type: 'preset', label: 'Top batting strike rates',     target: 'player_career', sortBy: 'batting_strike_rate', sortDir: 'desc', filters: [{ field: 'balls_faced', op: 'gte', value: '500' }], context: {} },
      { type: 'derived', key: 'most_runs_in_match',            label: 'Most runs in a match', description: 'Highest combined runs by one batter in a single match.' },
      { type: 'derived', key: 'most_boundaries_in_match',      label: 'Most boundaries in a match', description: 'Most 4s + 6s by one batter in a match.' },
      // Sixes
      { type: 'preset', label: 'Most sixes (career)',          target: 'player_career', sortBy: 'sixes',              sortDir: 'desc', filters: [{ field: 'sixes', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'Most sixes in an innings',     target: 'innings_list',  sortBy: 'sixes',              sortDir: 'desc', filters: [{ field: 'sixes', op: 'gte', value: '1' }], context: {} },
      { type: 'derived', key: 'most_sixes_in_match',           label: 'Most sixes in a match', description: 'Most sixes by one batter across both innings.' },
      { type: 'preset', label: 'Most sixes in a season',       target: 'player_season', sortBy: 'sixes',              sortDir: 'desc', filters: [], context: {} },
      // Fours
      { type: 'preset', label: 'Most fours (career)',          target: 'player_career', sortBy: 'fours',              sortDir: 'desc', filters: [{ field: 'fours', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'Most fours in an innings',     target: 'innings_list',  sortBy: 'fours',              sortDir: 'desc', filters: [{ field: 'fours', op: 'gte', value: '1' }], context: {} },
      { type: 'derived', key: 'most_fours_in_match',           label: 'Most fours in a match', description: 'Most fours by one batter across both innings.' },
      { type: 'preset', label: 'Most fours in a season',       target: 'player_season', sortBy: 'fours',              sortDir: 'desc', filters: [], context: {} },
      // Ducks
      { type: 'preset', label: 'Most ducks (career)',          target: 'player_career', sortBy: 'ducks',              sortDir: 'desc', filters: [{ field: 'ducks', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'Most ducks in a season',       target: 'player_season', sortBy: 'ducks',              sortDir: 'desc', filters: [], context: {} },
      { type: 'derived', key: 'ducks_on_debut',                label: 'Ducks on debut',           description: 'Players whose debut innings was a duck.' },
      { type: 'derived', key: 'consecutive_ducks',             label: 'Most consecutive ducks',    description: 'Longest run of consecutive innings out for 0.' },
      { type: 'derived', key: 'consecutive_no_duck',           label: 'Most consecutive scores without a duck', description: 'Longest streak of innings without a duck.' },
      { type: 'derived', key: 'golden_ducks',                  label: 'Most golden ducks',         description: 'Out for 0 off 0 or 1 ball.' },
      { type: 'derived', key: 'duck_pairs',                    label: 'Duck pairs',                description: 'Ducks in both innings of the same match.' },
      // Scores ranges. The preset lists the innings themselves (one row per
      // innings); the derived report beside it counts them per player, which
      // is the "who gets stuck in the nineties" question rather than
      // "which innings ended there". Two different reports, so both are listed.
      { type: 'preset', label: 'Most 90s',                     target: 'innings_list',  sortBy: 'runs',                sortDir: 'desc', filters: [{ field: 'runs', op: 'gte', value: '90' }, { field: 'runs', op: 'lt', value: '100' }], context: {} },
      { type: 'derived', key: 'most_90s',                      label: 'Most innings in the 90s',  description: 'Per-player count of innings scored in the 90s.' },
      { type: 'preset', label: 'Most 40s',                     target: 'innings_list',  sortBy: 'runs',                sortDir: 'desc', filters: [{ field: 'runs', op: 'gte', value: '40' }, { field: 'runs', op: 'lt', value: '50' }], context: {} },
      { type: 'derived', key: 'most_40s',                      label: 'Most innings in the 40s',  description: 'Per-player count of innings scored in the 40s.' },
      // Hundreds
      { type: 'preset', label: 'Most hundreds (career)',       target: 'player_career', sortBy: 'hundreds',            sortDir: 'desc', filters: [{ field: 'hundreds', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'Most hundreds in a season',    target: 'player_season', sortBy: 'hundreds',            sortDir: 'desc', filters: [{ field: 'hundreds', op: 'gte', value: '1' }], context: {} },
      { type: 'derived', key: 'consecutive_hundreds',          label: 'Most consecutive hundreds',  description: 'Longest run of innings scoring 100+.' },
      { type: 'preset', label: 'Centurions',                   target: 'player_career', sortBy: 'hundreds',            sortDir: 'desc', filters: [{ field: 'hundreds', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'First hundred for each player', target: 'innings_list', sortBy: 'played_at',           sortDir: 'asc',  filters: [{ field: 'runs', op: 'gte', value: '100' }], context: { per_player: '1' } },
      { type: 'preset', label: 'Highest score for each player', target: 'innings_list', sortBy: 'runs',                sortDir: 'desc', filters: [], context: { per_player: '1' } },
      { type: 'derived', key: 'century_each_innings',          label: 'A century in each innings',  description: 'Players who scored 100+ in both innings of a match.' },
      { type: 'derived', key: 'century_and_duck',              label: 'Century and duck in same match', description: 'A 100 and a 0 in the same match.' },
      { type: 'derived', key: 'innings_without_century',       label: 'Most innings without a century', description: 'Players with most innings and no 100.' },
      { type: 'derived', key: 'consecutive_no_century',        label: 'Most consecutive scores without a century', description: 'Longest sub-100 streak.' },
      { type: 'derived', key: 'lowest_century_conversion',     label: 'Lowest century conversions', description: '50→100 conversion rate (5+ scores of 50+).' },
      // Fifties
      { type: 'preset', label: 'Most fifties (career)',        target: 'player_career', sortBy: 'fifties',             sortDir: 'desc', filters: [{ field: 'fifties', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'Most fifties in a season',     target: 'player_season', sortBy: 'fifties',             sortDir: 'desc', filters: [], context: {} },
      { type: 'derived', key: 'consecutive_fifties',           label: 'Most consecutive fifties',  description: 'Longest streak of innings scoring 50+.' },
      { type: 'derived', key: 'innings_per_fifty',             label: 'Top innings per fifty',     description: 'Lowest innings-per-50 ratio (most frequent 50+ scorer).' },
      { type: 'derived', key: 'top_scores_pct_innings',        label: 'Top run scores as % of innings', description: 'Individual scores as % of club innings total.' },
      // Other
      { type: 'preset', label: 'Top all-rounders',             target: 'player_career', sortBy: 'runs',                sortDir: 'desc', filters: [{ field: 'runs', op: 'gte', value: '500' }, { field: 'wickets', op: 'gte', value: '50' }], context: {} },
      { type: 'derived', key: 'opening_bat_and_bowl',          label: 'Opening batting and bowling in the same match', description: 'Opened batting AND bowled in innings 1.' },
      { type: 'derived', key: 'batting_on_debut',              label: 'Top batting on debut',      description: 'Best score in a player\'s first match.' },
      { type: 'preset', label: 'Most balls faced in an innings', target: 'innings_list', sortBy: 'balls',              sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Most balls faced for a duck',  target: 'innings_list',  sortBy: 'balls',               sortDir: 'desc', filters: [{ field: 'runs', op: 'eq', value: '0' }], context: { dismissal: '' } },
      { type: 'derived', key: 'carried_bat',                   label: 'Carrying the bat',           description: 'Openers not out when team was bowled out.' },
      { type: 'preset', label: 'Hundreds in losses',           target: 'innings_list',  sortBy: 'runs',                sortDir: 'desc', filters: [{ field: 'runs', op: 'gte', value: '100' }], context: { result: 'lost' } },
      { type: 'preset', label: 'Captain runs',                 target: 'player_career', sortBy: 'runs',                sortDir: 'desc', filters: [], context: { captain_only: true } },
      { type: 'preset', label: 'Finals run scorers',           target: 'player_career', sortBy: 'runs',                sortDir: 'desc', filters: [], context: { finals_only: true } },
      { type: 'derived', key: 'most_runs_first_n',             label: 'Most runs after X matches',  description: 'Who scored most in their first N matches (set N in Context).' },
      { type: 'derived', key: 'milestone_runs',                label: 'Fastest to milestone',       description: 'Who reached a runs milestone in fewest matches.' },
      // Not out / dismissal
      { type: 'preset', label: 'Highest not out count',        target: 'player_career', sortBy: 'not_outs',            sortDir: 'desc', filters: [{ field: 'not_outs', op: 'gte', value: '1' }], context: {} },
      { type: 'derived', key: 'dismissal_bowled',              label: 'Highest bowled count',       description: 'Players most often dismissed bowled.' },
      { type: 'derived', key: 'dismissal_caught',              label: 'Highest caught count',       description: 'Players most often dismissed caught.' },
      { type: 'derived', key: 'dismissal_caught_behind',       label: 'Highest caught-behind count', description: 'Players most often caught behind by the wicketkeeper.' },
      { type: 'derived', key: 'dismissal_lbw',                 label: 'Highest LBW count',          description: 'Players most often dismissed LBW.' },
      { type: 'derived', key: 'dismissal_run_out',             label: 'Highest run-out count',      description: 'Players most often run out.' },
      { type: 'derived', key: 'dismissal_stumped',             label: 'Highest stumped count',      description: 'Players most often stumped.' },
      { type: 'derived', key: 'unusual_dismissals',            label: 'Unusual dismissals',         description: 'Rare dismissals (hit wicket, retired, handled, etc.).' },
      { type: 'derived', key: 'caught_and_bowled',             label: 'Highest C&B count',          description: 'Most often caught & bowled by the same bowler.' },
      { type: 'derived', key: 'most_minutes_in_season',        label: 'Most batting minutes in a season', description: 'Most minutes at the crease over one season.' },
      // Collapses
      { type: 'derived', key: 'collapse_5w',                   label: '5-wicket batting collapses', description: '5 wickets fell within 30 runs.' },
      { type: 'derived', key: 'collapse_6w',                   label: '6-wicket batting collapses', description: '6 wickets fell within 40 runs.' },
      { type: 'derived', key: 'collapse_7w',                   label: '7-wicket batting collapses', description: '7 wickets fell within 50 runs.' },
      { type: 'derived', key: 'collapse_8w',                   label: '8-wicket batting collapses', description: '8 wickets fell within 60 runs.' },
      { type: 'derived', key: 'collapse_9w',                   label: '9-wicket batting collapses', description: '9 wickets fell within 70 runs.' },
      // On this day
      { type: 'preset', label: 'On this day — batting',        target: 'innings_list',  sortBy: 'runs',                sortDir: 'desc', filters: [], context: { on_this_day: true } },
    ],
  },
  {
    key: 'partnerships', label: 'Partnerships', defaultOpen: false,
    items: [
      { type: 'preset', label: 'Top partnerships',               target: 'partnership_list', sortBy: 'runs', sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Partnerships of 0',              target: 'partnership_list', sortBy: 'played_at', sortDir: 'desc', limit: 500, filters: [{ field: 'runs', op: 'eq', value: '0' }], context: {} },
      { type: 'derived', key: 'top_partnerships_by_wicket',      label: 'Top partnerships by wicket',  description: 'Best partnership at each wicket position.' },
      { type: 'derived', key: 'partnership_aggregates_pair',     label: 'Top partnership aggregates',  description: 'Total partnership runs per pair of batters.' },
      { type: 'derived', key: 'century_partnerships_pair',       label: 'Most century partnerships by pair', description: 'Count of 100+ partnerships per pair.' },
      { type: 'derived', key: 'best_partnership_pair',           label: 'Best partnership by pair',    description: 'Highest single partnership for each pair.' },
      { type: 'derived', key: 'opening_batting_pairs',           label: 'Opening batting pairs',       description: 'Pairs who shared the first-wicket stand, by number of stands.' },
      { type: 'preset', label: 'On this day — partnerships',     target: 'partnership_list', sortBy: 'runs', sortDir: 'desc', filters: [], context: { on_this_day: true } },
    ],
  },
  {
    key: 'teammates', label: 'Teammates & Pairs', defaultOpen: false,
    items: [
      { type: 'derived', key: 'games_together',            label: 'Most games played together', description: 'Pairs of players ranked by matches in the same side.' },
      { type: 'derived', key: 'win_rate_together',         label: 'Best win rate together',     description: 'Pairs ranked by the share of their matches the side won.' },
      { type: 'derived', key: 'bowler_fielder_dismissals', label: 'Bowler and fielder dismissals', description: 'Who takes the catches and stumpings off whose bowling. Filter to the wicketkeeper.' },
      { type: 'derived', key: 'opening_bowling_pairs',     label: 'Opening bowling pairs',      description: 'Pairs who took the new ball together.' },
      { type: 'derived', key: 'opening_batting_pairs',     label: 'Opening batting pairs',      description: 'Pairs who shared the first-wicket stand.' },
    ],
  },
  {
    key: 'bowling', label: 'Bowling', defaultOpen: false,
    items: [
      // Aggregates
      { type: 'preset', label: 'Top wicket takers',                target: 'player_career', sortBy: 'wickets',             sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Best bowling in an innings',       target: 'spell_list',    sortBy: 'wickets',             sortDir: 'desc', filters: [], context: {} },
      { type: 'derived', key: 'best_bowling_in_match',             label: 'Best bowling in a match',  description: 'Combined wickets across both innings of a match.' },
      { type: 'preset', label: 'Top bowling averages',             target: 'player_career', sortBy: 'bowling_average',     sortDir: 'asc',  filters: [{ field: 'wickets', op: 'gte', value: '20' }], context: {} },
      { type: 'preset', label: 'Top bowling average in a season',  target: 'player_season', sortBy: 'bowling_average',     sortDir: 'asc',  filters: [{ field: 'wickets', op: 'gte', value: '10' }], context: {} },
      { type: 'preset', label: 'Top economy rates',                target: 'player_career', sortBy: 'bowling_economy',     sortDir: 'asc',  filters: [{ field: 'overs', op: 'gte', value: '50' }], context: {} },
      { type: 'preset', label: 'Top bowling strike rates',         target: 'player_career', sortBy: 'bowling_strike_rate', sortDir: 'asc',  filters: [{ field: 'wickets', op: 'gte', value: '20' }], context: {} },
      { type: 'preset', label: 'Most wickets in a season',         target: 'player_season', sortBy: 'wickets',             sortDir: 'desc', filters: [], context: {} },
      // Five-wicket innings
      { type: 'preset', label: 'Most five-wicket innings',         target: 'player_career', sortBy: 'five_wicket_innings', sortDir: 'desc', filters: [{ field: 'five_wicket_innings', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'Most 5WI in a season',             target: 'player_season', sortBy: 'five_wicket_innings', sortDir: 'desc', filters: [], context: {} },
      { type: 'derived', key: 'consecutive_5wi',                   label: 'Most consecutive 5-wicket innings', description: 'Longest run of bowling spells with 5+ wickets.' },
      { type: 'preset', label: 'First five-for for each player',   target: 'spell_list',    sortBy: 'played_at',           sortDir: 'asc',  filters: [{ field: 'wickets', op: 'gte', value: '5' }], context: { per_player: '1' } },
      { type: 'derived', key: 'consecutive_innings_with_wicket',   label: 'Most consecutive innings taking a wicket', description: 'Longest bowling streak with 1+ wicket.' },
      // Debut
      { type: 'derived', key: 'bowling_on_debut',                  label: 'Best bowling on debut',     description: 'Best figures in a player\'s first spell.' },
      // Spells
      { type: 'preset', label: 'Most expensive bowling in an innings', target: 'spell_list', sortBy: 'runs',               sortDir: 'desc', filters: [{ field: 'overs', op: 'gte', value: '3' }], context: {} },
      { type: 'preset', label: 'Least expensive bowling in an innings', target: 'spell_list', sortBy: 'runs',              sortDir: 'asc',  filters: [{ field: 'overs', op: 'gte', value: '5' }], context: {} },
      { type: 'preset', label: 'Most wides in an innings',         target: 'spell_list',    sortBy: 'wides',               sortDir: 'desc', filters: [{ field: 'wides', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'Most no-balls in an innings',      target: 'spell_list',    sortBy: 'no_balls',            sortDir: 'desc', filters: [{ field: 'no_balls', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'Most overs in an innings',         target: 'spell_list',    sortBy: 'overs',               sortDir: 'desc', filters: [], context: {} },
      { type: 'derived', key: 'most_balls_bowled_match',           label: 'Most balls bowled in a match', description: 'Most deliveries by one bowler in a match.' },
      // Career extras
      { type: 'preset', label: 'Most wides bowled (career)',       target: 'player_career', sortBy: 'wides',               sortDir: 'desc', filters: [{ field: 'wides', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'Most no-balls bowled (career)',    target: 'player_career', sortBy: 'no_balls',            sortDir: 'desc', filters: [{ field: 'no_balls', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'Most maidens (career)',            target: 'player_career', sortBy: 'maidens',             sortDir: 'desc', filters: [], context: {} },
      // Special bowling reports
      { type: 'derived', key: 'hat_tricks',                        label: 'Hat tricks',                description: 'Ticked on a match page or typed in Admin → Awards.' },
      { type: 'derived', key: 'ducks_inflicted',                   label: 'Most ducks inflicted',      description: 'Bowlers who dismissed batters for 0 most often.' },
      { type: 'derived', key: 'golden_ducks_inflicted',            label: 'Most golden ducks inflicted', description: 'Bowlers who dismissed batters for 0 off 0–1 balls.' },
      // The batter's side of this ("Highest C&B count") is under Batting; this
      // is the bowler's, ranked by caught-and-bowled wickets taken.
      { type: 'derived', key: 'caught_and_bowled_bowler',           label: 'Highest C&B count (bowler)', description: 'Bowlers ranked by caught-and-bowled wickets taken.' },
      { type: 'derived', key: 'top_opening_bowlers',               label: 'Top opening bowlers by match count', description: 'Players who most often take the new ball.' },
      { type: 'derived', key: 'most_wickets_in_match',             label: 'Most wickets taken in a match', description: 'Most wickets by one bowler across both innings.' },
      { type: 'preset', label: 'On this day — bowling',            target: 'spell_list',    sortBy: 'wickets',             sortDir: 'desc', filters: [], context: { on_this_day: true } },
    ],
  },
  {
    key: 'fielding', label: 'Fielding & Keeping', defaultOpen: false,
    items: [
      { type: 'preset', label: 'Most catches (career)',     target: 'player_career', sortBy: 'catches',   sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Most catches in a season',  target: 'player_season', sortBy: 'catches',   sortDir: 'desc', filters: [], context: {} },
      { type: 'derived', key: 'most_catches_in_match',      label: 'Most catches in a match', description: 'Most catches by one fielder in a single match.' },
      { type: 'preset', label: 'Most outfield catches (career)', target: 'player_career', sortBy: 'catches_non_wk', sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Wicket-keeper catches',     target: 'player_career', sortBy: 'catches_wk', sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Most stumpings (career)',   target: 'player_career', sortBy: 'stumpings', sortDir: 'desc', filters: [{ field: 'stumpings', op: 'gte', value: '1' }], context: {} },
      { type: 'preset', label: 'Most stumpings in a season',target: 'player_season', sortBy: 'stumpings', sortDir: 'desc', filters: [{ field: 'stumpings', op: 'gte', value: '1' }], context: {} },
      { type: 'derived', key: 'most_stumpings_in_match',    label: 'Most stumpings in a match', description: 'Most stumpings by one keeper in a single match.' },
      { type: 'preset', label: 'Most run outs (career)',    target: 'player_career', sortBy: 'run_outs',  sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Most run outs in a season', target: 'player_season', sortBy: 'run_outs',  sortDir: 'desc', filters: [], context: {} },
      { type: 'derived', key: 'most_run_outs_in_match',     label: 'Most run outs in a match', description: 'Most run outs effected by one fielder in a single match.' },
      { type: 'derived', key: 'catches_stumpings',          label: 'Top catches & stumpings combined', description: 'Sum of catches + stumpings per player.' },
    ],
  },
  {
    key: 'match', label: 'Match', defaultOpen: false,
    items: [
      { type: 'derived', key: 'record_by_venue',                     label: 'Record by venue',            description: 'Wins, losses and draws at each ground. Type a venue to see one ground.' },
      { type: 'preset', label: 'Biggest successful chases',          target: 'team_innings_list', sortBy: 'target', sortDir: 'desc', filters: [{ field: 'is_ours', op: 'eq', value: '1' }, { field: 'is_chase', op: 'eq', value: '1' }], context: {} },
      { type: 'preset', label: 'Biggest chases against us',          target: 'team_innings_list', sortBy: 'target', sortDir: 'desc', filters: [{ field: 'is_ours', op: 'eq', value: '0' }, { field: 'is_chase', op: 'eq', value: '1' }], context: {} },
      { type: 'preset', label: 'Lowest totals we defended',          target: 'team_innings_list', sortBy: 'runs',   sortDir: 'asc',  filters: [{ field: 'is_ours', op: 'eq', value: '1' }, { field: 'is_defended', op: 'eq', value: '1' }, { field: 'runs', op: 'gt', value: '0' }], context: {} },
      { type: 'preset', label: 'Highest innings totals',   target: 'team_innings_list', sortBy: 'runs', sortDir: 'desc', filters: [{ field: 'is_ours', op: 'eq', value: '1' }], context: {} },
      { type: 'preset', label: 'Lowest all-out totals',    target: 'team_innings_list', sortBy: 'runs', sortDir: 'asc',  filters: [{ field: 'is_ours', op: 'eq', value: '1' }, { field: 'runs', op: 'gt', value: '0' }, { field: 'wickets', op: 'gte', value: '10' }], context: {} },
      { type: 'preset', label: 'Highest opposition totals',target: 'team_innings_list', sortBy: 'runs', sortDir: 'desc', filters: [{ field: 'is_ours', op: 'eq', value: '0' }], context: {} },
      { type: 'preset', label: 'Lowest opposition totals', target: 'team_innings_list', sortBy: 'runs', sortDir: 'asc',  filters: [{ field: 'is_ours', op: 'eq', value: '0' }, { field: 'runs', op: 'gt', value: '0' }, { field: 'wickets', op: 'gte', value: '10' }], context: {} },
      { type: 'preset', label: 'Most extras conceded',     target: 'team_innings_list', sortBy: 'extras', sortDir: 'desc', filters: [{ field: 'is_ours', op: 'eq', value: '0' }], context: {} },
      { type: 'preset', label: 'Lowest totals defended against us',  target: 'team_innings_list', sortBy: 'runs',   sortDir: 'asc',  filters: [{ field: 'is_ours', op: 'eq', value: '0' }, { field: 'is_defended', op: 'eq', value: '1' }, { field: 'runs', op: 'gt', value: '0' }], context: {} },
      { type: 'preset', label: 'Highest totals in a loss',           target: 'team_innings_list', sortBy: 'runs',   sortDir: 'desc', filters: [{ field: 'is_ours', op: 'eq', value: '1' }], context: { result: 'lost' } },
      { type: 'preset', label: 'Lowest totals in a win',             target: 'team_innings_list', sortBy: 'runs',   sortDir: 'asc',  filters: [{ field: 'is_ours', op: 'eq', value: '1' }, { field: 'runs', op: 'gt', value: '0' }], context: { result: 'won' } },
      { type: 'preset', label: 'Highest match totals',     target: 'match_list', sortBy: 'team_runs',    sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Highest-scoring matches (both sides)', target: 'match_list', sortBy: 'match_runs', sortDir: 'desc', filters: [], context: {} },
      { type: 'preset', label: 'Lowest-scoring matches (both sides)',  target: 'match_list', sortBy: 'match_runs', sortDir: 'asc',  filters: [{ field: 'team_runs', op: 'gt', value: '0' }, { field: 'opp_runs', op: 'gt', value: '0' }], context: {} },
      { type: 'preset', label: 'Biggest wins (Runs)', target: 'team_innings_list', sortBy: 'won_by_runs', sortDir: 'desc', filters: [{ field: 'is_ours', op: 'eq', value: '1' }, { field: 'won_by_runs', op: 'gt', value: '0' }], context: {} },
      { type: 'preset', label: 'Biggest wins (Wickets)', target: 'team_innings_list', sortBy: 'won_by_wickets', sortDir: 'desc', filters: [{ field: 'is_ours', op: 'eq', value: '1' }, { field: 'won_by_wickets', op: 'gt', value: '0' }], context: {} },
      { type: 'preset', label: 'Closest wins (Runs)',     target: 'team_innings_list', sortBy: 'won_by_runs',    sortDir: 'asc', filters: [{ field: 'is_ours', op: 'eq', value: '1' }, { field: 'won_by_runs', op: 'gt', value: '0' }], context: {} },
      { type: 'preset', label: 'Closest wins (Wickets)',  target: 'team_innings_list', sortBy: 'won_by_wickets', sortDir: 'asc', filters: [{ field: 'is_ours', op: 'eq', value: '1' }, { field: 'won_by_wickets', op: 'gt', value: '0' }], context: {} },
      { type: 'preset', label: 'Biggest defeats (Runs)', target: 'team_innings_list', sortBy: 'won_by_runs', sortDir: 'desc', filters: [{ field: 'is_ours', op: 'eq', value: '0' }, { field: 'won_by_runs', op: 'gt', value: '0' }], context: {} },
      { type: 'preset', label: 'Biggest defeats (Wickets)', target: 'team_innings_list', sortBy: 'won_by_wickets', sortDir: 'desc', filters: [{ field: 'is_ours', op: 'eq', value: '0' }, { field: 'won_by_wickets', op: 'gt', value: '0' }], context: {} },
      { type: 'preset', label: 'Finals',                   target: 'match_list', sortBy: 'played_at',   sortDir: 'desc', filters: [], context: { finals_only: true } },
    ],
  },
]

const RESULT_OPTIONS = [
  { value: '', label: 'Any result' },
  { value: 'won', label: 'Won' },
  { value: 'lost', label: 'Lost' },
  { value: 'drawn', label: 'Drawn' },
  { value: 'tied', label: 'Tied' },
]

const DISMISSAL_OPTIONS = [
  { value: '', label: 'Any dismissal' },
  { value: 'bowled', label: 'Bowled' },
  { value: 'caught', label: 'Caught' },
  { value: 'caught behind', label: 'Caught behind (wk)' },
  { value: 'lbw', label: 'LBW' },
  { value: 'run out', label: 'Run out' },
  { value: 'stumped', label: 'Stumped' },
  { value: 'hit wicket', label: 'Hit wicket' },
  { value: 'not out', label: 'Not out' },
]

// Columns to display per target shape. Match the keys to backend response keys.
const COLUMN_SETS = {
  player_career:    ['matches','batting_innings','runs','not_outs','batting_average','high_score','hundreds','fifties','ducks','wickets','bowling_average','bowling_economy','five_wicket_innings','catches','catches_wk','catches_non_wk','run_outs','stumpings'],
  player_season:    ['matches','batting_innings','runs','batting_average','high_score','hundreds','fifties','wickets','bowling_average','catches','catches_wk','catches_non_wk'],
  player_grade:     ['matches','batting_innings','runs','batting_average','high_score','hundreds','wickets','bowling_average','catches','catches_wk','catches_non_wk'],
  family_career:    ['member_count','matches','batting_innings','runs','batting_average','high_score','hundreds','fifties','ducks','wickets','bowling_average','five_wicket_innings','catches','catches_wk','catches_non_wk','run_outs','stumpings'],
  family_season:    ['member_count','matches','batting_innings','runs','batting_average','high_score','hundreds','wickets','bowling_average','catches','catches_wk','catches_non_wk'],
  family_grade:     ['member_count','matches','batting_innings','runs','batting_average','high_score','wickets','bowling_average','catches','catches_wk','catches_non_wk'],
  innings_list:     ['runs','balls','fours','sixes','strike_rate','batting_position'],
  spell_list:       ['overs','maidens','runs','wickets','economy'],
  match_list:       ['team_runs','team_wickets','opp_runs','opp_wickets','margin_runs','match_runs'],
  team_innings_list:['runs','wickets','target','won_by_runs','won_by_wickets','extras','innings_number'],
  partnership_list: ['runs','balls','wicket_number','batter1_runs','batter2_runs'],
}

// The career, season, grade and family tables lead with batting. A report
// ranked on a bowling or fielding figure ("Top wicket takers") swaps to the
// matching set so the columns describe what is being ranked, not 100s and
// ducks. The backend already returns every key below for each of these targets.
const BOWLING_KEYS = new Set([
  'bowling_innings','wickets','overs','maidens','runs_conceded','bowling_average',
  'bowling_economy','bowling_strike_rate','five_wicket_innings','best_bowling_wickets',
])
const FIELDING_KEYS = new Set(['catches','catches_wk','catches_non_wk','run_outs','stumpings'])
const BOWLING_COLUMN_SETS = {
  player_career: ['matches','bowling_innings','wickets','overs','maidens','runs_conceded','bowling_average','bowling_economy','bowling_strike_rate','five_wicket_innings'],
  player_season: ['matches','bowling_innings','wickets','overs','maidens','runs_conceded','bowling_average','bowling_economy','bowling_strike_rate','five_wicket_innings'],
  player_grade:  ['matches','bowling_innings','wickets','overs','maidens','runs_conceded','bowling_average','bowling_economy','bowling_strike_rate','five_wicket_innings'],
  family_career: ['member_count','matches','bowling_innings','wickets','overs','maidens','runs_conceded','bowling_average','bowling_economy','bowling_strike_rate','five_wicket_innings'],
  family_season: ['member_count','matches','bowling_innings','wickets','overs','maidens','runs_conceded','bowling_average','bowling_economy','bowling_strike_rate','five_wicket_innings'],
  family_grade:  ['member_count','matches','bowling_innings','wickets','overs','maidens','runs_conceded','bowling_average','bowling_economy','bowling_strike_rate','five_wicket_innings'],
}
const FIELDING_COLUMN_SETS = {
  player_career: ['matches','catches','catches_wk','catches_non_wk','run_outs','stumpings'],
  player_season: ['matches','catches','catches_wk','catches_non_wk','run_outs','stumpings'],
  player_grade:  ['matches','catches','catches_wk','catches_non_wk','run_outs','stumpings'],
  family_career: ['member_count','matches','catches','catches_wk','catches_non_wk','run_outs','stumpings'],
  family_season: ['member_count','matches','catches','catches_wk','catches_non_wk','run_outs','stumpings'],
  family_grade:  ['member_count','matches','catches','catches_wk','catches_non_wk','run_outs','stumpings'],
}

// Column keys for a target, led by the discipline the report is sorted on.
// Anything else (batting, matches, no sort) keeps the original batting-first set.
function columnSetFor(target, sortBy) {
  if (BOWLING_KEYS.has(sortBy) && BOWLING_COLUMN_SETS[target]) return BOWLING_COLUMN_SETS[target]
  if (FIELDING_KEYS.has(sortBy) && FIELDING_COLUMN_SETS[target]) return FIELDING_COLUMN_SETS[target]
  return COLUMN_SETS[target] || []
}

const CONTEXT_KEYS = [
  'season_id','season_ids','grade_id','grade_name','grade_names','opposition','venue','date_from','date_to',
  'min_year','max_year','finals_only','captain_only','keeper_only','result','results',
  'dismissal','dismissals','position_min','position_max',
  'first_n_matches','milestone_runs','on_this_day','per_player',
  'gender','overseas','player_role','award_category','award_subcategory','award_name','office_bearer',
  'family_id','categories','formats','competitions',
  // player_name rides along only so a shared link can say who it is; the
  // backend reads player_id and ignores the name.
  'player_id','player_name',
  'plausible_only',
]
// Context keys whose value is a list. Carried through the URL as a repeated
// param (?c_grade_names=1st+Grade&c_grade_names=3rd+Grade) rather than a
// comma-joined string — a grade name can contain a comma.
const CONTEXT_ARRAY_KEYS = new Set(['season_ids', 'grade_names', 'results', 'dismissals'])
const CONTEXT_BOOL_KEYS = new Set(['finals_only', 'captain_only', 'keeper_only', 'on_this_day', 'plausible_only'])

// Every filter whose values come from a known list is multi-select: the list
// key is what the picker writes, the single key is what it used to write and
// is still honoured, so a saved report or a shared link from before opens on
// exactly what it names. Pairs are (list key, single key).
const MULTI_CONTEXT_PAIRS = [
  ['season_ids', 'season_id'],
  ['grade_names', 'grade_name'],
  ['results', 'result'],
  ['dismissals', 'dismissal'],
]

// The values currently in scope for one of those pairs, as a plain array.
function selectedList(ctx, listKey, singleKey) {
  const many = ctx?.[listKey]
  if (Array.isArray(many)) return many.filter(Boolean)
  if (many) return [many]
  const one = ctx?.[singleKey]
  return one ? [one] : []
}
const selectedGradeNames = (ctx) => selectedList(ctx, 'grade_names', 'grade_name')

// Picking writes the list key and clears the single one in the same update, so
// the two can never disagree about what's in scope.
function setMulti(ctx, listKey, singleKey, values) {
  return { ...ctx, [listKey]: values, [singleKey]: '' }
}

// Grade type and match type ride as ONE comma-separated string each, which is
// the shape every other stats surface already sends (`?categories=senior,womens`)
// and the shape resolve_scope reads. So they stay plain text keys rather than
// joining CONTEXT_ARRAY_KEYS, and the picker splits and joins around them.
const csvList = (v) => (v ? String(v).split(',').map(x => x.trim()).filter(Boolean) : [])
const csvJoin = (list) => (list && list.length ? list.join(',') : '')

// A competition rides as a comma-joined list of ids (what `?competitions=` takes). Its label comes
// from the club's own list; an id the club no longer has (a deleted competition in an old link or
// saved report) is named as such rather than shown as a uuid. The server drops it from the scope.
const competitionLabel = (competitions, id) =>
  (competitions || []).find(c => String(c.id) === String(id))?.name || 'a competition no longer listed'

const GRADE_TYPE_OPTIONS = GRADE_CATEGORIES.map(c => ({ value: c, label: CATEGORY_LABELS[c] || c }))
const MATCH_TYPE_OPTIONS = MATCH_FORMATS.map(f => ({ value: f, label: FORMAT_LABELS[f] || f }))

// "Season: Summer 2025/26" for one, the names for a few, a count for a lot.
function listChipLabel(one, many, labels) {
  if (labels.length === 1) return `${one}: ${labels[0]}`
  if (labels.length <= 3) return `${many}: ${labels.join(', ')}`
  return `${many}: ${labels.length} selected`
}

// Category groupings for the field picker. Field membership is intersected
// with each target's allowed metrics on render — categories with no eligible
// fields hide automatically. Kept in sync with backend METRIC_CATEGORIES.
const FILTER_CATEGORIES = [
  { key: 'participation', label: 'Participation',
    fields: ['matches','seasons_played','batting_innings','bowling_innings'] },
  { key: 'batting', label: 'Batting',
    fields: ['runs','not_outs','batting_average','batting_strike_rate','high_score',
             'fifties','hundreds','ducks','fours','sixes','balls_faced','balls',
             'strike_rate','batting_position'] },
  { key: 'bowling', label: 'Bowling',
    fields: ['wickets','overs','maidens','bowling_average','bowling_economy',
             'bowling_strike_rate','five_wicket_innings','best_bowling_wickets',
             'runs_conceded','wides','no_balls','economy'] },
  { key: 'fielding', label: 'Fielding',
    fields: ['catches','catches_wk','catches_non_wk','run_outs','stumpings'] },
  { key: 'match', label: 'Match',
    fields: ['team_runs','team_wickets','opp_runs','opp_wickets','margin_runs','match_runs','innings_number','target','is_chase','is_defended','won','won_by_runs','won_by_wickets'] },
  { key: 'partnership', label: 'Partnership',
    fields: ['wicket_number','batter1_runs','batter2_runs'] },
]

const CATEGORY_LOOKUP = (() => {
  const m = {}
  FILTER_CATEGORIES.forEach(c => c.fields.forEach(f => { if (!m[f]) m[f] = c }))
  return m
})()

const OPERATOR_SYMBOLS = { gte: '≥', gt: '>', eq: '=', lte: '≤', lt: '<', ne: '≠' }

const PAIR_DERIVED = new Set([
  'best_partnership_pair',
  'partnership_aggregates_pair',
  'century_partnerships_pair',
  'top_partnerships_by_wicket',
  'family_partnerships',
  'games_together',
  'win_rate_together',
  'opening_bowling_pairs',
  'opening_batting_pairs',
])
// Derived reports that render as two separate named-role columns (BOWLER / FIELDER)
// rather than the combined "A & B" pair format.
const DUO_DERIVED = {
  bowler_fielder_combo: ['BOWLER', 'FIELDER'],
  bowler_fielder_dismissals: ['BOWLER', 'FIELDER'],
}
// Pair reports that can be narrowed to one player's pairs (context.player_id), and that read
// the match filters only: a pair has two players, so one gender, captain or keeper flag cannot
// describe it. The player picker shows for these and the attribute and innings filters do not.
const PAIR_GUIDE = { player: true, attrs: false, innings: false, match: 'all' }
const DERIVED_GUIDE = {
  games_together: PAIR_GUIDE,
  // Pairs come from the club's family list, so no player picker; match filters only.
  family_partnerships: { player: false, attrs: false, innings: false, match: 'all' },
  win_rate_together: PAIR_GUIDE,
  bowler_fielder_dismissals: PAIR_GUIDE,
  opening_bowling_pairs: PAIR_GUIDE,
  opening_batting_pairs: PAIR_GUIDE,
  // Batting minutes only exist as a season total (statlab.derived_most_minutes_in_season).
  most_minutes_in_season: { ...FULL_GUIDE, noCompetition: true },
  // One row per ground: match filters and one player (the side's record there with them in it).
  record_by_venue: { player: true, attrs: false, innings: false, match: 'all' },
}
// Derived reports whose rows are not players or pairs: the identity column they lead with.
const DERIVED_DIMS = {
  record_by_venue: [{ key: 'venue', label: 'VENUE' }],
}
const DERIVED_UNITS = { record_by_venue: 'VENUES' }
const DERIVED_PLAYER_HINT = { record_by_venue: 'Only the matches this player played in.' }
const guideFor = (target, derived) => (derived ? (DERIVED_GUIDE[derived] || FULL_GUIDE) : (TARGET_GUIDE[target] || FULL_GUIDE))
const PAIR_PLAYER_HINT = 'Only pairs this player is in.'
// The controls only one report reads. Dropped when another report is picked so no hidden
// setting keeps scoping the table and no chip names one that does nothing.
const FIELDER_ROLE_OPTIONS = [
  { value: '', label: 'All fielders' },
  { value: 'keeper', label: 'Wicketkeeper (stumpings and catches behind)' },
  { value: 'fielder', label: 'Fielders, not keeping' },
]
const FIELDER_ROLE_CHIP = { keeper: 'Fielder: wicketkeeper', fielder: 'Fielder: not keeping' }
const MIN_GAMES_OPTIONS = [3, 5, 10, 20, 30, 50]
// The per-player cap: each player's first N rows under the report's own sort,
// after the filters. Sorted by date oldest first with runs >= 100 and "1", it
// is every player's first hundred.
const PER_PLAYER_OPTIONS = [
  { value: '', label: 'All rows' },
  { value: '1', label: '1 each' },
  { value: '2', label: '2 each' },
  { value: '3', label: '3 each' },
  { value: '5', label: '5 each' },
  { value: '10', label: '10 each' },
]

let _treeIdCounter = 1000
const newTreeId = () => ++_treeIdCounter

const emptyTree = () => ({ id: newTreeId(), type: 'group', op: 'AND', clauses: [] })

function flatToTree(filters) {
  return {
    id: newTreeId(),
    type: 'group',
    op: 'AND',
    clauses: (filters || []).map(f => ({
      id: newTreeId(),
      type: 'leaf',
      field: f.field,
      op: f.op,
      value: f.value,
    })),
  }
}

function ensureTreeIds(node) {
  if (!node || typeof node !== 'object') return node
  const withId = { ...node, id: node.id ?? newTreeId() }
  if (withId.type === 'group') {
    withId.clauses = (withId.clauses || []).map(ensureTreeIds)
  }
  return withId
}

// A leaf with a metric picked but no number typed is left out of the query (cleanTree drops it).
function treeEmptyLeafCount(node) {
  if (!node) return 0
  if (node.type === 'leaf') return (node.field && (node.value === '' || node.value == null)) ? 1 : 0
  return (node.clauses || []).reduce((n, c) => n + treeEmptyLeafCount(c), 0)
}

function treeLeafCount(node) {
  if (!node) return 0
  if (node.type === 'leaf') return (node.field && node.value !== '' && node.value != null) ? 1 : 0
  return (node.clauses || []).reduce((n, c) => n + treeLeafCount(c), 0)
}

// Active-context summary used to render filter chips above results, so the user
// sees what's currently scoping their query (e.g. "Finals only" was the source of
// confusion when "Top batting on debut" returned a player's first FINALS innings
// rather than their actual debut).
function summarizeContextChips(ctx, seasons, grades, competitions) {
  if (!ctx) return []
  const out = []
  // `keys` is what a chip clears when it's dismissed — usually just its own,
  // but a multi-select chip has to clear the list key AND the single value a
  // pre-multi-select saved report may still carry.
  const push = (key, label, keys) => out.push({ key, label, keys: keys || [key] })
  // One chip per multi-select filter, naming what's picked.
  const pushMulti = (listKey, singleKey, one, many, labelOf) => {
    const picked = selectedList(ctx, listKey, singleKey)
    if (!picked.length) return
    push(listKey, listChipLabel(one, many, picked.map(labelOf || (v => v))), [listKey, singleKey])
  }
  if (ctx.player_id) push('player_id', `Player: ${ctx.player_name || 'selected'}`, PLAYER_KEYS)
  // Labelled the way the picker labels it, so the chip reads back what was
  // ticked rather than the season's raw stored name.
  pushMulti('season_ids', 'season_id', 'Season', 'Seasons',
    id => {
      const s = (seasons || []).find(x => x.id === id)
      return s ? formatSeason(s) : id
    })
  {
    // Right after Season and before Grade, the order the picker draws them in.
    const picked = csvList(ctx.competitions)
    if (picked.length) push('competitions', listChipLabel('Competition', 'Competitions',
      picked.map(id => competitionLabel(competitions, id))))
  }
  pushMulti('grade_names', 'grade_name', 'Grade', 'Grades')
  if (ctx.opposition) push('opposition', `Vs: ${ctx.opposition}`)
  if (ctx.venue)      push('venue', `At: ${ctx.venue}`)
  if (ctx.date_from)  push('date_from', `From: ${ctx.date_from}`)
  if (ctx.date_to)    push('date_to', `To: ${ctx.date_to}`)
  if (ctx.min_year)   push('min_year', `Min year: ${ctx.min_year}`)
  if (ctx.max_year)   push('max_year', `Max year: ${ctx.max_year}`)
  if (ctx.finals_only)  push('finals_only', 'Finals only')
  if (ctx.plausible_only) push('plausible_only', 'Figures that add up only')
  if (ctx.captain_only) push('captain_only', 'As captain')
  if (ctx.keeper_only)  push('keeper_only', 'As keeper')
  if (ctx.on_this_day)  push('on_this_day', 'On this day')
  {
    const cats = csvList(ctx.categories)
    if (cats.length) push('categories', listChipLabel('Grade type', 'Grade types',
      cats.map(c => CATEGORY_LABELS[c] || c)))
    const fmts = csvList(ctx.formats)
    if (fmts.length) push('formats', listChipLabel('Match type', 'Match types',
      fmts.map(f => FORMAT_LABELS[f] || f)))
  }
  pushMulti('results', 'result', 'Result', 'Results',
    v => RESULT_OPTIONS.find(o => o.value === v)?.label || v)
  pushMulti('dismissals', 'dismissal', 'Dismissal', 'Dismissals',
    v => DISMISSAL_OPTIONS.find(o => o.value === v)?.label || v)
  if (ctx.position_min) push('position_min', `Position ≥ ${ctx.position_min}`)
  if (ctx.position_max) push('position_max', `Position ≤ ${ctx.position_max}`)
  if (ctx.first_n_matches) push('first_n_matches', `First ${ctx.first_n_matches} matches`)
  if (ctx.milestone_runs)  push('milestone_runs', `Milestone: ${ctx.milestone_runs} runs`)
  if (ctx.fielder_role)    push('fielder_role', FIELDER_ROLE_CHIP[ctx.fielder_role] || `Fielder: ${ctx.fielder_role}`)
  if (ctx.min_games)       push('min_games', `Min games: ${ctx.min_games}`)
  if (ctx.per_player)      push('per_player', String(ctx.per_player) === '1' ? 'One per player' : `Up to ${ctx.per_player} per player`)
  if (ctx.gender)        push('gender', `Gender: ${ctx.gender}`)
  if (ctx.overseas)      push('overseas', `Overseas: ${ctx.overseas}`)
  if (ctx.player_role)   push('player_role', `Role: ${ctx.player_role}`)
  if (ctx.award_category) push('award_category', `Award: ${ctx.award_category}`)
  if (ctx.award_subcategory) push('award_subcategory', `Award sub: ${ctx.award_subcategory}`)
  if (ctx.award_name)    push('award_name', `Award: ${ctx.award_name}`)
  if (ctx.office_bearer) push('office_bearer', `Office bearer: ${ctx.office_bearer}`)
  if (ctx.family_id)     push('family_id', 'Family')
  return out
}


function treeFields(node) {
  const out = new Set()
  const walk = (n) => {
    if (!n) return
    if (n.type === 'leaf' && n.field) out.add(n.field)
    if (n.type === 'group') (n.clauses || []).forEach(walk)
  }
  walk(node)
  return [...out]
}

// The sort direction in words. A date reads newest/oldest; anything else highest/lowest.
function dirLabel(sortBy, dir) {
  if (sortBy === 'played_at') return dir === 'desc' ? 'Newest first' : 'Oldest first'
  return dir === 'desc' ? 'Highest first' : 'Lowest first'
}

// The limit says which end of the list it keeps: the top 100 when highest first, the bottom 100 when
// lowest first, and the first 100 for a date.
function limitLabel(sortBy, dir, n) {
  if (sortBy === 'played_at') return `First ${n}`
  return dir === 'asc' ? `Bottom ${n}` : `Top ${n}`
}

// Strip null/empty leaves so the backend / saved JSON never carries placeholder rows.
function cleanTree(node) {
  if (!node) return null
  if (node.type === 'leaf') {
    if (!node.field || !node.op || node.value === '' || node.value == null) return null
    return { type: 'leaf', field: node.field, op: node.op, value: node.value }
  }
  if (node.type === 'group') {
    const cleaned = (node.clauses || []).map(cleanTree).filter(Boolean)
    if (cleaned.length === 0) return null
    return { type: 'group', op: node.op || 'AND', clauses: cleaned }
  }
  return null
}

const DEFAULT_QUERY = {
  target: 'player_career',
  sortBy: 'runs',
  sortDir: 'desc',
  limit: 100,
  filterTree: emptyTree(),
  context: {},
}

// ─── Helpers ──────────────────────────────────────────────────────────────────

function encodeQueryToParams(q) {
  const p = new URLSearchParams()
  p.set('target', q.target)
  p.set('sort', q.sortBy)
  p.set('dir', q.sortDir)
  if (q.limit !== DEFAULT_QUERY.limit) p.set('limit', q.limit)
  const cleaned = cleanTree(q.filterTree)
  if (cleaned) p.set('ft', JSON.stringify(cleaned))
  Object.entries(q.context || {}).forEach(([k, v]) => {
    if (v === undefined || v === null || v === '' || v === false) return
    if (Array.isArray(v)) {
      v.filter(x => x !== undefined && x !== null && x !== '').forEach(x => p.append(`c_${k}`, String(x)))
      return
    }
    p.set(`c_${k}`, v === true ? '1' : String(v))
  })
  return p
}

function decodeParamsToQuery(params) {
  const target = params.get('target') || DEFAULT_QUERY.target
  const sortBy = params.get('sort') || DEFAULT_QUERY.sortBy
  const sortDir = params.get('dir') || DEFAULT_QUERY.sortDir
  const limit = Number(params.get('limit')) || DEFAULT_QUERY.limit
  let filterTree = emptyTree()
  const ftRaw = params.get('ft')
  if (ftRaw) {
    try { filterTree = ensureTreeIds(JSON.parse(ftRaw)) } catch { /* ignore */ }
  } else {
    // Back-compat: ?f=field:op:value repeated → flat AND tree
    const flat = []
    params.getAll('f').forEach(raw => {
      const parts = raw.split(':')
      if (parts.length >= 3) flat.push({ field: parts[0], op: parts[1], value: parts.slice(2).join(':') })
    })
    if (flat.length) filterTree = flatToTree(flat)
  }
  const context = {}
  CONTEXT_KEYS.forEach(k => {
    if (CONTEXT_ARRAY_KEYS.has(k)) {
      const list = params.getAll(`c_${k}`).filter(Boolean)
      if (list.length) context[k] = list
      return
    }
    const v = params.get(`c_${k}`)
    if (v == null) return
    if (CONTEXT_BOOL_KEYS.has(k)) {
      context[k] = v === '1' || v === 'true'
    } else {
      context[k] = v
    }
  })
  return { target, sortBy, sortDir, limit, filterTree, context }
}

function csvEscape(v) {
  if (v == null) return ''
  const s = String(v)
  if (s.includes(',') || s.includes('"') || s.includes('\n')) return `"${s.replace(/"/g, '""')}"`
  return s
}

// ─── Subcomponents ────────────────────────────────────────────────────────────

const inputCls = 'bg-pb-surface border border-pb-hairline2 text-pb-text text-xs rounded px-2 py-1.5 focus:outline-none focus:border-pb-accent w-full'
const selectCls = inputCls + ' cursor-pointer'
// Tint applied to a context-filter input when it carries a non-default value
// — gives the user a visual cue of exactly which filters are scoping the query.
const activeFieldCls = 'border-pb-accent ring-1 ring-pb-accent/40 bg-pb-accent/5'
const isFieldActive = (v) => v !== undefined && v !== null && v !== '' && v !== false

// Tick-box picker for a context filter that accepts several values at once
// (the Grade filter). A plain <select multiple> is unusable on a phone and
// needs ctrl-click on a desktop, so this is a button + panel of checkboxes:
// every grade is one tap, and un-ticking one out of a run of them is the
// thing a range picker can't do.
function MultiCheckSelect({ options, values, onChange, allLabel = 'All', searchPlaceholder = 'Search…', unknownLabel }) {
  const [open, setOpen] = useState(false)
  const [term, setTerm] = useState('')
  const wrapRef = useRef(null)
  const picked = Array.isArray(values) ? values.filter(Boolean) : (values ? [values] : [])

  // A value that's selected but no longer in the options (a grade that's since
  // been renamed or merged away, arriving from a saved report) still gets a row
  // so it can be seen and un-ticked, rather than silently scoping the query.
  const known = new Set((options || []).map(o => o.value))
  // `unknownLabel` is for a value that is an id (a competition), where the raw id would read as noise.
  const rows = [...(options || []), ...picked.filter(v => !known.has(v)).map(v => ({ value: v, label: unknownLabel ? unknownLabel(v) : v }))]
  const shown = term
    ? rows.filter(o => String(o.label).toLowerCase().includes(term.toLowerCase()))
    : rows

  const toggle = (v) => onChange(picked.includes(v) ? picked.filter(x => x !== v) : [...picked, v])

  const summary = picked.length === 0
    ? allLabel
    : picked.length <= 2
      ? picked.map(v => rows.find(o => o.value === v)?.label || v).join(', ')
      : `${picked.length} selected`

  return (
    <div ref={wrapRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        className={`${selectCls} flex items-center justify-between gap-2 text-left ${picked.length ? activeFieldCls : ''}`}
      >
        <span className="truncate">{summary}</span>
        <span className="text-pb-faintest shrink-0">▾</span>
      </button>
      <Dropdown
        anchorRef={wrapRef}
        open={open}
        onClose={() => setOpen(false)}
        maxHeight={280}
        className="bg-pb-bg pb-card shadow-xl pb-scroll"
      >
        <div className="p-2 flex flex-col gap-1.5">
          {rows.length > 8 && (
            <input
              className={inputCls}
              placeholder={searchPlaceholder}
              value={term}
              onChange={e => setTerm(e.target.value)}
              autoFocus
            />
          )}
          <div className="flex items-center justify-between px-0.5">
            <span className="font-mono text-[10px] tracking-wide3 text-pb-faintest">
              {picked.length ? `${picked.length} SELECTED` : 'NONE SELECTED'}
            </span>
            {picked.length > 0 && (
              <button type="button" onClick={() => onChange([])} className="text-[11px] text-pb-dim hover:text-pb-text">
                Clear
              </button>
            )}
          </div>
          {shown.length === 0 && (
            <div className="text-pb-faintest font-mono text-[10px] px-1 py-2">No matches.</div>
          )}
          {shown.map(o => (
            <label
              key={o.value}
              className="flex items-center gap-2 px-1 py-1 rounded text-xs text-pb-dim hover:bg-pb-surface2 hover:text-pb-text cursor-pointer"
            >
              <input type="checkbox" checked={picked.includes(o.value)} onChange={() => toggle(o.value)} />
              <span className="truncate">{o.label}</span>
            </label>
          ))}
        </div>
      </Dropdown>
    </div>
  )
}

// Searchable picker for Player Role / Award / Office Bearer attribute filters.
// Hits /statlab/picker-values with the chosen kind and debounced search text.
function PickerInput({ orgId, kind, value, placeholder, onChange }) {
  const [query, setQuery] = useState(value || '')
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(false)
  const wrapRef = useRef(null)

  useEffect(() => { setQuery(value || '') }, [value])

  useEffect(() => {
    if (!open || !orgId) return
    let cancelled = false
    const timer = setTimeout(async () => {
      setLoading(true)
      try {
        const data = await api.statlabPickerValues(orgId, kind, query)
        if (!cancelled) setItems(Array.isArray(data) ? data : [])
      } catch {
        if (!cancelled) setItems([])
      } finally {
        if (!cancelled) setLoading(false)
      }
    }, 180)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [open, orgId, kind, query])

  const pick = (v) => { onChange(v); setQuery(v); setOpen(false) }
  const clear = () => { onChange(''); setQuery(''); setOpen(false) }

  return (
    <div ref={wrapRef} className="relative">
      <div className="flex gap-1">
        <input
          className={inputCls}
          placeholder={placeholder || 'Search…'}
          value={query}
          onChange={e => { setQuery(e.target.value); onChange(e.target.value); setOpen(true) }}
          onFocus={() => setOpen(true)}
        />
        {value && (
          <button onClick={clear} className="text-pb-faint hover:text-pb-red text-xs px-1" title="Clear">×</button>
        )}
      </div>
      <Dropdown
        anchorRef={wrapRef}
        open={open}
        onClose={() => setOpen(false)}
        maxHeight={208}
        className="bg-pb-bg pb-card shadow-xl pb-scroll"
      >
        {loading && <div className="text-pb-faintest font-mono text-[10px] px-3 py-2">Loading…</div>}
        {!loading && items.length === 0 && (
          <div className="text-pb-faintest font-mono text-[10px] px-3 py-2">No matches.</div>
        )}
        {items.map(it => (
          <button
            key={it.value}
            onMouseDown={(e) => { e.preventDefault(); pick(it.value) }}
            className="block w-full text-left px-3 py-1.5 text-xs text-pb-dim hover:bg-pb-surface2 hover:text-pb-text"
          >
            {it.value}
          </button>
        ))}
      </Dropdown>
    </div>
  )
}

// The one-player filter. Searches the club's own public roster in the browser
// (the same list the navbar search reads), and writes the player's id plus
// their name — the name only so a shared link and the chip can say who it is.
function PlayerPicker({ orgId, playerId, playerName, onChange, hint }) {
  const [players, setPlayers] = useState([])
  const [term, setTerm] = useState('')
  const [open, setOpen] = useState(false)
  const [highlight, setHighlight] = useState(0)
  const wrapRef = useRef(null)
  const inputRef = useRef(null)

  useEffect(() => {
    if (!orgId) return
    let cancelled = false
    api.listPlayers(orgId)
      .then(rows => { if (!cancelled) setPlayers(Array.isArray(rows) ? rows : []) })
      .catch(() => { if (!cancelled) setPlayers([]) })
    return () => { cancelled = true }
  }, [orgId])

  const matches = useMemo(() => {
    const q = term.trim()
    if (!q) return []
    return players.filter(p => nameMatchesSearch(p.display_name || p.name, q)).slice(0, 12)
  }, [players, term])
  useEffect(() => { setHighlight(0) }, [term])

  const pick = (p) => {
    onChange({ id: String(p.id), name: p.display_name || p.name })
    setTerm(''); setOpen(false)
  }

  const onKeyDown = (e) => {
    if (e.key === 'Escape') { setOpen(false); return }
    if (!matches.length) return
    if (e.key === 'ArrowDown') { e.preventDefault(); setHighlight(i => Math.min(i + 1, matches.length - 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setHighlight(i => Math.max(i - 1, 0)) }
    else if (e.key === 'Enter') { e.preventDefault(); pick(matches[highlight]) }
  }

  return (
    <div data-testid="statlab-player-picker">
      <Label>Player</Label>
      {playerId ? (
        <div className={`mt-1 flex items-center gap-2 ${inputCls} ${activeFieldCls}`}>
          <span className="flex-1 truncate text-pb-text" data-testid="statlab-player-chosen">{playerName || 'Selected player'}</span>
          <button onClick={() => onChange(null)} className="text-pb-faint hover:text-pb-red text-xs px-1" title="All players" aria-label="Clear player">×</button>
        </div>
      ) : (
        <div ref={wrapRef} className="relative mt-1">
          <input
            ref={inputRef}
            className={inputCls}
            placeholder="All players (type a name to pick one)"
            value={term}
            onChange={e => { setTerm(e.target.value); setOpen(true) }}
            onFocus={() => setOpen(true)}
            onKeyDown={onKeyDown}
            aria-label="Search for a player"
          />
          <Dropdown
            anchorRef={wrapRef}
            open={open && term.trim().length > 0}
            onClose={() => setOpen(false)}
            maxHeight={260}
            className="bg-pb-bg pb-card shadow-xl pb-scroll"
          >
            {matches.length === 0 && (
              <div className="text-pb-faintest font-mono text-[10px] px-3 py-2">No player by that name.</div>
            )}
            {matches.map((p, i) => (
              <button
                key={p.id}
                onMouseDown={(e) => { e.preventDefault(); pick(p) }}
                onMouseEnter={() => setHighlight(i)}
                className={`block w-full text-left px-3 py-1.5 text-xs ${i === highlight ? 'bg-pb-surface2 text-pb-text' : 'text-pb-dim'}`}
              >
                {p.display_name || p.name}
              </button>
            ))}
          </Dropdown>
        </div>
      )}
      <p className="text-[10.5px] text-pb-dim mt-1 leading-snug">
        {hint || 'Pick one player, then add filters and a sort to look at them in detail.'}
      </p>
    </div>
  )
}

function ContextFiltersPanel({ ctx, onChange, seasons, grades, targetShape, target, activeDerived, orgId, gradeMeta, guide = FULL_GUIDE }) {
  const set = (k, v) => onChange({ ...ctx, [k]: v })
  // Only the grade types and formats this club actually runs. A club with no
  // junior programme is never offered a Juniors tick box, which is also exactly
  // when the filter would do nothing — the same rule the pill rows follow.
  const availableCats = gradeMeta?.available || []
  const availableFormats = gradeMeta?.available_formats || []
  const gradeTypeOptions = GRADE_TYPE_OPTIONS.filter(o => availableCats.includes(o.value))
  const matchTypeOptions = MATCH_TYPE_OPTIONS.filter(o => availableFormats.includes(o.value))
  // Nothing ticked on Grade type means the club's OWN default, not "everything"
  // — which for most clubs leaves juniors out. Say so on the control rather
  // than letting the figures quietly disagree with what it reads.
  const defaultCats = gradeMeta?.default || []
  const leftOut = availableCats.filter(c => !defaultCats.includes(c)).map(c => CATEGORY_LABELS[c] || c)
  const defaultScopeLabel = leftOut.length ? `Club default (no ${leftOut.join(', ')})` : 'All grade types'
  const showInningsFilters = guide.innings
  const allMatch = guide.match === 'all'
  const showSeason = guide.match !== 'scope'
  // Competition: the club's own named groups of grades (one per association unless it has split
  // them). Offered only where there is a choice to make (two or more), which is the rule the public
  // pill row follows, and NOT tied to the club's "Show the Competition filter on public pages"
  // setting: that switch keeps the public pages simple and decides what their "All" pill sums, and
  // StatLab is the power-user tool, where nothing ticked is simply no competition filter. Kept drawn
  // while a pick exists (an old link) so it can still be unticked. Not offered on the reports that
  // sum season totals, which belong to no grade (`guide.noCompetition`).
  const availableCompetitions = gradeMeta?.available_competitions || []
  const pickedCompetitions = csvList(ctx.competitions)
  const showCompetition = !guide.noCompetition
    && (availableCompetitions.length > 1 || pickedCompetitions.length > 0)
  // Family targets are themselves family-aggregations, so a "filter to one
  // family" dropdown is redundant (you'd just see one row). Hide it there.
  const isFamilyTarget = typeof target === 'string' && target.startsWith('family_')
  const [families, setFamilies] = useState([])
  useEffect(() => {
    if (!orgId) return
    api.listFamilies(orgId).then(setFamilies).catch(() => setFamilies([]))
  }, [orgId])
  return (
    <div className="flex flex-col gap-2.5">
      {showSeason && <div>
        <Label>Season</Label>
        <div className="mt-1">
          <MultiCheckSelect
            options={(seasons || []).map(s => ({ value: s.id, label: formatSeason(s) }))}
            values={selectedList(ctx, 'season_ids', 'season_id')}
            onChange={next => onChange(setMulti(ctx, 'season_ids', 'season_id', next))}
            allLabel="All seasons"
            searchPlaceholder="Search seasons…"
          />
        </div>
      </div>}
      {showCompetition && <div>
        <Label>Competition</Label>
        <div className="mt-1">
          <MultiCheckSelect
            options={availableCompetitions.map(c => ({ value: String(c.id), label: c.name }))}
            values={pickedCompetitions}
            onChange={next => set('competitions', csvJoin(next))}
            allLabel="All competitions"
            searchPlaceholder="Search competitions…"
            unknownLabel={() => 'A competition no longer listed'}
          />
        </div>
      </div>}
      {allMatch && <div>
        <Label>Grade</Label>
        <div className="mt-1">
          <MultiCheckSelect
            options={(grades || []).map(g => ({ value: g.name, label: g.display_name || g.name }))}
            values={selectedGradeNames(ctx)}
            onChange={next => onChange(setMulti(ctx, 'grade_names', 'grade_name', next))}
            allLabel="All grades"
            searchPlaceholder="Search grades…"
          />
        </div>
      </div>}
      {gradeTypeOptions.length > 0 && (
        <div>
          <Label>Grade type</Label>
          <div className="mt-1">
            <MultiCheckSelect
              options={gradeTypeOptions}
              values={csvList(ctx.categories)}
              onChange={next => set('categories', csvJoin(next))}
              allLabel={defaultScopeLabel}
            />
          </div>
        </div>
      )}
      {matchTypeOptions.length > 0 && (
        <div>
          <Label>Match type</Label>
          <div className="mt-1">
            <MultiCheckSelect
              options={matchTypeOptions}
              values={csvList(ctx.formats)}
              onChange={next => set('formats', csvJoin(next))}
              allLabel="Any match type"
            />
          </div>
        </div>
      )}
      {allMatch && <>
      <div className="grid grid-cols-2 gap-1.5">
        <div>
          <Label>From</Label>
          <input type="date" className={`${inputCls} mt-1 ${isFieldActive(ctx.date_from) ? activeFieldCls : ''}`} value={ctx.date_from || ''} onChange={e => set('date_from', e.target.value)} />
        </div>
        <div>
          <Label>To</Label>
          <input type="date" className={`${inputCls} mt-1 ${isFieldActive(ctx.date_to) ? activeFieldCls : ''}`} value={ctx.date_to || ''} onChange={e => set('date_to', e.target.value)} />
        </div>
      </div>
      <div className="grid grid-cols-2 gap-1.5">
        <div>
          <Label>Min year</Label>
          <input type="number" className={`${inputCls} mt-1 ${isFieldActive(ctx.min_year) ? activeFieldCls : ''}`} value={ctx.min_year || ''} placeholder="1996" onChange={e => set('min_year', e.target.value)} />
        </div>
        <div>
          <Label>Max year</Label>
          <input type="number" className={`${inputCls} mt-1 ${isFieldActive(ctx.max_year) ? activeFieldCls : ''}`} value={ctx.max_year || ''} placeholder="2026" onChange={e => set('max_year', e.target.value)} />
        </div>
      </div>
      <div>
        <Label>Opposition</Label>
        <input className={`${inputCls} mt-1 ${isFieldActive(ctx.opposition) ? activeFieldCls : ''}`} value={ctx.opposition || ''} placeholder="e.g. Bayswater" onChange={e => set('opposition', e.target.value)} />
      </div>
      <div data-testid="statlab-venue-filter">
        <Label>Venue</Label>
        <div className="mt-1">
          <PickerInput orgId={orgId} kind="venue" value={ctx.venue || ''}
                       placeholder="Any ground (part of a name works)"
                       onChange={v => set('venue', v)} />
        </div>
      </div>
      <div>
        <Label>Result</Label>
        <div className="mt-1">
          <MultiCheckSelect
            options={RESULT_OPTIONS.filter(r => r.value)}
            values={selectedList(ctx, 'results', 'result')}
            onChange={next => onChange(setMulti(ctx, 'results', 'result', next))}
            allLabel="Any result"
          />
        </div>
      </div>
      <div className="flex flex-wrap gap-2 pt-1">
        {[
          { k: 'finals_only',  label: 'Finals only' },
          { k: 'captain_only', label: 'As captain', attr: true },
          { k: 'keeper_only',  label: 'As keeper', attr: true },
          { k: 'on_this_day',  label: 'On this day' },
          { k: 'plausible_only', label: 'Figures that add up only', spells: true },
        ].filter(f => (!f.attr || guide.attrs) && (!f.spells || guide.spells)).map(({ k, label }) => (
          <label
            key={k}
            className={`flex items-center gap-1 text-xs px-2 py-1 rounded border transition cursor-pointer ${ctx[k] ? 'text-pb-accent border-pb-accent/60 bg-pb-accent/10' : 'text-pb-dim border-transparent'}`}
          >
            <input type="checkbox" checked={!!ctx[k]} onChange={e => set(k, e.target.checked)} />
            {label}
          </label>
        ))}
      </div>
      </>}
      {showInningsFilters && (
        <>
          <div>
            <Label>Dismissal</Label>
            <div className="mt-1">
              <MultiCheckSelect
                options={DISMISSAL_OPTIONS.filter(o => o.value)}
                values={selectedList(ctx, 'dismissals', 'dismissal')}
                onChange={next => onChange(setMulti(ctx, 'dismissals', 'dismissal', next))}
                allLabel="Any dismissal"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-1.5">
            <div>
              <Label>Position (min)</Label>
              <input type="number" min="1" max="11" className={`${inputCls} mt-1 ${isFieldActive(ctx.position_min) ? activeFieldCls : ''}`} value={ctx.position_min || ''} placeholder="1" onChange={e => set('position_min', e.target.value)} />
            </div>
            <div>
              <Label>Position (max)</Label>
              <input type="number" min="1" max="11" className={`${inputCls} mt-1 ${isFieldActive(ctx.position_max) ? activeFieldCls : ''}`} value={ctx.position_max || ''} placeholder="11" onChange={e => set('position_max', e.target.value)} />
            </div>
          </div>
        </>
      )}
      {activeDerived === 'most_runs_first_n' && (
        <div>
          <Label>First N matches</Label>
          <select className={selectCls + ' mt-1'} value={ctx.first_n_matches || '50'}
                  onChange={e => set('first_n_matches', e.target.value)}>
            {[10, 25, 50, 100, 200].map(n => <option key={n} value={n}>First {n}</option>)}
          </select>
        </div>
      )}
      {activeDerived === 'bowler_fielder_dismissals' && (
        <div>
          <Label>Fielder</Label>
          <select className={`${selectCls} mt-1 ${isFieldActive(ctx.fielder_role) ? activeFieldCls : ''}`}
                  value={ctx.fielder_role || ''} onChange={e => set('fielder_role', e.target.value)}>
            {FIELDER_ROLE_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </div>
      )}
      {activeDerived === 'win_rate_together' && (
        <div>
          <Label>Minimum games together</Label>
          <select className={selectCls + ' mt-1'} value={ctx.min_games || '10'}
                  onChange={e => set('min_games', e.target.value)}>
            {MIN_GAMES_OPTIONS.map(n => <option key={n} value={n}>{n} games with a known side</option>)}
          </select>
        </div>
      )}
      {activeDerived === 'milestone_runs' && (
        <div>
          <Label>Runs milestone</Label>
          <select className={selectCls + ' mt-1'} value={ctx.milestone_runs || '1000'}
                  onChange={e => set('milestone_runs', e.target.value)}>
            {[100, 500, 1000, 2000, 5000].map(n => <option key={n} value={n}>{n.toLocaleString()} runs</option>)}
          </select>
        </div>
      )}

      {/* Player attribute filters — restrict the result set to players matching
          a profile attribute (gender, player role) or an Admin → Awards entry. */}
      {guide.attrs && <div className="pt-2 mt-1 pb-hairline-t">
        <div className="font-mono text-[10px] tracking-wide3 text-pb-faintest mb-2">PLAYER ATTRIBUTES</div>
        <div className="flex flex-col gap-2">
          <div>
            <Label>Gender</Label>
            <select className={`${selectCls} mt-1 ${isFieldActive(ctx.gender) ? activeFieldCls : ''}`} value={ctx.gender || ''} onChange={e => set('gender', e.target.value)}>
              <option value="">Any gender</option>
              <option value="Male">Male</option>
              <option value="Female">Female</option>
            </select>
          </div>
          <div>
            <Label>Overseas</Label>
            <select className={`${selectCls} mt-1 ${isFieldActive(ctx.overseas) ? activeFieldCls : ''}`} value={ctx.overseas || ''} onChange={e => set('overseas', e.target.value)}>
              <option value="">All players</option>
              <option value="only">Overseas only</option>
              <option value="exclude">Local only</option>
            </select>
          </div>
          <div className={isFieldActive(ctx.player_role) ? 'rounded ring-1 ring-pb-accent/40' : ''}>
            <Label>Player role</Label>
            <PickerInput orgId={orgId} kind="player_role" value={ctx.player_role || ''}
                         placeholder="e.g. Batter, Bowler, Wicket-keeper"
                         onChange={v => set('player_role', v)} />
          </div>
          <div className={isFieldActive(ctx.award_category) ? 'rounded ring-1 ring-pb-accent/40' : ''}>
            <Label>Has award (category)</Label>
            <PickerInput orgId={orgId} kind="award_category" value={ctx.award_category || ''}
                         placeholder="e.g. Hall of Fame, Premiership"
                         onChange={v => set('award_category', v)} />
          </div>
          <div className={isFieldActive(ctx.award_name) ? 'rounded ring-1 ring-pb-accent/40' : ''}>
            <Label>Has award (name)</Label>
            <PickerInput orgId={orgId} kind="award_name" value={ctx.award_name || ''}
                         placeholder="e.g. Best & Fairest"
                         onChange={v => set('award_name', v)} />
          </div>
          <div className={isFieldActive(ctx.office_bearer) ? 'rounded ring-1 ring-pb-accent/40' : ''}>
            <Label>Office bearer</Label>
            <PickerInput orgId={orgId} kind="office_bearer" value={ctx.office_bearer || ''}
                         placeholder="e.g. President, Secretary"
                         onChange={v => set('office_bearer', v)} />
          </div>
          {families.length > 0 && !isFamilyTarget && (
            <div>
              <Label>In family</Label>
              <select className={`${selectCls} mt-1 ${isFieldActive(ctx.family_id) ? activeFieldCls : ''}`} value={ctx.family_id || ''} onChange={e => set('family_id', e.target.value)}>
                <option value="">Any family</option>
                {families.map(f => <option key={f.id} value={f.id}>{f.name}</option>)}
              </select>
            </div>
          )}
        </div>
      </div>}
    </div>
  )
}

// ─── Filter Bar (top-of-page boolean filter tree) ─────────────────────────────

function categoriesForTarget(targetMetrics) {
  const metricSet = new Set(targetMetrics || [])
  return FILTER_CATEGORIES
    .map(c => ({ ...c, fields: c.fields.filter(f => metricSet.has(f)) }))
    .filter(c => c.fields.length > 0)
}

function FieldPicker({ open, onClose, onPick, categories, anchorRef }) {
  const [search, setSearch] = useState('')
  useEffect(() => { if (open) setSearch('') }, [open])
  const term = search.trim().toLowerCase()
  const filtered = categories.map(c => ({
    ...c,
    fields: c.fields.filter(f => !term || (METRIC_LABELS[f]?.label || f).toLowerCase().includes(term) || f.toLowerCase().includes(term)),
  })).filter(c => c.fields.length > 0)

  return (
    <Dropdown
      anchorRef={anchorRef}
      open={open}
      onClose={onClose}
      align="start"
      width={340}
      maxHeight={420}
      className="bg-pb-bg pb-card shadow-xl pb-scroll"
    >
      <div className="sticky top-0 bg-pb-bg pb-hairline-b p-2">
        <input
          autoFocus
          className={inputCls}
          placeholder="Search metrics…"
          value={search}
          onChange={e => setSearch(e.target.value)}
        />
      </div>
      <div className="py-1">
        {filtered.length === 0 && <p className="text-pb-faintest text-xs px-3 py-3">No matching metrics for this query type.</p>}
        {filtered.map(c => (
          <div key={c.key} className="px-2 py-1.5">
            <div className="font-mono text-[10px] tracking-wide3 text-pb-faintest px-1 mb-1">{c.label.toUpperCase()}</div>
            <div className="flex flex-col gap-0.5">
              {c.fields.map(f => (
                <button
                  key={f}
                  onClick={() => { onPick(f); onClose() }}
                  title={METRIC_LABELS[f]?.label || f}
                  className="text-left px-2 py-1.5 rounded hover:bg-pb-surface2 text-[12px] text-pb-dim hover:text-pb-text transition"
                >
                  {METRIC_LABELS[f]?.label || f}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </Dropdown>
  )
}

function FilterLeaf({ leaf, categories, onChange, onRemove }) {
  const [pickerOpen, setPickerOpen] = useState(false)
  const fieldBtnRef = useRef(null)
  const openPicker = () => setPickerOpen(true)
  const cat = leaf.field ? CATEGORY_LOOKUP[leaf.field] : null
  const fieldLabel = leaf.field ? (METRIC_LABELS[leaf.field]?.label || leaf.field) : 'Choose metric'
  return (
    <div className="flex items-center gap-1.5 bg-pb-surface border border-pb-hairline rounded-md px-1 py-1 hover:border-pb-hairline2 transition">
      <button
        ref={fieldBtnRef}
        onClick={openPicker}
        className="flex items-center gap-1.5 px-2 py-1 rounded hover:bg-pb-surface2 transition min-w-[180px] text-left"
      >
        {cat && <span className="font-mono text-[9px] tracking-wide2 text-pb-faintest uppercase">{cat.label}</span>}
        <span className="text-pb-text font-medium text-xs truncate">{fieldLabel}</span>
        <span className="text-pb-faint text-[10px]">▾</span>
      </button>
      <select
        className={selectCls + ' w-28'}
        value={leaf.op}
        onChange={e => onChange({ ...leaf, op: e.target.value })}
        title="Operator"
      >
        {OPERATORS.map(o => (
          <option key={o.key} value={o.key}>{o.label}</option>
        ))}
      </select>
      <input
        type="number"
        className={`${inputCls} w-20 ${leaf.field && (leaf.value === '' || leaf.value == null) ? '!border-pb-amber' : ''}`}
        value={leaf.value ?? ''}
        placeholder="number"
        aria-label="Filter value"
        title={leaf.field && (leaf.value === '' || leaf.value == null) ? 'Type a number. Until then this filter is left out.' : undefined}
        onChange={e => onChange({ ...leaf, value: e.target.value })}
      />
      <button
        onClick={onRemove}
        className="text-pb-faint hover:text-pb-red font-mono text-base leading-none px-1.5"
        title="Remove filter"
      >×</button>
      <FieldPicker
        open={pickerOpen}
        onClose={() => setPickerOpen(false)}
        onPick={(field) => onChange({ ...leaf, field })}
        categories={categories}
        anchorRef={fieldBtnRef}
      />
    </div>
  )
}

function FilterGroup({ node, categories, onChange, onRemove, depth = 0 }) {
  const isRoot = depth === 0
  const setOp = (op) => onChange({ ...node, op })
  const addLeaf = () => {
    const cl = [...(node.clauses || []), { id: newTreeId(), type: 'leaf', field: '', op: 'gte', value: '' }]
    onChange({ ...node, clauses: cl })
  }
  const addGroup = () => {
    const cl = [...(node.clauses || []), {
      id: newTreeId(), type: 'group', op: 'OR', clauses: [
        { id: newTreeId(), type: 'leaf', field: '', op: 'gte', value: '' },
      ],
    }]
    onChange({ ...node, clauses: cl })
  }
  const updateChild = (id, next) => {
    if (next == null) {
      onChange({ ...node, clauses: node.clauses.filter(c => c.id !== id) })
      return
    }
    onChange({ ...node, clauses: node.clauses.map(c => c.id === id ? next : c) })
  }
  const isEmpty = !node.clauses || node.clauses.length === 0
  return (
    <div className={isRoot ? '' : 'border-l-2 border-pb-accent/40 pl-3 ml-1 my-1'}>
      <div className="flex items-center gap-2 flex-wrap mb-2">
        <Label>{isRoot ? 'Filters' : 'Group'}</Label>
        <div className="flex gap-1">
          {['AND','OR'].map(op => (
            <button
              key={op}
              onClick={() => setOp(op)}
              className={`px-2 py-0.5 font-mono text-[10px] tracking-wide2 rounded border transition ${node.op === op ? 'text-pb-text bg-pb-surface2 border-pb-hairline2' : 'text-pb-faint border-transparent hover:border-pb-hairline'}`}
            >
              {op}
            </button>
          ))}
        </div>
        <div className="flex-1" />
        <button onClick={addLeaf} className="font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text">+ filter</button>
        <button onClick={addGroup} className="font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text">+ group</button>
        {!isRoot && (
          <button onClick={onRemove} className="text-pb-faint hover:text-pb-red font-mono text-base leading-none px-1">×</button>
        )}
      </div>
      {isEmpty && isRoot && (
        <p className="text-pb-faintest font-mono text-[10.5px] mb-2">No filters yet. Click <span className="text-pb-faint">+ filter</span> to narrow your results.</p>
      )}
      <div className="flex flex-wrap gap-1.5 items-center">
        {(node.clauses || []).map((c, i) => (
          <div key={c.id} className="flex items-center gap-1.5">
            {i > 0 && (
              <span className="font-mono text-[10px] tracking-wide2 text-pb-faint px-1.5 py-0.5 rounded bg-pb-surface2/50">{node.op}</span>
            )}
            {c.type === 'leaf' ? (
              <FilterLeaf
                leaf={c}
                categories={categories}
                onChange={(next) => updateChild(c.id, next)}
                onRemove={() => updateChild(c.id, null)}
              />
            ) : (
              <FilterGroup
                node={c}
                categories={categories}
                onChange={(next) => updateChild(c.id, next)}
                onRemove={() => updateChild(c.id, null)}
                depth={depth + 1}
              />
            )}
          </div>
        ))}
      </div>
    </div>
  )
}

function FilterBar({ tree, categories, onChange, onClear }) {
  const count = treeLeafCount(tree)
  const empty = treeEmptyLeafCount(tree)
  return (
    <div className="pb-card p-3 mb-5">
      <FilterGroup
        node={tree}
        categories={categories}
        onChange={onChange}
        onRemove={() => {}}
        depth={0}
      />
      {empty > 0 && (
        <p data-testid="empty-filter-note" className="mt-2 text-[11.5px] text-pb-amber font-sans normal-case tracking-normal">
          {empty === 1 ? 'One filter has' : `${empty} filters have`} no number yet, so {empty === 1 ? 'it is' : 'they are'} left
          out of the results. Type a number, 0 included, to use {empty === 1 ? 'it' : 'them'}.
        </p>
      )}
      {count > 0 && (
        <div className="flex justify-end pt-2 mt-2 pb-hairline-t">
          <button onClick={onClear} className="font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text">Clear all filters</button>
        </div>
      )}
    </div>
  )
}

function SaveReportModal({ open, onClose, onSave, defaultTitle, initial }) {
  const [title, setTitle] = useState(initial?.title || defaultTitle || '')
  const [description, setDescription] = useState(initial?.description || '')
  const [visibility, setVisibility] = useState(initial?.visibility || 'club')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  useEffect(() => {
    if (open) {
      setTitle(initial?.title || defaultTitle || '')
      setDescription(initial?.description || '')
      setVisibility(initial?.visibility || 'club')
      setError(null)
    }
  }, [open, initial, defaultTitle])
  if (!open) return null
  const submit = async () => {
    if (title.trim().length < 2) { setError('Title is required'); return }
    setSaving(true); setError(null)
    try { await onSave({ title: title.trim(), description: description.trim() || null, visibility }) }
    catch (e) { setError(e.message); setSaving(false); return }
    setSaving(false)
  }
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div className="bg-pb-bg pb-card max-w-md w-full p-5" onClick={e => e.stopPropagation()}>
        <Label>{initial ? 'EDIT REPORT' : 'SAVE REPORT'}</Label>
        <h3 className="text-pb-text font-semibold text-lg mt-1 mb-4">{initial ? 'Update saved report' : 'Save this query'}</h3>
        <div className="flex flex-col gap-3">
          <div>
            <Label>Title</Label>
            <input className={inputCls + ' mt-1'} value={title} onChange={e => setTitle(e.target.value)} maxLength={120} />
          </div>
          <div>
            <Label>Description</Label>
            <textarea className={inputCls + ' mt-1'} rows="2" value={description} maxLength={500} onChange={e => setDescription(e.target.value)} placeholder="Optional context for whoever opens this report" />
          </div>
          <div>
            <Label>Visibility</Label>
            <div className="flex gap-2 mt-1">
              {['club','private'].map(v => (
                <button key={v} onClick={() => setVisibility(v)} className={`flex-1 py-1.5 font-mono text-[10.5px] tracking-wide2 rounded border ${visibility === v ? 'text-pb-text bg-pb-surface2 border-pb-hairline2' : 'text-pb-faint border-transparent hover:border-pb-hairline'}`}>
                  {v === 'club' ? 'CLUB · PUBLIC' : 'PRIVATE'}
                </button>
              ))}
            </div>
            <p className="text-[10px] text-pb-faintest mt-1">{visibility === 'club' ? 'Anyone visiting this club can view this report.' : 'Only you (when logged in) will see this report in the list.'}</p>
          </div>
          {error && <p className="text-pb-red text-sm">{error}</p>}
          <div className="flex gap-2 justify-end pt-2">
            <Btn onClick={onClose}>Cancel</Btn>
            <Btn primary onClick={submit} disabled={saving}>{saving ? 'Saving…' : (initial ? 'Update' : 'Save')}</Btn>
          </div>
        </div>
      </div>
    </div>
  )
}

// ─── Main page ────────────────────────────────────────────────────────────────

export default function StatLab() {
  const { clubSlug, reportSlug } = useParams()
  const sec = useSectionNames(clubSlug)
  const { club, orgId, inactive, notFound, locked, unlock, requestAccess } = useClub(clubSlug)
  useClubTheme(club) // every other club-slug page wears the club's colours + fonts; StatLab was the one that didn't
  const { org, seasons, loading: clubLoading } = useClubData(orgId)
  const { user } = useAuth()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  const [schema, setSchema] = useState(null)
  const [query, setQuery] = useState(() => decodeParamsToQuery(searchParams))
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(false)
  const [hasQueried, setHasQueried] = useState(false)
  const [error, setError] = useState(null)
  const [clientSort, setClientSort] = useState({ col: null, dir: null })
  const [currentPage, setCurrentPage] = useState(1)
  const [hasMore, setHasMore] = useState(false)

  const [reports, setReports] = useState([])
  const [reportsLoading, setReportsLoading] = useState(false)
  const [openReport, setOpenReport] = useState(null) // when viewing a saved report
  const [saveOpen, setSaveOpen] = useState(false)
  const [editingReport, setEditingReport] = useState(null)

  const [grades, setGrades] = useState([])
  const [gradeMeta, setGradeMeta] = useState(null)
  // What the last run actually counted, straight off the response.
  const [scope, setScope] = useState(null)
  const [activeDerived, setActiveDerived] = useState(null)
  // activePreset tracks the label of the most recently applied preset (the
  // non-derived buttons in REPORTS panel). Presets are stateless once applied,
  // so without this the page title can't show "Top run aggregates" / etc.
  const [activePreset, setActivePreset] = useState(null)
  const [openGroups, setOpenGroups] = useState(() => Object.fromEntries(PRESET_GROUPS.map(g => [g.key, g.defaultOpen])))
  const [showCustomise, setShowCustomise] = useState(false)

  const queryRef = useRef(query)
  queryRef.current = query

  const activeDerivedRef = useRef(activeDerived)
  activeDerivedRef.current = activeDerived

  // Forward ref to runQuery so effects declared before it can call it.
  const runQueryRef = useRef(null)

  // Arrival from Ask BetterIQ's "Send to StatLab" (services/iq_statlab.py). The
  // link is this page's own URL plus three keys read once here: `derived` (a
  // derived report to open), `run=1` (run it straight away instead of landing
  // on "Pick a report") and `title` (what the report was asked as). Captured on
  // the first render, because the URL sync below rewrites the address bar.
  const arrivalRef = useRef(null)
  if (arrivalRef.current === null) {
    arrivalRef.current = {
      run: searchParams.get('run') === '1',
      derived: searchParams.get('derived') || null,
      title: (searchParams.get('title') || '').slice(0, 90) || null,
      done: false,
    }
  }

  // Load schema once
  useEffect(() => {
    let cancelled = false
    api.statlabSchema().then(s => { if (!cancelled) setSchema(s) }).catch(() => {})
    return () => { cancelled = true }
  }, [])

  // Load grades whenever org changes
  useEffect(() => {
    if (!orgId) return
    api.getOrgGrades(orgId).then(setGrades).catch(() => setGrades([]))
  }, [orgId])

  // Which grade types and match types this club actually runs, and what it
  // counts by default. Same public endpoint every other stats screen reads, so
  // the Grade type control can say what "nothing ticked" means here.
  useEffect(() => {
    if (!orgId) return
    let cancelled = false
    api.orgGradeCategories(orgId)
      .then(d => { if (!cancelled) setGradeMeta(d) })
      .catch(() => { if (!cancelled) setGradeMeta(null) })
    return () => { cancelled = true }
  }, [orgId])

  // Load reports whenever org changes
  const refreshReports = useCallback(async () => {
    if (!orgId) return
    setReportsLoading(true)
    try { setReports(await api.statlabListReports(orgId)) }
    catch { setReports([]) }
    finally { setReportsLoading(false) }
  }, [orgId])
  useEffect(() => { refreshReports() }, [refreshReports])

  // Load a saved report when URL has reportSlug
  useEffect(() => {
    if (!orgId || !reportSlug) {
      setOpenReport(null)
      return
    }
    let cancelled = false
    api.statlabGetReport(reportSlug, orgId).then(r => {
      if (cancelled) return
      setOpenReport(r)
      setActivePreset(null)
      const incoming = r.query_json || {}
      const q = { ...DEFAULT_QUERY, ...incoming }
      // Migrate legacy reports (flat filters array) and ensure tree node ids
      if (incoming.filterTree) {
        q.filterTree = ensureTreeIds(incoming.filterTree)
      } else if (Array.isArray(incoming.filters) && incoming.filters.length) {
        q.filterTree = flatToTree(incoming.filters)
      } else {
        q.filterTree = emptyTree()
      }
      delete q.filters
      q.context = q.context || {}
      setQuery(q)
      // Auto-run so the user sees the saved results immediately instead of
      // landing on the "Pick a report" placeholder.
      runQueryRef.current?.(q, q.derived || null)
    }).catch(() => setOpenReport(null))
    return () => { cancelled = true }
  }, [orgId, reportSlug])

  const targetMeta = useMemo(() => TARGETS.find(t => t.key === query.target) || TARGETS[0], [query.target])
  const targetMetrics = useMemo(() => schema?.targets?.[query.target]?.metrics || [], [schema, query.target])
  // What Sort by offers: the metrics plus sort-only columns (the date on the
  // innings and spell lists). An older backend sends no `sorts`; fall back.
  const targetSorts = useMemo(() => schema?.targets?.[query.target]?.sorts || targetMetrics, [schema, query.target, targetMetrics])

  // If user switches target and the current sortBy isn't valid, snap to default
  useEffect(() => {
    if (!schema) return
    const t = schema.targets?.[query.target]
    const validMetrics = t?.sorts || t?.metrics || []
    if (!validMetrics.includes(query.sortBy)) {
      const def = schema.targets?.[query.target]?.default_sort || validMetrics[0]
      if (def) setQuery(q => ({ ...q, sortBy: def }))
    }
  }, [query.target, schema])

  // Sync URL whenever query changes
  useEffect(() => {
    if (reportSlug) return // when viewing a saved report, keep URL clean
    const p = encodeQueryToParams(query)
    setSearchParams(p, { replace: true })
  }, [query, reportSlug, setSearchParams])

  const runQuery = useCallback(async (overrideQuery, overrideDerived = undefined, page = 1) => {
    if (!orgId) return
    const q = overrideQuery || queryRef.current
    // undefined = preserve current derived; null = clear it; string = set new derived
    const useDerived = overrideDerived !== undefined ? overrideDerived : activeDerivedRef.current
    setLoading(true); setError(null); setHasQueried(true); setClientSort({ col: null, dir: null })
    setActiveDerived(useDerived)
    const cleaned = cleanTree(q.filterTree)
    try {
      let data
      if (useDerived) {
        data = await api.statlabDerived(orgId, useDerived, { limit: q.limit, page, context: q.context })
      } else {
        data = await api.statlabQuery(orgId, {
          target: q.target, sortBy: q.sortBy, sortDir: q.sortDir,
          limit: q.limit, page, filterTree: cleaned, context: q.context,
        })
      }
      setRows(data.rows)
      setHasMore(data.has_more)
      setCurrentPage(data.page)
      setScope(data.scope || null)
    } catch (e) {
      setError(e.message); setRows([]); setHasMore(false); setCurrentPage(1)
    } finally { setLoading(false) }
  }, [orgId])
  runQueryRef.current = runQuery

  // Run the report an Ask BetterIQ link carried in, once the club and the
  // schema are known (the schema says whether the derived report exists; an
  // unknown one falls back to the table in the URL rather than a 400).
  useEffect(() => {
    const a = arrivalRef.current
    if (!a?.run || a.done || !orgId || !schema || reportSlug) return
    a.done = true
    const derived = a.derived && schema.derived?.[a.derived] ? a.derived : null
    const q = queryRef.current
    const next = derived ? { ...q, filterTree: emptyTree() } : q
    if (derived) setQuery(next)
    setActivePreset(derived ? null : a.title)
    runQuery(next, derived)
  }, [orgId, schema, reportSlug, runQuery])

  const applyPreset = useCallback(async (preset) => {
    const next = {
      target: preset.target,
      sortBy: preset.sortBy,
      sortDir: preset.sortDir,
      limit: preset.limit || DEFAULT_QUERY.limit,
      filterTree: flatToTree(preset.filters || []),
      context: { ...(preset.context || {}) },
    }
    // A chosen player stays chosen: "pick a player, then look at them" means a
    // preset applied afterwards is about THAT player, where the table can take one.
    const cur = queryRef.current?.context || {}
    if (cur.player_id && (TARGET_GUIDE[preset.target] || FULL_GUIDE).player) {
      next.context.player_id = cur.player_id
      next.context.player_name = cur.player_name
    }
    setQuery(next)
    setActivePreset(preset.label || null)
    setOpenReport(null)
    if (reportSlug) navigate(`/${clubSlug}/statlab`, { replace: true })
    await runQuery(next, null)
  }, [runQuery, clubSlug, navigate, reportSlug])

  const applyDerived = useCallback(async (name) => {
    const cur = queryRef.current
    // A chosen player stays chosen on a report that can use one; the rest drop what they cannot read.
    const next = { ...cur, filterTree: emptyTree(), context: pruneContext(cur.context, guideFor(null, name), name) }
    setQuery(next)
    setActivePreset(null)
    await runQuery(next, name)
  }, [runQuery])

  const applyGroupItem = useCallback(async (item) => {
    if (item.type === 'derived') {
      await applyDerived(item.key)
    } else {
      await applyPreset(item)
    }
  }, [applyPreset, applyDerived])

  // Picking a tab now does something: it switches the table, keeps the
  // filters that still mean something for it (dropping the rest, so nothing
  // hidden keeps scoping the results), snaps the sort to one the table has,
  // and runs it straight away.
  const selectTarget = useCallback(async (key) => {
    const guide = TARGET_GUIDE[key] || FULL_GUIDE
    const tmeta = schema?.targets?.[key] || {}
    const valid = new Set(tmeta.metrics || [])
    const cur = queryRef.current
    const sortBy = valid.has(cur.sortBy) ? cur.sortBy : (tmeta.default_sort || [...valid][0] || cur.sortBy)
    const next = {
      ...cur,
      target: key,
      sortBy,
      filterTree: pruneTree(cur.filterTree, valid) || emptyTree(),
      context: pruneContext(cur.context, guide),
    }
    setQuery(next)
    setActivePreset(null)
    setOpenReport(null)
    setShowCustomise(true)
    if (reportSlug) navigate(`/${clubSlug}/statlab`, { replace: true })
    await runQuery(next, null)
  }, [schema, runQuery, reportSlug, navigate, clubSlug])

  const setPlayer = useCallback((p) => {
    setQuery(q => ({
      ...q,
      context: { ...(q.context || {}), player_id: p ? p.id : '', player_name: p ? p.name : '' },
    }))
  }, [])

  // "All rows" removes the key, so a saved report or link never carries an empty cap.
  const setPerPlayer = useCallback((v) => {
    setQuery(q => {
      const context = { ...(q.context || {}) }
      if (v) context.per_player = v
      else delete context.per_player
      return { ...q, context }
    })
  }, [])
  const showPerPlayer = !activeDerived && !!guideFor(query.target, activeDerived).perPlayer

  const changePage = useCallback((page) => {
    runQuery(undefined, undefined, page)
  }, [runQuery])

  const toggleGroup = (key) => setOpenGroups(prev => ({ ...prev, [key]: !prev[key] }))

  const resetAll = () => {
    setQuery(DEFAULT_QUERY)
    setRows([]); setHasQueried(false); setError(null); setActiveDerived(null)
    setActivePreset(null)
    setCurrentPage(1); setHasMore(false)
    setOpenReport(null)
    if (reportSlug) navigate(`/${clubSlug}/statlab`, { replace: true })
  }

  const handleColSort = (col) => {
    const dir = clientSort.col === col && clientSort.dir === 'desc' ? 'asc' : 'desc'
    setClientSort({ col, dir })
  }

  const sortedRows = useMemo(() => {
    if (!clientSort.col) return rows
    return [...rows].sort((a, b) => {
      const va = a[clientSort.col]
      const vb = b[clientSort.col]
      const nva = typeof va === 'number' ? va : parseFloat(va)
      const nvb = typeof vb === 'number' ? vb : parseFloat(vb)
      const an = isFinite(nva), bn = isFinite(nvb)
      if (an && bn) return clientSort.dir === 'asc' ? nva - nvb : nvb - nva
      const sa = String(va ?? ''), sb = String(vb ?? '')
      return clientSort.dir === 'asc' ? sa.localeCompare(sb) : sb.localeCompare(sa)
    })
  }, [rows, clientSort])

  // Columns to render in the results table
  const tableColumns = useMemo(() => {
    if (activeDerived && schema?.derived?.[activeDerived]) {
      // Skip player identity columns — those are rendered as the dim column already.
      const dimKeys = new Set(['player_id', 'player_name', 'player_a_id', 'player_a_name', 'player_b_id', 'player_b_name', 'pair',
        ...(DERIVED_DIMS[activeDerived] || []).map(c => c.key)])
      return schema.derived[activeDerived].columns.filter(c => !dimKeys.has(c.key))
    }
    const set = columnSetFor(query.target, query.sortBy)
    // Promote filtered fields and the active sort to the front
    const filteredKeys = treeFields(query.filterTree)
    const order = []
    // A column the row's identity already shows (the DATE of a list sorted by
    // date) is not repeated as a metric column.
    const seen = new Set(entityHeader(query.target, null).map(c => c.key))
    ;[...filteredKeys, query.sortBy, ...set].forEach(k => {
      if (!seen.has(k) && METRIC_LABELS[k]) { order.push(k); seen.add(k) }
    })
    return order.map(k => ({ key: k, ...METRIC_LABELS[k] }))
  }, [query, schema, activeDerived])

  const downloadCSV = () => {
    if (!sortedRows.length) return
    const dimCols = entityHeader(query.target, activeDerived)
    const cols = activeDerived
      ? schema.derived[activeDerived].columns.filter(c => !dimCols.some(d => d.key === c.key))
      : tableColumns
    const header = [...dimCols.map(c => c.label), ...cols.map(c => c.label || c.key)]
    const lines = [header.join(',')]
    sortedRows.forEach(row => {
      const left = dimCols.map(c => csvEscape(dimText(c.key, row)))
      const right = cols.map(c => csvEscape(row[c.key] ?? ''))
      lines.push([...left, ...right].join(','))
    })
    const blob = new Blob([lines.join('\n')], { type: 'text/csv' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `statlab_${activeDerived || query.target}_${Date.now()}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  const saveReport = useCallback(async (payload) => {
    const q = queryRef.current
    const cleanedTree = cleanTree(q.filterTree)
    const queryJson = {
      target: q.target,
      sortBy: q.sortBy,
      sortDir: q.sortDir,
      limit: q.limit,
      filterTree: cleanedTree,
      context: q.context || {},
      derived: activeDerived || null,
    }
    if (editingReport) {
      await api.statlabPatchReport(editingReport.id, { ...payload, query_json: queryJson })
    } else {
      await api.statlabCreateReport({ ...payload, query_json: queryJson })
    }
    setSaveOpen(false)
    setEditingReport(null)
    refreshReports()
  }, [editingReport, activeDerived, refreshReports])

  const deleteReport = useCallback(async (r) => {
    if (!window.confirm(`Delete saved report "${r.title}"?`)) return
    await api.statlabDeleteReport(r.id)
    refreshReports()
    if (openReport?.id === r.id) {
      setOpenReport(null)
      navigate(`/${clubSlug}/statlab`)
    }
  }, [refreshReports, openReport, navigate, clubSlug])

  if (locked) return <ClubPinGate slug={clubSlug} lockInfo={locked} unlock={unlock} requestAccess={requestAccess} />
  if (inactive) return <ClubInactive slug={clubSlug} />
  if (notFound) return <ClubInactive variant="notfound" slug={clubSlug} />
  if (clubLoading || !schema) return <PbSpinner message="Loading…" />

  const canSave = !!user && user.club_id === orgId

  // ─── Layout ────────────────────────────────────────────────────────────────
  return (
    <div className="min-h-screen bg-pb-bg text-pb-text">
      <main className="max-w-[1500px] mx-auto px-4 sm:px-6 py-6 sm:py-8">
        <PageHeader
          eyebrow={openReport
            ? 'SAVED REPORT'
            : (activeDerived || activePreset ? `${sec.name('statlab', 'STAT LAB').toUpperCase()} · REPORT` : `${sec.name('statlab', 'STAT LAB').toUpperCase()} · CUSTOM QUERY`)}
          title={openReport
            ? openReport.title
            : (activeDerived && schema?.derived?.[activeDerived]?.label
                ? schema.derived[activeDerived].label
                : (activePreset || 'Build your own table.'))}
          meta={openReport
            ? [
                <span key="d">{openReport.description || `${org?.name || ''} · saved report`}</span>,
                openReport.owner_name ? <span key="o">by {openReport.owner_name}</span> : null,
                <span key="v">{openReport.view_count || 0} view{(openReport.view_count || 0) === 1 ? '' : 's'}</span>,
              ].filter(Boolean)
            : (activeDerived && schema?.derived?.[activeDerived]
                ? [
                    schema.derived[activeDerived].description
                      ? <span key="d">{schema.derived[activeDerived].description}</span>
                      : null,
                    <span key="o">{org?.name || ''}</span>,
                  ].filter(Boolean)
                : (activePreset
                    ? [<span key="o">{org?.name || ''} · sorted by {(METRIC_LABELS[query.sortBy]?.label || query.sortBy).toLowerCase()} {query.sortDir === 'asc' ? '↑' : '↓'}</span>]
                    : [<span key="s">{org?.name || ''} · Filter, sort, discover, share.</span>]))
          }
          actions={openReport && canSave ? (
            <div className="flex gap-2">
              <Btn onClick={() => { setEditingReport(openReport); setSaveOpen(true) }}>Edit</Btn>
              <Btn onClick={() => deleteReport(openReport)}>Delete</Btn>
              <Btn onClick={() => { setOpenReport(null); navigate(`/${clubSlug}/statlab?${encodeQueryToParams(query).toString()}`) }}>Edit a copy</Btn>
            </div>
          ) : null}
        />

        {/* Target tabs — what one row of the table is. Picking one runs it and
            re-shapes the filter panel to the filters that apply. */}
        <div className="flex gap-1 pb-hairline-b overflow-x-auto pb-no-scrollbar" role="tablist" aria-label="Table type">
          {TARGETS.map(t => (
            <button key={t.key} role="tab" aria-selected={query.target === t.key && !activeDerived} data-target={t.key} onClick={() => selectTarget(t.key)}
              className={`relative px-3.5 py-2.5 text-[11px] font-mono font-semibold tracking-wide3 whitespace-nowrap transition ${query.target === t.key && !activeDerived ? 'text-pb-text' : 'text-pb-faint hover:text-pb-dim'}`}>
              {t.label.toUpperCase()}
              {query.target === t.key && !activeDerived && <span className="absolute left-2 right-2 -bottom-px h-[2px]" style={{ background: 'var(--pb-accent)' }} />}
            </button>
          ))}
        </div>

        {(() => {
          if (activeDerived) return <div className="mb-4" />
          const guide = TARGET_GUIDE[query.target] || FULL_GUIDE
          const seen = new Set()
          const starts = PRESET_GROUPS.flatMap(g => g.items)
            .filter(i => i.type === 'preset' && i.target === query.target && !seen.has(i.label) && seen.add(i.label))
            .slice(0, 6)
          return (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2 mt-3 mb-4" data-testid="statlab-target-guide">
              <p className="text-[12.5px] text-pb-dim leading-snug">
                <span className="text-pb-text font-semibold">{targetMeta.label}:</span> {guide.blurb}
                {guide.player && <span className="text-pb-faint"> Pick a player below to see only theirs.</span>}
              </p>
              {starts.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-[10px] tracking-wide3 text-pb-faintest">TRY</span>
                  {starts.map(item => (
                    <button key={item.label} onClick={() => applyPreset(item)}
                      className={`px-2 py-0.5 rounded-full border font-mono text-[10.5px] transition ${activePreset === item.label ? 'text-pb-accent border-pb-accent/60 bg-pb-accent/10' : 'text-pb-faint border-pb-hairline hover:text-pb-text hover:border-pb-hairline2'}`}>
                      {item.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )
        })()}

        <div className="grid grid-cols-1 xl:grid-cols-[320px_1fr] gap-5">
          {/* Left panel: REPORTS (primary) + SAVED REPORTS */}
          <div className="space-y-4">
            <Card title="REPORTS" pad="p-0">
              <div>
                {PRESET_GROUPS.map(group => {
                  const isOpen = openGroups[group.key]
                  return (
                    <div key={group.key} className="pb-hairline-b last:border-0">
                      <button
                        onClick={() => toggleGroup(group.key)}
                        className="w-full flex items-center gap-2 px-4 py-2.5 hover:bg-pb-surface2/60 transition text-left select-none"
                      >
                        <span className={`font-mono text-[10.5px] font-semibold tracking-wide3 flex-1 transition ${isOpen ? 'text-pb-text' : 'text-pb-dim'}`}>
                          {group.label.toUpperCase()}
                        </span>
                        <span className="font-mono text-[9px] text-pb-faintest tabular-nums">{group.items.length}</span>
                        <span className={`font-mono text-[11px] text-pb-faintest transition-transform duration-150 inline-block ${isOpen ? 'rotate-90' : ''}`}>›</span>
                      </button>
                      {isOpen && (
                        <div className="px-2 pb-2">
                          {group.items.map((item, idx) => {
                            const isActive = (item.type === 'derived' && activeDerived === item.key)
                              || (item.type === 'preset' && activePreset === item.label && !activeDerived && !openReport)
                            const isDerived = item.type === 'derived'
                            return (
                              <button
                                key={item.key || item.label + idx}
                                onClick={() => applyGroupItem(item)}
                                className={`w-full text-left flex items-start gap-1.5 px-2 py-1.5 rounded transition group ${isActive ? 'bg-pb-surface2' : 'hover:bg-pb-surface2/60'}`}
                              >
                                <span className={`font-mono text-[9px] mt-0.5 shrink-0 select-none ${isActive ? 'text-pb-accent' : 'text-pb-faintest group-hover:text-pb-dim'}`}>
                                  {isDerived ? '≈' : '·'}
                                </span>
                                <div className="flex-1 min-w-0">
                                  <div className={`font-mono text-[11px] tracking-wide leading-snug ${isActive ? 'text-pb-accent font-medium' : 'text-pb-faint group-hover:text-pb-text'}`}>
                                    {item.label}
                                  </div>
                                  {isDerived && item.description && (
                                    <div className="text-[9.5px] text-pb-faintest font-sans normal-case tracking-normal mt-0.5 leading-tight">
                                      {item.description}
                                    </div>
                                  )}
                                </div>
                              </button>
                            )
                          })}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            </Card>

            <Card title={`SAVED REPORTS · ${reports.length}`}>
              {reportsLoading
                ? <p className="text-pb-faintest font-mono text-[10.5px]">Loading…</p>
                : reports.length === 0
                  ? <p className="text-pb-faintest font-mono text-[10.5px]">No saved reports yet.</p>
                  : (
                    <ul className="flex flex-col gap-1">
                      {reports.map(r => (
                        <li key={r.id}>
                          <Link to={`/${clubSlug}/statlab/r/${r.slug}`} className="block px-2 py-1.5 rounded hover:bg-pb-surface2 transition">
                            <div className="font-semibold text-[12px] text-pb-text">{r.title}</div>
                            <div className="font-mono text-[10px] text-pb-faintest tracking-wide2">
                              {(r.owner_name || 'club')} · {r.view_count} view{r.view_count === 1 ? '' : 's'}
                            </div>
                          </Link>
                        </li>
                      ))}
                    </ul>
                  )
              }
            </Card>
          </div>

          {/* Right panel: customise drawer + results */}
          <div className="space-y-4">
            {/* Customise drawer — secondary, collapsed by default */}
            <div className="pb-card">
              <div className="w-full flex items-stretch">
                <button
                  onClick={() => setShowCustomise(v => !v)}
                  className="flex-1 flex items-center gap-2 px-4 py-2.5 hover:bg-pb-surface2/60 transition text-left select-none"
                >
                  <span className="font-mono text-[10.5px] font-semibold tracking-wide3 flex-1 text-pb-dim">
                    {showCustomise ? 'CUSTOMISE QUERY' : '+ BUILD CUSTOM QUERY'}
                  </span>
                  {(() => {
                    const fc = treeLeafCount(query.filterTree)
                    const cc = summarizeContextChips(query.context, seasons, grades, gradeMeta?.available_competitions).length
                    const total = fc + cc
                    const accent = total > 0
                    return (
                      <span className={`font-mono text-[10px] tracking-wide2 px-2 py-0.5 rounded-full border ${accent ? 'text-pb-accent border-pb-accent/60 bg-pb-accent/10' : 'text-pb-faintest border-pb-hairline'}`}>
                        {total === 0 ? 'No filters' : `${total} filter${total === 1 ? '' : 's'} active`}
                      </span>
                    )
                  })()}
                  <span className={`font-mono text-[11px] text-pb-faintest transition-transform duration-150 inline-block ${showCustomise ? 'rotate-90' : ''}`}>›</span>
                </button>
                {(activeDerived || activePreset || openReport || treeLeafCount(query.filterTree) > 0 || summarizeContextChips(query.context, seasons, grades, gradeMeta?.available_competitions).length > 0) && (
                  <button
                    onClick={resetAll}
                    title="Reset report, filters and context"
                    className="px-3 font-mono text-[10.5px] tracking-wide2 text-pb-faint hover:text-pb-text border-l border-pb-hairline hover:bg-pb-surface2/60 transition"
                  >
                    RESET
                  </button>
                )}
              </div>
              {showCustomise && (
                <div className="px-4 pb-4 pt-3 pb-hairline-t space-y-3">
                  {/* One player first — everything below then narrows their rows. */}
                  {guideFor(query.target, activeDerived).player && (
                    <PlayerPicker
                      orgId={orgId}
                      playerId={query.context?.player_id}
                      playerName={query.context?.player_name}
                      onChange={setPlayer}
                      hint={activeDerived ? (DERIVED_PLAYER_HINT[activeDerived] || PAIR_PLAYER_HINT) : PLAYER_FILTER_HINT[query.target]}
                    />
                  )}
                  {/* Sort + Direction + Per player + Limit on one row */}
                  <div className={`grid grid-cols-1 ${showPerPlayer ? 'sm:grid-cols-[1fr_auto_auto_auto]' : 'sm:grid-cols-[1fr_auto_auto]'} gap-2 items-end`}>
                    <div>
                      <Label>Sort by</Label>
                      <select className={selectCls + ' mt-1'} value={query.sortBy} onChange={e => setQuery(q => ({ ...q, sortBy: e.target.value }))}>
                        {targetSorts.map(m => <option key={m} value={m}>{METRIC_LABELS[m]?.label || m}</option>)}
                      </select>
                    </div>
                    <div>
                      <Label>Direction</Label>
                      <div className="flex gap-1 mt-1" role="group" aria-label="Sort direction">
                        {['desc','asc'].map(d => (
                          <button key={d} onClick={() => setQuery(q => ({ ...q, sortDir: d }))}
                            aria-pressed={query.sortDir === d}
                            title={dirLabel(query.sortBy, d)}
                            className={`px-2.5 py-1.5 font-mono text-[10px] tracking-wide2 rounded border transition whitespace-nowrap ${query.sortDir === d ? 'text-pb-text bg-pb-surface2 border-pb-hairline2' : 'text-pb-faint border-pb-hairline hover:border-pb-hairline2'}`}>
                            {d === 'desc' ? '↓' : '↑'} {dirLabel(query.sortBy, d)}
                          </button>
                        ))}
                      </div>
                    </div>
                    {showPerPlayer && (
                      <div>
                        <Label>Per player</Label>
                        <select aria-label="Rows per player"
                                className={`${selectCls} mt-1 w-28 ${isFieldActive(query.context?.per_player) ? activeFieldCls : ''}`}
                                value={query.context?.per_player ? String(query.context.per_player) : ''}
                                onChange={e => setPerPlayer(e.target.value)}>
                          {PER_PLAYER_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                        </select>
                      </div>
                    )}
                    <div>
                      <Label>Limit</Label>
                      <select aria-label="Limit" className={selectCls + ' mt-1 w-28'} value={query.limit} onChange={e => setQuery(q => ({ ...q, limit: Number(e.target.value) }))}>
                        {[25, 50, 100, 200, 500].map(n => <option key={n} value={n}>{limitLabel(query.sortBy, query.sortDir, n)}</option>)}
                      </select>
                    </div>
                  </div>

                  {/* Filter bar — categorised picker, nested AND/OR */}
                  <FilterBar
                    tree={query.filterTree}
                    categories={categoriesForTarget(targetMetrics)}
                    onChange={(tree) => setQuery(q => ({ ...q, filterTree: tree }))}
                    onClear={() => setQuery(q => ({ ...q, filterTree: emptyTree() }))}
                  />

                  {/* Context filters */}
                  <div>
                    <Label>Context</Label>
                    <div className="mt-1 p-3 pb-card">
                      <ContextFiltersPanel
                        ctx={query.context || {}}
                        onChange={ctx => setQuery(q => ({ ...q, context: ctx }))}
                        seasons={seasons}
                        grades={grades}
                        targetShape={targetMeta.shape}
                        guide={guideFor(query.target, activeDerived)}
                        target={query.target}
                        activeDerived={activeDerived}
                        orgId={orgId}
                        gradeMeta={gradeMeta}
                      />
                    </div>
                  </div>

                  {/* Action buttons */}
                  <div className="flex gap-2">
                    <Btn primary onClick={() => runQuery()} className="flex-1" disabled={loading}>
                      {loading ? 'Running…' : 'Run query →'}
                    </Btn>
                    <Btn onClick={resetAll}>Reset</Btn>
                    {canSave && hasQueried && rows.length > 0 && (
                      <Btn onClick={() => { setEditingReport(null); setSaveOpen(true) }}>Save…</Btn>
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* Results */}
            {!hasQueried && !loading && (
              <div className="pb-card p-8 flex flex-col items-center justify-center text-center gap-3" style={{ minHeight: 320 }}>
                <Label>READY</Label>
                <p className="text-pb-dim text-[15px]">
                  Pick a report from the <span className="text-pb-text font-semibold">REPORTS</span> panel
                  {' '}<span className="hidden xl:inline">on the left</span><span className="xl:hidden">above</span>,
                  {' '}or click <span className="text-pb-text font-semibold">+ Build custom query</span> to build your own.
                </p>
              </div>
            )}

            {loading && <PbSpinner message="Querying…" />}

            {error && <p className="text-pb-red text-sm py-4">{error}</p>}

            {hasQueried && !loading && !error && sortedRows.length === 0 && (
              <div className="pb-card p-8 text-center">
                <p className="text-pb-faint">No results match your filters.</p>
              </div>
            )}

            {sortedRows.length > 0 && (
              <div className="pb-card">
                <div className="flex items-start justify-between gap-3 px-5 sm:px-6 py-3.5 pb-hairline-b">
                  <div className="flex flex-col gap-1 min-w-0">
                    <div className="flex items-center gap-3">
                      <Label>
                        {(() => {
                          const unit = activeDerived ? (DERIVED_UNITS[activeDerived] || ((PAIR_DERIVED.has(activeDerived) || DUO_DERIVED[activeDerived]) ? 'PAIRS' : 'PLAYERS')) : (targetMeta.shape === 'list' ? 'ROWS' : 'GROUPS')
                          const reportName = activeDerived
                            ? schema?.derived?.[activeDerived]?.label
                            : (openReport ? openReport.title : activePreset)
                          return `${sortedRows.length} ${unit}${reportName ? ' · ' + String(reportName).toUpperCase() : ''}`
                        })()}
                      </Label>
                      {(currentPage > 1 || hasMore) && (
                        <span className="font-mono text-[10px] text-pb-faintest">PAGE {currentPage}{hasMore ? '' : ' · END'}</span>
                      )}
                    </div>
                    {(() => {
                      // Description line: derived has a schema description; preset shows
                      // "sorted by X"; saved reports show stored description.
                      let desc = ''
                      if (activeDerived) {
                        desc = schema?.derived?.[activeDerived]?.description || ''
                      } else if (openReport) {
                        desc = openReport.description || ''
                      } else if (activePreset) {
                        const sortLabel = (METRIC_LABELS[query.sortBy]?.label || query.sortBy).toLowerCase()
                        desc = `Sorted by ${sortLabel}, ${dirLabel(query.sortBy, query.sortDir).toLowerCase()}.`
                      }
                      if (!desc) return null
                      return (
                        <p className="text-[11.5px] text-pb-faint font-sans normal-case tracking-normal max-w-2xl leading-snug">
                          {desc}
                        </p>
                      )
                    })()}
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    <span className="font-mono text-2xs tracking-wide2 text-pb-faintest hidden sm:inline">
                      {activeDerived
                        ? ''
                        : `SORTED BY ${(METRIC_LABELS[query.sortBy]?.label || query.sortBy).toUpperCase()} ${query.sortDir === 'asc' ? '↑' : '↓'}`}
                    </span>
                    {canSave && (
                      <Btn primary onClick={() => { setEditingReport(null); setSaveOpen(true) }}>
                        Save report
                      </Btn>
                    )}
                    <button onClick={downloadCSV} className="font-mono text-[10.5px] tracking-wide2 text-pb-faint hover:text-pb-text px-2 py-1 rounded border border-pb-hairline hover:border-pb-hairline2 transition">
                      CSV
                    </button>
                  </div>
                </div>
                {(() => {
                  const ctxChips = summarizeContextChips(query.context, seasons, grades, gradeMeta?.available_competitions)
                  const fc = treeLeafCount(query.filterTree)
                  if (ctxChips.length === 0 && fc === 0) return null
                  return (
                    <div className="px-5 sm:px-6 py-3 pb-hairline-b bg-pb-surface2/20">
                      <div className="flex items-start gap-2 flex-wrap">
                        <span className="font-mono text-[10px] tracking-wide3 text-pb-faintest mt-1 shrink-0">FILTERS ·</span>
                        {ctxChips.map(chip => (
                          <button
                            key={chip.key}
                            onClick={() => {
                              const nextCtx = { ...(query.context || {}) }
                              ;(chip.keys || [chip.key]).forEach(k => {
                                nextCtx[k] = CONTEXT_BOOL_KEYS.has(k) ? false : (CONTEXT_ARRAY_KEYS.has(k) ? [] : '')
                              })
                              const nextQ = { ...query, context: nextCtx }
                              setQuery(nextQ)
                              runQuery(nextQ)
                            }}
                            title="Remove this filter"
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-pb-hairline2 bg-pb-surface2/60 font-mono text-[10.5px] text-pb-text hover:bg-pb-surface2 transition"
                          >
                            {chip.label}
                            <span className="text-pb-faintest">×</span>
                          </button>
                        ))}
                        {fc > 0 && (
                          <button
                            onClick={() => {
                              const nextQ = { ...query, filterTree: emptyTree() }
                              setQuery(nextQ)
                              runQuery(nextQ)
                            }}
                            title="Clear metric filters"
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-pb-hairline2 bg-pb-surface2/60 font-mono text-[10.5px] text-pb-text hover:bg-pb-surface2 transition"
                          >
                            {fc} metric filter{fc === 1 ? '' : 's'}
                            <span className="text-pb-faintest">×</span>
                          </button>
                        )}
                        <button
                          onClick={resetAll}
                          className="ml-auto font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text px-2 py-0.5 rounded transition"
                        >
                          RESET ALL
                        </button>
                      </div>
                    </div>
                  )
                })()}
                {(() => {
                  // What the figures leave out, and the cases a filter genuinely can't be
                  // answered — better said out loud than left as an unexplained empty table.
                  const note = scopeNote(scope, 'Grade type')
                  const aggregateOnly = query.target === 'family_career' || query.target === 'family_season'
                  const formatUnanswerable = !!scope?.format_active && aggregateOnly
                  // A competition belongs to a grade; these reports sum season totals, which
                  // belong to none. The picker is not offered on them, so this is only reached by
                  // an old link or saved report that carries one.
                  const competitionUnanswerable = !!scope?.competition_active
                    && !!guideFor(query.target, activeDerived).noCompetition
                  // On a career or season table a competition pick leaves out history that is
                  // filed under no competition (season totals with no scorecards, imports), so
                  // the figures stop adding up to the career. Ticking every competition counts it.
                  const offered = (gradeMeta?.available_competitions || []).map(c => String(c.id))
                  const pickedIds = (scope?.competitions || []).map(String)
                  const coversAll = offered.length > 0 && offered.every(id => pickedIds.includes(id))
                  const historyLeftOut = !!scope?.competition_active && !coversAll && !competitionUnanswerable
                    && !activeDerived && (query.target === 'player_career' || query.target === 'player_season')
                  const lines = []
                  if (formatUnanswerable) {
                    lines.push('A match type is a property of each fixture, and this target sums season totals, which carry no format. Use Family by grade, or a player target, to read a format split.')
                  } else if (note) {
                    lines.push(note)
                  }
                  if (competitionUnanswerable) {
                    lines.push('A competition is a property of each grade, and this report sums season totals, which belong to no grade. Use Family by grade, or a player target, to read a competition split.')
                  } else if (historyLeftOut) {
                    lines.push('Season totals and imported history are not filed under a competition, so they are left out while one is picked. Tick every competition to count them.')
                  }
                  if (!lines.length) return null
                  return (
                    <div className="px-5 sm:px-6 py-2 pb-hairline-b text-[11px] text-pb-faint flex flex-col gap-1">
                      {lines.map(l => <div key={l}>{l}</div>)}
                    </div>
                  )
                })()}
                <ResultsTable
                  rows={sortedRows}
                  columns={tableColumns}
                  target={query.target}
                  activeDerived={activeDerived}
                  clientSort={clientSort}
                  onSort={handleColSort}
                  sortBy={query.sortBy}
                  clubSlug={clubSlug}
                  rowOffset={(currentPage - 1) * query.limit}
                />
                {(currentPage > 1 || hasMore) && (
                  <div className="flex items-center justify-center gap-2 px-5 py-3 pb-hairline-t">
                    <button
                      onClick={() => changePage(currentPage - 1)}
                      disabled={currentPage <= 1 || loading}
                      className="font-mono text-[10.5px] tracking-wide2 px-3 py-1.5 rounded border border-pb-hairline hover:border-pb-hairline2 text-pb-faint hover:text-pb-text transition disabled:opacity-30 disabled:cursor-not-allowed"
                    >
                      ← Prev
                    </button>
                    <span className="font-mono text-[10.5px] text-pb-faint px-2">Page {currentPage}</span>
                    <button
                      onClick={() => changePage(currentPage + 1)}
                      disabled={!hasMore || loading}
                      className="font-mono text-[10.5px] tracking-wide2 px-3 py-1.5 rounded border border-pb-hairline hover:border-pb-hairline2 text-pb-faint hover:text-pb-text transition disabled:opacity-30 disabled:cursor-not-allowed"
                    >
                      Next →
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </main>

      <SaveReportModal
        open={saveOpen}
        onClose={() => { setSaveOpen(false); setEditingReport(null) }}
        onSave={saveReport}
        defaultTitle={defaultTitleFor(query, activeDerived, schema)}
        initial={editingReport}
      />
    </div>
  )
}

// ─── Results table ────────────────────────────────────────────────────────────

function entityHeader(target, activeDerived) {
  if (activeDerived && DERIVED_DIMS[activeDerived]) return DERIVED_DIMS[activeDerived]
  if (activeDerived && DUO_DERIVED[activeDerived]) {
    const [a, b] = DUO_DERIVED[activeDerived]
    return [{ key: 'player_a_name', label: a }, { key: 'player_b_name', label: b }]
  }
  if (activeDerived && PAIR_DERIVED.has(activeDerived)) {
    return [{ key: 'pair', label: 'PAIR' }]
  }
  switch (target) {
    case 'player_career':
      return [{ key: 'player_name', label: 'PLAYER' }]
    case 'player_season':
      return [{ key: 'player_name', label: 'PLAYER' }, { key: 'season_name', label: 'SEASON' }]
    case 'player_grade':
      return [{ key: 'player_name', label: 'PLAYER' }, { key: 'display_grade_name', label: 'GRADE' }]
    case 'family_career':
      return [{ key: 'family_name', label: 'FAMILY' }, { key: 'members', label: 'MEMBERS' }]
    case 'family_season':
      return [{ key: 'family_name', label: 'FAMILY' }, { key: 'season_name', label: 'SEASON' }, { key: 'members', label: 'MEMBERS' }]
    case 'family_grade':
      return [{ key: 'family_name', label: 'FAMILY' }, { key: 'display_grade_name', label: 'GRADE' }, { key: 'members', label: 'MEMBERS' }]
    case 'innings_list':
      return [
        { key: 'player_name', label: 'PLAYER' },
        { key: 'opposition',  label: 'VS' },
        { key: 'grade_name',  label: 'GRADE' },
        { key: 'played_at',   label: 'DATE' },
        { key: 'dismissal_type', label: 'OUT' },
      ]
    case 'spell_list':
      return [
        { key: 'player_name', label: 'PLAYER' },
        { key: 'opposition',  label: 'VS' },
        { key: 'grade_name',  label: 'GRADE' },
        { key: 'played_at',   label: 'DATE' },
      ]
    case 'team_innings_list':
      return [
        { key: 'batting_team', label: 'TEAM' },
        { key: 'against',      label: 'VS' },
        { key: 'grade_name',   label: 'GRADE' },
        { key: 'played_at',    label: 'DATE' },
        { key: 'result',       label: 'OUR RESULT' },
      ]
    case 'match_list':
      return [
        { key: 'opposition', label: 'VS' },
        { key: 'venue',      label: 'VENUE' },
        { key: 'grade_name', label: 'GRADE' },
        { key: 'played_at',  label: 'DATE' },
        { key: 'result',     label: 'RESULT' },
      ]
    case 'partnership_list':
      return [
        { key: 'pair',       label: 'PAIR' },
        { key: 'opposition', label: 'VS' },
        { key: 'grade_name', label: 'GRADE' },
        { key: 'played_at',  label: 'DATE' },
      ]
    default:
      return [{ key: 'player_name', label: 'NAME' }]
  }
}

// The tables whose every row IS a match (or one side's innings in it): a row opens that
// match's scorecard. A click that lands on a link inside the row still goes to the link, and
// Enter opens it from the keyboard. Same behaviour as a partnership row on Records.
const SCORECARD_TARGETS = new Set(['team_innings_list', 'match_list'])

// A spell whose figures break a rule of the game (services/spell_check.py):
// shown, never hidden unasked, with what is wrong. "Figures that add up only"
// leaves these out of the table.
const FIGURES_CHECK_WORDS = {
  maidens_over_overs: 'More maidens than overs',
  maidens_with_runs: 'All maidens, yet runs conceded',
  over_limit: 'More overs than a bowler may bowl',
}
function FiguresFlag({ row }) {
  let words = FIGURES_CHECK_WORDS[row?.figures_check]
  if (!words) return null
  // The limit is read off the grade's own games, so say what it is and why.
  if (row.figures_check === 'over_limit' && row.bowler_limit) {
    words = `${words} (${row.bowler_limit} in this grade's ${row.innings_overs ? `${Number(row.innings_overs)}-over ` : ''}games)`
  }
  return (
    <span data-testid="figures-flag" title="These figures cannot be right. The scorecard needs fixing."
      className="block text-[10.5px] font-normal mt-0.5" style={{ color: 'var(--pb-amber)' }}>
      Doesn't add up: {words.toLowerCase()}
    </span>
  )
}
FiguresFlag.displayName = 'FiguresFlag'

function ResultsTable({ rows, columns, target, activeDerived, clientSort, onSort, sortBy, clubSlug, rowOffset = 0 }) {
  const navigate = useNavigate()
  const opensScorecard = !activeDerived && SCORECARD_TARGETS.has(target)
  const dimCols = activeDerived
    ? (DERIVED_DIMS[activeDerived] || DUO_DERIVED[activeDerived]
        ? entityHeader(target, activeDerived)
        : PAIR_DERIVED.has(activeDerived)
            ? [{ key: 'pair', label: 'PAIR' }]
            : [{ key: 'player_name', label: 'PLAYER' }])
    : entityHeader(target, null)
  return (
    <div className="overflow-x-auto pb-scroll">
      <table className="w-full text-[13px]">
        <thead>
          <tr className="text-pb-faint font-mono text-[10px] tracking-wide3 text-left bg-pb-surface2/40">
            <th className="py-3 pl-5 w-8">#</th>
            {dimCols.map(dc => (
              <th key={dc.key} className="py-3 font-medium pr-3">{dc.label}</th>
            ))}
            {columns.map(col => (
              <th key={col.key} onClick={() => onSort(col.key)}
                className="py-3 text-right font-medium cursor-pointer hover:text-pb-text pr-3 select-none"
                style={{ color: (clientSort.col === col.key || sortBy === col.key) ? 'var(--pb-accent)' : undefined }}
              >
                {col.short || col.label}{clientSort.col === col.key ? (clientSort.dir === 'asc' ? ' ↑' : ' ↓') : ''}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => {
            const gameId = opensScorecard ? row.game_id : null
            const open = () => navigate(`/games/${gameId}`)
            return (
            <tr key={i} className={`${i ? 'pb-hairline-t' : ''} hover:bg-pb-surface2${gameId ? ' cursor-pointer' : ''}`}
              {...(gameId ? {
                tabIndex: 0,
                title: 'Open the scorecard',
                'data-game-id': gameId,
                onClick: e => { if (!e.target.closest('a')) open() },
                onKeyDown: e => { if (e.key === 'Enter' && e.target === e.currentTarget) open() },
              } : {})}>
              <td className="py-2.5 pl-5 font-mono text-pb-faintest">{rowOffset + i + 1}</td>
              {dimCols.map((dc, di) => (
                <td key={dc.key} className="py-2.5 pr-3 font-medium text-pb-text">
                  {renderDimCell(dc.key, row, clubSlug)}
                  {di === 0 && <FiguresFlag row={row} />}
                </td>
              ))}
              {columns.map(col => (
                <td key={col.key} className="py-2.5 pr-3 text-right">
                  {col.links && Array.isArray(row[col.links]) && row[col.links].length ? (
                    // A column the server pairs with a list of matches (the hat-trick board): each opens its
                    // scorecard. The text column beside it is what sorting and the CSV read.
                    <span className="font-mono pb-num">
                      {row[col.links].map((m, mi) => (
                        <span key={m.game_id} className="whitespace-nowrap">
                          {mi > 0 && ', '}
                          <Link to={`/games/${m.game_id}`} data-testid="statlab-match-link"
                            className="text-pb-accent hover:underline">{m.label || 'Scorecard'}</Link>
                        </span>
                      ))}
                    </span>
                  ) : (
                  <span className={`font-mono pb-num ${(clientSort.col === col.key || (sortBy === col.key && !clientSort.col)) ? 'font-bold' : ''}`}
                        style={{ color: (clientSort.col === col.key || (sortBy === col.key && !clientSort.col)) ? 'var(--pb-accent)' : 'var(--pb-text)' }}>
                    {formatCell(row[col.key], col)}
                  </span>
                  )}
                </td>
              ))}
            </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function formatCell(v, col) {
  if (v == null || v === '') return '—'
  // Season labels → canonical "YYYY/YY" (matches dropdowns and the rest of the app).
  if (col?.key === 'season_name') return formatSeason(v)
  // Overs are base-6 cricket notation (10.2 = 10 overs 2 balls), never a decimal.
  if (col?.key === 'overs') return fmtOvers(v)
  // Averages / strike rates / economy → always 2 decimals.
  if (col?.decimal) return fmt2(v)
  if ((col?.key === 'played_at' || col?.key === 'first_game' || col?.key === 'last_game') && typeof v === 'string') {
    try { return new Date(v).toISOString().slice(0, 10) } catch { return v }
  }
  // Numeric counts (runs, wickets, matches, balls…) → thousands separators.
  // Leave non-numeric values (e.g. best-bowling "5/28" strings) untouched.
  if (typeof v === 'number' || (typeof v === 'string' && v !== '' && !Number.isNaN(Number(v)))) {
    return fmtCount(v)
  }
  return v
}

// Plain-text value of a dimension cell, for the CSV export. Mirrors the
// fallbacks in renderDimCell: the pair column is built from the two batter
// names, there is no `pair` field on the row itself.
function dimText(key, row) {
  if (key === 'pair') {
    const a = row.player_a_name || row.batter1_name
    const b = row.player_b_name || row.batter2_name
    return [a, b].filter(Boolean).join(' & ')
  }
  if (key === 'player_name') return row.player_name || row.name || ''
  return row[key] ?? ''
}

function renderDimCell(key, row, clubSlug) {
  if (key === 'player_a_name') {
    const name = row.player_a_name || '—'
    return row.player_a_id
      ? <Link to={`/players/${row.player_a_id}`} className="text-pb-text hover:text-pb-accent">{name}</Link>
      : name
  }
  if (key === 'player_b_name') {
    const name = row.player_b_name || '—'
    return row.player_b_id
      ? <Link to={`/players/${row.player_b_id}`} className="text-pb-text hover:text-pb-accent">{name}</Link>
      : name
  }
  if (key === 'pair') {
    const a = row.player_a_name || row.batter1_name
    const b = row.player_b_name || row.batter2_name
    const aId = row.player_a_id || row.batter1_id
    const bId = row.player_b_id || row.batter2_id
    return (
      <span>
        {aId ? <Link to={`/players/${aId}`} className="text-pb-text hover:text-pb-accent">{a}</Link> : a}
        <span className="text-pb-faintest"> & </span>
        {bId ? <Link to={`/players/${bId}`} className="text-pb-text hover:text-pb-accent">{b}</Link> : b}
      </span>
    )
  }
  if (key === 'player_name' && row.player_id) {
    return <Link to={`/players/${row.player_id}`} className="text-pb-text hover:text-pb-accent">{row.player_name || row.name}</Link>
  }
  if (key === 'family_name') {
    return <span className="text-pb-text">{row.family_name || '—'}</span>
  }
  if (key === 'members') {
    return <span className="text-pb-faint text-xs">{row.members || '—'}</span>
  }
  if (key === 'result') {
    const r = row.result
    if (r === 'won') return <span className="text-pb-green">Won</span>
    if (r === 'lost') return <span className="text-pb-red">Lost</span>
    return <span className="text-pb-dim">{r || '—'}</span>
  }
  if (key === 'played_at' && row.played_at) {
    try { return new Date(row.played_at).toISOString().slice(0, 10) } catch { return row.played_at }
  }
  return row[key] || '—'
}

function defaultTitleFor(q, activeDerived, schema) {
  if (activeDerived && schema?.derived?.[activeDerived]) return schema.derived[activeDerived].label
  const t = TARGETS.find(x => x.key === q.target)?.label || 'Query'
  const sb = METRIC_LABELS[q.sortBy]?.label || q.sortBy
  return `${t} — ${sb}`
}
