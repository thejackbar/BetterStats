# UK Expansion — Play-Cricket Data Source (Jun 2026 investigation)

How England & Wales club cricket data is published, and how BetterStats could
consume it to expand into the UK. This is the UK counterpart to the **Cricket
Australia** "Data Source Topology" section in `CLAUDE.md`.

**TL;DR**
- UK club cricket runs on **Play-Cricket** (`{club}.play-cricket.com`), an
  ECB-run, **server-rendered Rails** platform. The pages carry no rich client
  JSON — the only XHR you see in the network tab is third-party telemetry.
- The real data tap is the official **Play-Cricket API v2**
  (`https://play-cricket.com/api/v2/*.json`), **token-gated per club**.
- It exposes **full scorecards but NO statistics endpoints** — every season
  aggregate must be computed from the per-innings data.
- Access is for **clubs/leagues to export their own data**; third-party
  aggregation needs an ECB exception. **The ECB's own advice is the BYO-token
  model** (clubs paste in their own token) until you reach hundreds of clubs /
  thousands of users, then approach them for partner access.
- **Scope**: a token authenticates *you*, the `site_id`/`match_id`/`division_id`
  you pass selects *whose* data — published cross-club data *appears* broadly
  readable, but you're contractually the data controller for **your own club
  only**. The clean, in-scope cross-club data is the **opponent half of your own
  games**; a full opponent dossier needs a **league-site token** (covers every
  member club). See §4.
- This is **not** a drop-in for the Australian "open proxy, pull every club"
  pipeline — it's per-club, authenticated, and scorecard-only.

---

## 0. December 2026 update (supersedes parts of §2, §4 and §8)

Re-checked on 19 Dec 2026. What changed since the June write-up:

- **The API is now v3, with official public docs**:
  `https://england-and-wales-cricket-board.github.io/play-cricket-api-docs/`.
  Base URL `https://www.play-cricket.com/api/v3/`, GET only, `api_token` as a
  query param. v2 "remains available for legacy integrations during a
  transition period" (no end date). Build against v3.
- **v3 shape changes**: paged responses (`page` param, `data[]` +
  `has_next_page`); `season` required on `matches.json`; `division_id` or
  `team_id` required on `result_summary.json`; `from_entry_date` /
  `end_entry_date` (dd/mm/yyyy, results accept `Thh:mm:ss`) for incremental
  pulls; `include_unpublished=yes`. Deletions come back as `status: Deleted`
  on the record (no deleted-matches endpoint). Organisation endpoints:
  `CCBs.json`, `clubs.json`, `league_sites.json`, `sites/{id}/teams.json`,
  `competitions.json` (`league_id`, `season`, `competition_type`; division and
  cup ids change every season), `competition_teams.json`.
- **`sites/{id}/players` returns `member_id` and `name` only.** No date of
  birth, email or team. Age-based features (junior grades, DOB on the player
  page) need the club to type DOB in, as BetterSelect already allows.
