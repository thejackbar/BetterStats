export default {
  version: 'v9.174.11.2',
  date: '2026-12-15',
  // Above v9.174.11.1's sortKey (2026-12-15T07:30:00Z). Check origin/main at merge time.
  sortKey: '2026-12-15T08:00:00Z',
  title: 'Changing a running campaign\'s send time updates the Overview straight away',
  items: [
    'After you change the send time, time zone or the timing of an email in a running campaign, the Overview and the Recipients list now show the new next email time as soon as you save. Before, they kept showing the old time until the next background check, which could be ten minutes later, and the Overview did not reload at all until you refreshed the page.',
    'The Overview now reads its figures again each time you open the tab and after every save in Setup. Saving also tells you how many clubs had their next email time recalculated. It changes only the time shown and the time the email will go out. It sends nothing.',
  ],
}
