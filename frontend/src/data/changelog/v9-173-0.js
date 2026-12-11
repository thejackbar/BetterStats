export default {
  version: 'v9.173.0',
  date: '2026-12-11',
  // Above v9.172.15's sortKey (2026-12-11T17:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-11T18:00:00Z',
  title: 'BetterPosts layouts tidied: names fit, labels stay on two lines, crests match',
  items: [
    'Opposition names, grounds and player names now get smaller to fit before they are ever cut short with "…". A cut only happens when a name still does not fit at the smallest readable size.',
    'Grade labels on fixtures and results posts sit on at most two lines, and every row on a post uses the same size, so the list reads as one set.',
    'An opposition named with its grade after a dash ("Kalamunda 4th XI - OD3") prints without the repeated grade on roundup posts, since the row already shows it. Ticking "opposition as club" now also takes off endings like "OD5" and "Senior Men".',
    'The round line on a post no longer prints the word COMPETITION when no competition is set.',
    'Dates and times from a synced fixture print as "Sat 12 Dec" and "12:30 PM" instead of "2026-12-12, 12:30".',
    'On the Split Poster lineup, STARTING and the outlined XI sit side by side and no longer run into each other.',
    'Where a lineup shows both club crests, the opposition crest is now the same size as yours.',
  ],
}
