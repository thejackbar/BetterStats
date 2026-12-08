export default {
  version: 'v9.172.3',
  date: '2026-12-08',
  // Above v9.172.2's sortKey (2026-12-08T05:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-08T07:00:00Z',
  title: 'Segments: days left in trial now counts calendar days, and "equal to"',
  items: [
    'A club that signs up today now has 14 days left, not 13. Days left counts calendar days in Perth, so a segment of "days left in trial equal to 14" is the clubs that signed up today.',
    'The same count is used by the Trial Summary, the {{trial_days_left}} merge variable and Campaign steps that go out a number of days before the trial ends.',
    'Segment number rules (days left, page views, engagement score and the season stats) now have an "equal to" option as well as "at least" and "at most".',
  ],
}
