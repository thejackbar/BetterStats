export default {
  version: 'v9.173.5.1',
  date: '2026-12-12',
  // Above v9.173.5's sortKey (2026-12-11T23:00:00Z). Check origin/main at merge time.
  sortKey: '2026-12-12T00:00:00Z',
  title: 'Sign-up person variables can be edited on a contact, and read-only variables say so',
  items: [
    'Editing a contact\'s {{trial_signup_name}} or {{trial_signup_email}} now saves. Before, the box accepted the text and the save quietly threw it away. Clear the box to go back to the person who signed the club up.',
    'On a contact\'s record, the variables that are worked out automatically (trial days left, trial end date, the club page and season links) now show as automatic instead of offering a box that never saved.',
  ],
}
