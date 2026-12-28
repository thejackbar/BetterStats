# Archive: imports-manual-entries-and-data-tidy

Verbatim history moved out of `CLAUDE.md` on 2026-09-30. NOT loaded into context automatically.
Scope: Scorebook and CSV imports, manual games and adjustments, seasons and grades tidy-up, duplicate detection, the scorecard reader.
Read the distilled rules first: `docs/dev-notes/guides/imports-manual-entries-and-data-tidy.md`. Open this file only when you need the full reasoning, measurements or history behind a rule, and search it (grep) rather than reading it whole.
Sections are in their original relative order. The `BEGIN`/`END` comments carry the line range in the untouched copy `CLAUDE.original-2026-09-30.md`.

<!-- BEGIN original CLAUDE.md L32-75 -->
## A game that does not add up is warned about, never refused (v9.99.2, Sep 2026)

Reported off Hamilton Veterans' 23 Oct 2011 game: Portland and Mt Gambier both
read 142/7 in 40 overs. Asked whether the opposition total had been forgotten
and copied across; it had not.

- **THE OPPOSITION TOTAL WAS ENTERED AND RIGHT. OUR INNINGS CARRIED A COPY.**
  `_merge_manual_innings` lets a recorded `total_runs` replace the batters' sum
  on any innings, and the form draws the total boxes only when "Who batted" is
  Opposition. Type a total while an innings is Opposition, flip it to Our
  innings, and the boxes vanish while the values stay and are saved. Both rows
  then held 142/7/40 and the card totalled 125/8 nowhere.
- **THE FIX IS AT THE SOURCE, NOT IN THE MERGE.** A scorebook CSV import
  legitimately records OUR total (`innings_total`), so the merge still honours
  one. The hand-entry path stops storing it instead: `_replace_game_children`
  nulls total/wickets/overs on any innings whose side is "us", the form clears
  them when the side is flipped (`setInningsSide`) and never sends them
  (`buildPayload`).
- **WARNINGS ONLY.** A club entering a scorebook often lacks a figure, so
  nothing here can refuse a save. `services/manual_game_check.check_game` is
  the one definition, read by `POST /manual-entries/games/check` (writes
  nothing) which the form calls, debounced, and shows in an amber box and again
  in the save confirm. A failed check draws nothing and does not stop a save.
  It reports: an opposition innings with no total (skipped for a photo upload,
  which carries their whole card), our bowlers' runs plus byes, leg byes and
  penalties not reaching their total (or exceeding it when extras are not
  itemised), overs not matching, an innings set to the wrong side for the rows
  under it, and a result line that disagrees with the totals (one innings each
  only).
- **`scripts/fix_stray_innings_totals <org|all> [--apply]`** repairs stored
  games, on a narrow signature: our innings carries the SAME runs, wickets and
  overs as the opposition's, our batters are listed, and batters plus extras do
  not already equal it. A legitimate total and a tie are left alone. It only
  NULLs the three columns and writes an audit entry with before and after, so
  the Audit tab can undo it.
- **Verified** (`verify_manual_game_check.py`, 36 through the shipped writer,
  scorecard, route and script against a real Postgres; control with the writer
  change neutered fails 3, reporting Portland at 142/7) and in Chromium
  (`verify_manual_game_check_browser.mjs`, 24; control fails 11). Neighbours:
  manual innings 20, winner 25, side names 24, CSV innings 31.
- **Noticed, not fixed**: `settle_manual_game` reads the same totals, so a stray
  copy could have flipped a winner. It reads correctly once the copy is gone.


<!-- END original CLAUDE.md L32-75 -->
<!-- BEGIN original CLAUDE.md L190-238 -->
## An importer pre-selects "Steve" for the club's "Steven" (v9.97.2, Sep 2026)

Reported off Shoalwater Bay's re-import: the archive writes "Salter, Steve",
"Staines, Ken", "Cribbs, Rod"; the synced roster holds Steven, Kenneth,
Rodney. The matcher offered each as a close match (or, for Chris against
Christopher at 0.80, as no match at all), and "Create all as new players" swept
them into second records, each holding half a career, which the milestone
reconcile then read as milestones to delete.

- **A SEPARATE STEP, NOT A CHANGE TO `match_players`.** Twelve callers use it
  (CricketStatz, awards, the scorecard reader, AFL); only the two stats
  importers opt in, through `import_ingest.short_form_suggestions` and
  `apply_short_form_suggestions`. Every other caller's output is byte-for-byte
  what it was.
- **`import_ingest.is_short_form` IS THE ONE RULE**, and Merge Duplicates'
  `admin._first_name_link` now calls it, so the importer and the name-variant
  merge pairs cannot disagree about what a short form is: same surname, one
  first name a prefix of the other, at least 3 letters, middles compatible.
  A nickname that is not a prefix (Bob/Robert) is never claimed.
- **PRE-SELECTED, NEVER SILENT** (status `suggested`, with a note naming both
  careers). Refused outright where two club players fit, or where another name
  on the SAME SHEET reaches that player (a sheet naming both "Steve" and
  "Steven" is telling us they are two people).
- **CAREERS MORE THAN `MAX_CAREER_GAP_YEARS` (5) APART ARE OFFERED, NOT
  CHOSEN** (`import_reconcile.career_years`, every source on the effective
  view, ids bound as an array). A 1990s Greg and a 2023 Gregory is the shape
  of a son under his father's name. An undated career does not block.
  **Overlap does not block either**, deliberately: an archive and CA cover the
  same seasons for the same person all the time, so an overlap cannot tell a
  father and son apart. That residual risk is why it is pre-selected on
  screen rather than written.
- **Run BEFORE the overrides**, so a person's own answer always wins, and
  "Create all" only ever reached rows with no player_id, so a suggested row is
  untouched by it with no frontend logic of its own.
- **Measured on real rosters before building**: Shoalwater's 350 archive names
  find exactly the 10 real pairs (Fletcher Greg/Gregory, 23 years apart, is
  offered not chosen); Applecross's 1,633 players hold only 2 same-surname
  pairs the rule could even reach.
- **Verified against a real Postgres** (`verify_short_form_match.py`, 39
  checks through both importers' shipped route bodies, incl. the reported
  Create-all-then-import ending on the club's own record with no second
  Salter) **with a control run**: 12 fail with the pre-selection off, the
  import minting "Salter, Steve". **Driven in Chromium**
  (`verify_short_form_match_browser.mjs`, 11; control: 3 fail). Neighbours:
  manual games import 194, CricketStatz 305, team labels 17.
- **Shoalwater still holds seven such pairs from the re-import** (Boddy,
  Fletcher, Hankey, Johnson, Marwood, Spinks, Trigg). They need Merge
  Duplicates; Fletcher Greg / Gregory is the one to check before merging.

<!-- END original CLAUDE.md L190-238 -->
<!-- BEGIN original CLAUDE.md L239-398 -->
## A scorebook import carries the opposition, the score and the stands (migration 311, v9.97.0, Sep 2026)

Reported off Shoalwater Bay's CSFW archive: an imported fixture showed no
opposition team, no opposition score and no partnerships, so none of those
matches could appear in Highest Partnerships. Built rather than asking the club
for more data; the fix is a re-import of the converted archive.

- **THE ARCHIVE HAD IT ALL ALONG; THE CSV SHAPE COULD NOT CARRY IT.** CSFW's
  `.AV` stores both innings blocks (total, wickets, overs, extras) and the fall
  of wickets as (score, batting position out). The match CSV had columns for our
  batting and bowling rows and nothing else, so the converter had nowhere to put
  the rest. `GAME_CSV_COLUMNS` gained `opp_innings_number`,
  `batting_order_known`, `innings_*` / `opp_*` figures and `fow_wicket` /
  `fow_score`, written to the existing `manual_innings` (310),
  `manual_fall_of_wickets` and `manual_partnerships` tables, which already flow
  through the `v_effective_*` views to the match page and the record boards.
- **READ BEFORE THE BLANK-PLAYER SKIP.** A match where nobody on our side is
  named still carries the opposition's innings, so the innings meta is taken off
  every row, and "nobody named" rows still carry it.
- **OUR BOWLERS ARE FILED UNDER THE OPPOSITION'S INNINGS NUMBER.** They were
  filed under our own innings, which is why they read as bowling at our batters.
  A sheet giving opposition figures with no `opp_innings_number` is refused, as
  is one innings given as both sides'.
- **`innings_no` IS NOT BATTING ORDER, and the data proved it.** In 51 clear
  chases the chasing winner carried innings_no 1 in 48. So the converter numbers
  by leg (ours 2n-1, theirs 2n) and sends `batting_order_known=false`;
  `manual_games.innings_order_known` (311) records it and the match page draws
  "INNINGS" unnumbered, no winning margin, no HOME/AWAY for blank home/away
  teams, and a note saying why. NULL (every existing game) reads as known, so no
  other match changes.
- **PARTNERSHIPS ARE DERIVED AND REFUSED WHEN THEY DO NOT RECONCILE.**
  `services/scorebook_innings.derive_partnerships` walks the batting order
  against the fall of wickets and returns None on a gap, a batter out who is not
  at the crease, a score going backwards or a wicket count disagreeing. A stand
  credited to the wrong pair sits on a record board under two names that never
  batted together, which is worse than none. 889 of 917 innings derive, 8,011
  stands; the other 28 keep their fall of wickets.
- **Undo restores them.** `_EXTRA_GAME_CHILDREN` puts the three child tables in
  the edit/delete snapshot, so an undone or restored game keeps them.
- **THE MATCH PAGE NAMING THE OPPOSITION WAS NOT ENOUGH (v9.97.1).** The
  Games page, the Team pages and the innings tables on a player's profile read
  `home_team`/`away_team` straight off `v_effective_games`, and a scorebook
  import leaves both blank, so every imported match still listed as "— vs —"
  there. `services/game_sides.sides_sql` is the one rule: a blank pair on a
  manual game with an opposition is named from the club and its opposition,
  with `home_away_known=false` on the row. Used by `get_org_results` and the
  two innings-history queries in `aggregations`; `_fetch_manual_games_as_list`
  applies it in Python. Found by auditing every reader of the two columns, not
  by the report, which was about the match page. Suite is 47; a control with
  the readers reverted fails 4, reporting `home_team: None`.
- **Verified against a real Postgres** (`verify_scorebook_innings.py`, 43
  checks through the shipped import route, `get_scorecard` and `get_records`:
  the rule on its own, the reported match, a non-reconciling innings refused, an
  older sheet importing unchanged, self-contradicting sheets refused, and the
  snapshot round trip) **with a control run**: 28 fail against the previous
  commit, the card reading "None v None" with no opposition innings. **Driven in
  Chromium** (`verify_scorebook_import_browser.mjs`, 19, against the payload the
  backend suite wrote) **with a control run**: 4 fail, reporting numbered
  innings, HOME/AWAY and "won by 65 runs". Neighbours re-run: manual games
  import 194, manual innings 20, manual scorecard 25, scorecard innings total
  15, the converter's own 30.
- **Recovery for Shoalwater**: undo the earlier CSFW import batch, re-import the
  regenerated `manual_games_scorecards.csv`, then re-run `repair_overwrite_pairs`
  and `reconcile_milestones` for the club.

### The template a club downloads, a single sundries figure, edit undo (v9.98.2)

Asked off Hamilton Veterans' support thread: should the CSV carry every
sundry a club has? It already did, itemised, through the columns above. A
second scheme was written for this before `origin/main` was re-checked and
found to have shipped these; it was thrown away rather than shipped beside
them. **Fetch `origin/main` before building on an import format.**

- **THE TEMPLATE'S EXAMPLE WAS POSITIONAL AND HAD DRIFTED.** 32 values against
  53 columns, one column out from `batting_caught_behind` onwards, and not one
  innings or `opp_*` column filled. Imported as-is, it filed the example's
  bowlers in innings 1 against their own batters, which is the reported bug.
  It is built from dicts keyed on the column name now, uses the downloading
  club's name, and models `opp_innings_number` for bowling.
- **`innings_extras` / `opp_extras` → `manual_innings.extras_total`**, the CSV
  twin of the hand-entry form's "Or total". Itemised figures still win, per
  `_merge_manual_innings`.
- **UNDOING AN EDIT NOW RESTORES THE INNINGS FIGURES**; delete and overwrite
  already did. `_restore_extra_children` is the one restore loop. **It only
  replaces a child table the snapshot holds**: an edit logged before these
  were snapshotted has no keys, and reading that as "there were none" would
  delete a scorebook import's fall of wickets the edit never touched.
- **Verified** (`verify_csv_innings_import.py`, 31: the template imported end
  to end and its scorecard to the run, the single figure both sides, itemised
  winning, and all three undos) **with three controls**: the previous commit
  fails 26; the edit snapshot alone removed fails 1; the key guard alone
  removed fails 1. Neighbours: manual games import 194, scorebook innings 47,
  manual innings 20, manual scorecard 25, template route 4.

### Our innings is named for the team the match says, not the club (v9.98.6)

Reported by Hamilton Veterans, who play as "Portland Over 60s": on entered
games the header drew each side's score under the other side's name, and the
cards called our side "Hamilton Veterans Cricket Club".

- **THE STORED DATA WAS RIGHT; ONLY THE PAGE WAS WRONG.** Every innings, total
  and batting side read correctly off the live payload. `get_scorecard` labelled
  our innings with `org.name`, a name the match's home/away does not use, so the
  header could not place it and fell back to "innings 1 is home".
- **"60s" WAS READ AS A CLUB WORD.** `distinctiveTeamWords` kept "60s", so
  "Mt Gambier Over 60s" scored as a partial match for "Portland Over 60s" and the
  header swapped the scores even when Portland batted first. `AGE_TOKEN`
  (`/^[uo]?\d+s?$/`) is generic now.
- **`games._manual_side_names` is the one rule**: ours is whichever of home/away
  is not the opposition (punctuation-insensitive), else the side sharing a
  non-generic word with the club's name, else a single named side that is not
  the opposition, else the club's name as before.
- **The header judges both sides against both teams** (`sidesSwapped`); a tie no
  longer means "innings 1 is home". `splitSides` files by exact normalised name
  first, and with only one side seen it needs every distinctive word shared, or
  both innings of a match between two "Over 60s" sides land on one side (the
  control run shows exactly that).
- **The team cards stay in batting order** under a home/away header, per the
  v8.79.2 instruction. The club's feedback also asked for the cards to sit under
  their header columns; that reverses a deliberate call and was raised, not built.
- **`bowling_order` on the match CSV.** Spells are held and written in that
  order, and every read of manual spells orders by `id` (the scorecard, the edit
  form, the edit and delete snapshots), so a later edit or undo keeps it. No
  migration: insertion order is the order.
- **Games page "All seasons" defaulted again on every null season** and snapped
  back to the newest. Defaults once now (`seasonDefaulted` ref).
- **Verified** (`backend/verification/verify_manual_side_names.py`, 24 through
  the shipped routes against a real Postgres; control: 12 fail) and in Chromium
  (`frontend/verification/verify_manual_scorecard_sides_browser.mjs`, 56, over
  the club's six real payloads with the club name and with the team name, plus
  the live Games page; control: 17 fail, reporting the reported 20 Mar and 5 Feb
  swaps and 2026/27 coming back). Neighbours: CSV innings 31, scorebook 47,
  manual innings 20, manual scorecard 25, games import 194, template 4, innings
  total 15, scorecard innings 28, scorebook browser 19.

### A recorded winner the result and the scores both contradict (v9.98.7)

Reported off Hamilton Veterans' 7 Feb 2012 CSV game: winning_team Portland,
result "Lost by 7 Runs", scores Portland 159 v Vic Country 166. The importer
copies `winning_team` verbatim and every screen reads it, so one wrong field
beat two right ones.

- **`services/manual_result.py` is the one rule**, applied by the CSV import,
  the hand-entry create/update and `python -m app.scripts.settle_manual_winners
  <org|all> [--apply]` (dry run by default). The winner changes only when the
  result line opens with Won/Lost (a line naming a team is not read), the
  recorded winner names the other side, it is one innings each, and the scores
  agree with the result line. A tie, a missing total or a rain-rule result
  where the lower score won is left as entered.
- **Cheap on a big import**: scores are worked out (via the shipped
  `get_scorecard`) only for a game whose winner and result line already
  disagree. The import lists each change in its warnings.
- **Card layout stays as it is**: header home/away, team cards in batting
  order. That is the standard (Wisden and Cricinfo list the fixture home v
  away, then the innings in the order they were batted).
- **Verified** (`verify_manual_winner.py`, 25) **with a control run**: 7 fail,
  the winner staying Portland. Neighbours: side names 24, CSV innings 31,
  scorebook 47, manual innings 20, manual scorecard 25, games import 194.
- **Run the script for Hamilton after deploying.**

<!-- END original CLAUDE.md L239-398 -->
<!-- BEGIN original CLAUDE.md L641-788 -->
## A RE-SOURCED SEASON COUNTS PER MATCH, NOT PER SEASON (migration 309, v9.90.3, Sep 2026)

Reported off Shoalwater Bay after their CSFW archive went in through the CSV
import's OVERWRITE mode: on most players "All" read LOWER than "Men's", which
no filter should be able to do. Diagnosed on the live database
(`ops/diagnostics/csv_import_unpaired.sql`) before a line was changed.

- **THE PAGE WAS NOT DOUBLE-COUNTING "ALL". IT WAS DROPPING MATCHES FROM IT.**
  An overwrite import marks each season it touches `import_authoritative`,
  which stepped the WHOLE season's Cricket Australia summary aside in
  `v_effective_player_season_stats`. So every synced match the file did not
  hold — 83 junior-grade games the archive never tracked, and 32 senior
  matches the matcher missed — vanished from "All", while "Men's" (an explicit
  scope, so read from the per-innings views) kept them. Two definitions of one
  season, and a filter that raises a total is the tell.
- **A SEASON TOTAL HAS NO PER-MATCH GRANULARITY, so the only way to replace
  SOME of a season is to count the whole season from scorecards.** The new
  `api_scorecard` branch rolls up every synced game in a re-sourced season that
  has no preferred imported twin, from `batting_innings` / `bowling_spells` /
  `fielding_stats` / `game_appearances` — the four sources `_scoped_games_played`
  already unions — org-scoped through `players`. The import's own rollup counts
  the matches the file held; the two are disjoint by construction. The "and,
  not or" rule the pairing already keeps, applied at the aggregate level.
- **EACH TABLE IS AGGREGATED ON ITS OWN BEFORE THE THREE ARE JOINED.** The
  manual rollup beside it LEFT JOINs batting, bowling and fielding rows side by
  side on one `(player, game)` key, which multiplies a player who batted twice
  and bowled twice in one match into four rows and doubles every sum. Noticed,
  NOT fixed there — it is migration 037's shape and its own change.
- **A FIXTURE THE OTHER CLUB SYNCED FIRST IS KEYED ONTO OUR OWN SEASON** for
  the same real season, CA season guid first and year second, through a
  `LATERAL ... LIMIT 1` so a year with two season rows cannot count it twice.
  It is filed on THEIR grade id, which the by-grade grid already resolves by
  name.
- **THE MATCHER HAD THREE REAL GAPS, and the diagnostic named them with
  counts**: `_existing_game_index` read `v_effective_games.organisation_id`,
  so a fixture the OTHER club synced first was never a candidate (19); an
  opponent the two sources spell with no shared word never matched (11:
  "Rockingham Hornets Cricket Club" against "Hillman"); and a two-day match
  each source dates differently never matched (2). The index is now the club's
  season OR either side of the fixture, and a sheet match the date rule leaves
  unmatched gets a SECOND LOOK through `match_pairing.assign` — the CricketStatz
  matcher's own rules, never a second copy — on a `(player_id, runs)`
  signature built from the sheet's resolved players. `match_pairing.load_synced`
  is the one query all three readers of the synced side now share.
- **RE-IMPORTING THE SAME FILE USED TO UNPAIR EVERYTHING.** An overwrite of a
  manual duplicate deleted the old row and wrote a fresh one with no pairing,
  so the synced copy came straight back beside the sheet's version. The
  replacement inherits the old row's pair now, exactly as it was.
- **`python -m app.scripts.repair_overwrite_pairs <org|all> [--apply]`** is the
  same second look run after the fact, over what an earlier import left
  unpaired. Only matches an IMPORT created are candidates — read off the
  import's own audit rows — never a game somebody typed in, and only in a
  re-sourced season. Dry run by default. **Run it on the box after this
  deploys**, for the 32 already counted twice.
- **AFTER THE FACT, A PAIR NEEDS A SHARED SCORE (v9.90.4).** The live dry run
  proposed pairing an imported Pinjarra match to a synced "Pinjarra Junior
  Cricket Club" fixture eight days later with 0 shared scores, through the
  matcher's same-club-no-card rule. Every imported match here carries the
  sheet's own card, so a zero-score pair can only be a cardless synced game,
  which in a re-sourced season is usually one of the junior fixtures the
  archive never tracked. The script now holds those back and prints them under
  "held back, check by hand". The live matcher is unchanged.
- **A MATERIALISED CTE IS A WALL THE PLAYER'S ID CANNOT PASS (v9.90.4).**
  Reported as "the player page takes much longer to load now": once a club
  leaves juniors out by default, every profile read is scoped and reads
  `v_effective_player_season_stats` several times over. Both rollup branches
  (`manual_game`, `api_scorecard`) were `WITH` chains whose CTEs are
  referenced more than once, so Postgres MATERIALISED them and the outer
  `WHERE player_id = X` never reached inside: every single-player read rolled
  up every re-sourced season on the platform, then threw it away. `EXPLAIN`
  showed `CTE auth_games` / `CTE ours` / `CTE counts_here` with unfiltered
  scans of `batting_innings` and friends. Every player-dependent CTE in both
  branches is `NOT MATERIALIZED` now; the same EXPLAIN shows a
  `player_id = X` filter on every per-innings scan, which the suite asserts
  by reading the plan. **No index was needed**: the wall, not the tables.
- **BUT `auth_games` STAYS MATERIALISED, and the first deploy without that
  took the page from slow to 45 SECONDS (measured live on `/stats`).** It
  does not depend on the player, so inlining buys no pushdown and costs one
  evaluation per reference: four arms of `player_games` times four readers
  of `ours` is sixteen scans per view read, and its shared-fixture arm was
  a scan of every game on the platform with a LATERAL per row. It is
  `AS MATERIALIZED` (once per read, small) and that arm is driven FROM the
  re-sourced seasons through the indexed `home_org_id`/`away_org_id`, with
  `DISTINCT ON (g.id)` keeping the one-season-per-game rule. **Inline a CTE
  only when there is a predicate to push into it.**
- **THE VIEW WAS NOT THE 6 SECONDS. `player_categories` WAS, and it was
  found by timing endpoints, not by reading.** After the view fix every
  profile endpoint still took ~6s, INCLUDING ones that never read the
  season-stats view (dismissals, by-position) and on Applecross, which has
  no import at all; the same endpoint with an explicit `?categories=` took
  1.1s. The one thing a club-default read does that an explicit one does
  not is the auto-widen probe, and `player_categories` asked "does this
  player have a row in one of your games" as a correlated EXISTS over
  `v_effective_games` for EVERY grade row the club holds — hundreds of
  subplans per call, thirteen calls per page. It starts from the player's
  own rows now (indexed on player_id), collects their grades, and names
  them: zero SubPlans in the plan. **When every endpoint on a page is
  uniformly slow, look for the thing they all call, not the thing that
  changed.**
- **THE 037-SHAPE FAN-OUT IS FIXED, not only noticed.** The `manual_game`
  rollup LEFT JOINed batting, bowling and fielding side by side on one
  (player, game) key; a player who batted twice and bowled once in a two-day
  imported match read 2 bowling innings, 4 wickets and 2 catches. It is now
  the `api_scorecard` shape: each table aggregated on its own, then joined.
- **STATLAB COUNTED A MATCH FROM `game_appearances` ALONE, and an imported
  match never has one.** So on a grade-filtered summary every innings of a
  club's archive counted while the match did not, and five A-grade players
  read "a lot more innings than games played" (Guest, Rob in the suite: 2
  innings, 0 matches). The `appear` CTE unions the four sources
  `_scoped_games_played` unions now, the called-off rule kept on the roster
  arm alone. Two innings per two-day match is still the correct gap.
- **THE STAGE WAS WRONG FOR EVERY CLUB, NOT ONE.** The view is applied by the
  lifespan on every boot, and the matcher and re-import fixes live in the
  importer, so a deploy fixes every club. What is per club is the after-the-
  fact repair of pairs an EARLIER import left unpaired: only Shoalwater Bay
  had `repair_overwrite_pairs` run. `python -m app.scripts.repair_overwrite_pairs
  all` (dry run) lists every club with a re-sourced season; run it with
  `--apply` after reading the held-back list.
- **Verified** (`verify_manual_games_import.py` is 194 checks: the one spell
  reading 1 and 2 rather than 2 and 4, the catch not doubled, a plan with no
  CTE Scan and the id on every scan, and StatLab reading 1 match for the
  imported two-day match) **with a control run**: 6 fail against the
  previous commit, reporting `(2, 4, 2)`, `matches: 0` beside 2 innings, and
  `Seq Scan on batting_innings ... rows=590` with no filter. StatLab's live
  path needs the lifespan-only `grade_merge_logs`, copied into the harness.
- **THE COMMIT'S WARNING SAID THE OPPOSITE OF WHAT IS NOW TRUE.** It warned that
  uncovered matches "are no longer counted"; they are, and it says so, naming
  separately the ones that carry no scorecard of ours and so add nothing.
