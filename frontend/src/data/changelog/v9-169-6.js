export default {
  version: 'v9.169.6',
  date: '2026-12-03',
  // Above v9.169.5.1's sortKey (2026-12-03T21:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-03T21:30:00Z',
  title: 'BetterPosts: figures no longer break onto the next line in a downloaded post',
  items: [
    'A downloaded post could show a figure split over two lines, with the second half sitting on the player below, such as "38" with "(40)" under it on the Results with top performers layout. This mostly happened when the post was downloaded on a phone. Each line now sizes itself to its text when the picture is made, so it stays on one line.',
    'Scores, figures, overs, times and tags across every layout are now kept on one line.',
    'Long grade names on Results and Results with top performers get smaller to fit the column instead of being cut off, so TWENTY20 no longer shows as TWENTY2.',
    'On those two layouts the margin is shortened to fit beside the result tag, for example 7 WKTS or 23 RUNS, instead of BY 7 WICKE.',
    'Fixtures Headline on a story post keeps both columns inside the post, so the start times are no longer cut off at the right edge.',
    'Star of the Day fits a long surname to the space beside the photo instead of running off the post.',
    'Flyer leaves a little room either side of each row of surnames, so long names are no longer cut at the edge of a downloaded post. On a story post the smaller names now share one size and no longer break at a hyphen.',
  ],
}
