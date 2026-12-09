export default {
  version: 'v9.169.0.3',
  date: '2026-11-30',
  // Above v9.169.0.2's sortKey. Check origin/main at merge time.
  sortKey: '2026-12-01T12:00:00Z',
  title: 'Fines: the Fines master no longer takes card payments',
  items: [
    'The Fines master can no longer take a Stripe or Square payment from a player. The Take card payment option, its QR code and the related text are gone from the BetterSelect Fines Paid screen, and the Card payments screen in BetterAdmin no longer mentions it. The Paid screen records a payment by hand, as before. A player can still pay their own fines and fees by card from their own page.',
  ],
}
