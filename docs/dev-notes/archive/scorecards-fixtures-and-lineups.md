# Archive: scorecards-fixtures-and-lineups

Verbatim history moved out of `CLAUDE.md` on 2026-09-30. NOT loaded into context automatically.
Scope: The match scorecard endpoint and page, fill-in players, public fixtures and lineups.
Read the distilled rules first: `docs/dev-notes/guides/scorecards-fixtures-and-lineups.md`. Open this file only when you need the full reasoning, measurements or history behind a rule, and search it (grep) rather than reading it whole.
Sections are in their original relative order. The `BEGIN`/`END` comments carry the line range in the untouched copy `CLAUDE.original-2026-09-30.md`.

<!-- BEGIN original CLAUDE.md L10379-10459 -->
## A two-day match's other two innings, and a card that would not open (v9.54.1, Aug 2026)

Reported by a club trialling the platform, off one email: a 2025/26 first-grade
grand final showed no second innings, and a game uploaded from a PDF sat in the
Games list returning `Error: Internal Server Error`.

- **THE BACKEND HAD BEEN RETURNING ALL FOUR INNINGS THE WHOLE TIME, and
  establishing that first is what stopped this being chased as a sync bug.**
  `GET /games/{id}/scorecard` answers with `innings_totals` keyed 1-4 and
  batting/bowling rows against each. `MatchScorecard.jsx` took `innings[0]` and
  `innings[1]` and dropped the rest, so each side's SECOND innings was gone.
  Nothing needed re-syncing.
- **THE MARGIN WAS ALSO WRONG, and only the control run surfaced it.** With
  half the match missing, `marginText` compared innings 1 against innings 2 and
  printed **"won by 71 runs"** for a game actually won by 7 wickets. It works
  off each side's AGGREGATE now, so an innings victory ("by an innings and N
  runs"), a chase (wickets in hand, read off the LAST innings) and a defence
  (runs) all fall out of the same function.
- **`splitSides` FILES AN INNINGS UNDER WHOEVER BATTED, NOT BY ODD/EVEN
  POSITION.** A follow-on has one side batting twice in a row, so alternating
  is wrong exactly when it matters; the batting team's own name decides it, and
  alternating is only the fallback for an innings with no name recorded.
- **THE WON BADGE IS DECIDED ONCE PER MATCH, from the same split**, so a team's
  two innings can never disagree about it — the trap `winnerSide`'s own comment
  already documents for the two-card case, which now has four cards to keep
  honest.
- **Two columns means one column per team**, since innings 1 and 3 stack in the
  first and 2 and 4 in the second. Falls out of the existing `lg:grid-cols-2`
  rather than being arranged.
- **Fall of wickets and partnerships needed nothing** — both already grouped on
  `innings_number`, which the control run confirms (they pass against the
  broken code).

### `manual_batting_innings` has no `caught_behind`, and the scorecard read it anyway

- **EVERY manually uploaded card 500'd, on every club, from the day photo
  upload shipped.** `get_scorecard` shares one row-building path between the
  synced and manual tables (`BI = ManualBattingInnings if is_manual else
  BattingInnings`) and read `bi.caught_behind` unconditionally. That column is
  SYNCED-ONLY (migration 075); the manual table never had it, so the row build
  raised `AttributeError` before the response was assembled.
- **NULL, not False, and not a new column.** The AI scorecard reader
  transcribes a dismissal exactly as the card writes it and never judges
  whether the catcher was the keeper, so there is nothing to store. NULL is the
  honest answer and every reader already treats it as a plain catch — the same
  call migration 075's own manual branch made for the effective view.
- **THIS ONLY BECAME REACHABLE IN v8.76.1's WAKE.** An uploaded card was
  invisible on the public Games page until the grade-less season-filter fix
  listed it; the moment it could be clicked, it 500'd. The two are one story,
  a year apart.
- **The blast radius was confirmed, not assumed**: probing all 332 of the
  reporting club's pre-2010 games returned exactly one non-200, the reported
  game — so the club has one manual card and it is the one that failed.
- **Verified against a real Postgres**
  (`backend/verification/verify_manual_scorecard.py`, 24 checks through the
  SHIPPED route body over a manual game seeded the way the upload commit
  writes one: the card opening at all, both teams and their totals, the
  opposition half read out of `extracted_payload` and never linked to one of
  our players, an untracked boundary count still NULL, and the session usable
  afterwards) **with a control run**: with the fix stashed the suite dies at
  check 1 on exactly the reported `AttributeError`.
- **A CHECK THAT MEASURES THE HARNESS IS NOT A CHECK.** The untracked-boundary
  check failed on the first cut because setting `fours=None` on the model does
  NOT store NULL — SQLAlchemy reads an explicit None as "unset" and lets the
  `server_default="0"` apply. The seed forces it in SQL now.
- **Driven in Chromium**
  (`frontend/verification/verify_scorecard_innings_browser.mjs`, 28 checks
  against the REPORTED MATCH's own live payload: all four innings drawn and
  labelled in batting order, each carrying its own score, the winner marked on
  both its cards and neither of the other side's, the header's "31 & 128", the
  7-wicket margin, and an ordinary one-day game reading exactly as it did)
  **with a control run**: 12 fail against the previous commit, including the
  reported "got 2" innings and the wrong margin.
- **`font-display` alone matches the CREST as well as the team name** —
  `TeamBadge`'s initials fall back to the same face, so the first cut of the
  probe read "CS" where the card says "Collegians…". Address the name by its
  own `.truncate`.
- **Noticed, NOT fixed**: `_manual_opp_from_payload` sets no `logo_url` on a
  manual innings, so an uploaded card draws initials badges rather than crests.
  Pre-existing, and a manual upload has no club GUID to resolve one from.

<!-- END original CLAUDE.md L10379-10459 -->
<!-- BEGIN original CLAUDE.md L13038-13200 -->
## Public Fixtures + Lineups pages, and the CA team-list route (v8.94.0, Jul 2026)

The public club site's **Games** dropdown was Results + Ladders; it now also has
**Fixtures** (`/{slug}/fixtures`) and **Lineups** (`/{slug}/lineups`). Both are
live off the Grassroots feed — nothing new is persisted.

- **The lineup route is the PLAIN match record**: `GET /scores/matches/{id}`
  **without** `responseModifier=includeScorecard`. It carries
  `teams[].players[]` (`{participantId, name, shortName, roles}` — roles being
  `Captain` / `Wicket Keeper`), `teams[].nonPlayingMembers[]` (coach/manager)
  and top-level `officials` (umpires). **Verified live against an in-season
  winter fixture: an UPCOMING match returns a side as soon as its club
  publishes it**, and an empty `players` list for a side that hasn't — so "not
  named yet" is a normal state, not an error. `matchSummary.teams` (not the
  top-level `teams`) is where `isHome`/`isWinner`/`scoreText` live — the same
  gotcha the scorecard parser already documents.
