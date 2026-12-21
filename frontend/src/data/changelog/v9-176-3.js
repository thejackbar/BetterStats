export default {
  version: 'v9.176.3',
  date: '2026-12-18',
  // Above v9.176.2.1's sortKey (2026-12-18T16:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-18T17:00:00Z',
  title: 'A club that registers again starts a campaign afresh',
  items: [
    'When a club\'s trial runs out and it registers again, a running campaign now treats it as a new signup. It joins at the first email, even if the campaign left it alone when it started or it already went through the campaign last time.',
    'If the club was still part-way through its earlier run, that run stops and its remaining emails show as cancelled. The earlier run and its history stay on the campaign.',
    'The log says the club registered again and on what date. Its emails get their own row on the Emails screen.',
  ],
}
