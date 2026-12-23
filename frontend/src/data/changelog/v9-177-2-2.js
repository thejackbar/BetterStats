export default {
  version: 'v9.177.2.2',
  date: '2026-12-23',
  // Above v9.177.2.1's sortKey (2026-12-22T13:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-23T01:00:00Z',
  title: 'Modules paid outside Stripe stay recorded that way',
  items: [
    'Fixed: a module paid for by bank transfer could be recorded as billed through Stripe if the club also paid for another module by card. What the club can use and its renewal dates are not affected.',
  ],
}
