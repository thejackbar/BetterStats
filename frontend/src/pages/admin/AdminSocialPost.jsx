import { useState, useEffect, useRef, useCallback, useMemo, useLayoutEffect } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import ImageEditorModal from '../../components/ImageEditorModal'
import Dropdown from '../../components/Dropdown'
import ModuleLockup from '../../components/ModuleLockup'
import { moduleBrand } from '../../lib/moduleBrand'
import { Icon } from './betterselect/ui'
import PostEditorShell from '../../components/admin/socialpost/PostEditorShell'
import SelectionInspector from '../../components/admin/socialpost/SelectionInspector'
import MediaLibraryPanel from '../../components/admin/socialpost/MediaLibraryPanel'
import HeroFocusControl from '../../components/admin/socialpost/HeroFocusControl'
import { TOOL_TITLE } from '../../components/admin/socialpost/ToolRail'
import StartScreen from '../../components/admin/socialpost/StartScreen'
import { SaveTemplateDialog, TemplatesMenu, TemplateSyncNote, timeAgo } from '../../components/admin/socialpost/SavedTemplates'
import MobileQuickPost from '../../components/admin/socialpost/MobileQuickPost'
import { CompetitionLineupBox, CompetitionLinkInput, CrestLibrary, PlayhqNotice, SkippedNote, TotwClubCap, COMPETITION_LINK_HELP, smallestCap, WeekendList } from '../../components/admin/socialpost/CompetitionControls'
import AssociationRoundPicker from '../../components/association/AssociationRoundPicker'
import { gradeSlides } from '../../lib/associationRound'
import TextPanel from '../../components/admin/socialpost/panels/TextPanel'
import ShapesPanel from '../../components/admin/socialpost/panels/ShapesPanel'
import ClubDataPanel from '../../components/admin/socialpost/panels/ClubDataPanel'
import LayersPanel from '../../components/admin/socialpost/panels/LayersPanel'
import SponsorsPanel from '../../components/admin/socialpost/panels/SponsorsPanel'
import EffectsPanel from '../../components/admin/socialpost/panels/EffectsPanel'
import { api, setPublishingContext } from '../../lib/api'
import { pickHero } from '../../lib/playerShots'
import {
  T1_HeroList, T2_CardGrid, T3_SideNumbered, T4_BattingOrder,
  T5_Brutalist, T6_Diagonal, T7_CaptainSpotlight, T8_Mosaic, T9_Flyer, T10_TeamSheet,
  C1_CaptainAnnounce, C2_TossWon, C3_ManOfMatch, C4_FinalScore,
  SC1_Broadcast, SC2_Brutalist, SC3_Dashboard,
  PALETTES, orgAccent, orgAccent2, orgToPalette, featuredOf, heroSrcOf, DEFAULT_HERO_FOCUS, LINEUP_MAX,
} from '../../social/cricket-templates'
import {
  FixtureList, FixtureHype, FixtureGrid, FixtureBoard, FixtureHeadline, FixtureSchedule,
  ResultMarginHero, ResultBroadcast, ResultVersusColumns, ResultStar, ResultInningsBars, ResultTicket, ResultSummary,
  ResultsList, ResultsListLeaders, ResultsScoreboard, ResultsRecord, ResultsHeadline, ResultsBoard, ResultsSplit,
  DEFAULT_FIXTURES, DEFAULT_RESULTS, perfKeys,
} from '../../social/round-templates'
import { SplitPoster, autoPanelColor } from '../../social/split-template'
import { LineupCard, LINEUP_CARD_DEFAULTS, cardWashDefault } from '../../social/lineup-card-template'
import { ResultGlass, GLASS_DEFAULTS, GLASS_FOCUS, GLASS_POSITIONS } from '../../social/result-glass-template'
import { ResultsCards } from '../../social/results-cards-template'
import { RoundCover } from '../../social/round-cover-template'
import { ResultHighlights, HIGHLIGHTS_FOCUS } from '../../social/highlights-cover-template'
import { GiantType } from '../../social/giant-type-template'
import { MatchDayV, GamedayEcho, GameDayCard, SquadCollage, COLLAGE_MAX, FinalScoreV, FixturesEcho, ResultsEcho, ColourPopSpotlight, ColourPopAnnounce, DESIGN_PANEL_ALIAS } from '../../social/design-templates'
import { DesignLadder, HeadToHead, StatLeaders } from '../../social/design-templates-3'
import { CleanMatchDay, CleanFinal, CleanSpotlight, CleanPlayerOfMatch, CleanFixtures, CleanResults, DESIGN_PANEL_ALIAS_MIN } from '../../social/minimal-templates'
import { SquadCards } from '../../social/squad-cards-template'
import StandingsControls from '../../components/admin/socialpost/StandingsControls'
import SeasonReviewControls from '../../components/admin/socialpost/SeasonReviewControls'
import { SignedStamp, QuoteCard, Birthday, SquadUpdate, Countdown, StatHero, CoinToss, BigNumber, TheOval, SplitFinal, NumberedList, DESIGN_PANEL_ALIAS_2 } from '../../social/design-templates-2'
// Which built-in layout's Content panel (and props) each design layout shares.
const DESIGN_ALIAS = { ...DESIGN_PANEL_ALIAS, ...DESIGN_PANEL_ALIAS_2, ...DESIGN_PANEL_ALIAS_MIN }
// The design layouts that can show our past results against the one opponent.
const PAST_TEMPLATES = ['DL1', 'DL2', 'DL8', 'DL9', 'DL20', 'DL24', 'DL3', 'DL19', 'DL25', 'DL16', 'DL22']
// The roundups put each row's last results beside that row's opponent.
const PAST_ROUND_TEMPLATES = ['FX1', 'FX2', 'FX3', 'FX4', 'FX5', 'FX6', 'RR1', 'RR2', 'RR3', 'RR4', 'RR5', 'RR6', 'RR7', 'RR8', 'DL4', 'DL5', 'DL28', 'DL29']
// What a roundup row is looked up by: the club (not the team) and, when asked, the row's grade.
// The older built-in layouts with one opponent take past results as a block on
// top of the layout (Club data, "Past results v opponent"), placed for them.
const PAST_BLOCK_TABS = ['lineup', 'result', 'toss', 'motm']
const isPastBlock = (it) => it && it.type === 'data' && it.kind === 'past'
// Where the strip goes on a layout whose sponsor-slot default would sit on its
// own content, by post shape (measured from the layouts: Toss's gap between
// FIRST and the date row, Result · Classic's band between the score row and
// Top Performers, which is the same at every size).
const PAST_BLOCK_SPOTS = {
  C2: { square: { y: 762 }, portrait: { y: 962 }, story: { y: 1300 } },
  // Result · Classic has no free band, so it makes one: with the strip on, the
  // Top Performers panels start PAST_ROOM_C4 lower and the strip sits in the gap.
  C4: { square: { y: 312, h: 64 }, portrait: { y: 312, h: 64 }, story: { y: 312, h: 64 } },
}
const PAST_ROOM_C4 = 76
const shapeOf = (w, h) => (h <= w ? 'square' : h / w > 1.5 ? 'story' : 'portrait')
// What the chips beside a roundup row show, the club's choice (socials_style.round_chips):
// the team's recent form in its grade, its record against that row's opponent in
// the same grade, or nothing. Head to head is always one team's games, never the
// whole club's, because a 1st grade row is about the 1st grade side.
const ROUND_CHIPS = ['form', 'h2h', 'off']
const cleanRoundChips = (v) => (ROUND_CHIPS.includes(v) ? v : 'form')
const lc = (v) => String(v || '').trim().toLowerCase()
// One answer per key. A form answer also hangs off the round day, the opponent and
// the row's own result (on a Results post it is the newest chip).
const rowPastKey = (r, mode) => (mode === 'form'
  ? `form|${lc(r.grade)}|${r.day || ''}|${lc(r.oppClub || r.opp)}|${r.outcome === 'W' || r.outcome === 'L' ? r.outcome : ''}`
  : `h2h|${lc(r.oppClub || r.opp)}|${lc(r.grade)}`)
import { MilestoneCards, MilestoneBoard, MILESTONE_MAX } from '../../social/milestone-templates'
import { ReviewWrap, ReviewPerformers, ReviewPlayer, ReviewMatch, ReviewResults, ReviewLeaders, ReviewMilestones, ReviewLadder, ReviewFixtures } from '../../social/round-review-templates'
import { reviewPost } from '../../social/roundReviewPost'
import { SpotlightCard, SpotlightSheet, SpotlightSeasons } from '../../social/player-spotlight-templates'
import { spotlightPost, parseProfiles, profilesParam } from '../../lib/associationPlayer'
import SpotlightControls from '../../components/admin/socialpost/SpotlightControls'
import { SEASON_COMPONENTS } from '../../social/season-review-templates'
import { SLIDES as SEASON_SLIDES, SLIDE_IDS as SEASON_IDS, seasonPost, defaultDeck, slideOf as seasonSlideOf, slideByKey as seasonSlideByKey, seasonStart, periodKey as seasonPeriodKey, ROWS_MIN as SR_ROWS_MIN, ROWS_MAX as SR_ROWS_MAX, ROWS_DEFAULT as SR_ROWS_DEFAULT } from '../../social/seasonReviewPost'
import RoundReviewControls, { RoundReviewCorner, CORNER_KEYS } from '../../components/admin/socialpost/RoundReviewControls'
import {
  DEFAULT_MILESTONE_WINDOW, achievedMilestones, defaultPicks, milestoneUnit, milestoneValueText, formatMilestoneDate,
} from '../../social/milestoneItems'
import MilestonePicker from '../../components/admin/socialpost/MilestonePicker'
import { TeamOfWeekGrid, TeamOfWeekBoard, TeamOfWeekCards, TOTW_MIN, TOTW_MAX, TOTW_DEFAULT } from '../../social/totw-templates'
import { MAKEUP_KINDS, MAKEUP_LABELS, FANTASY_MAKEUP, makeupSize, poolKinds, pickMakeup, shortfallText, shapeFromParams, totwLine } from '../../social/totwMakeup'
import { exportNodeToPng } from '../../social/exportImage'
import { shortClubName, stripGradeTail } from '../../social/clubNames'
import { realComp, postDate, postTime, dropGradeAfterDash } from '../../social/postText'
import { crestColour, paletteFromColour } from '../../social/crestColour'
import { NO_WINNER_KINDS, noWinnerLine, noWinnerWord, detectNoWinner } from '../../social/resultOutcome'
import { SocialBackground, SocialBackgroundDefs, SOCIAL_BACKGROUNDS, GRADIENT_ANGLES, LINED_BACKGROUNDS, CLEAN_BACKGROUNDS, LIGHT_BACKGROUNDS, DEFAULT_COLORS as BG_DEFAULT_COLORS } from '../../social/SocialBackgrounds'
import { EVENT_TEMPLATES, EVENT_PRESETS, DEFAULT_EVENT, resolveMotif, eventPaletteFor, prepareEventList, defaultEventList } from '../../social/event-templates'
import EventPostEditor from '../../components/admin/EventPostEditor'
import { BlankCanvas, newBlankItem, defaultBlankItems, withDesign, itemBBox, headshotUrl, resolveBlankColor } from '../../social/blank-template'
import { resolveBind } from '../../social/boundResolve'
import { useFxUrls, collectPhotos, mapPhotos, resolveFx, needsPixels, cleanPhotoFx } from '../../social/designFx'
import { parseTemplateFile, itemsFromTemplate, templateWarnings, boundSlotCount } from '../../social/boundFields'
import { CustomLayout, CUSTOM_LAYOUT_ID, CUSTOM_LAYOUTS, CUSTOM_LAYOUT_IDS, CUSTOM_PANEL_ALIAS, isCustomLayout } from '../../social/custom-layout'
import { fixtureRows, resultRows, finalBundle, motmBundle, announceBundle, tossBundle, totwBundle, milestoneBundle, eventBundle } from '../../social/postBundle'
import CanvaImportBox from '../../components/admin/socialpost/CanvaImportBox'
import { sponsorSlotFor } from '../../social/sponsorSlots'
import { useBlankLayer } from '../../social/useBlankLayer'
import { useTemplateLayers } from '../../social/useTemplateLayers'
import { PostLayerProvider } from '../../social/postLayers'
import { PostLookContext, alphaHex, DEFAULT_VEIL, cleanFinish, MAX_FINISH } from '../../social/postLook'
import { partsFor, partsKey, cleanParts, cleanPartsMap, inkOn } from '../../social/layoutParts'
import { useEditHistory } from '../../social/useEditHistory'
import { usePages } from '../../social/usePages'
import PageStrip from '../../components/admin/socialpost/PageStrip'
import PostPreviewModal from '../../components/admin/socialpost/PostPreviewModal'
import ClubGamesPicker from '../../components/admin/socialpost/ClubGamesPicker'
import ManualPlayerForm from '../../components/admin/socialpost/ManualPlayerForm'
import { templateToBlocks, CUSTOM_EDITABLE } from '../../social/templateToBlocks'
import { POST_SIZES, DEFAULT_POST_SIZE, postSizeOf, PostFrame } from '../../social/postSizes'
import { resolveClubFonts, fontWeightFor, buildFontFaceCss } from '../../lib/theme'
import { IS_AFL } from '../../lib/sport'
import { socialRole } from '../../lib/playerAttributes'
import { sortByFirstName } from '../../lib/nameFormat'

// Stable initial value for the (empty) Custom Edit overlay layer.
const EMPTY_LAYER = () => []

// ─────────────────────────────────────────────────────────────────────────────
// TEMPLATE REGISTRY
// ─────────────────────────────────────────────────────────────────────────────
// Split Poster (T11) leads the lineup family and is what a new lineup opens on;
// the ids stay as they were so saved posts and templates keep working.
// Football has no Split Poster, so its lineups still open on T1.
const LINEUP_DEFAULT = IS_AFL ? 'T1' : 'T11'
const ALL_TEMPLATES = [
  { id: 'T11', name: 'Split Poster',    component: SplitPoster,        desc: 'Pale panel + dark XI, debut tags', maxPlayers: LINEUP_MAX },
  { id: 'T12', name: 'Match Day Card', component: LineupCard,         desc: 'Photo + colour wash, role icons, sponsor bar', maxPlayers: LINEUP_MAX },
  { id: 'T13', name: 'Round Cover',    component: RoundCover,         desc: 'Hero photo, giant side word, round number', maxPlayers: 0 },
  { id: 'T1', name: 'Hero List',       component: T1_HeroList,        desc: 'Big player + name list',          maxPlayers: LINEUP_MAX },
  { id: 'T2', name: 'Card Grid',       component: T2_CardGrid,        desc: '4×3 trading card grid',           maxPlayers: LINEUP_MAX },
  { id: 'T3', name: 'Side Numbered',   component: T3_SideNumbered,    desc: IS_AFL ? 'Side photo + numbered team' : 'Side photo + numbered XI',        maxPlayers: LINEUP_MAX },
  { id: 'T4', name: 'Batting Order',   component: T4_BattingOrder,    desc: 'Tactical batting order',          maxPlayers: LINEUP_MAX },
  { id: 'T5', name: 'Brutalist',       component: T5_Brutalist,       desc: IS_AFL ? 'Typography-forward team list' : 'Typography-forward XI',           maxPlayers: LINEUP_MAX },
  { id: 'T6', name: 'Diagonal Poster', component: T6_Diagonal,        desc: 'Diagonal poster, match-day hype', maxPlayers: LINEUP_MAX },
  { id: 'T7', name: 'Milestone',       component: T7_CaptainSpotlight, desc: 'Milestone achievement showcase',  maxPlayers: LINEUP_MAX },
  { id: 'T8', name: 'Mosaic',          component: T8_Mosaic,          desc: 'Asymmetric photo mosaic',         maxPlayers: LINEUP_MAX },
  { id: 'T9', name: 'Flyer',           component: T9_Flyer,           desc: 'Festival poster style',           maxPlayers: LINEUP_MAX },
  { id: 'T10', name: 'Team Sheet',     component: T10_TeamSheet,      desc: 'Full-bleed photo + torn strip',   maxPlayers: LINEUP_MAX },
  // Design layouts (design-templates.jsx): frames, echo type and colour splash.
  { id: 'DL1', name: 'Match Day V',    component: MatchDayV,          desc: "Both clubs' colours, our player and their crest in V panels", maxPlayers: LINEUP_MAX },
  { id: 'DL2', name: 'Gameday Echo',   component: GamedayEcho,        desc: 'Stacked GAMEDAY, player in black and white, kit colour kept', maxPlayers: LINEUP_MAX },
  { id: 'DL8', name: 'Game Day Card',  component: GameDayCard,        desc: 'Duotone photo, GAME DAY with the player breaking out', maxPlayers: LINEUP_MAX },
  { id: 'DL9', name: 'Squad Collage',  component: SquadCollage,       desc: 'Up to seven players stacked on a torn poster', maxPlayers: LINEUP_MAX },
  { id: 'DL20', name: 'Numbered List', component: NumberedList,       desc: 'Outlined numbers, names stacked, duotone hero', maxPlayers: LINEUP_MAX },
  { id: 'DL30', name: 'Squad Cards',   component: SquadCards,         desc: 'A photo card per player, heads out of the cards, shirt numbers', maxPlayers: LINEUP_MAX },
  // Minimal layouts (minimal-templates.jsx): one photo, one big word, quiet type. Made for the Club Colour backgrounds.
  { id: 'DL24', name: 'Clean Match Day', component: CleanMatchDay,    desc: 'Minimal: the player big, the opponent big, the details small', maxPlayers: LINEUP_MAX },
  { id: 'C1', name: 'Announcement',    component: C1_CaptainAnnounce, desc: 'Captain / debut / award',         maxPlayers: 1 },
  { id: 'C5', name: 'Giant Type',      component: GiantType,          desc: 'FIRST XI / 100 / 5FA behind the player', maxPlayers: 1 },
  { id: 'C2', name: 'Toss',            component: C2_TossWon,         desc: 'Toss result post',                maxPlayers: 0 },
  { id: 'C3', name: 'Player Spotlight',component: C3_ManOfMatch,      desc: 'Man of match / player stats',     maxPlayers: 1 },
  { id: 'DL6', name: 'Colour Pop',     component: ColourPopSpotlight, desc: 'Faded face behind, brush strokes, kit colour kept', maxPlayers: 1 },
  { id: 'DL7', name: 'Colour Pop',     component: ColourPopAnnounce,  desc: 'Faded face behind, brush strokes, kit colour kept', maxPlayers: 1 },
  { id: 'DL10', name: 'Signed Stamp',  component: SignedStamp,        desc: 'Duotone photo with a rubber stamp across it', maxPlayers: 1 },
  { id: 'DL11', name: 'Quote Card',    component: QuoteCard,          desc: 'The headline as a quote beside a halftone portrait', maxPlayers: 1 },
  { id: 'DL12', name: 'Birthday',      component: Birthday,           desc: 'Confetti, outlined cut-out, handwritten greeting', maxPlayers: 1 },
  { id: 'DL13', name: 'Squad Update',  component: SquadUpdate,        desc: 'Muted photo and a status pill (injury, availability)', maxPlayers: 1 },
  { id: 'DL14', name: 'Countdown',     component: Countdown,          desc: 'One huge number (the headline), days to go', maxPlayers: 1 },
  { id: 'DL15', name: 'Stat Hero',     component: StatHero,           desc: 'The first figure huge, the player in front of it', maxPlayers: 1 },
  { id: 'DL26', name: 'Clean Spotlight', component: CleanSpotlight,  desc: 'Minimal: the player beside their name, the news small', maxPlayers: 1 },
  { id: 'DL27', name: 'Clean Spotlight', component: CleanPlayerOfMatch, desc: 'Minimal: the player beside their name and figures', maxPlayers: 1 },
  { id: 'DL16', name: 'Coin Toss',     component: CoinToss,           desc: "Split post, the winner's crest on a coin", maxPlayers: 0 },
  { id: 'C4', name: 'Result · Classic', component: C4_FinalScore,     desc: 'Result + top performers', maxPlayers: 0 },
  // Single-match result layouts (fold into the Final Score tab alongside C4).
  { id: 'RS1', name: 'Margin Hero',    component: ResultMarginHero,   desc: 'Big WIN headline + margin',       maxPlayers: 0, kind: 'singleresult' },
  { id: 'RS2', name: 'Broadcast',      component: ResultBroadcast,    desc: 'Team rows + top performers',      maxPlayers: 0, kind: 'singleresult' },
  { id: 'RS3', name: 'Versus Columns', component: ResultVersusColumns, desc: 'Two columns, winner lit',        maxPlayers: 0, kind: 'singleresult' },
  { id: 'RS4', name: 'Star of the Day', component: ResultStar,        desc: 'Player-of-the-match hero',        maxPlayers: 0, kind: 'singleresult' },
  { id: 'RS5', name: 'Innings Bars',   component: ResultInningsBars,  desc: 'Proportional score bars',         maxPlayers: 0, kind: 'singleresult' },
  { id: 'RS6', name: 'Match Ticket',   component: ResultTicket,       desc: 'Ticket-stub aesthetic',           maxPlayers: 0, kind: 'singleresult' },
  { id: 'RS9', name: 'Match Summary', component: ResultSummary,     desc: 'Score bar per side with batters and the bowlers they faced', maxPlayers: 0, kind: 'singleresult' },
  { id: 'RS7', name: 'Glass Card',     component: ResultGlass,        desc: 'Your photo, glass scorecards, six positions', maxPlayers: 0, kind: 'singleresult' },
  { id: 'RS8', name: 'Highlights Cover', component: ResultHighlights, desc: 'Full-bleed photo, title and one score card', maxPlayers: 0, kind: 'singleresult' },
  { id: 'DL3', name: 'Final Score V',  component: FinalScoreV,        desc: 'Both crests in V frames, winner lit', maxPlayers: 0, kind: 'singleresult' },
  { id: 'DL19', name: 'Split Final',   component: SplitFinal,         desc: 'Diagonal split, giant scores, FULL TIME ribbon', maxPlayers: 0, kind: 'singleresult' },
  { id: 'DL25', name: 'Clean Final',   component: CleanFinal,         desc: 'Minimal: two crests, two scores, one line', maxPlayers: 0, kind: 'singleresult' },
  // Fixtures roundup — one post, all grades.
  { id: 'FX1', name: 'List',           component: FixtureList,        desc: 'Clean factual rows',              maxPlayers: 0, kind: 'fixtures' },
  { id: 'FX2', name: 'Match-day Hype', component: FixtureHype,        desc: 'Diagonal poster',                 maxPlayers: 0, kind: 'fixtures' },
  { id: 'FX3', name: 'Grid',           component: FixtureGrid,        desc: '2×3 fixture cards',               maxPlayers: 0, kind: 'fixtures' },
  { id: 'FX4', name: 'Board',          component: FixtureBoard,       desc: 'Departure-board table',           maxPlayers: 0, kind: 'fixtures' },
  { id: 'FX5', name: 'Headline',       component: FixtureHeadline,    desc: 'Feature match + also-on',         maxPlayers: 0, kind: 'fixtures' },
  { id: 'FX6', name: 'Schedule',       component: FixtureSchedule,    desc: 'Match-day timeline',              maxPlayers: 0, kind: 'fixtures' },
  { id: 'DL4', name: 'Fixtures Echo',  component: FixturesEcho,       desc: 'Stacked heading, torn paper strips', maxPlayers: 0, kind: 'fixtures' },
  { id: 'DL28', name: 'Clean Fixtures', component: CleanFixtures,     desc: 'Minimal: a big title, hairline rows', maxPlayers: 0, kind: 'fixtures' },
  // Results roundup — one post, all grades, win/loss coded.
  { id: 'RR1', name: 'Weekend Wrap',   component: ResultsList,        desc: 'Win/loss list',                   maxPlayers: 0, kind: 'results' },
  { id: 'RR7', name: 'Wrap + Leaders', component: ResultsListLeaders, desc: 'Win/loss list + our top scorers & wicket takers', maxPlayers: 0, kind: 'results', hasLeaders: true },
  { id: 'RR2', name: 'W/L Scoreboard', component: ResultsScoreboard,  desc: '2×3 result cards',                maxPlayers: 0, kind: 'results' },
  { id: 'RR3', name: 'Record Strip',   component: ResultsRecord,      desc: 'W–L record summary',              maxPlayers: 0, kind: 'results' },
  { id: 'RR4', name: 'Headline',       component: ResultsHeadline,    desc: 'Feature result + others',         maxPlayers: 0, kind: 'results' },
  { id: 'RR5', name: 'Board',          component: ResultsBoard,       desc: 'Results table',                   maxPlayers: 0, kind: 'results' },
  { id: 'RR6', name: 'Win/Loss Split', component: ResultsSplit,       desc: 'Wins vs losses columns',          maxPlayers: 0, kind: 'results' },
  { id: 'RR8', name: 'Match Cards',    component: ResultsCards,       desc: 'Your photo, one card per match, live chases and results', maxPlayers: 0, kind: 'results', hasLeaders: true, hasInnings: true },
  // Ladder & Leaders: the grade's live ladder, our row against an opponent's, the club's leaderboards.
  { id: 'DL21', name: 'Ladder',        component: DesignLadder,       desc: "The grade's live ladder, your row lit", maxPlayers: 0, kind: 'standings' },
  { id: 'DL22', name: 'Head to Head',  component: HeadToHead,         desc: 'Your ladder row against the opponent, as bars', maxPlayers: 0, kind: 'standings' },
  { id: 'DL23', name: 'Stat Leaders',  component: StatLeaders,        desc: 'Top run scorers, wicket takers or fielders', maxPlayers: 0, kind: 'standings' },
  { id: 'DL5', name: 'Results Echo',   component: ResultsEcho,        desc: 'Stacked heading, torn paper strips, win or loss tag', maxPlayers: 0, kind: 'results' },
  { id: 'DL29', name: 'Clean Results', component: CleanResults,      desc: 'Minimal: a big title, hairline rows, W or L', maxPlayers: 0, kind: 'results' },
  // Team of the week — the round's best performers across every grade, 6 to 14 of them.
  { id: 'TW1', name: 'Team Sheet',     component: TeamOfWeekGrid,     desc: 'Photo cards, any team size',      maxPlayers: TOTW_MAX, kind: 'totw' },
  { id: 'TW2', name: 'Ranked Board',   component: TeamOfWeekBoard,    desc: 'One row per player, best first',  maxPlayers: TOTW_MAX, kind: 'totw' },
  { id: 'DL18', name: 'The Oval',      component: TheOval,            desc: 'The team placed round a cricket oval', maxPlayers: TOTW_MAX, kind: 'totw' },
  { id: 'TW3', name: 'Round Cards',    component: TeamOfWeekCards,    desc: 'Crest, sponsor and white photo cards', maxPlayers: TOTW_MAX, kind: 'totw' },
  // Player milestones — the club ticks which recorded milestones to feature.
  { id: 'MS1', name: 'Milestone Cards', component: MilestoneCards,    desc: 'Photo cards with the big number', maxPlayers: 0, kind: 'milestones' },
  { id: 'MS2', name: 'Milestone Board', component: MilestoneBoard,    desc: 'One row per milestone',           maxPlayers: 0, kind: 'milestones' },
  { id: 'DL17', name: 'Big Number',    component: BigNumber,          desc: 'The first milestone huge, the rest as rows', maxPlayers: 0, kind: 'milestones' },
  // Round review (association workspaces): read from a round saved in the Performance Tracker.
  { id: 'RV1', name: 'Round Wrap',      component: ReviewWrap,        desc: "The round's headlines",           maxPlayers: 0, kind: 'review' },
  { id: 'RV2', name: 'Top Performers',  component: ReviewPerformers,  desc: 'Top scores and best bowling',     maxPlayers: 0, kind: 'review' },
  { id: 'RV3', name: 'Player of the Round', component: ReviewPlayer,  desc: 'One player, figures and crest',   maxPlayers: 0, kind: 'review' },
  { id: 'RV4', name: 'Match of the Round', component: ReviewMatch,    desc: "Next week's pick per competition", maxPlayers: 0, kind: 'review' },
  { id: 'RV5', name: 'Results',         component: ReviewResults,     desc: 'Every result, winner lit',         maxPlayers: 0, kind: 'review' },
  { id: 'RV6', name: 'Season Leaders',  component: ReviewLeaders,     desc: 'One season leaderboard',           maxPlayers: 0, kind: 'review' },
  { id: 'RV7', name: 'Milestones',      component: ReviewMilestones,  desc: 'Match, season and career marks',   maxPlayers: 0, kind: 'review' },
  { id: 'RV8', name: 'Ladder',          component: ReviewLadder,      desc: "One grade's ladder",               maxPlayers: 0, kind: 'review' },
  { id: 'RV9', name: 'Next Round',      component: ReviewFixtures,    desc: "Next round's fixtures",            maxPlayers: 0, kind: 'review' },
  // Player spotlight (association workspaces): one player picked on the Player Spotlight page, career or a season.
  { id: 'PS1', name: 'Player Card',     component: SpotlightCard,     desc: 'Name, club crest and four headline figures', maxPlayers: 0, kind: 'spotlight' },
  { id: 'PS2', name: 'Stat Sheet',      component: SpotlightSheet,    desc: 'Batting, bowling and fielding',     maxPlayers: 0, kind: 'spotlight' },
  { id: 'PS3', name: 'Season Breakdown', component: SpotlightSeasons, desc: 'Each competition in the season, then the total', maxPlayers: 0, kind: 'spotlight' },
  // Mid Season Review (clubs): a carousel, one slide per layout, read from the club's season so far.
  ...SEASON_SLIDES.map((sl) => ({ id: sl.id, name: sl.name, component: SEASON_COMPONENTS[sl.id], desc: sl.desc, maxPlayers: 0, kind: 'season' })),
  { id: 'SC1', name: 'Broadcast',      component: SC1_Broadcast,      desc: 'TV-style full scorecard',         maxPlayers: 0, isScorecard: true },
  { id: 'SC2', name: 'Brutalist',      component: SC2_Brutalist,      desc: 'Bold type, heavy rules',          maxPlayers: 0, isScorecard: true },
  { id: 'SC3', name: 'Dashboard',      component: SC3_Dashboard,      desc: 'Soft cards, app-style',           maxPlayers: 0, isScorecard: true },
  // Club-event / announcement posters — own "Events" tab, surface + photo flags
  // come from the event registry.
  ...EVENT_TEMPLATES.map((t) => ({ id: t.id, name: t.name, component: t.component, desc: t.desc, maxPlayers: 0, kind: 'event', surface: t.surface, photo: t.photo, list: !!t.list })),
  // A layout imported from the BetterCricket Canva app, one per post type. It sits on its type's own tab so
  // the Data tab, Players, Opponent, Match Info and the type's Content panel all link up; the template's own
  // blocks are the overlay on it.
  ...Object.entries(CUSTOM_LAYOUTS).map(([type, id]) => ({
    id, name: 'Your template', component: CustomLayout, desc: 'Imported from the Canva app',
    maxPlayers: { lineup: LINEUP_MAX, totw: TOTW_MAX, motm: 1, announcement: 1 }[type] || 0,
    ...(type === 'result' ? { kind: 'singleresult' } : null),
  })),
  // Freeform WYSIWYG canvas — add/move/resize your own text & images.
  { id: 'BL1', name: 'Blank Canvas', component: BlankCanvas, desc: 'Freeform — add your own text & images', maxPlayers: 0, kind: 'blank' },
]
// The football build drops the layouts that only mean anything with cricket
// data: the batting order, the results wrap's batting/bowling leaders, and
// every layout of the three hidden post types (toss, scorecard, final score).
const AFL_HIDDEN_TEMPLATES = new Set([...CUSTOM_LAYOUT_IDS, 'DL3', 'DL16', 'DL17', 'DL18', 'DL19', 'T4', 'T11', 'T12', 'T13', 'C5', 'RR7', 'RR8', 'C2', 'C4', 'RS1', 'RS2', 'RS3', 'RS4', 'RS5', 'RS6', 'RS7', 'RS8', 'RS9', 'SC1', 'SC2', 'SC3', 'TW1', 'TW2', 'TW3', 'MS1', 'MS2', 'RV1', 'RV2', 'RV3', 'RV4', 'RV5', 'RV6', 'RV7', 'RV8', 'RV9', 'PS1', 'PS2', 'PS3', ...SEASON_IDS])
const TEMPLATES = IS_AFL ? ALL_TEMPLATES.filter(t => !AFL_HIDDEN_TEMPLATES.has(t.id)) : ALL_TEMPLATES

// The lineup templates that crop the hero photo into a fixed box, and the shape
// of that box — the framing control previews the same crop the post will make.
// T6 and T7 size the element to a free-standing cutout instead, so there is no
// crop window to reposition and they are deliberately absent.
const HERO_CROP_ASPECT = { T1: 480 / 845, T3: 380 / 1080, T10: 720 / 1080, T13: 0.8 }
const HERO_FOCUS_TEMPLATES = Object.keys(HERO_CROP_ASPECT)
// The layouts drawn around a hero photo. Derived from the same id list the Hero
// Image panel is gated on, so the two can't drift apart.
const HERO_SLOT_TEMPLATES = ['T1', 'T3', 'T6', 'T7', 'T10', 'T11', 'T13', 'C1', 'C3', 'C5', 'DL1', 'DL2', 'DL8', 'DL20', 'DL24', 'DL6', 'DL7', 'DL26', 'DL27', 'DL10', 'DL11', 'DL12', 'DL13', 'DL14', 'DL15', CUSTOM_LAYOUTS.lineup, CUSTOM_LAYOUTS.result, CUSTOM_LAYOUTS.motm, CUSTOM_LAYOUTS.announcement]
// The lineups that can mark which listed player is the one in the photo, and
// the ones whose Hero Player picker names that player. T7 and the announcement
// layouts have a single player, so there is no list to mark. The mark is on by
// default wherever it can be drawn (`markHero` null reads as on).
const HERO_MARK_TEMPLATES = ['T1', 'T3', 'T6', 'T10', 'T11', 'DL20', 'DL24']
const HERO_PLAYER_TEMPLATES = ['T1', 'T3', 'T6', 'T10', 'T11', 'DL1', 'DL2', 'DL8', 'DL20', 'DL24', CUSTOM_LAYOUT_ID]
// The lineups that draw a DEBUT tag beside a flagged player. The flag is kept
// on the player either way, so switching layout never loses it.
const DEBUT_TEMPLATES = ['T1', 'T3', 'T10', 'T11', 'T12']
const DEBUT_TEMPLATE_NAMES = { T1: 'Hero List', T3: 'Side Numbered', T10: 'Team Sheet', T11: 'Split Poster', T12: 'Match Day Card' }
// The lineup layouts the Milestone watch is read for: every one with a name list draws the
// gold badge beside a player close to a milestone, and every one with a hero photo leads
// with that player when the Hero Player is left on Auto (DL2 and DL8 print no list, so
// the photo is all they take from it). The watch is on by default.
const WATCH_TEMPLATES = ['T1', 'T2', 'T3', 'T4', 'T5', 'T6', 'T8', 'T9', 'T10', 'T11', 'T12', 'DL1', 'DL2', 'DL8', 'DL20', 'DL24', 'DL30']
const WATCH_TEMPLATE_NAMES = {
  T1: 'Hero List', T2: 'Card Grid', T3: 'Side Numbered', T4: 'Batting Order', T5: 'Brutalist', T6: 'Diagonal Poster',
  T8: 'Mosaic', T9: 'Flyer', T10: 'Team Sheet', T11: 'Split Poster', T12: 'Match Day Card',
  DL1: 'Match Day V', DL2: 'Gameday Echo', DL8: 'Game Day Card', DL20: 'Numbered List', DL24: 'Clean Match Day', DL30: 'Squad Cards',
}
// Of those, the ones with room for the MILESTONE WATCH strip as well as the badges.
const WATCH_STRIP_TEMPLATES = ['T1', 'T2', 'T3', 'T10', 'T11', 'T12']
// And the ones that print no names, so only the photo follows the watch.
const WATCH_PHOTO_ONLY = ['DL2', 'DL8']
// A match day the server can read: ISO only. The editor's own date is often a display string.
const matchDayIso = (v) => (/^\d{4}-\d{2}-\d{2}/.test(String(v || '')) ? String(v).slice(0, 10) : null)

const TAB_MAP = {
  T1: 'lineup', T2: 'lineup', T3: 'lineup', T4: 'lineup', T5: 'lineup',
  T6: 'lineup', T7: 'lineup', T8: 'lineup', T9: 'lineup', T10: 'lineup', T11: 'lineup', T12: 'lineup', T13: 'lineup',
  DL1: 'lineup', DL2: 'lineup', DL8: 'lineup', DL9: 'lineup', DL20: 'lineup', DL24: 'lineup', DL30: 'lineup', DL3: 'result', DL19: 'result', DL25: 'result',
  DL10: 'announcement', DL11: 'announcement', DL12: 'announcement', DL13: 'announcement', DL14: 'announcement',
  DL15: 'motm', DL16: 'toss', DL17: 'milestones', DL18: 'totw',
  DL21: 'standings', DL22: 'standings', DL23: 'standings', DL4: 'fixtures', DL5: 'results', DL6: 'motm', DL7: 'announcement',
  DL26: 'announcement', DL27: 'motm', DL28: 'fixtures', DL29: 'results',
  ...Object.fromEntries(Object.entries(CUSTOM_LAYOUTS).map(([type, id]) => [id, type])),
  FX1: 'fixtures', FX2: 'fixtures', FX3: 'fixtures', FX4: 'fixtures', FX5: 'fixtures', FX6: 'fixtures',
  C1: 'announcement', C5: 'announcement', C2: 'toss', C3: 'motm',
  C4: 'result', RS1: 'result', RS2: 'result', RS3: 'result', RS4: 'result', RS5: 'result', RS6: 'result', RS7: 'result', RS8: 'result', RS9: 'result',
  RR1: 'results', RR2: 'results', RR3: 'results', RR4: 'results', RR5: 'results', RR6: 'results', RR7: 'results', RR8: 'results',
  TW1: 'totw', TW2: 'totw', TW3: 'totw',
  MS1: 'milestones', MS2: 'milestones',
  RV1: 'review', RV2: 'review', RV3: 'review', RV4: 'review', RV5: 'review', RV6: 'review', RV7: 'review', RV8: 'review', RV9: 'review',
  PS1: 'spotlight', PS2: 'spotlight', PS3: 'spotlight',
  ...Object.fromEntries(SEASON_IDS.map(id => [id, 'season'])),
  SC1: 'scorecard', SC2: 'scorecard', SC3: 'scorecard',
  EV1: 'events', EV2: 'events', EV3: 'events', EV4: 'events', EV5: 'events', EV6: 'events',
  EV7: 'events', EV8: 'events', EV9: 'events', EV10: 'events', EV11: 'events',
  EL1: 'events', EL2: 'events', EL3: 'events',
  BL1: 'blank',
}
// The football build (lib/sport.js) leaves out the three post types that are
// cricket through and through: the toss, the full scorecard and the single
// Final Score layouts (overs, run rates, batting and bowling columns). Every
// other type takes football data as it is; fixtures, results, lineups and the
// player spotlight are fed from the football backend's own /admin/social/*.
const AFL_HIDDEN_TABS = new Set(['toss', 'scorecard', 'result', 'totw', 'milestones', 'review', 'standings', 'season', 'spotlight'])
// An association socials workspace (services/social_competition.py) has no club
// records, so the post types that read them are left out.
// Ladder & Leaders reads one club's teams and leaderboards; a workspace has
// neither (its Round Review has the ladder).
// The Mid Season Review reads one club's own games (a workspace has the Round Tracker).
const ASSOC_HIDDEN_TABS = new Set(['milestones', 'standings', 'season'])
// Round Review reads the Performance Tracker, and Player Spotlight a player of a
// club in the workspace's associations; only an association workspace has either.
const ASSOC_ONLY_TABS = new Set(['review', 'spotlight'])
const TABS = [
  { key: 'lineup',       label: 'Lineup' },
  { key: 'fixtures',     label: 'Fixtures' },
  { key: 'result',       label: 'Final Score' },
  { key: 'results',      label: 'Results' },
  { key: 'standings',    label: 'Ladder & Leaders' },
  { key: 'motm',         label: IS_AFL ? 'Best on Ground' : 'Player of Match' },
  { key: 'totw',         label: 'Team of the Week' },
  { key: 'milestones',   label: 'Milestones' },
  { key: 'review',       label: 'Round Review' },
  { key: 'spotlight',    label: 'Player Spotlight' },
  { key: 'season',       label: 'Mid Season Review' },
  { key: 'announcement', label: 'Announcement' },
  { key: 'toss',         label: 'Toss' },
  { key: 'scorecard',    label: 'Scorecard' },
  { key: 'events',       label: 'Events' },
  { key: 'blank',        label: 'Blank' },
].filter(t => !IS_AFL || !AFL_HIDDEN_TABS.has(t.key))
const TAB_FIRST = {
  lineup: LINEUP_DEFAULT, fixtures: 'FX1', announcement: 'C1', toss: 'C2', motm: 'C3', totw: 'TW1', milestones: 'MS1', review: 'RV1', spotlight: 'PS1', season: 'SR1',
  result: 'C4', results: 'RR1', scorecard: 'SC1', events: 'EV1', blank: 'BL1', standings: 'DL21',
}
// Icon per post type (from the app's own kit) for the post-type bar and the
// Start-screen cards.
const TAB_ICON = {
  lineup: 'teams', fixtures: 'fixtures', result: 'ladders', results: 'list',
  motm: 'player', totw: 'teams', milestones: 'selection', announcement: 'share', toss: 'bolt', scorecard: 'sheet',
  events: 'availability', blank: 'plus', review: 'list', spotlight: 'player', standings: 'ladders', season: 'trend',
}
// Post types that pull from external data (BetterSelect / a match link / a round
// import). These open on the "Get your data" step so the source is collected first.
// What to do next, per post type, once a template has landed on its own layout.
const IMPORT_NEXT_STEP = {
  lineup: 'Now pull the XI in Data (BetterSelect or Play-Cricket), or add players in Content.',
  fixtures: 'Now pull the round in Data, or edit the fixtures in Content.',
  results: 'Now pull the round in Data, or edit the results in Content.',
  result: 'Now paste the match link in Data, or type the scores in Content.',
  motm: 'Now choose the player and their stats in Data or Content.',
  totw: 'Now pull the round in Data, then adjust the team in Content.',
  milestones: 'Now tick the milestones to feature in Data.',
  review: 'Now pick a tracked round in Data.',
  spotlight: 'Now choose career or a season in Data.',
  season: 'Now pick the period and the slides in Data.',
  announcement: 'Now choose the player and the words in Content.',
  toss: 'Now choose who won the toss and what they chose in Content.',
  events: 'Now fill in the event in Content.',
  standings: 'Now pick the team, the opponent and the leaderboard in Data.',
}
const DATA_TABS = ['lineup', 'fixtures', 'results', 'result', 'scorecard', 'motm', 'totw', 'milestones', 'review', 'spotlight', 'standings', 'season']
// The Data step's help line in an association workspace, where every pull is a
// whole grade from a link and nothing is one club's own.
const ASSOC_SOURCE_HELP = {
  lineup: 'Paste a match or grade link, then pick the side to post. Its published team, captain and keeper come through with the match details.',
  fixtures: 'Paste a match or grade link and every match in that grade round comes through, home team first, with crests, times and grounds.',
  results: 'Paste a match or grade link and every result in that grade round comes through, home team first, with scores, margins and top performers for both sides.',
  result: 'Paste any match link from the grade. The post features the side that batted first; swap the names in Content if you want the other way round.',
  scorecard: 'Paste any match link from the grade to pull the full scorecard for both sides.',
  motm: 'Paste any match link. Players from both sides are ranked, and the post features the chosen player\'s club.',
  totw: 'Paste a match or grade link. Both sides of every match in that grade round are ranked together, and each player shows their club\'s crest.',
  review: 'Pick a round you pulled in the Performance Tracker. Every competition in it feeds the four layouts: the round wrap, top performers, player of the round and next week\'s match of the round.',
  spotlight: 'The player comes from the Player Spotlight page. Choose their career or one season; a merged player is added together for this post only.',
}
// BetterAssociation's round picker sits on these Data tabs. Fixtures and lineups
// look ahead to the coming weekend; the rest look back at the last one played.
const ASSOC_PICK_TABS = ['lineup', 'fixtures', 'results', 'result', 'scorecard', 'motm', 'totw']
const ASSOC_AHEAD_TABS = ['lineup', 'fixtures']
const ASSOC_PULL_LABEL = { fixtures: 'Pull all', results: 'Pull all', totw: 'Pick the team', lineup: 'List matches', result: 'List matches', scorecard: 'List matches', motm: 'List matches' }
const ASSOC_PICK_HELP = {
  fixtures: 'Every ticked grade\'s fixtures that weekend come into one post, a slide per grade.',
  results: 'Every ticked grade\'s results that weekend come into one post, a slide per grade.',
  totw: 'Both sides of every match in every ticked grade are ranked together into one team.',
  lineup: 'The weekend\'s matches come through grade by grade. Pick the side to post.',
  result: 'The weekend\'s matches come through grade by grade. Pick the one to post.',
  scorecard: 'The weekend\'s matches come through grade by grade. Pick the one to post.',
  motm: 'The weekend\'s matches come through grade by grade. Pick one and its best player is worked out.',
}
const SOURCE_HELP = {
  season: 'Your club\'s own games for the period, read live: results by grade, leaders, best knocks and spells, milestones and the month-by-month pulse. Pick the period and grades, how many rows each list shows, and which slides go in the carousel. Hidden players and, if your club hides them, junior grades are left out.',
  standings: 'Pick a team to pull its grade\'s live ladder from Cricket Australia, then the opponent for Head to Head. Stat Leaders read your club\'s own leaderboards for the season and grade you choose.',
  lineup: 'Pick a saved BetterSelect XI or a Play.Cricket published team list below to pull the players, captain, keeper and match details — or add players yourself in Content.',
  result: 'Pick a game from your Games page, or paste the match link, and we\'ll pull the scores, the top batters and bowlers for both sides, the result and the player of the match.',
  scorecard: 'Paste the match link and we\'ll pull the full scorecard for both teams.',
  fixtures: 'Pull this round\'s fixtures for every grade straight from the fixtures feed.',
  results: 'Pull the latest round\'s results for every grade straight from the results feed.',
  motm: 'Paste the match link and we\'ll work out the player of the match from the scorecard. You choose which of their batting, bowling and fielding stats go on the post.',
  milestones: 'Pick the milestones your club has recorded: a 100th game, 1,000 career runs, a 50th wicket. Choose a window, then tick or untick the ones to feature. Up to 12 go on the post.',
  totw: 'Pull the latest round, or paste any match link from the round you want. Every grade\'s scorecard is scored the same way as the player of the match, and the best performers become the team. Choose 6 to 14 players. Pick Team of the round to count games that are still being played.',
}
if (IS_AFL) {
  SOURCE_HELP.lineup = 'Pick a recent game below to pull the side your club named on PlayHQ, with the captain and the match details. Or add players yourself in Content.'
  SOURCE_HELP.motm = 'Pick a recent game below and we\'ll rank your side by PlayHQ\'s best-on-ground votes, then goals. You choose whether their goals and behinds go on the post.'
  SOURCE_HELP.fixtures = 'Pull your upcoming games for every grade from the fixtures BetterFootball has synced.'
  SOURCE_HELP.results = 'Pull your latest results for every grade from the games BetterFootball has synced.'
}


// Grouping for the Background picker (Splatter & Spray / Grit & Grunge /
// Print / Geometric), in first-seen order from SOCIAL_BACKGROUNDS itself so
// the picker stays in sync if that list changes.
const BG_GROUPS = [...new Set(SOCIAL_BACKGROUNDS.filter(s => !s.retired).map(s => s.group))]
const BG_COLOR_KEYS = [
  { key: 'primary', label: 'Primary' },
  { key: 'secondary', label: 'Secondary' },
  { key: 'tertiary', label: 'Tertiary' },
  { key: 'paper', label: 'Paper' },
  { key: 'ink', label: 'Ink' },
]

// Faces for player names and scores, so the club font can stay on the headings.
// All are already loaded by index.html. Empty key = follow the headings.
const NAMES_FONTS = [
  { key: 'inter',        name: 'Inter',            family: "'Inter', sans-serif",            weight: 700 },
  { key: 'hanken',       name: 'Hanken Grotesk',   family: "'Hanken Grotesk', sans-serif",   weight: 700 },
  { key: 'geist',        name: 'Geist',            family: "'Geist', sans-serif",            weight: 700 },
  { key: 'barlow',       name: 'Barlow Condensed', family: "'Barlow Condensed', sans-serif", weight: 700 },
  { key: 'saira',        name: 'Saira Condensed',  family: "'Saira Condensed', sans-serif",  weight: 700 },
  { key: 'oswald',       name: 'Oswald',           family: "'Oswald', sans-serif",           weight: 600 },
  { key: 'archivo',      name: 'Archivo',          family: "'Archivo', sans-serif",          weight: 700 },
]

// The opposition as a CLUB on a roundup row: the owning club's own name when the pull
// carried it ("Maddington Cricket Club"), else the team name with its grade taken off.
function clubOnlyRow(row, shorten) {
  const base = row.oppClub || stripGradeTail(row.opp)
  return { ...row, opp: (shorten ? shortClubName(base) : base).toUpperCase() }
}

const DISPLAY_FONTS = [
  { key: 'barlow',       name: 'Barlow Condensed', family: "'Barlow Condensed', sans-serif", weight: 800 },
  { key: 'anton',        name: 'Anton',            family: "'Anton', sans-serif",            weight: 400 },
  { key: 'bebas',        name: 'Bebas Neue',       family: "'Bebas Neue', sans-serif",       weight: 400 },
  { key: 'archivo',      name: 'Archivo Black',    family: "'Archivo Black', sans-serif",    weight: 400 },
  { key: 'oswald',       name: 'Oswald',           family: "'Oswald', sans-serif",           weight: 700 },
  { key: 'teko',         name: 'Teko',             family: "'Teko', sans-serif",             weight: 600 },
  { key: 'bigshoulders', name: 'Big Shoulders',    family: "'Big Shoulders Display', sans-serif", weight: 800 },
  { key: 'antonio',      name: 'Antonio',          family: "'Antonio', sans-serif",          weight: 700 },
  { key: 'marker',       name: 'Permanent Marker', family: "'Permanent Marker', cursive",    weight: 400 },
  { key: 'caveat',       name: 'Caveat',           family: "'Caveat', cursive",              weight: 700 },
  { key: 'abril',        name: 'Abril Fatface',    family: "'Abril Fatface', serif",         weight: 400 },
  { key: 'bungee',       name: 'Bungee',           family: "'Bungee', sans-serif",           weight: 400 },
]

// The club's own picks for the four colour roles, over whichever palette is open.
// Only a real #rrggbb counts; anything else leaves the palette's own colour.
const ROLE_KEYS = ['primary', 'secondary', 'accent', 'ink']
function applyRoleTweaks(palette, tweaks) {
  if (!palette || !tweaks) return palette
  const out = { ...palette }
  ROLE_KEYS.forEach((k) => { if (/^#[0-9a-fA-F]{6}$/.test(tweaks[k] || '')) out[k] = tweaks[k] })
  return out
}

function applyTheme(palette, isDark) {
  if (isDark || !palette) return palette
  return { ...palette, primary: '#f0f0f0', secondary: '#e0e0e0', ink: '#0d0d0d' }
}

// ─────────────────────────────────────────────────────────────────────────────
// SCORECARD DEFAULTS
// ─────────────────────────────────────────────────────────────────────────────
const DEFAULT_BATTING_ROW = (num) => ({ num, first: '', last: `PLAYER ${num}`, r: 0, b: 0, fours: 0, sixes: 0, sr: 0, out: 'not out', notOut: false, didNotBat: false, role: null })
const DEFAULT_BOWLING_ROW = (i) => ({ first: '', last: `BOWLER ${i + 1}`, o: 0, m: 0, r: 0, w: 0, econ: 0 })
const DEFAULT_TEAM = (name, short, color) => ({
  name, short, color, monogram: short,
  total: '0', overs: '0.0', wickets: 0, runRate: '0.00',
  batting: Array.from({ length: 11 }, (_, i) => DEFAULT_BATTING_ROW(i + 1)),
  bowling: Array.from({ length: 6 }, (_, i) => DEFAULT_BOWLING_ROW(i)),
  extras: { total: 0, b: 0, lb: 0, nb: 0, wd: 0, pr: 0 },
})
const DEFAULT_SCORECARD = {
  meta: {
    competition: 'COMPETITION', round: 'ROUND 1', format: 'T20', overs: 20,
    venue: 'HOME GROUND', date: 'SAT 1 JAN',
    toss: 'HOME WON THE TOSS · ELECTED TO BAT',
    result: 'HOME WON BY 6 WICKETS',
    series: 'SEASON 2025/26',
    motm: { first: 'Player', last: 'NAME', team: 'HOME', line: '87 (54) · 2/22' },
  },
  home: { ...DEFAULT_TEAM('HOME TEAM', 'HOM', '#1a4eb8'), headerInk: '#0a0a0a' },
  away: { ...DEFAULT_TEAM('AWAY TEAM', 'AWY', '#cc1f2c'), headerInk: '#0a0a0a' },
}

// The build's own API base — '/api' for cricket, '/afl/api' for the football
// silo — the same rule lib/api.js follows.
const BASE_URL = import.meta.env.VITE_API_URL || (import.meta.env.BASE_URL + 'api')
// Where a stored football asset URL lives: absolute and data URLs as they are,
// '/api/...' under this bundle's API base, and API-relative 'images/...'
// (what football stores for an upload) prefixed with it.
// A sponsor's logo, or null when it has none: asking the images endpoint for a
// sponsor nobody uploaded a logo for is a 404 and a broken image on the post.
const sponsorLogoUrl = (s) => (s?.logo_url ? `${BASE_URL}/images/sponsors/${s.id}/logo` : null)

// A sponsor grid the editor placed by default (`auto`) follows the post's team and
// size until somebody takes it over. Moving it, resizing it or changing its
// sponsors is taking it over; changing its backing panel is not.
const SPONSOR_TAKEOVER_KEYS = ['x', 'y', 'w', 'h', 'sponsorIds']
function releaseSponsorAuto(items, patchMap) {
  const out = {}
  Object.entries(patchMap).forEach(([id, patch]) => {
    const it = items.find((x) => x.id === id)
    const takesOver = it && it.type === 'sponsors' && it.auto && SPONSOR_TAKEOVER_KEYS.some((k) => k in patch)
    // A template's sponsors box follows the post's sponsors until somebody picks their own.
    const picks = it && it.type === 'sponsors' && it.followDefault && 'sponsorIds' in patch
    out[id] = takesOver ? { ...patch, auto: false } : picks ? { followDefault: false, ...patch } : patch
  })
  return out
}
const footballAsset = (u) => {
  if (!u || /^(https?:|data:|\/\/)/.test(u)) return u
  if (u.startsWith('/api/')) return `${BASE_URL}${u.slice(4)}`
  return u.startsWith('/') ? u : `${BASE_URL}/${u}`
}

// ─────────────────────────────────────────────────────────────────────────────
// HELPERS
// ─────────────────────────────────────────────────────────────────────────────
function splitName(displayName, nameFormat = 'last_first') {
  const raw = (displayName || '').trim()
  if (raw.includes(', ')) {
    const [lastPart, firstPart] = raw.split(', ', 2)
    return { first: firstPart.trim(), last: lastPart.trim().toUpperCase() }
  }
  const parts = raw.split(/\s+/)
  if (parts.length === 1) return { first: '', last: parts[0].toUpperCase() }
  if (nameFormat === 'first_last') {
    return { first: parts.slice(0, -1).join(' '), last: parts[parts.length - 1].toUpperCase() }
  }
  return { first: parts.slice(1).join(' '), last: parts[0].toUpperCase() }
}

// A lineup post's headline names the SIDE — "1st XI", "A Grade", "6th XI".
// Both auto-fill paths can hand back the club's own name instead (a
// Play.Cricket team is routinely just the club under its own name, and a
// fixture's home/away team can be too), which reads as the club announcing
// itself rather than naming a team. Fall back to the grade in that case.
function teamHeadline(teamName, clubName, grade) {
  const norm = (x) => (x || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()
  const t = (teamName || '').trim()
  if (t && norm(t) && norm(t) !== norm(clubName)) return t
  return (grade || '').trim()
}

function deriveShort(name) {
  return name.split(/\s+/).map(w => w[0]).join('').toUpperCase().slice(0, 3)
}

// A football side is named by position, not as batters and bowlers.
// The event poster being worked on (its wording, motif and photo) is kept in this
// browser as it is typed, so leaving the page and coming back finds the Halloween
// post where it was left instead of the Curry Night the editor starts with. Only
// the wording is the post; the layout, palette and font persist on their own.
const EVENT_DRAFT_KEY = 'bs_social_event_draft'
function readEventDraft() {
  try {
    const d = JSON.parse(localStorage.getItem(EVENT_DRAFT_KEY) || 'null')
    return d && typeof d === 'object' && d.facts && typeof d.facts === 'object' ? d : null
  } catch { return null }
}

// The layouts that print the Headline typed in Match Info (the side: "1st XI",
// "A Grade"). Proved by `verification/probe_match_info_fields.mjs`, which renders
// every layout with marker text. T4, T6 and T7 have no title to put it in, and
// the round-ups, results and toss posts are not named by a side. Every layout
// prints the Competition except Round Cover and Giant Type (a round number and a
// figure are their headlines). A field the open layout ignores says so on screen.
const HEADLINE_TEMPLATES = ['T1', 'T2', 'T3', 'T5', 'T8', 'T9', 'T10', 'T11', 'T12', 'T13', 'DL30', ...CUSTOM_LAYOUT_IDS]
const NO_COMPETITION_TEMPLATES = ['T13', 'C5', 'RR8', 'DL3', 'DL6', 'DL7']
const ROLE_OPTIONS = IS_AFL ? ['', 'FB', 'HB', 'C', 'W', 'MID', 'RUCK', 'HF', 'FF', 'UTIL'] : ['BAT', 'BOWL', 'AR', 'WK']
const ROLE_LONG = IS_AFL
  ? { FB: 'Full Back', HB: 'Half Back', C: 'Centre', W: 'Wing', MID: 'Midfield', RUCK: 'Ruck', HF: 'Half Forward', FF: 'Full Forward', UTIL: 'Utility' }
  : { BAT: 'Batter', BOWL: 'Bowler', AR: 'All-Rounder', WK: 'Wicket-Keeper' }

function playerToTemplatePlayer(p, { captain = false, viceCaptain = false, keeper = false, debut = false, role = IS_AFL ? '' : 'BAT', totw = null, milestone = null } = {}, nameFormat = 'last_first', swap = false) {
  const raw = splitName(p.display_name || p.name, nameFormat)
  const first = swap ? raw.last : raw.first
  const last  = swap ? raw.first.toUpperCase() : raw.last
  return {
    first, last, role,
    roleLong: ROLE_LONG[role] || role,
    captain, viceCaptain, keeper,
    // First game for the club. Tagged on the lineup layouts that draw it.
    debut: !!debut,
    // The club milestone this player is about to reach (lineup posts only), or null.
    milestone,
    headshot: p.photo_url ? `${BASE_URL}/images/players/${p.id}/photo` : null,
    // The shirt number from the player's profile, only when the club has one
    // recorded (Squad Cards prints it; a player without one gets no number).
    ...(p.shirt_number ? { number: String(p.shirt_number) } : null),
    // An association workspace's player has no photo here: their club's crest
    // (Team of the Week). Null for every club player.
    crest: p.crest || null,
    crestMono: p.crestMono || '',
    // The hero photo and the action shot, when the club has them. Only the big
    // hero slot reaches for them — grids and card fronts stay on the headshot,
    // which is the photo that actually reads at that size. `heroSource` is the
    // club's saved pick between the two for this player (null = hero photo
    // first); the editor can override it per post (`withHeroSource`).
    hero: p.hero_photo_url ? `${BASE_URL}/images/players/${p.id}/hero-photo` : null,
    action: p.action_photo_url ? footballAsset(p.action_photo_url) : null,
    heroSource: p.hero_source || null,
    _id: p.id,
    _name: p.display_name || p.name,
    // Team of the week only: what this player did in the round (stat line,
    // grade, opponent, points). Every other post leaves it null.
    totw,
  }
}

// The editor's own pick of which photograph a post draws, over each player's saved `hero_source`. '' leaves every
// layout on its usual photo; 'photo' is the profile photo, 'hero' the hero photo, 'action' the action shot.
const SHOT_CHOICES = [['', 'Automatic'], ['photo', 'Profile photo'], ['hero', 'Hero photo'], ['action', 'Action shot']]
function withHeroSource(tp, choice) {
  return tp && choice ? { ...tp, heroSource: choice } : tp
}
// A layout that draws the player's one picture as their headshot (announcement, man of the match) takes the chosen
// shot there; the hero slot reads `heroSource` as before.
function asPicture(tp, choice) {
  if (!tp || !choice) return tp
  const url = choice === 'photo' ? tp.headshot : pickHero({ hero: tp.hero, action: tp.action }, choice)
  return { ...tp, heroSource: choice, headshot: url || tp.headshot }
}

// Which photograph of the player the post draws. Disabled, with the reason, until a player on the post has a hero photo
// or an action shot, so the control is never silently missing.
function HeroShotPicker({ value, onChange, hasAlt }) {
  return (
    <div className="mb-3" data-testid="hero-shot-picker">
      <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Player Photo</label>
      <select value={value} onChange={e => onChange(e.target.value)} disabled={!hasAlt}
        className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text disabled:opacity-60">
        {SHOT_CHOICES.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
      </select>
      <p className="text-[11px] text-pb-faintest mt-1">
        {hasAlt
          ? 'Applies to every player on this post. Automatic uses each player\u2019s saved choice, the hero photo first.'
          : 'None of these players has a hero photo or an action shot yet. Add them on the player\u2019s profile to choose between them.'}
      </p>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// BACKGROUND COLOUR HELPERS
// ─────────────────────────────────────────────────────────────────────────────
// SocialBackgrounds' variants share one 5-key colour set (primary/secondary/
// tertiary/paper/ink) regardless of which of the 18 they are — this derives
// a sensible default from the post's own palette (which only has one accent),
// generating a "tertiary" highlight by rotating that accent's hue.
function hexToHsl(hex) {
  const r = parseInt(hex.slice(1, 3), 16) / 255
  const g = parseInt(hex.slice(3, 5), 16) / 255
  const b = parseInt(hex.slice(5, 7), 16) / 255
  const max = Math.max(r, g, b), min = Math.min(r, g, b)
  let h = 0, s = 0
  const l = (max + min) / 2
  const d = max - min
  if (d !== 0) {
    s = d / (1 - Math.abs(2 * l - 1))
    if (max === r) h = ((g - b) / d) % 6
    else if (max === g) h = (b - r) / d + 2
    else h = (r - g) / d + 4
    h *= 60
    if (h < 0) h += 360
  }
  return [h, s, l]
}
function hslToHex(h, s, l) {
  const c = (1 - Math.abs(2 * l - 1)) * s
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1))
  const m = l - c / 2
  let r = 0, g = 0, b = 0
  if (h < 60) [r, g, b] = [c, x, 0]
  else if (h < 120) [r, g, b] = [x, c, 0]
  else if (h < 180) [r, g, b] = [0, c, x]
  else if (h < 240) [r, g, b] = [0, x, c]
  else if (h < 300) [r, g, b] = [x, 0, c]
  else [r, g, b] = [c, 0, x]
  const to255 = (v) => Math.round((v + m) * 255).toString(16).padStart(2, '0')
  return `#${to255(r)}${to255(g)}${to255(b)}`
}
function rotateHue(hex, deg) {
  try {
    const [h, s, l] = hexToHsl(hex)
    return hslToHex((h + deg + 360) % 360, s, l)
  } catch {
    return hex
  }
}
function paletteToBgColors(pal) {
  return {
    primary: pal.primary,
    secondary: pal.accent,
    tertiary: rotateHue(pal.accent, 35),
    paper: BG_DEFAULT_COLORS.paper,
    ink: pal.ink,
  }
}
// Adds an alpha channel to a plain #rrggbb so a template's own opaque canvas
// fill becomes a translucent "window" onto the SocialBackground graphic
// sitting behind it — the only way to reveal the new backgrounds without
// touching background fills hardcoded across ~40 individual templates.
function withAlpha(hex, alphaHex) {
  return (typeof hex === 'string' && /^#[0-9a-fA-F]{6}$/.test(hex)) ? `${hex}${alphaHex}` : hex
}

// ─────────────────────────────────────────────────────────────────────────────
// UI COMPONENTS
// ─────────────────────────────────────────────────────────────────────────────
// A #rrggbb for a colour input; anything else (a translucent #rrggbb99, a name)
// is cut back to the opaque colour or a neutral so the picker always has a value.
function hex6(c, fallback = '#000000') {
  return typeof c === 'string' && /^#[0-9a-fA-F]{6}/.test(c) ? c.slice(0, 7) : fallback
}

// One colour the club can set: a swatch that opens the picker, a word saying
// whether it is the layout's own ("Auto") or a pick, and a way back.
function ColourField({ label, value, auto, autoLabel, onChange, onClear, testId }) {
  const picked = typeof value === 'string' && value !== ''
  return (
    <div className="flex items-center justify-between gap-2 min-h-8" data-testid={testId}>
      <span className="text-[11px] text-pb-dim font-mono truncate">{label}</span>
      <span className="flex items-center gap-1.5 shrink-0">
        {picked
          ? <button type="button" onClick={onClear} className="text-[10px] font-mono text-pb-faintest hover:text-pb-text underline">Auto</button>
          : <span className="text-[10px] font-mono text-pb-faintest">{autoLabel || 'Auto'}</span>}
        <input type="color" aria-label={label} value={hex6(picked ? value : auto, '#808080')}
          onChange={(e) => onChange(e.target.value)}
          className="w-7 h-7 rounded cursor-pointer border-0 bg-transparent p-0" />
      </span>
    </div>
  )
}

// How the layout sits on the picked background: the veil its own fill puts over
// it, and the dots, stripes and grain it draws on top, each on its own. The
// background's faint diagonal lines are listed too when the picked background
// has them. All default to what the layout always did on a built-in texture and
// to "none" on the club's own photo.
const FINISH_ROWS = [
  { key: 'dots', label: 'Dots' },
  { key: 'stripes', label: 'Stripes' },
  { key: 'grain', label: 'Grain' },
  { key: 'lines', label: 'Background lines' },
]
function BackgroundFinish({ ownPhoto, tint, onTint, finish, showLines, onFinish, onReset, touched }) {
  const rows = FINISH_ROWS.filter((r) => r.key !== 'lines' || showLines)
  return (
    <div className="mt-2 pt-2 border-t pb-hairline flex flex-col gap-2" data-testid="bg-finish">
      <span className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2">Over the background</span>
      <label className="flex items-center gap-2 text-[11px] text-pb-faint font-mono">
        <span className="w-24 shrink-0">Layout tint</span>
        <input type="range" min={0} max={100} step={5} value={Math.round(tint * 100)} data-testid="bg-tint"
          onChange={(e) => onTint(Number(e.target.value) / 100)} className="flex-1 min-w-0" />
        <span className="w-9 text-right text-pb-faintest">{Math.round(tint * 100)}%</span>
      </label>
      {rows.map(({ key, label }) => {
        const v = finish[key]
        const on = v > 0
        return (
          <div key={key} className="flex items-center gap-2 text-[11px] text-pb-faint font-mono" data-testid={`bg-finish-${key}`}>
            <label className="w-24 shrink-0 flex items-center gap-1.5 min-w-0">
              <input type="checkbox" checked={on} data-testid={`bg-finish-${key}-on`}
                onChange={(e) => onFinish(key, e.target.checked ? 1 : 0)} />
              <span className="truncate">{label}</span>
            </label>
            <input type="range" min={10} max={MAX_FINISH * 100} step={10} value={Math.round((on ? v : 1) * 100)} disabled={!on}
              aria-label={`${label} strength`} data-testid={`bg-finish-${key}-strength`}
              onChange={(e) => onFinish(key, Number(e.target.value) / 100)} className="flex-1 min-w-0 disabled:opacity-40" />
            <span className="w-9 text-right text-pb-faintest">{on ? `${Math.round(v * 100)}%` : 'Off'}</span>
          </div>
        )
      })}
      <p className="text-[10px] leading-relaxed text-pb-faintest">
        {ownPhoto
          ? 'Your photo shows as it is: no tint and no pattern. Raise the tint if the text is hard to read on it.'
          : 'The layout lays its own colour (60% by default) and a fine pattern over the background. Lower the tint to see more of it. Each pattern is 100% at the layout\'s own strength.'}
      </p>
      {touched && (
        <button type="button" onClick={onReset} data-testid="bg-finish-reset"
          className="self-start text-[10px] font-mono text-pb-faintest hover:text-pb-text underline">Back to automatic</button>
      )}
    </div>
  )
}

// How solid a picked colour is drawn (an 'alpha' part, layoutParts.js). It only
// acts on a colour somebody picked: on Auto the layout keeps its own soft tint,
// and the slider says so rather than moving nothing.
function AlphaField({ label, value, colourPicked, onChange, onClear, testId }) {
  const pct = Math.round((typeof value === 'number' ? value : 1) * 100)
  return (
    <div className="flex flex-col gap-0.5 min-h-8 justify-center" data-testid={testId}>
      <div className="flex items-center gap-2">
        <span className="text-[11px] text-pb-dim font-mono truncate w-28 shrink-0">{label}</span>
        <input type="range" min={0} max={100} step={5} value={pct} disabled={!colourPicked} aria-label={label}
          onChange={(e) => onChange(Number(e.target.value) / 100)} className="flex-1 min-w-0 disabled:opacity-40" />
        <span className="w-9 text-right text-[10px] font-mono text-pb-faintest">{colourPicked ? `${pct}%` : 'Auto'}</span>
        {colourPicked && typeof value === 'number' && (
          <button type="button" onClick={onClear} className="text-[10px] font-mono text-pb-faintest hover:text-pb-text underline">Reset</button>
        )}
      </div>
      {!colourPicked && <span className="text-[10px] text-pb-faintest">Pick a panel colour above to set how solid it is.</span>}
    </div>
  )
}

// The four colour roles every layout is drawn from, set over whichever palette
// is open. This is the one place a club changes the text colour or the panel
// colour of a post without making a whole new custom palette.
const ROLE_FIELDS = [
  { key: 'primary', label: 'Background' },
  { key: 'secondary', label: 'Panels and shapes' },
  { key: 'accent', label: 'Accent' },
  { key: 'ink', label: 'Text' },
]
// Whether the Brand cards are open, remembered in this browser (folded until opened).
const BRAND_OPEN_KEY = 'bs_brand_open'
function useBrandOpen(which, fallback) {
  const [open, setOpenState] = useState(() => {
    try { const v = JSON.parse(localStorage.getItem(BRAND_OPEN_KEY) || '{}'); return typeof v[which] === 'boolean' ? v[which] || fallback : fallback } catch { return fallback }
  })
  const setOpen = (fn) => setOpenState((cur) => {
    const next = typeof fn === 'function' ? fn(cur) : fn
    try { const v = JSON.parse(localStorage.getItem(BRAND_OPEN_KEY) || '{}'); localStorage.setItem(BRAND_OPEN_KEY, JSON.stringify({ ...v, [which]: next })) } catch { /* private window */ }
    return next
  })
  return [open, setOpen]
}
function ColourRoles({ base, tweaks, onChange, onClear, onReset }) {
  const any = ROLE_FIELDS.some((f) => tweaks[f.key])
  // Folded until opened or until a colour is set: most posts never need it.
  const [open, setOpen] = useBrandOpen('roles', any)
  return (
    <section className="pb-card p-4" data-testid="colour-roles">
      <div className="flex items-center justify-between mb-1">
        <button type="button" onClick={() => setOpen((o) => !o)} data-testid="colour-roles-toggle" className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase hover:text-pb-text">{open ? '– ' : '+ '}Colours</button>
        {any && <button type="button" onClick={onReset} className="text-[10px] font-mono text-pb-faintest hover:text-pb-text underline">Reset all</button>}
      </div>
      {open && <>
      <p className="text-pb-faintest text-[10px] mb-2">The four colours every layout uses.</p>
      <div className="flex flex-col">
        {ROLE_FIELDS.map((f) => (
          <ColourField key={f.key} label={f.label} value={tweaks[f.key]} auto={base?.[f.key]}
            onChange={(v) => onChange(f.key, v)} onClear={() => onClear(f.key)} testId={`role-${f.key}`} />
        ))}
      </div>
      </>}
    </section>
  )
}

// Per-element colours and words for the open layout (social/layoutParts.js).
function LayoutElements({ name, spec, palette, parts, onChange, onClear, onReset }) {
  const groups = [...new Set(spec.map((p) => p.group))]
  const any = spec.some((p) => parts[p.key] !== undefined)
  const [open, setOpen] = useBrandOpen('parts', any)
  return (
    <section className="pb-card p-4" data-testid="layout-elements">
      <div className="flex items-center justify-between mb-1">
        <button type="button" onClick={() => setOpen((o) => !o)} data-testid="layout-elements-toggle" className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase hover:text-pb-text text-left">{open ? '– ' : '+ '}{name}: colours and words <span className="normal-case tracking-normal text-pb-faintest">({spec.length})</span></button>
        {any && <button type="button" onClick={onReset} className="text-[10px] font-mono text-pb-faintest hover:text-pb-text underline">Reset all</button>}
      </div>
      {open && <>
      <p className="text-pb-faintest text-[10px] mb-2">Anything left on Auto follows the colours above.</p>
      {groups.map((g) => (
        <div key={g} className="mb-2 last:mb-0">
          <div className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2 mt-1 mb-0.5">{g}</div>
          {spec.filter((p) => p.group === g).map((p) => p.kind === 'alpha' ? (
            <AlphaField key={p.key} label={p.label} value={parts[p.key]} colourPicked={typeof parts[p.of] === 'string' && parts[p.of] !== ''}
              onChange={(v) => onChange(p.key, v)} onClear={() => onClear(p.key)} testId={`part-${p.key}`} />
          ) : p.kind === 'text' ? (
            <label key={p.key} className="flex items-center justify-between gap-2 min-h-8" data-testid={`part-${p.key}`}>
              <span className="text-[11px] text-pb-dim font-mono truncate">{p.label}</span>
              <input value={parts[p.key] ?? ''} placeholder={p.auto(palette)} maxLength={24}
                onChange={(e) => onChange(p.key, e.target.value)}
                className="w-32 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-xs text-pb-text placeholder:text-pb-faintest font-mono" />
            </label>
          ) : (
            <ColourField key={p.key} label={p.label} value={parts[p.key]} auto={p.auto ? p.auto(palette) : palette.secondary}
              autoLabel={p.autoLabel} onChange={(v) => onChange(p.key, v)} onClear={() => onClear(p.key)} testId={`part-${p.key}`} />
          ))}
        </div>
      ))}
      </>}
    </section>
  )
}
function PaletteSwatch({ pal, selected, onClick }) {
  return (
    <button
      onClick={onClick}
      title={pal.name}
      style={{ background: pal.primary, border: `2px solid ${selected ? pal.accent : 'transparent'}`, borderRadius: 6, width: 36, height: 36, cursor: 'pointer', position: 'relative', overflow: 'hidden' }}
    >
      <span style={{ position: 'absolute', bottom: 0, left: 0, right: 0, height: 10, background: pal.accent }} />
    </button>
  )
}

// Background-texture picker swatch — renders a live miniature of the actual
// SocialBackground variant so clubs can see what they're picking, not just a
// label. 'none' renders a plain ✕ placeholder (no SocialBackground entry).
const BG_SWATCH_SIZE = 40
function BgStyleSwatch({ entry, colors, selected, onClick }) {
  return (
    <button
      onClick={onClick}
      title={entry.label}
      style={{
        width: BG_SWATCH_SIZE, height: BG_SWATCH_SIZE, borderRadius: 6, cursor: 'pointer', overflow: 'hidden', position: 'relative',
        background: colors.primary, border: `2px solid ${selected ? colors.secondary : 'transparent'}`, flexShrink: 0,
      }}
    >
      {entry.key === 'none' ? (
        <span style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', fontFamily: "'JetBrains Mono', monospace", fontSize: 8, color: colors.ink, opacity: 0.5 }}>✕</span>
      ) : (
        <SocialBackground variant={entry.key} colors={colors} size={BG_SWATCH_SIZE} style={{ position: 'absolute', inset: 0 }} />
      )}
    </button>
  )
}

// Saved-Design swatch — the combined "look" (colour + background texture) in
// one preview, so picking a saved design is a single click rather than
// separately re-picking a palette, a texture and a font each time.
const DESIGN_SWATCH_SIZE = 44
function DesignSwatch({ design, selected, onClick }) {
  const bgColors = { primary: design.primary, secondary: design.accent, tertiary: rotateHue(design.accent, 35), paper: BG_DEFAULT_COLORS.paper, ink: design.ink, ...(design.bgColors || {}) }
  return (
    <button
      onClick={onClick}
      title={`${design.name} — ${SOCIAL_BACKGROUNDS.find(s => s.key === design.bgStyle)?.label || 'Clean'}`}
      style={{
        width: DESIGN_SWATCH_SIZE, height: DESIGN_SWATCH_SIZE, borderRadius: 6, cursor: 'pointer', overflow: 'hidden', position: 'relative',
        background: design.primary, border: `2px solid ${selected ? design.accent : 'transparent'}`, flexShrink: 0,
      }}
    >
      {design.bgStyle && design.bgStyle !== 'none' ? (
        <SocialBackground variant={design.bgStyle} colors={bgColors} size={DESIGN_SWATCH_SIZE} style={{ position: 'absolute', inset: 0 }} />
      ) : (
        <span style={{ position: 'absolute', bottom: 0, left: 0, right: 0, height: 8, background: design.accent }} />
      )}
    </button>
  )
}

function SelectedPlayerRow({ sp, idx, onUpdate, onRemove, onMoveUp, onMoveDown, isFirst, isLast }) {
  const { player } = sp
  // Two lines so the tag buttons stay inside the panel: the name and remove
  // button on top, the position and C / VC / WK / DEBUT tags below, wrapping
  // rather than running out over the design.
  return (
    <div data-testid="selected-player-row" className="flex items-start gap-2 p-2 rounded bg-pb-surface border pb-hairline min-w-0">
      <div className="flex flex-col gap-0.5 mt-0.5">
        <button onClick={onMoveUp} disabled={isFirst} className="text-pb-faintest hover:text-pb-text disabled:opacity-20 text-xs leading-none">▲</button>
        <button onClick={onMoveDown} disabled={isLast} className="text-pb-faintest hover:text-pb-text disabled:opacity-20 text-xs leading-none">▼</button>
      </div>
      <div className="flex-1 min-w-0 flex flex-col gap-1.5">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-mono text-[10px] text-pb-faintest shrink-0">{idx + 1}</span>
          <span className="text-sm text-pb-text flex-1 min-w-0 truncate">{player.display_name || player.name}</span>
          <button onClick={onRemove} aria-label="Remove player" className="text-pb-faintest hover:text-red-400 text-xs shrink-0">✕</button>
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <select
            value={sp.role}
            onChange={e => onUpdate({ role: e.target.value })}
            className="font-mono text-[10px] bg-pb-surface2 border pb-hairline rounded px-1 py-0.5 text-pb-text"
          >
            {ROLE_OPTIONS.map(r => <option key={r} value={r}>{r || 'Position'}</option>)}
          </select>
          {(IS_AFL ? ['captain', 'viceCaptain', 'debut'] : ['captain', 'viceCaptain', 'keeper', 'debut']).map(field => {
            const labels = { captain: 'C', viceCaptain: 'VC', keeper: 'WK', debut: 'DEBUT' }
            const active = sp[field]
            return (
              <button
                key={field}
                onClick={() => onUpdate({ [field]: !active })}
                style={active ? { background: 'var(--pb-accent)', color: 'var(--pb-on-accent, var(--pb-bg))' } : {}}
                className={`font-mono text-[10px] px-1.5 py-0.5 rounded border pb-hairline transition-colors ${active ? '' : 'text-pb-faint hover:text-pb-text'}`}
              >
                {labels[field]}
              </button>
            )
          })}
        </div>
      </div>
    </div>
  )
}

function StatRow({ stat, onChange, onRemove }) {
  return (
    <div className="flex gap-2 items-center">
      <input value={stat.label} onChange={e => onChange({ ...stat, label: e.target.value })} placeholder="Label (e.g. Runs)"
        className="flex-1 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-sm text-pb-text placeholder:text-pb-faintest font-mono" />
      <input value={stat.value} onChange={e => onChange({ ...stat, value: e.target.value })} placeholder="Value"
        className="w-24 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-sm text-pb-text placeholder:text-pb-faintest font-mono" />
      <button onClick={onRemove} className="text-pb-faintest hover:text-red-400 text-xs">✕</button>
    </div>
  )
}

function PerformerRow({ p, onChange, onRemove }) {
  return (
    <div className="flex gap-2 items-center">
      <input value={p.last} onChange={e => onChange({ ...p, last: e.target.value, surname: '' })} placeholder="Name"
        className="flex-1 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-sm text-pb-text placeholder:text-pb-faintest" />
      <input value={p.line} onChange={e => onChange({ ...p, line: e.target.value })} placeholder="87 (54) or 3-22 (4)"
        className="w-36 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-sm text-pb-text placeholder:text-pb-faintest font-mono" />
      <button onClick={onRemove} className="text-pb-faintest hover:text-red-400 text-xs">✕</button>
    </div>
  )
}

// Up/down reorder control for roundup rows (fixtures & results).
function RowReorder({ onUp, onDown, isFirst, isLast }) {
  return (
    <div className="flex flex-col gap-0.5 justify-center">
      <button onClick={onUp} disabled={isFirst} className="text-pb-faintest hover:text-pb-text disabled:opacity-20 text-[10px] leading-none">▲</button>
      <button onClick={onDown} disabled={isLast} className="text-pb-faintest hover:text-pb-text disabled:opacity-20 text-[10px] leading-none">▼</button>
    </div>
  )
}

function Field({ label, children }) {
  return (
    <div>
      <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">{label}</label>
      {children}
    </div>
  )
}

function TextInput({ value, onChange, placeholder }) {
  return (
    <input value={value} onChange={e => onChange(e.target.value)} placeholder={placeholder}
      className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text placeholder:text-pb-faintest" />
  )
}

// Trim "… Cricket Club" / "… CC" so a searched opponent shows a tidy name on
// the roundup post (the per-row mono + grade carry the detail).
function cleanClubName(n) {
  return (n || '')
    .replace(/\s+(district\s+|junior\s+)?(cricket|football|amateur\s+football)\s+club$/i, '')
    .replace(/\s+(a?fc|jfc)$/i, '')
    .replace(/\s+c\.?c\.?$/i, '')
    .trim()
}

// "Subiaco Marist Cricket Club" → "Subiaco Marist" (tidy + title-cased for the
// editable opponent field; templates uppercase on render anyway).
function tidyClubName(n) {
  return cleanClubName(n).toLowerCase().replace(/\b[a-z]/g, (c) => c.toUpperCase())
}

// '2022-10-01' → 'Sat 1 Oct'. Written the way a club writes it; a layout that wants
// capitals (the poster styles) upper-cases it itself, so nothing is forced here.
function fmtIsoDate(iso) {
  if (!iso) return ''
  const d = new Date(`${iso}T00:00:00`)
  if (Number.isNaN(d.getTime())) return iso
  const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  return `${DAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}`
}

// The cricket season a day falls in, written the way posts print it ("2026-27").
// An Australian season runs from July to June, so July 2026 onwards is 2026-27.
// Takes an ISO date or a Date; with nothing usable it answers for today, which is
// what an empty Season field means on a post being made now.
function cricketSeasonOf(when) {
  let d = when instanceof Date ? when : (when ? new Date(`${String(when).slice(0, 10)}T00:00:00`) : new Date())
  if (Number.isNaN(d.getTime())) d = new Date()
  const start = d.getMonth() >= 6 ? d.getFullYear() : d.getFullYear() - 1
  return `${start}-${String((start + 1) % 100).padStart(2, '0')}`
}

// AU score notation from a parsed scorecard team: '9/287' (wickets/runs) while
// wickets are in hand, plain total once all out.
function scoreString(t) {
  const total = String(t?.total ?? '').trim()
  if (!total) return ''
  const wk = Number(t?.wickets)
  return Number.isFinite(wk) && wk < 10 ? `${wk}/${total}` : total
}

// Distinctive club-name tokens (drops the generic cricket/club words) used to
// tell "our" innings from the opponent's on an imported scorecard.
function clubTokens(name) {
  return (name || '')
    .toLowerCase()
    .replace(/[^a-z0-9 ]/g, ' ')
    .split(/\s+/)
    .filter((w) => w.length > 2 && !['cricket', 'football', 'club', 'the', 'district', 'junior', 'colts', 'afc', 'fc'].includes(w))
}

// Top 3 batters (most runs, fewer balls breaks ties), shaped for a performer row.
// Name uses the scorecard's "F. SURNAME" short form (consistent across both
// sides); keeps the participant id so the designer can pull a profile photo.
function topBatters(t) {
  return [...(t?.batting || [])]
    .filter((b) => !b.didNotBat && (Number(b.r) > 0 || Number(b.b) > 0))
    .sort((a, b) => (Number(b.r) - Number(a.r)) || (Number(a.b) - Number(b.b)))
    .slice(0, 3)
    .map((b) => ({
      last: b.short || b.last || b.first || '',
      line: `${b.r}${b.notOut ? '*' : ''}${Number(b.b) > 0 ? ` (${b.b})` : ''}`,
      pid: b.pid || null,
      first: b.first || '',
      surname: b.last || '',
    }))
}

// Sensible grade ordering for roundup posts: senior numbered grades first
// (1st, 2nd, 3rd…), then one-day/limited grades, then the rest — each by number.
const _WORD_NUM = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12 }
// A row's grade may carry its own gradeOrder from the club's Manage Grades →
// Order setting (backend-resolved, see social_rounds.py). That always wins —
// it's a considered choice the club made, not a guess from the grade's name —
// and sorts before every un-ordered grade, matching the Manage Grades screen's
// own "anything you haven't ordered sits below the ones you have" rule. Only
// grades with no order set fall back to this name heuristic among themselves.
function gradeSortKey(row) {
  const grade = typeof row === 'string' ? row : (row?.grade || '')
  const order = typeof row === 'object' && row ? row.gradeOrder : null
  const s = grade.toUpperCase().trim()
  if (order != null) return [-1, order, s]
  const ord = s.match(/(\d+)\s*(ST|ND|RD|TH)\b/)
  if (ord) return [0, parseInt(ord[1], 10), s]
  const firstWord = (s.split(/\s+/)[0] || '').toLowerCase()
  if (_WORD_NUM[firstWord] && /GRADE|XI|TEAM/.test(s)) return [0, _WORD_NUM[firstWord], s]
  if (/\bONE\s*DAY\b|\bT20\b|\bLIMITED\b|\bONEDAY\b/.test(s)) {
    const num = s.match(/\d+/)
    return [1, num ? parseInt(num[0], 10) : 99, s]
  }
  const anyNum = s.match(/\d+/)
  return anyNum ? [2, parseInt(anyNum[0], 10), s] : [3, 99, s]
}
function sortByGrade(rows) {
  return [...rows].sort((a, b) => {
    const ka = gradeSortKey(a), kb = gradeSortKey(b)
    return (ka[0] - kb[0]) || (ka[1] - kb[1]) || ka[2].localeCompare(kb[2])
  })
}

// Round import category toggles (Men's / Juniors / Women's ...). A row carries
// the grade's categories, a list, since "Girls Under 14" is junior AND women's;
// it stays while ANY of them is on. A row with none (football, an older pull)
// is never hidden.
const ROUND_CAT_ORDER = ['senior', 'junior', 'womens', 'masters', 'mixed']
const ROUND_CAT_LABELS = { senior: "Men's", junior: 'Juniors', womens: "Women's", masters: 'Masters', mixed: 'Mixed / Other' }
function filterByCats(rows, off) {
  if (!off || !off.length) return rows
  return rows.filter(r => !(r.categories && r.categories.length) || r.categories.some(c => !off.includes(c)))
}

// Top 3 bowlers (most wickets, then fewest runs / best economy).
function topBowlers(t) {
  const overs = (o) => parseFloat(String(o || '0').replace(/[^0-9.]/g, '')) || 0
  return [...(t?.bowling || [])]
    .filter((b) => overs(b.o) > 0 || Number(b.w) > 0)
    .sort((a, b) => (Number(b.w) - Number(a.w)) || (Number(a.r) - Number(b.r)) || (Number(a.econ) - Number(b.econ)))
    .slice(0, 3)
    .map((b) => ({
      last: b.short || b.last || b.first || '',
      line: `${b.w}/${b.r}`,
      pid: b.pid || null,
      first: b.first || '',
      surname: b.last || '',
      overs: b.o != null ? String(b.o) : '',
    }))
}

// Per-row opponent combobox: live club search (api.searchOrgs) with a dropdown,
// while staying a free-text field so a name can still be typed by hand.
function OppRowSearch({ value, onType, onPick, placeholder = 'Opponent (search clubs)…' }) {
  const [results, setResults] = useState([])
  const [searching, setSearching] = useState(false)
  const [open, setOpen] = useState(false)
  const timer = useRef(null)
  const boxRef = useRef(null)
  const search = (q) => {
    onType(q)
    clearTimeout(timer.current)
    if (!q.trim()) { setResults([]); setOpen(false); return }
    timer.current = setTimeout(async () => {
      setSearching(true)
      try { const r = await api.searchOrgs(q); setResults(r || []); setOpen(true) }
      catch { setResults([]) }
      finally { setSearching(false) }
    }, 350)
  }
  return (
    <div ref={boxRef} className="relative">
      <input value={value} onChange={e => search(e.target.value)} placeholder={placeholder}
        className="w-full bg-pb-surface border pb-hairline rounded px-2 py-1 text-sm text-pb-text placeholder:text-pb-faintest" />
      {searching && <span className="absolute right-2 top-1/2 -translate-y-1/2 font-mono text-[8px] text-pb-faintest animate-pulse">…</span>}
      <Dropdown anchorRef={boxRef} open={open && results.length > 0} onClose={() => setOpen(false)} maxHeight={180}
        className="bg-pb-surface border pb-hairline rounded shadow-lg">
        {results.map((org, i) => (
          <button key={org.id || i} onClick={() => { onPick(org); setResults([]); setOpen(false) }}
            className="w-full text-left px-2.5 py-1.5 hover:bg-pb-surface2 flex items-center gap-2 border-b pb-hairline last:border-0">
            {(org.logoURL || org.logo_url) && <img src={org.logoURL || org.logo_url} alt="" className="w-6 h-6 rounded object-contain bg-pb-surface2 shrink-0" />}
            <span className="text-xs text-pb-text flex-1 truncate">{org.name}</span>
            {org.shortName && <span className="font-mono text-[9px] text-pb-faintest">{org.shortName}</span>}
          </button>
        ))}
      </Dropdown>
    </div>
  )
}

// Logo preview / status for a roundup row's pulled opponent crest.
function OppLogoChip({ logo, loading, onClear, alt = null, onUseAlt = null }) {
  if (!logo && !loading) return null
  return (
    <div className="flex items-center gap-2">
      {loading
        ? <span className="font-mono text-[9px] text-pb-faint animate-pulse">Pulling logo…</span>
        : <>
            <img src={logo} alt="" className="h-7 max-w-[88px] object-contain rounded bg-pb-surface" onError={e => { e.target.style.display = 'none' }} />
            <span className="font-mono text-[9px] text-pb-faint">club logo</span>
            {alt && onUseAlt && <button onClick={onUseAlt} className="text-pb-faint hover:text-pb-text text-[10px] underline" title="Use the crest Cricket Australia holds for this club">use official crest</button>}
            <button onClick={onClear} className="text-pb-faintest hover:text-red-400 text-[10px] ml-auto">✕ logo</button>
          </>}
    </div>
  )
}

// Pull a whole round (all grades) from Play.cricket — the multi-match analogue
// of the scorecard URL import. Lets the operator pick a match-day when the club
// played across more than one date. Two ways in: "Pull latest round" hits the
// live feed with no link, or a pasted match link resolves that link's own round
// (onFetchLink). A pasted playhq.com link comes back as a `notice` — a different
// id namespace, so the correction renders as its own amber box.
function RoundImportBox({ hint, status, dates, idx, rowsKey, onPull, onPick, onFetchLink, notice, off = [], onToggleCat, inPlay, onInPlay, competition = false, skipped }) {
  const [link, setLink] = useState('')
  const rowsOf = (d) => (d ? d[rowsKey] || [] : [])
  // Which categories the pull holds, counted on the day being shown.
  const present = ROUND_CAT_ORDER.filter(k => dates.some(d => rowsOf(d).some(r => (r.categories || []).includes(k))))
  const countOn = (k) => rowsOf(dates[idx]).filter(r => (r.categories || []).includes(k)).length
  const fetchLink = () => { const q = link.trim(); if (q) onFetchLink(q) }
  return (
    <div className="mb-4 p-3 rounded border pb-hairline bg-pb-surface2">
      {competition && (<>
        <CompetitionLinkInput onFetch={onFetchLink} busy={status === 'loading'} label="Paste a match or grade link from the round" />
        <p className="text-pb-faintest text-[10px] mt-1.5 leading-relaxed">{COMPETITION_LINK_HELP} Every club in the grade comes through, home team first.</p>
      </>)}
      {!competition && <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mb-2">Auto-fill from match link</p>}
      <div className={competition ? 'flex flex-col gap-2 mt-2' : 'flex flex-col gap-2'}>
        {!competition && <button onClick={onPull} disabled={status === 'loading'}
          className="px-3 py-1.5 rounded text-xs font-mono tracking-wide2 shrink-0 disabled:opacity-50"
          style={{ background: 'var(--pb-accent)', color: 'var(--pb-bg)' }}>
          {status === 'loading' ? 'Loading…' : 'Pull latest round'}
        </button>}
        {onInPlay && (
          <label className="flex items-start gap-2 text-xs font-mono text-pb-text cursor-pointer" data-testid="results-in-play">
            <input type="checkbox" className="mt-0.5" checked={!!inPlay} disabled={status === 'loading'} onChange={e => onInPlay(e.target.checked)} />
            <span>Include games in progress
              <span className="block text-pb-faintest text-[10px] leading-relaxed font-sans">They show as IN PROGRESS with the score so far, and can be removed from the list.</span>
            </span>
          </label>
        )}
        {dates.length > 1 && (
          <select value={idx} onChange={e => onPick(+e.target.value)} aria-label="Match-day"
            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1.5 text-xs text-pb-text font-mono">
            {dates.map((d, i) => (
              <option key={d.date || i} value={i}>{d.label}{d.round ? ` · ${d.round}` : ''} ({rowsOf(d).length})</option>
            ))}
          </select>
        )}
      </div>
      {!competition && (<>
      <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mt-3 mb-1.5">…or paste any match link from that round</p>
      <div className="flex gap-2">
        <input value={link} onChange={e => setLink(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && fetchLink()}
          placeholder="Match link from play.cricket.com.au"
          className="flex-1 min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1.5 text-xs text-pb-text font-mono placeholder:text-pb-faintest" />
        <button onClick={fetchLink} disabled={status === 'loading'}
          className="px-3 py-1.5 rounded text-xs font-mono tracking-wide2 shrink-0 disabled:opacity-50"
          style={{ background: 'var(--pb-accent)', color: 'var(--pb-bg)' }}>Fetch</button>
      </div>
      {notice?.kind === 'playhq' && (
        <div className="mt-2 p-2.5 rounded border border-amber-400/50 bg-amber-400/10">
          <p className="font-mono text-[9px] text-amber-400 leading-relaxed">{notice.message}</p>
          <p className="font-mono text-[9px] text-amber-400/80 mt-1 leading-relaxed">Open your match on play.cricket.com.au and copy the address from there.</p>
        </div>
      )}
      </>)}
      {competition && <PlayhqNotice notice={notice} />}
      {status === 'ok' && dates.length > 0 && present.length > 0 && onToggleCat && (
        <div className="mt-3" data-testid="round-cat-toggles">
          <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mb-1.5">Include</p>
          <div className="flex flex-wrap gap-1.5">
            {present.map(k => {
              const on = !off.includes(k)
              return (
                <button key={k} type="button" onClick={() => onToggleCat(k)} aria-pressed={on}
                  className="px-2.5 py-1 rounded border font-mono text-[10px] tracking-wide2 transition-colors"
                  style={on
                    ? { background: 'var(--pb-accent)', color: 'var(--pb-on-accent, var(--pb-bg))', borderColor: 'var(--pb-accent)' }
                    : { background: 'transparent', color: 'var(--pb-faint)', borderColor: 'var(--pb-hairline, currentColor)' }}>
                  {ROUND_CAT_LABELS[k]} ({countOn(k)})
                </button>
              )
            })}
          </div>
          {present.length === 1 && (
            <p className="font-mono text-[9px] mt-1.5 text-pb-faintest leading-relaxed">
              Only {ROUND_CAT_LABELS[present[0]]} grades came back for this pull. Other grades show up here once the competition has published their {hint}.
            </p>
          )}
        </div>
      )}
      {status === 'ok' && dates.length > 0 && (
        <p className="font-mono text-[9px] mt-1.5 text-green-400">✓ {filterByCats(rowsOf(dates[idx]), off).length} loaded · {[competition ? dates[idx]?.comp : '', dates[idx]?.round && competition ? dates[idx].round : '', dates[idx]?.label].filter(Boolean).join(' · ')}</p>
      )}
      {status === 'ok' && <SkippedNote skipped={skipped} />}
      {status && status !== 'loading' && status !== 'ok' && (
        <p className="font-mono text-[9px] mt-1.5 text-pb-faint">
          {status === 'empty' ? (competition ? 'No matches in that round.' : `No ${hint} found for the current season.`) : `✗ ${status}`}
        </p>
      )}
    </div>
  )
}

// Team of the week — pull the round (the club's latest, the days it was played
// on, or the one a pasted match link names) and set how many of its best
// performers go on the post.
const TOTW_SCOPE_OPTS = [['all', 'All teams'], ['junior', 'Juniors'], ['senior', 'Seniors']]
// What a pull counts: finished games only (a week), or games still in play too (a round).
const TOTW_BASIS_OPTS = [['week', 'Team of the week'], ['round', 'Team of the round']]
const TOTW_RANGE_KEY = 'bs_social_totw_range'
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
function lastSevenDays() {
  const to = new Date(), from = new Date()
  from.setDate(from.getDate() - 6)
  return { from: isoDay(from), to: isoDay(to) }
}
// The period a club last pulled, so a round that always runs Tuesday to Sunday
// is not typed in again each week. Per browser, and only a convenience.
const RR_LIVE_KEY = 'bs_social_results_live'
function readRrLive() {
  try { return localStorage.getItem(RR_LIVE_KEY) !== '0' } catch { return true }
}
function writeRrLive(on) {
  try { localStorage.setItem(RR_LIVE_KEY, on ? '1' : '0') } catch { /* private window */ }
}

function readTotwRange() {
  try {
    const r = JSON.parse(localStorage.getItem(TOTW_RANGE_KEY) || 'null')
    if (r && typeof r.from === 'string' && typeof r.to === 'string') return { from: r.from, to: r.to }
  } catch { /* storage blocked or not JSON: start empty */ }
  return { from: '', to: '' }
}
function writeTotwRange(r) {
  try { localStorage.setItem(TOTW_RANGE_KEY, JSON.stringify(r)) } catch { /* private window */ }
}

function TotwImportBox({ status, notice, data, onPull, onFetchLink, range, onRange, onPullRange, competition = false }) {
  const [link, setLink] = useState('')
  const fetchLink = () => { const q = link.trim(); if (q) onFetchLink(q) }
  const dateCls = 'w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1.5 text-xs text-pb-text font-mono'
  const btnCls = 'px-3 py-1.5 rounded text-xs font-mono tracking-wide2 shrink-0 disabled:opacity-50'
  if (competition) {
    // A workspace has no latest round of its own and no period: a link names the
    // grade round, and every club's players in it are ranked together.
    return (
      <div className="mb-4 p-3 rounded border pb-hairline bg-pb-surface2" data-testid="totw-competition">
        <CompetitionLinkInput onFetch={onFetchLink} busy={status === 'loading'} label="Paste a match or grade link from the round" />
        <p className="text-pb-faintest text-[10px] mt-1.5 leading-relaxed">{COMPETITION_LINK_HELP}</p>
        <PlayhqNotice notice={notice} />
        {status === 'ok' && data && (
          <p className="font-mono text-[9px] mt-1.5 text-green-400">
            ✓ {data.players.length} performers from {data.matches} {data.matches === 1 ? 'match' : 'matches'} · {[data.comp, data.round, data.label].filter(Boolean).join(' · ')}
          </p>
        )}
        {status === 'ok' && data?.capRaised && (
          <p className="font-mono text-[9px] mt-1 text-amber-400 leading-relaxed" data-testid="totw-cap-raised">
            {data.clubs} clubs cannot fill a team of {TOTW_DEFAULT} at {data.capRaised.from} each, so the cap is {data.capRaised.to} a club.
          </p>
        )}
        {status === 'ok' && data?.liveMatches > 0 && (
          <p className="font-mono text-[9px] mt-1 text-amber-400 leading-relaxed" data-testid="totw-live-note">
            {data.liveMatches} of those {data.liveMatches === 1 ? 'match is' : 'matches are'} still in play, so the figures are not final.
          </p>
        )}
        {status === 'ok' && <SkippedNote skipped={data?.skipped} />}
        {status && status !== 'loading' && status !== 'ok' && (
          <p className="font-mono text-[9px] mt-1.5 text-pb-faint">✗ {status}</p>
        )}
        <p className="text-pb-faintest text-[10px] mt-2 leading-relaxed">
          Both sides of every match count. Points: 1 a run, 20 a wicket, 2 a maiden, 8 an outfield catch, stumping or run out, 4 a keeper catch.
        </p>
      </div>
    )
  }
  return (
    <div className="mb-4 p-3 rounded border pb-hairline bg-pb-surface2">
      <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mb-2">Auto-fill from a round</p>
      <button onClick={onPull} disabled={status === 'loading'}
        className={btnCls}
        style={{ background: 'var(--pb-accent)', color: 'var(--pb-bg)' }}>
        {status === 'loading' ? 'Loading…' : 'Pull latest round'}
      </button>
      {onPullRange && range && (
        <div data-testid="totw-range">
          <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mt-3 mb-1.5">…or pick the days the round was played</p>
          <div className="flex flex-wrap gap-2">
            <label className="flex-1 min-w-[9rem] flex flex-col gap-1">
              <span className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2">From</span>
              <input type="date" value={range.from} max={range.to || undefined}
                onChange={e => onRange({ ...range, from: e.target.value })} className={dateCls} />
            </label>
            <label className="flex-1 min-w-[9rem] flex flex-col gap-1">
              <span className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2">To</span>
              <input type="date" value={range.to} min={range.from || undefined}
                onChange={e => onRange({ ...range, to: e.target.value })} className={dateCls} />
            </label>
          </div>
          <div className="flex flex-wrap gap-2 mt-2">
            <button onClick={onPullRange} disabled={status === 'loading' || !range.from || !range.to}
              className={btnCls} style={{ background: 'var(--pb-accent)', color: 'var(--pb-bg)' }}>Pull this period</button>
            <button type="button" onClick={() => onRange(lastSevenDays())}
              className="px-3 py-1.5 rounded border pb-hairline text-xs font-mono tracking-wide2 text-pb-text">Last 7 days</button>
          </div>
          <p className="text-pb-faintest text-[10px] mt-1.5 leading-relaxed">Every completed match your club played in this period counts, whatever day it was on.</p>
        </div>
      )}
      <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mt-3 mb-1.5">…or paste any match link from that round</p>
      <div className="flex gap-2">
        <input value={link} onChange={e => setLink(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && fetchLink()}
          placeholder="Match link from play.cricket.com.au"
          className="flex-1 min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1.5 text-xs text-pb-text font-mono placeholder:text-pb-faintest" />
        <button onClick={fetchLink} disabled={status === 'loading'}
          className={btnCls}
          style={{ background: 'var(--pb-accent)', color: 'var(--pb-bg)' }}>Fetch</button>
      </div>
      {notice?.kind === 'playhq' && (
        <div className="mt-2 p-2.5 rounded border border-amber-400/50 bg-amber-400/10">
          <p className="font-mono text-[9px] text-amber-400 leading-relaxed">{notice.message}</p>
          <p className="font-mono text-[9px] text-amber-400/80 mt-1 leading-relaxed">Open your match on play.cricket.com.au and copy the address from there.</p>
        </div>
      )}
      {status === 'ok' && data && (
        <p className="font-mono text-[9px] mt-1.5 text-green-400">
          ✓ {data.players.length} performers from {data.matches} {data.matches === 1 ? 'match' : 'matches'} · {[data.scope && data.scope !== 'all' ? (data.scope === 'junior' ? 'Juniors' : 'Seniors') : '', data.round, data.label].filter(Boolean).join(' · ')}
        </p>
      )}
      {status === 'ok' && data?.liveMatches > 0 && (
        <p className="font-mono text-[9px] mt-1 text-amber-400 leading-relaxed" data-testid="totw-live-note">
          {data.liveMatches} of those {data.liveMatches === 1 ? 'match is' : 'matches are'} still in play, so {data.liveMatches === 1 ? 'its figures are' : 'their figures are'} not final. Pull again once {data.liveMatches === 1 ? 'it finishes' : 'they finish'}.
        </p>
      )}
      {status && status !== 'loading' && status !== 'ok' && (
        <p className="font-mono text-[9px] mt-1.5 text-pb-faint">✗ {status}</p>
      )}
      <p className="text-pb-faintest text-[10px] mt-2 leading-relaxed">
        Points are the same as the player of the match: 1 a run, 20 a wicket, 2 a maiden, 8 an outfield catch, stumping or run out, 4 a keeper catch. A player who played in two grades counts once, on their better day.
      </p>
    </div>
  )
}

// Whether the pull counts finished games only (a team of the week) or games still
// being played as well (a team of the round). Changing it pulls the same round
// again, and the post's heading follows what the pull was made with.
function TotwBasisPicker({ basis, onChange, busy }) {
  return (
    <div className="mb-4" data-testid="totw-basis">
      <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mb-1.5">Games counted</p>
      <div className="flex flex-wrap gap-1.5">
        {TOTW_BASIS_OPTS.map(([k, label]) => {
          const on = basis === k
          return (
            <button key={k} type="button" onClick={() => onChange(k)} aria-pressed={on} disabled={busy}
              data-testid={`totw-basis-${k}`}
              className="px-3 min-h-8 rounded border font-mono text-[10px] tracking-wide2 transition-colors disabled:opacity-60"
              style={on
                ? { background: 'var(--pb-accent)', color: 'var(--pb-on-accent, var(--pb-bg))', borderColor: 'var(--pb-accent)' }
                : { background: 'transparent', color: 'var(--pb-faint)', borderColor: 'var(--pb-hairline, currentColor)' }}>
              {label}
            </button>
          )
        })}
      </div>
      <p className="text-pb-faintest text-[10px] mt-1.5 leading-relaxed">
        {basis === 'round'
          ? 'Also counts games still being played, including a two-day game that is part way through, so you can post the round before its last game finishes. Those figures can still change.'
          : 'Finished games only, so every figure is final.'}
      </p>
    </div>
  )
}

// Which of the club's teams the team of the week is drawn from. Changing it
// pulls the same round again, since a player's better day is decided among the
// matches in scope.
function TotwScopePicker({ scope, onChange, data, busy }) {
  const counts = data?.scopeMatches
  return (
    <div className="mb-4" data-testid="totw-scope">
      <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mb-1.5">Teams</p>
      <div className="flex flex-wrap gap-1.5">
        {TOTW_SCOPE_OPTS.map(([k, label]) => {
          const on = scope === k
          return (
            <button key={k} type="button" onClick={() => onChange(k)} aria-pressed={on} disabled={busy}
              className="px-3 min-h-8 rounded border font-mono text-[10px] tracking-wide2 transition-colors disabled:opacity-60"
              style={on
                ? { background: 'var(--pb-accent)', color: 'var(--pb-on-accent, var(--pb-bg))', borderColor: 'var(--pb-accent)' }
                : { background: 'transparent', color: 'var(--pb-faint)', borderColor: 'var(--pb-hairline, currentColor)' }}>
              {label}{counts && k !== 'all' ? ` (${counts[k]})` : ''}
            </button>
          )
        })}
      </div>
      <p className="text-pb-faintest text-[10px] mt-1.5 leading-relaxed">
        Juniors are the grades marked Juniors on the Grades screen (under-age teams and girls' age groups). Seniors are every other grade, men's and women's. Fix a grade there if it lands on the wrong side.
      </p>
    </div>
  )
}

// How many players the team has, 6 to 14. Reads and writes the selected list
// itself, so a player added or removed by hand moves the number too.
function TotwSizeStepper({ count, poolSize, onChange }) {
  const canGrow = count < TOTW_MAX && (poolSize == null || count < poolSize)
  const btn = 'w-8 h-8 rounded border pb-hairline font-mono text-base text-pb-text disabled:opacity-30'
  return (
    <div data-testid="totw-size">
      <div className="flex items-center gap-3">
        <button className={btn} disabled={count <= TOTW_MIN} onClick={() => onChange(count - 1)} aria-label="Fewer players">−</button>
        <span className="font-mono text-sm text-pb-text w-8 text-center" data-testid="totw-count">{count}</span>
        <button className={btn} disabled={!canGrow} onClick={() => onChange(count + 1)} aria-label="More players">+</button>
        <span className="font-mono text-[10px] text-pb-faint">of {TOTW_MIN} to {TOTW_MAX}{poolSize != null ? ` · ${poolSize} ranked` : ''}</span>
      </div>
      {count < TOTW_MIN && (
        <p className="font-mono text-[9px] mt-1.5 text-amber-400">A team of the week is at least {TOTW_MIN} players.{poolSize != null && poolSize < TOTW_MIN ? ` Only ${poolSize} played that round.` : ''}</p>
      )}
    </div>
  )
}

// Best performers (a size) or a set make-up (so many of each seat). In the
// make-up the size is the sum of the seats, so there is no separate stepper.
function TotwTeamShape({ mode, onMode, makeup, onMakeup, data, count, onSize }) {
  const pool = data?.players || null
  const have = pool ? poolKinds(pool) : null
  const total = makeupSize(makeup)
  const result = pool && mode === 'makeup' ? pickMakeup(pool, makeup) : null
  const warn = result ? shortfallText(result.short, result.picks.length, result.wanted) : ''
  const btn = 'w-8 h-8 rounded border pb-hairline font-mono text-base text-pb-text disabled:opacity-30'
  const tab = (on) => (on
    ? { background: 'var(--pb-accent)', color: 'var(--pb-on-accent, var(--pb-bg))', borderColor: 'var(--pb-accent)' }
    : { background: 'transparent', color: 'var(--pb-faint)', borderColor: 'var(--pb-hairline, currentColor)' })
  const seats = [...MAKEUP_KINDS, 'ANY']
  return (
    <div data-testid="totw-shape">
      <div className="flex flex-wrap gap-1.5 mb-3">
        {[['best', 'Best performers'], ['makeup', 'Set the make-up']].map(([k, label]) => (
          <button key={k} type="button" aria-pressed={mode === k} onClick={() => onMode(k)}
            className="px-3 min-h-8 rounded border font-mono text-[10px] tracking-wide2 transition-colors" style={tab(mode === k)}>{label}</button>
        ))}
      </div>
      {mode === 'best' ? (
        <TotwSizeStepper count={count} poolSize={pool ? pool.length : null} onChange={onSize} />
      ) : (
        <div data-testid="totw-makeup">
          <div className="flex flex-col gap-1.5">
            {seats.map(k => {
              const n = Number(makeup[k]) || 0
              return (
                <div key={k} className="flex items-center gap-2" data-testid={`totw-seat-${k}`}>
                  <span className="text-xs text-pb-text w-32 shrink-0">{MAKEUP_LABELS[k]}</span>
                  <button className={btn} disabled={n <= 0} onClick={() => onMakeup({ ...makeup, [k]: n - 1 })} aria-label={`Fewer ${MAKEUP_LABELS[k].toLowerCase()}`}>−</button>
                  <span className="font-mono text-sm text-pb-text w-6 text-center" data-testid={`totw-seat-${k}-count`}>{n}</span>
                  <button className={btn} disabled={total >= TOTW_MAX} onClick={() => onMakeup({ ...makeup, [k]: n + 1 })} aria-label={`More ${MAKEUP_LABELS[k].toLowerCase()}`}>+</button>
                  {have && k !== 'ANY' && <span className="font-mono text-[9px] text-pb-faintest">{have[k]} played</span>}
                </div>
              )
            })}
          </div>
          <div className="flex flex-wrap items-center gap-3 mt-2">
            <span className="font-mono text-[10px] text-pb-faint" data-testid="totw-makeup-total">Team of {total} · {TOTW_MIN} to {TOTW_MAX}</span>
            <button type="button" onClick={() => onMakeup({ ...FANTASY_MAKEUP })}
              className="px-3 min-h-8 rounded border pb-hairline font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text">Fantasy mix 4 · 1 · 3 · 3</button>
          </div>
          {total < TOTW_MIN && (
            <p className="font-mono text-[9px] mt-1.5 text-amber-400">A team of the week is at least {TOTW_MIN} players.</p>
          )}
          {warn && <p className="font-mono text-[9px] mt-1.5 text-amber-400 leading-relaxed" data-testid="totw-makeup-warn">{warn}</p>}
          <p className="text-pb-faintest text-[10px] mt-1.5 leading-relaxed">
            Each place goes to the best performer of that kind. A keeper is whoever the scorecard lists as one (or took a keeper catch or stumping), an all-rounder scored 20 or more and took a wicket, and the rest are batters or bowlers by what earned them more points. Best of the rest takes the next best performer of any kind.
          </p>
        </div>
      )}
    </div>
  )
}

// The whole Team of the Week pull panel: which teams, which round, what shape.
// One component so the full editor and the phone quick-post cannot drift apart.
function TotwControls({ t }) {
  const busy = t.import.status === 'loading'
  return (
    <>
      <TotwBasisPicker basis={t.plan.basis} onChange={t.onBasis} busy={busy} />
      {t.competition
        ? <TotwClubCap cap={t.plan.cap || 0} onChange={t.onCap} busy={busy} clubs={t.import.data?.clubs || 0} size={t.count || TOTW_DEFAULT} />
        : <TotwScopePicker scope={t.plan.scope} onChange={t.onScope} data={t.import.data} busy={busy} />}
      <TotwImportBox status={t.import.status} notice={t.import.notice} data={t.import.data}
        onPull={t.onPull} onFetchLink={t.onFetchLink} competition={t.competition}
        range={t.plan.range} onRange={t.onRange} onPullRange={t.onPullRange} />
      <TotwTeamShape mode={t.plan.mode} onMode={t.onMode} makeup={t.plan.makeup} onMakeup={t.onMakeup}
        data={t.import.data} count={t.count} onSize={t.onSize} />
    </>
  )
}

// Split rows into n contiguous chunks with sizes as even as possible
// (11 rows over 2 pages → 6 + 5). Used to spread a roundup across a carousel.
function chunkEven(rows, n) {
  const count = Math.max(1, n | 0)
  const base = Math.floor(rows.length / count)
  const extra = rows.length % count
  const out = []
  let pos = 0
  for (let i = 0; i < count; i++) {
    const size = base + (i < extra ? 1 : 0)
    out.push(rows.slice(pos, pos + size))
    pos += size
  }
  return out
}

// HTML5 drag-and-drop reorder for the roundup row cards (fixtures & results
// share it). The grab handle carries `draggable`; the card is the drop target.
function useRowDrag(setRows) {
  const dragIdx = useRef(null)
  const [overIdx, setOverIdx] = useState(null)
  const onDragStart = (i) => (e) => {
    dragIdx.current = i
    e.dataTransfer.effectAllowed = 'move'
    try { e.dataTransfer.setData('text/plain', String(i)) } catch { /* older engines */ }
  }
  const onDragOver = (i) => (e) => {
    e.preventDefault()
    e.dataTransfer.dropEffect = 'move'
    setOverIdx(cur => (cur === i ? cur : i))
  }
  const onDrop = (i) => (e) => {
    e.preventDefault()
    const from = dragIdx.current
    dragIdx.current = null
    setOverIdx(null)
    if (from == null || from === i) return
    setRows(rows => {
      if (from < 0 || from >= rows.length || i < 0 || i >= rows.length) return rows
      const next = [...rows]
      const [moved] = next.splice(from, 1)
      next.splice(i, 0, moved)
      return next
    })
  }
  const onDragEnd = () => { dragIdx.current = null; setOverIdx(null) }
  return { overIdx, onDragStart, onDragOver, onDrop, onDragEnd }
}

// A ranked POTM player as the scorecard's MOTM block: name and the one-line
// figures ("64* (34) · 2/22"). `prev.team` is kept; the scorecard owns it.
function scMotmOf(pl, prev = {}) {
  const bits = []
  if (pl.batting) bits.push(`${pl.batting.r}${pl.batting.notOut ? '*' : ''} (${pl.batting.b})`)
  if (pl.bowling) bits.push(`${pl.bowling.w}/${pl.bowling.r}`)
  return { ...prev, first: pl.first || '', last: pl.last || '', line: bits.join(' · ') }
}

// Ranked-player label for the POTM import's player select — name plus whichever
// stat blocks the scorecard actually holds ("J. BARENDSE · 64 (71) · 2/22").
function potmPlayerLabel(p) {
  const name = p.short || [p.first ? `${p.first[0]}.` : '', (p.last || '').toUpperCase()].filter(Boolean).join(' ') || 'Player'
  const bits = [name]
  if (p.football) {
    const f = p.football
    if (f.bog_ranking) bits.push(`BOG #${f.bog_ranking}`)
    bits.push(`${f.goals || 0}.${f.behinds || 0}`)
    return bits.join(' · ')
  }
  if (p.batting) bits.push(`${p.batting.r}${p.batting.notOut ? '*' : ''} (${p.batting.b})`)
  if (p.bowling) bits.push(`${p.bowling.w}/${p.bowling.r}`)
  if (p.fielding && (p.fielding.catches || p.fielding.stumpings)) {
    bits.push(`${p.fielding.catches || 0} ct${p.fielding.stumpings ? ` · ${p.fielding.stumpings} st` : ''}`)
  }
  return bits.join(' · ')
}

// Helper line under every match-link box — the playhq.com id-namespace gotcha.
const LINK_HELP = IS_AFL
  ? "Paste a BetterFootball match link, or just press Fetch to pick from your recent games."
  : "Use the link from play.cricket.com.au. A playhq.com link uses a different match ID, but we'll help you find your match if you paste one."

const NO_RECENT_MATCHES = "We couldn't find any completed matches for your club this season to match that link against."

// Shown when the pasted link can't name one match on its own. A playhq.com
// game-centre URL carries PlayHQ's own short code (e.g. .../game-centre/abecedd5),
// which is a different id namespace from the Cricket Australia match GUID our
// scorecards are keyed on — there's no way to translate one into the other, so
// the club's own recent matches are offered instead, narrowed to the grade in
// the link.
function MatchPickList({ picks, onPick, onDismiss }) {
  if (!picks?.matches?.length) return null
  const isPlayhq = picks.source === 'playhq'
  return (
    <div className="mt-2">
      {isPlayhq && (
        <div className="mb-2 p-2.5 rounded border border-amber-400/50 bg-amber-400/10">
          <p className="font-mono text-[10px] text-amber-400 leading-relaxed">That's a playhq.com link. BetterPosts pulls match data from play.cricket.com.au.</p>
          {picks.message && <p className="font-mono text-[9px] text-amber-400/80 mt-1 leading-relaxed">{picks.message}</p>}
        </div>
      )}
      <div className="rounded border pb-hairline bg-pb-surface p-2">
      <div className="flex items-start gap-2 mb-2">
        <p className="flex-1 font-mono text-[9px] text-pb-faint leading-relaxed">{isPlayhq ? 'Pick your match below.' : picks.message}</p>
        <button onClick={onDismiss} className="font-mono text-[9px] text-pb-faint hover:text-pb-text shrink-0">✕</button>
      </div>
      <div className="flex flex-col gap-1 max-h-64 overflow-y-auto">
        {picks.matches.map((m) => (
          <button key={m.match_id} onClick={() => onPick(m.match_id)}
            className="text-left px-2 py-1.5 rounded border pb-hairline bg-pb-surface2 hover:border-pb-accent transition-colors">
            <div className="text-pb-text text-[12px] truncate">v {m.opponent || 'TBC'}</div>
            <div className="font-mono text-[9px] text-pb-faint truncate">
              {[m.grade, m.round, m.date, m.home_away === 'H' ? 'Home' : 'Away'].filter(Boolean).join(' · ')}
            </div>
          </button>
        ))}
      </div>
      </div>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// MAIN PAGE
// ─────────────────────────────────────────────────────────────────────────────
// The untouched Style defaults, in the exact key order the style snapshot is
// built with — used to tell "changed something" from "just visited the page"
// before any style has ever been stored server-side.
// The background's own settings (the club's photo, veil, texture, crest
// watermark and background word) ride with it, so a background set on one post
// is the background of every post, for every admin of the club.
const DEFAULT_STYLE_JSON = JSON.stringify({
  palette: 'club', dark: true, font: 'barlow', bg: 'none',
  bg_colors: {}, palettes: [], designs: [], lineup_card: LINEUP_CARD_DEFAULTS,
  bg_url: null, bg_tint: null, bg_texture: null, bg_logo: false, bg_logo_op: 0.15, bg_text: '', bg_text_op: 0.16,
  bg_finish: {},
  // The club's starred layouts (template ids), shown first in each post type's list.
  favourite_layouts: [],
  // What the chips beside each roundup row show: 'form', 'h2h' or 'off'.
  round_chips: 'form',
  // The Colours card's overrides (primary, secondary, accent, ink) over the open palette.
  roles: {},
  // Each layout's own colours, strengths and words, keyed by post type (layoutParts.js).
  parts: {},
  // The photo look on a built-in layout's own photos (Effects with nothing selected).
  photo_fx: null,
})
// Keys in the same order as styleSnapshot below: the two are compared as JSON
// strings, so a different order reads as a change and saves the defaults back.
// Only real layout ids, once each: a stored list may name a layout this build
// does not have (football, or one since removed), which is kept but never shown.
// Only the four role keys, each a plain #rrggbb.
const cleanRoles = (v) => {
  const out = {}
  if (v && typeof v === 'object') ROLE_KEYS.forEach((k) => { if (/^#[0-9a-fA-F]{6}$/.test(v[k] || '')) out[k] = v[k] })
  return out
}
// This browser's copy of the Colours overrides, with the club it was set for.
// An untagged copy is from before the tag existed, so nobody knows whose it is.
const readStoredRoles = () => {
  try {
    const v = JSON.parse(localStorage.getItem('bs_social_roles') || '{}') || {}
    if (v && typeof v === 'object' && 'roles' in v) return { org: typeof v.org === 'string' ? v.org : null, roles: cleanRoles(v.roles) }
    return { org: null, roles: cleanRoles(v) }
  } catch { return { org: null, roles: {} } }
}
// This browser's copy of the layout parts, with the club it was set for. The
// copy from before the tag has no owner on record; the first club to open the
// editor adopts it (it was every club's before, so that is no worse) and tags it.
const readStoredParts = () => {
  try {
    const v = JSON.parse(localStorage.getItem('bs_social_parts') || '{}') || {}
    if (v && typeof v === 'object' && 'parts' in v && ('org' in v)) return { org: typeof v.org === 'string' ? v.org : null, tagged: true, parts: cleanPartsMap(v.parts) }
    return { org: null, tagged: false, parts: cleanPartsMap(v) }
  } catch { return { org: null, tagged: false, parts: {} } }
}
// This browser's copy of the photo look, with the club it was set for. The copy
// from before the tag is adopted by the first club to open the editor, as parts are.
const readStoredPhotoFx = () => {
  try {
    const v = JSON.parse(localStorage.getItem('bs_social_photo_fx') || 'null')
    if (v && typeof v === 'object' && 'org' in v && 'fx' in v) return { org: typeof v.org === 'string' ? v.org : null, tagged: true, fx: cleanPhotoFx(v.fx) }
    return { org: null, tagged: false, fx: cleanPhotoFx(v) }
  } catch { return { org: null, tagged: false, fx: null } }
}
const cleanFavourites = (v) => (Array.isArray(v) ? [...new Set(v.filter((x) => typeof x === 'string' && x.length <= 16))] : [])

// Saved templates live in their own table now (one row each), not in the Style
// blob. The browser keeps a copy so the editor opens with them before the
// network answers, and so a template that could not be sent is not lost.
const TEMPLATES_CACHE_KEY = 'bs_social_templates'
const ACTIVE_TEMPLATE_KEY = 'bs_social_active_template'
const readTemplateCache = () => {
  try {
    const list = JSON.parse(localStorage.getItem(TEMPLATES_CACHE_KEY) || '[]')
    return Array.isArray(list) ? list.filter((t) => t && typeof t.key === 'string') : []
  } catch { return [] }
}
const writeTemplateCache = (list) => {
  try { localStorage.setItem(TEMPLATES_CACHE_KEY, JSON.stringify(list)) } catch { /* quota: the server copy is the real one */ }
}
// Key order is not stable across a round trip through the server's JSON
// storage, so "is this the same work" compares with the keys sorted.
const stable = (v) => {
  if (Array.isArray(v)) return `[${v.map(stable).join(',')}]`
  if (v && typeof v === 'object') return `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${stable(v[k])}`).join(',')}}`
  return JSON.stringify(v ?? null)
}
// Two block lists are "the same work" when everything but the random ids agrees.
const blocksSig = (items) => stable((items || []).map(({ id, ...rest }) => rest))

export default function AdminSocialPost() {
  // This screen builds posts that get published. Tell the server so anyone who
  // asked to be removed from the public site is left out of everything it reads
  // (roster, selection, scorecards), even for a signed-in admin. A layout effect
  // runs before any child's fetch effect, so the very first request carries it.
  useLayoutEffect(() => {
    setPublishingContext(true)
    return () => setPublishingContext(false)
  }, [])
  const location = useLocation()
  const navigate = useNavigate()
  // Which rail tool's panel is showing. A data-driven post type opens on the
  // "Get your data" step so the source is collected before editing; everything
  // else starts on Content.
  const [tool, setTool] = useState(() => {
    // A ?template= link (a tracker section's Make post) opens its tab's data step too.
    const q = new URLSearchParams(window.location.search)
    const t = q.get('type') || TAB_MAP[q.get('template')]
    return t && DATA_TABS.includes(t) ? 'source' : 'content'
  })
  // Post types whose data step has already been shown this session (so switching
  // back to a tab doesn't force the step again).
  const sourceSeen = useRef(new Set())
  // BetterSelect fixtures with saved XIs, for the lineup source step.
  const [sourceFixtures, setSourceFixtures] = useState(null)
  const [lineupLoad, setLineupLoad] = useState(null)
  // Play.Cricket-published team lists for the same lineup source step — an
  // admin can pull from either, per post (see loadLineupFromPlayCricket).
  const [pcFixtures, setPcFixtures] = useState(null)
  // Football has no BetterSelect, so its only lineup source is the published
  // team list the football backend serves on the same /lineups path.
  const [lineupSourceKind, setLineupSourceKind] = useState(IS_AFL ? 'playcricket' : 'betterselect')
  // Once the admin has manually picked a source, stop auto-defaulting it.
  const lineupSourceTouched = useRef(false)
  // Hidden file input the inspector's "Replace" drives; remembers which image
  // block to fill.
  const blankImgInputRef = useRef(null)
  const pendingImgItem = useRef(null)
  // The club's own design (a Canva export) for the blank canvas.
  const designInputRef = useRef(null)
  const [designBusy, setDesignBusy] = useState(false)
  const [clubStyle, setClubStyle] = useState(true)
  // (C), (VC), (WK) and DEBUT after the names on "Your template", from the flags set in Content.
  const [templateMarks, setTemplateMarks] = useState(true)
  // Club media library (persisted via the social-media API).
  const [mediaAssets, setMediaAssets] = useState([])
  // Below md the editor drops its drag canvas for a guided phone quick-post
  // (unless the user taps "Full editor").
  const [isMobile, setIsMobile] = useState(() => (typeof window !== 'undefined' ? window.innerWidth < 768 : false))
  const [forceFullEditor, setForceFullEditor] = useState(false)
  useEffect(() => {
    const onResize = () => setIsMobile(window.innerWidth < 768)
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])
  const [settings, setSettings] = useState(null)
  // An association socials workspace: no club behind it, every pull reads a
  // whole grade from a pasted link. `compTeam` is the side a Lineup, Player of
  // the Match or Final Score post features, in place of the workspace's own name
  // and crest; null shows the workspace.
  const isAssoc = settings?.workspace_kind === 'association'
  const [compTeam, setCompTeam] = useState(null)
  const visibleTabs = isAssoc ? TABS.filter(t => !ASSOC_HIDDEN_TABS.has(t.key)) : TABS.filter(t => !ASSOC_ONLY_TABS.has(t.key))
  const [allPlayers, setAllPlayers] = useState([])
  const [manualPlayerOpen, setManualPlayerOpen] = useState(false)
  const [adminSponsors, setAdminSponsors] = useState([])
  const [loading, setLoading] = useState(true)
  const [exporting, setExporting] = useState(false)
  const [exportError, setExportError] = useState(null)
  const [previewOpen, setPreviewOpen] = useState(false)
  // "That worked, and here is where it went" — shown under the header after a
  // save, because the two save buttons put things in two very different places.
  const [savedNote, setSavedNote] = useState(null)
  const [savingToClubRoom, setSavingToClubRoom] = useState(false)
  const [clubRoomSaved, setClubRoomSaved] = useState(false)

  const [templateId, setTemplateId] = useState(() => {
    // A ?type= deep link (from the Start screen or the dashboard) wins over the
    // last-used template so the editor opens on the requested post type, and a
    // ?template= one names a single layout. Both already skip the Start screen
    // (see showStart); until now only ?type= actually chose anything, so a link
    // naming a layout opened on whatever was last used instead.
    const p = new URLSearchParams(window.location.search)
    const one = p.get('template')
    if (one && TEMPLATES.some((t) => t.id === one)) return one
    const t = p.get('type')
    if (t && TAB_FIRST[t]) return TAB_FIRST[t]
    // An imported layout is its blocks, which are not kept across a reload: open its tab on a built-in layout instead.
    const last = localStorage.getItem('bs_social_template') || LINEUP_DEFAULT
    return isCustomLayout(last) ? (TAB_FIRST[TAB_MAP[last]] || LINEUP_DEFAULT) : last
  })
  const [paletteKey, setPaletteKey] = useState(() =>
    localStorage.getItem('bs_social_palette') || 'club'
  )
  const [darkMode, setDarkMode] = useState(() => {
    try { return JSON.parse(localStorage.getItem('bs_social_dark') ?? 'true') } catch { return true }
  })
  const [fontKey, setFontKey] = useState(() =>
    localStorage.getItem('bs_social_font') || 'barlow'
  )
  // Display options a club sets once and keeps (this browser): a face for player
  // names and scores, and club names without "Cricket Club" on the end.
  const [namesFontKey, setNamesFontKey] = useState(() => {
    try { return localStorage.getItem('bs_social_names_font') || '' } catch { return '' }
  })
  const [shortClubNames, setShortClubNames] = useState(() => {
    try { return localStorage.getItem('bs_social_short_names') === '1' } catch { return false }
  })
  useEffect(() => { try { localStorage.setItem('bs_social_names_font', namesFontKey) } catch { /* private window */ } }, [namesFontKey])
  useEffect(() => { try { localStorage.setItem('bs_social_short_names', shortClubNames ? '1' : '0') } catch { /* private window */ } }, [shortClubNames])
  // Fixtures and Results lists: "vs" on every row (no "@" on away games), and the
  // opponent as a club ("Maddington Cricket Club") rather than a grade team.
  const [roundOpts, setRoundOpts] = useState(() => {
    try { return { allVs: false, clubOnly: false, ...(JSON.parse(localStorage.getItem('bs_social_round_opts') || '{}') || {}) } } catch { return { allVs: false, clubOnly: false } }
  })
  useEffect(() => { try { localStorage.setItem('bs_social_round_opts', JSON.stringify(roundOpts)) } catch { /* private window */ } }, [roundOpts])
  // Result · Classic: put the club name and logo on the left and the result on the right.
  const [resultSwap, setResultSwap] = useState(false)
  // The club's own display font (Typography settings — a preset or an uploaded
  // file) offered as one more entry in the font picker, key 'club_font'. Null
  // when the club hasn't chosen one; picking it then falls back to Barlow via
  // the displayFont lookup below, so a stale saved style can't break a post.
  const clubFont = useMemo(() => {
    if (!settings) return null
    const fonts = resolveClubFonts(settings)
    const d = fonts.display
    if (!d?.cssFamily) return null
    // A single-weight face renders at its real weight — asking for heavier
    // only synthesises a smeared bold (see lib/theme.js). Multi-weight
    // families use the club's chosen weight.
    const weight = d.oneWeight
      ? (typeof d.fontFace?.weight === 'number' ? d.fontFace.weight : 400)
      : fontWeightFor(fonts, 'display')
    const label = (d.cssFamily.split(',')[0] || '').replace(/'/g, '').trim()
    return { key: 'club_font', name: `Club font — ${label}`, family: d.cssFamily, weight, fontFace: d.fontFace }
  }, [settings])
  // This page renders standalone (no ModuleLayout, so no club-theme style
  // tag) — an UPLOADED club font needs its @font-face injected here or the
  // preview falls back to the stack. Presets are Google families already
  // loaded site-wide via index.html.
  useEffect(() => {
    if (!clubFont?.fontFace) return undefined
    const style = document.createElement('style')
    style.id = 'social-club-font'
    style.textContent = buildFontFaceCss({ display: { fontFace: clubFont.fontFace } })
    document.head.appendChild(style)
    return () => style.remove()
  }, [clubFont])
  // The shape of the canvas the post is designed on — square, 4:5 portrait or
  // 9:16 story. Persisted like the other Style controls, since a club that
  // posts to one place mostly keeps posting to it.
  const [postSize, setPostSize] = useState(() =>
    localStorage.getItem('bs_social_post_size') || DEFAULT_POST_SIZE
  )
  useEffect(() => { localStorage.setItem('bs_social_post_size', postSize) }, [postSize])
  // Background texture, layered over any template — persisted like the other
  // Style controls so a club's preferred "finish" carries between posts.
  const [bgStyle, setBgStyle] = useState(() =>
    localStorage.getItem('bs_social_bg') || 'none'
  )
  // Per-style colour overrides — every SocialBackgrounds variant shares the
  // same 5-key colour set (primary/secondary/tertiary/paper/ink), so this is
  // keyed by bgStyle -> partial colour object, merged over the club-palette
  // default (paletteToBgColors) when not customised.
  const [bgColors, setBgColors] = useState(() => {
    try { return JSON.parse(localStorage.getItem('bs_social_bg_colors') || '{}') } catch { return {} }
  })
  // A big typed word/number laid behind everything on the background — "100",
  // "1ST GRADE", "ROUND 1". Free text, works with any bgStyle. Persisted like
  // the style controls above so it carries between posts.
  const [bgBigText, setBgBigText] = useState(() => localStorage.getItem('bs_social_bg_text') || '')
  const [bgBigTextOpacity, setBgBigTextOpacity] = useState(() => Number(localStorage.getItem('bs_social_bg_text_op')) || 0.16)
  // Low-opacity club-crest watermark, centred over the background.
  const [bgLogoOn, setBgLogoOn] = useState(() => localStorage.getItem('bs_social_bg_logo') === '1')
  const [bgLogoOpacity, setBgLogoOpacity] = useState(() => Number(localStorage.getItem('bs_social_bg_logo_op')) || 0.15)
  // A club's own uploaded background photo — a small library kept separate
  // from the general Photos pool (kind='background' on the same table), one
  // picked per post. bgStyle is set to the sentinel 'custom-image' while one
  // is active; bgCustomUrl carries which.
  const [bgAssets, setBgAssets] = useState([])
  const [bgCustomUrl, setBgCustomUrl] = useState(() => {
    try { return localStorage.getItem('bs_social_bg_url') || null } catch { return null }
  })
  // How a layout sits on that background. Both are null until the club touches
  // them, which means "automatic": the built-in textures keep the layout's own
  // 60% fill and its dots, stripes and grain (as they always have), and the
  // club's own photo gets neither, because a veil and a dot pattern over a
  // photo somebody uploaded is the opposite of what uploading it was for.
  const [bgTint, setBgTint] = useState(() => {
    const v = localStorage.getItem('bs_social_bg_tint')
    return v === null || v === '' || isNaN(Number(v)) ? null : Math.max(0, Math.min(1, Number(v)))
  })
  const [bgTexture, setBgTexture] = useState(() => {
    const v = localStorage.getItem('bs_social_bg_texture')
    return v === '1' ? true : v === '0' ? false : null
  })
  // Each texture on its own: the layout's dots, stripes and grain and the
  // background's diagonal lines, as a strength (1 is the layout's own, 0 off).
  // A kind that is absent follows bgTexture above, so a style stored before
  // these existed opens exactly as it did.
  const [bgFinish, setBgFinish] = useState(() => {
    try { return cleanFinish(JSON.parse(localStorage.getItem('bs_social_bg_finish') || '{}')) } catch { return {} }
  })
  // Colour roles the club has set over whichever palette is open: the same four
  // roles every layout is drawn from (background, panel, accent, text), so one
  // change reaches all of them. Only the keys somebody touched are stored. They
  // belong to the club (socials_style.roles): kept only in the browser, an accent
  // set on one club rode over the next club's Club palette.
  const [roleTweaks, setRoleTweaks] = useState(() => readStoredRoles().roles)
  // Per-element colours and words for the open layout, keyed by post type
  // (layoutParts.js `partsKey`). A part that is absent is what the layout always drew.
  // Squad Collage (DL9): who is in it and in what order. `order` holds player
  // ids as the club arranged them; a picked player not in it follows in lineup
  // order. `off` are left out. Nothing set means the first players with photos.
  const [collage, setCollage] = useState({ order: [], off: [] })
  // The opposition's colour, read from their crest (Match Day V's away colour).
  const [awayCrest, setAwayCrest] = useState({ logo: null, hex: null })
  // Ladder & Leaders: the club's team ladders (null, 'loading', 'error' or the
  // /ladders/teams payload), what is picked, and the leaderboard read for it.
  const [ladders, setLadders] = useState(null)
  const [standingsPick, setStandingsPick] = useState({ teamKey: '', viewIdx: 0, opp: '', leaderKind: 'batting', leaderSeason: null, leaderGrade: '' })
  const [leaderRows, setLeaderRows] = useState({ key: '', status: 'idle', rows: [] })
  const [clubSeasons, setClubSeasons] = useState(null)
  const patchStandings = (p) => setStandingsPick((cur) => ({ ...cur, ...p }))
  // Past results against the opponent: shown by default, the grade filter off.
  const [pastOpts, setPastOpts] = useState(() => {
    try { const v = JSON.parse(localStorage.getItem('bs_social_past') || 'null'); if (v && typeof v === 'object') return { on: v.on !== false, gradeOnly: !!v.gradeOnly } } catch { /* private window */ }
    return { on: true, gradeOnly: false }
  })
  useEffect(() => { try { localStorage.setItem('bs_social_past', JSON.stringify(pastOpts)) } catch { /* private window */ } }, [pastOpts])
  // Roundup chips: recent form (default), head to head, or off. Saved with the
  // club's Style so every admin's posts agree; the browser keeps a copy.
  const [roundChips, setRoundChips] = useState(() => {
    try { return cleanRoundChips(localStorage.getItem('bs_social_round_chips')) } catch { return 'form' }
  })
  useEffect(() => { try { localStorage.setItem('bs_social_round_chips', roundChips) } catch { /* private window */ } }, [roundChips])
  const [pastRec, setPastRec] = useState({ key: '', status: 'idle', data: null })
  // A photo look for the pictures a built-in layout draws (its cut-outs, the
  // Hero Image upload, the player of the match). Set in Effects with nothing
  // selected; saved with a template. null means the photos are left alone.
  // It belongs to the club (socials_style.photo_fx), like the layout parts.
  const [photoFx, setPhotoFx] = useState(() => readStoredPhotoFx().fx)
  // They belong to the club (socials_style.parts), like the Colours overrides.
  const [layoutParts, setLayoutParts] = useState(() => readStoredParts().parts)

  const [match, setMatch] = useState({ competition: '', round: '', venue: '', date: '', time: '', season: '' })
  const patchMatch = patch => setMatch(m => ({ ...m, ...patch }))
  // Headline shown on lineup templates (T1). Empty = template default ("SQUAD").
  // Auto-fills from the squad/team name when arriving from a saved XI.
  const [headline, setHeadline] = useState('')

  const [opponent, setOpponent] = useState({ name: '', short: '', monogram: '', logo: null })
  const patchOpp = patch => setOpponent(o => ({ ...o, ...patch }))
  const [oppSearch, setOppSearch] = useState('')
  const [oppResults, setOppResults] = useState([])
  const [oppSearching, setOppSearching] = useState(false)
  const oppSearchTimeout = useRef(null)
  const oppBoxRef = useRef(null)

  const [selectedPlayers, setSelectedPlayers] = useState([])
  const [playerSearch, setPlayerSearch] = useState('')
  const [swapNames, setSwapNames] = useState(false)

  const [customBg, setCustomBg] = useState('#243352')
  const [customAccent, setCustomAccent] = useState('#16c784')
  const [savedPalettes, setSavedPalettes] = useState(() => {
    try { return JSON.parse(localStorage.getItem('bs_social_palettes') || '[]') } catch { return [] }
  })
  const [savePaletteName, setSavePaletteName] = useState('')

  // Saved Designs — a full "look" (colour palette + background texture + font
  // + dark/light), not just colour. A design's colours piggyback on the same
  // savedPalettes list/lookup as a Custom palette (so paletteKey resolution
  // needs no changes); the extra fields (bgStyle/fontKey/dark) live here,
  // keyed by the same key.
  const [favLayouts, setFavLayouts] = useState(() => {
    try { return cleanFavourites(JSON.parse(localStorage.getItem('bs_social_fav_layouts') || '[]')) } catch { return [] }
  })
  useEffect(() => { try { localStorage.setItem('bs_social_fav_layouts', JSON.stringify(favLayouts)) } catch { /* private window */ } }, [favLayouts])
  const toggleFavourite = (id) => setFavLayouts((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]))
  const [savedDesigns, setSavedDesigns] = useState(() => {
    try { return JSON.parse(localStorage.getItem('bs_social_designs') || '[]') } catch { return [] }
  })
  const [saveDesignName, setSaveDesignName] = useState('')
  const [showSaveDesign, setShowSaveDesign] = useState(false)

  // Saved Templates — a reusable starting point saved from ANY tab: the base
  // template + the full Style (palette/bg/font/dark) and, for the Blank Canvas,
  // its whole block layout. One server row each (migration 313), so saving,
  // updating and deleting one never touches the others and two admins cannot
  // overwrite each other. This browser keeps a copy so the editor opens with
  // them at once and a save that could not be sent is not lost.
  const [savedTemplates, setSavedTemplates] = useState(readTemplateCache)
  const templatesRef = useRef(savedTemplates)
  const [saveTemplateName, setSaveTemplateName] = useState('')
  const [templatesOpen, setTemplatesOpen] = useState(true)
  // loading | ok | offline | partial — whether the list on screen is the club's
  // server copy or only this browser's.
  const [templateSync, setTemplateSync] = useState({ state: 'loading' })
  // The saved template the editor is working from, so saving can update it
  // rather than add another beside it. Only counts while its layout is open.
  const [activeTemplateKey, setActiveTemplateKey] = useState(() => {
    try { return localStorage.getItem(ACTIVE_TEMPLATE_KEY) || null } catch { return null }
  })
  const [saveDialogOpen, setSaveDialogOpen] = useState(false)
  const [savingTemplate, setSavingTemplate] = useState(false)
  const [templateError, setTemplateError] = useState(null)
  const templateUrlApplied = useRef(false)

  const [heroImage, setHeroImage] = useState({ blobUrl: null })
  // Where the hero photo sits inside the template's crop window, and how far
  // in. Reset whenever a different image lands in the slot — framing belongs
  // to the photo it was set on, not to the post.
  const [heroFocus, setHeroFocus] = useState(DEFAULT_HERO_FOCUS)
  const [heroMode, setHeroMode] = useState('player')
  // Which selected player's photo fills the hero slot on lineup templates
  // (T1 / T3 / T6). '' = auto (captain, else first in the order).
  const [heroPlayerId, setHeroPlayerId] = useState('')
  // Which photograph the post draws for a player, over their saved pick: '' = each layout's usual one,
  // else 'photo' | 'hero' | 'action'. Per post, never saved to the player.
  const [shotChoice, setShotChoice] = useState('')
  // Shade the row of the player who is in the photo, so the post says whose
  // picture it is. Off until asked for: a post made before this existed, or one
  // whose photo is not of anyone on the list, must not suddenly mark a row.
  // null = automatic: on when the Milestone watch picked the hero player, off otherwise.
  // true/false is the club's own choice and is never overridden.
  const [markHero, setMarkHero] = useState(null)
  // The split poster's pale panel. '' = derive it from the club accent.
  const [splitPanel, setSplitPanel] = useState('')
  // The Match Day Card's look: background photo, wash, corner and panel colours,
  // logo. A club sets these once, so they ride in the club's saved Style
  // (socials_style.lineup_card) and every new lineup opens with them. The browser
  // keeps a copy for a signed-in user who cannot save settings.
  const [lineupCard, setLineupCard] = useState(() => {
    try { return { ...LINEUP_CARD_DEFAULTS, ...JSON.parse(localStorage.getItem('bs_social_lineup_card') || '{}') } } catch { return { ...LINEUP_CARD_DEFAULTS } }
  })
  const patchLineupCard = (patch) => setLineupCard((c) => ({ ...c, ...patch }))
  useEffect(() => { try { localStorage.setItem('bs_social_lineup_card', JSON.stringify(lineupCard)) } catch { /* private window */ } }, [lineupCard])
  // Width over height of the logo the card shows, measured so a 6:1 wordmark and
  // a square crest each get the box that suits them.
  const [lineupLogoRatio, setLineupLogoRatio] = useState(1)
  const [cardUploadError, setCardUploadError] = useState('')
  // The Glass Card's own choices: where the scorecards sit on the photo, how dark
  // the tint behind them is and which performers each side shows. The photo is
  // the post's hero image (it changes every match); the rest is the club's habit,
  // so this browser keeps it.
  const [glassLook, setGlassLook] = useState(() => {
    try { return { ...GLASS_DEFAULTS, ...JSON.parse(localStorage.getItem('bs_social_result_glass') || '{}') } } catch { return { ...GLASS_DEFAULTS } }
  })
  const patchGlassLook = (patch) => setGlassLook((c) => ({ ...c, ...patch }))
  useEffect(() => { try { localStorage.setItem('bs_social_result_glass', JSON.stringify(glassLook)) } catch { /* private window */ } }, [glassLook])
  const [glassFocus, setGlassFocus] = useState(GLASS_FOCUS)
  // The Highlights Cover frames its photo the same way, with its own default (the player sits high).
  const [highlightsFocus, setHighlightsFocus] = useState(HIGHLIGHTS_FOCUS)

  // Tag the players who have nothing on record before the match date as
  // debutants. Runs on its own after a lineup lands (the lineup is already on
  // screen, the tags arrive a moment later) and on request from the Players
  // card. It only sets tags for players the club's records could answer for: a
  // fill-in with no record keeps whatever it had, and an admin's own switch
  // stays until the next time they ask for a check.
  const [debutCheck, setDebutCheck] = useState(null)
  const checkDebuts = useCallback(async (list, isoDate) => {
    if (IS_AFL) return
    const ids = (list || []).map((sp) => sp?.player?.id).filter(Boolean)
    if (!ids.length) { setDebutCheck({ status: 'none' }); return }
    setDebutCheck({ status: 'loading' })
    try {
      const d = await api.getSocialDebuts(ids, isoDate)
      const debuts = new Set((d.debuts || []).map(String))
      const known = new Set((d.known || []).map(String))
      setSelectedPlayers((prev) => prev.map((sp) => {
        const id = String(sp.player.id)
        return known.has(id) ? { ...sp, debut: debuts.has(id) } : sp
      }))
      setDebutCheck({ status: 'ok', debuts: debuts.size, unknown: ids.filter((id) => !known.has(String(id))).length })
    } catch (e) {
      setDebutCheck({ status: 'err', message: e?.message || 'Could not check debuts' })
    }
  }, [])

  // Milestone watch: which of the lineup's players are about to reach a club milestone,
  // read from the Milestones page's own figures. `watchOn` is the club's switch for this
  // post; the strip and the badges draw only on the layouts in WATCH_TEMPLATES. A stale
  // answer (the last round has not been pulled) stops the post being made until it is
  // re-checked or the strip is switched off.
  const [watchOn, setWatchOn] = useState(true)
  const [watchDate, setWatchDate] = useState(null)
  const [watchNonce, setWatchNonce] = useState(0)
  const [watchState, setWatchState] = useState(null)
  const watchIds = selectedPlayers.map((sp) => sp?.player?.id).filter(Boolean).map(String)
  const watchKey = watchIds.join(',')
  useEffect(() => {
    if (IS_AFL || !WATCH_TEMPLATES.includes(templateId) || !watchOn || !watchKey) { setWatchState(null); return undefined }
    let dead = false
    setWatchState({ status: 'loading' })
    api.getSocialMilestoneWatch(watchKey.split(','), watchDate)
      // Normalised once here: a reply short of a field (an older server, a proxy's
      // empty body) leaves the panel quiet instead of taking the whole editor down.
      .then((d) => { if (!dead) setWatchState({ status: 'ok', data: { ...(d || {}), known: Array.isArray(d?.known) ? d.known : [], badges: d?.badges || {} } }) })
      .catch((e) => { if (!dead) setWatchState({ status: 'err', message: e?.message || 'Could not read milestones' }) })
    return () => { dead = true }
  }, [watchKey, watchDate, watchOn, templateId, watchNonce])

  const [scorecardMatch, setScorecardMatch] = useState(DEFAULT_SCORECARD)
  const [scUrlInput, setScUrlInput] = useState('')
  const [scUrlStatus, setScUrlStatus] = useState(null)
  // Set when the pasted link can't name one match on its own (a playhq.com
  // link) — { message, matches: [...] } for the picker.
  const [scPicks, setScPicks] = useState(null)

  // Editor: { key: 'hero' | 'blankimg' | 'libraryimg', source: File|string }
  const [editor, setEditor] = useState(null)

  const [milestone, setMilestone] = useState({ value: '', unit: 'GAMES', reason: '', detail: '', playerIdx: 0 })
  const [announcement, setAnnouncement] = useState({ kind: 'APPOINTMENT', headline: 'NAMED CAPTAIN', subheadline: `FOR THE ${cricketSeasonOf()} SEASON`, playerIdx: 0 })
  const [toss, setToss] = useState({ winner: 'TEAM', decision: 'BAT' })
  const [motm, setMotm] = useState({ playerIdx: 0, stats: [{ label: 'Runs', value: '' }, { label: 'SR', value: '' }], summary: '' })
  const [result, setResult] = useState({
    winner: 'TEAM', noWinner: 'TIE', noWinnerText: '', margin: '', grade: '', teamScore: '', oppScore: '', teamOvers: '', oppOvers: '', motmLast: '',
    motmFirst: '', motmRole: '', motmBat: '', motmBowl: '', motmPlayerId: '',
    topBatters: { team: [{ last: '', line: '' }, { last: '', line: '' }, { last: '', line: '' }], opponent: [{ last: '', line: '' }, { last: '', line: '' }, { last: '', line: '' }] },
    topBowlers: { team: [{ last: '', line: '' }, { last: '', line: '' }, { last: '', line: '' }], opponent: [{ last: '', line: '' }, { last: '', line: '' }, { last: '', line: '' }] },
  })
  // Result-tab scorecard auto-fill (paste a play.cricket match link → top 3
  // batters/bowlers for both sides, scores, result, MOTM + matched photos).
  const [resUrlInput, setResUrlInput] = useState('')
  const [resUrlStatus, setResUrlStatus] = useState(null)
  const [resPicks, setResPicks] = useState(null)
  // Player-of-the-match import (paste a match link → the club's own side ranked
  // best-performance first, with per-block toggles feeding the C3 stats).
  const [potmUrlInput, setPotmUrlInput] = useState('')
  const [potmUrlStatus, setPotmUrlStatus] = useState(null)
  const [potmPicks, setPotmPicks] = useState(null)
  const [potmImport, setPotmImport] = useState({ status: null, data: null, playerIdx: 0, include: { bat: true, bowl: true, field: true } })
  // Team of the week: the round's ranked pool (data) behind the players on the
  // post. The team itself lives in selectedPlayers, so add/remove/reorder work
  // exactly as they do on a lineup.
  const [totwImport, setTotwImport] = useState({ status: null, data: null, notice: null })
  const [totwOpts, setTotwOpts] = useState({ showPoints: false })
  // How the pool is pulled and shaped: which teams (all, juniors, seniors), the
  // period for a round that is not a weekend, and best performers or a set make-up.
  const [totwPlan, setTotwPlan] = useState(() => ({ scope: 'all', basis: 'week', range: readTotwRange(), mode: 'best', makeup: { ...FANTASY_MAKEUP }, cap: 0 }))
  // Milestones: the club's recorded list, which are ticked (in post order), the
  // window and search that narrow the picker, and what the post says about them.
  const [msImport, setMsImport] = useState({ status: null, report: null })
  const [msPicks, setMsPicks] = useState([])
  const [msWindow, setMsWindow] = useState(DEFAULT_MILESTONE_WINDOW)
  const [msSearch, setMsSearch] = useState('')
  const [msOpts, setMsOpts] = useState({ title: '', showDates: true })
  const msRows = useMemo(() => achievedMilestones(msImport.report), [msImport.report])
  // How far down the ranking the team has reached (a pool index). Growing the
  // team continues from here, so a player taken off by hand is not fetched
  // straight back on by the next +.
  const totwCursor = useRef(-1)
  // Fixtures / results roundups — one post, all grades. Seeded with sample rows
  // so a fresh tab previews well; users edit/add/remove.
  const [fixtures, setFixtures] = useState(() => DEFAULT_FIXTURES.map((f) => ({ ...f })))
  const [results, setResults] = useState(() => DEFAULT_RESULTS.map((r) => ({ ...r })))
  // Play.cricket round import (the multi-match analogue of the scorecard import).
  const [fxImport, setFxImport] = useState({ status: null, dates: [], idx: 0, season: null, notice: null })
  const [rrImport, setRrImport] = useState({ status: null, dates: [], idx: 0, season: null, notice: null })
  // Whether a Results pull also takes games still in play. On unless the club turned it off.
  const [rrLive, setRrLive] = useState(readRrLive)
  const rrLastQ = useRef('')
  // Categories switched OFF on each import (empty = everything the pull found).
  const [fxOff, setFxOff] = useState([])
  const [rrOff, setRrOff] = useState([])
  // Whose top performers the Wrap + Leaders roundup lists: our club's ('us') or the
  // opposition's ('them'). One choice for the whole post.
  const [rrPerfSide, setRrPerfSide] = useState('us')
  // Fixtures / results roundups spread across a carousel: rows are split evenly
  // across `count` derived pages, `idx` is the page being previewed.
  const [roundPages, setRoundPages] = useState({ fixtures: { count: 1, idx: 0 }, results: { count: 1, idx: 0 } })
  const patchRoundPages = (tab, patch) => setRoundPages(rp => {
    const next = { ...rp[tab], ...patch }
    next.count = Math.max(1, Math.min(6, next.count))
    next.idx = Math.max(0, Math.min(next.count - 1, next.idx))
    return { ...rp, [tab]: next }
  })
  // Scorecard as two square (1080×1080) Instagram posts instead of one wide
  // 1920×1080 canvas — always exactly 2 pages (batted-first team, then the
  // chasing team), no page-count picker needed.
  const [scSplit, setScSplit] = useState(false)
  // Scorecard squares: the opposition's page in THEIR colours (crest or hand-picked), so
  // our page and theirs read as two different tiles.
  const [scOppColours, setScOppColours] = useState(() => {
    try { return localStorage.getItem('bs_social_sc_opp_colours') === '1' } catch { return false }
  })
  useEffect(() => { try { localStorage.setItem('bs_social_sc_opp_colours', scOppColours ? '1' : '0') } catch { /* private window */ } }, [scOppColours])
  const [scCrestStatus, setScCrestStatus] = useState(null)
  const [scSplitIdx, setScSplitIdx] = useState(0)
  // Player of the match on the scorecard: our side ranked by the same points the
  // Player of Match tab uses, so the import picks the top one and the select
  // below lets somebody choose another. `idx` -1 means it was typed by hand.
  const [scPotm, setScPotm] = useState({ players: [], idx: -1, note: null })

  // Club-event / announcement posters (Events tab). One editable facts object +
  // a chosen layout, motif glyph and optional background photo.
  const eventDraft0 = useRef(undefined)
  if (eventDraft0.current === undefined) eventDraft0.current = readEventDraft()
  const [event, setEvent] = useState(() => (eventDraft0.current ? { ...DEFAULT_EVENT, ...eventDraft0.current.facts } : DEFAULT_EVENT))
  const [eventPreset, setEventPreset] = useState(() => (eventDraft0.current ? (eventDraft0.current.preset ?? '') : 'curry'))
  const [eventMotifKey, setEventMotifKey] = useState(() => eventDraft0.current?.motif || 'star')
  const [eventBg, setEventBg] = useState(() => eventDraft0.current?.bg || null)        // object URL, library URL or null
  const [eventBgOpacity, setEventBgOpacity] = useState(() => (typeof eventDraft0.current?.bgOpacity === 'number' ? eventDraft0.current.bgOpacity : 0.85))
  // An icon the club searched for, kept as a data URI, used when the motif is 'custom'.
  const [eventMotifIcon, setEventMotifIcon] = useState(() => eventDraft0.current?.motifIcon || '')
  // The run of events the list layouts (Agenda, Calendar, Icon Cards) draw.
  const [eventList, setEventList] = useState(() => (Array.isArray(eventDraft0.current?.list?.items) ? eventDraft0.current.list : defaultEventList()))

  // Two freeform layers of blocks: `canvas` is the standalone Blank Canvas
  // template; `overlay` is the "Custom Edit" layer that sits on top of any real
  // template. Both share the same block model + editor (via useBlankLayer).
  // The Blank canvas resumes from the last session so freeform work isn't lost
  // on a reload (blob-URL images don't survive, same as saved templates).
  const canvas = useBlankLayer(() => {
    try {
      const s = JSON.parse(localStorage.getItem('bs_social_canvas') || 'null')
      if (Array.isArray(s) && s.length) return s
    } catch { /* fall back to the default starter */ }
    return defaultBlankItems()
  })
  const overlay = useBlankLayer(EMPTY_LAYER)
  // The built-in layout's OWN elements as layers, so an added block can sit
  // between two of them rather than only wholly behind or wholly in front.
  const tlayers = useTemplateLayers(templateId)
  // Which layer the pointer is over in the Layers panel, so the canvas can
  // light it up. Editor-only — never passed to the export node.
  const [hoverLayer, setHoverLayer] = useState(null)
  // Undo/redo + action log, one per layer (history is per page/layer).
  const canvasHistory = useEditHistory(canvas)
  const overlayHistory = useEditHistory(overlay)
  // Carousel pages ride the freeform canvas layer (Blank tab). Switching a page
  // starts a fresh undo history — snapshots belong to a single page.
  const pages = usePages(canvas, { onPageChange: () => canvasHistory.clear() })
  const pageRefs = useRef([])
  // Separate ref array for the derived fixtures/results carousel pages, so the
  // blank-tab carousel's own refs are never clashed with.
  const roundPageRefs = useRef([])
  const scSplitPageRefs = useRef([])
  const seasonPageRefs = useRef([])
  // Coalesces a burst of same-label edits (e.g. slider ticks) into one snapshot.
  const lastRec = useRef({ label: '', t: 0 })
  // Custom Edit mode: overlay freeform blocks on top of the current (non-blank)
  // template so it can be tweaked and saved as a custom template.
  const [customEdit, setCustomEdit] = useState(false)
  // The imported-template layout is its blocks, so the freeform layer is always on for it.
  const customOn = customEdit || isCustomLayout(templateId)
  // Career stats for players referenced by "player" data blocks, fetched on
  // demand and cached by id (keeps saved templates live — config only).
  const [playerStatsCache, setPlayerStatsCache] = useState({})

  // ── Saved templates ───────────────────────────────────────────────────────
  // Every change to the list goes through here, so the ref every async step
  // reads, the React state and this browser's copy cannot drift apart.
  const setTemplatesList = (fn) => {
    const next = fn(templatesRef.current)
    templatesRef.current = next
    setSavedTemplates(next)
    writeTemplateCache(next)
  }
  const rememberActiveTemplate = (key) => {
    setActiveTemplateKey(key)
    try { if (key) localStorage.setItem(ACTIVE_TEMPLATE_KEY, key); else localStorage.removeItem(ACTIVE_TEMPLATE_KEY) } catch { /* fine */ }
  }
  const flashNote = (note, ms = 8000) => {
    setSavedNote(note)
    setTimeout(() => setSavedNote((cur) => (cur === note ? null : cur)), ms)
  }
  const layoutLabel = (t) => {
    const base = TEMPLATES.find((x) => x.id === t.templateId)
    return `${t.custom ? 'Edited ' : ''}${base?.name || t.templateId}`
  }

  // A picture added from disk is a blob: URL, which dies with the tab. Saving a
  // template used to drop every one of them, so a template came back with empty
  // picture frames. They go into the club's media library instead and the
  // template keeps the library address. Reused per session, so saving the same
  // post twice does not upload the same picture twice.
  const blobUploads = useRef(new Map())
  const persistBlobUrl = async (src, name) => {
    if (!src || typeof src !== 'string' || !src.startsWith('blob:')) return src || null
    if (!blobUploads.current.has(src)) {
      try {
        const blob = await (await fetch(src)).blob()
        const ext = (blob.type.split('/')[1] || 'png').replace('jpeg', 'jpg')
        const file = new File([blob], name || `template-picture.${ext}`, { type: blob.type || 'image/png' })
        const asset = await api.uploadSocialMedia(file)
        blobUploads.current.set(src, asset?.url || null)
      } catch { blobUploads.current.set(src, null) }
    }
    return blobUploads.current.get(src)
  }
  const persistBlobImages = async (list) => {
    let lost = 0
    const out = []
    for (const it of list || []) {
      if (!(it.type === 'image' && typeof it.src === 'string' && it.src.startsWith('blob:'))) { out.push(it); continue }
      const url = await persistBlobUrl(it.src, it.srcName)
      if (!url) lost += 1
      out.push({ ...it, src: url })
    }
    return { items: out, lost }
  }

  // Keep the event draft as it is typed. A photo added from disk is a blob: URL
  // that dies with the tab, so it goes into the club's media library once (the
  // same cache a saved template uses) and the draft holds the library address.
  useEffect(() => {
    const id = setTimeout(async () => {
      try {
        let bg = eventBg
        if (typeof bg === 'string' && bg.startsWith('blob:')) bg = await persistBlobUrl(bg)
        localStorage.setItem(EVENT_DRAFT_KEY, JSON.stringify({ facts: event, preset: eventPreset, motif: eventMotifKey, motifIcon: eventMotifIcon, list: eventList, bg: bg || null, bgOpacity: eventBgOpacity }))
      } catch { /* quota, private window or a failed upload: the draft is a convenience */ }
    }, 500)
    return () => clearTimeout(id)
  // persistBlobUrl is stable in effect (it only reads a ref and the API).
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [event, eventPreset, eventMotifKey, eventMotifIcon, eventList, eventBg, eventBgOpacity])

  // Save the current post as a reusable Template (works on every tab). Captures
  // the base template + Style; on the Blank Canvas / Custom Edit it also
  // captures the block layout. `updateKey` overwrites that template in place.
  const saveCurrentTemplate = async ({ name, updateKey } = {}) => {
    if (savingTemplate) return
    setSavingTemplate(true)
    setTemplateError(null)
    try {
      const existing = updateKey ? templatesRef.current.find((t) => t.key === updateKey) : null
      const key = existing ? existing.key : `tpl_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
      const finalName = (name || '').trim() || existing?.name || `Template ${templatesRef.current.length + 1}`
      const blankTab = templateId === 'BL1'
      const usingOverlay = customOn && !blankTab
      const srcItems = blankTab ? canvas.items : usingOverlay ? overlay.items : null
      const { items, lost: blocksLost } = srcItems ? await persistBlobImages(srcItems) : { items: null, lost: 0 }
      // An event poster IS its content: the title, date, details, motif and
      // photo. A template that kept only the layout came back empty, so the
      // season launch poster was gone the moment somebody started another
      // event on the same layout.
      let eventContent = null
      let lost = blocksLost
      if (activeTab === 'events') {
        const bg = await persistBlobUrl(eventBg)
        if (eventBg && !bg) lost += 1
        eventContent = { facts: event, preset: eventPreset, motif: eventMotifKey, motifIcon: eventMotifIcon, list: eventList, bg, bgOpacity: eventBgOpacity }
      }
      const tpl = {
        key, name: finalName, templateId, custom: usingOverlay,
        style: { palette: paletteKey, dark: darkMode, font: fontKey, bg: bgStyle, bgColors, customBg, customAccent, bgTint, bgTexture, bgFinish, roles: roleTweaks, parts: layoutParts[partsKey(templateId)] || null, bgUrl: bgStyle === 'custom-image' ? bgCustomUrl : null, ...(photoFx ? { photoFx } : null) },
        blank: items,
        event: eventContent,
        // The stacking order goes with the design. Without it a template saved
        // with a photo tucked behind the headline comes back with the photo on
        // top, which is the whole thing somebody was saving.
        layers: blankTab ? null : tlayers.serialise(),
      }
      // Local first, marked unsynced: nothing is lost if the network is.
      setTemplatesList((l) => [{ ...tpl, updated_at: new Date().toISOString(), unsynced: true }, ...l.filter((t) => t.key !== key)])
      rememberActiveTemplate(key)
      const pictureNote = lost ? ` ${lost} picture${lost === 1 ? '' : 's'} could not be kept, so ${lost === 1 ? 'that frame' : 'those frames'} will be empty.` : ''
      try {
        const saved = await api.saveSocialTemplate(key, tpl)
        const keep = saved && typeof saved === 'object' && saved.key === key ? saved : { ...tpl, updated_at: new Date().toISOString() }
        setTemplatesList((l) => l.map((t) => (t.key === key ? { ...keep, unsynced: undefined } : t)))
        setTemplateSync((cur) => (cur.state === 'offline' ? { state: 'partial' } : cur.state === 'loading' ? { state: 'ok' } : cur))
        setSaveTemplateName('')
        setSaveDialogOpen(false)
        flashNote({
          text: `${existing ? 'Updated' : 'Saved as'} “${finalName}”. Find it under My templates, in Design, and on the start screen. Your whole club can use it.${pictureNote}`,
          tool: 'design',
        })
      } catch (e) {
        // Stay open with the reason, and keep the local copy to retry.
        setTemplateError(`Kept on this browser, but couldn't save it to your club: ${e?.message || 'no answer from the server'}. It will retry next time you open BetterPosts.`)
        setTemplateSync({ state: 'partial', message: e?.message })
        flashNote({ warn: true, text: `“${finalName}” is only saved on this browser so far (${e?.message || 'no answer from the server'}). It will retry next time.${pictureNote}`, tool: 'design' }, 15000)
      }
    } finally {
      setSavingTemplate(false)
    }
  }

  // Opening a template swaps the blocks on the canvas for its own, and layout
  // changes clear undo, so work that is not saved anywhere would be gone for
  // good. Ask first, but only when something would genuinely be lost.
  const wouldLoseWork = (tpl) => {
    const saved = templatesRef.current
    // Blocks on the canvas (or the Custom Edit layer) that no template holds.
    const cur = tpl.custom ? overlay.items : tpl.blank ? canvas.items : null
    if (cur && cur.length) {
      const sig = blocksSig(cur)
      const known = saved.some((t) => t.blank && blocksSig(t.blank) === sig)
        || sig === blocksSig(tpl.blank)
        || (!tpl.custom && sig === blocksSig(defaultBlankItems()))
      if (!known) return true
    }
    // Event wording that no template or preset holds: the title, date and
    // details somebody typed for the poster they are on.
    if (tpl.event?.facts) {
      const sig = stable(event)
      const known = [DEFAULT_EVENT, ...EVENT_PRESETS.map((p) => p.event), ...saved.map((t) => t.event?.facts)]
        .some((k) => k && stable(k) === sig)
      if (!known) return true
    }
    return false
  }
  const applyTemplate = (tpl, { confirm = true } = {}) => {
    if (!tpl) return
    if (confirm && wouldLoseWork(tpl)
      && !window.confirm(`Open “${tpl.name}”? It replaces what you are working on now, and that is not saved as a template. Press Cancel, then Save as template, to keep it first.`)) return
    setTemplateId(tpl.templateId)
    rememberActiveTemplate(tpl.key)
    const st = tpl.style || {}
    if (st.palette) setPaletteKey(st.palette)
    if (typeof st.dark === 'boolean') setDarkMode(st.dark)
    if (st.font) setFontKey(st.font)
    if (st.bg) setBgStyle(st.bg)
    if (st.bgColors) setBgColors(st.bgColors)
    if (st.customBg) setCustomBg(st.customBg)
    if (st.customAccent) setCustomAccent(st.customAccent)
    // Absent means a template saved before these existed: leave the editor's own
    // choice alone for the veil and texture, and start the colours untouched.
    setBgTint(typeof st.bgTint === 'number' ? st.bgTint : null)
    setBgTexture(typeof st.bgTexture === 'boolean' ? st.bgTexture : null)
    setBgFinish(cleanFinish(st.bgFinish))
    setRoleTweaks(st.roles && typeof st.roles === 'object' ? st.roles : {})
    // Absent on a template saved before photo looks: its photos stay untouched.
    setPhotoFx(st.photoFx && typeof st.photoFx === 'object' ? st.photoFx : null)
    setLayoutParts((all) => ({ ...all, [partsKey(tpl.templateId)]: cleanParts(tpl.templateId, st.parts) }))
    if (st.bg === 'custom-image' && typeof st.bgUrl === 'string' && st.bgUrl) setBgCustomUrl(st.bgUrl)
    if (tpl.event && typeof tpl.event === 'object') {
      if (tpl.event.facts && typeof tpl.event.facts === 'object') setEvent({ ...DEFAULT_EVENT, ...tpl.event.facts })
      if (tpl.event.preset) setEventPreset(tpl.event.preset)
      if (tpl.event.motif) setEventMotifKey(tpl.event.motif)
      setEventMotifIcon(tpl.event.motifIcon || '')
      // A template saved before event lists existed has no list: keep the one
      // the editor holds rather than blanking it.
      if (tpl.event.list && Array.isArray(tpl.event.list.items)) setEventList(tpl.event.list)
      setEventBg(tpl.event.bg || null)
      if (typeof tpl.event.bgOpacity === 'number') setEventBgOpacity(tpl.event.bgOpacity)
    } else {
      // An event poster saved before templates kept their wording holds only the
      // layout. The editor's own wording starts as Curry Night and is not stored,
      // so without this a saved Season Launch opened as a Curry Night poster
      // (with its motif and photo). Start it from the preset that owns the layout.
      const base = EVENT_PRESETS.find((p) => p.template === tpl.templateId)
      if (base) {
        setEvent({ ...DEFAULT_EVENT, ...base.event })
        setEventPreset(base.key)
        setEventMotifKey(base.motif)
        setEventBg(null)
        setEventBgOpacity(0.85)
      }
    }
    const clone = (list) => (list || []).map((it) => ({ ...it }))
    if (tpl.custom) {
      setCustomEdit(true)
      overlay.reset(clone(tpl.blank))
    } else {
      setCustomEdit(false)
      if (tpl.blank) canvas.reset(clone(tpl.blank))
    }
    // Named with the template it belongs to: `setTemplateId` above has not
    // taken effect yet, so the hook cannot work out which stack this is for.
    tlayers.restore(tpl.templateId, tpl.layers)
  }
  // Enter/leave Custom Edit for the current real template.
  const startCustomEdit = () => {
    if (!overlay.items.length) overlay.reset([{ ...newBlankItem('brand'), x: 60, y: 60, size: 150 }])
    setCustomEdit(true)
  }
  const stopCustomEdit = () => setCustomEdit(false)
  const deleteTemplate = async (key) => {
    const t = templatesRef.current.find((x) => x.key === key)
    if (!t) return
    if (!window.confirm(`Delete the template “${t.name}”? It is removed for everyone at your club.`)) return
    setTemplatesList((l) => l.filter((x) => x.key !== key))
    if (activeTemplateKey === key) rememberActiveTemplate(null)
    try {
      await api.deleteSocialTemplate(key)
    } catch (e) {
      setTemplatesList((l) => [t, ...l])
      flashNote({ warn: true, text: `Couldn't delete “${t.name}” (${e?.message || 'no answer from the server'}). It is still saved.`, tool: 'design' }, 12000)
    }
  }

  // Bring this browser and the club's server copy together. Runs once, when the
  // settings arrive. The server's list is the truth; anything that only this
  // browser holds goes up first, so nothing a person saved is ever replaced by
  // a shorter list.
  const syncTemplates = async (club) => {
    let remote
    try {
      remote = await api.listSocialTemplates()
    } catch (e) {
      setTemplateSync({ state: 'offline', message: e?.message })
      return
    }
    remote = Array.isArray(remote) ? remote : []
    const local = readTemplateCache()
    const legacy = Array.isArray(club?.socials_style?.templates) ? club.socials_style.templates : []
    const flag = `bs_social_tpl_migrated_${club?.id || 'club'}`
    let migrated = false
    try { migrated = localStorage.getItem(flag) === '1' } catch { /* treat as not yet */ }
    const stillPending = new Map()
    let failed = 0

    // 1. Saves and edits that never reached the server.
    for (const t of local.filter((x) => x.unsynced)) {
      const { unsynced, ...clean } = t
      try { await api.saveSocialTemplate(t.key, clean) } catch { failed += 1; stillPending.set(t.key, t) }
    }
    // 2. Once per browser: templates saved before they had a table of their
    //    own, from this browser's copy and from the Style blob.
    let importedLegacy = false
    if (!migrated) {
      const known = new Set(remote.map((t) => t.key))
      const seen = new Set()
      const older = []
      for (const t of [...local.filter((x) => !x.unsynced), ...legacy]) {
        if (!t || typeof t.key !== 'string' || seen.has(t.key)) continue
        seen.add(t.key)
        if (!known.has(t.key)) { const { unsynced, ...clean } = t; older.push(clean) }
      }
      if (older.length) {
        try { await api.importSocialTemplates(older); importedLegacy = true } catch { failed += 1 }
      }
      if (!failed) { try { localStorage.setItem(flag, '1') } catch { /* fine */ } }
    }
    let list = remote
    try { const again = await api.listSocialTemplates(); if (Array.isArray(again)) list = again } catch { /* keep the first read */ }
    // A local edit that could not be sent still shows, newest wins.
    list = [...stillPending.values(), ...list.filter((t) => !stillPending.has(t.key))]
    setTemplatesList(() => list)
    setTemplateSync(failed ? { state: 'partial' } : { state: 'ok' })

    // The Style blob stops being a second home for templates once they are safely across.
    if (legacy.length && !failed && (importedLegacy || migrated)) {
      const { templates: _drop, ...rest } = club.socials_style
      api.adminPatchSettings({ socials_style: rest }).catch(() => { /* needs the Settings permission; harmless if not */ })
    }

    // A link to one saved template opens it, unless it is the one already open
    // here (a refresh), whose blocks resume from their own autosave.
    const urlKey = new URLSearchParams(window.location.search).get('template')
    if (urlKey && !templateUrlApplied.current) {
      templateUrlApplied.current = true
      const t = list.find((x) => x.key === urlKey)
      let openHere = null
      try { openHere = localStorage.getItem(ACTIVE_TEMPLATE_KEY) } catch { /* fine */ }
      if (t && openHere !== t.key) applyTemplate(t, { confirm: false })
    }
  }

  const onPickPreset = (key) => {
    const p = EVENT_PRESETS.find((x) => x.key === key)
    if (!p) return
    setEventPreset(key)
    setEvent({ ...p.event })
    setTemplateId(p.template)
    setEventMotifKey(p.motif)
  }

  const renderRef = useRef(null)

  // localStorage persistence
  useEffect(() => { localStorage.setItem('bs_social_template', templateId) }, [templateId])
  useEffect(() => { localStorage.setItem('bs_social_palette', paletteKey) }, [paletteKey])
  useEffect(() => { localStorage.setItem('bs_social_dark', JSON.stringify(darkMode)) }, [darkMode])
  useEffect(() => { localStorage.setItem('bs_social_font', fontKey) }, [fontKey])
  useEffect(() => { localStorage.setItem('bs_social_bg', bgStyle) }, [bgStyle])
  // A blob: URL dies with the page, so only a stored one is kept across a reload.
  useEffect(() => {
    try {
      if (bgCustomUrl && !String(bgCustomUrl).startsWith('blob:')) localStorage.setItem('bs_social_bg_url', bgCustomUrl)
      else if (!bgCustomUrl) localStorage.removeItem('bs_social_bg_url')
    } catch { /* private mode: the choice just does not survive a reload */ }
  }, [bgCustomUrl])
  useEffect(() => { localStorage.setItem('bs_social_bg_tint', bgTint == null ? '' : String(bgTint)) }, [bgTint])
  useEffect(() => { localStorage.setItem('bs_social_bg_texture', bgTexture == null ? '' : bgTexture ? '1' : '0') }, [bgTexture])
  useEffect(() => { try { localStorage.setItem('bs_social_bg_finish', JSON.stringify(bgFinish)) } catch { /* private window */ } }, [bgFinish])
  useEffect(() => {
    // Not before the club is known: the load below reads this club's tagged copy,
    // and writing first would overwrite it with an untagged one.
    if (!settings?.id) return
    localStorage.setItem('bs_social_roles', JSON.stringify({ org: settings.id, roles: roleTweaks }))
  }, [roleTweaks, settings?.id])
  useEffect(() => {
    // Not before the club is known, for the same reason as the roles copy above.
    if (!settings?.id) return
    try { localStorage.setItem('bs_social_parts', JSON.stringify({ org: settings.id, parts: layoutParts })) } catch { /* private window */ }
  }, [layoutParts, settings?.id])
  useEffect(() => {
    if (!settings?.id) return
    try { localStorage.setItem('bs_social_photo_fx', JSON.stringify({ org: settings.id, fx: photoFx })) } catch { /* private window */ }
  }, [photoFx, settings?.id])
  useEffect(() => { localStorage.setItem('bs_social_bg_colors', JSON.stringify(bgColors)) }, [bgColors])
  useEffect(() => { localStorage.setItem('bs_social_bg_text', bgBigText) }, [bgBigText])
  useEffect(() => { localStorage.setItem('bs_social_bg_text_op', String(bgBigTextOpacity)) }, [bgBigTextOpacity])
  useEffect(() => { localStorage.setItem('bs_social_bg_logo', bgLogoOn ? '1' : '0') }, [bgLogoOn])
  useEffect(() => { localStorage.setItem('bs_social_bg_logo_op', String(bgLogoOpacity)) }, [bgLogoOpacity])
  // Debounced persistence of the Blank canvas so it resumes after a reload.
  useEffect(() => {
    const id = setTimeout(() => {
      try {
        const clean = canvas.items.map((it) => (it.type === 'image' && typeof it.src === 'string' && it.src.startsWith('blob:') ? { ...it, src: null } : it))
        localStorage.setItem('bs_social_canvas', JSON.stringify(clean))
      } catch { /* quota or serialisation issue — skip */ }
    }, 500)
    return () => clearTimeout(id)
  }, [canvas.items])

  // Server persistence of the Style choices (organisations.socials_style,
  // migration 162) — the club's look survives browser changes and second
  // admins, and the Setup Wizard's socials_palette step auto-detects off it.
  // The server copy wins over localStorage on load; saves are debounced and
  // only fire once something differs from the last-synced (or default)
  // style, so merely visiting the page never claims a saved style.
  const styleServerRef = useRef(null) // JSON of the last server-synced style; null = nothing stored yet
  const styleSaveTimer = useRef(null)
  const styleSnapshot = JSON.stringify({
    palette: paletteKey, dark: darkMode, font: fontKey, bg: bgStyle,
    bg_colors: bgColors, palettes: savedPalettes, designs: savedDesigns, lineup_card: lineupCard,
    bg_url: bgCustomUrl && !String(bgCustomUrl).startsWith('blob:') ? bgCustomUrl : null, bg_tint: bgTint, bg_texture: bgTexture, bg_logo: bgLogoOn, bg_logo_op: bgLogoOpacity,
    bg_text: bgBigText, bg_text_op: bgBigTextOpacity,
    bg_finish: bgFinish,
    favourite_layouts: favLayouts,
    round_chips: roundChips,
    roles: roleTweaks,
    parts: layoutParts,
    photo_fx: photoFx,
  })
  useEffect(() => {
    if (!settings) return undefined
    if (styleSnapshot === styleServerRef.current) return undefined
    if (styleServerRef.current === null && styleSnapshot === DEFAULT_STYLE_JSON) return undefined
    clearTimeout(styleSaveTimer.current)
    styleSaveTimer.current = setTimeout(() => {
      api.adminPatchSettings({ socials_style: JSON.parse(styleSnapshot) })
        .then(() => { styleServerRef.current = styleSnapshot })
        .catch(() => { /* best-effort — localStorage still has it */ })
    }, 1200)
    return () => clearTimeout(styleSaveTimer.current)
  }, [styleSnapshot, settings])

  useEffect(() => {
    Promise.all([api.adminGetSettings(), api.adminListPlayers(), api.adminListSponsors()])
      .then(([s, p, sp]) => {
        setSettings(s)
        // Saved templates come from their own table, not from the settings.
        syncTemplates(s)
        // Apply the club's stored style (server wins over this browser's
        // localStorage). Normalised into the same snapshot shape the save
        // effect builds, so the ref comparison suppresses a save-back.
        const st = s?.socials_style
        // The Colours overrides: the club's stored copy, else this browser's
        // only if it was set for this club. Anything else is another club's
        // (or nobody's) and must not recolour this club's posts.
        const storedRoles = readStoredRoles()
        const clubRoles = st && typeof st === 'object' && 'roles' in st
          ? cleanRoles(st.roles)
          : (storedRoles.org && storedRoles.org === s?.id ? storedRoles.roles : {})
        setRoleTweaks(clubRoles)
        // The layout parts the same way: the club's copy, else this browser's if it
        // was set for this club, or the untagged copy from before parts were saved.
        const storedParts = readStoredParts()
        const clubParts = st && typeof st === 'object' && 'parts' in st
          ? cleanPartsMap(st.parts)
          : ((storedParts.tagged ? storedParts.org === s?.id : true) ? storedParts.parts : {})
        setLayoutParts(clubParts)
        // The photo look the same way.
        const storedFx = readStoredPhotoFx()
        const clubFx = st && typeof st === 'object' && 'photo_fx' in st
          ? cleanPhotoFx(st.photo_fx)
          : ((storedFx.tagged ? storedFx.org === s?.id : true) ? storedFx.fx : null)
        setPhotoFx(clubFx)
        if (st && typeof st === 'object') {
          const applied = {
            palette: typeof st.palette === 'string' ? st.palette : 'club',
            dark: typeof st.dark === 'boolean' ? st.dark : true,
            font: typeof st.font === 'string' ? st.font : 'barlow',
            bg: typeof st.bg === 'string' ? st.bg : 'none',
            bg_colors: st.bg_colors && typeof st.bg_colors === 'object' ? st.bg_colors : {},
            palettes: Array.isArray(st.palettes) ? st.palettes : [],
            designs: Array.isArray(st.designs) ? st.designs : [],
            lineup_card: { ...LINEUP_CARD_DEFAULTS, ...(st.lineup_card && typeof st.lineup_card === 'object' ? st.lineup_card : {}) },
            // Absent means a style stored before the background travelled with
            // it: keep what this browser had rather than clearing it.
            bg_url: 'bg_url' in st ? (typeof st.bg_url === 'string' && st.bg_url ? st.bg_url : null) : (bgCustomUrl || null),
            bg_tint: 'bg_tint' in st ? (typeof st.bg_tint === 'number' ? Math.max(0, Math.min(1, st.bg_tint)) : null) : bgTint,
            bg_texture: 'bg_texture' in st ? (typeof st.bg_texture === 'boolean' ? st.bg_texture : null) : bgTexture,
            bg_logo: 'bg_logo' in st ? st.bg_logo === true : bgLogoOn,
            bg_logo_op: typeof st.bg_logo_op === 'number' ? st.bg_logo_op : bgLogoOpacity,
            bg_text: 'bg_text' in st ? (typeof st.bg_text === 'string' ? st.bg_text : '') : bgBigText,
            bg_text_op: typeof st.bg_text_op === 'number' ? st.bg_text_op : bgBigTextOpacity,
            bg_finish: 'bg_finish' in st ? cleanFinish(st.bg_finish) : bgFinish,
            // Absent on a style stored before favourites: keep this browser's.
            favourite_layouts: 'favourite_layouts' in st ? cleanFavourites(st.favourite_layouts) : favLayouts,
            // Absent on a style stored before the chips choice: keep this browser's.
            round_chips: 'round_chips' in st ? cleanRoundChips(st.round_chips) : roundChips,
            roles: clubRoles,
            // What the server holds. A style saved before parts were has none, so
            // picks adopted from this browser differ from it and are saved, which
            // is how they reach the club's other admins.
            parts: 'parts' in st ? clubParts : {},
            // As parts: a look adopted from this browser differs from the server's none and is saved.
            photo_fx: 'photo_fx' in st ? clubFx : null,
          }
          setPaletteKey(applied.palette)
          setDarkMode(applied.dark)
          setFontKey(applied.font)
          setBgStyle(applied.bg)
          setBgColors(applied.bg_colors)
          setSavedPalettes(applied.palettes)
          setSavedDesigns(applied.designs)
          if (st.lineup_card && typeof st.lineup_card === 'object') setLineupCard(applied.lineup_card)
          setBgCustomUrl(applied.bg_url)
          setBgTint(applied.bg_tint)
          setBgTexture(applied.bg_texture)
          setBgLogoOn(applied.bg_logo)
          setBgLogoOpacity(applied.bg_logo_op)
          setBgBigText(applied.bg_text)
          setBgBigTextOpacity(applied.bg_text_op)
          setBgFinish(applied.bg_finish)
          setFavLayouts(applied.favourite_layouts)
          setRoundChips(applied.round_chips)
          styleServerRef.current = JSON.stringify(applied)
        }
        setAllPlayers(p)
        const sponsors = sp || []
        setAdminSponsors(sponsors)
      })
      .catch(() => { setTemplateSync((cur) => (cur.state === 'loading' ? { state: 'offline' } : cur)) })
      .finally(() => setLoading(false))
  }, [])

  // Club media library — reusable uploads shared across posts and admins.
  useEffect(() => { api.listSocialMedia().then((a) => setMediaAssets(a || [])).catch(() => {}) }, [])
  useEffect(() => { api.listSocialMedia('background').then((a) => setBgAssets(a || [])).catch(() => {}) }, [])

  // Team-sheet handoff from BetterSelect selection. Pre-populates the lineup
  // post from a saved XI once the player list has loaded. Runs once.
  const sheetApplied = useRef(false)
  useEffect(() => {
    const sheet = location.state?.teamSheet
    if (!sheet || sheetApplied.current || allPlayers.length === 0) return
    sheetApplied.current = true

    const byId = {}
    allPlayers.forEach(p => { byId[p.id] = p })
    const picked = (sheet.players || [])
      .map(s => {
        const player = byId[s.player_id]
        if (!player) return null
        return {
          player,
          role: s.role || 'BAT',
          captain: !!s.is_captain,
          viceCaptain: false,
          keeper: !!s.is_wicket_keeper,
        }
      })
      .filter(Boolean)
    if (picked.length) setSelectedPlayers(picked)

    if (sheet.match) {
      setMatch(m => ({
        ...m,
        round: sheet.match.round || m.round,
        venue: sheet.match.venue || m.venue,
        date: sheet.match.date || m.date,
        time: sheet.match.time || m.time,
      }))
    }
    if (sheet.opponent?.name) setOpponent(o => ({ ...o, name: sheet.opponent.name }))
    if (sheet.teamName) setHeadline(sheet.teamName)
    setTemplateId(LINEUP_DEFAULT) // a lineup template
    // Clear router state so a refresh doesn't re-apply.
    window.history.replaceState({}, document.title)
  }, [location.state, allPlayers])

  // Scorecard URL import.
  //
  // The box takes a play.cricket.com.au link (or a bare match ID), which
  // carries the Grassroots GUID the scorecard endpoint needs, AND a playhq.com
  // game-centre link, which carries PlayHQ's own short code instead — a
  // separate id namespace with no translation back to Grassroots. The lookup
  // endpoint sorts out which is which and hands back either a match to load or
  // a short list of the club's own recent matches to pick from.
  const loadScorecardMatch = async (matchId) => {
    setScPicks(null)
    setScUrlStatus('loading')
    try {
      const data = await api.getSocialScorecard(matchId)
      setScorecardMatch(prev => ({
        ...data,
        meta: { ...data.meta, date: fmtIsoDate(data.meta?.date) || data.meta?.date || '' },
        home: { ...data.home, headerInk: prev.home?.headerInk || '#0a0a0a' },
        away: { ...data.away, headerInk: prev.away?.headerInk || '#0a0a0a' },
      }))
      setScUrlStatus('ok')
    } catch (e) {
      setScUrlStatus(e?.message || 'Failed to load scorecard')
      return
    }
    // Player of the match, the same way the Player of Match tab works it out.
    // Best effort: the scorecard is already on screen and the fields stay typeable.
    if (IS_AFL) return
    try {
      const ranked = await api.getSocialPotm(matchId)
      const players = ranked?.players || []
      setScPotm({ players, idx: players.length ? 0 : -1, note: players.length ? null : 'No player of the match could be worked out. Type one below.' })
      if (players.length) setScorecardMatch(prev => ({ ...prev, meta: { ...prev.meta, motm: scMotmOf(players[0], prev.meta.motm) } }))
    } catch {
      setScPotm({ players: [], idx: -1, note: 'No player of the match could be worked out. Type one below.' })
    }
  }

  const patchScMotm = (motm) => { setScPotm(s => ({ ...s, idx: -1 })); patchScMeta({ motm }) }

  const pickScPotm = (idx) => {
    const pl = scPotm.players[idx]
    if (!pl) return
    setScPotm(s => ({ ...s, idx }))
    setScorecardMatch(prev => ({ ...prev, meta: { ...prev.meta, motm: scMotmOf(pl, prev.meta.motm) } }))
  }

  const handleScUrlImport = async () => {
    setScPicks(null)
    setScUrlStatus('loading')
    let res
    try {
      res = await api.socialMatchLookup(scUrlInput.trim())
    } catch (e) {
      setScUrlStatus(e?.message || 'Could not look that match up')
      return
    }
    if (res.kind === 'match') { await loadScorecardMatch(res.match_id); return }
    if (res.kind === 'choose' && res.matches?.length) {
      setScPicks(res)
      setScUrlStatus(null)
      return
    }
    setScUrlStatus(res.kind === 'choose' ? NO_RECENT_MATCHES : (res.message || 'Paste a match link or a match ID'))
  }

  // Resolve a scorecard participant id (ours, merge-resolved) to the loaded
  // player object so we can pull their profile photo + canonical id.
  const playerForPid = useCallback((pid) => {
    if (!pid) return null
    const key = String(pid).toLowerCase()
    return allPlayers.find((p) => String(p.id).toLowerCase() === key) || null
  }, [allPlayers])

  // Take a parsed scorecard ({meta, home, away}) and fill the whole Result tab:
  // works out which innings is ours, the top 3 batters & bowlers per side, the
  // scores/result/margin, opponent + match meta, and a best-guess POTM (the
  // winning side's top scorer) matched to a profile photo where possible.
  const applyResultScorecard = useCallback((data) => {
    const tokens = clubTokens(settings?.name)
    const matchesClub = (name) => {
      const n = (name || '').toLowerCase()
      return tokens.length > 0 && tokens.some((t) => n.includes(t))
    }
    const usKey = matchesClub(data.home?.name) ? 'home'
      : matchesClub(data.away?.name) ? 'away' : 'home'
    const themKey = usKey === 'home' ? 'away' : 'home'
    const us = data[usKey] || {}
    const them = data[themKey] || {}
    // A workspace owns neither side: the post features the side read as "us".
    if (isAssoc) setCompTeam(us.name ? { name: tidyClubName(us.name), logo: us.logo || null, monogram: us.monogram || '' } : null)

    const usRuns = parseInt(String(us.total || '0'), 10) || 0
    const themRuns = parseInt(String(them.total || '0'), 10) || 0
    const resultText = (data.meta?.result || '').toUpperCase()
    // No winner covers a tie, an abandoned game (dry or wet) and no result; the
    // text says which, so an abandoned game is not printed as a tie.
    const noWin = detectNoWinner(resultText)
    let winner
    if (noWin || usRuns === themRuns) winner = 'TIE'
    else winner = usRuns > themRuns ? 'TEAM' : 'OPPONENT'
    const marginMatch = resultText.match(/\bBY\b(.+)$/)
    const margin = marginMatch ? `BY ${marginMatch[1].trim()}` : ''

    // POTM = top run-scorer on the winning side (falls back to ours on a tie).
    // A side's `bowling` is the bowling in the innings that side BATTED, so it
    // lists the OTHER side's bowlers (the server builds it that way for the
    // scorecard layouts). That player's own spell is therefore in the other
    // side's list.
    const winTeam = winner === 'OPPONENT' ? them : us
    const loseTeam = winner === 'OPPONENT' ? us : them
    const topBat = [...(winTeam.batting || [])]
      .filter((b) => !b.didNotBat)
      .sort((a, b) => Number(b.r) - Number(a.r))[0]
    const motmPlayer = topBat ? playerForPid(topBat.pid) : null
    const sameBowl = topBat
      ? (loseTeam.bowling || []).find((bw) => (bw.pid && topBat.pid && String(bw.pid).toLowerCase() === String(topBat.pid).toLowerCase()) || (bw.last && topBat.last && bw.last === topBat.last))
      : null

    setResult((r) => ({
      ...r,
      winner,
      noWinner: winner === 'TIE' ? (noWin || 'TIE') : 'TIE',
      noWinnerText: '',
      margin,
      grade: data.meta?.competition || r.grade,
      teamScore: scoreString(us) || r.teamScore,
      oppScore: scoreString(them) || r.oppScore,
      teamOvers: us.overs || r.teamOvers,
      oppOvers: them.overs || r.oppOvers,
      motmFirst: topBat?.first || '',
      motmLast: topBat?.last || '',
      motmBat: topBat ? `${topBat.r}${topBat.notOut ? '*' : ''}${Number(topBat.b) > 0 ? ` (${topBat.b})` : ''}` : '',
      motmBowl: sameBowl ? `${sameBowl.w}/${sameBowl.r}` : '',
      motmPlayerId: motmPlayer?.id || '',
      topBatters: { team: topBatters(us), opponent: topBatters(them) },
      // Each side's bowlers are in the OTHER side's list (see above): ours bowled
      // while they batted. `topBowlers(us)` here put the opposition's figures in
      // the "Our Bowlers" box, next to our batters.
      topBowlers: { team: topBowlers(them), opponent: topBowlers(us) },
    }))
    setMatch((m) => ({
      ...m,
      round: data.meta?.round || m.round,
      venue: data.meta?.venue || m.venue,
      date: fmtIsoDate(data.meta?.date) || m.date,
      // The match's own season, from its date, so last season's label left in
      // the field is not printed on this week's result.
      season: data.meta?.date ? cricketSeasonOf(data.meta.date) : m.season,
    }))
    if (them.name) {
      setOpponent((o) => ({
        ...o,
        name: tidyClubName(them.name) || o.name,
        short: them.short || o.short,
        monogram: them.monogram || o.monogram,
        // A new opponent with no crest of its own must not keep the LAST opponent's.
        logo: them.logo || (tidyClubName(them.name) === o.name ? o.logo : null),
        logoAlt: null,
      }))
    }
  }, [settings, playerForPid, isAssoc])

  // Same two-step as the scorecard import above — see loadScorecardMatch.
  const loadResultMatch = async (matchId) => {
    setResPicks(null)
    setResUrlStatus('loading')
    try {
      const data = await api.getSocialScorecard(matchId)
      applyResultScorecard(data)
      setResUrlStatus('ok')
    } catch (e) {
      setResUrlStatus(e?.message || 'Failed to load scorecard')
    }
  }

  const handleResultImport = async () => {
    setResPicks(null)
    setResUrlStatus('loading')
    let res
    try {
      res = await api.socialMatchLookup(resUrlInput.trim())
    } catch (e) {
      setResUrlStatus(e?.message || 'Could not look that match up')
      return
    }
    if (res.kind === 'match') { await loadResultMatch(res.match_id); return }
    if (res.kind === 'choose' && res.matches?.length) {
      setResPicks(res)
      setResUrlStatus(null)
      return
    }
    setResUrlStatus(res.kind === 'choose' ? NO_RECENT_MATCHES : (res.message || 'Paste a match link or a match ID'))
  }

  // ── Player of the match import ──────────────────────────────────────────────
  // Builds the C3 template inputs from a ranked player + the block toggles:
  // up to 4 stats in priority order (batting → bowling → fielding), the player
  // slot (roster record when the pid resolves, else a minimal live-name entry,
  // same shape loadLineupFromPlayCricket builds), and the match meta.
  const applyPotm = useCallback((data, playerIdx, include) => {
    const pl = data?.players?.[playerIdx]
    if (!pl) return
    const stats = []
    // A football player of the match carries one stat block (the football
    // backend's /admin/social/potm): goals, behinds and PlayHQ's best-on-ground
    // ranking. The batting/bowling/fielding toggles below have nothing to act on.
    if (pl.football) {
      const f = pl.football
      stats.push({ label: 'Goals', value: String(f.goals || 0) })
      stats.push({ label: 'Behinds', value: String(f.behinds || 0) })
      if (f.bog_ranking) stats.push({ label: 'Best on ground', value: `#${f.bog_ranking}` })
    }
    if (include.bat && pl.batting) {
      const b = pl.batting
      stats.push({ label: 'Runs', value: `${b.r}${b.notOut ? '*' : ''} (${b.b})` })
      stats.push({ label: 'Strike rate', value: String(b.sr ?? '') })
    }
    if (include.bowl && pl.bowling) {
      const bw = pl.bowling
      stats.push({ label: 'Wickets', value: `${bw.w}/${bw.r}` })
      stats.push({ label: 'Overs', value: String(bw.o ?? '') })
    }
    if (include.field && pl.fielding) {
      const f = pl.fielding
      stats.push({ label: 'Catches', value: `${f.catches ?? 0}${f.stumpings ? ` · ${f.stumpings} st` : ''}` })
    }
    setMotm(m => ({ ...m, playerIdx: 0, stats: stats.slice(0, 4), summary: m.summary }))

    const rosterPlayer = pl.pid ? playerForPid(pl.pid) : null
    const role = IS_AFL ? '' : pl.batting && pl.bowling ? 'AR' : pl.bowling ? 'BOWL' : 'BAT'
    // Comma form splits reliably whatever the club's name-format setting is.
    const fallbackName = pl.first && pl.last ? `${pl.last}, ${pl.first}` : (pl.last || pl.first || pl.short || 'Player')
    const player = rosterPlayer || { id: pl.pid || `potm_${playerIdx}`, display_name: fallbackName }
    setSelectedPlayers([{
      player,
      role: !IS_AFL && rosterPlayer ? socialRole(rosterPlayer, role) : role,
      captain: false, viceCaptain: false, keeper: false,
    }])

    const mm = data.match || {}
    if (isAssoc && pl.club) {
      // Both sides are ranked in a workspace: feature the player's own club and
      // name the side they played as the opponent.
      setCompTeam({ name: pl.club, logo: pl.clubLogo || null, monogram: pl.clubMono || '' })
      setOpponent(o => ({ ...o, name: pl.opp || o.name, monogram: pl.oppMono || o.monogram, logo: pl.oppLogo || null, logoAlt: null }))
    } else if (mm.opponent) {
      setOpponent(o => ({ ...o, name: tidyClubName(mm.opponent) || o.name, monogram: mm.oppMono || o.monogram }))
    }
    setMatch(m => ({
      ...m,
      round: mm.round || m.round,
      venue: mm.venue || m.venue,
      date: fmtIsoDate(mm.date) || m.date,
      season: mm.date ? cricketSeasonOf(mm.date) : m.season,
      competition: mm.grade || m.competition,
    }))
  }, [playerForPid, isAssoc])

  const loadPotmMatch = async (matchId) => {
    setPotmPicks(null)
    setPotmUrlStatus('loading')
    try {
      const data = await api.getSocialPotm(matchId)
      if (!data?.players?.length) { setPotmUrlStatus('No player stats found for that match'); return }
      const include = { bat: true, bowl: true, field: true }
      setPotmImport({ status: 'ok', data, playerIdx: 0, include })
      applyPotm(data, 0, include)
      setPotmUrlStatus('ok')
    } catch (e) {
      setPotmUrlStatus(e?.message || 'Failed to load the scorecard')
    }
  }

  const handlePotmImport = async () => {
    setPotmPicks(null)
    setPotmUrlStatus('loading')
    let res
    try {
      res = await api.socialMatchLookup(potmUrlInput.trim())
    } catch (e) {
      setPotmUrlStatus(e?.message || 'Could not look that match up')
      return
    }
    if (res.kind === 'match') { await loadPotmMatch(res.match_id); return }
    if (res.kind === 'choose' && res.matches?.length) {
      setPotmPicks(res)
      setPotmUrlStatus(null)
      return
    }
    setPotmUrlStatus(res.kind === 'choose' ? NO_RECENT_MATCHES : (res.message || 'Paste a match link or a match ID'))
  }

  const changePotmPlayer = (idx) => {
    setPotmImport(s => ({ ...s, playerIdx: idx }))
    applyPotm(potmImport.data, idx, potmImport.include)
  }
  const togglePotmInclude = (key) => {
    const include = { ...potmImport.include, [key]: !potmImport.include[key] }
    setPotmImport(s => ({ ...s, include }))
    applyPotm(potmImport.data, potmImport.playerIdx, include)
  }

  // ── Team of the week import ─────────────────────────────────────────────────
  // One ranked performer from the round's pool -> a slot in the selected list:
  // the roster record when the scorecard participant resolves to one (so the
  // photo comes with it), else a minimal live-name entry, the same shape the
  // player-of-the-match import builds. The stat line rides along on the slot.
  const totwSelection = useCallback((pl, i) => {
    const rosterPlayer = pl.pid ? playerForPid(pl.pid) : null
    const fallbackName = pl.first && pl.last ? `${pl.last}, ${pl.first}` : (pl.last || pl.first || pl.short || 'Player')
    // A workspace's players are nobody's roster record: their club's crest stands in for a photo.
    const player = rosterPlayer || { id: pl.pid || `totw_${pl.guid || i}`, display_name: fallbackName, crest: pl.clubLogo || null, crestMono: pl.clubMono || '' }
    const derived = pl.batting && pl.bowling ? 'AR' : pl.bowling ? 'BOWL' : 'BAT'
    const role = rosterPlayer ? socialRole(rosterPlayer, derived) : derived
    return {
      player, role, captain: false, viceCaptain: false, keeper: false,
      totw: { line: totwLine(pl), grade: pl.grade || '', opp: pl.opp || '', points: pl.points },
    }
  }, [playerForPid])

  // The team off the pool: the top `size`, or (with a make-up) the best of each
  // seat. `cursor` is how far down the ranking the team reaches, so the stepper
  // carries on from there.
  const applyTotw = useCallback((data, size, makeup) => {
    const pool = data?.players || []
    let chosen
    if (makeup) {
      // The per-club cap rides on the pull (workspaces only; 0 for a club).
      chosen = pickMakeup(pool, makeup, data?.cap || 0).picks
      totwCursor.current = chosen.reduce((c, pl) => Math.max(c, pool.indexOf(pl)), -1)
    } else {
      const n = Math.max(TOTW_MIN, Math.min(TOTW_MAX, size))
      chosen = pool.slice(0, n)
      totwCursor.current = Math.min(n, pool.length) - 1
    }
    setSelectedPlayers(chosen.map(pl => totwSelection(pl, pool.indexOf(pl))))
    setMatch(m => ({ ...m, round: data.round || m.round, date: data.label || m.date, season: data.season || m.season, competition: data.comp || m.competition }))
  }, [totwSelection])

  // A period names the round by the days it was played; a pasted link names it
  // by one of its matches; none means the club's latest match-day. A playhq.com
  // link cannot (different id namespace) and comes back kind 'playhq' for the
  // amber correction, same as the roundups. `source` is remembered so changing
  // the teams re-pulls the same round.
  const loadTotw = useCallback(async (q, over = {}) => {
    const scope = over.scope ?? totwPlan.scope
    const basis = over.basis ?? totwPlan.basis
    const cap = over.cap ?? totwPlan.cap
    // A Round Tracker link hands its own shape in, before the plan state has caught up.
    const mode = over.mode ?? totwPlan.mode
    const makeup = over.makeup ?? totwPlan.makeup
    const size = over.size ?? TOTW_DEFAULT
    const dateFrom = over.dateFrom || ''
    const dateTo = over.dateTo || ''
    setTotwImport(s => ({ ...s, status: 'loading', notice: null }))
    try {
      const data = await api.getSocialTotw(q || '', { dateFrom, dateTo, scope, basis, cap: isAssoc ? cap : 0 })
      // A cap the round's clubs cannot fill the team with (1 a club, 8 clubs, 11
      // places) is raised to the smallest one that can, and pulled again.
      const least = isAssoc ? smallestCap(data?.clubs || 0, mode === 'makeup' ? makeupSize(makeup) : size) : 0
      if (data.kind === 'round' && cap > 0 && least > cap && !over.raised) {
        setTotwPlan(pl => ({ ...pl, cap: least }))
        return loadTotw(q, { ...over, cap: least, raised: cap })
      }
      if (data.kind === 'round' && over.raised) data.capRaised = { from: over.raised, to: cap }
      if (data.kind === 'round' && data.players?.length) {
        setTotwImport({ status: 'ok', data, notice: null, source: { q: q || '', dateFrom, dateTo } })
        applyTotw(data, size, mode === 'makeup' ? makeup : null)
        return
      }
      if (data.kind === 'playhq') {
        setTotwImport(s => ({ ...s, status: null, notice: { kind: 'playhq', message: data.message } }))
        return
      }
      setTotwImport(s => ({ ...s, status: data.message || 'Could not read that link', notice: null }))
    } catch (e) {
      setTotwImport(s => ({ ...s, status: e?.message || 'failed', notice: null }))
    }
  }, [applyTotw, totwPlan, isAssoc])

  // Opened from the Round Tracker's Team of the Week: its grades, its shape and
  // its club cap ride on the link, and the team is pulled the same way the
  // tracker pulled it, so the post names the players the page showed.
  const totwFromLink = useRef(false)
  useEffect(() => {
    if (IS_AFL || totwFromLink.current || !settings || TAB_MAP[templateId] !== 'totw') return
    const q = new URLSearchParams(window.location.search)
    const refs = (q.get('totw') || '').trim()
    const shape = shapeFromParams(q)
    if (!refs || !shape) return
    totwFromLink.current = true
    setTotwPlan(pl => ({ ...pl, basis: 'week', mode: shape.mode, makeup: shape.makeup, cap: shape.cap }))
    loadTotw(refs, { basis: 'week', cap: shape.cap, mode: shape.mode, makeup: shape.makeup, size: shape.size })
  }, [settings, templateId, loadTotw])

  const pullTotwRange = () => {
    const { from, to } = totwPlan.range
    if (!from || !to) { setTotwImport(s => ({ ...s, status: 'Pick a start date and an end date.' })); return }
    writeTotwRange(totwPlan.range)
    loadTotw('', { dateFrom: from, dateTo: to })
  }
  const changeTotwScope = (scope) => {
    if (scope === totwPlan.scope) return
    setTotwPlan(pl => ({ ...pl, scope }))
    const src = totwImport.source
    if (src && totwImport.data) loadTotw(src.q, { dateFrom: src.dateFrom, dateTo: src.dateTo, scope })
  }
  // Same round, counted the other way: a new pull, since the pool changes.
  const changeTotwBasis = (basis) => {
    if (basis === totwPlan.basis) return
    setTotwPlan(pl => ({ ...pl, basis }))
    const src = totwImport.source
    if (src && totwImport.data) loadTotw(src.q, { dateFrom: src.dateFrom, dateTo: src.dateTo, basis })
  }
  // Workspace only: the per-club cap reorders the pool, so it is a new pull.
  const changeTotwCap = (cap) => {
    if (cap === totwPlan.cap) return
    setTotwPlan(pl => ({ ...pl, cap }))
    const src = totwImport.source
    if (src && totwImport.data) loadTotw(src.q, { cap })
  }
  const changeTotwMode = (mode) => {
    if (mode === totwPlan.mode) return
    setTotwPlan(pl => ({ ...pl, mode }))
    if (totwImport.data) applyTotw(totwImport.data, selectedPlayers.length || TOTW_DEFAULT, mode === 'makeup' ? totwPlan.makeup : null)
  }
  const changeTotwMakeup = (makeup) => {
    setTotwPlan(pl => ({ ...pl, makeup }))
    if (totwImport.data && totwPlan.mode === 'makeup') applyTotw(totwImport.data, TOTW_DEFAULT, makeup)
  }

  // The club's recorded milestones (the same report as Admin > Milestones). The
  // first load ticks the newest in the window so a post exists straight away; a
  // reload keeps whatever is ticked.
  const loadMilestones = useCallback(async () => {
    setMsImport(s => ({ ...s, status: 'loading' }))
    try {
      const report = await api.adminGetMilestones()
      const rows = achievedMilestones(report)
      setMsImport({ status: 'ok', report })
      setMsPicks(prev => (prev.length ? prev : defaultPicks(rows, msWindow, MILESTONE_MAX)))
    } catch (e) {
      setMsImport(s => ({ ...s, status: e?.message || 'failed' }))
    }
  }, [msWindow])
  const toggleMilestone = (key) => setMsPicks(prev => (
    prev.includes(key) ? prev.filter(k => k !== key) : prev.length >= MILESTONE_MAX ? prev : [...prev, key]
  ))
  const tickShownMilestones = (shown) => setMsPicks(prev => {
    const next = [...prev]
    for (const r of shown) { if (next.length >= MILESTONE_MAX) break; if (!next.includes(r.key)) next.push(r.key) }
    return next
  })
  // Round Review (association workspaces): the rounds saved in the Performance
  // Tracker, and the one the posts read. A ?round= link from the tracker's Make
  // posts button opens on that round; otherwise the newest.
  // Opened from a tracker section's Make post: its grades and that section's own pick.
  const reviewOptsFromUrl = () => {
    const q = new URLSearchParams(window.location.search)
    const list = (k) => (q.get(k) ? q.get(k).split(',').filter(Boolean) : undefined)
    const o = { grades: list('grades'), board: q.get('board') || undefined, scopes: list('scopes'), stats: list('stats'), ladder: q.get('ladder') || undefined }
    return Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined))
  }
  const [review, setReview] = useState(() => ({ rounds: null, round: null, status: '', opts: reviewOptsFromUrl(), library: [], season: null }))
  const openReviewRound = useCallback(async (id) => {
    if (!id) return
    try {
      const r = await api.performanceRound(id)
      // The first round opened keeps what the link asked for; another round starts clean.
      // The top-right corner choices (Content step) are the post's, not the round's: they stay.
      const keepCorner = (o) => Object.fromEntries(CORNER_KEYS.filter(k => o[k] !== undefined).map(k => [k, o[k]]))
      setReview(s => ({ ...s, round: r, status: '', season: null, opts: s.round ? keepCorner(s.opts) : s.opts }))
      // Leaderboards and season and career milestones, for the layouts that show them.
      api.performanceSeason(id).then((d) => setReview(s => (s.round && s.round.id === id ? { ...s, season: d } : s))).catch(() => {})
    } catch (e) {
      setReview(s => ({ ...s, status: e?.message || 'Could not open that round' }))
    }
  }, [])
  const patchReviewOpts = (patch) => setReview(s => ({ ...s, opts: { ...s.opts, ...patch } }))

  // Player Spotlight (association workspaces): the player picked on the Player
  // Spotlight page, one or more profiles in ?p= (several are a temporary merge,
  // read as one by the server and never saved), career or one cricket year.
  const [spot, setSpot] = useState(() => {
    const q = new URLSearchParams(window.location.search)
    return {
      profiles: parseProfiles(q.get('p')), scope: q.get('scope') === 'season' ? 'season' : 'career',
      year: q.get('year') || '', title: '', data: null, status: '',
    }
  })
  // One read per player and year. The effect depends on what it reads (not on a
  // "loaded" marker of its own: setting that would re-run it, and the cleanup
  // would drop the answer).
  const spotWant = `${profilesParam(spot.profiles)}|${spot.scope === 'season' ? spot.year : ''}`
  const onSpotTab = TAB_MAP[templateId] === 'spotlight'
  useEffect(() => {
    if (IS_AFL || !isAssoc || !onSpotTab || !spotWant.split('|')[0]) return undefined
    const [profiles, year] = spotWant.split('|')
    let live = true
    let timer = null
    let tries = 0
    setSpot(s => ({ ...s, status: 'loading' }))
    const load = () => {
      api.associationPlayer(profiles, year).then((d) => {
        if (!live) return
        setSpot(s => ({ ...s, data: d, status: 'ok' }))
        // A career still being read fills in on its own (bounded).
        if (d?.career?.status === 'pending' && tries < 24) { tries += 1; timer = setTimeout(load, 5000) }
      }).catch((e) => { if (live) setSpot(s => ({ ...s, status: e?.message || 'Could not read that player' })) })
    }
    load()
    return () => { live = false; clearTimeout(timer) }
  }, [isAssoc, onSpotTab, spotWant])
  const patchSpot = (patch) => setSpot(s => ({ ...s, ...patch }))

  // Mid Season Review (clubs): the season so far read live (GET /admin/season-review),
  // the club's saved words for the period, and the post's own choices (rows per list,
  // the slides in the carousel and their order). A Make post link from the review
  // page carries the period, grades and rows (srStart, srEnd, srGrades, srRows).
  const [seasonRv, setSeasonRv] = useState(() => {
    const q = new URLSearchParams(window.location.search)
    const rows = Number(q.get('srRows'))
    return {
      start: q.get('srStart') || seasonStart(), end: q.get('srEnd') || '', custom: false,
      grades: (q.get('srGrades') || '').split(',').filter(Boolean),
      rows: rows >= SR_ROWS_MIN && rows <= SR_ROWS_MAX ? rows : SR_ROWS_DEFAULT,
      data: null, notes: {}, status: null, loadedKey: null, deck: null, idx: 0, carousel: true,
    }
  })
  const seasonWant = `${seasonRv.start}|${seasonRv.end}|${seasonRv.grades.join(',')}`
  const loadSeasonReview = useCallback(async (start, end, grades, want) => {
    setSeasonRv(s => ({ ...s, status: 'loading', loadedKey: want }))
    try {
      const [data, notes] = await Promise.all([
        api.seasonReview({ start, end, grades }),
        api.seasonReviewNotes(seasonPeriodKey(start, end)).catch(() => ({ data: {} })),
      ])
      setSeasonRv(s => {
        if (s.loadedKey !== want) return s
        const deck = s.deck || defaultDeck(seasonPost(data, notes?.data || {}, { rows: s.rows }))
        return { ...s, data, notes: notes?.data || {}, status: 'ok', deck: deck.length ? deck : ['cover'] }
      })
    } catch (e) {
      setSeasonRv(s => (s.loadedKey === want ? { ...s, status: e?.message || 'Could not read the season' } : s))
    }
  }, [])
  useEffect(() => {
    if (IS_AFL || !settings || isAssoc || TAB_MAP[templateId] !== 'season' || seasonRv.loadedKey === seasonWant) return
    loadSeasonReview(seasonRv.start, seasonRv.end, seasonRv.grades, seasonWant)
  }, [templateId, settings, isAssoc, seasonWant, seasonRv.loadedKey, seasonRv.start, seasonRv.end, seasonRv.grades, loadSeasonReview])
  // A workspace has no club games: a Mid Season Review layout left over opens on lineups.
  useEffect(() => {
    if (settings && isAssoc && TAB_MAP[templateId] === 'season') setTemplateId(LINEUP_DEFAULT)
  }, [settings, isAssoc, templateId])
  const patchSeasonRv = (patch) => setSeasonRv(s => ({ ...s, ...patch }))
  // One slide's look, heading, rows or order (seasonReviewPost.slideSettings),
  // kept in the period's notes so the review page and other admins see it too.
  // Typing saves after a pause; a failed save says so under the controls.
  const seasonSaveTimer = useRef(null)
  const patchSeasonSlide = (key, patch) => {
    const slides = { ...(seasonRv.notes?.slides || {}) }
    const cur = { ...(slides[key] || {}), ...patch }
    for (const k of Object.keys(cur)) if (cur[k] === null || cur[k] === undefined) delete cur[k]
    if (Object.keys(cur).length) slides[key] = cur
    else delete slides[key]
    const pkey = seasonPeriodKey(seasonRv.start, seasonRv.end)
    setSeasonRv(s => ({ ...s, notes: { ...(s.notes || {}), slides }, saveError: null }))
    clearTimeout(seasonSaveTimer.current)
    seasonSaveTimer.current = setTimeout(() => {
      api.saveSeasonReviewNotes(pkey, { slides: Object.keys(slides).length ? slides : null })
        .catch(e => setSeasonRv(s => ({ ...s, saveError: `Not saved: ${e?.message || 'the server said no'}. The post still shows your change.` })))
    }, 600)
  }
  // Picking a slide's layout under Design shows that slide of the carousel. The
  // deck arrives after the first read, so a linked slide (?template=SR5) is
  // matched again once it lands.
  useEffect(() => {
    if (TAB_MAP[templateId] !== 'season') return
    const key = seasonSlideOf(templateId).key
    setSeasonRv(s => {
      const i = (s.deck || []).indexOf(key)
      return i >= 0 && i !== s.idx ? { ...s, idx: i } : s
    })
  }, [templateId, seasonRv.deck])
  const goSeasonPage = (i) => {
    const deck = seasonRv.deck || []
    const k = deck[Math.max(0, Math.min(deck.length - 1, i))]
    if (!k) return
    setSeasonRv(s => ({ ...s, idx: Math.max(0, Math.min(deck.length - 1, i)) }))
    setTemplateId(seasonSlideByKey(k).id)
  }
  useEffect(() => {
    if (IS_AFL || !isAssoc || TAB_MAP[templateId] !== 'review' || review.rounds !== null) return
    // The crest library as it is now: the posts read crests from it, not from the
    // addresses the round stored when it was pulled.
    api.getSocialCrests().then((d) => setReview(s => ({ ...s, library: d?.crests || [] }))).catch(() => {})
    api.performanceRounds().then((d) => {
      const list = d.rounds || []
      setReview(s => ({ ...s, rounds: list }))
      const want = new URLSearchParams(window.location.search).get('round')
      const id = (want && list.some(r => r.id === want)) ? want : list[0]?.id
      if (id) openReviewRound(id)
    }).catch((e) => setReview(s => ({ ...s, rounds: [], status: e?.message || 'Could not read the tracked rounds' })))
  }, [templateId, isAssoc, review.rounds, openReviewRound])
  // A club has no tracker, so a Round Review layout left over from a workspace
  // session opens the club on its lineups instead.
  useEffect(() => {
    if (settings && !isAssoc && ['review', 'spotlight'].includes(TAB_MAP[templateId])) setTemplateId(LINEUP_DEFAULT)
  }, [settings, isAssoc, templateId])

  // Load once, the first time the Milestones post type is opened.
  useEffect(() => {
    if (!IS_AFL && TAB_MAP[templateId] === 'milestones' && msImport.status === null) loadMilestones()
  }, [templateId, msImport.status, loadMilestones])

  // Resize the team. Growing continues down the ranking from where the team
  // reached; shrinking drops from the bottom of the order and pulls that point
  // back up. Either way a player swapped in by hand stays, and one taken off by
  // hand is not re-added, which a rebuild from the ranking would do.
  const changeTotwSize = (size) => {
    const n = Math.max(TOTW_MIN, Math.min(TOTW_MAX, size))
    const pool = totwImport.data?.players || []
    const prev = selectedPlayers
    if (n <= prev.length) {
      const next = prev.slice(0, n)
      const keep = new Set(next.map(sp => String(sp.player.id)))
      let cursor = -1
      pool.forEach((pl, i) => { if (keep.has(String(totwSelection(pl, i).player.id))) cursor = i })
      totwCursor.current = cursor
      setSelectedPlayers(next)
      return
    }
    const have = new Set(prev.map(sp => String(sp.player.id)))
    const add = []
    let cursor = totwCursor.current
    for (let i = cursor + 1; i < pool.length && prev.length + add.length < n; i++) {
      cursor = i
      const sp = totwSelection(pool[i], i)
      if (!have.has(String(sp.player.id))) { add.push(sp); have.add(String(sp.player.id)) }
    }
    totwCursor.current = cursor
    setSelectedPlayers([...prev, ...add])
  }

  // Everything the Team of the Week panel needs, in one prop for TotwControls.
  const totwControls = {
    plan: totwPlan, import: totwImport, count: selectedPlayers.length,
    onScope: changeTotwScope, onBasis: changeTotwBasis, onMode: changeTotwMode, onMakeup: changeTotwMakeup, onSize: changeTotwSize,
    competition: isAssoc, onCap: changeTotwCap,
    onRange: (range) => setTotwPlan(pl => ({ ...pl, range })),
    onPull: () => loadTotw(''), onFetchLink: (q) => loadTotw(q), onPullRange: pullTotwRange,
  }

  // ── Play.cricket fixtures / results round import ────────────────────────────
  const applyFxDate = useCallback((d, season, off) => {
    if (!d) return
    // A workspace's rows are one grade, home team first: kept in draw order, not by grade.
    // Each row carries its round day, so its recent form stops at that round.
    const rows = filterByCats(d.fixtures || [], off).map(f => ({ ...f, day: f.day || d.date || '' }))
    // A BetterAssociation weekend (`multi`) is several grades, each its own slide, in pull order.
    setFixtures(d.comp || d.multi ? rows : sortByGrade(rows))
    setMatch(m => ({ ...m, round: d.multi ? d.round : (d.round || m.round), date: d.label || m.date, season: season || m.season, competition: d.multi ? '' : (d.comp || m.competition) }))
  }, [])
  const importFixtures = useCallback(async () => {
    setFxImport(s => ({ ...s, status: 'loading' }))
    try {
      const data = await api.getSocialFixtures()
      const dates = data.dates || []
      if (!dates.length) { setFxImport({ status: 'empty', dates: [], idx: 0, season: data.season }); return }
      setFxImport({ status: 'ok', dates, idx: 0, season: data.season })
      applyFxDate(dates[0], data.season, fxOff)
    } catch (e) { setFxImport({ status: e?.message || 'failed', dates: [], idx: 0, season: null }) }
  }, [applyFxDate, fxOff])

  const applyRrDate = useCallback((d, season, off) => {
    if (!d) return
    const rows = filterByCats(d.results || [], off).map(r => ({ ...r, day: r.day || d.date || '' }))
    setResults(d.comp || d.multi ? rows : sortByGrade(rows))
    setMatch(m => ({ ...m, round: d.multi ? d.round : (d.round || m.round), date: d.label || m.date, season: season || m.season, competition: d.multi ? '' : (d.comp || m.competition) }))
  }, [])
  // `live` is passed in (not read from state) so flipping the box can re-pull at once.
  const runResultsPull = useCallback(async (live) => {
    setRrImport(s => ({ ...s, status: 'loading' }))
    try {
      const data = await api.getSocialResults('', { live })
      const dates = data.dates || []
      if (!dates.length) { setRrImport({ status: 'empty', dates: [], idx: 0, season: data.season }); return }
      setRrImport({ status: 'ok', dates, idx: 0, season: data.season })
      applyRrDate(dates[0], data.season, rrOff)
    } catch (e) { setRrImport({ status: e?.message || 'failed', dates: [], idx: 0, season: null }) }
  }, [applyRrDate, rrOff])
  const importResults = useCallback(() => { rrLastQ.current = ''; return runResultsPull(rrLive) }, [runResultsPull, rrLive])

  // Same round pull, resolved from a pasted match link instead of the live
  // feed's latest — any one match link from a round names the whole round.
  // A playhq.com link can't (different id namespace, see the match-lookup
  // notes) and comes back kind 'playhq' for the amber correction.
  const importFixturesFromLink = useCallback(async (q) => {
    setFxImport(s => ({ ...s, status: 'loading', notice: null }))
    try {
      const data = await api.getSocialFixtures(q)
      if (data.kind === 'round') {
        const dates = data.dates || []
        if (!dates.length) { setFxImport(s => ({ ...s, status: 'empty', notice: null })); return }
        setFxImport({ status: 'ok', dates, idx: 0, season: data.season, notice: null })
        applyFxDate(dates[0], data.season, fxOff)
        return
      }
      if (data.kind === 'playhq') {
        setFxImport(s => ({ ...s, status: null, notice: { kind: 'playhq', message: data.message } }))
        return
      }
      setFxImport(s => ({ ...s, status: data.message || 'Could not read that link', notice: null }))
    } catch (e) {
      setFxImport(s => ({ ...s, status: e?.message || 'failed', notice: null }))
    }
  }, [applyFxDate, fxOff])

  const runResultsLink = useCallback(async (q, live) => {
    setRrImport(s => ({ ...s, status: 'loading', notice: null }))
    try {
      const data = await api.getSocialResults(q, { live })
      if (data.kind === 'round') {
        const dates = data.dates || []
        if (!dates.length) { setRrImport(s => ({ ...s, status: 'empty', notice: null })); return }
        setRrImport({ status: 'ok', dates, idx: 0, season: data.season, notice: null, skipped: data.skipped || [] })
        applyRrDate(dates[0], data.season, rrOff)
        return
      }
      if (data.kind === 'playhq') {
        setRrImport(s => ({ ...s, status: null, notice: { kind: 'playhq', message: data.message } }))
        return
      }
      setRrImport(s => ({ ...s, status: data.message || 'Could not read that link', notice: null }))
    } catch (e) {
      setRrImport(s => ({ ...s, status: e?.message || 'failed', notice: null }))
    }
  }, [applyRrDate, rrOff])
  const importResultsFromLink = useCallback((q) => { rrLastQ.current = q; return runResultsLink(q, rrLive) }, [runResultsLink, rrLive])

  // ── BetterAssociation weekend pull ──────────────────────────────────────────
  // The round picker hands over one weekend reference per ticked grade
  // (lib/associationRound.weekLink). Fixtures and Results read every grade into
  // one post, each row tagged with its grade (`slide`) so the post becomes a
  // slide per grade; Team of the Week pools every grade into one team; the
  // single-match and lineup tabs list the weekend's matches, grade by grade.
  const [assocPull, setAssocPull] = useState({ busy: false, status: null, groups: null, tab: null })
  const readGrades = async (grades, read) => {
    const out = new Array(grades.length)
    let next = 0
    let done = 0
    const worker = async () => {
      while (next < grades.length) {
        const i = next++
        try { out[i] = { grade: grades[i], data: await read(grades[i]) } } catch (e) { out[i] = { grade: grades[i], error: e?.message || 'failed' } }
        done += 1
        setAssocPull(s => ({ ...s, status: `${done} of ${grades.length} grades read` }))
      }
    }
    await Promise.all([worker(), worker(), worker()])
    return out
  }
  const pullAssocWeekend = async ({ grades, label }) => {
    const tab = activeTab
    setAssocPull({ busy: true, status: `0 of ${grades.length} grades read`, groups: null, tab })
    const rounds = [...new Set(grades.map(g => g.round).filter(Boolean))]
    const roundLine = rounds.length === 1 ? rounds[0].toUpperCase() : ''
    try {
      if (tab === 'fixtures' || tab === 'results') {
        const key = tab === 'fixtures' ? 'fixtures' : 'results'
        const got = await readGrades(grades, g => (key === 'fixtures' ? api.getSocialFixtures(g.link) : api.getSocialResults(g.link, { live: rrLive })))
        const rows = []
        const missed = []
        const skipped = []
        let season = null
        for (const { grade, data, error } of got) {
          const d = data?.kind === 'round' ? (data.dates || [])[0] : null
          if (!d) { missed.push(grade.name); continue }
          season = season || data.season
          skipped.push(...(data.skipped || []))
          for (const r of d[key] || []) rows.push({ ...r, day: d.date || '', slide: { key: grade.id, comp: (grade.name || '').toUpperCase(), round: d.round || '' } })
        }
        const bucket = { date: '', label, round: roundLine, multi: true, [key]: rows }
        const notice = null
        if (key === 'fixtures') {
          setFxImport({ status: rows.length ? 'ok' : 'empty', dates: rows.length ? [bucket] : [], idx: 0, season, notice })
          if (rows.length) applyFxDate(bucket, season, fxOff)
        } else {
          rrLastQ.current = ''
          setRrImport({ status: rows.length ? 'ok' : 'empty', dates: rows.length ? [bucket] : [], idx: 0, season, notice, skipped })
          if (rows.length) applyRrDate(bucket, season, rrOff)
        }
        setRoundPages(rp => ({ ...rp, [key]: { ...rp[key], idx: 0 } }))
        const n = new Set(rows.map(r => r.slide.key)).size
        const missedLine = missed.length ? `. Nothing from ${missed.join(', ')}` : ''
        setAssocPull({ busy: false, status: (rows.length ? `${rows.length} ${key} across ${n} grade${n === 1 ? '' : 's'}${n > 1 ? ', a slide each' : ''}` : 'Nothing that weekend') + missedLine, groups: null, tab })
        return
      }
      if (tab === 'totw') {
        await loadTotw(grades.map(g => g.link).join(' '))
        setAssocPull({ busy: false, status: `Pooled ${grades.length} grade${grades.length === 1 ? '' : 's'}`, groups: null, tab })
        return
      }
      const lineup = tab === 'lineup'
      const got = await readGrades(grades, g => (lineup ? api.getSocialCompetitionLineups(g.link) : api.getSocialCompetitionMatches(g.link)))
      const groups = got.map(({ grade, data, error }) => ({
        grade: grade.name, round: grade.round,
        data: data?.kind === 'round' ? data : null,
        error: error || (data && data.kind !== 'round' ? data.message : null),
      }))
      setAssocPull({ busy: false, status: lineup ? 'Pick a side to post' : 'Pick a match', groups, tab })
    } catch (e) {
      setAssocPull({ busy: false, status: e?.message || 'Could not read that weekend', groups: null, tab })
    }
  }
  const changeRrLive = (live) => {
    setRrLive(live)
    writeRrLive(live)
    // A pull already on screen is made again, counted the new way.
    if (rrImport.status === 'ok') { if (rrLastQ.current) runResultsLink(rrLastQ.current, live); else runResultsPull(live) }
  }

  // Switch a category on or off and re-fill from the day being shown.
  const toggleFxCat = (k) => {
    const next = fxOff.includes(k) ? fxOff.filter(x => x !== k) : [...fxOff, k]
    setFxOff(next)
    applyFxDate(fxImport.dates[fxImport.idx], fxImport.season, next)
  }
  const toggleRrCat = (k) => {
    const next = rrOff.includes(k) ? rrOff.filter(x => x !== k) : [...rrOff, k]
    setRrOff(next)
    applyRrDate(rrImport.dates[rrImport.idx], rrImport.season, next)
  }

  // Drag-and-drop reorder for the roundup row cards (▲▼ and ✕ keep working).
  const fxDrag = useRowDrag(setFixtures)
  const rrDrag = useRowDrag(setResults)

  // Reorder a roundup row (fixtures / results) up or down.
  const moveRow = (setter, idx, dir) => setter(rows => {
    const j = idx + dir
    if (j < 0 || j >= rows.length) return rows
    const next = [...rows]
    ;[next[idx], next[j]] = [next[j], next[idx]]
    return next
  })

  const patchScMeta = patch => setScorecardMatch(m => ({ ...m, meta: { ...m.meta, ...patch } }))
  const patchScTeam = (side, patch) => setScorecardMatch(m => ({ ...m, [side]: { ...m[side], ...patch } }))
  const patchScExtras = (side, patch) => setScorecardMatch(m => ({ ...m, [side]: { ...m[side], extras: { ...m[side].extras, ...patch } } }))
  const updateBatRow = (side, idx, patch) => setScorecardMatch(m => {
    const batting = [...m[side].batting]
    batting[idx] = { ...batting[idx], ...patch }
    if (patch.r !== undefined || patch.b !== undefined) {
      const row = { ...batting[idx], ...patch }
      batting[idx] = { ...row, sr: row.b > 0 ? +((row.r / row.b) * 100).toFixed(2) : 0 }
    }
    return { ...m, [side]: { ...m[side], batting } }
  })
  const updateBowlRow = (side, idx, patch) => setScorecardMatch(m => {
    const bowling = [...m[side].bowling]
    bowling[idx] = { ...bowling[idx], ...patch }
    const row = bowling[idx]
    bowling[idx] = { ...row, econ: row.o > 0 ? +((row.r / row.o)).toFixed(2) : 0 }
    return { ...m, [side]: { ...m[side], bowling } }
  })

  // Per-side scorecard team search
  const [scTeamSearch, setScTeamSearch] = useState({ home: '', away: '' })
  const [scTeamResults, setScTeamResults] = useState({ home: [], away: [] })
  const [scTeamSearching, setScTeamSearching] = useState({ home: false, away: false })
  const scTeamSearchTimeout = useRef({ home: null, away: null })
  const scHomeRef = useRef(null)
  const scAwayRef = useRef(null)
  const scTeamRefBySide = { home: scHomeRef, away: scAwayRef }

  const handleScTeamSearch = useCallback(async (side, q) => {
    setScTeamSearch(s => ({ ...s, [side]: q }))
    clearTimeout(scTeamSearchTimeout.current[side])
    if (!q.trim()) { setScTeamResults(r => ({ ...r, [side]: [] })); return }
    scTeamSearchTimeout.current[side] = setTimeout(async () => {
      setScTeamSearching(s => ({ ...s, [side]: true }))
      try {
        const results = await api.searchOrgs(q)
        setScTeamResults(r => ({ ...r, [side]: results || [] }))
      } catch { setScTeamResults(r => ({ ...r, [side]: [] })) }
      finally { setScTeamSearching(s => ({ ...s, [side]: false })) }
    }, 350)
  }, [])

  // Best logo URL for a searched club: prefer a matching BetterStats org's
  // (same-origin, so background removal can fetch it), else the CA CDN logo.
  //
  // Only a club that really HAS a crest on file supplies one (the old version built
  // our image URL for any matching club, so a club with no crest on file returned a
  // 404 and the post fell back to a monogram). The id is the match; a name is only a
  // guess and counts when it names exactly one club. The stored URL carries its own
  // ?v= cache-buster, which the old hand-built URL threw away (a wrong crest was then
  // cached for a week).
  const resolveClubLogo = useCallback(async (org) => {
    let logoUrl = org.logoURL || org.logo_url || null
    try {
      const bsOrgs = await api.listOrgs()
      const wantId = String(org.id || org.organisationGuid || '').toLowerCase()
      let matched = wantId ? bsOrgs.find(o => String(o.id).toLowerCase() === wantId) : null
      if (!matched && org.name) {
        const same = bsOrgs.filter(o => (o.name || '').trim().toLowerCase() === org.name.trim().toLowerCase())
        if (same.length === 1) matched = same[0]
      }
      // An archived club's stored crest is an old upload, so Cricket Australia's own is used.
      if (matched?.logo_url && !matched.archived_at) logoUrl = matched.logo_url
    } catch { /* fall back to CA logo */ }
    return logoUrl
  }, [])

  // The crest Cricket Australia itself holds for a searched club, kept beside ours so a
  // wrong stored crest can be swapped for the official one with one click.
  const officialCrest = (org) => org?.logoURL || org?.logoUrl || null

  const selectScTeam = useCallback(async (side, org) => {
    const logoUrl = await resolveClubLogo(org)
    const name = (org.name || org.shortName || '').toUpperCase()
    const short = (org.shortName || deriveShort(name || 'OPP')).toUpperCase().slice(0, 4)
    patchScTeam(side, { name, short, monogram: short.slice(0, 3), logo: logoUrl })
    setScTeamSearch(s => ({ ...s, [side]: '' }))
    setScTeamResults(r => ({ ...r, [side]: [] }))
  }, [resolveClubLogo])

  // Opponent search
  const handleOppSearch = useCallback(async (q) => {
    setOppSearch(q)
    clearTimeout(oppSearchTimeout.current)
    if (!q.trim()) { setOppResults([]); return }
    oppSearchTimeout.current = setTimeout(async () => {
      setOppSearching(true)
      try {
        const results = await api.searchOrgs(q)
        setOppResults(results || [])
      } catch { setOppResults([]) }
      finally { setOppSearching(false) }
    }, 350)
  }, [])

  const selectOpponent = useCallback(async (org) => {
    const logoUrl = await resolveClubLogo(org)
    const official = officialCrest(org)
    patchOpp({
      name: org.name || org.shortName || '',
      short: org.shortName || deriveShort(org.name || 'OPP'),
      logo: logoUrl,
      logoAlt: official && official !== logoUrl ? official : null,
    })
    setOppSearch('')
    setOppResults([])
  }, [resolveClubLogo])

  // Roundup row opponent pick: fill name + mono immediately, then pull the
  // club's logo (shown as-is in the circular badge spot).
  const pickRowOpp = useCallback(async (kind, idx, org) => {
    const setter = kind === 'fx' ? setFixtures : setResults
    const name = (cleanClubName(org.name) || org.name || org.shortName || '').toUpperCase()
    const mono = (org.shortName || deriveShort(org.name || 'OPP')).toUpperCase().slice(0, 3)
    setter(rows => rows.map((r, j) => j === idx ? { ...r, opp: name, oppMono: mono, oppLogoLoading: true } : r))
    const logo = await resolveClubLogo(org)
    const official = officialCrest(org)
    setter(rows => rows.map((r, j) => j === idx ? { ...r, oppLogo: logo, oppLogoAlt: official && official !== logo ? official : null, oppLogoLoading: false } : r))
  }, [resolveClubLogo])

  const handleHeroFile = useCallback((e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setEditor({ key: 'hero', source: file })
  }, [])

  // Player management
  const addPlayer = useCallback(p => {
    if (selectedPlayers.find(sp => sp.player.id === p.id)) return
    const role = IS_AFL
      ? ((p.skill_positions || [])[0] || '')
      : socialRole(p)
    setSelectedPlayers(prev => [...prev, { player: p, role, captain: false, viceCaptain: false, keeper: false }])
  }, [selectedPlayers])

  // A player typed in by hand is a real record now: it joins the roster the
  // designer searches and goes into the lineup in the same step.
  const onManualPlayer = (p, note, { existing } = {}) => {
    if (!existing) setAllPlayers((prev) => [...prev, p])
    else if (p.photo_url) setAllPlayers((prev) => prev.map((x) => (String(x.id) === String(p.id) ? { ...x, photo_url: p.photo_url } : x)))
    addPlayer(p)
    setManualPlayerOpen(false)
    flashNote({ text: note, tool: 'content' })
  }

  const removePlayer = useCallback(idx => setSelectedPlayers(prev => prev.filter((_, i) => i !== idx)), [])

  const updatePlayer = useCallback((idx, patch) => {
    setSelectedPlayers(prev => {
      const next = [...prev]
      if (patch.captain === true) next.forEach((p, i) => { if (i !== idx) p.captain = false })
      if (patch.viceCaptain === true) next.forEach((p, i) => { if (i !== idx) p.viceCaptain = false })
      if (patch.keeper === true) next.forEach((p, i) => { if (i !== idx) p.keeper = false })
      next[idx] = { ...next[idx], ...patch }
      return next
    })
  }, [])

  // A to Z by first name for a team announcement, with a way back. The order
  // the lineup was in is kept (ids only) until it is restored, so the sort is
  // never a one-way trip. Players added or removed in between are handled: the
  // restore orders whoever is still listed by the saved order, new ones last.
  const [alphaFrom, setAlphaFrom] = useState(null)
  const sortPlayersAlpha = () => {
    setAlphaFrom(selectedPlayers.map(sp => String(sp.player.id)))
    setSelectedPlayers(sortByFirstName(selectedPlayers, sp => sp.player.display_name || sp.player.name))
  }
  const restorePlayerOrder = useCallback(() => {
    setSelectedPlayers(prev => {
      const rank = new Map((alphaFrom || []).map((id, i) => [id, i]))
      const at = sp => (rank.has(String(sp.player.id)) ? rank.get(String(sp.player.id)) : Infinity)
      return prev.map((sp, i) => ({ sp, i })).sort((a, b) => (at(a.sp) - at(b.sp)) || (a.i - b.i) || 0).map(x => x.sp)
    })
    setAlphaFrom(null)
  }, [alphaFrom])
  useEffect(() => { if (selectedPlayers.length === 0) setAlphaFrom(null) }, [selectedPlayers.length])

  const movePlayer = useCallback((idx, dir) => {
    setSelectedPlayers(prev => {
      const next = [...prev]
      const swap = idx + dir
      if (swap < 0 || swap >= next.length) return prev
      ;[next[idx], next[swap]] = [next[swap], next[idx]]
      return next
    })
  }, [])

  // Export to PNG via the shared BetterSocials pipeline (modern-screenshot,
  // with Google Fonts embedded so the display face survives the capture). The
  // render target is already mounted off-screen at full W×H.
  const handleExport = async () => {
    if (watchBlock) { setExportError(watchBlock); return }
    setExporting(true)
    setExportError(null)
    try {
      // W/H come from the one place the canvas size is decided (see "Preview
      // renderer" below) — a second copy of that formula here is how the
      // downloaded PNG starts coming out a different shape from the preview.
      const stamp = Date.now()
      // A Blank-tab carousel exports every page as its own PNG (slideN).
      const roundCount = roundPage ? roundPage.count : 1
      if (tmpl.kind === 'blank' && pages.count > 1) {
        for (let i = 0; i < pages.count; i++) {
          const node = pageRefs.current[i]
          if (!node) continue
          await exportNodeToPng(node, { width: W, height: H, fileName: `betterstats-carousel-${stamp}-slide${i + 1}.png` })
        }
      } else if (roundCount > 1) {
        // A fixtures/results roundup spread across pages exports each derived
        // page as its own PNG (slideN), same as the blank carousel.
        for (let i = 0; i < roundCount; i++) {
          const node = roundPageRefs.current[i]
          if (!node) continue
          await exportNodeToPng(node, { width: W, height: H, fileName: `betterstats-${templateId.toLowerCase()}-${stamp}-slide${i + 1}.png` })
        }
      } else if (seasonPagesOn) {
        // The Mid Season Review carousel: each slide in the deck as its own PNG, in order.
        for (let i = 0; i < seasonDeck.length; i++) {
          const node = seasonPageRefs.current[i]
          if (!node) continue
          await exportNodeToPng(node, { width: W, height: H, fileName: `betterstats-mid-season-${stamp}-slide${i + 1}.png` })
        }
      } else if (scSplitOn) {
        // Scorecard split into 2 square posts — one team per slide.
        for (let i = 0; i < 2; i++) {
          const node = scSplitPageRefs.current[i]
          if (!node) continue
          await exportNodeToPng(node, { width: W, height: H, fileName: `betterstats-${templateId.toLowerCase()}-${stamp}-slide${i + 1}.png` })
        }
      } else {
        if (!renderRef.current) return
        await exportNodeToPng(renderRef.current, { width: W, height: H, fileName: `betterstats-${templateId.toLowerCase()}-${stamp}.png` })
      }
    } catch (e) {
      setExportError(e.message || 'Export failed')
    } finally {
      setExporting(false)
    }
  }

  // Save the current render straight into Club Room Mode's media pool, so it
  // can rotate as a "Recent social posts" slide on the club TV loop — no
  // download, no re-upload round trip. Scoped to a single render (not the
  // Blank-tab multi-slide carousel) to keep this additive and low-risk.
  const handleSaveToClubRoom = async () => {
    if (!renderRef.current) return
    if (watchBlock) { setExportError(watchBlock); return }
    setSavingToClubRoom(true)
    setExportError(null)
    setClubRoomSaved(false)
    try {
      // Same shared W/H as the export and the preview.
      const blob = await exportNodeToPng(renderRef.current, { width: W, height: H, download: false })
      await api.clubRoomSaveSocialExport(blob, tmpl.label || templateId)
      setClubRoomSaved(true)
      // Say where it went. This button saves a finished PICTURE into the TV
      // slideshow — it is not "save this design", which is SAVE AS TEMPLATE —
      // and a bare "✓ SAVED" is what makes the two read as the same thing.
      setSavedNote({ text: 'Picture added to Club Room Mode', to: '/admin/club-room', linkText: 'Open Club Room' })
      setTimeout(() => { setClubRoomSaved(false); setSavedNote(null) }, 8000)
    } catch (e) {
      setExportError(e.message || 'Could not save to Club Room')
    } finally {
      setSavingToClubRoom(false)
    }
  }

  // ─── Derived values ─────────────────────────────────────────────────────────

  const activeTab = TAB_MAP[templateId] || 'lineup'
  // Ladder & Leaders data: read when the post type is first opened.
  const loadLadders = () => {
    setLadders('loading')
    api.bsTeamLadders()
      .then((d) => {
        setLadders(d && Array.isArray(d.teams) ? d : { teams: [] })
        const first = (d?.teams || []).find((t) => t.available) || (d?.teams || [])[0]
        if (first) setStandingsPick((cur) => (cur.teamKey ? cur : { ...cur, teamKey: first.team_id }))
      })
      .catch(() => setLadders('error'))
  }
  useEffect(() => {
    if (activeTab !== 'standings' || !settings || IS_AFL || settings.workspace_kind === 'association') return
    if (ladders === null) loadLadders()
    if (clubSeasons === null) {
      setClubSeasons([])
      api.adminListSeasons().then((list) => {
        const ss = Array.isArray(list) ? list : []
        setClubSeasons(ss)
        const newest = [...ss].sort((a, b) => (Number(b.year) || 0) - (Number(a.year) || 0))[0]
        setStandingsPick((cur) => (cur.leaderSeason === null ? { ...cur, leaderSeason: newest ? newest.id : '' } : cur))
      }).catch(() => setStandingsPick((cur) => (cur.leaderSeason === null ? { ...cur, leaderSeason: '' } : cur)))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, settings])
  // Which opponent and grade the past results are for: the ladder pick on Head
  // to Head, the post's own opponent everywhere else.
  const pastOpp = templateId === 'DL22' ? (standingsPick.opp || '') : (opponent.name || '')
  const pastGrade = !pastOpts.gradeOnly ? ''
    : templateId === 'DL22' ? ((ladders && Array.isArray(ladders.teams) ? ladders.teams.find((t) => t.team_id === standingsPick.teamKey) : null)?.grade_name || '')
      : (activeTab === 'result' && result.grade) ? result.grade : (match.competition && match.competition !== 'COMPETITION' ? match.competition : '')
  // Any layout with a Past results block asks too (a built-in one, the Blank
  // canvas or an imported template).
  const hasPastBlock = canvas.items.some(isPastBlock) || overlay.items.some(isPastBlock)
  const pastKey = (PAST_TEMPLATES.includes(templateId) || hasPastBlock) && pastOpts.on && !IS_AFL && settings && settings.workspace_kind !== 'association' && pastOpp.trim()
    ? `${pastOpp.trim().toLowerCase()}|${pastGrade.toLowerCase()}` : ''
  useEffect(() => {
    if (!pastKey || pastRec.key === pastKey) return undefined
    let live = true
    // Typing an opponent name fires a change per key; ask once it settles.
    const t = setTimeout(() => {
      setPastRec({ key: pastKey, status: 'loading', data: null })
      api.getSocialHeadToHead(pastOpp.trim(), pastGrade)
        .then((d) => { if (live) setPastRec({ key: pastKey, status: 'ok', data: d || null }) })
        .catch(() => { if (live) setPastRec({ key: pastKey, status: 'error', data: null }) })
    }, 450)
    return () => { live = false; clearTimeout(t) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pastKey])
  const pastData = pastKey && pastRec.key === pastKey && pastRec.status === 'ok' ? pastRec.data : null
  // Roundups: one ask for every row's opponent (the full round, not one page),
  // answered by row key. A row naming two other clubs (a workspace) has none.
  const roundRowsAll = templateId && PAST_ROUND_TEMPLATES.includes(templateId) ? (TAB_MAP[templateId] === 'fixtures' ? fixtures : TAB_MAP[templateId] === 'results' ? results : []) : []
  const roundPastItems = (() => {
    if (roundChips === 'off' || IS_AFL || !settings || settings.workspace_kind === 'association') return []
    const seen = new Map()
    for (const r of roundRowsAll || []) {
      if (!r || r.neutral) continue
      const name = String(r.oppClub || r.opp || '').trim()
      const grade = String(r.grade || '').trim()
      // Both need the row's grade: the chips are one team's, never the whole club's.
      if (!grade || (roundChips === 'h2h' && !name)) continue
      const k = rowPastKey(r, roundChips)
      if (!seen.has(k)) {
        seen.set(k, roundChips === 'form'
          ? { key: k, grade, on: r.day || '', opponent: name, outcome: r.outcome === 'W' || r.outcome === 'L' ? r.outcome : '' }
          : { key: k, opponent: name, grade })
      }
    }
    return [...seen.values()].slice(0, 40)
  })()
  const roundPastSig = roundPastItems.length ? `${roundChips}\n${roundPastItems.map((x) => x.key).join('\n')}` : ''
  const [roundPast, setRoundPast] = useState({ sig: '', status: 'idle', map: {} })
  useEffect(() => {
    if (!roundPastSig || roundPast.sig === roundPastSig) return undefined
    let live = true
    const t = setTimeout(() => {
      setRoundPast({ sig: roundPastSig, status: 'loading', map: {} })
      const kind = roundChips
      ;(kind === 'form' ? api.getSocialRecentFormBatch(roundPastItems) : api.getSocialHeadToHeadBatch(roundPastItems))
        .then((d) => {
          const res = (d && d.results) || []
          const map = {}
          roundPastItems.forEach((it, i) => { if (res[i]) map[it.key] = { ...res[i], kind } })
          if (live) setRoundPast({ sig: roundPastSig, status: 'ok', map })
        })
        .catch(() => { if (live) setRoundPast({ sig: roundPastSig, status: 'error', map: {} }) })
    }, 300)
    return () => { live = false; clearTimeout(t) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [roundPastSig])
  const roundPastMap = roundPastSig && roundPast.sig === roundPastSig && roundPast.status === 'ok' ? roundPast.map : null
  const withRowPast = (rows) => (roundPastMap && roundChips !== 'off' ? (rows || []).map((r) => (r && !r.neutral && roundPastMap[rowPastKey(r, roundChips)] ? { ...r, past: roundPastMap[rowPastKey(r, roundChips)] } : r)) : rows)
  const leaderKey = activeTab === 'standings' && settings?.id && standingsPick.leaderSeason !== null
    ? `${standingsPick.leaderKind}|${standingsPick.leaderSeason}|${standingsPick.leaderGrade}` : ''
  useEffect(() => {
    if (!leaderKey || leaderRows.key === leaderKey) return
    let live = true
    setLeaderRows({ key: leaderKey, status: 'loading', rows: [] })
    const opts = { seasonId: standingsPick.leaderSeason || undefined, gradeId: standingsPick.leaderGrade || undefined, limit: 10 }
    const call = standingsPick.leaderKind === 'bowling' ? api.bowlingLeaderboard(settings.id, { ...opts, minWickets: 1, minOvers: 0 })
      : standingsPick.leaderKind === 'fielding' ? api.fieldingLeaderboard(settings.id, opts)
        : api.battingLeaderboard(settings.id, { ...opts, minRuns: 1 })
    call.then((rows) => { if (live) setLeaderRows({ key: leaderKey, status: 'ok', rows: Array.isArray(rows) ? rows : [] }) })
      .catch(() => { if (live) setLeaderRows({ key: leaderKey, status: 'error', rows: [] }) })
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [leaderKey])
  const switchTab = (tabKey) => {
    setTemplateId(TAB_FIRST[tabKey] || LINEUP_DEFAULT); setCustomEdit(false)
    // Open the data step the first time you land on a data-driven type; leave it
    // if you move to a type that has nothing to import.
    if (DATA_TABS.includes(tabKey)) {
      if (!sourceSeen.current.has(tabKey)) { setTool('source'); sourceSeen.current.add(tabKey) }
    } else {
      setTool((t) => (t === 'source' ? 'content' : t))
    }
  }
  const selectTemplate = (id) => { setTemplateId(id); setCustomEdit(false) }

  // Load BetterSelect fixtures the first time the lineup data step is opened.
  useEffect(() => {
    if (tool === 'source' && activeTab === 'lineup' && sourceFixtures === null && !IS_AFL && settings && !isAssoc) {
      api.bsSelectionOverview().then((d) => setSourceFixtures(d.fixtures || [])).catch(() => setSourceFixtures([]))
    }
  }, [tool, activeTab, sourceFixtures, settings, isAssoc])
  // Load Play.Cricket-published team lists (upcoming, falling back to recent)
  // the same way — a second, independent source for the same lineup step.
  useEffect(() => {
    if (tool === 'source' && activeTab === 'lineup' && pcFixtures === null && settings?.id && !isAssoc) {
      api.getOrgLineups(settings.id, { mode: 'upcoming', limit: 20 }).then((d) => setPcFixtures(d.matches || [])).catch(() => setPcFixtures([]))
    }
  }, [tool, activeTab, pcFixtures, settings, isAssoc])
  // Default to whichever source actually has something to pick, once both have
  // loaded — an admin who hasn't manually chosen a source shouldn't land on an
  // empty "No saved teams yet" BetterSelect card when Play.Cricket has one.
  useEffect(() => {
    if (lineupSourceTouched.current) return
    if (Array.isArray(sourceFixtures) && sourceFixtures.length === 0 && Array.isArray(pcFixtures) && pcFixtures.length > 0) {
      setLineupSourceKind('playcricket')
    }
  }, [sourceFixtures, pcFixtures])
  // The imported-template layout is offered only once there is one (it is its blocks, so an empty one is a blank post).
  // Starred layouts first, in the order the club starred them, then the rest as listed.
  const tabTemplates = (() => {
    const list = TEMPLATES.filter(t => TAB_MAP[t.id] === activeTab && (!isCustomLayout(t.id) || templateId === t.id))
    const rank = (id) => { const i = favLayouts.indexOf(id); return i < 0 ? Infinity : i }
    return list.map((t, i) => ({ t, i })).sort((a, b) => (rank(a.t.id) - rank(b.t.id)) || (a.i - b.i)).map((x) => x.t)
  })()
  const favCount = tabTemplates.filter((t) => favLayouts.includes(t.id)).length
  const displayFont = (fontKey === 'club_font' && clubFont)
    ? clubFont
    : (DISPLAY_FONTS.find(f => f.key === fontKey) || DISPLAY_FONTS[0])

  const namesFont = NAMES_FONTS.find((f) => f.key === namesFontKey) || null
  const team = settings ? {
    name: (shortClubNames ? shortClubName(settings.name || 'CLUB') : (settings.name || 'CLUB')).toUpperCase(),
    fullName: shortClubNames ? shortClubName(settings.name || 'Club') : (settings.name || 'Club'),
    short: deriveShort(settings.name || 'Club'),
    monogram: deriveShort(settings.name || 'Club').slice(0, 2),
    // Football: a club's crest is usually PlayHQ's own URL (no bytes held), and
    // an upload is stored API-relative, so resolve what is stored rather than
    // assuming the images endpoint has something to serve.
    logo: settings.logo_url
      ? (IS_AFL ? footballAsset(settings.logo_url) : `${BASE_URL}/images/organisations/${settings.id}/logo`)
      : null,
  } : { name: 'CLUB', fullName: 'Club', short: 'CLB', monogram: 'CL', logo: null }
  // A workspace featuring one side of a match (Lineup, Player of the Match, Final
  // Score) prints that side's name and crest; every other post is the workspace's.
  const featuredSide = isAssoc && compTeam && ['lineup', 'motm', 'result'].includes(activeTab) ? compTeam : null
  // The post's own crest before a featured side takes the team's place: the
  // background watermark stays the association's on every post, and the
  // featured club's crest is the one the layout draws (in a lineup, where a hero
  // photo would go, until a hero image is uploaded).
  const brandLogo = team.logo
  if (featuredSide) {
    const nm = featuredSide.name || team.name
    Object.assign(team, {
      name: nm.toUpperCase(), fullName: nm, short: deriveShort(nm),
      monogram: featuredSide.monogram || deriveShort(nm).slice(0, 2), logo: featuredSide.logo || null,
    })
  }

  const oppData = {
    name: (shortClubNames ? shortClubName(opponent.name) : opponent.name).toUpperCase() || 'OPPONENT',
    fullName: (shortClubNames ? shortClubName(opponent.name) : opponent.name) || 'Opponent',
    short: opponent.short || deriveShort(opponent.name || 'OPP'),
    monogram: opponent.monogram || deriveShort(opponent.name || 'OPP').slice(0, 2),
    logo: opponent.logo || null,
  }

  // A saved design carries its own primary/secondary/accent/ink, so it resolves
  // as a palette in its own right; the trailing club fallback guarantees this is
  // never undefined even if a design's paired palette got out of sync (which
  // used to crash the whole editor with "reading 'primary'").
  const activePalette = paletteKey === 'club'
    ? orgToPalette(settings)
    : paletteKey === 'custom'
      ? { name: 'Custom', primary: customBg, secondary: customBg + 'cc', accent: customAccent, ink: '#ffffff' }
      : (savedPalettes.find(p => p.key === paletteKey)
         || savedDesigns.find(d => d.key === paletteKey)
         || PALETTES[paletteKey]
         || orgToPalette(settings))

  const themedPalette = applyRoleTweaks(applyTheme(activePalette, darkMode), roleTweaks)

  const nameFormat = settings?.player_name_format || 'last_first'
  const tmpl = TEMPLATES.find(t => t.id === templateId) || TEMPLATES[0]
  // The Content panel the open layout shares with its type's built-in layouts (an imported toss uses the toss panel).
  const panelId = CUSTOM_PANEL_ALIAS[templateId] || DESIGN_ALIAS[templateId] || templateId
  const isScorecard = !!(tmpl.isScorecard)
  const TemplateComponent = tmpl.component
  // Scorecard split into 2 square Instagram posts (batted-first team, then
  // the chasing team) instead of 1 wide 1920×1080 canvas.
  const scSplitOn = isScorecard && scSplit

  // Which freeform layer is being edited, and whether the freeform tools show.
  // Blank tab → the standalone canvas; Custom Edit on a real template → overlay.
  const isBlankTab = tmpl.kind === 'blank'
  const showBlankTools = isBlankTab || customOn
  // Fixtures/results roundups can spread across derived carousel pages: same
  // template, each page rendering its even slice of the rows (chunkEven).
  const isRoundTab = tmpl.kind === 'fixtures' || tmpl.kind === 'results'
  // A BetterAssociation weekend across grades is one slide per grade (each row
  // carries its `slide`); a club roundup spreads its rows evenly as before.
  const assocSlides = isAssoc && isRoundTab ? gradeSlides(tmpl.kind === 'fixtures' ? fixtures : results) : null
  const roundPage = !isRoundTab ? null
    : assocSlides ? { count: assocSlides.length, idx: Math.min(roundPages[tmpl.kind].idx, assocSlides.length - 1) }
      : roundPages[tmpl.kind]
  const roundPagesOn = !!(roundPage && roundPage.count > 1)
  // Mid Season Review: one reading for every slide; the carousel is the deck's slides in order.
  const seasonData = activeTab === 'season' ? seasonPost(seasonRv.data, seasonRv.notes, { rows: seasonRv.rows }) : null
  const seasonDeck = activeTab === 'season' ? (seasonRv.deck || []).filter(k => seasonSlideByKey(k)) : []
  const seasonPagesOn = activeTab === 'season' && seasonRv.carousel && seasonDeck.length > 1
  const seasonIdx = Math.max(0, Math.min(seasonDeck.length - 1, seasonRv.idx))
  const pageRows = (rows) => (assocSlides ? assocSlides[roundPage.idx].rows : chunkEven(rows, roundPage.count)[roundPage.idx] || [])
  const slideMeta = (meta, slide) => (slide ? { ...meta, comp: slide.comp, round: slide.round || meta.round } : meta)
  // The layer the rail panels + inspector edit: the standalone canvas on the
  // Blank tab, else the overlay that floats on top of a real template. (Adding
  // a block to a real template turns Custom Edit on so the overlay shows.)
  const layer = isBlankTab ? canvas : overlay
  const history = isBlankTab ? canvasHistory : overlayHistory

  // Snapshot the current layer BEFORE a mutation so undo restores it. A burst of
  // the same label within 400ms coalesces into one snapshot (slider drags).
  const record = (label) => {
    const t = Date.now()
    if (label === lastRec.current.label && t - lastRec.current.t < 400) { lastRec.current.t = t; return }
    lastRec.current = { label, t }
    history.commit(label)
  }
  // History-aware wrappers around the layer mutators the inspector/panels drive.
  const hUpdate = (id, patch) => { record('Edit block'); layer.patchMany(releaseSponsorAuto(layer.items, { [id]: patch })) }
  const hDuplicate = (id) => { record('Duplicate'); layer.duplicate(id) }
  const hRemove = (id) => {
    // Every post carries a sponsor, so taking the last sponsor grid off one asks
    // first. Saying yes also stops the editor putting it back on this post.
    const it = layer.items.find((x) => x.id === id)
    if (it && it.type === 'sponsors' && layer.items.filter((x) => x.type === 'sponsors').length === 1) {
      if (!window.confirm('Every post carries a sponsor. Take the sponsors off this one anyway?')) return
      sponsorDismissed.current[sponsorKey] = true
    }
    record('Delete'); layer.remove(id)
  }
  const hAlign = (mode) => { record('Align'); layer.align(mode) }

  // Added blocks are drawn INSIDE the layout root, interleaved among the
  // layout's own elements by the one stack order. So there is no separate
  // behind/front pair of layers any more, and no see-through wrapper: the
  // root's background is the floor and everything above it is a layer.
  //
  // Declared up here with the rest of the layer state, not down beside the
  // render — `layerStack` reads it, and a const declared below its own reader
  // is a temporal-dead-zone crash the first time the panel draws.
  const overlayOn = customOn && !isBlankTab
  // The post's sponsor grid is part of the post, not of Custom Edit, so it draws
  // (and exports) with Custom Edit off. Every other block waits for Custom Edit.
  // The past results strip is part of the post the same way (its Content switch places it).
  const overlayItems = overlayOn ? overlay.items : overlay.items.filter((it) => it.type === 'sponsors' || isPastBlock(it))

  // ONE STACK, whichever surface is being edited. On a built-in layout it holds
  // the layout's own elements and the added blocks together, ordered by
  // `tlayers`; on the Blank Canvas there is no layout, so it is the blocks in
  // their own array order. The panel is handed the stack and calls back with
  // ids, so it never has to know which of the two it is looking at.
  const layerStack = isBlankTab
    ? canvas.items.map((it) => ({ id: it.id, kind: 'block', item: it }))
    : tlayers.stack(overlayItems)
  const stackIds = layerStack.map((l) => l.id)
  const hStep = (id, dir) => {
    record('Reorder')
    if (isBlankTab) canvas.reorder(id, dir)
    else tlayers.step(stackIds, id, dir)
  }
  const hMoveBefore = (a, b) => {
    record('Reorder')
    if (isBlankTab) canvas.moveBefore(a, b)
    else tlayers.move(stackIds, a, b)
  }
  const hSendTo = (id, where) => {
    record(where === 'back' ? 'Send to back' : 'Bring to front')
    if (isBlankTab) canvas.reorder(id, where)
    else tlayers.send(stackIds, id, where)
  }
  const hToggleHidden = (id) => { record('Show/hide element'); tlayers.toggleHidden(id) }

  // Effects panel actions that put one block directly behind another. On the
  // Blank tab the array order is the stack; on a built-in layout the stack is
  // held by `tlayers`, and a block added this render is not in `stackIds` yet,
  // so the move waits for the next render (pendingMoves) and runs once it is.
  const pendingMoves = useRef([])
  // Match Day V paints the opposition's half in their colour, read off their crest.
  const awayLogo = templateId === 'DL1' ? (opponent.logo || null) : null
  useEffect(() => {
    if (!awayLogo || awayCrest.logo === awayLogo) return undefined
    let live = true
    crestColour(awayLogo).then((hex) => { if (live) setAwayCrest({ logo: awayLogo, hex }) })
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [awayLogo])
  // A strip placed by v9.160.0 on Toss or Result · Classic sat on the layout's
  // own content. One still exactly where that version put it (nobody has moved
  // it) goes to the layout's spot now; a strip the club dragged stays put.
  useEffect(() => {
    const spots = PAST_BLOCK_SPOTS[templateId]
    if (!spots) return
    const sz = postSizeOf(postSize)
    const w = sz.w, h = sz.h
    const spot = spots[shapeOf(w, h)]
    const slot = sponsorSlotFor(templateId, w, h, 1)
    const oldY = Math.max(20, Math.round(slot && slot.y > h * 0.5 ? slot.y - 64 - 18 : h - 64 - 96))
    const patch = {}
    overlay.items.forEach((it) => {
      if (isPastBlock(it) && it.x === 60 && it.y === oldY && it.w === w - 120 && (it.h || 64) === 64 && !it.rotation
        && !(it.y === spot.y && (it.h || 64) === (spot.h || 64))) patch[it.id] = { y: spot.y, h: spot.h || 64 }
    })
    if (Object.keys(patch).length) overlay.patchMany(patch)
    // overlay.patchMany is a fresh function each render; the items are what matter
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [templateId, postSize, overlay.items])
  useEffect(() => {
    if (!pendingMoves.current.length) return
    const [a, b] = pendingMoves.current[0]
    if (!stackIds.includes(a) || !stackIds.includes(b)) return
    pendingMoves.current.shift()
    if (isBlankTab) canvas.moveBefore(a, b)
    else tlayers.move(stackIds, a, b)
  })
  const isPictureBlock = (it) => it && !it.design && (it.type === 'image' || (it.type === 'data' && it.kind === 'playerphoto'))
  const hGhost = (id) => {
    const it = layer.items.find((x) => x.id === id)
    if (!it) return
    record('Add faded copy')
    const k = 1.5
    const fx = { ...(it.fx || {}), outline: null, glow: null, shadow: null, trail: null }
    if (!fx.tone || fx.tone === 'none') fx.tone = 'mono'
    const nid = layer.insertCopy(id, {
      x: Math.round(it.x - (it.w * (k - 1)) / 2), y: Math.round(it.y - (it.h * (k - 1)) / 2),
      w: Math.round(it.w * k), h: Math.round(it.h * k),
      opacity: 0.22, mask: null, popOut: 0, frameFill: null, frameStroke: null, crop: null, fx, locked: false,
    })
    if (nid && !isBlankTab) pendingMoves.current.push([nid, id])
  }
  // The topmost picture a text block overlaps: the one it goes under.
  const pictureUnder = (textId) => {
    const t = layer.items.find((x) => x.id === textId)
    if (!t) return null
    const a = itemBBox(t)
    const hit = layerStack.filter((l) => l.kind === 'block' && isPictureBlock(l.item) && (() => {
      const b = itemBBox(l.item)
      return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
    })())
    return hit.length ? hit[hit.length - 1].id : null
  }
  const hTextBehind = (textId) => {
    const pid = pictureUnder(textId)
    if (!pid) return
    hMoveBefore(textId, pid)
  }

  // Keyboard: delete removes the selection; ⌘/Ctrl-Z undo, ⇧⌘Z redo. Ignored
  // while typing in a field.
  useEffect(() => {
    const onKey = (e) => {
      const tag = (e.target?.tagName || '').toLowerCase()
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || e.target?.isContentEditable) return
      const meta = e.metaKey || e.ctrlKey
      if (meta && (e.key === 'z' || e.key === 'Z')) {
        e.preventDefault()
        if (e.shiftKey) history.redo(); else history.undo()
      } else if ((e.key === 'Delete' || e.key === 'Backspace') && layer.selIds.length) {
        e.preventDefault()
        layer.selIds.slice().forEach((id) => hRemove(id))
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [history, layer])

  // A template switch starts a fresh undo history (the old snapshots belong to a
  // different layout).
  useEffect(() => { canvasHistory.clear(); overlayHistory.clear() }, [templateId]) // eslint-disable-line react-hooks/exhaustive-deps

  // Light-surface event layouts (Ticket, Gazette, Sticker, Swiss, Polaroid) want
  // a paper/ink pair rather than the dark-mode palette; eventPaletteFor is a
  // no-op for everything else, so the render path stays unchanged otherwise.
  const renderPalette = tmpl.kind === 'event' ? eventPaletteFor(tmpl.surface, themedPalette) : themedPalette

  // bgColors[bgStyle] is a *partial* override merged over the palette's own
  // derived defaults, so switching palette still updates an uncustomised
  // background instead of freezing it at whatever it looked like when picked
  // — and, just as importantly, so switching TEMPLATE doesn't perturb it:
  // only ever store the keys the user actually touched (see the colour
  // picker onChange below), never a full baked-in snapshot.
  // The gradient variant's "to" colour defaults to the club's actual second
  // brand colour (accent2) rather than a hue-rotation of the primary accent —
  // a real second colour, since this is a user-facing "pick two colours"
  // control, not a decorative fill. Still fully overridable per-style below.
  const bgStyleDefaults = bgStyle === 'gradient-custom'
    ? { ...paletteToBgColors(renderPalette), tertiary: orgAccent2(settings) }
    : paletteToBgColors(renderPalette)
  const bgColorsMerged = bgStyle !== 'none' ? { ...bgStyleDefaults, ...(bgColors[bgStyle] || {}) } : null
  const bgActive = bgStyle !== 'none'
  const bgResolvedColors = bgActive ? bgColorsMerged : null
  // Extra background-layer props shared by every SocialBackground render site
  // below — a custom uploaded photo (replaces the procedural variant), a big
  // typed background word/number, and a low-opacity crest watermark. All
  // compose with any bgStyle, so they're computed once here rather than per
  // call site.
  const bgExtraProps = {
    imageUrl: bgStyle === 'custom-image' ? bgCustomUrl : undefined,
    bigText: bgBigText || undefined,
    bigTextOpacity: bgBigTextOpacity,
    logoUrl: bgLogoOn ? brandLogo : undefined,
    logoOpacity: bgLogoOpacity,
    linesStrength: bgFinish.lines,
  }
  // The template's own opaque canvas fill is given an alpha channel so the
  // SocialBackground sitting behind it (same coordinate space, lower in the
  // DOM) shows through — the templates' hardcoded `background: palette.primary`
  // fills can't be touched individually (~40 of them), so this is done by
  // feeding them a translucent palette instead.
  const templatePalette = bgActive ? { ...renderPalette, primary: withAlpha(renderPalette.primary, DEFAULT_VEIL) } : renderPalette
  // The veil and the layout's own texture over the background (postLook.js).
  const ownPhotoBg = bgStyle === 'custom-image'
  // The Club Colour grounds are the look: no veil and no layout texture over them unless asked.
  const cleanBg = CLEAN_BACKGROUNDS.has(bgStyle)
  const bgTintEff = bgTint ?? (ownPhotoBg || cleanBg ? 0 : 0.6)
  const bgTextureEff = bgTexture ?? !(ownPhotoBg || cleanBg)
  // One strength per texture: the club's pick, else on or off with the switch above.
  const finishEff = {
    dots: bgFinish.dots ?? (bgTextureEff ? 1 : 0),
    stripes: bgFinish.stripes ?? (bgTextureEff ? 1 : 0),
    grain: bgFinish.grain ?? (bgTextureEff ? 1 : 0),
    lines: bgFinish.lines ?? 1,
  }
  // The layout's own art (slanted slabs, big faint marks) goes with the last of
  // the three textures, as it went with the one switch before.
  const layoutArtOn = finishEff.dots > 0 || finishEff.stripes > 0 || finishEff.grain > 0
  // Which side of the scorecard is the opposition (the one that is not this club).
  const scOppSide = (() => {
    const tokens = clubTokens(settings?.name)
    const ours = (side) => tokens.length > 0 && tokens.some((t) => (scorecardMatch[side]?.name || '').toLowerCase().includes(t))
    return ours('home') ? 'away' : ours('away') ? 'home' : 'away'
  })()
  // The page for `side` in that team's own colours, or null to leave the club's look.
  const scPagePalette = (side) => (scOppColours && side === scOppSide ? paletteFromColour(scorecardMatch[side]?.color, templatePalette) : null)
  const postLook = bgActive
    ? { veil: alphaHex(bgTintEff), texture: layoutArtOn, dots: finishEff.dots, stripes: finishEff.stripes, grain: finishEff.grain }
    : { veil: null, texture: true }
  const openParts = partsFor(templateId) ? cleanParts(templateId, layoutParts[partsKey(templateId)]) : null

  const filteredPlayers = allPlayers.filter(p => {
    if (!playerSearch) return true
    const q = playerSearch.toLowerCase()
    return (p.display_name || p.name || '').toLowerCase().includes(q)
  })

  // Template-specific extra props
  const extraProps = {}
  if (templateId === 'T7') {
    const milestonePlayer = selectedPlayers[milestone.playerIdx]
    extraProps.milestone = {
      value: milestone.value || '200',
      unit: milestone.unit || 'GAMES',
      reason: milestone.reason || 'MILESTONE',
      detail: milestone.detail,
      player: milestonePlayer ? withHeroSource(playerToTemplatePlayer(milestonePlayer.player, milestonePlayer, nameFormat, swapNames), shotChoice) : undefined,
    }
  }
  if (templateId === 'C1' || templateId === 'C5' || DESIGN_ALIAS[templateId] === 'C1') {
    const annPlayer = selectedPlayers[announcement.playerIdx]
    let annTemplatePlayer = annPlayer ? asPicture(playerToTemplatePlayer(annPlayer.player, annPlayer, nameFormat, swapNames), shotChoice) : undefined
    if (annTemplatePlayer && heroMode === 'hero' && heroImage.blobUrl) {
      annTemplatePlayer = { ...annTemplatePlayer, headshot: heroImage.blobUrl }
    }
    extraProps.announcement = {
      kind: announcement.kind, headline: announcement.headline, subheadline: announcement.subheadline,
      player: annTemplatePlayer,
    }
  }
  if (templateId === 'C2' || DESIGN_ALIAS[templateId] === 'C2') extraProps.toss = { winner: toss.winner, decision: toss.decision }
  if (templateId === 'C3' || DESIGN_ALIAS[templateId] === 'C3') {
    const motmPlayer = selectedPlayers[motm.playerIdx]
    let motmTemplatePlayer = motmPlayer ? asPicture(playerToTemplatePlayer(motmPlayer.player, motmPlayer, nameFormat, swapNames), shotChoice) : undefined
    if (motmTemplatePlayer && heroMode === 'hero' && heroImage.blobUrl) {
      motmTemplatePlayer = { ...motmTemplatePlayer, headshot: heroImage.blobUrl }
    }
    extraProps.motm = {
      player: motmTemplatePlayer,
      stats: motm.stats.filter(s => s.label && s.value),
      summary: motm.summary,
    }
  }
  if (['T1', 'T3', 'T6', 'T7', 'T10', 'T11', 'T13', 'DL1', 'DL2', 'DL8', 'DL20', 'DL24'].includes(templateId) && heroImage.blobUrl) {
    extraProps.heroImage = heroImage.blobUrl
  }
  // Only the templates that crop a photo into a box can act on a focal point;
  // T6/T7 scale a free-standing cutout, so there is no crop window to move.
  if (HERO_FOCUS_TEMPLATES.includes(templateId)) {
    extraProps.heroFocus = heroFocus
  }
  // featuredId and markHero are set below, once the Milestone watch answer is known.
  if (templateId === 'T11') {
    extraProps.panelColor = splitPanel || undefined
    extraProps.background = bgActive ? bgStyle : null
  }
  // How many logos the post's sponsor grid holds, for the layouts whose room for
  // it depends on the count (T12's bar) or that label it (the Glass Card).
  const gridLogoCount = (() => {
    const usable = new Set(adminSponsors.filter(sponsorLogoUrl).map((x) => x.id))
    const grid = overlay.items.find((it) => it.type === 'sponsors')
    return grid ? (grid.sponsorIds || []).filter((id) => usable.has(id)).length : 0
  })()
  if (templateId === 'T12') {
    extraProps.card = lineupCard
    extraProps.logoRatio = lineupLogoRatio
    // None means the layout draws no bar at all.
    extraProps.sponsorCount = gridLogoCount
    // The Backing buttons in the Sponsors tool colour the layout's whole bar.
    extraProps.sponsorPanel = overlay.items.find((it) => it.type === 'sponsors')?.panel || 'light'
  }
  // The three card layouts keep a slot for the sponsor grid and ask how many logos it holds.
  if (templateId === 'T13' || templateId === 'C5' || templateId === 'RR8') extraProps.sponsorCount = gridLogoCount
  if (templateId === 'C4') {
    if (resultSwap) extraProps.swap = true
    if (overlay.items.some(isPastBlock)) extraProps.pastRoom = PAST_ROOM_C4
    extraProps.result = {
      winner: result.winner, margin: result.margin, grade: result.grade, teamScore: result.teamScore,
      // What a game with no winner says: "MATCH TIED", "MATCH ABANDONED"...
      noWinnerLine: result.winner === 'TIE' ? noWinnerLine(result.noWinner, result.noWinnerText) : '',
      oppScore: result.oppScore, motmLast: result.motmLast,
      motmFirst: result.motmFirst, motmBat: result.motmBat, motmBowl: result.motmBowl,
      topBatters: result.topBatters, topBowlers: result.topBowlers,
    }
  }
  if (isScorecard) {
    extraProps.match = scorecardMatch
    if (scSplitOn) {
      extraProps.square = true
      extraProps.only = scSplitIdx === 0 ? 'home' : 'away'
      const pagePal = scPagePalette(extraProps.only)
      if (pagePal) extraProps.palette = pagePal
    }
  }

  // The watch answer for the open layout, only while it is switched on and drawn here.
  const watchLive = !IS_AFL && watchOn && WATCH_TEMPLATES.includes(templateId) && watchState?.status === 'ok' ? watchState.data : null
  const templatePlayers = selectedPlayers.map((sp, i) => {
    const badge = watchLive?.badges?.[String(sp.player.id)] || null
    const base = playerToTemplatePlayer(sp.player, badge ? { ...sp, milestone: badge } : sp, nameFormat, swapNames)
    return withHeroSource(base, shotChoice)
  })
  const watchItems = (watchLive?.items || []).map((it) => {
    const tp = templatePlayers.find((t) => String(t._id) === String(it.player_id))
    return tp ? { key: `${it.player_id}:${it.kind}`, name: [tp.first, tp.last].filter(Boolean).join(' '), label: it.label } : null
  }).filter(Boolean)
  // Making the post is refused while the figures may be a round behind (or still being read).
  const watchBlock = !IS_AFL && watchOn && WATCH_TEMPLATES.includes(templateId) && watchKey
    ? (watchState?.status === 'loading' ? 'Reading milestones'
      : watchState?.status === 'ok' && watchState.data.stale ? (watchState.data.stale_reason || 'Milestone figures are out of date') : null)
    : null
  // Absent when there is nothing to say, so a lineup without milestones is as it was.
  if (watchItems.length && WATCH_STRIP_TEMPLATES.includes(templateId)) extraProps.watch = watchItems

  // Whose photo fills the hero slot. Left on Auto, a player the Milestone watch has badged takes it
  // (certain first, then closest to landing, the strip's own ranking) so the post leads with the
  // milestone. Only a badged player with a photo is used, and never over an uploaded hero image or a
  // Hero Player the club picked. Otherwise the layout's own default (captain, else first) stands.
  const milestoneHero = (() => {
    if (heroPlayerId || heroImage.blobUrl || !watchLive || !HERO_PLAYER_TEMPLATES.includes(templateId)) return null
    const rank = (b) => [b.certain ? 0 : 1, (b.needed || 0) / Math.max(1, b.window || 1), b.needed || 0]
    let best = null
    for (const tp of templatePlayers) {
      if (!tp.milestone || !heroSrcOf(tp)) continue
      const r = rank(tp.milestone)
      if (!best || r[0] < best.r[0] || (r[0] === best.r[0] && (r[1] < best.r[1] || (r[1] === best.r[1] && r[2] < best.r[2])))) best = { tp, r }
    }
    return best ? { id: best.tp._id, name: best.tp._name } : null
  })()
  const heroIdEff = heroPlayerId || milestoneHero?.id || ''
  // On unless the club unticks it: the post always shows whose picture it is.
  const markHeroOn = markHero ?? true
  // A badged player exists but none of them has a photo to lead with: say so on screen.
  const milestoneHeroMissing = !!watchLive && !heroPlayerId && !heroImage.blobUrl && !milestoneHero
    && HERO_PLAYER_TEMPLATES.includes(templateId) && templatePlayers.some((tp) => tp.milestone)
  if (HERO_PLAYER_TEMPLATES.includes(templateId) && heroIdEff) {
    extraProps.featuredId = heroIdEff
  }
  if (HERO_MARK_TEMPLATES.includes(templateId)) {
    extraProps.markHero = markHeroOn
  }

  // The collage's players: those with a photo, the club's order first.
  const collagePlayers = (() => {
    const withPhoto = templatePlayers.filter((p) => heroSrcOf(p))
    const byId = new Map(withPhoto.map((p) => [String(p._id), p]))
    const ordered = [...collage.order.map((id) => byId.get(String(id))).filter(Boolean), ...withPhoto.filter((p) => !collage.order.includes(String(p._id)))]
    return ordered
  })()
  if (tmpl.kind === 'standings') {
    const teamsList = ladders && Array.isArray(ladders.teams) ? ladders.teams : []
    const entry = teamsList.find((t) => t.team_id === standingsPick.teamKey) || null
    const view = entry ? (entry.views || [])[standingsPick.viewIdx] || (entry.views || [])[0] : null
    const rows = view ? view.rows || [] : []
    const kind = standingsPick.leaderKind
    const num = (v) => (v === null || v === undefined || v === '' ? '' : String(v))
    const photoFor = (id) => { const p = allPlayers.find((x) => String(x.id) === String(id)); return p?.photo_url ? `${BASE_URL}/images/players/${p.id}/photo` : null }
    const seasonName = standingsPick.leaderSeason ? (clubSeasons || []).find((x) => x.id === standingsPick.leaderSeason)?.name : 'All time'
    const gradeName = standingsPick.leaderGrade ? (entry?.grade_name || entry?.team_name) : 'All grades'
    extraProps.standings = {
      status: ladders === 'loading' ? 'loading' : 'ok',
      grade: entry ? (entry.grade_name || entry.team_name) : '', view: view?.name || '',
      columns: view?.columns || [], rows,
      us: rows.find((r) => r.is_club) || null,
      them: standingsPick.opp ? rows.find((r) => r.team_name === standingsPick.opp) || null : null,
      leaders: {
        status: leaderRows.status,
        title: { batting: 'RUN SCORERS', bowling: 'WICKET TAKERS', fielding: 'IN THE FIELD' }[kind],
        unit: { batting: 'RUNS', bowling: 'WICKETS', fielding: 'DISMISSALS' }[kind],
        scope: [seasonName, gradeName].filter(Boolean).join(' · '),
        rows: leaderRows.key === leaderKey ? leaderRows.rows.map((r) => ({
          name: r.name || r.player_name || '',
          value: num(kind === 'bowling' ? r.total_wickets : kind === 'fielding' ? r.total_dismissals : r.total_runs),
          sub: kind === 'bowling'
            ? [r.best_figures_wickets != null ? `BEST ${r.best_figures_wickets}/${r.best_figures_runs ?? ''}` : '', r.economy != null && r.economy !== '' ? `ECON ${r.economy}` : ''].filter(Boolean).join(' · ')
            : kind === 'fielding' ? '' : [r.innings != null ? `${r.innings} INN` : '', r.average != null && r.average !== '' ? `AVG ${r.average}` : '', r.high_score != null && r.high_score !== '' ? `HS ${r.high_score}` : ''].filter(Boolean).join(' · '),
          photo: photoFor(r.player_id),
        })).filter((r) => r.name && r.value !== '' && r.value !== '0') : [],
      },
    }
  }
  if (PAST_TEMPLATES.includes(templateId) && pastData) {
    extraProps.past = pastData
    if (extraProps.standings) extraProps.standings = { ...extraProps.standings, past: pastData }
  }
  if (templateId === 'DL1') {
    extraProps.homeColour = orgAccent(settings)
    if (awayCrest.logo === oppData.logo && awayCrest.hex) extraProps.awayColour = awayCrest.hex
  }
  // Squad Cards runs its ground from one club colour to the other.
  if (templateId === 'DL30') extraProps.clubColours = [settings?.primary_color, settings?.accent_color, settings?.theme_config?.accent].filter((c) => /^#[0-9a-f]{6}$/i.test(c || ''))
  if (templateId === 'DL9') extraProps.heroes = collagePlayers.filter((p) => !collage.off.includes(String(p._id))).slice(0, COLLAGE_MAX)
  const matchData = {
    competition: match.competition || 'COMPETITION',
    round: match.round || 'ROUND 1',
    venue: match.venue || 'HOME GROUND',
    // A synced fixture hands over an ISO day and a 24-hour clock ("2026-12-12",
    // "12:30"); every layout prints them the way a club writes them.
    date: postDate(match.date) || 'SAT 1 JAN',
    time: postTime(match.time) || '1:00 PM',
    season: match.season || cricketSeasonOf(),
  }

  // What the Round Review layouts draw, from the picked tracker round.
  const reviewData = activeTab === 'review' ? reviewPost(review.round, review.opts, review.library, review.season) : {}
  // What the Player Spotlight layouts draw (lib/associationPlayer.spotlightPost, the page's own reading).
  const spotlightData = activeTab === 'spotlight' ? spotlightPost(spot.data, { scope: spot.scope, title: spot.title }) : {}

  // The milestone cards the post prints, in post order. Built once: the built-in layouts and a template's
  // {{milestone N ...}} words both read them.
  const milestoneCards = activeTab !== 'milestones' ? [] : (() => {
    const byKey = new Map(msRows.map(r => [r.key, r]))
    const profiles = new Map(allPlayers.map(pl => [String(pl.id), pl]))
    return msPicks.map(k => byKey.get(k)).filter(Boolean).map(r => {
      const pl = profiles.get(String(r.player_id)) || {}
      const tp = playerToTemplatePlayer({ id: r.player_id, display_name: r.player_name, photo_url: pl.photo_url, hero_photo_url: pl.hero_photo_url }, {}, nameFormat, swapNames)
      return {
        key: r.key, _id: r.player_id, first: tp.first, last: tp.last, headshot: tp.headshot,
        value: milestoneValueText(r), unit: milestoneUnit(r),
        dateLabel: msOpts.showDates ? formatMilestoneDate(r.achieved_at) : '',
      }
    })
  })()

  // What a template's post-type words ({{fixture 2 venue}}, {{our score}}, {{potm photo}}) read: the editor's
  // own state for the open tab, shaped by social/postBundle.js. Only the open tab's is built.
  const tossNames = { teamName: team.name, oppName: oppData.name }
  const postBundle = (() => {
    switch (activeTab) {
      case 'fixtures': return { fixtures: fixtureRows(fixtures) }
      case 'results': return { results: resultRows(results) }
      case 'result': {
        const b = finalBundle(result, tossNames)
        const profile = playerForPid(result.motmPlayerId)
        const photo = heroImage.blobUrl || (profile?.photo_url ? `${BASE_URL}/images/players/${profile.id}/photo` : '')
        if (b.potm) b.potm.photo = photo
        return b
      }
      case 'motm': {
        const sp = selectedPlayers[motm.playerIdx]
        const player = sp ? asPicture(playerToTemplatePlayer(sp.player, sp, nameFormat, swapNames), shotChoice) : undefined
        return motmBundle(motm, player, (heroMode === 'hero' && heroImage.blobUrl) || player?.headshot || '')
      }
      case 'totw': return totwBundle(templatePlayers, { junior: 'JUNIOR', senior: 'SENIOR' }[totwImport.data?.scope] || '')
      case 'milestones': return milestoneBundle(milestoneCards, msOpts.title)
      case 'announcement': {
        const sp = selectedPlayers[announcement.playerIdx]
        const player = sp ? asPicture(playerToTemplatePlayer(sp.player, sp, nameFormat, swapNames), shotChoice) : undefined
        return announceBundle(announcement, player, (heroMode === 'hero' && heroImage.blobUrl) || player?.headshot || '')
      }
      case 'toss': return tossBundle(toss, tossNames)
      case 'events': return eventBundle(event, prepareEventList(eventList), eventBg || '')
      default: return undefined
    }
  })()

  // Live data bundle for the Blank Canvas "data blocks" (fixtures / results /
  // record / scorecard / player). Built from the state the designer already
  // holds, so blocks show current info with no extra fetch (bar player stats).
  const wld = (o) => (o || '').toUpperCase()
  const blankRecord = {
    w: results.filter((r) => wld(r.outcome) === 'W').length,
    l: results.filter((r) => wld(r.outcome) === 'L').length,
    d: results.filter((r) => ['D', 'T', 'TIE'].includes(wld(r.outcome))).length,
  }
  const blankData = {
    team, match: matchData, fixtures, results, record: blankRecord,
    // The Past results block: our record against the post's opponent, once looked up.
    past: pastData, pastOpponent: pastOpp,
    scorecard: scorecardMatch, players: allPlayers, playerStats: playerStatsCache,
    // What bound text fields print (an imported template's player slots, opponent
    // and so on). null means the editor holds nothing for it yet.
    lineup: templatePlayers.map((p) => ({ name: [p.first, p.last].filter(Boolean).join(' '), first: p.first, last: p.last, role: p.roleLong || p.role || '', captain: p.captain, keeper: p.keeper, viceCaptain: p.viceCaptain, debut: p.debut, photo: p.headshot })),
    opponent: opponent.name ? oppData.name : null, headline: headline || null,
    post: postBundle,
    // The photo a template's featured-photo area shows: the Hero Image panel's upload, else the chosen
    // (or captain's) headshot. '' once players are held but none has a photo; null before any.
    featuredPhoto: templatePlayers.length ? (heroImage.blobUrl || featuredOf(templatePlayers, heroIdEff)?.headshot || '') : (heroImage.blobUrl || null),
    marksOn: templateMarks,
    // Crests a template's logo areas show: the club's own, and the opposition's when the fixture gave one.
    teamLogo: team.logo || '', opponentLogo: opponent.logo || null,
    // Sponsor grids resolve their ids against the club's live list, so a saved
    // template always draws current logos.
    sponsors: adminSponsors.filter(sponsorLogoUrl).map((s) => ({ id: s.id, name: s.name, url: sponsorLogoUrl(s) })),
  }
  // A scorecard's Instagram squares are not a LayerRoot, so the post's blocks do
  // not reach them. Each square is handed the post's sponsor grid instead, the
  // same logos and backing, placed in the square's own sponsor bar. Moving the
  // grid on the wide post does not move it here: the square keeps its bar.
  if (scSplitOn) {
    const sb = overlay.items.find((it) => it.type === 'sponsors')
    if (sb && (sb.sponsorIds || []).length) {
      const { panel: _slotPanel, ...geo } = sponsorSlotFor(templateId, 1080, 1080, sb.sponsorIds.length)
      extraProps.sponsorLayer = (
        <BlankCanvas team={team} palette={templatePalette} items={[{ ...sb, ...geo, rotation: 0 }]} data={blankData}
          transparent width={1080} height={1080} testId="sc-square-sponsors"
          style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }} />
      )
    }
  }


  // Fetch career stats for any player referenced by a player data block.
  useEffect(() => {
    const ids = [...canvas.items, ...overlay.items]
      .filter((it) => it.type === 'data' && it.kind === 'player' && it.playerId)
      .map((it) => it.playerId)
    const missing = [...new Set(ids)].filter((id) => !(id in playerStatsCache))
    if (!missing.length) return undefined
    let cancelled = false
    Promise.all(missing.map((id) => api.getPlayerStats(id).then((s) => [id, s]).catch(() => [id, {}])))
      .then((pairs) => {
        if (cancelled) return
        setPlayerStatsCache((prev) => { const next = { ...prev }; pairs.forEach(([id, s]) => { next[id] = s || {} }); return next })
      })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canvas.items, overlay.items])

  // Custom Edit → convert the current template into fully-movable blocks (for
  // the companion post types), else fall back to overlay-on-top editing.
  const buildCustomEditItems = () => {
    const annP = selectedPlayers[announcement.playerIdx]
    const annPlayer = annP ? playerToTemplatePlayer(annP.player, annP, nameFormat, swapNames) : null
    const motmP = selectedPlayers[motm.playerIdx]
    const motmPlayer = motmP ? playerToTemplatePlayer(motmP.player, motmP, nameFormat, swapNames) : null
    return templateToBlocks(templateId, {
      team, match: matchData,
      announcement: { kind: announcement.kind, headline: announcement.headline, subheadline: announcement.subheadline, player: annPlayer },
      toss: { winner: toss.winner, decision: toss.decision, teamName: team.name, oppName: oppData.name },
      motm: { player: motmPlayer, stats: motm.stats.filter((s) => s.label && s.value), summary: motm.summary },
      result: { winner: result.winner, noWinnerLine: result.winner === 'TIE' ? noWinnerLine(result.noWinner, result.noWinnerText) : '', teamName: team.name, oppName: oppData.name, teamScore: result.teamScore, oppScore: result.oppScore, margin: result.margin, motmLast: result.motmLast },
    })
  }
  const beginCustomEdit = () => {
    const items = buildCustomEditItems()
    if (items && items.length) {
      canvas.reset(items)
      setCustomEdit(false)
      setTemplateId('BL1')
    } else {
      startCustomEdit()
    }
  }

  // Fixtures / single-result / results roundups (new BetterSocials post sets).
  // They share the club identity, sponsor logos and round meta with the rest.
  const clubMark = { name: team.name, full: team.fullName, mono: team.monogram, logo: team.logo }
  // allVs only travels when it is on, so a post nobody touched is as it was.
  // A roundup spans grades, so the editor's placeholder competition is no competition.
  const roundMeta = { round: matchData.round, date: matchData.date, comp: realComp(matchData.competition), season: matchData.season, ...(roundOpts.allVs ? { allVs: true } : null) }
  // The row prints its grade in its own column, so an opposition's grade after
  // a dash ("SMCC 8th XI - One Day Grade 4") only repeats it: always dropped.
  const asClubs = (rows) => (roundOpts.clubOnly
    ? rows.map((r) => clubOnlyRow(r, shortClubNames))
    : rows.map((r) => (r && typeof r.opp === 'string' ? { ...r, opp: dropGradeAfterDash(r.opp) } : r)))
  if (tmpl.kind === 'fixtures') {
    extraProps.meta = slideMeta(roundMeta, assocSlides?.[roundPage.idx])
    extraProps.fixtures = asClubs(withRowPast(roundPagesOn ? pageRows(fixtures) : fixtures))
    extraProps.club = clubMark
  }
  if (tmpl.kind === 'results') {
    extraProps.meta = slideMeta(roundMeta, assocSlides?.[roundPage.idx])
    extraProps.results = asClubs(withRowPast(roundPagesOn ? pageRows(results) : results))
    if (tmpl.hasLeaders) extraProps.perfSide = rrPerfSide
    extraProps.club = clubMark
  }
  if (openParts) extraProps.parts = openParts
  if (tmpl.kind === 'totw') {
    // The competition stays as typed: a team of the week spans grades, so the
    // 'COMPETITION' placeholder the other posts fall back to would print on it.
    extraProps.totw = {
      round: matchData.round, date: matchData.date, comp: match.competition, showPoints: totwOpts.showPoints,
      // JUNIOR or SENIOR above the round on a scoped team, nothing on the club's whole week.
      heading: { junior: 'JUNIOR', senior: 'SENIOR' }[totwImport.data?.scope] || undefined,
      // What the pull counted, not what the button says now (the heading cannot disagree with the team).
      basis: totwImport.data?.mode === 'round' ? 'round' : undefined,
    }
  }
  if (tmpl.kind === 'review') extraProps.review = reviewData
  if (tmpl.kind === 'spotlight') extraProps.spotlight = spotlightData
  if (tmpl.kind === 'season') {
    extraProps.season = seasonData || {}
    // On the carousel the canvas shows the page picked; off it, the layout picked.
    if (seasonPagesOn) Object.assign(extraProps, { slide: seasonDeck[seasonIdx], page: seasonIdx, pages: seasonDeck.length })
  }
  if (tmpl.kind === 'milestones') {
    extraProps.milestones = milestoneCards
    // Typed as it is: no 'ROUND 1' placeholder on a post that is not about a round.
    extraProps.milestoneMeta = { title: msOpts.title, round: match.round, date: match.date, comp: match.competition }
  }
  if (tmpl.kind === 'singleresult') {
    const mapPerf = (arr) => (arr || []).map((p) => ({ n: p.last, l: p.line, first: p.first || '', sn: p.surname || '', o: p.overs || '' })).filter((p) => p.n || p.l)
    // POTM photo: an uploaded hero image wins, else the matched player's profile
    // photo (RS4 "Star of the Day" shows it in place of the initials).
    const motmProfile = playerForPid(result.motmPlayerId)
    const potmPhoto = (heroMode === 'hero' && heroImage.blobUrl)
      ? heroImage.blobUrl
      : (motmProfile?.photo_url ? `${BASE_URL}/images/players/${motmProfile.id}/photo` : null)
    extraProps.result = {
      comp: matchData.competition, grade: result.grade || '', round: matchData.round, date: matchData.date,
      season: matchData.season, venue: matchData.venue,
      us: { name: team.name, mono: team.monogram, logo: team.logo, score: result.teamScore || '—', overs: result.teamOvers || '' },
      them: { name: oppData.name, mono: oppData.monogram, logo: oppData.logo, score: result.oppScore || '—', overs: result.oppOvers || '' },
      winner: result.winner === 'OPPONENT' ? 'them' : result.winner === 'TIE' ? 'tie' : 'us',
      resultLabel: result.winner === 'TIE' ? noWinnerLine(result.noWinner, result.noWinnerText) : '',
      resultWord: result.winner === 'TIE' ? noWinnerWord(result.noWinner, result.noWinnerText) : '',
      margin: result.margin || '',
      potm: {
        first: result.motmFirst || '', last: result.motmLast || '', role: result.motmRole || '',
        bat: result.motmBat || '', bowl: result.motmBowl || '', photo: potmPhoto,
        line: [result.motmBat, result.motmBowl].filter(Boolean).join(' · '),
      },
      topBat: { us: mapPerf(result.topBatters.team), them: mapPerf(result.topBatters.opponent) },
      topBowl: { us: mapPerf(result.topBowlers.team), them: mapPerf(result.topBowlers.opponent) },
    }
    if (templateId === 'RS7') {
      extraProps.look = glassLook
      extraProps.photo = heroImage.blobUrl || null
      extraProps.focus = glassFocus
      extraProps.sponsorCount = gridLogoCount
    }
    if (templateId === 'RS8') {
      extraProps.photo = heroImage.blobUrl || null
      extraProps.focus = highlightsFocus
      extraProps.sponsorCount = gridLogoCount
    }
  }
  if (tmpl.kind === 'blank') {
    extraProps.items = canvas.items
    extraProps.data = blankData
    // Size is no longer set here: every layout is handed width/height by
    // templateNode now, so a second copy for this one could only ever drift
    // from it.
  }
  if (tmpl.kind === 'event') {
    extraProps.event = event
    extraProps.motif = resolveMotif({
      motifKey: eventMotifKey,
      customIcon: eventMotifIcon,
      imageUrl: eventBg,
      opacity: eventBgOpacity,
      label: (EVENT_PRESETS.find((p) => p.key === eventPreset)?.photoLabel) || 'Add a photo',
    })
    if (tmpl.list) extraProps.list = prepareEventList(eventList)
  }

  const fontStyle = {
    '--social-display-font': displayFont.family,
    '--social-display-font-weight': String(displayFont.weight),
    // Absent when unset, so a post nobody touched keeps one face throughout.
    ...(namesFont ? { '--social-names-font': namesFont.family, '--social-names-font-weight': String(namesFont.weight) } : null),
    fontWeight: displayFont.weight,
  }

  // Reset all state to defaults
  const handleReset = () => {
    const tid = TAB_FIRST[activeTab] || LINEUP_DEFAULT
    setTemplateId(tid)
    setMatch({ competition: '', round: '', venue: '', date: '', time: '', season: '' })
    setHeadline('')
    setOpponent({ name: '', short: '', monogram: '', logo: null })
    setSelectedPlayers([])
    setHeroImage({ blobUrl: null })
    setHeroFocus(DEFAULT_HERO_FOCUS)
    setHeroMode('player')
    setHeroPlayerId('')
    setShotChoice('')
    setMarkHero(null)
    setSplitPanel('')
    setMilestone({ value: '', unit: 'GAMES', reason: '', detail: '', playerIdx: 0 })
    setAnnouncement({ kind: 'APPOINTMENT', headline: 'NAMED CAPTAIN', subheadline: `FOR THE ${cricketSeasonOf()} SEASON`, playerIdx: 0 })
    setToss({ winner: 'TEAM', decision: 'BAT' })
    setMotm({ playerIdx: 0, stats: [{ label: 'Runs', value: '' }, { label: 'SR', value: '' }], summary: '' })
    setResult({
      winner: 'TEAM', noWinner: 'TIE', noWinnerText: '', margin: '', grade: '', teamScore: '', oppScore: '', teamOvers: '', oppOvers: '', motmLast: '',
      motmFirst: '', motmRole: '', motmBat: '', motmBowl: '', motmPlayerId: '',
      topBatters: { team: [{ last: '', line: '' }, { last: '', line: '' }, { last: '', line: '' }], opponent: [{ last: '', line: '' }, { last: '', line: '' }, { last: '', line: '' }] },
      topBowlers: { team: [{ last: '', line: '' }, { last: '', line: '' }, { last: '', line: '' }], opponent: [{ last: '', line: '' }, { last: '', line: '' }, { last: '', line: '' }] },
    })
    setResUrlInput('')
    setResUrlStatus(null)
    setResPicks(null)
    setPotmUrlInput('')
    setPotmUrlStatus(null)
    setPotmPicks(null)
    setPotmImport({ status: null, data: null, playerIdx: 0, include: { bat: true, bowl: true, field: true } })
    setTotwImport({ status: null, data: null, notice: null })
    setTotwOpts({ showPoints: false })
    setTotwPlan(pl => ({ scope: 'all', basis: 'week', range: pl.range, mode: 'best', makeup: { ...FANTASY_MAKEUP } }))
    totwCursor.current = -1
    setMsImport({ status: null, report: null })
    setMsPicks([])
    setMsWindow(DEFAULT_MILESTONE_WINDOW)
    setMsSearch('')
    setMsOpts({ title: '', showDates: true })
    setFixtures(DEFAULT_FIXTURES.map((f) => ({ ...f })))
    setResults(DEFAULT_RESULTS.map((r) => ({ ...r })))
    setRrPerfSide('us')
    setRoundPages({ fixtures: { count: 1, idx: 0 }, results: { count: 1, idx: 0 } })
    setScorecardMatch(DEFAULT_SCORECARD)
    setScUrlInput('')
    setScUrlStatus(null)
    setScSplit(false)
    setScSplitIdx(0)
    setEvent(DEFAULT_EVENT)
    setEventPreset('curry')
    setEventMotifKey('star')
    setEventMotifIcon('')
    setEventList(defaultEventList())
    try { localStorage.removeItem(EVENT_DRAFT_KEY) } catch { /* fine */ }
    if (eventBg && eventBg.startsWith('blob:')) URL.revokeObjectURL(eventBg)
    setEventBg(null)
    setEventBgOpacity(0.85)
    canvas.reset(defaultBlankItems())
    overlay.reset([])
    setCustomEdit(false)
  }

  // ── Post sponsors ────────────────────────────────────────────────────────
  // Every post carries at least one sponsor. The server says which ones a post
  // like this starts with (the team's pin, the grade's pin, the club default, or
  // its top sponsor); the editor puts that grid on the post and keeps it
  // following the team and the canvas size until somebody takes it over.
  // Hooks, so they sit above the loading return.
  const [sponsorDefault, setSponsorDefault] = useState({ ids: [], source: 'none', loaded: false })
  const [sponsorPin, setSponsorPin] = useState(null)
  // Posts (template + page) whose sponsors somebody took off on purpose.
  const sponsorDismissed = useRef({})
  const sponsorTarget = isBlankTab ? canvas : overlay
  const sponsorKey = `${templateId}|${isBlankTab ? pages.index : 0}`
  // Every layout reserves a slot for the grid, the scorecards included (their
  // sponsor bar, `scSponsorSlot`). Until v9.145.4 the scorecards drew two logo
  // slots of their own, filled from `scorecardMatch.meta.sponsors`.
  // A layout whose sponsor slot moves with an editor choice (the Glass Card's position).
  // The Split Poster's grid sits under its XI, which is as long as the side is.
  const slotOpts = templateId === 'RS7' ? { position: glassLook.position }
    : templateId === 'T11' ? { players: selectedPlayers.length }
    : undefined
  const sponsorCanvas = (() => {
    if (isScorecard) return { w: 1920, h: 1080 }
    const sz = postSizeOf(postSize)
    return { w: sz.w, h: sz.h }
  })()
  const usableSponsors = adminSponsors.filter(sponsorLogoUrl)
  const usableSponsorKey = usableSponsors.map((x) => x.id).join(',')
  useEffect(() => {
    let cancelled = false
    if (loading) return undefined
    if (!usableSponsors.length) { setSponsorDefault({ ids: [], source: 'none', loaded: true }); return undefined }
    const usable = new Set(usableSponsors.map((x) => x.id))
    const timer = setTimeout(() => {
      api.adminPostSponsorDefault({ team: headline, grade: match.competition })
        .then((r) => {
          if (cancelled) return
          const ids = (r?.sponsor_ids || []).filter((id) => usable.has(id))
          setSponsorDefault({ ids: ids.length ? ids : [usableSponsors[0].id], source: ids.length ? r.source : 'top', loaded: true })
        })
        // The football silo has no such route, and an older server neither: the
        // club's first sponsor with a logo is still better than none.
        .catch(() => { if (!cancelled) setSponsorDefault({ ids: [usableSponsors[0].id], source: 'top', loaded: true }) })
    }, 350)
    return () => { cancelled = true; clearTimeout(timer) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, usableSponsorKey, headline, match.competition])
  useEffect(() => {
    if (loading || !sponsorDefault.loaded || !sponsorDefault.ids.length) return
    const existing = sponsorTarget.items.find((it) => it.type === 'sponsors')
    const geo = sponsorSlotFor(templateId, sponsorCanvas.w, sponsorCanvas.h, sponsorDefault.ids.length, slotOpts)
    if (!existing) {
      if (sponsorDismissed.current[sponsorKey]) return
      // "Your template" has no sponsor band unless the template drew a sponsors box.
      if (isCustomLayout(templateId)) return
      const fresh = newBlankItem('sponsors', { ...geo, sponsorIds: sponsorDefault.ids, auto: true })
      // Functional, so two runs of this effect before React re-renders cannot
      // put two grids on the post.
      sponsorTarget.setItems((its) => (its.some((it) => it.type === 'sponsors') ? its : [...its, fresh]))
      return
    }
    if (existing.auto) {
      const same = existing.sponsorIds.join(',') === sponsorDefault.ids.join(',')
        && existing.x === geo.x && existing.y === geo.y && existing.w === geo.w && existing.h === geo.h
      // A layout's own padding and backing come with its slot, but only when the
      // slot itself moves: a backing somebody picked is theirs until then.
      if (!same) sponsorTarget.patchMany({ [existing.id]: { sponsorIds: sponsorDefault.ids, ...geo } })
    } else if (existing.followDefault && existing.sponsorIds.join(',') !== sponsorDefault.ids.join(',')) {
      sponsorTarget.patchMany({ [existing.id]: { sponsorIds: sponsorDefault.ids, followDefault: true } })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, sponsorDefault, sponsorTarget.items, sponsorKey, sponsorCanvas.w, sponsorCanvas.h, templateId, slotOpts?.position, slotOpts?.players])

  // Measure the Match Day Card's logo so the layout can give a 6:1 wordmark and
  // a square crest each the box that suits them. An image that will not load
  // keeps the last ratio; the layout then draws nothing for it anyway.
  // The layout's photos under the photo look. Blocks carry their own effects,
  // so the Blank tab has nothing here.
  const photoFxResolved = photoFx && !isBlankTab ? resolveFx(photoFx, (c) => resolveBlankColor(c, templatePalette)) : null
  const layoutPhotoUrls = photoFxResolved && needsPixels(photoFxResolved) ? collectPhotos({ players: templatePlayers, ...extraProps }) : []
  const layoutPhoto = useFxUrls(layoutPhotoUrls, photoFxResolved)
  const lineupLogoSrc = lineupCard.logoUrl || team.logo || ''
  useEffect(() => {
    if (!lineupLogoSrc) return undefined
    let cancelled = false
    const im = new Image()
    im.onload = () => { if (!cancelled && im.naturalWidth && im.naturalHeight) setLineupLogoRatio(im.naturalWidth / im.naturalHeight) }
    im.src = lineupLogoSrc
    return () => { cancelled = true }
  }, [lineupLogoSrc])

  if (loading) return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-pb-bg">
      <span className="font-mono text-[11px] text-pb-faint animate-pulse">LOADING...</span>
    </div>
  )

  // ─── Preview renderer ────────────────────────────────────────────────────────
  // The size a layout is DRAWN at (fixed, baked into each template component)
  // and the size of the CANVAS it is being posted on. They're the same thing
  // for a square post, which is why the common case is unchanged.
  const nativeW = tmpl.w || (isScorecard ? 1920 : 1080)
  const nativeH = tmpl.h || 1080
  // Scorecards are 1920×1080 and already have their own reframing control (the
  // Instagram-squares split), so the post-size picker is for everything else.
  const sizeApplies = !isScorecard
  const activeSize = postSizeOf(postSize)
  const W = scSplitOn ? 1080 : sizeApplies ? activeSize.w : nativeW
  const H = scSplitOn ? 1080 : sizeApplies ? activeSize.h : nativeH
  // Every layout is DRAWN at the post's real size now — width and height are
  // threaded into each template component (social/*-templates.jsx), so a taller
  // canvas is more room for the design rather than a band above and below it.
  // A layout that genuinely cannot reflow says so in the registry and is placed
  // into the canvas instead, which is the only thing the letterbox path below is
  // still for.
  // The Instagram-squares split draws each square at 1080x1080 itself (the
  // `square` prop on SC1-SC3), so it is native to its canvas. Framing it would
  // scale a 1080 square by 1080/1920 into the middle of the post.
  const nativeSize = (!tmpl.fixed && !isScorecard) || scSplitOn
  const framed = !isBlankTab && !nativeSize && (W !== nativeW || H !== nativeH)
  // Wraps a layout that cannot reflow for the canvas it's being posted on. Used
  // by the live preview AND the off-screen export node, so the two cannot
  // disagree. Nothing declares `fixed` today, so in practice this is identity.
  const frameTemplate = (node) => (framed
    ? <PostFrame canvasW={W} canvasH={H} nativeW={nativeW} nativeH={nativeH} mode="fit">{node}</PostFrame>
    : node)

  // Every page this post exports as, in order — ONE definition, read by the
  // off-screen export nodes AND by the Preview overlay. Two copies of "what is
  // in this post" is how a preview starts showing something the download
  // doesn't have.
  // What shows behind a layout that had to be placed rather than reflowed —
  // the club's own primary, not the canvas well's near-black, which reads as an
  // unfinished export. Undefined for every layout that fills the canvas itself.
  const canvasFill = framed ? renderPalette.primary : undefined
  const pageBackground = bgActive
    ? <SocialBackground variant={bgStyle} colors={bgResolvedColors} size={W} height={H} style={{ position: 'absolute', inset: 0 }} {...bgExtraProps} />
    : null
  // Custom Edit blocks are spliced IN AMONG the layout's own elements, so a
  // block can sit between any two of them. That replaced a `behind` flag with
  // two positions — wholly in front, or wholly behind a layout made
  // see-through — which could not express "under the headline, over the
  // crest" and cost the layout its own background to do the half it could.

  // width/height go in ahead of extraProps so the Blank Canvas's own explicit
  // pair still wins — they are the same numbers either way, and one definition
  // of the canvas size is what keeps the preview and the download in step.
  // `interactive` is the ONE thing that differs between the canvas and every
  // other render of the same post (the export node, the preview, mobile), so
  // the layer stack is built once here and every site reads it. A second copy
  // is how a downloaded PNG ends up in a different order from the canvas.
  // `scale` is local to renderCanvas (it depends on the space the canvas has
  // been given), so it arrives as an argument rather than being closed over —
  // reaching for the outer name is a temporal-dead-zone crash inside the
  // template's own render, a long way from the line that caused it.
  const templateLayerValue = (interactive, scale = 1) => ({
    // ONLY THE CANVAS REPORTS ITS LAYERS. The same post is rendered several
    // times over (the canvas, the off-screen export node, the preview, a page
    // per carousel slide), and every one of them would otherwise register — a
    // carousel whose pages hold different rows would then have them fighting
    // over one list. The canvas is the one a person is looking at.
    register: interactive ? tlayers.register : undefined,
    order: tlayers.order,
    hidden: tlayers.hidden,
    blocks: overlayItems,
    hover: interactive ? hoverLayer : null,
    renderRun: (items, key, z) => (
      <BlankCanvas key={key} team={team} palette={templatePalette} items={items} data={blankData}
        transparent width={W} height={H} testId="post-blocks"
        // Every run covers the whole canvas, so each one has to let clicks
        // through to whatever is under it — a block re-arms its own pointer
        // events, the container never takes them.
        passThrough
        {...(interactive ? {
          interactive: true, scale, selectedIds: overlay.selIds,
          onSelect: overlay.select, onDeselect: overlay.deselect, onPatchMany: (map) => overlay.patchMany(releaseSponsorAuto(overlay.items, map)),
          onGestureStart: () => record('Move block'), onDuplicate: hDuplicate, onRemove: hRemove,
        } : null)}
        style={{ position: 'absolute', inset: 0, zIndex: z }} />
    ),
  })
  const templateNode = ({ interactive = false, scale = 1, ...props } = {}) => {
    const layoutProps = { team, opponent: oppData, match: matchData, players: templatePlayers, palette: templatePalette, headline, width: W, height: H, ...extraProps, ...props }
    // The photo look swaps each photo for its processed copy; everything else
    // (crests, logos, the palette) passes through untouched.
    const shown = layoutPhotoUrls.length ? { ...layoutProps, ...mapPhotos({ players: layoutProps.players, ...extraProps }, layoutPhoto) } : layoutProps
    const node = frameTemplate(<TemplateComponent {...shown} {...(layoutPhotoUrls.length ? mapPhotos(props, layoutPhoto) : null)} />)
    return <PostLookContext.Provider value={postLook}><PostLayerProvider value={templateLayerValue(interactive, scale)}>{node}</PostLayerProvider></PostLookContext.Provider>
  }
  const postPages = (() => {
    if (isBlankTab && pages.count > 1) {
      return pages.all().map((items, i) => ({
        key: `carousel-${i}`, label: `Page ${i + 1}`,
        setRef: (el) => { pageRefs.current[i] = el },
        content: <>{pageBackground}<BlankCanvas team={team} palette={templatePalette} items={items} data={blankData} width={W} height={H} /></>,
      }))
    }
    if (roundPagesOn) {
      const chunks = assocSlides
        ? assocSlides.map(sl => ({ rows: asClubs(withRowPast(sl.rows)), meta: slideMeta(roundMeta, sl), label: sl.comp }))
        : chunkEven(asClubs(withRowPast(tmpl.kind === 'fixtures' ? fixtures : results)), roundPage.count).map(rows => ({ rows }))
      return chunks.map((c, i) => ({
        key: `round-${i}`, label: c.label || `Page ${i + 1}`,
        setRef: (el) => { roundPageRefs.current[i] = el },
        content: <>{pageBackground}{templateNode({ [tmpl.kind === 'fixtures' ? 'fixtures' : 'results']: c.rows, ...(c.meta ? { meta: c.meta } : null) })}</>,
      }))
    }
    if (seasonPagesOn) {
      return seasonDeck.map((k, i) => ({
        key: `season-${k}`, label: seasonSlideByKey(k).name,
        setRef: (el) => { seasonPageRefs.current[i] = el },
        content: <>{pageBackground}{templateNode({ slide: k, page: i, pages: seasonDeck.length })}</>,
      }))
    }
    if (scSplitOn) {
      return ['home', 'away'].map((side, i) => ({
        key: `sc-${side}`, label: i === 0 ? 'Batted first' : 'Chasing',
        setRef: (el) => { scSplitPageRefs.current[i] = el },
        content: <>{pageBackground}{templateNode({ only: side, ...(scPagePalette(side) ? { palette: scPagePalette(side) } : null) })}</>,
      }))
    }
    return [{
      key: 'single', label: tmpl.name || 'Post',
      setRef: (el) => { renderRef.current = el },
      content: (
        <>
          {pageBackground}
          {templateNode()}
        </>
      ),
    }]
  })()

  // ─── Controls ────────────────────────────────────────────────────────────────
  // An imported template (bound text fields) is a Blank canvas that still needs
  // the lineup, the opponent and the match details those fields print.
  const boundItems = isBlankTab ? canvas.items : isCustomLayout(templateId) ? overlay.items : []
  const boundSlots = boundSlotCount(boundItems)
  const hasBound = boundItems.some((it) => it.bind)
  // A template with eleven places holds eleven players; a built-in lineup holds its own ceiling.
  const playerCap = (templateId === CUSTOM_LAYOUT_ID || tmpl.maxPlayers === 0) && boundSlots > 0 ? boundSlots : tmpl.maxPlayers
  const showMatchInfo = !['scorecard', 'events', 'blank'].includes(activeTab) || hasBound
  const showOpponent  = !['scorecard', 'fixtures', 'results', 'totw', 'milestones', 'review', 'spotlight', 'events', 'blank'].includes(activeTab) || hasBound
  const showPlayers   = (activeTab !== 'scorecard' && activeTab !== 'blank' && tmpl.maxPlayers > 0) || boundSlots > 0
  const showHeroImage = HERO_SLOT_TEMPLATES.includes(templateId)
  const HERO_SLOT_LAYOUT_NAMES = HERO_SLOT_TEMPLATES
    .map((id) => TEMPLATES.find((t) => t.id === id)?.name)
    .filter(Boolean)

  // ─── Mobile quick post ────────────────────────────────────────────────────
  if (isMobile && !forceFullEditor) {
    const previewContent = (
      <>
        {bgActive && <SocialBackground variant={bgStyle} colors={bgResolvedColors} size={W} height={H} style={{ position: 'absolute', inset: 0 }} {...bgExtraProps} />}
        {isBlankTab
          ? <BlankCanvas team={team} palette={templatePalette} items={canvas.items} data={blankData} width={W} height={H} />
          : templateNode()}
      </>
    )
    // The three details that matter most for the active post type.
    let mFields = []
    if (activeTab === 'lineup') mFields = [
      { label: 'Headline', value: headline, onChange: setHeadline, placeholder: 'SQUAD' },
      { label: 'Opponent', value: opponent.name, onChange: (v) => patchOpp({ name: v }), placeholder: 'Opponent CC' },
      { label: 'Date', value: match.date, onChange: (v) => patchMatch({ date: v }), placeholder: 'SAT 30 MAY' },
    ]
    else if (activeTab === 'result') mFields = [
      { label: 'Our score', value: result.teamScore, onChange: (v) => setResult((r) => ({ ...r, teamScore: v })), placeholder: '6/188' },
      { label: 'Their score', value: result.oppScore, onChange: (v) => setResult((r) => ({ ...r, oppScore: v })), placeholder: '184' },
      { label: 'Margin', value: result.margin, onChange: (v) => setResult((r) => ({ ...r, margin: v })), placeholder: 'BY 4 WICKETS' },
    ]
    else if (activeTab === 'announcement') mFields = [
      { label: 'Headline', value: announcement.headline, onChange: (v) => setAnnouncement((a) => ({ ...a, headline: v })) },
      { label: 'Subheadline', value: announcement.subheadline, onChange: (v) => setAnnouncement((a) => ({ ...a, subheadline: v })) },
    ]
    else if (activeTab === 'review') mFields = [
      { label: 'Heading (optional)', value: review.opts.title || '', onChange: (v) => patchReviewOpts({ title: v }), placeholder: "Leave blank for the layout's own" },
    ]
    else if (activeTab === 'spotlight') mFields = []
    else if (activeTab === 'milestones') mFields = [
      { label: 'Heading (optional)', value: msOpts.title, onChange: (v) => setMsOpts((o) => ({ ...o, title: v })), placeholder: 'MILESTONES' },
      { label: 'Round', value: match.round, onChange: (v) => patchMatch({ round: v }), placeholder: 'ROUND 7' },
      { label: 'Date', value: match.date, onChange: (v) => patchMatch({ date: v }), placeholder: 'SAT 30 MAY' },
    ]
    else if (activeTab === 'fixtures' || activeTab === 'results' || activeTab === 'totw') mFields = [
      { label: 'Round', value: match.round, onChange: (v) => patchMatch({ round: v }), placeholder: 'ROUND 7' },
      { label: 'Date', value: match.date, onChange: (v) => patchMatch({ date: v }), placeholder: 'SAT 30 MAY' },
    ]
    else if (isBlankTab) mFields = canvas.items.filter((it) => it.type === 'text').slice(0, 3)
      .map((it, i) => ({ label: `Text ${i + 1}`, value: it.text, onChange: (v) => canvas.update(it.id, { text: v }) }))
    else mFields = [
      { label: 'Opponent', value: opponent.name, onChange: (v) => patchOpp({ name: v }), placeholder: 'Opponent CC' },
      { label: 'Date', value: match.date, onChange: (v) => patchMatch({ date: v }), placeholder: 'SAT 30 MAY' },
    ]
    // Milestones: which ones to feature, and the layout. The picker is the same one
    // the full editor uses, so a tick made on a phone is the same tick.
    const mExtra = activeTab === 'spotlight' ? {
      label: 'Player and layout',
      node: (
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-2 gap-2" role="group" aria-label="Player spotlight layout">
            {TEMPLATES.filter((t) => t.kind === 'spotlight').map((t) => (
              <button key={t.id} type="button" onClick={() => selectTemplate(t.id)} aria-pressed={templateId === t.id}
                className={`min-h-11 px-3 rounded-lg border font-mono text-[10px] tracking-wide2 uppercase ${templateId === t.id ? 'text-pb-accent' : 'border-pb-hairline2 text-pb-faint'}`}
                style={templateId === t.id ? { borderColor: 'var(--pb-accent)', background: 'color-mix(in srgb, var(--pb-accent) 12%, transparent)' } : undefined}>{t.name}</button>
            ))}
          </div>
          <SpotlightControls sp={spot} onPatch={patchSpot} />
        </div>
      ),
    } : activeTab === 'review' ? {
      label: 'Round and layout',
      node: (
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-2 gap-2" role="group" aria-label="Round review layout">
            {TEMPLATES.filter((t) => t.kind === 'review').map((t) => (
              <button key={t.id} type="button" onClick={() => selectTemplate(t.id)} aria-pressed={templateId === t.id}
                className={`min-h-11 px-3 rounded-lg border font-mono text-[10px] tracking-wide2 uppercase ${templateId === t.id ? 'text-pb-accent' : 'border-pb-hairline2 text-pb-faint'}`}
                style={templateId === t.id ? { borderColor: 'var(--pb-accent)', background: 'color-mix(in srgb, var(--pb-accent) 12%, transparent)' } : undefined}>{t.name}</button>
            ))}
          </div>
          <RoundReviewControls layout={templateId} season={review.season} rounds={review.rounds} round={review.round} status={review.status} opts={review.opts}
            onPickRound={openReviewRound} onOpts={patchReviewOpts} />
          <div className="pt-3 border-t pb-hairline">
            <span className="font-mono text-[10px] tracking-wide2 text-pb-faint block mb-2">TOP RIGHT CORNER</span>
            <RoundReviewCorner opts={review.opts} onOpts={patchReviewOpts} defaultName={team.fullName || team.name} />
          </div>
        </div>
      ),
    } : activeTab === 'milestones' ? {
      label: 'Which milestones',
      node: (
        <div className="flex flex-col gap-3">
          <div className="flex gap-2" role="group" aria-label="Milestone layout">
            {TEMPLATES.filter((t) => t.kind === 'milestones').map((t) => (
              <button key={t.id} type="button" onClick={() => selectTemplate(t.id)} aria-pressed={templateId === t.id}
                className={`flex-1 min-h-11 px-3 rounded-lg border font-mono text-[10px] tracking-wide2 uppercase ${templateId === t.id ? 'text-pb-accent' : 'border-pb-hairline2 text-pb-faint'}`}
                style={templateId === t.id ? { borderColor: 'var(--pb-accent)', background: 'color-mix(in srgb, var(--pb-accent) 12%, transparent)' } : undefined}>{t.name}</button>
            ))}
          </div>
          <label className="flex items-center gap-2 min-h-11 text-[13px] text-pb-text cursor-pointer">
            <input type="checkbox" className="w-5 h-5" checked={msOpts.showDates} onChange={(e) => setMsOpts((o) => ({ ...o, showDates: e.target.checked }))} />
            Show the date each was reached
          </label>
          <MilestonePicker status={msImport.status} rows={msRows} picks={msPicks} windowKey={msWindow} search={msSearch}
            onWindow={setMsWindow} onSearch={setMsSearch} onToggle={toggleMilestone} onTickShown={tickShownMilestones}
            onClear={() => setMsPicks([])} onLoad={loadMilestones} />
        </div>
      ),
    } : null
    const mPalettes = [
      { key: 'club', label: 'Club', color: orgAccent(settings) },
      ...Object.entries(PALETTES).map(([key, pal]) => ({ key, label: pal.name, color: pal.accent })),
    ]
    return (
      <>
        <SocialBackgroundDefs />
        <MobileQuickPost
          moduleLogo={moduleBrand('socials').logo} clubName={settings?.name}
          W={W} H={H} content={previewContent} fontStyle={fontStyle} fill={canvasFill}
          types={visibleTabs.map((t) => ({ key: t.key, label: t.label }))} activeType={activeTab} onPickType={switchTab}
          fields={mFields} extra={mExtra} palettes={mPalettes} paletteKey={paletteKey} onPickPalette={setPaletteKey}
          onExport={handleExport} exporting={exporting} onSaveDraft={saveCurrentTemplate}
          onFullEditor={() => setForceFullEditor(true)}
        />
      </>
    )
  }

  // ─── Start screen ─────────────────────────────────────────────────────────
  // A bare /admin/social-post (no ?type / ?template) shows the first-run post
  // picker; a deep link that names a type or template goes straight to editing.
  const entryParams = new URLSearchParams(location.search)
  const showStart = !entryParams.has('type') && !entryParams.has('template')
  if (showStart) {
    const startTypes = visibleTabs.map((t) => ({
      key: t.key, label: t.label, icon: TAB_ICON[t.key],
      count: TEMPLATES.filter((x) => TAB_MAP[x.id] === t.key).length,
    }))
    const openType = (typeKey) => { switchTab(typeKey); navigate(`/admin/social-post?type=${typeKey}`) }
    // "Continue" resumes the post type you had open last (its in-session work is
    // still in state; the type + look also persist across reloads).
    const lastType = TABS.find((t) => t.key === activeTab)
    return (
      <StartScreen
        types={startTypes}
        club={{ name: settings?.name, subtitle: settings?.home_ground || settings?.home_venue || '', logo: team.logo }}
        moduleLogo={moduleBrand('socials').logo}
        savedTemplates={savedTemplates}
        layoutLabel={layoutLabel}
        syncState={templateSync}
        lastType={lastType ? { key: lastType.key, label: lastType.label } : null}
        onPick={openType}
        onResume={() => navigate(`/admin/social-post?type=${activeTab}`)}
        onApplyTemplate={(tpl) => { applyTemplate(tpl); navigate(`/admin/social-post?template=${tpl.key}`) }}
        onExit={() => navigate(isAssoc ? '/admin/association' : '/admin')}
      />
    )
  }

  // ─── Editor shell scaffolding ────────────────────────────────────────────
  // Add a freeform block to the layer being edited: the standalone canvas on the
  // Blank tab, else the overlay on top of a real template (turning on Custom
  // Edit so it shows).
  const addBlock = (type, opts = {}) => {
    if (!isBlankTab && !customOn) setCustomEdit(true)
    const target = isBlankTab ? canvas : overlay
    record(`Add ${type}`)
    return target.add(type, opts)
  }

  // Pull a saved BetterSelect XI into the lineup post (players + captain / keeper
  // + match + opponent), mirroring the Selection page's "share to social" handoff.
  const loadLineupFromSelection = async (fixtureId) => {
    if (!fixtureId) return
    setLineupLoad('loading')
    try {
      const d = await api.bsGetSelection(fixtureId)
      const lineup = (d.lineup || []).slice().sort((a, b) => (a.batting_order || 999) - (b.batting_order || 999))
      const byId = {}; allPlayers.forEach((p) => { byId[p.id] = p })
      const poolById = {}; (d.pool || []).forEach((p) => { poolById[p.id] = p })
      const picked = lineup.map((l) => {
        const player = byId[l.player_id]
        if (!player) return null
        const pp = poolById[l.player_id]
        return { player, role: IS_AFL ? ((pp?.skill_positions?.[0]) || '') : socialRole({ ...player, ...(pp || {}) }), captain: !!l.is_captain, viceCaptain: false, keeper: !!l.is_wicket_keeper }
      }).filter(Boolean)
      setSelectedPlayers(picked)
      setWatchDate(matchDayIso(d.fixture?.played_on))
      checkDebuts(picked, d.fixture?.played_on || null)
      const fx = d.fixture
      if (fx) {
        setMatch((m) => ({ ...m, competition: fx.grade_name || fx.grade || m.competition, round: fx.round || m.round, venue: fx.venue || m.venue, date: fx.played_on || m.date, time: fx.start_time || m.time }))
        if (fx.opponent_name) setOpponent((o) => ({ ...o, name: fx.opponent_name }))
        const tn = teamHeadline(
          (fx.home_away === 'AWAY' ? fx.away_team : fx.home_team) || '',
          settings?.name, fx.grade_name || fx.grade || match.competition)
        if (tn) setHeadline(tn)
      }
      setLineupLoad(`ok:${picked.length}`)
    } catch (e) { setLineupLoad(`err:${e?.message || 'Failed to load'}`) }
  }

  // Pull a Play.Cricket-published team list into the lineup post instead — the
  // match's full lineup (both teams, ours already flagged/linked) is already
  // in `fx` from the source-panel list, so no extra fetch is needed. A player
  // we hold gets their full roster record (photo, role); an unregistered
  // fill-in or a redacted junior still renders using their live-feed name.
  const loadLineupFromPlayCricket = (fx) => {
    if (!fx) return
    const ourTeam = (fx.teams || []).find((t) => t.is_ours)
    const oppTeam = (fx.teams || []).find((t) => !t.is_ours)
    if (!ourTeam || !ourTeam.players?.length) { setLineupLoad('err:No published side for this match yet'); return }
    const byId = {}; allPlayers.forEach((p) => { byId[p.id] = p })
    const picked = ourTeam.players.map((p) => {
      const player = p.player_id ? byId[p.player_id] : null
      const fallback = { id: p.participant_id, display_name: p.name }
      return {
        player: player || fallback,
        role: IS_AFL ? '' : p.is_wicket_keeper ? 'WK' : socialRole(player),
        captain: !!p.is_captain,
        viceCaptain: false,
        keeper: !!p.is_wicket_keeper,
      }
    })
    setSelectedPlayers(picked)
    setWatchDate(matchDayIso(fx.date))
    checkDebuts(picked, fx.date || null)
    setMatch((m) => ({ ...m, competition: fx.grade || m.competition, round: fx.round || m.round, venue: fx.venue || m.venue, date: fx.date || m.date, time: fx.time || m.time }))
    if (oppTeam?.club || oppTeam?.name) setOpponent((o) => ({ ...o, name: oppTeam.club || oppTeam.name || o.name, logo: oppTeam.logo_url || o.logo }))
    const tn = teamHeadline(ourTeam.name || ourTeam.club || '', settings?.name, fx.grade_name || fx.grade || match.competition)
    if (tn) setHeadline(tn)
    setLineupLoad(`ok:${picked.length}`)
  }

  // Workspace lineup: one side of a grade round match, picked in the Data step.
  // Nobody is a roster record, so the side's crest stands in for photos.
  const loadLineupFromCompetition = (fx, side) => {
    if (!fx || !side?.players?.length) { setLineupLoad('err:No published side for this match yet'); return }
    const other = (fx.teams || []).find((t) => t.id !== side.id)
    const picked = side.players.map((p) => ({
      player: { id: p.participant_id, display_name: p.name },
      role: p.is_wicket_keeper ? 'WK' : 'BAT',
      captain: !!p.is_captain, viceCaptain: false, keeper: !!p.is_wicket_keeper,
    }))
    setSelectedPlayers(picked)
    setCompTeam({ name: side.label || tidyClubName(side.club || side.name), logo: side.logo_url || null, monogram: '' })
    if (other) setOpponent((o) => ({ ...o, name: other.label || tidyClubName(other.club || other.name) || o.name, logo: other.logo_url || null, logoAlt: null }))
    setMatch((m) => ({ ...m, competition: (fx.grade || m.competition || '').toUpperCase(), round: fx.round || m.round, venue: fx.venue || m.venue, date: fx.date || m.date, time: fx.time || m.time }))
    setLineupLoad(`ok:${picked.length}`)
  }

  // Media library handlers (optimistic upload, then swap in the stored URL).
  // `use` puts the stored asset straight onto the post — what an edited image
  // coming back from the background remover wants, where a bulk drop of ten
  // photos does not.
  const uploadMedia = async (files, { use = false } = {}) => {
    for (const f of files) {
      if (!f) continue
      const tmpId = `tmp_${Date.now()}_${Math.round(Math.random() * 1e6)}`
      const tmpUrl = URL.createObjectURL(f)
      setMediaAssets((a) => [{ id: tmpId, name: f.name, url: tmpUrl, _tmp: true }, ...a])
      try {
        const saved = await api.uploadSocialMedia(f)
        setMediaAssets((a) => a.map((x) => (x.id === tmpId ? saved : x)))
        if (use) useMediaAsset(saved)
      } catch {
        setMediaAssets((a) => a.filter((x) => x.id !== tmpId))
        // The upload failed but the edit is real work — keep it on the post
        // from the local blob rather than throwing it away.
        if (use) useMediaAsset({ id: tmpId, name: f.name, url: tmpUrl })
      }
    }
  }
  const useMediaAsset = (asset) => {
    const sel = layer.selIds.length === 1 ? layer.items.find((it) => it.id === layer.selIds[0]) : null
    if (sel && sel.type === 'image') { record('Replace image'); layer.update(sel.id, { src: asset.url, srcName: asset.name }) }
    else addBlock('image', { src: asset.url, srcName: asset.name })
  }
  // Same optimistic-upload shape as uploadMedia above, tagged kind='background'
  // so it lands in the club's small background library instead of the general
  // Photos pool. Newly uploaded backgrounds are applied immediately — a club
  // uploading their own image almost always wants to see it applied, not
  // just filed away.
  const uploadBgAsset = async (files) => {
    for (const f of files) {
      if (!f) continue
      const tmpId = `tmp_${Date.now()}_${Math.round(Math.random() * 1e6)}`
      const tmpUrl = URL.createObjectURL(f)
      setBgAssets((a) => [{ id: tmpId, name: f.name, url: tmpUrl, _tmp: true }, ...a])
      try {
        const saved = await api.uploadSocialMedia(f, 'background')
        setBgAssets((a) => a.map((x) => (x.id === tmpId ? saved : x)))
        setBgStyle('custom-image')
        setBgCustomUrl(saved.url)
      } catch { setBgAssets((a) => a.filter((x) => x.id !== tmpId)) }
    }
  }
  const useBgAsset = (asset) => { setBgStyle('custom-image'); setBgCustomUrl(asset.url) }
  // Match Day Card: a photo or logo uploaded here is stored in the club's library
  // and becomes the card's default straight away, so the next lineup opens with it.
  const uploadCardImage = async (file, field) => {
    if (!file) return
    setCardUploadError('')
    try {
      const saved = await api.uploadSocialMedia(file, field === 'bgUrl' ? 'background' : undefined)
      if (field === 'bgUrl') setBgAssets((a) => [saved, ...a])
      else setMediaAssets((a) => [saved, ...a])
      patchLineupCard({ [field]: saved.url })
    } catch (e) {
      setCardUploadError(e?.message || 'That upload did not go through. Try again.')
    }
  }
  const deleteBgAsset = async (asset) => {
    setBgAssets((a) => a.filter((x) => x.id !== asset.id))
    if (bgCustomUrl === asset.url) { setBgStyle('none'); setBgCustomUrl(null) }
    try { await api.deleteSocialMedia(asset.id) } catch { /* asset stays removed locally */ }
  }
  const pickImageForItem = (itemId) => { pendingImgItem.current = itemId; blankImgInputRef.current?.click() }
  // Bring the club's own design (a PNG or JPG exported from Canva) in as the
  // bottom layer of the blank canvas. It is stored in the club's library, never
  // kept as a blob: a blob would die with the tab and the saved template would
  // come back without its picture. A failed upload says so and changes nothing.
  const uploadDesign = async (file) => {
    if (!file) return
    if (!/^image\/(png|jpeg|webp)$/.test(file.type)) {
      flashNote({ warn: true, text: `“${file.name}” is not a PNG, JPG or WebP. In Canva, choose Share, Download, then PNG or JPG.`, tool: 'content' }, 12000)
      return
    }
    setDesignBusy(true)
    try {
      const dims = await new Promise((resolve) => {
        const url = URL.createObjectURL(file)
        const img = new Image()
        img.onload = () => { resolve({ w: img.naturalWidth, h: img.naturalHeight }); URL.revokeObjectURL(url) }
        img.onerror = () => { resolve(null); URL.revokeObjectURL(url) }
        img.src = url
      })
      const saved = await api.uploadSocialMedia(file)
      setMediaAssets((a) => [saved, ...a])
      record('Add your design')
      canvas.setItems((its) => withDesign(its, saved.url, file.name, W, H))
      // The picture fills the post edge to edge, so a different shape is cropped.
      // Say so, with the size that would not be.
      const off = dims && Math.abs(dims.w / dims.h - W / H) > 0.02
      flashNote(off
        ? { warn: true, text: `Your design is ${dims.w}×${dims.h}, this post is ${W}×${H}, so the edges are cropped. In Canva, resize to ${W}×${H} and upload it again to keep everything.`, tool: 'content' }
        : { text: 'Your design is the bottom layer, locked. Add Club data, text or sponsors on top, then Save as template.', tool: 'content' }, 12000)
    } catch (e) {
      flashNote({ warn: true, text: `Your design did not upload (${e?.message || 'no answer from the server'}). Images over 5 MB are refused: export from Canva as JPG, or at a smaller size, and try again.`, tool: 'content' }, 14000)
    } finally {
      setDesignBusy(false)
    }
  }
  // A template file from the BetterCricket Canva app: the design with the field
  // words taken out, plus where each field sits and how it is styled. It becomes
  // the locked design and one bound text block per field, ready for the players.
  // Nothing changes if the file or its picture cannot be used.
  // Stores a picture that arrived inside a template (a data URL) in the club's library.
  // Returns its address, or null if it could not be kept (the caller says so and carries on).
  const keepTemplatePicture = async (dataUrl, name) => {
    if (typeof dataUrl !== 'string' || !/^data:image\/(png|jpeg|webp);base64,/.test(dataUrl)) return null
    try {
      const blob = await (await fetch(dataUrl)).blob()
      const ext = blob.type === 'image/jpeg' ? 'jpg' : blob.type === 'image/webp' ? 'webp' : 'png'
      const saved = await api.uploadSocialMedia(new File([blob], `${name}.${ext}`, { type: blob.type }))
      setMediaAssets((a) => [saved, ...a])
      return saved.url
    } catch { return null }
  }
  // A template from the BetterCricket Canva app, as pasted text. The file says where it goes:
  // a line up becomes the "Your template" layout on the Lineup tab (so the Data tab, the players
  // and the match details all link up), anything else the Blank canvas. Nothing changes if the
  // text cannot be used. Resolves true when the import went ahead.
  const importTemplateText = async (text) => {
    if (!text || !String(text).trim()) {
      flashNote({ warn: true, text: 'There is no template text to import. Copy it from the BetterCricket Canva app first.', tool: 'content' }, 10000)
      return false
    }
    setDesignBusy(true)
    try {
      const parsed = parseTemplateFile(text)
      if (parsed.error) { flashNote({ warn: true, text: parsed.error, tool: 'content' }, 14000); return false }
      const warnings = templateWarnings(parsed, { clubStyle })
      // The pictures the designer used (the background, a picture panel) are kept as real pictures.
      let designUrl = null
      if (parsed.background) {
        designUrl = await keepTemplatePicture(parsed.background, `${parsed.name} background`)
        if (!designUrl) warnings.push('The background picture could not be saved (it may be over 5 MB or not a PNG, JPG or WebP), so the post uses your own background.')
      }
      for (const [i, p] of parsed.panels.entries()) {
        if (!p.image) continue
        p.imageUrl = await keepTemplatePicture(p.image, `${parsed.name} panel ${i + 1}`)
        if (!p.imageUrl) warnings.push(`The picture for panel ${i + 1} could not be saved, so it is drawn as a plain panel in your accent colour.`)
      }
      for (const [i, p] of parsed.pictures.entries()) {
        p.imageUrl = await keepTemplatePicture(p.image, `${parsed.name} picture ${i + 1}`)
        if (!p.imageUrl) warnings.push(`The picture ${i + 1} on the design could not be saved (it may be over 5 MB), so it is left out.`)
      }
      // The post takes the template's shape when it is one BetterPosts makes.
      const shape = POST_SIZES.find((z) => z.w === parsed.canvas.w && z.h === parsed.canvas.h)
      if (shape) setPostSize(shape.key)
      else warnings.push(`The template is ${parsed.canvas.w}×${parsed.canvas.h}, which is not a BetterPosts size, so it stays on ${W}×${H} and the design is cropped to fit.`)
      const target = shape || { w: W, h: H }
      // Every cricket post type has a layout of its own; a general template (or any, in the football build) is a Blank canvas.
      const customId = IS_AFL ? null : CUSTOM_LAYOUTS[parsed.postType] || null
      const toCustom = !!customId
      const build = (keep) => itemsFromTemplate(parsed, { designUrl, designName: `${parsed.name} background`, width: target.w, height: target.h, keep, clubStyle })
      if (toCustom) {
        overlayHistory.commit('Import template')
        // Importing again into the same layout updates it; coming from another layout starts clean
        // (the post's own sponsor grid is kept either way).
        // A template starts with the post's own extras off (crest watermark, texture, background word):
        // the Canva design is the look, and the club turns anything back on under Design.
        if (templateId !== customId) { setBgLogoOn(false); setBgStyle('none'); setBgBigText('') }
        overlay.setItems(build(templateId === customId ? overlay.items : overlay.items.filter((it) => it.type === 'sponsors')))
        overlay.setSelIds([])
        setTemplateId(customId)
        setCustomEdit(false)
        setTool(DATA_TABS.includes(parsed.postType) ? 'source' : 'content')
      } else {
        canvasHistory.commit('Import template')
        canvas.setItems(build(templateId === 'BL1' ? canvas.items : []))
        canvas.setSelIds([])
        if (templateId !== 'BL1') { setTemplateId('BL1'); setCustomEdit(false) }
      }
      const slots = boundSlotCount([...parsed.fields.filter((f) => f.bind)])
      const bound = parsed.fields.filter((f) => f.bind).length
      const parts = [
        `${bound} field${bound === 1 ? '' : 's'}`,
        ...(slots ? [`${slots} player place${slots === 1 ? '' : 's'}`] : []),
        ...(parsed.texts.length ? [`${parsed.texts.length} fixed word${parsed.texts.length === 1 ? '' : 's'}`] : []),
        ...(parsed.pictures.some((p) => p.imageUrl) ? [`${parsed.pictures.filter((p) => p.imageUrl).length} picture${parsed.pictures.filter((p) => p.imageUrl).length === 1 ? '' : 's'}`] : []),
        ...(parsed.panels.length ? [`${parsed.panels.length} panel${parsed.panels.length === 1 ? '' : 's'}${parsed.panels.some((p) => !p.imageUrl) ? ' (recolour a plain panel with its colour swatches)' : ''}`] : []),
      ]
      flashNote({
        warn: warnings.length > 0,
        text: `Imported “${parsed.name}” as ${toCustom ? `a ${TABS.find((t) => t.key === parsed.postType)?.label || 'post'} layout called “Your template”` : 'a Blank canvas post'}: ${parts.join(', ')}. ${clubStyle ? 'Colours and fonts come from your club, so changing your palette or font restyles it. ' : ''}${toCustom ? (IMPORT_NEXT_STEP[parsed.postType] || '') : 'Add the players, opponent and match details in the panels on the left.'}${warnings.length ? ` ${warnings.join(' ')}` : ''}`,
        tool: toCustom && DATA_TABS.includes(parsed.postType) ? 'source' : 'content',
      }, 18000)
      return true
    } catch (e) {
      flashNote({ warn: true, text: `That template did not import (${e?.message || 'it could not be read'}). Nothing was changed.`, tool: 'content' }, 14000)
      return false
    } finally {
      setDesignBusy(false)
    }
  }
  // Crop / remove the background on the image ALREADY in a block. The hero
  // photo and sponsor logos have had this since they were built; an image block
  // only ever got the editor on the way in (replace), so an uploaded PNG that
  // turned out to have a white background could not be cleaned up in place.
  const editImageForItem = (itemId) => {
    const it = layer.items.find((x) => x.id === itemId)
    if (it?.src) setEditor({ key: 'blankimg', itemId, source: it.src })
  }
  // The same editor for a club-library asset. The cleaned-up version is stored
  // as a NEW asset rather than overwriting: the original may already be on a
  // post somebody has not re-exported, and a cut-out is rarely a replacement
  // for every use of the picture.
  const editLibraryAsset = (asset) => { if (asset?.url) setEditor({ key: 'libraryimg', source: asset.url, assetName: asset.name }) }

  // The saved template this post came from, while its layout is still open.
  const activeTemplate = savedTemplates.find((t) => t.key === activeTemplateKey && t.templateId === templateId) || null
  const openSaveDialog = () => { setTemplateError(null); setSaveDialogOpen(true) }
  // Save as new is the default and never touches the template you started
  // from; updating it is a separate, explicit choice.
  const onSaveDialog = ({ name, asNew }) => {
    const typed = (name || '').trim()
    if (!asNew && activeTemplate) return saveCurrentTemplate({ name: typed, updateKey: activeTemplate.key })
    const clash = activeTemplate && typed.toLowerCase() === activeTemplate.name.toLowerCase()
    return saveCurrentTemplate({ name: clash ? `${typed} (copy)` : typed })
  }

  const clubName = settings?.name || 'Club'
  const headerLeft = (
    <>
      <button onClick={() => navigate(isAssoc ? '/admin/association' : '/admin')} title={isAssoc ? 'Back to BetterAssociation' : 'Exit to admin'} className="w-7 h-7 grid place-items-center rounded-md text-pb-faint hover:text-pb-text transition-colors"><Icon name="back" size={16} /></button>
      <button onClick={() => navigate('/admin/social-post')} title="What are you posting? — start over"
        className="hidden sm:flex items-center gap-1.5 px-2.5 h-8 rounded-md border pb-hairline2 text-pb-dim hover:text-pb-text hover:border-pb-accent transition-colors">
        <Icon name="overview" size={14} /><span className="font-mono text-[9px] tracking-wide2 uppercase">Posts</span>
      </button>
      <span className="w-px h-5 bg-pb-hairline" />
      <span className="flex items-center gap-2 min-w-0">
        {team.logo
          ? <img src={team.logo} alt="" className="w-[26px] h-[26px] rounded object-contain shrink-0 bg-pb-surface2" />
          : <span className="w-[26px] h-[26px] rounded grid place-items-center font-mono text-[11px] bg-pb-surface2 text-pb-dim shrink-0">{deriveShort(clubName).slice(0, 2)}</span>}
        <span className="font-mono text-[9px] text-pb-faint uppercase truncate max-w-[110px] hidden lg:block">{clubName}</span>
      </span>
      <span className="w-px h-5 bg-pb-hairline hidden sm:block" />
      <ModuleLockup name="BetterPosts" logo={moduleBrand('socials').logo} accent="#EC4899" />
    </>
  )

  // Every post type across the top — replaces the old dropdown.
  const tabBar = visibleTabs.map((t) => {
    const on = activeTab === t.key
    return (
      <button key={t.key} onClick={() => switchTab(t.key)}
        className={`shrink-0 flex items-center gap-1.5 px-3 h-8 rounded-md font-mono text-[10px] tracking-wide2 uppercase whitespace-nowrap transition-colors ${
          on ? 'text-pb-accent' : 'text-pb-faint hover:text-pb-dim'
        }`}
        style={on ? { background: 'color-mix(in srgb, var(--pb-accent) 12%, transparent)' } : undefined}>
        <Icon name={TAB_ICON[t.key] || 'sheet'} size={14} />{t.label}
      </button>
    )
  })
  const headerRight = (
    <>
      <span className="flex items-center gap-1">
        <button onClick={history.undo} disabled={!history.canUndo} title="Undo (⌘Z)"
          className="w-7 h-7 grid place-items-center rounded-md text-pb-dim hover:text-pb-text disabled:opacity-30 disabled:hover:text-pb-dim transition-colors"><Icon name="reset" size={15} /></button>
        <button onClick={history.redo} disabled={!history.canRedo} title="Redo (⇧⌘Z)"
          className="w-7 h-7 grid place-items-center rounded-md text-pb-dim hover:text-pb-text disabled:opacity-30 disabled:hover:text-pb-dim transition-colors"><Icon name="reset" size={15} style={{ transform: 'scaleX(-1)' }} /></button>
        <span className="font-mono text-[8px] tracking-wide2 uppercase text-pb-faintest w-11 leading-tight">{history.depth} step{history.depth === 1 ? '' : 's'}</span>
      </span>
      <span className="w-px h-5 bg-pb-hairline" />
      {exportError && <span className="text-pb-red text-[10px] font-mono truncate max-w-[140px]">{exportError}</span>}
      <button onClick={handleReset} title="Reset the fields for this post type"
        className="px-2.5 h-8 rounded-md border pb-hairline2 font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text transition-colors">↺ RESET</button>
      {/* See the finished post with none of the editing chrome on it — and
          every page of a carousel at once, which the canvas can't show. */}
      <button onClick={() => setPreviewOpen(true)} data-testid="open-preview"
        title={postPages.length > 1 ? `Preview all ${postPages.length} pages` : 'Preview this post full size'}
        className="px-3 h-8 rounded-md border pb-hairline2 font-mono text-[10px] tracking-wide2 text-pb-dim hover:text-pb-text hover:border-pb-accent transition-colors">
        ◉ PREVIEW{postPages.length > 1 ? ` (${postPages.length})` : ''}
      </button>
      <TemplatesMenu templates={savedTemplates} activeKey={activeTemplate?.key} layoutLabel={layoutLabel}
        syncState={templateSync} onApply={applyTemplate} onDelete={deleteTemplate} />
      <button onClick={openSaveDialog} title="Save this post as a reusable template" data-testid="save-as-template"
        className="px-3 h-8 rounded-md border pb-hairline2 font-mono text-[10px] tracking-wide2 text-pb-dim hover:text-pb-text hover:border-pb-accent transition-colors">SAVE AS TEMPLATE</button>
      {!IS_AFL && !((isBlankTab && pages.count > 1) || roundPagesOn || scSplitOn || seasonPagesOn) && (
        <button onClick={handleSaveToClubRoom} disabled={savingToClubRoom || !!watchBlock} title={watchBlock ? `${watchBlock}. Check the Milestone watch under Players, or switch it off.` : 'Add this post to the Club Room Mode TV slideshow'}
          className="px-3 h-8 rounded-md border pb-hairline2 font-mono text-[10px] tracking-wide2 text-pb-dim hover:text-pb-text hover:border-pb-accent transition-colors disabled:opacity-60">
          {savingToClubRoom ? 'SAVING…' : clubRoomSaved ? '✓ SAVED' : 'SAVE TO CLUB ROOM'}
        </button>
      )}
      <button onClick={handleExport} disabled={exporting || !!watchBlock} data-testid="download-png"
        title={watchBlock ? `${watchBlock}. Check the Milestone watch under Players, or switch it off.` : undefined}
        className="px-3.5 h-8 rounded-md font-mono text-[10px] tracking-wide2 disabled:opacity-60 transition-colors"
        style={{ background: 'var(--pb-accent)', color: 'var(--pb-bg)' }}>{exporting ? 'EXPORTING…' : (isBlankTab && pages.count > 1 ? `↓ ${pages.count} SLIDES` : roundPagesOn ? `↓ ${roundPage.count} SLIDES` : seasonPagesOn ? `↓ ${seasonDeck.length} SLIDES` : scSplitOn ? '↓ 2 SLIDES' : '↓ DOWNLOAD PNG')}</button>
    </>
  )

  const panelMeta = {
    source: DATA_TABS.includes(activeTab) ? 'pull it first' : 'nothing to pull',
    design: `${tabTemplates.length} layout${tabTemplates.length === 1 ? '' : 's'}`,
    content: 'this post', data: 'live', brand: 'colour · type',
    photos: `club library · ${mediaAssets.length}`,
    text: 'add words', elements: 'add shapes',
    layers: `${layerStack.length} layer${layerStack.length === 1 ? '' : 's'}`,
  }[tool] || ''

  const renderCanvas = ({ availW, availH }) => {
    const scale = Math.max(0.05, Math.min(availW / W, availH / H, 1))
    const pw = Math.round(W * scale), ph = Math.round(H * scale)
    return (
      <div className="relative">
        {isBlankTab && (
          <PageStrip count={pages.count} index={pages.index}
            onGoTo={pages.goTo} onAdd={pages.add} onDuplicate={pages.duplicate} onRemove={pages.remove} />
        )}
        {isRoundTab && (
          // Derived pages: rows re-spread evenly whenever the count changes, so
          // adding/removing a page never edits the rows themselves.
          <PageStrip count={roundPage.count} index={roundPage.idx}
            onGoTo={(i) => patchRoundPages(tmpl.kind, { idx: i })}
            onAdd={() => patchRoundPages(tmpl.kind, { count: roundPage.count + 1 })}
            onRemove={() => patchRoundPages(tmpl.kind, { count: roundPage.count - 1 })}
            fixed={!!assocSlides} />
        )}
        {seasonPagesOn && (
          // The deck's slides, in the order set in Data; adding or taking one off is done there.
          <PageStrip count={seasonDeck.length} index={seasonIdx} onGoTo={goSeasonPage} fixed />
        )}
        {scSplitOn && (
          // Always exactly 2 pages — the batted-first team, then the chasing
          // team — so nothing to add or remove, just switch between them.
          <PageStrip count={2} index={scSplitIdx} onGoTo={setScSplitIdx} fixed />
        )}
        {/* A press that reaches this box was not on a block: blocks, their
            handles and the quick toolbar all stop propagation. So it is a
            click on the empty canvas or the layout, and clears the selection.
            It has to live here, not on BlankCanvas: a layout's blocks layer is
            pass-through, so its own root never sees the click. */}
        <div onPointerDown={() => { if (layer.selIds.length) layer.deselect() }}
          style={{ width: pw, height: ph, overflow: 'hidden', borderRadius: 6, background: '#080808', boxShadow: '0 24px 60px rgba(0,0,0,.55)' }}>
          <div style={{ ...fontStyle, transform: `scale(${scale})`, transformOrigin: 'top left', width: W, height: H, pointerEvents: showBlankTools ? 'auto' : 'none', position: 'relative', background: canvasFill }}>
            {bgActive && <SocialBackground variant={bgStyle} colors={bgResolvedColors} size={W} height={H} style={{ position: 'absolute', inset: 0 }} {...bgExtraProps} />}
            {/* On a built-in layout the blocks are drawn inside it, in among
                its own elements, so there is nothing to stack around it here. */}
            {isBlankTab ? (
              <BlankCanvas team={team} palette={templatePalette} items={canvas.items} data={blankData}
                interactive scale={scale} selectedIds={canvas.selIds}
                onSelect={canvas.select} onDeselect={canvas.deselect} onPatchMany={(map) => canvas.patchMany(releaseSponsorAuto(canvas.items, map))}
                onGestureStart={() => record('Move block')} onDuplicate={hDuplicate} onRemove={hRemove} />
            ) : templateNode({ interactive: true, scale })}
          </div>
        </div>
        <div className="mt-2 flex items-center justify-between gap-3" style={{ width: pw }}>
          <span className="font-mono text-[9px] tracking-wide2 uppercase text-pb-faintest">{W} × {H} · {Math.round(scale * 100)}% · {isBlankTab && pages.count > 1 ? `PAGE ${pages.index + 1} OF ${pages.count} · CAROUSEL` : roundPagesOn ? `PAGE ${roundPage.idx + 1} OF ${roundPage.count} · CAROUSEL` : seasonPagesOn ? `PAGE ${seasonIdx + 1} OF ${seasonDeck.length} · CAROUSEL` : scSplitOn ? `PAGE ${scSplitIdx + 1} OF 2 · INSTAGRAM SQUARES` : sizeApplies ? `${activeSize.label.toUpperCase()} · ${activeSize.sub}` : 'SINGLE POST'}</span>
          <span className="font-mono text-[9px] tracking-wide2 uppercase text-pb-faintest">{showBlankTools ? 'DRAG TO MOVE · SHIFT-CLICK FOR SEVERAL' : ''}</span>
        </div>
      </div>
    )
  }

  const inspectorNode = (
    <SelectionInspector
      items={layer.items} selIds={layer.selIds}
      onUpdate={hUpdate} onReorder={hStep}
      onDuplicate={hDuplicate} onRemove={hRemove} onAlign={hAlign}
      palette={themedPalette} players={allPlayers} onPickImage={pickImageForItem} onEditImage={editImageForItem}
      onSendTo={hSendTo} layoutName={!isBlankTab ? tmpl.name : null}
      onOpenSponsors={() => setTool('sponsors')}
      onOpenEffects={() => setTool('effects')}
    />
  )

  // ── Sponsors panel ─────────────────────────────────────────────────────────
  const sponsorBlock = sponsorTarget.items.find((it) => it.type === 'sponsors') || null
  const sponsorsForPanel = adminSponsors.map((sp) => ({
    id: sp.id, name: sp.name, url: sponsorLogoUrl(sp),
    tierLabel: sp.tier ? String(sp.tier).toUpperCase() : null,
  }))
  const pickSponsors = (ids) => {
    if (sponsorBlock) {
      // Taking the last sponsor off goes through the same confirm as deleting the block.
      if (!ids.length) { hRemove(sponsorBlock.id); return }
      record('Change sponsors')
      // The Match Day Card's bar is as tall as its logos need, so a grid still
      // sitting where the layout put it follows the bar. One somebody moved stays.
      let follow = null
      // The Glass Card's slot is wider for more logos, the same way.
      if (['T12', 'RS7', 'T13', 'C5', 'RS8', 'RR8'].includes(templateId)) {
        const was = sponsorSlotFor(templateId, W, H, (sponsorBlock.sponsorIds || []).length || 1, slotOpts)
        if (['x', 'y', 'w', 'h'].every((k) => sponsorBlock[k] === was[k])) {
          const { x, y, w, h } = sponsorSlotFor(templateId, W, H, ids.length, slotOpts)
          follow = { x, y, w, h }
        }
      }
      sponsorTarget.patchMany(releaseSponsorAuto(sponsorTarget.items, { [sponsorBlock.id]: { sponsorIds: ids, ...follow } }))
      return
    }
    if (!ids.length) return
    delete sponsorDismissed.current[sponsorKey]
    const geo = sponsorSlotFor(templateId, W, H, ids.length, slotOpts)
    record('Add sponsors')
    sponsorTarget.setItems((its) => [...its, newBlankItem('sponsors', { ...geo, sponsorIds: ids })])
  }
  // Moving the Glass Card moves the free end of the photo, so a sponsor grid still
  // sitting where the layout put it goes with it. One somebody moved stays.
  const changeGlassPosition = (position) => {
    if (position === glassLook.position) return
    if (sponsorBlock) {
      const n = (sponsorBlock.sponsorIds || []).length || 1
      const was = sponsorSlotFor('RS7', W, H, n, { position: glassLook.position })
      if (['x', 'y', 'w', 'h'].every((k) => sponsorBlock[k] === was[k])) {
        record('Move scorecard')
        sponsorTarget.patchMany({ [sponsorBlock.id]: sponsorSlotFor('RS7', W, H, n, { position }) })
      }
    }
    patchGlassLook({ position })
  }
  const useDefaultSponsors = () => {
    if (!sponsorBlock || !sponsorDefault.ids.length) return
    record('Default sponsors')
    sponsorTarget.patchMany({ [sponsorBlock.id]: { sponsorIds: sponsorDefault.ids, ...sponsorSlotFor(templateId, W, H, sponsorDefault.ids.length, slotOpts), auto: true } })
  }
  const setSponsorPanel = (panel) => {
    if (!sponsorBlock) return
    record('Sponsor backing')
    sponsorTarget.patchMany({ [sponsorBlock.id]: { panel } })
  }
  const editSponsorsOnPost = () => {
    if (!sponsorBlock) return
    if (!isBlankTab) setCustomEdit(true)
    sponsorTarget.select(sponsorBlock.id)
  }
  // Pin the sponsors on this post to its team or grade, so every later post for
  // it starts with them. The server re-checks the permission.
  const pinSponsors = async (kind) => {
    const name = ((kind === 'teams' ? headline : match.competition) || '').trim()
    if (!name || !sponsorBlock) return
    setSponsorPin('saving')
    try {
      const cur = await api.adminGetPostDefaults()
      const next = { teams: { ...(cur.assignments?.teams || {}) }, grades: { ...(cur.assignments?.grades || {}) } }
      next[kind][name] = sponsorBlock.sponsorIds
      await api.adminPutPostDefaults(next)
      setSponsorPin(`saved:${kind}`)
    } catch (e) {
      setSponsorPin(`err:${e?.message || 'Could not save that'}`)
    }
  }
  const sponsorsPanel = (
    <SponsorsPanel
      sponsors={sponsorsForPanel} block={sponsorBlock} defaultInfo={sponsorDefault}
      context={{ team: headline, grade: match.competition }} squares={scSplitOn}
      onPick={pickSponsors} onPanel={setSponsorPanel} onUseDefault={useDefaultSponsors}
      onEditOnPost={editSponsorsOnPost} onRemove={() => sponsorBlock && hRemove(sponsorBlock.id)}
      onPin={pinSponsors} pinState={sponsorPin}
    />
  )

  const photosPanel = (
    <MediaLibraryPanel
      assets={mediaAssets} onUpload={uploadMedia} onUseAsset={useMediaAsset} onEditAsset={editLibraryAsset} onAddEmptyFrame={() => addBlock('image')}
      players={allPlayers} onAddPlayerPhoto={(pid) => addBlock('data', { kind: 'playerphoto', playerId: pid })}
      onAddBrandLockup={() => addBlock('brand')}
      sponsors={adminSponsors.map((s) => ({ name: s.name, url: sponsorLogoUrl(s) }))}
      onAddSponsor={(sp) => addBlock('image', { src: sp.url, srcName: sp.name, fit: 'contain' })}
      onAddIcon={(ic) => addBlock('image', { src: ic.dataUri, srcName: ic.name, fit: 'contain', w: 260, h: 260 })}
      accent={activePalette.accent} dark={darkMode}
      club={{ name: settings?.name, logo_url: team.logo }}
    />
  )

  // Player-of-the-match import controls — rendered on the motm source step AND
  // inside the C3 Content section, so the same state drives both.
  const potmPlayers = potmImport.data?.players || []
  const potmSel = potmPlayers[potmImport.playerIdx] || null
  const potmImportControls = (
    <div>
      <div className="flex gap-2">
        <input type="text" value={potmUrlInput}
          onChange={(e) => { setPotmUrlInput(e.target.value); setPotmUrlStatus(null); setPotmPicks(null) }}
          onKeyDown={(e) => e.key === 'Enter' && handlePotmImport()}
          placeholder={IS_AFL ? 'Optional: a BetterFootball match link' : 'Match link from play.cricket.com.au, or a match ID'}
          className="flex-1 min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1.5 text-xs text-pb-text font-mono placeholder:text-pb-faintest" />
        <button onClick={handlePotmImport} disabled={potmUrlStatus === 'loading'}
          className="px-3 py-1.5 rounded text-xs font-mono tracking-wide2 shrink-0 disabled:opacity-50"
          style={{ background: 'var(--pb-accent)', color: 'var(--pb-bg)' }}>
          {potmUrlStatus === 'loading' ? 'Loading…' : 'Fetch'}
        </button>
      </div>
      <p className="text-pb-faintest text-[10px] mt-1.5 leading-relaxed">{LINK_HELP}</p>
      {potmUrlStatus && potmUrlStatus !== 'loading' && (
        <p className={`font-mono text-[9px] mt-1.5 ${potmUrlStatus === 'ok' ? 'text-green-400' : 'text-red-400'}`}>
          {potmUrlStatus === 'ok' ? (IS_AFL ? '✓ Your side ranked by best-on-ground votes' : '✓ Player of the match worked out from the scorecard') : `✗ ${potmUrlStatus}`}
        </p>
      )}
      <MatchPickList picks={potmPicks} onPick={loadPotmMatch} onDismiss={() => setPotmPicks(null)} />
      {potmPlayers.length > 0 && (
        <div className="mt-3 flex flex-col gap-2">
          <Field label="Player (ranked by performance)">
            <select value={potmImport.playerIdx} onChange={(e) => changePotmPlayer(+e.target.value)}
              className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text font-mono">
              {potmPlayers.map((p, i) => <option key={i} value={i}>{potmPlayerLabel(p)}</option>)}
            </select>
          </Field>
          {!IS_AFL && <div className="flex gap-4 flex-wrap">
            {[['bat', 'Batting', 'batting'], ['bowl', 'Bowling', 'bowling'], ['field', 'Fielding', 'fielding']].map(([key, label, block]) => (
              <label key={key} className={`flex items-center gap-1.5 text-xs font-mono ${potmSel?.[block] ? 'text-pb-text cursor-pointer' : 'text-pb-faintest'}`}>
                <input type="checkbox" checked={!!potmImport.include[key]} disabled={!potmSel?.[block]}
                  onChange={() => togglePotmInclude(key)} />
                {label}
              </label>
            ))}
          </div>}
        </div>
      )}
    </div>
  )

  return (
    <>
      <SocialBackgroundDefs />
      <SaveTemplateDialog open={saveDialogOpen} defaultName={activeTab === 'events' && (event.title || '').trim() ? event.title.trim() : `Template ${savedTemplates.length + 1}`}
        activeName={activeTemplate?.name} saving={savingTemplate} error={templateError}
        onSave={onSaveDialog} onClose={() => setSaveDialogOpen(false)} />
      <input ref={blankImgInputRef} type="file" accept="image/png,image/webp,image/jpeg" className="sr-only"
        onChange={(e) => { const f = e.target.files?.[0]; if (f && pendingImgItem.current) setEditor({ key: 'blankimg', itemId: pendingImgItem.current, source: f }); e.target.value = '' }} />
      <PostEditorShell
        headerLeft={headerLeft}
        headerRight={headerRight}
        tool={tool}
        onTool={setTool}
        tabBar={tabBar}
        panelTitle={TOOL_TITLE[tool]}
        panelMeta={panelMeta}
        renderCanvas={renderCanvas}
        inspector={inspectorNode}
        notice={savedNote ? (
          <div data-testid="saved-note" className="shrink-0 flex items-center gap-3 px-3.5 py-2 border-b pb-hairline"
            style={{ background: 'color-mix(in srgb, var(--pb-accent) 10%, var(--pb-surface))' }}>
            <span className="font-mono text-[10px] tracking-wide2 uppercase" style={{ color: savedNote.warn ? 'var(--pb-red)' : 'var(--pb-accent)' }}>{savedNote.warn ? 'Heads up' : 'Saved'}</span>
            <span className="text-[12px] text-pb-text">{savedNote.text}</span>
            {savedNote.to && (
              <button onClick={() => navigate(savedNote.to)} data-testid="saved-note-link"
                className="font-mono text-[10px] tracking-wide2 uppercase underline underline-offset-2 text-pb-dim hover:text-pb-text">{savedNote.linkText || 'Open'}</button>
            )}
            {savedNote.tool && (
              <button onClick={() => { setTool(savedNote.tool); setSavedNote(null) }} data-testid="saved-note-link"
                className="font-mono text-[10px] tracking-wide2 uppercase underline underline-offset-2 text-pb-dim hover:text-pb-text">Show me</button>
            )}
            <span className="flex-1" />
            <button onClick={() => setSavedNote(null)} className="font-mono text-[11px] text-pb-faint hover:text-pb-text px-1">✕</button>
          </div>
        ) : null}
        panel={(
          <div className="flex flex-col gap-4">
            {tool === 'source' && (
              <div className="flex flex-col gap-4">
                <div className="pb-card p-4">
                  <div className="flex items-center gap-2 mb-1.5">
                    <Icon name={TAB_ICON[activeTab] || 'bolt'} size={15} className="text-pb-accent" />
                    <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">{TABS.find((t) => t.key === activeTab)?.label} · data</h2>
                  </div>
                  <p className="text-[11px] text-pb-dim leading-relaxed">{(isAssoc && ASSOC_SOURCE_HELP[activeTab]) || SOURCE_HELP[activeTab] || "This post type has nothing to import — it's all yours to design."}</p>
                </div>

                {isAssoc && ASSOC_PICK_TABS.includes(activeTab) && (
                  <div className="pb-card p-4 flex flex-col gap-3" data-testid="assoc-weekend">
                    <div className="font-mono text-[9px] tracking-wide2 uppercase text-pb-faint">Your grades this weekend</div>
                    <AssociationRoundPicker key={ASSOC_AHEAD_TABS.includes(activeTab) ? 'ahead' : 'done'}
                      mode={ASSOC_AHEAD_TABS.includes(activeTab) ? 'ahead' : 'done'} onPull={pullAssocWeekend}
                      busy={assocPull.busy} status={assocPull.tab === activeTab ? assocPull.status : null}
                      pullLabel={ASSOC_PULL_LABEL[activeTab] || 'Pull all'} />
                    {assocPull.tab === activeTab && assocPull.groups && (
                      <WeekendList kind={activeTab === 'lineup' ? 'lineup' : 'match'} groups={assocPull.groups}
                        onPickSide={loadLineupFromCompetition}
                        onPickMatch={(id) => (activeTab === 'result' ? loadResultMatch(id) : activeTab === 'scorecard' ? loadScorecardMatch(id) : loadPotmMatch(id))} />
                    )}
                    <p className="text-pb-faintest text-[10px] leading-relaxed">{ASSOC_PICK_HELP[activeTab]} Or paste a single link below.</p>
                  </div>
                )}

                {isAssoc && DATA_TABS.includes(activeTab) && (
                  <CrestLibrary version={[fxImport.status, rrImport.status, totwImport.status, resUrlStatus, scUrlStatus, compTeam?.name].join('|')} />
                )}

                {activeTab === 'lineup' && (
                  <div className="pb-card p-4 flex flex-col gap-2">
                    {isAssoc && <CompetitionLineupBox onPick={loadLineupFromCompetition} />}
                    {!IS_AFL && !isAssoc && <div className="flex gap-0.5 p-[3px] rounded-lg bg-pb-surface2 border pb-hairline">
                      {[{ key: 'betterselect', label: 'BetterSelect' }, { key: 'playcricket', label: 'Play.Cricket' }].map((s) => (
                        <button key={s.key}
                          onClick={() => { lineupSourceTouched.current = true; setLineupSourceKind(s.key) }}
                          className={`flex-1 py-1.5 rounded-md font-mono text-[9px] tracking-wide2 uppercase transition-colors ${
                            lineupSourceKind === s.key ? 'bg-pb-surface text-pb-text' : 'text-pb-faint hover:text-pb-dim'
                          }`}>{s.label}</button>
                      ))}
                    </div>}

                    {!isAssoc && lineupSourceKind === 'betterselect' && (<>
                      {sourceFixtures === null && <div className="text-pb-faintest text-[10px] font-mono">Loading your teams…</div>}
                      {Array.isArray(sourceFixtures) && sourceFixtures.length === 0 && (
                        <div className="text-pb-faintest text-[11px] leading-relaxed">No saved teams yet. Pick your XI in BetterSelect, or add players yourself in Content.</div>
                      )}
                      {Array.isArray(sourceFixtures) && sourceFixtures.length > 0 && (
                        <div className="flex flex-col gap-1.5 max-h-[280px] overflow-y-auto">
                          {sourceFixtures.slice(0, 20).map((fx) => (
                            <button key={fx.id} onClick={() => loadLineupFromSelection(fx.id)}
                              className="text-left px-3 py-2 rounded-lg border pb-hairline bg-pb-surface2 hover:border-pb-accent transition-colors">
                              <div className="text-pb-text text-[12px] truncate">v {fx.opponent_name || 'TBC'}</div>
                              <div className="font-mono text-[9px] text-pb-faint">{[fx.grade, fx.round, fx.played_on].filter(Boolean).join(' · ')}</div>
                            </button>
                          ))}
                        </div>
                      )}
                      <button onClick={() => navigate('/admin/betterselect')} className="self-start mt-1 font-mono text-[10px] text-pb-faint hover:text-pb-text">Open BetterSelect →</button>
                    </>)}

                    {!isAssoc && lineupSourceKind === 'playcricket' && (<>
                      {pcFixtures === null && <div className="text-pb-faintest text-[10px] font-mono">Loading published team lists…</div>}
                      {Array.isArray(pcFixtures) && pcFixtures.length === 0 && (
                        <div className="text-pb-faintest text-[11px] leading-relaxed">{IS_AFL
                          ? 'No team lists synced yet. A side appears here once its game has been played and synced, or add players yourself in Content.'
                          : 'No fixtures found on Play.Cricket yet. Try BetterSelect, or add players yourself in Content.'}</div>
                      )}
                      {Array.isArray(pcFixtures) && pcFixtures.length > 0 && (
                        <div className="flex flex-col gap-1.5 max-h-[280px] overflow-y-auto">
                          {pcFixtures.slice(0, 20).map((fx) => {
                            const oppTeam = (fx.teams || []).find((t) => !t.is_ours)
                            const ourTeam = (fx.teams || []).find((t) => t.is_ours)
                            const published = !!ourTeam?.published
                            return (
                              <button key={fx.match_id} onClick={() => loadLineupFromPlayCricket(fx)} disabled={!published}
                                className="text-left px-3 py-2 rounded-lg border pb-hairline bg-pb-surface2 hover:border-pb-accent transition-colors disabled:opacity-50 disabled:hover:border-transparent disabled:cursor-not-allowed">
                                <div className="text-pb-text text-[12px] truncate">v {oppTeam?.club || oppTeam?.name || 'TBC'}</div>
                                <div className="font-mono text-[9px] text-pb-faint">{[fx.grade, fx.round, fx.date].filter(Boolean).join(' · ')}{!published ? ' · not published yet' : ''}</div>
                              </button>
                            )
                          })}
                        </div>
                      )}
                      <button onClick={() => navigate(`/${settings?.slug || ''}/${IS_AFL ? 'team-lists' : 'lineups'}`)} className="self-start mt-1 font-mono text-[10px] text-pb-faint hover:text-pb-text">{IS_AFL ? 'View Team Lists page →' : 'View Lineups page →'}</button>
                    </>)}

                    {lineupLoad === 'loading' && <div className="text-pb-faint text-[10px] font-mono">{IS_AFL ? 'Loading side…' : 'Loading XI…'}</div>}
                    {typeof lineupLoad === 'string' && lineupLoad.startsWith('ok:') && <div className="text-green-400 text-[10px] font-mono">✓ {lineupLoad.slice(3)} players loaded — head to Content or Design</div>}
                    {typeof lineupLoad === 'string' && lineupLoad.startsWith('err:') && <div className="text-pb-red text-[10px] font-mono">✗ {lineupLoad.slice(4)}</div>}
                  </div>
                )}

                {(activeTab === 'result' || activeTab === 'scorecard') && (
                  <div className="pb-card p-4">
                    <div className="font-mono text-[9px] tracking-wide2 uppercase text-pb-faint mb-2">Paste the match link</div>
                    <div className="flex gap-2">
                      <input
                        value={activeTab === 'result' ? resUrlInput : scUrlInput}
                        onChange={(e) => { if (activeTab === 'result') { setResUrlInput(e.target.value); setResUrlStatus(null) } else { setScUrlInput(e.target.value); setScUrlStatus(null) } }}
                        onKeyDown={(e) => e.key === 'Enter' && (activeTab === 'result' ? handleResultImport() : handleScUrlImport())}
                        placeholder="Match link from play.cricket.com.au, or a match ID"
                        className="flex-1 min-w-0 bg-pb-surface2 border pb-hairline rounded px-2 py-2 text-xs text-pb-text font-mono" />
                      <button onClick={activeTab === 'result' ? handleResultImport : handleScUrlImport}
                        disabled={(activeTab === 'result' ? resUrlStatus : scUrlStatus) === 'loading'}
                        className="px-3 rounded text-xs font-mono tracking-wide2 shrink-0 disabled:opacity-50" style={{ background: 'var(--pb-accent)', color: 'var(--pb-bg)' }}>
                        {(activeTab === 'result' ? resUrlStatus : scUrlStatus) === 'loading' ? '…' : 'Fetch'}
                      </button>
                    </div>
                    <p className="text-pb-faintest text-[10px] mt-1.5 leading-relaxed">{LINK_HELP}</p>
                    {(() => {
                      const st = activeTab === 'result' ? resUrlStatus : scUrlStatus
                      if (!st || st === 'loading') return null
                      const ok = st === 'ok'
                      return <p className={`font-mono text-[9px] mt-1.5 ${ok ? 'text-green-400' : 'text-pb-red'}`}>{ok ? (activeTab === 'result' ? '✓ Result, scores & top performers loaded' : '✓ Scorecard loaded') : `✗ ${st}`}</p>
                    })()}
                    <MatchPickList picks={activeTab === 'result' ? resPicks : scPicks}
                      onPick={(id) => (activeTab === 'result' ? loadResultMatch(id) : loadScorecardMatch(id))}
                      onDismiss={() => (activeTab === 'result' ? setResPicks(null) : setScPicks(null))} />
                    {activeTab === 'result' && (
                      <ClubGamesPicker orgId={settings?.id} onPick={loadResultMatch} busy={resUrlStatus === 'loading'} />
                    )}
                    <p className="text-pb-faintest text-[10px] mt-2 leading-relaxed">Pulls the scores, top performers and matched player photos. You can still edit everything after.</p>
                  </div>
                )}

                {activeTab === 'fixtures' && (
                  <div className="pb-card p-4">
                    <RoundImportBox hint="upcoming fixtures" rowsKey="fixtures" competition={isAssoc}
                      status={fxImport.status} dates={fxImport.dates} idx={fxImport.idx}
                      onPull={importFixtures} onFetchLink={importFixturesFromLink} notice={fxImport.notice}
                      onPick={(i) => { setFxImport((s) => ({ ...s, idx: i })); applyFxDate(fxImport.dates[i], fxImport.season, fxOff) }}
                      off={fxOff} onToggleCat={toggleFxCat} />
                  </div>
                )}
                {activeTab === 'results' && (
                  <div className="pb-card p-4">
                    <RoundImportBox hint="recent results" rowsKey="results" competition={isAssoc} skipped={rrImport.skipped}
                      status={rrImport.status} dates={rrImport.dates} idx={rrImport.idx}
                      onPull={importResults} onFetchLink={importResultsFromLink} notice={rrImport.notice} inPlay={rrLive} onInPlay={IS_AFL ? undefined : changeRrLive}
                      onPick={(i) => { setRrImport((s) => ({ ...s, idx: i })); applyRrDate(rrImport.dates[i], rrImport.season, rrOff) }}
                      off={rrOff} onToggleCat={toggleRrCat} />
                  </div>
                )}

                {activeTab === 'motm' && (
                  <div className="pb-card p-4">
                    <div className="font-mono text-[9px] tracking-wide2 uppercase text-pb-faint mb-2">Paste the match link</div>
                    {potmImportControls}
                    <p className="text-pb-faintest text-[10px] mt-2 leading-relaxed">You can still edit the player and every stat after.</p>
                  </div>
                )}

                {activeTab === 'totw' && (
                  <div className="pb-card p-4">
                    <TotwControls t={totwControls} />
                  </div>
                )}

                {activeTab === 'spotlight' && (
                  <div className="pb-card p-4">
                    <SpotlightControls sp={spot} onPatch={patchSpot} />
                  </div>
                )}

                {activeTab === 'review' && (
                  <div className="pb-card p-4">
                    <RoundReviewControls layout={templateId} season={review.season} rounds={review.rounds} round={review.round} status={review.status} opts={review.opts}
                      onPickRound={openReviewRound} onOpts={patchReviewOpts} />
                  </div>
                )}

                {activeTab === 'season' && (
                  <div className="pb-card p-4">
                    <SeasonReviewControls sr={seasonRv} post={seasonData}
                      slideKey={seasonPagesOn ? seasonDeck[seasonIdx] : seasonSlideOf(templateId).key}
                      onSlide={patchSeasonSlide} saveError={seasonRv.saveError}
                      onPeriod={({ start, end, custom }) => patchSeasonRv({ start, end: end || '', custom: !!custom })}
                      onGrades={(grades) => patchSeasonRv({ grades })}
                      onRows={(n) => patchSeasonRv({ rows: Math.max(SR_ROWS_MIN, Math.min(SR_ROWS_MAX, n)) })}
                      onDeck={(deck) => patchSeasonRv({ deck, idx: 0 })}
                      onCarousel={(carousel) => patchSeasonRv({ carousel })}
                      onReload={() => patchSeasonRv({ loadedKey: null })} />
                  </div>
                )}

                {activeTab === 'standings' && (
                  <div className="pb-card p-4">
                    <StandingsControls s={standingsPick} ladders={ladders} seasons={clubSeasons || []}
                      teamEntry={ladders && Array.isArray(ladders.teams) ? ladders.teams.find((t) => t.team_id === standingsPick.teamKey) || null : null}
                      onPatch={patchStandings} onRetry={loadLadders} />
                  </div>
                )}

                {activeTab === 'milestones' && (
                  <div className="pb-card p-4">
                    <MilestonePicker status={msImport.status} rows={msRows} picks={msPicks} windowKey={msWindow} search={msSearch}
                      onWindow={setMsWindow} onSearch={setMsSearch} onToggle={toggleMilestone} onTickShown={tickShownMilestones}
                      onClear={() => setMsPicks([])} onLoad={loadMilestones} />
                  </div>
                )}

                <button onClick={() => setTool(DATA_TABS.includes(activeTab) ? 'content' : 'content')}
                  className="self-start px-3.5 h-9 rounded-md font-mono text-[10px] tracking-wide2 uppercase"
                  style={{ background: 'var(--pb-accent)', color: 'var(--pb-bg)' }}>
                  {DATA_TABS.includes(activeTab) ? 'Continue to editor →' : 'Start designing →'}
                </button>
              </div>
            )}
            {tool === 'text' && <TextPanel onAdd={addBlock} />}
            {tool === 'elements' && <ShapesPanel onAdd={addBlock} />}
            {tool === 'effects' && (() => {
              const fxItem = layer.selIds.length === 1 ? layer.items.find((x) => x.id === layer.selIds[0]) || null : null
              const previewSrc = !fxItem ? null
                : fxItem.type === 'data' ? headshotUrl((blankData.players || []).find((p) => p.id === fxItem.playerId))
                  : fxItem.bind ? (resolveBind(fxItem.bind, blankData) || null) : (fxItem.src || null)
              return (
                <EffectsPanel item={fxItem} selCount={layer.selIds.length} palette={themedPalette}
                  onPatch={(p) => fxItem && hUpdate(fxItem.id, p)} previewSrc={previewSrc}
                  onGhost={() => fxItem && hGhost(fxItem.id)}
                  onTextBehind={() => fxItem && hTextBehind(fxItem.id)}
                  canBehind={!!(fxItem && fxItem.type === 'text' && pictureUnder(fxItem.id))}
                  layoutName={!isBlankTab ? tmpl.name : null} photoFx={photoFx}
                  onPhotoFx={(v) => setPhotoFx(v && Object.keys(v).length ? v : null)}
                  layoutPhotoSrc={!isBlankTab ? (
                    // The photo the layout actually draws: an uploaded hero image, the
                    // announcement or spotlight player, the featured lineup player, the
                    // player of the match; only then the first photo it carries.
                    extraProps.heroImage || heroSrcOf(extraProps.announcement?.player) || heroSrcOf(extraProps.motm?.player)
                    || (templatePlayers.length ? heroSrcOf(featuredOf(templatePlayers, extraProps.featuredId)) : null)
                    || extraProps.result?.potm?.photo || collectPhotos({ players: templatePlayers, ...extraProps })[0] || null
                  ) : null} />
              )
            })()}
            {tool === 'data' && <ClubDataPanel onAdd={addBlock} />}
            {tool === 'photos' && photosPanel}
            {tool === 'sponsors' && sponsorsPanel}
            {tool === 'layers' && (
              <LayersPanel
                stack={layerStack} selIds={layer.selIds} hidden={tlayers.hidden}
                onSelect={layer.select} onStep={hStep} onMove={hMoveBefore}
                onToggleHidden={hToggleHidden} onHover={setHoverLayer}
                onDuplicate={hDuplicate} onRemove={hRemove}
                historyLog={history.log}
                backgroundName={!isBlankTab ? tmpl.name : null}
                note={!isBlankTab ? (
                  <div className="rounded-md border pb-hairline bg-pb-surface2 p-2.5 flex flex-col gap-1.5" data-testid="layers-template-note">
                    <span className="font-mono text-[9px] tracking-wide2 uppercase text-pb-faint">On a built-in layout</span>
                    <p className="text-[11px] leading-relaxed text-pb-dim">
                      {tmpl.name}'s own elements are in the stack, so a block you add can sit
                      {' '}<strong className="text-pb-text">between two of them</strong>: behind the headline and over the photo, say. The
                      background stays at the floor. Hide an element to take it off the post.
                    </p>
                    {tlayers.touched && (
                      <button onClick={() => { record('Reset layers'); tlayers.clear() }} data-testid="layers-reset"
                        className="self-start px-2.5 py-1.5 rounded border text-[11px] font-mono text-pb-dim hover:text-pb-text transition-colors"
                        style={{ borderColor: 'var(--pb-hairline)' }}>
                        Back to the layout's own order
                      </button>
                    )}
                    {CUSTOM_EDITABLE.includes(templateId) && (
                      <p className="text-[11px] leading-relaxed text-pb-faintest">
                        To retype and drag {tmpl.name}'s own text as well,{' '}
                        <button onClick={beginCustomEdit} data-testid="layers-custom-edit" className="underline underline-offset-2 text-pb-dim hover:text-pb-text">open it as movable blocks</button>.
                      </p>
                    )}
                  </div>
                ) : null}
              />
            )}
            {tool === 'brand' && (<>

            {/* Brand kit banner — the club's crest + sponsor marks, with a note
                that the look below saves to the club automatically. */}
            <section className="pb-card p-4">
              <div className="flex items-center gap-2.5">
                {team.logo
                  ? <img src={team.logo} alt="" className="w-9 h-9 rounded object-contain bg-pb-surface2 shrink-0" />
                  : <span className="w-9 h-9 rounded grid place-items-center font-mono text-[12px] shrink-0" style={{ background: 'color-mix(in srgb, var(--pb-accent) 15%, transparent)', color: 'var(--pb-accent)' }}>{deriveShort(settings?.name || 'C').slice(0, 2)}</span>}
                <div className="min-w-0">
                  <div className="text-pb-text text-[13px] font-semibold truncate">{settings?.name || 'Your club'}</div>
                  <div className="font-mono text-[9px] text-pb-faintest">Saved to the club automatically</div>
                </div>
              </div>
              {adminSponsors.length > 0 && (
                <div className="mt-3 pt-3 border-t pb-hairline">
                  <div className="font-mono text-[9px] tracking-wide2 uppercase text-pb-faint mb-2">Sponsors</div>
                  <div className="flex gap-1.5 flex-wrap">
                    {adminSponsors.filter(sponsorLogoUrl).map((s) => (
                      <img key={s.id} src={sponsorLogoUrl(s)} alt={s.name} title={s.name}
                        className="h-8 max-w-[72px] object-contain rounded bg-pb-surface2 px-1" onError={(e) => { e.target.style.display = 'none' }} />
                    ))}
                  </div>
                </div>
              )}
            </section>

            {/* Style: palette + dark/light + font */}
            <section className="pb-card p-4">
              <div className="flex items-center justify-between mb-3">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">Style</h2>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setDarkMode(d => !d)}
                    className={`flex items-center gap-1.5 px-2.5 py-1 rounded border text-[11px] font-mono transition-colors ${darkMode ? 'border-pb-text text-pb-text' : 'border-amber-400 text-amber-400'}`}
                  >
                    {darkMode ? '☾ Dark' : '☀ Light'}
                  </button>
                  <select
                    value={fontKey}
                    onChange={e => setFontKey(e.target.value)}
                    className="bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-[11px] font-mono text-pb-text"
                  >
                    {clubFont && <option value="club_font">{clubFont.name}</option>}
                    {DISPLAY_FONTS.map(f => <option key={f.key} value={f.key}>{f.name}</option>)}
                  </select>
                </div>
              </div>
              <div className="flex items-center justify-between gap-2 mb-3" data-testid="names-font-row">
                <span className="text-[11px] text-pb-dim font-mono">Names and scores font</span>
                <select value={namesFontKey} onChange={e => setNamesFontKey(e.target.value)}
                  className="bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-[11px] font-mono text-pb-text">
                  <option value="">Same as headings</option>
                  {NAMES_FONTS.map(f => <option key={f.key} value={f.key}>{f.name}</option>)}
                </select>
              </div>
              <label className="flex items-center gap-2 mb-3 cursor-pointer" data-testid="short-names-row">
                <input type="checkbox" checked={shortClubNames} onChange={e => setShortClubNames(e.target.checked)} />
                <span className="text-[11px] text-pb-dim font-mono">Club names without "Cricket Club" (Leeming Spartan)</span>
              </label>
              <div className="flex gap-2 flex-wrap items-center">
                <button
                  onClick={() => setPaletteKey('club')}
                  className={`flex items-center gap-2 px-2.5 py-1 rounded border text-[11px] font-mono transition-colors ${paletteKey === 'club' ? '' : 'text-pb-faint hover:text-pb-text border-transparent'}`}
                  style={paletteKey === 'club' ? { borderColor: 'var(--pb-accent)', color: 'var(--pb-accent)' } : {}}
                >
                  <span style={{ width: 12, height: 12, borderRadius: 2, background: orgAccent(settings), display: 'inline-block' }} />
                  Club
                </button>
                {Object.entries(PALETTES).map(([key, pal]) => (
                  <PaletteSwatch key={key} pal={pal} selected={paletteKey === key} onClick={() => setPaletteKey(key)} />
                ))}
                <button
                  onClick={() => setPaletteKey('custom')}
                  className={`px-2.5 py-1 rounded border text-[11px] font-mono transition-colors ${paletteKey === 'custom' ? '' : 'text-pb-faint hover:text-pb-text border-transparent'}`}
                  style={paletteKey === 'custom' ? { borderColor: 'var(--pb-accent)', color: 'var(--pb-accent)' } : {}}
                >
                  Custom
                </button>
              </div>
              {/* A Colours override wins over whichever palette is picked, and
                  that card sits well below this row: say so here, where the
                  picked swatch would otherwise look like it is not working. */}
              {Object.keys(roleTweaks).length > 0 && (
                <div className="mt-2 flex items-center gap-2 flex-wrap text-[10px] font-mono text-pb-faint" data-testid="roles-override-note">
                  <span>Set over this palette in Colours:</span>
                  {ROLE_FIELDS.filter((f) => roleTweaks[f.key]).map((f) => (
                    <span key={f.key} className="inline-flex items-center gap-1">
                      <span style={{ width: 10, height: 10, borderRadius: 2, background: roleTweaks[f.key], display: 'inline-block' }} />
                      {f.label}
                    </span>
                  ))}
                  <button type="button" onClick={() => setRoleTweaks({})} className="underline hover:text-pb-text" data-testid="roles-override-reset">Use the palette's colours</button>
                </div>
              )}
              {savedPalettes.length > 0 && (
                <div className="flex gap-2 flex-wrap items-center mt-2 pt-2 border-t pb-hairline">
                  <span className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2">Saved</span>
                  {savedPalettes.map(p => (
                    <div key={p.key} className="flex items-center gap-1">
                      <PaletteSwatch pal={p} selected={paletteKey === p.key} onClick={() => setPaletteKey(p.key)} />
                      <button
                        onClick={() => {
                          const next = savedPalettes.filter(x => x.key !== p.key)
                          setSavedPalettes(next)
                          localStorage.setItem('bs_social_palettes', JSON.stringify(next))
                          if (paletteKey === p.key) setPaletteKey('club')
                        }}
                        className="text-pb-faintest hover:text-red-400 text-[10px] leading-none"
                      >✕</button>
                    </div>
                  ))}
                </div>
              )}
              {paletteKey === 'custom' && (
                <div className="mt-2 flex flex-col gap-2">
                  <div className="flex gap-4 items-center">
                    <label className="flex items-center gap-2 text-xs text-pb-faint font-mono">
                      <input type="color" value={customBg} onChange={e => setCustomBg(e.target.value)} className="w-8 h-8 rounded cursor-pointer border-0 bg-transparent p-0" />
                      Background
                    </label>
                    <label className="flex items-center gap-2 text-xs text-pb-faint font-mono">
                      <input type="color" value={customAccent} onChange={e => setCustomAccent(e.target.value)} className="w-8 h-8 rounded cursor-pointer border-0 bg-transparent p-0" />
                      Accent
                    </label>
                  </div>
                  <div className="flex gap-2 items-center">
                    <input value={savePaletteName} onChange={e => setSavePaletteName(e.target.value)} placeholder="Palette name..."
                      className="flex-1 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-xs text-pb-text placeholder:text-pb-faintest font-mono" />
                    <button
                      onClick={() => {
                        const name = savePaletteName.trim() || `Custom ${savedPalettes.length + 1}`
                        const key = `saved_${Date.now()}`
                        const pal = { key, name, primary: customBg, secondary: customBg + 'cc', accent: customAccent, ink: '#ffffff' }
                        const next = [...savedPalettes, pal]
                        setSavedPalettes(next)
                        localStorage.setItem('bs_social_palettes', JSON.stringify(next))
                        setSavePaletteName('')
                        setPaletteKey(key)
                      }}
                      className="px-3 py-1 rounded text-xs font-mono text-pb-text border pb-hairline hover:bg-pb-surface2 transition-colors whitespace-nowrap"
                    >Save</button>
                  </div>
                </div>
              )}
              <div className="mt-2 pt-2 border-t pb-hairline">
                <span className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2">Background</span>
                <div className="flex gap-2 flex-wrap items-center mt-1.5 mb-1">
                  <BgStyleSwatch entry={{ key: 'none', label: 'Clean' }} colors={paletteToBgColors(renderPalette)} selected={bgStyle === 'none'} onClick={() => setBgStyle('none')} />
                  {SOCIAL_BACKGROUNDS.filter(s => s.retired && bgStyle === s.key && !BG_GROUPS.includes(s.group)).map(s => (
                    <BgStyleSwatch key={s.key} entry={s} colors={paletteToBgColors(renderPalette)} selected onClick={() => setBgStyle(s.key)} />
                  ))}
                  {BG_GROUPS.map(group => (
                    <div key={group} className="flex gap-2 flex-wrap items-center">
                      {SOCIAL_BACKGROUNDS.filter(s => s.group === group && (!s.retired || bgStyle === s.key)).map(s => (
                        <BgStyleSwatch key={s.key} entry={s} colors={paletteToBgColors(renderPalette)} selected={bgStyle === s.key}
                          onClick={() => { setBgStyle(s.key); if (CLEAN_BACKGROUNDS.has(s.key)) setDarkMode(!LIGHT_BACKGROUNDS.has(s.key)) }} />
                      ))}
                    </div>
                  ))}
                </div>
              </div>
              {/* Your own uploaded backgrounds — a small library kept separate from
                  the general Photos pool, picked per post like any other bgStyle. */}
              <div className="mt-1">
                <span className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2">Your backgrounds</span>
                <div className="flex gap-2 flex-wrap items-center mt-1.5 mb-1">
                  {bgAssets.map(a => (
                    <div key={a.id} className="relative group">
                      <button
                        onClick={() => useBgAsset(a)}
                        title={a.name}
                        style={{
                          width: BG_SWATCH_SIZE, height: BG_SWATCH_SIZE, borderRadius: 6, cursor: 'pointer', overflow: 'hidden',
                          background: `center/cover no-repeat url(${a.url})`,
                          border: `2px solid ${bgStyle === 'custom-image' && bgCustomUrl === a.url ? 'var(--pb-accent)' : 'transparent'}`,
                        }}
                      />
                      <button
                        onClick={() => deleteBgAsset(a)}
                        title="Delete"
                        className="hidden group-hover:flex absolute -top-1.5 -right-1.5 w-4 h-4 rounded-full items-center justify-center text-[9px] leading-none bg-pb-surface2 border pb-hairline text-pb-faint hover:text-red-400"
                      >✕</button>
                    </div>
                  ))}
                  <label
                    title="Upload a background image"
                    className="flex items-center justify-center rounded-md border border-dashed pb-hairline2 text-pb-faint hover:text-pb-text hover:border-pb-accent cursor-pointer transition-colors font-mono text-[16px] leading-none"
                    style={{ width: BG_SWATCH_SIZE, height: BG_SWATCH_SIZE }}
                  >
                    +
                    <input type="file" accept="image/png,image/jpeg,image/webp" className="sr-only"
                      onChange={e => { uploadBgAsset(Array.from(e.target.files || [])); e.target.value = '' }} />
                  </label>
                </div>
              </div>
              {bgActive && (
                <BackgroundFinish
                  ownPhoto={ownPhotoBg} tint={bgTintEff} onTint={setBgTint}
                  finish={finishEff} showLines={LINED_BACKGROUNDS.includes(bgStyle)}
                  onFinish={(k, v) => setBgFinish((f) => ({ ...f, [k]: v }))}
                  touched={bgTint != null || bgTexture != null || Object.keys(bgFinish).length > 0}
                  onReset={() => { setBgTint(null); setBgTexture(null); setBgFinish({}) }} />
              )}
              {bgStyle === 'gradient-custom' && (
                <div className="flex gap-1.5 flex-wrap items-center mt-2">
                  <span className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2 w-full">Direction</span>
                  {GRADIENT_ANGLES.map(({ angle, label }) => (
                    <button
                      key={angle}
                      title={label}
                      onClick={() => setBgColors(c => ({ ...c, 'gradient-custom': { ...(c['gradient-custom'] || {}), angle } }))}
                      className="px-2 py-1 rounded-md border pb-hairline font-mono text-[11px] transition-colors"
                      style={{
                        borderColor: (bgColors['gradient-custom']?.angle ?? 135) === angle ? 'var(--pb-accent)' : undefined,
                        color: (bgColors['gradient-custom']?.angle ?? 135) === angle ? 'var(--pb-text)' : 'var(--pb-faint)',
                      }}
                    >{label.slice(0, 1)}</button>
                  ))}
                </div>
              )}
              {bgStyle !== 'none' && bgStyle !== 'custom-image' && (
                <div className="flex gap-3 flex-wrap items-center mt-2">
                  {(bgStyle === 'gradient-custom'
                    ? BG_COLOR_KEYS.filter(k => k.key === 'secondary' || k.key === 'tertiary').map(k => ({ key: k.key, label: k.key === 'secondary' ? 'From' : 'To' }))
                    : BG_COLOR_KEYS
                  ).map(({ key, label }) => (
                    <label key={key} className="flex items-center gap-1.5 text-[11px] text-pb-faint font-mono">
                      <input
                        type="color"
                        value={bgColorsMerged[key] || '#000000'}
                        onChange={e => setBgColors(c => ({ ...c, [bgStyle]: { ...(c[bgStyle] || {}), [key]: e.target.value } }))}
                        className="w-7 h-7 rounded cursor-pointer border-0 bg-transparent p-0"
                      />
                      {label}
                    </label>
                  ))}
                  {bgColors[bgStyle] && (
                    <button
                      onClick={() => setBgColors(c => { const next = { ...c }; delete next[bgStyle]; return next })}
                      className="text-pb-faintest hover:text-pb-text text-[10px] font-mono underline"
                    >Reset to club colours</button>
                  )}
                </div>
              )}
              {bgActive && (
                <div className="flex flex-col gap-2 mt-2 pt-2 border-t pb-hairline">
                  <div className="flex items-center gap-2">
                    <input
                      value={bgBigText}
                      onChange={e => setBgBigText(e.target.value)}
                      placeholder="Background text — 100, 1ST GRADE, ROUND 1…"
                      className="flex-1 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-xs text-pb-text placeholder:text-pb-faintest font-mono"
                    />
                    {bgBigText && (
                      <label className="flex items-center gap-1.5 text-[10px] text-pb-faintest font-mono whitespace-nowrap">
                        <input type="range" min={0.04} max={0.5} step={0.01} value={bgBigTextOpacity}
                          onChange={e => setBgBigTextOpacity(Number(e.target.value))} className="w-16" />
                        {Math.round(bgBigTextOpacity * 100)}%
                      </label>
                    )}
                  </div>
                  <div className="flex items-center gap-3">
                    <label className="flex items-center gap-1.5 text-[11px] text-pb-faint font-mono">
                      <input type="checkbox" checked={bgLogoOn} onChange={e => setBgLogoOn(e.target.checked)} disabled={!brandLogo} />
                      {isAssoc ? 'Association crest watermark' : 'Club crest watermark'}
                    </label>
                    {bgLogoOn && (
                      <label className="flex items-center gap-1.5 text-[10px] text-pb-faintest font-mono whitespace-nowrap">
                        <input type="range" min={0.05} max={0.4} step={0.01} value={bgLogoOpacity}
                          onChange={e => setBgLogoOpacity(Number(e.target.value))} className="w-16" />
                        {Math.round(bgLogoOpacity * 100)}%
                      </label>
                    )}
                    {!brandLogo && <span className="text-[10px] text-pb-faintest font-mono">— upload a club logo in Settings first</span>}
                  </div>
                </div>
              )}
              <div className="flex gap-2 flex-wrap items-center mt-2 pt-2 border-t pb-hairline">
                <span className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2 w-full">Saved Designs</span>
                {savedDesigns.map(d => (
                  <div key={d.key} className="flex items-center gap-1">
                    <DesignSwatch
                      design={d}
                      selected={paletteKey === d.key}
                      onClick={() => {
                        setPaletteKey(d.key)
                        setBgStyle(d.bgStyle)
                        setFontKey(d.fontKey)
                        setDarkMode(d.dark)
                        if (d.bgColors) setBgColors(c => ({ ...c, [d.bgStyle]: d.bgColors }))
                      }}
                    />
                    <button
                      onClick={() => {
                        const nextDesigns = savedDesigns.filter(x => x.key !== d.key)
                        setSavedDesigns(nextDesigns)
                        localStorage.setItem('bs_social_designs', JSON.stringify(nextDesigns))
                        const nextPalettes = savedPalettes.filter(x => x.key !== d.key)
                        setSavedPalettes(nextPalettes)
                        localStorage.setItem('bs_social_palettes', JSON.stringify(nextPalettes))
                        if (paletteKey === d.key) setPaletteKey('club')
                      }}
                      className="text-pb-faintest hover:text-red-400 text-[10px] leading-none"
                    >✕</button>
                  </div>
                ))}
                {!showSaveDesign && (
                  <button
                    onClick={() => setShowSaveDesign(true)}
                    className="px-2.5 py-1 rounded border text-[11px] font-mono text-pb-faint hover:text-pb-text border-transparent transition-colors"
                  >+ Save current look</button>
                )}
              </div>
              {showSaveDesign && (
                <div className="mt-2 flex gap-2 items-center">
                  <input value={saveDesignName} onChange={e => setSaveDesignName(e.target.value)} placeholder="Design name — e.g. Match Day Grunge"
                    className="flex-1 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-xs text-pb-text placeholder:text-pb-faintest font-mono" />
                  <button
                    onClick={() => {
                      const name = saveDesignName.trim() || `Design ${savedDesigns.length + 1}`
                      const key = `design_${Date.now()}`
                      const pal = { key, name, primary: activePalette.primary, secondary: activePalette.secondary, accent: activePalette.accent, ink: activePalette.ink }
                      const nextPalettes = [...savedPalettes, pal]
                      setSavedPalettes(nextPalettes)
                      localStorage.setItem('bs_social_palettes', JSON.stringify(nextPalettes))
                      const design = {
                        key, name, primary: activePalette.primary, secondary: activePalette.secondary, accent: activePalette.accent, ink: activePalette.ink,
                        bgStyle, fontKey, dark: darkMode, bgColors: bgColors[bgStyle] || null,
                      }
                      const nextDesigns = [...savedDesigns, design]
                      setSavedDesigns(nextDesigns)
                      localStorage.setItem('bs_social_designs', JSON.stringify(nextDesigns))
                      setSaveDesignName('')
                      setShowSaveDesign(false)
                      setPaletteKey(key)
                    }}
                    className="px-3 py-1 rounded text-xs font-mono text-pb-text border pb-hairline hover:bg-pb-surface2 transition-colors whitespace-nowrap"
                  >Save design</button>
                  <button
                    onClick={() => { setShowSaveDesign(false); setSaveDesignName('') }}
                    className="text-pb-faintest hover:text-pb-text text-xs font-mono"
                  >Cancel</button>
                </div>
              )}
            </section>

            <ColourRoles
              base={applyTheme(activePalette, darkMode)} tweaks={roleTweaks}
              onChange={(k, v) => setRoleTweaks((t) => ({ ...t, [k]: v }))}
              onClear={(k) => setRoleTweaks((t) => { const n = { ...t }; delete n[k]; return n })}
              onReset={() => setRoleTweaks({})} />

            {partsFor(templateId) && (
              <LayoutElements
                name={tmpl.name} spec={partsFor(templateId)} palette={renderPalette} parts={openParts || {}}
                onChange={(k, v) => setLayoutParts((all) => ({ ...all, [partsKey(templateId)]: { ...(all[partsKey(templateId)] || {}), [k]: v } }))}
                onClear={(k) => setLayoutParts((all) => { const n = { ...(all[partsKey(templateId)] || {}) }; delete n[k]; return { ...all, [partsKey(templateId)]: n } })}
                onReset={() => setLayoutParts((all) => ({ ...all, [partsKey(templateId)]: {} }))} />
            )}

            </>)}

            {tool === 'design' && (<>
            {/* Post size — the shape of the canvas. Hidden on the scorecards,
                which are 1920×1080 and have their own reframing control (the
                Instagram-squares split further down). */}
            {sizeApplies && (
              <section className="pb-card p-4">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-1">Post size</h2>
                <p className="text-pb-faintest text-[10px] mb-2.5">The canvas this post is made on. Instagram gives a 4:5 portrait more room in the feed than a square.</p>
                <div className="grid grid-cols-3 gap-2">
                  {POST_SIZES.map((s) => {
                    const on = postSize === s.key
                    // A miniature of the real proportions, so the choice reads
                    // as a shape rather than as three numbers.
                    const th = 34, tw = Math.round(th * (s.w / s.h))
                    return (
                      <button key={s.key} onClick={() => setPostSize(s.key)} title={`${s.w} × ${s.h} — ${s.where}`}
                        className={`flex flex-col items-center gap-1.5 py-2.5 rounded border transition-colors ${on ? '' : 'border-pb-hairline hover:border-pb-hairline2'}`}
                        style={on ? { borderColor: 'var(--pb-accent)', background: 'color-mix(in srgb, var(--pb-accent) 10%, transparent)' } : undefined}>
                        <span className="rounded-[2px] border" style={{ width: tw, height: th, borderColor: on ? 'var(--pb-accent)' : 'var(--pb-hairline2)', background: 'var(--pb-surface2)' }} />
                        <span className={`font-mono text-[10px] ${on ? 'text-pb-accent' : 'text-pb-dim'}`}>{s.label}</span>
                        <span className="font-mono text-[8px] text-pb-faintest">{s.sub}</span>
                      </button>
                    )
                  })}
                </div>
                {/* Only a layout that declares it cannot reflow is placed into
                    the canvas rather than drawn at it. Nothing does today, so
                    this says what happened rather than offering a choice — the
                    Fit/Fill pair it replaces described a band that no longer
                    exists. */}
                {framed && (
                  <p className="mt-3 text-pb-faintest text-[10px]">
                    {tmpl.name} is drawn at {nativeW}×{nativeH} and sits whole on the {activeSize.label.toLowerCase()} canvas, with the club's colour running past it. Add a background under Brand, or use the Blank canvas to design at {W}×{H} from scratch.
                  </p>
                )}
                {nativeSize && postSize !== DEFAULT_POST_SIZE && (
                  <p className="mt-2.5 text-pb-faintest text-[10px]" data-testid="size-native-note">
                    {isBlankTab
                      ? `The blank canvas is genuinely ${W}×${H} — put your blocks anywhere on it.`
                      : `${tmpl.name} is drawn at ${W}×${H} — the layout uses the whole canvas rather than sitting in a band.`}
                  </p>
                )}
              </section>
            )}
            {/* Templates — collapsible. Built-in variants for this tab stacked
                so they're all visible at once, plus a "Custom" group of saved
                templates. Saving works on every tab (captures base template +
                Style, and the Blank Canvas layout). */}
            <section className="pb-card p-4">
              <button onClick={() => setTemplatesOpen(o => !o)} className="w-full flex items-center justify-between">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">Templates</h2>
                <span className="font-mono text-[11px] text-pb-faint">{templatesOpen ? '▾' : '▸'}</span>
              </button>
              {templatesOpen && (
                <div className="mt-3 flex flex-col gap-4">
                  <div className="flex flex-col gap-1.5" data-testid="your-templates">
                    <div className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2">Your templates ({savedTemplates.length})</div>
                    <TemplateSyncNote state={templateSync} />
                    {savedTemplates.length === 0 && (
                      <div className="text-pb-faintest text-[10px] font-mono">No saved templates yet. Build a post, then save it below.</div>
                    )}
                    {savedTemplates.length > 0 && (
                      <div className="flex flex-col gap-1 max-h-[260px] overflow-y-auto">
                        {savedTemplates.map(t => (
                          <div key={t.key} data-testid="template-row"
                            className={`flex items-center rounded border transition-colors ${activeTemplate?.key === t.key ? 'bg-pb-surface2' : 'border-transparent bg-pb-surface hover:bg-pb-surface2'}`}
                            style={activeTemplate?.key === t.key ? { borderColor: 'var(--pb-accent)' } : undefined}>
                            <button onClick={() => applyTemplate(t)} className="flex-1 min-w-0 text-left px-2.5 py-2">
                              <div className="font-medium text-pb-text text-xs leading-tight truncate">{t.name}</div>
                              <div className="font-mono text-[9px] text-pb-faintest mt-0.5 truncate">{[layoutLabel(t), t.unsynced ? 'not synced yet' : timeAgo(t.updated_at)].filter(Boolean).join(' · ')}</div>
                            </button>
                            <button onClick={() => deleteTemplate(t.key)} title="Delete template" aria-label={`Delete ${t.name}`} className="w-7 h-7 shrink-0 text-pb-faintest hover:text-red-400 text-xs">✕</button>
                          </div>
                        ))}
                      </div>
                    )}
                    <div className="flex gap-2 mt-1">
                      <input value={saveTemplateName} onChange={e => setSaveTemplateName(e.target.value)} placeholder="Template name..."
                        className="flex-1 min-w-0 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-[11px] font-mono text-pb-text" />
                      <button onClick={() => onSaveDialog({ name: saveTemplateName, asNew: true })} disabled={savingTemplate}
                        className="px-3 py-1 rounded text-[11px] font-mono border pb-hairline text-pb-text hover:border-pb-text transition-colors whitespace-nowrap disabled:opacity-50">
                        {savingTemplate ? 'Saving…' : 'Save current'}
                      </button>
                    </div>
                    {activeTemplate && (
                      <button onClick={() => saveCurrentTemplate({ name: saveTemplateName || activeTemplate.name, updateKey: activeTemplate.key })} disabled={savingTemplate}
                        data-testid="update-template"
                        className="self-start px-3 py-1 rounded text-[11px] font-mono border pb-hairline text-pb-dim hover:border-pb-text hover:text-pb-text transition-colors disabled:opacity-50">
                        Update “{activeTemplate.name}” with what is on screen
                      </button>
                    )}
                  </div>
                  {!IS_AFL && activeTab !== 'scorecard' && activeTab !== 'blank' && (
                    <div className="pt-2 border-t pb-hairline" data-testid="design-canva-import">
                      <CanvaImportBox clubStyle={clubStyle} onClubStyle={setClubStyle} onImport={importTemplateText} busy={designBusy}
                        hint={`Choose ${TABS.find((t) => t.key === activeTab)?.label || 'the post type'} in the Canva app, and the template becomes a layout on this tab, with the Data tab, players and match details linked up.`} />
                    </div>
                  )}
                  {templateId === CUSTOM_LAYOUT_ID && (
                    <label className="flex items-start gap-2 cursor-pointer self-start" data-testid="template-marks">
                      <input type="checkbox" checked={templateMarks} onChange={(e) => setTemplateMarks(e.target.checked)} className="mt-0.5" />
                      <span className="text-[11px] text-pb-dim leading-relaxed">
                        Show (C), (VC), (WK) and DEBUT after the names
                        <span className="block text-pb-faintest">Set them per player in Content. Your template needs no boxes for them.</span>
                      </span>
                    </label>
                  )}
                  {!isBlankTab && !isCustomLayout(templateId) && (
                    <div className="flex flex-col gap-1 self-start">
                      <button
                        onClick={customEdit ? stopCustomEdit : beginCustomEdit}
                        className="px-3 py-1.5 rounded text-[11px] font-mono border transition-colors self-start"
                        style={customEdit
                          ? { borderColor: 'var(--pb-accent)', color: 'var(--pb-accent)' }
                          : { borderColor: 'var(--pb-hairline)' }}>
                        {customEdit
                          ? '✎ Custom editing (overlay) — click to stop'
                          : CUSTOM_EDITABLE.includes(templateId)
                            ? '✎ Custom Edit — make every element movable'
                            : '✎ Custom Edit — add your own blocks'}
                      </button>
                      <span className="text-pb-faintest text-[10px]">
                        {CUSTOM_EDITABLE.includes(templateId)
                          ? 'Opens this post as fully-editable blocks you can move, then save as a template.'
                          : "This layout keeps its content; your blocks go anywhere in its stack — under the headline, over the photo, wherever you drag them in Layers."}
                      </span>
                    </div>
                  )}
                  {tabTemplates.length > 1 && activeTab !== 'events' && (
                    <div className="flex flex-col gap-1.5">
                      <div className="flex items-baseline justify-between gap-2">
                        <div className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2">This tab</div>
                        <div className="text-[10px] text-pb-faint" data-testid="fav-hint">
                          {favCount ? `${favCount} starred, shown first for everyone at the club` : 'Star a layout to put it first for everyone at the club'}
                        </div>
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        {tabTemplates.map(t => {
                          const fav = favLayouts.includes(t.id)
                          return (
                            <div key={t.id} className="relative" data-testid={`layout-tile-${t.id}`}>
                              <button
                                onClick={() => selectTemplate(t.id)}
                                className={`w-full h-full text-left p-2.5 pr-8 rounded border transition-colors ${templateId === t.id ? 'bg-pb-surface2' : 'border-transparent bg-pb-surface hover:bg-pb-surface2'}`}
                                style={templateId === t.id ? { borderColor: 'var(--pb-accent)' } : {}}
                              >
                                <div className="font-mono text-[9px] text-pb-faintest mb-0.5">{t.id}</div>
                                <div className="font-medium text-pb-text text-xs leading-tight">{t.name}</div>
                                <div className="text-[10px] text-pb-faint leading-tight mt-0.5">{t.desc}</div>
                              </button>
                              <button
                                onClick={() => toggleFavourite(t.id)}
                                aria-pressed={fav}
                                aria-label={fav ? `Remove ${t.name} from favourites` : `Add ${t.name} to favourites`}
                                title={fav ? 'Starred: shown first. Click to unstar.' : 'Star to show this layout first'}
                                data-testid={`fav-${t.id}`}
                                className="absolute top-1.5 right-1.5 w-6 h-6 grid place-items-center rounded text-[15px] leading-none hover:bg-pb-surface2"
                                style={{ color: fav ? 'var(--pb-accent)' : 'var(--pb-faint)' }}
                              >{fav ? '★' : '☆'}</button>
                            </div>
                          )
                        })}
                      </div>
                    </div>
                  )}

                </div>
              )}
            </section>

            </>)}

            {tool === 'content' && (<>
            {activeTab === 'review' && (
              <section className="pb-card p-4" data-testid="rv-corner-card">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-3">Top right corner</h2>
                <RoundReviewCorner opts={review.opts} onOpts={patchReviewOpts} defaultName={team.fullName || team.name} />
              </section>
            )}
            {isBlankTab && (
              <div className="pb-card p-4">
                <p className="text-[11px] text-pb-dim leading-relaxed">
                  A blank canvas — use the tools on the left (<span className="text-pb-text">Text</span>, <span className="text-pb-text">Shapes</span>, <span className="text-pb-text">Photos</span>, <span className="text-pb-text">Club data</span>) to add blocks, then drag them on the canvas. Or pick a starting layout under <span className="text-pb-text">Design</span>.
                </p>
                <div className="mt-3 pt-3 border-t pb-hairline flex flex-col gap-2" data-testid="own-design">
                  <div className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2">Your own design (Canva)</div>
                  <p className="text-[11px] text-pb-dim leading-relaxed">
                    Make the look in Canva at <span className="text-pb-text">{W} × {H}</span>, download it as PNG or JPG (leave out the fixtures, scores and names), and upload it here. It becomes the locked bottom layer. Put live Club data, text and sponsors on top, then Save as template.
                  </p>
                  <div className="flex items-center gap-2 flex-wrap">
                    <button onClick={() => designInputRef.current?.click()} disabled={designBusy} data-testid="own-design-upload"
                      className="px-3 py-1.5 rounded text-[11px] font-mono border pb-hairline text-pb-text hover:border-pb-text transition-colors disabled:opacity-50">
                      {designBusy ? 'Uploading…' : (canvas.items.some((it) => it.design) ? 'Replace your design' : 'Upload your design')}
                    </button>
                    {canvas.items.some((it) => it.design) && (
                      <button onClick={() => { record('Remove your design'); canvas.setItems((its) => its.filter((it) => !it.design)) }}
                        className="px-3 py-1.5 rounded text-[11px] font-mono border pb-hairline text-pb-dim hover:text-pb-text transition-colors">
                        Remove it
                      </button>
                    )}
                  </div>
                  <div className="mt-2 pt-3 border-t pb-hairline">
                    <CanvaImportBox clubStyle={clubStyle} onClubStyle={setClubStyle} onImport={importTemplateText} busy={designBusy} hint="A template made for a post type goes to that post type, with its data linked up; anything else stays on this canvas." />
                  </div>
                  <input ref={designInputRef} type="file" accept="image/png,image/jpeg,image/webp" className="sr-only" data-testid="own-design-input"
                    onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; uploadDesign(f) }} />
                </div>
              </div>
            )}
            {/* Match Info */}
            {showMatchInfo && (
              <section className="pb-card p-4">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-3">Match Info</h2>
                <div className="grid grid-cols-2 gap-3">
                  <div className="col-span-2">
                    <Field label="Headline (the side, on lineup posts)">
                      <TextInput value={headline} onChange={setHeadline} placeholder={IS_AFL ? 'SQUAD · e.g. Reserves' : 'SQUAD · e.g. Applecross 6th XI'} />
                    </Field>
                    {!HEADLINE_TEMPLATES.includes(templateId) && (
                      <p className="mt-1.5 text-[11px] text-pb-faint leading-relaxed" data-testid="headline-unsupported">
                        {tmpl.name} does not print a headline{headline ? ', so this text is kept for when you switch layout' : ''}. Layouts that do:{' '}
                        <span className="text-pb-dim">{HEADLINE_TEMPLATES.map((id) => TEMPLATES.find((t) => t.id === id)).filter(Boolean).map((t) => t.name).join(', ')}</span>.
                      </p>
                    )}
                  </div>
                  <div>
                    <Field label="Competition"><TextInput value={match.competition} onChange={v => patchMatch({ competition: v })} placeholder={IS_AFL ? 'PREMIER C' : 'PREMIER T20'} /></Field>
                    {NO_COMPETITION_TEMPLATES.includes(templateId) && (
                      <p className="mt-1.5 text-[11px] text-pb-faint leading-relaxed" data-testid="competition-unsupported">
                        {tmpl.name} does not print the competition.
                      </p>
                    )}
                  </div>
                  <Field label="Round"><TextInput value={match.round} onChange={v => patchMatch({ round: v })} placeholder="ROUND 7" /></Field>
                  <Field label="Venue"><TextInput value={match.venue} onChange={v => patchMatch({ venue: v })} placeholder="Heathcote Reserve" /></Field>
                  <Field label="Date"><TextInput value={match.date} onChange={v => patchMatch({ date: v })} placeholder="SAT 30 MAY" /></Field>
                  <Field label="Time"><TextInput value={match.time} onChange={v => patchMatch({ time: v })} placeholder="2:30 PM" /></Field>
                  <Field label="Season"><TextInput value={match.season} onChange={v => patchMatch({ season: v })} placeholder={cricketSeasonOf()} /></Field>
                </div>
              </section>
            )}

            {/* Opponent */}
            {showOpponent && (
              <section className="pb-card p-4">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-3">Opponent</h2>
                <div className="relative mb-3">
                  <div ref={oppBoxRef} className="relative">
                    <input
                      value={oppSearch}
                      onChange={e => handleOppSearch(e.target.value)}
                      placeholder="Search club name..."
                      className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text placeholder:text-pb-faintest"
                    />
                    {oppSearching && <span className="absolute right-3 top-1/2 -translate-y-1/2 font-mono text-[9px] text-pb-faintest animate-pulse">SEARCHING...</span>}
                  </div>
                  <Dropdown
                    anchorRef={oppBoxRef}
                    open={oppResults.length > 0}
                    onClose={() => setOppResults([])}
                    maxHeight={192}
                    className="bg-pb-surface border pb-hairline rounded shadow-lg"
                  >
                    {oppResults.map((org, i) => (
                      <button key={org.id || i} onClick={() => selectOpponent(org)}
                        className="w-full text-left px-3 py-2 hover:bg-pb-surface2 flex items-center gap-2 border-b pb-hairline last:border-0">
                        {(org.logoURL || org.logo_url) && (
                          <img src={org.logoURL || org.logo_url} alt="" className="w-7 h-7 rounded object-contain bg-pb-surface2 shrink-0" />
                        )}
                        <span className="text-sm text-pb-text flex-1 truncate">{org.name}</span>
                        {org.shortName && <span className="font-mono text-[9px] text-pb-faintest">{org.shortName}</span>}
                      </button>
                    ))}
                  </Dropdown>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Club Name"><TextInput value={opponent.name} onChange={v => patchOpp({ name: v })} placeholder="Subiaco CC" /></Field>
                  <Field label="Short Code"><TextInput value={opponent.short} onChange={v => patchOpp({ short: v })} placeholder="SUB" /></Field>
                  {opponent.logo && (
                    <div className="col-span-2 flex items-center gap-2">
                      <img src={opponent.logo} alt="" className="w-8 h-8 rounded object-contain bg-pb-surface2" onError={e => e.target.style.display='none'} />
                      <span className="text-[10px] text-pb-faint font-mono truncate flex-1">{opponent.logo}</span>
                      {opponent.logoAlt && <button onClick={() => patchOpp({ logo: opponent.logoAlt, logoAlt: null })} className="text-pb-faint hover:text-pb-text text-[10px] underline shrink-0" title="Use the crest Cricket Australia holds for this club">use official crest</button>}
                      <button onClick={() => patchOpp({ logo: null })} className="text-pb-faintest hover:text-red-400 text-xs">✕</button>
                    </div>
                  )}
                </div>
              </section>
            )}

            {/* Players */}
            {showPlayers && (
              <section className="pb-card p-4">
                <div className="flex items-center justify-between mb-2">
                  <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">
                    Players <span className="ml-1 text-pb-faintest">{selectedPlayers.length}/{playerCap}</span>
                  </h2>
                  <div className="flex items-center gap-1.5">
                    {selectedPlayers.length > 1 && (alphaFrom
                      ? <button onClick={restorePlayerOrder} data-testid="order-restore" title="Put the players back in the order they were in before the A to Z sort"
                          className="font-mono text-[9px] tracking-wide2 px-2 py-1 rounded border pb-hairline transition-colors"
                          style={{ borderColor: 'var(--pb-accent)', color: 'var(--pb-accent)' }}>↺ BATTING ORDER</button>
                      : <button onClick={sortPlayersAlpha} data-testid="order-alpha" title="List the players A to Z by first name"
                          className="font-mono text-[9px] tracking-wide2 px-2 py-1 rounded border pb-hairline transition-colors text-pb-faint hover:text-pb-text">A TO Z BY FIRST NAME</button>)}
                    <button
                      onClick={() => setSwapNames(s => !s)}
                      className={`font-mono text-[9px] tracking-wide2 px-2 py-1 rounded border pb-hairline transition-colors ${swapNames ? 'text-pb-text' : 'text-pb-faint hover:text-pb-text'}`}
                      style={swapNames ? { borderColor: 'var(--pb-accent)', color: 'var(--pb-accent)' } : {}}
                    >↕ SWAP</button>
                  </div>
                </div>
                {selectedPlayers.length > 0 && (
                  <div className="flex flex-col gap-1.5 mb-3">
                    {selectedPlayers.map((sp, idx) => (
                      <SelectedPlayerRow key={sp.player.id} sp={sp} idx={idx}
                        isFirst={idx === 0} isLast={idx === selectedPlayers.length - 1}
                        onUpdate={patch => updatePlayer(idx, patch)}
                        onRemove={() => removePlayer(idx)}
                        onMoveUp={() => movePlayer(idx, -1)}
                        onMoveDown={() => movePlayer(idx, 1)}
                      />
                    ))}
                  </div>
                )}
                {selectedPlayers.some(sp => sp.debut) && !DEBUT_TEMPLATES.includes(templateId) && (
                  <p className="mb-3 text-[11px] text-pb-faint leading-relaxed" data-testid="debut-unsupported">
                    {tmpl.name} does not draw a debut tag. Layouts that do: <span className="text-pb-dim">{DEBUT_TEMPLATES.map(id => DEBUT_TEMPLATE_NAMES[id]).join(', ')}</span>.
                  </p>
                )}
                {!IS_AFL && selectedPlayers.length > 0 && (
                  <div className="mb-3 flex flex-col gap-1" data-testid="debut-check">
                    <button
                      onClick={() => checkDebuts(selectedPlayers, null)}
                      disabled={debutCheck?.status === 'loading'}
                      className="self-start font-mono text-[10px] tracking-wide2 px-2 py-1 rounded border pb-hairline text-pb-faint hover:text-pb-text disabled:opacity-50"
                    >{debutCheck?.status === 'loading' ? 'CHECKING…' : 'FIND DEBUTS'}</button>
                    <p className="text-[11px] text-pb-faintest leading-relaxed">
                      {debutCheck?.status === 'ok'
                        ? (debutCheck.debuts
                            ? `${debutCheck.debuts} marked as a debut: no earlier game on the club's record.`
                            : 'No debuts: every player has an earlier game on the club\'s record.')
                          + (debutCheck.unknown ? ` ${debutCheck.unknown} not in the club's player list, so left as they were.` : '')
                        : debutCheck?.status === 'err'
                          ? debutCheck.message
                          : 'Marks a player DEBUT when the club holds no earlier game for them. Switch any tag by hand with the DEBUT button on their row.'}
                    </p>
                  </div>
                )}
                {!IS_AFL && selectedPlayers.length > 0 && (
                  <div className="mb-3 flex flex-col gap-1" data-testid="milestone-watch">
                    <label className="flex items-center gap-2 text-[11px] text-pb-dim cursor-pointer select-none">
                      <input type="checkbox" checked={watchOn} onChange={(e) => setWatchOn(e.target.checked)} data-testid="milestone-watch-toggle" />
                      <span className="font-mono text-[10px] tracking-wide2">MILESTONE WATCH</span>
                    </label>
                    {watchOn && !WATCH_TEMPLATES.includes(templateId) && (
                      <p className="text-[11px] text-pb-faint leading-relaxed" data-testid="milestone-unsupported">
                        {tmpl.name} does not draw milestones. Layouts that do: <span className="text-pb-dim">{WATCH_TEMPLATES.map(id => WATCH_TEMPLATE_NAMES[id]).join(', ')}</span>.
                      </p>
                    )}
                    {watchOn && WATCH_TEMPLATES.includes(templateId) && (
                      <div className="text-[11px] leading-relaxed" data-testid="milestone-watch-status">
                        {watchState?.status === 'loading' && <p className="text-pb-faintest">Reading the club's milestones…</p>}
                        {watchState?.status === 'err' && (
                          <p className="text-pb-red">{watchState.message}. The post has no milestones until this is read.</p>
                        )}
                        {watchState?.status === 'ok' && watchState.data.stale && (
                          <p className="text-pb-red" data-testid="milestone-stale">
                            Not making this post: {watchState.data.stale_reason}
                          </p>
                        )}
                        {watchState?.status === 'ok' && !watchState.data.stale && (
                          <p className="text-pb-faintest">
                            {watchItems.length
                              ? (WATCH_STRIP_TEMPLATES.includes(templateId)
                                ? `${watchItems.length} on the strip, ${Object.keys(watchState.data.badges || {}).length} with a badge. `
                                : WATCH_PHOTO_ONLY.includes(templateId)
                                  ? `${tmpl.name} has no name list, so the photo leads with the player closest to a milestone. `
                                  : `${Object.keys(watchState.data.badges || {}).length} with a badge. `)
                              : 'Nobody in this XI is close to a club milestone. '}
                            {watchState.data.freshness === 'unknown'
                              ? 'The club has no sync history to check the figures against, so they are as the club last recorded them. '
                              : watchState.data.as_of
                                ? `Figures to the round of ${watchState.data.as_of}. `
                                : ''}
                            {watchState.data.known.length < watchIds.length
                              ? `${watchIds.length - watchState.data.known.length} not in the club's player list, so left out. `
                              : ''}
                          </p>
                        )}
                        <button onClick={() => setWatchNonce((n) => n + 1)} data-testid="milestone-recheck"
                          className="mt-1 font-mono text-[10px] tracking-wide2 px-2 py-1 rounded border pb-hairline text-pb-faint hover:text-pb-text">CHECK AGAIN</button>
                      </div>
                    )}
                  </div>
                )}
                {!IS_AFL && selectedPlayers.length < playerCap && (
                  manualPlayerOpen
                    ? <ManualPlayerForm roster={allPlayers} onAdd={onManualPlayer} onClose={() => setManualPlayerOpen(false)} />
                    : <button onClick={() => setManualPlayerOpen(true)} data-testid="add-manual-player"
                        className="mb-3 font-mono text-[10px] tracking-wide2 px-2 py-1 rounded border pb-hairline text-pb-faint hover:text-pb-text">+ ADD A PLAYER BY HAND</button>
                )}
                {selectedPlayers.length < playerCap && (
                  <>
                    <input value={playerSearch} onChange={e => setPlayerSearch(e.target.value)} placeholder="Search players..."
                      className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text placeholder:text-pb-faintest mb-2" />
                    <div className="max-h-48 overflow-y-auto flex flex-col gap-0.5">
                      {filteredPlayers.filter(p => !selectedPlayers.find(sp => sp.player.id === p.id)).map(p => (
                        <button key={p.id} onClick={() => addPlayer(p)}
                          className="text-left px-3 py-1.5 rounded hover:bg-pb-surface2 text-sm text-pb-text flex items-center gap-2 group">
                          {p.photo_url && <img src={`${BASE_URL}/images/players/${p.id}/photo`} alt="" className="w-6 h-6 rounded-full object-cover object-top" />}
                          <span className="flex-1 truncate">{p.display_name || p.name}</span>
                          {p.player_role && <span className="font-mono text-[9px] text-pb-faintest">{p.player_role}</span>}
                          <span className="text-pb-faintest group-hover:text-pb-accent text-xs">+</span>
                        </button>
                      ))}
                    </div>
                  </>
                )}
              </section>
            )}

            {templateId === 'T12' && (
              <section className="pb-card p-4" data-testid="lineup-card-style">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-1">Card look</h2>
                <p className="text-[11px] text-pb-faint leading-relaxed mb-3">These are saved for your club, so every new lineup card opens with them.</p>

                <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Background photo</label>
                <div className="flex flex-wrap items-center gap-2 mb-2">
                  <label className="px-2.5 py-1.5 rounded border pb-hairline2 text-xs font-mono text-pb-dim hover:text-pb-text hover:border-pb-accent cursor-pointer">
                    Upload photo
                    <input type="file" accept="image/*" className="hidden" data-testid="lineup-card-bg-input"
                      onChange={(e) => { uploadCardImage(e.target.files?.[0], 'bgUrl'); e.target.value = '' }} />
                  </label>
                  {lineupCard.bgUrl && <button onClick={() => patchLineupCard({ bgUrl: '' })} className="text-xs font-mono text-pb-faint hover:text-pb-text">Remove</button>}
                </div>
                {bgAssets.length > 0 && (
                  <div className="grid grid-cols-4 gap-1.5 mb-3">
                    {bgAssets.filter((a) => !a._tmp).slice(0, 8).map((a) => (
                      <button key={a.id} onClick={() => patchLineupCard({ bgUrl: a.url })} title={a.name}
                        className={`aspect-square rounded overflow-hidden border ${lineupCard.bgUrl === a.url ? 'border-pb-accent' : 'pb-hairline'}`}>
                        <img src={a.url} alt={a.name} className="w-full h-full object-cover" />
                      </button>
                    ))}
                  </div>
                )}
                {!lineupCard.bgUrl && <p className="text-[11px] text-pb-faintest mb-3">No photo yet, so the card shows the wash colour on its own.</p>}

                <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Colour wash over the photo</label>
                <div className="flex items-center gap-3 mb-1">
                  <input type="color" data-testid="lineup-card-wash" value={lineupCard.wash || cardWashDefault(activePalette.accent)} onChange={(e) => patchLineupCard({ wash: e.target.value })}
                    className="w-8 h-8 rounded cursor-pointer border-0 bg-transparent p-0" />
                  <input type="range" min="0" max="1" step="0.05" value={lineupCard.washOpacity} onChange={(e) => patchLineupCard({ washOpacity: Number(e.target.value) })}
                    className="flex-1" aria-label="Wash strength" />
                  <span className="font-mono text-[10px] text-pb-faint w-9 text-right">{Math.round(lineupCard.washOpacity * 100)}%</span>
                  {lineupCard.wash && <button onClick={() => patchLineupCard({ wash: '' })} className="text-xs font-mono text-pb-faint hover:text-pb-text">Auto</button>}
                </div>
                <p className="text-[11px] text-pb-faintest mb-3">{lineupCard.wash ? 'Your colour' : 'Auto: a deep shade of the palette accent'}</p>

                <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Corner design</label>
                <div className="flex items-center gap-3 mb-3">
                  <input type="color" data-testid="lineup-card-corner" value={lineupCard.corner || activePalette.accent} onChange={(e) => patchLineupCard({ corner: e.target.value })}
                    className="w-8 h-8 rounded cursor-pointer border-0 bg-transparent p-0" />
                  <span className="text-[11px] text-pb-faint flex-1">{lineupCard.corner ? 'Your colour' : 'Auto: the palette accent'}</span>
                  {lineupCard.corner && <button onClick={() => patchLineupCard({ corner: '' })} className="text-xs font-mono text-pb-faint hover:text-pb-text">Auto</button>}
                </div>

                <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Player list colour</label>
                <div className="flex items-center gap-3 mb-3">
                  <input type="color" data-testid="lineup-card-panel" value={lineupCard.panel || activePalette.accent} onChange={(e) => patchLineupCard({ panel: e.target.value })}
                    className="w-8 h-8 rounded cursor-pointer border-0 bg-transparent p-0" />
                  <span className="text-[11px] text-pb-faint flex-1">{lineupCard.panel ? 'Your colour' : 'Auto: the palette accent'}</span>
                  {lineupCard.panel && <button onClick={() => patchLineupCard({ panel: '' })} className="text-xs font-mono text-pb-faint hover:text-pb-text">Auto</button>}
                </div>

                <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Logo</label>
                <div className="flex flex-wrap items-center gap-2 mb-1">
                  <label className="px-2.5 py-1.5 rounded border pb-hairline2 text-xs font-mono text-pb-dim hover:text-pb-text hover:border-pb-accent cursor-pointer">
                    Upload logo
                    <input type="file" accept="image/*" className="hidden" data-testid="lineup-card-logo-input"
                      onChange={(e) => { uploadCardImage(e.target.files?.[0], 'logoUrl'); e.target.value = '' }} />
                  </label>
                  {lineupCard.logoUrl && <button onClick={() => patchLineupCard({ logoUrl: '' })} className="text-xs font-mono text-pb-faint hover:text-pb-text">Use club logo</button>}
                </div>
                <p className="text-[11px] text-pb-faintest mb-2">
                  {lineupLogoSrc
                    ? `${lineupCard.logoUrl ? 'Your uploaded logo' : 'Your club logo'}, ${lineupLogoRatio >= 1.2 ? `wide (${lineupLogoRatio.toFixed(1)} to 1)` : lineupLogoRatio <= 0.85 ? 'tall' : 'square-ish'}. The card sizes its box to fit.`
                    : 'No club logo yet. Upload one here or add it in Settings.'}
                </p>
                <div className="flex items-center gap-3">
                  <span className="font-mono text-[10px] text-pb-faint uppercase">Size</span>
                  <input type="range" min="0.5" max="1.3" step="0.05" value={lineupCard.logoScale} onChange={(e) => patchLineupCard({ logoScale: Number(e.target.value) })}
                    className="flex-1" aria-label="Logo size" />
                  <span className="font-mono text-[10px] text-pb-faint w-9 text-right">{Math.round(lineupCard.logoScale * 100)}%</span>
                </div>
                {cardUploadError && <p className="text-[11px] text-red-400 mt-2" role="alert">{cardUploadError}</p>}
              </section>
            )}

            {/* A hero photo is a SLOT the layout draws around — a cut-out figure
                behind the type, cropped to that layout's own window — so it only
                exists on the layouts built with one. Say which those are rather
                than leaving the section silently absent, which reads as a
                control that has gone missing. */}
            {!showHeroImage && !isBlankTab && activeTab !== 'scorecard' && activeTab !== 'events' && (
              <section className="pb-card p-4" data-testid="hero-unavailable">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-1">Hero image</h2>
                <p className="text-[11px] text-pb-faint leading-relaxed">
                  {tmpl.name} has no hero slot — its layout is fixed. The layouts that do are{' '}
                  <span className="text-pb-dim">{HERO_SLOT_LAYOUT_NAMES.join(', ')}</span>.
                </p>
                <p className="text-[11px] text-pb-faint leading-relaxed mt-1.5">
                  To put a photo on this one, add it from <button onClick={() => setTool('photos')} className="underline underline-offset-2 text-pb-dim hover:text-pb-text">Photos</button> — it lands as a block you can move, and sits on top of the layout.
                </p>
              </section>
            )}

            {/* Hero Image */}
            {showHeroImage && (
              <section className="pb-card p-4">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-1">Hero Image</h2>
                <p className="text-[11px] text-pb-faint mb-3">Transparent PNG recommended for best results. Any image with a solid background can be cut out with Edit.</p>
                {!IS_AFL && selectedPlayers.length > 0 && (!['C1', 'C3', 'C5'].includes(panelId) || heroMode === 'player') && (
                  <HeroShotPicker value={shotChoice} onChange={setShotChoice}
                    hasAlt={selectedPlayers.some(sp => sp.player.hero_photo_url || sp.player.action_photo_url)} />
                )}
                {HERO_PLAYER_TEMPLATES.includes(templateId) && selectedPlayers.length > 0 && (
                  <div className="mb-3">
                    <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Hero Player</label>
                    <select
                      value={heroPlayerId}
                      onChange={e => setHeroPlayerId(e.target.value)}
                      className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text"
                    >
                      <option value="">{milestoneHero ? `Auto: ${milestoneHero.name}, closest to a milestone` : 'Auto — captain, else 1st in order'}</option>
                      {selectedPlayers.map(sp => (
                        <option key={sp.player.id} value={sp.player.id}>
                          {(sp.player.display_name || sp.player.name)}{sp.player.photo_url ? '' : ' · no photo'}
                        </option>
                      ))}
                    </select>
                    <p className="text-[11px] text-pb-faintest mt-1">
                      {heroImage.blobUrl ? 'Uploaded Hero Image below overrides this.' : 'Pick whose photo fills the hero slot. Upload below to override.'}
                    </p>
                    {milestoneHeroMissing && (
                      <p className="text-[11px] text-pb-faintest mt-1" data-testid="milestone-hero-nophoto">
                        Someone in this XI has a milestone coming, but none of them has a photo, so the hero is the captain. Pick a player or upload a photo to lead with it.
                      </p>
                    )}
                    {HERO_MARK_TEMPLATES.includes(templateId) && (
                      <label className="flex items-start gap-2 mt-2 cursor-pointer" data-testid="mark-hero">
                        <input type="checkbox" checked={markHeroOn} onChange={e => setMarkHero(e.target.checked)} className="mt-0.5" />
                        <span className="text-[11px] text-pb-dim leading-relaxed">
                          Mark the player in the photo
                          <span className="block text-pb-faintest">Shades their row in the list, so the post shows whose picture it is.</span>
                        </span>
                      </label>
                    )}
                  </div>
                )}
                {templateId === 'T11' && (
                  <div className="mb-3" data-testid="split-panel">
                    <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Panel colour</label>
                    <div className="flex items-center gap-3">
                      <input type="color" value={splitPanel || autoPanelColor(activePalette.accent)} onChange={e => setSplitPanel(e.target.value)}
                        className="w-8 h-8 rounded cursor-pointer border-0 bg-transparent p-0" />
                      <span className="text-[11px] text-pb-faint flex-1">{splitPanel ? 'Your colour' : 'Auto: a light tint of the palette accent'}</span>
                      {splitPanel && <button onClick={() => setSplitPanel('')} className="text-xs font-mono text-pb-faint hover:text-pb-text">Auto</button>}
                    </div>
                  </div>
                )}
                {['C1', 'C3', 'C5'].includes(panelId) && (
                  <div className="flex gap-2 mb-3">
                    <button
                      onClick={() => setHeroMode('player')}
                      className={`flex-1 py-1.5 rounded border text-xs font-mono transition-colors ${heroMode === 'player' ? '' : 'text-pb-faint border-transparent hover:border-pb-hairline'}`}
                      style={heroMode === 'player' ? { borderColor: 'var(--pb-accent)', color: 'var(--pb-accent)' } : {}}
                    >Player Picture</button>
                    <button
                      onClick={() => setHeroMode('hero')}
                      className={`flex-1 py-1.5 rounded border text-xs font-mono transition-colors ${heroMode === 'hero' ? '' : 'text-pb-faint border-transparent hover:border-pb-hairline'}`}
                      style={heroMode === 'hero' ? { borderColor: 'var(--pb-accent)', color: 'var(--pb-accent)' } : {}}
                    >Hero Image</button>
                  </div>
                )}
                {(!['C1', 'C3', 'C5'].includes(panelId) || heroMode === 'hero') && (
                  <div className="flex flex-col gap-3">
                    <label className="flex items-center gap-3 cursor-pointer group">
                      <span className="px-3 py-2 rounded border pb-hairline text-xs font-mono text-pb-faint group-hover:bg-pb-surface2 transition-colors">Choose File</span>
                      <span className="text-[11px] text-pb-faint truncate">{heroImage.blobUrl ? 'Image selected' : 'No file chosen'}</span>
                      <input type="file" accept="image/png,image/webp,image/jpeg" onChange={handleHeroFile} className="sr-only" data-testid="hero-photo-input" />
                    </label>
                    {heroImage.blobUrl && (
                      <div className="flex items-start gap-3">
                        <img src={heroImage.blobUrl} alt="Hero preview" className="w-16 h-16 object-contain rounded bg-pb-surface2" />
                        <div className="flex flex-col gap-2 flex-1">
                          <button
                            onClick={() => setEditor({ key: 'hero', source: heroImage.blobUrl })}
                            className="text-xs font-mono text-pb-faint hover:text-pb-text text-left"
                          >
                            ✎ Edit (crop / remove background)
                          </button>
                          <button onClick={() => { URL.revokeObjectURL(heroImage.blobUrl); setHeroImage({ blobUrl: null }); setHeroFocus(DEFAULT_HERO_FOCUS) }}
                            className="text-xs text-pb-faintest hover:text-red-400 font-mono text-left">Remove image</button>
                        </div>
                      </div>
                    )}
                    {/* Framing works on whatever is actually in the slot — an
                        upload, or the featured player's own headshot when
                        there is no upload to override it. */}
                    {HERO_FOCUS_TEMPLATES.includes(templateId) && (
                      <HeroFocusControl
                        src={heroImage.blobUrl || heroSrcOf(featuredOf(templatePlayers, heroIdEff)) || null}
                        value={heroFocus}
                        onChange={setHeroFocus}
                        defaults={DEFAULT_HERO_FOCUS}
                        aspect={HERO_CROP_ASPECT[templateId]}
                      />
                    )}
                  </div>
                )}
              </section>
            )}

            {/* T7 Milestone */}
            {templateId === 'T7' && (
              <section className="pb-card p-4">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-3">Milestone Data</h2>
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Value (big number)"><TextInput value={milestone.value} onChange={v => setMilestone(m => ({ ...m, value: v }))} placeholder="200" /></Field>
                  <Field label="Unit"><TextInput value={milestone.unit} onChange={v => setMilestone(m => ({ ...m, unit: v }))} placeholder="GAMES" /></Field>
                  <div className="col-span-2"><Field label="Reason (eyebrow)"><TextInput value={milestone.reason} onChange={v => setMilestone(m => ({ ...m, reason: v }))} placeholder="200TH GAME FOR THE CLUB" /></Field></div>
                  <div className="col-span-2"><Field label="Detail line"><TextInput value={milestone.detail} onChange={v => setMilestone(m => ({ ...m, detail: v }))} placeholder={IS_AFL ? '15 seasons · 312 goals' : '15 seasons · 4,872 runs'} /></Field></div>
                  {selectedPlayers.length > 0 && (
                    <div className="col-span-2">
                      <Field label="Featured Player">
                        <select value={milestone.playerIdx} onChange={e => setMilestone(m => ({ ...m, playerIdx: +e.target.value }))}
                          className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text">
                          {selectedPlayers.map((sp, i) => <option key={i} value={i}>{sp.player._name || sp.player.display_name || sp.player.name}</option>)}
                        </select>
                      </Field>
                    </div>
                  )}
                </div>
              </section>
            )}

            {/* C1 Announcement */}
            {(panelId === 'C1' || panelId === 'C5') && (
              <section className="pb-card p-4">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-3">Announcement</h2>
                <div className="grid grid-cols-1 gap-3">
                  <Field label="Kind (eyebrow chip)"><TextInput value={announcement.kind} onChange={v => setAnnouncement(a => ({ ...a, kind: v }))} placeholder="APPOINTMENT" /></Field>
                  <Field label="Headline"><TextInput value={announcement.headline} onChange={v => setAnnouncement(a => ({ ...a, headline: v }))} placeholder="NAMED CAPTAIN" /></Field>
                  <Field label="Subheadline"><TextInput value={announcement.subheadline} onChange={v => setAnnouncement(a => ({ ...a, subheadline: v }))} placeholder={`FOR THE ${cricketSeasonOf()} SEASON`} /></Field>
                  {selectedPlayers.length > 0 && (
                    <Field label="Player">
                      <select value={announcement.playerIdx} onChange={e => setAnnouncement(a => ({ ...a, playerIdx: +e.target.value }))}
                        className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text">
                        {selectedPlayers.map((sp, i) => <option key={i} value={i}>{sp.player._name || sp.player.display_name || sp.player.name}</option>)}
                      </select>
                    </Field>
                  )}
                </div>
              </section>
            )}

            {/* C2 Toss */}
            {panelId === 'C2' && (
              <section className="pb-card p-4">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-3">Toss Result</h2>
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Toss Won By">
                    <select value={toss.winner} onChange={e => setToss(t => ({ ...t, winner: e.target.value }))}
                      className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text">
                      <option value="TEAM">Us ({team.name})</option>
                      <option value="OPPONENT">Them ({oppData.name})</option>
                    </select>
                  </Field>
                  <Field label="Decision">
                    <select value={toss.decision} onChange={e => setToss(t => ({ ...t, decision: e.target.value }))}
                      className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text">
                      <option value="BAT">Bat first</option>
                      <option value="BOWL">Bowl first</option>
                    </select>
                  </Field>
                </div>
              </section>
            )}

            {/* Team of the week */}
            {activeTab === 'totw' && (
              <section className="pb-card p-4" data-testid="totw-section">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-3">Team of the Week</h2>
                <TotwControls t={totwControls} />
                <label className="flex items-center gap-2 mt-3 text-xs font-mono text-pb-text cursor-pointer">
                  <input type="checkbox" checked={totwOpts.showPoints} onChange={(e) => setTotwOpts(o => ({ ...o, showPoints: e.target.checked }))} />
                  Show points on the post
                </label>
                {selectedPlayers.length > 0 && (
                  <div className="mt-4">
                    <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Stat lines</label>
                    <div className="flex flex-col gap-1.5">
                      {selectedPlayers.map((sp, i) => (
                        <div key={sp.player.id} className="flex items-center gap-2">
                          <span className="font-mono text-[10px] text-pb-faintest w-5 shrink-0">{String(i + 1).padStart(2, '0')}</span>
                          <span className="text-xs text-pb-dim w-24 shrink-0 truncate">{sp.player._name || sp.player.display_name || sp.player.name}</span>
                          <input value={sp.totw?.line || ''} placeholder="87 (54) · 2/22"
                            onChange={(e) => updatePlayer(i, { totw: { ...(sp.totw || {}), line: e.target.value } })}
                            className="flex-1 min-w-0 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-xs text-pb-text font-mono placeholder:text-pb-faintest" />
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </section>
            )}

            {/* Milestones */}
            {activeTab === 'milestones' && (
              <section className="pb-card p-4" data-testid="milestones-section">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-3">Milestones</h2>
                <MilestonePicker status={msImport.status} rows={msRows} picks={msPicks} windowKey={msWindow} search={msSearch}
                      onWindow={setMsWindow} onSearch={setMsSearch} onToggle={toggleMilestone} onTickShown={tickShownMilestones}
                      onClear={() => setMsPicks([])} onLoad={loadMilestones} />
                <div className="mt-4 flex flex-col gap-3">
                  <Field label="Heading (optional)"><TextInput value={msOpts.title} onChange={v => setMsOpts(o => ({ ...o, title: v }))} placeholder="MILESTONES" /></Field>
                  <label className="flex items-center gap-2 text-xs font-mono text-pb-text cursor-pointer">
                    <input type="checkbox" checked={msOpts.showDates} onChange={(e) => setMsOpts(o => ({ ...o, showDates: e.target.checked }))} />
                    Show the date each was reached
                  </label>
                  <p className="text-[11px] text-pb-faintest leading-relaxed">The Round and Date in Match Info print under the heading. Cards run in the order they were ticked.</p>
                </div>
              </section>
            )}

            {/* C3 Player Spotlight */}
            {panelId === 'C3' && (
              <section className="pb-card p-4">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-3">Player Spotlight</h2>

                {/* Match-link import — works out the player of the match and fills
                    the stat tiles; the manual list below stays for fine-tuning. */}
                <div className="mb-4 p-3 rounded border pb-hairline bg-pb-surface2">
                  <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mb-2">Auto-fill from match link</p>
                  {potmImportControls}
                  <p className="font-mono text-[9px] mt-1.5 text-pb-faintest">Importing replaces the stats below. Fine-tune them there after.</p>
                </div>

                {selectedPlayers.length > 0 && (
                  <div className="mb-3">
                    <Field label="Featured Player">
                      <select value={motm.playerIdx} onChange={e => setMotm(m => ({ ...m, playerIdx: +e.target.value }))}
                        className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text">
                        {selectedPlayers.map((sp, i) => <option key={i} value={i}>{sp.player._name || sp.player.display_name || sp.player.name}</option>)}
                      </select>
                    </Field>
                  </div>
                )}
                <div className="mb-3">
                  <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Stats (up to 4)</label>
                  <div className="flex flex-col gap-2">
                    {motm.stats.map((s, i) => (
                      <StatRow key={i} stat={s}
                        onChange={v => setMotm(m => { const next = [...m.stats]; next[i] = v; return { ...m, stats: next } })}
                        onRemove={() => setMotm(m => ({ ...m, stats: m.stats.filter((_, j) => j !== i) }))} />
                    ))}
                    {motm.stats.length < 4 && (
                      <button onClick={() => setMotm(m => ({ ...m, stats: [...m.stats, { label: '', value: '' }] }))}
                        className="text-left text-xs text-pb-faint hover:text-pb-accent font-mono">+ Add stat</button>
                    )}
                  </div>
                </div>
                <Field label="Summary quote">
                  <textarea value={motm.summary} onChange={e => setMotm(m => ({ ...m, summary: e.target.value }))} rows={2}
                    placeholder="A brief description of their performance..."
                    className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text placeholder:text-pb-faintest resize-none" />
                </Field>
              </section>
            )}

            {/* Final Score — C4 + the single-match result layouts (RS*) */}
            {activeTab === 'result' && (
              <section className="pb-card p-4">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-3">Match Result</h2>

                {/* PlayCricket URL import — auto top 3 batters & bowlers (both sides),
                    scores, result, MOTM + matched player photos. Everything stays editable. */}
                <div className="mb-4 p-3 rounded border pb-hairline bg-pb-surface2">
                  <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mb-2">Auto-fill from match link</p>
                  <div className="flex gap-2">
                    <input type="text" value={resUrlInput} onChange={e => { setResUrlInput(e.target.value); setResUrlStatus(null); setResPicks(null) }}
                      placeholder="Match link from play.cricket.com.au, or a match ID"
                      className="flex-1 bg-pb-surface border pb-hairline rounded px-2 py-1.5 text-xs text-pb-text font-mono"
                      onKeyDown={e => e.key === 'Enter' && handleResultImport()} />
                    <button onClick={handleResultImport} disabled={resUrlStatus === 'loading'}
                      className="px-3 py-1.5 rounded text-xs font-mono tracking-wide2 shrink-0 disabled:opacity-50"
                      style={{ background: 'var(--pb-accent)', color: 'var(--pb-bg)' }}>
                      {resUrlStatus === 'loading' ? 'Loading…' : 'Import'}
                    </button>
                  </div>
                  <p className="text-pb-faintest text-[10px] mt-1.5 leading-relaxed">{LINK_HELP}</p>
                  {resUrlStatus && resUrlStatus !== 'loading' && (
                    <p className={`font-mono text-[9px] mt-1.5 ${resUrlStatus === 'ok' ? 'text-green-400' : 'text-red-400'}`}>
                      {resUrlStatus === 'ok' ? '✓ Top performers, scores & MOTM filled — review below' : `✗ ${resUrlStatus}`}
                    </p>
                  )}
                  <MatchPickList picks={resPicks} onPick={loadResultMatch} onDismiss={() => setResPicks(null)} />
                  <ClubGamesPicker orgId={settings?.id} onPick={loadResultMatch} busy={resUrlStatus === 'loading'} />
                  <p className="font-mono text-[9px] mt-1.5 text-pb-faintest">Pulls the top 3 batters & bowlers for both sides and matches your players for photos.</p>
                </div>

                <div className="grid grid-cols-2 gap-3 mb-4">
                  <div className="col-span-2"><Field label="Grade"><TextInput value={result.grade} onChange={v => setResult(r => ({ ...r, grade: v }))} placeholder="1ST GRADE" /></Field></div>
                  {templateId === 'C4' && (
                    <label className="col-span-2 flex items-center gap-2 cursor-pointer" data-testid="result-swap">
                      <input type="checkbox" checked={resultSwap} onChange={e => setResultSwap(e.target.checked)} />
                      <span className="text-[11px] text-pb-dim font-mono">Swap sides: club name and logo on the left, RESULT and details on the right</span>
                    </label>
                  )}
                  <Field label="Winner">
                    <select value={result.winner} onChange={e => setResult(r => ({ ...r, winner: e.target.value }))}
                      className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text">
                      <option value="TEAM">Us ({team.name})</option>
                      <option value="OPPONENT">Them ({oppData.name})</option>
                      <option value="TIE">No winner (tie, abandoned, no result)</option>
                    </select>
                  </Field>
                  {result.winner === 'TIE' && (
                    <div className="col-span-2 grid grid-cols-2 gap-3">
                      <Field label="No winner because">
                        <select value={result.noWinner || 'TIE'} onChange={e => setResult(r => ({ ...r, noWinner: e.target.value }))}
                          className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text">
                          {NO_WINNER_KINDS.map(k => <option key={k.key} value={k.key}>{k.label}</option>)}
                        </select>
                      </Field>
                      {result.noWinner === 'CUSTOM' && (
                        <Field label="Words on the post"><TextInput value={result.noWinnerText || ''} onChange={v => setResult(r => ({ ...r, noWinnerText: v }))} placeholder="MATCH ABANDONED" /></Field>
                      )}
                    </div>
                  )}
                  <Field label="Margin"><TextInput value={result.margin} onChange={v => setResult(r => ({ ...r, margin: v }))} placeholder="BY 4 WICKETS" /></Field>
                  <Field label="Our Score"><TextInput value={result.teamScore} onChange={v => setResult(r => ({ ...r, teamScore: v }))} placeholder="6/188" /></Field>
                  <Field label="Their Score"><TextInput value={result.oppScore} onChange={v => setResult(r => ({ ...r, oppScore: v }))} placeholder="184" /></Field>
                  {tmpl.kind === 'singleresult' && <>
                    <Field label="Our Overs"><TextInput value={result.teamOvers} onChange={v => setResult(r => ({ ...r, teamOvers: v }))} placeholder="38.2" /></Field>
                    <Field label="Their Overs"><TextInput value={result.oppOvers} onChange={v => setResult(r => ({ ...r, oppOvers: v }))} placeholder="49.1" /></Field>
                  </>}
                  <div className={tmpl.kind === 'singleresult' ? '' : 'col-span-2'}>
                    <Field label="MOTM Surname"><TextInput value={result.motmLast} onChange={v => setResult(r => ({ ...r, motmLast: v }))} placeholder="OKAFOR" /></Field>
                  </div>
                  {tmpl.kind === 'singleresult' && <>
                    <Field label="MOTM First"><TextInput value={result.motmFirst} onChange={v => setResult(r => ({ ...r, motmFirst: v }))} placeholder="JAMES" /></Field>
                    <Field label="MOTM Role"><TextInput value={result.motmRole} onChange={v => setResult(r => ({ ...r, motmRole: v }))} placeholder="ALL-ROUNDER" /></Field>
                    <Field label="MOTM Batting"><TextInput value={result.motmBat} onChange={v => setResult(r => ({ ...r, motmBat: v }))} placeholder="94* (71)" /></Field>
                    <Field label="MOTM Bowling"><TextInput value={result.motmBowl} onChange={v => setResult(r => ({ ...r, motmBowl: v }))} placeholder="2/24" /></Field>
                  </>}
                </div>

                {/* POTM image — Star of the Day shows a player profile photo or an
                    uploaded hero image in place of the initials (RS4 feedback). */}
                {templateId !== 'RS7' && templateId !== 'RS8' && (
                <div className="mb-4 pt-3 border-t pb-hairline">
                  <div className="flex items-center justify-between mb-2">
                    <label className="font-mono text-[10px] tracking-wide2 text-pb-faint uppercase">POTM Photo</label>
                    <span className="font-mono text-[9px] text-pb-faintest">Star of the Day layout</span>
                  </div>
                  <div className="flex gap-2 mb-2">
                    <button onClick={() => setHeroMode('player')}
                      className={`flex-1 py-1.5 rounded border text-xs font-mono transition-colors ${heroMode === 'player' ? '' : 'text-pb-faint border-transparent hover:border-pb-hairline'}`}
                      style={heroMode === 'player' ? { borderColor: 'var(--pb-accent)', color: 'var(--pb-accent)' } : {}}
                    >Player Photo</button>
                    <button onClick={() => setHeroMode('hero')}
                      className={`flex-1 py-1.5 rounded border text-xs font-mono transition-colors ${heroMode === 'hero' ? '' : 'text-pb-faint border-transparent hover:border-pb-hairline'}`}
                      style={heroMode === 'hero' ? { borderColor: 'var(--pb-accent)', color: 'var(--pb-accent)' } : {}}
                    >Hero Image</button>
                  </div>
                  {heroMode === 'player' ? (
                    <>
                      <select value={result.motmPlayerId} onChange={e => setResult(r => ({ ...r, motmPlayerId: e.target.value }))}
                        className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text">
                        <option value="">No photo — initials</option>
                        {allPlayers.map(p => (
                          <option key={p.id} value={p.id}>
                            {(p.display_name || p.name)}{p.photo_url ? '' : ' · no photo'}
                          </option>
                        ))}
                      </select>
                      {(() => {
                        const mp = playerForPid(result.motmPlayerId)
                        if (mp?.photo_url) return (
                          <div className="flex items-center gap-2 mt-2">
                            <img src={`${BASE_URL}/images/players/${mp.id}/photo`} alt="" className="w-12 h-12 rounded-full object-cover object-top" />
                            <span className="text-[11px] text-pb-faint">{mp.display_name || mp.name}</span>
                          </div>
                        )
                        if (result.motmPlayerId) return <p className="text-[11px] text-pb-faintest mt-1">This player has no profile photo — initials will show.</p>
                        return null
                      })()}
                    </>
                  ) : (
                    <div className="flex flex-col gap-2">
                      <label className="flex items-center gap-3 cursor-pointer group">
                        <span className="px-3 py-2 rounded border pb-hairline text-xs font-mono text-pb-faint group-hover:bg-pb-surface2 transition-colors">Choose File</span>
                        <span className="text-[11px] text-pb-faint truncate">{heroImage.blobUrl ? 'Image selected' : 'No file chosen'}</span>
                        <input type="file" accept="image/png,image/webp,image/jpeg" onChange={handleHeroFile} className="sr-only" />
                      </label>
                      {heroImage.blobUrl && (
                        <div className="flex items-start gap-3">
                          <img src={heroImage.blobUrl} alt="Hero preview" className="w-16 h-16 object-contain rounded bg-pb-surface2" />
                          <div className="flex flex-col gap-2 flex-1">
                            <button onClick={() => setEditor({ key: 'hero', source: heroImage.blobUrl })}
                              className="text-xs font-mono text-pb-faint hover:text-pb-text text-left">✎ Edit (crop / remove background)</button>
                            <button onClick={() => { URL.revokeObjectURL(heroImage.blobUrl); setHeroImage({ blobUrl: null }); setHeroFocus(DEFAULT_HERO_FOCUS) }}
                              className="text-xs text-pb-faintest hover:text-red-400 font-mono text-left">Remove image</button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
                )}

                {[
                  { side: 'team', label: `Our Batters`, type: 'topBatters' },
                  { side: 'team', label: `Our Bowlers`, type: 'topBowlers' },
                  { side: 'opponent', label: `Their Batters`, type: 'topBatters' },
                  { side: 'opponent', label: `Their Bowlers`, type: 'topBowlers' },
                ].map(({ side, label, type }) => (
                  <div key={`${type}-${side}`} className="mb-3">
                    <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">{label}</label>
                    <div className="flex flex-col gap-1.5">
                      {result[type][side].map((p, i) => (
                        <PerformerRow key={i} p={p}
                          onChange={v => setResult(r => {
                            const next = { ...r, [type]: { ...r[type], [side]: [...r[type][side]] } }
                            next[type][side][i] = v
                            return next
                          })}
                          onRemove={() => setResult(r => {
                            const next = { ...r, [type]: { ...r[type], [side]: r[type][side].filter((_, j) => j !== i) } }
                            return next
                          })}
                        />
                      ))}
                      {result[type][side].length < 3 && (
                        <button onClick={() => setResult(r => ({ ...r, [type]: { ...r[type], [side]: [...r[type][side], { last: '', line: '' }] } }))}
                          className="text-left text-xs text-pb-faint hover:text-pb-accent font-mono">+ Add</button>
                      )}
                    </div>
                  </div>
                ))}
              </section>
            )}

            {/* Highlights Cover (RS8): the one photo the whole post is built on */}
            {activeTab === 'result' && templateId === 'RS8' && (
              <section className="pb-card p-4" data-testid="highlights-cover-look">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-1">Highlights Cover</h2>
                <p className="text-[11px] text-pb-faint mb-3">Your photo fills the post. The title and one score card for both teams sit over the foot of it. The top row is the winner unless you know who batted first.</p>
                <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Cover photo</label>
                <div className="flex flex-col gap-3">
                  <label className="flex items-center gap-3 cursor-pointer group">
                    <span className="px-3 py-2 rounded border pb-hairline text-xs font-mono text-pb-faint group-hover:bg-pb-surface2 transition-colors">Choose File</span>
                    <span className="text-[11px] text-pb-faint truncate">{heroImage.blobUrl ? 'Photo selected' : 'No file chosen'}</span>
                    <input type="file" accept="image/png,image/webp,image/jpeg" onChange={handleHeroFile} className="sr-only" data-testid="highlights-photo-input" />
                  </label>
                  {heroImage.blobUrl && (
                    <div className="flex items-start gap-3">
                      <img src={heroImage.blobUrl} alt="Cover preview" className="w-16 h-16 object-cover rounded bg-pb-surface2" />
                      <div className="flex flex-col gap-2 flex-1">
                        <button onClick={() => setEditor({ key: 'hero', source: heroImage.blobUrl })}
                          className="text-xs font-mono text-pb-faint hover:text-pb-text text-left">✎ Edit (crop)</button>
                        <button onClick={() => { URL.revokeObjectURL(heroImage.blobUrl); setHeroImage({ blobUrl: null }); setHighlightsFocus(HIGHLIGHTS_FOCUS) }}
                          className="text-xs text-pb-faintest hover:text-red-400 font-mono text-left">Remove photo</button>
                      </div>
                    </div>
                  )}
                  {!heroImage.blobUrl && <p className="text-[11px] text-pb-faintest">Without a photo the cover sits on a dark ground. Add the match photo the whole carousel opens with.</p>}
                  <HeroFocusControl src={heroImage.blobUrl || null} value={highlightsFocus} onChange={setHighlightsFocus} defaults={HIGHLIGHTS_FOCUS} aspect={W / H} />
                </div>
              </section>
            )}

            {/* Past results against the opponent, on the layouts that draw them */}
            {/* Older built-in layouts: the past results ride as a block on top, placed for the club */}
            {!PAST_TEMPLATES.includes(templateId) && !PAST_ROUND_TEMPLATES.includes(templateId) && PAST_BLOCK_TABS.includes(activeTab) && !IS_AFL && !isAssoc && (() => {
              const blocks = layer.items.filter(isPastBlock)
              const on = blocks.length > 0
              const place = () => {
                const spot = PAST_BLOCK_SPOTS[templateId]?.[shapeOf(W, H)]
                const slot = sponsorSlotFor(templateId, W, H, 1)
                const h = spot?.h || 64
                const y = spot ? spot.y : slot && slot.y > H * 0.5 ? slot.y - h - 18 : H - h - 96
                addBlock('data', { kind: 'past', x: 60, y: Math.max(20, Math.round(y)), w: W - 120, h })
              }
              return (
                <section className="pb-card p-4" data-testid="past-meetings">
                  <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-1">Past results against them</h2>
                  <label className="flex items-center gap-2 text-[12px] text-pb-text mb-1.5">
                    <input type="checkbox" checked={on} data-testid="past-block-on"
                      onChange={(e) => { if (e.target.checked) { if (!pastOpts.on) setPastOpts((o) => ({ ...o, on: true })); place() } else blocks.forEach((b) => hRemove(b.id)) }} />
                    Show our record and last five results on the post
                  </label>
                  <label className="flex items-center gap-2 text-[12px] text-pb-text mb-2">
                    <input type="checkbox" checked={pastOpts.gradeOnly} disabled={!on} data-testid="past-grade" onChange={(e) => setPastOpts((o) => ({ ...o, gradeOnly: e.target.checked }))} />
                    Only games in {pastGrade || 'this grade (set it in Match Info)'}
                  </label>
                  <p className="text-[11px] text-pb-dim leading-snug" data-testid="past-status">
                    {!on ? `It goes on as a strip above the sponsors. Drag it anywhere, and pick a dark, light or no backing on the bar under the canvas.`
                      : !pastOpp.trim() ? 'Type the opponent in Opponent to look up your games against them.'
                        : pastRec.status === 'loading' || pastRec.key !== pastKey ? `Looking up your games against ${pastOpp}…`
                          : pastRec.status === 'error' ? 'Your past results could not be read just now.'
                            : pastData && pastData.found && pastData.meetings > 0 ? `${pastData.wins}-${pastData.losses}${pastData.draws ? `, ${pastData.draws} drawn` : ''}${pastData.ties ? `, ${pastData.ties} tied` : ''} in ${pastData.meetings} game${pastData.meetings === 1 ? '' : 's'} against ${pastData.opponent}${pastGrade ? ` in ${pastGrade}` : ''}, from your club’s results. Drag the strip to move it.`
                              : `No past games against ${pastOpp}${pastGrade ? ` in ${pastGrade}` : ''} in your club’s results. The strip stays off the post until there are.`}
                  </p>
                </section>
              )
            })()}
            {PAST_ROUND_TEMPLATES.includes(templateId) && !IS_AFL && !isAssoc && (
              <section className="pb-card p-4" data-testid="past-meetings">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-1">Results beside each team</h2>
                <div className="flex flex-col gap-1.5 mb-2" role="radiogroup" aria-label="What the chips beside each team show">
                  {[
                    ['form', 'Recent form', 'Each team’s last five results in its grade, against anyone.'],
                    ['h2h', 'Head to head', 'Each team’s last five results against that opponent, in its grade only.'],
                    ['off', 'Off', 'No chips beside the teams.'],
                  ].map(([v, label, hint]) => (
                    <label key={v} className="flex items-start gap-2 text-[12px] text-pb-text">
                      <input type="radio" name="round-chips" value={v} className="mt-0.5" checked={roundChips === v} data-testid={`round-chips-${v}`} onChange={() => setRoundChips(v)} />
                      <span><span className="font-semibold">{label}</span> <span className="text-pb-dim">{hint}</span></span>
                    </label>
                  ))}
                </div>
                <p className="text-[11px] text-pb-dim leading-snug" data-testid="past-status">
                  {roundChips === 'off' ? 'Off: no chips on the rows.'
                    : !roundPastItems.length ? 'Pull the round in Data first.'
                      : !roundPastMap ? (roundPast.status === 'error' ? 'Those results could not be read just now.' : `Looking up results for ${roundPastItems.length} team${roundPastItems.length === 1 ? '' : 's'}…`)
                        : (() => {
                          const found = roundPastItems.filter((it) => roundPastMap[it.key]?.found && roundPastMap[it.key]?.meetings > 0).length
                          const what = roundChips === 'form' ? 'recent form' : 'past games against this week’s opponent'
                          return `Found ${what} for ${found} of ${roundPastItems.length} team${roundPastItems.length === 1 ? '' : 's'}, from your club’s results. Oldest on the left, latest on the right, with ${roundChips === 'form' ? 'FORM' : 'H2H'} in front so people know what they are looking at. Byes and washouts take no chip. A row with nothing shows nothing.`
                        })()}
                </p>
              </section>
            )}
            {PAST_TEMPLATES.includes(templateId) && !IS_AFL && !isAssoc && (
              <section className="pb-card p-4" data-testid="past-meetings">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-1">Past results against them</h2>
                <label className="flex items-center gap-2 text-[12px] text-pb-text mb-1.5">
                  <input type="checkbox" checked={pastOpts.on} data-testid="past-on" onChange={(e) => setPastOpts((o) => ({ ...o, on: e.target.checked }))} />
                  Show our record and last five results {templateId === 'DL22' ? 'under the ladder comparison' : 'on the post'}
                </label>
                <label className="flex items-center gap-2 text-[12px] text-pb-text mb-2">
                  <input type="checkbox" checked={pastOpts.gradeOnly} disabled={!pastOpts.on} data-testid="past-grade" onChange={(e) => setPastOpts((o) => ({ ...o, gradeOnly: e.target.checked }))} />
                  Only games in {pastGrade || (templateId === 'DL22' ? 'this team’s grade' : 'this grade (set it in Match Info)')}
                </label>
                <p className="text-[11px] text-pb-dim leading-snug" data-testid="past-status">
                  {!pastOpts.on ? 'Off: the post shows no past results.'
                    : !pastOpp.trim() ? (templateId === 'DL22' ? 'Pick the opponent from the ladder in Data.' : 'Type the opponent in Opponent to look up your games against them.')
                      : pastRec.status === 'loading' || pastRec.key !== pastKey ? `Looking up your games against ${pastOpp}…`
                        : pastRec.status === 'error' ? 'Your past results could not be read just now.'
                          : pastData && pastData.found && pastData.meetings > 0 ? `${pastData.wins}-${pastData.losses}${pastData.draws ? `, ${pastData.draws} drawn` : ''}${pastData.ties ? `, ${pastData.ties} tied` : ''} in ${pastData.meetings} game${pastData.meetings === 1 ? '' : 's'} against ${pastData.opponent}${pastGrade ? ` in ${pastGrade}` : ''}, from your club’s results. Shown on the post.`
                            : `No past games against ${pastOpp}${pastGrade ? ` in ${pastGrade}` : ''} in your club’s results${pastData?.reason === 'no past games' ? '' : ' (or the name fits more than one club: try the full club name)'}. Nothing is shown.`}
                </p>
              </section>
            )}

            {/* Squad Collage (DL9): which players stack on the poster, and their order */}
            {activeTab === 'lineup' && templateId === 'DL9' && (
              <section className="pb-card p-4" data-testid="collage-players">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-1">Squad Collage</h2>
                <p className="text-[11px] text-pb-faint mb-3">The first player takes the middle of the back row and the rest stack around them. Up to {COLLAGE_MAX} show; the layout rearranges itself for however many are ticked. Only players with a photo can go in (cut-outs look best).</p>
                {collagePlayers.length === 0 && <p className="text-[11px] text-pb-dim">Pick players in Players first. None of the picked players has a photo yet.</p>}
                <div className="flex flex-col gap-1.5">
                  {collagePlayers.map((p, i) => {
                    const id = String(p._id)
                    const on = !collage.off.includes(id)
                    const ids = collagePlayers.map((x) => String(x._id))
                    const move = (dir) => {
                      const j = i + dir
                      if (j < 0 || j >= ids.length) return
                      const next = ids.slice(); [next[i], next[j]] = [next[j], next[i]]
                      setCollage((c) => ({ ...c, order: next }))
                    }
                    const shownIdx = collagePlayers.filter((x) => !collage.off.includes(String(x._id))).findIndex((x) => String(x._id) === id)
                    return (
                      <div key={id} data-testid="collage-row" className="flex items-center gap-2 rounded border pb-hairline px-2 py-1.5">
                        <input type="checkbox" checked={on} data-testid="collage-on"
                          onChange={() => setCollage((c) => ({ ...c, off: on ? [...c.off, id] : c.off.filter((x) => x !== id) }))} />
                        <img src={heroSrcOf(p)} alt="" className="w-7 h-7 object-contain rounded bg-pb-surface2" />
                        <span className="flex-1 min-w-0 truncate text-[12px] text-pb-text">{[p.first, p.last].filter(Boolean).join(' ')}</span>
                        <span className="font-mono text-[9px] text-pb-faint w-14 text-right">{on && shownIdx >= 0 && shownIdx < COLLAGE_MAX ? (shownIdx === 0 ? 'FEATURED' : `#${shownIdx + 1}`) : on ? 'NOT SHOWN' : 'OFF'}</span>
                        <button title="Earlier" data-testid="collage-up" onClick={() => move(-1)} className="px-1.5 text-pb-faint hover:text-pb-text">↑</button>
                        <button title="Later" data-testid="collage-down" onClick={() => move(1)} className="px-1.5 text-pb-faint hover:text-pb-text">↓</button>
                      </div>
                    )
                  })}
                </div>
              </section>
            )}

            {/* Glass Card (RS7): the photo, where the scorecards sit, how dark the tint is */}
            {activeTab === 'result' && templateId === 'RS7' && (
              <section className="pb-card p-4" data-testid="glass-card-look">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-1">Glass Card</h2>
                <p className="text-[11px] text-pb-faint mb-3">Your photo fills the post. The scorecards sit on glass over a blurred, darkened part of it.</p>

                <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Background photo</label>
                <div className="flex flex-col gap-3 mb-4">
                  <label className="flex items-center gap-3 cursor-pointer group">
                    <span className="px-3 py-2 rounded border pb-hairline text-xs font-mono text-pb-faint group-hover:bg-pb-surface2 transition-colors">Choose File</span>
                    <span className="text-[11px] text-pb-faint truncate">{heroImage.blobUrl ? 'Photo selected' : 'No file chosen'}</span>
                    <input type="file" accept="image/png,image/webp,image/jpeg" onChange={handleHeroFile} className="sr-only" data-testid="glass-photo-input" />
                  </label>
                  {heroImage.blobUrl && (
                    <div className="flex items-start gap-3">
                      <img src={heroImage.blobUrl} alt="Background preview" className="w-16 h-16 object-cover rounded bg-pb-surface2" />
                      <div className="flex flex-col gap-2 flex-1">
                        <button onClick={() => setEditor({ key: 'hero', source: heroImage.blobUrl })}
                          className="text-xs font-mono text-pb-faint hover:text-pb-text text-left">✎ Edit (crop)</button>
                        <button onClick={() => { URL.revokeObjectURL(heroImage.blobUrl); setHeroImage({ blobUrl: null }); setGlassFocus(GLASS_FOCUS) }}
                          className="text-xs text-pb-faintest hover:text-red-400 font-mono text-left">Remove photo</button>
                      </div>
                    </div>
                  )}
                  {!heroImage.blobUrl && <p className="text-[11px] text-pb-faintest">Without a photo the card sits on your palette colour.</p>}
                  <HeroFocusControl src={heroImage.blobUrl || null} value={glassFocus} onChange={setGlassFocus} defaults={GLASS_FOCUS} aspect={W / H} />
                </div>

                <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Scorecard position</label>
                <div className="grid grid-cols-3 gap-2 mb-1" role="radiogroup" aria-label="Scorecard position">
                  {GLASS_POSITIONS.map((o) => {
                    const on = glassLook.position === o.key
                    const [v, h] = o.key.split('-')
                    const wide = h === 'center'
                    return (
                      <button key={o.key} role="radio" aria-checked={on} aria-label={o.label} data-testid={`glass-pos-${o.key}`}
                        onClick={() => changeGlassPosition(o.key)} title={o.label}
                        className={`relative h-14 rounded border transition-colors ${on ? '' : 'pb-hairline hover:bg-pb-surface2'}`}
                        style={on ? { borderColor: 'var(--pb-accent)' } : undefined}>
                        <span className="absolute rounded-sm" style={{
                          background: on ? 'var(--pb-accent)' : 'rgba(150,160,175,0.55)',
                          width: wide ? '76%' : '44%', height: '38%',
                          left: wide ? '12%' : h === 'left' ? '8%' : 'auto', right: h === 'right' ? '8%' : 'auto',
                          top: v === 'top' ? '10%' : 'auto', bottom: v === 'bottom' ? '10%' : 'auto',
                        }} />
                      </button>
                    )
                  })}
                </div>
                <p className="text-[11px] text-pb-faintest mb-4">{GLASS_POSITIONS.find((o) => o.key === glassLook.position)?.label}. Your sponsors and the BetterCricket logo take the free end of the photo.</p>

                <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Tint behind the card</label>
                <div className="flex items-center gap-3 mb-4">
                  <input type="range" min="0.1" max="0.9" step="0.05" value={glassLook.tint} data-testid="glass-tint"
                    onChange={(e) => patchGlassLook({ tint: Number(e.target.value) })} className="flex-1" />
                  <span className="font-mono text-[11px] text-pb-faint w-10 text-right">{Math.round(glassLook.tint * 100)}%</span>
                </div>

                <label className="block font-mono text-[10px] tracking-wide2 text-pb-faint uppercase mb-1">Players shown</label>
                <div className="grid grid-cols-2 gap-3">
                  {[{ k: 'perfUs', label: `${team.name || 'Our'} panel` }, { k: 'perfThem', label: `${oppData.name || 'Their'} panel` }].map(({ k, label }) => (
                    <div key={k}>
                      <span className="block text-[10px] text-pb-faintest mb-1 truncate">{label}</span>
                      <select value={glassLook[k]} data-testid={`glass-${k}`} onChange={(e) => patchGlassLook({ [k]: e.target.value })}
                        className="w-full bg-pb-surface2 border pb-hairline rounded px-2 py-1.5 text-sm text-pb-text">
                        <option value="bat">Top batters</option>
                        <option value="bowl">Top bowlers</option>
                      </select>
                    </div>
                  ))}
                </div>
              </section>
            )}

            {/* Fixtures roundup data */}
            {activeTab === 'fixtures' && (
              <section className="pb-card p-4">
                <div className="flex items-center justify-between mb-2">
                  <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">Fixtures</h2>
                  <div className="flex items-center gap-2">
                    <button onClick={() => setFixtures(rows => sortByGrade(rows))}
                      className="font-mono text-[9px] tracking-wide2 px-2 py-0.5 rounded border pb-hairline text-pb-faint hover:text-pb-text">↕ SORT BY GRADE</button>
                    <span className="font-mono text-[9px] text-pb-faintest">{fixtures.length} grades</span>
                  </div>
                </div>
                <p className="text-[11px] text-pb-faint mb-3">Round, date &amp; competition come from <strong>Match Info</strong> above. Drag a row by its ⋮⋮ handle, or use ▲▼.</p>
                <div className="flex flex-col gap-1.5 mb-3" data-testid="round-opts">
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input type="checkbox" checked={roundOpts.allVs} onChange={e => setRoundOpts(o => ({ ...o, allVs: e.target.checked }))} />
                    <span className="text-[11px] text-pb-dim font-mono">"vs" on every row (no "@" for away games)</span>
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input type="checkbox" checked={roundOpts.clubOnly} onChange={e => setRoundOpts(o => ({ ...o, clubOnly: e.target.checked }))} />
                    <span className="text-[11px] text-pb-dim font-mono">Show the club, not the grade team (Maddington Cricket Club)</span>
                  </label>
                </div>
                <div className="flex items-center gap-2 mb-3">
                  <span className="font-mono text-[9px] tracking-wide2 uppercase text-pb-faint">Pages</span>
                  <button onClick={() => patchRoundPages('fixtures', { count: roundPages.fixtures.count - 1 })} disabled={!!assocSlides || roundPages.fixtures.count <= 1}
                    className="w-6 h-6 rounded border pb-hairline font-mono text-xs text-pb-faint hover:text-pb-text disabled:opacity-30">−</button>
                  <span className="font-mono text-xs text-pb-text w-4 text-center">{assocSlides ? assocSlides.length : roundPages.fixtures.count}</span>
                  <button onClick={() => patchRoundPages('fixtures', { count: roundPages.fixtures.count + 1 })} disabled={!!assocSlides || roundPages.fixtures.count >= 6}
                    className="w-6 h-6 rounded border pb-hairline font-mono text-xs text-pb-faint hover:text-pb-text disabled:opacity-30">+</button>
                  <span className="text-pb-faintest text-[10px]">{assocSlides ? 'One slide per grade' : 'Rows spread evenly across pages'}</span>
                </div>
                <RoundImportBox hint="upcoming fixtures" rowsKey="fixtures" competition={isAssoc}
                  status={fxImport.status} dates={fxImport.dates} idx={fxImport.idx}
                  onPull={importFixtures} onFetchLink={importFixturesFromLink} notice={fxImport.notice}
                  onPick={(i) => { setFxImport(s => ({ ...s, idx: i })); applyFxDate(fxImport.dates[i], fxImport.season, fxOff) }}
                  off={fxOff} onToggleCat={toggleFxCat} />
                <div className="flex flex-col gap-2">
                  {fixtures.map((f, i) => {
                    const set = (patch) => setFixtures(rows => rows.map((r, j) => j === i ? { ...r, ...patch } : r))
                    return (
                      <div key={i} className="rounded border pb-hairline p-2 bg-pb-surface2 flex flex-col gap-1.5"
                        onDragOver={fxDrag.onDragOver(i)} onDrop={fxDrag.onDrop(i)}
                        style={fxDrag.overIdx === i ? { borderColor: 'var(--pb-accent)' } : undefined}>
                        <div className="grid gap-1.5 items-center" style={{ gridTemplateColumns: '12px 14px minmax(0,1fr) 58px 20px' }}>
                          <span draggable onDragStart={fxDrag.onDragStart(i)} onDragEnd={fxDrag.onDragEnd} title="Drag to reorder"
                            className="cursor-grab select-none font-mono text-[10px] leading-none text-pb-faintest hover:text-pb-text text-center">⋮⋮</span>
                          <RowReorder onUp={() => moveRow(setFixtures, i, -1)} onDown={() => moveRow(setFixtures, i, 1)} isFirst={i === 0} isLast={i === fixtures.length - 1} />
                          <input value={f.grade} onChange={e => set({ grade: e.target.value })} placeholder={IS_AFL ? 'Grade · SENIORS' : 'Grade · 1ST XI'}
                            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-sm text-pb-text font-mono placeholder:text-pb-faintest" />
                          <select value={f.ha} onChange={e => set({ ha: e.target.value })}
                            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-1 py-1 text-xs text-pb-text">
                            <option value="H">Home</option><option value="A">Away</option>
                          </select>
                          <button onClick={() => setFixtures(rows => rows.filter((_, j) => j !== i))}
                            title="Remove this row" aria-label="Remove this row" className="text-pb-faintest hover:text-red-400 text-xs">✕</button>
                        </div>
                        <div className="grid gap-1.5" style={{ gridTemplateColumns: 'minmax(0,1fr) 64px' }}>
                          <OppRowSearch value={f.opp} onType={v => set({ opp: v })} onPick={org => pickRowOpp('fx', i, org)} />
                          <input value={f.oppMono} onChange={e => set({ oppMono: e.target.value.toUpperCase().slice(0, 3) })} placeholder="SUB"
                            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-sm text-pb-text font-mono text-center placeholder:text-pb-faintest" />
                        </div>
                        <OppLogoChip logo={f.oppLogo} loading={f.oppLogoLoading} onClear={() => set({ oppLogo: null })} alt={f.oppLogoAlt} onUseAlt={() => set({ oppLogo: f.oppLogoAlt, oppLogoAlt: null })} />
                        <div className="grid grid-cols-2 gap-1.5">
                          <input value={f.time} onChange={e => set({ time: e.target.value })} placeholder="12:30 PM"
                            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-sm text-pb-text font-mono placeholder:text-pb-faintest" />
                          <input value={f.venue} onChange={e => set({ venue: e.target.value })} placeholder="Venue"
                            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-sm text-pb-text placeholder:text-pb-faintest" />
                        </div>
                      </div>
                    )
                  })}
                  <button onClick={() => setFixtures(rows => [...rows, { grade: '', opp: '', oppMono: '', ha: 'H', time: '', venue: '', oppLogo: null }])}
                    className="text-left text-xs text-pb-faint hover:text-pb-accent font-mono">+ Add fixture</button>
                </div>
              </section>
            )}

            {/* Results roundup data */}
            {activeTab === 'results' && (
              <section className="pb-card p-4">
                <div className="flex items-center justify-between mb-2">
                  <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">Results</h2>
                  <div className="flex items-center gap-2">
                    <button onClick={() => setResults(rows => sortByGrade(rows))}
                      className="font-mono text-[9px] tracking-wide2 px-2 py-0.5 rounded border pb-hairline text-pb-faint hover:text-pb-text">↕ SORT BY GRADE</button>
                    <span className="font-mono text-[9px] text-pb-faintest">{results.length} grades</span>
                  </div>
                </div>
                <p className="text-[11px] text-pb-faint mb-3">Round &amp; date come from <strong>Match Info</strong> above. W/L colour-codes the post. Drag a row by its ⋮⋮ handle, or use ▲▼.</p>
                <div className="flex flex-col gap-1.5 mb-3" data-testid="round-opts">
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input type="checkbox" checked={roundOpts.clubOnly} onChange={e => setRoundOpts(o => ({ ...o, clubOnly: e.target.checked }))} />
                    <span className="text-[11px] text-pb-dim font-mono">Show the club, not the grade team (Maddington Cricket Club)</span>
                  </label>
                </div>
                <div className="flex items-center gap-2 mb-3">
                  <span className="font-mono text-[9px] tracking-wide2 uppercase text-pb-faint">Pages</span>
                  <button onClick={() => patchRoundPages('results', { count: roundPages.results.count - 1 })} disabled={!!assocSlides || roundPages.results.count <= 1}
                    className="w-6 h-6 rounded border pb-hairline font-mono text-xs text-pb-faint hover:text-pb-text disabled:opacity-30">−</button>
                  <span className="font-mono text-xs text-pb-text w-4 text-center">{assocSlides ? assocSlides.length : roundPages.results.count}</span>
                  <button onClick={() => patchRoundPages('results', { count: roundPages.results.count + 1 })} disabled={!!assocSlides || roundPages.results.count >= 6}
                    className="w-6 h-6 rounded border pb-hairline font-mono text-xs text-pb-faint hover:text-pb-text disabled:opacity-30">+</button>
                  <span className="text-pb-faintest text-[10px]">{assocSlides ? 'One slide per grade' : 'Rows spread evenly across pages'}</span>
                </div>
                <RoundImportBox hint="recent results" rowsKey="results" competition={isAssoc} skipped={rrImport.skipped}
                  status={rrImport.status} dates={rrImport.dates} idx={rrImport.idx}
                  onPull={importResults} onFetchLink={importResultsFromLink} notice={rrImport.notice} inPlay={rrLive} onInPlay={IS_AFL ? undefined : changeRrLive}
                  onPick={(i) => { setRrImport(s => ({ ...s, idx: i })); applyRrDate(rrImport.dates[i], rrImport.season, rrOff) }}
                  off={rrOff} onToggleCat={toggleRrCat} />
                {tmpl.hasInnings && (
                  <p className="text-[11px] text-pb-faint mb-3" data-testid="rr8-hint">
                    Match Cards is built for your own photo: add one in <strong>Style</strong>, under Your backgrounds (the + tile). A game in play reads as the chase (NEED 188 TO WIN) once it knows who batted first. The pull fills that in, and you can set it on each row below. Tick <strong>Include games in progress</strong> to bring in games still going.
                  </p>
                )}
                {tmpl.hasLeaders && (
                  <div className="mb-3" data-testid="rr-perf-side">
                    <span className="block font-mono text-[9px] tracking-wide2 uppercase text-pb-faint mb-1">Players shown</span>
                    <div className="inline-flex rounded border pb-hairline overflow-hidden" role="radiogroup" aria-label="Whose players to show">
                      {[{ k: 'us', label: `Our club` }, { k: 'them', label: 'Opposition' }].map((o) => {
                        const on = rrPerfSide === o.k
                        return (
                          <button key={o.k} type="button" role="radio" aria-checked={on} data-testid={`rr-perf-${o.k}`}
                            onClick={() => setRrPerfSide(o.k)}
                            className={`px-3 py-1 text-xs font-mono ${on ? 'bg-pb-accent text-[var(--pb-on-accent)]' : 'text-pb-faint hover:text-pb-text'}`}>
                            {o.label}
                          </button>
                        )
                      })}
                    </div>
                    <p className="text-[11px] text-pb-faintest mt-1">Top scorers and wicket takers from {rrPerfSide === 'them' ? 'the opposition' : 'your club'} in each match.</p>
                  </div>
                )}
                <div className="flex flex-col gap-2">
                  {results.map((r, i) => {
                    const set = (patch) => setResults(rows => rows.map((x, j) => j === i ? { ...x, ...patch } : x))
                    return (
                      <div key={i} className="rounded border pb-hairline p-2 bg-pb-surface2 flex flex-col gap-1.5"
                        onDragOver={rrDrag.onDragOver(i)} onDrop={rrDrag.onDrop(i)}
                        style={rrDrag.overIdx === i ? { borderColor: 'var(--pb-accent)' } : undefined}>
                        <div className="grid gap-1.5 items-center" style={{ gridTemplateColumns: '12px 14px minmax(0,1fr) 72px 20px' }}>
                          <span draggable onDragStart={rrDrag.onDragStart(i)} onDragEnd={rrDrag.onDragEnd} title="Drag to reorder"
                            className="cursor-grab select-none font-mono text-[10px] leading-none text-pb-faintest hover:text-pb-text text-center">⋮⋮</span>
                          <RowReorder onUp={() => moveRow(setResults, i, -1)} onDown={() => moveRow(setResults, i, 1)} isFirst={i === 0} isLast={i === results.length - 1} />
                          <input value={r.grade} onChange={e => set({ grade: e.target.value })} placeholder={IS_AFL ? 'Grade · SENIORS' : 'Grade · 1ST XI'}
                            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-sm text-pb-text font-mono placeholder:text-pb-faintest" />
                          <select value={r.outcome} onChange={e => set({ outcome: e.target.value })}
                            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-1 py-1 text-xs text-pb-text">
                            <option value="W">Won</option><option value="L">Lost</option><option value="T">Tie/NR</option>
                            {r.outcome === 'LIVE' && <option value="LIVE">In progress</option>}
                          </select>
                          <button onClick={() => setResults(rows => rows.filter((_, j) => j !== i))}
                            title="Remove this row" aria-label="Remove this row" className="text-pb-faintest hover:text-red-400 text-xs">✕</button>
                        </div>
                        <div className="grid gap-1.5" style={{ gridTemplateColumns: 'minmax(0,1fr) 64px' }}>
                          <OppRowSearch value={r.opp} onType={v => set({ opp: v })} onPick={org => pickRowOpp('rr', i, org)} />
                          <input value={r.oppMono} onChange={e => set({ oppMono: e.target.value.toUpperCase().slice(0, 3) })} placeholder="SUB"
                            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-sm text-pb-text font-mono text-center placeholder:text-pb-faintest" />
                        </div>
                        <OppLogoChip logo={r.oppLogo} loading={r.oppLogoLoading} onClear={() => set({ oppLogo: null })} alt={r.oppLogoAlt} onUseAlt={() => set({ oppLogo: r.oppLogoAlt, oppLogoAlt: null })} />
                        <div className="grid gap-1.5" style={{ gridTemplateColumns: 'minmax(0,1fr) minmax(0,1fr) minmax(0,1.2fr)' }}>
                          <input value={r.us} onChange={e => set({ us: e.target.value })} placeholder="Us 6/188"
                            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-sm text-pb-text font-mono placeholder:text-pb-faintest" />
                          <input value={r.them} onChange={e => set({ them: e.target.value })} placeholder="Them 184"
                            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-sm text-pb-text font-mono placeholder:text-pb-faintest" />
                          <input value={r.margin} onChange={e => set({ margin: e.target.value })} placeholder="BY 4 WICKETS"
                            className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-sm text-pb-text font-mono placeholder:text-pb-faintest" />
                        </div>
                        {tmpl.hasInnings && (
                          <div className="grid gap-1.5 items-center" data-testid="rr-innings" style={{ gridTemplateColumns: 'minmax(0,1.4fr) minmax(0,1fr) minmax(0,1fr)' }}>
                            <select value={r.battedFirst || ''} onChange={e => set({ battedFirst: e.target.value || undefined })} aria-label="Who batted first"
                              className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-1 py-1 text-xs text-pb-text">
                              <option value="">Batted first: not set</option>
                              <option value="us">We batted first</option>
                              <option value="them">They batted first</option>
                            </select>
                            <input value={r.usOvers || ''} onChange={e => set({ usOvers: e.target.value })} placeholder="Our overs 40" aria-label="Our overs"
                              className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-xs text-pb-text font-mono placeholder:text-pb-faintest" />
                            <input value={r.themOvers || ''} onChange={e => set({ themOvers: e.target.value })} placeholder="Their overs 38.2" aria-label="Their overs"
                              className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-xs text-pb-text font-mono placeholder:text-pb-faintest" />
                          </div>
                        )}
                        {tmpl.hasLeaders && (
                          <div className="grid gap-2 pt-1 mt-0.5 border-t pb-hairline" style={{ gridTemplateColumns: 'minmax(0,1fr) minmax(0,1fr)' }}>
                            {[['bat', perfKeys(rrPerfSide).bat], ['bowl', perfKeys(rrPerfSide).bowl]].map(([kind, key]) => (
                              <div key={key} className="flex flex-col gap-1">
                                <span className="font-mono text-[9px] tracking-wide2 text-pb-faintest uppercase">{rrPerfSide === 'them' ? 'Their' : 'Our'} {kind === 'bat' ? 'top scorers' : 'top wickets'}</span>
                                {[0, 1].map((slot) => {
                                  const entry = (r[key] || [])[slot] || { name: '', line: '' }
                                  const setSlot = (patch) => setResults(rows => rows.map((x, j) => {
                                    if (j !== i) return x
                                    const arr = [{ ...(x[key]?.[0] || {}) }, { ...(x[key]?.[1] || {}) }]
                                    arr[slot] = { name: '', line: '', ...arr[slot], ...patch }
                                    return { ...x, [key]: arr }
                                  }))
                                  return (
                                    <div key={slot} className="grid gap-1" style={{ gridTemplateColumns: 'minmax(0,1fr) 76px' }}>
                                      <input value={entry.name || ''} onChange={e => setSlot({ name: e.target.value.toUpperCase() })}
                                        placeholder={kind === 'bat' ? 'J. BARENDSE' : 'A. ALLISON'}
                                        className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-xs text-pb-text font-mono placeholder:text-pb-faintest" />
                                      <input value={entry.line || ''} onChange={e => setSlot({ line: e.target.value })}
                                        placeholder={kind === 'bat' ? '64 (71)' : '4/29 (9.4)'}
                                        className="w-full min-w-0 bg-pb-surface border pb-hairline rounded px-2 py-1 text-xs text-pb-text font-mono placeholder:text-pb-faintest" />
                                    </div>
                                  )
                                })}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )
                  })}
                  <button onClick={() => setResults(rows => [...rows, { grade: '', opp: '', oppMono: '', us: '', them: '', outcome: 'W', margin: '', oppLogo: null }])}
                    className="text-left text-xs text-pb-faint hover:text-pb-accent font-mono">+ Add result</button>
                </div>
              </section>
            )}

            {/* Scorecard data */}
            {isScorecard && (
              <section className="pb-card p-4">
                <h2 className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase mb-3">Scorecard Data</h2>

                {/* PlayCricket URL import */}
                <div className="mb-4 p-3 rounded border pb-hairline bg-pb-surface2">
                  <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mb-2">Auto-fill from match link</p>
                  <div className="flex gap-2">
                    <input type="text" value={scUrlInput} onChange={e => { setScUrlInput(e.target.value); setScUrlStatus(null); setScPicks(null) }}
                      placeholder="Match link from play.cricket.com.au, or a match ID"
                      className="flex-1 bg-pb-surface border pb-hairline rounded px-2 py-1.5 text-xs text-pb-text font-mono"
                      onKeyDown={e => e.key === 'Enter' && handleScUrlImport()} />
                    <button onClick={handleScUrlImport} disabled={scUrlStatus === 'loading'}
                      className="px-3 py-1.5 rounded text-xs font-mono tracking-wide2 shrink-0 disabled:opacity-50"
                      style={{ background: 'var(--pb-accent)', color: 'var(--pb-bg)' }}>
                      {scUrlStatus === 'loading' ? 'Loading…' : 'Import'}
                    </button>
                  </div>
                  <p className="text-pb-faintest text-[10px] mt-1.5 leading-relaxed">{LINK_HELP}</p>
                  {scUrlStatus && scUrlStatus !== 'loading' && (
                    <p className={`font-mono text-[9px] mt-1.5 ${scUrlStatus === 'ok' ? 'text-green-400' : 'text-red-400'}`}>
                      {scUrlStatus === 'ok' ? '✓ Scorecard loaded' : `✗ ${scUrlStatus}`}
                    </p>
                  )}
                  <MatchPickList picks={scPicks} onPick={loadScorecardMatch} onDismiss={() => setScPicks(null)} />
                </div>

                {/* Layout: one wide post, or two square Instagram posts */}
                <div className="mb-4 p-3 rounded border pb-hairline bg-pb-surface2">
                  <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mb-2">Layout</p>
                  <div className="flex gap-0.5 p-[3px] rounded-lg bg-pb-surface border pb-hairline">
                    {[{ key: false, label: 'One wide post' }, { key: true, label: '2 Instagram squares' }].map((opt) => (
                      <button key={String(opt.key)}
                        onClick={() => { setScSplit(opt.key); setScSplitIdx(0) }}
                        className={`flex-1 py-1.5 rounded-md font-mono text-[9px] tracking-wide2 uppercase transition-colors ${
                          scSplit === opt.key ? 'bg-pb-surface2 text-pb-text' : 'text-pb-faint hover:text-pb-dim'
                        }`}>{opt.label}</button>
                    ))}
                  </div>
                  {scSplit && (
                    <p className="text-pb-faintest text-[10px] mt-2 leading-relaxed">One square per team — the side that batted first, then the side that chased. Downloads as 2 PNGs.</p>
                  )}
                </div>

                {/* The opposition's colours, for their page */}
                <div className="mb-4 p-3 rounded border pb-hairline bg-pb-surface2" data-testid="sc-opp-colours">
                  <p className="font-mono text-[9px] text-pb-faint uppercase tracking-wide2 mb-2">Opposition colours</p>
                  <label className="flex items-center gap-2 cursor-pointer mb-2">
                    <input type="checkbox" checked={scOppColours} onChange={e => setScOppColours(e.target.checked)} />
                    <span className="text-[11px] text-pb-dim font-mono">Their page in their colours (2 Instagram squares)</span>
                  </label>
                  <div className="flex items-center gap-2 flex-wrap">
                    <input type="color" value={/^#[0-9a-fA-F]{6}$/.test(scorecardMatch[scOppSide]?.color || '') ? scorecardMatch[scOppSide].color : '#cc1f2c'}
                      onChange={e => { patchScTeam(scOppSide, { color: e.target.value, headerInk: inkOn(e.target.value) }); setScCrestStatus(null) }}
                      className="w-9 h-8 rounded cursor-pointer border-0 bg-transparent p-0" aria-label="Opposition colour" />
                    <button type="button" disabled={scCrestStatus === 'reading'}
                      onClick={async () => {
                        setScCrestStatus('reading')
                        const c = await crestColour(scorecardMatch[scOppSide]?.logo)
                        if (c) { patchScTeam(scOppSide, { color: c, headerInk: inkOn(c) }); setScCrestStatus('ok') } else setScCrestStatus('none')
                      }}
                      className="px-2.5 py-1 rounded border pb-hairline text-[11px] font-mono text-pb-faint hover:text-pb-text disabled:opacity-50">Read it from their crest</button>
                    <span className="text-[10px] font-mono text-pb-faintest">
                      {scCrestStatus === 'reading' ? 'Reading…' : scCrestStatus === 'ok' ? 'Colour set from the crest' : scCrestStatus === 'none' ? 'Could not read that crest, pick a colour' : (scorecardMatch[scOppSide]?.name || 'Opposition')}
                    </span>
                  </div>
                  <p className="text-pb-faintest text-[10px] mt-2 leading-relaxed">Sets the opposition's colour for their team header and, with the box ticked, their whole square.</p>
                </div>

                {/* Meta fields */}
                <div className="grid grid-cols-2 gap-2 mb-3">
                  <Field label="Result"><TextInput value={scorecardMatch.meta.result} onChange={v => patchScMeta({ result: v })} placeholder="HOME WON BY 6 WICKETS" /></Field>
                  <Field label="Competition"><TextInput value={scorecardMatch.meta.competition} onChange={v => patchScMeta({ competition: v })} placeholder="PREMIER GRADE" /></Field>
                  <Field label="Round"><TextInput value={scorecardMatch.meta.round} onChange={v => patchScMeta({ round: v })} placeholder="ROUND 7" /></Field>
                  <Field label="Format"><TextInput value={scorecardMatch.meta.format} onChange={v => patchScMeta({ format: v })} placeholder="T20" /></Field>
                  <Field label="Overs"><TextInput value={String(scorecardMatch.meta.overs)} onChange={v => patchScMeta({ overs: Number(v) || 20 })} placeholder="20" /></Field>
                  <Field label="Date"><TextInput value={scorecardMatch.meta.date} onChange={v => patchScMeta({ date: v })} placeholder="SAT 1 JAN" /></Field>
                  <div className="col-span-2"><Field label="Venue"><TextInput value={scorecardMatch.meta.venue} onChange={v => patchScMeta({ venue: v })} placeholder="Home Ground" /></Field></div>
                  <div className="col-span-2"><Field label="Toss"><TextInput value={scorecardMatch.meta.toss} onChange={v => patchScMeta({ toss: v })} placeholder="HOME WON THE TOSS · ELECTED TO BAT" /></Field></div>
                  <div className="col-span-2"><Field label="Series"><TextInput value={scorecardMatch.meta.series} onChange={v => patchScMeta({ series: v })} placeholder="SEASON 2025/26" /></Field></div>
                  {(scPotm.players.length > 0 || scPotm.note) && (
                    <div className="col-span-2">
                      {scPotm.players.length > 0 ? (
                        <Field label="Player of the match">
                          <select value={scPotm.idx} onChange={e => pickScPotm(+e.target.value)}
                            className="w-full bg-pb-surface border pb-hairline rounded px-2 py-1.5 text-xs text-pb-text font-mono">
                            {scPotm.idx < 0 && <option value={-1}>Typed by hand</option>}
                            {scPotm.players.map((p, i) => <option key={i} value={i}>{potmPlayerLabel(p)}</option>)}
                          </select>
                        </Field>
                      ) : <p className="text-pb-faintest text-[10px] leading-relaxed">{scPotm.note}</p>}
                    </div>
                  )}
                  <Field label="MOTM First"><TextInput value={scorecardMatch.meta.motm.first} onChange={v => patchScMotm({ ...scorecardMatch.meta.motm, first: v })} placeholder="Player" /></Field>
                  <Field label="MOTM Last"><TextInput value={scorecardMatch.meta.motm.last} onChange={v => patchScMotm({ ...scorecardMatch.meta.motm, last: v })} placeholder="NAME" /></Field>
                  <div className="col-span-2"><Field label="MOTM Line"><TextInput value={scorecardMatch.meta.motm.line} onChange={v => patchScMotm({ ...scorecardMatch.meta.motm, line: v })} placeholder="87 (54) · 2/22" /></Field></div>
                  {/* The scorecards carry the sponsor grid like every other layout, so the
                      logos are picked in the Sponsors panel, any number of them. */}
                  <div className="col-span-2" data-testid="sc-sponsors-note">
                    <p className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2 mb-1">Sponsor logos</p>
                    <p className="text-[11px] leading-relaxed text-pb-faint">
                      Pick which sponsors go in the sponsor bar in the Sponsors panel.{' '}
                      <button type="button" onClick={() => setTool('sponsors')} className="underline hover:text-pb-text">Open Sponsors</button>
                    </p>
                  </div>
                </div>

                {/* Team panels */}
                {['home', 'away'].map(side => {
                  const t = scorecardMatch[side]
                  return (
                    <details key={side} className="mb-3 border pb-hairline rounded">
                      <summary className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase px-3 py-2 cursor-pointer hover:bg-pb-surface2">
                        {side === 'home' ? '1st Innings' : '2nd Innings'} — {t.name || side.toUpperCase()}
                      </summary>
                      <div className="px-3 pb-3 pt-2 flex flex-col gap-2">
                        <div className="relative">
                          <label className="block font-mono text-[9px] tracking-wide2 text-pb-faintest uppercase mb-1">Search Club</label>
                          <div ref={scTeamRefBySide[side]} className="relative">
                            <input value={scTeamSearch[side]} onChange={e => handleScTeamSearch(side, e.target.value)} placeholder="Type club name…"
                              className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-1.5 text-xs text-pb-text placeholder:text-pb-faintest" />
                            {scTeamSearching[side] && <span className="absolute right-2 top-1/2 -translate-y-1/2 font-mono text-[9px] text-pb-faintest animate-pulse">SEARCHING…</span>}
                          </div>
                          <Dropdown
                            anchorRef={scTeamRefBySide[side]}
                            open={scTeamResults[side].length > 0}
                            onClose={() => setScTeamResults(r => ({ ...r, [side]: [] }))}
                            maxHeight={192}
                            className="bg-pb-surface border pb-hairline rounded shadow-lg"
                          >
                            {scTeamResults[side].map((org, i) => (
                              <button key={org.id || i} onClick={() => selectScTeam(side, org)}
                                className="w-full text-left px-3 py-1.5 hover:bg-pb-surface2 flex items-center gap-2 border-b pb-hairline last:border-0">
                                {(org.logoURL || org.logo_url) && <img src={org.logoURL || org.logo_url} alt="" className="w-6 h-6 rounded object-contain bg-pb-surface2 shrink-0" />}
                                <span className="text-xs text-pb-text flex-1 truncate">{org.name}</span>
                                {org.shortName && <span className="font-mono text-[9px] text-pb-faintest">{org.shortName}</span>}
                              </button>
                            ))}
                          </Dropdown>
                        </div>
                        <div className="grid grid-cols-4 gap-2">
                          <div className="col-span-2"><Field label="Team Name"><TextInput value={t.name} onChange={v => patchScTeam(side, { name: v, monogram: v.split(' ').map(w => w[0]).join('').toUpperCase().slice(0, 3) })} placeholder="HOME TEAM" /></Field></div>
                          <Field label="Short"><TextInput value={t.short} onChange={v => patchScTeam(side, { short: v.toUpperCase().slice(0, 4), monogram: v.toUpperCase().slice(0, 3) })} placeholder="HOM" /></Field>
                          <Field label="Colour"><input type="color" value={t.color} onChange={e => patchScTeam(side, { color: e.target.value })} className="w-full h-[34px] rounded cursor-pointer border-0 bg-transparent p-0" /></Field>
                          <Field label="Header Ink"><input type="color" value={t.headerInk || '#0a0a0a'} onChange={e => patchScTeam(side, { headerInk: e.target.value })} className="w-full h-[34px] rounded cursor-pointer border-0 bg-transparent p-0" /></Field>
                          <Field label="Total"><TextInput value={t.total} onChange={v => patchScTeam(side, { total: v })} placeholder="182" /></Field>
                          <Field label="Wkts"><TextInput value={String(t.wickets)} onChange={v => patchScTeam(side, { wickets: Number(v) || 0 })} placeholder="7" /></Field>
                          <Field label="Overs"><TextInput value={t.overs} onChange={v => patchScTeam(side, { overs: v })} placeholder="20.0" /></Field>
                          <div className="col-span-4">
                            <Field label="Extras (b·lb·nb·wd·pr)">
                              <div className="grid grid-cols-5 gap-1">
                                {['b','lb','nb','wd','pr'].map(k => (
                                  <input key={k} type="number" min="0" value={t.extras[k] ?? 0} onChange={e => {
                                    const next = { ...t.extras, [k]: +e.target.value }
                                    next.total = (next.b || 0) + (next.lb || 0) + (next.nb || 0) + (next.wd || 0) + (next.pr || 0)
                                    patchScExtras(side, next)
                                  }} placeholder={k} className="bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-sm text-pb-text font-mono text-center" />
                                ))}
                              </div>
                            </Field>
                          </div>
                        </div>

                        <p className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2 mt-1">Batting</p>
                        <div className="flex flex-col gap-1 overflow-x-auto">
                          <div className="grid gap-1 font-mono text-[8px] text-pb-faintest px-1 min-w-[420px]" style={{ gridTemplateColumns: '14px 1fr 1fr 32px 32px 22px 22px 48px 60px 14px' }}>
                            <span>#</span><span>First</span><span>Last</span><span>Runs</span><span>Balls</span><span>4s</span><span>6s</span><span>Status</span><span>Dismissal</span><span></span>
                          </div>
                          {t.batting.map((p, i) => (
                            <div key={i} className="grid gap-1 items-center min-w-[420px]" style={{ gridTemplateColumns: '14px 1fr 1fr 32px 32px 22px 22px 48px 60px 14px' }}>
                              <span className="font-mono text-[9px] text-pb-faintest text-center">{p.num}</span>
                              <input value={p.first} onChange={e => updateBatRow(side, i, { first: e.target.value })} placeholder="First" className="bg-pb-surface2 border pb-hairline rounded px-1.5 py-0.5 text-xs text-pb-text" />
                              <input value={p.last} onChange={e => updateBatRow(side, i, { last: e.target.value })} placeholder="LAST" className="bg-pb-surface2 border pb-hairline rounded px-1.5 py-0.5 text-xs text-pb-text font-mono uppercase" />
                              <input type="number" min="0" value={p.r} onChange={e => updateBatRow(side, i, { r: +e.target.value })} className="bg-pb-surface2 border pb-hairline rounded px-1 py-0.5 text-xs text-pb-text font-mono text-center" disabled={p.didNotBat} />
                              <input type="number" min="0" value={p.b} onChange={e => updateBatRow(side, i, { b: +e.target.value })} className="bg-pb-surface2 border pb-hairline rounded px-1 py-0.5 text-xs text-pb-text font-mono text-center" disabled={p.didNotBat} />
                              <input type="number" min="0" value={p.fours} onChange={e => updateBatRow(side, i, { fours: +e.target.value })} className="bg-pb-surface2 border pb-hairline rounded px-1 py-0.5 text-xs text-pb-text font-mono text-center" disabled={p.didNotBat} />
                              <input type="number" min="0" value={p.sixes} onChange={e => updateBatRow(side, i, { sixes: +e.target.value })} className="bg-pb-surface2 border pb-hairline rounded px-1 py-0.5 text-xs text-pb-text font-mono text-center" disabled={p.didNotBat} />
                              <div className="flex gap-0.5">
                                <button onClick={() => updateBatRow(side, i, { notOut: !p.notOut, didNotBat: false })}
                                  className={`font-mono text-[8px] px-1 py-0.5 rounded border pb-hairline ${p.notOut ? '' : 'text-pb-faintest'}`}
                                  style={p.notOut ? { borderColor: 'var(--pb-accent)', color: 'var(--pb-accent)' } : {}}>NO</button>
                                <button onClick={() => updateBatRow(side, i, { didNotBat: !p.didNotBat, notOut: false })}
                                  className={`font-mono text-[8px] px-1 py-0.5 rounded border pb-hairline ${p.didNotBat ? '' : 'text-pb-faintest'}`}
                                  style={p.didNotBat ? { borderColor: 'var(--pb-accent)', color: 'var(--pb-accent)' } : {}}>DNB</button>
                              </div>
                              <input value={p.didNotBat || p.notOut ? '' : (p.out || '')}
                                onChange={e => updateBatRow(side, i, { out: e.target.value })}
                                placeholder={p.didNotBat ? '—' : p.notOut ? '—' : 'c Smith b J…'}
                                disabled={p.didNotBat || p.notOut}
                                className="bg-pb-surface2 border pb-hairline rounded px-1 py-0.5 text-[10px] text-pb-text disabled:opacity-30" />
                              <button onClick={() => {
                                const next = t.batting.filter((_, j) => j !== i).map((r, j) => ({ ...r, num: j + 1 }))
                                patchScTeam(side, { batting: next })
                              }} className="text-pb-faintest hover:text-red-400 text-[10px] leading-none text-center">✕</button>
                            </div>
                          ))}
                          <button onClick={() => patchScTeam(side, { batting: [...t.batting, DEFAULT_BATTING_ROW(t.batting.length + 1)] })}
                            className="text-xs text-pb-faint hover:text-pb-accent font-mono text-left">+ Add batter</button>
                        </div>

                        <p className="font-mono text-[9px] text-pb-faintest uppercase tracking-wide2 mt-2">Bowling</p>
                        <div className="flex flex-col gap-0.5 overflow-x-auto">
                          <div className="grid gap-1 font-mono text-[8px] text-pb-faintest px-1 min-w-[340px]" style={{ gridTemplateColumns: '1fr 1fr 36px 28px 36px 28px 16px' }}>
                            <span>First</span><span>Last</span><span>Ovrs</span><span>M</span><span>Runs</span><span>Wkts</span><span></span>
                          </div>
                          {t.bowling.map((p, i) => (
                            <div key={i} className="grid gap-1 items-center min-w-[340px]" style={{ gridTemplateColumns: '1fr 1fr 36px 28px 36px 28px 16px' }}>
                              <input value={p.first} onChange={e => updateBowlRow(side, i, { first: e.target.value })} placeholder="First" className="bg-pb-surface2 border pb-hairline rounded px-1.5 py-0.5 text-xs text-pb-text" />
                              <input value={p.last} onChange={e => updateBowlRow(side, i, { last: e.target.value })} placeholder="LAST" className="bg-pb-surface2 border pb-hairline rounded px-1.5 py-0.5 text-xs text-pb-text font-mono uppercase" />
                              <input type="number" min="0" step="0.1" value={p.o} onChange={e => updateBowlRow(side, i, { o: +e.target.value })} className="bg-pb-surface2 border pb-hairline rounded px-1 py-0.5 text-xs text-pb-text font-mono text-center" />
                              <input type="number" min="0" value={p.m} onChange={e => updateBowlRow(side, i, { m: +e.target.value })} className="bg-pb-surface2 border pb-hairline rounded px-1 py-0.5 text-xs text-pb-text font-mono text-center" />
                              <input type="number" min="0" value={p.r} onChange={e => updateBowlRow(side, i, { r: +e.target.value })} className="bg-pb-surface2 border pb-hairline rounded px-1 py-0.5 text-xs text-pb-text font-mono text-center" />
                              <input type="number" min="0" value={p.w} onChange={e => updateBowlRow(side, i, { w: +e.target.value })} className="bg-pb-surface2 border pb-hairline rounded px-1 py-0.5 text-xs text-pb-text font-mono text-center" />
                              <button onClick={() => patchScTeam(side, { bowling: t.bowling.filter((_, j) => j !== i) })}
                                className="text-pb-faintest hover:text-red-400 text-[10px] leading-none text-center">✕</button>
                            </div>
                          ))}
                          {t.bowling.length < 11 && (
                            <button onClick={() => patchScTeam(side, { bowling: [...t.bowling, DEFAULT_BOWLING_ROW(t.bowling.length)] })}
                              className="text-xs text-pb-faint hover:text-pb-accent font-mono text-left">+ Add bowler</button>
                          )}
                        </div>
                      </div>
                    </details>
                  )
                })}
              </section>
            )}

            {/* Events — club-event / announcement posters */}
            {activeTab === 'events' && (
              <section className="pb-card p-4">
                <EventPostEditor
                  event={event} setEvent={setEvent}
                  presetKey={eventPreset} onPickPreset={onPickPreset} setPresetKey={setEventPreset}
                  templateId={templateId} setTemplateId={setTemplateId}
                  motifKey={eventMotifKey} setMotifKey={setEventMotifKey}
                  bgImage={eventBg} setBgImage={setEventBg}
                  bgOpacity={eventBgOpacity} setBgOpacity={setEventBgOpacity}
                  savedEvents={savedTemplates.filter((t) => t.event?.facts && TEMPLATES.find((x) => x.id === t.templateId)?.kind === 'event')
                    .map((t) => ({ key: t.key, name: t.name, title: t.event.facts.title || '', layout: layoutLabel(t) }))}
                  motifIcon={eventMotifIcon} setMotifIcon={setEventMotifIcon}
                  eventList={eventList} setEventList={setEventList}
                  uploadPhoto={async (file) => (await api.uploadSocialMedia(file))?.url || null}
                  accent={activePalette.accent} dark={darkMode}
                  activeSavedKey={activeTemplate?.key}
                  onPickSaved={(key) => applyTemplate(savedTemplates.find((t) => t.key === key))}
                />
              </section>
            )}

            </>)}
          </div>
        )}
      />

      {/* Hidden full-size render for export — one node per page, from the
          shared postPages list so the download, the Club Room save and the
          Preview overlay are all the same artwork. */}
      <div style={{ position: 'absolute', left: '-9999px', top: 0, pointerEvents: 'none', zIndex: -1 }}>
        {postPages.map((p) => (
          <div key={p.key} ref={p.setRef} style={{ ...fontStyle, width: W, height: H, position: 'relative', overflow: 'hidden', background: canvasFill }}>
            {p.content}
          </div>
        ))}
      </div>

      <PostPreviewModal
        open={previewOpen} onClose={() => setPreviewOpen(false)}
        pages={postPages} width={W} height={H} fontStyle={fontStyle} fill={canvasFill}
        title={tmpl.name} sizeLabel={sizeApplies ? `${activeSize.label} · ${activeSize.sub}` : `${W} × ${H}`}
      />

      <ImageEditorModal
        open={!!editor}
        source={editor?.source}
        title={editor?.key === 'hero' ? 'Edit Hero Image' : editor?.key === 'blankimg' ? 'Edit Image' : editor?.key === 'libraryimg' ? 'Edit Library Image' : 'Edit Sponsor Logo'}
        aspect={null}
        outputType="image/png"
        outputName={editor?.key === 'hero' ? 'hero.png' : editor?.key === 'blankimg' ? 'image.png' : editor?.key === 'libraryimg' ? (editor?.assetName || 'image.png') : 'sponsor.png'}
        onCancel={() => setEditor(null)}
        onApply={async (file) => {
          const e = editor
          setEditor(null)
          if (!e) return
          if (e.key === 'hero') {
            if (heroImage.blobUrl) URL.revokeObjectURL(heroImage.blobUrl)
            setHeroImage({ blobUrl: URL.createObjectURL(file) }); setHeroFocus(DEFAULT_HERO_FOCUS)
          } else if (e.key === 'blankimg' && e.itemId) {
            record('Replace image')
            layer.update(e.itemId, { src: URL.createObjectURL(file) })
          } else if (e.key === 'libraryimg') {
            // Stored as its own asset (see editLibraryAsset) and applied
            // straight away, so the cut-out is both reusable and on the post.
            await uploadMedia([file], { use: true })
          }
        }}
      />
    </>
  )
}
