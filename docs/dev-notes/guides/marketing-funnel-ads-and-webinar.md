# Guide: Marketing funnel, Meta ads reporting, webinar registration and self-serve attribution

**Read this before**:
- Touching `services/meta_ads.py`, `routers/meta_ads.py`, `meta_capi.py`, `SuperMetaAds.jsx`, campaign spend, cost per result, funnels, "counting since".
- Touching `/trial`, `/demo`, `SelfServeTrialModal`, `routers/public_self_serve.py`, `lib/visitor.js`, `metaPixel`, `ClubCTABar`, `lib/marketingPaths.js`.
- Touching the webinar: `services/webinar.py`, `streamyard.py`, `data/webinar.js`, `webinar_registrations`, reminders, `.ics`.
- Touching `wizard_club_lists.py`, Wizard Clubs page, `club_searched` / `club_prepared` beacons.
- Touching `usage_events`, `routers/usage.py`, `usePageView.js`, session duration, `page_exit`, visitor journeys.
- Symptoms: pixel on the wrong page or twice; inflated cost per signup; "Club selected" above "Started registering"; one visitor over several club rows; an uncounted registration.

**Archive** (verbatim, do not load whole): `docs/dev-notes/archive/marketing-funnel-ads-and-webinar.md`. Grep hints: `ClubCTABar`, `ONE PIXEL EVENT`, `ad_daily`, `CANNOT FIRE ON STREAMYARD`, `push_registration`, `Rediscover`, `search beacon`, `Wizard Clubs`, `public_self_serve`, `counting since`, `CAMPAIGN_PLANS`, `time_on_page_ms`.

**Related guides**: club directory / BetterComms (Rediscover, segments), billing and Stripe (trial checkout), CRM and sales workspace (reads `signup_attribution`), instructional videos (top-level slug lists).

## Standing rules

**Two products, one pixel event (v9.72.0, v9.72.1)**
1. `/trial` and `/demo` fire `CompleteRegistration` at dataset 1317878090534903; only `content_category` separates them: `self_serve_trial` (value 399 AUD) and `webinar` (no value). Never add a combined registrations total or one campaign-wide funnel.
2. Spend is split per stream from per-ad rows (`stream_totals`, `build_streams`), exact not apportioned. `campaign.cost_per_lead` now means the trial's own.
3. `stream_for_ad`: `AD_DESTINATIONS` first, then the ad NAME (`Ad_Webinar_*`). Never classify from the AD SET name.
4. `get_registration_count` reads `organisations` (trial only). The bug was the divisor, not the count; do not change the count.
5. `meta_capi.send_complete_registration_event` defaults are the trial's (value 399). Other callers (`public_webinar.py`) must name their own event.
6. Each stream also carries a figure since the last deliberate change (`stream_totals_since`, `level='ad_daily'`, `_last_change_date()`). Label all-time figures as all time.
7. Record deliberate changes in `CAMPAIGN_ANNOTATIONS` (`{date, label, detail}`); pacing never crosses one. A change on our side that leaves the campaign alone (the sign-up form, v9.144.3.1) carries `resets: False`: drawn on the chart, ignored by `_last_change_date()`, so spend and pacing keep their window.
8. Spend is settled, results are not. Pacing excludes only today; the 7-day attribution window applies to conversion insights only, so a since-cost inside it is a provisional ceiling: never alert off it.
9. A partial window withholds the cost and says why (`ad_daily` kept `CAMPAIGN_LENGTH_DAYS + 5`; short spend understates cost).
10. `get_registration_count_since` shares `_attribution_matches_campaign` with the lifetime count; the lifetime count is never windowed.
11. A signup with no timestamp (orgs have no `created_at`; use earliest `self_serve_idempotency_keys`) is `undated_trial_results`, never guessed. The manual leads adjustment is lifetime only.
12. `CAMPAIGN_UTM_*` is a SET per campaign. Unrecognised utm tags are dropped, so a missing entry reads as "new ads produced nothing". After any rename in `meta_ads.py` sweep every `ImportFrom` and `meta_ads.<attr>` in `app/`: a lazy import inside a function survives `py_compile` and `vite build`.
13. Untagged webinar registrations are reported beside cost per result, never absorbed (cost reads high, the safe direction).
14. Recharts drops a `ReferenceLine` wrapped in a Fragment (`chartMarkers()` returns an array); `ReferenceArea` draws a `<path>`.

