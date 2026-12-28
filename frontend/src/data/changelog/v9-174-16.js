export default {
  version: 'v9.174.16',
  date: '2026-12-16',
  // Above v9.174.15.1's sortKey (2026-12-16T13:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-16T15:00:00Z',
  title: '12th men and sub fielders found from Cricket Australia\'s grade totals',
  items: [
    'Cricket Australia keeps a games total for each player in each grade. Where we count more games in a grade than that total, the app now reads those games\' scorecards and looks for the player listed past the XI: a 12th or 13th man, or a substitute fielder who took a catch.',
    'When the scorecards account for the difference, the app marks those games itself after a sync. A substitute fielder keeps their catch and only the game comes off. The mark shows as "Marked automatically" on the team list and in Audit & Undo, with the total it was matched to.',
    'Take an automatic mark off and the game counts again for good. The next sync leaves it alone.',
    'Where the scorecards cannot settle it, the game goes on Games to Check with that grade\'s totals, ours against Cricket Australia\'s. That list now includes games where the player\'s only line is a catch.',
  ],
}
