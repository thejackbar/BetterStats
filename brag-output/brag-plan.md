# BetterCricket Wrapped 2026: plan

Vertical 1080x1920, 30 fps, 88.5 s. A Spotify Wrapped style recap: flat colour fields, chunky
type, sticker shapes that morph on the beat, figures that count up. BetterCricket branding only.

## How to update the figures

1. On the server, from `/srv/docker`:
   `export COMPOSE_PROJECT_NAME=bltbox_docker_app`, then
   `docker compose exec -T betterstats-db psql -U cricket -d betterstats -P pager=off < wrapped-stats.sql`
   (copy `wrapped-stats.sql` to the server first). It only reads.
2. Put the numbers into `composition/assets/stats.js` and set `draft: false`.
3. Re-render: `cd composition && npx hyperframes render --quality delivery -o ../wrapped.mp4`.

Copy, colours and timing live in `build.py`; run `python3 build.py` after editing it.

## Definitions used by the SQL

- Registered club: not archived and not a lapsed trial (running trial, paying, Stripe, or hand-arranged).
- Visitors: distinct visitor ids with a page view in 2026 (the trials count is no longer shown: next to the club count it read as a conversion rate).
- Page views: `usage_events` rows of type `page_view` in 2026 (everyone, public pages included).
- Matches, runs, wickets: lines of players on registered clubs, synced and hand-typed, in games
  played in 2026. A shared fixture's lines are de-duplicated by CA player id so a match synced
  by both clubs counts once.
- The SQL also prints all-time totals and a few feature counts (emails sent, fee payments, votes)
  in case you would rather use those.

## Music

`happy-beats-business-moves-vol-11` (ende.app, bundled with the brag skill), 87.6 s, 114.8 BPM.
Royalty-free, picked to match the bright, punchy feel of the Wrapped reference. Check its licence
terms on ende.app before paid promotion. Scene changes land on its strong beats.

## Look

Every scene sits on a psychedelic tunnel built in `WR.psy` (assets/wrapped.js): eccentric rings in tints of the
scene colour close in on a rainbow "eye" near the bottom left, warped by an SVG turbulence displacement. The tunnel
turns and zooms, the warp swells and the eye cycles its hue, all from the scene timeline, so every frame is
seek-safe. A film grain layer runs over the whole video. The eye sits below the text column so text contrast holds.
Module logos come from `frontend/src/assets/modules/` (copied to assets/brand/modules/) and appear on the feature
kickers, the headliners list, the summary card and the CTA.

## Storyboard (scene cue = the moment it fully covers the last)

| # | Cue (s) | Scene | Transition in |
|---|---|---|---|
| 1 | 0.00 | BetterCricket logo, "BetterCricket Wrapped 2026", "Year one, in numbers." (on screen at frame 0 for the thumbnail) | none |
| 2 | 5.80 | "BetterCricket started in 2026." / "N clubs joined us in year one." / "And this is just the beginning." | star morphs to blob, floods frame |
| 3 | 12.65 | Visitors: people previewed their club page this year | stumps shoot up (logo bars) |
| 4 | 17.91 | Page views (the drop) | card grows out of the frame |
| 5 | 23.70 | Matches tracked | blob morph |
| 6 | 28.97 | Runs | iris |
| 7 | 34.76 | Wickets | stumps |
| 8 | 40.02 | Year one headliners: the four modules, with their logos | card |
| 9 | 44.76 | BetterStats: profiles, StatLab, records, yearbook (screens) | blob morph |
| 10 | 52.65 | BetterSelect: selection, availability, votes (screens) | iris |
| 11 | 59.49 | BetterSocials: post carousel and the three sizes | stumps |
| 12 | 68.96 | BetterAdmin: bulk emails, fees, payments, merch (screens) | card |
| 13 | 76.34 | Summary card (a sticker morphs into the card) | iris |
| 14 | 81.59 | Start your Free Trial of BetterCricket Today / betterat.cricket/trial | stumps |

Sticker shapes in every scene morph between star, flower and blob outlines on beats.
