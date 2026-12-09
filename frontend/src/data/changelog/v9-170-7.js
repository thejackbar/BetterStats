export default {
  version: 'v9.170.7',
  date: '2026-12-04',
  // Above v9.170.6.1's sortKey. Check origin/main at merge time.
  sortKey: '2026-12-04T03:40:00Z',
  title: 'Captains: pick the captain for games whose scorecard names none',
  items: [
    'Admin has a new Captains page under Clean Your Data. It lists every game whose scorecard has no captain for your side, such as older games where the captain was never flagged. Captain records, the StatLab captain filter, player captain records and BetterIQ left those games out.',
    'Press Add on a game and pick the captain from your players on that game\'s scorecard. If a BetterSelect team sheet was saved for the game, its captain is listed first, and Use puts them in with one press.',
    'Filter the list by season, grade, home team and away team, and open any game from its row to check it.',
    'A captain picked for a synced game is kept apart from the scorecard, so a resync or Full Rebuild will not wipe it. If the scorecard names a captain later, the scorecard wins. A captain picked for a hand-entered game is saved on the game, the same as its editor.',
    'BetterIQ\'s captaincy table now counts captains of hand-entered games as well.',
    'Every pick and clear is in the activity log.',
  ],
}
