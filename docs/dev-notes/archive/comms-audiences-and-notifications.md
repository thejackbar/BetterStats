# Archive: comms-audiences-and-notifications

Verbatim history moved out of `CLAUDE.md` on 2026-09-30. NOT loaded into context automatically.
Scope: BetterComms lists, segments and templates, club notifications, audience rules.
Read the distilled rules first: `docs/dev-notes/guides/comms-audiences-and-notifications.md`. Open this file only when you need the full reasoning, measurements or history behind a rule, and search it (grep) rather than reading it whole.
Sections are in their original relative order. The `BEGIN`/`END` comments carry the line range in the untouched copy `CLAUDE.original-2026-09-30.md`.

<!-- BEGIN original CLAUDE.md L1577-1630 -->
## A FACET LISTED IN THE KIT AND MISSING FROM ONE FUNCTION (v9.73.1, Sep 2026)

Reported off `/admin/comms/lists` as `a[r.key] is not iterable`, straight after
an Export to BetterComms added 800+ contacts — so it read as a problem in the
inserted rows.

- **IT IS NOT THE ROWS, AND ESTABLISHING THAT FIRST IS WHAT STOPPED THIS BEING
  CHASED THROUGH THE DATABASE.** `facetOptionsFrom` ends
  `[...opts[f.key]]` for EVERY entry in `FACETS`, and that line runs whatever
  the contacts are. Reproduced with an empty list and with `null`: it throws
  either way. The export was a coincidence of timing — the screen had been
  down since the deploy before it.
- **V8 PRINTS THE SOURCE TEXT OF THE OFFENDING EXPRESSION, which is what makes
  a minified message locatable.** `a[r.key] is not iterable` is
  `opts[f.key]` after minification, and a grep for a spread of a `.key`-indexed
  member (`\.\.\.[a-z]+\[[a-z]+\.key\]`) returns **exactly one match in the
  whole frontend**. Reach for the expression's shape, not for the variable
  names.
- **THE CAUSE IS A SECOND HAND-WRITTEN COPY OF THE FACET LIST.** `FACETS`
  gained `role` in migration 295's commit; `facetOptionsFrom` built its `opts`
  from a hardcoded five-key literal written before `role` existed, so
  `opts.role` was undefined. **This is the trap this file already records one
  function over** — `CommsLists.jsx`'s own `noFilters` literal, fixed in
  v9.70.0 by aliasing it to `emptyFilters`. The same commit that fixed it there
  introduced it here.
- **TWO CRASH PATHS, AND ONLY ONE OF THEM NEEDS DATA.** The spread throws
  unconditionally; `opts[f.key].add(...)` throws `Cannot read properties of
  undefined (reading 'add')` only once a contact actually carries a role, which
  is what the exported directory rows brought. The control run reports both.
- **A COMMENT CAN DESCRIBE BEHAVIOUR THE FUNCTION CANNOT DELIVER.** The note
  added beside `role` said "facetOptionsFrom only offers a facet that actually
  has values, so it never appears for them" — true of the intent, and the
  function threw before it could offer anything. It is true now.
- **BOTH SHAPES ARE DERIVED FROM `FACETS` NOW, mirroring `emptyModes`**, which
  had this right all along (`Object.fromEntries(MODE_FILTERS.map(...))`). A
  facet added later reaches the filter shape, the options builder and the
  matcher with no second list to keep in step.
- **Verified** (`frontend/verification/verify_comms_facets.mjs`, 11 checks
  against the SHIPPED functions lifted out of the file rather than retyped: an
  empty and a null contact list, a club contact carrying no directory fields,
  every `FACETS` key present in both shapes, role options collected and
  de-duplicated, a facet nobody carries staying empty so it is never offered,
  and the filter it then drives) **with a control run**: 7 of the 11 fail
  against the previous commit, reporting the customer's own
  `opts[f.key] is not iterable`.
- **A CONTROL RUN THAT CRASHES IS NOT A CONTROL RUN, hit again here.** The
  first cut read `facetOptionsFrom(exported)` into a `const` at module level,
  so the control died on it and said nothing about the four checks below.
  Every read goes through the guarded `check()` now.
- **NOTICED, NOT FIXED**: nothing asserts that a key added to `FACETS`,
  `MODE_FILTERS` or the engagement filter reaches every consumer — the check
  here covers `FACETS` only, and a structural sweep over the kit would be its
  own change.

<!-- END original CLAUDE.md L1577-1630 -->
<!-- BEGIN original CLAUDE.md L2701-2886 -->
## A club decides what it is told about (migration 288, v9.69.0, Sep 2026)

Asked for as a configurable notification system a club admin manages — emails
first, the in-app bell alongside them, room for other channels later — covering
milestones past and upcoming and "other events club admins should be aware of",
with a per-admin opt-out and a club-wide off switch. Then, mid-build, the case
that decided the shape of the settings: volunteer and official certifications
(Working With Children, RSA, first aid) tracked for currency, **with the notice
period before expiry left for the club to define**.

- **THE CATALOGUE IS CODE, THE CHOICES ARE DATA, and that split is the whole
  design.** Every event needs a source that can find it, so a row in a table
  describing an event nothing can produce would be a promise the platform
  cannot keep. `services/notification_events.EVENT_TYPES` is the list; adding
  one means an `EventType` there AND a source in `notification_scan.SOURCES`.
  The settings screen is drawn from that list, so nothing else needs editing —
  and the suite asserts the two sets match, so a half-added event fails rather
  than appearing on screen and doing nothing.
- **A CLUB WITH NO ROWS BEHAVES EXACTLY AS THE REGISTRY DECLARES.** Nothing is
  written until somebody changes something, which is what lets a default be
  changed in code with no backfill and no club silently keeping an old one. The
  same call `organisations.stats_min_rate_innings` makes with NULL.
- **THE NOTICE PERIOD IS PER EVENT, NOT PER CLUB, and the report is why.** A
  Working With Children renewal takes weeks to come back and a first aid
  refresher is a weekend, so one club-wide "warn me N days ahead" would have to
  mean two things at once. `EventType.config_fields` declares the numbers an
  event owns, with bounds enforced server-side — an out-of-range value is
  CLAMPED rather than refused, because the alternative is a source silently
  reading a lead time of -5 and looking backwards through time.
- **AN ALREADY-LAPSED CERTIFICATE IS RAISED WHATEVER THE NOTICE PERIOD.** It is
  the most urgent case there is, and a club switching this on should hear about
  the ones already expired rather than only the ones about to. Verified both
  ways: narrowing the period drops the one now out of reach and keeps the
  lapsed one.
- **EVERY DEDUPE KEY NAMES THE FACT, NEVER THE RUN THAT NOTICED IT.**
  `milestone:<player>:runs:5000` is true forever; a certificate's key carries
  its expiry DATE, so **renewing it creates a genuinely new fact to warn about
  next time and an unchanged one is raised exactly once**. That is what lets a
  source re-report everything it can see on every pass and let the unique index
  on `(organisation_id, dedupe_key)` decide what is new — a read-then-write
  check would race a manual scan against the nightly one.
- **THE ONE EXCEPTION IS LOW STOCK, AND IT IS DELIBERATE.** Standing state, not
  an event: keying on the variant alone would mention it once ever and then
  never again, keying on the day would nag. The ISO week is in the key, so it
  is a weekly reminder while it lasts.
