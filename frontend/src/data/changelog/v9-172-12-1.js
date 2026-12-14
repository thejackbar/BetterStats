export default {
  version: 'v9.172.12.1',
  date: '2026-12-10',
  // Above v9.172.12's sortKey (2026-12-10T11:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-10T12:00:00Z',
  title: 'Merge Duplicates no longer rescans the club after each merge',
  items: [
    'Confirming a merge now takes the pair off the list straight away. Any other pair holding the record that was merged away goes too, and the kept player\'s card updates to show the merged games. Ignore and Bulk Approve work the same way.',
    'A Rescan link beside the pair count scans the club again when you want to pick up anything new.',
  ],
}
