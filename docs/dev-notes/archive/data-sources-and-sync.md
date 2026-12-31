# Archive: data-sources-and-sync

Verbatim history moved out of `CLAUDE.md` on 2026-09-30. NOT loaded into context automatically.
Scope: Cricket Australia / PlayHQ / Play-Cricket data sources, the sync architecture, id namespaces, sync writers.
Read the distilled rules first: `docs/dev-notes/guides/data-sources-and-sync.md`. Open this file only when you need the full reasoning, measurements or history behind a rule, and search it (grep) rather than reading it whole.
Sections are in their original relative order. The `BEGIN`/`END` comments carry the line range in the untouched copy `CLAUDE.original-2026-09-30.md`.

<!-- BEGIN original CLAUDE.md L7213-7271 -->
## `games.match_format` was never written, so every match was a one-dayer (v9.25.2, Aug 2026)

Reported from Applecross Accounts: grades that play two-day cricket all showed a
Fee Format of One Day, and it "used to be right". Every match day was being
charged as one day.

- **The column has no writer.** `derive_fee_format(grade.fee_format,
  game.match_format)` is correct and always was; `games.match_format` was NULL
  for every synced row, and its own fallback is "everything else (One Day,
  blank, unknown) is treated as a single day". So the bug reads as a wrong
  format rather than a missing one, which is why it looks like a settings
  problem and isn't. **Migration 033's docstring claims the sync backfills this
  ("also opportunistically backfilled during incremental syncs") — that code
  does not exist in this tree.** The docstring is the only trace of it; treat a
  migration's prose as intent, not proof, and grep for the writer.
- **The format is per FIXTURE, and a grade cannot answer it.** Applecross 5th
  Grade 2025/26 is **32 One Day and 26 Two Day** fixtures (verified live against
  `/scores/grades/{id}/matches`); 1st Grade is 39/32. So the grade-level
  `fee_format` override is NOT the fix — setting a mixed grade to `two_day`
  would double-charge its one-day half. Leave that override for what it is for:
  telling a women's grade from a men's one, and excluding a grade from fees.
- **Read from the match LIST, not the scorecard.** `get_grade_matches` already
  returns `matchType` ("One Day" / "Two Day" / "T20") and the discovery loop
  already fetches it, so this costs no extra call and also covers a fixture
  whose scorecard is never opened. `matchTypeId` (1 = Two Day, 2 = One Day) is
  there too; the string is stored because every consumer substring-parses this
  column (`fees.derive_fee_format`, `iq_team._fmt_of`) and the manual-entry form
  writes free text into it.
