export default {
  version: 'v9.168.4',
  date: '2026-11-30',
  // Above v9.168.3's sortKey (2026-11-30T13:00:00Z). Check origin/main at merge time.
  sortKey: '2026-11-30T14:00:00Z',
  title: 'Fines: the Fines master no longer takes card payments',
  items: [
    'The Fines master can no longer take a Stripe or Square payment from a player. The Take card payment option, its QR code and the related text are gone from the BetterSelect Fines Paid screen, and the Card payments screen in BetterAdmin no longer mentions it. The Paid screen records a payment by hand, as before. A player can still pay their own fines and fees by card from their own page.',
  ],
}