**Meta Ads HQ reporting (migrations 200, 201)**
15. Funnel has a "Club selected" stage (`get_club_selected_count`: distinct Meta visitors who fired `club_prepared`), our count not Meta's.
16. `meta_ad_snapshots.updated_at` must be set on INSERT and `DO UPDATE` in `upsert_snapshot`.
17. Budget and length are per campaign: add to `CAMPAIGN_PLANS`; `_campaign_plan()` falls back to `CAMPAIGN_BUDGET_AUD` / `CAMPAIGN_LENGTH_DAYS`.
18. "Counting since" (`platform_settings.meta_ads_counting_since`) resets on-site funnel STAT counts and Meta insights (`_date_range_params()`), via `_SINCE_LOWER_BOUND` (only narrows). It NEVER windows the "Free trial registrations" KPI. Meta numbers come from stored snapshots: a change needs `run_snapshot()`.
19. Clubs selected / searched TABLES are NOT windowed by the cutoff (follow-up list); default 365 days, max 730.
20. The cutoff is seeded once (marker `meta_ads_counting_since_seeded`), so clearing it survives restarts.
21. Meta `campaign["leads"]` is Lead actions only (`_LEAD_ACTION_TYPES`); never sum `complete_registration` in.
22. `_attribution_matches_campaign` accepts `utm_content`, then `utm_campaign`, then a plain fb/ig/meta `utm_source` or `click_source`. Null attribution: use the KPI manual +/- with a note.
23. `/track-step` rate limit is keyed by `visitor_id` (IP only as fallback): IP keying starved beacons behind Facebook in-app proxies and CGNAT. Only `/search` needs an IP cap.

**Search beacons and Wizard Clubs (v9.23.0, v9.23.1, migration 251)**
24. A `club_searched` top match is what the engine ranked, not what the person wanted. The Wizard Clubs page collapses consecutive queries into a run (`_same_typing_run`, prefix either way, `_SEARCH_RUN_GAP` 30 min) and resolves to the clicked club, else the club matched by the LONGEST query. This is on that page ONLY, per direct instruction: `meta_ads.get_searched_clubs` stays raw. The resolver never writes back.
25. `result_count` on the beacon is NULL for older ones; regex-match before `::int`. `_query_identifies`: club name must START with the query, 4+ chars. `_query_is_ambiguous` demotes a query prefixing several surfaced clubs. Unresolved searches report as `search:<query>`, never a club; `_improve_guesses` upgrades only on exactly one confident club, drops on two. Query rows are never directory-matched or exported.
27. `merged_wizard_clubs` folds selected and searched on stripped lowercase name (`both`). Directory match: CA guid first (`club_prepared` captures it), name second.
28. "Emailed" is DERIVED (sent campaign audience `list_id`, `comms_recipients`, `comms_contacts.marketing_club_id`, `status='sent'`, lists this page made). Compare `list_id` as TEXT. `wizard_club_lists.list_id` has no FK on purpose.
29. Export follows Directory rules: never `excluded` or unsubscribed, linked to the directory club, existing address reused and not un-suppressed. Generic mailbox gets `first_name = "Committee Members"`. Browser sends club KEYS never emails.

