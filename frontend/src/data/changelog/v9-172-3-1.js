export default {
  version: 'v9.172.3.1',
  date: '2026-12-08',
  // Above v9.172.3's sortKey (2026-12-08T07:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-08T09:00:00Z',
  title: 'Import with overwrite now works on a match you switched to the CA scorecard',
  items: [
    'Fixed: an import with the overwrite setting failed with "Nothing imported" on a match where you had already picked Cricket Australia\'s scorecard in Card review over your own card. The old card still held the pairing, and a match can only have one.',
    'The imported card now replaces that old card. Everything on the old card is saved with the import, so Undo on the import puts it back as it was.',
    'If every game in an import fails, the message now says why for the first one instead of only saying a row failed.',
  ],
}
