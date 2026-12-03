export default {
  version: 'v9.169.4.7',
  date: '2026-12-03',
  // Above v9.169.4.6's sortKey (2026-12-03T19:45:00Z), below v9.169.5's (2026-12-03T20:00:00Z).
  sortKey: '2026-12-03T19:50:00Z',
  title: 'Leaderboard lists open straight away',
  items: [
    'The Leaderboard page now has its lists ready. Batting, bowling, fielding and the SIRS tab each load straight away, and so does every sort inside them, from most runs to stumpings and from wickets to maidens.',
    'The lists are rebuilt in the background after every sync and kept through a restart or a deploy. The first visit to a new season or grade still takes the usual few seconds while the other sorts for that view fill in behind it.',
    'Changes you make by hand, such as a typed game or an adjustment, show up within about five minutes. Club admins always see the live figures. The figures are the same as before.',
  ],
}
