export default {
  version: 'v9.167.3.1',
  date: '2026-11-30',
  // Above v9.167.3's sortKey (2026-11-30T03:00:00Z). Check origin/main at merge time.
  sortKey: '2026-11-30T05:00:00Z',
  title: 'Bowling records skip figures that cannot be right',
  items: [
    'Ask BetterIQ no longer gives a bowling spell as a record when its figures break a rule of the game: more maidens than overs, every over a maiden while runs were conceded, or more overs than a bowler may bowl in the match type (4 in a T20, 8 in a One Day game). It names the best spell that adds up, then lists the ones it left out and why, so the scorecards can be fixed.',
    'The Send to StatLab button opens the bowling spells table with Figures that add up only switched on, so it leads with the same spell as the answer. Switch it off to see every spell. A spell that does not add up is marked in the table with what is wrong, and nothing in the scorecard is changed.',
  ],
}
