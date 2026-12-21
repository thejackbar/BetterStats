# Archive: marketing-funnel-ads-and-webinar

Verbatim history moved out of `CLAUDE.md` on 2026-09-30. NOT loaded into context automatically.
Scope: Meta ads reporting, trial and demo landing pages, webinar registration and StreamYard, usage tracking, wizard clubs.
Read the distilled rules first: `docs/dev-notes/guides/marketing-funnel-ads-and-webinar.md`. Open this file only when you need the full reasoning, measurements or history behind a rule, and search it (grep) rather than reading it whole.
Sections are in their original relative order. The `BEGIN`/`END` comments carry the line range in the untouched copy `CLAUDE.original-2026-09-30.md`.

<!-- BEGIN original CLAUDE.md L399-453 -->
## The club page a prospect searched their way to asks them to start (v9.91.0, Sep 2026)

Reported as the paid funnel's biggest leak: ad -> /trial -> search -> a club's
dashboard -> nothing to press but ADMIN.

- **THE CLUB ON THAT DASHBOARD IS ALREADY ON BETTERCRICKET, and that decided
  the copy.** `/trial` only navigates to a club's page when the search result
  is `already_registered`, and `/public/self-serve/prepare` and `/submit` both
  409 that club. So the bar can never offer to set up the club on screen: it
  names it ("This is X's real history on BetterCricket") and sells the
  visitor's OWN club, and the wizard opens on a blank search. The animated
  placeholder on `/trial` suggests typing "Applecross", which is one way a
  prospect ends up on somebody else's club.
- **PROSPECTS ONLY, NEVER A CLUB'S OWN MEMBERS AND NEVER ANYONE SIGNED IN.**
  A prospect is a session that arrived from a Meta click (utm_source
  meta/facebook/fb/instagram/ig, utm_medium paid_social, or an fbclid/igshid)
  or that passed through `/trial`. A paying club's public site must not pitch
  its own members. Dismissing it minimises to a Start free pill rather than
  hiding it.
- **THE CAMPAIGN PARAMS ARE READ OFF THE SESSION, NOT THE ADDRESS BAR.**
  `visitor.rememberLandingParams()` runs in `main.jsx` before first render and
  keeps the landing URL's utm_* and click ids in sessionStorage
  (`bc:landingParams`). The old `isPaidVisitor` read `window.location.search`,
  which is empty once the search has navigated client-side.
  `metaPixel.buildFbcFromFbclid` falls back to that fbclid, stamped with the
  click's own time, when the pixel has not set `_fbc`. The submit payload's
  `attribution` was already first-touch from localStorage.
- **THE BAR NO LONGER DRAWS ON /trial OR /demo**, which it had been doing for
  paid traffic: `isPaidVisitor()` ran for any non-marketing path. Both pages
  carry their own call to action.
- **`lib/clubPath.publicClubSlug` is the one "is this a club page" rule**,
  shared with FaviconManager, and gained the sections it had missed
  (fixtures, lineups, premierships, honour-board).
- **CompleteRegistration is unchanged and still fires only on
  `status === 'completed'`**, `content_category: 'self_serve_trial'`, one
  event id shared with the server's CAPI copy.
- **Driven in Chromium** (`frontend/verification/verify_club_cta_browser.mjs`,
  34 checks: the whole funnel with a real client-side hop, the bar naming the
  club and inside the viewport at 1440 and 390, no pixel event on the click,
  CompleteRegistration once on success and not on a failed submit, the UTMs,
  fbclid and fbc on the submit payload after the hops, a direct visitor and a
  signed-in one seeing nothing, the pill persisting) **with a control run**: 11
  fail against the previous commit and it reports rather than crashing.
- **THE WORDING FOLLOWS THE AD (v9.92.1).** The bar's button, the pill and
  the /trial new-club modal read "Check out your club" and "Free · about 3
  minutes · no card", the ad's own words; the 14-day trial framing is off the
  bar because the ad never makes it. The /trial placeholder names NO real
  club: "e.g. Applecross Cricket Club" sent prospects to type a registered
  club and land on somebody else's page. Keep the bar in step with the ad when
  the creative changes. Suite is 41 checks; the control fails the 8 new ones.
- **NOT VERIFIED IN META EVENTS MANAGER.** Test Events needs a real
  registration on the live site, which creates a real club. The browser suite
  records what `fbq` is called with; Events Manager is the one place left to
  look.

<!-- END original CLAUDE.md L399-453 -->
<!-- BEGIN original CLAUDE.md L789-994 -->
## ONE CAMPAIGN, TWO PRODUCTS, ONE PIXEL EVENT (v9.72.0, Sep 2026)

The Meta ad account was restructured 8-9 Sep 2026 and `BC_AU_Trials_CBO_Aug2026`
now runs a webinar ad beside the trial ads. Asked for as "update the page for
the two new ads"; the brief's own framing is the important half: *"registrations
is no longer a single number, and any reporting that treats it as one is now
silently wrong."*

- **BOTH LANDING PAGES FIRE THE SAME PIXEL EVENT ON THE SAME DATASET, AND ONLY
  A PARAMETER SEPARATES THEM.** `/trial` and `/demo` each send
  `CompleteRegistration` to 1317878090534903, told apart by `content_category`
  alone — `self_serve_trial` (value 399 AUD) and `webinar` (no value). A trial
  signup is a prospective paying club; a webinar registration is somebody who
  watched a form. Every cost-per-result figure that adds them describes neither.
- **THE PAGE WAS NEVER DOUBLE-COUNTING, AND ESTABLISHING THAT FIRST IS WHAT
  STOPPED THIS BEING FIXED THE WRONG WAY.** `get_registration_count` reads
  `organisations`, so it has only ever counted trial signups. The bug was the
  DIVISOR: `cost_per_lead` was whole-campaign spend over trial signups, so the
  trial was charged with the webinar's spend from the moment both ran together.
  On the brief's own lifetime figures that is **A$46.84 against a true
  A$43.90** — and it widens with every dollar the webinar spends.
- **SO SPEND IS SPLIT PER STREAM FROM THE PER-AD ROWS.** Ad level is the finest
  split Meta gives us and the two streams are cleanly separable there, so this
  is exact rather than apportioned. `stream_totals` / `build_streams` are the
  one definition; `campaign.cost_per_lead` is kept under its old name and now
  means the trial's own.
- **`stream_for_ad` FALLS BACK TO THE AD'S NAME, and that is the half that
  keeps working.** `AD_DESTINATIONS` is exact where we can be, never the gate —
  a creative added in Ads Manager tomorrow is classified by its name
  (`Ad_Webinar_*`) with no code change. **Never from the AD SET name**:
  `AS_Cold_Broad_AU_LPV` is now wrong about both "broad" and "LPV".
- **`CAMPAIGN_UTM_NAMES` HAD TO BECOME A SET PER CAMPAIGN, AND A SINGLE VALUE
  WOULD HAVE FAILED CLOSED.** One campaign now carries two destination
  taxonomies (`webinar_21sep2026`, `trial_evergreen_sep2026`), neither of them
  the Ads Manager name the old convention assumed. Unrecognised tags are
  DROPPED, so every registration through the new ads would have read as
  belonging to no campaign — which shows up as "the new ads produced nothing"
  rather than as a bug.
- **A LAZY IMPORT OF THE RENAMED CONSTANT SURVIVED `py_compile` AND
  `vite build`.** `sales_workspace._ad_click_history` does
  `from app.services.meta_ads import ... CAMPAIGN_UTM_NAMES` INSIDE a function
  body — the exact trap the Twenty-retirement note above records. Found by a
  sweep that walks every `ImportFrom` and `meta_ads.<attr>` in `app/` and asks
  whether the name still exists; worth re-running on any rename here. Worse
  than an ImportError, it would then have read `.values()` of a set-valued map
  and marked genuine ad traffic "unrecognised campaign".
- **THE PHANTOM VALUE WAS BEING CREATED AT SOURCE, NOT JUST IN THE REPORT.**
  `meta_capi.send_complete_registration_event` hardcoded the trial's
  `content_category` and `value=399`, and `public_webinar.py` took those
  defaults — so every webinar registration reached Meta server-side labelled a
  trial signup carrying A$399, and the deduped conversion's two halves
  contradicted each other. The caller names its own event now; the defaults
  stay the trial's only because it was the first caller.
- **THE SINGLE CAMPAIGN-WIDE FUNNEL WAS REMOVED, NOT RELABELLED.** It put
  campaign-wide impressions above a bottom row counting trial signups only, so
  the drop at the end read as a conversion collapse when it was two products in
  one column. `compute_stream_funnel` builds one per stream; the webinar's has
  no "Club selected" step because there is no wizard on `/demo`.
- **THE UNTAGGED WEBINAR REGISTRATIONS ARE REPORTED, NEVER ABSORBED.** The ad's
  primary text carries a plain link with no UTMs (it had to match a line on the
  artwork), so some genuinely ad-driven registrations are indistinguishable
  from organic. Cost per result is computed on the attributed count alone —
  which reads HIGH, the safe direction — with the shortfall named beside it.
- **SPEND IS NOT SUBJECT TO THE 7-DAY ATTRIBUTION WINDOW, and the first cut had
  that wrong.** Meta credits a CONVERSION to the click date and back-fills for
  seven days; money spent on a day is settled that day. Gating budget pacing on
  the attribution window made it unanswerable for a week after every change —
  the two conditions are contradictory the day a change lands. Pacing excludes
  only today (a part-day); the provisional guard applies to the conversion
  insights it genuinely bites on.
- **PACING IS MEASURED FROM THE LAST DELIBERATE CHANGE, NEVER ACROSS IT.**
  `CAMPAIGN_ANNOTATIONS` is a per-campaign list of `{date, label, detail}` —
  add a row rather than reasoning about a discontinuity somewhere else. One day
  after a change there are not two settled days to pace off and the insight
  correctly says nothing; that is not a bug, and a test expecting otherwise was
  the wrong expectation.
- **A REFERENCE LINE WRAPPED IN A FRAGMENT IS SILENTLY DROPPED BY RECHARTS.**
  It finds `ReferenceLine`/`ReferenceArea` by walking `React.Children` and
  reading each child's `type`; React.Children flattens an ARRAY but treats a
  Fragment as one opaque child. The chart renders perfectly, with no error, and
  simply has no marker on it. `chartMarkers()` returns an array. **Found by the
  browser suite reporting zero markers against code that reads as though it
  draws them.**
- **AND RECHARTS DRAWS A `ReferenceArea` AS A `<path>`, NOT A `<rect>`** — the
  first cut of that check selected `svg rect` and reported zero against code
  that was drawing the band correctly. It measures the real element AND its
  width now: a band collapsed to nothing would pass a bare presence check.
- **Verified against a real Postgres**
  (`backend/verification/verify_meta_ads_streams.py`, 43 checks through the
  shipped service: an unmapped ad classified by name, both new taxonomies
  recognised and an EDM's still refused, each stream's cost per result from its
  own spend, the pre-split figure shown to be higher, only the trial carrying
  value, the untagged registrations counted apart, a creative keeping its two
  result counts separate, nothing dividing by zero on an ad that never spent,
  pacing reading the post-change rate rather than the pre-change one or a
  blend, and a zero-result stream NOT reported as failing while it settles)
  **with a control run** that names all ten missing parts rather than dying on
  the first ImportError.
- **Driven in Chromium** (`verify_meta_ads_streams_browser.mjs`, 41: two stream
  cards with two different costs per result, no combined total anywhere, the
  webinar card saying it carries no value, two funnels, the change marker on
  every chart, the shaded band measured as covering the trailing half of the
  window, the creative table, and an ad that has not gone live yet breaking
  nothing) **with a control run**: 32 of the 41 fail against the previous
  commit, and the nine that pass in both are don't-regress guards (no NaN, no
  page errors, no overflow) rather than checks that should have caught it.
- **FIVE CHECKS COULD NOT HAVE FAILED AS FIRST WRITTEN, and the control run is
  what found them.** Three compared against labels the page renders CSS-
  `uppercase`, which `innerText` returns transformed — the trap this file
  already records, hit three times in one suite. One matched an insight's prose
  rather than the funnel it claimed to read. Two used `.every()` on an array
  that is empty in the control, which is vacuously true.
- **VERIFIED AGAINST THE LIVE AD ACCOUNT for structure, not for figures.** The
  Meta MCP tools confirm the account id, all six ads and their names; they
  return entity ids and names only, no spend or conversion metrics, so the
  numeric totals were NOT independently tied to Ads Manager here. The app's own
  backend holds the token and queries the Graph API directly.
### The trial's cost was still a lifetime average, so the two were never comparable (v9.72.1)

Asked for straight after: "can we split the spend and the costs off from the
old ones and get new numbers for webinar and trial ones?"

- **SPLITTING THE SPEND PER STREAM WAS ONLY HALF OF IT, and the half that was
  left is why the two figures still could not be read against each other.**
  `stream_totals` sums the `level='ad'` snapshot rows, which are LIFETIME
  (`fetch_per_ad` sends `date_preset: maximum`). So the trial's cost per signup
  is an average over the campaign that ran BEFORE the 8 Sep restructure —
  A$50/day, broad targeting, all placements, Instagram on — while the webinar
  has no pre-change history at all. **Comparing them compares two different
  campaigns**, and the brief's own question ("what are we spending per trial
  signup NOW") was unanswerable from the page.
- **SO EACH STREAM CARRIES A SECOND FIGURE, MEASURED FROM THE LAST DELIBERATE
  CHANGE.** `stream_totals_since` sums the TRUE daily per-ad rows
  (`level='ad_daily'`) on or after `_last_change_date()`, and the results behind
  it are windowed too — both streams over the same stretch of calendar or the
  pair means nothing. Lifetime is kept: it is the real money spent.
- **THE COUNTING-SINCE CUTOFF IS NOT THIS, and reaching for it would have been
  the wrong fix.** That is a super-admin setting which resets EVERY figure on
  the page, and it deliberately never windows `get_registration_count` — a
  genuine registration always counts, however long ago. This is per stream, per
  card, automatic, and derived from the annotation that already exists.
- **THE ALL-TIME FIGURES NOW SAY THEY ARE ALL TIME.** Left unlabelled beside a
  since-the-change one, the bigger number reads as the current cost — which is
  the same misreading in a new place.
- **A PARTIAL WINDOW WITHHOLDS THE NUMBER, and the direction of the error is
  why.** `ad_daily` is retained for `CAMPAIGN_LENGTH_DAYS + 5`, so a change
  older than that leaves the sum short of what was really spent — which
  UNDERSTATES cost per result, the direction that flatters the campaign and
  gets quoted back at us. `covers_from` reports it and the block withholds the
  division, naming the reason so silence does not read as a bug.
- **SPEND IS SETTLED, RESULTS ARE NOT, and this block is where that bites
  hardest.** Inside the 7-day click window the results behind a since figure
  are still arriving, so the cost is a CEILING that comes down. Marked
  provisional; nothing alerts off it — the rule the pacing insight already
  keeps, applied to a figure that is mostly window at the moment (the change
  was yesterday).
- **A SIGNUP WITH NO TIMESTAMP IS REPORTED, NEVER GUESSED EITHER WAY.** Orgs
  carry no `created_at`; the date is the earliest `self_serve_idempotency_keys`
  row (the source `ad_signups` already uses). An attributed org with no key row
  cannot be placed either side of the change, so it counts lifetime and in
  neither since figure — surfaced as `undated_trial_results` so a short since
  count reads as a known gap rather than as the ads having stopped working.
- **THE MANUAL LEADS ADJUSTMENT IS NOT APPLIED TO THE SINCE COUNT.** It is a
  lifetime correction and may well relate to a signup from before the change;
  folding it into a windowed figure would move a number nobody can trace.
- **`get_registration_count` IS UNTOUCHED.** `get_registration_count_since` is
  its own function sharing `_attribution_matches_campaign`, so the windowed and
  lifetime figures can never disagree about what COUNTS — only about when it
  happened — and the existing function's documented "never windowed" promise
  still holds exactly.
- **Verified against a real Postgres** (`verify_meta_ads_streams.py` is 67
  checks now: the trial's since-spend being its post-change spend alone and a
  fraction of its lifetime, the webinar's since-spend EQUALLING its lifetime
  because it has no history before the change, a signup from before the change
  excluded, an undated one reported rather than counted or dropped, a webinar
  registration predating the ad falling outside the window, the since cost per
  result differing from the lifetime one, and every guard — partial, no
  results, no spend, settled-vs-provisional, no change at all) **with two
  control runs**: with the feature absent it REPORTS all four missing parts by
  name and the other 43 still pass; with the window and the guards neutered, 8
  fail — the trial's since-spend reading its lifetime 1800.0, and a partial
  window printing A$25.00 instead of withholding.
- **Driven in Chromium** (`verify_meta_ads_streams_browser.mjs` is 57: both
  blocks on screen, the since figure read from its own element and differing
  from the lifetime one beside it, the all-time label, the provisional note on
  one stream and NOT the settled one, a withheld figure printing no digits
  while still reporting its spend, the undated note, and no overflow at 390px)
  **with a control run**: 13 fail against the previous commit, reporting the
  unlabelled `A$43.90 each` that reads as current.
- **FOUR CHECKS PASSED IN THE CONTROL FOR THE WRONG REASON and were
  tightened.** "The since figure is not the lifetime figure", "a settled stream
  is not marked provisional" and "a withheld figure prints no number" are all
  trivially true of a block that never rendered — absence masquerading as
  correct behaviour. Each is now gated on the block existing first.
- **A FIXTURE THAT GROWS MOVES ITS NEIGHBOURS' EXPECTATIONS.** Adding the
  undated org took the lifetime trial count 3 → 4 and failed two pre-existing
  checks. The intent of both was intact — only the fixture's size changed — so
  the count was updated and the cost check re-expressed against
  `trial_results` rather than a hardcoded 3, so the two can no longer drift.

- **NOTICED, NOT BUILT**: nothing reads Meta's own `content_category` breakdown
  off the insights API, so Meta's self-reported conversion counts are still
  un-splittable and are shown only as the labelled "Meta-reported" comparison.
  The campaign plan (`CAMPAIGN_PLANS`) is still one budget per campaign rather
  than per stream, so pacing is campaign-wide.

<!-- END original CLAUDE.md L789-994 -->
<!-- BEGIN original CLAUDE.md L1827-2582 -->
## THE CONVERSION CANNOT FIRE ON STREAMYARD'S DOMAIN (migration 296, v9.71.1, Sep 2026)

Asked for with a paused Meta campaign waiting on it: a page on `betterat.cricket`
that fires `CompleteRegistration` on a successful webinar registration and only
then hands the visitor the StreamYard link. Webinar Mon 21 Sep 2026.

- **THAT ONE CONSTRAINT DECIDED THE WHOLE SHAPE, and it is worth stating because
  every other choice follows from it.** A pixel cannot fire on a third-party
  domain, so an ad pointing straight at StreamYard hands Meta zero conversion
  signal and delivery degrades within days. So the registration happens on our
  own page, and **the success state is rendered rather than redirected** — a
  redirect races the beacon it is supposed to follow, and skips the calendar
  file and the inbox note besides.
- **THE ORDER IS PERSIST, THEN FIRE, AND NOTHING ELSE.** Never on page load,
  never on the click, never on a validation failure. The browser suite asserts
  each of those by recording what `fbq` was actually called with, in order —
  none of it is observable from the backend, which is why it is checked there.
- **A RESUBMISSION IS THE SAME LEAD, SO IT CLAIMS NO SECOND CONVERSION.**
  `webinar.register` folds on `(event_key, lower(email))` and reports `created`;
  the page fires the pixel only when it is true. Counting a resubmission would
  teach the ad set to optimise toward people who fill the form in twice. The
  cost is stated rather than hidden: somebody arriving on a fresh ad click and
  re-registering is a click Meta attributed with no conversion behind it, and
  under-reporting one duplicate is the safer direction than inventing one.
- **A BROKEN BACKEND STILL HANDS OVER THE LINK, AND STILL CLAIMS NOTHING.** The
  registrant is not trapped behind a failed write — but no pixel fires, because
  nothing was registered and a conversion we invented is worse for the ad set
  than one we missed.
- **CAMPAIGN CREDIT IS FILLED, NEVER OVERWRITTEN.** The upsert COALESCEs every
  UTM column, so a registration already credited to a campaign keeps that credit
  and one that arrived with no signal can be upgraded by a later tagged visit.
  Overwriting would credit the registration to whichever visit happened to be
  last rather than the click that earned it.
