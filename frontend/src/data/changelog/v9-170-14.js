export default {
  version: 'v9.170.14',
  date: '2026-12-07',
  // Above v9.170.13's sortKey (2026-12-07T01:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-07T03:00:00Z',
  title: 'Add a fill-in player\'s stats from one game',
  items: [
    'New Fill-in Players page under Clean Your Data. Paste a match link from play.cricket.com.au, PlayHQ or your BetterCricket site and it lists your side from the scorecard, with each player\'s runs, wickets and catches.',
    'A fill-in is someone on your team sheet who isn\'t one of your players yet. Press Add their stats to make them a player and count that game for them. If they already play for you under another record, search for that player and the game goes on their record instead.',
    'A player you already hold whose figures are missing from the game shows as Stats missing, with the same button.',
    'The figures come from the Cricket Australia scorecard, so a resync or Full Rebuild keeps them. Every add is in the activity log, and a link to an existing player is an ordinary merge you can undo on Merge Players.',
    'Claiming a fill-in from the match page now counts that game\'s figures for them too. Before, it made the player and left the game out.',
  ],
}
