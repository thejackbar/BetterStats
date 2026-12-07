export default {
  version: 'v9.168.1',
  date: '2026-11-30',
  // Above v9.168.0's sortKey (2026-11-30T10:00:00Z). Check origin/main at merge time.
  sortKey: '2026-11-30T11:00:00Z',
  title: 'Pay part of what you owe by card, and a payments report in BetterAdmin',
  items: [
    'When a player pays online, the amount to pay now starts at everything they owe. They can lower it to any amount from $1.00, and the page says what they will still owe. A part payment fills membership first, then match fees, then each squad\'s fines, and the balance drops by exactly what was paid. Over what is owed, or under $1.00, is refused. The Fines master can take any amount from $1.00 in the same way.',
    'BetterAdmin has a new Payments report in the sidebar. It lists every payment players made to the club for a period: this week, last week, this month, last month, this season, or a date range. Each row has the date, the player and their teams, what the payment was for and its reference, their membership tier, what they owe now, the amount, the merchant fee and the net the club received. You can filter by player name and by team, show card payments only, and export the list as a CSV.',
    'Card payments show the fee Stripe or Square actually took. If the processor has not posted a fee yet, the report says pending and leaves that payment out of the net until it does. Payments the club recorded by hand sit in the same list with no merchant fee. Square connections made before this release can still take payments, but need reconnecting before their fees can be read.',
    'The BetterAdmin screen for connecting Stripe and Square is now called Card payments, so it no longer shares a name with the member Payments screen.',
  ],
}
