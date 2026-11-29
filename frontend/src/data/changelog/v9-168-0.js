export default {
  version: 'v9.168.0',
  date: '2026-11-29',
  // Above v9.167.1.1's sortKey (2026-11-29T04:00:00Z). Check origin/main at merge time.
  sortKey: '2026-11-29T05:00:00Z',
  title: 'Pay the club by card, a Payments screen in BetterAdmin, and the captain marks next week after the game',
  items: [
    'BetterAdmin has a new Payments screen (sidebar, under Setup) where the club connects its own Stripe or Square account, or both. It shows whether each one is ready to take a payment, what is still missing, and lets the club finish Stripe setup, reconnect an older Square connection, pick a Square location or disconnect. Square is one connection for the club, shared with the BetterMerch till mirror and the fee import, and disconnecting says so first.',
    'A player who owes the club money now sees a Pay online block in the Club admin section of their page, but only if the club has BetterAdmin and has connected Stripe or Square. It lists membership, match fees and each squad\'s fines, with a tick box on each, and the buttons go to the club\'s own payment page. The amounts are worked out on the server from the fee and fines records, so the page cannot change the figure. When the player comes back from the payment page the balance updates by itself.',
    'The Fines master can take a card payment for a player from the Paid button in BetterSelect Fines. It shows a QR code and a link for the player to pay on their phone, waits for the payment, and records it in the squad\'s pot when it lands. The option only appears when the club has a Stripe or Square account connected. Paying by hand is unchanged.',
    'Card payments are recorded once however many times Stripe or Square reports them, and the club\'s own hand-typed payments are never touched. A payment shows in the player\'s fees or the squad\'s pot with Stripe or Square as the method, and can be voided in the usual place. Card payments start at $1.00.',
    'After a game the captain can mark next week\'s availability for the team that just played. A Next week, from the team card appears on the captain\'s own page for two days after the game, listing the squad with Available, Maybe and Unavailable for the next game dates. It needs the PIN switched on, and every change shows in Audit History as made by the captain.',
  ],
}
