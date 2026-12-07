export default {
  version: 'v9.169.7',
  date: '2026-12-03',
  // Above v9.169.6.2's sortKey (2026-12-03T22:30:00Z). Check origin/main at merge time.
  sortKey: '2026-12-03T23:00:00Z',
  title: 'Records page opens straight away',
  items: [
    'The Records page now has its tabs ready. Batting, bowling, partnerships, all-rounders and team come from one record book that is built ahead of time, and the Club and Milestones tabs wait beside it, so opening the page or switching tab no longer waits on the database.',
    'The lists are rebuilt in the background after every sync and kept through a restart or a deploy. A club that changes its milestone steps sees the new Milestones list on the next visit.',
    'Changes made by hand, such as a typed game or an adjustment, show up within about five minutes. A player the club has hidden still disappears at once, and club admins still see the whole club. The figures are the same as before.',
  ],
}
