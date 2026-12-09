export default {
  version: 'v9.170.0',
  date: '2026-12-03',
  // Above v9.169.7's sortKey (2026-12-03T23:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-03T23:30:00Z',
  title: 'Club pages are built before anyone visits',
  items: [
    'A new club\'s public pages are now built as soon as its first full sync finishes, whether the club signed up for a trial or a Super Admin set it up. The home page, Leaderboard, Records, shared StatLab reports and the top players\' pages are all ready before the first visitor arrives.',
    'The same rebuild runs after every sync, typed game, adjustment, scorecard, CSV, scorebook or CricketStatz import, and after a season merge or a grade rename. Edits made close together are folded into one rebuild, and visitors keep seeing the old figures until each new one is ready.',
    'StatLab is kept too. Every query the page runs and every club-shared report opens from a stored answer, and the shared reports are rebuilt after each sync. A player the club has hidden still disappears at once.',
    'Sync page: a REBUILD PUBLIC PAGES button for a club that wants the figures rebuilt now. A line under it says how long the last rebuild took and how many pages could not be built. A Super Admin can also reset the club first, which forgets every kept answer before building them again.',
    'All Clubs (Super Admin): REBUILD PUBLIC PAGES rebuilds the pages of a chosen set of clubs, one club at a time. Pick a group (everything in the list, current trials, trials ending soon, expired trials, archived clubs, clubs subscribed to BetterStats, never built, not built in the last day, or admin active in the last 30 days), search by name or address, untick any club, and watch the progress. Each club shows when it was last built, and the run can be cancelled.',
  ],
}
