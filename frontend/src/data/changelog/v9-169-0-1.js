export default {
  version: 'v9.169.0.1',
  date: '2026-11-30',
  // Above v9.169.0's sortKey. Check origin/main at merge time.
  sortKey: '2026-12-01T10:00:00Z',
  title: 'Card payments: Connect Stripe now shows Stripe\'s own message when it refuses',
  items: [
    'Clicking Connect Stripe on the Card payments screen could answer with just Internal Server Error when Stripe turned the request down. The screen now shows what Stripe said, for example that Connect has not been switched on for the platform account, so the club or support can see what to fix.',
  ],
}
