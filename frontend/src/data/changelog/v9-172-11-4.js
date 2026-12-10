export default {
  version: 'v9.172.11.4',
  date: '2026-12-10',
  // Above v9.172.11.3's sortKey (2026-12-09T10:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-10T09:00:00Z',
  title: 'Merging two clubs that share players works again',
  items: [
    'Merge Clubs no longer stops with a server error when the two clubs have players in common. A player on both clubs\' books is now merged into one record, matched on their Cricket Australia or PlayHQ id.',
    'If one pair of players can\'t be merged, the rest of the club merge still finishes. That player is moved across unmerged and listed so you can merge them by hand.',
  ],
}
