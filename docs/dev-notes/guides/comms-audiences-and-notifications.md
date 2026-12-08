# Guide: BetterComms audiences, lists, segments, templates and club notifications

**Read this before** (triggers):
- Editing `backend/app/services/comms_segments.py`, `comms_contacts.py`, `club_trial_window.py`, `admin_contact_list.py`, or `backend/app/routers/comms.py` (`reconcile_contacts_from_directory`, `audience_figures`).
- Adding a segment field or rule, a merge variable (`{{trial_days_left}}`, `{{club}}`) or a Lists/Segments facet.
- Touching `frontend/src/pages/admin/clubhouse/crudShell.jsx`, `segmentEngine.jsx`, `CommsLists.jsx`, `CommsCampaigns`/`CommsCompose`/`CommsTemplates`, `components/admin/EmailEditorTabs.jsx`.
- Anything in club notifications: `notification_events.py`, `notification_scan.py`, `notifications.py`, `milestone_scan.py`, `NotificationBell`, `NotificationModal`, `/club-admin/notifications/*`.
- Anything in sending limits: `comms_limits.py`, `comms_tier`, `_run_send`, `resume_deferred_campaigns`, `sync_comms_tiers`.
- Symptoms: an email that reached everyone days late; `a[r.key] is not iterable`; a segment matching everyone; Comms reaching far fewer people than the Directory; a certificate warning raised twice or never; a bell that opens nothing; a club admin missing from the internal list.
- Anything in Campaigns (automated email sequences): `services/comms_sequences.py`, `comms_sequence_reports.py`, `comms_sequence_ddl.py`, `routers/comms_sequences.py`, the `comms_campaigns_tick` job, `pages/admin/bettercomms/CommsSequences.jsx`.
- Shipping a release (changelog file format).
- Anything in the daily product update: `product_blast.py`, `product_updates.py`, `SuperProductUpdates.jsx`, `emitChangelog.js`.

**Archive** (full history, verbatim, do not load whole): `docs/dev-notes/archive/comms-audiences-and-notifications.md`. Grep hints: `facetOptionsFrom`, `decides what it is told`, `Certificate stages`, `One CRUD shape`, `Design / Preview`, `Notification Centre`, `Naming a club`, `nobody at the club ever ran`, `capped club's email took ten days`, `How many clubs an audience`, `one internal list`, `trial, as an audience`, `no sync step`.

**Related guides**: none confirmed (check `docs/dev-notes/guides/` for CRM, accounts/onboarding and verification-harness guides).

## Standing rules

**Audience safety (segments and lists)**

1. Club scope reads the club's own people. Directory scope (BetterCricket outreach) is super-admin only. Never expose Directory fields, context bar or copy in a club build (`CLUB_FIELD_DEFS` and `DIRECTORY_FIELD_DEFS` are imported by separate screens only).
2. The engine enforces it, not just the screen: `comms_segments.directory_rules_allowed(club)` reads `org_is_outreach` (same as `/auth/me` `is_marketing_org`). A directory rule in a club context EMPTIES the audience (`where(false())`), never dropped (dropping widens to the whole list). Write paths refuse with 422 too.
3. Every audience rule fails closed. An unrecognised vocabulary value or wrong case (`WON`) used to drop the condition and widen to everyone. `_vocab` / `_vocab_list` fold case for `deal_won`, `primary_admin`, `trial_status`.
4. Rules are ANDed, no NOT. Exclusion needs a multi-select (`input: 'multi'`) whose options PARTITION the audience, so exclude X means pick the others.
5. "Named club" / "named contact" (`is any of` / `is none of`) NARROW as ordinary ANDed rules, not union overrides (a union include could email someone another rule excluded). Do not join `MarketingClub` for them: `marketing_club_id NOT IN (...)` is NULL for a contact with no directory club and would drop hand-added contacts, so `_pick_clause`'s `nullable` argument ORs `IS NULL` back in on excludes. An empty selection drops the rule; junk ids drop individually.
6. Picking clubs/contacts: server search `GET /segments/entities?kind=club|contact&q=&ids=` (Directory never shipped to the browser). `ids` is answered whatever `q` is. Scoped to the acting org, same scope guard as the engine. Drop a response if the box has moved on.
7. Primary-admin state has three values: `assigned`, `unassigned`, `not_onboarded`. `unassigned` = nobody is PRIMARY (a non-primary `club_admin` still reads unassigned). `not_onboarded` = prospect with no org (`marketing_clubs.existing_org_id` is `ON DELETE SET NULL`). Predicate mirrors `trial_engagement.org_has_primary_admin` (`role='club_admin'` AND `is_primary_admin`). A yes/no would fold prospects in with test clubs.
8. Deal won-ness comes from the STAGE (`crm_stages.is_won`, boolean), never `crm_deals.status` or stage name. Scope through the stage's pipeline, never `crm_deals.scope`. Archived deals are off the rule.
9. `comms_segments.sendable_where` is the one definition of "can be sent to". An opt-out (unsubscribed, bounced, complained, globally suppressed) is never overridden by any sync or export, and a suppressed address is never resurrected.
10. Building a list from a Directory selection (`POST /club-admin/comms/lists/from-directory`, `source='auto'`, `origin='Clubhouse Directory'`): the browser sends person KEYS, never emails. The server re-reads and goes through `_upsert_contact`.

