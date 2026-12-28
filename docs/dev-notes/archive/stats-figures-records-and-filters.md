# Archive: stats-figures-records-and-filters

Verbatim history moved out of `CLAUDE.md` on 2026-09-30. NOT loaded into context automatically.
Scope: Career and season figures, rates, milestones, grade type / match type / competition scopes, StatLab, records, awards.
Read the distilled rules first: `docs/dev-notes/guides/stats-figures-records-and-filters.md`. Open this file only when you need the full reasoning, measurements or history behind a rule, and search it (grep) rather than reading it whole.
Sections are in their original relative order. The `BEGIN`/`END` comments carry the line range in the untouched copy `CLAUDE.original-2026-09-30.md`.

<!-- BEGIN original CLAUDE.md L454-537 -->
## A milestone is measured on the profile's figure, and a junior split is SHOWN (v9.93.0, Sep 2026)

Reported off Shoalwater Bay's Milestones page: S Hetel 87 short of 6,000 with
5,924 on his profile, A Godfrey 3 short of 200 wickets on 478, P Ritchie 2
short of 200 catches on 201, and J Hind 18 from 3,000 "including junior games".

- **THE SCAN SUMMED THE BASE `player_season_stats`, THE PROFILE READS THE VIEW.**
  So every imported or hand-entered match was missing from the milestone and
  present on the profile. `services/milestone_totals.profile_totals` is now the
  ONE definition: the figures the profile opens on (club default grade
  categories, auto-widened for a junior-only player), batched per scope group
  with the ids bound as an array. The Milestones page, the dashboard, the admin
  report, the player's own card and the notification all read it. The suite
  asserts EQUALITY with `get_career_*` player by player under two club
  defaults, not a mirrored query.
- **NO SENIOR/JUNIOR SWITCH, BECAUSE THE EMAIL CANNOT PRESS ONE.** Asked for as
  a toggle, then settled as "predict it and show both". A player with junior
  AND open-age records carries `junior_split` (with / without their junior
  matches) on every entry, `counts` names which the headline is, and a
  milestone only the other figure is close to arrives as its own `variant`
  entry. The notification's dedupe key carries the variant's basis and its body
  gives both figures. **This reverses v9.64.0's "milestones are never
  filtered"**: they now follow the profile's default, which is what the club
  compares them against. A toggle can still be added later as a filter over
  these fields without changing what an email says.
- **"WITHOUT JUNIOR" IS JUDGED ON THE PRIMARY CATEGORY** (`resolve_scope(...,
  judge_primary=True)`). An explicit all-but-junior pick is an inclusion and
  keeps a Girls Under 16 grade on its women's half; that is junior cricket.
- **THE STORED MILESTONES RECONCILE.** `sync._compute_milestones(reconcile=True)`
  removes a threshold the current figure no longer reaches (the only writer of
  `milestones` is this function, so it is our output, never a club's typing) and
  a threshold still reached keeps its date. It runs at the END of the sync now,
  after the scorecards and the import reconcile, because a scoped career counts
  scorecards a Full Rebuild has just wiped; a run with `match_pull_failed` only
  adds. `python -m app.scripts.reconcile_milestones <org|all> [--apply]` repairs
  what September's double count minted. **Run it for Shoalwater after deploy.**
- **A STORED MILESTONE IS REACHED ON EITHER FIGURE, NOT THE PROFILE'S ALONE
  (v9.93.1).** The first cut reconciled against the profile's figure only, and
  its dry run on Shoalwater proposed removing **352** milestones against 67
  added. Two real cases were being deleted: a player who reached 50 matches
  WITH his junior games counted (the club default leaves them out), and a
  veteran whose scoped figure is counted from scorecards and sits below Cricket
  Australia's own career total (the control run reads Hetel's scoped runs as
  911 against a 5,913 career). The writer now takes `max(profile figure, whole
  career)`, the whole career being the unscoped effective view, correct since
  309. The phantoms still go, because nothing reaches a 500 wickets on 478.
  **A CATCH-UP ADD IS UNDATED.** A threshold the whole career had already
  passed before the club's latest season is written with `achieved_at` NULL
  ("reached, date unknown", a dash on every screen), because
  `_src_milestone_achieved` announces anything dated in the last 21 days and a
  club would otherwise be emailed that a veteran "just reached" 5,000 runs from
  an imported history. Control run: the dated writer announces Hetel's 500
  through 5,000 runs at once. `reconcile_milestones`' dry run now prints each
  removal's recorded date and current figures; Shoalwater's was 101 dated
  10 Sep (the double count), 4 dated 24 Sep, all wickets (the 037-shape
  bowling fan-out), and 9 dated 2 Sep, none reached by any figure now.
  **Never run a reconcile's `--apply` off a dry run whose REMOVE list is
  dominated by juniors-turned-seniors; that is the scope talking, not a bug
  being fixed.**
- **"BEFORE THIS SEASON" IS NOT ENOUGH IN AN OFF-SEASON (v9.93.2).** A club's
  newest season row is still last summer's until the new one syncs, so every
  threshold crossed during that summer read as new and would have been dated
  today and emailed as "just reached", months after the game. A threshold is
  now dated only when the player has a game inside the notification window
  (`notification_scan.LOOKBACK_DAYS`, 21 days); otherwise, and for a player with
  no game at all, it is undated. `_compute_milestones` reports `dated`, and
  `reconcile_milestones` marks those additions and prints line-buffered so a run
  redirected to a file can be `tail -f`'d. Control run: 3 of 81 fail.
  **That first cut made an all-clubs run take 3+ hours (v9.95.1)**: it joined
  `v_effective_games` for EVERY player at every club. It now asks only about the
  players with a candidate addition not already history by the season test, off
  the base `games`/`manual_games` tables (a paired twin carries the same date),
  the script sets `jit = off`, and an `all` run prints `[n/N] club: … (Ns)` per
  club so a slow run cannot read as a stuck one.
- **Verified against a real Postgres** (`verify_milestone_figures.py`, 72
  checks now; a control run with the profile-only writer fails the 3 new ones,
  removing Hetel's 1,000-5,000 runs; the original 66
  checks) **with a control run**: 45 fail against the previous build, reporting
  the club's own "87", "3 short of 200" and "2 short of 200". Chromium
  (`verify_milestone_split_browser.mjs`, 10; control fails 5). Neighbours
  re-run: upcoming milestones 24, match coverage 66, junior residual 24,
  notifications 146, manual games import 194, competitions 136, shared
  fixtures 38.

<!-- END original CLAUDE.md L454-537 -->
<!-- BEGIN original CLAUDE.md L3112-3202 -->
## A RETIRED NOT OUT IS NOT A DISMISSAL, and a plain RETIRED is (v9.66.0, Sep 2026)

Reported by a club with two screenshots of one player. Lily Thompson, Payneham
CC, SGCL Metro U18, 2025/26: her profile header read **15.40**, matching
PlayCricket, and StatLab with the grade picked read **12.83**. 77 runs and 8
innings on both.

- **`sync.py` DECIDED THIS WITH `not_out = dt_id == 1`**, so every retirement
  landed in the database flagged as a wicket. Any figure worked out from our own
  scorecards then put it in the average's denominator: 77 / (8 - 2) = 12.83
  against CA's 77 / (8 - 3) = 15.40. The unfiltered header was right only because
  it reads `player_season_stats.not_outs`, which is CA's own `battingNotOuts`
  copied verbatim — so the two paths disagreed by exactly one innings and the
  club could see both numbers on one screen.
- **THE TWO RETIREMENTS ARE DIFFERENT INNINGS, AND THAT IS THE WHOLE FIX.** MCC
  Law 25.4.2 ("Retired - not out", illness or injury, did not resume) is not a
  dismissal; **25.4.3 ("Retired - out", retired for any other reason without the
  opposing captain's consent) IS one**, credited to no bowler. CA sends both, as
  separate ids, and treats them exactly the way the Law does.
- **`services/dismissal.py` IS THE ONE RULE**, and it is deliberately a
  whole-phrase match. **NEVER write this as `LIKE 'retired%'`** — that sweeps
  CA's plain `Retired` in with the two not-out retirements and hands every
  retired-out batter an average they have not earned, which is this same bug
  pointed the other way. The suite pins both directions for exactly that reason.
- **CA'S VOCABULARY WAS ENUMERATED LIVE, NOT ASSUMED**: 260 real scorecards
  across 33 grades give `0 Did Not Bat, 1 Not Out, 2 Caught, 3 LBW, 4 Bowled,
  5 Stumped, 6 Run Out, 8 Retired Hurt, 13 Retired, 14 Retired Not Out,
  15 Absent`. **8, 13 and 14 are three different answers** and no amount of
  reading the code would have told us which.
- **RECONCILED AGAINST CA'S OWN AGGREGATE BOTH WAYS, which is what settled 13.**
  Lily's `battingNotOuts: 3` over two plain not outs plus one Retired Not Out
  proves 14 is a not out. N Raux (Murrumbidgee, 2025/26) retired for 0 and CA
  counted it among his `batting0s` with `battingNotOuts: 1` for his one genuine
  not out — a duck AND a wicket. **8 (Retired Hurt) rests on the Law and on
  CA's naming, not on a measurement**: the aggregate for the one live case found
  belongs to a club outside the sample, and the note says so rather than
  implying it was checked.
- **THE FIX IS THE WRITER, NOT THE READERS.** Every average in the app was
  already `runs / (innings - not_outs)`; they were all reading a flag that was
  wrong. So the change is one line in `sync.py`, the same line in the live
  scorecard merge, and a backfill — not thirty query edits.
- **`python -m app.scripts.backfill_retired_not_out <org|all> --apply`** repairs
  what is stored. No network at all: the dismissal name is already on the row,
  so it is a plain UPDATE, quick enough to run platform-wide and idempotent. Dry
  run by default.
- **PRESSING FIX MISSING TOTALS AGAIN REPAIRS NOTHING, so the backfill does it.**
  `_backfill_missing_season_stats` ends `ON CONFLICT (player_id, season_id) DO
  NOTHING`, so a second run writes nothing at all to a row that already exists —
  and its `source='backfill'` rows were rolled up FROM the old flag, for the
  (player, season) pairs CA omits. The script re-derives their `not_outs` and
  `ducks` from the corrected innings, AFTER fixing those innings, or it would
  re-derive from the very flag it is correcting. **CA's own `source='api'` rows
  are never touched** — they already had this right and are what we reconcile
  against. Found by reading the INSERT, not by assuming a re-run would do it;
  the suite pins the `ON CONFLICT` clause so the reasoning cannot go stale.
- **TWO AVERAGES ON ONE PROFILE, found by auditing rather than by the report.**
  By-opposition and by-venue divided by `NOT not_out AND dismissal_type IS NOT
  NULL`, so an uploaded card whose dismissal column was never read dropped out of
  the denominator there and stayed in it on the career header. Batting by
  position and by grade had the same shape. All four are `innings - not outs`
  now, and **the suite asserts it structurally on the ALIAS** so a new board
  cannot reintroduce it.
- **THE WICKET COUNTERS BESIDE THEM WERE DELIBERATELY LEFT** (`wkts_lost`,
  `our_wkts_lost`, the fantasy engine's `out`). How many wickets a side lost is a
  different question from how many times a batter was dismissed, and nobody asked
  for those to move. They still improve for free, since a retirement is no longer
  a wicket.
- **A RETIREMENT IS NOT A WAY OF GETTING OUT**, so it leaves the How I Get Out
  donut and the record book's unusual dismissals. A retired-OUT stays on both.
  Retiring for 0 is no longer a duck; retiring OUT for 0 still is.
- **Verified against a real Postgres**
  (`backend/verification/verify_retired_not_out.py`, 64 checks through the
  shipped aggregation, StatLab, backfill and writer code: the reported card
  replayed innings by innings, the average agreeing across the career header,
  by-opposition, by-venue, by-grade, the leaderboard and StatLab, a retired-out
  still counting as a dismissal and a duck, retired hurt not, the backfill's dry
  run / apply / no-op re-run / club scoping / never touching a retired-out, and
  the SQL and Python rules agreeing row by row) **with a control run**: 27 of the
  64 fail against the previous commit, reporting the customer's own **12.83** on
  both the profile and StatLab.
- **THE FIXTURE IS SEEDED THROUGH THE CODE UNDER TEST, and the first cut was not.**
  It repaired the rows with the backfill before reading them, so every check
  about the average passed against the broken code — the one thing a control run
  exists to catch. `writer_flag()` asks the shipped rule and falls back to the
  old `dismissalTypeId == 1` when the module is absent, so the control stores the
  fixture exactly as a club's real database holds it today.
- **NOTICED, NOT FIXED**: `player_season_stats.batting_average` still stores CA's
  own figure and a few BetterIQ features read it rather than recomputing. It
  agrees with ours now, so it is no longer a divergence, but it is a second
  stored copy of a derived number.

<!-- END original CLAUDE.md L3112-3202 -->
<!-- BEGIN original CLAUDE.md L3203-3427 -->
## A rate is only as good as the innings behind it (migration 282, v9.59.0, Sep 2026)

**Asked for as a RULE to set, not off a live report** — the 500 runs / 150 balls
/ 333.33 below is a worked example chosen to make the arithmetic obvious, and
nobody has measured how far a real club's figures move. What WAS established
before building is that the mechanism is real: a season scored partly on an iPad
and partly in a written book gives CA a runs total covering every innings and a
balls total covering only the ones somebody typed in, every rate in the app
summed those two halves separately, and `sync.py` wrote a missing ball count as
a zero. **How much any club's figures actually shift is still unmeasured** —
`SELECT` the innings where `balls = 0 AND runs > 0` against a real database to
find out.

- **RUNS AND BALLS MUST COME FROM THE SAME INNINGS, and that is the whole
  rule.** Every rate in the app was `SUM(runs) / SUM(balls)` across a season or
  career, which divides one population by another: the runs from the un-balled
  innings land in the numerator with nothing behind them in the denominator.
  `services/rate_coverage.py` is the one definition, mirroring `game_status` and
  `grade_scope`. **This is the rule `sync._derive_partnerships_grassroots`
  already applies to stands** — when the inputs do not reconcile, refuse to
  derive a figure from them rather than publishing a wrong one.
- **A ZERO BALL COUNT BEHIND REAL RUNS IS NOT A BALL COUNT, and that half is
  load-bearing rather than defensive.** `sync.py` wrote
  `balls=row.get("ballsFaced") or 0`, so a missing count from CA has ALWAYS
  landed in the database as a zero rather than a NULL. Testing `balls IS NOT
  NULL` alone would therefore read every one of those innings as covered and
  reproduce the reported bug one level down. Covered is `balls IS NOT NULL AND
  (balls > 0 OR runs = 0)`; the sync preserves NULL going forward, and the
  zero-with-runs test is what covers the history already stored. **Found by
  reading the writer, not the reader.**
- **A GENUINE 0 OFF 0 IS COVERED.** A batter run out backing up without facing
  is a real innings that contributes nothing to either half, and calling it
  uncovered would understate the coverage fraction on every scorecard that
  holds one.
- **THE RATE CHANGES SOURCE; NOTHING ELSE DOES.** Runs, innings, wickets and
  every average still come from wherever they came from before, so a career
  header still reads 500 runs. Only the ratio is re-derived, from the
  scorecards, where the two halves stay together. That is what lets the answer
  be "500 runs, strike rate 100, from 3 of 10 innings" rather than a smaller
  career.
- **WHERE THERE ARE NO SCORECARDS THE AGGREGATE STANDS AND SAYS SO.** A
  BetterImport season carries a runs total and a balls total and nothing that
  can separate them, so `basis: "aggregate"` is reported instead of a fraction.
  Withholding every historical club's strike rate would be a worse answer than
  naming where the figure came from. Withholding is reserved for what genuinely
  cannot be worked out.
- **`_with_rate_coverage` IS PRESENCE-AWARE**, so a query that never asked for
  coverage keeps its exact payload shape. That is what let one helper serve the
  career header, both season paths, all twelve leaderboard branches, the
  yearbook boards and the record book without any of them growing keys they do
  not use.
- **THE MINIMUM IS COUNTED ON COVERED INNINGS, NEVER ON INNINGS PLAYED.** Ten
  innings with three ball counts is a three-innings strike rate, and letting
  that clear a ten-innings bar is exactly what the bar exists to stop. The
  suite asserts both directions (clears 3, fails 4) on every board branch.
- **THE PLATFORM DEFAULT IS 0, DELIBERATELY.** Nothing has ever qualified these
  boards, so switching a number on for every club would drop players off their
  own leaderboard the day it deployed without anybody choosing it — and a
  number we invented would be quoted back at us. Migration 282 gives a club its
  own (`organisations.stats_min_rate_innings` / `.stats_min_rate_spells`, NULL
  = no preference), read through `services/stats_display.py`, with viewer pills
  above the board for a one-off look. **A viewer's explicit 0 is a real answer**
  — it switches the bar off — so the resolver tests for None, not falsiness.
- **A STRIKE RATE RECORD IS SEASON BY SEASON AND NEVER ALL TIME.** How much was
  written down changed from one era to the next, so a career figure blends
  decades of differently scored cricket into one number nobody can check. A
  season was scored one way. The record book already sets its own qualification
  floors (20 wickets for a bowling average, 50 overs for an economy) and these
  are their siblings; the screen points at StatLab, which already takes several
  seasons at once, for a range.
- **THE NOTE ONLY APPEARS WHERE THE FIGURE IS SHORT, AND ONLY WHERE THE FIGURE
  IS DRAWN.** A note on every rate in the app is noise that trains people to
  stop reading it. `RateFootnote`'s `when` is what stops a leaderboard sorted by
  runs carrying a footnote about a mark nobody can see — caught by the browser
  suite, not by reading the code. The mark is a **dagger, not an asterisk**: an
  asterisk already means "not out" on every scorecard in the world.
- **Fixed while here**: the per-spell economy boards divided by `SUM(overs)` in
  cricket notation, so 10.2 + 10.2 summed to 20.4 rather than 20 overs 4 balls.
  Every economy now converts to balls first, the conversion `player_formats`
  already documented.
- **Verified against a real Postgres** (`backend/verification/verify_rate_coverage.py`,
  105 checks through the shipped functions and route bodies: the reported case
  replayed on the career header, both season paths, all five leaderboard
  branches, the formats page, StatLab's fast and live paths, the yearbook and
  the record book; the flattened zero excluded and the genuine 0(0) kept; the
  scorecard-less season keeping its own figure; the minimum counted on covered
  innings both ways; and the SQL and Python covered tests agreeing row by row)
  **with a control run**: 42 fail against the previous commit, reporting 333.33
  on every surface. **Driven in Chromium** (`verify_rate_coverage_browser.mjs`,
  36: the new strike-rate board, the exact params on the wire for a pill and for
  the club default, the marked and unmarked rows read off the rows themselves,
  the explainer and Escape closing it, both season records and the StatLab link,
  no footnote where nothing is short, and no overflow at 390px) **with a control
  run**: 11 fail against the previous commit.
- **A CHECK THAT COUNTS MARKS ON A PAGE CANNOT FAIL PROPERLY.** The first cut of
  "the covered leader is not marked, the partial one is" counted daggers in the
  whole document, which passes with BOTH marked. It reads the two rows.
- **NOTICED, NOT FIXED — and SETTLED in v9.65.1 below**: StatLab's family
  targets (`family_career`, `family_season`) divided the season totals, and said
  so in a comment where the rate was built, on the reasoning that they already
  ignored every other match-context filter. They honour the aggregate scope now,
  and coverage is not a filter, so all three are re-derived from the members'
  own scorecards. A club's history that predates the sync also
  needs a Full Rebuild before its ball counts read as NULL rather than zero;
  until then the zero-with-runs test is what carries it, which is why that test
  exists rather than being tidied away.

### The one figure the browser still worked out itself (v9.65.1, Sep 2026)

Reported off Darren Hind's profile: the Player Profile radar read a **strike
rate of 320.19** beside an innings history where most rows record no balls
faced at all. 2,379 runs over the ~743 balls somebody had typed in.

- **282 SET THE RULE AND SEVERAL SURFACES WERE NEVER BROUGHT ACROSS.** The
  career header two inches above the radar already had the figure right; the
  radar computed its own in the browser as `SUM(runs) / SUM(balls)` over every
  innings it drew. `careerBatting.strike_rate` and its coverage pair were on
  the payload the component already received — it simply ignored them. **It was
  the last client-side rate in the frontend**, and the audit that found it is
  the one to repeat: grep the frontend for a division by summed balls, and the
  backend for a rate whose module carries no `rc.` import.
- **A RATE READS THE SERVER'S FIGURE OR IT IS A SECOND DEFINITION.** The fix is
  not to reimplement coverage in the browser — it is to stop computing rates
  there at all. Two places that work out a strike rate are two places that can
  disagree about it, which is exactly what a reader saw.
- **`rc.with_coverage` IS THE ONE SHAPE OF A COVERAGE PAIR**, moved out of
  `aggregations._with_rate_coverage` (which now delegates) so a ROUTER can use
  it too. A query emits `sr_counted`/`sr_of` or `econ_counted`/`econ_of` and the
  helper turns them into the pair. Presence-aware, so a query that never asked
  keeps its exact payload shape.
- **`batting_rate_columns(extra=…)` EXISTS FOR A SELECT WIDER THAN THE INNINGS
  THE RATE IS ABOUT.** A query keeping did-not-bat rows for their counts has to
  leave them out of the coverage, or a 0 off 0 nobody batted in reads as an
  innings that answered the question — and `covered_innings` then exceeds the
  innings it is counted against. The teammate split is that shape.
- **THE CAPTAIN PANEL'S ECONOMY WAS TWO BUGS IN ONE LINE**: `SUM(runs) /
  SUM(overs)` with no coverage AND overs summed in cricket notation, so 10.2 +
  10.2 came to 20.4 rather than 20 overs and 4 balls. It read **6.25 where the
  answer is 3.00**. StatLab's balls-per-wicket carried the same `overs * 6` on
  three targets.
- **AN OPPONENT'S CARD REACHES US THE SAME WAY OURS DOES.** `iq_opponent`'s
  live accumulator wrote `ballsFaced or 0`, the same flattening `sync.py` does,
  so a danger batter's strike rate was inflated the same way. `DOSSIER_VERSION`
  is bumped so every cached dossier rebuilds rather than waiting out the 7-day
  TTL.
- **THE FAMILY TARGETS ARE FIXED, AND THE OLD NOTE'S REASONING NO LONGER
  HOLDS.** v9.59.0 left them alone because they "ignore every other
  match-context filter", so half-fixing looked worse. They honour the aggregate
  scope now, and — the part that settles it — **coverage is not a filter**. It
  is about which innings can answer, so re-deriving the rate over the SAME
  population the counts cover is consistent rather than half-fixed.
- **A FAMILY'S RATE IS THE FAMILY'S COVERED HALVES, and the first cut of the
  check got this wrong.** It expected the family's WHOLE 700 runs over its 550
  counted balls (127.27) — the same two-population mixing on a family scale.
  The answer is 350 over 550. Found by running it, not by reading it.
- **STATLAB PUBLISHES NO COVERAGE PAIR ON ANY TARGET, so the family ones do not
  either.** The extra columns were written, then dropped: a target that reports
  a pair no sibling reports is a column contract that differs per target, and
  `_serialise` passes every column through to the CSV. Correct figures, uniform
  shape. Saying it on a StatLab report is its own change.
- **DELIBERATELY LEFT ON THE AGGREGATE, and each for the same reason — there
  are no scorecards to re-derive from**: the Scout product (`iq_scout`,
  `scout_discovery`, `scout_internal_link`, `frontend/src/scout/lib/seasonRollup.js`)
  reads CA's season totals for players at OTHER clubs, and `iq._their_key_players`
  reads a synced opponent's own aggregates. That is the documented
  `basis: "aggregate"` case. They are NOT marked as such today, which is the
  obvious follow-up and is a frontend change in three screens.
- **ALSO LEFT, and NOT because it is hard**: `iq_team._role_ratings` and
  `iq_trends._similar_players` derive an economy and a strike rate from
  `player_season_stats` as z-scored FEATURES and `pop()` them before returning —
  no figure is published, and switching their source would move the MVP rating
  and the similar-player list for every club with nobody having asked.
- **Verified against a real Postgres**
  (`backend/verification/verify_rate_coverage_everywhere.py`, 33 checks through
  the shipped route bodies and services: the captain economy and its coverage,
  two 10.2-over spells measured as 124 balls, the teammate split both sides with
  the fully-covered mate NOT marked, the deep dive's balls and balls-per-boundary
  from the covered innings, the attack board, the dossier's batter and bowler
  through the real accumulator, all three family targets, no coverage columns
  leaking into a StatLab row, and the SQL and Python agreeing row by row) **with
  a control run**: 17 of the 33 fail against the previous commit, reporting
  333.3, 300.0, 127.27 and the captain's 6.25.
- **Driven in Chromium** (`frontend/verification/verify_radar_rate_browser.mjs`,
  21: the radar reading the server's figure and not the one its own innings
  would give, the dagger, the note naming the innings, a fully covered player
  drawing neither, the aggregate basis still drawing a figure rather than a
  dash, the economy row counting SPELLS, and no overflow at 390px) **with a
  control run**: 11 of the 21 fail, the radar reading 500.00 where the server
  said 100.00 and a dash where the aggregate figure belongs.
- **The neighbouring suites were re-run rather than assumed**: rate coverage
  105, competitions 136, match coverage 66, shared fixtures 38, season fold 65,
  records timing 47, milestones 23, and the profile browser suite 49.
- **A CHECK THAT READS THE WHOLE CARD CANNOT TELL WHICH FIGURE IS MARKED.** The
  radar checks read each axis off its own row and strip the dagger before
  comparing, since the career strip above the card prints a strike rate too.
- **THE INNINGS HISTORY SR COLUMN WAS BLANK ON EVERY ROW, and it is the column
  a reader would have used to check the headline.** `batting_innings.strike_rate`
  has a writer for a hand-entered manual innings and none at all for a synced
  one — `sync.py` stamps CA's `battingStrikeRate` onto the season aggregate and
  nothing else — so the column was NULL for essentially every innings on the
  platform. Derived on read now (`rc.innings_strike_rate_sql`), never
  backfilled: a stored rate is wrong the moment somebody corrects the runs, and
  deriving it fixes every row already in the database with no migration and no
  re-sync. Same call `player_age.age_on` makes about an age.
- **AT ONE INNINGS THERE IS NO POPULATION TO MIX, so `NULLIF(balls, 0)` IS the
  coverage test.** The runs and the balls are the same innings by construction,
  and the three ways an innings cannot answer — a NULL count, a count flattened
  to zero with runs on it, and a genuine 0 off 0 — all fall out of that one
  expression as NULL. The suite asserts the SQL and the Python agree row by row
  rather than taking the equivalence on trust.
- **A STORED FIGURE IS THE FALLBACK, NOT THE ANSWER.** Where balls were
  recorded, a stored rate that contradicts the two columns printed beside it
  reads as a bug; where they were not, it is the only thing we hold, which is
  the case the manual scorecard form's own field exists for.
- **`get_batting_by_position` AVERAGED PER-INNINGS STRIKE RATES**, which weights
  a four-ball cameo the same as a hundred-ball innings — over a column nothing
  writes, so it read blank anyway and no screen draws it. Fixed rather than left
  standing: it would have been wrong the day somebody rendered it. **The control
  run is what showed the shape of it** — the old expression reads **88.0**, the
  one manual innings that happened to carry a stored figure, ignoring the three
  real ball-counted innings entirely.
- **NOT DONE: no SR column was added to Batting by Position.** The field is
  correct now and nothing renders it; adding a column to a table nobody asked
  about is a product decision, not part of fixing a wrong figure.

<!-- END original CLAUDE.md L3203-3427 -->
<!-- BEGIN original CLAUDE.md L6123-6190 -->
## Season × grade matches on a player profile, and the undercount it exposed (v9.37.3, Aug 2026)

Asked for on Analysis → Team: seasons down one axis, a column per grade the
player actually turned out in, a plain match count in each cell, columns in the
club's own reading order. No migration, no new endpoint.

- **The grid and the by-grade table above it come from ONE attribution pass.**
  `get_player_team_breakdown` now builds a per-(season, grade) cell map and
  derives `rows` from it, rather than the two being computed separately. That
  is what makes the grid's column totals equal the table's `matches` **by
  construction** — the same one-place discipline `_season_by_season_scoped`
  exists for, and the reason a screen can't end up disagreeing with the card
  sitting two inches above it.
- **Doing it per season fixed a live undercount.** Step 1 used to compare CA's
  exact per-grade aggregate against the scorecard count **across the whole
  career** (`extra = max(0, agg_total - scorecard_total)`), which is only right
  when every season is one or the other. A player with `player_season_grade_stats`
  for 2024/25 (CA: 10, held: 3) and scorecards only for 2025/26 (5) read **10**,
  not 15 — the scorecard season was swallowed by the aggregate one. Reproduced
  against a real Postgres by running the pre-change function, then the new one.
  It flows into the grade-matches milestones too (`players.py` ×2 read
  `rows[].matches`).
- **The two attribution rules are unchanged, just applied per season**: CA's
  per-grade row wins but never below the scorecards we hold; with no per-grade
  row, a season's shortfall goes to the one grade it can only have come from,
  else to `unattributed`. A season CA HAS broken down is taken at its word, so
  a shortfall against its own season total is left alone rather than guessed at
  — the deliberate `seasons_with_exact` skip the old code made, kept.
- **Seasons are folded onto their canonical row before anything is counted**
  (`load_reverse_alias_map`), or a Merge Seasons pair, or one CA season guid per
  competition, draws the one year as two lines.
- **`_org_grade_display_orders` is keyed on the FOLDED grade name**, not the raw
  CA guid `social_rounds._grade_display_orders` uses — these rows have already
  been through the merge alias and the club's rename, and two guids can land on
  one name. `MIN(display_order)`: the reorder endpoint stamps the position onto
  the canonical grade and every alias merged into it, so MIN ignores a NULL left
  on an alias nobody ordered. A grade the club has never placed reads NULL and
  the column sorts after every placed one, the same rule everywhere else.
- **The existing MATCHES BY GRADE table is deliberately still sorted by matches
  descending.** The club's order was asked for on the new grid; re-sorting a
  leaderboard-shaped summary was not, and quietly widening the change is how a
  screen someone relies on moves under them.
- **`unattributed` gets its own muted column, only when non-zero**, so the
  columns plus that column equal the TOTAL on every row and on the career line.
  The AFL grid's trade-off (season total ≠ sum of cells, documented in its own
  comment) is avoided rather than copied.
- **A historical bundle season is NOT special-cased.** `_HISTORICAL_BUNDLE_MATCH_CAP`
  hides those from `get_season_by_season`, but the by-grade table has always
  attributed their matches into grades, so excluding them here would make the
  grid disagree with the table above it — the worse of the two outcomes. A club
  with one will see a large early row.
- **Merge Grades is renamed Manage Grades** (nav label + the copy that names it;
  the URL `/admin/grades` and the in-page "Merge Grades" panel heading are
  unchanged, and the AFL silo's own screen is untouched).
- **Verified against a real Postgres** (41 checks through the shipped
  `get_player_team_breakdown`: the plain grid, the club's order with an unplaced
  grade last, a merged grade as one column under one position, a renamed grade,
  the mixed-history undercount, an unplaceable mixed-grade season, a
  single-grade gap, two merged seasons as one row, the season filter, a grade CA
  counts but we hold no scorecard for, a club that has never ordered anything,
  an empty player, and another club's order not reaching ours) and **driven in
  Chromium** (9: the column headings in club order, every rendered row and its
  dashes, the career line, the rendered rows and columns meeting at the same
  total, the grid agreeing with the table above it, no page errors, no overflow
  at 390px). The harness builds its tables from the ORM models and pulls the
  five `v_effective_*` views straight out of migrations 038 / 075 / 147 / 266.


<!-- END original CLAUDE.md L6123-6190 -->
<!-- BEGIN original CLAUDE.md L6569-6643 -->
## A washout is not a match played (migration 266, v9.32.1, Aug 2026)

Reported off Hamilton Veterans: Geoff Barker's 25/26 reads 13 matches, the club
counts 10, and three fixtures were washed out.

- **Nothing was miscounting. `player_season_stats.matches` is CA's own
  `statistics.matches`, copied verbatim** (`sync.py`'s season-stats upsert),
  and CA's answer really is 13. **CA counts a player as having played the
  moment they are on the team sheet**, ball bowled or not. Verified live rather
  than reasoned about: the club's 25/26 card is 14 fixtures, three
  `status: ABANDONED`, and a team-mate named in all of them reads 14.
- **The comment in `aggregations.py`'s opposition breakdown claiming CA already
  excludes abandoned games is wrong**, and was wrong before this. It is
  corrected in place. Do not build on it.
- **`games.status` (migration 266) exists because `result` cannot answer the
  question.** A NULL result covers a washout, a fixture still to be played, one
  in progress and one we could not classify, all four. The column takes CA's
  own word verbatim.
- **The correction lands in `v_effective_player_season_stats`, not in the
  callers** — the same one-place discipline migration 060 used for the
  cross-club leak, so career totals, the season table, the leaderboards and
  records all move together and a club with no washouts joins an empty set and
  is byte-for-byte unchanged.
- **The rule is "named and recorded nothing at all", not "abandoned".** A game
  called off at tea with a hundred on the board was played and the club counts
  it, so the subtraction only fires where the player has no batting, bowling or
  fielding row for that fixture. `NO RESULT` (statusId 5) is deliberately NOT
  in `NOT_PLAYED_STATUSES` for the same reason — that is a game that started.
- **`services/game_status.py` is the one vocabulary**, shared by the sync, the
  view, the read paths, the backfill script and (as a mirrored constant) the
  two screens. Two copies of "which statuses mean it never happened" is how
  they start disagreeing.
- **The view was NOT enough, and this is the lesson.** Correcting
  `v_effective_player_season_stats` fixes every reader that sums CA's season
  aggregate, and misses every reader that counts matches from
  `game_appearances` itself — which is what StatLab does. Reported live:
  StatLab still read 13 after the platform-wide figure was already 10.
  `appearance_counts_as_match(alias)` is the shared predicate, applied at
  **five** sites found by auditing every `game_appearances` read rather than
  assuming: StatLab's `appear` CTE (the only source of its `matches`), the
  by-grade and by-season-grade breakdowns, by-venue, and the FORMATS page.
  **When adding a screen that counts matches, ask which of the two sources it
  reads.** By-opposition needed nothing — it already drops a result-NULL game.
  The recent-games lists at `aggregations.py:511/553` are deliberately left
  alone: a fixture list should show a washout a player was picked for.
- **No Full Rebuild.** The grade match list already carries `status` per
  fixture and the discovery loop already fetches it, so a plain Sync Now fixes
  the current season through the same bulk pass `is_final` and `match_format`
  use. `python -m app.scripts.backfill_game_status <org-id-or-slug|all>` covers
  the seasons an incremental run no longer scans.
- **A club whose season rows came from "Fix Missing Totals" needs it re-run.**
  Those rows (`source = 'backfill'`) store a count computed from per-game rows
  rather than reading CA's, so the view's correction cannot reach them. The
  rollup's `appearances` CTE now excludes called-off fixtures; the script says
  when a club has such rows.
- **Scale, measured before building rather than assumed**: 316 of 4,165
  fixtures across all 102 clubs' latest season carry no result; ~88% of a
  sample are genuinely ABANDONED/CANCELLED and about half of those have a team
  sheet. So ~140 fixtures a season platform-wide, across ~45 clubs. Invisible
  at a club playing 380 fixtures, glaring at one playing 14 — which is why a
  veterans club found it and nobody else had.
- **Found while verifying: `CREATE OR REPLACE VIEW` cannot DROP a column.**
  The first cut of 266's downgrade replaced the status-carrying
  `v_effective_games` with the shorter prior definition and failed outright.
  It drops and recreates now. **Migration 169's own downgrade has the same
  latent defect** and would fail the same way; it has simply never been run.
- **Verified against a real Postgres** (24 checks through the shipped view and
  the real service functions: the reported 13 → 10 and a team-mate's 14 → 11, a
  control club-mate unchanged, CA's stored row never rewritten, a mid-play
  abandonment staying counted, a NULL status subtracting nothing, NO RESULT
  still counting, CANCELLED behaving like ABANDONED, the rollup, the scoped
  path, the season-by-season table and career games both reading 10, the
  Matches screen's list, migration 266 applied three times to a populated
  table, and the downgrade putting CA's figure back).

<!-- END original CLAUDE.md L6569-6643 -->
<!-- BEGIN original CLAUDE.md L6760-6786 -->
## StatLab: one player, and tabs that reshape the filters (v9.96.0, Sep 2026)

Asked for off the StatLab screen: a Player filter as the first thing in Build
custom query, and the table-type tabs (Player career, Player season...) to do
something, since they only swapped the target and left the filters identical.

- **`context.player_id` IS DELIBERATELY NOT A `PLAYER_CONTEXT_FILTERS` ENTRY.**
  Every entry there sets `needs_live`, which moves player_career onto the
  per-innings path and counts the career from scorecards, so a player's
  filtered row would read differently from the same row unfiltered.
  `_with_player_filter` ANDs a restriction onto each target's FINAL WHERE
  instead: the row the unfiltered table shows, alone. Match list reads "matches
  he played in" (the four-source union), Partnerships "either batter". Not
  applied to family targets, team innings or derived reports, and the UI hides
  the picker there.
- **`TARGET_GUIDE` (StatLab.jsx) is which filters mean anything per target**,
  read off what each backend query actually applies (`ic`/`pc` usage). A tab
  click runs the table, snaps the sort, and `pruneContext`/`pruneTree` DROP what
  the new target cannot use rather than hiding it, so no hidden filter keeps
  scoping results. Keep it in step when a target starts or stops honouring a
  context filter.
- **Verified**: `backend/verification/verify_statlab_player_filter.py` (17
  checks, real Postgres, the filtered row equal to the unfiltered one on both
  paths; control: 11 fail) and `frontend/verification/verify_statlab_player_browser.mjs`
  (23; control: 16 fail). `verify_rate_coverage.py` gained a `__main__` guard so
  it can be imported for its schema and seed.

<!-- END original CLAUDE.md L6760-6786 -->
<!-- BEGIN original CLAUDE.md L6787-6861 -->
## StatLab gets the platform's Grade Type / Match Type filters (v9.29.4, Aug 2026)

StatLab was the last stats surface with no `GradeScope` (migration 259). Two
consequences, and the second is the one that mattered: there was no way to ask
it for the T20s or the women's grades, AND it counted every grade whatever the
club had set, so a club that leaves juniors out saw StatLab disagree with its
own Leaderboard.

- **StatLab now applies the club default like every other screen, and that is a
  deliberate behaviour change.** `categories=None` means "the club's default"
  everywhere else, so it means that here too. A club with junior grades will see
  StatLab's unfiltered figures drop to match the Leaderboard's, including inside
  a saved report written before this. The Grade type control says what the
  default leaves out ("Club default (no Juniors)") rather than reading "All",
  and the results carry `scopeNote`'s own line, the same one Records shows.
- **The resolved scope rides in the context dict under `_scope`, and that key
  can never arrive from a browser.** `_ctx_from_request` only ever writes keys
  from its own whitelists and none of them start with an underscore, so a
  crafted URL cannot hand the query builder a scope of its choosing. Doing it
  this way meant two touch points instead of threading a new argument through
  all ~30 `_build_context_filters` call sites.
- **`_scope_fragment` exists because the two sides format differently.**
  `GradeScope.clause()` hands back a fragment with a leading ` AND ` for callers
  that paste it into a WHERE; StatLab keeps conditions in a list and joins them
  itself, so the AND comes off. Every condition inside is already bracketed, so
  what is left composes.
- **`kind` per read, exactly as the platform rule says.** `game_universe` gets
  `clause("g.grade_id")` (per-game: category off the grade, format off each
  fixture's own `match_format`, which is what stops a grade that plays both
  formats filing all its games under one). The residual CTEs and the three
  aggregate-only queries get `clause("pss.grade_id", "aggregate")`, which emits
  `AND FALSE` under a match-type filter rather than counting an imported season
  towards a T20 record it can say nothing about.
- **The three aggregate-only queries had to be found, not assumed**:
  `query_family_career`, `query_family_season` and `derived_most_minutes_in_season`
  sum `player_season_stats` directly and never touch `game_universe`, so the
  clause `_build_context_filters` adds would have missed them entirely and the
  filter would have read as working while doing nothing. Same class of gap as
  the `_pss_season_filter` one the release before. On family_career it goes in
  the JOIN condition, not the WHERE: a family whose every row is out of scope
  should still list at zero rather than disappear.
- **An active scope sets `any_match_used`,** so the aggregate-path targets
  (player_career, player_season) switch to live per-innings aggregation. A scope
  is only answerable from per-game rows, and this is the same trade
  `records.py`'s `use_game_level` makes with its own `scope_active`.
- **A match type genuinely cannot be answered by Family career / Family by
  season, and the screen says so** instead of showing an unexplained empty
  table. Those two have no per-game path at all.
- **The picker offers only what the club runs.** `GET /organisations/{id}/grade-categories`
  (public, cheap, already there) supplies `available` / `default` /
  `available_formats`; a club with no junior programme is never shown a Juniors
  tick box, which is also exactly when the filter would do nothing.
- **On the wire they are ONE comma-separated string each** (`?categories=senior,womens`),
  not a repeated param, because that is the shape every other stats endpoint
  takes and what `resolve_scope` reads. So they stay plain text context keys and
  the picker splits and joins around them — the opposite call to `grade_names`,
  which is repeated precisely because a grade name can contain a comma and these
  fixed keys cannot.
- **Verified against a real Postgres** (19 checks through the real `resolve_scope`
  and the shipped StatLab builders: the club default leaving juniors out, an
  explicit junior pick finding them, one mixed grade splitting 1 two-day / 1
  one-day / 1 unplaceable, an unlabelled game inheriting a single-format grade's
  format but NOT a mixed grade's, every-format reading as no filter, the two
  axes composing with each other and with a picked grade, residuals kept under a
  category scope and emptied under a format one, and a senior-only club emitting
  no clause and binding nothing) and **driven in Chromium** (35 checks, the 26
  from the multi-select release plus the two new pickers: the club-default
  label, only the offered types, the exact params on the wire, both chips,
  dismissing one, the left-out note, and a shared link opening with both ticked;
  no page errors, no overflow at 390px).
- **Noticed, NOT fixed**: Family career and Family by season ignore every OTHER
  context filter too (opposition, result, dismissal, a picked grade). They sum
  season aggregates and predate the live per-innings path the player targets
  use. That is a pre-existing gap, not one this release introduced.

<!-- END original CLAUDE.md L6787-6861 -->
<!-- BEGIN original CLAUDE.md L6862-6939 -->
## StatLab's list filters take several values at once (v9.29.2, Aug 2026)

Reported: StatLab could only ever be scoped to ONE grade, so "most runs across
1st and 3rd Grade" was unanswerable. A range picker was the obvious shape and is
the wrong one — the whole point is dropping a grade out of the middle of a run.

**The rule that decided the scope: a filter whose values come from a KNOWN LIST
gets the tick-box picker; everything else keeps the control it had.** So Grade,
Season, Result and Dismissal are multi-select (`grade_names`, `season_ids`,
`results`, `dismissals`); opposition, player role and the award fields stay free
text (there is no list to tick), the year and position fields stay ranges, and
Gender / Overseas stay single because ticking every option there IS "no filter".

- **`grade_names` (a list) is the new filter; `grade_name` (single) stays.** The
  UI writes `grade_names` and clears `grade_name` in the same update, so the two
  can never disagree; the single key is kept because a saved report and a shared
  link written before this shipped both carry it. If both arrive anyway they
  AND, which is what a link the user then added to should do.
- **It is NOT a new spec-dict entry.** `MATCH_CONTEXT_FILTERS` values are one
  fixed SQL string with one bound param, and this clause grows with the
  selection, so it lives in `_build_match_list_filters` beside the `season_ids` /
  `grade_ids` id filters that already worked that way. Same expression the
  single-value filter compares (`COALESCE(am.canonical_name, gr.name)`), so a
  merged grade still resolves through its canonical name.
- **`_text_list` deliberately does NOT comma-split, and the router gives text
  lists their own reader.** The id lists accept `?grade_ids=a,b` because a UUID
  can't contain a comma; a grade name can ("A Grade (Smith, Jones)" is real
  enough — a sponsor suffix does this), and splitting it would quietly turn one
  grade into two that match nothing. `_CTX_KEYS_LIST_TEXT` reads the repeated
  param only. The URL is `?c_grade_names=…&c_grade_names=…` for the same reason.
- **Residuals answer it, and their halves are ORed.** `_residual_grade_match`
  took a `suffix` so each ticked grade binds its own param; the clauses are ORed
  inside one bracket, since ANDing them asks for a row that is two grades at
  once. `grade_names` is not in `_RESIDUAL_DISQUALIFYING_MATCH_KEYS` for the
  same reason `grade_name` isn't — an imported or manual row carries its grade.
- **A selected grade that is no longer in the club's list still draws a row** in
  the picker (renamed, merged away, arriving from a saved report), so it can be
  seen and un-ticked instead of silently scoping the query from nowhere.
- **`results` and `dismissals` reuse ONE definition of their SQL, extracted.**
  `_RESULT_CASE_SQL` and `_dismissal_match_sql(param)` are now shared by the
  single-value spec entry and the multi-select builder, because two copies of a
  CASE that size drift the first time one is edited. The dismissal CASE takes
  its bind param BY NAME so each ticked value gets its own.
- **`dismissals` lands in the INNINGS block, and that is what keeps residuals
  honest.** `_residual_disqualified` treats any innings clause as unanswerable,
  so putting the clause in `ic` costs nothing extra. `results` needed its own
  entry (`_RESIDUAL_DISQUALIFYING_LIST_KEYS`) since it has no spec entry to read
  a `value_kind` from — and it **coerces before disqualifying**, or a selection
  that is entirely junk would filter nothing while still knocking residuals out.
- **Season multi-select was supported server-side all along and one query had
  never been told.** Three queries aggregate straight off `player_season_stats`
  rather than through `game_universe` (player_season's aggregate path,
  family_season, batting minutes), so they each carry their own season clause —
  and `query_family_season` only ever honoured the single `season_id`. Shipping
  the picker would have meant a multi-season pick working on four screens and
  silently doing nothing on Family by season. All three go through
  `_pss_season_filter(context, params, prefix)` now.
- **The Season chip is labelled the way the picker labels it** (`formatSeason`,
  so "2025/26"), not the season's stored `name` ("Summer 2025/26") as it was.
  A chip should read back what was ticked.
- **Verified against a real Postgres** (33 checks through the shipped builders'
  own SQL: two grades returning exactly those two, one grade matching the old
  single-value result byte for byte, a merged grade pulling in its alias' games
  and its alias-tagged residual rows, the comma-carrying name, an unknown grade
  returning nothing rather than everything, the residual halves ORing rather
  than ANDing, both results and both seasons, caught counting the keeper's catch
  as well, a junk value filtering nothing AND not disqualifying residuals, and
  the shared pss season clause honouring a multi-season pick) and **driven in
  Chromium** (26: the exact params on the wire for all four pickers, each chip's
  wording, dismissing one clearing both keys, un-ticking one of three, the
  search box, an old single-value link on each filter still opening pre-ticked
  and handing over cleanly once a second value is added, no page errors, no
  overflow at 390px).
- **Noticed, deliberately NOT fixed**: the Result filter offers "Tied" and can
  never match it. `games` carries a winning team or it doesn't, so the CASE only
  ever emits won/lost/drawn and a tie is indistinguishable from a draw. Fixing
  it is a data-model question, not a filter one.

<!-- END original CLAUDE.md L6862-6939 -->
<!-- BEGIN original CLAUDE.md L7001-7212 -->
## A grade is several things at once, and the dashboard filters on that (migration 259, v9.26.0, Aug 2026)

Reported off the club dashboard: the GENDER filter should be a **Grade Type**
filter (Men's / Juniors / Women's / Masters), T20 needs to exist, a grade should
be able to hold several classifications at once, there should be a second
**Match Type** filter (Two Day / One Day / T20), and the CAPTAIN filter should
go.

- **The Gender filter was reading a player attribute to answer a question about
  the grade.** `p.gender` is free text, every writer stores it lowercase, and
  the leaderboard SQL compared `p.gender = :gender` against the `'Male'` /
  `'Female'` the pill sent — so it returned an empty board wherever it was
  actually wired, and on the dashboard it was a **dead control** (no state, a
  no-op setter). Same for CAPTAIN there, and on Players, Games and Ladders.
  Those pills are off on all four screens now. **Gender is left in place on
  Leaderboard and Records**, where it is wired; the casing bug is theirs and was
  not chased here.
- **`grades.categories` and `grades.match_formats` (TEXT[], migration 259)**,
  and **`grades.category` stays and is kept in step with the first entry of
  `categories`** in canonical order. That is what makes this additive: the
  public grade grouping, `grade_labels.org_grade_categories`, the AFL silo's own
  single-label readers and everything else that reads one value are untouched.
  Send `category` alone to `PATCH /admin/grades/classify` and it still works.
- **The two axes resolve into ONE `GradeScope` and one exclusion list**, so
  adding a whole second filter changed no query — `resolve_scope` gained a
  `formats=` argument and every one of the ~25 `scope.clause(...)` call sites is
  as it was. A grade has to pass both tests to stay in.
- **The axes fail differently on an unclassified grade, deliberately.** Every
  grade has a category (the name suggestion bottoms out at men's senior), so
  that test always has something to judge. A grade's FORMAT is often genuinely
  unknowable, so a grade we cannot place is left OUT of an explicit format
  filter rather than swept in — asking for T20 and being shown everything the
  club has ever run is worse than being shown what we can vouch for.
- **Format is derived, not asked for.** `org_grade_format_sets` falls: what the
  club ticked → **the formats actually recorded on that grade's games
  (`games.match_format`)** → the grade name. The middle step is the one that
  matters: it is accurate for a single-format grade and needs no admin action,
  which is why most clubs will find their grades already right. `fee_format` is
  read too, but `'exclude'`/`'women'` are billing answers and map to nothing.
- **`format_from_match_type` returns None for an unrecognised string, and must
  keep doing so.** `fees.derive_fee_format` has to pick something ("everything
  else is a single day") because a match day must be billed; a filter that
  cannot tell has to say so instead.
- **An explicit pick matches ANY of a grade's categories; the club DEFAULT
  matches only the primary one.** Load-bearing, and the browser found it: with
  ANY-matching everywhere, a "Girls Under 16" grade sneaks back into a default
  that leaves junior out, on its women's half — junior seasons back inside
  senior careers, which is the exact bug migration 228 exists to prevent. An
  explicit "show me the women's grades" is an INCLUSION and should find it;
  the default is an EXCLUSION and should not. `primary_category()` is the same
  junior-first precedence `suggest_category` already used, so the default path
  is byte-for-byte what it was.
- **A picked grade beats the CATEGORY half of the scope and NOT the format half
  (`GradeScope.formats_only()`).** Reported from the Leaderboard with 4th Grade
  selected: the Match Type pills did nothing. The rule above was written as
  `if grade_id or grade_name: scope = None`, which threw the format away with
  the category — and picking a grade AND a format is the single most useful
  thing this filter does, because a grade routinely plays both in one season.
  Six sites: the three extended leaderboards, `records.py`, `games.py`,
  `get_org_results`, `_club_results` and `get_club_summary`'s grade branch.
- **The grade branches never interpolated `scope_clause` at all**, which is the
  other half of the same report. A picked grade takes its OWN query path in
  every one of those functions (`WHERE g.grade_id = :grade_id`, or
  `WHERE {_GRADE_MATCH}` for a grade picked by name), and those templates simply
  had no `{scope_clause}` in them — so even once `formats_only()` kept the scope
  alive it had nowhere to land. **When adding a filter to a leaderboard, check
  the picked-grade branch as well as the default one**; they are separate SQL and
  the default branch passing is not evidence about the other. `records.py` is
  the worst of it — `game_grade_clause`, `pairs_grade_clause`, `_bat_where`,
  `_bowl_where` and `_match_grade_filter` are five separate fragments, and the
  first two used to REPLACE the scope clause with the grade condition rather
  than append to it.
- **FORMAT IS PER FIXTURE, CATEGORY IS PER GRADE, and the two are not
  symmetrical.** The first cut filtered format at grade level and was wrong:
  Applecross 1st Grade plays 32 one-day and 26 two-day games inside ONE season,
  so a grade-level answer files most of a season under the wrong heading.
  `GradeScope.format_clause()` is a condition on each game's own
  `match_format`; `clause()` gained a `kind` argument so the ~22 per-game call
  sites needed no edit at all (`kind='game'` is the default) and only the five
  that are not per-game did:
  - **`kind='aggregate'`** (3 sites, `pss.grade_id`) emits `AND FALSE` under a
    format filter. A `player_season_stats` residual has no game and therefore no
    format — counting it towards "his T20 record" would be inventing a figure
    rather than filtering one. A CATEGORY-only scope still keeps residuals, per
    the `_RESIDUAL_SOURCES` rule below.
  - **`kind='grade'`** is an EXISTS over that grade's games, for a genuine grade
    LISTING with no game in the query. **The two `gr.id` sites are NOT that** —
    `get_batting_by_grade`/`get_bowling_by_grade` join games and express only the
    CATEGORY exclusion against `gr.id`, so they pass `game_alias="g"` and read
    format per fixture. Classifying them as `'grade'` was the first cut and the
    verification caught it: a two-day filter returned every innings in a grade
    that *sometimes* plays two-day, i.e. the exact bug this design exists to
    prevent. If a query joins `v_effective_games`, its format is per fixture,
    whatever column the category half happens to use.
  - **`scope.active` now includes `format_active`**, so a format filter switches
    every reader to the per-game path even when no grade is excluded. That is
    what makes it work at all: the aggregates cannot answer it.
- **A game with no recorded `match_format` falls back to its GRADE's format,
  but only when the grade plays exactly one.** A mixed grade says nothing useful
  about one unlabelled fixture, and guessing would put one-day runs in the
  two-day column. So the Grades screen's Match Type ticks are a FALLBACK for
  pre-`match_format` history, not the filter itself — the copy says so.
- **`format_sql_case()` is the SQL mirror of `format_from_match_type`**, and the
  verification asserts they agree on a table of 18 real strings ("Two Day+",
  "TWENTY20", "40-over", "BYE", "2-day", …). Change one and change the other, or
  the dashboard's filter and the profile's split file the same game differently.
- **Confirmed against live CA data for the reported grade.**
  `/scores/grades/94159f73-…/matches` (Applecross 1st Grade 25/26) returns
  **39 One Day and 32 Two Day in the ONE grade**, and the fixture the club
  linked (`/scores/matches/4dbd37f7-…`) reads `matchType: 'Two Day'`,
  `matchTypeId: 1`. That is the field PlayHQ shows as **Match Info → Format**,
  it is on the match record AND on every row of the grade match list, and it is
  what `games.match_format` stores.
- **A bare curl of that endpoint returns PascalCase, and it will send you
  chasing a bug that isn't there.** `grassroots_scores_client._get` always
  sends `jsconfig=eccn:true` (a ServiceStack formatting flag), which is what
  camelCases the payload — WITH it the envelope is `{"matches": [...]}` and rows
  carry `matchType`; WITHOUT it they are `{"Matches": [...]}` and `MatchType`,
  so `data.get("matches")` and `m.get("matchType")` both read empty. Reproduce
  through the client, or pass `jsconfig=eccn:true` by hand.
- **Fixed while here, and it was a real one**: `_JUNIOR`/`_MASTERS` ended their
  age patterns `\d+\b`, and a word boundary cannot match before a letter — so
  **"Under 14s", "U14s", "Year 9s" and "Over 40s" all classified as SENIOR**.
  The singular spellings always worked, which is why nobody noticed, and the
  plural is how clubs actually write them. Junior seasons have been sitting
  inside senior career averages for every club that spells it that way. Now
  `\d+s?`.
- **The filter is on every stats surface, from one control.** Leaderboard,
  Records, Players, Games and the player profile all draw the same two pill rows
  (`components/GradeFilterPills.jsx`, shared with `SeasonSelector`) and send the
  same two params. The additive "Include" row is gone from all of them — it and
  Grade Type answer the same question, and `SeasonSelector` refuses to draw both.
- **The profile threads the scope into every Analysis panel, not just the
  header.** `_resolve_player_scope` gained `formats`, so dismissals, by-grade,
  by-position, by-venue, by-opposition, partnerships, bowling breakdowns and the
  season-by-season table all move together — a header that says T20 above a
  by-venue panel counting two-day games is worse than no filter.
- **`resolve_scope_for_player` never widens a FORMAT.** The junior auto-widen
  exists so a junior-only player doesn't open on zeroes; a player with no T20
  matches asking for T20 SHOULD see an empty page, because that is the answer.
  Gated on `scope.category_active`, not `scope.active`.
- **`api.js` has one `scopeQuery()` helper** for the ten player sub-endpoints,
  which previously each hand-built `?categories=`. Ten copies of a URL builder
  is how one of them ends up not sending the new param.
- **`GET /players/{id}/formats` (`services/player_formats.py`) is the
  per-format profile page** — two-day vs one-day vs T20 batting, bowling and
  fielding, rendered as a FORMATS sub-tab under the profile's Analysis tab
  (self-fetching and lazy, so a visitor reading the batting tab never pays for
  the query). Reads per-innings rows only, groups on the same
  `format_sql_case`, recomputes every average from its own column's counts
  (never an average of averages), and converts cricket-notation overs to balls
  before any economy. **A match we cannot place gets its own `not_recorded`
  bucket and a coverage line** rather than being folded into one of the three —
  a club whose history predates the `match_format` writer sees most of its games
  there until `backfill_match_format` has run, and the page says so.
  Deliberately takes no `categories` scope: slicing a career two ways at once
  buys nothing.
- **`get_club_summary` switches source under a scope**, the same trade the
  leaderboards and career totals already make: CA's season aggregates carry no
  grade (`v_effective_player_season_stats`'s `api` branch hardcodes NULL), so a
  filtered figure is only answerable from the per-innings scorecards.
- **The additive "Include" row and the pick-one "Grade Type" row are never
  shown together** (`showCategoryFilter && !showGradeTypeFilter`). They answer
  the same question two ways, and the dashboard briefly drew both. "All" on the
  Grade Type row means the club's own default, and the note under the bar says
  what that leaves out rather than dropping a club's juniors quietly.
- **Auto-suggestion is untouched and now covers both axes.** An unclassified
  grade still resolves on the fly, `POST /grades/apply-suggestions` still fills
  the blanks (category from the name, format from the grade's own games, and it
  refuses to guess a format it cannot tell), and the sync still persists a guess
  for a brand-new grade. **Every site that writes `category=suggest_category(...)`
  must ALSO write `categories=`** — sync ×2 and manual_entries ×2 — or a synced
  "Girls Under 16" lands as junior alone and loses its women's half, which is
  NARROWER than leaving both blank. Asserted structurally so a new write site
  can't skip it. `match_formats` is deliberately left NULL on creation: a new
  grade has no games yet, and leaving it unset keeps the derive-from-games step
  live so it self-corrects as they arrive.
- **`grades-with-stats` computes classification in its OWN query.** Unnesting
  the two array columns into the existing aggregate multiplies every batting row
  by the number of tags and silently inflates the RUNS column — written that way
  first, caught before it shipped, and asserted against.
- **Verified against a real Postgres** (191 checks: migration 259 applied three
  times to a populated pre-259 table and matching the lifespan mirror, the
  plural age-group spellings, both org resolvers' three-step fallbacks, every
  branch of the two axes composing, a senior-only club coming out inactive and
  emitting no clause, the scoped summary, and the route bodies incl. the
  runs-inflation guard, the `category` column staying in step, an empty list
  clearing back to the suggestion and apply-suggestions refusing to guess a
  format, plus the every-write-site-pairs-both-columns guard; and the
  per-fixture suite: the reported mixed grade splitting 180/60 rather than
  double-counting, an unlabelled game in a mixed grade landing in NO column, the
  Python/SQL format mappings agreeing on 18 real strings, an import residual
  contributing nothing to a format column while still counting under a category
  filter, every figure on the new profile page, and the picked-grade suite: a
  grade plus Two Day, a grade plus One Day, the two splitting back to the
  grade's own total, and the same across club records, the club summary and its
  game count, the games list and the results list — with a control asserting an
  explicitly picked junior grade still beats the CATEGORY filter) and
  **driven in Chromium** (50: the pills that render and the ones
  that no longer do, the exact params on the wire for all four dashboard
  fetches, the two filters composing, clearing one without the other, the
  Grades screen's chips and its PATCH, plus the profile's FORMATS tab — lazy
  fetch, all three columns, the strongest-format callout picking the LOWEST
  bowling average, the coverage line, and the same two rows on Leaderboard,
  Records, Players, Games and the profile with the exact params on the wire —
  no page errors, no overflow at 390px on any of them).
- **The harness builds its tables from the ORM models, not by hand, and that is
  load-bearing.** A hand-written test schema spelled `bowling_spells.runs` as
  `runs_conceded`, the new format-split service made the same mistake, and 51
  checks passed against the shared error. The real column is `runs` (runs
  conceded).

<!-- END original CLAUDE.md L7001-7212 -->
<!-- BEGIN original CLAUDE.md L8165-8225 -->
## AN IMPORT RESIDUAL IS CLASSIFIED BY ITS LABEL, NOT KEPT BLIND (v9.89.2, Sep 2026)

Reported off The Basin: Nathan Freeling, a senior player whose only record for
2006/07-2008/09 is a BetterImport residual under senior grade labels ("Division
3/4/5"), read **18 matches / 376 runs under the JUNIORS filter — and the same
under Women's and Masters**, on a player with no junior grades at all.

- **THE CATEGORY FILTER IS EXCLUSION-BASED AND AN IMPORT RESIDUAL HAS NO
  grade_id, SO IT SURVIVED EVERY PICK.** `GradeScope.clause`'s category branch is
  `column IS NULL OR NOT (column = ANY(excluded_ids))` — correct for the DEFAULT
  ("no juniors": a row we can't classify is probably senior, keep it) and wrong
  for an EXPLICIT pick. An import residual carries `grade_id = NULL`, so
  `grade_id IS NULL` is TRUE and it was kept under Juniors, Women's and Masters
  alike. Nathan's three seasons exist ONLY as residuals (CA's per-grade data
  starts 2009/10), so they were swept into every category. **This hit every
  BetterImport club with pre-CA seasons**, not just him.
- **THE RESIDUAL CARRIES A CLASSIFIABLE grade_label NOW, so it is no longer
  genuinely unclassifiable.** Migration 252 put `grade_label` on the import
  branch of `v_effective_player_season_stats`, and the team-labelled reconcile
  (v9.89.1) writes a real per-grade label. So the row IS classifiable — the
  filter was just looking at the NULL grade_id instead of the label.
- **`resolve_scope` BUILDS `excluded_labels` THE SAME WAY IT BUILDS
  `excluded_ids`.** One extra `SELECT DISTINCT grade_label FROM
  import_effective_deltas`, only when a category filter is active, each label
  classified with `categories_for_name` (its stored categories, else
  `suggest_categories`) and `judged = cats if explicit else {primary}` — the
  identical rule the grade walk applies. No per-row cost; empty for a club with
  no imports, so those queries are byte-for-byte what they were.
- **`clause(..., label_column=...)` IS A CASE, NOT A BLANKET KEEP.** grade_id
  present -> judged by grade_id (unchanged, a season adjustment still filters by
  its real grade); grade_label present -> judged by the label
  (`NOT (label = ANY(excluded_labels))`, cast to `text[]` so an empty list is
  safe); grade_label NULL -> KEPT, because a career-level lump with neither is
  genuinely unclassifiable, the one case the old reasoning still holds for.
- **THE FIVE RESIDUAL FILTER SITES ALL READ `pss` (the view with grade_label),
  so all move together**: `_career_residuals` (the profile cards + MATCHES
  stat), `_residual_totals_cte` (leaderboards), `_season_by_season_scoped` (the
  season table) and StatLab's family + career/season residuals. The by-grade
  grid is NOT one of them — it matches an import residual to a real grade row by
  NAME (`_IMPORT_GRADE_MATCH`) and filters on that grade's `gr.id`, so it already
  classified correctly.
- **THE DEFAULT IS UNTOUCHED, WHICH IS THE HALF THAT COULD HAVE BROKEN.** Under a
  club default that excludes junior, a senior label ("Division 3") is NOT in
  `excluded_labels` (its category is what's wanted), so the senior residual is
  still KEPT — a club's pre-CA senior seasons still show on the ordinary page.
  Only an explicit non-matching pick drops them.
- **No re-import, no migration** — it's a read-path scope change, so every
  affected club corrects on the next page load.
- **Verified against a real Postgres**
  (`backend/verification/verify_junior_residual_scope.py`, 24 checks through the
  shipped `resolve_scope` / `_career_residuals` / `_season_by_season_scoped` /
  `_residual_totals_cte` over the real view: the reported senior residual reading
  0 under Juniors/Women's/Masters and its full 18/376 under Men's and the
  junior-excluding club default, a genuine junior residual showing under Juniors
  only, a label-less career lump kept under every category, a real-grade_id
  residual still excluded by its id, the season table and leaderboard agreeing,
  and another club's identical residual untouched) **with a control run**: 10 of
  the 24 fail against the previous commit, reporting the customer's own **18/376**
  under Juniors and the same under Women's and Masters. The control reports rather
  than crashing — `excluded_labels` is read through `getattr`.

<!-- END original CLAUDE.md L8165-8225 -->
<!-- BEGIN original CLAUDE.md L8226-8315 -->
## Junior stats split off career stats (migration 228, v9.18.0, Aug 2026)

An Under-14 season was landing inside a senior career average. `grades.category`
(migration 123, Senior/Junior/Women's/Masters/Mixed) had existed since v8.x and
**nothing in the stats layer had ever read it** — it drove grouping and public
visibility only.

- **`services/grade_scope.py` is the one place a category selection becomes SQL**,
  and **it works by EXCLUSION, which is load-bearing**. The obvious shape is an
  include-list of senior grade ids; it is wrong twice. A manual game may have no
  `grade_id` at all (Grade is optional on Upload Scorecard) and a career-scope
  import residual has none either — an include-list drops both, an exclude-list
  keeps them, because **a row we cannot categorise is not a row we know to be
  junior**. And an empty exclusion set emits **no clause at all**, so a club with
  no junior grades runs byte-for-byte the queries it ran before. That is what
  makes a default that excludes junior safe to ship platform-wide. Every caller
  gates on `scope.active`, never on `scope is None`.
- **`clause()` is `col IS NULL OR NOT (col = ANY(...))`, not a bare `NOT`** —
  with a NULL `grade_id` the ANY comparison is NULL and `NOT NULL` is NULL, so a
  grade-less manual game would be silently dropped by a filter that has no
  opinion about it.
- **Categories resolve per grade NAME, in Python, never in the WHERE clause.** A
  category may be an unconfirmed `suggest_category` guess rather than a stored
  column (the 25/26 "Under 14s" row typically has `category` NULL), so it cannot
  go into SQL. Same approach the public lineups endpoint already takes.
- **CA's season aggregates carry no grade — `v_effective_player_season_stats`'s
  `api` branch hardcodes `grade_id NULL`.** So a scoped career total is only
  answerable from per-innings scorecards, and an active scope switches source.
  Same trade the leaderboards already make for a grade/finals/captain filter
  (`use_game_level` in records.py now includes `scope_active` for this reason).
- **The three aggregate-only residual branches must be added back, or a
  BetterImport club loses its history the moment the default filter applies.**
  `_RESIDUAL_SOURCES = (manual_aggregate, manual_career, import)` — the branches
  with no per-innings rows behind them. `api` and `manual_game` are excluded from
  that list because the per-game views already cover the same games; counting
  either alongside them doubles every figure. `_career_residuals` does this for
  one player, `_residual_totals_cte` for the leaderboards (the same shape as the
  existing `import_totals` CTE beside it). **Every blended average is recomputed
  from summed counts**, never averaged from two averages.
- **An explicitly picked grade beats the category default** (`if grade_id or
  grade_name: scope = None`). Someone choosing "Under 14s" from a dropdown means
  it; returning an empty board would read as broken.
- **Two things a scoped view genuinely cannot answer, and says so rather than
  guessing**: `fielding_stats` holds one run-out count and never splits assisted
  from unassisted (only CA's season aggregate does) → returned as **NULL, not 0**,
  because 0 reads as "never assisted a run-out"; and best bowling *figures* come
  from the per-spell rows only, since a residual branch knows the wicket count but
  its figures string belongs to a spell we hold no scorecard for.
- **`get_season_by_season` needed its own per-game variant** (`_season_by_season_scoped`),
  or the table would sum to a different number than the scoped header above it.
  It drops the "Prior Seasons & Adjustments" row — that lump is the NULL-season
  residual and belongs to no season, though it is still counted in the header.
- **`organisations.stats_grade_categories`** (migration 228, JSONB list, NULL =
  platform default) is the club's own default. An empty or all-junk selection
  **stores NULL rather than saving**, or a club would be looking at empty stats
  with no obvious way back. Edited from Club Settings → "Stats by grade"; Senior
  is shown but disabled, since it is the baseline the rest are added to.
- **Bug the verification caught**: the leaderboards' finals and captain branches
  built `scope_clause` but nothing bound its parameter, so those two combinations
  failed at execute time. Bound once right after each `params` dict is created.
  A clause built from a helper and interpolated into several branches needs its
  bind at the point every branch shares, not beside the interpolation.
- **Verified against a real Postgres** — 47 service-level + 18 route-level checks
  against the real 5-branch view stack (pulled straight out of migrations 038 /
  070 / 075 / 092 / 147 / 169 rather than retyped): the unconfirmed-junior guess,
  a senior-only club coming out inactive and byte-identical, import history
  surviving the filter, the season table reconciling with the header, an
  explicitly picked junior grade still returning its runs, finals composing with
  the filter, and migration 228 applied twice to a populated table.
- **A junior-only player must not open on a page of zeroes** (migration 229,
  `organisations.stats_auto_show_played_grades`, default TRUE).
  `resolve_scope_for_player` widens the scope to the categories a player has
  actually turned out in **when the default would leave them with nothing at
  all**, and returns `auto_shown` so the profile can say why its figures differ
  from the Leaderboard's. Three rules: it only ever applies to the DEFAULT (an
  explicit `categories=` is honoured even when it comes back empty, or the
  toggle would appear not to work); it is **profile-only**, never a club-wide
  board; and a career-level residual carries no grade, so it counts towards
  neither side of "has this player played in a counted category".
- **Bug found in the wild**: `get_settings` had no `db` dependency, so the two
  grade-category fields added to its response raised at request time and the
  Settings page sat on "Loading…" forever (`AdminSettings.jsx` swallows the
  error with `.catch(() => {})`). The route suite had exercised every OTHER new
  endpoint but never `get_settings` itself. **A handler missing a `Depends`
  compiles, imports and passes `py_compile` — only actually awaiting it fails.**
  It is called for real in the suite now.
- **Deliberately not touched**: BetterIQ (its own `iq_filters` grade vocabulary
  and a client-side "Seniors only" preset already), StatLab, Yearbooks, and the
  AFL silo (`services/afl/grade_labels.py` has its own category set —
  senior/colts/womens/masters/integrated — and would need its own pass).
<!-- END original CLAUDE.md L8226-8315 -->
<!-- BEGIN original CLAUDE.md L12666-12695 -->
## Awards — default templates (v8.28.0, Jun 2026)

Award catalogue lives in two tables (created in `main.py` lifespan, not Alembic):
`org_award_definitions` (the per-club catalogue that drives the dropdowns; clubs
rename via `display_name`, hide via `active`) and `player_achievements` (the
records). Templates are built in `backend/app/routers/award_definitions.py`:

- **`STARTER_TEMPLATE`** (`_build_starter_template`) — the **default for new
  clubs**, ~55 rows, club-agnostic: whole-club Season awards, a 1st/2nd/3rd XI
  block, generic `Premiership › Team`, the universal Milestone ladders, a
  `Committee` role list, Hall of Fame + Life Membership. No WASTCA/WABCC/PSWL,
  no OD/ICL/Colts ladder.
- **`GLOBAL_TEMPLATE`** (`_build_global_template`) — the old ~450-row
  comprehensive WA list. Kept as the opt-in **'comprehensive'** preset only.
- **`APPLECROSS_TEMPLATE`** — ACC's exact trophy names, matching their existing
  `player_achievements` values. Seeded for slug `applecross` on startup; not in
  the picker.
- `/award-definitions/seed?template=` reads the `TEMPLATES` map
  (`starter`|`comprehensive`|`global`(alias)|`applecross`); unknown → starter.
  Frontend auto-seeds **`starter`** on first visit to the definitions page when a
  club has zero defs, and the "Reset to Template" control offers Starter vs
  Comprehensive.

Seeding only fills an **empty** org (`seed_org_definitions` is a no-op if any def
exists), so Applecross and any already-seeded club are never touched. The
hardcoded `ACHIEVEMENT_TREE` in `frontend/src/lib/achievementOptions.js` (+ its
Python mirror in `routers/achievements.py`, used by the CSV import template) is
still the ACC-flavoured deep fallback shown only when an org has no defs at all —
a leaner import template is a possible follow-up, not done here.

<!-- END original CLAUDE.md L12666-12695 -->
<!-- BEGIN original CLAUDE.md L15772-16384 -->
## Stats by competition, and the association that runs a grade (migration 283, v9.60.0, Sep 2026)

Asked for off two PlayHQ screenshots: Applecross plays Summer 2025/26 across
THREE associations at once, and Hamilton Veterans field one side in several
competitions of the SAME association in one season. Neither could be
separated — the stats layer scoped to a season, a grade, a grade CATEGORY and
a match FORMAT, and to nothing about who ran the competition.

- **THE COMPETITION IS NOT IN THE GRASSROOTS FEED, AND ESTABLISHING THAT IS
  WHAT DECIDED THE WHOLE DESIGN.** Checked live before a line was written, not
  inferred: it is absent from `/fixturesladders/organisations/{org}/seasons`,
  from `/teams`, from `/fixturesladders/grades/{id}`, from
  `/scores/grades/{id}/matches` and from the full `/scores/matches/{id}`
  record; six plausible competition endpoints on the proxy all answer 403
  ("The API key you provided does not have access"), and PlayHQ's own
  `api.playhq.com/graphql`, where "Border Cup" lives, is CloudFront-403 from
  this environment — the thing this file already says never to hang a
  club-facing button on. **A CA season GUID is also GLOBAL, not per
  competition**: `Summer 2024/25` is `fc1465b6…` for Hamilton AND for Veterans
  Cricket Victoria, so the season list cannot carry it either.
- **THE ASSOCIATION IS EXACT, FREE, AND WAS ALREADY ON THE WIRE.**
  `grade.owningOrganisation` rides on the teams payload `sync` ALREADY fetches
  to seed its grades, and it was reading only `id` and `name` from it.
  Verified back to **Summer 1975/76**, so a club's whole history is reachable
  for ONE call per season. Applecross's 2025/26 resolves to WASTCA, the Perth
  Scorchers Women's League and the WA Integrated Cricket League with no
  guessing at all.
- **SO A COMPETITION IS THE CLUB'S OWN NAMED GROUP OF GRADES, SEEDED ONE PER
  ASSOCIATION.** The seed alone answers Applecross. It cannot answer Hamilton —
  Veterans Cricket Victoria runs the Border Cup, an Over 60s competition and
  the Echuca divisions, so the association is one bucket for three — which is
  exactly why a club-owned split has to exist and why association-only was
  rejected. `is_seeded` is cleared the moment a person edits a competition,
  which is what stops the next sync putting our naming back over theirs.
- **A GRADE BELONGS TO AT MOST ONE COMPETITION, and that is what makes this
  expressible at all.** A team plays several (Hamilton's Over 60 Men are in
  two in one season; Applecross's 7th XI plays One Day Grade 2 AND Grade 3),
  but each is a DIFFERENT grade row — so grouping by grade separates them with
  no per-game decision to make.
- **THE FILTER IS AN INCLUSION, WHERE THE CATEGORY AXIS IS AN EXCLUSION, and
  the asymmetry is deliberate.** A category filter has a club-wide DEFAULT, so
  it must be "leave these out" or a club with nothing to exclude would still
  get a clause. A competition filter is only ever asked for, so "show me only
  these" is what it means — which also settles the two cases an exclusion
  could not: a grade in NO competition drops out, and a career residual with
  no grade drops out, the same call the format axis makes. Counting an import
  residual towards a competition would invent a figure rather than filter one.
- **It rides on `GradeScope`, so adding it changed NO query** — all ~35 call
  sites already route through `clause()`/`bind()`, exactly as the format axis
  did in v9.26.0. It survives `formats_only()` for the same reason format
  does: it is never a default, so it can only be there because somebody asked.
- **EXPRESSED AS A SUBQUERY ON `grades.competition_id`, not a resolved list of
  grade ids.** An established club has hundreds of grade rows against a handful
  of competitions, so this binds 1-5 uuids and reads `ix_grades_competition`.
  **Measured at platform scale** (848 grade rows, 25,440 games, 76,320
  innings): a competition-filtered leaderboard is **53ms against the existing
  match-type filter's 292ms** on the same data — the subquery narrows the games
  by index before the per-innings unions are scanned, where the format CASE has
  to be evaluated per row.
- **IT FAILS CLOSED.** An id that is junk, not a uuid, or another club's is
  dropped in `resolve_scope` before it reaches SQL — and an all-junk selection
  is then an ACTIVE filter matching NOTHING, never an inactive one matching
  everything. Failing open on an id a browser got wrong would hand a club
  figures it never asked for, which is the worse direction (the same lesson
  v9.58.2's case-folding fix records).
- **THE COMPETITION HALF REACHES A GRADE-LESS MANUAL GAME AND THE OTHER TWO
  DELIBERATELY DO NOT.** `_fetch_manual_games_as_list` takes the scope now: a
  manual game with no grade is rightly KEPT by a category or format filter ("a
  row we cannot classify is not a row we know to be junior") and must DROP
  under a competition one, or a club filtering to the Border Cup finds an
  uploaded scorecard from another competition in the list. Resolving the scope
  had to move ABOVE the manual fetch in `list_games` for that.
- **A FILTER AND A BREAKDOWN ARE BOTH WANTED, AND THEY ARE DIFFERENT
  QUESTIONS.** `services/competition_stats.py` enumerates: the club's record
  per competition, every grade under its own competition (the TEAM half), and
  a player's batting/bowling/fielding/appearances per competition. Every
  average is recomputed from that competition's own counts, never an average
  of averages, and overs are converted to balls before anything is divided.
- **`unattributed` is on every player payload, and the screen says it out
  loud.** A competition figure comes from the scorecards, so a BetterImport
  career carries rows with no grade that belong to no competition — reported,
  never folded into one, and the panel explains why the rows do not add up to
  the career total.
- **The un-grouped bucket is SHOWN, never dropped** ("Other grades"), the same
  rule the `unattributed` column on the by-grade grid follows.
- **`services/competition_ddl.py` is the ONE copy alembic and the lifespan
  mirror both run**, per the `vote_medal_ddl` rule. **Numbered 283, not
  282**: the rate-qualification work landed on `main` as 282 while this was
  in flight, and two migrations sharing a revision id break Alembic
  outright — check `origin/main` before numbering one.
  `grades.competition_id` is **ON DELETE SET NULL**: deleting a competition
  un-groups its grades and never deletes a grade or a game, and the confirm
  says so rather than warning about a loss that cannot happen.
- **The filter row is NOT drawn for a club with fewer than two competitions** —
  a control that can only ever answer "everything" is worse than none, the same
  call `ageFilterOptions` and the Fees/Training notes make. Most of the
  platform therefore never sees it.
- **`python -m app.scripts.backfill_grade_associations <org|all> [--apply]`**
  fills in the history an incremental sync no longer scans — ONE call per
  season, not per grade. Dry-run by default. **Run against the live CA feed for
  both reported clubs**: Applecross 19 grades across its three associations,
  Hamilton 6 across its one, and an idempotent re-run writes nothing.
- **Verified against a real Postgres**
  (`backend/verification/verify_stats_by_competition.py`, 89 checks through the
  shipped services and route bodies: migration 282 applied three times to a
  populated pre-283 schema, the FK's referential action read out of
  `pg_constraint`, the association written by the shipped `_resolve_org_grade`
  on a new AND an existing grade and never erased by a blank, the seeding's
  skip-don't-replace at both levels, the reported Hamilton split, every figure
  of the club and player breakdowns, the filter on the leaderboard / games list
  / player profile, two competitions at once, an import residual counted
  unfiltered and in no competition, all four fail-closed cases, cross-club
  refusal from both sides, and every admin route body) **with a control run**
  reporting the feature absent, and **driven in Chromium**
  (`frontend/verification/verify_competitions_browser.mjs`, 41: the row on all
  five screens with the exact params on the wire, a single-competition club
  offered no row at all, the profile's lazy COMPETITIONS panel and its
  unattributed note, the Manage Grades panel's assign/rename/create/delete
  payloads, a dismissed delete sending nothing, no page errors, no overflow at
  390px) **with a control run**: 19 of the 41 fail against the previous commit.
- **A HARNESS TABLE THAT MERELY LOOKS RIGHT IS WORSE THAN NONE.** The suite's
  first `audit_logs` used `organisation_id` where the lifespan uses `org_id`;
  `audit_log` swallows its own failure, so the caller's transaction was left
  ABORTED and the competition it had just created silently vanished — three
  unrelated checks failed with no hint why. Copy the lifespan's DDL column for
  column.
- **Also caught by running it**: `games` has no `organisation_id` of its own
  (the effective view derives it), `manual_batting_innings` keys on
  `manual_game_id`, and a manual game cannot have a `game_appearances` row.
- **Two checks were measuring the harness rather than the code and had to be
  fixed**: the control club was used as the OPPOSITION on every fixture, which
  by the app's own `home_org_id`/`away_org_id` rule made all 15 genuinely its
  own; and a `document.querySelectorAll('div')` row locator matched an ancestor
  and drove the first `<select>` on the screen instead of the intended grade's.
- **NOTICED, NOT FIXED**: `get_player_team_breakdown` (the season x grade grid)
  is not grouped by competition — it is its own attribution pass with the
  `max(held, claimed)` reconciliation against CA's per-grade rows, and threading
  a third dimension through it is a bigger change than this. The grid's grades
  are already separated per competition by the FILTER, and the new
  Analysis -> Competitions panel answers the enumeration.
- **Not built**: nothing reads PlayHQ's own competition name, and nothing
  should until that API is reachable without a WAF in the way. The AFL silo is
  untouched — `services/afl/grade_labels.py` has its own vocabulary and would
  need its own pass.

### The club groups its own older seasons, and reads them back (v9.61.0)

Asked for straight after the filter shipped: a club admin should be able to run
`backfill_grade_associations` themselves when the app notices a competition has
been renamed or added, watch it happen, and come back later if they would
rather. Plus the club-level breakdown, which existed as an endpoint nothing
called.

- **THE GAP IS REAL AND NOTHING SAID SO.** A competition can only hold a grade
  Cricket Australia has told us the association for, and an incremental sync
  only scans the seasons that could still have been in play — so an established
  club's older seasons sit outside every competition it has just finished
  naming, showing under "Other grades" with no explanation. Nothing was wrong
  with those matches; they simply could not be found.
- **`services/competition_grouping.run_grouping` IS THE ONE IMPLEMENTATION, and
  the script now calls it rather than owning it.** Two copies of "fill in the
  associations and re-seed" is how the button and the command line start
  disagreeing about what grouping means. The script keeps its own reasons to
  exist: it takes `all`, it has a dry run, and it needs nobody logged in.
- **IT REUSES `sync_runs` UNDER A NEW KIND, `competition_grouping`, WHICH IS
  DELIBERATELY NOT ONE OF THE TWO THE PLATFORM RESUMES.** `_FULL_SYNC_KINDS`
  (`org_full`, `org_hard_refresh`) is an allowlist the Setup Wizard, All Clubs
  and `wizard_analytics` all read as "this club's history has been pulled", so
  a new kind can never be mistaken for it; and `main.py`'s restart self-heal
  only resumes those two, so a run cut off by a deploy is finalised as errored
  and started again rather than resumed behind an admin's back. That is right
  here precisely because the job is cheap and idempotent. **No migration** —
  progress rides in the run's own `stats` JSONB, which `update_sync_run`
  merges rather than replaces.
- **SAFE TO RUN TWICE, AND THAT IS WHAT LETS THE BUTTON CARRY NO WARNING.** Only
  a grade with NO association is written, an association CA omits never erases
  one we hold, and the seeder is skip-don't-replace — so a competition the club
  has renamed or split keeps its own naming and a second run over a finished
  club writes nothing at all.
- **ONE RUN PER CLUB.** Two would fetch the same seasons twice and race each
  other's writes for nothing, so `POST /admin/competitions/grouping` hands back
  the IN-FLIGHT run rather than starting a second — which is also what lets a
  screen reloading mid-job rejoin the same bar instead of launching another.
- **ONE SEASON'S UPSTREAM HICCUP IS NOT THE JOB.** That season is counted as
  failed and the rest of the club is still grouped, which beats an
  all-or-nothing pass a flaky upstream can stop halfway. The result says how
  many could not be read, so running it again later is an obvious next step
  rather than a mystery.
- **`needs_grouping` IS THE ONLY FIELD A SCREEN READS, and it is seasons the
  job can ACT on, never grades left un-grouped.** An admin may have deliberately
  left a grade out; a button that would write nothing is worse than no button.
  `grades_ungrouped` is reported beside it for context and is never the trigger.
- **DISMISSED, NEVER GONE.** "Not now" is a per-user, per-club localStorage flag
  read in the state initialiser (never an effect, or the prompt renders for one
  frame before snapping shut), and what it leaves behind is one quiet line
  still offering the job. `useDismissed` is a local four-line twin of the
  Clubhouse kit's `usePref` rather than an import, per the nets rule — that
  module is a different bundle and a remembered dismissal should not pull it
  into this page's first paint.
- **CLUB ADMIN AND SUPER ADMIN ARE ONE PATH, not two.** The endpoints carry
  `MANAGE_MERGES` — the capability Manage Grades already runs on, since
  grouping a grade is the same kind of act as merging one — and a super admin
  implies every capability, so acting as a club gives them the same button on
  the same screen with no super-admin-only surface to keep in step. The command
  line stays the operator's way in for the platform-wide sweep (`all`) and for
  a club nobody is logged in to. There is deliberately NO Better HQ screen for
  it: the club that has just named its competitions is the one who knows
  whether the older seasons matter, and a sweep run for them from outside would
  arrive with no explanation attached.
- **`--no-group` WAS A SILENT NO-OP** in the first cut of the refactor (a
  ternary whose branches were identical), so the flag is a real `group=False`
  parameter on `run_grouping` now: fill the associations in and stop, for an
  operator who does not want to touch a club's own naming. The button never
  passes it.
- **THE CLUB PAGE OPENS ON THE WHOLE HISTORY, not the newest season.** The
  question it answers is which competitions the club plays in, and a club that
  has moved between them has most of that answer outside the current year. It
  draws a season picker and NO grade picker — the page IS the grade breakdown,
  so a grade filter above it would be filtering the answer out.
- **`/{slug}/competitions` is a club section, so four lists had to learn it**:
  the Navbar's own `CLUB_SECTIONS` and `statsActive`, `SponsorFooter`'s copy and
  `FaviconManager`'s. None is a reserved ROOT segment question — the route is
  two segments deep — but a club page whose crest and sponsor footer go missing
  is the same class of bug the `/videos` note records.
- **Verified against a real Postgres** (the suite is 117 checks now: both team
  payload shapes and a grade with no owning organisation skipped, the gap and
  its `needs_grouping` trigger, the association and its short name stored,
  `group=False` leaving the competitions alone, grouping then placing the
  newly-filled grade, a second run writing nothing, a blank association not
  erasing one held, a failed season counted rather than raised, a dry run
  writing nothing, the two route bodies, one background task queued, a second
  press handed the same run, a screen rejoining it, and another club's run never
  picked up as this club's) **with a control run**: the grouping half reports
  itself missing against the previous commit while all 89 earlier checks still
  pass.
- **A `check` FOR `triggered_by_user_id` NEEDS A REAL `users` ROW.** `sync_runs`
  has a foreign key on it, so the stand-in object with an invented id every
  other route check in this suite uses cannot start a run.
- **Driven in Chromium** (the suite is 70 checks now: the prompt and the number
  it names, "Not now" and the quiet line it leaves, the dismissal surviving a
  reload and clearing bringing it back, the POST on the wire, the bar carrying
  a real percentage and MOVING between two reads, the season it is on, the
  result naming what it did, no prompt at all for a club with nothing to fetch,
  and the public page's competitions, records and grades at 1440 and 390 with a
  grade measured as sitting inside its own competition's card) **with a control
  run**: 23 of the 70 fail against the previous commit.
- **THE FINISHED JOB'S OWN RESULT WENT MISSING, AND ONLY THE BROWSER FOUND
  IT.** `CompetitionManager.load()` put the whole section back into its loading
  state on every refresh, so the panel's `onDone` unmounted the very component
  that was about to report. The spinner belongs to the FIRST load; a refresh
  after an edit swaps the data in place, which also stops every assign, rename
  and delete blanking the section on its way through.
- **A CONTROL RUN MUST REPORT, NOT CRASH.** The first cut clicked "Not now"
  unguarded, so the control run died on a missing button after two failures and
  said nothing about the other twenty-one. Every interaction in that block is
  behind a presence check now, and "the bar moved" treats a locator that finds
  nothing from the start as a failure rather than as an unchanged bar.

### Which of the forty queries the record book is waiting on (Sep 2026)

Reported off Hamilton Veterans' Records page with Competition set to All, and
asked as "do the new grade-to-competition linkages need more indexes".

- **THEY DO NOT, AND THE MEASUREMENT SAYS THE OPPOSITE.** With Competition set
  to All the frontend omits the param, `competition_active` is false and
  `competition_clause` returns an empty string, so the SQL is byte-for-byte
  what it was before migration 283 — which is also all that commit did to
  `records.py`, thread one parameter into `resolve_scope`. Timed against the
  live site: **unfiltered 15.0/15.1/15.7s, the same request narrowed to one
  competition 2.4/2.2s**, a season 2.7s, a match type 3.4s. A filter makes it
  six times FASTER, because the clause narrows the games through
  `ix_grades_competition` before the per-innings unions are scanned.
- **AND IT IS NOT THIS CLUB.** Applecross unfiltered is **16.6/16.8s** on the
  same measurement, so it is not Hamilton's imported history either. All-time
  records is slow for everybody.
- **ONE REQUEST RUNS ~40 AGGREGATIONS, EACH AWAITED IN TURN**, and the round
  trips are not the cost: a season filter cuts every one of them down and the
  whole thing drops under two seconds. The scans are the cost.
- **SO `q` TIMES EVERY QUERY AND NAMES IT AFTER THE BOARD IT BUILDS.**
  `_query_label` reads the caller's frame and scans BACK to the nearest
  `name = await q(` — a multi-line call reports its line differently across
  Python versions (the statement's first line before 3.11, the exact position
  after), so scanning back is what makes the label right either way. Zero edits
  at 40 call sites, and the label is what the board is called on the payload
  anyway. It costs **10.3us per query, 0.4ms for a whole request**, against the
  15,000ms being diagnosed.
- **`_timed` WRAPS THE READS THAT ARE NOT BOARDS**, or the report would not add
  up to the request: `resolve_scope` (which does its own reads for the club
  default categories, its grade formats and now its competitions),
  `resolve_season_filter`, the manual partnership records, the hidden-players
  check and the two `org_available_*` calls in the payload builder.
- **IT IS DECLARED WITH `timings`, ABOVE ITS FIRST USE.** The first cut put it
  where `q` is defined, three hundred lines below the `resolve_scope` call that
  uses it — the temporal-dead-zone trap the Roster note already documents. A
  closure defined further down the body does not exist yet when an earlier line
  runs.
- **THE BREAKDOWN IS SERVED ONLY TO A VIEWER WHO MAY ALREADY SEE THE CLUB'S
  PRIVATE DATA.** `?debug_timing=1` returns `_query_timings` (total, query
  time, the remainder that is Python, and every query slowest first) for the
  club's own admins and Better staff, reusing the `user_can_view_org_private`
  call the endpoint already makes for hidden players. Everyone else gets the
  ordinary payload with no extra key.
- **A SLOW REQUEST LOGS ITS WORST OFFENDERS; AN ORDINARY ONE LOGS NOTHING.**
  `SLOW_RECORDS_LOG_MS` (2000) is the gate — this is a public page, and a line
  per visit is how a log stops being read. That is also why the log exists
  alongside the payload: a signed-out visitor's slow load is the one nobody can
  ask for a breakdown of.
- **A SIGNED-OUT VISITOR PAYS FOR ONE QUERY AN ADMIN DOES NOT** — working out
  which players the club has hidden, which an admin may see anyway. Found by a
  check that compared the logged count against the payload's and disagreed by
  one; it asserts the asymmetry now rather than being loosened.
- **Verified against a real Postgres**
  (`backend/verification/verify_records_timing.py`, 35 checks through the
  SHIPPED route body: the ordinary payload unchanged and carrying no extra key,
  the breakdown withheld from a signed-out visitor and from a user with no
  membership here, every query named rather than reported as a line number, the
  six boards and three non-board reads named individually, slowest first, the
  parts summing to the total, the log firing once when slow and not at all when
  not, and a season-filtered request timed the same way) **with a control run**:
  it reports the instrumentation absent rather than 35 identical errors.
- **NOT DONE, and this only measures**: nothing is cached and nothing runs
  concurrently yet. The two obvious fixes once the log names the culprits are
  caching an unfiltered board on the club's last successful sync, and running
  the independent queries on their own sessions — an `AsyncSession` is not
  concurrency-safe, so `asyncio.gather` over the existing one is not the move.


### And what the timing said: a compiler and a platform-wide scan (Sep 2026)

The log came back flat — 28 queries, 13,287ms of query time, the eight slowest
between 900 and 1,027ms with nothing dominant. `EXPLAIN (ANALYZE, BUFFERS)` on
production (`ops/diagnostics/records_slow_board.sql`) named both halves, and
the hypothesis that led there was WRONG.

- **THE `unplayed` SUBQUERY IS 15ms, NOT THE PROBLEM.** It reads as the
  suspect — an uncorrelated derived table aggregating every abandoned fixture
  platform-wide, recomputed per reference — and it is genuinely cheap:
  `ix_games_status_not_played` narrows it to 488 games and the three anti-joins
  are index-only scans. **Measured before it was believed.**
- **HALF OF EVERY BOARD IS THE JIT COMPILER.** A board reading
  `v_effective_player_season_stats` plans at **cost 5,340,376**, past
  `jit_above_cost` (100k) and both `jit_optimize_above_cost` and
  `jit_inline_above_cost` (500k) — so Postgres compiles **177 functions in
  505ms** (238ms optimising, 210ms emitting) to run a query that then takes
  ~580ms. Fourteen references to that view is **~7s of the 13.3s spent
  compiling**. `get_records` now runs `SET LOCAL jit = off` FIRST: transaction
  -scoped, so no pooled connection carries it away, and there is nothing here
  JIT can win back — these are sub-second queries over a wide UNION view, not
  the minute-long scans it exists for.
- **THE OTHER HALF IS MIGRATION 060'S ORG SCOPING, RUN ONCE PER ROW OF THE
  PLATFORM.** Its `WHERE EXISTS (players JOIN seasons ...)` is planned as a
  correlated SubPlan, so the `api` branch is a **Seq Scan over all 315,288
  `player_season_stats` rows with the subplan executed 315,288 times** — 2.2
  MILLION buffer hits, 483ms — and the club filter is applied only afterwards,
  by a hash join to the 101 players who were wanted all along. The same board
  reading the base table instead of the view is **2.1ms**.
- **A VIEW IS WHERE A RULE BELONGS AND ALSO WHERE A PREDICATE GOES TO DIE.**
  Both halves are the price of one-place correctness: the 060 scoping and the
  266 washout correction both live in the view so every reader moves together,
  and both are therefore paid per reference, uncapped by the club being asked
  about. Keep the rule there; the fix is to give the planner something
  selective on the view's own `player_id` up front, not to scatter the rule.
- **`ops/diagnostics/records_pushdown_test.sql` tests exactly that** — the
  board as it is, against the same board with the club's players bound as an
  array, plus an EXCEPT both ways proving the two return identical rows, and
  the JIT cost measured by switching it back on. Not yet run.
- **`_query_timings` entries carry `n`**, where in the request each query ran,
  which is what makes "the JIT setting is issued FIRST" assertable rather than
  a check that cannot fail.


### Name the club's players, and the record book stops reading the platform (Sep 2026)

`EXPLAIN (ANALYZE)` on production, through
`ops/diagnostics/records_pushdown_test.sql`, on one board of the record book:

| | Execution |
|---|---|
| A. today: join `players`, filter the club, JIT off | **514ms** |
| B. `pss.player_id = ANY (SELECT id FROM players WHERE org = ...)` | **49,815ms** |
| C. `pss.player_id = ANY (ARRAY(SELECT ...))` | **0.877ms** |
| D. do A and C agree | 54 rows each, **0 differences either way** |
| E. A again with JIT back on | 769ms |

- **A BOUND ARRAY AND A SUBQUERY ARE NOT THE SAME THING, AND THE GAP IS
  57,000x.** `= ANY (SELECT ...)` is planned as a semi-join against the
  un-narrowed view — 49.8 SECONDS, ninety-seven times WORSE than doing nothing
  at all. `= ANY (array)` is a plain restriction on the view's own column,
  pushed into each UNION ALL branch, reading `idx_pss_player`. **Never "tidy"
  the array back into a subquery**; the comment above `pss_club_clause` says so
  where somebody would be tempted.
- **THE NEW CLAUSE IS LOGICALLY REDUNDANT, WHICH IS WHY IT IS SAFE.** Every
  board already joins `players p ON pss.player_id = p.id` and filters
  `p.organisation_id`, so `pss.player_id = ANY(the club's players)` cannot
  change a row — it only tells the planner something it could not work out for
  itself. D proves it empirically rather than by reading the SQL, and the suite
  seeds a rival club's bigger scorer and asserts he appears on no board of
  ours.
- **ONE CHEAP LOOKUP FEEDS ALL FOURTEEN.** `club_player_ids` is resolved once
  per request (an index-only scan of `uq_players_org_id`, 101 rows) and bound
  into every board.
- **CAST, BECAUSE A CLUB WITH NO PLAYERS BINDS AN EMPTY LIST** and asyncpg
  cannot infer an array's type from one — the same trap the vote-medals note
  records for a bare `:param IS NULL`. An empty array correctly matches
  nothing.
- **THE CLAUSE RIDES WITH `pss_gender_clause`, which appears at exactly the
  fourteen sites that read the view and nowhere else**, so threading it was one
  substitution rather than fourteen hand edits. The suite asserts it
  STRUCTURALLY — every `+ pss_gender_clause + ` must be preceded by
  `pss_club_clause` — so a board added later cannot quietly put the
  platform-wide scan back. Checked by breaking one on purpose: it reports
  "13 of 14".
- **Verified against a real Postgres** (the suite is 47 checks now: the club's
  players resolved once, its own top scorer leading its board, both its
  scorers still on it, a rival club's bigger scorer on no board, and a club
  with no players answering with empty boards rather than raising) **with a
  control run** reporting the instrumentation absent.
- **THE BOUND FORM SURVIVES PLAN CACHING, WHICH IS THE ONE THING THAT COULD
  HAVE UNDONE THIS.** asyncpg prepares its statements, and Postgres builds a
  custom plan for the first five executions before weighing a generic one — a
  generic plan that discarded the array's selectivity would put the seq scan
  straight back for every warmed-up connection, which is exactly the state a
  live pool is in. Section F of the diagnostic prepares the board with a bound
  `uuid[]` and runs it six times: **0.957, 0.602, 0.513, 0.654, 0.589, 1.070ms**.
  The sixth is the one that matters and it holds. No `plan_cache_mode` needed.
  An empty array (section G) is 0.017ms.


### A career has two match counts, and a filter switches between them (Sep 2026)

Reported off Rob Wilton's profile: **333 matches with Competition set to All,
337 with one competition picked**. A filter that INCREASES a total is
incoherent however it is explained.

- **NEITHER FIGURE IS WRONG. THEY ARE DIFFERENT SOURCES.** With no filter the
  header reads `SUM(player_season_stats.matches)`, Cricket Australia's own
  season totals. CA's aggregates carry no grade (the `api` branch of
  `v_effective_player_season_stats` hardcodes `grade_id` NULL), so they can say
  nothing about a competition, a grade type or a format — the moment any scope
  is active every figure is recomputed from the per-innings scorecards instead.
  `?categories=senior` gives the identical 337, so this predates competitions
  entirely and has been there since the grade-category filter (migration 228).
- **THE FOUR EXTRA GAMES ARE ALL REAL, and naming them is what stopped this
  being fixed the obvious way.** Every one is `source=api`, `status=COMPLETED`,
  with a real grade, date and opponent: a one-off appearance in a second grade
  that season (10th Grade, 9th Grade, One Day 4), an intra-club Applecross Red
  v Applecross Black fixture, and games with no result recorded. No manual
  upload, no duplicate, no other club's game. **1993/94 runs the other way** —
  CA counts 14 where we hold 13 — which is a genuinely missing scorecard.
- **SO THE OBVIOUS FIX WAS `max(held, claimed)`, THE RULE THE BY-GRADE GRID
  ALREADY USES, AND THE PLATFORM MEASUREMENT KILLED IT.**
  `ops/diagnostics/career_matches_sources.sql` over all 95,151 players:

  | | players | |
  |---|---|---|
  | the two sources agree | 38,795 | 41% |
  | we hold MORE than CA counts | 19,439 | 20%, worst **+221** |
  | CA claims MORE than we hold | 36,917 | 39%, worst **-484** |

  Adopting the higher figure would rewrite the headline career match count for
  **19,439 players**, one of them by 221 — a mass rewrite, not a correction.
  And it would do nothing for the 36,917 whose filtered view already DROPS,
  which is the LARGER half of the same problem: a club whose old seasons
  arrived as totals has few scorecards to filter, so any filter reads far
  lower. **The grid can apply `max(held, claimed)` because it compares per
  season AND grade against CA's own per-grade rows (`player_season_grade_stats`)
  and carries an `attributed_unknown` column for what it cannot place. The
  career header has neither.**
- **THE DUPLICATE HYPOTHESIS IS RULED OUT**: no manual upload duplicates a
  synced game on the same club, date and grade, anywhere on the platform (0
  rows). The extra held games are genuinely held.
- **SO THE NUMBERS MUST NOT MOVE. The page has to say which source it used**,
  the way `RateFootnote` marks a strike rate drawn from fewer innings than the
  figure beside it. Same rule as that one: only where the figure is short, and
  never on every number in the app.
- **Worth a look separately, NOT part of this**: Nairne's Sam Morgan reads CA
  127 against 348 held, and Sunrise's Jackey Patel CA **0** against 98 held. A
  player with a hundred games and no season aggregate at all is its own
  question.


### Say the two figures differ before anybody adds them up (v9.63.1)

Asked for directly after the diagnosis above: "the concept of ALL being one
number, then the sum of all matches display for each competition filter
tallying to a different number is confusing... tell the user about it
pre-emptively and explain why the numbers dont add up — don't allow the user to
discover that the numbers don't add up. That looks like a mistake."

- **NOTHING IS RENUMBERED, AND THE PLATFORM MEASUREMENT IS WHY.** The obvious
  fix is `max(held, claimed)`, the rule the by-grade grid already applies. It
  was measured before it was believed
  (`ops/diagnostics/career_matches_sources.sql`, all 95,151 players): the two
  sources agree for 41%, we hold MORE than CA counts for 20% (worst **+221**)
  and CA counts more for 39% (worst **-484**). Adopting the higher figure
  rewrites the headline career match count for **19,439 players** and does
  nothing for the 36,917 whose filtered view already reads LOWER, which is the
  larger half of the same problem. **The grid can do it because it compares per
  season AND grade against CA's own `player_season_grade_stats` and carries an
  `attributed_unknown` column for what it cannot place. The career header has
  neither.** So the figures stay and the page explains itself.
- **`services/match_coverage.py` READS BOTH FIGURES ITSELF, never the caller's
  current one, and that is the whole design.** With a filter on, the caller's
  figure has ALREADY switched to the scorecards — so a note derived from it
  compares them against themselves and draws nothing at exactly the moment
  somebody is looking at a moved number. The difference is a fact about the
  career, not about the view, so the note reads identically either way.
  Asserted, not assumed: the suite drives a genuinely active scope and compares
  the two payloads.
- **A GRADE-LESS GAME COUNTS AS HELD.** An uploaded scorecard with no grade
  belongs to no competition, but we DO have the match — filing it under "we
  hold no scorecard for this" blames the wrong thing and sends an admin looking
  for a game that is right there. The first cut inner-joined `grades` and got
  this wrong; season now comes from `v_effective_games.season_id`, the house
  rule migration 169 already set. That is what makes the panel's own arithmetic
  close: **rows + unattributed == breakdown_matches**, leaving only the career
  total to explain.
- **THE SURPLUS IS ITS OWN FIGURE, never a negative "missing" one.** `337 of
  333` is the shape of a bug, not an explanation, so `without_scorecard` and
  `extra_scorecards` are separate and every line of copy branches on which
  applies. Both directions are ordinary — 20% of players against 39% — so
  neither is the "normal" one.
- **THE NOTE DRAWS ONLY WHERE THE TWO GENUINELY DIFFER**, the rule
  `rate_coverage` already keeps: a note on every player is noise that teaches
  people to stop reading notes. The payload is presence-aware, so a career with
  nothing to explain keeps its exact shape.
- **A LAST-N-GAMES OR DATE WINDOW DRAWS NOTHING.** That headline is a slice of a
  career rather than the career, so comparing it against a career total would
  mean nothing.
- **THE COPY MAKES NO CAUSAL CLAIM IT CANNOT PROVE.** The first cut said a
  missing scorecard is "usually an older season the club's records never
  reached" — plausible, unverified, and quoted back at us the first time it is
  wrong. It says what the query actually establishes: we hold no game row for
  it at all, so there is nothing waiting to be filed.
- **THIS IS NOT THE COMPETITION FEATURE'S DOING.** `?categories=senior`
  reproduces it exactly, and that axis shipped with migration 228. Also ruled
  out empirically: Applecross (22 grades), Payneham (112) and Hamilton Veterans
  (4) each have ZERO grades outside a competition and their per-competition
  figures sum exactly, and no manual game duplicates a synced one anywhere on
  the platform (0 rows).
- **A NEW CLUB IS GROUPED THE MOMENT ITS FIRST SYNC LANDS**, not at 02:30.
  `_sync_safe` calls `maybe_group_club` on the SUCCESS path only — after
  `finish_sync_run` and above the pause/cancel and crash handlers, so a sync
  that did not complete never triggers it — and both onboarding paths (self-
  serve registration and a super admin's New Club) reach it through
  `_onboard_club_core`. A Full Rebuild does the same on its own true-success
  branch, since a rebuild rewrites every grade and that is when the
  associations are freshest. `maybe_group_club` owns the decision and settles,
  so calling it after every full sync costs nothing once a club is done. **The
  nightly job stays** — a club that played nothing in a period never reaches a
  sync at all, which is the entire reason that pass exists.
- **Verified against a real Postgres**
  (`backend/verification/verify_match_coverage.py`, 33 checks through the
  shipped service and route bodies: both directions, the grade-less boundary,
  the silence where the two agree, a season-total-only career, cross-club both
  ways, the season scope, the career figure the note quotes being the headline
  the page draws, the note surviving an active filter, and a last-N window
  drawing none; plus the competitions suite is 136 now, with the onboarding and
  rebuild hooks pinned structurally) **with control runs**: with the service
  absent the suite reports it rather than crashing; with the route left unwired
  5 of the 33 fail; with the two hooks neutered 4 of the 136 fail.
- **A CHECK THAT MATCHES THE WORD RATHER THAN THE CALL CANNOT FAIL.** Every
  hook site carries a comment naming `maybe_group_club`, so the first cut
  passed with the call itself renamed away. It matches
  `competition_grouping.maybe_group_club(` now, and the ordering checks return
  False for an absent part rather than raising, so a control run REPORTS them.
- **Driven in Chromium** (`verify_match_coverage_browser.mjs`, 22: the note on
  the UNFILTERED view, the headline read out of its own element, both
  directions' wording, the explainer opening and closing, nothing drawn where
  the two agree, and no overflow at 390px) **with a control run**: 10 of the 22
  fail against the previous commit.
- **`MATCHES212` HAS NO WORD BOUNDARY**, so `/\b212\b/` fails on a correct
  page; and the headline COUNTS UP, so reading it straight away catches
  `MATCHES187` mid-animation. The suite waits for the figure to stop moving and
  reads it out of its own `.pb-num`, never out of the tile's whole text — the
  note beside it quotes numbers too.
- **AND THE BY-GRADE GRID IS A THIRD NUMBER (v9.63.2).** Reported straight
  after: Applecross's Tristram Fletcher reads **309** on the career header,
  **313** in the note beside it, and **314** on Analysis -> Team. Three rules,
  three questions, none of them wrong:
  - **309** is `SUM(player_season_stats.matches)`, Cricket Australia's count of
    matches played, with no grade on it at all.
  - **313** is the matches we hold a game row for, which is what any filter
    counts from — grade-less uploads included.
  - **314** is `get_player_team_breakdown`'s own reconciliation: per season AND
    grade it takes `max(scorecards held, CA's per-grade figure)`, adds a
    season's unplaceable shortfall, and INNER JOINS `grades`, so it drops a
    grade-less game and adds a match CA credits to a grade we hold no scorecard
    for. The `5 *` on One Day Grade 1 is exactly that second half.
  **The grid's rule is the right one for a grade breakdown** — `max` is what
  keeps it self-healing when a shared fixture the other club synced first drops
  off the scorecard side — so the fix is again to SAY SO, not to renumber.
- **THE GRID'S NOTE IS SUMMED FROM ITS OWN ROWS, never asserted.** `held` is the
  rows' `scorecard_matches`, `added` is the sum of the asterisks, and the two
  plus `unattributed` equal the printed total, so a reader can check every part
  of it against the table above. A sentence merely claiming the total is "worked
  out differently" tells nobody anything. The grade-less line is
  `breakdown_matches - held`, which is the one figure that needs the header's
  own coverage block — both are season-scoped the same way
  (`resolve_season_filter(..., include_shared=True)`) and neither is
  grade-scoped, so they are comparable.
- **A GRID THAT ALREADY ADDS UP SAYS NOTHING**, the same rule as the header.
- **THE ASTERISK FOOTNOTE WAS WRONG AND IS CORRECTED IN PLACE.** It claimed the
  figure is "attributed to a grade only when the player played in a single grade
  that season" — true of the gap heuristic, and NOT of the `exact` branch, which
  sets `attributed_unknown` from `claimed > held` with no such condition. It now
  states what the mark means and confines the single-grade rule to the branch
  that actually applies it.
- **NOTICED, NOT FIXED**: the grid carries no grade-type, format or competition
  scope at all, so the Men's/Women's pills above it move the header and leave
  the grid alone. Right for "every grade this player has appeared in", wrong the
  moment somebody reads the two as the same question; it needs its own look.

<!-- END original CLAUDE.md L15772-16384 -->
<!-- BEGIN original CLAUDE.md L16385-16615 -->
## Which lens a panel is under, said on the panel (v9.64.0, Sep 2026)

Asked for after the three-number diagnosis above: "what should I do next so
that the user is always accurately and clearly informed about the different
lenses they are looking through at the data."

- **THE FILTER BAR IS PAGE-LEVEL AND ONLY REACHED ELEVEN OF EIGHTEEN PANELS.**
  It sits above the TAB bar, so every tab renders under it. Audited before
  building anything: `/stats`, dismissals, by-position, by-grade,
  bowling-by-grade, bowling-dismissals, bowling-by-batter-position, by-venue,
  by-opposition, seasons and partnerships take the scope; competitions,
  formats, team-breakdown, teammates, captain-stats, milestones and rankings do
  not. A club filtering to Men's on Batting found the women's grades back on
  Milestones one click later with nothing saying why.
- **THREE REASONS, NOT ONE, WHICH IS WHY A SINGLE DISCLAIMER WOULD BE WRONG.**
  `components/FilterReach.jsx` carries the vocabulary: `enumeration` (the panel
  IS the list of every value — filtering Competitions to one competition leaves
  a one-row table), `career` (a fact about a whole career), `unfiltered` (a gap,
  said out loud until it is closed). One list, so a panel added later has to
  declare itself rather than quietly inheriting a promise the bar cannot keep.
- **THE NOTE NAMES ONLY THE FILTERS ACTUALLY ON.** Mentioning Match type when
  nobody has touched it reads as a fault in a control they never used, so
  `activeFilterNames` reads `category_active` / `format_active` /
  `competition_active` off the scope the payload already returns. Nothing at
  all is drawn with every filter on All, which is most visits — the rule
  `rate_coverage` and the coverage note already keep.
- **MILESTONES ARE DELIBERATELY NEVER FILTERED.** "247 runs to 5,000" is a
  career fact and is what the notification bell reports; recomputing it under a
  Men's-only filter would give a number nobody can act on and would change what
  a club is told is coming up. Same for an honour — a Life Membership is not a
  men's honour or a T20 honour. Both now SAY it rather than being silently
  exempt.

### The grid answers to the bar now, and a match type is the exception

- **`get_player_team_breakdown` takes the scope, and the three halves of it
  reach different parts of the function.** The scorecard side is per-game and
  takes the whole scope (`clause("gr.id", game_alias="g")` — the category is
  expressed against the joined grade while the format is still read off each
  game's own `match_format`). CA's per-grade aggregate and the club's own
  per-grade corrections carry a GRADE, so a category or competition filter is
  answerable against them and a FORMAT is not: `kind='aggregate'` emits
  `AND FALSE`, the same call `GradeScope` already makes everywhere else.
- **THE SEASON-TOTAL GAP HEURISTIC IS SKIPPED ENTIRELY UNDER AN ACTIVE SCOPE**,
  and that half is load-bearing. `v_effective_player_season_stats` has no grade
  at all, so under a filter it counts matches the filter has just excluded —
  and the heuristic would hand that difference to an in-scope grade, inventing
  matches in it. Nothing to compare against is the honest answer.
- **The payload reports `scope: {active, aggregate_excluded}`**, so the screen
  can say the asterisked matches have gone and why, rather than leaving a
  shorter grid to read as data going missing. Presence-aware: an unfiltered
  request keeps the payload's exact shape.
- **The card's subtitle moves with it.** "Every grade this player has appeared
  in" stops being true the moment the bar narrows the table.

### A CLUB DEFAULT IS ALREADY A FILTER, and it broke the note one level down

- **Found by adding a junior grade to the verification fixture, not by reading
  the code.** `resolve_scope_for_player` applies the club's own default, so a
  club with a junior programme has `scope.active` TRUE with nobody having
  touched a control — and the headline is then neither career figure.
  v9.63.1's filtered copy read "Counted from the 313 matches we hold a
  scorecard for" beside a headline showing something else entirely, which is
  the exact class of mistake that note exists to prevent.
- **So the note never claims to be the headline.** Filtered, it names both
  sources instead: "Filtered figures are counted from the N matches we hold a
  scorecard for, not the M in Cricket Australia's season totals." True whatever
  the figure above it happens to read.
- **`GradeTotalNote` is scope-aware for the same reason.** Its grade-less line
  is `breakdown_matches - held`, and `breakdown_matches` is deliberately
  scope-INDEPENDENT — so subtracting a FILTERED `held` from it would report
  every match the filter just excluded as one with no grade, the opposite of
  true. Suppressed while the grid is scoped.
- **Verified against a real Postgres**
  (`backend/verification/verify_match_coverage.py` is 46 checks now: the junior
  grade in and out of the grid, the club default excluding it, an explicitly
  all-category request reading as no scope at all, the aggregate dropped under
  a match type and kept under a category one, the grid under a format filter
  holding nothing it does not have a scorecard for, and the club default moving
  the headline off both career figures) **with a control run**: with
  `scope_active` forced false, 6 of the 46 fail.
- **Driven in Chromium** (`verify_match_coverage_browser.mjs`, 44: each reach
  note in its own words, the note naming only the active filters, nothing drawn
  with every filter on All, the Milestones line, and the club-default case
  where the headline is neither career number) **with a control run**: with
  `FilterReachNote` stubbed to null, 5 fail.
- **NOTICED, NOT FIXED**: `teammates` and `captain-stats` still do not take the
  scope — they now SAY so rather than being silently unfiltered, which was the
  point, but closing them is its own change. Club rankings are unfiltered too
  and are arguably a career fact like a milestone; that needs a decision rather
  than a pass.

### The review, and what it changed (v9.64.1)

Asked to review 1, 2 and 3 above honestly. Two of the design calls were wrong,
and one had been pushed to `main` without being measured.

- **THE BLANKET SKIP DROPPED REAL MATCHES ON THE DEFAULT VIEW, and the control
  run reproduces it exactly.** v9.64.0 skipped the season-total gap heuristic
  under ANY active scope. A club with a junior programme has the club default
  active on every visit, so every senior player there whose older seasons
  predate CA's per-grade data had their grid total drop with nobody touching a
  control — in the suite, a senior-only player read `matches: 5,
  attributed_unknown: 0` where the unfiltered read gives `9` and `4`. **Gated
  per season now, not switched off**: an unscoped per-season count is compared
  against the scoped one, a season where they differ is `mixed` and its gap is
  not this filter's to place, and a season where they agree is one the total
  describes exactly, so the heuristic runs as ever. The payload reports
  `seasons_left_to_scorecards` and the grid says it. The suite asserts a
  senior-only player's grid is BYTE-IDENTICAL under the club default and with
  no scope at all, which is the property the first cut broke.
- **THE REACH NOTES FIRE ON WHAT WAS PICKED, NEVER ON THE CLUB DEFAULT.** Six
  tabs carrying "the filter above does not apply here" on every visit to a
  junior-programme club, about a filter nobody turned on, is the "a note on
  everything teaches people to stop reading notes" rule broken behind a
  condition that is true by default for a large share of clubs. `FilterReach`
  takes the RAW selection (`catParam`/`fmtParam`/`compParam`, null where
  untouched), not the resolved scope — the frontend already knew the
  difference. The default is announced once, by the header, and once is enough.
- **A MARK ON THE TAB LABEL SAYS IT BEFORE THE TAB IS OPENED.**
  `FilterReachDot` on Competitions, Formats, Milestones and Honours, drawn only
  while something is picked. `presskit.TabBar` already accepts a node as a
  label, so the main bar needed no change.
- **TEAMMATES AND CAPTAIN ARE CLOSED, NOT DECLARED.** Both are per-game reads.
  `iq_teammates` has one "our games" universe CTE and every read is built on
  it, so `_og_cte(scope)` narrows the list and the with/without split
  together; every captain query joins `v_effective_games g` and interpolates
  one `club` string, so the scope rides on that string rather than being
  pasted into six places.
- **Found while closing it**: the season table was sent the category and
  format halves and never the competition — same class of gap as the grid.
- **Verified against a real Postgres** (`verify_match_coverage.py` is 59
  checks now: the senior-only player byte-identical under the club default, a
  mixed player's senior-only season still placing its gap while his mixed
  season is left to the scorecards, the count reported, the two totals
  differing by exactly the junior scorecards plus the unplaceable gap, and the
  teammate and captaincy counts each dropping the shared junior game under
  Men's) **with two control runs**: the blanket skip this replaces fails 7, and
  the two new scopes neutered fail 2. **Driven in Chromium** (49: nothing
  marked or noted under the club default, the pick made by pressing the real
  Juniors pill, the dots on both bars before the tabs are opened, each note
  naming Grade type and NOT Match type, Teammates carrying no note and the pick
  on the wire to it, and the grid's per-season line) **with a control run**:
  the notes and dots stubbed to null fail 5 and leave the silence checks green.
- **THE FILTER ROW IS GATED ON THE CLUB HAVING A SEASON**, so a stub that
  answers `[]` for `/organisations/{id}/seasons` renders no pill to press and
  every pick-driven check fails with the pick never made. Found by probing the
  rendered buttons, not by reading the harness.
- **NOTICED, NOT FIXED**: club rankings are still unfiltered and carry no
  note. They are arguably a career fact like a milestone, and that is a
  decision rather than a pass.

### Hamilton's second ask was unmet in the panel built for the first (v9.64.2)

Asked to review whether the competition layer satisfied Hamilton Veterans'
request — "batting strike rates and bowling economy rates will be handy ...
however balls faced counting did not commence until specific competitions from
2013 onwards" — and it did not, at the one place he would look.

- **`competition_stats.player_competition_breakdown` DIVIDED `SUM(runs)` BY
  `SUM(balls)` ACROSS EVERY INNINGS IN THE COMPETITION.** That is the exact
  shape migration 282 removed from every other rate in the app (`rate_coverage`,
  v9.59.0), and this query shipped as 283 — one migration later — without it.
  For a competition with pre-2013 innings every run lands in the numerator and
  only the typed-in balls in the denominator: the suite's four-innings case
  reads 125.00 where 75.00 is right, and the control run reproduces the 125.
  Economy had the milder version of the same thing through a spell with no
  overs recorded.
- **Fixed with the module that already existed**: `rc.batting_rate_columns`
  and `rc.bowling_rate_columns` ride alongside the plain sums, the rate is
  `rc.strike_rate(covered_runs, covered_balls)`, and `strike_rate_coverage` /
  `economy_coverage` ride on the payload. Runs, innings and wickets are still
  the whole competition's — only the ratio changes source, per the 282 rule.
- **`FormatCompareTable` already took a `coverage` accessor per row** and drew
  the dagger and footnote itself, so the panel needed two row definitions
  changed and nothing else. The Formats page had been doing this since 282;
  the Competitions page beside it had not.
- **A CHECK FOR A RATE NEEDS AN INNINGS THE RATE CANNOT USE.** The competition
  suite's fixture wrote `balls = runs + 10` for every innings, so every rate in
  it was fully covered and the bug could never have shown. The new case carries
  an un-balled innings with runs (the sync's stored zero), a genuine 0 off 0
  (covered — it contributes nothing to either half) and a spell with no overs.
- **Verified against a real Postgres** (`verify_match_coverage.py` is 66
  checks: 75.00 from 3 of 4, the 0(0) counted as covered, economy 4.00 from 2
  of 3, runs and wickets still whole) **with a control run** that reads 125.0
  and 5.0; the competitions suite unchanged at 136. **Driven in Chromium**
  (`verify_competitions_browser.mjs`): the partially-covered rate carries the
  dagger, the complete one beside it does not, and the footnote under the
  table says why.

### The order of the competition pills is the club's to set (v9.65.0)

Reported: the pills on a club's public stats pages come out in whatever order
the sync first met the competitions, and a club fielding sides in several
should be able to lead with the one that matters.

- **NOTHING NEW ON THE BACKEND, and checking that first is what kept this
  small.** `club_competitions.display_order` has existed since migration 283,
  `competitions.reorder_competitions` stamps it by position,
  `POST /admin/competitions/reorder` is routed and `api.adminReorderCompetitions`
  was already written. `list_competitions` sorts on it and
  `org_available_competitions` is that list filtered, so every pill row and both
  breakdown surfaces already read the order — nobody could set it.
- **A SWAP SENDS THE WHOLE LIST, not the moved pair.** The server stamps
  positions over every id it is given, so a partial list would renumber two
  rows against stale neighbours; sending all of them is also what makes a
  foreign or stale id skippable without leaving a gap, the rule
  `reorder_plan_tree` and `reorder_agenda_items` already follow.
- **Arrows, not drag.** Two to five cards in a vertical list, on a screen an
  admin visits once. `dragOrder.js` exists for the nets batting order because
  that is run from an iPad mid-session; this is not that.
- **`MANAGE GRADES` IS NOW `GRADES & COMPETITIONS`**, in the sidebar and as the
  page's own heading. The screen has owned competitions since 9.60 and the name
  said nothing about it; a club admin looking for where to manage them had no
  reason to open it. Display only — the route, the capability and every stored
  row are untouched, the same call the BetterAdmin rename made.
- **`/admin/grades#competitions` scrolls to the panel**, so a guide or a link
  can land on it rather than the top of a long page. Gated on the data having
  loaded, or there is nothing to scroll to yet.
- **Driven in Chromium** (the suite is 78 now: the control on every card, the
  whole list on the wire in its new order, the cards actually moving, the first
  and last ends disabled, the sentence saying the order drives the public
  filter, and the page named for competitions) **with a control run**: with the
  arrows removed, 4 fail.
- **A CHECK THAT COMPARES THE PAYLOAD AGAINST THE STUB'S OWN STATE CANNOT
  FAIL.** The first cut asserted the sent ids differed from `comps`, which the
  stub had already reordered — so it compared the payload with itself. It
  captures the order BEFORE the click now and asserts the two swapped ends.
  The stub also has to APPLY the reorder, or "the list actually moves" is
  measuring a redraw.

<!-- END original CLAUDE.md L16385-16615 -->

## Hide a club's juniors from its public Stats (migration 315, v9.101.0)

Kalamunda runs juniors and seniors under ONE Cricket Australia club id and
wants the juniors gone from the seniors' public Stats. Senior and junior
cricket are run by different associations, so the association (through the
club's own competition, seeded one per association) is what separates them.
Built as a club switch plus a per-competition tag, all derived on read.

- **Two columns, nothing stored about who is hidden.** `club_competitions.is_junior`
  (tri-state: NULL = nobody has said, the name's guess applies; TRUE/FALSE is a
  person's call, never overwritten by sync, which only ever INSERTs
  competitions) and `organisations.hide_juniors` (off for everyone). DDL is one
  list, `services/junior_hiding_ddl.py`, run by alembic 315 and the lifespan.
- **`services/junior_hiding.py` is the one definition.** A junior grade is a
  grade whose competition reads junior, enumerated through `club_grade_rows` so
  a fixture sitting on ANOTHER club's grade row resolves to OUR competition (by
  name, then by association) and is judged by our tag. A junior-only player has
  at least one junior grade among their evidence and nothing that is not:
  evidence is games (batting, bowling, fielding, appearances) and CA per-grade
  aggregates; a grade-less game, a residual import or career lump
  (`manual_aggregate`, `manual_career`, `import`), and a season with totals but
  no grade evidence all count as NOT junior. FAIL OPEN: hiding a real senior on
  a guess is the worse mistake. Cached 120s per club (`CACHE_VERSION`), dropped
  by `forget()` on any tag, assign, delete or seed.
- **It rides on `GradeScope`, so no query changed.** `resolve_scope(...,
  hidden_grade_ids=)` folds the junior grades into `excluded_ids` (every
  existing `clause`/`bind` consumer leaves them out unaware) and keeps them in
  `hidden_grade_ids` so `formats_only()` puts them back: a picked grade, or
  `categories=all`, is a choice between what a club shows, never a way past what
  it hides. The auto-widen for a junior-only player is moot (they 404).
- **Public only, admins exempt.** `routers/auth.public_junior_hiding` is
  inactive for `user_can_view_org_private` (own admins and Better staff) and for
  every club with the switch off. Callers pass `with_players=False` when they
  only leave games out.
- **Players routes use ONE router dependency**, `_gate_junior_hidden_player`,
  on every `/players/{player_id}/...` route: 404 for a junior-only player, and
  it sets a `ContextVar` (`_PUBLIC_HIDING`) that `_resolve_player_scope` and the
  two direct `resolve_scope_for_player` sites read. A ContextVar and not a
  parameter on twenty endpoints, because a route that forgot to pass it would
  quietly show a junior. Tabs with no scope of their own (`activity`,
  `formats`, `competitions`, `milestones`, `upcoming-milestones`) were given
  one, and only when something is hidden, so any other club's answer is
  byte-identical.
- **Surfaces covered:** roster and search (`GET /players`), profile and every
  tab, leaderboards, records (`/records/{org}`, `/club`, `/grades`), club
  summary, results, games list, scorecard and lineup deep link (404), grade
  picker, season grades, `grade-categories` (the Juniors pill and junior
  competitions are not offered), club competitions list, public ladders,
  fixtures and lineups, StatLab (scope plus `drop_hidden` on rows), the sitemap
  and the share-card HTML. `player_visibility.hidden_player_ids` unions the
  junior-only set, so every caller of it (records, milestones, summary shelves,
  leaderboard rows) is covered.
- **Admin:** `PATCH /admin/competitions/{id}/junior` (`MANAGE_MERGES`, audited),
  `GET /admin/juniors/preview` (what the switch WOULD hide, switch on or off),
  a Cricket type select on each competition (`CompetitionManager
  showJuniorTag`, cricket only: the AFL backend has no such route), and a
  switch with a live preview in Club Settings.
- **Verified** against a real Postgres, `verify_hide_juniors.py` (67 checks;
  the shipped route bodies, plus 8 through FastAPI itself over httpx): "Division 2" in the junior association is junior
  though its NAME reads senior; "Under 16s" in the senior association is not; a
  shared fixture on THEIR grade row is junior; an admin's FALSE tag beats a name
  reading junior. Each "hidden" check is paired with the same call for an admin
  and with the switch off. **Control run against the previous commit: 19 fail,
  exactly the reported behaviour (juniors on the public site), 20 pass (every
  control/admin/switch-off check).** The suite reads the new modules through
  `find_spec` so the control reports instead of crashing. Browser
  `verify_hide_juniors_browser.mjs` (24 checks, 390px, screenshots, wire bodies;
  control against the previous build: 16 fail, 8 pass).
- **A CONTEXTVAR SET IN A DEPENDENCY MUST BE RESET BY THE DEPENDENCY.** Calling
  route bodies by hand cannot show this; only the httpx-over-ASGI checks did. A
  club admin's request after a public one read the PUBLIC request's hidden
  grades (Max Mixed's career 30, not 130), because the gate returned early for
  an inactive hiding without clearing the var and the test client reuses one
  context. A server gives each request its own context, so production would not
  have leaked, but the gate now sets `OFF` first.
- **THE FOOTBALL DATABASE NEEDS THE TWO COLUMNS TOO.** `Organisation` and
  `ClubCompetition` are shared ORM models, so every `db.get(Organisation, ...)`
  on football selects `hide_juniors`. Cricket runs `junior_hiding_ddl` by import,
  which `cricket_schema_mirror`'s literal-statement pass cannot see, so it is
  listed in `SHARED_DDL_MODULES`. Checked by dropping both columns from a
  database and running `apply`: 0 before, 2 after. `verify_afl_shared_modules.py`
  still 28/28.
- **A HARNESS THAT LISTS SEEDED TABLES NEEDS THE NEW COLUMN.**
  `list_competitions` now reads `is_junior`, so `verify_stats_by_competition.py`
  had to run `junior_hiding_ddl.STATEMENTS` after 283 (the lifespan order).
  Another suite that builds `club_competitions` from `competition_ddl` alone and
  calls `list_competitions` will fail the same way.
- **A SOURCE-STRING CHECK CAN FAIL ON FORMATTING.** `verify_milestone_figures`
  asserts `milestone_totals.profile_totals(db, player.organisation_id` is in
  `players.py`; wrapping the call after `(` broke it. Kept on one line.
- **Not covered (known):** stored milestone rows (`/records/{org}/milestones`
  only drops hidden PLAYERS, not a mixed player's junior-achieved milestone);
  club rankings (`/players/{id}/rankings`); yearbooks, honours, achievements and
  awards routers (no scope, no viewer); a scorecard whose owning club is the
  OTHER club of a shared fixture (the page has no club context to judge it by);
  an upcoming lineup deep link for a fixture not yet in our database;
  `players.is_public` still gates only the profile page, not its tabs (existing).
  A season whose games sit on an alias season row can read "no grade evidence"
  and so leave a junior visible (fail open, admin-fixable by tagging or merging).

## Records counted matches batted; the scorecard never drew its catches (v9.100.3, Sep 2026)

Reported by Shoalwater Bay off two screens: no catches on a 1992-93 B Grade scorecard, and R Spinks on Records at 7,045 runs, 435 matches, 438 innings against 465 matches on his profile.

- **Neither Records figure was wrong; they were different questions.** With a grade-type default active (any club with a junior grade) the Records career boards take their game-level branch, whose `matches` was `COUNT(DISTINCT bi.game_id)` over the board's own batting rows: matches he batted in. The profile, the Leaderboard (v9.62.2) and Most Matches count matches played. The unfiltered branch reads `SUM(pss.matches)`, also matches played, so the column changed meaning with the filter.
- **`records._appearances_sql` is now the one definition** of "in the game" (batting row incl. did-not-bat, spell, fielding row, roster appearance), used by Most Matches and by a single per-club `matches_played_rows` query applied to seven boards after they run. One extra query, not one per board, and a board's own count is kept as a floor so it can only raise a low figure. Captain-only is excluded on purpose: "matches as captain" is what that view means. Innings is untouched, so matches can sit either side of it (two-day matches give two innings).
- **A note was considered and rejected.** Detecting "played differs from batted" needs the same per-player union as showing the right figure, and would fire on nearly every row (anyone who ever bowled without batting).
- **Verified against a real Postgres** (`backend/verification/verify_records_matches_played.py`, 27 checks through the shipped `get_records` and `get_scorecard`: Spinks in miniature with games batted, bowled-only, fielded-only, named-only and DNB-row on the synced and manual tables, every board agreeing, the control who always bats unmoved, a named grade, captain-only left alone, an all-category request reading the view untouched) **with a control run**: 11 fail on the previous commit, reporting 6 matches where 11 were played. Neighbours: records timing 47, rate coverage 105, shared fixtures 38, season fold 65, scorebook innings 47.
- **`ops/diagnostics/player_matches_split.sql`** splits one player's matches played into batted / bowled only / fielded only / named only on the live database. NOT run against Shoalwater's data (the session that built this had no database access): the 30-match gap is the explanation the code gives and the fixture reproduces, not a measurement. Run it for Spinks to confirm.
- **Noticed, not fixed:** the CSFW converter stores keeper catches in `catches_wk` with `catches` blank (582 of 584 keeper rows in Shoalwater's 1992-2008 file) where the app treats `catches` as the total including keeper catches (`catches_non_wk = GREATEST(catches - catches_wk, 0)`). A keeper's headline catch total is understated and his outfield figure floors at 0. The converter should send `catches + wk_catches` and the archive be re-imported; that is a decision for the club.

## v9.102.6: A player who asks to be removed (Oct 2026)

A player asked BetterCricket (by email, as a formal privacy request) to remove his profile and photo. `players.is_public` already hid a player from the public roster, search, profile, leaderboards and records, but reading the code against it found four gaps, which the control run reproduced on the previous commit:

- **Stats tabs.** Only `GET /players/{id}` checked `is_public`; `/players/{id}/stats`, `/activity` and every other tab answered 200 for a hidden player. The router gate `_gate_junior_hidden_player` now 404s a hidden player for a public viewer on every route (club admin and Better staff still see the club whole).
- **Sitemap and share card.** `seo.sitemap` listed every player of an active club, and `og_preview._player_html` built a name-and-photo card for a hidden one. Both now skip `is_public = false`.
- **A club could switch it back.** A profile edit, a bulk profile import row saying "show" or a photo upload could undo a person's request. With `privacy_hidden_at` set, the PATCH returns 409, the import skips the field (also in its preview) and the photo upload returns 409.
- **Photo copies.** BetterIQ keeps its own `scouted_players.photo_data`, keyed on the Cricket Australia participant id (and `internal_player_id`). `hide_at_request` clears it with the player's own headshot and action photo.

Second pass (the owner saw him still showing, signed in as a club admin, on the build before this change was deployed): one person is one `players` row PER CLUB with the same CA participant id, so hiding one row left the others, and a row minted later (a club that joins, a fixture another club syncs) would have been public. `hide_at_request` now hides every sibling row and writes `player_privacy_suppressions`; `protect_new_player` reads it when sync (or a fill-in claim) mints a row. Cricket Australia is not asked anything: the suppression is ours. A signed-in club admin or Better staff sees hidden players by design, so check as a signed-out visitor (private window).

Design choices: a marker on the row rather than deleting it (a deleted player is re-created by the next sync, and his matches hang off the row, so the marker also answers "will he be reimported"); photos are deleted outright and `--restore` does not bring them back; the audit entry (`manual_edit_logs`, actions `privacy_hide` / `privacy_restore`) records what was removed and never the bytes; the club's own undo endpoint answers 400 "Unknown action" for it on purpose. `holdings()` lists every table with a foreign key to `players` (read from `pg_constraint`, so a table added later is included) plus the scouting copies, for the access half of a request.

Open decision (not done): his NAME still appears inside public scorecards, fall-of-wickets and dismissal text ("c Smith b Jones"), honours, awards and yearbooks. Those are the match record and the same lines are public on Cricket Australia; masking only the name field would leave the dismissal text, so it is a half job unless the club agrees to a wider rule.

Merge: `admin._merge_players_core` carries `privacy_hidden_*` from the removed row to the keeper (and clears the keeper's photos) before the removed row is deleted; `undo_merge` re-creates the removed row WITHOUT the marker, but the keeper stays hidden.

Also noticed, NOT fixed: `PATCH /players/{player_id}` (`rename_player`, `routers/players.py`) has no auth dependency in its signature, `main.py` includes the router with no dependencies, and nothing in `frontend/src` calls it. Anyone can rename any player. Needs a decision (delete it, or put `require_cap(MANAGE_PLAYERS)` and an org check on it).

**Verified against a real Postgres** (`backend/verification/verify_player_privacy.py`, 67 checks through FastAPI itself: the three-player fixture, the dry run writing nothing, the 404s on profile and two tabs, the sitemap, the share card, photos and scouting copy cleared, the control player untouched, hide twice, the 409s, sync resolving to the same row, a club admin still seeing the whole record, restore, and the DDL re-run and downgrade) **with a control run**: 10 fail on the previous commit (and 4 more, the new row for him at a club that joins later, with the sync hook removed) (stats and activity tabs 200, listed in the sitemap, share card built, headshot, action photo and scouting photo still stored). `verify_hide_juniors.py` still passes (67).



## Matches figure 202 against Cricket Australia's 197: "i" explainer on the header (v9.102.4, Oct 2026)

Reported off Jonathon Seen (ACC): BetterStats read 202 matches, the Cricket Australia app 197, with innings (132), runs (1,131) and average (13.46) identical.

- **Not a counting bug.** The club default (juniors hidden) is an active scope, so the header counts games we hold (`_scoped_games_played`); `?categories=all` gives CA's 197. Per season the difference sat in 2012/13 (+1), 2013/14 (+1), 2015/16 (+2) and 2017/18 with 2018/19 folded in (+1). Four of the five were found: completed games where he is listed did-not-bat with no batting, bowling or fielding row (including an intra-club Red v Black fixture). The fifth was not located (the public games list is capped at 100 per season). CA's career Matches leaves such named-only games out; we count them on purpose (`_scoped_games_played` docstring). Not renumbered, per the existing rule.
- **The real fault:** `MatchCoverageNote`, the headline note the notes say is drawn under the Matches figure, was exported but not rendered anywhere in the frontend, so `match_coverage` (`extra_scorecards: 5`) reached the browser and was never shown. Repo history here is shallow, so when it stopped rendering is not known.
- **Fix, per the owner's call:** only a small "i" beside the MATCHES label (`MatchCoverageInfo` in `components/MatchCoverage.jsx`, panel extracted to `CoverageExplainer`), no sentence beside the number. The panel gains a line that extra scorecards are often matches the player was named in without batting, bowling or fielding.
- **Verified** in Chromium with the API stubbed (`frontend/verification/verify_match_coverage_browser.mjs`, rewritten to the "i" shape). Control run on the previous commit fails the header checks (no "i", no explainer). Two filter-pill checks in the same file ("two enumerations are marked on the Analysis bar", "COMPETITIONS names the pick") fail on the previous commit as well, so they are not from this change and were left alone.
- **`ops/diagnostics/player_matches_vs_ca.sql`** lists one player's held games per season against CA's figure and names the games behind a gap. Not run against production from this session.


## An empty COMPLETED scorecard is not a match played (v9.102.5, Oct 2026)

Follow-up to the Seen 202 against 197 report above. The five extra games were all fixtures CA marks `COMPLETED` with no cricket on the scorecard: four with no innings and nobody recording anything, three of them carrying a result (WIN, WIN, WIN) and one none, plus a drawn game the investigation first mistook for a fifth (4.4 overs bowled, which CA DOES count: play had started). CA's season aggregate already leaves empty ones out, so the unscoped header was right and only the per-game counts were wrong.

- **Rule:** `looks_unplayed_sql` in `services/game_status.py`: status NULL or COMPLETED, no scored innings in `games.innings_totals`, no real batting row, no bowling spell. Folded into `not_played_game_sql` with the called-off statuses. Applied through `appearance_counts_as_match` (Formats, Competitions, grid, StatLab roster, match coverage, Records) and the raw status checks in `_scoped_games_played`, the season-by-season `played` CTE, `milestone_totals` and the sync missing-totals backfill. Owner's call: "nothing in a scorecard is not a game; a game that starts and is then abandoned counts".
- **An earlier draft also dropped a game whose recorded result "did not match" the play** (a draw after 4.4 overs). That was wrong and was removed: CA counts such a game.
- **Not covered:** the two `superseded_ddl.py` views (the re-sourced-season rollup and its `unplayed` subquery) keep the status-only rule. They are performance-tuned and the cost of the extra per-game checks could not be measured off production. They only matter for seasons an import re-sourced.
- **Verified** against a real Postgres: `backend/verification/verify_inferred_unplayed.py` (19 checks through the shipped routes: header, coverage, Formats, Competitions, grid, Milestones, Records Most Matches, plus per-scenario). Control run on the previous code reads 11 matches where 7 are right and fails on exactly the empty-scorecard games. Guards: a fully scored game with a named-only player, one innings recorded, a live game, an older scorecard with rows, a player who bowled in an otherwise empty game, a hand-typed game. 48 older verification harnesses gained the `games.innings_totals` ALTER the lifespan runs.

## v9.106.4: No admin escape for a person who asked to be removed (Oct 2026)

The owner opened the removed player's URL and still saw the profile. It was a cache in front of the backend (the frontend nginx caches no API route), but the check exposed that a signed-in club admin or Better staff could open the page by design, so "is it really gone" could not be answered from an admin session. `_gate_junior_hidden_player` now 404s every `/players/{id}/...` route for a row with `privacy_hidden_at`, for every viewer, except `_PRIVACY_MANAGEMENT_ROUTES` (matched on `(method, route template)` from `request.scope["route"]`). The admin profile card hides "View public profile" for them. Public-data screens that read these routes (the share card, the player comparison, the social post builder) therefore also stop working for such a player, which is intended: no new use of their data.

Noticed, not fixed: `GET /players/{player_id}/profile` is behind `require_cap(MANAGE_PLAYERS)` but loads the player by id with no check that it belongs to the caller's club, so an admin of one club can read another club's player's contact fields.

**Verified against a real Postgres** (`verify_player_privacy.py`, 97 checks) **with a control run**: reverting the gate fails 7 (an admin still opens the removed player's profile and stats).

## v9.106.5: The whole public site, not just the profile page (Oct 2026)

The owner asked whether there was "absolutely no way" the removed player could be found without an admin login. A new exposure audit (`backend/verification/audit_hidden_player_exposure.py`) called every one of 595 GET routes of the real app, signed out, over a seeded club with one player removed. Before the removal it found him in 15 routes (the control that the scanner can see him); after the removal and the profile gate it still found him in 8: `/games/{id}/scorecard`, `/players/{id}/teammates` and `/teammates/{id}`, `/statlab/query` (it filtered on junior-hiding ids only, so a club-hidden player leaked there too) and four `/yearbooks/{org}/{season}/stats/*` routes (`players`, `batting`, `grades` high-score name, `results` top batter). Fixing each route would have left the next route nobody remembered, and free text (a hand-typed honour board) cannot be found by id at all, so `privacy_scrub.PrivacyScrubMiddleware` scrubs every text GET response instead: the ids become the nil UUID, every written form of the name becomes "********", and a bare surname goes only when no other player holds it. After: 0 of 595 routes mention him. 21 routes error in the harness (they need raw-SQL tables it does not build: achievements, award-definitions, honours, yearbooks root, member portal, self-serve, videos, webinar, sitemap) and are NOT counted as safe; the middleware covers their text responses and a person should read each against real data.

Management exemption: only a request carrying an `Authorization` header to a `MANAGEMENT_PREFIXES` path is unscrubbed. Known gap: an unlisted signed-in management screen shows "********" for that one person.

Cost: a 30-second cached lookup per process, and no buffering at all while nobody is removed. The script clears the cache in its own process only, so a removal takes up to 30 seconds to reach the running backend.

**Verified against a real Postgres** (`verify_player_privacy.py`, 111 checks, including every name form, the id in two cases, valid JSON, content-length, CSV, a binary passed through, a large body, a token to a management route and to a public route, and the shared-surname rule). The audit's before-pass is the control for the after-pass: without the middleware the same audit reported 8 leaks.

### v9.106.5 follow-up: the replacement text and relatives (Oct 2026)

- The replacement is `********`, the redaction Cricket Australia already uses for a junior, so a removed player reads like one and the existing redaction handling (`looks_redacted`, IQ, merge tools) treats them the same. The owner wrote seven asterisks; the app's own string is eight.
- The owner pointed out the club has other Steenholdts and a line such as "c Steenholdt b Smith" must not hide a relative. The first version only held back the BARE surname; the initial form had the same hole (a Tom Steenholdt shares Trent's "T"). Each form is now classed full, initial or bare (`forms_by_kind`) and scrubbed site-wide only when no other non-removed player at any club could be meant (`_unambiguous`). On a match scorecard the ambiguous forms are resolved from the card itself (`scrub_card`): the removed person's id must be in it and no other name in it may share the surname (and initial); if Tom also played, "c T Steenholdt" is left alone. Cricket Australia writes keepers as "st †Surname" (bare), which is the case this protects.
- Residual risk, said plainly: where Trent and a relative with the same initial both played, a "c T Steenholdt" line stays visible, and a bare "Steenholdt" stays wherever a relative could be meant. That is the deliberate trade: never mask the wrong person.

**Verified against a real Postgres** (`verify_privacy_scrub_surnames.py`, 27 checks: Trent, Tom and Sam at one club; site-wide rule, five scorecard cases, through the middleware on the scorecard route and on another route, and the no-relatives case where everything is scrubbed; `verify_player_privacy.py`, 126 checks including twelve Cricket Australia dismissal formats; the exposure audit still 0 of 595 routes).



## Why the public stats pages were slow: JIT everywhere, and fourteen reads of one view (v9.102.12, Oct 2026)

Reported for Shoalwater Bay and then every club: the club page, a player page, the Leaderboard and Records all slow. Timed from outside against production (each call carries about 0.9s of network floor from the sandbox): Records 8 to 12s for six different clubs, upcoming milestones 5 to 11.6s, the batting leaderboard 2 to 4.5s (default scope), player `/stats` 3.5s, club summary 2.5s. Records for the CURRENT season, which returns 841 bytes, still took 5.5s, so the cost is per query and not per row of history. The live frontend was already v9.102.11, so the earlier fixes (JIT off in Records, the club-ids array) were deployed and had not been enough.

Reproduced locally (Postgres 16, about 400 MB against production's 370 MB: 60 clubs, 39k games, 700k batting rows, 6,000 manual and imported games with some paired, the migration-104 indexes, and the real `superseded_ddl` views, not the older migration definitions that `verification/_view_ddl.py` returns). Local timings are from a synthetic database on a sandbox box and show the shape, not production's exact plan.

- **JIT WAS ON EVERYWHERE EXCEPT RECORDS.** `get_records` was the only place that turned it off. One read of `v_effective_player_season_stats` for a club: 7.2s with JIT on, 0.66s off. Milestones for 150 players 22.4s on, 1.7s off. Batting leaderboard 11.6s on, 1.9s off. Production is Postgres 15 (JIT defaults on) and the September log had already seen 177 functions compiled per board. Fixed at the engine: `connect_args={"server_settings": {"jit": "off"}}` in `models/db.py`, a startup parameter so no pooled connection can lack it. Verified that `SHOW jit` reads `off` on the app's engine; the control reads `on`. Through each checkout's own engine on the local database: milestones for 150 players 16.4s to 1.5s, batting leaderboard 10.7s to 2.0s.
- **THE UNFILTERED RECORD BOOK READ THE SEASON-TOTALS VIEW FOURTEEN TIMES**, about 0.7 to 1s each once the manual-game roll-up is in the view: a flat 12 to 13s whatever the club's size. `get_records` now copies the club's rows out of the view once into a temp table `_club_pss` (same bound player-id array as before) and the fourteen boards read the copy. Lazy: `q` creates it on the first statement that names it, so a request that never reads it pays nothing. `DROP TABLE IF EXISTS` before create and after the boards, because a temp table lives on a pooled connection. Local, both checkouts on the same database: unfiltered Records 12.3 to 12.8s before, 2.7s after; payloads identical on five request shapes against the previous commit. A Records request with an active scope is unchanged (13.5 to 14s).
- **Verified** (`backend/verification/verify_club_pss_and_jit.py`, 20 checks through the shipped route over the real view DDL): control run on the previous commit fails exactly the JIT check and the "view read once" pair (14 reads, 0 copy reads) and does not crash; `--write-golden` on the control and `--golden` on the new commit prove the boards are unchanged. The temp-table lifecycle checks (dropped, reusable, stale one replaced) cannot fail on the control, which creates none.

### NOT done: Records with a grade scope active (what most clubs open) is still about 7 to 12s locally

An active category, format or competition scope sends the boards to the per-innings views (`use_game_level`), which skip the season-totals copy entirely, so this fix does not help that path. Shoalwater's default scope excludes juniors, so its Records page is on this path. Measured locally (scoped request, JIT already off by Records itself):

- Each board scans every batting, bowling and fielding row on the platform and hash-joins to the club's 150 players, about 0.5 to 1.3s per board. `matches_played_rows` and `most_matches` (the four-way `_appearances_sql` union) are the worst at about 1.3s each.
- **The views write the paired-duplicate rule as `LEFT JOIN manual_games pm ... WHERE pm.id IS NULL`** (`superseded_ddl._SYNCED_SOURCE_JOIN` and `v_effective_games`). Postgres 15 and 16 do not turn that into an anti-join here (`pm.id` is not in the join clause), so the planner assumes the default 0.5% of rows survive: estimated 1 to 22 rows where 14,000 arrive, and it picks nested loops over a Materialize of `v_effective_games`. `WHERE NOT EXISTS (SELECT 1 FROM manual_games pm WHERE pm.superseded_by_game_id = t.game_id AND pm.pair_prefers_import)` is the same rule (the pair column is unique) and is costed correctly.
- **A bound player-id array on the per-innings boards, tried ALONE, made them far worse**: `top_career_runs` scoped went from 0.8s to over 20s (statement timeout) because of that estimate. Do not ship the array without the view rewrite.
- **Both together** (NOT EXISTS in `v_effective_games` and the six per-innings views, plus `bi.player_id` / `bs.player_id` / `<alias>.player_id = ANY(CAST(:club_player_ids AS uuid[]))` in `_bat_where`, `_bowl_where`, their `_ng` twins and each arm of `_appearances_sql`): scoped request 13.7s to 6.9s locally. The NOT EXISTS rewrite alone: 13.7s to 9.9s. What stays slow is the four-way appearances union (`matches_played_rows`, `most_matches`) and `top_allrounders`, `most_seasons`.
- **Why it was not shipped here:** the result depends on the planner's estimates and the only database to test on is synthetic. Run it against production first: `EXPLAIN (ANALYZE, BUFFERS)` of `top_career_runs` with an active scope, before and after the view rewrite, via `ops/diagnostics/`. A club admin can also load `/api/records/<org>?debug_timing=1` for the per-query breakdown.
- Other leads: `get_records` could cache an unfiltered or default-scope payload on the club's last successful sync (open since the September timing work), and the `appearance_counts_as_match` predicate on the `game_appearances` arm is the likeliest cost inside the union.
- Also seen while looking: `/sitemap.xml` is 15 MB.


## Leaderboard grade toggles counted matches batted; StatLab missed a renamed grade (v9.102.13, Oct 2026)

Reported by Shoalwater Bay: StatLab's A, B and C grade figures differ from the Club Leaderboard when A grade, B grade and so on are toggled, "similar to R Spinks: 435 matches on Records vs 465 on his profile". Two separate causes, both reproduced before the fix.

- **The Leaderboard's picked-grade branches still counted their own per-innings rows.** v9.62.2 fixed M on the all-grades and category-scoped boards (`_matches_played_cte`) and listed "the grade-scoped, finals-only and captain-only branches" as noticed, not fixed. This is the grade-scoped half. Batting, bowling and fielding, by grade name and by grade id, read `COUNT(DISTINCT game_id)` over the board's rows: matches batted, bowled or fielded in. The miniature Spinks read 11 on the all-grades board and in StatLab, and 6 batting, 7 bowling, 7 fielding under B grade.
- **Fix:** `aggregations._grade_matches_played` builds the existing `_matches_played_cte` narrowed to the picked grade (by name through `_GRADE_MATCH`, so merged and renamed grades follow; by id for `grade_id`). The branch's own count stays as a `GREATEST` floor, so the change can only raise a figure. A season filter and the Grade Type / Match Type scope apply as before. Import residual games are still added on top. Finals-only and captain-only keep their own counts, as the all-grades finals and captain boards do ("finals batted in", "matches as captain"): a grade pick must not change what a view means.
- **StatLab's Grade picker sends the display name, and the filter compared only the canonical name.** The picker is fed by `/organisations/{org}/grades`, which lists each grade under `COALESCE(display_name_override, merged canonical name, name)`. `COALESCE(am.canonical_name, gr.name) = :value` therefore matched nothing for a grade the club had renamed ("B grade" shown as "Premier"): no rows, on every target. `_GRADE_NAME_MATCH_SQL` now accepts either spelling for both `grade_name` and `grade_names` (the canonical name is what a report saved earlier carries), and `_residual_grade_match` also matches `rg.display_name_override`, so imported history follows the rename.
- **Whether Shoalwater has renamed grades is not known from here.** The matches difference needs no rename, and is the one the report describes. If their A, B and C grade are still different after this, check Manage Grades for display names and compare the same player on both screens with `ops/diagnostics/player_matches_split.sql`.
- **Found while testing, fixed in the same release:** on the previous commit the Leaderboard 500'd (`missing FROM-clause entry for table "it"`) on batting, bowling and fielding when a grade was picked together with Finals only or Captain only. Those branches skip the import join (`include_import` false, and the grade-id branch when no import grade name resolves) but their SELECT still read `it.*` (and `ib.*` on bowling). They now join a same-shaped stand-in with no rows (`_NO_IMPORT_*_CTE`), so every figure is the scorecards' own.
- **Verified against a real Postgres** (`backend/verification/verify_leaderboard_grade_matches.py`, 32 checks through the shipped Leaderboard route bodies and `statlab.run_query`: Spinks in miniature on the synced and manual tables, a second season merged into B grade, a rename, the control who always bats unmoved, a junior grade, a season filter) **with a control run**: 16 fail on the previous commit, reporting 6 matches where 11 were played, no rows for the renamed grade, and the finals and captain views crashing. Neighbours unchanged: records matches played 27, StatLab player filter 17, rate coverage 105 and 45, records timing 47, stats by competition 136, match coverage 66, hide juniors 67, junior residual scope 24, season fold 65.


## Records under an active scope: the club's innings read once (v9.102.14, Oct 2026)

Closes the "NOT done" section of the v9.102.12 note. Local database of production's size (60 clubs, 39k games, 700k batting rows, 6,000 manual and imported games with pairs, the migration-104 indexes, the real `superseded_ddl` views). Timings are the whole `get_records` route body, previous commit against this one, same data:

| request | before | after |
|---|---|---|
| unfiltered | 2.5s | 1.8s |
| format scope (the shape of any club that hides juniors) | 11.6s | 1.4s |
| grade by name | 4.8s | 0.9s |
| grade by name + format | 8.6s | 0.8s |
| one season + format | 9.0s | 1.2s |
| captain only | 3.2s | 1.2s |

- **WHAT WAS SLOW.** Under an active category, format or competition scope `use_game_level` is true and the boards read `v_effective_batting_innings`, `_bowling_spells`, `_fielding_stats` and `v_effective_games`. Each read scanned every innings row on the platform and hash-joined to the club's 150 players: 0.5 to 1.5s a board, twenty boards. The four-way `_appearances_sql` union (`most_matches`, `matches_played_rows`) was worst at about 1.5s each.
- **WHAT DID NOT WORK, in the order tried.** (1) Dropping the three redundant `EXISTS` probes from the `game_appearances` arm of the union: no change. (2) A bound `player_id = ANY(...)` on the per-innings boards alone: `top_career_runs` scoped went 0.8s to over 20s, because the views write the paired-duplicate test as `LEFT JOIN manual_games pm ... WHERE pm.id IS NULL`, which PG15/16 cost at the default 0.5% of rows (an estimate of 1 to 22 rows where 14,000 arrive), so it picked nested loops over a Materialize of the games view. (3) `NOT EXISTS` in the views plus the array: scoped 13.7s to 6.9s, still plan-dependent. None of these was shipped.
- **WHAT SHIPPED.** `get_records` copies the club's rows out of each view ONCE into temp tables with the same bound player-id array: `_club_bi`, `_club_bs`, `_club_fs`, `_club_ga` (appearances), and `_club_games` (the games those rows are in, selected with `id = ANY(ARRAY(SELECT game_id FROM ...))`, never `IN (SELECT ...)`). The five are built lazily by `q` on the first statement that names one (about 0.2s) and `ANALYZE`d so the boards are planned on real counts. The pairing, washout and shared-fixture rules still live only in the views; the copy is a snapshot of what they return for these players. Boards that read the partnership, team or milestone views, and the plain `game_appearances` captain joins, are untouched.
- **NESTED LOOPS ARE OFF FOR THE STATEMENTS THAT READ THE COPIES.** Even on analysed copies the games filter (three ORs and a stack of `= ANY(array)` tests) is costed at about a hundredth of the rows it returns, and the `game_appearances` arm was joined as a nested loop: 18 million comparisons, 6.6s for one board. `SET LOCAL enable_nestloop = off` before such a statement and `on` after, in `q`, so the season-totals view, the partnership and team boards keep the default planner they were tuned under. Only small copies and reference tables are joined there.
- **Verified** (`verify_club_pss_and_jit.py`, now 39 checks over a seed with a shared fixture owned by the other club's season, a paired import preferred over its synced twin, a called-off game with a bare roster row, a roster-only game, a fielding-only player and an opponent's batter in our game): the control run on the previous commit fails exactly the nine new-behaviour checks (no board reads a view directly, copies built once, nested loops toggled, stale copy replaced) and none of the expectations about what counts as a match; payloads are identical on eight request shapes. On the 60-club database the control and new boards agree on every figure for eight request shapes; the only differences are which tied rows fall at a `LIMIT` (most ducks on one duck, economy 3.6 for every bowler), and the control differs from itself on none of them. The ten existing suites that call `get_records` give identical results before and after.
- **NOT done:** `get_records_milestones` (`/records/{org}/milestones`, line ~1785 on) reads the same three views joined to games per player and was not touched. The views' `LEFT JOIN ... IS NULL` anti-join is still costed wrongly for every other reader (`aggregations.py`, StatLab, scorecards); `NOT EXISTS` is the same rule and costed correctly, and is worth doing for those separately, with their own plans checked. `club_pss` (0.6 to 1s, the view's manual-game roll-up) is now the largest cost in an unfiltered Records request. Nothing is cached yet.


## Oct 2026: the Players page is a roster, not a leaderboard (v9.106.2)

**Reported at Applecross.** Three players who had played 1, 4 and 12 games sat in the Players list with every figure a dash (J Elson also showed `0 WKTS` and `0/5`).

**Root cause.** `Players.jsx` builds its rows from `/leaderboard/batting` and `/leaderboard/bowling`. A board's minimum (`stats_min_rate_innings` / `stats_min_rate_spells`, rate rule 4) is a `WHERE`/`HAVING` on covered innings, so a player under the bar is dropped from the board, not only from the rate column. The page sent no minimum, so the club's own bar applied and removed them. Separately, M read only `b.games`, so a bowler who never batted showed `—` even with a bowling row (J Elson).

**Fix.** The page sends `min_rate_innings=0` and `min_rate_spells=0` (an explicit 0 is a real answer, rate rule 4). M is the larger of the batting and bowling `games` (both are matches played). The Leaderboard page is unchanged: there the bar is meant to drop people.

**Not covered.** A player who played but neither batted nor bowled in scope (and has no import residual) is still on neither board and reads as dashes. Under any active grade scope the boards are scorecard-built (rule 28), so a season CA counted but the club holds no scorecards for is also absent. If Applecross has no minimum set, those are the next suspects.

**Proof.** `frontend/scripts/verify-players-page.mjs` drives the production build in Chromium with the API stubbed so it drops players under a bar of 3 when `min_rate_innings` is omitted, as the server does. It asserts the two requests carry 0, the cards read M 1 / 4 / 12, and there is no overflow at 390px. Control run on the previous page: 5 of 9 checks fail and the cards match the report (dashes for Brad and Samual, `—` for J Elson's M).

## Oct 2026: CA's season total is not dropped when the club holds no scorecards (v9.106.3)

**Reported at Applecross (Brad Ethell).** CA shows 4 games, 4 innings, 35 runs and 2 catches for a 2005/06 10th Grade season. The profile read 0 on everything and the Players list showed dashes. `?categories=all` read 4. The by-grade grid already showed the 4.

**Root cause.** The default Grade Type lens (any club with a junior grade whose default leaves juniors out, so almost every club) makes `_scoped(scope)` true, and the profile and boards switch from CA's season totals to scorecards (rule 28). `_RESIDUAL_SOURCES` adds back imports and hand-typed adjustments, but the `api` row (CA's season total, grade NULL) was not on it: its comment assumed it always doubles scorecards. For a season with no scorecards it is the only record there is, so summary-only seasons (a club with only summary figures, or seasons before its scorecards) read zero. It dates from the lens itself; before it, the unscoped path read the total.

**Fix.** `services/summary_only_seasons.py` is the one definition, used by `_career_residuals`, `_season_by_season_scoped`, `_residual_totals_cte` (all leaderboards, so the Players list) and `milestone_totals._scoped`. A player-year's `api` row comes back when: the player has no in-scope scorecard that calendar year (`held_years`, by year not season id, so a shared fixture's other-club season counts); none of CA's grades for that player and season is out of scope (a season split across an excluded and an included grade cannot be divided, so it stays out); the row is not CA's pre-migration bundle (over 60 matches; it has no row to sit in on the scoped table); the season has a year; and the aggregate scope clause passes (a category keeps an ungraded row, a match type drops it, since a total has no format). The profile figures keep CA's own fifties, overs and so on because the whole row comes back, not the per-grade cells.

**Cost.** `_residual_totals_cte` now binds `club_player_ids` (`= ANY(CAST(:x AS uuid[]))`, never `IN (SELECT ...)`) and `org_id`, and builds a `held_years` CTE over the club's in-scope games. That also narrows the old residual read, which had no player filter. Every caller of `_residual_totals_cte` must bind `club_player_ids` first (`_club_player_ids`). No timings against a production-sized club were taken: check the Players page and a leaderboard on the largest club after deploy.

**Not covered.** CA's pre-migration bundle under the lens (as before). A season split across an excluded and an included grade with no scorecards (needs the per-grade cells, which lack fifties and overs). A year in which the club holds some scorecards for the player but fewer than CA's total (the scorecards stand, as before). The scoped fielding board and StatLab residual CTEs still do not add summary-only seasons back.

**Proof.** `verify_summary_only_seasons.py` (20 checks) on the real view stack. Control run on the previous `aggregations.py`: Brad 0/0/0, the summary-only club 0, the season table 0, the board 0, career batting and fielding 0. Unchanged on both: junior-only and split seasons stay out, a covered year adds nothing, bundle stays out. `verify_player_season_fold.py` expectations updated (its scoped table now includes a summary-only 2019/20 season, 17 innings and 731 runs); `verify_milestone_figures.py` caught the milestone scan disagreeing with the profile until it shared the definition. Also green: junior residual scope, rate coverage, retired not out, shared fixture stats, hide juniors, leaderboard grade matches.

## v9.106.13: BetterSocials and the other modules (Oct 2026)

The owner sent three BetterSocials posts (Final Score, Result, Man of the Match) that still named a removed player, and asked that ALL modules honour the block. Three separate causes, found by reading where each post gets its data:

- **The exemption never fired.** `privacy_scrub._is_management` looked for an `Authorization` header, but sign-in is by the `bs_session` cookie (`routers/auth.get_current_user` reads `request.cookies`). Every signed-in request was therefore treated as signed out and scrubbed, including the club's own admin screens (his id became the nil UUID, so editing his record would have hit a dead id). It now reads the cookie and checks the JWT signature (no DB hit); an Authorization header alone does not count. The first draft of the fix imported `settings` from the wrong module and would have failed silently into "not a session"; the suite builds a real token to prove it.
- **BetterSocials is publishing, not management.** Its data comes from `/admin/social/*`, under the `/admin` management prefix, so it was exempt. Publishing is now its own mode: `/admin/social/*` always, plus any request with `X-Publishing: 1` (sent by `AdminSocialPost` through `setPublishingContext`, which covers the roster and selection reads that screen makes). The social payloads hold names as separate `first`/`last`/`short` fields next to `pid`/`guid`; with relatives at the club the text rules correctly refuse to scrub a bare "Steenholdt", which left "Trent" + "Steenholdt" intact. `Scrubber.structural` matches a record by id and blanks its name fields; in publishing mode it drops the record from lists (POTM, Team of the Week, debuts, roster), and keeps it masked on `/admin/social/scorecard/*` so the totals still add up.
- **The card reader missed the split form.** `scrub_card` decided whether a relative was in the match from keys ending in `name`, so with `first`/`last`/`short` it saw nobody and scrubbed Tom's "T. STEENHOLDT". `_walk_name_values` now joins `first`+`last` and reads `short`/`full`.
- **BetterIQ and BetterScout** show OTHER clubs' players (the opposition, a scouted card), so the "it is the club's own record" reason for the exemption does not hold; `/iq` and `/scout` are no longer exempt. The club's own analysis of its own removed player reads "********" there.

Other modules checked: public voting, fantasy, net check-in, lineups, yearbooks, honours (all public prefixes, scrubbed for everyone, masked rows stay in place); selection, availability, fees, Directory, families (the club's own record, exempt with a session); outbound email senders in the code are sales and invoicing only, none names a player. NOT done, a decision: BetterComms audiences still include a removed person's contact row if the club holds one, so a club email can reach them. Posts already made and shared are copies outside the system and need deleting where posted.

**Verified against a real Postgres** (`verify_privacy_scrub_surnames.py` 41 checks, `verify_player_privacy.py` 128, exposure audit still 0 of 601 routes) and **in Chromium** (`verify_publishing_header_browser.mjs`: every player-data request the builder makes carries the header, the Players screen does not), each with a control that fails without the change.

## v9.106.20: The evidence PDF (Oct 2026)

The owner wanted something to send the removed person: every match he is recorded in as a clickable link, so he can see how the scorecard now renders and that his profile says "not found", with no financial information. `services/privacy_evidence.py` gathers the matches (synced and manual games through his appearances, innings, spells and fielding), builds the full public URLs (`/games/{id}`, `/players/{id}`, and the same as data under `/api/`), optionally opens each one live and records the result, and renders one set of wording to both HTML and a PDF (`fpdf2`, built-in Latin-1 fonts, a name with another script cannot break it). The links are real PDF link annotations, checked with pypdf. `--evidence` writes to stdout so it can be redirected from `docker compose exec -T`.

Decisions: nothing financial appears, including the fact that a fee record exists (the owner's instruction; the legal duty to answer an access request is separate and is answered in the letter, not this document). No email, phone, date of birth or address either. The live check only counts a profile as passing when the body says "Player not found", because the first draft accepted any 404 and a mistyped address passes that. The check's "name appears" test uses full-name forms only, so a relative's "T Steenholdt" is never called a leak. A site the server cannot reach reads "Not checked", never a pass. Copy avoids the word "feeds" for the same reason the test scans for financial words.

Also: `--report` now reports `email_blocked: null` with a note when the person has no address on record (it said `false`, which read as "not protected").

**Verified against a real Postgres** (`verify_privacy_evidence.py`, 30 checks through the real app: three matches listed with full URLs, a control that the live check reports the name and id BEFORE the removal and passes AFTER, an unreachable site, HTML links, PDF link annotations, no financial wording or fee-record email, an unusual name, the command's output). The rendered PDF was looked at.

## v9.106.21: What contact details do we hold? (Oct 2026)

The owner wanted to confirm to the removed person that neither BetterCricket nor the club holds an email, phone, date of birth or address for him. The earlier `--report` could only say email: it showed no address on his player, fee-member or contact rows, but the fee-member row also has `mobile` and `notes` that nobody had looked at, and a "no" from a check that only looks at some places is not a confirmation. `player_privacy.contact_audit` walks every table with a foreign key to the person, everything hanging off their fee-member and family rows, and their account, and for each text or date column named like a contact detail says whether a row of theirs has a value. It prints yes or no and the table and column, never the value. Notes-like columns are listed apart, to be read by a person.

What it cannot say: it sees this database only. Applecross's own registration forms and spreadsheets, Play-Cricket, PlayHQ and Cricket Australia hold their own records, and the result says so; the club and those bodies have to be asked.

Also recorded for the reply: his request asks for "all personal information" (access) but does not mention fees, membership or payments by name, so he has not asked about them specifically. A full access answer still covers them, or says who holds them. That is a legal call for the owner and their adviser.

**Verified against a real Postgres** (`verify_privacy_evidence.py`, now 40 checks: an email, a mobile and a date of birth are found and named by table and column, address and emergency contact read False as the control that it can say no, a note is listed apart, no value is ever printed, a person with nothing reads all False, the command outputs JSON).


### v9.106.23: Awards CSV import with CR-only line endings (Shoalwater Bay)

A club saved its awards CSV from Excel for Mac, which writes a bare carriage return between rows. `routers/achievements._parse_csv` fed the text to `csv.DictReader(io.StringIO(text))`, whose default `newline='\n'` leaves the CRs in place, so the csv module raised `_csv.Error: new-line character seen in unquoted field`. It was uncaught, FastAPI returned the plain-text body "Internal Server Error", and `api.importAchievements` did `r.json()` on it: "Unexpected token 'I', "Internal S"... is not valid JSON". Fix: `io.StringIO(text, newline=None)` (universal newlines), a cp1252 fallback for Windows Excel files, a 400 with a readable message on a `csv.Error`, and `importAchievements` now reads the body as text and throws the server's `detail` or a plain sentence. Control: the old `_parse_csv` raises on the club's file, the new one reads all 579 rows; CRLF, LF, cp1252 and a quoted multi-line cell also read. Note the same club's workbook was a wide grid (season rows by role columns, several sheets), which this importer cannot read; it was unpivoted by script into the flat template. A repeated identical row inside one file is not caught as a duplicate (`_is_duplicate` only compares against rows already in the database), so a person listed twice in one season and role imports twice.


### v9.106.29: Grade filter on the public player profile

Ask: on a player's public profile, a Grade filter that picks its grades from the Manage Grades function.

**What "the Manage Grades function" means in code.** The public picker already existed on the Leaderboard: `GET /organisations/{org}/grades` lists each grade under its display name (the club's `display_name_override`, else the merge's canonical name, else the grade's own), drops grades the club keeps private (`is_public`) and a hidden-junior club's junior grades, and folds merged names together. The profile reads that same endpoint (`api.getOrgGrades(orgId, seasonId)`), so the two pickers cannot disagree. The one thing it did not carry was the club's reading order (Manage Grades, Order), so the response now adds `display_order` per entry (`aggregations._org_grade_display_orders`, the same lookup the matches grid uses). Additive: `name` and the server's order are unchanged, and the profile sorts placed grades first, then the rest in the server's order. A club with fewer than two grades gets no control (a filter that can only say "everything").

**A fourth axis on `GradeScope`, not a new query.** `resolve_scope(..., grades=)` (and `resolve_scope_for_player`) take grade NAMES and resolve them once, in Python, to grade ids (`_resolve_picked_grades`): the picked value is matched as a display name (rename) or a canonical name (a saved link), through the club's merges and `grade_key` (sponsor suffix off, lowercased), against `club_grade_rows`, so a shared fixture sitting in the other club's grade row is found too. `clause()` appends `grade_clause(column)` for every `kind`, the same way it appends the competition clause: `column = ANY(:param)` over a bound array, an INCLUSION with no `IS NULL` tolerance (a grade-less hand-typed game and a residual with no grade drop out), and `AND FALSE` when no picked name is one of this club's. `active` includes it, so every caller that gates the switch to per-game sources on `scope.active` does it for free; `bind`, `formats_only` and `as_meta` carry it. `games._fetch_manual_games_as_list` needed its own branch beside the competition one, because it filters the ORM query, not SQL text. The wire form is a REPEATED `?grades=` (a grade can be called "Division 1, North"); `normalise_grade_names` never comma-splits and treats `all` as no filter.

**A picked grade beats the CATEGORY half.** Someone who picks "Under 14s" wants the juniors, so `resolve_scope` builds no category exclusion when a grade is picked (a hidden-junior club's `hidden_grade_ids` still stay out). Format and competition stay. `resolve_scope_for_player` only widens on `category_active`, so a pick never widens either.

**Not reached, on purpose.** Milestones, Formats and Competitions stay whole-career or whole-list; `FilterReach` now names the Grade filter in their notes. The Leaderboard, Records and StatLab keep their own grade pickers.

**Also found.** The aux-fetch effect on the profile listed `[playerId, data?.player, catParam, fmtParam]` and left `compParam` out of its dependencies, though the key it dedupes on included it; added with the grade.

**Verified.** `verify_player_grade_filter.py` (29 checks, real Postgres, the shipped route bodies on the Spinks fixture plus a renamed grade, a merged-in season, a shared fixture in the other club's grade row, a hand-typed game in the grade and one with none, and a junior game for a player with senior games). Control run against the previous commit: the pick is ignored and the grade checks fail (1359 runs for every pick), without crashing. `verify_player_grade_filter_browser.mjs` (25 checks in Chromium, API stubbed): the exact `grades=` on the stats, by-grade, by-position, dismissals, seasons, team-breakdown, captain-stats, by-venue and by-opposition requests, a comma name sent as one value, the season refetching the list, no control for a one-grade club, the reach note, no horizontal scroll at 390px. Control against the previous frontend: 19 of 25 fail, no crash. Also re-run clean: `verify_leaderboard_grade_matches`, `verify_stats_by_competition`, `verify_hide_juniors`, `verify_junior_residual_scope`, `verify_milestone_figures`, `verify_match_coverage`.

**Not done.** Imported residuals that carry only a `grade_label` (no `grade_id`) drop out of a picked grade, as they do under a competition. The profile header MATCHES figure and its "i" note read `match_coverage`, which takes no scope, so they stay the unscoped career figure under a grade pick (as they do under a competition).

### v9.106.30: A club chooses its run and wicket milestone increments

Asked for on the Milestones screen: runs were fixed at 500 then every 1,000 and wickets at 50 then every 100. A club can now pick runs every 250, 500 or 1,000 and wickets every 25, 50 or 100.

`services/milestone_rules.py` gained a `Scheme` (runs_step, wickets_step) and every function takes an optional one. The default scheme is byte-identical to the old rules (checked against the previous file over every type and a few thousand values). The default carries an extra first rung, 500 runs and 50 wickets; any other step is a plain multiple. The in-reach window follows the threshold, not the step: runs 50 below 1,000 and 100 from there, wickets 5 below 100 and 10 from there, which equals the old windows at every default threshold. Two nullable columns on `organisations` (migration 321, `services/milestone_scheme_ddl.py`, mirrored in the lifespan). NULL or a value that is not offered reads as the default.

Wired through: `milestone_scan` (career and grade scans, so the dashboard, Records, admin report and notifications agree), `sync._compute_milestones`, the three stored-row readers (admin report, Records, player profile, notification scan), BetterIQ's next milestone, and `get_recently_achieved_milestones_for_org`, which keeps its own wider fixed lists for a default club and uses the club's step otherwise. `PUT /club-admin/milestones/scheme` needs `manage_milestones`; an unsent key leaves that step alone, an explicit null clears it, a value not offered is a 422. The setting is committed before the audit write so a failed audit cannot undo it.

The trap: a plain `_compute_milestones` dates a new rung today when the player has played in the last 21 days, and the notification scan emails that. A veteran past 1,000 runs who played last week would have been told he "just reached" 250 and 750. The scheme change calls it with `catch_up=True`, which writes every addition undated; the verification includes the control that a plain run does date the rung. Stored rows a scheme does not use stay (hidden by `is_displayable`) and come back if the club picks that step again.

**Verified** against a real Postgres through the shipped route bodies (`verify_milestone_scheme.py`, 37 checks: default unchanged, three surfaces agree on 250 and on wickets 25, another club untouched, unsent key, explicit null, refusals, catch-up undated, going back hides without deleting). Control run with `load_scheme` forced to the default: 12 checks fail and none crash. `verify_upcoming_milestones.py` (24) and `verify_milestone_figures.py` (81) still pass. UI in Chromium with the API stubbed (`verify_milestone_scheme_browser.mjs`, 22 checks: exact PUT bodies, re-read after save, disabled without the permission, refusal shown, 390px no sideways scroll).

Not covered: BetterScout milestones (no club; default). The Records page's grade-scoped view uses the club's scheme for grade runs and wickets but the grade picker has no copy about increments.


### v9.106.31: Club home page took about 30 seconds (Summer Hill)

Reported: `/summer-hill-cricket-club` took almost 30s. The HTML shell was 1.5s; the dashboard's opening `GET /leaderboard/batting?limit=5` and `/bowling` took 27 to 30s each (no season, no categories, so the club-default scoped all-seasons branch). Bisected by parameter from outside: `categories=all` 3.2s, one season 3.7 to 4.4s, `finals_only` 1.5s, `categories=senior` and the bare call 28s. The fielding board was the same, so the shared piece was the cause, not one board.

`explain_leaderboard.py` (read only, EXPLAIN ANALYZE of the route's own statement with its bound parameters) on the server: planning 20ms, execution 43.3s under ANALYZE (27.8s plain), bowling 42.4s (26.5s plain). 41.5s of it was `SubPlan 31`, the correlated `NOT EXISTS (SELECT 1 FROM held_years ...)` inside `summary_only_seasons_clause` (added v9.106.3, 2026-10-04). Postgres inlined the CTE, so `held_years` (bat, bowl, field and appearance views unioned over `held_games`) was rebuilt for each of 4,510 `v_effective_player_season_stats` rows at about 9ms, with 24.8 million buffer hits. The `IN (SELECT id FROM held_games)` filters inside it ran as nested loops against a CTE Scan re-read 165,087 times because the planner thought `held_games` had 2 rows (it has about 1,090). My first guess, `_matches_played_cte`, was wrong: it was a small part of the plan.

Fix, in `services/summary_only_seasons.py` only: `held_games` and `held_years` are `AS MATERIALIZED`; the game filter is `= ANY(ARRAY(SELECT id FROM held_games))` (an InitPlan used as a bound array, rule 11); `held_years` drops NULL years; the clause reads it with an uncorrelated `(player_id, year) NOT IN (SELECT ...)` so it hashes. Materialising alone left a CTE Scan per season row (3.8s on the synthetic set), so the NOT IN change is needed too. The profile (`_career_residuals`, `_season_by_season_scoped`) and `milestone_totals` share the helper and get the same shape.

Verified on a local Postgres 16 with a synthetic club (16,000 games, about 1,330 of the club's, 4,000 players, 4,800 player-season rows, three NULL-year seasons): old shape 6.5s, MATERIALIZED plus array only 3.8s, with the NOT IN 0.15s; all three return identical rows (same md5). The clause keeps 493,443 of 658,800 runs, so the equality check can fail, and the variant without the NULL-year filter returns a different answer. Not yet measured on production data: re-run `explain_leaderboard.py` on the server after deploy and compare with the 27.8s and 26.5s control.

## v9.106.34: Life Members on the cricket Honour Board

Shoalwater Bay CC reported that Life Membership showed on a player's profile (Darren Hind, 2003/04) but the Stats > Honour Board page had no Life Membership entry. Cause: `services/honours.office_bearer_boards` only read `player_achievements.category = 'Office Bearer'`, and the page's own text says boards are built from Office Bearer awards. Their import (`SBCC_Achievements_ready.csv`) had 21 Life Membership rows (category `Life Membership`, subcategory `Club`) and they were stored correctly; they were simply never read by that page.

Fix: `office_bearer_boards(db, org_id, *, include_life_members=False)` reads the Life Membership category as well when asked and returns one more group, "Life Members" (last in `_GROUP_ORDER`), with one board named after the award (a club's `display_name` rename is applied). The group is fixed rather than taken from the subcategory, because Life Membership has no role types ("Club", "ACC" are only import labels). The cricket route `routers/honours.py` passes `include_life_members=True`; the football route does not, so football output is unchanged. `pages/HonourBoard.jsx` titles that board's year column "Awarded" and drops the Seasons column (always 1).

Verified on a local Postgres 16 loaded with the club's CSV: the previous code returns four groups and no Life Members (control); the default call is identical to the previous output; the cricket call adds 21 people, newest first, Darren Hind at 2003, nothing from another club, and Office Bearer boards unchanged; a rename is honoured. In Chromium with the API stubbed: the rail and the phone dropdown both list Life Members, the header reads Awarded, President still shows Years and Seasons, no horizontal overflow at 390px.

Not done: football's Honour Board still has no Life Members board (it shows life membership on the player profile only). Life Memberships recorded without a season sort last with no year.

## v9.109.6: a club chooses the order of its Honour Board (migration 324)

Asked for by Shoalwater Bay: Life Members above the Executive Committee, and Allan Godfrey (the founder, recorded in a later season than another life member) as the first name. Built as a per-club setting rather than a new global default, because every other club keeps today's order until it saves a change.

- **Storage.** `organisations.honour_board_layout` (JSONB, NULL = standard order), DDL once in `services/honour_layout_ddl.py`, run by alembic 324 and the lifespan mirror. Shape: `groups` (order), `roles` (per group), `holders` (per group and role: `sort` of `newest|oldest|manual` plus `order`, a list of person keys). `services/honour_layout.clean_layout` is the only reader of the stored value and is idempotent, so a half-written value cannot break the public page.
- **Applying it.** `services/honours.office_bearer_boards(layout=None)`. A group or role the layout names goes first, in its order; everything else keeps the standard order after it. Under `newest` and `oldest` the club's own order only breaks a tie between people on the same season; `manual` is the club's order outright with unplaced people after, newest first. A person with no season is last under both season orders. Each holder now carries `key`, each board `sort`. The football route passes no layout and is unchanged.
- **Routes.** `GET` and `PUT /club-admin/honour-board-layout`, both behind `MANAGE_AWARDS`. PUT replaces the whole layout; an empty body resets it to NULL. The public `/honours/{org}/office-bearers` reads the layout.
- **Screen.** Award Types has a second tab, Honour Board order (`?tab=honour-order`), `pages/admin/HonourBoardOrder.jsx`: arrow buttons (no drag, for phones), a sort switch per role, and only people who share a season can swap under the two season orders. Save sends only boards the club touched or already had saved. The public page adds "oldest first" or "in the club's order" beside the count when a club chose one.
- **Found in verification.** Setting a JSONB column to Python None stores JSON `null`, not SQL NULL; the reset uses `sqlalchemy.null()`.
- **Not done.** The public website's own Honours page (`/website/honours`) has its own ordering and is unchanged. A player merge changes a person's key, so a manual order that named them falls back to default for that person.

Verified on a local Postgres 16: 48 checks in `backend/verification/verify_honour_board_layout.py`; the control (the previous commit) fails 18 of 27 on exactly the new behaviour while its standard-order checks pass, which also shows the default order is unchanged. Browser: 46 checks in `frontend/verification/verify_honour_board_order_browser.mjs` against the real screens with the API stubbed (the fixtures are the shipped backend's own output), including 390px overflow and the request body on the wire; the control build fails the tab and the "club's order" note.


## v9.110.3: honour boards on the Club Room TV

- **Ask.** Shoalwater Bay set up Club Room Mode and could not put their honour boards in the playlist: the Add to playlist list had no honour board option.
- **Change.** A new playlist entry, "Honour Boards", with three sources: the club's own boards (Website, Honours; all of them or one), premiership squads (one slide per flag, newest first, with the part each person played), and office bearers and life members (one slide per role, in the club's saved order, optionally narrowed to one group). Each board, flag or role is its own slide, and a long list scrolls itself like the other slides.
- **Where.** `club_room._expand_honours` and its three helpers, `GET /club-admin/club-room/honour-sources` for the pickers (gated on `MANAGE_CLUB_ROOM`, so no website permission is needed), `HonoursSlide` in `ClubRoomStage.jsx`, the editor fields in `AdminClubRoom.jsx`. No migration: `slide_type` and `config` are free-form.
- **Reuse.** No new reading of honours: the expanders call the same functions the public Honours, Premierships and Honour Board pages call, so the layout a club saved applies on the TV too. An empty board is skipped, as on the public page.
- **Not done.** The TV shows names as stored, not in the club's chosen name format, like the leaderboard slide. Football has no Club Room.

Verified on a local Postgres 16: 27 checks in `backend/verification/verify_club_room_honours.py`; the control (the previous commit) fails 21 of 27, and the 6 that pass are the "not shown" checks, each paired with a "shown to the owner" check. Browser: 21 checks in `frontend/verification/verify_club_room_honours_browser.mjs` (admin editor, three slide kinds on the stage, a 60-row board scrolling, 390px overflow), screenshots read.

## v9.110.8.1: Club Room "Launch on this screen" returned a 500

- **Report.** On production, Launch on this screen showed "Couldn't load Club Room Mode. Internal Server Error". The playlist had sponsors and leaderboards.
- **Cause.** `/play` expands the whole playlist in one request. `_get_records_cached` called `get_records` as a plain function with seven arguments; `get_records` has since gained `categories`, `formats`, `competitions`, `debug_timing` and `viewer`. Unpassed, each arrived as a FastAPI `Query(...)` or `Depends(...)` object, and the first read of `viewer.id` raised `AttributeError: 'Depends' object has no attribute 'id'`. Any playlist with a Club Records slide failed, and one failing slide blanks the whole show. Not caused by the Honour Boards slide (v9.110.3), which has no records call.
- **Fix.** All arguments passed, `viewer=None`, so the TV reads the public view: a junior grade the club hides from the public stays off it, the same on the logged-out `/room` link and the admin preview.
- **Not done.** One slide that raises still blanks the whole show, and the production log was not read (this session has no server access), so the cause is reproduced and not seen in the log. Wrapping each slide's expansion so a bad one is skipped and logged is the next step if another cause turns up.

Verified on a local Postgres 16 over the records suite's own schema and seed: 9 checks in `backend/verification/verify_club_room_records.py`. The previous code fails 7 of 7 with the `Depends` error and does not crash the script; the fixed code passes, including a playlist of sponsors grid, three leaderboards, records, images and a StatLab entry.

## v9.110.9: the club room TV skips a slide it cannot build

- **Why.** v9.110.8.1 showed that `/play` builds the whole playlist in one request, so one entry that raised blanked the TV with "Internal Server Error". The records cause was fixed there; this makes the next one of a different kind harmless.
- **Change.** `build_play_payload` builds each entry through `_expand_entry` inside a try. A failure is logged (`club room: skipped <type> slide <id> for club <id>`), rolled back with `rollback_keeping` (a database error otherwise leaves the transaction aborted for every later entry), and recorded in `skipped`. The admin preview shows an amber note naming it; the public TV link shows none.
- **Trade-off.** A broad `except` can hide a bug behind "the slide just is not there" (rule 14). The log line with its traceback and the admin note are what stop that; look for the log line when a club says a slide is missing.
- **Not done.** The Club Room editor does not show skipped entries, only the preview does.

Verified on a local Postgres 16: 18 checks in `backend/verification/verify_club_room_records.py`, including an exception and a database error in the middle entry, with the entries before and after it still present, the skipped one named, and a healthy playlist skipping nothing. The previous commit fails the 9 skip checks and passes the other 9. Browser: 25 checks in `verify_club_room_honours_browser.mjs`, including the note in the admin preview, none when nothing was skipped, none on the public link; screenshot read.

## v9.110.9.1: the skipped-slide note names the row

- **Why.** v9.110.9's note named an entry by title or type only, so two Leaderboard entries read the same and nothing said which row to open.
- **Change.** Each `skipped` item also carries `row` (the editor's 1-based row, counting hidden entries) and `summary` (`_entry_summary`: type plus its key setting, as the editor's row describes it, for example "Club Records · Top Career Runs"). The admin preview lists one line per entry, "Row 3: ...", with an entry's own title first when it has one, on a solid panel so it stays readable over any slide. The public `/room` link still shows nothing.
- **Not done.** The failure reason is not shown: it can carry SQL or paths, and the same payload feeds the public link. It stays in the log line.

Verified: `verify_club_room_records.py` 24 checks on a local Postgres 16 (a hidden first row makes the records entry row 3; every type's description; the previous commit fails the 4 new checks, passes the other 20); `verify_club_room_honours_browser.mjs` 29 checks (two rows listed with title and description, singular wording for one, 390px, none when nothing skipped, none on the public link); screenshots read.

### Profile header Matches never reads below the Analysis grid (v9.110.13, Oct 2026)

- **Reported.** Shaylyn Wijesinghe's profile header read 95 matches while the Analysis tab (the by-grade and by-season grids) read 96, and 96 was right.
- **Cause.** Two sources by design (see "A career has two match counts" above): the unscoped header is `SUM(player_season_stats.matches)`, CA's own total, and the grid reconciles per season AND grade with `max(held, CA per-grade)`. CA had missed a game we hold a scorecard for.
- **Decision.** The earlier rule "do not adopt max in the header (rewrites ~19k players)" was reversed on the owner's say-so ("we need to focus on getting the numbers right"). The 19,439 players it would move are the ones whose extra held games were checked as real (completed, graded, dated, no duplicates). It is raise-only: the 36,917 players CA counts more for keep CA's figure, because lowering would rewrite more careers than it corrects.
- **Change.** `get_player_team_breakdown` now also returns `grid_matches` (sum of `season_rows[].matches`). `aggregations.raise_games_to_grid_total` calls it with the request's season and scope and lifts `games` on `career_batting`, `career_bowling` and `career_fielding` when the grid is higher. Called from `routers/players.get_player_stats` for the career path only (not last-N or date windows), inside a try that rolls back with `rollback_keeping` and logs, so the header falls back to its old figure rather than failing. The "i" panel copy now says the header is never lower than the by-grade total.
- **Cost.** One extra `get_player_team_breakdown` per profile request (the Analysis tab already makes the same call from the page).
- **Not done.** Other readers of `get_career_*` (compare, share cards) still use the old figure.

Verified: `verification/verify_match_coverage.py` 72 checks on a local Postgres 16 (headline equals the grid route's total on all three career blocks, CA's 9 kept where it exceeds the 3 held, an agreeing player untouched, a single season follows the same rule, `match_coverage.career_matches` still CA's figure). The previous commit fails the 3 header checks and passes the rest.

### v9.112.3: milestone increments per grade, and a step a club types (Oct 2026)

Asked for: lots of clubs want smaller increments for A Grade and larger ones for the rest of the club, and want to enter their own increment as well as pick a preset.

**Reading of the ask.** A player's career milestones have no grade, and a player who moves between grades must not change ladder halfway up it, so per-grade increments govern the milestones that are inside a grade (games, runs, wickets, catches in "A Grade"): the Records page with a grade picked, the admin report's and the profile's per-grade matches, and `milestone_scan.grade_milestones` (the grade notices). Career milestones keep the club-wide scheme. If a club wants the career ladder to follow a player's grade, that is a separate decision (it needs a definition of "their grade" and a story for stored rows when it changes).

**Change.**
- `milestone_rules.Scheme` now has four steps (`matches_step`, `catches_step` beside runs and wickets, columns on `organisations`). `step_problem` / `STEP_LIMITS` is the one validator for a typed step; `clean_*` fall back to the default on anything that fails it. `reach_window` is capped at half the step (no preset is affected: 845,757 old-versus-new comparisons over every type, value and preset combination, 0 differences).
- Migration 330 (`services/milestone_grade_scheme_ddl.py`, run by alembic and the lifespan): the two columns and `milestone_grade_schemes (organisation_id, grade_key, grade_name, four nullable steps, updated_at)`, `ON DELETE CASCADE`. The key is `grade_labels.grade_key` folded through the club's active grade merges, so a grade is one grade across seasons and a merged-away spelling reads as the one it was merged into.
- `services/grade_milestone_schemes.py`: `SchemeBook` / `load_book` / `for_grade`, `club_grade_choices` (one entry per key, active grades first, older ones behind a toggle), `resolve_grade`, `save_grade_steps`.
- `PUT /club-admin/milestones/grade-schemes` (body `{grade, runs_step?, wickets_step?, matches_step?, catches_step?}`; key not sent = untouched, null = follow the club, out-of-limits or unknown grade = 422, audit row `update_milestone_grade_scheme`). `PUT /milestones/scheme` takes all four club steps and any value `step_problem` accepts. `GET /milestones` also returns `step_limits` and `grade_schemes`.
- Screen: CUSTOM beside each club preset (input with Set, Enter sends it, the rule turned back on screen before any request) and a "Milestones by grade" card, a select per stat that reads "Club (n)" until set.

**Not done.** A grade's increments are not drawn on the public Records grade picker (the numbers just change). The admin report still lists only per-grade MATCHES, not per-grade runs, wickets or catches, as before. AFL has its own milestone rules and is untouched.

**Verified** against a real Postgres through the shipped route bodies: `verify_milestone_grade_schemes.py` (55 checks: nothing set reads as before; A Grade every 25 on the admin report, the profile, the grade scan and Records while B Grade, the career figures and another club's "A Grade" do not move; runs reach the grade view and not the career view; display-name and sponsor-suffix spellings are the same grade; unsent key, null, refusals; a typed club step fills its rungs undated). With the per-grade lookup switched off (`CONTROL=1`, which is how the code behaved before) 44 pass and exactly the 11 per-grade checks fail. `verify_milestone_scheme.py` 38, `verify_milestone_figures.py` 81, `verify_upcoming_milestones.py` 24, `verify_notifications.py` 146, `verify_inferred_unplayed.py` 19, `verify_summary_only_seasons.py` 20, `verify_merge_carry.py` 31, `verify_merge_profile_carry.py` 33, `verify_cricketstatz_import.py` 305, `verify_player_privacy.py` 138 all pass (the notifications and upcoming-milestones harnesses gained the migration 330 DDL, rule 24). Browser: `verify_milestone_scheme_browser.mjs` 61 checks in Chromium with the API stubbed (exact PUT bodies for a preset, a typed step, a grade stat, and null; refusals shown; disabled without the permission; no sideways scroll at 390px). Against the previous build 23 pass and the new-control blocks fail.


### StatLab CSV export left the Pair column empty (v9.112.2, Oct 2026)

- **Reported.** Yarraville CC's treasurer made a partnership report: the Pair column showed names on screen but was blank in the CSV.
- **Cause.** The on-screen Pair cell is built in `renderDimCell` from `player_a_name`/`batter1_name` and `player_b_name`/`batter2_name`. No row carries a `pair` field, and `downloadCSV` read `row[c.key]`, so it wrote an empty string.
- **Change.** `dimText` in `StatLab.jsx` builds the same "A & B" text for the CSV (and the `player_name`/`name` fallback). Any new dimension cell that needs a fallback in `renderDimCell` needs the same one in `dimText`.

Verified: `dimText` run against a partnership_list row, an aggregate row and a row with one name missing.

### Winter and summer are two seasons; totals follow the scorecards we hold (v9.113.0, migration 331)

- **Reported.** A club with "Winter 2026" and "Summer 2026/27" saw "2026/27" twice in the public season filter, and its 2026/27 player line (16 innings, 223 runs) included winter games. The same player's header read 453 runs where the held scorecards add to 456, and Recent form on the admin profile was missing the newest innings (a 3) and read catches for the wrong season.
- **Cause 1, seasons.** Both rows carry `year = 2026`, and the year was treated as the season's identity in four places: `season_aliases.resolve_season_filter` (sibling rows by year, and every club's row for the year under `include_shared`), `aggregations._SEASON_FOLD_CTE` and the team-breakdown fold (one row per year), `summary_only_seasons.held_years_cte` (held scorecards per year), and `cricketFormat.formatSeason`, which printed every season as `YYYY/YY`.
- **Change 1.** `services/season_kind.py` reads the kind from the NAME (winter, spring, autumn, else summer or unlabelled as ''), as SQL (`season_kind_sql`, `season_key_sql` = year*10 + kind code) and Python. The four sites above key on (year, kind). `organisations.amalgamate_seasons` (migration 331, default false, Admin > Seasons switch, `PATCH /club-admin/settings`) makes every kind '' again, so the fold, the filter and the public season list (`GET /organisations/{id}/seasons`, one row per year with the summer row standing for it) behave as they did. `formatSeason` keeps the word for a non-summer season ("Winter 2026") and names the summer one ("Summer 2026/27") when `registerSeasons` (called from `api.js` as season lists arrive) has seen a non-summer season in the same year. Not changed: BetterIQ (`iq_team.team_seasons` and its year scope) and the other "latest season" orderings (`year DESC, name DESC` puts Winter ahead of Summer in `fees`, `selection_pool`, `comms_segments`, `teams`, `selection_rules`); see Open follow-ups.
- **Cause 2, totals.** The unscoped profile header and season table read CA's `player_season_stats`, which CA updates after a game finishes (matches first, runs later). Nothing compared them with the scorecards we hold.
- **Change 2.** `services/held_topup.py`: per player and season (through the season fold, club-owned seasons only), a batting block is raised to the scorecards when they are a superset of CA's (innings and runs both at least CA's, one more); bowling likewise (spells, wickets, runs conceded); each fielding figure on its own. Never lowered. Applied in the unscoped branches of `get_career_batting/bowling/fielding` and in `get_season_by_season` (a season CA has no row for gets one). The career blocks carry `topped_up` and `TopUpNote` says so under Matches. Leaderboards and Records still read CA's totals.
- **Change 3, Recent form.** `services/player_form.py` reads the effective views and the club's own games: last five batting innings (DNB and absent rows are not innings; `recent_batting_detail` carries the not-out flag), last five bowling spells, and fielding for the season of the club's newest played game (matched by (year, kind)), the higher of the scorecards and CA's figure per field. The bowling row shows whenever spells exist, not only for players marked as bowlers.
- **Verified.** `backend/verification/verify_season_split_and_topup.py` (32 checks, real Postgres, shipped route bodies; the control against the previous commit fails 18 on exactly the reported behaviour) and `frontend/verification/verify_season_split_browser.mjs` (16 checks, drives the real public profile, the admin Recent form and the Seasons switch with payloads the backend produced; the control build reproduces "2026/27" twice).

### Leaderboard games read what the profile reads (v9.113.12)
- **Reported.** Shoalwater Bay: David Smith 377 games on the leaderboard and 385 on his profile, "nearly all the players' games differ". Measured on the live club through the API: 35 of the top 60 batters differed, every one with the profile higher, by 1 to 8 (Smith: CA 387, scorecards held 377, the by-grade grid 385, season table 377). It had been fixed once for the header against the Analysis grid (v9.110.13) and the boards were left on the held count.
- **Cause.** Two definitions. The profile header is RAISED to `get_player_team_breakdown`'s grid total, which per season and grade is `max(held, CA's per-grade claim)` (and the gap heuristic where CA has no per-grade rows); the boards' M was `_matches_played_cte` (held) plus residuals and seasons with no scorecards. The difference is matches CA counts that we hold no scorecard for (2025/26 +1, 2024/25 +1, 2012/13 +2, 2011/12 +2, 2009/10 +1, 2007/08 +1 for Smith).
- **Change.** The grid's reads moved into `_grid_clauses` / `_grid_inputs` (one bounded `= ANY(CAST(:pids AS uuid[]))` array, several players) and `_attribute_cells` (the pure per-(season, grade) rule), used by the profile and by `grid_matches_for_players`. `raise_board_games_to_grid` raises each returned row's `games`, never lowers it, for batting, bowling and fielding. The season-less residual count (v9.113.5's `without_season`) rides in the loader. The fielding board re-sorts when sorted by games, because the limit ran before the raise.
- **Cost.** Synthetic club, 1,000 players, 16k appearance rows: 0.45s for 1,000 players, 0.05s for 30. Real views are heavier and unmeasured, hence the 600-row cap.
- **Verified.** `backend/verification/verify_board_games_match_profile.py` (28 checks: per-grade shortfall, single-grade gap, agreement, held above CA, a mixed junior season the scope cannot place, season pick, picked grade and finals left alone, club with no junior grades, the cap), all three boards against the profile header through the shipped route bodies; the control on `main` fails 8 on exactly the reported shape (board 5, profile 7). Grid, coverage, competition, fold, hide-juniors and import suites unchanged.


## v9.113.13: Records, StatLab, milestones and BetterIQ read the profile's games

- **Cause.** v9.113.12 raised the leaderboards to the profile's by-grade grid total. Records, StatLab career, milestone totals and BetterIQ still counted held scorecards or CA's season total, so Shoalwater Bay's David Smith read 377 there and 385 on his page.
- **Change.** `grid_matches_for_players(session, org_id, ids, season_id, scope, rels)` is the one loader for callers that have no rows to raise; `raise_board_games_to_grid` wraps it for board rows. Raise-only, chunked, cached for roster-sized requests. Records feeds it the request's club temp copies via `rels` under `enable_nestloop = off`. StatLab joins a `grid_m` CTE and takes `GREATEST` in the fast path so sort and filter see the raised figure. `milestone_totals.totals_under`, `iq_trends.player_trend` and `iq_players.list_all_players` call the same helpers; the Players roster is now raised too (cap 5,000).
- **Verified.** `verify_board_games_match_profile.py` (66 checks, with a control run on the previous commit), `verify_records_matches_played.py` (28), `verify_milestone_figures.py` (81, own DB), `verify_club_pss_and_jit.py` (31), plus the Records, StatLab, rate-coverage and season suites. Production cost of the grid loader on a large club is unmeasured.

## v9.120.1.1: Club Room Mode threw "Internal Server Error" on a club's first visit

- **Report.** Summer Hill CC opened BetterStats > Club Room Mode and got an "Internal Server Error" toast. The playlist was empty and the public link was off, so the club had never used the screen.
- **Cause.** `club_room._get_or_create_settings` read the `club_room_settings` row, found none, inserted and committed. The editor loads `GET /settings` and `GET /public-link` together, and both call it, so on a first visit both saw no row and both inserted. The second commit hit the primary key; the unhandled `IntegrityError` is the plain-text "Internal Server Error" the page toasts. A reload worked because the row then existed. The production log was not read (this session has no server access), so this is reproduced and not seen in the log.
- **Fix.** `INSERT ... ON CONFLICT (organisation_id) DO NOTHING`, commit, then re-read. The losing request is a no-op and both return the winner's row.
- **Verified.** `backend/verification/verify_club_room_first_visit.py` (7 checks, local Postgres 16, the shipped `get_settings` and `get_public_link` bodies on separate sessions, 25 clubs). The previous code fails the first-visit check (48 requests raised `IntegrityError`); the fixed code passes, and a club with saved settings gets them back unchanged.

## v9.120.2.3: A Custom StatLab Report slide in Club Room Mode ignored the report's Grade type

- **Report.** Shoalwater Bay CC built Women's runs and Women's wickets reports in StatLab, saved them, and added them to Club Room Mode. The TV showed the men.
- **Cause.** StatLab saves Grade type and Match type in the report's `context` as `categories` and `formats`. The live `/statlab/query` and `/statlab/derived` routes turn them into a `GradeScope` and pass it to the service under `_scope`. `club_room._expand_statlab_report` handed the saved context to `run_query` / `run_derived` as it stood, with no scope, so the pick was dropped and nothing narrowed the rows.
- **Fix.** The slide now resolves `categories`, `formats` and `competitions` from the saved context through `grade_scope.resolve_scope` and sets `_scope` itself. The scope keys and any underscore key are stripped from the saved context first, so a saved row can never supply its own `_scope`. No pick means the club default, as on the page. Gender and the other context filters pass through unchanged.
- **Not changed.** The Club Room leaderboard and records slides still read the club default scope (they have no Grade type setting). The slide does not apply the public junior-hiding switch, as before.
- **Verified.** `backend/verification/verify_club_room_statlab_scope.py` (10 checks, local Postgres 16, the shipped `build_play_payload`, a senior-only club default with a women's grade). The previous code fails 6 of them (the Women's report plays the men and the women together); the fixed code passes all 10, including Senior, Senior plus Women's, a list-shaped pick, a forged `_scope`, Gender, and a derived report.

## v9.120.2.4: Honour boards list one award by name, and a cap reads "Cap 186"

- **Report.** Shoalwater Bay CC imported 270 A Grade cap numbers as Club Award rows (achievement "A Grade Cap Number", number in `detail`, subcategory blank). An auto honour board could only pick a category and subcategory, so a board on Club Award would list every club award, and men's and ladies' caps could not be told apart. The profile badge only printed a cap number for Milestone > Cap Number rows.
- **Change.** `club_honour_boards.source_achievement` (migration 343, `services/honour_board_achievement_ddl.py`, mirrored in the lifespan; NULL = whole category). `website._auto_entries` / `_auto_count` take it and match `LOWER(TRIM(achievement))`. The Club Room honours slide, the public Honours page and the admin screen all go through those two, so they agree. Admin editor and new-board form get an "Only awards named" box with a datalist from `GET /club-admin/website/honour-achievements` (grouped case-insensitively). A PUT that does not send the field leaves it alone (`model_fields_set`); an explicit null clears it.
- **Cap display.** `services/cap_awards.is_cap_award` is the one rule: the achievement name ends in whole-word "Cap" or "Cap Number" (so "Captain" is not one), or it is Milestone > Cap Number "Player Number". Only then does a numeric `detail` (also `#186`) read "Cap 186" on a board. A board whose every entry is a numbered cap sorts by cap number; anything else keeps newest season first. Profile badge: `frontend/src/lib/capAward.js` (same rule), "A Grade Cap Number" + 186 reads "A Grade Cap 186". The Milestone > Cap Number badge is unchanged.
- **Template.** `achievements.TEMPLATE_ROWS` has a cap example row.
- **Not changed.** Cap rows that are Club Award still sit under a profile's awards, not its honours header. Men's and ladies' caps that share one award name cannot be split by a board: the ladies' file needs its own award name.
- **Verified.** `backend/verification/verify_honour_board_caps.py` (24 checks, local Postgres 16, shipped route bodies; the previous code fails 14, among them the TV board listing every club award with bare numbers) and `frontend/verification/verify_honour_cap_filter_browser.mjs` (29 checks at 1280px and 390px, stubbed API, exact PUT/POST bodies; the previous screen fails on the missing field). `verify_club_room_honours.py` still passes (27). The profile page itself was not driven in a browser; the badge rule is checked on its own.

## v9.120.3: Club Room Leaderboard and Records slides take a grade type

- **Request.** Shoalwater Bay CC wanted batting, bowling and fielding legends by men's, ladies' and juniors as slides, without building a StatLab report each time.
- **Change.** `config.categories` on a `leaderboard` or `records` slide: one grade category key (`senior` reads as "Men's"), `all`, or absent for the club default. `club_room._grade_type` reads it; anything unknown is treated as absent, never as "everything". The Records slide passes it to `get_records(categories=)` and the records cache is keyed `(org, season, categories)`. The Leaderboard slide builds a scope with `grade_scope.resolve_scope` and passes `scope=` to the three leaderboard functions. Slides carry `grade_type_label` (None when no pick, so an untouched slide looks as before); `_entry_summary` and the editor row append it. `GET /club-admin/club-room/grade-types` lists what the club has (`org_available_categories`) and what its default counts, for the editor's picker.
- **Behaviour change, deliberate.** The Leaderboard slide used to pass no scope at all (every grade, juniors included, and no junior hiding), while Records already used the club default. With no pick it now counts the club default and leaves out a junior grade the club hides from the public (`public_junior_hiding(db, None, ...)`, the logged-out reading, as on `/room`). A club that wants the old figures sets All grades. Player-level hiding (`player_visibility`) is NOT applied on this slide; only grades are.
- **Gotcha for tests.** A scoped board keeps a player's season total from Cricket Australia unless `player_season_grade_stats` lists a grade of theirs that is out of scope (`summary_only_seasons_clause`). A seed without those rows makes a Women's board count the men's totals. A junior grade is hidden only when it sits in a `club_competitions` row tagged `is_junior`.
- **Verified.** `backend/verification/verify_club_room_grade_type.py` (24 checks, local Postgres 16, shipped `build_play_payload`; the previous code fails 15, among them a Women's leaderboard and a Women's records slide showing the men) and `frontend/verification/verify_club_room_grade_type_browser.mjs` (21 checks at 1280px and 390px, stubbed API, exact PATCH bodies for picking and clearing; the previous screens fail on the missing drop-down, row wording and TV label). `verify_club_room_records.py` (24), `verify_club_room_honours.py` (27) and `verify_club_room_statlab_scope.py` (10) still pass.

## v9.120.4: Club Room Honour Boards slide lists awards straight from a club's records

- **Request.** Shoalwater Bay CC's A Grade cap numbers are Club Award rows, and the TV could only show them through a website honour board. A club that does not use the website pages should not have to make one.
- **Change.** `config.kind = "awards"` on an `honours` slide, with `category`, optional `subcategory` and optional `achievement` (exact name, case and spaces ignored). `club_room._expand_honour_awards` reads them through `website._auto_entries`, the same call an auto board makes, so caps read "Cap 186" in cap order and the TV agrees with the website's boards. The slide's own title names the board, else the award name, else the category. Columns step up with the list (1, 2 above 14, 3 above 60). Nothing to list, or no category, is skipped like an empty board. Pickers: `list_honour_sources` gains `award_categories`, and `GET /club-admin/club-room/award-names` lists names with counts (case variants grouped); both are `MANAGE_CLUB_ROOM`, so no website permission is needed. The editor warns when a typed name matches nothing, because the slide would otherwise vanish quietly. The website Honours page and its filter (v9.120.2.4) are unchanged.
- **Not changed.** Men's and ladies' caps that share one award name cannot be split; the ladies' file needs its own award name and its own slide.
- **Verified.** `backend/verification/verify_club_room_award_slides.py` (15 checks, local Postgres 16, shipped `build_play_payload` and route bodies; the previous code fails 12) and `frontend/verification/verify_club_room_award_slides_browser.mjs` (25 checks at 1280px and 390px, stubbed API, exact PATCH body; the previous screen fails because the option is missing). `verify_club_room_honours.py` (27) and `verify_club_room_records.py` (24) still pass.

## A named side for a fixture not yet played is not a match (v9.123.2.1, Oct 2026)

Reported off Leederville CC: after a weekend most players on 99 games read 101, PlayCricket read 100, and nothing had been done on the admin side. The club's washed-out round 1 game from last year is a separate, settled question (PlayCricket counts a washout unless the selected XI is removed; we count a game when it has scorecard data).

- **Cause.** The sync match loop stores a `games` row and a `game_appearances` row per named player for every fixture CA lists with our team in it. There is no status gate, and an UPCOMING match returns its selected side as soon as the club publishes it. `looks_unplayed_sql` only inferred "not played" for status NULL or COMPLETED, so an UPCOMING game with a named side counted as a match for everyone in it. Publish next round's XI mid-week and every named player gains a game on the next sync.
- **Fix.** `game_status.INFERABLE_STATUSES = ("COMPLETED", "UPCOMING")`. An UPCOMING game with no scored innings, no real batting line and no bowling spell is not played, through the same shared predicate every reader already uses. An UPCOMING status gone stale after the game was played has rows behind it and counts. LIVE stays counted (not ours to call). The season view's CA branch is untouched: CA's own aggregate never counted an upcoming game.
- **Found, not changed (no production data to confirm it was Leederville's cause).** (1) A did-not-bat batting row makes a named player count in a called-off or empty game, because every "recorded something" test (`appearance_counts_as_match`, the season view's `unplayed` subquery, the batting branch of `_scoped_games_played`) reads `batting_innings` without `did_not_bat`. (2) `NO RESULT` with an empty scorecard is counted for named players, since `looks_unplayed_sql` does not read that status. (3) The season view subtracts washouts only for status ABANDONED or CANCELLED, so a NULL status leaves a washout in CA's count.
- **Diagnostic.** `python -m app.scripts.diagnose_games_played <org> "<player>"` (read only): per season CA's stored matches against what the profile is given, every game the player was named in that could be a washout with each rule's verdict, club games by status, and fixtures held twice.
- **Verified.** `backend/verification/verify_inferred_unplayed.py` (22 checks, local Postgres 16, shipped route bodies). Control run on the previous `game_status.py` counts 10 where 8 are right (the extra 2 are the two upcoming fixtures) and fails exactly the upcoming scenarios. `verify_club_pss_and_jit` 31, `verify_fees_aggregate_players` 20, `verify_milestone_figures` 81 pass.

## Records page timed out for a club with a long import history (v9.123.6.1)

- **Report.** Payneham's `/records` sat on "Loading records" for one to two minutes, then showed "No records data available". Other clubs (Applecross) were fine.
- **Cause.** After the CSFW import Payneham had 53,475 partnership rows in `v_effective_partnerships`. `partnerships_by_wicket_rows` and `partnerships_by_grade_rows` resolved each grade's display name in two LATERAL subqueries run per row. The override lookup filters `grades` by name and organisation with no usable index, so on production's plan it was `Seq Scan on grades` run 53,475 times, 30,876 rows discarded each time: 46s per board, about 100s per request. A refresh of planner statistics did not help (the logged times after `ANALYZE` were the same).
- **Why it hid.** The same query with the lookups left out runs in 110 ms, so a diagnostic without them looked healthy. A local database with 600 grades did not show it either, and a Postgres 16 plan caches the lookup with Memoize. Production (PostgreSQL 15.15) did not cache it. The repro needs a production-sized grades table and `enable_memoize = off`.
- **Fix.** Both boards read a `base` CTE and a shared `_GRADE_NAMES_CTE` (`MATERIALIZED`, one lookup per distinct grade), then join. Same names, same ranking.
- **Verified.** `backend/verification/verify_records_partnership_grade_names.py` (9 checks, local Postgres 16, shipped route body, 30,000 partnerships, 600 grades of the club plus 30,600 of others). Control on the previous `records.py`: wicket board 40.6s, grade board 38.5s. Fix: 1.3s and 1.2s. Old and new payloads dumped from the same database for five requests (unfiltered, picked grade name, alias grade name, picked season, finals only) are byte-identical; the alias and finals forms return empty on both sides, so they prove the SQL parses and agrees, not more. `verify_records_timing` (47), `verify_club_pss_and_jit` (31), `verify_records_matches_played` (28), `verify_board_games_match_profile` (66) and `verify_club_room_records` (24) pass.
- **Operator note.** `ops/diagnostics/records_partnerships_slow.sql` runs the board exactly as the app does (with the grade-name lookups) under `EXPLAIN ANALYZE`. A bulk script that changes tens of thousands of rows should be followed by `ANALYZE` of the touched tables; that was not this bug but it will bite the next time.

## A 12th man who did not play is not a match (v9.123.7, Oct 2026)

- **Reported.** Applecross: Jack Barendse reads 214 matches on BetterCricket and 213 on PlayCricket. The extra game is the 2017 8th Grade Grand Final, where he was 12th man. The profile header is raised to the by-grade grid total and the grid counts every scorecard the player is named on (`appearance_counts_as_match`, "being named in a side is what makes a match").
- **The owner's two decisions.** A 12th man who did not play at all is not charged a match fee, and BetterCricket holds the most accurate figure possible, which means reading LOWER than Cricket Australia's own total where CA counts the game. Everything before this treated CA's total as a floor (rule 47a, raise-only).
- **Why a plain subtraction was wrong.** CA's total counts a reserve about as often as it leaves one out. Across Applecross and Across The Waves (121 flagged games, 98 player-seasons) CA's gap to our held games equalled the flagged games exactly in 77. Taking a reserve off CA's total unconditionally would have under-counted most of them (Jack's CA total of 12 already excluded the game). The correction is `LEAST(R, GREATEST(CA - N, 0))`: R the player's reserve games that season with no row of their own, N the games we hold that DO count in that calendar year. Anything CA counts beyond N is the reserve (or a scorecard we do not hold, which the grid's raise puts back). Worked cases, all in `verify_reserve_players.py`: Jack CA 3 of 4 held, reads 3; Castley CA 11 of 11 held, reads 10 (below CA); Sulway two reserves CA 14 of 15, reads 13; Stackpole CA 17 beside 16 held, reads 16; Baetsen only game a reserve, CA 0, reads 0; a flagged player with a catch keeps the match; a reserve in an abandoned game is taken once.
- **The five contradictions were injury subs.** The audit's OVER_FLAGS at Applecross (Castley 2023/24, Shepherd 2007/08, Sulway 2007/08 twice, Stackpole 2003/04) are games where CA's total counted the flagged game. The club believes all five were injury substitutes, so the flag was right and CA was counting subs. One open case at Across The Waves: Chris Duff 2020/21.
- **Where it lives.** `game_appearances.is_reserve` (NULL not judged, read as played) and `sheet_slot`, added at the top of `superseded_ddl.STATEMENTS` (the views read the column, so it comes first) and run by migration 349. `services/reserve_players.py` is the one definition (the audit script, the sync and the backfill all call it). `appearance_counts_as_match` excludes a reserve with no row of their own, which moves every reader of that predicate: StatLab, by-grade, by-season-grade, by-venue, Formats, Records, summary-only seasons, match coverage, competition stats, and fees' match-day enrolment. `v_effective_player_season_stats` takes the deduction off CA's total (api branch) and skips reserves in the re-sourced-season scorecard branch. The by-grade grid applies the same formula to CA's per-grade claim (`_grid_inputs` loads `reserve` per season and grade, `_attribute_cells` applies it).
- **Sync and backfill.** The sync flags a game only when CA calls it COMPLETED (`sync_flags`): a card read mid-game has no batting and would read as "never batted", a judgement it never revisits. `scripts/backfill_reserve_flags.py <org|all>`: dry run by default, one club per `--apply`, `--apply` needs `--expect N` and `--by`, one `audit_logs` entry with every row, `--restore AUDIT_ID`, only touches rows still NULL so a flag a person set is never replaced, one paced request per game bounded by `--max-games`.
- **A performance trap found by measuring.** The first view joined a derived table of every reserve: a filter `pss.player_id = ANY(...)` does not reach into a derived table, and a 200-player board went 27ms to 5.6s. Rewritten as `LEFT JOIN LATERAL` with an `OFFSET 0` fence so the player's own ~60 games are the outer side of the games join. Measured on 40,000 appearances and 1,600 players with the production views, jit off as the app runs: profile 14ms to 15ms, a 200-player board 25ms to 42ms, whole club 122ms to 180ms at a realistic 97 reserves (Applecross has 101 reserve games). At 1,808 reserves, 15 times Applecross, the board is 120ms and the whole club 875ms. Two measurement traps: a harness DB built from the models has none of the `ix_*_player` indexes (migrations 022 and 104), and a default connection has JIT on, which turned a 146ms query into 7.4s.
- **Not changed.** Readers of `game_appearances` that do not use the predicate keep counting a named reserve (availability, selection pool, directory enrolment, votes, fantasy). A flag a club disagrees with has no UI yet: the per-cell correction under Manual Entries, Adjustments still works, and a hand-set `is_reserve = FALSE` is never overwritten by the backfill. INSIDE_XI (off the card, slots 1 to 11) is deliberately not flagged: CA counts those about half the time.
- **Rollout.** Deploy (migration 349 and the lifespan add two nullable columns and re-issue the views; nothing changes for any row until it is judged). Then per club: `backfill_reserve_flags <slug>` dry run, read the reserve list with someone who knows the club, then `--apply --expect N --by "name"`. New games are flagged by the sync from the deploy on. Backfill Applecross first (817 scorecards for the named-only games).
- **Verified.** `verify_reserve_players.py` (69 checks, real Postgres 16, production views, CA stubbed with CA-shaped cards): each figure is read first with the flag NULL (the old behaviour, the control, reproducing the reported 4 beside CA's 3) then with the flags, through the shipped route bodies: profile header, season table row, by-grade grid, batting board, fees' own `appearance_counts_as_match("game_appearances")` select, `sync_flags` gating (LIVE and UPCOMING write nothing), and the backfill's dry run, wrong `--expect`, missing `--by`, apply, one audit entry, second run, `--restore` (and once only), and a hand-set flag left alone. Also green: `verify_twelfth_man_audit` (38), `verify_inferred_unplayed` (22), `verify_board_games_match_profile` (66), `verify_records_matches_played` (28), `verify_match_coverage` (72), `verify_club_pss_and_jit` (31), `verify_fees_aggregate_players` (20), `verify_club_room_grade_type` (24), `verify_hide_juniors` (67), `verify_milestone_figures` (81). `verify_leaderboard_grade_matches` (3 failures, "Spinks reads 11 matches -- 22") and `verify_cricketstatz_import` (3 failures) fail identically on a clean `main` in this environment (newer library versions than the pinned ones, Python 3.13), so they are not from this change. Not run against a production database.

## A washed-out round no longer comes back through the grid (v9.123.7.1, Oct 2026)

- **Reported.** Leederville CC again: most players one game above what the club expects. After v9.123.2.1 stopped upcoming fixtures counting, the remaining gap was one game per player in 2025/26, in every grade (55 of the 138 most active players, A, C, D, F, G, I and Patrons Cup), and one in 2020/21 for 18.
- **Found by diagnosis, not by the 12th man rule.** Leederville has no reserve flags (only Applecross was backfilled), and the shape was a whole-club fixture date. `diagnose_games_played` for Wilbur Bissett: CA stores 8 for 2025/26, the season view takes the ABANDONED 4 Oct 2025 D Grade game off (status ABANDONED, one scored innings, the player named and no rows), the profile figure is 7, games held 7. The public header read 101 against a view total of 99: the by-grade grid had 8 for 2025/26 with `D Grade: 1` and no scorecard held for it.
- **Cause.** `get_player_team_breakdown` takes `max(scorecards held, CA's per-grade claim)` per season and grade. CA's per-grade claim (`player_season_grade_stats`) counts the washed-out game, nothing took it off, and `raise_games_to_grid_total` then raised the header from the view's 7 back to 8. The view's washout subtraction (migration 266) had never been applied on the grid side.
- **Fix.** The grid loads the player's named-and-not-played games per season and grade (called-off statuses and, since v9.123.7, reserves) and takes them off CA's per-grade claim with `min(r, max(claimed - held, 0))`: only as far as the claim runs past the games we hold, so a player CA never counted the game for is not reduced.
- **Verified.** `verify_washout_grid.py` (11 checks, real Postgres 16, production views, shipped route bodies). Control on the previous commit fails 7: the Bissett shape reads 5 in the grid, header and board against a season table of 4, a `D Grade: 5` cell for 4 games held, a two-grade player reads 6 not 5, a cancelled fixture reads 3 not 2. The four could-be-present checks pass on both (CA never counted it: 4; no washout: 3; the season table: 4). Also green: `verify_reserve_players` (69), `verify_twelfth_man_audit` (38), `verify_inferred_unplayed` (22), `verify_board_games_match_profile` (66), `verify_records_matches_played` (28), `verify_match_coverage` (72), `verify_club_pss_and_jit` (31), `verify_milestone_figures` (81), `verify_hide_juniors` (67), `verify_fees_aggregate_players` (20), `verify_club_room_grade_type` (24).
- **Not fixed, open.** 2020/21 (one game for 18 players): Bissett's D Grade game on 14 Nov 2020 is held as COMPLETED with scored innings, he is named with no row, and CA's total does not count it. `audit_twelfth_man <club> --year 2020` classifies it. Left alone until that is read.


## A fixture CA called off but left COMPLETED no longer counts for a player who was only named (v9.123.9)

- **Reported.** Leederville CC, 2020/21: about 18 to 22 players one match over PlayCricket, none of it explained by the 12th man rule or by the washout fix of v9.123.7.1. Example: Wilbur Bissett, held 13, CA 12, audit verdict MISSED with a single `SIDE_DID_NOT_BAT`.
- **Cause.** One date, 14 Nov 2020: six games across six grades (G, D, J, I, C and Kookaburra A) with CA status COMPLETED and `resultText` "Match drawn", where both teams' `matchSummary.teams[].resultType` is ABANDONED. CA does not count a named-only player in them. In five of the six, Leederville never batted. Our row carried nothing that said so: `result` NULL (`classify_match_result` maps ABANDONED to None), `status` COMPLETED, no `raw_payload`, and the opposition scored 19 to 22 overs, so `looks_unplayed_sql` (which needs an empty scorecard) did not fire. The season table read CA's total (right, 12); the profile header is raised to the grid, which took `max(held, CA's claim)` with held = 13, so it read 13. Contrast Applecross's 8a5f61d3: resultType DREW, and CA does count it.
- **Fix.** `games.ca_called_off` (migration 350, `superseded_ddl`): TRUE when every team on the card's summary reads ABANDONED while CA calls the game COMPLETED (`game_status.card_called_off`), FALSE when read and not, NULL when not read. The sync writes it for every game it reads (before the appearances gate) and `scripts/backfill_ca_called_off.py` reads stored games with a named-only player (dry run, `--apply --expect --by`, one `audit_logs` entry, `--restore`). `not_played_game_sql` includes it, so fees, StatLab, Records and the milestone totals drop a named-only player; a player with a batting, bowling or fielding row keeps the game. The season view adds these games to the reserve lateral's R rather than to the blind `unplayed` subtraction, because CA's total leaves them out, and the grid's `uncounted` map includes them through `called_off_sql`, both capped by what the claim runs past the games we hold.
- **Decision.** The column is a boolean rather than the raw resultType because the two teams carry different values on a decided game (WON, LOST), so no single value describes the match, and NULL has to mean "not read" for the backfill. Nothing changes for a game until it has been read.
- **Verified.** `verify_called_off_games.py` (32 checks, real Postgres 16, production views, shipped route bodies): Bissett's shape reads 5 on the header, season table, grid and batting board; a player CA did count it for (6) comes off once to 5; a player with a batting row keeps it; a genuine draw (DREW) keeps it; a game CA returns no card for is left NULL. Control on the previous commit fails 8: the header and grid read 6 and the batting board 6, the grade cell 6, fees enrol the player, and the missing script and function. Also green: `verify_washout_grid` (11), `verify_reserve_players` (69), `verify_twelfth_man_audit` (38), `verify_board_games_match_profile` (66).
- **Harness note.** `verify_board_games_match_profile` builds its views from the migration DDL, not `superseded_ddl`. A first draft added `ca_called_off` to `v_effective_games`, the grid query selected it, the suite's older view lacked it and the grid's broad fallback quietly read the old figure (5 not 7). The column list of the view is left alone and `called_off_sql` reads the column from `games` by id.
- **To roll out.** Per club: `backfill_ca_called_off <club> --year 2020`, read the plan, then `--apply --expect N --by "name"`. Leederville first.

## Club home page boards took 45s for a big club (v9.124.3.1)

Reported: Applecross home page over 15s. Measured on the live site (public API, no season picked): top batters, top bowlers, the fielding board and `/summary` each took 43 to 47s; milestones 3 to 6s (an earlier guess that milestones were the cause was wrong); the same calls at three other clubs took 2 to 4s; one season picked, a `grade_name` board and `finals_only` took 1 to 6s.

- **Cause.** The unscoped all-seasons branch of `get_club_summary`, `get_batting_leaderboard_extended`, `get_bowling_leaderboard_extended` and `get_fielding_leaderboard` read `v_effective_player_season_stats pss JOIN players p WHERE p.organisation_id = :org_id`. The join does not narrow the view, so it was built for the whole platform: `ops/diagnostics/home_page_slow_boards.sql` on the live box showed 374,324 season rows reaching the join to `players` for a club that owns 5,460 (45,459 ms, JIT off).
- **Fix.** Bind `club_player_ids` (`summary_only_seasons.club_player_ids`) and add `pss.player_id = ANY(CAST(:club_player_ids AS uuid[]))` to those four reads. The same query narrowed that way ran in 745 ms on the box (61x).
- **Aggravator, not fixed here.** Commit 28d423f changed the season view's reserve LATERAL to `ga.is_reserve IS TRUE OR g.ca_called_off IS TRUE`. The `OR` stops the planner using the partial index `ix_game_appearances_reserve`; it now probes every game in the season for each season row read (428,760 probes against 7,920, 11x to 19x slower on a throwaway Postgres with the production views). Narrowing to the club's players limits how many rows pay it, but the probe itself is still ~10x dearer per row than before 28d423f. A fix needs the reserve branch and the called-off branch separated without losing the index.
- **Tried and dropped.** Adding the same player-id array inside the `covered_bat` and `covered_bowl` CTEs made things much worse on the test database (batting 0.7s to 87s, bowling 12s to 44s): the planner picked a worse join order. Left as they were.
- **Open.** On a 154-club test database the bowling board still takes ~12s, from a nested loop over every platform game inside `covered_bowl`. Live, bowling is within 3s of the other three boards, so it does not look like the production problem, but time it after deploy.
- **Verified.** Throwaway Postgres 16, production views, shipped route bodies, control run on the previous commit: summary 1.82s to 0.60s, batting 3.02s to 0.95s, fielding 2.69s to 0.62s. 40 board/summary reads across five clubs, all seasons and one season, are identical to the control (all non-empty). `verify_board_games_match_profile` (66), `verify_washout_grid` (11) and `verify_club_pss_and_jit` (31) pass.

## A downward season adjustment against a grade with no placed matches was lost (v9.124.5)

Raised off Leederville CC (20 Oct 2026): "if players adjust down or up, that should be reflected in the milestone tracking". Checked every adjustment shape through `profile_totals` and `_compute_milestones(reconcile=True)` in a real Postgres: career adjustments (over scorecards and over CA's totals), a season adjustment with no grade, one against a grade holding scorecards, runs down across 1,000 and wickets up across 50 all move the figure and the stored milestone (removed when no longer reached, minted when reached), and taking an adjustment away gives the milestone back. One shape did not: a season adjustment of -2 against a grade when CA gives the season only as a total and no scorecard places a match in that grade. `aggregations._attribute_cells` applied it to an empty cell, clamped at zero, and dropped it, so the by-grade grid read 100 where the effective view read 98, and the profile header and every milestone (raised to the grid, raise-only) stayed on 100. The shortfall now comes off `season_unattributed`. Not changed: raise-only (a header is never lowered to the grid) still holds for CA-claims-more players. `backend/verification/verify_milestone_adjustments.py` (21 checks); the control (previous `aggregations.py`) fails exactly the three that name that shape. Board-games-match-profile (66), match coverage (72), washout grid (11), called-off (32), player grade filter (29), milestone figures (81), inferred unplayed (22), season fold (65) and reserve players (69) suites pass.

## The Leaderboard's strike rate minimum dropped imported players from a runs board (v9.128.6.1)

Found while chasing Kalamunda's report (21 Oct 2026) that Christopher Lewis, whose history came in through the historical stats upload, was the leading run scorer on StatLab and absent from the Leaderboard. **This was NOT what hid him**: his screenshot showed him on first paint and gone a moment later, which is the Competition "All" problem in the next entry. It is a real defect of its own and bites only if a club has set a minimum under Club Settings (`organisations.stats_min_rate_innings`).

**Root cause.** `GET /leaderboard/batting` turned an omitted `min_rate_innings` into the club's own number whatever the board was ranked on, and the batting boards apply it as a `WHERE`/`HAVING` on COVERED innings (scorecard innings with a ball count). The page only sends a bar of its own when the sort is strike rate, so on the default runs board the club's number applied silently. A BetterImport book has no scorecards behind it, so its player has zero covered innings and fails any bar above 0, however many runs the book gives them. StatLab applies no such bar, which is why the two disagreed. The same applied to the bowling boards and `min_rate_spells`.

**Fix.** `stats_display.resolve_min_rate_innings` and `resolve_min_rate_spells` take `ranked_on_rate`. The leaderboard route passes `sort_by == "strike_rate"` (batting) and `sort_by == "economy"` (bowling). A club number stands in for an omitted pick only then; any other ranking resolves to 0. A pick the viewer made (pills, an explicit 0, a direct API call) is unchanged on every ranking. `scripts/explain_leaderboard.py` keeps the old default.

**Noticed, not fixed.** The club-default (scoped) bowling branch of `get_bowling_leaderboard_extended` has no `min_rate_spells` clause at all. A club with a junior grade (most) therefore never has its spells bar applied on the default economy board. Fixing it would start dropping players from those boards, which is a product call.

**Proof.** `backend/verification/verify_rate_coverage.py` gains 21 checks (126 in all) that call the shipped route bodies against a real Postgres with the club bar at 5 (batting) and 3 (bowling): a player with 3 covered innings stays on the runs board under the all-seasons, club-scope and picked-grade branches, drops off the strike rate board, comes back on an explicit 0, and drops off a runs board when the viewer picks 5; the player who clears the bar is on every board. The control (previous `stats_display.py` and `leaderboard.py`) fails exactly the four runs/wickets checks and nothing else. Separately the Kalamunda book fixture from `verify_import_through_season.py` was imported and read through the route: with a club bar of 5 the board was empty before the change and lists all four players after it.

## "All" competitions dropped a club's imported history from every board (v9.128.6.4)

Reported by Kalamunda (21 Oct 2026), with a screenshot: Christopher Lewis, their leading run scorer, was on the Leaderboard when it first drew and gone a moment later. The first attempt (previous entry, the strike rate minimum) was a different defect and did not explain a player vanishing after load.

**Root cause.** `useGradeFilters` sends `competitions` = null until the club's data arrives, then, for a club that has the Competition row on, sends the id of EVERY competition it offers as "All" (so All adds up to the competition tabs). The competition axis is an inclusion with no tolerance for a row with no grade (rule 24), and its original reasoning ("a filter is only ever asked for") stopped holding the day "All" began sending the set. A BetterImport book is a career residual with no grade, and a CA season total with no scorecards has none either, so the second request dropped every such player. StatLab applies the filter the same way but the player read on first paint, before the list loaded.

**Fix.** `GradeScope.competitions_all` is true when the pick contains every competition `org_available_competitions` offers (the pills are single-select, so only the page's own All sends the lot). Under it, `clause(..., "aggregate")` keeps a row with no grade for the residual readers (they pass `label_column`) and for `summary_only_seasons_clause` (`ungrouped_ok=True`). A pick of one competition drops them as before, and a grade in NO competition still stays out of All, so All is still not the lifetime total. `formats_only()` carries the flag.

**Not changed.** Records, yearbooks and StatLab family targets that build their own competition fragments instead of `GradeScope.clause` are not read for this; if one reads an import under All differently from the Leaderboard, that is the next suspect.

**Proof.** `backend/verification/verify_competition_all_residuals.py` (18 checks, real Postgres, the shipped Leaderboard route body and `get_career_batting` on the Kalamunda book fixture with two competitions, a scorecard player in each and one in a grade with no competition). Control on the previous `grade_scope.py` and `summary_only_seasons.py`: the six checks that name All fail (Mark 1839, Tim 1187, Simon 74 and Pat 120 all absent) and the single-competition and stays-out checks pass. Stats by competition (136), junior residual scope (26), player grade filter (29), hide juniors (67), Club Room StatLab scope (10) and StatLab player filter (17) pass. Summary-only seasons has one failure, identical on the previous commit.

## Picking a grade on Records and Partnerships took 30 to 45 seconds (v9.129.1.1)

Reported by the owner (22 Oct 2026): Leaderboards, Records and Partnerships "taking forever to load, up to 45 seconds sometimes", on a box whose deploy build was also slow.

**Found.** `grades` has no index on `name`. The "has the club renamed this grade" lookup (`gr2.name = X AND display_name_override IS NOT NULL`) therefore read every grade on the platform, once per row, in Records' `top_partnerships`, the picked-grade `_grade_match` EXISTS, the Leaderboard grade grid (`_GRID_GRADE_NAME_JOINS`), StatLab and competition stats. The v9.12x `_GRADE_NAMES_CTE` fix (rule 38c) only cut the row count for two boards; the lookup itself was still a scan, and every other copy was untouched.

**Fix.** Migration 358 adds partial index `ix_grades_name_override`. No query text changed, so no figure changes. `deploy.sh` also stops forcing `--no-cache` (see the platform guide).

**Measured** on the `verify_records_partnership_grade_names.py` database (~31,000 grades, 30,000 partnerships, 60 seasons): picked grade 32.7s to 0.7s, default view 2.7s to 1.5s, picked season and alias grade unchanged. The payload for all four variants is byte-identical before and after (`json` dump compared with `cmp`). Control (`NO_INDEX=1 REUSE=1`): the picked-grade check fails at 26.7s and the index-exists check fails.

**Not measured.** The Leaderboard routes and the grid loader were NOT run at scale in this change (the seed has no innings). They use the same lookup shape and should gain, but check `python -m app.scripts.explain_leaderboard <org>` on the box before and after, and `?debug_timing=1` on Records.

## Records: a partnership row opens its scorecard (v9.129.5.1)

Asked for: on the partnerships leaderboard, click a row and land on the scorecard. The records route sent no match id with a stand, so there was nothing to open.

- Backend: `game_id` added to the top 25, per-wicket (base CTE and final select) and per-grade (base CTE and ranked select) partnership queries in `routers/records.py`, and to `normalise_partnership`. Hand-typed records carry `game_id: None`. The merge of typed and real stands appends game rows first, sorts and de-dups with a stable sort, so an identical typed record is the one dropped and the real stand keeps its link (checked).
- Frontend: `GameRow` in `Records.jsx` replaces the `<tr>` of the four partnership tables. A click that did not land on a link opens `/games/{id}`; player names still go to the player; Enter opens it from the keyboard; a row with no match is a plain row.
- Not changed: StatLab's partnership list already carries `game_id`; the Yearbook partnership block is narrative and was left alone.
- Proof: `verify_records_partnership_game_link.py` (11 checks, real Postgres, shipped `get_records` and `get_scorecard`; control against the previous `records.py` fails 9 of 11 with `<absent>`), `verify_records_partnership_click_browser.mjs` (14 checks in Chromium, stubbed API, all four tables, name click, keyboard, typed row inert, 390px; control against the previous `Records.jsx` fails because no row is a link), `verify_club_records.py` (93) and `verify_records_partnership_grade_names.py` (9) unchanged and passing.
- Not verified: the live Records page with real data; which table a visitor expects to click first (the all-time table lists wicket 1's best, which may be a typed record with no match).



## v9.129.16: a linked match counted once in the by-grade grid

- Report: Payneham, Pavara's profile Matches read 153, then 148 after a merge. His season total was 76. `get_player_team_breakdown` showed season cells such as `{'NEJCA - U/14 Division 3': 15, 'U14 Knights': 14}`: the same linked matches under both names.
- Cause: `_grid_inputs` takes `max(held, CA per-grade claim)` per (season, grade NAME). A club card that is the shown copy of a linked pair was held under its own grade name, CA's claim sits under the synced game's grade name, so the two never met and the totals added. The header is raised to the grid total, so the inflated grid reached the profile, the by-grade table and the leaderboard M column.
- Fix: the four grid reads of `v_effective_games` that join `grades` (per-season-grade held games, the scoped-season check, named-not-played, the by-grade table) now join the grade of the linked synced game when the row is a manual card and that grade is in one of this club's seasons (`_GRID_TWIN_JOINS`, `_GRID_GR_JOIN`). Unlinked cards keep their own grade.
- Checks: `verify_grid_linked_card_grade.py` (9). On the previous commit 3 pass and 6 fail: grid 6 not 3, two grade names, header 6, board value missing, mixed 2 CA + 3 club. The board check calls `grid_matches_for_players`, the call the boards make, because the batting board lists only players with a batting row. Washout grid, called-off, match coverage, grade filter, season fold, board/profile match, reserves, inferred unplayed, milestone adjustments and import-through-season suites all pass unchanged.
- Not verified: live figures. Other clubs with linked pairs under different grade names (Shoalwater included) will see Matches fall to the true count after deploy; nothing stored changes.


## v9.129.27: a same-club fixture counted once in the by-grade grid

- Report: after v9.129.16 Pavara's grid read 84 against 82 expected (CA per-grade claims 17, 18, 18, 9, 15, 1; he holds 13 in 2024/25 against CA's 9). Two cells of 1 were left over: `U10 Blue` in 2021/22 and `Women 1st Grade` in 2022/23.
- Cause: both are Payneham v Payneham fixtures. `inspect_player_matches` showed one synced game (his figures identical to his own card) linked to the OTHER side's card, so it is hidden; his side's card was either unlinked (2022-03-04) or linked to an unrelated Women 1st Grade game with no batters in common (2022-12-04). The card kept its own grade name, so it sat beside CA's claim instead of inside it.
- Fix: `_grid_shadow_cte` and `_GRID_SHADOW_JOIN` (see guide 30b). Evidence required: the player is named in the hidden game, the card hiding it does not hold the player, and the player's own card is within three days.
- Checks: `verify_grid_linked_card_grade.py` 16. On the previous commit 5 fail, and the failing cell is the one seen live: `{'U14 Knights': 1, 'NEJCA - U/14 Division 3': 3}`. A stranger's card on the same day (not named in the hidden game) keeps its own grade. Ten grid suites and import-through-season pass unchanged.
- Not verified: the live figure; how many other players are affected; query cost on a roster-sized board request (the shadow set is small by construction: displaced games only).


## v9.129.32.1: a late withdrawal stops counting as a match played

- Report: Applecross's Nuwani Jayaweera read 51 matches on her profile against Cricket Australia's 50 (play.cricket's Applecross filter shows 50, one more game for another club). The first guess was a game for Wanneroo; the data said otherwise.
- Evidence: `diagnose_games_played` showed CA's stored matches at 50 and the scorecards we hold at 50, with two seasons disagreeing in opposite directions. 2026/27 held 3 against CA's 2 (Phoenix v Applecross A, 11 Oct, no batting, bowling or fielding row), and 2021/22 held 12 against CA's 13. The profile header takes the higher figure per season and grade (`raise_games_to_grid_total`), so 3 + 8 + 4 + 7 + 12 + 13 + 4 = 51. The appearance row had `is_reserve` and `sheet_slot` both NULL (never judged, so read as played). CA's match summary on play.cricket names nine Applecross players and she is not one of them; the club says she withdrew late.
- Cause: the sync writes one appearance per name on the sheet it reads, judges it only once CA calls the game COMPLETED, and `participant_relink` adds rows but never deletes one. A row written from a pre-game sheet stayed for ever. `audit_twelfth_man` called her `NOT_ON_SHEET`, which also covers a person CA lists under a different id, so that code alone could not be used to remove anyone.
- Fix: `reserve_players.classify_withdrawal` (`WITHDRAWN`, `SAME_NAME_ON_SHEET`, `card_is_settled`, `WITHDRAWN_MAX_SHARE`), `services/withdrawn_appearances.py` called from `sync.py` for games inside `REREAD_DAYS`, and `backfill_reserve_flags` (withdrawals listed separately, same-name cases named, a damaged-card guard, `--restore` accepts the sync's audit entries). No migration: the mark is `is_reserve` TRUE with `sheet_slot` NULL. `audit_twelfth_man` now prints the refined codes.
- Checks: `verify_withdrawn_appearances.py` 47 (the profile header, season row, guards, audit trail, backfill plan, apply and restore) and `verify_withdrawn_appearances_sync.py` 13 (the real `sync_grassroots_game_level_data` run twice over one game). On the previous commit the first reads 11 beside CA's 10 and 17 of its checks fail, the second leaves Wanda's row NULL and fails 5. The reserve (69), twelfth-man audit (38), relink (38), reread, repair, dropped-player, season top-up, milestone, fow-override, live-refresh and Fantasy live-sync suites pass unchanged. `verify_dangling_merge_redirect` fails one check (an int32 overflow in its own fixture) on the previous commit too.
- Not verified: live figures. After deploy run `backfill_reserve_flags applecross --year 2026`, then without `--year`, read the withdrawn list, and apply with `--expect` and `--by`. A name CA lists under another id and that the club has two players for is left alone by design, so some stale rows will remain.

## v9.131.0: premierships fill in from grand final scorecards

- Ask: a Premiership was a hand-typed honour with no link to the grand final scorecard, and the Premierships page built only from those typed rows. The club wanted a won grand final to add the honour to every player in the side, link it to the scorecard and fill in the Premierships page.
- Finding: `games.is_final` only means the round name contains "final", so it cannot tell a grand final from a semi. The name was never stored. Most of the app (yearbooks, website boards, player cards, StatLab, the Premierships service) reads `player_achievements` directly, so an honour worked out on read would have meant changing each reader.
- Fix: migration 365 adds `games.round_name`, `player_achievements.linked_game_id` and `auto_created`, and `premiership_auto_exclusions`. The sync stores the round label (constructor and the bulk pass). `services/premierships.py` reads the club's won grand finals and keeps one automatic Premiership row per player who played, links a matching hand-typed row instead of doubling it, and removes only what it wrote. The player badge, the Premierships card and the scorecard all link through `linked_game_id`; `GET /honours/games/{id}/premierships` feeds the scorecard banner.
- Decisions: a draw or a game with no winner awards nothing and is listed for a person. An in-house final (both sides the club's own) is skipped. A 12th man who did not play and a person who asked to be removed are left out. A club that wants either adds the honour by hand, and the reconcile never removes a hand-typed row.
- Checks: `verify_premierships_auto.py` 60 against a real Postgres (control on the previous commit fails the won-grand-final check: nothing is written from the scorecard). `verify_premierships_auto_browser.mjs` 42 (Premierships page, scorecard banner, Awards panel, profile badge, 390px). `verify_club_room_honours`, `verify_honour_board_caps`, `verify_honour_board_layout` and `verify_club_room_award_slides` pass unchanged. `audit_route_access` output is identical before and after.
- Not verified: live data. After deploy run `python -m app.scripts.backfill_round_names <club> --apply --premierships` for a club whose grand finals are older than its last full sync, then read the Premierships page against the club's own record.

## v9.131.2.1: premierships skip a hidden junior programme

- Finding: the first Shoalwater Bay dry run listed Under 13, Under 15 and Year 10-11 grand finals. The reconcile did not read `hide_juniors`, so a club hiding its juniors would have had every child in a junior flag named on the public Premierships page.
- Fix: `grand_final_wins` drops a game whose grade is a hidden junior grade, and the plan removes automatic rows already written for one. Hand-typed rows are never touched.
- Checks: `verify_premierships_auto.py` section 9b (65 total). The control run on the previous `premierships.py` fails two checks: the junior honours stay with the switch on, and the junior win is still counted.

## v9.131.2.1 follow-up: new clubs and every existing club

- Ask: make sure a newly synced club gets automatic premierships on its first sync, and give a script that does the same for every existing club.
- New clubs: no code change was needed. `sync.sync_organisation` is the only gate (scheduler full and incremental, the onboarding and self-serve sync, Sync Now, Full Rebuild), and it stores `round_name` (constructor and bulk pass) and then runs the reconcile. `verify_new_club_premiership_sync.py` proves it through the real wrapper with only CA stubbed: first sync, second sync, a club that synced before round names existed (an ordinary sync names its games and writes honours), and the nightly incremental run. The control on the commit before this work fails 8 of 12.
- Existing clubs: `backfill_round_names all` rewritten. It lists only clubs with an unnamed final, reads each DISTINCT grade once for the whole run (clubs in a grade share one CA match list), stays under `--max-grades`, finishes whole clubs, spaces calls with `--pause`, and carries on where it stopped. A grade CA returns nothing for is not marked done and is read again next run. `sync_premierships all` now only visits clubs with a named final or an automatic honour. `verify_backfill_round_names_all.py` (20) covers the shared read, the budget, resuming, a failing grade and no doubled honours.
- Not verified: live volume. Start with `all` as a dry run, then `--apply --premierships --max-grades 400` repeatedly, and read the "read from CA" figure against the number of clubs.

## v9.131.4: premierships matched by person and year, and an editor on the page

- Report: after the Applecross backfill the Premierships page showed most flags twice: the club's typed card ("2nd XI", "3rd Grade Two Day Premiership", 13 players with Captain / Player of the Match, 12th and 13th Man) and an automatic card under the grade name ("3rd Grade", 11 players). 20 of 21 flag years. The all-clubs run was stopped before it wrote the same for other clubs.
- Cause: a typed flag was matched to a win only when its SUBCATEGORY equalled the grade name. Applecross types the team in the subcategory and the competition in the award. The earlier duplicate check (same season and grade on two cards) could not see it because the two cards carried different team names.
- Fix: `plan` matches per person and year (subcategory or award label, word-prefix, name-only rows by name, typed >= wins counts as those wins), supersedes our twin without the mass-removal guard, and never guesses when typed flags are fewer than wins. The next reconcile of an affected club removes its duplicates: `sync_premierships <club> --apply`. A typed or edited row is no longer unlinked because the player is off the sheet.
- Ask: the club must be able to add 12th and 13th man and Player of the Match to a card. `edit_squad` and the Edit squad panel do it for a card linked to a scorecard; a flag with no link is still edited from Admin, Awards.
- Checks: `verify_premierships_auto.py` 89 (sections 9c and 9d; the control on the previous `premierships.py` fails 7 of the Applecross checks), `verify_premierships_auto_browser.mjs` 68 (editor requests on the wire, public sees no editor, 390px), the honour board, club room and sync suites unchanged.
- Not verified: live Applecross. After deploy run `sync_premierships applecross-cricket-club` (dry run), read `supersede` against the 310 automatic rows written, then `--apply`.

An abandoned game with play counts (29 Oct 2026, v9.134.5): Applecross, Shaylyn Wijesinghe, 97 against Cricket Australia's 98. The missing game was Forrestfield Hawks Maroon v Applecross A, 19 Oct 2025, status ABANDONED, Applecross A 0 for 17 (13 off the bat, 1.4 overs), she was named at slot 4 and had not batted. `NOT_PLAYED_STATUSES` took every ABANDONED game off a named-only player, so CA's 15 for 2025/26 read 14 here. Every other season matched CA (55 on her old id, 42 + 1 on the Johnson id), checked by walking every grade of every season for both participant ids and reading CA's season counts. New `game_status.abandoned_without_play_sql(status_expr, game_id_expr)`: CANCELLED always off, ABANDONED off only when no innings scored, no real batting line and no bowling spell is on the game. Used by `not_played_game_sql`, `called_off_sql`, and the live `v_effective_player_season_stats` (the `unplayed` subtraction, the reserve and `held_games` probes) and the grade-grid `player_games` CTE in `superseded_ddl.STATEMENTS` through `__OFF_g__`, `__OFF_xg__`, `__OFF_ag__` placeholders replaced at import. DOWNGRADE keeps the old text. NOT changed: `ca_called_off` (COMPLETED with both teams ABANDONED; Leederville, 14 Nov 2020, CA leaves named-only players out even after 19 to 22 overs), and the raw `NOT IN ('ABANDONED','CANCELLED')` filters in social debuts, milestone and player-card queries. Fees follow `appearance_counts_as_match`, so the player is charged a match day for such a game. Parsed with pglast (25 statements, 0 failures) and NOT run against Postgres from the sandbox. Check: `verify_inferred_unplayed.py` gained `abandoned_after_play` (counts) and `cancelled_after_play` (does not); run it, and `verify_washout_grid.py`, `verify_called_off_games.py` and `verify_fees_aggregate_players.py` for regressions, control against the previous `game_status.py` and `superseded_ddl.py`.

Matches column on the profile's season tables (29 Oct 2026, v9.134.4): `PlayerProfile.jsx` Batting, Bowling and Fielding "SEASON BY SEASON" tables gained a sortable MATCHES column from `seasons[].matches`, the same figure the profile header uses. Frontend only; the min widths of the three tables went up with it so the phone view still scrolls sideways rather than squeezing.

## Club grades in the Add honour forms (v9.135.1, Oct 2026)

Shoalwater Bay's 1995/96 C2 premiership team came from a bulk season import with no scorecards, so it could not be made by marking a Manual Games match as the grand final. The club added the ten players under Awards, Premiership, and found the Subcategory / Grade list offered only the award setup's starter set (1st, 2nd, 3rd XI), so they filed it under "3rd XI". The club chose Awards over a manual game on purpose: a manual game would have added a game to those players' totals, an honour does not.

The list comes from `org_award_definitions`, which a club seeds from a template and then edits. It is not built from the grades the club plays in. Fix: `addClubGrades` appends the club's grades from `api.getOrgGrades` for Premiership and Club Award (case-insensitive, never repeating a setup entry, before "Other..."), and `defaultTeamAwards` gives a club grade the setup does not mention the usual team awards (Premiership, Player of the Grand Final, Captain, 12th Man, 13th Man; the grade awards for Club Award). A grade the setup does define keeps the setup's own awards. Applied in `AchievementsAdmin` (Add, Bulk add, Edit) and the Add honour form on `PlayerProfile`. Nothing is written for the club: existing honours keep the subcategory they were saved with. `verify_award_club_grades_browser.mjs` (11 checks; control on the previous frontend fails the 4 grade checks and shows exactly the list the club saw).



## v9.135.3: a failed player load no longer sticks to the next player

- Report (Payneham, Neil): opening "M Zia" from the search box showed "Error: Player not found". The record exists (active, public, not privacy-hidden, no merge log) and on the live system both `/players/<id>` and `/players/<id>/stats` return 200 anonymously for M Zia and MYB Zia, with `hide_juniors` off. A local reproduction with the same shape of data also returned 200.
- Found while tracing it: `usePlayerStats` never reset `error`, and `/players/:playerId` is one mounted route, so one failed load (any cause) drew its error over every player opened from the search box or a teammate link until a full reload. Also, a late reply from a player already left could overwrite the current one.
- Fix: the effect clears `error` at the start of each load and ignores a reply once cleaned up.
- Checks: `verify_player_profile_error_clears_browser.mjs` 5 (control on the previous hook fails 2: B not drawn, A's error still showing). Not verified: what failed the first load on Neil's browser. It is not data (the live reads are 200), so a one-off network or deploy-window failure that the old hook then kept on screen is the likely reading. If it recurs after this release, capture the failing request in the browser's network tab.

## Captains and keepers on hand-entered games count in the stats (v9.137.1, Oct 2026)

Shoalwater Bay checked the captains and wicketkeepers added in v9.135.0: they showed on the matches (Manual Games) but not in Records > Captains > Batting, all seasons or A grade (A grade 2000/01 and 2001/02, Rick Appleby, Ken Staines, Allan Godfrey). Every captain and keeper lens joined `game_appearances.is_captain` or `is_wicket_keeper`, and a hand-entered or imported game has no rows in that table; its roles live in `manual_game_roles`.

Fix: `v_game_roles` (migration 382) is the synced flags UNION ALL the manual roles, only flagged rows, one per game and player, with the game ids the effective views give (a manual game's own id). The eight captain joins in `aggregations` (the `captain_only` leaderboard paths), the two in Records (`captain_bat_join`, `captain_bowl_join`) and a new `_club_roles` temp table for Records' most-matches-as-captain boards (also added to the `_club_games` set, so a captain who did not bat still counts the match), six in a player's captain record, and StatLab's 37 `LEFT JOIN ... gap` joins (all use only `game_id`, `player_id`, `is_captain`, `is_wicket_keeper`) read the view. The roster arm of StatLab's matches count (`gap0`) is left on `game_appearances`: it is a played-the-match rule, not a role. The harness helper `_view_ddl.view_statements()` now also yields `v_game_roles`, so the 60-odd suites that build the views keep working.

Proof. `verify_captain_stats_manual.py` (18 checks, real Postgres, shipped route bodies): a synced captain and three hand-entered games, one of them a captain who did not bat. Records captain batting (all seasons and a picked grade), most matches as captain, the Leaderboard filter, a player's captain record, StatLab captain-only and keeper-only. Control on the previous code fails 10 and reads 50 runs for Anne (the synced game alone) and nothing for Beth, which is what the club saw. StatLab alone on the previous code fails its two checks. Neighbouring suites that read Records pass: `verify_board_games_match_profile` 66, `verify_club_records` 93, `verify_hide_juniors` 67, `verify_player_season_fold` 65, `verify_rate_coverage` 126, `verify_milestone_grade_schemes` 56, `verify_milestone_scheme` 38, `verify_records_timing` 47, `verify_records_partnership_game_link` 11, `verify_manual_game_roles` 57.


## v9.138.0: best bowling reads wickets and runs for hand-entered bowling

- Report (Hamilton Veterans): the best bowling "is not noted with the normal wickets/runs but just the number of wickets".
- Cause: the profile, leaderboard and player list print `best_bowling_figures` and fall back to "N wickets" only when that string is missing. `v_effective_player_season_stats` hard-coded `NULL::text AS best_bowling_figures` in two branches, the `manual_game` roll-up and the `api_scorecard` roll-up, so a club whose bowling is typed in never had figures whatever it entered. Hamilton is that club. Cricket Australia's own season rows and a typed adjustment's "Best figures" box were the only sources that carried the string.
- Fix: both branches now build `wickets-runs` from the best spell (`ARRAY_AGG(... ORDER BY wickets DESC, runs ASC) FILTER (WHERE wickets > 0)`), in `services/superseded_ddl.STATEMENTS` only (the DOWNGRADE copy is left as it was). A bowler with no wicket gets no figures, as before. No migration: the lifespan re-applies that module each boot.
- Second defect found on the way: `aggregations.get_career_bowling` chose the figures from the rows that HAD figures, so a career best of 6 typed as an adjustment with no figures printed the 5-wicket season's `5-18` beside it. It now takes the figures from the row that holds the best wicket count, or none (the page then says "6 wickets", which is true).
- Not changed: the scoped path and the season-by-season path build figures their own way; the adjustment form still has separate "Best wickets" and "Best figures" boxes, so a typed adjustment with only the wickets still reads "N wickets".
- Checks: `verify_best_bowling_figures.py` (15, real Postgres, shipped `get_career_bowling` over `superseded_ddl.STATEMENTS`). Control on the previous code fails the three reported behaviours (manual roll-up, re-sourced roll-up, career). The aggregator guard is proved separately: fixed views with the old aggregator fail the TRAP check (prints 5-18 beside 6 wickets). The file also checks a hand-entered game with a player from each side on the card gives both a match and their runs. Neighbours: `verify_club_pss_and_jit` 31, `verify_player_season_fold` 65, `verify_stats_by_competition` 136, `verify_called_off_games` 32. `verify_shared_fixture_stats` fails one check ("every category counts all ten") on the previous commit as well; not caused by this change.

## Records keeps a club's history and typed scores under a lens (v9.137.2.3)

Reported by Kalamunda (1 Nov 2026), a week after the Leaderboard fix for the same players: on Records, their top run scorer and wicket takers were missing, and the highest individual score and highest partnerships they had just typed in did not show.

**Cause.** Kalamunda runs juniors, so the default grade lens is active for every viewer, and the page sends the whole competition list once it loads. An active lens sends Records down its per-innings path. That path has no pass for a history-book import, a hand-typed season adjustment, the career lump or a season CA reports with no scorecards, and `get_records` said so in a comment ("aggregate-only residuals sit out a filtered board") and never added them back. The Leaderboard does (`aggregations._residual_totals_cte`). Separately, Highest Individual Scores reads per-innings rows on every path, so a high score typed under Manual Entries, Adjustments never reached it with or without a lens.

**Change.** New `services/records_residuals.py` (rule 38e). `summary_only_seasons.held_years_cte` takes `rels=` so Records can read its own `_club_*` copies; the default still reads the views.

**Not reproduced.** The typed partnership record (`manual_partnership_records`) shows on the board in the harness under both requests the page makes, with the default lens and with every competition id. Nothing in `get_records` filters a typed stand by lens, and `player_visibility.prune_hidden` does not touch it (its keys are `batter1_id`/`batter2_id` and the payload is normalised to `player1_id`/`player2_id` first, so a stand naming a hidden player is not pruned either). If Kalamunda still cannot see theirs, the next step is their rows: `season_year`, `grade_name`, and whether a season or grade is picked on the page (a typed row is filtered by both).

**Proof.** `backend/verification/verify_records_history_under_filters.py` (26 checks, real Postgres, shipped `get_records` route body, Kalamunda history-book fixture plus a junior grade, two competitions, a typed adjustment with a 187 and a typed 241 stand). Control on the previous commit: the history-book players are absent from runs and wickets, and the typed 187 is missing (10 of the first 17 checks fail, nothing crashes). After: all pass, including a one-competition pick leaving the history out as the Leaderboard does, the no-lens path listing the typed 187 once, and Records agreeing with the Leaderboard on a player's wickets. Neighbouring suites unchanged: `verify_records_matches_played` 28, `verify_records_timing` 47, `verify_club_pss_and_jit` 31, `verify_club_room_records` 24, `verify_competition_all_residuals` 18, `verify_records_partnership_game_link` 11, `verify_board_games_match_profile` 66.

## v9.139.1: Milestones lens (dormant grades, unfielded grades, age group and last played filters)

**Reported.** A player showed as one game short of 50 in 1st Grade on the Milestones page and had not played 1st Grade for over twenty years. The club also asked for a Juniors (and similar) filter and a "since last played" filter, and for a grade the club has no side in this season to stop showing milestones.

**Cause.** The grade scan on the admin report and the Records grade view judged a player "active" on any season row at the club in the last three years, which says nothing about which grade they play. A 1st Grade tally from 2006 stayed in reach while the player turned out in 3rd Grade. `milestone_scan.grade_milestones` (the notification scan) already had the "last game in the grade" rule; the two Milestones screens and the profile card did not.

**Change.** New `services/milestone_activity.py`: `GradeActivity` (the grades the club has a row for in its newest season, folded through merges, display names and sponsor suffixes; `is_fielded` keeps everything when it cannot judge), `played_recently` (last game on or after 1 Jan two years back; an undated game keeps the row), `profile_grade_ok` (the profile has season years, not dates), and `annotate_players` (per item `last_played_season` and `age_groups`, derived on read from the profile's season rows and scorecards). Applied to UPCOMING grade milestones only, on the admin report, the Records grade view, the player profile card and `grade_milestones`; reached milestones are history and stay. `ACTIVE_SEASON_YEARS` now lives in `milestone_activity` (`milestone_scan` re-exports it). Both Milestones payloads gain `lens: {current_season, age_groups}`; the screens share `components/MilestoneLensFilters.jsx` and `lib/milestoneLens.js` (client side filtering, no extra request).

**Choices.** Age group is the grade categories of the grades a player turned out in during their NEWEST season (so a 25 year old who played Under 16s once at 14 is not a junior), taken from `org_grade_category_sets`; a player with no scorecard reads senior, as an unclassified grade does everywhere else. The Last played filter counts seasons back from the club's newest season and never hides a player with no season. "Fielded this season" is a grade row in the club's newest season, so before the new season is published it reads last season's grades.

**Caught by the real database.** `game_status.not_played_game_sql` must be given the raw `games` row. Passing `v_effective_games` fails with `column g.ca_called_off does not exist` (the view does not carry it); join `games ag` as `aggregations` does. The two milestone harnesses that reach `annotate_players` needed `games.ca_called_off` added from `services/superseded_ddl`.

**Proof.** `backend/verification/verify_milestone_lens.py` (34 checks, real Postgres, shipped route bodies and the grade scan). Control on the previous commit: 9 pass and 17 fail, exactly the reported 1-to-go rows on the admin report, Records, the profile and the scan, plus the missing lens fields, no crash. After: 34/0, including the club's current 1st Grade player staying one game from 50 and a reached 50 from twenty years ago staying on the list. Neighbours unchanged: `verify_milestone_grade_schemes` 56, `verify_milestone_scheme` 38, `verify_milestone_figures` 81. `verify_upcoming_milestones.py` and `verify_notifications.py` already fail on the previous commit (their harness has no `season_aliases` table), so they were not touched. Browser: `frontend/verification/verify_milestone_lens_browser.mjs` (28 checks, API stubbed, 390px no overflow); control on the previous build fails the 9 filter checks.


## StatLab: slow player reports and the team records (v9.139.2)

**Asked.** "We're missing some team records in StatLab, things like Biggest Team Chases and other interesting reports. Also it is VERY slow loading reports."

**Slow.** Measured on a built platform (36,000 games, 790,000 innings, 477,000 season rows, the club under test one of 61), the first load of a player report cost: `player_career` 25s, `player_grade` 13s, `player_season` 6s, `player_career` with any filter 5 to 6s. Two causes, both the "view joined to `players` to reach one club" shape the Records page already fixed with `_club_*` copies (rules 38b, 38c).
1. `_grid_lookup` (the `matches` column, rule 47a) called `grid_matches_for_players` with no `rels`, in chunks of 300 players, each chunk reading the three per-innings views directly: about 10s a chunk, two chunks for a 600-player club. The 120s cache hid it on a repeat, so the slowness showed as "first load of every filter".
2. `covered_bat` / `covered_bowl` (rates), the season-totals read and `_player_agg_innings_cte` (every filtered report, and the whole grade table) read `v_effective_*` joined to `players`.

**Fix.** `services/statlab_rows.py`: `ensure_club_rows` copies the club's rows (`_sl_bi`, `_sl_bs`, `_sl_fs`, `_sl_roles`, `_sl_pss`, `_sl_ga`, `_sl_games`) into `ON COMMIT DROP` temp tables once per request and `ANALYZE`s them; `rewrite` swaps the view names for the copies in the SQL; `run_on_copies` runs it under `SET LOCAL enable_nestloop = off` around that one statement. The career, season and grade reports go through it, and `_grid_lookup` passes the copies as `rels`. Every rewritten query already joined `players` on `organisation_id = :org_id`, so the copies (the view's rows for the club's players) change no figure. After: 0.2 to 1.6s cold, rows byte-identical to the previous code across eleven reports.

**Two traps found on the way.**
- `game_universe` (a CTE read four or five times) is estimated at 934 rows against 6,000 actual, and the planner joined `players` to it first, a 600 x 6,000 Cartesian product, 8s. The live reports now build it as a temp table called `game_universe` (`materialize_universe`, `_player_agg_innings_cte(materialized=True)` leaves the CTE out) so it is counted, and the `appear` CTE hands `players` on as ONE fenced relation (`SELECT pg0.game_id, pp.* ... OFFSET 0`) so no Cartesian join exists to choose. `pp.*` is load-bearing: the Gender, role, overseas and award filters read `p.<column>`, and a four-column fence broke the Gender filter (caught by `verify_club_room_statlab_scope.py`).
- `enable_nestloop = off` is not a free choice here. Each unavoidable nested loop carries a 1e10 penalty, so with it off the planner minimises the NUMBER of nested loops, not the cost. With it on, the same grade report took 49 to 58s. Neither setting is right for the unmaterialised CTE; the materialised temp table is what made the planner's choice sound.

**Not fixed (follow-ups).** `raise_board_games_to_grid` on the Leaderboard routes, BetterIQ's player list and `milestone_totals` still call `grid_matches_for_players` with no `rels` and pay the same ~10s per 300 players on a big club. The same copy-once fix applies. StatLab's other targets (`innings_list`, `spell_list`, `match_list`, `team_innings_list`, the derived reports) were 0.4 to 1.3s on the same platform and were left on the views.

**Team records.** `team_innings_list` gains `target`, `is_chase`, `is_defended`, `won` and an `against` column; `match_list` gains `match_runs` (both sides added). A chase is the LAST innings of a match its batting side WON, innings number 2 or more, and the target is the other side's runs less the chasing side's own earlier runs, plus one, so a two-day game's fourth-innings chase reads 200 + 150 - 250 + 1 = 101. `is_chase` also requires `runs >= target` so a bad card cannot report a chase it did not make. A defended total is the first innings of a two-innings match its side won. Windows partition by game and `club_team` so a fixture between two of the club's own sides is not added twice. The target is exact only where `games.innings_totals` holds every innings; otherwise it uses the bat and bowl sums, which read low by the extras (the same fallback `team_innings_list` already used for runs; `is_exact` says which). The Team innings table also had no header case and showed a blank NAME column; it now reads TEAM, VS, GRADE, DATE, OUR RESULT. `result` there is from OUR side's view, for the opposition's rows too.

**Proof.** `backend/verification/verify_statlab_team_records.py` (20 checks, hand-built games with known answers: a one-day chase, a chase against us, a defended total, a two-day fourth-innings chase, a short chase, a draw). Control on the previous `statlab.py`: 3 pass, 17 fail (it silently ignores the unknown fields and returns every innings). `backend/verification/verify_statlab_speed.py` (33 checks; builds the platform in about 80s; `DUMP=` and `CONTROL=1 REUSE=1` for the byte comparison): new 0.1 to 1.6s, previous 9 to 11s for the career reports, dumps identical. `frontend/verification/verify_statlab_team_records_browser.mjs` (26 checks, API stubbed, 390px no overflow); control on the previous build fails the preset, sort, filter and header checks. `verify_statlab_player_filter.py` 17 and `verify_club_room_statlab_scope.py` 10 pass. `verify_rate_coverage_everywhere.py` has one failure ("captain: the section runs at all", `'Depends' object has no attribute 'execute'`) that is identical on the previous commit.

## StatLab team rows open the scorecard (v9.139.2.1)

Asked: "for the team ones, we should be able to click through to the scorecard of the corresponding match." `team_innings_list` and `match_list` rows already carried `game_id`, so this is frontend only: `ResultsTable` makes a row in `SCORECARD_TARGETS` (those two tables, never a derived report) open `/games/{game_id}`, with the same click, keyboard and "a click on a link still goes to the link" rules as Records' `GameRow`. Player, season, grade, innings and spell tables are unchanged. Proof: `verify_statlab_team_records_browser.mjs` (32 checks); control on the previous build fails the three click-through checks.

## Closest wins, by runs and by wickets (v9.139.2.2)

Asked: the "Closest wins" report was probably wrong, because it looks at chases won by a run; make it Closest wins (Runs), defending a total (must bat first), and Closest wins (Wickets), the one-wicket wins. Right: the old preset sorted `match_list.margin_runs` (our whole-match runs less theirs) ascending, which for a chase is not a margin. A margin has a unit that depends on who batted last. `team_innings_list` gains `won_by_runs` (the winning side's LAST innings, only when the other side batted after it, side total less the other side's total, over the whole match, so a two-day win reads on both innings' worth) and `won_by_wickets` (a successful chase, 10 less the wickets it lost, NULL at 10 or more). Each is NULL on every other row and on a loss or draw, so a filter on one lists only wins of that kind and there is one row per match. The other side's rows carry THEIR margin (their G2 chase reads 5 wickets on their row). Presets replace "Closest wins" with `Closest wins (Runs)` and `Closest wins (Wickets)`. `Biggest winning margins` and `Biggest defeats` still use the whole-match difference and have the same flaw for chases (left as asked, flagged to the user). Proof: `verify_statlab_team_records.py` now 27 checks (G7 and G8 one- and three-wicket chases, G9 a two-run defence, G10 a two-day win from batting first); control on the previous `statlab.py` fails 6; `verify_statlab_team_records_browser.mjs` 37 checks.

## Biggest wins and defeats, by runs and by wickets (v9.139.2.3)

Asked to fix `Biggest winning margins` and `Biggest defeats` the same way as Closest wins (v9.139.2.2): both sorted `match_list.margin_runs`, the whole-match run difference, which has no meaning for a chase. No backend change; the margins already sit on `team_innings_list`. Presets: `Biggest wins (Runs)` and `(Wickets)` read OUR rows (`is_ours = 1`, `won_by_runs` or `won_by_wickets` > 0, descending); `Biggest defeats (Runs)` and `(Wickets)` read the OPPOSITION's rows (`is_ours = 0`), because a defeat is their win and the margin is theirs. Check: `verify_statlab_team_records.py` 32 (G4's two-day fourth-innings chase at 102/2 is an 8-wicket defeat); `verify_statlab_team_records_browser.mjs` 50, control on the previous build fails 11.

## StatLab teammate pair reports (v9.143.7)

Asked: "In statlab, we should be able to do reports like find out which players have played the most games together, see lists of players who have dismissals together (one is the bowler, the other is the fielder and filter to see wicketkeepers too) and other interesting cool stats."

Five new derived reports in a new `Teammates & Pairs` menu group, all in `services/statlab.py` beside `derived_bowler_fielder_combo`:

- `games_together` and `win_rate_together` (`_games_together_rows`). A pair's game is the same four-source union StatLab's `appear` CTE uses (innings, spell, fielding row, roster line under `appearance_counts_as_match`), so a pair's games never disagree with either player's MATCHES. The side comes from the roster line's `team_name`; a player with no roster line (imported or hand-typed match) takes his partner's side; a game where neither side is known is a game together with no result. `win_pct` is wins over `sided_games`, never over every game, and the floor on the win-rate report (`context.min_games`, default 10) is also on `sided_games`. An intra-club fixture puts two rows per game in `game_universe`: the two club sides never pair across, and every pair read joins `SELECT DISTINCT game_id`. It runs through `run_on_copies` (3.5s on 6,000 games and 84,000 roster lines; the self-join is about 546,000 pair rows).
- `bowler_fielder_dismissals`. Reads `v_effective_bowler_wickets`, only 'caught' and 'stumped' rows (the only two with a fielder). `context.fielder_role`: `keeper` is `stumped OR caught_behind IS TRUE`; `fielder` is `caught AND caught_behind IS FALSE`; anything else reads as all. A catch with `caught_behind` NULL (before migration 076) is in neither narrowed view, so keeper figures are a floor. The old `bowler_fielder_combo` stays registered (saved reports use its key) but is out of the menu. The new one drops that report's `merge_logs` canonical map: a merge moves `bowler_wicket_ids` and `fielder_wicket_ids` itself.
- `opening_bowling_pairs`. Spells are numbered across EVERY spell of the innings (`ROW_NUMBER` by spell id) before the club's players are picked out, so a lent fill-in opening does not promote the club's third bowler to second opener. Same lowest-spell-id proxy as `top_opening_bowlers`.
- `opening_batting_pairs`. Wicket 1 stands, both batters club players, A and B in either order.

All five read the match filters only; gender, captain, keeper and dismissal filters do not describe a pair and are hidden on them. `context.player_id` narrows to pairs that include the player (`_pair_player_clause`), never changing a figure. The two new context keys `fielder_role` and `min_games` are in the router whitelist (`_CTX_KEYS_TEXT`, `_CTX_KEYS_INT`).

Frontend (`StatLab.jsx`): `DERIVED_GUIDE` / `guideFor` give a derived report its own filter guide, so the player picker shows for pair reports; `applyDerived` runs `pruneContext(ctx, guide, name)` so a hidden filter never carries over (`fielder_role` and `min_games` survive only on their own report); `DUO_DERIVED` is now a map of column labels (it also fixes the CSV for duo reports, which had no bowler or fielder column); the result count says PAIRS. `fixtures/statlab_schema.json` regenerated (the only change is the five new `derived` entries).

Proof. `backend/verification/verify_statlab_teammate_pairs.py` (44 checks, hand-built games: a washout, an intra-club fixture, a player in a match through a spell alone, a roster-less hand-typed game, a lent bowler opening, a catch with the keeper flag unrecorded). Control on the previous `statlab.py`: 3 pass (the vacuous empty-table ones), 41 fail. `frontend/verification/verify_statlab_teammate_pairs_browser.mjs` (38, API stubbed, exact request on the wire, 390px, per-player report keeps the attribute filters as the control); the control on the previous `StatLab.jsx` fails at the first check (no group). Existing `verify_statlab_team_records.py` (32), `verify_statlab_player_filter.py` (17), `verify_club_room_statlab_scope.py` (10) and `verify_statlab_player_browser.mjs` (23) still pass.

Not done: run-outs record no bowler and no thrower on the scorecard, so there is no run-out pair. A bowler and keeper table is `bowler_fielder_dismissals` with `fielder_role=keeper`.

## Fielding: every catch and stumping, and the bowler it came off (v9.143.6)

Asked for the Fielding tab to list a keeper's stumpings from first to most recent with the bowler each came off, plus a summary of the bowlers a player has taken catches or stumpings off, for every player. The pairing already existed: `bowler_wickets` (synced) and `manual_bowler_wickets` (hand-entered and CricketStatz imports) hold one row per caught or stumped wicket with `bowler_id`, `fielder_id`, `batter_name`, `batter_runs`, `dismissal_type` and `caught_behind`, unioned by `v_effective_bowler_wickets`. Nothing read it for a player's own fielding (BetterIQ reads it for opposition batters). New `GET /players/{id}/fielding-dismissals` (`routers/players.py`) over `services/fielding_pairings.py`; new `FieldingPairings` panel under the season table in `PlayerProfile.jsx`'s `FieldingTab`. No schema change, no migration.

What it reads and why:
- The page's lens, same as the headline: `_club_game_clause`, the player's `GradeScope` (`_resolve_player_scope`) on `g.grade_id`, and `season_id` through `_game_season_clause`. `LEFT JOIN` grades and seasons (via `g.season_id`), so a grade-less hand-entered game is kept.
- Both people are the club's own: `fielder_id = :pid` and the bowler's `players.organisation_id` equal to the fielder's, because a both-synced fixture carries the other club's rows on the same game.
- A kind is `stumping` (`stumped`), `caught_behind` (`caught` with `caught_behind` TRUE) or `catch` (`caught`, NULL reads as a plain catch, so a hand-entered keeper catch shows as a catch). Run outs credit no bowler and caught-and-bowled has no separate fielder, so neither is listed.
- The headline totals come from CA's season aggregates (raised by `held_topup`), so the list can hold fewer. The panel names the shortfall ("Listed here: 7 of 9 stumpings and 3 of 5 catches") only where it exists, and always says run outs are not listed.
- A bowler in `player_visibility.hidden_player_ids` (unless the viewer is a club admin or Better staff) is masked on the row (`bowler_hidden`, no name, no id) and pooled into one "Not shown" summary line. The row stays: the fielder did take it. The route gate still hides the fielder's own profile.
- Hand-entered cards paired to a synced game are not doubled: the view hides whichever copy was not chosen.

Not built, offered as the obvious follow-up: the mirror on the Bowling tab (who has caught or stumped off a bowler). The service reads one direction only today.

Proof: `backend/verification/verify_fielding_pairings.py` (38 checks against a real Postgres with `superseded_ddl` applied on the shared harness: synced, hand-entered, grade-less, both pairing directions, shared fixture, another club's game, cross-club bowler, hidden bowler public and admin, junior, T20 and season picks; `CONTROL=1` switches off the club clause and the hidden mask and fails 11); `frontend/verification/verify_fielding_pairings_browser.mjs` (30 checks in Chromium on the production build with the API stubbed: exact request, order and numbering, filter chips, hidden row, note present and absent, pagination, a late reply from the player the page has left, 390px; control on the previous build fails 26). `audit_route_access` and `audit_game_ownership_reads` are unchanged (59 flagged, none new).

## Fielding list: add back what a nameless scorecard credits (v9.143.8.1)

Reported on Ryan Carmody (Applecross): the new list held 34 stumpings against a headline of 90. Read from the live site's public API (no database access): unfiltered the endpoint returned 71 stumpings and 189 catches against 90 and 223, no grade-type pick changed the gap, and the shortfall was spread thinly across seasons. Reading every held scorecard (238 games) against the list found 17 stumpings and 26 catches that a game's `fielding` row credits to him with no pairing row. Cause: CA sometimes sends dismissal text with no names at all (`st:  b: `, 2021-01-24 North Beach Carine v Applecross), so `sync.extract_bowler_wickets` resolves no bowler (`bowler_id` is NOT NULL) and writes nothing, while the fielding row still counts the stumpings. 71 + 17 = 88 of 90; the last 2 are seasons held only as CA totals. The 34 itself could not be reproduced from any grade-type pick (the page's format or competition pick is the likely source; not confirmed).

Fix, read side only, no sync change and no schema change: `fielder_dismissals` also reads the player's per-game `v_effective_fielding_stats` row under the same club, season and scope clauses, and `unpaired_rows` adds, per game and kind, the shortfall between that row and the pairings held as rows with `bowler_unknown` (no bowler, no batter, `source` "fielding"). Stumpings are compared with `stumpings`, keeper catches with `catches_wk`, plain catches with `catches - catches_wk - own caught-and-bowled`, so a bowler's catch off his own bowling is not shown as a catch with no bowler. Never negative. Counts carry `unpaired`; the summary holds the rows as one "Not recorded" line, with the hidden line, after every named bowler. The panel says how many rows have no bowler. Catches were short by the same cause (26 of the 34 missing), so all three kinds are covered.

Not fixed: the unnamed bowler and batter themselves. They are not in CA's text; only the fielder is known (from the fielding row). A rebuild cannot recover them.

Proof: `verify_fielding_pairings.py` 48 (G9 no pairings adds 3, G10 half paired adds 1, G1 exact adds 0, G11 caught-and-bowled adds 0, another club's game adds 0 with its fielding row shown to be in the view, junior row only under `categories=all`; `CONTROL=1` fails 14); `verify_fielding_pairings_browser.mjs` 34 (control on the v9.143.6 build fails 3: the row reads "Not shown", not "Not recorded", and has no footnote).

## bowler_wickets: name a blank bowler or fielder by elimination (v9.143.8.2)

Reported after v9.143.7.1: "still shows 18 stumpings for Shub and Carmody, should be far more". Read from the live public API: Carmody's list held 90 stumpings (71 paired to a named bowler, 19 "Not recorded"); Shub's own bowling record has 49 stumped and 26 caught-behind wickets across all keepers, so the pair is not capped at 18: any of the 19 unnamed ones could be his. The scorecards of those 19 (`GET /games/{id}/scorecard`, `opp_batting[].dismissal_type` holds CA's raw text) show two shapes: `st:  b: S Shub` (bowler present, keeper blank: the extractor wrote the row with `fielder_id` NULL) and `st:  b: ` (nothing: no bowler, so no row at all, `bowler_id` is NOT NULL).

Fix, at the source, in `sync.extract_bowler_wickets` (the same function `scripts/rebuild_bowler_wickets.py` re-runs): the extractor reads every credit dismissal of an innings first, then `_recover_unnamed_links` fills a blank by elimination. A blank bowler is the one bowler whose `wicketsTaken` exceeds the dismissals the text credits him; a blank stumped or caught fielder is the one fielding row whose `stumpings` (or `catches` + `wicketKeeperCatches`, less his own caught-and-bowled) exceeds what the text credits him. Only a single answer is taken: two candidates, a shortfall smaller than the number of blanks, or a NAMED dismissal that matched nobody (it might be the missing one) leaves everything as it was. A recovered caught is `caught_behind` True only when all of that fielder's catches were keeper catches, False when none were, NULL when mixed. Blank text now falls back to the dismissalType for `dismissal_type`. The club gate is unchanged: a bowler recovered on the other side is not ours and writes no row.

Existing rows: `rebuild_bowler_wickets <org_id>` re-fetches each scorecard from CA (bounded, one fetch a game) and rewrites the club's `bowler_wickets`; the read-side top-up of v9.143.7.1 then shrinks on its own, because it only adds the shortfall between the fielding row and the pairings held. Not run from the sandbox: it needs the container.

Proof: `backend/verification/verify_bowler_wicket_recovery.py` (13, pure, hand-built cards shaped like the 2008-12-13, 2010-10-09 and 2021-01-24 games; the control on the previous `sync.py` fails 6, and the ambiguity, club-gate and fully-named cases pass on both).

## rebuild_bowler_wickets reaches games already rebuilt (v9.143.8.3)

Reported: the Applecross rebuild after v9.143.8.2 "didn't change". Live API before and after: unpaired rows 56 to 52, stumpings with a named bowler 71 to 73, and only the two newest games (2026-10-17, 2026-11-07) changed; the 2008-12-13 stumping (`st:  b: S Shub`, Carmody credited) still read "Not recorded". Cause: the script's default selection is "games with no `caught_behind` value stored", written for the migration 076 backfill, so a club already through it re-reads almost nothing. The extractor was fine: the shipped `extract_bowler_wickets` run on that game's raw CA card (fetched with `get_match_scorecard`) emits Shub, Carmody, stumped.

Fix: `--short` re-reads only games where the stored `fielding_stats` (stumpings + catches) exceed the `bowler_wickets` caught and stumped rows that have a fielder, plus caught-and-bowled rows, or where a caught or stumped row has no fielder (`_SHORT_GAMES_SQL`); `--force` re-reads every game of the club (`_ALL_GAMES_SQL`); the default is unchanged. A quarter-second pause follows each fetch. Check: `verify_rebuild_bowler_wickets_short.py` (7; `CONTROL=1` runs the default selection and fails 2: the games whose rows already carry the flag).

## rebuild_bowler_wickets: never wipe a game on a degraded card (v9.143.8.4)

Found when the v9.143.8.3 `--short` run on Applecross printed "GR scores: /matches/<id> looks incomplete — not caching" for many games. `get_match_scorecard` logs that when an innings has totals and no batting rows (a scorer mid-edit, or a match CA only holds the scoreline of) and STILL returns the card. The script then extracted zero dismissals from it and ran its per-game `DELETE` plus an empty insert, so every such game lost its stored pairings (a card with one good innings and one stripped one lost the stripped innings' rows). The old default selection had the same hazard; `--short` and `--force` made it reachable for every game. The totals survive (the fielding rows are untouched), so the player page shows those wickets as "Not recorded" until the pairings are restored.

Fix: the loop skips any card `_scorecard_looks_incomplete` flags and counts it; in `--short` and `--force` it also skips a game whose card yields fewer rows than are stored (a targeted rebuild exists to add links, never to remove them). The closing line reports both counts. Proof: `verify_rebuild_bowler_wickets_guards.py` (5, the shipped `rebuild_for_org` over Postgres with only the CA fetch stubbed; the control on the v9.143.8.3 script fails 4: an incomplete game 2 rows to 0, a fewer-rows game 3 to 1, in both modes).

Restoring games already cleared: from a database backup of `bowler_wickets` for those game ids (the warned match ids in the run's output are the list), or by re-running once CA serves a complete card. A game whose card CA no longer serves in full cannot be rebuilt from CA.

## rebuild_bowler_wickets: read the club the way sync does, and guard fielder links (v9.143.8.5)

The v9.143.8.4 `--short` run on Applecross closed with "264 games where the card gave fewer rows than are stored" left alone, on top of 1,401 incomplete cards. Asked to find out why. Without database access the cause of the 264 could not be pinned from outside, but the script read the club differently from `sync`, in ways that make a rebuild see FEWER of the club's players than the sync stored:

- `sync` gates a game on every team the club owns (`our_teams`; a club playing itself has two); the script took `next(...)`, the first.
- `sync` attaches a rostered player whose card id was never stored to the club's one player with that full name (`participant_names.resolve_roster_by_name`, CA issues a new participant id per registration for some players, e.g. Carmody's `8b6cbaaa-…` on 000fb6b7); the script knew only stored ids and merge redirects.
- `sync` drops CA's placeholder participant ids and merge redirects that lead nowhere; the script did neither.

And a second hazard in the guard I shipped: it compared ROW COUNTS only. A fielder the rebuild cannot place leaves the row (the bowler resolves) and drops the link, so the game was rewritten with the same count and no fielder. Reproduced on the v9.143.8.4 script: stored (1 row, fielder set) came back (1 row, no fielder).

Fix: `club_roster()` in `scripts/rebuild_bowler_wickets.py` applies the four sync rules and returns the per-game participant map handed to `extract_bowler_wickets`; the unique-name map is built once per club as sync does. In `--short` and `--force` the guard also refuses a card that would leave fewer rows WITH A FIELDER than are stored. Each game left alone now prints a line saying why (`left alone <id>: the card gives N rows (M with a fielder), P are stored (Q with a fielder)`), so the next run's skip list can be read, not just counted.

Not known: whether the 264 were this (roster gate), the guard working as intended on cards that read worse than they once did, or something else. The closing line and the per-game lines of the next run answer it: a falling "fewer" count means the roster gate was the cause.

Proof: `verify_rebuild_bowler_wickets_guards.py` (8; N1 unstored keeper id attached by full name, N2 keeper that cannot be placed keeps the stored fielder, T1 a club playing itself read on both sides). Control on the v9.143.8.4 script fails 3: N1 and N2 come back `(1 row, 0 fielder)`, T1 is left alone.

## The 264 "fewer rows" games were the opposition's innings (v9.143.9.1)

The v9.143.8.5 `--short` run on Applecross was still leaving about 260 games alone, each with "the card gives N rows, N+~10 are stored". Raw cards (`get_match_scorecard`) for 31dac763, 36cfd475 and 37809ade showed the club bowled in ONE innings (two for a two-innings match) and the card gave exactly those wickets; the extra stored rows were an innings' worth in the opposition's bowling innings. Read back through the fielders' own lists (`/players/{id}/fielding-dismissals`), 37809ade held 6 rows in innings 2 whose fielders are club players and whose bowlers are club players (`Christie, Kyle`, `Barnett, Tyson`), where the card has the opposition's `K Christie` and `T Overton` bowling that innings and the opposition bowlers have no stored player id at all. An older sync matched an opposition bowler, and the fielders behind him, to club players with the same short name. Those rows are not the club's wickets. They also explain Carmody's list reading 226 catches against a headline of 223.

So the guard was protecting bad rows: it compared the whole game, and the rebuild (which gates on the club's own side) is correct to give fewer. Fix: in `--short` and `--force` the guard compares only the innings the club bowled in (`club_bowling_innings`: an innings with a bowling row that resolves to one of the club's players). Fewer own rows, or fewer own fielder links, than are stored still leaves the game alone; rows in the OTHER innings are replaced, and counted in the closing line ("Removed N stored rows that belonged to the opposition's innings"). A card that shows none of the club's bowlers (the club cannot be told from the opposition) is left alone, so a roster that fails to resolve can never wipe a game.

Proof: `verify_rebuild_bowler_wickets_guards.py` 10 (B1: stored rows in both innings, club bowled in innings 1 only, the namesake rows go and the club's stay; B2: a card naming none of the club's players is left as it is). Control on the v9.143.8.5 script fails B1 (`(3 rows, 0, 3 OLD)`: left alone).

Open: the player page's "Who the catches and stumpings came off" list reads these rows, so it keeps the inflated rows until the club is rebuilt. Other clubs have the same old rows; `rebuild_bowler_wickets all --short` would clean them, one club at a time and at the cost of one CA fetch per game.

NEW marker missing on partnership records (15 Nov 2026, v9.143.10.1): after the Applecross partnership backfill the new stands showed on the Partnerships tab with no NEW, though Batting and Bowling mark a latest-season record. Not a data fault: `PartnershipsTab` was never given `latestSeason` and had no `isNew`, while the rows already carry `season_name` (`normalise_partnership`). `Records.jsx` now passes `latestSeason` and puts the badge on the season cell of the top 25, the by-grade table and each by-wicket table, and by the grade on the all-time table (it has no season column).

- Proof: `verify_records_partnership_new_badge_browser.mjs`, 13 checks in Chromium with the API stubbed: a 208 stand from the latest season carries NEW in all four tables and a 150 stand from 2017/18 does not, a hand-typed record (season "2017") does not, exactly four badges on the tab, 390px does not overflow sideways. Control against the previous `Records.jsx`: the six badge checks fail (zero badges), the rest pass. Screenshots at 1440 and 390 looked at.

## Compare page: bowling tab gets overs, real best figures and extras (v9.143.11)

Asked for by Jack at Applecross (15 Nov 2026): "on the compare page we're missing some important fields such as overs, actual best figures, extras (wides/no balls) and 5fas etc". The page (`PlayerComparison.jsx`) reads `career_bowling` from `GET /players/{id}/stats`. Overs (`total_overs`), `best_bowling_figures` and `total_runs` were already in that payload, the page just never read them, and its best-figures row read `best_figures_wickets`, so it showed a bare "5". Wides and no-balls were not in the payload on any path.

- Backend: `get_career_bowling` (unscoped, scoped) and `get_career_bowling_from_spells` (last-N and date windows) now return `total_wides`, `total_no_balls` and `total_balls`. `_career_residuals` carries `bowling_wides` and `bowling_no_balls`; `held_topup.BOWL_FIELDS` gained wides and no_balls and `add_to_bowling` adds them and balls. The keys are additive.
- Wides and no-balls are None, never 0, when the only rows are hand-typed spells with NULL counts (a blank CSV cell writes NULL; the column defaults to 0 only when omitted). The scoped path passes a residual 0 as None so an aggregate's 0 cannot turn "not tracked" into a figure. The unscoped season-row path cannot tell a tracked zero from an untracked one (`player_season_stats.wides` is NOT NULL default 0), so it reports the sum as stored and the page says extras count only where the scorer recorded them.
- `total_balls` is converted row by row from overs notation. The legacy `total_overs` is still a plain SUM of notation figures (10.4 + 10.4 = 20.8, true 21.2), and `PlayerProfile.jsx` still prints it through `fmtOvers`, so the profile's OVERS can read low for a career spread over several seasons. Not changed here; the compare page uses `total_balls` and falls back to `total_overs` for an older payload. Worth fixing on the profile in its own change.
- Page: new OVERS, RUNS CONCEDED, WIDES, NO BALLS and EXTRAS rows; best figures as `5/28` (accepts the `5-28` the season path sends; wickets then fewest runs; a bare count reads "N wkts" and ranks below real figures). A metric can set `higher: null` for no colouring (overs, runs conceded).
- "5fas" was read as five-wicket hauls, which the page already had as FIVE-FORS. If something else was meant (four-fors, three-fors) it still needs adding; the payload has no count for them.
- Not done: the batting and fielding tabs (not outs and balls faced are in the payload on the unscoped path only).
- Proof: `backend/verification/verify_compare_bowling_fields.py` (24 checks on a real Postgres through the shipped readers: the last-N and date-window path, the unscoped path, held_topup raising a thin CA row, the club-default scope, NULL extras staying None with a paired counted-extras player; control on the previous commit fails 17 and does not crash) and `frontend/verification/verify_compare_bowling_browser.mjs` (14 checks in Chromium with the API stubbed: the request on the wire for all-time and Last 3 Games, overs from balls not the decimal sum, best figures, extras and dashes, 390px with no page overflow; the previous build fails 8). Also re-run and passing: `verify_rate_coverage.py` (126), `verify_best_bowling_figures.py` (15), `verify_season_split_and_topup.py` (37), `verify_milestone_figures.py` (81), `verify_match_coverage.py` (72).

StatLab bowling reports showed batting columns (15 Nov 2026, v9.143.11.1): "Top wicket takers" (player career, sorted on wickets) rendered 100s, 50s and Ducks beside the wickets. Not a data fault: `StatLab.jsx` had one fixed `COLUMN_SETS` list per target, batting first, and only promoted the sort column and any filtered fields to the front. The backend already returns overs, maidens, runs conceded, bowling strike rate and economy for all six player and family targets. `columnSetFor(target, sortBy)` now picks `BOWLING_COLUMN_SETS` when the sort is a bowling key, `FIELDING_COLUMN_SETS` for a fielding key, else the old set. Best bowling is left out of the bowling set on purpose: StatLab carries only the wicket count (`best_bowling_wickets`), not the figures (rule 54a).

- Proof: `verify_statlab_discipline_columns_browser.mjs`, 22 checks in Chromium with the API stubbed (real preset clicks, headers read in CSS casing): Top wicket takers, Top bowling averages and Most wickets in a season show bowling columns and none of 100s/50s/Ducks/HS/NO; Top run aggregates and Most matches played keep the batting-first table. Control against the previous `StatLab.jsx`: 10 fail, with the header row matching the reported screenshot.

Share card: six fixed figures and club rankings on the back (15 Nov 2026, v9.143.12): the band on `PlayerCardFront` (`PlayerTradingCard.jsx`) used to show up to six figures a player had (Matches, Runs, HS, Average, Wickets, Catches), each sized by its own length. It is now always Matches, Runs, Batting Av, Wickets, Bowling Av, Dismissals, one font size for all six (`figureSize(items)` takes the longest), a dash for a figure the player lacks, no band when every figure is missing. Dismissals reads `career_fielding.total_dismissals`, else catches + run outs + stumpings (the same definition the collectable cards use). Columns are `flex: 1 1 auto` with nowrap labels at 8px, because "Batting Av", "Bowling Av" and "Dismissals" do not fit six equal 55px columns. `get_player_rankings` (`GET /players/{id}/rankings`) now returns `matches_rank`, `runs_rank`, `bat_avg_rank`, `wickets_rank`, `bowl_avg_rank`, `dismissals_rank`, `catches_rank`, each NULL past 100. A figure of zero is never ranked (it used to rank a player with no catches at the tie position). Averages rank only players past `RANK_MIN_BAT_INNINGS` / `RANK_MIN_BOWL_WICKETS` (10, the bar the collectable cards use for rarity), via a `PARTITION BY` on the qualifying flag so non-qualifiers cannot take a place; bowling average is lowest first. The front's big "#N Club ..." number still reads runs, wickets and catches only. The back lists every held rank as a chip under a "Club top 100" line, and the sheet's rows are 22px (was 24) to make room for up to seven chips.

- Proof: `backend/verification/verify_player_rankings.py` (23 checks on a real Postgres through the shipped service: dismissals sum, zero not ranked, 9 vs 10 innings and wickets, low-is-best, rank 100 in and 101 out with 105 run scorers, season pick; the control on the previous service fails 14). `frontend/verification/verify_player_share_card_browser.mjs` (44 in Chromium with the API stubbed: band labels, values and one font size, no clipped figure, every badge on the back with every row above the footer, no badge for a missing or past-100 rank, 390px).

## v9.145.0: Tagging premierships, and linking a typed partnership record to its match (17 Nov 2026)

Reported by Piara Waters: four or five premierships were not written automatically, and typing them by hand left no link to the match. Their follow-up asked for an admin Premierships screen where a play.cricket.com.au match is pasted and tagged as a normal game, a final or a grand final, a grand final won writing the flags.

- Why they were missed: `premierships._synced_grand_final_wins` only reads a round Cricket Australia names "Grand Final" (or a bare "Final") on a COMPLETED card with a winner. A decider played as "Round 16", or a final washed out and taken on the ladder, never qualified.
- `club_match_tags` (migration 389, `services/stand_breaks_ddl.py`): one row per club and game, `kind` `normal` | `final` | `grand_final`, `won`. Per club because a game belongs to no club (CLAUDE.md rule 2); no FK to the game so a Full Rebuild keeps it.
- Reconcile: a `grand_final` tag skips the round-name test; with `won` it also skips the status and winner tests. `final` and `normal` drop a match the round name would have counted. Manual games: a `grand_final` tag counts without `is_grand_final`, and `won` replaces `manual_premiership.manual_outcome`. Nothing else in the plan changed, so a hand-typed flag is still linked rather than doubled, and taking a tag off removes only the automatic rows and unlinks the typed one. `maybe_reconcile` also runs for a club whose only reason is a tag.
- Routes (`routers/honours.py`, cap `MANAGE_AWARDS`): `GET /honours/{org}/premierships/tags`, `GET .../tags/{game_id}` (404 for another club's match), `PUT .../tags` with `{match, kind, won}` where `match` is a link or id read by `social_match_lookup.parse_reference`. A playhq.com link is refused with the reason (its code is not the match id). Each save writes `audit_events` (`area='awards'`, `action='match_tag'`, before and after) and reconciles at once.
- Screens: `/admin/premierships` (Data Import group, after Partnership Records) and the match page's Premiers tick (`components/PremiersTick.jsx`, `grand_final` + `won`; it shows a tag set another way on the admin screen as a note). `PremiershipBanner` takes `refreshKey` so it reloads after a tick.
- What the Final tag does NOT do: it does not set `games.is_final`, so the finals-only filters on Records and StatLab are unchanged. A game is one row shared by both clubs, and those filters read `is_final` directly in many places.
- Typed partnership records: `manual_partnership_records.linked_game_id` (no FK, synced or manual id). `POST` and `PATCH /club-admin/partnership-records` take `match` (link or id), checked against `club_game_sql` on `v_effective_games`; PATCH leaves the link alone when `match` is absent and clears it on null or blank. Records returns it as the row's `game_id`, and every partnership row now carries `not_out`.
- Proof: `verify_match_tags.py` 29 checks (control on the previous commit: 10 pass, 19 fail; what passes there is the before-state, the absence checks and a typed record saving with no link); `verify_premierships_auto.py` 89, `verify_manual_grand_final.py` 49, `verify_backfill_round_names_all.py` 25, `verify_new_club_premiership_sync.py` 12 still pass after their harnesses build the new table; `audit_route_access` passes, `audit_game_ownership_reads` output is identical to the previous commit's.

## v9.146.0: The season table adds up to the header (18 Nov 2026)

Reported by Piara Waters: Roy Marsh's season-by-season games add up to 295 while the profile header reads 297. Pulled from the live site: the team breakdown's `season_rows` differ from `/seasons` in exactly 2012/13 (7 against 8) and 2015/16 (17 against 18), and the grid shows One Day B and One Day F each with one game CA claims and we hold no card for.

- Cause: in both seasons the player also has an appearance the app judged a reserve. The season view takes `LEAST(R, CA - N)` off CA's season total; `CA - N` is 1 because of the missing card, so the reserve rule took the missing card's game off as if it were the 12th man game. The grid works per grade (`claimed -= min(r, max(claimed - held, 0))` per cell), the reserve sits in a grade where claim equals held, so the grid kept CA's claim, and the header is raised to the grid. The view's own comment already said "a scorecard we do not hold, which the grid's raise puts back": true for the header, never done for the table.
- Fix: `aggregations.raise_season_rows_to_grid`, called by `GET /players/{id}/seasons` after `get_season_by_season`: each row is raised (never lowered) to the grid's `season_rows` entry for the same folded season id (fallback year and name), same scope as the request, `matches_from_grid` set on a raised row. A row the grid has no season for (the prior-seasons lump, another club's year) is left alone. A failure rolls back keeping the player and org and logs "grid season raise failed".
- Not changed: the view's reserve rule itself. Making it per grade would duplicate the grid's attribution inside the view; the raise reuses the one attribution.
- Check: `verify_game_exclusions.py` section 1 (5 checks, Roy's 2015/16 shape: 15 One Day F games, one E, one C, a 12th man appearance in E, CA 18 with F 16). Control on the previous commit fails the two season-table checks (reads 17).

## Washout fixtures in two suites seeded play (Nov 2026)

`verify_washout_grid.py` (9 of 11) and `verify_reserve_players.py` (2 of 69) failed on `main` against a fresh Postgres. The app was right and the test data was wrong: both suites' game helpers gave every game, ABANDONED ones included, a scored innings (90 for 3 and 146 for 9). Since Applecross (19 Oct 2025), `game_status.abandoned_without_play_sql` reads an ABANDONED game with a scored innings, a real batting line or a bowling spell as a match played, so the seeded "washouts" counted. In the reserve suite the same cause made the abandoned reserve game a backfill candidate, so the second run asked CA about two games instead of one; the fixture fix alone cleared both failures.

- Fix (fixtures only, no rule change): an ABANDONED or CANCELLED game is seeded with `innings_totals` NULL and no batting or bowling line. The grid suite keeps one ABANDONED game with a score (Rainlate: 3 real, one abandoned at 90 for 3, CA 4) and checks that the season table, grid, D Grade cell and header all read 4.
- Proof: grid 12 of 12, reserve 69 of 69, each on its own database. Control for the grid on `7fdacb47b` (before v9.123.7.1): 8 fail, the original 7 (grid, cell, header and board 5; two-grade 6; cancelled 3) plus Rainlate's season table at 3, because that code took every named-only abandoned game off. Control for the reserve suite on `daf5b9b46` (before v9.123.7), with `reserve_players.py`, `backfill_reserve_flags.py`, `audit_twelfth_man.py` and the `is_reserve` model columns from `59d887d7a` laid over it so it imports: 20 fail, every reserve over-count, the grid and board figures, fees charging the 12th men, and the post-backfill figure.
- Follow-up: `verify_reserve_players.py` gained the same Rainlate case (74 checks). Rainlate has 4 real games and is named 7th of 12, with nothing of their own, in a game abandoned at 146 for 9; CA counts 5. Checks: header, season row and grid read 5 with and without flags; fees still charge the game; the backfill fetches it (it was played, unlike the washout) but leaves it NULL because CA's card says ABANDONED, not COMPLETED; the second backfill run asks CA about exactly the two NULL games (no card, and Rainlate's), never the washout. With Rainlate's game seeded without a score, the 6 new checks fail (4 everywhere, no charge, not fetched). The control on `daf5b9b46` (with the same overlay) fails 26: the 20 above plus the 6 Rainlate checks.

## Exclude a match from career stats (v9.162.0, migration 401)

Reported by Kalamunda: the Tuesday T20 against Hills (Mountford Tillemans Shield 2026, play.cricket.com.au match `97e4fbfe-6bf7-4571-ba86-b2f8c20e6012`) is a social fixture Cricket Australia lists like any other, and its season totals count it. The club wants it on Results and off every career.

- Table: `game_stat_exclusions` (`services/stat_exclusion_ddl.py`), one row per club and match, no foreign key to `games` (a Full Rebuild re-stores the game under the same id), `source` `api` or `manual`. Counting it again sets `restored_at` / `restored_by`; the partial unique index keeps one row in force per club and match. Created inside `superseded_ddl.STATEMENTS`, ahead of the views that read it, so alembic 401 and the lifespan run the same list.
- Whose figures: only the excluding club's. Every test goes through `players.organisation_id` (`kept_sql`), never through the season holding the game (CLAUDE.md rule 2). The fixture in the suite is filed under the OTHER club's season, the harder case.
- Season totals: CA's `player_season_stats` total has no per-match granularity, so the club's season for that real season (the game's own season if the club holds it, else the club's season with the same CA season guid, else the same year, exactly one) joins `v_club_sourced_seasons` and is counted from scorecards, the path Card review already uses. The `api_scorecard` branch's `auth_games` drops the match for that club (`kept_for_org_sql`), and so does the manual rollup's `counts_here` for an uploaded card. Consequence to know: in that season a game we hold no scorecard for no longer reaches the total through CA's figure, exactly as after a Card review choice.
- Per-game: the six per-innings effective views carry `kept_sql` on both branches (partnerships on either batter, bowler wickets on bowler or fielder). `appearance_counts_as_match(ga, for_stats=True)` drops the team sheet; fees pass `for_stats=False`, since a player who turned out in a friendly still played a match day. Raw `game_appearances` reads in `aggregations` (`_scoped_games_played`, recent and date-window CTEs, `_season_by_season_scoped`, `get_player_by_opposition`) and `milestone_totals` add it too. A targeted control (the new raw-read clauses set to TRUE) fails the by-opposition check.
- Scorecard: `get_game_fall_of_wickets` / `get_game_partnerships` and the FOW editor read `v_card_fall_of_wickets` / `v_card_partnerships`, the same definitions without the exclusion, built from the same spec. `get_scorecard` carries `stats_excluded` for the club the card is read from.
- Routes (`routers/stat_exclusions.py`, MANAGE_MANUAL_ENTRIES): GET list, GET lookup?link= (read only, so a GET), POST exclude, DELETE count again. Both directions are on the Manual entries audit trail and undo from there (`undo_edit`). Milestones are recomputed for the club's players in the match.
- UI: Manual entries, Excluded Matches tab (`components/admin/StatExclusions.jsx`): paste a link, the match and what comes off (players, runs, wickets, dismissals), "Are you sure you want to exclude this match?", a toast with Undo, a list with Count it again. The match page shows a banner to everyone and the same controls to an admin of a club that played. The confirm names the side that keeps it from the club's own team sheet (`club_team`, `other_team`), never a guess from names.
- Harness: `verification/_view_ddl.view_statements()` now creates the table first and the two `v_card_*` views last, so suites that build views from migration literals keep working (`verify_hide_juniors` and `verify_board_games_match_profile` failed without it).
- Proof: `verify_stat_exclusions.py` 60 of 60; control on the previous commit fails the feature check and passes the five "before" checks. `verify_stat_exclusions_browser.mjs` 34 of 34 (desktop and 390px). Regression, branch: game exclusions 55, card review 116, washout grid 12, reserve players 74, fielding pairings 48, board games 66, club records 93, match coverage 72, hide juniors 67, upcoming milestones 24, stats by competition 136, rate coverage 126, season split 37, retired not out 71, inferred unplayed 24, partnership grade names 13. `verify_shared_fixture_stats`, `verify_rate_coverage_everywhere` and `verify_summary_only_seasons` fail identically on `main`.
- Left alone on purpose: BetterIQ, player cards, fantasy and votes read their own sources; where they read the effective views they follow, elsewhere they do not. Fees keep the match day.

## Excluding a match subtracts it from CA's total (v9.162.1)

v9.162.0 moved the club's season onto `v_club_sourced_seasons` to take an excluded match out, so the season was counted from scorecards. That lost every game in the season we hold no scorecard for, which CA's total had been carrying.

- Now CA's total stays and the match comes off it. `v_stat_excluded_seasons` maps each exclusion in force to the club's own season (game's season, else same CA season guid, else same year, exactly one). The `api` branch of `v_effective_player_season_stats` has a lateral `sx` that reads the player's batting, bowling and fielding rows in those matches and subtracts: matches (a line of their own, or a counted team-sheet place), innings, runs, not outs, balls, 50s, 100s, ducks, 4s, 6s, bowling innings, wickets, balls (overs rebuilt from balls), runs conceded, maidens, 5-fors, wides, no balls, catches, keeper catches, run outs (from unassisted), stumpings. Averages, strike rates and economy are worked again from what is left. The lateral returns no row for a season with nothing excluded, so those seasons read CA's figures untouched.
- A season high score or best bowling set in the excluded match falls to the best of the season's other scorecards. A game we hold no card for cannot be seen there, so a better score in one is missed: the one figure subtraction cannot answer exactly.
- `v_club_sourced_seasons` is back to its two arms. `auth_games` and `counts_here` keep dropping the match, for a season Card review counts from scorecards and for an uploaded card.
- Proof: `verify_stat_exclusions.py` 64 of 64. Alex now also has a Saturday game CA counts and we hold no card for (30 runs, 1-25), and his 55 and 3-25 come in the T20: after excluding, 4 games, 90 runs, 4 wickets, HS 20, best 1-25 on the profile, season table, grid, board, Records, StatLab and milestones. Control on 80c3906 (v9.162.0): 12 fail, reading 60 runs and 3 wickets, the no-card game lost. Regression: the 18 suites listed under v9.162.0 plus card review doubles (243) all pass.

## Bowling figures that cannot be right (v9.167.3.1)

Reported from Ask BetterIQ: "most maidens bowled by a player in a One Day game" led with 9 maidens off 7 overs and 9 off 5, then 8 off 8 overs for 42 runs and 20 and 16 over spells in One Day games (a bowler may bowl 8). Asked to check, BetterIQ called the 20 and 16 over spells legitimate.

- New `services/spell_check.py`: one rule set, as SQL (`spell_check_sql`, `spell_check_for_game_sql`) and its Python twin (`spell_check`). In order: `maidens_over_overs` (maidens > completed overs), `maidens_with_runs` (whole overs, every one a maiden, runs charged), `over_limit` (more overs than `FORMAT_OVER_LIMITS`: T20 4, One Day 8, the club's stated limit; a competition allowing more would need the limit from the grade). A spell with no overs or no maidens is never flagged.
- `game_universe` carries `g.match_format`. StatLab's spell list returns `match_type` and `figures_check` per row, and `context.plausible_only` (router bool key, StatLab toggle "Figures that add up only", spell list only) leaves flagged rows out. Rows are labelled, never changed or hidden unasked (rule 1).
- Ask IQ's `statlab_report` sets `plausible_only` on every spell-list report (and in the link), and reads the plain table again to list the flagged spells whose sort figure beats the last row shown (`left_out_figures_that_do_not_add_up`, with `spell_check.describe` wording). The prompt also tells the model the three rules.
- Not covered: career, season and derived totals still add flagged spells in. Where these rows came from is not known from here: the CricketStatz parser maps bowling columns by header correctly; read the source of one of the reported games on production before blaming an importer.
- Proof: `verify_iq_statlab.py` now 37 checks, seeded with the three reported shapes; the previous commit fails 13 (the 9-maiden spell leads, exactly as reported) without crashing. `verify-ask-iq-statlab.mjs` 26 checks (the wire request carries `plausible_only`, the chip, the row warning). StatLab suites `player_filter` 17, `team_records` 32, `teammate_pairs` 44, `club_room_statlab_scope` 10, all pass.

## The bowler's over limit comes from the grade's own games (v9.167.3.2)

v9.167.3.1 hard-coded a One Day limit of 8 overs a bowler (`FORMAT_OVER_LIMITS`). Reported: that only holds for 40-over cricket; a club playing 50-over one-dayers allows 10, so a genuine 10-over spell was flagged and left out of Ask BetterIQ's answer.

- Nothing stored says how long a grade's innings are (no scheduled overs on `games`, `innings_totals` holds runs, wickets and extras only). So `spell_check.bowler_limits_sql` reads it off the games: per grade and limited format (one_day, t20), sum each innings' balls across every spell of the innings (both sides), round to overs, drop innings under `MIN_INNINGS_OVERS` (10), and take the most common length with at least `MIN_FULL_INNINGS` (3) innings, a longer length winning a tie. Every full-length innings ends on the allotment, so that is the allotment; one bad spell inflates one innings and cannot win the count. A bowler may bowl a fifth of it, rounded up (50 to 10, 40 to 8, 20 to 4).
- Computed over the report's `game_universe`, so a narrow filter (one opponent) can leave too few innings, which means no limit, never a guessed one. A grade row is per season, so a competition that changes length between seasons is read season by season.
- The spell list returns `innings_overs` and `bowler_limit` per row; `spell_check_sql` takes the limit as an expression and `spell_check` takes it as a number. The StatLab warning and Ask IQ's left-out list say the limit and the innings length ("12 overs in a 50-over One Day game, where a bowler may bowl 10"). The prompt no longer states a number and tells the model to read `bowler_limit`.
- Proof: `verify_iq_statlab.py` 41 checks with a 40-over grade, a 50-over grade and a grade too thin to tell; against v9.167.3.1 it fails 10, among them the genuine 10-over spell left out and the thin grade's 10-over spells flagged. Browser 26, StatLab suites unchanged.

## An empty synced game no longer counts in a re-sourced season's total (v9.167.4, Nov 2026)

Payneham: Ian Scott read 12 matches for 2014/15 where Cricket Australia's own count, the CSFW and the games we hold all say 10; six games over 2010/11, 2011/12, 2014/15 and 2017/18 in all. `diagnose_games_played` showed the extra on the `api_scorecard` source of `v_effective_player_season_stats` (`manual_game` 10 plus `api_scorecard` 2 for 2014/15). That arm rolls up the synced games a re-sourced season (`seasons.import_authoritative`, or a card choice) holds no imported twin for, from team sheets, and dropped only ABANDONED and CANCELLED games (`__OFF_ag__`). A game with no status and an empty scorecard (status NULL, UPCOMING or COMPLETED, no scored innings, no real batting line, no bowling spell: `game_status.looks_unplayed_sql`) counted for every player named in it, while `appearance_counts_as_match`, which the filtered header and the games list use, already left it out. The club holds 46 such games with no status. Fix: `auth_games` in `superseded_ddl` carries `empty_card` (`__EMPTY_g__`, worked out once per game) and the team-sheet arm adds `AND NOT ag.empty_card`. Timed on 3,500 games in 25 re-sourced seasons with one player in every game: 112 ms against 106 ms. `verify_season_total_empty_games.py` is 8 checks; the control (old view) passes 2, reading 6 against 3 held. Three neighbouring suites fail on the old code too (`verify_manual_games_import` plan check, `verify_twelfth_man_audit`, `verify_cricketstatz_import` no result line) and are unchanged.

## Player Games: one list for reconciling a player (v9.169.0, Dec 2026)

Payneham reconciled Lochlan Roberts against the CSFW (185 against 198 on the profile) and could not list his games: StatLab holds the pieces in three reports (Match list, Innings list, Bowling spells) that say nothing about whether a game counts, and the Excluded Matches picker lists synced games only with no batting or bowling. `GET /club-admin/player-games/{player}[?season=NAME]` and `/export.csv` (`routers/player_games.py`, `services/player_games.py`, gated by MANAGE_MANUAL_ENTRIES, read only) return every game the player has a batting, bowling or fielding line in or is named in, from `v_effective_games` so a preferred club scorecard replaces its Cricket Australia twin, with his lines read from the effective views and a verdict. The verdict is the games-we-hold rule (`appearance_counts_as_match` plus his own lines): played, fielded, did not bat (a card line counts), named in a game that was played, the club card; not counted when the match is left out of career stats, the club marked him (`game_exclusions`), the fixture was not played (`not_played_game_sql`), or he was read as reserve or dropped from the sheet. Each season carries `listed`, `counted` and the profile figure (`SUM(v_effective_player_season_stats.matches)` by season name) and is flagged when they differ. Admin screen `/admin/player-games[/:playerId]`, menu entry under Clean Your Data. `verify_player_games.py` is 25 checks on a real Postgres (MUTATE=counts, manual and scope fail 5, 4 and 1; the season line equals the profile view's total, 6 against 6); `verify_player_games_browser.mjs` is 27.

## Leaderboards and Records fast again: the season view's laterals cost nothing when they do not apply (v9.169.1.1, Dec 2026)

Reported: leaderboards and records "loading very slowly again". Measured on the StatLab platform database (36,000 games, 790,000 innings, 474,000 season rows, one club of 600 players among 60 clubs) with production's join indexes added (migrations 022, 067, 104, 167; without `uq_grade_season_grassroots` every grade lookup by season is a seq scan and the numbers mean nothing): the batting and bowling leaderboards and the record book took 3.5 to 4s on the commit before v9.162.0 and 11.4 to 12.5s on main. Records' slow-request log put 14.4s of 15.6s on `club_pss`, the copy of the club's rows out of `v_effective_player_season_stats`, and the leaderboards read the same view.

- **The cause, `sx` (v9.162.1).** The lateral that subtracts an excluded match from CA's season total ended `WHERE EXISTS (SELECT 1 FROM v_stat_excluded_seasons ...)`. Postgres pulls a top-level EXISTS up into a semi-join and planned it beside the six inner laterals, so all of them ran for every season row before the filter discarded the result, two of them (`hs`, `bb`, the replacement season best) reading the player's whole batting and bowling history: 1.78ms a row x 5,589 rows = 10s, with `game_stat_exclusions` empty. Replacing the EXISTS with a CASE alone was not enough: the planner flattened the lateral and made the CASE a join filter on the LEFT JOIN, still tested after the laterals. `OFFSET 0` keeps the subquery whole and the CASE, which refers only to `pss`, becomes a `One-Time Filter` that runs first. Its first arm asks whether the season's own club has any exclusion in force (two index probes); the `v_stat_excluded_seasons` read runs only when it does.
- **For a club that has exclusions**, `hs` and `bb` now carry the CASE's own condition (`x_hs >= high_score`, `x_bbw >= best_bowling_wickets`) as a one-time filter, and the season's excluded games are read once into `ex.game_ids` (`OFFSET 0`, so the ARRAY is not copied into each use) where six laterals each re-read the DISTINCT ON view. 25 exclusions for the club: the view read went from ~23s to ~4s for three clubs' rows.
- **The reserve lateral `rsv` (older than the exclusions work).** `(ga.is_reserve IS TRUE OR g.ca_called_off IS TRUE)` over a join made the planner walk every game of the season and probe the team sheet for each, 134,000 probes, 3.2s. Now two arms: the player's own reserve rows (partial index `ix_game_appearances_reserve`) and the season's called-off games (fenced with `OFFSET 0` so no sheet is read before the list is known), UNIONed, then the same filters.
- **Result**, same database, cold: leaderboard batting 14.2s to 1.7s, bowling 13.7s to 0.7s, records 12.1s to 1.2s; the club's season view alone 13.7s to 0.09s. Every payload byte-identical to main (leaderboards and both records calls, on clean and messy data), and the season view dumped for three clubs (9,623 rows, with reserves, named-only players, called-off, abandoned and cancelled games, fielding lines, 25 live and 5 restored exclusions) byte-identical.
- No migration: the lifespan re-applies `superseded_ddl.STATEMENTS` on boot.
- Proof: `verify_season_view_speed.py` 6 of 6 (clean read under 1.5s, gate is a one-time filter with nothing under it executed, fewer than 25 team-sheet reads a row); CONTROL=1 on main's `superseded_ddl.py` fails 5 (8.2s clean read, no gate, 147 to 240 sheet reads a row) and dumps the same rows. Neighbouring suites pass unchanged: `verify_stat_exclusions` 64, `verify_reserve_players` 74, `verify_called_off_games` 32, `verify_game_exclusions` 55, `verify_withdrawn_appearances` 47, `verify_player_games` 25, `verify_season_total_empty_games` 14, `verify_club_pss_and_jit` 31, `verify_club_records` 93, `verify_board_games_match_profile` 66, `verify_records_timing` 47, `verify_records_matches_played` 28, `verify_records_history_under_filters` 26, `verify_rate_coverage` 126, `verify_retired_not_out` 71, `verify_stats_by_competition` 136. Failing identically on main, not touched here: `verify_leaderboard_grade_matches` (3, Spinks reads 22), `verify_rate_coverage_everywhere` (1, a `Depends` passed through), `verify_summary_only_seasons` (1), `verify_withdrawn_appearances_sync` (2, harness lacks `fow_overrides`).
- Still open: `games_to_grid` (the profile grid raise) is now the second cost on Records (~0.25s clean, ~1s on the messy copy); the `v_stat_excluded_seasons` gate reads every live exclusion on the platform once per season row of a club that has one.

## Leaderboard and Records draw only the answer to what is picked (v9.169.1.2, Dec 2026)

Reported (Applecross, `/applecross/leaderboard`): about ten seconds to load, "loaded weirdly before reverting", and then about ten more seconds on the Most Runs tab with the rows in high-score order (189, 177, 174...), the board the reader had last opened.

- **Stale replies.** `Leaderboard.jsx` sent batting, bowling and fielding together from one effect on every change and drew whatever settled last, with no guard. Click High Score then Most Runs while the first is still out and the slower High Score reply replaces Most Runs, under the Most Runs tab. Now one effect per board, each with its own inputs and a `cancelled` flag in its cleanup; the spinner follows the shown tab's own loading state. A batting sort no longer refetches bowling and fielding (three server boards a click down to one). `Records.jsx`'s record book, club records and milestones take the same flag.
- **Double load with the Competition filter on.** `useGradeFilters` sends every competition id for the "All" selection, known only once `orgGradeCategories` returns, so both pages asked once without `competitions` (Cricket Australia's lifetime totals, a different answer) and again with it. The hook now returns `ready` (set when the options come back or fail) and both pages wait for it. Other screens using the hook (dashboard, StatLab and others) are unchanged and may still ask twice on load.
- Proof: `frontend/verification/verify_leaderboard_stale_reply_browser.mjs` against the production build, API stubbed with the High Score reply held 2.5s so it lands after Most Runs: 13 of 13. The same file against a build of the previous main fails 7: the Most Runs tab shows the High Score board, each batting click re-asks bowling and fielding, and on a competitions club the batting board and the record book each go out twice on load, first with `competitions` null. 390px has no sideways scroll.
- The ten-second loads themselves are the season view fixed in v9.169.1.1, live once deployed.

## A bracket that says who plays is part of the grade's name (v9.169.2.1, Dec 2026)

Reported (Payneham): Dean Roocke and other boys showed in StatLab's Women's list, and on a profile under the Women's filter, all from the 2012/13 U15 Red side (10 matches, 627 runs). The club had "U15 Red" ticked Men's and Juniors and "U15 Red (Girls)" ticked Juniors and Women's, and could not use the player gender filter because not every player has one set.

- **Cause.** A grade's identity is its name with the season sponsor's bracket removed (`grade_labels.strip_sponsor_suffix`, `grade_key`, and the SQL twins `iq_filters.grade_base` and `association_backfill._GRADE_KEY`). The rule removed any trailing bracket with no digit in it, so "(Girls)" went with "(DXC Technology)". Both grades keyed as `u15 red`; `org_grade_category_sets` unions the answers per key, so each read as senior, junior and womens. The Women's filter kept the boys' grade and the Men's filter kept the girls'.
- **Fix.** One rule in `grade_labels`: a trailing bracket is a sponsor unless it holds an identity word (`IDENTITY_WORDS`: girls, boys, women's, men's, ladies, females, males, mixed, masters, veterans, juniors, seniors, colts). `SPONSOR_SUFFIX_SQL` is the same rule as a Postgres regex (`\y` word boundaries, plain brackets in the lookahead) and the SQL callers, `iq_scout` and `iq_lineup` now take it from there instead of keeping their own copy. Derived on read: no migration, no data change.
- **Proof.** `verify_grade_identity_key.py` 49 of 49 on a real Postgres (the two grades are two keys, U15 Red reads Men's and Juniors only, Women's drops both seasons of U15 Red and keeps the Girls grade, Men's drops the Girls grade, sponsored grades across two seasons still pool, SQL equals Python for 15 names). The same file against the previous `app/services` fails 12, reading U15 Red as junior, womens and senior. Neighbouring suites unchanged: `verify_association_backfill` 33, `verify_card_review_doubles` 243, `verify_fantasy_grade_scope` 22, `verify_iq_dossier_scope` 28, `verify_iq_opponent_lineup` 60, `verify_past_lineups` 43, `verify_player_grade_filter` 29, `verify_junior_residual_scope` 26, `verify_milestone_grade_schemes` 56, `verify_grade_duplicates` 67, `verify_statlab_player_filter` 17. `verify_fixture_side`, `verify_same_club_fixture` and `verify_shared_grade_squads` crash on a `fake_games` stub without `include_completed`, identically on the previous code.
- **Limit.** A club that keyed a grade by a name ending in an identity bracket and relied on the old pooling (for example "A Grade" and "A Grade (Women's)" answered once) now has two grades to answer. That is the intended behaviour, and the Manage Grades list shows both.

## StatLab: first hundred for each player, a per-player cap and a date sort (v9.169.2)

- Asked for by a club's records list: "1st Grade 1st 100+ innings", read as each player's first 1st Grade hundred. StatLab could list every hundred but could not sort an innings list by date (only innings metrics were sortable, ties fell back to newest first) and had no way to keep one row per player.
- `TARGETS[t]['sort_extra']` holds sort-only columns: `played_at` on `innings_list` and `spell_list`. `_validated` accepts them, `schema()` publishes `sorts` (metrics + extras) and the page's Sort by reads it. Kept out of `metrics` because every metric is a numeric filter field (`_build_metric_filters` casts the value to float), so a date there would be an SQL error from the filter bar. A date sort orders a two-day game's innings by `innings_number` in the same direction (`_list_order`).
- `context.per_player` (1 to 50; anything else is no cap) goes through `_final_select`: `ROW_NUMBER() OVER (PARTITION BY player_id ORDER BY <report sort>, <tiebreak>)` over the already-filtered rows, keep rank <= N, then the usual ORDER BY and LIMIT/OFFSET. Tiebreaks: `innings_row_id`, `spell_row_id`, `season_id`, `grade_name`. The rank column is dropped in `_rows_out`. Applied to `player_season` (both the pss and the live path), `player_grade`, `innings_list`, `spell_list`.
- Router whitelist `_CTX_KEYS_INT` gains `per_player`. Ask IQ (`iq_statlab`): tool property, `_GUIDE` entries carry `per_player`, `prune_context` drops it elsewhere, `describe` says "one row per player", sort validation accepts `sort_extra`.
- Page: `TARGET_GUIDE.perPlayer`, a Per player select beside Direction (only on those four tables, not on derived reports), `pruneContext` drops the key elsewhere, a chip, `CONTEXT_KEYS` so a link reopens it. Quick starts: First hundred for each player, Highest score for each player, First five-for for each player. `tableColumns` no longer repeats a dim column (DATE) as the sort column, which also fixes the match list sorted by date.
- Proof: `verify_statlab_per_player.py` 30 of 30 on real Postgres through `statlab.run_query`; the same file against the previous commit fails 15 (date sort snaps to runs, cap ignored, schema has no `sorts`) and does not crash. `verify_statlab_per_player_browser.mjs` 23 of 23 on the production build (wire carries `sort_by=played_at`, `per_player=1`, "All rows" sends nothing, the control hides and the key drops on Player career and Team innings, 390px clean); the old build fails 14. Unchanged: `verify_statlab_player_filter` 17, `verify_iq_statlab` 41, `verify_statlab_team_records` 32, `verify_club_room_statlab_scope` 10, `verify_statlab_teammate_pairs` 44, and the four StatLab browser suites (23, 22, 50, 38). `fixtures/statlab_schema.json` re-dumped from the shipped schema.

## Club home page, Milestones in reach and player pages: the season view's rollups follow the players asked for (v9.169.4.1, Dec 2026)

Reported (Payneham, Shoalwater Bay, Applecross): the public club home page took about 30 seconds to finish, the Milestones in reach queries ran for a very long time, and every player page at those three clubs was slow. All three have re-sourced seasons (`import_authoritative`) and typed or imported games.

- **What the two screens share.** The home panel (`milestone_scan.active_player_totals`) and the profile's milestone card (`players.py`, `profile_totals([pid])`) both go through `milestone_totals.profile_totals`, which reads `v_effective_player_season_stats` with `pss.player_id = ANY(CAST(:pids AS uuid[]))` (rule 11) several times per call: the unscoped total, the scoped residuals, `held_years_cte`, `played_grade_names`, and `grid_matches_for_players` through `_matches_like_profile`. Records, the leaderboards and StatLab read the view the same way. A profile trace on the test platform was 21 statements, most of them that view.
- **The cause.** The view's `api_scorecard` and `manual_game` branches were four CTEs (`keys`, `bat`, `bowl`, `field`), each its own GROUP BY, LEFT JOINed on (player, season, grade). A player filter that is a constant (`= :pid`) crosses that join as an equivalence class; an array (`= ANY(...)`) does not. It reached `keys` and stopped, so `bat`, `bowl` and `field` aggregated every re-sourced game and every typed game on the platform on every read, and the join threw all but the asked-for players away. v9.90.4 made these CTEs `NOT MATERIALIZED` and asserted the pushdown with a constant id, so the suite passed while the array form (adopted later, rule 11) never got there. Cost is linear in the platform's re-sourced and typed games, not in the club: a single player read 0.7s on 6,000 games (3 clubs) and 4.3s on 30,000 (15 clubs), and the panel makes a dozen such reads, which is how a page reaches half a minute as more clubs import history. It is also why the three clubs with the most imported history feel it first and every other club slows as they grow.
- **A second, smaller cost, v9.167.4 (Nov 30).** The empty-card test (`looks_unplayed_sql`: a JSONB walk with two regexps per innings plus two EXISTS probes) was added to the MATERIALIZED `auth_games` CTE, so it ran for every re-sourced game on the platform on every read: about 8 microseconds a game, 50 of the 60 ms that CTE cost on 6,000 games, and linear in the platform. The commit message records that the timing check "on a club-sized data set" was still running when it merged.
- **The fix, `superseded_ddl.py` only (no migration; the lifespan re-applies the statements on boot).** Each branch is now one grouped relation, `rolled`: a row per match (`kind = 'k'`, from `ours` / `player_games`) plus a row per batting innings, bowling spell and fielding line (`'b'`, `'w'`, `'f'`), each carrying only its own columns, grouped once by (player, season, grade). The aggregates are the old expressions with a `kind` guard added, so a player who batted twice and bowled twice is still counted once per innings and spell. A qual on `player_id` goes through GROUP BY and UNION ALL into every arm, constant or array. The empty-card test moved out of `auth_games` into the `player_games` team-sheet arm (a join to `games` by primary key), so it runs on the rows the asked-for players have, and `looks_unplayed_sql` became a CASE that tries the cheap probes first (status, then a batting line, then a spell, then the JSONB walk); its four conditions are never NULL, so the CASE and the AND agree on every row (180-combination truth table in the new suite).
- **Result, test platform with production's join indexes** (`ix_manual_{batting,bowling,fielding}_player` added: migration 037, not made by `create_all`). One player through an array: 1.2 to 1.5s down to 0.09s on 6,000 games, and 4.3s down to 0.1s on 30,000 (flat as the platform grows). 300 players: 1.4s to about 0.8s on 6,000 games, 4.4s to 0.8 to 1.9s on 30,000 (bound by the club's own rows). The profile's milestone card: 4.1s to 0.6s; the home panel's totals for 400 active players: 6.8s to 4.5s on a platform where those 400 are a third of everyone (the gain is the platform-to-club ratio, so it is larger in production). On the StatLab platform database (36,000 games, one club among 60, no re-sourced seasons) the club's clean season view read 0.93s on the previous commit and 0.16s now, `verify_season_view_speed.py` 6 of 6 with its control dumps (14,997 rows, clean and messy with 25 exclusions) byte-identical. The whole view, every source, dumped before and after: 147,599 rows, byte-identical, on data with two innings in a match, did-not-bat and NULL-run lines, ties at the top with different not-out flags, wicketless and five-wicket spells, fielding lines, reserves, called-off, abandoned, upcoming and empty games, and a shared fixture.
- **What the suite measures.** `verify_season_view_array_filter.py` (19): array read equals constant read for every column and source; the rows fed into the biggest per-player aggregate stay within a few times the players' own rows (the control, on the previous `superseded_ddl.py` and `game_status.py`, is fed 92,000 rows for a player holding ~500 and fails 4); the CASE equals the AND on every status, innings-total, batting-line and spell combination. It measures aggregate input, not table scans: on a small table the planner fairly hash-joins and reads a whole one, which a first draft of the suite flagged and which says nothing about whether the player's id arrived. Neighbouring suites, unchanged: `verify_season_total_empty_games` 14, `verify_inferred_unplayed` 24, `verify_called_off_games` 32, `verify_washout_grid` 12, `verify_reserve_players` 74, `verify_player_season_fold` 65, `verify_records_matches_played` 28, `verify_milestone_figures` 81, `verify_upcoming_milestones` 24, `verify_milestone_lens` 34, `verify_stat_exclusions` 64, `verify_game_exclusions` 55, `verify_best_bowling_figures` 15. Three suites fail the same way on the previous commit, so they are not from this change: `verify_summary_only_seasons` (FileNotFoundError in this sandbox), `verify_shared_fixture_stats` (2: "every category counts all ten, from CA's own totals"), `verify_manual_games_import` (198 of 200).
- **Not measured, and the first thing to check on the box.** No production data was available. The mechanism and the scaling are measured on seeded data; production's re-sourced game count, and whether the planner there picks the same plans, are not. After deploy, `EXPLAIN (ANALYZE)` a `v_effective_player_season_stats` read with `player_id = ANY('{<a Payneham player>}')` and look for an aggregate over `player_id` fed tens of thousands of rows. The home panel's remaining cost is the club's own size: `profile_totals` does about 30 statements for a club of active players and `played_grade_names`, the scoped residual read and `grid_matches_for_players` each cost roughly a second at 400 players.
- Still open: the four `ours` copies (one per arm of `rolled`) each scan the `auth_games` CTE against the player's rows; flat on the platforms measured, but it is the next place to look if the view is slow again at much larger scale.

## Player rankings: the club-wide rollup now reads only the club's players (v9.169.4.2, Dec 2026)

- **Found on the box.** After v9.169.4.1 the view itself read in 189 ms for 100 Payneham players (JIT off, as the app runs it), yet the club page stayed slow. Sampling `pg_stat_activity` while the page loaded caught one statement alive in 134 of 134 samples: the `WITH agg AS (... FROM v_effective_player_season_stats pss JOIN players p ...)` in `get_player_rankings`, behind `/players/{id}/rankings`.
- **Cause.** That query reads the view for the whole club by joining `players` with `p.organisation_id = :org_id`. A join condition is never pushed into the view's grouped rollups, so the whole platform's re-sourced and typed games were rolled up each call, then all but the club's rows dropped. The array filter that fixed the milestone reads (v9.169.4.1) was not in this query.
- **Fix.** `pss.player_id = ANY(ARRAY(SELECT id FROM players WHERE organisation_id = :org_id))` added to the `agg` CTE, join kept. Postgres plans the subselect once and carries it into every rollup scan.
- **Proof.** Same seeded platform as the earlier work (6,000 players, 15 clubs, 210 re-sourced seasons, JIT off): the aggregate alone 19.6s as the join, 1.4s with the array; `get_player_rankings` itself 16.7s before and 1.3s after, results identical for four players across all seasons and two single seasons (12 calls). No new suite: the equality and timing were run from a scratch script against the previous commit's function, not added to `verification/`.
- **Still open.** A club-sized read still costs about a second at 400 players. The same join-only form remains in `get_recently_achieved_milestones_for_org` (no screen calls it) and the StatLab residual CTEs.

## StatLab: Competition filter, and two derived reports that never ran (v9.169.5)

Asked for: a multi-select Competition filter in StatLab's Context, three questions first. Placement: between Season and Grade, because a competition is a group of grades (Season, Competition, Grade, then the two type pickers) and the order reads from broad to narrow. Single-competition clubs: not offered, the rule the public pill row already follows (`available_competitions` of two or more). The public setting: not tied to it. `show_competition_filters` keeps public pages simple and decides what their "All" pill sums; in StatLab nothing ticked is no filter at all, and the screen already offers Grade type and Match type ungated. One line in `ContextFiltersPanel` changes that if a club ever wants the other reading.

- Backend needed no change: `resolve_scope(competitions=)` already fed every StatLab target through `GradeScope.clause`, and the router already took the parameter. The work was proving it. Run over seeded competitions A and B on real Postgres through the shipped `statlab_query` / `statlab_derived` bodies: A + B equals unfiltered on every list target, ticking every competition equals ticking none on career, season, grade and every derived report that runs, a metric filter judges the scoped figure (an OR tree saying `runs >= 170` does not list a player under A whose 174 came in B), the competition clause is ANDed onto the whole tree (a duck that exists only in A does not leak into B through an OR branch), it ANDs with Season, Grade, Result and Match type, and junk, foreign or empty-handed ids match nothing.
- The one real gap it found: `family_career`, `family_season` and derived `most_minutes_in_season` sum season totals, which have `grade_id` NULL, so a single competition empties them (family career read 0 runs for a family with 251 in the cup). Same shape as Match type on those targets. The page marks them `noCompetition`: no picker, `pruneContext` drops the key on switching to them, a note covers an old link. Family by grade and the player targets answer it.
- A single pick on `player_career` / `player_season` leaves out history filed under no competition (BAT: 817 unfiltered, 500 league only, 77 cup only; the 240 plus 240 of season totals and an import belong to no competition). That is rule 24, but a table that stops adding up needs a line, so the page says so and tells the user to tick every competition.
- Two derived reports found failing on every run, fixed in the same change: `opening_bat_and_bowl` named a CTE `both`, a reserved word (syntax error); `most_minutes_in_season` built its scope clause on `pss.grade_id` and `pss.grade_label` but read the raw `player_season_stats`, which has neither, so any active scope (the default that leaves juniors out) raised `column pss.grade_id does not exist`. It now reads the view, as the family targets do. The view's API row carries `batting_minutes` unchanged and applies the club's excluded matches, so a figure can differ from the raw one only where a match was excluded.
- Page: `competitions` in `CONTEXT_KEYS` and `SCOPE_KEYS`, picker and chip, `MultiCheckSelect` gains `unknownLabel` so a stale id reads "a competition no longer listed" and can still be unticked, and the notes under the filters are now a list.
- Proof: `verify_statlab_competition_filter.py` 180 of 180 (skips `hat_tricks` and `bowler_fielder_combo`, which need lifespan-only tables the harness lacks and fail unfiltered too); the backend is unchanged by it, so it is a characterisation, not a control. `verify_statlab_derived_reports_run.py` 6 of 6, the previous `statlab.py` fails 4 without crashing. `verify_statlab_competition_filter_browser.mjs` 36 of 36 on the production build with the club setting OFF in the stub (wire carries nothing until a tick, `competitions=c-a,c-b`, the OR / nested AND tree arrives byte-identical, the control and the key drop on Family career, Family by season and Most batting minutes, 390px clean); the previous build fails 18 and does not crash. Unchanged: `verify_statlab_player_filter` 17, `verify_statlab_per_player` 30, `verify_statlab_team_records` 32, `verify_statlab_teammate_pairs` 44, `verify_iq_statlab` 41, `verify_club_room_statlab_scope` 10.

## Milestones in reach: kept per club and rebuilt after each sync (v9.169.4.3, Dec 2026)

- **Why it was slow.** After the view and rankings fixes the panel still took seconds, because `milestone_scan.upcoming_career_milestones` builds a full career profile (`profile_totals`) for every active player on every load: about 32 statements, three of them reads of the batting, bowling and fielding views for the whole club. On the seeded platform (one club of 400 players, JIT off) it took 6.7 to 8.9s, 8.7s of it in the database; the grade-names read 3.6s, season totals 1.7s, match counts against the by-grade grid 1.5s. It scales with the club's size and history, which is why the clubs with imported history were worst. Not measured on production: the sampler there caught nothing over 100ms in the minute it ran, so which page was loading during it is unconfirmed.
- **Fix.** `milestone_cache.py`: one list per club in process memory. Built after every sync (`schedule_rebuild`, own session, background, after the ANALYZE; a sync that ends during a rebuild queues one more, because that rebuild may predate its data). A reader never waits once a list exists: past the 5-minute TTL it gets the old list and one background rebuild starts. A failed rebuild keeps the old list and backs off 30s. The milestone scheme is part of the check, so a club changing its steps is rebuilt at once. Callers get a deep copy.
- **Why a TTL as well as the sync hook.** A sync is not the only thing that moves a figure: typed games, adjustments, imports, merges and game exclusions all do, with no sync behind them. Hooking every such route risks one missed route pinning a stale list until the next sync, so the TTL bounds it instead. Hand edits are therefore up to one TTL plus one load behind; syncs are not.
- **Not cached.** Notifications (`notification_scan`) and the admin Milestones report (`club_admin`) call `milestone_scan` directly: they want the figures as they are now and neither is a page load.
- **Proof.** Same seeded platform: direct build 6.7s; cold read through the cache 2.9s (the first read in a process still builds); second read 1.6 ms; a read while a background rebuild runs 2.3 ms; rows identical to the direct build for three clubs (186, 158 and 194 rows), cold and kept. `verify_milestone_cache.py` (no database) covers one build for ten cold readers, the old list served at once past the TTL with one rebuild for five readers, the post-sync rebuild, the queued second rebuild, a scheme change, a failed first build not cached, a failed background rebuild keeping the old list and not retrying inside the back-off, and TTL 0 switching it off; two mutations (rows handed out uncopied; expired readers made to wait) each fail it. Existing suites pass with the cache on: `verify_upcoming_milestones` 24, `verify_milestone_figures` 81, `verify_milestone_lens` 34, `verify_milestone_adjustments` 21, `verify_milestone_scheme` 38, `verify_social_milestones` 27.
- **Still open.** The first read of a club after a deploy builds (the cache is per process and a deploy empties it); a warm-up at startup would remove that. The build itself is unchanged and still seconds at 400 players.

## Top Batters and Top Bowlers (all seasons): kept per club and rebuilt after each sync (v9.169.4.4, Dec 2026)

- **Why.** The milestone cache (v9.169.4.3) worked, so the same treatment went to the home page's other two slow sections. On the seeded platform (a 400-player club, JIT off) each board read took 3.5 to 5.8s: about 4.5s in `get_batting_leaderboard_extended` / `get_bowling_leaderboard_extended` and 0.5 to 0.8s in the profile lift (`raise_board_games_to_grid`), against 0.01s for the scope and the hidden-player filter. Two boards on every home page load.
- **What is kept.** `leaderboard_cache.py`, written to behave exactly like `milestone_cache.py` (per process, TTL 5 minutes, served stale while one background rebuild runs, rebuilt after every sync from `sync.py` after the ANALYZE and after the milestone rebuild, a sync that ends mid-rebuild queues one more, a failed rebuild keeps the old board and backs off 30s). Because a board has many request shapes, only the home page's is kept (`cacheable`), and a rebuild after a sync re-runs every shape the club has been asked for in the last week (at most 24 per club, least recently read dropped first), one after another.
- **Viewer rules.** The kept rows are the build and the profile lift before the hidden-player filter; the router runs `_visible` on a copy per request. The lift works one player at a time and its row cap (5,000) equals the largest limit, so lifting before the filter gives the same rows as after. The grade scope, which carries what this viewer's club hides, is in the key.
- **Proof.** The real route bodies on the seeded platform, cache off (the old path) against cache on, three clubs, batting and bowling: cold and kept rows equal the old path's every time; with the top player hidden from the public the kept board and the old path agree and drop that player; unhiding him restores the old rows. 3.5 to 3.8s per board before, 4 to 7 ms kept; a cold read costs the same as before. Requests that are not the home page's (a sort by average, limit 20) add nothing to the cache. `verify_leaderboard_cache.py` (65 checks, no database) covers which requests are kept, one build for ten cold readers, stale-at-once past the TTL with one rebuild for five readers, the post-sync rebuild of every board a club has been asked for and no other club's, the queued second rebuild, the week-old board dropped, the per-club cap, failed builds and failed lifts not kept, and TTL 0; four mutations (rows handed out uncopied, the key ignoring the scope, expired readers made to wait, `cacheable` ignoring the season) each fail it. Existing suites with the cache on: `verify_board_games_match_profile` 66, `verify_hide_juniors` 67, `verify_called_off_games` 32, `verify_game_exclusions` 55, `verify_rate_coverage` 126, `verify_club_room_records` 24, `verify_player_season_fold` 65, `verify_captain_stats_manual` 18, `verify_club_pss_and_jit` 31. Three suites fail the same way on the previous commit, so they are not from this change: `verify_leaderboard_grade_matches` (6: "Spinks reads 11 matches -- 22"), and `verify_junior_residual_scope` and `verify_competition_all_residuals` (cannot authenticate to Postgres as `postgres` in this sandbox).
- **Not done.** The Leaderboard page's own requests are still built per load. The two caches (`milestone_cache`, `leaderboard_cache`) repeat the same stale-while-rebuild logic; folding them into one shared core is worth doing if a third section is added. The first read of each board after a deploy still builds.

## The kept home page lists survive a restart (v9.169.4.5, Dec 2026)

- **Why.** The milestone and board caches (v9.169.4.3, .4) were memory only, so every deploy and every backend restart sent each club back to a cold build of several seconds per section on the first visit.
- **What.** Table `kept_stats_cache (cache, cache_key, organisation_id, version, built_epoch, built_at, meta, payload)`, primary key `(cache, cache_key)`, FK to `organisations` ON DELETE CASCADE, migration 405 (additive; the downgrade drops only the tables it added). `services/kept_store.py` is the only reader and writer: tagged JSON codec (UUID, Decimal, date, datetime, tuple and non-finite floats round trip as the same types), `load`, `save` (an older `built_epoch` never replaces a newer row), `load_meta`, `forget`, and `spawn` for fire-and-forget writes. Every function swallows and logs its failures, so a database problem leaves the caches behaving as they did in memory. Milestones: one row per club, `meta` holds the scheme repr. Boards: one row per board key, `meta` holds the request (scope parameters) so a post-restart sync can resolve the scope again and rebuild; a scope that no longer matches drops the row.
- **Freshness.** A stored copy is used only at the current `VERSION`, for the same scheme, and under `PERSISTED_MAX_AGE_SECONDS` (24 hours). The cap exists so a list from before a hand edit made days ago is never served, even once. A stored copy older than the TTL is served once and refreshed behind the read, as in memory.
- **Proof.** `verify_kept_cache_store.py` on a real Postgres (39 checks): the DDL run twice, round trip with real row types, write ordering, version isolation, `load_meta`, cascade, never-raises (unkeepable value, damaged row, missing table), downgrade scope. Controls: removing the newer-row guard fails the ordering check; storing Decimals as strings fails three. The no-DB suites gained a `FakeStore` and persistence sections (milestones 38 checks in all, leaderboard 71; they were 26 and 51 before). Restart check on the seeded platform (three clubs, milestones plus both boards): built, memory dropped, the build functions replaced with ones that raise, every list read back equal from the table in 2 to 6 ms.
- **Not done.** The first read after a deploy of a club with no stored row, or one older than a day, still builds. Hand edits are still carried by the 5 minute TTL.

## The top players' pages are kept per club and rebuilt after each sync (v9.169.4.6, Dec 2026)

- **Why.** The user's point: almost every click on the home page goes to one of the 5 top batters, the 5 top bowlers or a milestone player, so those pages should be ready too. On the seeded platform (a 400-player club, JIT off) a player page is 22 requests and 6.6 to 6.8s in total: `/rankings` 2.6s, `/stats` 1.6s, `/seasons` 1.0s, `/team-breakdown` 0.4s, `/competitions` and `/formats` about 0.2s each, the rest under 0.1s.
- **Design.** A kept HTTP answer, not a kept calculation, because the gate (`_gate_junior_hidden_player`: hidden, removed, junior-hidden) and the per-viewer rules live on the request. `player_page_cache.serve` is a second router-level dependency after the gate and raises `KeptPage`, which an app-level handler (`main.py`) turns into the stored body; `KeptPlayerRoute` (the router's `route_class`) stores what a route has just produced. The gate now also records `request.state.player_org` and `request.state.player_hidden` (the junior grades this viewer's club hides), which `serve` reads. Memory is a 96 MB LRU over the table; a memory miss reads the table before computing. Rebuild: after the home lists have been rebuilt, the warm set is worked out (`leaderboard_cache.top_player_ids`, `milestone_cache.top_player_ids`, both new, plus `wait_idle` on each), pages of players who left it are dropped, and the real routes are asked one at a time through a private FastAPI app holding only the players router. Queries visitors have opened are recorded per player (`recipes`, stored with the warm set in `kept_stats_cache`) and asked again after each sync, since the page's query strings depend on its filters.
- **What can go wrong, and the guard.** A signed-in user is never served or stored. A stranger cannot fill the table: unknown parameters and long queries are not kept and a player has at most 40 recorded queries (the bare defaults are always kept). A forged refresh header does nothing (random per-process token, constant-time compare). A rebuild that fails or a refresh that fails leaves the old page and is not retried for 30s. A rebuild stops asking for a player the gate answers 404 for.
- **Proof.** `verify_player_page_cache.py` (92 checks, no database): a fake players app carrying the real dependency and route class behind a fake gate, with the routes counting their own runs. Eleven mutation controls each fail the suite (signed-in served, hidden grades left out of the key, unknown parameters kept, no recipe cap, older build overwrites, no 24 hour limit, forged header accepted, refresh not single-flight, rebuild keeps asking a 404 player, a returned 503 stored, a non-warm player stored). `verify_kept_cache_store.py` gained the page table (11 checks, 50 in all). On the seeded platform through the real players router and real gate: kept bytes equal the uncached bytes for all 76 comparable reads (4 players, every route; the other 12 are routes that answer 500 on that database and are not kept); a full page of 22 routes took 70ms kept against 6.6s; a hidden player (`is_public` false) and a removed one (`privacy_hidden_at`) both read 404 with a kept page in place, and the page is served again once restored; after dropping memory the page comes from the table in 7 to 8ms with the warm set read back. A rebuild for one club took 95 to 103s for 14 players (266 pages, 391 kB in the table, 3 MB in memory). `verify_player_privacy.py` (141), `verify_hide_juniors.py` (67), `verify_player_page_dashboard.py` (130) and `verify_captain_stats_manual.py` (18) pass unchanged.
- **Not done.** The rebuild is the most expensive background job so far: about 100s of database time per busy club per sync, one club at a time, and it only runs for clubs whose home boards are being kept. If that is too much, `BETTERSTATS_PLAYER_PAGE_PREWARM=0` leaves only the on-demand fill. `/rankings` (2.6s) is the slowest single route and was not changed. Pages of players outside the warm set, the teammate split route and everything an admin sees are built per request as before. A player page for a club that has not synced or been opened in a week is not kept.

## v9.169.4.7: the Leaderboard page's lists are kept

- **Why.** The home page boards and the player pages were kept, but every click on the Leaderboard page (batting, bowling, fielding, SIRS, and each sort inside them) still ran its own build of 3 to 4 seconds on a 400-player club.
- **What changed.** `services/leaderboard_cache.py` now keeps six kinds (batting, bowling, fielding, SIRS batting, SIRS bowling innings, SIRS bowling match) under one key shape `(kind, club, scope, JSON args)`, `VERSION` 2, so stored boards of the old shape are ignored. The six `/leaderboard/*` routes ask `cacheable(kind, ...)` and fall back to their original inline builders for anything it refuses (a grade picked by id, a limit over the cap, an unknown sort). The first request shaped like the page's (limit 30, SIRS 200) registers the other 21 sub-groups under the same filters, with the minimums the page itself sends for each sort, and builds them behind the read, once an hour per filter state. A sync rebuilds every board the club has been asked for, home boards first, one build at a time. Boards with no rows are not kept and not remembered. Memory is bounded at 48 MB with the home boards exempt; an evicted board is read back from `kept_stats_cache`. `top_player_ids` reads only the home boards, so a sub-group never widens which player pages are rebuilt. After a restart the first page-shaped read now warms its siblings from the table instead of rebuilding them (found by the suite: 21 builds where 0 were needed).
- **Proof.** `verify_leaderboard_cache.py` (118 checks, no database) covers the cacheable matrix, each kind's builder arguments, the 22-board family and its per-sort minimums, a visitor's own minimum, warming off, a second filter state, a rebuild after sync, restart recovery from the table, empty boards, the memory bound, home-first order and one build at a time. Nine mutation controls each fail it (warm skips the table, every request page-shaped, no home exemption in eviction, rebuild order ignores home, `top_player_ids` reads all boards, no build slot, empty board kept on rebuild, warming ignores the switch, family re-warmed on every read). On the seeded platform, through the real route bodies for three clubs: all 22 boards read from the kept cache equal the uncached rows, a hidden top player is dropped per request with the same kept rows, and after dropping memory all 22 come back from the table equal (95 to 223 ms for 22 reads, against 61 to 65 s uncached). `sirs bowling-innings` has no rows on that data, so it is correctly not kept. `verify_player_page_cache.py` (92), `verify_milestone_cache.py` (38), `verify_kept_cache_store.py` (50), `verify_player_privacy.py` (141), `verify_hide_juniors.py` (67), `verify_player_page_dashboard.py` (130) and `verify_captain_stats_manual.py` (18) pass unchanged.
- **Cost.** One filter state is 21 background builds, 60 to 62 s of database time per club on the seeded platform, plus the first read's own 3.6 s. A sync repeats that for every filter state a club's visitors have used, one build at a time across all clubs, after the 100 s of player pages and 6 s of milestones. `BETTERSTATS_LEADERBOARD_PREWARM=0` stops the sibling warm-up (a visit then fills only the board it asked for), `BETTERSTATS_LEADERBOARD_CACHE_TTL=0` switches the cache off.
- **Not done.** A first visit to a new season or grade still waits for its own board (3 to 4 s). The records pages and StatLab are not kept. A change to the Leaderboard page's default minimums or sort list needs the matching edit to `PAGE_MIN_*` and `SORTS` in the cache module, or those clicks are a cold build.

## v9.169.7: the Records page's answers are kept

- **Why.** The Records page asks for three things on every load: the record book (about 40 aggregations in one request, 2.5 to 8s on the seeded 400-player club, 7 to 9s the first time the by-grade grid loader is cold), the Milestones tab (9.5 to 11.5s, mostly annotating every player who has a milestone) and, when its tab is open, the Club tab (a single per-game pull, 0.02s on that seed). The same answers are rebuilt for every visitor.
- **What changed.** `services/records_cache.py` keeps all three per club and filter state, in memory and in `kept_stats_cache`, on the same rules as the home boards (rebuilt after every sync, newest request first, served past the 5 minute TTL while one rebuild runs, failed rebuild keeps the old payload). The three route bodies became builders (`build_records`, `build_club_records`, `build_milestones`) taking the hidden grade ids as an argument, and the routes now do the per-request work: the hidden-player pass on a copy, and for Milestones the lens (`milestone_activity.lens_for`, split out of `annotate_players`). A read of the record book registers the Club and Milestones requests under the same filters and builds them behind it. The Milestones key includes a fingerprint of the club's increments, which is what keeps `verify_milestone_scheme.py` and `verify_milestone_grade_schemes.py` passing with the cache on. The record book's three swallowed failures (residual totals, typed high scores, games vs profile) append to a `degraded` list so a payload missing one is returned and not kept. `debug_timing` and uncacheable requests run the original in-order timed path (`inline_viewer=True`).
- **Proof.** `verify_records_cache.py` (100 checks, no database) covers which requests are kept, the key (filters, hidden grades, scheme), one build for ten readers, past-TTL behaviour, failures and back-off, degraded and empty builds, sync rebuild order and the queued second sync, tab warming (once per hour, switchable), restart recovery from the table, the per-club cap, the memory bound with read-back, the per-request hidden-player pass and Milestones lens through the real route bodies, and that `debug_timing` is never kept. Fifteen mutation controls each fail it. On the seeded platform, comparing the previous route code against the refactored route cache-off, a true cold build, a kept read and a read back from the table: all four equal for every state tried (default, finals, a grade, a season, gender, captain, categories, a Milestones grade, Club by grade and season), across three clubs, including with a hidden top player (gone from the very next request and back when unhidden). Kept reads took 2.5 to 6ms and table reads 8 to 13ms, against 2.3 to 8s (record book) and 9.5 to 11.5s (Milestones). The seeded platform has no club-tab games, so the Club tab was compared on `verify_club_records.py`'s fixture (180 rows on the default state, 5 states, cold, kept and codec round trip all equal). `verify_records_timing.py` (47), `verify_club_records.py` (93) and the other suites that call these routes pass as they did before; six of them now set `BETTERSTATS_RECORDS_CACHE_TTL=0` because they change data and read the same request again. `verify_cricketstatz_import.py`, `verify_records_history_under_filters.py`, `verify_scorebook_innings.py`, `verify_shared_fixture_stats.py` (2) and `verify_stat_exclusions.py` (1) fail identically on the commit before this release.
- **Cost.** A filter state is about 13 to 18s of background database time per club per sync (record book 2.5 to 8s, Milestones about 10s), in a build slot of its own beside the home boards' and the player pages'. A club is remembered for 45 requests at most (about 15 states), and a request nobody has read for a week is not rebuilt.
- **Not done.** The first visit to a new filter state still waits for its own record book. The grades list (`/records/{org}/grades`, 0.01s) is not kept. A `gender` or `finals_only` state with no rows is not kept and is rebuilt on every read (the record book for gender=female took 2s on the seed, which has no female players).

## v9.170.0: every public-page cache is built before a visitor asks, and again after every change

- **Why.** Five caches now keep the public pages' answers (home boards and milestones, Leaderboard, Records, player pages) but each one only learned what to keep when a visitor asked first, and a new club's first visitor waited for all of it. StatLab was not kept at all (`/statlab/query` 13 to 30s on a large seeded club for a career list). A Super Admin also had no way to rebuild one club, let alone a group.
- **What changed.**
  - `services/statlab_cache.py` keeps `/statlab/query` and `/statlab/derived/{name}` (so every saved report, which the page replays as one of them) per club and request, on the same rules as the Records cache (stale-while-revalidate, single flight, a build slot, back-off, restart recovery from `kept_stats_cache` under cache name `statlab`, no migration). The routes became thin: `build_query` and `build_derived` hold the old bodies, the route applies the hidden-player pass to a copy. A request that reads today's date, an empty answer and an unrunnable request are never kept.
  - `services/public_cache.py` is the one orchestrator. The job rebuilds what visitors have asked for, asks for the default pages the way a visitor does (a private in-process app, no cookies, anonymous viewer, so the keys match a real read by construction), waits for the stores, then rebuilds the player pages. `report_request` is a Python port of the StatLab page's replay of a saved report, used for up to 30 approved club-visible reports, most viewed first.
  - Triggers: a club's first sync, every sync (`sync.py` now schedules one rebuild instead of four), `post_sync` from `_sync_safe` only when grouping or pairing changed something, and a `rebuild_after` dependency on the typed-game, adjustment, import, CricketStatz, exclusion, fall-of-wickets, season-merge and grade-rename write routes. CricketStatz schedules when its detached import ends. Edits debounce (20s, at most 300s); sync, new club and the buttons run now; one run per club at a time plus one queued rerun. The hard refresh holds the club until it finishes.
  - Buttons: club admins get REBUILD PUBLIC PAGES on the Sync screen (`POST /club-admin/public-caches/rebuild`, `RUN_SYNC`) with a status line; a Super Admin also gets reset-and-rebuild. All Clubs gets a Super Admin panel (`PublicCacheRebuild.jsx`, `POST /club-admin/super/public-caches/rebuild`, `bulk-status`, `bulk-cancel`): pick a group, search, untick, and clubs are built one at a time with progress and cancel. `GET /super/clubs` now returns `public_pages_built_at`.
- **Proof.**
  - `verify_statlab_cache.py` (91 checks, no database) and `verify_public_cache.py` (149 checks, no database: job order, requests and scope, debounce, max wait, immediate triggers, one queued rerun, hold and release, reset, off switch, `rebuild_after` semantics, the club-by-club run, `report_request`, route wiring). Fifty-four mutation controls on the orchestrator and its wiring each fail it, except one that is equivalent (the bulk run's own `except` only logs, because the task's `finally` still clears the running flag). Four were missed on the first pass (a held club still running, a bare `manual` reason not being immediate, a failing job not recorded, a scheduler error escaping `rebuild_after`), and the suite was tightened until each failed it. Thirty-one controls on the StatLab cache fail `verify_statlab_cache.py`, one of them equivalent (context key order, already sorted in the key).
  - The orchestrator suite found a bug in this release before it shipped: `public_cache.py` imports `Request` inside `rebuild_after` and the module uses `from __future__ import annotations`, so FastAPI read `request: Request` as a query parameter and every write route answered 422. `Request` and `Depends` are now imported at module level.
  - StatLab on the seeded platform: the previous route code, the new route inline, a true cold build, a kept read and a read back from the table were compared on all 11 targets, 8 derived queries, a tree filter, a season, categories and a second page, across two clubs, including a hidden top player (gone from the next request, back when unhidden). All equal except `spell_list` on one club, where the previous code also differs from itself between runs (tie order). Kept reads took 1 to 25ms, table reads 3 to 28ms.
  - `verify_public_cache_rebuild_browser.mjs` drives All Clubs and the Sync screen in Chromium with the API stubbed: each group's membership, archived loading, search, ticks, the exact request body, progress, failures, cancel, a run already going at page open, and no sideways overflow at 390px (the header button wrapped the page to 424px before the header row was allowed to wrap).
  - First prime on the seeded platform's 400-player club from an empty cache (`kept_stats_cache` and `kept_player_pages` cleared for it): 8 requests, no failures, and it left 23 boards, the milestones list, the warm set, 2 records answers and 272 player pages. The eight reads a visitor then makes (home batters, bowlers and milestones, the Leaderboard page, the record book, Club and Milestones tabs) took 7 to 50ms each, so the keys match a real read. The prime took 42 minutes, but it shared the machine with four mutation runs and a regression batch, so treat that as an upper bound; on a quiet machine the same club's separate pieces were minutes (record book 2 to 8s, Milestones about 10s, the 22 boards the bulk). The seeded club has no approved shared reports, so the StatLab replay was proved by the suite and not on this club.
- **Cost.** A sync now ends with a full public rebuild (home, Leaderboard family of 22 boards, Records, shared reports, player pages), including syncs that wrote nothing; where nothing moved most of it is a kept read. A brand-new club may rebuild twice when grouping runs (`post_sync`). Env knobs: `BETTERSTATS_STATLAB_CACHE_TTL`, `BETTERSTATS_PUBLIC_CACHE_PRIME` (0 turns the orchestrator off), `BETTERSTATS_PUBLIC_CACHE_DEBOUNCE`, `BETTERSTATS_PUBLIC_CACHE_MAX_WAIT`.
- **Not done.** StatLab presets are client-side and are not primed (only approved club-visible saved reports are). A `family_*` target or a state with no rows is not kept, so it is still built on every read. The bulk run is in memory: a deploy mid-run ends it, and the rows built so far stay built.

## v9.170.1: a public-page rebuild can be scheduled for a set of clubs

- **Why.** The All Clubs bulk rebuild (v9.170.0) only runs now. Rebuilding a few hundred clubs is a long background job, so the Super Admin wanted to pick the clubs and a quiet time, such as 2am tomorrow.
- **What changed.**
  - Table `public_cache_schedules` (migration 406, DDL once in `services/public_cache_schedule_ddl.py`, mirrored in the `main.py` lifespan; the downgrade drops only this table). A schedule is a row, not a timer, so a restart before the due time loses nothing. Rows are never deleted: cancelling a pending one marks it `cancelled`.
  - `services/public_cache_schedule.py`: `run_forever` (started by the lifespan, cancelled on shutdown) looks every 30 s. `tick` claims the earliest due `pending` row with `UPDATE ... WHERE id = (SELECT ... FOR UPDATE SKIP LOCKED) RETURNING`, then runs it through `public_cache.start_bulk` with two new callbacks (`on_club` writes progress to the row, `on_finish` writes the end state). A busy runner leaves the row untouched until it is free. More than 6 hours past due is `skipped` with a note; rebuilds switched off (`BETTERSTATS_PUBLIC_CACHE_PRIME`) is `skipped` with a note; clubs are re-read at run time and deleted ones are skipped and counted in the note. Start-up marks any `running` row `interrupted`, because the in-memory runner died with the process. A stop from the panel ends the row as `interrupted` with a "Stopped" note.
  - Routes, all `require_super_admin`: `POST /club-admin/super/public-caches/schedules` (`run_at` must carry a timezone, be at least 60 s ahead and at most 60 days out; clubs capped and de-duplicated; unknown clubs counted as `skipped`, none existing is 404), `GET` the same path, and `POST .../{id}/cancel` (404 unknown, 409 not pending).
  - All Clubs: a schedule section under the rebuild controls. The picked clubs and group label are what is sent, `run_at` is the browser's local time as UTC, and the list refreshes every 30 s and when a run ends.
- **Proof.**
  - `verify_public_cache_schedule.py` (97 checks, real Postgres, scratch database whose name contains `schedule`): DDL twice and the downgrade, create/list/cancel, claim order, racing ticks start one run, a lost race gives the row back, late/switched-off/deleted-club paths, progress and failure counts, stop mid-run, restart, a loop that survives a failing tick, a tick that never raises, a bulk callback that raises, the route validation, and the lifespan and migration wiring. 37 mutants (claim without `SKIP LOCKED` or without the status or due-time guard, busy check removed, late skip removed, restart pass removed, cancel allowed while running, route validation removed, callback errors escaping, DDL default or foreign key changed, among others) are all caught; three of them first slipped through (busy runner, raising callbacks, and route checks that crashed instead of failing), and the suite was tightened until each failed on exactly its own behaviour.
  - `verify_public_cache_rebuild_browser.mjs` now has 123 checks: with the browser clock and zone fixed (Brisbane, 10pm), the default is the next 2am, a start within an hour of 2am rolls to the next night, the POST carries the ticked clubs, the UTC instant and the group label, a past or empty time is refused on screen and sends nothing, a server refusal is shown, the list renders every status with its note, only waiting rows have Cancel, and Cancel posts to that row. Checked at 1440 and 390 pixels with no sideways overflow. A control build (local time sent instead of UTC, the one-minute check removed, Cancel on every row but Done) failed 10 checks.
  - Route audit still 69 FAIL (the baseline); `verify_public_cache.py` and `verify_statlab_cache.py` still ALL OK.
- **Cost.** A schedule is one row and one 30 s query on the loop. The rebuild itself costs what the manual bulk rebuild costs.
- **Not done.** Recurring schedules ("every night at 2am") are not offered. One backend process is assumed: the start-up `interrupted` pass would mark another worker's live run. There is no email or push when a schedule finishes.

## v9.170.1.1: rebuild progress stays in view on All Clubs

- **Why.** The progress line sat at the bottom of the panel, below the schedule list, so it scrolled out of sight, and the panel only polled once it already knew a run was going, so a scheduled run that started while the panel was open was never noticed.
- **What changed.** `PublicCacheRebuild.jsx` polls `bulk-status` the whole time the panel is open (3 s during a run, 10 s otherwise) and refreshes the schedule list every 5 s during a run. The progress block moved to the top of the panel and gained a `role="progressbar"` bar, the percentage, the live `failed` count and a Stopping line when `cancel` is set. No backend change.
- **Proof.** `verify_public_cache_rebuild_browser.mjs` is now 151 checks: a run that starts on the server while the panel is open appears without a reload, the numbers on the bar, its width, that it sits above the schedule section and the rebuild button, that it follows the run, the Stopping line, the schedule list refreshing, and the end state, at 1440 and 390 pixels. A control build with the old polling failed on the first of them (the run never appeared); the bar-width mutant was built into the same control but the script stopped at that first failure, so it was not exercised separately.

## v9.170.2: Records loads for large clubs

- **Reported.** Shoalwater Bay's `/records` page showed "No records data available" on both Batting and Bowling. The log held four `slow records request` lines with `games_to_grid` at 258 s (Shoalwater Bay) and 181 s (another club) against 2 to 3.5 s for the rest. The proxy gives up at 60 s, so the browser got a 504, and `Records.jsx` took any failed fetch for "no data". A request that times out at the proxy writes nothing to the backend log until it finishes, which is why the only trace was the slow line, minutes later.
- **Cause.** `aggregations._grid_shadow_cte` defines `shadow` (games a player is named in that another card has displaced) and `_GRID_SHADOW_JOIN` read it once, from a correlated LATERAL. Postgres 12 and later folds a CTE used once into its reader, so the whole of `shadow` (a scan of `games`, joins to `manual_games` and `game_appearances`, an anti-join against `appearances`) ran once per appearance row; with nested loops off, as a Records request runs, the LATERAL also hash-joined `grades` and `seasons` on every loop. The plan showed `loops=12307`. Cost grows with the number of appearances and with the size of `games`, `grades` and `seasons`, so it is a few seconds on a small club and minutes on a large one. `scope_active` (a club with junior grades, the default view) doubles the work because the filtered grid reads the appearances twice.
- **What changed.** `shadow` is `MATERIALIZED` and its grade and season joins moved inside it. The LATERAL is gone: a second materialised CTE, `shadow_pick`, chooses once per (player, card) the nearest displaced game inside three days (closest date, then game id), and `_GRID_SHADOW_JOIN` is a keyed join to it. Same rows as before. `records.py` bounds the games-vs-profile step with `SET LOCAL statement_timeout` (25 s, `BETTERSTATS_RECORDS_GRID_TIMEOUT`, 0 means none). Past it the step fails into the existing `degraded` path: boards with the matches held, a logged traceback, no kept copy. `Records.jsx` now tells a failed load from an empty one and offers TRY AGAIN.
- **Proof.** Perf database copy (400 players, 160 displaced cards built around 120 players): the grid read went from 18.1 s to 2.5 s and `_grid_inputs` and `grid_matches_for_players` matched the previous code byte for byte, plain and with an active scope; with the shadow rule switched off the same comparison differed for 357 of 400 players, so the scenario does exercise it. The full Records request on that copy went from 11.9 s to 2.7 s with the scope active. `verify_grid_linked_card_grade.py` is now 42 checks: the previous code passes the 39 correctness checks and fails the 3 plan checks (`shadow` and `shadow_pick` are their own CTEs and each is evaluated once); nine mutants of the new SQL were caught across three runs with random ids, and the tenth (dropping `sd.card_id <> mg2.id`) cannot be caught because `shadow` already excludes any card the player is on. `verify_records_grid_timeout.py` (20 checks): a step made slow with `pg_sleep` is cut at the bound, the build says `games vs profile`, logs it, keeps the held matches, leaves a usable transaction and no temp tables; the previous code waits the full 3 s and fails those checks; six mutants caught. The existing records, cache and grid suites pass; `audit_route_access` stays at its 69.
- **Not verified.** Shoalwater Bay's own data. The 258 s figure is the club's log; the local reproduction is a synthetic club on the perf database, so the production time after the change is a prediction (seconds) until the next slow-request line shows it. `called_off_games` has two failures that are identical on the previous commit and are not caused by this.
- **Trap found on the way.** A mutation harness that reuses one scratch database across mutants, or leaves `__pycache__` in the copied tree, reports mutants as missed or caught for the wrong reason. Use a fresh database per mutant and `PYTHONDONTWRITEBYTECODE=1`.

## v9.170.3.1: rebuild progress moves while a big club builds

- **Reported.** All Clubs, REBUILD PUBLIC PAGES, one club (Applecross) selected: "Building 1 of 1" and 0% for as long as anyone watched. Then: it should show visible progress every 5 to 10 seconds if possible.
- **Cause.** The bar counted whole clubs (`_bulk["done"]`), so one club could only be 0% or 100%. The v9.170.1.1 step line moved between steps, but one step (Records, player pages) can itself run for minutes.
- **What changed.** `services/rebuild_progress.py` is a small registry per club. Each cache reports its own units: Records, Leaderboard and StatLab count kept requests, player pages count pages asked, and `build_records` reports each query through `hint()` (a hint can never complete a unit, only a tick does, and it never moves backwards). `public_cache.bulk_status()` adds `parts`, `club_fraction` and `since_progress` for the club being built, and `PublicCacheRebuild.jsx` draws them, falling back to the step and then to whole clubs for a server without them. The registry is cleared where the club is picked up as `current`, not only when its job starts, so the last run's finished parts cannot show as a full bar for a moment.
- **Proof.** `verify_public_cache.py` (progress parts: shares add to 1, hints monotonic and capped, ticks clear sub-progress, the bar never goes backwards through a run and moves in more than the phase jumps, the stale-bar gap) and the records, leaderboard and player page suites check each cache's own counts. Five mutants of the registry and status code were caught; a sixth (no clear at pickup) was missed until the stale-bar check was added, then caught. `verify_public_cache_rebuild_browser.mjs` is 173 checks including a 37% bar for a single club with none finished, the part counts, the heartbeat line, the fallback, and no overflow at 390 px; the earlier build timed out waiting for that bar.
- **Not verified.** Applecross itself: a real rebuild on production. The query hints assume 38 queries in a Records build (`EXPECTED_QUERIES`); a single heavy query, or one StatLab report, can still take longer than 10 seconds, so a gap that long between movements is possible for the biggest clubs. The heartbeat line says how long it has been, so a stall and a slow step can be told apart.

## v9.170.3.2: kept answers with a long key are saved

- **Found.** While chasing a rebuild for Applecross Junior that looked stuck (that was the old panel, see v9.170.3.1), the backend log held about twenty tracebacks in 15 minutes: `ProgramLimitExceededError: index row size 7104 to 7200 exceeds btree version 4 maximum 2704 for index "kept_stats_cache_pkey"`, from `kept_store.save`.
- **Cause.** The table's primary key is `(cache, cache_key)` and the key text is a JSON list of ids (Records, StatLab). A club with many grades and seasons reaches 7 KB, and Postgres refuses an index row over 2704 bytes. Writes are fire and forget, so the build itself worked and the page was served, but nothing for that club reached the table: every deploy sent it back to a cold build.
- **What changed.** `kept_store` stores a key over `MAX_KEY_BYTES` (1000 bytes, counted in UTF-8) as `h:` plus its SHA-256, and puts the original in `meta` under `__key`. `load` and `forget` map the key the same way, and `load_meta` hands back the original key (the Records, Leaderboard and StatLab restores `json.loads` it) and the caller's own meta. A short key is stored exactly as before, so no migration and nothing to move.
- **Proof.** `verify_kept_cache_store.py` writes a 7 KB key of ids: the previous code fails with the production error and returns False. Seven mutants caught, two of which needed a new check (the bookkeeping field leaking into `load`, and counting characters instead of bytes). Records, Leaderboard, StatLab, milestone and player page suites pass.
- **Not verified.** Production. A repetitive key of the same length does not fail, because Postgres compresses an index row before checking its size; ids do not compress, which is why the real keys fail and the first test key did not.

## v9.170.3.3: default pages report progress and name the request in flight

- **Seen.** The first run on the new panel (Bannockburn, 2 clubs) read "Step 5 of 6: Default filter pages (3 min 7 s, 3 min 38 s on this club)" and "Last progress 2 min 16 s ago". So the four stores took about 30 s together and the default pages took over three minutes with nothing reported. The panel only showed up after a hard reload because the tab had been open across the deploy and was still running the old bundle.
- **What changed.** `_ensure_defaults` builds the whole list of requests first (home batters, bowlers, milestones, the Leaderboard page, the three Records tabs, each shared StatLab report), begins the `defaults` part with that total, ticks once per request and runs each under `rebuild_progress.unit`, so the Records query hints move it inside a request. `_note` puts the request name on `step["detail"]`, which `bulk_status` returns and the panel prints ("now on records club"). The shares in `PARTS` moved to 2, 6, 10, 5, 30 and 47 percent (milestones, Leaderboard, Records, StatLab, default pages, player pages).
- **Proof.** `verify_public_cache.py` checks that each request shows its own name while it runs, the done count rises by one per request, the total is the number of requests, and `bulk_status` carries the name; four mutants caught (no tick, no name, total 0, detail not exposed). The browser script is 175 checks including the step line with the name.
- **Not verified.** The shares are a judgement from one club's timings. A single request (most likely a Records tab) can still take minutes, and the panel will now say which one.



## Venue records in StatLab and Ask BetterIQ (v9.170.5)

- **Reported.** A club wanted its all-time record at a ground, and individual performances there for selection. Ask BetterIQ said venue records were not tracked, and StatLab had no venue filter, although every game row carries `venue`. BetterIQ's Team Analysis (top 10 grounds) and Opposition report (grounds against one opponent) and the player profile's by-venue split already existed; nothing answered "our record at X" or "who goes well at X" across the club.
- **What changed.** `venue` is a MATCH context filter (`LOWER(g.venue) LIKE %x%`), in the residual-disqualifying keys, read by the router's query-string whitelist and by Ask IQ's `statlab_report`. `game_universe` carries the trimmed venue, and the match, innings and spell lists return it (cache VERSION 2). New derived report `record_by_venue`: one row per ground with matches, W, L, D, unknown (no roster line, so no side, so no result), win % over known results, first and last game; "Venue not recorded" last. Player filter keeps the games that player played. `picker-values?kind=venue` feeds a Venue picker in the filter panel; chip "At: ...". The match list shows a VENUE column. The Ask IQ prompt sends venue questions to these reports.
- **Proof.** `backend/verification/verify_statlab_venue.py`: 35 checks through `run_derived`, `run_query`, the routes and `iq_statlab.build`; the previous commit fails 35 of 39 (the four passes are baselines and an absence check). `frontend/verification/verify_statlab_venue_browser.mjs`: 22 checks, wire params, chip, columns, 390px; the previous build fails 16. Existing suites re-run green: derived reports run, iq_statlab, player filter, competition filter, cache, per player, teammate pairs, team records, club room scope.
- **Not covered.** Venue names are matched as the scorecard spells them; two spellings of one ground ("WACA" and "W.A.C.A. Ground") are two rows. An intra-club fixture counts one win and one loss, as the match list does. The Ask IQ prompt change was not run against the live model.

## Venue merges and typed grounds (v9.170.6)

- **Reported.** After v9.170.5 a club pointed out that one ground spelt two ways shows as two venues, and asked for a fix inside admin. It also said Play-Cricket had dropped the venue from many older games and asked to type those in on the same screen.
- **What changed.** Migration 408 (`services/venue_alias_ddl.py`, mirrored in the lifespan) adds `venue_aliases` (org, alias key, canonical name, `undone_at`) and `game_venue_fills` (org, game id, venue, `cleared_at`), each with a partial unique index on the live row. `services/venue_names.py` holds the one read rule: card ground, else the club's typed ground, then the club's live alias for that key (lowercase, trimmed, spaces collapsed). StatLab's universe, picker and venue filter, `get_player_by_venue`, `iq._venues_vs` and `iq_team._per_game` all read through it; filters and "has a ground" tests use the raw (unmerged) form so a card spelling still matches. Admin routes under `/admin/venues*`, `/admin/merge-venues`, `/admin/venue-merges`, `/admin/undo-venue-merge` (all `MANAGE_MERGES`) list spellings, merge, undo, list games with no card ground, fill and clear. Merging into a name that other spellings already point at carries those along; merging a name onward moves its followers too. Undo and clear mark rows. Every action writes an audit entry and schedules the kept caches.
- **Typed grounds and rebuilds.** No FK to `games`, the same as `game_exclusions`, so a resync or Full Rebuild that rewrites the game row keeps the typed ground. A fill only applies while the card is blank: if a source sends the ground back, the card wins. The fill route refuses a game that is not the club's (404) and skips one whose card already has a ground.
- **Proof.** `backend/verification/verify_statlab_venue.py` now 62 checks; the previous commit fails 33 of 72 without crashing (the new merge and fill checks). `frontend/verification/verify_admin_venues_browser.mjs` 22 checks, asserting each request body, 390px on both tabs; the previous build fails 19 (the three passes are layout and page-error checks). Harnesses that build their own schema (`verify_rate_coverage`, `verify_records_timing`, `verify_records_partnership_grade_names` and five suites with their own build) now create the two tables; StatLab, IQ and profile suites match their pass counts on the previous commit. `verify_rate_coverage_everywhere` and `verify_manual_games_import` fail the same two checks on both commits (pre-existing).
- **Not covered.** Opposition names are not merged by this (the follow-up asked for one opposition tidy-up screen). A typed ground on a game shared with another synced club belongs to the typing club only.

## Opposition merges, and the missing-ground screen reworked (v9.170.8)

- **Reported.** A player profile's table against each opponent listed "Curtin Victoria Park" and "Curtin Victoria Park CC 5th XI (OD3 Red)" (also "SMCC" and "SMCC One Day 3s") as separate clubs, and the club asked for one tidy-up place to merge opposition as well as venues. On the venue screen it asked for an Add button per game instead of ticking, home and away split, filters for grade, home, away and years so a run of games can be selected and set at once, a link to each game, and tabs in the order Games with no ground, Games with a ground, Spellings. The club had 1,943 games with no ground and the list stopped at 1,000.
- **What changed.** Migration 410 (`services/opposition_merge_ddl.py`, mirrored in the lifespan) adds `opposition_merges` (org, `row_key`, `alias_key`, `alias_name`, `canonical_key`, `canonical_name`, `undone_at`; partial unique on the live alias). `services/opposition_names` holds the read expressions; BetterIQ's `_OPP_KEY`/`_OPP_NAME` and the literal `COALESCE(opp_org_id, opp_club_name)` reads in `iq_opponent`, `iq_selection`, `iq_vs_us`, `iq_trends`, `iq_prewarm` and `iq_phases` go through them, and `get_player_by_opposition` joins the merge after excluding the club's own and absorbed orgs. Admin routes: `GET /admin/opposition`, `POST /admin/merge-opposition`, `GET /admin/opposition-merges`, `POST /admin/undo-opposition-merge`. Per-game labels (club records, social head to head, review screens) still print the card's name. The venue list's limit cap is 10,000 and the screen filters in the browser.
- **Traps found.** Two routes rendering the same lazy component keep its state across navigation; the elements are keyed. The project's own `.table-cell` class collides with Tailwind's `sm:table-cell` (it adds `text-sm` and padding), so a responsive table column uses `sm:[display:table-cell]`. Harnesses that build their own schema must create `venue_aliases`, `game_venue_fills` and `opposition_merges`; `verify_iq_cheatsheet_xi` was failing on v9.170.6 for want of the venue tables and passes again.
- **Proof.** `verify_opposition_merge.py` 27 checks; the previous commit fails 34 of 38 without crashing. `verify_admin_opposition_browser.mjs` 20 (the previous build fails 17) and `verify_admin_venues_browser.mjs` 36 (the previous build fails 25; its 11 passes are the unchanged Spellings checks), asserting each request body and 390px. BetterIQ (`upcoming_fixtures`, `dossier_scope`, `opponent_lineup`, `player_vs_us`, `cheatsheet_xi`, `neutral_pronouns`, `iq_statlab`), profile and StatLab suites match or beat the previous commit; `verify_rate_coverage_everywhere`, `verify_manual_games_import` and `verify_stat_exclusions` fail the same checks on both.
- **Not covered.** StatLab's opposition filter and VS column use team names (with the grade suffix) and are not merged; its filter takes part of a name, so "Curtin" already catches both.

## v9.170.7: Captains for games whose scorecard names none

Older cards carry no captain flag, so captain records, the StatLab captain filter, a player's captain record and BetterIQ's captaincy table left those games out. Admin > Clean Your Data > Captains lists the club's games with no captain for its side (a shared fixture where only the other club's captain is flagged counts as missing for us), filtered by season, grade, home team and away team, each with a link to the game. Add picks from the club's players on that card; the BetterSelect team sheet's captain for the fixture is offered first.

Storage: migration 409 adds `game_captain_fills` (org, game, player, set_at, set_by, cleared_at). No FK to games, so a resync or Full Rebuild keeps it. The table DDL sits at the top of `manual_game_roles_ddl.VIEW_STATEMENTS` so migration 382 on a fresh database and the lifespan both create it before `v_game_roles` names it; `CAPTAIN_FILL_DOWNGRADE` puts the view back as 382 left it. A hand-entered game's pick is written to `manual_game_roles`, the same as its editor, keeping the keeper. `merge_carry.CARRIED` carries the new table. A game with none of the club's players on its card is counted (`no_players`) and left off the list.

`iq_team._captaincy` read `game_appearances` directly, so it also missed hand-entered games' captains; it now reads `v_game_roles`. Its `our_games` still scopes by the season owner, like the other 19 reads in that file (pre-existing, flagged by the ownership audit baseline, not changed here).

Proof: `verify_captain_fills.py` 31 passed; against the previous commit 4 passed and 41 failed (the routes and table missing, BetterIQ counting 3 games instead of 4). `verify_admin_captains_browser.mjs` 17 passed. `verify_captain_stats_manual` 18, `verify_captain_availability` 44, `verify_board_games_match_profile` 66, `verify_statlab_venue` 62, `verify_merge_carry` 31 all pass. Route access audit passes; the ownership audit output is identical to main.

### StatLab's opposition filter follows opposition merges (v9.170.10.1)

- **Asked.** Make StatLab's opposition filter use the merges from Admin > Opposition (v9.170.8 left it on card team names).
- **Change.** `MATCH_CONTEXT_FILTERS["opposition"]` keeps its team-name LIKE and ORs `opposition_names.merge_group_match_sql(':ctx_opposition')`: true when the game's opponent (by `profile_key_sql`, the key the admin list and merges use) has a live merge row whose group (same `canonical_key`) has a `canonical_name` or any `alias_name` matching the typed text. So the kept name, or any name merged in, finds every game of the group. An opponent with no merge reads as before. Ask BetterIQ's `opposition` argument runs through the same filter. The VS column is unchanged (card team name).
- **Not covered.** Typing a card team name that is neither the kept name nor a merged admin name (say "Curtin VP 5th XI") still finds only the games whose card says so.
- **Proof.** `verify_opposition_merge.py` 35 (8 new StatLab `match_list` checks: before, after merge, after a two-step merge, the shown name, after undo). The previous `statlab.py` fails exactly the 4 merge-dependent ones. `verify_statlab_cache` and `verify_statlab_venue` pass; `verify_manual_games_import` fails the same one check as on main.


## A typed captain or ground wins over a wrong scorecard (v9.170.13, Dec 2026)

- **Report.** Pasting a 2019 8th Grade game's link on the Captains page showed "The scorecard names Blakey, Len as captain ... The scorecard always wins." The card was wrong and the club wanted to fix it.
- **Rule now.** What a club types for a game wins over the card for that club, for captains and grounds. The card is never written; Clear restores it. This reverses v9.170.6/v9.170.7's "fills a blank only, the card wins".
- **Captains.** Migration 411 (DDL in `manual_game_roles_ddl.VIEW_STATEMENTS`, mirrored by the lifespan) adds a partial index `ix_game_captain_fills_game_live` and rebuilds `v_game_roles`: the `game_appearances` arm's `is_captain` is false when a live fill exists for that game from the player's own club; the fill arm is unconditional; the whole view groups to one row per game and player with `BOOL_OR` and keeps only rows with a flag. Grouping matters: StatLab LEFT JOINs the view per player per game, and a keeper typed as captain would otherwise be two rows (that could already happen under 409's view). The downgrade restores 409's view (`TYPED_WINS_DOWNGRADE`). `set_game_captain` no longer returns 409; it logs the replaced `card_captain` in the audit entry. A manual game's pick goes through `_set_roles` as before (replacing its captain, keeping the keeper). Three readers that read `game_appearances.is_captain` directly moved to the view: `premierships` (the honour's Captain detail), `votes.eligible_players` (captain-only voting) and `captain_availability`.
- **Grounds.** `venue_names.raw_venue_sql` reads `game_venue_fills` first, then the card. `fill_venues` takes `override` (default false): the list's bulk fill still skips games whose card names a ground; the link finder sends `override: true`.
- **Screens.** A found game whose card names a captain or ground shows it with an "On the scorecard" badge and Change; once changed, a line says what it replaces and that Clear goes back to the scorecard. The list pages' copy no longer says the scorecard wins.
- **Proof.** `verify_typed_captain_wins.py` 18 of 18 on a real Postgres through the route bodies, the view, `iq_team._captaincy`, `votes.eligible_players` and `venue_sql`; the previous commit fails 13 and finishes. `verify_captain_fills` 31 and `verify_statlab_venue` 62 had a "card wins" check each, rewritten to the new rule. `verify_premierships_auto` now builds `v_game_roles` in its harness: 85 pass, and the same 4 fail on the previous commit (its harness lacks `game_exclusions`). `verify_captain_availability` 44, `verify_captain_stats_manual` 18, `verify_manual_game_roles` 57, `verify_match_link_lookup` 23, `verify_vote_landing_own_games` 16. Browser: `verify_match_link_finder_browser.mjs` 28 (Change on a scorecard captain and ground, the wire bodies with `override`), venues 36, captains 17.

## Two stale checks corrected (16 Dec 2026, after v9.174.13)

Two checks failed identically on main and were first reported as app bugs. Neither is.

- `verify_fees_aggregate_players`: "named but with no line in a game called off after play: not charged" predates v9.134.5, which counts a game CA marks ABANDONED after play started for every named player (CA's own totals do: Shaylyn Wijesinghe, 97 against 98), and fees follow `appearance_counts_as_match`. The check now expects the charge.
- `verify_game_exclusions` "the batting board agrees": the board serves kept rows (`leaderboard_cache`). The mark route rebuilds them through `public_cache.rebuild_after`, which a direct call to the route body skips, so the check read rows kept before the mark (4). Read straight from `get_batting_leaderboard_extended` and the grid, the figure was already 3. `board()` in the suite now rebuilds the kept rows first, as the dependency's job does. A suite that reads a kept board after a direct route-body call must do the same.

## v9.174.17.1: a partnership listed twice on Records (name spelt two ways)

Reported: the club's record stand (254 for the 1st wicket, One Day Grade 2, 2016/17) showed as rows 1 and 2 of the Top 25, as "Matt Campbell & Mark Hullett" and "Matthew Campbell & Mark Hullett". One row came from the scorecard and the other from the club's typed or CSV-imported `manual_partnership_records` row, which keeps the name as typed. `dedup_partnerships` keyed on the exact name pair, so the two survived on the top 25 and each wicket's top 10. The best-per-grade table keeps one row per wicket, which is why the stand doubled on some boards and not others.

The de-dup now matches a pair by player ids, exact names, or surname plus first initial, under the same runs, wicket, grade and season, and a typed record linked to a match against that match's row. Game rows still come first, so the scorecard row (with its `game_id`) is the one kept. A typed record the import could not match to players ("Campbell, M") is caught by the loose key.

Not changed: the CSV import's own duplicate check (`club_admin.py`, partnership records import) still compares typed names to typed names and needs a grade name match to see a synced stand, so the typed row stays stored. It is the club's hand-typed data and is left alone; it is now hidden only where it repeats a scorecard stand.

Check: `backend/verification/verify_records_partnership_name_variant_dedup.py` (9 pass; control on the previous commit fails the three duplicate checks with the reported two rows).

## StatLab: a filter with no number says so, Bottom N, partnerships of 0 (v9.174.18)

Reported with a screenshot: Partnerships with "Runs exactly 0" still listed 254, 244 and so on, and the badge read "No filters". The backend always handled 0 (the control run's "runs equal 0 returns only zeros" passed on the old code). The value box's placeholder was "0", so an empty box looked typed, and `treeLeafCount` correctly left the empty leaf out of the request.

- `FilterLeaf` placeholder is now "number" with `aria-label="Filter value"`; a leaf with a metric and no value gets an amber border, and `FilterBar` shows `empty-filter-note` ("One filter has no number yet, so it is left out of the results...").
- `dirLabel`/`limitLabel`: direction buttons read "Highest first"/"Lowest first" ("Newest"/"Oldest" for a date sort), the Limit select reads "Top N", "Bottom N" when ascending, "First N" for a date sort. The preset description reads "Sorted by X, highest first."
- `partnership_list` gains `sort_extra: ("played_at",)`; `query_partnership_list` orders `{sort} NULLS LAST, runs DESC, played_at DESC, partnership_row_id`. New quick start "Partnerships of 0" (date, newest first, 500 rows, runs eq 0). Presets can now carry `limit`. `frontend/verification/fixtures/statlab_schema.json` regenerated (only that sort changed).

Checks: `frontend/verification/verify_statlab_zero_partnerships_browser.mjs` 19/0 (control build 7/12, failing on the placeholder 0, the wording and the missing quick start), `backend/verification/verify_dismissal_overrides_statlab.py` section 2.

## StatLab Families reports said "System refreshing" (v9.174.18.1)

Reported (Applecross, screenshot): Most matches by family (career) in StatLab showed "System refreshing. Please wait a moment…". That text is nginx's `@backend_down` answer when the backend has not replied to `/api/` inside 60 seconds (`frontend/nginx.conf`), so the query was timing out, not failing.

`query_family_career` and `query_family_season` join `v_effective_player_season_stats` to `players` by `player_id`, and since 30d47af (8 December 2026) `_family_covered_ctes` joins `v_effective_batting_innings` and `v_effective_bowling_spells` the same way. None of those joins is pushed into the views, so each request read every club's season rows and innings on the platform (rule 11). On the 36,000-game harness with the views as the lifespan leaves them, the old code took 3.3s for each career report and 76 to 82s for each season report; production holds more.

Fix: `_family_member_ids` reads the club's family members once, and every view read in the two targets adds `player_id = ANY(CAST(:fam_pids AS uuid[]))` (in the pss join condition for career, so a family whose rows are all out of scope still lists at zero). The list is not scoped by `players.organisation_id`; each query keeps its own scoping. `family_grade` reads through `_player_agg_innings_cte` and was already about 2s; unchanged.

Check: `backend/verification/verify_statlab_family_speed.py` (reuses `verify_statlab_speed.py`'s platform build, applies `superseded_ddl` and the lifespan's two `family_members` indexes, seeds one family per three players in every club). Fixed: 13 pass, career 0.75s, season 1.5s, grade 1.9s. Control on the previous commit with `CONTROL=1`: career 3.3s, season about 80s; without it the season reports fail the 5s bound. The two row dumps are byte-identical. Harness traps: the base build makes the views from migration text, which lacks the fielding view's `sub_only` (family_grade fails on it), and `create_all` makes neither `ix_family_members_player` nor `ix_family_members_family`, without which the covered CTEs probe the unique index and career reads 3s on fixed code too.

## StatLab: Partnerships by family members (v9.175.5)

Asked for (Applecross): partnerships by family members in the Families list. New derived report `family_partnerships`, "Partnerships by family members", last in the Families group of `StatLab.jsx`, in `PAIR_DERIVED` (rows read "A & B", the count says PAIRS) and `DERIVED_GUIDE` (match filters only, no player picker). One row per stand where both batters are in one of the club's families (`families`/`family_members`, by organisation), both batters the club's players, club innings only, biggest first. A pair listed together in two families reads under `MIN(name)`. Columns: pair, FAMILY, RUNS, WKT, VS, GRADE, DATE.

Plan trap: the first version bound `_family_member_ids` into `v_effective_partnerships` (`batter1_id = ANY(...) AND batter2_id = ANY(...)`). Correct, but the planner estimated two stands for 40,000, materialised them and looped the 36,000-game universe over them: 95s on the suite, 161s under EXPLAIN ANALYZE. The shipped query reads the way `query_partnership_list` does (game universe, stands by `game_id`, then a hash join to a materialised `fam_pairs` CTE of every ordered pair of two members of one family): 0.48s.

Checks: `backend/verification/verify_statlab_family_partnerships.py` (14 pass on the 36,000-game database with 720,000 seeded stands; the expected list is worked out from the base tables; a cross-family stand is shown left out while `partnership_list` has it; a season filter narrows it). Control on the previous commit: the route answers 400 "Unknown derived query". `frontend/verification/verify_statlab_family_partnerships_browser.mjs` 10 pass on the production build (listed after the seven presets, the request on the wire, the pair and FAMILY columns, 390px). `fixtures/statlab_schema.json` regenerated from `statlab.schema()`; the only difference is the new report.

### v9.177.0.1: StatLab Dismissal filter "Not out" (Dec 2026)

- **Report.** Payneham, Lily Thompson: 38 not outs in StatLab, 4 with Dismissal set to Not out (Neil guessed retired not out).
- **Cause.** The Not Outs column counts `bi.not_out` (services/dismissal.py: not out, retired not out, retired hurt). `_dismissal_match_sql` fell through to an exact text match, `LOWER(dismissal_type) = 'not out'`, which keeps only CA's plain not outs. A club scorecard stores a not out with a blank dismissal, and a retirement carries its own text, so both fell out.
- **Fix.** `statlab._dismissal_match_sql`: the label 'not out' is `bi.not_out IS TRUE AND bi.did_not_bat IS NOT TRUE`, the same rows the column counts. One definition serves the single `dismissal` and the multi `dismissals` filters. Other labels are unchanged.
- **Proof.** `verify_statlab_not_out_filter.py` 7 of 7 on a real Postgres; the control on the previous code keeps 1 of 4 not outs and fails 5. The neighbouring StatLab suites pass (`verify_retired_not_out` 71, `verify_statlab_competition_filter` 182, `verify_statlab_per_player` 30, `verify_statlab_player_filter` 17, `verify_iq_statlab` 41). The StatLab answer cache is not versioned for this: its TTL is 300 seconds and the payload shape is the same.

### v9.177.0.2: the Premiers tick on a card paired to a counted Cricket Australia game (Dec 2026)

- **Report.** Payneham, U14 Knights v Glenunga, 22 Mar 2026: ticking Premiers on the scorebook card said "Ticked, but no flag could be written: the card shows the other side won". The side did win.
- **Cause.** The card (`manual_games`) is linked to a synced game whose round is "Grand Final", so `_synced_grand_final_wins` already wrote the premiership for 13 players under the synced game's id. `_manual_grand_final_wins` skips a card whose `superseded_by_game_id` is in `counted_synced` (one match, one premiership), so the tick wrote a tag and no honours under the card id. `tag_state` found no honours under the card id and fell through to its default reason. The other tick Neil tried (4th XI, 30 Mar 2025) worked because that CA round is "Finals Round 2", so nothing was auto-recorded and the tick on the card was the only source.
- **Fix.** `premierships.tag_state` looks one step along `manual_games.superseded_by_game_id` and counts the honours linked to that game. It returns that count in `players` with `via_cricket_australia: true`, and no reason. `PremiersTick.jsx` adds one sentence. Nothing is written differently: the honours stay under the synced game.
- **Proof.** `verify_manual_grand_final.py` S10 (56 of 56): the tick on the S9 paired card reports 2 players via the synced game, the card carries no second honours, and a card with no twin writes its own flag and is not marked as via CA. Control with the old `premierships.py`: the same suite fails 3 and shows "the card shows the other side won".

### v9.177.2: public pages stay ready between syncs (Dec 2026)

- **Report.** Home, Leaderboard, Records, shared StatLab reports and player pages slow for many trial clubs. Timed live on Tuesday 22 December 2026: Sorrento Leaderboard 31s, Records 24s, a player's stats 10s; South West Rocks Leaderboard 34s. `/games` and `/summary` took 5.5 to 7.4s for each of the five clubs timed.
- **Cause 1.** A stored answer was refused after 24 hours, while the rebuild follows the Sunday and Monday syncs and skips a club that did not play. From Tuesday, a restart or an eviction from memory meant a cold build in front of the visitor. Kept player pages were refused after 24 hours even in memory.
- **Cause 2.** `/games` and `/summary` were never kept, and found a club's games with an OR over every game on the platform plus an EXISTS on `game_appearances`. `games.grade_id` and `grades.season_id` had no index.
- **Fix.** The age limit is gone from all five stores. `public_cache_topup` builds clubs with nothing current each night. `club_grades.club_game_ids` finds a club's games by one indexed lookup per arm of the ownership rule (UNION) and is used by `/games`, `/summary`, the Results list, the Club records tab and BetterIQ team analysis. Migration 428 adds the two indexes.
- **Mid-week.** `fixture_spread` flags clubs with regular Monday to Thursday games on All Clubs. The matching Wednesday and Friday sync ships switched off. The panel's "Not built in the last day" filter is now a week.
- **Proof.** `verify_club_game_ids.py` 18 of 18 on 40,000 games and 800,000 appearances: the same games as the old predicate, `/games` 16ms and `/summary` 37ms against 443ms for the old predicate alone. The previous commit fails 12 of 18. `verify_public_cache_topup.py` passes. The five store suites now serve a copy from 90 days ago; the previous commit fails each on that check. `verify_public_cache_rebuild_browser.mjs` 179 of 179 at 1440px and 390px.
- **Not covered.** Signed-in users are never served kept player pages, so an admin still sees live speed there.

### v9.177.3: what a club does not count towards its senior tally (Dec 2026)

- **Asked for.** Oak Park St Francis de Sales: "Is it possible to separate T20 games, as we don't recognise [them] as contributing to the Senior game tally", and the same choice per grade or competition.
- **Stored.** Migration 429 (`services/senior_tally_ddl.py`): `organisations.senior_excluded_formats` (NULL = every match type counts), `grades.counts_senior` and `club_competitions.counts_senior` (only FALSE leaves out). A grade flag is read by name key through merges, so next season's row from the sync is left out too.
- **When it applies.** `services/senior_tally.py` decides, `resolve_scope(..., senior_tally=True)` applies it. A senior selection is any set of grade types with no junior in it and men's or women's in it. A set with juniors in it is a full career and counts everything, so a club whose default counts juniors sees the senior figure under Men's and in the milestone split, not in the profile headline. A picked match type switches the match type rule off; a picked grade or competition switches all of it off.
- **Opt in.** Profiles, leaderboards, Records, StatLab, club summary, Club Room and milestones pass it. Match lists and BetterIQ do not.
- **Kept games.** Only a game known to be the left-out match type goes. An unlabelled one stays unless its grade plays nothing else. `scope.held_clause()` ignores the rule, so a season whose only scorecards are T20s is still held and Cricket Australia's whole total for it does not come back. The by-grade grid deducts the skipped games from CA's claim.
- **Milestones.** The split carries `leaves_out` ("junior and T20"). Stored milestones stay on the full career and are not recomputed when the setting changes. For a club with a rule set, `milestone_scan.senior_recently_reached` finds thresholds the senior figure crossed in the window (dedupe key ends `:senior`), and a stored milestone the profile headline does not reach is not announced.
- **Shown.** `/players/{id}/stats` returns `left_out` lines (scorecards only, all seasons only). `grade_scope.not_senior` and `/grade-categories.not_senior` carry the rule for the notes. Kept pages are dropped when a setting changes (`public_cache.schedule(..., "senior_tally", reset=True)`); a club with nothing set keeps its cache keys.
- **Proof.** `verify_senior_tally.py` 52 of 52 on a real Postgres; the previous commit fails 29 without crashing, and its "nobody else moves" checks pass. `verify_senior_tally_browser.mjs` 32 of 32 on the production build at 1280px and 390px; the previous build fails 16.
- **Harnesses already broken before this.** `verify_milestone_lens`, `verify_stats_by_competition`, `verify_shared_fixture_stats`, `verify_statlab_competition_filter` and `verify_notifications` stop or fail on `fs.sub_only` missing from their view text, and `verify_club_room_grade_type` and `verify_premierships_auto` fail the same checks on the previous commit.
