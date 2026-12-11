export default {
  version: 'v9.172.12.2',
  date: '2026-12-11',
  // Above v9.172.12.1's sortKey (2026-12-10T12:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-11T09:00:00Z',
  title: 'Partnerships typed into the fall of wickets keep their batters',
  items: [
    'On some older cards the Partnerships panel showed each stand\'s runs but no batters after you entered the fall of wickets. These are cards where Cricket Australia holds a player under a different id from the one your club has. The stats sync already matched those players by full name, and the fall of wickets editor now does the same, so each stand is stored against the right player and shows their name and score.',
    'Cards saved before this fix show the batters again once you open the fall of wickets and save it again.',
  ],
}
