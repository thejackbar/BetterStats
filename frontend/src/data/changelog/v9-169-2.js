export default {
  version: 'v9.169.2',
  date: '2026-12-01',
  // Above v9.169.1.2's sortKey. Check origin/main at merge time.
  sortKey: '2026-12-01T16:00:00Z',
  title: 'StatLab finds each player\'s first hundred',
  items: [
    "StatLab's innings list and bowling spells can now be sorted by date, oldest or newest first. In a two-day game a player's first-innings score comes before their second.",
    "A new Per player setting keeps each player's first 1, 2, 3, 5 or 10 rows in the order you sorted. It works on the innings list, bowling spells, player season and player by grade tables.",
    "Put the two together to list each player's first hundred: innings of 100 or more, sorted by date oldest first, 1 each. Pick 1st Grade to get every player's first 1st Grade hundred. The filters apply first, so the row is the first hundred and not the first innings.",
    "New quick starts: First hundred for each player, Highest score for each player, and First five-for for each player.",
    "Ask BetterIQ can build the same reports when you ask for someone's first hundred or best season.",
    "A list sorted by date no longer shows the date twice in the table.",
  ],
}
