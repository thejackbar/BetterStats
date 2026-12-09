export default {
  version: 'v9.170.3.1',
  date: '2026-12-03',
  // Above v9.170.3's sortKey (2026-12-03T23:58:00Z). Check origin/main at merge time.
  sortKey: '2026-12-03T23:59:00Z',
  title: 'Rebuild progress moves while a big club builds',
  items: [
    'All Clubs, REBUILD PUBLIC PAGES: with one big club selected the bar used to sit at 0% until that whole club finished. It now counts the work inside the club (Records, Leaderboard, StatLab reports and player pages), so it moves every few seconds while a club builds.',
    'The panel names the parts that are part way (for example "Records 4 of 5"), and says how long it has been since anything moved. If nothing has moved for a couple of minutes it says so and points you at the backend logs.',
  ],
}
