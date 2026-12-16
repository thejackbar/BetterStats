# Archive: betteriq

Verbatim history moved out of `CLAUDE.md` on 2026-09-30. NOT loaded into context automatically.
Scope: BetterIQ opposition, selection, trends, team analysis, scouting cards.
Read the distilled rules first: `docs/dev-notes/guides/betteriq.md`. Open this file only when you need the full reasoning, measurements or history behind a rule, and search it (grep) rather than reading it whole.
Sections are in their original relative order. The `BEGIN`/`END` comments carry the line range in the untouched copy `CLAUDE.original-2026-09-30.md`.

<!-- BEGIN original CLAUDE.md L13501-13527 -->
## BetterIQ — Opposition, Selection & Player Trends (v2.1.0, June 2026)

Best-tier analytics module (master-plan Phase 4). Gated by `require_module("iq")` + the `MANAGE_IQ` cap. Module surface mirrors BetterSelect — own `IQLayout` (violet `--pb-accent` override), dashboard tile + sidebar entry flip on automatically once `MODULE_INFO`/`MODULE_META` have `built: true`. Routes under `/admin/betteriq` (Overview + Opposition + Selection + Player trends). **NL Q&A is the one remaining phase** (still needs an LLM-provider decision — open in the spec).

**Selection & Player trends (v2.1.0)** — two more read-only surfaces, both pure reads over held data (org-scoped via grades→seasons over the `v_effective_*` views):
- `iq_selection.py` (`/iq/selection/*`) analyses a fixture's saved BetterSelect lineup (`fixture_lineups`). **It reuses BetterSelect's own pool** — `services/selection_pool.assemble_selection` (extracted v2.2.0 from `routers/selection.py`, which now delegates to it) — so eligibility (12-month recency wall, women's/men's gender wall, squad tier, per-date availability incl. period fallback) is **identical** to the selection board. Re-deriving it earlier let ghosts through (a women's player / years-dormant names appearing as promote picks for a men's 2nd XI). On top it computes XI **balance** (pace/spin, keeper, openers, all-rounders, LH/RH from `skill_positions`+`bowling_type`), last-5 **form**, **warnings** (no keeper, thin attack `<5`, plus ineligible-pick flags: wrong-grade/inactive/dormant/unavailable, out-of-form bat `<15`), **promote** (`autofill_eligible` + available + in form, never selected), **rest** (ineligible/out-of-form picks), playing up/down via the pool `tier`, and a **match-up** column (each player's record vs the fixture's opponent via `resolve_opponent` + `opp_key`). `_resolve_opp_key` prefers explicit opponent so this stays correct.
- `iq_trends.py` (`/iq/trends/*`) reuses `aggregations.get_season_by_season` / `get_career_*` / `get_upcoming_milestones_for_org` + `milestone_rules`: per-player season-by-season **trajectory**, **breakout/decline** (latest season vs prior-career baseline, min-sample gated: bat ≥5 recent / ≥10 prior inns, bowl ≥6/≥15 wkts), and **milestone forecasting**. No new tables.
- **Opponent match-to-club**: `_resolve_opp_key` now prefers an explicit `opponent` over `fixture_id` (identity from the chosen club; the fixture only supplies the grade), so the Opposition UI's "Match club" search can link an unlinked upcoming fixture to a known `opp_key`.
- **Deeper analytics (v2.3.0)** — all read-only: **Trends** add recent-form sparklines (`_player_recent`), milestone **ETA** (career per-game rate, `_eta_games`), peak season + **consistency** (σ of season avg), **role-evolution** (bat/bowl share, first vs last third), and an **"emerging"** shelf (`_emerging`). **Selection** adds `_best_available_xi` — a greedy best XI from the `autofill_eligible` pool (keeper + ≥5 bowlers enforced) diffed against the picked XI (`suggest_in`/`suggest_out`). **Opposition** adds `_venues_vs` (W/L by venue) and `_our_bowler_dominance` (our-bowler × their-batter repeat-dismissal grid from `bowler_wickets`; merged with main's parallel whole-club opposition rework).
- **Live dossier depth (v2.4.0)** — `iq_opponent.py` (main's whole-club scout) now also parses opponent **fall-of-wickets** into a partnership-by-wicket / collapse map (`season_fow` → `partnerships` + `_partnership_insight`) and a team-wide **dismissal breakdown** (`dismissal_breakdown`, summed from the per-batter `dism` counters). Frontend `KeyPlayersCard.jsx` — a Uiverse crypto-card-inspired, IQ-themed showcase — flicks through the danger batters/bowlers with a headline stat, vs-us record and a drawn recent-form sparkline.
- **Scouting synthesis (v2.5.0)** — rule-based, scorecard-derived, **no LLM** (NL Q&A stays parked). In `iq_opponent._assemble`: `_enrich_batter`/`_enrich_bowler` add a `key_note` + recommended `plan` + `risk` + `confidence` (sample-gated per the brief's §19.5) onto each danger player; `_how_they_win_lose` + `_game_plan` produce team tendencies (top-order reliance, strongest/fragile partnership, thin attack) and a "How to beat them" one-pager (`remove_early` / `see_off` / `target_bowler` / `key_warning` / `one_liner`). Surfaced via `GamePlan` + `WinLose` in `OppositionScout`, enriched on the frontend with head-to-head + best venue + our-performers from the instant report. **North-star vision doc: `docs/community-cricket-analytics-brief.md`** — the full "digital cricket analyst" roadmap. Reality filter: our data is **scorecard-level, not ball-by-ball**, so phase/ball-matchup/pressure/win-probability features (brief §1.2–1.3, §2.2–2.4, §10.1, §15.1) are out of reach; the matchup proxy that survives is `_our_bowler_dominance` (our-bowler dismissals of their batters).
- **Team self-analysis (v2.6.0)** — brief §7/§8, the opposition lens pointed at us. `iq_team.py` (`/iq/team/*`, page `TeamAnalysis.jsx` at `/admin/betteriq/team`) reconstructs **our** team score from `SUM(batting_innings.runs)` and the **opponent's** from `SUM(bowling_spells.runs)` (runs our bowlers conceded), so bat-first vs chase, "what score wins" bands and defending/chasing all come from stored per-innings data (no live fetch) — close-but-not-exact (extras we don't store are excluded). One per-game pull (`_per_game`, org-scoped via grades→seasons over `v_effective_*`), aggregated in Python into record/home-away, batting profile (top/mid/lower split via `batting_position`, boundary%), bowling, bat-first/chase win%, score-band win rates, venue records, partnership-by-wicket (`partnerships.is_club_innings`), and a `_how_we_win_lose` synthesis.
- **Player deep-dive (v2.7.0)** — brief §1.4/1.5/1.9/1.10. `iq_trends.player_deep_dive` (`GET /iq/trends/player/{id}/deep`) does ONE innings pull (runs, not_out, dismissal_type, batting_position, opp_key) and derives in Python: **starts & conversion** (reach-25 %, 25→50, 50→100, score bands), **dismissal breakdown**, **batting by position** (Opening/First-drop/Middle/Lower/Tail buckets + best position), **by-opposition** (best/worst by avg, min 2 inns) and a rule-based **scouting note** (CricViz card §16.9). Surfaced as extra cards in the `PlayerTrends` detail view (lazy-loaded alongside the trend). Dossier `DOSSIER_VERSION` bumped so the v2.5 opposition synthesis (game plan / win-lose / scouting notes) rebuilds for **every** cache key — whole-club and each team — instead of waiting on the 7-day TTL.
- **Captain's Cheat Sheet (v2.8.0)** — brief §16.6. `CheatSheet.jsx` at `/admin/betteriq/opposition/cheatsheet?opponent=…&fixture=…&team=…` — a **print-ready, light-themed one-pager** composed entirely from the existing report + dossier payloads (no new backend): game plan, danger batters/bowlers (with their plan), our bowler match-ups (`bowler_dominance` → "save X for Y"), how-they-win/lose, our edge (`our_performers`) and head-to-head + best venue. `window.print()` + a `@media print` block (hides chrome, fits A4). "Cheat sheet" button in `OppositionScout` passes the current opponent/fixture/team through the URL.
- **Danger/false-threat alerts (v2.9.0)** — brief §16.2/16.3. `_enrich_batter` now adds an `alert` (`danger` reasons: in hot form / averages big vs us; `caution`/"paper tiger" reasons: not-out-inflated average, leans on one big score, low-confidence sample, slow SR); `_enrich_bowler` flags the main threat. `DOSSIER_VERSION` → 3 so caches rebuild. Surfaced as a Danger / "Paper tiger?" badge + reason line on `KeyPlayersCard`.
- **More scorecard analytics (v2.10.0)** — **Fielding/keeping** (brief §3/§9): `iq_team._team_fielding` → top fielders, keepers, run-out specialists + fielder→bowler catching combos (from `bowler_wickets.fielder_id`), in `team_overview.fielding`. **Opposition memory** (§16.10): `iq._last_meeting` → most-recent meeting result, our/their score (`SUM(batting_innings.runs)` / `SUM(bowling_spells.runs)`), our top bat & bowler that game, in the instant report. **Selection value** (§6.2): `iq_trends.player_deep_dive` adds `selection_value` — team win% with vs without the player (`game_appearances` vs all org games) + swing.
- **All-rounder analysis (v2.10.1)** — brief §5. `iq_team._all_rounders`: players who clear both a batting-innings and a wickets floor (4/4 per season, 10/10 all-time) over the per-game `v_effective_*` tables; bat avg recomputed exactly from `batting_innings.not_out`, bowl avg from `runs_conceded/wickets`; ranked by the classic bat_avg−bowl_avg diff and role-classified (genuine / batting / bowling all-rounder). In `team_overview.all_rounders`, board on the Team page.
- **Batting partnership pairs (v2.10.2)** — brief §11.1. `iq_team._batting_pairs`: groups `partnerships` (is_club_innings) by the unordered `LEAST/GREATEST(batter1_id, batter2_id)` pair, org-scoped via games→grades→seasons; per pair → stands, total runs, avg-per-stand, best, 50+ stands, and an `opening` flag (≥half their stands at the 1st wicket). `team_overview.batting_pairs`, board on the Team page.
- **Similar player search (v2.10.3)** — brief §15.8. `iq_trends._similar_players`: club-internal nearest neighbour over a career profile (bat avg [innings-weighted from `batting_average`], bat SR, bowl avg, economy — all from `player_season_stats`), z-scored across the squad and compared only on features both players have (≥2 shared), distance→similarity `100/(1+d)`. In `player_deep_dive.similar_players`, card in the Player trends detail.
- **Club MVPs / player impact (v2.11.0)** — brief §15.3 (the scorecard-reachable subset; ball-level inputs like phase/pressure/dot-balls are out of reach). `iq_team.player_impact` (route `GET /iq/team/mvp`, optional `season_id`, defaults to latest season via `team_seasons`): per-player per-match rates over `player_season_stats` (runs, wickets, fielding dismissals) + economy (≥30 balls), z-scored across the squad (`statistics.pstdev`), blended `1.0·bat + (0.9·wkt + 0.45·inv-econ) + 0.35·field`, min-max scaled 0–100, role-tagged (Batting/Bowling/All-round/Fielding). Headline board on `BetterIQHome`, rows deep-link to `trends?player=`.
- **Matchup advantage matrix (v2.11.1)** — brief §16.5. Frontend-only reshape of the instant report's `matchups.bowler_dominance` (already a flat bowler→batter pairing list) into a heatmap grid in `OppositionScout` (`buildMatrix`/`MatchupMatrix`): top 6 our-bowlers × top 8 their-batters, cells shaded by dismissal count, Matrix/List toggle (matrix when ≥2 bowlers and ≥2 batters). No backend change.
- **Collapse analysis (v2.11.2)** — brief §7.5. `iq_team._collapses`: reconstructs fall-of-wickets per club innings from stored `partnerships` runs (keyed by `(game_id, innings_number)`, is_club_innings), finds the worst 3-consecutive-wicket span (sum of three contiguous partnership runs), flags a collapse when ≤15, and reports collapse %, worst collapse, and a start-wicket histogram ("where the wheels come off"). `team_overview.collapses`, card on the Team page.
- **Batting reliability (v2.11.3)** — brief §6.1 (scorecard-reachable subset). `iq_trends.player_deep_dive` adds `reliability` computed from the SAME innings pull (no extra query): floor/median/ceiling via `_percentile` (25th/50th/90th of the runs distribution), failure rate (dismissed <10), 20+ contribution rate, and a boom-or-bust/steady/balanced `profile` from the coefficient of variation. Card in the Player trends detail.
- **Milestone watch on home (v2.11.4)** — frontend-only. `BetterIQHome` calls `iqTrendsOverview()` and renders the top upcoming milestones (`{needed} to {target} {type}`) in a panel beside the Club MVPs; rows deep-link to `trends?player=`. No backend change.
- **Bowling attack structure (v2.11.5)** — brief §8.3. `iq_team._attack_structure`: per-bowler workload over `v_effective_bowling_spells` — **overs are cricket notation** (10.2 = 10 overs 2 balls), so converted to balls in SQL (`FLOOR(overs)*6 + ROUND(frac*10)`) before summing; pace/spin split from `players.bowling_type` (`_PACE_TYPES`/`_SPIN_TYPES`), per-bowler econ/avg/SR + a Strike/Containment/Stock role tag (min 60 balls season / 300 all-time). `team_overview.attack`, card on the Team page.
- **Consolidation & polish (v2.12.0)** — frontend-only. `TeamAnalysis` reorganised from a ~13-card scroll into **Overview / Batting / Bowling / Players** tabs (a `tab` state + tab bar; cards regrouped, the stray "conceding on avg" line promoted to a proper Bowling summary card). Added a reusable `<Note>` footnote component and "how this is worked out" notes to the opaque blended ratings (Club MVPs on home, all-rounders, collapse, bowling roles, reliability, similar-player). Player deep-dive detail gets a "Deep dive" section divider between the season-trajectory cards and the per-innings cards. No backend/API change.

<!-- END original CLAUDE.md L13501-13527 -->
<!-- BEGIN original CLAUDE.md L13528-13596 -->
## BetterIQ — Filters honest, cross-club leak fix, multi-grade filter, clickable players, fixture-aware Ask (v8.74, Jul 2026)

Five related fixes/features from live feedback on the Opposition page:

- **Cross-club player leak (the "Zeplin in our bowl-well list" bug)**: a match
  between two both-synced clubs shares ONE `games.id` carrying BOTH clubs'
  per-innings rows (each club's sync attaches only its own players — by design,
  see the shared-game note in sync.py). Any per-game read that org-scopes the
  GAME (grades→seasons) but not the PLAYER join therefore mixes the opponent's
  players into "our" lists. Fixed by adding `p.organisation_id = :org_id` at:
  `iq._our_performers_vs` (both queries; also now excludes redacted `^\*+$`
  names and returns each player's BetterSelect `squad`), `iq._our_bowler_dominance`,
  `iq._last_meeting` (scoreline sums + top bat/bowl, which used to credit the
  opponent's best batter as ours), and `iq_review.game_review` (totals + top-5s).
  **Anti-pattern**: never read per-game tables "for a game in our org's grades"
  without also scoping `players.organisation_id` when attributing to OUR side.
- **Filters mean what they say**: `OppositionScout` no longer treats the
  default newest season as "no filter" while the header shows 2025/26 over
  all-time numbers. On first visit (filter bar untouched this session — new
  `ctx.touched` flag set by ContextBar interactions) the page defaults the
  global season to **All seasons**; any picked season/grade then genuinely
  scopes every instant-report card (backend already supported it).
- **Multi-select grade filter, IQ-wide**: `ctx.team.id` may now be several
  grade base-names joined with `'||'` — `iq_filters.grade_match_clause`
  (`= ANY(string_to_array(:grade, '||'))`) replaced every `= :grade` site
  (iq_filters/iq/_opp_scope/iq_team×2/iq_trends), so the SAME single `:grade`
  bind serves one name or many; all existing callers unchanged. The filter-bar
  TeamPicker is a checkbox multi-select with a **Seniors only** preset driven
  by `team_grades`'s new `category` field (stored `grades.category` else
  `grade_labels.suggest_category` — the merge-grades classifier). Client-side
  grade comparisons (MatchPreview/SelectionAnalysis fixture narrowing) use
  `teamNames()` from Context.jsx.
- **Clickable player names** (`PlayerLink.jsx`): our players →
  `/admin/betteriq/trends?player=`, opposition → `/admin/betteriq/
  opposition-player?opponent=&player=` (or `&playerName=` for name-only rows —
  the instant report's danger batters have no participant id; OppositionPlayer
  resolves it via its pending-name matcher once the dossier builds). Applied
  across OppositionScout (our-record, match-ups, last meeting, squad tables,
  radars, historical threats), KeyPlayersCard, TeamAnalysis boards, MatchReview,
  MatchPreview, SelectionAnalysis XI.
- **Radar context**: `viz.Radar` has hover/focus tooltips per vertex (score,
  and with `buildRadar`'s new `details` the actual value + peer mean) and a
  `legend` prop; opposition + deep-dive callers pass both.
- **Multi-grade also honours the merge-grades admin feature**: a club can
  merge two literally-different raw grade names (e.g. "PSWL South" / "PSWL:
  South") into one competition via `grade_merge_logs` (org-scoped active
  `alias_name -> canonical_name` rows, `aggregations._GRADE_MATCH` already
  reads it for leaderboards) — the first cut of this filter only stripped the
  sponsor parenthetical (`grade_base`), so a merged club still saw both raw
  names as separate filter options that each only matched their own literal
  games. `iq_filters.grade_canonical_label(alias, org_param)` resolves an
  active alias to its canonical raw name (single-hop, matching
  `_GRADE_MATCH` — merges are re-targeted onto the final root at merge time,
  not chased through a chain here) before stripping the sponsor
  parenthetical; `season_grade_clause`/`iq_team._scope`/`iq_team.player_impact`
  /`iq_trends._movers_src`/`iq._opp_scope`/`iq_team.team_grades` (the
  filter-bar listing query) all route through it. `org_param` defaults to
  `"org"` (every caller except `iq.py`, which binds `"org_id"`).
- **Ask BetterIQ fixture/opposition tools** (`iq_ask.py`): `upcoming_fixtures`,
  `opposition_report` (trimmed instant report; performers carry `squad` for
  team-relevance), `opponent_danger_players` (reads the dossier cache via
  `get_or_start_dossier` — a cold dossier starts building in the background and
  the tool reports `building`, so the model answers from held data now and says
  the deeper scout will be ready shortly). System prompt: resolve the fixture
  first; keep suggestions team-relevant via `squad` (a lower-grade record vs
  the opponent is a "possible promotion" mention, not an automatic pick);
  unlinked opponents → point at "Match club" on the Opposition page.
  `MAX_STEPS` 6 → 8 for the longer tool chains.

<!-- END original CLAUDE.md L13528-13596 -->
<!-- BEGIN original CLAUDE.md L13597-13606 -->
## BetterIQ — Review Fixes (Jun 2026, v2.12.1)

Post-v2.12.0 review pass (live-site feedback). All on branch `claude/gifted-babbage-7QE8g`.
- **Team analysis resilience**: `team_overview` wraps every optional add-on (fielding, all-rounders, batting pairs, collapse, attack, partnerships) in `iq_team._safe(session, factory, default)` — logs + `session.rollback()` on failure so one heavy/failing query (e.g. an all-time statement timeout) can't blank the page. Root cause of "Couldn't load team analysis" was the cumulative weight of the new all-time scans; the wrapper makes the core always render. Also renamed a risky `no` SQL alias → `nout`.
- **Club MVP links**: `player_impact` now emits `player_id` (was `id`) to match the IQ-wide convention; home-page deep-links were going to `?player=undefined`.
- **Current-season gating (trends)**: `iq_trends._current_season_year(org)` = MAX(season year with stats). `_batting_movers`/`_bowling_movers`/`_emerging` take `current_year` and gate `latest.year = :cur`, so years-dormant "active" players no longer surface as risers/decliners. `list_players` now returns **current-season** players with this-season stats (runs/avg, wkts/avg, recomputed from not_outs) **+ their BetterSelect squad** (`players.squad_team_id` → `teams.name`) for the new All-squads filter. Averages 2dp everywhere (frontend `fmt2`). Milestone watch removed from home + trends overview (still computed in payload / shown in the bell). Full player grid → `PlayerSearch` combobox.
- **Selection shows unselected fixtures**: `iq_selection.list_lineups` LEFT JOINs `fixture_lineups` and keeps upcoming fixtures even with 0 picked (`HAVING COUNT(fl)>0 OR f.played_on >= CURRENT_DATE`). Frontend shows "needs selecting" + a "no XI saved yet" prompt (empty `data.players`).
- **Opposition match persists** (migration **063** `opponent_aliases`: org_id, alias_name [lowercased], opp_key, display_name, unique(org, alias_name)): `iq.save_opponent_alias` upserts; `iq._load_aliases` (defensive — returns {} if the table isn't migrated) is merged into `opposition_opponents`'s `by_name` and checked first in `_resolve_opp_key`'s fixture branch. New `POST /iq/opposition/match`; frontend `applyMatch` saves then refreshes the picker. Once "Bassendean" → "Bassendean Cricket Club" is matched, all fixtures with that name link.
- **MVP is a whole-season value measure, not current form** — by design it's season-aggregate per-match rates (a late-season slump averages in). The home note says so; "Form movers" / recent-form sparklines are the form lens.

<!-- END original CLAUDE.md L13597-13606 -->
<!-- BEGIN original CLAUDE.md L13607-13615 -->
## BetterIQ — Review Round 2 (Jun 2026, v2.12.2)

- **MVP year-based**: `iq_team.player_impact` aggregates over ALL season records of the current YEAR (org-scoped `s.year = :year`), not a single `team_seasons[0]` season_id. A club year often spans several season rows (comps / per-club grassroots ids); keying on one id silently dropped in-form players recorded under a sibling row (Monument/Seen symptom). Year resolved from `resolved.year`; falls back to single season_id only when year is NULL.
- **Team analysis by season AND team (grade)**: `team_overview(season_id, grade_id)`; a `_scope(season, grade)` clause (prefers `gr.id`, else `gr.season_id`, else all-time) threaded through every per-game add-on. `_team_fielding` rewritten onto per-game `v_effective_fielding_stats` (grade-filterable + outfield catches = `catches − catches_wk`). New `team_grades()` + `GET /iq/team/grades`. Frontend defaults to the latest season with prominent Season + Team dropdowns.
- **Trends picker = current-season players**: `list_players` returns this-season players (org-scoped seasons join, merged with main's cross-club guard) + BetterSelect squad; `PlayerSearch` combobox opens on focus & reports empty states.
- **Player deep-dive depth**: reuses `get_player_by_venue` (at-venues) + `get_bowling_dismissal_breakdown` (how they take wickets); career strip splits Caught / Ct (wk) / Stumpings via `total_catches_non_wk`/`total_catches_wk`.
- **Opposition player scout** (frontend-only): the dossier already returns full `batting`/`bowling` per-player lists (form, dismissals, vs_us); `OppPlayerScout`/`OppPlayerDetail` in `OppositionScout` add a search → full per-player profile.
- **Caught vs caught (wk)**: PlayerProfile, Leaderboard, TeamDetail, Yearbook already split; fixed `PlayerComparison` (was `total_catches`) → `total_catches_non_wk` / `total_catches_wk`. StatLab keeps a total + keeper-only-preset model.

<!-- END original CLAUDE.md L13607-13615 -->
<!-- BEGIN original CLAUDE.md L13616-13623 -->
## BetterIQ — Bowler deep-dive, captaincy & bowling discipline (v2.14.0, Jun 2026)

Three scorecard-reachable additions from the brief (no schema change, no new tables, no LLM):
- **Bowler deep-dive** (brief §2.5/§2.9) — `iq_trends.bowler_deep_dive` (`GET /iq/trends/player/{id}/bowling-deep`), the bowling mirror of `player_deep_dive`. Reads `bowler_wickets` (org-scoped via games→grades→seasons) — the table was previously only consumed for opposition matchups (`iq._our_bowler_dominance`). Derives **wicket quality** from the dismissed batter's stored `batter_runs`: set (30+) vs started (10–29) vs new (<10), avg scalp value, ducks inflicted; **fielder combos** (`fielder_id` on caught/stumped/run-out, c&b excluded); per-bowler **discipline** (wides+no-balls/over from `v_effective_bowling_spells`); + a rule-based bowling scouting note. Surfaced in `PlayerTrends.jsx` under a new "Bowling deep dive" header — the existing career `bowling_profile` card (added v2.13.0, sourced from the `/deep` batting payload) was **relocated** there so all bowling reads together; the new section is gated on `bdeep.wickets > 0` independent of `innings_count`, so a pure bowler still gets it. `player_deep_dive` itself was left untouched.
- **Captaincy** (brief §4) — `iq_team._captaincy`, added to `team_overview` via `_safe`. First analytics use of `game_appearances.is_captain`: per-skipper W/L/D, win%, team avg score under them (reconstructed like `_per_game`), finals record. Min 3 games. Board on the Team page **Players** tab. **Toss-decision analysis is out** — we don't store the toss (the Partner API has `coinToss` but the GR `/scores/*` sync path doesn't capture it; would need a `games` column).
- **Bowling discipline** (brief §2.9/§8.5) — `iq_team._discipline`, added to `team_overview`. Team wides/no-balls per over, extras as % of runs conceded, most-disciplined-first per-bowler ranking (min 10 overs season / 50 all-time). **Guarded**: returns `None` when no extras are recorded across the dataset (older scorecards omit them) so we never show a misleading "spotless" card. Card on the Team page **Bowling** tab.
- All three respect the `season_id`/`grade_id` `_scope` filter on the Team page; the bowler deep-dive is all-time (matches the player-trend view).

<!-- END original CLAUDE.md L13616-13623 -->
<!-- BEGIN original CLAUDE.md L13624-13634 -->
## BetterIQ — Match review, par, role-adjusted batting & batting depth (v2.15.0, Jun 2026)

More scorecard-reachable brief items, no schema change:
- **Post-match review** (brief §16.8) — new service `iq_review.py` (`GET /iq/review/games`, `GET /iq/review/game/{id}`) + new page `MatchReview.jsx` at `/admin/betteriq/review` (sidebar entry "Match review"). Per game: scoreline (our `SUM(batting_innings.runs)` / their `SUM(bowling_spells.runs)`), top batting/bowling contributions, best partnership, extras conceded, a single-game collapse check (worst 3-consecutive-wicket span from `partnerships`, same reconstruction as `iq_team._collapses`), and a rule-based "what changed the game" synthesis. Biggest-over / win-probability swings are out (ball-by-ball).
- **Player batting depth** (brief §1.1/§1.2) — `player_deep_dive` now also returns `batting_style` (strike rate, boundary % = share of runs in 4s/6s, balls-per-boundary, accumulator/boundary-hitter profile — needs `balls`/`fours`/`sixes`, now added to its one innings pull) and `context` (batting average in wins vs losses, batting first vs chasing via `g.result` + `innings_number`). Dot% / SR-by-ball-range stay out (ball-by-ball). Cards in `PlayerTrends.jsx`.
- **Team depth** — all added to `team_overview` via `_safe`, all honour `_scope`:
  - `_wickets_quality` (brief §8.4) — club-wide `bowler_wickets` roll-up: top-order/middle/tail split + set/new batters dismissed + dismissal-type mix. Bowling tab.
  - `_team_starts` (brief §7.4) — opening-stand (`partnerships` wicket 1, club innings) profile + win rate after a good (≥30) vs poor start. Batting tab.
  - `_role_ratings` (brief §15.4) — buckets innings by batting position, pools a club average per slot, rates each batter by their primary-slot average minus that slot's average (so an opener and a No. 8 aren't judged alike). Players tab.
  - **Par score** (brief §15.9) — `innings.par` = median first-innings total in bat-first wins + lowest defended. Surfaced on the Overview "What score wins" card.

<!-- END original CLAUDE.md L13624-13634 -->
<!-- BEGIN original CLAUDE.md L13635-13640 -->
## BetterIQ — Match preview, opponent ladder & opposition scouting tags (v2.16.0, Jun 2026)

- **Opposition player scouting tags** (brief §13 "Useful Optional Metadata" — opponent edition) — `opponent_player_tags` table (**migration 064**): org-scoped manual attributes (batting_hand, bowling_action, bowling_type, player_role, is_wicket_keeper, is_danger, notes), keyed by `(organisation_id, participant_id)` where `participant_id` is the CA participant GUID = the dossier's `player_id`. Opposition players aren't in our tables (only the dossier JSON), so tags live **decoupled** from the 7-day dossier cache and are merged on the frontend. `iq.get_opponent_tags` / `iq.upsert_opponent_tag` (raw SQL, mirrors `opponent_aliases`; controlled-vocab fields validated, unknown→NULL); routes `GET /iq/opposition/player-tags` + `PUT /iq/opposition/player-tags/{player_id}`. Editor + coloured badges in `OppPlayerProfile.jsx` (`ScoutingTags` + `TagBadges`), wired through `OppositionPlayer.jsx`. Vocab mirrors `players.*` so the choices match our own players.
- **Opponent ladder standing** — `iq.opponent_ladder` (`GET /iq/opposition/ladder`): fetches the live grade ladder (`grassroots_scores_client.get_grade_ladder` + an inline `_ladder_rows` parser of the documented fixturesladders shape) for the **fixture's grade** (via `resolve_opponent`), flags our row with `club_match_keys`, and matches the opponent row by club-name tokens (stop-words stripped). Returns `our_row` + `opponent_row` (rank/P/W/L/pts). **Current** standings only — historical "vs top-4" splits would need ladder snapshots we don't keep.
- **Match preview** (brief §17.4) — new page `MatchPreview.jsx` at `/admin/betteriq/preview` (sidebar "Match preview"). Frontend composition (no new aggregator endpoint): picks an upcoming fixture from `list_opponents`'s `upcoming`, then fetches `opposition_report` (instant — no dossier build) + `opponent_ladder` + `team_overview` (par/record) in parallel and renders a lean (synthesised client-side), ladder, head-to-head, last meeting, their danger players, our edge, and links to the full scout + cheat sheet. Uses the instant report (fast), not the live dossier.

<!-- END original CLAUDE.md L13635-13640 -->
<!-- BEGIN original CLAUDE.md L13641-13718 -->
## BetterIQ — Manual scouting cards: batting & bowling intel (v8.26.0, Jun 2026)

The ball-level read CA does **not** record (no shot direction, no delivery
length/line, no bowler-type-faced) entered by the scout, the same posture as the
existing scout-entered scoring-zones wagon wheel. A **per-player** card (not a
per-dismissal log — deliberately lighter than the competitor app that prompted
it), for **both opposition players and our own**, blended on read with the
dismissal mix we *do* hold into a short "DNA" read.

- **Storage** (**migration 094** + idempotent `main.py` lifespan mirror): two JSONB
  blobs `batting_intel` / `bowling_intel`. For opponents they're new columns on
  the existing `opponent_player_tags` (keyed by CA participant GUID, merged onto
  the dossier on the frontend like the other tags). For our own players, a new
  `player_scouting_cards` table (`organisation_id`, `player_id`, the two blobs,
  `updated_by`; unique `(org, player)`). Blob shape — batting: `vuln_bowling[]`,
  `fav_bowling[]`, `zones[20]` (4 lengths × 5 lines, intensity 0–3), `fav_shots[]`,
  `risky_shots[]`, `strengths`, `weaknesses`, `plan`; bowling: `stock`,
  `variations[]`, `zones[20]`, `danger[]`, `strengths`, `weaknesses`, `plan`.
- **Validation** — `services/scouting_intel.py` (`clean_batting_intel` /
  `clean_bowling_intel` + the controlled vocab: `BOWLING_KINDS`, `BAT_SHOTS`,
  `BOWL_VARIATIONS`, `BOWL_DANGER`, `ZONE_LENGTHS`/`ZONE_LINES`). Shared by the
  opponent upsert (`iq.upsert_opponent_tag`) and the own-player upsert
  (`iq_trends.upsert_player_scouting`). An empty blob normalises to NULL.
- **Present-aware partial save** — `upsert_opponent_tag` now only overwrites a
  field when its **key is present** in the body (per-field `CASE WHEN :x_present`),
  so the four distinct editors (basic tags / scoring zones / batting card / bowling
  card) don't clobber each other. This also **fixed a latent bug**: saving the
  scoring-zones editor used to NULL the role/danger flags it doesn't send. The
  upsert re-selects and returns the full stored row (not an echo of the partial
  body). Same present-aware pattern in `player_scouting_cards`.
- **Routes** — own players: `GET`/`PUT /iq/trends/player/{id}/scouting`
  (`iq_trends.get_player_scouting` / `upsert_player_scouting`, org-scoped via the
  same `players WHERE id AND organisation_id` gate as `player_deep_dive`).
  Opponents reuse `PUT /iq/opposition/player-tags/{id}` (the body just carries
  `batting_intel`/`bowling_intel` too). api.js: `iqPlayerScouting` /
  `iqSavePlayerScouting`.
- **Frontend** — shared `ScoutingCard.jsx` (Batting + Bowling cards, each a
  display + inline editor) + `scoutDna.js` (vocab labels mirroring the backend +
  `buildBattingDna`/`buildBowlingDna`, which blend manual intel with the held
  dismissal breakdown into bullet insights and a headline "plan"). New
  `viz.ZoneGrid` (editable length×line heatmap, click cycles 0→3). Wired into
  `OppPlayerProfile.jsx` (opponent tag save) and the shared `PlayerDeepDive.jsx`
  `DeepDiveTab` (optional `scouting`/`onSaveScouting` props) used by both
  `PlayerTrends.jsx` and `PlayerHub.jsx`.
- **Bowler-fairness fixes** (the original ask — the opponent profile was
  batting-first): the radar is now a Bat/Bowl toggle (`OppRadarCard`, defaults to
  the player's stronger side; a bowler no longer gets forced into a batting radar);
  the Bowling stat card adds strike rate + a recent-wickets sparkline; the
  scoring-zones wagon wheel (a *batting* feature) is hidden for a pure bowler; and
  the opponent **deep scan** (`iq_scout._scan_player_deep`, `DEEP_VERSION`→2) now
  derives **"how he takes wickets"** + wicket quality (set/started/new from the
  dismissed batter's runs) by parsing the opposition cards in the innings he
  bowled — reusing sync's `_parse_bowler_and_fielder` / `_BOWLER_CREDIT_DT`.
- **Batting intel split into favoured vs risky (Jul 2026)**: the original single
  "Favoured / risky shots" chip group and single "Vulnerable to (bowler type)"
  group didn't distinguish a batter's comfort zone from his danger zone. Batting
  intel now carries four vocab lists instead of two: `vuln_bowling[]`/
  `fav_bowling[]` (both `BOWLING_KINDS`) and `risky_shots[]`/`fav_shots[]` (both
  `BAT_SHOTS`) — `ScoutingCard.jsx`'s batting editor shows them as two side-by-side
  pairs. `scoutDna.buildBattingDna` emits a bullet per populated list ("Vulnerable
  to…" / "Comfortable against…" / "Goes after the…, set the trap" / "Favours
  the…"). A pre-split blob's old combined `shots[]` key is a **read-side
  fallback only** (never written again): `buildBattingDna` and the editor's
  `seed()` both treat it as `risky_shots` when the new split fields are still
  empty, so already-saved intel isn't silently dropped when the deploy lands or
  the editor is reopened; bowling intel (`stock`/`variations`/`danger`) is
  unchanged.

**Two data layers** (`backend/app/services/`):
- `iq.py` — *instant* report from data we already hold: head-to-head vs an opponent (W/L/D, home/away split, recent meetings) + our players' record vs them (selection intel). Opponent identity = `COALESCE(opp_org_id, opp_club_name)` (`opp_key`), org-scoped via grades→seasons over the `v_effective_*` views — same pattern as `aggregations.get_player_by_opposition`.
- `iq_opponent.py` — *live* opponent dossier. Opponents aren't synced, but they play in grades we already track and the Grassroots `/scores/*` scorecards carry BOTH teams (sync discards the opponent half: `if pid not in our_team_pids: continue`). So we fetch the fixture's grade matches, keep the opponent (the `teams[]` entry whose `owningOrganisation.id` ≠ ours, or matched by club name), and aggregate their current-season batting/bowling/fielding per `participantId` — the mirror of sync's `our_team_pids` gate. Plus deep head-to-head: re-fetch our stored games vs them (capped) and parse the opponent cards → each opponent player annotated with their record vs us. A never-played-but-fixtured opponent is still scoutable (key the dossier on the name + fixture grade).

**Dossier cache** (`opposition_dossiers`, migration 059): built on demand in a detached `asyncio` task (its own `async_session_maker` session; tasks held in `_BUILD_TASKS` to dodge GC). `status` building→ready/error drives a frontend poll — `GET /iq/opposition/dossier` returns `{status:'building'}` until ready, then the payload. TTL 7 days + a Refresh button (`force=True`, `POST .../dossier/refresh`). Opponent player stats are NOT normalised into tables — this JSON cache is the only place live opponent data lands (keeps the data-rights surface small, no opponent-stats schema).

**Ceiling**: we hold scorecards, not ball-by-ball — so form / averages / SR / conversion / dismissal-patterns / vs-us / venue, but NO phase or ball-level matchup data. The UI says so (`coverage.notes`).

**Bounds** (CA-proxy politeness + latency): `MAX_OPP_SEASON_MATCHES=18`, `MAX_HEAD_TO_HEAD_GAMES=25`; reuses `grassroots_scores_client`'s in-process scorecard cache + semaphore(6). First build ~10–40s, then cached. Overs maths: `_overs_to_balls(10.2)=62` (10 overs + 2 balls).

<!-- END original CLAUDE.md L13641-13718 -->

## BetterIQ: opposition scout scoped to the fixture's grade and the Grade Type / Match Type filters (v9.109.8, Oct 2026)

Reported by a club selector: pressing Scout on a Swanbourne 3rd XI fixture, with Grade Type Men's and Match Type Two day, returned a plan headed "WHOLE CLUB, 3 SIDES" whose danger batter was a 1st XI T20 Div 1 innings (79 at a strike rate of 219).

Causes, both in `iq_opponent`:
- `apply_grade_scope` resolved the Grade Type / Match Type scope for every `/iq` route, but the dossier's own queries (`_db_season_accumulators`, `_our_games_vs`, `_target_season_grades`) never read it, and the dossier cache key did not carry it.
- The fixture's grade (`grade_hint`) only chose the season. With "All grades" in the filter bar nothing narrowed to the side the fixture was against, so the dossier was the whole club.

Fix:
- `_opponent_scope` rebuilds the request scope against the opponent's own grades with `grade_scope.resolve_scope(opp_org, req.categories, formats=req.formats, judge_primary=True)`; `formats_only()` when a grade or team is picked. Format is per fixture off `match_format`, so a T20 friendly inside the 3rds is out of a Two day scout.
- `get_or_start_dossier` turns the fixture's grade into the grade filter when no grade or team was sent (`_fixture_grade_label`, payload `grade_from_fixture`). A fixture grade is never relaxed to the whole club: `_discover_opponent_teams(relax_grade=False)` and no whole-club retry in the synced branch. If the opponent holds games this season but none in scope, the payload carries `scoped_empty` and a note, and the build does not fall through to the live whole-club scout.
- `_scope_sig` joins the cache key (`::sc::`), `DOSSIER_VERSION` 10 to 11, prewarm builds under the club's default scope and polls the real key. The payload gains `scope_labels`, `scoped_empty`, `grade_from_fixture`; `GamePlan` shows the labels and an empty-scope message.
- Known gap: for a non-synced opponent (live Grassroots path) only our side's grade list is scoped, since a Grassroots match carries no per-game format we can filter on.
- Verified with `backend/verification/verify_iq_dossier_scope.py` on a real Postgres through the shipped `apply_grade_scope` and `opposition_dossier` bodies: 28 pass on the fix; the previous commit fails 19 of them, on exactly the whole-club squad.

## BetterIQ: Ask IQ asks a clarifying question as buttons (v9.109.9, Oct 2026)

Request: give Ask IQ the Claude habit of putting a short qualifying question, with buttons, before answering when the answer depends on the choice. Chosen scope: the Ask IQ chat only, and only when it matters. The Opposition scout is not changed.

- `iq_ask.TOOLS` gains `ask_user` (question plus 2 to 5 options, each `label` and optional `value`). The system prompt limits it to choices that change the figures (which grade or side, all-time or this season, one-day or two-day or T20, which of two clubs), with options taken from the other tools, and never when the question is already clear.
- `answer()` returns `{answer: <question>, clarify: {...}}` the moment the model calls it; anything else called in that step is not run. `_clarify_from` strips em dashes, de-duplicates, caps at five and rejects fewer than two options; an unusable call goes back to the model as an error result so it answers on its best reading.
- One ask per thread: the client marks the clarifying turn `clarified` in the history it sends, and the next call is not offered `ask_user`.
- `AskIQ.jsx`: `ClarifyChoices` buttons under the question. The bubble shows the label while the server gets the button's `value` (`sent`). Only the newest set is live; typing a reply answers it too. Each pick is one more question against the 20 an hour limit.
- Verified: `verify_iq_ask_clarify.py` (17 pass; the previous commit fails the 10 clarify checks) and `frontend/scripts/verify-ask-iq-clarify.mjs` in Chromium at 390px with the API stubbed (12 pass; the previous page renders no buttons).
- Not verified: how often the live model chooses to ask. That needs real traffic; the prompt is the only lever, so tune its wording first if it asks too much or too little.

## BetterIQ: the opposition's named XI, matched to the scouted squad (v9.109.10, Oct 2026)

Request: BetterIQ should pull the opposition's team selection for the fixture, using the match id, and match the named players to the players already scanned.

- Source: the plain match record the public Lineups page already reads (`gr.get_match_detail`, five minute cache). The fixture's match id is `Fixture.playhq_id`. New `services/iq_lineup.py` finds their side, normalises it with `lineups.normalise_team`, and matches it with `match_named` against the dossier squad. New route `GET /iq/opposition/lineup`; new card `OppLineup.jsx` under the game plan, for a fixture scout only. Not stored, not part of the cached dossier: the list moves until the first ball, the dossier lives seven days.
- Matching: participant GUID, then full name, then surname plus first initial (first names must agree; Ashton is not Angus). Ambiguous names match neither. Redacted juniors match by GUID only.
- Two pools, deliberately. A fixture scout is now scoped to the fixture's grade and the Match Type filter, so a 1st XI player named in the 3rds has no scouted form there. The second pool is their whole club with the scope switched off (`iq_filters.set_scope(None)` around `get_or_start_dossier`), and a player found there is tagged "from another side" with a note that the numbers are from other grades and formats. A named side's `danger_named` / `danger_missing` list says whether the scouted danger players are in the XI.
- A bug found while verifying: `iq_opponent._find_opponent_team` returns "the team that isn't ours" even when ours is absent from the record. `_opponent_team` here refuses that fallback unless our org is positively one of exactly two teams.
- States: `named`, `not_named` (normal early in the week; Check again bypasses the cache), `no_match`, `unavailable`, `building` (poll), `pending` (second pool still building).
- Verified: `verify_iq_opponent_lineup.py` (21 pass on real Postgres; the previous commit has no route) and `frontend/scripts/verify-opp-lineup.mjs` in Chromium at 390px (14 pass; the previous page renders no card).
- Known gaps: Ask IQ has no lineup tool yet; a fixture whose `grade_id` was never set (synced before it was stored) gets no fixture-grade default; a club that publishes late shows `not_named` until it does.

## BetterIQ: a quick analysis of the opposition's named players, in Ask IQ and on the card (v9.109.11, Oct 2026)

Request: be able to say "give me a quick analysis of the players selected by the opposition" and get which grades they have played and who is a threat.

- Grade history: scouted rows now carry `grades` (`[{name, matches}]`, distinct matches). The DB path selects `grade_canonical_label` per row; the live path passes the grade name through `_scout_grade` to `_accumulate(grade=)`. `DOSSIER_VERSION` 11 to 12. This season only: prior seasons are not read, and for a non-synced club the live scout covers up to `MAX_TEAMS_SCOUTED` grades.
- `iq_lineup`: the whole-club pool is now always read, not just for unplaced players, because the grade pool is filtered to one grade and cannot say where else a player plays. `attach_grades`, `build_analysis`, `ambiguous` rows (a name fitting two scouted players is "could not place", not "new to us"), `unsure_count`.
- Found by reading the generated text, not the assertions: `_team_rank` reads the `1` in "T20 Div 1" as a rung, which made a T20 side "higher" than a 3rd Grade. `_ordinal` now accepts spelled-out ordinals only. A one-game "threat" now says "small sample".
- Ask IQ: `opponent_lineup(fixture_id)` returns the analysis lines, each player's figures, where the figures came from, usual grade and grades this season, and danger players not named. The prompt tells the model to lead with threats and danger players not named, then grades, then new players, and to say when figures are from other grades and formats.
- Card: a "quick read" box above the list and a "This season: grade (n)" line per player.
- Verified: `verify_iq_opponent_lineup.py` 40 pass on real Postgres (the previous commit fails the 13 new checks), `verify-opp-lineup.mjs` 16 pass in Chromium. Not verified: how the live model words the answer from the tool result.

## BetterIQ: last season's figures on the named XI (v9.109.12, Oct 2026)

Reported from the first live use: a named player (Jacques Lee) showed 173 runs this season while he made 300+ last season in 6th grade; early in a season this year's sample is thin, so last season is the better read until a few games are in.

- `iq_lineup.attach_last_season` adds `last_season` (`label` like 2025/26, matches, innings, runs, average, strike rate, high score, wickets, economy) to every named player, from the club's cached Cricket Australia season totals (`iq_scout._get_or_start` on `career::<org>`; reused, not a second source, and the same cache the opposition player profile reads). Match by the player id already matched, then the participant id, then name within the club's career list (two fits match neither).
- "Last season" is the latest career year strictly before the year of the scouted season, so a club whose new season has no rows yet does not show the season the scout is already on as "last".
- A player with no scout this year but a last-season record is `career_only`: shown with "Last season only", counted separately, and no longer "new to us".
- The quick read and `_threat` lean on last season while `confidence` is low or the player is unscouted this year; once a player has a real sample, this season's figures stand alone. The Ask IQ tool returns `last_season` and the prompt tells the model to lead with it early in a season.
- The CA season rows carry no grade, so last season shows totals only, not which grade they were scored in. A club's calendar year bucket can include a winter competition, which would sit in the same year.
- Verified: `verify_iq_opponent_lineup.py` 48 pass on real Postgres with the CA season totals scripted through the real cache (the previous commit fails the 10 new checks); `verify-opp-lineup.mjs` 18 pass in Chromium.

## BetterIQ: this grade and the one beside it, over the last three seasons (v9.109.13, Oct 2026)

From the club's feedback after the last-season change: show each named player's stats combined in that grade or similar (5th/6th, 3rd/4th) for the last three seasons, and if they have played more in other grades, a stat from there too. The selector was on the scouting report, not Ask IQ.

- Data: `iq_scout._build_grade_career(org, name, years=3)`, cached as `gcareer::<org>`. The CA aggregate endpoints take a `grade_id` (the deep scan already used it per player to locate grades); asked per GRADE for the whole club it is a few dozen light calls once per club, not per-player scraping, and it works for a club we do not sync. Rows are `_rollup`s per (player, season, grade), so any set can be combined.
- `iq_lineup.attach_band_stats`: `_grade_level` / `_grade_format` parse the grade name; `_band` pairs levels; `_combine` sums counts and recomputes average, strike rate and economy; `band_stats` is the fixture's pair, `other_grade_stats` the busiest other group, shown only if they have more games there. Similar means the same pair and a compatible format (both formats known and different means not similar).
- The quick read, threat order and the Ask tool use the band record in place of last season when this season's sample is thin; the card shows last season only when there is no band record.
- Choices made without asking, easy to change: the window is the club's last three calendar years including the current one; a fixture grade with no format counts every format as similar; the other-grade line needs strictly more games than the band.
- Verified: `verify_iq_opponent_lineup.py` 60 pass on real Postgres with the per-grade table scripted through the real cache (the previous commit fails the band checks); `verify-opp-lineup.mjs` 21 pass. Not verified: the live aggregate calls with `grade_id` across three seasons (shape taken from `_locate_player_grades`), and how many grades a real club fields in the window.

### upcoming_fixtures was capped at ten and called itself the whole draw (v9.110.16)
Reported (Applecross): "Check the PSWL A game against Cockburn Blue" got "I can't see a PSWL A game vs Cockburn Blue", and "List all upcoming fixtures" got "Here are all 10 upcoming fixtures" while the club holds about 160. `list_opponents` took the first 12 by date and the tool sliced it to 10, so nothing past the first weekend (11 games) was reachable and the model had no way to know the list was partial.
- Why Cockburn Blue itself was missing: not the cap (a Saturday 14:00 game sorts ahead of the Sunday games the list did show). The query keeps `status = 'UPCOMING'` with a non-empty `opponent_name`, so the likely cause is that the fixture sync (v9.110.14) marked it CANCELLED because Cricket Australia no longer lists it and an XI was picked. Not confirmed against production data.
- Now: the tool takes `opponent`, `grade` (matches the grade or the team name), `from_date`, `to_date`, `limit` (default 15, max 40; an unreadable date is ignored). It returns `total_matching` and a note saying the page is NOT the whole draw. A filtered ask also returns `cancelled` with a note, so the model says "marked cancelled, CA no longer lists it" and never "does not exist". The system prompt tells the model to filter by what the user named.
- Also fixed: a sentence in the prompt (`whose figures are from 'their other`) was duplicated and read garbled.
- Proof (real Postgres, shipped tool): `backend/verification/verify_iq_upcoming_fixtures.py`, 20 checks; the control (previous commit) fails 15, including finding the game past the first page. Not exercised: the model's own use of the new arguments (needs a live Anthropic call).

### Ask IQ could not see our own picked XI (v9.113.14)
Reported (Applecross): asked for a summary of the One Day Grade 4 side selected for the weekend, Ask IQ said "our side hasn't been named in a filterable squad (the tool fell back to the whole club list)" and answered from all-time club performers, while the BetterSelect board showed a confirmed 12 for that fixture (OD4s v SMCC 8th XI). The tool list had `current_squad` (everyone who played in a season) and `opponent_lineup` (THEIR named side) and nothing that read `fixture_lineups`, so the model reached for `current_squad` and a grade filter, which is the whole club.
- New tool `our_selected_xi(fixture_id)` in `iq_ask.py`. It wraps `iq_selection.selection_analysis` (so it shares the Selection page's eligibility pool, form and flags) and returns the confirmed XI in batting order with captain, keeper, style, availability, last-5 form, `vs_this_opponent`, flags, the side's `balance`, `warnings` and `verdict`. `status` is `confirmed`, `draft_only` (nothing in `fixture_lineups`, a `selection_drafts` row exists: names only, labelled unconfirmed) or `not_selected`. A fixture of another club, a bad id or a missing id is an `error`, never read.
- System prompt: for questions about OUR side, `upcoming_fixtures` then `our_selected_xi`; never use `current_squad` or a grade filter as the picked side. A fixture question now chains up to five tools, inside `MAX_STEPS = 8`.
- Proof (real Postgres, shipped tool): `backend/verification/verify_iq_our_selected_xi.py`, 20 checks; the control (previous `iq_ask.py`) fails 13, on every check that needs the tool. Not exercised: the model's own choice to call it (needs a live Anthropic call), and the board's draft-versus-confirm state on the reporting club's real fixture. If their 12 was only autosaved to the board and never confirmed, the answer is now "draft_only" rather than a silent fallback.

### Ask IQ judges played games, and Match Review scores read the true totals (v9.122.3)
Reported (Applecross): asked Ask IQ for a 3-2-1 for the 3rd XI game on 17 October, it said it only covers upcoming fixtures and could not read the pasted `betterat.cricket/games/<id>` link. Separately, Match Review for that game showed 101/1 v 127/9 beside "Won".
- Score bug: `iq_review.game_review` summed `batting_innings.runs` and `bowling_spells.runs`, which leave extras out of both sides, so a won chase read as the lower total. It now prefers `games.innings_totals` (migration 233, CA's own `runsScored` and `numberOfWicketsFallen`) through `exact_scores()`: every innings we batted in, plus at least one of theirs, must carry a figure, else the whole thing falls back. The fallback sets `game.score_exact = false`, drops the score from the synthesis line and adds a coverage note; `MatchReview.jsx` shows "Approximate". The innings that are ours come from our own batting rows (player scope), so a shared fixture cannot swap sides.
- New Ask IQ tools in `iq_ask.py`: `recent_games` (played games, newest first, with the XI the fixture was picked as via `fixtures.playhq_id = games.id`, beside the grade; `team` matches either) and `match_performances` (accepts a whole pasted link, pulls the game id out of it). Both sit on new `iq_review.list_recent_games` and `game_performances`, which reuse `game_review` for the header, result, best stand and collapse, then add every one of our batters (slot, band, share of the team total), every bowler, and each wicket labelled by the dismissed batter's slot and score from `v_effective_bowler_wickets`.
- Wicket value (`_wicket_value`): top order (1 to 3) or a set batter (30+) is `high`, a tail slot (8 to 11) is `low`, anything else `medium`, and a set tail-ender is lifted to `medium`. It is slot plus score only; there is no ball-by-ball. The prompt tells the model to weigh this, to treat tail wickets as worth less, and to say it is scorecard only and our players only.
- Proof (real Postgres, shipped code): `backend/verification/verify_iq_match_performances.py`, 28 checks; the control (previous `iq_review.py` and `iq_ask.py`) fails 21, on every check that needs the new totals or tools. Not exercised: the model's actual vote choice (needs a live key). `verify_iq_our_selected_xi.py` errors on a clean checkout too (its harness has no `team_sides` table), so it is not evidence either way.

### Ask BetterIQ showed "System refreshing" on a long question (v9.129.10)
Reported (Applecross, photo of Ask BetterIQ): "Applecross vs Kardiniya Lakes, what is the win..." answered with "System refreshing. Please wait a moment…", and the user said it happens often.
- Cause: that text is not an Ask IQ message. `frontend/nginx.conf` returns it from `@backend_down` for any 502, 503 or 504 on `/api/`, and `api.js` `statusMessage` shows it for the same statuses. `/api/iq/ask` had no location of its own, so it used `location /api/` with nginx's default 60s `proxy_read_timeout`. One question is up to `MAX_STEPS` + 1 sequential model calls (Opus) with a database or scouting lookup between each, so a fixture or two-club question regularly passes 60s. nginx generated the 504 itself and the catch-all relabelled it. The backend was healthy and kept working after the client was told the site was refreshing.
- Fix: `location = /api/iq/ask` with a 300s read and send timeout (`error_page` repeated, since a location with none of its own does not inherit `/api/`'s). `iq_ask.answer` now wraps `_answer` in `asyncio.wait_for(..., ANSWER_DEADLINE_SEC = 240)` and returns `{available: false, message}` saying the question took too long and to narrow it, so the page shows a readable error (AskIQ renders `message`) before any proxy gives up.
- Proof: the wrapper only, against the shipped `iq_ask` with its heavy imports stubbed (a fast answer passes through, a slow one at a 0.2s deadline returns the message). The nginx change is not exercised: no nginx or docker in the sandbox. Not covered: nginx-proxy-manager sits in front of the frontend container and has its own read timeout (60s by default); if the message persists after deploy, raise it for the betterat.cricket proxy host (Advanced: `proxy_read_timeout 300s;`).

### Cheat sheet: wrong grade in the corner, "Our edge" from the whole squad (v9.129.12)
Reported (Applecross, photo of the sheet for a One Day Grade 4 fixture vs North Perth): the top right said "Twenty20 Div 1", and "Our edge" named players who were not in the selected XI.
- Header: `CheatSheet.jsx` printed `report.last_meeting.grade`, the grade of the most recent meeting, which is often another format. `opposition_report` now returns `fixture` (`grade_name`, `team_name`, `played_on`, read from `fixtures` scoped to the club; `None` for an unknown or another club's id) and the header uses it. The last meeting's grade is captioned under "Last meeting", and the head to head is labelled "all grades" because the instant report is not grade scoped (only the dossier takes the fixture's grade, see rule 22a).
- Our edge: `report.our_performers` is every active player of ours ranked by output against the opponent (selection intel for picking the side). New opt-in `selected_only` (route `GET /iq/opposition/report?selected_only=true`, `api.iqOppositionReport({selectedOnly})`, sent only by the cheat sheet and only with a fixture) restricts it to the picked XI through `iq._selected_xi_ids`: `fixture_lineups` (`confirmed`), else the board's `selection_drafts` slots (`draft`), else `none`, in which case the lists are empty and the column says no XI is picked. The restriction is `p.id = ANY(CAST(:pids AS uuid[]))` inside `_our_performers_vs`, before the top 10 cut, so a pick ranked 13th club-wide still shows. `[]` means nobody, `None` means no restriction. The payload carries `selected_xi: {status, count}`; it is `None` when the flag is not used. Match Preview, the Opposition page and Ask IQ are untouched.
- Proof: `backend/verification/verify_iq_cheatsheet_xi.py` (real Postgres, shipped `opposition_report`, 22 checks; the previous `iq.py` fails 14, including the whole squad coming back and no fixture header) and `frontend/scripts/verify-cheatsheet-xi.mjs` (real page, stubbed API, 14 checks; the previous page fails the header, the label and the request). Not covered: the draft case reads `selection_drafts.draft.slots` the way `iq_ask._tool_our_selected_xi` does, so a change to that shape needs both.

### BetterIQ called every player "he" (v9.129.13)
Reported (Applecross): in a women's match BetterIQ refers to the women as "he" and "him". Also reported from the cheat sheet photo: "Our edge" listed one player twice (Barendse for 378 runs, then again for 19 wickets).
- Cause: about 370 lines of generated text assumed a man. 272 of them in the phrase pools of `iq_phrases.py` (archetype descriptions and plans), the rest in `iq_opponent` (dismissal notes, "see him off", "danger man"), `iq_scout` (deep-scan notes), `iq_trends`, and the frontend (`scoutDna.js`, `ScoutingCard`, `PlayerDeepDive`, `OppPlayerProfile`, `MatchPreview`, `CheatSheet`). The opposition's gender is not held per player (CA participants carry none) and one text path serves men's, women's, mixed and junior sides, so choosing he or she by grade would still guess wrong for mixed and junior. Everything now uses singular "they", or no pronoun.
- How: the pools were converted with a script (pronouns plus verb agreement) and then every changed line was read; the script's misses (a second verb after "and", "squeezes", "if he's given time") were fixed by hand. Fielding vocabulary stays ("third man", "keep fielders back"). Gendered nouns went: danger man, main man, go-to man, bogey man, iron-man, "the man with the bat", batsman, gloveman, glovesman. Fragments with no subject ("Bats within themselves") are left as they were.
- `iq_opponent.DOSSIER_VERSION` 12 to 13 and `iq_scout.DEEP_VERSION` 3 to 4, so cached dossiers and deep scans rebuild instead of serving "he" for up to 7 days (rule 15). The Ask IQ system prompt got a pronoun rule: name or "they", never infer gender from a name, "batter" not "batsman".
- Double up: `CheatSheet.ourEdgeRows` merges the batting and bowling lists by `player_id` (name when there is none), so an all-rounder is one row with both records.
- Proof: `backend/verification/verify_iq_neutral_pronouns.py` (no database; scans every string literal in the IQ services with `ast`, docstrings skipped; presence controls for the scanner; the previous services directory is the control and reports 284 gendered strings, the shipped code 0) and `frontend/scripts/verify-cheatsheet-xi.mjs` (now 19 checks: the all-rounder row and a scan of the BetterIQ screens; the previous page fails 3). Not covered: a player's name or a club-typed note can still contain any wording, and text written by Ask IQ's model depends on the prompt rule, which is not exercised without a live key.

### Ask BetterIQ froze at 94% then said "System refreshing" (v9.143.5.3)
Reported (Applecross): a long question sat at 94% and then showed "System refreshing. Please wait a moment…". Production logs for the hour held two `iq_ask: no answer inside 240s` warnings, about 100s apart, and no tool or model failure lines.
- The 94% is the ceiling of `useLoadingProgress` (`components/ProgressBar.jsx`): a timer curve, not progress. With `expectedMs={7000}` it parked at 94% within about 15s and stayed there for as long as the answer took.
- The backend was running each question the full 240s, so the proxy in front gave up first. The frontend nginx has a 300s block for `/api/iq/ask`, but nginx-proxy-manager has its own read timeout (60s by default) and is not in this repo. The 504 it returns is HTML, which `api.js` turns into "System refreshing". The v9.129.10 note already flagged this as not covered; the fix is on the server (NPM proxy host for betterat.cricket, Advanced: `proxy_read_timeout 300s;` and `proxy_send_timeout 300s;`).
- Why the questions run over 4 minutes is not known. No tool or model call raised, so the time went into slow steps or one hung call. `iq_ask` now logs every model call and tool call with its duration (WARNING from 20s, `SLOW_STEP_SEC`), and a question that hits the deadline logs the step it was still in, the steps that had finished and the first 200 characters of the question. Read it with `docker compose logs betterstats-backend | grep iq_ask`.
- Page: `AskWaiting` replaces the fixed bar. Wording changes at 15s and 45s, the seconds show, and the bar is paced over 45s. `iqAsk` takes an `AbortSignal`; the page aborts at `ASK_TIMEOUT_MS = 250000` (just over the backend's 240s, so the backend's message wins when it arrives) and unlocks the ask bar. A 502, 503 or 504 on this route reads as "the connection dropped" rather than the site-wide message.
- Proof: `frontend/scripts/verify-ask-iq-wait.mjs` (real page in Chromium, `/iq/ask` stubbed, page clock faked so four minutes runs at once, 390px overflow checked): 17 pass on the new page, the previous `AskIQ.jsx` and `api.js` fail 10, on exactly the frozen wording, the 94% bar, the locked ask bar and the "System refreshing" text. The deadline log was checked with a scratch script against the shipped `iq_ask.answer` (a hung tool is named, the finished model call is listed, a normal answer logs its time). `verify_iq_ask_clarify.py` still passes 17 of 17. Not covered: the NPM change, and the cause of the slow question.

### Ask BetterIQ stalled on find_players, about 111s a call (v9.143.5.4)
Reported (Applecross): after v9.143.5.3 shipped its timing logs, the first slow question showed `tool find_players took 110.9s` and `111.6s` (two questions at once) while every model call took 2.1 to 5.8s and `upcoming_fixtures` took 0.1s. So it was not API credits or the model: the model answered quickly and then waited on one database lookup.
- Cause: `iq_ask._tool_find_players` and `_resolve_pid` called `iq_players.list_all_players(session, org)` for the WHOLE club, which aggregates every player ever held and then raises every one to the by-grade grid total (`aggregations.grid_matches_for_players`, which reads the heavy views per id and only caches a roster-sized answer for two minutes). The name filter and the `[:40]` came afterwards, in Python. A name lookup paid for the whole roster. Which half of that is the 111s on the live database is not measured here; the new log line splits it.
- Fix: `list_all_players(session, org, *, query=None, grid_for=None)`. `query` filters by name in SQL first (LIKE wildcards escaped), then the aggregate is scoped with `p.id = ANY(CAST(:ids AS uuid[]))` (rule 11). `grid_for=N` raises only the first N rows to the grid. `find_players` passes `query` and `grid_for=40`; `_resolve_pid` passes `query` and `grid_for=8` (the ambiguity list shows 8). With no arguments it is the old call: the Players page and `routers/iq.py` are unchanged. Every match is still found, so an exact name still wins over longer names that contain it.
- A line is logged per call: `iq roster: N players (M raised to the grid) for org X, stats Ns, grid Ns`, at WARNING from 20s (`iq_players.SLOW_SEC`). Read it with `docker compose logs betterstats-backend | grep "iq roster"`. If a lookup is still slow after this, that line says whether the stats query or the grid is the one.
- Proof: `backend/verification/verify_iq_find_players.py`, 19 checks against a real Postgres (the schema and seed of `verify_board_games_match_profile.py`, plus 600 filler players). Same rows, order and figures as the whole-roster path for four names; the grade-raised 7 games kept; a two-player lookup asks the grid loader about 2 ids, where the previous code asked about 668; a 600-match lookup raises only 40; an exact name beats 60 longer ones; `_` and `%` match themselves. The control (previous `iq_players.py` and `iq_ask.py`) fails exactly the three work-amount checks. A toy database shows what the work scales with, not the production seconds, which is the part to confirm after deploy. Neighbouring suites still pass: `verify_board_games_match_profile.py` 66, `verify_iq_ask_clarify.py` 17, `verify_iq_neutral_pronouns.py` 12.

## BetterIQ: Against us tab on the opposition player profile (v9.145.1)

Asked for by a club scouting a Western Suburbs batter they had met twice in a year: the profile showed overview, batting and bowling, but nothing on how the player had fared against them. The dossier's `vs_us` block only covered players in this season's squad scan and only carried totals.

- New `services/iq_vs_us.py` and `GET /iq/opposition/player-vs-us` (plus `POST .../refresh`). It lists our games against the opponent with `_our_games_vs` (which now also returns `grade_name`), reads each game's CA scorecard from the shared cache, keeps the rows involving this one player, and returns batting and bowling against us, `got_them_out` (our bowlers), `fielded_them` (our catchers, stumpers, run-out fielders), `victims` (our batters they dismissed as bowler), `their_fielding` (our batters they caught or ran out), a game log, rule-based `lines` and coverage `notes`.
- The player is found on their sheet by GUID, else by a full name that only one of their players carries (CA can issue a second GUID). Names in `dismissalText` resolve through the innings' bowling and fielding rows, then the team sheet. Run-out fielders come from `run out (A / B)`. Our CA GUIDs map to our player ids (`players.organisation_id = our club`) so names link to Form & trends.
- Built in the background and polled like the deep scan (`iq_scout._get_or_start`), cache key `pvsus::<opp_key>::<player>` plus the Grade Type / Match Type signature. A club we have never played answers at once with zero games and no lines. Manual games without a CA card are counted and named in the notes.
- Frontend: an Against us tab (second), and an Against <club> headline at the top of Overview that replaces the old totals card when the new record has games. `OppPlayerDetail` takes `oppKey` (all three callers pass it).
- 390px: the profile column in `OppositionPlayer` and `PlayerHub` now has `min-w-0`. Before this change the page was already 417px wide on a phone; the extra tab pushed it to 514px.
- Proof: `backend/verification/verify_iq_player_vs_us.py` (22 checks; the previous commit fails 20, the two that pass are the "not counted" checks) and `frontend/scripts/verify-opp-player-vs-us.mjs` (17 checks, wire request, links, 390px). `verify_iq_neutral_pronouns.py` now covers `iq_vs_us.py`.

## Ask BetterIQ: an opposition player by name, against us (v9.145.2)

Reported: "what is Sahil Bhayana and Tushar Sachdeva's records against Applecross?" got "the tools I have give me how OUR players go against a given opponent, not how a named opposition player has gone against us". No tool took an opposition player's name.

- New tool `opposition_player_vs_us(name, opponent?)` in `iq_ask.py`, backed by `iq_vs_us.find_and_read`. With a club, it reads our games against that club and finds the player on their sheets by name. Without one it looks for candidates in order: this club's cached `opposition_dossiers` payloads (dossier squads, club careers, deep and vs-us scans: name plus GUID), then `bowler_wickets` batter names (club, no GUID), then, only if both are empty, the opposition team sheets of our last 80 games from the last two years (`FIND_SCAN_GAMES`, `FIND_SCAN_DAYS`). At most `MAX_FIND_CLUBS` clubs are read in full; only clubs where the player actually appears are returned.
- `player_vs_us_now` builds the record inline (reusing a fresh `pvsus::` cache row, writing one when it finds the player) so the model gets an answer in one turn rather than `building`. `_build` now fetches cards six at a time.
- `_find_player_in_team` falls back to `name_matches` (surname must agree, first name equal or an initial; "Bhayana, Sahil" reads as "Sahil Bhayana") when the GUID and the exact name miss, and only a single matching player counts.
- Prompt: an opposition name goes to this tool; never answer that the tools only cover our players.
- Proof: `verify_iq_player_vs_us.py` now 35 checks; against v9.145.1 the 13 Ask IQ checks fail (`unknown tool`). The harness gained `org_merge_logs`, copied from the lifespan DDL.

## Ask BetterIQ sends stats questions to StatLab (v9.167.3)

Asked for: a stats question like "what is the most maidens bowled by a player in a One Day game" should be worked out into StatLab filters, with a "Send to StatLab" button that opens the report filtered.

- New `services/iq_statlab.py` and Ask IQ tool `statlab_report` (appended to `iq_ask.TOOLS`). The model picks a `target` with `sort_by`/`sort_dir`, or one `derived` report, plus filters (metric floors) and context (match types, grade types, seasons, grades, opposition, results, finals/captain/keeper, one player, dates, years, dismissals, batting positions, first N matches, milestone). The tool description lists every target's metrics and every derived report from `statlab.TARGETS` / `DERIVED_QUERIES`, so a new metric or derived report reaches the model without an edit here.
- Everything is checked against the club's data: a metric not on the table, an unknown grade (the error lists the real ones, matched case-insensitively to the Grade picker's names), an unknown season or an unresolved player is an error and no link. Season labels resolve to the club's own season rows (`with_season_scope` widens them as usual). A filter the table cannot read is dropped by `iq_statlab.prune_context`, which mirrors `pruneContext`/`TARGET_GUIDE` in `StatLab.jsx`, and the result's `notes` say so.
- The report is run for a 5-row preview through `statlab.run_query`/`run_derived` with `grade_scope.resolve_scope`, the same path as the StatLab routes, with a 45s cap (a slow or failed preview still returns the link). Junior hiding is not applied: Ask IQ is MANAGE_IQ, the club's own admins.
- The link is StatLab's own URL format (`target`, `sort`, `dir`, `ft`, `c_<key>`) plus `derived`, `run=1` and `title`. `iq_ask._answer` lifts the last `statlab` payload of the turn onto the response; the page draws the button from that, never from the answer text, and only follows a same-site `/<slug>/statlab?` path. A club with no slug gets no link.
- StatLab reads `derived`, `run` and `title` once on arrival (`arrivalRef`), waits for the club and the schema, then runs the report; `title` becomes the page title for a table, a derived report keeps its schema label. A plain StatLab address still waits for a pick.
- Ask IQ opens StatLab in a new tab because the thread lives only in the page.
- Proof: `backend/verification/verify_iq_statlab.py` (28 checks, real Postgres, shipped views; the link is decoded as the page does and sent to the shipped `/statlab/query` and derived routes, which return the preview's rows; the shipped `iq_ask.answer` loop with a scripted model carries the link). The previous commit fails 18, without crashing. `frontend/scripts/verify-ask-iq-statlab.mjs` (22 checks, wire request, title, derived route, 390px); the previous build fails 16.

## v9.170.9: Team analysis counts shared fixtures the other club synced first

Fourteen reads in `services/iq_team.py` (`_partnerships`, `_team_fielding`, `_all_rounders`, `_batting_pairs`, `_attack_structure`, `_collapses`, `_combinations`, `pair_synergy`, `_discipline`, `_wickets_quality`, `_collapse_bowlers`, `_team_starts`, `_role_ratings`, `_batting_extra`) plus `_captaincy` decided "this game is ours" from the season owner and filtered the season on the game's own grade row. A shared fixture the other club synced first is filed under their grade and season, so it fell out of all of them. `_captaincy` passed the ownership audit only because its CTE is named `our_games`, which the scan treats as a safe marker.

Fix: a module-level `_OURS` (`club_game_sql("g", "org")`) replaces every owner-only predicate; `_scope` now matches the season with `season_member_clause_cross_club("gr.season_id", ...)` (and `season_ids_cross_club` in Compare mode); captaincy, combinations, pair synergy and team starts read `_OUR_RESULT`, the result re-derived from `winning_team` against our side (the same CASE `_per_game` uses), since `g.result` is written from the first-syncing club's side. Player scoping was already in place on each read. `team_seasons`, `team_grades` and `player_impact`'s season-total joins stay on the club's own rows (lists of the club's own seasons and grades, and per-player season aggregates). The 14 baseline entries came off `audit_game_ownership_reads.BASELINE`.

Proof: `verify_iq_team_shared_fixtures.py`, twelve games filed under the other club's sibling season, won by us but stored as LOSS, with the other side's player batting, bowling, opening, fielding and captaining in every one: 55 passed; against the previous commit 18 passed and 37 failed (the 18 are "the other side is not named" checks, each paired with a presence check that fails). `verify_captain_fills` 31, `verify_grade_identity_key` 49, `verify_iq_dossier_scope` 28, `verify_iq_neutral_pronouns` 12, `verify_statlab_venue` 62, `verify_shared_fixture_reads` 26, `verify_captain_stats_manual` 18 pass. `verify_rate_coverage_everywhere` fails one section (the captain panel call passes a stale positional signature) identically on the previous commit.

## v9.170.10: Three more owner-only reads, and the head-to-head list

The three functions the ownership audit still flagged outside its baseline, plus the list the first one feeds:

* `iq_vs_us._scan_candidates` (Ask IQ's last-resort team-sheet scan) took games from `g.organisation_id` and read the opponent from `opp_org_id`/`opp_club_name`, which the first-syncing club stamps from ITS side, so on a game the other club synced first they named us. Now `club_game_sql` for ownership and `opposition_names.side_raw_key_sql` / `side_opp_org_sql` / `side_opp_name_sql` for the opponent: the other side's org id when the row records our side. An org id is the Cricket Australia org GUID, the same value `opp_org_id` holds on the club's own games, so the key reads the same whoever synced.
* `iq_opponent._our_games_vs` (the head-to-head list behind it) had the same two problems and was not flagged (the scan misses it); fixed the same way with `_OPP_KEY_SIDE`.
* `records.build_milestones` with a grade picked never scoped games by owner, but its renamed-grade match only knew a rename on the game's own grade row. A shared fixture in the other club's row of the same grade now matches when one of OUR grades of that raw name is shown as the picked grade. The remaining owner references (our own grade names, the active-player list from season totals) are on the baseline as deliberate under `build_milestones`; the stale `get_records_milestones` entry went.
* `trial_summary._history` counts a synced season as holding data when a game of the club (home or away side) sits under another club's row of the same Cricket Australia season.

The ownership audit now passes with no new and no stale entries.

Proof: `verify_shared_fixture_misc.py` 11 passed; against the previous commit 6 passed and 5 failed (the shared-game checks; the 6 are controls and "never us" checks). `verify_iq_opponent_lineup` 60, `verify_iq_player_vs_us` 35, `verify_opponent_name_match` 17, `verify_milestone_grade_schemes` 56, `verify_milestone_scheme` 38, `verify_upcoming_milestones` 24, `verify_milestone_lens` 34, `verify_records_cache` all OK, `verify_trial_summary` 54.

## v9.174.13: Teammates counted names on the sheet

Applecross reported Teammates counting games where a player was picked and then taken off the lineup. `iq_teammates` read every `game_appearances` row for both players. It now applies `appearance_counts_as_match` to the focal player, each teammate and the with/without split, so a withdrawal (`is_reserve` TRUE, no slot), a 12th man and a club's mark drop out. Verified in `verify_sub_fielder_and_teammates.py` section 4 (control fails 4 of 7).
