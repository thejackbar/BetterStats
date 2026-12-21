// The `review` object the Round Review layouts (round-review-templates.jsx) draw,
// built from one round saved in the Performance Tracker (routers/performance.py)
// and what the Data step typed over it.
//
// Every figure comes from the pulls stored on the round and is ranked by
// lib/performanceRound.js, the same reading the tracker page shows, so a post
// can never name a different top score from the page it was made from.
import { roundView, winText, seasonBoards, milestoneRows, LEADER_TABLES, ordinal } from '../lib/performanceRound'

function splitName(name) {
  const parts = String(name || '').trim().split(/\s+/)
  if (parts.length < 2) return { first: '', last: parts[0] || '' }
  return { first: parts.slice(0, -1).join(' '), last: parts[parts.length - 1] }
}

// Every candidate for Player of the Round, best first, each with a stable key.
export function reviewPerformers(round, library, keys) {
  if (!round) return []
  return roundView(round.data, library, keys).performers.map(p => ({ ...p, key: `${p.compKey}:${p.match_id}:${p.name}` }))
}

// The round's headlines, one line each, in the order a wrap reads.
export function defaultHeadlines(round, keys) {
  if (!round) return []
  const v = roundView(round.data, null, keys)
  const out = []
  if (v.topScore) out.push(`${v.topScore.name} ${v.topScore.line} for ${v.topScore.team}`)
  if (v.bestBowl) out.push(`${v.bestBowl.name} ${v.bestBowl.line} for ${v.bestBowl.team}`)
  for (const m of v.milestones.filter(x => x.kind === 'hat_trick').slice(0, 1)) out.push(`Hat-trick for ${m.name} (${m.team})`)
  if (v.biggest) out.push(`${winText(v.biggest)}`)
  if (v.closest && v.closest !== v.biggest) out.push(`Thriller: ${winText(v.closest)}`)
  for (const u of v.upsets.slice(0, 1)) out.push(`Upset: ${u.winner} knock off ${u.loser}`)
  return out.slice(0, 5)
}

// ── Rows the person keeps, retypes or adds ──────────────────────────────────
// Each list layout (RV2, RV5, RV6, RV7, RV9) draws rows from the round. The
// Data step can take a row off the post, retype its words, or add a row of its
// own (a blank milestone, say), held in `opts.rows[list]`:
//   { hide: [key...], edits: { key: { field: text } }, added: [{ id, ...fields }] }
// A key is made from the row as the round read it, never from typed words, so
// an edit does not lose its row. Figures still come from the round unless the
// person types over them, and the Data step says which rows are theirs.
export const ROW_LISTS = {
  RV2: [['scores', 'Top scores', 5], ['bowling', 'Best bowling', 5]],
  RV5: [['results', 'Results', 10]],
  RV6: [['board', 'Leaderboard', 8]],
  RV7: [['milestones', 'Milestones', 8]],
  RV9: [['fixtures', 'Fixtures', 10]],
}

// The words a row can be retyped in, per list. `add` says whether a row of
// one's own can be added (results and fixtures carry two sides and crests, so
// they are taken off or retyped only).
export const ROW_FIELDS = {
  scores: { add: true, fields: [['name', 'Player'], ['team', 'Club'], ['opp', 'Against'], ['figure', 'Score']] },
  bowling: { add: true, fields: [['name', 'Player'], ['team', 'Club'], ['opp', 'Against'], ['figure', 'Figures']] },
  milestones: { add: true, fields: [['name', 'Player'], ['club', 'Club'], ['title', 'Milestone'], ['detail', 'Detail']] },
  board: { add: true, fields: [['name', 'Player'], ['club', 'Club'], ['value', 'Figure']] },
  results: { add: false, fields: [['homeScore', 'Home score'], ['awayScore', 'Away score'], ['margin', 'Result line']] },
  fixtures: { add: false, fields: [['when', 'When'], ['venue', 'Venue']] },
}

const KEY_OF = {
  scores: r => [r.comp, r.name, r.team, r.opp],
  bowling: r => [r.comp, r.name, r.team, r.opp],
  milestones: r => [r.compKey, r.scope, r.stat, r.name, r.title],
  board: r => [r.name, r.club],
  results: r => [r.comp, r.home, r.away],
  fixtures: r => [r.comp, r.home, r.away],
}

function keyed(list, rows) {
  const seen = {}
  return rows.map(r => {
    const base = (KEY_OF[list] || (() => []))(r).map(x => String(x ?? '')).join('|')
    seen[base] = (seen[base] || 0) + 1
    return { ...r, rowKey: seen[base] > 1 ? `${base}#${seen[base]}` : base }
  })
}

// A row the person added, shaped like the round's rows of that list.
function ownRow(list, a) {
  const row = { ...a, rowKey: `own:${a.id}`, own: true }
  if (list === 'milestones') row.scope = row.scope || 'own'
  return row
}

// The list as the post draws it: the round's rows less those taken off, with
// typed words over them, then the person's own rows in the order added.
export function applyRows(list, rows, opts = {}) {
  const pick = (opts.rows || {})[list] || {}
  const hide = new Set(pick.hide || [])
  const edits = pick.edits || {}
  const added = (pick.added || []).filter(a => (ROW_FIELDS[list]?.fields || []).some(([f]) => String(a[f] || '').trim()))
  const kept = keyed(list, rows).filter(r => !hide.has(r.rowKey)).map(r => (edits[r.rowKey] ? { ...r, ...edits[r.rowKey], edited: true } : r))
  return [...kept, ...added.map(a => ownRow(list, a))]
}

