export default {
  version: 'v9.171.2.1',
  date: '2026-12-07',
  // Above v9.171.2's sortKey (2026-12-07T14:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-07T15:00:00Z',
  title: 'The Selection Whiteboard loads less for clubs with a long history',
  items: [
    'The Whiteboard used to ask for every player the club has ever had, once for every team playing that day, and then hide the ones who had not played inside your "Played within" window. It now leaves those players out before sending, so a club with a long history loads a fraction of the data.',
    'Nothing changes on screen. Anyone picked in a team or a draft that day is still there, the pool count and the juniors, gender and squad controls read the same, and moving a player between teams works as before.',
    'Typing a name in the search box still finds anyone, including players who have not played for years. The first search of the day takes a moment longer while it looks through everyone, and the pool says so.',
  ],
}
