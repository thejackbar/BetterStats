export default {
  version: 'v9.178.2',
  date: '2026-12-24',
  // Above v9.178.1's sortKey (2026-12-24T15:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-24T18:00:00Z',
  title: 'Segments: a trial that was ended early',
  items: [
    'Better HQ: "Module trial" and "Club trial" have a new choice, "ended early". It matches a club whose trial was cut short: the end date was moved earlier, the module was removed while its trial was running, or the trial was cancelled. A trial that ran its full length does not match.',
    'Better HQ: use it as a Campaign\'s "Leave when" rule to take out clubs whose trial was ended, while clubs that finished their trial stay in and still get the emails timed for after it.',
    'Better HQ: extending the trial, starting a new one, or the club buying the module clears it. Early endings are recorded from this release on, so a trial ended before it does not match.',
  ],
}
