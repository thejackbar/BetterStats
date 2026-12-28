# Archive: betterselect-selection-and-nets

Verbatim history moved out of `CLAUDE.md` on 2026-09-30. NOT loaded into context automatically.
Scope: BetterSelect selection board, squads, availability, rules, nets sessions and check-in, player kit and date of birth.
Read the distilled rules first: `docs/dev-notes/guides/betterselect-selection-and-nets.md`. Open this file only when you need the full reasoning, measurements or history behind a rule, and search it (grep) rather than reading it whole.
Sections are in their original relative order. The `BEGIN`/`END` comments carry the line range in the untouched copy `CLAUDE.original-2026-09-30.md`.

<!-- BEGIN original CLAUDE.md L4592-4665 -->
## The Squads board's unassigned side is three pools (v9.46.0, Aug 2026)

Reported off BetterSelect → Squads: "the hidden people, people who have never
played are on the list… best to filter out inactive, so just active players who
haven't been assigned. Maybe another group with potential fill-ins, with the 1
and 3 year filter. Also maybe if they are made inactive that automatically get
taken out of any squad."

- **UNASSIGNED IS A WORKING LIST, NOT A REMAINDER, and that is the whole
  change.** It was every player with `squad_team_id IS NULL`, thinned by a
  client-side "played ≤ N years" dropdown — so a club's whole history sat in the
  column a selector actually reads. It is now active players who are still
  around and unsquadded; everyone else is FILED, not hidden: `Potential fill-ins`
  (played before, but not lately) and `Not yet played` (no appearance yet).
  Nothing is dropped and a card in any pool still drags into a squad, which is
  what makes filing defensible where hiding would not be.
- **The split runs on the club's own `dormancy_months`, read off the
  availability-matrix payload** — the same definition of "still around" the
  matrix and `selection_pool` already use. The board had invented its own
  3-year number, so it disagreed with every other BetterSelect screen about who
  had dropped off.
- **A never-played player gets their OWN pool rather than being hidden**, because
  `playedWithinYears` deliberately keeps them ("a new manual add") and both
  readings are right: a brand-new signing must be pickable, and a synced name
  who never turned out is noise in the main list. Two facts, two places.
- **The fill-in reach only offers windows WIDER than the dormancy boundary.**
  With a 24-month window, "≤ 1 yr" and "≤ 2 yrs" can only ever answer "nobody" —
  anyone inside the window is already in Unassigned. So the options are built
  from `dormancy_months` (24 → 3/5/10/any, 12 → 2/3/5/10/any) rather than being
  the fixed ladder. Same call `ageFilterOptions` makes: a control that can only
  answer "nobody" is worse than none.
- **INACTIVE IS OFF THE BOARD, AND MARKING SOMEONE INACTIVE NOW CLEARS THEIR
  SQUAD** in the same write (`routers/players.py::update_player_profile`, and
  the profile importer). Gated on the request actually SETTING the status, so
  editing an already-inactive player's phone number doesn't quietly move them.
  Reactivating deliberately does NOT re-file them — which squad they belong in
  now is the club's call. `auto_assign_suggest` skips them for the same reason:
  one half taking them out while the other puts them back is the two disagreeing.
- **The count of what's held back is shown, with a `Show inactive players`
  filter** — the board says "N inactive not shown" rather than a club wondering
  where somebody went. Bulk add never offers an inactive player at all, since
  the assign would only be undone.
- **Fixed while here: `services/directory.py::set_squad` was the one squad write
  that never mirrored into `team_members`**, so a squad set from the Clubhouse
  Directory left the "Squad" filter on Availability and Selection disagreeing
  with the board. Mirrored in raw SQL to keep that module's stated
  out-of-the-ORM-graph posture.
- **Also fixed: `SquadColumn` spread `onCardDragStart`/`onCardDragEnd` onto its
  column `<div>`**, so React warned about unknown DOM props on every render.
  Pre-existing; found because the browser suite asserts no page errors.
- **Verified against a real Postgres** (29 checks through the shipped route
  bodies: the squad and its `team_members` mirror both cleared, an unrelated
  edit to an already-inactive player leaving them alone, squad + inactive in one
  request leaving no stale mirror row either side, reactivation not re-filing,
  auto-assign skipping an inactive player, the Directory write mirroring on
  assign/reassign/unassign and staying idempotent) **with a control run**: with
  the fix stashed, 8 of them fail on exactly the reported behaviour. Driven in
  **Chromium** (33: the three pools and who lands in each, the two secondary
  ones opening collapsed, the reach control never offering a window inside the
  dormancy boundary, opening it to ≤ 5 yrs pulling a 4-year-dormant player in, a
  fill-in card dragging into a squad, the inactive hint and the Show-inactive
  escape hatch, the card badges, Bulk add, no page errors).
- **Noticed, NOT fixed**: the module header's action cluster (Auto-seed /
  Auto-assign / Fix order / Manage squads / New squad) measures 693px inside a
  `shrink-0` wrapper and pushes the page 319px sideways at 390px — the trap the
  Selection-header note below describes. Confirmed pre-existing by re-measuring
  with this change stashed (709px either way); the board's own columns don't
  overflow. It lives in the shared `ModuleLayout` header, so fixing it reaches
  every module surface.
- **Not built**: nothing changes what `GET /club-admin/players` returns — it is
  still the club's whole roster and the board does the filing. The AFL silo's
  own player-status write (`routers/afl/players_admin.py`) is untouched, since
  AFL has no BetterSelect squad board.

<!-- END original CLAUDE.md L4592-4665 -->
<!-- BEGIN original CLAUDE.md L4752-4881 -->
## The batting order is dragged, and two flags a coach sets during the night (migration 284, v9.63.0, Sep 2026)

Reported off a club's Thursday nets, run from an iPad: getting the right people
into the batting spots after finding them in the check-in list was slow; there
was no way to say who was padding up; and a captain on selection night or
somebody leaving at seven had to be walked up the queue by hand.

- **POINTER EVENTS, NEVER THE HTML5 DRAG API, and that is not a preference.**
  iOS Safari fires no `dragstart`, `dragover` or `drop` at all, so on the device
  this screen is actually run from a `draggable` attribute gives nothing and the
  list cannot be reordered. `dragOrder.js` is pointer-based, which covers a
  finger, an Apple Pencil and a mouse with one code path.
- **`touch-action: none` ON THE HANDLE IS WHAT MAKES A TOUCH DRAG START.**
  Without it the browser claims the gesture as a page scroll before the first
  `pointermove` ever arrives. It is on the GRIP rather than the row on purpose —
  the rest of the row keeps its ordinary scrolling, so a thumb can still flick
  past a twenty-name queue. Playwright cannot simulate that arbitration, so the
  suite MEASURES it off the computed style rather than inferring it from a mouse
  drag working.
- **THE THRESHOLDS ARE SNAPSHOTTED AT PICK-UP, IN PAGE COORDINATES.**
  Re-measuring after each swap moves the very threshold that caused it and the
  row oscillates between two slots; and a client-space snapshot shifts under the
  auto-scroll that a queue taller than an iPad needs, so the row stops advancing
  the moment the edge scroll takes over.
- **THE ROWS REORDER UNDER THE FINGER — there is no lifted ghost following it.**
  One thing moves instead of two, there is no copy to keep in step with a
  re-render, and the row that has just landed is the row under the finger.
- **A DRAG HOLDS THE POLL OFF, on the same in-flight counter a write uses.** A
  poll landing mid-drag adopts the server's older order and pulls the row out
  from under the finger. The preview is also held until the write comes back, or
  the row snaps to where it started and forward again a moment later, which
  reads as the drag having failed.
- **ONE LIST FROM THE NETS DOWN, which is what makes the drag worth having.**
  The separate "On now" card and "Up next" list are one "Batting order" now, the
  first `nets` rows tinted and badged `NET n` — so putting the right player in a
  batting spot is the same gesture as moving them up the queue, rather than a
  separate act on a separate card. Who is in, and who is padding up, moved up
  beside the clock where a player reads them from the nets.
- **THE ARROW KEYS MOVE A FOCUSED GRIP.** Dragging is a pointer gesture and a
  screen reader has no pointer; without this the order would be unreachable for
  anyone not using one. That is also what let the two chevron buttons go.
- **PADDING UP IS AN EXPLICIT FLAG, NOT THE NEXT N IN THE QUEUE.** The person who
  pads up is whoever the coach actually spoke to, which on a real night is
  routinely somebody further down the list. It is SPENT BY A ROTATION at both
  ends — the group coming out have batted, the group going in have walked to the
  nets — and cleared when somebody is marked batted or leaves the rotation.
  Without that it slowly becomes a list of everyone the coach has ever spoken
  to; somebody further down must keep theirs through the same rotation, or the
  flag could never be set ahead.
- **PRIORITY RECORDS A FACT AND MOVES NOBODY.** A tick that silently re-sorted
  would undo the order the coach had just dragged into place, and with three
  captains flagged on a selection night nobody could say who was really first.
  So ticking it ASKS — move them up now, or mark the row — every time. The
  reason goes into the existing `note`, the field that already holds what
  somebody said on the way in, pre-filled so a "bowling only" typed at check-in
  can't be written over. Unlike padding up it survives a turn and a spell out of
  the rotation, because "leaving at seven" is still true afterwards.
- **"BAT NEXT" IS THE FRONT OF THE LINE FOR THE NEXT TURN, NOT THE FRONT OF THE
  LIST.** While a turn is under way the top `nets` names are IN, and dropping
  somebody above them swaps out a batter mid-knock — worse, the next rotation
  marks the new arrival as having batted when they never went in. `netsBusy`
  covers the turn-over-but-not-yet-rotated state for the same reason. Dragging
  is exempt: that is the coach saying "swap them", explicitly.
- **THE PAD GLYPH IS A PAIR, AND THE PAIR IS THE WHOLE POINT.** A SINGLE pad at
  16px is a blob: rendered side by side at 16/22/40/72, every one — outlined or
  solid, straps inside or out — collapses into a pill, a pair of curly braces or
  a stack of blocks, and the strap tabs that make it a pad at 72px are the first
  thing to go. The first cut shipped as `{}` on the row, and a helmet drawn to
  replace it read as a mushroom; both were caught by screenshotting the real
  screen, not by reading the code. Two pads side by side is a silhouette
  nothing else in the set has — domed tops, a strap band, scalloped feet — and
  it survives all the way down. **Filled, with the strap cut as an EVEN-ODD
  hole**: a 1.8px outline at 16px leaves nothing inside it, and a notch drawn in
  the background colour is wrong on the light theme and wrong again over the
  tinted button, where a hole shows what is actually behind.
- **THE STRAP BAND IS WHAT STOPS IT READING AS PAUSE**, which is two rounded
  bars and sits on this very screen a few inches above. Without the band the two
  swap at 16px — measured by rendering them in the same sheet, which is the only
  way that kind of collision shows up.
- **EVERY STATE IS A WORD AS WELL AS A TINT** (`NET n` / `PADDING UP` /
  `PRIORITY`), the rule this file already records — the green and amber here
  separate by ΔE 7.2 under protanopia. A row can legitimately be two states at
  once, which no single colour can say, so the pills are always drawn and only
  the LEFT EDGE takes a precedence (in a net, then padding up, then priority).
- **The row action group WRAPS onto its own line** rather than squeezing the
  name: seven 34px targets plus a name do not fit on one 390px line, and this is
  run from a tablet in portrait as often as a laptop. Row numbers and the grip
  read at `--pb-dim`, never `--pb-faintest` (1.64:1).
- **Verified against a real Postgres** (`backend/verification/verify_net_batting_order.py`,
  46 checks through the shipped route bodies: migration 284 applied three times
  to a populated pre-284 table and the lifespan mirror landing on the same
  schema, both statements read out of the real sources rather than retyped,
  every pre-284 row reading false, the flag cleared by a batted mark and by
  leaving the rotation and not resurrected by either coming back, a rotation
  spending it at both ends while somebody further down keeps theirs, priority
  surviving both and moving nobody, an over-long reason capped, the drag's own
  write landing whole, a foreign id ignored without losing anybody, a name the
  sending device never knew about keeping its place, and every cross-club
  refusal) **with a control run**: 20 fail against the previous commit.
- **Driven in Chromium** (`frontend/verification/verify_net_batting_order_browser.mjs`,
  58: the drag with real mouse-generated pointer events AND with synthetic
  touch ones, `touch-action` measured off the computed style, the exact order on
  the wire, no poll running while the finger is down and the poll returning
  after, the arrow keys, the exact params for every flag, a person in a net not
  also reading as padding up, the dialog writing NOTHING until answered, a
  dismissal sending nothing, both bat-next rules, and no overflow at 390px)
  **with a control run**: it reports the six missing parts by name rather than
  dying on the first absent locator.
- **A CONTROL RUN THAT CRASHES IS NOT A CONTROL RUN.** Both suites read the new
  keys through `.get`/presence checks so an absent feature is REPORTED rather
  than raising on the first `KeyError` or missing locator — otherwise the other
  forty checks say nothing.
- **PLAYWRIGHT'S `**` GLOB DOES NOT CROSS A `?`.** A glob route for the live
  poll silently loses `…/live?since=3` to the catch-all, which hands the screen
  `{}` and takes it down — a page crash a long way from the route that caused
  it. The suite routes by REGEX throughout.
- **Three of the first cut's checks were measuring the harness rather than the
  code**: `NAMES.map(att)` passes `(value, index)` and the stub had them the
  other way round, so every name was a NUMBER and the screen died inside
  `Avatar`; an index hardcoded from the original order, after an earlier drag
  had already moved the list; and "the padding-up line does not name them"
  scoped to the whole hero, where the in-the-nets line right above legitimately
  does — that one passed with the bug and failed without it.
- **NOTICED, NOT FIXED**: `adopt` will take any payload, so a malformed one from
  a server mid-deploy takes the screen down rather than leaving the last good
  state on it. Pre-existing, and swallowing it could hide a real fault. The
  session-register CSV is also unchanged — neither flag is in it, since padding
  up is transient and the reason behind priority already rides in the note
  column the register carries.

<!-- END original CLAUDE.md L4752-4881 -->
<!-- BEGIN original CLAUDE.md L4882-4951 -->
## The nets check-in list was hiding players, and turning up isn't batting (migration 273, v9.42.2, Aug 2026)

Reported from a club's Thursday nets, alongside the QR check-in the note below
describes: "I can't add Amardeep Gill though he is on the active list", and
people being entered as guests because they weren't there to find.

- **The roster was `active_self_service_players`, which DROPS DORMANT PLAYERS**
  — anyone whose last appearance falls outside the club's dormancy window
  (default 24 months). Right for a self-service availability link, wrong for a
  door list: Admin → Players shows that player as active, so the two screens
  disagreed and nothing on either said why. `GET /nets/roster` now returns
  **every** `is_player` player the club holds, tagged `dormant` / `inactive`,
  and the screen groups rather than filters. **Nothing is excluded, and that is
  the point** — a player standing at the door with their kit on is there
  whatever the app thinks of their last game, and dormancy was only one of the
  ways a name could go missing.
- **`availability.dormant_player_ids` / `club_player_roster` were extracted so
  both readings share one definition.** `active_self_service_players` is now
  those two composed and is byte-for-byte what it was — asserted, because the
  public availability link and the phone-coverage denominator read it.
- **`net_attendance.bats` splits turning up from batting** (migration 273).
  Someone arriving with a sore shoulder, or to bowl, or to keep, is present and
  counts towards attendance; leaving them in the queue means a net stands empty
  when their name comes up. **`_waiting()` is the one definition of the batting
  queue** and `_rotate` reads it, so the screen and the rotation cannot
  disagree. Coming back in puts them at the BACK, same as returning from batted.
  `note` carries what they said on the way in.
- **`check_in_person` gained `bats` / `note` rather than growing a second
  writer.** A duplicate check-in stays a no-op, and it must NOT rewrite state:
  someone a coach marked as sitting out stays that way when their name is tapped
  again.
- **Up next holds only what is still to come.** Batted and Not batting are their
  own lists, which is what stops a 31-name queue reading as 31 still to bat.
