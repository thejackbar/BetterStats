export default {
  version: 'v9.178.2.2',
  date: '2026-12-31',
  // Above v9.178.2.1's sortKey (2026-12-24T20:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-31T06:00:00Z',
  title: 'Undoing a player merge no longer stops later syncs',
  items: [
    'Undoing a player merge could stop every later sync for the club, if that player had also played for another club on BetterStats. The sync now recognises the player and carries on, and clubs already caught by this will sync again without anyone fixing the player by hand.',
    'Undoing a player merge now puts back the exact Cricket Australia id the player had, or leaves it empty for a player the club added by hand.',
    'Better HQ: a scheduled sync that failed part way stayed on the Usage page as running, for days in one case. It is now closed straight away and its error is kept on the sync record.',
    'Better HQ: Current Background Processes has a Cancel button on each club sync. A sync that is no longer going is marked "not running" and has a Clear button.',
    'Better HQ: Cancel Sync on All Clubs now works on a sync that has already stopped. Before, it asked the sync to stop and nothing happened.',
  ],
}
