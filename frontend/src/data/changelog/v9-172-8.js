export default {
  version: 'v9.172.8',
  date: '2026-12-08',
  // Above v9.172.7's sortKey (2026-12-08T13:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-08T14:00:00Z',
  title: 'Each campaign email can go to different people',
  items: [
    'Every email step now has a Sent to choice. The welcome can go to the Primary Club Admin, the next email to all Club Admins, and a later one to every contact at the club or to chosen roles.',
    'The campaign setting is now the default. A step that says Campaign default keeps using it, so existing campaigns behave exactly as before.',
    'Preview and activate shows who each step goes to, with the contact counts worked out under that step\'s own rule.',
  ],
}
