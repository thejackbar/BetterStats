export default {
  version: 'v9.170.1.1',
  date: '2026-12-03',
  // Above v9.170.1's sortKey (2026-12-03T23:45:00Z). Check origin/main at merge time.
  sortKey: '2026-12-03T23:50:00Z',
  title: 'Rebuild progress stays in view',
  items: [
    'All Clubs, REBUILD PUBLIC PAGES: progress now sits at the top of the panel instead of under the schedule list, with a bar, the percentage done and a running count of clubs with failed pages. It shows "Stopping" after you press CANCEL.',
    'The panel now checks for a run for as long as it is open. A scheduled rebuild that comes due while you are looking at the panel appears on its own, without a reload, and the schedule list keeps its own progress current while a run is going.',
  ],
}
