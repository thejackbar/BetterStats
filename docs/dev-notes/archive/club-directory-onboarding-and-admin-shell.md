# Archive: club-directory-onboarding-and-admin-shell

Verbatim history moved out of `CLAUDE.md` on 2026-09-30. NOT loaded into context automatically.
Scope: Club Directory crawl and teasers, new club onboarding, setup wizard, admin navigation, draft pages, KlubPro, dashboard messages.
Read the distilled rules first: `docs/dev-notes/guides/club-directory-onboarding-and-admin-shell.md`. Open this file only when you need the full reasoning, measurements or history behind a rule, and search it (grep) rather than reading it whole.
Sections are in their original relative order. The `BEGIN`/`END` comments carry the line range in the untouched copy `CLAUDE.original-2026-09-30.md`.

<!-- BEGIN original CLAUDE.md L3-31 -->
## The teaser pull was handing CA the wrong kind of id (Sep 2026)

The first live `pull_club_teasers all --sample 20 --apply` read 20 of 20 clubs
as `empty`, one call each, every call a `204 No Content` on
`fixturesladders/organisations/{guid}/seasons`.

- **`marketing_clubs.grassroots_guid` IS PLAYHQ'S SEARCH GUID (the `playHQId`
  namespace), NOT THE CA `organisationGuid`.** The seasons and participants APIs
  only answer to the second and return 204 for the first, whatever the paging
  (offset 0, 1 and none were all tried). The CA search returns both ids side by
  side: Traralgon West is `organisationGuid 0dce4bf0-...` and `playHQId
  fdfccdd0-...`, and the directory held the second. This is the namespace split
  `playhq_client.search_organisations` already warns about.
- **`LiveAPI.resolve_org` FINDS THE CLUB BY NAME AND CONFIRMS IT ON THE ID.** One
  extra call per club. A name hit whose `playHQId` (or `organisationGuid`) is not
  the directory's own guid is refused, because two clubs can share a name. A club
  CA's search cannot place is `empty` after that one call and makes no data call.
  `pull_club` only resolves when the API has `resolve_org`, so scripted APIs in
  the suite are unchanged.
- **The snapshot row still keys on the directory guid** (`org_guid`); only the
  calls to CA use the resolved one.
- **Live check** through the shipped `LiveAPI`: Traralgon West 35 calls / 77
  matches, Kaniva 15 / 16, Applecross 78 / 132, a made-up club empty after 1.
  Expect ~15-80 calls a club now, not the ~25 assumed, and re-read `api_calls`
  off a fresh `--sample` before scaling.
- **Verified** (`verify_club_teaser.py`, 92 checks, real Postgres) **with a control
  run**: reverted, the resolved-guid, one-call and unplaceable-club checks fail
  and the run then stops on the missing `resolve_org`.

<!-- END original CLAUDE.md L3-31 -->
<!-- BEGIN original CLAUDE.md L151-189 -->
## BetterCricket's messages on the club admin dashboard (migration 312, v9.99.0, Oct 2026)

Asked for: a super admin sends a one-line message visible only on the Club
Admin Dashboard, to all clubs, chosen clubs or chosen users, with a choice of
how long it lasts (a time period, until cleared, until seen once, and so on),
and it has to work on every device.

- **`admin_broadcasts` + `admin_broadcast_receipts`**, DDL once in
  `services/admin_broadcast_ddl.py` (alembic 312 and the lifespan both run it).
  Router `routers/admin_broadcasts.py`. Screen `SuperBroadcasts.jsx` at
  `/admin/super/broadcasts` (Better HQ > Comms > Dashboard Messages); banner
  `components/admin/AdminBroadcastBanner.jsx`, mounted ABOVE the Welcome
  heading in `AdminDashboard.jsx` and nowhere else.
- **Audience** is `all` | `clubs` (org_ids) | `users` (user_ids), and for the
  first two `audience_roles` narrows it: `all_admins` (club_admin AND
  club_member, the admin-app users), `club_admins`, `primary`. A named-user list
  is never narrowed by role. Archived clubs are never in the reach count, and
  the composer refuses an archived club or a user who is not a club admin.
- **Persistence** is `until_cleared` (no close button) | `dismissible` |
  `view_once_user` | `view_once_club`, and `expires_at` stops ANY of them. A
  super admin can always clear, restore, reset views or delete.
- **VIEW-ONCE RUNS ON A RECEIPT THE BROWSER POSTS AFTER DRAWING**, not on the
  GET. The GET computes what shows from receipts written on an EARLIER view, so
  the view that shows it is the one view. `/seen` only records ids the user can
  see right now, so a browser cannot plant a receipt.
- **STAFF SEE A PREVIEW AND WRITE NOTHING.** A super admin or sales user acting
  as a club gets every live message aimed at it (including a named-user one for
  someone at that club), marked `preview`, and `/seen` and `/dismiss` store
  nothing — a staff glance must not use up a club's view-once message.
- **Verified against a real Postgres** (`verify_admin_broadcasts.py`, 56 checks
  through the shipped route bodies) **with a control run** (view-once and the
  primary filter neutered: 3 fail), and **in Chromium**
  (`verify_admin_broadcasts_browser.mjs`, 80: above the heading at 1440/768/390,
  the most urgent first, the close target at least 36px, a long URL wrapping,
  the seen and dismiss calls, the preview writing nothing, and the composer's
  payload and reach) **with a control run** (banner unmounted: 5 fail).
- **Noticed, not fixed**: the dashboard's module tiles already overflow 7px at
  768px (an ADD-ON/SOON label), with or without a message.

<!-- END original CLAUDE.md L151-189 -->
<!-- BEGIN original CLAUDE.md L538-640 -->
## A teaser snapshot of a club that has not registered (migration 314, Sep 2026)

Asked for as the data half of a marketing campaign: show a prospect their own
club's dashboard (email image, landing page, the Meta click-through) before
they have a trial. Pull and re-pull only; the preview page, the email image
renderer and the match/lineup layer are NOT built yet.

- **IT IS NOT THE SYNC.** The onboarding sync pulls every scorecard a club ever
  played (thousands of calls). A teaser needs one season, and CA already serves
  it pre-computed: seasons (1), batting/bowling/fielding for ONE season, teams
  (1) and one ladder per senior grade. ~15-30 calls a club. Nothing writes
  `organisations` / `players` / `games`: an unclaimed club must not reach the
  public site, the sync scheduler or the duplicate checks. The snapshot is one
  JSON row per Club Directory club (`club_teaser_snapshots`,
  `services/club_teaser.py`); a claim runs the normal sync and leaves it as
  history.
- **JUNIORS ARE DECIDED PER GRADE.** The season aggregate has no grade on a row,
  so a club with junior grades has stats fetched grade by grade for the SENIOR
  grades only and merged (`merge_rows`); a junior-only club is `junior_only` and
  gets no snapshot. A marketing page must not name children, and CA redacts
  many of their names (`********`, also dropped).
- **THE NEWEST SEASON OFTEN HAS NO STATS YET** (September). Seasons are probed
  newest-first, at most `MAX_SEASON_PROBES`, and the first with batting rows is
  used; `season_pending` marks that a newer one is on the way, which puts the
  club on the weekly cadence so the new season is noticed within a week.
- **OUR ROW IN A LADDER IS FOUND BY `owningOrganisation.id`, not by team name.**
  Reuses `iq._ladder_rows`.
- **`version` MOVES ONLY WHEN THE CONTENT DOES** (`data_hash`). The email image
  is rendered by Chromium and stored on the HDD (`/mnt/media`, outside the
  backup, like the videos), so a weekly re-pull that found nothing must not
  invalidate it. `image_version` is reserved for that renderer.
- **THE TOKEN IS MADE ONCE AND NEVER ROTATED BY A REFRESH.** A link already sent
  in an email has to keep working.
- **WHEN TO LOOK AGAIN IS DECIDED WHEN THE PULL IS WRITTEN** (`next_pull_at`,
  indexed): in play 7 days, off season 45, empty 14, junior-only 90, errors
  1/3/7/14/30 then flat, plus a stable per-club jitter (up to +20%) so a
  directory seeded in one week does not come due in one week for ever. A failed
  pull keeps the last good snapshot and only backs off.
- **WHO IS TARGETED**: `marketing_clubs` kind club, not excluded, not
  `not_interested`, no `existing_org_id`, a real CA guid (not `manual:`), and no
  `trial_modules` (a club already in a sales trial has done a trial;
  `--include-trialists` overrides). Never-pulled first, then clubs with an
  emailable contact, then longest overdue.
- **THE PULL RUNS BY DAY, NEVER OVERNIGHT (asked for directly).** Steady
  traffic in working hours is less conspicuous than a burst at 3am, so the job
  is an `OrTrigger` in Perth time, every 10 minutes 06:00-09:00 and 21:00-21:59
  and every 5 minutes 09:01-20:59 (`hour="6-8,21" minute="*/10"` plus
  `hour="9-20" minute="*/5"`; 09:00 sits on the 5-minute grid so nothing fires
  twice). The id stays `nightly_club_teasers`,
  the setting `club_teaser_nightly_limit` keeps its name and now means clubs
  PER RUN). Small runs, so the directory fills gradually.
- **WHO GETS A SNAPSHOT FOLLOWS THE DIRECTORY'S OWN TYPE FILTERS.**
  `club_teaser.type_filtered_ids` reads `club_directory._filter_conditions`, so
  "Juniors" means one thing on both screens. Default `DEFAULT_TYPE_MODES`
  excludes junior, carnival, school, rep and cricket_au; the setting
  `club_teaser_type_modes` overrides it (`{}` = no filtering), the script takes
  `--type key=include|exclude` and `--no-type-filter`. Ids are resolved in
  Python and bound as a uuid array. **A NULL test result counts as "does not
  match"**: the Directory's own cricket_au exclude drops a club with no generic
  email (NULL LIKE is NULL, and NOT NULL is NULL), which here would have removed
  every club with a blank field, so each condition is coalesced.
- **SEGMENTS KNOW WHICH CLUBS HAVE A SNAPSHOT.** Internal Segments has a
  `teaser_snapshot` multi-select (ready / empty / junior_only / error / none),
  a contact-level rule on `comms_contacts.marketing_club_id` like `club_is`
  (no MarketingClub join, so a contact with no club reads as `none`). Directory
  scope only, fails closed in a club build like every other directory field.
- **`--sample N` IS THE FIRST LIVE CHECK**: N clubs one at a time with a line
  each for status and CA calls; dry run unless `--apply`. Read `api_calls` off
  it before scaling. `run_batch` returns a per-club `detail` list for this.
- **OUTBOUND TRAFFIC IS OFF UNTIL SOMEBODY SETS IT.** The job (was: nightly at
  03:30 Perth) reads `club_teaser_nightly_limit` (General Settings key, unset = 0 =
  off) and honours the same Stop switch as every other unattended crawl
  (`marketing_crawl_control`), asked between clubs. The initial fill of the
  directory is `python -m app.scripts.pull_club_teasers all --limit N --apply`
  (dry run by default). At ~25 calls a club, 3,500 clubs is ~90k calls.
- **`--apply` ENDS WITH A WORK REPORT SO A SMALL RUN CAN BE EXTRAPOLATED.**
  `services/club_teaser_report.py` (stdlib only) turns the per-club rows
  (`run_batch` now records `secs` per club) into wall clock, clubs a minute,
  calls a second, a per-outcome table (ok / empty / junior_only / error, with
  calls and seconds per club) and a projection for every club still due. The
  projection is per-club LATENCY times clubs divided by the scheduled job's
  concurrency of 2, not the sample's own throughput (`--sample` runs one at a
  time), and it tabulates batch sizes 3/5/10/20 (plus the configured one) with
  the run length against the tightest 5 minute gap: a longer run loses the slot
  behind it. Under 20 clubs it says the sample is too small to trust. A dry run
  makes no calls, so it prints only the due count.
- **NOT BUILT**: the `/preview/{token}` page (one click handler that opens the
  claim prompt for everything), the PNG renderer and its HDD folder, the
  `{{teaser_url}}` / `{{teaser_image_url}}` merge variables, the match, lineup
  and scorecard layer (needs a Thursday/Friday refresh once the season starts),
  and a General Settings input for `club_teaser_nightly_limit`.
- **Verified against a real Postgres** (`backend/verification/verify_club_teaser.py`,
  67 checks with a scripted stand-in for CA, so no live call: the DDL three
  times, the builder, both junior paths, redaction, season probing, ladders,
  persistence, version-only-on-change, token stability, failure backoff,
  target selection, the batch runner incl. one club failing and the Stop
  switch) **with control runs**: service absent is REPORTED; with the change
  detection and the junior filter neutered, 6 fail. **NOT run against live
  Cricket Australia**: the real payload shapes for `startDate` on seasons and
  `statistics` on stat rows are taken from what `sync.py` reads. Dry-run 20
  directory clubs first and read `api_calls` off the rows before scaling up.
- **NUMBERED 312 after merging `origin/main`**, which had reached 311.

<!-- END original CLAUDE.md L538-640 -->
<!-- BEGIN original CLAUDE.md L2583-2700 -->
## The Club Directory's committee only ever grew (migration 295, v9.70.0, Sep 2026)

Asked for directly: a Rediscover that re-reads what PlayHQ publishes for every
club (and for one named club), prunes the officers it no longer lists, ticks
every officer with an email, leaves departed officers in BetterComms, and
updates the role of a contact already there.

