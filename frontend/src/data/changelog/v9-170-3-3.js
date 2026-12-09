export default {
  version: 'v9.170.3.3',
  date: '2026-12-04',
  // Above v9.170.3.2's sortKey (2026-12-04T00:10:00Z). Check origin/main at merge time.
  sortKey: '2026-12-04T00:20:00Z',
  title: 'Default filter pages show progress and name what they are doing',
  items: [
    'All Clubs, REBUILD PUBLIC PAGES: the "Default filter pages" step is the longest part of a club (over three minutes for one club) and it used to report nothing until it finished. Each page it asks for now counts as progress, and the step line says which one it is on, for example "Default filter pages, now on records club".',
    'The bar now weights the steps by how long they take, so the default pages carry most of the club\'s share after the player pages instead of a twentieth of it.',
  ],
}
