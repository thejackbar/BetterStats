import asyncio
import datetime
import linecache
import logging
import re
import sys
import os
import time
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text, select
import uuid

from app.models.db import get_db, Grade, Season, Organisation, ManualPartnershipRecord, User
from app.routers.auth import get_optional_user, public_junior_hiding, user_can_view_org_private
from sqlalchemy import select as sa_select
from app.services import playhq_client
from app.services import grade_scope
from app.services import club_records
from app.services.club_grades import club_game_sql
from app.services.game_status import appearance_counts_as_match
from app.services.grade_labels import suggest_category
from app.services import player_visibility
from app.services import milestone_activity
from app.services import records_cache
from app.services import rate_coverage as rc
from app.services import records_residuals
from app.services import rebuild_progress
from app.services.aggregations import _with_rate_coverage, raise_board_games_to_grid
from app.services.session_safety import rollback_keeping

# "This game is our club's", for the per-game record boards.
#
# A fixture between two synced clubs is ONE `games` row whose grade — and so
# whose season — belongs to whichever club synced it first. Neither club owns
# it: both played it. Testing `seasons.organisation_id` gave the whole match to
# one of them, so the other club's own record innings simply never appeared on
# its own records page. See services/club_grades.py.
_OURS_GAMES = club_game_sql("g", "org_id")
_APPEARANCE_PLAYED = appearance_counts_as_match("ga")

# The club's season totals, copied out of `v_effective_player_season_stats` once
# per request into a temp table of this name. See `ensure_club_pss` in
# get_records.
_CLUB_PSS = "_club_pss"

# About how many queries one record-book build runs; only used to show progress inside a long build.
EXPECTED_QUERIES = 38

GRID_STEP_TIMEOUT_SECONDS = 25.0


def _grid_step_timeout_ms() -> int:
    """How long the games-vs-profile step may run, in ms (BETTERSTATS_RECORDS_GRID_TIMEOUT seconds; 0 = no limit).
    A number that is not a positive one falls back to the default, so a typo never removes the bound."""
    raw = os.environ.get("BETTERSTATS_RECORDS_GRID_TIMEOUT", "").strip()
    if raw:
        try:
            v = float(raw)
            if v == 0:
                return 0
            if v > 0:
                return max(1, int(v * 1000))
        except ValueError:
            pass
    return int(GRID_STEP_TIMEOUT_SECONDS * 1000)

# The club's own per-innings rows, copied out of the views once per request the
# same way (see `ensure_club_innings` in get_records): batting innings, bowling
# spells, fielding rows, bare roster appearances, and the games those rows are
# in. Anything named here is created on first use.
_CLUB_INNINGS_TABLES = ("_club_bi", "_club_bs", "_club_fs", "_club_ga", "_club_roles", "_club_games")


def _appearances_sql(match_grade_filter: str, season_clause: str, finals_clause: str) -> str:
    """Every (player, game, season) the club's players were IN, at any level.

    Four ways to be in a game, the same four the player profile's MATCHES
    figure unions (``aggregations._scoped_games_played``): a batting innings
    (a did-not-bat row included), a bowling spell, a fielding row, and a bare
    roster appearance. A board's own per-innings rows only ever answer "did
    something of this kind in the game", so a career board that counted its own
    rows read matches BATTED in (or bowled in) beside a profile that read
    matches PLAYED. Shared by the Most Matches board and by
    :func:`get_records`' correction of the ``matches`` column on the career
    boards, so the two cannot disagree about what a match played is.
    """
    def arm(select: str, table: str, alias: str, extra: str = "") -> str:
        return f"""
                SELECT {select}
                FROM {table}
                JOIN _club_games g ON g.id = {alias}.game_id
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons s ON s.id = gr.season_id
                WHERE {_OURS_GAMES}{extra}
                  {match_grade_filter}
                  {season_clause}
                  {finals_clause}"""
    return (
        arm("bi.player_id, bi.game_id, gr.season_id",
            "_club_bi bi", "bi")
        + "\n                UNION"
        + arm("bs.player_id, bs.game_id, gr.season_id",
              "_club_bs bs", "bs")
        + "\n                UNION"
        + arm("fs.player_id, fs.game_id, gr.season_id",
              "_club_fs fs", "fs", "\n                  AND NOT fs.sub_only")
        + "\n                UNION\n                -- Named in the side and did nothing measurable in it: still a\n"
          "                -- match played.\n"
        + arm("ga.player_id, ga.game_id, gr.season_id",
              "_club_ga ga", "ga", f"\n                  AND {_APPEARANCE_PLAYED}")
    )

# This record book has always set its own qualification floors (20 wickets for
# a bowling average, 50 overs for an economy). These two are their siblings: a
# strike rate off three innings is a real figure and not a club record.
MIN_SEASON_SR_INNINGS = 10
MIN_SEASON_ECON_BALLS = 300  # 50 overs, matching the all-time economy floor

logger = logging.getLogger(__name__)

# One request to this endpoint runs ~40 separate aggregations, each awaited in
# turn, and an all-time board scans a club's whole history. When the page is
# slow the question is always WHICH of the forty, and the answer has never been
# knowable from outside: it is one HTTP request either way.
#
# So `q` times every query it runs and names it after the variable the result
# lands in, which is what the boards are called on the payload anyway. A slow
# request logs the worst offenders; nothing is logged for an ordinary one, or
# a public page would write a line per visit.
SLOW_RECORDS_LOG_MS = 2000.0
SLOW_RECORDS_LOG_TOP = 8

_ASSIGN_RE = re.compile(r"^\s*(\w+)\s*=\s*await\s+q\(")


# A grade's display name is the club's own override for that grade NAME, falling back to
# a merge alias's canonical name, then to the grade's own. It depends only on the grade,
# so a board that ranks thousands of partnerships works it out once per DISTINCT grade
# from the CTE `base` (which must expose `grade_id` and `grade_raw`), never once per row.
# As two LATERAL subqueries on the partnership rows themselves, the override lookup
# (it cannot use an index on a name) scanned every grade on the platform for every row
# whenever the planner declined to cache it: Payneham, 53,000 rows x 31,000 grades,
# 47s per board. `MATERIALIZED` keeps the planner from folding it back into the rows.
_GRADE_NAMES_CTE = """
    names AS MATERIALIZED (
        SELECT x.grade_id,
               COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, x.grade_raw)) AS grade_name
        FROM (SELECT DISTINCT grade_id, grade_raw FROM base) x
        LEFT JOIN LATERAL (
            SELECT canonical_name FROM grade_merge_logs gml
            WHERE gml.org_id = CAST(:org_id AS UUID)
              AND gml.alias_name = x.grade_raw
              AND gml.undone_at IS NULL
            LIMIT 1
        ) am ON TRUE
        LEFT JOIN LATERAL (
            SELECT gr2.display_name_override FROM grades gr2
            JOIN seasons s2 ON s2.id = gr2.season_id
            WHERE s2.organisation_id = CAST(:org_id AS UUID)
              AND gr2.name = COALESCE(am.canonical_name, x.grade_raw)
              AND gr2.display_name_override IS NOT NULL
            LIMIT 1
        ) gdn ON TRUE
    )
"""


def _query_label(depth: int = 2) -> str:
    """The name of the variable the awaited query is being assigned to.

    A multi-line call reports its line differently across Python versions (the
    statement's first line before 3.11, the exact position after), so this
    scans BACK from wherever the frame says it is to the nearest
    ``name = await q(``. Falls back to the line number, which still identifies
    the query, just less readably.
    """
    try:
        frame = sys._getframe(depth)
        path, lineno = frame.f_code.co_filename, frame.f_lineno
        for n in range(lineno, max(lineno - 200, 0), -1):
            m = _ASSIGN_RE.match(linecache.getline(path, n))
            if m:
                return m.group(1)
        return f"line:{lineno}"
    except Exception:  # a label is a diagnostic, never a reason to fail a request
        return "unknown"


router = APIRouter(prefix="/records", tags=["records"])

_LIMIT = 25


