export default {
  version: 'v9.177.1',
  date: '2026-12-21',
  // Above v9.177.0.3's sortKey (2026-12-21T11:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-21T12:00:00Z',
  title: 'Imported career figures no longer count games twice',
  items: [
    'Fixed: a career sheet you imported could be added on top of games we already hold scorecards for. Where Cricket Australia keeps no season total for a year, the import only compared your sheet with the seasons it did have, so some long-serving players read far more matches, runs and wickets than they played, and some were sent a milestone they had not reached.',
    'Your sheet is now compared with every game we hold for the player, season by season, the same games their profile counts. Your sheet itself is unchanged. Only what it adds on top is worked out again.',
    'Milestones follow the corrected figures. A milestone the player has not actually reached is taken off, and one they have reached but did not have is filled in without a date, so nobody is emailed that they "just reached" it.',
  ],
}