- **Verified against a real Postgres** (`verify_manual_games_import.py` is 185
  checks: the uncovered games counted from their scorecards including the
  bowling, the aggregate view agreeing with the per-innings views TO THE RUN,
  the other club's fixture under our season on their grade with their batter's
  99 never ours, all three miss shapes paired, a same-day match sharing no
  score NOT paired, a re-import keeping every pair, and the repair script's dry
  run writing nothing then apply pairing it once) **with a control run**: 19
  fail against the previous commit, reporting `aggregate 1/20 vs scorecards
  3/110` and the three misses as `{'total': 0}`; the script is REPORTED absent
  rather than crashing the run. Neighbours re-run: match coverage 66,
  cricketstatz import 305.
- **THE SUITES SHARE ONE DATABASE AND THEIR STUB TABLES COLLIDE, hit again.**
  `verify_cricketstatz_import.py` died on `player_achievements.org_id` because
  the manual-games suite had left its own four-column stub of that table
  behind. Not the change; it passes on a fresh database. Run a suite whose
  stubs differ on its own database.
- **THE JUNIOR GAMES ARE RIGHT TO STAY LIVE.** They were never in the archive,
  the Men's filter leaves them out anyway, and they are exactly what "All"
  should hold beyond "Men's". Nothing here touches them.

<!-- END original CLAUDE.md L641-788 -->
<!-- BEGIN original CLAUDE.md L1531-1576 -->
## A SHEET SPLIT BY TEAM IS NOT A SHEET SPLIT BY GRADE (v9.89.1, Sep 2026)

Reported off The Basin's Import Stats review: Leigh Cook's sheet says 240 and
the preview read ONLINE 135, RESIDUAL +0, FINAL 355. His profile had already
gone to 433 from an earlier commit.

- **THE SHEET AND THE ONLINE DATA AGREE SEASON FOR SEASON**, and checking the
  real spreadsheet against his live grid is what named the cause. The sheet
  labels rows by the club's own TEAMS (1XI / 2XI / 3XI / 4XI / 20/20). CA files
  the same side under a different GRADE name most years ("Division 3",
  "4 Norm Reeves Shield Reserve", "Community 1"...). Grade-scoped
  reconciliation (migration 154) mapped each label to ONE grade name and
  compared against that grade alone, so ONLINE read 135 of his ~256 and every
  season spent under another name was emitted as a season delta on top.
  `final = GR + emitted + residual` has no cap on `emitted`, so the "can never
  exceed the club's total" promise on the review screen only held while the
  season test was right.
- **`import_reconcile.is_team_labelled` IS THE SWITCH**: an org whose imported
  rows name two or more grade labels is reconciled per player against their
  WHOLE GR record (the ungraded path), season by season. The labels are still
  stored; pre-GR season deltas keep the team their row named
  (`season_rows_by_grade`); the career residual carries no grade. A club that
  uploaded ONE competition's book keeps the grade-scoped path unchanged. Both
  the commit and the preview (`routers/imports.py::_resolve`) make the same
  call, the preview reading the club's earlier uploads too since the commit
  reconciles all of them. **Accepted cost**: a club uploading its 1sts and 2nds
  as separate sheets is now read as its whole book, so a grade CA has that the
  sheets omit is not topped up per grade.
- **`covered_by_year`**: a season is covered when GR holds that YEAR under any
  season row. An id-only test read a hand-made "2015/16" beside the synced
  "Summer 2015/16" as missing (267 against 256 in the control run).
- **THE EXPECTED RESULT IS THE ONLINE FIGURE, NOT THE SHEET'S**, whenever
  online holds more: for Leigh that is 256 (2009/10's 11 games are online and
  not in the sheet, plus five seasons one game apart). "GR wins per season" is
  the documented rule; making the sheet win would be a different rule.
- **Recovery needs no re-import**: `reconcile_imported_totals` rebuilds every
  delta from `imported_stats`, and runs at the end of every sync;
  `python -m app.scripts.reconcile_imports <org>` does it now.
- **Verified against a real Postgres**
  (`backend/verification/verify_import_team_labels.py`, 17 checks through the
  shipped `reconcile_imported_totals`, Leigh's real rows and his real online
  seasons) **with a control run**: with the year widening removed, 5 fail and
  his career reads 267. The fuller control (team switch off too) goes down the
  grade path, which needs the lifespan views this harness does not build, so
  that half was replayed through the pure functions instead.

<!-- END original CLAUDE.md L1531-1576 -->
<!-- BEGIN original CLAUDE.md L2887-2995 -->
## Suggested duplicate grades: the discriminator rule (migration 294, v9.70.1, Sep 2026)

Asked for on Manage Grades: a smarter way of merging potential duplicates by
suggesting them, and whether Cricket Australia's grade ID could help. Merging
was two manual dropdowns and nothing computed a candidate pair.

- **THE CA GRADE GUID CANNOT DO THIS, AND THAT WAS MEASURED BEFORE ANYTHING WAS
  BUILT.** It is minted FRESH EVERY SEASON: across three seasons of a real club's
  live `fixturesladders/organisations/{org}/teams` payload, **0 of 43 grade guids
  repeated**, while the same grade NAME carried three different guids. The unique
  index on `(season_id, grassroots_id)` already forbids a repeat inside a season,
  so there is no pair of rows a shared guid could ever link. **The
  `owningOrganisation.id` on the very same payload IS stable across all three
  seasons** — that is the CA id this uses, and it was already stored as
  `grades.association_id` (migration 283).
- **EDIT DISTANCE IS NOT MERELY WEAKER ON GRADE NAMES, IT IS BACKWARDS.** Scored
  against a real club's own grade list, the genuinely DIFFERENT grades outscore
  the real duplicates: `One Day Grade 2`/`One Day Grade 4` **0.933**,
  `Twenty20 Div 2`/`Div 3` 0.929, `PSWL South A`/`South B` 0.917 — against
  `A Grade`/`A Grade (Gatorade)` **0.560** and `F Grade`/`F Grade Colts Cup`
  0.583. **No threshold separates the two columns.** At the player matcher's 0.90
  the screen would offer to merge a club's One Day Grade 2 into its Grade 4 while
  missing the sponsor suffix entirely. **So `admin._fuzzy_name_pairs` must never
  be pointed at grade names.** The reason is structural: a player's names differ
  by SPELLING VARIANCE, where an edit distance means something; a grade's differ
  by a DISCRIMINATOR — a number, a letter, a colour — that IS the whole meaning of
  the name, and edit distance reads it as noise.
- **THE RULE IS THEREFORE TOKEN-AWARE: the discriminating tokens must be
  IDENTICAL, and only decoration may differ.** Every tier in
  `services/grade_duplicates.py` is gated on that one test, which is what makes
  even the loosest of them safe. Three tiers: `same_name` (identical once
  decoration is stripped), `extra_words` (one name says everything the other does
  and more) and `word_typo` (one word differs and is ≥0.80 alike — consulted
  ONLY after the discriminators have matched, so it cannot repeat the mistake
  this module exists to avoid).
- **A NUMBER, A BARE LETTER AND A COLOUR ARE DISCRIMINATORS.** "One Day Grade 5
  Black" and "... 5 Gold" are two real grades whose names are otherwise
  identical, so a colour has to count.
- **SO IS THE MATCH FORMAT THE NAME ANNOUNCES, and leaving it out was a real
  bug the first run caught.** "1st Grade" and "One Day Grade 1" share a number
  and differ only by the words "one day", so a word-subset rule alone read the
  second as the first with decoration and offered to merge a club's whole one-day
  competition into its two-day one. Format is an axis this platform filters on, so
  naming one is identity. Read off the RAW name via `suggest_formats`, which is
  what catches `A Grade (One Day)` — a parenthetical the sponsor strip removes.
- **EVERY SYNONYM EXPANDS AN ABBREVIATION; none contracts one.** Folding
  `division` to `div` left the misspelt `Divsion` compared against a three-letter
  stub (0.60, reads as a different word); expanding compares like with like
  (0.93). `_PREFIX_SYNONYMS` is separate and only fires on letters stuck to a
  number (U14, Yr9), so a BARE "u" is still read as a grade tier the way "A
  Grade" is. **Both found by running it, not by reading it.**
- **THE ASSOCIATION IS A VETO; THE CATEGORY IS ONLY A CAUTION.** Two names run by
  associations we KNOW to be different are not one grade, whatever they are
  called. A classification clash is NOT a veto — a club really does merge a
  junior-sounding cup name into the senior grade it belongs to (this file's own
  shared-fixture note records "F Grade Colts Cup" merged into senior "F Grade"),
  and refusing it would block a merge the platform has already seen happen.
  Coexisting in a season is a caution too, never a veto: CA's older spelling
  turning up mid-season is real.
- **ONLY `same_name` IS EVER BULK-SAFE**, and not even then if the two coexisted
  in a season — `BULK_SAFE_KINDS` is an allowlist, mirroring `MergeTools`'
  `isExactPair`, so a tier added later is manual-confirm until somebody decides
  otherwise.
- **THE DIRECTION IS A SUGGESTION, NOT A DECISION.** The fuller record is kept
  (games, then the newer season, then the shorter name) and the card offers to
  flip it, because which spelling a club wants on its own leaderboard is the
  club's call.
- **THE PAIRS ARE BUILT FROM WHAT THE SCREEN ALREADY DRAWS** (`list_grades_with_stats`),
  so a pair can never name a grade the table does not list and an already-merged
  group is one row and therefore never suggested against itself. A merged group
  answers for every name in it, so it carries its aliases' seasons and
  associations too.
- **`grade_merge_pair_ignores` (294) keys on NAMES, not grade ids**, because a
  grade name spans one row per season and every merge here is name-to-name.
  Stored sorted, so dismissing a pair either way round is one row.
  `services/grade_ignore_ddl.py` is the ONE copy alembic and the lifespan mirror
  both run, per the `vote_medal_ddl` rule.
- **NUMBERED 294 after checking `origin/main`**, which had reached 293 — two
  migrations sharing a revision id break Alembic outright.
- **Verified against a real Postgres**
  (`backend/verification/verify_grade_duplicates.py`, 67 checks through the
  shipped service and route bodies: the whole calibration table re-run as checks
  both ways, every discriminator rule, the DDL applied three times and again over
  a POPULATED table, the sponsored spelling and the punctuation-only rename
  offered, the junior cup offered with its clash as a caution, the three
  destructive pairs refused, the association veto, cross-club both ways,
  dismissal in both directions landing one row, two refusals, and an
  already-merged group not suggested against itself) **with two control runs**:
  with the token rule swapped for the player matcher's 0.90 SequenceMatcher, **18
  of the 67 fail — four of them offering to merge genuinely different grades**;
  with the service absent the suite REPORTS it by name rather than dying on the
  first ImportError.
- **Driven in Chromium** (`frontend/verification/verify_grade_duplicates_browser.mjs`,
  29: the exact merge on the wire, flipping the direction sending the other way
  round, a dismissal going to the ignore endpoint and never a merge, the weaker
  tier's warning drawn once and not twice, a club with nothing to sort out shown
  no panel at all, and no overflow at 390px) **with a control run**: with the
  panel removed it reports 23 missing checks rather than crashing — which it DID
  on the first cut, dying on the first absent locator after two checks, so every
  interaction goes through `press()` now.
- **NOTICED, NOT BUILT**: opponent overlap. Two grades that are really one tier
  play largely the same set of clubs, which is the strongest confirmation
  available from our own data — but it needs club-name matching against
  `home_team`/`away_team` (`club_match_keys` territory) and a wrong-looking stat
  on a merge card is worse than none. The season span shown on each card is the
  cheap half of the same idea. The AFL silo's own Merge Grades screen
  (`routers/afl/merge.py`) is untouched and would need its own pass — its
  categories are single-valued and it has no association column.

<!-- END original CLAUDE.md L2887-2995 -->
<!-- BEGIN original CLAUDE.md L6940-7000 -->
## A duplicate whose first name is shortened is invisible to edit distance (v9.26.1, Aug 2026)

Reported from the Leaderboard: "Brad K Mant" (15,542 runs) and "Bradley Mant"
(10,341, same high score of 194) are one person, Manual Merge finds them in a
second, and Merge Duplicates never suggested them.

- **Nothing was broken — the pair scores 0.78 and the gate is 0.90.** They pass
  every other gate in `_fuzzy_name_pairs` (same first-letter block, length
  difference 1), so the miss is purely the threshold.
- **Edit distance degrades MULTIPLICATIVELY, which is the whole lesson.** Two
  differences stack here: a short form and a middle initial. Alone, `brad mant`
  vs `bradley mant` is **0.857** and `brad k mant` vs `brad mant` is **0.90** —
  either would have been caught. Together they are **0.783**. So a
  two-difference duplicate is not "slightly harder" to catch than a
  one-difference one, it is off the scale, and **lowering
  `FUZZY_MERGE_THRESHOLD` is not the fix** — 0.78 across a 1,500-player roster
  buries the real pairs in strangers.
- **`_name_variant_pairs` compares the name's PARTS instead of the whole
  string**, blocked on (surname, first initial) — free, because every rule in
  `_first_name_link` already requires the first letter to agree. It is a THIRD
  tier (`kind: "name_variant"`), beside exact and fuzzy, not a loosening of
  either.
- **`_first_name_link` is deliberately narrow: a bare initial, or a genuine
  prefix of at least 3 characters.** A nickname that is not a prefix
  ("Bob"/"Robert", "Bill"/"William") is NOT claimed. It would need a curated
  list, and every entry on such a list is a judgement call that produces a
  confidently wrong pair the day it misses. Two characters is too short —
  "Jo"/"John"/"Joe" are three people.
- **Never bulk-mergeable, and that is not caution for its own sake.** A surname
  plus one initial is exactly the shape of two brothers, or a father and son.
  The screen says so in the badge rather than implying a match it cannot make.
- **`_name_parts`/`_middles_compatible` are IMPORTED from
  `services/import_ingest.py`**, not re-typed. That module is the
  historical-import matcher and already decides whether two sets of middle
  initials could be one person; a second copy is how the two start disagreeing
  about what a name is. It is DB-free, so importing it into a router is cheap.
  **Its own `match_players` would ALSO have missed this pair** — the first+last
  tier needs identical first names, and `_parse_initial_form` needs a bare
  single-letter token in first or last position, which "Brad K Mant" (initial in
  the middle) does not have.
- **Detection grouped on `p.name` while the cards render `p.display_name`.**
  So a renamed player was only ever compared under the name the sync wrote, and
  their duplicate read as unlisted even though both cards on screen said the
  same thing. `_name_keys(p)` files a player under BOTH spellings; a player
  therefore enters several blocks, which is why the fuzzy pass now keeps the
  BEST ratio per pair rather than whichever was reached first, and why the
  endpoint carries an `emitted` set so one pair cannot be listed twice.
- **Bulk Approve is an allowlist now (`isExactPair`), not `kind !== 'fuzzy'`.**
  The denylist meant this new tier would have been silently bulk-mergeable the
  moment it shipped. A tier added later must be manual-confirm by default.
- **Verified** against the real shipped functions (39 checks: the reported pair,
  every shape it should and should not catch, the ignore and de-dup rules, one
  read per player however many pairs they are in, and 8ms over a 1,500-player
  roster returning 1 pair) and **driven in Chromium** (16: all three tiers'
  labels, the reason text, Bulk Approve counting only the exact pair, no page
  errors, no overflow at 390px).
- **Not addressed**: `_enrich_player` counts `player_season_stats` and
  `batting_innings` only, so a BetterImport club's player reads 0/0/0/0 on these
  cards even when they have a career in `imported_stats` (the
  `_RESIDUAL_SOURCES` split the junior-stats note describes). That is a display
  gap on the merge screen, not a detection one.
<!-- END original CLAUDE.md L6940-7000 -->
<!-- BEGIN original CLAUDE.md L7749-7780 -->
## Season list tidy-up script (v9.19.4.2, Aug 2026)

Reported for Yarraville: the seasons page was a mix of synced "Summer 1968/69"
rows and bare "1968/69" rows the historical import created (grassroots_id NULL,
no year), interleaved and duplicated. **`python -m app.scripts.cleanup_seasons
<org-id-or-slug>`** (dry-run by default, `--apply` to act) makes the list
uniform:

- **Only manually-created seasons are ever written** (`grassroots_id IS NULL` —
  the documented "not from a sync" marker). A synced season is never renamed,
  re-yeared or aliased, and the merge target is chosen among synced siblings
  first.
- **A duplicate is MERGED, not renamed** — an alias row through the club's own
  Merge Seasons machinery (`season_aliases`), so stats aggregate under the
  canonical season and the merge is undoable from Admin → Seasons. The script
  mirrors the endpoint's chain rule: anything previously merged INTO the manual
  season is re-pointed at the new canonical so resolution stays single-hop.
- **A manual season with no synced sibling is renamed** to "Summer YYYY/YY" and
  given its `year` (which is what fixes the sort order — `_season_sort_key`
  reads the 4-digit year out of the name, and `resolve_season_filter` expands
  year siblings). Two manual seasons for one year: the exact-named or fullest
  one becomes canonical, the other is aliased into it.
- **Two things it refuses to guess**: a year with several synced seasons and
  none named plain "Summer YYYY/YY" (e.g. a masters comp under its own CA
  season id — merging into the wrong one would co-mingle comps), and a manual
  name with no recognisable "YYYY/YY" token. Both are reported and left alone.
- **Verified against a real Postgres** (13 checks: the merge with data counts,
  the rename+year, `1960-61` dash form, year-fill on an already-right name,
  two-manual collapse, the ambiguous-synced skip, exact-name preference among
  two synced, the chain re-point, a pre-existing alias untouched, another
  club untouched, idempotent re-run, slug and org-id resolution).

<!-- END original CLAUDE.md L7749-7780 -->
<!-- BEGIN original CLAUDE.md L7781-7812 -->
## Seasons are editable and deletable from the Seasons page (v9.19.5, Aug 2026)

Follow-up to the cleanup script: Admin → Seasons only ever offered reorder and
merge, so fixing one season's name or year meant a script or SQL.

- **`PATCH /club-admin/seasons/{id}`** (`manual_entries.update_season`, cap
  `MANAGE_MANUAL_ENTRIES`, mirrors AFL's `rename_season`) edits name and/or
  year, with a case-insensitive org-scoped duplicate-name 409. **Deliberately
  not restricted to manual seasons** — the sync never overwrites an existing
  season's name (it only backfills a NULL year, see `sync.py`'s season upsert),
  so a tidied name on a synced season sticks. Audited via `_log_edit`.
- **Delete reuses the existing `delete_manual_season`** (manual-only + empty-
  only), now surfaced as a per-row button. **`_season_in_use` gained
  `player_season_stats` and `imported_stats`** — the deletable seasons are
  exactly the ones BetterImport writes aggregate rows against, both FKs
  cascade, and neither table was checked, so a season full of imported history
  deleted straight through before this.
- **`GET /club-admin/seasons` now returns `synced`** (`grassroots_id IS NOT
  NULL`) so the page only offers Delete on rows the endpoint could ever
  accept. `synced_at` alone was the wrong proxy for this — it's a display
  field.
- **Frontend**: `AdminSeasons.jsx`'s row became `SeasonRow` — inline name/year
  edit (Enter saves, Escape cancels, only changed fields are sent), Delete
  behind a `window.confirm` with the server's refusal reason shown inline.
- **Verified against a real Postgres** (20 route-level checks: rename+audit,
  synced rename persisting, year-only patch, dup/blank/foreign/junk-id
  rejections, cross-club name reuse allowed, the two new in-use guards, all
  three delete refusals, the actual delete, and the `synced` flag) **and
  driven in Chromium** (14 checks: the exact PATCH payload on the wire,
  no-change save sending nothing, confirm dismiss/accept, a refused delete's
  reason rendered, Delete absent on synced rows, no overflow at 390px).

<!-- END original CLAUDE.md L7781-7812 -->
<!-- BEGIN original CLAUDE.md L7813-7853 -->
## Undoing a stats import deletes the players it minted (migration 234, v9.19.4.1, Aug 2026)

Reported from the Leeming Spartans demo: a mis-mapped BetterImport upload
created dozens of surname-only players, and undoing the import left every one
of them behind — `/undo` only ever deleted `imported_stats`, and nothing
recorded WHICH players a batch had created, so it couldn't have known.

- **`players.import_batch_id` (migration 234) is the marker** — set only when
  the import commit itself mints the row, NULL for every synced or hand-added
  player, `ON DELETE SET NULL` so a deleted batch never takes a player with
  it. **A re-import moves the marker forward**: latest-upload-wins re-homes the
  player's rows onto the new batch, so undoing THAT batch is what would leave
  them empty, and the marker has to follow (only where it was already non-NULL
  — a synced player is never stamped).
- **`services/import_cleanup.py` is the one deletability rule**, shared by both
  undo endpoints and the retroactive script. A batch-created player is deleted
  by the undo ONLY when nothing real has attached since: ~40 `BLOCKING_REFS`
  (stats from any source, membership, votes, lineups, achievements, merge
  history…) plus a profile check (photo, contact details, squad, skill
  positions) and a hard stop on any synced identity (`grassroots_id` /
  `playhq_id`). Derivative rows (`import_effective_deltas`, `milestones`,
  aliases) are deliberately NOT blocking — they cascade away with the player.
  Kept players are reported with the reasons, and the undo's audit row names
  both the deleted and the kept.
- **The emptiness check runs after `db.flush()`** — it must not see the
  imported rows the same transaction just deleted, or every player reads as
  still holding data and nothing is ever cleaned up.
- **`python -m app.scripts.purge_import_only_players <org-id-or-slug>`** is the
  retroactive cleanup for batches undone before the marker existed (Leeming's
  case). Candidates are never-synced players only; the same `deletable_players`
  check decides; dry-run by default, `--apply` to act; one club at a time on
  purpose — a hand-added player with genuinely nothing recorded yet is
  indistinguishable from import residue by data alone, so a person reads the
  list first.
- **Verified against a real Postgres** (23 checks: the migration applied three
  times, commit stamping + the pre-existing player NOT stamped, the re-import
  marker move, whole-batch and per-player undo deleting the empty player and
  keeping the one with an achievement, the audit naming both, a synced player
  never deletable, and the script's dry-run/apply against marker-less
  leftovers).

<!-- END original CLAUDE.md L7813-7853 -->
<!-- BEGIN original CLAUDE.md L10460-10557 -->
## THE SHEET IS PARSED ONCE, NOT CARRIED BY THE BROWSER (migration 302, v9.77.0, Sep 2026)

A club's recovered archive is 97 seasons, 7,915 matches and **184,661 rows** in
one `manual_games_scorecards.csv` of about 24 MB, and it could not be imported
at all: `_MAX_GAME_UPLOAD_BYTES` refused anything over 8 MB, so it had to be
split into 92 per-season sheets.

- **RAISING THE CAP ALONE WOULD HAVE DONE NOTHING, AND MEASURING IS WHAT SHOWED
  IT.** The import is preview -> resolve -> commit and **only preview takes a
  file**; the browser held the parsed rows and posted every one of them back as
  JSON on the other two steps. Measured on a 33 MB, 182,154-row fixture: the
  same rows as a request body are **145.6 MB**, because all 33 column names
  repeat on every row. And `resolve` fires AGAIN on every override change, so
  that body went up the wire once per player matched, season picked and grade
  named.
- **THE SERVER-SIDE WORK WAS NEVER THE PROBLEM.** `_resolve_games` over that
  whole sheet is **1.9s**. The entire interactive cost was the upload, which is
  why the fix is to stop sending it rather than to make the matching faster.
- **SO THE ROWS ARE STAGED AND THE TWO LATER STEPS NAME THEM BY TOKEN.**
  Measured end to end through the shipped route bodies: the wizard now sends
  **159 bytes** per resolve/commit instead of 145.6 MB.
- **`rows` STAYS ON THE REQUEST, AND THAT IS WHAT MAKES THE CHANGE SAFE.**
  `GameResolveRequest` takes EITHER; `_rows_for` prefers the token and falls
  back. The pre-existing 90-odd checks in the suite all drive the rows path, so
  their passing unchanged IS the proof a direct caller is unaffected, and the
  suite additionally asserts the two shapes resolve byte-for-byte alike.
- **A TABLE, NOT THE MEDIA VOLUME, AND THE REASON IS THE OPPOSITE ONE.** These
  rows live for one sitting and are deleted the moment the import commits, so
  they must never be backed up;
  `/mnt/media/bettercricket/internal/videos` sits outside the backup because a
  video is PERMANENT and merely too big to dump. A table also makes expiry and
  club scoping one DELETE rather than a directory walk, and this is text.
- **SCOPED IN THE WHERE CLAUSE, NEVER FETCHED THEN CHECKED**, so another club's
  token, another user's, an expired one and one that never existed are
  indistinguishable. An expired row reads as absent BEFORE any sweep runs: the
  sweep (on preview, the one moment somebody is already paying for a large
  write) is a tidy-up, never the thing that enforces the deadline.
- **THE TOKEN IS DISCARDED IN THE SAME TRANSACTION AS THE GAMES**, so a
  rolled-back import keeps its staged rows and can be retried, and a landed one
  can never be imported twice.
- **THE COMMIT WAS ALREADY FINE, AND THAT WAS MEASURED RATHER THAN ASSUMED.**
  `_write_games` gives each game its OWN savepoint and flushes as it goes, so
  nothing accumulates: `db.commit()` at the end is **instant** and no chunking
  is needed. Per-request resident memory is ~460-620 MB across the three steps.
- **BUT THE WRITE IS 68-124s, PAST nginx's OWN 60s `proxy_read_timeout`
  DEFAULT** — which would hand the browser a 504 while the backend carried on
  and finished, the exact "Gateway Time-out on a job that was working" shape
  this deployment has already been bitten by once. Found by timing the write,
  not by reading the config. So resolve and commit get their own locations for
  the TIMEOUT, not for the body size.
