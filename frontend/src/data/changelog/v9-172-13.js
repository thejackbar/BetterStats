export default {
  version: 'v9.172.13',
  date: '2026-12-11',
  // Above v9.172.12.2's sortKey (2026-12-11T09:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-11T15:00:00Z',
  title: 'Fix missing extras on a synced card, tick a hat-trick, and 10 wickets in a match',
  items: [
    'Some older Cricket Australia cards are missing an innings\' extras, so the total is short (the book says 125, the card says 96). A club admin can now press EDIT on the Extras line of a synced scorecard and enter the extras from the scorebook, as a split or just a total. Your figure shows on your club\'s scorecard, marked as the club\'s figure, and counts in your team records. Players\' figures do not change, and Use Cricket Australia\'s figure puts the card back.',
    'A scorecard cannot show a hat-trick, so a club admin can now tick one on the match page. Bowlers who took three or more wickets in an innings are listed under Hat-Tricks. Ticking one adds a Hat Trick honour to the player, linked to that match, and tags them on the scorecard. If you already typed that hat-trick into their honours, the tick links to it instead of adding a second one.',
    '10 wickets in a match is now recognised automatically. After each sync, any of your players with 10 or more wickets across both innings of a match gets a "10 Wickets in a Match" honour with the figures, such as 10/87 (6/40 & 4/47). If you delete one, it stays deleted. An honour you typed yourself is kept and linked, never duplicated.',
  ],
}
