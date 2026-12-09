export default {
  version: 'v9.167.4',
  date: '2026-11-30',
  // Above v9.167.3.2's sortKey (2026-11-30T07:00:00Z). Check origin/main at merge time.
  sortKey: '2026-11-30T09:00:00Z',
  title: 'A game with nothing recorded no longer counts in a player\'s season total',
  items: [
    'For a club that has loaded its own scorecards for a season, a player\'s matches for that season could read higher than the games we hold for him. The season total adds in the games Cricket Australia has that the club\'s file does not, and it counted a game for every player named in it even when nothing was recorded: no result, no score, no one batting or bowling. Ian Scott at Payneham read 12 for 2014/15 where Cricket Australia, the club\'s scorebook and the games list all say 10.',
    'Those games now stay out of the season total, the same as everywhere else. A fixture still to be played, or one Cricket Australia calls complete with nothing in the scorecard, is left out too. A game that was played and scored still counts for a player who was only named, and a player who batted, bowled or fielded keeps the game.',
    'Seasons that came from Cricket Australia\'s own totals are not touched. A player\'s Matches figure will drop by one for each such game in a season the club loaded itself. For Payneham that is six games for Ian Scott across 2010/11, 2011/12, 2014/15 and 2017/18, and other players have the same games.',
  ],
}
