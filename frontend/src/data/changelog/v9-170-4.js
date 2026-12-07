export default {
  version: 'v9.170.4',
  date: '2026-12-07',
  // Above v9.170.3.3's sortKey (2026-12-04T00:20:00Z). Check origin/main at merge time.
  sortKey: '2026-12-07T00:10:00Z',
  title: 'A deploy or restart no longer loses a running rebuild',
  items: [
    'All Clubs, REBUILD PUBLIC PAGES: if the server restarts or is deployed while a rebuild is running, the clubs that were not finished are queued again on their own as a new run labelled "Resumed", about a minute after the server is back. This covers runs from the REBUILD button as well as scheduled ones. A run you stop yourself is not resumed, and a run that has already been resumed three times is left for you to schedule again.',
    'A run that was cut off by a restart used to be able to show as "Done" with only some of its clubs built. It now stays as running until the restart is picked up.',
    'The quiet wait after the default pages, while the other Leaderboard boards and Records tabs build in the background, is now named on the step line.',
  ],
}
