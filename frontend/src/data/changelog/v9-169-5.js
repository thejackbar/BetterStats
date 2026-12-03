export default {
  version: 'v9.169.5',
  date: '2026-12-03',
  // Above v9.169.4.3's sortKey (2026-12-03T18:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-03T20:00:00Z',
  title: 'StatLab: filter by competition, and two broken reports fixed',
  items: [
    'StatLab has a new Competition filter under Context, between Season and Grade. Tick one or more competitions to count only their games. It shows when your club plays in more than one competition.',
    'It does not depend on the "Show the Competition filter on public pages" setting. That setting keeps your public pages simple. StatLab is where you dig, so the filter is there either way.',
    'It works with the AND and OR filters and with Season, Grade, Grade type and Match type. Each one narrows the result further, and the filters you built are sent exactly as you built them.',
    'On the career and season tables, picking one competition leaves out history that is not filed under a competition, such as season totals with no scorecards and imports. A line under the filters says so. Tick every competition to count it again.',
    'Family career, Family by season and Most batting minutes in a season add up season totals, which belong to no grade, so they do not offer the filter. Family by grade and the player reports do.',
    'Fixed: "Opening bat and bowl" failed with an error every time it ran.',
    'Fixed: "Most batting minutes in a season" failed with an error for any club whose default leaves juniors out.',
  ],
}