**Self-serve public trial (v8.72.0, migration 161)**
30. `public_self_serve.py` re-registers internal handlers via `add_api_route`; hand-wraps status, verify-email, prepare, submit. The router 404s while `self_serve_registration_enabled` is off; `/trial` redirects to `/`.
31. Guardrails: per-IP `rate_limit.enforce`, honeypot `website` (non-empty gives fake success), min fill time (`form_started_at` under 4s gives 422), generic provider errors. OTP email is the gate; no CAPTCHA.
32. Submit mints the session cookie, returns `redirect: "/admin"`. `organisations.signup_source` (`self_serve_ad` / `self_serve_organic`) and `signup_attribution` JSONB are written best-effort AFTER commit. New tags go in `_ATTRIBUTION_KEYS` (`utm_term` was dropped until v9.71.1).
33. `prepare` fires a server Lead; `submit` fires CompleteRegistration (browser plus CAPI, one event id), GA4 `sign_up`. Modal prop is `publicMode`, not `public`.
34. `/club-admin/meta-ads/ad-signups` reads the CACHED `marketing_clubs.engagement_score`, never a live score.
35. Launch needs a real `email_provider` (default `console` never sends OTP) and the flag on.
35a. A registered club whose page is paused (`already_registered_paused` on the search result) opens the Request trial extension modal, not its page. A first request gets `TRIAL_EXTENSION_DAYS` (7) straight away via `extend_trial_for_org`, once per club (remembered by the row's `source = trial_extension_granted`); the club is resolved server-side, never from the browser's slug. Every request is saved, then emailed to `TRIAL_EXTENSION_NOTIFY`; a request that was not granted and could not be emailed is a 503, never a thank-you.
35b. A club whose free trial ended and never subscribed is NOT paused to the public (v9.142.3): its page 404s into the "Not on BetterCricket yet" screen, `/trial` search reports it unregistered and unpaused, and registration reuses its row. One test, `auth.modules.trial_lapsed` (mirrors `club_teaser_link.LAPSED_TRIAL_ORG_SQL`, plus `is_active` and the master switch). Switched off, cancelled, paused, paying and Stripe clubs stay 403 paused and registered. `_reclaimable_existing(lapsed_is_new=True)` is the gate; the extension request passes `False`, so rule 35a's grant is now direct-POST only. The not-found page's button goes to `/trial?club=<name>` and `/trial` seeds its search from `?club=`; the paused (403) page still goes to `/contact`. Suites: `verify_lapsed_trial_is_new.py` (43), `verify_club_not_found_cta_browser.mjs` (9).
35c. A lapsed club that registers again is flagged for a personal follow-up (v9.142.6), always: `returning_club_followup.capture_before` (before the registration changes the club) then the background `run` (after the CRM sync). It emails `STAFF_NOTIFY` and saves the same text as a note on the club's deal, and links a new person as point of contact. Carry ids across a rollback, not ORM objects. The earlier admin of a lapsed club may register again with their own email (`sst._returning_admin_user`: lapsed trial AND an admin of THAT club): no new User, no password asked or changed, trial restarts, NO session (the 4-digit email code is too weak to open an existing account), public route answers `redirect: "/login"`, key stores `user_id = None`. Everything else with an existing email stays refused. Suites: `verify_returning_club_followup.py` (34), `verify_returning_admin_reregister.py` (27), `verify_returning_admin_browser.mjs` (15).

35d. The trial's details step is first name and email only (v9.144.2). `sst._with_identity_defaults` fills a blank display name (name as typed) and username (`admin_identity.default_username`: the email itself, since login is by username; local part plus a number if that string is already someone's login) in BOTH `validate_admin` and `submit`; `_validate_admin_fields` passes `require_mobile=False, require_full_profile=False`. Super Admin New Club keeps the full rules. Last name and mobile are offered after sign-up by `ProfileNudge` on the dashboard (`GET/PATCH /club-admin/account/profile`, own user only, `ui_preferences.profile_nudge == "pending"` set at registration; save or close retires it). The verify step auto-sends once per email, auto-checks four digits (paste works: no `maxLength` on the box) and auto-advances. Suites: `verify_trial_two_field_signup.py` (29), `verify_trial_two_field_browser.mjs` (29).
35e. "Club selected" (`club_prepared`) also fires on /trial for clicks on registered clubs and before season-page previews, so it is NOT the number who saw the form. `signup_form_opened` ("Sign-up form opened", fired once when the details step shows) is; it is on all three step lists (`FUNNEL_STEPS`, `REGISTRATION_STEP_ORDER`, `usage._REG_STEP_ORDER`). Read drop-off from that row, not from Club selected.

**Club page call to action (v9.91.0, v9.92.1)**
36. The bar is for PROSPECTS only: a session from a Meta click (utm_source meta/facebook/fb/instagram/ig, medium paid_social, fbclid/igshid) or that passed `/trial`. Never a club's members or signed-in users. Dismiss minimises to a pill. The club shown is already registered, so copy sells the visitor's OWN club.
37. Read campaign params from the session (`visitor.rememberLandingParams()` in `main.jsx`, `bc:landingParams`), not the address bar. The bar must not draw on `/trial` or `/demo`. `lib/clubPath.publicClubSlug` is the one "is a club page" rule. CompleteRegistration fires only on `status === 'completed'`.
39. Wording follows the ad ("Check out your club", "Free · about a minute · no card" since the two-field form); `/trial` placeholder names no real club. The sign-up path never says "claim": buttons name what signing up gets ("See every season of <club>", "Sync every season of <club>"), since the season page is one season of public data (v9.144.3.3).