- **`utm_term` WAS NEVER CAPTURED BY THE SITE AT ALL, and the browser suite is
  what found it.** `lib/visitor.js::parseAcquisition` returned four UTM tags and
  not the fifth, so any campaign tagging it had it silently dropped — on every
  form, not just this one. Fixed at the source, and `public_self_serve`'s own
  `_ATTRIBUTION_KEYS` allowlist had to learn it too or the newly-captured field
  would have been dropped one level down.
- **ONE DATE CONSTANT, TWO PAGES, AND THE PAGE TURNS ITSELF OVER.**
  `services/webinar.EVENT` and its hand-kept mirror `frontend/src/data/webinar.js`
  drive the headline, the button label, the promo block and what the success
  state hands over. **The switch is the event's END, not its start** — somebody
  arriving halfway through should still be sent to the live stream. The mirror
  exists so the H1 paints without a request (this traffic is paid and mobile, and
  a fetch in front of the H1 is a fetch in front of LCP); the suite asserts the
  two copies agree rather than trusting them, the arrangement `billing_pricing.py`
  and `pricing.js` already have.
- **THE SERVER DECIDES WHETHER THE EVENT HAS PASSED; THE LOCAL CLOCK ONLY
  COVERS THE FIRST PAINT.** Found by the browser suite: the first cut derived
  `past` from the mirrored date alone and ignored the server's own `is_past`, so
  a visitor whose device clock is days out would be shown the wrong state
  entirely — offered a recording that does not exist yet, or sent to a stream
  that has already finished. `webinarState({ isPast })` takes the server's
  answer whenever it has one and falls back to the clock until the request
  lands. Seven checks failed on exactly this.
- **THE RECORDING LINK IS A SETTING, NOT A CONSTANT.** It does not exist until
  after the event, and the hour afterwards is when interest peaks — waiting on a
  deploy would spend it. `platform_settings.webinar_recording_url` (a new
  `_STR_KEYS` group, url-validated, `''` CLEARS rather than storing an empty
  string that would read as a link which exists and is blank).
- **THE `.ics` IS AN ENDPOINT, NOT A BROWSER-BUILT BLOB**, because the same URL
  is what the confirmation email links to. `email_service.EmailMessage` carries
  no attachment field and the five providers behind it each take attachments
  differently (SES would need raw MIME rather than the simple content path it
  uses), so a link is both what the brief allowed and the only thing that works
  in every mail client. Written as a UTC `DTSTART` with **CRLF line endings** —
  RFC 5545 requires them, and a file joined with bare LF is accepted by some
  calendar apps and silently rejected by others.
- **DELIBERATELY NOT `club_onboarding_requests`.** That table is the queue of
  clubs asking to be onboarded; somebody who signed up to watch a demo has not
  asked for that, and folding a hundred registrants in would bury the clubs who
  did. Per direct instruction it also does NOT push a Hot lead into Twenty or
  the CRM the way a Contact-form enquiry does — a demo registration is a weaker
  signal than "onboard my club".
- **`/trial` KEEPS ITS OWN `content_category`.** The brief asked for `'trial'`;
  it already fires `'self_serve_trial'`, and renaming it would split the event's
  history so a custom conversion filtered on either value misses half of it.
  Left as it is, per direct decision — the two are already distinguishable.
- **THE PROMO BLOCK SITS BELOW `/trial`'s SEARCH BOX**, measured off the real
  boxes rather than source order: that page converts paid traffic at ~3.4% and
  anything above the fold competing with its search costs it that. It fires no
  pixel event of its own — clicking through and registering is what fires one.
- **A NEW TOP-LEVEL ROUTE IS A CLUB SLUG UNTIL FOUR LISTS SAY OTHERWISE**, the
  trap this file already records for `/videos`. Added `demo` — **and `trial`,
  which had never been added**, so `/trial` was resolving "trial" as a club slug
  on every visit: a wasted `/api/clubs/trial` 404 and the club `Navbar` drawn on
  top of its own `MarketingNav`, on the exact page paid traffic lands on.
  **CORRECTED in v9.71.3 below: only THREE of the four were updated.** The
  fourth, `lib/marketingPaths.MARKETING_PATHS`, is the one that suppresses the
  club Navbar, so the overlap this note claims to have fixed was still live on
  both pages until then — and could be measured on the deployed site.
- **Verified against a real Postgres** (`backend/verification/verify_webinar.py`,
  143 checks through the shipped route bodies and service: the DDL applied three
  times and again over a populated table, both copies of the date agreeing, 17:30
  Perth and 19:30 AEST proved the same instant, the switch at the event's end,
  the calendar file's CRLF and UTC stamps, every UTM tag and the fbclid stored,
  an un-allowlisted key never reaching the blob, the conversion queued once with
  the browser's own event_id, a resubmission storing no duplicate and claiming
  nothing while keeping its campaign credit, an untagged registration upgraded
  later, all five refusals, the honeypot and fill-time guards including a device
  with a fast clock NOT refused, the post-event states with and without a
  recording, the setting cleared and refused, the email's outcome recorded on the
  row through a refusal and a throw, and the downgrade) **with three control
  runs**: the resubmission guard neutered fails 2, the bot guards neutered fail 4,
  and with the service absent it REPORTS the feature rather than dying on the
  first ImportError.
- **Driven in Chromium** (`frontend/verification/verify_webinar_browser.mjs`, 87:
  no conversion on page load or on either validation failure, the exact payload
  on the wire, the conversion fired once with `content_category: 'webinar'`
  sharing the server's event_id, the button refusing a second press while in
  flight, the resubmission and server-error paths both claiming nothing, both
  date-driven states, the promo measured as below the search box, and no
  overflow at 390px) **with a control run**: firing the conversion regardless of
  `created` fails the resubmission checks.
- **`waitUntil: 'networkidle'` NEVER SETTLES ON THIS APP**, and it hangs the
  suite rather than failing it: `HeartbeatBeacon` pings every ~25s for as long
  as the tab is open, so the network is never idle. Wait for the element the
  checks are about. Killing a hung run also leaves its Chromium behind, and
  those pile up until the next launch hangs too.
- **A CHECK THAT MEASURES THE HARNESS IS NOT A CHECK, twice here.**
  `addInitScript` cannot stub `gtag` — `index.html` unconditionally redefines it
  (`function gtag(){dataLayer.push(arguments)}`) after the init script runs, so
  the recorder is replaced and every GA4 check reads empty; the calls are read
  back out of `window.dataLayer` instead. `fbq` IS stubbable there, because its
  own loader bails out when `window.fbq` already exists. And a `click({force:
  true})` on a disabled button hung the suite rather than failing it — the
  in-flight guard is asserted by holding the response and reading `isDisabled()`,
  then dispatching the event directly.
- **STILL ACCOUNT-SIDE, NOT SOMETHING CODE CAN DO**: `betterat.cricket` verified
  in Business Manager, `CompleteRegistration` in the Aggregated Event Measurement
  priority list (or iOS conversions are not attributed), and the ad's
  `conversion_domain`. Also worth fixing on the creative itself: it reads "WAST",
  which is West Africa Summer Time — Perth is **AWST**.
- **THE FORM PRE-FILLS NOTHING ON STREAMYARD, AND THAT WAS ASKED AND ANSWERED
  RATHER THAN ASSUMED (migration 297, v9.71.2).** `EVENT.watch_url` is handed
  over as a plain link and no registration data crosses to it — there is no
  StreamYard API call anywhere in this codebase. Read off the watch page's own
  server-rendered props: the broadcast is configured as a **webinar**
  (`webinarId`) and the page carries a `sessionRegistrationId`, which is
  StreamYard's OWN registration mechanism and is empty for an anonymous
  visitor. Whether that gate is switched on for this broadcast is a setting in
  StreamYard, not something this code can see or change. **If it is on, a
  registrant fills a form twice** — the fix is a StreamYard setting, not a
  code change.
- **A PHONE NUMBER IS GATHERED, AND IT IS OPTIONAL.** It shipped REQUIRED and
  that was reversed the same week — see v9.71.3 below. The original reasoning
  ("make sure we gather" is not satisfied by a field most people skip) is a
  real argument and it loses to two better ones: on cold paid traffic a
  mandatory phone number is the highest-friction field on the form, and it
  reads as a promise to ring, which contradicts the "no sales call" line
  `/trial` makes one click away.
- **STORED EXACTLY AS TYPED, and validated on "could this be a phone number"
  and nothing more.** `PHONE_MIN_DIGITS, PHONE_MAX_DIGITS = 8, 15` — an
  Australian landline with no area code is 8 digits and E.164's own ceiling is
  15. **DELIBERATELY NOT `admin_identity.mobile_valid`**, which is right for a
  club admin's account and wrong here: it refuses anything that is not an
  Australian mobile, and the clubroom landline a secretary writes down is a
  perfectly good number to ring them on. Normalising the stored value would
  only make it harder to read back to whoever rings it; the digits-only form
  is derived once, at the Meta boundary, by `meta_capi._hash_phone`.
- **IT RIDES ON THE CONVERSION BECAUSE IT IS A SECOND HASHED IDENTIFIER.**
  `send_complete_registration_event` has always taken a `phone` and never had
  one to hash — a conversion carrying an email AND a phone matches back to
  whoever saw the ad more often, so this is an attribution improvement rather
  than only a stored field.
- **THE UPSERT COALESCES THE PHONE WHERE IT OVERWRITES THE NAME AND CLUB.**
  Those two are always present, so a resubmission correcting them is
  unambiguous; a phone can legitimately be absent (a browser served an older
  bundle mid-deploy, a caller that is not the form), and losing a stored number
  to one of those is worse than keeping a stale one. A new number still wins.
- **MIGRATION 297 RE-RUNS THE WHOLE SHARED LIST rather than issuing a lone
  ALTER**, so the CREATE covers a fresh database and an idempotent
  `ADD COLUMN IF NOT EXISTS` covers one already at 296 — one list, no second
  copy of the column to drift. **Its downgrade drops the COLUMN, never the
  table**: 296 owns the table, and copying 296's downgrade would destroy every
  registration over one column. The suite pins that.
- **Verified** (the backend suite is 173 now: the pre-297 table rebuilt in raw
  SQL and carried across with its rows, an earlier registration reading as no
  phone rather than a blank, the number stored as typed, the corrected number
  landing, a phone-less write not blanking one already stored, five shapes of
  real number accepted incl. a landline and an international one, four
  refusals, and the staff list carrying it) **with a control run**: 22 fail
  against the previous commit and the run REPORTS rather than crashing.
  **Driven in Chromium** (93: the field with its `tel` type, inputmode and
  autocomplete, its label, the exact number on the wire, and both refusals
  posting nothing and claiming no conversion) **with a control run**: 8 fail.
- **A CONTROL RUN THAT CRASHES IS NOT A CONTROL RUN, hit twice in one change.**
  The backend's `SELECT phone` died on an `UndefinedColumnError` and said
  nothing about the other 150 checks; the browser's bare `fill('#demo-phone')`
  hung 30s on the locator and killed the run after six. Every phone read is
  presence-checked now — `row.get("phone")` over `row["phone"]`, `attrOf()`
  over a bare `getAttribute`. **The browser's refusal checks needed the WHOLE
  BLOCK gated on the field existing, not each read guarded**: without the
  field those submissions SUCCEED, the form is replaced by the success state,
  and every later check in that section then hangs on a form that is gone.
  Guarding one read at a time just moved the crash further down.
- **NOTICED, NOT BUILT**: no reminder email before the event and no
  attended/no-show record afterwards, so "send the recording to everyone who
  registered" is a CSV export and a BetterComms list rather than one button. The
  event is one constant, so a second webinar means editing both copies rather
  than picking a row — `event_key` is on the table from the start for whenever
  that becomes worth a screen.

### What a review of the live page found, and one note it proved wrong (v9.71.3)

Four findings off `betterat.cricket/demo` as deployed. The pixel behaviour —
the part the page exists for — was confirmed correct; these are everything
around it.

- **THE PAGE ADVERTISED A RECORDING OF A DEMO THAT HAD NOT HAPPENED YET, on
  every share of the link.** `<title>` and the server card's `og:title` were
  both hardcoded to the post-event wording while the H1 correctly read "See
  BetterCricket in action". The tab is the small half; the card is the real
  one, because `usePageMeta` never reaches a crawler.
- **SO THE COPY MOVED TO WHERE THE DATE ALREADY LIVES.**
  `services/webinar.page_meta(is_past)` and `webinarState`'s `pageTitle` /
  `pageDescription`, mirrored the way every other string on this page already
  is, and asserted rather than trusted. **`_marketing_html` resolves `/demo`
  per request** and the entry is GONE from `MARKETING_PAGES` — a frozen dict
  cannot answer a question whose answer changes with the calendar, and leaving
  a stale one there is how the two disagree.
- **THE PHONE IS OPTIONAL, one week after shipping as required.** See the
  corrected note above for why the original argument loses. The 8-15 digit
  check still governs a number that IS typed; a blank one is a complete
  registration. The label says "(OPTIONAL)" — asking silently and accepting
  nothing is its own kind of dishonest.
- **THE STREAMYARD LINK WAS IN THE JS BUNDLE, so the form was bypassable by
  anyone who read the source.** It is off `WEBINAR` entirely now and comes from
  `GET /public/webinar`, a request the page already makes. Grep the BUILT
  bundle to confirm, not the source: `grep -rl <url> frontend/dist`.
- **THE FULL GATE IS NOT BUILT, AND THE REASON IS A DIRECT CONFLICT WITH THE
  BRIEF.** Genuinely gating registration means withholding `watch_url` from the
  page-load read and returning it only from the register POST — which is
  exactly the case the brief's own "a broken backend still hands over the link"
  rule exists for. The two are mutually exclusive. **What ships is the middle
  and it covers the failure that actually happens**: the register WRITE
  erroring still hands the link over, because the page-load READ has already
  succeeded. Only both failing leaves nothing, and there the page says what to
  do instead of drawing a button that goes nowhere.
- **THE OVERLAPPING LOCKUP WAS THE FOUR-LISTS TRAP, NOT A LOGO PROBLEM.**
  Reported as "the header logo renders clipped at narrow widths — it reads as
  'iiB Be… Cricket' with the wordmark overlapping the mark", which reads as a
  CSS bug. Measured instead of guessed: `/demo` renders **a `HEADER` at y=0
  AND a `NAV` at y=0**, the club `Navbar` and the page's own `MarketingNav`
  stacked. The mark is three bars and a B ("iiB"), so two lockups a few pixels
  apart is exactly the reported string.
- **THE FOURTH LIST IS `lib/marketingPaths`, AND IT IS THE ONE THAT MATTERS
  HERE.** `og_preview.RESERVED_ROOT_SEGMENTS`, `FaviconManager.RESERVED_ROOTS`
  and `SponsorFooter.RESERVED_ROOT_SEGMENTS` all had `demo` and `trial`; the
  list that suppresses the club Navbar did not.
- **BUT NOT `MARKETING_PATHS` ITSELF, and that distinction is the whole fix.**
  That list carries THREE behaviours: suppress the club Navbar, force the dark
  marketing theme, and show `ClubCTABar`'s "get your club on BetterCricket"
  bar. `/demo` and `/trial` want only the first — each forces LIGHT with its
  own `data-theme` wrapper, and each IS a conversion page with its own call to
  action, so a second competing CTA across the bottom is the friction they
  exist to avoid. `OWN_NAV_PATHS` / `rendersOwnMarketingNav` is that one
  behaviour on its own.
- **Verified against a real Postgres** (`verify_webinar.py`, 198 checks: both
  page-meta states and the two differing, the mirror carrying both titles, the
  share card built from the state and the retired literal gone from it, `/demo`
  no longer frozen in `MARKETING_PAGES` while another page still is, the watch
  url absent from the mirror, and a blank phone registering, storing nothing
  rather than a blank string, still being handed the link and still sending the
  conversion with no phone to hash) **with a control run**: 8 fail against the
  previous commit, named, with the other 171 still reported.
- **A CHECK THAT COMPARES AGAINST AN EMPTY STRING CANNOT FAIL, and the control
  run is what caught it.** The two share-card checks did `want_title in card`
  with `want_title` defaulting to `""` when `page_meta` was absent — trivially
  true. They assert the value is non-empty first now.
- **Driven in Chromium** (111: the title in both states and `og:title` agreeing
  with it, EXACTLY ONE header at the top of the page, the phone field not
  marked required and its label saying optional, a blank phone posting and
  reaching the success state, a malformed one still refused, the link handed
  over being the one the server sent rather than a constant, and both calls
  failing drawing no dead link) **with a control run**: 12 fail against the
  previous commit, reporting the title as `Watch the BetterCricket demo | Live
  demo + Q&A` and **THREE** headers at the top of `/demo` and of `/trial`.
- **A CONTROL RUN THAT CRASHES IS NOT A CONTROL RUN, hit again in this same
  file.** The new blank-phone block opened with a bare
  `getByTestId('demo-success').waitFor()`, which is exactly what a
  required-phone build never reaches — so the control died there and said
  nothing about the seventy checks below it. `reachedSuccess()` reports rather
  than throws, and every read that depends on the success state is gated on
  it: guarding one read at a time is not enough when a whole block assumes a
  form has been replaced.


### A disabled button that does not say why reads as broken (v9.71.4, Sep 2026)

Reported: "rediscover committee is disabled on club directory".

- **NOTHING WAS BROKEN, AND THE GATE IS RIGHT.** `disabled={busy === 'rediscover'
  || rediscoverRunning || status?.paused}` — the third one was true, because an
  operator had the crawler stopped. That is correct rather than merely cautious:
  `rediscover_all` returns `{"skipped": "stopped"}` while the flag is set, so a
  button that let you press it would report a finished run that never read a
  page. **The silence was the bug**, and it is the same call this file already
  records for a figure that is correctly zero — it still has to explain itself.
- **THE STOP IS SET TWO ROWS AWAY, which is what made it unreadable.** The crawl
  button beside it is at least next to its own Start crawling button and under
  the red "Stopped" pill; the committee row has neither, so a greyed-out
  Rediscover had nothing anywhere near it to connect the two. One reason string
  now drives the disable, the tooltip and a line beside the button, so the three
  can never disagree.
- **"PAUSED" MEANS TWO DIFFERENT THINGS IN ONE PAYLOAD, and gating on the wrong
  one would have been a real bug.** `crawl_status` emits `state == 'paused'` for
  a runner merely on a break and `state == 'stopped'` for the operator's flag —
  and it is the separate `paused` BOOLEAN that the button reads. Gating on the
  word would kill the button every time the crawler breathed. The suite asserts
  a break leaves it live.
- **A RUN THIS PROCESS HAS LOST TRACK OF USED TO KILL THE BUTTON FOR GOOD.**
  `_rediscover` is in-process and `POST /rediscover` has a 12-hour `_bg_stale`
  escape hatch — so the server would happily start a new run while the screen,
  reading `running` alone, kept it disabled with no way to reach that hatch.
  **The server reports `stale` on its own status now** rather than the browser
  keeping a second copy of the window, which is the one-definition rule this
  file keeps everywhere: the disable and the server's own decision have to be
  the same decision, and the suite asserts they agree both ways.
- **A SKIPPED RUN IS NOT A FINISHED ONE.** `{"skipped": "stopped"}` was
  formatted through the ordinary success path and printed "0 club(s) re-read" —
  which reads as "it ran and there was nothing to do". The same mistake
  `_settle_bg` exists to stop for a soft error, reached from the other end.
  **Found by the browser suite, not by reading it**: the poll's message was
  fixed and the "Last rediscover:" line beside the button was not, and it reads
  the same result dict.
- **Verified against a real Postgres**
  (`backend/verification/verify_rediscover_gating.py`, 19 checks through the
  shipped route body and services: the two meanings of paused kept apart, the
  Stop flag genuinely refusing a rediscover, a 45-minute run NOT stale, a
  day-old one stale, the status and the POST agreeing both ways, a malformed
  start time freeing the button rather than wedging it, and the payload
  otherwise untouched) **with a control run**: 7 fail against the previous
  commit, one of them reporting `stale=None allowed=True` — the server willing
  and the screen refusing.
- **Driven in Chromium** (`verify_rediscover_gating_browser.mjs`, 24: the
  reported case reproduced, the reason on screen and in both tooltips, nothing
  drawn when nothing is blocked, a break not disabling anything, a stale run no
  longer holding it, and the skipped run reported honestly) **with a control
  run**: 9 fail, while "the button is disabled" PASSES in both — the disable was
  never the bug.
