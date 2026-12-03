export default {
  version: 'v9.169.5.1',
  date: '2026-12-03',
  // Above v9.169.5's sortKey (2026-12-03T20:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-03T21:00:00Z',
  title: 'Fantasy competition start can be set after rounds were confirmed automatically',
  items: [
    'Fixed: a club that set up fantasy early and planned to launch after Christmas saw "The start can\'t be moved now: 8 rounds already confirmed; teams already have points", with no teams playing. Finished rounds are confirmed overnight on their own, and that writes player points. We counted those as teams.',
    'Now only what people did locks the start: a team that has played a round, a transfer, a head-to-head draw, or a score typed in by hand. The message names which one.',
    'Rounds confirmed with no teams in them are cleared when you save a start, and the competition opens for teams again. The card says how many will be cleared before you save. A team that registered after those rounds keeps its free transfers and starts from round 1.',
  ],
}
