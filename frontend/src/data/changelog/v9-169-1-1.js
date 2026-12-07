export default {
  version: 'v9.169.1.1',
  date: '2026-12-01',
  // Above v9.169.1's sortKey. Check origin/main at merge time.
  sortKey: '2026-12-01T14:00:00Z',
  title: 'Leaderboards and Records load quickly again',
  items: [
    "Leaderboards and Records had slowed to 10 seconds or more for a lot of clubs since excluding a match from career stats arrived in v9.162. The check for excluded matches now runs only for a club that has excluded one, and a club's leaderboards and record book load in about a second again.",
    "Working out reserve games for each season is also much quicker, which speeds up the same pages along with StatLab and milestones.",
    "Every figure is the same as before. Only the time it takes to show them has changed.",
  ],
}
