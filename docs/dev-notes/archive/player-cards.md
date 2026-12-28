# Player Cards release notes

## v9.130.0 (2026-10-26): collectable cards, packs and the card book

Asked for as a gamification of BetterStats, in the spirit of EAFC Ultimate Team and collecting Pokemon cards. Every player has a card of six career figures; players open packs of other players' cards from their own player page and keep them in a book.

Decisions the club owner made, in their words where it matters:

- The PIN stays the last 4 digits of the mobile for now ("the collection doesn't have real worth"). Swapping cards between players is phase 2 and will need real sign-in, because a 4 digit PIN is not enough to trade on.
- The player page is available to every club, even with only BetterStats. It needs a mobile number on the Players page to sign in.
- Own club's players only. No juniors by default; a Player Cards setting includes them.
- No paid or purchasable packs, ever. Do not add any.
- Card figures: career matches, runs, batting average, wickets, bowling average, dismissals (catches, run outs and stumpings together). "-" where a figure does not exist. The layout is the existing share card, with RARITY in the top corner.
- Cards update as figures change; special cards are frozen at the moment they commemorate.
- Packs: 5 cards, duplicates allowed, at least one Rare or better. 2 starter packs on first use, 1 weekly (Monday 00:00 club time, the unopened one expires), one per 25 runs, 2 wickets and 2 dismissals in the current season across all grades, backfilled for the current season only. A duck earns a Duck Pack ("better luck next time"), from launch forward, not backfilled.
- Special cards: century, half century, five-for, hat-trick, debut, games milestone, club award. Each kind has its own colours; every special card is one event; the player it commemorates is always gifted a copy; anyone can pull it. Generated from the whole history.
- Fantasy's own player cards are left as they are for now.

What was built:

