export default {
  version: 'v9.169.4.6',
  date: '2026-12-03',
  // Above v9.169.4.5's sortKey (2026-12-03T19:30:00Z), below v9.169.5's (2026-12-03T20:00:00Z).
  sortKey: '2026-12-03T19:45:00Z',
  title: 'Player pages for the top players open straight away',
  items: [
    'The players shown on the club home page (the top batters, the top bowlers and the players closest to a milestone) now have their profile pages ready. Clicking one opens it straight away instead of taking several seconds.',
    'Each page is refreshed in the background after every sync, and it is checked against the club\'s privacy settings every time it is opened. A player who is hidden or has asked to be removed still disappears at once.',
    'Changes you make by hand, such as a typed game or an adjustment, show up within about five minutes. Club admins always see the live figures. The figures are the same as before.',
  ],
}
