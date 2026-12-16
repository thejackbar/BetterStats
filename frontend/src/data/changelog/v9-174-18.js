export default {
  version: 'v9.174.18',
  date: '2026-12-16',
  // Above v9.174.17.1's sortKey (2026-12-16T20:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-16T21:00:00Z',
  title: 'Fix a blank how-out, and find your partnerships of 0',
  items: [
    'Where Cricket Australia\'s card has a batter out with no how-out, or the wrong one, a club admin can now enter it from the scorebook. Open the match and press Edit how out under the innings. The line shows on your scorecard marked (club), and a batter out for 0 now counts as a duck.',
    'Your typed how-out stays through Sync Now and a Full Rebuild. Use Cricket Australia\'s line to put the card back as it was.',
    'StatLab filters: a filter with no number used to show a grey 0 that looked typed in, and the filter was quietly left out. The box now reads "number", turns amber, and a note says the filter is not being used until you type a value. Typing 0 works.',
    'The sort buttons now read Highest first and Lowest first, and the row limit reads Bottom 100 when you sort lowest first (Newest first and First 100 when sorting by date).',
    'New quick start under Partnerships: Partnerships of 0, newest first. Partnerships can also be sorted by date.',
  ],
}
