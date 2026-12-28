export default {
  version: 'v9.176.1',
  date: '2026-12-18',
  // Above v9.176.0's sortKey (2026-12-18T09:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-18T12:00:00Z',
  title: 'Player Spotlight finds a player at the other clubs in the association',
  items: [
    'A player\'s page now has an Other clubs panel. It finds the same play.cricket profile at any other club in the association, with the games, runs and wickets they had there, and one click adds it.',
    'Profiles with a similar name at other clubs are listed apart as a guess to check before adding.',
    'Clubs whose records have not been read yet are only read when you press Check the other clubs. They are read a batch at a time and the list fills in as each one lands.',
    'A merge across clubs reads as the player\'s association record: their career at each club, then the association total. The download and the Stat Sheet show it club by club.',
    'Up to 10 profiles can now be read together, up from 6. Nothing is saved and no club\'s records change.',
  ],
}