- **Token scope is now documented, and it is enforced server-side per the
  docs**: a club token covers "teams and players associated with your club;
  fixtures and results for matches your club participates in". A league
  (competition) site token covers "all clubs, teams, and matches in the leagues
  you administer". 403 = "does not have access ... to the organisation you
  requested". The June doc's "appears broadly readable" was a v2 community
  report (`pyplaycricket`, and BridestoweBelstoneCC/Cricket-Live-Stream whose
  code reads the opposition's `site_id` with its own key). Treat it as v2
  behaviour that v3 is designed to close.
- **Policy wording, v3 docs**: the API "is intended for clubs and competitions
  to retrieve their own data ... It is not available as a service for those
  looking to build products". The help-centre article on commercial access
  still recommends products let clubs add their own tokens and contact the
  helpdesk at hundreds of clubs / thousands of users. BYO token stays the plan.
- **Rate limits**: per endpoint with a burst allowance, numbers unpublished.
  On 429 wait at least 60 s. Docs recommend `from_entry_date` polling and
  match-day-only polling. Not real-time.
- **No ball by ball** anywhere in the API; `match_detail` is the full card
  (bat, bowl, fow, extras, toss, umpires, scorers, points). The only
  ball-by-ball route found is the PCS Pro scorer's local output file.
- **No unofficial JSON tap.** Club subdomains now serve an F5 JavaScript
  proof-of-work bot challenge, and the API host returns an F5 403 to our cloud
  sandbox (without a token, so not conclusive about IP blocking). No public
  live-score JSON feed was found. Scraping stays rejected.
- **No replatform of Play-Cricket found.** v3 is the visible modernisation.

**First thing to do with a real token** (Maidenhead & Bray offered): run a
read-only probe from the production server, v2 and v3 side by side: own
`site_id` matches/results/players; an opponent's `site_id`; `match_detail` for
an M&B game and for a game M&B did not play; `league_table` for M&B's
division; and a `clubs.json` listing. That settles the scope question with
evidence instead of reports. Their league site is
`berkshirecricketcomps.play-cricket.com`, the candidate for a league token.

## 1. How play-cricket.com serves data

Play-Cricket is a **server-rendered Rails app**, one subdomain per club
(`maidenheadbray.play-cricket.com`). Scorecards and the `/player_stats/...`
pages are baked into the HTML on the server — there is **no internal client-side
JSON API** feeding the page the way Cricket Australia's Pulselive SPA does.

Consequence: a browser network capture of a Play-Cricket page shows **only
telemetry**, never data. Observed beacons (all noise for our purposes):

| Host | What it is |
|---|---|
| `bam.nr-data.net` | New Relic browser RUM (page-load timing / JS errors). The `perf={…timing…}` blob and `af=err,spa,xhr,stn,ins`. |
| `google-analytics.com/g/collect` | GA4 page-view pings (`en=page_view`). |
| `cdn-ukwest.onetrust.com/consent/….json` | OneTrust cookie-consent config. |

The only useful signal in those captures is the **page URLs in the `ref=`/`dl=`
params**, which reveal the id scheme:
- `…/website/results/494955` → a match (`match_id` 494955)
- `…/player_stats/batting/1031804` → a player record (`player_id` 1031804)

**Scraping the HTML is possible but brittle and a terms breach — don't.** The
API gives strictly more than the rendered pages.

## 2. The Play-Cricket API v2

- **Base URL**: `https://play-cricket.com/api/v2/`
- **Format**: everything is `.json`
- **Auth**: every call requires `api_token` (issued per club/league — see §4;
  not openly registerable).

| Endpoint | Key params | Returns |
|---|---|---|
| `matches.json` | `site_id`, `season` | Fixture list (upcoming + played), no result detail. **Discovery / fixtures.** |
| `result_summary.json` | `site_id`, `season` | Results + match meta + per-team points + per-innings scores + a **`last_updated`** to poll on. **Primary incremental discovery.** |
| `match_detail.json` | `match_id` | **Full scorecard** — fixture, team sheets, batting/bowling/FOW for both teams. The rich one (see §3). |
| `league_table.json` | `division_id` | League standings (→ ladders). |
| `players.json` | `site_id` | Roster + `player_id`. |
| `teams.json` / `teams_in_division.json` | `site_id` / `division_id` | Team metadata. |
| `divisions.json` / `cups.json` / `competitions.json` | league / season | Competition structure. |
| `sites.json` / `clubs.json` | search | Club → `site_id` lookup. |

**Integrator pattern** (and the ECB's recommended usage): poll
`result_summary` for the fixture list + `last_updated`, then call `match_detail`
per match **only when it has changed**. This is the same shape as our CA flow
("grade → `/scores/grades/{id}/matches` → `/scores/matches/{id}` per match"),
just per-club and token-authed.

### IDs are integers, not GUIDs
Play-Cricket ids (`match_id`, `player_id`, `competition_id`, `team_id`, …) are
integers. They slot into our existing per-club collision scheme: store the raw
id in `grassroots_id` and mint `id = uuid5(org, raw_id)` on collision, exactly
as we already do for AU players/grades/seasons.

## 3. `match_detail.json` → BetterStats schema map

The payload is a near-perfect fit for our existing tables (full field list in
the ECB's "Match Detail API" PDF; example below is abridged):

| Play-Cricket field | BetterStats target | Notes |
|---|---|---|
| `match_details[].id` / `match_id` | `games.id` | Integer → `uuid5(org, id)` per-club. |
| `competition_id` / `competition_name` | `grades` | "competition" = our grade; `league_id`/`league_name` is the parent league. |
| `match_date` (DD/MM/YYYY) | `games.played_at` + derive `Season.year` | **Season is a query param, not in the payload** — derive the year from the date (same fallback we use for CA). Note UK date format. |
| `ground_name` / `ground_id` | venue | |
| `home_team_*` / `away_team_*` / `home_club_*` / `away_club_*` | `games.home_team` / `away_team` | Both team *and* club ids — richer than CA. |
| `result` / `result_description` / `result_applied_to` | `games.result` | `match_result_types[]` enumerates the codes. |
| **`toss` / `toss_won_by_team_id` / `batted_first`** | *new column(s)* | **CA's `/scores/*` does NOT carry toss** (CLAUDE.md notes toss analysis is "out" for AU). Play-Cricket gives it → unlocks BetterIQ toss/captaincy analysis (brief §4). |
| `players[].home_team[]/away_team[]` → `player_id`, `captain`, `wicket_keeper`, `position` | `players`, `game_appearances.is_captain` | `player_id` is a person id; treat as potentially shared across clubs (reuse `grassroots_id`/uuid5). |
| `innings[]` → `runs`, `wickets`, `overs`, `declared`, `extra_byes`/`extra_leg_byes`/`extra_wides`/`extra_no_balls`/`extra_penalty_runs`, `total_extras`, `revised_target_runs`/`overs` | innings totals | **Extras ARE present** — `iq_team` notes "extras we don't store" for AU; here we can reconstruct exact scores. |
| `innings[].bat[]` → `batsman_id`, `runs`, `fours`, `sixes`, `balls`, `how_out`, `fielder_id`, `bowler_id`, `position` | `batting_innings` | `how_out` codes (`b`, `ct`, `no` = not out, plus `lbw`/`st`/`ro`/`hw`/`dnb`/`absent`) need a dismissal-code map → `dismissal_type`. Apply the same "absent/DNB aren't innings" filter we use for AU. |
| `innings[].bowl[]` → `overs` ("9.5" notation), `maidens`, `runs`, `wides`, `wickets`, `no_balls` | `bowling_spells` | Cricket-notation overs → balls, same `_overs_to_balls` (10.2 = 62). |
| `innings[].fow[]` → `runs`, `wickets`, `batsman_out_id`, `batsman_in_id`, `batsman_in_runs` | fall-of-wickets / `partnerships` | Comes with the incoming batter's score at the fall — feeds partnership reconstruction directly. |
| derived from `bat[].fielder_id` + `how_out` + `bowler_id` | `fielding_stats`, `bowler_wickets` | Same derivation we already do from CA cards. |
| `points[]` (game / penalty / bonus, incl. 2nd-innings) + `league_table.json` | ladders / `ladders.py` | League points are first-class here. |

**`match_detail` returns BOTH teams' full scorecards** — so the BetterIQ
opponent-dossier model (keep the opponent half of the card; our `our_team_pids`
gate) ports directly, and we'd own the data legitimately instead of scraping it.

Abridged example shape:
```jsonc
{ "match_details": [ {
  "id": 123456, "status": "New", "last_updated": "01/02/2018",
  "league_name": "...", "competition_name": "Division 1", "competition_id": "71400",
  "match_date": "10/06/2017", "ground_name": "...",
  "home_team_name": "3rd XI", "home_club_name": "Chingford CC",
  "away_team_name": "2nd XI", "away_club_name": "Chingford Quackers CC",
  "toss": "...won the toss and elected to bat", "batted_first": "12640",
  "result": "W", "result_applied_to": "208057",
  "points": [ { "team_id": "12640", "game_points": "0", "bonus_points_batting": "3", ... } ],
  "players": [ { "home_team": [ { "position": 1, "player_name": "...", "player_id": 3778631,
                                  "captain": false, "wicket_keeper": false }, ... ] },
               { "away_team": [ ... ] } ],
  "innings": [ {
    "team_batting_name": "Chingford CC - 3rd XI", "team_batting_id": "12640",
    "innings_number": 1, "runs": "100", "wickets": "2", "overs": "10", "declared": false,
    "bat":  [ { "position": "1", "batsman_id": "3778631", "how_out": "b",
                "bowler_id": "3778926", "runs": "30", "fours": "2", "sixes": "1", "balls": "21" }, ... ],
    "fow":  [ { "runs": "40", "wickets": 1, "batsman_out_id": "3778631",
                "batsman_in_id": "3778630", "batsman_in_runs": "10" }, ... ],
    "bowl": [ { "bowler_id": "3778926", "overs": "5", "maidens": "2",
                "runs": "50", "wides": "0", "wickets": "1", "no_balls": "0" }, ... ]
  }, ... ]
} ] }
```

## 4. Token scope — what a club token can actually see

A token authenticates **you**; the `site_id` / `match_id` / `division_id` you
pass selects **whose** data. The open-source `pyplaycricket` client confirms the
mechanism: every request is `single configured api_token` + a caller-supplied id
(`config.MATCHES_URL.format(site_id=…, api_key=self.api_key)` etc.) — there is no
per-id authorisation in the client, and its README tells you how to find
*another* club's `site_id` "if you want to return all the fixtures for another
club." So **technical reach** and **contractual scope** are two different things,
and both bind:

- **Technically**: the API serves **published** data fairly openly to any valid
  token — other clubs' rosters, fixtures, results, league tables and published
  scorecards appear reachable by passing their `site_id`/`match_id`/`division_id`.
  *(Confidence: community-reported via `pyplaycricket`, NOT tested against a live
  token. The server may reject unfamiliar `site_id`s and the ECB has been
  tightening — verify with a real token.)*
- **Contractually**: the grant is *"a club … to extract **their own** data … as
  data controllers."* You are the data controller for **your club only**. Even
  where another club's published data is fetchable, building a product on it with
  a single club's token is **outside the authorisation**, and they suspend on
  "irregular patterns." For a commercial product the contract is the binding
  constraint, not the technical reach.

Scope by data type, with **one club's** token:

| Data | Your own club | Opponent **within your games** | **Any other club** |
|---|---|---|---|
| Fixtures / results | ✅ `matches.json`/`result_summary.json?site_id=you` | ✅ same fixture | ⚠️ *appears reachable* — pass their `site_id` (published) |
| Full scorecards | ✅ `match_detail.json?match_id=` | ✅ **both teams in every card** | ⚠️ *appears reachable* if you know the `match_id` |
| Players (roster) | ✅ `sites/{site_id}/players` | ✅ team sheets in card | ⚠️ *appears reachable* — pass their `site_id` |
| **Player statistics** | ❌ **no endpoint** — compute from scorecards | ❌ compute from scorecards | ❌ **no stats endpoint for anyone** |
| Club info | ✅ `clubs.json`/teams | ✅ club ids in card | ⚠️ `clubs.json` is a cross-club **directory** (reference data) |
| Venue info | ✅ `ground_name`/`ground_id` | ✅ | ⚠️ embedded in any match you can fetch (no standalone venue endpoint) |
| League tables | ✅ `league_table.json?division_id=` | — | ✅ **inherently multi-club** — a division's table lists every club in it |

**Two hard limits that apply to everyone** (own club *and* others):
1. **No statistics endpoint at all** — you can never pull pre-computed
   player/club stats; you compute from scorecards. "View another club's player
   statistics" is therefore only possible by fetching their scorecards and
   aggregating yourself.
2. **Private/unpublished data is presumably own-site only** — member PII
   (emails/phones), unpublished matches, contact details. The published →
   private boundary is the main thing **not yet verified** without a token.

**Implication for opposition scouting (BetterIQ):**
- *Authorised, no caveats*: opponents **within your own fixtures** — `match_detail`
  carries both team sheets and both innings, so you get full head-to-head
  scouting of anyone you've played (the mirror of the AU `our_team_pids` trick,
  but here we keep both halves of *our* games).
- *A full opponent dossier* (their form across all their games, not just vs us)
  cleanly needs the **opponent's** token, a **league/competition-site token**
  (one token → every member club's fixtures/results/tables/scorecards, filtered
  by `division_id`/`cup_id`), or partner access (Phase 2). **Onboarding a whole
  league is the most powerful in-scope unit** — it restores the AU-like
  "scout anyone in the competition" capability legitimately.

## 5. Access policy (the constraints that shape strategy)

Quoting the ECB help centre (verbatim):

- **No statistics endpoints.** *"A club can access the full scorecards of their
  games but we do not offer endpoints for statistics, which remains a
  Play-Cricket only functionality."* → The `/player_stats/...` pages are **not**
  available via API; **we must compute every aggregate ourselves** from
  `match_detail`.
- **Per-club, agreement-gated.** *"If your club wishes to access the API, then a
  main admin or committee member will need to contact the help desk … to sign an
  agreement on the club's behalf and authorise access to the club's data. We can
  then issue you with a[n] API key."* Access is granted to **clubs/leagues as
  data controllers** to export **their own** data.
- **Not real-time, low-traffic.** *"The Play-Cricket API is not available for
  real-time use-cases. We are only able to support low-traffic data transfers
  such as consuming match results after play has finished, or syncing
  competitions overnight."* No explicit rate limit **yet**, but reserved; they
  ask us to **minimise data retrieved and retained "in line with UK Law"** (GDPR
  data-minimisation — we'd be a processor of named amateurs' PII).
- **Revocable.** They suspend on *"irregular or dangerous patterns of
  activity"* to prevent DoS / protect privacy.
- **No integration support.** *"The ECB is not a technology company and is unable
  to provide guidance or technical support."*
- **Commercial use needs an exception.** *"Play-Cricket is not offered to third
  parties for commercial purposes, whether for or not-for profit, apart from by
  exception where it can be proven to be in the interest of the game of cricket
  … unless there is a compelling reason (usually in the form of a
  well-established customer base)."* Cold approaches from start-ups /
  experimental / educational projects are currently declined.

## 6. Strategy — the ECB's own recommended path

The commercial-access page lays out the route explicitly:

> *"Our advice to smaller-scale products/projects would be to consider allowing
> clubs to add in their own API tokens for their specific data while you grow,
> and to reach out to us if you can achieve growth with this approach."*
>
> *"For products with hundreds of club accounts, or thousands of existing
> cricket users, please do reach out via the helpdesk."*

**Phase 1 — Bring-Your-Own-Token (now, no ECB relationship required).**
Each onboarding UK club's admin signs the Play-Cricket agreement, obtains their
`api_token`, and pastes it into BetterStats. We sync only that club's `site_id`.
This is the ECB's recommended model for a product at our stage and maps onto our
existing per-org sync. Within scope this gives full own-club data + head-to-head
opposition intel (the opponent half of our games — see §4).

**Onboarding unit — prefer leagues where possible.** A *league/competition* is
also a Play-Cricket "site" with its own token, and that token covers **every
member club** (fixtures, results, tables, scorecards, filtered by
`division_id`/`cup_id`). Onboarding a league therefore lights up many clubs at
once **and** unlocks full opposition dossiers across the whole competition — in
scope — which per-club tokens can't (they're limited to head-to-head). Where a
league will partner, it's the higher-leverage unit; per-club BYO-token is the
fallback for clubs whose league won't.

**Phase 2 — Partner access (after growth).**
At hundreds of clubs / thousands of users, approach the helpdesk for
partner-level access (one credential set, broader feed, their data-sharing
exchange). Our **established Australian customer base** is a direct fit for the
"well-established customer base" exception; Phase 1's UK club count is the
concrete growth they want to see. They also mention a future **self-service
integration platform** — track it, but it's unscheduled, so don't plan around
it.

Net: the UK can launch with **zero dependency on an ECB relationship** and
graduate into one later.

### Rejected: one shared club key for all English clubs

A tempting shortcut is to hold **one** `api_token` (tied to a single English
club we control) and reuse it for *every* onboarded club — relying on the fact
that the token authenticates *us* while the `site_id`/`match_id` selects whose
data, plus a directory of every club's `site_id` — so one key serves the whole
UK product. **Don't.** It's the unauthorised, fragile version of league/partner
access, and it fails on every axis that matters:

- **Unverified technically.** It rests entirely on the assumption that the
  server serves arbitrary clubs' published data to a foreign token (§4/§8) —
  untested, trivially lockable server-side, and the ECB say they've been
  tightening. The premise may simply not hold.
- **Clear contractual breach.** The key authorises access to **that one club's**
  data (the club's committee member signed for it). Using it to extract every
  other club's data breaches *their* agreement and puts **our host club** in
  breach — we'd be hanging a customer out to dry. It's exactly the third-party
  aggregation the policy declines without an exception.
- **Single point of nationwide failure.** The entire UK product runs on one key.
  One ECB suspension (volume flags, or the host club asking why their key pulls
  thousands of clubs) takes **every** English club dark at once. BYO-token /
  league tokens contain a suspension to one club/league.
- **UK GDPR problem (the serious one).** Play-Cricket data is named amateur
  cricketers, **including children**. The data-controller model is the ECB's
  lawful-basis structure: each club controls its members' data and authorises us
  (a processor) for **theirs**. Harvesting other clubs' members via one club's
  key = processing personal data with **no lawful basis and no controller
  relationship** — unlawful processing, with extra exposure for minors. The
  FAQ's *"minimise the data you retain in line with UK Law"* points straight at
  this.
- **High detectability.** One token hitting thousands of `site_id`s in patterns
  no single club would ever produce is the textbook *"irregular or dangerous
  pattern"* they police.

**The legitimate way to get the same breadth** is already above: **league-site
tokens** (one *authorised* token → every member club + full in-competition
opponent dossiers) now, and **partner access** later (literally "one credential,
the whole feed", pitched on the AU customer base). Use those — not a shared club
key.

## 7. Architectural deltas vs the Australian pipeline

| | Australia (current) | UK (Play-Cricket) |
|---|---|---|
| Auth | Open `grassrootsapiproxy.cricket.com.au` (unauthenticated) | **Per-club `api_token`** |
| Discovery | Global grade sweep, all clubs | **Per-club** by `site_id` / `season` |
| Aggregates | CA aggregate API → `player_season_stats` | **None — compute from scorecards** (promote "Fix Missing Totals" rollup to primary) |
| Scorecards | `/scores/matches/{id}` | `match_detail.json?match_id=` (both teams) |
| IDs | GUIDs | Integers (still fit `grassroots_id` + uuid5) |
| Toss | Not available | **Available** (`toss`, `batted_first`) |
| Extras | Not stored | **Available** (byes/leg-byes/wides/no-balls/penalty) |
| Real-time | n/a | Explicitly disallowed; fetch post-match, cache overnight |

Concrete code shape for a Phase-1 spike (not yet built):
- Add `playcricket_api_token` + `playcricket_site_id` to the organisation.
- New `playcricket_scores_client` mirroring `grassroots_scores_client`, but
  token-authed and keyed on `site_id` / `match_id` / `division_id` (ints).
- A `match_detail` → tables parser (the §3 map) + a `how_out` → `dismissal_type`
  code map.
- An aggregate roll-up so `player_season_stats` is **derived** from
  `batting_innings` / `bowling_spells` (no aggregate feed exists).
- Reuse the `uuid5(org, raw_id)` / `grassroots_id` collision machinery unchanged.

## 8. Open questions / not yet verified

These all need a **live club token** to settle:

- **The published → private boundary.** Does a token actually return other
  clubs' published data when you pass their `site_id`/`match_id` (community
  reports yes), and exactly which fields are gated to your own site (member PII,
  unpublished matches)? This is the single most decision-relevant unknown for
  scope (§4).
- **Server-side `site_id` enforcement** — does the API reject `site_id`s your
  token "doesn't own", or only the contract restricts use?
- Exact `how_out` code vocabulary beyond the PDF sample (`b`, `ct`, `no`) —
  enumerate (`lbw`, `st`, `ro`, `hw`, `rh`, `dnb`, `absent`, …).
- Whether `player_id` is truly global across clubs (it almost certainly is, like
  CA participant ids) — confirms the collision-scheme need.
- `players.json` / `teams.json` / `clubs.json` exact field sets and whether
  `clubs.json` is a full directory or a name/county search (docs are bot-blocked).
- League-points / ladder shape from `league_table.json` for a ladders feature.
- Historical depth available per club via the API (CA reaches to 1975; unknown
  for Play-Cricket).

## Sources

- ECB Play-Cricket help centre: "Do You Have an API to Access Play-Cricket
  Data?", "Play-Cricket API: Access for commercial / non-profit projects",
  "Match Summary / Result Summary / Match Detail / Players / Teams / Clubs API".
- "Match Detail API" PDF (full scorecard field list) — ECB.
- Open-source clients (endpoint corroboration): `ewanharris12/pyplaycricket`,
  `c-m-hunt/play-cricket`, `Crickly/crickly-playcricket`.

## 9. Endpoint and module gap analysis (Dec 2026, v3 docs)

Source: the v3 reference pages on the ECB's GitHub docs site (every endpoint
read). The help-centre per-endpoint articles still return 403 to our fetches.

### 9.1 Endpoint map: what we call in Australia, and the Play-Cricket match

| What we use in AU (client) | Used by | Play-Cricket v3 equivalent | Gap |
|---|---|---|---|
| `orgsproducts/organisation/search` (`playhq_client`), PlayHQ directory GraphQL (`playhq_directory_client`) | Club Directory, teasers, self-serve trial, scout, onboarding search | `clubs.json`, `league_sites.json`, `CCBs.json` | Scoped to orgs the token can see. Fields: id, name, county only. No contacts, address, logo, coordinates. No national search. |
| `fixturesladders/organisations/{org}/seasons`, `/grades`, `/teams` | Sync discovery | `sites/{id}/teams.json` (stable team ids), `competitions.json` (per league per season, ids change yearly), `competition_teams.json` | Equivalent. Season is a year string, not an object. Friendlies have no competition. |
| `scores/grades/{grade}/matches` (`get_grade_matches`) | Sync, fixtures, social rounds, fantasy, IQ opponent and scout, association players, performance round and season | `matches.json` and `result_summary.json` (paged, `site_id` + `season` + `division_id` or `team_id`) | Equivalent for our own matches. Any other club's grade: league token only. **No round field.** |
| `scores/matches/{id}?includeScorecard` | Sync, scorecards, BetterPosts, lineups, cards | `match_detail.json` | Near parity, richer in places (9.2). One call per match. |
| `scores/matches/{id}/balls` | `iq_phases` | none | **No ball by ball.** |
| `fixturesladders/grades/{grade}/ladders` | Ladders page, IQ, performance round, teaser | `league_table.json?division_id=` | Columns are competition-defined (`headings` + `key`), so the renderer must be generic. Access on a club token unverified. |
| `participants/organisations/{org}/batting/bowling/fielding-statistics` | `player_season_stats` (primary source), drift check, IQ scout, teaser, yearbooks | none | **No statistics endpoint.** Compute everything from cards. Seasons without uploaded cards have no figures. |
| `playCommunity` national search (`scout_live_search`) | Scout, player discovery | none (`sites/{id}/players` is per site, scoped, `member_id` + `name` only) | **No national player search.** |
| `scores/teams/{team}/matches` | (no live caller) | `matches.json?team_id=` | Equivalent. |
| Live status (`LIVE`, `IN_PROGRESS`) and in-progress cards | Live card refresh, fantasy live points, `squad_next_game` | `result: "P"`; ECB says the API is not for real-time use | **No live use.** Post-match or end-of-day polling only. |

### 9.2 Scorecard field parity (`match_detail` vs the CA card)

Parity: batting (runs, balls, 4s, 6s, position, bowler, fielder), bowling
(overs in cricket notation, maidens, runs, wides, no balls, wickets), FOW,
team sheets with captain and keeper, start date and time, ground, match format,
result. Ids are integers and stable (`member_id` is permanent across clubs, like
CA's `participantId`).

Play-Cricket is richer: toss and who batted first; full extras breakdown (CA
gives `totalExtras` only); `batsman_in_runs` at each FOW; umpires, referee,
scorers; league points including bonus and penalty; overs per innings,
`no_of_days`, revised (DLS) targets, `forfeited_innings`; confirmed and locked
flags; `match_notes`; club ids as well as team ids.

Play-Cricket is poorer or different:
- No `round`. Derive a round from the match date (week) per competition.
- No `dismissalText`: build it from `how_out` + names (`ct` / `ct&b` / `st`...).
- No per-player fielding rows. Derive catches, stumpings and run outs from
  `bat[].fielder_id`. A run out records one fielder only. Keeper catches come
  from `ct` where the fielder is the side's `wicket_keeper`.
- `ret` does not say retired out or retired not out.
- `sub` means absent. `dnb` and `sub` are not innings.
- No twelfth man or non-playing members (only a `no_of_reserves` count).
- Ground is name + id only (no address or coordinates).
- Empty strings mean not recorded (balls and 4s often blank in lower grades), so
  strike rate must handle missing balls.
- Every number is a string.

### 9.3 Module by module, on a club token

| Module | Verdict | Gap and fix |
|---|---|---|
| Sync and data model | Build | New client + parser; namespaced game ids; season = calendar year; grade per team per competition, friendlies included; result codes W/L/T/D/A/C/Con; `status: Deleted` removes. |
| BetterStats core (careers, records, milestones, filters, StatLab, profiles) | Works with build | Promote the computed rollup to the primary path for `player_season_stats` and the per-grade table. No drift check (nothing to compare). Careers start where the club's uploaded cards start; earlier history via CricketStatz-style import or adjustments. Match type filter maps from `match_type` + `no_of_days`. |
| Scorecards, match page, Fixtures and Lineups | Works | Add toss, extras, umpires. Rounds derived. |
| Ladders | Partial | Generic renderer for configurable columns; probe whether a club token may read its division's table. |
| BetterSelect (selection, squads, availability, nets, kit) | Works | Needs our fixtures and team sheets only. DOB is hand-entered, as in AU. |
| Votes and medals | Works | Our games only. |
| BetterSocials, club BetterPosts | Works | Results, scorecards, milestones, fixtures. Round posts use derived rounds. Live posts not possible from the API. |
| Association Socials (whole-grade posts) | League token only | Needs every match in the grade. |
| BetterIQ | Head-to-head only | Opponent dossiers, scouting cards, trends for teams we haven't played need other clubs' matches: league token. Phase analysis needs ball by ball: none. Toss analysis becomes possible (new). |
| BetterFantasyCricket | Works, post-match | No live points. Round calendar from derived rounds. |
| Player Cards | Works | Figures from our cards. |
| Sponsors, Clubhouse, BetterAdmin, BetterComms | Works | No upstream dependency, except fees reading `match_format` and the UK needing GBP and VAT. |
| Club Directory crawl, teasers, scout feeds, self-serve trial search | Does not work | No open data, no contacts. Onboarding starts with the club's or league's token. |
