export default {
  version: 'v9.169.2.2',
  date: '2026-12-02',
  // Above v9.169.2.1's sortKey. Check origin/main at merge time.
  sortKey: '2026-12-02T09:00:00Z',
  title: 'A season sheet for one team no longer counts its games twice',
  items: [
    'Fixed: players reading far more matches than they played in a season. Payneham uploaded a 2000/01 sheet of 1st XI figures, then typed the same games in from CSFW. The sheet was added on top of the scorecards, so a player on 13 games read 26.',
    'A season-totals sheet that names one team is now settled against your own scorecards the same way a sheet covering the whole club already was. Whatever the sheet holds beyond your scorecards for that season is kept, and a season you have no scorecards for is untouched.',
    'If the team on the sheet is one of your grades, only that grade\'s scorecards are used, so a 1st XI sheet is never cancelled out by 2nd XI games. If the team name is not one of your grades, such as "1XI" for a grade called "1st XI", the whole season\'s scorecards are used.',
    'The import preview now shows the same figures the import will write.',
  ],
}
