export default {
  version: 'v9.170.1',
  date: '2026-12-03',
  // Above v9.170.0's sortKey (2026-12-03T23:30:00Z). Check origin/main at merge time.
  sortKey: '2026-12-03T23:45:00Z',
  title: 'Schedule a public-page rebuild for later',
  items: [
    'All Clubs (Super Admin): under REBUILD PUBLIC PAGES there is now a schedule section. Pick a group of clubs the same way as for a rebuild now, choose a date and time, and press SCHEDULE. It starts at 2am tomorrow by default, and NEXT 2AM puts that back after you change it. The time is your browser\'s time and the zone is named next to it.',
    'A schedule is stored, so a deploy or restart before the time loses nothing. Each one is listed with when it runs, how many clubs, what you picked, and where it is up to (Waiting, Running 2/5, Done, Cut short, Missed or Cancelled). A waiting schedule can be cancelled; finished ones stay in the list for the record.',
    'Scheduled rebuilds go through the same one-club-at-a-time runner as a manual one. If a rebuild is already going when a schedule is due, it waits its turn. A schedule picked up more than six hours late, because the server was down at 2am, is marked Missed rather than rebuilding every club at the busiest time of day. A club deleted since the schedule was made is skipped and counted in the note.',
  ],
}
