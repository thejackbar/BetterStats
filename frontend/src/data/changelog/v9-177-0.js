export default {
  version: 'v9.177.0',
  date: '2026-12-20',
  // Above v9.176.3.1's sortKey (2026-12-18T18:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-20T09:00:00Z',
  title: 'Marketing and Service campaigns, and what happens when an admin has unsubscribed',
  items: [
    'A campaign is now Marketing or Service. Marketing never emails someone who unsubscribed. Service is for account and trial help with no promotion, and it still reaches a person who unsubscribed from marketing. It still stops for a bounce, a complaint, an exclusion or a suppressed address. Choosing Service shows a warning and is recorded in the audit log. The type shows in the campaign list, on the campaign, in the Log and in the CSV.',
    'When the person a Marketing email is meant for (for example the Primary Club Admin) has unsubscribed, the email now goes to the club\'s other Club Admins, then to the club\'s other contacts. The person who unsubscribed is never emailed, and still has their Skipped row. A club with no admin at all is not treated this way.',
    'Each email sent this way says why in the Log, the CSV Reason column and the club history, for example "The Primary Club Admin (x@y) has unsubscribed, so this went to the club\'s other Club Admins."',
    'Recipients and Overview now list clubs that match the entry criteria but have nobody who can be emailed, with the reason ("The only contact has unsubscribed", or "Every contact has unsubscribed or cannot be emailed"). Those clubs never enter a campaign and used to show nowhere.',
    'On /trial, once the emailed code is right, a person whose address had unsubscribed from marketing sees one optional, unticked line offering tips and news. Ticking it subscribes them again (the contact, the Directory copy and the audit log). Leaving it unticked keeps them unsubscribed and tags the contact trial_service_only, so a Service campaign can email that one person while their colleagues stay with the Marketing campaign. Registration is never blocked either way.',
    'The unsubscribe page for BetterCricket emails now says marketing stops, and that account and security emails such as sign-in codes and password resets still arrive. A contact who has unsubscribed says the same on their record.',
  ],
}
