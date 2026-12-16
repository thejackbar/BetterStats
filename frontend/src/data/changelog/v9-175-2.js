export default {
  version: 'v9.175.2',
  date: '2026-12-16',
  // Above v9.175.1's sortKey (2026-12-16T23:30:00Z). Check origin/main at merge time.
  sortKey: '2026-12-16T23:45:00Z',
  title: 'BetterPosts: no more cut-off words when saving from a phone',
  items: [
    'Saving a post from a phone could cut the last letter or two off a name, a team or a heading that fitted on screen. Phones draw text slightly wider when they make the image. This is fixed on Signed Stamp, Polaroid, Milestone Cards, Match Cards, Top Performers, Match of the Round, Results, Team Sheet, Split Poster, Match Day Card and Round Cards, plus long surnames on both Clean Spotlight layouts and on the Team of the Week photo cards and ranked board.',
    'Those lines now size themselves with that extra width already allowed for, so the saved image matches the screen. Short words keep their size; only lines that were right on the edge come down a point or two.',
    'On Team Sheet in the 4:5 size, a heading like 1ST XI no longer runs into the first name of the XI in the saved image.',
  ],
}
