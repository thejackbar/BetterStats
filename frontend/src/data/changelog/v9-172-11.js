export default {
  version: 'v9.172.11',
  date: '2026-12-09',
  // Above v9.172.10's sortKey (2026-12-09T06:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-09T07:00:00Z',
  title: 'Build club home page pictures from All Clubs',
  items: [
    'All Clubs has a Build home page pictures button. It draws, or redraws, the picture of each club\'s live home page for the clubs the filters are showing, and reports which were drawn, which are still waiting for data and which were skipped and why.',
    'The same thing is available as a script for a single club or all of them: python -m app.scripts.build_club_page_image --club SLUG, with --apply to draw.',
  ],
}
