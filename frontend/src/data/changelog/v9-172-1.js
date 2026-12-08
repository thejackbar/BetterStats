export default {
  version: 'v9.172.1',
  date: '2026-12-08',
  // Above v9.172.0's sortKey (2026-12-07T15:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-08T03:00:00Z',
  title: 'Segments can pick out club admins and the person running a trial',
  items: [
    'BetterCricket segments have two new rules: "Is a club admin" and "Is the club\'s primary admin". They pick out the people, where "Club primary admin" only says whether a club has one.',
    'A club can have several admins, so "Is a club admin" reaches all of them. "Is the club\'s primary admin" reaches the one person who runs the account.',
    'Add "Club trial is running now" and "Days left in trial" to reach the person conducting a trial. The audience follows the club: if the primary admin is changed, the next send goes to the new one.',
  ],
}
