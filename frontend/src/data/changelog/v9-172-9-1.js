export default {
  version: 'v9.172.9.1',
  date: '2026-12-09',
  // Above v9.172.9's sortKey (2026-12-08T15:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-09T03:00:00Z',
  title: 'Player cards show the same figures as the player profile',
  items: [
    'A player card could show fewer matches, runs or dismissals than the player\'s profile. The profile adds scorecards we hold that Cricket Australia\'s season totals have not counted yet, and the card left them out. Cards now count them too, so a card and its profile read the same.',
    'The note under Matches on a profile could claim dozens of bowling spells "not counted yet" with no wickets in them. Cricket Australia often sends a season\'s wickets and runs without a spell count, and that was read as no spells at all. Spells are now only added when Cricket Australia has counted them, and the note only mentions wickets or runs that were actually missing.',
  ],
}