- **A LOCATOR KEYED ON A NEW TESTID ALONE MEASURES THE HARNESS.** The first
  control run reported "button not found" everywhere, which says nothing about
  behaviour; it falls back to the label so the old build's button is found and
  fails on what it does. The label itself is checked, so it cannot be the
  primary locator — it reads "Rediscovering..." in exactly the state the suite
  is about.
- **`const URL = ...` SHADOWS THE GLOBAL `URL`** and every `new URL(...)` in the
  route handler dies with "URL is not a constructor".

### And then the gate itself was wrong (migration 298, v9.71.5, Sep 2026)

Asked straight after the fix above: if they are two different jobs, why must the
crawler be restarted to run one of them? Then, once the trade-off was put:
"I do want the ability to stop all crawling traffic with PlayHQ. But I also want
the ability to re-start the crawl, which should re-discover both new and existing
clubs and pick up changes in address, associations, officers etc. The Re-discover
committee members should just run through the existing clubs... (and I should be
able to launch this function even if the typical Crawl is stopped)."

- **THE GATE WAS PROTECTING NOTHING, AND THE OBVIOUS FEAR IS THE WRONG ONE.**
  "A partial rediscover could empty the directory" is false: `_prune_committee`
  is scoped `marketing_club_id = :club` and compares against the ids seen in
  THAT CLUB'S OWN payload, and `_upsert_club(prune=True)` is called per club as
  each page lands. So a run stopped at page N leaves every club on pages N+1..end
  untouched rather than emptied. What the gate actually saved you from was a
  no-op: `discover_clubs` polls the flag at the TOP of the loop, so a rediscover
  started while stopped broke before page one and returned zeroes.
- **THE PLATFORM ALREADY DISAGREED WITH ITSELF, which is the tell that a rule is
  inherited rather than decided.** `rediscover_club` (one club, from its own row)
  bypasses `discover_clubs` entirely and calls `_upsert_club(prune=True,
  retick=True)` direct — **no pause check at all**, and it has always run while
  stopped. If reconciling-while-stopped were unsafe, that one would be gated too.
- **SO STOP MEANS "STOP THE UNATTENDED CRAWLER", AND THE REDISCOVER CARRIES ITS
  OWN CANCEL.** `discover_clubs` takes a `should_stop` callable that DEFAULTS to
  `is_crawl_paused`, so every background path (the continuous runner,
  `crawl_batch`, `enrich_associations`) is byte-for-byte unchanged and the switch
  still stops all unattended traffic. Only `rediscover_all` passes something
  else. The suite presses each background path with the flag set for exactly
  this reason — letting the rediscover through is only defensible while that half
  holds.
- **A RUN THAT IGNORES THE GLOBAL STOP MUST HAVE A STOP OF ITS OWN, or the
  ability to halt all PlayHQ traffic quietly disappears the moment one is
  running.** `POST /rediscover/stop` raises an in-process cancel (in-process is
  right — the run itself is), and starting a run CLEARS it, or a stale cancel
  would kill the next rediscover before its first page. The suite asserts the
  cancel is the check the run actually asks, not a flag nothing reads.
- **A HALTED RUN IS NOT A FINISHED ONE**, the rule this file already records for
  a skipped one, reached from the other end. `discover_clubs` reports
  `stopped: True` when it broke off with pages to go, so the screen says
  "stopped part way" rather than printing the finished line over a partial pass.
- **THE ASSOCIATION WAS THE ONLY REAL GAP IN "PICK UP CHANGES", and two thirds of
  that ask were already true.** `_upsert_club` rewrites name, website, suburb,
  state, postcode and coordinates on EVERY pass, and newly listed officers are
  already added — both are now asserted rather than claimed, which is what makes
  "nothing to build there" an answer. But `enrich_associations`'s frontier was
  `associations IS NULL` and nothing else, so a club's associations were fetched
  once and frozen for the life of the row: a club that moved association kept the
  old one for ever and no crawl would ever correct it.
- **`last_crawled_at` CANNOT ANSWER "WHEN WERE THE ASSOCIATIONS READ".** Discovery
  bumps it for every club it sees, so it records when the club was last SEEN.
  Hence `marketing_clubs.associations_fetched_at` (298), stamped only on a
  SUCCESSFUL fetch — a PlayHQ wobble must not buy a club another 90 days of
  staleness.
- **THE BACKFILL IS SERVED BEFORE ANY REFRESH** (`case((never_fetched, 0),
  else_=1)`), or refreshes starve the clubs nobody has ever enriched.
- **`frontier_remaining` STILL MEANS NEVER-FETCHED ONLY, and that is
  load-bearing.** `run_continuous` reads it as "is the backfill finished" and
  sleeps to the next window at 0; folding refreshes in would mean the runner
  never considered itself done and hot-looped. Refreshes ride alongside as
  `refresh_due`, and get PROCESSED because they are in the frontier QUERY.
- **THE MIGRATION BACKFILLS THE STAMP RATHER THAN LEAVING IT NULL**, or the whole
  directory becomes refresh-due in one burst on the day it ships. Stamped from
  `COALESCE(last_crawled_at, first_seen_at)`, so the longest-unseen clubs come
  due first and the rest drain at the crawler's own pace. Only where
  `associations IS NOT NULL`, so a never-fetched club stays on the ordinary
  backfill frontier.
- **A REFRESH CAN COME BACK EMPTY WHERE A FIRST FETCH COULD NOT** — the club has
  left every association it played in — so `association_name`/`association_guid`
  (a denormalised copy of `assocs[0]`) are CLEARED. Leaving them would show an
  association the club no longer plays in. Unreachable before this change, which
  is why it was never handled.
- **Verified against a real Postgres**
  (`backend/verification/verify_rediscover_gating.py` is 34 checks now, and
  `verify_assoc_refresh.py` is 21: 298 applied three times to a populated pre-298
  table, the backfill stamping only the right rows, a stale club back on the
  frontier and a fresh one not, the backfill served first, a failed fetch not
  restamping, an empty refresh clearing the name, 0 days restoring the pre-298
  behaviour, every background path still honouring the Stop, a rediscover running
  while stopped and storing what it read, the cancel halting it, and a club the
  halted run never reached left exactly as it was) **with two control runs**:
  with both behaviours reverted 8 of the gating checks and 4 of the refresh
  checks fail, reporting the club's own `{'skipped': 'stopped'}` and its stale
  "Old Assoc"; with the feature absent both suites REPORT it by name rather than
  dying on the first import or the missing parameter.
- **A FAKE THAT REPORTS ITS OWN ROW COUNT AS `totalRecords` IS 'FINISHED' AFTER
  PAGE ONE.** `discover_clubs` stops once `(pages_done * 100) >= totalRecords`,
  so the first cut's cancel could never be reached — and "it never asked for
  page 2" PASSED for the wrong reason. The fake reports a high total by default
  now, and the caller lowers it only when running out of pages IS the check.
- **Driven in Chromium** (`verify_rediscover_gating_browser.mjs`, 32: the button
  live while the crawler is stopped, the crawl button beside it still held back,
  the Stop control appearing only while a run is going, its exact endpoint on the
  wire and never the crawler's own, a dismissed confirm sending nothing, and a
  halted run reported as halted) **with a control run**: 11 fail, naming
  `disabled=true` and the old build printing `Last rediscover: 412 club(s)` over
  a partial pass.
- **A CONTROL RUN THAT CRASHES IS NOT A CONTROL RUN, hit again here.** A bare
  `.first().innerText()` on the new note killed the control after three checks
  and said nothing about the other twenty-nine. Every read of an element this
  change ADDS goes through `textOf()`, which returns '' for an absent locator.

### One form, two lists: pushing the registrant into StreamYard (migration 300, v9.71.6)

Asked for directly, after the reminder below shipped: **"I want just one single
form and the registrants to be put into StreamYard as well as in BetterCricket
rather than making someone register twice."**

- **THE PUSH IS BUILT AND IT WORKS AGAINST THE LIVE API, verified through the
  SHIPPED function rather than a curl.** `POST oa-api.streamyard.com/api/public/
  webinars/{id}/registrations` returns **201** with the registration's id;
  `services/streamyard.push_registration` is what calls it, and every registrant
  is pushed as they arrive. So StreamYard's registrant list, its attendee report
  and its own reminders all know who is coming, off our one form.
- **REMOVING THE SECOND FORM IS STILL THE STREAMYARD TOGGLE, and that is not a
  shortcut — it is the only thing that works.** Three things were measured
  before settling on it, and each one closes a route that looks open from
  reading their bundle: the browser cannot register from our page (a CORS
  preflight from `betterat.cricket` answers **`{"message":"CORS error: Origin
  not allowed"}`**); a registration is bound to the SESSION that created it
  (`GET /webinars/{id}` reads `isUserRegistered: true` for the session that
  POSTed and **401s on the registration id alone**), so one our backend creates
  cannot be handed to the visitor's browser; and the `?token=` a StreamYard
  reminder links to is **not** the registration id — `/watch/{id}?token={id}`
  leaves `sessionRegistrationId` empty in the page's own server-rendered props,
  and so do `registrationId=`, `rid=` and both `embed=true` variants. **With the
  gate on there is no way to skip the form; with it off there is no form to
  skip.** The push is what makes turning it off cost nothing.
- **THE FIELD IDS ARE FETCHED, NEVER HARDCODED.** The payload keys on
  per-definition uuids (`fields.definitionId` + `fields.values[{field id}]`),
  which change the moment somebody edits the registration form in StreamYard —
  so `_field_map` reads `registrationFieldDefinitions` and maps by `type`,
  cached ten minutes so an edit is picked up within the hour rather than at the
  next deploy. Hardcoding them would work today and break silently the first
  time a field is added.
- **THE BROADCAST IS NEVER A SECOND CONSTANT.** `webinar_id_from` parses it out
  of `EVENT.watch_url`, which is already the one place the event is named. A
  watch link that is not StreamYard's yields None and every function no-ops,
  which is also what makes the next event's setup one line rather than two.
- **THEIR API IS IDEMPOTENT ON THE EMAIL BUT DOES NOT OVERWRITE**, verified:
  posting twice returns the SAME id and leaves the stored values alone. So a
  retry is free — and a row already pushed is skipped before any request is
  made, because re-pushing a corrected name would cost a request and change
  nothing at their end.
- **A REQUIRED FIELD CANNOT BE BLANK, AND A MONONYM IS THEREFORE SKIPPED RATHER
  THAN GIVEN AN INVENTED SURNAME.** Measured: `lastName: ""` is a **400** while
  an empty optional phone is accepted. A name we made up would sit beside that
  person's chat messages in front of everyone watching; they are still
  registered with us, still emailed, and — with the gate off — the link still
  lets them in. The reason is recorded on the row rather than being silent.
- **A SKIP IS NOT A FAILURE, and the staff list says so differently.** `no
  surname to send` and `the broadcast has no registration form` are rows there
  was nothing to do for; an HTTP error is one that went wrong. Both land in
  `streamyard_error`, and both read as `NOT SENT` with the reason on hover
  rather than as `FAILED`.
- **BEST-EFFORT AT EVERY STEP, because it is an undocumented API.** The
  registration is complete once our own row is written and the page has already
  handed the link over, so the push is backgrounded on its own session, never
  raises, and records its outcome on the row. Everything else — the
  registration, the confirmation email, the reminder, the link — works with
  this erroring, switched off, or removed by StreamYard tomorrow.
- **THE HOURLY PASS IS THE CATCH-UP, NOT THE MECHANISM.** `webinar_upkeep`
  (the reminder job, widened) pushes anyone with no id, so a registration taken
  before this existed and a push that failed on a wobble both self-heal. It
  settles — a second pass over a list everybody is on considers nobody and
  makes no request. `POST /club-admin/super/webinar-streamyard-sync` is the
  button for when an hour is too long to wait.
- **Verified against a real Postgres** (`verify_webinar.py`, 259 checks: the
  DDL adding the pair, the id derived from the watch link and a non-StreamYard
  link no-oping, all three name splits, a push stamping the id, a row already
  pushed skipped before any request, a mononym recorded as a skip with no id, a
  refusal recorded rather than raised, the catch-up making one request per row
  and settling to none, and the register route asserted structurally to fire
  it) **with a control run**: 7 fail against the previous commit and the other
  234 are still reported. **No live call is made by the suite** —
  `push_registration` is stubbed, because a verification run must not create
  real registrations in somebody's StreamYard account.
- **THE LIVE API WAS EXERCISED SEPARATELY, THROUGH THE SHIPPED FUNCTION**, which
  is the only way to know an undocumented endpoint's real shape: 201 with an id,
  a second push returning the same id, the mononym skipped and a non-StreamYard
  link no-oping. **It left four test registrations in the account**
  (`bettercricket-integration-test@`, `bc-it-a@`, `bc-it-b@`,
  `bc-shipped-fn-test@`, all `betterat.cricket`) and **there is no public DELETE
  — every id 404s** — so they have to be removed from the StreamYard dashboard
  by hand. Use an obviously-marked address if this is ever done again.
- **STILL ACCOUNT-SIDE**: turn registration OFF on the StreamYard broadcast.
  That is the half that removes the second form, and no code in this repo
  changes it. **Not established, because it needs that toggle flipped**: whether
  their API still accepts a push once registration is disabled. The push handles
  a refusal as an ordinary recorded error, so if it stops working the worst case
  is one form and our own list — check the StreamYard column after the first
  registration to see which way it fell.
- **AND THAT TOGGLE HAS A COST THIS NOTE ORIGINALLY FAILED TO NAME.** Reported
  straight back: "turning off registrations means i can't see the registrants
  list." Correct — StreamYard's registrant list AND its attendee report both
  hang off registration being on, so switching it off trades the second form
  for the attended-vs-registered split. It is a decision with two real sides,
  not a step: **our own list is complete either way** (name, email, club, phone,
  role, every campaign tag, CSV export), so the ONLY thing genuinely lost is
  who turned up. **Untested third path**: their form carries an "Already
  registered? Join here" link, and everyone the push registers genuinely IS
  registered at their end — so that link may admit a registrant on their email
  alone, keeping both. Not verified, so not asserted.

### A skip that does not say why reads as a broken button (v9.73.2, Sep 2026)

Reported: "It's not letting me push to streamyard - says 0 pushed, 2 skipped".

- **NOTHING WAS BROKEN, AND THE SILENCE WAS THE BUG** — the same call this file
  already records for the disabled Rediscover button and for a figure that is
  correctly zero. Both rows had a single-word name, and StreamYard's own form
  has firstName and lastName as separate REQUIRED fields: a blank surname is a
  **400, re-verified against the live endpoint** while diagnosing this (a
  refusal creates nothing, so it is a safe probe). The skip was right; the
  reporting was not.
- **THE OTHER TWO SKIP REASONS WERE RULED OUT BY MEASUREMENT, NOT BY READING.**
  The live broadcast still answers `isRegistrationEnabled: true` with one
  definition and all four fields, so "the broadcast has no registration form"
  was not it; and `webinar_id_from` parses the shipped watch link, so neither
  was "not a StreamYard broadcast". **A session failure is an ERROR, never a
  skip** — `_field_map` calls `raise_for_status()` and an unauthenticated
  `GET /webinars/{id}` answers **401**, which the outer handler records as a
  failure. So "skipped" could only ever have been the surname.
- **`sync_streamyard` REPORTS `reasons`, and the button names them.** A bare
  count is the whole reported problem; the counts and the distinct outcomes now
  come back together and the message reads them out.
- **THE REASON IS WRITTEN OUT ON THE ROW, NOT LEFT ON HOVER.** It was on a
  `title` tooltip, which is a state nobody can see — two rows reading NOT SENT
  with the explanation hidden is how a working feature reads as a fault.
