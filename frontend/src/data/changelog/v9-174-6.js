export default {
  version: 'v9.174.6',
  date: '2026-12-15',
  // Above v9.174.5's sortKey (2026-12-15T01:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-15T02:00:00Z',
  title: 'Clubs on a trial are no longer sent automated emails',
  items: [
    'A club on a trial is no longer emailed the daily notification digest (the list of milestones and other things that have come up at the club). The notifications still appear in the app, and a club that subscribes is emailed as normal from that day.',
    'The six trial emails are stopped for every club: trial started, trial ending soon, trial ended, trial converted, no historical data, and a trialled module nobody has opened. They are no longer scheduled, and the switch for them on the Clubs screen has gone.',
    'The way to email a trial club is now a BetterAdmin Campaign. The sign-up verification code, password reset and invite emails, webinar emails and internal alerts to the team are not affected.',
    'The full wording of every stopped email is in docs/dev-notes/trial-emails-stopped.md.',
  ],
}
