import { CAP } from '../../lib/capabilities'
import ModuleLayout from './ModuleLayout'

// BetterStats — the Core data engine as its own module surface. The tools are
// organised into GROUPS: the surface home shows one card per group, each group
// card opens a page listing its tools, and the sidebar flattens the same groups
// into headed sections for quick access. One source of truth, three views.
// URLs of the tools themselves are unchanged — only the surrounding chrome moved.
export const GROUPS = [
  {
    key: 'data',
    label: 'Club Data',
    icon: 'fixtures',
    desc: 'Your matches, players and seasons, plus bringing player contacts in.',
    items: [
      { to: '/admin/games', label: 'Matches', icon: 'fixtures', cap: null, desc: 'Every game and its scorecard.' },
      { to: '/admin/players', label: 'Players', icon: 'player', cap: CAP.MANAGE_PLAYERS, exact: true, desc: "The club's player register and profiles." },
      { to: '/admin/players/import', label: 'Import Players', icon: 'plus', cap: CAP.MANAGE_PLAYERS, desc: 'Bring players in from PlayHQ with their emails, phone numbers and contact details.' },
      { to: '/admin/seasons', label: 'Seasons', icon: 'ladders', cap: null, desc: 'Seasons, grades and their setup.' },
      { to: '/admin/families', label: 'Families', icon: 'teams', cap: CAP.MANAGE_FAMILIES, desc: 'Group related players into family groups.' },
    ],
  },
  {
    key: 'ingest',
    label: 'Data Import',
    icon: 'plus',
    desc: 'Pull in, upload and hand-enter your match data and records.',
    items: [
      { to: '/admin/sync', label: 'Data Sync', icon: 'reset', cap: CAP.RUN_SYNC, desc: 'Pull the latest games and stats, or bring a history in from CricketStatz.' },
      { to: '/admin/import', label: 'Import Stats', icon: 'sheet', cap: CAP.MANAGE_MANUAL_ENTRIES, desc: 'Load historical stats from a file.' },
      { to: '/admin/upload-scorecard', label: 'Upload Scorecard', icon: 'sheet', cap: CAP.MANAGE_MANUAL_ENTRIES, desc: 'Read an old paper scorecard from a photo.' },
      { to: '/admin/manual-entries', label: 'Manual Entries', icon: 'list', cap: CAP.MANAGE_MANUAL_ENTRIES, desc: "Hand-enter a game we can't sync." },
      { to: '/admin/milestones', label: 'Milestones', icon: 'check', cap: CAP.MANAGE_MILESTONES, desc: 'Review and manage player milestones.' },
      { to: '/admin/partnerships', label: 'Partnership Records', icon: 'teams', cap: CAP.MANAGE_AWARDS, desc: 'Check and fix partnership records.' },
      { to: '/admin/premierships', label: 'Premierships', icon: 'check', cap: CAP.MANAGE_AWARDS, desc: 'Tag a match as a grand final, a final or a normal game so premierships are written for it.' },
    ],
  },
  {
    key: 'tidy',
    label: 'Clean Your Data',
    icon: 'grip',
    desc: 'Merge duplicate players, grades, opposition clubs and venues, fill in missing captains, and add fill-in players\' figures.',
    items: [
      { to: '/admin/card-review', label: 'Card Review', icon: 'list', cap: CAP.MANAGE_MANUAL_ENTRIES, desc: 'Choose, match by match, whether the site shows the Cricket Australia scorecard or the club\'s own.' },
      { to: '/admin/player-games', label: 'Player Games', icon: 'list', cap: CAP.MANAGE_MANUAL_ENTRIES, desc: 'List a player\'s games for a season, with his batting and bowling and whether each one counts, to check against your own records.' },
      { to: '/admin/merge', label: 'Merge Players', icon: 'teams', cap: CAP.MANAGE_MERGES, desc: 'Combine duplicate player records into one.' },
      { to: '/admin/grades', label: 'Grades & Competitions', icon: 'grip', cap: CAP.MANAGE_MERGES, desc: 'Group grades into competitions and order them, label grades by type, and merge grades that are the same competition under different names.' },
      { to: '/admin/venues', label: 'Venues', icon: 'grip', cap: CAP.MANAGE_MERGES, desc: 'Type in grounds the scorecards left out, fix ones typed wrong, and merge grounds spelt two ways.' },
      { to: '/admin/opposition', label: 'Opposition', icon: 'grip', cap: CAP.MANAGE_MERGES, desc: 'Merge opposition clubs that show under two names, so player profiles and BetterIQ count them as one.' },
      { to: '/admin/fill-ins', label: 'Fill-in Players', icon: 'player', cap: CAP.MANAGE_PLAYERS, desc: 'Paste a match link and add a fill-in player\'s runs, wickets and catches from that game to your stats.' },
      { to: '/admin/captains', label: 'Captains', icon: 'teams', cap: CAP.MANAGE_MERGES, desc: 'Pick the captain for games whose scorecard names none, so captain records and BetterIQ count them.' },
    ],
  },
  {
    key: 'records',
    label: 'Records & content',
    icon: 'check',
    desc: 'Awards, yearbooks and the extras on your site.',
    items: [
      { to: '/admin/awards', label: 'Awards', icon: 'check', cap: CAP.MANAGE_AWARDS, desc: 'Record club awards and honours.' },
      { to: '/admin/award-definitions', label: 'Award Types', icon: 'settings', cap: CAP.MANAGE_AWARDS, desc: 'Set up the award categories your club uses.' },
      { to: '/admin/yearbook', label: 'Yearbooks', icon: 'sheet', cap: CAP.MANAGE_YEARBOOKS, desc: 'Write and publish season yearbooks.' },
      { to: '/admin/reports', label: 'Saved Reports', icon: 'ladders', cap: CAP.MANAGE_REPORTS, desc: 'Your saved stat reports.' },
      { to: '/admin/sponsors', label: 'Sponsors', icon: 'share', cap: CAP.MANAGE_SPONSORS, desc: 'Manage the sponsors shown on your site.' },
      { to: '/admin/player-dashboard', label: 'Player Dashboard', icon: 'player', cap: CAP.MANAGE_SETTINGS, desc: 'The page each player opens with your link: switch it on, set the PIN and the club site button, and choose what it shows.' },
      { to: '/admin/player-registrations', label: 'Registrations', icon: 'player', cap: CAP.MANAGE_PLAYERS, desc: 'People who added themselves on the Player Dashboard: past players, parents, volunteers and supporters to welcome and follow up.' },
      { to: '/admin/player-cards', label: 'Player Cards', icon: 'player', cap: CAP.MANAGE_SETTINGS, desc: 'Collectable cards for your players: switch them on, set the weekly packs and choose who is in.' },
      { to: '/admin/club-room', label: 'Club Room Mode', icon: 'tv', cap: CAP.MANAGE_CLUB_ROOM, desc: 'Set up a TV slideshow of sponsors, fixtures, lineups and more.' },
    ],
  },
]

// The sidebar flattens the groups: Overview, then a heading + its tools per group.
export const NAV = [
  // Non-exact so Overview stays highlighted on the group pages
  // (/admin/betterstats/:group) too — no tool route is nested under this path.
  { to: '/admin/betterstats', label: 'Overview', icon: 'overview', cap: null },
  ...GROUPS.flatMap(g => [
    { heading: g.label },
    ...g.items.map(({ to, label, icon, cap, exact }) => ({ to, label, icon, cap, exact })),
  ]),
]

export default function BetterStatsLayout({ children, title, caption, actions }) {
  return (
    <ModuleLayout moduleName="Stats" nav={NAV} title={title} caption={caption} actions={actions}>
      {children}
    </ModuleLayout>
  )
}
