export default {
  version: 'v9.169.6.1',
  date: '2026-12-02',
  // Above v9.169.6's sortKey. Check origin/main at merge time.
  sortKey: '2026-12-03T22:00:00Z',
  title: 'Card payments: cancelling at Stripe now says the user cancelled',
  items: [
    'If an admin clicks Connect Stripe and then Return to BetterSports instead of linking their account, the Card payments screen now says Stripe did not link your account because the user cancelled the Stripe Connect process. It used to repeat Stripe\'s own wording, The user denied your request, which read as if Stripe had refused.',
  ],
}
