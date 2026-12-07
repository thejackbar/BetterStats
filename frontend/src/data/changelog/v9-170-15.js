export default {
  version: 'v9.170.15',
  date: '2026-12-07',
  // Above v9.170.14's sortKey (2026-12-07T03:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-07T05:00:00Z',
  title: 'Fill-in Players: link a hidden ******** player to the player it was',
  items: [
    'Cricket Australia hides some players\' names for privacy, so the scorecard shows ********. On the Fill-in Players page each hidden player now shows by where they batted, with their figures, and a Link to a player button. Pick the player you know it was and the game counts for them.',
    'When they were the only hidden player in your side, their bowling and catches come across too. With two or more hidden players only the batting does, because the scorecard doesn\'t say whose the hidden bowling and catches were. The page says which.',
    'The match page still shows ******** for that row, as the Cricket Australia scorecard does.',
    'A link survives a resync and a Full Rebuild. If the scorecard later names the player, the sync counts the game for them and the link adds nothing more.',
    'Every link is listed at the bottom of the page with a Remove button, which takes exactly the figures the link added back off the player. Links and removals are in the activity log.',
  ],
}
