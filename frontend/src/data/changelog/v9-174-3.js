export default {
  version: 'v9.174.3',
  date: '2026-12-14',
  // Above v9.174.2's sortKey (2026-12-14T08:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-14T09:00:00Z',
  title: 'Unsubscribe everyone in a segment, for when a committee asks not to be emailed',
  items: [
    'On the BetterAdmin Segments screen, a saved segment now has an Unsubscribe these button. It opts out every contact in the segment today from all BetterCricket emails and campaigns, as if each person had clicked the unsubscribe link.',
    'It shows how many contacts and clubs it would change, and who, before anything happens. It asks you to say why, keeps that reason on each contact and in the activity log, and only goes ahead with the count you were shown. If the segment changed in between, nobody is changed.',
    'It covers the people there now. Anyone added to those clubs later is a new contact and is emailed as usual, so a new committee that wants to hear from us can. To put one person back, turn Subscribed on from their own record, which clears the reason.',
    'Each contact\'s Directory record is marked as well, so a Directory refresh cannot bring them back subscribed.',
  ],
}
