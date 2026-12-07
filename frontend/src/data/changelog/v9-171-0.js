export default {
  version: 'v9.171.0',
  date: '2026-12-07',
  // Above v9.170.18's sortKey (2026-12-07T10:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-07T11:00:00Z',
  title: 'Card deposits: see what each Stripe or Square deposit to the club\'s bank was made of',
  items: [
    'BetterAdmin has a new Card deposits screen in the sidebar. Stripe and Square pay card payments into the club\'s bank in batches, a few days later, less their fees. The screen lists each deposit for a period (this week, this month, this season or a date range, and Stripe, Square or both) with its arrival date, status, the card payments and fees in it, and the amount that reached the bank. It checks that each deposit\'s lines add up to that amount, and says if they do not.',
    'Open a deposit to see what it contained: each BetterCricket payment with who paid, what it was for, the amount less the processor\'s fee, and the net. That covers every card payment the club takes through BetterCricket, whoever made it: fees and fines from players, member portal fees from members who do not play, teamwear orders from parents, merch shop orders and event tickets from people outside the club. Each deposit says how many of its payments were for fees and fines, events, merchandise and teamwear. Refunds and fees show on their own lines. Sales the club took on the same Stripe or Square account outside BetterCricket show as Not from BetterCricket, so the lines still add up to the bank figure.',
    'The Payments report now lists every payment the club received, not only players\' fees and fines. Member portal fees, teamwear, merch shop orders and event tickets sit beside them, with a filter for each and a Type column in the CSV. The column is headed Paid by, since the payer may not be a player. Someone the club has no player or member record for, such as a shop customer or an event guest, shows no tier and no balance owing rather than a balance of zero.',
    'The Payments report has a new Deposit column. Each card payment shows the date of the deposit that carried it, that its deposit is on the way, or that it is awaiting deposit. Click the date to open that deposit. The column is in the CSV export too.',
    'Deposits are read from Stripe and Square every morning, and the Refresh button reads them straight away. A Square account connected before this release needs reconnecting once, on the Card payments screen, before its deposits can be read. Card payments keep working either way. A Stripe account that pays out by hand rather than on Stripe\'s automatic schedule shows its deposits, but Stripe does not list what each one contained.',
  ],
}
