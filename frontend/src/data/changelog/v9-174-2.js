export default {
  version: 'v9.174.2',
  date: '2026-12-14',
  // Above v9.174.1's sortKey (2026-12-14T07:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-14T08:00:00Z',
  title: 'Add BetterAssociation users, the way a club adds a colleague',
  items: [
    'Users → BetterAssociation users now has an Add BetterAssociation user button. Enter a username and email, tick their workspaces, and they get an email to set their own password.',
    'If email is not set up, the invite link shows on screen so you can copy it and send it yourself.',
    'A BetterAssociation user logs straight in to BetterAssociation and sees it in the sidebar. They see nothing of any club.',
    'Someone with more than one workspace picks between them from the sidebar. They cannot switch into a workspace that is not ticked against them.',
    'Untick every workspace and they are told they no longer have access, and every screen refuses them until a workspace is ticked again.',
  ],
}
