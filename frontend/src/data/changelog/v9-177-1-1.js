export default {
  version: 'v9.177.1.1',
  date: '2026-12-21',
  // Above v9.177.1's sortKey (2026-12-21T12:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-21T13:00:00Z',
  title: 'Milestones count runs and wickets from every season we hold scorecards for',
  items: [
    'Fixed: milestone runs, wickets and catches only counted the seasons Cricket Australia keeps a season total for. A season we hold only as scorecards was left out, even though the player\'s profile counts it. Milestones now measure the same runs and wickets the profile shows.',
    'A milestone a player passed in an older season we hold only as scorecards is filled in without a date. It is not emailed as "just reached" because the figure now counts that season.',
  ],
}
