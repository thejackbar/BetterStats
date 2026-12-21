export default {
  version: 'v9.174.11',
  date: '2026-12-15',
  // Above v9.174.10's sortKey (2026-12-15T06:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-15T07:00:00Z',
  title: 'A campaign\'s first email waits for the send time, and "only new clubs" means new today',
  items: [
    'A first email set to "0 days after the club joins" now goes out at the campaign\'s send time on the day the club joins, if that time is still ahead. If the send time has already passed, the club still gets it that same day, straight away, as soon as everything the email needs is ready, such as the picture of its home page (held for the picture up to the usual 24 hours). It is not pushed to the next day. Before, it went out within minutes of the club joining whatever the send time said. This applies to every club that joins, at activation or later.',
    'A later email set to "0 days after the previous email" still goes out straight after the previous one, as before.',
    '"Only new clubs meeting the criteria" now means clubs that started qualifying today, not only clubs that start after you press Activate. Clubs that were already qualifying at the start of today are left alone. The Preview shows how many clubs would join, how many are left alone, and the date and time each first email would go.',
    'The start of today is recorded just after midnight for the entry segment of every draft, running or paused rolling campaign. If there is no record for today (a campaign or segment created today, or a segment edited after midnight), the choice falls back to leaving every club that qualifies now alone, and the Preview says so.',
    '"Any club which has ever met the criteria" is unchanged.',
  ],
}