- **DISCOVERY WAS ADDITIVE AND NOTHING SAID SO.** `_store_contact` upserts on
  lower(email) and has never removed a row, so a club that elected a new
  committee read as last season's officers PLUS this season's, with nothing on
  screen separating them. `crawl_batch` could not have fixed it either — its
  discovery phase only runs `if total == 0 or rediscover`, and the UI's Run
  crawl batch button has never sent `rediscover`, so on a populated directory
  that button does association enrichment ONLY.
- **A REDISCOVER IS THE SAME DISCOVERY PASS WITH TWO FLAGS, not a second
  reader.** `discover_clubs(prune=True, retick=True)`. Two copies of "read a
  club's committee" is how the nightly pass and the operator's button start
  disagreeing about what a committee is.
- **THE ROLE IS RESOLVED WITHIN THE PAYLOAD BEFORE ANYTHING IS WRITTEN, which
  is what makes replacing it safe.** The old rule was improve-only
  (`if role_rank < existing.role_rank`) for a real reason: one person
  legitimately appears twice in one payload (Secretary AND Junior Coordinator on
  one address) and the club should read as the senior. That is now decided in
  `_upsert_club` over the whole payload, so a Rediscover can then REPLACE the
  stored role outright — a Secretary who is now Treasurer reads as Treasurer.
  The ordinary crawl stays improve-only.
- **DELETING AN UNSUBSCRIBED OFFICER IS THE ONE THING THIS MUST NOT DO, and it
  is the whole reason `former_at` exists.** Delete the row and the next crawl
  re-adds them from PlayHQ as a fresh contact — subscribed, and ticked under the
  new rule — and we email somebody who opted out. So `_prune_committee` DELETES
  only where nothing a person decided would go with the row, and KEEPS the rest
  unticked with `former_at` stamped: an unsubscribe, a bounce, a
  `do_not_contact`, a note, or a `crm_people` link (migration 255's bridge is
  ON DELETE SET NULL, so a delete would not destroy the CRM person but would
  silently cut the link).
- **THREE ROWS ARE NEVER CANDIDATES AT ALL**: a contact a super admin added by
  hand (`source='manual'` — PlayHQ never listed it, so its absence says
  nothing), the org-level club mailbox, which comes from `discover_org_contact`
  rather than the committee list and is the only row carrying
  `_CLUB_CONTACT_RANK`, and anything at `_HAND_ADDED_RANK`. The suite asserts
  both ranks are unreachable from `_role_for_position`, so neither
  identification can go stale.
- **`sales_workspace.add_directory_contact` WROTE `source='api'`, so the first
  cut of the prune DELETED A PERSON A REP HAD TYPED IN.** Found by asking
  whether the CRM needed a push, not by the suite — the drawer writes through
  `_store_contact`, which hardcoded the source, so a Workspace-added contact was
  indistinguishable from a crawled officer and only survived if it happened to
  carry a note, an opt-out or a logged call. It stores `'manual'` now, and rank
  99 covers every row written before the fix: `_role_for_position` returns only
  1/2/3/4/5/10/50/60, so 99 cannot have come from a crawl. **The control run is
  what showed the size of it** — with both halves reverted, both Workspace
  contacts are gone.
- **`contacts` ABSENT AND `contacts: []` ARE DIFFERENT ANSWERS.** Present-but-
  empty is a club that publishes no committee and everything prunable goes;
  absent or null is a payload that said nothing, and prunes nobody — an upstream
  shape change must not be able to empty the whole directory in one pass.
- **A LISTED OFFICER WITH AN EMAIL IS TICKED, and the insert default changed
  from `rank <= 4` to "has an email"** — a Junior Coordinator with an address is
  as emailable as a Treasurer. Never a contact who unsubscribed, bounced or
  asked not to be contacted: ticking those shows a super admin a recipient who
  can never be sent to. **An ordinary crawl still never re-ticks somebody a
  super admin unticked** (`retick=False`), or the nightly pass would fight the
  operator; only the explicit Rediscover and the explicit "Tick officers with an
  email" button apply the rule to existing rows.
- **THE EXPORT UPDATES RATHER THAN SKIPS.** `export_to_comms` used to stamp
  `exported_at` on an address already in BetterComms and move on, so an officer
  who changed role kept the role they held when they were first exported.
  `comms_contacts.role` is refreshed now; a blank name and a missing club link
  are filled; a name set by hand on the comms side is never overwritten and a
  suppressed address is never resurrected.
- **`comms_contacts.role` IS A STORED COPY ON PURPOSE, against this file's own
  derive-don't-store instinct.** A departed officer is pruned from the Directory
  and KEPT in BetterComms — that is what was asked for — so a join back to
  `marketing_club_contacts` would blank exactly the people the feature exists to
  preserve. It is the last role we knew them by, which is the honest reading.
  It is also what makes Role a filter facet on Lists and Segments.
- **ONE CONTACT SERIALISER.** `list_clubs` had its own copy of `_contact_out`'s
  dict, so `former` would have reached the club card and not the list. It calls
  the shared one now, and the suite asserts there is exactly one copy.
- **`emptyFilters` IS THE ONE FACET SHAPE.** `CommsLists.jsx` kept its own
  `noFilters` literal, which silently drops any facet added to the kit — Role
  was added to the kit.
- **Verified against a real Postgres**
  (`backend/verification/verify_committee_rediscover.py`, 91 checks through the
  shipped service and route bodies with the PlayHQ client stubbed: migration 295
  applied three times to a populated pre-293 table seeded in RAW SQL — the ORM
  model already carries the columns, so a row inserted through it could not be a
  pre-293 row — the ordinary crawl still additive and still not re-ticking, the
  role replaced on a rediscover and improve-only otherwise, one person listed
  twice, all five retained cases marked and unticked, the manual row and the org
  mailbox untouched, a returning officer clearing `former_at` without being
  re-ticked, both upstream-shape guards, one named club matched on its GUID
  rather than a name two clubs share and found by routingCode after a rename, an
  unreachable PlayHQ reading as a fetch failure rather than an empty committee, a
  stopped crawler stopping the run, the ticking rule and its four exclusions, and
  the export updating a role while never resurrecting a suppressed address)
  **with two control runs**: with the whole feature absent the suite REPORTS it
  and bails rather than dying on the ImportError; with the prune, the retick and
  the role refresh neutered, 24 of the 91 fail — the departed officer still
  listed and the comms role stuck on the old one, which is the reported symptom.
- **THE POLITENESS DOC WAS STALE AND IS CORRECTED IN PLACE.**
  `docs/marketing-club-directory.md` said "a jittered 2 to 4s delay"; the shipped
  defaults are `marketing_crawl_min_delay=15.0` / `_max_delay=40.0`, applied
  BEFORE each request behind a module-level `asyncio.Semaphore(1)` that every
  directory call queues on. ~6,900 AU clubs at 100 per page is ~70 requests, so a
  full Rediscover is roughly half an hour to an hour, not the "hours" the first
  cut of the UI copy claimed. A single-club Rediscover uses the short
  interactive delay (0.2-0.7s) `discover_org_contact` already uses for the
  self-serve registration lookup.
- **NUMBERED 293, NOT 291.** `origin/main` had reached 292 while this was in
  flight. Check `origin/main` at the moment you merge, not only when you first
  number one — this file has now recorded that trap four times.
