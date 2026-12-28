export default {
  version: 'v9.177.2',
  date: '2026-12-22',
  // Above v9.177.1.1's sortKey (2026-12-21T13:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-22T12:00:00Z',
  title: 'Public pages stay ready between syncs',
  items: [
    'Fixed: the Leaderboard, Records, shared StatLab reports and player pages could take up to half a minute to open for a club that had not played for a few days. The answers we keep ready were being dropped after 24 hours. They now stay until the club\'s next sync, which rebuilds them.',
    'Fixed: the results and season summary on every club\'s home page took about six seconds. They now look up only that club\'s games.',
    'New: a nightly check builds the public pages for any club that has none ready, starting with clubs on trial.',
    'Super Admin: All Clubs marks clubs that play regular mid-week games, and the rebuild panel can filter to them.',
  ],
}
