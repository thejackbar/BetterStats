export default {
  version: 'v9.173.7',
  date: '2026-12-12',
  // Above v9.173.6.1's sortKey (2026-12-12T02:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-12T03:00:00Z',
  title: 'A running campaign can be edited',
  items: [
    'Every part of a campaign\'s setup can now be changed while it is running or paused: the name, goal, entry segment, who receives each email, the schedule, and the emails themselves. You no longer have to pause it first.',
    'Clubs already in the campaign carry on from where they are. If you add, remove or reorder emails, each club follows the email it is waiting for. Nobody is sent an email twice, and a new email added before a club\'s place is not sent to that club.',
    'Saving a running campaign asks first and lists what the change will do. The campaign has to stay sendable, so a change that would leave an email without a template or the campaign without an entry segment is refused and nothing is changed.',
    'If you change the entry segment, you choose whether the clubs that already qualify are enrolled or left alone, with only new clubs as the default. Switching to a recurring schedule never runs a past date on the spot.',
    'Results for an email you remove stay in Steps and templates, marked as removed.',
  ],
}
