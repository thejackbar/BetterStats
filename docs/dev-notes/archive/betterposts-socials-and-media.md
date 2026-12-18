# Archive: betterposts-socials-and-media

Verbatim history moved out of `CLAUDE.md` on 2026-09-30. NOT loaded into context automatically.
Scope: BetterPosts editor, template layouts, club fonts and theming, instructional videos.
Read the distilled rules first: `docs/dev-notes/guides/betterposts-socials-and-media.md`. Open this file only when you need the full reasoning, measurements or history behind a rule, and search it (grep) rather than reading it whole.
Sections are in their original relative order. The `BEGIN`/`END` comments carry the line range in the untouched copy `CLAUDE.original-2026-09-30.md`.

<!-- BEGIN original CLAUDE.md L995-1085 -->
## A FIXED LAYOUT CANNOT RE-LAY ITSELF OUT AT 4:5 (v9.73.0, Sep 2026)

Seven questions off the live BetterPosts editor, three of them real gaps and
four of them things that exist and could not be found.

- **EVERY BUILT-IN TEMPLATE IS A HARDCODED `width: 1080, height: 1080` DIV OF
  ABSOLUTELY-POSITIONED CHILDREN**, so "make this 1080×1350" is not a layout
  question — there is no layout to re-run. What a template CAN do is sit inside
  the taller canvas: `social/postSizes.jsx` owns that one piece of maths, used
  by the live canvas, the mobile preview AND the off-screen export node.
  `fit` (whole, letterboxed) is the default because it never loses artwork;
  `fill` scales up and crops, and the panel says the edges go.
- **THE BLANK CANVAS IS THE EXCEPTION AND IT IS GENUINELY PORTRAIT.** Its blocks
  carry their own x/y, so there is nothing to place — `framed` is
  `!isBlankTab && (W !== nativeW || H !== nativeH)`, and `BlankCanvas` is handed
  the real width/height rather than falling back to its 1080 default.
- **THE SAME FORMULA WAS WRITTEN OUT THREE TIMES** — `handleExport`,
  `handleSaveToClubRoom` and the preview each recomputed `tmpl.w || 1080`. Both
  copies are gone; the two handlers close over the ONE `W`/`H`. A second copy of
  the canvas size is how a downloaded PNG comes out a different shape from the
  preview.
- **`postPages` IS THE ONE LIST OF WHAT THIS POST IS**, and the off-screen
  export nodes and the Preview overlay both map it. The four page shapes
  (blank carousel / derived roundup pages / the scorecard's two squares /
  a single post) used to be a four-branch ternary written out once for export
  and would have needed a second copy for the preview.
- **THE LETTERBOX BANDS ARE FILLED WITH THE CLUB'S OWN PRIMARY.** Left at the
  canvas well's `#080808` a fitted post reads as a broken export rather than a
  deliberate portrait one. Found by SCREENSHOTTING the real render, not by the
  geometry checks — which all passed on the black version.
- **A SCORECARD IS NOT OFFERED THE PICKER.** It is 1920×1080 and already has its
  own reframing control (the Instagram-squares split); two answers to one
  question is worse than one.
- **BACKGROUND REMOVAL EXISTED AND ONLY THREE UPLOAD PATHS REACHED IT.**
  `ImageEditorModal` has had an AI cut-out and a colour key since it was
  written, wired to the hero photo, sponsor logos and an image block's REPLACE.
  An image already on the post, and anything in the club library, had no way in
  — which is exactly where somebody who has just uploaded a white-backgrounded
  PNG is standing. Both now open the same editor; a library edit is stored as a
  NEW asset rather than overwriting, since the original may be on a post nobody
  has re-exported.
- **"SAVE TO CLUB ROOM" IS NOT "SAVE THIS DESIGN", AND `✓ SAVED` IS WHAT MADE
  THE TWO READ AS ONE THING.** It renders a PNG into the Club Room TV
  slideshow's media pool; SAVE AS TEMPLATE writes a `bs_social_templates`
  localStorage row that appears under Design → Your templates on that browser
  only. Both now say where the thing went, and the Club Room one links there.
- **A CONTROL THAT IS CORRECTLY ABSENT STILL HAS TO EXPLAIN ITSELF**, the call
  this file already records for a figure that is correctly zero. The Hero Image
  panel is gated on a seven-id list; on every other layout it simply was not
  there. It now names the layouts that have a hero slot, off the same list, so
  the two cannot drift.
- **"SEND THIS IMAGE BEHIND THAT HEADING" IS GENUINELY NOT POSSIBLE ON MOST
  LAYOUTS, and saying so beats a control that looks broken.** Only C1–C4
  decompose into blocks (`templateToBlocks`); everything else takes added blocks
  as an overlay ON TOP, and each template root paints its own opaque gradient,
  so a block behind one would be invisible anyway. The Layers panel says it and
  points at the two ways out (Custom Edit where it exists, else the blank
  canvas). **Extending `templateToBlocks` past four templates is the real fix
  and is a large piece of work — 40+ bespoke layouts, each hand-recreated.**
- **Driven in Chromium** (`frontend/verification/verify_post_designer_browser.mjs`,
  49 checks: the canvas AND the export node moving together, the frame measured
  off the real element at scale 1 / top 135 for fit and 1.25 / left −135 for
  fill, the blank canvas NOT framed, the bands' computed colour, a scorecard
  offered no picker, Preview opening with one page and with two, Escape closing
  it, the editor reachable from a library tile and from an image on the canvas,
  all four explanations, and no overflow at 390px) **with a control run**: 33 of
  the 49 fail against the previous commit, and the 16 that pass in both are
  don't-regress guards.
- **THE FRAME IS ADDRESSED BY `data-post-frame`, NOT BY "an element with a scale
  transform".** The loose selector matched a transform INSIDE a template, so on
  a build with no frame at all the check read the wrong element and reported
  `scale: 1.4` — a measurement of nothing. **And "the blank canvas is not
  letterboxed" is trivially true of a build that never frames anything**, so it
  is gated on the canvas really being 1080×1350 first.
- **A CONTROL RUN THAT CRASHES IS NOT A CONTROL RUN.** The suite anchors on the
  export button (which every build has) rather than on anything this change
  adds, and every new element is read through `textOf`/`seen`/`press`, which
  report absence instead of throwing.
- **THE CSS-`uppercase` TRAP, HIT AGAIN.** The preview header renders
  `2 pages` as `2 PAGES`, so a check written in the source's casing could never
  pass. And `getByText('Club library')` matched three elements — the panel meta,
  the drop-zone copy and the heading.
- **NOTICED, NOT BUILT**: there are no portrait-native template variants — the
  honest fix for a club that wants the full 4:5 filled edge to edge, and a
  design job per layout rather than a code one. Saved templates are still
  `localStorage`, so they do not follow a volunteer to another device (the
  design handoff proposes `social_post_template`; the media library and brand
  kit already went server-side). A multi-file drop into the club library still
  uploads as-is rather than opening the editor per file — deliberate, since ten
  modals for ten photos is worse than the Edit affordance on each tile.

<!-- END original CLAUDE.md L995-1085 -->
<!-- BEGIN original CLAUDE.md L1086-1200 -->
## Every template reflows, and a block can go BEHIND the layout (v9.74.0, Sep 2026)

The two things the v9.73.0 note above listed as NOT BUILT, asked for together:
make the layouts actually fit 4:5 and 9:16 rather than being letterboxed into
them, and let an added image go behind a template's own text.

