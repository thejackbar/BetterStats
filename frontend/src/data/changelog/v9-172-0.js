export default {
  version: 'v9.172.0',
  date: '2026-12-07',
  // Above v9.171.4's sortKey (2026-12-08T01:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-08T02:00:00Z',
  title: 'Campaigns: planned runs of emails that stop when a club reaches the goal',
  items: [
    'BetterAdmin, Comms now has Campaigns. A campaign joins a segment, your templates and Email: pick the clubs, pick who at the club gets it, set the emails and when each one goes.',
    'Emails can be timed from when a club joins, from the previous email, or from the club\'s trial end, and a step can use a different template for clubs in a chosen segment.',
    'Before each email the campaign checks whether the club has reached its goal, who the current contact is and whether they have unsubscribed. A club that subscribes to a paid module is marked Goal reached and gets no more.',
    'Preview shows how many clubs qualify, how many people get the first email, and for each club who it goes to, when and with which template. You choose whether clubs that already qualify are included.',
    'Overview, Recipients, an individual history for each club and a Steps and templates report show how a campaign is doing and what each club is due next. For now it is available to BetterCricket staff only.',
  ],
}
