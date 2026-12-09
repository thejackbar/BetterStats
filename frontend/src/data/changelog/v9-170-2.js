export default {
  version: 'v9.170.2',
  date: '2026-12-03',
  // Above v9.170.1.1's sortKey (2026-12-03T23:50:00Z). Check origin/main at merge time.
  sortKey: '2026-12-03T23:55:00Z',
  title: 'Records loads for large clubs',
  items: [
    'Records: the Batting and Bowling tabs showed "No records data available" for Shoalwater Bay and other large clubs. One step, the one that lines each board\'s matches up with the player profile, was repeating a lookup for every appearance row and took over four minutes. It now runs once and the page loads in seconds. The figures are the same as before.',
    'If that step ever does run long again, the page now loads with the matches the club holds instead of failing, and the problem is written to the server log.',
    'A Records page that cannot load now says so and shows TRY AGAIN, instead of saying there is no data.',
  ],
}