- Migration 363 and `services/player_cards_ddl.py` (one copy, mirrored in the lifespan): `club_card_settings`, `player_special_cards`, `player_card_packs`, `player_card_copies`, `player_card_hidden`. All player keyed tables are on `merge_carry.CARRIED`.
- `services/player_cards.py`: the pool, figures, rarity (percentile blend plus a bonus for standing on the club's all time boards, 1 to 99; Legendary 90+, Epic 75+, Rare 55+), pack grants, the draw, special card generation, the collection.
- `routers/public_player_cards.py` (player facing, behind the PIN cookie), `routers/player_cards_admin.py` (`/player-cards/*`, `MANAGE_SETTINGS`).
- The player page works without BetterSelect: `public_availability._club_for_token(need_select=False)`, a `cards` dashboard module (in `AUTO_ON_WHEN_NEW`, so every club gets it), `NO_SELECT_DEFAULT_MODULES`, `SELECT_ONLY` modules blocked without BetterSelect, `clubs._player_page_path`, and a lifespan step that mints a link for any club with players that has none.
- Frontend: `components/cards/` (`CardFaces`, `PackOpening`, `CardGallery`, `cardTheme`, `cards.css`), `pages/playerhome/CardsModule.jsx`, `pages/admin/AdminPlayerCards.jsx` (Club Data > Records & content > Player Cards).
- The pack opening is built directly on GSAP (already a dependency). `react-cards-opening` (BetterTyped) was read and not adopted: MIT and React 18 compatible, but new (6 stars, no releases listed), and our card faces and tier effects needed to drive it. Revisit if the opening needs more variety.

Changed an existing rule: `verify_player_page_dashboard.py` used to assert that a club without BetterSelect gets a null `player_page_path`; it now asserts the page exists for it.

Verified: `backend/verification/verify_player_cards.py` (104 checks, real Postgres, shipped service and route bodies; the control against the previous commit fails the landing, `/me`, module defaults and every cards check without crashing), `verify_merge_carry.py`, `verify_player_page_dashboard.py`, `verify_player_dashboard_and_fines.py`, `audit_route_access.py`; `frontend/verification/verify_player_cards_browser.mjs` (51 checks, Chromium on the production build with the API stubbed: the exact open request, tier order, NEW and DUPE marks, sort and filter, spread and phone layouts, 390px overflow, holo follows the pointer, reduced motion).

Not built yet:

- Club record special cards (needs a stable "record broken" event; records are computed on read).
- Swapping cards (phase 2).
- A season rollover rule for banked packs (they bank across seasons today; the weekly pack is the only one that expires).
- Rarity and figures are the unfiltered career block (`v_effective_player_season_stats`), not raised to held scorecards, so a profile can read a game or two higher for a player Cricket Australia undercounted.

## v9.130.2 (2026-10-26): swaps, sharing, a tidier book, the admin view

Asked for after the first release was in use: the book was four pages of the owner's own special cards; special cards should use the whole photo; text was clipped; cards should use the club's font; swapping; sharing and a GIF; and an admin view of who collects what.

Decisions the club owner made:

- Swaps need no real sign in ("not high value still"). The PIN cookie names both people; the safeguard is that nothing moves without the second person's yes.
- A GIF is for the player's own card only (the shine, or turning over). Any card can be shared as a picture.
- The book orders specials awards, milestones, centuries, half centuries, wickets (five-fors and hat-tricks), debuts, and groups a player's cards of one kind into one stack.

What was built:

- Migration 364 and `services/player_card_swaps_ddl.py`: `player_card_swaps`. Its four player columns are on `merge_carry.CARRIED`. A request is never deleted; it ends accepted, declined or cancelled, or lapses (read from its age, 14 days, nothing stored).
- `services/player_card_swaps.py`: `spare()` is the one definition of what can go (one is always kept; the player's own card is implied, so every pulled copy of it is spare). The accept re-checks both cards under row locks taken in a fixed order, moves one copy each way (a pulled copy before a gifted one, marked `source = 'swap'`) and answers 409 with a readable reason if either is no longer a double. Only another player's spare cards are ever readable through the swap routes.
- `services/player_card_admin.py` and read-only routes under `/player-cards` (`MANAGE_SETTINGS`): `overview`, `activity`, `catalogue` (paged, filterable), `players/{id}`, `swaps` (audit, with expired derived from age).
- The public routes `GET/POST /me/cards/swaps...`; the profile summary carries `swaps_waiting`.
- `_club_branding` now carries the club's font fields (`fonts.public_font_fields`), and `useCardStyle` adds the club's @font-face and display font to the cards.
- Frontend: `FitText` (measured shrink-to-fit with room for italic lean; replaces the length based sizes), `SpecialFront` redrawn on the same layout as a player card, `CardGallery` categories and stacks, `SwapsPanel`, `ShareSheet`, `lib/cardGif.js` (two flat pictures of the card composed on a canvas, quantised from the card's own pixels, `gifenc` 1.0.3 MIT, pinned), `renderNodeBlob` and `deliverBlob` split out of `exportNodePng`, and a seven tab `AdminPlayerCards`.

Verified: `verify_player_cards.py` (186 checks; the control on the previous commit fails exactly the swap and admin checks and nothing else), `verify_merge_carry.py`, the two older player page suites (their harnesses now load the swaps DDL), `audit_route_access.py`; browser: `verify_player_cards_browser.mjs` (51), `verify_player_cards_v2_browser.mjs` (46: stacks and order, full photo, no clipping, club font, a real PNG and two real GIFs downloaded and read back, swaps down to the exact requests), `verify_player_cards_admin_browser.mjs` (51: every tab, the exact query each filter sends, 390px on every tab).

Not built: an email or push when a swap is asked (the page header says "1 swap request" instead); a GIF of someone else's card; special cards for club records.

## v9.130.3 (2026-10-27): swap any card you hold, and run, wicket and dismissal milestones

Asked for: swaps should work for any card a player holds, not only doubles, still agreed by both people; and milestones for runs, wickets and dismissals ("every 1000 runs, 200 wickets and 50 dismissals").

What changed:

- The swap rule: `spare()` became `tradeable()`. Every row a player holds can be offered, a single copy included. Their own card is still implied and never a row, so it cannot be given away; copies of it they pulled can. Errors read "You can only offer a card you hold" and "The card they offered is no longer theirs to give". The accept still locks both cards in a fixed order and re-checks. No migration. A swapped-away gift also removes the subject's commemorative copy, which is their call to make.
- `STAT_MILESTONES` in `services/player_cards.py` and `_insert_stat_milestones`: one card per step of career runs (1,000), wickets (200) and dismissals (50, catches plus run outs plus stumpings), capped at 30, 10 and 20 cards per player. The total is the unfiltered career block; the date is the held innings in which the running total first crossed the step, and stays empty where the held scorecards cannot place it (older season totals), never a guess. `event_key` is `kind:player:threshold`, so a corrected score does not make a second card and nothing is taken back.
- Volume: a player earns floor(runs/1000) + floor(wickets/200) + floor(dismissals/50) cards, so a long career of 4,114 runs, 211 wickets and 98 dismissals is 6 cards. Most players hold a few or none. A pool of cards grows by the sum of that across the club, and specials stay 5% of pack slots, so each special is diluted rather than packs being flooded. In the book one player's milestones are one stack.
- Frontend: three new `SPECIALS` themes (blue, pink, lime) with the number as the headline; the book files runs, wickets and dismissals under Milestones after the games card; the viewer offers a card whenever the player holds a copy to give; the swap builder pages 24 at a time with a search over eight cards.

Verified: `verify_player_cards.py` (194; the control on the previous commit fails exactly the milestone and swap checks), the other suites unchanged, browser `verify_player_cards_v2_browser.mjs` (46), new `verify_player_cards_v3_browser.mjs` (17: stack order, the three new faces without clipping, the offer button rule, search and paging at 390px).

## v9.131.1 (2026-10-27): swap as many cards as you like, and awards use display names

Asked for: "you should be able to trade multiple cards at once so you can add as many cards as you like", for example one card for four of another person's, and "awards should always pick up display name and display season too".

- Migration 366 and `player_card_swap_items` (organisation, swap, side give or want, subject, special card, qty; the subject column is on `merge_carry.CARRIED`). The DDL module now has `BASE_STATEMENTS` (364), `ITEM_STATEMENTS` (366) and `STATEMENTS` (both, for the lifespan and the harnesses). The backfill copies every pre-366 request's two cards into items once; `give_subject_player_id` and `want_subject_player_id` lost their NOT NULL, and the downgrade drops only the items table. This was first numbered 365 and v9.130.4, then renumbered when main took 365 and v9.131.0.
- `create_swap` takes lists of `{key, qty}` a side: both sides non-empty, no card on both sides, every quantity held, and an identical live request to the same person is refused (a different count is a different request). `respond` locks every copy for both people in a fixed order and moves all of it or none of it; the error says whose cards fell short.
- Frontend: tap to add or remove a card on each side, a tray listing what is picked with a count (`n of held`) where a card is held more than once, a request shown as two labelled groups of cards with their counts, and the admin audit lists every card with `×qty`.
- Awards: `_insert_achievements` titles an award with the club's own display name and gives the season as the club writes it (seasons id to name, underscore to slash), for new cards and, as an update of title and detail only, for ones already made (so a rename or a corrected season reaches them). Hat-trick cards get the same season treatment.

Verified: `verify_player_cards.py` (220; the control on the previous commit fails the award checks and stops at the first multi-card request), `verify_merge_carry.py`, the two player page suites, `audit_route_access.py`; browser `verify_player_cards_browser.mjs` (51), `_v2_` (46), `_admin_` (51), and `_v3_` (30: trays, counts, limits, the exact body posted, a long request at 390px).

## v9.131.5 (2026-10-27): browse other players' cards, and find who has a card

Asked for: "make a gallery where you can see another player's cards in the same way you can see your own cards and sort them", and "search cards to see if anyone has pulled that card so you can find specific people and request swaps".

- `CardGallery` gained `browse` (with `marked`, `onAction`, `actionLabel`, `zBase`): no grey slots, a search box over name, title, season and grade, no Newest sort (the cards another player could offer carry no date), the count on a card is `tradeable`, a round pick button on every card (and on each card inside an opened stack), and holding a card up offers Add to / Take out of my request. The builder uses it for both sides, replacing the old paged grid, and is now a solid dark sheet 780px wide so the book gets the tablet layout on wide screens.
- `swaps.find_cards` and `GET /me/cards/swaps/find?q=`: tokens must all appear in the player's name, the special's title, kind label, season, grade or opposition; at least two characters; rate limited with the other swap routes; up to 30 cards, players first by tier, then specials; `unheld` names up to five matching players nobody has pulled yet. Holders are only players in the pool, never the asker, and each shows only how many copies could go.
- Frontend: `FindCards` on the Swaps tab (debounced 300ms) with an Ask button per holder that opens the builder with the person and card already chosen.

Verified: `verify_player_cards.py` (231), the other backend suites, `audit_route_access.py`; browser `_v3_` (47: book sort, search, paging, quick pick and viewer action, find with the exact query, 390px and 1280), `_v2_` (46), `_admin_` (51), the first suite (51).

## v9.131.6 (2026-10-27): the Club cards tab

Asked for: search a particular card and see it "almost exactly the same as your own gallery", without having to start a trade, "sort of like the admin section has".

- `services/player_card_catalogue.py`: `page` lays out the club's whole set as the book does (players sorted by the chosen figure, then special cards by category, one player's cards of a category as a stack with the true count, up to 100 cards sent per stack), from light rows, building only the window asked for; `holders_of` names who could swap a copy of one card. Filters: all, regular, special or a category; search over name, title, kind label, season, grade; sorts as the book, with Newest meaning when a special card was made. 36 a window at most.
- Routes `GET /me/cards/catalogue` and `/me/cards/catalogue/holders`, rate limited.
- `CardGallery` `remote` mode: the server lays out each window, the gallery asks for it whenever the page, sort, filter or search changes (search waits 250ms), counts for the chips come from the server, and a card held up shows `viewerExtra` (the holders and their Ask buttons). `CatalogueTab` answers latest-wins.

Verified: `verify_player_cards.py` (249), the other backend suites, `audit_route_access.py`; browser `_v3_` (65: the exact query for the first window, next page, search, category and sort, badges, holders by key, Ask into a prefilled request) and the three older suites.

## v9.132.0 (2026-10-27): Player Cards as a page of its own, and the dashboard moves to /playerdash

Scope and design: the "Player Cards Page Scope" artifact the club owner approved ("build the plan which I like a lot"). This release is Phase 1 of three: the move, with nothing new in how cards, packs or swaps work.

- Route: the whole player dashboard is `/playerdash/:token`, Player Cards is `/playerdash/:token/cards/*`. `/avail/:token/*` redirects (path, query and hash kept). `playerdash` was added to `og_preview.RESERVED_ROOT_SEGMENTS`, `SponsorFooter` and `Navbar` reserved lists, `clubPath.RESERVED_ROOTS` (which `FaviconManager` reads), nginx's manifest map and App's standalone list. Links the app builds (`clubs.player_page_path`, the self service panel, vote emails, the card admin page) use the new address.
- `pages/playercards/*`: shell, context, nav (sidebar, rail, bottom bar with a More sheet, a My cards / Club cards switch on phones), Home, MyCards, ClubCards, Packs, Swaps (three tabs and Find a card), NewSwap (the builder as a page: `Builder inline`), HowItWorks. `CardsModule` is gone; `CardsSummary` is the dashboard section. `AllSummary` and `CardPanel` are components of their own.
- Backend: `GET /me/cards/swaps?history=true` (a year, 100 finished swaps), and `have=not_mine|swappable` on the catalogue.
- Club cards on a wide screen (1360px and up) holds a card up in a side panel (`CardGallery onHold`, `CardPanel`) instead of over the book.

Verified: `verify_player_cards.py` (253), `verify_merge_carry.py`, `verify_player_page_dashboard.py` and `verify_vote_my_page_link.py` (paths updated), `verify_player_dashboard_and_fines.py`, `audit_route_access.py`; browser `_page_` (54: three navs, every address cold, the old address, unknown address, Home, Packs, How, Swaps tabs and builder, filters, the side panel), `_v3_` (65), `_v2_` (45), `_admin_` (51), the first suite (55: now the dashboard summary, the page and the old address).

Phases 2 and 3 (wish list, spares, card page, counters; sets, showcase, board, feed) follow.

## v9.132.1 (2026-10-27): wish list, spares, the card page, changing a swap, alerts

Phase 2 of the Player Cards page plan.

- Migration 368 (`player_card_social_ddl.py`): wants, open offers, prefs, the alert log, `player_card_swaps.parent_swap_id` and `note`, `club_card_settings.alerts_enabled`. Defaults for the choices left open in the plan: wish list private; email alerts on by default and switchable by player and by club; counter offers in; no rewards. (The first numbered 368 as main's top was 367.)
- `services/player_card_social.py`: wish list (with who could swap each card now), spares and open to offers (the demand as a number), one card in full, prefs. Routes under `/me/cards/wants`, `/spares`, `/spares/open`, `/card`, `/prefs`, and `POST /me/cards/swaps/{id}/counter`.
- `swaps.counter_swap`: only the person asked, on a live pending request; the new request is checked like any other; the old one ends `countered` in the same transaction. The admin audit has a Changed filter and shows the note and whether a request is a changed one.
- `services/player_card_alerts.py`: `swap_asked` and `scan_wants` as background tasks after pack opens, open-all and accepted swaps (a scan re-arms an alert when nobody could swap the card any more), and a club switch on the admin Settings tab.
- Frontend: Wishlist, Spares, CardPage, Settings screens; Club cards holders panel has Add to wish list and Card page; the builder has a note box (200 characters), and "Change it" on an incoming request opens it pre-filled with their cards and yours; Home has a Wish list tile; the sidebar has Wish list (badge: cards someone could swap), Spares and Settings, and More holds them on a phone.

Verified: `verify_player_cards.py` (309; the control on the previous commit fails the seven social groups only), `verify_merge_carry.py`, the player page suites, `audit_route_access.py`; browser `_social_` (39), `_page_` (54), `_v3_` (65), `_v2_` (45), `_admin_` (54), the first suite (55).

## v9.132.2 (2026-10-27): sets, showcase, the collectors board and This week

Phase 3 of the Player Cards page plan.

- Migration 369 (`player_card_community_ddl.py`): `player_card_showcase`, `player_card_prefs.board_opt_in` and `.feed_hidden`, and the club's `sets_enabled`, `showcase_enabled`, `board_enabled`, `feed_enabled`. Choices left open in the plan, taken as suggested: the board is opt in and the feed opt out; sets earn a banner only.
- `services/player_card_sets.py`, `player_card_community.py`; routes `/me/cards/sets`, `/sets/{key}`, `/showcase` (GET, PUT), `/board`, `/feed`, `features` on `/me/cards` and on prefs; `set=` on the catalogue; admin `GET /player-cards/wanted` and the four switches on the Settings tab.
- Frontend: Sets (tabs: Sets, Collectors, This week), SetPage, Showcase, Home blocks for the showcase and the week, Settings toggles for being seen, nav entries that follow the club's switches.
- Not done, and why: the scope doc put the showcase on "your public card page". The only public page is the stats share page (`/players/:id/share`), which is not a trading card page and has no card data behind it, so the showcase shows to the club (the board, Home) instead. If a public card page is wanted, it needs its own public route and a decision about what is public.

Verified: `verify_player_cards.py` (344), `verify_merge_carry.py`, the player page suites, `audit_route_access.py`; browser `_community_` (33), `_social_` (39), `_page_` (54), `_v3_` (65), `_v2_` (45), `_admin_` (59), the first suite (55).

## v9.132.3 (2026-10-27): more packs, a lighter start, everyone on the board, emails off

Asked for after the collectors and Open packs screens looked wrong.

- Pack art: `PackArt` is drawn at a fixed 220x330 and scaled, with the name sized by length, so no pack is squashed at 54px. A pack row can carry its own `label`. New looks in `cardTheme.PACKS` for every source, with stars for the better packs.
- New pack sources (odds in `player_card_pack_kinds.py`): `match_day` (team sheet or scorecard today), `birthday`, `mystery` (one day in twelve per club), `halloween`, `melbourne_cup` (first Tuesday of November), `christmas`, `boxing_day`, `new_year`, `australia_day`, `anzac_day`, `event` (club scheduled), and the achievement packs `century`, `five_for`, `hat_trick`, `fifty`, `milestone`. "Australia v South Africa Test" is not hard coded: dates are not known in advance, so a club schedules each day or run in Settings (`club_card_event_packs`).
- Migration 370: `player_card_packs.label`, `club_card_event_packs`, `club_card_settings.event_packs_enabled` and `.starter_gifts`, `player_card_prefs.board_hidden`, alert columns default off. The alembic file alone switches existing alert rows off once (a data step, not in the lifespan list).
- Starting gifts: minimal by default (debut and the latest landmark card). `POST /player-cards/trim-gifts` counts, then removes, the extra gifted copies (audited as `player_card_gifts_trimmed`).
- Board: `community.board` now lists every pool player with a match, minus `board_hidden`, top 50, plus the viewer's own entry and rank.
- Open decisions, taken as suggested: the club's own alert switch stays on (players default off); day packs need the page to be opened that day; achievement packs count from `launched_at`, so a club already live gets packs for events since then.

Verified: `verify_player_cards.py` (425, control on the previous commit fails on the email and board defaults), `verify_merge_carry.py`, `verify_player_page_dashboard.py`, `verify_player_dashboard_and_fines.py`, `audit_route_access.py`; browser `_page_` (66), `_admin_` (69), `_community_` (36), `_social_`, `_v3_`, `_v2_`, first suite.

## v9.132.5 (2026-10-27): club pack designs

Asked for: let clubs make their own designs for packs, with uploaded images or backgrounds.

- Migration 371 (`player_card_designs_ddl.py`): `club_card_pack_designs`, unique on (organisation, target). Style columns, plus `bg_*` and `art_*` bytea, mime and a revision (epoch ms) used as the cache-buster.
- Scope taken as suggested: a design per target (all packs, a kind of pack, a scheduled event) rather than one per pack, so a club does not design 28 packs to get started. Two image slots (background, centre picture) rather than a free layer editor: enough to make a pack feel the club's, and nothing a club types can break the layout.
- Images are re-encoded server side (see guide rule 20) and SVG is refused. Colours are validated hex. Uploads and resets are audited (`player_card_design_image`, `player_card_design_reset`).
- Routes: `PUT /player-cards/designs/{target}`, `POST` and `DELETE /designs/{target}/{bg|art}`, `DELETE /designs/{target}`, `GET /api/images/card-packs/{id}/{kind}`; `designs` and `design_targets` on the admin settings payload; `pack_designs` on `/me/cards`.
- Not done: a design does not change the cards inside a pack or the opening animation, only the pack's face. Pack art is not yet on the public share page.
- Moderation: a club's pictures show only to its own players, and the club is the author. There is no review step. If one is wanted it belongs on the upload route.

Verified: `verify_player_cards.py` (473; the control run on the previous commit has no pack designs to test, so the new section is skipped there), `verify_merge_carry.py`, `verify_player_page_dashboard.py`, `verify_player_dashboard_and_fines.py`, `audit_route_access.py`; browser `_designs_` (33), `_admin_`, `_page_`, `_community_`, `_social_`, first suite.

## v9.132.6 (2026-10-27): the Player Dashboard is switched on from BetterStats

Asked for: "to turn on the Player Dashboard you need BetterSelect, but it should be through club settings, as cards and stats only need BetterStats." Then: "there should still be just a dedicated link for things like availability and votes etc but player dash should be turned on/off from BetterStats."

The page itself already worked without BetterSelect (`_club_for_token(need_select=False)`). What did not: every control for it lived under `/availability/self-service`, mounted with `require_module("select")`, so a BetterStats-only club got a 402 and had no way to turn it off, hide the club site button, set the PIN, pick modules or copy the link. And for a club WITH BetterSelect the one self-service switch also governed Player Cards and the season.

- Migration 372 (`player_dashboard_ddl.py`, mirrored in the lifespan and `cricket_schema_mirror`): `organisations.player_dashboard_enabled`, nullable. NULL is "never chosen" and keeps today's behaviour, so nothing is backfilled and no link changes on deploy.
- Two sides of the one link, one switch each (`services/player_dashboard`): `availability_live(club)` is BetterSelect's `availability_self_service_enabled` (answers, votes, squad, selected, training, ladder, fines: `AVAILABILITY_SIDE`, only for a club that has BetterSelect); `dashboard_live(club)` is `player_dashboard_enabled` once chosen, else the old rule (a club with BetterSelect follows its self-service switch, a club without it is on unless hidden from its site). The link opens when either is on (`link_live`) and `served_modules` keeps only the modules whose side is on; `blocked_reason` says which switch is missing.
- `_club_for_token(need_select=True)` now means the availability side must be on, and a new `need_dashboard=True` (Player Cards routes) means the dashboard side must be on. Landing and `/me` `has_availability` read `availability_live`, so a dashboard-only link shows no availability section.
- The club site button follows `dashboard_live` and the club's Hidden choice. Behaviour change: for a club without BetterSelect, hiding the button used to close the link as well (`show_on_site` doubled as the on switch). Once the club has an explicit dashboard value, hiding the button leaves the link working. A club with the old hidden flag and no explicit choice stays closed until it chooses.
- Routes: `GET`/`POST /player-dashboard/settings`, `POST /player-dashboard/regenerate`, all `MANAGE_SETTINGS`, not module gated (`routers/player_dashboard_admin.py`). `set_dashboard_live` writes only the dashboard column and mints a link if there is none. The BetterSelect panel and its routes are unchanged (it now points at the new screen). Show squad and the Maybe answer stay BetterSelect settings.
- Frontend: `pages/admin/AdminPlayerDashboard.jsx` at `/admin/player-dashboard`, nav item in `BetterStatsLayout` (Records & content, beside Player Cards). It reuses the exported `PageModules` from `SelfServiceLinkPanel.jsx`.
- Not done: availability and votes still share the dashboard's URL (`/playerdash/:token`) and token. A truly separate availability address would need a second token and a focused view; the two switches already stop either side leaking into the other. Say so if a separate address is wanted.
- Known edge: a club that adds BetterSelect later while its dashboard value is NULL starts following `availability_self_service_enabled` (default off), so its link closes until it chooses a dashboard value or turns availability on. That was already true before this change.

Verified: `verify_player_dashboard_switch.py` (52, real HTTP through the mounted app; the control on the previous commit passes 16 and fails 36: the new route is a 404, nothing can be turned off, and Select clubs cannot split the sides), `verify_player_cards.py` (473), `verify_player_page_dashboard.py` (104), `verify_player_dashboard_and_fines.py` (130), `verify_merge_carry.py` (31), `audit_route_access.py`; browser `verify_player_dashboard_switch_browser.mjs` (33, exact request bodies, 390px).

## v9.132.7.1: availability answers failed on the player page ("That set could not be found.")

Reported by North Perth players on `/playerdash/:token`. v9.132.2 (616950d) added `availPublicSet(token, key)` for the card set page to `api.js` while `availPublicSet(token, data)` (the availability answer, POST `/public/availability/{token}/me`) already existed. In an object literal the later key wins, so every Available/Unavailable tap sent `GET /me/cards/sets/[object Object]`, the set route returned 404 and the page showed the error. The button looked pressed (optimistic) but nothing was saved. Fix: the card reader is now `availPublicCardSet` (one caller, `SetPage.jsx`). Answers given while the bug was live were never written, so players need to answer again; no data was changed or lost. Verified: `verify_avail_answer_request.mjs` runs the real `api.js` with `fetch` stubbed; fixed build 6/6, control on the previous `api.js` 0/6 with the request recorded as `GET .../me/cards/sets/%5Bobject%20Object%5D`. Only one duplicate key existed in `api.js`.

## v9.132.8 (2026-10-28): heads behind the name

Reported from a screenshot of the book: on full-photo cards the top of the head was hidden by the player's name. `CardFaces.Portrait` now starts the hero photo 64px down with a 22px fade-in; the bottom edge is unchanged. Applies to regular and special cards. The public share card has the same crop and was left alone (not reported). Verified with the new `_hero_` browser suite (7) plus the page, first and v2 suites.

## v9.132.9 (2026-10-28): a new photo shows on the card

Reported: a player's picture updated in the admin Players profile did not change his card. Two causes were possible and the second is by design. (1) The card snapshot kept the old photo URL for up to 5 minutes; fixed by dropping the snapshot on photo upload and delete. (2) A player with an action shot keeps showing it on the card, whatever the headshot is; the profile hints now say so. Verified in `verify_player_cards.py` (478; the control run without the fix fails the four new photo checks).

## v9.133.1 (2026-10-28): make a pack, quality, and Match Day on match days only

Asked for: replace the Scheduled packs form with a way to quickly create packs, with weighting so special packs give better results; and Match Day packs went out on a day that was not a match day.

- Migration 374 (`player_card_gifts_ddl.py`): `player_card_packs.quality`, `club_card_event_packs.quality`, `club_card_pack_gifts`. Admin: the Make a pack card (`pages/admin/CreatePacks.jsx`) with name, quality ladder (guarantee and odds shown), packs each (1 to 10), everyone or chosen players, and now or on a day or run of days. Recent gifts (with how many are opened) and the scheduled list sit under it.
- Reading "weighting" as a quality ladder an admin picks from rather than free-form odds: it can be explained to players and compared, and a club cannot make a pack that breaks the economy. Raising the top step is a change in `QUALITIES`.
- Match Day bug: `_playing_today` treated `played_on` to `end_on` as one run, and a game played over two Saturdays stores the second Saturday in `end_on`, so every day between counted. Now only the first and last day. Repair: `python -m app.scripts.fix_match_day_packs <club|all> [--apply]` takes back the unopened strays (opened ones stay).
- Verified: `verify_player_cards.py` (512; the control with the old SQL fails "NOT Match Day on the days between"), the other backend suites, browser `_admin_` (82), `_page_`, `_designs_`, `_community_`, `_social_`, first suite.

## v9.134.0 (2026-10-28): action shot and the hero pick

A player now has three photographs: the profile photo (`photo_*`), the hero photo (`hero_photo_*`, migration 274, labelled "Action shot" in the admin until now; bytes, routes and column names untouched) and the new action shot (`action_photo_*`, migration 375, `services/player_action_photo_ddl.py`, served at `/api/images/players/{id}/action-photo`). `players.hero_source` (NULL, `hero` or `action`) is the club's per-player pick of which of the last two fills the big photo. `lib/playerShots.js` (`pickHero`, `heroShotUrl`) is the one resolver: the pinned shot, else the hero photo, else the action shot; the caller falls back to the profile photo. Cards (`CardFaces`), the public share card (`ShareCard`) and the post designer (`heroSrcOf` in `cricket-templates.jsx`, plus a per-post Player Photo picker in `AdminSocialPost.jsx`) all use it. A privacy removal clears the action shot and the pin; a merge carries the action shot and the pin; the data report and evidence pack list it.

Check: `verify_player_action_photo.py` (own database), plus the added checks in `verify_player_privacy.py` and `verify_merge_profile_carry.py`.

## v9.134.2 (2026-10-28): action and hero shots by card type

Asked for: now that a player has a hero photo and an action shot, use them for particular kinds of card so those cards feel special.

- Rule (`card_shot`, guide rule 26): plain cards keep the profile photo in a circle; Epic uses the hero photo, Legendary the action shot; specials use the action shot for a moment in play and the hero photo for a person or a total. The per-player pin from v9.134.0 still wins where set. Chosen so the rare things are the ones that fill the card, and so a player who only has one big shot still gets it used.
- Behaviour change for existing clubs: Common and Rare cards that used to fill with a hero photo now show the circle, unless the club sets "Every card that has one" in Settings (the old behaviour). `big_photos` in `club_card_settings` (migration 376).
- Not done: a different framing for the action shot (mid-shots are wider than the hero crop). Both use the same top offset and fade; revisit once real action shots are on cards.
- Verified: `verify_player_cards.py` (535), `verify_player_action_photo.py`, `verify_player_privacy.py`, `verify_merge_carry.py`, the page suites and `_hero_`/`_admin_` browser suites (see the Verify list).

## v9.135.4 (2026-10-29): design a pack as you make it

Asked for: design a custom pack on the spot, and set its name, the words under it and the number of cards.

- Migration 378: `club_card_pack_designs.line`, `player_card_packs.size`, `club_card_pack_gifts.size`.
- The design is held in the form (files plus a local preview) and sent once with the pack, as one multipart request; nothing is stored until the pack exists. Chosen over saving a draft design on each change, which would leave orphaned rows for every abandoned form.
- The design is per pack (`gift:<id>`), so two club packs can look different. Scheduled packs are not designed in the form (they are made once and used on many days); they keep the Pack designs tab.
- Not done: a size for a scheduled pack, and choosing a quality's guarantee. Both are small if wanted.
- Verified: `verify_player_cards.py` (558), the other backend suites, route audit; browser `_admin_` (99), `_designs_` (35) and the rest of the Player Cards suites.

## v9.135.5 (2026-10-29): the full photo is back on every card

Reported: some players had lost the full photo on their card. Cause: v9.134.2 (rule: plain cards show the circle, only special, Epic and Legendary fill) was the default for every club, which took the photo off every Common and Rare card. Asked for: hero photo on all cards when one is available; action shot for the special cards.

- `card_shot` now defaults to the hero photo for every card and the action shot for every special card (not only performance specials). `big_photos` defaults to `all`; `top` and `specials` remain as choices.
- Migration 379 sets the column default to `all` and moves rows still on `top` (nobody chose it; it was the default for three days). The default change is also in the lifespan list; the data step is alembic only.
- Verified: `verify_player_cards.py` (558), browser `_hero_` and `_admin_` suites.


## v9.136.0 (2026-10-30): challenges, and sets that pay a pack

Asked for: players make their own sets, admins offer sets to everyone, sets work like SBCs in EAFC (hit criteria such as 11 Rares or 11 Commons, get a reward), and finishing a set earns a pack. Sets stay private to the player who made them.

- Migration 380: `club_card_challenges`, `player_card_challenge_runs` (unique on player, challenge, n), `player_card_my_sets`. New pack kinds `custom` and `reward`, and `QUALITIES` is shared with the pack creator.
- Exchange rules: count, kinds (any, players, specials), tiers allowed, minimum per tier, squad rating, most cards of one player (1 means all different), special kinds, and a premiership side (turned into a fixed player list when saved). Collection selectors: premiership side, chosen players, every card of a tier, every special card of a kind.
- Decided: private sets pay nothing (a player could otherwise make a one-card set per pack); code-defined sets pay once; a collection keeps its cards; only an exchange spends them. Copies from starting gifts and a player's own card cannot be handed in, so a hand-in never costs a player their starting set.
- Existing players with a finished set receive the reward pack the first time they open Sets or Challenges after release. This is deliberate and shown once as a banner.
- Not done (proposed, not asked for yet): saved XIs built from held cards, and "nominate what you are collecting" as a goal on Home.
- Verified: `verify_player_cards.py` (631), `verify_merge_carry.py`, `verify_player_page_dashboard.py`, `verify_player_dashboard_and_fines.py`, `verify_player_action_photo.py`, `verify_player_privacy.py`, `audit_route_access.py`; browser `_challenges_` (37, new), `_page_` (66), `_designs_` (35), `_admin_` (99), `_hero_` (11), community, social, v2, v3 and the base suite.

## v9.136.1 (2026-10-30): challenges never take cards

Asked for: players should not have to spend cards for challenges; they are always kept.

- `submit` no longer deletes `player_card_copies`. The squad is any cards the player holds, including their own card and starting (gift) copies, each once. The run still records the cards used (same `submitted` shape, `qty` 1).
- Chosen so a repeatable challenge cannot be farmed: with `max_completions` above 1, cards used in an earlier run of the same challenge are refused and not offered. Different challenges can reuse the same cards.
- Wording: the admin kind is "Squad" (the stored kind stays `exchange`, so no migration). The submit response carries `used` instead of `spent`. The hand-in confirmation is gone, since nothing is lost.
- Verified: `verify_player_cards.py` (634), browser `_challenges_` (37), `_page_` (66, with the eighth How it works section the earlier release added), `_admin_` (99).

## v9.137.2 (2026-10-31): Winner Winner packs

Asked for: after a win, the players in that team who won get a Premium pack of five the day after. Called Winner Winner, green, and sent automatically.

- Migration 383: `club_card_settings.winner_packs` (default on) and `winner_packs_from` (default the day it arrived). The start day stops a club's last week of wins turning into packs the minute this deploys; a week is the most it ever looks back.
- Paid when a player next opens their page, from the day after the game ends, not only ON that day (unlike Match Day, which needs you there). A pack is one per player per game, so opening the page twice or a corrected scorecard never doubles it.
- Which wins count is the hard part: `games.result` is relative to the club that synced the game first. The SQL prefers the neutral `winning_team` against the club's side, then the player's team name, and trusts `result` only for a game this club owns. Tested with a shared fixture where the other club's result says WIN and ours was a loss.
- Green is `cardTheme.PACKS.winner_winner` (a '#22c55e', b '#14532d', three stars to match Premium). The pack is a design target under "For what you do".
- Also fixed in passing: the Sets switch said finishing a set awards nothing, which stopped being true in v9.136.0. And `verify_player_cards.py` failed on 31 October because two Halloween checks counted all Halloween packs; they now compare against a baseline.
- Not done: a team-sheet or "played but result not yet in" case: a win only counts once the scorecard (or a hand-entered result) is in.
- Verified: `verify_player_cards.py` (651; a mutation that ignores the winning side fails five of the new checks), the other backend suites and route audit, browser `_page_` (67), `_admin_` (101), `_designs_` (35), `_challenges_` (37), `_hero_`, community and social.

## v9.137.2.1 (2026-11-01): Winner Winner and Match Day catch up

Reported the day after Winner Winner shipped: players who won on Saturday had no pack, and a player in a T20 Division Two team playing today had no Match Day pack.

- Not verified against live data: the sandbox has no production access. What the code explains: the Winner Winner start day (`winner_packs_from`) is the day migration 383 ran, so wins finished before that day are never paid, and a deploy the day after the games does exactly that. Match Day only reads a CONFIRMED team sheet, so a side not yet confirmed in Selection earns nothing until it is.
- Changed: the win rule's last fallback now also applies when a winner is recorded but the player's team name matches neither side (it reads the club's own stored result); a failure in the wins query is isolated in a savepoint so it cannot stop the Match Day pack or the page; `ensure_grants` passes the club id as a string.
- Added: `catch_up_card_packs` (dry run, `--apply --by`, audited per club as `player_card_packs_caught_up`) and `diagnose_card_packs` (read-only, prints the query's own error if it raises).
- Verified: `verify_player_cards.py` (660: catch-up dry run writes nothing, apply pays, a second run pays nothing, a later start day is ignored, a broken wins query leaves the other packs granted), the other backend suites.

## v9.137.2.2 (2026-11-01): Winner Winner backfill

Asked for: backfill Winner Winner packs from 1 October 2026 (Jack Barendse should end up with 4).

- A start day alone could not do it: a page only looks back `WINNER_LOOKBACK_DAYS` (7). The catch-up now reads from the start day it is given with no cap, so `catch_up_card_packs <club> --winner-from 2026-10-01` pays every win from 1 October, one pack per player per win, and sets the club's start day to 1 October. Wins from before the club launched cards are included on purpose.
- Today's win is paid tomorrow (a pack is for the day after), so a count that includes a win played today is one short until then.
- `diagnose_card_packs --days N` lists every game back that far with whether it counts and why.
- Verified: `verify_player_cards.py` (661, including a backfill past the week).

## v9.137.4 (2026-11-02): Player Cards load much faster

Reported: trading cards were loading really slowly.

- Measured, not guessed. A scaled copy of the schema (310 players, 4,000 games, 56,000 appearances) with every statement timed: a cold snapshot took 4.2 s (2.5 s the junior lookup, 1.5 s the stats view), `refresh_specials` 2.9 to 3.6 s every ten minutes, and everything else under 0.4 s. In production the page also draws a photo per card, and photos are stored exactly as uploaded (up to 8 MB, never resized), which no server timing shows.
- Photos: `?w=` and `services/image_sizes.py` (next size up of 240, 480, 800, 1200; JPEG, or PNG when there is transparency; EXIF rotation applied first; originals and GIFs untouched; an unreadable file is served as uploaded). The three photo routes read one column instead of the whole player. Chosen over resizing on upload because that needs a backfill of every stored photo and a migration; a copy made on demand is kept per `v`, so a re-upload gets a new one.
- Snapshot: concurrent cold requests built it once each before (eight at once took 6.4 s, now 3.1 s). An expired one cost the next visitor about 2.9 s; it is now 0.000 s and the rebuild runs in the background. Staleness is bounded to an hour and `forget()` still clears it.
- Special cards: refreshed after the response. Not done: making the refresh itself cheaper (it re-scans all history; an incremental window of recent games plus a daily full scan would cut it about tenfold), and `sets_mod.definitions` / `claim_rewards` (about 0.3 s each on the Sets and Challenges screens).
- Verified: `verify_player_cards.py` (673, with the concurrency, stale, hour-old, failed-build and background-refresh cases), `verify_player_action_photo.py` (42, including the size copies, EXIF rotation, transparency and the single-column read), `verify_photo_sizes.mjs`, and the Player Cards browser suites.

## v9.139.1.1: the phone More menu is the sidebar list

- Bug: `BottomBar`'s More sheet in `pages/playercards/nav.jsx` had its own hard-coded links, so Challenges (added after it) never appeared on a phone. The sheet is now `useNav()` minus `BAR_KEYS` (home, book, packs, swaps, which the bar holds itself), with the sidebar's group headings (a heading is dropped when nothing under it is left) and badges.
- Kept: Club cards stays in More (the bar's Cards slot covers My cards, with the My cards / Club cards switch on top). The sheet list scrolls inside a max height so a long list cannot run off a short phone.
- Verified: `verify_player_cards_page_browser.mjs` (70, new: More plus the bar equals the sidebar, headings, the sheet inside the screen). Control on the previous `nav.jsx` fails the Challenges, parity and heading checks and nothing else.

## v9.139.3 (2026-11-03): wish list clears itself, and suggested swaps

Asked for: a pulled player comes off your wish list; when another player holds a card you want and wants one you hold, prompt a suggested swap for those two.

- Removal is one SQL (`drop_fulfilled_wants`) rather than a call at each place a copy is added; it is also run on every read of the list, so gifts, challenge rewards and any future source are covered. Chosen over hiding held cards at read time, which would bring a card back to the list if the player later traded it away.
- Suggestions: one per player, not one per matching pair, so a busy club does not bury a player in prompts; `options` says how many pairs there were. Pair choice favours giving a spare, then similar rarity, then the more valuable card received. Computed from the same data on both sides so each player is prompted. It goes out with the swaps board, so Home's count costs no extra request.
- Privacy trade-off, deliberate: a suggestion tells each player that the other wants one specific card of theirs, and which of the other's cards they want. Nothing else on either list is shown. The privacy line in How it works says so.
- Not done: an email or alert for a new suggestion (the alert settings exist for wants becoming available and for swap requests); suggesting multi-card swaps.
- Verified: `verify_player_cards.py` (686: pairing, spare first, the four-pair case, the live request, accept clearing both lists, a gift clearing on read, a pack pulling wished cards with the `from_wishlist` flag) and browser `_suggested_` (11) plus the other Player Cards suites.

## v9.143.3 (2026-11-11): who wants my cards, and dismissing suggested swaps

Asked for: see if a card you have is on somebody else's wish list, and be able to dismiss suggested trades.

- Wish list demand: `social.wanted_counts` counts the OTHER players (in the pool, not already holding a copy, because their list is only cleaned on read) who have each card the asker holds on their list. It is a count keyed by card and never carries a name, and only cards passed in as held are counted, so it cannot be used to probe a card the asker does not have. It reaches the book as `wanted_by` on each card in `GET /me/cards` (`with_wanted_by`), the card page (only when the asker holds a copy), and `spares`, which now carries it for every spare. Before this, a spare showed demand only after "open to offers" was switched on; that gate is gone for the count, the switch itself still exists. Chosen over showing who: the wish list stays private, and the suggested swap stays the one place two named players see each other's card.
- Dismiss: `player_card_dismissed_swaps` (migration 386, `services/player_card_dismissed_ddl.py`), one row per (asker, other player, card given, card got). It hides that exact pairing for the asker only, inside `suggested_swaps` before the best pair is chosen, so `options` counts the pairs still open and the next best pair from the same player can appear. The other player's view is untouched (the old "computed identically from either side" now holds before dismissals). Dismiss is idempotent; Undo deletes the row (the player's own and nobody else decided anything about it). The dismiss and restore routes are declared before `/swaps/{swap_id}/{action}`, which would otherwise capture `suggested/dismiss`. The table is on `merge_carry.CARRIED` (all four player columns, each with the other five as its unique key) and `_OWN_CLUB_TABLES`.
- Not done: a way to list and bring back older dismissals (Undo only covers the last one on screen); dismissing every suggestion with one player in one tap.
- Verified: `verify_player_cards.py` (704; the control on the previous app code fails the one check that now says a closed spare shows its count, and the new function checks skip there, as the suite does for any missing function), browser `_suggested_` (21: the exact dismiss and restore bodies, the tag, the 390px layout) and `_social_` (39, the spares text changed), `verify_merge_carry.py` (31).

## v9.143.5 (2026-11-12): the Market, and filters by Wanted and role

Asked for: a card marketplace where you can see what cards other players have on their wish list and, if you have that card, it is highlighted; a count of "On 1 wish list" is useless without whose list and what they hold. Also a Wanted filter and a duplicates filter for your own cards, and filters by the club's own role information (batsmen, bowlers, wicketkeepers) so more challenges can be built on it.

- Privacy reversal, on the owner's request: wish lists are visible to the club by name. Chosen as opt-out (`wants_hidden`, like `board_hidden` and `feed_hidden`) rather than a club-wide switch: players who had been told "only you can see this list" can keep it that way in Settings, and the copy in Wish list, How it works and Settings now says so. A hidden list is still counted and still drives a suggested swap with the one player it matches. The earlier count (`wanted_by`) stays for cards you hold, and a held card links into the Market.
- The Market: demand for the asker's tradeable cards (names, plus a count of private lists), then every visible list ranked by whether a direct swap is possible (they want something I can trade AND I want something they can trade), then by how many cards line up. A player's page shows their list with my copies marked and their tradeable cards with the ones on my list marked; picking from both opens the existing builder (`prefill.cards` now takes several). The list is not paged (a club's players with a visible list is hundreds at most); the cards are only sent on a player's page.
- Roles: `players.player_role` is the club's own label, normalised to BAT, BOWL, AR, WK (a keeper who bats is WK) and None when absent; None is "no role recorded", never inferred from runs or wickets. My cards filters client side (Wanted, Doubles, role together, role row hidden when no card has one); Club cards filters on the server (`role=`, `none`). Duplicates were already the Doubles filter.
- Challenges: exchange rules `roles` (only these) and `min_role` (at least N of a role), validated like `min_tier`, shown in the checklist, and editable in the admin challenge form. Not done: a collection selector by role (collect every bowler), role-based sets, and a chain finder that suggests multi-step trades (the Market gives the pieces to plan one by eye).
- Verified: `verify_player_cards.py` (733; the control on the previous app code fails the settings-default check and skips the new-function checks, as the suite does), browser `_market_` (30), `_suggested_` (21), `_social_` (39), `_page_` (70, the nav order now has Market), `_challenges_` (37, the editor sends the role rules) and the other Player Cards suites; `verify_merge_carry.py` (31; no new player table).

## v9.143.9 (2026-11-13): other players' doubles, and a pile

Asked for: see what doubles others have when trading; a doubles filter; a section for spares of cards you want; and a pile for each player on the Market where, if you get a double, you can flag your spare.

- Doubles: before this the only sign was a ×N badge (copies held), with no label or filter and no way to tell a single from a spare. `tradeable_cards` now carries `spare` (`swaps.spare_copies`), the Market player page tags a card Double and has a "Doubles only" switch, and the swap builder's gallery gets a Doubles chip (only when some cards have a spare and some do not, so the Spares page, where every card does, does not grow a pointless filter). The Market home leads with "Spares of cards you want": my wish list cards that another player holds a spare of, with who and whether it is in their pile.
- The pile: `player_card_pile` (migration 388), a flag per (player, card). Chosen over a stored count and over reusing `player_card_open_offers`: those rows were set under "nobody is told you are open", and exposing them would break that, and "open to offers" had stopped doing anything once the wish list count was shown for every spare. So the Spares page now has "In my pile" in its place. Whether a card counts as in the pile is derived from the copies held now, so it empties by itself when the spare is traded and refills if another turns up. A pile is public by the owner's act of flagging, so a player with a private wish list still shows one; their row carries nothing from the list.
- Not done: an alert when a card on your wish list goes into someone's pile (the existing wish list alert only fires when someone could swap it); a pile quantity (it shows the card, the count of spares is on the card tag); retiring the old open offers route and table.
- Verified: `verify_player_cards.py` (749; the control on the previous app code fails the check that a private list's page opens without its list, and skips the new-function checks, as the suite does), browser `_market_` (41), `_social_` (40, the pile toggle replaces the open toggle) and the other Player Cards suites; `merge_carry` lists both pile columns.

## v9.144.0.1 (2026-11-16): held cards shaded on a collection

Asked for: the "Show the cards" list on a collection challenge put a tick in a separate column, so it was hard to tell which name a tick belonged to (with three columns the tick for one name sat beside the next name).

- `Members` in `pages/playercards/Challenges.jsx` (collections and a player's own sets) now shades the row itself: held is a tile with the club accent at 30% and an accent border, bold name; not held is a dashed outline at reduced opacity. The tick is gone, a screen-reader-only "(held)" or "(not held)" follows the name, and a legend line says what shading means. `data-held` is unchanged.
- Verified: `verify_player_cards_challenges_browser.mjs` (40; the control on the previous component fails the shading and no-tick checks). Screenshot checked at 1280.

## v9.144.1: filters on the squad challenge builder

Asked for: the challenge builder (`/playerdash/:token/cards/challenges/:id`) only had a tier row and a name search, so a role or rating challenge meant scrolling through every card held.

- `pages/playercards/challengeFilters.js` is the one pure filter for the builder: tier, type (players, specials, or a `CATEGORIES` kind), role (`role` code or `none`), rating range 1 to 99, search over name, title, season and grade, a sort, and `fits` (the per-card rules only: `kinds`, `tiers_only`, `roles`, `special_kinds`, `players`). Squad-wide rules (count, minimums, squad rating, cards per player) stay with the server's `check`.
- `fits` starts ticked when the challenge has a per-card rule (`hasCardRules`), and Clear filters returns to that.
- Only player cards carry `rarity`; a narrowed rating range hides specials and the screen says why. Typed ratings clamp to 1..99 on blur and a reversed range swaps.
- Type and role chips are drawn only for values some card has. Picks are kept when a filter hides them.
- All client side: `detail()` already returns every usable card with `role`, `rarity`, `tier`, `special_kind`, `player_id` and `rules`.
- Verified: `verify_player_cards_challenges_browser.mjs` (58; the control on the previous `ChallengePage.jsx` fails 15 of the new checks without crashing). 390 checked for overflow, screenshot checked at 1280.

## v9.144.3: Between you and them, in the swap builder

- Once a player is picked, `Builder` (`components/cards/SwapsPanel.jsx`) draws `Between`: the cards of you they hold (their `tradeable_cards` filtered to `player_id === board.me`) and the cards of them you hold (`board.mine` filtered to their `player_id`), regular and special alike, each with its copy count. A tap adds the card to the want or give side through the same `toggle` as the galleries.
- `GET /me/cards/swaps` now returns `me` (the PIN player's id). Nothing new is revealed: both lists are subsets of what the builder already loaded through `tradeable()`. Without `me` (an older backend) the panel is not drawn.
- An empty row says so (`<name> has none of your cards.`, `You hold none of their cards.`). Names are "Surname, First", so the full name is used, never a first word.
- Verified: `verify_player_cards_between_browser.mjs` (12; the control on the previous `SwapsPanel.jsx` fails 7 without crashing). `verify_player_cards_v2_browser.mjs` still 45/45. 390 checked for overflow and screenshotted.

## v9.153.0: the club's own Player Dashboard modules, card order, how to pay fees (migration 400)

Asked for: clubs add their own "Custom Modules" to the Player Dashboard, like a LinkTree (a button to event tickets, a merch store), each its own card in the grid, with the club arranging the cards; optional show-from / show-until dates; a simple click count. Mid-build: the Fees section also shows the club's bank details and other ways to pay.

- `player_dashboard_custom_modules` (one row per card; kinds `link`, `text`, `event`, `image`; image bytes in the row, served by `/images/player-dashboard-modules/{id}?v=`). `organisations.player_dashboard_layout` (ordered card ids: built-in section ids plus `custom:<id>`). `organisations.fees_payment_details` (JSONB, keys `player_dashboard.FEE_PAY_FIELDS`, the Fines how-to-pay keys plus `pay_online_url` and `pay_online_label`). DDL in `services/player_dashboard_custom_ddl.py`, alembic 400 and the lifespan.
- `services/player_dashboard_custom.py`: cleaning (http(s) links only, a bare domain gets https://), `hidden_reason` / `is_live` decided on read (switched off, before Show from, after Show until, an event with no Show until after its date, an image banner with no image), `layout_for` (saved order, then anything it does not name), `for_player` (nothing when `dashboard_live` is off).
- Admin: `/player-dashboard/custom-modules` (POST, PATCH with `model_fields_set`, DELETE, POST/DELETE `/image`), `layout` and `fees_payment` on `POST /player-dashboard/settings`. All `MANAGE_SETTINGS`, all answer with the whole settings payload. Public: `custom_modules` and `layout` on `/me/profile`, `POST /me/custom/{id}/click` (PIN cookie, `need_dashboard`, 5 a minute per player and card, a tally with no player id), `how_to_pay` on `fees`.
- Frontend: `playerhome/CustomCard.jsx` (always open, not a collapsible Group), `sortByLayout` in `PublicAvailability.jsx`, `FeesHowToPay`; settings panels in `pages/admin/playerdash/`.
- Checks: `backend/verification/verify_player_dashboard_custom_modules.py` (55, real HTTP; control against the previous commit fails 45, the 5 that pass are refusals a missing route also gives) and `frontend/verification/verify_player_dashboard_custom_modules_browser.mjs` (28). `verify_player_dashboard_switch.py` had no `player_registrations` table in its harness since 398 and failed on HEAD; it now builds the 398 and 400 DDL (52 pass). `verify_player_page_dashboard.py` 130, `verify_player_dashboard_and_fines.py` 104, `audit_route_access` pass.

## v9.169.1: wicketkeepers are rated on their keeping

Asked for: Ryan Carmody (Applecross) has the third most keeper catches and the most stumpings in the club's history and was rated 82. A long keeping career should rate in the 90s, with batting or bowling separating one keeper from another.

- Cause: `rate_pool` blended 40% better of bat or ball, 15% the weaker, 15% all dismissals, 30% games, plus a board bonus. A keeper who does not bowl got 0 for the 15% slot, and keeping was folded into "dismissals" beside outfield catches. Working back from 82, Ryan's batting sat near the 79th percentile and his gloves were worth about 15 points.
- Now: keeping (`catches_wk + stumpings`, read from `v_effective_player_season_stats` in `_FIGURES_SQL`) is 100 x sqrt(tally / the club's best tally). A percentile was tried and rejected: so few players keep that one stumping lands in the top 1%. A player with `KEEPER_MIN_DISMISSALS` (40, chosen by the owner to leave out part-time keepers) or more whose keeping is at least their weaker of bat and ball is blended 30% keeping, 25% better of bat or ball, 15% outfield, 30% games. Everyone else keeps 40/15/15/30. Fielding is outfield catches plus run outs for everyone, so keeper catches are not counted twice. A `keeping` board joins the rank bonus (best two, 6/4/2, capped 10).
- Considered and declined by the owner: moving all-rounders to a 30/25 bat and ball split (with the same 55% total it only moves weight from a player's stronger side to their weaker, so it lowers a batting all-rounder by 0.10 x (bat - bowl)); cutting games below 30% (long service is meant to be celebrated).
- Estimate for Ryan from the back-solved parts: about 95 (92 to 98 depending on where his outfield catches rank). Not run on production data from the sandbox.
- Figures without `catches` keys (an older caller) rate exactly as before. The card's `dismissals` figure is unchanged.
- Checks: `verify_player_cards.py` "keepers in the rating" and the figures check (758 passed). Control on the previous `player_cards.py` fails the five keeper checks; the three guard checks (better bat rates higher, 39 rated like a batter, nobody keeping rates as before) pass on both.

## v9.169.4: collect some of a list, and quicker challenge creation (2026-12-03)

- Asked for: a challenge "collect 10 Presidents" where the pool is a hand-picked list of the club's 23 presidents and any 10 complete it. The backend already supported this (collection, selector `players`, `need`); the admin form hid it and the picker only listed players with a card.
- `resolve_selector` keeps an optional `label` on a `players` selector (40 chars, whitespace collapsed); `describe_collection` reads a collection as "Collect any 10 of 23 Presidents" or "Collect all 23 cards" and is used by `admin_list` (`requirements`) and `overview` (`requirement`, and `group` for the label). The player screen shows that line only when `need < total`, and counts `min(owned, need) of need`, so holding 12 of a 10-card goal no longer reads "12 of 10".
- The admin payload's `players` now lists every eligible player in the snapshot; one with no match played carries `no_card: true` (shown greyed and unpickable, and a pasted name matching one is reported). A picked player with no card is still dropped by `resolve_selector` when the list is fixed; the form counts it as "left out".
- Squad rule `players_label` now reads "Only <label>" (unless it already starts with "Only"), so a premiership-derived label reads "Only 2019 A Grade premiers". A squad challenge can be limited to "Only players I pick" (same picker, `rules.players` + `players_label`); a saved list opens in that mode, not as a frozen option.
- Admin form: quick starts (some of a list, a premiership side, 11 Rares, squad rated 70, 11 different players); paste names (one per line or `;`; case, dots, apostrophes and hyphens ignored; "Surname, First" and "First Surname" both match; a line matching two players picks neither and says so); group name; a suggested title ("Collect 10 Presidents") used when Name is left empty; a summary line above Publish that warns when `need` exceeds the pool; tier minimums, roles and special kinds under "More rules", and dates, pack name, order and hide under "More options" (both open by themselves when a saved challenge uses them).
- Checks: `verify_player_cards.py` "a hand-picked group..." block (764 passed on a fresh database). Control on the previous commit fails the five new checks; "holding any 2 of the 3 pays, once" passes on both, which is the proof that `need` already worked. `verify_player_cards_challenges_browser.mjs` on `vite preview` (68 passed), including the paste matching, the no-card and two-players-one-name cases, the exact POST body, the player's "any 10 of 23" line and 390px.

### Cards read the profile's figures; no phantom bowling spells (v9.172.9.1, Dec 2026)

- **Reported.** Applecross: Emily Ballantyne's card read 43 matches and 456 runs; her profile read 45 matches with "Includes 1 batting innings (19 runs), 40 bowling spells (0 wickets), 1 fielding dismissal from scorecards we hold that Cricket Australia's season totals have not counted yet."
- **Cause 1.** `player_cards._FIGURES_SQL` summed `v_effective_player_season_stats` and nothing else. The profile header adds `held_topup` (v9.113.0) and raises matches to the Analysis grid (v9.110.13, v9.113.12/13). Cards were missed when Records, StatLab, milestones and BetterIQ were moved onto the grid.
- **Cause 2.** CA's season aggregate often omits `bowlingInnings` (`sync.py` stores 0). `held_topup` treated that as zero spells counted, so the bowling block was "a superset" whenever wickets and runs merely agreed, and every held spell was reported as uncounted.
- **Change.** `held_topup.season_topups_for_players` is the one top-up, batched over `= ANY(CAST(:pids AS uuid[]))`; `season_topups` calls it for one player. `_bowl_delta`: where CA has wickets, runs or balls but no spell count, spells neither decide the raise nor are added. `add_to_bowling` also returns `runs`, and `TopUpNote` says "N wickets" or "N bowling runs conceded" when no spells were added. `player_cards._raise_to_profile` applies the top-up and the grid matches to the snapshot (bat average, bowl average and dismissals recomputed), raise only, logged and skipped on failure.
- **Not changed.** Leaderboards and Records still read CA's totals for runs, wickets and catches (only their games are raised). Not measured on production: the snapshot's extra cost for a large club (seven batched queries plus the grid loader, which is already cached for roster-sized requests).
- **Verified.** `backend/verification/verify_card_figures_match_profile.py` (24 checks: the reported shape, a CA spell count that is behind, and no spell count with held wickets ahead; card against `get_player_stats` for matches, runs, wickets, bowling average and dismissals). The control on the previous commit fails 10 of them, including card 2 matches against profile 3 and the note's `{'spells': 3, 'wickets': 0}`. Also passing: `verify_season_split_and_topup.py` (37), `verify_player_cards.py` (764), `verify_compare_bowling_fields.py` (24), `verify_match_coverage.py` (72), `verify_board_games_match_profile.py` (66).

## v9.174.3.1: Player Cards admin stuck on Loading (photo blobs)

- **Symptom.** `/admin/player-cards` sat on "Loading…" for a club with uploaded player photos.
- **Cause.** `GET /player-cards/settings` (`_payload`) and `club_snapshot`'s `_club_players` each ran `select(Player)` for the whole club, which loads `photo_data`, `hero_photo_data` and `action_photo_data` (up to 8 MB each) for every player. `/settings` builds the snapshot `fresh=True`, so every open pulled the blobs twice; the overview waits on settings, so the whole page hung.
- **Change.** `player_cards.without_photo_blobs(stmt)` defers the three blob columns with `raiseload=True`; both reads use it. Nothing on these paths reads the bytes, only the URLs.
- **Verified.** `verify_player_cards.py` 764 passed. A scratch check put 6 MB in each blob on the Cards CC players and called `_payload`: fixed, 0 SELECTs touch a blob column, 0.24 s, 150 MB RSS; control on the previous commit, 2 such SELECTs, 1.75 s, 424 MB RSS for 13 players. It grows with each player's photos.

## v9.174.3.3: Player Cards admin opens on the cached snapshot

- **Symptom.** After v9.174.3.1 the page loaded but was very slow.
- **Cause.** `GET /player-cards/settings` built `club_snapshot(fresh=True)` on every open, a full cold build each time, and the overview and activity requests wait for it.
- **Change.** `_payload(..., fresh=False)` on the GET. Writes (`save_settings`, `set_hidden`, specials) already call `forget(org)`, so the payload after a change is still built fresh. Safe because the backend runs one uvicorn process (`scripts/start.sh`); the cache is per process.
- **Verified.** `verify_player_cards.py` 764 passed. Scratch check: two GETs build once (control: twice); a hide still shows at once. A cold build (first open after an hour or a restart) is still slow; `app/scripts/profile_player_cards_admin.py <slug>` times its steps on the server.

## v9.174.3.4: the card snapshot reads the Analysis grid in one pass

- **Measured on production** (Applecross, 1,671 players, `app/scripts/profile_player_cards_admin.py`, JIT off as the app runs): a cold `club_snapshot` took 49 s. `_FIGURES_SQL` 7 s, `held_topup` three reads of about 2.8 s, and `grid_matches_for_players` about 30 s in six chunks of 300. Each chunk carries a fixed cost from the views (a chunk of 70 still took 2.8 s).
- **Change.** `grid_matches_for_players(..., chunk=)` takes a per-call chunk size; `_raise_to_profile` passes `len(ids)`. Measured there: 12.1 s in one pass against 23.5 s in chunks of 300, totals checksum identical (45265 over 1,671 players). Other callers keep `_GRID_CHUNK`.
- **Profiling note.** The first production timings (105 s) came from a script on a bare engine with JIT on; `models/db.py` turns JIT off for the app. The script now uses the app's engine and prints `jit`. A plain `psql` EXPLAIN also runs with JIT on: `SET jit = off` first to see what the app sees.
- **Verified.** `verify_player_cards.py` 764 passed, `verify_card_figures_match_profile.py` 24 passed, and grid totals agree at chunk 1, 300 and all on both suites' clubs.