**Webinar registration (migration 296 on)**
40. A pixel cannot fire on a third-party domain: register on our page and RENDER success (a redirect races the beacon). Persist, then fire; never on load, click or validation failure.
41. Fire only when the server says `created` (fold on `(event_key, lower(email))`). A resubmission claims nothing; a broken backend still hands over the link and fires nothing. Campaign columns, phone and name halves are COALESCEd (fill, never overwrite).
42. `services/webinar.EVENT` and mirror `frontend/src/data/webinar.js` drive the page (suite asserts they agree). Past switch is the event's END; server `is_past` beats the local clock. `/demo` is resolved per request (`webinar.page_meta`, `webinarState`), not in `MARKETING_PAGES`.
43. Recording link is a setting (`webinar_recording_url`, `''` clears). `.ics` is an endpoint (CRLF, UTC). The StreamYard link is NOT in the JS bundle (`GET /public/webinar`; grep `frontend/dist`).
44. Phone is OPTIONAL (8 to 15 digits when typed), stored as typed, not `admin_identity.mobile_valid`.
45. First and last name are separate fields (migration 301). `name` stays authoritative; halves are stored only when BOTH given (`resolve_name`); a surname is never invented. `streamyard.resolve_push_name` is the one rule; stubs must CALL it.
46. Webinar registrations are not `club_onboarding_requests` and push no Hot lead to any CRM (per direct instruction).
47. `demo` and `trial` must be in all FOUR top-level-slug lists (`og_preview.RESERVED_ROOT_SEGMENTS`, `FaviconManager.RESERVED_ROOTS`, `SponsorFooter.RESERVED_ROOT_SEGMENTS`, `lib/marketingPaths.MARKETING_PATHS`) but only `OWN_NAV_PATHS` / `rendersOwnMarketingNav` behaviour (suppress club Navbar); `MARKETING_PATHS` also forces dark theme and shows `ClubCTABar`.
48. Reminder (migration 299): `send_reminders` window is `REMINDER_LEAD_HOURS` (3) before start to end, hourly via `webinar_upkeep`. Registrants inside the window are not reminded. `reminder_sent_at` is the CLAIM; a refusal hands it back with `reminder_error`. `POST /club-admin/super/webinar-reminders` refuses outside the window.
49. StreamYard push (migration 300): `push_registration` posts to `oa-api.streamyard.com/api/public/webinars/{id}/registrations`. Field ids are FETCHED (`_field_map`, 10 min cache), never hardcoded; broadcast id parsed from `EVENT.watch_url`. Idempotent on email, no overwrite; pushed rows skip before any request. A mononym is skipped with a recorded reason (blank surname is a 400). Best-effort, own session, never raises. `sync_streamyard` (hourly catch-up, `POST /club-admin/super/webinar-streamyard-sync`) reports `reasons`; "NOT SENT" shows the reason on the row.
50. Only the name is editable (`PATCH /super/webinar-registrations/{id}`); email is the fold and idempotency key.
51. Removing StreamYard's second form is their registration toggle, not code (CORS refuses our origin; registration binds to the creating session; reminder `?token=` is not the registration id). Turning it off loses their registrant list and attendee report.

**Club Directory Rediscover (misfiled here, see Flags)**
52. A disabled button must say why: one reason string drives disable, tooltip and note. Gate on the `paused` BOOLEAN (operator Stop), not `state == 'paused'` (runner break).
53. Stop means the UNATTENDED crawler. `discover_clubs(should_stop=...)` defaults to `is_crawl_paused`; only `rediscover_all` passes its own cancel (`POST /rediscover/stop`, cleared at run start). A halted run reports `stopped: True`; `{"skipped": "stopped"}` is not a finished run. Server reports `stale` (12 h) so screen and POST agree.
54. `enrich_associations` refreshes stale ones (`marketing_clubs.associations_fetched_at`, migration 298, stamped only on SUCCESS), never-fetched first; `frontier_remaining` stays never-fetched only. An empty refresh clears `association_name`/`association_guid`.

