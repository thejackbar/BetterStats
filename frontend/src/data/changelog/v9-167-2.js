export default {
  version: 'v9.167.2',
  date: '2026-11-29',
  // Above v9.167.1.1's sortKey (2026-11-29T04:00:00Z). Check origin/main at merge time.
  sortKey: '2026-11-29T05:00:00Z',
  title: 'Trial Summary: who the club admin is, repeat registrations, history, setup and player contacts',
  items: [
    'The Club column now shows the town and state, the club admin by first and last name, and how many club admin users the club has. If PlayHQ lists the admin on the club’s committee, their role (President, Secretary and so on) is shown. If PlayHQ lists a committee and the admin is not on it, it says Possibly not a committee member. If PlayHQ lists no committee for the club, it says there is nothing to check against.',
    'The Signed up column flags a club that registered for a trial more than once, for example a trial that ran out and then a second registration. It shows an amber Registered 2 times tag with the latest date, and the dates of every registration on hover. A new Registered again filter lists just those clubs.',
    'The Activity column now shows how many seasons of history the club holds, split into seasons from PlayHQ and seasons entered by hand or imported. It also shows how many setup steps the club has finished, and how many of its players have an email address and a mobile number on file (with how many email contacts were imported to Comms), or says none have been loaded.',
  ],
}