- **BOTH CAPS HAVE TO MOVE OR THE RAISE IS INVISIBLE.** `client_max_body_size
  20m` on `location /api/` refuses the body before FastAPI is reached. The
  suite asserts the app constant and the nginx block agree, so they cannot
  drift.
- **AN EXACT `location =`, BECAUSE A TRAILING-SLASH PREFIX ONE 301s A POST.**
  nginx redirects `/games/import` to `/games/import/` whenever a trailing-slash
  prefix location with a `proxy_pass` exists, and a 301 on a POST drops the
  body — which would have broken the strict single-shot `POST /games/import`
  beside it, silently. **Written as a prefix first and caught by running nginx
  against a stub backend**, not by reading the config: eight probes across four
  routes at 10/30/70 MB. That endpoint is deliberately left on the ordinary
  /api/ limits, since it has no app-level size cap and raising nginx's would
  let an unbounded body reach a route with no guard.
- **THE PREVIEW'S OWN `rows` REPLY IS CAPPED AT THE OLD 8 MB LIMIT.** Returning
  them for a 24 MB archive is a ~100 MB download nobody reads. The KEY stays on
  the wire whatever the size (the `plan_report.unassigned` rule), and no caller
  can regress because a sheet over the old cap was refused outright and so
  never received them.
- **Verified against a real Postgres** (`verify_manual_games_import.py` is 121
  checks now: the DDL applied three times over a populated table, a deleted
  club's staged rows going with it, the whole sheet staged in the shape
  `_resolve_games` reads, a token with NO rows resolving it, the same again on
  the next override change, all four scoping refusals, an expired token absent
  before the sweep, the commit spending its token so the same archive cannot
  land twice, and the two request shapes resolving byte-for-byte alike) **with
  two control runs**: with the service absent it REPORTS it and the other 92
  still pass; with the token ignored, **11 fail** on exactly that behaviour.
- **A CONTROL RUN THAT CRASHES IS NOT A CONTROL RUN, HIT TWICE IN ONE
  CHANGE.** `preview_manual_games` takes a session now, so the first control
  died on an unexpected keyword at check 1 and said nothing about the other
  118 — a `preview()` wrapper reads the shipped signature instead. Then the
  neutered run died on a 422 from `commit_manual_games`; every commit call in
  that section reports the refusal rather than raising.
- **A CHECK THAT PASSES AGAINST THE BROKEN CODE IS NOT A CHECK.** "the override
  landed" was trivially true of an EMPTY sheet, because an override is applied
  to the match map whether or not a row was found. It asserts the player's
  `sheet` figures too now, which are summed from the rows themselves.
- **A CHECK THAT MEASURES THE HARNESS IS NOT A CHECK EITHER.** The nginx probe
  first reported 500s that were its own scratchpad temp dirs being unwritable
  by `www-data`, and the end-to-end run died on `v_effective_player_season_stats`
  missing — both harness gaps, not the feature's. `_view_ddl.py` is what the
  suites use for the second.
- **NOTICED, NOT BUILT**: nothing expires a staged sheet except the next
  preview, so a club that uploads once and never returns leaves its rows until
  somebody else imports. A nightly sweep is the obvious follow-up and was not
  worth its own job for a table that is empty almost always. The strict
  single-shot `POST /games/import` still has no app-level size cap of its own.

<!-- END original CLAUDE.md L10460-10557 -->
<!-- BEGIN original CLAUDE.md L10558-10636 -->
## A game brings its own season with it (v9.54.2, Aug 2026)

Reported straight after the uploaded-card fix above: the 1974 game is filed
under **Summer 1999/00**, and the club's season list starts at 1996/97 — so
there is no filter that finds it.

- **NOTHING WAS BROKEN. THE FORM COULD NOT EXPRESS THE RIGHT ANSWER.**
  `manual_games.season_id` is NOT NULL and the Upload Scorecard form requires
  a season, but the dropdown only ever offers seasons the club already holds.
  A 1974 card at a club whose history starts in 1996 therefore HAD to go in
  under something wrong. Verified against the live row before touching a line
  of it: `season_name` reads "Summer 1999/00" for a `played_at` of 1974-11-30.
- **THE PAGE HAD ITS OWN SEASON BOUNDARY, AND IT DISAGREED WITH THE REST OF
  THE APP.** `AdminScorecardUpload`'s local `seasonStartYear` used Sep–Dec,
  while `votes.season_year_for` and `selection_rules`' default `start_month`
  both count a club year from **July** — so the two answered differently for a
  July or August fixture. The rule is server-side now
  (`services/season_resolve.py`) and the page asks rather than deriving.
- **`season_resolve` IS ONE DEFINITION, NOT A SECOND ONE.** `canonical_name`
  and `season_start_year` MOVED there out of `scripts/cleanup_seasons`, which
  imports them back — a tidied season list and a newly uploaded card cannot
  end up disagreeing about what 1968/69 is called.
- **A SEASON'S YEAR IS READ OFF ITS NAME FIRST, THEN THE `year` COLUMN.** A
  manually created season can carry a NULL year (one of the states
  `cleanup_seasons` exists to repair), so matching on the column alone mints
  a duplicate beside a season the club already has. The suite seeds a bare
  "1980/81" with a NULL year and asserts a 1980 game JOINS it.
- **A YEAR CAN HOLD SEVERAL SEASONS** (Summer and Winter, or a masters comp
  under its own CA id), so the canonically named one wins, then a synced one,
  then whatever is left. Picking arbitrarily is how a game lands in the wrong
  competition.
- **`season_id` IS OPTIONAL ON THE WIRE NOW, and that is the real fix.** Omit
  it and `_resolve_game_season` files the game under the season its own date
  falls in, creating it when the club has none — so any caller gets it right,
  not just the browser. **An explicit season still wins**: an admin filing a
  game somewhere deliberate is not something to override.
- **THE GRADE IS THE OTHER HALF, and forgetting it would have left the fix
  half-done.** A season minted for a 1974 card has NO grades, so the game
  would be ungraded and still missing from every grade filter. `grade_name`
  creates it inside the resolved season — and writes `category` AND
  `categories`, per the rule that a site setting one must set the other.
- **THE LOOKUP ENDPOINT IS READ-ONLY ON PURPOSE.** `GET
  /manual-entries/seasons/for-date` is asked the moment a card is read, long
  before anybody has decided to import it; minting seasons for cards that are
  never imported would be worse than the bug. The CREATE happens on the
  screen's own explicit call, and again server-side at import.
- **A MISMATCH IS SAID OUT LOUD RATHER THAN REFUSED.** Picking a season the
  date does not fall in is still allowed — a club may file a game
  deliberately — but the screen now names both the season picked and the one
  the date belongs to. Silence there is what let this happen.
- **The date can be corrected after the read, and the season follows it.**
  Otherwise fixing a misread year leaves the game filed under the year that
  was misread.
- **`python -m app.scripts.refile_manual_game_seasons <org|all>`** moves games
  already filed wrongly, carrying the grade across BY NAME (pointing at the old
  grade row would leave the game's grade and season contradicting each other).
  Dry-run by default: a game an admin deliberately filed outside its date's
  season is indistinguishable from a mistake by data alone, so a person reads
  the list first — the `purge_import_only_players` posture.
- **Verified against a real Postgres** (`backend/verification/verify_season_resolve.py`,
  42 checks through the shipped route bodies and services: the reported case
  replayed end to end, the July boundary at both edges, an existing season
  reused rather than duplicated, a second game joining the season just made,
  an explicit choice honoured, both refusals, another club's season never
  offered, the NULL-year name match, the sibling-season preference, and the
  repair script's dry run / apply / grade carry / idempotent re-run / leave a
  correctly filed and an undated game alone) **with a control run** that
  reproduces the report exactly: the old `ManualGameIn` refuses a card with no
  season, and a 1974-11-30 card then files under "Summer 1999/00".
- **Driven in Chromium** (`frontend/verification/verify_scorecard_season_browser.mjs`,
  20 checks: the for-date call on the wire, the exact create payload, the
  season selected and the note shown, no create for a year the club already
  has, the mismatch note naming both seasons, the season following a corrected
  date, and no overflow at 390px) **with a control run**: 10 fail against the
  previous commit, including the season field reading "— choose —".
- **`text=Season` ALSO MATCHES THE SIDEBAR'S "2026/27 SEASON"**, which at
  390px lives inside a closed drawer and never becomes visible — the probe
  waits on the review form's own date field instead.

<!-- END original CLAUDE.md L10558-10636 -->
<!-- BEGIN original CLAUDE.md L15560-15609 -->
## Uploaded scorecard missing from the public Games page (migration 169, v8.76.1, Jul 2026)

Reported: a scorecard uploaded via `/admin/upload-scorecard` for Legana
Cricket Club never showed up on `/legana-cricket-club/games`.

**Root cause**: the upload form (`AdminScorecardUpload.jsx`) lets Grade be
left as "— none —" (Season is required, Grade isn't). `GET
/organisations/{id}/results` (`organisations.py::get_org_results`, what
`GamesPage.jsx` calls, and it always applies a season filter — it
auto-selects the most recent season on load) derived season purely by
joining `grades gr ON gr.id = g.grade_id` then `seasons s ON s.id =
gr.season_id`. With `grade_id` NULL, both `gr` and `s` came back NULL, so the
season filter (`s.id = :season_id ...`) could never match — even though
`manual_games.season_id` itself is a required, always-set column. The row
was silently excluded under every season, on every page load.

**Also found while fixing it**: the same query's org-ownership check had a
bare `g.source = 'manual'` clause with no organisation check at all, so
literally any club's manual game read as "ours" on every other club's
results/W-L-D headline — a cross-club data leak. `games.py::list_games`'s
`api_games` sub-query had the identical clause even though manual games are
already fetched separately and correctly (org-scoped) by
`_fetch_manual_games_as_list` in the same function, so that endpoint doubly
leaked (any org's manual games) and duplicated (this org's own manual games,
once via each path). `manual_entries.py`'s upload-time duplicate-check
(`check_scorecard_duplicate`) had the same grade-required join, so it also
couldn't detect an existing grade-less manual game on re-upload.

**Fix**: `v_effective_games` now carries `season_id`/`organisation_id`
columns directly (migration 169 — for `games`, derived via
grade→season same as before; for `manual_games`, its own always-set
columns), appended at the end so no existing consumer (none `SELECT *`
against this view) is affected. `get_org_results`, `_club_results`
(aggregations.py, the headline W/L/D — explicitly mirrors `get_org_results`
so the two agree) and `check_scorecard_duplicate` now join season off the
view's own `season_id` and check `g.organisation_id = :org_id` instead of
the blanket `g.source = 'manual'`. `list_games`'s `api_games` sub-query now
scopes to `g.source = 'api'` only, since manual games are handled entirely
by the separate, already-correct fetch. Verified end-to-end against a real
local Postgres instance (base schema + the view + sample cross-org data)
before shipping — confirmed the bug reproduced against the old query and no
longer does against the new one, including a regression check that an
ordinary graded API-synced game is unaffected.

**Anti-pattern reminder**: a manual game can legitimately have no
`grade_id` (Grade is optional on upload) but always has a `season_id` and
`organisation_id` — don't derive either one by joining through `grade_id`
for a `v_effective_games` row; read the view's own `season_id`/
`organisation_id` columns instead.

<!-- END original CLAUDE.md L15560-15609 -->
<!-- BEGIN original CLAUDE.md L15610-15645 -->
## Uploaded scorecards log — edit/undo from the upload page (v8.76.2, Jul 2026)

`/admin/upload-scorecard` (`AdminScorecardUpload.jsx`) was a one-shot flow —
upload, review, import, done — with no way to see or revisit what had already
been uploaded from that page short of finding it in the general-purpose
"Manual Games" tab on `/admin/manual-entries`. It now has its own list,
scoped to just the scorecards that came through the photo-upload flow.

- **`GET /club-admin/manual-entries/games`** (`list_manual_games`) gained
  `is_photo_upload` (whether `manual_games.extracted_payload` is set — the
  AI reader's saved match+innings JSON, present only for a photo upload, not
  a hand-typed manual game) and `created_by_name` (a `LEFT JOIN users`,
  mirroring the pattern `list_audit` already used). The list keeps the full
  `extracted_payload` blob out of the response (popped after computing the
  boolean) — it's only needed in full when a single game is reopened via
  `GET /games/{id}` (already returned it; unchanged).
- **Jump back in ("Edit")**: since `extracted_payload` is the exact
  `{match, innings}` shape the review screen already edits in memory,
  reopening a past upload replays it through the SAME review UI used at
  upload time — no separate "already-imported" editor to keep in sync. The
  WK-catch split (`wkByPid`, not itself persisted) is reconstructed from the
  saved `fielding_stats.catches_wk` per player. Saving calls `PATCH
  /games/{id}` instead of `POST /games`; a fresh photo read always clears
  `editingId` first so it can't accidentally overwrite a prior edit target.
- **Duplicate check gained `exclude_id`** (`check_scorecard_duplicate`) — 
  editing an already-saved game used to flag the game against itself as a
  "possible duplicate" on the same date, since the query had no way to
  exclude the row being edited.
- **Delete** reuses the existing `DELETE /games/{id}`; the list's own footer
  points at `/admin/manual-entries#audit` for restoring a deleted or edited
  entry rather than re-implementing undo/restore on this page too — one
  audit trail, not two.
- Verified end-to-end against a real local Postgres instance: the
  `is_photo_upload`/`created_by_name` join, and the `exclude_id` fix to the
  duplicate check, both before shipping.

<!-- END original CLAUDE.md L15610-15645 -->
<!-- BEGIN original CLAUDE.md L15646-15737 -->
## Scorecard reader — multi-format, PDFs, fielding column, eval set (v8.80.0, Jul 2026)

`scorecard_ocr.py` (the Upload Historical Scorecard reader) taught about more than
the WACA-style scorebook, prompted by a Toowoomba club's archive (1976 scorebook
pages + a 1993 TCA "Official Summary of Match" form). Full how-to-improve-it doc:
**`docs/scorecard-reader-eval.md`**.

- **Prompt knows three format families**: the two-page scorebook, the association
  match-summary form (one club's side only + opposition as a bare "10/111" totals
  line → an innings with totals and an EMPTY batting list), and "anything else,
  note the layout in read_notes". Also warned about: tally strokes in extras
  boxes (the numeral total column wins), wickets-first "7/164" notation,
  two-digit years → 1900s, two-day matches (first day = match.date), and
  **pre-1980 Australian 8-ball overs** → new `match.balls_per_over` (reconcile's
  overs check + `overs_to_balls(o, balls_per_over)` honour it; DB storage is
  unchanged — overs stay as written on the card).
- **Result inference is the ONE allowed deviation from transcribe-only**: blank
  result box + completed innings that decide it → model may fill `result` and
  set `result_inferred`, which the review screen flags ("worked out from the
  scores, check it"). Everything else stays faithful-transcription-only.
- **New `innings[].fielding` section** ({name, catches, catches_wk, stumpings,
  run_outs}) for cards that credit fielders separately from dismissals (OWN
  CATCHES column, W/K = keeper). Attached to the innings where that side was
  FIELDING. The extract endpoint adds these names to the roster-suggestion set;
  the review screen shows them as an editable, player-matchable table, and
  import merges them with the dismissal-derived fielding by **max per stat** so
  the same catch seen both ways counts once. Re-editing a saved upload seeds
  this table from the saved `fielding_stats` so a re-save can't drop
  column-sourced fielding.
- **PDF uploads work end to end**: `guess_media_type` recognises `.pdf`,
  `extract_scorecard` sends PDFs as native `document` blocks (no rasterising;
  anthropic 0.40.0 passes the dict through), the file input accepts them and
  previews show a file chip. Mind the API's ~32MB request cap for huge scans.
- **Eval harness** `python -m app.scripts.scorecard_eval <cases_dir>`: local
  (never committed) case folders of scans + a verified `expected.json`; only
  keys present in the truth file are scored, rows matched by normalised name.
  Run before/after any prompt/schema/model change to the reader — that's the
  training loop, since the model itself never learns from uploads.
- **Tracked-fields toggles (v8.80.1, migration 184)**: a "This card tracks"
  panel on the review screen (balls faced / 4s & 6s / maidens / bowler
  wides+no-balls). Unticked → the column is hidden AND imports as **NULL, not
  0** — `manual_batting_innings.fours/sixes` and
  `manual_bowling_spells.maidens/wides/no_balls` went nullable (the synced
  tables always were, so every effective-view reader already copes). The
  pydantic defaults stay `Optional[int] = 0`, so the CSV import and hand-typed
  manual-game form (which omit rather than null the fields) are byte-for-byte
  unchanged; only an EXPLICIT null means "not recorded". Toggle defaults come
  from whether the reader found any value; re-editing a saved upload recovers
  the choice from the stored rows' nulls. The prompt also tells the model to
  leave untracked stats null, never 0.
- **Card-error vs misread flags (v8.80.3)**: `reconcile()` now returns
  `list[dict]` `{kind, text}` instead of `list[str]` — `kind` is `card_error`
  (the card's OWN figures don't reconcile: batting≠total, wickets≠FOW count,
  bowling≠total, overs mismatch — a decades-old scorer slip, fix-or-keep) or
  `misread` (a value the READER likely got wrong: dismissal bowler not in the
  analysis, boundaries>runs, keeper catches>catches — worth fixing). The reader
  still transcribes faithfully; nothing auto-corrects. Frontend
  (`AdminScorecardUpload.jsx`) renders two boxes: amber "the original scorecard
  doesn't add up here (correct below or import as-is to keep the card's
  figures)" and red "likely misreads — worth fixing above", and the import
  confirm spells out the keep-or-fix choice (button reads "Import, keep
  original" when only card errors remain). The eval prints `w["text"]`. Old
  plain-string warnings tolerated on the frontend via `asWarn`. Per direct
  request: read exactly what the card says, flag where it's wrong, let the user
  choose.
- **Name cross-referencing across the card (v8.80.2)**: the standout
  handwriting win, from a real correction pass — the same person is written
  many times (batting order, bowling analysis, a "c Smith" catcher, a "b Jones"
  wicket-taker, fall-of-wickets) with wildly varying legibility. The prompt now
  says to read EVERY occurrence and use the clearest as the true spelling, then
  use it everywhere: the **bowling analysis is authority for bowler names** (a
  dismissing bowler is always one of the analysed bowlers), the **batting order
  authority for batter names** — but never collapse two players who merely share
  a surname (N Ziebell ≠ R Ziebell). `reconcile()` backs it with an advisory:
  `_name_close` (surname-level `SequenceMatcher`, ≥0.6) flags a dismissal bowler
  whose name isn't among that innings' analysed bowlers — the exact
  "S Willingslow" that's really "G Wittingslow" case. Worked examples baked into
  the prompt (Wittingslow, Houser/Heuser, Pascoe initials). Verified truth file
  for the 1976 Railways match kept locally as the first eval golden case.
- **Roster matching = the historical-import engine (v8.80.1)**: the extract
  endpoint now runs card names through `import_ingest.match_players` (the same
  exact → middle-initial-tolerant → "Surname Initial" form → blocked
  SequenceMatcher pipeline BetterImport and the Merge Players fuzzy pairs
  use) instead of the old bespoke `_suggest_player` token matcher.
  Auto-fill policy: exact hits, plus a single candidate at confidence ≥0.9
  (the unique "G Evans" surname+initial case — parity with the old matcher);
  everything else ships as `result["match_info"]` candidates, which
  `PlayerSelect` shows as a one-click "CLOSE MATCHES" group with confidence %
  at the top of every picker (batters, bowlers, dismissal fielders, own-catches
  rows). `_suggest_player` still exists for `_replace_game_children`'s
  import-time FOW/partnership name resolution — unchanged on purpose.

<!-- END original CLAUDE.md L15646-15737 -->

## One sheet line filed under two same-name players (Oct 2026, script only)

Leederville's Paul K Jones showed 512 matches and 4,324 runs against the club sheet's 258 and 1,165. Paul G Jones, a different person with the stored name "Jones, Paul", was correct. Paul K's season-less "Prior Seasons & Adjustments" line was 338 matches and 3,360 runs: his own 84 and 201 plus Paul G's sheet line (254 games, 3,159 runs). Paul K's profile total minus Paul G's profile total equalled the sheet figure for matches, innings, wickets and catches. The reconciler sums every `imported_stats` row a player holds, so a copy of another player's line adds that career. `app/scripts/remove_cross_attached_imports.py` removes the keeper's rows that are exact copies of the other player's, with an audit entry holding each row. The cause of the original mis-filing was not established (no production database access in the session). The matcher already flags two same-name players as ambiguous, so a manual pick at import time or an older import is the likely source. Targets for Paul K's season-less line after the fix: matches 84, innings 65, not outs 10, runs 201, wickets 64, runs conceded 1,357, catches 30.

## One CSFW extractor for every club (Oct 2026, tools only, no app release)

Payneham Cricket Club said the CSV we gave them had no team: their senior men's file holds 1st to 5th XI (75 matches), CSFW stores a Team on every match, and `grade_name` was blank on every row of the 7,834-game CSV they were sent. That CSV came from an older, separate extractor that is not in the repo. Owner instruction: there must not be two CSFW scripts; one analyser/extractor identifies how a club's raw files differ and outputs accordingly.

What changed: `tools/convert_shoalwater_av.py` is now `tools/csfw_extract.py`. The record layout is a `Layout` dataclass (defaults = the one known layout, `csfw-av-v1`), found by file size and checked against the contents, with `--layout file.json` for another. Team names and match types are a `Profile` (Shoalwater's built in; `tools/csfw_profiles/<club>.json` picked by header club name; `--profile`, `--team-names`; an unprofiled club reads `Grade #N (unmapped)` and `type N`). `--analyse` reports layouts, databases, team numbers, match-type and result counts and writes nothing; for an unrecognised file it probes the fixture table. `season_format_context` used Shoalwater's type codes 1 and 4 directly and now reads the profile's format table; a final's format is measured only where both a one-day and a two-day type are named. Generic Notes sheet for clubs with no notes of their own.

First design was wrong and was corrected on the real files: it split output by file-name family. Payneham's `DATA`/`DAT1`..`DAT6` are overflow databases of ONE club (a file holds at most 160 matches) and the name is not stable (2024's DAT4 is the women's, 2025's holds sub-junior 12s). The stable key is the club-name field in the header (`Payneham`, `Payneham W`, `Payneham G`, `Payneham S J 12`), and a team number only means something inside it (team 1 is the men's 1st XI in one and the women's side in another). Profiles now carry `databases`, output is one set for the folder, game keys carry the file stem where several stems exist.

Proved on the real files: for `DATA2025.AV` the extractor gives CSFW's 75 matches and 38 of 38 rows from the club's screenshots agree on team, match type and result (so the first CSV's Abandoned/Won disagreements were the old extractor's). Real bugs found by running them: opponent names with two spaces (`Reynella  1`/`Reynella  2`) read as two opponents; 69 "Bye" fixtures read as matches. Shoalwater output is byte-identical (three CSVs, every workbook sheet); `verify_shoalwater_conversion.py` 30 of 30; `verify_csfw_extract.py` 40 of 40 on synthetic archives in a layout never seen, and the control (`--module` the old converter) reports 19 failures instead of crashing.

Still open: Payneham's full Teams and Match types lists (73 database/team pairs unnamed), whether Adelaide Turf is two-day, result codes 5/6/7, code 29, and reading the 37 printed `.csv` season reports.

Answer sheet (same week): the club will not read a markdown file, so `--questions` writes a fill-in CSV (79 team rows, 28 match types, 15 questions for Payneham) and `--answers` reads it back, with a Word covering letter that names the columns. Round trip proved on a synthetic archive and on the real Payneham sheet with dummy answers (158 games named, Two Day applied); `verify_csfw_extract.py` is 52 of 52, control 26 failures. Payneham's real answers are still to come.

## A scorecard sheet with one non-numeric cell returned a bare Internal Server Error (Oct 2026, v9.110.6.1)

Hamilton Veterans chose `VOSCA 2018-19.csv` in Import Scorecards and got a red "Internal Server Error" with nothing else. One row (Crawford, John, game G1) had a backtick in `bowling_wickets`. The preview only stages the sheet; the resolve call that follows totals each player's runs and wickets through `_parse_int` (`int(float(...))`), which raised `ValueError: could not convert string to float` with no handler, so FastAPI returned a 500. The write step already caught errors per game, so only the review path was exposed; `_sheet_signature` (scorecard pairing) read `batting_runs` the same way. Fix: `_bad_number_cells` scans every numeric column before anything else, resolve blanks those cells in a copy and returns `bad_cells` (row, player, game, column, value, capped at 50) plus a warning, commit refuses with a 422, and the wizard disables Import and says why. Row numbers count data rows from 2 like `_group_by_game`; the file had CR CR LF line endings, which the CSV reader turns into skipped blank lines, so a spreadsheet row can sit further down than the reported number, which is why the player and game are named too. Verified by `verification/verify_import_bad_cells.py` against Postgres: control (previous code) fails 12 of 17 with the same ValueError, fix passes 17; `verify_manual_games_import` (194), `verify_csv_innings_import` (31) and `verify_import_team_labels` (17) still pass. Hamilton's actual cell needs the scorebook figure for Crawford's wickets (the other G1 bowlers took 5 of Geelong's 7).

Payneham's answers came back as a workbook (sheet plus Teams and Match Types tabs). Team numbers are CSFW's own list IDs, identical in every database, so `team_names` is global and per-database names are exceptions only (corrects the earlier per-database design). `--answers` now reads a `.xlsx` with those tabs (tab wins; spelling differences reported), profiles gained `absent`, `result_labels`, `import_results`, `--questions --open-only` writes a follow-up sheet of what is still unknown. Applied: results 5/6/7, absent as did-not-bat, byes out, reports ignored, Two Day for Adelaide Turf and ATCA Final. Not applied: the club's blanket "C1 to C9 are 2-day", which the data contradicts for T20 finals, Ltd Overs Final and Brock Cup (no second innings in 0 of 14 to 40) and NE Jnr CA (8%); 21 format questions went back. Our own naming calls to confirm with the club: Women's 1st XI and the " (Girls)" qualifier, and 6/7 as DRAW. `verify_csfw_extract.py` 62 of 62, control 31 failures, Shoalwater byte-identical.

Payneham's format answers (21 rows) came back: One Day except four old or junior types (Two Day), five types marked "could be a mix". New profile field `mixed_format_types`: per game, a recorded second innings makes it Two Day (proof), otherwise the club's One Day answer or blank where it said Two Day (a two-day game can end on first innings, so One Day is never proven). Shoalwater is unaffected (the set is empty; output byte-identical). Result: Two Day 5,553, One Day 3,234, blank 65; all other columns unchanged, and the club's spot checks (156, 226, 193 games) hold. Found by the new test: `load_profile` built `Profile` positionally, so a field inserted mid-class shifted arguments; it now uses keywords. `verify_csfw_extract.py` 64 of 64, control 33 failures.

The 65 Payneham games with no format (60 in competitions the club said could be either format and with no second innings on the card, 5 with no match type) now come back as a short review sheet: the extraction writes `games_without_format.csv` (62 rows once the three abandoned, scoreless, untyped games are excluded), the club answers Two Day or One Day per row, and `--answers` stores each under the profile's `game_formats` by game key. Delivered as a formatted workbook with a Two Day / One Day dropdown. Proved: the sheet's games equal the main file's blanks exactly, answering two games set those two and left 60, the main load file is byte-identical to the one already sent, Shoalwater unchanged. `verify_csfw_extract.py` 68 of 68, control 35 failures.

Payneham's completed games-without-format sheet: all 62 games answered (47 Two Day, 15 One Day), but typed over the "How to answer" column rather than "Your answer", so the first read found nothing. `apply_answers` now takes a value that is nothing but Two Day or One Day from that column (the instruction text can never match) and reports that it did. Answers stored in the profile as `game_formats`. Final build: 8,852 games, Two Day 5,600, One Day 3,249, 3 blank; exactly 62 games changed and only in `match_format`; all 53 columns are in the importer's `GAME_CSV_COLUMNS`. Not applied, because the load file carries neither: game `data1954-020` opposition edited from "Paradise" to "-", and `dat22004-018` annotated "should be Limited Over". `verify_csfw_extract.py` 70 of 70, control 35 failures, Shoalwater byte-identical.

Payneham's history was split at 2000/01 (BetterCricket already held 26 seasons and 3,211 matching synced matches from then on, 66% of the 4,851 games). Stage 1 (1928/29 to 1999/00, 4,001 games) has no overlap and goes in as new; Stage 2 goes in with Overwrite, because the preview cannot list which matches it treats as duplicates, cannot compare the two versions, and offers one choice for all of them. Lesson from reading the importer: the scorecard match compares `(player_id, runs)` for players that already resolve, so a sheet full of unmatched names finds fewer duplicates than it should, and commit creates every grade and ticked player for the whole sheet, including matches it then discards. After the Stage 2 override the synced matches remain (hidden, linked), so `ops/diagnostics/override_comparison.sql` compares exact pairs; the CSV can carry balls faced, boundaries, fall of wickets, fielding counts and the opposition's totals but NOT the opposition's cards or the bowler and fielder named on each dismissal, so where PlayHQ is right the match should stay PlayHQ's and be left out of the file. Importer upgrade (list duplicates with evidence, compare, per-match choice, near-miss flags, create only what is written) scoped and not built.

## A history book that stops at a season is added to the online record, not reconciled against all of it (Oct 2026, v9.110.10, migration 328)

Kalamunda Cricket Club supplied "A Century of Cricket 1904/05 - 2004/05", a printed record book giving each player's career figures to the end of 2004/05 (games, innings, runs, not outs, highest score, 50s, 100s, overs, maidens, runs, wickets, best bowling, catches). BetterImport reconciled a sheet against the player's WHOLE online record, which is right for a sheet that claims the career as at today and wrong for a book that stops. A player whose online record begins in 2012 had online total above the book's total, so the residual clamped to 0 and the book vanished (Tim Overton stand-in: book 777 runs, online 410, profile read 777 instead of 1,187). A player with online seasons both sides of 2005 was pinned to the book's own total and lost every online run after it (book 1,158, online 1,081, profile read 1,158 instead of 1,839).

Fix: `import_batches.through_year` (start year of the last season covered, 2004 for 2004/05) and `through_label`, set from a `through_season` field on the resolve and commit bodies ("2004/05"; only a consecutive pair parses, a bare year is refused because it could mean either end of a season). `fetch_gr_by_player(through_year=)` returns `totals` for seasons starting in or before that year (a season whose year cannot be read counts as inside, so GR wins) and `season_ids` for EVERY season, so a sheet row that strays past the cut-off is still dropped where online holds that season. `reconcile_imported_totals` groups by `(player, grade, cut-off)`, compares a cut-off group against the pre-cut-off online total, forces the whole-book comparison (a grade-scoped fetch cannot be cut by year) and keeps each season row's own grade label. The preview does the same through `_resolve` and adds `online_after_games/runs`, `residual_runs` and a `through` echo; the final is the reconciled total plus the online record after the cut-off. The residual stays derived: `reconcile_imported_totals` runs on every sync, so a later online sync of a pre-cut-off season shrinks the book's share by exactly that much and a post-cut-off season leaves it alone.

Not built, on purpose: the book's debut dates, highest-score opposition and season, best bowling in a match and ten-wicket matches have no column to land on (no debut or per-record context is stored anywhere a profile reads); bowling innings are not printed in the book, so they stay 0 as for any sheet that omits them; a cell the book does not give imports as 0, not unrecorded (an existing property of every sheet). The photographed pages are not read by the scorecard reader (that is for scorecards); the sheet is typed from the book. If a player has both an ordinary whole-career import and a cut-off import, the two groups each subtract the online record they cover, so the later cut-off group can count some online seasons against the book twice; the intended use is one or the other per club.

Verified against Postgres with `verification/verify_import_through_season.py` (52 checks, shipped route bodies, real `v_effective_*` views, profile readers): the three players from the photographed pages typed into `verification/fixtures/kalamunda_century_of_cricket.csv`, each cross-checked against the book's own printed averages (15.44, 22.38, 4.11, 31.18, 12.14, 34.00). Control (previous commit, cut-off unknown to the request): 28 of 52 fail without crashing, the preview reads "online already shows more than your sheet", Travcich M is 1,158 and Overton T is 777. `verify_import_team_labels` (17), `verify_short_form_match` (39), `verify_import_bad_cells` (17), `verify_junior_residual_scope` (24), `verify_manual_games_import` (194), `verify_rate_coverage` (105), `verify_afl_shared_modules` (28) still pass. Browser twin `frontend/verification/verify_import_through_season_browser.mjs` (35 checks, 390px clean; control build fails 26).

## Team tab returned a 500 for a player holding a season-less adjustment (Oct 2026, v9.113.5)

Found while checking the first live history-book import (a Kalamunda player): `/players/{id}/team-breakdown` returned Internal Server Error for him and not for his teammates. `get_player_team_breakdown` read every `v_effective_player_season_stats` row's `season_id` through `_canonical_season`, so a career-level row (import adjustment or hand-typed career figure, `season_id` NULL) became the string `'None'`, which `_season_labels` then bound into `CAST(:ids AS UUID[])` and Postgres refused. Fix: season-less rows are summed on their own (`without_season`), kept out of the per-season cells, added to `total_aggregate_matches` and reported in `unattributed` (matches recorded without a grade). Not specific to cut-off imports; the control (previous commit) fails the same way for an ordinary career import. `verify_import_through_season.py` now has the Team tab check (54 checks; control fails 2); `verify_match_coverage` (66) and `verify_stats_by_competition` (136) still pass.

First live read-back (Kalamunda, one player, v9.110.10): the book (64 games, 1,158 runs to 2004/05) added 32 matches, 637 runs, 7 wickets and 3 catches, not 64, because online already held 32 matches from 1997/98, 1999/00 and 2002/03 and the book only adds what online lacks. The same player also held an EARLIER ordinary career import (262 games, 5,084 runs, two season rows) that added a further 10 matches and 0 runs: the two-import overlap the earlier entry names as an accepted cost. `_resolve` now warns, naming the players, when a cut-off sheet meets a player with an ordinary import (undo it for them first). Check: the same suite, 57 checks.

## Headline reads the combined figure, and a grade-less adjustment is not claimed by Juniors, Women's or Masters (Oct 2026, v9.113.5)

Same Kalamunda player. His profile headline read 289 where Cricket Australia's season figures plus the club's uploads came to 302, Juniors read 42 and Masters 47, and he has no junior games (the junior-grade query returned nothing). Two faults. (1) `get_player_stats` raises the header to the Analysis grid's total (`raise_games_to_grid_total`, raise-only), but the grid crashed for him (the season-less adjustment, v9.113.5's Team tab entry above) and the failure is swallowed ("a failure here leaves the figures as they were"), so the header stayed at the scorecard count; once the grid ran, its total (`grid_matches`) still left the season-less adjustment out. `get_player_team_breakdown` now adds the adjustment, judged by the filter exactly as `_career_residuals` judges it (the `label_column` clause, residual sources only, none when a season is named), to `grid_matches`, `total_aggregate_matches` and `unattributed`. (2) `GradeScope.clause(label_column=)` kept a residual with no grade AND no label under every category pick ("cannot be classified, so kept"), so a grade-less book counted under Juniors. `resolve_scope` now records `explicit_categories` (a person picked, not the club default) and `_keeps_unlabelled` drops such a residual when that pick leaves senior out; the club default, Men's and All keep it (a veterans club whose default is Masters keeps it too, because the default is not explicit). This reverses the old "label-less lump is kept under every pick" rule and its assertion in `verify_junior_residual_scope.py`, which now expects 0 under Juniors, Women's and Masters.

