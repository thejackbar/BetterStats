export default {
  version: 'v9.170.12',
  date: '2026-12-06',
  // Above v9.170.11's sortKey (2026-12-04T05:30:00Z). Check origin/main at merge time.
  sortKey: '2026-12-06T13:00:00Z',
  title: 'Fix a captain the scorecard got wrong',
  items: [
    'On the Captains page you can now change a captain the scorecard names wrongly, as well as add one where it names nobody. Paste the match link, press Change and pick the right player.',
    'Your pick is used in place of the scorecard\'s in captain records, the StatLab captain filter, a player\'s captain record and BetterIQ. A resync keeps it.',
    'Corrected games show the scorecard\'s captain beside yours. Undo puts the scorecard\'s captain back, and so does picking that player again.',
    'If the wrong captain also kept wicket, their keeping still counts.',
  ],
}
