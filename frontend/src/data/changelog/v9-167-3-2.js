export default {
  version: 'v9.167.3.2',
  date: '2026-11-30',
  // Above v9.167.3.1's sortKey (2026-11-30T05:00:00Z). Check origin/main at merge time.
  sortKey: '2026-11-30T07:00:00Z',
  title: "A bowler's over limit now comes from the grade's own games",
  items: [
    "The check for spells with more overs than a bowler may bowl no longer assumes 8 overs in a One Day game. It works out each grade's innings length from its own games and allows a fifth of it, so a 50-over grade allows 10 overs a bowler and a 40-over grade allows 8.",
    "Where a grade has too few full-length innings to tell, a spell is not flagged for its length at all. The other checks (more maidens than overs, all maidens with runs conceded) still apply.",
  ],
}
