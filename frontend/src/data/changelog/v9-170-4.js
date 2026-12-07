export default {
  version: 'v9.170.4',
  date: '2026-12-04',
  // Above v9.170.3.3's sortKey (2026-12-04T00:20:00Z). Check origin/main at merge time.
  sortKey: '2026-12-04T00:30:00Z',
  title: 'Event registrations ask for adults and kids',
  items: [
    'Events: the public registration form now asks how many adults and how many kids are coming, in place of a single Number of people box. The total still counts against the event\'s capacity, and a ticketed event charges the ticket price for each person, adult or kid.',
    'Admins see each registration as, for example, "2 adults, 3 kids", with the event\'s adult and kid totals above the list. A manual RSVP takes adults and kids too, and editing either one updates the total.',
    'Registrations taken before this change only recorded a total, so they show as "4 people" and are counted separately as not split. Nothing is guessed. Edit one to record its adults and kids.',
  ],
}
