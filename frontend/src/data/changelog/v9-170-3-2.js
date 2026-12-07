export default {
  version: 'v9.170.3.2',
  date: '2026-12-04',
  // Above v9.170.3.1's sortKey (2026-12-03T23:59:00Z). Check origin/main at merge time.
  sortKey: '2026-12-04T00:10:00Z',
  title: 'Kept answers for clubs with many grades are saved again',
  items: [
    'A club with a lot of grades and seasons (Applecross Junior is one) could not have its Records and StatLab answers saved to the database, because the lookup key for them was too long to index. Every save failed in the log, and that club was rebuilt from cold after each update. The long keys are now stored in a short form, so those clubs keep their answers across an update like every other club.',
  ],
}
