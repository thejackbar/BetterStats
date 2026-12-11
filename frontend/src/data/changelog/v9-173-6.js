export default {
  version: 'v9.173.6',
  date: '2026-12-12',
  // Above v9.173.5.1's sortKey (2026-12-12T00:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-12T01:00:00Z',
  title: 'Campaigns have a searchable log of every email',
  items: [
    'Each campaign has a new Log tab. It lists every email the campaign sent, failed or skipped, newest first, grouped under a heading for each day.',
    'Each line shows the club, the contact and their email address, the step, the template that was used, the segment that chose that template (or "Default template"), the segment the club entered the campaign through, and the result, with delivery status for sent emails.',
    'Search by date range, club, contact (name or email), template, segment, step and result, in any combination. "Today", "Last 7 days" and "Last 30 days" are one tap. Every line shows its date and the time as hh:mm, and everything in the log (dates, times, the date filters and the CSV) is Perth, Western Australia time.',
    'Export CSV downloads whatever the filters are showing, so you can open it in a spreadsheet. Click a line to open that club\'s full history.',
    'In Preview and activate, the two choices are now "Any club which has ever met the criteria" and "Only new clubs meeting the criteria", and the second one is pre-selected so a campaign does not email today\'s clubs unless you pick the first. A single club now reads "The 1 club that qualifies now".',
  ],
}
