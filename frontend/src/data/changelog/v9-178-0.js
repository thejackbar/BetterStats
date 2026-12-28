export default {
  version: 'v9.178.0',
  date: '2026-12-24',
  // Above v9.177.5.1's sortKey (2026-12-24T09:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-24T12:00:00Z',
  title: 'Campaigns: a Leave when rule, and removing one club',
  items: [
    'Better HQ: a Campaign can now have a "Leave when" segment. It is checked before every email. A club that matches is not enrolled, and a club already in the Campaign leaves with its remaining emails cancelled. It is optional and is not counted as reaching the goal.',
    'Better HQ: a club can be taken out of one Campaign by hand, from its history on Recipients. Its trial, its contacts and its other Campaigns are not changed, and it is not enrolled in that Campaign again.',
  ],
}