- **SIX CONDITIONS, ONE FUNCTION.** `notifications.channel_allowed` is the
  whole subscription decision — the club's kill switch, the channel's club-level
  switch, the event's own switch, that channel on that event, and the person's
  opt-out — plus the two that need the database (the module gate, and the
  recipient's capability). Two copies of this is how the settings screen and the
  scan start disagreeing about whether a club is subscribed to something. Each
  of the six is asserted failing closed on its own.
- **AN OPT-OUT SILENCES; IT NEVER SWITCHES SOMETHING ON.** A person can stop a
  channel the club has turned on, and cannot turn on one the club has turned
  off. `event_key = '*'` (`ALL_EVENTS`) is the whole-club opt-out, checked as a
  floor under every event.
- **CAPABILITY IS A FILTER ON WHO IS TOLD, NEVER ON WHO MAY CONFIGURE.** A
  report awaiting approval reaches the people who can approve one, the rule the
  bell already applied. Choosing what lands in your OWN inbox is deliberately
  not gated on `MANAGE_SETTINGS` — an admin who cannot edit the club's branding
  is still entitled to stop being emailed.
- **RECIPIENTS ARE `club_admin` AND `club_member`, and the second half is not an
  oversight.** A club_member is somebody the club gave admin-app access to with
  an explicit allowlist — the volunteer coordinator holding
  `MANAGE_QUALIFICATIONS` is exactly who should be told a WWCC is lapsing.
  `admin_contact_list.admin_rows` correctly uses `club_admin` alone because it
  answers a DIFFERENT question (who administers a club, for BetterCricket's own
  outreach); reusing it here would send a club's compliance warnings past the
  person whose job it is. **Found by the verification** — the first cut reused
  it and the capability check came back empty.
- **A super_admin or sales membership is never a recipient.** That is
  BetterCricket's own staff, and staff acting as a club must not be emailed that
  club's milestones.
- **ONE DIGEST PER RECIPIENT, NOT ONE EMAIL PER FACT.** Three milestones and a
  lapsing WWCC are one email — the call `trial_lifecycle` already makes, and the
  difference between a system people read and one they filter. A delivery is
  marked sent only once the provider has accepted it, so an outage retries
  tomorrow rather than silently dropping a certificate; a refusal is recorded
  with its reason ON THE ROW, which is what makes "they say they never got it"
  answerable months later.
- **A FIRST RUN IS CAPPED** (`MAX_PER_EVENT`). An established club switching
  this on has a decade of history in reach of the sources; without a cap one
  club's backlog fills a table and an inbox.
- **THE `sync_completed` EVENT DEFAULTS TO THE BELL AND NOT THE INBOX**, and a
  sync that brought nothing in is not raised at all. A notification system that
  emails "nothing changed" every morning is one nobody reads within a fortnight.
- **A CHANNEL IS TEXT, NOT A COLUMN.** Adding SMS or push later is a value in
  `notification_events.CHANNELS` plus a sender — no migration on a live table,
  and a channel absent from an event's `default_channels` map is OFF, so a new
  one is opt-in rather than switching itself on for every club overnight.
- **THE BELL WAS SUPER-ADMIN-ONLY, WHICH WOULD HAVE MADE THE IN-APP CHANNEL
  REACH NOBODY IT IS FOR.** Both the `NotificationBell` and the
  `NotificationModal` were gated on `role === 'super_admin'` in `AdminLayout` —
  a gate from when the panel was internal that outlived its reason, the same
  shape v9.6.1 removed from the BetterClubhouse screens. Safe to lift because
  the gate was never the real check: every endpoint behind it is club-scoped
  through `get_current_club` and refuses nothing on role (`PRIVILEGED_ROLES`
  only ever WIDENS a capability check there). **They were two separate gates,
  and lifting one and not the other leaves a bell that opens nothing** — the
  suite asserts the panel actually opens, not merely that the bell renders.
  Auto-open on login stays staff-only: opening a panel over a club admin the
  moment they log in is a different decision from giving them the bell.
- **`services/session_safety.rollback_keeping` is now the ONE definition**,
  lifted out of `routers/admin.py` (which delegates). A bare `rollback()`
  EXPIRES every instance the request's own dependencies loaded, and the next
  plain attribute read on one is a lazy refresh that raises a greenlet error a
  long way from the swallowed failure — the v9.53.5.1 trap. Found here by the
  verification hitting it in its own harness.
- **`clean_config`'s FALLBACK DIRECTION IS LOAD-BEARING, and the first cut had
  it backwards.** A SAVE passes the club's current config as the base, so
  typing nonsense into the notice period leaves what they had set alone; a READ
  passes nothing, so a stored value gone bad falls back to the registry default,
  which is the only other thing it could mean. Getting it the wrong way round
  quietly reset a club's own setting on the next save — **found by running it**.
- **Verified against a real Postgres**
  (`backend/verification/verify_notifications.py`, 103 checks through the
  shipped services and route bodies: the DDL applied three times, alembic and
  the lifespan mirror running the same shared list, the registry defaults for a
  club with no rows, every source, the retired milestone threshold never
  announced, a second scan announcing nothing twice, the notice period at both
  ends and a renewal as its own fact, all four switches failing closed
  separately, the capability and module gates both ways, an opt-out per event
  and whole-club, one digest per recipient marked sent only on acceptance, a
  refusal recorded and retried, the weekly cadence on and off its day, the feed
  and mark-read scoped to one person and one club from both sides, and every
  route body incl. three refusals and a malformed id as a 400) **with two
  control runs**: with the services absent it REPORTS the feature missing rather
  than dying on an ImportError, and with the capability gate, the opt-out and
  the retired-threshold filter neutered, 7 of the 103 fail on exactly those
  three behaviours.
- **Driven in Chromium** (`frontend/verification/verify_notifications_browser.mjs`,
  48: the exact params on the wire for every control — a channel toggle sending
  that channel ALONE rather than the whole rule back, an event switch sending
  `enabled` alone, the notice period sending `config` alone and only when it
  changed, the personal opt-out going to the preferences endpoint and never to
  the rule endpoint that would change it for everybody — a club without the
  Settings permission still choosing its own inbox, an event that does not reach
  this person offering no personal toggle, Check now never emailing anybody, and
  the bell opening and its rows linking) **with a control run** that reports the
  screen absent rather than dying on the first missing locator.
- **THREE CHECKS COULD NOT HAVE FAILED AS FIRST WRITTEN.** "The panel offers a
  way to the settings screen" matched the SIDEBAR nav item, which is on every
  admin page and there whether the modal opens or not — it is scoped to the open
  panel now. And two locators were written in the source's casing against
  CSS-`uppercase` text, which `innerText` returns transformed: the trap this file
  already records, hit twice in one suite.
- **`uncheck({ force: true })` VERIFIES THE NEW STATE ONCE AND THROWS.** With
  `force` Playwright skips its retry loop, and these toggles only settle after a
  round trip (PUT, then a reload of the whole payload). Click and wait instead.
- **NOTICED, NOT BUILT**: nothing prunes old notifications — a club's record of
  what it was told is not something a nightly job should quietly delete, and a
  retention rule is a decision for a person. There is no per-event digest
  frequency (the cadence is club-wide), no SMS or push (a channel and a sender
  away), and the AFL silo is untouched. `member_reminders` still emails the
  MEMBER about their own lapsing qualification through the member portal — a
  different audience from this, and deliberately left alone.

### Certificate stages, grade milestones and a test email (v9.89.0, Sep 2026)

- **A CERTIFICATE WAS ANNOUNCED ONCE AND NEVER AGAIN, LAPSE INCLUDED.** Now three
  stages, each its own dedupe key: notice (the ORIGINAL unsuffixed key, so a
  certificate already announced is not re-announced), `:final` (`final_days`,
  0 = off) and `:lapsed` (severity `urgent`, via `emit(severity=...)`). Only the
  CURRENT stage is raised. A pre-stage notice is read by its payload's
  `days_remaining` so the stages it already covered are not repeated.
- **Left out on purpose**: a certificate superseded by a newer record of the same
  type for the same person (later expiry, or none), an archived member, a retired
  type, and anything lapsed longer than `lapsed_days` ago. The old
  `ORDER BY expires_at LIMIT 40` served forty certificates from years ago first.
- **Grade milestones** (`milestone_scan.grade_milestones`): grade = name folded
  through the club's active `grade_merge_logs`, label = the club's display
  override, active players only, bound as a `uuid[]` (never a subquery). "Reached"
  = crossed in the last `LOOKBACK_DAYS` by scorecard date. A player with a record
  in only one grade is skipped, judged across ALL stats (a per-stat check dropped
  a batter whose runs sat in one grade). Upcoming needs a game in that grade since
  the active cutoff. Both events share one pass via `session.info`.
- **`scan_org` used a bare rollback after a failing source**, which expired `org`
  and crashed the rest of the club's scan with MissingGreenlet. `rollback_keeping`.
- **Console is not a send in `dispatch_emails` either** (the sales-email rule): with
  no provider the deliveries stay pending. `POST .../settings/test-email` sends the
  caller alone a `[Test]` digest of the club's recent notifications, never touches
  a delivery, 5 per 10 minutes. `my_last_email` on the settings payload reads the
  delivery record.
- **Verified**: `verify_notifications.py` 146 (control: 20 fail),
  `verify_notifications_browser.mjs` 56 (control: 7 fail).

<!-- END original CLAUDE.md L2701-2886 -->
<!-- BEGIN original CLAUDE.md L8316-8369 -->
## One CRUD shape for Emails, Lists, Segments and Templates (v9.17.0, Aug 2026)

The four Comms records are the same kind of thing — a club has several, picks
one, works on it, saves or deletes it — and had four different answers to that.
Segments had the best one, so it is now the pattern and the other three sit on
it. **Frontend only: no endpoint, payload, capability or route changed.**

- **`pages/admin/clubhouse/crudShell.jsx` is the pattern**, and a new Comms-style
  screen should be built from it rather than inventing a fifth layout:
  `CrudPanes` (the two panes), `RecordListPane` (the left rail — flat `items`, or
  labelled `groups` for records that come from more than one place),
  `DetailPane`, `RecordTitleRow` (the name edited where it is read, actions
  beside it), `CountBar`, `SaveRow`, plus `reachability`, which moved here from
  `segmentEngine` because three screens now report reach the same way.
  `segmentEngine`'s `SegmentListPane`/`SegmentTitleRow` are thin wrappers over
  it and `CountBar`/`reachability` are re-exported, so both segment screens'
  imports are untouched.
- **Emails is ONE screen on two URLs.** `/admin/comms` and `/admin/comms/:id`
  both render `CommsCampaigns`; `CommsCompose` exports `EmailDetail`, which
  draws no layout of its own and lives in the right pane. The URL did not
  change, so every "Email these N now", the Roster's link and any bookmark
  still land on the right email. The composer is `lazy()` inside the shell, so
  glancing at the list does not pull in the HTML editor. **Deleting a SENT
  email moved from the list row to the email itself** — it was the one thing
  the old compose page could not do, and dropping it would have lost a real
  capability.
- **The subject is the email's title row**, not a field in the body: it is the
  email's identity the way a name is a segment's. Name and description stay as
  their own fields, since they label it for the club's own records. This is why
  **`TextInput` forwards its ref** now — the Insert bar places a merge variable
  at the cursor in the subject, so it needs the real input.
- **Lists kept every filter, bulk action and modal** it had; only the shell
  changed. Rename is the name field, "Manage" is simply what the right pane
  always shows, and Export CSV / "Email these N now" appear once, on the record.
  Enter in the name field still creates a list (`RecordTitleRow`'s optional
  `onSubmit`), which is what the old create box did.
- **A draft is only ever LOADED, never cleared, by the selection effect** — the
  trap `useSegments` already documents. Clearing on "nothing selected" is
  exactly the state "New list" / "New template" puts the screen in, and would
  wipe the fresh draft in the same commit.
- **`EmailEditorTabs` seeds its design iframe once on mount**, so Templates
  bumps an `editorKey` whenever the HTML is replaced wholesale (a different
  template picked, a file imported) — same reason Compose already did.
- **Emails, Lists and Templates now get screen introductions** (`INTROS.emails`
  was written and unused; `lists` and `templates` are new). Emails passes a
  `null` key when a `:id` is present, so a deep link to one email never opens an
  introduction first.
- **Verified in a real browser** (Chromium, the app on the dev server with the
  API stubbed at the network layer): all six screens render with data, no page
  errors, no horizontal overflow at 390px, and the state transitions a
  screenshot cannot reach — switching records, New list / New template / New
  segment, typing a name, opening a sent email and a draft, and Send enabling
  once subject, message and audience are all present.

<!-- END original CLAUDE.md L8316-8369 -->
<!-- BEGIN original CLAUDE.md L13844-13888 -->
## BetterComms — HTML / Design / Preview editor (Jul 2026)

Template (`CommsTemplates.jsx`) and Email compose (`CommsCompose.jsx`) both used
to be a plain `<textarea>` + a read-only iframe. Both now share one editor,
`frontend/src/components/admin/EmailEditorTabs.jsx`, with three modes: **HTML**
(the textarea), **Design** (WYSIWYG), **Preview** (unchanged — server-rendered
`srcDoc` iframe, footer injected, exactly what a send produces).

- **Design mode edits the real DOM, not a schema.** Real templates are
  table-based layouts (`role="presentation"`, `cellpadding`, inline styles) for
  email-client compatibility — a schema-based rich-text library (TipTap/Quill/
  Slate) normalises content into its own document model and would strip or
  rewrite that markup on round-trip. Instead Design mode writes the current HTML
  into an iframe and sets `contentDocument.designMode = 'on'`, so the browser's
  native editing operates on the actual markup; the toolbar calls
  `execCommand` on that document. Reading the content back out
  (`serializeIframeDocument`) gets back real HTML, tables and all, modulo the
  user's own edits (browsers do normalise bare `<tr>` into an implicit `<tbody>`
  on any DOM parse — cosmetic, doesn't affect rendering).
- **Fragment vs full-document is auto-detected and preserved**
  (`isFullHtmlDoc` in `lib/htmlEmailFormat.js`, mirrors the backend's
  `_is_full_doc`). A full document (`<html`/`<body>` present — a pasted/imported
  template) edits and serializes as a full document. A fragment (a plain-text or
  simple-HTML compose body) is wrapped in a throwaway shell just for the Design
  iframe's visual editing surface (`wrapFragmentForEditing`) but only the
  fragment's inner content is read back out — so the backend's auto-wrap (club
  shell + mandatory footer) for compose bodies keeps working untouched after a
  round trip through Design mode.
- **Tidy-on-switch**: `js-beautify`'s HTML formatter (`tidyHtml`) reformats the
  code whenever a mode transition, Save, Test or Send happens with pending
  edits — leaving HTML mode always shows clean, indented markup, whether the
  edits came from raw code or from Design mode. Verified against a real
  table-based template that indentation doesn't introduce visible whitespace
  (inline elements like `<a>` inside a `<p>` are left untouched).
- **`ref.flush()` is mandatory before persisting.** `EmailEditorTabs` is a
  `forwardRef` exposing `flush()`, which synchronously returns the latest
  content (Design-iframe edits read back and tidied, or tidied code) — every
  Save/Send/Test call site must use its return value directly rather than the
  `html`/`body` state variable, since the `onChange` callback's state update
  hasn't necessarily landed yet by the time the API call fires. A debounced
  (400ms), untidied live-sync also runs while typing in Design mode so
  Send-button enablement and the unknown-`{{variable}}` warnings don't lag.
- **No backend change** — tidying happens entirely client-side before the
  existing `html`/`body_html` string fields are saved.

<!-- END original CLAUDE.md L13844-13888 -->
<!-- BEGIN original CLAUDE.md L15738-15771 -->
## Notification Centre (v7.7.3, May 2026)

Bell icon in the AdminLayout header + drop-down panel that auto-opens on login when there's something new.

**Architecture** — no dedicated notifications table:
- `User` model gains `last_notification_seen_at TIMESTAMP` and `last_seen_app_version TEXT` (migration `029`).
- Three endpoints under `/club-admin/notifications/`:
  - `GET /count` — cheap badge poll (runs every 60s). Counts sync runs + milestones + pending sync requests since last seen. Returns `{ unseen_count, last_seen_version }`.
  - `GET /summary` — full data fetched only when the modal opens. Returns sync runs, new milestones, upcoming milestones (top 5), pending count.
  - `POST /seen` — sets `last_notification_seen_at = now()` and `last_seen_app_version = <passed version>`.
- "Since last visit" window defaults to 14 days if user has never dismissed notifications.

**Feature Changelog** (`frontend/src/data/changelog/`):
- One file per release, Vite glob-imported and sorted by `sortKey` desc in `index.js`. Each file default-exports `{ version, date, sortKey, title, items[] }`.
- `SITE_VERSION` (in `frontend/src/version.js`) is derived from `CHANGELOG[0].version` — never hand-edited. `Navbar.jsx` still re-exports it for backwards compat.
- The bell computes `newChangelogCount` (entries with version > `last_seen_version`) client-side and adds it to the backend `unseen_count` for the badge.
- Auto-open on login fires if `unseen_count > 0 || any changelog entry is newer than last_seen_version`.

**Adding a new changelog entry**: drop a single file in `frontend/src/data/changelog/`, e.g. `v1-0-5-beta.js`:
```js
export default {
  version: 'v1.0.5 Beta',
  date: '2026-05-29',
  sortKey: '2026-05-29T12:00:00Z', // any ISO string > current top entry; `new Date().toISOString()` works
  title: '...',
  items: ['...'],
}
```
Branches never touch a shared file, so parallel work merges cleanly. `index.js` re-sorts on every build — whichever PR ships latest naturally becomes `CHANGELOG[0]`.

**Open follow-ups worth investigating**:
- `deep_sync_player` (admin-triggered per-player resync via PHQ Partner API) still has a UI surface but is low value now that Grassroots covers all seasons including 25/26. Could be retired or repointed at GR. Low priority — no data pollution.
- Season-alias URL redirects: visiting `/yearbook/{alias_season_id}` still loads the alias's hidden yearbook record + alias-only stats. The stats queries auto-expand when visiting the canonical URL, but no redirect from alias URL → canonical URL exists yet. Old bookmarks to merged-away seasons are the corner case.

<!-- END original CLAUDE.md L15738-15771 -->
<!-- BEGIN original CLAUDE.md L16616-16672 -->
## Naming a club or a contact outright (v9.58.3, Sep 2026)

Asked for on the internal Segments screen straight after the rules above:
explicitly include or exclude every contact at a specific club, or specific
contacts.

- **THEY ARE ORDINARY ANDed RULES, NOT UNION-STYLE OVERRIDES, and that is the
  one design decision here.** `is any of` NARROWS the audience to what is
  picked; it does not add those people on top of what the other rules matched.
  The exclude half — the one this was really asked for — is identical either
  way, and a union INCLUDE could send to somebody an earlier rule had
  deliberately left out, which is the worse direction to be wrong in. The suite
  asserts the narrowing against a second rule rather than checking the field in
  isolation.
- **NEITHER JOINS THE MARKETING CLUB, and that is what makes the exclusion
  correct.** `marketing_club_id NOT IN (…)` is NULL for a contact with no
  directory club, which SQL reads as not-matching — so a naive "is none of club
  X" silently drops every hand-added contact as well. `_pick_clause`'s
  `nullable` argument ORs `IS NULL` back in on the exclude side, and an inner
  join would have thrown them away before the clause was even reached. The
  suite pins both: the excluded club's contacts gone, the club-less ones kept.
- **A JUNK ID IS DROPPED, BUT AN ALL-JUNK VALUE MUST NOT THEN READ AS "NO
  FILTER" any more loosely than an empty one does.** An empty selection drops
  the rule, the same as every other multi-value field — a picker nobody has
  chosen from yet must not empty the audience. Unlike the `_DIR_MC_FIELDS`
  rules, an unpicked rule here does not narrow to directory-linked contacts
  either, since there is no join to do it.
- **THE SERVER SEARCHES; THE DIRECTORY IS NEVER SHIPPED TO THE BROWSER.**
  `GET /segments/entities?kind=club|contact&q=&ids=` is the same call
  `PersonSearch` makes, and it does two jobs in one because they answer one
  question — what is this id called. `ids` is answered WHATEVER `q` is, so a
  saved rule renders its chosen names before anybody types and a chosen row can
  still be un-picked once the search box has moved on. Everything is scoped to
  the acting org's own contacts, so a club id off a browser can only ever name
  a club this org actually holds contacts for.
- **A response is DROPPED if the box has moved on**, per the `PersonSearch`
  rule — a slow search for "sm" must not land on top of the results for
  "smith".
- **The endpoint carries the same scope guard as the engine** — a club build is
  refused outright rather than being handed a searchable list it could never
  build a rule from.
- **Verified against a real Postgres**
  (`backend/verification/verify_primary_admin_segment.py` is 74 checks now:
  naming one club and two, the exclusion keeping the club-less contacts, one
  contact both ways, the narrowing composed with another rule, a junk id
  dropped while the real one still applies, an empty and an all-junk value
  filtering nobody, and the endpoint searching, hydrating a chosen id under a
  non-matching query, never offering another org's contacts, and refusing an
  unknown kind and a club build) **with a control run**: 17 fail against the
  previous commit, every naming rule matching the WHOLE audience rather than
  narrowing it — which is the failing-open direction the checks exist to catch.
- **A CHECK THAT COMPARES TWO WIDENED SETS CANNOT FAIL.** "a junk id is
  dropped, the real one still applies" passed against the broken code on the
  first cut, because both sides came back as everybody; it asserts the narrowed
  set is genuinely narrower now. The endpoint import is guarded so a control
  run reports it absent rather than crashing the rest of the suite.

<!-- END original CLAUDE.md L16616-16672 -->
<!-- BEGIN original CLAUDE.md L16673-16755 -->
## Targeting the clubs nobody at the club ever ran (v9.58.0, Sep 2026)

Asked for on the internal Segments screen: a rule for whether a club's Primary
Club Admin is blank, so the contacts at a club a super admin created or synced
and no real person ever took over — in practice a test club — can be included
in a List or Segment, or left out of one.

- **THREE STATES, NOT A YES/NO, AND THAT IS THE WHOLE DESIGN.** "No primary
  admin" is true of two completely different things: a club on the platform
  that nobody ever took over (the test club) and an ordinary PROSPECT, which
  has no club record to have an admin at all. A yes/no would fold them
  together, and "exclude the clubs with no primary admin" would then quietly
  drop every prospect in the directory — almost the entire outreach audience.
  `assigned` / `unassigned` / `not_onboarded` keep them apart.
- **A MULTI-SELECT IS WHAT MAKES *EXCLUDE* EXPRESSIBLE.** Rules are ANDed and
  there is no NOT, so a single-select could only ever include. The three states
  PARTITION every directory club, so picking `unassigned` targets the test
  clubs and picking the other two leaves them out. The suite asserts the
  partition — the union of the three equals the whole audience with no overlap —
  rather than checking each in isolation. Same `input: 'multi'` shape
  `had_demo` and `is_trialing` already use.
- **`unassigned` IS "NOBODY IS THE PRIMARY", NOT "NOBODY IS AN ADMIN".** A club
  with a `club_admin` who was never made primary still reads as unassigned,
  because the question is who owns the club relationship. A `club_member`
  membership can never be the primary at all.
- **The predicate is the two conditions `trial_engagement.org_has_primary_admin`
  already uses** (`role='club_admin'` AND `is_primary_admin`), expressed as a
  correlated EXISTS. The suite runs both over every seeded club and asserts they
  classify it the same way, rather than taking the mirroring on trust.
- **`existing_org_id` is `ON DELETE SET NULL`**, so "not NULL" reliably means an
  org row exists and `not_onboarded` needs no second EXISTS to confirm it.
- **A selection that resolves to nothing behaves exactly as the existing club
  rules do** — the condition is dropped but the MarketingClub join still
  applies, so the audience narrows to directory-linked contacts and no further.
  The check compares it against `had_demo` on the same data rather than
  asserting a rule of its own.
- **WON, AND ANYTHING BUT WON (v9.58.1), asked for straight after.** Won / not
  won is a clean PARTITION of every directory club, so unlike the three-state
  rule above it needs no multi-select: one single select answers both
  directions.
- **WON-NESS COMES FROM THE STAGE, not `crm_deals.status`** — the same rule
  `sales_commissions.deal_state` follows, and for the same reason: every writer
  derives status from the stage so the two normally agree, but the live data has
  rows where they disagree and the stage is what a reader sees on the board. The
  suite seeds both contradictions and asserts the stage wins each way.
- **SCOPED THROUGH THE STAGE'S OWN PIPELINE, never `crm_deals.scope`.** A club's
  own CRM deal — a sponsorship renewal, a grant — must never read as
  BetterCricket having sold them something, and the pipeline is the authority on
  whose board a stage belongs to.
- **AN ARCHIVED DEAL IS OFF THE PIPELINE, so off this rule**, which is what
  every other CRM read does, the commission report included. The one documented
  exception (`_last_attributed_deal_for_club`, which keeps archived deals so an
  upsell inherits its rep) is about who EARNED a club, a different question from
  where the club sits now.
- **A VOCABULARY VALUE IS MATCHED CASE-INSENSITIVELY (v9.58.2), and the failure
  mode is why it matters.** An unrecognised value drops the CONDITION, so a rule
  saying `WON` did not narrow to the won clubs — it WIDENED the segment to
  everyone. Failing open on a capital letter is the worst direction there is for
  an email audience. `_vocab` / `_vocab_list` fold the case for `deal_won`,
  `primary_admin` and `trial_status`; the picker only ever writes the lowercase
  key, but a saved segment or a hand-made request can carry anything.
- **THE STAGE'S NAME AND KEY NEVER ENTER THE TEST.** Won-ness reads
  `crm_stages.is_won`, a boolean, so a stage called "won", "WON" or "Closed Won"
  behaves identically — that half was never case-sensitive, and the suite pins
  it by renaming the stage mid-run.
- **Deliberately only two options.** `crm_stages` also carries `is_lost`, so
  open / lost / no-deal could each be their own state — but that is not what was
  asked, and "anything but Won" is the useful counterpart to "Won".
- **Verified against a real Postgres**
  (`backend/verification/verify_primary_admin_segment.py`, 33 checks through the
  shipped segment engine: each state on its own, the reported case found, the
  prospects NOT swept in with it, the exclude built from the other two, the
  partition, an admin who is not primary, a plain member, another club's primary
  not counting for this one, a contact with no directory club matched by no
  state, and the scope guard still refusing a club that names it; plus Won
  finding only the club that bought, a club's own won deal not counting, an
  archived one not counting, "anything but Won" covering open / lost / no deal
  at all, the two states partitioning, and a status/stage contradiction resolved
  by the stage both ways) **with a control run**: with the change reverted the
  unknown field is dropped entirely, so every rule matches the whole audience,
  and with only the case folding reverted `"Won"` matches all six seeded clubs
  against `"won"`'s one.

<!-- END original CLAUDE.md L16673-16755 -->
<!-- BEGIN original CLAUDE.md L16756-16804 -->
## How many clubs an audience reaches (v9.57.0, Sep 2026)

Asked for on BetterCricket's internal BetterComms: the live readout under a
List and under a Segment says "79 contacts match · 79 reachable by email" —
add the number of distinct clubs behind it.

- **A CLUB IS THE CONTACT'S LINKED DIRECTORY ROW, so the figure SELF-GATES.**
  Only a BetterCricket outreach contact carries a `marketing_club_id`; a club's
  own members have none, so the count is 0 there and the readout simply does not
  draw it. That is why no context flag had to be threaded anywhere — the same
  call `ageFilterOptions` and the Fees/Training notes make, that a control which
  can only ever answer one thing is worse than none.
- **COUNTED AMONG THE REACHABLE CONTACTS, per the ask.** The question is how many
  clubs an email would actually land at, not how many are represented in the
  match.
- **`/segments/resolve` CAPS ITS CONTACT LIST AT 5000 AND ITS COUNT IS EXACT**,
  so deriving the figure in the browser from that slice would stop at the cap and
  contradict the count beside it in the same sentence. `audience_figures`
  computes it server-side over the WHOLE audience. **`reachable` and
  `other_route` moved there too** — they were derived from the capped slice and
  had the same silent under-report; three numbers in one sentence have to be
  measured the same way. The browser prefers the server's figures and keeps the
  old client-side derivation only as a fallback for an older server mid-deploy.
- **THE LISTS SCREEN NEEDS NO SERVER FIGURE**, because
  `GET /lists/{id}/members` returns every member uncapped and each row already
  carries its club link. `clubCount` in `crudShell.jsx` is that one rule, used
  there and as the segment fallback; `routers/comms.py::audience_figures` mirrors
  it, and the suite runs the REAL JavaScript function (lifted out of the file and
  evaluated in node) against the Python one on the same rows rather than checking
  the source for a phrase — a structural check would pass on a rule that behaved
  differently.
- **A blank address is matched but not reachable, and so contributes no club.**
  `comms_contacts.email` is NOT NULL but a blank one is storable, and it is not a
  person an email reaches.
- **Verified against a real Postgres**
  (`backend/verification/verify_audience_clubs.py`, 19 checks through the shipped
  route bodies: three officers at one club counting once, a club whose only
  contact is unreachable not counted, a contact belonging to no club inventing
  none, a club's own audience reporting 0, 6001 contacts across 6000 clubs all
  counted so the cap is proved not to apply, the list endpoint returning
  everything uncapped, and the two languages agreeing on the awkward cases)
  **with a control run**: with the frontend reverted, 7 fail and the JS rule is
  reported absent rather than crashing the suite.
- **A LIFESPAN-ONLY COLUMN OR TABLE BREAKS A `create_all` HARNESS**, and this
  route body reaches three of them through `reconcile_contacts_from_directory`:
  `fee_members.member_category`, `member_membership_types` and
  `player_achievements`. The suite creates them by hand, per the note this file
  already carries about raw-SQL tables being invisible to the ORM.

<!-- END original CLAUDE.md L16756-16804 -->
<!-- BEGIN original CLAUDE.md L16805-16911 -->
## Every club admin, on one internal list (v9.56.0, Sep 2026)

Asked for: a club admin should land on BetterCricket's own contact list the
moment they become one — a self-serve registration, a super admin creating a
club and naming its primary admin, a primary admin being reassigned — plus a
script that backfills everyone who is already one.

- **THE PRIMARY ADMIN IS NOT A ROLE, IT IS A FLAG.** `club_memberships.role` is
  `club_admin` and `is_primary_admin` rides on top, so "Club Admin or Primary
  Club Admin" is one query. The ongoing sync therefore covers every
  `club_admin`, not only the primary — otherwise the backfill seeds ordinary
  club admins once and nothing ever maintains them, and the list drifts the
  first time a club adds a second admin.
- **`services/admin_contact_list.py::sync` IS THE WHOLE JOB, and the live hooks
  and the backfill script are the same code over different scopes** — one club
  or the platform. That is what makes it idempotent enough to run on every
  membership write, and what stops the script and the hooks disagreeing about
  who belongs.
- **IT RUNS ON ITS OWN SESSION, AFTER THE CALLER'S COMMIT, AND NEVER RAISES.**
  A marketing-list failure must not take down a club registration — and it must
  not share the caller's transaction either, which is the trap this file already
  documents twice: a swallowed database error leaves the transaction aborted and
  the commit that actually matters fails behind it. `run_sync` is that rule
  named; `queue_sync` fires it where the caller has its own post-commit point,
  and `background_tasks.add_task(run_sync, …)` where the commit happens after the
  code returns (`sales_workspace._nominate_primary_admin`, whose caller commits).
- **CALL IT AFTER THE COMMIT.** The task reads its own session, so a hook fired
  mid-transaction finds no membership and quietly does nothing — the one way
  this can silently fail at its job. The suite asserts it structurally: every
  hook line must have a `commit()` between it and the top of its own enclosing
  function. A 12-line lookback passed `create_club`, whose commit sits 20 lines
  up behind a long `except` block.
- **UPSERT ONLY — nothing here removes anybody.** Losing the role does not take
  a person off the list; that is a decision for a person on the Lists screen.
- **AN OPT-OUT IS NEVER OVERRIDDEN, and that is not the same as skipping the
  contact.** An unsubscribed / bounced / complained / globally-suppressed admin
  still has their contact row kept current, but is NOT put back on the list —
  `comms_lists` drops a suppressed contact from every list, and re-adding them
  here would fight it on every run. `comms_segments.sendable_where` is the one
  definition of "can be sent to" and is what decides, so "on this list" can
  never mean something different from "reachable by a send".
- **`services/comms_contacts.py` is now the ONE copy of the upsert**, moved out
  of `routers/comms.py` (which delegates) because it is called from outside a
  request too. It carries the rule that must never be relaxed: a suppressed
  address is never resurrected. Everything else FILLS rather than clobbers, so a
  name a super admin typed always wins over one derived here.
- **THE CONTACT IS LINKED TO THE CLUB'S DIRECTORY ROW**, which is what makes
  `{{club}}`, `{{association}}` and — the reason it matters — `{{trial_days_left}}`
  resolve for these recipients. An email to club admins about their trial is
  exactly what this list is for, and without the link every one of those tokens
  renders blank. A club with no directory row leaves it NULL rather than guessing.
- **AN ARCHIVED CLUB'S ADMINS ARE LEFT OUT**, the house rule `auto_sync`
  eligibility and the Twenty pushes already follow. Anyone already on the list
  stays — nothing removes — they just stop being added by a later run.
- **AN ADMIN WITH NO EMAIL IS REPORTED, NOT DROPPED.** `users.email` is nullable
  and `UserCreate` carries no email field at all, so a super admin's newly
  created club_admin genuinely has none until `patch_user` sets one — which is
  hooked too. That count is what says the list is short of the roster.
- **AN EXISTING LIST OF THAT NAME IS ADOPTED, NEVER DUPLICATED**, and its
  `source`/`origin` are left alone: a list a person made by hand is theirs and
  this only fills it. `comms_lists` is unique on (organisation_id, name), so
  matching by name is exact.
- **THE DRY RUN HAS TO PROJECT A CONTACT THAT DOES NOT EXIST YET.** The first
  cut counted list additions by querying `comms_contacts`, so a run that would
  add everybody reported "0 to add" and read as nothing to do. It now counts the
  rows it would create (subscribed by construction, unless the ADDRESS itself is
  globally suppressed) and the suite asserts the dry run's figures are exactly
  what applying does. Found by running the script, not by reading it.
- **`python -m app.scripts.sync_admin_contact_list [<org-id-or-slug>] [--apply]`**
  is the backfill, dry-run by default per the house rule.
- **The AFL silo is deliberately untouched.** `routers/afl/users_admin.py` and
  `afl/super_clubs.py` write the same shared columns, but that backend runs on
  its own database where the cricket outreach org does not exist.
- **ADD NEW USER TAKES AN EMAIL AND A MOBILE (v9.56.1), which is what makes the
  create-time hook actually land somebody.** `UserCreate` carried neither, so a
  super admin's newly created club_admin had no address and could only reach the
  list once someone edited them afterwards. Both are OPTIONAL — a super admin
  naming an account on someone's behalf often has neither yet, and login is by
  username — and validated exactly as `patch_user` validates them: format only,
  never for uniqueness, since `users.email` stopped being DB-unique at migration
  145 and the edit form allows a repeat. `_INVITE_EMAIL_RE` and `_clean_mobile`
  are the same two the rest of that router uses, so the create and edit forms
  cannot disagree about what a valid address is.
- **A COMMENT THAT JUSTIFIES ITSELF BY ANOTHER FORM'S GAP GOES STALE WITH IT.**
  Both `patch_user` and `SuperUsers.jsx` explained their optional email with
  "this create form doesn't collect one" — true until it did. Corrected in place
  rather than left to mislead the next reader; the field stays optional, for the
  reason above.
- **The form validates BEFORE `setSaving(true)`**, or a rejected form leaves the
  button disabled with no way out. The suite asserts the ordering, not just the
  presence of the check.
- **Verified against a real Postgres**
  (`backend/verification/verify_admin_contact_list.py`, 69 checks through the
  shipped service, script logic and route bodies: who lands on the list and who
  does not, the club_member / super_admin / sales / archived exclusions, the
  list adopted rather than duplicated, a re-run creating nothing twice, all four
  suppression states kept off and their rows kept current, resubscribing putting
  them back, the directory link making the trial countdown resolve, a hand-typed
  name surviving, per-club scoping, two admins sharing one address, the dry run
  matching the apply, and `super_set_primary_admin` / `create_user` / `patch_user`
  driven as real route bodies, plus the address stored folded and trimmed, the
  two refusals creating no account at all, neither field required, a repeat
  address allowed, and a club admin created WITH an address landing on the list
  with no follow-up edit) **with control runs**: with the router hooks reverted,
  8 fail — the route bodies add nobody at all; with the create form reverted,
  12 fail.

<!-- END original CLAUDE.md L16805-16911 -->
<!-- BEGIN original CLAUDE.md L16980-17074 -->
## A club's trial, as an audience and as a number in the email (v9.55.0, Aug 2026)

Asked for on BetterComms → Segments: reach the contacts whose club is in a trial
finishing within N days, and the ones whose club's trial has already run out, and
be able to splice the day count into the template.

- **DIRECTORY SCOPE ONLY, and that is not a judgement call.** In the club scope
  every contact belongs to the ONE sending club, so "is the club in a trial" is
  all-or-nothing and answers nothing; a prospect's trial state is also
  BetterCricket's own sales data. `DIR_TRIAL_FIELDS` sits with the other
  outreach fields and the suite asserts the club field set carries none of them,
  per the hard scope rule in `PROJECT_RULES.md`.
- **`services/club_trial_window.py` IS THE ONE DEFINITION, and that is the whole
  point of the feature.** The segment picks the audience and the merge variable
  writes the number into the body, so an email saying "9 days" inside an
  audience built as "at most 7 days" would be the failure. The segment SQL and
  the merge vars read the same subquery and the same day arithmetic; the suite
  asserts the printed figure is EXACTLY the segment boundary (in at `<= n`, out
  at `<= n-1`) rather than merely close.
- **AN EXPIRED TRIAL'S ROW STAYS `status='trial'` WITH A PAST END** — that is
  what `module_subscriptions.sweep_expired_trials` deliberately leaves behind, so
  a past `trial_ends_at` on a `trial` row IS the expired state. A converted club
  has no `trial` rows and correctly reads as neither.
- **THE WINDOW IS `MAX(trial_ends_at)` ACROSS THE CLUB'S MODULES.** A club is
  still trialing while any one module is live, and has expired only once every
  one has run out. Verified both ways: a club with one finished and one live
  module reads as in a trial off the live one's countdown.
- **`ends_at` CANNOT ANSWER "HAS A TRIAL", which is why the subquery carries a
  `has_trial` marker.** It is NULL both for a club with no trial and for one
  whose only trial has no end date — opposite answers. The first cut used it as
  the test and an open-ended trial fell out of every option including "no trial
  on record"; the verification caught it.
- **AN OPEN-ENDED TRIAL ANSWERS NEITHER QUESTION.** It reads as running, never
  as expired, and carries no day count — telling a club whose trial is still
  going that it has finished is the one thing this must not do. Silence where
  the data cannot answer, the same discipline the selection rules keep.
- **DAYS-SINCE HAS ITS OWN FLOOR, NEVER THE NEGATION OF DAYS-LEFT.** Both count
  whole days elapsed, so each floors towards its own end: a trial that finished
  3.2 days ago has been over for 3 whole days, and negating `days_left` (which
  floors to -4) reports 4. Caught by the suite, not by reading the code. Note
  `crm.trial_days_remaining_by_club` still negates its signed figure for the CRM
  card's expired badge and carries that off-by-one; it was left alone rather
  than widened into this change.
- **A FIGURE THAT DOES NOT APPLY RENDERS BLANK, NEVER `0`.** "0 days left" to a
  club that is not on a trial is a lie. Every directory club gets an entry in
  the batched lookup — including one never onboarded — so the token resolves to
  empty rather than going out as a literal `{{trial_days_left}}`.
- **THE TRIAL FIGURES ARE NOT IN `EDITABLE_MERGE_KEYS`.** They are computed
  facts, and a hand-typed override would print a number the audience disagrees
  with. `_apply_overrides` is the one place that rule lives now, and
  `_contact_vars` is the one per-recipient builder the preview, the test send
  and the real send all call — the send's only difference is fetching the whole
  batch's windows in one query, which the suite asserts agrees contact for
  contact with the one-at-a-time path.
- **`{{trial_end_date}}` rides along free from the same lookup** because a
  countdown written at send time is wrong by the next morning, and an email is
  routinely read days later.
- **SUPER-ADMIN ONLY, AND NOW ENFORCED ON THE SERVER RATHER THAN JUST IN THE
  SCREEN.** The frontend gate was already sound (`SegmentsRoute.jsx` mounts
  `InternalSegments`, the only importer of `DIRECTORY_FIELD_DEFS`, on
  `can_switch_clubs && is_marketing_org`) — but the ENGINE refused nothing: a
  hand-made request from a club admin returned nothing only because the
  `MarketingClub` join happens to be empty for a club's own contacts.
  `directory_rules_allowed` is that boundary named, reading the same
  `org_is_outreach` that `/auth/me`'s `is_marketing_org` does, so the screen and
  the engine cannot disagree about who may ask.
- **IT FAILS CLOSED, AND THAT DIRECTION IS THE WHOLE POINT.** A directory rule in
  a club context empties the audience (`where(false())`) rather than being
  dropped — dropping it would WIDEN the segment to the club's entire list, and
  silently emailing everyone is far worse than reaching nobody. The write paths
  refuse with a 422 as well, so a club gets a sentence rather than a segment that
  can only ever resolve to nobody. The guard logs when it fires: an empty
  audience nobody can explain is the worst way to find out.
- **THE FIVE JOIN-LESS DIRECTORY FIELDS ARE A REAL BEHAVIOUR CHANGE.**
  `exported` / `emailed` / `opened` / `clicked` / `enquired` add no
  `MarketingClub` join, so they genuinely DID evaluate against a club's own
  contacts before this — the control run has a club naming `emailed` getting its
  whole list back. No club-facing screen can build one, and the terms are
  defined against outreach sends and prospect enquiries so they mean nothing for
  a club's own members; a segment saved before the two field sets were split
  apart is the only way one could exist, and it now reads as nobody instead.
  **The trial fields alone could not have proved the guard works** — their join
  already emptied them, so those checks pass against the unguarded code too.
- **Verified against a real Postgres**
  (`backend/verification/verify_club_trial_segments.py`, 73 checks through the
  shipped segment engine and route bodies: both scenarios, every boundary, a
  multi-module club either side of the line, the open-ended cases, a converted
  club, an un-onboarded prospect, the send gate still excluding an unsubscribed
  contact on a live trial, another club's contacts never reached, the SQL and
  Python day counts agreeing row by row, and the figures rendered into a real
  email, plus the super-admin boundary from both sides) **with two control
  runs**: with the segment engine reverted every trial rule is silently dropped
  and the audience comes back as all 12 contacts; with only the scope guard
  removed, a club naming `emailed` gets its whole list.

<!-- END original CLAUDE.md L16980-17074 -->
<!-- BEGIN original CLAUDE.md L17075-17125 -->
## Comms has no sync step: it reads the live Directory (v9.12.0, Aug 2026)

Reported from a club with 1,576 players: the Directory showed 1,578 people,
Comms could reach 128. Two separate causes, and the second is the structural one.

- **`sync_from_club` filtered on `Player.status == "active"`**, so last season's
  players and anyone lapsed were permanently unreachable. At Applecross that hid
  **280 of the 408 people whose email the club holds**. Active-only was the wrong
  place to decide an audience — `comms_contacts` is the address book, and the
  list or segment picked at send time is what chooses recipients. Suppression is
  unaffected either way, so an unsubscribe or bounce still skips the address
  however it was targeted.
- **The whole sync CONCEPT is gone** — endpoint, button, api method. Comms works
  on the Directory, which is itself a live read (every BetterStats player, plus
  anyone imported or hand-added in Clubhouse), so there is nothing to sync FROM.
  Filling in an email address is the club's job on the Directory, which is why
  the No-email filter lives there.
- **`comms.reconcile_contacts_from_directory(db, club)`** replaces it. A
  `comms_contacts` row still has to exist, because it carries what the Directory
  has no opinion about: unsubscribe, bounce, complaint, list membership, send
  history. This reconciles that spine on the READ path instead of asking an admin
  to remember. **Only missing addresses are written** — steady state is two reads
  and no write, which is what makes it safe to call on a GET. Hooked at
  `GET /contacts` (covers the Contacts screen AND the Lists picker, which calls
  the same endpoint), `_resolve_audience` (the single funnel for every preview,
  recipient list and send) and the three segment endpoints (which is what makes
  the merged Clubhouse Audiences screen live too).
- **A changed email gains a contact at the new address and keeps the old one** —
  the old address may carry a suppression or send history worth keeping. Names on
  existing contacts are not refreshed, a deliberate cost of the delta approach.
  Contacts are never deleted by the reconcile.
- **Skipped for the outreach org** (`org_is_outreach`) — BetterCricket's own
  marketing list is not a club directory, and reconciling would pollute it.
- **`POST /club-admin/comms/lists/from-directory`** turns a filtered Directory
  selection into an auto list (`source='auto'`, `origin='Clubhouse Directory'`),
  landing in the same "Auto-generated lists" section the CRM export uses. **The
  browser sends person KEYS, never emails** — the server re-reads the Directory
  and takes addresses from its own data, so a stale or tampered payload cannot
  introduce a recipient the club does not hold. Contacts go through
  `_upsert_contact`, which is what stops list-building resurrecting an opt-out.
- **The Directory's own kind-of-member filters came from v9.11.1 on main**
  (`membership_type` / `category` / `player_status`, the Playing and Former
  players pills). This release adds only **Has email / No email** on top, plus
  the header's no-email count. An earlier cut of this branch had its own
  Non-player and Inactive-player pills; they were dropped in the merge rather
  than shipped alongside, because two overlapping ways to ask the same question
  is how the two drift apart.
- **When adding a Comms surface that lists people**, call
  `reconcile_contacts_from_directory` first rather than reintroducing a sync
  button. Do not add a `status` filter to who becomes a contact — targeting is a
  list/segment decision, not an address-book one.
<!-- END original CLAUDE.md L17075-17125 -->

## v9.106.14: No email to a person who asked to be removed (Oct 2026)

The owner asked that BetterComms, and every email, leave out the removed player, and any person who asks. Rather than audit 26 callers of `get_email_provider()` and hope, the block sits where they all converge: the provider returned by `get_email_provider()` is wrapped (`PrivacyGuardedProvider`) and refuses a recipient on the removed list with a `SendResult(ok=False, error="blocked: ...")`, which every caller already handles as a failed send, so it reads as a failure and never as a success (rule 26). The same list is applied in `email_suppression.deliverable()` for the per-club senders and in `comms_segments.sendable_where` so an audience, a count and a "reachable" figure never include the person.

The list is derived on read (`privacy_email._ADDRESS_SQL`), not stored: a stored list would miss an address added to the person's record after the removal, which is exactly how a removed person gets emailed. `hide_at_request` also writes the addresses to `email_suppressions` (reason `manual`, which `deliverable` already treats as blocking everything; source `privacy_request` marks it) and sets `comms_contacts.excluded` on each linked contact, so the existing screens show them as suppressed. `upsert_contact` creates a contact for a removed address already excluded, because the Directory re-creates contacts on every read.

First draft of the audience clause used a correlated `EXISTS` over `Player` and `FeeMember`; two existing suites (`verify_comms_segments_merge`, `verify_admin_contact_list`) caught it: where the outer query already joins `Player`, SQLAlchemy correlates the table away and the statement has no FROM ("returned no FROM clauses due to auto-correlation"), and `admin_contact_list.sync`, which never raises, then silently produced an empty list. It is now independent sub-queries over aliased tables with explicit NULL tests. `verify_admin_contact_list` fails identically on the commit before this change in this sandbox (7 checks, same traceback), so it cannot vouch for that path here; the segments suite (96) and the others pass.

Not done: a family or guardian address is another person's and is not blocked; an email to the family as a whole still goes to the others. The sign-in email of a claimed account is blocked too, so a removed person cannot receive a password reset until support lifts it.

**Verified against a real Postgres** (`verify_privacy_email.py`, 25 checks: the three addresses, the audience, all three send categories, the provider guard and the real `get_email_provider()`, an address and a contact added after the removal, a club trying to un-suppress, an ordinary bounce still removable, restore) **with a control run** against the previous commit: 14 fail (he stays in the audience, the gate and the real provider send to him). `verify_comms_segments_merge` 96, `verify_comms_recipients` 22, `verify_audience_clubs` 19, `verify_club_trial_segments` 73, `verify_notifications` 146, privacy suites unchanged.


## A capped club's email took ten days, and subscribing did not lift the cap (v9.120.6)

Reported: Applecross CC sent "Important Reminder - Thursday 8/10" to 669 players on Thu 8 Oct. The sender saw it on 13 Oct, another recipient on 18 Oct (his reply quotes "Sun, 18 Oct 2026, 8:15am", which is 00:15 UTC, the resume job). Production on 18 Oct: campaign `sending`, 300 sent, 369 deferred, club on `sandbox` with no overrides (50 a day).

Three faults, none a provider outage:

1. **Subscribing never touched `organisations.comms_tier`.** Migration 131 reset every club to Sandbox ("earns production only via a super-admin approval") and nothing in Stripe, invoice or super-admin billing wrote the tier. A club on a BetterAdmin trial cannot request a lift at all (402, `request_limit_increase`), so a paying club had to find the Settings card, ask, and wait. Nothing told it.
2. **The club's daily window was a rolling 24 hours.** `_run_send` stamps `sent_at` when the batch FINISHES (a few seconds after the 00:15 UTC start). The next day's job asks for sends since `now - 24h`, which is a few seconds BEFORE yesterday's stamp, so yesterday's batch still counted and the allowance was 0. A club capped at 50 got a batch every other day. 300 sent in ten days is exactly six batches (8, 10, 12, 14, 16, 18 Oct).
3. **No signal.** The send screen did not say 50 of 669 go today, and a sent email showed no waiting count.

What changed:

- `comms_limits.tier_after_comms_status` / `apply_comms_subscription_tier`, called from `module_subscriptions` (`upsert_subscription`, `set_status`, `remove_module`) for the `comms` key only. Active lifts Sandbox to Production; paused, cancelled or the module removed returns Production to Sandbox; trial and past_due change nothing; suspended and the outreach org are never touched. Only a TRANSITION counts, so a Stripe renewal (re-sets `active`) cannot undo a super admin who set a club back to Sandbox by hand. Because it lives in the writers, no billing path has to remember it.
- `comms_limits.club_sends_today` counts from midnight UTC; `club_daily_remaining` and `preflight` use it. The ACCOUNT ceiling (`account_daily_remaining`) stays a rolling 24 hours because that mirrors AWS. `RESUME_HOUR_UTC` / `RESUME_MINUTE_UTC` are the one definition of when the resume job fires and when the club is told the next batch goes (`next_resume_at`).
- `send_campaign` and `GET /comms/limits` return `sending_now`, `deferred`, `next_batch_at`. `CommsCompose` warns before Send when the audience exceeds today's allowance (and in the confirm dialog), and a sent or sending email shows a "waiting" tile and note while `stats.deferred > 0`. `CommsSettings` Sandbox copy now says subscribing lifts the limit.
- `python -m app.scripts.sync_comms_tiers all [--apply]`: one-off lift for clubs already subscribed (a transition hook cannot see them). Lists, and never demotes, Production clubs with no active subscription (a super admin may have lifted them by hand).

Production recovery for Applecross (not code): set `comms_tier = 'production'`, then run `resume_deferred_campaigns()` through `docker compose exec betterstats-backend`. Running the resume BEFORE lifting the tier defers everyone again.

**Verified against a real Postgres** (`verify_comms_tier_follows_subscription.py`, 48 checks: the rule as a table, the shipped writers committed and re-read, the shipped `send_campaign` and `resume_deferred_campaigns` over three days with a fake provider and a controlled clock, resume start times of 0, 1, 4 and 30 seconds late, subscribing mid-send, the backfill dry run and apply) **with a control run** against the previous commit: 18 fail on exactly the reported behaviour (a Sandbox club sends 50, then 0, then 50: cumulative 50 after day 1 and 100 after day 2; converting a trial never lifts the tier; the send reports nothing about what is held back).

Not done: a tier lift by a super admin does not trigger an immediate resume, so the held-back recipients wait for the next 00:15 UTC run unless the resume is run by hand. `_run_send` has no overlap guard: a resume that starts while the same campaign's first run is still sending can pick up its `queued` recipients, so a hand-run resume should not be fired during a live send.

## Daily product update (migration 353, v9.128.4)

A short, club-facing "what's new" note goes into every club's notification bell at 9am Melbourne time, written by a model from the release notes and posted with **no human review**. The brief from the owner: show new features and some bug fixes, summarised, and keep the backend and internal work away from clients.

**Decisions taken with the owner (asked, not assumed):** AI summarises the changelog automatically; post nothing on a quiet day; all club admins, bell only; publish at 9am with no approval step; safeguards = strict prompt plus word blocklist, a Super Admin log with a Stop switch, and fail closed; one blast for everyone (no per-module filtering); clubs can switch it off in the existing notification settings; everything released since the last blast is read. Where the answers pulled against each other (no review vs. keep internals out) the code is the reviewer, see the four layers below.

**Where things live.** `services/product_blast.py` (the run, the checks, fan-out, Take down), `services/product_blast_ddl.py` (migration 353: `product_blasts` log, one-row `product_blast_control` Stop switch), `routers/product_updates.py` (`/club-admin/super/product-updates`, every route `require_super_admin`), `jobs/scheduler.run_product_update` (cron 09:00, `Australia/Melbourne`, id `daily_product_update`, 30 minute misfire grace), event `product_update` in `notification_events` (category "BetterCricket news", bell on, email off by default) with a catch-up source in `notification_scan`. Screen: Better HQ, Comms, Daily Update (`SuperProductUpdates.jsx`). Settings: `product_blast_model` (default `claude-sonnet-4-6`), `product_blast_changelog_url`.

**The changelog source.** The backend image holds no frontend source (its build context is `backend/`), so `frontend/vite-plugins/emitChangelog.js` writes `dist/changelog.json` (newest 200 releases, only version, date, sortKey, title, items) at build time and nginx serves it with `no-cache`. The backend fetches `{public_base_url}/changelog.json`. A side effect worth keeping: only what is actually deployed can be announced. The file is public, but the same text already ships in the JS bundle and the What's New page.

**Four layers, each fails closed on its own.** (1) The prompt and a forced `post_update` tool whose only outputs are "nothing to report" or a headline plus at most 5 bullets. (2) `check_output`: word blocklists (`TECH_TERMS`, `INTERNAL_TERMS`), structural patterns (version numbers, links, backticks, paths, file names, snake_case identifiers, ids) and shape limits; a failure is logged as `blocked` with what tripped it and the model's raw text, and nothing is sent. Em and en dashes are scrubbed with `llm_text.strip_em_dashes`, "!" becomes ".". (3) Any other failure posts nothing; there is no fallback to raw release notes. (4) The Stop switch starts STOPPED and the DDL never flips it, so a deploy does not begin posting by itself.

**What counts as covered.** By version, not date (`sortKey` can be in the future). `posted`, `skipped`, `blocked` and `retracted` rows cover their versions; `failed` does not, so tomorrow retries. Entries older than `MAX_AGE_DAYS` (7) are never announced. One `posted` row per Melbourne day, enforced by a partial unique index, so the scheduled run and Run now cannot both post.

**Delivery.** `fan_out` emits per live club on its own session via `notifications.emit` (dedupe key `product_update:<blast id>`), so the club's own switches, the person's opt-out and the in-app channel rule all apply. The 08:45 Perth scan also runs a catch-up source for the last two days so a club added after 9am is told; `emit` dedupes. Take down marks the blast `retracted` and deletes only the notifications it raised (deliveries cascade).

**Verified against a real Postgres** (`backend/verification/verify_product_blast.py`, 85 checks: DDL three times, Stop survives a re-run, each leak class blocked paired with a clean line of the same shape passing, stopped posts nothing and a dry run still works, delivery to the right admins and not staff or an inactive club or the inbox, club and bell switches, one a day, failure retried vs blocked/skipped covered, Take down removes only its own rows, catch-up never resurrects a retracted post, the changelog fetch against a real HTTP server, the model request shape, every route behind `require_super_admin`, the job at 09:00 Melbourne). **Control runs:** against the previous commit the module is absent (0 pass, 1 fail); with the leak check removed 14 checks fail and a database-migration draft posts to two clubs; with coverage narrowed to posted rows 3 checks fail (a blocked or quiet release is read again every day). UI: `frontend/verification/verify_product_updates_browser.mjs` (30 checks: exact request on the wire for Start, Stop, preview, Run now and Take down, a preview writes nothing, the bell keeps its line breaks, 390px no overflow, a club admin gets no screen). `verify_notifications.py` (146) still passes, `audit_route_access` passes.

**Operating it.** Open Daily Update, press Preview the next post and read it, then Start. It posts nothing while stopped, and Run now is off while stopped. To pull a bad post: Take down. Adding a blocked term is a one-line edit to `TECH_TERMS` / `INTERNAL_TERMS`.

Not done: no per-module filtering (a club hears about features of modules it does not hold); no editing of a draft before it posts (by decision); the blocklist is a backstop, so a leak phrased without any listed word and without a structural tell would pass, which is why Take down and the log exist; `scan_org` rolls the whole club back when any later source fails, which would also drop a catch-up emit raised earlier in the same run (existing behaviour, the 9am fan-out is unaffected).

### Bell no longer lists changelog releases (v9.128.4.1)

Asked for after the daily update shipped: "replace all the previous notifications with the daily update". Clarified with the owner as the bell's release-notes entries only; no stored notification is deleted. `NotificationBell` (badge), `NotificationModal` (the "What's New" section and its Mark all read condition) and `AdminLayout` (the Super Admin login auto-open) stopped reading `CHANGELOG`; the badge is now `unseen_count` alone, and the daily update arrives as a stored notification inside it. The What's New page (`AdminChangelog`) and `users.last_seen_app_version` are untouched. `frontend/verification/verify_product_updates_browser.mjs` gained 4 checks (34 total); control run against the previous bell shows a "99+" badge and the release list. `verify_notifications_browser.mjs` (56) still passes. Open: the daily update's link still goes to the What's New page, which lists the full technical text.

### What's New page shows the daily updates; staff see them in the bell (v9.128.4.2)

Reported after v9.128.4.1 went live: neither the changelog page nor the owner's bell showed a daily update. Two causes, one of them by design. (1) The Stop switch starts STOPPED, so nothing exists until a super admin presses Start (or Run now). (2) The owner is a super admin acting as a club, and `recipients_for` never includes staff, so even a posted update has no delivery for them; the bell reads deliveries. Fixes: `GET /club-admin/product-updates` (open to any signed-in club user, on the `audit_route_access` open list) feeds the What's New page (`AdminChangelog.jsx`), which now lists posted updates for everyone and keeps the raw release history under "Release history (staff only)"; `product_blast.staff_alerts` adds the last two days' posts to a super admin's bell summary as already-read rows so they can see what clubs see without inflating the badge. `verify_product_blast.py` 93 checks, `verify_product_updates_browser.mjs` 40 (control against the old page: the What's New screen check fails), `verify_notifications_browser.mjs` 56, `audit_route_access` pass.

### The daily update corrects its own drafts (v9.128.4.3)

First live preview was held back because the model's headline ran past 80 characters after a week of releases (the first run covers up to `MAX_AGE_DAYS`). "Automate this" was read as: a rejection the model can fix should not cost the day. `product_blast._run` now tries up to `MAX_ATTEMPTS` (3) drafts; a retry is the same request plus the rejection reason (with measured lengths) and the previous draft as data. The checks are unchanged and still alone decide what posts, so a retry is a new draft, never an exemption. A model error on any try is `failed` (versions not covered), a "nothing client-facing" answer on any try is `skipped`, and three rejected drafts is `blocked` ("Held back after 3 tries"). The prompt now states the limits (headline under 70, bullets under 160 characters, pick the few most important things when there is a lot). `verify_product_blast.py` 106 checks; control with `MAX_ATTEMPTS = 1` reproduces the blocked long headline. Not changed: the blocklist, the Stop switch, one post a day.

### Backfill and the missed-run safety net (migration 354, v9.128.5)

Asked for: make sure it posts by itself going forward, and backfill every date in the changelog. **Going forward:** once Started, the 9am job already posts with no preview or Run now (those are optional checks). The gap was a restart across 09:00: APScheduler keeps jobs in memory and does not replay a run the process was not alive for, so the earlier "30 minute misfire grace" was wrong and has been removed. Now `product_blast.run_missed_today` runs at start-up (one-off, 3 minutes after boot) and hourly 10:05 to 17:05 Melbourne; it does nothing before 9am, once the day has a `posted`/`skipped`/`blocked` row, or after `MAX_FAILED_RUNS_PER_DAY` (3) failures, and respects the Stop switch. **Backfill:** `product_blast.backfill_history` (Super Admin, Daily Update, History card, `POST /backfill`, background task, progress in `BACKFILL_STATE` polled from the overview) writes one note per past day (strictly before today, every uncovered release that day, up to 60) through the same `write_note` draft, check and retry path as the daily run. **Nothing is sent:** rows carry `product_blasts.backfilled` (migration 354, `BACKFILL_STATEMENTS`), which the fan-out, the scan's catch-up, the staff bell and the Super Admin log all skip; they show only on What's New (`public_updates`, limit 500). A day that already has a posted row is skipped, a failed day stores nothing (picked up next run), three failed days in a row stop it (no key, model down). The whole history comes from `changelog-all.json` (about 1MB, emitted by `emitChangelog.js`, served `no-cache`), read only by the backfill; the daily run keeps the 200-release `changelog.json`. At the time of writing the history is 1,175 releases over 140 days, so a full backfill is about 140 model calls. `verify_product_blast.py` 136 checks, `verify_product_updates_browser.mjs` 46; control with `AND NOT backfilled` removed from the catch-up and staff queries fails exactly the two "never reaches a bell" checks.


### Trial sign-ups carry their club onto the internal list, and club admins as Clubs Directory contacts (v9.157.1)

Asked for: a person who signs up through `/trial` (a Meta ad or a website visit) becomes the club admin, and BetterCricket now knows their club. If they are not already on the Super Admin internal BetterAdmin Comms contact list, a successful registration must add them so they appear in Segment and Static lists. And a script that compares every club admin, for every club (trialling, expired, subscribed, paying), with the contacts already pulled from PlayHQ / Play-Cricket and stored in the Clubs Directory, and stores the admin as a Contact where they are not one.

**What was already built.** The first half existed: `self_serve_trial.submit` calls `admin_contact_list.queue_sync(org.id)` after its commit, which upserts the admin into the outreach org's `comms_contacts` and adds them to the "Super Admin User Contact List" static segment (see "Every club admin, on one internal list", v9.56.0). Nothing tested it on the real path: `verify_trial_two_field_signup` stubs `queue_sync`, and `verify_admin_contact_list` was already failing at baseline because it still queried `comms_lists`/`comms_list_members`, which the Lists to Segments merge (migration 304) replaced. So "does a /trial registrant land on the list" had no proof either way.

**The one real defect, found by running it.** `verify_trial_registration_contact.py` drives the shipped public `submit` with the hook live and then runs the background tasks. A club already in the Clubs Directory is linked by onboarding and the contact carries it. A club the crawl never found has no Directory row at registration (`_onboard_club_core`'s link is a documented no-op for it); the row is created later by the CRM task `_resolve_self_serve_club`, which runs AFTER the admin-list sync. The contact was therefore filed with `marketing_club_id` NULL and nothing ever linked it, so `{{club}}`, `{{association}}` and `{{trial_days_left}}` rendered blank and a named-club segment never matched them. Fix: `crm._sync_trial_registration` re-runs `admin_contact_list.run_sync(org_id)` after its own commit. Idempotent, `upsert_contact` fills a blank club link only, and it covers the super-admin New Club flow too. Control: the suite against the original `crm.py` fails exactly "the contact is tied to THAT club" (24 of 25); with the fix 25 of 25.

**What the registration does not do.** The form asks for first name and email only (v9.144.2), so there is no mobile on a fresh registrant; the request described a form with full name, email and mobile. Comms contacts have no phone column at all; the mobile lives on the Directory contact, which `_resolve_self_serve_club` already creates for the registrant (role `Club Admin`, rank 1, `outreach_selected`). Not changed: bringing mobile back to the form is a conversion decision.

**The script.** `app/scripts/ensure_admin_directory_contacts.py` over `services/admin_directory_contacts.py`, rule 23a in the guide. Plan then apply, so the dry run and the apply read one plan and a person added for one admin counts as a Contact for the next admin of the same club (two accounts on one mailbox are one contact). Matching: email is an identity; a full name (two words or more, any order) counts as the same person and is LISTED for review; a first name alone never does. `--email-only` turns name matching off. Everything it stores is additive: an existing contact is never touched (a snapshot of every column of every existing row is identical before and after). Verified in `verify_admin_directory_contacts.py` (46 checks, a real Postgres): club per rule, dry run equals apply, second apply writes nothing, a Rediscover prunes a crawled officer (so the check can remove a row) but keeps what the script stored. Controls: first-name threshold lowered on BOTH sides of the index (lowering one side is masked by the other), the opt-out check removed, `source='api'`; each fails exactly its own checks.

**Also fixed.** `verify_admin_contact_list.py` now reads segments and applies `club_teaser_ddl` (69 of 69). Other suites touching `_sync_trial_registration` (`verify_returning_admin_reregister` 27, `verify_returning_club_followup` 34, `verify_trial_two_field_signup` 29, `verify_lapsed_trial_is_new` 43) pass unchanged; `verify_meta_ads_new_tags_e2e` fails identically on the original code (it needs its browser leg run first).

**Operating it.** Dry run first, read the "treated as already a Contact, by name only" list, then `--apply`. Run `backfill_admin_mobiles` before it so new contacts carry a mobile, and `sync_admin_contact_list` for the Comms side (independent, either order). Undo with `DELETE FROM marketing_club_contacts WHERE source = 'club_admin'`.

**Follow-up, same release: the Directory contact at registration.** Asked for after the script: store the Directory contact at registration too, with the same check. The CRM task already created one, but by email only, so a committee member signing up under a personal address with their full name got a second contact. `engagement._resolve_self_serve_club` now matches through `admin_directory_contacts.find_contact`; the matching moved out of `plan` into a shared `ContactIndex` so the script and a registration use one definition (script suite unchanged at 46). A match by NAME is never edited (the old same-address behaviour of ticking the contact for outreach is kept for an email match only). An opted-out address is stored `subscribed=False`, unticked. Suite `verify_trial_registration_contact.py` grew to 34 checks; against the original `engagement.py` it fails exactly the duplicate-by-name and the suppressed-address checks (3 of 34). A first draft returned the index's `(contact, via)` tuple from `find_contact`, so every registrant looked like an existing contact; the new checks caught it before commit.

Not done: an admin added to an existing club AFTER registration is only picked up by re-running the script (no hook there); clubs with no Directory row are skipped and reported, not created; `ensure_segment`'s empty-rules widen risk is noted in the guide's open follow-ups, not changed.

**First live dry run (224 admins: 147 matched by email, 6 by name, 64 to add, 7 with nothing to store).** It surfaced two yopmail test accounts that would have been stored as ticked "Club Admin" contacts. The backfill now skips throwaway-mail domains (`TEST_MAIL_DOMAINS`, subdomains included, any case) and lists them; suite 49 checks, and with the skip removed it fails the new checks.

## Campaigns: automated email sequences (v9.172.0, migration 418)

BetterAdmin, Comms, **Campaigns**: a super admin working as the BetterCricket outreach org sets up a sequence that connects an existing Segment (who), Templates (what) and the Email send path (how). Built for internal use first; clubs later.

**What a campaign is.** Name and goal (none, a paid module, or a segment); an entry segment; who at the club receives (Primary Club Admin, all contacts, chosen roles, or only contacts in the entry segment); a schedule (rolling enrolment that stays open, or a recurring run that picks the audience afresh daily, weekly, fortnightly or monthly); a send time and time zone (default 09:00 Australia/Melbourne); and 1 to 30 steps, each timed from enrolment, the previous email, or the club's trial end (before or after), each with a default template and optional per-segment template rows tried in order.

**Running.** `comms_campaigns_tick` runs at minutes 3, 13, 23, 33, 43 and 53 of every hour. A rolling scan for newly qualifying clubs is throttled to 30 minutes. Before each send it re-checks the goal, resolves the recipients again and applies suppression. A purchase cancels the remaining reminders and marks the club Goal reached; other clubs carry on. Trial-anchored due dates are computed live, so a trial extension moves unsent emails.

**Reporting.** Overview (status, next activity, enrolled, active, completed, goal reached, people emailed and emails sent as separate figures, delivered and bounced where SES confirmed), Recipients (search, sent, waiting, skipped, failed and goal reached filters), Individual history (events in order with the template, why it was chosen, who it went to, why later emails were skipped, and what is due next), Steps and templates. The sent message also appears in the contact's existing Email history because it is an ordinary `comms_recipients` row.

**Verification.** `verify_comms_sequences.py`: 88 checks on a real Postgres. Controls: `VERIFY_CONTROL=sendable` (suppression bypassed) and `goal` (goal check bypassed) each fail exactly the checks that cover them. Test artifacts fixed along the way: a contact created before its club flushed (FK), a harness missing `platform_settings` (aborted transaction in the send preflight, a pre-existing swallow-without-rollback in `comms_limits`), and `MissingGreenlet` after a test-side rollback. `verify_comms_campaigns_browser.mjs`: 45 checks on the real screen with the API stubbed. Two first-run failures were the script reading CSS-uppercased badge text; no product change.

**Not done, by decision.** Failed sends are not retried. No "onboarding complete" segment field exists, so the branch at 7 days uses any saved segment. A rolling campaign enrols a club once. Only super admins in the outreach workspace can see or call any of it.

## Segment rules for club admins and the primary admin (v9.172.1)

Asked for so a campaign can reach the person conducting a trial. Two Super Admin segment rules, "Is a club admin" and "Is the club's primary admin" (yes or no). Read as live rules off `users` and `club_memberships` rather than as contact tags, because a tag would keep emailing the old primary admin after a reassignment. Matched to the contact by email, case-folded. Combine with "Club trial is running now" and "Days left in trial" to reach the trial's person. The existing "Club primary admin" rule (assigned, unassigned, not on the platform) is about the club and is unchanged. Verified on a real Postgres, 27 checks, control on the previous engine fails 16.

## Campaigns: All Club Admins, Perth, master-detail layout (v9.172.2)

Three changes after first use. A new recipient mode `club_admins` sends to every club admin account at the club (the Primary Club Admin alone remains its own option); the default send zone is Perth, and the zone is now a dropdown of Australian zones; and the Campaigns screen was rebuilt on the Templates and Segments shape (`CrudPanes`, `RecordListPane`, `DetailPane`) with the campaign in the URL. Existing campaigns keep their stored zone. `verify_comms_sequences.py` grew to 93 checks (three admins at one club, one off the contact list; the previous engine fails the three new ones) and `verify_comms_campaigns_browser.mjs` to 56 (rail, detail beside it, selection by click, auto-select, header search, the option list and its order, zone sent on save).

## Days left counts calendar days; "equal to" added (v9.172.3)

Reported on Segments: "Days left in trial at least 13" returned 4 clubs where the Trial Summary showed 2 that had signed up today. "Days left" was the floor of the elapsed hours, so a club that signed up today for 14 days read 13 and a bit, nobody could ever read 14 (at least 14 returned nothing), and today's and yesterday's signups both read 13. It is now the calendar days between today and the end date in Perth (`club_trial_window.days_left` and `days_left_sql`, one definition). A trial that has finished keeps the negative floor, so "not finished" is still `days >= 0`. The same number now drives the segment rule, `{{trial_days_left}}`, the Trial Summary's "N days left", and the campaign step timing (a "7 days left" step goes out at the send time on the Perth date seven days before the end, and is skipped if the trial ends before that time). The Trial Summary previously truncated hours in its own code, which is why it showed 13.

Numeric rules gained "equal to" in the picker (the club-side stat rules already handled `eq` in the engine; the picker never offered it). All the comparisons now go through one `_compare`.

Verification: `verify_trial_days_calendar.py` (23 checks; the control run on the previous service code fails 11, including equal to 14, `{{trial_days_left}}` printing 13 and the "14 days left" step being skipped). `verify_club_trial_segments.py` and `verify_comms_sequences.py` had fixtures offset from the current instant, which now land on a different date depending on the hour; they are pinned to Perth dates.

Not changed in v9.172.3: the Sales workspace and CRM card kept their own floor count (see v9.172.4 below). Saved trial segments and Campaign entry rules keep their numbers, but the number now means the calendar figure, which is the old figure or one higher, so a saved "at least 13" or "at most 7" selects a slightly different set of clubs. Worth a look at the saved ones.

## Sales workspace and CRM card use the same day count (v9.172.4)

`crm.trial_days_remaining_by_club` was the last place computing `(ends_at - now).days`. It now calls `club_trial_window.days_left`, so the Sales workspace list and drawer, the CRM deal card, the trial sort, the expired badge and the extend-trial check all read the Perth calendar figure: a club that signed up today for 14 days reads 14 there as well as in Segments, the Trial Summary and `{{trial_days_left}}`. Sign is unchanged (negative once finished, so the EXPIRED badge and `reset_start` still work), and the per-module dictionary shape is unchanged. The CRM "trial expiring between X and Y days" filter and the trial-days sort compare the new number, so a saved range shifts by up to one day.

Verification: `verify_trial_days_calendar.py` grew to 30 checks; the control run on the previous `crm.py` fails 3 (card reads 13 for today's signup, 6 for a trial ending in a week, and the per-module figures).

## All Clubs uses the Perth day count and the Perth date (v9.172.5)

All Clubs worked out its own trial days in the browser: hours until the soonest module trial ends, rounded UP, so every club that signed up in the last 24 hours read 14 (today's and yesterday's together), and its "Registered: Today" and "Ran today" filters compared dates in the browser's time zone. `_module_subs_payload` now sends `trial_days_left` (`club_trial_window.days_left`, null unless the module is on a trial) and the badge shows it. The "Ending soon" chip is unchanged: it tests the hours left against the 3-day window, which is what the trial nudge, the Trial Summary and the CSV export use. The date filters and the Created and Last synced columns format with `Australia/Perth`. The soonest-module rule on this screen is left as it was; Segments counts from the latest, deliberately, because it decides who is emailed.

Verification: `verify_trial_days_calendar.py` (34 checks, control fails 4 on the missing field) and `verify_all_clubs_trial_days_browser.mjs` (6 checks in a browser pinned to Pacific/Auckland with "now" at 22:00 on the 8th in Perth and 03:00 on the 9th in Auckland; the control on the previous page fails 3: the badge, the Perth date and the Today filter).

## Entry segment summary and a Preview that follows the choice (v9.172.6)

Reported on a Trial nurturing campaign: the entry segment "Started a Trial" read 100 clubs where about 20 were expected, and toggling Include them against Only clubs that qualify from now on changed nothing on screen. Both were true to the engine. "Started a trial" is the historical onboarding-method rule, so it holds every club that ever started one, including trials that ended 100 days ago (the Preview rows showed "-104 days left on trial"), and the radio only decides whether a baseline is written at activation, which the Preview never reflected.

Changes: `segment_summary` and `GET /segment-summary` (clubs, reachable contacts, clubs in a running trial, clubs with a finished trial) feed a line under Entry segment on Setup, with a warning when finished trials are in it. `preview()` returns `trial_ended_clubs`, shown as a warning in the Preview. The Preview's "Would be enrolled now" and "Contacts get the first email" show 0 and the table is greyed and labelled "left alone" under Only clubs that qualify from now on. A per-step "who receives this today" projection is not built; the Preview is where it belongs if wanted.

Verification: `verify_comms_segment_summary.py` (12 checks; the control run on the previous service and route code fails 11) and the campaigns browser suite (61 checks; the control run on the previous screen fails the 5 new ones).


## Per-step schedule in Preview and activate (v9.172.7)

The Preview now answers "who gets each email, and when": one card per step with the clubs and contacts that would get it, each send date with its club and contact count, the template rows in use, and clubs that would skip the step with the reason. It is the engine's own `compute_due` and `choose_variant` run for the clubs that would be enrolled today, so it cannot drift from what is sent. Under "Only clubs that qualify from now on" the counts show 0 and the cards are greyed. Recurring campaigns show no schedule, because each run picks its clubs afresh. Stacked cards rather than a table so the dates stay visible at 390px.

Verification: `verify_comms_sequences.py` grew to 100 checks (the control run on the previous reports module fails the 7 new ones) and the campaigns browser suite to 67, including the Preview at 390px.

## Recipients per email step (v9.172.8)

The campaign-level "who gets the email" could not express "welcome to the Primary Club Admin, second email to all Club Admins, third to every contact". Each step now carries an optional `recipient_mode` (and `recipient_roles` for roles), shown as a Sent to select with "Campaign default: ..." first. The campaign setting became the default. A step's recipients are worked out under its own rule at send time, so a new Primary Club Admin or a newly added admin is picked up per email, and every contact still passes `sendable_where`. The Preview step cards show "To: ..." per step, and an enrolment's upcoming list shows who each remaining step goes to. The `recipient_rule` written to each event's criteria is the step's rule.

Verification: `verify_comms_step_recipients.py` (13 checks; the control run that ignores step rules fails 7), `verify_comms_sequences.py` still 100, and the campaigns browser suite at 70 (the old screen fails at the first new check, because the control screen has no per-step select and the run stops there).

## Step field order and honest Preview dates (v9.172.9)

Two review points. The step editor now reads Step name, Send (template rows and the segment row button), Sent to, then days and timing, because the template and the audience are what a person decides first. The Preview's per-step dates looked like a fixed calendar, but a rolling campaign enrols clubs on different days, so each step card now leads with its timing in words and labels the dates "For the clubs that qualify today", with a line that a club joining later gets its own dates (moved by its join date, or following its own trial end). Under Only clubs that qualify from now on there are no dates to show, so the card says so.

Verification: the campaigns browser suite (72 checks) covers the field order, the timing in words and the dates dropping away under Only clubs that qualify from now on. The control run on the previous screen was not repeated for this layout-only change.

## Emailed sign-in links name the club (v9.172.9.3)

The notification digest's "Open BetterCricket" button pointed at `{public_base_url}/admin`. That URL carries no club: signed out it reached the generic BetterCricket sign-in, and a staff member signed in at their home organisation (named BetterCricket) saw that organisation's dashboard, which read as a bogus club. A new `services/club_login_link.py` builds `/login?club=<slug>` (and `&next=/admin/...` for a deeper page); `Login.jsx` reads `club` and `next` (both validated), shows the club's name, forwards a reader already signed in at that club, and notes when they are signed in at another.

Three senders use it. The digest (`notification_scan.digest_links`, used by `dispatch_emails` and `send_test_email`). The trial lifecycle nudges (`trial_lifecycle._admin_url`; the started, converted, no-historical-data and module-unopened emails now link through the club login, the two pricing links stay public). The sales emails: the stored template rows still hold `{base}/login`, so `sales_email.render_template` rewrites that href at render time (`rewrite_plain_login_links`), the hardcoded fallback builds the club link directly, and `sales_workspace.send_email` rewrites the rep's edited body once more before the UTM tags go on. The slug comes from `MarketingClub.existing_org_id` (`_club_login_slug`); a prospect with no account keeps the plain `/login`.

The trial lifecycle emails are due to be retired in favour of BetterAdmin Comms Campaigns (trial-anchored steps, rule 56), so that edit is the minimum, not an investment.

Verification: `verify_club_login_links.py` (14 checks, pure; the control run with the old plain links fails 8) and `verify_notifications.py` gained checks that the digest's button, footer and plain-text body carry `club=applecross`, that no href is a bare `/admin`, and that the test email does the same. That suite needs Postgres and was not run in the session that wrote it. The real trial composers and the sales hardcoded builder were run with their imports stubbed and every club link came out as intended; `Login.jsx` parses but was not run in a browser.

## The welcome email shows the club's live home page (v9.172.10)

Asked for: a PNG of the club's BetterCricket public home page in trial email 01, with a line saying "here it is, it's live", and the PNG a link to that live page. The teaser pictures were not usable: they are drawn from a Cricket Australia snapshot for a club that has not registered, and they link to a "claim this club" page.

What shipped. `services/club_page_images.py` draws `betterat.cricket/<slug>` with the teaser renderer's Chromium (`HomeRenderer.shoot_home`, 1280x860, one screenshot of the page above the fold) and stores it as `club-pages/<slug>.png` on the teaser image volume. `routers/public_club_page.py` serves it at `/api/public/club-page/<slug>/image.png`, and only while the club's page is itself public (not archived, active, no Draft PIN), so a locked club's picture stops loading from old emails. Two merge variables, `club_page_url` and `club_page_image_url`, are wired into `comms._trial_vars` and the two batch builders. `comms._merge` gained optional blocks, `<!--if:key-->...<!--/if-->`, kept only when the key has a value. Email 01 carries the picture, a link around it and the sentence inside such a block.

Timing. A new club's first sync takes minutes to hours, so at day 0 the home page is empty. The decision (the user chose "hold until ready"): a Campaigns step whose template contains `{{club_page_image_url}}` is held with the reason shown on the enrolment until the picture exists, and after 24 hours from when it was first due it sends without the picture section. A club with no public page is not held, because it would never get one. The drawing job runs every ten minutes at :01 and draws up to five clubs: live customers (the `club_teaser_link.LIVE_CUSTOMER_SQL` definition), registered in the last 60 days, with at least one player, no picture or one older than 14 days. A page with no games or players yet is reported as waiting, never drawn.

Traps. `Dashboard.jsx` carries `data-club-home`, `data-ready` and `data-has-data` on its root, and the renderer waits for them. The renderer aborts the page's usage beacons (`**/api/usage/**`), otherwise every drawing would count as a visit and lift the club's engagement score. `run_sequence` imports `club_page_images` at module level: a local import further down the function made the earlier hold check an `UnboundLocalError` before it was moved.

Verification. `verify_club_page_images.py` (51 checks, no database or browser): slug and path safety, the hold matrix and cutoff, vars for drawn, undrawn, empty-file and bad-slug clubs, a batch where one club is not ready, one throws and one returns junk, and the real email 01 rendered through the real `_merge` with and without a picture. The control run (no optional blocks, no hold) fails 9 checks. A real Chromium drove the built Dashboard with the API stubbed: `data-ready` stays 0 while the leaderboard is slow, flips to 1 with `data-has-data` 1 or 0 as the data says, and the usage beacons were aborted. Not run here: the `candidates()` SQL and the hold inside `run_sequence` (both need Postgres), and `HomeRenderer` itself (the Python Playwright package is not installed in this sandbox).

## Build the club home page picture by hand (v9.172.11)

Asked for: a script that builds `club_page_image_url` for an existing club, and a button on All Clubs that builds or rebuilds it for the filtered list.

`club_page_images.py` gained `resolve_clubs` (ids or slugs or everyone, returning drawable targets and a named reason for each club that cannot be drawn), `draw_clubs` (one club at a time, one result each, a stop check between clubs, a failing club never stops the list) and a background list (`start_bulk`, `bulk_status`, `cancel_bulk`) that mirrors the public-page rebuild: in the server process, one list at a time, up to 1000 clubs, a one second pause between clubs. `scripts/build_club_page_image.py` takes `--club SLUG` (repeatable) or `--club all`, is a dry run until `--apply`, and exits 1 only when a club failed outright (a club still waiting for data is not a failure). Three Super Admin routes under `/club-admin/super/club-page-pictures` (start, status, cancel). `ClubPagePictures.jsx` sits above the club list and sends the ids of the list as filtered.

Choices worth knowing. A hand-run draw always replaces the picture; the scheduled job only fills a missing or old one. Eligibility is "the page is public" (active, not archived, no Draft PIN, not the outreach club), not "live customer", so a Super Admin can picture any club. The manual list has its own state and does not take the scheduled job's lock, so a long list cannot starve a new club's welcome email of its picture. The button's count is the filtered list, which includes archived clubs when Show archived is ticked; the server skips them and says so.

Verification. `verify_club_page_images.py` grew to 93 checks: `resolve_clubs` against a fake session (archived, Draft PIN, inactive, outreach, bad slug, unknown id, duplicates, case, `all`), `draw_clubs` (statuses, stop between clubs, a broken callback), the background list (a second list refused while one runs, cancel stops after the club in flight, counts match results, cap, nothing drawable, a browser that will not start ends the list with the error), and the script's dry run and `--apply`. The control run (the new functions removed) fails 13 checks. The real All Clubs screen was driven in Chromium with the API stubbed: the button's count follows the page's search, the POST carries exactly the filtered ids, progress, skipped and per-club results show, and there is no overflow at 390px. Not run here: a real Chromium draw of a real club, and the routes against the real app (no Postgres or SQLAlchemy in this sandbox).

## The home page picture URL 404ed in production (v9.172.11.1)

A Super Admin built a club's picture from All Clubs (the panel said Drawn, the preview resolved `club_page_image_url` with a `?v=` fingerprint) and opening the address showed nginx's own `404 Not Found`, not the app's JSON 404. Cause: `frontend/nginx.conf` has a regex rule that serves every `.png` straight from disk, and nginx tries regex locations before the `/api` prefix, so `/api/public/club-page/<slug>/image.png` never reached the backend. The teaser pictures hit the same trap earlier and carry their own proxy block; v9.172.10 added the route and the file but not the block. Fix: a matching `location ~ ^/api/public/club-page/[a-z0-9][a-z0-9-]*/image\.png$` block above the static rule, and three checks in `verify_nginx_api_image_routes.sh` (the picture reaches the backend, an unknown slug gets the backend's JSON 404, any other `.png` under that folder is still nginx's). Run against the real nginx 1.24 with a stub backend, the shipped config passes 8 of 8 and the previous config fails the new picture check (nginx's HTML 404) and nothing else.

The same screenshots showed the template body holding `{{club_page_url}}` and `{{club_page_image_url}}` as plain text lines, so the preview printed the two addresses as text. The variables only draw a picture inside `<img src="{{club_page_image_url}}">` (in HTML mode), wrapped in `<a href="{{club_page_url}}">`; the ready-made section is in `docs/email-templates/trial-nurture/01-welcome-and-demo.html`. Needs a frontend deploy (the nginx config is baked into the frontend image).

## A bare {{club_page_image_url}} shows the picture (v9.172.11.2)

With the nginx fix deployed the picture loaded, but the club's email preview still printed the address as text. The body held `{{club_page_image_url}}` on a line of its own: a merge variable is only an address, and turning it into a picture needs `<img src="...">`, which the visual editor makes easy to skip. Asking people to switch to HTML mode for the most obvious use was the wrong answer.

`club_page_images.embed_bare_picture` rewrites each token that stands as text (not inside a tag, not after `=`, a quote, `(` or `/`) into a linked `<img>` wrapped in `<!--if:club_page_image_url-->`, so with no picture the line disappears. `comms._render_parts` applies it to the body only (the plain-text path after `_body_to_html` has escaped it, so the inserted HTML is not escaped), and the subject is merged without it. It leaves tokens inside tags alone, which keeps email 01's section byte for byte and makes a second pass a no-op. The `MERGE_VARIABLES` description now says to put it on a line of its own.

Verification: `verify_club_page_images.py` now 110 checks; the real `_merge` and `_body_to_html` (lifted by AST) run on the body as typed in the editor, on a plain-text body, with and without a picture, on email 01 unchanged, on tokens inside `src=`, single quotes and `url()`, twice in a row, and the source is checked so both `_render_parts` branches call it and the subject does not. The control run (function removed) fails 14. Not run here: the live preview in BetterAdmin.

## A bare {{club_page_url}} is a live link (v9.172.11.3)

The same editor habit as the picture: `{{club_page_url}}` typed in the copy ("...is now live at {{club_page_url}}") sent the address as plain text. `club_page_images.link_bare_page_url` now turns each such token into `<a href="{{club_page_url}}">{{club_page_url}}</a>` inside `<!--if:club_page_url-->`, so a club with no public page gets no empty link. It skips a token inside a tag, and a token inside an existing link's text (found by comparing the last `<a` with the last `</a>` before it), so hand-built links are untouched. `embed_club_page` runs it and `embed_bare_picture` in turn, and `comms._render_parts` calls that on the body only. The outreach UTM tagging still tags the href, not the visible address.

Verification: `verify_club_page_images.py` is 125 checks, with the real `_merge` and `_body_to_html` lifted by AST: the body as typed in the editor, a plain-text body, no page or picture, a nested-link case, hrefs and single-quoted tokens, email 01 byte for byte, idempotence. The control (functions removed) fails 15.

## Trial sign-up person merge variables (v9.172.14)

Asked for two template variables for a club: the first and last name, and the email address, of the person who signed up for the trial. `{{trial_signup_name}}` and `{{trial_signup_email}}` resolve in order from the self-serve registering admin (the `marketing_club_contacts` row with source `self_serve_trial`, the same first choice the CRM uses to seed a deal's contact), then the club's Primary Club Admin account, then the longest-standing Club Admin. The name is first plus last name from the account, else its display name, else blank; the email always prints when an account exists. A club with no BetterCricket account resolves both to blank. They are outreach-only (BetterCricket context), shown in the editor's variable list from `/merge-variables`, and resolve through the same four places as the trial figures. The editor's sample club shows a made-up person so the layout can be checked.

Verification: `verify_trial_signup_vars.py` (17 checks against a real Postgres, including an email to the club's President rendered through the Campaign send; the control run with the variables not supplied fails 10), plus `verify_comms_sequences.py` (100) and `verify_comms_step_recipients.py` (13) unchanged.

## Editing the sign-up person on a contact (v9.173.5.1)

Reported: editing a contact's `{{trial_signup_name}}` in Comms did not save. The contact record built its `editable` list from every variable in the context, while `update_contact` only keeps `EDITABLE_MERGE_KEYS`, so the trial figures, teaser and club page links (and, from v9.172.14, the sign-up person) showed an input whose value was silently dropped on Save. Two fixes: `editable` is now limited to the keys the save keeps, so computed variables read "(auto)"; and `trial_signup_name` / `trial_signup_email` joined `EDITABLE_MERGE_KEYS`, with a per-contact value winning over the derived one and a blank reverting to it (they have no segment behind them, unlike the trial figures).

Verification: `verify_trial_signup_vars.py` grew to 24 checks, including a PATCH through the route body read back from the database, the preview, test send and a real Campaign send using the edit, and a blank reverting. The control run on the previous `comms.py` fails 6.

## The campaign log (v9.173.6)

Asked for: "view a campaign log to see which clubs and contacts (and which segment they were in) received emails (and which template it was based on) each date providing a full, searchable log (by date, date range, club, contact, template and segment)".

What was built, all on data the engine already writes (no migration):

- **Source.** `comms_sequence_events` (`V`) joined to `comms_sequence_enrolments` (`E`) on `V.enrolment_id`, scoped to `V.sequence_id` and the attempt event types. The row's template is `V.template_name`; the segment that chose the template row is `V.criteria->>'matched_segment'` (null for the step's default row); the segment the club entered through is `E.entry_criteria->>'segment'`. Delivery comes from `_delivery_by_recipient` for the page's sent rows only.
- **Filters.** `date_from`, `date_to` (yyyy-mm-dd, Perth time, 422 if malformed or reversed), `club` and `contact` (case-insensitive contains; contact matches name or email), `template` and `step` (exact, from the facet lists), `segment` (row segment or entry segment), `result` (sent, failed, skipped; sent includes in-flight "queued"). Anything else is a 422.
- **Response.** `{total, limit, offset, totals{sent,failed,skipped,clubs,contacts}, timezone, rows, facets{templates,steps,segments}}`. Totals describe the whole filtered set, not the page. Page size capped at 200. The CSV (`/log.csv`) takes the same filters, is capped at 50,000 rows, and is stamped in Perth time with date and time (hh:mm) in separate columns. Follow-up from the user: every on-screen row carries its own date and a 24 hour hh:mm, and everything is Perth time, not the campaign's zone.
- **Screen.** A Log tab beside Recipients: date presets, from and to dates, club, contact, template, segment, step and result, a summary line, Export CSV, Clear filters, rows grouped under day headings, a row opens the existing history drawer. Rows are wrapping cards, not a table, so 390px does not overflow.

Proof: `backend/verification/verify_comms_campaign_log.py` (30 checks against real Postgres through the shipped route bodies and the real engine; `VERIFY_CONTROL=no_log` removes the routes and fails on the first check) and 13 new checks in `frontend/verification/verify_comms_campaigns_browser.mjs` (every filter on the wire together, day grouping, CSV request and filename, empty state, drawer, 390px).

Two test notes: the heading text is CSS-uppercased so `innerText` is uppercase, and `en-AU` long weekday dates have no comma ("Thursday 10 December 2026").

Follow-up (same release): the two enrolment choices were renamed ("Any club which has ever met the criteria", "Only new clubs meeting the criteria") and the second made the pre-selected default. Browser control run with the default flipped back fails on exactly the new pre-selection check. Also fixed "The 1 clubs that qualify now".

## Activation defaults to only new clubs on the server too (v9.173.6.1)

`ActivateIn.include_existing` now defaults to false, matching the screen's pre-selected choice. Two checks added to `verify_comms_sequences.py` (the model default, and a default activation writing the baseline and emailing nobody today); the control run against the old default fails exactly those two.

## A running campaign can be edited (v9.173.7)

Asked for: "I want to be able to change any element of the Campaign setup at any time." Until now `PUT /{id}` refused an active campaign ("Pause it first") and the Setup tab read only, because enrolled clubs track their place as a step number and changing the steps under them could skip or resend an email.

What changed, and why each piece was needed:

- **Stable step ids.** No migration: `id` lives in the steps JSON. A campaign saved before this reads as `legacy-N`, so its first save keeps every club where it was (checked).
- **Remap on save.** `remap_next_step` moves each active club with its step. The rule set (follow the waiting step; a removed step hands over to the next surviving later step; never backwards; never a step already attempted) was tightened mid-build after finding that, from position alone, a reorder could put a step a club had already received ahead of it and resend it. The history-based `had` set closes that. The control run (clubs tracked by position) fails on the move, the report and the resend.
- **Locking.** `run_sequence` holds a row lock on the campaign for its planning transaction; a save takes the same lock. Test: a pass started while a save holds the row waits, then carries on.
- **No surprise sends.** A new entry segment or a return to rolling writes a baseline unless the person chooses to enrol the clubs that qualify; a schedule change on a recurring campaign marks the already-due cycle as run. Control run without the cycle guard emails both test clubs on the spot.
- **Reports.** The Steps and templates report groups by step id and keeps a removed step's results.
- **Screen.** Setup is editable while running or paused; Save changes opens a confirmation that lists what the save does; the existing "Pause" stays as its own action.

Proof: `backend/verification/verify_comms_live_edit.py` (25 checks, real Postgres, real engine passes; `VERIFY_CONTROL=by_position`), `verify_comms_sequences.py` (the old "an active campaign cannot be edited" check is now "can be edited and stays running"), and browser checks in `verify_comms_campaigns_browser.mjs` (confirm text, no request before confirming, ids on the wire, entry choice on the wire, paused still editable, 390px modal). Browser control: the old read-only gate fails the first new check.

Not changed: an ended campaign is still closed, and a completed club is not reopened when an email is added at the end. Those need a decision about whether finished clubs should get new emails.

## Unsubscribe the current contacts of a segment (v9.174.3)

Asked after "how do you exclude all of the contacts of one or more clubs from all future emails and campaigns": the current committee at a club asked never to be emailed by BetterCricket, and future committee members may feel differently. That ruled out a club-level block, so the answer is a one-time opt-out of the people there now.

- **What exists today, found before building.** Per-contact Subscribed switch; a segment can exclude another segment, but only the segments that carry the exclusion are protected, and a club already inside a running campaign keeps being emailed because campaign recipients pass the send gate (`sendable_where`), not the entry segment; the global suppression list is per address and platform-wide.
- **Built.** `comms_optout.preview` / `apply` over `comms_segments.resolve_contacts` (so it is exactly the people who can be emailed today and a second apply finds nobody), the route with preview/apply and a stale-count guard, `contact_optout_ddl` (two columns), the activity-log entry, the Directory mirror, and the button plus confirm modal.
- **Migration number.** Written as 420, then renumbered to 422 when `origin/main` turned out to have 420 and 421 (BetterAssociation). Check `origin/main` for the highest number at merge time, as CLAUDE.md says.
- **Proof.** `backend/verification/verify_comms_optout.py` (20 checks, real Postgres, real engine and route bodies; `VERIFY_CONTROL=noop` opts out nobody and fails 9, including "a campaign still emails the old contacts") and `frontend/verification/verify_segment_optout_browser.mjs` (15 checks: preview request, count and who, nothing applied before confirm, reason and count on the wire, stale 409, nothing-to-do, club screen has no button, 390px). The browser control is the missing button.
- **Not built.** A "live" club block that follows criteria. Say if it is wanted for clubs that must never be emailed regardless of who sits on the committee.

## A segment keeps listing contacts who have unsubscribed (v9.174.5)

Reported straight after v9.174.3 went out: a "Specific club" segment showed 1 club and 3 contacts, then 0 and 0 once "Unsubscribe these" had been confirmed, so the contacts could not be found again.

- **Cause.** Every segment query started from `sendable_where`, so an opted-out person stopped matching the segment at all. Right for sending, wrong for showing who is in it. The screen already had the Unsubscribed badge, the "reachable by email" figure and an `isSendable` mirror, so it was built for this; only the server withheld the people.
- **Fix.** A `sendable_only` switch (default True) on `build_query` / `resolve_contacts` / `count`, passed False by the three display endpoints only, plus the figures and screen changes in guide rule 58a. The CSV export deliberately stays sendable-only, because a file can leave the system and be mailed from elsewhere.
- **Older suites that encoded the old rule.** `verify_audience_clubs` asserts `clubs` means "where an email would land" and that the resolve route passes the FULL audience: kept, with a new `clubs_matching` beside it and the source-text guard updated to the new call. `verify_comms_segments_merge` asserted an unsubscribed contact is never counted "in"; its three counts moved by exactly one (the unsubscribed contact in its fixture) and now also assert `reachable`, which equals the old figure. `out_count` and the send-gate checks are unchanged.
- **Proof.** `backend/verification/verify_comms_segment_shows_optouts.py` (14 checks on the user's own scenario, a club rule, opt out, show again; `VERIFY_CONTROL=sendable_only` brings back the 0 and 0 and fails 6), the six older segment suites above, and 8 new browser checks in `verify_segment_optout_browser.mjs`.

## Duplicate a campaign (v9.174.8)

Asked for: "the ability to Duplicate an existing Campaign". Modelled on Duplicate for Segments (`duplicate_segment`), but a campaign has a past a segment does not, so the rule is in guide rule 59: copy the setup, never the history. The easy way to get this wrong is a copy that inherits the original's baseline of clubs left alone (the copy would silently never enrol them) or its enrolments; both are asserted absent.

- **Proof.** `backend/verification/verify_comms_duplicate.py` (14 checks on a running campaign with a baseline and send history: setup and steps equal bar ids, fresh step ids, no enrolments, events, baseline or run state, original untouched, "(copy 2)" and copy-of-a-copy names, an ended campaign can be copied, 404 on an unknown id, the copy previews, activates and enrols its own clubs while the original is unchanged; `VERIFY_CONTROL=no_duplicate` fails). Browser checks in `verify_comms_campaigns_browser.mjs` (one POST, opens the copy on Setup, toast, both in the list, ended campaigns too).

## Rename a campaign from its title (v9.174.8.1)

Reported straight after Duplicate shipped: the copy is called "Trial Nurturing (copy)" and the heading, the one thing people try to click, was read-only. The name box in Setup was editable but needs "Save draft" at the bottom, which is easy to miss. The heading is now editable in place and saves on Enter or on clicking away, for any status including ended.

- **Why a separate endpoint.** The full save validates the whole definition, and on a running campaign remaps clubs. Renaming a campaign whose setup is momentarily invalid, or an ended one, should still work, and should touch nothing else.
- **Proof.** 11 new checks in `backend/verification/verify_comms_duplicate.py` (draft, running, ended; trimmed; same name; 409, 422 twice, 404; `updated_at`, steps, status and enrolments unchanged; `VERIFY_CONTROL=no_rename` fails) and 13 in `verify_comms_campaigns_browser.mjs` (editable title in every state, one request with just the name, the Setup box follows, an unsaved note survives, empty name put back, taken name refused).

## The first email waits for the send time, and "only new" means new today (v9.174.11)

Asked for, after the Trial Nurturing campaign was started before its 17:30 send time and the club that qualified that day was not emailed: when a campaign starts running, check at once whether each club meets the entry criteria today; if the first email is "0 days after the club joins" and the send time is still ahead, send at the send time today, otherwise the next day.

Logic confirmed with the user before building. Their answers: "Only new clubs" must include clubs that started qualifying earlier today (it was leaving them out because its cut-off was the moment of activation); "Any club which has ever met the criteria" stays as it is, because it would email every club that ever qualified; "criteria" means the campaign's entry segment; the same rule applies to every club that newly qualifies later; a later step set to 0 days after the previous email stays immediate. Defaults taken for the rest: next calendar day with no weekend skipping, other steps and recurring campaigns unchanged, clubs already waiting get re-timed.

- **Before.** `compute_due` returned the enrolment instant for any 0-day step, so a first email went out at the next 10 minute pass regardless of the send time.
- **The hard part.** "Started qualifying today" cannot be read off a segment, which has no history. Options considered: a per-club "first qualified at" ledger (a campaign created today for a long-standing segment would treat every club as new today, a mass email), evaluating the segment as of midnight (only works for the trial-day fields), and a daily record of the segment at the start of the day. The record was chosen because every failure mode leaves clubs out, not in. See guide rule 60 for exactly when it is trusted.
- **Operational note.** The first record is taken at the next local midnight after deploy, so until then "only new" behaves as before (everyone qualifying now is left alone, and the Preview says so). A campaign has to exist as a draft at midnight to get a record for that day.
- **Proof.** `backend/verification/verify_comms_first_email_timing.py` (34 checks: the rule at 10:00, 00:00, 17:29:59, exactly 17:30, 17:45 and 23:59, a weekend, Adelaide, a daylight saving change, previous-step and multi-day steps unchanged; the real engine activated before and after the send time with nothing sent early and once on time; a club qualifying at 09:00; the snapshot with each fallback and the nightly job; `VERIFY_CONTROL=old_timing` fails 16 and `VERIFY_CONTROL=no_snapshot` fails 4). The seven older campaign suites keep the old immediate first email through `verification/_legacy_timing.py`. Browser: the Preview checks in `verify_comms_campaigns_browser.mjs` were rewritten around the server's two views (124 checks).

**Correction the same day.** The first cut of the rule sent the email at the NEXT day's send time when the send time had already passed (the user's first wording, and the default taken for the points they did not answer). The user corrected it: if the send time is earlier than the time the campaign launches, clubs that meet the criteria today must be emailed today, as soon as the data the email needs (for example the home page picture) is available, and not delayed until tomorrow. `compute_due` now returns the enrolment instant in that case, and the existing picture hold (`club_page_images.should_hold`, 24 hours from the due time) is what makes "as soon as the data is ready" true. `verify_comms_first_email_timing` grew to 37 checks, including a club held at 18:00 for a picture that is then drawn at 18:20 (sent that evening) and one whose picture never arrives (sent without it after the 24 hour limit); `VERIFY_CONTROL=next_day` (the first version of the rule) fails 9.

## A new send time was not reflected in the Overview (v9.174.11.2)

Reported: the send time of a running campaign was changed from 17:30 to 10:00 in Setup, and the Overview kept saying the next emails go out tomorrow at 17:30.

Two causes, both needed fixing. (1) The server: the Overview reads the stored `next_due_at` of each active enrolment, which only the background pass rewrites (every 10 minutes), and a live save cleared it only for clubs whose step had moved. Now `update_sequence` recomputes it for every active enrolment through `refresh_due_times`. (2) The screen: the campaign detail loaded the Overview once, so even correct data would not show until a refresh; it now reloads on opening the tab and after a Setup save.

Proof: `verify_comms_live_edit.py` (7 new checks: the Overview reports 10:00 at once after a send time change, every waiting club carries the new time, a time zone change and a step delay change move it at once, nothing is sent; `VERIFY_CONTROL=no_refresh` fails 4) and 3 browser checks (a Setup save reads the Overview again and shows the new time without a page refresh).


## v9.176.3: a club that registers again starts a rolling campaign afresh

A lapsed club registers onto its old row. A rolling campaign enrolled each club once (cycle `""`) and kept a "leave alone" baseline made at activation, which a club only leaves by stopping qualifying. For an entry segment that describes history (`trial_kind`), neither ever changes, so a returning club was never emailed again. `scan_rolling` now reads the newest completed `self_serve_idempotency_keys` row per club (`latest_registrations`). A registration newer than the baseline row takes the club off the baseline. A registration newer than its latest enrolment stops any active run (remaining steps cancelled) and enrols it with cycle `registered again YYYY-MM-DD` (Perth date). That cycle also keys its own `comms_campaigns` ledger row: `comms_recipients` is unique per (campaign, email), so a second welcome cannot share the first one's row (the suite hit this).

Melville Cricket Club, the report behind this, was not blocked by it in the end: it was enrolled and held waiting for its home page picture.

Proof: `backend/verification/verify_campaign_reregistration.py` 14 passed against real Postgres; `VERIFY_CONTROL=old` (engine blind to registrations) fails the 10 re-entry checks. `verify_comms_sequences.py` still 102 passed.

## v9.176.3.1: the home page picture job reads the latest registration

Melville Cricket Club's welcome sat "Held: waiting for the club's home page" because `club_page_images.candidates` only took clubs with `organisations.created_at` in the last `RECENT_DAYS` (60). A returning club keeps its first `created_at`, so its picture was never drawn and the step would only go out, without it, after `WAIT_HOURS`. The window now uses `GREATEST(created_at, newest completed self_serve_idempotency_keys row)`, and orders by the same. The existing schedule already retries: the picture tick runs just before each campaign pass and the pass re-checks the hold, so no separate retry or re-send is needed once the club is a candidate.

Proof: `backend/verification/verify_club_page_candidates.py` 0 failures against real Postgres; `VERIFY_CONTROL=old` (the previous SQL) fails the returning-club checks. `verify_club_page_images.py` 0 failures.

## v9.177.0: Marketing and Service campaigns, the unsubscribed-admin fallback, the registration choice

Asked: what happens to a Trial Nurturing email meant for the club admin when that admin had unsubscribed from internal email and later registers a trial with the same address. Before this: the Welcome step was logged `skipped | Unsubscribed.`, the club finished the sequence having received nothing, and a club whose contacts had all unsubscribed was never enrolled and nothing was logged. The same unsubscribe flag also meant "no marketing", which cannot be honoured for the emails a person needs to use an account they hold, and the trial nurturing sequence mixes support with marketing. There was no way to tell the two apart.

Built (all of it, as agreed):
- Campaign type, Marketing (default) or Service, with the Service gate (`service_where`) and a warning and audit entry when Service is chosen. The Log and CSV carry the type per email (stored in `criteria.campaign_type`, so a later change of type does not rewrite history).
- Marketing fallback to the club's other Club Admins, then its other contacts, with the reason on the email's Log row (rules 64 to 66 in the guide).
- The "cannot be emailed" report on Recipients and Overview.
- The /trial choice (rule 67), the `trial_service_only` tag, and the unsubscribe page and contact record wording. The page for BetterCricket emails says marketing stops and account and security emails continue.

Design decisions worth keeping: (1) the unsubscribed person is never emailed by a Marketing campaign, the fallback only widens WHO ELSE at the club gets it; (2) the club participates in both campaigns when it has a declined registrant plus subscribed colleagues: the Marketing campaign emails the colleagues, the Service Only campaign emails the tagged person alone (entry rule on the tag, recipients `segment_contacts`); (3) the opt-in line is on the terms step, after the code check, because the code step auto-advances after 700 ms and the line must not appear before the mailbox is proved; (4) "unticked" and "not asked" are different on the wire (`marketing_opt_in` false versus absent) but behave the same for an unsubscribed address.

Wording shown to the registrant (no dashes): line "Send me tips for getting the most from my trial, plus occasional BetterCricket news and offers. Unsubscribe any time. Account and security emails are always sent."; helper "You unsubscribed from BetterCricket marketing emails before. If you leave this unticked, you will not get marketing. You will still get account and security emails, such as sign-in codes and password resets, and emails that only help you set up and use your trial. Your trial works the same either way." The "emails that only help you set up" clause is only true while a live Service campaign exists.

Known limit: an entry snapshot (`comms_entry_snapshots`) is per segment and day, so a Marketing and a Service campaign that share one entry segment share its "already qualifying at the start of today" record.

Proof (real Postgres, each with a control run that fails): `verify_comms_service_campaigns.py` 46 passed, `VERIFY_CONTROL=no_service_gate` fails 3, `VERIFY_CONTROL=no_fallback` fails 7; `verify_trial_marketing_optin.py` 17 passed, `VERIFY_CONTROL=no_choice` fails 7; `verify_comms_sequences.py` expectations updated for the fallback (an unsubscribed admin's club now goes to its President). Browser: `verify_comms_service_browser.mjs` 24 passed, `verify_trial_marketing_optin_browser.mjs` 11 passed, 390px clean. `verify_admin_contact_list.py` has one failure that predates this change ("the trial countdown resolves too", fails identically on the previous commit).

## v9.177.5: an archived club kept getting Trial Nurturing

Reported 24 Dec 2026: AYC Harlequins Cricket Club asked to be taken off BetterCricket. The club was archived on All Clubs and its Club Admin account deleted, and the admin still received step 4 of Trial Nurturing. Asked: should the campaign or its segment keep checking that the trial is still running, that the club is not archived, and anything else that means the club is no longer active.

Cause: a club is tested against the entry segment once, when it is enrolled. After that `run_sequence` only re-checked the goal and each recipient's own flags (subscribed, bounced, complained, excluded, suppressed). Nothing read `organisations.archived_at`: not the engine, not `sendable_where`, not the segment resolver. Deleting the admin account stopped a `primary_admin` or `club_admins` step (they read live accounts) but not an `all_contacts`, `roles` or `segment_contacts` step, because the person's contact row in the BetterCricket list stays (rule 20: the admin list is upsert only).

Built:
- `comms_segments.archived_club_ids()` and `_club_not_archived()`, added to `sendable_where` and `service_where` and mirrored in `sendable_ids`. Same aliased sub-query shape as `_not_removed_person`.
- `comms_sequences.archived_units` and `_end_archived`, run for every active enrolment before the goal check. The run summary gains `archived`.
- Overview line under the tiles now reads "stopped: the campaign was ended, or the club was archived. Recipients shows which."

Decisions worth keeping:
1. Archive is the one signal used. It is the house rule for "stop treating this club as live" (rules 20 and 44) and it is a deliberate act by a person.
2. No continuous re-test of the entry segment. Trial Nurturing enters on "Days left equals 14", true on one Perth day, so every club would leave the next morning.
3. A finished trial does not end an enrolment. Trial-end steps already skip themselves when the trial ended before the send time, and `trial_end_after` steps are meant for clubs whose trial is over. A campaign that should stop at trial end can use a goal segment ("Trial status is not in trial").
4. `is_active` is left out of it. It is a separate switch from archiving (see the comment on `Organisation.archived_at`) and whether an inactive club should still be emailed was not asked or checked.
5. The stopped run is not reopened on restore. A club that registers again is un-archived by the registration and starts afresh through the existing re-registration cycle.

Not built: marking a contact when its Club Admin account is removed from a live club. That person is often also a committee contact from PlayHQ, so it needs a decision first.

Proof: `backend/verification/verify_comms_archived_club.py` 28 passed against real Postgres through the shipped engine, gate and Overview report. `VERIFY_CONTROL=no_archive_check` fails 20, and the same file run against the commit before the fix fails the same 20, including "NOTHING goes to anybody at the archived club" (both of the archived club's contacts were emailed). Still passing: `verify_comms_sequences.py` 102, `verify_comms_service_campaigns.py` 46, `verify_comms_recipients.py` 22, `verify_comms_step_recipients.py` 13, `verify_campaign_reregistration.py` 14, `verify_comms_segment_shows_optouts.py` 14, `verify_comms_optout.py` 20. The Overview wording change is one sentence and was not driven in a browser.

## v9.177.5.1: an archived club still showed a scheduled email

Reported the same day, after v9.177.5 was merged: AYC Harlequins, archived, still showed "Step 5 of 6" with a next email on 26 Dec on the campaign's Recipients tab.

Why: v9.177.5 only ended an archived club's run inside `run_sequence`, so the stored enrolment row (`status`, `next_due_at`) stayed as it was until a pass ran on code that has the check. The Recipients tab prints that stored row. Three ways it stays stale: the new code is merged but not deployed, the ten-minute tick has not come round yet, or the campaign is paused and has no pass at all. In none of them would the email have gone on deployed code, because the check runs before every send, but the screen said it would.

Built: `stop_archived_enrolments` (guide rule 69), called from the archive button and at the start of every tick, and the live read in `reports.recipients`.

Could not be checked from the sandbox: which of the three applied in production. The first thing to confirm there is that the backend container was rebuilt after the merge.

Proof: `verify_comms_archived_club.py` now 38 passed. Against v9.177.5 as merged, the 5 new checks fail (Recipients still shows "Step 2 of 2" with a date; the archive route leaves both runs active; the paused campaign keeps the club). Still passing: `verify_comms_sequences` 102, `verify_comms_service_campaigns` 46, `verify_comms_recipients` 22, `verify_comms_step_recipients` 13, `verify_campaign_reregistration` 14, `verify_comms_live_edit` 32, `verify_comms_campaign_log` 32.

## v9.178.0: the Leave when rule and removing one club

Asked, after the archived-club fix: rather than only a remove button, a campaign should be able to define criteria that are checked before every step email to decide whether the club and its contacts leave the campaign, for example "trial has expired". Optional per campaign. And a "remove club from campaign" button as well.

Built:
- `leave_segment_id` on the campaign (migration 431, additive, one shared DDL list, lifespan mirror, ORM column). Setup field "Leave when (optional)" with "No rule" as the empty choice.
- Engine: `leave_units`, `_end_left`, the entry exclusion in `_enrol`, the hold when the segment is gone, the activation check.
- Removal: `remove_enrolment` in the engine and the route, `removed_keys`, the drawer button with an inline question, `can_remove` and `removed` in the reports.

Decisions worth keeping:
1. A removal does not end the club's trial. "Stop these emails" and "end my trial" are different requests, and the club that prompted this had a trial that had already expired.
2. Goal beats leave when both are true in one pass: a club that bought is a win.
3. A deleted leave segment holds sends. Carrying on without the check could email a club the rule was there to take out. The run note says so and Setup can clear the rule.
4. The rule is read without the send gate. Under the gate a club whose only matching person had unsubscribed would never be seen to match.
5. A club that left under the rule stays out when it stops matching, like any other finished run. A club the rule kept OUT at entry is enrolled once it stops matching.
6. Removal is permanent for that campaign, including across a new registration. There is no "put back" control; if one is wanted it is a separate job.
7. The Remove button lives in the history drawer, not on the Recipients row, because the whole row is a click target that opens the drawer.

Test note: `verify_comms_archived_club.py` and the new suite step their clocks by two days. A one-day step only reached the next email when the suite happened to run late enough in the Perth day.

Proof, real Postgres through the shipped engine, routes and reports: `verify_comms_leave_rule.py` 39 passed; `VERIFY_CONTROL=no_leave` fails 22; the same file against the commit before the feature fails 31. Still passing: `verify_comms_archived_club` 38, `verify_comms_sequences` 102, `verify_comms_service_campaigns` 46, `verify_comms_recipients` 22, `verify_comms_step_recipients` 13, `verify_campaign_reregistration` 14, `verify_comms_live_edit` 32, `verify_comms_campaign_log` 32, `verify_comms_duplicate` 25, `verify_comms_first_email_timing` 37. `audit_route_access.py` passes with the new route. Browser, production build, API stubbed: `verify_comms_leave_and_remove_browser.mjs` 21 passed (exact bodies on the wire, the has-button and no-button pair, 390px); `verify_comms_campaigns_browser.mjs` 131 passed after its entry-segment selector was narrowed (the new select lists the same segments and comes first). The browser suite was not run against the previous commit because neither control exists there.

Not run: the alembic upgrade itself (the DDL statements were run twice through the suite's harness instead).

## v9.178.1: Module trial, and "is not" on segments

**Asked:** a segment condition for "the club started a trial on every module and only the BetterStats trial was ended", and why a condition could not be set to "is not".

**Why nothing could answer it.** `trial_status` ("Club trial") joins `club_trial_window.trial_window_subquery`, which takes `max(trial_ends_at)` over every trial row the club holds, so a club with BetterStats ended and the rest running reads `in_trial`. `is_trialing` ("Is trialing module") is per module but reads `marketing_clubs.trial_modules`, a list written by the directory and CRM screens that no trial expiry or removal updates. No pick-one field had a negative operator; only the multi-selects with `not_in` did.

**What was built.**
- `module_trial`: `comms_segments._module_trial_condition`. Value `"<billable module>:<in_trial|expired|none>"`. Correlated EXISTS on `org_module_subscriptions` for the club's organisation, status `trial`, the keys from `expand_billing_module`. Running is "end date not passed, or no end date", by `club_trial_window.days_left_sql`, the same reading `trial_status` uses. Expired is "a trial row exists and none is running". None is "no trial row".
- `neq`: `comms_segments._negate`, called once in `build_query` around `_directory_condition`, for `DIR_NEGATABLE_FIELDS` = `trial_status`, `module_trial`, `customer_status`, `directory_status`, `club_state`, `association`, `country`.
- Screen: `segmentFields.jsx` gets `IS_ISNT_OPS`, the `module_trial` field with a new `pair` input (`PairValue`, two selects stored as one string), and shorter `trial_status` labels ("running now", "expired") so they read after either operator. Stored values did not change.
- No migration. A saved segment is unchanged.

**Things worth knowing.**
- Removing a module deletes its row (`module_subscriptions.remove_module`), so "removed" is indistinguishable from "bought" and "never trialled" on this field: all three are `none`. "Ended early by moving the end date back" is `expired`. A segment for "trial ended early or removed" is `trial_status is in_trial` AND `module_trial <module> is not in_trial`, which also catches a club that bought the module; add a customer rule to drop those.
- "Started a trial" (`trial_kind`) reads `organisations.onboarding_method`, so it stays true after expiry and removal.
- A half-picked pair (`core:`) is no condition, like an unpicked select. Under AND that means the rule narrows to directory clubs and nothing more; it never becomes its opposite under "is not".

**Proof.**
- `backend/verification/verify_module_trial_and_is_not.py`: 27 passed on a real Postgres. With the previous `comms_segments.py` 23 fail and 4 pass.
- `frontend/verification/verify_module_trial_rule_browser.mjs`: 18 passed on the production build with the API stubbed (exact rules on the resolve wire, 390px, the club builder offers neither trial field).
- Still passing: `verify_primary_admin_segment` 109, `verify_comms_segments_merge` 97, `verify_admin_person_segments` 27, `verify_comms_segment_summary` 12, `verify_teaser_pictures_segment` 45, `verify_comms_segment_shows_optouts` 14, `verify_comms_leave_rule` 39, `verify_comms_sequences` 102, `verify_comms_recipients` 22, and `verify_segments_merge_browser.mjs` 53.
- `verify_club_trial_segments`: 72 passed, 1 failed ("the batched send and the one-at-a-time preview agree for every club"). The same check fails with this change stashed, so it predates it. Not investigated here.

## v9.178.2: the "ended early" trial state

**Asked:** with "Leave when: BetterStats trial expired", every club leaves the campaign the moment its trial ends, so a step timed for n days after the trial never sends. What is wanted is the club whose trial ended before its full period.

**Why it could not be read from what was stored.** Ending a trial early moves `trial_ends_at` back (`set_trial_end_billing`), which is the same row a natural expiry leaves. Comparing the length to the club's default trial days is wrong for an extended trial (`extend_trial_for_org` with `reset_start` gives a shorter fresh run) and impossible for a removed module (`remove_module` deletes the row).

**What was built.**
- Table `module_trial_early_ends` (organisation, module key, `ended_at`, `how`: `end_moved`, `removed`, `cancelled`). Migration 432, shared DDL list, lifespan mirror, ORM model (so the football database gets it from `create_all`).
- Writer `trial_early_end.note`, called from `set_trial_end_billing` (running trial, new end earlier than the old one; dated at the new end, or now if that is past), `remove_module` (running trial) and `set_status` (running trial set to cancelled). Added to the caller's session through `object_session(org)`, so it commits or rolls back with the change. It covers the Super Admin PATCH and DELETE on a club's module, the Core cascade, the overrides reconcile, the module action queue's cancel and the club's own cancel, because all of them go through those functions.
- Reader `trial_early_end.early_end_exists`: a record counts when its date has passed and no row for that module is paid, and no trial row for it ends after the record or is open ended. Extending, restarting, moving the end later or buying therefore clear it with no write.
- Segment states: `module_trial "<module>:ended_early"` (module not running now, and a counting record for its keys) and `trial_status "ended_early"` (no trial running at the club, and a counting record for any module). The screen lists "ended early" in `TRIAL_STATES`.

**Limits.**
- Nothing before this release is recorded. A trial ended earlier reads `expired` or `none` as before.
- A trial that is started with a short length on purpose, then runs out, is not "ended early": nobody moved its end.
- Pausing a trial is not recorded.

**Proof.**
- `backend/verification/verify_trial_ended_early.py`: 18 passed on a real Postgres, driving the shipped `module_subscriptions` functions. `VERIFY_CONTROL=no_record` (the writer switched off) fails 6. The DDL is run twice in the harness. The alembic upgrade itself was not run.
- `frontend/verification/verify_module_trial_rule_browser.mjs`: 20 passed on the production build.
- Still passing: `verify_module_trial_and_is_not` 27, `verify_comms_leave_rule` 39, `verify_primary_admin_segment` 109, `verify_comms_tier_follows_subscription` 48, `verify_invoice_billing` 103, `verify_lapsed_trial_is_new` 43, `verify_manual_core_checkout` 53, `verify_trial_extension_request` 37, `verify_trial_summary` 54, `verify_trial_days_calendar` 34, `verify_returning_admin_reregister` 27, `verify_segments_merge_browser.mjs` 53.
- Not run: five suites that need a separate `DATABASE_URL` harness (`verify_association_socials`, `verify_club_teaser_archived`, `verify_directory_note`, `verify_player_kit`, `verify_render_returning_only`).

## v9.178.2.1: "ended early" missed the club screen's own trial update

**Reported:** after deploying v9.178.2, shortening a trial on a club did not make "Module trial: BetterStats ended early" find it. The segment stayed at 0.

**Cause.** v9.178.2 hooked `set_trial_end_billing`, `remove_module` and `set_status`. The club screen (`SuperClubs.jsx`, `applyTrial`) edits trial dates by re-posting the whole trial to `POST /club-admin/super/clubs/{id}/modules/{key}/trial`, which is `start_trial_billing` then `upsert_subscription`. Nothing on that path wrote a record. The v9.178.2 verifier drove `set_trial_end_billing` only, so it passed while the screen's path was uncovered.

**Fix.** `module_subscriptions._note_cut_short`, called from `upsert_subscription` when the row already exists. It records `end_moved` when a running trial is replaced by a trial with the same start (not later than the stored one, with a minute's slack because the screen's date input drops the seconds) and an earlier end, and `cancelled` when a running trial is replaced by a cancelled row. A later start is a fresh trial and records nothing.

**Proof.** `verify_trial_ended_early` now drives the screen's path: 21 passed. With the v9.178.2 `module_subscriptions.py`, 2 fail ("the club screen's trial Update with an earlier end records it" and the segment membership check). Still passing: `verify_comms_tier_follows_subscription` 48, `verify_invoice_billing` 103, `verify_lapsed_trial_is_new` 43, `verify_manual_core_checkout` 53, `verify_trial_extension_request` 37, `verify_trial_summary` 54, `verify_returning_admin_reregister` 27, `verify_trial_days_calendar` 34, `verify_module_trial_and_is_not` 27.

**Not done.** The route was not called over HTTP and the screen was not driven in a browser against a real backend; the proof is the service function the route calls, with the dates shaped as the screen sends them. A trial shortened on v9.178.2 before this fix left no record: it has to be restarted and ended again to match.