- **NOTICED, NOT BUILT**: there is no `role` SEGMENT field (Role is a Lists and
  Segments facet, not a saved-rule condition — that needs its own entry in
  `comms_segments`' registry); nothing prunes a `former_at` contact later, which
  is deliberate, since the whole reason those rows survived is that somebody
  decided something about them; and the nightly discovery pass still runs
  additive, so the reconcile only happens when an operator asks for it.
<!-- END original CLAUDE.md L2583-2700 -->
<!-- BEGIN original CLAUDE.md L8465-8535 -->
## Super Admin New Club = the self-serve registration (migration 225, v9.13.0, Aug 2026)

Reported: a club a super admin creates from All Clubs → NEW CLUB got none of
what a self-serve trial registration sets up. `create_club` built a bare
`Organisation` row plus a Core subscription and stopped — no trial, no admin
account, no sync, nothing in the CRM. It now runs the same steps
`self_serve_trial.submit` does, sequenced the same way.

- **It goes through `_onboard_club_core`** (organisations.py) rather than
  hand-building an `Organisation`, which is what gets the first full sync +
  `auto_yearbooks=True` + the Marketing Directory link for free. The form's own
  fields (slug, short name, contact email, colours) are applied AFTER, since
  `upsert_organisation` never sets them. Same atomicity caveat as self-serve:
  the User is created **flush-only first** (so a username race surfaces before
  anything exists), then `_onboard_club_core`'s internal commit commits it too,
  then membership + trials in a try whose failure path says "don't retry".
- **A Primary Club Admin is mandatory, and staff never choose their password.**
  The account is created with `password_hash=NULL` + an `invite_token`, and
  `user_invite.send_invite_email` sends the `/login?invite=` link — the existing
  Club Users → Invite admin machinery, unchanged. **The self-serve 4-digit email
  PIN has no equivalent here and shouldn't be bolted on**: that flow is
  synchronous and the person entering the code must hold the inbox, which the
  super admin filling this form does not. The invite link proves the same thing
  (only whoever holds that inbox can activate the account) asynchronously.
- **`services/admin_identity.py` is now the ONE set of primary-admin field
  rules** (username/email/display-name/mobile), shared by self-serve and this
  flow; `self_serve_trial._validate_admin_fields` is a thin wrapper over it.
  Only difference: `require_mobile` — mandatory when the club's own admin is
  filling it in, optional when staff are.
- **Every module trials, Core included** (`BILLABLE_MODULES` via
  `start_trial_billing`, so `admin` correctly expands to fees/comms/merch/crm),
  on `platform_settings.get_default_trial_days`. `is_active=True` too — an
  inactive club would show its own admin a dead public site for the whole trial.
- **`organisations.onboarding_method`** (migration 225, mirrored in the lifespan)
  — `'self_serve_trial' | 'super_admin_trial' | 'direct_subscriber' | 'none'`,
  the same vocabulary the CRM deal carries. NULL for every club onboarded before
  it existed. **This exists because two inferences broke the moment New Club
  started creating a real primary admin:**
  - `trial_engagement.trial_depth_score` scored the registration milestone from
    "does this club have a primary admin" as a proxy for staff-vs-club. Sound
    only while New Club left a club with no admin at all. It reads the column
    now, falling back to the proxy for pre-225 clubs.
  - `onboarding_wizard.get_state`'s auto-open fired on (a) not-yet-synced or (b)
    reopen-after-sync-with-stored-progress. A super-admin-created club's admin
    typically accepts their invite days later, after sync finished and with no
    progress — neither fired. New branch (c): `first_opened_at IS NULL` and not
    dismissed and `onboarding_method` set, which by construction can never catch
    a long-established club.
- **CRM**: `crm.sync_super_admin_trial_deal` stamps `onboarding_method =
  'super_admin_trial'` and fires on the **`trial_started`** rule, not
  `self_serve_signup` — that IS what happened, and a club that didn't sign
  itself up must not trip the self-serve rule. No `lead_source`: staff typing a
  club in have no first-touch attribution, and guessing one puts a fabricated
  channel on the card. Both it and its self-serve sibling share
  `_sync_trial_registration_deal` / `_sync_trial_registration`.
- **Twenty**: reuses `push_self_serve_registration` with `source=
  'super_admin_trial'` and **both stage overrides set to None** — "Self-Serve
  Trial" would be a false claim, and Twenty's enum has no super-admin member to
  name instead, so the Lead opens at its computed lifecycle. The distinction
  lives in our own deal's `onboarding_method`.
- **Confirmed while here**: self-serve DOES already create a deal marked
  Self-Serve Trial (Trial stage, $399 Stats base, lead source derived from ad
  attribution, registering admin as point of contact) — verified, not assumed.
- **Verified against a real Postgres**: 52 checks on the new flow (every module
  trialling, the invite-not-password account, primary-admin flag, sync run,
  audit row, the queued background work and its arguments, the deal card, the
  staff-discounted score with self-serve and pre-225 controls, wizard auto-open
  plus a long-established-club control, and six validation guards) and 16 on
  the untouched self-serve flow. Migration applied twice to a populated
  pre-225 table.

<!-- END original CLAUDE.md L8465-8535 -->
<!-- BEGIN original CLAUDE.md L10041-10100 -->
## Password-protected "Draft" pages + trial-ended unpause requests (v9.0.0, Aug 2026)

A third public-page state alongside `is_active`'s Active/Inactive: the page exists
and is reachable but gated behind a 4-digit PIN, either the club's own voluntary
choice or a Super-Admin sales-conversion lock on a lapsed trial.

- **Migration 205**: `organisations.password_protected` (bool), `.password_protect_reason`
  (`'draft'` | `'trial_ended'`, meaningful only when protected), `.access_pin_hash`
  (bcrypt — the raw PIN is never stored), `.password_protected_at`/`.password_protected_by`
  (audit). New table `club_unpause_requests` (org, email, message, status
  pending/actioned/dismissed, actioned_at/by) — the queue behind the "email me for
  access" form. Both mirrored idempotently in `main.py`'s lifespan per the usual
  pattern. `password_protected` is deliberately independent of `is_active` — the
  gate always checks `password_protected` FIRST, so it wins regardless of `is_active`.
- **`app/services/club_lock.py`** — the shared PIN/cookie primitive, modeled
  directly on `public_availability.py`'s `bs_avail` pattern: `hash_pin`/`verify_pin`
  (bcrypt), `issue_lock_cookie`/`is_unlocked` (signed JWT cookie `bs_lock`, HttpOnly,
  30 days), `is_locked_for_request(org, request)`, and `lock_detail(org)` (the
  structured 423 payload — same `detail={"code": ..., "message": ...}` convention
  `require_module`'s 402 upsell already uses).
- **`routers/clubs.py`**: `GET /{slug}` raises **423** (not 403) with the lock
  payload when password-protected and unlocked-by-cookie fails, checked ahead of
  the existing `_public_blocked` 403. New `POST /{slug}/unlock` (PIN verify,
  rate-limited + lockout via `rate_limit.assert_not_locked`, same shape as
  BetterSelect's self-service PIN) and `POST /{slug}/request-unpause` (only valid
  when `password_protect_reason == 'trial_ended'`; creates the queue row, emails
  **`cricket@bettersports.com.au`** specifically — a deliberate choice, not the
  general support address — with `reply_to` set to the requester's own email so
  Super Admin can just hit reply). Same lock check added to `ladders.py` and
  `website.py`'s public endpoints for defense-in-depth parity with how they
  already duplicate the `is_active` check independently of `clubs.py`.
- **Club-admin self-serve** (`routers/club_admin.py`'s `/settings` PATCH,
  `MANAGE_SETTINGS` cap): a club can enable Draft mode itself only while
  `subscription_status` is `trial` or `active` — turning it off is always allowed.
  Always sets `password_protect_reason='draft'`; `'trial_ended'` is Super-Admin-only
  via `ClubUpdate`/`patch_club` (no subscription-status gate there — "whenever they
  want").
- **Super Admin**: `SuperClubs.jsx`'s edit drawer gets a "Public access" panel
  (independent of the existing Active/Inactive pill) — enable + reason picker
  (Draft / Trial ended) + PIN field, behind a `window.confirm` before turning on.
  New `/admin/super/unpause-requests` (`SuperUnpauseRequests.jsx`, mirrors
  `SuperOnboarding.jsx`'s list/filter/status pattern) added to `lib/superNav.js`'s
  Clubs & Data section with a pending-count badge (same wiring as
  `moduleRequests`/`commsRequests`).
- **Frontend gate**: `useClub.js` gained a `locked` state (detected via `err.status
  === 423`, the payload already surfaces as `error.detail` per api.js's existing
  object-shaped-detail handling) plus `unlock`/`requestAccess`. New
  `ClubPinGate.jsx` (styled like `ClubInactive.jsx`'s hero treatment) renders the
  PIN entry, and — only for `reason: 'trial_ended'` — the "This trial has ended…"
  copy and email-request form. Wired into all 12 public page files that already do
  the `if (inactive) return <ClubInactive/>` pattern (Dashboard, Players, Records,
  Ladders, Leaderboard, StatLab, GamesPage, FixturesPage, LineupsPage, TeamDetail,
  Teams, PlayerComparison), checked before `inactive`/`notFound`.
- **Known scope boundary**: only `GET /clubs/{slug}` (+ `ladders`/`website`'s own
  public endpoints) are PIN-gated server-side. The dozens of other org-scoped data
  endpoints (players, records, games, etc.) aren't independently re-checked — the
  frontend never learns the org id without unlocking first, so this is a soft
  privacy/sales gate, not a hardened access-control boundary (matching the same
  posture the existing self-serve-availability magic link already accepts).

<!-- END original CLAUDE.md L10041-10100 -->
<!-- BEGIN original CLAUDE.md L10101-10167 -->
## Admin navigation — module surfaces, and where the Core tools live (v8.82.0, Jul 2026)

The admin app is organised as **module surfaces**: each Better product is a card
on the admin dashboard that opens its own focused sidebar (`ModuleLayout`, a thin
per-module wrapper: `BetterSelectLayout`, `BetterFeesLayout`, `IQLayout`, …). The
shared `components/admin/AdminLayout` is now just the **app chrome** — Dashboard,
Setup Wizard, the module cards/tiles, and the Account group (Activity Log, Plan &
Billing, Settings, Users) — plus the **Better HQ** section for super admins
(grouped via `lib/superNav.js`, see the Better HQ note if present).

- **BetterStats (Core) is its own surface** now (it used to be a loose pile in the
  shared sidebar). `BetterStatsLayout` (green, `moduleBrand('stats')`), home at
  `/admin/betterstats` (`BetterStatsHome`). GROUPS: **Club Data** (Matches,
  Players, Import Players, Seasons), **Data Import** (Data Sync, Import Stats,
  Upload Scorecard, Manual Entries, Milestones, Partnership Records), **Clean Your
  Data** (Merge Players, Merge Grades) and **Records & content** (Awards, Award
  Types, Yearbooks, Saved Reports, Sponsors). Group `key`s (`data`/`ingest`/`tidy`/
  `records`) are stable and drive the `:group` URLs, so the display labels can be
  renamed without moving a route.
- **BetterClubManager** (provisional name) is an **upcoming** back-office surface,
  NOT a live Core tile. It shows as a **"Coming soon" card under BetterAdmin**
  (`BetterAdminHome`) — greyed/non-clickable for everyone except **super admins**,
  who get a live "Preview" link. Its surface (`BetterClubManagerLayout` indigo,
  home `/admin/betterclub` `BetterClubManagerHome`) and every one of its tool
  routes (`/admin/committee`, `/admin/volunteers`, `/admin/families`,
  `/admin/qualifications`, `/admin/member-portal`, `/admin/events`, `/admin/assets`,
  `/admin/club-diary`) were gated `requireRole="super_admin"` in `App.jsx`, so
  ordinary club admins had **no access** to these tools until BetterClubManager
  launched. **Superseded in v9.6.1** — those screens are now open to the club's
  own admins (see the access note below); the gate had outlived the reason for
  it and was hiding most of BetterClubhouse from the clubs paying for it. It is therefore NOT in `CORE_TILES` /
  `dashboardTiles()` (off the dashboard, sidebar and module switcher).
- **The one Core surface tile** (BetterStats) lives in `CORE_TILES` in
  `lib/modules.js` — deliberately OUTSIDE `MODULE_INFO` (which feeds
  entitlement/billing). `dashboardTiles()` returns `[BetterStats, …paid modules…]`;
  `alwaysOpen` keeps it entitled for every admin.
- **Two-level home, one config.** Each layout exports a `GROUPS` array (key,
  label, icon, `desc`, and `items` each with `to`/`label`/`icon`/`cap`/`desc`).
  It drives all three views so nothing drifts: the surface home
  (`/admin/betterstats`) shows one card per group; a group card opens
  `/admin/betterstats/:group` (one card per tool, with descriptions); and the
  sidebar flattens `GROUPS` into headed sections. `components/admin/ModuleHub`
  renders the home + group pages from `GROUPS`; the `Home` page components pass
  `groupKey` from the `:group` route param. BetterClubManager's Member Portal is
  inserted into its People group only when the flag is on (`withPortal`).
- **`components/admin/HubCard`** is the one house-style menu card (matches
  BetterAdmin's sub-cards): name (+ badges) and arrow on top, description below,
  accent-tinted; `state: 'open'` is a link, `'soon'` is a greyed non-clickable
  teaser. Used by `ModuleHub` (BetterStats overview + group pages), the
  BetterSelect Overview tool grid, and the BetterClubManager "Coming soon" card.
  A `title` starting with "Better" gets the coloured-suffix wordmark. **Use HubCard
  for any new menu card** so the look stays consistent.
- **URLs are unchanged** — the tool pages kept their existing routes
  (`/admin/players`, `/admin/committee`, …); only the layout wrapper each page
  renders changed (`AdminLayout` → the module layout). So bookmarks/links still
  work and no route moved.
- `ModuleLayout`'s `nav` now supports `{ heading }` separators (grouped sidebar);
  a heading with no visible items under it after cap-filtering is dropped.
- **Adding a Core tool**: put the page under the right module layout wrapper and
  add it to the correct group's `items` in that layout's `GROUPS` (that's all —
  the sidebar nav, the group page and the overview count all derive from it).
  Don't add Core tools back into `AdminLayout`'s `NAV_SECTIONS` — that's
  chrome-only now.
- **Yearbooks** (`/admin/yearbook`, `AdminYearbook`) is still a standalone
  full-page editor with no surrounding sidebar (it always was); the BetterStats
  nav links to it but the page itself doesn't wrap in `BetterStatsLayout`.

<!-- END original CLAUDE.md L10101-10167 -->
<!-- BEGIN original CLAUDE.md L12574-12665 -->
## Club Setup Wizard (v8.70.0, Jul 2026)

The Phase-15 checklist modal (`OnboardingWizardModal.jsx`, deleted) grew into a
full-page, whole-platform **Setup Wizard** at `/admin/setup(/:stepKey)`
(`frontend/src/pages/admin/setup/` — `SetupWizard.jsx` + `SetupInlineSteps.jsx`
+ `SetupModuleSteps.jsx` + `setupUi.jsx`). 28 steps in 7 groups (data in →
data tools → BetterSelect → BetterSocials → BetterAdmin → BetterIQ →
BetterFantasy), same table/flag/router as before:

- **Entry points (v8.70.1)**: a permanent **"Setup Wizard" sidebar item** (top
  unheaded section, beside Dashboard, every role) plus the header SETUP GUIDE
  shortcut (any role whose `/state` fetch succeeds — a super admin needs an
  acting-as club). The `onboarding_wizard_enabled` platform-flag gate was
  REMOVED from the router (the flag + `require_onboarding_wizard_enabled` in
  `auth.py` still exist but gate nothing — the General Settings toggle is
  inert for the wizard now). Sidebar sections (and Better HQ links, after
  Platform Overview) are kept in ALPHABETICAL order by label — keep it that
  way when adding links.
- **Auto-open is conservative** (because the gate is gone): fresh-login
  navigation to `/admin/setup` fires only for (a) a brand-new club — no
  successful full sync — that hasn't dismissed it, or (b) the one-shot
  Decision-11 reopen-after-sync, only if stored progress exists (`engaged`),
  so long-established clubs are never yanked into setup. Super admins are
  never auto-navigated.
- **Backend** `routers/onboarding_wizard.py`, club-admin auth. `GET /flow` is the wizard:
  step registry (`GROUPS`) filtered to the club's entitlements, per-step
  auto-detection (`_detect_steps` — cheap org-scoped EXISTS: logo set, sponsor
  rows, merge_logs, fee_schedules, fantasy season/pool, a `ready` dossier…),
  and it **persists newly-detected completion into `completed_steps`** so the
  cheap `GET /state` summary (AdminLayout polls it every mount) reads stored
  state only. `POST /steps/{key}` takes `{done?, skipped?}` (mutually
  exclusive; detection beats a skip). `skipped_steps` column = migration 157
  (+ lifespan mirror). Steps the DB can't see (socials palette → localStorage,
  the review-only fantasy steps) are manual-mark only.
- **Sync gating**: the "Tidy your data" group locks until a successful full
  pull. `_sync_ready` now accepts `org_full` **or** `org_hard_refresh` — the
  old checklist only looked for `org_full`, so a club whose first complete
  pull was a Full Rebuild never unlocked those steps (fixed here).
- **Hybrid steps**: simple actions run inline through their EXISTING endpoints
  (hard-refresh + sync-log polling, branding, sponsor create, fixture
  sync, squad seed/auto-assign, availability self-serve, website enable, comms
  sender settings, Square/Xero connect [live status + the OAuth connect-url,
  stamping the return flag before redirecting], fantasy season/pool); complex
  tools are link-out steps. Link-outs stamp `sessionStorage.bs_setup_return`
  and `SetupReturnBar.jsx` (a **floating bottom pill**, gradient-ringed,
  mounted in `ProtectedRoute` beside `TrialBanner` so it covers module
  layouts and OAuth round-trips too) offers "back to setup". Vital steps
  (full_rebuild, merge_players, merge_grades) get a concrete-consequences
  confirm before skipping. **The branding step edits `theme_config`
  (accent/accent2, merged over the stored config), NOT the legacy
  `primary_color`/`accent_color` columns** — theme_config is what actually
  themes the site (v8.70.2 fix); logo upload goes through `ImageEditorModal`
  (crop + background removal) before saving.
- **IQ pre-warm** (`services/iq_prewarm.py`; `GET/POST /iq/opposition/prewarm*`):
  builds every known opponent's dossier for chosen grades **one at a time** in
  a detached task (in-process progress dict, ≤40 opponents, 5-min per-build
  timeout), reusing `iq_opponent.get_or_start_dossier` — a fresh dossier is a
  cache hit, so re-runs are cheap. Grade options come from the latest season
  year with per-grade distinct-opponent counts; busiest 3 pre-ticked.
- Old `explore_*` step keys may linger in stored `completed_steps` —
  harmless, ignored by the registry.

### Periodic setup reminder (v8.70.3)

A permanently-dismissed `SetupReturnBar` pill (see above) shouldn't mean a
half-finished club setup is forgotten forever. `SetupProgressReminder.jsx` —
a small bottom-RIGHT toast (distinct corner from the pill, which is
bottom-centre) — fires on **every 5th landing on the bare `/admin` dashboard**
while any step is still neither done nor skipped, **regardless of the
wizard's own `dismissed_at`** (dismissing the pill/wizard only stops the
should_auto_open navigation, not this nudge). Counted client-side
(`localStorage['bs_setup_reminder_visits_<user.id>']`, since `AdminLayout`
remounts on every navigation and this is a UX nicety, not real progress
state) inside the same effect that already fetches `GET .../state` on every
mount — no extra request. Auto-hides after ~12s or on its own ✕; dismissing
it only clears this one instance, it reappears on the next 5th-visit tick.
`GET .../state` now also returns `addressed` (done+skipped) alongside `done`/
`total`, so the toast can say how many steps are left.

### Secondary accent, luminance-guarded (v8.70.2)

`theme.js::safeAccent2(accent2, accent, mode)`: many clubs' second colour is
black or white, which vanishes against the matching theme background.
`buildThemeCss` now emits per-theme `--pb-accent-2-safe`, a per-theme
`--pb-gradient`, and a per-theme `--pb-chart-wickets` (all guarded: near-black
falls back to the PRIMARY accent on dark, near-white on light; the raw
`--pb-accent-2` stays available). Consumers of the pairing: Navbar active-tab
underline, `StatCard`'s accent variant (small gradient bar), the wizard
progress bar + return pill, plus the pre-existing `.pb-gradient` utilities /
presskit. **Paint club colour pairs with `var(--pb-gradient)` or
`--pb-accent-2-safe`, never raw `--pb-accent-2`, unless you know the surface.**

<!-- END original CLAUDE.md L12574-12665 -->
<!-- BEGIN original CLAUDE.md L13719-13843 -->
## KlubPro → BetterStats Migration Tooling (v8.4, Jun 2026)

Super-admin-only onboarding wizard (integrated into the admin app, **not** a
standalone tool) that reviews data staged in the **external KlubPro Postgres**
(`klubpro_migration` schema) and imports **player profiles** (matched to existing
BetterStats players by name — KlubPro has no CA ids) + **sponsors**. Full guide:
`docs/klubpro-migration.md`.

- **Two DBs.** BetterStats uses the normal `get_db`. KlubPro gets a **lazy**
  second engine in `app/services/klubpro_db.py` (`get_klubpro_db`, built from
  `KLUBPRO_DATABASE_URL`) — only instantiated when an operator hits a migration
  endpoint, so the app boots/runs normally with it unset (the page shows "not
  configured"). KlubPro is **never ORM-mapped** — schema-qualified raw SQL only,
  so it never enters Alembic.
- **Gating.** Router `routers/klubpro_migration.py` (prefix `/club-admin/klubpro`)
  is `require_super_admin` (cross-club platform tooling, not a per-club cap). UI
  at `/admin/super/migration` (`pages/admin/klubpro/`), `requireRole="super_admin"`,
  linked from `AdminLayout` `SUPER_LINKS`.
- **Migration 072** (+ mirrored idempotent lifespan creates): adds
  `org_sponsors.contact_name/.email/.klubpro_sponsor_id` (the handoff's sponsor
  insert targets these three — the repo's `org_sponsors` lacked them) + partial
  unique `(organisation_id, klubpro_sponsor_id)`; and two **BetterStats-side**
  bookkeeping tables `klubpro_migration_batches` / `klubpro_migration_backups`
  (so backups/audit survive even if KlubPro is decommissioned and rollback is a
  pure BetterStats op).
- **Safety invariants** (`services/klubpro_migration.py`): fills gaps but **never
  clobbers with empties**; `is_opening_batsman=False` = "no info" (only `True`
  applied); **skills compare as a set**; only the **ten profile fields** are ever
  written (no stats/games/ids/org). Sponsor import is dedup-safe on the unique
  index. Flow is **dry-run → confirm → per-row backup → write**, every batch
  **rollback-able** from the History tab.
- **`sponsor_import_selections` is intentionally NOT the source of truth** — its
  columns weren't in the handoff, so selection is client-side and de-dup is
  enforced on the BetterStats side instead of guessing that schema. The other
  KlubPro tables (`player_match_mappings` etc.) have documented columns and are
  used directly.
- **Editable club mapping** (from the dashboard): the "Mapped to" column is a
  dropdown of all orgs (`GET /club-admin/klubpro/organisations`); `PATCH
  /club-admin/klubpro/club-mapping {klubpro_club_id, betterstats_organisation_id,
  force}` does an **UPDATE-or-INSERT** on `club_mappings` (never DELETE → row id
  + `player_match_mappings` FK preserved), keyed by `klubpro_club_id`, and bumps
  the onboarding target to `mapped` (keeps `validated`). Returns
  `{status:'conflict'}` (HTTP 200, not an error — the api client doesn't surface
  status) when the org is already mapped to another KlubPro club; the UI confirms
  then retries with `force`. `fetch_dashboard` LEFT JOINs `club_mappings` so each
  summary row carries its mapping. Mapping is repeatable/update-safe and needs no
  manual SQL for future clubs. Candidate matching is **not** auto-run on map.
- **Field-level approval** (v8.4): approving a match approves the *relationship*,
  not a blanket field overwrite. Each match shows the 9 migratable fields
  (`MIGRATABLE_FIELDS` = gender/email/phone/player_role/batting_hand/bowling_type/
  is_opening_batsman/skill_positions/profile_image) side-by-side with a checkbox;
  only ticked fields migrate. `recommended_fields` pre-ticks every field KlubPro has
  a value for, **including `profile_image` whenever KlubPro has an image** (untick to
  keep a newer BS photo; applying overwrites the BS photo, old one saved in the
  backup for rollback). The collapsed card keeps the rich side-by-side summary (both
  images + details); "Fields" toggles the checkbox panel. Selections persist to
  `player_match_mappings.migrate_fields jsonb` (+ `reviewed_at/by`, `imported_at/by`)
  — columns added at runtime by `ensure_match_columns` since KlubPro is external
  (not in Alembic). `plan_player` is the single source the dry-run AND import share
  (apply = selected ∧ non-empty ∧ differs; photo overwrites only when ticked).
  **Bulk Approve** (`POST .../players/bulk-approve`) approves all eligible rows
  honouring each one's field selections (per-item commit + item-level errors so one
  bad row can't poison the batch). first/last/nickname are NOT migratable (BS has a
  single `name`). The dry-run reflects **saved** approvals — approve → dry-run →
  import.
- **Approve ≠ import** (UX gotcha, fixed v8.4): Approve/Bulk-approve only write the
  *decision* (+`migrate_fields`) to `player_match_mappings`; **`Import` is the only
  step that writes BetterStats `players`**. Cards show `APPROVED · NOT IMPORTED`
  (blue) vs `IMPORTED ✓` (green, from `imported_at`); the header carries
  approved/imported/pending counts; `Import` is enabled on the approved-but-not-yet-
  imported count (no longer requires a prior dry-run) with an amber "click Import to
  apply" nudge. Was reported as "approved but data not pulled across" — the import
  had simply never been run.
- **Reject/skip persistence** (fixed v8.4): `upsert_match_mapping` **UPDATEs the
  existing mapping in place** for reject/skip (never nulls `klubpro_player_id` — the
  column may be NOT NULL) and normalises `match_status` to past-tense
  (`approved`/`rejected`/`skipped`); sending the imperative `reject`/`skip` + a NULL
  match id was erroring on the external table's constraints. Approve still
  DELETE+INSERTs (match id always present).
- **Re-matching a rejected KP player** (fixed v8.4): the KP table has a unique on
  the KP id, so a rejected match still holding `klubpro_player_id` blocked
  approving that KP player to a *different* BetterStats player (symptom: reject
  Jnr, then approving Snr errors). Fix: the approve path first **frees the KP id
  from any other BetterStats player** in the club (`UPDATE … SET
  klubpro_player_id=NULL, approved=false, match_status='rejected' WHERE
  klubpro_player_id=:kpid AND betterstats_player_id<>:bpid`), so the rejected row
  keeps its status but releases the id. Requires the id to be nullable —
  `ensure_match_columns` now also `ALTER COLUMN klubpro_player_id DROP NOT NULL`
  (separate txn so it can't roll back the added columns).
- **Name matching** (fixed v8.4): the candidate picker is whitespace/​suffix/​order
  tolerant — `normName` collapses double spaces (an empty middle-name slot renders
  as "First  Last") and strips Jnr/Snr/Jr/Sr; matching is token-AND over the
  normalised KlubPro name, so "Eadon-Clarke Jnr, Chas" finds "Chas Eadon-Clarke".
  (A genuinely *different* middle name still needs the operator to edit the
  search.)
- **In-tool auto-suggest** (v8.4): the external candidate generation only ran for
  4 clubs (Applecross/High Wycombe/Murdoch/Portland), so a newly-mapped club's
  `player_match_mappings` is empty → every player showed NO MATCH even though the
  staged candidates exist. `KlubproPlayers.load()` now name-matches client-side for
  any player with **no** pre-generated row: exact normalised-name (`nameKey` =
  sorted tokens) → auto-suggest it (SUGGESTED, bulk-approvable); **two+ same-name
  candidates** (e.g. "Grace Abbott" ×2) → flag `ambiguous` → "REVIEW · N MATCHES"
  (never auto-picked). Only fills gaps (rows that already had a generated/decided
  match are untouched), so the 4 done clubs are unchanged. Header shows
  suggested/to-review/no-match counts; filters added for each.
- **Value normalisation** (fixed v8.4 — was importing display labels verbatim):
  KlubPro stages `betterstats_*` as **human labels** ("Right handed", "Right-arm
  fast-medium", "Male") but BetterStats stores **codes** (`batting_hand` 'RIGHT';
  bowling split into `bowling_action` 'RIGHT_ARM' + `bowling_type` 'FAST_MEDIUM';
  gender 'male'). `_norm_batting_hand`/`_norm_bowling`/`_norm_gender`/`_norm_role`
  (mirroring `frontend/src/lib/playerAttributes.js`) convert on import in
  `_incoming_map`; the `bowling_type` checkbox sets **both** bowling columns. Role
  happens to be stored as its label so it always worked. Unrecognised value →
  None → treated as empty (never written). The frontend card now displays codes
  as labels + compares normalised so 'RIGHT' vs "Right handed" isn't a false diff.
  **Photo**: a normal upload sets `photo_url=/api/images/players/{id}/photo?v=…`
  and BetterSelect's avatar renders from `photo_url` — the import now sets it too
  (it had set only `photo_data`/`photo_mime`, so the public profile showed the
  photo but the admin avatar didn't). `_player_before`/rollback now also carry
  `bowling_action` + `photo_url`. **A club imported before this fix (e.g. Murdoch)
  must be re-Imported** — the normalised value differs from the stored bad label,
  so a re-run repairs every row.
- **Deploy**: set `KLUBPRO_DATABASE_URL` (never commit the pw) AND ensure
  `betterstats-backend` shares a Docker network with `klubpro-postgres`.

<!-- END original CLAUDE.md L13719-13843 -->
<!-- BEGIN original CLAUDE.md L16912-16979 -->
## A club admin's mobile is already written down at their club (v9.67.0, Sep 2026)

Asked for: for every club admin we hold no mobile number for, look at their club
in the directory, find that person's record, and store their mobile against the
user account.

- **NEITHER FLOW THAT CREATES A CLUB ADMIN INSISTS ON A MOBILE, WHICH IS WHY THE
  GAP EXISTS.** `admin_identity.validate_admin_fields` takes `require_mobile`
  precisely so a super admin creating a club on somebody's behalf can leave it
  blank, and an admin invited to an existing club (`create_club_user`) is never
  asked for one at all. The number is frequently already on file about the same
  person a table away.
- **THREE PLACES A CLUB HOLDS A PHONE NUMBER, and all three are read** —
  `fee_members.mobile`, the linked `players.phone` the Directory itself falls
  back to (a read-through player with no member row included), and the Clubs
  Directory contact for their club through `marketing_clubs.existing_org_id`.
  That third one is the case a Clubhouse-only reading would have missed: a
  brand-new club's first admin is usually its secretary, and that is the list
  their mobile is on before anybody has built the club's own Directory.
- **AN EMAIL MATCH IS AN IDENTITY; A NAME MATCH IS NOT.** So every email match
  beats every name match whatever source it came from, and where a NAME match
  turns up two different numbers it REFUSES rather than picking — a shared
  surname and first name at one club is the shape of a father and son, the same
  reason `_name_variant_pairs` is never bulk-mergeable. Two different numbers
  under one EMAIL is one person with two recorded numbers, so there the source
  order decides (the club's own member record, then the player behind it, then
  the Clubs Directory contact).
- **THE NUMBER HAS TO BE A MOBILE, AND `admin_identity.mobile_valid` IS THE ONE
  RULE.** `players.phone` and `fee_members.mobile` are free text and routinely
  hold a clubroom landline — `(08) 9364 1234` matches a person perfectly well
  and is not a mobile. It is REPORTED with the number rather than stored, so an
  operator can see it is a landline instead of wondering why the match did
  nothing. Writing a landline into a field the platform will one day text is
  worse than leaving it blank.
- **SCOPED TO THEIR OWN CLUB, and the join is org-scoped as well as keyed.** A
  `fee_members` row can point at another club's player (the cross-club leak this
  file already documents for exactly this join), so without
  `p.organisation_id = fm.organisation_id` this would serve a stranger's mobile
  as if it were the admin's. Caught by the control run, not by reading it.
- **NOTHING IS EVER OVERWRITTEN.** Only an admin whose `mobile_number` is blank
  is considered at all, so a run is idempotent and a second writes nothing. No
  network call either — everything read is already ours — so it is quick enough
  to run platform-wide.
- **`admin_contact_list.admin_rows` IS THE ONE DEFINITION OF "A CLUB ADMIN"**,
  reused rather than re-queried: the primary is that same role carrying
  `is_primary_admin`, a super_admin or sales membership is Better staff, and an
  archived club is left out. Two copies is how this and the contact-list sync
  start disagreeing about who counts.
- **`python -m app.scripts.backfill_admin_mobiles [<org|all>] [--apply]
  [--email-only]`**, dry run by default per the house rule. `--email-only` is
  the strictest pass for an operator who does not want name matching at all.
- **Verified against a real Postgres**
  (`backend/verification/verify_admin_mobile_backfill.py`, 53 checks through the
  shipped service: the reported case, a name match where the addresses differ,
  "Nolan, Sarah" reading as "Sarah Nolan", an email match beating a name match,
  the member's number over the linked player's, a read-through player, the Clubs
  Directory contact, the landline refused, two of one name refused while one
  number spelled two ways is not a conflict, an archived member record ignored,
  another club's records never reached, the foreign-player leak, a super admin
  and a club member not counted, an archived club left out, the dry run writing
  nothing and reporting exactly what applying does, and a second run writing
  nothing) **with a control run**: with the org scoping, the mobile check and
  the ambiguity refusal neutered, 7 fail — the leak among them.
- **NOTICED, NOT FIXED**: nothing fills this in at account-creation time. The
  lookup is a plain service call and the obvious follow-up is running it for the
  one club when an admin is created, but that was not what was asked and a live
  hook needs its own look at what happens when the club's records arrive later.

<!-- END original CLAUDE.md L16912-16979 -->

<!-- ADDED AFTER THE SPLIT: verbatim from CLAUDE.md on origin/main (commits 1713803 and db9bb25, v9.100.1). Outside the BEGIN/END markers, so not part of the byte-identical check. -->
## The seasons feed ignores paging, and a full page is not "more" (v9.100.1, Sep 2026)

The second live `pull_club_teasers all --sample 20 --apply` never finished: one
club's `fixturesladders/organisations/{guid}/seasons` was requested at offset
1, 101, 201 ... past 39,000, every call `200 OK`, until the operator killed it.

- **THE ENDPOINT IGNORES BOTH `offset` AND `limit`.** It answers with the club's
  whole history every time; `offset=1`, `101` and `5001` return the same 119
  ids. `get_seasons` ended only on a short page (`len(batch) < limit`), so any
  club with 100 or more seasons looped for ever. The normal sync, `auto_sync`
  and `iq_scout` call the same function, so they were exposed too.
- **A PAGE THAT ADDS NO NEW ID IS THE END**, and the loop is capped at
  `_MAX_SEASON_PAGES` (20) as a backstop. Live check: 119 seasons in 2 calls; a
  stub that really pages (250 seasons) still returns all 250.
- **Same trap as the `links.next` note above**: never trust "the page was full"
  as proof there is another. Dedupe on id.

<!-- END ADDED AFTER THE SPLIT -->

<!-- ADDED AFTER THE SPLIT (2): verbatim from CLAUDE.md on origin/main (commits 92cc83a and aaf227c, v9.100.2). Outside the BEGIN/END markers, so not part of the byte-identical check. -->
## The teaser crawl is paced, not scheduled (v9.100.2, Sep 2026)

Asked for as a steady, throttled load in place of a small batch every 5 or 10
minutes: "an ongoing load, which varies a bit from time to time, rather than a
burst, then a rest, then another burst". The target was the whole directory
pulled inside one Perth day, 05:00 to 22:00.

- **THE ARITHMETIC CAME FIRST.** 17 hours is 61,200 seconds, so the rate that
  finishes N clubs is `clubs x calls a club / 61,200`. At 3,500 clubs that is
  2.0 calls a second at 35 calls a club, 2.9 at 50 and 4.6 at 80. The recommended
  cap was 3 a second. The calls a club costs is still unmeasured across the
  directory (the live checks read 15, 35 and 78), so read `api_calls` off a
  fresh `--sample 20 --apply` before choosing the number.
- **`services/call_pacer.CallPacer` IS THE WHOLE IDEA.** Callers ask for a slot
  and slots are handed out one gap apart. The gap is `1 / rate` scaled by a
  random factor in 1 +/- 0.25, so the RATE IS AN AVERAGE and single gaps are as
  short as 0.75 / rate. It is a pure module (clock, sleep and random source are
  arguments), which is how the arithmetic is checked without waiting.
- **IDLE TIME IS NEVER BANKED.** A slot is never earlier than now, so a pacer
  that sat quiet for an hour does not release an hour of calls at once. That is
  the difference from a token bucket, and it is the property that stops this
  turning back into a burst. The suite mutates it away and reads the result:
  5 checks fail, including 80 calls going out in 0.02s.
- **ONE PACER PER CRAWL, SHARED BY EVERY CLUB IN FLIGHT.** Each club still gets
  its own `LiveAPI` (and its own `calls` counter, which is what
  `club_teaser_snapshots.api_calls` and the work report read), but they are all
  handed the same pacer. Two clubs at a time therefore share one rate. A pacer
  per club would have doubled it.
- **A WORKER, NOT A JOB.** `club_teaser.run_forever` is started at boot from
  `main.py`'s lifespan, held in `_BACKGROUND_TASKS` (a bare `create_task` result
  can be collected the first time it awaits) and cancelled at shutdown. The
  `nightly_club_teasers` cron job and its `OrTrigger` are gone from the
  scheduler. `paced_cycle` is one pass: read the settings, and if the crawl is on
  and inside its hours pull the next 10 due clubs, two at a time. While there is
  work it never sleeps; otherwise it waits (off 60s, outside the hours until they
  open but never more than 300s so a widened window is noticed, nothing due 300s).
  A cycle that raises is logged and followed by a 60s pause, never a hot loop.
- **THE STOP SWITCH AND THE HOURS ARE ASKED BETWEEN CLUBS.** A club in flight
  finishes (about half a minute of calls), so both are honoured to within that.
  Batches are small on purpose: a settings change lands within a couple of
  minutes.
- **A WHOLE CYCLE OF ERRORS BACKS OFF A QUARTER OF AN HOUR** (3 or more clubs and
  not one success). A continuous crawl reaches a broken upstream far faster than
  a cron job did. Each errored club is also already backed off a day by
  `next_pull_at`, so the same clubs are not picked again.
- **OFF UNTIL SOMEBODY SETS IT, AS BEFORE.** `club_teaser_calls_per_second`
  unset means off. Bounds are 0.05 to 10; a stored value outside them reads as
  OFF rather than being clamped up into traffic nobody chose. The hours are
  `club_teaser_window_start` and `_end` (Perth, start inclusive, end exclusive,
  default 5 and 22; a backwards or out-of-range pair reads as the default, and a
  write that would make one is refused). There is no General Settings INPUT yet:
  set them with `PATCH /club-admin/super/general-settings`. **The retired
  `club_teaser_nightly_limit` is left in place and read by nothing, so a club
  that had set it now has the crawl OFF until the rate is set.**
- **PACED PER CALL, NOT PER HTTP REQUEST.** The pacer sits in `LiveAPI._run`, so
  it counts the same calls the "15 to 80 a club" figures count. A stats call can
  page (100 rows a page) and `playhq_client._get_with_retry` retries connection
  failures, so requests on the wire can run a little above the paced rate.
  Pacing inside the two shared clients would count those too; the sync uses both,
  so it was left alone. NOTICED, NOT BUILT.
- **AN UPSTREAM OUTAGE CAN READ AS `empty`, NOT `error`, and the breaker does not
  catch it.** `get_teams` and friends swallow a failure into `[]`, so a pull
  during an outage can be recorded as an empty club and re-looked-at in 14 days.
  Pre-existing, and worth a look before turning the rate up: at 3 a second a bad
  hour reaches a lot of clubs. NOTICED, NOT FIXED.
- **ONE API PROCESS IS ASSUMED**, like every in-process job here. A second
  process would run a second crawl at the same rate.
- **THE WORK REPORT PROJECTS IN CALLS NOW.** The table of batch sizes against
  the 5 minute gap described a schedule that no longer exists. `--apply` ends
  with the calls still to make, the rate that finishes them inside one window and,
  when a rate is known, how long that takes in days of the window. The script
  takes `--rate` to pace a by-hand run with the same pacer.
- **Verified** (`backend/verification/verify_club_teaser_pacing.py`, 86 checks
  against a real Postgres through the shipped pacer, hours logic, cycle, loop,
  settings and General Settings route bodies, with a scripted stand-in for the two
  Cricket Australia client modules so the real `LiveAPI` is what is exercised):
  average rate within 1% over 20,000 draws, no gap outside the jitter bounds, no
  banking, fifty callers in one instant getting fifty slots, the hours at both
  edges and across zones, every refused setting, the cycle in each of its states,
  the hours closing and Stop pressed mid-batch, a trouble cycle, the loop's
  sleeps and its survival of a raising cycle, and a real 10-club crawl at 60 a
  second measured at 58.5 with the worst half second holding 31 calls against 37
  allowed. **Controls**: against the previous commit it REPORTS the feature
  missing; with the pacer skipped 5 fail, with idle time banked 5 fail, with the
  hours ignored between clubs 2 fail. `verify_club_teaser.py` is 91 (one check
  replaced, the schedule checks now describe the worker).
- **A CONTROL THAT CRASHES IS NOT A CONTROL.** The first cut of the measured
  section read `went[-1]` on the list a skipped pacer leaves empty, so the
  mutation died with a traceback and reported nothing. It reports now.
- **NOT RUN AGAINST LIVE CRICKET AUSTRALIA.** The next step is
  `python -m app.scripts.pull_club_teasers all --sample 20 --apply --rate 2` to
  read the real calls a club and the measured rate, then set
  `club_teaser_calls_per_second`.

<!-- END ADDED AFTER THE SPLIT (2) -->

<!-- AMENDED AFTER THE SPLIT: main changed three bullets inside the teaser snapshot section (original L538-640, archived above). The text above is the ORIGINAL wording. Current wording of the three amended bullets, verbatim from origin/main: -->

- **THE PULL RUNS BY DAY, NEVER OVERNIGHT (asked for directly).** **SUPERSEDED in v9.100.2: the cron job described here is now a paced worker (section above). The hours are 05:00 to 22:00 by default and the setting is `club_teaser_calls_per_second`. Never overnight still holds.** Steady
- **OUTBOUND TRAFFIC IS OFF UNTIL SOMEBODY SETS IT.** **SUPERSEDED in v9.100.2: it is off until `club_teaser_calls_per_second` is set; `club_teaser_nightly_limit` is retired.** The job (was: nightly at
- **`--apply` ENDS WITH A WORK REPORT SO A SMALL RUN CAN BE EXTRAPOLATED.** **CORRECTED in v9.100.2: the projection is in calls and the rate that finishes inside one window; the batch-size table against a 5 minute gap is gone.**

<!-- END AMENDED AFTER THE SPLIT -->

## The club teaser page and the snapshot fixes (v9.100.3, Sep 2026)

Built straight after the first live pull of 20 clubs (19 ok, 1 junior only), read back with `inspect_club_teasers`. The audit script called all 19 READY, which was too generous, so the data was fixed before any page was built on it.

- **WHAT THE 20 CLUBS SHOWED.** "Drawn" was played minus won minus lost (Flemington read 10 drawn, mostly washouts). Two clubs had one match in a season that had just started (Flagstaff Hill, Willowdale's 2026/27) and still read READY. The headline mixed every team (Flemington's 61 played included a women's social T20). No club had a logo. Some records were poor (11-40, 4-12), which is not a hook for an ad to that club.
- **FIXES.** Schema 2: no `draws`; `MIN_SEASON_MATCHES` (6) with one fallback to the next older season that has stats; `grade_short` on ladder rows; `club.ca_org_id`. The review script now names a thin season as a gap.
- **WHAT A PAGE LEADS WITH IS DERIVED ON READ.** `club_teaser.presentation`: an individual first (a batter's runs / 15 against a bowler's wickets), the season record only at a 45% win rate or better over at least 6 matches, ladders only where the club is in the top half. A club at the foot of its ladder is never shown the foot of its ladder as the hook.
- **THE PAGE.** `/preview/:token` is public, dark, mobile first, noindex. Every tile is a button and all of them open one claim sheet; rows 4 and 5 of a list are dimmed, as an honest preview of what claiming unlocks. Claim goes to `/trial?teaser=<token>` and the wizard opens on the club through the existing `initialClub` seed. The teaser carries CA's own organisation id because the directory guid is a different namespace and the wizard's search returns CA ids.
- **EVENTS.** `view` once per load, `tile` with the section, `claim_open`, `claim_go`, all written to `usage_events` with the club id, so a view or a tap can be traced to the club and (later) fed to its engagement score. Not yet wired into the score.
- **SNAPSHOTS AGE OUT BY SCHEMA.** An `ok` snapshot whose `schema` is below `SCHEMA_VERSION` is due regardless of `next_pull_at`, so a shape change re-pulls the whole set without touching the cadence rules. `teaser_progress.due` copies `due_clubs`; the suite asserts the two counts agree.
- **Verified.** `verify_club_teaser_page.py` 48 against a real Postgres (control against the previous code reports the feature missing), the browser suite 50 (control fails 23; every section is wrapped so a control run reports rather than crashes), and the three earlier teaser suites unchanged (91, 86, 49). Screenshots read from the real page at 390 and 1200.
- **GOTCHAS FOUND ON THE WAY.** Tailwind cannot put an opacity on `pb-accent` (a CSS var), so the page uses the fixed brand `accent`. `innerText` returns the CSS-uppercase label. An effect with an `alive` flag and a run-once ref is cancelled by StrictMode's mount, unmount, mount, so the hand-off has neither. A fixed bottom bar appears mid-page in a full-page screenshot and is not a layout fault.
- **NOT BUILT.** The image renderer (slice 3: Chromium, stored under `/mnt/media`, `image_version`), `{{teaser_url}}` and `{{teaser_image_url}}` merge variables and an email template, per-club Meta creative (geo-targeted ads for a chosen set of clubs), and feeding page views into the engagement score.

## Teaser pictures and the email merge variables (v9.128.0, Oct 2026)

Slice 3 of the teaser campaign. A snapshot is JSON; an email and an ad need a picture.

**Design.** The picture is not drawn in Python. The frontend has a card page, `/preview/<token>/card/<format>` (`TeaserCard.jsx`), a fixed-size element marked `data-card` that sets `data-card-ready="1"` once the figures, the fonts and the logo (if any) have settled. The backend renderer (`club_teaser_images.ChromiumRenderer`) opens it in headless Chromium and screenshots that element. Chosen over a Pillow drawing because the design stays in one place with the page it links to, and over a separate renderer service because that would mean editing the central compose file on the box, which is outside this repo. The cost is one Chromium in the backend image (distro package, `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD`, `TEASER_CHROMIUM_PATH`).

**Formats.** `card` 1200x630 (email image, link preview, names the player), `feed` 1080x1350 and `story` 1080x1920 (ads, never a player's name). The ad variants leave the name off because a named individual in paid creative is the club's call. The renderer takes the screenshot only if the card is ready and its content fits its frame; the first real render clipped the bottom of the feed card for a long club name, which is why the fit gate exists and why the feed sizes were tightened.

**Files and versions.** `TEASER_IMAGE_DIR/<token>/<format>.png`, written through a temp name and renamed. `image_version` is set after all three are written, to the version drawn, so a snapshot that changes during a draw stays due (checked with a stand-in renderer that bumps `version` mid-draw). Until a re-draw the old files keep being served: a slightly old card beats a broken image in an email already sent. `--missing` exists because `--force` always starts from the same clubs and so never progresses across runs; it finds clubs marked drawn whose file is gone (restore onto a fresh box, volume not mounted).

**Email.** `{{teaser_url}}` and `{{teaser_image_url}}` are resolved with the trial figures in `_trial_vars` (preview, test send) and in the batch read in the send, so a preview cannot show a different email from the one that goes out. `teaser_image_url` also checks the file exists, because `image_version` alone cannot tell a drawn club from one whose volume was lost. The existing UTM tagging of links adds `utm_id` to `teaser_url`, so the club's engagement score picks up the visit. Known limit: a template that uses the image for a club with no picture renders `src=""`; the "Snapshot and picture ready" audience choice is the guard. Open tracking from the image fetch is not recorded: mail proxies prefetch, so it would be noise.

**Not done.** Feeding teaser views and taps into the engagement score, marking a preview visit as a prospect session.

**Verification.** `verify_club_teaser_images.py` (63, control run reports the missing module and does not crash), `verify_teaser_card_browser.mjs` (39; control with ads printing names and no name shrinking fails 6 checks), the panel suite (49; control against the old panel fails the 7 new behaviours). A full local render (Postgres, the public teaser router, Vite, the shipped `render_club_teasers --apply`) produced all three formats for two clubs; the screenshots were read by eye. Two existing suites needed their harness to follow the shipped path: `verify_club_trial_segments.py` now creates the teaser table and builds the batch the way the send does.

## The Meta ad pack (v9.128.1, Oct 2026)

Slice 4 of the teaser campaign. Meta cannot carry a per-viewer token, so an ad cannot be personalised the way an email is. What can be done per club is geo targeting: a pin at the club's location with a radius, and creative for that club. The pack is that creative plus the data to set the targeting up, exported as a zip.

**Chosen over calling the Meta API.** Creating campaigns and ad sets through the connected Meta tools would spend money and publish to the public from a button, so it was left out on purpose. The pack is read-only and calls nothing outside BetterCricket; a person uploads it. If automated creation is ever wanted it should be its own change behind a feature flag and an explicit approval step.

**What is in it.** `manifest.csv` (one row per club: location, radius, geo_ready, lead figure, headline, primary text, description, call to action, two landing links, picture paths, utm code), `feed/` and `story/` pictures from the same files the renderer wrote, and a README that walks through Ads Manager. The ad pictures were already name-free (slice 3); the words are too. First draft of the copy said "Your top run-scorer made 565 runs" and "Is this your club?"; both address the viewer and assume they belong to the club, so the copy is now "The club's top run-scorer made 565 runs in Summer 2025/26. Claim the club to see every player and record." and the headline is "<Club> season, ready to claim", or "Club season, ready to claim" when the name makes it too long.

**Selection.** Directory filters (the same ones the CSV takes) then eligibility. Pictures must be on disk, not just marked drawn, for the reason in slice 3 (a lost volume). The page row shows matching, eligible and without-location counts so the operator knows what a pack will hold before downloading, and a Skip box so a second pack takes the next 50.

**Not done.** Creating the campaign in Meta, a custom-audience export (hashed emails), feeding ad visits into the engagement score beyond the shared `utm_id`, and a recorded history of packs generated.

**Verification.** `verify_club_teaser_adpack.py` (43; control with the copy naming the player and customers allowed in fails 6, old code reports the missing module), the panel browser suite (62; control with the row unmounted fails 12). A full local run drew real pictures with Chromium for two clubs, then downloaded the pack over HTTP through the shipped route: right headers, six files, manifest rows with location, radius 20 and the campaign name cleaned to `spring-push`.

## Token to club linkage (v9.128.2, Oct 2026)

The requirement: the ad flow lets a visitor name and confirm their club on /trial, and the email flow knows each contact's club through its UTM code; in both, the club has to lead to its teaser token.

**What already existed.** The token sits on `club_teaser_snapshots`, keyed to one `marketing_clubs` row, which holds the UTM code and PlayHQ's guid. Email resolves contact to club (`marketing_club_id`) to token. What did not exist was a way to go from the identifiers a visitor or a link carries (a UTM code, the id /trial's picker returns) to the token, with rules for when an identifier is unusable.

**What was built, and what was dropped.** A single service of lookups over the one club row, and a read-only report. A first pass also changed BetterComms (resolving a contact's club by the UTM code it carries, an audience rule to match) and put the teaser image into the /trial club-confirmed step; the user said they wanted only the linkage, so all of that was reverted before commit and is not in this change.

**The traps.** `marketing_clubs.utm_code` is indexed but not unique, and `club_teaser_snapshots.snapshot.club.ca_org_id` is not constrained either, so both can be shared; the lookups return None on a tie. The /trial search id is Cricket Australia's `organisationGuid`; `marketing_clubs.grassroots_guid` is PlayHQ's different namespace (see `club_teaser.resolve_org`), so a visitor's club is matched on either, CA first. A snapshot written before schema 2 has no `ca_org_id` and is only reachable by the guid until it is re-pulled.

**Open question for the real data.** How many of the pulled clubs have a missing or shared UTM code is only known from `report_club_teaser_links` against production. Clubs it cannot reach by UTM can still be reached by CA id or by the token link itself.

**Verification.** `verify_club_teaser_link.py` (26; the control with ties resolved by guessing fails the shared-UTM, shared-CA-id and report-agreement checks).

## Renderer build fix (v9.128.2.1, Oct 2026)

The first server build after the pictures release failed at `pip install`: `playwright==1.64.0` needs `greenlet>=3.1.1`, the app pins `greenlet==3.0.3` (SQLAlchemy async). It was missed because Playwright had been installed into an existing working venv, where pip had quietly upgraded greenlet. Fixed by pinning `playwright==1.47.0`, the newest that accepts greenlet 3.0.3, rather than moving greenlet under the whole database layer. Rebuilding in a clean venv from `requirements.txt` then showed the second problem: 1.47 asks Chrome for `--headless=old`, which the current Chrome builds have removed ("Old Headless mode has been removed from the Chrome binary"), so the renderer could not start at all. `ChromiumRenderer` now adds `--headless=new`. Verified in a clean Python 3.11 venv with the exact pins (greenlet 3.0.3, playwright 1.47.0): the images suite (63), the ad pack suite (43), the linkage suite (26) and a full real render of two clubs in all three formats.

## Draw pictures stopped at about 40 clubs (v9.128.6.3, Oct 2026)

First real run on the box: `find ... -name "*.png"` showed 116 files, and the next batch failed its first club with "Timeout 30000ms exceeded waiting for [data-card][data-card-ready]". 116 files is about 39 clubs at three formats, and the public teaser read route allows 120 an hour per IP. Each card page loads the snapshot once, so three loads per club from the one address ran the renderer into its own limit; the page then showed "not found" (a 429 reads the same) and never became ready. Fix: the renderer identifies itself with a key derived from the app secret and the route skips only the rate limit for it. The suite fires 365 reads from one address (120 allowed for the public, all 360 allowed with the key, wrong keys refused) and a real Chromium run proves the key reaches the site's own call and a second host sees none (control with the exemption off and the key sent everywhere fails both). Also from the same log: a clearer timeout message, and a give-up timer on the club logo (a control with the old card page fails the hanging-logo test; a second test proves the timer does not hide a logo that loaded in time). The clubs that were part drawn have no `image_version` and are due again, so the next run redoes them. A flaky check in the linkage suite (random ids sometimes kept the real one inside the first six) was made deterministic and run eight times.


## Public navbar overflowed at laptop widths (v9.129.3.2, Oct 2026)

At about 1370px the desktop link row (Home to Website) sat inside `overflow-x-auto pb-scroll`, so it grew a visible scrollbar and Website was clipped. The row needs about 535px, the logo block 230px, and the right side (220px search, theme toggle, two buttons, Powered by) about 550px, against a 1232 to 1322px container. The breakpoint for the link row moved from `md` to `xl`, the scrollbar is hidden (safety net only), search collapses to a 36px magnifier under 1360px (width 220px on focus or while it holds text), the Powered by label shows only from 1500px, and Player Dashboard became the accent-filled button. Checked in Chromium at 1024, 1180, 1280, 1366, 1440 and 1920 with the API stubbed: no link-row or page overflow at any of them; `verify_player_page_nav_browser.mjs` 27 of 27.


## Club teaser crawl panel: last retrieved time, next due, worker heartbeat (v9.129.25, Oct 2026)

The panel could not answer "is it running?". A crawl with nothing due reads "Caught up" and "Last hour: 0 clubs, 0 calls", which looks the same as a dead worker. After a Stop and Start it gave no sign the loop had picked up again. `teaser_progress` already returned `last_pulled_at`, but the panel never drew it, and that field is `MAX(pulled_at)`, which a failed pull also stamps.

What changed. `teaser_progress` adds `last_retrieved_at` (`MAX(pulled_at) FILTER (WHERE last_error IS NULL)`, so a failed pull never moves it) and `next_due_at` (`MIN(next_pull_at)` of clubs not yet due). `club_teaser.WORKER_STATE` holds `last_cycle_at` and `last_status`, stamped by `run_forever` after every pass; the status route returns it as `worker`. It is plain process memory, so it is empty after a restart until the first pass (seconds), and it assumes the one API process rule. The panel shows "Last club retrieved: <Perth date and time> (<ago>)", the next due time only while nothing is due, and "Crawler last looked for work <ago> (<what it found>)", or says it has not reported since the restart.

Why a stop and start does not fetch today's results. A club's `next_pull_at` is set at write time (7 days in play, 45 off season, and so on). A Caught up crawl has nothing due, so it does nothing until the next club's `next_pull_at` passes; Start only lets the loop run. Pulling results sooner means a shorter in-play cadence or a re-pull of chosen clubs, neither of which was changed here.

Verification. `verify_club_teaser_panel.py` 54 (a control against the previous service and router code fails the four new checks and nothing else; a failed pull made the newest row moves `last_pulled_at` and not `last_retrieved_at`), `verify_club_teaser_pacing.py` 87 (control fails the heartbeat check only), `verify_teaser_panel_browser.mjs` 70 (control with the old panel fails the six new checks). Screenshot at 1400px and 390px, no horizontal overflow.


## Club teaser crawl: pull clubs again now (v9.129.26, Oct 2026)

Ask: start an ad hoc crawl any time, not at the next `next_pull_at` (a Caught up crawl showed the next club due three days out).

Design. `POST /club-admin/marketing/teaser/refresh {limit|null}` calls `club_teaser.refresh_now`, which only sets `next_pull_at = now` on pulled clubs that are not due yet, oldest `pulled_at` first, from the same target set and type filter `teaser_progress` counts. It fetches nothing and touches no snapshot, so the paced worker still does the pulling (same `CallPacer` rate, same hours, the shared Stop switch, `save_result` keeping the last good snapshot when a re-pull errors). A second unpaced batch was rejected on purpose: it would bypass the politeness rules for outbound traffic to Cricket Australia. Never-pulled and already-due clubs are not counted (the worker has them); clubs on error back-off are eligible, so pressing it also ends their back-off. The route is 409 while the rate is unset (nothing would take the clubs) and 422 outside 1 to 10000; `limit: null` means every eligible club. `club_teaser.WAKE` (an `asyncio.Event`) is set when clubs are marked, and `_nap` ends the worker's sleep early when the loop uses the real `asyncio.sleep`; a suite that injects its own `sleep` gets exactly that sleep. Same one API process assumption as the heartbeat.

Panel: a "Pull again now" select (oldest 100, 500, 1,000 while fewer than the pullable count, and All) and a Pull now button, shown only while the crawl is on. It confirms with calls (`n x avg_calls`) and hours at the saved rate; the message afterwards says whether the crawler is stopped or the hours are shut.

Verification. `verify_club_teaser_panel.py` 68 (control against the previous code reports the backend missing; mutants with the order flipped, or the limit ignored, fail the oldest-first and limit checks), `verify_club_teaser_pacing.py` 87, `verify_teaser_panel_browser.mjs` 79 (the request on the wire, null limit for All, confirm declined sends nothing; control with the old panel fails exactly the 7 new checks). 390px checked for overflow.

## Cards that did not fit (v9.129.27.1, Oct 2026)

The second real batch drew past 40 clubs (144 files), then refused two: "the card content does not fit its frame" (Parkmore Pirates, Joondalup-Kinross). The gate worked as designed; the layout had fixed sizes and no give. Reproduced with stress data in the card browser suite: a long association name overflows the feed card, alone or with other long text. The first fix attempt (scale the content with a transform) passed the suite but would have broken the renderer's gate, because Chrome reports a frame's `scrollHeight` from the unscaled layout (1421 on a 1350 frame with content that visibly fit), so `zoom` is used instead. Two further things the suite caught while getting there: the old gate counted the frame's bottom padding as overflow (so a tight but unclipped card was refused), and an unbroken string overflowed sideways where the fit could not see it (fixed with `overflow-wrap: anywhere`). The browser suite now has 62 checks (stress cases per format, ordinary clubs unchanged at fit 1, a bounded shrink, and a 4,000 character name that still overflows at the floor so the gate refuses it). Control with the old card fails 7 of them. A real render of the long-association club produced all three formats. The two refused clubs stay due and draw on the next run.

## Pictures in advance and /trial straight to the season page (v9.139.8, Nov 2026)

The requirement: a visitor does a partial search for their club on the site, picks it from the list, and is shown the club's season page at once, with its three pictures drawn in advance for every club. Two choices were put to the user and answered: search on the existing /trial (not a new page), and show the existing /preview page (not a page built around the PNG). The pictures stay for emails, share previews and Meta ads.

**The pick.** The lookup is the linkage service from v9.128.2 behind a small public route. On /trial the pick adds one request before the old behaviour, so a failure there must never trap the visitor: any miss or error opens the ordinary choice. While it runs the row says "Opening..." and every result is disabled, so two quick presses make one lookup. A registered club skips the lookup entirely. A control with the old /trial fails the five lookup, navigation and busy-state checks and reports, it does not crash.

**In advance.** Drawing was 50 clubs by hand. It is now an always-on drawer, off until ticked in the panel, with its state in the database like the crawl, so a deploy resumes it. Design points the tests pin: only clubs at the current snapshot schema are drawn (the re-crawl replaces the rest, so drawing them wastes the work, and the panel says they are waiting on the crawl); a failing club is held off for hours in the loop's memory instead of retried every cycle (the first test version could not tell a hold-off from a retry, because a healthy stub produced the same counts, so the check now records which cycle opened a renderer); the by-club lookup uses every id it is sent (a mutation that used only the first passed until a test put the matching id last). Concurrency is bounded three ways (pages open, clubs at once, formats together) because the renderer runs inside the API container.

**Timing.** The same 12 clubs took 122 s through Vite's dev server and 26 s against `vite build` plus `vite preview`. At about 2.2 s a club the 3,000 or so settled clubs are roughly two hours on a quiet machine; the public site over the network will be slower, so the real figure is whatever the first automatic hour shows.

**Environment.** The sandbox was reset mid-session (no node_modules, no Python environment, no local Postgres, Chromium at a new path). Everything was rebuilt from `package-lock.json` and `requirements.txt` alone, which doubled as a clean-install check of the pinned dependencies (greenlet 3.0.3, playwright 1.47.0).

## Archived and lapsed clubs are prospects (v9.139.9, Nov 2026)

Found from a screenshot: picking "Wesley College" on /trial gave the set-up popup instead of a season page. The directory row was linked to an archived BetterCricket club (a test club), so every part of the teaser work treated it as a customer: the crawl never pulled it, nothing drew it, and the lookups ignored it. The user's point was that an admin could come back and start a trial, so archived clubs need a page; a follow-up said the same for clubs whose trial has expired and who do not subscribe, so that anyone returning finds something good about their club.

**One definition.** `existing_org_id IS NULL` was repeated in about a dozen queries across five files. It is now one constant in the linkage service, so the next change to "who is a customer" is made in one place. A live customer is a live BetterCricket club that is paying or still on a running trial; archived, or lapsed (every trial expired, nothing paid, no Stripe subscription), is a prospect. The conservative edges are deliberate: a linked club with no subscription records is left alone, an open-ended trial never lapses, and past-due still counts as paying.

**Reaching the page.** Fixing only the data would have left lapsed clubs unable to see it, because /trial sent a paused club to the extension request before any lookup, and a claim from a teaser page opened the paused club site. Both now try the season page first for a paused club and fall back to what they did before, and a claim from a lapsed club's page opens the extension request (more trial time) instead of a second trial.

**Testing notes.** Two control runs against broken versions of the rule (the old "any link is a customer", and "lapsed ignores paying clubs and running trials") fail 17 and 3 checks. The old /trial fails the three lapsed-club behaviours. One check I wrote could not fail (`... or True`) and was caught on re-reading, then replaced by a real one.

**Not done.** A cancelled paying subscriber with no expired trial row is not treated as lapsed; widening it to "cancelled subscribers" is a business choice. The directory has no marker for these clubs, so the panel does not count them separately from other targets.

## A script for just the returning clubs (v9.139.9.1, Nov 2026)

After archived and lapsed clubs became crawl targets, the user asked for a script to re-crawl only them. They are targets now, so the always-on crawl would pull them as never-pulled clubs anyway; the script is for pulling them directly and on demand, and for re-pulling the ones that already have a snapshot. The existing `pull_club_teasers` could not do either: it only pulls what is due and cannot narrow to a group. So `due_clubs` gained `returning_only` and `force`, and `run_batch` passes them through, and a new script wraps it. Design points: the group filter is the same constant the crawl uses (one definition of who is a prospect again), the default re-pulls every club in the group because that is what "re-crawl" asks for (`--due-only` is the narrower option), and calls are paced by default, unlike `pull_club_teasers`, whose unpaced default suits a sample but not a few hundred clubs. A first version of the ordering change touched the normal crawl's order by mistake; it was caught on re-reading and limited to the forced path. The control (group filter off, force ignored) fails 7 checks, and the suite exercises the script itself end to end with a stub for Cricket Australia, including the Stop switch and a refused rate.

**Follow-up (v9.139.9.2): `--ignore-stop`.** First run on the box: the dry run found 111 clubs (6 archived, 105 lapsed), and `--apply` correctly did nothing because the Stop switch was on. The switch is shared with the always-on crawl, which the operator was deliberately holding so the other 3,000 or so old-schema clubs would not be re-crawled, so "press Start crawling" was the wrong advice: it would have released the full crawl. The script therefore gained an explicit `--ignore-stop`, which prints that it is ignoring the switch and leaves it on. A decision recorded here: the first answer was to refuse a bypass because the switch exists to stop all marketing traffic; the operator's concrete reason (holding the big crawl while pulling a small group by hand) made an explicit, loud, per-run opt-out the better design than a second switch.


## Teaser pictures 404 at the frontend nginx (v9.139.9.3, Nov 2026)

After the returning-clubs re-crawl the user still saw nothing for Wesley College. The page and both id lookups were fine; the pictures had not been drawn for that club (the 200-club batch is "never drawn first" in no set order), but opening a drawn picture also gave an nginx-styled 404. Cause: `frontend/nginx.conf` has a regex location for static images (`\.(png|jpe?g|...)$`, `try_files $uri =404`). nginx tries regex locations before the `location /api/` prefix, so `/api/public/teaser/<token>/image/<fmt>.png` was looked up on disk and never reached the backend. No teaser picture could have loaded on the public site, so email images, share cards and the ad pack's links were all dead since the pictures feature shipped. The tell was the error page: nginx's HTML, where the backend's 404 is JSON. Fix: a regex location for exactly that route, placed above the static-image rule, with a rewrite to drop `/api` (a regex location cannot take a URI in `proxy_pass`). `frontend/verification/verify_nginx_api_image_routes.sh` runs the real conf in front of a stub backend; against the old conf it fails the picture check and the unknown-token check and passes the static-file checks. Also learned: my first answer gave the user a `/preview/<token>/image/card.png` URL, which is the frontend path and always 404s; the picture address is `/api/public/teaser/<token>/image/<fmt>.png`.

## Drawing pictures for just the returning group (v9.139.9.4, Nov 2026)

After the nginx fix the user still had no picture for Wesley College and said the archived clubs were the ones missing, so they should be drawn directly. The render script could only take "whatever is due" (never drawn first, then oldest, no set order among never-drawn), so a `--limit 200` run drew 200 other clubs first and said nothing about the 111 re-crawled ones. It also could not name a group: `--club TEXT` needs a single match and "Wesley College" matches two rows. `due_clubs` and `render_pending` gained `returning_only`, which adds the shared `FINISHED_WITH_TRIAL_SQL`, and the script gained `--returning-only`. The control (filter off) fails 7 of 9 checks. The sandbox was reset again mid-turn (no venv, no Postgres); both were rebuilt from `requirements.txt` and a fresh `initdb`.

## The season page becomes the club dashboard, in the club's colours (v9.140.0, Nov 2026)

Prompted by a screenshot where "Every player's career, back to 1975" appeared for Curtin Victoria Park after appearing for Applecross. Nothing was copied: the line is built from `history.first_year`, the earliest season start Play-Cricket lists for a club, which is not a claim about player data. The user removed it outright and asked for the page a visitor sees after picking their club on /trial to feel like the paid dashboard: the same menu bar, crest in the same places, Top run scorers and Top wicket takers laid out as on the dashboard, highest score and best figures in place of milestones, the logo's main colour as the accent, and light or dark chosen to suit the logo.

**Decisions the user made.** Menu items open a claim card per section (not a lock, not real screens). Header numbers use only what a snapshot already holds (no new fields, so no re-pull and the held main crawl is untouched). The accent is worked out on the server and stored. The pictures keep their current design.

**The conflict, and how it was resolved.** "Stored at pull time" and "no re-pull" cannot both be met through the snapshot: a new field changes the content hash, which marks every picture stale and (with a schema bump) every club due. So the theme lives in its own nullable column, `club_teaser_snapshots.theme`, written by `save_result` for new pulls and by a backfill script for the clubs already pulled. The backfill makes one GET per club for the logo image (not a Cricket Australia data call), paced, behind the Stop switch.

**Colour rules** (`club_teaser_theme.theme_from_image`): the logo is shrunk to 64px; the accent is the most common clearly coloured hue group among foreground pixels (neighbouring hue buckets merged so red does not split at the wrap), excluding the logo's own background when its corners agree; a logo with no colour has no accent and the page keeps BetterCricket's green. Light page for a white-backed logo or dark artwork on transparent; dark otherwise. The accent is nudged until it reads at about 3:1 on the chosen page, and carries its on-accent ink. A first version capped brightness at 0.98 and dropped pale yellows; the suite caught it.

**Testing notes.** Backend suite 34 checks; controls (no page adjustment and no light/dark; re-read every time and trust any colour string) fail 3 and 2. Browser suite 92 checks, and the previous page fails 35 of them. A first browser run timed out on the cold Vite compile for the first eight sections and reported them as did-not-complete, not as passes; the rerun was clean. A screenshot caught the search box overlapping the Website menu item at 1300px; the menu now scrolls as the real navbar does, and a check asserts the menu container does not run under the search box. The sandbox lost its venv and Postgres again mid-task and both were rebuilt.

**Not done.** The Winter Cricket entry for a club (a separate Cricket Australia organisation) still gets the set-up popup; whether it should resolve to the club's page is the user's call. The backfill must be run on the box once after deploy for clubs already pulled.

## The directory held no crest, so the colours had nothing to read (v9.140.0.1, Nov 2026)

First run of `backfill_club_teaser_themes` on the box printed "0 club(s) due". A count query showed why: 3,319 good snapshots and 0 with a `marketing_clubs.logo_url`. The /trial search shows crests because it uses Cricket Australia's live search results (`logoURL`), not the directory, and my first version of the theme work assumed the directory column was filled. It was not, so the new page had no crest and no theme for any club. The same column also fed the snapshot's `club.logo_url`, so the crest was missing from the page too.

**Fix.** `LiveAPI.resolve_org` already runs the name search for every club it pulls and confirms the club on its id; the matching result carries the crest, so it is now kept at no extra call. `save_result` records it on the directory row where that is empty, and reads the theme from it. For clubs pulled earlier, the public endpoint falls back to the directory's address (no re-pull, no snapshot change), and the backfill script searches for the missing crests (one paced search per club, the same name search and id confirmation as the crawl) before reading them. At the default 2 a second, search and logo GET each paced, that is about 1 club a second.

**Lesson.** A column that the code reads is not evidence that anything writes it; I should have counted the column on the box's data before building on it (the same lesson as the migration-docstring rule in CLAUDE.md, applied to a data column). A control run that crashed on a missing key (a bare `club_dict["logo_url"]`) was the second reminder: read new keys with `.get` so absence is reported.

## A primary and a secondary colour (v9.140.0.2, Nov 2026)

After the first club (Curtin Victoria Park) came out right, the user asked for a primary and a secondary colour for the white-labelling. The paid theme already has both (`accent`, `accent2`, the gradient, a per-page guard for a black or white secondary), so the page now feeds `buildThemeCss` two colours rather than a custom treatment. The secondary shows where a paid club's does: the bar beside the header and the menu underline.

**Rules.** The secondary must be a different colour (36 degrees or more from the primary on the hue wheel, so two reds do not count), more than a speck (at least 12% of the primary's weight and 8 pixels; the first threshold, 25%, rejected a perfectly good blue secondary on a red crest in the suite), and is stored raw. A logo with one colour has none and the page uses the primary for both, so the gradient never picks up the site's blue.

**Testing notes.** Two control runs (any hue and size counts; no secondary and no validation on the public payload) fail 4 and 4 checks. The first control of the second pair crashed on a bare `t2["accent2"]` and was fixed to read with `.get` before it was believed. Raising `THEME_VERSION` to 2 makes the existing backfill re-read every club with a theme, with no new logic: its due query already compares the stored version.

## Crests kept on our own server (v9.140.1, Nov 2026)

While planning the full picture draw the user asked whether the crawler had already fetched the crests. It had not: it kept each crest's address, and the colour backfill downloaded each logo once and threw the image away, so the page and every picture drawn (three per club, about 10,000 across a full run) still loaded the crest from the host it came from. The user chose to keep them.

**Design.** The backfill's single read now also writes a copy: decoded and re-encoded as a PNG of at most 256 pixels, into a `crests` folder inside the existing teaser picture folder (no new setting and no new mount; the folder name is too short to be a token, so it cannot clash with a club's pictures). Re-encoding is the safety rule: a logo can be an SVG with script in it, and serving the original bytes from our domain would be an XSS surface, so only what Pillow can decode is kept. The theme records a fingerprint of the file, which goes in the public address so a changed crest is not served from a cache. The public payload swaps the kept address in only while the file exists, so a volume that was not mounted shows the original crest and not a broken image.

**Not obvious.** The crest copy is made from the same download as the colours, so it costs no further request. The `.png` regex rule in the frontend nginx would have answered the crest address from disk with its own 404, exactly as it did for the pictures, so the existing rule was widened and its check extended; the check fails against the old config. The backfill's due query gained "no kept crest", so clubs that already had colours are revisited once.

## The email picture becomes the dashboard (v9.141.1, Nov 2026)

With the drawing about to start for every club, the user shared a preview page and said the email image should look the same as it. The existing email picture was the BetterCricket-styled season card, which had been kept on purpose when the page was redesigned, so drawing it for 3,300 clubs would have meant drawing everything again later. The decision was made before the big draw.

**Design.** The email picture is a screenshot of the real page, not a second design: `TeaserPreview` gained a `capture` mode (route `/preview/<token>/dashboard`) that lays out at 1280px, leaves out everything only a live page needs, and marks a `data-card` element ready once the fonts and the crest have settled. The renderer already screenshots a `data-card` element, so a fourth format was a spec entry, a URL rule and `EMAIL_FORMAT`. At 1280px the image is about 100 KB and displays crisply at the email's 600px.

**What was not changed.** Link previews keep the card: `og_preview` hard-codes `card.png`, and a 1.91:1 social preview would crop the dashboard badly. Ads are unchanged and still show no player names.

**The migration trap.** `image_version` records the snapshot version a club was drawn from, per club and not per format, so a club already drawn would never be redrawn for the new format and its email address would stay blank (the address is only offered when the file exists, so nothing breaks). Rather than a one-off data change, the always-on drawer now also draws clubs marked drawn whose email picture is missing, once nothing is out of date. That also repairs a restore or an unmounted volume, and honours the same six hour hold-off for a club that fails. A first test run found the hold-off test failing because its "already drawn" club had no files on disk, which is exactly the repaired state; the suite now seeds real files and has explicit checks for the repair and its hold-off.

**Verified end to end** with a real backend route, the Vite page and real Chromium: four pictures (1280x784, 1200x630, 1080x1350, 1080x1920) for one seeded club with a kept crest, the dashboard in the club's accent colour with the crest from our own server.

### v9.141.2: Segments rule "Club has a full set of teaser pictures", and a coverage report

**Why.** The first real draw after v9.141.1 exposed that `image_ready` is not a statement about files. The server was still on the pre-dashboard code, so a draw wrote `card`, `feed` and `story` and set `image_version`; the club then read as "Snapshot and picture ready" while `{{teaser_image_url}}` (which checks the dashboard file) was blank. A campaign audience built on `image_ready` would have sent those clubs an empty box. Earlier notes and the first answer to the user said `image_ready` guaranteed the file; it does not.

**What changed.** A new directory-only Segments field, `teaser_pictures`, yes or no. It reads the media volume (`club_teaser_images.scan_complete_tokens`, one listing of the root and one per club folder, cached 60 seconds), keeps a club only when every format in `FORMATS` is a non-empty file, and requires the same three database facts the picture route requires before it serves a file. The tokens go in as one bound `text[]` (a 5,001-token set compiles to a handful of parameters). It fails closed: an unmounted volume gives nobody for yes, a value other than yes or no gives nobody, and a club build that names it gets nobody. An unfilled rule is dropped like the other selects.

**Report.** `app/scripts/report_teaser_picture_coverage.py` puts every club with a snapshot row on exactly one line: no data to build from (empty, junior only, last pull failed), or has data split into full set, files present but not served, partial, customer, waiting for a re-pull, and due. It ends with the contact counts as the Segments engine gives them.

**Not changed.** `image_ready` keeps its meaning and its label; saved segments that use it behave as before. A converted club that still has files stays in the yes set, because the rule is a fact about the pictures: combine it with a Customer status rule for a prospects-only send.

**Verified** against a real Postgres and a real temporary picture folder: 12 scenarios (full, three of four, never drawn, files but no `image_version`, junior-only with left-over files, zero-byte dashboard, never crawled, failed pull, no snapshot body, live customer, old schema, empty), the real picture route served every format for a yes club and refused the others, and the control run on the previous commit failed 21 of 39 (the engine drops an unknown rule, so yes returned everyone). The browser suite drives the real internal Segments screen: choosing the rule sends `{field:'teaser_pictures', op:'eq', value:'yes'}`, no overflow at 390px, and the club builder never offers it.

### v9.142.3.1: claim popup and button wording on the season page

The popup a visitor gets from tapping a tile on `/preview/<token>` (the generic one, with no section of its own) now reads "This is {club}'s site on BetterCricket. Claim it." and the claim button reads "Claim {club} on BetterCricket". Both used to be "This is {club}'s season. Make it yours." and "Claim {club} free". The popup button and the bar along the bottom of the page share one `ctaLabel` in `TeaserPreview.jsx`, so they change together; a registered club still reads "Open {club}'s site". The section popups (Players, Stats, Games and the rest) keep their own titles, and the lines under every title still say free trial, no card, about 3 minutes. The card and ad pictures (`TeaserCard.jsx`, "Claim it free") were not touched. `verify_teaser_page_browser.mjs` asserts the exact title and both buttons (96 passed; against the old page 17 fail), and a 64-character club name wraps inside the sheet and bar at 390px with no overflow. The Season menu's popup line now reads "Pick any season and grade, and see the stats which apply." (`OTHER.season.line`; `verify_teaser_page_browser.mjs` asserts it). Renumbered from v9.141.2.1 when `origin/main` moved to v9.142.3 before the merge.

## v9.145.0.1: `render_club_teasers --before` redraws every picture in batches (2026-11-17)

The season pictures' line changed from "Is this your club? Claim it free" to "See every season" (v9.144.3.3). Redrawing them with `--force --limit 500` listed 500 due on the box: `--force` orders by `(image_version IS NULL) DESC, changed_at`, so every run picks the same first 500 and the rest can never be reached. New `--before TIME` (ISO, Perth unless an offset is given; `due_clubs(drawn_before=epoch)`, passed through `render_pending`): clubs with `image_version` set, current schema, not customers, whose `<token>/dashboard.png` mtime is older than TIME or missing. Drawing writes fresh files, so a club drops out once redrawn and the next run moves on; a failed club stays due. Same customer, schema, `--club` and `--returning-only` scoping as the ordinary queue; an undrawn club is left to the ordinary draw. No schema change: the file's mtime is the drawn-at time.

Proof: `verify_club_teaser_images.py` 71 passed (1 skipped, the real-Chromium section, which errors on main too with ERR_HTTP_RESPONSE_CODE_FAILURE on its dashboard stub); control on main 64 passed, 7 failed, exactly the seven `--before` checks, reported not crashed.


## New clubs get a starter brand from their Cricket Australia crest (v9.171.2)

Ask: at club setup, pull the club logo from Cricket Australia (PlayHQ and Play-Cricket clubs both come through its club search), take the background off and give it a white outline like Association Socials crests, show it on the dashboard by default and pick club colours from it, so a new club is white-labelled from the start.

What changed:
- `services/starter_brand.py`. `apply_starter_brand(org_id, ca_guid, name)` runs as a background task on its own session and never raises. Crest address: the linked `marketing_clubs.logo_url` first (no call), else `club_teaser_theme.find_logo` (one name search, confirmed on the club's CA guid; a name match on another id is not trusted). One `fetch_logo` GET (public host, image type, size cap). `make_brand` (pure) runs `association_crests.cut_styles` and always takes the `edge` style (the person asked for the white outline, where Association Socials picks `auto`); a crest already see-through gets `with_white_edge` only; one whose artwork runs to the edge is kept as is. Colours come from `crest_colours` on the cut-out, so the background is never read as a colour. The primary is nudged with `readable_both` (toward 3:1 on whichever of the club site's dark or light page it reads worse on, never under 2:1 on the other, because `theme_mode` auto follows the visitor); the secondary is stored as read, since `buildThemeCss` guards it.
- Writes are guarded UPDATEs so an upload or a colour saved while the fetch ran is never overwritten: logo (`logo_data`, `logo_mime`, our own `/api/images/organisations/<id>/logo?v=s...` address and `public_header_logo = true`) only where there is no logo; `theme_config.accent/accent2` and the legacy `accent_color` mirror only where `theme_config` has neither key and `primary_color`/`accent_color` are at their column defaults (the New Club form writes those after `_onboard_club_core` returns, and its commit lands before any background task runs). What was written goes in `organisations.starter_brand` (migration 417, `services/starter_brand_ddl.py`, mirrored in the lifespan).
- `_onboard_club_core` queues `_starter_brand_safe` before `_sync_safe`, because Starlette runs background tasks one after another and a first sync can take an hour. `STARTER_BRAND_TIMEOUT` (45s) caps how long it can hold the sync up.
- The setup wizard: `still_starter(club)` (derived on read) says whether the logo and colours are still the ones we wrote. Branding detection is `logo_url and not _starter_untouched`, so the step stays open until the club replaces or edits the logo, changes the colours or marks it done. `GET /admin/settings` and the wizard `/flow` payload carry `starter_brand`; `BrandingStep` shows a note saying what was pulled and that it was cleaned up.

Not done: no backfill for existing clubs without a logo (would need a dry-run script with an org or `all` argument). No browser drive of the wizard note; the frontend production build passes.

Proof: `backend/verification/verify_starter_brand.py` 54 passed against real Postgres (synthetic crests: cut-out and edge, already see-through, full-bleed, undecodable, black and white; the colour nudge; fresh club; re-run makes no calls; upload kept byte for byte; saved colours kept; New Club form colours kept; directory crest saves the search; wrong-id search result never fetched; failing search; served logo route; wizard detection; onboarding queues the task before the sync with the right arguments and a slow host is cut off). Control on the previous commit: 1 passed, 5 failed (no service, no task queued), no crash.

## v9.176.2.1: All Clubs "Newly registered" reads the latest registration

A lapsed club that registers again reuses its row, so `organisations.created_at` keeps the first date (Melville Cricket Club: created 16/06/2026, registered again 18/12/2026). The Trial Summary already counted from `self_serve_idempotency_keys`; All Clubs filtered on `created_at` and missed the club under Today. The super clubs list now returns `last_registered_at` (newest completed self-serve registration) and the filter uses the later of the two. The Created column adds "registered again <date>".

Not done: not run against real Postgres or driven in Chromium; Python compiles and the JSX parses.
