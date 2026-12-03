export default {
  version: 'v9.170.3',
  date: '2026-12-03',
  // Above v9.170.2's sortKey (2026-12-03T23:55:00Z). Check origin/main at merge time.
  sortKey: '2026-12-03T23:58:00Z',
  title: 'A stuck database read no longer hangs a deploy',
  items: [
    'A deploy no longer waits for ever behind a long database read left over from the old container. Start-up gives up on a locked table after 45 seconds, writes the session that is holding it to the log, and the container tries again until it gets through.',
    'Stopping the app now ends the database queries it started, so a restart does not leave a long read running to block the next start.',
    'The container now passes the stop signal on to the app, so a restart shuts it down properly instead of killing it after 10 seconds.',
  ],
}