- **"40+ BESPOKE LAYOUTS, EACH HAND-RECREATED" WAS WRONG, AND MEASURING IS WHAT
  SHOWED IT.** That estimate (this file's own, one release earlier) was about
  DECOMPOSING a template into blocks. Reflow is a far smaller job: **30 of the
  48 templates go through two shared shells** (`round-templates`' one `Post`
  serves 19, `event-templates`' one `FRAME` serves 11), **all three post sizes
  are 1080 WIDE** so the problem is purely vertical, and most layouts were
  already top/bottom-anchored or flex columns. Threading `width`/`height`
  through four files plus a handful of per-template fixes did the whole thing.
- **THE TRANSFORMATION IS `top: X, height: Y` → `top: X, bottom: 1080−X−Y`**,
  which is byte-identical at square by construction and simply gives the box
  the extra room on a taller canvas. That is why the square output needed no
  re-approval: it is the same arithmetic, not a re-design.
- **A STRUCTURAL BAND KEEPS ITS SHARE, IT DOES NOT KEEP ITS PIXELS.**
  `event-templates.share(canvasH, at1080)` — a photo band fixed at 680 is two
  thirds of a square and barely a third of a story, which reads as the design
  falling apart rather than as a taller post. Exact at 1080, so again the square
  is untouched. Six bands across the event posters.
- **A FIXED-HEIGHT CHILD IN A NOW-TALLER BOX IS THE TRAP, and the screenshots
  could not see it.** T7/C3/C1 stand a cut-out headshot on the panel floor and
  let it overflow the top — `height: 720` with the box bottom-anchored. Growing
  the box alone just grows the DEAD AIR above a photo that never followed it.
  Each is derived from the canvas now (`height - 360` / `- 320` / `- 260`),
  which evaluates to exactly the old literal at 1080. **Measured through the
  real editor: 720 / 990 / 1560, 760 / 1030 / 1600, 820 / 1090 / 1660.**
- **THE HARNESS WAS TESTING THE WRONG BRANCH FOR FOUR RUNS.** Its roster stubbed
  `photo_url: null`, so every hero layout rendered its CREST FALLBACK and the
  cut-out never appeared at all — the screenshots showed a crest and I read the
  empty space as a layout question. **A stub whose data misses a conditional is
  worse than no stub**: it produces confident, wrong pictures. Both the shoot
  harness and the suite give their players a photo now, with a route for it.
- **T1 AND T3 NEEDED NOTHING** — their images are `inset: 0; width: 100%;
  height: 100%; object-fit: cover`, which fills any box. Worth checking before
  assuming a photo is broken by a taller canvas; only the fixed-height cut-outs
  were.
- **FIT/FILL IS GONE, NOT HIDDEN.** With every layout native, `framed` is always
  false and the control could never be reached — a control that does nothing is
  worse than none, the call this file already makes for `ageFilterOptions`. The
  `PostFrame` / `tmpl.fixed` escape hatch stays for the scorecards, which keep
  their own 1920×1080 and are still offered no picker.
- **A BLOCK GOES BEHIND BY A FLAG, NOT BY DECOMPOSITION.** `templateToBlocks`
  reaches four templates and extending it would destroy each layout's own
  AutoFitText sizing, role chips and responsive squad logic. `useBlankLayer`'s
  `behind` flag answers the actual complaint — "I can't send the image to the
  back" — on all 48 with no per-template work.
- **ARRAY ORDER IS Z-ORDER, SO THE ARRAY IS PARTITIONED.** Behind-group first,
  front-group second; `setBehind` splices at `behindCount(next)`, which is the
  same index either way because the end of one group and the start of the other
  are the same slot. `moveBefore` carries the destination's own `behind` so a
  drag cannot break the partition.
- **THE LAYOUT STOPS PAINTING ITS OWN BACKGROUND, and only its own.**
  `.pb-template-seethrough { display: contents }` plus
  `> * { background: transparent !important }` — the SHORTHAND, which resets
  `background-image` too, since most of these roots paint a gradient rather
  than a colour. Scoped to the direct child on purpose: a blanket `*` would
  strip every intentional chip and accent bar inside the template, which is
  gutting the layout rather than revealing what is behind it.
- **A BLOCK UNDER THE TEMPLATE CANNOT BE CLICKED unless the template stops
  taking the pointer.** The see-through wrapper is `pointer-events: none`, the
  front overlay layer takes `passThrough`, and each block re-arms
  `pointer-events: auto` — otherwise sending an image back also makes it
  unselectable, which reads as having lost it.
- **Driven in Chromium** (`verify_post_designer_browser.mjs`, 64 checks: the
  canvas and the export node moving together, the layout measured at the FULL
  canvas rather than letterboxed, all three template families filling 4:5, the
  scorecard keeping 1920×1080 and no picker, the cut-out unchanged at 1080 and
  growing at story, a block starting over the layout and moving under it, the
  layout's background measured before AND after, and no overflow at 390px)
  **with a control run**: **17 of the 64 fail** against the previous commit,
  reporting `framed=true`, the Fit/Fill control still present, and
  `["layout","blocks"]` — the block over the layout, which is the reported
  complaint verbatim. The 47 that pass in both are don't-regress guards.
- **`backgroundColor` CANNOT SEE A GRADIENT, and that check was passing for the
  wrong reason.** These roots paint `background-image`, so a gradient-backed
  layout reads `rgba(0,0,0,0)` in BOTH states — "the layout stops painting over
  it" would have passed whether or not anything was suppressed. **Caught by
  adding the BEFORE measurement**, which is the general fix: a check that
  something turned off is worth little without a check that it was on.
- **AND THE PROBE HAD TO DESCEND THROUGH THE WRAPPER.** `display: contents`
  means the see-through div has no width and is not the template root, so
  addressing the layer's direct children found it and measured nothing —
  reported as `null`, which is the shape of a broken probe rather than a real
  failure. Read a `null` from a measurement as "my selector missed", not as
  "the feature is broken".
- **A CONTROL RUN'S DETAIL CAN BE TRUE FOR THE WRONG REASON.** The cut-out check
  fails on the control reporting `44` — the old build does not honour
  `?template=`, so it measured the default template, not T7. A genuine "not
  reachable on the old build" signal, but NOT evidence about the arithmetic;
  that came from the direct measurement above.
- **`?template=` WAS ACCEPTED BY THE START SCREEN AND READ BY NOTHING.** The
  editor skipped its "What are you posting?" screen for it and then opened the
  default template anyway — a real user-facing dead link, found because the
  harness needed it to reach one template per page load.
- **SERVE THE PRODUCTION BUILD, NOT THE DEV SERVER, FOR A LONG SHOOT.** HMR
  reloads on every src edit, and a running shoot then dies with "Failed to fetch
  dynamically imported module". `vite preview` on its own port is immune, and it
  took a 144-shot run from ~30s per shot to a few minutes. **Do not rebuild into
  `dist` while a run is reading it** — that voided one verification pass with
  404s on chunk hashes that no longer existed.
- **A PLAYWRIGHT SCRIPT MUST LIVE UNDER `frontend/`** or it cannot resolve
  `playwright`, and it needs the pinned `executablePath` the suites use.
  `Locator.screenshot()` takes no `clip` — only `Page.screenshot` does. And the
  contact sheet's `file://` thumbnails do not load from an `about:blank` page,
  so read the individual PNGs rather than trusting the sheet.
- **NOTICED, NOT BUILT**: still no portrait-NATIVE variants — a layout that
  reflows well is not the same as one designed for 4:5, and that is a design job
  per template. `templateToBlocks` still reaches four templates, so "edit this
  layout's own text as blocks" is unchanged. Saved templates are still
  `localStorage`.

<!-- END original CLAUDE.md L1086-1200 -->
<!-- BEGIN original CLAUDE.md L1201-1354 -->
## A portrait design per template, not a square one stretched (v9.75.0, Sep 2026)

The thing the note above lists as NOT BUILT, asked for in those words: *"yeh i
want a design per template done please."*

- **REFLOWING AND DESIGNING ARE DIFFERENT JOBS, and the first is what shipped
  last release.** v9.74.0 made all 48 layouts DRAW at 1080×1350 and 1080×1920 —
  boxes grow, nothing overlaps, nothing is letterboxed. It did not make one of
  them a portrait design: a fixture row is 45px of content sitting in a 200px
  slot, a 196px masthead becomes a tenth of a story, and a 150px sponsor strip
  becomes a hairline. That reads as a square with air pushed through it, which
  is the complaint reflow does not answer.
- **ALL THREE SIZES ARE 1080 WIDE, so a design per template is entirely a
  decision about where the extra HEIGHT goes** — which band grows, which type
  steps up, and what has to re-compose rather than stretch. There is no
  re-columning problem to solve.
- **`social/postAspect.js` IS THE VOCABULARY, and a template inventing its own
  breakpoint is what it exists to stop.** `aspectOf` names the shape;
  `pick(A, {square, portrait, story})` falls back square → portrait → story, so
  a template names only the shapes it redesigns for; `share(h, at1080)` keeps a
  band's SHARE; `grow(h, at1080, rate)` keeps its pixels and adds a fraction of
  the extra; `type(h, at1080)` steps type up without tracking the canvas.
- **EVERY PRIMITIVE IS EXACT AT 1080 BY CONSTRUCTION**: `share` is `h*n/1080`,
  `grow` adds `max(0, h − 1080) × rate`, and every `pick` multiplier at square is
  1. **That is necessary and it is nowhere near sufficient** — see the anchoring
  note below, which is what shooting all 48 squares on both builds and comparing
  byte for byte actually found.
- **A PRIMITIVE BEING EXACT SAYS NOTHING ABOUT THE LAYOUT AROUND IT, and 15 of
  the 48 squares moved before this was measured.** Every offending change was
  the same shape: a block the square top-anchored at its NATURAL height turned
  into a stretched box with its content centred or spread. Giving a 300px
  medallion a 420px box and centring it moves it down 60px; re-pinning a block
  from `top: 700` to `bottom: 240` only lands in the same place if its height
  happens to be exactly 140; `space-between` on a panel that now fills the
  column pushes its two halves apart; and `minHeight: 0` on a grid cell lets it
  shrink past its own content, which on EV2's already-overflowing square
  collapsed each cell to its label with the value gone. **`anchor(A, sq, tall)`
  in round-templates and a plain `A === 'square' ? … : …` elsewhere is the fix:
  the square keeps its original anchoring and only a taller canvas stretches.**
- **THE FINAL COUNT IS 44 OF 48 BYTE-IDENTICAL, and the four are named rather
  than rounded away.** T4 (40% of the post) and T9 (10%) changed because their
  squares were ALREADY broken — T4's thirteenth row landed on top of the footer
  and T9's billing ran 76px off the edge — so both are fixes and both are in the
  changelog as such. T5 (3.5% of pixels, no pixel differing by more than 55 of a
  possible 765) and C2 (0.8%, one glyph rasterising 1px taller) are sub-pixel:
  measured, nothing moved.
- **MEASURE THE CLAIM BEFORE YOU WRITE IT.** "Square posts are unchanged" went
  into the changelog on the strength of the arithmetic being exact, and was
  false for 15 templates at the time. The pixel comparison is cheap — one
  `SIZES=square` shoot per build and `cmp` — and it is the only thing that
  turns that sentence from a hope into a fact.
- **A MASTHEAD KEEPS ITS PIXELS AND A PHOTO BAND KEEPS ITS SHARE.** That is the
  whole reason `grow` and `share` are separate: `share` on a 150px footer
  balloons it to 267 on a story, and `grow` on a 680px photo band leaves it a
  third of the post. Use `grow` for chrome and `share` for structure.
- **`roundScale()` IS THE SAME DECISION MADE ONCE FOR NINETEEN TEMPLATES.** The
  roundup family is one shape — masthead, body of rows, sponsor strip — so it
  gets one design scale (`head()`, `foot`, `row`, `big`) and each template
  spends it. `sz(mult)` wraps it so a template still reads as the square sizes
  it was drawn at rather than a column of arithmetic.
- **ROW TYPE STEPS UP WITH THE SLOT IT SITS IN.** The single most visible half
  of this release: a body that absorbs the whole of the extra height gives its
  rows 200px each and then sets them at the size they were in a 60px row.
- **THE PANELS THAT STOPPED WHERE THE SQUARE ENDED NOW RUN TO THE FOOTER.** T4's
  batting order was document flow, so its rows kept their square height and left
  a dead strip; the root is a flex column and the rows share what is left. Same
  shape for T5, and for C4's two top-performer panels, which distribute batting
  and bowling with `space-between` instead of clumping at the top.
- **WHAT RE-COMPOSES RATHER THAN STRETCHING, and each is a real design decision
  rather than a multiplier**: T2 and C1's card grids go 4×3 → 3×4 on a story so
  the cards stay card-shaped instead of becoming letterboxes; T9's support act
  re-sets two names to a line instead of three, so the billing is five lines and
  each name is half as wide again; T1's squad list is set as ONE centred block
  rather than 13 names spread 130px apart.
- **CENTRED, NOT BOTTOM-ANCHORED, ON A STORY.** T1 first anchored its name block
  to the foot of the rail on the reasoning that a phone shows the bottom. That
  is backwards: a story's bottom couple of hundred pixels carry the app's own
  reply bar and its top the profile row, so anything anchored to either edge is
  the half that gets covered.
- **`space-evenly` WAS TRIED ON T9 AND IS WORSE.** Spreading three tiers down a
  story puts 350px between them and the billing reads as three unrelated lines.
  A gig poster's billing is a block; the extra height buys more LINES, not more
  air between the ones you have.
- **AutoFitText MEASURED AGAINST THE PARENT'S `clientWidth`, WHICH INCLUDES ITS
  PADDING.** So a node inside a padded parent was allowed to overflow by exactly
  that padding with nothing detecting it — T9's tiers sat in a `padding: 0 40px`
  box, measured 1076 against a parent `clientWidth` of 1080, and ran 76px off
  the poster at full size. It measures the tighter of the node's own box and the
  parent's now, so a node positioned wider than its parent is still caught. **A
  general bug in a shared primitive, not a T9 one** — the same line is in
  `round-templates`' own `AutoFit`.
- **THE BLAST RADIUS WAS MEASURED BEFORE THE FIX WENT IN.** Probing 12
  templates at square for `scrollWidth > clientWidth` found **zero** overflowing
  nodes, so the change can only ever shrink text that was already clipped and
  the square claim stays honest. A shared primitive is exactly where that
  measurement is worth taking.
- **Three real bugs found on the way, all shipped in v9.74.0's reflow**: EVT_Block
  put its colour band on `share()` and its panel on a hardcoded `top: 606`, so
  they overlapped by 152px at portrait and ~340 at story; T3's background was a
  hardcoded `<svg width="1080" height="1080">`, so the gradient stopped two
  thirds of the way down a story; and EV2's details grid needed its own
  `1fr` rows to reach the panel foot.
- **EV2's SQUARE HAS ALWAYS CLIPPED ITS OWN PANEL, and that is left alone.**
  The first cut gave the grid `flex: 1` at every size, which on the
  already-overflowing square hid the values entirely. Confirmed pre-existing,
  so the share behaviour is gated on `aspectOf(...) !== 'square'` and the square
  keeps its exact original fixed rows. Shrinking the square's own type to fix it
  is a different change from the one that was asked for.
- **Driven in Chromium** (`verify_post_designer_browser.mjs`, 78 checks — the 64
  from v9.74.0 plus a new section that measures the DESIGN rather than the
  geometry: a masthead keeping its share of the extra height, a sponsor strip
  still a strip, row type stepping up with its slot, a body still reaching the
  sponsor strip, EV2's band and panel meeting exactly at both sizes, T4's order
  reaching the footer, and every one of them asserted UNCHANGED at 1080)
  **with a control run**: all 6 of the new checks fail against the previous
  commit, reporting a masthead going 18.15% → 14.52% of the post, a sponsor
  strip 4.63% → 3.7%, row type frozen at `31px -> 31px`, and EV2's band bottom
  at 56.15% against a panel top of 44.89% — the overlap, in the control's own
  numbers.
- **Judged from 144 SCREENSHOTS of the real editor**, not from the checks. The
  geometry all passed on versions that read wrong: T1's story names clumped,
  T2's portrait grid with a 140px dead band, T3's XI stopping short of the
  credit rule, T9's billing running off the edge. A layout is a picture and
  only a picture settles it.
- **UNITS HAVE TO BE THE SAME ACROSS ONE RETURN OBJECT.** The measuring helper
  returned positions as percentages of the post and `font` already multiplied by
  1080, so the step-up check converted twice and read a genuine 31 → 35 as
  31 → 28: a design that had worked, reported as a failure. Every field is a
  plain percentage now and every check converts the same way.
- **A CHECK THAT ASSUMES THE FIXTURE IS NOT A CHECK.** T4's row selector wanted
  a container with more than two children; the suite seeds TWO players, so it
  found nothing and reported the design as unmeasurable. Keyed on the one
  flex-1 column in the layout instead.
- **`SIZES=square` on `shoot_templates.mjs`** shoots one size, which is what
  makes an all-48 square comparison against a control build practical.
- **`npx vite build | tail -2` REPORTS A FAILED BUILD AS A SUCCESS.** A build
  that fails ends in an esbuild stack trace, so the last two lines are
  `at Pipe.onStreamRead` rather than the error — and `vite preview` then serves
  the PREVIOUS `dist` quite happily, so the shoot runs, the screenshots come
  back, and every measurement is of code that never compiled. Cost a full round
  of "my fix had no effect". Grep for `built in|Build failed|ERROR` instead.
- **A `{/* comment */}` CANNOT GO INSIDE A `.map()` ARROW'S RETURN.** The arrow
  returns one expression, so a comment before the element is a second one. Put
  it above the `.map(` call. This is what failed the build above.
- **A `file://` PAGE CANNOT `getImageData` A `file://` IMAGE** — the canvas is
  tainted cross-origin, and from `about:blank` the image will not load at all
  (the trap this file already records for the contact sheet). Read the PNG in
  node and pass it in as a `data:` URL; that is same-origin and decodes fine.
- **NOTICED, NOT BUILT**: the scorecards (SC1-SC3) keep their own fixed
  1920×1080 and are still offered no size picker, so they are the three of the
  48 with no portrait design — they are a landscape document rather than a feed
  post. `templateToBlocks` still reaches four templates. Saved templates are
  still `localStorage`. EV2's square panel still clips at its own size.

<!-- END original CLAUDE.md L1201-1354 -->
<!-- BEGIN original CLAUDE.md L1355-1530 -->
## Every element of a layout is a layer (v9.76.0, Sep 2026)

Asked in two steps: *"what about moving elements on a template forward and back
within a design so you could upload an image and push it behind some text or in
front of some other text?"*, then, once the answer was that a block could only
go wholly behind or wholly in front of a layout: *"I want to be able to use
layers on all templates where each element except the background is a layer."*

- **THE ESTIMATE THAT SAID THIS WAS A BIG JOB WAS ABOUT THE WRONG MECHANISM, and
  the same mistake this file already records one release earlier.**
  `templateToBlocks` recreates a layout as freeform blocks with hand-placed
  x/y/fontSize, reaches four of the 48, and extending it would mean redrawing
  every layout AND throwing away each one's AutoFitText sizing, responsive squad
  logic and the v9.75.0 portrait designs. **A LAYOUT DOES NOT HAVE TO BE
  DECOMPOSED TO BE LAYERED.** Every template root is already a flat list of
  absolutely-positioned children, so each child is a discrete visual element
  that needed only an addressable z-index and a name. The template still renders
  itself; it just does so through a root that knows what its own children are.
- **THE UNTOUCHED PATH IS THE WHOLE REASON THIS IS SAFE UNDER ALL 48.** With no
  order, nothing hidden and no blocks — every export of a post nobody has
  reordered — `LayerRoot` returns the exact div the template rendered before:
  no cloning, no z-index, no stacking context. **Measured rather than asserted:
  all 48 layouts re-shot at square AND at portrait on both builds are
  byte-identical, 96 of 96 — re-shot against the exact build being shipped, not
  an earlier one.**
- **WIRING IS ONE LINE PER ROOT, and 19 of the 48 came free.** The roundup
  family's shared `Post` shell covers all 19; the 17 cricket roots, 11 event
  roots and the launch poster are a `<div style={{…}}>` → `<LayerRoot
  style={{…}}>` swap with the style untouched. `FRAME` in `event-templates` is a
  STYLE HELPER, not a component, which is why those eleven are individual.
- **IDENTITY IS STRUCTURAL, NEVER THE TEXT.** A layer named after its own words
  would lose its place in the stack the moment somebody edited those words, so
  the id is the element's type plus which one of that type it is
  (`t:div#2`). A `data-layer` attribute overrides it, which is what a
  CONDITIONALLY-RENDERED root child needs — `Children.toArray` drops a child
  that is not rendered, so everything after it shifts as it comes and goes.
- **THE NATURAL ORDER IS DOM ORDER *SORTED BY EXISTING z-index*, not DOM order.**
  T1's match-day badge carries `zIndex: 5` and has to keep painting over the
  hero photo that follows it in the markup. Read the markup alone and assigning
  fresh z-indexes silently re-stacks the layout.
- **THE BACKGROUND IS THE FLOOR, NOT A LAYER, which is what the ask actually
  said.** `isolation: isolate` on the root makes it its own stacking context, so
  a block at the bottom of the stack sits ON the club's colours rather than the
  layout being made see-through. That is a better answer than the mechanism it
  replaces: a non-full-bleed block sent behind used to blank the layout's
  background everywhere.
- **SO THE TWO-POSITION `behind` FLAG IS RETIRED, NOT HIDDEN** — the flag, the
  array partition that kept it coherent, `setBehind`, `reorder`'s `crossLayout`
  and the `pb-template-seethrough` CSS. A block's position in the stack is the
  whole answer, so a control that could only say in front or behind had nothing
  left to do: the call this file already makes for the Fit/Fill picker. An item
  saved before this still carrying `behind` is ignored.
- **BLOCKS RENDER AS RUNS, WHICH IS WHAT LET `BlankCanvas` STAY UNTOUCHED.**
  Consecutive blocks between two of the layout's own elements become one
  `BlankCanvas` with its own z-index. Splitting individual blocks out of it
  would have meant re-plumbing its pointer-drag machinery.
- **EVERY RUN IS `passThrough`.** Each one covers the whole canvas, so a run
  that took pointer events would swallow every click meant for a layer under it.
  Blocks re-arm `pointer-events: auto` themselves, which `BlankBlock` already
  did.
- **ONLY THE CANVAS REPORTS ITS LAYERS.** The same post renders several times
  over — the canvas, the off-screen export node, the Preview overlay, a page per
  carousel slide — and every one of them would otherwise register. A carousel
  whose pages hold different rows would then have them fighting over one list.
  `register` is passed only in the interactive context.
- **THE STACK IS A PREFERENCE OVER WHAT THE LAYOUT PAINTS, NOT A COPY OF IT.**
  `applyOrder` keeps the ids somebody has an opinion about and drops anything
  else back at its natural index, so a template re-rendering with one element
  more or less than last time cannot scramble the stack. Same call `sort_order`
  makes elsewhere.
- **EVERY PIECE OF THAT STATE CARRIES THE TEMPLATE IT BELONGS TO, and a mismatch
  is resolved during RENDER rather than by an effect.** Restoring a saved design
  sets the template and its stacking in one tick, so a clear-on-template-change
  effect lands second and wipes what was just restored. Found by writing it that
  way first.
- **A SAVED TEMPLATE KEEPS ITS STACKING.** Without it a design saved with a
  photo tucked behind the headline comes back with the photo on top, which is
  the whole thing somebody was saving.
- **`scale` IS LOCAL TO `renderCanvas`, SO IT IS AN ARGUMENT, NOT A CLOSURE.**
  The first cut reached for the outer name from inside the layer context and
  crashed with `ReferenceError: scale is not defined` — inside the template's
  own render, a long way from the line that caused it. The temporal-dead-zone
  trap this file already records for the Roster header, hit again.
- **`Icon` DRAWS AN EMPTY SVG FOR A NAME IT DOES NOT HOLD.** `ICON_PATHS[name]
  || null` means a missing glyph is invisible rather than an error — the old
  Layers panel had been asking for `image` and drawing nothing since it was
  written. `image`, `eye` and `eyeOff` are in the set now.
- **A COMPONENT CHILD ONLY TAKES A z-index IF IT SPREADS `style`.** Halftone and
  Stripes already did; `GrainSVG` did not, so a root-level grain would have kept
  painting in markup order while the panel said otherwise. Labels for these come
  from one `FRIENDLY` map keyed on the component name, which covers all 48 with
  no per-template naming.
- **A MINIFIED BUILD MANGLES `Component.name`, SO A MAP KEYED ON IT READS
  CORRECTLY ON THE DEV SERVER AND TURNS TO NOISE IN THE BUNDLE A CLUB USES.**
  `FRIENDLY` keyed on `fn.name` gave `Halftone texture` in dev and `R`, `ni`,
  `E` and `Ei` in the real bundle — a Layers panel of two-letter labels. Every
  primitive sets an explicit `displayName` (a string literal, which survives)
  and the map is keyed on that. **Found by sweeping every template's labels on a
  PRODUCTION build, not on the dev server** — nothing about this is visible
  before `vite build`, which is the general lesson: anything that reads a
  function's own name has to be measured on the shipped bundle.
- **AND ONE PRIMITIVE WAS MISSED IN THAT PASS**, so SC1-SC3 still read `Ni`
  until `ScSponsorFooter` got its own. The sweep is worth re-running on any
  change here: it prints every template's labels in one go, and a mangled name
  is obvious at a glance in a way one template opened by hand is not.
- **A LAYOUT'S OWN WRAPPER OFTEN HAS NO WORDS TO BE NAMED AFTER, so pointing at
  the row lights the element up instead.** Naming 300-odd children by hand was
  the wrong fix for ~35 rows reading `Element N` — the honest answer to "which
  one is Element 7" is to show it. Hover outlines it on the canvas and lifts it
  to the top for as long as the pointer is there. Editor only: `hover` is never
  passed to the export context, so it cannot reach a downloaded PNG.
- **`pkill -f` / `pgrep -f` MATCHES ITS OWN SHELL, hit FOUR times in one
  session (exit 144).** Splitting the pattern (`'shoot_temp''lates'`) only helps
  while the pattern appears nowhere else in your own command line — a command
  that kills a shoot AND then starts another one has the literal in its own
  argv, so it kills itself before reaching the second half. Even
  `pgrep -f chrome` matches the shell whose arguments contain the word.
  **Match the process NAME, not the command line**: read `/proc/*/comm`, or use
  `pkill -x`. And never put a kill in the same command as the thing it is
  clearing the way for.
- **A HUNG SHOOT IS THE PILED-UP-CHROMIUM TRAP, and the tell is CPU.** Three
  concurrent Chromium runs left the control shoot idle-waiting with 6 seconds of
  CPU and no write for eight minutes. Kill the browsers, then re-shoot only the
  templates that are missing rather than the whole set.
- **Driven in Chromium** (`verify_post_designer_browser.mjs`, 92 checks — the 78
  from v9.75.0 plus a section that measures the stack off the OFF-SCREEN EXPORT
  NODE rather than the canvas, since the canvas agreeing with itself says
  nothing about the downloaded PNG: a layout listing its own elements by name, a
  new block starting in front of everything, Send to back putting it under every
  one of them with the background still painting, ONE STEP FORWARD PUTTING IT
  BETWEEN TWO OF THE LAYOUT'S OWN ELEMENTS, hiding an element taking it off the
  exported post and putting it back, a real layout having element rows where the
  blank canvas has none, and a saved template driven through a real RELOAD in one
  context so the stack it comes back with can only have been read off the saved
  row) **with a control run**: 16 of the 92 fail against the previous commit,
  reporting its own empty layer list, every element at `z: 0`, `9 -> 9` where an
  element should have come off the post, and `sent=false` where Send to back does
  not exist. The 76 that pass in both are don't-regress guards or the structural
  displayName check, which reads the source rather than the build and so is the
  same either way.
- **COMPARING THE TWO PASS SETS IS HOW YOU FIND A CHECK THAT CANNOT FAIL.**
  `comm -12 <(grep ^PASS run.log|sort) <(grep ^PASS control.log|sort)` lists
  every check that passes in both; anything in there naming the new feature is
  either a don't-regress guard or a check passing for the wrong reason, and
  reading thirty lines settles which. It found three here: "the background still
  paints under a block sent to the back" (a build with no Send to back never
  moves the block, so the background is trivially still there) and both halves
  of "the blank canvas has no layout" (trivially true of a build that draws no
  layout rows anywhere). Each is asserted as a CONTRAST now — gated on the send
  having landed, and paired with the same read on a real layout. **Cheaper and
  more complete than re-reading the checks by hand**, and worth running on every
  suite that has a control.
- **THE SUITE TAKES ITS BASE URL AS `argv[2]`, NOT AS `BASE=`.** An env var is
  silently ignored and the run dies on `ERR_CONNECTION_REFUSED` against the
  hardcoded dev port — which reads as the server being down rather than as the
  argument being in the wrong place. `shoot_templates.mjs` beside it DOES take
  `BASE=`, which is what makes it easy to get wrong.
- **NOTICED, NOT BUILT**: a layout's own element can be reordered and hidden but
  not MOVED or retyped — that is still `templateToBlocks` territory, and still
  four templates. A `transform` offset per layer would make moving cheap without
  disturbing any layout's internal sizing, and is the obvious next step. The
  scorecards' square-split variant (SC1-SC3 rendered per side) is deliberately
  not a `LayerRoot`: two roots with colliding structural ids would apply one
  stack's order to the other. Saved templates are still `localStorage`.
- **AND FOUR EVENT POSTERS KEEP EVERYTHING INSIDE ONE FRAME**, so they report one
  or two layers rather than a stack — EV5 and EV8 draw a single inset panel and
  everything else lives inside it. Descending into that wrapper would make its
  grandchildren layers, and it is exactly the wrong move: the wrapper carries an
  `inset`, so a block rendered inside it would be offset by that much from where
  it was dropped. Naming the wrapper's own children is the fix, per template.
  **Until then the wrapper is named `Poster content` rather than left to read as
  a fragment of its own text**, and on those two the feature honestly degrades
  to the two positions it replaces: a block goes in front of the whole poster or
  behind it. That is what the row says, so nobody is hunting for a stack that is
  not there.

<!-- END original CLAUDE.md L1355-1530 -->
<!-- BEGIN original CLAUDE.md L8406-8464 -->
## A club font with no bold, and ink on a dark accent (migration 226, v9.14.0, Aug 2026)

Reported by Leeming Spartan: their uploaded font looked "too dark" as an H1 and
on the win rate / total runs figures, and the accent button's text was
unreadable. Both are one-line symptoms of two systemic gaps.

- **The bold was never real. It was SYNTHESISED.** Their file is Patua One,
  `usWeightClass 400`, no `fvar`, no italic - a single-weight slab serif. Asked
  for `font-weight: 700` the browser fakes one by smearing the outlines, which
  on an already-heavy face reads as mud. **A font FILE holds exactly one weight
  unless it is a variable font**, so this is the normal case for an upload, not
  an edge case. `services/fonts.describe_font` reads the file at upload time
  (sfnt directly, `.woff` per-table zlib, `.woff2` tag directory only since
  there is no brotli dependency - enough to spot an `fvar`) and stores
  `metrics` on the `font_config` role entry; `buildThemeCss` emits
  **`font-synthesis: none`** when any role cannot really bold. Safe page-wide:
  every app default and multi-weight preset carries a real bold, so nothing
  that COULD bold properly loses it. A file uploaded before this shipped has no
  `metrics` and is treated as single weight, which is right almost always and
  self-corrects on re-upload.
- **Five of our own presets have the same problem** (`oneWeight: true` on anton,
  bebas, archivo_black, abril, bungee). Either the family has no bold cut or
  index.html requests it with no weight axis. **Keep those flags in step with
  the Google Fonts `<link>`** - adding a family there without a weight range
  means adding the flag here.
- **`--pb-weight-display` / `-body` / `-mono`** are the per-role weight, set
  from Typography settings. Consumed through `.pb-heading` / `.pb-figure`
  (styles/theme.css), which is what `PageHeader`'s `<h1>` and `Kpi`'s figure use
  instead of `font-bold`. For everything else `buildWeightCss` emits
  `.font-display.font-bold {…}` style rules - **two classes, so they beat a
  Tailwind utility on specificity** and a club's choice wins over the ~590
  `font-bold`s written into components without editing any of them. Scoped to
  elements that opted into the club's display or mono font, so ordinary bold
  body text is untouched.
- **`--pb-on-accent` is the ONE answer for text on an accent fill** (default
  `#08110b` in theme.css, per-club in `buildThemeCss`). `onAccentInk` picks
  white or near-black by WCAG contrast, so the BetterStats green keeps its dark
  ink and navy/maroon/black get white. **Never hardcode a hex or `text-pb-bg`
  on a `var(--pb-accent)` fill again** - that is what made a navy club's primary
  button near-black on near-black. Swept across the public pages; the admin
  app still uses its own `ON_ACCENT` (`components/admin/ui.jsx`), which is
  correct there because that surface is BetterCricket amber, not club colour.
- **`organisations.public_header_logo`** (migration 226, mirrored in the
  lifespan) puts the crest beside the club name in `PageHeader`. Beside, not
  instead of: the page keeps a real `<h1>` for search and screen readers.
  Opt-in, so no existing club's public site changes on upgrade. **Read it off
  the `/clubs/{slug}` payload, not `/organisations/{id}`** - the Dashboard has
  both in scope and only the former carries it.
- **Deliberately not built**: an italic toggle. Patua One has no italic either,
  so it would hand back faux-slanted glyphs, the same class of problem. A club
  wanting a real bold or italic should upload that file for the role.
- **Verified against the club's real live site** (dev server with
  `VITE_PROXY_TARGET=https://betterat.cricket/api`, screenshotted in Chromium):
  `font-synthesis` computes to `none` on their H1, the Leaderboard button
  computes `rgb(255,255,255)` on their navy, an explicit weight choice moves the
  H1 to 400, and the crest sits beside the name at 1280px and 390px with no
  horizontal overflow. The parser was checked against their actual .ttf plus a
  known Bold file (reads 700) and a woff2 (table directory walks clean).

<!-- END original CLAUDE.md L8406-8464 -->
<!-- BEGIN original CLAUDE.md L10210-10378 -->
## Instructional videos, managed from the site (migration 280, v9.54.0, Aug 2026)

Asked for as a Blog-shaped section at `/videos` — thumbnail, intro text, watch
in a player or download — then, straight after, as something a Super Admin
runs themselves: upload, edit the title and text, replace the file, delete the
entry and its file, and drag the order.

- **THE SECOND ASK CHANGED THE ARCHITECTURE, NOT JUST THE UI.** The first cut
  was a checked-in `data/videos.js` plus `content/videos.py`, mirroring the
  blog's two-hand-kept-lists arrangement. A managed library cannot work that
  way, so both files are gone and `instructional_videos` is the record.
  `og_preview` and `seo` read the TABLE now — a video retitled or deleted by an
  admin moves its share card and its sitemap entry with it.
- **THE VIDEO IS A FILE ON THE MEDIA VOLUME, THE POSTER IS A COLUMN, and the
  split is the whole design.** A video is capped at 512MB against 4-20MB for
  every other binary in this app, and a bytea that size is re-dumped in full by
  every `pg_dump` even though the file never changes. A poster is ~100KB, so
  backing it up is free — and it is what makes a database restored onto a fresh
  box still draw a recognisable library (titles, descriptions, thumbnails) with
  only playback missing.
- **VIDEO FILES ARE DELIBERATELY OUTSIDE THE REGULAR BACKUP** (per direct
  instruction). `ops/backup/backup.sh` says so at the point where somebody
  would otherwise be tempted to add them. The consequence is accepted and
  handled rather than hidden: `file_present` rides on every payload, the page
  says a video is not on the server instead of drawing a dead player, the
  download link is withdrawn rather than left to 404, and a super admin gets a
  count of what needs re-uploading. `orphaned_files()` finds files no row
  points at, which is what a restore leaves behind.
- **AN EXPLICIT HOST PATH, NOT A DOCKER NAMED VOLUME.** `/mnt/media/bettercricket/internal/videos`
  sits under the root the backup agent already uses. A named volume can be
  orphaned by a compose project rename, which is exactly the June 2026 outage;
  a bind mount to a real path cannot. This is what the old "the /app/uploads
  volume isn't guaranteed persistent" comment was really about.
- **THE nginx HAND-OFF IS OPT-IN, AND THAT DEFAULT WAS BOUGHT THE HARD WAY.**
  Reported live: every video 404'd while `GET /public/videos` reported
  `file_present: true` and the poster served fine. The 404 body was nginx's,
  not the app's — so the backend HAD the file, set `X-Accel-Redirect`, and
  nginx then could not find it. **nginx is the process that opens the file, so
  the hand-off needs the directory mounted into the FRONTEND container as well
  as the backend**, and the second mount was missing. The app serves the bytes
  itself by default now (one mount, and it is the process that wrote the file);
  `video_accel_location` switches the hand-off on once both mounts are
  confirmed. Diagnosed by reading the response headers, not by guessing:
  `Server: openresty` with the app's own `cache-control` still attached is what
  says "the app answered and nginx failed the internal redirect".
- **A RESPONSE MUST NOT CARRY A WHOLE VIDEO, AND `Range: bytes=0-` ASKS IT
  TO.** That is what Chrome opens a video with, and the first cut honoured it
  literally: `_read_slice` for the full length, so a 96MB video was 96MB of
  memory per viewer. Every 206 is clamped to `CHUNK_BYTES` now; a short 206 is
  legal and the player just asks for the next part.
- **FastAPI DOES NOT ADD `HEAD` TO A GET ROUTE, THOUGH PLAIN STARLETTE DOES.**
  A `curl -sI` against the file endpoint came back `405 Method Not Allowed`,
  and that is not just a curl flag: players and download managers probe a file
  for `Content-Length` and `Accept-Ranges` before they start streaming, and
  uptime checks use HEAD by default. Both public file routes are
  `api_route(..., methods=["GET", "HEAD"])` now, and a HEAD answers with the
  WHOLE file's size and no body — never a range.
- **A DOWNLOAD WITH NO RANGE MUST BE THE WHOLE FILE.** The same first cut
  served the first 2MB as a 206 to a `?download=1` with no Range header, which
  hands `curl -O` a truncated file. It is a `FileResponse` now, which streams
  off disk rather than buffering. Both bugs are covered by checks that fail
  against the shipped code (6,291,456 bytes in one response, and a `Response`
  where a `FileResponse` belongs).
- **A FILENAME IS NEVER BUILT FROM ANYTHING A PERSON TYPED.** It is
  `<row uuid>.<ext>` from a fixed map, and `_SAFE_FILENAME` refuses anything
  else on the way back out, so a row edited by hand to say `../../etc/passwd`
  resolves to nothing. The uploaded name is kept in a column for the download
  header only.
- **`tempfile.mkstemp` WRITES 0600, AND `os.replace` KEEPS IT.** Every uploaded
  video landed readable by root alone, which breaks two real things: the host
  user cannot copy their own videos back off without sudo (they are outside the
  backup, so that is the recovery path), and nginx workers could not read them
  if the X-Accel hand-off were switched on. Chmodded to 0644 before the rename
  — these are public marketing files with nothing to protect. Found by reading
  a directory listing off the box, not from the code.
- **The upload streams to disk and is never read into memory.** `_check_size`
  seeks the SpooledTemporaryFile rather than calling `len()` on 512MB, and
  `store_upload` writes to a temp file in the same directory then `os.replace`s
  it, so a half-written file is never served. A failed insert deletes the file
  it just wrote — nothing would ever point at it or clean it up.
- **A NEW TOP-LEVEL ROUTE IS A CLUB SLUG UNTIL FOUR SEPARATE LISTS SAY
  OTHERWISE, and only one of them is in the backend.** `/videos` was being
  looked up as a club: `og_preview.RESERVED_ROOT_SEGMENTS`,
  `FaviconManager.RESERVED_ROOTS`, `SponsorFooter.RESERVED_ROOT_SEGMENTS` and
  `lib/marketingPaths.MARKETING_PATHS` each resolve a slug off the pathname
  with their own copy. Missing the last one also renders the club Navbar ON TOP
  of the page's own MarketingNav and drops the forced-dark marketing theme.
  **Found by watching the network, not by reading the routes** — the page
  rendered correctly while firing `/api/clubs/videos` on every visit.
- **THE SLUG IS DERIVED ONCE AND NEVER MOVES.** Retitling a video keeps its
  URL, because a link handed to a club in an email has to survive somebody
  fixing a typo in the heading. A duplicate title is suffixed (`-2`) rather
  than refusing the upload: a re-record of the same walkthrough is ordinary.
- **A FIELD LEFT OUT OF THE FORM IS LEFT ALONE.** `update_video` writes only
  what is PRESENT, so the title form cannot blank a description it never
  loaded and replacing the file cannot reset the text. The api.js helper omits
  a null rather than sending it empty, which is the half that makes it work.
- **THE THUMBNAIL IS CAPTURED IN THE BROWSER**, not on the server: the upload
  is drawn to a canvas at ~1.5s in and posted as a JPEG alongside the video.
  No ffmpeg dependency in the backend container, and the admin still gets to
  upload their own frame instead. Best-effort by design — a codec the browser
  cannot decode resolves to null and the video simply goes without one.
- **nginx caps `/api/` bodies at 20m**, which is right for a logo and useless
  for a screen recording. The cap is raised to 512m on a LONGER-PREFIX location
  for the upload route alone (`/api/club-admin/super/videos`), with
  `proxy_request_buffering off` so a large upload streams through instead of
  spooling to nginx's disk first. Raising it globally would widen every
  endpoint's surface for one route's benefit.
- **THE GATE IS THE SERVER, THE UI IS PRESENTATION.** Every write is
  `require_super_admin`; `useVideos.canManage` only decides what is DRAWN. The
  browser suite asserts both a signed-out visitor AND a signed-in `club_admin`
  see no add, edit, delete or reorder control anywhere.
- **A sixth top-level nav link overflowed the bar, and that was measured.**
  With five links the row is already 16px over its own box at 768px
  (pre-existing); a sixth took it to **91px** and introduced a new overflow at
  820px, which slides under the CTA rather than wrapping — the same trap the
  Selection-header note describes. `Videos` therefore carries a `wide` flag
  (`hidden lg:block`): in the row from 1024px, in the mobile menu below 768px,
  and in the footer always. Re-measured after: back to the 16px baseline
  exactly, 0 everywhere else.
- **`VIDEO_STORAGE_DIR` MUST BE SET BEFORE THE SERVICE MODULE IS IMPORTED**, not
  merely before it is called: the module imports `app.config.settings`, and
  pydantic-settings reads the environment once at instantiation. The first cut
  of the harness set it further down the file, which looked right and silently
  wrote eleven test videos into the real `/mnt/media` path. Same family as the
  Roster temporal-dead-zone note — position in the file is load-bearing.
- **Verified against a real Postgres** (`backend/verification/verify_instructional_videos.py`,
  119 checks through the shipped service and route bodies: the DDL applied three
  times to a populated table, the slug derived and then held still across a
  retitle, a duplicate title suffixed, a text edit not touching the file and a
  file replace not touching the text, every Range case incl. a suffix range and
  a start past the file, reorder renumbering from zero and skipping a foreign
  id without dropping anyone, delete taking the file with it, every path-
  traversal refusal, a replaced file removing the old one, a failed insert
  leaving nothing behind, the missing-file case reporting itself while its
  thumbnail still draws, orphan detection finding a hand-deleted row's file,
  every upload refusal, the share card built from the table and a deleted
  video's card ceasing to resolve, and the downgrade) and **driven in Chromium**
  (`verify_videos_browser.mjs`, 91: the exact params on the wire for a PATCH, a
  delete and a drag-reorder, a dismissed delete sending nothing, an upload with
  no file refused before any request, and the gate from three identities)
  **with a control run**: with `canManage` forced true, 10 fail on exactly the
  leakage they exist to catch.
- **Two checks passed against the broken code first and had to be tightened.**
  `Super admin` and the form's labels are CSS-`uppercase`, so `innerText`
  returns them uppercased and a check written in the source's casing could
  never fail. A check that cannot fail is not a check.
- **THE CALL TO ACTION FOLLOWS THE VIDEO'S MODULE (v9.54.1).** Reported off
  the Team Selection walkthrough: it ended by pitching BetterStats and linking
  `/features`, so a visitor who had just watched selection was sent to the
  wrong module's page. `lib/videoModule.js` maps the module to its heading,
  its marketing page and its button label; BetterStats keeps `/features` (the
  Core feature page, and what the button already pointed at) while the rest go
  to `/modules/{slug}`. A video filed under nothing, or under a label that
  matches nothing, gets the generic BetterCricket pitch — **never a guess at
  which module was meant**.
- **THE MODULE FIELD IS A PICKER, NOT A TEXT BOX, BECAUSE IT NOW DECIDES A
  DESTINATION.** While it was only a display label, free text was harmless;
  the moment it routes a viewer, a typo silently sends a module's audience
  somewhere else. Matching stays forgiving anyway (case and spacing ignored,
  so "Better Select" resolves) because the first four videos were typed by
  hand before the picker existed, and a value the picker does not know is kept
  as its own option rather than being silently reassigned.
- **Not built**: no draft/published state (an upload is atomic, so there is
  nothing to stage), no per-video "what this covers" list (one description is
  what an admin was asked to write), and no transcoding — an admin uploads
  something a browser can already play, and a `.mov` is refused with a sentence
  saying so rather than being stored and failing for every visitor later.

<!-- END original CLAUDE.md L10210-10378 -->

## Team of the Week (v9.102.0)

Asked for as "a Player of the Match that looks across every fixture in a round and uses the same scoring, with a team of any size from 11 down to 6 and up to 14".

- **One scorer, two posts.** `social_potm` was split: the fetch stays in it and the ranking moved to `_rank_our_side(db, org, raw)`, which takes an already-fetched scorecard. The team of the week calls the same function once per completed club match, so the points (1 a run, 20 a wicket, 2 a maiden, 8 an outfield catch, stumping or run out, 4 a keeper catch) cannot drift between the two. Each ranked player now also carries `guid`, the scorecard participant id, which is the pool key for a player with no club record.
- **Which matches are "the round".** With a pasted link it is `_reference_round`, the same rule the Results roundup uses (matches within 3 days of the anchor, plus the anchor grade's own round name). With no link it is the club's newest completed match-day plus games within 3 days before it. The discovery step of `social_results` was lifted out as `_recent_club_matches` so both agree on what "latest" means; the digest of the results output is identical before and after.
- **A player once.** A player who turned out in two grades appears once with the better of the two performances (with that game's grade and opponent), not the sum, which would hand the pick to whoever played most. The key is the club player id, else the scorecard participant id. Ties break on wickets, then runs, then name, so the order never depends on scorecard order.
- **Pool, not team.** The endpoint returns the top 30, ranked. The editor takes the first N (default 11) into `selectedPlayers`; the pool stays in state so the stepper can grow the team without another pull.
- **Layouts.** `TeamOfWeekGrid` (columns from the count: 6 is 3x2, 7 to 8 is 4x2, 9 is 3x3, 10 to 12 is 4x3, 13 to 14 is 5x3, last row centred) and `TeamOfWeekBoard` (row height is the body divided by the count; type, photo and number step with the row). Both use `LayerRoot`, `grow` for the masthead and footer and `pick` for the title, and reuse the roundups' `SponsorFooter` (now exported). Masthead and footer are plain functions returning a `div`, because a component child only takes a layer z-index if it spreads `style`.
- **Stat line.** Built on the client from the ranked player (`totwLine`): batting when there are runs, bowling when there are wickets, catches, stumpings and run outs when non-zero; a duck or wicketless spell only when nothing else happened. Editable per player in the panel.
- **Football.** The tab and both layouts are hidden in the football build (`AFL_HIDDEN_TABS`, `AFL_HIDDEN_TEMPLATES`); `/admin/social/totw` is cricket-only.
- **Verified** with `verify_social_totw.py` (real Postgres, shipped route body and services, Cricket Australia client stubbed to a hand-built round; 23 checks, control run on the previous commit fails exactly the two `exists` checks and the POTM and results digests match) and `verify_totw_browser.mjs` (production build, API stubbed, exact request on the wire, every size 6 to 14 on both layouts at square, portrait and story checked for count, containment and overlap).
- **Not built**: no formation or pitch view, no per-grade weighting (a 50 in 4th grade scores the same as a 50 in 1st, as it does for the player of the match), no caption text.
- **Two things the browser sweep caught that the first draft got wrong.** Growing the team scanned the ranking from the top, so a player taken off by hand came straight back on the next +; it now continues from a cursor (how far down the ranking the team has reached) that shrinking pulls back. And the body's bottom margin was an estimate that grew at its own rate, so on a story the last row of cards ran into the sponsor strip; it is now the strip's real height plus a gap. The containment check only tested the post bounds and could not see the strip until it was made to (`footTop`), and the first layout picker matched on a name that starts with the template id, so the Ranked Board was not being exercised at all until each pass asserted the layout had switched (`#01` on the sheet, `01` on the board).

## Older event templates open as themselves (v9.102.15)

Reported by Secret Harbour Dockers after v9.99.3 shipped: their saved Season Launch template came back as the Curry Night poster.

- **Cause.** v9.99.3 made new templates keep `event` (wording, preset, motif, photo). Templates saved before it hold only the layout, and the editor's own event state starts as `DEFAULT_EVENT` (Curry Night, motif `star`) and is not persisted. `applyTemplate` skipped the event block when `tpl.event` was absent, so an old EV7 template rendered the Season Launch layout over Curry Night wording, with the previous poster's motif and photo.
- **Fix.** When a template has no `event`, `applyTemplate` starts from the first `EVENT_PRESETS` entry whose `template` matches the layout (facts, preset, motif), clears the photo and resets its opacity. Non-event layouts match no preset and are untouched.
- **Not recoverable.** Wording an admin typed into a pre-v9.99.3 template was never stored anywhere server-side, so only the preset wording comes back. The club has to retype it once and press Update.
- **Verified.** Browser suite check 7j (production build, API stubbed): 130 passed on the fix; control run on the previous build fails exactly the one new check (title reads Curry Night).

## Split Poster lineup, DEBUT tags and the hero-row mark (v9.102.16)

Asked for from a club's own "Starting XI" story (South Perth, One Day Round 1): add it as a lineup template with every layer the same, then let socials identify a debutant (automatically if possible) and mark which listed player is the one in the picture.

- **T11 Split Poster** (`social/split-template.jsx`, `SplitPoster`). Pale left panel (bands, dot texture, contained full-length cut-out, shade into navy), dark XI panel, outlined XI under the STARTING wordmark, numbered rows with C/VC/WK and DEBUT chips, fixture and venue foot, sponsor logos (BetterCricket credit when the club has none). Twelve root children, each with a `data-layer` name. The photo is `contain`, never cropped, so T11 has no focal-point control (like T6/T7). Panel colour is `autoPanelColor(accent)` (accent mixed 55% to white) unless the editor's `splitPanel` is set. Hidden in the football build (the XI wordmark is cricket). Taller posts: photo and rows take the height (`share`, row pitch 46.5 / 60 / 80), the story moves type in from both edges for the app's profile row and reply bar.
- **Debut detection.** `GET /admin/social/debuts?player_ids=a,b&before=YYYY-MM-DD` (`services/social_debuts.py`, `require_module("socials")`). A player is a debut when they have no named appearance, batting line or bowling line in `v_effective_games` before the date (abandoned and cancelled games ignored) and no `v_effective_player_season_stats` row with matches in a season that started before the date's season. The current season's own summary is excluded on purpose: it already contains the match once it is synced, which would stop a lineup for a played game from ever showing a debut. Players are scoped by `players.organisation_id`. The reply is `{debuts, known, before}`; an id missing from `known` is left as it was. It is a suggestion: `sp.debut` is switched by hand with the DEBUT button on the row.
- **Editor.** `checkDebuts` runs after a BetterSelect or Play.Cricket lineup load (match day as `before`) and from FIND DEBUTS (today). Its `useState`/`useCallback` sit with the other state: placing them next to the loaders, below an early return, crashed the editor with React #310. DEBUT tag drawn by T1, T3, T10, T11 (`DEBUT_TEMPLATES`); other layouts keep the flag and the Players card names the ones that draw it.
- **Hero-row mark.** `markHero` (off by default) shades the row of `featuredOf(players, featuredId)` on T1, T3, T10, T11 via `heroRowMark` / `isHeroRow` in `cricket-templates.jsx`. T3's rows use the `padding` shorthand, so its mark passes `padY` and overrides the same property rather than adding a longhand beside it.
- **Verified.** `frontend/verification/verify_split_poster_browser.mjs` (production build, API stubbed, Google Fonts fetched with curl because the sandbox browser does not trust the proxy CA): 69 passed on the fix. Control run on the previous build fails the 37 checks that name the feature, and T1, T3 and T10 markup is byte for byte the previous build's with the tag and mark off. `backend/verification/verify_social_debuts.py` (real Postgres, the service's own SQL, effective views stood in by plain tables): 15 passed; a copy without the date, washout and season-year guards fails four.
- **Known rough edge, not changed.** A BetterSelect load puts the ISO date (`2026-10-03`) and a 24 hour time in `match.date` / `match.time`, so every lineup layout, Split Poster included, prints them that way. `fmtIsoDate` exists in `AdminSocialPost.jsx` if a club wants "SAT 3 OCT".

## Split Panels background and the grade as competition (v9.102.17)

Follow-up on v9.102.16: the Split Poster's pale panel asked for as an editable background, and the competition line showed the placeholder word instead of the grade.

- **`split-panels` variant** in `SocialBackgrounds.jsx` ('Clean & Minimal'): Secondary is the pale panel, Primary the dark rail and the foot shade, Paper the bands and dots. The shade uses Primary, not Ink: the editor's palette Ink is white, which made a white foot under white text. It draws in the shared 1080 design space like every variant, so on a taller post the split stays near the centre and the bands scale up.
- **T11 `background` prop** (the editor passes `bgStyle` when a background is active, else null). With any background its own bands, dot texture and shade step aside and the root is transparent; with `split-panels` the dark rail steps aside too, since the variant draws it. Layer ids are explicit `data-layer` names, so hiding some does not shift the others.
- **Competition.** Both lineup loaders now set `match.competition` to `fx.grade`. `matchData` fills an empty competition with the literal `COMPETITION`; T11 treats that literal as empty. Other layouts still print it when nothing was typed.
- **Verified.** `verify_split_poster_browser.mjs`: 76 passed (production build): grade pulls through, placeholder hidden, swatch present, layer hand-off for Split Panels, another background keeps the rail, clearing the background restores the panels.

## Final Score from the Games page (v9.105.3)

The Final Score tab (C4 and RS1 to RS6) could only be filled from a pasted play.cricket.com.au link, or a PlayHQ link that resolved to a short pick list. A club asked for the data to come from its public Games page (`/{slug}/games`) instead.

- **`components/admin/socialpost/ClubGamesPicker.jsx`.** Collapsed by default; nothing is fetched until it is opened. It reads `getOrgSeasons` then `getOrgResults(orgId, { seasonId })`, the same two calls `GamesPage` makes, so the list and the page cannot disagree. Newest season is the default; season and grade selects narrow it. `ABANDONED` and `CANCELLED` games are dropped (they have no score).
- **A pick calls `loadResultMatch(game.id)`.** `games.id` is the Cricket Australia match GUID, so it goes straight to `GET /admin/social/scorecard/{id}` and `applyResultScorecard`. It does not go through `match-lookup`. Mounted on the Get your data step and under the Match Result panel's link box.
- **Known gap, not changed.** `get_social_scorecard` reads Cricket Australia live. A manual game or a scorebook import is on the Games page but has no upstream card, so a pick returns "Scorecard not found". Fixing it means a DB fallback that adapts `games.get_scorecard` output to the `{meta, home, away}` social shape; not built.
- **Verified.** `frontend/verification/verify_final_score_games_browser.mjs` (production build, API stubbed): 15 passed. Control run on the previous build fails the 10 checks that name the picker and keeps the 5 unrelated ones.

## A sponsor slot in every layout, scorecard squares and scorecard POTM (v9.106.0)

Reported with five screenshots: the sponsor grid (v9.105.0) was placed in one generic bottom band and covered each layout's own content. Asked for: space made for it in every template, Final Score left-justified with the sponsor on the right, venue and season moved up, "FULL TIME" dropped, Fixtures with the club lockup cut to a logo, T11 as the lead lineup, and (second and third messages) scorecard squares that fill the post, a POTM picked like the other tabs, and no clipped scorecard rows.

- **One slot per layout** (`social/sponsorSlots.js`). Each layout file exports `SPONSOR_SLOTS` (`templateId -> (width, height, count) => { x, y, w, h, pad, gap, panel }`), the registry merges them, and the editor reads `sponsorSlotFor(templateId, w, h, count)` for the default grid, a re-patch while the grid is still `auto`, and "Use default sponsors". The layout calls the SAME function to leave the rectangle empty, so the space and the grid cannot drift apart. A layout with no entry falls back to `defaultSponsorGeometry`. Pad is 6 to 10 and the backing is `light` on almost all of them.
- **Where they went.** T1 under the hero, T2 left of the header under the venue line (where the user dragged it by hand), T3/T4/T5 in the footer, T6 to T9 above the footer strip, T10 in the torn strip, T11 under the XI on the dark panel, C1 to C3 in a taller credit footer, C4 in the result band, FX and RS in the header (club lockup reduced to the crest) or the ticket margin, RR and TW in a taller footer bar (RR3 under the title), EV1 to EV11 in a strip at the foot.
- **Retired.** `nativeSponsors` is now scorecards only. Fixtures, results and T11 no longer draw logos of their own: `SponsorFooter` in `round-templates.jsx` is a credit-only strip and T11 lost its `sponsors` prop. `scorecardMatch.meta.sponsors` still feeds the SC1 to SC3 footer.
- **Lineup default.** `LINEUP_DEFAULT` is `T11` (football keeps `T1`, it hides T11). Template ids did not change, so saved posts and templates still open.
- **Wording.** "FULL TIME" is "RESULT" on C4, RS1 to RS6 and the Custom Edit decomposition.
- **Scorecard squares.** The 1080 square was wrapped in the 1920x1080 `PostFrame` and scaled to 56% (`nativeSize` was false for scorecards). `nativeSize` is now true while the split is on.
- **Scorecard POTM.** `loadScorecardMatch` also calls `getSocialPotm`, puts the top ranked player in `meta.motm` (`scMotmOf`) and shows a select of the ranking; typing in the MOTM fields flips it to "Typed by hand". The server still returns a blank `meta.motm`.
- **Scorecard rows.** `_scRowFont(panelH, chrome, rows, rp, cap)` sizes SC1 and SC2 rows from the real panel height (SC1 800 wide and 880 square, SC2 760 and 850) instead of one budget baked for the wide post, which ran 69px (SC1) and 85px (SC2) past the panel with 12 batters and 6 bowlers.
- **Tooling.** `verification/shoot_sponsor_slots.mjs` (the real editor, stubbed sponsors with logos, `SPONSORS=1|2|3`, prints `OVERLAP` for any text or picture under the grid), `shoot_scorecards.mjs` (lists clipped text), `verify_scorecard_squares_potm_browser.mjs` (control run on the previous commit fails the scaled square and the three POTM checks), and `verify_post_sponsors_browser.mjs` updated (roundups carry one grid, scorecards none).
- **Verified.** All 47 templates at 3 sizes, 2 sponsors: 141 shots, a grid on each, 0 overlaps. Spot runs at 1 and 3 sponsors per family were also clean. Squares are NOT unchanged (space is carved out of most layouts), so `verify_post_designer_browser.mjs`'s "design measurements unchanged at 1080" checks will report the intended differences.
- **Not done.** Harness contact sheets render blank (a `file://` image from `about:blank`), read the PNGs directly. Story slots on a few footers sit at the very bottom, as their credit marks already did, not lifted clear of the app's reply bar. SC1 and SC2 team names overflow their box by 2 to 4px (descender room, not visibly clipped).

## Final Score result band (v9.106.1)

Follow-up on v9.106.0: the C4 band had the margin on one small line and a tiny MOTM chip, leaving space unused.

- **Band.** `C4_FinalScore` stacks the winner (max 26), `WIN <margin>` (max 54, accent) and a MOTM chip (initial, surname, figures). A tie shows `MATCH TIED` alone. `_c4Geom` band height is 164 / 176 / 196, and the slot follows it.
- **Props.** `AdminSocialPost` now passes `motmFirst`, `motmBat` and `motmBowl` to C4's `result` as well as `motmLast`.
- **Verified.** `verification/shoot_final_score.mjs` (real import through the stubbed editor) at all three sizes: no clipped band text. Story still has a tall empty gap between the batting and bowling groups in the performer panels (existing design, not changed).


## Match Day Card lineup, T12 (v9.106.32)

Asked for from a club's own graphic: a photo background under a colour wash, the XI on a solid panel with a bat, ball, bat and ball or bat and stumps beside each name, the fixture on the right, the club logo centred over the list, a white sponsor bar of one or eight logos, and a slash of colour in the top left and bottom right corners. The photo, wash, corner colour and logo had to be settable and saved as the club's default.

- **Layout.** `social/lineup-card-template.jsx` exports `LineupCard`, `lineupCardSponsorSlot`, `RoleIcon`, `LINEUP_CARD_DEFAULTS`, `SPONSOR_SLOTS = { T12 }`. Registered in `ALL_TEMPLATES` as `T12`, `TAB_MAP` lineup, `DEBUT_TEMPLATES`, and in `AFL_HIDDEN_TEMPLATES` (roles are cricket). Root children carry `data-layer`: Background photo, Colour wash, Sponsor bar, Corner top left, Corner bottom right, Club logo, Starting XI, Match details, Platform credit. The corner slashes come from a plain function `cornerSvg`, not a component, because `LayerRoot` reads `data-layer` off the child element's own props.
- **Role icons.** `roleIconKind(p)`: keeper (flag or role `WK`) wins, then `AR`, `BOWL`, else bat. The four are drawn as inline SVG (no image files), so they export at any size. They read the same `role`/`keeper` the Players card already sets.
- **Look is the club's default.** `lineupCard` state (`bgUrl`, `wash`, `washOpacity`, `corner`, `panel`, `logoUrl`, `logoScale`) rides in `socials_style.lineup_card`, in the same style snapshot as palette and background, so a new lineup opens with it. `lineup_card` is on `_SOCIALS_STYLE_KEYS` in `club_admin.py` (left off, the server strips it) and in `DEFAULT_STYLE_JSON` in the same key order as the snapshot. `localStorage` `bs_social_lineup_card` is the fallback for a user who cannot save settings. A background upload goes to the club's background library (`kind=background`), a logo to the Photos pool; both store the asset's `/api/images/social-media/{id}` URL. Empty wash, corner and panel mean "derive from the palette accent".
- **Logo shape.** The editor measures the logo (`new Image()`, effect on `lineupLogoSrc`) and passes `logoRatio`; the layout makes the box as wide as the list allows or as tall as the header allows, whichever the shape reaches first, then multiplies by `logoScale`. Measured in the editor and not in the layout so the canvas and the off-screen export node get the same number.
- **Sponsor bar.** Height follows the logo count (`sponsorBarH`: 150 for one, 175 for two to four, 235 for five to eight, none for zero). The editor passes `sponsorCount` from the post's own sponsors block (usable logos only). The slot function takes `count`, and `pickSponsors` re-seats a grid that is still where the layout put it (it leaves one somebody moved). With zero sponsors no bar is drawn. On a story the bar stays full-bleed and the logos sit 140px above the bottom edge, clear of the reply bar.
- **One name size.** All eleven names share a size worked out from the longest (`0.6 * chars + 2` against the room between the number and the icon rail). `AutoFitText` per row stays as a net only. Per-row fitting made `Hilton CARTWRIGHT` smaller than `Frazer HAY` on portrait and story.
- **Hooks trap hit.** A `useState` added next to the upload handlers sat below the `if (loading) return` and gave React #310 on open. New editor state goes with the other state near the top.
- **Verified.** `verification/verify_lineup_card_browser.mjs` (production build, API stubbed): 50 passed. It checks eleven rows, the five icon kinds, one and eight sponsors, none, a 6:1 and a 1:1 logo, wash and corner reaching the post, the upload request on the wire (`kind=background`), the saved `socials_style.lineup_card`, a reload applying it, portrait and story, and 390px. Control with the shared name size reverted fails exactly the two "one name size" checks (portrait and story). `shoot_sponsor_slots.mjs T12` at `SPONSORS=1` and `3`: 0 overlaps.
- **Not done.** The fixture is printed from `team.name` and `opponent.name` as the other lineups do, with `VS` (a club that writes "V's" cannot change it). The wash and corner have no gradient or pattern options. The card has no hero photo slot.


## Glass Card result layout, RS7 (v9.106.36)

Asked for from three club graphics: a match photo as the background, the two team scorecards on liquid glass over a blurred, black-tinted part of it, with the card placed top centre, bottom centre or in any of the four side corners, sponsor logo and BetterCricket logo on the photo.

- **Layout.** `social/result-glass-template.jsx` exports `ResultGlass`, `glassGeo`, `glassSponsorSlot`, `GLASS_POSITIONS`, `GLASS_DEFAULTS`, `GLASS_FOCUS`, `SPONSOR_SLOTS = { RS7 }`. Registered in `ALL_TEMPLATES` as `RS7` (`kind: 'singleresult'`, Final Score tab), `TAB_MAP`, and `AFL_HIDDEN_TEMPLATES`. Root children: Background photo, Blur and tint, Edge shade, Match header, Our scorecard, Their scorecard, Sponsor label, BetterCricket logo.
- **Glass is a blurred copy, not `backdrop-filter`.** modern-screenshot exports through an SVG foreignObject and does not paint backdrop-filter. Each pane holds a canvas-sized copy of the photo, offset so it shows what is behind it, with `filter: blur(26px)`; the tint region is a blurred copy under a gradient `mask-image` plus `rgba(0,0,0,tint)`. Centred cards fade with a linear mask, side cards with a radial one. A real PNG export was downloaded and read to confirm blur, mask and panes survive.
- **Photo is per post.** It is the editor's `heroImage` (same upload and crop modal as the hero slot), with its own framing state `glassFocus` (default centre, not the top of the lineup layouts). Position, tint and which performers each side shows (`glassLook`) live in `localStorage` `bs_social_result_glass`, not the club's saved style.
- **Sponsor slot follows the position.** `sponsorSlotFor` takes a fifth argument `opts`, handed to the layout's slot function as its fourth; the editor builds `slotOpts` for RS7. The slot is at the free end (bottom for a top card, top for a bottom card), on the card's side (right for a centred card), wider for more logos. `changeGlassPosition` re-seats a grid still in the old slot; one somebody moved stays. The "Proudly sponsored by" label is drawn only when `sponsorCount` > 0; `gridLogoCount` is shared with T12.
- **Names.** `topBatters` and `topBowlers` now carry `surname` (scorecard `last`) and bowlers carry `overs`; `mapPerf` hands `first`, `sn`, `o` to single results. `PerformerRow` clears `surname` when the name is typed over, so a hand edit shows what was typed. A hand-typed "J. BARENDSE" splits on its last word.
- **Fit traps.** `AutoFitText` re-measures only when its own props change, so a position change (new column widths) must arrive in `measureDeps` (`fitKey`); without it "MENS FIRST GRADE" clipped on side cards. Team names and player names each share one size, worked out from the longest.
- **Verified.** `verification/verify_result_glass_browser.mjs` (production build, API stubbed, `PHOTO=` a real JPEG): 226 passed. Six positions at three sizes check card half and side, no overlap, nothing outside the post, no clipped text, sponsor grid and logo clear of the card at the free end; none, one and four sponsors; a side yet to bat; performers per side; tint; grid following a move; settings kept across a reload; 390px. Control against the previous commit: 2 passed (page errors, 390px), 218 failed; several checks first passed vacuously with no card, so they now require the card to be drawn. `verify_lineup_card_browser.mjs` still 50 passed.
- **Not done.** Position, tint and performer choices are not saved to the club. The trophy and gold highlight (100 runs, 5 wickets) are fixed. No sponsor backing option beyond the Sponsors panel's own.

## Match Day Card follow-up: brand font, whole-bar backing, bigger credit (v9.106.35)

Feedback on the first release (screenshots from a club): the font did not change with Brand, the Sponsors Backing buttons drew a box inside the white bar instead of changing the bar, and the BetterCricket mark was too small.

- **Font.** `FONT` / `WEIGHT` are `var(--social-display-font)` and `var(--social-display-font-weight)`, the same variables the other layouts read; the first release hard-coded Hanken Grotesk. Per-row `AutoFitText` is gone from the names. `useSharedNameSize` measures every `[data-name]` at the cap (`rowH * 0.62`) and takes the largest size at which the widest fits, again when a web font finishes loading (`loadingdone`). Names and fixture lines therefore move with the face (Anton against Archivo Black).
- **Loop trap.** The number column's width first followed the fitted size, and the size is measured from the room beside that column, so the two chased each other (React #185 the moment a font was picked). The column is now `nameCap * 1.7`, fixed.
- **AutoFitText and font swaps.** It re-fits only on its own props, so a face change left the fixture lines clipped. The hook returns a `fontSig` (computed family plus font-load count) and the fixture lines take it as `measureDeps`.
- **Backing is the bar.** The slot returns `panel: 'light', layoutBacked: true`. `newBlankItem` keeps `layoutBacked`, `SponsorGridBlock` draws no backing of its own for such an item, and the editor passes the block's `panel` to the layout as `sponsorPanel`: light is white, dark is `rgba(8,10,14,0.9)`, none draws no bar (the photo shows). `pickSponsors` re-seats a grid with x, y, w, h only, so it no longer resets the chosen backing.
- **Credit.** `CreditMark` is 52px high (was 22), white on a dark or absent bar.
- **Verified.** `verify_lineup_card_browser.mjs`: 63 passed. Control on the v9.106.32 source fails the seven new checks (credit size, font variable, picking Anton, size follows the face, Dark bar, no box round the logos, None).


## Card layouts: Round Cover T13, Giant Type C5, Highlights Cover RS8 (v9.107.0)

Asked for from a club's own Figma handover (captains, team lists, milestone cards, a save the date and a round highlights cover). Built club-agnostic: the Scarborough look is just a green and gold palette. The source was three phone screenshots of the file plus an earlier hand-built Figma skill that records the spacing (the connector could not open the file: the signed-in account had a View seat, and the Figma MCP needs an edit seat). Treat the layouts as close matches to the screenshots and not as measured copies.

- **What maps to what.** Team-list grade cards already exist as T12 Match Day Card (role icons, captain chip, sponsor bar), so no change there. New: the round cover (T13), the captains and milestone card (C5, one layout for "FIRST XI", "100" and "5FA") and the highlights cover (RS8). The save the date poster is covered by the Events tab (EV1 to EV11).
- **Files.** `social/round-cover-template.jsx`, `giant-type-template.jsx`, `highlights-cover-template.jsx`, `card-kit.jsx` (corner line, hatch strip, glow disc, glass badge, `glowColor`, `niceName`). Registered in `ALL_TEMPLATES`, `TAB_MAP`, `AFL_HIDDEN_TEMPLATES`, `sponsorSlots.js`; T13 and C5 are in `HERO_SLOT_TEMPLATES`, T13 has a `HERO_CROP_ASPECT` entry (a rough 0.8 for the framing preview), and RS8 has its own photo panel (`highlights-cover-look`) and `highlightsFocus` state.
- **Giant Type depth.** The headline is drawn twice: filled in the accent behind the player and hollow (`-webkit-text-stroke`) in front. With a cut-out the type passes behind the head and comes back over it; with a plain photo the hollow copy still reads. The stats row splits `subheadline` on `·` or `|` only, so a sentence is never cut up.
- **Trap found while building.** The Kind, Headline and Subheadline fields were drawn only for `templateId === 'C1'`, so C5 opened with no way to type its own headline. The hero-mode switch had the same `['C1', 'C3']` list. Both now include C5.
- **Real export.** The three layouts were downloaded as PNGs (2160 by 2700 at the portrait size) and read: the masks, text stroke, hatched strip and quarter-turn word all survive modern-screenshot.
- **Verified.** `verify_card_layouts_browser.mjs` 147 passed against the new build, at square, portrait and story, 390px and the picker. Control on the v9.106.36 source: 105 fail. `verify_lineup_card_browser.mjs` 63 and `verify_result_glass_browser.mjs` 226 still pass. `verify_post_designer_browser.mjs` fails the same 8 checks on both builds (sponsor-slot reads in that older suite), so they are not from this change.
- **Not done.** Set mode (cover plus every grade in one go), and a saved club default for these looks. RS8 cannot say who batted first. Cap-presentation, captains-profile and the save the date designs from the club file were not rebuilt beyond what C5 and EV1 to EV11 already give.

## Club meeting requests: manual players, event drafts and lists, icon search, row and role fixes (v9.108.0)

Seven requests from one club meeting, built together.

- **Rows and roles.** `SelectedPlayerRow` is two lines (name and remove on top, position and C / VC / WK / DEBUT wrapping underneath) so the tags stay in the panel at 390px. The roster holds `player_role` as "All Rounder", "Batter", "Bowler", "Wicketkeeper", "Wicketkeeper-Batter" and `skill_positions` as `ALL`, `BAT`, `BWL`, `WKT`; the editor compared against `BAT/BOWL/AR/WK`, so every real value fell through to BAT (Ash North, and every bowler). `lib/playerAttributes.socialRole(player, fallback)` is now the one reader, used at the five places a roster record becomes a lineup slot (add, POTM, TOTW, BetterSelect load, Play-Cricket load).
- **Headline and Competition.** The probe `frontend/verification/probe_match_info_fields.mjs` renders every layout on the server with marker text. Result: Headline is drawn by T1, T2, T3, T5, T8, T9, T10, T11, T12, T13; Competition by every layout except T13 and C5. T2, T5, T8, T9 and T12 gained a headline (default text unchanged when it is empty); T2 and T7 gained the competition; FX5 and RR1 to RR7 gained it in their `// round · date` line via `kickParts` (the editor's literal `COMPETITION` placeholder is left out there). `HEADLINE_TEMPLATES` and `NO_COMPETITION_TEMPLATES` in `AdminSocialPost.jsx` drive the notes in Match Info.
- **Manual players.** `ManualPlayerForm.jsx`, `POST /club-admin/players/similar` (read-only, `services/similar_players.find_similar` on top of `import_ingest.match_players` and the short-form rule, own club only, privacy-hidden people never offered), `PlayerCreate.player_role` (validated, derives `skill_positions`). The check runs before anything is created; "that's them" makes no record and adds a photo only where the player had none. A failed check offers "add as new" rather than blocking. Hidden on the football build. Suite: `backend/verification/verify_social_manual_player.py` (19 checks, control 16 fail).
- **Event draft.** The event wording, preset, motif, custom icon, list and photo are written to `bs_social_event_draft` (500ms debounce). A blob photo goes to the club library once (the same `persistBlobUrl` cache templates use) so the draft holds a library address. `handleReset` clears it. Saved event templates (`event.facts` present) are listed under Start from an example; the save name defaults to the event title. Templates now also carry `event.list` and `event.motifIcon`; a template without them keeps the editor's own (absent means legacy, as rule 52).
- **Event lists.** `social/event-list-templates.jsx`: EL1 Agenda, EL2 Calendar, EL3 Icon Cards, registered in `EVENT_TEMPLATES` with `list: true`, `TAB_MAP` and `SPONSOR_SLOTS`. The editor holds raw items; `prepareEventList` (event-templates.jsx) hands the layouts dates, labels and a `visual` (a photo or an icon src). `MAX_LIST_ITEMS` is 8. Heading height is computed (`headingH`) and every body is sized from it: a guessed heading height put the Calendar subtitle under the month row and the Icon Cards credit over the last card, which no geometry check caught and a screenshot did.
- **Icon search.** `services/icon_library.py` (Iconify through our server): sets are licence-safe only (`SETS`: Noto, Fluent Emoji, Phosphor, Lucide, Tabler, Material Design Icons), searched through `GET /admin/social/icons/search`, fetched through `/icons/svg`, cached (search 1h, icon 24h, 600 entries), one request in flight, 40 searches and 150 icons a minute per club, SVGs with script, handlers, HTML or external references refused. Club words with no icon of their own (pumpkin, golf, curry) search their synonyms too. The picker (`IconSearch.jsx`) stores a data URI on the post, so exports never need the library and a template keeps it. Suite: `backend/verification/verify_icon_library.py` (37 checks, includes a live search).
- **Verified.** `frontend/verification/verify_posts_club_requests_browser.mjs` 108 passed; control on the v9.106.36 source: 53 fail (All Rounder and Bowler arrive as BAT, DEBUT outside the panel at desktop and 390px, no headline on T12, the event reloads as Curry Night, no list layouts), and the 37 that pass on both are the paired "unchanged" checks. `verify_lineup_card_browser.mjs` 63 pass. `verify_post_designer_browser.mjs` fails the same 8 checks on both builds. `shoot_sponsor_slots.mjs` EL1 to EL3 at 1 and 3 sponsors: 0 problems.
- **Not done.** Icons are not offered on the lineup or result layouts themselves (they go on as a block through Photos, Icons). A manual player has no cut-out tool in the form (the photo is stored as uploaded). Event list items cannot carry their own link or RSVP line. The icon library has no stop switch beyond the per-club ceiling.

## Manual player photos go through the cut-out editor (v9.108.1)

- `ManualPlayerForm` runs a chosen photo through `ImageEditorModal` (square crop, AI cut-out in the browser via `@imgly/background-removal`, PNG out as `player-photo.png`) before it is kept, the same as `PlayerProfilePanel`'s headshot row. "Edit / cut out" reopens it. Upload to `POST /club-admin/players/{id}/photo` happens only when the player is added, so the profile gets the edited PNG; for "that's them" it fills an empty photo only.
- Verified: `verify_posts_club_requests_browser.mjs` 112 passed (the upload on the wire is `player-photo.png`, image/png; the editor offers the cut-out button). Control on v9.108.0: the manual-player steps abort at the missing editor. The AI cut-out itself downloads its model in the browser and was not run in the sandbox; only that the editor opens, offers it and passes the result on is proved.


## Lineup posts list every player (v9.109.7)

- Reported: SHDCC Senior Men F Grade plays 12 a side. The Lineup source panel said "12 players loaded" (`loadLineupFromPlayCricket` keeps every player) but the Split Poster (T11) printed 11, because every lineup layout did `players.slice(0, 11)` and the registry capped `maxPlayers` at 11 for seven layouts.
- Fix: `LINEUP_MAX = 15` (exported from `cricket-templates.jsx`) is the one ceiling. No lineup layout cuts below it; rows size from `P.length`. T11 and T12 take the count in their geometry (`splitGeo`, `cardGeo`), and T11's sponsor slot reads it from `opts.players` (`slotOpts` in `AdminSocialPost`). T3 and T5 move the square onto the flexible rows past 11 players. T9's support act is balanced across lines and steps its type down. T2 and T8 add grid rows. T4, T6 and T10 step type down past their old limits. T7's roster band lists every other player.
- Same rule elsewhere: SC3 (Dashboard scorecard) shared a 590px row budget that ran past the card at 12 batters and 9 bowlers and clipped the last bowlers; budget is now 498 and the row padding follows the row height. FX3 and RR2 (2x3 roundup grids) did `rows.slice(0, 6)`; they now add rows.
- Verified in Chromium through the real editor (`shoot_templates.mjs` driven with 11, 12 and 15 players, three post sizes): all names present and inside the post for T1 to T12. At 11 players every layout is pixel-identical to the previous commit (T6 differs between two runs of the OLD build too, so it is render noise). Control on the previous commit at 12 players: T11 stops at 11 names. SC3 at 12 batters and 9 bowlers lost two bowlers before, shows all after. FX3 with 10 fixtures showed 6 before.


## Milestones post (v9.110.0)

- Feedback from a club after the webinar: a template for celebrating player milestones where the club ticks which ones to feature, instead of one graphic each time. Built as a new post type `milestones` (tab "Milestones", layouts `MS1` Milestone Cards and `MS2` Milestone Board, `kind: 'milestones'`, `maxPlayers: 0`), cricket only (`MS1`, `MS2` and the tab are in the AFL hidden sets).
- Data is the club's own milestone report, `GET /club-admin/milestones` (`achieved`), the same list as Admin > Milestones, so there is no new backend and no second definition of a milestone. `social/milestoneItems.js` holds the pure parts (key per player, type, value and grade; value and unit wording; window filter; newest first with undated last; default ticks). Undated rows (the grade games the report computes, and catch-up rungs) only appear under "All time".
- State in `AdminSocialPost`: `msImport` (the report), `msPicks` (keys in post order), `msWindow`, `msSearch`, `msOpts` (heading, show dates). The window only narrows the picker; a tick survives a change of window. First load ticks the newest in the window (up to `MILESTONE_MAX` = 12); a reload keeps ticks. The picker is `components/admin/socialpost/MilestonePicker.jsx` (module level, used by both the data step and the Content panel).
- Layouts are in `social/milestone-templates.jsx`, built on the team of the week frame (`bandFrame`, `bandFooter`, `PlayerFace`, `slotTW` are exported from `totw-templates.jsx`; the sponsor slot is the same). Cards pick columns from the count and shape (`milestoneColumns`); a card wider than tall puts the photo beside the text. A card too short to keep a lifted crest clear of the figures leaves the crest out. The board puts the first name on the surname's line when rows are tight (under 76px). Heading and round/date are typed values: no `ROUND 1` placeholder on a post that is not about a round.
- Not done: milestones are not saved with a "Save as template" row (a template keeps the layout, not the ticks), and the Set mode / carousel does not know the type.
- Verified: `frontend/verification/verify_milestones_browser.mjs` (production build, API stubbed; 42 checks: one report call, window and ticks, unticking removes exactly that player, ticking an older one adds it last, search, the 12 cap with a 13th disabled, heading and dates, every count 1 to 12 on both layouts at all three sizes with no overlap and clear of the sponsor strip, empty state, 390px). Screenshots read at square, portrait and story.

## A to Z by first name in lineups (v9.110.0)

- Feedback: team announcements could only follow batting order, or be dragged into place by hand. Two places now sort A to Z by first name: the BetterSelect team sheet (display only, see the BetterSelect archive) and the BetterSocials lineup Players list (`A TO Z BY FIRST NAME`, `data-testid="order-alpha"`). The post list sorts in place and remembers the previous order as ids (`alphaFrom`), so `BATTING ORDER` puts it back; anyone added or removed in between is handled (the restore orders whoever is listed by the saved order, new players last).
- `lib/nameFormat.sortByFirstName(items, nameOf)` is the one comparison: it reads the stored name through `canonicalPlayerName` and `splitDisplayName`, so "Last, First" and a free-text "First Last" both sort on the given name, surname breaks a tie, equal names keep their order.
- Verified: `frontend/verification/verify_alpha_order_browser.mjs` (20 checks; names chosen so a surname sort gives a different order).

## Milestones on the phone quick-post (v9.110.1)

- The phone quick-post (`MobileQuickPost`) had no way to choose milestones, so the post only ever used the default ticks. `MobileQuickPost` takes a new optional `extra {label, node}` step, drawn after the details; for the Milestones tab `AdminSocialPost` passes the layout switch, the show-dates box and the SAME `MilestonePicker` the full editor uses (so the ticks are one state, `msPicks`). Heading is the third detail field. Step numbers follow what is shown.
- `MilestonePicker` rows, tick boxes, window buttons and search are 44px or more below `md` (`max-md:` classes); the list is capped at 55vh on a phone.
- Verified: `verify_milestones_browser.mjs` section 5 at 390px (55 checks in all): picker present, report asked once, preview holds the ticked six, rows 44px or more, unticking takes that player off the preview, layout switch, heading, window, no horizontal overflow. Screenshot read.

## Fixtures and Results: category toggles, weekend pull (v9.113.2)

- Report (Secret Harbour): "Pull latest round" on Fixtures returned only the Saturday men's grades and no juniors. Nothing on the admin path filters juniors (`hidden_grade_ids` is public-viewer only). The cause was grouping: `social_fixtures` bucketed by exact date and `importFixtures` applies `dates[0]`, so a Sunday junior round sat in the second bucket behind the date `<select>`. The pasted-link path (`social_fixtures_for_reference`) already merged a ±3 day window, which is why a link showed everything.
- Backend (`services/social_rounds.py`): `_merge_weekend_days` folds match-days within `_WEEKEND_SPAN_DAYS` (2) of a cluster's first day into that bucket, fixtures only. Every fixtures and results row, default and link-anchored, now carries `categories` (list of `GRADE_CATEGORIES` keys) from `org_grade_category_sets` / `categories_for_name`, the same lookup the public Fixtures filter uses, so a "Girls Under 14" row is both junior and womens.
- Frontend (`AdminSocialPost.jsx`): `RoundImportBox` takes `off` and `onToggleCat` and draws an Include chip row (counts on the day shown, only categories the pull holds, a one-line note when only one exists). `filterByCats` keeps a row when any of its categories is on, and never hides a row with no `categories` (football, older payloads). `fxOff`/`rrOff` hold what is switched off; toggling re-fills from the day on screen, so hand edits to the rows are replaced, as with picking another date.
- Not done: results are still one bucket per match-day (`_RESULT_MAX_DATES`), so a Sunday junior result still sits behind the date dropdown there. Not run: a Chromium pass on the new chips (production build compiles; `_merge_weekend_days` checked on its own).

## Fixtures and Results: grades not yet synced, dropdown layout (v9.113.4)

- Report, same club, after v9.113.2: Include showed only Men's and Women's, every date a Saturday. Checked against the live CA feed (org `f6a9bf0e-...`, season `69609582-...`): `fixturesladders/organisations/{org}/teams` lists 16 current grades, 7 of them junior (Year 4 to Year 9, run by Metropolitan Junior Community Cricket), and `get_grades_fixtures` over those 16 returns 138 fixtures including Fri 16 / Sat 17 / Sun 18 Oct juniors with the club as the owning organisation. The pull returned none because it only reads grades already in our `grades` table, and a junior draw had been published after the last sync.
- Fix: `fixtures_source.current_grade_rows_with_live` unions the stored latest-season grades with any grade the club's current teams carry (one `get_teams` call per pull per latest-year season, never raises, falls back to stored). Live-only rows have `our_grade_id None`, so `org_grassroots_fixtures(..., discover_live=True)` is opt-in and used only by `social_fixtures` and `_recent_club_matches` (read-only). Categories for them come from the grade name suggestion.
- Layout: the match-day `<select>` in `RoundImportBox` is full width under the pull button.
- Verified: stub database holding only two stored grades against the live feed. Control `discover_live=False` gave 31 fixtures and no junior grades; `True` gave 138 fixtures, 7 junior grades, first date Fri 16 Oct, category `junior`. Not run: a browser pass, a real database.
- Open: why sync had not stored them (the sync seeds grades from `get_teams` on every run, so a recent draw or an old last sync). Sync Now on the club would also fix the stored side.

## Debut tags: this season's summary (v9.117.2)

- Report (Applecross 2nd XI, Round 2 Starting XI): two players tagged DEBUT had played before. `services/social_debuts.py` read only EARLIER seasons' summaries, so a player whose only games were this season's earlier rounds, with no scorecard synced yet (no appearance or innings row), had no history.
- Fix: this season's `v_effective_player_season_stats.matches` now counts when it is greater than the player's distinct non-washout games on or after the match date (appearances, batting, bowling). A synced match is not its own history; a lineup for a game still to be played has none, so every summary match is an earlier one. Trade-off: a game after the match date that has a summary but no scorecard is read as history, and the admin can flip the tag by hand.
- Not proven: the actual two players were not looked at (no production data from this session), so a different cause (a duplicate player record, history under another id) would still tag them.
- Verified: `backend/verification/verify_social_debuts.py` on a real Postgres with stub tables, 18 passed. Control run on the previous service fails exactly the three new checks (unsynced round this season, summary-only player, match still to be played) and passes the other 15. The real `v_effective_*` views are not exercised.

### Results posts listed the opposition's bowlers under our batters; Players shown switch (v9.120.5)
Reported by North Perth (support email, October 2026): "The results posts show our batters' stats alongside the opposition's bowlers, instead of our own bowling figures." Asked for: an option to show your club's players or the opposition's on a results post.

Cause. An innings' `batting` is the side that batted it and its `bowling` is the side that was fielding, so a side's own bowlers are in the innings the OTHER side batted. The scorecard builder knows this (`build_team` documents it and the scorecard layouts label a side's `bowling` as the other team's), and `social_rounds._rank_our_side` reads it correctly. Three readers did not:
- `social_rounds._result_row` (the round results behind Wrap + Leaders) read "our top wicket takers" from `our_inn["bowling"]`, the innings WE batted. Real North Perth 1st Grade Round 2: it listed Bassendean's N. Sachdeva 1/23 and M. Cogger 1/24 as ours; North Perth's were C. Prescott 3/22 and E. Petta 3/31.
- `AdminSocialPost.applyResultScorecard` (single result import, which feeds Final Score Classic, Broadcast, Versus Columns and the Glass Card) built `topBowlers.team` from `us.bowling`, and the player of the match's bowling figures from the winning side's own list.
- The Blank canvas scorecard block (`blank-template.jsx`) printed "Top bowl" under a team's total from that team's `bowling`.

Fix. Each reads the other side's list now. `_result_row` also returns `oppTopBat`/`oppTopBowl`, and RR7 takes a `perfSide` prop (`us` or `them`): the editor has a "Players shown: Our club / Opposition" switch, the post headings read "OPPOSITION TOP RUN SCORERS" and so on, and the row inputs edit whichever side is shown. A row from an older pull has no opposition lists and draws an empty column. The sample rows carry opposition lists so a fresh tab previews the switch. The Glass Card already had its own per-panel Top batters / Top bowlers choice and needed only the data fix.

Not done. The single-match layouts all show both sides, so they have no switch. A two-day match still lists the first innings only in the roundup (`inn_by_team` keeps the first innings per team). The row editor's narrow column clips its fixed-width inputs at some widths; that is older than this change.

Proof. `backend/verification/verify_result_performers.py` (11 checks, pure): the control (previous `social_rounds.py`) fails 6, with the opposition's bowlers under ours and no opposition keys. Run over a real North Perth scorecard it gave the figures above, before and after. `frontend/verification/verify_result_performers_browser.mjs` (24 checks, Chromium, API stubbed): Final Score's "Our Bowlers" holds our bowlers, and the switch changes the post, headings, editor labels and inputs, keeps an edit on the side it was made on, and works at 390px through FULL EDITOR. Control build fails 16 (Our Bowlers holds N. OPPBOWLONE and the rest; no switch). `verify_result_glass_browser.mjs` (224) still passes.


### Team of the Week: a period, Juniors and Seniors, a set make-up (v9.123.0)
Asked for by a club whose round runs Tuesday (under 17s) to Sunday (women's teams): (1) pick a date range so every match in it is considered, (2) a Junior and a Senior team of the week (Junior: U11s, U13s, U13 Girls, U15s, U15 Girls, U17s, U18 Girls; Senior: every men's and women's senior team), (3) choose the make-up like Fantasy (4 batters, 1 keeper, 3 all-rounders, 3 bowlers) or keep "best performers".

What changed.
- `GET /admin/social/totw` takes `date_from`, `date_to` and `scope` (`all`, `junior`, `senior`) beside `q`. A period beats a link; both days are required, end not before start, 31 days at most (`_parse_range`, answers `{kind: 'invalid', message}` like a bad link). The period path reads the CURRENT season's grades through `current_grade_rows_with_live` and `gr.get_grade_results(guid, since=date_from)`, filtered to `played_at <= date_to` and `fixture_involves_club`, capped at 80 matches. A past season still goes through a pasted link.
- Scope is decided per match from the grade's categories (`_category_lookup`, the same Manage Grades answer the roundup Include chips use): junior is `'junior' in categories` (so "Girls Under 15" is junior and women's, and lands on the Junior team), senior is everything else (men's, women's, masters, mixed). It is applied BEFORE `_pool_round`, so a player who played up is pooled among the matches in scope. The response carries `scope`, `scopeMatches` (`{junior, senior}` match counts taken before the scope is applied, so an empty Junior team can say whether a junior match was played) and a period label like `TUE 13 TO SUN 18 OCT` (no dash).
- Every pooled player carries `kind` (`WK`, `AR`, `BAT`, `BOWL`) and `categories`. `kind` is added in `social_totw`, not `_rank_our_side`, so the player of the match payload is untouched (digest identical against the previous commit). Keeper: the scorecard lists the participant with a "Wicket Keeper" role (`teams[].players[].roles`), or a keeper catch or stumping on the card. All-rounder: 20 or more runs and at least one wicket. Otherwise bowler when wicket and maiden points beat runs, else batter (a fielder with only catches reads as a batter).
- `social/totwMakeup.js` (pure) fills the seats from the ranked pool: WK, AR, BAT, BOWL in that order (scarce seats first), then "best of the rest". A seat the pool cannot fill is backfilled with the next best player and reported (`short`, `shortfallText`), never refused. `FANTASY_MAKEUP` is 4/1/3/3. Size is the sum of the seats, 6 to 14.
- Editor: `TotwControls` (Teams switch, import box with the period and link, best performers or make-up) is the one panel in the Data step. Changing Teams re-pulls the same round (`totwImport.source`), changing the make-up rebuilds from the pool already held. The post's JUNIOR or SENIOR line reads `totwImport.data.scope` (what the pool was actually pulled with) and goes in front of the round in the masthead's mono line (`meta.heading`, absent when unscoped). The last period is kept in `localStorage` (`bs_social_totw_range`), a convenience only.

Not done / decisions.
- The phone quick-post still has only Round and Date for this post type, as for Fixtures and Results; pulling a round is the full editor's job.
- A hand swap is lost when the make-up or the Teams switch changes (the team is rebuilt); the size stepper's "never rebuild" rule (rule 50) still holds in Best performers mode.
- The period path uses the current season only. Masters and Mixed grades read as Senior; fix a grade's categories on the Grades screen if a team lands on the wrong side.

Proof. `backend/verification/verify_social_totw.py` (real Postgres, shipped route body, 59 checks): the control run on the previous commit fails exactly the 34 new checks (it needed the `grade_merge_logs` lifespan DDL added to the harness: the roundup already read it) and the POTM digest is identical. `frontend/verification/verify_totw_browser.mjs` (production build, API stubbed, 67 checks): the period goes over as `?date_from=...&date_to=...`, Juniors adds `&scope=junior` to the SAME period, the keeper is the best keeper, a short seat warns and still builds, and the controls fit at 390px with every control 28px or taller. Control build (previous commit): 26 pass, all of them behaviour that existed before (pasted link as `q`, sizes 6 to 14, stat lines, no page errors), and 41 fail without a crash. The new checks that were absences (nothing short, no JUNIOR line, tappable controls) are tied to a positive condition, because the first draft passed 8 of them on the control.


### Results pull merges the weekend; Fixtures and Results rows shrink to fit (v9.123.2)
Reported by North Perth (October 2026): (1) "I can only get 1 of the 2 days of the weekend on the poster at once. I can get both by fetching a Sunday fixture." (2) "I am unable to remove unwanted fixtures. We have a vets team I don't want on the main club results. The content column seems truncated and I can't expand it."

Cause. (1) `social_fixtures` ran `_merge_weekend_days` (v9.x, rule 57) but `social_results` did not, so the no-link Results pull bucketed by exact date and the editor loaded `dates[0]` (the Sunday). The pasted-link path already gathers a +/-3 day window into one bucket. (2) The row cards in the Fixtures and Results panels used `1fr` grid columns with unsized inputs. A `1fr` track cannot shrink below its input's intrinsic width, so in a narrow panel the card overflowed and the ✕ in the last 20px column was pushed out of view.

Fix. `social_results` now merges ascending with `_merge_weekend_days(..., "results")` and reverses, so a Saturday and Sunday are one bucket labelled by the first day and the list stays newest first. The row grids use `minmax(0,1fr)` tracks, the row inputs and selects get `w-full min-w-0`, and the ✕ has a title and aria-label ("Remove this row").

Not done. A cluster is anchored on its first day, so a Saturday result and a Sunday result land under "SAT" in the dropdown, the same as Fixtures. The Include chips are unchanged: a vets team can also be turned off with the Masters chip when its grade is marked that way on the Grades screen.

Proof. `_merge_weekend_days` run on a Sat/Sun/previous-week set: control (old ordering) returns Sunday alone first (1 result), new returns Sat+Sun as one bucket of 3 then the previous week. Chromium at 320px on the row markup: old grid puts the ✕ at x=358 in a card ending at 292 (clipped, horizontal scroll); new puts it at 283 with no overflow. `vite build` passes. The full Postgres harness (`verify_social_totw.py`) was not run: no database in this session.


### Your own Canva design on the Blank canvas (v9.123.8)
Asked for: clubs bringing their own Canva templates into BetterPosts (two examples were shared as Canva embeds, a violet cricket scorecard video and a blue fixtures Instagram post; neither page was readable from the sandbox, Canva answers 403, so nothing here is modelled on their look).

Route chosen: upload an exported PNG or JPG, not a Canva account link. Canva Connect needs an OAuth integration registered by BetterSports, and its Autofill and Brand Template APIs need a Canva Enterprise member (developers without one can ask for access in the Developer Portal). The Canva Apps SDK Design Editing API (`openDesign`) runs inside the Canva editor, so it pushes data INTO a Canva design and cannot bring one into BetterPosts. Neither was built.

What shipped. `withDesign()` in `social/blank-template.jsx` puts an image block at the back of the Blank canvas with `design: true, locked: true`, replacing any earlier design and keeping every other block. `BlankCanvas` draws a locked design at the live canvas size (x 0, y 0, canvas width and height), so it follows the size picker; it takes no pointer events. `SelectionInspector` gets Lock/Unlock for it; Layers is the way to select a locked block. `uploadDesign` in `AdminSocialPost.jsx` uploads to the club library (`POST /admin/social/media`, 5 MB cap) and never keeps a blob: URL; it reads the picture's size and warns when its shape differs from the post's by more than 2%. The hooks (`designInputRef`, `designBusy`) sit with the other state above the start-screen early return (React #310 otherwise).

Proof. `frontend/verification/verify_own_design_browser.mjs` (production build, API stubbed): 27 checks pass. The same script on the previous commit passes 9 and fails 18, all on the new behaviour (the 9 are absence checks paired with a positive one). `verify_post_designer_browser.mjs` reports 122 pass and the same 8 fail on both builds. Header of the script lists what a build cannot tell you.

Not done. No saved-template picker entry for "Canva" designs as such (they are Blank canvas templates). 16:9 designs (the video example is 1920 by 1080) are cropped to the post size; the Blank canvas has no landscape size. Videos cannot be imported (stills only).


### Template file import and bound fields (v9.123.8)
Asked for: build a Canva app so a club designs a "LineUp" in Canva and imports it into BetterCricket with the fields ready for players. Agreed split: the BetterCricket side first (this change), the Canva app second. The app is not written; it will produce the file below. Placeholders are typed in the Canva text as `{{player 1}}` (the app, not the editor, finds them).

Why the Canva app and not Connect. The Design Editing API (`openDesign`) runs inside the Canva editor and can read pages, text elements (position, size, font, colour) and rect fills, and edit them after `sync()`; it is documented as in active development. `requestExport` returns one file whose URL expires after 60 minutes and Canva says it is not accepting public export-only apps (it points at the Content Publisher intent, in beta). A team app is usable only by one Canva team's members and reviewed only by that team, so reaching every club means a public app and Canva's review. None of this was confirmable from the sandbox (Canva answers 403); it is from search results and the page the user pasted.

The file (`bettercricket-template`, `version: 1`, spec in the header of `social/boundFields.js`): `name`, `canvas {w,h}`, optional `background` (a PNG, JPG or WebP as a data URL, the design with the field text taken out), `fields[]` each with `token`, `x y w`, `fontFamily`, `fontSize`, `bold`, `color` (hex), `align`, `uppercase`, `lineHeight`, `letterSpacing`. The reader (`parseTemplateFile`) never throws on content: it returns `{ error }` or `{ ..., warnings }`. A data URL is the only background accepted; an http URL is refused so a file cannot make the editor fetch an arbitrary address.

What shipped. `social/boundResolve.js` (pure: `bindFromToken`, `bindLabel`, `resolveBind`, `boundSlotCount`, `splitPlayerName`), `social/boundFields.js` (file reader and `itemsFromTemplate`), a `bind` key on a text block (`lineup.N.name|first|last|role`, `captain`, `keeper`, `opponent`, `team`, `headline`, `match.*`). `resolveBind` returns null when the editor holds nothing yet (the sample text shows) and an empty string when it holds a lineup but not that slot (prints nothing). `blankData` gained `lineup`, `opponent`, `headline`. On an imported canvas the Players, Opponent and Match Info panels show (`hasBound`), capped at the highest slot used (`playerCap`). `SelectionInspector` shows the field and an Unbind. Every block an import makes carries `fromTemplate: true`, so a re-import replaces exactly those; an untouched starter (badge, "PLAYERS WANTED") is cleared, but one block of the club's own keeps all of it.

Bug caught by the browser run. An unbound field (a word that is not a field) had no `bind`, so a re-import kept the old copy and added a new one (16 blocks became 17); fixed with `fromTemplate`. The screenshot, not the geometry checks, showed the starter blocks sitting over the design.

Proof. `probe_bound_fields.mjs` (plain Node, 44 checks), `verify_template_import_browser.mjs` (production build, API stubbed, 54 checks incl. a screenshot), `verify_own_design_browser.mjs` (27, unchanged), `verify_post_designer_browser.mjs` (122 pass, the same 8 fail as on the previous commit). Control on the previous commit fails every positive check of the import script.

Not done. The Canva app. A club-token endpoint for the app to post a template straight to BetterCricket (needs a table, so a migration and its lifespan mirror). Loading the XI from BetterSelect on an imported template (the Data step is tied to the lineup tab; players are added by search). The editor's auto sponsor band sits at the bottom of the canvas and can cover a template's own bottom fields (remove or move it). A bound field has no per-slot photo, role icon or debut tag. Fields are single-line text; a multi-line field wraps in its width.


### Canva app, stage A: read the page and list its fields (`canva-app/`, not yet released)
The app is a separate Canva Apps SDK project (React, `@canva/design` 2.13, `design_editor` intent) created with `canva apps create` and committed under `canva-app/`. Its `.env` is git-ignored; its app id is in the Developer Portal (`AAHOGPZLos8`). It is not a BetterCricket release, so there is no changelog entry.

What it does so far. `src/template/` is a pure core: `tokens.ts` (which words mean which live value; a copy of `frontend/src/social/boundResolve.js`, both tested against `src/template/token-cases.json`), `extract.ts` (reads a page: a text box whose whole text is one `{{token}}` is a field; position, width, size, alignment, weight and colour come from the box and its first formatted run; font names come from `findFonts` on the `fontRef`; the page is scaled to 1080 wide and checked against square, 4:5 and story), `buildFile.ts` (writes the `bettercricket-template` v1 file). `src/intents/design_editor/app.tsx` is the panel: "Check this page" lists fields, what each means, and what was left out and why (token among other words, locked box, box inside a group). Rules worth keeping: only the top level of a page is read (a box in a group has group-relative coordinates); a locked box is reported because it cannot be hidden for the picture; `{{PLAYER 1}}` in capitals means uppercase because Canva does not expose its own uppercase effect; a font Canva will not name falls back to Inter and says so; rotation is not carried (the file format has none).

Traps found. react-intl treats `{...}` as a placeholder, so a literal `{{player 1}}` in a message is a parse error (pass example tokens as values). Canva's lint bans the property name `bind` and wants `== null`. `tsc` accepting `session.page` as `PageLike` proves the structural types match the real SDK. A page and its elements only live inside the `openDesign` callback: copy plain data out before it returns.

Proof. `npx tsc`, `npx eslint .`, prettier, `npx jest` (57 tests; four deliberate mutations each fail some test), `npx @canva/cli apps build` (1.32 MB, 13 messages), and the shared token table in `probe_bound_fields.mjs` (63 pass). Not proved: anything inside the real Canva editor.

Next. Stage B: hide the token boxes (set `transparency` to 1, restore after), `requestExport` a PNG, build the file with the picture. Stage C: a per-club token endpoint so the app can post the file to BetterCricket (needs a table, so a migration and its lifespan mirror), and an "Imported from Canva" list in the editor.


### Canva app, stage A2: drop in a ready-made Line Up (`canva-app/`, not yet released)
Tested in the real Canva editor first (800 x 600 page): the panel found the three `{{player N}}` boxes, `{{opponent}}` and `{{date}}`, named each, left out `vs {{opponent}}` with the reason, and warned the 4:3 page is not a post shape. Feedback: a club wants an element called "Line Up" it can drop on a design instead of typing text boxes.

What was added. "Add line up" (a player count, 1 to 15, default 11) and "Add match details" in the panel. `src/template/blocks.ts` lays out a heading and one `{{player N}}` box per place, evenly down the left, sized to the page and capped at 6% of its height (match details go down the right, clear of the line up). `src/template/insert.ts` creates the boxes with `elementStateBuilder.createTextElement`, inserts them after the page's last element so they land on top, groups them with `helpers.group`, and saves once with `sync()`. A locked or unsupported page changes nothing; if Canva refuses the grouping the boxes stay loose and the panel says so; if it refuses a box nothing is saved. The reader (`extract.ts`) now reads boxes inside groups: Canva documents child positions as relative to the group, so each group's `top` and `left` is added back in (nested groups add up); a box in a rotated group is reported and left out (`rotated_group`), and a locked group counts as locked. Not a true Canva "app element": that kind carries its own data but its reading from a page is unclear, so this drops ordinary text boxes that stay editable.

Open question for the real editor. Does resizing a group in Canva rewrite its children's positions and sizes (so the reader sees the new place), or keep them in the group's own scale? Test: add a line up, resize the group, press Check this page, compare. If children keep an unscaled space, the reader needs the group's `width` and `height` against its contents' extent.

Proof. `tsc`, `eslint`, prettier, `jest` (96 tests, including a round trip: lay out a line up, read it back through the reader, same tokens, same positions, heading not a field; deliberate mutation of the count control fails its test), `canva apps build` (1.36 MB, 23 messages). Not proved: anything in the real editor beyond the first reading.


### Canva app, stage A3: one session at a time, separate boxes by default, add one field (`canva-app/`, not yet released)
First real test of "Add line up" in Canva: both blocks landed on the page, but the panel showed `[internal_error]: Something went wrong on our end`, then `[bad_request]: Cannot open design - a session is already open and only one session can be open at a time`. Feedback: wants each element separate for more flexibility.

Causes and fixes. Canva allows ONE design session at a time, and a session that has just ended (or one left behind by an error) can still read as open. The panel opened a second session straight after adding, to re-read the page. Now every session goes through `src/template/session.ts` (`exclusive` queue, `inCurrentPage`, which retries a "session is already open" refusal a few times, only before the callback has started so it never runs twice), and "add then re-read" happens in the SAME session. All buttons are disabled while a session is in flight. The `internal_error` source is not known: `insertBlock` now names the step that failed (`InsertError`: "adding the boxes" or "saving to the design") and passes Canva's own message through, and a grouping refusal reports Canva's reason. Grouping is now OFF by default (a "Group the boxes together" switch turns it on), which also removes `helpers.group` from the default path; whether grouping was the cause is to be learned from the next real run.

New: "Add one field" (a picker of every token BetterCricket understands, `FIELD_TOKENS`, and `fieldBlock`, one box each, stepped down a little per add so a run of them does not stack).

Proof. `tsc`, `eslint`, prettier, `jest` (116 tests; four deliberate mutations each fail tests), `canva apps build`. Not proved: the real editor. To learn next: which step fails in Canva (the message now says), whether grouping works, and the group-resize question from stage A2.


### Canva app, stage B: export the template, picture included (`canva-app/`, not yet released)
Tested target: a user-made square template (grunge background, a maroon torn panel, a static "LINE UP" heading, white `{{player 1..11}}`, dark `{{opponent}}`, `{{venue}}`, `{{date}}`). The picture must keep the background, panel and heading and lose the `{{words}}`, which BetterCricket draws itself. Also confirmed in the real editor: "Add line up", "Add field" and the new session handling work; the grouping switch was reported "inverted" but the cause is not known (the logic, and Canva's own switch, behave as written; likely Canva refusing `group()` or its multi-select frame looking like a group). Left for later.

The flow (`src/template/exportFlow.ts`, deps injected so every path is tested): check the page and refuse if any `{{ }}` box would leak into the picture (a token among other words, a locked box, a box in a rotated group); hide each field box by setting `transparency` to 1 (`hide.ts`, remembering the original, found again later by token and place, so a box that was 0.25 comes back as 0.25); save; `requestExport` as PNG or JPG; ALWAYS restore and save again, whether the export finished, was cancelled or threw; fetch the exported file and make it a data URL (`picture.ts`, refuses anything but a PNG or JPEG so a multi-page ZIP is caught); build the `bettercricket-template` file. If the picture cannot be fetched the fields are still returned with Canva's URL and the reason. If the automatic restore fails the error says the boxes are still hidden and the panel shows "Restore placeholders". The panel gives Download template file and Copy template text; BetterCricket's Blank canvas gained a paste box so there is always a way across even if the browser refuses a download from inside Canva.

Unknown until tried in Canva (each has a fallback and a message): whether the app may `fetch` Canva's export URL (Canva says the URL is CSP-secured and suggests downloading from a backend); whether a download or the clipboard is allowed from inside the Canva panel; whether `requestExport` can be called while no design session is open (it is called between the hide session and the restore session); the 5 MB limit on BetterCricket's picture upload (the panel warns and suggests JPG).

Proof. `tsc`, `eslint`, prettier, jest (152 tests; four deliberate breakages each fail tests, among them skipping the restore, not hiding, not refusing a leaking box, restoring the wrong value), `canva apps build`. Front end: `verify_template_import_browser.mjs` 65 pass (paste route included), `verify_own_design_browser.mjs` 27, `probe_bound_fields.mjs` 63. Not proved: anything in the real editor.

Next. A per-club token and an endpoint so the app can post the file straight to BetterCricket (needs a table, so a migration), and an "Imported from Canva" list in the editor.


### Structure first: a Canva template brings its layout, BetterCricket brings the branding (v9.123.8; `canva-app/` still unreleased)
Direction from the club-owner: the template should arrive as STRUCTURE, and the colours, fonts and the rest of the branding should still be picked up inside BetterCricket. And no database migration. So the model changed, and no migration is planned anywhere on this route.

What changed. The file (`bettercricket-template` v1, additive keys, spec in `social/boundFields.js`) now carries a `colorRole` (`ink` or `accent`) and a `fontRole` (`display` or `body`) for every field, a `texts` list of fixed words (a heading), and still the designer's own `color` and `fontFamily`. The picture (`background`) is optional and OFF by default; the structure-only export reads the page and touches nothing, so there is nothing to hide, export or restore (the hide, export and restore flow from stage B stays behind an "Also include my Canva picture" switch). Roles are assigned in the app (`canva-app/src/template/roles.ts`): white, near-black and grey text is `ink` (BetterCricket's own text colour, which suits whichever background the club uses); a clearly coloured one is `accent`; bold or 56px-and-up text is the `display` font, the rest `body`. In BetterCricket `itemsFromTemplate` turns a colour role into the palette TOKEN (`ink`, `accent`), so a palette switch re-tints the whole post, a display role into the new "Club font" entry (`var(--social-display-font, 'Anton')`, and its weight from `--social-display-font-weight`, never faux bold) and a body role into Inter. The editor's import has a "Use my club's colours and fonts" box (ticked): untick it to keep the designer's colours and fonts. A file with no roles (older) uses its own values either way; a font BetterPosts does not have is reported only where its NAME is the one used.

Not done, on purpose. Panels and shapes. The Canva panel now has "Other things on this page", which lists each rect and shape with its size, place and fill (a solid colour, a picture, a video, several fills), so the real template shows whether a panel such as the maroon torn-paper one is a vector shape (recolourable: a `path` block filled with a palette token) or a picture (not recolourable). Which of those to build waits on that list. The colour roles are a first rule (they do not know what is behind the text); a club can change any block's colour with the usual swatches. A body role uses Inter because BetterCricket has no separate club body font variable.

Proof. Canva app: `tsc`, `eslint`, prettier, `jest` 194 (roles, fixed words, structure-only export, the picture route, mutation checks: roles, structure default, fixed-word capture, display rule), `canva apps build`. Front end: `verify_template_import_browser.mjs` 84 pass on this build and the previous commit passes 71 and fails 13, all in the new behaviour; `verify_own_design_browser.mjs` 27; `probe_bound_fields.mjs` 63. Not proved: the real Canva editor, and a palette switch through the UI (the saved template holds tokens, which the editor already re-tints).


### Panels, Copy instead of Download, and the version collision (v9.123.8)
Real-template result (the maroon torn-paper lineup): all 14 fields and the heading read correctly with the font named ("Canva Sans"). The panel is a PICTURE (a 1346 x 451 image fill) turned a quarter turn, so its colour cannot be read or changed. The background is a picture bigger than the page. Download from inside Canva's panel did nothing (it cannot save files); Copy worked.

What was built. `canva-app/src/template/panels.ts` finds the surfaces that sit behind text: a rect, shape or picture that is not the whole page and has a text box's WORDS on it (decided by alignment: the left edge for left-aligned text, the middle for centred, the right edge for right-aligned, because a text box is often wider than its words; the first version used the box's centre and missed the maroon panel). A turned element's footprint is worked out about its centre (`visualBounds`, a quarter turn swaps width and height), cut to the page, and its edges rounded so a panel that reaches the page edge ends on it. A surface covering the page is the background (BetterCricket draws its own); a small, off-page, video, empty or in-a-rotated-group surface, or a picture with no text on it, is left out; two surfaces over nearly the same place become one; at most six. The file gains `panels` (`x y w h source color?`, colour only for a solid fill). In BetterCricket a panel is an ordinary rectangle block in the club's ACCENT at 22% opacity (`PANEL_TINT`), behind the fixed words and fields, so the text on it reads in a dark or light theme; with "keep my Canva look" a SOLID panel uses its own colour in full, a picture panel still uses the accent. A saved panel is a normal block: recolour it with the colour swatches. The "Other things on this page" list says what becomes of each element (a panel behind your text, the background, left out) and notes a turn. The Canva panel's Download buttons are gone (Copy template text is the main action, with where to paste it); BetterCricket's Blank canvas has the paste box.

Version collision. `main` took v9.123.7 for the 12th man fix while this branch also had a v9.123.7 file. At merge the three entries on this branch (v9.123.7, .8, .9) became one release, v9.123.8, above main's top; main's v9-123-7.js was kept as it is. No migration is involved anywhere on this route (the highest on main is 349).

Not done. The torn edge of a picture panel is lost (a plain rectangle replaces it). Rounded corners, a per-panel role and a choice of panel colour at import are not offered; recolour with the block swatches. Sending a template straight from Canva to BetterCricket without copy and paste still needs a server-side token (a database table), which was declined.

Proof. Canva app: `tsc`, `eslint`, prettier, `jest` 219 (the maroon case as a named test, alignment tests, four deliberate breakages each fail tests), `canva apps build`. Front end: `verify_template_import_browser.mjs` 94 pass (10 new for panels).


### Canva post type, real pictures, and the Lineup landing (v9.124.1)
Real-template result (v9.123.8 in Canva): the page background (an image fill) did not arrive, the maroon torn-paper panel became a plain tinted box, the import box still said "Import a template file" though Download was gone, and a line up went to the Blank canvas where the Data tab had none of the BetterSelect and Play-Cricket pulls. Direction: a lineup should import into the Lineup design so the data links up, and the Canva app should make the user choose the post type.

What changed, Canva app. The panel opens with "What kind of post is this?" (Line up or Other post, no default). Export is disabled until one is picked, the choice is written as `postType` ("lineup" | "general"), and a line up with no `lineup.` field is refused. The flat export route is gone (`hide.ts`, the "Also include my Canva picture" switch, `requestExport`, restore placeholders), so a locked `{{ }}` box is now just read. Surfaces keep their `imageRef` (`describe.ts`); `findPanels` gives a picture panel `imageRef` and `box` (unturned x, y, w, h, rotation, scaled to 1080, not cut to the page); `extractFields` returns `backgroundRef` for a picture covering the page. `exportFlow.ts` fetches each distinct picture once through `picture.ts` `fetchImage` (`getTemporaryUrl`, then fetch to blob, falling back to an `<img crossOrigin>`; redrawn on a canvas to 1920 or 1600 px at most, PNG only when it has see-through pixels, shrunk in steps to stay under 5 MB). A picture that fails is listed ("Panel 1: ...") and the file is still made.

What changed, BetterCricket. `parseTemplateFile` reads `postType`, `panels[].image` and `panels[].box`. `social/custom-layout.jsx` is a new Lineup design `LC1` ("Your template"): a club background, the platform credit and nothing else, with the imported blocks on the overlay (`useBlankLayer` 'overlay', same as Custom Edit). `importTemplateText` routes a lineup to LC1 (`TAB_MAP.LC1 = 'lineup'`, hidden from the template picker until active, no Custom Edit toggle), anything else to the Blank canvas. `CanvaImportBox` is paste-only and shows on the Design tab of the Lineup tab and in the Blank canvas Content panel. A picture (the background and a panel's) is uploaded to the library through `keepTemplatePicture`; a refused upload falls back to the tinted rectangle or the club background with a warning. A saved template from LC1 is `tpl.custom`, so no migration.

Unknown until tried in real Canva: whether the app may `fetch` the `getTemporaryUrl` URL (the `<img>` fallback needs CORS headers) and whether the editor exposes `imageRef` for these fills.

Proof. Canva app: `tsc`, `eslint`, prettier, `jest` 214, `canva apps build`. Front end: `verify_template_import_browser.mjs` 124, `verify_own_design_browser.mjs` 27, `probe_bound_fields.mjs` 63.


### Canva templates: areas, marks, fonts, competition (v9.124.2)
Real-template feedback after v9.124.1: the page defaults to 800 x 600; competition did not pull; the crest watermark, background and a sponsor band were on by default on an imported line up; the app had no sponsors box; there was no way to bring captain, keeper, vice-captain and debut marks or a player's photo; and changing the font did nothing but restyle the heading, while a Canva-only font produced one warning per field.

Bugs. Competition: `loadLineupFromSelection` read `fx.grade`, but BetterSelect's selection payload names it `grade_name` (`grade` is Play-Cricket's field), so `match.competition` was never set from a pulled XI on any layout that prints it. The browser harness stub had copied the wrong key, which is why no suite caught it; it now mirrors the real payload. Fonts: a `body` role was drawn in a literal Inter while only `display` followed `--social-display-font`, so the Brand font changed the heading alone. Every role now uses the club font family (`BLANK_FONTS` key `club`), and a Canva font BetterPosts lacks falls back to it. `templateWarnings` groups by font name and says how many pieces of text it affects.

Tokens (shared by `boundResolve.js`, `canva-app/src/template/tokens.ts` and `token-cases.json`): `sponsors`; `player N photo` (alias headshot); `player N captain`, `vice` (`vice captain`, `vc`), `keeper` (`wicketkeeper`, `wk`), `debut`; standalone `vice`. Marks print `C`, `VC`, `WK`, `DEBUT` or an empty string (`MARKS` in `boundResolve.js`); a photo resolves to the headshot address, `''` for a player with none (draws nothing) and `null` before any lineup (labelled placeholder). `blankData.lineup` rows carry `viceCaptain`, `debut`, `photo`. BetterSelect has no vice-captain flag, so a vice mark only prints where the club sets one in Content.

Areas. A photo or sponsors field marks an AREA, so it has a height. In the Canva app `extract.ts` `takeArea` takes the smallest rectangle or shape the field's word sits on (alignment-based `wordsPoint`), writes its box as x, y, w, h, and marks that surface `use: 'area'` so `findPanels` skips it; with nothing under it the box is the text width by a square (photo) or width x 0.2 (sponsors). The new blocks insert a grey marker rectangle (`createRectElement`, under the word) with the token centred in it. On import a sponsors area is a `sponsors` block with `followDefault: true` (follows the post's default sponsor ids without moving; `releaseSponsorAuto` clears it once somebody picks their own) and a photo area is an `image` block with `bind` (`ImageBlock` resolves it).

Defaults. `LC1` never auto-adds the editor's sponsor band (`templateId === CUSTOM_LAYOUT_ID` returns early in the sponsor effect); `itemsFromTemplate` drops an `auto` sponsors block, and any sponsors block when the template has its own box. Importing into LC1 from another layout switches `bgLogoOn`, `bgStyle` and `bgBigText` off, once (re-importing into LC1 leaves a club's later choices alone).

Square page. The Apps SDK cannot resize an existing page, but `addPage({ dimensions })` can add one. The panel has "Start on a square page" (1080 x 1080) and shows the same button when Check this page finds a page that is not a post shape. The Dev Toolkit `missing_scopes` alert for `canva:asset:private:read` is fixed in the Developer Portal (Add required scopes), not in code; without it the picture carry cannot call `getTemporaryUrl`.

Proof. Canva app: `tsc`, `eslint`, prettier, `jest` 256 (area detection, scale, smallest-rectangle, fallbacks, blocks, insert order, square page, token cases), `canva apps build`. Front end: `probe_bound_fields.mjs` 101, `verify_template_import_browser.mjs` 137 (the Brand font change reaches heading, players and opponent; marks, photo, sponsors box position, competition, no sponsor band, extras off), `verify_own_design_browser.mjs` 27. Control run on the previous commit (same suite, same new checks): 14 fail, exactly the reported behaviours (body text in Inter, a Canva font falling back to Inter with one warning per field, competition left as the sample, the sponsor band present, the extras still on, no marks or photo).


### Canva line ups: automatic marks, the featured photo, and clearer picture errors (v9.124.4)
Feedback on v9.124.2: C and WK should not need boxes in Canva (nor debut); there was no way to change a photo area's player, which should link to BetterPosts' own photo function; and the panel showed "Background: Canva would not give the app this picture" with no reason.

Marks. `autoMarks(bind, data)` in `boundResolve.js` returns ` (C)`, ` (C, WK)`, ` (WK, DEBUT)` and so on from the lineup row's `captain`, `viceCaptain`, `keeper`, `debut` (the Content buttons, BetterSelect's captain and keeper, and Find debuts). `itemsFromTemplate` sets `autoMarks: true` on `lineup.N.name` and `lineup.N.last` blocks unless the template placed mark boxes itself (any `player N captain|vice|keeper|debut` field), and `TextBlock` appends it. `data.marksOn` is the Design tab switch (`templateMarks`, default on). First-name blocks never carry marks, so a split first and last name prints them once.

Photos. A new token `photo` (aliases `player photo`, `featured photo`, `hero`, `hero photo`) is an area bound to `data.featuredPhoto`: the Hero Image panel's upload, else `featuredOf(templatePlayers, heroPlayerId)` headshot (captain by default), `''` when players are held but none has a photo, `null` before any. `LC1` is now in `HERO_SLOT_TEMPLATES` and `HERO_PLAYER_TEMPLATES`, so Content shows the Hero Image panel (Hero Player picker, upload, crop and background removal) for it. `SelectionInspector` shows, for an image with a `bind`, a "Photo of" select (Featured photo or Player 1 to 15) that rewrites the bind, plus Fill and Unbind. The Canva app has "Add featured photo" and says marks are automatic.

Picture errors. `canva-app/src/template/picture.ts` `refusal()` turns a `getTemporaryUrl` failure into a plain sentence: the missing-scope case names `canva:asset:private:read` and the Developer Portal, anything else gives Canva's own words plus the likely cause (a Canva library photo the app may not read). In the reported case the panel's picture came across and the background's did not, so the scope was not the cause; the new text will say what Canva said.

Proof. Canva app: `tsc`, `eslint`, prettier, `jest` 266, `canva apps build`. Front end: `probe_bound_fields.mjs` 122, `verify_template_import_browser.mjs` 150 (names carry (C), DEBUT, (WK); none on an ordinary player; the featured photo follows the Hero Player picker; the inspector rebinds a photo area; the Design switch turns marks off; a template with its own mark boxes gets none), `verify_own_design_browser.mjs` 27, `verify_post_sponsors_browser.mjs` 25. Control run on the previous commit: the new checks fail (plain names, no featured photo, no Hero Image panel on the layout, no marks switch).

Follow-up to v9.124.4. The real Canva reason for a refused background was `[not_allowed]: ... Access to the requested image is restricted`: a Canva library photo, which Canva does not let apps read through `getTemporaryUrl`. It is not a scope problem and not fixable in code. `refusal()` now says so in plain words (use a picture you uploaded yourself, or add the background in BetterPosts under Design, Your own design). Canva app only, so no site version change.


### Canva templates: logos and free-standing pictures (v9.124.6)
Feedback: the cut-out batter on a lineup design did not come across, and clubs want the club and opponent logos pulled in automatically.

Pictures. A picture with an image fill that is not the full-page background, not an area marker and not behind any words was classed `left_out` (only a surface with words on it became a panel). `extractFields` now keeps such a rect or shape as a `PicturePlacement` (`imageRef` plus the unturned, scaled `box` and `rotation`), at most 4 (`MAX_PICTURES`), and marks the surface `use: 'picture'`. `exportFlow` fetches each once (`Picture N` in a problem line) and `buildFile` writes `pictures: [{ image, box }]`. `parseTemplateFile` reads it (a bad image or a box under 20 px is skipped), `importTemplateText` uploads each through `keepTemplatePicture`, and `itemsFromTemplate` draws them as rotated image blocks after the panels and under the words. The panel also lists what Canva reports (`PageCounts`: text boxes, rectangles, shapes, groups, other), because in the reported case the batter did not appear in "Other things on this page" at all, so it may be an element the Apps SDK does not expose. If the counts show nothing for it, nothing in code can reach it.

Logos. Tokens `club logo` (aliases logo, team logo, our logo, crest, club crest, badge) and `opponent logo` (opposition logo, opponent crest, opposition crest, opponent badge) bind `logo.team` and `logo.opponent`: areas, fit `contain`, `isAreaBind`. `blankData.teamLogo` is the club crest and `opponentLogo` the fixture's (Play-Cricket supplies one, BetterSelect does not, so an opponent with no logo draws nothing). Before any opponent is chosen the area shows a labelled placeholder. The inspector's "What this area shows" select swaps a logo area between the two. The Canva app has "Add club logo" and "Add opponent logo".

Proof. Canva app: `tsc`, `eslint`, prettier, `jest` 284. Front end: `probe_bound_fields.mjs` 142, `verify_template_import_browser.mjs` 158 (a picture kept at its box; bad pictures skipped with one upload; the club crest in its own box; the opponent placeholder and nothing once an opponent without a logo is held; the inspector offers both logos), `verify_own_design_browser.mjs` 27, `verify_post_sponsors_browser.mjs` 25. No control run on the previous commit this time: these features did not exist there.

## Background removal: self-hosted, off the main thread (v9.124.7)

- Report: the photo cut-out in `ImageEditorModal` had stopped working and was very slow. Cause found in the library's defaults: `@imgly/background-removal` 1.7.0 fetches its ONNX runtime and the 88MB fp16 model (about 100MB) from `staticimgly.com`, which answers with an ETag but no `Cache-Control` (`cf-cache-status: DYNAMIC`). Each cut-out re-requested and revalidated about 50 files from a third-party origin, then ran single-threaded WASM on the main thread (the app is not cross-origin isolated), freezing the page.
- Fix. `frontend/scripts/fetch-bg-removal-assets.mjs` (npm `prebuild`) copies the runtime and the fp16 model into `public/assets/bg-removal/` (118MB, git-ignored, sha256-verified per chunk, a failed download leaves no manifest so the app uses the CDN). nginx serves the folder immutable; the manifest has a 5 minute cache. `lib/bgRemoval.js` probes `<base>assets/bg-removal/resources.json` (must parse as JSON, because the AFL silo's SPA fallback answers 200 with HTML), runs the cut-out in `bgRemoval.worker.js` through `bgRemovalCore.js`, uses WebGPU when `navigator.gpu` has an adapter (retrying once on CPU if it throws), and starts a preload when the editor opens. The editor shows download percent then "Cutting out the subject".
- Trap found on the way: the library memoizes `init` on `JSON.stringify(config)`, so the first caller's `progress` function stays for every later call. A preload with no callback therefore silenced progress for the real call until one stable dispatcher was used.
- Kept the fp16 model on every device. quint8 (44MB) was about 30% faster on CPU in the sandbox, but its alpha mask compressed to 4MB against 645KB, so it was left alone.
- Measured in headless Chromium on the production bundle (sandbox CPU, no WebGPU): about 16s per image, 992 animation frames with a longest gap of 37ms through the worker, against a 16.5s freeze on the main thread. Output PNG is byte-for-byte the same size as the old default. With `resources.json` removed, 18 requests go to the CDN and the cut-out still completes. WebGPU could not be exercised in the sandbox.


Follow-up to v9.124.6. A screenshot showed "CLUB LOGO" and "OPPONENT LOGO" as small text blocks on the post. A reproduction on the current build (club logo from `team.logo`, the settings logo the watermark uses; opponent from `opponent.logo`, what the fixture templates use) showed the real crests, so those were plain words typed in Canva without the `{{ }}`, which stay as fixed text. `extractFields` now warns about a fixed word that would be an area token (logo, crest, badge, photo, sponsors) and says to type it in braces or use the Add buttons. Canva app only (`jest` 286), so no site version change.

**v9.124.8: click the empty canvas to deselect**

A selected block kept its outline, handles and toolbar with no way to clear them on a built-in layout. `BlankCanvas` only deselected when the press landed on its own root, and on a layout every blocks layer is `passThrough`, so that root never receives a click. The deselect now lives on the canvas box in `AdminSocialPost.renderCanvas` (`onPointerDown`, `layer.deselect()`). It relies on blocks, resize and rotate handles, the quick toolbar and the group handle all calling `stopPropagation`, so only a press on empty canvas or on the layout's own elements reaches it.

**v9.125.0: Canva templates for every post type**

A Canva template could only become a Lineup layout; anything else went to the Blank canvas with nothing linked up. The file's `postType` now takes `lineup | fixtures | results | result | motm | totw | milestones | announcement | toss | events | general` and each cricket type lands on its own "Your template" layout (LC1 to LC10) on that type's tab, so the Data tab, the players and the type's Content panel stay connected. No migration.

- Words: `fixture N opponent|grade|time|venue|home away|short`, `result N opponent|grade|our score|their score|outcome|margin`, `our score`, `opponent score`, `result`, `margin`, `potm name|first|last|role|bat|bowl|line|summary|photo`, `our|opponent batter|bowler N name|line`, `stat N label|value`, `totw N name|first|last|line|grade|opponent|points|photo`, `milestone N name|first|last|value|unit|date|photo`, `milestone title`, `announcement headline|subheadline|kind|name|photo`, `toss`, `toss winner|decision`, `event title|kicker|subtitle|date|time|venue|price|cta|sponsor|photo`, `event item N title|date|time|venue|price`.
- The editor builds one flat bundle (`blankData.post`) from the open tab's own state. Fixtures and results rows come from the Fixtures and Results tabs, the final score from the Final Score tab (with the player of the match photo from the hero upload or the matched player), the toss text from the toss panel, and so on. Verified in Chromium (`verification/verify_post_types_browser.mjs`, 47 checks, nine types), with a control run against the previous commit failing every check that names a type.
- Canva app: the post type picker lists all eleven kinds. Each kind has its own blocks (`typeBlocks.ts`: fixtures list, results list, final score, top performers, player of the match, stats, team, milestones, announcement, toss, event details, dated list) and a field picker that lists only that kind's words. Export refuses a file marked as a kind that holds none of its words (`hasTypeField`). Not done: the Scorecard type (a table of both innings does not fit a handful of words), and carousels of more than one page.
- Known limits: the Canva overlay is shared between layouts, so importing a template for another type starts clean and the earlier one is gone unless it was saved as a template.

**v9.126.0: a layout on your own background, colour roles and per-element colours (Team of the Week)**

Report: with a club's own photo uploaded as the background, the post still had a dark veil and the layout's dots over it, and Team of the Week had no way to colour its own parts (dark red names on a red band, "THE WEEK" lost on a dark ground).

- Cause: `AdminSocialPost` gave every layout a palette whose `primary` carried alpha `99` (so a layout's hard-coded `background: pal.primary` became a 60% window onto `SocialBackground`), and each layout draws its own `Halftone`, `Stripes` and `GrainSVG` on top. Fine on a built-in texture, wrong over a photo. In the control build the own-photo root fill was `rgba(16, 17, 19, 0.6)` with one dot, one stripe and one grain layer, and the Team Sheet surname was `rgba(16, 17, 19, 0.6)` on the accent band.
- `social/postLook.js` is one context (`veil`, `texture`). `LayerRoot` swaps the `#rrggbb99` in its own `background` for the club's veil (`veilStyle`), so all 48 layouts follow with no change of their own, and the three texture primitives return null when `texture === false`. Inner elements keep the default translucent palette on purpose: only the root veil is the club's to change. No provider means untouched, so the football build and every existing post are byte for byte what they were.
- Automatic: tint and texture are stored as `null` until touched. `null` means 60% and the pattern on a built-in texture, 0% and no pattern on `custom-image`. `bs_social_bg_tint`, `bs_social_bg_texture`. The chosen photo's URL was never kept across a reload (`bgStyle` was, `bgCustomUrl` was not, so a reload fell back to the first built-in texture); it is now `bs_social_bg_url` (never a `blob:`).
- Colour roles: `roleTweaks` (`bs_social_roles`) is merged over the open palette by `applyRoleTweaks`, after `applyTheme`, for the four roles every layout draws from. Only touched keys are stored.
- Per-element parts: `social/layoutParts.js` lists each layout's parts (`LAYOUT_PARTS`: TW1, TW2). A layout reads a value with `pc(parts, key, fallback)` / `pt(...)`, so absent means what it always drew. `partsKey` makes TW1 and TW2 share one set. `cleanParts` validates on the way in (hex only, text capped at 24). State `layoutParts` (`bs_social_parts`), passed to the layout as `parts`; saved templates carry `style.parts`, `roles`, `bgTint`, `bgTexture`, `bgUrl`, and an absent field means a pre-v9.126.0 template.
- Team Sheet name text follows the band: when the band colour is set and the name colour is not, `inkOn(band)` picks white or near-black. Hiding texture also hides the Sheet's ghost TOTW word and the Board's slanted slab (layout decoration, not content).
- Check: `frontend/verification/verify_post_look_browser.mjs` (base URL as `argv[2]`, `SHOTS=` for screenshots). 30 checks against the new build; against the previous commit 21 fail and the 9 that pass are guards paired with a positive check.
- Not done: only TW1 and TW2 list parts. Another layout opts in by adding an entry to `LAYOUT_PARTS` and reading its colours through `pc`; the Milestones layouts share the Sheet's footer (`bandFooter` takes an optional `parts`) but pass none yet.

**v9.127.0: per-element parts on all 60 layouts**

Follow-up to v9.126.0 (which did Team of the Week only): every layout now lists its parts and reads `parts`.

- Scale: 60 layouts (T1 to T13, C1 to C5, RS1 to RS8, FX1 to FX6, RR1 to RR7, TW1 and TW2, MS1 and MS2, SC1 to SC3, EV1 to EV11, EL1 to EL3), 1,291 parts. Not covered, on purpose: Blank Canvas and the Canva "Your template" layouts (their own blocks carry their own colours; the four Colours roles still reach them) and the BetterCricket launch poster (not an editor layout).
- Registry: `social/layoutParts.js` imports nothing from the templates. Each template file calls `registerParts({ ID: [...] })` right under the layout, with `colorPart` / `textPart`. `PARTS_FAMILY` (in layoutParts.js) maps a layout to its family; picks live under the family key and `cleanParts` validates against every layout in the family. `STANDARD_KEYS` documents the recurring keys; a key that means something only on one layout is prefixed with the lower-case layout id.
- Shared round-up shell: `topBar` (reads `headerRule`, `headerBg`) and `creditStrip` (`footerBg`, `footerRule`) in `round-templates.jsx` take an optional `parts`; every call site passes it. `bandFooter` in `totw-templates.jsx` does the same for Milestones.
- Texture: elements that are pure texture and do not use `Halftone`/`Stripes`/`GrainSVG` (ghost words, faint slabs, dot grids, glows, chalk dust) are gated on `usePostLook().texture !== false`. Scrims, photos, panels and anything with content are not. A gated element that is a root child changes the structural layer ids after it when texture is off (`t:div#N`), the same as TW1/TW2; SC2's ghost word uses `display: none` instead so a saved layer order is not shifted.
- Key collisions fixed at merge: ten agents wrote the layouts in parallel and the same key meant different things in a family (`subColor` was venue on T1 to T6, the opposition on T9, T11 and T12, a detail line on T7; `nameColor` surname vs T13's team names; `subColor` on C4, RS4 and RS6). Renamed to `oppColor`, `t7DetailColor`, `t13TeamColor`, `c4VenueColor`, `rs4RoleColor`, `rs6GradeColor`. Other shared keys differ only in wording ("venue" vs "ground", "tag" vs "role tag") and were left. The probe cannot see a semantic collision: scan with the label list per shared key (group each key by family and read the labels) before adding layouts to a family.
- Check: `frontend/verification/probe_layout_parts.mjs` (esbuild plus server render, fixtures in `verification/layout_parts/fix_*.jsx`, shared data in `base.jsx`). `baseline <file>` BEFORE editing a layout, `check <file> [IDS]` after. It proves, per layout and at square, portrait and story (the scorecards at 1920x1080): parts absent, `{}` and an unknown key render byte for byte as before; every declared part changes the output on the fixture and its value appears; every spec is complete. 2,702 checks, 0 failed, on 60 layouts. TEXTURE and VEIL are printed as information. `frontend/verification/verify_parts_all_browser.mjs` drives every layout in Chromium (`?template=ID`, API stubbed): the Brand panel lists the elements, picking every colour reaches the exported post, Reset all undoes it, no page errors. 360 checks, 0 failed.
- Gotchas met: two agents each adding the same import line to one file gives a duplicate-import build error (esbuild reports it, the probe does not run); a worktree agent started two commits behind the foundation more than once (check the base before trusting the brief); a rename by text region over-reaches into the next layout's registration (the probe's WIRED check caught it).

## Background removal: phones (v9.128.3)

- Report, with a screen recording (iPhone, Safari and Chrome): the editor shows "Loading cut-out tool 100%", then the page goes blank and reloads. No error to catch: the tab was killed.
- Measured (headless Chromium, RSS of the whole browser, before to peak): ISNet fp16 and quint8 both add about 720 to 770MB, whatever the photo size (a 12MP photo adds roughly another 200MB). The model's input is fixed at 1024x1024, so session options (`executionMode: 'sequential'`, no CPU arena) did not lower it and a smaller input is refused (`Expected: 1024`). quint8 is no lighter than fp16 on memory.
- Suspect we added ourselves: v9.124.7 turned WebGPU on whenever `navigator.gpu` had an adapter, and iOS 26 Safari and Chrome on iOS have WebGPU. It was never exercised on a device. WebGPU is now desktop only.
- Fix. Handhelds, `deviceMemory <= 4` and any device that crashed last time use `cutOutLight` (silueta, the rembg U2-Net variant at 320px, 44MB, sha256-pinned in `scripts/fetch-bg-removal-assets.mjs` and served as `silueta.<hash8>.onnx` with a `light-model.json` marker): +464MB peak against +681MB, 4.6s against 13.8s in the same harness, our own ORT call (`onnxruntime-web` is now a direct, exact-pinned dependency, 1.21.0 to match the library). The photo is shrunk to 1600px first (a 12MP photo reads as 1600x1200), there is no preload, and the worker is terminated after the run. With no light model the ISNet quint8 model runs on the shrunk photo (+708MB, so only a fallback).
- Crash flag. `bgRemoval.inflight` is set while a run is active and cleared on `pagehide`, so a normal close leaves nothing. A killed tab leaves it, the next load turns it into `bgRemoval.crashed`, the next run takes the light path and the editor says why, and a finished run clears it.
- Quality: on the portrait from the report silueta's edge is a little rougher at the shoulder than ISNet's; usable. Not verified on a real phone: the sandbox emulates the iPhone user agent and touch only. Memory in the sandbox is not the iOS limit.

## Background removal: full-quality retry on phones (v9.128.3.1)

- Report: after v9.128.3 the cut-out finished on the iPhone, but the photo's arm was gone. The light model (silueta, 320px, squashed square) loses thin or shadowed limbs; ISNet does not.
- It also leaves open whether the original crash was ISNet's memory or the WebGPU path v9.124.7 switched on. The opt-in `Try full quality` runs ISNet fp16 on the 1600px original, CPU only, which separates the two on a real phone.
- `removeBackgroundFromUrl(url, onProgress, { full })` now resolves `{ blob, light }`. The editor shows the button only after a light result and only while `fullQualityOffered()`. The retry runs from the originally loaded photo (`ownedBlobUrlRef`), not the already cut-out one.
- Proof: the real `ImageEditorModal` in an emulated iPhone (production bundle, sandbox): light cut-out 7s with the button shown, full 15s with it hidden after; desktop never shows it; a left-over `inflight: 'full'` sets `fullCrashed` and hides it with no crash notice; `inflight: 'normal'` shows the crash notice, still offers it, and a finished run clears the flag. Not run on a real phone.

## Background removal: the 4GB shared memory reservation (v9.128.7.2)

- Report, screenshot from an iPhone on Wi-Fi: a red line above the photo, `no available backend found. ERR: [wasm] RangeError: Out of memory`. A caught error this time, not a killed tab.
- Cause. `ort-wasm-simd-threaded.wasm` imports a shared `WebAssembly.Memory` declared initial 256 pages, maximum 65536 (4GB), and the glue builds it as `new WebAssembly.Memory({initial:256,maximum:65536,shared:!0})`. A shared memory reserves its maximum up front, and iOS refuses a reservation that size, most often when a previous worker's reservation has not been handed back (the constrained path terminates its worker after every run, so "Try full quality" is exactly that case). This is a separate limit from the model's working memory.
- Control. The same editor built from v9.128.3.1, in Chromium as an iPhone 13 with `WebAssembly.Memory` made to throw `RangeError: Out of memory` for a shared memory over 20000 pages (injected into the page and the worker): the cut-out fails with the exact reported message. The new build under the same refusal: light cut-out 10s, full quality 34s, no error.
- Floors, measured by patching the glue's maximum and running each model (constant input, Chromium): silueta fails at 256MB and runs at 512MB; isnet_quint8 and isnet_fp16 fail at 512MB and run at 768MB. Caps: 640MB light, 1GB ISNet.
- `cutOutOwn` replaces the library on the constrained path for both models. ISNet is processed as the library does (1024px squash, `(v - 128) / 256`, output 0 to 1). On the portrait from the earlier report its mask differs from the library's by a mean of 1.45 in 255 with no pixel more than 64 apart, so "full quality" is the same cut-out. The light model keeps 59.6% of the frame as subject against 65%, with 7.2% of pixels differing by more than 64: that is the lost arm.
- Errors that look like a refusal (`out of memory`, `no available backend`, `RangeError`) on a constrained device get one retry on a fresh worker after 1.5s, then a plain message; a refused full run also sets `bgRemoval.fullCrashed`. A failed full run leaves the light cut-out on screen.
- Not verified on a real phone: the refusal is simulated in Chromium.


## Milestone cards: names clipped and undated games milestones (v9.129.31.1)

- Report, screenshot of the Milestones post: "SANDEEP RED..." and a surname cut off along the bottom of its card, plus a "Games in PSWL South A" row showing "no date" in the picker.
- Cause, names. A wide card (photo beside the text, the shape nine cards make on a square post) sized the big number from the card's height alone (`cardH * 0.46`). The unit, number, date and name band then asked for more than the card holds, and the card's `overflow: hidden` took the name band's bottom edge. Short numbers ("9,000" is width-limited) happened to fit, which is why only some cards clipped. The first name was a plain ellipsis line.
- Fix, names. `MilestoneCards` budgets the number from what the name band and the unit and date lines leave (`wideInfoRoom`), the text block above the band can no longer push it (`minHeight: 0; overflow: hidden`), and the first name is an `AutoFitText` down to 9px.
- Cause, date. `list_milestones_report` computes `grade_matches` in SQL and wrote `achieved_at: None` for every rung. The picker then said "no date" and `inWindow` kept it out of every window but All time.
- Fix, date. The query lists each distinct game per player and grade with its date, in date order, and a rung takes the date of the Nth game. A game with no date gives no date. The public Records page with a grade picked still returns undated grade rungs.
- Proof: the real post in Chromium with the shipped bundle, nine cards with "Sandeep Reddy Doma" and long surnames, before and after; `verify_milestones_browser.mjs` 55 of 55. The new query against a real Postgres 16 (four games inserted out of order, one with two appearance rows) returns four matches and the dates in order. The new assertion in `verify_milestone_grade_schemes.py` was added but not run, because the backend dependencies would not install in this sandbox.

## Milestone watch on lineup posts (v9.130.1)

- Ask. Link the players in a lineup to their upcoming milestones: a gold badge beside the name (distinct from C/WK), a "MILESTONE WATCH" strip above the foot, hidden when empty, fitting every post size including 12 names on the grid tiles, figures as of the last completed round, and no post when they are stale.
- Where the logic lives. `services/social_milestones.py`, `GET /admin/social/milestone-watch?player_ids=&on=` (`MANAGE_SOCIAL`, `socials` module). No second milestone definition: the figures are `milestone_totals.profile_totals`, the rungs and "in reach" windows are `milestone_rules` read through the club's `Scheme` (so "configurable per club" is the Milestones page's own increments). The window is the tracker's `reach_window` (50 runs below 1,000, 100 above; 5 wickets below 100, 10 above), not a fixed 50 and 5.
- Ranking. Certain (a games rung that is exactly the match being played: the player's next game is the threshold) first, then how far through its own window a candidate is (`needed / window`), then raw gap, then name. Raw gaps were rejected as the main key because wickets would always beat runs. One candidate per player stands for them, then the top three make the strip; a badge is per player, so a squad can carry more badges than the strip lists.
- A match already scored is already in the figures, so a player with an appearance in a played club game on the match day has their games taken back by one. Otherwise a repost reads "101st".
- Freshness (`judge_freshness`). `stale`: a club game in the last 10 days, dated before today, still `UPCOMING` or `LIVE` (the round was never pulled), or the last successful sync (`auto_sync.last_sync_at`, the watermark, so a failed run or one whose match pull failed never counts) finished before the day of the last scored game. `unknown`: no scored game or no sync history (a club that works from imports alone); says so on screen and does not block. `fresh` otherwise. Another club's games, called-off fixtures and games still to be played never make a club stale.
- Editor. `watchOn` (default on), `watchDate` (ISO match day set by both lineup loaders; the editor's own date is often a display string), `watchState`. `templatePlayers[].milestone` (the badge) and `extraProps.watch` (the strip items) are absent when off or empty, so a lineup without milestones is byte for byte as it was. Downloading and Save to Club Room are refused while stale or still reading (`watchBlock`, in the handlers as well as on the buttons, because the phone quick-post calls `handleExport` directly). Switching the strip off is the way out, and CHECK AGAIN re-reads after a sync.
- Layouts. `WATCH_TEMPLATES` = T1, T2, T3, T10, T11, T12, the debut tag's five plus the Card Grid. The shared parts (`MilestoneBadge`, `watchStrip`, `watchStripH`, `WATCH_GOLD`) live in `cricket-templates.jsx` beside `RoleChip` and `DebutTag`. The gold is fixed and the badge is a star pill, because the chips take the club's accent and on the default palette that is already gold. The strip takes its room off the list on each layout: T1 inside the names rail (the headline gives up the room), T2 between the grid and the credit (`gridFoot`), T3 under the rows (they step down), T10 over the torn edge (rows scale by the share left), T11 in the pale panel above the fixture block (the photo shortens), T12 under the list (`cardGeo(... watchCount)` takes it off `avail`). T4 to T9 and T13 do not draw it and the editor says so.
- The strip line reads `NAME — label`; the em dash is the format the club asked for, kept in the post and nowhere else in the copy.
- Proof. `backend/verification/verify_social_milestones.py` (real Postgres, real schema and views, 27 checks; controls `SM_PATH=` with ranking by raw gap, with the already-scored adjustment removed and with the unscored check removed each fail only their own checks). `frontend/verification/verify_lineup_milestones_browser.mjs` (production build, API stubbed; six layouts by three sizes by 11 and 12 names, 481 checks on the exported node: strip and badge present, no name clipped or covered, no strip line overflowing, request carries the ids and match day, stale blocks both save paths, empty draws nothing and equals switch-off; the previous commit fails 28 of the new checks and passes only the absence guards). `verification/audit_route_access.py` could not run in the build sandbox (it loads no routers there and fails 65 identically with and without this change).

## Milestones page: settings moved to the foot (v9.130.1)

- The "Milestones tracked" picker (runs, wickets, matches, catches) and the per grade card were two long cards above the list and pushed the milestones off the screen. They now sit in one closed section, "Milestone settings", at the bottom of `AdminMilestones.jsx` (`settingsOpen`, off by default, `aria-expanded`). Saving behaviour is unchanged.


## Team of the round and games in progress on Results (v9.131.3)

- Team of the Week gains a `mode` (`GET /admin/social/totw?mode=week|round`, `social_rounds.TOTW_MODES`). `week` is what it always was: statusId 3 only. `round` also takes statusId 2 (LIVE) through all three round sources (latest match-day, pasted link, period). The editor's "Games counted" picker is `TotwBasisPicker`; `totwPlan.basis` is `week` or `round` and a change re-pulls the same source.
- `gr.get_grade_results(include_live=True)` returns LIVE matches flagged `live`; `_recent_club_matches` and `_totw_range_matches` take `include_live`. Defaults off, so the Results roundup and `social_match_lookup` never see a live match unless they ask. A live card is read with `force=True` (the 15 minute scorecard cache would otherwise freeze a half-played game).
- The reply carries `mode` and `liveMatches`; a performance from a game in play carries `live: True` (key absent otherwise, so a week payload gains only `mode` and `liveMatches`). `_rank_our_side` is untouched, so the player of the match stays byte for byte. The post heading reads `totwImport.data.mode`, not the button, and `THE ROUND` is only the fallback for the `title2` part, so a heading the club typed still wins.
- Results: `GET /admin/social/results?live=true` (`social_results(include_live)`, `social_results_for_reference(include_live)`). `_result_row(live=True)` keeps a half-played match: a side that has not batted reads `-`, outcome is `LIVE`, margin `IN PROGRESS`, row has `live: True`; a live match with no innings is skipped. Completed rows are unchanged (no `live` key). The editor box is on unless `localStorage bs_social_results_live` is `0`, and is not offered on the AFL build (its route ignores the flag).
- Layouts: `isLive(r)` and `LIVE` (`#f5b942`) in `round-templates.jsx`. Every results layout that colours or words by win/loss (RR1, RR7, RR2, RR4, RR5, and the DEF/LOST TO wording) treats `LIVE` as neither: amber, `V` instead of `DEF`/`LOST TO`, badge `LIVE`/`LV`. RR6 draws a third `IN PLAY` column only when there are live rows. RR3 counts only W and L so is unchanged. The editor row select shows an "In progress" option only for a LIVE row.
- Proof. `backend/verification/verify_social_live_games.py` (real Postgres, shipped service functions and both route bodies, 33 checks; the previous commit fails 24 and passes only the week-unchanged guards). `verify_social_totw.py` still 59 of 59. `frontend/verification/verify_totw_browser.mjs` section 7 (80 checks overall) and `verify_results_live_browser.mjs` (27 checks, `SHOTS=` writes a PNG per layout; the layouts without this change fail 7). Not checked: a real LIVE scorecard from Cricket Australia (only a hand-built one), in particular how a batter yet to bat is listed on a live card.


## Results: a two-day game belongs to the weekend it finished (v9.137.2.5)

Reported by North Perth (November 2026): "When I fetch the latest round results it leaves out 3rd grade. If I fetch from that game it reverts the other games to the previous round and removes 1st grade." Their two posts both said Round 3: Sat 31 Oct held 1st grade and the one-day grades, Sat 24 Oct held 3rd grade and the previous week's one-day games.

- Cause. A two-day game has one `matchSchedule` entry per day, a week apart, in no reliable order (data-sources rule). `gr.get_grade_results` and `social_rounds._match_day_time` read `matchSchedule[0]`, so 1st grade (entries Oct 31, Oct 24) was filed under Oct 31 and 3rd grade (Oct 24, Oct 31) under Oct 24. A pasted 3rd grade link anchored on Oct 24 and the plus or minus `_ROUND_WINDOW_DAYS` window then dropped 1st grade and added the Oct 24 one-day games. The Fixtures link had the same flaw the other way round.
- Fix. `get_grade_results` dates a result by `schedule_days(m)[-1]` (`played_at`, the weekend it finished) and carries the first day as `starts_at`. `_match_day_time(m, last=False)` reads `schedule_days`; `_reference_round(..., last=True)` is used by the results and team of the week link paths so anchor and candidates are placed on the same day, and the Fixtures link keeps the first day. Every `get_grade_results` consumer (results roundup, team of the week latest, period and link, `social_match_lookup`) now agrees.
- Not changed. The bucket's `round` label is still the first game's round name, so a weekend that mixes grades on different round numbers shows one of them. Rounds are not synchronised across grades.
- Proof. `backend/verification/verify_results_two_day_round.py` (19 checks, pure, CA calls stubbed): the previous commit fails 9 (3rd grade missing from the latest round, a link on 3rd grade anchored on Oct 24 with 3 rows, the Fixtures link missing 1st grade). `verify_result_performers.py` still 11 of 11. `verify_social_totw.py` and `verify_social_live_games.py` need a Postgres and were not run here.


## v9.141.0 club feedback round: Result Classic, Match Summary, fixtures options, scorecards, logo audit

Source: a Leeming Spartan feedback email (17 points, 11 screenshots). Branch `claude/eager-mccarthy-1oox0x`.

- Result Classic (C4, `cricket-templates.jsx`). Grade is its own tag beside RESULT and drops out of the small meta line. `swap` (editor state `resultSwap`, a `C4` prop) is `flexDirection: row-reverse` on the header with the lockup aligned left. Panel labels are the text parts `c4TeamLabel` and `c4OppLabel` (blank means the short code). Names and scores read `NAMES_FONT` (`--social-names-font`, set from the Style row; absent means the heading face). Performer names are `flex: 1 1 auto` with `textOverflow: clip`, and the MOTM chip is `alignSelf: stretch`, so neither is sized from the text's own width.
- Zoom. Not reproduced. A real PNG export at devicePixelRatio 1 and 1.5 in headless Chromium is byte for byte identical. The user's screenshot shows "E. LEG..." cut with most of the row empty, which is a box sized from text measured with another face. C4's two content-sized boxes were changed to take a share of the row instead. Needs a check at 125 and 150 percent in a real browser. `AutoFitText` compares `scrollWidth` (an integer) with a fractional width at +0.5, which may also misfire under zoom; left alone because it is shared by every layout.
- No winner (`social/resultOutcome.js`). `winner: 'TIE'` stays the one no-winner bucket (every layout, the bundle and Custom Edit read it). `result.noWinner` says which (TIE, ABANDONED, ABANDONED_WET, NO_RESULT, CUSTOM) and `noWinnerText` holds typed words. `detectNoWinner` reads the Cricket Australia result line on import. Layouts read `result.noWinnerLine` (C4) or `r.resultLabel` and `r.resultWord` (RS). The Results roundups still show a no-winner game as `T`.
- Dates. `fmtIsoDate` now returns "Sat 7 Nov". Layouts that want capitals call `.toUpperCase()` themselves. The scorecard import applies it too (it used to show "2026-11-07").
- Balls. `topBatters` and `motmBat` drop " (n)" when n is 0.
- Club names (`social/clubNames.js`). `shortClubName` drops Cricket Club, CC, FC. `stripGradeTail` drops "Seventh Grade", "ODA", "U14". `BrandLockup` prints `team.fullName` first, so the short name has to set `fullName` as well as `name`.
- Fixtures and Results options. `roundOpts.allVs` travels as `meta.allVs` (absent when off). `clubOnly` replaces `opp` with `oppClub` (the OWNING organisation's name, now on every row from `social_rounds`) and falls back to `stripGradeTail`. `grassroots_scores_client.get_grade_fixtures` rows carry `home_org_name` and `away_org_name`.
- Match Summary (RS9, `ResultSummary` in `round-templates.jsx`). Same `result` shape as RS1 to RS6. Under a side's batting it lists the OTHER side's `topBowl` (a side's bowling is the innings it fielded). Header sponsor slot is `slotBar`, like RS1 to RS3. Fixture added to `verification/layout_parts/fix_results_single.jsx`.
- RR6 clipping. `Side` was a `flex: 1` column with no `min-width: 0`. A `nowrap` name with `text-overflow: ellipsis` still has a full-width min-content, so a long name made the column wider than its share. `min-width: 0` on the column, its body and each row. The control check measures the panels' right edge against the post's (461px over before, 0 after); an earlier version of the check measured leaf text boxes and passed on the broken code.
- Scorecards (SC1 to SC3). `useBoxHeight` reads the heading's `offsetHeight` (layout pixels, so the editor's scale transform does not skew it) and the panel gets `1080 - heading - 84`, where 84 is the sponsor bar and its margin. `ScMatchup` draws the two clubs with `clubOfTeamName`. `howOut` is `_how_out_text(dismissalText)` from the social scorecard payload (colons after dismissal words removed); layouts show `howOut || out`. New parts `sc1HeadBg` and `sc3HeadBg` split the heading box from the team panels (SC2 already had `headerBg`). Opposition colours: `crestColour(url)` (canvas, skips greys and whites, resolves null when the image is not readable), the colour input per side, and `paletteFromColour` for the opposition's square only (`scOppSide` is the side whose name does not match the club).
- Club logo audit. East Perth FC does not appear anywhere in the repo, so the wrong crest is stored data. Cricket Australia's own Kardinya Lakes crest (`organisationGuid` 0459d145-87d8-eb11-a7ad-2818780da0cc) is the correct yellow one, and the editor showed `/api/images/organisations/0459d145.../logo`, so our row holds the wrong bytes. Only a club-admin upload or `clone_demo_club` writes `organisations.logo_data`; no sync does. Code fixes: `resolveClubLogo` takes our crest only for an id match (or one unique name) that has `logo_url`, and keeps its `?v=`; the opponent keeps the official URL as `logoAlt` ("use official crest"); `applyResultScorecard` no longer keeps the previous opponent's crest; `_org_for_team` ignores generic words (`_GENERIC_CLUB_WORDS`) so "Cricket" and "Club" cannot claim our own club for an opponent. `python -m app.scripts.audit_org_logos [--name kardinya] [--dump DIR]` lists crests shared byte for byte by differently named clubs and writes nothing.
- Proof. `frontend/verification/verify_feedback_round_browser.mjs` (real editor, API stubbed, reads the export node; `ONLY=`, `SIZE=`, `EXPORT=1 DPR=` env): 35 of 35 on this commit. The same file against the previous commit (a worktree on its own port) fails 23, and the ones that pass there are the paired guards (tie still reads MATCH TIED, "(n)" still prints when there are balls, batters still print runs). `probe_layout_parts.mjs check` has no FAIL, and every new part changes its post. Not run: the full `verify_post_designer_browser.mjs` suite and the backend suites that need a Postgres.

- Logo audit follow-up (production, 2026-11-09). Kardinya Lakes (`0459d145-87d8-eb11-a7ad-2818780da0cc`) is archived (2026-07-19) with a 305,767 byte uploaded crest, one account (`jimdoe`) and a full module list: an old trial that kept its crest. Bridgetown (`799c00ac-...`) is an archived self-serve signup holding its own correct crest. Gosnells (`6078f08d-...`) is a live club with three accounts and the byte-identical Bridgetown crest, so Gosnells' stored crest is the wrong one and is theirs to fix. Applecross and Orangecross share a crest (the demo clone copies it). Change: an archived club's stored crest is not used on a post, `OrganisationOut` now carries `archived_at`. Not proven against a real Postgres (none in the sandbox); the SQL change is one extra `AND archived_at IS NULL` in `_org_logo_by_ca_id`.

## v9.143.2: Team of the Week, Round Cards (TW3)

Third team-of-the-week layout in `social/totw-templates.jsx` (`TeamOfWeekCards`, registry `TW3`, family `TOTW`), drawn from a club's own Team of the Week post: patterned band top and bottom with a scalloped edge, crest centred in the header, round line at its left, sponsor slot at its right, a worn heading, then white cards (number tab, photo, accent name band, dark score panel). Palette-driven (`primary` ground, `accent` bands and tabs, `ink` type), nothing club-specific.

- Sponsor: `slotTW3` is one rectangle (190 wide, as tall as crest plus heading) whatever the count, `panel: 'none'` so the logos sit on the ground with no box. `shoot_sponsor_slots.mjs TW3` at `SPONSORS=1` and `3`: 0 problems at all three sizes.
- Heading wear is a seeded SVG mask (evenodd path with holes), not a filter. Gated on `usePostLook().texture` with the band dots. A real `modern-screenshot` PNG at 1080x1350 keeps both the mask and the bands.
- `cardStat` turns the editor's line into the card's wording: "202* (150)" becomes "202* RUNS", "2/19 (4)" becomes "2/19", other text (a typed line, "2 ct") is kept as typed. Balls and overs stay on the scorecard.
- Photos are `contain`, bottom aligned, on white (`photoBg` part), so a cut-out stands on the name band. Grade and opposition are not printed on this layout; the Points toggle still shows a tag.
- `probe_layout_parts.mjs check`: TW1 and TW2 byte for byte as before, all 14 TW3 parts wired (the only FAIL is "no baseline" for a layout that did not exist). Shot at 6, 11, 12 and 14 players, no photo, no crest, a long round name and texture off.

## v9.143.10.2: lineup hero defaults to the milestone player

Request: in Socials, when the lineup has a milestone, lead with that player's photo and highlight their name by default instead of the club having to switch it on. The Milestone watch itself was already on by default (`watchOn` starts true), so the missing pieces were the hero player and the "Mark the player in the photo" tick.

- `AdminSocialPost.jsx`: `milestoneHero` is computed after `templatePlayers` and the watch answer. It only applies while the Hero Player is Auto (`heroPlayerId === ''`), there is no uploaded hero image, the watch answer is drawn on this layout and the layout is in `HERO_PLAYER_TEMPLATES`. Among badged players with a photo (`heroSrcOf`), it takes the strip's ranking: certain first, then `needed / window`, then `needed`. `heroIdEff = heroPlayerId || milestoneHero.id` feeds `extraProps.featuredId`, the `featuredPhoto` bound field and the panel preview.
- `markHero` is now tri-state: `null` means automatic (on only when `milestoneHero` exists), true or false is the club's own choice and is never overridden. Reset sets `null`. `markHeroOn = markHero ?? !!milestoneHero`.
- No photo among the badged players: the captain stays, `data-testid="milestone-hero-nophoto"` says why. No badges or the watch switched off: byte for byte the old behaviour (Auto option keeps its old wording).
- Proof: `frontend/verification/verify_milestone_hero_browser.mjs` (production build, API stubbed, T1 and T3, reads the export node): 40 of 40 on this commit. Control against the previous commit: 18 fail, the 22 that pass are the paired guards (captain leads with no milestones, hand pick wins, watch off). `verify_lineup_milestones_browser.mjs` still passes (39/39, T1 and T3 square). Not run: the 390px overflow pass (one extra `<p>` in the Hero Image panel) and the other four hero layouts (T6 is not a watch layout, so it never gets the milestone hero; T10 and T11 use the same `featuredId` path).

## Scorecards carry the sponsor grid, any number of sponsors (v9.145.4)

Reported by Piara Waters: scorecard posts only ever carried two sponsors, with no way to add more. SC1 to SC3 were the last layouts drawing logo slots of their own (`ScSponsorFooter` with `const slots = [0, 1]`, filled from `scorecardMatch.meta.sponsors`, `nativeSponsors = isScorecard`). No guide said why it was two; it was left over from the first scorecard layout. There was no schema limit: `post_sponsors.resolve` already returns up to 4 club defaults or 6 per team or grade pin.

- `cricket-templates.jsx`: `ScSponsorFooter` keeps the bar (same place, colours and `footerBg`/`footerRule` parts) and the credit at the right, and draws no logos. `scSponsorSlot(width, height)` is the grid's rectangle inside the bar, from the same `scBar` the bar uses, registered as `SLOTS_SCORECARD` for SC1 to SC3. Same rectangle at any count: six logos sit in one row (about 40px tall) on the 1920 sheet and on a 1080 square. `SC_CLEAR` and the measured panel height are unchanged. The bar is still a root child of the same type, so a saved layer order keeps its ids.
- The grid's default backing on a scorecard is None (the bar is the backing); Light or Dark in the Sponsors panel puts a panel inside the bar.
- Instagram squares: the square page is deliberately not a `LayerRoot` (rule 4), so no block reaches it. The editor builds `sponsorLayer`, a `BlankCanvas` holding only the post's sponsor block re-seated at `scSponsorSlot(1080, 1080)` (same ids and backing), and each square draws it over its bar. Moving the grid on the wide post does not move it on a square; the Sponsors panel says so (`sponsors-squares-note`).
- `AdminSocialPost.jsx`: removed `nativeSponsors`, the effect that copied the first two default ids into `meta.sponsors`, the load-time fill, `sponsorFiles`, `applySponsorBlob`, `handleSponsorFile` and the two upload boxes; the Content panel now points at the Sponsors panel (`sc-sponsors-note`). `extraProps.sponsors` (passed to roundups, never read) is gone. `SponsorsPanel` lost its `native` branch.
- Posts saved with two uploaded logo files: nothing stored them. The uploads were `blob:` URLs held in `scorecardMatch`, which no saved template, draft or server row carries (`saveCurrentTemplate` keeps style, overlay blocks and layers only), so they never outlived a reload. A saved scorecard template opens with the grid seated in the bar from the club default. A logo that is not a club sponsor goes in under Sponsors in the club admin (then it is a tick in the panel), or as a picture block on the wide post.
- Proof: `verify_post_sponsors_browser.mjs` gained a scorecard section per layout (defaults in the grid, grid inside the bar left of the credit, no logo drawn by the layout outside the grid, six ticks give six logos in one row, the export copy carries it, both squares and the canvas carry six in the square's bar, panel notes). 56 pass; the 3 admin-screen checks (section 8) fail on this commit and on the previous one alike, so they are older than this change. Control against the previous commit: 35 fail, and the only scorecard checks that pass there are the `no page errors` guards. `shoot_sponsor_slots.mjs` now takes up to 6 sponsors, `SPLIT=1` shoots both squares, and the viewport is 1940 wide (1600 cut the scorecard's right edge off). SC1 to SC3 at `SPONSORS=1,2,4,6`, wide and both squares: 36 shots, 0 overlaps, logo count right on every shot.

## Association Socials: BetterPosts for a whole grade (v9.147.0)

Request: a super admin wants BetterSocials posts for a whole grade (WASTCA 2nd Grade, Applecross's competition), not one club's games, from one pasted link, in a "club" with no club behind it that can carry an association's own brand and be sold on later. Answers taken: home team named first with H/A kept as it is; one grade per post; Team of the Week is pure best 11 on points with an optional cap per club; no photos, club crests instead; one workspace per association; hidden from everything a club sees; super admin only for now.

- Both link shapes resolve on Cricket Australia's own feed with no club: `play.cricket.com.au/match/<id>` (the match detail names its grade and `round.id`) and `play.cricket.com.au/grade/<id>?roundId=<id>`. Confirmed live on 2026-11-20 against WASTCA 2nd Grade (5 matches a round, 13 rounds). A PlayHQ game-centre short code still cannot (different namespace), so it gets its own message.
- `services/social_competition.py`: `parse_competition_reference`, `resolve_round` (round by `round.id`, so day 2 of a two-day game comes with it), `competition_fixtures`, `competition_results`, `competition_totw` (+ `apply_club_cap`), `competition_potm`, `competition_lineups`, `competition_matches`. Labels are the club short name ("Western Suburbs Cricket Club" -> "WESTERN SUBURBS"); a club with two sides in the grade keeps each side's team name. The scorecard's `matchSummary.teams` has no owning club, so labels merge it with the top-level `teams` by id.
- `social_rounds`: `_rank_our_side`, `_result_row` and `_our_keeper_guids` take an optional `team_id`. The club path is unchanged (club TOTW suite 59/59 on both commits, POTM and results digest identical bar random ids).
- Found live: the WASTCA Applecross v Western Suburbs card came back with no `innings` on three reads in a row, then with them. `_round_cards` re-reads once and reports `skipped`.
- Found live, also affecting clubs: every club Results row had an empty margin, because the code read `matchSummary.result` and Cricket Australia sends `resultText`. Fixed in `_result_row` and the POTM match block.
- Found in a live probe: an ABANDONED match (status 4) counted as "not yet played", so a grade link with no round fell back to Round 1 in November. "Ahead" is now status 0, 1 or 2.
- Workspace: migration 392 (`services/association_workspace_ddl.py`, lifespan mirror), ORM column, `POST/GET /club-admin/super/association-workspaces` (writes core and socials subscription rows with explicit ids), `workspace_kind` on `/auth/me` and `/club-admin/settings`. Super admin page `pages/admin/SuperAssociationWorkspaces.jsx` (Open BetterPosts and Branding switch into the workspace), Better HQ item, admin shell banner.
- Editor: `CompetitionControls.jsx` (link box, PlayHQ notice, skipped note, lineup side picker, club cap); `RoundImportBox` and `TotwImportBox` take `competition`; workspace rows keep draw order rather than `sortByGrade`; help text per type; `compTeam` for featured sides.
- Layouts: neutral handling in FX1, FX3, FX4, FX5, FX6 and the six results layouts with a round record (RR1 to RR6 family), FX1 gains the home crest before VS; TOTW `Face` draws the player's club crest.
- Route access audit: identical output before and after (its existing failures are from the sandbox's newer FastAPI, not this change).
- Proof: `verify_association_socials.py` 60/60, control 7 pass (club checks and the two that behave the same) and 57 fail without crashing. `verify_association_socials_browser.mjs` 31/31, previous build 1 pass ("no page errors") and 30 fail. Club suites re-run on the new build: `verify_totw_browser.mjs` 80/80, `verify_results_live_browser.mjs` 27/27, `verify_fixtures_day_split_browser.mjs` 6/6. `verify_fixture_side_browser.mjs` times out at the same step on the previous build too (pre-existing).

## Association Socials: crest library, neutral winners, Team of the Week cap, background travels (v9.147.1)

Feedback from the first WASTCA posts: crests far too small to tell the teams apart; Final Score and Scorecard from a match link drew monograms (SV1, B1X) and stock blue and red panels; Wrap + Leaders said WON and LOST for an association that has no side, and listed one side's leaders only; Team of the Week set to 1 a club still showed three Western Suburbs players; crest backgrounds (white squares) should go, be kept for the association and reused; a background set once should hold across every design; and on Lineup the big watermark should stay WASTCA (with its strength slider) while the featured club's crest takes the hero spot.

- Why the scorecard had no crests: `build_team` read `team.logoUrl`, and a scorecard's team carries its crest on `owningOrganisation.logoUrl`. Fixed for clubs as well (an opponent not on BetterCricket now shows its Cricket Australia crest instead of letters).
- Why the cap "did not work": the server reorder was right, but WASTCA One Day Grade 4 had 8 clubs for 11 places, so three places had to come from past the cap, and the old reorder handed them all to the strongest club in rank order. Now the clubs take turns past the cap (`apply_club_cap` tiers), the pull says how many clubs it holds, a cap that cannot fill the team is greyed out with the reason, a cap picked before the pull is raised to `ceil(11 / clubs)` and pulled again, and a set make-up (`pickMakeup`) honours the cap as well (it ignored it before).
- Crest library: table `association_crests` (migration 393, `services/association_crest_ddl.py`, lifespan mirror). `clean_crest` clears only a plain background joined to the edge (the edge must agree on one colour for 70% of its pixels; pixels within 70 of it, by sum of RGB differences, are cleared from the edge inwards, with a soft edge), keeps white inside the crest, leaves a cut-out or full-bleed picture alone and trims to the crest. `crest_colours` reads the main and second colour the same way the teaser theme does, from the cleaned picture. Served at `GET /api/images/association-crests/{workspace}/{ca_org_id}?v=` (hard cached, `variant=original|cleaned|uploaded` for the library screen). `GET/PATCH /admin/social/crests`, `POST /admin/social/crests/{id}/upload` (workspace only; 404 for a club; PATCH reads `model_fields_set`).
- Editor: `CrestLibrary` in the Data step (list, Use the original / Take the background off, Edit and Replace through `ImageEditorModal`, colour picker with auto). Layouts: `Crest` and `rowCrest` in `round-templates.jsx`; FX1, FX3 and RR2 draw workspace crests bare and big; RR1 and RR7 have a neutral row (both sides, crest, score, WIN tag on the winner, the other side dimmed, margin at the right); RR2 to RR5 swap WON/LOST/DEF/LOST TO for the winner's tag or V. RR6 (Split, WON and LOST columns) is not adapted.
- Lineup watermark: `brandLogo` is the post's crest before the featured side replaces it.
- Background: seven keys join `socials_style` and `_SOCIALS_STYLE_KEYS`; `DEFAULT_STYLE_JSON` grows in snapshot order; the load normaliser keeps the browser's value for a key the stored style lacks.
- Found while testing: the workspace scorecard rolled back after a swallowed `merge_logs` error and stranded the workspace (`MissingGreenlet` on the next read). `rollback_keeping` now keeps `workspace` too.
- Proof: `verify_association_socials.py` 89/89 (crest fetch stubbed with crests on white squares; Kalamunda's host down). Control on v9.147.0: 60 pass, 34 fail, exactly the new checks, no crash (the harness now refreshes the workspace after a failed step). `verify_association_socials_browser.mjs` 61/61; v9.147.0 build: 39 pass, 22 fail, exactly the new checks ("no OPPOSITION heading" is a guard paired with "leaders from both sides"). Club suites on the new build: `verify_totw_browser.mjs` 80/80, `verify_results_live_browser.mjs` 27/27. Not run: a 390px pass on the Data panel (the crest library is in the full editor only), and real Cricket Australia crests (the sandbox cannot reach the CDN), so the clean-up was judged on drawn test crests only.

## Association crest cut-outs that keep their lettering (v9.147.1.1)

Reported from the first WASTCA Round 6 fixtures: the cut-outs looked terrible on some crests. Subiaco Marist's maroon lettering came out thin and hollow, Western Suburbs' grey lettering all but vanished, North Perth's maroon crest sank into the dark post, and High Wycombe's wide banner logo was unreadable.

- Hollow letters had two causes. The edge pass faded pale pixels instead of taking the white out of them, and it reached only the outermost ring, while anti-aliasing runs two to three pixels deep after the picture is shrunk. Its alpha also assumed every crest colour sits a fixed 140 from white, when maroon sits about 585 away. Now each edge pixel within three pixels of the edge-joined background (one pixel round a cleared hole) takes the strongest crest colour within two pixels, with alpha `d / d(that colour)`. The white inside letters (the holes in O, A, R) is cleared when it is 6 pixels up to 0.3% of the picture. Smaller flecks are resampling overshoot where two crest colours meet, and clearing them punched holes in a pale shape.
- Dark lettering on a dark post is not a cut-out fault: the white was carrying it. `_edge_would_vanish` measures a four-pixel band along the outline (the outermost ring alone read thin lettering as light), and a quarter of that band under luminance 0.08 gets the white die-cut edge (`with_white_edge`: grow the alpha about 3.5% of the size, cut hard, 0.8px blur). In the test crests, the dark ones scored at least 0.5 and the bright ones under 0.1.
- `cut_style` and `clean_version` (migration 394, `STATEMENTS_394`; 393 now runs only its table). A pull re-cleans kept crests from `original_png` when `clean_version < CLEAN_VERSION`, bounded by `MAX_NEW`, without fetching. Upload, Original and hand colour are untouched. The library's toggle became Auto, Cut out, White edge, Original. `_make` no longer cleans twice (about 0.35s a crest saved).
- Not fixed: High Wycombe's banner logo is wide with tiny text, so it stays unreadable in a square crest box whatever the background. Upload a crest for it in the library.
- Proof: `verify_association_socials.py` 99/99 (Bentley's test crest is now navy so the automatic white edge is tested, with letter-hole, white-disc, no-fringe and re-clean checks). Control on v9.147.1: 7 fail, exactly the new checks. `verify_association_socials_browser.mjs` 63/63. Judged by eye on a sheet of drawn test crests (original, cut out, white edge, auto) on a dark post. Real WASTCA crests were not available in the sandbox.


## Podcast run sheet for Association Socials (v9.148.0)

Asked for by the hosts of a round review podcast (Sam and Shay) who cover three competitions (North, South, East) from an association workspace. Their Word template has Episode Details, seven segments (Opening, Around the Grounds, Stats Corner, Awards, Club Spotlight, an optional Guest, Looking Ahead), a Sunday night prep list per host and an Episode Close. They wanted to paste one match link per competition on Sunday night and have the details pulled.

- Page `/admin/podcast` (`AdminPodcastRunSheet.jsx`, inside `BetterSocialsLayout`; sidebar item and workspace banner link in a workspace only). Each template item is a notes box with suggestion chips from the pulls; a click adds the suggestion to the notes. Autosaves (900 ms debounce, PATCH with only the episode's fields). Copy as text and Print (a clean printable page in a new window) use the same item list.
- Pull (`GET /admin/podcast/pull?q=`): results with a margin read as runs or wickets (one wicket counts as 12 runs, only to order "closest"), best innings and bowling per innings, performers by player-of-the-match points, milestones (50, 100, five-for, hat-trick from `hatTricks`, four or more dismissals in the field), catches and run outs with the clip address when Cricket Australia filmed them (about 40% of batting rows carried a highlight in a live WASTCA sample), the grade ladder, upsets (winner 3 or more places below the loser on the current ladder), the next round's fixtures with a suggested match of the round (smallest sum of ladder places).
- Found in a live pull: team sheets carry no `playerShortName`, so the first cut named catchers "H Saunders". The short-to-full map now reads the side's own batting, bowling and fielding rows. Names typed all in lower case ("sourav goyal") read in title case.
- Table `podcast_episodes` (migration 395, `services/podcast_ddl.py`, lifespan mirror): `data` JSONB holds competitions (with each pull), hosts, timings, notes and checks; `archived_at` instead of a delete.
- Proof: live pull of WASTCA 2nd Grade Round 4 (five results, Dhillon Simar 178, Sourav Goyal 7/49, two filmed run outs, Round 5 match of the round Swan Valley v Bedford Morley). `verify_podcast_run_sheet.py` 42/42, control 3 pass and 39 fail with no crash. `verify_podcast_run_sheet_browser.mjs` 29/29 on the real Round 4 pull and on the inline round, 390px without sideways scroll. Route access audit passes.

## Performance Tracker and Round Review posts (v9.149.0)

Asked for straight after the podcast run sheet shipped: the hosts wanted posts made from it, then asked for it to be a "Performance Tracker" instead, an easily read page of the round that they could take out of the platform and turn into a run sheet themselves.

- The run sheet's segments, hosts, timings, episode numbers and predictions are gone. The page (`/admin/performance`, `/admin/podcast` redirects) shows At a glance (player of the round, highest score, best bowling, biggest win, closest match, upsets or why there are none), Results per competition with each match's leaders, Top performers (batting, bowling, all-round points, a competition filter), Milestones and moments (filmed catches and run outs link to the match), Ladders, Next round with the match of the round, and Notes. Copy as text, Download (`round-N-performance.txt`) and Print all use `roundText`.
- Routes moved to `/admin/performance/*` (`rounds`, not `episodes`). Table `performance_rounds` (migration 396, `services/performance_ddl.py`, lifespan after 395's list). The last statement copies `podcast_episodes` rows across by id when that table exists (`to_regclass`), guarded by `NOT EXISTS`, so every boot is a no-op after the first; `recording_date` becomes `round_date`, `episode_no` is dropped.
- Round Review post type (tab `review`, association only): RV1 Round Wrap (headlines, editable, optional call to action), RV2 Top Performers (top five scores and bowling with club crests, side by side on a square post and stacked on a tall one), RV3 Player of the Round (pick any performer; crest large), RV4 Match of the Round (one card per competition, centred, a lone card grows). Data step `RoundReviewControls` picks the round and types the words; figures are only ever the stored pull. The tracker's Make posts opens `/admin/social-post?type=review&round=<id>`. Phone quick-post has the same panel. Sponsor strip as the team of the week (`slotTW`), parts family `REVIEW`.
- The pull gained `team_id` on innings, spells and performers, `home_id`/`away_id` on results and fixtures, and `crests` (through the workspace crest library; a club would get Cricket Australia's address).
- Proof: live WASTCA 2nd Grade Round 4 pull with crests (all reachable). `verify_performance_tracker.py` 46/46; v9.148.0 control 4 pass, 42 fail, no crash. `verify_performance_tracker_browser.mjs` 35/35 on the real pull and on the inline round. Route access audit passes. Posts checked by eye on the real round.

## Round Review crests read from the crest library live (v9.149.2)

Reported on PSWL South A Round 7: Applecross, Willetton Crows and Kardinya Lakes showed letters on Top Performers although Applecross was in the crest library beside the post.

- Cause: that competition was pulled under the podcast run sheet, before pulls stored `team_id` and `crests`; the round's copy carried neither, so every side in it had no crest. Separately, a round kept the crest addresses of its pull, so a later change in the library (white edge, upload) never reached the posts.
- Fix: the pull also stores `clubs` (team id to `{id, name}`, read from the round's scorecards as well as the grade list). The tracker and the posts load `GET /admin/social/crests` and `crestLookup` reads the library by club id, then the stored address, then by club name (the side's name starting with the library's club name, longest first) for a round pulled before crests were stored.
- Proof: real PSWL South A Round 7 pull, and the same pull stripped to the old shape. `verify_performance_tracker_browser.mjs` 41/41; the v9.149.0 build fails exactly the 4 new crest checks. `verify_performance_tracker.py` 47/47.

## Tracker: season leaderboards, season and career milestones (v9.150.0)

Asked for: match and career milestones from play.cricket.com.au ("PSWL has all its data there, so it can be trusted as gospel, though not for every competition"), season milestones (100 runs, 10 wickets for the season), and leaderboards for each competition and across them all.

- Found live: `/participants/grades/{grade}/batting|bowling|fielding-statistics` with no season id returns the whole grade's season totals, each player with their club (98 players for PSWL South A, one call). The club list without a season id is the club's career: Applecross holds 1,686 players (one shows 443 matches). It pages at 100 (limit 500 or 1000 is a 400) and has no name or player filter, and a player read 403s, so a career is a club scan. Stats ids equal scorecard participant ids (checked on Isuri Wijesinghe).
- Leaderboards: most runs, most wickets, most catches, highest score, best bowling, top 10 per competition and for all competitions added together. Season milestones at 100 to 1,000 runs, 10 to 50 wickets, 10 to 20 catches; career at every 50 games, 1,000 runs, 50 wickets and 50 catches.
- Career reads: started by the season call for clubs with a player in the round, one club at a time, 0.25s between pages, at most 16 clubs and 80 pages a club a run, Stop switch between clubs, `status` fetching/ready/error/stopped with a 30 minute stale guard. Live on PSWL South A Round 7: six clubs read in under three minutes, season reading in 1.9s.
- Live result: six season milestones (Isuri Wijesinghe past 200 runs, five players past 100), no career milestones that round (Wijesinghe is on 97 games, 2,248 runs at Applecross).
- Proof: `verify_performance_tracker.py` 65/65, v9.149.2 control 48 pass and 17 fail (exactly the season checks), no crash. `verify_performance_tracker_browser.mjs` 47/47 on the real PSWL pull and season reading, 41/41 inline (which covers the pending career note). Route access audit passes.

## Leeming Spartan requests on Result · Classic (v9.150.1)

Asked for (Leeming Spartan, Nov 2026): separate switches and strengths for the layout's dots, stripes and grain and the background's diagonal lines (the one switch never touched the lines, which belong to the Gradient and Clean backgrounds, not the layout); the full club name in the C4 header with a short one by the score; the season from the match rather than a fixed 2025-26; an opacity for a picked panel colour; and the two panels lining up on day one of a two-day game.

- Textures: `PostLookContext` carries `dots`, `stripes`, `grain` strengths (a multiple of the layout's own, 0 off, at most `MAX_FINISH` 4). `Halftone`, `Stripes` and `GrainSVG` read them through `finishOpacity`. The background lines are `DiagonalLines` in `SocialBackgrounds.jsx`, set by `SocialBackground`'s `linesStrength` prop; `LINED_BACKGROUNDS` lists the variants that draw them, and the Lines row shows only for those. The editor holds `bgFinish` (`bs_social_bg_finish`, `socials_style.bg_finish`, a saved template's `bgFinish`); a kind that is absent follows the old `bgTexture` switch, so an older style or template opens as it did. `texture` (the layout's own art, rule 78) is now "any of the three on".
- Name by the score: C4 text part `c4ScoreName`, empty means the club name, so the "Club names without Cricket Club" switch still drives both names when it is not set.
- Panel opacity: a new part kind, `alpha` (`alphaPart(key, label, group, of)`, read with `pcAlpha`), tied to the colour part it acts on. C4 has `c4PanelAlpha` for `cardBg`. With no strength set the colour is drawn exactly as picked; on Auto the slider is disabled and says to pick a colour first. `probe_layout_parts` checks an alpha part with its colour picked.
- Season: `cricketSeasonOf` in `AdminSocialPost.jsx` (July to June). The Final Score and Player of the Match imports set `match.season` from the match date; an empty Season field prints the current season, and so do the Announcement defaults.
- Two-day panels: `PerfPanel` leaves out a group with nobody in it (and still draws both headings when both are empty, the sample state). The empty BATTING heading on the side that had not batted pushed its bowlers 41px below our batters.
- Not changed: a day-one post still prints WINNER and WIN off the score so far. The club types its own band text ("STUMPS - DAY ONE").
- Proof: `frontend/verification/verify_leeming_feedback_browser.mjs` (production build, API stubbed, reads the export node): 29/29. The v9.150.0 build: 9 pass, 20 fail (exactly the new controls, the 41px offset, the 2025–26 season, and the 390px check that needs the new panel); the 9 that pass are guards. `probe_layout_parts.mjs` baseline on v9.150.0 then check: every layout byte for byte with no parts; the one failure (`RR6.rr6LiveTitle`) fails the same way on v9.150.0.

## Tracker made readable, and a post for every section (v9.151.0)

Asked for: "the milestones are a mess"; more collapsible sections, toggles and filters for several grades; no forced North/South/East, add a grade and name it from its link; and a social post for each section.

- Page rebuilt around sections that fold (remembered per browser) with one grade filter bar on top. A new round has no grades; "Add grade" pulls the pasted link and names the grade after Cricket Australia's (PSWL South A). Grade names, links and Pull again sit in a folded list; each grade's state shows on one line.
- Top performers: tabs Batting, Bowling, All-round, Fielding (filmed catches and run outs under Fielding). Season leaderboards: one tab per board, ranked over the shown grades in the browser from the season call's new per-player `players` rows (the old player count under that key is gone; nothing read it). Milestones: one row each (crest, name, club, the mark, the figure, where), toggles for In the match, Season, Career and for Batting, Bowling, Fielding, Games, with counts; career marks first, then hundreds and hat-tricks, five-fors, season marks biggest first, fifties. Season and career milestones now carry `scope`, `stat`, `mark`, `value`, `club_id`.
- New layouts: RV5 Results, RV6 Season Leaders (board picked), RV7 Milestones (kinds and stats picked), RV8 Ladder (grade picked), RV9 Next Round (byes named, match of the round lit). Every layout takes the grade chips. The Data step shows only the controls the open layout uses.
- Crests on season and career rows fall back to the crests stored on the round's own pulls when the library does not hold the club yet.
- Proof: live PSWL South A and South B Round 7 pulls and their season reading (98 and 131 players, ten season milestones, twelve clubs' careers read). `verify_performance_tracker.py` 69/69, v9.150.0 control fails exactly the 4 new checks. `verify_performance_tracker_browser.mjs` 59/59 on the merged build; no control run, because the screen it drives was replaced wholesale and the old one has none of its hooks. Route access audit passes. Posts and the 390px page checked by eye.


## Design effects: frames, colour splash, cut-out effects, text styles, textures (v9.154.0)
- Asked for: Canva-level design tools in BetterSocials, from reference posters (Portugal v Norway with players in V-based shapes, a Raptors "GAMEDAY" stack, a red-and-black Liverpool collage, a brush-stroke player poster). Black and white except picked colours, tuned with sliders; photos in frames; masking and clipping; other poster styles. Must work in Association Socials too.
- New Effects tool in the rail (`effects`, icon `sun`) and an Effects button on the selection bar. With nothing selected it offers the design starters (`matchday`, `gameday`, `colourpop` in `BLANK_STARTERS`), which `addMany` on top of the post; the Blank tab never auto-applies starters any more, so this is the only place they show.
- Frames (`FRAMES` in `designFx.js`): polygons in 0..100 shared by the clip-path and the SVG outline, a seeded torn edge, a brush-shaped `mask-image`. Pop out draws the photo twice: clipped to the frame, and clipped to everything above the frame's `pop` line inside a box `popOut * h` taller. Only a cut-out shows the effect. `crop {x, y, z}` is a translate and scale of the img; double-click enters adjust mode in `BlankCanvas` (drag pans, wheel zooms, Esc ends; leaves when the selection moves).
- Photo looks: one pixel pass (`applyPixels`): brightness, contrast, saturation, then tone (mono, duotone, tint), then splash keeps pixels whose hue is within `range` of a kept colour, eased over `soft`, weighted down on greys and near-black or near-white where hue means nothing. Pictures are shrunk to 1600px first. A cross-origin picture that taints the canvas falls back to the original, and the eyedropper says so.
- Cut-out effects: outline is eight hard `drop-shadow`s, glow two blurred ones, plus a drop shadow; all survived the real PNG. Motion trail repeats the picture behind with falling opacity, optionally as a flat silhouette (`fx.silhouette`, made by the same pixel pass). The faded copy is `insertCopy` 1.5x, mono, opacity 0.22; on a built-in layout its stack position is set the next render through `pendingMoves`, because `stackIds` does not hold the new id yet.
- Text: `-webkit-text-stroke` with `paint-order: stroke fill`; 3D block is up to 60 one-pixel text shadows; echo draws a hidden in-flow copy for size plus N absolute copies, the filled one painted last. `itemBBox` grows with the echo so selection and alignment cover it.
- Textures are seeded SVG (`brushPaths`, `splatterPaths`, `speedPaths`, `tornPaperPaths`, `burstPaths`, `grungePaths`, `halftoneDots`); `seed` keeps editor, preview and export identical.
- Proof: `verify_design_effects_browser.mjs` 43/43 on the production build; the v9.153.0 control fails 30. Kept red stayed `[225,6,0]` and blue went grey in the PNG; V base corner clipped; outline white 6px outside the body and absent 70px away; brush painted in the accent. Starters exported at 2x and checked by eye.

## Match Cards (RR8): a results post on the club's photo, live chases told as a sentence (v9.154.1)

Asked for (November 2026, a club's own results graphic as the reference): a Results template whose background is a photo the club uploads, a layout that works for games in progress as well as results, and colour for wins and losses.

- **Layout.** `social/results-cards-template.jsx`, `ResultsCards`. Heading (a kicker, the title word, the date), one card per row, the club crest bottom left and the sponsor grid bottom right under a "Proudly sponsored by" label (drawn only when the grid holds logos, `sponsorCount`). `cardsGeo` is the one geometry; `rr8SponsorSlot` reads it and widens with the logo count, anchored right, so RR8 is on the `pickSponsors` reseat list. Up to 4 rows (square), 5 (portrait) or 7 (story) go one per row, more go two across. Card type is scaled from what the tallest card must hold (kicker, headline, 0 to 2 innings, a performers line) against the real card height; every line is `flexShrink: 0`, because centred flex content that shrinks hides an overflow from `scrollHeight`. Headlines share one size (`useSharedFit`, re-measured on `loadingdone`) and sit at line height 1.12: at 1.02 the face's descenders ran 2px past an `overflow: hidden` box.
- **Story.** `social/matchStory.js` (pure). Finished: winner plus margin ("3RD XI WIN BY 95 RUNS"; a loss names the opposition). In play: when the side batting first is all out and the other has not batted, "X NEED runs+1 TO WIN"; mid-chase "X NEED target-runs TO WIN"; first side still batting "X BAT FIRST"; anything it cannot answer (no batting order and both sides scored) "MATCH IN PROGRESS". With no batting order, the one side with a score is taken as first. A tie, draw or abandoned game is "NO WINNER" (a text part), because a roundup row cannot tell them apart. Tone (`win`, `loss`, `live`, `none`) colours the card edge and the tag; a workspace row (`neutral`) is never a win or a loss.
- **Photo.** The club's photo is the existing custom background (Style, Your backgrounds). With a club photo the editor drops the layout's own fill by default, so RR8 draws its own wash (`Photo wash` layer, a panel so it is not texture-gated), colour and strength as parts (`rr8WashColor`, `rr8WashAlpha`; the strength counts only once the colour is picked, like every alpha part).
- **Row fields.** `_result_row` adds `battedFirst` (`_first_batting_side`: `inningsOrder`, then `inningsNumber`, then the card's own order), `usOvers`/`themOvers` (whole overs as "40", not "40.0") and `teamLabel` (`_team_label`: "Willetton 1st XI" to "1ST XI"); both club pulls add the row's own `round`, uppercased. Each key is left out when the card cannot answer it. The editor shows a "batted first" select and the two overs inputs on each row for layouts with `hasInnings`, and a note that the layout is made for the club's photo.
- **Parts.** Family RESULTS. Shared keys only where the meaning is exact (`title1`, `roundColor`, `winColor`, `lossColor`, `badgeColor`, `cardBg`/`cardAlpha`); the title colour, team names, scores and performers line take `rr8*` keys because RR1 to RR7 use `title1Color`, `nameColor`, `statColor` and `subColor` for different elements. In `AFL_HIDDEN_TEMPLATES` (overs and chases) and `NO_COMPETITION_TEMPLATES`.
- **Proof.** `frontend/verification/verify_results_cards_browser.mjs` (production build, API stubbed, a generated stand-in photo, reads the export node): 40/40; the v9.153.0 build (before RR8) fails 32 and the 8 it passes are guards (post sizes, no page errors, the existing live pull and photo plumbing, no sponsor heading with no sponsors). `backend/verification/verify_results_cards_rows.py` (pure, the real `_result_row` and both pulls): 18/18; v9.153.0 (before RR8) fails the 10 new-field checks and prints the same OLD-KEYS digest, so every older key is byte for byte. `probe_layout_parts.mjs` adds RR8 with zero new FAIL (`RR6.rr6LiveTitle` already fails on v9.153.0: the fixture has no live row). `verify_parts_all_browser.mjs IDS=RR8` 6/6, `shoot_sponsor_slots.mjs RR8` at 1 and 3 logos: 0 overlaps. `verify_results_two_day_round.py` 19/19, `verify_result_performers.py` 11/11, `verify_association_socials.py` 99/99.


## Design layouts, squad collage, layout photo looks, colour splash in Lab (v9.155.0)
- Asked for: the starters as real templates across the platform; the five reference posters (Nations League MATCH DAY, teal GAME DAY flyer, a torn-poster squad collage, a stacked GAMEDAY poster, a brush-stroke player poster) built as closely as possible; a multi-hero layout that rearranges by count and can be reordered; effects on the photos inside built-in designs; colour splash sliders that respond across their range; research on tools for recreating templates from images and on other clubs' templates.
- Layouts DL1 to DL9 in `design-templates.jsx`; the block starters and their Effects-panel gallery were removed. Match Day V moved from a dark ground to the reference's pale striped paper with dark type and icons; the hero is cut out of the V panel's top (`popOut`), the opposition crest fills the other panel, and the club crest stands where the V points meet (names keep clear of it).
- Squad Collage rows by count `{1:[1],2:[2],3:[1,2],4:[2,2],5:[3,2],6:[3,3],7:[3,2,2]}`, back row tallest, middle of a row of three lifted 8%. Priority: back row middle, then its sides, then later rows; drawn back to front.
- Layout photo look: the props' photo URLs are processed with one look and swapped in before the layout renders; `mapPhotos` is applied to the layout props and to per-page props (round chunks). Baked edge: outline is a silhouette stamped round a circle of radius w, glow is three draws with `shadowBlur`.
- Colour splash: old hue-only curve on flat swatches jumped from nothing to the whole kit between Range 0 and 10, then barely moved from 30 to 100 (measured with `scratch splash_curve.mjs`); the Lab version brings in highlight about 30, shadow about 45, orange about 60, never blue below 90, and Softness 100 at Range 20 keeps 84% of the shadow where Softness 0 keeps none.
- Proof: `verify_design_effects_browser.mjs` 97/97 on the build; control on `origin/main` 59/38, the 59 being the v9.154.0 effects main already has plus no-error guards and paired controls. `verify_post_designer_browser.mjs` 122/8 on both trees (same 8, pre-existing); `verify_association_socials_browser.mjs` 63/63.
- Research notes for the next person recreating a reference poster: Figma MCP is the accurate path when the reference is a layered Figma file; otherwise decompose to a layer spec first, render through the real export, and compare with SSIM on blurred greyscale plus a side-by-side. `@imgly/background-removal` (the cut-out library BetterPosts ships) is AGPL; that licence question is open with the owner.


## Eleven more design layouts and club favourites (v9.156.0)
- Asked for: as many more layouts as possible, and a way for clubs to tag favourites that move to the top of each post type's layout list.
- Layouts from the research's recurring formats that fit existing post types: signing stamp, quote card, birthday, injury or availability update, countdown (announcement); stat hero (motm); coin toss (toss); big number (milestones); oval (totw); split final (result); numbered list (lineup). Ladder, head to head and stat leaders were left out: no post type carries their data yet.
- The Oval places n players at `ovalSpots(n)`, evenly round an ellipse from twelve o'clock.
- Favourites ride the club's `socials_style` blob, saved by the existing debounced settings PATCH, so they need no table. The server check lifts `_SOCIALS_STYLE_KEYS` and `_sanitize_socials_style` out of `club_admin.py` with `ast` and runs them (the pinned backend packages do not build in the sandbox): the key survives; on `origin/main` it is stripped.
- Proof: `verify_design_effects_browser.mjs` 152/152 (all twenty DL layouts at three sizes, star order, the PATCH body `favourite_layouts: ['DL9','DL2']`, a stored list on load, an unknown id ignored, unstar restoring the order). `verify_post_designer_browser.mjs` 122/8 with the same pre-existing 8 as `main`; `verify_association_socials_browser.mjs` 63/63. Layouts shot at square, portrait and story with a real cut-out on every player.


## Ladder & Leaders post type: Ladder, Head to Head, Stat Leaders (v9.157.0)
- Asked for: ladder, head to head and stat leaders layouts. None of the existing post types held the data, so they became a post type of their own.
- Data: `api.bsTeamLadders()` (one entry per club team with its grade's ladder views, rows carry rank, team_name, logo_url, is_club, stats), `api.adminListSeasons()` (newest by `year` is the default leaders season), and the club leaderboards with `limit 10` (batting `minRuns 1`, bowling `minWickets 1`). Head to Head deliberately reads the ladder only, so it works without BetterIQ; the IQ dossier's past meetings were not used (paid module, different scope).
- Proof: `verify_design_effects_browser.mjs` 181/181 on the build; on `origin/main` (v9.156.0) exactly the 24 new checks fail. Requests on the wire: `/leaderboard/batting?...season_id=s2` with no grade by default, `/leaderboard/bowling?...grade_id=g1&season_id=s2` after Wickets and the grade, no `season_id` for All time. Ladder of twelve with the club 11th draws ten rows with our row replacing the 10th. Post designer suite 122/8, same pre-existing 8 as main; Association Socials 63/63. Exports checked by eye with a realistic ladder and leaderboard.


## Past results against the opponent (v9.158.0)
- Asked for: past results against the opponent on Head to Head and the other layouts. Applied to every design layout that features one opponent (DL1, DL2, DL8, DL9, DL20, DL3, DL19, DL16, DL22); the roundups have many opponents and the built-in pre-v9.154 layouts were not edited.
- BetterIQ's `_head_to_head` was not reused: it is the paid module, it scopes games by season owner (so a fixture the opponent synced first is missing) and reads `games.result` (written from that first club's side). The new service fixes both for this use. IQ's own query is on the ownership audit's backlog already; not touched here.
- Same-club merge: a game carrying the opponent's org id and a hand-typed one naming the club were two candidate keys with equal scores, so the matcher refused to choose (found on the first real-Postgres run). Name keys whose core tokens equal one org-keyed club now join that key.
- Proof: `verify_social_head_to_head.py` 13/13 on Postgres 16 with the shipped route body (first run caught a `str` passed for a DATE parameter); control 2/11. `audit_game_ownership_reads.py` and `audit_route_access.py` print the same with and without the change (their failures are pre-existing). Browser `verify_design_effects_browser.mjs` 198/198: the request on the wire (`opponent=Subiaco-Floreat`, no grade; `opponent=Rival%201` from the ladder), the strip on seven layouts, off switch, a never-played club drawing nothing, Head to Head's three past rows and record. Association Socials 63/63; football build compiles.


## Past results on the Fixtures and Results roundups (v9.159.0)
- Asked for: the past results on the Fixtures and Results roundups too. Every built-in roundup layout (FX1 to FX6, RR1 to RR8) and the two Echo layouts.
- Service split into `_club_games` (one read of the club's games, sided and keyed) and `_record` (one opponent); `head_to_head_many` serves a round with one read. The batch route is a GET with paired `o`/`g` lists so a capability held at View can read it (a POST would be refused for View).
- Headline layouts draw their first match as a feature outside the row loop; the first browser run caught both (FX5, RR4) with no chips on the Subiaco row.
- Proof: `verify_social_head_to_head.py` 19/19 on Postgres (v9.158.0 control: exactly the 6 batch checks fail); ownership and route audits unchanged. `verify_design_effects_browser.mjs` 220/220: one GET for the round with each opponent once and no grade, each row's grade when narrowed, chips on the one row with history in all sixteen roundup layouts and on no other, off switch. Post designer 122/8 (same pre-existing 8); Association Socials 63/63; football build compiles. Exports checked by eye.


## Past results on the older built-in layouts (v9.160.0)
- Asked for: past results on the older built-in layouts too. Those draw their own way (T1 to T13, C2, C3, C4, RS1 to RS9, each different), so rather than edit each, the record is a data block the Content switch places above the layout's sponsor slot (`sponsorSlotFor`; a header slot puts it 96px above the foot). It can be dragged and given a dark, light or no backing, and it is also in Club data for any layout.
- Proof: `verify_design_effects_browser.mjs` 248/248, incl. six older layouts (T11, T1, C4, RS1, C2, C3): nothing before the switch, the record on the exported node after, off again; the request for the typed opponent; a never-played club marked in the editor and absent from the export; the block in Club data. Post designer 122/8 (same pre-existing 8 as main); Association Socials 63/63; football build compiles. Placement checked by eye on six layouts; on C2 and C4 it sits near the date row and the performers box and may want dragging.


## Past results strip placed higher on Toss and Result · Classic (v9.160.1)
- Asked for: move the strip higher on those two. Measured each at three sizes from the export node: Toss has a clear gap from FIRST to the date row (762, 962 and 1300px tops); Result · Classic's boxes are 18px apart everywhere, so `C4_FinalScore` takes `pastRoom` (76px spacer after the score row, only while a strip is on) and the strip sits at 312.
- A text-only overlap check passed on the old C4 spot (it covered the empty performers box, not text); the added check that the strip ends above the panel's top failed on v9.160.0 and on the first new spot, which led to the spacer. Proof: browser check 257/257 (v9.160.0: the 3 Toss and 3 panel checks fail); post designer 122/8 with the same pre-existing 8, so C4 without a strip is unchanged.


## Existing strips moved on Toss and Result · Classic (v9.160.2)
- Asked for: move strips already placed to the new spot. Done on open, in the editor, for a strip still exactly at v9.160.0's default (square: Toss y 884, Result · Classic y 782); a dragged one is the club's choice and stays. Saved templates are not rewritten on the server; re-saving keeps the new spot.
- Proof: browser check 260/260 with saved templates at the old spots and one dragged; v9.160.1 control fails the two move checks (884, 782) and passes the dragged guard.

## Club Colour backgrounds, Match Day V colours, tidier panels (v9.164.0)
- Asked for: DL1 was pale, ignored home and away colours, and the Effects preview showed a different photo; Effects and Brand panels too busy; the noisy backgrounds unpopular; backgrounds after five reference posts (flat colour, paint wash, studio floor, colour glow) and an NFL airbrushed glow grid.
- Backgrounds: `SOCIAL_BACKGROUNDS` entries can carry `retired: true` (hidden from the picker unless the post is on it; still render). New group 'Club Colour' (9 keys) exported as `CLEAN_BACKGROUNDS`; `LIGHT_BACKGROUNDS` (4) switch dark mode off when picked. For a clean ground the editor's default veil is 0 and the layout pattern off (`bgTintEff`, `bgTextureEff`).
- DL1: `homeColour` = `orgAccent(settings)`, `awayColour` = `crestColour(opponent.logo)`; ground is a 100deg split of both darkened; parts dl1UsFill, dl1ThemFill, dl1Paper (one flat ground). Hero no longer runs `keptLook`.
- Effects photo: `layoutPhotoSrc` follows the same order the layouts draw (heroImage, announcement, MOTM, featured template player, POTM, first collected photo). Eyedropper canvas carries `data-src`.
- Panels: Brand sections fold (`bs_brand_open` localStorage), Effects frame and text extras behind `More`. Suites that open those panels set `bs_brand_open` open in an init script.
- Proof: verify_design_effects 270/270; control on v9.163.0 fails the 9 new checks. post_designer same 8 pre-existing fails; association 63/63; leeming 29/29; parts_all 372/372; post_look 28/30, the 2 fails read the `bg-texture` switch removed in v9.150.1 (pre-existing).

## Minimal layouts DL24-DL29 (v9.165.0)
- Asked for: minimal layouts to go with the Club Colour backgrounds ("minimalistic posts ... effects on the images and simple layouts being powerful and clean").
- `social/minimal-templates.jsx`: DL24 Clean Match Day (lineup, hero player, past strip), DL25 Clean Final (result, past strip), DL26 Clean Spotlight (announcement, alias C1), DL27 Clean Spotlight (motm, alias C3), DL28 Clean Fixtures and DL29 Clean Results (row form chips). Root is `palette.primary` (veiled to clear over a clean ground); every mark is the post's ink, because a Club Colour ground is the accent and accent type would vanish on it. One extra part, `mlHighlight`, Auto = ink. No texture layers; photos have no `fx`.
- The big word is sized from its length (0.62 em a letter) rather than AutoFitText, which did not shrink one long word to the width ("MATCH DAY" ran off the left).
- Swoosh: the white ellipse was a filled field from y 700 that swallowed white words at the foot; it is now a 40px band from y 968.
- Proof: verify_design_effects 296/296; control on v9.164.0 fails 15 (tiles, texture and photo checks on DL24/26/27, word fit, Swoosh). post_designer same 8 pre-existing; association 63/63; leeming 29/29; parts_all 372/372; post_look 28/30 (pre-existing `bg-texture`).

## Ladder crests and columns (v9.166.0)
- Reported: the DL21 Ladder's PTS and NRR ran together ("480.969" was 24 and 80.969, "24-0.07" was 24 and -0.071) and every row drew a monogram, our own included, while the club crest loaded in the corner.
- Cause, crests: rows carried only Cricket Australia's `owningOrganisation.logoUrl`, usually empty or a 404. `routers/ladders._use_stored_crests` now swaps in the crest a club keeps with us, matched by organisation id only (case-insensitive), not for an archived club; our own row gets ours. Rows also carry `org_id` and `ca_logo_url`. Runs for the admin and public ladders. Pure read.
- Cause, columns: every figure column was a fixed 92px at the team-name size. Widths now come from each column's longest entry; figures are 0.9 of the row size; no slanted clip on the lit row. Monograms skip grade words (`mono` in design-templates-3.jsx). DL22 now prefers `team.logo` for our side.
- Proof: backend/verification/verify_ladder_crests.py 8/8 on real Postgres; v9.165.0 control fails the 3 swap checks. Browser 303/303 (section 4n measures every figure's text box against its column); v9.165.0 control fails the overlap and own-crest checks (and the stored-crest check, but only for a missing `data-ladder-crest` marker). post_designer same 8 pre-existing; association 63/63; parts_all 372/372.

## Head to Head and Stat Leaders tidy-up (v9.167.0)
- Asked for: "do the same" as the Ladder (v9.166.0) for DL22 and DL23.
- DL22 bars: the old `share` for a lower-wins stat was `(mag - v + 1) / mag`, which is 2 for a side on 0 when the other has 1: the LOST bar ran twice full length over the label. Net run rate was sized by `abs(v)`, so -1.5 beat +0.3. `h2hShares(st, a, b)` (exported) scales counts from zero and lower-wins or signed stats (`signed: true` on NRR and quotient) across the two values, 0.06 to 1, better side longer.
- DL22 crests: theirs is `them.logo_url` (the stored crest from v9.166.0); Match Info's `opponent.logo` only when its first word matches the ladder row's name; initials from the ladder row. Figures sit in a fixed `figW` slot.
- DL23: figure and detail columns sized to their longest entry, per-aspect row height and type.
- Proof: browser 316/316 (section 4o reads bars and figures by position, so it runs on a build without the new markers); v9.166.0 control fails the LOST overrun, NRR sign, wrong initials and Stat Leaders column checks. post_designer same 8 pre-existing; association 63/63; parts_all 372/372.

## Figures breaking in a downloaded post, text fit sweep (v9.169.6)
- Reported: an exported RR7 (Results with top performers) showed "38" with "(40)" on the line below, on top of the next player; "TWENTY20" clipped to "TWENTY2"; margins cut to "BY 1 WICKE…".
- Cause: modern-screenshot copies every element's measured width AND height onto its clone as pixels (`ignoredStyles` keeps them out of the default diff, so they are always copied). A box is then exactly as wide as its text was on screen; a device that draws the text a fraction wider (phones) wraps it inside the fixed width, and the fixed height lets the second line fall onto the next row. Chromium on the same machine never shows it.
- Fix: `exportImage.releaseTextBoxes` (onCloneNode) gives every clone without an inline width or height `auto` back (not the root, not img/canvas/video, not SVG). All post layouts are inline-styled, so on the same device that is the same layout. Plus `whiteSpace: 'nowrap'` on 41 content-sized figure and tag runs (`flexShrink: 0`, no explicit width) across 11 layout files, and on the RS7/RS8 score groups.
- RR1/RR7: grade cell is `WordFit` (wraps on spaces, shrinks until the longest word fits); margin goes through `compactMargin` ("7 WKTS", "23 RUNS"). FX5 "also on" grid is `minmax(0, 1fr)` twice (a nowrap opposition name widened its `1fr` column off a story post). RS4 surname is `AutoFit`.
- Check: `frontend/verification/check_text_fit.mjs` renders every layout-parts fixture in Chromium with the real Google fonts at its sizes, with the fixture's data and with long real names, and prints OVERLAP, WRAP (a figure over two lines), CLIPPED and OUTSIDE. `PINCH=1` audits a copy pinned the way modern-screenshot pins it with text 2.5% wider (`GROW`), the release applied; `PINCH=raw` is the control (reproduces the reported RR7 wrap and overlap). `EXPORT_PAIR=1` exports through modern-screenshot with and without the release and fails if the PNGs differ. `FONT='Archivo Black'` tries a wide club font.
- Proof: live screenshots of every layout at three sizes, both data sets, before and after: the only pixel changes are FX5 long, RR1/RR7 margins and RS4 story long. PINCH=raw on RR7 reports the 45* (55) wrap and the overlaps; PINCH=1 clears them.
- Release widened to every box without an inline width or height (not only boxes holding text): a column only as wide as its widest line (T6's club name column) was still pinned. That cleared T4 story, T6, C1 story and C4 at 1.5% and 2.5% wider; `PINCH=raw` still reports their overlaps. `EXPORT_PAIR=1` over every layout, size and data set: all pairs pixel-identical in Chromium.
- T9's surname tiers are fitted to the full width on one line; `AutoFitText` takes `slack` (share of the width kept free, default 0), measured on the widest line of glyphs (`widestTextLine`), never on the box: a block's scrollWidth never drops below its own width, and a Range over block children spans the full width, so either shrinks the text to `min` (both were tried and seen in screenshots). T9's three tiers use 0.04; the support tier is now one `AutoFitText` (one shared size), which stops a story post breaking FOX-DEAN at its hyphen. No other layout passes `slack`. At GROW 0.025 T9 long names still clip 5 to 9px (letter-spacing growth is about 5% of an Anton line); at 0.015 none.
- Left: CLIPPED is noisy on photo-card layouts (T1 to T6, T11, TW1) where a card container scrolls. EV2's panel clip is the known one (guide rule 14).
- Numbered v9.169.6: main took v9.169.5 (StatLab) while this was in progress.

## Milestones and the featured player on by default across the lineup layouts (v9.170.12, Dec 2026)

- **Reported**: Applecross's 2nd and 4th Grade Split Poster lineups went out with no milestone badge and no marked row for the player in the photo.
- **Why the mark was missing**: `markHeroOn` was `markHero ?? !!milestoneHero`, so with nobody near a milestone the row of the player in the photo (the captain by default) was never marked. Now `markHero ?? true` on every `HERO_MARK_TEMPLATES` layout; the club's untick is still kept.
- **Badges on more layouts**: `WATCH_TEMPLATES` now covers T4, T5, T6, T8, T9, DL1, DL20 and DL24 (badge beside the name) and DL2, DL8 (no names: the watch only picks the Auto photo, `WATCH_PHOTO_ONLY`). The strip stays on `WATCH_STRIP_TEMPLATES` (T1, T2, T3, T10, T11, T12); the others get no `watch` prop. The row mark was added to T6, DL20 and DL24. T6's pair columns gained a 28px column gap so a chip or badge at the end of a left row no longer touches the right row's number.
- **Not covered**: T7 (itself a milestone post), T13 (no list), DL9 (cut-out collage) and the club's own "Your template" (LC1).
- **Not established**: why Applecross's watch returned no badges. The code path passes with data; production logs were not read. If a club has a player near a milestone and still sees no badge, read `social milestone watch failed` in the backend log, and check whether the watch was switched off to get past a stale block.
- **Verified**: `verify_lineup_milestones_browser.mjs` across 16 layouts, three sizes, 11 and 12 names (961 checks; the 12 clipping flags on T9 and DL20 are the checker measuring tight line-heights and fail identically on the previous code with no badges drawn). `verify_milestone_hero_browser.mjs` on T1, T3, T6, T11 (44 each run) with a control run on the previous code: the three default-on checks fail there and nothing crashes. Screenshots checked at square and story.


## Roundup chips: recent form or head to head (v9.171.3, December 2026)

- **Reported by**: North Perth. The W/L chips beside each grade on the results roundup did not match their teams' results (women's expected W W L bye L; 1st grade W W W L L).
- **Cause**: not a data bug. The chips were `head_to_head` against that row's opponent, across every grade by default ("Only games in each row's grade" started unticked), newest on the LEFT, with this week's game first on a Results post. Nothing on the post said so, so they read as recent form.
- **Now**: the club picks in Content, saved as `socials_style.round_chips` (allowlisted in `club_admin._SOCIALS_STYLE_KEYS`, in `DEFAULT_STYLE_JSON` and the style snapshot): Recent form (default), Head to head, Off.
  - Recent form: `services/social_head_to_head.recent_form_many` over the same `_club_games` read (so `club_game_sql`, shared fixtures in the other club's season count, outcome re-derived from `winning_team`). Filtered to the row's grade (grade key plus merge aliases), played on or before the round day. Only W, L, D and T take a chip; a bye has no row; a washout is NR and skipped. Walking back from the round, a gap over 120 days ends the form (season break), so round 1 does not lead with last March.
  - On a Results post the row's own W or L (from the live pull) is the newest chip, and the stored copy of that game (same grade, same opponent by IQ's matcher, up to 13 days before the round day, which covers a two-day game) is dropped. A row with no W or L (draw, tie, no result: the row builder writes all of those as 'T') keeps the stored copy, whose outcome is read properly.
  - Rows carry `day` (the round bucket's date) from `applyFxDate` / `applyRrDate`; a hand-added row has none and uses today.
  - Head to head now always sends each row's grade: one team's games, never the club's.
- **Order and label**: every chip strip (`PastStrip`, `RowForm`, `PastLine`) draws oldest left via `formInOrder`; the API's `form` stays newest first for every reader. `RowForm` prints FORM or H2H before the chips (`data-row-form-kind`, `data-row-form-label`).
- **Not done**: the single-match layouts' past-results strip still offers the all-grades record with its own grade box; it is labelled LAST MEETINGS / V OPPONENT already. Two teams of ours sharing one grade name would share a form line.
- **Verified**: `verify_social_recent_form.py` 15/15, control 0/15; `verify_social_head_to_head.py` still 19/19; `verify_round_chips_browser.mjs` 34/34, control 29 fail; route audit passes. Section 4h of `verify_design_effects_browser.mjs` (which pressed the removed checkbox) now points at the new script.

## Club palette drawn in another club's accent (v9.172.15, December 2026)

- **Reported**: Applecross's Fixtures post drew yellow with the Club palette picked, while the club's accent (and the Club swatch) is red.
- **Cause**: the Brand panel's Colours overrides (primary, secondary, accent, ink) were kept only in `localStorage.bs_social_roles`, one key for the whole browser. An accent set on another club, or brought in by a template, stayed on and rode over every club's palette in that browser. The Colours card that shows it is folded far below the palette row, so the Club swatch looked like it did nothing.
- **Now**: the overrides are `socials_style.roles` (on `club_admin._SOCIALS_STYLE_KEYS`, in `DEFAULT_STYLE_JSON`, the style snapshot and the applied normaliser, cleaned by `cleanRoles`). The browser copy is `{org, roles}`. On load: the club's stored roles if present, else the browser copy only if its `org` is this club's id, else none. An untagged copy from before this release is treated as nobody's. The browser copy is not written until the settings (club id) have loaded; writing first overwrote this club's own tagged copy (caught by check C).
- **Palette row note**: while any override is set, a line under the palettes names which colours are set over it, with "Use the palette's colours" to clear them.
- **Not done**: layout parts (`bs_social_parts`) and photo looks (`bs_social_photo_fx`) are still browser-only and can follow a browser across clubs the same way. A saved template that captured a leaked accent still carries it in its `style.roles`.
- **Verified**: `frontend/verification/verify_club_colour_roles_browser.mjs` on FX1, 12/12. Control run on the previous commit: A fails as reported (untagged yellow accent drawn over a red club, `{"yellow":true,"red":false}`), C and D fail (no club copy, no note); B passes there too because the old reader ignores the new tagged shape. The 390px check skips: the phone editor does not show the Brand panel.

## Layout tidy and the element kit, first pass (v9.173.0, December 2026)

- **Reported**: Applecross: posts looking sloppy. FX1 grade labels on three lines, opposition names and grounds cut with "…", the literal COMPETITION in the round line, a raw "2026-12-12, 12:30" on the T11 footer, the outlined XI crossing STARTING on T11, and the away crest smaller than the home crest on T3.
- **Kit**: `social/postText.js` (`realComp`, `metaLine`, `postDate`, `postTime`, `dropGradeAfterDash`) replaces seven separate COMPETITION checks and the hand-built round lines. `social/kit.jsx` `FitLine` / `FitLines` wrap `AutoFitText`; `social/fitGroup.jsx` gives same-role text one shared size per post, provided by `LayerRoot`. `AutoFitText` gained `group` and `lineSlack`: Anton at line-height 0.95 paints past its line boxes (two lines measure scrollHeight 65 against a 57px box), so two lines that fit were counted as overflow and shrank to one; `FitLines` allows 0.45 of a line of overhang, less than one extra line.
- **Data layer**: `matchData` runs `postDate`/`postTime` (synced fixtures hand over ISO days and 24-hour clocks); `roundMeta.comp` is `realComp`; roundup rows always drop the grade after a spaced dash; `stripGradeTail` (the "opposition as club" option) loops and also takes `OD\d`, `One Day`, `Senior Men/Women`, `Men's/Women's`.
- **Sweep**: 25 roundup cells (FX1 to FX6, RR1 to RR8) moved to the kit with groups; 49 more hand-written nowrap + ellipsis lines across the lineup, design, minimal, milestone, TOTW, event list, results card and round review files moved to `FitLine`. Left alone: inline spans in running text, absolutely positioned pieces, clamped paragraphs.
- **T11**: STARTING and the XI are one flex row; the wordmark shrinks to the room the XI leaves. **Crests**: seven VS pairs (T3, T5, T6, T7, T9, C2 and one more in `cricket-templates.jsx`) drew the away crest 15 to 45% smaller; both now use the home size.
- **Measured** with `check_text_fit.mjs` (all 63 fixture layouts, three sizes, normal and long names): ellipsis cuts 176 to 67 (the rest are the stress names), no new CLIPPED/OVERLAP/OUTSIDE. The 61 remaining flags are unchanged and are the checker misreading T2/TW1's number strips, T3's corner name, RS7 (2px) and EV2's known panel clip. Screenshots of FX1, T11 and the crest layouts checked before and after.
- **Not done yet**: about 25 layouts have no fixture in `verification/layout_parts` (most DL designs, Player of Match, Announcement, Toss variants), so they were swept by the code change only and not rendered. Spacing and sizing beyond text fit (gaps, header heights, footer bars) are not standardised yet; each layout still has its own numbers.

## Layout tidy, batch 1: every layout rendered (v9.173.1, December 2026)

- `verification/layout_parts/fix_design.jsx` adds fixtures for the 29 Design layouts (DL1 to DL29) and the 9 Round Review layouts (RV1 to RV9), which `check_text_fit.mjs` never rendered. They reuse each kind's existing fixture data (lineup T1, announcement C1, player of the match C3, toss C2, single result RS1, roundups FX1 / RR1, milestones MS1, team of the week TW1) and add standings and a round review. Round Review milestones read `title`, `detail`, `club`.
- Fixed on sight: DL24 drew its photo at 80% width centred, over the team list (now beside it, names sized to the room up to 28px, grouped). DL4, DL5, DL28, DL29 grade cells moved from one cut mono line to grouped `FitLines`, opposition and time/ground to grouped `FitLine` (the ground capped at 36 to 40% of the width so the opposition keeps its room). DL9's match block is anchored to the poster's foot, above the torn edge. DL20's photo fades into the ground where the names run over it.
- Audit, all 101 layouts and sizes: no new CLIPPED, OUTSIDE or real OVERLAP. DL24 reports its 14% opacity background word behind the names (intended); the other flags are the known T2 / TW1 number strips, T3 corner name, RS7 2px and EV2 panel.

## v9.173.2: one edge margin, and the Squad Collage in tiers (2026-12-11)

- `frontend/src/social/postTokens.js` holds `EDGE = 48`, the left and right margin for every layout. The classic layouts (cricket, round, round-review, event, milestone, totw) used 56 and the Design and Clean layouts 48; all now import `EDGE`. That covers `left`/`right` margins, `width - EDGE * 2` width maths, the sponsor slot `x`, and the PastStrip `x`. Moving 56 to 48 only gives content more room, so no new text-fit flags: the full audit shows the same 82 flags as v9.173.1 (DL24's faint background word, the T1/T2/T3/TW1 number strips, RS7 2px, EV2, SC3).
- DL9 `collageSlots` now uses at most two rows: 1, 2, 1+2, 1+3, 2+3, 3+3, 3+4. The back row is 0.7 of the stage, the front row 0.5, and each step out from the middle of a row is 0.88 of the one inside it. Neighbours' centres sit 0.8 of a photo's width apart, so they overlap. The back row's foot sits so the front row covers 62% of the front row's height of it. On a narrow stage (story) the whole group scales to fit 90% of the poster width. The first player is still the middle of the back row. Fixtures `DL9n1` to `DL9n6` in `fix_design.jsx` render each count. `verify_design_effects_browser.mjs` now expects four players as one behind three.

## v9.173.3: credit mark and kicker tokens (2026-12-11)

- `postTokens.js` adds `CREDIT_H = 38` and `creditSize(f)`. Every `<CreditMark>` uses one of them: the Design and Clean corners were `30 * f`, giant-type `34 * f`, result-glass `46 * f`, the classic footers 40 or 44, lineup-card 52, the scorecard bar `SC_BAR.credit` 44, split `CREDIT_H` 44 (its local constant is gone). TW3's footer band takes `Math.min(CREDIT_H, F.foot * 0.6)`. Positions are unchanged.
- `postTokens.js` adds `KICKER = { size: 14, label: 12, gap: 12 }`. In `round-templates.jsx` the `Kicker` component has two forms. The round line under a heading (every call whose colour is `roundColor`, which were 12 to 15px with gaps of 8 to 14) is a `FitLines` at `KICKER.size` with `marginTop: KICKER.gap`. A section label (`label` prop: MATCH RESULT, OTHER RESULTS, the RR7 headings, the FX5 feature and also lines) is `KICKER.label`.
- A first try drew the round line as a one-line `FitLine`. RS2's header column is half the post wide, so the line that used to wrap was cut with an ellipsis instead; the audit's ellipsis list caught it (RS2, RS5, RS9). `FitLines` wraps first.
- The first audit run also threw `ReferenceError: KICKER is not defined` on every round layout: the import rewrite matched a line the credit step had already changed. `vite build` does not catch an undefined free variable, so the audit's ERROR lines are the check. Before committing, grep that each file using a token imports it.
- Open: a wrapped round line can end its first line with a hanging " ·". A non-breaking space after the dot would fix it, but 43 verification scripts match the plain " · " in text checks, so it needs those updated in the same change.

## v9.173.4: header margins, header crests, bound dots (2026-12-11)

- v9.173.2 moved `left`/`right`/`x` margins to `EDGE` but missed margins written inside padding strings (`'0 56px'`, `'44px 56px 26px'`, `` `16px 56px ${...}px` ``) and in slot maths (`width - 56 - shield`, `width - 56 * 2`, `48 + colW`). So the FX and RS header bar, the round-review headers, the credit footers and the POTM strips stayed at 56 while their rows moved to 48, an 8px misalignment visible on FX1. All of them now use `EDGE`. To find any left, grep `(56|48)px` and `[-+] (56|48)\b` in `frontend/src/social` and ignore vertical values and grid columns.
- `postTokens.js` adds `headCrest(width, height)` (100, 108 or 120 by aspect; `barGeo` already used these) for the classic header crest. ResultsList, ResultsRecord, ResultsScoreboard, ResultsHeadline and ResultsBoard drew it at 96 to 124. `designCrest(f)` (80 × f) is the Design and Clean header crest, which was 70 to 96 × f. Two of those sat at `left`/`right: 40` and now sit at `EDGE`. DL24's names start lower with the larger crest; its background-word overlap flags shift but stay the same kind.
- `kit.jsx` `bindDots` (used by `FitLines`): a meta line split on " · " keeps each dot with the next word in a `nowrap` span. A part of 16 characters or fewer (a date, "ROUND 5") stays whole. The spaces stay ordinary, so `innerText` is unchanged and the 43 verification scripts that match " · " still pass; a non-breaking space would have broken them.
- Role chips already share `RoleChip` in `cricket-templates.jsx`; nothing to change.

## v9.173.5: the text-fit audit measures the text, and the last real cuts (2026-12-11)

- `check_text_fit.jsx` CLIPPED used to fire whenever the text's nearest clipping box had `scrollWidth > clientWidth`. Decoration placed off a box's edge (EV2's glow at `right: -220`, tile corner chips, T1/T2/T3/TW1) set that with no text cut, and the 2px RS7 flags were the same. A real cut inside a box that read as not overflowing was missed (DL10, EV7, RS8, T13 showed up once the check changed). Now CLIPPED compares the run's own unclipped line boxes (`raw`) against the clipping box. Under any transform other than a plain move (rotate, skew), it compares the clipping box's `scrollWidth` with its `clientWidth`, in the element's own frame, because viewport rects of a turned run mix in its height. A probe fixture checked each branch, against the old check as the control: a nowrap cut, decoration overflow, a rotated cut, a rotated line that spills only across its height, and a 12-degree tilt. The old check flagged the decoration box; the new one flags only the two cuts.
- Layout measurements cannot see an italic letter's overhang clipped by `overflow: hidden` (the box reports no overflow). EV7's sliced T was found by eye. The fix is `paddingRight: '0.1em'` on the title so the overhang paints inside its box. Give any italic or skewed `AutoFitText` the same.
- DL10 SignedStamp: side padding `22 * f` inside the stamp frame.
- SC3 team tile: `tileCode(team.short || team.name)` (`postText.js`) keeps a code of 4 characters or fewer and otherwise uses up to three initials. A long short name wrapped over three lines out of the 68px tile.
- `data-fit-backdrop` on an element (minimal-templates `GhostWord`) tells the audit's OVERLAP check that text over it is intended. GhostWord now sits at `EDGE`.
- The full audit (101 layouts, three sizes, normal and long data) is now clean: 0 flags, 0 errors.
- `verify_design_effects_browser.mjs`: 288 pass, 6 fail (Match Day V ground colour and photo look, the second-player control, Effects colours picked from the photo, DL24 texture layers and photo look). The build from before this session's tidy work (cb9143e) fails the same 6, plus the collage expectation that v9.173.2 changed, so they predate this work and are still open.

## v9.173.7.2: milestone watch reply normalised; the design effects suite sees render errors (2026-12-11)

- Picking players on a milestone-watch layout (DL1 Match Day V, DL24 Clean Match Day) crashed AdminSocialPost when `getSocialMilestoneWatch` answered without `known`: the status panel reads `watchState.data.known.length`. The editor's ErrorBoundary showed "Something went wrong". The reply is now normalised where it is stored (`known` is always an array and `badges` always an object), so a short reply leaves the panel quiet.
- That crash was the cause of the 6 long-standing failures in `verify_design_effects_browser.mjs`: its catch-all stub answers `{}`, so every check after picking a player read an empty export. Its "no page errors" checks still passed, because the boundary catches render errors before `pageerror`. Each page in the suite now also counts the boundary's `Uncaught render error` console line (`watchErrors`). Control: against a build without the fix, the suite fails 8, including "no page errors on Match Day V" and "DL24: no page errors", both naming the TypeError. With the fix, 294 pass and 0 fail.

## v9.173.8: layout parts saved with the club (2026-12-12)

- `layoutParts` (each layout's colours, strengths and words, keyed by `partsKey`) lived only in localStorage `bs_social_parts`, one key for every club, the same flaw `roles` had before v9.172.15. They now ride `socials_style.parts` (added to `_SOCIALS_STYLE_KEYS` in `club_admin.py`). `cleanPartsMap` in `layoutParts.js` cleans the whole map against each post type's spec and drops unknown types and empty ones.
- Load order: the club's `parts` if the key is present; otherwise this browser's copy if it is tagged for this club; otherwise the untagged copy from before the change. Unlike roles, the untagged parts copy is adopted rather than dropped: it was every club's before, so giving it to the first club that opens the editor is no worse, and a single-club admin keeps a whole set of picks. When the club's stored style has no `parts`, `applied.parts` is `{}`, so adopted picks differ from the server and are saved at once. The browser copy is written as `{ org, parts }`, and only once `settings.id` is known.
- `DEFAULT_STYLE_JSON` had `roles` before `round_chips` while `styleSnapshot` had them the other way round. The two are compared as JSON strings, so the "nothing changed, do not save" guard never matched and opening the editor on a club with no stored style saved the defaults. The keys now run in the same order (`favourite_layouts`, `round_chips`, `roles`, `parts`).
- `verification/verify_club_layout_parts_browser.mjs`: 11 pass. Against the previous commit, 6 fail: nothing saved, the stored picks not drawn in a fresh browser, the club's copy not winning, a typed word not reaching the server, and a visit with nothing changed sending a save. The server allowlist was checked by running `_sanitize_socials_style` on its own: it keeps `parts` now and stripped it before.
- Photo looks (`bs_social_photo_fx`) were still browser-only here; v9.173.9 moved them to the club.

## v9.173.9: photo looks saved with the club (2026-12-12)

- `photoFx` (the look on a built-in layout's own photos, set in Effects with nothing selected) lived only in localStorage `bs_social_photo_fx`. It now rides `socials_style.photo_fx` (added to `_SOCIALS_STYLE_KEYS`), with the same load order and adoption rule as `parts` in v9.173.8: the club's copy if the key is present, else this browser's copy tagged for this club, else the untagged copy from before, which is then saved because `applied.photo_fx` is `null` when the club has none. The browser copy is written as `{ org, fx }`.
- `cleanPhotoFx` in `designFx.js` keeps a plain object of at most 4 KB, with no `blob:` or `data:` links, and returns `null` for an empty look. A look holds numbers, colour tokens and small nested settings (`splash`, `edgeOutline`, `edgeGlow`), so nothing is lost.
- Applying a saved template still sets the look (`st.photoFx`), and that now changes the club's look, as it already did for parts.
- `verification/verify_club_photo_fx_browser.mjs` (Player Spotlight, C3): 13 pass. Against the previous commit, 7 fail: nothing saved or tagged, another club's look applied, the club's look not applied in a fresh browser, the club's "no look" not winning, and picking or removing a look not reaching the server. The visit-saves-nothing check passes on both builds, because v9.173.8 fixed that. The server allowlist was checked by running `_sanitize_socials_style` on its own: it keeps `photo_fx` now and stripped it before. `verify_club_layout_parts_browser.mjs` still passes, 11 of 11.

- Photo looks (`bs_social_photo_fx`) are still browser-only.

## v9.174.0: BetterAssociation, saved association pages and weekend pulls (2026-12-12)

- Association workspaces get their own module, BetterAssociation (orange, `assets/modules/betterassociation.svg`). Sidebar: Each weekend (Round Tracker, Post Designer), Set up (Associations, Branding). `/admin` and `/admin/bettersocials` redirect a workspace to `/admin/association`. The admin banner above the page is now one "back to BetterAssociation" link; the club dashboard strip of Performance Tracker and Socials links is gone. A super admin leaves the workspace from the sidebar (`switchClub(null)`).
- Saved association pages: table `association_sources` (migration 420; organisation_id, ca_org_id, name, url, grade_picks, archived_at). Routes under `/admin/association` gated by `MANAGE_SOCIAL`, `require_module("socials")` and `require_association`: list, add (returns the existing row with `existing: true`; 422 for a match or grade link, a non-CA link, or an org with no seasons; at most 20), patch (`model_fields_set`), archive, grades for a season, weeks for up to 40 grades. Checked live: PSWL has 5 grades, WASTCA 19.
- The organisation name endpoints on the grassroots proxy return 403, so the name is read from the URL slug ("-s-" becomes "'s") and can be renamed.
- Weekend reference `grade/<gid>?week=<Monday>`. `parse_competition_reference` normalises any day to its Monday. `resolve_round` in week mode picks matches whose first day (ahead) or last day (done) falls in the week; `round_id` is the most common round id among them; `round_name` reads "Round 7", "Rounds 1 & 2" or names joined with " & ". `pull_competition` finds the next weekend with matches for `next_round` and returns `week` and `match_ids`; `performance_season._latest` skips the pull's own match ids, so a round that also played the previous weekend does not count as already finished.
- `build_weeks`: per week, per grade, counts of fixtures, results, done, live and ahead plus the round names; `next_week` is the first with matches to play on or after today's Saturday, `last_week` the last played on or before it. Comparing by Monday made Friday's weekend "last played"; it compares the Saturday.
- Post Designer in a workspace: the Data step shows the weekend picker for Lineup, Fixtures, Results, Final Score, Scorecard, Player of the Match and Team of the Week. Fixtures and Results read each playing grade (three at a time) into one bucket, rows tagged `slide`; `gradeSlides` makes one slide per grade (page count fixed, steppers say "One slide per grade", export labels each slide with its grade). Team of the Week sends every grade's link in one `q`, space separated. The single-match tabs list the weekend's matches per grade (`WeekendList`).
- Round Tracker: "Pull a weekend" fills a round already on that weekend, or starts a new one (a tracked weekend is never overwritten), names it "Round 5 · Sat 7 Nov" (or "Weekend of Sat 7 Nov" when rounds differ), dates it the Saturday and pulls each grade by its weekend link.
- Undefined `btn-secondary`, `btn-quiet` and `btn-sm` classes on the tracker rendered as unstyled text; replaced with `btn-ghost` and sized `btn-primary`.
- Verification: `backend/verification/verify_association_rounds.py` 55 pass; the previous commit fails 46 and passes 9 (gate, round-id reads), no crash. `verify_performance_tracker.py` 69 and `verify_association_socials.py` 99 still pass. `frontend/verification/verify_association_module_browser.mjs` 50 pass; `verify_association_socials_browser.mjs` 63 pass. Route audit passes.

## v9.174.0.1: BetterAssociation in the Modules list (2026-12-14)

- `AssociationLayout.associationModuleLink(user)`: `/admin/association` inside a workspace, `/admin/super/association-socials` for a super admin in a club, else null. `AdminLayout`'s Modules list renders it after `dashboardTiles()` (`data-testid="module-association"`), and `ModuleSwitcher` adds an Association pill after the club tiles. Both skip it on football (`IS_AFL`).
- In a workspace the Modules list drops the club tiles and shows only BetterAssociation (Branding is the only club-layout screen a workspace opens).
- The super admin workspace list's open button now lands on `admin/association` ("Open BetterAssociation").
- `verify_association_module_browser.mjs`: 60 pass (10 new: the list and switcher for a super admin in a club, none for a club admin, workspace shows only its own module, opening a workspace lands on the module).

## v9.174.1: BetterAssociation open only to nominated super admins (2026-12-14)

- Table `association_access` (migration 421, `services/association_access_ddl.py`): user_id, organisation_id, granted_at/by, revoked_at/by; partial unique index on live rows. Rows are never deleted.
- Gate: `routers/auth.effective_club_id` returns the home club for a super admin whose active club is an association workspace they hold no live grant for; `switch_club` refuses it with 403 and says where to be added. Every workspace route reads the club through `get_current_club`, so this covers routers/association, routers/performance and the /admin/social workspace branches without touching them.
- `/club-admin/super/association-access` GET (every super admin with their live workspace ids; unarchived workspaces) and PUT `/{user_id}` (`workspace_ids`; grants the new, revokes the dropped; 422 for a non super admin or a non-workspace id). `/super/association-workspaces` adds `can_open`; creating a workspace grants its maker.
- Frontend: Users page button and panel (`AssociationUsersPanel`, super admin, cricket only), `associationModuleLink` needs `association_workspace_ids`, the workspace list greys out Open where `can_open` is false.
- Nobody holds a grant after this deploys: a super admin ticks themselves (and others) on the Users page first.
- `verify_association_socials.py` harness: runs the new DDL and inserts its super admin as a real user (the grant references users). 99 pass. `verify_association_access.py` 27 pass (control: 22 fail, 5 pass, no crash). `verify_club_links.py` 81, rounds 55, tracker 69 pass. Browser `verify_association_module_browser.mjs` 73 pass. Route audit passes.

## v9.174.2: BetterAssociation users (2026-12-14)

v9.174.1 limited BetterAssociation to nominated super admins. The ask now: add someone to BetterAssociation the way a club adds a colleague, and once they log in they see BetterAssociation in the sidebar.

**Who they are.** A BetterAssociation user is an ordinary `users` row with one `club_memberships` row, role `club_admin`, whose club is an association workspace (the first one ticked), plus a live `association_access` row per workspace ticked. There is no new role and no migration. `POST /club-admin/super/association-users` (super admin only) makes all of that in one transaction: a NULL password and a 7-day invite token like `create_club_user`, the grants, an audit entry, then the invite email in the background. The response carries `invite_link` and `email_live`, so with the console provider the Users panel shows the link to copy instead of claiming an email went (rule 26). The insert names `failed_login_count` and `ui_preferences` explicitly rather than leaning on server defaults.

**Scope.** `effective_club_id` gains a branch for a non-super membership whose club is a workspace: `association_access.member_scope` keeps the active workspace if still granted, else the home workspace if granted, else any granted one, else None. None means locked: `get_current_club` and `require_module` 403, `/auth/me` returns `club_id: null` and `association_locked: true` and does not fall back to the home club (that fallback would have shown a revoked workspace's name). `switch_club` for such a user needs `has_access` on the target, so a club id or an ungranted workspace is 403. The existing super admin branch is unchanged.

**Login.** Workspaces are always `is_active = false`, and login refused a `club_admin` of an inactive club. An unarchived workspace home is now let through; archiving the workspace still shuts its users out.

**PUT access.** `/super/association-access/{user_id}` now takes a super admin or a BetterAssociation user; anyone else is still 422. The list groups people by `kind` (`association`, `super_admin`) and flags `invite_pending`.

**UI.** Users → BetterAssociation users has an Add form (username, name, email, mobile, workspace chips) and an invited banner with the link. In the workspace, the sidebar footer has a workspace picker when the person holds two or more; it posts `switch-club` and lands on `admin/association`. `AssociationRedirect` shows a "No BetterAssociation workspace" card with Log out for a locked user.

**Verification.**
- `verify_association_access.py` 53/0 on Postgres 16. Control on v9.174.1: 24 fail, 29 pass, no crash (the passes are the earlier super admin checks plus two guards that hold either way). The harness now runs `club_link_ddl` and creates `audit_logs` column for column, because login reads `club_links` and the create writes an audit entry; without the latter the swallowed audit error aborted the transaction.
- `verify_association_rounds.py` 55/0, `verify_association_socials.py` 99/0 (its three logged harness-table warnings are identical on the previous commit), `verify_performance_tracker.py` 69/0, `verify_club_links` 81/0, route audit PASS.
- `verify_association_module_browser.mjs` 91/0 in Chromium: the add form's request body, the invite banner, the new row; a real login on `/login` landing on `/admin/association` with the picker listing both workspaces and switching posts the second; the Modules tile; the locked card; 390px on the home and the add form. Control on the v9.174.1 build: 12 fail, 79 pass, no crash. The login landing passes on the old frontend because the old backend was what refused these users, which the backend control covers.

## Squad Cards, DL30 (v9.174.4)

A lineup layout built from a club's own FIRST XI poster (`social/squad-cards-template.jsx`). The side name across the top (every word but the last in the accent, the last in white, `dl30Heading` overrides the Headline), the crest in the top right corner, one card per player, then an optional stream line (`dl30Stream`, blank draws nothing), the match in three centred lines (two on a square) and the sponsor row with no panel.

**Cards.** Measured off the 1598 x 2000 reference: card 282 x 343 (`CARD_RATIO`), name bar a fifth of the card (`BAR`), head room 13% (`POP`), gap under a row 11.5% (`ROW_GAP`). `cardRows(n, A)` shares the players into rows of up to four with the longer rows on top (11 is 4, 4, 3; 13 is 4, 3, 3, 3, never a lone card), five a row on a square past twelve. Cards are sized by the tighter of width and height; a tall post spends spare height between rows (at most 22% of a card) before above and below the grid.

**Photos.** A cut-out (both top corners of an 8 x 8 read are see-through, `useCutout`, cached per address so the canvas and the export node agree) stands on the name bar with the head out of the card. Anything else, or a picture that cannot be read, is cropped inside the card (`cover`, `center top`), because a square photo standing out of the card shows its own backdrop. No photo draws the club crest. Photos go through `FramedImage`, so the layout photo look reaches them.

**Shirt numbers.** `GET /club-admin/players` now carries `shirt_number`; `playerToTemplatePlayer` adds `number` only when one is recorded, so every other layout's player object is unchanged when the club has none. A player without one gets no number on the card.

**Colours.** The ground runs from one club colour to the other: `clubColours` (settings `primary_color`, `accent_color`, `theme_config.accent`) is passed for DL30 only, and `groundTopOf` uses the club colour that is not the palette accent when the palette accent is one of the club's (the Club palette), else the palette's own background. The title keeps the accent unless its contrast with the ground is under 1.5 (the reference is blue on maroon, which `readable`'s 2.2 would have turned white). Eight parts: heading, stream line, title, name bars, card top and bottom, background top and foot.

**AutoFitText group fix (shared).** `FitLine group` rows did not actually draw at one size on screen. The measuring loop writes `font-size` straight onto the node; when the group's minimum changed, React drew the capped size, then the effect ran again (its `report` changes with the group context) and left the node at its own fitted size, and React never rewrote a style it thought unchanged. Measured in the editor with four names in one group: 34, 36, 36, 36 before; 34 on all four after. `fit()` now finishes by writing the capped size, and `cap` is in the effect's deps. The full text-fit audit (`LONG=both`, every fixture) stays at zero flags.

**Lists.** DL30 is in `HEADLINE_TEMPLATES`, `WATCH_TEMPLATES` (the badge in the name bar, no strip), `TAB_MAP`, `PARTS_FAMILY` (LINEUP) and `sponsorSlots.js`. Not in the hero, debut or past-results lists.

**Verification.**
- `check_text_fit.mjs` whole (`LONG=both`): 0 problems. `PINCH=1 LONG=both` on DL30, DL30n13, DL30n15: 0.
- `probe_layout_parts.mjs` baseline then check on the three DL30 fixtures: 1681 passed, 0 failed (every part wired).
- `shoot_sponsor_slots.mjs DL30` at `SPONSORS=1|3|6`: no `OVERLAP` at any size.
- `shoot_templates.mjs DL30` with the cut-out fixture, the Club palette in maroon and blue, eleven picked: read at square, portrait and story. The script now takes `N=` (how many to pick), `PRIMARY=`, `ACCENT=` and `STYLE=` (a `socials_style` JSON), and its stub players carry shirt numbers.

## v9.174.7: Round Review rows (pick, retype, add)

**Why.** An association user wanted a blank milestones template: take each milestone the round wrap found, drop some, and edit the rest. RV7 only had scope and stat chips, and the top eight were drawn as read.

**What.** `social/roundReviewPost.js` splits the list building into `baseLists` and runs each list through `applyRows(list, rows, opts)`: rows in `opts.rows[list].hide` are dropped, `edits[key]` is spread over the row, and `added` rows (with any field typed) go on the end with `own: true`. `reviewLists` gives the Data step the same keyed lists. `RowsEditor` in `RoundReviewControls.jsx` shows a checkbox per row, an Edit panel with the list's `ROW_FIELDS`, Clear all, Show all, Undo typing, Add a row, and "n of max spaces" with a warning past the layout's cap. Keys are `KEY_OF[list]` joined, with `#n` for repeats. The phone quick-post reuses the same component.

**Verification.** `frontend/verification/verify_round_review_rows_browser.mjs` (production build, API stubbed, synthetic one-grade round, reads the export node): 22 passed. Against the previous commit the two control checks pass and the run stops at the first row-list check (the list does not exist there), so that control crashes rather than reporting each check.

## v9.174.10: Round Review top right corner (Association Socials)

The masthead on every Round Review layout (RV1 to RV9, `social/round-review-templates.jsx`) prints the workspace's name and crest in the top right. A new Top right corner card in the Content step (`RoundReviewCorner` in `components/admin/socialpost/RoundReviewControls.jsx`, also in the phone editor's Round and layout sheet) turns the corner off, hides the name or the crest on its own, or retypes the name. The choices are review opts (`cornerOff`, `cornerNameOff`, `cornerCrestOff`, `cornerText`), carried onto the review object by `reviewPost`, so every layout reads them through the one `masthead`. Opening another round keeps these keys (`CORNER_KEYS`) while the rest of the opts start clean. Session-only, like the heading; not in `socials_style`. An empty name falls back to the workspace name, and the corner with everything on is byte for byte what it was apart from a `data-testid`.

## v9.174.12: Team of the Week on the Round Tracker (Association Socials)

A Team of the Week section on `/admin/performance`, between Top performers and Season leaderboards. It reads the pool from the existing `GET /admin/social/totw` with the shown grades' links joined by spaces (the same reading `pullAssocWeekend` makes in the editor), so no backend change. Controls: layout (TW1, TW2, DL18, TW3), pick by Positions or Best performers, seat steppers with presets (`SHAPE_PRESETS`: Fantasy mix, Batting heavy, Bowling heavy, Keeper and the best ten), team size 6 to 14 in Best performers, and the per-club cap when the pool is a workspace's (`neutral`). The shape and layout are autosaved on the round as `data.totw` (`cleanShape` makes any stored value whole). A cap the round's clubs cannot fill is raised to `smallestCap(clubs, team size)`, as in the editor.

Shared code moved into `social/totwMakeup.js`: `TOTW_MIN/MAX/DEFAULT` (re-exported from `totw-templates.jsx` so existing imports hold), `totwLine` (was private to `AdminSocialPost`), and the new `pickTeam`, `shapeParams`, `shapeFromParams`. The editor's `loadTotw` now takes `mode`, `makeup` and `size` in `over` (a link's shape lands before `totwPlan` state catches up) and raises the cap against the plan's team size rather than always 11, so a team of 8 from the tracker is not raised further in the editor. A one-shot effect reads `?totw=` once settings are loaded and the tab is Team of the Week.

**Verification.** `frontend/verification/verify_totw_round_tracker_browser.mjs` (production build, API stubbed, synthetic two-grade round and a 16-player pool, 3 clubs): 33 passed, covering the request on the wire (both links, cap absent then 3, one grade only after the filter), the default Fantasy make-up in batting order, presets, a short keeper seat warned and backfilled, Best performers order and the 6 floor, a greyed cap, `data.totw` in the PATCH, the Make post link, the editor pulling the same grades and cap and showing exactly the page's players (checked in uppercase, the canvas casing), a saved make-up read back and carried through, and 390px. Control on the previous commit: reports the section missing and stops (1 failed).

## v9.175.0: Mid Season Review (page, carousel post, migration 426)

A club's season so far, read live, on `/admin/season-review` (BetterSocials nav, `MANAGE_SOCIAL`, module `socials`), and a new BetterPosts post type of eleven slides (SR1 to SR11) shown as a carousel, Wrapped style.

**Backend.** `services/season_review.py` `season_review(db, club, start, end, grades)` is the one reading. Games come from `v_effective_games` scoped by `club_grades.club_game_sql` (never the season owner) plus the junior clause, in the date window; a result is re-derived from `winning_team` through the fixture side, so a shared fixture filed in the other club's season counts for us with our result. Innings, spells and fielding are read from the effective views with `game_id = ANY(CAST(:ids AS uuid[]))` and `players.organisation_id`. Hidden players are dropped. Rates honour coverage (`batting_covered_sql`, `bowling_covered_sql`). Milestones in the window come from the `milestones` table filtered by `milestone_rules.load_scheme` and `is_displayable`. `routers/season_review.py`: `GET /admin/season-review` (`start`, `end`, `g` list; 422 on a bad or backwards range), `GET`/`PUT /admin/season-review/notes?key=` (a patch merged into `season_review_notes.data`, `null` removes a key, 200 KB cap). An association workspace gets 404. Migration 426 (`season_review_ddl.py`, mirrored in the lifespan) adds `season_review_notes(organisation_id, period_key, data JSONB)`; `period_key` is `start:end` with `now` for an open end.

**Frontend.** `social/seasonReviewPost.js` turns the reading plus the notes into what the slides draw (`seasonPost`): hide lists per list key, the cut to N rows (3 to 10), the player of the half (`impactRanking`, runs plus 20 a wicket plus 10 a dismissal, or the club's pick). `social/season-review-templates.jsx` draws every slide from one `SeasonReview` component (masthead with `NN / NN`, ring and bar charts, form chips), registers colour parts per slide (a slide lists only colours it draws) and the sponsor slot. `AdminSocialPost` holds `seasonRv` (period, grades, rows, deck order, carousel flag, URL params `srStart`, `srEnd`, `srGrades`, `srRows`); the deck drives `postPages` so preview, export nodes and the PNG download are one list. The tab is hidden for workspaces and football. A linked slide (`?template=SR5`) is matched again once the deck loads.

**Verification.** `backend/verification/verify_season_review.py` (real Postgres): 31 passed; control on the previous commit 2 passed, 27 failed (the passes are absence checks paired with a guard). `frontend/verification/verify_season_review_browser.mjs` (production build, API stubbed): 46 passed, covering the request on the wire (period, grade, date), Hide and the headline saved by PUT, Make post carrying period, grade and rows, eleven export pages, a hidden row off the post with the next one moved up, rows inside the canvas at 5 and 10 rows in square, portrait and story, unticking a slide, one PNG per slide on download, carousel off, the linked slide, and the workspace hiding the tab; it found the linked slide opening on page 1, fixed. `check_text_fit.mjs` SR1 to SR11 (`LONG=both`, and `PINCH=1`): 0 problems. `probe_layout_parts.mjs`: clean after per-slide parts (SR10 had listed two colours it never drew). Fixture: `verification/layout_parts/fix_season.jsx`.

## v9.175.1: Mid Season Review settings per slide, second designs, and outline type

**Outline type (every layout).** `-webkit-text-stroke` strokes every contour in the font file; variable club fonts build letters from overlapping pieces, so the stroke drew the joins (lines through R, triangles in V and W). `social/hollowText.jsx` `Hollow` paints the text solid and cuts it to an inner outline with an SVG filter (`feMorphology` erode on the alpha, composited out of the source), so only the outside of the painted union is drawn. The filter sits inside the element, so the PNG export clone carries it. Every hollow site moved to it: T3 spine (`cricket-templates`), C5 (`giant-type-template`), the big figure outline and team list numbers (`design-templates-2`), the echo stacks and Game Day (`design-templates`, `EchoLine`), the split XI, BetterPosts Blank's hollow and echo text, and the Mid Season Review cover. Filled text with a stroke under it (`paintOrder: 'stroke fill'`) is left alone: the fill hides the joins. `check_text_fit.jsx` skips `[data-hollow]` text as it skipped transparent text.

**Per-slide settings.** `notes.slides[key]` holds `{ look, t1, t2, rows, sort }`; `seasonReviewPost.slideSettings` reads it over the defaults and `seasonPost` returns `post.slides`, cuts each list by its own rows and sorts grades (`sortGrades`: the club's `grades.display_order`, now on each grade as `order` from `season_review`, then name; or win rate). `defaultTitle` follows `periodKind` (season, year, custom), so the standout slide no longer says "the half" for a period that is not one. `LOOKS` lists a second design for every slide (cover figures, numbers hero, grades table, podium for the five lists, pulse line, star wall, milestones grid). `SlideSettings` (in `SeasonReviewControls.jsx`) is the one control set, used by the editor's Data step for the slide on the canvas and by each section of the review page; both save `{ slides }` after a 600 ms pause. BetterSocials home has a Mid Season Review card, and `ModuleSwitcher` counts `/admin/season-review` as BetterSocials.

**Verification.** `verify_season_review.py`: 32 passed (grade order added). `verify_season_review_browser.mjs`: 66 passed; control on v9.175.0 runs to the end with 21 failed, exactly the grade order, per-slide rows, the period-aware heading, the stroke on REVIEW, the design switch and the menu link. `check_text_fit.mjs` on SR1 to SR11 and each second look (`SR4~podium` and so on, `fix_season.jsx`), `LONG=both`: 0 problems. Every layout with `PINCH=1`: the 24 findings (DL10, EV11, MS1, RR8, RV2, RV4, RV5, T10, T11, T12, TW3) are identical on the previous commit. `probe_layout_parts.mjs`: no failures.

## v9.175.2: phone export no longer cuts fitted lines (DL10, EV11, MS1, RR8, RV2, RV4, RV5, T10, T11, T12, TW3, plus DL26, DL27, TW1, TW2)

**The problem.** `check_text_fit.mjs PINCH=1` (boxes pinned as modern-screenshot pins them, the release applied, every run of text 2.5% of its font size wider per letter) found 11 layouts that clip on a phone save, and with `LONG=both` three more (DL26 and DL27 surname, TW1 card surname). All were there before v9.175.1. Lines were fitted to the last pixel on screen, so the wider phone drawing lost a letter or two; T10's wordmark wrapped onto another line in 4:5 and ran into the XI.

**Two causes.** (1) The line itself grows: a fit with no headroom. A fixed share (`slack={0.06}`) was not enough for long names in narrow columns, because the growth is per letter, not per pixel. (2) Text beside the line grows too: the figure at the end of a Round Review row and T11's 210px XI take more of the row in the export and squeeze the name's `flex: 1` column. The name alone measured fine (223px box, 222px pinched text) and still lost 9px.

**The fix.** `AutoFitText` `slack={EXPORT_SLACK}` (cricket-templates) measures with the node's letter spacing raised by `EXPORT_PINCH` (0.025) times the size being tried, then restores it, so the size chosen fits and wraps the same way in the export. Inside an ancestor marked `data-fit-row`, every other element with its own text is widened the same way for the measurement. Numeric `slack` still works as before. `widestTextLine` now divides by the preview's scale, since client rects are drawn size and the editor preview is scaled. The hand-rolled shared fits (RR8 `useSharedFit` headlines, T12 `useSharedNameSize`) add `EXPORT_PINCH` per letter to what they need. `check_text_fit.jsx` names the nearest `data-layer` for a CLIPPED finding, and with `DEBUG_FIT=1` prints the clipping box's tag and style.

**Verification.** Same audit script on both commits, `LONG=both PINCH=1`, all sizes. Control on v9.175.1 for the 11 layouts: 52 renders with problems. After: 0. Full sweep of every layout after: 0 renders with problems. `probe_layout_parts.mjs`: no FAIL.

## v9.175.3: Season Pulse shows every grade

`GradesBody` and `GradesTableBody` in `social/season-review-templates.jsx` sliced `s.grades` to 10, so Applecross (16 grades) lost 6th Grade and PSWL South B off its post. Both now take every grade. Rings: past `GRADE_COL_AT` (8) it lays out a two-column grid, with name and sub font sizes from the row height, and keeps only the last three form chips. Table: past 10 rows the gaps tighten and the numbers and name scale with the row; the WIN RATE header no longer wraps. `fitRows` takes a minimum row height. Fixture: a 16-grade season in `verification/layout_parts/fix_season.jsx` (`SR3~rings~16`, `SR3~table~16`). check_text_fit LONG=both PINCH=1 on SR3, SR3~table and both 16-grade ids: 0 problems. probe_layout_parts: no FAIL.

## v9.176.0: Player Spotlight in BetterAssociation

An association can now pick any club in its competitions, pick a player from that club, look at their career or a season, download the figures, and make a post about them. Where a player has two or more profiles (a second play.cricket account, or a move between clubs) the page can merge them for the view, the download and the post without changing anything stored.

**Backend.** `services/association_players.py`. `association_clubs` reads the workspace's saved association pages (`association_sources`), every grade they cover (cached 30 minutes, at most 40 grades) and each grade's matches, and lists the clubs whose teams play in them (`owningOrganisation`), with crests from `association_crests`. `club_players` lists a club's players from its career record plus this season's grade figures, season players first, and names likely twin profiles (`similar_groups`, same surname and a matching first name or initial). `player(db, org, profiles, year)` reads each profile's career and, for a season view, every club season inside the cricket year (`cricket_year`, July to June, so "2025-26" holds Premier 2025/26 and a T20 comp that started in January 2026), at most 12 season reads, 4 at a time. A club outside the association is refused (404); no profiles or more than 6 is a 422. Routes in `routers/association.py`, same gates as the rest of the module (`MANAGE_SOCIAL`, socials, association workspace).

`services/ca_player_stats.py` is the one place a CA statistics row becomes a record: matches, innings, runs, not outs, balls faced, high score, fifties, hundreds, ducks, fours, sixes, bowling innings, balls, maidens, wickets, runs conceded, best figures, five-fors, catches, stumpings, run outs. `merge` sums records, keeps the best high score and the best bowling, and leaves fours and sixes blank if any profile lacks them. Balls faced goes blank when a profile has runs but no balls, so a merged strike rate is never worked out over part of the runs. `rates` derives averages, strike rates, economy and the high score and best figures text on read; a rate with no divisor is None, shown as a dash.

`ca_club_careers` (migration 397) stored only `[matches, runs, wickets, catches, name]` per player. Rows now carry a sixth entry, the packed full record, and the data dict a `_shape: 2` key. `ensure_careers(min_shape=2)` treats an older row as stale and refetches it in the background, so the first open of an older club says the career is still loading and the page polls (every 5 seconds, up to 3 minutes). The Round Tracker reads the first five entries as before, and its player count skips the `_shape` key.

**Frontend.** `pages/admin/AssociationPlayers.jsx` under Players in the BetterAssociation nav. The URL holds the state (`club`, `p`, `view`, `year`), so a merge reloads and shares as the same view. The merge shows each profile as a chip with its own row in the table and a merged row under them, with the note that nothing is saved and nothing changes in any club's records. Merge another profile picks from any club in the association. Download CSV (`lib/associationPlayer.playerCsv`) gives each profile's career line, the career or merged career, and in the season view each season and the year total.

Make a post opens the editor at `?template=PS1|PS2|PS3&p=&scope=&year=`. Post type Player Spotlight (association only, hidden on football) has PS1 Player Card (name, club crest, four headline tiles picked from what the player did: a batter leads with runs, a bowler with wickets), PS2 Stat Sheet (batting, bowling and fielding blocks) and PS3 Season Breakdown (one row per season in the year and the total). The Data step (`SpotlightControls.jsx`) switches Career and Season, picks the year, edits the heading, and says how many profiles are merged for the post. A cross-club merge crests the post with the club of the first profile.

**Limits.** No hero photo slot on the PS layouts yet (CA has no player photos for us). Career is each club's own record; a player who played for two clubs needs both profiles merged to see one career. Figures CA does not keep for a profile (fours and sixes on old seasons) show as a dash.

**Verification.** `backend/verification/verify_association_players.py` (real Postgres, shipped route bodies, CA stubbed with `httpx.MockTransport`): 59 passed. Control on the previous commit: 12 passed, 60 failed, no crash (the passes are the gates and the "nothing written" checks, each paired with a check that the table exists). `verify_association_rounds.py` still 55 passed; `audit_route_access.py` passes. `frontend/verification/verify_association_players_browser.mjs` (production build, API stubbed): 36 passed; on the v9.175.4 build 5 passed (the no-errors checks) and 31 failed, no crash. `verify_association_socials_browser.mjs` 63 passed. `verify_association_module_browser.mjs` 91 passed on most runs; its "390px: the add-user form" check failed 2 of 4 runs on the v9.175.4 build as well, so it is a timing flake in the suite and not this change.

## v9.176.1: Player Spotlight finds a player at the association's other clubs

Asked for: merge a player across the clubs of the association to pull their combined association record, as a first step towards a player history.

**What already worked.** v9.176.0 could merge a profile from any association club, but only if you knew which club and which profile to pick.

**Finding them.** Cricket Australia's participant id is one person's whichever club they play for (the same fact behind per-club `uuid5` player ids in sync). So `association_players.elsewhere` looks the player's own ids up in every association club's `ca_club_careers` row: a hit at another club is the same person (`same`, reason `same profile`). A different id with the same surname and a first name `_same_person_hint` accepts is listed apart (`similar`, `same name` or `similar name`, at most 25 with `more` counting the rest) as a guess for the person to check. The lookup is two SQL reads over `jsonb_each` (ids, then `LIKE '%surname'` filtered in Python), so the association's careers never load into the app. Cricket Australia's redacted-participant id never matches, by id or by name. Clubs outside the association are never read.

**Reading the clubs not held yet.** Looking is cache only. `read=true`, sent when the person presses Check the other clubs, starts one batch of up to `CAREER_MAX_CLUBS_PER_RUN` (16) unread clubs through `ensure_careers`, and only while none of the association's clubs is being read, so two batches never run at once. The page polls every 5 seconds (60 tries) and asks for the next batch once the last one lands. The reads are the existing paced career reads and stop with the crawl Stop switch.

**The association record.** `player()` now returns `career.by_club` (each club's profiles merged, rates on read, most games first, with a profile count) and `career.clubs`. Across clubs the page shows a row a club, then "Association career (N clubs)"; the CSV adds "Career at this club" lines and an "Association career" line; PS2 rows are a club each; the editor Data step adds "(ASSOCIATION RECORD)". `MAX_PROFILES` went from 6 to 10. `MAX_SEASON_READS` went from 12 to 20, and a year cut short at the cap now names the seasons left out (`season.not_read`) instead of dropping them silently.

**For a later player history.** `by_club` is the start of it: a player's clubs in the association with what they did at each. What it lacks is when: a club's career record has no years, so a timeline would need the per-season reads (`club_season_stats`) over every year a club holds, which is many more calls and wants its own cache.

**Verification.** `verify_association_players.py` (real Postgres): 88 passed. Control on v9.176.0: 65 passed, 29 failed, no crash; the new checks that pass there are absence checks (nothing read until asked, the redacted id and Delta never offered, nothing written), each paired with a presence check that fails there. `verify_association_players_browser.mjs` (production build, API stubbed): 54 passed; on the v9.176.0 build 37 passed and 17 failed, and in the other clubs section only the no-error checks pass. Screens checked at 1440px and 390px.

## v9.176.2: Player Spotlight reads a club on BetterCricket from its own records

**What changed.** Up to v9.176.1 every spotlight figure came from Cricket Australia's public record (`ca_club_careers` and the per-season reads), even for a club on BetterCricket. That club's own records are better: they carry its merges, the history it has imported or typed in, and its corrections. Now `association_club_data.subscriber_orgs` maps an association club's CA org id to a live club organisation (`organisations.id` is the CA org GUID for a synced club; `marketing_clubs.grassroots_guid` to `existing_org_id` is the fallback), skipping archived rows, association workspaces and rows with no players. For those clubs:

- `club_players` lists the club's public players with their totals from `v_effective_player_season_stats` (ids bound as `uuid[]`), and this season's grade rows land on the club's player through the player's `grassroots_id`. `source` is `club`.
- `player()` resolves a profile id as the club's player id, his CA participant id or a `playhq_id`, then through `merge_logs` (transitively) when the club merged that profile away. Two keys for the same club player read once (`same_as`). Career and season figures come from `aggregations.get_career_batting/bowling/fielding` under `grade_scope.resolve_scope_for_player` with the club's auto-widen setting and hidden grades, the same lens as the public profile. The record carries `club_rates` so strike rate, economy and bowling strike rate are the club's own (balls faced only when strike rate coverage is complete). The year list is the seasons the club holds the player in, imported ones included.
- `elsewhere()` does not read CA for a subscriber club. It matches the player's identity ids (CA id, PlayHQ id and every id the club merged into that player) against the club's public players, and counts the club as checked.

**Privacy.** A player the club keeps off its public site (`is_public` false, `privacy_hidden_at`, junior hiding) is a 404 "That player is not shown publicly by their club." and never listed or offered. A removal request (`player_privacy_suppressions`) now also hides that person's CA-sourced profile at every other club.

**Screen.** The club picker marks clubs on BetterCricket, a subscriber club's list says it is the club's own records, each profile chip reads CLUB RECORD or PLAY.CRICKET, Other clubs rows from a subscriber are marked, and the CSV gains a Source column (a merged line names both).

**Verification.** `verify_association_club_data.py` (real Postgres, Bravo as a subscriber holding a merge and an imported 1998/99 season): 41 passed. Control on v9.176.1: 6 passed, 35 failed, no crash; the passes are absence checks (removed person not listed or offered, nothing written), each paired with a presence check that fails there. `verify_association_players.py` still 88 passed. Browser suite on the production build: 66 passed; control build 57 passed, 8 failed, all on the new labels. `audit_route_access` PASS.
