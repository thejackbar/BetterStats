export default {
  version: 'v9.178.1',
  date: '2026-12-24',
  // Above v9.178.0's sortKey (2026-12-24T12:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-24T15:00:00Z',
  title: 'Segments: one module\'s trial, and "is not"',
  items: [
    'Better HQ: Segments has a new condition, "Module trial". Pick a module and whether its trial is running now, expired, or not on record. It reads that module\'s own trial, so it can find a club whose BetterStats trial was ended while its other modules are still on trial. "Club trial" cannot, because it reads the club as a whole.',
    'Better HQ: "Club trial", "Module trial", "Customer status", "Directory status", "Club state", "Association" and "Country" can now be set to "is not" as well as "is". "Is not" matches every other club, including clubs the condition has no answer for.',
    'Better HQ: the "Club trial" choices now read "running now" and "expired", so they make sense after "is not". Saved segments are unchanged.',
  ],
}
