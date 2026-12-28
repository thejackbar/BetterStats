export default {
  version: 'v9.176.2',
  date: '2026-12-18',
  // Above v9.176.1's sortKey (2026-12-18T12:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-18T15:00:00Z',
  title: 'Player Spotlight reads a club on BetterCricket from its own records',
  items: [
    'When a club in the association is on BetterCricket, Player Spotlight now reads its players from the club\'s own records instead of play.cricket.com.au. That picks up the club\'s player merges, the history it has added and any corrections it has made.',
    'The figures match the club\'s public player profile: the same grades, the same seasons and the same rates.',
    'Players the club keeps off its public site, juniors it hides and anyone who asked to be removed are left out, the same as on the club\'s own site. A removal request now applies to the play.cricket record of every other club too.',
    'A profile the club merged into another player opens that player, so an old play.cricket link still finds them.',
    'Clubs on BetterCricket are marked in the club picker, and each profile, Other clubs row and download line says where its figures come from.',
  ],
}
