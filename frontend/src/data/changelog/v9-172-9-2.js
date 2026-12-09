export default {
  version: 'v9.172.9.2',
  date: '2026-12-09',
  // Above v9.172.9.1's sortKey (2026-12-09T03:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-09T04:00:00Z',
  title: 'Log in buttons in our emails open your own club\'s sign-in',
  items: [
    'The Open BetterCricket button in the notification email sent people to a sign-in page that did not say which club it was for, and anyone already signed in as BetterCricket staff landed on the BetterCricket organisation instead of their club. It now opens the sign-in for your club, with the club\'s name on it.',
    'The trial emails (trial started, subscribed, import your history, haven\'t opened a module) and the emails our sales team sends with a log in button now open your club\'s own sign-in too.',
    'If you are already signed in at that club, the button takes you straight to the dashboard. The Choose what you are told about link at the bottom does the same and lands on the notification settings.',
  ],
}
