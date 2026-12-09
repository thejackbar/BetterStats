export default {
  version: 'v9.170.5',
  date: '2026-12-04',
  // Above v9.170.4's sortKey (2026-12-04T00:30:00Z). Check origin/main at merge time.
  sortKey: '2026-12-04T00:40:00Z',
  title: 'Venue records in StatLab and Ask BetterIQ',
  items: [
    'StatLab has a new Record by venue report under Match. It lists the club\'s wins, losses and draws at every ground it has played at, busiest first, with the first and last game there.',
    'Every StatLab table now has a Venue filter. Pick a ground from the list or type part of a name, so "Ray Marshall" takes in every oval there. Use it on Player career to see who scores runs or takes wickets at a ground, or on the innings and spell lists to see each knock or spell there.',
    'Record by venue takes the other filters too. Pick a grade, season or opposition to narrow it, or pick a player to see the side\'s record at each ground with them in it.',
    'A game we hold with no team named (hand-typed, or imported without one) counts as a match under Unknown, since its result cannot be read. A game whose scorecard names no ground is listed as Venue not recorded so the totals still add up.',
    'The match list now shows each game\'s venue.',
    'Ask BetterIQ now answers venue questions, such as "what is our record at Ray Marshall Park" or "who bats well at the ground for Saturday", from the same StatLab reports, with a Send to StatLab button for the full table.',
  ],
}
