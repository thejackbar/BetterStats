export default {
  version: 'v9.170.6',
  date: '2026-12-04',
  // Above v9.170.5's sortKey (2026-12-04T00:40:00Z). Check origin/main at merge time.
  sortKey: '2026-12-04T00:50:00Z',
  title: 'Venues: merge two spellings of a ground, and type in missing grounds',
  items: [
    'Admin has a new Venues page under Tidy up. It lists every ground as the scorecards spell it, with how many games were played there.',
    'Tick two spellings of the same ground, give it one name and press Merge. Venue records, the Venue filter in StatLab, player profiles and BetterIQ then count it as one ground. Tick one spelling to rename it. The scorecards keep their own spelling, so Undo puts a merge back, and the history keeps every merge.',
    'The Games with no ground tab lists games whose scorecard has no venue, such as older games where Play-Cricket dropped it. Tick the games played at one ground, type or pick the ground and press Save. What you type is kept apart from the scorecard, so a resync or Full Rebuild will not wipe it. If the scorecard names the ground again later, the scorecard wins.',
    'Every merge, typed ground and undo is in the activity log.',
  ],
}