- **A SKIP HAS TO BE FIXABLE OR THE REASON CAN NEVER STOP BEING TRUE.**
  `sync_streamyard` already retries a previously-skipped row on purpose ("the
  reason can stop being true if somebody corrects their name") — and nothing
  could correct the name, so the row was stuck for good and the retry was
  pointless. `PATCH /super/webinar-registrations/{id}` takes a name;
  an **Add surname** button is offered on exactly the rows where a
  single-word name is what is standing in the way, never on a row that pushed
  fine.
- **ONLY THE NAME IS EDITABLE, and that is deliberate.** The email is the
  identity these rows fold on (`(event_key, lower(email))`) AND what
  StreamYard's own idempotency keys on, so editing it would separate our row
  from the registration already made at their end. The campaign fields are the
  record of where a registration came from and are not ours to rewrite.
- **A SURNAME IS STILL NEVER INVENTED.** It would sit beside that person's chat
  messages in front of everyone watching. A person types the correction, or the
  row stays skipped and says so.
- **Verified against a real Postgres**
  (`backend/verification/verify_streamyard_skip_reporting.py`, 62 checks through
  the shipped service and route bodies: the reported run replayed — one pushed,
  two skipped — the reason counted and named, the reason landing on the row, a
  second press not re-registering the one already done while retrying the two,
  a corrected name then pushing, four refusals leaving the row exactly as it
  was, the email absent from the patch model, and the shipped name split)
  **with a control run**: 16 pass and **9 are REPORTED by name** rather than
  dying on the first missing attribute. **No live call is made** —
  `push_registration` is stubbed, because their API has no public DELETE and a
  verification run must not create real registrations in somebody's account.

### The form asked for one name where theirs needs two (migration 301, v9.73.3)

Reported straight after: "Can you double check the form then because it does
say first and last name so it should be pulling across - also, we want to
ensure we pull through a phone number."

- **THE PHONE ALREADY WORKED, AND SAYING SO BEAT BUILDING SOMETHING.** Verified
  by pushing a marked test registration through the SHIPPED payload shape and
  reading it back: `stored phone = '+61 400 111 222'`. It rides in
  `fields.values` under the fetched phone field id, is accepted while optional,
  and the same second POST returned the SAME id — their documented idempotency,
  re-confirmed. Nothing to fix.
- **THE FORM WAS THE MISMATCH, and the expectation was right.** StreamYard's
  registration form has First name and Last name as separate REQUIRED fields;
  ours had ONE field labelled `YOUR NAME`. So a registrant who typed one word
  left nothing to send. The two boxes are `given-name` / `family-name` and sit
  side by side, so two fields cost one line and one autofill tap — which is
  what keeps this from being real friction on the paid traffic this page exists
  for.
- **SPLITTING A STRING IS A GUESS, NOT A FIX.** At the first space it reads
  "Mary Jane Smith" as a surname of "Jane Smith", and it has no answer at all
  for a mononym. Asking for the halves is the only version that cannot be
  wrong, which is why the fix is the form rather than a cleverer splitter.
- **`name` STAYS AND STAYS AUTHORITATIVE.** The confirmation greeting, the
  reminder, the staff list and the CSV all read it, so it is stored as the
  joined whole and the halves sit beside it — no backfill, and nothing
  downstream changed.
- **A SPLIT-DERIVED PAIR IS STORED AS NULL, never as a pair.** `resolve_name`
  returns halves ONLY when both were given; a bare `name` (a browser served an
  older bundle mid-deploy — the rule `plan_report.unassigned` already keeps)
  stores NULL and the push falls back to splitting for itself. So NULL means
  "we only ever had one string", which is exactly what a pre-301 row is.
- **ONE HALF IS NOT A PAIR.** A surname box left empty IS the mononym case and
  has to read as one — storing a lone first name as a pair would push a blank
  surname, which is a 400 at their end.
- **THE HALVES ARE COALESCED WHERE `name` IS OVERWRITTEN OUTRIGHT**, the same
  call the phone already makes: `name` is always present so a correction is
  unambiguous, whereas a one-field resubmission carries no halves and losing a
  real pair to it is worse than keeping it.
- **`streamyard.resolve_push_name` IS THE ONE RULE, AND ITS OWN FUNCTION SO IT
  CAN BE CHECKED OFFLINE.** Everything else in `push_registration` talks to
  StreamYard, so four lines inline meant the fallback could only be tested by
  making a live call. **The stub CALLS it rather than retyping it** — a stub
  that reimplements the rule is measuring the harness.
- **THE STAFF CORRECTION SETS THE HALVES TOO**, or the row would keep pushing
  the old name, since the push prefers them. And the **Add surname** button is
  withdrawn once a row has both, so it only ever appears on the registrations
  taken before the form asked.
- **Verified** (the suite is 62 checks now: migration 301 applied three times
  over a populated pre-301 table with the existing row's name untouched and no
  invented halves, the downgrade dropping the two COLUMNS and never the table,
  every `resolve_name` branch, the halves reaching the row and being sent
  whole, the phone riding with them, a one-field resubmission not blanking a
  stored pair while still correcting the club, and a pre-301 row still pushing
  via the split) **with a control run**: 2 fail on the migration, **11 are
  REPORTED** and nothing crashes. **Getting that control run clean took two
  passes** — the suite's own `SELECT first_name` died on an
  `UndefinedColumnError`, and the shared stub called `resolve_push_name`
  unguarded; both are presence-checked now. **Driven in Chromium**
  (`verify_webinar_browser.mjs`: both fields with their autocomplete tokens and
  labels, both named in the validation message and marked invalid, and
  `firstName`/`lastName` on the wire rather than one string).

### The second form is StreamYard's, and the reminder that replaces it (migration 299, v9.71.5)

Reported with the campaign live: "when you enter your details it takes you to a
page where you click a link and then have to put details in again... it should
automatically go through to StreamYard and save the registration details so
that can be tracked. Where do the registrants go currently?"

- **REGISTRANTS HAVE ALWAYS BEEN TRACKED, and answering that first is what
  stopped this being built as a data-capture feature.** Every registration is a
  `webinar_registrations` row — name, email, club, phone, role, all five UTM
  tags and the fbclid — folded on `(event_key, lower(email))`, listed at
  **`/admin/super/onboarding`** under "Webinar registrations" with a CSV
  export. Nothing was going missing; the panel simply **opened collapsed**
  behind a `Show (N)` toggle, which is how a registration that landed reads as
  one that did not. It opens expanded now.
- **THE SECOND FORM IS STREAMYARD'S OWN, AND v9.71.2 PREDICTED IT EXACTLY.**
  That note read: "Whether that gate is switched on for this broadcast is a
  setting in StreamYard... **If it is on, a registrant fills a form twice** —
  the fix is a StreamYard setting, not a code change." Confirmed against the
  live broadcast: `isRegistrationEnabled: true`, and its fields are email,
  first name, last name (required) and phone (optional) — **every one of which
  our own form already collects**. So the fix is to switch that gate off in
  StreamYard, and nothing in this repo can reach it.
- **CARRYING THE DETAILS ACROSS IS CLOSED OFF, AND IT WAS MEASURED RATHER THAN
  ASSUMED.** StreamYard has an undocumented registration API
  (`POST oa-api.streamyard.com/api/public/webinars/{id}/registrations`) and the
  watch URL takes a per-registrant `?token=`, so an auto-handoff looks possible
  from the bundle. It is not: the API answers
  **`{"message":"CORS error: Origin not allowed"}`** to a preflight from
  `betterat.cricket`, so the visitor's browser cannot register there from our
  page. Server-to-server would bind the registration to OUR session rather than
  theirs, on an unversioned internal API, twelve days before the event — a
  worse trade than one setting.
- **SWITCHING THE GATE OFF COSTS EXACTLY ONE THING, so that one thing is now
  built.** StreamYard's registration is what sends its reminder; ours did not
  have one (`NOTICED, NOT BUILT` in the v9.71.2 note). `webinar.send_reminders`
  is the replacement.
- **THE WINDOW DECIDES, NOT A PINNED CRON.** The sweep runs hourly and returns
  immediately outside `REMINDER_LEAD_HOURS` (3) before the start — a one-shot
  cron at the right minute has to be moved by hand for the next event and
  misses entirely if the app happens to be restarting. It costs one indexed
  UPDATE matching nothing on all but a handful of runs in the event's life.
- **NOBODY WHO REGISTERED INSIDE THE WINDOW IS REMINDED.** Their confirmation
  went out minutes ago carrying the same link; a second one an hour later reads
  as a mistake rather than a courtesy.
- **`reminder_sent_at` IS THE CLAIM, NOT JUST THE RECORD.** The same UPDATE
  that selects the rows stamps it, so two overlapping runs cannot both email
  one person; a refusal HANDS THE CLAIM BACK and keeps its reason, so the next
  hour retries rather than one provider hiccup silently costing somebody their
  only reminder. A hard crash between the stamp and the send leaves it claimed
  and the reminder is missed — the conservative direction, since a duplicate is
  the one a registrant would notice.
- **NOTHING GOES OUT ONCE THE SESSION HAS ENDED.** A reminder landing after the
  event sends somebody to a stream that is over, which is worse than none.
- **A SEPARATE PAIR OF COLUMNS, NOT THE CONFIRMATION'S.** `reminder_sent_at` /
  `reminder_error` sit beside `email_sent` / `email_error` rather than
  overwriting them — two sends, two outcomes, so "did they get reminded" stays
  answerable independently of "did they get the confirmation".
- **`POST /club-admin/super/webinar-reminders` IS THE ESCAPE HATCH, NOT THE
  MECHANISM.** The reminder has one chance to be useful, so a "Send reminder"
  button exists for a sweep missed on the night. It runs the SAME function, so
  pressing it after the sweep emails nobody twice, and it refuses outside the
  window so it cannot fire a week early.
- **NUMBERED 299, NOT 298 — AND v9.71.5, NOT v9.71.4.** `origin/main` reached
  298 (`assoc_refresh`) and shipped its own `v9.71.4` changelog entry while
  this was in flight. **Six times now, and this is the first time the CHANGELOG
  collided in the same merge as the migration** — two files with one name is a
  merge conflict rather than a silent break, but check both. Migration 299
  re-runs the whole shared `webinar_ddl.STATEMENTS` list rather than issuing
  two lone ALTERs, and its downgrade drops the two COLUMNS, never the table —
  296 owns that.
- **Verified against a real Postgres** (`verify_webinar.py`, 232 checks: the
  DDL applied three times over a pre-297 table adding the reminder pair, an
  older registration reading as not reminded, the window at all four edges,
  nobody emailed before it opens, the late registrant and another event's
  registrant both left out, a second sweep emailing nobody twice, a refusal
  handing the claim back with its reason and the next run sending it, nothing
  after the session ends, the email's link and both timezones, the endpoint
  refusing outside the window, and the sweep asserted structurally to be
  registered on the scheduler) **with a control run**: 6 fail against the
  previous commit and the other 202 are still reported.
- **STILL ACCOUNT-SIDE, and it is the actual fix for what was reported**: turn
  registration OFF on the StreamYard broadcast. Until that is done a registrant
  fills two forms, and no code in this repo changes that.

<!-- END original CLAUDE.md L1827-2582 -->
<!-- BEGIN original CLAUDE.md L7437-7506 -->
## A search beacon's top match is NOT the club they wanted (v9.23.1, Aug 2026)

Reported off the Meta Ads page: one person typing their way to Warnbro Swans
Cricket Club in a single minute left THREE rows — "Warn" logged as a club called
"CNSW WWCF Program - Warners Bay", "Warnb"/"Warnbro" as "WA Cricket Programs -
Warnbro Community High School", and only the last as the club they wanted. Two
prospect clubs that nobody ever searched for, and one real one split three ways.

- **Cause: `club_searched` records the TOP result and nothing else.** For a
  half-typed query that is close to arbitrary — the search ranks *something*
  first and the beacon writes it down as fact. `get_searched_clubs` groups on
  it. **A beacon's top match is evidence of what the search engine did, not of
  what the person wanted.**
- **Fixed on the Wizard Clubs page ONLY, per direct instruction — the Meta Ads
  page's "Clubs searched in the wizard" table is deliberately left reporting the
  raw top match.** So `meta_ads.get_searched_clubs` is untouched and
  `wizard_club_lists.resolved_searched_clubs` reads the same beacons itself.
  The split is defensible rather than accidental: Meta Ads is a report, whereas
  this page matches a club to the Club Directory and emails its committee, so a
  guessed club there is an email to the wrong people. **The two are allowed to
  disagree, and the resolver never writes anything back.** Don't "tidy this up"
  by pointing the page back at the Meta Ads table.
- **The heavy lifting is run-collapsing, not better string matching.** A
  visitor's consecutive searches where each query is a prefix of the last (typing
  forward AND backspacing — `_same_typing_run` tests prefix in both directions)
  inside `_SEARCH_RUN_GAP` are ONE run. The run resolves to the club they went
  on to click, else the club matched by the LONGEST query they typed. Six
  keystroke beacons become one row, and the two phantoms vanish because nobody
  ever finished typing them.
- **`_query_identifies` is "does the club's name START with what was typed".**
  That is exactly what separates "warnbro swa" → *Warnbro Swans Cricket Club*
  (typing this club's name) from "warn" → "…**Warn**ers Bay" (a hit on a word
  buried mid-name that the searcher never aimed at). Under 4 characters never
  identifies anyone.
- **Prefixing the matched club is not enough — it has to prefix ONLY it.**
  Found by the verification, not by reading the code: "south" genuinely is a
  prefix of "Southern Cricket Club", and equally of "Southern Districts CC".
  `_query_is_ambiguous` checks the query against every club name these beacons
  surfaced and demotes a match that fits more than one.
- **An unresolved search is reported as the QUERY, keyed `search:<query>`** —
  never as a club, so two guesses at the same club can't merge back into a
  phantom prospect row. The arbitrary top match rides along as `guess_name`
  only. `_improve_guesses` then upgrades that guess when exactly ONE
  confidently-resolved club in the same result set starts with the query (the
  "warn" → Warnbro Swans case), and **drops the guess entirely when two fit** —
  a coin toss presented as an answer is worse than no answer.
- **`result_count` is now on the beacon** (both callers, `TrackStepRequest`,
  metadata) so ambiguity is knowable rather than inferred: a search returning
  exactly one club names it outright whatever was typed. NULL for every beacon
  sent before this shipped, which is why the retroactive rules above carry the
  historical data. Regex-matched before the `::int` cast — the metadata blob is
  free-form and one junk value would abort the cast for every row (same lesson
  as the `list_id`-as-text comparison below).
- **A query row is never directory-matched or exported.** `_directory_matches`
  filters them out before matching, so a fragment can't be handed whatever club
  happens to be spelled like it, and the create-list flow reports it as
  unmatched rather than emailing someone on a guess.
- **The Wizard Clubs page shows the search terms**, which is the real fix for
  trust: a row's club can be judged against what was actually typed. An
  unresolved row reads `Searched "Warn"` + `Maybe …`, with a Resolved /
  Unresolved filter beside the others.
- **Verified against a real Postgres** (36 checks, the reported case replayed
  beacon-for-beacon: six searches → one row, both phantoms gone, plus the
  clicked-club override, the lone fragment, the two-clubs-fit fragment, the
  single-result search, per-visitor and per-session boundaries, and the page
  refusing to export an unresolved search) — **including four that assert the
  Meta Ads table still splits that same visitor across three rows and still
  returns its original payload keys**, so the deliberate split can't be
  regressed by accident. Driven in Chromium (15 checks).

<!-- END original CLAUDE.md L7437-7506 -->
<!-- BEGIN original CLAUDE.md L7507-7573 -->
## Clubs Searched or Selected in the Wizard (migration 251, v9.23.0, Aug 2026)

The Meta Ads page names the warm prospects — "Clubs selected in the wizard" and
"Clubs searched in the wizard" — and could do nothing with them. Both tables are
now merged into one CRM tool at `/admin/super/crm/wizard-clubs` (tile on the CRM
hub) that matches each club to the Club Directory, turns a filtered set into a
BetterComms list, and reports the outreach back per club.

- **The two tables merge on the key they already share.** `get_selected_clubs`
  and `get_searched_clubs` both group on the stripped, lowercased club name and
  both already drop the rows a super admin flagged as test noise, so
  `merged_wizard_clubs` just folds them together — a club in both is ONE row
  tagged `both`. **The Meta Ads page is untouched**; nothing there changed.
- **Directory matching is guid-first, name-second.** The wizard's
  `club_prepared` beacon captures the club's real CA organisation guid, which is
  the same guid the PlayHQ crawler keys `marketing_clubs.grassroots_guid` on —
  the strongest signal, and the reason "Applecross CC" and "Applecross Cricket
  Club" land on one row. Case-insensitive name is the fallback for a beacon that
  predates the guid being captured. Same priority `twenty_sync
  ._resolve_onboarding_club` already uses.
- **"Has this club been emailed" is DERIVED, not stored.** A sent campaign
  carries its audience `list_id`, a `comms_recipients` row carries its contact,
  and a directory-exported `comms_contacts` row carries its `marketing_club_id`
  — join those three, restricted to campaigns whose audience was one of the
  lists THIS page created, and the club's whole send history falls out. **No
  send-path hook**, so a corrected or repeated send needs nothing kept in step,
  and only `status = 'sent'` counts (a failed recipient is not a contact made).
  The `list_id` comparison is made **as text**: a campaign's audience JSON is
  free-form and one non-uuid value there would abort a `::uuid` cast for every
  row.
- **`wizard_club_lists.list_id` deliberately has NO foreign key.** A super admin
  deleting an old list must not take the club's email history with it, and the
  id is still exactly what the sent campaign's stored audience holds, so the
  reporting keeps resolving after the list is gone (the row reports
  `deleted: true` instead). `list_name` is stored alongside for the same reason.
- **Export follows the Club Directory's own rules** rather than a second set —
  never an `excluded` club, never an unsubscribed contact, every new contact
  linked back to its directory club (so `{{club}}` and the per-recipient
  unsubscribe resolve) and `exported_at` stamped so the Directory badge stays
  accurate. An existing address is reused, never re-created and never
  un-suppressed.
- **An un-named generic mailbox gets `first_name = "Committee Members"`**
  (`GENERIC_FIRST_NAME`). A club address is read by whoever is on the committee
  this year: blank renders "Hi ,", and a person's name would be a lie.
- **The browser sends club KEYS, never emails.** The server re-reads the
  directory and takes addresses from its own data, so a stale or tampered
  payload cannot introduce a recipient the club does not hold — the same rule
  the Directory's own "create a list from this selection" follows.
- **A tick never targets a hidden club.** `selectedRows` is intersected with
  what is on screen, and with nothing ticked the button acts on the whole
  filtered set — "create a list from what I picked" has to mean what it says.
- **Filters**: search, source (selected / searched), progress (Registration
  completed / Not completed / Reached terms — read off `furthest_step`, and a
  searched-only club has no step, so "Not completed" is the absence of the
  completed label) and Emailed / Not emailed. Sort by club, last seen or
  contacts. Select-all is scoped to the shown rows.
- **Verified against a real Postgres** (47 checks: the merge, guid and name
  matching, the emailable count excluding an opt-out and a no-email contact, the
  "Committee Members" greeting, the excluded/unmatched clubs reported rather
  than dropped, a failed recipient not counting, an unrelated list's send not
  reading as outreach, a junk `list_id` not breaking the report, re-export
  minting no duplicate person, a deleted list keeping its history, and the route
  bodies) with **migration 251 applied three times to a populated table**, and
  **driven in Chromium** (34 checks: every filter incl. Registration completed,
  both sort directions, select-all, the tick-survives-filtering rule, the exact
  create-list payload, no page errors, no overflow at 390px).

<!-- END original CLAUDE.md L7507-7573 -->
<!-- BEGIN original CLAUDE.md L15249-15329 -->
## Public self-serve trial signup + ad attribution (v8.72.0, Jul 2026)

