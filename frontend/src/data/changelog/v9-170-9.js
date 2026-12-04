export default {
  version: 'v9.170.9',
  date: '2026-12-04',
  // Above v9.170.8's sortKey (2026-12-04T03:50:00Z). Check origin/main at merge time.
  sortKey: '2026-12-04T04:30:00Z',
  title: 'BetterIQ team analysis counts games the other club synced first',
  items: [
    'When two clubs on BetterCricket play each other, the game is stored once, under whichever club synced it first. BetterIQ\'s team analysis only counted games stored under your own club, so it missed every game against another BetterCricket club that they synced first.',
    'Captaincy, player combinations, batting pairs, partnerships, team starts, all-rounders, fielding, bowling attack, discipline, wickets, collapses, role ratings, batting depth and the "players together" answer in Ask now count those games, with or without a season picked.',
    'Wins and losses in those games are now read from your side. Before, a game the other club synced first could show your win as a loss in captaincy, combinations and team starts.',
  ],
}