// Every list of the round before any row is taken off or retyped, keyed, for
// the Data step's row picker. Same reading as reviewPost, so a key there is a
// key here.
export function reviewLists(round, opts = {}, library, season) {
  const raw = baseLists(round, opts, library, season)
  return Object.fromEntries(Object.entries(raw).map(([k, rows]) => [k, keyed(k, rows)]))
}

function baseLists(round, opts, library, season) {
  if (!round) return { scores: [], bowling: [], results: [], board: [], milestones: [], fixtures: [] }
  const keys = opts.grades && opts.grades.length ? opts.grades : null
  const v = roundView(round.data, library, keys)
  const boardKey = opts.board && LEADER_TABLES.some(([, k]) => k === opts.board) ? opts.board : 'runs'
  const boardRows = season ? (seasonBoards(season, keys, library, round.data)[boardKey] || []) : []
  return {
    scores: v.batting.map(b => ({
      name: b.name, team: b.team, opp: b.opp, comp: b.comp, logo: b.logo,
      figure: `${b.runs}${b.not_out ? '*' : ''}` + (b.balls ? ` (${b.balls})` : ''),
    })),
    bowling: v.bowling.map(b => ({ name: b.name, team: b.team, opp: b.opp, comp: b.comp, logo: b.logo, figure: `${b.wickets}/${b.runs}` })),
    results: v.results.map(r => ({
      comp: r.comp, home: r.home, away: r.away, homeScore: r.home_score, awayScore: r.away_score,
      homeLogo: r.homeLogo, awayLogo: r.awayLogo, winner: r.winner, margin: winText(r),
    })),
    board: boardRows.map(r => ({ name: r.name, club: r.club, logo: r.logo, value: String(r.value), sub: r.sub })),
    milestones: milestoneRows(round.data, season, keys, library)
      .filter(m => (!opts.scopes || opts.scopes.includes(m.scope)) && (!opts.stats || opts.stats.includes(m.stat))),
    fixtures: v.nextRound.flatMap(n => n.fixtures.map(f => ({
      comp: n.comp, home: f.home, away: f.away, homeLogo: f.homeLogo, awayLogo: f.awayLogo,
      homeRank: ordinal(f.home_rank), awayRank: ordinal(f.away_rank),
      when: [f.label, f.time].filter(Boolean).join(' '), venue: f.venue || '', pick: n.pick === f, bye: !!f.bye,
    }))),
  }
}

// `library` is the workspace crest library, read live so the posts show the
// crests as they are now (see lib/performanceRound.crestLookup).
// `season` is GET /admin/performance/rounds/{id}/season (leaderboards and
// season and career milestones); `opts.grades` the grades picked, none for all.
export function reviewPost(round, opts = {}, library, season) {
  if (!round) return {}
  const keys = opts.grades && opts.grades.length ? opts.grades : null
  const v = roundView(round.data, library, keys)
  const L = baseLists(round, opts, library, season)
  const perf = reviewPerformers(round, library, keys)
  const chosen = perf.find(p => p.key === opts.potrKey) || perf[0] || null
  const potr = chosen ? { ...splitName(chosen.name), name: chosen.name, team: chosen.team, opp: chosen.opp, comp: chosen.comp, line: chosen.line, logo: chosen.logo, key: chosen.key } : null
  const ahead = v.nextRound.filter(n => n.pick).map(n => ({
    comp: n.comp, home: n.pick.home, away: n.pick.away, homeRank: n.pick.home_rank, awayRank: n.pick.away_rank,
    homeLogo: n.pick.homeLogo, awayLogo: n.pick.awayLogo,
    when: [n.pick.label, n.pick.time].filter(Boolean).join(' '), venue: n.pick.venue || '',
  }))
  const boardKey = opts.board && LEADER_TABLES.some(([, k]) => k === opts.board) ? opts.board : 'runs'
  return {
    round: round.round_label || '',
    date: '',
    comps: v.comps.map(c => c.name).join(' · '),
    title: opts.title || '',
    cta: opts.cta || '',
    // The masthead's top-right corner: the workspace name and crest unless the
    // Content step turned it off or retyped the name.
    cornerOff: !!opts.cornerOff,
    cornerNameOff: !!opts.cornerNameOff,
    cornerCrestOff: !!opts.cornerCrestOff,
    cornerText: opts.cornerText || '',
    headlines: Array.isArray(opts.headlines) ? opts.headlines.filter(Boolean) : defaultHeadlines(round, keys),
    scores: applyRows('scores', L.scores, opts),
    bowling: applyRows('bowling', L.bowling, opts),
    potr, ahead,
    results: applyRows('results', L.results, opts),
    board: {
      key: boardKey,
      label: (LEADER_TABLES.find(([, k]) => k === boardKey) || ['Most runs'])[0],
      rows: applyRows('board', L.board, opts),
    },
    milestones: applyRows('milestones', L.milestones, opts),
    ladder: (() => {
      const l = v.ladders.filter(x => x.rows.length)
      const one = l.find(x => x.compKey === opts.ladder) || l[0]
      return one ? { comp: one.comp, rows: one.rows.map(r => ({ rank: r.rank, team: r.team, logo: r.logo, played: r.played, won: r.won, lost: r.lost, points: r.points })) } : null
    })(),
    fixtures: applyRows('fixtures', L.fixtures, opts),
    nextRound: v.nextRound.map(n => n.round).find(Boolean) || '',
  }
}