**Comms reads the live Directory (no sync step)**

11. No "sync contacts" concept. `comms.reconcile_contacts_from_directory(db, club)` runs on the read path (`GET /contacts`, `_resolve_audience`, the three segment endpoints). It writes only MISSING addresses (safe on a GET), keeps the old contact when an email changes (may carry suppression/send history), never deletes, skips the outreach org.
12. Do not filter who becomes a contact by `Player.status` (targeting is a list/segment decision). Do not reintroduce a sync button. Any new Comms surface listing people calls `reconcile_contacts_from_directory` first. Email filling is the Directory's job (Has email / No email filter); do not add an overlapping member-kind filter to Comms.

**Audience figures**

13. `/segments/resolve` caps its contact list at 5000 but its count is exact. `reachable`, `other_route` and the distinct-club count come from `routers/comms.py::audience_figures` over the WHOLE audience, never from the capped slice. The browser falls back to `clubCount` in `crudShell.jsx` only for an older server.
14. Club count = distinct linked directory clubs among REACHABLE contacts. It self-gates (a club's own members have no `marketing_club_id`, so 0 and not drawn). A blank address is matched but not reachable. Python `audience_figures` and JS `clubCount` are one rule in two languages, keep them in step.

**Trial as audience and merge variable**

15. Trial fields are Directory scope only (`DIR_TRIAL_FIELDS`); the club field set must carry none. `services/club_trial_window.py` is the ONE definition: segment SQL and merge vars read the same subquery and day maths, so the printed figure equals the segment boundary (in at `<= n`, out at `<= n-1`).
16. Expired trial = row stays `status='trial'` with a past `trial_ends_at` (`module_subscriptions.sweep_expired_trials`). Window = `MAX(trial_ends_at)` across modules. `ends_at` cannot answer "has a trial" (NULL for none and for open-ended), so the subquery carries `has_trial`. An open-ended trial reads as running, never expired, no day count.
17. Days-left is CALENDAR days in Perth while a trial runs (`club_trial_window.TRIAL_TZ`): a 14-day trial that started today reads 14 all day, so "signed up today" is `trial_days_left = 14`. Once finished it is the negative whole-day floor, so `days >= 0` still means "not finished". Days-since floors on its own side, never the negation of days-left (finished 3.2 days ago is 3, negation gives 4). Any number that prints, segments or schedules goes through `days_left` / `days_left_sql`; the CRM card's per-module countdown (`crm.trial_days_remaining_by_club`) is a separate floor count and is not part of this.
18. A figure that does not apply renders BLANK, never `0`; every directory club (never-onboarded included) gets a lookup entry so no literal `{{trial_days_left}}` goes out. Trial figures are NOT in `EDITABLE_MERGE_KEYS`. `_apply_overrides` holds that rule; `_contact_vars` is the one builder used by preview, test send and real send.

**Internal "club admins" list**

19. "Club Admin or Primary" is one query: `club_memberships.role='club_admin'` plus the `is_primary_admin` flag. Sync covers every `club_admin`, or the list drifts.
20. `services/admin_contact_list.py::sync` is the whole job; hooks and the backfill run the same code at different scope. UPSERT ONLY (losing the role removes nobody). Archived clubs' admins not added. An existing list of that name is adopted (unique org + name; `source`/`origin` untouched). Contact is linked to the club's directory row so `{{club}}`, `{{association}}`, `{{trial_days_left}}` resolve (no row means NULL). An admin with no email is reported, not dropped.
21. It runs on its OWN session, AFTER the caller's commit, and never raises (`run_sync`). Use `queue_sync` after a commit, else `background_tasks.add_task(run_sync, ...)`. Fired mid-transaction it finds no membership and silently does nothing.
21a. A club that is NOT in the Clubs Directory when its admin registers gets its directory row from the CRM task (`engagement._resolve_self_serve_club`), which runs AFTER the first sync, so the first sync files the admin on the internal list with `marketing_club_id` NULL (`{{club}}` and the trial figures blank, a named-club segment never matching). `crm._sync_trial_registration` therefore calls `admin_contact_list.run_sync(org_id)` again at its end; it is idempotent and `upsert_contact` only fills a blank club link, so the second run links and changes nothing else. It covers the self-serve and the super-admin New Club flows (both go through `_sync_trial_registration`). Do not remove either call: the first guarantees the contact exists, the second that it carries the club.
22. `services/comms_contacts.py` is the ONE upsert copy (`routers/comms.py` delegates). It FILLS, never clobbers.
23. Add New User takes optional email and mobile, validated as `patch_user` does (format only, never uniqueness: `users.email` stopped being DB-unique at migration 145). Validate before `setSaving(true)`. The AFL silo is untouched (own database, no outreach org).
23a. The OTHER side, the Clubs Directory's own contacts (`marketing_club_contacts`), is `services/admin_directory_contacts.py` (plan, then apply; `backfill` is both). Per club admin: same email is already a Contact, same FULL name (two words or more, any order) is already a Contact and is listed for review, else it is added (role `Club Admin`, rank 1, mobile from the account, as `_resolve_self_serve_club` writes a registrant). A first name alone is never an identity (the two-field trial leaves many admins named that way). Additive only: it never edits, re-ticks or deletes an existing contact. `source = 'club_admin'` (anything but `'api'` survives a Rediscover). An opted-out address is stored `subscribed=False` and unticked, never as reachable; a person who asked to be removed is not added; an admin on a throwaway-mail domain (`TEST_MAIL_DOMAINS`, yopmail) is a test account and is reported and skipped by the backfill (registration does not filter); a club with no Directory row is reported and skipped. A live registration asks the same question: `engagement._resolve_self_serve_club` (both the self-serve and the super-admin New Club flows) uses `admin_directory_contacts.find_contact`, which shares `ContactIndex` with the backfill, so the two cannot disagree. Same address (case-insensitive) is the existing contact, ticked as before; the same full name under another address is left alone and no second contact is made; otherwise one is stored, `subscribed=False` and unticked if the address is suppressed (`is_opted_out`).

**Comms record screens and editor**

24. Build Comms-style screens from `crudShell.jsx` (`CrudPanes`, `RecordListPane`, `DetailPane`, `RecordTitleRow`, `CountBar`, `SaveRow`, `reachability`), not a fifth layout.
25. Emails is one screen on two URLs (`/admin/comms`, `/admin/comms/:id`, both `CommsCampaigns`; `CommsCompose` exports `EmailDetail`). Keep URLs stable. Composer is `lazy()`. Deleting a SENT email lives on the email. Subject is the title row (`TextInput` forwards its ref).
26. A selection effect may only LOAD a draft, never clear one (clearing wipes a fresh "New list"/"New template"). `EmailEditorTabs` seeds its design iframe once, so bump `editorKey` when HTML is replaced wholesale.
27. Facet shapes are DERIVED from `FACETS` (`emptyFilters`, `facetOptionsFrom`, matcher), never a second hand-written list.
28. Design mode edits the REAL DOM (`designMode = 'on'`, `execCommand`, `serializeIframeDocument`), not a schema (rich-text libraries rewrite table email markup). Fragment vs full doc is auto-detected (`isFullHtmlDoc` in `lib/htmlEmailFormat.js`, mirrors backend `_is_full_doc`); a fragment is wrapped only for the editing surface (`wrapFragmentForEditing`) and only its inner content is read back, so the backend club shell and mandatory footer still apply. Tidying (`tidyHtml`, js-beautify) is client-side only.
29. `ref.flush()` on `EmailEditorTabs` is mandatory before every Save, Test and Send; use its return value, not `html`/`body` state (not landed yet). A 400ms live sync keeps Send enablement and unknown-`{{variable}}` warnings current.

**Club notifications (migration 288, v9.69.0, v9.89.0)**

30. Catalogue is CODE, choices are DATA: a new event needs an `EventType` in `notification_events.EVENT_TYPES` AND a source in `notification_scan.SOURCES` (suite asserts they match). A club with no rows behaves as the registry declares, so defaults change with no backfill.
31. Notice period is per event (`EventType.config_fields`), server-side bounds CLAMP. `clean_config` direction is load-bearing: SAVE passes the club's current config as base, READ passes nothing (falls to registry default). Backwards resets a club's setting on next save. An already-lapsed certificate is raised whatever the notice period.
32. Dedupe key names the FACT, never the run. Certificate key carries its expiry DATE (renewal is a new fact). Sources re-report everything; the unique index on `(organisation_id, dedupe_key)` decides what is new (read-then-write would race a manual scan against the nightly). Sole exception: low stock puts the ISO week in the key.
33. Certificate stages: notice (ORIGINAL unsuffixed key), `:final` (`final_days`, 0 = off), `:lapsed` (severity `urgent` via `emit(severity=...)`). Only the CURRENT stage raised; a pre-stage notice is read by payload `days_remaining`. Excluded: superseded, archived-member, retired-type and long-lapsed (`lapsed_days`) certificates.
34. `notifications.channel_allowed` is the whole subscription decision (kill switch, channel switch, event switch, per-event channel, person opt-out, plus module gate and recipient capability). Each fails closed alone; one copy only. An opt-out silences and never switches on; `event_key = '*'` (`ALL_EVENTS`) is the whole-club floor. Capability filters who is TOLD, never who may configure their own inbox.
35. Recipients: `club_admin` AND `club_member` (allowlist members such as the volunteer coordinator with `MANAGE_QUALIFICATIONS`). Do NOT reuse `admin_contact_list.admin_rows`. A `super_admin` or `sales` membership is never a recipient.
36. One digest per recipient. Mark sent only when the provider accepts; record a refusal on the row and retry. Console provider is NOT a send (deliveries stay pending). First run capped (`MAX_PER_EVENT` = 40, `LOOKBACK_DAYS` = 21 in `notification_scan.py`). `sync_completed` defaults to the bell, not the inbox. A channel is TEXT (`notification_events.CHANNELS`); absent from `default_channels` means OFF.
37. Bell and modal were two separate `role === 'super_admin'` gates in `AdminLayout`; both lifted (endpoints are club-scoped via `get_current_club`). Lifting one leaves a bell that opens nothing. Login auto-open stays staff-only.
38. `services/session_safety.rollback_keeping` is the ONE "rollback but keep instances readable". A bare `rollback()` expires loaded instances; the next attribute read raises MissingGreenlet far from the cause.
39. Grade milestones (`milestone_scan.grade_milestones`): name folded through active `grade_merge_logs`, active players only, ids bound as `uuid[]` (never a subquery). One-grade players skipped, judged across ALL stats.
40. `POST .../settings/test-email`: self-only `[Test]` digest, touches no delivery, 5 per 10 minutes.

**Old bell (v7.7.3)**

41. `users.last_notification_seen_at`, `last_seen_app_version` (migration 029); `GET /club-admin/notifications/count` (60s poll), `/summary`, `POST /seen`; window 14 days.
42. Changelog: one file per release in `frontend/src/data/changelog/`, default-exporting `{ version, date, sortKey, title, items[] }`. `SITE_VERSION` derives from `CHANGELOG[0]`; never hand-edit `version.js`. Bell adds `newChangelogCount` client-side; login auto-open fires if `unseen_count > 0` or an entry is newer than `last_seen_version`.

**A person who asked to be removed (migration 316)**

43. Nobody who asked to be taken off the public site (`players.privacy_hidden_at`) is ever emailed, from any module. `services/privacy_email.py` derives their addresses LIVE (player email, linked fee-member email, linked contacts, claimed-account email, and `email_suppressions.source = 'privacy_request'`), so a new address is covered with nothing re-run. Three layers, keep all three: `email_service.get_email_provider()` returns a `PrivacyGuardedProvider` (every send in the app goes through it; a NEW sender must use `get_email_provider()`, never a provider class directly), `email_suppression.deliverable()` (all categories, transactional included), and `comms_segments._not_removed_person()` inside `sendable_where` (independent sub-queries over ALIASED tables: a correlated EXISTS on `Player` is correlated away when the outer query joins it and the statement loses its FROM).
44. `hide_at_request` suppresses the addresses (reason `manual`, source `privacy_request`) and sets `comms_contacts.excluded`; it never deletes a contact. `remove_suppression` and `DELETE /comms/suppressions` refuse those rows (409). `restore_public` lifts the suppression but leaves contacts excluded, so a restore never re-emails by itself. Family and guardian addresses are other people's and are not blocked.

**Sending limits (v9.120.6)**

45. A club's tier follows its BetterComms module: going `active` lifts Sandbox to Production, `paused`/`cancelled`/removed returns it, trial and past_due change nothing, suspended and the outreach org are never touched. The rule is `comms_limits.tier_after_comms_status`, applied inside `module_subscriptions` writers on a TRANSITION only (a renewal must not undo a hand-set Sandbox). A club that was already active before it shipped needs `app.scripts.sync_comms_tiers`.
46. A club's daily cap counts from midnight UTC (`club_sends_today`), not a rolling 24 hours: `sent_at` is stamped when a batch finishes, so a rolling window made the 00:15 UTC resume skip every other day. The account ceiling stays rolling (it mirrors AWS). Fire time and "next batch" copy share `RESUME_HOUR_UTC` / `RESUME_MINUTE_UTC`.
47. Anything that holds a send back must say so: `send_campaign` and `GET /comms/limits` return `sending_now`, `deferred`, `next_batch_at`; the compose screen and a sent email show them.

**Daily product update (migration 353, v9.128.4)**

48. The 9am Melbourne "what's new" note is written by a model and posted with NO human review, so the code is the reviewer: forced tool, `product_blast.check_output` (blocklists, structural patterns, shape), fail closed on any error (no fallback to raw release notes), and a Stop switch that starts STOPPED and that the DDL never flips. A new leak class is a one-line addition to `TECH_TERMS` / `INTERNAL_TERMS`, and needs a check that a clean line of the same shape still passes.
49. Coverage is by VERSION, not date: `posted`/`skipped`/`blocked`/`retracted` cover their versions, `failed` does not (retry tomorrow). One `posted` row per Melbourne day (partial unique index). The release notes come from `dist/changelog.json` (`frontend/vite-plugins/emitChangelog.js`, served `no-cache`), because the backend image has no frontend source.
50. It rides the notification engine: event `product_update` (bell on, email off by default) raised per club by `product_blast.fan_out` and caught up by the scan source, so club, channel and person switches all apply. Take down deletes only the notifications it raised. Any suite that builds the notification tables must also apply `product_blast_ddl` or the catch-up source fails and rolls the scan back.
51. A rejected draft is retried with the reason (up to `MAX_ATTEMPTS`), never relaxed: only `check_output` decides what posts. A new limit belongs in `check_output` AND the prompt, or the model keeps tripping it.
52. A backfilled note (`backfilled` TRUE) is history only: every notification path (fan-out, scan catch-up, staff bell, the log) must filter `NOT backfilled`, whatever its date. APScheduler jobs are in memory, so a restart across 09:00 loses the run: `run_missed_today` (start-up and hourly) is what covers it, and it needs the one-per-day rows to know the day is done.

7a. Two PERSON rules sit beside the club-level `primary_admin` (v9.172.1): `is_club_admin` and `is_primary_club_admin` (yes/no, Directory scope only, in `DIR_YESNO_FIELDS`). They are an `EXISTS` over `users` + `club_memberships` matched to the contact by case-folded email (`_admin_person_clause`), so they follow a reassignment and are never stored as a tag. A user belongs to one club, so the match needs no club join; a contact with no email is not an admin. An admin whose contact is not filed on a club (rule 21a) still matches the admin rules but cannot match a club trial rule. Verifier: `verify_admin_person_segments.py` (27 checks; the previous engine fails 16 of them because it drops the unknown rule and returns everyone).

**Campaigns, the automated sequences (migration 418, v9.172.0)**

53. Naming: the UI says Campaigns, the code says `comms_sequences` (API `/club-admin/comms/sequences`, tables `comms_sequence*`), because `comms_campaigns` and `/comms/campaigns` are the Emails screen's single sends. Every send a campaign makes still writes a `comms_campaigns` ledger row (audience type `sequence`, one per sequence, step, template and cycle) and `comms_recipients` rows with provider message ids, so SES events, unsubscribe attribution and the contact's Email history work unchanged. `delete_campaign` refuses a `sequence` row.
54. Super admin acting as the outreach org only: every route depends on `require_super_outreach`, and the nav item is in `buildInternalNav` only. Opening it to clubs means replacing that one dependency and widening what `run_sequence` accepts. The unit of enrolment is a club (`club:<marketing_club_id>`) or a club-less contact; recipients are resolved live before each send and every candidate passes `comms_segments.sendable_where`.
55. A send is advance-before-send: the step advances and a `queued` event commits first, then the provider is called, then `sent` or `failed` is recorded. A `queued` event older than 30 minutes becomes `failed` ("interrupted") and is never retried, so a crash cannot double-send. A daily limit, a block or the console provider HOLDS the step (readable `hold_reason`), it does not skip it.
56. Trial-anchored steps (`trial_end`, `trial_end_after`) are computed live from `club_trial_window` on every tick and never stored, so an extension moves unsent emails. The step is due on the Perth date `offset` days before the end date, at the send time (the same calendar count as rule 17), and is skipped if the trial ends before that send time; a day that has already passed when a club joins is skipped with a reason. Segments and templates have deliberately no foreign keys from the sequence tables: a deleted segment fails closed (nobody enrolled, nothing sent) and activation names it.
57a. Recipient modes: `primary_admin`, `club_admins` (every `club_admin` account at the club, matched to its BetterCricket contact by email; one that is not on the contact list is named in the note, not dropped silently), `all_contacts`, `roles`, `segment_contacts`. The default zone is `Australia/Perth` (`comms_sequences.DEFAULT_TZ`, the DDL column default and the screen's `DEFAULT_TZ`); a stored campaign keeps the zone it was saved with. The screen is the crudShell master-detail (campaigns in the rail, the selected one in `DetailPane`, selection carried by the URL), not a list page.
57. Editing is draft or paused only; ending stops every enrolment, logs `cancelled`, and cannot be undone. A goal (`paid_module`: a Stripe subscription or an active Stripe or invoice `org_module_subscriptions` row; or a `segment`) is re-checked before every send and marks the enrolment `goal_reached`. Rolling "enrol only from now on" is a baseline table, and a baseline club that stops qualifying and returns counts as new.

## Traps and failure signatures

- `a[r.key] is not iterable`: `facetOptionsFrom` spread `opts[f.key]` for every `FACETS` key but `opts` was a hardcoded literal predating `role`. Throws for empty and `null` lists; `Cannot read properties of undefined (reading 'add')` once a contact has a role. Not the rows. Fix: rule 27. 
- Segment matches everyone: a dropped condition (unknown value, wrong case, directory rule in club scope; rules 2, 3). The join-less fields (`exported`, `emailed`, `opened`, `clicked`, `enquired`) once evaluated on a club's own contacts.
- Exclude drops hand-added contacts (rule 5). Primary-admin filter sweeps prospects (rule 7).
- Comms reaches 128 of 1,578: `sync_from_club` filtered `Player.status == "active"` (rules 11, 12). Club count stops at 5000 (rule 13).
- "0 days left", literal `{{trial_days_left}}`, expired off by one, open-ended trial dropped: rules 16 to 18.
- Club admin on the internal list with no club (`{{club}}` blank): registered before the club had a Directory row (rule 21a). Club admin never on the internal list: hook before commit, or no email at create (rules 21, 23). Dry-run backfill said "0 to add" because it queried contacts that do not exist yet; it must project rows it would create.
- Bell opens nothing (37). Certificate never re-announced (32, 33). Empty capability check for a volunteer coordinator (35). Notice period reset on save (31). MissingGreenlet (38). Stale HTML sent from Design mode (29). Fresh draft wiped (26).
- Campaigns: two migrations sharing revision 418 (check `origin/main` at merge). A `comms_limits` DB error swallowed without a rollback aborts the transaction under a send preflight (pre-existing; the verifier creates `platform_settings`). A segment row with no segment chosen reads as the default row and shadows the rows beneath it, so the form refuses it.
- Harness: a control run that crashes is not one (guard reads and imports so absence is REPORTED). A check comparing two widened sets cannot fail. Locators can match the sidebar nav, not the open panel. CSS-`uppercase` text reads transformed. `uncheck({ force: true })` throws. Lifespan-only tables (`member_membership_types`, `player_achievements`) are invisible to `create_all`.

## How to verify a change here

- `backend/verification/verify_notifications.py` (control must REPORT services absent; gate, opt-out and retired-threshold neutered fails those three) and `frontend/verification/verify_notifications_browser.mjs` (exact params on the wire: a toggle sends only its own field, personal opt-out goes to preferences never the rule endpoint, Check now emails nobody, bell opens).
- `backend/verification/verify_primary_admin_segment.py` (control: every naming rule matches the WHOLE audience; case folding reverted makes `"Won"` match all clubs), `verify_club_trial_segments.py` (SQL and Python day counts agree; controls: engine reverted, scope guard removed so `emailed` returns everyone), `verify_audience_clubs.py` (6001 contacts across 6000 clubs proves the cap does not apply; real JS `clubCount` run against Python), `verify_admin_contact_list.py` (dry run equals apply; controls: hooks reverted, create form reverted; reads the static SEGMENT, the retired `comms_lists` tables it once read made it fail from migration 304 on, and it applies `club_teaser_ddl` for `_send_vars`), `verify_trial_registration_contact.py` (the real `/trial` submit with the hook live and the CRM task run: club in the Directory or not, already a contact, opted out, no outreach org; control: original `crm.py` fails exactly the club-link check), `verify_admin_directory_contacts.py` (rule 23a; controls: first-name threshold lowered on BOTH index sides, opt-out check removed, `source='api'`). `verify_trial_registration_contact.py` also covers the registration's Directory contact (committee member by full name not duplicated, first name alone is, same address once, suppressed address flagged; control: original `engagement.py` fails the first and last).
- `frontend/verification/verify_comms_facets.mjs`: shipped functions lifted from the file; control shows `opts[f.key] is not iterable`.

- `backend/verification/verify_comms_sequences.py` (88 checks against real Postgres through the shipped engine and report functions; controls `VERIFY_CONTROL=sendable` and `goal` fail exactly the suppression and goal checks) and `frontend/verification/verify_comms_campaigns_browser.mjs` (exact bodies on the wire for create, save, activate `include_existing`, recipients `q` and `state`; a club admin does not get the screen; 390px). The browser run was not repeated against the previous commit because the screen did not exist there; the club-admin check is the present-versus-absent pair.

## Operator commands and scripts

- `python -m app.scripts.sync_admin_contact_list [<org-id-or-slug>] [--apply]`: backfill club admins onto the internal list. Dry run by default; no arg means whole platform.
- `python -m app.scripts.ensure_admin_directory_contacts [<org-id-or-slug>] [--email-only] [--apply]`: store each club admin as a Clubs Directory contact of their club where they are not one (rule 23a). Dry run by default, whole platform with no arg. Run `backfill_admin_mobiles` first so new contacts carry a mobile. Undo: `DELETE FROM marketing_club_contacts WHERE source = 'club_admin'`.

## Open follow-ups

- Campaigns: failed sends are not retried; there is no "onboarding complete" segment field (a variant can use any saved segment); a rolling campaign enrols a club once; a "contact" goal and a per-contact (rather than per-club) enrolment are not built. Opening Campaigns to clubs needs a club-scoped sender, quota and consent review first.
- A tier lift by a super admin does not trigger an immediate resume (waits for 00:15 UTC). `_run_send` has no overlap guard (a resume during a live send of the same campaign can double-send its `queued` rows).
- Nothing asserts a key added to `FACETS`, `MODE_FILTERS` or the engagement filter reaches every consumer (only `FACETS` covered).
- `admin_contact_list.ensure_segment` makes the "Super Admin User Contact List" with `rules: []`. A segment with no rules, no members and no included segments resolves to EVERYONE sendable (`comms_segments.resolve_contacts`), so if every admin were suppressed the segment would exist with no members and a send to it would reach the whole outreach audience. Not reachable today (a member is added in the same sync); worth a guard before anything else creates that segment empty.
- The public `/trial` form asks for first name and email only (v9.144.2, deliberate: it lost about 9 in 10 visitors at six fields). Mobile and surname are offered later on the dashboard, and saving them there does not copy the mobile onto the registrant's Directory contact.
- Nothing prunes old notifications (retention is a person's decision). No per-event digest frequency, SMS or push. `member_reminders` still emails the MEMBER about their own lapsing qualification (different audience). Reconcile does not refresh names on existing contacts (deliberate).
- `crm.trial_days_remaining_by_club` still negates its signed figure for the CRM expired badge (off-by-one from rule 17).

## Flags: conflicting, superseded or possibly obsolete guidance

- [FLAG-COMMS-1] Admin-contact rule cites "the Twenty pushes" for archived-club exclusion | Twenty CRM is retired (no `twenty` in `admin_contact_list.py`) | "Every club admin, on one internal list" (L16805-16911) | keep the rule, ignore the Twenty reference.
- [FLAG-COMMS-2] Old Notification Centre says "no dedicated notifications table", three endpoints | `routers/notifications.py` also has `/settings`, `/settings/events/{event_key}`, `/settings/preferences/{event_key}`, `/feed`, `/feed/read` (grep) from the 9.69.0 system | "Notification Centre (v7.7.3)" (L15738-15771) vs "A club decides what it is told about" (L2701-2886) | verify what the bell reads today before editing either.
- [FLAG-COMMS-3] "AFL silo untouched" | later work elsewhere mounts cricket routers on football | "A club decides..." (L2701-2886), "Every club admin..." (L16805-16911) | verify before assuming football is covered.
- [FLAG-COMMS-4] `FACETS` gained `role` in "migration 295's commit"; `PROJECT_RULES.md` cited as scope authority | migration numbers were renumbered often; the file was not opened | "A FACET LISTED IN THE KIT..." (L1577-1630), "A club's trial..." (L16980-17074) | verify both before relying on them.

## Section coverage

| Original section (heading, original CLAUDE.md line range) | Disposition | Where captured |
|---|---|---|
| A FACET LISTED IN THE KIT AND MISSING FROM ONE FUNCTION (v9.73.1) L1577-1630 | rules extracted | Rule 27, Traps 1, harness, Open 1, Flag 4 |
| A club decides what it is told about (migration 288, v9.69.0) L2701-2886 | rules extracted | Rules 30 to 38, 40, Traps, Open 2, Flags 2, 3 |
| &nbsp;&nbsp;Certificate stages, grade milestones and a test email (v9.89.0) | rules extracted | Rules 33, 36, 38 to 40 |
| One CRUD shape for Emails, Lists, Segments and Templates (v9.17.0) L8316-8369 | rules extracted | Rules 24 to 26 |
| BetterComms — HTML / Design / Preview editor (Jul 2026) L13844-13888 | rules extracted | Rules 28, 29 |
| Notification Centre (v7.7.3) L15738-15771 | rules extracted (partly superseded by the 9.69.0 section); its open follow-ups (`deep_sync_player`, alias-season redirects) are outside comms and stay in the archive | Rules 41, 42, Flag 2 |
| Naming a club or a contact outright (v9.58.3) L16616-16672 | rules extracted | Rules 5, 6 |
| Targeting the clubs nobody at the club ever ran (v9.58.0) L16673-16755 | rules extracted | Rules 3, 4, 7, 8 |
| &nbsp;&nbsp;Won, and anything but Won (v9.58.1) | rules extracted | Rule 8 |
| &nbsp;&nbsp;Vocabulary values matched case-insensitively (v9.58.2) | rules extracted | Rule 3 |
| How many clubs an audience reaches (v9.57.0) L16756-16804 | rules extracted | Rules 13, 14 |
| Every club admin, on one internal list (v9.56.0) L16805-16911 | rules extracted | Rules 19 to 22, Operator commands, Flag 1 |
| &nbsp;&nbsp;Add New User takes an email and mobile (v9.56.1) | rules extracted | Rule 23 |
| A club's trial, as an audience and as a number in the email (v9.55.0) L16980-17074 | rules extracted | Rules 1, 2, 15 to 18, Open 3 |
| Comms has no sync step: it reads the live Directory (v9.12.0) L17075-17125 | rules extracted | Rules 10 to 12 |
57b. Numeric segment rules offer at least, at most and equal to (`_compare` in `comms_segments`, the one place they are applied; the picker's `STAT_OPS`). Test fixtures for a live trial are pinned to a Perth DATE (`perth_day`), never offset from the current instant, or the expected figure changes with the hour the suite runs.
