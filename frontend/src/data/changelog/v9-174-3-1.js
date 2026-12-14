export default {
  version: 'v9.174.3.1',
  date: '2026-12-14',
  // Above v9.174.3's sortKey (2026-12-14T09:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-14T10:00:00Z',
  title: 'StatLab: the Not out filter now finds every not out',
  items: [
    'Fixed: with the Dismissal filter set to Not out, StatLab showed far fewer not outs than the Not Outs column. A player on 38 not outs read 4.',
    'The filter only matched the words "not out" on Cricket Australia scorecards. It missed retired not outs and retired hurt, and every not out on a scorecard your club entered, which has no dismissal text. It now uses the same not outs the column counts.',
    'The Bowled, Caught, LBW and other dismissal filters are unchanged.',
  ],
}
