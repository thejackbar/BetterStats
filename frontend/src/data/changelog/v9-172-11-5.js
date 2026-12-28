export default {
  version: 'v9.172.11.5',
  date: '2026-12-10',
  // Above v9.172.11.4's sortKey (2026-12-10T09:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-10T10:00:00Z',
  title: 'Merge Clubs works when the old club has members on its books',
  items: [
    'Merging a club whose players are linked to its member list no longer stops with a server error. The old club keeps its member rows, fees and contact details. Only the link to the player is cleared, and each one is kept in the audit log.',
  ],
}
