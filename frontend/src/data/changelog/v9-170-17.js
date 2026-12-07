export default {
  version: 'v9.170.17',
  date: '2026-12-07',
  // Above v9.170.16's sortKey (2026-12-07T07:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-07T09:00:00Z',
  title: 'Show a linked hidden player\'s name on the scorecard',
  items: [
    'Once a hidden ******** player is linked to one of your players, a club admin can show that player\'s name on the BetterCricket scorecard. The switch is on the match page, in a panel only admins see.',
    'It is off to start with, so linking a player changes nothing a visitor reads until you turn it on. Hide name puts ******** back.',
    'A player who asked for their name to be hidden is never named on a scorecard, whatever the switch says. The panel shows that, and gives no switch for them.',
    'Juniors your club hides from the public, and private players, still read ******** for visitors who could not see them anyway.',
    'Fixed: a linked hidden player\'s catch showed their name in the fielding list, alongside a second ******** copy of the same catch. It now reads ******** once until the name is shown, then their name once.',
  ],
}
