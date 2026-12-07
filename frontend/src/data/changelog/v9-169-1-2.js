export default {
  version: 'v9.169.1.2',
  date: '2026-12-01',
  // Above v9.169.1.1's sortKey. Check origin/main at merge time.
  sortKey: '2026-12-01T15:00:00Z',
  title: 'Leaderboard and Records always show the board you picked',
  items: [
    "Clicking from one leaderboard to another while the first was still loading could leave the old board on screen under the new heading, for example Most Runs showing players in high score order, until the page caught up. The page now shows only the answer to what is currently picked.",
    "On a club that has the Competition filter switched on, Leaderboard and Records asked for everything twice when the page opened, and the first answer briefly showed different figures. They now ask once, with the club's competitions included.",
    "Changing a batting sort no longer reloads the bowling and fielding boards, so each click asks the server for one board instead of three.",
  ],
}