Not changed: a first attempt added a per-season top-up to the header; it duplicated the grid raise and was removed. The headline still includes whatever the earlier ordinary import adds (10 matches, 0 runs, on this player); undo that import for him if the book replaces it. Verified with `verification/verify_headline_adjustments.py` (13 checks on the match-coverage club; control, the previous code, fails 6: club default 10 not 12, Juniors +5, Masters +5, Women's +5); `verify_junior_residual_scope` (26), `verify_match_coverage` (72), `verify_import_through_season` (57), `verify_hide_juniors` (67), `verify_club_records` (93), `verify_player_grade_filter` (29), `verify_stats_by_competition` (136), `verify_summary_only_seasons` (20) and the milestone suites still pass. `verify_milestone_figures` fails on a missing `season_aliases` table before and after. Browser: `verify_match_coverage_browser.mjs` has three checks that already fail on main (neither-figure-adjusted wording, enumeration marks, COMPETITIONS pick) and one updated for the new note wording.

## CSFW extractor: a player listed twice in one innings (Oct 2026)

Payneham's Stage 1 load reported "17 row(s) could not be read and their matches were left out" (3,984 of 4,001 matches). Cause: CSFW holds the same player id in two player-block slots of one match leg (a batting entry plus a bowling entry, or two batting positions), the converter wrote a row for each, and `uq_manual_batting_game_inns_player` rejected the whole match. 20 Payneham games were affected (17 before 2000, 3 after); Shoalwater has none and its output is byte-identical.

`merge_duplicate_blocks` folds the entries at parse time (figures added, first position kept, out if either was out) and `players_listed_twice.csv` lists all 29 folds for the club. The 17 dropped Stage 1 matches went in as a separate supplement file (nothing in it overlaps the 3,984 already loaded); Stage 2 was regenerated so its 3 affected games carry the fix. `verify_csfw_extract.py` is 78 checks (the previous extractor fails the 10 new ones plus two profile-path controls).

## Initial-only import players and the pairing that could not see them (Oct 2026)

Payneham's Stage 2 override paired 3,168 matches and left 612 import matches unpaired, 171 of them with an obvious synced twin on the same scores. `repair_overwrite_pairs` found 0 to pair. Cause: 1,682 players were created at import (1,738 of the file's 1,979 names are surname and initials, "Milne, SA", while the synced record is "Milne, Solomon"), so the import's (player_id, runs) signature shares nothing with the synced one. Both the importer's second look and the repair compare player ids. The comparison SQL also showed 501 same-day junior matches paired crosswise, because the importer's date-and-opposition rule ignores grade; those are not yet repaired.

`services/import_player_link.py` and `app.scripts.link_import_players` join an initial-only import record to a synced player only where, in the club's paired matches, the innings agree on surname, first initial, runs and batting position for exactly one synced player and nobody else of the club shares the label (two labels of one man joining the same synced player are allowed). Everything else is listed, never merged. On the Payneham CSVs the same rule gave 1,204 single-candidate names, 14 ambiguous (several are two synced records of one man) and about 700 with no synced counterpart. It uses `_merge_players_core`, so each merge is in the merge log. `verify_import_player_link.py` is 39 checks on a real Postgres, including the end to end case (the repair script pairs the match only after the join); the control (nothing joins) fails 20 and a mutation (evidence ignoring runs and position) fails 8.

## Crosswise override pairs and the script that moves them (Oct 2026)

After Payneham's Stage 2 override, 501 of 877 matches whose batting scores differed from their synced twin were paired crosswise: junior grades on one Saturday against the same opposition club (Under 13 v Hectorville paired with the Under 11 synced game and the other way round). `_match_existing` takes the first synced game sharing a date and an opposition word and never looks at grade. The synced games hidden are the same set, so no total moves, but the comparison read them as differing and any enrichment from the synced side would have landed on the wrong match.

`services/crossed_pairs.py` and `app.scripts.repair_crossed_pairs` re-solve the pairing for the club's import-made pairs with `match_pairing.assign` (scorecards, now comparable because `link_import_players` gave each person one record) and move a pair only when the new synced game shares strictly more scores and the move is a closed swap or cycle among the club's own pairs. Pairs are cleared and re-set inside one transaction because of the unique index on `superseded_by_game_id`. An audit entry (`repair_crossed_pairs`) holds each from and to game; there is no single-pair undo. `verify_crossed_pairs.py` is 16 checks on a real Postgres (a swap, a three-way cycle, a correct pair, a pair with no better card, `--skip` holding a whole swap, a closure unit test); the control (nothing moves) fails 6.

Run order on a club in this state: `link_import_players`, `repair_overwrite_pairs`, `repair_crossed_pairs`, then the comparison SQL. After `repair_overwrite_pairs --apply` on Payneham, probable doubles fell from 171 clear cases to about 9, and paired matches rose from 3,168 to 3,328.

## Payneham Stage 2 after the repairs, and getting balls faced back (Oct 2026)

Comparison of the 3,328 replaced Payneham matches against the synced matches they replaced, after `link_import_players` (932 joins), `repair_overwrite_pairs` (160 pairs) and `repair_crossed_pairs` (468 moves): 2,112 agree (63%, from 54%), 988 differ (from 1,245), 228 have no PlayHQ card of ours. Of the 988: 533 are benign (254 bowling runs or wickets only, 212 date only at 7 or 1 days, 65 result only where PlayHQ is blank), 233 are still pairing errors (88 crosswise, 145 with under half the scores in common, mostly the 118 pairs the closed-swap rule holds back), and 222 are real disagreements on batting scores (177 share 80% or more, usually one extra 0 or one score out by one).

What the override cost, measured on the synced rows it hid: balls faced on 3,100 matches (13,919 of 32,125 batting lines, 43%, nearly all since 2019), who took each wicket on 1,967, fall of wickets on 599, partnerships on 249, opposition cards on 45 or 46. Stage 2 was not undone or re-run: re-running would only repeat the pairing problem, and the synced rows are still there. `services/import_balls_enrich.py` and `app.scripts.enrich_import_balls` read balls faced back onto the import's lines. `verify_import_balls_enrich.py` is 18 checks on a real Postgres; the control (nothing copied) fails 5. Dismissal credits, fall of wickets and partnerships are not yet copied back. (An earlier version of this note said there was no manual table to hold them. That was wrong: `manual_bowler_wickets`, `manual_fall_of_wickets` and `manual_partnerships` mirror the synced tables column for column and feed the `v_effective_*` views, and the opposition's batting and bowling cards live in `manual_games.extracted_payload`.)

## restore_import_detail: PlayHQ's wicket credits, falls of wickets and partnerships back onto the import (Oct 2026)

`services/import_detail_restore.py` and `app.scripts.restore_import_detail` copy the three detail tables the override hid (`bowler_wickets`, `fall_of_wickets`, `partnerships`) into their `manual_*` mirrors, which have the same columns and feed the `v_effective_*` views. Guards: the scorecard must confirm the pair (shared (player, runs) of at least max(2, 60% of the smaller card)); innings are lined up by order (our k-th batting innings is the import's, theirs is ours plus one) and a count mismatch skips the match; fall of wickets and partnerships are filled per innings only where the import has none; wicket credits are copied for a whole match only when every one of our bowlers' credited wickets equals his wickets on the import's bowling figures and the import holds no credits for the match; another club's bowlers are never copied. The audit entry holds the inserted row ids and `--undo` deletes exactly those (listed on `verify_merge_carry.ALLOWED_DELETES`). `verify_import_detail_restore.py` is 17 checks on a real Postgres (a club batting second in PlayHQ, a two-day match, disagreeing figures, an unconfirmed pair, an innings mismatch, existing rows left alone, undo); the control (nothing copied) fails 9.

## link_import_players: bowling figures as evidence (Oct 2026)

The first `restore_import_detail` dry run on Payneham skipped 931 matches because the wickets credited to our bowlers did not equal the club's bowling figures. Cause: a player who only bowled in the paired matches had no batting line to prove he was the synced player, so he stayed two records (the PlayHQ credits on one, the club's spells on the other). `import_player_link._EVIDENCE_SQL` now counts a bowling spell as evidence too: same overs, runs conceded and wickets, where those figures are unique among our bowlers on BOTH cards (two bowlers with 4-0-20-1 in one match prove nothing about either). A match counts once whether a batting line, a spell or both agree. `verify_import_player_link.py` is 47 checks (a bowler joined on his figures; identical figures, figures a run apart and an unpaired match all held; a batting line and a spell in one match counted once); the previous service fails 6 and removing the unique-figures guard fails 5.

After deploying, run `link_import_players` again (dry run first), then re-run the `restore_import_detail` dry run: the skipped-credits count should fall.

## Bowling evidence found little; `restore_import_detail --explain` (Oct 2026)

On Payneham, adding bowling figures as join evidence lifted the joinable players only from about 80 to 103 (2,325 stay unjoined, mostly players PlayHQ never held), so the "players who only bowled" explanation covers a small part of the 931 matches whose wicket credits disagree with the bowling figures. `restore_import_detail --explain` groups those matches by cause (the same bowlers with different counts, one man under two records, a credited bowler missing from the import's card, an extra bowler on the import's card, other) and prints named examples, so the cause is read off the data instead of guessed. Also fixed: the balls and detail suites' control runs crashed on a missing audit id and so were not controls; they read it with `.get` now.

## What the 927 mismatched wicket credits were, and two more ways to join a player (Oct 2026)

