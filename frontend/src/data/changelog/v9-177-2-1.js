export default {
  version: 'v9.177.2.1',
  date: '2026-12-22',
  // Above v9.177.2's sortKey (2026-12-22T12:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-22T13:00:00Z',
  title: 'Junior grades and merged clubs count correctly',
  items: [
    'Fixed: junior grades named like "U 14 B", "16 B", "U12A" or "McCabe Shield 16 A" were read as senior, so senior figures and "excluding junior matches" milestones came out too high.',
    'Fixed: when two clubs were merged, games from the old club that another BetterCricket club had synced first dropped out of the players\' totals. A merge now brings them across.',
    'Clubs already affected are put right by a one-off repair. It is listed in the audit log and can be undone there, and it does not send any "just reached" milestone emails.',
  ],
}