@router.get("/{org_id}/grades")
async def get_records_grades(
    org_id: str,
    season_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    """Return grades for the org, optionally scoped to a season."""
    q = (
        select(Grade)
        .join(Season, Season.id == Grade.season_id)
        .where(Season.organisation_id == uuid.UUID(org_id))
    )
    if season_id:
        q = q.where(Grade.season_id == uuid.UUID(season_id))
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    if hiding.active:
        q = q.where(Grade.id.not_in(list(hiding.grade_ids)))
    result = await db.execute(q.order_by(text("NULLIF(regexp_replace(grades.name, '[^0-9].*', ''), '')::int NULLS LAST"), Grade.name))
    grades = result.scalars().all()
    if grades:
        seen: set[str] = set()
        out = []
        for g in grades:
            if g.name not in seen:
                seen.add(g.name)
                out.append({
                    "id": str(g.id),
                    "name": g.name,
                    "season_id": str(g.season_id),
                    # Confirmed label, else the name-based guess — same resolution
                    # the admin grade list uses, so the two never disagree.
                    "category": g.category or suggest_category(g.name),
                })
        return out

    # DB has no grades — fall back to the Grassroots grades endpoint (one call per
    # season). Needs the raw CA season GUID (grassroots_id), not our per-club id.
    org = await db.get(Organisation, uuid.UUID(org_id))
    if not org:
        return []

    db_seasons_res = await db.execute(select(Season).where(Season.organisation_id == uuid.UUID(org_id)))
    db_seasons_list = [
        {"id": str(s.id), "name": s.name, "grassroots_id": s.grassroots_id}
        for s in db_seasons_res.scalars().all()
    ]

    api_grades: list[dict] = []
    gr_seasons = [s for s in db_seasons_list if s.get("grassroots_id")]
    grassroots_results = await asyncio.gather(
        *[playhq_client.get_grades(org_id, s["grassroots_id"]) for s in gr_seasons],
        return_exceptions=True,
    )
    seen_ids2: set[str] = set()
    for s, res in zip(gr_seasons, grassroots_results):
        if isinstance(res, list):
            for g in res:
                gid = g.get("id")
                if gid and gid not in seen_ids2:
                    seen_ids2.add(gid)
                    api_grades.append({**g, "_season_id": s["id"]})

    if not api_grades:
        return []

    seen: set[str] = set()
    out: list[dict] = []
    for g in api_grades:
        gid = g.get("id")
        gname = g.get("name", "")
        if not gid or not gname or gid in seen:
            continue
        # Determine season_id: from nested season object or from per-season fallback tag
        g_season_id = str((g.get("season") or {}).get("id", "") or g.get("_season_id", ""))
        if season_id and g_season_id != season_id:
            continue
        seen.add(gid)
        out.append({"id": gid, "name": gname, "season_id": g_season_id})
    return sorted(out, key=lambda x: x["name"])


@router.get("/{org_id}")
async def get_records(
    org_id: str,
    season_id: str | None = Query(None),
    grade_id: str | None = Query(None),
    grade_name: str | None = Query(None),
    finals_only: bool = Query(False),
    captain_only: bool = Query(False),
    gender: str | None = Query(None),
    categories: str | None = Query(
        None,
        description=(
            "Comma-separated grade categories to count — senior, junior, womens, "
            "masters, mixed, or 'all'. Omitted uses the club's own default, which "
            "leaves junior out. Ignored when an explicit grade is picked."
        ),
    ),
    formats: str | None = Query(
        None,
        description=(
            "Comma-separated match formats to count — two_day, one_day, t20, or "
            "'all'. Matched per FIXTURE against each game's own match_format, "
            "not per grade, so a grade that plays both is split correctly. "
            "Omitted applies no format filter."
        ),
    ),
    competitions: str | None = Query(
        None,
        description=(
            "Comma-separated club competition ids to count. A competition is "
            "the club's own named group of grades (services/competitions.py), "
            "seeded one per association — so this is what tells one "
            "association's cricket from another's, and one competition of an "
            "association from the next. Omitted applies no competition filter."
        ),
    ),
    debug_timing: bool = Query(
        False,
        description=(
            "Return a per-query timing breakdown as `_query_timings`, slowest "
            "first. Diagnostic: this endpoint runs ~40 aggregations in one "
            "request, and this is how to see which of them a slow page is "
            "waiting on. Only answered for a viewer who may already see the "
            "club's private data (its own admins and Better staff); everyone "
            "else gets the ordinary payload."
        ),
    ),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    asked = dict(season_id=season_id, grade_id=grade_id, grade_name=grade_name, finals_only=finals_only,
                 captain_only=captain_only, gender=gender, categories=categories, formats=formats,
                 competitions=competitions)
    if not debug_timing and records_cache.cacheable("records", **asked):
        # What this viewer's club hides at grade level (a public visitor of a club that hides its juniors) is
        # part of the kept payload's key; the hidden PLAYERS are taken off a copy for each request.
        hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
        payload = await records_cache.get(db, "records", org_id, hidden_grade_ids=hiding.grade_ids,
                                          viewer=viewer, **asked)
        can_view_private = await user_can_view_org_private(db, viewer, org_id)
        hidden = set() if can_view_private else await player_visibility.hidden_player_ids(db, org_id)
        return player_visibility.prune_hidden(payload, hidden)
    # Everything else (a request with debug_timing, or one the cache does not take) runs the build with the
    # viewer's own reads inside it, timed in place, exactly as it always has.
    sink: dict | None = {} if debug_timing else None
    payload = await build_records(db, org_id, viewer=viewer, inline_viewer=True, timings_sink=sink, **asked)
    if sink is not None:
        # Attached only for a viewer who may already see this club's private data; the ordinary payload
        # must not grow a key for everybody else.
        if sink.pop("_can_view_private", False):
            payload["_query_timings"] = sink
    return payload


async def build_records(
    db: AsyncSession,
    org_id: str,
    *,
    season_id: str | None = None,
    grade_id: str | None = None,
    grade_name: str | None = None,
    finals_only: bool = False,
    captain_only: bool = False,
    gender: str | None = None,
    categories: str | None = None,
    formats: str | None = None,
    competitions: str | None = None,
    hidden_grade_ids=(),
    viewer: User | None = None,
    inline_viewer: bool = False,
    timings_sink: dict | None = None,
    degraded: list | None = None,
) -> dict:
    """The record book as `get_records` answers it.

    Two ways to call it. `inline_viewer=True` is the request path: the viewer's own reads (which junior grades
    their club hides from them, whether they may see private data, which players the club hides) run inside the
    build, timed with the rest, and the hidden players are taken off the result. Without it (what
    `services/records_cache.py` does) the build is the same book BEFORE the hidden-player pass, for the grades in
    `hidden_grade_ids`: that pass depends on who is asking, so the route applies it to each request's own copy of
    the kept payload. `degraded` collects a note for each step that failed and was skipped, so a caller that keeps
    the result can refuse to keep one that is missing a step. `timings_sink` is filled with the per-query
    breakdown (and `_can_view_private`) when the caller asked for it."""
    request_started = time.perf_counter()
    # Every query this request runs, in the order it ran, as
    # {label, ms, rows}. Filled by `q` below.
    timings: list[dict] = []

    async def _timed(label: str, coro):
        """Run an awaitable and record what it cost, under a given name."""
        started = time.perf_counter()
        try:
            return await coro
        finally:
            timings.append({
                "n": len(timings),          # where in the request it ran
                "label": label,
                "ms": round((time.perf_counter() - started) * 1000, 1),
                "rows": None,
            })
            rebuild_progress.hint(len(timings), EXPECTED_QUERIES)

    # An explicitly picked grade beats the category default: someone who chose
    # "Under 14s" wants the juniors. Resolved to nothing in that case, so every
    # clause below sees an inactive scope and emits no SQL.
    # Postgres JIT-compiles any statement it costs above `jit_above_cost`, and
    # every board that reads `v_effective_player_season_stats` plans at ~5.3M —
    # past the inline and optimise thresholds too. Measured on production: 177
    # functions, 505ms to COMPILE a board that then runs in ~580ms, and this
    # endpoint reads that view fourteen times. There is nothing here JIT can win
    # back: these are sub-second analytical queries over a wide UNION view, not
    # the minutes-long scans it exists to speed up. SET LOCAL, so it lasts
    # exactly this transaction and no pooled connection carries it away.
    await _timed("SET LOCAL jit = off", db.execute(text("SET LOCAL jit = off")))

    # Junior grades the club hides from THIS viewer come off every board, and
    # stay off when a grade is picked below (`formats_only` keeps them).
    if inline_viewer:
        hidden_grade_ids = (await _timed(
            "public_junior_hiding", public_junior_hiding(db, viewer, org_id, with_players=False)
        )).grade_ids
    scope = await _timed(
        "resolve_scope",
        grade_scope.resolve_scope(
            db, org_id, categories, formats=formats, competitions=competitions,
            hidden_grade_ids=hidden_grade_ids, senior_tally=True,
        ),
    )
    if grade_id or grade_name:
        scope = scope.formats_only()
    scope_active = bool(scope is not None and scope.active)
    scope_clause = scope.clause("g.grade_id") if scope_active else ""

    # If grade_id supplied, resolve grade name (for manual record filtering) and season if missing
    manual_grade_name: str | None = None
    if grade_id:
        grade = await db.get(Grade, uuid.UUID(grade_id))
        if grade:
            manual_grade_name = grade.name
            if not season_id:
                season_id = str(grade.season_id)

    # Resolve season year for filtering manual records (season_year is an int, not a UUID)
    manual_season_year: int | None = None
    if season_id:
        season_obj = await db.get(Season, uuid.UUID(season_id))
        if season_obj:
            if season_obj.year is not None:
                manual_season_year = season_obj.year
            else:
                m = re.search(r'(\d{4})', season_obj.name or '')
                if m:
                    manual_season_year = int(m.group(1))

    # Expand canonical season to include any merged-in alias seasons.
    from app.services.season_aliases import resolve_season_filter
    season_ids = await _timed(
        "resolve_season_filter",
        resolve_season_filter(db, org_id, season_id, include_shared=True),
    )

    p = {"org_id": org_id, "limit": _LIMIT}
    if season_ids:
        p["season_ids"] = season_ids
    if grade_id:
        p["grade_id"] = grade_id
    if grade_name:
        p["grade_name"] = grade_name
    if gender:
        p["gender"] = gender
    if scope_active:
        scope.bind(p)

    # Clauses for game-level queries (partnerships) that already JOIN games g
    game_season_clause = " JOIN grades gr ON gr.id = g.grade_id AND gr.season_id = ANY(:season_ids)" if season_ids else ""

    # Partnership queries now always JOIN grades gr for grade_name; season filter via WHERE
    partnership_season_clause = " AND gr.season_id = ANY(:season_ids)" if season_ids else ""

    # Merge-aware grade match: also include grades that were merged (aliased) into the selected grade.
    _grade_match = (
        "(COALESCE(gr.display_name_override, gr.name) = :grade_name"
        " OR EXISTS (SELECT 1 FROM grade_merge_logs gml"
        " WHERE gml.org_id = CAST(:org_id AS UUID)"
        " AND gml.alias_name = gr.name AND gml.undone_at IS NULL"
        " AND (gml.canonical_name = :grade_name"
        " OR EXISTS (SELECT 1 FROM grades gr2 JOIN seasons s2 ON s2.id = gr2.season_id"
        " WHERE gr2.name = gml.canonical_name AND s2.organisation_id = CAST(:org_id AS UUID)"
        " AND gr2.display_name_override = :grade_name))))"
    )

    # Grade filter clause — prefer grade_name (cross-season) over grade_id (season-specific)
    if grade_name:
        game_grade_clause  = f" AND {_grade_match}"
        pairs_grade_clause = f" AND {_grade_match}"
        pairs_game_join = (
            " JOIN v_effective_games g ON g.id = pt.game_id JOIN grades gr ON gr.id = g.grade_id AND gr.season_id = ANY(:season_ids)"
            if season_ids else
            " JOIN v_effective_games g ON g.id = pt.game_id JOIN grades gr ON gr.id = g.grade_id"
        )
    else:
        # A picked grade narrows to that grade; the scope clause is APPENDED
        # rather than replaced, so a Match Type filter still bites inside it.
        game_grade_clause  = (" AND g.grade_id = :grade_id" if grade_id else "") + scope_clause
        pairs_grade_clause = (" AND g.grade_id = :grade_id" if grade_id else "") + scope_clause
        pairs_game_join = (
            " JOIN v_effective_games g ON g.id = pt.game_id JOIN grades gr ON gr.id = g.grade_id AND gr.season_id = ANY(:season_ids)"
            if season_ids else
            # scope_active belongs here too: pairs_grade_clause below references
            # g.grade_id, so without the join the query would name a missing alias.
            (" JOIN v_effective_games g ON g.id = pt.game_id JOIN grades gr ON gr.id = g.grade_id"
             if (grade_id or finals_only or scope_active) else "")
        )

    # Inline WHERE additions for player_season_stats aggregate queries
    pss_season_clause  = "AND pss.season_id = ANY(:season_ids) " if season_ids else ""
    pss_gender_clause  = "AND p.gender = :gender " if gender else ""

    # THE CLUB HAS TO REACH THE VIEW, NOT JUST THE PLAYERS TABLE BESIDE IT.
    # Every board below joins `players p` and filters `p.organisation_id`, and
    # that lands too late: the planner builds the whole of
    # v_effective_player_season_stats for every club on the platform — a seq
    # scan of all 315,288 player_season_stats rows with migration 060's
    # org-scoping EXISTS run as a correlated subplan once per row, 2.2 MILLION
    # buffer hits, ~480ms — and only then hash-joins the 101 players that were
    # wanted all along. Naming those players up front is a plain restriction on
    # the view's OWN player_id, which pushes into each UNION ALL branch and
    # reads idx_pss_player. Measured on production: one board 514ms -> 0.9ms,
    # returning the same 54 rows either way.
    #
    # IT MUST BE A BOUND ARRAY AND NEVER A SUBQUERY. The same board written
    # `pss.player_id = ANY (SELECT id FROM players WHERE organisation_id = ...)`
    # is planned as a semi-join against the un-narrowed view and takes 49.8
    # SECONDS — 57,000x worse than the array and 97x worse than doing nothing
    # at all. Do not "tidy" this back into a subquery.
    #
    # CAST, because a club with no players binds an EMPTY list and asyncpg
    # cannot infer an array's type from one: the same trap the vote-medals note
    # in CLAUDE.md documents for a bare `:param IS NULL`. An empty array
    # correctly matches nothing, which is what a club with no players holds.
    club_ids_res = await _timed("club_player_ids", db.execute(
        text("SELECT id FROM players WHERE organisation_id = :org_id"),
        {"org_id": org_id},
    ))
    p["club_player_ids"] = [str(r[0]) for r in club_ids_res]
    pss_club_clause = "AND pss.player_id = ANY(CAST(:club_player_ids AS uuid[])) "

    # THE SEASON TOTALS ARE READ ONCE, NOT FOURTEEN TIMES. Every unfiltered
    # board that sums a season figure used to read `v_effective_player_season_
    # stats` itself, and each read rebuilds the whole view (the synced rows, the
    # hand-entered and imported games rolled up per match, the re-sourced
    # seasons) at about 0.7 to 1s a time: a flat 10s for the request, whatever
    # the club's size. The club's rows are copied out once, bound by the same
    # player-id array, and the boards read the copy. It is a copy of exactly
    # what the view returns for those players, so no board's figure changes.
    #
    # LAZY, so a request that never reads it (a category, format or grade filter
    # sends most boards to the per-innings views) pays nothing. A temp table is
    # per connection and goes with the transaction; the DROP IF EXISTS covers a
    # pooled connection that kept one because somebody committed mid-request.
    club_pss_ready = False

    async def ensure_club_pss() -> None:
        nonlocal club_pss_ready
        if club_pss_ready:
            return
        await _timed("club_pss", _create_club_pss())
        club_pss_ready = True

    # THE CLUB'S PER-INNINGS ROWS, READ ONCE AS WELL. Under a category, format
    # or competition scope (the default for any club that hides its juniors)
    # nearly every board reads the batting, bowling and fielding views joined to
    # the games view, and each read scanned every innings row on the platform
    # before joining to the club's 150 players: 0.5 to 1.5s a board, 20 boards.
    # Telling the planner the club's player ids does not fix it by itself: the
    # views' paired-duplicate test is written as a LEFT JOIN ... IS NULL, which
    # it costs at 0.5% of the rows, so a bound array alone was measured turning a
    # 0.8s board into a 20s one. Copying the club's rows out once, with the same
    # bound array, costs about 0.2s whatever the plan the boards would have got,
    # and the temp tables are ANALYZEd so every board is planned on real counts.
    #
    # The copies are of exactly what the views return for these players, and the
    # games copy holds every game one of those rows is in, so a board that joins
    # the two (as every one of them does) sees the same rows it saw before. The
    # team, partnership and milestone reads do not go through here.
    club_innings_ready = False

    async def ensure_club_innings() -> None:
        nonlocal club_innings_ready
        if club_innings_ready:
            return
        await _timed("club_innings", _create_club_innings())
        club_innings_ready = True

    async def _create_club_innings() -> None:
        ids = {"club_player_ids": p["club_player_ids"]}
        for t in _CLUB_INNINGS_TABLES:
            await db.execute(text(f"DROP TABLE IF EXISTS {t}"))
        for table, source in (
            ("_club_bi", "v_effective_batting_innings"),
            ("_club_bs", "v_effective_bowling_spells"),
            ("_club_fs", "v_effective_fielding_stats"),
            ("_club_ga", "game_appearances"),
            # Who captained / kept, synced and hand-entered games alike (migration 382).
            ("_club_roles", "v_game_roles"),
        ):
            await db.execute(text(
                f"CREATE TEMP TABLE {table} AS SELECT * FROM {source} x "
                "WHERE x.player_id = ANY(CAST(:club_player_ids AS uuid[]))"), ids)
        # An array built from the copies, not `IN (SELECT ...)`: a semi-join
        # against the games view is a scan of every game on the platform.
        await db.execute(text(
            "CREATE TEMP TABLE _club_games AS SELECT * FROM v_effective_games g "
            "WHERE g.id = ANY(ARRAY("
            " SELECT game_id FROM _club_bi UNION SELECT game_id FROM _club_bs"
            " UNION SELECT game_id FROM _club_fs UNION SELECT game_id FROM _club_ga"
            " UNION SELECT game_id FROM _club_roles))"))
        await db.execute(text(
            "ANALYZE _club_bi, _club_bs, _club_fs, _club_ga, _club_roles, _club_games"))

    async def _create_club_pss() -> None:
        await db.execute(text(f"DROP TABLE IF EXISTS {_CLUB_PSS}"))
        await db.execute(text(
            f"CREATE TEMP TABLE {_CLUB_PSS} AS "
            "SELECT * FROM v_effective_player_season_stats pss "
            "WHERE pss.player_id = ANY(CAST(:club_player_ids AS uuid[]))"),
            {"club_player_ids": p["club_player_ids"]})
    gender_clause      = f" AND p.gender = :gender" if gender else ""

    # When grade_name active: game-level join/where templates for batting and bowling
    _gw_season = "AND s.id = ANY(:season_ids)" if season_ids else ""
    finals_clause = "AND g.is_final = TRUE" if finals_only else ""
    captain_bat_join = (
        " JOIN v_game_roles gap ON gap.game_id = bi.game_id AND gap.player_id = bi.player_id AND gap.is_captain = TRUE"
        if captain_only else ""
    )
    captain_bowl_join = (
        " JOIN v_game_roles gap ON gap.game_id = bs.game_id AND gap.player_id = bs.player_id AND gap.is_captain = TRUE"
        if captain_only else ""
    )
    _bat_join = (
        "JOIN _club_bi bi ON bi.player_id = p.id"
        " JOIN _club_games g ON g.id = bi.game_id"
        " JOIN grades gr ON gr.id = g.grade_id"
        " JOIN seasons s ON s.id = gr.season_id"
    ) + captain_bat_join
    _bat_where = (
        f"WHERE p.organisation_id = :org_id AND {_grade_match}"
        f" {_gw_season}"
        f" {finals_clause}"
        f"{gender_clause}"
        f"{scope_clause}"
        " AND NOT COALESCE(bi.did_not_bat, FALSE)"
        " AND LOWER(COALESCE(bi.dismissal_type,'')) NOT IN ('absent','did not bat','dnb')"
    )
    _bowl_join = (
        "JOIN _club_bs bs ON bs.player_id = p.id"
        " JOIN _club_games g ON g.id = bs.game_id"
        " JOIN grades gr ON gr.id = g.grade_id"
        " JOIN seasons s ON s.id = gr.season_id"
    ) + captain_bowl_join
    _bowl_where = (
        f"WHERE p.organisation_id = :org_id AND {_grade_match}"
        f" {_gw_season}"
        f" {finals_clause}"
        f"{gender_clause}"
        f"{scope_clause}"
    )

    async def q(sql: str, params: dict | None = None) -> list[dict]:
        label = _query_label()
        if _CLUB_PSS in sql:
            await ensure_club_pss()
        if any(t in sql for t in _CLUB_INNINGS_TABLES):
            await ensure_club_innings()
        # A board that reads the club's copies runs without nested loops. Its
        # games filter (three ORs and a stack of `= ANY(array)` tests) is
        # costed at about a hundredth of the rows it returns, and on that
        # estimate the planner joined 14,000 appearance rows to it as a nested
        # loop: 18 million comparisons, 6.6s for one board. Every table those
        # joins touch is a small copy or a reference table, so a hash join is
        # never the wrong answer here. Set around the one statement and not for
        # the request: the season-totals view and the team and partnership
        # boards were tuned under the default planner and keep it.
        club_sql = any(t in sql for t in _CLUB_INNINGS_TABLES)
        if club_sql:
            await db.execute(text("SET LOCAL enable_nestloop = off"))
        started = time.perf_counter()
        rows = await db.execute(text(sql), params or p)
        # Not in a `finally`: a statement that failed has aborted the
        # transaction, and a second error here would bury the real one.
        if club_sql:
            await db.execute(text("SET LOCAL enable_nestloop = on"))
        # A row carrying sr_counted / econ_counted has its coverage folded into
        # the pair every rate rides with; every other row passes through
        # untouched, so nothing in this book changes shape for a query that
        # never asked. See services/rate_coverage.py.
        out = [_with_rate_coverage(dict(r)) for r in rows.mappings().all()]
        timings.append({
            "n": len(timings),
            "label": label,
            "ms": round((time.perf_counter() - started) * 1000, 1),
            "rows": len(out),
        })
        rebuild_progress.hint(len(timings), EXPECTED_QUERIES)
        return out

    # Whether to use per-game queries (required for grade_name or finals_only)
    # A category exclusion forces the per-game path for the same reason a
    # finals or captain filter does: CA's season aggregates carry no grade, so
    # they cannot answer "not the juniors". Like those two, this means a club's
    # aggregate-only BetterImport residuals sit out a filtered board — they have
    # no per-innings rows for a best-innings or best-figures record anyway.
    use_game_level = bool(grade_name or finals_only or captain_only or scope_active)
    # Grade filter fragment for use-game-level queries that don't use _grade_match
    _match_grade_filter = (f"AND {_grade_match}{scope_clause}" if grade_name else scope_clause)

    # For the no-grade-name path (with or without finals_only/captain_only): same joins as
    # grade_name but without the grade filter. Also used (unconditionally, regardless of
    # use_game_level) by the per-innings high-score/best-figures queries below, so this must
    # stay correct for the plain "no filters at all" case too.
    if not grade_name:
        _bat_join_ng = (
            "JOIN _club_bi bi ON bi.player_id = p.id"
            " JOIN _club_games g ON g.id = bi.game_id"
            " JOIN grades gr ON gr.id = g.grade_id"
            " JOIN seasons s ON s.id = gr.season_id"
        ) + captain_bat_join
        _bat_where_ng = (
            f"WHERE p.organisation_id = :org_id"
            f" {_gw_season}"
            + scope_clause
            + (" AND g.is_final = TRUE" if finals_only else "")
            + (f" AND p.gender = :gender" if gender else "")
            + " AND NOT COALESCE(bi.did_not_bat, FALSE)"
            + " AND LOWER(COALESCE(bi.dismissal_type,'')) NOT IN ('absent','did not bat','dnb')"
        )
        _bowl_join_ng = (
            "JOIN _club_bs bs ON bs.player_id = p.id"
            " JOIN _club_games g ON g.id = bs.game_id"
            " JOIN grades gr ON gr.id = g.grade_id"
            " JOIN seasons s ON s.id = gr.season_id"
        ) + captain_bowl_join
        _bowl_where_ng = (
            f"WHERE p.organisation_id = :org_id"
            f" {_gw_season}"
            + scope_clause
            + (" AND g.is_final = TRUE" if finals_only else "")
            + (f" AND p.gender = :gender" if gender else "")
        )
    else:
        _bat_join_ng = _bat_join
        _bat_where_ng = _bat_where
        _bowl_join_ng = _bowl_join
        _bowl_where_ng = _bowl_where

    # For queries that need the right join/where based on context
    _eff_bat_join = _bat_join if grade_name else _bat_join_ng
    _eff_bat_where = _bat_where if grade_name else _bat_where_ng
    _eff_bowl_join = _bowl_join if grade_name else _bowl_join_ng
    _eff_bowl_where = _bowl_where if grade_name else _bowl_where_ng

    # A CLUB'S HISTORY AND HAND-TYPED TOTALS HAVE NO SCORECARDS, SO A FILTERED
    # BOARD LOST THEM. The default junior lens (every club with a junior
    # programme) and any match type or competition send the career boards down
    # the per-innings path, which cannot see a history-book import, a season
    # adjustment, the career lump or a season CA reports with no scorecards.
    # Kalamunda's leading run scorer and wicket takers were all of that kind.
    # The Leaderboard reads them back; this does too, for the plain lens only
    # (a picked grade, finals and captain are a different question, as they are
    # for the Leaderboard's own residual CTE). Players without such a row keep
    # the exact row they had. See services/records_residuals.py.
    p["blimit"] = _LIMIT
    merge_residuals = bool(
        use_game_level and scope_active
        and not (grade_id or grade_name or finals_only or captain_only))
    residual_by_player: dict[str, dict] = {}
    residual_bat: dict[str, dict] = {}
    residual_bowl: dict[str, dict] = {}
    if merge_residuals:
        try:
            await ensure_club_innings()
            await ensure_club_pss()
            await db.execute(text("SET LOCAL enable_nestloop = off"))
            residual_by_player = await _timed(
                "residual_totals",
                records_residuals.load_totals(
                    db, scope, p,
                    season_clause=(" " + pss_season_clause) if pss_season_clause else "",
                    gender_clause=(" " + pss_gender_clause) if pss_gender_clause else ""))
            await db.execute(text("SET LOCAL enable_nestloop = on"))
            if residual_by_player:
                rp = {**p, "res_ids": list(residual_by_player)}
                for r in await q(f"""
                    SELECT p.id::text AS player_id,
                           COALESCE(SUM(bi.runs), 0) AS runs, COUNT(*) AS innings,
                           COUNT(*) FILTER (WHERE bi.not_out) AS not_outs,
                           COUNT(DISTINCT bi.game_id) AS matches, MAX(bi.runs) AS high_score,
                           COUNT(*) FILTER (WHERE bi.runs >= 50 AND bi.runs < 100) AS fifties,
                           COUNT(*) FILTER (WHERE bi.runs >= 100) AS hundreds
                    FROM players p {_eff_bat_join}
                    {_eff_bat_where}
                      AND p.id = ANY(CAST(:res_ids AS uuid[]))
                    GROUP BY p.id
                """, rp):
                    residual_bat[r["player_id"]] = r
                for r in await q(f"""
                    SELECT p.id::text AS player_id,
                           COALESCE(SUM(bs.wickets), 0) AS wickets, COALESCE(SUM(bs.runs), 0) AS runs,
                           COUNT(DISTINCT bs.game_id) AS matches,
                           COUNT(*) FILTER (WHERE bs.wickets >= 5) AS five_fors,
                           COALESCE(SUM({rc.overs_to_balls_sql('bs.overs')}), 0) AS balls
                    FROM players p {_eff_bowl_join}
                    {_eff_bowl_where}
                      AND p.id = ANY(CAST(:res_ids AS uuid[]))
                    GROUP BY p.id
                """, rp):
                    residual_bowl[r["player_id"]] = r
                # Room for the residual players the boards are about to replace.
                p["blimit"] = _LIMIT + len(residual_by_player)
        except Exception:
            # A failure here must leave the boards as they were, not blank the page.
            await rollback_keeping(db, viewer)
            logging.getLogger(__name__).exception(
                "records residual totals failed for org %s", org_id)
            if degraded is not None:
                degraded.append("residual totals")
            residual_by_player = {}
            p["blimit"] = _LIMIT
            # The temp copies went with the rolled-back transaction.
            club_innings_ready = False
            club_pss_ready = False

    # ── Batting ────────────────────────────────────────────────────────────────────────

    if use_game_level:
        top_career_runs = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COALESCE(SUM(bi.runs), 0) AS runs,
                   COUNT(*) AS innings,
                   COUNT(*) FILTER (WHERE bi.not_out) AS not_outs,
                   COUNT(DISTINCT bi.game_id) AS matches,
                   MAX(bi.runs) AS high_score,
                   ROUND(SUM(bi.runs)::numeric /
                       NULLIF(COUNT(*) - COUNT(*) FILTER (WHERE bi.not_out), 0), 2) AS average
            FROM players p {_eff_bat_join}
            {_eff_bat_where}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(bi.runs) > 0
            ORDER BY runs DESC LIMIT :blimit
        """)
    else:
        top_career_runs = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COALESCE(SUM(pss.runs), 0)            AS runs,
                   COALESCE(SUM(pss.batting_innings), 0) AS innings,
                   COALESCE(SUM(pss.not_outs), 0)        AS not_outs,
                   COALESCE(SUM(pss.matches), 0)         AS matches,
                   MAX(pss.high_score)                   AS high_score,
                   ROUND(SUM(pss.runs)::numeric /
                       NULLIF(SUM(pss.batting_innings) - SUM(pss.not_outs), 0), 2) AS average
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(pss.runs) > 0
            ORDER BY runs DESC LIMIT :limit
        """)

    # Every qualifying innings competes for a leaderboard slot, not just each player's single
    # best — a player can legitimately hold more than one of the top spots.
    top_high_scores = await q(f"""
        SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
               bi.runs, bi.not_out, s.name AS season_name
        FROM players p {_eff_bat_join}
        {_eff_bat_where}
          AND bi.runs IS NOT NULL AND bi.runs > 0
        ORDER BY bi.runs DESC LIMIT :limit
    """)

    if use_game_level:
        top_batting_avg = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   ROUND(SUM(bi.runs)::numeric /
                       NULLIF(COUNT(*) - COUNT(*) FILTER (WHERE bi.not_out), 0), 2) AS average,
                   COALESCE(SUM(bi.runs), 0) AS runs,
                   COUNT(*) AS innings,
                   COUNT(DISTINCT bi.game_id) AS matches
            FROM players p {_eff_bat_join}
            {_eff_bat_where}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING (COUNT(*) - COUNT(*) FILTER (WHERE bi.not_out)) >= 10
            ORDER BY average DESC LIMIT :blimit
        """)
    else:
        top_batting_avg = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   ROUND(SUM(pss.runs)::numeric /
                       NULLIF(SUM(pss.batting_innings) - SUM(pss.not_outs), 0), 2) AS average,
                   COALESCE(SUM(pss.runs), 0)            AS runs,
                   COALESCE(SUM(pss.batting_innings), 0) AS innings,
                   COALESCE(SUM(pss.matches), 0)         AS matches
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING (SUM(pss.batting_innings) - SUM(pss.not_outs)) >= 10
            ORDER BY average DESC LIMIT :limit
        """)

    if use_game_level:
        most_fifties = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COUNT(*) FILTER (WHERE bi.runs >= 50 AND bi.runs < 100) AS fifties,
                   COALESCE(SUM(bi.runs), 0) AS runs,
                   COUNT(DISTINCT bi.game_id) AS matches
            FROM players p {_eff_bat_join}
            {_eff_bat_where}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING COUNT(*) FILTER (WHERE bi.runs >= 50 AND bi.runs < 100) > 0
            ORDER BY fifties DESC LIMIT :blimit
        """)
    else:
        most_fifties = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COALESCE(SUM(pss.fifties), 0)  AS fifties,
                   COALESCE(SUM(pss.runs), 0)     AS runs,
                   COALESCE(SUM(pss.matches), 0)  AS matches
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(pss.fifties) > 0
            ORDER BY fifties DESC LIMIT :limit
        """)

    if use_game_level:
        most_hundreds = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COUNT(*) FILTER (WHERE bi.runs >= 100) AS hundreds,
                   COALESCE(SUM(bi.runs), 0) AS runs,
                   COUNT(DISTINCT bi.game_id) AS matches
            FROM players p {_eff_bat_join}
            {_eff_bat_where}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING COUNT(*) FILTER (WHERE bi.runs >= 100) > 0
            ORDER BY hundreds DESC LIMIT :blimit
        """)
    else:
        most_hundreds = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COALESCE(SUM(pss.hundreds), 0) AS hundreds,
                   COALESCE(SUM(pss.runs), 0)     AS runs,
                   COALESCE(SUM(pss.matches), 0)  AS matches
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(pss.hundreds) > 0
            ORDER BY hundreds DESC LIMIT :limit
        """)

    if use_game_level:
        most_ducks = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COUNT(*) FILTER (WHERE bi.runs = 0 AND NOT COALESCE(bi.not_out, FALSE)) AS ducks,
                   COUNT(*) AS innings
            FROM players p {_eff_bat_join}
            {_eff_bat_where}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING COUNT(*) FILTER (WHERE bi.runs = 0 AND NOT COALESCE(bi.not_out, FALSE)) > 0
            ORDER BY ducks DESC LIMIT :limit
        """)
    else:
        most_ducks = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COALESCE(SUM(pss.ducks), 0)          AS ducks,
                   COALESCE(SUM(pss.batting_innings), 0) AS innings
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(pss.ducks) > 0
            ORDER BY ducks DESC LIMIT :limit
        """)

    if use_game_level:
        most_runs_season = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   SUM(bi.runs) AS runs,
                   COUNT(*) AS innings,
                   s.name AS season_name, s.year AS season_year
            FROM players p {_eff_bat_join}
            {_eff_bat_where}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name), s.id, s.name, s.year
            HAVING SUM(bi.runs) > 0
            ORDER BY runs DESC LIMIT :limit
        """)
    else:
        most_runs_season = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   pss.runs, pss.batting_innings AS innings,
                   s.name AS season_name, s.year AS season_year
            FROM _club_pss pss
            JOIN players p ON p.id = pss.player_id
            JOIN seasons s ON s.id = pss.season_id
            WHERE p.organisation_id = :org_id AND pss.runs > 0
              """ + ("AND pss.season_id = ANY(:season_ids) " if season_ids else "") + pss_club_clause + pss_gender_clause + """
            ORDER BY pss.runs DESC LIMIT :limit
        """)

    # A strike rate record is SEASON by season, never all time, and it is
    # deliberately built from per-innings rows on both paths rather than from a
    # season aggregate. CA's season row carries every run and only the balls
    # somebody typed in, so an all-time figure blends decades of differently
    # scored seasons into one number nobody can check. A range of seasons is a
    # real question and StatLab is where it gets answered — the screen says so.
    #
    # The floor is this record book's own, set alongside its neighbours (20
    # wickets for a bowling average, 50 overs for an economy): a strike rate
    # off three innings is a real figure and not a club record.
    best_strike_rate_season = await q(f"""
        SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
               {rc.strike_rate_sql('bi')} AS strike_rate,
               {rc.batting_covered_count_sql('bi')} AS sr_counted,
               COUNT(*) AS sr_of,
               SUM(bi.runs) FILTER (WHERE {rc.batting_covered_sql('bi')}) AS runs,
               s.name AS season_name, s.year AS season_year
        FROM players p {_eff_bat_join}
        {_eff_bat_where}
        GROUP BY p.id, COALESCE(p.display_name_override, p.name), s.id, s.name, s.year
        HAVING {rc.batting_covered_count_sql('bi')} >= {MIN_SEASON_SR_INNINGS}
        ORDER BY strike_rate DESC NULLS LAST LIMIT :limit
    """)

    best_economy_season = await q(f"""
        SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
               {rc.economy_sql('bs')} AS economy,
               {rc.bowling_covered_count_sql('bs')} AS econ_counted,
               COUNT(*) AS econ_of,
               SUM(bs.wickets) FILTER (WHERE {rc.bowling_covered_sql('bs')}) AS wickets,
               ROUND(SUM(bs.overs) FILTER (WHERE {rc.bowling_covered_sql('bs')}), 1) AS overs,
               s.name AS season_name, s.year AS season_year
        FROM players p {_eff_bowl_join}
        {_eff_bowl_where}
        GROUP BY p.id, COALESCE(p.display_name_override, p.name), s.id, s.name, s.year
        HAVING SUM({rc.overs_to_balls_sql('bs.overs')}) FILTER (WHERE {rc.bowling_covered_sql('bs')})
               >= {MIN_SEASON_ECON_BALLS}
        ORDER BY economy ASC NULLS LAST LIMIT :limit
    """)

    # ── Bowling ────────────────────────────────────────────────────────────────────────

    if use_game_level:
        top_career_wickets = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COALESCE(SUM(bs.wickets), 0) AS wickets,
                   COUNT(DISTINCT bs.game_id) AS matches,
                   COUNT(*) FILTER (WHERE bs.wickets >= 5) AS five_fors,
                   ROUND(SUM(bs.runs)::numeric /
                       NULLIF(SUM(bs.wickets), 0), 2) AS average,
                   ROUND(SUM(bs.runs)::numeric /
                       NULLIF(SUM(bs.overs), 0), 2) AS economy
            FROM players p {_eff_bowl_join}
            {_eff_bowl_where}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(bs.wickets) > 0
            ORDER BY wickets DESC LIMIT :blimit
        """)
    else:
        top_career_wickets = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COALESCE(SUM(pss.wickets), 0)      AS wickets,
                   COALESCE(SUM(pss.matches), 0)      AS matches,
                   COALESCE(SUM(pss.five_wicket_innings), 0) AS five_fors,
                   ROUND(SUM(pss.runs_conceded)::numeric /
                       NULLIF(SUM(pss.wickets), 0), 2) AS average,
                   ROUND(SUM(pss.runs_conceded)::numeric /
                       NULLIF(SUM(pss.bowling_balls), 0) * 6, 2) AS economy
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(pss.wickets) > 0
            ORDER BY wickets DESC LIMIT :limit
        """)

    # Every qualifying spell competes for a leaderboard slot, not just each player's single
    # best — a player can legitimately hold more than one of the top spots.
    best_innings_figures = await q(f"""
        SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
               bs.wickets, bs.runs, s.name AS season_name
        FROM players p {_eff_bowl_join}
        {_eff_bowl_where}
          AND bs.wickets > 0
        ORDER BY bs.wickets DESC, bs.runs ASC LIMIT :limit
    """)

    if use_game_level:
        top_bowling_avg = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   ROUND(SUM(bs.runs)::numeric /
                       NULLIF(SUM(bs.wickets), 0), 2) AS average,
                   COALESCE(SUM(bs.wickets), 0) AS wickets,
                   COUNT(DISTINCT bs.game_id) AS matches
            FROM players p {_eff_bowl_join}
            {_eff_bowl_where}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(bs.wickets) >= 20
            ORDER BY average ASC LIMIT :blimit
        """)
    else:
        top_bowling_avg = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   ROUND(SUM(pss.runs_conceded)::numeric /
                       NULLIF(SUM(pss.wickets), 0), 2) AS average,
                   COALESCE(SUM(pss.wickets), 0) AS wickets,
                   COALESCE(SUM(pss.matches), 0) AS matches
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(pss.wickets) >= 20
            ORDER BY average ASC LIMIT :limit
        """)

    if use_game_level:
        top_economy = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   {rc.economy_sql('bs')} AS economy,
                   {rc.bowling_covered_count_sql('bs')} AS econ_counted,
                   COUNT(*) AS econ_of,
                   COALESCE(SUM(bs.wickets), 0) AS wickets,
                   ROUND(SUM(bs.overs), 1) AS overs
            FROM players p {_eff_bowl_join}
            {_eff_bowl_where}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(bs.overs) FILTER (WHERE {rc.bowling_covered_sql('bs')}) >= 50
            ORDER BY economy ASC LIMIT :limit
        """)
    else:
        top_economy = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   ROUND(SUM(pss.runs_conceded)::numeric /
                       NULLIF(SUM(pss.bowling_balls), 0) * 6, 2) AS economy,
                   COALESCE(SUM(pss.wickets), 0) AS wickets,
                   COALESCE(SUM(pss.overs), 0)   AS overs
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(pss.bowling_balls) >= 300
            ORDER BY economy ASC LIMIT :limit
        """)

    if use_game_level:
        most_five_fors = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COUNT(*) FILTER (WHERE bs.wickets >= 5) AS five_fors,
                   COALESCE(SUM(bs.wickets), 0) AS wickets
            FROM players p {_eff_bowl_join}
            {_eff_bowl_where}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING COUNT(*) FILTER (WHERE bs.wickets >= 5) > 0
            ORDER BY five_fors DESC LIMIT :blimit
        """)
    else:
        most_five_fors = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COALESCE(SUM(pss.five_wicket_innings), 0) AS five_fors,
                   COALESCE(SUM(pss.wickets), 0)             AS wickets
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(pss.five_wicket_innings) > 0
            ORDER BY five_fors DESC LIMIT :limit
        """)

    if use_game_level:
        most_wickets_season = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   SUM(bs.wickets)::int AS wickets,
                   COUNT(DISTINCT bs.game_id) AS innings,
                   s.name AS season_name, s.year AS season_year
            FROM players p {_eff_bowl_join}
            {_eff_bowl_where}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name), s.id, s.name, s.year
            HAVING SUM(bs.wickets) > 0
            ORDER BY wickets DESC LIMIT :limit
        """)
    else:
        most_wickets_season = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   pss.wickets, pss.bowling_innings AS innings,
                   s.name AS season_name, s.year AS season_year
            FROM _club_pss pss
            JOIN players p ON p.id = pss.player_id
            JOIN seasons s ON s.id = pss.season_id
            WHERE p.organisation_id = :org_id AND pss.wickets > 0
              """ + ("AND pss.season_id = ANY(:season_ids) " if season_ids else "") + pss_club_clause + pss_gender_clause + """
            ORDER BY pss.wickets DESC LIMIT :limit
        """)

    # ── Partnerships ──────────────────────────────────────────────────────────────────────

    top_partnerships = await q(f"""
        SELECT
            p1.id::text AS batter1_id,
            COALESCE(p1.display_name_override, p1.name) AS batter1_name,
            p2.id::text AS batter2_id,
            COALESCE(p2.display_name_override, p2.name) AS batter2_name,
            pt.runs, pt.wicket_number,
            pt.game_id::text AS game_id,
            COALESCE(pt.is_unbroken, FALSE) AS is_unbroken,
            g.played_at::text,
            COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name)) AS grade_name,
            s.name AS season_name,
            EXTRACT(YEAR FROM g.played_at)::int AS season_year,
            false AS is_manual
        FROM v_effective_partnerships pt
        JOIN v_effective_games g ON g.id = pt.game_id
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        LEFT JOIN LATERAL (
            SELECT canonical_name FROM grade_merge_logs gml
            WHERE gml.org_id = CAST(:org_id AS UUID)
              AND gml.alias_name = gr.name
              AND gml.undone_at IS NULL
            LIMIT 1
        ) am ON TRUE
        LEFT JOIN LATERAL (
            SELECT gr2.display_name_override FROM grades gr2
            JOIN seasons s2 ON s2.id = gr2.season_id
            WHERE s2.organisation_id = CAST(:org_id AS UUID)
              AND gr2.name = COALESCE(am.canonical_name, gr.name)
              AND gr2.display_name_override IS NOT NULL
            LIMIT 1
        ) gdn ON TRUE
        LEFT JOIN players p1 ON p1.id = pt.batter1_id
        LEFT JOIN players p2 ON p2.id = pt.batter2_id
        WHERE pt.is_club_innings IS NOT FALSE
          AND p1.organisation_id = :org_id AND p2.organisation_id = :org_id
          {partnership_season_clause} {game_grade_clause} {finals_clause}
          AND pt.runs IS NOT NULL AND pt.runs > 0
        ORDER BY pt.runs DESC LIMIT :limit
    """)

    partnerships_by_wicket_rows = await q(f"""
        WITH base AS MATERIALIZED (
            SELECT
                p1.id::text AS batter1_id,
                COALESCE(p1.display_name_override, p1.name) AS batter1_name,
                p2.id::text AS batter2_id,
                COALESCE(p2.display_name_override, p2.name) AS batter2_name,
                pt.runs, pt.wicket_number,
                pt.game_id::text AS game_id,
                COALESCE(pt.is_unbroken, FALSE) AS is_unbroken,
                g.played_at::text AS played_at,
                gr.id AS grade_id, gr.name AS grade_raw,
                s.name AS season_name,
                EXTRACT(YEAR FROM g.played_at)::int AS season_year
            FROM v_effective_partnerships pt
            JOIN v_effective_games g ON g.id = pt.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            LEFT JOIN players p1 ON p1.id = pt.batter1_id
            LEFT JOIN players p2 ON p2.id = pt.batter2_id
            WHERE pt.is_club_innings IS NOT FALSE
              AND p1.organisation_id = :org_id AND p2.organisation_id = :org_id
              {partnership_season_clause} {game_grade_clause} {finals_clause}
              AND pt.runs IS NOT NULL AND pt.runs > 0 AND pt.wicket_number BETWEEN 1 AND 10
        ), {_GRADE_NAMES_CTE}
        SELECT
            b.batter1_id, b.batter1_name, b.batter2_id, b.batter2_name,
            b.runs, b.wicket_number, b.game_id, b.is_unbroken, b.played_at,
            n.grade_name, b.season_name, b.season_year,
            false AS is_manual,
            ROW_NUMBER() OVER (PARTITION BY b.wicket_number ORDER BY b.runs DESC) AS rn
        FROM base b
        JOIN names n ON n.grade_id = b.grade_id
    """)
    by_wicket: dict[int, list] = {}
    for row in partnerships_by_wicket_rows:
        if row["rn"] <= 10:
            wk = int(row["wicket_number"])
            by_wicket.setdefault(wk, [])
            d = dict(row)
            del d["rn"]
            by_wicket[wk].append(d)

    partnerships_by_grade_rows = await q(f"""
        WITH base AS MATERIALIZED (
            SELECT
                gr.id AS grade_id, gr.name AS grade_raw,
                s.name AS season_name,
                pt.wicket_number,
                p1.id::text AS batter1_id,
                COALESCE(p1.display_name_override, p1.name) AS batter1_name,
                p2.id::text AS batter2_id,
                COALESCE(p2.display_name_override, p2.name) AS batter2_name,
                pt.runs,
                pt.game_id::text AS game_id,
                COALESCE(pt.is_unbroken, FALSE) AS is_unbroken,
                g.played_at::text AS played_at,
                EXTRACT(YEAR FROM g.played_at)::int AS season_year
            FROM v_effective_partnerships pt
            JOIN v_effective_games g ON g.id = pt.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            LEFT JOIN players p1 ON p1.id = pt.batter1_id
            LEFT JOIN players p2 ON p2.id = pt.batter2_id
            WHERE pt.is_club_innings IS NOT FALSE
              AND p1.organisation_id = :org_id AND p2.organisation_id = :org_id
              {partnership_season_clause} {game_grade_clause} {finals_clause}
              AND pt.runs IS NOT NULL AND pt.runs > 0 AND pt.wicket_number BETWEEN 1 AND 10
        ), {_GRADE_NAMES_CTE}, ranked AS (
            SELECT
                n.grade_name,
                b.season_name,
                b.wicket_number,
                b.batter1_id, b.batter1_name, b.batter2_id, b.batter2_name,
                b.runs, b.game_id, b.is_unbroken, b.played_at, b.season_year,
                ROW_NUMBER() OVER (
                    PARTITION BY n.grade_name, b.wicket_number
                    ORDER BY b.runs DESC
                ) AS rn
            FROM base b
            JOIN names n ON n.grade_id = b.grade_id
        )
        SELECT * FROM ranked WHERE rn = 1
        ORDER BY grade_name, wicket_number
    """)
    by_grade_wicket: dict[str, list] = {}
    for row in partnerships_by_grade_rows:
        grade = row["grade_name"] or "Unknown"
        if grade not in by_grade_wicket:
            by_grade_wicket[grade] = []
        d = dict(row)
        del d["rn"]
        by_grade_wicket[grade].append(d)

    # Manual partnership records — filtered by season year and/or grade name when active
    org_obj = await db.get(Organisation, uuid.UUID(org_id))
    manual_rows = []
    if org_obj:
        manual_stmt = (
            sa_select(ManualPartnershipRecord)
            .where(ManualPartnershipRecord.org_id == org_obj.id)
        )
        if manual_season_year is not None:
            manual_stmt = manual_stmt.where(ManualPartnershipRecord.season_year == manual_season_year)
        if manual_grade_name:
            manual_stmt = manual_stmt.where(ManualPartnershipRecord.grade_name == manual_grade_name)
        manual_stmt = manual_stmt.order_by(ManualPartnershipRecord.runs.desc())
        manual_res = await _timed(
            "manual_partnership_records", db.execute(manual_stmt)
        )
        for r in manual_res.scalars().all():
            manual_rows.append({
                "batter1_id": str(r.batter1_id) if r.batter1_id else None,
                "batter1_name": r.batter1_name,
                "batter2_id": str(r.batter2_id) if r.batter2_id else None,
                "batter2_name": r.batter2_name,
                "runs": r.runs,
                "wicket_number": r.wicket_number,
                "played_at": None,
                "grade_name": r.grade_name,
                "season_year": r.season_year,
                "is_not_out": r.is_not_out,
                "linked_game_id": str(r.linked_game_id) if r.linked_game_id else None,
                "is_manual": True,
            })

    top_pairs = await q(f"""
        SELECT
            LEAST(p1.id::text, p2.id::text)    AS pair_key,
            p1.id::text AS batter1_id,
            COALESCE(p1.display_name_override, p1.name) AS batter1_name,
            p2.id::text AS batter2_id,
            COALESCE(p2.display_name_override, p2.name) AS batter2_name,
            COUNT(*)                            AS count,
            COALESCE(SUM(pt.runs), 0)           AS total_runs,
            MAX(pt.runs)                        AS best
        FROM v_effective_partnerships pt
        JOIN players p1 ON p1.id = pt.batter1_id
        JOIN players p2 ON p2.id = pt.batter2_id
        {pairs_game_join}
        WHERE pt.is_club_innings IS NOT FALSE
          AND p1.organisation_id = :org_id AND p2.organisation_id = :org_id
          {pairs_grade_clause} {finals_clause}
        GROUP BY LEAST(p1.id::text, p2.id::text),
                 p1.id, COALESCE(p1.display_name_override, p1.name),
                 p2.id, COALESCE(p2.display_name_override, p2.name)
        HAVING COALESCE(SUM(pt.runs), 0) > 0
        ORDER BY total_runs DESC LIMIT :limit
    """)

    # ── Team / fielding ───────────────────────────────────────────────────────────────────────

    # When the user is filtering by grade and not by finals-only, prefer the
    # per-grade aggregate (player_season_grade_stats) — that's CA's source of
    # truth and includes games where we have no scorecard yet. Falls back to
    # the per-game UNION when filtering on finals only (since the aggregate
    # doesn't track finals separately) or when no grade filter is set.
    use_psgs_path = bool(grade_name) and not finals_only and not captain_only

    if captain_only:
        most_matches = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COUNT(DISTINCT ga.game_id) AS matches,
                   COUNT(DISTINCT gr.season_id) AS seasons
            FROM _club_roles ga
            JOIN _club_games g ON g.id = ga.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            JOIN players p ON p.id = ga.player_id
            WHERE {_OURS_GAMES}
              AND ga.is_captain = TRUE
              AND p.organisation_id = :org_id
              {_gw_season}
              {_match_grade_filter}
              {finals_clause}
              {gender_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING COUNT(DISTINCT ga.game_id) > 0
            ORDER BY matches DESC LIMIT :limit
        """)
    elif use_psgs_path:
        psgs_season_clause = "AND psgs.season_id = ANY(:season_ids)" if season_ids else ""
        msa_season_clause = "AND msa.season_id = ANY(:season_ids)" if season_ids else ""
        gg_season_clause = "AND gr.season_id = ANY(:season_ids)" if season_ids else ""
        # Same two rules the player profile's own by-grade grid follows
        # (`aggregations.get_player_team_breakdown`), so a grade's leaderboard
        # and a player's own page cannot disagree about the same figure:
        #   - CA's per-grade rows are read for THIS CLUB'S grades only. One
        #     participant GUID serves every club a person turns out for, so an
        #     unscoped join adds a second club's matches on top of ours.
        #   - the club's own corrections (Manual Entries -> Adjustments, entered
        #     against a season and a grade) are applied on top, clamped at zero.
        most_matches = await q(f"""
            WITH grade_adj AS (
                SELECT msa.player_id, SUM(msa.games_played) AS adj
                FROM manual_season_adjustments msa
                JOIN grades gr ON gr.id = msa.grade_id
                WHERE msa.organisation_id = CAST(:org_id AS UUID)
                  AND {_grade_match}
                  {msa_season_clause}
                GROUP BY msa.player_id
            ),
            -- Never below the scorecards the club actually holds for the
            -- grade, which is the other half of the profile's own rule: CA's
            -- per-grade row is the source of truth but can be short of what we
            -- hold, and taking its figure alone puts this board below the
            -- player's own page for the same grade.
            grade_scoped_games AS (
                SELECT g.id AS game_id
                FROM v_effective_games g
                JOIN grades gr ON gr.id = g.grade_id
                WHERE {_grade_match}
                  AND (g.organisation_id = CAST(:org_id AS UUID)
                       OR g.home_org_id = CAST(:org_id AS UUID)
                       OR g.away_org_id = CAST(:org_id AS UUID))
                  {gg_season_clause}
            ),
            grade_games AS (
                SELECT ap.player_id, COUNT(DISTINCT ap.game_id) AS games
                FROM (
                    SELECT bi.player_id, bi.game_id FROM _club_bi bi
                    WHERE bi.game_id IN (SELECT game_id FROM grade_scoped_games)
                    UNION
                    SELECT bs.player_id, bs.game_id FROM _club_bs bs
                    WHERE bs.game_id IN (SELECT game_id FROM grade_scoped_games)
                    UNION
                    SELECT fs.player_id, fs.game_id FROM _club_fs fs
                    WHERE fs.game_id IN (SELECT game_id FROM grade_scoped_games) AND NOT fs.sub_only
                    UNION
                    SELECT gap.player_id, gap.game_id FROM _club_ga gap
                    WHERE gap.game_id IN (SELECT game_id FROM grade_scoped_games)
                ) ap
                GROUP BY ap.player_id
            )
            SELECT p.id::text AS player_id,
                   COALESCE(p.display_name_override, p.name) AS name,
                   GREATEST(GREATEST(COALESCE(SUM(psgs.matches), 0),
                                     COALESCE(MAX(gg.games), 0))
                            + COALESCE(MAX(ga.adj), 0), 0) AS matches,
                   COUNT(DISTINCT psgs.season_id) AS seasons
            FROM players p
            JOIN player_season_grade_stats psgs ON psgs.player_id = p.id
            JOIN grades gr ON gr.id = psgs.grade_id
            JOIN seasons s ON s.id = gr.season_id
                          AND s.organisation_id = CAST(:org_id AS UUID)
            LEFT JOIN grade_adj ga ON ga.player_id = p.id
            LEFT JOIN grade_games gg ON gg.player_id = p.id
            WHERE p.organisation_id = :org_id
              AND {_grade_match}
              {psgs_season_clause}{gender_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING GREATEST(GREATEST(COALESCE(SUM(psgs.matches), 0),
                                     COALESCE(MAX(gg.games), 0))
                            + COALESCE(MAX(ga.adj), 0), 0) > 0
            ORDER BY matches DESC LIMIT :limit
        """)
    elif use_game_level:
        most_matches = await q(f"""
            WITH appearances AS (
                {_appearances_sql(_match_grade_filter, _gw_season, finals_clause)}
            )
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COUNT(DISTINCT ap.game_id) AS matches,
                   COUNT(DISTINCT ap.season_id) AS seasons
            FROM players p
            JOIN appearances ap ON ap.player_id = p.id
            WHERE p.organisation_id = :org_id{gender_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING COUNT(DISTINCT ap.game_id) > 0
            ORDER BY matches DESC LIMIT :limit
        """)
    else:
        most_matches = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COALESCE(SUM(pss.matches), 0)          AS matches,
                   COUNT(DISTINCT pss.season_id)           AS seasons
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(pss.matches) > 0
            ORDER BY matches DESC LIMIT :limit
        """)

    if captain_only:
        most_seasons = await q(f"""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COUNT(DISTINCT gr.season_id) AS seasons,
                   COUNT(DISTINCT ga.game_id) AS matches
            FROM _club_roles ga
            JOIN _club_games g ON g.id = ga.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            JOIN players p ON p.id = ga.player_id
            WHERE {_OURS_GAMES}
              AND ga.is_captain = TRUE
              AND p.organisation_id = :org_id
              {_gw_season}
              {_match_grade_filter}
              {finals_clause}
              {gender_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING COUNT(DISTINCT gr.season_id) > 0
            ORDER BY seasons DESC LIMIT :limit
        """)
    elif use_psgs_path:
        psgs_season_clause = "AND psgs.season_id = ANY(:season_ids)" if season_ids else ""
        most_seasons = await q(f"""
            SELECT p.id::text AS player_id,
                   COALESCE(p.display_name_override, p.name) AS name,
                   COUNT(DISTINCT psgs.season_id) AS seasons,
                   COALESCE(SUM(psgs.matches), 0) AS matches
            FROM players p
            JOIN player_season_grade_stats psgs ON psgs.player_id = p.id
            JOIN grades gr ON gr.id = psgs.grade_id
            JOIN seasons s ON s.id = gr.season_id
            WHERE p.organisation_id = :org_id
              AND {_grade_match}
              {psgs_season_clause}{gender_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING COUNT(DISTINCT psgs.season_id) > 0
            ORDER BY seasons DESC LIMIT :limit
        """)
    elif use_game_level:
        most_seasons = await q(f"""
            WITH appearances AS (
                SELECT bi.player_id, gr.season_id
                FROM _club_bi bi
                JOIN _club_games g ON g.id = bi.game_id
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons s ON s.id = gr.season_id
                WHERE {_OURS_GAMES}
                  {_match_grade_filter}
                  {_gw_season}
                  {finals_clause}
                UNION
                SELECT bs.player_id, gr.season_id
                FROM _club_bs bs
                JOIN _club_games g ON g.id = bs.game_id
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons s ON s.id = gr.season_id
                WHERE {_OURS_GAMES}
                  {_match_grade_filter}
                  {_gw_season}
                  {finals_clause}
                UNION
                SELECT fs.player_id, gr.season_id
                FROM _club_fs fs
                JOIN _club_games g ON g.id = fs.game_id
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons s ON s.id = gr.season_id
                WHERE {_OURS_GAMES}
                  {_match_grade_filter}
                  {_gw_season}
                  {finals_clause}
                  AND NOT fs.sub_only
            )
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COUNT(DISTINCT ap.season_id) AS seasons,
                   COUNT(DISTINCT ap.season_id) AS matches
            FROM players p
            JOIN appearances ap ON ap.player_id = p.id
            WHERE p.organisation_id = :org_id{gender_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING COUNT(DISTINCT ap.season_id) > 0
            ORDER BY seasons DESC LIMIT :limit
        """)
    else:
        most_seasons = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COUNT(DISTINCT pss.season_id)           AS seasons,
                   COALESCE(SUM(pss.matches), 0)          AS matches
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING COUNT(DISTINCT pss.season_id) > 0
            ORDER BY seasons DESC LIMIT :limit
        """)

    if use_game_level:
        top_allrounders = await q(f"""
            WITH bat AS (
                SELECT bi.player_id,
                       COALESCE(SUM(bi.runs), 0) AS runs,
                       COUNT(*) AS innings,
                       COUNT(*) FILTER (WHERE bi.not_out) AS not_outs,
                       COUNT(DISTINCT bi.game_id) AS games
                FROM _club_bi bi
                JOIN _club_games g ON g.id = bi.game_id
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons s ON s.id = gr.season_id
                WHERE {_OURS_GAMES}
                  {_match_grade_filter}
                  {_gw_season}
                  {finals_clause}
                  AND NOT COALESCE(bi.did_not_bat, FALSE)
                  AND LOWER(COALESCE(bi.dismissal_type,'')) NOT IN ('absent','did not bat','dnb')
                GROUP BY bi.player_id
            ),
            bowl AS (
                SELECT bs.player_id,
                       COALESCE(SUM(bs.wickets), 0) AS wickets,
                       COALESCE(SUM(bs.runs), 0) AS runs_conceded,
                       COUNT(DISTINCT bs.game_id) AS games
                FROM _club_bs bs
                JOIN _club_games g ON g.id = bs.game_id
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons s ON s.id = gr.season_id
                WHERE {_OURS_GAMES}
                  {_match_grade_filter}
                  {_gw_season}
                  {finals_clause}
                GROUP BY bs.player_id
            )
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COALESCE(bat.runs, 0) AS runs,
                   COALESCE(bowl.wickets, 0) AS wickets,
                   GREATEST(COALESCE(bat.games, 0), COALESCE(bowl.games, 0)) AS matches,
                   ROUND(bat.runs::numeric / NULLIF(bat.innings - bat.not_outs, 0), 2) AS batting_average,
                   ROUND(bowl.runs_conceded::numeric / NULLIF(bowl.wickets, 0), 2) AS bowling_average,
                   ROUND(COALESCE(bat.runs, 0) * 1.5 + COALESCE(bowl.wickets, 0) * 10, 2) AS index_score
            FROM players p
            JOIN bat ON bat.player_id = p.id
            JOIN bowl ON bowl.player_id = p.id
            WHERE p.organisation_id = :org_id{gender_clause}
              AND bat.runs >= 1000 AND bowl.wickets >= 100
            ORDER BY index_score DESC LIMIT :blimit
        """)
    else:
        top_allrounders = await q("""
            SELECT p.id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
                   COALESCE(SUM(pss.runs), 0)    AS runs,
                   COALESCE(SUM(pss.wickets), 0) AS wickets,
                   COALESCE(SUM(pss.matches), 0) AS matches,
                   ROUND(SUM(pss.runs)::numeric /
                       NULLIF(SUM(pss.batting_innings) - SUM(pss.not_outs), 0), 2) AS batting_average,
                   ROUND(SUM(pss.runs_conceded)::numeric /
                       NULLIF(SUM(pss.wickets), 0), 2) AS bowling_average,
                   ROUND(COALESCE(SUM(pss.runs), 0) * 1.5 + COALESCE(SUM(pss.wickets), 0) * 10, 2) AS index_score
            FROM players p
            JOIN _club_pss pss ON pss.player_id = p.id
            WHERE p.organisation_id = :org_id
              """ + pss_season_clause + pss_club_clause + pss_gender_clause + """
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            HAVING SUM(pss.runs) >= 1000 AND SUM(pss.wickets) >= 100
            ORDER BY index_score DESC LIMIT :limit
        """)

    # The residual totals found above, folded into the career boards. Only the
    # players who hold one are rebuilt; every other row is untouched.
    if residual_by_player:
        merged = records_residuals.apply(
            {
                "top_career_runs": top_career_runs, "top_batting_avg": top_batting_avg,
                "most_fifties": most_fifties, "most_hundreds": most_hundreds,
                "top_career_wickets": top_career_wickets, "top_bowling_avg": top_bowling_avg,
                "most_five_fors": most_five_fors, "top_allrounders": top_allrounders,
            },
            residual_by_player, residual_bat, residual_bowl, _LIMIT)
        top_career_runs, top_batting_avg = merged["top_career_runs"], merged["top_batting_avg"]
        most_fifties, most_hundreds = merged["most_fifties"], merged["most_hundreds"]
        top_career_wickets, top_bowling_avg = merged["top_career_wickets"], merged["top_bowling_avg"]
        most_five_fors, top_allrounders = merged["most_five_fors"], merged["top_allrounders"]

    # HIGHEST INDIVIDUAL SCORES reads per-innings rows on every path, so a high
    # score typed against a season (Manual Entries, Adjustments) or carried by
    # an import never reached it, lens or no lens. Added here; a score the
    # scorecards already hold is not listed twice.
    if not (grade_id or grade_name or finals_only or captain_only):
        try:
            await ensure_club_pss()
            typed_scores = await _timed(
                "residual_high_scores",
                records_residuals.high_score_rows(
                    db, scope, p,
                    season_clause=(" " + pss_season_clause) if pss_season_clause else "",
                    gender_clause=(" " + pss_gender_clause) if pss_gender_clause else "",
                    limit=_LIMIT))
            top_high_scores = records_residuals.merge_high_scores(top_high_scores, typed_scores, _LIMIT)
        except Exception:
            await rollback_keeping(db, viewer)
            logging.getLogger(__name__).exception(
                "records typed high scores failed for org %s", org_id)
            if degraded is not None:
                degraded.append("typed high scores")
            club_innings_ready = False
            club_pss_ready = False

    # Collapse rows that describe the same physical stand. A stand can be present
    # both as a synced `partnerships` row AND as a hand-entered
    # `manual_partnership_record` (the manual import predates game-level sync
    # reaching that season), so the records page would list it twice. The two
    # sources format the SAME stand differently, so the key must be
    # representation-agnostic:
    #   * season  — synced rows carry "Summer 2016/17"; manual rows carry the bare
    #               start year "2016". Key on the 4-digit start year so they match.
    #   * players — synced names are "Last, First"; manual names are "First Last".
    #               Key on each name's lowercased, sorted token set so order/format
    #               can't matter, and make the pair unordered.
    # Two entries equal on (unordered pair, runs, wicket, grade, season-year) are
    # visually indistinguishable on this page (there's no date/opponent column),
    # so we keep the first (synced rows are added before manual ones).
    def _season_year_key(s: str | None) -> str:
        m = re.search(r"\d{4}", s or "")
        return m.group(0) if m else (s or "").strip().lower()

    def _name_key(name: str | None) -> tuple:
        return tuple(sorted(t for t in re.split(r"[\s,]+", (name or "").strip().lower()) if t))

    def _loose_name_key(name: str | None) -> tuple:
        # Surname plus first initial, so "Matt Campbell", "Matthew Campbell" and
        # "Campbell, M" are the same batter. A hand-typed record often spells a
        # player differently from the scorecard.
        raw = (name or "").strip().lower()
        if "," in raw:
            surname, _, first = raw.partition(",")
        else:
            parts = raw.split()
            first = parts[0] if len(parts) > 1 else ""
            surname = parts[-1] if parts else ""
        surname = re.sub(r"[^a-z'-]", "", surname)
        first = re.sub(r"[^a-z]", "", first)
        return (surname, first[:1])

    def dedup_partnerships(rows: list[dict]) -> list[dict]:
        # One stand can reach the list twice: from a scorecard and from a hand-typed
        # (or imported) record of the same stand. Rows are the same stand when runs,
        # wicket, grade and season agree and the pair matches by player ids, by exact
        # names or by surname and first initial. A typed record linked to a match is
        # the same stand as that match's row. Earlier rows win, and scorecard rows come
        # before manual ones, so the kept row links to its match.
        seen: set = set()
        out: list[dict] = []
        for r in rows:
            base = (
                r.get("runs"),
                r.get("wicket_number"),
                (r.get("grade_name") or "").strip().lower(),
                _season_year_key(r.get("season_name")),
            )
            keys = {
                ("name", frozenset((_name_key(r.get("player1_name")), _name_key(r.get("player2_name"))))) + base,
                ("loose", frozenset((_loose_name_key(r.get("player1_name")), _loose_name_key(r.get("player2_name"))))) + base,
            }
            if r.get("player1_id") and r.get("player2_id"):
                keys.add(("ids", frozenset((r["player1_id"], r["player2_id"]))) + base)
            if r.get("game_id"):
                keys.add(("game", r["game_id"], r.get("runs"), r.get("wicket_number")))
            if keys & seen:
                continue
            seen |= keys
            out.append(r)
        return out

    # Flatten by_wicket into wicket_1 ... wicket_10 and normalise field names
    def normalise_partnership(r: dict) -> dict:
        return {
            "player1_id":    r.get("batter1_id"),
            "player1_name":  r.get("batter1_name"),
            "player2_id":    r.get("batter2_id"),
            "player2_name":  r.get("batter2_name"),
            "runs":          r.get("runs"),
            "wicket_number": r.get("wicket_number"),
            # The match the stand was made in, so a row can open its scorecard. None for a hand-typed
            # record (manual_partnership_records), which names no match.
            "game_id":       r.get("game_id"),
            # No wicket ended the stand (a retirement, or still going at the end): shown with a *.
            "not_out":       bool(r.get("is_unbroken")),
            "grade_name":    r.get("grade_name"),
            "season_name":   r.get("season_name") or (str(r["season_year"]) if r.get("season_year") else None),
            "is_manual":     r.get("is_manual", False),
        }

    partnerships_flat = {
        "top_partnerships": [normalise_partnership(r) for r in top_partnerships],
        **{f"wicket_{wk}": [normalise_partnership(r) for r in rows] for wk, rows in by_wicket.items()},
        "by_grade": {
            grade: [normalise_partnership(r) for r in rows]
            for grade, rows in by_grade_wicket.items()
        },
    }
    # Add manual records merged into top_partnerships, per-wicket buckets, and by_grade
    for mr in manual_rows:
        nr = {
            "player1_id":    mr.get("batter1_id"),
            "player1_name":  mr.get("batter1_name"),
            "player2_id":    mr.get("batter2_id"),
            "player2_name":  mr.get("batter2_name"),
            "runs":          mr.get("runs"),
            "wicket_number": mr.get("wicket_number"),
            # The match the club linked the typed record to, if it did (migration 389).
            "game_id":       mr.get("linked_game_id"),
            "not_out":       bool(mr.get("is_not_out")),
            "grade_name":    mr.get("grade_name"),
            "season_name":   str(mr["season_year"]) if mr.get("season_year") else None,
            "is_manual":     True,
        }
        partnerships_flat["top_partnerships"].append(nr)
        wk = mr.get("wicket_number")
        if wk:
            key = f"wicket_{wk}"
            partnerships_flat.setdefault(key, []).append(nr)
        grade = mr.get("grade_name") or "Unknown"
        partnerships_flat["by_grade"].setdefault(grade, []).append(nr)
    # Re-sort top_partnerships by runs desc, de-dup identical stands, cap at 25
    partnerships_flat["top_partnerships"].sort(key=lambda r: (r.get("runs") or 0), reverse=True)
    partnerships_flat["top_partnerships"] = dedup_partnerships(partnerships_flat["top_partnerships"])[:25]
    # Re-sort per-wicket buckets by runs desc, de-dup, cap at 10
    for wk in range(1, 11):
        key = f"wicket_{wk}"
        if key in partnerships_flat:
            partnerships_flat[key].sort(key=lambda r: (r.get("runs") or 0), reverse=True)
            partnerships_flat[key] = dedup_partnerships(partnerships_flat[key])[:10]
    # For each grade, keep only the best partnership per wicket (manual may beat game records)
    for grade in list(partnerships_flat["by_grade"].keys()):
        best: dict[int, dict] = {}
        for r in partnerships_flat["by_grade"][grade]:
            wk = r.get("wicket_number") or 0
            if not wk:
                continue
            if wk not in best or (r.get("runs") or 0) > (best[wk].get("runs") or 0):
                best[wk] = r
        partnerships_flat["by_grade"][grade] = sorted(
            best.values(), key=lambda r: r.get("wicket_number") or 0
        )

    # THE `matches` COLUMN ON THE CAREER BOARDS COUNTS MATCHES PLAYED.
    # Their own per-innings rows can only say "matches he batted in" (or bowled
    # in), while the same player's profile and the Leaderboard read matches
    # played, so a player who was picked and did not bat, or only bowled, showed
    # fewer here than on his own page (R Spinks: 435 here, 465 there). One query
    # answers it for the whole club, and a board's own figure is kept as a floor
    # so this can only ever raise a count that was too low. A captain-only view
    # is left alone: "matches as captain" is what that board means by matches.
    if use_game_level and not captain_only:
        matches_played_rows = await q(f"""
            WITH appearances AS (
                {_appearances_sql(_match_grade_filter, _gw_season, finals_clause)}
            )
            SELECT p.id::text AS player_id, COUNT(DISTINCT ap.game_id) AS games
            FROM players p
            JOIN appearances ap ON ap.player_id = p.id
            WHERE p.organisation_id = :org_id{gender_clause}
            GROUP BY p.id
        """)
        played = {r["player_id"]: int(r["games"] or 0) for r in matches_played_rows}
        # `most_seasons` is in the list on purpose: on this branch its `matches` column
        # was the SEASONS count (62 matches for 62 seasons), because the CTE it reads has
        # no game to count. The played figure is the right one for it as well.
        for board in (top_career_runs, top_batting_avg, most_fifties,
                      most_hundreds, top_career_wickets, top_bowling_avg,
                      top_allrounders, most_seasons):
            for row in board:
                own = int(row.get("matches") or 0)
                row["matches"] = max(own, played.get(row["player_id"], 0))

    # THEN RAISED TO WHAT THE PLAYER'S OWN PROFILE SHOWS. Every figure above counts
    # scorecards held (or CA's season total on the unfiltered path), and the profile's
    # MATCHES is raised to the by-grade grid, which also counts the matches Cricket
    # Australia's per-grade totals claim and we hold no scorecard for. So the Records
    # page read a game or two under the player's own page for most players (Shoalwater
    # Bay, v9.113.12 did the same for the leaderboards). Same helper, same loader: never
    # lower, and skipped where "matches" means something narrower (a picked grade, finals
    # only, captain only). See aggregations.raise_board_games_to_grid.
    if not (grade_id or grade_name or finals_only or captain_only):
        try:
            board_rows = [row for board in (
                top_career_runs, top_batting_avg, most_fifties, most_hundreds,
                top_career_wickets, top_bowling_avg, top_allrounders,
                most_matches, most_seasons) for row in board]
            # Read the request's own club copies, not the per-innings views: a bound array of
            # players straight against those was measured 25x worse (see ensure_club_innings).
            await ensure_club_innings()
            await ensure_club_pss()
            await db.execute(text("SET LOCAL enable_nestloop = off"))
            # Bounded, because this step only ever RAISES a figure and the page is worth more than the raise: a
            # club whose read runs long (Shoalwater Bay's took 258 s before v9.170.2, and the page showed "no
            # records data" because the proxy gave up at 60 s) gets the boards with the matches it holds, a
            # logged failure below, and no kept copy (the cache refuses a degraded build).
            await db.execute(text(f"SET LOCAL statement_timeout = {_grid_step_timeout_ms()}"))
            await _timed("games_to_grid", raise_board_games_to_grid(
                db, org_id, board_rows, season_id, scope, games_key="matches",
                rels={"bi": "_club_bi", "bs": "_club_bs", "fs": "_club_fs", "ga": "_club_ga",
                      "games": "_club_games", "pss": _CLUB_PSS}))
            await db.execute(text("SET LOCAL statement_timeout = 0"))
            await db.execute(text("SET LOCAL enable_nestloop = on"))
            # The limit ran before the raise, so keep the order the figures now imply.
            most_matches.sort(key=lambda r: -(r.get("matches") or 0))
        except Exception:
            await rollback_keeping(db, viewer)
            logging.getLogger(__name__).exception("records games vs profile failed for org %s", org_id)
            if degraded is not None:
                degraded.append("games vs profile")

    # Players the club has hidden from its public site come off every board here in one pass. Done on the
    # payload rather than inside the ~40 builders above so a board added later is covered without anyone
    # remembering; see services/player_visibility.py.
    can_view_private = False
    hidden: set = set()
    if inline_viewer:
        can_view_private = await _timed(
            "user_can_view_org_private", user_can_view_org_private(db, viewer, org_id)
        )
        hidden = (
            set() if can_view_private
            else await _timed("hidden_player_ids", player_visibility.hidden_player_ids(db, org_id))
        )
    payload = {
        # What these figures actually cover, plus the categories this club's
        # grades justify offering a toggle for.
        "grade_scope": {
            **(scope.as_meta() if scope is not None else {
                "categories": [], "excluded_categories": [],
                "formats": None, "excluded_formats": [], "active": False,
            }),
            "available": await _timed(
                "org_available_categories", grade_scope.org_available_categories(db, org_id)
            ),
            "available_formats": await _timed(
                "org_available_formats", grade_scope.org_available_formats(db, org_id)
            ),
        },
        "batting": {
            "top_career_runs":   top_career_runs,
            "top_high_scores":   top_high_scores,
            "top_batting_avg":   top_batting_avg,
            "most_fifties":      most_fifties,
            "most_hundreds":     most_hundreds,
            "most_ducks":        most_ducks,
            "most_runs_season":  most_runs_season,
            "best_strike_rate_season": best_strike_rate_season,
        },
        "bowling": {
            "top_career_wickets":   top_career_wickets,
            "best_innings_figures": best_innings_figures,
            "top_bowling_avg":      top_bowling_avg,
            "top_economy":          top_economy,
            "most_five_fors":       most_five_fors,
            "most_wickets_season":  most_wickets_season,
            "best_economy_season":  best_economy_season,
        },
        "partnerships": partnerships_flat,
        "team": {
            "most_matches": most_matches,
            "most_seasons": most_seasons,
        },
        "allrounders": {
            "top_allrounders": top_allrounders,
        },
    }
    if inline_viewer:
        payload = player_visibility.prune_hidden(payload, hidden)

    if club_pss_ready:
        await db.execute(text(f"DROP TABLE IF EXISTS {_CLUB_PSS}"))
    if club_innings_ready:
        for t in _CLUB_INNINGS_TABLES:
            await db.execute(text(f"DROP TABLE IF EXISTS {t}"))

    # What the request actually spent, and on what. Attached only for a viewer
    # who may already see this club's private data, and logged only when the
    # request was slow — a public page must not write a line per visit, and the
    # ordinary payload must not grow a key for everybody else.
    query_ms = sum(t["ms"] for t in timings)
    total_ms = (time.perf_counter() - request_started) * 1000
    if total_ms >= SLOW_RECORDS_LOG_MS:
        worst = sorted(timings, key=lambda t: t["ms"], reverse=True)[:SLOW_RECORDS_LOG_TOP]
        logger.warning(
            "slow records request org=%s season=%s grade=%s scope_active=%s "
            "total=%.0fms queries=%d query_time=%.0fms slowest=[%s]",
            org_id, season_id, grade_name or grade_id, scope_active,
            total_ms, len(timings), query_ms,
            ", ".join(f"{t['label']} {t['ms']:.0f}ms" for t in worst),
        )
    if timings_sink is not None:
        timings_sink.update({
            "total_ms": round(total_ms, 1),
            "query_ms": round(query_ms, 1),
            # Whatever is left is Python: assembling and de-duplicating the boards
            # rather than waiting on the database.
            "other_ms": round(total_ms - query_ms, 1),
            "query_count": len(timings),
            "queries": sorted(timings, key=lambda t: t["ms"], reverse=True),
            "_can_view_private": can_view_private,
        })
    return payload


@router.get("/{org_id}/milestones")
async def get_records_milestones(
    org_id: str,
    grade_name: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    """Public milestones: career-wide by default, or scoped to one grade.

    Career milestones (runs/wickets/matches/catches) are cumulative across a
    player's whole time at the club, so they don't filter by grade. The only
    grade-native milestone is "games played in grade X" (grade_matches). When
    a grade is selected we instead compute runs/wickets/catches/matches from
    that grade's own games — a genuinely grade-scoped view, not a filter over
    career totals.

    Grade totals are cross-club: a player who moved from another club carries
    their history in that grade with them (same convention as
    get_batting_by_grade/get_bowling_by_grade and the grade-filtered
    leaderboards — org_id there only resolves grade-name aliases/merges, it
    never restricts which club's games get summed). Only the player's own
    club membership (players.organisation_id) is scoped here; the games
    themselves are not.
    """
    if records_cache.cacheable("milestones", grade_name=grade_name):
        built = await records_cache.get(db, "milestones", org_id, viewer=viewer, grade_name=grade_name)
    else:
        built = await build_milestones(db, org_id, grade_name=grade_name)
    # The hidden players are taken off a copy for each request (they depend on who is asking), and the lens
    # is worked out on the players that are left, as it always was.
    hidden = (
        set() if await user_can_view_org_private(db, viewer, org_id)
        else await player_visibility.hidden_player_ids(db, org_id)
    )
    upcoming = player_visibility.drop_hidden(built["upcoming"], hidden)
    achieved = player_visibility.drop_hidden(built["achieved"], hidden)
    return {
        "upcoming": upcoming,
        "achieved": achieved,
        "lens": milestone_activity.lens_for([*upcoming, *achieved], built["season_start"]),
        "scope": built["scope"],
    }


async def build_milestones(db: AsyncSession, org_id: str, *, grade_name: str | None = None) -> dict:
    """The Records page's milestones for the whole club, annotated, BEFORE the hidden-player pass.

    `{"upcoming", "achieved", "scope", "season_start"}`: every player's rows carry `last_played_season` and
    `age_groups` (one player's annotation does not depend on the others), and `season_start` is what the lens
    needs besides them. `get_records_milestones` takes the hidden players off a copy and reads the lens off who is
    left; `services/records_cache.py` keeps this."""
    from app.services.milestone_rules import (
        next_threshold, reach_window, crossed_thresholds, is_displayable,
    )
    from app.services.grade_milestone_schemes import load_book
    from app.services import milestone_activity, milestone_cache, milestone_scan

    book = await load_book(db, org_id)
    activity = await milestone_activity.load_grade_activity(db, org_id)
    # Career figures follow the club's scheme; a grade's own follow that
    # grade's, where the club set one.
    scheme = book.for_grade(grade_name) if grade_name else book.club

    _CAT = {
        "runs": "batting", "wickets": "bowling", "catches": "fielding", "matches": "matches",
        "grade_runs": "batting", "grade_wickets": "bowling", "grade_catches": "fielding", "grade_matches": "matches",
    }
    current_year = datetime.date.today().year
    cutoff = current_year - 2
    achieved: list[dict] = []
    upcoming: list[dict] = []

    if not grade_name:
        # ------------------------------------------------------------------
        # Career-wide: achieved (persisted milestones table)
        # ------------------------------------------------------------------
        ach_rows = await db.execute(
            text("""
                SELECT
                    m.milestone_type, m.milestone_value, m.achieved_at, m.detail,
                    p.id::text AS player_id,
                    COALESCE(p.display_name_override, p.name) AS player_name,
                    p.gender AS gender
                FROM milestones m
                JOIN players p ON p.id = m.player_id
                WHERE p.organisation_id = :org_id
                  AND p.is_player = TRUE
                ORDER BY m.achieved_at DESC NULLS LAST, m.milestone_value DESC
            """),
            {"org_id": org_id},
        )
        for r in ach_rows.mappings().all():
            mt = r["milestone_type"]
            mv = r["milestone_value"]
            if not is_displayable(mt, mv, scheme):
                continue
            achieved.append({
                "player_id": r["player_id"],
                "player_name": r["player_name"],
                "gender": r["gender"],
                "type": mt,
                "category": _CAT.get(mt, "matches"),
                "milestone_value": mv,
                "achieved_at": r["achieved_at"].isoformat() if r["achieved_at"] else None,
                "detail": r["detail"],
            })

        # Career-wide: upcoming (active players only, last 3 seasons).
        # milestone_scan is the one definition of this — shared with the club
        # dashboard and the admin Milestones report, so the three surfaces
        # cannot disagree about who is close to what.
        upcoming.extend(await milestone_cache.upcoming_career_milestones(db, org_id))
    else:
        # ------------------------------------------------------------------
        # Grade-scoped: runs / wickets / catches / matches within one grade,
        # merge-aware (a grade merged/renamed still matches by its canonical
        # or display name — same scheme as the records grade filter).
        # ------------------------------------------------------------------
        _grade_match = (
            "(COALESCE(gr.display_name_override, gr.name) = :grade_name"
            " OR EXISTS (SELECT 1 FROM grade_merge_logs gml"
            " WHERE gml.org_id = CAST(:org_id AS UUID)"
            " AND gml.alias_name = gr.name AND gml.undone_at IS NULL"
            " AND (gml.canonical_name = :grade_name"
            " OR EXISTS (SELECT 1 FROM grades gr2 JOIN seasons s2 ON s2.id = gr2.season_id"
            " WHERE gr2.name = gml.canonical_name AND s2.organisation_id = CAST(:org_id AS UUID)"
            " AND gr2.display_name_override = :grade_name)))"
            # A shared fixture the other club synced first sits in THEIR grade row, which never
            # carries our rename. Match it when one of our grades of the same raw name is shown as
            # the picked grade (the rename lives on our row, the game on theirs).
            " OR EXISTS (SELECT 1 FROM grades ogr JOIN seasons ogs ON ogs.id = ogr.season_id"
            " WHERE ogs.organisation_id = CAST(:org_id AS UUID) AND ogr.name = gr.name"
            " AND ogr.display_name_override = :grade_name))"
        )
        params = {"org_id": org_id, "grade_name": grade_name}

        active_rows = await db.execute(
            text("""
                SELECT DISTINCT pss.player_id
                FROM player_season_stats pss
                JOIN seasons s ON s.id = pss.season_id
                WHERE s.organisation_id = :org_id
                  AND (s.year IS NULL OR s.year >= :cutoff)
            """),
            {"org_id": org_id, "cutoff": cutoff},
        )
        active_ids = {str(r[0]) for r in active_rows.all()}

        grade_stat_queries = [
            ("grade_runs", "batting", f"""
                SELECT p.id::text AS player_id,
                       COALESCE(p.display_name_override, p.name) AS player_name,
                       p.gender AS gender,
                       COALESCE(SUM(bi.runs), 0) AS total,
                       MAX(g.played_at) AS last_played
                FROM players p
                JOIN v_effective_batting_innings bi ON bi.player_id = p.id
                JOIN v_effective_games g ON g.id = bi.game_id
                JOIN grades gr ON gr.id = g.grade_id
                WHERE p.organisation_id = :org_id AND p.is_player = TRUE
                  AND NOT COALESCE(bi.did_not_bat, FALSE)
                  AND LOWER(COALESCE(bi.dismissal_type,'')) NOT IN ('absent','did not bat','dnb')
                  AND {_grade_match}
                GROUP BY p.id, COALESCE(p.display_name_override, p.name), p.gender
                HAVING SUM(bi.runs) > 0
            """),
            ("grade_wickets", "bowling", f"""
                SELECT p.id::text AS player_id,
                       COALESCE(p.display_name_override, p.name) AS player_name,
                       p.gender AS gender,
                       COALESCE(SUM(bs.wickets), 0) AS total,
                       MAX(g.played_at) AS last_played
                FROM players p
                JOIN v_effective_bowling_spells bs ON bs.player_id = p.id
                JOIN v_effective_games g ON g.id = bs.game_id
                JOIN grades gr ON gr.id = g.grade_id
                WHERE p.organisation_id = :org_id AND p.is_player = TRUE
                  AND {_grade_match}
                GROUP BY p.id, COALESCE(p.display_name_override, p.name), p.gender
                HAVING SUM(bs.wickets) > 0
            """),
            ("grade_catches", "fielding", f"""
                SELECT p.id::text AS player_id,
                       COALESCE(p.display_name_override, p.name) AS player_name,
                       p.gender AS gender,
                       COALESCE(SUM(fs.catches), 0) AS total,
                       MAX(g.played_at) AS last_played
                FROM players p
                JOIN v_effective_fielding_stats fs ON fs.player_id = p.id
                JOIN v_effective_games g ON g.id = fs.game_id
                JOIN grades gr ON gr.id = g.grade_id
                WHERE p.organisation_id = :org_id AND p.is_player = TRUE
                  AND {_grade_match}
                GROUP BY p.id, COALESCE(p.display_name_override, p.name), p.gender
                HAVING SUM(fs.catches) > 0
            """),
            ("grade_matches", "matches", f"""
                SELECT p.id::text AS player_id,
                       COALESCE(p.display_name_override, p.name) AS player_name,
                       p.gender AS gender,
                       COUNT(DISTINCT ga.game_id) AS total,
                       MAX(g.played_at) AS last_played
                FROM players p
                JOIN game_appearances ga ON ga.player_id = p.id
                JOIN v_effective_games g ON g.id = ga.game_id
                JOIN grades gr ON gr.id = g.grade_id
                WHERE p.organisation_id = :org_id AND p.is_player = TRUE
                  AND {_grade_match}
                GROUP BY p.id, COALESCE(p.display_name_override, p.name), p.gender
                HAVING COUNT(DISTINCT ga.game_id) > 0
            """),
        ]

        for mt, cat, sql in grade_stat_queries:
            rows = await db.execute(text(sql), params)
            for r in rows.mappings().all():
                n = int(r["total"])
                for threshold in crossed_thresholds(mt, n, scheme):
                    achieved.append({
                        "player_id": r["player_id"],
                        "player_name": r["player_name"],
                        "gender": r["gender"],
                        "type": mt,
                        "category": cat,
                        "milestone_value": threshold,
                        "achieved_at": None,
                        "detail": grade_name,
                    })
                if r["player_id"] not in active_ids:
                    continue
                # A grade he has gone quiet in, or one the club has no side in
                # this season, has nothing to count down to.
                if not milestone_activity.upcoming_grade_ok(activity, grade_name, r["last_played"]):
                    continue
                target = next_threshold(mt, n, scheme)
                if target is None:
                    continue
                needed = target - n
                if needed > reach_window(mt, target, scheme):
                    continue
                upcoming.append({
                    "player_id": r["player_id"],
                    "player_name": r["player_name"],
                    "gender": r["gender"],
                    "type": mt,
                    "category": cat,
                    "current": n,
                    "target": target,
                    "needed": needed,
                    "detail": grade_name,
                })

    upcoming.sort(key=lambda m: m["needed"])
    await milestone_activity.annotate_players(db, org_id, [*upcoming, *achieved], activity)
    return {
        "upcoming": upcoming,
        "achieved": achieved,
        "scope": "grade" if grade_name else "career",
        "season_start": activity.season_start,
    }


@router.get("/{org_id}/club")
async def get_club_records(
    org_id: str,
    season_id: str | None = Query(None),
    grade_id: str | None = Query(None),
    grade_name: str | None = Query(None),
    finals_only: bool = Query(False),
    categories: str | None = Query(
        None,
        description=(
            "Comma-separated grade categories to count — senior, junior, womens, "
            "masters, mixed, or 'all'. Omitted uses the club's own default, which "
            "leaves junior out. Ignored when an explicit grade is picked."
        ),
    ),
    formats: str | None = Query(
        None,
        description=(
            "Comma-separated match formats to count — two_day, one_day, t20, or "
            "'all'. Matched per FIXTURE against each game's own match_format."
        ),
    ),
    competitions: str | None = Query(
        None,
        description=(
            "Comma-separated competition ids to count. An inclusion, unlike the "
            "category axis — a grade in no competition drops out."
        ),
    ),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    """The CLUB's own records — team totals, margins, streaks, seasons.

    Deliberately its own endpoint rather than another key on `get_records`.
    That handler runs ~40 per-player rankings; this one needs a single
    per-game pull and nothing else, and a reader who opens the Club tab
    shouldn't pay for every batting and bowling board to be computed first.

    No `player_visibility` pass: nothing here names a player, so there is no
    hidden player to prune. `gender` and `captain_only` are absent for the same
    reason — both are attributes of a person, and a team total has neither. The
    `viewer` is only for a club that hides its juniors: a junior fixture is a
    team total too, and comes off the public record book with the rest.
    """
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    asked = dict(season_id=season_id, grade_id=grade_id, grade_name=grade_name, finals_only=finals_only,
                 categories=categories, formats=formats, competitions=competitions)
    if records_cache.cacheable("club", **asked):
        return await records_cache.get(db, "club", org_id, hidden_grade_ids=hiding.grade_ids, viewer=viewer, **asked)
    return await build_club_records(db, org_id, hidden_grade_ids=hiding.grade_ids, **asked)


async def build_club_records(
    db: AsyncSession,
    org_id: str,
    *,
    season_id: str | None = None,
    grade_id: str | None = None,
    grade_name: str | None = None,
    finals_only: bool = False,
    categories: str | None = None,
    formats: str | None = None,
    competitions: str | None = None,
    hidden_grade_ids=(),
) -> dict:
    """The club tab's payload as `get_club_records` answers it. Nothing in it names a player, so there is no
    per-viewer pass: `hidden_grade_ids` (the junior grades this viewer's club hides) is the only part of the
    viewer it depends on, and `services/records_cache.py` keeps it under that key."""
    scope = await grade_scope.resolve_scope(
        db, org_id, categories, formats=formats, competitions=competitions,
        hidden_grade_ids=hidden_grade_ids, senior_tally=True)
    if grade_id or grade_name:
        # An explicitly picked grade beats the CATEGORY default and keeps the
        # FORMAT half — the same rule get_records applies above.
        scope = scope.formats_only()
    scope_active = bool(scope is not None and scope.active)
    scope_clause = scope.clause("g.grade_id") if scope_active else ""

    from app.services.season_aliases import resolve_season_filter
    # include_shared: a game two synced clubs played is one row under whichever club's
    # season synced it first, so the club's own season list alone drops its half of every
    # such fixture once a season is picked. The read is guarded by the club-game predicate
    # in club_records._GAMES_SQL (owner or home/away side), which is what makes it safe.
    season_ids = await resolve_season_filter(db, org_id, season_id, include_shared=True)

    params: dict = {}
    if scope_active:
        scope.bind(params)

    # The merge-aware grade match is the SAME fragment get_records builds, so
    # a renamed or merged grade covers the same games on both surfaces.
    grade_name_clause = ""
    if grade_name:
        grade_name_clause = (
            " AND (COALESCE(gr.display_name_override, gr.name) = :grade_name"
            " OR EXISTS (SELECT 1 FROM grade_merge_logs gml"
            " WHERE gml.org_id = CAST(:org AS UUID)"
            " AND gml.alias_name = gr.name AND gml.undone_at IS NULL"
            " AND (gml.canonical_name = :grade_name"
            " OR EXISTS (SELECT 1 FROM grades gr2 JOIN seasons s2 ON s2.id = gr2.season_id"
            " WHERE gr2.name = gml.canonical_name AND s2.organisation_id = CAST(:org AS UUID)"
            " AND gr2.display_name_override = :grade_name))))"
        )
        params["grade_name"] = grade_name

    payload = await club_records.club_records(
        db, org_id,
        season_ids=season_ids,
        grade_id=grade_id,
        grade_name_clause=grade_name_clause,
        finals_only=finals_only,
        scope_clause=scope_clause,
        extra_params=params,
    )
    payload["grade_scope"] = {
        **scope.as_meta(),
        "available": await grade_scope.org_available_categories(db, org_id),
        "available_formats": await grade_scope.org_available_formats(db, org_id),
    }
    return payload