`restore_import_detail --explain` on Payneham grouped the 927 matches whose wicket credits differ from the bowling figures: 383 one man held under two records (PlayHQ "Smith, Reuben 1" against the import's "Smith, RG 1" with every other bowler identical), 340 differing in more than one way (mostly an extra or missing bowler on one card), 146 where the import credits a bowler PlayHQ does not, 47 the same bowlers with a different count, 11 a credited bowler with no wickets on the import's card. So player merging does explain the largest group, but the players were held back by the label rule, not by missing evidence.

Two changes to `link_import_players`, both in `services/import_player_link.py`:

* **Initials that cannot be one man no longer make a label shared.** "Crouch, AG" beside "Crouch, AD" are different people; "Crouch, A" beside "Crouch, AG" could be one, so that still blocks. A different SYNCED player with the same surname and initial still blocks as before.
* **The wickets count as proof.** `import_detail_restore.credit_evidence` finds paired matches where every bowler's credits agree exactly except one credited bowler and one import bowler with the same surname, initial and count, and feeds them in as evidence (the larger of this tally and the SQL tally for the pair, never the sum, since one match can supply both).

`verify_import_player_link.py` is 51 checks; the previous services fail 7 and the control 30. The remaining mismatches (a bowler missing from one card, wickets counted differently) are not player problems and are left skipped.

Run order after deploying: `link_import_players` dry run, apply with `--min-evidence 2`, then the `restore_import_detail --explain` again; the "one man under two records" group should shrink.

## Wicket credits written against the import's own bowler record (Oct 2026)

After the player joins, 899 Payneham matches were still skipped for mismatched wicket credits, 345 of them "one man under two records" with every other bowler identical ("Smith, Reuben 1" on PlayHQ against "Smith, RG 1" on the card). Those records stay unjoined because the join rules are right to be cautious ("Smith, RG" could be Reuben or Robert across a career, "Singh, H" is Humraj or Harpuneet), but inside one match the pairing is certain: same surname and initial, same count, everything else identical. `restore_import_detail` now writes such a match's credits against the import's record (the one the club's own bowling figures already name), so the bowler's name shows on the dismissal without any merge first and `merge_carry` moves the rows if the records are merged later. `--explain` lists only matches still skipped and says how many were written this way. `verify_import_detail_restore.py` is 23 checks (the control fails 15).


## Card review: choosing between a match's two stored cards (v9.124.0, migration 351, Oct 2026)

Payneham's Stage 2 import (with override) replaced Cricket Australia cards with the club's own scorecards for 3,328 matches. Card review gives a club the way back, match by match, without deleting either card.

State lives on the manual game: `review_choice` ('ca' | 'club' | 'hybrid'), `review_source` ('hand' | 'bulk'), `review_decided_by/at`, `review_note`, `review_pair_ok`, `review_detail` (JSONB). History and undo are in `card_review_log` (a before-state snapshot plus the ids a hybrid copy inserted). A choice sets `pairing_locked`, so `match_pairing.reconcile_org` cannot flip it on a later sync (checked: a locked CricketStatz-paired match is untouched, the unlocked control flips back). DDL is `services/card_review_ddl.py`, mirrored by migration 351 and the lifespan.

Groups come from `card_review.compare_match`: agree, small, differ, pairing (under 60% shared (player, runs)), nocard. Totals and extras are compared only where both sides store them. The suggestion is Cricket Australia for the agree and small groups, and hybrid for a `differ` match only if Cricket Australia has detail and there are at most three batting differences and no result flip or team total difference; otherwise none.

Hybrid copy (`card_review_hybrid`): balls only fill NULL where player, innings, runs and position match; bowler credits are written where the wicket count equals the club's figure; fall of wickets and partnerships per innings only where the batters' runs agree; the opposition card and dismissal text come from one live `get_scorecard` call stored in `review_detail` (a snapshot, refreshed by the Refresh button; opposition batters are not stored locally). Undo removes exactly the inserted ids, balls only where still unchanged. `games.get_scorecard` reads `review_detail` for a manual game with no `extracted_payload`.

Bulk switch: candidates are group agree, not decided by hand, not already Cricket Australia. Chunked commits, one `audit_logs` row (`card_review_bulk`), batch undo leaves hand-changed matches alone, milestones recomputed with `sync._compute_milestones(reconcile=True)`.

Export: `/club-admin/card-review/export.csv` and `python -m app.scripts.export_card_review <org> [--out PATH] [--all]` (18 columns ending "Your choice", "Notes"). `verify_card_review.py` is 95 checks with MUTATE=balls|hand|undo|lock; `frontend/verification/verify_card_review_browser.mjs` is 48 checks including 390px.

Club-richer rule (same release): the agree and small groups say the figures match, not which card holds more. `card_review.club_richer_of` counts what the club card holds that Cricket Australia's lacks (balls faced per batter, and credits, fall of wickets and partnerships where the club has more). A match with any of it is `club_richer`: `suggest` returns the combined choice if Cricket Australia has detail too, else the club card; `bulk_candidates` skips it; the overview reports `agree_club_richer`; the list takes `richer=yes`; the spreadsheet lists it with a "Club scorecard holds more" column. `bulk_preview` returns `held_back`. `verify_card_review.py` is now 109 checks (MUTATE=richer fails 2); the browser suite 55.

Review order (same release): the overview is four numbered steps, pairing, agree (bulk switch), small, differ, with `nocard` as a footnote. Pairing is first because a wrong link makes the comparison meaningless and fixing it moves matches into the other groups. Nothing is locked; the bulk modal warns when `todo.pairing` is above zero. `overview()` returns `todo` per step, `bulk_left` and `agree_club_richer`; the progress line is `total - nocard - sum(todo)` over `total - nocard`. The list takes `sort=worst` (biggest difference first, fewest shared batters first for pairings) and defaults to it outside the agree group. `verify_card_review.py` is 116 checks, the browser suite 68.


## Card review: possible doubles, Find a match and shared filters (v9.125.1, Oct 2026)

A club reported a handful of matches from 2004 to 2007 on two players' profiles, each once under the Two Day tab and once under the One Day tab. The cause is a match held twice and never linked: a club scorecard from a file import with no link to the synced game, or a second import of a match whose first copy was linked. Every Card review group starts from a linked pair (`superseded_by_game_id`), so none of them could see it. The automatic pairing only reads CricketStatz imports (`cricketstatz_import_id IS NOT NULL`), and the CSV import's second look only compares against synced games, so a manual copy beside another manual copy was never compared.

Built as a first step in the walk-through, not as a Shoalwater fix: every query is scoped to the club, nothing in it knows a source (CSFW, CricketStatz, photo and typed-in cards are all `manual_games`), and a second club with a CricketStatz import and a differently spelt opposition is in the suite.

* `card_review_doubles.find_doubles` reads every club card (linked or not) and every synced game with no club card linked. Kind `ca` is an unlinked club card against an untwinned synced game; kind `club` is two club cards, at least one unlinked (the other may be linked: that is what a second import leaves). Evidence is `match_pairing.score_pair`. Two extra bars keep the list honest: two cards that both hold batters and share none are not a double (score_pair alone accepts "same day, same club" with disjoint cards, which is two grades on one Saturday), and two club cards must be within ten days and share two scores, or one on the same day, or hold no cards and share day, grade and opposition. Each card and each game is offered once, strongest first, ties broken by id. Strength: strong (three shared scores, or two within ten days), likely (one), possible (date and opposition only). `formats_differ` is the symptom the club saw.
* Linking: `card_review_actions.link_double` links and locks, sets `review_pair_ok` (a person said it is the same match, so it joins agree/small/differ rather than "pairing looks wrong"), leaves `review_choice` empty, and shows Cricket Australia's card unless the club card has batters and Cricket Australia's has none or does not confirm them (`confirms_pair`), in which case the club card stays on show so nothing typed disappears before someone compares. Logged as action `link`; `undo_last` and the bulk undo's "latest change" test know it; `undo_last` now recomputes the players of both cards, before and after, because a link changes whose card counts.
* "Different matches" is a `card_review_log` row, action `not_double`, `detail {other_id, other_kind}`, keyed on the pair (either way round for two club cards) and undoable (`restore_double`). `unlink` writes one for the pair it separated so the two steps do not argue. No migration: it rides the existing log.
* Removing the extra copy of two club cards goes through the existing Manual Entries delete (audit and undo). Card review still never deletes.
* Find a match (`card_review_find`, `GET /find`): opposition words, player (every word in a batter's or bowler's name on either copy), season, grade, competition (`grades.competition_id`), dates. At least one filter is required; each source is capped at 400 rows and says so. It lists fixtures as `linked` (both copies), `club_only` or `ca_only`, with the scan's candidate attached. A pair found only by its synced half is still shown with both copies. Two ticked fixtures (one club-only, one Cricket Australia-only) link by hand.
* Filters on every step: `routers/card_review.MatchFilter` is one dependency (`q, player, grade, competition, date_from, date_to`) taken by `/matches`, `/doubles` and `/find`; `card_review_find.matching_ids` returns ids of both copies and a row is kept if either is in the set. The panel (`MatchFilters.jsx`) keeps its words in the address bar, so they carry between steps.
* Overview: `groups.doubles`, `todo.doubles` and `doubles {counts, error}`; a failed scan is reported on the step and rolls back, never takes the page down. The scan is cached 60 s per club apart from the comparison cache; every change drops both, and the doubles list takes `fresh=true` after a removal made through Manual Entries.

Verified against a real Postgres: `verify_card_review_doubles.py` is 104 checks (fixture shaped on the report: archive import beside a synced game filed under a different format, a game with no batters, a two-day match a week apart, two grades on one day that must not be offered, a file imported twice, a second import of a linked match, the same scores a year and a half apart, a second club with a CricketStatz import, the automatic pairing pass leaving a person's link alone, filters on every list). Controls: `MUTATE=blind` 30 fail, `nocards` 2, `loose` 5, `nolink` 4, `forget` 6, `noundo` 11, `halfpair` 4. `verify_card_review.py` stays 116. Browser: `verify_card_review_doubles_browser.mjs` is 47 checks against the real screens (exact request per action, filters in the address bar, 390px overflow); a control with the link ids swapped and the player filter dropped fails 6. `verify_card_review_browser.mjs` is 68 after its overview expectations moved to five steps. Scale: 4,000 cards each side scan in about a second.

Outage and fix (v9.125.2, same day): v9.125.1 took the backend down on deploy. `MatchFilter` was a class with Query-defaulted, annotated `__init__` parameters used as `Depends(MatchFilter)` in `routers/card_review.py`, which has `from __future__ import annotations`. FastAPI 0.111 (pinned) resolves a dependency's string annotations against `call.__globals__`; a class has none, so route registration raised `PydanticUndefinedAnnotation: name 'Optional' is not defined`, uvicorn never started and the container crash-looped. It passed every suite because the sandbox ran newer FastAPI on python 3.13. The dependency is now the function `match_filter` (the class stays as a plain holder). Reproduced and fixed in a python 3.11 venv from `requirements.txt` (the Dockerfile's python): import, OpenAPI build and both card review suites pass there, and `verify_card_review_doubles.py` now includes a check that the router builds under the installed FastAPI.

Typeahead, season dropdown, and two defects found on live data (v9.125.3, same day): Shoalwater's first look at Possible doubles showed (1) every "strong" pair for two named players was a false positive (different opposition, a win and a loss, a week apart, "2 batters in common" of eleven: the two players' own low scores), and (2) a player search that never finished, or found nothing for a misspelling ("richie"; the database has Ritchie). The player's four reported fixtures did not appear in the list at all. Causes and fixes: the strength rule is now `confirms_pair` for two cards with batters (see the guide); `useFilterParams` returned a new object per render, so the list effect refetched in a loop (reproduced at 21 requests in 1.5 s with a latency stub, control removed the memo); the player filter did a name comparison per match row, now resolves players first and binds ids (`ANY(:pids)`, 1.0 s to 0.1 s on 9,000 synced and 4,000 club matches, 126,000 and 56,000 batting lines); `resolve_players` tolerates typos and initials and the response carries `player_note`. Opposition, player and grade boxes are typeaheads fed from the club's own names (`GET /find/options`: players, oppositions, grades; `lib/fuzzyMatch.js`, 15 checks), and the season dropdown is in the shared filter panel on every step (`season` is one of the shared address parameters). `verify_card_review_doubles.py` is 112 checks, `verify_card_review_doubles_browser.mjs` 67 with latency, a zero-result search, a misspelt player and the request count settling. New read-only `inspect_player_matches` script for a player's copies by date. Scale check: `find_doubles` took 7.5 s on a synthetic club where random cards collide heavily; the scan is cached 60 s.

The real shape of Shoalwater's doubles: wrong links (v9.125.4, same day). `inspect_player_matches` on Peter Ritchie's four fixtures and Darren Hind's three showed the same thing every time: the club card ("B grade", file `manual_games_scorecards.csv`, locked, import's copy preferred) was linked to a DIFFERENT synced game, while the real twin ("B Grade: McIntosh Cup", Two Day, with the player's identical batting and bowling) was unlinked and counted. Two copies counted, one filed under One Day and one under Two Day. This is rule 37's crossed pairs, but not a closed swap (the real twin was free), so `repair_crossed_pairs` would not move it, and the first Card review doubles scan only read unlinked cards, so it could not see it. Darren's 2004-12-11 A Grade card was unlinked and its game was the one Peter's B grade card was sitting on, so the repair needs two passes. New kind `relink` in `card_review_doubles` (strong evidence only, hand-decided links untouched), `bulk_fix_doubles` with a preview and one undoable batch, `bulk_undo` newest first and tolerant of a stuck entry. `verify_card_review_doubles.py` is 135 checks (the two-grade fixture counted twice, moved, undone, then fixed in bulk with the freed game linked on the second pass; a hand-decided link and a confirmed link left alone), control `MUTATE=blindlink` fails 10; browser 79. Not fixed: the importer still pairs grade-blind on a day with several grades.

Hand choices do not confirm a link (v9.125.5, same day): Peter Ritchie's 11/12/04 was the one reported fixture the wrong-link scan skipped. The explain output (`inspect_player_matches`) said `decided by=hand`: someone had already chosen which card shows (Cricket Australia) in Card review, and the scan treated any hand decision as a confirmed link. The card sat on a game with none of its batters (0 of 9) while the right game (9 of 9) was free. The bar is now `review_pair_ok` only; relinking keeps the person's choice (`review_choice`, `review_source`). `verify_card_review_doubles.py` is 138 checks with a hand-chosen wrong-linked card offered, moved, its choice kept, and undone; the old rule fails it.

Undo everywhere (v9.125.6, same day): a user clicked "Different matches" by mistake on Peter Ritchie's 11/12/04 card and could not find it again. The answer is stored and does appear under Possible doubles, Marked as different (checked through the route with a player filter), but nothing pointed there, and two real gaps surfaced when every action was audited for an undo: the compare page's Undo did not know the `link` action (so a link could not be undone from the match), and an UNLINK left a card unpaired so no screen could reach it to undo (`match_detail` is None), while its "Put back" only cleared the hidden answer and never restored the link. Added the Recent changes page (every change, who, which match, what, newest first, Undo or Put back only on the newest undoable change of each card, a batch badge), a link to it from every Card review page, and made Put back on an unlink-made answer restore the link (and refuse, saying so, when the card has changed since). `verify_card_review_doubles.py` 155, browser 97 (the history page, the exact requests, an unlink undone from the list, the Put back label).

The compare page for a wrong link (v9.129.2, 22 Oct): Shoalwater reported opening 22/11/03 (C1 Grade v Rockingham Beach) from Possible doubles and landing on a compare page that said "the two cards agree on every figure", offered to switch cards, and had no way to fix the pairing; the club card sat on the B Grade game (0 of 11 batters in common), and the history showed seven back-and-forth switches on it. A `pairing` match has its comparison skipped (empty items), which that page read as "agree". Now the page says the cards are probably not the same match with the evidence, looks for the better match at once and offers re-link, "looks right" and unlink (`PairingFix`, lifted out of the pairing list), and switches the choice off until the pairing is dealt with. Frontend only. Browser 108 (the exact requests, the unlink leaving the page, 390px).


Command-line repair for a whole club (22 Oct): `app/scripts/fix_wrong_links.py` and `ops/check-imported-links.sh`, Shoalwater Bay first (Payneham to be analysed separately: its CSFW players are initials-only records, rule 36, so the scorecard scan may under-report until `link_import_players` has run). `verify_card_review_doubles.py` is 162 checks (the dry run writes nothing, apply moves the wrong link and leaves a confirmed link alone, undo by batch id with no user); control `MUTATE=dryapplies` (a dry run that applies) fails 3.

Shoalwater Bay repaired (22 Oct): `fix_wrong_links` found 8 wrong links and 4 unlinked pairs (all 8 to 11 of 8 to 11 batters agreeing) and, after a second pass, applied 9 moves and 9 links as one batch; `repair_crossed_pairs` then moved the 21 same-day swaps. "Pairing looks wrong" went 38, 30, 9. Three cards remain `held back` by `repair_crossed_pairs` (a game they match has something else on it, so the move is not a closed swap) and the scan offers no move because that game is taken. `explain_card` and the report's list of remaining cards were added to see what is holding them. Two cards that someone had unlinked by hand (13/1/07 and 24/2/07) counted twice until the fix relinked them. `verify_card_review_doubles.py` 166 checks.

Swaps for the nine cards left over (v9.129.8, 22 Oct): after `fix_wrong_links --apply` and `repair_crossed_pairs --apply` Shoalwater still had 9 "pairing looks wrong" cards. `explain_card` on three showed the same shape: the C or B grade card sat on a D or A grade game with no scores, and its real game (10 or 11 of 11 batters agreeing) was held by an empty card of the other grade. `repair_crossed_pairs` skipped them because the partner has no scores to prove the swap. Added the `swap` kind (scan, `swap_links`, bulk fix, preview, bulk undo, card UI, filter, repair script) with the grade, day and opposition test on the partner. The suite has a Bayside CC fixture (empty partner, both-with-scores, other-grade partner, contradicting partner, confirmed partner, dismissed) and two mutation controls (`noswap`, `anygrade`). Still open: six A Grade cards from 2002 to 2004 that share 0 batters with the game they are on and have no swap; to be read with `explain_card` once this is deployed.

Audit script (22 Oct): asked "are we 100% sure the doubles and pairing lists are free of nonsense and grade is considered?", the honest answer was no: card-to-game matching is batters-only, the possible tier is grade-blind, grade names such as "1st XI" are unreadable to `grade_key`, the importer is still grade-blind, and nothing had run on real data. `app/scripts/audit_pairing.py` (read-only) was added so those doubts are answered by the club's own data, not by argument. The suite drives every branch of `classify_link`, runs the audit on the Harbour and Bayside fixtures, and checks it writes nothing.

First audit on real data (22 Oct): Shoalwater's `audit_pairing` showed 266 linked cards, 223 proved by batters. 16 were on a game of another grade with nothing to prove it: the three swaps (applied next), five A grade cards from Nov 2002 to Feb 2004 on B grade or C1 games (0 batters shared, and `explain_card` showed no A grade game within a week at all), and more A grade cards in 2003 to 2005 on D grade games with no batters. Cricket Australia holds no A grade game for those dates, so there is no game to move them to; the fix is to unlink them so the card stands alone (`--unlink-wrong-grade`). The audit also grew: opposition-disagrees links nothing proves (1b), unreadable grade names split by whether a club card is in them (junior and women's grades only exist as synced games), and double-counted scores grouped by pair of games with the players who share them.

Unlink step ordering (22 Oct): at Shoalwater the unlink of 10 A grade cards from B, C1 and D games was applied after the swaps. Six of those games had a real B or C1 card, unlinked since the import, that matched the game 7 to 11 of 11. Freeing the game made both count (four such matches showed in audit section 5; the fix dry run listed 6 strong links). The forecast given to the club ("B and C1 players regain those games") was wrong: they were already counted through their own cards. The fix is to run `fix_wrong_links --apply` again straight after; the script now says so. Audit section 5 also under-reported: it grouped by innings number, which differs between a Two Day card and its game, so two of the six matches did not show. Removed.

Payneham first audit (23 Oct): 3,328 linked cards, 5,524 unlinked. 2,719 linked cards agree on batters; 592 do not and have unreadable grade names (the club names its sides "U12 Dukes", "1st XI"; Cricket Australia "NEJCA - U/12 Division 3"), so grade could not be checked. The doubles scan shows 63 strong rows (62 wrong links, 1 unlinked), the shape the club described by email: a two-day match CSFW dates by its second day and PlayHQ by its first, linked to the wrong age group's game a week earlier (U13 Blue v Gaza 24 Oct 2010 on Under 9 v Gaza, 0 of 12 batters; the real Under 13 East v Gaza, 12 of 12). Audit section 5 lists 79 pairs of games with 510 identical scores. Club questions: a 153 match count against 76 innings (cause not established; `diagnose_games_played`), and a bowler's 3 wickets in a 2 Nov 2025 N/R match missing from "N Smith" (the scorecard names the bowler "Noah Smith": probably two player records, `link_import_players`).

Payneham chains and aliases (23 Oct): the first apply on Payneham (71 strong fixes) stopped at 3 passes. Re-running with `--max-rounds 10` moved 105 links, swapped 8, linked 50, as one batch; "pairing looks wrong" 382 to 276, audit section 5 from 79 pairs to 23. 20 of 78 evidence-backed player merges changed no pairing numbers (they were seniors with few games). `explain_card` on the 97 cards still on a game of another age group showed Payneham v Payneham fixtures: the game holds one side, the club holds two cards, the other card has no twin. Unlinking such a dead end and re-running the fix is the way through. The unlink list also held cards the club's own links show are renamed grades (U16 on "Under 17 Division 2", 11 proved examples), so `linked_verdicts` now learns per-season aliases from proved links. Suite 235 with a `noalias` control.

Payneham unlink and re-link (23 Oct): `--unlink-wrong-grade --apply` unlinked 96 cards (batch 2bb2d579); the fix straight after moved 10 and linked 76 (batch f4d35073). Linked 3,378 to 3,358; proved 1,749 to 1,758; "pairing looks wrong" 276 to 185; no wrong-grade link left but one a person confirmed (an Under 16 card on "Under 17 Division 2", the known rename). Audit section 5 went from 23 to 27 pairs: four cards that had stood on a wrong game now sit beside their real twin sharing 3 to 5 of 6 to 9 batters (under the 60 percent bar because of split player records), for a person to link in Possible doubles (21 rows). One possible row paired a freed U14 card with a U12 game; the possible tier now refuses clearly different grades.

Importer made grade-aware (23 Oct): both clubs reported wrong links (Shoalwater 36 cards, Payneham about 280, then 96 unlinked and re-placed) with one cause: `_match_existing` took the first existing game on the sheet row's date that shared an opposition token, in whatever order the index returned them. The shared pairing rule `score_pair` had the same blind spot on its date routes (used by the CricketStatz matcher, the import's second look, the repair scripts and the doubles scan). Added grade to the rule as a veto on the date-and-opposition routes only (batters in common override it, because grades are renamed between sources: Payneham's "Under 16" is Cricket Australia's "Under 17 Division 2" in 2019/20) and as a ranking factor, and gave `_match_existing` the sheet row's grade. Cost: where a card's grade has no game that day, the card is imported unpaired and shows as a possible double instead of being hidden behind a wrong link. That is the safer failure.


## A hand-entered match marked as the grand final (v9.133.0, migration 373)

Reported by Shoalwater Bay (28 Oct 2026): their C grade (1999/00) and D grade (2004/05) premiership scorecards sit in BetterCricket as hand-entered games, and the automatic premierships never picked them up. The games were in `manual_games` (blank home and away, `is_final` true, winner "Shoalwater Bay", result WIN, no CricketStatz id). The premierships read synced `games` rows named a grand final by CA's `round_name`; a manual game has no round name and `is_final` only says "some final".

