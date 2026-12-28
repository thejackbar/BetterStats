export default {
  version: 'v9.177.0.3',
  date: '2026-12-21',
  // Above v9.177.0.2's sortKey (2026-12-21T10:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-21T11:00:00Z',
  title: 'Season adjustments: editing one now moves it to another grade or season',
  items: [
    'Fixed: on the Adjustments tab, changing the Grade (or Season) of an existing season adjustment and clicking Update said it saved, but the adjustment stayed where it was. Only the numbers were saved.',
    'The edit now saves the grade and season you chose. Leaving the grade alone still keeps it, and choosing "Whole season" clears it. A grade from a different season is refused, and so is a move onto a grade that already has an adjustment for that player.',
  ],
}
