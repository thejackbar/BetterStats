export default {
  version: 'v9.169.2.1',
  date: '2026-12-01',
  // Above v9.169.2's sortKey. Check origin/main at merge time.
  sortKey: '2026-12-01T18:00:00Z',
  title: 'A girls\' grade is no longer read as the boys\' grade of the same name',
  items: [
    'Fixed: boys appearing under the Women\'s filter. Payneham has "U15 Red" ticked as Men\'s and Juniors and "U15 Red (Girls)" ticked as Juniors and Women\'s. We treated "(Girls)" as a sponsor\'s name and dropped it, so both read as "U15 Red" and their ticks were pooled. The boys\' grade then counted as Women\'s, and the girls\' grade as Men\'s.',
    'A bracket that says who plays (Girls, Boys, Women\'s, Men\'s, Ladies, Mixed, Masters and similar) now stays part of the grade\'s name. A sponsor\'s bracket, such as "B Grade (DXC Technology)", is still ignored, so one grade across several sponsors still counts as one.',
    'Nothing needs changing on Manage Grades. The grade ticks were right. StatLab, profiles, the leaderboard, records and milestones read them correctly from now on, and players do not need a gender set.',
  ],
}
