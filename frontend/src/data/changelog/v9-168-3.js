export default {
  version: 'v9.168.3',
  date: '2026-11-30',
  // Above v9.168.2's sortKey (2026-11-30T12:00:00Z). Check origin/main at merge time.
  sortKey: '2026-11-30T13:00:00Z',
  title: 'Card payments: link the club\'s own Stripe account by logging in to it',
  items: [
    'Connect Stripe on the Card payments screen no longer creates a new Stripe account for the club under BetterCricket\'s Stripe account. The admin now logs in to the Stripe account the club already has and approves it. The account stays the club\'s own, with its own dashboard, bank account and Stripe fees, and card payments land in it directly.',
    'Disconnect withdraws BetterCricket\'s access and leaves the club\'s Stripe account exactly as it was. One Stripe account cannot be linked to two clubs. If Stripe turns the login down, or the admin cancels, the screen says why.',
  ],
}
