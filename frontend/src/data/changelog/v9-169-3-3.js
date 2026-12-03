export default {
  version: 'v9.169.3.3',
  date: '2026-12-03',
  // Above v9.169.3.2's sortKey (2026-12-02T14:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-03T01:00:00Z',
  title: 'Player Dashboard: How to pay now covers paying by card and by bank transfer',
  items: [
    'When a club takes card payments, the Club admin section of the Player Dashboard now has one How to pay area with two ways to pay: Pay online by card first, then Pay by manual bank transfer underneath. The bank details are tucked away by default and open with a caret, and close the same way, so the card option is the first thing a player sees.',
    'If both Stripe and Square are connected, the two buttons are now full width, tall, and one under the other with an "or" between them, so a thumb on a phone is much less likely to hit the wrong one. The Square button is outlined and the card button is filled, so they also look different.',
    'When a player owes only one thing, the tick box is gone. It is named once with its amount. The note about what is paid first only shows when there are several things owing. A club that does not take card payments sees the same bank details box as before.',
  ],
}