The Meta ad campaign's destination: the internal self-serve trial registration
(`routers/self_serve_trial.py`, previously Super-Admin-only) went public.
**`routers/public_self_serve.py`** (`/public/self-serve/*`, unauthenticated)
re-registers the SAME step handlers (they're plain coroutines; the auth gates
live on the internal router's constructor) via `add_api_route` for identical
steps, and hand-wraps only `status` / `verify-email/send` / `prepare` /
`verify-email/check` / `submit` where public behaviour differs. Still behind
the `self_serve_registration_enabled` platform flag (the whole router 404s
while it's off — merge-safe ahead of campaign launch). The internal
`/self-serve-trial/*` router is untouched.

- **Light guardrails (per direct instruction — auto-approve, no review
  queue)**: per-IP `rate_limit.enforce` caps on search/prepare/send/check/
  submit layered over the shared per-email limits (the email-only lockout was
  otherwise a public DoS vector on a victim's email); a honeypot `website`
  field on prepare+submit (non-empty → plausible fake success, nothing
  created); a minimum-fill-time check (`form_started_at`, <4s ⇒ generic 422,
  negative deltas ignored so clock skew can't false-reject). CAPTCHA
  deliberately NOT added (needs an account to provision; fast-follow if abuse
  appears). The OTP email step is the real gate.
- **Error tightening**: the public `verify-email/send` wrapper swallows the
  raw provider error (the internal route's "TIGHTEN BEFORE PUBLIC LAUNCH"
  note) → generic message; real error still logged. Known accepted public
  surfaces (documented in the router docstring): `verify-email/status` is an
  is-this-email-mid-verification oracle (low value); submit's 500 carries the
  org/user support reference on purpose.
- **Auto-login**: public submit mints the session cookie itself
  (`create_session_token`/`set_session_cookie` — the primitive the internal
  `login-as` endpoint documented as "what a future public flow will call") and
  returns `redirect: "/admin"`; replays re-login the same registrant. Sets
  `bs_pending_fresh_login` client-side so the setup wizard auto-open fires.
- **Attribution (migration 161)**: `organisations.signup_source`
  (`self_serve_ad` when the browser's first-touch had a campaign/click signal,
  else `self_serve_organic`; NULL for every non-public onboarding) +
  `organisations.signup_attribution` JSONB (the `visitor.js getAttribution()`
  payload, key-allowlisted + clipped server-side). Written best-effort AFTER
  the shared submit commits — an attribution hiccup never fails a
  registration. Signup timestamps come from `self_serve_idempotency_keys`
  (orgs have no created_at).
- **Meta Pixel / CAPI**: `meta_capi.py` refactored — generic `_send_event`,
  `send_lead_event` re-expressed on it, new `send_complete_registration_event`
  ($399/AUD, `self_serve_trial` category). Public `prepare` fires a
  server-side Lead (browser fires the matching pixel Lead with the shared
  eventId — a picked club is a lead even if they stall); public `submit`
  fires CompleteRegistration browser+server (the campaign's optimisation
  event) + GA4 `sign_up` + a `conversion` usage-event breadcrumb.
- **Frontend**: `/trial` (`pages/marketing/Trial.jsx`, in the OG map; its
  sitemap entry in `seo.py` stays COMMENTED OUT until full launch). HIDDEN
  while the flag is off (redirects to `/` — briefly flipped to
  public-with-contact-fallback on Jul 17, reverted the same day per direct
  request); flipping the flag on makes the page AND signup live with no
  deploy. Meta's ad-review crawler (Prineville/Luleå/Clonee data-centre
  IPs, carrying the ad UTMs) hits this URL when ads are created — reads as
  "visits" on the Usage page, not real users —
  hero-first single-CTA landing page opening `SelfServeTrialModal` with the
  new **`publicMode` prop** (NOT `public` — reserved word when destructured):
  switches the api.js family to `publicSelfServe*`, sends honeypot/
  fill-time/attribution/visitorId/meta on the wire, skips the admin-only
  sync-log polling + login-as button, success screen → redirect to `/admin`
  after ~1.2s (lets pixel beacons out). ViewContent fires ref-guarded (once
  per visit, StrictMode-proof).
- **Ad → lead-score report**: `GET /club-admin/meta-ads/ad-signups`
  (routers/meta_ads.py) — every org with `signup_source`, its attribution,
  trial/paid modules (via `twenty_sync._module_split`), and the CACHED
  `marketing_clubs.engagement_score` via LEFT JOIN on `existing_org_id`
  (never a live `_engagement()` per row; an org registered while Twenty was
  unconfigured has NO MarketingClub row → "not yet scored" in the UI). Panel
  on `SuperMetaAds.jsx` with per-campaign rollup + cost-per-signup.
- **Launch preconditions (config, not code)**: flip
  `self_serve_registration_enabled` ON; set a real `email_provider` (defaults
  to `console` — OTP never sends!) + the SPF/DKIM/DMARC DNS still pending per
  the Public Domain note; Twenty configured so `push_self_serve_registration`
  lands the Hot-100 Lead. Rate limiter is in-memory single-process (fine for
  the single-uvicorn deploy).
- **Local-dev quirk** (not prod): `Base.metadata.create_all` doesn't add the
  `gen_random_uuid()` server defaults some raw-SQL migrations set (e.g.
  `org_module_subscriptions.id`), so a fresh ORM-created DB needs those
  defaults added by hand before the lifespan module backfill runs.

<!-- END original CLAUDE.md L15249-15329 -->
<!-- BEGIN original CLAUDE.md L15330-15509 -->
## Meta Ads HQ — Club Selected stage, stale "last updated", undercounted registrations, per-campaign pacing (migration 200, Jul 2026)

Four fixes to `/admin/super/meta-ads`, from live feedback.

- **New "Club selected" funnel stage.** `compute_funnel()` used to jump
  straight from `landing_page_views` to `leads` ("Started registering
  (Meta-reported)") — the same click-a-club moment, but only Meta's own
  self-reported number. A new `get_club_selected_count()` counts distinct
  Meta-driven visitors who fired the wizard's `club_prepared` beacon (same
  signal `get_selected_clubs`/`get_searched_clubs` already use, scoped to
  Meta traffic via `_META_VISITOR_SUBQUERY`) and `compute_funnel()` now takes
  it as a `club_selected` param, inserted as its own stage between
  `landing_page_views` and `leads`. It's a real, ours-not-Meta's count of a
  genuine buying signal — picking a club even without finishing — tracked
  even for visitors who dropped off immediately after.
- **"Last updated" was frozen after the first refresh of the day.**
  `meta_ad_snapshots.created_at` is set once on INSERT; `upsert_snapshot`'s
  `ON CONFLICT DO UPDATE` never touched it, so every later same-day refresh
  (the daily job, a manual "Refresh now") updated the numbers but not the
  timestamp the page reads for "Last updated". Migration 200 adds
  `updated_at` (backfilled from `created_at`), `upsert_snapshot` now sets it
  to `NOW()` on both the INSERT and the `DO UPDATE` branch, and
  `get_latest_summary` reads it back instead of `created_at`.
- **"Free trial registrations" undercounted real completions.**
  `get_registration_count()` only counted a signup if its
  `signup_attribution.utm_content` exactly matched an ad hand-mapped in the
  hardcoded `AD_DESTINATIONS` dict — a new ad/creative built in Ads Manager
  needs its `utm_content` added there by hand before a real registration
  through it counts, and until then it silently reads as if nobody
  registered. Added `CAMPAIGN_UTM_NAMES` (each campaign's own canonical
  `utm_campaign` string, identical across every ad in it per
  `docs/meta-ad-campaign-self-serve.md` §4's naming convention) and a shared
  `_attribution_matches_campaign()` that counts a signup if EITHER its
  `utm_content` is mapped to this campaign OR its `utm_campaign` matches the
  campaign's own name — the latter needs no AD_DESTINATIONS entry, so a
  brand-new ad counts correctly the moment it's built off the right
  destination-URL template. `get_registration_count()` and the ad-signups
  report (`routers/meta_ads.py::ad_signups`) both route through this one
  function now instead of two hand-matched checks that could disagree.
- **Headlines/pacing notes judged every campaign against the CURRENT one's
  plan.** `CAMPAIGN_BUDGET_AUD`/`CAMPAIGN_LENGTH_DAYS` were flat constants
  fed into `build_insights()` and the KPI "Spend $X of $750"/"~30 days from
  launch" display regardless of which campaign the header's picker had
  selected — so switching to an older, finished campaign (a different real
  budget per the campaign doc) judged its pacing against the current
  campaign's $750/30-day plan instead of its own, producing an "Overspending
  the budget pace" / "Under-pacing" headline that didn't apply to the
  campaign actually on screen. New `CAMPAIGN_PLANS` (campaign_id →
  (budget, length_days)) + `_campaign_plan()` resolve the ACTIVE campaign's
  own numbers; `get_latest_summary` threads them through everywhere the
  flat constants used to be, falling back to `CAMPAIGN_BUDGET_AUD`/
  `CAMPAIGN_LENGTH_DAYS` for a campaign not yet added to the map. The
  per-endpoint `days` lookback defaults (registration funnel, selected/
  searched clubs — a report window, not a budget figure) are untouched.

### Counting-since cutoff + broader registration matching (migration 201, Jul 2026)

Follow-up the same day: the "Club selected" stage above (17) read LOWER
than "Started registering (Meta-reported)" (20, 117.6% "continued"), and the
registration-wizard funnel showed "Club selected" (25) higher than "Club
searched" (13, 192.3%) — both impossible in a real funnel, the tell that
early/test traffic before the campaign was actually clean was still baked
into every number. Separately, "Completed registrations" read 1 when it
should have read 2 (two real signups, "Alvie" and "Altona North"), per
direct correction.

- **A super-admin-settable "counting since" cutoff** excludes data from
  before it out of the on-site funnel/table numbers AND Meta's own campaign
  insights — but deliberately NEVER the "Free trial registrations" KPI,
  which always counts every real completed registration however long ago it
  happened (a genuine registration must never disappear from the books just
  because the reporting window reset). `platform_settings.get_meta_ads_since`/
  `set_meta_ads_since` store an ISO datetime in the existing JSONB singleton
  (key `meta_ads_counting_since`, no schema migration needed for the setting
  itself). `meta_ads.py` resolves it into a `_counting_since` ContextVar
  alongside the active campaign (`_use_active_campaign` now sets both) so the
  many no-`db` helper functions can read it via `_since()`.
- **DB-side windows**: `_SINCE_LOWER_BOUND` — `GREATEST(NOW() - (:days *
  INTERVAL '1 day'), COALESCE(:since, '-infinity'::timestamptz))` — replaces
  every `NOW() - (:days * INTERVAL '1 day')` bound across
  `_META_VISITOR_SUBQUERY`, `get_club_selected_count`,
  `get_registration_step_funnel`, `get_selected_clubs`, `get_searched_clubs`
  (both the beacon/ack/registration sources and the meta-visitor detection
  subquery they all embed). A cutoff only ever narrows the window, never
  widens it past the requested `days` — `GREATEST` always picks the more
  recent bound.
- **Meta-side numbers** use `_date_range_params()`: the ordinary
  `date_preset: maximum` when no cutoff is set, else a `time_range` from the
  cutoff's DATE (Meta's insights API has no hour precision, unlike our own
  usage_events) through today. Threaded into `fetch_campaign_totals`,
  `fetch_per_ad`, `fetch_daily_trend`, `fetch_ad_daily_trend` — so a cutoff
  resets Meta's own impressions/clicks/LPV/spend/leads too, not just the
  on-site funnel. These come from STORED snapshot rows on ordinary page
  load, so a cutoff set purely via migration/lifespan-seed doesn't visibly
  change them until the next `run_snapshot()` (the daily job, or Refresh
  now) — the UI's own "Reset from…" control (below) triggers one
  immediately so the change is visible without waiting.
- **Migration 201** seeds the initial cutoff (2026-07-28 06:00
  Australia/Perth) once, guarded by a SEPARATE `meta_ads_counting_since_seeded`
  marker rather than by whether the value itself is present — so a super
  admin later clearing the cutoff from the UI (back to unfiltered lifetime
  numbers) can't have it silently reinstated by the next app restart
  re-running the idempotent lifespan mirror.
- **UI**: a "Counting since {time} (Perth)" line under the campaign picker
  in `SuperMetaAds.jsx`'s header, with "Reset from…" (a `datetime-local`
  input, submitted as Perth-offset `+08:00`) and "Clear". Backed by `GET`/
  `POST /club-admin/meta-ads/counting-since` — POST re-runs `run_snapshot`
  (best-effort, like Refresh now) before returning the fresh summary, and
  the frontend re-pulls every panel (`load()`) since the DB-windowed
  numbers change immediately regardless of the Meta re-pull's success.
- **Registration matching broadened a third way.** `_attribution_matches_campaign`
  now also accepts a plain Meta click signal (a fb/ig/meta `utm_source`, or a
  facebook/instagram `click_source`) as a last-resort match, alongside the
  existing exact `utm_content`/`utm_campaign` checks — a genuine
  Meta-driven registration shouldn't silently vanish from the count just
  because its UTM tags don't exactly match a hand-maintained mapping. In
  practice only one campaign has ever been live at a time, so "a Meta click
  happened" is a good enough stand-in for "it was THIS campaign" once the
  more precise checks come up empty. `get_registration_count` remains
  completely unwindowed by the counting-since cutoff (unchanged from the
  fix above). **If a real registration still doesn't count** after this
  (e.g. its `signup_attribution` is genuinely null — no UTM/click signal
  captured at all), the existing manual `+`/`-` adjustment on the "Free
  trial registrations" KPI card (with a note) is the documented way to
  correct it — it was already built for exactly this "our tracking didn't
  capture it" case, not a new addition here.

### The cutoff over-applied to the lead tables, a conflated Meta "leads" figure, and a shared-IP rate-limit bug (Jul 2026)

Immediate follow-up, from live feedback on the fixes above: "Clubs
selected"/"Clubs searched" had emptied out to the cutoff window when they're
meant to be a standing follow-up list, "Club selected" (14) read LOWER than
Meta's own "Started registering" (20, 142.9% "continued"), and the wizard
funnel showed "Club selected" (18) higher than "Club searched" (13,
138.5%) — backwards for a funnel where selecting requires searching first.

- **The "Clubs selected"/"Clubs searched" TABLES are no longer windowed by
  the counting-since cutoff.** Only the funnel STAT counts
  (`get_club_selected_count`, `get_registration_step_funnel`, Meta's own
  campaign insights) reset with the cutoff — these two tables are a
  follow-up/lead-management list ("who do we chase up"), and a super admin
  resetting the funnel to a clean baseline still wants every past lead
  listed, not dropped from view. `_meta_visitor_subquery(bound)` is now a
  factory so both a since-aware (`_META_VISITOR_SUBQUERY`, funnel stats) and
  a plain days-only (`_META_VISITOR_SUBQUERY_PLAIN`, the tables) variant
  share one template instead of drifting. The router/frontend default window
  for these two endpoints also grew from 30 to 365 days (server caps at
  730, new `TABLE_DAYS_DEFAULT`/`TABLE_DAYS_MAX` in `routers/meta_ads.py`) —
  "I want to see all the clubs selected and searched for."
- **Meta's own "leads" figure (campaign["leads"], "Started registering
  (Meta-reported)") was conflating two funnel stages.** `_LEAD_ACTION_TYPES`
  used to sum BOTH the genuine `lead` action (fired at club-pick, step 1)
  AND `complete_registration` (fired at the final step) into one number —
  double-counting every completer and inflating the figure above our own
  real "Club selected" count even once both were scoped to the same date
  window. Trimmed to just the Lead action types; CompleteRegistration stays
  tracked separately via `get_registration_count()` (unchanged), never
  blended back in.
- **`/track-step`'s rate limiter was keyed by IP, starving beacons across
  visitors who share one.** The likely cause of "more people selected a club
  than ever searched for one" in the wizard funnel: `handleClubClick`
  (`Trial.jsx`) only ever fires `club_prepared` for a click on a search
  result row, which by construction can't happen without `club_searched`
  having already fired for that same visitor — so a genuine per-visitor gap
  shouldn't be possible. But `/track-step`'s limiter was keyed by
  `client_ip(request)` at 60/hour, shared across every beacon type AND every
  visitor behind that IP — and Meta ad-click traffic disproportionately
  arrives via the Facebook/Instagram in-app browser's own proxy and mobile
  carrier CGNAT, both of which put MANY distinct real visitors behind one
  apparent IP. A busy shared IP could exhaust the quota, silently dropping
  a *different* visitor's beacon (fire-and-forget, no retry) — and because
  `club_searched` fires earlier and more often per visitor than the
  one-shot `club_prepared`, it's the more likely of the two to get starved
  out from under someone else's traffic first. Now keyed by `visitor_id`
  when present (falling back to IP only when storage is blocked and no
  visitor_id was sent) — unlike `/search` (which genuinely needs an IP-based
  cap to protect the CA upstream API regardless of who's asking), `/track-
  step` only ever writes to our own DB, so there's no abuse-surface reason
  to keep the shared-IP keying that was causing this.

<!-- END original CLAUDE.md L15330-15509 -->
<!-- BEGIN original CLAUDE.md L15510-15559 -->
## Usage tracking — session duration, time on page, visitor journeys (migration 165, v8.75.0, Jul 2026)

`usage_events` had club, page, and UTM/campaign granularity but nothing on how
long a visitor actually stayed anywhere, and no built-in ordered-journey view
(see the earlier "Data Source Topology"-style investigation this session did
into what the table could and couldn't answer). Both gaps are closed without
a new table:

- **`usage_events.time_on_page_ms`** (migration 165) is filled by a new
  `page_exit` event, not by the existing `page_view` row. `usePageView.js`
  fires it via `navigator.sendBeacon` on `pagehide` and on `visibilitychange`
  going hidden (covers both real navigation/tab-close and a mobile browser
  backgrounding the tab without ever firing `pagehide`), and again on every
  route change to close out the page just left. `POST /usage/event/exit`
  (`routers/usage.py`) writes it; clamped server-side to 24h so a stuck timer
  (laptop asleep, tab backgrounded for hours) can't skew an average.
- **Session duration is computed on read, not stored.** A "session" is a
  visitor's `page_view` timestamps grouped on a ≥30-minute gap (the
  industry-standard boundary); duration is the span between first and last
  page_view PLUS the final page's own `time_on_page_ms` (matched by visitor +
  path + nearest-following `page_exit`) — without that tail, a single-page
  bounce session always reads 0ms even if the visitor read the page for a
  minute before leaving. `GET /club-admin/usage/session-duration` returns
  avg/median session length, a length distribution, and top pages by average
  dwell time; surfaced as a new "Engagement" panel on the Usage page.
- **`GET /club-admin/usage/journey?visitor_id=`** reconstructs one visitor's
  actual ordered page-path, split into sessions, each step carrying its
  matched dwell time and whatever UTM/campaign tag was on it — every other
  Usage endpoint aggregates across visitors, this is the only one that
  replays a single visitor's route through the site. Surfaced automatically
  on the Usage page: typing (or deep-linking with) a visitor UUID into the
  existing search box now shows a "Visitor journey" panel above the regular
  aggregate views.
- **Campaign-capture fix, found while building this**: a club outreach
  link's UTM tags are applied by `comms.py::_apply_utm`, keyed on `utm_id`
  (the recipient club's `marketing_clubs.utm_code`) plus the sending
  campaign's own `utm_source`/`medium`/`campaign`/`content`. The old skip
  logic gated the WHOLE campaign-params block behind "does the link already
  have `utm_source=`" — so a template that hand-placed
  `{{utm_source}}={{utm_code}}` (a documented per-club merge-var pattern)
  silently dropped `utm_campaign` too, even though only `utm_source` was
  actually already present. Now each UTM key is checked and added
  independently. Separately, `usePageView.js` used to send only the
  visitor's STICKY first-touch `utm_campaign` (`getAttribution()`) — a
  returning visitor clicking a brand-new campaigned link would have that
  click's `utm_id` recorded fresh but its `utm_campaign` reported as
  whatever their first-ever visit happened to carry. `visitor.js` gained
  `getCurrentUtm()` (a non-sticky parse of the CURRENT URL's own UTM params),
  which now wins over the first-touch snapshot whenever present.

<!-- END original CLAUDE.md L15510-15559 -->

## v9.110.11: trial extension request on /trial

A registered club whose public page is paused (inactive, or BetterStats/Core not live, so `clubs._public_blocked`) used to be sent to `ClubInactive` ("Club page paused") when picked on `/trial`.

- `self_serve_trial.search_clubs` adds `already_registered_paused` per result via `_public_page_paused`, which re-reads the club with `module_subscriptions` loaded (`org_core_live` fails open on unloaded rows). The internal super-admin search shares the function and just carries the extra key.
- `Trial.jsx` `handleClubClick`: registered and paused opens `ExtensionRequestModal`; registered and live still navigates to the slug; unregistered still opens `ClubActionModal`. Paused wins over the slug check.
- `POST /public/self-serve/request-trial-extension` (same flag-gated router, 10 per hour per IP counting rejected posts). Requires club, name, email shape, phone of 8 to 15 digits, role and message. Saves a `club_onboarding_requests` row (`source = trial_extension_request`, no migration, no CRM deal since the club already has one) BEFORE emailing, then sends one email per address in `TRIAL_EXTENSION_NOTIFY` (jack@ and elton@bettersports.com.au), reply-to the requester, all fields HTML-escaped.
- No live provider (console) or every send failing returns 503 with the support address; the saved row stays for staff. Not a thank-you (rule 26).
- Not covered: a club locked by `password_protect_reason = trial_ended` (the 423 PIN page) keeps its own `request-unpause` form.
- Proof: `backend/verification/verify_trial_extension_request.py` (real Postgres, shipped route bodies; control run against the previous commit reports the flag MISSING and the endpoint absent). UI driven in Chromium with the API stubbed: exact request body, live and unregistered paths unchanged, 390px no overflow.

## v9.112.1: the extension request grants 7 days once

Follow-up to v9.110.11. A first request from a paused club now extends it straight away instead of only notifying.

- `public_self_serve._grant_extension` resolves the club on the server (`find_matching_organisation` plus `_reclaimable_existing`, then `self_serve_trial._paused_org`), never from the slug or id the browser sends. It grants only when: page paused, `is_active`, the Core row is status `trial` and the master `subscription_status` is live, and no earlier `trial_extension_granted` row exists for that club. Then `module_subscriptions.extend_trial_for_org(days=TRIAL_EXTENSION_DAYS, reset_start=True)`, the same function the sales "Extend Trial" uses, so every module on trial moves together.
- "Once" is remembered by the row's `source` (`trial_extension_granted` against the resolved org id; anything else is `trial_extension_request`). No migration. The extension and its row commit together, before the email.
- The reply carries `extended`, `extension_days`, `trial_ends_at` and the club's own `club_slug`; the modal shows the right thank-you and a link to the club page. `GET /public/self-serve/status` returns `trial_extension_days` for the intro copy.
- A granted extension with no live email provider still answers ok (it is true and saved); a request that was NOT granted and could not be emailed is still a 503.
- Accepted risk: the form is unauthenticated, so anyone who types a paused club's name gets that club one 7 day extension. The cap is once per club plus the 10 per hour IP limit. Change `TRIAL_EXTENSION_DAYS` in one place.
- Proof: `backend/verification/verify_trial_extension_request.py` (37 checks; the control run on the previous code fails the 15 new-behaviour ones with no crash). UI in Chromium: both replies, exact link target, 390px.

## v9.142.3: a club whose trial ended is treated like a club we have never seen

Before the returning-clubs email goes out. An expired-trial club used to meet "Club page paused" on its address and the "Request trial extension" form on /trial. Now it gets what a club with no history with us gets, and can register again.

- One test, `auth.modules.trial_lapsed(org, subs)` (and `org_trial_lapsed(org)` for a club loaded with its rows). It mirrors `club_teaser_link.LAPSED_TRIAL_ORG_SQL`: no `stripe_subscription_id`, a trial row past its end, nothing `active` or `past_due`, no trial still running (a NULL end is open-ended and never lapses). It adds two conditions the SQL does not have: `is_active` and the org-level `subscription_status` must be live, so a club staff paused on purpose stays paused. Keep the Python and the SQL in step.
- `clubs.get_club_by_slug` answers 404 (not 403) for a blocked club that is lapsed, so `useClub` sets `notFound` and the page shows the "Not on BetterCricket yet" variant of `ClubInactive`, the same as an unknown slug. Other blocked clubs (switched off, cancelled, paused, paying, Stripe, master switch) stay 403 and "Club page paused". No frontend change was needed.
- `self_serve_trial._reclaimable_existing(..., lapsed_is_new=True)` returns None for a lapsed club, so `search_clubs` reports `already_registered` false and `already_registered_paused` false, `prepare_club` and `submit` no longer 409, and the teaser claim (`/trial?teaser=`) opens the register wizard. Submit reuses the same club row (`_onboard_club_core` upserts on the CA id): Core and chosen modules re-trial, old admins and their primary flag stay, nothing is deleted.
- The extension request still works as before: `public_self_serve._grant_extension` passes `lapsed_is_new=False`. The /trial UI no longer reaches it for a lapsed club, so the automatic 7 day grant (v9.112.1) is now reachable only by a direct POST. A club that is switched off or cancelled is not extended automatically anyway, and the modal copy ("trial has ended") is wrong for those two. Retiring the grant and fixing that copy is a separate decision.
- Accepted risk, said plainly: registration proves only an email code. A lapsed club has an admin, and the old protection ("anything with an admin stays protected") is deliberately lifted for this one case, so a stranger can register onto a lapsed club's row and become an additional admin, while the earlier admins keep theirs. Paid, Stripe, switched-off and cancelled clubs are still protected.
- The "Not on BetterCricket yet" button goes straight to `/trial?club=<name>` (`ClubInactive`, `notfound` variant only; a lapsed club and an unknown slug are both 404 and cannot be told apart there, so every not-found club gets it). `Trial.jsx` seeds its search box from `?club=` (first 100 chars), so the search runs on arrival. The paused variant (403) still goes to `/contact?club=`. While `self_serve_registration_enabled` is off `/trial` redirects to `/contact` and the name is dropped. Browser suite: `frontend/verification/verify_club_not_found_cta_browser.mjs` (9; control on the previous code fails the link and the prefill).
- Proof: `backend/verification/verify_lapsed_trial_is_new.py` (43 checks, real Postgres, shipped route bodies, a real `submit` with only CA, address, verification and the sync kick-off stubbed; the control run on the previous code fails the 14 expired-trial checks and none of the 29 that guard the other cases). `verify_trial_extension_request.py` (37) has one check changed to the new search result; `verify_player_page_dashboard.py` (130) is unchanged.

## v9.142.6: a lapsed club registering again is flagged for a personal follow-up, and an earlier admin may register again

Follows v9.142.3 (a lapsed club registers like a new one, onto the same club row). Asked for: pick up the new registrant, read the club's last 24 hours, and say whether anyone needs to follow up personally. Decided with the owner: email Jack and Elton plus a note on the deal, and EVERY returning club is flagged (the 24 hour read is context, not a filter).

- `services/returning_club_followup.py`. `capture_before(db, matched)` runs in `self_serve_trial.submit` BEFORE the user and membership are created (after that the new admin is on the club and the trial rows are overwritten). It answers None unless `trial_lapsed(...)`, so ordinary registrations skip everything, and a failure there is logged and never blocks a registration. It captures the earlier admins (name, email, primary), first registration date (earliest `self_serve_idempotency_keys` row), trial end and modules.
- `run(...)` is a background task queued right AFTER the CRM sync task (background tasks run in order, so the deal exists). It never raises. It reads the window `[registered_at - 24h, registered_at)` from `usage_events` (the registrant's own visitor id, the club's `org_id` and the earlier admins' `user_id`, `club_prepared` and `club_searched` beacons by `metadata->>'club_org_id'`), `club_onboarding_requests`, `email_events` opens and clicks for the admins and the registrant, and `crm_activities` for the club's deals. `page_exit` and `heartbeat` rows are left out. Each read is its own try, and a failed read is reported as "Could not be read" and never shown as "Nothing recorded".
- Output: one email to `STAFF_NOTIFY` (`jack@` and `elton@bettersports.com.au`, reply-to the registrant; `public_self_serve.TRIAL_EXTENSION_NOTIFY` is now the same tuple) and the same text as a `crm_activities` note (`meta.kind = returning_club_registered`) on the club's platform deal, with a closing line saying whether staff were emailed. The console provider is a visible failure in the note, never a send (rule 26). A new person (email not among the earlier admins) is linked with `ensure_deal_contact(force=True)` and becomes the point of contact; the earlier contact stays linked. The CRM sync leaves an existing contact alone, which is why this is needed.
- Platform deals hang off the directory row (`marketing_club_id`), not `organisation_id`, so the deal is found by either.
- Bug caught by the suite: a failed read rolls the session back, which expires the loaded deal; reading `deal.id` afterwards raised `MissingGreenlet` AFTER the email went and BEFORE the note was written. The run now carries ids, not objects, and re-reads the deal (rule 12).
- The earlier admin of a lapsed club may now register again with their OWN email (they were stopped by `EMAIL_TAKEN_MESSAGE`, and a logged-in admin cannot start a trial while Core is not live). `sst._returning_admin_user(db, matched, email)` is the one test: the club is a `trial_lapsed` trial AND the email belongs to a `club_admin` membership of THAT club. It applies in `validate_admin` (the request now carries `org_id` and `club_name`; the reply carries `returning_admin`; their "email taken" and username errors are dropped, every other error stays) and in `submit`.
- For that person `submit` makes no User, adds no membership, asks for no password and does not touch their password, username or profile. The trial restarts on the same row as for anyone. It returns `returning_admin: true` and `user_id: None`, and the idempotency key stores `user_id = None` too, so a replay cannot sign anyone in either. The public route sets no session cookie and answers `redirect: "/login"`. DELIBERATE: the email code is 4 digits, valid 24 hours, bound to the address and not to the browser (`self_serve_verification`), which is enough to create an account and too weak to open an existing one. They sign in with what they have, or "Forgot your password?" on the sign-in page.
- Still refused (checked beside it): any other account's email, an admin of a different club, an admin of a club that is not a lapsed trial, a member who is not an admin, an unverified email, no Terms tick. The form's name and mobile are what the CRM contact and the staff email use (newer than the account).
- Accepted leak: the details check says `returning_admin` before the email code, so someone who knows an admin's email and the club can learn that address is an admin of that lapsed club. The existing "email taken" message already says the address has an account.
- Wizard (`SelfServeTrialModal.jsx`): a welcome-back note replaces "password is set later", the password boxes are hidden, the button is live without one, and a returning admin gets a "Your trial has restarted. Go to sign in" card and is NOT redirected into /admin. The Meta pixel and CAPI still fire (a real re-registration).
- Accepted: no migration, no table. Nothing here changes what a club pays.
- Proof: `backend/verification/verify_returning_admin_reregister.py` (27 checks, real Postgres, shipped `validate_admin`, `submit` and the public `submit`; the control run on the previous code fails 15 and reports, none crash) and `frontend/verification/verify_returning_admin_browser.mjs` (15 checks in Chromium, API stubbed: club on the wire, no password boxes or password sent, sign-in card, no redirect into /admin, new person unchanged, 390px; control on the previous wizard fails the 7 returning checks). `backend/verification/verify_returning_club_followup.py` (34 checks, real Postgres, the shipped `submit`, the real CRM sync and the real follow-up; the control run on the previous registration code fails the 21 follow-up checks and none of the controls: a brand new club queues nothing, emails nothing, writes no note; a replayed submit queues nothing). `verify_lapsed_trial_is_new.py` (43) and `verify_trial_extension_request.py` (37) unchanged.


## v9.142.5: Meta Ads HQ leads with the money figures

The page had grown to 1,700 lines with the figures that matter (paid clubs, revenue, return) not on it at all. Front-end reorganisation; the only backend change is the default campaign id in `config/settings.py`, now BC_AU_Trial_CBO_Sep2026 (`120251284365570121`, A$15/day CBO, 7 ads when checked on 10 Nov 2026).

- New `pages/admin/metaAdsKpi.js` (pure functions) and a `KpiStrip` at the top: Spend, Trial signups, Cost / trial, Converted to paid, Revenue (est.), ROAS, with Trial to paid and Webinar regs beneath. Each tile is tagged Meta-reported or Our tracking, with its caveat as a tooltip.
- The brief said "the service already computes `roas`". It computes signups times 399 over spend (`build_streams`), not paid clubs times 399, so the strip computes its own from `/ad-signups`. The brief's Spend and Cost / trial also read campaign spend, which covers both products; Cost / trial and ROAS use the trial stream's spend, and Spend shows the campaign total with the split in its hint when webinar ads have spent.
- There is no date-range selector, only counting-since. It narrows Meta's spend but not the registration count, so the strip withholds cost and ROAS when signups pre-date it (rule 58).
- Creative table gained Converted and ROAS, joined client-side from `/ad-signups` by `utm_content`. The `Sells` column was kept: it is the stream label, not a duplicate of Converted. The Winner / Laggard chips live on the ad cards, which stay under the table.
- Demand sections are one block, Where it's coming from, with four tabs. Counting-since sits above the strip, token health is one pill, the four daily charts are behind a toggle (the older streams suite now opens it first). Signups table gained a Paid? column with `paid_modules`.
- Found, not fixed: none of the seven live ads are in `AD_DESTINATIONS`, and the Meta tools available here do not expose destination URLs or `url_tags`, so their `utm_content` values could not be read. See rule 59. `CAMPAIGN_PLANS` has no entry for the new campaign, so its budget bar uses the A$750 / 30 day fallback against A$1,700 spent.
- Proof: `verify_meta_ads_kpi_browser.mjs` against the real page with the API stubbed (55 checks, 390px overflow checked, screenshots read); control run on the previous page fails 46 and reports the rest without crashing; `verify_meta_ads_streams_browser.mjs` still 57 of 57.


## v9.142.6.1: BC_AU_Trial_CBO_Sep2026 gets its tags, its plan and a fresh start

After the Meta Ads HQ headline strip (v9.142.5). The campaign was restarting at A$15/day, so its A$1,700 of earlier spend and signups under the Sep tags had to stop counting.

- `AD_DESTINATIONS` maps four of the campaign's ads to new `utm_content` values and `CAMPAIGN_UTM_CAMPAIGNS` gives the campaign its own `utm_campaign`, `BC_AU_Trial_CBO_Sep2026`. Without it the campaign matched nothing but the loosest fallback, and any ad that reused an old tag was excluded outright. The new tag is a known tag of this campaign, so it is also refused by the OLD campaign's count instead of leaking into it.
- `CAMPAIGN_PLANS` is A$450 over 30 days (15 x 30). `CAMPAIGN_ANNOTATIONS` carries a 10 Nov 2026 "Fresh start" marker, which is what makes pacing and the since-the-change figures start at the restart.
- Counting-since is a platform setting and was not set in code. It still has to be reset by hand on the page (Reset from 10 Nov 2026), or Meta's spend keeps reading from the old start. Registrations are never narrowed by it; the new tag is what restarts that count.
- The Ads Manager side (editing the live ad's URL parameters) is not code. The Meta tools available cannot edit a published ad's tags, only replace the ad, so it was handed to a session with screen control. The exact parameters are in `docs/meta-ad-campaign-self-serve.md` 4b.
- Found: the three video ads (V1, V3, V5) show WITH_ISSUES because their reels were removed ("the reel you selected for your ad is not available"). They cannot deliver until the videos are re-uploaded. Left unmapped and untouched.
- Proof: `backend/verification/verify_meta_ads_new_campaign.py` (16 checks; the control on the previous code fails 10 with no crash). `verify_meta_ads_streams.py` could not finish in the sandbox: it crashed at its seed step. CORRECTION (v9.142.6.2): that was NOT pre-existing, as first written here. The suite wrote the settings key `active_meta_campaign_id` while the reader uses `meta_campaign_id`, so it only worked while the settings default pointed at the Aug campaign; v9.142.5 moved the default and broke it, and the control run only reverted `meta_ads.py`, not `settings.py`, so it hid that. Fixed by writing the right key; the suite is back to 71 passed and 2 failed, and those 2 are old date rot (its fixtures assume today is near 8 Sep).


## v9.142.6.2: the paused ads' real tags, and what the 10 Nov restart showed

Read-only review after Jack and Claude (chat) tagged the live ad (id 120251342626760121) in Ads Manager on 10 Nov, ~8:40 pm Perth. They moved the tags out of the website URL into Ads Manager's URL parameters. Publishing made a new creative (1099518953084716, was 1071141925886290) and a new post; ad id, copy, image and CTA are unchanged. Nothing in the code keys off the creative id or the old tags (grep of `app/`, `frontend/src`, `docs/`); `AD_DESTINATIONS` is keyed by AD id.

- The website URL fix was right. `lib/visitor.js` reads tags with `URLSearchParams.get()`, which returns the FIRST value, and Meta appends parameters after the existing query. With tags baked in AND appended, the old ones win (`verify_ad_attribution_capture_browser.mjs`, "dupes"). The live ad's preview now resolves to one tag set.
- First touch is the larger leak. `getAttribution()` never overwrites a stored signal (`bs_attr`, localStorage, no expiry), and the registration sends that record. A prospect who clicked ANY earlier ad registers under the old tags even after clicking the new one, and the new campaign refuses them. The page-view beacon carries today's click, the signup carries the old one ("returning" case). Expect some real signups to land on the old campaign.
- End to end (`backend/verification/verify_meta_ads_new_tags_e2e.py`, real Postgres, the shipped public `submit`, fed the records the real browser produced): a registration through the live ad is stored with the tags, counted for the new campaign, and its creative row carries spend and signup together. Old-tag registrations are not counted. The control on the previous registry still counted the signup (the loose Meta-click fallback) but split spend and signup across two rows and let the old campaign claim it.
- Paused ads, read from Meta's ad previews (the API's `link_url` is empty for page-post ads): ClubSearch still has the Aug tags baked into its website URL (`utm_source=facebook`, `bc_au_trials_cbo_aug2026`, `checkout_your_club_v2`); Spreadsheet and Spreadsheet_v3 carry `utm_campaign=trial_evergreen_sep2026` with `utm_content` `spreadsheet_hero_v2` and `spreadsheet_hero_v3`. The registry had guessed `v1` for Spreadsheet; corrected to `v2`. The previews merge the website URL and URL parameters, so whether those tags are baked in or set as parameters still needs a look in Ads Manager.
- After a mid-day counting-since reset, ads with no delivery in the new window get no new insights row, so their EARLIER lifetime rows for the same `snapshot_date` stay and are summed into the stream totals, the funnel, the ad list and the creative table. Reproduced (`probe_stale_rows.py`, scratchpad): "(untagged)" = A$217.72, exactly the three removed video ads' lifetime spend. It clears when the next day's snapshot becomes the latest. NOT fixed; see the reply for the options.
- `_parse_row` sums three lead action types. Meta returns the aggregate `lead` and `offsite_conversion.fb_pixel_lead` for the same events, so "Started registering (Meta-reported)" is doubled: HQ showed 550 against a lifetime `lead` total of 275 across the ads (44 + 12 + 211 + 8). NOT fixed.
- "Club selected" and "Started registering" are the same moment (Lead fires on club pick), so the funnel's step-to-step percentage between them (407.4%) compares two measures of one event over two windows, ours since the reset and Meta's lifetime. NOT fixed.
- The "most efficient ad, shift budget its way" headline (`build_insights`) ignores `delivery_status`, so it can name a paused ad. NOT fixed.
- Found in the v9.142.5 strip: Cost / trial and ROAS read the trial STREAM's spend (sum of ad rows) while the Spend tile reads the campaign row. With stale rows the stream spend was A$1,421.44 against a Spend tile of A$1.60. NOT fixed.


## v9.142.6.3: the stage lists were hidden by v9.142.5's tabs

Reported as "we've lost the list of people who typed their club into the trial page and what stage they got to". Nothing was lost: `get_selected_clubs` and `get_searched_clubs` read 365 days of `usage_events`, are not tied to the campaign or to counting-since (rule 19), and the old page rendered both unconditionally. The v9.142.5 reorganisation put them behind four tabs that opened on the wizard funnel, so the follow-up list was one click from invisible. The brief allowed "tabbed or stacked"; stacked is the only one that cannot hide anything.

- The section is stacked again, the two stage lists first (Clubs selected with Furthest step, Clubs searched with Searched only / Selected), then the funnel, then Where Meta clicks land. An empty list says "none recorded yet" and a failed load says so (`listsFailed`), so a list can no longer go quiet.
- Proof: `verify_meta_ads_kpi_browser.mjs` now asserts the lists, their names and stages are on screen with nothing clicked (64 checks). The control on the shipped tabbed page fails 10 and does not crash.
- Process slip, caught by that suite: the first edit sliced `function TabBar` to the next comment marker and deleted 14 components (`StreamCard` onward). `vite build` still passed, because an undefined identifier is a runtime error. Restored from git and redone with a bounded slice; the component list was compared against the committed file. After any scripted removal in this file, run a browser suite, not just a build.


## v9.142.7: a restart under the same Meta id is treated as a new campaign

Jack: "probably need to rename this as an entirely new campaign too, it's currently showing a september registration". HQ identifies a campaign by its Meta id and a registration keeps its tags for good, so the 10 Nov restart of BC_AU_Trial_CBO_Sep2026 went on counting every earlier registration whose tags matched (the Spreadsheet ads ran in this campaign from 10 Sep, and v9.142.6.1 registered their tags to it). Renaming the campaign in Meta changes only its display name, not its id, so it would not have fixed that; the options were a real new Meta campaign or an HQ restart date, and Jack chose the restart date.

- `CAMPAIGN_COUNTS_FROM` (campaign id to a timestamp, 10 Nov 2026 00:00 Perth for this one). `attributed_registrations` is the one place that decides which registrations belong (`scope` counted, before, undated); `get_registration_count`, `/ad-signups`, the creative rows and the webinar count all read it, so the number and the table cannot disagree. An undated registration cannot be placed either side, so it is left out and reported, never guessed (same stance as `get_registration_count_since`).
- Meta's insights and the on-site funnel start at `_window_start()`, the later of the manual counting-since setting and the restart date. Manual adjustments made before the restart stay in the log (`counted: false`) and are not in the total. The summary carries `counts_from` and `registrations_excluded` and the page says so.
- This is the one exception to rule 18 ("counting-since never windows registrations"): that rule is about the manual platform setting, this is a fixed fact about one campaign. A campaign with no entry behaves exactly as before.
- Meta display name: renamed to "November 2026 Trial Campaign" on 10 Nov 2026 (same id, ACTIVE, A$15/day, checked live afterwards). The MCP staged it as a draft first (`is_draft: true`, the live name unchanged), and it only took effect after publishing exactly that one object with `ads_activate_entity` (`object_ids` set, `publish_as_active` false, run status left alone). Check the account's whole draft list before publishing, since it can hold edits left unpublished on purpose; here it held only the rename. Not done: a real new Meta campaign. The live ad's utm_campaign still says Sep2026; HQ keys off the id and the content tag, so the mismatch is cosmetic.
- Proof: `verify_meta_ads_new_tags_e2e.py` now registers a September-dated club and an undated club carrying the live ad's tags through the real public submit (32 checks; the control on the previous code fails 16, headline 3 and trial stream 9 where it should be 1 and 2). `verify_meta_ads_kpi_browser.mjs` 69. `verify_meta_ads_streams.py` is unchanged at 71 passed and 2 old date-rot failures, since it runs on a campaign with no restart.


## v9.143.0: the page shows the selected campaign, with a period, a scope and one club list

Jack, with a screenshot of the funnel (179.4k impressions, 2 clubs selected, 464 "Started registering", 0 signups): "we have this campaign selected but we're looking at overall information rather than just for the campaign". Also: tidy it into more of a dashboard, show only recent clubs, and let me filter (for instance clubs that reached terms).

Why it read as overall numbers, all of it in `usage_events`, which knows nothing about campaigns:
- the wizard funnel counted EVERY visitor to the wizard (organic and email included); "Club selected" counted ANY Meta visitor; the club lists were all sources back 365 days; the traffic card was the Usage page's all-traffic card.
- the ad rows were stale after a window change (see below), and Meta's leads were doubled.

What changed:
- `_event_in_campaign` / `_campaign_visitor_exists`: a visitor belongs to the selected campaign when an event in the window carries its tags (utm_campaign from `CAMPAIGN_UTM_CAMPAIGNS`, or a utm_content `AD_DESTINATIONS` maps to it), or is plainly Meta traffic carrying no tag that names ANOTHER known campaign. That is `_attribution_matches_campaign` applied to events, in the same order, so a visitor and the registration they make are classified alike. Bound arrays, never `IN (SELECT ...)`.
- `scope` ('campaign' default, 'all') and `days` on `/registration-funnel`, `/selected-clubs`, `/searched-clubs`, plus a new `/onsite` (the traffic card for the selected campaign; the Usage page's own is unchanged). In campaign scope the lists start no earlier than the campaign's restart date; `get_selected_clubs` returns `outside_campaign` so the page can say how many clubs it left out, and the all-traffic view is one click.
- One page toolbar: period (24 hours, 7, 14, 30 days, whole campaign; default 7) and scope. A response that arrives after the person has moved on is dropped.
- The two tables are one list (`metaAdsClubs.mergeClubs`, folded on the normalised club name): stage Searched only, Selected a club, Reached terms, Completed, with chips and counts. "Reached terms, not finished" is the follow-up list. It stays visible on first load, never behind a tab (rule 62).
- The held fixes from the v9.142.6.2 review, now done: `_lead_total` uses the aggregate `lead` and sums components only when it is absent (HQ read 550 against a lifetime 275); `run_snapshot` deletes today's ad rows Meta did not return, so an ad with no delivery in the window no longer carries an earlier lifetime row (that was "(untagged) A$217.72"); Meta's Lead is a note on the Club selected stage, not the next stage; the efficiency headline skips paused ads; the strip withholds cost per trial and ROAS when the ad rows add up to more than the campaign spent (`unattributed_spend` below -0.5).
- A webinar stream with no ad and no result is not drawn; the stream card and its funnel sit side by side.
- Proof: `verify_meta_ads_campaign_scope.py` (20; control on the previous code fails 15 with no crash), `verify_meta_ads_snapshot_fixes.py` (18; control fails 14, reproducing 88 for 44, A$1,421.44 stream spend and -A$1,419.84 unattributed), `verify_meta_ads_kpi_browser.mjs` (92; control on the previous page fails 29), plus the existing suites unchanged (`verify_meta_ads_streams.py` 71 passed and 2 old date-rot failures; streams browser 57; capture 20; tags end to end 32; new campaign 20).
- Limits, said plainly: a Terms-step acknowledgement with no campaign beacon behind it carries no ad signal, so campaign scope cannot list it (it is counted in `outside_campaign`); the wizard funnel caps at 90 days and the traffic card at 365, whatever "whole campaign" asks; a historical `meta_ad_snapshots` row written before this fix keeps its doubled leads until the next refresh rewrites it.


## v9.143.0.1: opens on all traffic, no Typed column

Jack, on v9.143.0: the default should be close to what it was (all traffic), and the Typed section is not needed; the other filters are good.

- The page state opens on scope `all`, period 7 days (not 365 as before: a list back to July was the other complaint). "This campaign" is still one click and still reports `outside_campaign`. The API's own default stays `campaign`; the page always sends `scope` explicitly, so the page default and the API default are different on purpose. Rule 64 says so.
- The Typed column (search terms) is removed from the club list, and `mergeClubs` no longer carries `queries`, `searches` or `visitors`. The `Searched only` stage and its chip stay: that is a stage, not the typed text.
- Proof: `verify_meta_ads_kpi_browser.mjs` is now 95 and asserts the first load sends `scope=all` for every panel and nothing at campaign scope until it is chosen. The control on the page from v9.143.0 fails 13, all of them the default and the column. The streams browser suite is unchanged at 57.


## v9.143.4: where each club came from

Jack, after v9.143.0.1: five clubs showed Completed in the list but Free trial signups read 0 (so no cost per trial), all five said "Other", and "can you use UTMs to see where these are from? Is it a link being shared? Email?".

Why they were not counted, and why that is right: the trial count is registrations attributed to the selected campaign (`_attribution_matches_campaign`). Five that finished from organic traffic, our email or another campaign are real but no ad brought them; counting them would make cost per trial look better than it is. They showed "Other" because the only question the page asked was "is it this Meta campaign?" (`via_meta`).

- `classify_origin` reads the same evidence (utm_source, utm_medium, utm_campaign, `utm_id`, click_source, landing URL, referrer) and names the channel: email, meta, google, ai, social (a shared link), referral, campaign_other, direct. Order is the logic: our email first (it carries `utm_id`, the per-club code on outreach links, or an email marker, and its links can also carry a utm_source), then Meta, Google, AI assistants, a social or chat referrer, any other tag, any other referrer, then direct. A referrer that is our own site counts as nothing.
- `utm_id` is NOT stored on a registration (`_ATTRIBUTION_KEYS` has no `utm_id`, and `visitor.js` `getAttribution` does not capture it). It survives in `landing_path`, which is the full URL with its query string, so the classifier reads it from there. If `utm_id` ever needs to be a first-class field, add it to both.
- A completed club is classified from its stored attribution; a club that only searched or selected from its visitor's earliest page view that carried a signal (`_VISITOR_ORIGIN_SQL`, one scalar subquery per beacon row). A visitor with no page view on record has no origin (shown Unknown), never a guess. When several visitors touched one club the most specific channel wins.
- The page: Source becomes Where from (badge, raw evidence on hover) with a filter beside the stage chips, counts per channel, combining with the stage chips. The summary carries `registrations_excluded.other_traffic` (finished since the restart, not this campaign's) and the page prints it with the reason.
- Limits, said plainly: Direct is where evidence runs out (a typed address, a bookmark, and any app that hides the referrer, such as WhatsApp, iMessage and most mail clients, look the same), so a shared link can hide in it. First touch is stored for good, so a club that clicked an old ad months ago and registered today is classified by that old click. `other_traffic` counts only for a restarted campaign (0 otherwise).
- Not answered here: where the five clubs in that report came from. That needs production data, which this environment cannot read. The list now says.
- Proof: `verify_meta_ads_club_origin.py` (28; the control on the previous code fails 26 with no crash) seeds the shape of the report (five finished from outside the campaign: our email, direct, a Facebook share, Google, an old campaign's ad) and asserts each channel and an outside count of 5. `verify_meta_ads_kpi_browser.mjs` 107 (control fails 12). Other suites unchanged: campaign scope 20, snapshot fixes 18, tags end to end 32, new campaign 20, streams browser 57, capture 20, and `verify_meta_ads_streams.py` at its old baseline of 71 passed and 2 date-rot failures.


## v9.143.5.1: the funnel says whose number each step is

Jack: "we have 28 landing page views (Meta-reported) and 3 clubs selected from Meta ads, but the funnel shows 9 clubs selected with Meta counting 10 lead events for the same step. I'm confused? Also `self_serve_trial` is throwing me off." And whether /trial should be split by source (Meta, Google, AI, email) to track better.

What the numbers are (each correct, none comparable without the label):
- Landing page views (Meta): Meta's pixel `landing_page_view`, windowed from the restart.
- Club selected in the funnel: OUR count of distinct visitors (`visitor_id`) who fired `club_prepared`, belonging to the campaign (`_campaign_visitor_exists`), from the restart, not the toolbar period.
- Meta's Lead events: Meta's `lead` action count: EVENTS (the same person picking twice counts twice), credited to the ad click day, deduplicated pixel plus server. 9 against 10 is people against events; close is normal.
- The club list: distinct NAMED clubs (`club_prepared` beacons that carried a club name), in the toolbar's period and scope. Fewer than visitors because several visitors pick one club and some picks carry no name (`anonymous`).
- A different third thing: the "Where from" badge is the visitor's FIRST tagged visit, while campaign membership is ANY visit carrying the campaign's tags. A returning visitor who first came by email and later clicked an ad is a campaign visitor in the funnel and "Email" in the list. Both are right; the footnote now says so.

What changed: funnel stages say "(Meta)" or "(ours)", the Club selected note compares our visitors with Meta's events in plain words, the club list prints a reconciliation line (clubs picked, visitor picks on them, unnamed picks), and the `self_serve_trial` pill is a tooltip. `content_category` still separates the two streams inside Meta; it was never meant to be read.

On separate /trial pages by source: not recommended, and nothing here needed them. The source is read from the URL's tags and the referrer, not from which page the visitor lands on, so a page per source adds the same data at the cost of duplicated pages and the four reserved top-level slug lists (rule 47). A separate page earns its keep when the MESSAGE differs (a club-specific deep link such as `/trial?club=<name>` from outreach email; `/demo` is already separate because the product differs). What would track better: tag every outbound link (a link builder for email and social posts), store `utm_id` and a last-touch record beside first-touch, and keep the labels honest.

Proof: `verify_meta_ads_snapshot_fixes.py` 20 (control on the previous labels fails 3), `verify_meta_ads_kpi_browser.mjs` 109, streams browser 58, the other Meta suites unchanged.

### v9.143.5.2: Meta ad clicks labelled "Email (our outreach)"

Jack, with a tooltip screenshot: clubs showed as Email (our outreach) though the tags read `utm_source=meta`, `utm_medium=paid_social`, `utm_campaign=BC_AU_Trial_CBO_Sep2026`, `utm_id=120251284365570121`, referrer m.facebook.com. "Surely that's Meta."

Cause: `classify_origin` treated any `utm_id` as our per-club email code and checked email first. The Meta ads put the campaign id in `utm_id` (and the teaser ad pack puts a club code there), so every such click read as our email. The earlier suite even asserted it (`utm_source=meta, utm_id=X1` is email), so the bug was written down as intended behaviour.

Fix: an explicit Meta source or `paid_social` medium is checked before email; email keeps `utm_id`, an email medium (now including `sales_email`), `edm` and email sources; click ids (`fbclid`, click source) stay below email because Facebook's in-app browser adds `fbclid` to any outbound link. It is classification on read, so no stored data needed repair.

Proof: `verify_meta_ads_club_origin.py` 35 pass; control on the previous `meta_ads.py` fails 5 (the reported click, the teaser-ad-pack click, `paid_social` alone, `sales_email` alone, the stored-registration path). Campaign scope, snapshot fixes and new campaign suites unchanged (20 each).

## v9.144.2: two-field trial sign-up, auto email code, Sign-up form opened step (2026-11-16)

Brief: the 7-day wizard funnel showed 109 at Club selected and 10 at Admin details completed, read as a 91% drop on the details form (six fields: first, last, display name, username, email, mobile).

What the code showed first: `club_prepared` ("Club selected") is fired by `Trial.jsx handleClubClick` for EVERY club clicked in the /trial search, including registered clubs (sent to their own page) and before the season-page preview, and again by the modal's prepare. So 109 is clicks on clubs, not people who saw the form. The real drop at the form is unknown from that funnel. Added `signup_form_opened` (fired once when the details step renders) to `FUNNEL_STEPS`, `REGISTRATION_STEP_ORDER` and `usage._REG_STEP_ORDER` so the next week's funnel answers it. Earlier stage values are unchanged; only Admin details' percent-of-previous now divides by the new row.

Changes:
- Details step: first name and email only. The other keys still go in the payload, blank. `admin_identity.validate_admin_fields(require_full_profile=False)` drops last name and display name as requirements; `require_mobile=False`. A username equal to the email may be up to 254 characters.
- `sst._with_identity_defaults` runs in `validate_admin` and `submit`: display name = name as typed; username = email (login is by username only, `routers/auth.login`, so they sign in with the email they verified). Fallback when that string is already a username: email local part, alphanumerics, then a number. Submit returns `username`. Last name and mobile stored as NULL when blank (nothing invented).
- New `GET/PATCH /club-admin/account/profile` (own user, PERSONAL on the route audit). `model_fields_set` so an absent key is left alone and an explicit blank clears; mobile checked with `admin_identity.mobile_valid`; username is not editable. `ui_preferences.profile_nudge = "pending"` is written on the new User at self-serve registration; any PATCH retires it. `ProfileNudge.jsx` draws it on `AdminDashboard` under the broadcast banner.
- Verify step: code auto-sent on entering the step (once per email, `autoSentForRef`), box focused, `autocomplete=one-time-code`, `maxLength` removed so a pasted "Code: 1234" reaches the digit filter, four digits auto-check, success auto-advances to Terms after 700 ms. Every beacon kept.
- Club step: one full-width "Claim <short name>" button with "About a minute · free · no card" (30 seconds was not honest once the code, terms and password are counted); the footer CONTINUE on that step is gone. Trial.jsx `ClubActionModal` button reads "Claim my club".

Kept: honeypot, `form_started_at`, idempotency key, attribution, browser plus CAPI CompleteRegistration on one event id, returning-admin path (username errors are still filtered for them).

Not done (left as options): magic-link verification or verify-to-retain. Both change what a 4-digit code may unlock, and the returning-admin rule already says that code is too weak to open an account; a decision for the owner, not a form tweak.

Proof: `backend/verification/verify_trial_two_field_signup.py` 29 passed; control on the previous commit 8 passed, 15 failed, every failure the reported behaviour (six required fields, no profile routes, no new step), the 8 passes being the guards that must hold both ways. `frontend/verification/verify_trial_two_field_browser.mjs` 29 passed; control on the previous build fails at the missing Claim button and dashboard card. `verify_returning_admin_reregister.py` 27 passed (one check moved from "no mobile" to "bad mobile", since mobile is optional now). `verify_returning_admin_browser.mjs` 15 passed, `verify_club_cta_browser.mjs` 39 passed and 2 failed, the same 2 "no page errors" failures on the previous build (pre-existing). Route audit passes.

Meta side at the time (7 days to 16 Nov): live ad Ad_CheckOutYourClub_v2_Relaunch, AUD 119.53, 77 link clicks, 71 landing page views, 23 Leads, 2 Meta-attributed registrations (AUD 59.77 each), frequency 2.4 on reach 4,405. Three video ads in the same ad set (V1 ClubRecords, V3 Availability, V5 MatchSocials) had zero delivery: "Ad Creative Is Incomplete: the reel you selected is not available".

## v9.144.3.1: chart-only marker for the two-field sign-up form (2026-11-16)

The /trial form went from six fields to two (v9.144.2). That changes registration rates, so Meta Ads HQ needs a marker on 16 Nov 2026 for BC_AU_Trial_CBO_Sep2026. But every annotation also restarts the "since the last change" spend window (`_last_change_date()` feeds pacing, `stream_totals_since` and the settling note), and a landing-page change does not change spend: a plain marker would have blanked pacing and cost-since for days. Annotations now take `resets` (default True); `False` draws the marker and leaves the window on the 10 Nov restart.

Also recorded in `docs/meta-ad-campaign-self-serve.md` 4b: the new 30s 4:5 video ad's planned tag `history_video_4x5` (ad not created yet; add its id to `AD_DESTINATIONS` once it exists) and that the three reel ads Meta lists "with issues" should be archived.

Proof: `backend/verification/verify_meta_ads_new_campaign.py` 22 passed; control (same suite on the previous main) 20 passed, 2 failed, exactly the two new checks (marker present; window not restarted).

## v9.144.3.2: map the history video ad (2026-11-16)

`Ad_Video_History_4x5_Nov2026` (120252402536450121, creative 1152848390649200) went live in BC_AU_Trial_CBO_Sep2026. Read from Meta that day: link_url is the bare /trial page, url_tags carry `utm_campaign=BC_AU_Trial_CBO_Sep2026&utm_content=history_video_4x5`, and it is an ad video, not a reel. Added to `AD_DESTINATIONS` so its spend gets its own creative row instead of "(untagged)".

A brief asked for three changes; two were already on main and were not repeated: the image ad (120251342626760121, `check_out_your_club_v2`) was mapped on 10 Nov, `CAMPAIGN_UTM_CAMPAIGNS` already holds `BC_AU_Trial_CBO_Sep2026` for this campaign, and `STREAM_BY_UTM_CAMPAIGN` already has it (lowercase, the lookup lowercases, so a mixed-case key would be dead). Signups through the video were already credited to the campaign by the campaign tag before this change (the control proves it); what was missing was the per-ad spend row.

Proof: `verify_meta_ads_new_campaign.py` 28 passed; control on the previous main 25 passed, 3 failed (the video is mapped, its exact tag, its tag in the campaign's own set).

## v9.144.3.3: "claim" wording off the sign-up path (2026-11-17)

Owner feedback: "Claim it" reads as misleading and may stop people clicking through. The club's season page (`TeaserPreview.jsx`), opened from /trial when a club is picked, said "CLAIM YOUR CLUB", "Claim <club> on BetterCricket" and "This is <club>'s site on BetterCricket. Claim it." It now sells what signing up gets: header "SEE EVERY SEASON", bar and sheet button "See every season of <short name>", sheet title "This is one season. Sync every season <club> has played." The shared picture (`TeaserCard.jsx`) reads "Is this your club? See every season"; pictures already drawn keep the old line until redrawn (the Teaser images panel's force redraw). The wizard's first button is "Sync every season of <club>", the /trial no-page popup's is "Sync my club's history". Every "about 3 minutes" on the path (season page, /trial popup, `ClubCTABar`) is "about a minute" now that the form is two fields.

Proof: `verify_teaser_page_browser.mjs` 94 passed, 3 failed; the 3 (the /trial?teaser= hand-off: wizard opens on the matching club, a registered club goes to its site, an unplaced club prefills the search) fail identically on main before this change, so they are not from it. `verify_teaser_card_browser.mjs` 62/0, `verify_trial_two_field_browser.mjs` 29/0, `verify_club_cta_browser.mjs` 39 passed and the same 2 known "no page errors" failures.

## Season page visits on the Meta Ads club list, and the Trial Summary page (v9.146.1)

Report: the Usage page's Live feed showed a Melbourne phone on `/preview/FP6g...`, badged 🎯 Melbourne Crickeroos, source Direct, and the Meta Ads club list had no such club with All traffic and 7 days on. The feed showed no `/trial` view before it and a `/login` 28 minutes later with no badge.

Why: the badge is `utm_id` (the club's outreach code), kept for the browser session by `visitor.getLinkCode()`, so it is an outreach email link. Direct means that hit had no `utm_source`, click id or referrer. The Meta Ads list was built only from the /trial `club_searched` / `club_prepared` beacons and the Terms and registration rows. The season page sends its own beacon (`POST /public/teaser/{token}/event`, `event_type = 'teaser'`, routes view, tile, claim_open, claim_go) and nothing on the Meta Ads page read it. Owner: "this counts as a lead".

Change: `meta_ads.get_season_page_clubs(days, scope)` (route `GET /club-admin/meta-ads/season-page-clubs`) groups `view` and `claim_go` beacons by directory club, with the same `via_meta`, `via_campaign`, origin, period, scope and hidden list as the searched list. Left out: live customers (lapsed trials are leads again) and any visitor id that has a page view signed in as a super admin. `pressed_claim` marks the claim button, which hands over to the wizard without a `club_prepared` beacon. On screen the third list folds into `mergeClubs` as stage `viewed` ("Opened season page"), a chip, a "pressed claim" note, and its own amber note if that list fails while the others stand. The panel heading and the empty message now say "searched for their club or opened its season page". `get_selected_clubs` is deliberately unchanged because `wizard_club_lists.merged_wizard_clubs` reads it.

Trial Summary, asked in the same session: "a list of all clubs who sign up ... when they signed up, what they are trialing, a high level overview of their activity, when their trial is due to end". New `services/trial_summary.py`, `routers/trial_summary.py` (`GET /club-admin/super/trial-summary`, super admin), page `SuperTrialSummary.jsx` at `/admin/super/trial-summary`, Reporting item "Trial Summary". Status is derived from `account_plan_status` (archived > paused > paying > on trial > trial ended > no modules). A paying club with a running add-on trial still shows that trial's end. Organisations have no `created_at`, so the sign-up date is read from the registration key, the first trial start or the first module row, and labelled. Activity is signed-in `page_view` rows of the club's members (not super admins): views, active days in Melbourne time, the last 7 days, people, last active, top three `/admin/<area>` segments, plus players, games (`home_org_id`/`away_org_id`) and the last good `sync_runs`. Contact: the primary admin, then any member with an email, then the Club Directory's top contact, then the club's contact email.

Proof (local Postgres 16, Chromium on the production build):
- `verify_meta_ads_season_page_clubs.py` 15 passed. Control with the previous `meta_ads.py`: 4 passed, 11 failed, no crash. The 4 are "left out" checks, each paired with a check that the row can be present.
- `verify_trial_summary.py` 27 passed. Control without the module: 1 passed, 26 failed.
- `verify_meta_ads_kpi_browser.mjs` 122 passed. Control on the previous build: 112 passed, 10 failed (the new season page checks and the two reworded headings).
- `verify_trial_summary_browser.mjs` 29 passed, including 390px with no page scroll and every column fitting at 1500px. Control: 1 passed, 28 failed.
- `audit_route_access.py` does not load the app in this sandbox (0 gated routes, the same 69 failures with and without the change), so it proved nothing here. Both new routes depend on `require_super_admin`.



## v9.152.1: conversion measured from the link click (25 Nov 2026)

Asked: on the Meta Ads page, 6 free trial signups from 47 clubs selected showed as 0.0% "of top", because every stage was measured against 22,000 impressions. Conversion should run from link clicks; impressions to landing page views should still be tracked.

- `compute_stream_conversion_funnel` (link clicks to the stream's result, Club selected and its Meta Lead note kept on the trial) and `compute_stream_reach_funnel` (impressions, link clicks, landing page views) share `_stages_from` with `compute_stream_funnel`. `build_streams` sets `conversion_funnel` and `reach_funnel` beside the old `funnel`, which stays for payloads without the split.
- `FunnelChart` takes a `topLabel` ("of clicks", "of impr."). The page shows the conversion chart then the reach chart per stream, and falls back to the single funnel when `conversion_funnel` is absent.
- The chart's label column was `w-40` at phone width, which cut the percentage column off at 390px. Now `w-28 sm:w-56`, count `w-12 sm:w-16`.
- On the screenshot's numbers: signups are 3.8% of link clicks and 12.8% of clubs selected (6 of 47).

Verification:
- `verify_meta_ads_new_campaign.py` 36 passed (8 new, pure functions). Control on the previous `meta_ads.py`: 29 passed, 7 failed, no crash (presence-safe reads).
- `verify_meta_ads_streams_browser.mjs` 66 passed (section 6b, split payload; 6 still covers the fallback). Control on the previous page: 59 passed, 7 failed, exactly the new checks. 390px screenshot checked by eye.


## v9.152.3: every signup the ad brought in counts (25 Nov 2026)

Reported: since the 10 Nov restart, at least 12 completed clubs on the club list said "Where from: Meta ad", while Free trial signups said 6 (and "8 other registrations from outside this campaign").

Cause: two tests for one question. The club list's origin and `via_campaign` read the visitors' own page views (`_VISITOR_ORIGIN_SQL`, the beacon's `_campaign_visitor_exists`). The count read only `organisations.signup_attribution`, which is lib/visitor.js's FIRST touch, kept in localStorage and upgraded only from a touch with no signal. So it missed (a) a browser that first came through an earlier campaign's ad (its tags name another known campaign, and `_attribution_matches_campaign` refuses those by design), then this campaign's ad, and (b) an ad clicked in Facebook's or Instagram's in-app browser where the club was picked, finished in another browser that stored no signal. Production data was not read from here; these are the paths the code allows that the club list counts and the headline did not, and the control run below reproduces both.

- `campaign_visit_touches(db)`: org ids whose registering visitor (the submit's `conversion` usage event carries `visitor_id` and `org_id`) or a `club_prepared` visitor for that club name had a page view that is `_event_in_campaign`, up to the registration time. Returns the latest such page view's tags.
- `registration_in_campaign(attribution, org_id, touches)`: stored match, or a visit match whose stored origin is not email. Used by `attributed_registrations` (headline, scope, creatives), `get_registrations_outside_campaign`, `get_registration_count_since`, `get_selected_clubs` (completed rows) and the `/ad-signups` route. Registrations with NULL attribution are now read too (only a visit can admit them).
- Creatives credit `campaign_tags`: a visit-matched signup goes to the ad that brought the visit, not the stale first touch.
- Not changed: webinar registrations (they store their own tags, no visitor link); a different device with no club pick on record still cannot be tied.

Verification:
- `verify_meta_ads_visit_attribution.py` (new, real Postgres, shipped services and the `/ad-signups` route body): 15 passed. Control on the previous services: 7 passed, 8 failed, no crash; the old code counted 1 of the 3 and already marked the in-app browser club as the campaign's on the club list while leaving it out of the count.
- `verify_meta_ads_campaign_scope.py` 20, `verify_meta_ads_snapshot_fixes.py` 20, `verify_meta_ads_club_origin.py` 35, `verify_meta_ads_season_page_clubs.py` 15, `verify_meta_ads_new_campaign.py` 36, all passed. `verify_meta_ads_streams.py` needed `usage_events` in its harness (lifespan DDL copied); 71 passed, 2 failed, the same 2 on the previous code (its provisional-window checks are dated September 2026 and have aged out).

### Trial Summary: "Trial ends soonest" ordered only running trials (v9.167.0.1)

Reported: with Trial ends soonest selected, Brisbane Masters (trial ended 24 Nov) sat below Harman Demons (ended 22 Oct); the reader expected the Trial ends dates to be in order. Cause: the comparator gave a sort key only to a club with `status === 'on_trial'` and the same placeholder `'9'` to everything else, so every ended trial tied and kept the server's order, which is newest sign-up first (both clubs signed up on 8 Oct). A paying club with a running add-on trial also tied, though its column shows a date and a days-left line. Fix: the comparators moved into `frontend/src/lib/trialSummarySort.js` and follow the date the column shows (rule 68a). "Trial ends soonest" is running trials by end date, then ended trials most recently ended first, then no-date clubs last. Because "soonest" and "descending" read two ways, a second option, "Trial end date, latest first", is one descending run across running and ended trials. Least active first now breaks ties on page views, then newest sign-up (it tied on active days only). Newest sign-up was checked and is unchanged. `verify_trial_summary_browser.mjs` 29 to 40, with an added dataset that mirrors the report (same-day sign-ups, an add-on trial, an open-ended trial, a paying club with no trial); against the original build 9 of the 40 fail, including the Brisbane/Harman order and the missing option, and with the fix all 40 pass.

### Trial Summary: sort by clicking Club, Signed up, Trial ends or Activity (v9.167.1)

Asked for: sort ascending or descending on Club, Signed up and Trial ends, and open on Trial ends descending. The Sort dropdown (Newest sign-up, Trial ends soonest, Trial end date latest first, Least active first) is replaced by clickable column headings. `lib/trialSummarySort.js` now holds `SORT_COLUMNS` (club, signed_up, trial_end, activity), `nextSort` (same column flips, a new column starts ascending) and `sortClubs`; `DEFAULT_SORT` is Trial ends descending. Decisions: Trial ends is one run of dates across running and ended trials (it follows the date the column shows, rule 68a), so ascending is earliest date first and descending latest first; clubs with no date stay LAST in both directions (flipping reverses the dated rows only); Activity stays sortable because the dropdown's Least active first would otherwise be lost; Club sorts case-insensitive with numbers in natural order. `SortHeader` is a module-level component (rule 18). A header button needs `font-mono text-[10px] uppercase` set on itself: Tailwind's preflight resets a button's font size and text-transform. `verify_trial_summary_browser.mjs` 40 to 47: opens on Trial ends descending with the Brisbane-above-Harman order, each heading's first and second click, the blank-last rule, the sort surviving a chip and a search, the dropdown gone; against the previous build 18 of 47 fail and none crash.

### Trial Summary: admin and committee role, repeat registrations, history, setup and player contacts (v9.167.2)

Asked for: in CLUB the admin's first and last name, their publicly listed PlayHQ role as stored in the Club Directory (else say the admin is potentially not a committee member), how many club admin users exist, and the town and state; in SIGNED UP, whether the club registered for a trial more than once ("important to know"); in ACTIVITY, how many seasons of history the club has and how many came from PlayHQ/Play-Cricket versus entered by hand or imported, how many onboarding steps are done, and whether the club has loaded player emails and mobiles. Rule 68b holds the definitions.

Decisions worth knowing. (1) "Publicly listed role" is `source = 'api'` Directory contacts only, still listed, not the club mailbox or a hand rank: the manual, `club_admin` and `self_serve_trial` rows a rep or a registration writes carry a role of their own making (`Club Admin`), which says nothing about the committee. Matching reuses `admin_directory_contacts.ContactIndex`, so email wins and a full name catches the Secretary who signed up under a personal address. (2) "Otherwise potentially not a committee member" would be wrong for a club PlayHQ lists nobody for, so there are three states and the third says there is nothing to check against. (3) Repeat registration is read from completed `self_serve_idempotency_keys`: re-registering restarts the module trials in place, so the earlier trial's dates are not kept anywhere else. (4) Season history ignores empty seasons so a freshly created current season does not read as history; Play-Cricket is design only, so "from PlayHQ/Play-Cricket" is `grassroots_id IS NOT NULL`. (5) Setup is measured against the modules the club trialled or pays for, not what it is entitled to today, because a lapsed club would otherwise shrink to its core steps and look further along; it reads stored progress, so a step the club did but never opened the wizard to record is not counted. (6) Player contacts: the CA sync writes neither email nor phone, so any on file were loaded by the club (an import, a registration or typed); the count cannot say which, so only the Comms contact import is named as an import.

Verification. `verify_trial_summary.py` 27 to 54 against a real Postgres: a club per rule (role by email, by name, none, nothing to check, a rep-typed contact, a former officer and the mailbox not counted, two registrations plus an unfinished attempt, seasons of each origin plus empty ones, wizard state with a not-applicable step and a retired key, blank player emails). Against the original service 24 of the 54 fail and none crash. `verify_trial_summary_browser.mjs` 47 to 77 drives the real screen: each line, singular wording, the three committee states, the Registered again chip, the layout at 1500px; against the previous component 22 of the 77 fail, none crash. The older browser fixture carries none of the new keys and still renders.


## v9.171.1.1: November trial campaign extended to 21 Dec (7 Dec 2026)

- On 7 Dec the campaign had spent A$450.80 of its A$450 plan at A$12.90 per sign-up for the week. In Meta: daily budget A$15 to A$24, end date 21 Dec 23:59 Perth on the campaign and both ad sets, and a new ad set `AS_Trial_AU_All2565_FBFeed_Test` (120252786760890121): all genders, hard age_min 25, age_range suggestion 25 to 65, Advantage+ Audience on, Facebook Feed and Reels, same exclusion, same image creative 1099518953084716. Spend limits min A$4, max A$6 a day: Meta refuses equal min and max (min must be at most 90% of max, and at least A$1.52 apart).
- `CAMPAIGN_PLANS` is now (787.0, 42): 450.80 + 14 x 24 over 10 Nov to 21 Dec. A 7 Dec marker with `resets: False` keeps pacing measured from the 10 Nov restart.
- The copied ad keeps the original creative's `url_tags`, so its utm_content is `check_out_your_club_v2` like the main ad set's. On-site funnel figures cannot split the two audiences; compare them in Meta's ad set figures. Ad sets cannot be duplicated through the Meta tools on this account yet, so the test ad set was rebuilt by hand.
- Meta's `lead` count is not people: the wizard fires a Lead pixel (and a CAPI Lead) on every successful club prepare, so one visitor who picks three clubs is three leads. Read lead-to-sign-up as a floor, and use the HQ registration funnel (distinct visitors per step) for drop-off.
- Checks: `verify_meta_ads_new_campaign.py` 38 passed; control against main fails exactly the 3 new checks.

## v9.174.9: a read-only feed for the Meta Ads HQ phone widget (15 Dec 2026)

Asked for: an iPhone widget of the Meta Ads HQ page, branded, with its stats, a few of its filters and the last 3 registered clubs, refreshed every hour.

- The HQ routes take only the signed-in session cookie, and a phone widget cannot sign in or hold a login. So `GET /hq-widget/meta-ads` answers to one long-lived header token (`X-Widget-Token` against `settings.hq_widget_token`, env `HQ_WIDGET_TOKEN`). An hourly scheduled task in the owner's Claude account reads it, with the token injected by its environment's network proxy, and publishes the result to the widget. The token reads this one feed and nothing else.
- One read returns every period button (24 hours, 7, 14 and 30 days, whole campaign, the page's `PERIODS`) under both scopes, so the widget's filters switch with no further call. Keys are letters and digits only (`d7All`, `h24Camp`, `costPerTrial`), because the widget's data file allows nothing else, and a figure that cannot be given (cost per trial when withheld) is left out rather than sent as null. Each view: Meta visitors (`get_onsite_traffic`), clubs listed, Completed, Reached terms, Selected, and the 3 newest Completed clubs with where they came from. Clubs flagged as tests are left out, as the page leaves them out by default. The headline is the strip's spend, trial signups, cost per trial (withheld by `computeKpis`' two rules) and paid clubs, from the same snapshot and the same `ad_signups` route body.
- No contact email, no admin name: a widget can show on a locked phone.
- Unset, or under 32 characters, the route is a 404 to everyone, so a server that never set it shows nothing. The route-access audit counts it as public (it has no user dependency); the token is its gate.
- Checks: `backend/verification/verify_hq_widget_feed.py`, 31 against a real Postgres through the shipped route over ASGI, comparing the feed with the page's own `mergeClubs` run in Node on the same service results. The control on the previous commit reports 29 failing with no crash (the 2 that pass are the 404s for no token and a wrong token). The harness builds only the tables the feed reads, taking their DDL from `main.py` and the `*_ddl` modules (a fresh database cannot run the full lifespan: it expects tables only an old production database has). `audit_route_access` passes.
- To switch on: set `HQ_WIDGET_TOKEN` (`openssl rand -hex 32`) in the backend's environment on the server and deploy.

## v9.174.9.1: the phone widget feed builds in the background

First live read with the right token came back as nginx's "System refreshing" 503 after 60.5 seconds. The frontend nginx gives `/api/` 60 seconds and maps an upstream timeout to that page. The feed works out ten views (five periods, two scopes), about forty reads, and on the live data that runs past a minute.

`routers/hq_widget.py` now builds the feed in `build_feed` on its own session (`async_session_maker`), started as one background task at a time, and keeps the last good copy in memory. A copy under 10 minutes old is served as it is. Otherwise a read starts a build and waits up to 45 seconds for it; past that it gets the last good copy, whose `at` says when it was worked out. With no copy yet it answers its own 503 ("still being built"), which nginx passes through because `proxy_intercept_errors` is off. A failed build is logged and keeps the last copy.

Proof: `verification/verify_hq_widget_feed.py`, 36 checks, all pass. Five are new: a fresh copy is served without rebuilding, a slow build returns the old copy at once and then replaces it, no copy plus a slow build is a quick 503, a failed build keeps the old copy. Control against v9.174.9: 31 pass, exactly those 5 fail. Trap met in the harness: `time.monotonic()` in a fresh container can be under 600, so "built at 0" is not stale; the checks use `-inf`.

## Trial Summary, Calendar view (v9.174.17)

The ask: next to the Trial Summary list, a calendar of the clubs the chips and search leave, showing the day each trial started, the days it has run and has left, each campaign email and each one-off BetterComms email with its recipients and name on hover, and when the club's admins finished setup steps or used the admin. It had to stay readable with 15 to 20 trials overlapping.

What was built:

- `services/trial_calendar.py` and `GET /club-admin/super/trial-summary/calendar?start=&end=` (super admin only, at most 62 days, 400 otherwise). One payload per window: for each listed club its trial window (`start`, `end`, where each came from, `open_ended`) and, per Perth day, `emails`, `steps` and `activity`.
- Trial dates: the end is the list's own `trial_ends_at` or `trial_ended_at` from `trial_summary.club_status`, so the bar and the list's Trial ends column cannot disagree. A paying club whose trial is over falls back to the latest module `trial_ends_at` (`end_from = latest_module_trial`). There is no record of the day a club started paying (`org_module_subscriptions.started_at` is its row's creation), so no paid marker is drawn and the legend says so.
- Emails: campaign steps from `comms_sequence_events` (`event_type = 'sent'`, one row per recipient) through `comms_sequence_enrolments.marketing_club_id` to `marketing_clubs.existing_org_id`, grouped by club, Perth day, sequence and step. One-off emails: `comms_recipients` with `status = 'sent'` on `comms_campaigns` owned by the outreach org (`marketing_org.get_outreach_org`), dated by the recipient's `sent_at` else the email's. A recipient belongs to a club through its contact's Directory club, or by being a member of the club who is not a super admin. `run_sequence` writes a `comms_campaigns` row for every step it sends, so emails named in `comms_sequence_events.campaign_id` are skipped; without that every campaign email showed twice (the mutation run proved it). With no outreach org designated the payload says `one_off_emails_readable: false` and the screen says one-off emails cannot be shown.
- Setup steps: `onboarding_wizard_state.completed_steps` holds no dates. Ticks were already logged (`setup_wizard_step_done`); steps the detectors find were not. `GET /onboarding-wizard/flow` now writes `setup_wizard_step_detected` (user NULL: whoever opened the page only noticed it) after the progress commit, in its own try with `rollback_keeping`, so a failed log never costs the club its progress. The calendar takes the first done or detected row per step; a `done` row by a user holding a `super_admin` membership is hidden at the user's request. Skips and not-applicable marks are not steps done.
- Activity: page views by the club's own people (no super admin), per Perth day, with the three most used admin areas.
- Time zone: everything is Perth (`TRIAL_TZ_NAME`), the zone of the days-left count and the trial segments. The list's `active_days` used Melbourne; it now uses Perth too, so a day the list counts is a day the calendar draws.
- Screen: `pages/admin/TrialSummaryCalendar.jsx`, date rules in `lib/trialCalendar.js` (pure). List or Calendar, view, layout and date live in the address (`view=calendar&cal=week&layout=grid&date=`). Month opens as a timeline (one row per club, names pinned while the days scroll); the grid is a toggle. The usual "+N more" overflow was rejected because it hides the overview the view exists for. Hovering a club fades the others; clicking a bar pins it; clicking a name opens its row in the list and marks it.

Found while testing: beside the admin sidebar a timeline day column is about 29px, and symbol marks spilled into the next day's cell and took its hover. The timeline now draws dots (indigo campaign, pink one-off, green step) and relies on the bar's rounded ends for start and end; the browser check measures that no mark leaves its cell. A trial starting tomorrow read "Day 0 of 14"; it now reads "Starts Thu 17 Dec · 14 days".

Proof:
- `backend/verification/verify_trial_calendar.py`, 29 checks against a real Postgres through `build_calendar`, the route body and `get_flow`. Control (previous commit): reports 19 failures, no crash. Mutation (super admin filters and the campaign-step exclusion removed): 7 failures, each on the guard removed.
- `backend/verification/verify_trial_summary.py` still 54 of 54 with Perth days; `verify_starter_brand.py` 54 of 54 (drives the wizard).
- `frontend/verification/verify_trial_calendar_browser.mjs`, 54 checks in Chromium on the production build with the API stubbed: the exact requests on the wire per view, bar kinds per day, hover text, fading, chips and search, links, errors, 390px. Control on the previous commit's build: 46 failures, no crash. `verify_trial_summary_browser.mjs` still 77 of 77.


## v9.175.4: the Meta Ads club list resolves searches (17 Dec 2026)

Report: on Meta Ads HQ a search for Towns Cricket Club, picked from well down the results, showed as two rows: Towns Cricket Club at Selected a club, and "Qld Woolworths Community Program – Townsville Cowboys House." at Searched only. Nobody searched for the program. It was the top result while "tow" was typed, and the `club_searched` beacon records the top result.

- **Cause.** `meta_ads.get_searched_clubs` grouped beacons on that top result. v9.23.1 had fixed the same thing on the Wizard Clubs page only, by instruction, and left the Meta Ads table raw. Once the Meta Ads table became the merged club list with a Searched only chip, the raw rows read as leads. The owner asked for the Meta Ads list to resolve searches too.
- **Fix.** The pure half of `resolved_searched_clubs` is now `wizard_club_lists.resolve_search_beacons(raw, picks)`. `get_searched_clubs` reads one row per beacon (with `via_meta`, `via_campaign` and the visitor's origin per row, `_VISITOR_ORIGIN_ROW_SQL`) and the `club_prepared` picks over its own scoped window, then resolves. The resolver carries `via_campaign` and `origins` through runs and merges. Output rows gain `is_query_row`, `confidence` and `guess_name`; a query row is keyed `search:<query>` and can be flagged as a test by that key. The panel shows a query row in quotes with "typed, top result X". The HQ widget's `merge_clubs` reads the same endpoint, so it is fixed too.
- **The pick rule was too strict.** A run was confirmed by a pick only when the longest query was 4+ characters and a prefix of the picked club's whole name. The beacon fires only when the top result changes, so the reported run's last query was "tow" and the pick was thrown away, leaving a "tow" query row. `_pick_fits_query` now accepts a pick when any word of its name starts with any query in the run. `_query_identifies` (no pick) keeps its 4-character rule.
- **Found on the way: the Wizard Clubs page had been failing since 19 Sep 2026.** Commit 49e12e8b renamed `_META_VISITOR_SUBQUERY_PLAIN` to an EXISTS form, and `resolved_searched_clubs` still read the old name, so it raised `AttributeError`. That broke the Wizard Clubs page and, inside `_safe`, the Sales Workspace drawer's wizard signal. It now uses `_META_VISITOR_EXISTS_PLAIN` with the row aliased `ue`.

Proof:
- `backend/verification/verify_meta_ads_searched_runs.py`, 26 checks against a real Postgres through `get_searched_clubs`, the HQ widget's `merge_clubs` and `resolved_searched_clubs`: the reported run, the Warnbro run, a word-inside-the-name pick, an unresolved short query, campaign versus all scope, flag as test by name and by query key. Control on the previous commit: reports 17 failures on exactly the phantom rows, then the Wizard Clubs `AttributeError` that is live on main.
- `verify_meta_ads_club_origin.py` 35 of 35, `verify_meta_ads_campaign_scope.py` 20 of 20, `verify_hq_widget_feed.py` 36 of 36, on both trees.
- `frontend/verification/verify_meta_ads_kpi_browser.mjs` 130 of 130 in Chromium with the API stubbed, including the new query-row block and 390px.