**Usage tracking (migration 165)**
55. Dwell is a `page_exit` event (`usePageView.js`: `sendBeacon` on `pagehide`, `visibilitychange` hidden, route change) writing `usage_events.time_on_page_ms` via `POST /usage/event/exit`, clamped 24 h. Sessions are computed on read (`page_view`s on a gap of 30 min or more); duration is first to last PLUS the final page's dwell (else bounces read 0).
56. `GET /club-admin/usage/journey?visitor_id=` is the only per-visitor view. `comms._apply_utm` checks each UTM key independently; `usePageView` sends the CURRENT URL's UTM (`visitor.getCurrentUtm()`) over first-touch.

**HQ headline strip (v9.142.5)**
57. The strip is `computeKpis` in `pages/admin/metaAdsKpi.js`. Revenue is PAID CLUBS (`converted_to_paid` rows of `/ad-signups`) times the trial stream's `unit_value_aud`; ROAS is that over the TRIAL stream's spend. Never read `stream.roas` for it: the service's figure is signups times 399, which counts every unpaid trial as revenue.
58. When any attributed signup pre-dates `counting_since`, cost per trial and ROAS are withheld with the reason (spend is narrowed by the cutoff, the registration count never is, so the quotient would read too good). Converted is "unknown", not 0, until `/ad-signups` loads.
59. A new ad needs its `utm_content` in `AD_DESTINATIONS` (BC_AU_Trial_CBO_Sep2026 has its own, listed in `docs/meta-ad-campaign-self-serve.md` 4b; its tag is the campaign name, never the old Sep tags, so a restart counts from zero). Without one its spend files under "(untagged)" in `get_creative_performance` and its signups under the tag in its URL, so per-ad Converted and ROAS cannot be read; the creative table names such ads. A campaign that reuses another's tags is excluded by `_attribution_matches_campaign` until its id is in `CAMPAIGN_UTM_CAMPAIGNS`.
60. An ad's website URL is the BARE page; tags go only in Ads Manager's URL parameters. `visitor.js` reads the FIRST value of a repeated tag (`URLSearchParams.get`) and Meta appends after the existing query, so tags in both places make the old ones win. The registration also carries the visitor's FIRST-touch record (`bs_attr`, never expires, never overwritten by a later signal), so a prospect who clicked any earlier ad registers under the old tags. Proof: `frontend/verification/verify_ad_attribution_capture_browser.mjs` then `backend/verification/verify_meta_ads_new_tags_e2e.py`.
61. A page-post ad's destination is not in the Meta API (`link_url` is empty). Read it from the ad preview: `ads_get_ad_preview`, fetch the iframe, take the `l.facebook.com/l.php?u=` target. The preview merges the website URL with URL parameters, so it cannot tell which field a tag is in.
62. The club list (who typed a club in, one row per club, furthest stage reached: searched only, selected, reached terms, completed) stays visible on first load: stacked, never behind a tab or a toggle, and an empty or failed list says so. It is `ClubsPanel`, merged by `metaAdsClubs.mergeClubs`; `verify_meta_ads_kpi_browser.mjs` asserts it.
63. A campaign restarted under the same Meta id gets an entry in `CAMPAIGN_COUNTS_FROM`: only registrations, webinar registrations and manual adjustments dated on or after it count, an undated one is left out and reported, and Meta's window and the funnel start at `_window_start()` (the later of that and counting-since). Registrations are decided only in `attributed_registrations`. Renaming a campaign in Meta does not change its id and does nothing here. Rule 18 still holds for the manual setting.
64. The funnel, the club list and the traffic card take a `scope`: `campaign` filters visitors with `_campaign_visitor_exists` and starts no earlier than the restart date; `all` is every source. The API defaults to `campaign` but the page always sends its own choice and OPENS on `all` for 7 days (as the page did before, minus the year-long list); the campaign view shows what it left out (`outside_campaign`). One page toolbar (period, scope) drives all three. Anything new that reads `usage_events` on this page takes `scope` and `days`, or it silently becomes overall numbers again.
65. Meta's lead count is the aggregate `lead`, never added to `offsite_conversion.fb_pixel_lead` or `onsite_conversion.lead_grouped` (they are its components). Meta's Lead and our `club_prepared` are one moment, so the funnel shows Lead as a note on Club selected, not a stage. `run_snapshot` deletes today's ad rows Meta did not return, so an ad with no delivery in the window keeps no earlier lifetime row.
66. "Where from" is `classify_origin` (email, meta, google, ai, social, referral, campaign_other, direct) over UTMs, ad click id, `utm_id` and referrer. It answers a different question from `_attribution_matches_campaign` ("is this the selected campaign's?"): a club can be Meta and not this campaign's. `utm_id` is not stored on a registration, so it is read from `landing_path`. Direct is where evidence runs out. `utm_id` is on BOTH our outreach email (the club's code) and Meta ads (the campaign id, or a club code on the teaser ad pack), so it never decides email alone: an explicit `utm_source=meta` or `paid_social` medium is checked first, then email, then click ids (an in-app browser adds `fbclid` to our email links). `registrations_excluded.other_traffic` is what finished since a restart from outside the campaign; it is deliberately not in the trial count or cost per trial.
66a. Each stream carries `funnel` (impressions to result, kept for older payloads), `conversion_funnel` (link clicks to result, "of clicks") and `reach_funnel` (impressions to landing page views). The page shows the last two when present. Do not measure on-site steps against impressions again: they all read as 0.0%.
66b. "Is this registration the campaign's" is `registration_in_campaign(attribution, org_id, campaign_visit_touches(db))`, never `_attribution_matches_campaign` alone: stored attribution is first touch only. A visit match is a page view in campaign (`_event_in_campaign`) by the registering visitor (`conversion` event, `org_id`) or a visitor who picked that club (`club_prepared`, by name), up to the registration time; a stored email origin stays email. Creatives credit `campaign_tags` (the visit's tags when matched by visit).
67. A club's season page (`/preview/<token>`) opened with no /trial search is a lead (v9.146.1). `get_season_page_clubs` reads the page's own `teaser` `view`/`claim_go` beacon (club in `metadata.marketing_club_id`), so it covers history; it is its own list (`/season-page-clubs`), merged in `metaAdsClubs.mergeClubs` as stage `viewed` (above searched, below selected). It leaves out live customers (`club_teaser_link.LIVE_CUSTOMER_SQL`) and any visitor id a super admin signed in on. `get_selected_clubs` is untouched because the Wizard Clubs page shares it. The Usage feed's 🎯 badge is the session's sticky `utm_id` (an outreach link), not a /trial visit, and Direct means no `utm_source`, click id or referrer.
68. Trial Summary (Better HQ, Reporting, `services/trial_summary.py`, v9.146.1) lists clubs with a `signup_source` or any `trial_started_at`. Module status comes from `account_plan_status` only, "ending soon" is `trial_lifecycle.TRIAL_ENDING_SOON_DAYS`, the contact falls back as the trials-ending-soon CSV does. The sign-up date is the registration key, else first trial start, else first module row, and says which. Activity is signed-in page views by the club's members who are not super admins (a user has one membership, `uq_membership_one_per_user`).
68a. Trial Summary sorts live in `frontend/src/lib/trialSummarySort.js` (pure: `SORT_COLUMNS`, `nextSort`, `sortClubs`, `DEFAULT_SORT`; the screen and `verify_trial_summary_browser.mjs` use the same code). There is no Sort dropdown: the Club, Signed up, Trial ends and Activity headings are buttons (`SortHeader`, `data-testid="trial-sort-<col>"`, `data-sort-dir`, `aria-sort`); a click on a new column sorts ascending, a second click reverses it, and the page opens on Trial ends descending. A column sorts by what it SHOWS: Trial ends is `trial_ends_at` for a running trial (on trial, or paying with an add-on trial) and `trial_ended_at` for an ended one, in ONE run of dates; Activity is active days then page views. A club with nothing to sort on (no date) is always last, in either direction. Never leave a group on one shared placeholder key: the server sends newest sign-up first and ties keep that order, which is how an ended trial once sorted by sign-up date. Ties fall back to club name (a Club sort falls back to newest sign-up).

## Traps and failure signatures

- Wrong webinar state on a bad-clock device: server `is_past` wins. Recording advertised pre-event: hardcoded title/`og:title` (crawlers skip `usePageMeta`).
- Two logo lockups on `/demo` or `/trial`: four-lists trap (rule 47). Inflated cost per signup: divisor included the other stream (rule 2). Chart marker missing, no error: Fragment (rule 14).
- Phantom club rows ("Warn" as "Warners Bay"): rule 24. "More selected than searched": rules 19, 23. "Last updated" stuck: rule 16. StreamYard "0 pushed, 2 skipped": mononyms, not a fault.
- Harness: `addInitScript` cannot stub `gtag` (read `window.dataLayer`); `networkidle` never settles; `click({force:true})` on a disabled button hangs; CSS-`uppercase` reads transformed; `.every()` on an empty array is vacuous.

## How to verify a change here

- Backend: `backend/verification/verify_meta_ads_campaign_scope.py` (campaign scope, period and the lists), `verify_meta_ads_snapshot_fixes.py` (stale rows, lead total, funnel, headline), `verify_meta_ads_club_origin.py` (where each club came from), `backend/verification/verify_meta_ads_new_campaign.py` (pure functions, no database; tags, plan and the 10 Nov marker for the new campaign). Real Postgres, shipped route bodies: `backend/verification/verify_meta_ads_streams.py` (control with feature absent REPORTS missing parts; neutered window and guards: since-spend reads lifetime, partial window prints a cost), `verify_webinar.py` (DDL three times, mirror agreement, resubmission and bot guards, reminder edges, name halves), `verify_streamyard_skip_reporting.py`.
- Season page leads and Trial Summary: `backend/verification/verify_meta_ads_season_page_clubs.py` (15), `verify_trial_summary.py` (27), the browser suite now 47 (18 fail against the previous build), `frontend/verification/verify_trial_summary_browser.mjs` (29); the Meta Ads browser suite now has 122 checks.
- Browser: `frontend/verification/verify_meta_ads_kpi_browser.mjs` (the strip, Converted and ROAS, Paid? badge, tabs; 55 checks, the control on the previous page fails 46 with no crash), `frontend/verification/verify_meta_ads_streams_browser.mjs`, `verify_webinar_browser.mjs`, `verify_club_cta_browser.mjs`. Meta Events Manager Test Events is NOT covered.
- Never call live StreamYard in a suite (no public DELETE); stub `push_registration`. Earlier probes left four test registrations (`bc-it-a@` and similar) to delete by hand.
- Control runs must REPORT, not crash: `.get`, presence-safe helpers (`textOf()`, `seen()`, `reachedSuccess()`), gate whole blocks. Diff PASS lists of run and control (`comm -12`) to find checks that cannot fail.

## Operator commands and scripts

- No standing scripts here (engagement scripts belong to the CRM guide). After changing `CAMPAIGN_UTM_*` or `AD_DESTINATIONS`, press Refresh now (`run_snapshot`).
- Account-side (not code): verify the domain in Business Manager; `CompleteRegistration` in Aggregated Event Measurement priority; ad `conversion_domain`; StreamYard registration toggle; `webinar_recording_url` after the event; SPF/DKIM/DMARC and a real `email_provider`; `self_serve_registration_enabled` at launch.

## Open follow-ups

- Whole-campaign period: the wizard funnel caps at 90 days and the traffic card at 365 (the lists go to 730), whatever the toggle asks. A Terms-step acknowledgement with no campaign beacon cannot be placed in a campaign, so campaign scope counts it as outside the campaign (`outside_campaign`).
- Meta's own `content_category` breakdown is unread, so Meta-reported conversions cannot be split by product.
- `CAMPAIGN_PLANS` is one budget per campaign, not per stream.
- No attended/no-show record; a second webinar means editing both `EVENT` copies (`event_key` exists).
- Untested: StreamYard "Already registered? Join here" for pushed registrants; pushes once registration is off.
- Full webinar gate (withhold `watch_url` until register POST) not built: conflicts with "a broken backend still hands over the link".

## Flags: conflicting, superseded or possibly obsolete guidance

- [FLAG-MKT-1] Archive says `CAMPAIGN_UTM_NAMES` became a set | code now `CAMPAIGN_UTM_CAMPAIGNS` (`meta_ads.py:190`, used by `sales_workspace.py:718`) | ONE CAMPAIGN, TWO PRODUCTS (L789-994) | keep rule, use new name.
- [FLAG-MKT-2] Archive names `_META_VISITOR_SUBQUERY` (and `_PLAIN`) | code has `_META_VISITOR_EXISTS = _meta_visitor_exists(_SINCE_LOWER_BOUND)` | L15458-15509 | verify names.
- [FLAG-MKT-3] Phone "REQUIRED" then optional; StreamYard link "in the JS bundle" then removed | both reversed in v9.71.3; `EVENT.watch_url` is server side (`webinar.py:73`) | webinar section (L1827-2032) | rules 43, 44 are current.
- [FLAG-MKT-5] Two sub-notes carry v9.71.5 and 300 says v9.71.6 | labels collided at merge | L2179-2582 | trust migration numbers (296, 298 to 301), not versions.
- [FLAG-MKT-6] v9.71.4, migration 298 gate and association refresh are Club Directory rules nested under the webinar section | not webinar code | L2117-2281 | move to the club directory guide (kept as rules 52 to 54).
- [FLAG-MKT-7] Wizard Clubs v9.23.0 searched table versus v9.23.1 | later changes it (`resolved_searched_clubs`) | L7437-7573 | later wins, read both.
- [FLAG-MKT-8] Self-serve says Twenty must be configured for the Hot-100 Lead | Twenty retired in v9.71.0 | L15249-15329 | verify `push_self_serve_registration`.
- [FLAG-MKT-9] Suites cited for wizard clubs, search beacon, self-serve, usage | none found in `backend/verification` or `frontend/verification` | L7437-7573, L15249-15559 | verify or retire.
- [FLAG-MKT-10] Webinar date (Mon 21 Sep 2026) is a hardcoded constant | today is 30 Sep 2026 | webinar section | verify `EVENT` and `webinar_recording_url`.

## Section coverage

| Original section (heading, original CLAUDE.md line range) | Disposition | Where captured |
|---|---|---|
| The club page a prospect searched their way to asks them to start (v9.91.0), L399-453 | rules extracted | Rules 36 to 39 |
| ONE CAMPAIGN, TWO PRODUCTS, ONE PIXEL EVENT (v9.72.0), L789-994 | rules extracted | Rules 1 to 5, 12 to 14; Flag 1 |
| sub: The trial's cost was still a lifetime average (v9.72.1), L907-994 | rules extracted | Rules 6 to 11 |
| THE CONVERSION CANNOT FIRE ON STREAMYARD'S DOMAIN (migration 296, v9.71.1), L1827-2582 | rules extracted | Rules 40 to 47; Flags 3, 4, 10 |
| sub: What a review of the live page found (v9.71.3), L2032-2116 | rules extracted | Rules 42 to 44, 47; Traps |
| sub: A disabled button that does not say why reads as broken (v9.71.4), L2117-2178 | rules extracted (misfiled, Club Directory) | Rule 52; Flag 6 |
| sub: And then the gate itself was wrong (migration 298, v9.71.5), L2179-2280 | rules extracted (misfiled, Club Directory) | Rules 53, 54; Flags 5, 6 |
| sub: One form, two lists: pushing the registrant into StreamYard (migration 300, v9.71.6), L2281-2382 | rules extracted | Rules 49, 51; Verify |
| sub: A skip that does not say why reads as a broken button (v9.73.2), L2383-2435 | rules extracted | Rules 49, 50 |
| sub: The form asked for one name where theirs needs two (migration 301, v9.73.3), L2436-2498 | rules extracted | Rule 45 |
| sub: The second form is StreamYard's, and the reminder that replaces it (migration 299, v9.71.5), L2499-2582 | rules extracted | Rules 48, 51; Flag 5 |
| A search beacon's top match is NOT the club they wanted (v9.23.1), L7437-7506 | rules extracted | Rules 24, 25; Flag 7 |
| Clubs Searched or Selected in the Wizard (migration 251, v9.23.0), L7507-7573 | rules extracted | Rules 27 to 29; Flag 7 |
| Public self-serve trial signup + ad attribution (v8.72.0), L15249-15329 | rules extracted | Rules 30 to 35; Flags 8, 9 |
| Meta Ads HQ, Club Selected stage, stale "last updated", undercounted registrations, per-campaign pacing (migration 200), L15330-15509 | rules extracted | Rules 15 to 17 |
| sub: Counting-since cutoff + broader registration matching (migration 201), L15386-15457 | rules extracted | Rules 18, 20, 22; Flag 2 |
| sub: The cutoff over-applied to the lead tables, conflated Meta "leads", shared-IP rate-limit bug, L15458-15509 | rules extracted | Rules 19, 21, 23 |
| Usage tracking, session duration, time on page, visitor journeys (migration 165, v8.75.0), L15510-15559 | rules extracted | Rules 55, 56 |
