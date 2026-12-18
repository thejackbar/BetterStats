export default {
  version: 'v9.176.2.1',
  date: '2026-12-18',
  // Above v9.176.2's sortKey (2026-12-18T15:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-18T15:30:00Z',
  title: 'Sync no longer stops on a player id that is already taken',
  items: [
    'Sync Now could stop with a "duplicate key" error on players. It happened when the player id sync works out for someone was already used: by a club that this club was once merged into, or by a player brought back when a merge was undone. Sync now carries on.',
    'A player brought back by undoing a merge gets their Cricket Australia id back on the next sync, so sync uses that record and does not make a second one.',
    'Claiming a fill-in player had the same fault and is fixed too.',
  ],
}