- **Column.** `manual_games.is_grand_final` BOOLEAN NOT NULL DEFAULT FALSE, one DDL list (`services/manual_grand_final_ddl.py`) run by migration 373 and the lifespan, mapped on the ORM model. A boolean rather than a round label so the form tick, the CSV cell and the quick edit all say the same thing.
- **Reading a win.** `services/manual_premiership.manual_outcome` reuses `games._manual_side_names` and `manual_result.recorded_outcome`/`text_outcome`: won when the winner names our side (exactly, or carrying every distinguishing word of the club's name while the opposition does not), or the result line opens Won/WIN; a winner and result line that disagree, or neither saying anything, is undecided. "Shoalwater Bay" is the winner on both of the club's games and the club is "Shoalwater Bay Cricket Club", which the loose rule reads as ours. `premierships._manual_grand_final_wins` adds the wins (squad from `manual_batting_innings`, `manual_bowling_spells`, `manual_fielding_stats`, minus `privacy_hidden_at`; a game with no grade is reported, not guessed; a game paired to a counted synced twin is skipped), `game_cards` and `maybe_reconcile` read manual games, and `scripts/sync_premierships` prints each unresolved game's reason and includes clubs with only a marked manual final. A typed premiership row is linked to the card, not doubled, by the existing person-and-year matching: the harness proves it with a flag typed as `1999_00` against a season whose `year` is the START year (1999).
- **Three ways to set it.** The CSV column (`is_grand_final`, heading "Grand Final" accepted; a blank cell means not said, so an overwrite import keeps the old flag via the snapshot); the tick beside Final on Manual Games and Upload Historical Scorecard (ticking one moves the other, server and screen agree); and `PATCH /club-admin/manual-entries/games/{id}/details`, which takes only the match's own fields, changes only fields sent, never reads or replaces the scorecard, logs `update_details` holding just what changed and is undone by putting only those back. The full edit's `is_grand_final` is `Optional[bool]` and applied only when sent.
- **Told at once.** create, full edit and details return `grand_final: {state: won|lost|undecided|no_grade, players, reason}`; the screens print it in words. The import review warns (never refuses) about marked games that do not say who won, and counts the marked ones.
- **Honours follow.** `_premiership_follow_up` runs `maybe_reconcile` after create, edit, details, delete, undo and import when a game was or is marked. Clearing the flag or deleting the game takes the AUTOMATIC honours back; a typed one is unlinked, never deleted.
- **Not done.** CricketStatz imports carry a round label and could set the flag; they do not (it would write honours for every club that imports). A hand-entered card with no player rows earns nothing: the club's honours CSV is still the way to name the players.
- **Verified.** `backend/verification/verify_manual_grand_final.py` (49 checks, local Postgres 16, shipped route bodies and `premierships`): the club's two games earn their honours, the lost, no-winner, contradicting, semi, no-grade and paired cases earn none, the details edit leaves batting, bowling, innings and fall of wickets exactly as they were, undo works, a full edit that omits the flag keeps it, an overwrite with a blank cell keeps it. Control on the previous commit fails 20. `frontend/verification/verify_manual_grand_final_browser.mjs` (34 checks in Chromium, API stubbed, request bodies read off the wire, 390px overflow, screenshots): the details save sends exactly `{is_final, is_grand_final}`, a nothing-changed save sends nothing, the import page explains the column. Control on the previous frontend fails 25. Neighbouring suites pass: `verify_premierships_auto` 89, `verify_new_club_premiership_sync` 12, `verify_manual_side_names` 24, `verify_manual_winner` 25, `verify_manual_game_check` 36, `verify_cricketstatz_import` 305, `verify_backfill_round_names_all` 25. At 390px the games table overflowed the page (it already could); it now scrolls inside its card.

Follow-up (v9.134.5.1): Edit on Manual Games ran `window.scrollTo({ top: 0, behavior: 'smooth' })`, a visible glide from the bottom of a long list. It now sets the position outright (`scrollIntoView({ block: 'start', behavior: 'instant' })` on the form card, `scroll-mt-20` for the sticky header) after the render that fills the form, from an effect keyed on a counter so a second Edit jumps again; the Details editor does the same on mount. `verify_manual_grand_final_browser.mjs` measures the form 120 ms after the click from the bottom of a long page (the old code is still 446px off at that point).

Follow-up (v9.134.5.2): the Adjustments tab had the same `window.scrollTo` smooth glide on Edit. The jump is now one hook, `useJumpToForm()` (a ref for the form card plus a counter-keyed effect, `scroll-mt-20`), used by the Adjustments tab (season and career-only rows, which share the one form), the unused `CareerAdjustmentsTab` and Manual Games, so the three cannot drift. A new row-editing tab uses the hook, never `window.scrollTo`. `verify_manual_entries_edit_jump_browser.mjs` (6 checks; control on the previous code fails the 3 position checks at 780 to 877px off mid-glide).

## Captain and wicketkeeper on manual games (v9.135.0, Oct 2026)

Shoalwater Bay entered a captain and a wicketkeeper in CSFW for each match its scorebook named one, and neither reached BetterCricket: a manual game had nowhere to hold them (a synced game has `game_appearances.is_captain` and `is_wicket_keeper`). Elton uploaded the club's 16 `.AV` files and asked for three things: extract the two from the raw data into the scorecard CSV, a way to add them to the matches Shoalwater has already imported without a re-import, and an admin way to set them on any manual or imported match.

Finding the bytes (`docs/csfw-data-extraction.md` section 12). Offset 4 of the 116-byte player block is the captain flag and offset 6 the wicketkeeper flag, both Visual Basic booleans (`-1` True, `0` False). The keeper flag is proved: every stumping and keeper catch in the archive belongs to a flagged player, and no unflagged player has one. The captain flag is inferred (exactly one flagged player in 894 of 918 matches, one regular holder per grade and season), so the club confirms it. Shoalwater's 903 imported matches: 880 name a captain, 871 a keeper (27 with two keepers, a change of gloves), one match flags two captains (1999-01-23 B grade v Warnbro), 23 have none.

Storage is a separate table, `manual_game_roles` (migration 377, DDL in `services/manual_game_roles_ddl.py`, mirrored in the lifespan): `manual_game_id`, `player_id`, `is_captain`, `is_wicket_keeper`, unique per match and player, cascade on both foreign keys. Not columns on the innings rows, because a captain may have no batting row and a two-innings match has a row per innings. No `created_at`, so the undo snapshot round-trips as plain JSON. On `merge_carry.CARRIED` and `import_cleanup.BLOCKING_REFS`, in `_EXTRA_GAME_CHILDREN` (delete, undo and overwrite carry them), and `manual_premiership.squad` reads the captain so a marked grand final gives the captain the "Captain" detail on the premiership honour.

Writers. `_set_roles` in `routers/manual_entries.py` is the one place roles are written: `None` leaves a role as it is, a list replaces it, an empty list clears it, and every player must belong to the club (an absent key is not a clear, via `model_fields_set`). The full form and the Details endpoint take `captain_player_ids` and `wicket_keeper_player_ids`; the Details edit logs the lists it changed and `update_details` undo puts them back. The CSV has `is_captain` and `is_wicketkeeper` (aliases Captain, Wicket Keeper and the like); a blank cell is "not said", so an overwrite import carries the match's existing roles when the sheet names none, and the commit response and wizard say how many matches named each.

No re-import: the converter also writes `manual_game_roles.csv`, one row per person per match holding a role, and `python -u -m app.scripts.apply_game_roles <org> <csv> [--apply --expect N --by "name"]` adds them to matches already stored. It locates a match as the importer does (`_existing_game_index`, `_match_existing`: date, opposition tokens, grade) and a player only among those on that match's card; it adds roles and never overwrites one a club has set, lists what it could not place instead of guessing, writes one `audit_logs` entry (`apply_game_roles`), and `--restore AUDIT_ID --by` takes back only the flags that run set (`apply_game_roles_restore`, once per entry).

UI: `MatchRoles` in `AdminManualEntries.jsx` (module level, a search box plus the card's players as quick picks) in Match Info and in the Details editor. The full form sends a role key only when it differs from what the match held when opened, so an untouched re-save leaves both alone.

Proof. `verify_manual_game_roles.py` (49 checks, real Postgres, shipped route bodies and the shipped script; control on the previous code fails 28 and reports instead of crashing): columns and aliases, import, overwrite carry, form set/leave/clear, another club's player refused, Details edit and undo, delete and undo, premiership Captain detail, merge and cleanup registrations, the script end to end (dry run writes nothing, `--expect` and `--by` enforced, rerun is a no-op, restore), the DDL. `verify_manual_game_roles_browser.mjs` (24 checks, API stubbed, bodies read off the wire, 390px; control on the previous frontend fails 18). `tools/verify_csfw_extract.py` 87 (a layout that moves the flags is read at its own offsets). `verify_merge_carry` 31 (the restore's one delete is listed in `ALLOWED_DELETES`), `verify_premierships_auto` 89, `verify_manual_grand_final` 49, `verify_manual_side_names` 24, `verify_manual_winner` 25. `verify_manual_games_import` has one failing check (a query-plan scan on tiny tables) that fails the same way on the previous code. The shared `verify_manual_side_names.setup()` now adds `games.innings_totals` before building views, which the harnesses built on it needed.


Follow-up (apply_game_roles, same day): the first Shoalwater dry run left 332 names unplaced, mostly one first name written two ways: the converter says "Staines, Ken", the roster has "Staines, Kenneth" (also Mick/Michael, Andy/Andrew, Rod/Rodney, Steve/Steven, Griffen/Griff, Dayman/Daymon, "Julian Andrew"/"Julian"). The script matched exact spellings only. `_resolve` now falls back, on that match's card only, to the same surname with a first name that agrees (`_first_names_agree`: equal, a prefix of at least three letters, a `NICKNAMES` entry, or the same initial within 0.8 similarity; the first given name only), taken only when exactly one person on the card fits. Every pairing is tallied and printed in the plan ("first names matched on a variant spelling"). Two who fit stay on the set-by-hand list. `verify_manual_game_roles.py` is 57 (control on the previous script fails the 5 new checks).


## v9.135.2: Merge Duplicates cards count the scorebook

- Report (Payneham, Neil): the pair "Zia, MYB" / "Zia, M" showed 0 seasons, 0 runs, 0 wickets and 0 innings on both cards, and he asked whether the zeros mattered. MYB Zia's profile holds 20 matches over 2019/20 and 2020/21. He also reported "Error: Player not found" opening M Zia's profile (see the data check below).
- Cause: `admin._enrich_player` counted `player_season_stats` rows and synced `batting_innings` only. A scorebook-only player (CricketStatz import, typed cards) has neither, so every such player read 0. Not a rule about the merge; the zeros carried no meaning.
- Fix: `services/merge_figures.py` reads the effective views for the whole candidate list in four queries and the card shows Seasons, Games, Runs, Wkts, Game Inn. and the span of years. Shared dicts are filled once per player.
- Checks: `verify_merge_card_figures.py` 11 (control fails 8), `verify_merge_card_figures_browser.mjs` 14 at 1200px and 390px (control fails 10). Merge suites unchanged: same-day safeguard 11, hand-added 20, carry 31, pair script 16, profile carry 44, undo script 18. `verify_dangling_merge_redirect` fails one check on the previous commit as well; not caused by this change.
- Not verified: the live cards on Payneham's list; query time on a club with thousands of candidate pairs (four grouped queries, bound array).


## v9.138.0: Manual Games warns about a date that already holds a game

- Report (Hamilton Veterans, after typing in every recorded game not held by PlayHQ): totals read about double for some players, and some players carry a game with no detail behind it. Their sample sheet was not available to this session, so the cause below is the one the code allows, not one read off their data.
- Cause found in the code: a typed-in game counts on top of whatever the club holds and is paired to a synced game only by the importers (`_match_existing`, `match_pairing`). The "is there already a game on this date?" check (`GET /scorecard/check-duplicate`) was wired only to the photo-upload page. The Manual Games form, where Hamilton typed, never asked, so a match PlayHQ also held (typed in to correct it, or for a game PlayHQ counted with no scorecard) was counted twice without a word. CA's season total has no per-match granularity (rule 21), so the twin cannot step aside on its own.
- Fix: `ManualGamesTab` asks the same endpoint when the date or opposition changes (400 ms debounce, `exclude_id` = the game being edited) and shows a box under Date and Opposition naming each game that day, "from PlayHQ" or "hand entered", flagged "same opposition", with a link. The Save dialog repeats it. Warn, never refuse (rule 2): two real games in a day is ordinary. A failed check says nothing.
- Answers given to the club, no code: (1) a partial card (match score known, only some batters): our innings total is never stored (rule 1), so enter the batters you have, put the real result in the result line, and expect the card's own sum to fall short and `check_game` to say so; do NOT also use a season Adjustment for those games, it adds `games_played` on top. (2) A one-off match between two sides that are both the club's (Hamilton v Portland before the rename): enter it as one Manual Game with every player from both sides on the card, innings 1 for one team and innings 2 for the other. Both get the match, runs and wickets in the season roll-up (checked in `verify_best_bowling_figures.py`). Players must be on the club's roster first.
- Run for the club next: Card review > Possible doubles and `inspect_player_matches <org> "<player>" <date>` for the six sample players; the duplicates are in that list when PlayHQ holds the same day.
- Checks: `frontend/verification/verify_manual_same_day_browser.mjs` (24; the exact request on the wire, the Edit flow excluding its own game, singular and plural, an empty day, a failed check, 390px with no sideways scroll). Control with the form change stashed fails 16 and does not crash.
- Not verified: Hamilton's live data. Whether their duplicates are typed-in copies of PlayHQ games, or CA season rows counting games with no scorecard, can only be told from the six-player extract.

### v9.138.0 follow-up: Hamilton's six-player extract read (31 Oct 2026)

The club described a six-player sample but the sheet holds eight (Baker, Barker, Forsyth, Healy, Milich, Robinson, Spencer, Tonkin). It sets the club's Excel beside BetterStats, season by season, 2010/11 to 2026/27. Read by classifying each player-season, club figure against BetterStats:

- 26 player-seasons read EXACTLY double (games, innings, runs, overs, wickets) and three more read double with one figure off. All fall in 2015/16 to 2022/23. Not one season from 2023/24 on is doubled, and every 2024/25 and 2025/26 season agrees to the run. The club typed everything it held for those eight seasons, including the matches PlayHQ already had, and stopped typing when PlayHQ's own data became complete.
- 15 player-seasons read extra games with innings, runs, overs and wickets right (the club's "additional game recorded but no details"). They sit in 2010/11 to 2012/13 and 2015/16, 2017/18: seasons where PlayHQ holds the team sheet but not the card. The extra count is about the number of games typed (Tonkin 2012/13: 11 recorded, 21 shown).
- The 2013/14 Border Cup games came from a newspaper (individual scores only). Barker reads 0 games against 2, Forsyth 1 innings against 4, Milich 1 against 2: the games were loaded, the individual scores were not.
- Best bowling reads "1 wicket", "4wickets" and so on in 2010/11 to 2017/18 and nowhere else: exactly the seasons whose bowling is typed only. Confirms the v9.138.0 cause.
- Not a bug, a PlayHQ fact: Baker's 2025/26 bowling carries David Spencer's 6-1-1-11 (Geelong Blue, 14 Dec), and Ballarat 28 Jan 2024 has no Hamilton batting or bowling in PlayHQ at all.
- The competition lens also shows games with no detail under names the club never used ("Over 60s Mixed", "Over 60  Mixed", "WilloFest" beside "Willowfest"): near-duplicate grade names, a Merge Grades job.

Mechanism, proved on a real Postgres with the club's shape (3 PlayHQ games plus 3 typed copies, one player): a season row is the sum of every source row of `v_effective_player_season_stats`. CA's season total (`api`) has no per-match granularity, so an unpaired typed game cannot step it aside.

| State | Games | Runs |
|---|---|---|
| typed copies unpaired, season not re-sourced (Hamilton today) | 6 | 145 (85 + 60) |
| paired, club card preferred, season not re-sourced | 3 | 85 (PlayHQ's) |
| paired, club card preferred, season re-sourced | 3 | 60 (the club's) |
| paired, PlayHQ card preferred, season re-sourced | 3 | 85 (from the scorecard) |

Two gaps follow. (1) Pairing alone fixes the count but the club's corrections never reach the totals: only a re-sourced season (`import_authoritative`) lets the club's card carry them, and nothing a club can click sets it (only an overwrite CSV import does). (2) `repair_overwrite_pairs` deliberately skips hand-typed games, and Card review's link does not flip the season, so there is no operator or club path for Hamilton's case yet. Not built: it changes stored totals for a club and needs a decision on which card wins per match.

`ops/diagnostics/season_sources_by_player.sql` (read only) shows, per season, the source rows behind a player's totals, flags `DOUBLE`, and lists the typed games that share a date with an unpaired synced game. Run it for the six players before changing anything.

### CORRECTION (2 Nov 2026, from the live read of Baker): the doubled seasons are `import` plus `manual_game`, not PlayHQ plus typed

Running `season_sources_by_player.sql` on the box for Ken Baker showed the 2018/19 to 2022/23 seasons are `import` rows (the `import_effective_deltas` branch, fed by `imported_stats`, the BetterImport season/grade totals) beside `manual_game` rows holding the SAME figures, grade by grade (2022/23: 3 games 78 runs and 4 games 96 runs, in both). There is no `api` row for those seasons and section 3 found no unpaired PlayHQ twin for any typed game. The PlayHQ-twin explanation above holds only for 2023/24 onward, where `api` plus a few typed games is correct (Baker 2024/25: PlayHQ 8 games plus 2 typed = the club's 10 and 234 runs) and the script's `DOUBLE` flag is a false positive.

The older extra games with no detail are `import` rows carrying games only (2012/13: 3 games, 0 innings; 2013/14: 1 game, 0 innings) beside the typed games.

Cause in code: `import_reconcile` derives the import's remainder by subtracting only Cricket Australia's figures (`fetch_gr_by_player`, `fetch_gr_by_player_for_grade`: `player_season_stats` and `player_season_grade_stats`). A club's typed games are never treated as already provided, so a season-totals sheet and typed games of the same player-seasons add. Rule 21's "disjoint" assumption (the import's rollup counts the file's matches, the views count the rest) does not hold when the club types the same matches. Section 4 of the script showed 20 games-CSV imports, 34 typed and 51 edits, so the typed games are not the doubled copy; the second copy is a stats import. The audit entries do not name which stats batches exist: read `import_batches`.

The best-bowling fix and the same-date warning in v9.138.0 stand; neither addresses this.


## v9.138.1: a season-totals import subtracts the club's typed games (Hamilton)

- Cause and the live read: see the CORRECTION above. Live read of Hamilton (2 Nov 2026): one committed batch, `hamilton_import_pre_online.csv` (389 rows, season granularity, committed 17 Aug, before the games were typed from 16 Sep). Per season, how much of the batch other sources already hold: 2010/11, 2012/13, 2015/16, 2016/17 and 2018/19 to 2022/23 fully covered (0 games only the import holds); 2011/12 12 games (7 import-only player-seasons, 4 short), 2013/14 21 games (15 import-only, 6 short), 2017/18 1 game. So 34 games across 23 player-seasons are held by the sheet alone. An undo of the batch would lose them, and `/undo` DELETES the batch's `imported_stats` rows (the only way back is re-uploading the file), so it was not recommended.
- Fix: `import_reconcile.fetch_typed_by_player` reads `source = 'manual_game'` of `v_effective_player_season_stats` (never the import's own deltas, so no circle; a game paired to a synced twin already counts from the twin) and `with_typed` folds it into what is already held, in `reconcile_imported_totals` and in the preview (`routers/imports._resolve`), which must make the same call (rule 25). Only seasons the sheet itself names count (same-year rows included, as for CA), so games typed in other seasons never eat into the residual. A season the typed games hold is covered: the sheet's row for it is dropped and any shortfall stays in the career residual (`club - held - emitted`), exactly as for a season CA holds. A season nobody typed is untouched, so a games-only line is kept.
- Not done on purpose: grade-scoped sheets (one grade label) are left alone, because a season's typed games span grades and cannot be compared to one grade; and a shortfall is subtracted from the career total, so a player with a large online record absorbs it (the same weakness CA coverage already has; the through-season cut-off is the lever).
- `_refresh_import_deltas` (manual_entries, called from `_recompute_milestones`, i.e. after every create, edit, delete, import and undo of a game) rebuilds a club's import deltas, so typing games after an import is right at once and not at the next sync. Never raises; no-op for a club with no import.
- Checks: `verify_import_typed_games.py` (15, real Postgres, shipped `reconcile_imported_totals` and `_refresh_import_deltas` over `superseded_ddl.STATEMENTS`). Control on the previous code fails 8 and does not crash: FULL reads 14 games and 348 runs (Hamilton's exact double), SHORT reads 4 games where there are 3, the refresh and `with_typed` are absent. `verify_import_team_labels` (17) needed its harness to build the views now that the reconciler reads one. `verify_import_through_season` 57, `verify_import_player_link` 52, `verify_manual_game_roles` 57, `verify_admin_games_imported` 19, `verify_best_bowling_figures` 15. `verify_manual_games_import` and `verify_import_bad_cells` fail identically on the previous code (their harness lacks `season_aliases` and `games.innings_totals`; run them on their own database).
- Not verified: the preview route itself (`routers/imports._resolve`) was not driven end to end, only the helpers it shares with the commit; Hamilton's live totals after deploy; other clubs that hold both a season sheet and typed games for the same seasons will change when they next reconcile, and that is the intent but has not been looked at club by club.
- After deploy, for Hamilton (org `efb7cc9a-4a33-4ac6-aa8a-b21d33c01ce1`): `cd /srv/docker && COMPOSE_PROJECT_NAME=bltbox_docker_app docker compose exec -T -e PYTHONPATH=/app betterstats-backend python -m app.scripts.reconcile_imports efb7cc9a-4a33-4ac6-aa8a-b21d33c01ce1` (compose from `/srv/docker`, never bare `docker exec`, never `-f`), then re-run `ops/diagnostics/season_sources_by_player.sql` and compare the eight players with the club's sheet. `scripts/diagnose_reconcile.py` still reads GR only.


## v9.139.0: a chosen club card moves every total (the PlayHQ-error path), one-entry best bowling, the sheet-only games list

- Asked for after the Hamilton review: a club-facing way to correct a PlayHQ error where "all totals must acknowledge this override". Card review already let a club type the right card, link it and choose it (`card_review_actions.set_choice`), and every PER-MATCH read followed. Season and career totals did not: Cricket Australia's season total (`api`) has no per-match granularity, so it kept counting PlayHQ's card unless the season was re-sourced (`seasons.import_authoritative`), which only an overwrite CSV import sets. This closes the "two gaps" noted in the correction above (a club-facing path now exists).
- Fix, derived on read and never stored: `v_club_sourced_seasons` (in `services/superseded_ddl.py`) is the seasons that are `import_authoritative` OR hold a paired match a person chose the club's card for (`superseded_by_game_id IS NOT NULL AND pair_prefers_import AND review_choice IS NOT NULL`). The four places that read the flag (the `api` branch, the `manual_game` branch's `counts_here`, both `auth_games` arms) read the view instead. So a season counts match by match as soon as one such choice exists in it, and goes back to CA's total the moment the last is undone, unlinked or deleted: nothing to tidy, nothing to drift. Partial index `ix_manual_games_chosen_pair` keeps the test an index lookup; the DOWNGRADE drops both before the columns. No migration (the lifespan re-applies the module; precedent 5c154c2).
- Deliberately NOT changed: an automatic pair nobody decided (`review_choice` NULL: a CricketStatz match completing a PlayHQ one, an overwrite import in a season that is not re-sourced) keeps the rule the views always had, so no other club's numbers move unless a person made a choice in Card review. Checked in `verify_card_choice_totals.py` (Zed).
- What the club sees: `season_basis` on the choice and undo responses, and the compare page says "Summer 2025/26 totals now count each match from its own scorecard" after a choice, and says so again after an undo that puts it back. The two choice cards and the note under them say profiles, the leaderboard and records follow.
- Known cost, said to the club: a season counted match by match no longer reads CA's season summary, so a player named on PlayHQ's team sheet but absent from the club's typed card loses that match when the club's card is chosen (the combined "club numbers with CA detail" choice and `club_richer` exist for that). Not benchmarked at production scale: the view test is an EXISTS on a partial index, `verify_records_timing` and `verify_club_pss_and_jit` pass.
- One-entry best bowling: the Adjustments form has one box, "Best bowling (wickets/runs, e.g. 4/13)". `_AggregateFields` reads the wickets off the figures (figures win over a stale wickets box), the season-adjustment CSV import does the same, and the view's `manual_aggregate` and `manual_career` branches read the wickets off valid figures so rows the old form saved with figures and no wickets still print (without this the v9.138.0 career guard dropped them). A row saved as a bare wicket count shows a note on edit and is NOT wiped by saving untouched (an absent entry is not a clear); "or remove it" clears it.
- The sheet-only games: `ops/diagnostics/import_only_games.sql` (read only, `psql -q`, CSV with a blank "Keep? (Y/N)" column and the sheet row ids) lists what a season-totals sheet still adds after the v9.138.1 reconcile. `python -m app.scripts.drop_import_rows <org> --csv marked.csv [--apply --expect N --by name] | --restore AUDIT_ID` removes the rows marked N, with the whole rows in one `audit_logs` entry and an exact restore. Run it after `reconcile_imports` on the new code so the list and the totals agree.
- Checks: `verify_card_choice_totals.py` 29 (control on the previous code fails 12: Baker keeps the wicket on the season total AND on Most career wickets, Spencer never gets it, the totals disagree with the match rows), `verify_adjustment_best_figures.py` 13 (control fails 8), `verify_drop_import_rows.py` 20 (the script is new, so no earlier behaviour to compare), browser: `verify_adjustment_best_bowling_browser.mjs` 15 (control fails on the missing single box), `verify_card_review_browser.mjs` 70 (control fails the two new wording checks), `verify_manual_same_day_browser.mjs` 28. Neighbours unchanged: card review 116 and 243, club pss 31, season fold 65, called off 32, through-season 57, player link 52, team labels 17, game roles 57, admin games imported 19, stats by competition 136, records timing 47, manual game check 36. `verify_cricketstatz_import` fails 2 to 3 checks on the previous commit as well (state dependent), `verify_shared_fixture_stats` fails one on the previous commit as well.
- Not verified: Hamilton's live totals; the Card review screens end to end against a real backend (stubbed network layer only); a club with a very large history on the new view.


## v9.139.3.1: the leftover of a stats import is settled season by season (Hamilton)

- Asked after the live read of Hamilton: "make the leftover calculation work season by season". Two defects of the v9.138.1 rule showed in the club's numbers. The leftover (`club - held - emitted`) was pooled over the whole career, so (1) a season where the typed games held MORE than the sheet cancelled a season where they held less (Forsyth: five games typed against the sheet's four in 2012/13 hid his missing 2013/14 game, and he was the one player of six with a 1-game gap absent from the "Prior seasons" list), and (2) a player with a long Cricket Australia record absorbed a shortfall whole (Barker 2020/21: sheet 149 runs and 4 wickets, typed 146 and 3, nothing shown). Both are the weakness recorded as "not done on purpose" under v9.138.1; this removes it for typed seasons.
- Fix (`services/import_reconcile.settle_typed`, `summarize_typed`): a season the club typed games for is decided on its own. The sheet's row for it is replaced by what the sheet holds BEYOND that season's games, per figure, never below zero (`shortfall`), kept on that season with no grade (a team-labelled sheet cannot be split by team against games). That season is then removed from the club total and from the seasons still reconciled against Cricket Australia, so nothing is counted under two rules and nothing reaches the career-wide leftover. A year held under two season rows is one season (`covered_by_year`'s widening). Seasons nobody typed games for are untouched: the original rule, exactly. Commit (`reconcile_imported_totals`) and preview (`routers/imports._resolve`) both call it (rule 25).
- Never part of a shortfall (`SHORTFALL_METRICS` leaves them out): balls faced, fours, sixes, wides, no-balls, keeper catches. A typed game often leaves them unrecorded (NULL, which reads as 0), so a sheet that carries them would always look "more" and add detail that duplicates nothing.
- Behaviour to know: per season, per figure, the result is the LARGER of the sheet and the typed games. A season total can exceed what the typed scorecards add up to when the sheet held more, and a deliberate downward correction typed over a wrong sheet figure is resurrected by the sheet. The fix for that is to remove the sheet row (`drop_import_rows`), not a rule. The sheet-only games CSV (`import_only_games.sql`) still lists games only; figure-only gaps (Crawford's overs and wickets) now sit on their season and show in `season_sources_by_player.sql`, not as a "Prior seasons" row.
- Checks: `verify_import_typed_games.py` 25 (control on the pooled rule fails 6: POOL reads 7 games where there are 8, HQ reads 12 where there are 13, and the new helpers are absent). Neighbours: team labels 17, through-season 57, player link 52, drop import rows 20, card choice totals 29, adjustment figures 13, best bowling 15, card review 116, club pss 31, season fold 65, game roles 57, admin games imported 19, records timing 47, manual game check 36.
- Not verified: Hamilton's live figures after the change; the preview route end to end (the helpers it shares are checked, the route is not driven). After deploy re-run `reconcile_imports` for Hamilton and the sources diagnostic.


## Follow-up to v9.139.3.1: "which is right, the sheet or the cards?" list (Hamilton, 3 Nov 2026)

- After the season-by-season settle, 29 of 67 sampled player-seasons still differed from the club's own sheet; 12 of them are typed scorecards disagreeing with the club's spreadsheet, and about 25 players carry small sheet-only adjustments on a season (a run or a wicket). Only the club knows which side is right, so it gets a list.
- `ops/diagnostics/sheet_vs_cards_decide.sql` (read only, `psql -q`, CSV): one row per player and season where the sheet and the typed cards differ on games, innings, runs, overs or wickets, both sides shown, "Figures that differ", a blank "Which is right? (Cards or Sheet)" column and the sheet row ids. A season where the sheet has MORE GAMES than the cards is left out on purpose: it is on the sheet-only games list, so the club never answers one question twice.
- `app.scripts.drop_import_rows --csv` now reads either list. "Cards" removes the sheet's rows for that player and season (the season then shows the cards alone); "Sheet" and blank remove nothing, because a scorecard the sheet disagrees with is the club's to correct in Manual Games and the season already shows the sheet's larger figure meanwhile. A mark that is not Cards or Sheet (or, on the first list, Y or N) is refused with the line number. Same audit entry and exact `--restore` as before.
- Checks: `verify_drop_import_rows.py` 36 (control with the previous script fails 7, all of the decision flow). The seed needs `bowling_balls` on the sheet row, as a real import records it: the reconciler works from balls, not overs.
- Not run live. Release note: tooling only, no user-facing change, so no changelog file.
- First live run (3 Nov): 132 rows, too many. Older seasons' sheet lines are GAMES ONLY (no innings, runs, overs or wickets), and the cards holding those figures is not a disagreement, so the club was being asked about figures the sheet never held. A figure now counts only when the sheet has figures of that kind for the season: batting (innings, runs) when the sheet has innings or runs, bowling (overs, wickets) when it has overs or wickets. Games are always compared. `verify_drop_import_rows.py` 38 (control with the first query fails the two new checks).

## Upload Scorecard: Add bowler (v9.143.9.2, Nov 2026)

- Reported off a 1978 Sunbury U16 card (SCC U16 78-79). The scorer ran out of the eight bowling analysis rows and wrote the 9th and 10th bowlers (Nikolic, McWilliam) in the unused columns of the grid beside the first two rows. The review screen on `AdminScorecardUpload.jsx` could edit the bowlers the reader found but had no control to add or remove a row, so those two could not be imported. The whole bowling table was also hidden when the reader found no bowlers, so an empty innings had nothing to add to.
- Fix is front end only: `addBowler` and `removeBowler` beside `editRow`, a `+ Add bowler` button (`data-testid="add-bowler-<innings index>"`) under every innings' bowling block, a cross per row, and a "No bowlers were read for this innings." line. A new row carries `player_id: ''` only on the opposition's innings (our bowlers), the same shape `runExtract` gives a read row, so `buildPayload` still skips a row with no player and the existing unmatched warning counts it.
- Not done: the reader prompt (`scorecard_ocr._SYSTEM`) does not yet tell the model that extra bowlers can sit in the unused part of the analysis grid. Any prompt change must be run through `scorecard_eval` before and after (needs a key and the case set), so it was left alone. Add-a-batter has the same gap and is not built.
- Trap met while building it: an `sr-only` span inside a table header cell added 13 px of sideways page scroll at 390 px, because an absolutely positioned child escapes the `overflow-x-auto` wrapper. Use `aria-label` on an empty `th`.
- Checks: `frontend/verification/verify_scorecard_add_bowler_browser.mjs` (23, Chromium, API stubbed; asserts the POST body's `bowling_spells`; control on the previous commit fails 15, first being "found 0" add buttons). Needs `PW_CHROMIUM` set to the installed Chromium when the project's Playwright version differs from the one on the box.

## v9.146.0: Named but did not play, marked on the exact game (18 Nov 2026)

Reported by Piara Waters: Roy Marsh read 297 games against Play Cricket's 295. Cricket Australia's own match feed lists 19 games for him in 2014/15 and counts 18; the odd one out is East Fremantle v Piara Waters, 5th Grade, 7 March 2015, a two-day game where he is on the team sheet with nothing recorded. 2017/18 is the same (Cannington Tigers, One Day D, 17 March 2018). The app's 12th-man check (`reserve_players`) only judges a player listed 12th or lower, so a player listed inside the XI who did nothing cannot be told from one who did not bat, bowl or take a catch. The club tried to edit the team list on a final to take a 12th and 13th man out, could not (a synced team list is re-read on every sync), and asked to pick the exact game instead of typing a -1.

- Decisions (Jack, 18 Nov 2026): mark from both the match page and the player's Adjustments screen; pick a reason and keep the player on the team list; block a player with any line on the card; add a review list that suggests games and changes nothing on its own.
- Storage: `game_exclusions` (club, game, player, reason, note, `prior_is_reserve`, `swapped_adjustment_id`, who and when; unique per club, game and player; FK to `players` and `organisations`, none to `games`). `game_check_dismissals` for Keep as played. One DDL list (`services/game_exclusion_ddl.py`) for Alembic 391 and the lifespan.
- How it counts: the mark writes `is_reserve` TRUE. Nothing else changed in the readers: `appearance_counts_as_match`, the season view's `LEAST(R, CA - N)` (the marked game joins R, so CA's total loses it only as far as CA counted it), the grid's `uncounted` map (so the header follows), fantasy and player cards all read that flag. Measured on a real Postgres: Roy's shape reads 19 in the header, season table, grid and batting board before, 18 in all four after.
- Survives a resync: sync deletes and re-stores appearances with the app's own judgement, so `game_exclusions.reapply(game_id)` runs after the appearances are written (savepoint, never raises). The last lifespan statement re-applies every mark on boot. `withdrawn_appearances` (its "back on the sheet" clear) and `backfill_reserve_flags --restore` skip a marked row. A merge carries both tables (`merge_carry.CARRIED`) and re-applies for the keeper.
- Undo: logged in `manual_edit_logs` with `target_table` `game_exclusions` (create for a mark, delete for a removal, full snapshot in `before_json`). `undo_edit` takes a mark off, or marks it again (`game_exclusions.restore`, refused if the player has since got a line or is already marked).
- The -1 swap: `adjustments_to_swap` lists the player's season adjustments with `games_played` below zero in the game's season (matched by year and kind, never by grade id, because a shared fixture's grade row can be the other club's). The dialog picks the first by default. Mark adds one to it; taking the mark off takes one back off.
- Public: `GET /games/{id}/not-played` (no login, privacy-hidden players left out) feeds a line under the scorecard: "Named but did not play: Marsh, Roy (12th man)". The scorecard route itself is untouched.
- Games to Check counts per player and season (year and kind) the games that count (a row, or named and not called off and not a reserve) against CA's raw `player_season_stats.matches`, and lists the named-only counted games where ours is higher. Capped at 500 a load.
- Found on the way and left for separate tasks: `verify_washout_grid.py` fails 9 of 11 on main (its fixture seeds the abandoned games with a score, which `abandoned_without_play_sql` now counts as played); a grade-less -1 season adjustment does not lower the header of a player CA has per-grade rows for (the grid ignores it and the header is raised to the grid). The verification seeds a grade-specific -1 for that reason.
- Checks: `backend/verification/verify_game_exclusions.py` (32 on a real Postgres through the shipped routes, views and undo; control on the previous commit: 3 pass, 3 fail, the feature reported absent rather than crashing), `frontend/verification/verify_game_exclusions_browser.mjs` (29 in Chromium with the API stubbed: the request on the wire for mark, unmark, swap and dismiss, a server refusal shown, the public note, 390 px; control on the previous build: 10 pass, 19 fail). Route access audit passes with the pinned FastAPI 0.111.

### v9.146.0 follow-up: extras on big team sheets, and the Premiers 12th and 13th Man (18 Nov 2026)

Piara Waters, after fixing 7 or 8 by hand: old team sheets named sub fielders as extras whenever they turned up, and finals allow a non-qualified sub fielder or two, and all of them count as games played. They could not find them without opening each match, and asked for 12th and 13th Man buttons like the Premiers squad editor's.

- Why the first build missed them: `reserve_players` only flags a name OFF the batting card, and older extras are listed "Did not bat" (Roy Marsh at East Fremantle is), so they are ON_CARD_DNB. `suggestions` compares with CA's season total, and CA counts these extras about as often as not, so most never show there either.
- Team sheets with more than 11 names (`game_exclusions.big_sheets`, `GET /club-admin/game-exclusions/sheets`, `POST .../sheets/check`): any club side with more than 11 still counted named at least one extra. Per (game, `team_name`) so a fixture between two of the club's teams is two sheets. A sheet drops off once 11 or fewer count; CHECKED writes `game_sheet_checks` (migration 391, added before 391 shipped). The screen expands a sheet into its team list (`/games/{id}/team-list` filtered by `team_name`, now on each row) with the same Didn't play button. Newest 200 a load.
- Premiers squad: `edit_squad` takes `user_id`; after any 12th Man or 13th Man change or a removal it reads the player's roles left on the card and calls `premiers_role_set` (mark with `source` `premiers`, reason twelfth_man or thirteenth_man, audited) or `premiers_role_cleared` (removes only a `premiers` mark, so a mark made on the match page stands). Never stops the honour: a failure is logged and the reply says games played could not be updated. The route recomputes milestones when it changed and returns `games_played {changed, message}`, which the editor shows. A manual (uploaded) grand final is not a synced game, so the reply says games played were not changed.
- Sub fielders who took a catch: Jack first picked "allow, keep the catch", but about 17 games-played queries across ~40 files union `fielding_stats` as proof of a match. Put back to him with the cost; he chose to drop the catch with the game, which is also the "c sub" convention. Built in one place: the synced branch of `v_effective_fielding_stats` leaves out a row whose player the club marked for that game (`superseded_ddl._NOT_A_SUB`), so every reader of the view follows (appearance predicate, grid `uncounted`, boards, StatLab, held top-up, per-game fielding totals). Raw-table readers changed to match: the season view's `unplayed`, reserve R and held N, `fees._stat_line_appearances`, and `game_exclusions`' own `suggestions` and `big_sheets`. Status `fielded` (fielding only) can be marked; `played` now means batted or bowled. The stored catch and the live scorecard are untouched. Caveat: an unscoped profile's fielding header still reads CA's season catches, which include a sub's catch where CA counted it. `superseded_ddl.STATEMENTS` now creates `game_exclusions` first, because migrations 287 to 389 replay that list before 391 exists. Left alone: `sync`'s missing-season aggregate (raw tables, already ignores `is_reserve`) and the voting lists (any named player is on them). `verify_game_exclusions.py` section 11 (10 checks; the control on e868339 fails 3). Regression runs: verify_called_off_games 32, verify_board_games_match_profile 66, verify_merge_carry 31 all pass; verify_reserve_players fails the same 2 on main as here (stale washout fixture, queued with verify_washout_grid).
- Checks: `verify_game_exclusions.py` 45 (sections 9 and 10 new; control on f7f75c8 fails exactly those two as absent), `verify_game_exclusions_browser.mjs` 36, `verify_premierships_auto_browser.mjs` 72 (two new checks on the note).

## v9.149.1: An ordinary career import is the career as at its upload (23 Nov 2026)

Reported by Kalamunda: Brian Smith (249) and Ben Rowcroft (298) were one game behind the club's own count, and their games had stopped going up each week while runs and wickets kept moving. The club had been adding +1 by hand after each round (`manual_career_adjustments`: Smith -60 on 27 Oct, -59 on 9 Nov, -58 on 15 Nov; Rowcroft 0 to 1 on 9 Nov) and had not yet caught up with 21 Nov.

- What we checked first: this season's games were all held and counted (CA's own Matches tab for Smith lists the same five One Day Grade 1 games), and every synced season agreed with the profile (`diagnose_games_played`). The gap sat in the season-less block: Smith 63 = import 64 (the cut-off "Century of Cricket" book) + import 57 + career adjustment -58; Rowcroft 53 = 37 + 15 + 1.
- Cause: the 57 and 15 rows are the residual of the club's EARLIER ordinary career import (the two-import overlap an earlier entry above calls an accepted cost). `reconcile_imported_totals` runs at the end of every sync and set that residual to `sheet - whole online career`. Each synced game added one to the online side and took one off the residual, so the games total sat on the sheet's figure. Runs moved because both players' online runs were already above the sheet's, so the runs residual was 0 (the rows read 0 runs).
- Fix: `import_reconcile.seasons_after_upload(session, org, uploaded_at)` lists the club's own season rows the sheet cannot hold: the club's first game in that (year, kind) is on or after the upload day (games under any club's season row of the same year and kind count, because a shared fixture sits under whichever club synced first), or, for a season with no club games at all, its year is the upload year or later. `fetch_gr_by_player(exclude_season_ids=)` leaves those out of `totals` and keeps them in `season_ids` (the same split as the cut-off). The reconciler groups ungraded ordinary players by the day of their latest batch's `committed_at` (else `created_at`). The preview (`_resolve`) passes today, so preview and commit agree.
- Limits, said rather than guessed: a sheet uploaded mid-season counts that season as inside, so the rest of that season is still absorbed (the online season totals have no per-game dates to split on). A sheet with one grade label is still reconciled against that grade's whole coverage. A batch with no dates keeps the old comparison.
- Effect at deploy: the next sync re-reconciles every club. A player whose ordinary sheet held more games than online gains the games played since the upload. Kalamunda's +1 adjustments then count those games twice. They are the club's own entries, so the club resets them (Smith back to -60, Rowcroft back to 0); code does not touch them.
- Checks: `backend/verification/verify_import_snapshot_season.py` (26, real Postgres, shipped `resolve` and `commit`, the reconciler after each round, read back through `get_career_batting` and `raise_games_to_grid_total`). Control on the previous commit fails 13: games stuck on 200 for four rounds while runs rise, residual 172 to 169, and the split reported absent. `verify_import_through_season` (57), `verify_import_team_labels` (17), `verify_junior_residual_scope` (26), `verify_short_form_match` (39), `verify_import_player_link` (52) and `scripts/verify_import_reconcile.py` still pass. `verify_import_bad_cells` and `verify_drop_import_rows` crash identically on the previous commit (harness drift: `innings_totals` missing, an empty list), not this change.

## Reversing the import-player joins in one go (Nov 2026)

Payneham confirmed one of the 85 single-match joins `link_import_players` made (Ashwood, MS into Malcolm Ashwood, 160 games) and asked for the rest to be reversed so the club can judge them one at a time, along with Williams, Eckermann, Darrington, Abbasov and Baltutis, whose date spans (1950 to 2012, 1972 to 2015, 1989 to 2015) suggested one record covered two people. `undo_player_merge` reverses a merge by log id, which is no use for 80 of them, so `app.scripts.undo_import_player_merges <org> [--keep "A|B"] [--only "A|B"] [--report PATH] [--apply]` finds them. It selects live `merge_logs` rows whose removed player has an `auto_merge_import_player` audit entry (so a merge a person made in Merge Players is never touched), prints each with its games and date span, and runs the shipped undo newest first, so two joins into one player (Williams, BL and BM into Williams, B) come apart in order. Dry run by default; `--report` writes the CSV the club reviews from. It does not write `merge_pair_ignores`: that table hides the pair from the Merge Players suggestions, which is where the club will want to find it again, so a re-run of `link_import_players` needs `--skip` instead and the script prints the string. `verify_undo_import_player_merges.py` is 27 checks; MUTATE=keep and MUTATE=audit each fail 5.

Correction to the above, found on Payneham's first dry run (Nov 2026): the script selected 996 joins, not the 20 the club had reviewed, and printed "0 game(s)" for every one. A club that has run `link_import_players` three times holds about 1,000 live joins (ids 8196 to 9172 from the first two runs, 9357 to 9376 from the third, which is the table the club saw), so "every join" is the wrong default; and an import player's games are the club's own scorecards, recorded in the merge log as `carried_row_ids`, not synced appearances, so `undo_player_merge.describe` reports none. The script now counts games and their date span from the carried `manual_batting_innings`, `manual_bowling_spells` and `manual_fielding_stats` rows (`footprint`), and an `--apply` without `--only`, `--from-id` or `--all` is refused (exit 2). `--from-id N [--to-id M]` selects a run by log id. `--find "Williams|Eckermann"` lists live merges by name whoever made them, because a name merged by hand or by another script (Williams, Eckermann) has no `auto_merge_import_player` entry and is not in the join selection; those are undone with `undo_player_merge <org> <log-id>`. `verify_undo_import_player_merges.py` is 38 checks built on manual scorecard rows; MUTATE=keep, audit, games and scope fail 5, 6, 4 and 7. The first suite only used synced appearances, which is why it passed while the real run printed zeros: build a fixture in the shape of the real data.

Report by id, and a list of empty games (Nov 2026): the CSV a run of `undo_import_player_merges` writes sits inside the container and goes when it is redeployed, and covers only the merges in that run, so `--report-ids 9357-9376,9393-9395 --report PATH` rebuilds the club's review spreadsheet from merge-log ids, reversed and live merges alike ("Still merged" or "Reversed <date>"), and changes nothing. `app.scripts.list_empty_games <org> [--report PATH]` lists a club's past games with nothing recorded and at least one of its players named, and whether each sat in a season the club loaded itself, which is the answer to "why did my matches drop" after v9.167.4. `verify_undo_import_player_merges.py` is 52 checks (MUTATE=report fails 1), `verify_season_total_empty_games.py` is 14 (MUTATE=list fails 4).

## A season sheet naming one team is settled against the typed games (v9.169.2.2, Dec 2026)

Reported (Payneham, 2000/01): the leading run scorer's profile read 20 matches against 12 on his scorecards, with the Player Games page flagging "profile is higher by 8". Chris Underwood read 26, Geoff Wilson 28, six more players the same.

- **Cause.** The club had one sheet, `2000 1XI.csv` (19 rows, 18 players, every row labelled `1XI`), committed 25 Aug 2026, and typed the CSFW games in afterwards. `reconcile_imported_totals` settles a sheet against the club's typed games (`settle_typed`) only when `grade is None`, a whole-book sheet (two or more labels, or a cut-off year). A one-label sheet is compared with Cricket Australia's record for a grade of exactly that name; `1XI` is no grade's name (the club's is `1st XI`) and CA holds nothing for 2000/01, so the sheet counted in full on top of the scorecards. James Stagg's row (8 games, 124 runs, 2 wickets) was exactly his eight 1st XI scorecards.
- **Data repair first (no deploy).** `season_sources_by_player.sql` is club-wide through the view and did not finish; the per-player reads are `diagnose_games_played`, then `imported_stats` and `import_effective_deltas` by player id. Eight sheet rows were identical to the cards (Barber, Oung, Stagg, Underwood, Vincent, Wilton, Zachat, and Wilson's 13-game row 68142) and were removed with `drop_import_rows --ids` (audit entry, `--restore`). Left in place: Wilson's 2-game row 68143 (not on his cards) and ten surname-only players with no scorecards, whose sheet row is the only record.
- **Code.** `import_reconcile.typed_for_label` picks the typed games a one-label sheet is settled against: a label that is one of the club's grades (`known_grade_keys`, `grade_labels.grade_key` over name and rename) reads that grade's games only; a label that names no grade reads the season's games in every grade, as a whole-book sheet does. `fetch_typed_by_player(by_grade=True)` keeps grades apart. The commit and the import preview (`routers/imports._resolve`, now `summarize_typed`) both call it, so they cannot disagree. What the sheet holds beyond the games keeps the sheet's label, so it still shows under a grade filter.
- **Proof.** `verify_import_labelled_typed_games.py` 20 of 20 on a real Postgres: a `1XI` sheet over 8 first XI plus 4 second XI games reads 12 not 20; a surplus of 2 games stays and keeps its label; a sheet row nobody typed a game for stays; games typed in another season never absorb it; a `1st XI` label is not netted off 2nd XI games. The previous code fails 9 (20 games where there are 12, 28 where there are 15). Neighbouring suites unchanged: `verify_import_typed_games` 25, `verify_import_team_labels` 17, `verify_import_snapshot_season` 26, `verify_import_through_season` 57, `verify_drop_import_rows` 38, `verify_short_form_match` 39, `verify_milestone_figures` 81.
- **Limit.** An unknown label is compared with every grade of the season, so a 1st XI game the club never typed reads as covered when its 2nd XI games hold the same figures. `diagnose_reconcile` still prints a single group against Cricket Australia only; it does not show the typed settle.

## Paste a match link on Captains and Venues (v9.170.11, Dec 2026)

- **Ask.** On the Captains page and the Venues "Games with no ground" and "Games with a ground" tabs, paste a play.cricket.com.au, PlayHQ or BetterCricket match link and edit that game, without scrolling a list of a club's whole history.
- **Backend.** `GET /admin/match-lookup?link=&purpose=captain|venue` (`MANAGE_MERGES`) in `routers/admin.py`. `social_match_lookup.parse_reference` reads the box. A GUID is looked up in `v_effective_games` under `_CLUB_GAME` (so a shared fixture the other club synced first is found). Captains return a row built by `_captain_rows(db, org, game_id)`, the same builder the list uses, now with `card_captain`. Venues return `_venue_row` with `card_venue`. A game that is not the club's and an id we do not hold get different messages. A PlayHQ code is a different id namespace (data-sources guide rule 5), so `_playhq_choices` lists the club's games whose raw or renamed grade slug matches the link's grade slug (exact first, then prefix either way) and whose season `year` is any 4-digit year in the season slug, newest first, up to 60. It makes no call to Cricket Australia or PlayHQ, so it works for old seasons, unlike the Post Designer's live lookup.
- **Frontend.** `components/admin/MatchLinkFinder.jsx` holds the box, the PlayHQ pick-list and the refusal note; each screen draws the found game with its own cell (`CaptainCell`, `GroundCell`) and the finder looks the game up again after a save. A card that names a captain or ground is shown as a note, since the set route refuses it on purpose. The Venues datalist moved up to `VenuesPage` so the found row's ground box has it even when the list is empty.
- **Proof.** `verify_match_link_lookup.py` 23 of 23 on a real Postgres through the route body (control on the previous commit fails all 23, reported). `verify_captain_fills.py` still 31 after the list refactor. `verify_match_link_finder_browser.mjs` 23 (link and purpose on the wire, save then re-lookup, card captain and card ground shown read-only, PlayHQ pick-list, refusal, tabs, 390px); `verify_admin_venues_browser.mjs` 36 and `verify_admin_captains_browser.mjs` 17 unchanged. The browser run caught a `knownNames` placed in the wrong component that blanked the Venues page.

## Correcting who played in PlayHQ games: export to the import CSV (Dec 2026)

Reported (Payneham): Amy Freeman played several PlayHQ games under her father Peter's registration, so Peter holds her batting, bowling and fielding. A merge would take Peter's own career with it, and a database patch is undone by the next sync (`participant_relink.repair_stored_game` re-attaches any player a team sheet names who has no appearance in the game; a Full Rebuild re-stores the game).

- **The route that needs no new mechanism.** An overwrite import of a club card for a PlayHQ game supersedes it (`superseded_by_game_id`, `pair_prefers_import`, `pairing_locked`) and the club's hand-entered work is never overwritten by sync, so the swap survives syncs and rebuilds. Choosing a club card by any route (the overwrite import or Card review) also puts the SEASON on a count-by-scorecard basis (`v_club_sourced_seasons`: `import_authoritative`, or any chosen club card in the season), derived on read and undone with the card. For other players that changes nothing in a season already counted that way; check `SELECT s.name, s.import_authoritative, EXISTS (SELECT 1 FROM v_club_sourced_seasons v WHERE v.season_id = s.id) FROM seasons s WHERE ...` first. Payneham's 2020/21 and 2021/22 were both true. With the season already counted from scorecards no season adjustment is needed or wanted (it would double count).
- **The tool.** `python -m app.scripts.export_games_to_import_csv find|games|export <club> ...` (read only). `find` lists a club's players with ids, `games <player-id> [--from --to]` lists a player's synced games with ids, `export <game-id>... --out FILE` writes the importer's own 59 columns (`GAME_CSV_COLUMNS`) for every club player in each game. The club renames the rows that are not who they say and imports with the overwrite setting. The whole side is exported because a club card replaces the whole PlayHQ card: a card with only one player's row hides every teammate's lines from the match (shown by the suite).
- **What carries across:** batting (balls, fours, sixes, caught-behind), bowling (wides, no balls), fielding, captain and keeper, our innings total and sundries, the opposition's total, wickets and sundries, and our batters' fall of wickets (the import derives partnerships). A named player with nothing recorded is written did-not-bat so the match still counts. The 12th man is left out. Bowling order, partnerships and the opposition's batters are not exported.
- **Proof.** `verify_export_games_to_import_csv.py` 34 of 34 on a real Postgres: the file imports; unchanged it reproduces every player's lines and every player's season Matches; renamed, Amy holds Peter's lines and Peter none while teammates are unchanged; Peter stays out after the PlayHQ game is stored again; undoing the import restores the PlayHQ cards and the season flag; the exporter changes no table; `find` and `games` return the ids. The control (exporter absent) fails every check. The suite's log shows a "Premierships reconcile failed ... club_match_tags" line: a lifespan-only table the harness does not create, swallowed by the follow-up, not a failure.
- **Limits.** The importer pairs on date and opposition and ignores the grade (rule 37), so check each pairing when a club played two grades against one side on one day. A club card usually holds less than PlayHQ's (balls, who took each wicket); `restore_import_detail` and `enrich_import_balls` copy some back, untested for a renamed player.

### v9.172.3.1: overwrite import over a PlayHQ game that already has the club's paired card (Dec 2026)

- **Report.** Payneham, 7 Nov 2020 and 4 Dec 2021 (Under 16, Amy Freeman under her father's registration). A person had chosen the CA scorecard in Card review (`review_choice` 'ca', `pair_prefers_import` false), so the PlayHQ game showed. Importing Amy's corrected card with overwrite failed with "Nothing imported - every game had a row that failed". The two earlier swaps (Gepps Cross, Walkerville 2022) worked because those games had no paired CSFW card.
- **Cause.** `uq_manual_games_superseded_by_game` allows one card per synced game. The duplicate index reads `v_effective_games`, where the shown PlayHQ game is the match, so the import took the "supersede a synced game" path and tried to pair a SECOND card to it. The IntegrityError was swallowed per game and the 422 did not name it. Reproduced on a real Postgres with the exact message before touching code.
- **Fix** (`routers/manual_entries._write_games`). With overwrite on, a synced duplicate that already has a card of THIS club paired to it is handled as an overwrite of that card: snapshot for undo, delete, write the sheet's version, inherit the pair with `pair_prefers_import` true and the lock kept. The season is marked `import_authoritative`, because the chosen card's `review_choice` no longer holds it. A card of another club on a shared fixture is never replaced; the game errors with a readable line. The 422 now carries the first game's error.
- **Proof.** `verify_import_over_paired_card.py` 20 of 20; the control on the previous code fails 13 (the import itself, the pair, Amy and Peter's lines, the season, the audit snapshot, the repeat import, the foreign card and the message). Undo restores the old card exactly (paired, not preferred, 'ca'). The neighbouring import suites are unchanged (`verify_manual_games_import` one query-plan check fails the same on the old code; `verify_csv_innings_import` and `verify_import_bad_cells` need stubs this harness lacks, same on the old code).


## Scorecard corrections workbook (Hamilton "Database error tracking", Dec 2026)

- Hamilton sent a workbook of the figures the database shows against the correct ones, game by game: sheet 1 is individual batting and bowling (correct beside database), sheet 2 is innings totals. 50 edits across 22 games (28 bowling changes, 7 team lines, 6 bowling adds, 5 batting changes, 3 bowling removals, 1 batting add). The club had only the edit screen, one game at a time.
- `app.scripts.apply_scorecard_corrections <org> --xlsx FILE` reads that layout (headers checked at E1 and M1 on sheet 1, F1 on sheet 2; season, competition, match and date carry down) and edits only the rows named. Dry run by default; `--apply --expect N --by "name"` writes; `--restore RUN_ID --by "name"` undoes a run.
- Matching: the game by date, then team-name word overlap (none or a tie is skipped); the player by exact name in either order, then surname plus first initial. A name the club spells differently (Cratzalis for Gritzalis) is listed as a NAME note and never changed.
- Compare and set: a figure changes only where the row holds what the club says it holds. A line already corrected reads as "already", so a run can be repeated. A stale "was" figure is skipped and listed. An unitemised extra reads as 0.
- Removals are opt-in (`--allow-removals`) because a club's typed line is never deleted by default (rule 1). Without the flag they are "held".
- Our own innings is totalled from its batters; the script sets only a stored total, and otherwise reports what the batting card adds to ("info"). Itemised extras are set on both sides. Opposition totals, wickets and overs are set.
- Each game written is one `manual_edit_logs` entry (action `update`, the edit screen's own shape, `before_json` and `after_json`) tagged with `corrections_run` in the after snapshot, so the Audit tab can undo it as well as `--restore`. Season totals and milestones are rebuilt after an apply.
- Added batting lines take the innings number of the side's other batters. Added batting lines leave fours and sixes at the column default (0), as the edit screen does for a blank.
- Checks: `verify_apply_scorecard_corrections.py` 47 on a real Postgres (control run: the script is absent at the previous commit, so the import fails and nothing passes). Not run on live data; the dry run on the server is the first look. The 5 Feb 2019 team-total line in the workbook has no typed game on that date (the game is 5 Feb 2020) and will be reported as skipped; Robinson's removal from the 5 Feb 2020 game is a note, not a parsed line, so it is done by hand. Tooling only, no changelog file.

- `import_only_games.sql` (Dec 2026): the "games already held" part read `v_effective_player_season_stats` for every player of every club and joined down to the club afterwards, so on the live box a single run took over five minutes and stacked up when interrupted (each interrupted terminal leaves its query running in the database). It now looks up the club's sheet players first (`\gset`) and reads the view with `= ANY(CAST(:'pids' AS uuid[]))`, rule 11. Checked on a seeded database: a player with more sheet games than held is listed, one with fewer or equal is not. Not timed live.

### Does every typed scorecard add up? `audit_manual_game_totals` (Dec 2026)

- Hamilton Veterans' wrong cards all failed the same few sums, and each was found by hand: an opposition total typed into the wickets box (180 and 167 where 2 and 4 belonged), a card whose bowlers add to 37 overs when the innings was 40, bowlers' wickets above the innings lost, a batter out for 0 with no balls who never batted. Nothing checked a typed card's own sums, so the club got its questions one at a time.
- `app.scripts.audit_manual_game_totals <org-id-or-slug> [--csv FILE]` is read only. For every typed game of the club it checks, per innings: WRONG BOX (wickets above 10), BATTERS (batters plus extras against the stored total), DISMISSALS (batters out against wickets), OVERS and RUNS (bowlers against the innings; runs add byes, leg byes and penalty runs, because wides and no balls are charged to the bowler), WICKETS (bowlers above the innings lost; fewer is fine, run outs), NOT BATTED and TWICE (one name twice, which is a duplicate player record). A check is skipped where the card lacks what it needs: no overs, no wickets, or one sundries figure that cannot split byes from wides.
- Bowling is read under the innings the batting side was in, so one club side against an opposition and a game between two club sides read alike. Our innings total is worked out from its batters and extras where none is stored, as the match page does. An unknown bowler or a missing spell shows as OVERS and RUNS short, which is the check working: the Portland v Hamilton 2013 import reads 31 overs against 34 and 144 against 156.
- Overs are compared in balls (5.3 + 4.3 = 10), never as decimals. The view of a game is `manual_games.organisation_id`, so another club's games are never read. The batch reads use `= ANY(CAST(:ids AS uuid[]))`.
- Checks: `verify_audit_manual_game_totals.py` 27 on a real Postgres (clean game and a two-club-side game say nothing, one game per failing sum is flagged as exactly its kind with the figures in the sentence, a sparse card is skipped, another club's game is not read, the audit writes nothing by a table fingerprint, the command line and CSV). Control runs: the script absent at the previous commit fails at import; an overs check broken to whole overs fails 7 checks. Not yet run on live data.
- First live run (Hamilton, 91 typed games, 27 flagged): all 15 "out for 0 with no balls" flags sat on Portland-named scorebook cards from 2011 to 2013, where no one on the innings has balls faced, so they were ducks and not players who did not bat. NOT BATTED now fires only on an innings where other batters do have balls. `verify_audit_manual_game_totals.py` is 28 checks (an old card with no balls anywhere is not flagged); the control with the old rule fails 4.
- `ops/diagnostics/check_hamilton_hand_edits.sql` (read only, `psql -q`, `-v club="'%Hamilton Veterans%'"`) reads back the two hand edits the audit found (Warrandyte 27 Oct 2019 should read 180/2 in 32, Vic Country 13 Dec 2020 167/4 in 40) and says OK, STILL WRONG or NO GAME FOUND, with what the bowling lines add to. Tried on a local Postgres wrong, then fixed, then with a club that has no such game. Needs only a `git pull` on the server (it is not in the backend image).
- Hamilton Veterans, December 2026, closing out their feedback (data work only, no app code changed). Their answers on the "scorecards to check" and "sheet vs cards" lists were applied in three rounds, all in `ops/hamilton/` (workbooks with their builders, so a figure can be traced to the answer it came from):
  - Round 2 (`round2_corrections.xlsx`): 15 changes in 12 games through `apply_scorecard_corrections` (run `f2d21e02`). Tried first on a local Postgres seeded with the 12 games exactly as the server held them: before, the audit flagged the same 10 of 12 the server did; after, 1 of 12; a repeat reads 15 already done; `--restore` put the audit back as it was.
  - Round 3 (`round3_corrections.xlsx`): Scott's line for Geelong v Hamilton 23/09/2019 (the "missing over" was a bowler whose spell was short), run `f1fc3307`. The audit reads that game clean. Bowler wides are not in the workbook layout, so Scott's wides were cleared on the edit screen.
  - The sheet-vs-cards decisions: 35 sheet rows for the 13 players marked Cards (audit entry 19470), then 5 more (Payne and Hutchins, entry 19502) once the club confirmed the cards were right after the corrections moved them. Barker 2019/20 was marked Sheet, which meant a scorecard was wrong, and the 23/09/2019 fix brought his cards overs from 66 to the sheet's 62. A correction can create a new sheet-vs-cards difference (Hutchins 2021/22 did), so rerun `sheet_vs_cards_decide.sql` after every round.
  - Duplicate profiles: a bare "Kearney" (no rows) merged into Brian Kearney; "Catzalis, J" merged into "Gritzalis, J", whose display name was then set to "Cratzalis, John" on the player profile (names are never changed by the corrections script).
  - 2013/14 Border Cup, from a newspaper report with no dates (`border_cup_2013_14.csv`, built by `make_2013_14_border_cup.py`): team totals, the batting scores given and one bowling line, through the Import Scorecards wizard. Dates are the club's guess (Labour Day weekend) and must be confirmed. Left out on purpose: wickets-only bowling lines (a spell needs its runs; 0 would flatter an average) and players the club says played with no figures (a fielding line of 0 catches is not stored, and "did not bat" would say something the report does not). The wizard's strict route `/games/import` needs every season, grade and player to exist; the screen's wizard creates them after a review.

### Merge Duplicates rescan is slow after every merge (v9.172.12, Dec 2026)

- Report: merging players "loads for ages after every merge". The merge POST was never slow (0.15 s, 178 statements, on a seeded 1,500-player, 1,000-game club). The wait was the screen's rescan: `MergeTools.jsx` calls `load()` after every merge, which is `GET /admin/merge-candidates`, and that took 19 to 23 s on the same club.
- Cause 1, JIT. `merge_figures.scorebook_figures` (added 29 Oct 2026, commit 240810c, for the cards' scorebook figures) reads `v_effective_player_season_stats` and the per-game views with one bound id array. The planner prices those plans at about 12 million (the washout `unplayed` subquery and the per-row ownership `EXISTS`), far above the default `jit_above_cost` (100,000). `EXPLAIN ANALYZE`: execution about 100 ms, JIT 1,469 functions, 10.5 s (optimisation 6.0 s, emission 4.4 s). Two of the three queries hit it. Postgres 15's official image (our `betterstats-db`) has JIT on by default. Fix: `SET LOCAL jit = off` at the start of `scorebook_figures`; it ends with the transaction.
- Cause 2, wasted queries. `_enrich_player` read every season row and every synced batting innings as full ORM rows per player (2 queries each, 1,494 on the test club), and `fill_figures` then overwrote every one of those numbers. It now returns the card's identity and `merge_figures.empty_figures()`; both callers (`get_merge_candidates`, `get_player_info`) fill the figures next.
- Cause 3, the fuzzy tier ran `SequenceMatcher.ratio()` on about 146,000 pairs. `real_quick_ratio()` and `quick_ratio()` are upper bounds on `ratio()`, so checking them first drops only pairs that could never pass.
- Measured (same database, previous commit against this one, server JIT left on): 19.48 s to 2.15 s, 1,740 statements to 247. The JSON of all 741 pairs is byte-identical between the two. Existing suites pass: `verify_merge_card_figures` 11, `verify_merge_same_day_safeguard` 11, `verify_merge_carry` 31, `verify_hand_added_merge` 20, `verify_merge_profile_carry` 44.
- Not changed: JIT is still on for the rest of the app. Any request that reads the `v_effective_*` views with a large plan may pay the same compile cost (worth checking the home page boards, measured at 3.5 to 5.8 s on 3 Dec). Turning it off engine-wide (`server_settings={"jit": "off"}` on the asyncpg engine, or `jit = off` on the database) is the broader fix and was left for a separate change.

### Merge Duplicates updates the list in place (v9.172.12.1, Dec 2026)

- The club asked why the whole duplicate scan ran after every confirmed merge. It did not need to: `MergeTools.jsx` called `load()` (the full `/admin/merge-candidates` scan, behind a full-page spinner) after every merge, every ignore and the end of Bulk Approve.
- Now `applyMerge(keepId, removeId)` drops every pair holding the removed id (that record no longer exists) and reads the kept card once through `/admin/player-info`, patching it into each pair it sits in. Ignore drops its own pair. Bulk Approve drops pairs as each merge lands. A Rescan link beside the pair count runs the full scan on request.
- Accepted limit: a merge can make a new pair (the kept record now close to a third name) that shows only after Rescan or the next visit. Pairs holding the kept record keep their old `same_day_clash` flag until Rescan; the server still refuses an unconfirmed same-day merge (409), so Bulk Approve counts it as failed rather than merging it.
- Checks: Chromium against the screen with the API stubbed at the network layer, 390px wide. One scan on open, none after a merge or an ignore, the request removes B and keeps A, the kept card read once and shown with its new figures, the B/C pair gone and the A/C pair kept, Rescan scans, no horizontal overflow. Control run against the previous commit fails on "no rescan after a merge". `vite build` passes.

## v9.174.13: Substitute fielders (Applecross, Tristram Fletcher)

**Report.** Tristram Fletcher reads 318 games on BetterCricket against Play Cricket's 315. He was a substitute fielder once (a T20 in 2009/10, one catch). The live site shows 315 innings and CA's career total of 315, with 318 scorecards (`match_coverage.extra_scorecards` 3): 287 games batted, 19 bowled only, 12 with a fielding line only or a name on the sheet. Three of those twelve are the extras.

**What changed.** A `sub_fielder` reason for a club's mark, the club setting `organisations.count_sub_fielder_games` (off for every club, migration 424), and a "find a game from its scorecard link" box on Adjustments. `game_exclusion_ddl.in_force_sql` is the one rule for whether a mark takes the game off, read by the fielding view, fees, reapply, the boot heal, `mark`, Games to Check and big sheets. Turning the setting on or off rewrites the flags of the club's sub marks in the same commit, recomputes those players' milestones and schedules a public cache rebuild.

**Verified.** `verify_sub_fielder_and_teammates.py` (27, real Postgres 16, production views, shipped route bodies). Control on the previous commit fails 8: reason, setting, view and lookup absent; teammates count a dropped player. `verify_game_exclusions` 54/1, `verify_fees_aggregate_players` 19/1: both failures identical on the previous commit (batting board reads 4 for a sub CA also counted; a named player in a game called off after play is charged). `verify_reserve_players` 74, `verify_player_games` 25, route access audit passes, ownership audit unchanged. Not run against production data.

## v9.174.14: A substitute fielder keeps the catch

Asked by the club after v9.174.13: a sub mark took the catch off with the game, and it should not, because the sub took the catch. `v_effective_fielding_stats` now keeps a `sub_fielder` line with a new last column `sub_only`, and the readers that treat a fielding line as a game played (career and season games, the grid, the boards' matches CTE, the fielding boards' games, records' matches and seasons, StatLab's player-game union, milestones, formats, competitions, coverage, junior hiding, held top-up, fantasy pool checks, total players in a grade) filter it out. Catch totals read it. The setting `count_sub_fielder_games` now decides the game only. Any other reason keeps removing the line. `verify_board_games_match_profile` and `verify_match_coverage` built their views from migration text only; they now apply `superseded_ddl.STATEMENTS` after it, as the lifespan does (66 and 72 pass).

Verified: `verify_sub_fielder_and_teammates` 32, `verify_game_exclusions` 55, `verify_fees_aggregate_players` 20, `verify_reserve_players` 74, `verify_player_games` 25, `verify_board_games_match_profile` 66, `verify_match_coverage` 72, all on Postgres 16. Control (v9.174.13 app code, new suite) fails the 3 catch checks (3 catches where the sub took 4).

## v9.174.16: extras CA leaves out are found and marked by the app

- **Reported.** Tristram Fletcher (Applecross) read 318 games against Play Cricket's 315. Finding the three games by hand took a scorecard read for each of the 12 games where he did not bat or bowl, and the first pick was wrong: a 2017 10th Grade game where he was 12th of 12 is one CA counts.
- **What CA's data says.** CA keeps a total per player, season and grade, and every sync already stores it (`player_season_grade_stats`). Read per grade, his three are exact: 2009/10 Twenty20 Div 1 (CA 0 games, 1 catch), 2012/13 3rd Grade (CA 0, held 1), 2022/23 One Day Grade 4 (CA 0, held 1). His 10th Grade 2016/17 total is 2, so that game counts. CA keeps the catch in both sub games and drops the game, which is what a `sub_fielder` mark does.
- **Why the automatic rule missed them.** `reserve_players._judge` reads any fielding row as HAS_STATS (both subs), and reads a player off the card in sheet slots 1 to 11 as INSIDE_XI. CA's team sheet is not in batting order: in the 2022/23 game he is 3rd of 13 on the sheet, off a batting card that already holds 12 names.
- **The change.** `reserve_players.extra_shape` reads three shapes from the card: SUB_FIELDER_EXTRA (fielding only, past the XI), OFF_CARD_EXTRA (off a card holding 11 or more others, or past slot 11), DNB_BEYOND_XI (Did Not Bat at order 12 or later). On his 12 real cards it flags exactly the three, plus the 2017 game as DNB_BEYOND_XI. `services/ca_matched_extras` acts only where CA's grade total is below the games we hold in that grade, reading the cards of that grade's candidate games only. Shapes no more than the gap are marked (source `ca_matched`, reason `sub_fielder`, `twelfth_man` or `thirteenth_man` by position, a note naming the CA total). More shapes than the gap, or none, go to Games to check, which now lists per-grade gaps with "we count N, CA counts M" for the grade.
- **Where it runs.** Sync, for the seasons in the run, before the milestone pass, at most 20 cards a run, never when the match pull failed. History: `python -m app.scripts.mark_ca_matched_extras <org|slug|all> [--apply] [--max-cards 200] [--pace 0.5] [--year Y] [--undo]`, dry run by default. `audit_twelfth_man --by-grade` prints the same plan and the `extra_shape` count of every judged appearance.
- **Club control.** Each automatic mark writes its own `manual_edit_logs` row (Audit & Undo), and shows "Marked automatically" on the team list. Taking one off, from the match page or the Audit tab, keeps the game as played (`game_check_dismissals`), so the next sync leaves it. `--undo --apply` takes every automatic mark off without keeping the games.
- **Verified.** `backend/verification/verify_ca_matched_extras.py`, 42 checks on Postgres 16, CA cards stubbed in his four shapes plus an ambiguous grade, a grade with a gap and no extra, and a grade CA holds no total for. Control on v9.174.15.1: the header reads all 15 named games, the old rule reads the three as HAS_STATS, HAS_STATS and INSIDE_XI, Games to check misses both catch games, and the 12 checks of the new behaviour report absent rather than crash. `frontend/scripts/verify-ca-matched-extras.mjs` (12, against the production build): the grade line, the season line, the dialog's catch note for both reasons, 390px. Unchanged: game_exclusions 55, sub_fielder_and_teammates 32, reserve_players 74, fees 20, player_games 25, withdrawn_appearances 47. `verify_twelfth_man_audit.py` (35 of 38) and `verify_withdrawn_appearances_sync.py` (11 of 13) fail the same checks on the control commit, so those failures predate this change.
- **Not done.** It has not been run against the production database. Run `audit_twelfth_man applecross --by-grade` and `mark_ca_matched_extras applecross` (dry run) on the server first.


## v9.174.16.1: Did Not Bat at 99 is no batting order

- **Found.** The first whole-club dry run of `mark_ca_matched_extras applecross` (143 grades: 127 confirmed, 3 ambiguous, 13 unexplained, 185 cards) labelled several games "DNB_BEYOND_XI at 99 -> 13th man". CA's real cards give batOrder 99 to every Did Not Bat without an order of its own; a side that lost four wickets lists eight names at 99. `extra_shape` took 99 as the position, so any DNB at 99 read as past the XI and as a 13th man.
- **Fix.** `reserve_players._card_order`: a batOrder of 0, missing, or 99 and above falls back to the row's 1-based place in that innings' batting list. The highest across the side's innings is the position, as before.
- **Verified.** `verify_ca_matched_extras.py` 44/0 (two new checks: eight names at 99 with the player 8th is not an extra; a lone 99 as the 12th name reads as 12). Control with the v9.174.16 `reserve_players.py`: those two fail with position 99, the other 42 pass. Unchanged: reserve_players 74, sub_fielder_and_teammates 32, game_exclusions 55, twelfth_man_audit 35/3 (pre-existing).

### v9.177.0.3: editing a season adjustment moves it (Dec 2026)

- **Report.** Payneham, Peter Freeman: the Women's filter read 31 matches, Cricket Australia's per-grade tally for "Womens 1st Grade" (8, 10 and 13 across 2019/20 to 2021/22), with no figures behind it because the club's cards credit those games to Amy. The club typed -8, -10 and -13 season adjustments, but picked the grade "Women's 1st IX" (a scorecard-import grade in the same season, no games, `display_name_override` "Women's 1st IX") instead of "Womens 1st Grade". An adjustment only subtracts from the cell whose season AND grade id match the tally's, so nothing moved. Choosing the right grade in the screen's Edit and saving did nothing either.
- **Cause.** `manual_entries.update_season_adjustment` popped `player_id`, `season_id` and `grade_id` from the body and kept only the numbers, while the form lets the season and grade be changed. The Grade dropdown (`/club-admin/manual-entries/grades`) lists every grade in the season by display name, sorted by the real name, so a grade renamed through `display_name_override` can read like another (here two entries both read "Womens 1st Grade" in 2019/20).
- **Fix.** The edit honours a sent `season_id` and `grade_id` (`model_fields_set`): an absent key leaves the field, an empty grade clears to the whole season, a grade must belong to the season (404), and a clash with another row for the same player, season and grade is a 409. The player is still not changeable.
- **Proof.** `verify_season_adjustment_edit_grade.py` 11 of 11 on a real Postgres through the route bodies and the profile route (Women's filter 8 on the wrong grade, 0 after the edit). Control with the old route: 3 pass, 8 fail, the edit reports success and the row stays on the wrong grade.

### v9.177.1: a career sheet is reconciled against the scorecards we hold, not only CA's season totals (Dec 2026)

- **Report.** Oak Park St Francis de Sales, club president: a player who had not played full seasons for years, and missed one entirely, was emailed as reaching "300 career matches". His profile read 300; his scorecards come to about 210 (about 70 junior). A "Prior Seasons & Adjustments" row of 90 matches, 227 runs, 111 wickets sat on top of seasons the profile already counted.
- **Cause.** `import_effective_deltas` career row (`source = 'import'`, no season) from the club's sheet "Statistics - up until the end of 2023-24.xlsx" (committed 19 Aug 2026, no cut-off, 117 games, 556 runs, 143 wickets). `fetch_gr_by_player` built "what online holds" from `player_season_stats` alone. CA kept season totals for three of his seasons (2007/08, 2025/26, 2026/27); the club holds synced scorecards for 2008/09 to 2023/24 with no CA total behind them, which the profile counts through `held_topup`. Residual = 117 - 26 (CA rows inside the upload) = 91 games, 556 - 329 = 227 runs, 143 - 32 = 111 wickets. The milestones dated 19 Aug 2026 on his profile were minted the day the sheet went in. Club-wide: 427 players carried a career lump (20,846 matches, 293,829 runs, 16,826 wickets added); only the part overlapping held scorecards is wrong, the rest is genuine pre-online history.
- **Not the cause.** The missing cut-off: with `through_year = 2023` the old code compares against CA's rows to 2023/24 only (2007/08, 14 games) and the lump grows to 103.
- **Fix.** `import_reconcile._add_held_scorecards` adds `held_topup.season_topups_for_players` (the profile's own top-up) to the GR baseline, inside `fetch_gr_by_player`, so preview, commit and the per-sync rebuild all read it. Per season: the scorecard deltas beyond CA's total; matches = held games only where CA has no row for that season (a season with a CA row keeps CA's count, as the profile does); such a season counts as covered. Same cut-off (`through_year`) and upload-day (`exclude_season_ids`) rules as CA's rows. Read inside the reconcile's transaction after its deltas are deleted, so the import never reads itself back. `reconcile_imported_totals` is now a wrapper over `reconcile_in_session` (no commit) so a dry run can roll back.
- **Cut-off after upload.** `services/import_cut_off.py` sets or clears a committed batch's `through_year`/`through_label`, one `manual_edit_logs` row (`import_batches`, `set_cut_off`, before and after), undoable from the audit page (`manual_entries.undo_edit`, which rebuilds the deltas BEFORE the milestones) or `--undo`. Refuses an undo when the batch was changed again since.
- **Script.** `python -m app.scripts.import_sheet_cut_off <org|all> [--batch ID|FILENAME --through 2023/24|none] [--undo AUDIT_ID] [--apply]`, dry run by default: rebuilds the club's deltas in one transaction, prints each sheet player's career matches and import lump before and after, the milestones to remove and add, and rolls back. `--apply` commits deltas, cut-off, audit entry and milestones together; additions are written undated (`catch_up`), so a correction is never announced as "just reached".
- **Self-healing.** Sync runs `reconcile_imported_totals` (1382) before `_compute_milestones(reconcile=True)` (1422), so every club's next sync after deploy corrects its lumps and removes the phantom milestones without the script. This is platform-wide: any club with a career sheet and scorecard-only seasons moves.
- **Proof.** `verify_import_held_scorecards.py` 25 of 25 on Postgres 16 through `imports.resolve`/`commit`, the script's `run`, and the `undo_edit` route body. Control on v9.177.0.3: 20 fail, nothing crashes, and the fixture's lump is (91, 227, 111), production's (90, 227, 111). Unchanged on both commits: `verify_import_snapshot_season` 26, `verify_import_through_season` 57, `verify_junior_residual_scope` 26, `verify_competition_all_residuals` 18, `verify_season_split_and_topup` 37, `verify_import_team_labels` 17, `verify_import_typed_games` 25, `verify_import_labelled_typed_games` 20, `verify_import_player_link` 52, `verify_undo_import_player_merges` 52, `scripts/verify_import_reconcile.py`. The first five failed to build on both commits (`fs.sub_only does not exist`: their harnesses built views from the migrations only); they now apply `superseded_ddl.STATEMENTS` last, as production does.
- **Still broken, not touched.** `verify_cricketstatz_import` fails to build its harness on both commits ("cannot drop columns from view"); `verify_drop_import_rows` fails the same three checks on both commits.
- **Seen, not fixed.** Junior grades named "U 16 B", "16 B", "14 B", "EBKCA Shield 14 A" read as senior (`grade_labels._JUNIOR` matches `u\d+`, not `u \d+` or a bare age), so the junior split in milestone emails is wrong for clubs that name grades that way. (Fixed in v9.177.2.1, see the end of `cross-club-and-data-safety.md`.) A milestone "runs" figure on the unscoped path reads `v_effective_player_season_stats` only, which holds no scorecard-only season (the profile header adds them through `held_topup`). (Fixed in v9.177.1.1, below: the first server dry run proposed removing 226 real runs and wickets milestones because of it.)

### v9.177.1.1: milestones count the scorecard seasons' runs and wickets; the dry run reads afresh (Dec 2026)

- **Found.** The first server dry run of `import_sheet_cut_off oak-park-st-francis-de-sales-cricket-club --batch "Statistics - up until the end of 2023-24.xlsx" --through 2023/24` listed 272 players and proposed removing 226 milestones, all runs or wickets (Babo 500 to 4,000 runs, Kane O'Halloran 500 runs and 50/100 wickets), and showed every career matches figure unchanged ("300 -> 300") while the lump went 90 -> 0. Not applied.
- **Cause 1, runs and wickets.** `milestone_totals._unscoped` summed `v_effective_player_season_stats` only. Oak Park's 2008/09 to 2023/24 exist only as scorecards, which the profile adds through `held_topup`; the milestone figure never did, and the career lump had been covering that gap by accident. With the lump reconciled away, the milestone figure fell to CA's three season rows (Kane 329 runs against a profile of about 1,415).
- **Cause 2, matches unchanged.** `aggregations.grid_matches_for_players` remembers a roster-sized answer (100+ ids) for 120 s per club. The script read every career before the rebuild and again after it inside that window, so "after" was the cached "before", and `_compute_milestones` read the same stale matches (no matches milestone was proposed for removal). An applied run would have written correct deltas; only the read was stale.
- **Cause 3, found while fixing 1.** `_compute_milestones` decides "passed before this season" from the view alone. Once the figure counts scorecard seasons, a threshold reached in, say, 2015/16 and first counted now would be dated today for anyone who played in the last 21 days, and emailed.
- **Fix.** `_unscoped(session, org_id, pids)` adds each season's `held_topup` deltas for runs, wickets and catches (matches stay on the grid raise). `_compute_milestones` adds the same deltas, and held matches for seasons CA has no row for, to `before` for seasons older than the club's newest. `aggregations.forget_grid_cache(org_id)`, called at the end of `import_reconcile.reconcile_in_session`.
- **Proof.** `verify_import_held_scorecards.py` 32 of 32 (seven new checks: Kane's figure 1,329 runs and 186 wickets, his stored 500/1,000 runs and 100 wickets kept through dry run and apply, the dry run reads 130 -> 133 with the grid cache engaged at `_GRID_CACHE_MIN_IDS = 1`, and Sam with 600 runs in 2015/16 held only as scorecards and a game five days ago gets 500 runs undated from a sync). Control on v9.177.1: 10 fail, reproducing the server's output (Kane "130 -> 130", runs and wickets removed). Control with only the `before` change reverted: 31 pass, the one failure is Sam's 500 runs dated today. Same on both commits: `verify_milestone_figures` 81, `verify_upcoming_milestones` 24, `verify_milestone_scheme` 38, `verify_milestone_adjustments` 21, `verify_social_milestones` 27, `verify_board_games_match_profile` 66, `verify_inferred_unplayed` 24, the ten import suites of v9.177.1. `verify_summary_only_seasons` (19/1) and `verify_stat_exclusions` (63/1) fail the same check on both commits. Four harnesses (`upcoming_milestones`, `milestone_scheme`, `summary_only_seasons`, `inferred_unplayed`) did not build on either commit (`fs.sub_only`); they now apply `superseded_ddl.STATEMENTS` last, and `upcoming_milestones` creates `season_aliases`, which the top-up reads.
- **Cost.** `totals_under(None)` now runs `season_topups_for_players` for its ids (seven grouped reads over the effective views), the same call Player Cards makes for a whole club. Not timed on production.