- **"BYE" is also a `matchType`** (48 of Colts T20's 87 entries) and is
  deliberately NOT stored — it is not a format, and every consumer would parse
  it as a one-dayer. A bye has no scorecard so it never becomes a `games` row
  anyway; the guard just keeps the column honest.
- **Setting it on `Game()` alone would have fixed almost nothing.** An
  already-synced game never reaches the per-game block (the appearances-done
  gate short-circuits it), so the write is ALSO a bulk pass beside the existing
  `is_final` one — the same reason that one exists. That is what corrects a
  club's existing season on an ordinary Sync Now.
- **`python -m app.scripts.backfill_match_format <org-id-or-slug>`** (dry-run,
  `--apply`, `--recompute`, `--season YYYY`, `--all-seasons`) is the retroactive
  half, for the seasons an incremental run no longer scans. It restricts writes
  to games under the club's OWN grades — a grade match list is competition-wide
  and names plenty of fixtures that are not ours.
- **It deliberately does NOT default to the whole history.** A club collects
  fees for the season it is in and maybe the one before, so the default scope is
  **the seasons carrying `fee_member_seasons` rows, plus the club's latest
  season** — the latter because a club setting up this season's fees has no fee
  rows in it yet. Reaching back to 2011 spends a CA call per grade correcting
  money nobody is collecting. `--all-seasons` is there for the stats side
  (StatLab / BetterIQ format filters, migration 033's original purpose), not for
  fees. **A club onboarded after this shipped needs none of it** — its games get
  the format at creation.
- **Fee rows are not edited directly** — `recompute_fee_match_days` re-derives
  them and already leaves an admin-overridden (`auto_derived=False`) or
  already-paid row alone. Nothing new was needed for that; don't reimplement it.
- **Verified against live Cricket Australia data** (7 checks over six real
  Applecross 25/26 grades through the shipped `derive_fee_format`: the bug
  reproduced from a NULL, all three formats mapping, the mixed grade proving the
  per-fixture requirement, and the women's/exclude overrides still winning).

<!-- END original CLAUDE.md L7213-7271 -->
<!-- BEGIN original CLAUDE.md L7293-7402 -->
## The scheduled sync pulls the period's results, not the club's whole history (migration 258, v9.25.0, Aug 2026)

`jobs/scheduler.py::sync_all_organisations` was `select(Organisation)` with no
WHERE and a full historical `sync_organisation` per club, at 03:00 **UTC** —
11:00 Sunday morning in WA, so a club's weekend results landed most of a day
late. Four separate problems, and the fix for each lives in
**`services/auto_sync.py`**, which is now the one place "who gets synced, and
how far back" is decided.

- **Perth, not UTC.** `PERTH` is module-level in scheduler.py and every
  club-facing job uses it. Sunday AND Monday 01:00 — same job both days, since
  each run asks the same question ("what has happened since this club's last
  sync") and doesn't need to know which day it is.
- **Eligibility reuses `auth.modules.org_core_live`** rather than inventing a
  second idea of "lapsed". That function already knows about a cancelled or
  paused Core row, an expired Core trial and the org-level master switch, and
  **it fails OPEN** for a club whose subscription rows predate the per-module
  scheme — so no long-established club is dropped by accident. Plus
  `archived_at IS NULL` and `is_active`. Skips are counted and logged by
  reason; a club quietly falling out of the sync with no trace is how you end
  up debugging "why is this club three months old" from scratch.
- **The watermark is the last run that actually PULLED MATCHES** — of
  `org_recent`/`org_full`/`org_hard_refresh`, a manual Sync Now counts, and an
  errored, cancelled or restart-interrupted run does NOT, so the next run
  automatically re-covers the gap instead of leaving a hole. A club whose last
  run failed therefore asks for fourteen days rather than seven, with no state
  to keep. `OVERLAP_HOURS = 26` is subtracted, which catches a result typed in
  hours after the last ball and makes Monday re-cover Sunday's fixtures.
- **"Successful run" is NOT the same as "pulled matches", and that gap was a
  real hole.** `sync.py` deliberately swallows a failure of the game-level
  pass so the season aggregates it already wrote are kept — which meant the
  run finished as a plain success, the watermark stepped over the period whose
  scorecards had just failed, and the club was quietly short those results
  forever. It now stamps **`match_pull_failed`** on the run's stats, and
  `auto_sync.last_sync_at` ignores a run carrying it (`_pulled_matches_ok`).
  **`ever_full` deliberately does NOT apply that filter** — "has this club's
  history ever been pulled" is about whether seasons and grades were seeded,
  and filtering it would hand a club whose game-level pass keeps failing a
  fresh full historical sync twice a week forever. For the same reason
  `plan_run` will not escalate to a full run twice: if a full run has already
  completed since the watermark and the club is still behind, it returns
  `full_sync_did_not_catch_up` and stays incremental at the `MAX_LOOKBACK_DAYS`
  cap rather than looping.
- **`kind = 'org_recent'` is deliberately NOT one of the existing kinds.**
  `org_full`/`org_hard_refresh` mean "this club's whole history has been
  pulled", which the Setup Wizard's own sync gate (`onboarding_wizard._sync_ready`),
  `wizard_analytics` and All Clubs' `_FULL_SYNC_KINDS` all read as their
  ready signal. An incremental run must not satisfy those. Same reason
  `main.py`'s restart self-heal still only resumes the two full kinds — a
  dropped incremental run needs no resume, because its watermark never moved.
- **Incremental mode is the SAME code path with a smaller input set**, never a
  different one: `since` filters the API season list through
  `auto_sync.season_in_window` (400-day span, so a straddling season or a late
  final can't be filtered out), and `sync_grassroots_game_level_data` takes
  `since` + `season_ids` to restrict the grade fan-out and drop out-of-window
  fixtures. **The grade fan-out is as much of the saving as the scorecards** —
  an established club has hundreds of grades across its seasons, each costing a
  `/scores/grades/{id}/matches` call on every run before a single scorecard.
- **Three whole-club tail passes are skipped when an incremental run added no
  games** (`_backfill_missing_season_stats`, `reconcile_imported_totals`, the
  bare `ANALYZE` that walks the whole DB). They derive from per-game data that
  by definition did not change. **Milestones are scoped, not skipped**:
  `_compute_milestones` runs a query per player, so an incremental run passes
  only the players whose season aggregates it just rewrote.
- **Nothing played in the period, nothing pulled.**
  `auto_sync.fixtures_in_window` asks the cheap question first — did this club
  play anything since its last pull — and the grade match lists it fetches are
  cached in-process, so when the answer is yes the sync that follows reuses
  them. **This is deliberately NOT a notion of "is the season over".** A club
  has an empty period for many ordinary reasons (the off-season, the Christmas
  break, a bye, a washed-out round, a team between grades) and every one has
  the same right answer. Modelling season boundaries per club and per
  competition would be more code reaching the same outcome only some of the
  time. **Every branch that returns "sync anyway" is load-bearing**: a CA
  season we don't hold yet or hold with no grades (deciding "nothing played"
  from grades we haven't created is how a club silently stops syncing the day
  its new season opens), and every grade returning an empty list
  (`get_grade_matches` returns `[]` for a transient failure and for a
  genuinely empty grade alike, so "whole card empty" is "could not tell").
  A fixture dated in the future doesn't count — it isn't a result to pull.
- **An idle check still records a successful `org_recent` run, and that is not
  bookkeeping for its own sake** — it moves the watermark. Without it a club
  that plays nothing for a stretch has its window grow every run until it
  crosses `MAX_LOOKBACK_DAYS` (90) and is handed a full historical rebuild,
  quarterly, forever, for having done nothing.
- **Historical drift is DETECTED, not blindly re-pulled** (per direct
  instruction — no periodic full sync). `services/sync_drift.py` compares CA's
  season aggregates against our stored `player_season_stats`, monthly, ~12
  seasons per club per run rotating oldest-checked-first, three calls per
  season and no scorecards. **The naive "sum the season and compare" reports
  drift on healthy clubs**, so it compares per player and only for
  participants CA itself reports: `_backfill_missing_season_stats` rows (for
  players CA omits) are ignored, and any participant caught up in a live merge
  is skipped, since the aggregate pass keeps one side's figures and drops the
  other's. CA returning nothing is `unavailable`, never drift. Surfaced as a
  banner on Data Sync with a Full Rebuild button; **acknowledging survives a
  re-check that still finds drift** (no monthly nag) and is cleared by one
  that finds the season clean.
- **Verified against a real Postgres** (77 checks: migration 258 applied three
  times and matching the lifespan mirror, every eligibility branch incl. the
  fail-open legacy club, the watermark ignoring an errored run AND a
  successful run whose match pull failed, the anti-escalation guard, the
  season and fixture filtering asserted inside the real
  `sync_grassroots_game_level_data` against stubbed CA responses, every
  empty-period probe branch incl. a mid-season break and a bye, the drift
  check's backfill/merge false-positive guards, the acknowledge semantics, and
  the scheduler choosing the right run per club) and **driven in Chromium**
  (13: the notice's copy and examples, dismiss posting to the endpoint, no
  page errors, no overflow at 390px).

<!-- END original CLAUDE.md L7293-7402 -->
<!-- BEGIN original CLAUDE.md L8075-8164 -->
## A PlayHQ game-centre link is a different id namespace (v9.18.0.2, Aug 2026)

Reported: pasting `playhq.com/.../a-grade-gatorade/game-centre/abecedd5` into
BetterPosts → Final Score got "Paste a match URL or a match ID". Both import
handlers matched a full UUID and nothing else, so a PlayHQ link was a dead end.

- **The short code is NOT a prefix of the Grassroots GUID, and nothing derives
  one from the other.** Checked against the reported match rather than assumed:
  PlayHQ `abecedd5` is Grassroots `ef9b6401-787f-4f93-b9b8-8de0316f3686`
  (D&DCC A Grade semi-final, 31 May 2026, found by walking
  org search → seasons → teams → `/scores/grades/{guid}/matches`). The grade
  short code `596e3b20` likewise has nothing to do with the grade GUID
  `f1d5d3aa-…`. **This contradicts the AFL note in `docs/afl-playhq-data-source.md`
  ("the short code IS the real gameID") — that holds for the AFL tenant's own
  discover API, not for cricket's Grassroots API.**
- **PlayHQ's public `discoverGame` GraphQL does answer for a short code**
  (`tenant: ca`, returns date/grade/round), **but do not build on it.** It sits
  behind a CloudFront WAF that started 403-ing this environment's IP after
  about three requests and never recovered — an import button a club presses
  cannot depend on that. Schema introspection is blocked too.
- **So the resolution is local**: `services/social_match_lookup.py` +
  `GET /admin/social/match-lookup`. A full UUID (a Play.Cricket link, or a
  pasted id) resolves straight through exactly as before; a PlayHQ link comes
  back as the club's own recent completed matches for the admin to pick from,
  narrowed by slugifying the grade out of the URL and matching it against our
  grade names ("A Grade (Gatorade)" → `a-grade-gatorade`, with a
  either-side-prefix fallback for a sponsor suffix one side carries). Candidate
  discovery reuses `_current_grade_rows` + `gr.get_grade_results`, the same
  machinery behind the Results roundup, so there is no second copy of "which
  matches are ours". Lookback is 240 days, not the roundup's 90 — the reported
  match was a semi-final ~10 weeks old.
- **Bug found while verifying, in the same import path**: `_get_social_scorecard_inner`
  read `result`/`venue`/`date` off `matchSummary`, which on a `/scores/*` match
  only carries `resultText` + `teams`. All three live at the TOP level
  (`raw.venue`, `raw.matchSchedule[0].startDateTime`, `matchSummary.resultText`),
  so every imported post had a blank date, a blank ground and a bare "RESULT".
  Fixed as extra fallbacks, matchSummary still tried first. `format` now reads
  `matchType` instead of hardcoding "T20" (a 50-over final was labelled T20),
  `overs` takes the longest innings bowled, and the round label only gets a
  "ROUND " prefix when the name has no letters — it used to emit
  "ROUND Round 7" and "ROUND Semi Finals".
- **Verified against live Cricket Australia data end to end**, then driven in a
  real browser (Chromium, the dev server with the API stubbed but the actual
  resolver and scorecard parser running): the reported link narrows to 10 A
  Grade matches, picking the semi-final fills 9/243 v 227 with both sides' top
  three batters and bowlers, MOTM, Kahlin Oval and 31 May; a Play.Cricket URL
  still loads with no picker; junk input reports plainly; no page errors, no
  overflow at 390px.

### A swallowed query error, reported as a greenlet crash (v9.53.5.1)

Reported off BetterPosts → Scorecard: pasting a match link returned
`Scorecard parse error: greenlet_spawn has not been called; can't call
await_only() here`.

- **THE COLUMN IS `keep_player_id`, NOT `kept_player_id`.** The merge-redirect
  map `_get_social_scorecard_inner` builds is the only SQL in the tree that
  spelled it `kept_` — every other reader (`sync.py` ×2, `sync_drift`, the undo
  log, both backfill scripts) has it right, and `merge_logs`' own DDL in the
  lifespan settles it. So the query raised `UndefinedColumnError` on EVERY
  scorecard fetch, for every club, from the day it was written.
- **THE ERROR ON SCREEN IS THE TIDY-UP, NOT THE FAULT, and that is the whole
  reason it reads as unrelated.** The failure was swallowed into a
  best-effort `except` that calls `await db.rollback()` — and **a rollback
  expires every object the session has loaded, whatever `expire_on_commit`
  says**. `club` is one of them (`get_current_club` loaded it on this same
  session), so `_org_for_team`'s first line, two hundred lines later, reads
  `club.id` on an expired instance, which is a lazy refresh, which in an async
  request is `greenlet_spawn has not been called`. The real error was in the
  log the whole time. **Same family as the `audit_logs` and `get_club` traps
  this file already documents** — an `except` that hides a database error must
  roll back, and must also hand back objects the rest of the request can read.
- **`_rollback_keeping(db, *instances)` is that rule named**: roll back, then
  `await db.refresh(...)` whatever the caller still holds. One awaited query,
  and the caller's next attribute read is not IO. Both swallowed reads in the
  scorecard builder go through it; neither calls `db.rollback()` bare any more.
- **A merged-away player now resolves again.** With the map permanently empty,
  a participant whose record had been merged fell through to whatever the feed
  spelled rather than the name the club kept — quieter than the crash, and
  fixed by the same one-word change.
- **Verified against a real Postgres** by running the SHIPPED function body
  (extracted from the router, nothing retyped) over the real Grassroots payload
  for the reported match: 16 checks — both innings on the right side, 194 each
  on a tied game, wickets, overs, twelve batters and seven bowlers a side, the
  result/grade/format/date/venue, each club's own crest and accent, our player
  matched to their id, a merged participant landing on the kept player, and the
  club still readable afterwards — plus 11 on the query and the rollback rule,
  **with a control run**: putting the old column name and the bare rollback
  back reproduces the reported greenlet error exactly.

<!-- END original CLAUDE.md L8075-8164 -->
<!-- BEGIN original CLAUDE.md L12708-12733 -->
## Data Source Topology (May 2026 investigation)

Cricket Australia hosts club cricket data across **two separate backends**, both reached via `play.cricket.com.au`:

1. **PlayHQ** (post-migration, ~2023+): GUID-keyed. Reachable via:
   - Partner REST API `api.playhq.com/v1/...` — public key only returns ~3 seasons (Summer 23/24, 24/25, 25/26). `/teams` is 401 with public key. `/grades` (org-level) is 404. `/v2/games/{id}/summary` works for IDs in this universe.
   - Public GraphQL `api.playhq.com/graphql` — `discoverGame` works for current games, `discoverGradeFixture` and `discoverTeamFixture` 500 with "Bolt adapter map not found" (require session/cookie auth the website holds). Schema introspection disabled.

2. **MyCricket / Pulselive Play Community** (legacy / pre-migration): GUID-keyed throughout (different namespace from PlayHQ). Data confirmed to reach back to at least 1975. Reachable via the same `grassrootsapiproxy.cricket.com.au` host we already use — just on a different path prefix than the proxy's restricted endpoints:
   - **`/scores/grades/{grade_id}/matches`** — all matches in a grade. ✓ unauthenticated. **Primary match discovery path** — grade_id is the same UUID as `grades.id` in our DB, works for all seasons including pre-2000. Confirmed 200 OK for a 1996 Applecross 8th Grade game.
   - **`/scores/teams/{team_id}/matches`** — list of matches a team played that season. ✓ unauthenticated. Secondary/fallback; team IDs require a fixturesladders call first.
   - **`/scores/matches/{match_id}?responseModifier=includeScorecard`** — full scorecard (batting, bowling, fielding, fall-of-wickets). ✓ unauthenticated. Returns **HTTP 204 No Content** for post-migration PlayHQ-namespace IDs, which is a clean "not mine" signal.
   - **`/fixturesladders/grades/{grade_id}/ladders`** — grade ladder (win/loss/points standings). ✓ unauthenticated 200 OK. Useful for future ladder feature — not yet synced.
   - **`/fixturesladders/grades/{grade_id}`** — grade metadata. ✓ unauthenticated 200 OK.
   - `participantId` in the response **is the same GUID as `players.id` in our DB** — no extra mapping needed.
   - The restricted paths (`/fixturesladders/games/{id}`, `/participants/games/{id}/batting`, `/scorecards/...`) all return `403 "API key does not have access"`. **Don't try those.** The `/scores/*` path is the one that works.
   - `apiv2.cricket.com.au` — has Swagger UI at `/`, OpenAPI at `/openapi.json`. Looks promising at first glance but is the **international** stats API (Ashes, BBL, Sheffield Shield) — does NOT contain club cricket data. Skip.
   - `api.playcommunity.pulselive.com` — verified `/registration` only; broader scope unknown.
   - `crm-communitycricket-cdn.cricket.com.au` — referenced by the bundle, scope unknown.

   **How to find the real API call**: the play.cricket.com.au website is a CSR Pulselive SPA (`window.API_ACCOUNT = 'playcommunity'`, bundle at `/resources/playcricket/v1.28.6/scripts/bundle-es.min.js`). HTML is just a shell. Anonymous server-side curls of `ca.playhq.com/*` and JS bundles get 403'd. Network-tab the request from a real browser load to recover the URL — that's how we found `/scores/*`.

3. **Pagination quirk**: PlayHQ's `links.next` is sometimes returned forever even when the data is exhausted (observed paginating past page 1100 on a single grade). Our pagination loops cap at MAX_PAGES=200 and stop on the first short batch — never trust `links.next` alone.

4. **Org duplication trap**: `upsert_organisation` keys on whatever `id` is passed in, so calling sync with a PlayHQ UUID after the org was already created with a Grassroots GUID would create a duplicate row (one with `playhq_id=NULL` matching the other org's `id`). Detected May 2026 for Applecross, cleaned up via direct DELETE. Guarded since commit ceadd84 — layered check on (a) primary id, (b) existing org's `playhq_id` matching incoming id, (c) name match (case-insensitive) before inserting.

<!-- END original CLAUDE.md L12708-12733 -->
<!-- BEGIN original CLAUDE.md L12734-12744 -->
## UK Expansion — Play-Cricket Data Source (Jun 2026 investigation)

UK club cricket runs on **Play-Cricket** (ECB), a **server-rendered Rails** app, one subdomain per club (`{club}.play-cricket.com`). The pages carry **no client JSON** — a browser network capture shows only telemetry (New Relic `bam.nr-data.net`, GA4 `g/collect`, OneTrust consent), never data. **Don't scrape the HTML** (brittle + terms breach). Full investigation: **`docs/uk-play-cricket-data-source.md`**.

- **The data tap is the official Play-Cricket API v2**: `https://play-cricket.com/api/v2/*.json`, **token-gated per club** (`api_token` required on every call; a club admin signs an agreement → key issued). Key endpoints: `result_summary.json?site_id=&season=` (discovery + `last_updated`), `match_detail.json?match_id=` (**full scorecard, both teams**), `matches.json` (fixtures), `league_table.json?division_id=` (ladders), `players.json`/`teams.json`. Integrator pattern = poll `result_summary`, fetch `match_detail` only when `last_updated` changes — same shape as our CA grade→matches→scorecard flow.
- **NO statistics endpoints** — *"a club can access the full scorecards of their games but we do not offer endpoints for statistics."* So unlike AU (CA aggregate API → `player_season_stats`), **the UK has scorecards only and we must compute every season aggregate ourselves** (promote the "Fix Missing Totals" rollup to primary). `match_detail` maps almost 1:1 onto our tables (`games`/`grades`/`players`/`batting_innings`/`bowling_spells`/`fielding_stats`/`bowler_wickets`/`partnerships`/FOW) — see the schema map in the doc.
- **IDs are integers, not GUIDs** — slot into the existing per-club collision scheme (raw id in `grassroots_id`, `id = uuid5(org, raw_id)` on collision). **Season** is a query param, not in the payload — derive `Season.year` from `match_date` (DD/MM/YYYY).
- **Bonus data vs AU**: `match_detail` carries **toss** (`toss`/`toss_won_by_team_id`/`batted_first`) and **extras** (byes/leg-byes/wides/no-balls/penalty) — both unavailable on CA's `/scores/*`, so UK data unlocks BetterIQ toss/captaincy analysis (brief §4) and exact score reconstruction.
- **Token scope** (technical reach ≠ contractual scope): a token authenticates *you*; the `site_id`/`match_id`/`division_id` you pass picks *whose* data. Published cross-club data *appears* broadly readable (any `site_id`/`match_id` — community-reported via `pyplaycricket`, not live-tested), but you're contractually data controller for **your own club only**. **No stats endpoint for anyone** (own or other clubs — always compute from scorecards). In-scope cross-club data = the **opponent half of your own games** (`match_detail` has both teams) → full head-to-head scouting; a **full** opponent dossier (their form vs everyone) needs the opponent's token, a **league-site token** (one token → every club in the competition, via `division_id`/`cup_id`), or partner access. **Onboarding a league is the highest-leverage in-scope unit** — restores AU-like "scout anyone in the comp". Private/unpublished fields (PII, unpublished matches) presumably own-site only — unverified without a token. **REJECTED shortcut**: reusing ONE shared club key for all English clubs (token authenticates us, `site_id` picks the data) — unverified technically, breaches the host club's agreement, single point of nationwide failure, and UK-GDPR-unlawful (processing other clubs' members — incl. children — with no lawful basis). Use league/partner tokens, never a shared club key. (Doc §6.)
- **Access policy & strategy**: API is for **clubs/leagues to export their own data**; third-party commercial use needs an ECB exception ("compelling reason … well-established customer base"). The ECB's own advice is the **BYO-token model** — *"allow clubs to add in their own API tokens for their specific data while you grow"* — then approach the helpdesk at "hundreds of clubs / thousands of users." So **Phase 1 = per-club token** (add `playcricket_api_token`+`playcricket_site_id` to the org; new token-authed `playcricket_scores_client`; no ECB relationship needed), **Phase 2 = partner access** (our AU customer base is the exception lever). Not real-time / low-traffic only; minimise retained PII (UK GDPR — we'd be a processor).

<!-- END original CLAUDE.md L12734-12744 -->
<!-- BEGIN original CLAUDE.md L12745-12779 -->
## Sync Architecture

### Admin UI button names (Sync Actions card)

The three buttons on `/admin/sync` map to backend endpoints as follows. When
the user says one of the UI names, this is what they mean:

| UI button             | Backend route                                  | What it does                                                        |
|-----------------------|------------------------------------------------|---------------------------------------------------------------------|
| **Sync Now**          | `POST /organisations/{id}/sync`                | Pull latest games & stats. Safe to run anytime — the weekly job.    |
| **Fix Missing Totals**| backfill aggregates endpoint (`/club-admin/...`) | Recomputes `player_season_stats` from existing per-game rows. No CA fetch. Use when a player shows 0 matches/runs despite having scorecards. |
| **Full Rebuild**      | `POST /club-admin/hard-refresh`                | Wipes per-game tables and re-pulls everything from CA. Slow (hour+). Use after sync-logic changes. |

(Renamed Apr–May 2026; old labels were "Sync" / "Backfill Aggregates" /
"Hard Refresh". Internal endpoint names and the `kind` field on `sync_runs`
are unchanged.)

- **Full sync** (`POST /organisations/{id}/sync`) / **Hard refresh** (`POST /club-admin/hard-refresh`): scheduled weekly + on-demand. Two passes:
  1. **Grassroots aggregate** (`playhq_client.get_*_stats`) — season totals for all 52 seasons. Source of `player_season_stats`.
  2. **Grassroots scores** (`grassroots_scores_client` + `sync_grassroots_game_level_data`) — game-level scorecards confirmed back to at least 1975. Iterates grades from DB (all seasons, all grades), calls `/scores/grades/{grade_id}/matches` for each to get match IDs, fetches `/scores/matches/{id}?includeScorecard` for each. Skips PHQ-namespace IDs that 204. Per-game session pattern to avoid async session deadlock. Uses `session.get(Grade, ...)` to avoid stale-cache FK violations. No longer depends on fixturesladders for discovery, so pre-2000 seasons are fully covered.
- **PlayHQ Partner game-level sync** is **removed** from `sync_organisation` (May 2026 audit). The public API key only exposed ~3 seasons of history vs Grassroots's 50+, AND because the same physical match has different UUIDs in PHQ vs Grassroots, running both produced duplicate batting rows. `sync_game_level_data`, `_backfill_player_playhq_ids`, and `process_game_updated_webhook` were deleted from sync.py — see git history if ever needed again.
- **Per-player deep sync**: `deep_sync_player()` — admin-triggered, still present but pre-dates the Grassroots unlock. Calls PlayHQ Partner API; only covers ~3 recent seasons. Low value now that Grassroots covers everything including 25/26.
- **Sync runs persisted** in `sync_runs` table (migration 005). `update_sync_run` and `finish_sync_run` MERGE stats into the existing row (don't replace) so sub-phases accumulate. Stale `running` rows are marked `error` on backend startup.
- **`owns_run` gotcha**: inside `sync_organisation`, `owns_run = run_id is None`. So when a caller passes `run_id` (e.g. the hard-refresh handler that calls `start_sync_run` itself), sync_organisation only ever calls `update_sync_run` on success and NEVER `finish_sync_run`. The **caller** is responsible for finishing the run. The hard-refresh handler (`club_admin.py:_run`) used to only call `finish_sync_run` in the exception branch, so every successful hard-refresh sat at `running` forever — fixed May 2026.
- **Merge-aware GR sync** (May 2026, v3.0.2): `sync_grassroots_game_level_data` now builds a `merged_away: removed_player_id → keep_player_id` map from `merge_logs WHERE undone_at IS NULL` (with transitive resolution) during discovery. Each of the five `participantId` consumers (batting, bowling, fielding, fall-of-wickets, derived partnerships) checks `known_player_ids` first and falls back to `merged_away` before skipping. Without this, scorecards referencing a previously-merged player_id silently dropped those stats, leaving the kept player short on innings/wickets/catches/fall-of-wickets.
- **Aggregate-sync merge map** (v3.0.2.1) was previously NOT filtering `merge_logs` by `undone_at IS NULL` AND was building only a single-hop redirect dict. Two consequences:
  1. Stale entries (e.g. a merge that was reversed by a later re-merge in the opposite direction) poisoned the map — observed for Cooper Jnr (`92F`) where a 04:59 merge `KEEP=09c REMOVED=92F` redirected his aggregate stats to `09c` (which no longer exists), silently dropping every season except those keyed under a different ID that resolved cleanly. Symptom: per-game `batting_innings` correct (different sync path), but `player_season_stats` summary showed only 3 seasons.
  2. Multi-step merges (A→B→C) would redirect A to B only; if B was later merged away, the insert hit the safety net and got dropped.
  Fix: filter by `undone_at IS NULL` and resolve transitively with cycle break — same pattern as the GR sync function. Manual cleanup also needed for already-poisoned rows: `UPDATE merge_logs SET undone_at = NOW() WHERE undone_at IS NULL AND removed_player_id IN (SELECT id FROM players)` to mark entries where the "removed" player is back in the players table.
- **"Absent" / "DNB" dismissals aren't innings** (v3.0.2.2): GR scorecards mark a batter "Absent" or "Did Not Bat" with `dismissalTypeId > 0` but no ball faced. CA's aggregate API correctly excludes these, but our per-game parser used to insert `batting_innings` rows for them — causing per-game counts to over-shoot aggregate by 1-2 rows for any player who's ever been Absent. Now filtered in both the batting-row insert and `_derive_partnerships_grassroots` (since absent batters were never at the crease). Existing over-counted rows need a one-time `DELETE FROM batting_innings WHERE dismissal_type IN ('absent', 'did not bat', 'dnb')` to clean up.
- **GR scorecard team-name parsing**: `isHome` lives on `matchSummary.teams`, NOT on the top-level `teams` array. Reading from the wrong field is silently OK (no error) but produces empty `home_team`.
- **Caught-behind (caught by the keeper)** (migration 075): **CA does NOT mark the keeper in `dismissalText`** — it reads plain `"c: C Cecchi b: A Ricci"`, no dagger, no `(wk)` (an early assumption that a `†` was present was WRONG — verified against live data Jun 2026: 6597 catches, 0 daggers). The real signal is **structural**: the innings' **fielding rows carry `wicketKeeperCatches`**, so a catch is "caught behind" **iff its catcher is the fielder with `wicketKeeperCatches > 0`** (or a stumping). `sync._innings_keeper_names(inn["fielding"])` builds the keeper short-name set; `sync._caught_by_keeper(dismissalText, keeper_names)` extracts the catcher (between `c` and `b`) and matches it (apostrophe-normalised) against that set. Persists `batting_innings.caught_behind` (nullable bool, surfaced through `v_effective_batting_innings`; manual branch → NULL; kept OFF the `dismissal_type` string so the many "count caught" readers are untouched). `NULL` = unknown → readers treat it as a plain catch. The four call-sites all build `keeper_names` from the same innings' `fielding` rows: the batting insert + `_extract_bowler_wickets` (sync), `backfill_caught_behind`, `iq_opponent` (live dossier) and `games.py` (scorecard opp rows). Readers that split out a "caught behind" slice: `aggregations.get_dismissal_breakdown` (the profile "HOW I GET OUT" donut), `iq_trends.player_deep_dive` (also un-collapsed `_DISM_MAP`, which used to map `"caught behind"→"caught"`, and added the missing short-code keys `c`/`b`/`st`), `yearbooks` season breakdown, and `iq_team` team batting breakdown (`_dismissal_key`, now also short-code-aware). **Backfill history** with `python -m app.scripts.backfill_caught_behind <org_id>` (or `all` / no arg for every org — re-reads scorecards, sets the flag in place; same network cost as a Full Rebuild but only touches `batting_innings.caught_behind`; new games get it automatically on sync).
- **Caught-behind, bowling side** (migration 076): `bowler_wickets.caught_behind` (nullable bool) is the mirror — set in `_extract_bowler_wickets` via the same `_caught_by_keeper(dismissalText, keeper_names)` on the `method == "caught"` branch (keeper_names from that innings' fielding rows). Splits the "HOW I TAKE WICKETS" donut (`aggregations.get_bowling_dismissal_breakdown`), the `iq_trends.bowler_deep_dive` scouting note, `iq_team._wickets_quality` (team "how we take wickets"), and the **live opponent dossier** (`iq_opponent` matches the opponent batter's catcher against our keeper in the live scorecard; `_DISMISSAL_ADVICE["caught behind"]` now fires, `DOSSIER_VERSION` bumped to 4 so caches rebuild). `bowler_wickets` is read directly (no effective view), so no view change. **Backfill** by re-running `python -m app.scripts.rebuild_bowler_wickets <org_id|all>` (re-derives the table with the flag). Also split: `iq._our_bowler_dominance` `how` array (matchup dismissal methods) and the **match scorecard** — `games.py` returns `batting_innings.caught_behind` on each of our batters' rows and `MatchScorecard.fmtDismissal` shows "(wk)" when caught-behind isn't already daggered (our players' live-enriched text and opposition rows already carry the `†` straight from the scorecard). NOT split (deliberate, low value): StatLab's derived caught/catcher leaderboards.
- **Fielding catches vs WK catches are fully held** — `fielding_stats.catches`/`catches_wk` per-game (from the scorecard's `wicketKeeperCatches`/`totalCatches`), `player_season_stats.catches`/`catches_wk`/`catches_non_wk` per-season (from `fieldingTotalCatches`/`fieldingCatchesWK`/`fieldingCatchesNonWK`). Outfield = `catches − catches_wk`. Split is shown on PlayerProfile/Leaderboard/TeamDetail/Yearbook/PlayerComparison/ShareCard/TeamAnalysis, plus (v8.5) BetterIQ Player Trends, the shared `PlayerProfilePanel` snapshot (`players.py` now returns `season_catches_wk`), AdminManualEntries review tables, and StatLab (`catches_wk`/`catches_non_wk` metrics). Combined-only surfaces that stay combined **by design**: catches milestones, player rankings, MVP/all-rounder/dismissals composites. `player_season_grade_stats` stores combined catches only (count-only use; can't back a grade-filtered WK split).

<!-- END original CLAUDE.md L12745-12779 -->
<!-- BEGIN original CLAUDE.md L12780-12799 -->
## PlayHQ Partner API — May 2026 Audit

**Finding**: Grassroots `/scores/*` IS returning scorecards for recent seasons (25/26 confirmed). The "204 for post-migration games" gap is minimal in practice — Applecross's May 2026 hard refresh got 4204 GR matches, 3947 new games, across all seasons including recent ones. The Partner sync was not needed.

**What was removed (May 2026)**:
- `sync_game_level_data()` — the disabled PHQ Partner game-level sync (was called with `all_games=[]`)
- `_backfill_player_playhq_ids()` — PHQ ID backfill from game appearances, never called in sync flow
- `process_game_updated_webhook()` — empty stub

**What was kept (still live)**:
- `deep_sync_player()` in sync.py — admin-triggered per-player resync via Partner API; low value now, but still callable from admin UI
- `suggest_phq_ids()` in sync.py — powers the "PHQ ID Match" admin page (`/admin/phq-match`)
- `playhq_partner_client.py` — still used by games router (live scorecard view for the rare Partner-only games), records router, and organisations router
- `playhq_id` on Player/Organisation models — retained as nullable legacy field; harmless and used for display in admin

**Data layer summary**:
- Season-aggregate stats (`player_season_stats`): Grassroots aggregate API → all 52 seasons ✓
- Game-level stats (`batting_innings`, `bowling_spells`, `fielding_stats`): Grassroots `/scores/*` → all seasons including 25/26 ✓ (204 gap is minimal)
- Live scorecard view for Partner-only games: PlayHQ Partner API via games router (rarely hit)

<!-- END original CLAUDE.md L12780-12799 -->
<!-- BEGIN original CLAUDE.md L12820-12838 -->
## May 2026 Historical Data Fix — Resolution Log

**Problem**: post-migration, every historical game had blank `home_team`/`away_team` AND Jack Barendse had ~280 batting rows instead of the expected 200. Two root causes.

**Fix 1 — duplicate batting rows from running both sync paths**:
PlayHQ Partner game-level sync was disabled in `sync_organisation` (see Sync Architecture above). Same physical match has different UUIDs in PHQ vs Grassroots; the existing-game skip is UUID-based; running both produced duplicate batting rows.

**Fix 2 — `isHome` lookup on wrong field**:
GR scorecard parser was reading `isHome` from the top-level `teams` array — silently absent, so every game's `home_team` was empty. The flag actually lives on `matchSummary.teams`. Fixed and re-parses cleanly.

**Verification (Applecross, post-wipe + hard refresh)**:
- games: 3957 (was 4418 — old number was bloated by PHQ/GR duplicates)
- batting_innings: 41423, bowling_spells: 26862, fielding_stats: 15495
- games with empty home_team: **0**
- Barendse, Jack: **200 batting / 168 bowling / 93 fielding** ✓

**Fix 3 — successful hard-refresh stuck at `running`** (discovered during the verification of Fixes 1+2):
`sync_organisation` only calls `finish_sync_run` when it owns the run (i.e. when called without a `run_id`). The hard-refresh handler owns the run itself but only called `finish_sync_run` in its exception branch. Fixed `club_admin.py::hard_refresh_org._run` to call `finish_sync_run(run_id, stats)` after a successful `await sync_organisation(...)`.

<!-- END original CLAUDE.md L12820-12838 -->

## Quick Sync button on /admin/sync (v9.105.2)

Clubs wanted new results almost at once without a whole-history Sync Now. `POST /organisations/{id}/sync/quick` (cap `RUN_SYNC`) starts a run through `_sync_safe` with `since = today - auto_sync.QUICK_LOOKBACK_DAYS` (7), the same incremental path the scheduled sync uses. It has its own run kind, `org_quick` (`auto_sync.QUICK_KIND`), kept out of `_WATERMARK_KINDS` and `_FULL_KINDS`. Reason: a quick run only looks 7 days back, so if it moved the watermark, a club that had been silent for a month and then pressed Quick Sync would have the month hidden from every later scheduled run. It shares `_org_sync_running` with Sync Now, so the two cannot overlap. Labels added in `SyncRunCard`, `NotificationModal` and `usage._SYNC_KIND_LABEL`. Checked by `backend/verification/verify_quick_sync.py` (route body, `_sync_safe` forwarding, real `plan_run` watermark with an `org_recent` control run) and in Chromium at 390px.

## Scheduled sync skipped Leederville's Round 1: the probe judged "nothing played" from grades we held (v9.106.5.1)

Leederville played Round 1 2026/27 on Sat 3 Oct 2026 in six grades. The Sun 4 Oct and Mon 5 Oct scheduled runs both recorded `no_fixtures_in_window` ("No fixtures played since ..., nothing to pull", 4ms and 7ms). CA's grade match lists held all six fixtures, each dated 2026-10-03 with `owningOrganisation` = Leederville, so the data was never the problem.

Cause: `auto_sync.fixtures_in_window` took its grade list from OUR `grades` table for the in-play season. A season row is created the first time a sync sees it, often in the pre-season when only one team has a grade (Leederville's PSWL North-East B side, first game 11 Oct). The A to I Grade teams appear when the draw is made. The probe saw one held grade, nothing in the window, and answered "nothing played" on every run. Only the season loop in `sync_organisation` (teams feed, `_resolve_org_grade`) creates grade rows, and the probe was what gated that loop. The existing guards covered a season we do not hold and a season held with NO grades, not one held with SOME. Every idle run also records a successful `org_recent` watermark, so nothing looked wrong. `skip_reason` is stored in the run's stats but `SyncRunCard` prints the same sentence for every idle reason.

Second defect found on the way: `grassroots_scores_client._grade_matches_cache` had no expiry, so a grade's match list lived until the next deploy and was shared by the probe, the sync, BetterIQ, social rounds and fantasy. It did not cause this miss (the probe counts a fixture by date, not status) but a list cached before a draw was published, or before a fixture turned COMPLETED, would hide the round from all of them.

Fix: `fixtures_in_window` now reads the club's teams from CA for each in-play season (`_ca_grade_guids`, same `grades` plus `grade` shape `sync_organisation` seeds from, non-UUID ids skipped) and returns `sync: True, reason: new_grade_to_seed` when CA lists a grade we do not hold. An empty teams answer adds nothing and falls back to the held grades. Cost: one `get_teams` call per in-play season per club per scheduled run. The grade match list cache is now `(fetched_at, matches)` with `_GRADE_MATCHES_TTL = 1800`; `force=True` still bypasses it.

Checked by `backend/verification/verify_probe_new_grade.py` against a real Postgres with only the CA calls stubbed and Leederville's real ids. Control run on the previous commit returned `{'sync': False, 'reason': 'no_fixtures_in_window'}` for a season held with only the PSWL grade, and the two TTL checks failed; all 11 checks pass after. `verify_quick_sync` still 18 of 18.

Not fixed here: a club already in this state stays missing until a sync runs. Quick Sync (last 7 days) on the club seeds the grades and pulls the round; the next scheduled run would also do it now. Other clubs may have the same gap for this weekend: look for `org_recent` runs with `no_fixtures_in_window` since the season opened.

## v9.106.28: sync repairs dropped players itself, and hand-added players merge on their own

Cause of the recurring "new player is missing from a game" (Cowcher, Watson on 3 Oct): sync stores a game once and `our_appearances_done` skips it for ever once ANY of our players has an appearance. A player unknown at the first sync (new to the club, or hand-added) stays out of it, and by the time the season-totals feed creates their record nothing re-reads the game. `relink_rostered_players` repaired it by hand, one club at a time.
Fixes, all additive and idempotent, no migration:
- `participant_relink.repair_stored_game`, called from the `our_appearances_done` branch in `sync_grassroots_game_level_data` with the scorecard already fetched for that match (every discovered match is fetched anyway, so no extra CA request). `resolve` is sync's own `_team_pid`, so "known" is decided in one place. Failures roll back that game only. Counted in `stats["gr_rows_repaired"]`.
- `participant_relink.adopt_identity`: where sync matches a roster participant to a player by full name, a record with no `grassroots_id`, `playhq_id`, CricketStatz id or import batch takes the participant id (only if no one in the club holds it), so the aggregate feed resolves to it rather than minting a twin. Counted in `stats["gr_players_adopted"]`.
- `services/hand_added_merge.py`, run by `sync_organisation` after every kind except `player_deep` and before the fee refresh: merges a hand-added record into its synced twin through `admin._merge_players_core` (so `merge_carry.CARRIED`, the merge log and undo all apply) when the pair is unambiguous. Rules in the module docstring. It writes an `auto_merge_hand_added` audit entry and re-scores the removed player's Fantasy seasons from round 1. `python -m app.scripts.merge_hand_added_players <org|all> [--apply]` is the same rule by hand, dry run by default.
Bug caught by the harness: sync passes `org_id` as a string and `_merge_players_core` compares it with a UUID column, so every automatic merge was refused as "another club" until `merge_pairs` normalised it.
Proof (real Postgres, CA fetch not involved; each control fails the behaviour): `verify_sync_repairs_dropped_players.py`, `verify_hand_added_merge.py` (a dozen look-alikes that must NOT merge), `verify_sync_refreshes_fee_days.py` (merge runs before the fee refresh). `verify_fantasy_player_merge.py` fails identically with these changes stashed (`fantasy_squads` already exists on a fresh database): a harness problem, not this change.
Left as it was: a returning player with older seasons and a same-name hand-added record is still a suggestion on the merge screen; the aggregate-feed twin of a hand-added player whose team-sheet id differs from the feed's is merged by the rule above, not by id.

### Fixture sync reconciles against the draw (v9.110.14)
Reported: after syncing Applecross's fixtures, BetterSelect Fixtures showed duplicates, and games that were no longer happening stayed on the list. `POST /fixtures/sync` upserted on the match GUID and never removed anything. CA re-issues a GUID when it redraws a round, so the old row stayed beside the new one; a game CA cancelled or dropped stayed forever. A second cause: the match lists came from the 30 minute in-process cache, so pressing Sync again could not see a change.
- `services/fixtures_reconcile.py` runs before the upsert. Stale = `source='grassroots'`, dated today or later, GUID not in this sync's list, and its grade's list was read this call and either lacks the GUID or says CANCELLED or ABANDONED. A row with no grade (older syncs never stamped one) is judged against every grade read, and only when none failed to load.
- Order: re-key onto the replacement GUID when exactly one stale row and exactly one listed game share grade, round, home/away and opponent (a twin row the old sync already made for that GUID is folded away unless it has an XI or votes); otherwise delete; otherwise, when `fixture_lineups`, `selection_drafts`, `vote_ballots`, `vote_fixture_overrides`, `vote_nudges`, notes or `is_final` exist, set `status='CANCELLED'` and keep it. Availability is per date, so it never counts as work.
- Trust: `get_grade_matches` returns `[]` for a failed fetch and for a genuine empty list, so `fixtures_source.org_grassroots_fixtures_checked` reads `grassroots_scores_client.cached_grade_matches` (only a real 200 is cached) and reports `failed` and per-grade `{match_guid: STATUS}`. An empty list never authorises a removal.
- The sync response gains `removed`, `rekeyed`, `cancelled`; the toast says what changed. The Fixtures list shows a CANCELLED badge and hides Select on such a row. `availability.py` and the selection overview skip CANCELLED. `selection_clash` and the other readers still see a cancelled game's XI (left as it was).
- Proof (real Postgres, network stubbed at `grassroots_scores_client._get`): `backend/verification/verify_fixture_sync_reconcile.py`, 31 checks. The control (previous commit) fails 19, including the duplicate, the ghost games and the warm-cache miss.

### Shared fixture ownership could be missed on a team-name spelling (v9.111.0)
`sync_grassroots_game_level_data` set `our_is_home`/`our_is_away` by `our_team_name == home_team_name`, comparing `teams[].displayName` with `matchSummary.teams[].displayName`. When the two spellings differ neither is true, so `home_org_id`/`away_org_id` stay NULL on a fixture the other club synced first and `club_game_sql` (which reads them) never counts it as ours. It now matches on the team id (`teams[].id` against `matchSummary.teams[].id` with `isHome`) first, then the name. Existing rows heal on the next Sync Now that reaches them; older ones need `python -m app.scripts.backfill_game_org_ids <org>` or a Full Rebuild.

### Sync progress sat at "0 / N" on a re-sync (v9.111.1)
The "Saving scorecards" progress write was the last statement of the per-game loop in `sync_grassroots_game_level_data`, after several `continue`s. A game that is already stored (`gr_games_skipped_done`, the common case on Sync Now) takes one of them, so the write only fired when a multiple of 25 happened to be a game that was fully processed. Shown on North Perth: 0 / 2,851 for a run the logs showed fetching about four scorecards a second. The write now sits beside `_check_sync_control`, ahead of every `continue`. Display only; the sync itself was unaffected. Also seen, left alone: `season_id = seasons[0][0]` near the same block names `seasons`, which is not defined in that scope (pyflakes), so a match missing from `match_to_season` would raise into the per-game handler.

### A stored game is re-read for missing rows for two weeks (v9.113.0)
Once any of a club's players had a `game_appearances` row on a game, `sync_grassroots_game_level_data` took the `our_appearances_done` branch and never read the game's batting, bowling or fielding again, so a scorecard stored before CA had finished it stayed short. `participant_relink.reread_stored_game` (called from that branch when `played_within(scorecard)`, 14 days) runs `attach` for every club player the team sheet names; `attach` only adds rows that are not there, so nothing is overwritten or deleted, and it uses the scorecard sync already fetched. An older game still takes `repair_stored_game` (missing players only). Checked by `backend/verification/verify_season_split_and_topup.py` (a game with one innings missing gets it, the stored figure is untouched, a second read adds nothing).

### A recent game stored with no player detail was outside every later window (v9.113.1)
Found by reading the live API for the reported player (Don Stewart, Summer Hill). The game page (`/games/{id}/scorecard`) rebuilds from live Cricket Australia data and uses our rows only to link names, so it showed his 3; the profile, which reads stored rows, did not. The stored game had a result and an appearance for him (the grade grid counted 4 seventh-grade games against 3 innings) but no batting, bowling, fall of wickets or partnerships, which is the shape of a game stored while CA had the result and not yet the detail. v9.113.0's 14 day re-read only helps for a game the run selects, and an incremental run drops any fixture older than its watermark less `OVERLAP_HOURS` (the `since` test in `sync_grassroots_game_level_data`), so the Sunday and Monday runs after the Saturday game were the only chances. `participant_relink.recent_games_without_detail` now returns the club's last-14-day games with no batting or bowling row from the club's own players (not the other club's, for a shared fixture) and the run reads those even outside its window. Checked end to end through `sync_grassroots_game_level_data` with CA stubbed (`backend/verification/verify_reread_incomplete_game.py`); the control against v9.113.0 fails 4 checks, the game is never fetched. Not caught: a game that has SOME of the club's rows and lacks one player's (a partial first pull); that is read again only while its date is inside the run's window.

### The re-read also writes fall of wickets and partnerships (v9.113.3)
The scorecard route draws batting from live CA data but reads `fall_of_wickets` and `partnerships` from our rows, so Don Stewart's 10 October 7th Grade game still had an empty partnerships panel after his innings was healed. `participant_relink.attach_innings_detail` (called by `reread_stored_game`) writes both with the sync's own `_derive_partnerships_grassroots` and club-innings test, per innings and per table only when the game has NO rows for that innings (a shared fixture's other club may have written them, and they cover both innings), never overwriting. `recent_games_without_detail` now also returns a recent game with no fall of wickets and no partnerships at all, newest first, capped at `MAX_REREAD` (40) so a club whose scorers never enter fall of wickets cannot make every run read a fortnight of games. Not rebuilt by the re-read: `bowler_wickets` (BetterIQ's wicket-by-wicket list); a Full Rebuild still writes it. Checked in `backend/verification/verify_reread_incomplete_game.py` (17 checks; control fails the 5 fall-of-wickets ones).

### A game naming a player with a dangling merge redirect was dropped, silently (v9.120.4.1)
Reported by Oak Park St Francis de Sales (support email, 18 Oct 2026): only the 2nd XI game from the weekend showed; the 1st XI and 3rd XI games of the last two weekends never arrived. Cricket Australia held all four, complete (1st XI Round 2 and 3, 2.7 President's Shield Round 1 and 2), with full batting and bowling on both innings, and the club's grades were seeded. The 2nd XI game that did show was stored while still `LIVE`.

How it was found, without database access. The club's `sync-logs` are readable without signing in (`GET /organisations/{id}/sync-logs`). Every counter in `sync_grassroots_game_level_data` has a name except one exit, so `gr_matches_seen` should equal `gr_games_new` + `gr_games_skipped_done` + `gr_games_skipped_no_data`. For this club it did not: the first run after the 10 Oct games were played (10 Oct 17:11 UTC, 04:11 AEDT on the Sunday) saw 33 matches and counted 31, and every run after it left 2 uncounted as well, up to the scheduled run at 17 Oct 17:23 UTC. The 17 Oct 22:34 UTC Quick Sync, after the 17 Oct games were scored, saw 36, counted 32 (5 done, 27 no data), and left 4. The 12 Oct Sync Now saw 1714 and counted 1695. The only exits from the per-game loop that add to no counter are the swallowed `except Exception` and the two `continue`s after a failed flush. A failure that repeats for the same games every run is a data problem, not a transient one.

Cause, reproduced. Cricket Australia reissued participant ids for 2026/27. 12 of the 54 people in the club's season feed had no `players` row under the new id (a `/players/{id}` and `/players/{id}/seasons` 404, so not merely hidden). Nine of them are on the four missing games' team sheets; seven have an old record under another id (found by full name). Five of those seven have their 2026/27 stats on the old record, which only a live `merge_logs` redirect from the new id explains. Two have stats nowhere: Kobi Maynard (in both 1st XI games) and Brayden Moore (in both 3rd XI games), and the games that were not stored are exactly the games those two are in. A redirect that resolves to a player who is not in `players` produces all three observations at once. Followed, it hands sync a player id that does not exist; the `game_appearances`, `batting_innings` and `bowler_wickets` inserts break their `player_id` foreign keys at commit; the per-game `except` logs one ERROR line and moves on. The aggregate pass meanwhile skips the person ("not found in players table") and `_resolve_org_player` refuses to create them because the id is "merged away". Every game naming either player was lost on every run, and the 2nd XI and Friday juniors games, which name nobody like that, stored normally.

CONFIRMED on the server (18 Oct), and the first guess about the data was wrong. A query for redirects whose immediate `keep_player_id` is missing returned 17 rows and neither player: most were chains that a second merge carries on to a real player, which is fine. Following every chain for the 29 people on the four team sheets (recursive CTE over `merge_logs`, final target checked against `players`) found no chain ending at a missing player, and exactly two players whose chain does not end: Kobi Maynard (`0117c8e2`) and Brayden Moore (`b13fb565`), each 10 hops and ending at itself. Their redirects LOOP (A to B to A, or a record merged into itself), and the cycle break in sync's transitive resolve (`while target in raw_redirects and target not in seen`) ends on the id itself: `merged_away[A] = A`. A was a player row the merge had deleted, so `_team_pid` returned an id with no `players` row. That is the same FK failure, reached by a loop instead of a missing target. After the fix was deployed the season-totals pass created a row for each of the two (the redirect was ignored), which is how they went from 404 to present.

Where the loops came from is still open (the rows were not read). The fix needs no answer to it, because `drop_dangling` judges the END of the chain, whatever shape it took.

Reproduced against LIVE Cricket Australia data, into a real Postgres seeded with the club's player records (ids and names from the public API): with no redirects the shipped code stores all four games and reports `new 9 / no_data 27`; with the two dangling redirects it reports `new 5 / no_data 27`, the four senior games gone, four `ForeignKeyViolationError` lines, no player row for either new id and no season stats for either person. That is the production run, figure for figure. The two stored-game counts differ by exactly the four games.

Fix.
- `services/merge_redirects.drop_dangling(db, redirects)`: splits a `{removed: kept}` map into live and dangling on the FINAL target (one read, `= ANY(CAST(:ids AS uuid[]))`). Called after the transitive resolve in the aggregate pass (`_sync_organisation_impl`) and in `sync_grassroots_game_level_data`. A dangling id is simply unknown: the game stores, the person is matched by full name (`participant_names.resolve_roster_by_name`) or created by the aggregate pass. A redirect to a player who exists still redirects.
- A loop or self-redirect resolves to the id itself, so it is dangling whenever that id is not a player (it is the removed one, deleted by the merge). The same helper covers it; once the aggregate pass has created a row for the id, the redirect reads as live and points at it.
- Per-game failures are counted: `gr_games_failed`, and `gr_game_errors` (first five, `{match, error}`, the driver message and DETAIL only, cut at `[SQL`). The two flush-failure `continue`s count too. `gr_dangling_redirects` says how many redirects were ignored. `SyncRunCard.jsx` shows an amber line when `gr_games_failed` is above 0.
- Proof: `backend/verification/verify_dangling_merge_redirect.py`, 22 checks against a real Postgres with CA stubbed, including a self-redirect and a two-id loop. The control (previous `sync.py`) fails 10 (8 before the loop shapes were added): the game naming the dangling player is gone, his innings is not on the old record, and every new counter is absent. A plain game, a live redirect and a game the database refuses for another reason (counted, not stored, does not stop the next game) are in the same run so absence is paired with presence.

Not done, on purpose.
- Where the looping `merge_logs` rows came from is unconfirmed. Do NOT look for this with an "immediate keep is missing" query (it also returns chains that resolve fine); follow each chain to its end. Candidate writers: the fill-in claim flow (`routers/players.py`, merges a minted new-id player into an existing record), `services/hand_added_merge.py` (runs after every sync), and a kept record that was later removed. The rows are left as they are.
- A failed game does not stamp `match_pull_failed`. The watermark still steps over it, so after this deploys the games already missed come back on a Sync Now (`org_full`), not on the scheduled run or a Quick Sync (7 days). Stamping would hold the watermark for a game that can fail for ever and grow every later window to the 90 day cap. That trade is the owner's call.
- With the redirects ignored, the aggregate pass creates a row under each new id. That row is a twin of the old record and the usual Merge Players step applies. The ignored redirects stay in `merge_logs`.
- `participant_relink._org_maps`, `sync_drift`, `admin.py` (~2254) and the fantasy repair modules each build their own redirect map and do not drop dangling ones. They read, they do not insert per-game rows, so none of them loses a game; left alone.


## CA's shared placeholder participant id was linked to one player (v9.123.2.3, Oct 2026)

Reported off Leederville CC: Jonah Cumming held 48 games (A to L grades, women's PSWL, three grades on one day) against CA's 12.

- **Evidence.** `audit_player_games` (asks CA, per held game, whether the player's id is on a team sheet): 37 of 49 games NOT on a sheet. `inspect_scorecard_player` traced the rows we hold to the CA rows behind them: all under `00000000-0000-0000-0000-000000000001` (name `********`, sometimes `J Cumming`, once `U Player_1`). CA gives EVERY redacted participant that one id.
- **Cause.** `sync.sync_organisation` links a team-sheet entry whose id the club never stored to the club player with the same full name (`participant_names.resolve_roster_by_name`) and writes it into `pid_by_guid`, the lookup shared by every game in the run. For the placeholder that mapping is wrong and sticky: every later game's rows under it (either side), and every redacted entry on our sheet, were credited to one player, including their `game_appearances`.
- **Fix.** `participant_names.is_placeholder_id` (a UUID below 2^16). `resolve_roster_by_name`, `sync._team_pid`, the `pid_by_guid` build and `participant_relink._known` all refuse it. A real fresh id still links by name.
- **Not done: the repair.** Rows already attached stay. They are found with `audit_player_games` and need a dry-run-by-default repair that detaches a player's rows from the games where their id is not on the sheet (partnerships and fall-of-wicket rows take NULL, bowler_wickets rows go). Genuine rows CA hides under the placeholder cannot be told apart and are lost. Not written yet, owner's call.
- **How wide.** Sync logs `attached unknown participant 00000000-0000-0000-0000-000000000001 to player <id> by full name` each time it happened: `docker compose logs betterstats-backend | grep "attached unknown participant 00000000"` lists the players, while logs last.
- **Verified.** `backend/verification/verify_placeholder_participant.py` (7 checks, no database). Control run on the previous `participant_names` attaches the placeholder to Jonah and fails the placeholder checks while the real-id check passes. `verify_dangling_merge_redirect` 22 and `verify_fantasy_late_scorecards` 13 pass; `verify_participant_relink` could not run here (needs an old git revision this clone lacks).

## A namesake's games on the wrong record, and the repair (v9.123.2.4, Oct 2026)

Follow-up to the placeholder-id entry above. **CORRECTION, same day:** the first reading below was wrong. `audit_player_games` on Mulgrave Combined's Luke Bennett (31 held, CA 16) showed 16 junior U11 games NOT on any sheet under his id, the CA row behind each being `L Bennett` id `03237a7b-...`, and this was taken to be a namesake linked by name. The classifier then followed merge chains and per-club uuid5 ids (it had only read direct merges) and the same 200 games came out 133 on the card, 67 via merges, 0 wrong: the U11 profile had been merged into him by the club. No confirmed case of a namesake linked by name exists. Option A below was chosen on the wrong reading.

- **Rule change (option A, the owner's call).** `participant_names.attachable_by_full_name(players)` offers a name only when exactly one player holds it AND that player has no CA or PlayHQ id (`grassroots_id`/`playhq_id`). Sync and `participant_relink._org_maps` use it. A hand-added record still links; a record with an id never does. A genuine re-registration is merged on Merge Players (the redirect then holds for good). Cost: a re-registered player with an id shows as two records until merged. `routers/games.get_scorecard` still has its own display-only name link for a profile hyperlink; not changed.
- **Shared judgement.** `services/game_attribution.classify(card, own_ids, merged_ids, org)` returns ON / MERGE / OFF / EMPTY from CA's card (team sheets and rows), counting merged-in ids (chains, and a per-club uuid5 of the raw id) and never the placeholder id. EMPTY (nobody on the card) is never OFF. The audit and the repair both use it.
- **The repair.** `scripts/repair_misattributed_games.py <org|auto> <player-id>`: dry run by default; `--apply --expect N --by name` where N is the plan's wrong-game count; one `audit_logs` entry (`repair_misattributed_games`) written in the same transaction holds every removed row in full; `--restore AUDIT_ID --by name` puts it back, once. For wrong games only, for that player only: deletes batting_innings, bowling_spells, fielding_stats, game_appearances, bowler_wickets (as bowler), milestones; NULLs partnerships batter1/2, fall_of_wickets.player_id, bowler_wickets.fielder_id (stored names stay). Never touches `player_season_stats`, hand-typed games, other players, or a record with no CA id. Other tables naming the player and game are listed with counts, not changed.
- **Known loss.** A genuine row CA hides under the placeholder id cannot be told from a stranger's, so it goes with the rest.
- **Not run on production yet.** Jonah Cumming (Leederville) and Luke Bennett (Mulgrave) are the known cases; the club-wide scan found more suspects, most of which were genuine merged registrations or CA totals that are simply missing.
- **Verified.** `verify_name_link_rule.py` (8, no database), `verify_game_attribution.py` (14, no database), `verify_repair_misattributed_games.py` (24, real Postgres, CA stubbed: plan changes nothing, wrong --expect and missing --by refused, hand-added record refused, only wrong games change, merged/empty/hand-typed games untouched, restore returns every table byte for byte, once). `verify_dangling_merge_redirect.py` had three expectations rewritten (22 pass): they asserted the old name link for records that hold an id.

## The name-link restriction was reverted (v9.123.2.5, Oct 2026)

The v9.123.2.4 rule (`attachable_by_full_name`: link by name only to a record with no CA/PlayHQ id) was chosen on the wrong reading of Mulgrave's Luke Bennett (see the correction above): his U11 games came from two same-name merges the club made on 23 July, almost certainly one Bulk Approve of "exact" pairs. No case of a namesake linked by name was found anywhere. The rule also stopped the name link serving the players it was built for (a club record holding an older id, a new registration id on the sheet). `participant_names.attachable_by_full_name`, its sync and relink callers and `verify_name_link_rule.py` were removed; sync, relink and `participant_names` are byte-identical to v9.123.2.3 (`e7c2366`), and `verify_dangling_merge_redirect.py` has its original expectations back (22). The placeholder-id guard (`is_placeholder_id`) and the repair stay. The real hazard Luke Bennett showed is the merge screen: see the same-day safeguard on exact pairs.

## The 12th man audit (audit tooling, Oct 2026, no release)

- **Reported.** Applecross: Jack Barendse reads 214 matches on BetterCricket and 213 on PlayCricket. Every season matched CA except Summer 2016/17 (CA 12, held 13). The header is raised to the Analysis grid total (`raise_games_to_grid_total`), and the grid counts every scorecard the player is named on.
- **The game.** 651d4d5a, the 2017 8th Grade Grand Final. Jack was 12th man: 12th of 12 on the team sheet, 11 batters on the card, no bowling, no catch. CA's match list for the player includes the game and CA's season total leaves it out, so CA disagrees with itself by one.
- **No marker exists.** Searched 223 raw scorecards (2016/17, 2025/26, 2026/27) and the PlayCricket match page. Player records carry four fields. Roles seen: Wicket Keeper, Captain, Vice Captain. `nonPlayingMembers` held a Coach (43 times) and was empty in all four of Jack's games. The only usable evidence is the shape of the card.
- **The three candidates.** Jack was named with no stats in 59a24d84 (explicit Did Not Bat at number 8), 8a5f61d3 (rained off, Applecross never batted, 4th of 13 on the sheet) and 651d4d5a. The owner confirmed 651d4d5a is the only one that should not count. CA counts the other two.
- **Evidence for the rule.** Six cases where the side batted and a name is off the card: four at slot 12 of 12 (Baetsen: CA summary 0 for a player whose only game it was; Venn-Brown and Jack gap 1; Shanmuganathan gap 2) and two inside the XI (Monument 8 of 12, Todesco 4 of 9), which CA counts. Fifteen named-only cases in games where the side never batted, all counted by CA (Elton Barendse, 12th of 13 in the rained-off game, CA 1 of 1). Small sample: the audit exists to test it on real clubs.
- **Sync does not store Did Not Bat.** `dismissalTypeId` 0 rows are skipped (`if dt_id == 0: continue`), and `routers/games.py` synthesises a Did Not Bat row for roster names at read time. So in the database all three candidate games are appearance-only.
- **The audit.** `python -m app.scripts.audit_twelfth_man <org|slug|all> [--max-games 200] [--pace 0.5] [--year Y] [--csv path]`. Writes nothing. One paced scorecard request per named-only game. Classes: TWELFTH_MAN, ON_CARD_DNB, SIDE_DID_NOT_BAT, INSIDE_XI, HAS_STATS, NOT_ON_SHEET, NO_CARD. Verdict per player and season against `player_season_stats.matches` (source `api`): EXPLAINED, OVER_FLAGS, PARTLY, MISSED, AGREES. Read OVER_FLAGS first: each one is a game CA counts that the rule would remove.
- **Next, only if the audit holds up.** Store the sheet slot on `game_appearances` (no position column today), and apply the rule inside `appearance_counts_as_match`, the one predicate five queries and the migration 266 view share. The sheet slot needs the scorecards re-read. Until then the club can take one match off a cell under Manual Entries, Adjustments.
- **Verified.** `backend/verification/verify_twelfth_man_audit.py` (37 checks, real Postgres 16, CA stubbed with CA-shaped cards): the seed first reproduces the reported gap (header 4, CA 3); the rule flags exactly the three 12th-man games; the rained-off game (including a player 12th of 13), the Did Not Bat on the card, the slot 8 of 12 case and a card row our tables lack are present in the audit and not flagged; each verdict branch is reached; no table changes; one request per game; `--max-games` stops at its allowance. The classifier was also run on Jack's four real scorecards (651d4d5a TWELFTH_MAN, 8a5f61d3 SIDE_DID_NOT_BAT, 59a24d84 ON_CARD_DNB, bb69d020 HAS_STATS) and on every Applecross team-sheet name in the 223 sampled cards (4 flagged, 2 inside the XI, 15 side never batted). Not run against a production database.
- **First run on the server hung with no output.** The audit's first query probed the per-innings views once per team-sheet row (`WHERE x.game_id = ga.game_id AND x.player_id = ga.player_id`). Against the production source-aware views (`superseded_ddl`) that took 38.4s on 39,520 appearances and 1,600 players in a scratch database, against 0.4s on the migration versions of the same views, and the script printed nothing until the stage ended. The suite had been built on the migration views and could not see it. Fixed: the views are read per chunk of 100 players with a bound `player_id = ANY(:pids)` (CLAUDE.md rule 11), the played test uses the raw `games` row (`not_played_game_sql`, which is what `appearance_counts_as_match` reduces to for a player with no row), progress prints at once, the transaction is `READ ONLY` with a `--timeout` (default 120s) on every statement. Same 9,120 appearances either way, 2.3s against 37.2s. `verify_twelfth_man_audit.py` now applies `superseded_ddl.STATEMENTS` first (38 checks). Any new script over these views gets the same treatment: bound arrays, never a per-row probe.
- **Built (v9.123.7).** The rule is now applied: see `archive/stats-figures-records-and-filters.md`, "A 12th man who did not play is not a match". The audit stays as the way to test any club before its games are backfilled. It now labels a flagged game in a player-season where CA's total is ABOVE what we hold as `CA_ABOVE_HELD` (cannot be judged), not `OVER_FLAGS`.


## CA fixtures called off but left COMPLETED (v9.123.9)

CA's match list entry carries `status` and `resultText` but not the per-team `resultType`; the scorecard's `matchSummary.teams[]` does. For the six Leederville games of 14 Nov 2020 the card reads status COMPLETED, `resultText` "Match drawn" and `resultType` ABANDONED on both teams, while Applecross's genuine draw reads DREW. The sync stores `games.ca_called_off` from the card it already fetches for every game, so there is no extra request. Backfill: `scripts/backfill_ca_called_off.py`, about one request per stored game with a named-only player. Full write-up in `archive/stats-figures-records-and-filters.md`.

## A game stored while CA still had it in play kept its in-play figures (v9.124.5)

Reported off Leederville CC (20 Oct 2026, the club president's email): after the weekend one player who scored 40 odd read 1 Fantasy point and one who took 4 wickets read 24, while PlayCricket had the right scores. The season totals feed was right (profile and milestones agree with PlayCricket); Fantasy reads the stored per-innings rows.

- **Cause, reproduced.** `sync_grassroots_game_level_data` stores a game's rows the first time it reads the card, whatever CA's status. A later read takes `our_appearances_done` and `participant_relink.reread_stored_game` only adds a row that is not there, so a figure stored as 1 not out is never replaced by the 43 it finished on. The sync windows make it permanent for a two-day game: it is dated on its first Saturday, the Sunday 01:00 (Perth) run reads it in play, Monday's run (window = last watermark less 26h) still reads it but only adds rows, and the Sunday after is out of window. v9.113.0 noted "a scorecard stored before CA had finished it stayed short" and fixed missing rows only; its verification asserted "the stored figure is untouched", which is the behaviour at fault for a figure.
- **Not established.** That Sushruth Menon's and Shubham's games were stored this way. No production data was reachable from the session. The dry run below answers it in one command.
- **Fix.** `services/card_figures_refresh.py` (`plan_game` read only, `apply_changes`, `refresh_stored_figures`): for a card CA calls COMPLETED, update the club's own players' stored batting (runs, balls, fours, sixes, not out, dismissal, caught behind, position), bowling (overs, maidens, runs, wickets, wides, no balls, economy) and fielding figures in place; a fielding row is added only where the player already holds one for the game (second innings fielded). Called from the `our_appearances_done` branch for a game from the last 14 days, using the card already fetched. `participant_relink.recent_unfinished_games` adds a recent game whose stored status is not COMPLETED/ABANDONED/CANCELLED to the run's re-read ids, so a game outside the window is still asked about; once a run reads it and CA says COMPLETED the status moves on and it drops out. Counters `gr_figures_refreshed` and `gr_games_refreshed` on the sync run. Nothing deleted; rows keep their ids.
- **Games already stored short** (the state production is in): `python -m app.scripts.refresh_card_figures <org> [--days 14]`, dry run by default, lists every figure it would change; `--apply --expect N --by "name"` writes them with one `audit_logs` entry holding old and new values; `--restore AUDIT_ID` undoes it (only where the figure still holds what the run wrote). Then `fantasy_round_drift <org> --apply`, or wait for the nightly job.
- **Not rebuilt.** Fall of wickets, partnerships, `bowler_wickets`, `games.innings_totals` are written once and a Full Rebuild still rewrites them.
- **Verified.** `backend/verification/verify_live_card_refresh.py` (33 checks, local Postgres 16, shipped sync and shipped `_round_player_scores`). Control run on the previous commit fails 11: Sushruth stays on 1 and scores 5 where 54 is right, Shubham stays on one wicket and scores 54.5 where 191 is right, for a game inside the window and one outside it. Paired checks: a figure that already matches keeps its row, a 40 day old game is left alone, a second run changes nothing, a card CA still calls LIVE never overwrites a finished figure, the script's wrong `--expect` and missing `--by` are refused, restore returns the in-play figures and removes the row it added, and an entry restores once. Reread, relink, dangling-redirect, season top-up, dropped-player and Fantasy late-scorecard suites pass.


## A player CA drops from the final team sheet (v9.129.32.1)

- The sync's roster loop (`sync.py`, "Roster: insert one GameAppearance per club player listed in the team-sheet") runs once, when the game is first stored. For a stored game, `participant_relink.reread_stored_game` and `repair_stored_game` add rows and never delete one, so a name read from a sheet before the game and later removed by CA kept its appearance.
- The stored-game branch (`if our_appearances_done:`) now ends with `withdrawn_appearances.mark_withdrawn` for a game inside `played_within`, after the figure refresh. Its own `try`/`except` rolls back and logs: a check must never fail a sync. Stats: `gr_appearances_withdrawn`, `gr_appearances_restored`.
- A game first stored COMPLETED is judged by `reserve_players.sync_flags` at insert (FALSE and a slot for everyone on the final sheet), so only a game stored while CA still had it in play has NULL rows to mark. In a fixture between two sides of one club a player is on the sheet if either side's sheet names them.
- See the stats guide rule 14e and the stats archive entry for the report, the evidence and the checks.


## A win stored as a loss, no winner (v9.132.4)

Reported by Shoalwater Bay: the 2025/26 Senior Female B Grade (SBCC Ladies B Grade) Grand Final shows as a loss on BetterCricket and a win on Play-Cricket.

- **Evidence (production, 27 Oct 2026).** The Grand Final (`da8f7d01-a69e-4200-9bf8-fb9c5c2fb5bd`, 15 Mar 2026) is filed under Secret Harbour Dockers' season, `home_org_id` Shoalwater, `away_org_id` Secret Harbour, `result` LOSS, `winning_team` empty. CA's card now reads "SBCC Ladies B Grade won by 32 runs", `isWinner` true and `resultType` WON for SBCC, so `winning_team_name` returns SBCC. Finals Round 1 had the same stored LOSS but its winner was set, so it showed correctly. `games.py` list SQL and `_result_for_club` fall back to raw `g.result` when the winner is NULL, and `_result_for_club` only flips it for a club that is not a recorded side. 31 COMPLETED games platform-wide held a WIN or LOSS and no winner.
- **Why the winner stayed empty (not proved).** The backfill (`existing_winner is None` in `sync.py`) runs only for a game the run reads, and an incremental run reads only fixtures inside its window plus `reread_ids`, so a row stored without a winner is never visited again once it ages out. The dry run `backfill_game_winners all` on 27 Oct 2026 found about 27 distinct games in nine clubs (Darwin, Tracy Village and PINT share fixtures; also Gosnells, Scarborough, Hoxton Park Tigers, Rouse Hill Rams, The Basin, Warrnambool). Only two are old (2006, 2018). Most are July to October 2026, so this is NOT just old rows: those games were stored with a result and no winner by the current code. Why the first read named no winner is not found: `winning_team_name` names one for a normal card, and the card read now does. Candidates, unproved: a card CA served incomplete at first read (the client logs `looks incomplete`), or an `isWinner` entry on the top-level `teams[]` with no `displayName`, which `winning_team_name` returns as None without consulting the summary. Check the stored raw card of one such game before changing `winning_team_name`.
- **Fix.** `services/game_winner.games_missing_winner` returns the club's COMPLETED games (a recorded side or its own season) with WIN or LOSS and no winner, any age, capped at 50; `sync_grassroots_game_level_data` adds them to `reread_ids` in its own try so a failure cannot clear the other re-read ids. `scripts/backfill_game_winners.py <org|all>` does the stored ones: one paced scorecard each, writes only a card winner that equals one of the two stored sides, `--apply --expect N --by`, one `audit_logs` entry, `--restore AUDIT_ID` (append-only: "restored" is read from the restore entry, no audit row is edited).
- **Not done, on purpose.** The nine readers were not changed. A guess about whose verdict a winner-less `result` is would have to be made in nine copies and would put the list and the W/L headline at odds. `ops/diagnostics/club_grade_result_check.sql` shows a club's grade as stored, including fixtures filed under another club's season.
- **Verified.** `backend/verification/verify_game_winner.py` (16 checks, local Postgres 16, shipped `sync_grassroots_game_level_data`, `_club_results` and `_result_for_club`): the 90 day old Grand Final is read again, gets its winner, reads WIN on the scorecard and counts as a win; a game with its winner, a draw and another pair's game are not read. Control run with `sync.py` from the previous commit fails 5: the old game is not read, stays without a winner, still reads LOSS and still counts as a loss. `verify_backfill_game_winners.py` (18 checks): dry run writes nothing, a card winner matching neither stored side is left, wrong `--expect` and missing `--by` are refused, one audit entry, restore returns only what the run wrote and an entry restores once.

## A team the association moves to another grade keeps its XI, draft and votes (v9.132.7, Oct 2026)

- **Reported.** Applecross's 8th XI went from One Day Grade 6 to Grade 5. Sync fixtures could not follow it: `fixtures_reconcile` re-keys only inside one grade (`_row_key` holds `grade_id`), so the Grade 6 rows were removed or, with an XI, draft, votes or note on them, CANCELLED, and empty Grade 5 rows were created beside them. A vote medal ticked for Grade 6 (`medal_grade_ids` expands the ticked grades by NAME) never counted a Grade 5 vote. "Fill from last week" (`previous_xi`) looked in the Grade 5 key and in the squad's current teams and found nothing.
- **Fix.** `fixtures_reconcile` step 1b: a stale row (or a row an earlier sync CANCELLED, `find_moved`) is re-keyed onto a game CA lists in a DIFFERENT grade on the same day for the same team of ours (`grade_move.our_side_name`), only when exactly one row and one game share that key and the game is not in-house. The row keeps its id, so lineup, draft, locks, notices, votes, nudges and notes stay put with no table-by-table copy; the main upsert then writes the new grade, opponent and an UPCOMING status. An empty twin is removed, a twin with work is left and the row not moved. `services/grade_move.extend_medals` adds the new grade to every grade-limited medal that counts the old one by name (never removes a tick, never touches an all-grades medal); it also runs from `squad_sides.replace_sides` when a squad's one team is swapped for another grade. `previous_xi` gets a last scope: the fixture's own team name, with or without a squad. The route returns `moved` and `medals_extended` and says so in `detail`.
- **Not done, on purpose.** Played games are not moved: stats belong to the grade the game was played in and derive on read. The squad's team is not re-pointed by the sync (that is squad configuration somebody set). No migration.
- **Verified.** `backend/verification/verify_fixture_grade_move.py` (46 checks, local Postgres 16, shipped `sync_fixtures`, `previous_xi`, `replace_sides`; only the CA client stubbed). Control run against the previous commit fails 16: the rows are not moved or keep both copies, the medal does not count Grade 5, the cancelled row stays cancelled with its note, no last-week XI is found, `replace_sides` widens nothing. `verify_fixture_sync_reconcile.py` (37), `verify_squad_sides.py` (48), `verify_multi_squad.py` (44), `verify_fixture_side.py` (25) and `verify_foreign_fixtures_and_selection_templates.py` (42) still pass.

In-house games stored one-sided (28 Oct 2026): Applecross "Shaylyn Wijesinghe" showed 96 career games against Cricket Australia's 98. Walking every Applecross grade's matches for her participant id found 98 games, 88 with a batting or bowling row; six of the gap were fixtures between two Applecross teams (Red v Pink, Red v Ruby, Red v Black), where her side never had a row. Cause: `sync_grassroots_game_level_data` took `our_team = next(first team owned by the club)`, and `our_team_pids`, `our_team_roster_guids`, the GameAppearance loop and `is_club_innings` all read that one team, so the other side's players were treated as the opposition. Fix: `our_teams` (every team the club owns in the match) feeds the rosters, appearances (each with its own team name) and the innings classifier; `our_team` stays the first for the fields that name one side. For an existing game the gate is per side (`our_side_pids`), and only a side with no appearance is stored, so a side already held is not inserted twice. A match with one team of ours behaves exactly as before. NOT run against Postgres from the sandbox (no server): prove it with `verify_same_club_fixture.py` plus a two-team synced card, control against the previous `sync.py`, then Full Rebuild a club that has in-house games. Not covered: `get_scorecard` still treats one side as ours for links on such a card (the other side reads as the opposition, unlinked); `classify_match_result` still reads the first team.

Retired Clean Opposition Stats (28 Oct 2026, v9.134.3): `POST /club-admin/cleanup-opposition-stats`, its API method and its button on `/admin/sync` are removed. It was a one-off for the pre-fix parser that gated stat inserts on "is this pid one of our players" instead of "is this pid on our team in this game"; sync gates per team now and a Full Rebuild recreates every game under that rule. It also deleted any per-game row whose player was not on the stored team sheet, which is destructive when a sheet is late or incomplete. Fix Missing Totals (`POST /club-admin/backfill-aggregates`) stays, under a collapsed Repairs heading: sync already runs `_backfill_missing_season_stats` on every full run and any run that adds games, so the button only covers an incremental run that added none (after a merge or import). Not checked: whether Play-Cricket (UK) clubs rely on it; the endpoint is kept for them.

## v9.141.3: Sync fixtures also records COMPLETED games (North Perth Round 1)

North Perth synced fixtures after Round 1 was played and nothing before Round 2 appeared, so Round 1 could not be voted on. `get_grade_fixtures` kept only UPCOMING/LIVE matches dated today or later, so a round played before the club first synced never became a `fixtures` row, and `list_vote_fixtures` reads played fixtures from that table.

Fix: `get_grade_fixtures`/`get_grades_fixtures`/`org_grassroots_fixtures_checked` take `include_completed` (default off). Only `routers/fixtures.sync_fixtures` passes it. COMPLETED games come back with status `COMPLETED`, any date; an earlier-synced row keeps its id and XI and has its status moved to COMPLETED. Played games are in `incoming_ids` but are not passed to `reconcile` as re-key candidates. ABANDONED and NO RESULT games are still not added. The response carries `played_added`. Check: `verification/verify_fixture_sync_completed.py` (control run against the previous commit fails on the missing Round 1 and the missing COMPLETED status).

## v9.175.3: result drift and forfeits (Applecross OD6 Black, Dec 2026)

Applecross's Mid Season Review showed OD6 Black at 2 wins and 6 losses; CA's ladder says 4 and 4. Two causes in sync:

- **Stale mid-chase result.** The 28 Nov game v NBCCC was first read during the chase (NBCCC 7/135 v Applecross 7/104 after 30.3 overs) and stored with NBCCC as winner and LOSS. `winning_team`, `result` and `innings_totals` are only filled when NULL, `refresh_stored_figures` only runs within 14 days, and `recent_unfinished_games` skips rows already COMPLETED. So nothing ever corrected it. CA's final: Applecross won by 3 wickets, 7/167 v 7/163.
- **Forfeit never stored.** The 31 Oct game (won by forfeit) has a COMPLETED card with no players and no innings, and the per-game no-data check (`bat_count == 0 and bowl_count == 0 and appear_count == 0`) rolled the new game row back every time.

Fix: `game_winner.held_results` reads the club's games of the last 200 days (as home, away or season owner), and `result_drift` flags a match outside the run's window when the list names one winner and we hold the other side (`winner`) or hold nothing (`not_held`). Only matches with a club-owned team count, capped at 30 a run (`gr_result_drift_*` stats). For those, a COMPLETED card whose winner side differs from the held one sets `winning_team` to the row's own team spelling (the row said "NBCCC OD5", the card "NBCCC OD6"), flips WIN and LOSS, replaces `innings_totals`, and the figure refresh runs whatever the game's age (`gr_winners_corrected`). `_is_forfeit` (COMPLETED, a `*_FORFEIT` result type, one winner) lets a new game with no detail commit (`gr_forfeits_stored`). A failed `held_results` read compares nothing.

Check: `backend/verification/verify_result_drift.py`, 19 passed. Control on f53a603: 10 failed (exactly the drift and forfeit checks) and 9 passed. `verify_game_winner` 16/0 and `verify_short_fow_completed_card` 21/0. `verify_reread_incomplete_game` (3 fails) and `verify_live_card_refresh` (1 fail) fail identically on f53a603, so those failures were already there. `verify_participant_relink` needs commit 70dbd45, which this shallow clone lacks.

The Season Pulse slide also cut the list at 10 grades, which hid 6th Grade and PSWL South B (Applecross has 16). See the BetterPosts archive.

## Dead sync rows: a crashed scheduled sync showed as running for days (v9.178.2.2, 31 Dec 2026)

- **Reported.** The Usage page listed two "Sync (Sync Now)" runs for Melville Cricket Club, 84h and 108h old, started by "system", both at "Season totals 5% (3/32)".
- **Cause of the stuck rows.** They were the Sunday and Monday scheduled runs. The scheduler calls `sync_organisation` with no `run_id`, so `_sync_organisation_impl` opened the row, and only its last line closed it. Anything that raised before that line went to the scheduler's `except`, which logged `Sync failed for org` and moved to the next club. Manual syncs were never affected (`_sync_safe` and the hard refresh close their own rows). Cancel Sync on All Clubs set `sync_runs.control`, which only a live loop reads, and it only looked at the newest row.
- **Why Melville's sync raises: NOT found.** It is a full run each time because the club has never completed one, and it stops in the fourth season of the feed (Summer 2023/24). The same code over Cricket Australia's live answers for the club's first five seasons completes on an empty database, and again with every 2023/24 grade and player already held by another club, so it depends on rows only production has. The production log line has the error, and the next failed run stores it in `sync_runs.error`.
- **Fix.** `sync_organisation` opens and closes the row for a caller with no `run_id`. `_LIVE_RUNS` (run id to club id) says what this process is working on; `sync_run_is_live` also accepts the two in-memory club guards, for a Full Rebuild's wipe and the gap before a task starts, unless another run of the club is the live one. `stop_sync_run` closes a dead or paused row at once and flags a live one. `super_club_sync_control` cancels every open full-sync row of the club. The Usage panel's payload has `dead`, `can_cancel` and `cancelling`, with `POST /club-admin/usage/background-processes/syncs/{run_id}/cancel` behind the button. Competition grouping and player deep syncs share the table but never read `control`, so they offer no Cancel.
- **Not changed.** A live sync still stops only at its next checkpoint (a season or a few dozen games). There is no way to end one stuck on a single call other than a restart. A restart closes every running row and starts the interrupted full syncs again.
- **Verified.** `backend/verification/verify_dead_sync_runs.py` (26 checks, local Postgres 16, shipped scheduler loop, sync and routes, only the CA client stubbed). Control run on the previous commit: 21 fail, among them the crashed row still `running` and the club's Cancel leaving both rows open. `verify_sync_refreshes_fee_days` 8, `verify_new_club_premiership_sync` 12, `verify_quick_sync` 18, `verify_public_cache` 184, `verify_public_cache_topup` and `audit_route_access` give the same result on both commits. The panel was driven in Chromium against the production build (9 checks, 1400px and 390px).