- **`get_match_detail` / `get_matches_detail`** (`grassroots_scores_client`)
  are kept SEPARATE from `get_match_scorecard` with their own `_MATCH_TTL` of
  **5 minutes** (vs the scorecard's 15): a pre-game team list is edited right
  up to the first ball, whereas a finished scorecard is settled.
- **`services/lineups.py`** normalises a match, decides which side is ours
  (`owningOrganisation.id` against the org id first — our `organisations.id` IS
  the CA org GUID — then `club_match_keys` name matching), and resolves
  `participantId` → our players by `id` OR `grassroots_id`, **org-scoped** (the
  per-club uuid5 scheme). A redacted junior (`********`) gets their real name
  back when we hold the player. `our_lineup_players` returns
  `(players, unmatched)` for the vote engine.
- **Name-fallback fix (same day)**: two real, long-registered Applecross
  players (100+ games each) showed on the Lineups page with no photo and no
  profile link. Root cause: CA issues a **different participant GUID** for
  the same real person on this plain match-list route than the GUID our
  scorecard sync resolved them under for that exact game (verified live —
  their own scorecard endpoint correctly links them via a GUID that matches
  neither `players.id` nor `grassroots_id` on the lineup route's payload) —
  the same MyCricket/PlayHQ dual-GUID class of issue the scorecard rewrite
  documents above, just hit on a different endpoint. `resolve_participants`
  was GUID-only; it now adds the identical third-step fallback
  `games.py::get_scorecard` already uses — a `(surname, first_initial)`
  name-key match — after the id/`grassroots_id` checks fail. Confirmed against
  the real payload for both players before shipping.
- **`GET /organisations/{id}/lineups`** (public): `mode=upcoming` (falls back to
  recent games when nothing is scheduled, so the page is never blank in the
  off-season) or `mode=past` with `season_id`/`grade_id`/`offset`/`limit`
  paging. Bounded on purpose — every match is a live upstream fetch.
- **Category + Finals filters (same day)**: the Lineups page's Past tab used
  the shared `SeasonSelector`'s Gender/Games/Captain pills, which are
  wired to per-player leaderboard params it never fetches — the toggles
  rendered but silently did nothing. Fixed by giving `SeasonSelector` opt-out
  flags (`showGenderFilter`/`showFinalsFilter`/`showCaptainFilter`, all
  default `true` so every other caller — Players/Records/Leaderboard/
  Dashboard/GamesPage — is unaffected) and replacing them here with two
  filters that actually mean something for a fixture list: **Category**
  (Senior/Junior/Women's/... — how the **grade** is classified, not a player
  attribute) and **Finals** (the game's own `is_final`). Captain has no
  fixture-level meaning and was dropped, not just hidden.
  - `grade_labels.org_grade_categories(db, org_id)` returns every distinct
    grade name in the org mapped to its effective category (confirmed via
    `grades.category`, else `suggest_category`), keyed on the
    sponsor-suffix-stripped name (`strip_sponsor_suffix` — a Python mirror of
    `iq_filters.grade_base`'s SQL regex) so "B Grade (DXC Technology)" from a
    live fixture/lineup and our stored "B Grade" resolve to the same category.
    Verified against every real grade name at two live clubs (Applecross,
    Darwin) before shipping — Colts/Juniors/Under-N → junior, PSWL/Women's →
    womens, everything else → senior, matching the existing
    `suggest_category` heuristic used for the admin grade list.
  - Both filters are server-side and paginate correctly: `category` resolves
    to a `grade_id` list once (category may be an unconfirmed suggestion, not
    a DB column, so it can't go straight into SQL) and both it and
    `finals_only` are applied in `_played()`'s WHERE clause for `mode=past`,
    and as a plain Python filter over `org_grassroots_fixtures()`'s list for
    `mode=upcoming`. The response's `categories` field lists only the
    categories actually present among the org's grades, so a club with no
    Masters/Mixed grades never sees an empty option.
  - Frontend keeps the returned category list in its own state (not reset
    alongside the match data on every refetch) so the filter pills don't
    flash empty while a filter change is loading.
  - Both public pages also dropped their subtitle taglines ("straight from
    the association draw" / "straight from Play.Cricket") per direct
    instruction — a page whose eyebrow+title already say what it is doesn't
    need one.
- **Cross-linking (same day)**: a played match's lineup card now links to its
  scorecard (`/games/{match_id}` — the id is already the same `games.id` for
  every "past"/"recent"-sourced match, so no extra lookup is needed; the link
  only renders when `status === 'COMPLETED'`, which an "upcoming"-sourced
  fixture never is, so there's no dangling link to an unsynced game). A
  Fixtures-page row's "↗ Lineup" now deep-links to that exact match
  (`/{slug}/lineups?match={id}`) instead of the generic list. New `GET
  /organisations/{id}/lineups/{match_id}` (thin wrapper over
  `services.lineups.match_lineups`, same payload shape as one list entry)
  backs the deep link; `LineupsPage`'s `?match=` param renders just that one
  `MatchCard` with a "← All lineups" link, skipping the list fetch entirely.
- **Frontend**: `FixturesPage.jsx` (grouped by date, Today/Tomorrow/In-N-days
  chips) and `LineupsPage.jsx` (Upcoming/Past toggle, `SeasonSelector` on Past,
  Load more). `TeamBadge` was **extracted from `MatchScorecard.jsx` into
  `components/TeamBadge.jsx`** so the lineup match header matches the
  scorecard's; a player shows their club photo, else the club crest, else
  initials. Both pages were verified visually against live Darwin CC (in-season)
  and Applecross (off-season/past) data before shipping — see the v8.79.0 note
  for the local-dev-proxy-to-production technique.
- **Player name aliases (v8.94.2, migration 195)** — a renamed player (a
  preferred/married name) broke matching on this page and on the live
  scorecard merge, in a way the existing GUID-mismatch fallbacks couldn't
  catch: a live feed still using their OLD name shares literally no words
  with their new stored name, so even the surname-and-initial heuristic
  misses (confirmed live: Applecross's Shaylyn Wijesinghe — formerly Johnson
  — showed unresolved on the Lineups page, AND her already-synced
  `batting_innings`/`bowling_spells` rows for that competition were ALSO
  never linked to her player id at all, a pre-existing sync gap this doesn't
  retroactively fix). `player_name_aliases` (org-scoped, `alias_key ->
  player_id`, `services/player_aliases.py`'s `normalise_name_key` — lowercased,
  comma/word-order-independent, so "Wijesinghe, Shaylyn" and "Shaylyn
  Wijesinghe" key identically) is checked as an explicit tier, ahead of the
  loose surname+initial fallback, in BOTH `lineups.resolve_participants` and
  `games.py::get_scorecard`'s `_resolve_linked_id` (display-only there — never
  touches which team a row is on or its stats). **Auto-seeded** the moment a
  player is renamed (`players.py`'s `rename_player` and
  `update_player_profile`'s `display_name_override` change both call
  `seed_alias_on_rename`, `ON CONFLICT DO NOTHING` so it never blocks the
  rename itself) — so this self-heals for every FUTURE rename with no admin
  action. A rename that happened before this shipped needs the alias added by
  hand: new "Also known as" panel on the player profile edit view
  (`PlayerProfilePanel.jsx`'s `AliasManager`, `GET/POST/DELETE
  /players/{id}/aliases`, cap `MANAGE_PLAYERS`) — self-contained, saves
  immediately, not part of the "Save changes" draft flow. **Deliberately NOT
  wired into `sync.py`'s `_team_pid`** (the function that gates every
  batting/bowling/fielding/appearance INSERT) — that's the actual stats-writing
  path, a much higher-stakes surface than a display-only hyperlink, and out of
  scope for this fix; a player whose stats are missing because of this needs a
  Full Rebuild AFTER an admin adds the alias by hand (not automatic).
- **`merge_players` also auto-seeds an alias** (v8.94.3, `admin.py::_merge_players_core`):
  a merge is a rename in disguise from a live feed's point of view — the
  removed player's name has NO row to resolve to at all once they're gone, so
  a Play.Cricket team list or scorecard still using it would go from
  "resolves via the normal fallback" to "unresolved" the moment the merge
  lands. The removed player's effective display name (`display_name_override
  or name`, captured before the delete, same point the undo-log fields
  already are) is seeded onto the KEPT player via the same
  `seed_alias_on_rename`. **Known gap**: undoing a merge doesn't remove this
  alias — matches the same accepted trade-off the vote-reassignment note
  above already makes for this function ("no data lost, but not
  reference-perfect on an undo"); a stale alias after an undo is a rare,
  low-stakes case an admin can delete by hand via "Also known as" if it ever
  comes up.
- **BetterPosts lineup posts can pull from either source** (v8.94.4,
  frontend-only — no backend change, `GET /organisations/{id}/lineups` already
  returned everything needed): `AdminSocialPost.jsx`'s Lineup data step gained
  a BetterSelect / Play.Cricket toggle alongside the existing saved-XI list.
  Picking a Play.Cricket fixture (`loadLineupFromPlayCricket`) needs no second
  fetch — the list call already returns each match's full `teams[].players[]`
  with `player_id` resolved (alias-aware, per the fix above), so it maps
  straight onto the same `selectedPlayers`/`match`/`opponent` shape the
  BetterSelect handoff builds. A resolved player gets their normal roster
  record (photo, role); an unresolved one still renders using the live
  Play.Cricket name. Defaults to whichever source has data (an admin's
  explicit pick always wins from then on, `lineupSourceTouched` ref); a side
  that hasn't been published yet shows in the list but its button is
  disabled ("not published yet") rather than silently building an empty post.
- **Not built (deliberate)**: nothing here is persisted, so there's no lineup
  history beyond what the feed still serves. Also noticed while investigating:
  `matchSummary.teams` carries `wonToss`/`battedFirst`, which contradicts the
  older "the GR path can't see the toss" note elsewhere in this file — a real
  opening for the BetterIQ toss/captaincy analysis, not chased here.

<!-- END original CLAUDE.md L13038-13200 -->
<!-- BEGIN original CLAUDE.md L14030-14128 -->
## Fill-in players on the game scorecard (v8.60.0–v8.60.3, Jul 2026)

A club fielding a borrowed player (a fill-in from another club, or a Cricket
Australia junior whose name is privacy-redacted in the feed) had that
player's entire batting/bowling contribution disappear from
`GET /games/{id}/scorecard`, and the displayed innings total silently
undercounted by exactly their runs. Reported against
`games/504937fb-dd8d-417e-8a7a-c96c36897c25`: our own second innings showed
54/3 against Grassroots' real 197/5, the gap being a fill-in's 116.

- **Root cause**: every "is this participant ours?" check in
  `routers/games.py::get_scorecard`'s live Grassroots-enrichment pass
  (`known_ids`, `our_batting_fingerprints`, `our_team_roster_pids`) requires
  the participant to already be a row in `players` — which a genuine one-off
  fill-in never is (only the season-aggregate feed mints `players` rows, and
  a borrowed player never appears there). A participant on our own team's GR
  roster but not in `players` fell through a `continue` that assumed a later
  DNB-injection step would catch them; that step only resolves players
  already in the DB by name, so it silently dropped them too. A fill-in
  *bowler* fell through even further, into `opp_bowling` (misattributed to
  the opposition). The innings total was summed from the (now-incomplete)
  displayed rows rather than read from Grassroots' own authoritative
  innings total, so it inherited the gap.
- **Fix**: a roster participant not in `players` is now rendered directly on
  our own batting/bowling card, `player_id: null` + `is_fill_in: true` (the
  same shape opposition rows already use, so the frontend's existing
  `player_id`-optional `<Link>`/`<span>` rendering needs no new branch) —
  covers batted, DNB-with-a-batting-array-entry, and DNB-with-no-entry-at-all
  cases. `_fill_in_display_name` falls back to "Fill-In" (or "Fill-In (#N)"
  by batting position) only when Grassroots has no usable name (the
  redacted-junior case, `playerShortName` literally `"********"`); a normal
  fill-in's real name is shown as-is. Our own innings `runs`/`wickets` in
  `innings_totals` now prefer Grassroots' own innings total over the row-sum
  (mirrors how opposition wickets and both sides' extras were already
  sourced), so the total is correct even if a future edge case still can't
  display a row. Frontend: `FillInBadge` in `MatchScorecard.jsx` renders a
  small amber "FILL-IN" tag next to the name on any row with `is_fill_in`.
- **v8.60.1 follow-up — the v8.60.0 fix regressed on redeploy**: the same
  reported game still showed a wrong total (202 instead of 197) and two
  fill-ins (22 and 116 runs) were still missing after v8.60.0 shipped. Two
  distinct bugs, found by pulling the live GR JSON directly
  (`grassrootsapiproxy.cricket.com.au/scores/matches/{id}?responseModifier=includeScorecard`)
  and comparing it to `/api/games/{id}/scorecard`: (1) **double-counted
  extras** — GR's `innings.runsScored` is the FULL team total (batters +
  extras), but v8.60.0 stuffed it straight into `innings_totals.runs`, a
  field that has always meant bat-only runs (the frontend adds extras on
  top separately) — fixed by dropping that substitution and instead
  recomputing `innings_totals` for our own side from the fully-populated
  `batting_flat` once every row (including newly-injected ones) is in place.
  (2) **a stale junk `players` row can already exist for a redacted
  participant** — this game had *three* CA-redacted batters, not two; one of
  them (`9cc9ec36…`) already had a `players` row and a synced
  `batting_innings` row with `display_name` literally `"********"`, which
  hits the `known_ids` branch and returns *before* reaching any of the new
  fill-in logic. Worse, once one redacted participant's DB name is
  `"********"`, every *other* redacted participant's GR name-key
  (`_name_key("********")`) collides with it in `our_batting_fingerprints` /
  `_nk_to_player`, silently swallowing them regardless of whether they're
  `known_ids` too. Fixed three ways: `_looks_redacted()` now excludes
  placeholder names from both fingerprint sets so they can't false-match;
  the `known_ids` branch now injects a **scored** row (not just a DNB one)
  when a known player has no `batting_innings` row for this game, sourced
  from GR's own stats (`our_missing_rows`, generalised from the old
  DNB-only `our_missing_dnb`); and a final pass over `batting_flat`/
  `bowling_flat` normalises ANY row whose name is unusable (blank or
  `"********"`, however it got there — a genuine fill-in or a stale DB row)
  to the same unlinked `player_id: null` + `is_fill_in: true` shape. Verified
  by replaying the real GR payload for this game through the exact loop
  logic under both possible `known_ids` states — both converge on the
  correct 192 bat runs + 5 extras = 197, 5 wickets.
- **v8.60.3 follow-up — redacted juniors were mislabelled "Fill-In"**: user
  feedback caught that a genuinely redacted junior (no name recoverable
  anywhere in the feed) was showing as "Fill-In #1"/"Fill-In (#N)" — the
  same treatment as a real borrowed player with a known name, which
  misrepresents an unknown identity as a known-but-unregistered one and
  breaks the `********` convention clubs already recognise. Split the old
  `_fill_in_display_name` into `_classify_unlinked_name`, returning
  `(display_name, is_fill_in, is_redacted)`: a redacted participant (blank
  or all-asterisks GR name) always renders literally as `"********"` with
  `is_redacted: true` and no badge; only a genuine fill-in with a real GR
  name gets `is_fill_in: true` + the FILL-IN badge. The final
  redacted-DB-row normalisation pass (see the v8.60.1 note above) was
  simplified to always set `is_redacted` (it only ever fires on a name that
  already failed `_looks_redacted`, so there's nothing to classify).
- **Not done this round**: `Partnership` has no free-text-name column (unlike
  `FallOfWicket.batter_name`), so a fill-in's side of a partnership still
  reads "Unknown" — would need a migration to fix properly. Fielding has no
  live-GR merge in this endpoint at all (DB-only), so a fill-in's catches
  aren't backfilled live. Sync (`sync_grassroots_game_level_data`) still
  gates `batting_innings`/`bowling_spells`/`fielding_stats`/`game_appearances`
  inserts on `our_team_pids`, so a fill-in still never lands in the stored
  per-game tables — this fix is live-view-only (the endpoint already
  re-fetches Grassroots on every request regardless of sync state, so no
  re-sync is needed for it to take effect). Also raised but not built: an
  admin flow to edit a fill-in's name, promote them to a real `players` row,
  and match them to a PlayHQ profile via a pasted profile URL — the fill-in
  row now carries a stable `participantId` internally, which is the piece
  that flow would need, but the UI/endpoint itself wasn't scoped in.

<!-- END original CLAUDE.md L14030-14128 -->
<!-- BEGIN original CLAUDE.md L14129-14217 -->
## Fill-in players: partnerships/fielding toggle + claim-a-fill-in (v8.61.0, Jul 2026)

Follow-up to the fill-in scorecard fix above (v8.60.x), extending it two ways.

- **Club-level toggle for partnerships/fielding** (migration 147): a fill-in's
  runs/wickets always show on the batting/bowling card, no toggle. Whether
  their name also shows in the lower-stakes partnerships and fielding cards
  on that same scorecard is a new org setting, `include_fill_ins_in_stats`
  (default **on**), edited via the existing `/club-admin/settings` GET/PATCH
  (`SettingsPatch`) and a new checkbox in `AdminSettings.jsx` ("Fill-in
  players" section). Schema mirrors `FallOfWicket.batter_name`:
  `partnerships.batter1_name`/`batter2_name` and `fielding_stats.player_name`
  (nullable, set only when the linked id is NULL), with matching always-NULL
  columns on `manual_partnerships`/`manual_fielding_stats` purely so the
  `v_effective_*` union views' column lists still line up.
  `fielding_stats.player_id`'s FK was also changed `ON DELETE CASCADE` →
  `SET NULL`, matching every other player-linked per-game table (it was never
  actually nullable in practice before this, just inconsistent).
- **Sync-side capture** (`sync.py`): a new `our_team_roster_guids` set (raw
  GR participantId strings, not just resolved player ids) lets the
  partnership/fielding insert loops tell "one of ours, just unregistered"
  apart from "genuinely the opposition's" — a plain `None` from `_team_pid`
  can't distinguish the two on its own. `_derive_partnerships_grassroots` now
  also returns `batter1_name`/`batter2_name` (sourced from the same raw
  batting-row `playerShortName` already in scope). A partnership is only
  dropped now when **neither** side resolves to an id **or** a name (was:
  dropped whenever either side had no id) — so two fill-ins batting together
  no longer vanish entirely. Fielding for a fill-in is captured the same way
  instead of being unconditionally skipped.
- **Read-side gating** (`games.py`/`aggregations.py`): `get_game_partnerships`
  extends its existing name COALESCE chain
  (`display_name_override → name → batterN_name`) one more step, matching
  `get_game_fall_of_wickets`'s pattern. `get_scorecard` loads the org once
  (`include_fillins_stats`) and applies it after the fact: fielding rows with
  no `player_id` are only emitted when the toggle is on (and their name run
  through the same `_classify_unlinked_name` used for batting/bowling, so a
  CA-redacted fielder still reads as `********`, never "Fill-In"); partnership
  rows have their fallback name stripped back to NULL when the toggle is off,
  or classified the same way when it's on. **Records are unaffected either
  way** — `records.py`'s partnership/fielding leaderboards already inner-join
  through `players` scoped to the org, so a NULL `player_id` row was always
  invisible there regardless of this feature; confirmed via the research
  pass, no extra guard needed.
- **Claim-a-fill-in** (`players.py`, `POST /players/claim-fill-in`, cap
  `MANAGE_PLAYERS`): promotes a fill-in scorecard row into a real `players`
  row, reusing sync's `_resolve_org_player` identity scheme standalone (id =
  the raw GR participant GUID, or `uuid5(org, guid)` only on a genuine
  cross-club collision; `grassroots_id` = the raw GUID) so a later sync
  recognises the row by `(org, grassroots_id)` and attaches to it instead of
  minting a duplicate. Re-claiming the same participant is idempotent (finds
  the existing row by `grassroots_id`, updates the name). An
  `existing_player_id` in the request means the fill-in turned out to already
  be a registered player under a mismatched GR uuid — delegates straight to
  the existing `admin.merge_players` (called as a plain function with
  explicit `db`/`current_user`, bypassing its `Depends()` — merge_players
  already handles the reassignment/de-dup across every per-game table,
  including the exact cross-club-shared-GUID case, no reason to reimplement
  it). `players.claim_note` (new nullable column, same migration) holds an
  optional free-text reference the admin leaves when claiming — e.g. a pasted
  PlayHQ profile link — **stored verbatim, not parsed or verified**.
  `games.py`'s three fill-in row-construction sites now also emit
  `grassroots_participant_id` (previously computed internally but never
  serialised) so the frontend has something to submit back.
- **Why no PlayHQ-URL auto-resolution**: investigated and shelved. PlayHQ's
  player-profile pages are a client-rendered SPA behind CloudFront bot
  protection — both plain curl and headless Chromium (proxied through this
  environment) got blocked, consistent with the existing "UK Expansion" note
  elsewhere in this file about Play-Cricket needing a real browser network
  capture to find API shapes. Worse, the example URL used to investigate this
  (`.../game-centre/c226ff54`) carries a short obfuscated code, not the real
  GUID — the same short-code-vs-real-GUID gap already known for game ids — so
  even a successful fetch likely wouldn't yield something resolvable to the
  actual Grassroots participant id without an authenticated API this project
  doesn't have. Building a parser that looks automatic but silently can't
  verify anything would be worse than not building it — hence `claim_note`
  being a plain stored string instead.
- **Frontend**: `MatchScorecard.jsx` gains a `CLAIM` button next to any
  `is_fill_in` row (never `is_redacted` — nothing to claim on an unknown
  identity), gated on `hasCapability(CAP.MANAGE_PLAYERS)` via the same
  inline-on-a-public-page pattern `PlayerProfile.jsx` already uses (the page
  has no other auth surface — `get_scorecard` itself stays fully
  unauthenticated). `ClaimFillInModal` — name field, an existing-player
  search (client-side filter over `adminListPlayers()`, fetched once only
  when `canManage`), and the reference-note field. Also fixed while touching
  this: `PartnershipsSection` used to assume "has a name ⇒ has an id" and
  linked to `/players/${batterN_id}` unconditionally whenever a name was
  present — broke (linked to `undefined`) the moment a fill-in could have a
  name with no id, which this feature introduces; now checks the id first.

<!-- END original CLAUDE.md L14129-14217 -->
<!-- BEGIN original CLAUDE.md L14218-14401 -->
## Scorecard endpoint rewritten to trust Grassroots, not our own DB, for both teams (v8.78.0, Jul 2026)

Reported: a scorecard's header total didn't match its own batting card (e.g.
"30/1" in the header while the card below it showed seven dismissals — the
real score was 135/7), and a bowler occasionally appeared twice with
identical figures, once linked correctly and once as a bogus "FILL-IN" row
with a CLAIM button.

**Root cause of the wrong total**: `get_scorecard`'s live GR-merge (see the
fill-in notes above) decided whether a participant was "ours" by checking
`pid in known_ids` — is this GUID a `players` row *anywhere* in our org —
before ever checking which team's roster they were actually listed under for
*this match*. A player registered with the club who guested for the
opposition that day (confirmed against the raw GR payload: he's listed only
on the opposing team's roster) got swept onto our own card by that check,
which made the innings-total logic think it already had complete data for
that innings and stopped it from ever falling back to GR's own authoritative
total, wickets included.

**Root cause of the duplicate bowler**: GR can report a different
`participantId` for the same real bowler than the one already stored (the
same MyCricket/PlayHQ dual-GUID class of issue documented elsewhere in this
file), and only the batting side of `get_scorecard`'s merge had a name-based
fallback for that case (`_unresolved_roster_pids` → `_nk_to_player`). The
bowling loop and the first-pass batting DNB-detection loop had no such
fallback, so an unrecognised GUID on our own team's roster fell straight
through to the "unregistered fill-in" branch and rendered as a second,
duplicate row instead of resolving to the existing player.

**Fix — inverted the whole function's precedence.** `get_scorecard` no
longer treats our stored `batting_innings`/`bowling_spells` rows as primary
and reaches for Grassroots only to patch gaps. When the live GR fetch
succeeds (true for essentially every non-manual game — the same `/scores/*`
endpoint reaches back to the 1970s), **both** teams' batting, bowling and
innings totals are built entirely from that response. Team membership is
decided purely by GR's own team roster listing for that match
(`our_team_roster_pids`/`opp_roster_pids`, matched on the org's name against
the GR team name — unchanged from before) — never by whether a GUID happens
to match a `players` row. Our own player table is now consulted for exactly
one purpose: `_resolve_linked_id(pid_str, name)` tries the literal id, then a
new `grassroots_id` lookup, then a name-key match, purely to attach a
`player_id` for a profile hyperlink on rows already classified as ours — it
can never move a row to the other side or change its numbers. Innings
totals now uniformly prefer GR's own `numberOfWicketsFallen`/`totalExtras`
for both sides (previously only the opposition innings got this treatment);
bat-only `runs` is still summed from individual rows, never substituted with
GR's full-team `runsScored`, which would double-count extras once the
frontend adds them.

The DB-sourced batting/bowling/totals built earlier in the function are only
swapped in after the entire GR-sourced rebuild completes without error — a
GR outage or any exception leaves the page showing the last-synced copy
instead of erroring, same resilience as before.

**Consequence for the fill-in feature above**: a DNB roster member who
resolves via the new name fallback (like the O'Kane/Singh case) now renders
as a normal linked row instead of a fill-in with a CLAIM button — CLAIM is
reserved for participants who genuinely have no `players` row.

**Verified against the reported game** by replaying the fix's exact logic
offline against the real Grassroots payload (`/scores/matches/{id}` fetched
directly, bypassing the app): the misattributed player's innings now lands
on the opposition card as intended, the header total reads 115+20 extras =
135 runs for 7 wickets (matching GR's own authoritative figures, and
consistent with the winning team's actual chase target), and the duplicated
bowler's figures appear exactly once, correctly linked. Not done this round:
`fielding_stats` stays DB-only in this endpoint (no live GR fielding merge)
— a known pre-existing gap, unrelated to this fix, flagged as a possible
follow-up.

**Follow-up (same day) — the scorecard cache had no expiry.** After the fix
above deployed, the reported game still showed a wrong, DIFFERENT wrong
total ("16/0" this time, with one side's whole batting card missing).
Re-fetching Grassroots directly (repeatedly, with the app's own request
shape) confirmed the live upstream data is correct and has been stable —
135/7, 20 extras, full batting rows both sides — so the corrupted output
wasn't coming from Grassroots or from the rewritten merge logic. It was
`grassroots_scores_client._scorecard_cache`: an in-process, no-TTL,
never-invalidated cache keyed by match id. Once a match's scorecard is
fetched, that exact response is served forever for the life of the backend
process. A club scorer correcting this match on Grassroots' side got caught
mid-save at some point (an innings with its totals present but its batting
rows momentarily empty is the signature — exactly what's visible in the
symptom), and that half-saved snapshot got pinned permanently the moment
anything first requested this match. `get_match_scorecard` now takes a
`_SCORECARD_TTL` of 15 minutes (`get_grade_ladder` already had this pattern
for the same reason — "ladders move ~weekly, an hour keeps the proxy happy"
— the scorecard cache just never got the equivalent treatment), plus a
`_scorecard_looks_incomplete` guard: a response with an innings that reports
real totals but zero batting rows is never cached at all, so a mid-edit
snapshot can't get pinned even briefly — the very next request retries
instead. `force=True` was also added, matching `get_grade_matches`'s
existing param, for any future caller that needs to explicitly bypass the
cache. This bug predates the rewrite above and would have been silently
capping the OLD merge logic's live-GR data too, on whichever match happened
to be fetched during an in-progress correction.

**Second follow-up (same day) — the cache fix above wasn't the actual cause
of the "16/0" symptom; the real bug was a crash.** After the cache fix
deployed, the page still showed the same wrong total. Repeated, interleaved
checks against Grassroots directly and against our own `/scorecard` and
`/scorecard/gr-debug` endpoints proved the upstream data was correct and
stable on every single check, while `/scorecard` was stable and WRONG on
every single check — impossible if the two endpoints (which share the exact
same `get_match_scorecard` call) were both reading live data normally. The
timing gave it away: `/scorecard` took a full ~1-1.5s per request (a genuine
live fetch, not a cache hit), yet still returned the pre-rewrite DB-only
shape (dismissal text truncated to the DB's own short form, the opposition
side entirely absent, extras undercounted at 16 — exactly the sum of our own
bowlers' wides+no-balls, with no byes/leg-byes, which is what the *old*
pre-rewrite code computed from stored rows alone).

Root cause: `org_word = (org.name or "").lower().split()[0] if org.name else
""` dereferenced `org.name` without checking `org` was truthy first. `org`
being `None` is an anticipated, already-handled state two lines above it
(`include_fillins_stats = ... if org else True`) — grade/season resolve
fine but the season's `organisation_id` doesn't always resolve to a live
`Organisation` row. The `AttributeError` this threw was inside the same
`try` the whole rebuild lives in, so it was swallowed by the generic
`except Exception` and silently fell back to the DB-only pre-rewrite
rendering — reproducing the *original* bug this whole fix was meant to
solve, indistinguishable from the outside from "the fix didn't deploy".

Fixed two ways, not just one: (1) the `if gr_data and org:` guard became
`if gr_data:` and the null-unsafe `org.name`/`org.id` reads are now properly
guarded, so the rebuild no longer requires `org` to resolve at all — losing
the org lookup should only mean losing the ability to hyperlink a name to a
profile, never losing the rebuild itself. (2) Team classification (which GR
team is "ours") no longer leans on `org.name` substring-matching as the
*primary* signal at all: it now checks first whether either team's roster
overlaps with names we already have a stored batting/bowling row for on this
exact game (`batting_rows`/`bowling_rows`, queried earlier in the function
regardless of org resolution) — a signal that's true by construction (sync
only ever writes rows for our own team) and doesn't depend on the
grade→season→org chain resolving at all. `org_word` matching is now only the
fallback for a game with zero prior synced rows to compare against (i.e. the
very first time it's ever viewed). Verified offline against the real
payload with `org_word` forced empty (simulating the exact failure): the
DB-overlap signal alone correctly picks Mulgrave as "ours" (11/12 roster
names match) with no org lookup involved at all.

**The pattern worth remembering**: a broad `except Exception` around a large
rebuild is good for resilience against a flaky upstream, but it also hides a
genuine bug in the rebuild itself behind the SAME "fall back to the old
data" behavior — from the outside, "GR is down" and "our own code just
crashed" look identical. Anything added inside a block like this needs the
same null-safety discipline as the rest of the function, since a silent
`except` won't surface a shortcut taken in a hurry.

**Third follow-up (same day) — the org fix above deployed clean but the bug
was STILL live; this was the real remaining cause.** After confirming (via
`docker exec ... grep`) that the org-safety fix was genuinely running in the
container, the page still showed the exact same wrong numbers. The container
logs (`docker compose logs betterstats-backend`) had the answer directly:
`sqlalchemy.exc.ArgumentError: Column expression, FROM clause, or other
columns clause element expected, got <property object at ...>` on
`select(Player.id, Player.grassroots_id, Player.display_name)`.
`Player.display_name` is a Python `@property` (`display_name_override or
name`, see the `Player` model in `models/db.py`), not a mapped column —
accessing it at the class level (as `select()` does) returns the property
descriptor object itself, not something SQLAlchemy can query. This has
nothing to do with `org` or team classification; it's a straight query bug
in the player-linking lookup added by the original rewrite, and it fired on
every single request, every time, regardless of which of the two prior
fixes was live — which is exactly why "no change whatsoever" kept being the
honest, correct observation from outside. Fixed by selecting the two real
columns behind it (`display_name_override`, `name`) and computing the same
`or` fallback in Python. No offline test caught this because the earlier
verification replayed the row-construction logic in plain Python against a
hand-fetched JSON payload — it never touched a real SQLAlchemy `select()`,
so a query-construction bug like this one was invisible to it. `py_compile`
doesn't catch it either, since `Player.display_name` is syntactically valid
Python; the error only exists at the SQLAlchemy-semantics level and only
throws when the code path actually executes.

**Diagnostic order that actually worked, for next time**: (1) confirm the
deployed code is genuinely the code you think it is (`docker exec ... grep`
for a distinctive string — cheap, and rules out an entire class of "is my
fix even running" confusion in one command); (2) if the code IS current and
the bug persists, go straight to `docker compose logs <service> --since Nm |
grep -A 30 "<your own log line>"` rather than re-reading the source again —
a real traceback finds a bug in seconds that a fourth static read of the
same function won't.

<!-- END original CLAUDE.md L14218-14401 -->
<!-- BEGIN original CLAUDE.md L14402-14593 -->
## Match scorecard page redesigned around the SC3 Dashboard layout (v8.79.0, Jul 2026)

Once the data fixes above were confirmed correct against the live site,
`MatchScorecard.jsx` was restructured to follow the layout of BetterSocials'
`SC3_Dashboard` share-card template (`frontend/src/social/cricket-templates.jsx`),
per direct request — toss and Player of the Match were dropped from the
adaptation since neither is data we hold (no toss column, see the "UK
Expansion" note elsewhere in this file on why toss isn't captured from the AU
`/scores/*` feed either; no MOTM field anywhere in the schema).

- **`MatchHeader`** shrank from a 3-column hero strip with giant score
  numbers to a single lean meta card: grade/season on one line, the result
  pill + `{winning_team} won by N wickets/runs` on the next (margin computed
  client-side by `marginText()` from the two innings' own totals — chasing
  side won ⇒ `10 - their_wickets` wickets in hand; defending side won ⇒ the
  runs difference — since the backend has no pre-written margin string), date
  + venue off to the side. The old toss/umpires strip is gone (those fields
  are never populated).
- **`BattingCard` + `BowlingCard` merged into one `TeamCard`** — matching
  SC3's actual per-team layout: a badge (initials, since we hold no team
  logos) + innings label + team name + big score in the card header, the
  batting table with extras inline underneath, then — nested in the SAME
  card, not a separate row further down the page — the opponent's bowling
  figures, labelled `"{OPPONENT} BOWLING"`. This maps directly onto the
  existing data shape: `innN.bowling` was already "whoever bowled during this
  innings" (i.e. the opponent's figures), so nesting it under `innN`'s own
  `TeamCard` needed no new field, just moving where it renders. Each card
  also now shows overs faced next to the innings label (`sumOversBalls` +
  `ballsToOversStr`, previously computed only for the old header's now-removed
  RR line — reused rather than left dead).
- The main render dropped its "batting row, then a separate bowling row"
  two-`<div>` structure for a single side-by-side grid of two `TeamCard`s.
  Fall of wickets and partnerships stay as their own full-width sections
  below, unchanged — SC3 doesn't have either, but nothing here asked for
  their removal, and dropping working features wasn't part of the brief.
- **Verified visually, not just by build.** `npx vite build` alone would only
  catch syntax errors, not a wrong layout — so the local dev server's `/api`
  proxy was pointed at the live production API for one throwaway session
  (`vite.config.js` target flipped to `https://betterat.cricket`, restored
  after), and the actual rendered page for the reported game was screenshotted
  via the `playwright` CLI. Confirmed against play.cricket.com.au's own page
  for the same match: 135/7 and 136/4 in the right cards, "Mulgrave Brian
  Bolton Realty won by 6 wickets" computed correctly, 35.0 / 31.3 overs
  matching CA's own display, opponent bowling nested correctly under each
  team with no duplicate rows.

### Club crests + match-summary header restored (v8.79.1, Jul 2026)

Two follow-ups on the SC3 redesign above, per direct request.

- **Team logos, live from Grassroots.** `get_scorecard`'s existing GR-merge
  already fetches `teams[]` for roster/name matching — it now also pulls a
  logo per team into `gr_team_logo_by_id`. The team object itself carries no
  logo field; a live payload check found it nested under
  `owningOrganisation.logoUrl` (the grade-level "team" — often a sponsor name
  — is owned by the actual club, which holds the crest). A bare
  `logoUrl`/`logo`/`imageUrl`/`image` fallback chain is kept on the team
  object itself too, matching the existing precedent in
  `admin.py::build_team` (the BetterSocials match-import) for a
  differently-shaped response. For whichever side is ours, our own uploaded
  org logo (`org.logo_url`, else `/images/organisations/{id}/logo` if we
  hold the raw bytes — same precedence `social_rounds.py::_club_dict` uses)
  takes priority over GR's, since it's controlled and always-available when
  set. Threaded onto `innings_totals[n].logo_url` alongside the existing
  `batting_team` name, so the frontend reads it the same way. Neither source
  is guaranteed present — a hotlinked hit can 404 — so `TeamBadge.jsx`'s
  `<img>` falls back to an initials badge on `onError`, the same graceful
  degradation BetterSocials' own share-card templates already rely on.
- **`MatchHeader` restored to a full match-summary strip** — the 3-column
  HOME/RESULT/AWAY hero from before the SC3 rewrite, kept alongside the
  competition line and computed winning margin the rewrite added. Each side
  now also carries its crest (`TeamBadge`, shared with the per-team cards
  below) next to the team name. The per-team `TeamCard`s are unchanged; the
  header duplicating their score is intentional, not a regression — the
  reference site itself (play.cricket.com.au) shows the same score both in
  its top summary and again in the innings detail below.

### Winner clarity + explicit home/away-vs-batting-order split (v8.79.2, Jul 2026)

Feedback on v8.79.1: the winner wasn't obvious at a glance, and the two
sections' ordering rules needed to be pinned down explicitly rather than
left implicit. Per direct instruction: `MatchHeader` stays home-left/
away-right always (unrelated to who batted first or who won); the `TeamCard`
row below it stays ordered by batting sequence (1st innings left, 2nd
right) — this was already how it worked, since `inn1`/`inn2` in the main
component come from sorted `inningsNums`, but nothing said so explicitly
before, which is how the header nearly ended up matching it instead
(reverted mid-build after being pointed out).

- **`WinnerTag`** — a small green "✓ WON" pill (reusing `--pb-positive`,
  the same win-green `ResultPill` already uses for `WIN`), rendered next to
  the winning team's name in both `MatchHeader`'s `Side` and `TeamCard`,
  plus a light green tint on that side's background in both places. Winner
  match is `teamsMatch(game.winning_team, teamName)`, computed independently
  in each component off the same `winning_team` string — no shared state
  needed since both already receive it (`MatchHeader` via `game`, `TeamCard`
  via a new `winner` prop threaded from the main component).

### Cross-club player leak in scorecard team classification (v8.79.3, Jul 2026)

Reported on a DIFFERENT match (Applecross 1st XI vs Pentagon-NBCCC 1st XI):
both teams' crests showed as the same club's logo, and most of Pentagon's
batters rendered as "FILL-IN" with a CLAIM button — except two of them, who
showed as fully linked Applecross players.

**Root cause**: `_our_tid` (get_scorecard's "which GR team is ours" decision,
see the rewrite above) tries the DB-overlap signal (does either team's roster
overlap names we already have a stored row for on this exact game) before
org-name matching. Two of Pentagon-NBCCC's players — real people who had at
some point also played for Applecross — had old `batting_innings` rows
already stored under Applecross for this exact game (their own separate
data-integrity issue, not fixed here — see below), so DB-overlap scored
Pentagon-NBCCC 2 and Applecross 0, and `max()` picked Pentagon-NBCCC as
"ours". Every one of their actual teammates then correctly failed to
resolve against Applecross's roster and rendered as a fill-in, while the two
contaminated names resolved to their (real, but wrong-context) Applecross
`players` rows — and the crest swap followed directly from the same
misclassification.

**Fix**: swapped the precedence — org-name matching is now the PRIMARY
signal (it can't be fooled by a few contaminated rows the way a raw overlap
count can), with DB-overlap only as the fallback for when org itself can't
be resolved at all (the original `org.name`-crash scenario two sections up).
Verified offline against the real payload for this match: org_word alone
correctly picks Applecross even with the 2-vs-0 contaminated overlap still
in play.

**A deeper, separate bug found while investigating**: `get_game_fall_of_wickets`
and `get_game_partnerships` (`services/aggregations.py`) joined `players` on
`player_id` with **no organisation scoping at all** — a fall-of-wicket or
partnership row whose stored `player_id` happens to belong to another club's
roster (the same "shared GUID"/prior-registration class of issue as above)
rendered as if it were one of ours. For fall of wickets specifically this
also produced literal duplicate rows per wicket — one correct unlinked row
(GR short name, no `player_id`) and one wrongly cross-club-linked row for
the same wicket, both stored, both returned. Fixed both functions to accept
an `org_id` and scope the `players` join to it (`AND (:org_id IS NULL OR
p.organisation_id = :org_id)`, so a caller with no org context is
unaffected); `get_game_fall_of_wickets` also now deduplicates by
`(innings_number, wicket_number)` after the org-scoped query, keeping
whichever of the two stored rows has a usable name. A row that loses its
link this way and has no stored free-text fallback name renders as
"Unknown" on the frontend (already-existing behaviour) — a real gap, but
never the wrong person's name.

**Not fixed, flagged for follow-up**: `records.py`'s partnership leaderboard
query (`top_partnerships`) requires BOTH batters' `organisation_id` to match
the viewing club — which sounds safe, but isn't, for exactly this case: the
two contaminated players' `players` rows ARE genuinely org-scoped to
Applecross, so a stand like theirs from a match they didn't actually play
for Applecross in can still surface on Applecross's own records page as a
phantom top partnership. This wasn't chased further today — scope is
"how many historical games/players are affected platform-wide", which needs
a proper audit (and likely a sync-side fix, not just a read-side one) beyond
what one reported match justifies investigating alone.

Yearbook generation was previously **100% manual** — two separate admin
buttons (Generate stubs, Generate narrative) plus a Publish button, with the
only automatic step being an at-startup stub-only sweep (`generate_all_stubs`,
called once from `main.py`'s lifespan). A user expected a Full Rebuild to
auto-generate yearbooks for the last 3 seasons; it never had, since nothing in
`sync_organisation`/`hard_refresh_org` ever called into `routers/yearbooks.py`.
This was a documented-but-unbuilt idea (`docs/self-serve-trial-onboarding-plan.md`
Decisions 12/13, Phase 22 — scoped there to the not-yet-built self-serve
onboarding wizard, not the existing per-club rebuild button), not a regression.

- **`routers/yearbooks.py`**: `generate_narrative` was split into a thin route
  plus a reusable `_generate_narrative_core(db, org_id, season_id)` (same
  rate-limit/API-key/import checks, same body) so it can be called directly
  from a background task, not just over HTTP. New
  `auto_generate_and_publish_recent_yearbooks(db, org_id, count=3)`: ensures
  stubs exist, finds the org's last `count` seasons that actually have
  `player_season_stats` rows (`_last_n_seasons_with_stats`, same recency
  ordering as `_season_sort_key`), and per season generates the narrative
  (promoting `ai_draft` → `content_markdown`, since only `content_markdown` is
  what actually renders) and publishes — **unless that season already has
  narrative content**, so a later rebuild never clobbers an admin's hand
  edits. A season is still published even if narrative generation fails (no
  `anthropic_api_key` configured, rate-limited, transient error) — errors are
  caught per-season and logged, never raised, matching the onboarding-plan's
  accepted "auto-publish, no draft gate" call.
- **`routers/club_admin.py::hard_refresh_org`**: the new call sits inside the
  `_run()` background task's **true-success branch only** (right after
  `await finish_sync_run(run_id, stats)`, not the "wiped but 0 matches came
  back" error branch), in its own `try/except` with a fresh
  `async_session_maker()` session — mirrors the existing post-sync `ANALYZE`
  block's isolation pattern, since a yearbook failure must never look like a
  sync failure (the sync's success has already been recorded).
- **Scope, per direct instruction**: Full Rebuild only — plain "Sync Now" does
  not trigger this (rebuild is the "real completion signal" the shelved plan
  called for; a routine weekly sync isn't).

<!-- END original CLAUDE.md L14402-14593 -->

## The scorecard never drew its fielding (v9.100.3, Sep 2026)

Reported by Shoalwater Bay: no catches on a 1992-93 B Grade scorecard. Their file (`manual_games_scorecards.csv`) has that season's 17 B grade matches, 16 with catch or stumping rows and 54 catches in total, credited to individual players.

- **The data was imported and the API returned it.** `get_scorecard` has always sent `fielding`; `MatchScorecard.jsx` never read it. Synced games look fine only because Cricket Australia writes the catcher into the dismissal text (`c Smith b Jones`).
- **A scorebook records a tally, not a per-wicket catch.** The archive says how many catches each player took in the match and never which batter each one dismissed, so `dismissal_type` is a bare `c`. `FieldingSection` draws the tally. Only columns somebody has a figure in are drawn, most dismissals first, a fill-in is listed unlinked, and nothing is drawn where nothing is recorded.
- **`catches_wk` is on the payload now**, alongside `catches`. The CSFW converter puts a keeper's catches in `catches_wk` with `catches` blank, so the section shows `max(catches, catches_wk)`.
- **Driven in Chromium** (`frontend/verification/verify_scorecard_fielding_browser.mjs`, 23: the columns, the keeper, the ordering, links, dashes, nothing drawn for an empty or older payload, a fill-in, no sideways scroll at 390px) **with a control run**: 4 fail, reporting rather than crashing.
- **A screenshot caught what the checks did not:** the first cut used `border-t pb-hairline`, which is not a class, so the row dividers rendered white. `pb-hairline-t` is the real one.

### A club that shares a first word, and a match read from the wrong club's side (v9.111.0)
Reported (North Perth, trial): North Beach women's fixtures in their Fixtures; a game against Applecross opening as a loss with Applecross's site; "1st Team Round 3" showing wrongly.
- Cause 1: `club_match_keys` returns the short name, the full name AND the first word of the name, and every caller tested `any(k in team_name)`. "north" is in "North Beach". Used by `get_grades_fixtures`, `routers/fixtures._derive_sides`, `social_rounds` (fixtures, results, reference round, rank), `social_match_lookup`, `lineups.our_team_index`, the two ladder highlights, `iq` ladder, `fantasy_engine` round spans, and `games.get_scorecard` (`org_word`). `_derive_sides` tested HOME first, so "North Beach v North Perth" came back HOME with North Perth as the opponent, and `_match_team` then matched on the wrong side. A sponsor-named side ("Fieldmasters 1st Grade") has none of the club name and was dropped by the same filter.
- Now: `services/club_match` is the one answer. A team is the club's by its owning organisation id when the payload has one (`side_is_club`, `fixture_side`, `team_is_club`), our `organisations.id` being the CA org GUID. Name is the fallback only for a side with NO id, whole words, the fuller name beating the shared word. `get_grade_results` now carries `home_org_id`/`away_org_id` like `get_grade_fixtures`. `get_grades_fixtures(..., club=org)`; `match_keys` stays for a caller with no club.
- Cause 2: `get_scorecard` took `org` from the game's season, which is whichever club synced a shared fixture first, then returned `games.result` (that club's verdict), its `organisation_id` (theme, name format, `rememberClubSlug`) and read the GR roster as theirs. Now `GET /games/{id}/scorecard?org=<id or slug>`; `_viewing_club` accepts it only if the game names the club as `home_org_id`/`away_org_id`, or a side name matches AND one of the club's players has an appearance. `_result_for_club` judges `winning_team` (neutral) against the club's side, flips the stored result only as a last resort. Junior hiding still runs against the owner. The frontend sends `?org=` from the link or the remembered club slug (`readClubSlug`). In the GR rebuild `_our_tid` is the team whose `owningOrganisation.id` is the club; `org_word` is used only when no team names an owner.
- Proof: `backend/verification/verify_north_perth_report.py` (53 checks, real Postgres). The previous commit fails 14 of them, including North Beach lit up on the ladder and the page showing Applecross's LOSS.
- Not done: a club whose `organisations.id` is not the CA org GUID (a PlayHQ-only id with no `playhq_id`) would now match nothing by id on a payload that carries ids; the fixtures page would show no games for it. None is known; `club_org_ids` also accepts `playhq_id`.

### The winner was never written for a game created before its result (v9.111.2)
Found by checking North Perth's live site after v9.111.0 (public `/api/games` and `/api/games/{id}/scorecard?org=`): the two 11 Oct T20 games against Applecross still read LOSS for North Perth, who won both (154/7 v 121/5; 83/2 v 81/6; CA's own payload has `isWinner: true` and "won by 48 runs"). `games.winning_team` was NULL on both. The row is created before the result is entered; the revisit self-heal then filled only `result`, from whichever club's sync reached it, and never `winning_team`, so `_result_for_club` and the list's CASE had nothing neutral to judge against and fell back to that club's verdict. Now `sync.winning_team_name(scorecard)` (isWinner, else a WON resultType, else the other side of a LOST) writes it on insert and on every revisit while it is NULL. Whole check on the live data: 103 games, 2 wrong (both these); 2 games with no result are CA ABANDONED washouts, correctly blank. Existing rows heal on the next Sync Now. Also seen live and not changed: ten `Summer 2025/26` season rows and five identical `1st Grade 2025/26` grade rows for the one real season and grade (the list folds them by `grassroots_id`, so the games are not repeated).


## Other clubs' games kept on a club's stored Fixtures (v9.113.15)

Reported again by North Perth after v9.111.0: North Beach fixtures still on their Fixtures list.
- Cause: v9.111.0 filtered the live pull by owning organisation, but rows an older sync had already stored were never cleared. `fixtures_reconcile.find_stale` only drops a row CA no longer lists, and CA still lists every game in the shared grade, so a North Beach v Scarborough row looked current for ever.
- Fix: `fixtures_source.org_grassroots_fixtures_checked` adds `listing["others"]`, the match guids in the grades it read that name BOTH owning clubs with neither ours (`club_match.fixture_is_between_others`, strict: a side with no organisation id never counts, so a sponsor-named side of ours is safe). `fixtures_reconcile.find_foreign` picks stored 'grassroots' rows in that set (any date, never one this sync confirmed, never an already CANCELLED one); they are removed, or kept and set CANCELLED when an XI, draft, votes or a note sit on them (the same `fixtures_with_work` test). Never re-keyed. Runs on the Sync fixtures button, which is the only thing that touches stored fixtures.
- Not fixed: a payload with NO owning organisation ids still falls back to the name test, where a shared first word ("North") scores 1 and counts. Not seen to happen for a club with synced rivals; tightening it would drop legitimate fixtures of clubs whose team names carry only the first word.
- Proof: `backend/verification/verify_foreign_fixtures_and_selection_templates.py` (42 checks, real Postgres); the previous commit fails every fixture check (rows stay, nothing cancelled). `verify_fixture_sync_reconcile.py` harness fixed to use the club's real id as owner (its fake `o-us` id had failed since v9.111.0).

## Stand on the match page, missing from records (Shoalwater Bay, Oct 2026)

Shoalwater Bay Grade D 2017/18: a 204 third-wicket stand (16 Dec 2017 v Warnbro) and a 153 first-wicket stand (17 Feb 2018 v Hillman) show on the match page but not on the records page.
- Why this can happen: the match page left-joins `players` and falls back to the stored `batterN_name`; the records boards require `is_club_innings IS NOT FALSE` and a `players` row in the club for BOTH batters (guide rule 16), and the game must have a grade and season. A stand with one unregistered or fill-in batter, a stand stored as the opposition's innings, or one whose batter row sits under another club is on the card and off the board.
- Added `app/scripts/diagnose_partnership.py` (read-only) to say which filter drops a given stand. Which one applies to these two stands is not known until it is run against the club's data.
- Proof: `backend/verification/verify_diagnose_partnership.py` (10 checks, real Postgres). Its verdict is compared with the shipped `get_records` route for a control stand plus one stand per fault.
- Not changed: the records scoping itself. Letting name-only stands onto the boards is a product decision (fill-in names, `include_fill_ins_in_stats`) and waits on the diagnostic.

Follow-up, same report: the diagnostic found NO stand rows for any Shoalwater game in the two windows (50 games, all grades), so the 204 and 153 were never stored, not filtered.
- Cause: the club's games hold fall of wickets from 2005 (100 to 140 games a year) but stands almost nowhere until 2023 (2022: 2 games, 2023: 60, 2024: 107). The two Grade D games hold 8 and 10 fall of wickets rows and 0 stand rows. Sync derives stands only for a game it stores, and a finished game is read again only to attach missing players (`repair_stored_game`) or, within 14 days, rows (`reread_stored_game`). Nothing rebuilt stands for older games.
- Added `app/scripts/backfill_partnerships.py`: games with fall of wickets and no stands, one scorecard per game through `get_match_scorecard`, `attach_innings_detail` writes per innings only where none exist. Dry run by default; `--limit` (default 100, newest first), `--from`/`--to`, `--pause`. A card whose fall of wickets does not match its dismissals is refused (no stand written) and listed.
- Proof: `backend/verification/verify_backfill_partnerships.py` (18 checks, real Postgres). Control: before the script, the shipped `get_records` route does not list the 204. After `--apply` it does; a re-run adds nothing and does not ask Cricket Australia for the finished game.
- Not verified: the live Cricket Australia call (the check stubs the scorecard), and whether these two cards pass the fall-of-wickets match. The dry run on the club says.
- Open: the same gap probably exists for other clubs with pre-2023 history; run the year summary (games_with_stands per year) before a platform-wide pass.
- First dry run on Shoalwater (2017-12-16 and 2018-02-17): all 13 games, every grade, came back "refused". That uniformity says the cause is systematic, not 13 bad cards, and the first version of the script labelled every zero result "fall of wickets does not match the card" without checking. It now states the real reason per innings (`explain_game`: no club team on the card, batters with a result, fall of wickets v dismissals count, a fall of wicket naming a batter not dismissed, an over-large stand, or stands that derive but have no club batter), and `--explain` dumps the batting and fall of wickets the derivation read. Check count is now 22. Cause still open until the next run.

## Partnerships from a short fall of wickets, and a club can type the rest (v9.129.0, migration 357)

Reported from a club card: six wickets fell, Cricket Australia held four fall-of-wicket rows (wickets 1, 3, 4, 5), so `_derive_partnerships_grassroots` refused the innings (`len(fow) != dismissals`) and no stand reached the records. The club has the rest in its paper scorebook.

- Design check. The idea (use the FOWs that exist) is sound, with one correction to the first reading: with 1, 3, 4, 5 recorded you get stands 1, 4 and 5, not 3, because a stand is `score(N) - score(N-1)` and wicket 2's score is missing. The old comment's worry (a lone 5/215 row being credited to the openers as a 5th wicket stand) came from walking row by row; the new walk keys on the wicket number.
- Who was at the crease: the first two in batting order open, each wicket takes one out and brings the next in. Where the batter out at an unrecorded wicket is unknown there can be several consistent placements; `partial_partnerships.derive_partial` walks all of them (cap 5,000) and keeps a stand only when every one names the same pair. Retirements on the card, more rows than dismissals, duplicates, a batter not dismissed, a backwards score and a stand worth more than its batters scored plus 50 all refuse the innings.
- A complete card still takes the untouched row-by-row path, so nothing already derived changes. Games already stored short: `backfill_partnerships` selects them (FOW, no stands) and now derives their stands; its `--explain` reasons were reworded (`N of M wickets recorded ...`; `N fall of wickets v M dismissals` only when there are MORE rows than dismissals).
- Editing. `routers/game_fow.py` (`GET /games/{id}/fall-of-wickets/editor`, `PUT/DELETE .../{innings}`), `services/fow_overrides.py`, `fow_overrides` table (`fow_override_ddl.py`, migration 357, mirrored in the lifespan), `FallOfWicketsEditor.jsx` opened from the Fall of Wickets card (`EDIT`, or `ADD` when none), `is_manual` added to the scorecard payload. Typed rows are kept apart from the synced ones and re-applied after a Full Rebuild. `attach_innings_detail` gained `replace_innings` (an innings the caller cleared on purpose is written even when another club's stand remains), and its inline club-innings test became `is_club_innings_of`.
- Found by the run, not the design: `attach_innings_detail` skips an innings that already holds ANY partnership row, so a stand by another club's player in the same innings blocked the club's own from being written after a save. Fixed with `replace_innings`; covered by the shared-innings check.
- Proof: `verification/verify_partial_partnerships.py` (23 checks, pure; control against the previous `sync.py` reports the reported innings as `[]`), `verify_fow_overrides.py` (46 checks, real Postgres: short card, editor, six stands 73/77/181/25/25/19 reaching `get_records`, every refusal writes nothing, Full Rebuild survival, reset, another club's stand kept), `frontend/verification/verify_fow_editor_browser.mjs` (24 checks in Chromium with the API stubbed, request on the wire, 390px), `verify_backfill_partnerships.py` updated (the old "mismatch" card was a short card, now a stand source; over-count card keeps the refusal), `verify_reread_incomplete_game.py` and `verify_diagnose_partnership.py` unchanged and passing, `audit_route_access` passes.
- Not verified: the live Cricket Australia call and a real Full Rebuild on the server (the rebuild is simulated by deleting and re-storing the game, then `apply_in_sync`); the sync hook sits in the new-game branch of `sync_grassroots_game_level_data` and is exercised only through `apply_in_sync`.
- Open: scorebook and CricketStatz derivers still refuse a short fall of wickets; the opposition's innings is not editable; no unbroken last stand for a synced card.

### Backfill for every synced club (follow-up to v9.129.0)

Asked for after the first dry run on one club: backfill every synced club. Reading the script first found two defects that a platform run would have hit hard, both reproduced against the previous script before fixing:

- A game the derivation REFUSES stays selected (only a game that gets stands drops out), so "run it again" re-asked the same refused games for ever and a capped walk never moved on (control: three `--limit 1` runs asked for the same game three times, 1 distinct).
- The selection was game-level (`NOT EXISTS` any partnership row), so on a fixture between two synced clubs the first club's stands closed the game to the second club and its innings was never written (control: the second club's innings stands stayed empty and the game was never offered to it).

Changes to `app/scripts/backfill_partnerships.py`: keyset walk (`played_at::date DESC, id DESC`) with a `--resume club|date|game` token printed when a run stops at its limit; per-club candidate test (no stand holding one of the club's own players); `all` walks every active club that has a candidate, in club-id order, under one `--limit` for the whole run. `--limit` is now the most games asked of Cricket Australia in a whole run, not per club.

Proof: `verify_backfill_partnerships.py` (38 checks, real Postgres): a walk with `--limit 2` and `--resume` asks each candidate once and ends; a malformed token is refused; the shared fixture gets both clubs' innings (10/10/204 and 30/20) with ours untouched; `all` honours one limit across clubs and walking it one game at a time asks nothing twice. Control as above.

Not verified: a real platform-wide run. At 0.4 s a game, thousands of games take hours; run it in a long-lived session and use `--resume`. Name-only stands (fill-ins with no player id) do not count as "the club has stands here", so a game whose only stands are name-only is offered again and reports no stand written.

### Backfill undo, and the new-club check (follow-up to v9.129.0, migration 359)

Asked: Applecross wants to try the partnerships and may want to roll back; is that easy? And does a new club's sync now pick partnerships up? Reading the script first found it broke repo rule 7 (a script that changes stored data leaves an audit entry the club can undo): `partnerships` has no source or time column, so nothing said which rows the backfill had written and a rollback could only guess.

- `partnership_backfill_log` (migration 359, `services/partnership_backfill_ddl.py`, lifespan mirror): one row per game written to, with the inserted `partnerships` and `fall_of_wickets` ids, written in the same transaction as the rows (a run killed half way is still undoable; a log write that fails rolls the game back). No FK to `games`. `backfill_partnerships <club> --undo [--since D] [--apply]` deletes exactly those ids, skips rows already gone, stamps `undone_at` (rows are never deleted), and writes `audit_events` rows (`area='scorecard'`, actions `backfill_partnerships` and `backfill_partnerships_undo`). It takes one club, never `all`.
- The ids are NOT kept in the audit row's `detail`: the Audit History list returns `detail` for every row and a big run holds thousands of ids.
- A run made before 359 (Gosnells' first applies) was not logged and cannot be undone this way.
- New club: `sync_grassroots_game_level_data`'s new-game branch calls the same deriver, so a first sync or Full Rebuild stores partnerships, short fall of wickets included, with no backfill. `verify_new_club_partial_fow_sync.py` drives that function for a club with no games. Not covered: a game first stored short and completed on Cricket Australia later keeps its partial stands (`attach_innings_detail` writes only where an innings has none).
- Proof: `verify_backfill_partnerships.py` now 58 checks (the 38 earlier plus the log holds exactly the written ids, dry-run undo deletes nothing, undo removes exactly them, a stand typed afterwards and the normal sync's stand survive, another club's log is untouched, a second undo finds nothing, a failing log write leaves no stands, and trying again after an undo works); control against the previous script fails on "the script has no --undo". `verify_new_club_partial_fow_sync.py` (7 checks, real `sync_grassroots_game_level_data`); control against the `sync.py` from before v9.129.0 gives no stands for the short card (`[]`).


One side batted (24 Oct 2026): Payneham's admin resolving a double found the synced card of "Payneham 3 v Eastern Suburbs 2" (2 Feb 2014 in the scorebook, 9 Feb in Cricket Australia) showing 320 and the Eastern Suburbs crest under Payneham 3. The innings table below was right ("Eastern Suburbs 2, 320"); the header was wrong. Cause: `MatchHeader` decides home or away from the batting team's name through `sidesSwapped`, but only `if (sideB.length ...)`, and a drawn two-day game in which only one side batted has no second side, so the lone innings went to home. Reproduced in `verify_scorecard_innings_browser.mjs` with the club's own payload shape; fixed by testing `sideA.length`.

Merged player shown as FILL-IN (26 Oct 2026): a merged-away player (Shaylyn Johnson kept as Shaylyn Wijesinghe) still read FILL-IN on the synced card for a game where the team sheet carried the removed id. `get_scorecard._resolve_linked_id` tried the literal id, `grassroots_id`, the name alias and surname plus initial, never `merge_logs`; the alias is the FULL name and the card row is "S Johnson", so it missed too. Fix: `_live_merge_redirects` (live merges, chains followed, dangling dropped through `merge_redirects.drop_dangling`, savepoint, never raises) is tried after `grassroots_id`, by raw GUID and by `uuid5(org, guid)`; then `player_aliases.short_name_alias` matches an initial-and-surname row against a two-word alias, only when one player holds it. Not run against a live database from this sandbox; check by opening the card after deploy.

Short fall of wickets never completed (15 Nov 2026): Applecross 10th XI v CVPCC Fourth XI. Cricket Australia's finished card holds Applecross 1-4 Abbas, 2-212 Doloswala, 3-251 Daddow, 4-280 Caporn (and seven wickets for CVPCC), so the second wicket stand is 208. The match page said "1 of 4 wickets recorded" and "1 of 7", and the partnership records had only the 4 run opening stand. Why: sync stores fall of wickets and stands once, when it first stores the game. `attach_innings_detail` (the re-read) writes an innings only where the game has NONE, so one stored row closed it off for ever; `recent_games_without_detail` selects only a game with no fall of wickets at all; `card_figures_refresh` is figures only. The scorecard route draws batting live from CA but reads wickets and stands from our rows, which is why the card looked complete beside an empty record. The archive's own v9.129.0 note listed it as "Not covered".

- `participant_relink.complete_innings_detail` (called from `reread_stored_game`, COMPLETED cards only): per innings, adds the wickets the game lacks; adds a stand the full list gives, with one of the club's players in it, at a wicket with no stand; restates `runs` and the batters' scores only on a stand held for the same two held players (they were worked out while the card was short or a batter was still in). Never deletes; skips an innings in `fow_overrides`; a stand of another pair is untouched. `_stand_batters` is the one batter-resolution rule, shared with `attach_innings_detail`.
- `recent_games_short_fow`: recent (14 days) COMPLETED game whose stored distinct wickets in an innings are fewer than `games.innings_totals` says, no `fow_overrides` for the club. Guarded in its own try in the sync so a failure there cannot empty the other selectors' ids. Not covered: a game stored in play has stale `innings_totals`, but its COMPLETED read goes through `reread_stored_game` anyway; a game older than 14 days (the partnership backfill only selects games with no stand for the club).
- Proof: `verify_short_fow_completed_card.py`, 21 checks through `sync_grassroots_game_level_data` (an incremental run, `since` = yesterday) on a real Postgres: the game stored on wicket 1 of 4 and 1 of 7 gets all eleven wickets and stands of 4, 208, 39 and 29, the opening stand keeps its id and takes the final scores, a second run adds nothing and does not read the game again, a LIVE card adds nothing while the same card called COMPLETED would, a typed innings, a 40 day old game and a stand held for another pair are left alone. The seeded games carry batting rows and a winning team so no other re-read rule selects them. Control against the previous commit: 9 of 21 fail, on exactly the wickets, the 208 stand and the re-read. `verify_new_club_partial_fow_sync.py` (7), `verify_fow_overrides.py` (46) and `verify_partial_partnerships.py` (23) still pass. `verify_reread_incomplete_game.py` has 3 failures on the previous commit as well (its seeded games hold a WIN with no winning team, so the any-age missing-winner rule reads them): not caused by this change, not fixed here.

Short fall of wickets, older games (15 Nov 2026, same release): the sync fix only reaches the last 14 days, and the script's default walk never offers a game that already holds a stand of the club's own players (wicket 1 of 4 gives one), so older short games were out of reach of both.

- `backfill_partnerships --short`: same walk, `--limit`, `--resume`, 359 log, audit entry and `--undo`, with a different candidate query (`_SHORT_CANDIDATE`): synced COMPLETED games where an innings holds fewer distinct wickets than `games.innings_totals` says, OR (no totals) fewer than the club's own batting rows show out, with no `fow_overrides` for the club. Any age, narrowed by `--from` / `--to`. It calls `complete_innings_detail(..., restate=False)`: INSERT ONLY, because the log records inserted ids and a restated figure could not be taken back. So a held stand keeps the stale batter scores it was stored with (the sync's re-read restates them; the script does not). The resume token does not carry the mode: pass `--short` again.
- `v_effective_games` has no `innings_totals`, so the query joins `games`. `list_clubs(short=True)` offers every club with a COMPLETED synced game in range and `select_games` decides.
- Proof: `verify_backfill_short_fow.py`, 21 checks driving `run()` and `undo_club()`: the default walk still offers none of these games; the six short games (5, 5, 5, 40, 300 and 400 days old, one by batting rows only) are asked for, the full and the typed ones are not; a dry run writes nothing and no log; a limited walk resumed with its token asks each once; apply adds 14 stands and 45 wickets, logs exactly the inserted ids, leaves held stands and the other pair's stand untouched, and writes the audit entry; a second run adds nothing; the opposing club has nothing; undo removes exactly 14 and 45 and the games are short again. Control: the previous script has no `short` option. `verify_backfill_partnerships.py` (58) and `verify_short_fow_completed_card.py` (21) still pass.

## v9.145.0: Unbroken and retired partnerships in the fall of wickets editor (17 Nov 2026)

Reported by Piara Waters, a newly onboarded club: an unbroken last partnership could not be recorded against its match, and women's games (which retire batters at a set score) could not record the partnerships a retirement ends. The club had typed all of these as hand-typed partnership records, which cannot open the scorecard.

- Why the old code could not: `sync._derive_partnerships_grassroots` only knows wickets. The unbroken last stand has no wicket, so it was never derived. A retirement ends a stand with no wicket, so the walk paired the wrong batters from then on. Where Cricket Australia wrote the retirement as a fall-of-wicket row (as on women's cards) the row count beat the dismissals and the whole innings was refused. The control run shows both: the women's card gives no stands, and typing its four real wickets on the old code pairs Hall with Bivens for 90, which never happened.
- `fow_override_breaks` (migration 389, `services/stand_breaks_ddl.py`): `kind` `retired` or `unbroken`, `after_wicket`, `score`, raw CA `participant_id`. No FK to `games`, for the Full Rebuild reason `fow_overrides` gives. Saved and cleared with the typed wickets; Reset removes both.
- `services/stand_breaks.derive` walks wickets and retirements in the order they happened (retirements after k wickets by score, then wicket k+1), then the unbroken stand. Rules: every wicket typed with score and batter; batters in batting order; a retired batter returns once everyone else has batted, in the order they retired; a stand a retirement ended keeps its wicket number (two 3rd-wicket stands); scores never go backwards; a stand is capped at the two batters' scores plus `_MAX_STAND_EXTRAS`. Anything else raises `WalkRefused` with a sentence a club can act on.
- `fow_overrides.overlay` puts typed breaks on the innings as `_standBreaks`; `participant_relink._innings_stands` picks the deriver. `attach_innings_detail` writes `is_unbroken`. `complete_innings_detail` skips an innings with typed breaks too (`typed_innings`).
- The PUT route runs the walk BEFORE saving (`clean_breaks`), so a save that cannot give stands is a 422 with the reason, not a silent nothing.
- `partnerships.is_unbroken` and `manual_partnerships.is_unbroken` (nullable, NULL is "the source does not say"), appended LAST to `v_effective_partnerships` in `superseded_ddl` and in `main.py`'s early copy of the view. That early copy runs before `superseded_ddl`, so `main.py` runs `stand_breaks_ddl.COLUMN_STATEMENTS` right before it; otherwise the second boot would try to replace the view with fewer columns and fail.
- The editor opens a card whose fall-of-wicket row names a batter who is not out on the card with that row moved into the retirements and the real wickets renumbered (a draft, nothing stored).
- `get_game_partnerships` and all three Records partnership queries carry the flag; the match page and Records show `*`.
- Harness: `verification/_view_ddl.py` appends `is_unbroken` to the partnerships view it builds when `superseded_ddl` carries it. It still builds the migration-147 definition, not the source-paired one production runs: pointed at the production definition, `verify_records_partnership_grade_names`'s alias-grade timing check takes 8 to 12 s on both the old and new code. Left as a follow-up.
- Proof: `verify_stand_breaks.py` 30 checks (control on the previous commit: 6 pass, 24 fail on exactly the reported behaviour); `verify_fow_overrides.py` 46, `verify_short_fow_completed_card.py` 21, `verify_backfill_short_fow.py` 21, `verify_new_club_partial_fow_sync.py` 7, `verify_partial_partnerships.py` 23, `verify_records_partnership_game_link.py` 11, `verify_club_records.py` 93 all still pass; browser `verify_stand_breaks_and_tags_browser.mjs` 37.

## v9.145.3: A retirement before the first wicket (18 Nov 2026)

Piara Waters entered two women's innings with retirements: the mid-innings one saved, the first-wicket one failed. The walk itself always accepted `after_wicket = 0`. The failure was the editor's draft: Cricket Australia lists an opener who retires at 0 down and later returns and is out TWICE in the fall of wickets (the retirement as wicket 1, the real wicket last). `suggested_breaks` only moved a row whose batter is not out on the card, so the editor opened with her out at two wickets and the save was refused ("entered as out at two wickets"). Now a row whose batter is named again further down is the retirement and the last one is the wicket. A new retirement row also starts at "0" wickets down, so leaving the box alone is not refused. Proof: `verify_stand_breaks.py` 35 (section 6 drives the editor's draft through the save: stands 30*, 20, 30, 30; she bats with Hall, then returns with Sweet).

## v9.161.0: Both clubs linked on a match between two BetterCricket clubs (28 Nov 2026)

Asked for on a live match page: when both teams are BetterCricket clubs, the opposition's players have profiles too, so link them and let people jump between clubs. Before this, `get_scorecard` only ever resolved the viewing club's side; every opposition row was `player_id: None`.

- The resolver setup that sat inline in `get_scorecard` is now `_club_link_resolver(db, club, pid_to_name, exclude_ids)` (module level, with `_score_name_key`). Our side calls it exactly as before; nothing about our side's matching changed.
- For each non-our GR team whose `owningOrganisation.id` is a club we hold with a live public site (`_other_bettercricket_club`), a second resolver is built against that club's players. Players hidden from this viewer (`is_public` false unless the viewer can see the club's private data, plus `public_junior_hiding().player_ids`) are excluded so a link never lands on a 404 or names a hidden player. Opposition batting, bowling and did-not-bat rows go through `_opp_link`. Only links change: no row moves team, no figure changes.
- `innings_totals[n].club_slug`: the viewing club's slug for our innings, the other club's for theirs, else null. `MatchScorecard.jsx` `ClubName` links the side name in `MatchHeader` and `TeamCard` to `/{slug}`. Player links needed no frontend change: `/players/:id` is global and the profile themes itself to the player's own club.
- Not covered: fall of wickets, partnerships and fielding are still read scoped to the viewing club, so opposition names there stay unlinked.
- Proof: `verify_cross_club_scorecard_links.py` 27 checks (control on the previous `games.py`: 16 pass, 11 fail on exactly the new links and slugs; our-side checks pass on both). `verify_scorecard_innings_total.py` 15/15 and `verify_hide_juniors.py` 67/67 on both. `verify_north_perth_report.py`, `verify_participant_relink.py` and `verify_manual_scorecard.py` fail identically on old and new code for harness reasons (stale `fake_grade_fixtures` signature, a commit missing from a shallow clone, a hard-coded port). Browser: `verify_cross_club_scorecard_browser.mjs` 12/12, including 390px.

## Fill-in Players: add a fill-in's figures from one game (v9.170.14)

Asked for: a club had a fill-in for one game and wanted their figures counted, with the same "paste the match link" jump as Captains and Venues. Sync only stores rows for players the club holds (`our_team_pids`), and `POST /players/claim-fill-in` made the player but never stored the game, because a finished game older than the re-read window is only revisited for missing players when sync happens to fetch it again.

- `services/fill_in_stats.py`: `sheet()` reads the live card's club team(s) and gives each participant a status (`stored`, `missing` = held but no appearance on the game, `fill_in`, `hidden`), using `participant_relink._org_maps/_known` plus the full-name tier so "held" means what sync means. `add_stats()` makes the record with sync's identity (`claim_participant`: raw GUID as id, `uuid5(org, guid)` only on a cross-club clash), stores the rows through `participant_relink.attach` (rows only, an orphan name-only fielding row is given its player), writes an `audit_logs` row, and for a link to an existing player calls `_merge_players_core` AFTER the rows are stored, so the merge log carries them and Undo puts them back, and the merge redirect sends the GUID to the kept player on later syncs.
- Refused, writing nothing: a typed/uploaded/imported game (`source != 'api'`), a hidden participant, someone not on the club's side, someone already counted, linking to a player already on this card, and a game whose club side sync has not stored yet (rows added first would collide with sync's own inserts, see `participant_relink.plan`). Linking to a player with a different game the same day returns 409 `same_day_clash` until confirmed.
- Routes: `GET /admin/fill-ins/lookup?link=` and `POST /admin/fill-ins/add`, cap `MANAGE_PLAYERS`, one cached Cricket Australia request each. PlayHQ links offer a list to pick from via `_playhq_choices`. `claim-fill-in` takes an optional `game_id` and stores that game too; a refusal comes back as `game_stats.note` and never fails the claim.
- Frontend: `pages/admin/AdminFillIns.jsx`; `MatchLinkFinder` takes a `lookup` prop and `label`; the match page's Claim modal sends `game_id`.
- Checks: `backend/verification/verify_fill_in_stats.py` (43; the previous commit fails 37, the 6 it passes are "nothing written" checks), `frontend/verification/verify_admin_fill_ins_browser.mjs` (19).
- Not done: a synced game hidden behind a paired import the club preferred (`pair_prefers_import`) is not in `v_effective_games`, so the lookup says it does not hold it. Partnerships and fall of wickets are not rebuilt for the added player (same as the relink); a Full Rebuild writes them.

## Hidden (********) fill-ins linked to a player (v9.170.15, migration 412)

Asked for: a hidden junior at the top of the order was a fill-in the club knew (Emily Ballantyne); link them, and be able to take it off later if she registers, the way manual stats can be removed.

- A hidden participant carries CA's shared placeholder id (`participant_names.is_placeholder_id`), so claim-and-merge by id would give one player every hidden row on every card. The link is anchored to a BATTING SLOT in the club's first innings instead: `fill_in_hidden_links (organisation_id, game_id, innings_number, bat_order, player_id, row_ids, removed_at)`, no FK to `games` (Full Rebuild), one live link per slot (partial unique index). DDL in `services/fill_in_link_ddl.py`, run by alembic 412 and the lifespan. On `merge_carry.CARRIED`, so a merge moves it and Undo moves it back.
- What a link takes (`fill_in_stats._plan`): the anchor batting row and an appearance; ONLY when the club side has one hidden player, also the hidden batting rows of the club's later innings and the hidden bowling and fielding rows in the other side's innings. Never the opposition's hidden batters. Rows are written by `participant_relink.attach` on a copy of the card where the taken rows carry a marker id (`_plan_card`), so row building is the sync's own.
- `row_ids` records exactly what the link wrote, refreshed on every apply. `reapply_in_sync` runs in sync's new-game branch beside `fow_overrides.apply_in_sync` (savepoint). It writes nothing when the slot is no longer hidden (the card now names the batter, so sync attributes it) or the player already has rows on the game.
- Remove (`POST /admin/fill-ins/links/{id}/remove`) deletes those ids only, the appearance only when the player has no row left on the game, marks `removed_at` (kept) and audits. `GET /admin/fill-ins/links` lists live links; the screen lists them under the finder.
- The public match page keeps `********` for the row; only the player's own stats count it.
- Checks: `verify_fill_in_stats.py` now 71 (the previous commit fails 26, runs to the end), `verify_merge_carry.py` 31, `verify_admin_fill_ins_browser.mjs` 25.

## Manual Entries: the record of fill-in adds (v9.170.16, migration 413)

Asked for: show these in Manual Entries so there is a record of the games where it was done.

- `fill_in_additions` (migration 413, `fill_in_link_ddl.RECORD_STATEMENTS`, same module as 412): one row per add, written by `fill_in_stats.add_stats` in the SAME transaction as the rows, `kind` new / attached / linked. Claim on the match page passes `record_kind` (its own player was made a moment before, so the add would otherwise read as `attached`). `player_id` is `ON DELETE SET NULL` with the names kept, and on `merge_carry.CARRIED`, so a link into an existing player lands on the kept player. The activity log is not the record: `log_activity` swallows its own failures.
- The last RECORD statement fills the table once from `audit_logs` (`fill_in_stats_added`) for adds made between v9.170.14 and this release, guarded by `NOT EXISTS` so the lifespan re-run adds nothing.
- `GET /admin/fill-ins/records` (`require_any_cap(MANAGE_PLAYERS, MANAGE_MANUAL_ENTRIES)`, the tab's own cap) unions adds with hidden links, removed links included and marked. Remove on the tab is shown only with `MANAGE_PLAYERS` (the remove route's cap).
- Frontend: `components/admin/FillInRecords.jsx`, tab `fillins` in `AdminManualEntries.jsx`.
- Checks: `verify_fill_in_stats.py` 80, `verify_fill_in_records_browser.mjs` 11.

## Show a linked hidden player's name on the match page (v9.170.17, migration 414)

Asked for: after the link, an admin switch on the BetterCricket scorecard to show the real name in place of the fill-in's `********`, separate from players who asked for their name to be hidden.

- `fill_in_hidden_links.show_name` (+ `show_name_by`, `show_name_at`), default off: `fill_in_link_ddl.NAME_STATEMENTS`, alembic 414 and the lifespan. `POST /admin/fill-ins/links/{id}/show-name {show}` (MANAGE_PLAYERS, audited `fill_in_hidden_name_shown/hidden`) refuses 409 `privacy_hidden` for a person with `privacy_hidden_at`. `GET /admin/fill-ins/game-links?game_id=` feeds the match page panel and sends no name for a privacy-hidden player.
- `fill_in_stats.apply_to_scorecard`, called by `get_scorecard` for a synced game just before the response, in a savepoint, never raises. Named only when `show_name` is on, the player is not privacy-hidden, not a junior hidden from this viewer (`public_junior_hiding`) and not a private player this viewer may not see. What it names: the hidden batting row at the link's spot; when the link holds more than that one row (it was the side's only hidden player) every hidden row of the club's side. Club innings are taken as those with a NAMED batter of ours, because every hidden participant can share one placeholder id and the page files the other side's hidden batter or bowler under our roster too; bowling is named only in innings the club did not bat.
- Bug fixed on the way: the stored fielding row a link wrote showed the player's name (fielding is built from stored rows, not the live card), next to sync's `********` copy of the same catch, and with the card unavailable every link row showed the name. Now the link's rows read `********` while the switch is off, and the `********` twin with the same figures is dropped. Only when every row the player holds on the game is in the link's `row_ids`: rows sync stored once CA named the person are left alone.
- Frontend: `components/admin/HiddenFillInNames.jsx` on `MatchScorecard.jsx` for `CAP.MANAGE_PLAYERS`, synced games only.
- Checks: `verify_fill_in_stats.py` 100 (the previous commit fails 13, runs to the end, including the fielding name leak), `verify_hidden_fill_in_names_browser.mjs` 14, `audit_route_access` passes.

## Show name on Manual Entries' Fill-in Players tab (v9.170.18)

Asked for: the same switch on the Manual Entries tab. `fill_in_stats.records` now returns `show_name` (null for an add) and `privacy_hidden` per record; `FillInRecords.jsx` shows the state under How and a Show name / Hide name button on a live hidden link (CAP.MANAGE_PLAYERS, the route's cap), none for a privacy-hidden player. Same route as the match page, `POST /admin/fill-ins/links/{id}/show-name`. Checks: `verify_fill_in_stats.py` 102, `verify_fill_in_records_browser.mjs` 16.

## Hidden fill-ins who did not bat, and picked bowling and fielding lines (v9.171.1, migration 416)

Reported: the link only looked at batting. A hidden fill-in who only fielded or bowled (or just played) was listed with no slot and could not be linked (example given: betterat.cricket/games/0b3510be-5899-4fc7-bb32-af478cde8401, not reachable from the sandbox).

- A link for a hidden player with no hidden batting spot in the club's first innings is keyed `innings_number = 0, bat_order = k` (the k-th of `hidden on the team sheet - hidden batting spots`), slot `"0:k"`. No new column for that; the unique index already covers it. It always stores the appearance.
- Side with ONE hidden player: the link (batting spot or `0:1`) takes every hidden line of the club's side, as before, now including when they did not bat.
- Side with two or more: `_extra_choices` lists the hidden bowling and fielding lines in the innings the club did not bat, keyed `bowling|fielding:<innings>:<n>`; the club ticks theirs and they are kept in `fill_in_hidden_links.extra_rows` (migration 416, `fill_in_link_ddl.EXTRA_STATEMENTS`), re-applied by sync with the link. A line held by another live link is refused (409); an unknown key 404.
- `row_ids` now also carries `only_hidden` (ignored by Remove and the records counts). The match page names lines by matching the figures of the rows the link stored (batting in club innings, bowling in the other innings), instead of "every hidden line" (`took_more` only decides partnerships and the did-not-bat line now).
- Checks: `verify_fill_in_stats.py` 124 (the previous commit fails the 20 new ones, runs to the end), `verify_admin_fill_ins_browser.mjs` 31.


## A hidden line already counted on a held player is not a second hidden player (v9.172.9.2)

Reported: Applecross 3rd XI v Western Suburbs, 4 Nov 2023. Ieuan O'Donohue (a junior Cricket Australia hides) did not bat and bowled 1-0-1-1. The club linked the hidden spot at ten to him on Fill-in Players, and only the game came across, no bowling. The team sheet carried two hidden entries: Ieuan and Glenn Coppin. Glenn's 16 (55) at three and 1/23 were already stored on his record (his record against Western Suburbs reads 16 and 1/23), and the public match page names him at three. The screen counted the sheet's hidden entries (two), so `_plan` treated the side as two unknown hidden players: Glenn's spot was offered as a "Link to a player" row, and Ieuan's link took only his spot, with both hidden bowling lines left as tick boxes.

- `_accounted(db, org, game, card, team)` reads the stored rows of the game on the club's players, leaving out players named on the team sheet (sync's resolver: raw id, merge redirect, unique full name) and players holding a live hidden link (a link's own rows never explain a line). A hidden line is counted when exactly one stored row matches: batting by innings, batting spot and runs/balls (or did-not-bat), bowling by innings, overs, maidens, runs and wickets, fielding only for a player already matched by batting or bowling. Each stored row is used once. Runs in a savepoint and returns nothing counted on any error.
- `_hidden_count`, `_bat_slots`, `_no_bat_count`, `_extra_choices` and `_plan` take the result: counted lines are nobody's, the matched players come off the sheet's hidden count, and `_only_hidden` (at most one unknown) decides whether a link takes every remaining hidden line. Extra-line keys keep their numbering, so stored `extra_rows` stay valid.
- `row_ids` adds `sheet_only` (the sheet alone had one hidden entry). The match page names ******** partners in stands for a link only then: stands carry no figures, and a counted player can sit in one.
- Not done: a link made before this keeps its old rows. `_apply_link` writes nothing for a player who already has rows on the game, so sync does not top it up. The club removes the link and links again. The Cricket Australia payload for this game was not read (the request was refused in the session), so the check covers both shapes: Glenn's rows named with the hidden id, and fully hidden.
- Checks: `verify_fill_in_stats.py` 136 (the previous commit fails 8 of the 12 new ones, runs to the end).

## Typed fall of wickets keeps the player sync stored by name (v9.172.12.2)

Reported by Piara Waters while typing 2006/07 to 2013/14 scorebooks into the fall of wickets editor: on roughly a quarter to a third of cards the Partnerships panel listed every stand's runs with no batters. Those cards carry a Cricket Australia participant id the club does not hold (older registration ids). Sync attaches such a player by a team-sheet full name exactly one club player holds (`participant_names.resolve_roster_by_name`, through `_team_pid`), so batting is stored against the player. `routers/game_fow._load` built its resolver from id and merge redirect only and threw away `_org_maps`' unique-name map, so `_stand_batters` stored the card's short name ("B Bivens") with no player id. `games.py` then strips a name-only partnership batter when `include_fill_ins_in_stats` is off, and the frontend hides the whole batter span, scores included.

Fix: `participant_relink.card_resolver` (id, merge, then the full-name attach over every team the club owns on the card), used by `game_fow._load`. Sync's own `apply_in_sync` already passed `_team_pid`, which includes the attach, so a Full Rebuild was already right; only the editor path was wrong. A card saved before the fix is put right by saving its fall of wickets again (or a Full Rebuild). A full name held by two players is never attached (unchanged rule).

Not changed: `scripts/backfill_partnerships.py` and `scripts/refresh_card_figures.py` still build a club-wide id-plus-merge resolver (their resolver is built once per club, not per card). Worth moving to `card_resolver` if the same symptom shows on backfilled stands.

Check: `verification/verify_fow_name_attached.py` (12 checks; control on the previous commit fails 3, stand 2 and 3 stored as `B Bivens` with no player). `verify_fow_overrides.py` (46) and `verify_stand_breaks.py` (35) still pass.

## Typed extras, hat-trick ticks and 10 wickets in a match (v9.172.13)

Reported by a club typing 2006/07 to 2013/14 scorebooks: some CA cards are missing an innings' extras (book 125, card 96, 29 missing), there was no way to record a hat-trick, and 10 wickets in a match was not recognised.

- Migration 419 (`services/match_corrections_ddl.py`, mirrored in the lifespan): `innings_extras_overrides` (PK org, game, innings; no FK to games, so a game re-pull never cascades the club's typed figure away), `player_achievements.source`, `match_honour_exclusions`.
- Extras: `routers/match_corrections.py` GET/PUT/DELETE `/games/{id}/extras[/{inn}]`, `MANAGE_MANUAL_ENTRIES`, synced cards only (409 on a manual card, 404 for a match that is not the club's, 502 when CA's card cannot be read). A split must add up to a typed total or is refused. `get_scorecard` overlays `extras`, `extras_breakdown` and `extras_corrected` for the viewing club inside a savepoint. `club_records.per_game` reads `runs_scored`/`extras` through `_STORED_TYPED` when the table exists. Audit entries `extras_edit` and `extras_reset`.
- Hat-tricks: GET/PUT `/games/{id}/hat-tricks[/{player_id}]`, `MANAGE_AWARDS` or `MANAGE_MANUAL_ENTRIES`. Only a club bowler with 3+ wickets in an innings can be ticked. A tick links a single typed, unlinked Hat Trick from the same season year before it creates one. `get_scorecard` returns `hat_trick_player_ids`; the bowling row shows a HAT-TRICK tag.
- 10 wickets in a match: `match_honours.reconcile` (advisory lock, mass-removal guard), run from `sync._reconcile_ten_wicket_matches`, `manual_entries._premiership_follow_up` and the manual game undo. Privacy-hidden players and junior-hidden grades are skipped. Deleting an auto row through `achievements.delete_achievement` writes an exclusion.
- The extras EDIT button carries `aria-label="Edit extras"` so it does not share the accessible name EDIT with the fall of wickets button (`verify_fow_editor_browser.mjs` counts that name).

Checks: `backend/verification/verify_match_corrections.py` 42/0; control (integration points reverted, new modules kept) 35 passed, 7 failed on exactly the reported behaviour. `frontend/verification/verify_extras_and_hat_trick_browser.mjs` 28/0 (wire bodies, reload after save, 390px). Still passing: `verify_club_records` 93, `verify_cross_club_scorecard_links` 27, `verify_match_tags` 29, `verify_manual_grand_final` 49 (harness now applies the 419 DDL), `verify_fow_overrides` 46, `verify_fow_name_attached` 12, `verify_fow_editor_browser.mjs` 24, `audit_route_access` PASS. `verify_premierships_auto` (harness now applies the 419 DDL) is 85/4 both before and after this change, and `verify_manual_innings` fails on a missing `v_card_fall_of_wickets` both before and after: those harness gaps predate this change.

## Hat-trick follow-ups: season names, scorecard links, shared fixtures (v9.173.7.1)

Reported by Piara Waters after v9.172.13. Three things:

- StatLab > Bowling > Hat tricks listed each season as a UUID. The tick writes the club's own season id into `player_achievements.season` (`match_honours.season_value`), and `statlab.derived_hat_tricks` printed `pa.season` raw. It now reads the season through the same UUID-guarded join as `honours._SEASON_JOIN` (a typed season stays as typed, an id whose season is gone reads as nothing). New `matches` (text, for sorting and the CSV) and `match_links` (`[{game_id, label}]` from `v_effective_games`) columns; the column spec carries `"links": "match_links"` and `StatLab.jsx`'s `ResultsTable` draws those as links to `/games/:id`.
- A tick on Leeming Spartan v Piara Waters (2013/14 One Day 'D') showed ticked in the panel but no HAT-TRICK tag. Leeming synced the fixture first, so the game's grade (and season) is Leeming's, and the admin's link named no club, so `get_scorecard` read the card from Leeming's side and `match_honours.hat_trick_players(org=Leeming)` found nothing. Two fixes: `get_scorecard` now reads hat-tricks through `match_honours.hat_tricks_on_card(game, player_ids)`, which asks only about linked bowlers on the card (own and opposition) and reads each from the player's own club (`players.organisation_id = pa.org_id`), so either side tags the bowler and a hidden (unlinked) player is never named. `MatchScorecard.jsx` falls back to the signed-in member's `club_id` for `?org=` after the link and the remembered slug, so an admin coming from an admin screen sees their own club's side (extras, exclusions and result included).
- The same bowler was missing from StatLab. Most likely the board was read before StatLab's kept copy was rebuilt (an edit debounces 20 s, then the club's whole rebuild runs; a reader gets the old copy until then). `statlab_cache.NEVER_KEPT_DERIVED = {"hat_tricks"}`: the board reads one small table and is always answered fresh. Not proven against production: the club's database was not read.

Checks: `verify_match_corrections.py` 48/0 (6 new); control on the previous commit fails exactly 4 (tag read from the other club's side, season shown as an id, no match link, board cacheable), and the paired "Tom is on the other side's card, linked" check passes on both. `frontend/verification/verify_hat_trick_board_browser.mjs` 15/0; control (old `StatLab.jsx` and `MatchScorecard.jsx`) fails 5 (the links and the `?org=` on the wire). Still passing: `verify_extras_and_hat_trick_browser.mjs` 28, `verify_statlab_cache.py` ALL OK, `verify_statlab_derived_reports_run.py` 6, `vite build`.

## A side that never batted gets its own innings entry; repeated fielding rows script (v9.174.15)

Reported off Applecross v Bentley, 8th Grade, 18 Feb 2017 (game `8a5f61d3`, read from Applecross's side): a two-day game drawn after Bentley's only innings (130 all out). Cricket Australia's card is right (checked against the raw payload: innings 1 `battingTeamId` is Bentley, Applecross's team holds the club's players). Two faults on our side:

- `get_scorecard` put a side's did-not-bat rows in `min(side_innings, default=1)`. Applecross had no innings, so its 13 did-not-bat rows went into innings 1, Bentley's, and the page listed them on Bentley's batting card under Bentley's bowlers. Now a side with no innings of its own gets an `innings_totals` entry after the real ones: `did_not_bat: True`, its `batting_team`, `logo_url` and `club_slug`, and `runs`, `wickets`, `extras`, `overs` all None. Only when every GR innings carries a `battingTeamId`; otherwise the old placement stands (ours in 1, theirs in 2), since "never batted" would be a guess. `MatchScorecard.jsx`: the card is labelled NO INNINGS and reads DID NOT BAT in place of a score, with no extras or total row; the header shows "Did not bat" under that team and no score.
- `fielding_stats` held two rows for every Applecross fielder on that game (CA lists each once; Carmody's pair disagreed on his keeper's catch). The fielding card reads stored rows, so each fielder showed twice, and every reader summing rows counted them twice. Cause not found: the production database was not read from the session. `python -m app.scripts.dedupe_fielding_rows <club|all> [--game ID] [--apply]` removes a player's rows beyond the number of innings the other side batted (`games.innings_totals` entries less the club's own non-DNB batting innings), keeping the newest ids. A game with no stored totals, a row a fill-in link or fill-in addition names, and another club's players are left alone. Each game's delete writes an `audit_events` row (`area='scorecard'`, `action='fielding_dedupe'`) in the same transaction, holding the removed rows whole; `--undo [--apply]` puts them back under their own ids.

Checks: `verify_scorecard_side_did_not_bat.py` 22/0 (control on the previous commit fails 8, the reported rows sitting in innings 1); `verify_dedupe_fielding_rows.py` 29/0; still passing `verify_cross_club_scorecard_links` 27, `verify_scorecard_innings_total` 15, `verify_fill_in_stats` 136, `verify_card_review` 116, `verify_hide_juniors` 67. UI driven in Chromium against the production build with the API stubbed (one GET of `/api/games/{id}/scorecard` on the wire, no overflow at 390px).

## Clubs can type a blank or wrong how-out on a synced card (v9.174.18)

Reported by Piara Waters: on older synced cards (MyCricket and PlayHQ games scored before the lock-out) a batter is out with a blank how-out, while the catches are recorded below. They hold the scorebook and want to fill it in.

- New table `batting_dismissal_overrides` (migration 425, DDL in `services/dismissal_overrides_ddl.py`, mirrored in the `main.py` lifespan). Key is (org_id, game_id, innings_number, batting_position), no FK to `games`, so a Full Rebuild keeps it, like `fow_overrides` and `innings_extras_overrides`. It stores method, fielder and bowler names, caught_behind and the card's text at save time.
- `services/dismissal_overrides.py`: `editor` lists the club's out batters per innings with the card's line (blank ones first in the UI), `clean` validates, `save`/`remove`, `apply` writes the stored short code (`c`, `b`, `lbw`, `st`, `run out`, ...; `c&b` stores `c`) and caught_behind onto the club's `batting_innings` row (only the club's players, only rows that are out and batted, only when different). `apply_in_sync` runs after `fill_in_stats.reapply_in_sync` in sync and at the end of `participant_relink.attach`. `restore` writes the card's values back on Reset. `overlay_scorecard` shows the typed line in `get_scorecard` for the viewing club, with `dismissal_corrected`.
- Routes in `routers/match_corrections.py`: `GET /games/{id}/dismissals`, `PUT` and `DELETE /games/{id}/dismissals/{innings}/{position}`, cap `MANAGE_MANUAL_ENTRIES`, synced games only (`game_fow._load`). 404 for an innings the club did not bat or an empty position, 409 for a not-out or did-not-bat row (and for a Reset with nothing typed), 422 for an unknown method. Each write audits (`dismissal_edit`, `dismissal_reset`) and rebuilds the kept caches.
- Frontend: `components/DismissalEditor.jsx`, opened from "How-out blank or wrong on the card? EDIT HOW OUT" under the innings (shown at 390px too, where the dismissal column is hidden). A typed line shows "(club)" on the card.
- Scope on purpose: the editor never changes out to not out; typed fielder and bowler names are display only and credit no catch or wicket; opposition how-outs are not editable. Unfiltered StatLab career tables sum CA season totals, so a typed duck shows in per-game reads (filtered tables, dismissal reports, records) and not in the unfiltered career duck count.
- Assumption: a blank how-out arrives from CA as a non-zero dismissalTypeId with an empty type and text. A row with dismissalTypeId 0 is skipped by sync and by the scorecard and cannot be edited here.

Checks: `backend/verification/verify_dismissal_overrides.py` 34/0 (control on ddba24e: module missing), `verify_dismissal_overrides_statlab.py` 11/0 (control 4/3), `frontend/verification/verify_dismissal_editor_browser.mjs` 21/0 (control build: 3 passed, 2 failed, no Edit how out). Still passing: `verify_match_corrections` 48/0, `verify_fow_overrides` 46/0, `verify_fow_name_attached` 12/0, `verify_stand_breaks` 35/0, `verify_merge_carry` 31/0, `audit_route_access`, `audit_game_ownership_reads` unchanged.

Harness gap found on the way (pre-existing): `verification/_view_ddl.py` builds views from migration text, so the Python-built views (`superseded_ddl`, the `sub_only` column from migration 424) are missing in harnesses and StatLab reads fail there with `fs.sub_only does not exist`. The StatLab check applies the shipped fielding view from `superseded_ddl.PER_INNINGS_VIEWS` itself.