- **The row icons are a cricket bat drawn as TWO DIAGONAL STROKES**, a thick
  round-capped blade and a thin handle, with the mark in the freed bottom-right
  corner (green arrow = bat next, accent tick = mark as batted, no-entry = not
  batting). Rendered side by side at 16/22/40/72px, every upright
  outlined-blade version reads as a BOTTLE; the diagonal and the weight
  difference between blade and handle are what make it a bat. Judged from a
  comparison sheet, not from the code. A key above the list names them, shown by
  default and hideable per person via `usePref` (a four-line twin of the
  Clubhouse kit's, deliberately not an import — that module is a different
  bundle and a remembered toggle shouldn't pull it into first paint).
- **Found while verifying: the shortcut button added to the session header
  pushed the page 44px sideways at 390px.** The cluster measured 418px and could
  not wrap; the outer `flex-wrap` cannot save a group that won't wrap itself.
  Confirmed NEW by re-measuring with the change stashed (baseline 390 = 390).
- **This landed ALONGSIDE the QR check-in below, which shipped from another
  branch the same day.** Both had built a per-club check-in link, both numbered
  their migration 272 and both wrote a `v9.42.0`. The QR version won on the
  overlap (its token, its `require_pin` default of true, its
  `allow_registration` and registration queue, its `/nets-checkin/{token}` path
  and `public_net_checkin.py`); this branch kept the roster fix, the batting
  split and the screen work, and moved to migration 273. **Two migrations with
  one revision id break Alembic outright**, so check `origin/main` before
  numbering one.
- **Verified against a real Postgres** (82 checks through the shipped route
  bodies: the migration applied three times to a populated table and the
  lifespan mirror matching it, the reported player reachable with a control
  asserting the old roster really did hide him, availability's own pool
  unchanged, rotation skipping a non-batter, a repeat check-in not dragging one
  back into the queue, and three genuinely parallel taps on one name landing
  once) and **driven in Chromium** (56: the three lists, all three bat icons and
  what they write, the key showing by default and its hidden state surviving a
  reload, the modal reaching a dormant player and the exact payload on the wire,
  no page errors, no overflow at 390px).
- **Not built here**: nothing writes fixture availability — "here, not batting"
  is about tonight only. Promoting a guest to a real player landed separately in
  v9.42.1 ("Not on the roster" on the Players screens).

<!-- END original CLAUDE.md L4882-4951 -->
<!-- BEGIN original CLAUDE.md L4952-5133 -->
## A player checks themselves in at the nets (migration 272, v9.42.0, Aug 2026)

Asked for as an NFC tag by the gate, then as a QR code alongside it. Checking
in was an admin action — a manager tapping each name on the iPad — and this is
the same check-in done by the player on their own phone on the way past.

- **The QR code and the NFC tag are ONE link, and that is not a shortcut.** A
  tag stores a URL and nothing else, so writing the page's address to a tag and
  printing it as a QR code are two ways of handing over one string. One token,
  one `organisations.net_checkin_token`, mirroring `availability_link_token`
  down to the partial unique index. Two tokens would be two things to keep
  alive and two to reprint on a rotate.
- **SCANNING JOINS EVERY LIVE SESSION, not one picked off a list.** Somebody
  walking into the nets does not know which of the club's two concurrent
  sessions the seniors' one is called, and asking them is a question the club
  can already answer. `net_manager.live_sessions` is active sessions dated
  within a day either side of today — the app holds no per-club timezone, so a
  club whose evening is the server's tomorrow would otherwise scan in to
  nothing. Narrow at BOTH ends deliberately: a session somebody forgot to mark
  done last week must not quietly collect tonight's arrivals.
- **A NEWCOMER IS CHECKED IN AS A GUEST, NEVER AS A PLAYER.** `net_attendance`
  has carried guest rows (`player_id` NULL + `guest_name`) since it was
  written, for exactly this person — the trialist not yet in the system — so
  the mechanism was already there and this uses it rather than inventing one.
  It is what stops a stranger who found the QR code writing an unvetted row
  into the club's player table. What they type lands in
  `net_checkin_registrations`, `status='pending'`, and approving it is the ONE
  place this ever creates a player.
- **Approving CONVERTS the guest row, it does not add a second one.** The row
  that already says they turned up has its `player_id` filled in and its
  `guest_name` cleared, so the night counts towards the new player's own tally
  instead of being logged twice. Where the club had also checked them in
  properly, the real row is kept and the guest row dropped — the unique index
  would refuse the pair, and two rows for one person is the wrong answer anyway.
- **Dismissing leaves the guest row alone.** They did turn up; the session's
  record of the night should say so. Dismissing is a decision about the roster,
  not a claim that the evening did not happen.
- **`previous_club` has no home on `players` and does not get one.** One line
  of free text somebody typed about themselves is not a reason for a column;
  it stays with the rest of what they typed.
- **The PIN cannot gate registration, and that is why there are two switches.**
  `net_checkin_require_pin` proves an existing player is themselves via
  last-4-of-phone. A club has no number on file for someone it has never met,
  so `net_checkin_allow_registration` is its own setting rather than something
  read off the PIN one.
- **`net_attendance.source` ('admin' | 'self') is what makes the alert
  possible.** A self check-in has no `recorded_by` to read, so nothing else
  separates a name the manager just tapped from one that scanned itself in.
  Mirrors `player_availability.source`. Rows written before 272 read 'admin',
  which is what they were.
- **`check_in_person` is the one place a check-in is written**, shared by the
  admin screen and the public page; `add_attendee` was refactored onto it.
  Two copies is how the two paths start disagreeing about what a check-in is.
  It returns None for "already in" — a no-op at two levels, app-level read and
  IntegrityError on the unique index — and **the caller must not touch a lazily
  -loaded attribute after that None**, since the rollback expires every loaded
  object (the MissingGreenlet trap this file already documents).
- **`touch_session` is `_touch` under an importable name.** A self check-in has
  to move `net_sessions.version` or the iPad's next poll is told nothing
  changed and the arrival never appears.
- **The live screen ANNOUNCES an arrival** — pop-up, chime (reusing the timer's
  existing `beep`/`unlockAudio`, not new machinery) and `navigator.vibrate`.
  Only `source === 'self'` fires it: a name the manager tapped on that very
  screen must not pop up at them. A screen opening mid-session seeds its seen
  set silently, or it would announce the twenty people already there.
  **iOS Safari ignores `navigator.vibrate` entirely**, so the pop-up and the
  chime carry the alert and the buzz is a bonus on Android. A browser plays no
  sound until the page has been touched, so an iPad propped on a fence gets a
  "tap once to turn on sound" prompt rather than being silently mute.
- **Deliberately NOT built: Web Push.** Real OS-level notifications need a
  service worker, VAPID keys, a subscriptions table and `pywebpush`, none of
  which exist here, and on iOS they only work once the site is installed to the
  Home Screen — a per-device setup step. The device this was asked for is
  already looking at the live screen, which is most of the reason push exists.
  A smartwatch has no direct path at all: a watch mirrors notifications from a
  paired phone, so it would ride on push rather than being targetable.
- **The landing payload never says who is already checked in.** This page is
  served to whoever holds the link.
- **Verified against a real Postgres** (103 checks through the shipped route
  bodies: the token resolving and every 404-not-403 refusal, the live-session
  window at both ends, the PIN gate incl. no-mobile as a 409 rather than a
  failure and a cross-club player reading as a wrong PIN, an availability
  cookie not replayable as a check-in one, a double tap adding nobody, one scan
  joining two sessions, a newcomer landing as a guest with the roster untouched,
  every registration guard, approval converting the guest row and refusing
  twice, matching onto an existing player minting nobody, dismissal leaving the
  attendance alone, cross-club rejection, migration 272 applied three times to a
  populated pre-272 table, and the partial index tolerating NULLs) and **driven
  in Chromium** (82: the exact params on the wire for verify/check-in/register,
  a wrong PIN checking nobody in, one-tap check-in with the PIN off, a returning
  player never re-verified, every registration field on the wire, the QR
  rendering and its download, the review queue's three decisions and the roster
  match, the live screen's pop-up firing for a self check-in and staying quiet
  for an admin one, no page errors, no overflow at 390px).

### Turning a nets guest into a player (v9.42.1)

Reported straight after the above: "how do we turn a guest into a player within
the Players section?" The answer was **you can't** — and it was a real dead end,
not a missing button.

- **A guest row is written two ways and only one of them had an exit.** Somebody
  who scans the QR code lands in the Check-in queue with the details they typed.
  A guest the manager TYPES on the live screen has no `net_checkin_registrations`
  row, so `approve_registration` — which reaches the attendance row only through
  `NetCheckInRegistration.attendance_id` — could never see them. They turned up
  week after week and could only become a player by an admin retyping them,
  which stranded every night they had already attended on rows nothing reads.
  **`AttendeePatch` accepts `batted` only**, so nothing else could attach a
  `player_id` either, and `claim-fill-in` hard-validates a UUID participant id
  so it cannot serve a guest who has none.
- **`GET /nets/guests` groups by NAME, not by row**, because the question is
  about a person: "this bloke has been to five sessions, should he be on the
  list". `_guest_key` folds case and surrounding space and **nothing else** —
  deliberately not fuzzy. Two people really can be typed in under one name, and
  quietly folding "J Smith" into "Jack Smith" would put one person's attendance
  on another. The most recent spelling is the one shown.
- **Anyone carrying a PENDING registration is left OUT and counted instead.**
  They already sit in Check-in *with* their mobile, email and date of birth, and
  one person offered on two screens with different information behind each is
  how the two start disagreeing about who they are. The panel links across.
  Settle their registration and they become an ordinary guest here again.
- **`POST /nets/guests/promote` moves their WHOLE history, not the window.**
  The 90 days is a filter for who is worth looking at; somebody joining the club
  should not leave half their nights behind. Where they are already checked in
  properly for a session the real row is kept and the guest row dropped — the
  unique index would refuse the pair — and two guest rows on one night collapse
  to one for the same reason.
- **It settles any registration pointing at those rows too**, or a person
  promoted from Players would sit in the Check-in queue forever.
- **The key is resolved server-side against the club's own rows**, never a raw
  name off a browser, so a key cannot reach another club's guests.
- **Gated on EITHER `MANAGE_SELECTIONS` or `MANAGE_PLAYERS`** (`require_any_cap`):
  a selections manager runs the nets and can already do this from Check-in, and
  a player manager owns the roster. That is also why the panel is on BOTH
  Players screens — an admin should not have to know which one owns it.
- **`UnrosteredGuests` renders NOTHING when there is nobody to sort out**, and
  never calls the endpoint for a club without BetterSelect (the router is behind
  `require_module("select")`, so it would 402). Same rule as `ageFilterOptions`:
  a control that can only ever answer "everyone is fine" is worse than none.
- **`AdminPlayers`' roster fetch was inline in an effect** and had to be
  extracted to `loadPlayers` so promoting can pull the list again — the person
  is a player now and the screen they were missing from should say so.
- **Verified**: the Postgres suite is 138 checks (the 103 above plus one person
  across three spellings, the window at both ends, another club's guest never
  listed, the pending exclusion both ways, all three nights moving, the clash
  and double-entry collapses, five refusals, and a promotion settling its
  registration) and the Chromium run is 108 across four suites, including the
  panel on both Players screens, the exact payload for create and match, a club
  without BetterSelect never calling the endpoint, and nothing drawn when
  everyone is on the list.


### Ending the night (v9.42.3)

Reported from a live session: nets were running and there was no way to say they
had finished.

- **Ending STOPS THE CLOCK in the same write**, server-side in `update_session`,
  not as a second call from the browser. A finished session otherwise sits there
  counting down on every device it is open on, and whichever one notices the
  deadline pass would rotate a group that has gone home.
- **Ending is what closes the QR code**, because `live_sessions` only ever
  returns active sessions. That is the real cost of the button and the confirm
  names it: a late arrival scans in to nothing rather than joining a session
  that is over. The confirm also counts who is still in the queue.
- **Nothing is destroyed.** Attendance stays, the per-session CSV still
  downloads, and Reopen sets it back to active — which is why ending is a plain
  confirm rather than a typed one.
- **`ended` is read off the server payload**, never a local flag, so a coach
  ending it on the phone by the nets has the laptop in the clubroom follow on
  its next poll. The timer controls, the check-in button and the check-in-screen
  shortcut are all withdrawn on an ended session; the shortcut would only land
  on "no nets on right now".
- **Verified**: 149 Postgres checks (the 138 above plus the clock stopping and
  the deadline clearing, the version moving, a scan no longer joining, the
  attendance untouched, and reopening restoring all three) and 134 in Chromium
  across five suites, including the confirm's wording, dismissing it changing
  nothing, and every control that should disappear.



<!-- END original CLAUDE.md L4952-5133 -->
<!-- BEGIN original CLAUDE.md L5961-6122 -->
## A club writes its association's rules down once (migration 271, v9.39.0, Aug 2026)

Asked for so a selector isn't holding the handbook in their head on a Friday
night: age limits per division, a cap on overseas players, the overs a young
quick may bowl, qualifying games for a final, plus fees and training. Built
from a WASTCA handbook but deliberately NOT as its rulebook.

- **`selection_rules` is one table with a `kind`, a `scope` and a `config`,
  and `services/selection_rules.py` is the only place either blob is read or
  written.** Ten kinds: `age`, `overseas`, `bowling_workload`,
  `finals_qualification`, `grade_cap`, `fees`, `training`, `registration`,
  `rest`, `custom`. A per-kind table would have been ten migrations and ten
  screens for what is one question — "does this player break something".
- **THE DATE AN AGE IS MEASURED ON IS A SETTING, and that is the whole reason
  this generalises.** One competition counts age as at 1 September of the year
  the season started, the next as at 1 January, a third on the day of the
  match. `age_basis` is a month, a day and which END of the season the year
  comes from, so all three fall out of one field. A cutoff resolves against
  the SEASON, not the calendar — 1 September 2025 for every match of a 2025/26
  season, February ones included — which is what makes a player the same age
  all season, the entire point of a cutoff. `season_start_month` (default 7)
  is the fallback for a fixture with no season to read, and is what lets a club
  playing an English April-to-September season land its ages in the right year.
- **A rule names its grades, never their ids.** Grades are per-season rows, so
  a rule keyed on ids silently stops applying the day the new season's grades
  are created — mid-rollover, with nothing to see. The same call `vote_medals`
  had to make. Names are matched sponsor-suffix-stripped and case-folded, so
  "A Grade (Gatorade)" and "A Grade" are one rule's worth. **An EMPTY scope
  means EVERY fixture**, which is what a club's first rule means before anyone
  has thought about divisions. A rule can be scoped by grade CATEGORY or
  FORMAT instead, so "every junior grade" is one rule rather than eleven.
- **Severity is the club's, not ours.** The same age limit is a hard bar at one
  association and a guideline at the next, so each rule carries `warn` (say so,
  ask before saving) or `block` (refuse the save). `bowling_workload` is the
  one kind forced to `info`: a fourteen year old is not ineligible, there is
  simply a limit on what may be asked of them once they are out there. Making
  it a breach would have been us inventing a rule nobody wrote.
- **`selection_rule_players` is the escape hatch, and it is per RULE.**
  Associations grant permits, and a system that can't express one gets switched
  off rather than corrected. A fourteen year old cleared for Division 1 is not
  thereby cleared of everything else, which is why this is not a flag on
  `players`. It doubles as the tick a free-text rule asks for.
- **SILENCE IS THE ANSWER WHENEVER THE CLUB'S DATA CAN'T ANSWER.** No date of
  birth, no fees module and no override, no registration row, no nets session
  in the window, no squad seniority — every one of those is "we cannot say",
  never a breach. A rule that flags the whole squad because nobody filled a
  field in gets turned off, and then it flags nothing at all. This is the same
  discipline the `is_financial` / `trained_recently` tri-states already keep.
- **The overseas cap is the ONE rule whose answer depends on who else is
  picked**, so it rides on the payload as a definition the browser counts live
  (a selector watches it fill up) and the SAVE re-counts for real. Every other
  rule is per-player and decided server-side. Never let the browser's count be
  the one that decides.
- **`selection_pool.assemble_selection` resolves fees and training FIRST and
  hands the two maps to the rules engine** (`_flag_maps`), rather than the
  engine asking again. A rule and the badge beside it disagreeing about the
  same player is exactly the bug this shape prevents. `rule_context` /
  `club_rule_context` are the same resolution for the save path and for the
  screens with no fixture, so there is one answer everywhere.
- **An age rule moves the age ON THE CARD to the date the competition counts
  it on** (`visible_age(dob, club, as_of=age_at)`), because that is the number
  a selector is checking against the handbook. The club's display gate still
  applies, server-side: a club that shows ages for under-16s only never sends
  an adult's age to a browser, rule or no rule.
- **A blocking rule takes the player out of AUTO-FILL** (`autofill_eligible`),
  since auto-fill must not build a side the save would then refuse. A warning
  is left alone — that is the club saying "tell me, don't decide for me".
- **Qualifying games count scorecards AND named XIs, deduped on the DATE.** A
  final is picked the week after the last round, before that round has synced;
  counting only what has synced would tell a club its own captain hasn't
  qualified. A synced game and the fixture it came from share their date, so
  a match counted from both sources counts once.
- **`_FIXTURE_ONLY_KINDS` is what keeps the roster honest.** The availability
  matrix and the Players roster have no fixture, so they answer only the rules
  that hold whatever the match — fees, registration, training, a club-wide age
  limit. "Has this player qualified for a final" has no answer until you say
  which final, so it isn't answered badly there.
- **Every screen asks the payload whether the club has any rules at all**
  (`flags.rules` / `rules.active`) and draws nothing when it doesn't — no
  badge, no filter, no compliance strip. Same call `ageFilterOptions` and the
  Fees/Training source notes already make: a control that can only ever answer
  "everyone is fine" is worse than no control.
- **The starter is the published CA Junior Cricket Policy bowling ladder and
  nothing else.** Every other kind needs the club's own numbers, and a number
  we invented would be quoted back at us. Skip-don't-replace, so pressing it
  twice can't overwrite a club's own workload rule.
- **The BetterSelect settings moved out of Club Settings** (age display,
  dormant-player window, default side size) onto this screen, which is gated on
  `MANAGE_SELECTIONS` rather than `MANAGE_SETTINGS` — a selector holds the
  handbook, and may not hold the club's colours. Club Settings links across.
- **Found while verifying: `shrink-0` on a rule's action cluster pushed the
  settings screen 79px sideways at 390px.** `flex-wrap` on the parent cannot
  save a child that has been told not to shrink — the same trap the Selection
  header note below describes. Measured, not eyeballed.
- **Verified against a real Postgres** (79 checks through the shipped route
  bodies and services: migration 271 applied three times, the two age bases
  disagreeing about the same player, a name-scoped rule still applying after
  the season rollover, category scoping, warn saving and block refusing, a
  permit clearing and a manual block flagging, the overseas cap both ways,
  the workload note firing for a junior quick and not a spinner the same age,
  qualifying games from both sources deduped on the date, the grade cap, all
  five module-derived rules incl. every "we can't tell" branch, five validation
  guards, cross-club rejection, the tri-state age-limit setting, a 29 February
  cutoff in a non-leap year, and BetterIQ reading the same verdict) and
  **driven in Chromium** (35: the exact params on the wire for the basis and a
  new rule, grades scoped by name, the badges and the workload note, the strip
  turning red as a barred player is picked, the overseas cap counted live, a
  refused save quoting the server's reason, the rules filter, the same badge on
  the availability matrix and the roster, a rules-free club seeing none of it,
  no page errors, no overflow at 390px).
- **Not built**: a bowling-overs COUNT against what a junior actually bowled —
  the app holds scorecards, so it could report a breach after the fact, but the
  rule is a limit on the day and the umpires enforce it. Nothing here writes to
  PlayHQ or claims an association has approved anything.

### What the first round of use changed (v9.41.2)

- **The rule scope picker reads Manage Grades, not `grades` directly.** The
  first cut listed every distinct grade name in the club, alphabetically — a
  decade of history in an order nobody chose, with merged grades listed twice.
  `selection_rules.club_grades` now mirrors that screen exactly: aliases folded
  onto the grade that was kept, the club's `display_order` first and unplaced
  grades after, and a `recent` flag for the two most recent seasons so the
  picker offers what the club RUNS and hides the rest behind a link. **A picker
  and the screen that owns the thing it is picking must agree**, or a selector
  is choosing from a list they don't recognise.
- **The fixture's grade is folded the same way before a rule is matched**
  (`grade_alias_map`), so a rule naming the kept grade covers a fixture
  arriving under a name merged into it. Scoping by name is only standing if
  both sides resolve names the same way.
- **A blocking rule now filters the pool for you.** The board opens on
  eligible-only when any rule in play can bar someone — once per fixture, as an
  ordinary filter pill, so clearing it sticks until you move to another
  fixture. WARNINGS are deliberately still shown: a warning is the selector's
  to weigh, and hiding those people would be deciding for them.
- **An age rule carries a comparison at each end** (`min_op` gte/gt, `max_op`
  lt/lte). "15 and over" is not "over 15" and "under 21" is not "21 or under",
  and an association writes them either way round. `_min_phrase` / `_max_phrase`
  are the one wording, shared by the summary, the breach text and the editor's
  live preview. A stored config with no operator reads as gte/lt, which is what
  every pre-existing rule meant.
- **`fixed_date` is a third age basis**: one calendar date, typed in, for a
  competition that publishes a date rather than a rule about the season. It
  deliberately does NOT move with the season — the screen says so, because
  somebody has to change it each year.
- **The age ladder runs to 23**, on the rule, the display setting and the pool
  filter. Colts and under-21 competitions are ordinary, and stopping at 19 made
  them unexpressible.
- **The fees and training notes can each be switched off**
  (`selection_rules_config.show_fees` / `show_training`) and the value is then
  WITHHELD rather than sent and hidden — the same call `visible_age` makes. The
  filter goes with it, since there is nothing left to filter on. A fees or
  training RULE still flags: that one the club asked for explicitly.
- **"Has a problem" reads as "Flagged".** A player a rule has something to say
  about is not a problem.
- **Verified**: the Postgres suite is 102 checks now (the 79 above plus the age
  comparisons both ways, an exactly-one-age rule, a fixed date not moving with
  the season, junk falling back to the default, the Manage Grades order with an
  unplaced and a merged grade, `recent` excluding a 2010 grade, a rule matching
  through a merge, and a switched-off note withheld while its rule still
  flags), and the Chromium run is 49.

<!-- END original CLAUDE.md L5961-6122 -->
<!-- BEGIN original CLAUDE.md L6191-6345 -->
## A player's date of birth, and who is told their age (migration 269, v9.37.0, Aug 2026)

Asked for so a selector can see a young quick's age while deciding bowling
workloads. `players.date_of_birth`, plus a club rule for whether BetterSelect
shows the age it works out to.

- **The AGE IS NEVER STORED.** `services/player_age.py` derives it on every
  read, because a stored age is wrong from the day after it is written and a
  volunteer who fills a birthday in once should not have to maintain it.
  `age_on` returns None for no date, a future date and anything past 120 years
  — all three mean "we cannot say", which a screen renders as nothing rather
  than as a number. The month/day tuple comparison is what makes 29 February
  turn a year older on 1 March in a non-leap year.
- **Nothing syncs a birthday.** CA's feeds carry none and PlayHQ redacts its
  juniors' names rather than dating them, so this is the club writing down
  what its own registration form already holds. Entered on the profile only.
- **The club's rule is applied SERVER-SIDE, in one place**
  (`player_age.visible_age`). `organisations.select_show_age` is off by
  default, and `select_show_age_under` is NULL for every player or an age to
  show it only BELOW. A club restricted to under-16s never sends an adult's
  age to a browser at all — the alternative, sending every age and telling the
  browser not to draw some, is a leak dressed as a setting. Two copies of "can
  this screen show an age" is how one screen ends up disagreeing with another.
- **The profile is the exception, deliberately.** It returns the date of birth
  itself and an ungated `age`: the club rule governs the SELECTION screens, not
  the record a `MANAGE_PLAYERS` admin is editing. It also returns
  `age_visible`, the gated answer, so a screen that has just saved a birthday
  corrects its own roster row to what everyone else sees rather than to the
  number the editor is looking at.
- **`select_show_age_under` is a genuine tri-state on the wire**, so
  `patch_settings` reads `model_fields_set`, not `is not None` — otherwise
  "every player" (a null) would be unsettable the moment a club picked an age.
  `clean_age_limit` turns 0, junk or an out-of-range number into that same
  every-player null, so the setting can never mean "show nobody" while reading
  as switched on.
- **Never public.** No `public_show_age` was added and none should be without
  asking: a date of birth is the personal data a junior's family is most
  likely to object to, and the ask was about selection. `clone_demo_club` does
  not copy it, alongside the contact details it already drops.
- **A native date input clips its own year the moment anything shares its
  row.** The first cut put the age beside the input in a half-width field and
  it measured 82px at 1400 and 22px at 1024. The age sits on the CAPTION line
  now and the field is full width: 274 / 129 / 316px at 1400 / 1024 / 390,
  comfortably wider than the neighbouring fields everywhere.
- **Verified against a real Postgres** (37 checks through the shipped route
  bodies: migration 269 applied three times to a populated pre-269 table, an
  existing club defaulting to off, both refusal guards leaving the stored date
  intact, a null clearing the birthday and a null clearing the age limit
  without switching ages off, an out-of-range limit storing as every-player,
  and the roster and selection payloads withholding an adult's age under an
  under-16 rule while carrying the junior's) plus 20 on the age maths itself
  (the leap-day birthday both sides of 1 March, and "exactly 16 is not under
  16"), and **driven in Chromium** (21: the picker hidden until ages are on,
  the exact params on the wire including the explicit null, the roster row,
  the profile field and its live age, the selection board's tag, no page
  errors, no overflow at 390px).
- **The Age filter offers only what the club's own rule can answer.**
  `ageFilterOptions` (selectionMeta.js) reads the `flags.age` echo the
  selection payload carries: no rule, no group at all — a dead control is
  worse than none, the same call the Fees and Training source notes make. A
  club limited to under-16s is offered thresholds up to 16 and NOT "18 and
  over" (no adult carries an age, so it would always be empty) and NOT "no
  date of birth" (under a limit a null means "an adult, OR nobody recorded
  one", which is two questions wearing one label). A fixed ladder rather than
  one option per age present, so "Under 16" is where a coach expects it week
  to week.
- **Not built**: any bowling-workload limit encoded in the app. What counts
  as too many overs for a fourteen year old is a policy call the club's own
  association makes, and a number we invented would be quoted back at us.

### The profile importer only knew the fields it was born with (v9.37.1)

Reported: Import player details was missing the date of birth. It was missing
eight fields — every profile column added after it was built. A field added to
`players` and to the profile editor does NOT reach this importer on its own,
and nothing failed to tell anyone.

- **`profile_import.VALUE_FIELDS` is the list, and `PLAYER_FIELDS` is what
  gets written.** Adding a profile column means adding to both, plus a
  `FIELD_LABELS` entry, a `SYNONYMS` block for auto-mapping, a branch in
  `row_profile`, a line in the router's `_current_profile` (or a sheet
  re-stating a value a player already has reads as a change), the two
  templates and the wizard's own `FIELDS`/`SIMPLE` maps. The suite asserts
  it structurally now: every field on `PlayerProfileUpdate` is either
  importable or on a short named list of ones deliberately left out
  (display name, PlayHQ id, skill positions, the non-player flag).
- **A date of birth is read four ways** — ISO, `4 Mar 2012`, `04/03/2012`, and
  an Excel serial — because `import_ingest` stringifies every cell, so an
  Excel date cell arrives as `"2012-03-04 00:00:00"` and a date column nobody
  formatted arrives as `"40972"`. **A slashed date is DAY FIRST**: this app
  serves Australian and British clubs, the parser has to pick one, and the
  column hint and template say which. The serial floor is deliberately above
  any 4-digit year, so a bare `1998` typed into a date column reads as
  unreadable rather than as 20 May 1905.
- **It refuses what the profile editor refuses**, through the same
  `player_age.dob_error` — a future date or one past 120 years is reported
  and the player left alone, so a bulk upload can't write a birthday the
  single-player form would reject.
- **A country on its own marks a player overseas**, since that is the only
  reading under which naming one means anything, but an explicit "No" in the
  overseas column still wins.
- **The two BetterSelect overrides can be SET from a sheet, never cleared.**
  A blank cell already means "leave this player alone" everywhere in this
  importer and it cannot also mean "back to automatic"; clearing stays a
  profile-screen action, and the field hint says so.
- **`FIELDS` had carried a hint per field since it was written and the wizard
  never drew it** — `FIELDS.map(([f, label, required]) => …)` dropped the
  fourth element. Harmless while the hints were "Male / Female", and not
  harmless at all for a date whose day/month order has to be stated.
- **The AFL silo's importer is a different, deliberately simpler one**
  (`routers/afl/player_import.py` — name, email, phone, gender, no squads,
  nothing auto-created) and is untouched.
- **Verified against a real Postgres** (69 checks through the shipped
  preview → resolve → commit bodies with a real uploaded sheet: every new
  field auto-mapped from a club's own header wording, both date shapes
  stored, an all-unreadable row changing nothing and reporting three notes,
  a re-upload of the same sheet proposing no further changes, and both
  templates round-tripping back through the importer's own parser) plus 24
  on the date and boolean normalisers, and **driven in Chromium** (24: every
  new field on the mapping screen with its hint, the before/after rows, the
  age beside the date, no page errors, no overflow at 390px).

### A `min-w-0` flex group whose children can't shrink OVERLAPS its siblings

Reported off the same screen: the Selection board's Dual rail / Team sheet
toggle was being painted over by the module pills and the Share button. Not a
z-index problem and nothing to do with the age work — the header's first group
carried `min-w-0`, so flex shrank the BOX below its content while the title
and the toggle inside it could not shrink. The overflow slid under the later
siblings, which paint on top. Measured, not eyeballed: the toggle's right edge
sat at 591px while its own group ended at 315px, and from 1100px down an
`elementFromPoint` at the centre of the last tab returned a module icon.

- **`min-w-0` belongs on the ELEMENT that may shrink, not the group.** The
  `<h1>` carries `truncate min-w-0` and the toggle carries `shrink-0`, so the
  group's automatic minimum is now "hamburger + toggle" and flex will not
  squeeze it past that. Putting `min-w-0` on the group instead is what removed
  that floor.
- **Shrinking alone was not enough and the fix is not one line.** With nowrap
  the overlap went away and the page started overflowing horizontally at
  ≤900px instead, and the module switcher was crushed to a 21px stub at 1024.
  `flex-wrap xl:flex-nowrap` is the answer: one row at ≥1280 (byte-identical
  to what it was, 65px), and below that the bar wraps rather than overlapping.
  The signed-in user's name + Logout moved from `sm` to `xl` for the same
  reason — ~110px of the least useful thing in the bar at exactly the widths
  where the bar has too much in it.
- **Every other BetterSelect screen is untouched** (53px, one row, no
  overflow at 1440/1024/390): only Selection passes `headerLeft`, so only
  Selection had the extra 214px to fit.
- **Verified by measuring at eight widths with the change stashed and again
  with it applied** — the baseline overlaps from 1100px down and never
  overflows the page; the fix overlaps nowhere and overflows nowhere. When a
  header looks crowded, measure `elementFromPoint` over the thing that is
  meant to be clickable rather than judging it from a screenshot.

<!-- END original CLAUDE.md L6191-6345 -->
<!-- BEGIN original CLAUDE.md L6346-6449 -->
## A net session is run from several devices at once (migration 268, v9.36.0, Aug 2026)

Reported: the same admin account open on a phone by the nets and a laptop in the
clubroom showed two different sessions. Plus: download who attended, put the
tally on the player's profile, and open it into the dates.

### The live session moved onto the server, and that is the whole change

- **It was a client-side state machine that pushed a debounced full-replace
  snapshot** (`PUT /nets/sessions/{id}/attendance`, the whole attendance list,
  700ms after the last tap). So the second device's check-in survived exactly
  until the first device's next write, which silently replaced the list with the
  one IT was holding. **Never reintroduce a full-replace attendance write** —
  replacing the list IS the bug.
- **Every change is a small, discrete write now** (check in, remove, mark
  batted, re-order, rotate, drive the clock), each bumping
  `net_sessions.version`, and every open screen polls `GET /sessions/{id}/live?since=`.
  Matching versions come back as `{version, server_time, unchanged: true}`, so a
  phone left open on the boundary costs one tiny query every 2.5s.
- **The version is bumped as `version = version + 1` IN SQL** (`_touch` assigns
  the SQLAlchemy expression, never `s.version + 1` read in Python). Two coaches
  tapping at the same moment would otherwise compute the same next value, and
  one device's change would land with the version unmoved — invisible to
  everyone else's poll. Verified by racing two real database sessions.
- **The clock is an absolute deadline (`live_state.ends_at`), not a local
  stopwatch.** Each device works out its own countdown from it against
  `server_time`, which rides on every poll — a phone an hour fast still stops
  the batter's turn at the same second as the laptop. A passed deadline READS as
  stopped for everyone before anyone writes it down (`_timer_payload` resolves
  `remaining_seconds` at read time), so the devices can't disagree while the
  write is in flight.
- **Rotating is the one action that must not repeat**, because doing it twice
  skips a whole group of batters. `RotateBody.turn_seq` is what the sending
  device was looking at; a request carrying a turn that has already moved on is
  ignored. Tapping "Next group" deliberately twice still works — the first
  response hands back the new turn number.
- **Auto-roll happens on the SERVER, inside the `expire` action**, not on
  whichever device noticed the clock run out. Every open screen notices within a
  second of each other, so a device-side rotation would race. `expire` is
  idempotent and refuses a deadline that hasn't actually passed, so a fast clock
  can't end a turn early.
- **A duplicate check-in is a no-op, not an error**, at two levels: an
  app-level existence check for the ordinary case, and `IntegrityError` on the
  partial unique for the genuinely simultaneous one. **The rollback path caught a
  MissingGreenlet**: `club.id` read after `db.rollback()` is a lazy load in the
  wrong place, so `club_id` is captured before the flush. Found by racing three
  simultaneous check-ins of one player, not by reading the code.
- **A stale re-order can't drop anyone.** `reorder_queue` takes the ids the
  sending device knew about and appends anyone it didn't — a player checked in
  from another phone a second earlier keeps their place at the back rather than
  vanishing.
- **`position` is re-laid as 0..n-1 after every mutation** (`_renumber`), over
  the canonical order (still waiting first, then those who have batted). Sending
  someone back to the queue puts them at the END, which is what "they need
  another go" means.

### The lists a club can take away

- **`GET /nets/sessions/{id}/attendance.csv`** is the register for the night and
  **includes guests** — a trialist who came along is part of who turned up.
  Offered on the live screen and on every past session row.
- **`GET /nets/reports/attendance.csv`** is the per-player report and
  **excludes guests**, because it is keyed on real players and links to their
  profiles. Same split the on-screen report already made.
- **`days=0` means all time** (the range param went `ge=1` → `ge=0`), which is
  what "how many has he been to" actually asks. The `since` filter is a
  `CAST(:since AS date) IS NULL OR ...` — the asyncpg bare-`:param IS NULL` trap
  the vote-medals note describes.
- **Downloads are plain `<a href>`**, so the session cookie rides along and
  there is no blob to build and hold. `Btn` gained `href`, since a link inside a
  button is markup no browser agrees on — which is also why the session ROW
  became a div with `role="button"`.

### The tally opens into the dates

- **`GET /nets/players/{id}/attendance` returns every session** (capped at 500),
  not the eight it used to. `attended` is now the length of that list rather
  than a separate COUNT, so the number and the dates behind it cannot disagree.
- Clicking the tally expands it in place on the player profile
  (`NetAttendanceStat`, shared by BetterSelect Players and Admin → Players) and
  opens a modal from the Nets report. The modal deliberately reads the player's
  WHOLE history, not the window the report is showing — a coach clicking a
  number is asking about the person, not about the last 90 days.

### Verification

**67 checks against a real Postgres** through the shipped route bodies
(migration 268 applied three times to a populated pre-268 table and matching the
lifespan mirror, which is read out of `main.py` rather than retyped; the poll's
cheap answer; the duplicate check-in; the stale re-order; the rotate turn guard;
the early-expire refusal; server-side auto-roll and the second device's expiry
rotating nobody; a mid-turn duration change not jumping the batter's clock; the
guest split between the two CSVs; cross-club rejection on every read and write),
**including 5 that race two genuine parallel database sessions** — twelve
check-ins interleaved with none lost and the version landing on exactly 12.

**31 checks driven in Chromium** against the real router and a real Postgres,
with TWO browser contexts on one session: check-ins crossing between them
untouched, both clocks agreeing within two seconds, pause on one stopping the
other, a rotation moving the batters on both, a screen woken from a pocket
catching up at once, both downloads' contents and filenames, the report's
columns and All time, and the tally opening on the profile. No page errors, no
overflow at 390px on any of the three screens.

<!-- END original CLAUDE.md L6346-6449 -->
<!-- BEGIN original CLAUDE.md L12119-12320 -->
## Three kit fields that do not live in one place (migration 289, v9.69.1, Sep 2026)

Asked for as "store player shirt number, shirt size and pants size in the
BetterAdmin Directory", with the question of whether to reserve the lot for
BetterAdmin as an upsell. **The three are not the same kind of fact and the
split is the answer**, per direct instruction after the options were put:

- **`players.shirt_number` is a PLAYING attribute and is CORE.** A team sheet, a
  lineup post and a scorecard all want it, and a club running nothing but
  BetterStats has every one of those surfaces — so gating it would leave a Core
  club unable to put a number on its own team sheet.
- **`fee_members.shirt_size` / `.pants_size` are KIT MANAGEMENT and are
  BetterAdmin's.** They sit on the person spine because **a coach, a scorer and a
  canteen volunteer all get a club polo and `players` has nowhere to put their
  size** — which is also why they could never have gone on the player record.

- **NUMBERED 289, AFTER TWO COLLISIONS.** `origin/main` reached 287
  (CricketStatz as the record for a season) and then 288 (configurable
  notifications) while this was in flight, and two migrations sharing a
  revision id break Alembic outright. **Re-check `origin/main` at the moment
  you merge, not only when you first number one** — this file has recorded that
  trap three times and it still cost two renumbers in one session.
- **`admin` IS NOT AN ENTITLEMENT KEY, and the first cut of the gate was wrong
  for every club on the platform.** It is the BILLABLE umbrella;
  `MODULE_GROUPS[MODULE_ADMIN]` grants `fees`/`comms`/`merch`/`crm`, and
  `ALL_MODULES` — which `org_entitled_modules` filters `module_overrides`
  through — does not contain it. So `org_has_module(club, "admin")` is **False
  for every club there has ever been**, and the gate would have withheld kit
  sizes from the clubs that had paid for them. The Clubhouse nav has always
  gated on the child keys for this reason. **Caught by the verification, not by
  reading the code.** `ADMIN_MODULE_KEYS` is the frontend's copy of the same
  four, since `hasModule('admin')` is false there too.
- **A SIZE IS WITHHELD FROM A CLUB WITHOUT THE MODULE, never sent and hidden**
  — the `visible_age` rule. `kit_sizes` on the payload says which, and a write
  naming one is refused with the ordinary 402 upsell shape. The NUMBER rides on
  that same payload either way, which is the whole point of the split.
- **THE 402's MODULE NAME COMES FROM `BILLABLE_MODULE_NAMES`, NOT
  `MODULE_META`.** The umbrella has no `MODULE_META` entry at all, so reading it
  there names the module "admin" to a club. **Noticed, not fixed**:
  `require_module("admin")`'s own message has exactly that gap, and the backend
  name ("BetterClubhouse") disagrees with the frontend's ("BetterAdmin") — a
  rename that only went half way, and its own change.
- **NOTHING NORMALISES A SIZE TO A VOCABULARY.** A club buys from whichever
  supplier it buys from, and "Youth 12", "2XL" and "34" are all answers somebody
  has to be able to type; a controlled list leaves a club sizing in centimetres
  with nowhere to put the truth. `services/player_kit.py` is the one rule for all
  three writers (the profile, the Directory, the bulk importer) — trim, collapse
  inner whitespace, cap the length.
- **A NUMBER IS TEXT**, the call `afl_player_game_lines.jumper_number` already
  makes: a club that issues "07" or "00" means it, and an integer column quietly
  makes them 7 and 0.
- **The Directory writes the number through the PLAYER route**, not a second
  copy of the column — so the number on the Directory and the number on the
  player's own profile are one field. Present-and-blank clears, ABSENT leaves
  alone, on all three, which is what lets one panel save without touching
  another.
- **The bulk importer takes it**, because a club assigning numbers does it in a
  spreadsheet and the note this file already carries says a profile field left
  out of that list goes missing with nothing to say so. Something too long to be
  a shirt number is **REPORTED, not clipped** — a silently clipped value reads on
  the team sheet as a number the club chose.
- **Verified against a real Postgres**
  (`backend/verification/verify_player_kit.py`, 43 checks through the shipped
  route bodies: migration 289 applied three times to a populated pre-289 schema
  and the lifespan mirror landing on the same columns, "07" and "00" surviving,
  a non-player holding a size, a Stats-only club still numbering its players and
  never receiving a size, the 402 and its shape, a size minting the person row
  for a read-through player, cross-club, and the importer's three cases) **with
  a control run**: 30 of the 43 fail against the previous commit.
- **A CHECK THAT PASSES ON A COLUMN THAT NEVER HELD ANYTHING IS NOT A CHECK.**
  Four did on the first cut — "a present blank clears it" is trivially true of a
  build with no column, and "the Stats-only payload lacks the size keys" of a
  build that never emits them. Each is paired now: the set AND the clear, the
  entitled club's payload AND the other one's.
- **A HARNESS THAT TAKES A LIFESPAN TABLE'S `CREATE` ALONE LEAVES A TABLE THAT
  MERELY LOOKS RIGHT.** Every column added since one of those tables was written
  lives in its own ALTER further down the lifespan, so the harness has to pull
  those too — the suites share one database and none of them drops the schema.
  `verify_cricketstatz_import.py` met exactly that: it creates
  `player_achievements` IF NOT EXISTS, found the one this harness had left
  behind, and died on a missing `season_end` that had nothing to do with the
  code it was checking. **The ALTER is matched to its CLOSING DOUBLE QUOTE, not
  to the first quote of any kind**: a default value is single-quoted inside the
  Python string (`"... DEFAULT 'volunteer'"`), and stopping there truncates the
  statement to a syntax error.
- **A CONTROL RUN THAT CRASHES IS NOT A CONTROL RUN.** Every read of a new key
  goes through `.get`, every import of the shipped code through `load()`, and
  every new module attribute through `getattr` — and the suite BAILS after the
  migration section when anything is missing, reporting it, rather than reaching
  the first `None.something`. Found by running the control: it died on
  `players_router.update_player_profile` and said nothing about the other forty
  checks.
- **Verified with the importer** (the suite is 68 checks now) **with a control
  run**: with the number resolution and the two size writes neutered, 7 fail —
  including the second record a sheet of kit sizes would mint.
- **THE MEMBER CSV IMPORT TAKES ALL THREE (v9.69.1)**, asked for straight
  after. `name | email | mobile | category | roles | shirt size | pants size |
  shirt number`, through the ONE shared importer both the Directory and
  BetterFees Members already call.
- **THE THREE COLUMNS DO NOT WRITE TO THE SAME TABLE, so a number has to find a
  player before it means anything.** The sizes land on `fee_members`; the number
  lands on `players.shirt_number` or nowhere. Resolution is the matched member's
  own link, else an exact name match against the club's players — and **a name
  held by two players resolves to NEITHER**, the refuse-to-guess rule, because a
  number written onto the wrong Jack Smith is worse than a number not written.
  Every skip is reported in the preview, with the reason, BEFORE the club
  commits.
- **A NEW PERSON ROW IS LINKED TO THE PLAYER OF THAT NAME, and without it the
  feature is broken for the case it exists for.** A club uploading kit sizes for
  its players would otherwise mint a second, unlinked record for every one of
  them and the Directory would show the whole club twice. Only on an
  unambiguous match to a player with no person row yet — the same row
  `ensure_for_player` would have made. An EXISTING member row is never
  re-pointed at a player, which is the direction that could steal a record.
- **THE GATE IS ON THE SHEET'S OWN COLUMNS, not on what a row happens to carry**,
  so a club without BetterAdmin is refused at the PREVIEW rather than after some
  rows have quietly lost a value. `columns_used` is what the router reads;
  `routers/fees.py` calls the same guard, where it can never fire (that router is
  behind the fees module and holding any of the four IS holding the bundle) —
  two callers of one importer must not disagree about what a sheet may carry.
- **A BARE `shirt` COLUMN IS CLAIMED BY NEITHER.** It is as likely to be a size
  as a number, and guessing wrong puts a size in a number field.
- **A SHEET THAT SAYS NOTHING ABOUT A FIELD LEAVES IT ALONE**, the importer's own
  existing rule, extended to the sizes rather than worked around.
- **`BetterClubhouse` IS GONE FROM EVERY NAME A CLUB READS (v9.69.1).** The
  backend's `BILLABLE_MODULE_NAMES[MODULE_ADMIN]` still said it while the
  sidebar said BetterAdmin, so a 402 named a module that no longer exists.
  **`modules.module_display_name(key)` is now the ONE place the backend names a
  module** — `MODULE_META` first, `BILLABLE_MODULE_NAMES` second — which also
  fixes `require_module("admin")`'s own message, since the umbrella is a bundle
  of four keys and has no `MODULE_META` entry to read. Changelog entries keep
  the old name: they are the record of what happened at the time.

### The minutes go out on the club's own letterhead (v9.69.0)

Asked for alongside: a club logo and a header band in the club's colours on the
Committee Meeting Minutes.

- **THE COLOURS COME FROM `theme_config`, NOT `primary_color` / `accent_color`.**
  That legacy pair themes nothing any more (the v8.70.2 note), so reading them
  would head the document in colours the club has not used for years.
- **A SHADED PARAGRAPH, NEVER A TABLE, and the existing suite is what settled
  it.** A one-row table lets each half of the band carry its own fill and is the
  obvious way to draw a two-colour one — and it makes the letterhead the
  document's FIRST table, which broke 11 checks in
  `verify_minutes_download_browser.mjs` that read the meeting details out of
  `tables[0]`. Word counts it, a reader announces it, and anything walking the
  document's tables meets a band before it meets the meeting. Two stacked
  single-colour paragraphs give the club both colours with none of that, and the
  PDF draws the identical pair of rectangles. **That suite passes unchanged,
  107/107.**
- **THE CREST IS CONVERTED TO JPEG IN THE BROWSER, and that is the whole reason
  it can be embedded at all.** A JPEG goes into a PDF verbatim under
  `/DCTDecode` and into a `.docx` as an ordinary media part; a PNG would need a
  decoder in `textDocs.js`, which has no dependency and is not getting one. The
  canvas does the decoding the browser already knows how to do.
- **THE CANVAS IS FILLED WHITE FIRST.** A club crest is almost always a
  transparent PNG and JPEG has no alpha, so without it every logo lands as a
  black box on a white page.
- **`clubLogoJpeg` RETURNS NULL RATHER THAN THROWING** — a crest that will not
  load, an external URL that taints the canvas, a club with no logo. The band
  draws on its own and the document is still worth having.
- **`header` is its own argument to `docBlocks`, not the head of `blocks`**,
  because `title` is ALSO the PDF's `/Info` Title: emitting a title block instead
  would print the club name twice.
- **`downloadPdf`'s own `header` variable is the REPEATING TABLE HEADER** and had
  to be renamed — a document `header` and a table header are two different things
  in one function.
- **The image objects are numbered LAST**, after the pages, because `images` is
  only complete once every content stream has been written; a page whose
  `/Resources` omits an XObject it draws renders **blank with no error anywhere**.
- **PLAYWRIGHT MATCHES ROUTES MOST-RECENTLY-REGISTERED FIRST.** The crest route
  is registered AFTER the `**/api/**` catch-all, not before it. The other way
  round, the catch-all answers the `<img>` with `{}`, the canvas has nothing to
  draw, and every "no crest" check passes for the wrong reason.
- **`unzip` GLOB-MATCHES THE MEMBER NAME ITSELF**, so `[Content_Types].xml` reads
  as a character class and matches nothing even with no shell involved. The
  brackets have to be escaped.
- **Driven in Chromium** (`frontend/verification/verify_minutes_letterhead_browser.mjs`,
  38 checks against the real meeting room: the band in the club's OWN colours read
  out of both files, the crest as a real JPEG media part with a relationship the
  drawing references and as a `/DCTDecode` XObject the page's `/Resources` names,
  the band not being a table, a club with no crest and a crest that 404s both
  still getting their band with no dangling part, and every xref row pointing at
  the object it claims) **with a control run**: 21 of the 38 fail against the
  previous commit.

### Sponsors: written up, not built (Sep 2026)

Rockingham Mandurah want their sponsors more prominent, and two of them hold
naming rights on specific grounds. Per direct instruction the implementation is
a separate piece of work; the finding is in
**`docs/sponsor-prominence-and-venue-naming-rights.md`**. The short of it:
**more templates is not the fix**. A sponsor reaches 2 of the 62 template
components, always as one of exactly two identical logo boxes in a 56px footer
(`ScSponsorFooter`'s `const slots = [0, 1]`), and the event templates take a
sponsor's NAME as a string and cannot draw a logo at all. A tier on
`org_sponsors` reaches every template; a `sponsor_venues` table keyed on the
club's OWN distinct `games.venue` / `fixtures.venue` strings (picked, never
typed, so there is no fuzzy match to fail silently) is what makes a ground
naming right expressible.

<!-- END original CLAUDE.md L12119-12320 -->
<!-- BEGIN original CLAUDE.md L12985-13037 -->
## BetterSelect — Self-service player availability (v8.1, Jun 2026)

Players set their own availability with **no account, no app, no Facebook** — one
per-club magic link + a last-4-of-phone PIN, shared by QR / group chat. Full
design note: `docs/betterselect-self-availability.md`.

- **Migration 068**: `organisations.availability_link_token` (unique, nullable,
  **rotatable** — `secrets.token_urlsafe(24)`), `availability_self_service_enabled`,
  `availability_require_pin` (default true). `player_availability.source`
  (`'admin' | 'self'`) — `recorded_by` is NULL for self answers, so `source` is
  the audit/badge signal. Idempotent ALTERs mirrored in `main.py` lifespan.
- **Public router** `routers/public_availability.py` (prefix `/public/availability`,
  **unauthenticated** — NOT wrapped in `require_module`; it resolves the club from
  the token and checks `org_has_module(club, "select")` + the enabled flag itself,
  so a disabled/downgraded club's link 404s). Endpoints: `GET /{token}` (branding
  + active-player names), `POST /{token}/verify` ({player_id, pin} → signed
  HttpOnly **`bs_avail`** cookie {club, pid, typ:'avail', ~30d}), `GET|POST
  /{token}/me` (this player's dates + answers / upsert `source='self'`,
  `recorded_by=NULL`), `POST /{token}/switch` (clear cookie). PIN gate =
  last-4-of-`Player.phone` (strip non-digits). **Lockout** after 5 wrong / 15 min
  per (token, player, IP) via new `services/rate_limit.FailureTracker`
  (`assert_not_locked`/`record_failure`/`clear_failures`) + a coarse per-IP
  `enforce` throttle. Unknown-player and wrong-PIN both count as a failure so the
  link can't enumerate the roster.
- **Admin** (on the gated `availability` router, cap `MANAGE_SELECTIONS`):
  `GET /availability/self-service`, `POST /availability/self-service`
  ({enabled?, require_pin?} — mints a token on first enable),
  `POST /availability/self-service/regenerate`. Returns a phone-coverage count
  (active players with a usable last-4). The admin matrix now returns the real
  `source` (was hardcoded `'manual'`) so self cells get a corner-dot badge; an
  admin override re-stamps `source='admin'`.
- **Shared helpers** in `routers/availability.py`: `phone_last4`,
  `active_self_service_players` (non-dormant active roster — same recency rule as
  the matrix), `upcoming_fixtures_by_date` (the matrix's date grouping, extracted
  so the public page and matrix agree on valid dates). The matrix was refactored
  to call it (pure extraction).
- **Frontend**: public route `/avail/:token` (`pages/PublicAvailability.jsx`,
  outside `ProtectedRoute`, global Navbar suppressed in `App.jsx` — own minimal
  white-labelled header, club accent via inline `--pb-accent`). 3 steps: pick
  name → last-4 PIN → tap Available/Maybe/Unavailable (date-keyed; cookie resume
  jumps straight to step 3). Admin `SelfServiceLinkPanel.jsx` on the Availability
  screen: enable/PIN segmented toggles, link, copy-link, copy-message
  (`🏏 Set your availability: {link}`), **client-side QR** (`qrcode` npm dep —
  `QRCode.toDataURL`), regenerate, phone-coverage nudge. New `api.js` methods:
  `bsGetSelfService`/`bsSetSelfService`/`bsRegenerateSelfService` +
  `availPublicLanding`/`Verify`/`Switch`/`Me`/`Set`.
- **Cross-feature**: self answers are plain `player_availability` rows, so they
  flow into the Selection pool automatically. `/auth/me` + `/auth/login` now
  return `club_slug` (powers the admin "View Public Page" button).
- **Navbar buttons** (separate small ask, shipped same release): "Admin Login" on
  the public club `Navbar.jsx` (→ `/login`, or "Admin" → `/admin` when signed in);
  "View Public Page" in `AdminLayout.jsx` header (→ `/{club_slug}`).

<!-- END original CLAUDE.md L12985-13037 -->

## v9.102.3: inactive players out of the selection pool

The selection board's Available pool listed players marked inactive and tagged them with a squad (legacy `team_members` rows plus recent appearance team names). `assemble_selection` now sends `squads: []`, `squad_team_id: None` and `squad_match: False` for `status == 'inactive'`, leaving tier and `gender_ok` untouched so BetterIQ still flags a saved inactive pick. `AdminSelection.jsx` drops `is_inactive` from `available` and `SelectionFilters` shows "N inactive not shown". Inactive players already in the saved XI still render in their slot. No data was changed: old `team_members` rows for inactive players remain until a repair script clears them.

## v9.102.8: same-day picks that do not clash

Reported by Applecross: a player in both Colts and T20 Div 1 could not be picked for both when the games fall on one day and are played back to back, and a junior and a senior game on the same day had the same problem. The board allowed one XI per date. A higher grade could take a player from a lower one (a call-up that silently dropped them from the lower XI on save); a lower grade could never take a player from a higher one (409).

`services/selection_clash.py` now judges each same-date pair. `compatible_fixtures(db, org, fx, other_ids)` returns the other fixtures that can be played alongside `fx`, and both readers use it: `selection_pool.assemble_selection` (the board) and `routers/selection.set_selection` (the save, which re-judges rather than trusting the browser). Rules, in order: a multi-day game (`end_on` after `played_on`, or a grade that only plays `two_day`) is always a clash; one junior grade against a non-junior grade is always playable whatever the clock says; both start times known means playable unless the estimated games overlap (T20 210 minutes, one day 480, unknown format 480, so an unknown only makes a pair look more clashing); a missing start time with no junior/senior split stays a clash (fail closed, the old behaviour). Junior comes from `grade_labels.org_grade_category_sets`, format from `org_grade_format_sets`, both keyed on the sponsor-stripped grade name.

A playable pair is not a clash. The pool row gets `also_in: [{fixture_id, team_name, start_time, gap_minutes, tight, reason, text}]` and leaves `clash`, `clash_detail` and `clash_blocks` alone, so the call-up cascade and demotions are untouched. The save skips playable pairs in both the block and the call-up, so the player stays in both XIs. `AdminSelection.jsx` toasts "also in ..., adding to both" and `SelectionViews.jsx` draws an amber "Also in" line on the Dual rail and Tray cards (`selectionMeta.alsoIn`, `inAnotherXI`, `alsoInLine`). The "In another XI" filter and Unselected filter use `inAnotherXI`, so they count both kinds. Auto-fill (`okToPick`) and BetterIQ's `_best_available_xi` skip a player with `also_in`: a suggestion never double-books anyone.

Found while testing: `ToastProvider` returns a new `toast` object on every render, and showing a toast re-renders it. `AdminSelection.load` had `toast` in its `useCallback` dependencies, so any toast fired from `tapPlayer` (call-up, "marked unavailable", the new note) re-ran `load()`, refetched the fixture and reset the unsaved slots to the saved lineup, losing the pick. `load` now reads `toast` through a ref and depends on `fixtureId` only. About 88 other places list `toast` in a hook dependency array; none were changed.

Proof: `backend/verification/verify_selection_same_day.py` (53 checks, real Postgres, shipped `assemble_selection` and `set_selection`). The control run against the previous commit fails 19 of them on exactly the reported behaviour (a Colts pick of a T20 player gets 409, a T20 pick silently drops the player from Colts, no `also_in`) and passes the old call-up and block checks. `frontend/verification/verify_selection_same_day_browser.mjs` (13 checks, production build, API stubbed with a real `assemble_selection` dump in `fixtures/selection_same_day.json`) asserts the exact PUT body, no demotions, and no overflow at 390px; its "PUT carries Alex" check failed before the toast fix.

## v9.102.9: pool search ignores the recency window

Applecross could not find a player on the selection board. He last played in Summer 2022/23 and the board opens on "Played ≤ 3 yrs" (`yearsF`, default 3), which hides him with nothing on screen saying why. In `AdminSelection.jsx` the recency filter is now skipped while the search box has text. Inactive players are still left out of the pool (rule 4), so a search never reveals one. The same window on the Players, Teams and Availability screens is unchanged. The Applecross player's missing nets entry is a separate cause: both screens list only `is_player` players, so a record with "Is player" switched off is absent from both whatever the search says.

Proof: `frontend/verification/verify_selection_same_day_browser.mjs` adds a player who last played four years ago to a real `assemble_selection` dump. He is absent by default, found by searching his surname, and gone again when the search is cleared. With the one-line change reverted, "searching finds Daniel" is the single check that fails.

## v9.102.10: the selection board autosaves a draft (migration 317)

Reported: leaving the Selection screen after moving players in and out lost all progress, because the only write was the Save button, a full replace of `fixture_lineups`. The ask: progress saves as it goes, and Save becomes a Confirm.

`fixture_lineups` stays the CONFIRMED XI. The matchday overview, votes, BetterIQ, `selected-players` and the public Lineups page all read it, so autosaving into it would publish a half-built side and run the call-up cascade (which deletes the player from the lower XI) on every tap. The draft is its own table, `selection_drafts` (`fixture_id` PK, `organisation_id`, `draft` JSONB, `updated_by`, `updated_at`), DDL once in `services/selection_draft_ddl.py` (alembic 317 and the lifespan both run it). `draft` holds `slots` (gaps kept, so an empty slot 3 stays empty), `captain_id`, `wicket_keeper_id` and `demotions` (each with `callup_id`, so the cascade is re-judged at Confirm).

Routes in `routers/selection.py`, all `MANAGE_SELECTIONS`: `GET /selection/{id}/draft`, `PUT` (upsert, never touches `fixture_lineups`, runs none of the clash, call-up or blocking-rule checks; only cleans the shape: ids that are not this club's players become empty slots, repeats are dropped, a captain or keeper not in the slots is cleared), `DELETE`. `GET /selection/{id}` is unchanged on purpose: BetterIQ shares `assemble_selection`, and a viewer without the capability is never handed a half-built side. `PUT /selection/{id}` (Confirm) deletes the draft in the same transaction, so a refused Confirm (409 clash or blocking rule) leaves the draft alone.

Frontend (`AdminSelection.jsx`): `dirty` is derived (`confirmSig` of the named XI, captain, keeper and the filtered cascade list differs from the loaded confirmed XI), not a flag, so putting everyone back reads "Confirmed" and deletes the draft. A change is written 600 ms after the last one. Writes are chained through `draftInflight`, so a delete cannot overtake a save, and `load()` and Confirm both wait for it. Leaving (fixture switch, route change, `visibilitychange` to hidden, `pagehide`) flushes the pending write with `keepalive`. A 5xx or dropped connection retries after 5 s; a 4xx does not. Restoring drops anyone no longer in the pool. The pending payload carries its own `fixtureId`: the effect that flushes on a fixture switch runs after the new `fixtureId` is in render scope, while `slots` still belong to the old fixture. `loadedFor` guards the autosave effect for the same reason. `canEdit` is read through a ref in `load` (`hasCapability` is not stable; `toast` rule 58 applies too).

Left as is: two selectors editing one fixture overwrite each other's draft (last write wins, "Last saved by" is shown); the matchday overview does not mark a fixture as having a draft.

Proof: `backend/verification/verify_selection_draft.py` (31 checks, real Postgres, shipped route bodies; control against the previous `selection.py` fails 22). `frontend/verification/verify_selection_draft_browser.mjs` (31 checks, real screen, API stubbed; control against the previous build fails 23, button read presence-safely). `verify_selection_same_day_browser.mjs` now presses Confirm instead of Save.

## v9.102.11: drafts are versioned, and the overview marks them

Closes the two follow-ups left by v9.102.10: two selectors on one fixture overwriting each other's draft, and the matchday overview not showing which fixtures had one.

`selection_drafts.version` (INTEGER, default 1; added to migration 317 in place, the branch was unmerged, with an idempotent `ALTER ... ADD COLUMN IF NOT EXISTS` for any database that ran the first cut) is bumped by every write. `PUT /{id}/draft` takes `base_version` (0 = the board saw no draft). With a base it is one `UPDATE ... WHERE version = :base RETURNING version`; with 0 it is `INSERT ... ON CONFLICT DO NOTHING RETURNING`. No row back means a 409 `draft_conflict` carrying the current `draft`, `version`, `updated_by` (display name or username) and `updated_at`, and nothing is written. Two simultaneous saves on one version therefore cannot both win. A board holding a draft that was confirmed or discarded away gets the 409 with `draft: null, version: 0`, never a resurrected row. `DELETE /{id}/draft?base_version=N` deletes only the version the caller saw (409 if another selector moved it on; a draft already gone is a no-op); the client sends it for both Discard and the automatic revert-to-confirmed delete. `GET /{id}/draft` returns `version` (0 when none). Confirm still deletes unconditionally: it is the explicit act.

`GET /selection/overview` adds `has_draft` and `draft_updated_at` per fixture (one `= ANY(CAST(:ids AS uuid[]))` query). Only a flag: the draft itself still goes only through the capability-gated draft route.

Frontend (`AdminSelection.jsx`): the version is read when a write is SENT (`draftVersion` ref), so a save queued behind another of ours carries the version that one produced. A 409 sets `draftConflict` and stops autosave (the effect returns while it is set). "Keep mine" adopts the server's version as the base and lets the effect send this board; "Use their version" calls `adoptDraft` (or `load()` when theirs is gone). The board polls `GET /draft` every 8 s and on `visibilitychange` to visible (`pollDraft`, a ref reassigned each render so it sees current state). It skips while a write is pending or in flight (`draftBusy`) or a conflict is showing. A version change on a board with nothing unsent (`draftSig === draftServerSig`) is adopted silently with an info toast; with unsent changes it raises the same conflict strip. `restoreDraft` is the one function that lays a draft onto the pool, used by `load` and `adoptDraft`. The overview shows "Draft, not confirmed" and the CTA "Continue draft"; its counts and status pill still describe the confirmed XI.

Still open: Confirm does not check for a newer draft (a selector who never polled can confirm over someone else's draft, which is then deleted); a conflict that happens during the keepalive flush on leaving is lost with the page.

Proof: `backend/verification/verify_selection_draft.py` now 55 checks (control against the previous router fails 22). `frontend/verification/verify_selection_draft_browser.mjs` now 54 checks (control against the previous build fails 17): pickup by a clean board, conflict with both choices and the exact base version on the wire, autosave stopped while unsettled, the draft vanishing elsewhere, the overview marker, 390px.

## v9.103.1: free-text "First Last" overrides show as "Last, First"

A `display_name_override` typed as "Damian O'Hara" listed by first name between the synced "Surname, First" rows in the Availability grid. `services/name_format.canonical_player_name` flips a comma-less two-word name to "Last, First" and leaves a comma name, a single token and three or more words alone (a middle name and a double-barrelled surname look the same). `Player.display_name` applies it on read, so nothing stored changes, and `formatPlayerName` in `frontend/src/lib/nameFormat.js` mirrors it. `availability.py` (`club_player_roster`, `availability_matrix`) now sorts in Python by `name_sort_key` because the SQL `ORDER BY coalesce(override, name)` still orders the raw text. Raw-SQL `COALESCE(display_name_override, name)` readers are not covered.

Follow-up in the same release: the BetterSelect admin screens (Availability, Selection and its views, Squads, Players, home) printed the raw `display_name` and ignored `organisations.player_name_format`. `frontend/src/lib/useAdminNameFormat.js` reads `adminGetSettings()` once per page load (module cache, updated by `setAdminNameFormat` when Settings saves) and returns `fmt(name)`. Display only: search, sort and the compact surname helper (`shortName`) still read the stored name.

## v9.109.0: phone layout for Accounts, Squads and Selection

Reported from phones: the Accounts page "mostly doesn't show", the Squads availability dot opens the profile instead of the quick box and the box needs zooming out to use, and Selection is hard to search, add to and reorder.

Root cause of the first two was one thing. `ModuleLayout`'s `twoRow` action cluster was `shrink-0` at every width (Accounts: season select, Roll over, Remove all, Import, Add member), and Squads' `BetterSelectLayout` actions were five unwrapping buttons. Each made the page 318px and 330px wider than a 390px screen. A phone browser does not scroll sideways for that: it widens the layout viewport, so the sticky header covered the list and `position: fixed` modals centred on the widened viewport, off to one side. Reproduce it only in a REAL mobile context (`isMobile: true, hasTouch: true`) and measure against the screen width, because `innerWidth` itself jumps (`verification/mobile_harness.mjs`, `overflow()`).

What changed:
- `ModuleLayout`: below `md` a slim sticky bar (menu + title) and a header that scrolls; `twoRow` stacks, actions wrap. Unchanged at `md` and up.
- Accounts: a card per person below `md`; the table is `hidden md:block`. The old `overflow-hidden` box silently cut off the last six columns.
- `AvailDot` is a real button with a 40px target under `(pointer: coarse)`; `QuickAvailModal` is a bottom sheet below `sm`.
- Squads: the five action buttons render once in the header (`md`+) and once as a wrapping row on the page (phone).
- Selection (`SelectionMobile.jsx`): `MobileBar` (Pool/XI or Add, Confirm) replaces the sticky top switcher and the header Confirm below `lg`; `AddPlayersSheet`; `SlotSheet`; up/down buttons on every XI row; the grip is hidden below `sm`. `BottomSheet` is sized to `window.visualViewport` so the keyboard does not cover the list. `selectionMeta.nameMatches` is the one name matcher (every word, any order, comma ignored) for the pool search and the sheet.
- `ToastContext` honours `--pb-bottom-bar` so a toast sits above the bar.

Verification: `frontend/verification/verify_mobile_admin_browser.mjs` (56 checks, mobile context at 390px plus the 1440px desk layout). Control run against the previous build: 37 fail on exactly these behaviours, none crash. `verify_selection_draft_browser.mjs` and `verify_selection_same_day_browser.mjs` already fail identically on the previous build (they look for "Cara Free" but the board shows "Free, Cara"); `verify_squads_pools_browser.mjs` has two data-date failures that are identical before and after, and its overflow check now asserts the page fits instead of the old 319px.

## v9.109.1, iPhone report on the Selection dot and the Players page

Reported on an iPhone (Android looked better): the availability dot sits on the player's picture and a tap on it opened the profile, and the Players profile appeared under the list so it needed an edge-of-screen scroll to reach.

The dot on Selection cards was a 10px non-interactive `Dot` drawn over `Avatar`, which is a profile link. Touch browsers give a tap near a tiny target to the nearest tappable thing, and that was the avatar. `SelectionViews.AvatarAvail` makes the dot a 32px button (`data-avail-dot`, `onPointerDown` stopped so the card's drag does not start) that opens `QuickAvailModal`, and passes `noLink={vm.isPhone}` to the avatar. Players (`BetterSelectPlayers`) is master-detail on `lg`+ and one-at-a-time below it: `phoneOpen` is set only by an explicit pick or a `?player=` link (selId alone defaults to the first player), the list is hidden not unmounted so filters and scroll survive Back, and the profile card is `80dvh`.

Not verified on iOS Safari: only Chromium is installed here, so the check is Chromium with touch and `isMobile`. The fix removes the reason iOS mis-routed the tap rather than relying on a Chromium behaviour.

## v9.109.2: players the squad above has not picked go first in the grade below

Reported: a 3rd XI squad player not yet picked in the 3rds did not "show to select" in the 4ths. He was in the pool all along, as tier 3 (`_tier_for`: one grade up), and the board's default order is tier then form score, so he sat behind every 4th and 5th squad player.

`selection_pool._drop_in_from` returns the squad above's short name (`drop_in_from`) when the player's best tier is 3, the fixture has a date, and he is named in no other XI that day (neither `clash` nor `also_in`), not in this lineup, not UNAVAILABLE, not inactive, and passes the gender wall. `_pool_rank` and the browser's `selectionMeta.poolRank` sort those players first; `tier` is untouched, so auto-fill (`autofill_eligible`, tier loops 1, 2, 3) and BetterIQ read exactly what they did. A player in both squads is tier 1 and is never labelled. Cards in the pool, the team sheet tray and the phone Add players sheet show "Not picked in <squad>".

Judgement call to know about: drop-ins go ABOVE the fixture's own squad, because they are the players the higher grade did not take and the board is worked top-down. If the 3rds XI has not been picked yet, every unpicked 3rd squad player is a drop-in until it is. To rank them after the own squad instead, change `_pool_rank` and `poolRank` together.

Verification: `backend/verification/verify_selection_drop_in.py` (21 checks, real Postgres, shipped `assemble_selection`); control run on the previous `selection_pool.py` fails the label and both ordering checks (4 of 21) without crashing. Browser: two checks added to `verify_mobile_admin_browser.mjs`. `verify_selection_same_day.py` stops at its harness (it does not create `selection_drafts`) at the same point before and after.

## v9.109.3: another side's draft counts as "picked" for the drop-in label

Reported: a 3rd XI squad player picked in the 2nd XI showed first in the 4ths pool. The board autosaves unconfirmed sides to `selection_drafts`, and the pool's "named in another XI" test reads only `fixture_lineups` (confirmed), so a player sitting in the 2nds DRAFT looked unpicked. A confirmed 2nds pick was already handled (it is a `clash`). `selection_pool.assemble_selection` now reads other same-day fixtures' draft `slots` (`jsonb_array_elements_text`, tolerant of gaps and junk) into `in_draft_of`; `_drop_in_from` treats that as picked. A draft is working state and still never blocks a pick or becomes a `clash`. Cards show "In 2nd XI draft (not confirmed)" in amber.

Verification: `verify_selection_drop_in.py` now 29 checks; control on the v9.109.2 code fails the three draft checks (labelled, no `in_draft_of`, sorted first). Not covered: a multi-day fixture that spans the date but starts on another (the clash query matches `played_on` only).

## v9.109.4: the quick availability box links to the player

`QuickAvailModal` (`ui.jsx`) header is a button when the player has an id: it calls `onClose()` then navigates to `/admin/betterselect/players?player=<id>` (the profile and edit panel). The avatar inside stays `noLink` so the button owns the tap. Shared by Squads, Selection and Players, so all three get it. Check added to `verify_mobile_admin_browser.mjs` (Squads block).

## v9.109.14: Squads availability reads each squad's own next game

Reported by a club (from a selector's message): availability entered for the 3rds on the Squads board, because it is easier on a phone than the Availability screen, was saving against that day's T20. Cause: `AdminTeams.jsx` read every column against `firstDate`, the first entry of the matrix `dates`, which is the club's earliest upcoming date whatever the grade. The matrix is not grade-filtered, so the midweek T20 sat in front of every Saturday squad, and the QuickAvailModal write went to the same date. The ask: after the Saturday game (the Sunday), the Saturday XI squads should default to the next game in THEIR grade, not the next game the club has.

Fix. `services/squad_next_game.py` (pure) gives each squad its next game from the entries `availability.upcoming_fixtures_by_date(..., with_scope=True)` builds: the earliest upcoming fixture that names the squad (`team_id`), or names no squad and sits in the squad's grade (`grade_id`). A fixture naming another squad belongs to that squad even in the same grade. A two-day game counts once, on day one. `GET /availability/matrix` returns it as `squad_next` (`{team_id: {date, fixture_id, opponent_name, label, home_away, scope}}`). `scope` is `squad`, `club` (the squad has no grade and no fixture of its own, so it keeps reading the club's first date, as before, and the header says so) or `none` (graded squad, nothing upcoming: `date` is null). `with_scope` is off for the self-service page, which is unauthenticated and does not need team or grade ids.

Board. `statusOf(id, date)` takes the column's date; the Availability facet, the column's available count and sort, the bulk-add dots and the QuickAvailModal write all use it. Each header gets a `data-next-game` line ("Next game · Sat, Oct 17 · vs Willetton 3s"). A `none` column shows amber text, neutral dots and no edit button. A matrix without `squad_next` (a backend one release behind) falls back to the club's first date. Unassigned pools have no grade and keep the club's first date, labelled "Club's next game". The "Selected this round" facet still reads the club's first date (`bsSelectedPlayers(firstDate)`); not changed here.

Not changed: the Availability screen (already per date), the self-service page, AFL (`routers/afl/select.py` shares `upcoming_fixtures_by_date` and does not pass `with_scope`). Fixtures with neither `team_id` nor `grade_id` (older synced rows) match no squad until the next fixtures sync fills `grade_id`; their squads show "No upcoming game for this grade" if that is the only game, so check Fixtures sync if a squad unexpectedly shows none.

Verification: `backend/verification/verify_squad_next_game.py` (21 checks: the pure rule plus the shipped `availability_matrix` route body on real Postgres, with `SELECTION_RULE_STATEMENTS` lifted from the shared DDL). Control with the previous `availability.py`: 4 fail (no `squad_next`, the 3rd XI not on Saturday, the T20 squad missing, scoped shape absent) and the old `dates[0]` rule still gives the 3rd XI the T20's Tuesday. Browser: `frontend/verification/verify_squads_next_game_browser.mjs` (17 checks, production build, API stubbed): per-column dots for one player in two squads, header text, exact `POST /availability` body for each column, the `none` squad, a legacy payload, 390px. Control with the previous `AdminTeams.jsx` fails 9 of 17, including the exact report: the 3rds write goes to `{"date": <the T20's Tuesday>}`.

## v9.109.15: the self-service availability page lists games, not a line of opponents

Reported by a player on the `/avail/:token` page: on a busy Saturday it was hard to tell which game was on which day, which team plays where, home or away, and when; suggested the player's own squad in bold. The page printed one grey line per date (`fixtureSub`: "vs X · @ Y · ...") from `opponent_name` and `home_away` only, so there was no time, venue or our side to show.

Backend. `GET /public/availability/{token}/me` builds its fixtures through `public_availability._fixtures_for_player`: `upcoming_fixtures_by_date(..., with_scope=True, with_detail=True)` (`with_detail` adds `start_time`, `venue`), then `squad_next_game.fixtures_for_player` strips `team_id` and `grade_id` (the route is unauthenticated) and adds `team_name` (the team the fixture names, else the player's squad it matched on, else the grade) and `mine`. `mine` uses `fixture_belongs_to_squad`, the same rule the Squads board uses (named squad, or no squad and the squad's grade), over the verified player's `team_members`. The response also carries `has_squad` (false for a player in no squad). `set_me` and the landing route are unchanged. `team_members` is the only squad source, so a player known only from appearance history has no emphasis until a squad is set.

Page. One row per game (`FixtureRow`): time (12 hour, "TBC" when none), our team, Home/Away/Bye and Day 1/Day 2 tags, "vs" or "at" the opponent, venue. The player's own games sort first, bold, accent edge and a "Your squad" tag; the rest follow by start time, untimed last. When a date has both the player's games and others, the others sit behind "Show N other club games" (`FixtureList`, local state); with none of theirs, or no squad at all, everything stays open. A time that is not `HH:MM` is shown as it came.

Verification: `verify_squad_next_game.py` is now 36 checks (pure `fixtures_for_player`, plus the shipped `get_me` route body on real Postgres with a signed `bs_avail` cookie); control with the previous `public_availability.py` fails 5 (no time, venue, team name, `mine` or `has_squad`). Browser: `frontend/verification/verify_public_availability_layout_browser.mjs` (22 checks, production build, API stubbed): own game first, bold and tagged, the toggle, time order with untimed last, a day with none of the player's games, a player in no squad, the exact `POST /me` date, 390px. Control with the previous page fails 19 of 22 and passes only the date in the request, no overflow and no stray tag.

## v9.109.16: the self-service page opens on the next week of games

Follow-up from the same player feedback as v9.109.15: the full list of upcoming dates was still overwhelming. `PublicAvailability.jsx` now groups `me.dates` into Monday to Sunday weeks (`weekKey`, `groupByWeek`, local dates, no time zone maths) and opens on the first week with games. "See more games" (`data-see-more`) adds one week per tap and shows how many days with games remain; "Show only the next games" (`data-show-fewer`) goes back to one week. `weeksOpen` resets on "Not you?". "Next round" is the calendar week, not the fixture `round` field: grades in one association are often on different rounds the same weekend, so `round` cannot say what "next" means for a club. The server still returns every upcoming date (the page is small data); nothing about the write changed, and a later week's tap writes that week's date.

Verification: `verify_public_availability_layout_browser.mjs` is now 34 checks. Dates are built from the Monday of next week so the grouping is tested the same on any weekday (week 1 Sat + Sun, week 2 Tue + Sat, week 3 Sat). Control with the previous page fails 8 (shows all five dates at once, no button, no count, no way back); the checks that pass in the control are paired with a failing presence check.

## v9.109.17: a game that has started leaves availability

Reported: once a game has started or its start time has passed it should come off availability and the next week's games should be next. Until now `upcoming_fixtures_by_date` kept a fixture for its whole date (`played_on >= date.today()`), so Saturday's games sat on the page, the matrix and the squads' "next game" until Sunday.

Rule. `squad_next_game.fixture_has_started(status, played_on, start_time, now_local)`: true when `status` is `IN_PROGRESS` or `FINAL` (no clock needed), or when `now_local` has reached `played_on` + `start_time`. A fixture with no readable start time is kept for its date. A two-day game is judged on day one and drops whole (both dates). `upcoming_fixtures_by_date(..., now_local=)` applies it and also uses the local date for "today". Everything built on it follows: the admin matrix, `squad_next`, the self-service page. AFL (`routers/afl/select.py`) passes no `now_local`, so it still drops whole past dates only.

Timezone. The app holds no per-club timezone (the nets QR link has the same problem and widens its window instead), and a fixture's `start_time` is a bare local `HH:MM`, so the server clock cannot judge it: a Perth club on a UTC server is eight hours off. The two availability reads therefore take the viewer's IANA timezone (`?tz=`, from `Intl.DateTimeFormat().resolvedOptions().timeZone`, added by `api.js tzQuery`) on `GET /availability/matrix` and `GET /public/availability/{token}/me`; `availability.local_now` returns naive local time, and None for a missing or invalid zone, which keeps the old date-only behaviour (so a frontend one release behind, or a browser that will not say, loses nothing). The device being on club time is the assumption; an admin checking from another timezone sees that timezone's cut-off. Not done: a per-club timezone column; `set_me` still accepts any date that is a fixture date by the server's date, so a stale page answering for a game that has since started is harmless.

Page. `PublicAvailability.jsx` re-reads `/me` when the tab becomes visible (unless a save is in flight), so a page left open in a group chat drops started games and moves to the next week. The Squads board and Availability screen read once on load, as before.

Verification: `verify_squad_next_game.py` is now 57 checks (pure `fixture_has_started` at the boundary minute, plus the shipped matrix and `/me` route bodies on real Postgres with a Perth timezone: a 00:00 game gone, a 23:59 one kept, an in-progress one gone, an untimed one kept, bad timezone ignored, the squad's next game skipping the started one). Control with the previous routers fails 5. Browser: `verify_public_availability_layout_browser.mjs` 39 checks (timezone on the request; the visibility re-read drops week one and the page moves to the next week) and `verify_squads_next_game_browser.mjs` 18 (timezone on the matrix read); control with the previous build fails the new ones and nothing else.

## v9.110.2: "Show squad" switch for the self-service availability page (migration 325)

Requested: some clubs do not want players to know which squad they have been assigned to, so the squad emphasis on the self-service page (v9.109.15) needs an on/off setting in BetterSelect.

`organisations.availability_show_squad BOOLEAN NOT NULL DEFAULT false` (migration 325, `services/availability_squad_ddl.py` run by both the alembic file and the lifespan mirror; ORM column mapped). OFF BY DEFAULT: a club that has not decided must not suddenly show squads, and before v9.109.15 the page showed none. Clubs that want the bold squad games turn it on. To change the default, change the DDL default and the ORM `server_default` together (existing rows keep what they have).

Server. `public_availability.get_me` reads the player's `team_members` only when the switch is on; otherwise `squads` is empty, so `fixtures_for_player` marks nothing `mine`, `has_squad` is false and a fixture with no team falls back to its grade name (never the player's squad name). Hiding is done server side so nothing about a squad is in the response, not merely styled away. What stays: every game's time, home or away, opponent, venue and the team a fixture itself names (club-wide fixture information, the same for every player). Admin: `GET/POST /availability/self-service` carry `show_squad`; `SelfServiceUpdate.show_squad` is `Optional[bool]`, a key that is not sent leaves it alone (`MANAGE_SELECTIONS` on the write, as for the PIN switch).

UI. `SelfServiceLinkPanel.jsx`: a "Show squad" On/Off switch beside Status and PIN (only while the link is enabled), with a help line that changes with it. A tap sends only `{show_squad}`.

Verification: `verify_squad_next_game.py` is now 68 checks (default off; off: nothing mine, no squad name on the page, game details still shown; admin read and write; an unsent key leaves it alone; the lifespan DDL runs twice cleanly); control with the previous routers fails 8, including the reported leak (the squad's name "3rd XI" on the page with the switch off). `frontend/verification/verify_self_service_squad_toggle_browser.mjs` (11 checks, production build, API stubbed): the switch, exact request bodies, the PIN switch unchanged, no switch while the link is off, 390px; control with the previous build fails 10.


## Team sheet lists A to Z by first name (v9.110.0)

- The Share sheet on the selection board (`showSheet` in `AdminSelection.jsx`) has an Order switch: Batting order (default) or A to Z by first name, from `lib/nameFormat.sortByFirstName`. It is display only: the saved batting order, the draft and `fixture_lineups` are not touched, and nothing is written. A to Z drops the batting numbers on the sheet and in the copied text. The choice is a per-browser convenience (`bs_sheet_order`, read and written in try/catch).
- `Copy lineup as text` and `Open in social post` use the same ordered list (`sheetIds`), so the post opens with the players already in that order. The board itself still shows the batting order.
- Verified: `frontend/verification/verify_alpha_order_browser.mjs` (20 checks; control on v9.109.17 passes 8 and fails 12, the 8 being guards such as "nothing was written").

## Next round opens with the previous round's XI as a draft (v9.110.4)

Requested: the next round should start with the previous round's selections as a draft, so a selector edits instead of rebuilding.

`services/selection_seed.seed_next_round_draft` runs inside `PUT /selection/{id}` (the Confirm), in a savepoint, after the lineup is replaced and before the commit. It finds the SAME team's next fixture (`team_id`, `played_on` later than this one, `status = 'UPCOMING'`, not more than two days in the past) and writes the confirmed XI there as a `selection_drafts` row: slots in batting order, captain, keeper, and a `seeded_from` tag holding the source fixture id. No migration: the draft table already existed (317) and the payload is free-form jsonb.

Rules it keeps. Only the immediate next fixture is seeded, never a chain. A fixture with a confirmed XI is never seeded or touched. A draft with no `seeded_from` (the board rebuilds the payload on its first save, which drops the tag) is a selector's own and is never touched. A tagged draft is by definition untouched, so re-confirming the source refreshes it (version bump, so an open board adopts it) and emptying the source removes it. Discard deletes the draft and nothing re-creates it until the source is confirmed again. A failure inside the carry is logged and swallowed; the savepoint keeps the confirm's transaction usable.

UI. `AdminSelection.jsx` reads `draft.seeded_from` into `draftInfo.carried` and the Draft strip says "This is the previous round's XI, carried over" instead of "Last saved by" the person who confirmed the earlier round. The overview already shows `Continue draft` for any fixture with a draft.

Existing data is not back-filled: a next round shows the draft after its previous round is next confirmed.

Verification: `backend/verification/verify_selection_next_round_draft.py` (32 checks on real Postgres through the shipped `set_selection`, `get_draft`, `save_draft`, `discard_draft`; control on the previous `selection.py` fails 8, all on the carry itself). `verify_selection_draft.py` still passes unchanged (55).

## Carried-over drafts leave out unavailable players (v9.110.5)

Requested: the draft carried into the next round should also drop anyone who had said unavailable.

`selection_seed.unavailable_ids` uses the pool's rule for the NEXT fixture's `played_on`: an explicit `player_availability` row wins, a covering `player_availability_periods` row speaks only where there is none, and only `UNAVAILABLE` counts (MAYBE and no answer stay). Read with `= ANY(CAST(:ids AS uuid[]))`. It runs twice: at seed time (the seeded payload carries `left_out`, and a seed with nobody left removes or skips the draft), and in `GET /selection/{id}/draft` through `without_unavailable`, for a draft still tagged `seeded_from` only, so a player who says no after the draft was made drops out too. The read-time view is not written back: the stored row and its version are unchanged, and a player who later says yes returns on the next read. A selector's own (untagged) draft is never filtered. Removed players close up the batting order; a removed captain or keeper is cleared.

UI. `AdminSelection.jsx` keeps `leftOut` on `draftInfo` and the Draft strip lists those names.

Verification: `verify_selection_next_round_draft.py` is now 47 checks (seed time, period vs explicit answer, MAYBE, another date, a later no, stored row unchanged, selector's own draft, everyone said no). Control on the v9.110.4 code fails 7, all on the unavailable behaviour; `verify_selection_draft.py` still 55.

## Availability filter judges the selected column (v9.110.12)

Report: filtering the Availability matrix for "Available" listed players free in a later week but out for the upcoming game. `AdminAvailability.matchesResponse` matched a status on ANY shown date, so widening the date range changed who the filter returned.

Now the response facet is judged on `filterDates`: the weeks ticked in the "Availability for" row (state `filterCols`) that are still shown, else the selected week (`selDate`, which opens on the first shown date, the next game). A header click sets `selDate` and clears `filterCols`. With two or more weeks, `colMatch` combines them: `all` (default) or `any`. No response is judged per column the same way (absent row reads as `NO_RESPONSE`). The scope row only draws while the availability facet has a value. The date range panel still narrows columns and scopes bulk fill, and no longer affects the filter except by hiding a ticked week.

Verification: `frontend/verification/verify_availability_column_filter_browser.mjs` (11 checks, stubbed matrix with Ann out now and free in three weeks). Control on the v9.110.11 screen fails the default, click-a-column and scope-row checks, then times out on the week chips that do not exist.

### Squads that were not squads, and emailing the confirmed side (v9.111.0, migration 329)
Reported (North Perth): "multiple hidden/redundant squads" when picking teams. `assemble_selection` built each player's `squads` from every `game_appearances.team_name` in the dormancy window UNIONED with `team_members`, so a sponsor spelling, an old name or a side a player guested for became a squad pill and a Squad filter option; `team_members`, `squad_team_id` and the tier/gender maps also read teams with `is_active = false`, which the Squads board hides. The pool card tags `squads[0]`, which was the alphabetical first.
- Now: a club with live squads sees only those (appearance names are kept only when they equal a live squad's name; a club with no squads keeps the old history names). Inactive teams feed nothing. `squads` is ordered top squad first (`_ordered_squads`). `recompute_primary_squad`, `member_team_ids` skip inactive teams; `PATCH /teams/{id}` re-derives members' primary when `is_active` flips (`recompute_primary_squads_for_team`); memberships are kept so switching back on restores them. `set_squad_memberships` no longer deletes a hidden membership it could not see.
- Feature: `services/selection_notify.py`. `POST /selection/{id}/notify` (`to` captain or players), `GET /selection/{id}/notices`, a setting `notify_captain_on_confirm` in `selection_rules_config` (default off) sent after Confirm commits via `BackgroundTasks` on its own session. The captain gets the CONFIRMED side in batting order with each `players.phone`; players get the match and the captain's name, never a phone. Operational category through `email_suppression.deliverable`; "no live provider" is a readable failure; under 18 with a DOB on file is skipped and named. `selection_notices` (migration 329, `selection_notice_ddl`) records each send and its fingerprint (ids, order, captain, keeper) so the automatic send skips a side already sent; it is on `merge_carry.CARRIED`.
- UI: `SendSide.jsx` behind an Email button on the board (disabled while the board has unconfirmed changes); the setting is on the rules screen.
- Proof: `verify_north_perth_report.py` (squads and send checks). Not exercised: a real provider send, and the browser screens (build only).

## v9.111.4: the pool lists the fixture's own squad before drop-ins

Reported: selecting the 7th XI (OD4s) opened the Available pool on players from the 6th XI / OD3s squad ("Not picked in OD3s"), ahead of the 7th XI's own squad. That was the judgement call recorded in v9.109.2 (drop-ins ABOVE the own squad); in use it read as the board offering the wrong squad.

`selection_pool._pool_rank` and `selectionMeta.poolRank` now rank: tier 1 (own squad) 0, drop-in 1, tier 2 (squad below) 2, rest of tier 3 3, everyone else 99. Within a rank the order is still form score, availability, name. `tier`, `drop_in_from` and the label are unchanged, so auto-fill and BetterIQ read what they did. A player in both squads is tier 1.

Verification: `verify_selection_drop_in.py` now 30 checks (own squad before drop-in, drop-in before the squad below, squad below before two grades up); control on the previous `selection_pool.py` fails exactly the own-squad-first check. `verify_mobile_admin_browser.mjs` updated: own squad listed first, drop-in next (3 checks; they fail on the old build). The same run has 7 failures on the Squads page availability dot, identical on the old build (not caused by this change). Not changed: within a rank an unavailable player with a high score still sorts above an available one with a low score.

## v9.112.0: draft table, and the Selected XI fits the screen

Asked for: a "draft table" selections page with every team side by side and drag and drop between them, and a Selected XI that fits the screen without scrolling.

Draft table: new route `/admin/betterselect/selection/draft-table?date=YYYY-MM-DD`, linked from each matchday group and the toolbar of the Selection overview (desktop only; a phone gets a note, since the columns need width). Columns are the day's fixtures, top team first (`teamOrder.sortTeams`), beside a Pool of every player not named in a column (inactive players stay out; recency, squad and hide-unavailable filters; a typed name skips the recency window, as on the board). Each column is built the way the board builds one: `GET /selection/{id}` plus `GET /selection/{id}/draft`, `selectionDraft.restoreDraft`. No backend change.
- Drops: pool to slot places, pool to column body takes the first open slot, slot to slot swaps (across or within columns), slot to pool removes. Captain or keeper moves off a player who leaves a column. Click a pool card adds to the active column (click a header to change it).
- Saving: each column has its own saver (debounce 600 ms, chained writes, `base_version`, 409 `draft_conflict` shown on the column with Use theirs / Keep mine, retry on 5xx). A saver whose board went back to the server's copy cancels a stale pending write. Confirm per column, or Confirm all.
- Refactor: `selectionDraft.js` (`confirmSig`, `restoreDraft`) and `teamOrder.js` (`teamSeq`, `commonPrefixWord` and friends) were lifted out of `AdminSelection.jsx`; `BetterSelectLayout` takes `wide`.

Selected XI fit: `useFitHeight.js` (`useFitHeight`, `useBoxHeight`, `rowDensity`, `ROW_MIN` 30). Dual rail panels get `height = innerHeight - top - 16`, the XI list is a flex column and each `DualSlot` is `flex: 1 1 0` between `ROW_MIN` and 76px. `DualCard` takes `density`: `full` is the old card, `compact` one name line and one detail line (a clash or also-in warning replaces the role line), `tight` a single line with the warning or role at the right. `FixtureBar compact` (window under 900px high) is one row and gives back about 60px, which is what makes eleven rows fit on a 780px laptop window. The Team sheet view is unchanged (its order is the page's natural length, with the pool below).

Verification: `verify_draft_table_browser.mjs` (84 checks: columns, drags in all four directions, swaps, no duplicates, per-team autosave and nothing in `fixture_lineups`, captain, 409 and Keep mine, Confirm all order and results, day tabs, XI fit at four window sizes plus a 520px-high fallback, 390px). Control on the previous commit: the XI does not scroll / last slot on screen / panel ends inside the window fail at every laptop size (list 681px in a 480px box at 780 high), draft table does not exist. `verify_selection_draft_browser.mjs` (54) and `verify_selection_same_day_browser.mjs` (16) pass; both now stub `player_name_format: 'first_last'`, because since names print "Last, First" by default they could not find "Cara Free" and failed on the previous build too. `verify_alpha_order_browser.mjs` 20 pass. `verify_mobile_admin_browser.mjs` has the same 7 availability-dot failures on the previous build and on this one.

Not done: the draft table does not poll for another selector's changes (a 409 on the next save is the first sign); demotions from a call-up are carried through a loaded draft but the table never creates them; past matchdays are not offered (the overview is upcoming only).


## v9.113.6: a side size per team (migration 332)

Reported: some teams play 12 a side and some 11, but setting the size on the Selection board wrote the club default, so every team changed and a 12-a-side team showed "short of XI" on the matchday overview.

`teams.default_team_size` (nullable; NULL follows the club, 0 = no limit) holds a team's own number. `selection_pool.side_size(club, team)` is the one resolver. `POST /selection/default-team-size` takes an optional `fixture_id`: a fixture with one of our teams saves on that team (`scope: "team"`), anything else writes the club default (`scope: "club"`). The overview carries `team_size` per fixture, `assemble_selection` returns the fixture's own size as `default_team_size` (plus `team_size_own`), and the Fixtures list `format_size` follows the team. `PATCH /teams/{id}` accepts `default_team_size` (explicit null clears). Per round (one fixture differing from its team) is not built.

Verification: `backend/verification/verify_team_side_size.py` (25 checks; the control on the previous commit fails 17).


## v9.113.7: open players first on the pool, and the Draft table pool is pinned

Reported (selector feedback): on the Draft table the pool scrolled out of view with the teams, so a player could not be dragged to a team off the edge; and opening a lower side (an OD6 Gold fixture) buried available players from higher grades behind the side's own squad.

Pool order on the single-team board is now: (1) players marked AVAILABLE for the fixture's date and named in no confirmed XI, no same-day playable game and no other side's draft, from any squad, highest squad first by `open_seq` (their best squad's sequence; 999 for a squad with no rank); (2) the fixture's own squad; (3) as before: players the squad above has not picked, the squad below, the rest of the squad above, everyone else. `open_seq` needs a fixture date, a squad on the right side of the gender wall and an active player; otherwise it is None. Maybe, unavailable and no answer are not open, and a no-answer drop-in keeps its old place after the own squad. `selection_pool._pool_rank(open_seq, tier, drop_in)` and `selectionMeta.poolRank` were changed together; `tier`, `drop_in_from` and auto-fill are untouched.

Draft table: the pool column is `sticky left-0` inside the sideways scroller, with an opaque tint. `selectionDnd` auto-scrolls any `data-autoscroll-x` element while a drag is held within 80px of its edge (a child tagged `data-autoscroll-skip` is not counted in the left edge) and re-reads the drop target after each step.

Verification: `backend/verification/verify_selection_open_pool.py` (22 checks; the control on the previous `selection_pool.py` fails 8) and `verify_selection_drop_in.py` (30, unchanged). `frontend/verification/verify_draft_table_browser.mjs` gained a pinned-pool section at 1100px (91 pass; the control on the previous build fails 4: pool scrolls away, no edge auto-scroll, far drop fails).

## v9.113.8: custom side size

Asked for: women's and junior sides need a number outside 11, 12 and 13. A side size is now 0 (no limit) or any whole number from 1 to 30 (`services/side_size.valid_side_size`, the one rule for the board route, `PATCH /teams/{id}`, the rules screen and club settings). The board's `SizePicker` has a Custom button that opens a number box (Enter saves, Escape cancels, 0, blank and over 30 are not sent) and reads "Custom · n" when the size is off the presets; the rules screen select has a "Custom..." option with a number box.

Open idea, not built: a side that needs a minimum but may name more (women's 8 to 12). "No limit" is the wrong stand-in (no cap, no empty slots, reads as set at zero); the plan is an optional per-team minimum beside the size, where the size stays the maximum.

Verification: `verify_team_side_size.py` (33 checks), `frontend/verification/verify_custom_side_size_browser.mjs` (12 checks, 390px clean).

## v9.113.9: a minimum per team (migration 333)

Asked for: a side that needs 8 but may name 12. `teams.min_team_size` (nullable; NULL = must be full) sits beside `default_team_size`, which stays the MAXIMUM (slots and cap). Rules: a minimum is 1 to 30 and strictly below the size (any in range when the size is 0, no limit); `side_size.effective_min` is the one reader, so a stale minimum never makes a full side read short. `POST /selection/default-team-size` takes `min_size`: absent leaves it alone, explicit null clears, a number sets it; refused (400) for a club default or a fixture with no team; a size write that leaves the minimum no longer below it clears it. `PATCH /teams/{id}` takes `min_team_size` with the same checks against the size the team will have after the write. The overview carries `team_min` per fixture, the pool `team_min`, the Fixtures list `format_min`.

Frontend: `lib/sideSize.js` (`sideFit`, `sideLabel`, `sideProblem`) is the one place a count is judged against size and minimum; the Selection board, confirm prompt, Draft table and overview all use it. The Min box (`MinBox` in `SelectionViews.jsx`) only shows for a fixture with a team. Overview: complete at the minimum; flag reads "short of the minimum" with one, "short of XI" without.

The Min box widened the compact `FixtureBar` (shown below 900px of window height) enough to wrap it, which made the Dual rail XI scroll at 1280x720 (`verify_draft_table_browser.mjs` caught it, control on main was clean); the title's `basis` there is now 120px so the picker, Min box and pill stay on one row.

Not done: a minimum on the club default (a minimum belongs to a team); BetterIQ's best-XI still builds to the size.

Verification: `verify_team_side_size.py` (53 checks), `frontend/verification/verify_side_minimum_browser.mjs` (19 checks, 390px clean).


## v9.113.10: pool order for unranked squads; a named keeper is a keeper

Reported after v9.113.7: the pool order still did not look right, and a side whose captain was also its keeper said "No keeper named".

Pool order: `teams.sequence` is guessed from the name (`routers/teams._guess_sequence`), and a name with no ordinal word, age group or grade letter ("OD6 Gold") gets the unranked default 50, so a whole OD ladder shares one sequence. `open_seq` was the squad's raw sequence, so those squads tied. It is now the squad's place from `selection_pool._squad_order`: sequence for ranked squads, then name with numbers read as numbers (OD2 before OD10), the same tie-break the overview's team order uses. The same tie also made every OD squad `tier` 1, so the own-squad rank now keys on `squad_match` (literal membership, 1000) with a tier 1 non-member just behind (1001).

Keeper: the overview and the board's balance counted only players tagged WKT. A keeper is a WKT-tagged player or the one named keeper (`is_wicket_keeper` / `wkId`); captain and keeper may be one person. The Draft table already did this.

Verification: `verify_selection_open_pool.py` now 27 checks (the control on the v9.113.7 file fails the two unranked-OD checks); `verify_draft_table_browser.mjs` 93 (the control on the old overview fails the keeper check).


## v9.113.11: a gender filter on the pool

Requested: a gender filter on the selection screens, as the Players page has. `selectionMeta.normGender` and `GENDER_OPTS` are the one reading of a player's gender ('male', 'female', or '' when unrecorded). The Selection board adds a single-choice `gender` facet (Filters panel, with a pill) and the Draft table pool a drop-down; each is drawn only when the pool holds both genders (`showGender`), since a control that can only answer "nobody" is worse than none. It filters the browse list only; it does not touch `gender_ok`, tiers or auto-fill.

Verification: `verify_draft_table_browser.mjs` (102 checks) drives both filters with three women in the stub pool. Not covered: the one-gender club where the control is absent.

## Gisborne feedback round (v9.114.0)

Meeting notes from Gisborne turned into one release. What was built, what was found, and what is still open.

**Found**
- "Fill from last week" (`GET /selection/{id}/previous-xi`) fell back to ANY prior fixture of the club when the team had no history. A women's side with no XI of its own was handed the men's last XI, which is the "men autofilled into the women's team" report. It now reads the same team (or the fixture's grade) only, and the board no longer carries across anyone the gender wall or a blocking rule bars.
- The women's half of the gender wall only knew a grade as women's when `grades.fee_format == 'women'`, a BetterFees override that no sync sets. A club that classified a grade as Women's in Manage Grades got no wall. `grade_labels.grade_is_women` now reads both, and a player recorded male is never eligible for a women's fixture.
- Wrongly attributed fixtures (Jensen Shield South B, 13 Womens B Grade) came from the old first-word name test that commit 3dd806e replaced with owning organisation ids. The rows it had already written were never cleaned up, because `find_stale` only drops games CA no longer lists as upcoming. `find_foreign` adds that case. Not confirmed from Gisborne data: whether CA omits `owningOrganisation` on one side, which would still let a first-word name match through `club_match.fixture_side`.
- "Women labelled as Macs": no literal in the code, so it is a team name from CA appearances. `teams` is unique on (organisation, name), so a sponsor name on both a men's and a women's side collapses into one squad. `ensure_team_grades` now leaves such a name unlinked instead of linking it to whichever grade played last. Splitting the one squad into two is a data fix for the club and is not automated.
- "Ready to review but unable to click confirm": the board's button was disabled whenever the side matched the saved XI, and the overview called a full saved side "Ready to review". There was nothing to press. Confirm now saves and locks, and a named, unlocked side offers Lock team.

**Built**: lock and unlock, audit trail and History, Undo, Registered filter, Played this season, first name and surname order, remembered filters, junior hiding, remove-from-squad, Alt-drop copy, squad CSV and PDF export, per-session net links and squads, squad-by-squad check-in, squad under the player's name, My page.

**Open**
- (Done in v9.115.0, below.) A squad had one grade (`teams.grade_id`).
- The audit trail records confirmations, locks, unlocks and call-ups. It does not record every drag on an unconfirmed board (that is what Undo and the draft are for).
- Remembered filters and the Show juniors choice are per browser, not per user across devices.
- The Draft table does not yet draw locked columns as read-only; the server refuses the write and the error is shown.

## Squads cover several teams (v9.115.0)

Asked for after the Gisborne round: MACs is the squad for the 1st and 2nd XI, the next squad for the 3rds, the last for the 4ths to 6ths; the women's squad can serve two women's teams; juniors can be a squad per year group holding several teams.

**Model.** A squad (`teams` row) stays the pool of players. The new `team_sides` table lists the TEAMS (grades) the squad covers, in order. Keyed on grade name, so it survives a new season's grade rows. The XI number of a team is the squad's Order plus its place in the list, derived on read; collisions between squads are the club's to avoid (the editor shows the numbers). A squad with no rows is the old single-grade squad and reads as before.

**Decisions worth knowing.**
- One reader (`services/squad_sides`) answers rank, name and squad for a fixture. Before this, call-ups and the pool compared `Team.sequence`, which would have made the 1st and 2nd XI of one squad equal (a blocked clash instead of a call-up).
- Fixtures carry `team_id` of the SQUAD and are told apart by grade. Saving a squad's teams moves upcoming synced fixtures onto it; hand-typed fixtures that name a squad are not touched.
- The old Order scale is kept (1st XI = 1; women's 50; juniors 100+) rather than a dense club-wide ranking, so tiers between unranked groups did not start to touch.
- Label defaults: "1st XI" style for XI numbers 1 to 12, else the grade name. A club can type its own per team.

**Not done.** Past games are not re-assigned. The ladder for a team is read from the newest season that has its grade name. The AFL silo gets the table (shared routers read it) but has no editor for it.

**Also in this release.** The Draft table became Selection Whiteboard with its own menu item.



## Selection emails from a BetterComms template (v9.113.15)

Request: when captains and selected players can be emailed from BetterSelect, let a club link that email to its own template in Admin.
- Storage: two keys in `organisations.selection_rules_config`, `captain_email_template_id` and `player_email_template_id` (no migration). `selection_rules.club_config` reads them through `clean_template_id`; `PATCH /selection-rules/settings` validates with `model_fields_set` (absent leaves it, null or empty clears; 400 garbled, 402 without BetterComms, 404 for another club's or a Sales Workspace template).
- Sending: `selection_notify.linked_template` resolves the template on every send; `render_template` fills `{{variables}}` (`SELECTION_VARIABLES`: first_name, club, team, opponent, match, date, time, when, venue, round, home_away, captain, side, team_sheet, note), escaping values in HTML, blanking any token left over, wrapping a fragment in the club shell with no unsubscribe line (operational mail) and sending a full document as is. `team_sheet` (phones) resolves only for the captain's email, `note` only for players. No subject on the template keeps the standard one. Deleted, empty, or no BetterComms means the standard email goes and the response carries `template_note`; the auto-send on Confirm uses the same path.
- Screens: Selection rules > "Selection emails" card (`EmailTemplatesCard`, preview via `POST /selection-rules/email-templates/preview` with a made-up side); Admin > Comms > Templates shows Subject to every club and a selection variables panel; the Email dialog shows the template used or the fallback note.
- Proof: `verify_foreign_fixtures_and_selection_templates.py` (real Postgres, control fails every template check), `frontend/verification/verify_selection_email_templates_browser.mjs` (16 checks, 390px, exact PATCH and preview bodies).


## Our team on a fixture is a team of the squad (v9.116.0)

Gisborne: "our team" in Edit fixture was only a list of squads, but the fixture needs one of the squad's teams (the 2nd XI of MACs), which the squad is assigned to.

- A team is chosen per fixture in `fixtures.side_key` (a grade key), not in `grade_id`, because sync overwrites `grade_id` on every run. `SquadSides.resolve` prefers a valid `side_key`; a stale one (the squad no longer has that team) falls back to the grade.
- The form offers one option per team for a squad covering several, and one plain option for a one-team squad (which sends `side_key` null). Value is `squadId|teamKey`.
- Not done: last week's XI for a team is still found by grade, so a hand-made fixture with a picked team and no grade will not find a previous XI by grade. Past games with no pick are unchanged.
- Also: the Selection Whiteboard got the Show juniors switch (it always showed juniors before).
- Proof: `verify_fixture_side.py` (18 checks, control fails the team checks), `verify_fixture_side_browser.mjs` (10 checks, exact PATCH bodies, 390px), a juniors check in `verify_draft_table_browser.mjs`.


## Synced games on the wrong squad (v9.116.1)

Gisborne: a women's fixture ("Macedon Women 1st XI") showed the men's MacIntyre squad although the Womens Squad plays that grade, which skewed Availability and Selection.
- Cause: sync only set a fixture's squad when empty, by stored teams first and then by team name plus grade number, and an earlier guess stuck forever. Squads linked to one grade the old way were not consulted at all.
- Fix: sync asks the squad that plays the grade (stored or old link) and moves the fixture when its current squad does not play it. A squad picked by hand sets `fixtures.team_pinned` and is left alone.
- Existing wrong fixtures are tidied by the next Sync. A synced fixture someone had set by hand before 338 existed is not pinned and will move if its squad does not play its grade.
- Proof: `verify_fixture_side.py` F and G (control fails the move checks). `verify_shared_fixture_stats.py` (one check) and `verify_quick_sync.py` fail the same way on the previous commit.


## Squads board and squad PDF (v9.116.2)

Gisborne: names were cut off on the Squads cards, the squad list should fit one page (landscape, columns), and real squads should come before Unassigned and Not yet played.
- Card: name takes the row, roles and flags on a second line, add and remove float over the edge on hover (inline on touch).
- Order: squads first; `select.squads.poolsAt` ('end' default, 'start') puts the pools first. Manual drag ordering of squads was not built: a squad's Order is its XI number and drives selection tiers, so reordering it is a selection change, not a display one.
- PDF: `textDocs.writePdf` now takes page size and margin, and the new `downloadSheetPdf` places ops itself. The old flowing writer is unchanged in output (minutes suites pass).


## Audit History and the Maybe switch (v9.117.0)

Gisborne: a side-menu Audit History with a full trail of players moved between squads, up and down a batting order, made captain or keeper, and any other change in selection, availability and squads, with time, date and who; searchable, filterable, CSV. And an option to turn Maybe off, with one vocabulary (no In/Out) in the bulk bar.
- Table `audit_events` with plain ids (no foreign keys) and names as they were. One row per player per change, with a sentence for the list. Selection rows come out of `selection_audit.record` by diffing the before and after XI; batting-order moves use a longest-increasing-subsequence so only players who actually moved are reported. Squad rows come from the shared membership helpers, so every screen that moves players is covered. Availability rows come from the admin writers and the player's own link.
- Not recorded: drafts (autosave), fixture edits, ladder changes. Football's own selection routes do not write to it.
- Maybe off is per club (`availability_allow_maybe`), enforced on the server, and offered nowhere once off.
- Proof: `verify_audit_history.py` (51 checks incl. the Maybe refusals; control fails the trail checks), `verify_audit_history_browser.mjs` (24), `verify_availability_maybe_browser.mjs` (11).


## Two-day games: both weeks, everywhere (v9.117.3)

Applecross, 24 and 31 Oct: the Selection board header read "Sat 24 Oct" for a two-day game and a player unavailable in week 2 was offered as available. Availability was already stored per DATE (a two-day game contributes `played_on` and `end_on`), so the gap was upstream and downstream of the store.
- Upstream: `fixtures.sync_fixtures` never wrote `end_on` and `grassroots_scores_client.get_grade_fixtures` read only `matchSchedule[0]`. CA sends one entry per day, a week apart, in no reliable order, so a synced game could even be filed under its second week. `schedule_days(m)` now reads all entries; `played_at` is the earliest day, `end_at` the latest (None for one day), and a match stays upcoming while its LAST day is today or later. Sync writes `end_on` only when the feed gives a later second day; a one-day entry leaves a hand-typed end date alone. Existing fixtures pick up the second day on the next Sync press (the fixtures sync is not scheduled).
- Downstream: `services/fixture_days.py` is the one definition (`fixture_days`, `combine_status`). The pool, the overview and `selection_seed.unavailable_ids` read every day and take the least favourable answer, in the app's own order (unavailable, no response, maybe, available). The pool row carries `availability_days` ([{date, status}], two-day games only) so a card can say which week. The overview payload carries `end_on`.
- `upcoming_fixtures_by_date` now judges each day on its own: a started week 1 no longer drops week 2 (the game's `status` is true of day 1 and says nothing about day 2). Two-day entries carry `day1` and `day2`.
- Screens: Selection header shows both dates ("two days"); the quick editor (`TwoDayAvail` in `ui.jsx`) offers Both weeks plus a row per week and `pickAvail(status, which)` writes one date per week; the self-service page bridges the weeks of a game into one group (`groupByWeek`), draws a Both weeks card (`BothWeeks`, `twoDayPairs`) and tags each date "Week n of 2"; the matrix says Wk 1/2 and Wk 2/2. Answers are still one row per date; "Both weeks" is two writes, each rolled back on its own if it fails.
- Not changed: the Squads board still reads a squad's availability on a two-day game's first day (`squad_next_games` counts a game once); the overview lists a fixture only while `played_on` is today or later, so a two-day game drops off it once week 1 has passed; BetterIQ's stale-answer count reads week 1 only.
- Proof: `verify_two_day_availability.py` (real Postgres, 43 checks; control on the previous backend fails 17, among them Jack AVAILABLE, no second date, game filed under day 2, week 2 not offered once week 1 started), `verify_two_day_availability_browser.mjs` (42; control on the previous page fails 33, week 2 hidden behind "See more games"), `verify_two_day_selection_browser.mjs` (17; control fails the header, split line and editor checks). `verify_selection_next_round_draft.py` 47, `verify_selection_drop_in.py` 30, `verify_squad_next_game.py` 68, `verify_fixture_sync_reconcile.py` 37 still pass.


## Whiteboard: W1 and W2 on every card (v9.117.4)

Applecross: on the Whiteboard a player picked for a one-day team on the 24th looked available for the two-day 1st XI game too, because the card carried one status and he was away on the 31st. The Whiteboard loads one `GET /selection/{id}` per team and its shared pool took each player from the FIRST team's pool (`merged`), which for a day with a two-day game is a combined (worst of both weeks) status, so he could also read OUT in the pool while free for every one-day team.
- Frontend only. `weekByPlayer` collects `availability_days` from the pool of every team on the day whose fixture has `end_on` after `played_on`. `WeekChips` draws W1 and W2 on a card when `weekChipsNeeded(days)` (either week not AVAILABLE); free-both players carry none. Colour is the week's status; Unavailable is struck through; the tooltip names each week's date and answer.
- The shared pool shows TODAY: for a player with a week map the pool card's `availability` is W1's. A team slot keeps its own fixture's pool entry (a two-day team's is the combined status, so OUT there means a week is Unavailable). `warnPick(p, fid)` now judges the team they are going INTO and names the week (`unavailableWeeksText`).
- The two-day column header reads "Two-day · W1 date + W2 date"; a note under the title explains W1/W2 while the day has one.
- Not done: the second weekend's tab does not list the two-day game (tabs group by `played_on`), so on that day nothing shows W2 as "today". The single Selection board still uses its text line (`weekSplitLine`), not chips, and does not know a day's other games.
- Proof: `verify_two_day_whiteboard_browser.mjs` (21 checks; control on the previous build fails 11, including the pool marking him OUT), `verify_draft_table_browser.mjs` 105 still pass.


## Two-day games: the weekends are linked, no auto-removal (v9.117.5)

Applecross, Jack in OD4s on the 24th and away for week 2 of the 1st XI game: the 31 Oct Whiteboard tab showed only games STARTING that week, so nothing there said the 1st XI was already using anyone, and the pool was free to offer them for a one-day side. Selectors' rule: anyone picked in the top five (two-day) grades is busy for one-day sides in week 2. And: nobody is removed from a side for being unavailable.
- `fixture_days.SHARES_A_DAY_SQL` (bind `:ds` to `fixture_days(...)`) is "the other fixture is played on a day this game occupies": its `played_on`, or a later `end_on`. The pool's clash query, the other-draft marker (`in_draft_of`) and `set_selection`'s clash query all use it. A two-day game is never compatible with another (`selection_clash` rule 1), so it stays a clash; the usual call-up rule applies (a higher side may take a player from a lower one, a lower side may not take a player from a higher one).
- `selection_overview` lists a game while `end_on` is today or later, so a game under way stays on the board for week 2.
- Whiteboard: `selectionMeta.fixtureTabs(f)` puts a two-day game on the tab of each weekend; tabs are sorted by date. The column header reads "week 2 of 2, started <date>" on the second tab. The shared pool takes each player's answer for the OPEN weekend (`weekIdx`).
- Removed: the draft carry no longer drops unavailable players, at seed time or on `GET /draft` (`unavailable_ids`, `without_unavailable` deleted; `left_out` stays in the payload, always empty). This reverses rule 69's old clause. `verify_selection_next_round_draft.py` sections J, K, M now assert everyone is kept.
- Not done: a one-day side cannot be confirmed if a two-day pick on its date is only a DRAFT (drafts never block, only flag), by design.
- Proof: `verify_two_day_availability.py` 52 (control on the previous app code fails 8: no clash on week 2, a 409 not raised, the call-up not applied, the game dropped off the overview), `verify_two_day_whiteboard_browser.mjs` 28 (control fails 5: no week 2 tab, header, week 2 pool), `verify_draft_table_browser.mjs` 105, `verify_selection_next_round_draft.py` 46.


## Whiteboard: W1/W2 pills replaced by a quiet flag (v9.117.6)

First look at v9.117.4 on live data: almost every card carried grey W1 and W2 pills (nobody has answered week 2 yet, and the rule drew them for any week that was not AVAILABLE), names were cut short, and the pills read as buttons.
- `selectionMeta.weekFlagParts(days)` returns only the weeks that are UNAVAILABLE or MAYBE, and only when the two weeks differ (both away already reads OUT). NO_RESPONSE is never flagged. `WeekFlag` draws plain mono text, "W2 OUT" (red) or "W2 ?" (amber), no background, border or pointer cursor; it replaces the generic OUT tag where a weekend is the reason, with both weeks and their dates in the tooltip. The old `WeekChips` and `weekChipsNeeded` are gone.
- Header is "Two-day · 24 Oct + 31 Oct" and "Two-day · week 2 of 2, from 24 Oct" on the second tab.
- Proof: `verify_two_day_whiteboard_browser.mjs` 30 (control on the pill build fails 10), `verify_draft_table_browser.mjs` 105.


## Whiteboard: weekend flags in purple (v9.117.7)

The "W2 OUT" and "W2 ?" flags took the red and amber of the OUT tag and the Maybe dot, so a card edge saying "out today" and a flag saying "out in week 2" looked like one signal. `WeekFlag` now uses `WEEK_FLAG_COLOUR` (`var(--pb-chart-4)`, the theme's purple) for both, since it says WHICH weekend, not how bad. Proof: `verify_two_day_whiteboard_browser.mjs` 32 (control on the red build fails 2: the flag colour is the red token, and "W2 ?" is amber).


## Half available, and BetterSelect Settings (v9.118.0)

Applecross asked for the availability INDICATOR (the green or red dot and card edge, not the W2 text) to show a player who is free one weekend of a two-day game and away the other as "half available" in its own colour, one colour for week 1 and one for week 2, kept in a BetterSelect Settings screen with the other small switches to clear the screens.
- Two drawing-only statuses, `HALF_W1` ("only week 1 is a yes") and `HALF_W2`, live in `lib/availability.js` beside the four real ones. They are never stored, sent or used by a rule or filter: `halfStatus(days)` decides (one weekend plainly AVAILABLE and the other plainly UNAVAILABLE; a MAYBE or no answer is NOT half) and `viewStatus(p, days)` is what a dot or edge draws. Every card site that coloured by `p.availability` now draws `viewStatus` (`SelectionViews`, `SelectionMobile`, `AdminSelectionOverview`, the Whiteboard `PlayerCard`, with `weekByPlayer` so one-day teams on a two-day day are covered). Logic still reads `p.availability`.
- Colours: `selection_rules_config.half_colours` `{w1, w2}`, defaults `#a855f7` and `#06b6d4` (`services/selection_rules.half_colours`, `clean_colour` accepts only `#rrggbb`, stored lower case). Written through `PATCH /selection-rules/settings` (`half_colour_w1`, `half_colour_w2`; absent leaves, null or empty resets, a bad value is a 400); read by the screens through `GET /availability/config`. They reach cards as `--pb-half-w1` and `--pb-half-w2` (`useAvailabilityConfig.paintHalf`); `BetterSelectLayout` mounts `useHalfColours()` so they are set before the first card. No migration.
- Settings screen (`AdminSelectSettings.jsx`, `/admin/betterselect/settings`, Setup menu, `MANAGE_SELECTIONS`): the two colours, junior grades (the same device preference `select.juniors` the screens read), the Maybe answer (same write as the link panel). The original controls are NOT removed from the screens yet; Selection rules keeps age, side size, fees, training and emails. Candidates to move next: side size, show fees and training, the self-service link switches, the squad-covers-several-teams switch.
- Proof: `verify_half_colours.py` (real Postgres, 18; control on the previous backend fails 13), `verify_select_settings_browser.mjs` (31, desktop and 390px), `verify_two_day_whiteboard_browser.mjs` (37; control on the previous build fails 5), existing Whiteboard suite 105.


## Settings holds the pool controls; team default filters; Filters panel fixed (v9.119.0)

Applecross, from the Selection board: the Filters box looked broken, the "Played within" dropdown and "Show juniors" switch crowded the Availability screen and should live in Settings (with a "played any time" choice), and a team should be able to start on its own filters, written as rules (women's team on Gender = Women, 1st XI only the top two or three squads).
- Filters panel: it rendered IN FLOW inside the pool card's header, and the card is a fixed-height `useFitHeight` panel, so the player list collapsed to nothing and the panel spilled over the card border. `SelectionFilters` now draws it `fixed` at the spot it would have opened, `maxHeight` = the room below (it moves up in a short window, never taller than 620px), scrolling inside itself, closed by Escape or a click outside. Never `aria-hidden` the wrapper (it hides the dialog from screen readers and role queries).
- Controls moved: `RecencySelect` ("Played within") and `JuniorsToggle` are off the Selection board, Whiteboard, Availability, Fixtures and Overview. They are still used on Players and the Squads fill-in reach (those are different questions and stay). Junior grades stay the device preference `select.juniors` (`bs_pref:select.juniors`), now written only from Settings.
- Club windows: `selection_rules_config.played_years` `{selection, availability}`, defaults 3 and 0 (what the screens did before). 0 = any time, -1 = this season (Selection and Whiteboard only: the matrix has no season start, so Settings does not offer it there). Written through `PATCH /selection-rules/settings` (`played_years_selection`, `played_years_availability`, a 400 outside -1..50), read through `GET /availability/config`, which now also carries `team_defaults` and `squads` (the club's active squads in XI order). `useSelectConfig()` is the one reader on the frontend. Typing a name in search still ignores the window.
- Team rules: `selection_rules_config.team_defaults`, a list of `{id, team_ids, gender, squads, top_squads, played_years}`, written whole through the same PATCH (`team_defaults`; absent leaves, null or [] removes). `services/selection_rules.clean_team_defaults` is the one cleaner: a rule with no real team or nothing to start on is never stored. "Top N" is counted against the squads in XI order at read time (`teamDefaults.js`), so it follows a reorder. The Selection board applies the merged rules for `fixture.team_id` as a LAYER, not by writing the URL: the selector's own gender or squad pick wins, "Show everyone" (`ignoreDefaults`, reset per fixture) turns it off, and the banner always says what is applied. Applies to the Selection board only; the Whiteboard's pool is shared across teams and ignores team rules.
- Settings page: `AdminSelectSettings.jsx` gained Players listed and Team defaults. The rule editor keeps `_mode` (all, top, chosen) on screen only, since "Chosen" with nothing ticked yet looks like "All" in the data. Never put `toast` in the load effect's dependencies (it is a new object each render and a reload wiped the rule being written); use `toastRef`.
- Candidates still to move into Settings: side size, show fees and training notes, the self-service link switches.
- Proof: `verify_select_team_defaults.py` (real Postgres, 24; control on the previous backend fails 23), `verify_select_filters_browser.mjs` (34; the panel, the removed controls, the club window, every team-rule combination, 390px; control on the previous build shows the list shifted from y=483 to y=960), `verify_select_settings_browser.mjs` (65), `verify_two_day_whiteboard_browser.mjs` 37, `verify_draft_table_browser.mjs` 105, `verify_selection_lock_undo_browser.mjs` 37 (both updated to read the window and juniors from Settings). `verify_squads_pools_browser.mjs` fails the same 8 checks on the previous build and this one: not caused by this change.

## v9.120.0: the player's own page as a dashboard, and BetterSelect Fines

Asked for: modules on the page a player opens with the last 4 digits of their phone (their squad's ladder, fees owing, a small season overview), and a per-side "Fines" tracker: after a game a side runs a fines session and the money goes into a pot. It is switchable per side, shows how to pay (PayID, bank transfer) from setup, sits under BetterSelect, and shows on the player's private page.

Choices made with the club owner: the club picks the modules and their order (same set for every player); BetterSelect managers (`MANAGE_SELECTIONS`) enter fines; admins record payments (no "I've paid" flag from the player); fines come from a per-squad fine list AND free entry.

- Migration 341, `services/fines_ddl.py`: `organisations.player_dashboard_modules` (JSONB, NULL = never chosen = the old page plus Fines), and the raw-SQL tables `fine_settings` (one row per squad: enabled and the pay fields), `fine_types`, `fine_entries`, `fine_payments`. No ORM models for the fines tables; only the org column is mapped.
- `services/fines.py` owns the maths (`squad_totals`, `player_fines`, `parse_amount`). `routers/fines.py` is the admin side (`/fines/...`, behind `require_module("select")` and `MANAGE_SELECTIONS`). The balance is fined minus paid with voided rows left out, derived on every read. `fine_entries.amount` is the price at the time, so repricing a fine type rewrites nothing. Types are archived, rows are voided, nothing is deleted.
- `services/player_dashboard.py`: the catalogue, `served_modules`, `blocked_reason`, `season_overview` (reads `get_season_by_season` under the same grade scope as the public profile), `fees_owing` (reads `fees.member_financial_snapshot`, the member portal's own maths). `GET /public/availability/{token}/me/profile` now returns `modules` and the data for each; `GET .../me/ladder` is separate because it asks Cricket Australia (`ladders._compute_team_ladders` gained `only_team_ids` so only the player's squads are fetched).
- Fees needs the fees module AND `availability_require_pin`. The PIN is a mobile's last 4 digits and teammates know each other's, and with it off anyone with the link can open anyone's page, so fees fail closed. Ladder needs Show squad (it names the squad). `squad` stays served with Show squad off and says so, as the page always did.
- A player sees a squad's Fines block if Fines is on and they are in the squad or have been fined in it (a fill-in). Only their own rows and the squad's pot total are sent; no other player's name or id. The squad name shows on that block even with Show squad off: switching Fines on for a squad is a deliberate act.
- `merge_carry.CARRIED` and `_OWN_CLUB_TABLES` gained `fine_entries` and `fine_payments`.
- Frontend: `AdminFines.jsx` (route `/admin/betterselect/fines`, Club Life nav), the Player page chooser in `SelfServiceLinkPanel.jsx`, `MyPage` in `PublicAvailability.jsx` is one top-level component per module. `useToast()` is a new object per toast: `AdminFines` reads it through a ref, because a load keyed on it blanked the squad and wiped a half-typed How to pay form after every toast (found by the browser check).
- Proof: `verify_player_dashboard_and_fines.py` (real Postgres, 74; control on the previous commit fails 4 on absence without crashing), `verify_player_dashboard_fines_browser.mjs` (49; module order, one ladder request and none when unlisted, exact request bodies for a session, payment, void, type, settings; 390px). Existing `verify_player_page_browser.mjs` still passes on the legacy payload (no `modules`: the page falls back to the original four).

## v9.120.1: Fines dashboard, picked-side rows, session maximum, notes and PDF report

Asked for: add fines should default to whoever was selected in the team that week and pre-fill every row; a "maximum amount" with the ability to fine several people at once ("Fine all", "Max all"); a PDF report afterwards with the notes for each fine; and the page "more like a reporting dashboard" than one long scroll. Read as: the maximum is the most one player can be fined in one session (one date) in a squad; "Max" takes a player to it; the page is the Fines page.

- Migration 342, `services/fines_cap_ddl.py`: `fine_settings.max_per_session` (NULL = no limit), `fine_entries.note`.
- `GET /fines/squads/{id}/session?date=`: the players in `fixture_lineups` for the squad's fixtures in the Monday to Sunday week of `date` (a two-day game counts by `end_on` too), cancelled games left out, in batting order, plus what each is already fined on that date. No date opens on the squad's latest game with a side picked on or before today. A week with none returns empty lists, not an error.
- `add_entries` refuses a session that takes any player over the maximum, counting rows already on that date (voided ones free headroom) and quantity, in one pass so nothing is half written (422 naming up to three players). The screen also holds Save back; the server is the real gate.
- `GET /fines/squads/{id}/report?date_from=&date_to=`: summary per player, sessions with reason and note, payments. `owing_now` is the whole balance, never the range's, so a report cannot understate what is owed. Voided rows are left out. Capped at 5000 rows with `truncated`.
- Frontend: `AdminFines.jsx` is the shell (tiles, tabs; every panel stays mounted and only hidden, so a half-built session survives a tab change), `AddFinesSession.jsx` (`giveLines` never overwrites a filled line; Max lines are tracked with `isMax` so a second press replaces rather than stacks), `FinesOverview.jsx`, `FinesReport.jsx`, `lib/finesReport.js` (blocks for `textDocs.downloadPdf`), `finesUi.jsx`.
- Proof: `verify_player_dashboard_and_fines.py` (real Postgres, 104; control on the previous routes fails the 10 new-behaviour checks without crashing), `verify_player_dashboard_fines_browser.mjs` (90: tiles, tabs, prefilled rows, Fine ticked, Fine all, Max all, a second press, over the maximum, date change, no side picked, no maximum set, the exact request bodies, the report and a downloaded PDF, 390px on four tabs).

## v9.120.1.2: the player's My page as a dashboard

Asked for: the player's own page "a little more friendly rather than just a straight line of scrolling down the page, more like a reporting dashboard". (An earlier reading of this as the admin Fines screen was wrong; that screen's dashboard in v9.120.1 stays.)

- `PublicAvailability.jsx` `MyPage`: a row of `Tile`s from `dashboardTiles({ me, data, modules, ladder })` (next game, availability answered, ladder rank, runs, fines owing, fees owing, training), then the modules. A tile is left out when it has nothing true to say (no ladder row for the club, no fee record, no games), never shown as zero.
- The ladder is now fetched by `MyPage` (once, only when the module is listed) so the tile and the module share it; `LadderModule` takes the state as a prop.
- Layout: the container is `max-w-md` except on the My page tab, which is `md:max-w-5xl`; the tab switch stays `md:max-w-sm`. Modules use CSS columns (`md:columns-2 lg:columns-3`, `break-inside-avoid` on each `Section`), not a grid: the cards differ a lot in height and a grid leaves holes. The club's order runs down each column in turn. A phone is one column.
- Proof: `verify_player_dashboard_fines_browser.mjs` (104): tile ids and values, one column at 390px, more than one column and the tiles above the modules at 1280px, the Availability tab still a narrow column, no overflow at either width.

### Recency filter: last played MORE than N years ago (v9.120.5)
Asked for by North Perth (support email, October 2026): "a filter for how long since players last played a game, for example more than 1, 3 or 5 years vs the less than filter that exists at the moment". The filter that exists is `RecencySelect` ("Played <= N yrs") on the Players page and the squad lists.

- `RECENCY_OPTIONS` gains a group: "Last played > 1, 2, 3, 5 and 10 yrs ago", value `RECENCY_OVER` (1000) + N. One number still carries the choice, so no list changed its state shape; `playedWithinYears` hands a value above `RECENCY_OVER` to `playedOverYears`. The Selection board and Availability windows come from settings (0 to 10 and -1) and cannot reach that range. `RecencySelect` draws an option's `group` as an `<optgroup>`; ungrouped options stay loose, so the fill-in pool's own options are untouched. Default title is now "Filter by when players last played".
- Semantics. "Over N" is the exact complement of "within N" on the cutoff day: a game on the cutoff date is within, the day before is over. A player with no game is kept by "within" (as before) and left out of "over", because a new manual add has not lapsed; the existing Never played facet lists them. Inactive players stay out of the Players list unless Include inactive is on, so the lapsed list shows the ones still marked active until it is.
- Proof: `frontend/verification/verify_recency_lapsed_browser.mjs` (19 checks, Chromium, API stubbed, dates relative to today): the options and their grouping, each cutoff, the cutoff day on both sides, the old choices unchanged, Include inactive, 390px. The control (previous build) fails 9: the options do not exist, and the unchanged "within" checks pass in both.
- Not done: the Selection board and Availability screens still have only the within windows (their windows are club settings, not a dropdown).


## Two-day games: which weeks, one vocabulary, club week names (v9.122.2)

Reported (Oct 2026, Squads board): the quick-update window for a two-day fixture asked about one date ("Sat 24 Oct @ Bedford Morley 2nd XI") with the four one-day buttons. Asked for: both weeks, W1, W2 or not available; the whole club asked for both weeks (a one-day player still gives two-week availability); the same look on Squads, Selection, Whiteboard and Availability; two players both reading "W1 OUT" in different colours explained; "W1 Only" wording with a club-chosen name (A and B).

- Squads board: `services/squad_next_game._shape` carries `end_on` (the second date of a two-day next game, from the day-1 entry's `day2`; None otherwise). `AdminTeams.nextGameInfo` returns `endDate`; the column text says "Next game (2 days)" with both dates; `statusOf(id, date, endDate)` is `combineStatus` over both weeks (least favourable, same rule as `fixture_days.combine_status`); the card dot draws `halfStatus` and carries the shared `WeekFlag`. `pickAvail(status, which)` writes one request per date.
- Quick answers: `lib/availability.weekPatterns(names)` (Both weeks AA, W1 Only AU, W2 Only UA, Not available UU). `ui.TwoDayAvail` shows them above the three week rows (`data-week-pattern`), one `onPick(status, date)` per week, so callers need no new prop. The public page's `BothWeeks` card uses the same four plus a "Maybe for both weeks" button; `setBoth(pair, [s1, s2])`. A pattern is only an input: the store still holds one row per date.
- One vocabulary: `lib/availability.weekFlag(days, names)` is the only wording. Half available (free one week, away the other) reads "W2 ONLY" in that half's colour; otherwise the weeks that are away or unsure read "W1 OUT" (red) or "W2 ?" (amber); matching weeks or an unanswered week read nothing. `ui.WeekFlag` draws it (colour from the same status as the card's dot and edge). Used by the Squads board, Selection board (`SelectionViews`, `SelectionMobile`, replacing `weekSplitLine`) and the Whiteboard. The cause of the report: the Whiteboard coloured the text in the half colour but worded it "W1 OUT" for a player free in week 2, so it looked like two colours for one word. The Whiteboard's week-2 pool now reads "W1 ONLY" for a player away that weekend, no plain OUT tag.
- Week names: `selection_rules_config.week_names` ({w1, w2}, default W1/W2, no migration), `selection_rules.week_names/clean_week_name` (trim, collapse, drop control characters, 10 chars), written by `PATCH /selection-rules/settings` `week_name_w1/w2` (model_fields_set; null or blank clears), read by `/availability/config` (`useWeekNames`, `setWeekNames`; `applyWeekNames` also rewrites the HALF_W1/HALF_W2 labels) and by the public landing and `/me` (`week_names`, so the unauthenticated page needs no other call). Settings screen: Two-day games card, `data-week-name`.
- Everyone is asked: the public page already lists every club game for every player (`mine` is emphasis only), so a player in a one-day squad sees both weeks of a two-day game. Not changed: BetterComms "availability not set" (`comms_segments._avail_exists`) still counts any future answer, so a player who answered week 1 only is not in it.
- Proof: `verify_squad_next_game.py` (pure + matrix route with a two-day game; the control on the previous service fails the end_on checks), `verify_week_names.py` (16 checks on settings, config and public landing; control fails 14), `frontend/verification/verify_squads_two_day_browser.mjs` (38 checks, Chromium, API stubbed: the four answers write the exact requests, flags match dot colours, A/B names, legacy payload, 390px; control on the previous build fails the two-day header, half dot and quick-answer checks). `verify_two_day_availability_browser.mjs`, `verify_two_day_selection_browser.mjs`, `verify_two_day_whiteboard_browser.mjs` and `verify_select_settings_browser.mjs` were updated to the new wording.


## Fill from last week follows the grade (v9.123.1)

Reported by Gisborne (Oct 2026): the 3rd and 4th XI grades (07J, 09J) were linked to the wrong squads. After the links were corrected, "fill from last week" on both returned a mixed bag of players.
- Cause: `previous_xi` scoped last week by the fixture's squad (`team_id`). Re-linking a squad's teams moves only upcoming games (`assign_fixtures`), so last week's 07J and 09J games both still sat on one squad and the later one won for both.
- Fix: `previous_xi` reads the same GRADE first, by grade name across seasons (`SquadSides.grade_ids_by_key`), or the fixture's picked team (`side_key`) when its squad has it. Only when that grade has no saved XI does it fall back to the squad scope (same team of a multi-team squad), then the grade for a fixture with no squad. Never another club's game (`organisation_id` is in every query).
- Trade-off: a squad that plays in two grades (one-day and T20) now fills each from its own grade's last XI, not from whichever game was latest.
- Proof: `verify_previous_xi_grade.py` (real Postgres, 8 checks; control on the previous `routers/selection.py` fails the four grade checks), `verify_squad_sides.py` (48 pass). The squad suite needs `selection_lock_ddl` and `audit_ddl` applied first on a fresh database.

## Availability: shorter Squad filter, "Hasn't played" filter (v9.123.4)
Asked for (Oct 2026): the Squad facet on Availability listed every name in `all_squads` (appearance team names within the dormancy window, plus every `team_members` team, switched off or junior). Wanted: only active squads, no juniors when juniors are off, and a "hasn't played since" filter.
- `GET /availability/matrix` adds `squad_meta` (`{name: {active, junior}}`, `_squad_meta`). Active is the team's `is_active` (an appearance-only name is active). Junior reads the squad's own grade names first (`SquadSides.grade_names`), else its own name, through `grade_labels.categories_for_name`, so a squad called "Cubs" on a junior grade is junior; it fails open. `all_squads` and every existing field are unchanged.
- The screen (`AdminAvailability.jsx`) trims the facet: a squad is offered only if a player in the SHOWN roster (Current squad or All) belongs to it, it is not switched off, and it is not junior unless the device's `select.juniors` is on. A matrix without `squad_meta` (old server) lists every name. A squad already picked in the URL stays as a removable chip even if it is no longer offered.
- "Hasn't played" is the lapsed half of the shared recency options (`RECENCY_OVER + N`, rule 98), kept in its own device preference `avail.lapsed`, beside and never replacing the club's played-within window (Settings). It offers only N below the played-within window and, on Current squad, below `dormancy_months / 12`, so it never offers a choice that can only answer nobody. A stored value no longer offered is treated as off. Never-played players are not lapsed.
- Proof: `backend/verification/verify_availability_squad_meta.py` (real Postgres, 10 checks; control on the previous `routers/availability.py` fails 9), `frontend/verification/verify_availability_list_filters_browser.mjs` (Chromium, API stubbed, 22 checks incl. 390px; control on the previous screen fails 10), `verify_squad_next_game.py` (77, unchanged).

## Marking a dormant player "no longer dormant" (v9.123.5, migration 348)
Asked for (Oct 2026): a long-absent player coming back should show in availability and selection in the weeks before their first game, instead of staying hidden as dormant until a game is recorded.
- Storage: `players.dormancy_cleared_on` (DATE, `services/dormancy_ddl.py`, shared by migration 348 and the lifespan). NULL for everyone until a club uses it. Carried on a merge (`merge_profile.FIELDS`).
- Rule, one place: `services/dormancy.py`. The cleared date counts as a last-active date for the dormancy test only: `is_dormant(last, cleared, cutoff)` is `max(last, cleared) < cutoff`, and still needs a real `last_played` (no game, never dormant). Derived on read and self-expiring: a clear never followed by a game lapses after `dormancy_months` from that day. Chosen over a permanent flag so a forgotten tick cannot leave someone listed for ever, and over rewriting `last_played`, which records, badges and the "Hasn't played" filter read as fact.
- Readers: `availability.dormant_player_ids` (nets roster and the self-service name list), the matrix `_player_entry`, and `selection_pool.assemble_selection`. All three send `dormancy_cleared_on` beside the unchanged `last_played`; `club_admin.list_players` sends it too for the Squads board and the Players list. Not changed: the squad-suggestion windows built from appearance history in `teams.py` and `squads_map`, which are about which team a player appeared for.
- Write: `PUT /availability/players/{id}/dormancy` `{active}` (`SELECT_AVAILABILITY`, `SELECT_SQUADS` or `MANAGE_SELECTIONS`), club-scoped, audited as `dormancy_cleared` / `dormancy_restored` (area availability). `active:false` clears the day.
- Screens: `ui.recencyOf(p)` is the later of `last_played` and `dormancy_cleared_on` (null when the player has no game) and is what the dormancy pools, fill-in reach and the played-within windows read (Squads board, Selection board, Whiteboard, Players list, Availability). The real `last_played` still drives badges, titles and the "Hasn't played" filter. Buttons: Availability dormant rows ("Not dormant", and "returning" with undo), Squads board dormant cards.
- Manual `status = 'inactive'` is a separate decision and is not touched.
- Proof: `backend/verification/verify_player_dormancy_cleared.py` (real Postgres, 21 checks; control with the previous availability router and selection pool fails 14), `frontend/verification/verify_dormancy_cleared_browser.mjs` (Chromium, API stubbed with state, 19 checks incl. the request on the wire and 390px; control on the previous screens fails the button and tag checks), `audit_route_access.py` passes.

## Active only filter on Admin > Players (v9.123.6)
Asked for (Oct 2026) on the Core Players list (`pages/admin/AdminPlayers.jsx`, a 1,669-name club): an active filter.
- "Active" is the one current definition: not `status = 'inactive'` and not dormant (`services/dormancy.is_dormant`, the club's window, "no longer dormant" marks honoured). `club_admin.list_players` now sends `is_current` and `is_dormant` per player; the screen only reads `is_current` (a payload without it filters nothing).
- A toggle beside the All/Local/Overseas/Hidden scope, not a fifth scope, so it combines with them. Device preference `players.activeOnly`. Text search ignores it, like the BetterSelect recency window (rule 59), so a former player is always findable by name.
- Proof: `verify_player_dormancy_cleared.py` (now 26 checks, 5 on `list_players`; control on the previous `club_admin.py` fails those 5), `frontend/verification/verify_players_active_filter_browser.mjs` (Chromium, 13 checks incl. 390px).

## Pool order: an answer beats form (v9.124.9)
Asked for (Oct 2026): on Selection > Pool, put the players who have answered above those who have not put in availability.
- Within each rank bucket the sort used form score first and availability second, so a silent player with a higher score sat above an Available or Maybe one. The order is now bucket, availability (Available, Maybe, no response, Unavailable), form score, name. Server: `selection_pool.pool_sort_key`; browser: `cmp` in `AdminSelection.jsx`. The Whiteboard pool already sorted availability first.
- Proof: `verify_selection_open_pool.py` (now 30 checks, section B2 drives `pool_sort_key`; control on the previous order fails the same-bucket check).

## Overview follows squad order, not kick-off (v9.127.1)
Asked for (Oct 2026): the Selection list should follow the Fixtures order and the squads order. A club with 12:00 OD sides and a 12:30 1st XI saw the OD sides first.
- `selection_overview` sorted by date, start time, then team rank, so kick-off beat the squad's place. It now sorts date, team rank (ranked first), name with numbers read as numbers, start time, id. The Fixtures page already ranked before start time. The screen keeps the server's order and only groups by day.
- Proof: `verify_squad_sides.py` section C (48 checks on real Postgres) now expects the 1pm 1st XI above the 9am 2nd XI; control on the previous `selection.py` fails that one check.

## Pool order: "W2 only" above no answer (v9.128.5.1)
Asked for (Oct 2026): players who are available for the second weekend only should go above those who have not put in availability on Selection > Pool.
- The pool row's `availability` is the combined, least favourable answer, so a W2-only player read UNAVAILABLE and sorted last. The sort now treats `availability_days` of unavailable then available as rank 1.5 (after Maybe, before no answer), the same rank `lib/availability` gives HALF_W2. Server: `selection_pool.pool_sort_key` / `_is_w2_only`; browser: `selectionMeta.poolAvailRank` used by `cmp`. Ordering only (rule 95): `availability`, filters, rules, drop-in and open-pick logic are unchanged. W1-only is deliberately not lifted.
- Proof: `verify_selection_open_pool.py` (31 checks; control without the half rank fails the W2 check).

## Availability: gender and competition filters, one-tap leave out (v9.128.7)
Asked for (Oct 2026): a gender filter on Availability, and an easier way to filter out the Veterans, perhaps by competition based on the current competitions. "Venetians" in the request was read as the Veterans.
- Server (`routers/availability.py`): `_player_entry` adds `gender` and `competitions`; the matrix adds `competitions`. `_current_competitions` takes the competition of every upcoming fixture's grade (else its squad's grade) through `club_grade_competitions`, so a competition with no game coming up is not offered. A squad is in a competition when any grade of its teams is; a squad name read off appearance history resolves by the grade of that name. Nothing is stored.
- Screen (`AdminAvailability.jsx`): Gender (Men, Women, Not set), Competition and Leave out facets in the shared Filters panel, plus a visible Leave out row of chips when there are two or more competitions. Leave out hides a player only when all their competitions are left out, so a Veteran who also plays Saturdays stays. A player whose squad is in no grouped competition stays too. Gender shows once anyone on the roster has one recorded.
- Proof: `verify_availability_competition_gender.py` (12 checks on real Postgres; control on the previous `availability.py` fails 10, the two that pass are the paired "absent" checks) and `verify_availability_competition_gender_browser.mjs` (29 checks, 390px overflow, older-server matrix; control on the previous screen fails on the missing facets).

## Availability: frozen date row (v9.128.7.1)
Asked for (Oct 2026): keep the top row with the dates visible, like a frozen pane, as on the whiteboard.
- The header cells were already `sticky top-0`, but the card around the table was `overflow-auto` with no height. A box with `overflow` becomes the sticky container, and with no height it never scrolls, so the PAGE scrolled and the header had nothing to stick to. Fix in `AdminAvailability.jsx`: the card gets `useFitHeight({ enabled: !isPhone && loaded, bottom: 20 })`, the same measured height the whiteboard board uses, so it scrolls inside itself. Below `lg` it is left as it was (`data-fit="off"`).
- The hook is called above the loading and empty-screen early returns and `enabled` waits for the card to exist, so the first measure is not taken against the spinner.
- Proof: `verify_availability_frozen_header_browser.mjs` (34 checks at 1440x900, 1280x720, 1440x600, a resize, and 390px). Control with the fitted height removed fails 16: the page scrolls 1200px and the date row ends at -925px.

## Player page as one dashboard (v9.128.8)

Asked for: clean up the player page so a player does not need to go elsewhere. Their photo, the season as a dashboard, availability answered on the same screen, and a link into their Fantasy (team, deadlines, scores).

Read as: the page behind `/avail/:token`, which had an Availability tab and a separate My page tab, no photo, and a four-figure season block.

What changed:
- One screen, tabs removed. `PlayerHero` (photo or initials, shirt number, squads, public profile link), tiles, the answer editor extracted from the old tab into `AvailabilityEditor`, then the club's modules. Helpers moved to `frontend/src/pages/playerhome/`.
- `availability` left the module catalogue, `DEFAULT_MODULES` and the admin list. A stored key is dropped on read.
- `season_overview` keeps its flat keys and adds batting, bowling and fielding panels; `recent_form` adds the last five innings and spells (club games, all grades, said on the card).
- New `fantasy` module with the privacy rules in guide rule 97a. Matched by exact email; no picks ever.
- `/me` and `/me/profile` both carry `player` with `photo_url`, `shirt_number` and `profile_path` (null for a profile the club switched off).

Not done, on purpose: a seamless sign in to Fantasy from this page (the PIN here is weaker than the fantasy login), and linking a fantasy manager to a player by stored id instead of email. Season stayed a club choice; only Fantasy was added to the default list.

Checks: `backend/verification/verify_player_page_dashboard.py` (50; the control on the previous commit fails 36), browser twin `frontend/verification/verify_player_page_dashboard_browser.mjs` (39). Five older browser scripts were updated for the removed tabs.

## Player page: sections and fees paid (v9.128.9)

Asked for: streamline the page, add a record of fees paid, and let sections be minimised and maximised, grouped as a Selection section (availability, squad, selected side, training and so on), an admin section (fees, fines), voting, stats and so on.

What changed:
- Five sections in a fixed order (Selection, Club admin, Voting, Stats, Fantasy), each with a header summary that stays visible when closed, a chevron, and Collapse all / Expand all. Closed state is remembered in `localStorage` and every access is guarded. Hidden, not unmounted.
- Streamlined: the tile row and the vote banner were removed, because the headers now say the same things once. Fantasy took the club's own name for the game as its section title.
- `fees_owing` gained `payments` through `fees_paid`. A payment with a zero amount is not listed. Notes and bank references stay out.
- `Section` became context-aware so existing module components draw as plain blocks inside a section without edits.

Checks: `verify_player_page_dashboard.py` (58, section H is fees paid), `verify_player_page_dashboard_browser.mjs` (sections, minimise and remember, blocked localStorage, fees paid list). `verify_player_dashboard_fines_browser.mjs` was reworked from tiles and banner to section summaries.



## Pool order: half-available players lead (v9.128.8.1)
Asked for (Oct 2026): players free one week of a two-week game ("the Bs") should be at the top of the Selection pool because they are nearly conditional and need dealing with first. Supersedes the rank-1.5 lift of v9.128.5.1 for the players it covers.
- Server: each pool row carries `half_open` (`selection_pool._is_half` on `availability_days`, either way round, and the fixture has a date, `gender_ok`, not manually inactive, not in this XI, not named in another XI or other side's draft). `pool_sort_key` puts `not half_open` first, then the old bucket, availability, score, name. Browser: `selectionMeta.poolRank` subtracts 10000 from the bucket when `half_open`, so squad order holds inside the group. Ordering only (rule 95): `availability`, filters, rules and `autofill_eligible` are untouched. The half-available players left out (in an XI, inactive) still get the rank-1.5 W2-only placement.
- Proof: `verify_selection_open_pool.py` (39 checks; section F drives a real two-day fixture; control on the previous service fails 5).

## Squads board: "Order: by availability" leads with half-available players (v9.128.8.2)
Reported (Oct 2026): players out one week of a two-week game ("W1 out", "W2 out") were still not at the top when sorting by availability. The Selection pool lift (v9.128.8.1) never touched the Squads board's own sort, which ranked on the combined (least favourable) answer, so a half-available player read Unavailable and sat last.
- `AdminTeams.SquadColumn` sort: when the squad's next game is two-day, `halfStatus` of the two weekly answers puts the player first; the rest keep `statusOf` rank, then name. Ordering only: counts, filters and the card colour logic are unchanged. Dan-style players (away one week, no answer the other) are not half-available and are not lifted. The phone Add players sheet's search sort also leads with `half_open`.
- Proof: `frontend/verification/verify_squads_two_day_browser.mjs` (40 checks; control on the previous `AdminTeams.jsx` fails the two ordering checks with Alice and Fay last).

## One availability sort for every screen (v9.128.9.1)
Reported (Oct 2026): half-available players still not at the top on the Selection Whiteboard, and "it should sort the same way across all screens where availability is shown and filtered by". Each screen had grown its own comparator (Selection board `cmp`, phone search, Whiteboard pool on `availability` of the OPEN weekend, Squads board on `statusOf`), so each lifted the players separately and the Whiteboard never did.
- `lib/availability.availSortRank(status, days)`: `halfStatus(days)` (free one weekend, away the other, either way) is -1, otherwise `availRank(status)`. Used by `AdminSelection.cmp`, `SelectionMobile` search, the Whiteboard pool (`weekByPlayer` days, since its `availability` is the open weekend) and the Squads board column (`statusOf` + the two weekly answers). Server mirror: `selection_pool.pool_sort_key` (`_is_half` -> -1). The Selection board's `half_open` still leads across buckets for players who are open to pick. Replaced the rank-1.5 W2-only lift (`poolAvailRank`, `_is_w2_only`) of v9.128.5.1, which only covered one direction.
- Audited and left alone: the Availability matrix and Players list (sort by name), BetterIQ's `iq_selection` candidate order (auto-pick logic, not a display sort), and every filter (they read the combined answer; the rules and counts do too).
- Proof: `verify_selection_open_pool.py` (39 checks), `verify_two_day_whiteboard_browser.mjs` (39; control on the previous Whiteboard fails the two pool-order checks, half-available player last), `verify_squads_two_day_browser.mjs` (40), `verify_two_day_selection_browser.mjs` (19, a regression guard), `verify_draft_table_browser.mjs` (105; its "Filters panel has a Gender group" check flakes about half the runs on the previous build as well). `verify_squads_pools_browser.mjs` fails on the previous build too (stale dates), unrelated.

## Player Page button on the club site (v9.128.10)

Asked for: reach the player page from the club's main dashboard, next to the Admin button (which did not show in portrait), called something like "Player Page".

Found: the navbar's Admin link was `hidden sm:inline-flex` and the mobile menu had no Admin entry, so a portrait phone could not reach it at all.

What changed: `player_page_path` on the public club payload (gated as in guide rule 97b); `PLAYER PAGE` beside Admin on wide screens, an icon in the phone bar, and Player Page and Admin buttons at the top of the mobile menu; a "Club website button" switch (migration 355, default on) in the self-service link panel.

Decision worth knowing: the availability link was designed to be low-trust and pinned in a group chat, and the roster behind it is already public through player profiles, so a public button adds no new secret. The PIN (last four of a mobile, five tries then a lockout) stays the guard. Clubs that do not want it public flip the switch.

Checks: `verify_player_page_dashboard.py` (69; section I, control fails 5), `frontend/verification/verify_player_page_nav_browser.mjs` (23; 360 and 390px, hidden and signed-in cases).

## Availability dates fold by default (v9.128.11)

Reported (Oct 2026, Applecross): a Saturday with ten fixtures made the player scroll past every game to reach the answer buttons. Asked for: show just the date and the buttons, with the fixtures on an expand.

Done: `DateCard` shows the day and the answer buttons, with a "Show N games" toggle and the fixture list in a hidden panel under the buttons. The answer saves with the games still folded. Checks: `verify_public_availability_layout_browser.mjs` (47, including the folded default, an answer while folded, and that the buttons do not move on open); `verify_two_day_availability_browser.mjs` waited on a fixture row and now waits on the date card.

## Update details and closed-by-default sections (v9.128.13)

Asked for: an "Update details" button on the player dashboard that opens a pop-up where a player enters new email, phone number, address and so on, saved down; and everything collapsed to start.

Found: players had email, phone and date of birth but nowhere to keep an address or an emergency contact, so six columns were added (migration 356). Nothing public reads them.

Judgement calls worth knowing:
- The signed-in page is protected by four digits, which teammates often know, so editing is a bigger risk than answering availability. Hence: PIN must be on, current PIN re-asked on each save through the same lockout as signing in, a write throttle, and an audit entry that keeps the old values. A change of mobile changes the PIN and the modal says so.
- Not done: emailing the OLD address when an email is changed (the comms provider rules say a console send is not a send, and no live notice path exists on this page); date of birth stays admin only.
- The fee record keeps its own email and mobile and is read first by billing. It follows the player only where it mirrored the old value.

Sections now start closed. A returning player's choices persist in `bs.playerpage.open`.

Checks: `verify_player_page_dashboard.py` (113; section J is the details route, control fails 41 without crashing), `verify_player_page_dashboard_browser.mjs` (93; the modal, closed-by-default, remembered choices). Eight older browser scripts now seed the sections open before reading inside them.


## Squad team picker left out a newly synced grade (v9.128.14)

Asked for: Applecross had a new team (OD6 Black 2), a squad for it and its fixtures synced, but "+ Add a team to this squad" did not list it.

Found: `GET /teams/grade-options` returned grades from only the latest two seasons that have grades, ordered by year with a missing year last. A grade whose season sat third or later, or had no year, never reached the picker. The frontend only hides grades already in the squad, so nothing else was involved.

Fix: the same two newest seasons, plus any season that holds a grade an upcoming or in-progress fixture of the club is in. Seasons with no fixtures coming up stay out, so the list does not grow with every old season.

Check: `verify_grade_options_live_seasons.py` (6 checks; the control fails the two "live season" checks and keeps passing the two "left out" ones).

## Two teams of one club in one grade (v9.129.1)

Asked for: Applecross' 8th XI and 10th XI both play One Day Grade 6 Black, and both teams' fixtures landed on one squad. Not wanted: sharing a squad, or re-linking fixtures every round.

Found: a fixture is put on a squad by its grade (`SquadSides.squad_for_grade`), and a grade belongs to one squad, so two teams in one grade cannot be told apart by grade. The earlier "grade missing from the picker" fix (v9.128.14) was not this problem: the grade was listed, as "(now in Applecross 8th XI)".

Fix: `SquadSides.squad_for_team_name(grade_id, our_team_name)`. Cricket Australia names our own side on every fixture ("Applecross 10th XI"). When that name states an XI number, the grade's own squad does not carry it, and exactly one other ACTIVE squad does (`SquadInfo.ranks`), the fixture goes to that squad. Used by `sync_fixtures` and by `assign_fixtures`, which skips a fixture another squad owns by name. No migration. A hand pick (`team_pinned`) still wins.

Needs from the club: the second squad's order (`teams.sequence`) is its XI number.

Not done: a game between two of the club's own teams (Round 3, 8th XI v 10th XI) is ONE fixture, filed under the home team's squad. The away team's squad has no fixture for that day.

Check: `verify_shared_grade_squads.py` (14 checks; the control fails the four that move the 10th XI's game). `verify_squad_sides.py` (48) and `verify_fixture_side.py` (25) unchanged.


## A squad's own name tells two teams in one grade apart (v9.129.3)

Asked for: after v9.129.1 and a fixtures sync, Applecross' OD6 Black 2 squad still got none of its games. Clubs with two teams in one grade, each its own squad, need this to work.

Found: v9.129.1 only answered when CA's name for our team states an XI number ("Applecross 10th XI"). A squad called "OD6 Black 2" has no number anywhere, and its guessed order is the unranked 50, so `squad_for_team_name` returned None and the grade's squad kept every game. The v9.129.1 check even listed "Applecross OD6 Black" as a name left to the grade.

Fix: `squad_for_team_name` first compares the fixture's team name with each active squad's `name` and `short_name`, both read through `team_name_key` (lowercase, punctuation flat, the club's own name taken off the FRONT only, so "Applecross Women OD6 Black 2" never reads as "OD6 Black 2"). It answers when the grade's own squad does not fit the name and exactly one active squad does. The XI-number rule stays as the second step. `assign_fixtures` now scans every upcoming unpinned synced game, so a squad with no teams picks up its named games, and `create_team` / `update_team` call it when a name, short name, order or active flag is saved. No migration.

If CA spells the team differently from the squad ("Applecross OD6 Black (2)"), put CA's wording in the squad's short name.

Check: `verify_shared_grade_squads.py` (27 checks; the control against the previous code fails 8: sync, second sync, assign, saving a squad and the name rule itself). `verify_squad_sides.py` (48), `verify_fixture_side.py` (25), `verify_multi_squad.py` (44), `verify_squad_next_game.py` (77) unchanged.

## Squads board label for a squad found by team name (v9.129.3.1)

Asked for: after v9.129.3 the OD6 Black 2 squad had its games (sync matched 11), but its column header still said "No grade linked".

Fix: `GET /teams` carries `matched_grades` (`_matched_grades`): the grade names of the squad's upcoming, non-cancelled games, only for a squad with no grade or teams of its own. The header shows them with "by team name" and keeps the amber "No grade linked" only when a squad has neither. The squad is deliberately not linked to the grade: a grade belongs to one squad, so linking would take it from the 8th XI.

Check: `verify_shared_grade_squads.py` section E (29 checks; the control without the field fails both E checks).

## Whiteboard: changing a locked side (v9.129.7)

Asked for: on the Selection Whiteboard a locked side was hard to move players in and out of. The board ignored the lock, so a drag appeared to work and the autosave was then refused (409 `locked`) and the column showed "Not saving".

Fix: the whiteboard knows each column's `locked` (from `data.fixture.locked`; a locked side shows its confirmed XI and ignores any draft, as the board does). Every edit (drop, remove, swap, tap from the pool, captain, keeper) goes through `guarded(fids, apply)`: if a side involved is locked it asks `window.confirm("<team> is locked. Are you sure you want to change it?")`, applies the change, then sends the existing `POST /selection/{id}/unlock` (audited as `unlocked`) and only then lets autosave run. Autosave skips a locked column. A failed unlock reloads the column. A 409 `locked` on a draft save (locked by someone else since load) re-marks the column locked and keeps the change on the board; the next edit asks. Confirm still locks (`lock: true`). No backend change.

Not done: an unlocked side that ends up unchanged (a move undone) stays unlocked until it is confirmed or locked from the board.

Check: `frontend/verification/verify_whiteboard_locked_browser.mjs` (33 checks; the control on the previous build fails 18 of them: no prompt, the draft goes to a locked side and is refused). `verify_draft_table_browser.mjs` and `verify_two_day_whiteboard_browser.mjs` still pass.

## Selected in the date header, tidier Selection and Stats (v9.129.5)

Asked for (Oct 2026, from an Applecross screenshot of five date cards and a long two-day card): when selected in a team, put it in the header bar; show the page's information more concisely; stats a little cleaner.

Done: the date a locked side is on carries a Selected chip and one summary line (`fixture_id` added to the selected payload); the two-day card became one row; Squad, Selected and Training became one block of short rows; the season panels dropped their per-figure boxes. The team name in the chip is kept in the club's own case.

Checks: the dashboard browser script (110) and backend section K; the two-day script's summary wording changed with the new compact status line.

## Availability and Selection split, selection in the header, season rankings (v9.129.6)

Asked for: availability and selection should be two different things, with selection up in the header card once selected; then season rankings for runs, wickets, catches and so on.

Done: a separate Availability section; the Selection section keeps squad, training, ladder and the list of sides; the header card shows up to two locked sides. Rankings are a lazy route fed by the club's own leaderboards, with a two minute cache; a figure the player has nothing on is omitted.

Not done, on purpose: rankings for averages, strike rate or economy (they need minimums, and the club's qualification setting would have to be applied), and a rank for a past season. "And so on" can add fifties or sixes by adding a row to `RANK_KINDS` and a label on the page.

Checks: backend 129 (section L, control fails 12 without crashing), browser 124.

## Both teams show when two of your own sides play each other (v9.129.17)

Reported (Oct 2026, Applecross): next Saturday, One Day Grade 6 Black, only one of the Applecross teams showed. They were playing each other.

Cause: Cricket Australia lists that game once, with the club's owning organisation id on both teams. `sync_fixtures` wrote one `fixtures` row per match from the home side (`fixture_side` answers "home" when both are ours), so the away team (the 8th XI, say) had no fixture to pick an XI for, take availability against or collect votes on. The public Fixtures page was never affected: it lists matches, one row with both names. The comment already in sync about the 8th and 10th XI sharing OD6 Black covered which squad a fixture lands on, not this.

Done: `club_match.fixture_is_in_house` (both owning organisation ids present and both ours; names alone never count, as the North Beach and North Perth mix-up showed). `routers/fixtures._derive_all_sides` gives `[("HOME", away name), ("AWAY", home name)]` for such a game and one pair for every other. Sync keeps one row per side on the SAME `playhq_id` (the match GUID every other reader uses), found by `(playhq_id, home_away)` for an in-house game and by `playhq_id` alone otherwise. `fixtures_reconcile.reconcile` takes an optional `derive_all_sides` so each side re-keys onto its own side of a re-issued game, and a twin is only a row for the same side. A club that synced before the fix keeps its HOME row (same id, same picked XI) and gets the AWAY row on the next Sync press; no migration. `services/lineups.match_lineups` reads `isHome` first, flags every side the club owns `is_club` (one `is_ours` still), resolves both sides' players, and takes `home_away` to choose which side `is_ours` is; `our_lineup_players` and the votes call pass the fixture's `home_away`, so a vote on the away fixture reads the away team's Play.Cricket list. `LineupsPage` uses `is_club ?? is_ours` for the "OUR SIDE" tag and the profile links.

Not done: `iq_review.list_recent_games` joins `fixtures` to `games` on `playhq_id` with `LIMIT 1`, so for an in-house game that has been played it names whichever of the two teams comes first. The played game is one shared `games` row, so there is no single right answer. BetterIQ's opposition lineup for an in-house fixture was not looked at (a club does not scout itself). A vote whose source is the synced scorecard (`votes.eligible_players`) lists every club player in the game, so once an in-house game is played both fixtures offer both teams' players; the BetterSelect XI and Play.Cricket sources are per side. Splitting the scorecard source by side needs the scorecard's own team roster, which the stored per-game tables do not keep.

Checks: `verify_same_club_fixture.py` (35; control on the previous code fails 17 without crashing: one row, no AWAY side, no re-key of the second side, the home XI unlinked), `verify_in_house_lineup_browser.mjs` (10; control build of the previous page fails the two in-house checks). Existing fixture, squad, selection and lineup suites unchanged (`verify_fixture_sync_reconcile` 37, `verify_shared_grade_squads` 29, `verify_fixture_side` 25, `verify_foreign_fixtures_and_selection_templates` 42, `verify_two_day_availability` 52, `verify_squad_sides` 48, `verify_multi_squad` 44, `verify_squad_next_game` 77, `verify_iq_opponent_lineup` 60). Harness trap met on the way: `verify_selection_same_day.build_schema` leaves out `selection_drafts`, which `fixtures_with_work` reads, so a suite that runs reconcile loads `selection_draft_ddl` itself; and `find_stale` only judges a grade whose list CA was read for, so a stub that returns an empty listing never re-keys anything.

## v9.129.29: the player page's login says who you are logging in as

Clubs reported "my mobile does not work" on the player page. The cause was nearly always the wrong person picked (a wrong tap in the name list, or a `?player=<id>` link from a vote reminder that had someone else picked) with the player typing their own last 4 against it. The server's refusal was already correct; the screen never made the picked name loud enough.

`PublicAvailability.jsx`: the PIN step opens with `SigningInAs` (module level, `[data-signing-in-as]`, name in `[data-signing-in-name]` at 30px, `[data-not-you]` button), the label reads "last 4 digits of {name}'s mobile", the submit button reads "Log in as {name}", and any error adds "You are logging in as {name}. If that is not you, pick your own name." The server's own message is kept above it. The name step has a "Who are you?" heading. `PlayerHero` reads "Signed in as {name}. Not you?". The no-mobile case still names the person.

Not changed: `PublicVoting.jsx` has its own PIN step with the same wording ("Last 4 digits of your mobile") and the same trap. Voting links arrive with `?player=` from reminders, so it is the likelier place for the same mistake; it was left alone because the request was about the player page.

Check: `verify_player_login_identity_browser.mjs` (14; control build of the previous page fails at the first check without crashing). `verify_vote_my_page_link_browser.mjs` updated for the new button and label (21).

## v9.129.30: the shared player page link never carries a player

Reported: every time the player dashboard link was shared, people had to tap "This isn't me". The only ways the page picks a name before a person does are a signed `bs_avail` cookie (per browser, so not on a recipient's own device) and `?player=<id>`, which `public_votes.my_page` and the vote reminder links add. An admin who arrived by one of those and copied the address bar shared their own name. The Self-service link panel and the club site button already give the plain `/avail/<token>`.

`PublicAvailability.jsx` reads `player` once into a ref, then strips `player` and `tab` from the URL with `setSearchParams(..., { replace: true })`; other parameters are kept. The autopick still works for the first visit. Panel copy says to share from the panel. Links already pasted into chats with `?player=` still pick that player for whoever opens them; there is no way to tell them from a real reminder, and the PIN step now names the person loudly (v9.129.29).

Check: `verify_player_login_identity_browser.mjs` (21; section "The link people share").

### v9.129.35: Selection Whiteboard sideways scroll and team arrows

Reported: people on iPad and phones struggled to scroll the Whiteboard sideways. The board already had `overflow-x-auto`, but the global scrollbar is 6px, which is hard to grab and hides on touch devices.

`.pb-hscroll` (`styles/theme.css`) gives the board a 16px webkit scrollbar with a visible track. Firefox falls back to `scrollbar-width: auto` under `@supports not selector(::-webkit-scrollbar)`, since Chrome ignores the webkit rules once a standard scrollbar property is set. `Board` in `AdminSelectionDraftTable.jsx` adds a Previous and Next team pair above the scroller. A step goes to the next team whose left edge is past the current scroll position, measured from the DOM at click time (the pool is `sticky left-0`, so a team lines up at its offset minus the pool width and the 10px gap), clamping at the ends. The pair shows only while `scrollLeft` or the overflow says there is somewhere to go.

The screen still shows the "needs a wider screen" note under 1024px (`isPhone`), so an iPad held upright does not get the board. That was left as it was.

Check: `verify_whiteboard_scroll_arrows_browser.mjs` (15). Headless Chromium hides scrollbars by default, so it launches with `ignoreDefaultArgs: ['--hide-scrollbars']` to measure the bar. The Selection board Gender filter check in `verify_draft_table_browser.mjs` fails with and without this change.

### v9.129.36: Selection Whiteboard on iPhone and iPad, and a hideable menu

Reported: people on iPhone and iPad could not use the Whiteboard, and the 240px menu took room a tablet needed. Below 1024px the screen showed "needs a wider screen"; from `md` up the menu could not be hidden.

The phone gate is gone. Under 768px (`phone`) the Pool stops being `sticky` and becomes a page like the teams, 86vw wide with `snap-x snap-mandatory`, so the next page shows a sliver. The arrows bar is always shown there and reads the page nearest the left edge from `data-col-label`. `useFitHeight` gets a 460px floor on a phone so the header above does not squeeze the rows; the page scrolls down to the board instead.

Touch (`(hover: none)`) has no drag. A drag from a whole card was never going to work under a finger (the browser takes the gesture for a scroll), and the old engine treated the resulting `pointercancel` as a drop, which could place a player where the finger lifted. `selectionDnd` now ends a cancelled gesture without dropping, and the Whiteboard card ignores `pointerType === 'touch'` on pointer down, so mouse, trackpad and pen still drag on an iPad. Taps do the work: a Pool tap adds to the team in the "Tap a player to add them to" box (the active team, changed here without scrolling back to a team header), and a team player opens `SlotActionSheet`, built on the Selection board's `BottomSheet` and `SheetAction`. A move uses the same `onDrop` path as dropping on a column, so the same full, not-in-pool and already-in refusals apply; the sheet greys those rows out and says why. The hover-only captain, keeper and remove buttons are not drawn on touch.

The menu button in `BetterSelectLayout` (`data-menu-toggle`) hides the sidebar from `md` up and keeps the choice in `usePersistedState('select.sidebarHidden')`. Below `md` the same button opens the existing slide-over.

Check: `verify_whiteboard_phone_browser.mjs` (33), driven with real touch events through CDP (`Input.dispatchTouchEvent`; `Input.synthesizeScrollGesture` did not scroll even a plain div here). `verify_draft_table_browser.mjs`'s 390px check now expects the board. Checked in Chromium only; Edge and Chrome on iOS run on WebKit, which this sandbox does not have.

## Past Lineups (v9.129.38)

A selector wanted to look back at a team's earlier sides without opening fixtures one by one. New screen `/admin/betterselect/past-lineups` (`PastLineups.jsx`, Match Day menu, `SELECT_SELECTION`), backed by two read-only routes in `routers/selection.py`, declared before `/{fixture_id}`: `GET /selection/past-lineups/teams` and `GET /selection/past-lineups`.

A "team" is the squad, or one team of a squad that covers several (`team` key is `<squad id>` or `<squad id>:<side key>`), resolved per fixture through `squad_sides.resolve`, the same as the board and `previous_xi`. Only games up to today, not cancelled, with a saved `fixture_lineups` row count. A game no squad claims belongs to no team. The feed is newest first, paged by `offset`/`limit` (8 default, 30 max). Each game carries `vs_previous` (who is in and out against the next older game of the SAME team); the window reads one game past the page so the oldest card of a page is never shown as all new. `fixture_id` in place of `team` means "this fixture's team" (the builder's Past sides button).

Screen: team chips, year headings, an IntersectionObserver sentinel plus a button for the next page, tap a name to follow a player (`data-past-following`). The last team looked at is kept in `bs_pref:select.pastLineups.team`. It reads the `select.juniors` preference like the other BetterSelect screens.

Not built: who actually played (the scorecard) against who was selected, and the result of each game.

Checks: `backend/verification/verify_past_lineups.py` (43 checks, Postgres; control on the previous `selection.py` fails all of the feature checks, a mutant that drops the extra baseline game fails the two paging checks), `frontend/verification/verify_past_lineups_browser.mjs` (44 checks; locale-agnostic dates, the in/out label is CSS-uppercased so match with `/i`).

## Junior Rotation (v9.137.0, migration 381)

A first-time tee ball coach asked for a random batting and fielding generator that remembers who has fielded and batted where, so it is even for everyone. The shape that came out of the scoping questions: kids are typed names saved against a group (the tool is meant to become its own product, so nothing is keyed on the club's roster), positions are an editable list with Tee ball and Junior cricket starting sets, the draw is random but weighted by history, and the output is a coach screen, a printable sheet, a parent link and an optional tie to a fixture. Scope, what is built and what is not: `docs/junior-rotation-scope.md`.

The rotation problem is that 11 kids meet 9 positions, so two rest every field change and the rest have to be shared too. `services/rotation.generate` does three things in order: the batting order, who rests, then who goes where, once per field change, each change building on the one before it inside the game without touching stored history. A game can have one to six field changes.

First cut was too exact. Picking the lowest-cost batting order against history made next week's order the reverse of this week's, and at any fairness from 30 up the same history produced one answer every time. The batting order is now drawn a slot at a time with each kid's chance weighted by their usual position and by how often they have led off or batted last (`BAT_LEAN`, `EDGE_LEAN`), which still evens the season out (average batting positions are well tighter than a shuffle's, nobody leads off more than four times in twelve games) while the same history gives 60 different orders in 60 draws. Rests and positions are the opposite case: many random candidates, keep the least repetitive, polish with swaps. That stays random because positions have so many near ties. A key position also counts the kid's total key turns (`KEY_TOTAL_WEIGHT`), which brought the key-turn spread from three to nine under a shuffle down to one or two. Perfect equality is not reachable (a kid who rests has fewer turns to be in a key position), so the claim and the check are rests within one and key turns within two.

Locking is the whole history model. Drafts are working state, a locked game is what the next draw leans on and what the Season tab counts. Everything the coach does to a draft is a small write against a `version`. Late arrivals go to the end of the order and rest until placed; a kid sent home leaves the order and the field.

The parent link is the one public surface. It is off until the coach turns it on, shows locked games only, and shortens names to a first name and last initial because these are children. A first draft of the payload carried each round's id; the check "no ids on the public payload" caught it and the id was removed.

Checks: `backend/verification/verify_junior_rotation.py` (103, real Postgres, shipped route bodies; includes 40 seeded seasons for each of four team shapes and a fairness-0 control that must fail the evenness checks), `verification/audit_route_access` and `verify_user_access.py` (124) after adding the `select_rotation` capability, `frontend/verification/verify_junior_rotation_browser.mjs` (70, Chromium with the API stubbed, exact requests on the wire, 390px overflow on every screen). The browser run caught two real faults before they shipped: the print sheet drew the club's site Navbar, and a long page caption pushed the layout to 600px wide on a phone.

Not built: a drag handle on the batting order (arrows only), a field diagram, per-kid batting restrictions (always last, never first), bowling overs, importing names from the club roster, and a stand-alone sign-in for the product outside BetterSelect.


## v9.139.3.2: player page sections in matching pairs

The page used `md:columns-2` with Player Cards spanning all columns. Columns balance before a spanning child, so Availability sat alone above the cards bar at half width and the others flowed around it, in a different order from how a player uses them. Replaced with `ROWS` (Availability+Selection, Player Cards+Fantasy, Stats+Voting, Club admin), one `grid md:grid-cols-2 items-start` per row, so every section is the same width and an open section does not stretch its neighbour. `Group` lost its `wide` prop and its `mb-3`/`break-inside-avoid` (the grid owns spacing). Verified with `verify_player_page_dashboard_browser.mjs`, now 131 pass; two hero checks ("the name and squad are shown", "the side is on the header card") fail identically on the previous commit and are untouched. The 1280px and 390px layout checks, with Player Cards stubbed in, are new.


## v9.139.4: Availability list flows down the page, inactive and dormant toggles

Ask: the matrix was boxed in, so with the self-service panel, filter bar, leave-out row and week chips above it only about three players showed, with an inner scrollbar. Cause: v9.130-era `useFitHeight` gave the card `window height - its top` (floor 240) so the sticky date row had something to stick to. Replaced by a natural-height card: a sticky date strip (`top` = measured height of the layout's sticky header, a ResizeObserver on it) above a `overflow-x-auto` body, two-way `scrollLeft` sync, one shared `colgroup` with `table-layout: fixed` (170px player column, equal date columns, `minWidth = max(760, 170 + 120 * dates)`). Trade-off: the sideways scrollbar now sits at the bottom of the list. Second ask in the same message: Current squad hides inactive and dormant players and the only way back was the All roster. Added bool facets `showinactive` and `showdormant` to the Availability filters (the Squads board's "Show inactive players" and the Players page's "Include inactive" were the model). The squad facet's option list still follows the roster, not these toggles.

Proof: `verify_availability_frozen_header_browser.mjs` rewritten (42 checks at 1440x900, 1280x720, 1440x600 and 390px: no inner scroll, card runs past the window, date row pinned under the page header after a wheel scroll, last player reachable, strip follows and drives the body, header and cell columns line up). Control on the previous build fails the card-cut-to-window and page-scroll checks. `verify_availability_roster_toggles_browser.mjs` (8 checks; control on the previous build fails the two "Filters panel offers" checks).

## v9.139.3.3: player page sections fill a grid

v9.139.3.2 put the sections in fixed pairs (`ROWS`), one grid per row. A club with Availability, Selection, Player Cards and Stats got Player Cards alone on its own row, with a hole beside it. `ROWS` is now `ORDER`, one grid for all sections, so they fill two across in reading order and reflow when one is missing. Verified with `verify_player_page_dashboard_browser.mjs` (134 pass; the same two hero checks as before fail on the earlier commits too): a four-section club is a 2x2 at 870px, six and seven sections keep the order, a phone is one column.


## v9.139.5: Availability filters, full names, natural squad order

Asks after v9.139.4: names were cut ("Aamir Ab...") because the split-table version gave the Player column a fixed 170px colgroup; the Current squad / All switch could not hide inactive players once on All; "Hasn't played" and "Show only" were unclear; the Squad list was 20 tick boxes; Competition and Leave out showed the same list; and 10th XI sorted before 2nd XI. Changes: the body table sizes itself again and the date strip copies its measured column widths (`colW`, ResizeObserver); the roster switch and the two include toggles from v9.139.4 are replaced by a `Show` control with Active, Dormant and Inactive; `Last game` by season replaces the years-based select (a season starts 1 September, like the age rule default, since the matrix payload carries no season dates; the server's `flags.season_start` exists only on the Selection board); the Filters panel gets chip display for long multi lists with the shared club name stripped, `hidden` facets, and "Options" for the bool group; `natural_key` / `naturalCompare` now order squads, teams and grades in the availability matrix, teams and grades routes, ladders, fees, comms, the sponsor post options, the selection pool's squad rank, and the Selection, Draft table, Squads, player profile, self-service and post pickers. Not changed: `records.py` and `organisations.py` grade ordering (already leading-number aware), the AFL silo, SQL-side `ORDER BY` kept where the result is re-sorted in Python.

Proof: `verify_availability_filters_browser.mjs` (20 checks: Show on and off, last game by season for every option, squad chips in order with the prefix stripped, Leave out absent from the panel, a 47-letter name not clipped, columns lined up; the previous build cannot run it because the Show control does not exist), `verify_availability_frozen_header_browser.mjs` (42, unchanged and passing), `backend/verification/verify_natural_order.py` (a plain `sorted` is the control and fails it). The backend routers were compiled but not imported or run here: the sandbox cannot build the backend's wheels, so the route changes are untested against Postgres.


## v9.142.0: nets by time slot (migration 385)

Ask (North Perth): the club could not follow the batting queue but ran nets well from a spreadsheet with one column per net and one row per seven-minute slot (4:45, 4:52, 4:59 and so on). Wanted: when a session is set up, choose between assigning players to nets by hand (the queue) or automatically, with nets named for squads, a first net time, and players placed in their squad's net.

Questions asked and answered before building: the grid fills as people check in (not from the whole squad list up front); each net takes one or more squads, one net can be "everyone else", and a player in several squads appears once, in the net of their highest squad; the running grid is a schedule with a live NOW row and no countdown timer; names can be dragged between cells, late arrivals take the next free slot, a finish time flags who does not fit, and spare slots at the foot of a net can repeat its order as a second go.

Shape. `net_sessions.mode` is `manual` or `auto`; `slot_plan` holds the first time, slot length, finish, second go and the nets with their squads. `net_attendance` gains `net_key`, `slot_index` and `slot_manual`, and a partial unique index so a cell holds one person. Clock times are never stored: change the slot length and every time moves, nobody is misplaced. `services/net_slots.py` is pure (no database), so the rules were proved apart from the routes. New routes: `PUT /nets/sessions/{id}/plan` (only sent fields change, then everyone is re-checked) and `POST /nets/sessions/{id}/slots` (move or swap). `check_in_person` places a new arrival, so the admin screen and the QR link behave the same.

Decisions worth knowing. The app has no club timezone, and "the next slot that has not started" needs the club's wall clock, so the plan stores the saving browser's UTC offset. A swap onto an occupied cell sends the other person to the mover's old cell, and anyone moved by hand is `slot_manual`, so a later plan change leaves them put. A re-plan keeps every cell that is still valid, including slots that have already passed, and moves only people left without one. Two phones taking the same slot in the same second: the unique index refuses one, and that write runs in a savepoint and retries, because the existing duplicate-check-in handler would have read the clash as "already in".

Proof. `backend/verification/verify_net_time_slots.py`, 56 checks against a real Postgres through the shipped route bodies, including six simultaneous check-ins and the DDL twice and downgraded; the control on the previous commit passes 5 and fails 22, every failure being new behaviour that is absent (a step it cannot run counts as one failure). `frontend/verification/verify_net_grid_browser.mjs`, 35 checks in Chromium with the API stubbed: the plan request on the wire (with the +480 offset), tap-to-move and drag each POST exactly attendee, net and slot, NOW and "Does not fit" appear as words, 390px has no page overflow. Existing suites still pass: `verify_net_checkin.py` 149, `verify_net_batting_order.py` 46, `verify_net_session_link.py` 26. The route-access audit reports the same 66 failures with and without this change in this sandbox, none of them nets routes.

Not built: printing the grid or a CSV of it, the public check-in page naming a player's slot, the timer and "pad up" alerts in time-slot mode, per-net slot lengths, and a button to switch a queue session to time slots (the PATCH takes `mode`, the screen does not offer it yet).


## v9.142.1: nets by time slot, second round (no migration)

Asks after v9.142.0, in one conversation: a session switcher and a print mode; players checking themselves in from their own page and seeing their net and batting time there; click a time on the left of the grid to change it, flowing down; check-in before the session starts, not after, with drag and drop between slots; a summary at the top of who is in now and next, with the timer and pad up alarms; shading for in now, pad up and next.

What was built. Slot lengths are now `slot_overrides` over the standard `slot_minutes` and start times are cumulative, so clicking the 4:37 row and setting it to 4:40 makes the slot above three minutes longer and every later time moves, with nobody losing their place (fewer players than expected: lengthen the early turns). `POST /nets/sessions/{id}/slot-time` takes the slot and the time and works out the length itself, refusing a time not after the slot above. The player's page gets a Nets tonight card (`playerhome/NetsToday.jsx`): a check-in button, then the net and time in the club's `5:06pm` form with "in 25 min" from the phone's own clock, second go times, or the queue position and "in the nets now". It re-reads every 30 seconds and when the page comes back, and the Selection header says where you bat. The top of a time-slot session is a strip: who is in now, who pads up or is next, the running slot's countdown, and a pad up alarm (`pad_up_seconds`, default 120, 0 off) then a change over alarm, on every open device like the queue's alerts. Rows are shaded in now (accent), pad up (green) and next (faint accent), each also a word. Print is its own light route (`NetPrint.jsx`, landscape for the grid, a numbered list for a queue). The session screen has a Queue / Time slots switch; nothing is deleted either way.

Decision to check with the club. "Check in before the session starts, not after" was read as the PLAYER'S PAGE closing when the first slot starts: it fills the grid ahead of time, after that the page says the nets have started. The QR code at the fence and the coach still take latecomers into the next slot that has not started, because the club agreed to that earlier. If the intent was to close the QR too, it is one `session_started` check in `public_net_checkin`.

Proof. `verify_net_time_slots.py` 71 checks (new: time edits, refusals, shifted offsets, people keep slots, overrides clear on a new standard length, queue refuses a time edit); `verify_net_player_page.py` 37 (control on the previous commit passes 2 and fails 8); `verify_net_grid_browser.mjs` 72 (control passes 35 and fails the 7 steps that need the new build: strip, shading, pad up and change over alarms, clicking a time, print, switch) and `verify_net_player_card_browser.mjs` 27 (control passes 1, fails 7). The alarms are proved with real time: the page is opened 122 seconds before the pad up window and the banner is waited for, and three seconds before a change for the change over banner; opening inside a window must not sound. Existing suites unchanged: `verify_net_checkin.py` 149, `verify_net_batting_order.py` 46, `verify_net_session_link.py` 26, `verify_player_page_dashboard.py` 130, and in Chromium the batting order (58), admin (21), alert (14) and session link (13) checks. The player page dashboard browser check still fails the same two hero checks as before.

Not built: undoing your own check-in from the page, a grid CSV, per-net slot lengths, vibration on the alarms, the plan editor offering a per-slot length field (times are changed on the grid).


## v9.145.3: Junior players off the selection pool (18 Nov 2026)

Piara Waters: junior names (squads "Year 4", "Year 5") filled the Whiteboard's pool with no way to hide them. The "Show juniors" device setting (`select.juniors`) only ever hid junior FIXTURES; no pool row carried a junior flag. `assemble_selection` now sets `is_junior` when every squad the player is in is a junior side, judged by `squad_sides.squad_is_junior` (moved out of `routers/availability._squad_meta`, which now calls it, so both screens share one rule). A senior who also helps in a junior squad stays in; a player in no squad stays in. The Whiteboard (`AdminSelectionDraftTable.jsx`) and the Selection board (`AdminSelection.jsx`, toggle in `SelectionFilters.jsx`; the phone layout uses the same filtered pool) hide them unless the setting is on, offer "Show juniors (N)", and let a typed name find a junior (a fill-in). The Settings hint now says players too. Note for the test: a junior who has played for a senior team is in that squad on the pool, so is not junior. Proof: `verify_multi_squad.py` 49 (control on main: the four flag checks fail), `verify_availability_squad_meta.py` 10, browser `verify_juniors_and_bulk_browser.mjs` 21.

## v9.145.3: Mark many players inactive at once (18 Nov 2026)

Piara Waters made about 500 past players inactive one at a time: Admin, Players had no multi-select, and BetterSelect Players' "Mark inactive" fired one PATCH per player with no select-all. `POST /players/bulk-status` (`routers/players.bulk_player_status`) takes `{player_ids, status}`, loads the club's players with one query, applies the same squad rule as `update_player_profile`, and writes one audit row with exactly the changed ids (so a batch can be read back and put right). Admin, Players gained a row checkbox (stops the click opening the profile), "Select all shown (N)", Mark inactive / Mark active / Clear, and "Not played in 1/2/3/5/10 years" over `last_played` (never-played players are left out: nothing says they are past players). Proof: `verify_bulk_player_status.py` 12 (control on main: 8 fail; the four that pass are before-state and untouched checks), browser `verify_juniors_and_bulk_browser.mjs`.

## v9.145.5: How far ahead players can answer (18 Nov 2026, migration 390)

Asked for: some clubs want players to say Available only for the next 4 weeks, but still say Unavailable up to 8 weeks ahead. Two nullable club columns, `organisations.availability_weeks_available` and `availability_weeks_unavailable` (`services/availability_window_ddl.py`, run by Alembic 390, the lifespan and `cricket_schema_mirror`). NULL is no limit, which is every existing club. Maybe sits with Available (a soft yes). A date is inside an N-week window when it is on or before the player's today plus 7N days, so "4 weeks" on a Wednesday reaches the Wednesday four weeks out.

Only the player's own write is bound: `public_availability.set_me` calls `availability.window_refusal` and answers 400 with the date the answer opens. The player's day comes from `SetBody.tz` (sent in the body, not the query, so existing browser stubs that match `/me$` keep working), and the check uses the later of that and the server's day so a button the page offered is never refused for the server's clock being behind. Admin writers (`_upsert`, bulk, periods) are untouched. Answers already stored past a window stay and still show, and NO_RESPONSE is always accepted. `GET /me` carries `answer_window` (`{available_weeks, available_until, unavailable_weeks, unavailable_until}`), and `AvailabilityEditor.windowBlock` greys each held button with a one-line note under the card; the two-day quick answers grey a pattern when either of its days breaks a window, and "Maybe for both" drops out. Dates past both windows are still listed, all greyed, saying when answers open. Admin: two selects in the Self-service link panel (No limit, 1 to 52 weeks), keys `weeks_available`/`weeks_unavailable` on `POST /availability/self-service`, read through `model_fields_set` so null clears and an absent key leaves it.

Proof. `verify_availability_answer_window.py` 30 checks on a real Postgres through `update_self_service`, `get_me` and `set_me` (boundaries at exactly 4 and 8 weeks, Maybe, retracting, null clearing, 0 and 53 refused); the control on the previous commit passes 11 and fails the 19 window checks without crashing. `verify_availability_answer_window_browser.mjs` 28 (greying, notes, no write on a greyed tap, tz in the body, two-day patterns, a no-window control, the admin selects sending only their own key, 390px). `verify_two_day_availability.py` passes its 48 checks and then crashes in its fixture-sync section on a stale `fake_checked` stub, the same as on the base commit. `verify_public_availability_layout_browser.mjs` fails one check ("returning to the tab re-reads the games") the same way on the base commit.

## v9.152.0: People add themselves on the Player Dashboard (25 Nov 2026, migration 398)

Asked for: ex-players who are not on the name list should be able to add themselves, pick a role (player, past player, supporter and so on), give their details and get into the Player Dashboard, and club admins need a list of them in BetterStats to follow up.

The name list (`active_self_service_players`) already hides dormant and inactive players, so most ex-players are on the books with stats, out of sight. Registering them fresh would split their record, so the flow searches past players first (`GET /public/availability/{token}/past-players`, three letters, fifteen matches, name, last year played and whether a mobile is on file; never a player with `is_public` false) and only then offers "I'm not on any list". Routes are in `routers/public_player_register.py`; rules in `services/player_registration.py`.

* Claim, mobile on file: proven with its last four digits (the same lockout key as `verify`), signed in, empty email (with consent), date of birth filled. With the club's PIN off they are signed in as the page would, and nothing is written to the player.
* Claim, no mobile on file: `pending`, no cookie, nothing written. The mobile they type would become the PIN, so only an admin's Approve writes it.
* New: a `players` row with `is_player = false` (the existing "Not a player" flag, already skipped by selection, player voting and fantasy pools) and `is_public = false`, signed in at once. One mobile, one person: a mobile already on a club player (last nine digits) is refused with 409, unless it is the same person's own earlier registration, who is signed back in.
* Admin (`/player-dashboard/registrations`, MANAGE_PLAYERS): Approve puts a new name on the landing list (`approved_newcomers`), makes a current player `is_player = true` and public, and for a claim fills empty fields and sets `dormancy_cleared_on` for a current player. Archive sets a self-added record inactive and shuts its cookie out (`may_sign_in` in `_player_for_session`); Restore undoes both. PATCH note and Contacted use `model_fields_set`. Every action writes an `audit_events` row.
* `organisations.player_registration_enabled` (NULL reads as on) on the Player Dashboard settings screen.

Caught on the way: the first insert used `CASE WHEN :rby IS NULL`, which asyncpg cannot type (rule 11); removed. The table is read on every player-page session, so the shared harness `verify_selection_same_day.build_schema` and five suites with their own `create_all` now run the DDL too.

Proof. `verify_player_registration.py` 48 checks on a real Postgres through the shipped routes over an ASGI client (cookie on the wire, https so the Secure cookie is sent) and the admin route bodies; the control on the previous commit fails 26 and passes only the 8 absence checks, each paired with a presence check. `verify_player_registration_browser.mjs` 36 checks on the production build at 390px and desktop. Existing suites re-run: player dashboard switch 52, page dashboard 130, dashboard and fines 104, answer window 30, profile 16, week names 16, net check-in 149, net player page 37, player cards 749, squad next game 77, squad sides 48, all passing; votes reminder (3 failures) and two-day availability (stub TypeError) fail identically on the previous commit.

## v9.152.2: Registration smart matching and cricket details (25 Nov 2026, migration 399)

Reported from Applecross: Russell Kingdon found his record and proved it with his PIN, yet sat in "To review"; his card showed a bare “No” (his answer to "Anything else?"), and the form asked nothing about what he played.

* Matching (`routers/public_player_register.register`). A claim whose typed mobile is the record's own is proven outright (`matched_by = 'mobile'`); a different mobile returns `need_pin` and the old number's last 4 prove it (`'pin'`, the typed new number stays on the registration only). A sign-up not picked from the list is matched by mobile and name first, then a name-only hit returns `possible_matches` (records with `is_public` false never named) until the person sends `confirmed_new`. A mobile on file under another name is still a 409.
* Proven matches are inserted `approved` with `reviewed_by = 'Matched automatically'`; a current player is also marked no longer dormant. `status = 'inactive'` is the club's flag and is never cleared automatically: the admin card offers Make active again (`POST /player-dashboard/registrations/{id}/reactivate`, MANAGE_PLAYERS, audited).
* Playing details (`player_registration.clean_playing`): role, batting hand, bowling action and type (both or neither), opener and overseas booleans, country. Unknown values are dropped. Written by `fill_empty` into empty player fields only (role also sets `skill_positions` when empty and drops the Player Cards snapshot); the labels written are kept in `player_registrations.applied`. Only current and past players send them.
* Notes: `EMPTY_ANSWERS` ("no", "nil", "n/a"...) are stored as no note, and `serialise` hides any already saved.
* Notifications: event `player_registered` (category people, MANAGE_PLAYERS), source `_src_player_registered`, raised at once by `notification_scan.raise_now` on its own session after the commit, and by the daily scan; dedupe `player_registered:<id>`.
* FIX_399, Alembic only: pending claims before 26 Nov 2026 at a PIN-on club whose player has a `registration_claimed` audit row (written only after a PIN matched) become `approved`, `matched_by = 'pin'`.

Proof. `verify_player_registration.py` 84 checks on a real Postgres (the Russell case as seeded: matched by mobile under "Russ", club's own email and batting hand kept, role and bowling filled, the bell row raised once, the fix touching only the bounded legacy row); the control on the previous commit fails 25 and does not crash. `verify_player_registration_browser.mjs` 41 checks on the production build at 390px and desktop. `verify_notifications.py` 146 (its harness now builds `player_registrations`), player dashboard switch 52, page dashboard 130.


## Captain marks next week's availability after the game (v9.168.0)

Asked for: when a team sits around after the match doing fines or whatever, the captain can mark availability for next week for the team that just played, so less goes on paper.

Built as a card on the captain's own player page, not an admin screen, so a captain without an admin login can use it. `services/captain_availability.py` derives captaincy on read (lineup, synced scorecard or hand-entered game, within 2 days) and the router re-derives it on every write. The card lists the squad and the next 2 dates with Available, Maybe (if the club allows it) and Unavailable; a tap on the answer already there clears it. Writes use the player's row with `source='captain'` and an audit line that names the captain.

Not built: a per-club switch; a captain who captained two squads in the window only sees the most recent; the card sits in the Selection group, so a club that serves none of its modules does not show it.

Proof: `verify_captain_availability.py` 44 checks (control drops the captaincy re-check: 4 fail, none crash), `verify_captain_availability_browser.mjs` 26 checks (exact POST body, clear by re-tap, second date, refusal reverts, Maybe off, 390px).

## v9.167.1.1: Player Dashboard button on the club home page (phone)

On a portrait phone the navbar carries only a person icon for the Player Dashboard, and the full button was only in the menu. `pages/Dashboard.jsx` now adds a `PLAYER DASHBOARD` link (`data-home-player-dashboard`, `sm:hidden`) to `headerActions` beside Leaderboard. It reads the same `club.player_page_path` as the navbar, so a club that hides the site button, or has no link, gets nothing. It is phone-only because from `sm` up the navbar already shows the word. `headerActions` renders in the header, or in the filter row when a major sponsor slot is present.

Proof: production build in Chromium with the API stubbed, 390 and 360px (button beside Leaderboard on one row, no sideways overflow, click goes to `/playerdash/tok123`), 1280px (not shown), and a club with no `player_page_path` (not shown).

## v9.171.2.1: the Selection Whiteboard asks for a trimmed pool

Why: the Whiteboard (`/admin/betterselect/whiteboard`) took nearly 10 seconds for Applecross and about as long for other clubs. It loads `GET /selection/overview`, then `GET /selection/{id}` and `/draft` for every team on the chosen day, and each `GET /selection/{id}` runs `assemble_selection`: about 36 statements, five of them scans of the club's whole history (recent batting form, recent bowling form, latest season stats, last played, squads), plus a 60-field record for every `is_player` row. The "Played within" window then ran in the browser, so a club with 1,500 historic names built and sent all of them for every team, and the screen listed a few hundred.

What changed: `GET /selection/{id}?trim_old=true` (Whiteboard only, default off) passes the club's `played_years.selection` to `assemble_selection(trim_years=)`, which skips players whose last game (or dormancy-cleared date) is outside the window. Kept whatever their last game: the side's own XI, its saved draft (slots, captain, keeper, call-ups) and anyone in another side's XI or draft that day. The cut sits three days inside the window's edge. `pool_trimmed` carries the ids, genders, squads and junior ids of what was left out so the pool's "N of M", the juniors count and the gender and squad controls are unchanged. The first search of a load asks each trimmed team again with no `trim_old` and swaps the full pool in, showing "Looking through everyone…". The Selection board, Teams and BetterIQ still read the whole pool.

Measured (scratch Postgres, 25 seasons, 12 teams, 1,500 players of whom 196 played in the last 3 years, one process, no network): JSON for the board 19.5 MB to 3.8 MB, encoding 81 to 96 ms per team down to 13 ms, 12 teams loaded together about 3.0 to 3.5 s down to 2.1 to 2.3 s. That is roughly a third off the time, not a fix: about 90% of the database time per call is the five history scans, which are identical for every team and untouched here. What would move it further: build the club-wide part once per request instead of once per team (a board endpoint taking the date), and send the pool once per day.

Proof: `verify_whiteboard_pool_trim.py` against a real Postgres through the shipped route body (60 checks: whole pool unchanged with the parameter off, the browser's filter shows the same players in the same order at 1, 2, 3 and 10 years, kept players untouched, nobody a side needs trimmed, 0 and -1 trim nothing, controls read the same, search finds a hidden player), with a control run on the previous commit that fails only the "was trimmed" checks. `verify_whiteboard_pool_trim_browser.mjs` drives the previous build and this one in Chromium against the same stubbed API (40 checks: same pool list, count, juniors, gender, squads and teams on screen, an old player dragged between teams, search asks once more per team without `trim_old`, 390px no overflow), control with the old build on both sides fails exactly the four new-behaviour checks. The five existing whiteboard browser scripts had their `GET /selection/{id}` stub widened to allow a query string and pass. `verify_draft_table_browser.mjs` has one failure ("the Filters panel has a Gender group with Women", Selection board section) that is identical on the previous build.


## v9.171.4: the Selection Whiteboard asks for a day in one request

Why: after the trimmed pool (v9.171.2.1) the Whiteboard still sent one `GET /selection/{id}` per team, and each one rebuilt the same club-wide figures (last played, squads, the players query, grade categories, who owes, recent batting and bowling, season stats) and sent every player's full record again. Twelve teams meant twelve copies of the same work and the same players.

What changed: `selection_pool.build_pool_context(db, club)` holds the fixture-independent part (the blocks moved verbatim out of `assemble_selection`, plus a per-date cache for who trained). `assemble_selection(..., ctx=None)` builds its own context when none is passed, so `GET /selection/{id}` is unchanged and the Board shares its code. `assemble_board(db, club, fixtures, trim_years=)` builds the context once and runs `assemble_selection` per fixture. The answer sends each player once in `players` and, per team, `pool_order` plus `pool_diff` (only the keys that differ from the first record, `_drop` for a key a team lacks). `GET /selection/board?ids=...&trim_old=true` (declared before `/{fixture_id}`, capability `select_selection` or `manage_selections`, at most 40 ids, 400 for a bad id, 404 for a fixture that is not the club's). On the client `api.bsSelectionBoard`, `expandBoard` (`betterselect/selectionBoard.js`, copies every record) and `loadDay` in `AdminSelectionDraftTable.jsx`; a search asks one untrimmed board for the trimmed teams; a single team's reload still uses `GET /selection/{id}`. Per-team `GET /draft` calls are unchanged.

Still per team: `selection_rules.evaluate`, `registered_for_fixture` (fees), the clash and availability queries for that fixture, `org_grade_format_sets` inside `compatible_fixtures`, the draft call, and `GET /overview`.

Measured (scratch Postgres, 25 seasons, 12 teams, 1,500 players of whom 231 played in the last 3 years, one process, no network, so a floor and not a production figure): 12 teams as 12 separate answers with the whole pool took about 3.1 s and 19.6 MB; trimmed, 1.9 to 2.2 s and 4.2 MB (4.4 s one after another). As one board request, trimmed: 0.62 to 0.80 s plus 25 to 27 ms to encode, 1.1 MB. The whole pool as a board (a search) is 1.1 to 1.2 s and 2.8 MB.

Proof: `verify_whiteboard_board.py` against a real Postgres seeded with fees, the club's rules, nets, a two-day game, a clash, drafts with a demotion, a locked side, juniors and old players. `dump` ran on the previous commit; `check` here found 16 `GET /selection/{id}` answers (8 fixtures, whole and trimmed) byte-identical to what the previous commit returned, and the board put back together byte-identical to those answers for a day, a second day, a two-day game, one team, a different order and every team, whole and trimmed (59 checks; the control on the previous commit fails on the missing route and passes the rest). `verify_selection_board_helper.mjs` runs the shipped `expandBoard` over the real board and answers (40 checks, deep equal, no shared records). `verify_whiteboard_board_browser.mjs` drives the previous build and this one in Chromium against the real routes via `verify_whiteboard_board.py serve`: one board request per day load and no per-team ones (control with both URLs the old build fails exactly those 7 checks), the same pool, "N of M", juniors, squads, gender, and each team's players and tags on both days, after a search and after clearing it, no overflow at 390px (45 checks). The five older whiteboard scripts and the trimmed-pool script now call `stubBoard(page)` from `verification/boardStub.mjs` and give the same results on both builds (draft table 102 passed and the same one earlier failure, the Gender group in the Filters panel; two-day 39, locked 33, phone 33, scroll arrows 15, trimmed pool 40). `verify_whiteboard_pool_trim.py` 60 passed. multi_squad 49, selection_draft 55, open_pool 39, drop_in 30, lock_audit 35, next_round_draft 46, iq_cheatsheet_xi 22, foreign_fixtures 42 pass identically on the previous commit; `verify_selection_same_day` and `verify_iq_our_selected_xi` fail the same way on both on a fresh database (harness limits, not this change). `audit_route_access.py` reports the same 69 earlier failures with and without this change, none in `/selection`.


## v9.174.3.2: phone coverage lists who has no mobile

Why: the amber "N players can't sign in without a mobile number" note on the Player Dashboard settings, the BetterSelect self-service link and the net check-in link gave a count and nothing to act on. An admin had to hunt the roster for who was missing.

What changed: `availability.phone_coverage(players)` builds the `phone_coverage` block for all three payloads (`player_dashboard_admin._payload`, `availability._self_service_payload`, `net_manager._checkin_link_payload`) and adds `missing`: `[{id, name}]` for each active self-service player with no usable last 4, in roster order. `with_phone` and `total` are unchanged. The three screens use `components/admin/MissingPhonesNote.jsx`: the same sentence plus a "See who (N)" button that opens the names; each name links to `/admin/players?edit=<id>`. `AdminPlayers.jsx` reads `?edit=`, opens that profile and drops the param. Its modal hides the "n / N" flipper when the player is not in the shown list. A server without `missing` shows the note with no button.

Proof: `frontend/verification/verify_missing_phones_browser.mjs` (12 checks: the sentence, the button count, list closed until asked, names and hrefs, 390px no overflow, Players page opens `/players/p-2/profile` and drops `?edit`, control with no `missing` key shows no button, no page errors). `phone_coverage` checked directly on stub players (formatted, empty, too-short and +61 numbers).
