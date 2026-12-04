export default {
  version: 'v9.169.4.4',
  date: '2026-12-03',
  // Above v9.169.4.3's sortKey (2026-12-03T18:00:00Z), below v9.169.5's (2026-12-03T20:00:00Z).
  sortKey: '2026-12-03T19:00:00Z',
  title: 'Top Batters and Top Bowlers on the club home page load straight away',
  items: [
    'The Top Batters and Top Bowlers boxes on the club home page used to be worked out again on every visit, which took several seconds at clubs with long histories. They are now worked out after each sync and kept, so they show straight away.',
    'Changes you make by hand, such as a typed game or an adjustment, show up within about five minutes. A sync updates the boards as soon as it finishes.',
    'The Leaderboard page, and the boards when you pick a season, a grade or a different order, are worked out fresh each time, as before. The figures are the same as before.',
  ],
}
