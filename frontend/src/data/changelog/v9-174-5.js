export default {
  version: 'v9.174.5',
  date: '2026-12-15',
  // Above v9.174.4's sortKey (2026-12-14T12:30:00Z). Check origin/main at merge time.
  sortKey: '2026-12-15T01:00:00Z',
  title: 'A segment keeps listing contacts who have unsubscribed',
  items: [
    'After you use Unsubscribe these, the segment no longer loses those people. It still counts them as matching, still shows the club, and lists each contact marked Unsubscribed, with the reason on hover, so you can find them again.',
    'Under the counts it now says how many will not be emailed and why, for example "0 reachable by email, 1 club, 3 will not be emailed (3 unsubscribed)". A contact who bounced or is on the suppression list is listed and counted the same way.',
    'Email these now and Unsubscribe these only count people who can actually be emailed. Sending is unchanged: campaigns, emails to a segment and the CSV export still leave out anyone who has unsubscribed.',
    'The same applies to every segment, so a segment\'s count can now be higher than before by the number of matching contacts who had unsubscribed.',
  ],
}
