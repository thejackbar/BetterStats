export default {
  version: 'v9.170.13',
  date: '2026-12-07',
  // Above v9.170.12's sortKey (2026-12-05T02:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-07T01:00:00Z',
  title: 'Fix a scorecard that names the wrong captain or ground',
  items: [
    'Paste a game\'s link on the Captains or Venues page and you can change its captain or ground even when the scorecard names one. What you pick counts in captain records, StatLab, BetterIQ, venue records, premiership honours and captain-only voting.',
    'The scorecard itself is left as it is. Clear your pick and the scorecard\'s captain or ground counts again.',
    'A captain or ground you typed for a game with none on its scorecard keeps counting if the scorecard later names a different one.',
  ],
}
