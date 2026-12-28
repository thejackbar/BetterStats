from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from typing import Optional
from datetime import date as date_cls
import uuid

from app.services.venue_names import raw_venue_sql, venue_sql
from app.services import milestone_cache, milestone_rules, milestone_scan
from app.services.club_grades import club_game_clause, club_game_ids, club_game_ids_clause, club_game_sql
from app.services.summary_only_seasons import (
    HISTORICAL_BUNDLE_MATCH_CAP,
    club_player_ids as _club_player_ids,
    held_years_cte as _held_years_cte,
    summary_only_seasons_clause as _summary_only_seasons_clause,
)
from app.services.grade_scope import GradeScope
from app.services.game_status import appearance_counts_as_match, called_off_sql, not_played_game_sql
# A match the player's club left out of its stats (migration 401, services/stat_exclusions.py). The
# effective views already leave its rows out; these are for the raw `game_appearances` reads below.
from app.services.stat_exclusion_ddl import kept_sql as _kept_sql
_KEPT_GA = _kept_sql("ga.game_id", "ga.player_id")
from app.services import rate_coverage as rc
from app.services.game_sides import sides_sql

# The two sides of a game on a player's innings history. A scorebook import
# leaves home/away blank, so the pair is named from the club and the
# opposition (services/game_sides). `s` is the seasons alias every one of
# these queries already joins.
_SIDES = sides_sql("g", "SELECT o.name FROM organisations o WHERE o.id = s.organisation_id")

# "Does this roster appearance count as a match played" — one definition,
# interpolated into every query below that counts matches off
# `game_appearances`. Module-level because these are f-string SQL literals in
# several different functions and a per-function local would be four copies of
# the same line. The alias is `ga` at every site that uses it.
_APPEARANCE_PLAYED = appearance_counts_as_match("ga")
from app.services.season_kind import season_kind, season_kind_sql
from app.services import held_topup
from app.services.season_aliases import (
    load_reverse_alias_map,
    resolve_season_filter,
    resolve_season_filter_no_org,
)


def _scoped(scope: Optional[GradeScope]) -> bool:
    """Is this scope doing anything — a category excluded, or a format asked for?

    An inactive scope must emit no SQL and take no alternate code path, so a club
    with nothing out of scope keeps running exactly the queries it ran before
    grade categories existed. Every caller gates on this, not on `scope is None`.

    True for a format filter even when no grade is excluded: a format belongs to
    the FIXTURE, so the clause lands on each game's own `match_format` and the
    per-game path is the only one that can answer it.
    """
    return bool(scope is not None and scope.active)

# Merge-aware grade match fragment (gr must already be joined).
# Matches grades that are the selected canonical OR are aliases merged into it.
_GRADE_MATCH = (
    "(COALESCE(gr.display_name_override, gr.name) = :grade_name"
    " OR EXISTS (SELECT 1 FROM grade_merge_logs gml"
    " WHERE gml.org_id = CAST(:org_id AS UUID)"
    " AND gml.alias_name = gr.name AND gml.undone_at IS NULL"
    " AND (gml.canonical_name = :grade_name"
    " OR EXISTS (SELECT 1 FROM grades gr2 JOIN seasons s2 ON s2.id = gr2.season_id"
    " WHERE gr2.name = gml.canonical_name AND s2.organisation_id = CAST(:org_id AS UUID)"
    " AND gr2.display_name_override = :grade_name))))"
)

# Same merge-aware match, but against an ``import_effective_deltas`` row's free-text
# grade_label (ied must already be in scope) — a career-scope import residual has no
# grade_id (it spans many seasons' worth of same-named grades, see migration 154),
# so grade-filtered leaderboards match it by name exactly like _GRADE_MATCH does for
# a real grades row.
_IMPORT_GRADE_MATCH = (
    "(ied.grade_label = :grade_name"
    " OR EXISTS (SELECT 1 FROM grade_merge_logs gml"
    " WHERE gml.org_id = CAST(:org_id AS UUID)"
    " AND gml.alias_name = ied.grade_label AND gml.undone_at IS NULL"
    " AND (gml.canonical_name = :grade_name"
    " OR EXISTS (SELECT 1 FROM grades gr2 JOIN seasons s2 ON s2.id = gr2.season_id"
    " WHERE gr2.name = gml.canonical_name AND s2.organisation_id = CAST(:org_id AS UUID)"
    " AND gr2.display_name_override = :grade_name))))"
)


async def _resolve_grade_name(session: AsyncSession, org_id: str, grade_id: str) -> Optional[str]:
    """A grade_id's display name, for feeding _IMPORT_GRADE_MATCH from a grade_id filter.

    Import residuals (career-scope especially) carry no grade_id of their own —
    only the grade_id-filtered leaderboard branches need this one extra lookup
    to translate "this exact season's grade row" into the name their import
    match has to compare against.
    """
    row = (
        await session.execute(
            text("SELECT COALESCE(display_name_override, name) AS n FROM grades WHERE id = CAST(:gid AS UUID)"),
            {"gid": grade_id},
        )
    ).mappings().first()
    return row["n"] if row else None


# The branches of v_effective_player_season_stats that have NO per-innings rows
# behind them, and so are invisible to the per-game path a scoped career total
# has to use.
#
# `api` is CA's season aggregate for games we also hold scorecards for, and
# `manual_game` is a rollup of manual games that are themselves in the per-game
# views — counting either alongside the per-game rows would double every figure.
# The three below are different: a BetterImport historical CSV, a hand-entered
# season adjustment and the career-level "Prior Seasons & Adjustments" lump exist
# only as totals. Drop them and a club with fifty years of imported history would
# watch it vanish the moment the default junior filter applied.
_RESIDUAL_SOURCES = ("manual_aggregate", "manual_career", "import")


def _residual_totals_cte(scope: GradeScope, season_ids, params: dict) -> str:
    """A `residual_totals` CTE keyed on player_id, for the leaderboards.

    Same job as `_career_residuals` does for one player: a scoped leaderboard
    reads per-innings rows, so without this a club's BetterImport history would
    drop off its own all-time boards the moment a category filter applied. The
    existing `import_totals` CTE right beside this is the same pattern for the
    grade-filtered branch.
    """
    params["residual_sources"] = list(_RESIDUAL_SOURCES)
    scope.bind(params)
    season_clause = " AND pss.season_id = ANY(:season_ids)" if season_ids else ""
    # The caller binds `club_player_ids` (see _club_player_ids) beside `org_id`.
    held = _held_years_cte(
        f"{_OURS_GAMES}{scope.held_clause('g.grade_id')}",
        lambda a: f"{a}.player_id = ANY(CAST(:club_player_ids AS uuid[]))")
    return f"""
        {held}, residual_totals AS (
            SELECT pss.player_id,
                COALESCE(SUM(pss.matches), 0) AS games,
                COALESCE(SUM(pss.batting_innings), 0) AS innings,
                COALESCE(SUM(pss.runs), 0) AS total_runs,
                MAX(pss.high_score) AS high_score,
                COALESCE(SUM(pss.not_outs), 0) AS not_outs,
                COALESCE(SUM(pss.balls_faced), 0) AS total_balls,
                COALESCE(SUM(pss.fifties), 0) AS fifties,
                COALESCE(SUM(pss.hundreds), 0) AS hundreds,
                COALESCE(SUM(pss.ducks), 0) AS ducks,
                COALESCE(SUM(pss.fours), 0) AS total_fours,
                COALESCE(SUM(pss.sixes), 0) AS total_sixes,
                COALESCE(SUM(pss.wickets), 0) AS total_wickets,
                COALESCE(SUM(pss.bowling_innings), 0) AS bowling_innings,
                COALESCE(SUM(pss.runs_conceded), 0) AS bowling_runs,
                COALESCE(SUM(pss.overs), 0) AS total_overs,
                COALESCE(SUM(pss.bowling_balls), 0) AS bowling_balls,
                COALESCE(SUM(pss.maidens), 0) AS total_maidens,
                COALESCE(SUM(pss.five_wicket_innings), 0) AS five_fors,
                MAX(pss.best_bowling_wickets) AS best_bowling_wickets,
                COALESCE(SUM(pss.catches), 0) AS total_catches,
                COALESCE(SUM(pss.catches_wk), 0) AS total_catches_wk,
                COALESCE(SUM(pss.catches_non_wk), 0) AS total_catches_non_wk,
                COALESCE(SUM(pss.run_outs), 0) AS total_run_outs,
                COALESCE(SUM(pss.stumpings), 0) AS total_stumpings
            FROM v_effective_player_season_stats pss
            WHERE pss.player_id = ANY(CAST(:club_player_ids AS uuid[])){season_clause}
              AND ((pss.source = ANY(:residual_sources){scope.clause("pss.grade_id", "aggregate", label_column="pss.grade_label")})
                   OR {_summary_only_seasons_clause(scope)})
            GROUP BY pss.player_id
        )
    """


async def _career_residuals(
    session: AsyncSession,
    player_id: str,
    season_id: Optional[str],
    scope: Optional[GradeScope],
) -> dict:
    """Aggregate-only career figures that survive a grade-category filter.

    Two of the three residual branches carry a real `grade_id` (a season
    adjustment, an import delta) and are filtered by it. The career-level lump
    has none, and is kept: exclusion semantics mean a row we cannot categorise is
    not a row we know to be out of scope.

    A FORMAT filter is different and drops all three. An aggregate row has no
    game behind it and therefore no format at all, so counting it towards "his
    T20 record" would be inventing a figure rather than filtering one — the
    `kind='aggregate'` clause says so in SQL.
    """
    params: dict = {"pid": player_id, "sources": list(_RESIDUAL_SOURCES)}
    season_ids = await resolve_season_filter_no_org(session, season_id, include_shared=True)
    # Matches the unscoped career query's own behaviour: naming a season excludes
    # the NULL-season career lump, because a NULL never matches a season filter.
    season_clause = " AND pss.season_id = ANY(:sids)" if season_ids else ""
    if season_ids:
        params["sids"] = season_ids
    scope_clause = scope.clause("pss.grade_id", "aggregate", label_column="pss.grade_label") if _scoped(scope) else ""
    if _scoped(scope):
        scope.bind(params)
    # A summary-only season (no scorecards that year) is added back as well:
    # see _summary_only_seasons_clause.
    summary_clause = "FALSE"
    held = ""
    if _scoped(scope):
        params["club_org"] = await _player_org_id(session, player_id)
        held = "WITH" + _held_years_cte(
            "TRUE" + scope.held_clause("g.grade_id") + club_game_clause("g"),
            lambda a: f"{a}.player_id = CAST(:pid AS UUID)")
        summary_clause = _summary_only_seasons_clause(scope)
    res = await session.execute(
        text(f"""
            {held}
            SELECT
                COALESCE(SUM(pss.matches), 0) AS games,
                COALESCE(SUM(pss.batting_innings), 0) AS innings,
                COALESCE(SUM(pss.runs), 0) AS total_runs,
                MAX(pss.high_score) AS high_score,
                COALESCE(SUM(pss.not_outs), 0) AS not_outs,
                COALESCE(SUM(pss.balls_faced), 0) AS total_balls,
                COALESCE(SUM(pss.fifties), 0) AS fifties,
                COALESCE(SUM(pss.hundreds), 0) AS hundreds,
                COALESCE(SUM(pss.ducks), 0) AS ducks,
                COALESCE(SUM(pss.fours), 0) AS total_fours,
                COALESCE(SUM(pss.sixes), 0) AS total_sixes,
                COALESCE(SUM(pss.wickets), 0) AS total_wickets,
                COALESCE(SUM(pss.bowling_innings), 0) AS bowling_innings,
                COALESCE(SUM(pss.runs_conceded), 0) AS bowling_runs,
                COALESCE(SUM(pss.overs), 0) AS total_overs,
                COALESCE(SUM(pss.bowling_balls), 0) AS bowling_balls,
                COALESCE(SUM(pss.maidens), 0) AS total_maidens,
                COALESCE(SUM(pss.five_wicket_innings), 0) AS five_fors,
                COALESCE(SUM(pss.wides), 0) AS bowling_wides,
                COALESCE(SUM(pss.no_balls), 0) AS bowling_no_balls,
                MAX(pss.best_bowling_wickets) AS best_bowling_wickets,
                COALESCE(SUM(pss.catches), 0) AS total_catches,
                COALESCE(SUM(pss.catches_wk), 0) AS total_catches_wk,
                COALESCE(SUM(pss.catches_non_wk), 0) AS total_catches_non_wk,
                COALESCE(SUM(pss.run_outs), 0) AS total_run_outs,
                COALESCE(SUM(pss.stumpings), 0) AS total_stumpings
            FROM v_effective_player_season_stats pss
            WHERE pss.player_id = CAST(:pid AS UUID){season_clause}
              AND ((pss.source = ANY(:sources){scope_clause}) OR {summary_clause})
        """),
        params,
    )
    row = res.mappings().first()
    return dict(row) if row else {}


def _n(value) -> int:
    return int(value or 0)


def _extras_sum(*parts) -> Optional[int]:
    """Sum wides or no-balls from several sources, or None when none recorded any.

    A manual spell with a NULL count means the scorer did not track it, which is
    different from a tracked zero. An aggregate source can only say 0, so a 0
    there is passed in as None by the caller and cannot turn "not tracked" into
    a figure.
    """
    seen = [int(p) for p in parts if p is not None]
    return sum(seen) if seen else None


def _ratio(numerator, denominator, places: int = 2):
    """A derived stat, or None when there is nothing to divide by.

    Every blended average/rate is recomputed from the summed counts here rather
    than combined from the two sides' own averages, which would weight a career
    of imported totals the same as a single scorecard.
    """
    d = _n(denominator)
    return round(_n(numerator) / d, places) if d else None


async def _game_season_clause(session: AsyncSession, season_id, params: dict) -> str:
    """Season filter for a per-game query, binding into `params` in place.

    Reads `v_effective_games.season_id` (migration 169) rather than joining
    grades→seasons: a manual game may have no grade but always has a season, and
    deriving one through the grade would drop it (the v8.76.1 bug).
    """
    if not season_id:
        return ""
    season_ids = await resolve_season_filter_no_org(session, season_id, include_shared=True)
    if not season_ids:
        return ""
    params["career_season_ids"] = season_ids
    return " AND g.season_id = ANY(:career_season_ids)"

async def _club_amalgamates(session: AsyncSession, org_id) -> bool:
    """True when the club counts winter and summer of one year as ONE season
    (`organisations.amalgamate_seasons`). No club, or no row, is False."""
    if not org_id:
        return False
    res = await session.execute(
        text("SELECT amalgamate_seasons FROM organisations WHERE id = CAST(:o AS UUID)"),
        {"o": str(org_id)},
    )
    return bool(res.scalar())


async def _player_org_id(session: AsyncSession, player_id: str) -> Optional[str]:
    """The club a player belongs to, for `_SEASON_FOLD_CTE`'s `:fold_org`.

    A NULL org is a legitimate state (see the effective view's own org guard),
    and binds cleanly: no club seasons, so every season folds to itself and the
    query behaves exactly as it did before folding existed.
    """
    row = await session.execute(
        text("SELECT organisation_id FROM players WHERE id = CAST(:pid AS UUID)"),
        {"pid": player_id},
    )
    org = row.scalar()
    return str(org) if org else None


# "This game is our club's", for a query that already binds :org_id.
#
# A fixture between two synced clubs is ONE `games` row, and its grade — and so
# its season — belongs to whichever club synced it first. NEITHER club owns it:
# both played it and both hold scorecards against it. Testing
# `seasons.organisation_id` therefore hands the whole match to one club and
# hides it from the other, which is why every board here asks whether we were
# one of the two SIDES instead. See services/club_grades.py.
_OURS_GAMES = club_game_sql("g", "org_id")


def _matches_played_cte(season_clause: str, scope_clause: str,
                        grade_join: str = "", grade_clause: str = "") -> str:
    """Per player, the distinct in-scope matches they PLAYED — the "M" column.

    A board's games figure was ``COUNT(DISTINCT game_id)`` over its own
    per-innings rows, which counts matches the player BATTED in (or bowled in,
    or fielded in), not matches played. Beside an INN column that already means
    innings, M has to mean matches — and the profile's own MATCHES figure
    already does (:func:`_scoped_games_played`), so the two disagreed by every
    game a player was picked for and did not get a bat in.

    Unions the four ways we know somebody was in a game, the same set that
    function unions. **The games are narrowed FIRST** so the three per-innings
    tables are not scanned platform-wide, the shape ``records.py``'s
    ``grade_scoped_games`` already uses.

    ``grade_join`` / ``grade_clause`` narrow the games to one picked grade, for
    the boards that answer "this grade" (see :func:`_grade_matches_played`).
    """
    return f"""
        board_games AS (
            SELECT g.id
            FROM v_effective_games g
            JOIN seasons s ON s.id = g.season_id{grade_join}
            WHERE {_OURS_GAMES}{season_clause}{scope_clause}{grade_clause}
        ), matches_played AS (
            SELECT ap.player_id, COUNT(DISTINCT ap.game_id) AS games
            FROM (
                SELECT bi.player_id, bi.game_id FROM v_effective_batting_innings bi
                 WHERE bi.game_id IN (SELECT id FROM board_games)
                UNION
                SELECT bs.player_id, bs.game_id FROM v_effective_bowling_spells bs
                 WHERE bs.game_id IN (SELECT id FROM board_games)
                UNION
                SELECT fs.player_id, fs.game_id FROM v_effective_fielding_stats fs
                 WHERE fs.game_id IN (SELECT id FROM board_games) AND NOT fs.sub_only
                UNION
                SELECT ga.player_id, ga.game_id FROM game_appearances ga
                 WHERE ga.game_id IN (SELECT id FROM board_games)
                   AND {_APPEARANCE_PLAYED}
            ) ap
            GROUP BY ap.player_id
        )"""


# Stand-ins for the import-residual CTEs when a picked-grade board has none to
# blend (finals-only and captain-only views, or a grade id with no name to match
# an import by). The SELECT below them reads ``it.*`` (and ``ib.*``) either way,
# so leaving the join out failed the whole query with "missing FROM-clause entry
# for table it". Same columns, no rows: every figure is then the scorecards' own.
_NO_IMPORT_BAT_CTE = """
                , import_totals AS (
                    SELECT NULL::uuid AS player_id, 0::bigint AS games, 0::bigint AS innings,
                        0::bigint AS total_runs, NULL::int AS high_score, 0::bigint AS fifties,
                        0::bigint AS hundreds, 0::bigint AS ducks, 0::bigint AS total_fours,
                        0::bigint AS total_sixes, 0::bigint AS total_balls, 0::bigint AS not_outs
                    WHERE FALSE
                )
                """
_NO_IMPORT_BAT_JOIN = "LEFT JOIN import_totals it ON it.player_id = p.id"
_NO_IMPORT_BOWL_CTE = """
        , import_totals AS (
            SELECT NULL::uuid AS player_id, 0::bigint AS games, 0::bigint AS total_wickets,
                0::bigint AS bowling_innings, 0::bigint AS total_runs_conceded,
                0::numeric AS total_overs, 0::bigint AS total_maidens, 0::bigint AS five_fors
            WHERE FALSE
        ),
        import_best AS (
            SELECT NULL::uuid AS player_id, NULL::int AS best_bowling_wickets,
                NULL::text AS best_bowling_figures
            WHERE FALSE
        )
        """
_NO_IMPORT_BOWL_JOIN = ("LEFT JOIN import_totals it ON it.player_id = p.id "
                        "LEFT JOIN import_best ib ON ib.player_id = p.id")
_NO_IMPORT_FIELD_CTE = """
                , import_totals AS (
                    SELECT NULL::uuid AS player_id, 0::bigint AS games, 0::bigint AS total_catches,
                        0::bigint AS total_catches_wk, 0::bigint AS total_run_outs,
                        0::bigint AS total_stumpings
                    WHERE FALSE
                )
                """
_NO_IMPORT_FIELD_JOIN = "LEFT JOIN import_totals it ON it.player_id = p.id"


def _grade_matches_played(
    *, by_name: bool, season_clause: str, finals_clause: str, scope_clause: str,
    captain_only: Optional[bool], finals_only: Optional[bool], own_games: str,
) -> tuple[str, str, str]:
    """``(cte, join, games)`` for a leaderboard answering one picked grade.

    The grade-picked branches counted ``COUNT(DISTINCT game_id)`` over their own
    per-innings rows, so a player's M under "B Grade" was the matches he BATTED
    (or bowled, or fielded) in, while the same player read matches PLAYED on
    the all-grades board, his profile and StatLab. This is
    :func:`_matches_played_cte` narrowed to the picked grade, the same fix the
    scoped all-grades branch already has.

    ``own_games`` is the branch's own count, kept as a floor so this can only
    raise a figure, never lower one. Finals-only and captain-only boards are
    left on their own count, exactly as the all-grades finals and captain
    boards are: "finals batted in" and "matches as captain" are what those
    views mean, and picking a grade must not change that. ``cte`` carries a
    leading comma and ``join`` is empty there, so the caller pastes both
    unconditionally.
    """
    if captain_only or finals_only:
        return "", "", own_games
    if by_name:
        grade_join = " JOIN grades gr ON gr.id = g.grade_id"
        grade_clause = f" AND {_GRADE_MATCH}"
    else:
        grade_join = ""
        grade_clause = " AND g.grade_id = :grade_id"
    cte = _matches_played_cte(
        season_clause, finals_clause + scope_clause, grade_join, grade_clause)
    return (
        ",\n" + cte,
        "LEFT JOIN matches_played mp ON mp.player_id = p.id",
        f"GREATEST(COALESCE(MAX(mp.games), 0), {own_games})",
    )


async def _club_game_clause(
    session: AsyncSession, player_id: str, params: dict, alias: str = "g"
) -> str:
    """Restrict a per-game player read to games the player's OWN club played.

    CA issues one participant GUID per person across every club they turn out
    for, so a player's per-innings rows can sit on a game whose grade — and so
    whose season — belongs to another club. Without this, a Gosnells profile
    counts a match the player played for Willetton as one of its own: the
    reported case read 1st Grade 66 where CA's own figure for the club is 61.

    The predicate mirrors `iq_trends._ours_clause` and `_club_results`: a game
    is ours when its own club is us (`organisation_id`, migration 169 — derived
    through the grade's season for a synced game, stored outright on a manual
    one) **or when we are one of the two sides** (`home_org_id`/`away_org_id`,
    migration 167). That second half is what stops this dropping a real match:
    a fixture between two synced clubs is one `games` row owned by whichever
    club synced it first, so our own game can carry their season — and it is
    still ours. What it excludes is a game our club was never in.

    A player with no club binds NULL and the clause matches everything, which
    is the same answer the query gave before this existed. The comparison is
    written as a CAST rather than a bare `:param IS NULL` — asyncpg cannot
    infer a type for that and raises at execute time.
    """
    params["club_org"] = await _player_org_id(session, player_id)
    o = "CAST(:club_org AS UUID)"
    return (f" AND ({o} IS NULL"
            f" OR {alias}.organisation_id = {o}"
            f" OR {alias}.home_org_id = {o}"
            f" OR {alias}.away_org_id = {o})")


async def _career_identity(session: AsyncSession, player_id: str) -> dict:
    """The player columns every career payload carries alongside its figures.

    The season-aggregate queries get these from their `players` join for free;
    the per-game path has no such join, so a scoped career total would otherwise
    come back missing `name`/`organisation_id` and quietly change the response
    shape depending on whether a filter happened to be active.
    """
    res = await session.execute(
        text(
            "SELECT COALESCE(p.display_name_override, p.name) AS name, p.organisation_id "
            "FROM players p WHERE p.id = CAST(:pid AS UUID)"
        ),
        {"pid": player_id},
    )
    row = res.mappings().first()
    return {
        "player_id": player_id,
        "name": row["name"] if row else None,
        "organisation_id": row["organisation_id"] if row else None,
    }


async def _scoped_games_played(
    session: AsyncSession,
    player_id: str,
    season_id: Optional[str],
    scope: Optional[GradeScope],
) -> int:
    """Distinct in-scope games this player appeared in at all, however.

    A "games" figure derived from just ONE per-game table (a batting innings, a
    bowling spell, a fielding-stats row) undercounts the moment a player did
    something else in a game instead — most visibly a batting-only `qualifying`
    count, which deliberately excludes a "did not bat" row (right for `innings`/
    `average`, wrong for "how many matches did they play"). This unions every
    source of "they were in this game" — including a bare DNB batting row and a
    plain roster appearance with no stats at all — so a player who only bowled,
    only fielded, or was named but never got a knock still counts the match.
    Mirrors the unscoped path, where `player_season_stats.matches` already means
    "matches played", not "matches batted in".
    """
    params: dict = {"pid": player_id}
    season_clause = await _game_season_clause(session, season_id, params)
    club_clause = await _club_game_clause(session, player_id, params)
    scope_clause = (scope.clause("g.grade_id") if _scoped(scope) else "") \
        + club_clause
    if _scoped(scope):
        scope.bind(params)
    sql = f"""
        SELECT COUNT(DISTINCT g.id)
        FROM v_effective_games g
        WHERE g.id IN (
            SELECT bi.game_id FROM v_effective_batting_innings bi WHERE bi.player_id = CAST(:pid AS UUID)
            UNION
            SELECT bs.game_id FROM v_effective_bowling_spells bs WHERE bs.player_id = CAST(:pid AS UUID)
            UNION
            SELECT fs.game_id FROM v_effective_fielding_stats fs WHERE fs.player_id = CAST(:pid AS UUID) AND NOT fs.sub_only
            UNION
            -- A bare roster appearance counts as a match played, unless the
            -- fixture was called off (migration 266) or its scorecard shows no
            -- play (`game_status.looks_unplayed_sql`: a COMPLETED game with an
            -- empty scorecard). A club names a side for a game that
            -- is then washed out, and a Saturday nobody played is not a match.
            -- A game abandoned after play started still counts, via whichever
            -- of the three branches above holds its rows.
            SELECT ga.game_id FROM game_appearances ga
            JOIN games ag ON ag.id = ga.game_id
            WHERE ga.player_id = CAST(:pid AS UUID)
              AND NOT {not_played_game_sql('ag')}
              AND {_KEPT_GA}
        )
        {season_clause}{scope_clause}
    """
    result = await session.execute(text(sql), params)
    return int(result.scalar() or 0)


async def get_career_batting(
    session: AsyncSession,
    player_id: str,
    season_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> Optional[dict]:
    # Career totals normally come from CA's own season aggregates, which have no
    # grade dimension at all (the `api` branch of v_effective_player_season_stats
    # hardcodes grade_id NULL). Excluding a category is therefore only answerable
    # from the per-innings scorecards, so an active scope switches source — the
    # same trade the leaderboards already make when a grade filter is applied.
    if _scoped(scope):
        pg = await get_career_batting_from_innings(session, player_id, season_id=season_id, scope=scope) or {}
        r = await _career_residuals(session, player_id, season_id, scope)
        matches = await _scoped_games_played(session, player_id, season_id, scope)
        innings = _n(pg.get("innings")) + _n(r.get("innings"))
        runs = _n(pg.get("total_runs")) + _n(r.get("total_runs"))
        not_outs = _n(pg.get("not_outs")) + _n(r.get("not_outs"))
        balls = _n(pg.get("total_balls")) + _n(r.get("total_balls"))
        highs = [h for h in (pg.get("high_score"), r.get("high_score")) if h is not None]
        # The strike rate comes only from the innings that carry a ball count,
        # never from `runs` above. An aggregate-only residual has no innings
        # behind it at all, so it contributes runs and no coverage — which is
        # the whole point. See services/rate_coverage.py.
        cov_runs = _n(pg.get("covered_runs"))
        cov_balls = _n(pg.get("covered_balls"))
        cov_inns = _n(pg.get("covered_innings"))
        return {
            **await _career_identity(session, player_id),
            "innings": innings,
            "total_runs": runs,
            "high_score": max(highs) if highs else None,
            "average": _ratio(runs, innings - not_outs),
            "strike_rate": rc.strike_rate(cov_runs, cov_balls),
            "strike_rate_coverage": rc.coverage(cov_inns, max(innings, cov_inns)),
            "fifties": _n(pg.get("fifties")) + _n(r.get("fifties")),
            "hundreds": _n(pg.get("hundreds")) + _n(r.get("hundreds")),
            "ducks": _n(pg.get("ducks")) + _n(r.get("ducks")),
            "total_fours": _n(pg.get("total_fours")) + _n(r.get("total_fours")),
            "total_sixes": _n(pg.get("total_sixes")) + _n(r.get("total_sixes")),
            "games": matches + _n(r.get("games")),
        }
    season_ids = await resolve_season_filter_no_org(session, season_id)
    season_clause = " AND pss.season_id = ANY(:sids)" if season_ids else ""
    params: dict = {"pid": player_id}
    if season_ids:
        params["sids"] = season_ids
    result = await session.execute(
        text(f"""
            SELECT
                p.id AS player_id,
                COALESCE(p.display_name_override, p.name) AS name,
                p.organisation_id,
                COALESCE(SUM(pss.batting_innings), 0) AS innings,
                COALESCE(SUM(pss.runs), 0) AS total_runs,
                MAX(pss.high_score) AS high_score,
                ROUND(SUM(pss.runs)::numeric / NULLIF(SUM(pss.batting_innings) - SUM(pss.not_outs), 0), 2) AS average,
                ROUND(SUM(pss.runs)::numeric / NULLIF(SUM(pss.balls_faced), 0) * 100, 2) AS strike_rate,
                COALESCE(SUM(pss.fifties), 0) AS fifties,
                COALESCE(SUM(pss.hundreds), 0) AS hundreds,
                COALESCE(SUM(pss.fours), 0) AS total_fours,
                COALESCE(SUM(pss.sixes), 0) AS total_sixes,
                COALESCE(SUM(pss.ducks), 0) AS ducks,
                COALESCE(SUM(pss.not_outs), 0) AS not_outs,
                COALESCE(SUM(pss.matches), 0) AS games
            FROM players p
            LEFT JOIN v_effective_player_season_stats pss ON pss.player_id = p.id{season_clause}
            WHERE p.id = :pid
            GROUP BY p.id, p.name, p.organisation_id
        """),
        params,
    )
    row = result.mappings().first()
    if not row:
        return None
    career = {**dict(row), **await _batting_rate_from_innings(session, player_id, season_id, row["innings"])}
    topped = held_topup.add_to_batting(
        career, await held_topup.season_topups(session, player_id, row["organisation_id"], season_ids))
    if topped:
        career["topped_up"] = topped
    return career


async def _batting_rate_from_innings(
    session: AsyncSession,
    player_id: str,
    season_id: Optional[str],
    aggregate_innings,
) -> dict:
    """Replace an aggregate strike rate with one worked out per innings.

    CA's season aggregate carries a runs total and a balls total that need not
    describe the same innings: a season scored partly on paper reports every
    run and only the balls somebody typed in. Nothing in that one row can
    separate them, so the fix is to stop reading it and re-derive the rate from
    the scorecards we hold, which is where the two halves stay together.

    A season we hold no scorecards for at all keeps the aggregate figure and is
    reported as an aggregate basis rather than a fraction — there is nothing to
    count innings against, and withholding every historical club's strike rate
    would be a worse answer than saying where it came from.
    """
    pg = await get_career_batting_from_innings(session, player_id, season_id=season_id) or {}
    counted = _n(pg.get("covered_innings"))
    if not counted:
        return {"strike_rate_coverage": {**rc.coverage(0, _n(aggregate_innings)), "basis": "aggregate"}}
    return {
        "strike_rate": rc.strike_rate(_n(pg.get("covered_runs")), _n(pg.get("covered_balls"))),
        "strike_rate_coverage": {
            **rc.coverage(counted, max(_n(aggregate_innings), counted)),
            "basis": "innings",
        },
    }


async def _bowling_rate_from_spells(
    session: AsyncSession,
    player_id: str,
    season_id: Optional[str],
    aggregate_spells,
) -> dict:
    """The bowling twin of :func:`_batting_rate_from_innings`.

    Milder in practice: a scorer who records nothing else still records the
    overs, so most clubs come out fully covered and no note is drawn.
    """
    pg = await get_career_bowling_from_spells(session, player_id, season_id=season_id) or {}
    counted = _n(pg.get("covered_spells"))
    if not counted:
        return {"economy_coverage": {**rc.coverage(0, _n(aggregate_spells)), "basis": "aggregate"}}
    balls = _n(pg.get("covered_bowl_balls"))
    return {
        "economy": rc.economy(_n(pg.get("covered_conceded")), balls),
        "bowling_strike_rate": (
            round(balls / _n(pg.get("covered_wickets")), 2)
            if _n(pg.get("covered_wickets")) else None
        ),
        "economy_coverage": {
            **rc.coverage(counted, max(_n(aggregate_spells), counted)),
            "basis": "innings",
        },
    }


async def get_career_bowling(
    session: AsyncSession,
    player_id: str,
    season_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> Optional[dict]:
    if _scoped(scope):
        pg = await get_career_bowling_from_spells(session, player_id, season_id=season_id, scope=scope) or {}
        r = await _career_residuals(session, player_id, season_id, scope)
        matches = await _scoped_games_played(session, player_id, season_id, scope)
        wickets = _n(pg.get("total_wickets")) + _n(r.get("total_wickets"))
        conceded = _n(pg.get("total_runs")) + _n(r.get("bowling_runs"))
        balls = _n(pg.get("total_balls")) + _n(r.get("bowling_balls"))
        best = [w for w in (pg.get("best_figures_wickets"), r.get("best_bowling_wickets")) if w is not None]
        # Economy and balls-per-wicket read only the spells that carry an overs
        # figure, for the same reason the strike rate above reads only the
        # innings that carry a ball count.
        cov_conceded = _n(pg.get("covered_conceded"))
        cov_balls = _n(pg.get("covered_bowl_balls"))
        cov_wkts = _n(pg.get("covered_wickets"))
        cov_spells = _n(pg.get("covered_spells"))
        spells = _n(pg.get("spells")) + _n(r.get("bowling_innings"))
        return {
            **await _career_identity(session, player_id),
            "total_wickets": wickets,
            "average": _ratio(conceded, wickets),
            "economy": rc.economy(cov_conceded, cov_balls),
            "economy_coverage": rc.coverage(cov_spells, max(spells, cov_spells)),
            "best_figures_wickets": max(best) if best else None,
            # Only the per-game side can name the actual figures — a residual
            # branch carries the wicket count but its `best_bowling_figures`
            # string belongs to a spell we have no scorecard for, so pairing it
            # with a blended maximum could print figures from the wrong innings.
            "best_bowling_figures": pg.get("best_bowling_figures"),
            "total_maidens": _n(pg.get("total_maidens")) + _n(r.get("total_maidens")),
            "total_overs": _n(pg.get("total_overs")) + _n(r.get("total_overs")),
            "total_runs": conceded,
            "five_fors": _n(pg.get("five_fors")) + _n(r.get("five_fors")),
            "bowling_strike_rate": _ratio(cov_balls, cov_wkts),
            # Balls bowled, so a screen can add overs in cricket notation
            # without summing 10.4 + 10.4 as decimals.
            "total_balls": balls,
            "total_wides": _extras_sum(pg.get("total_wides"), r.get("bowling_wides") or None),
            "total_no_balls": _extras_sum(pg.get("total_no_balls"), r.get("bowling_no_balls") or None),
            "games": matches + _n(r.get("games")),
        }
    season_ids = await resolve_season_filter_no_org(session, season_id)
    season_clause = " AND pss.season_id = ANY(:sids)" if season_ids else ""
    params: dict = {"pid": player_id}
    if season_ids:
        params["sids"] = season_ids
    result = await session.execute(
        text(f"""
            SELECT
                p.id AS player_id,
                COALESCE(p.display_name_override, p.name) AS name,
                p.organisation_id,
                COALESCE(SUM(pss.matches), 0) AS games,
                COALESCE(SUM(pss.wickets), 0) AS total_wickets,
                ROUND(SUM(pss.runs_conceded)::numeric / NULLIF(SUM(pss.wickets), 0), 2) AS average,
                ROUND(SUM(pss.runs_conceded)::numeric / NULLIF(SUM(pss.bowling_balls), 0) * 6, 2) AS economy,
                MAX(pss.best_bowling_wickets) AS best_figures_wickets,
                -- The figures come from the row that holds the best wicket count, or
                -- from none. Picking the best of the rows that merely HAVE figures
                -- printed 5-20 beside a career best of 6 whenever the 6-wicket
                -- season was a typed adjustment with no figures; with no figures
                -- the page says "6 wickets", which is true.
                (ARRAY_AGG(CASE WHEN pss.best_bowling_figures ~ '^[0-9]+-[0-9]+$'
                                THEN pss.best_bowling_figures END
                    ORDER BY pss.best_bowling_wickets DESC NULLS LAST,
                             CASE WHEN pss.best_bowling_figures ~ '^[0-9]+-[0-9]+$'
                                  THEN SPLIT_PART(pss.best_bowling_figures, '-', 2)::integer END ASC NULLS LAST
                 ) FILTER (WHERE pss.best_bowling_wickets IS NOT NULL))[1] AS best_bowling_figures,
                COALESCE(SUM(pss.maidens), 0) AS total_maidens,
                COALESCE(SUM(pss.overs), 0) AS total_overs,
                COALESCE(SUM(pss.runs_conceded), 0) AS total_runs,
                COALESCE(SUM(pss.five_wicket_innings), 0) AS five_fors,
                COALESCE(SUM(pss.bowling_innings), 0) AS bowling_innings,
                COALESCE(SUM(pss.wides), 0) AS total_wides,
                COALESCE(SUM(pss.no_balls), 0) AS total_no_balls,
                -- Each season's overs are cricket notation, so convert row by row
                -- before adding (rule 7); SUM(overs) above is the legacy figure.
                COALESCE(SUM(FLOOR(pss.overs) * 6 + ROUND((pss.overs - FLOOR(pss.overs)) * 10)), 0)::bigint AS total_balls,
                ROUND(SUM(pss.bowling_balls)::numeric / NULLIF(SUM(pss.wickets), 0), 2) AS bowling_strike_rate
            FROM players p
            LEFT JOIN v_effective_player_season_stats pss ON pss.player_id = p.id{season_clause}
            WHERE p.id = :pid
            GROUP BY p.id, p.name, p.organisation_id
        """),
        params,
    )
    row = result.mappings().first()
    if not row:
        return None
    career = {
        **dict(row),
        **await _bowling_rate_from_spells(session, player_id, season_id, row["bowling_innings"]),
    }
    topped = held_topup.add_to_bowling(
        career, await held_topup.season_topups(session, player_id, row["organisation_id"], season_ids))
    if topped:
        career["topped_up"] = topped
    return career


async def get_career_fielding(
    session: AsyncSession,
    player_id: str,
    season_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> Optional[dict]:
    if _scoped(scope):
        pg = await get_career_fielding_from_stats(session, player_id, season_id=season_id, scope=scope) or {}
        r = await _career_residuals(session, player_id, season_id, scope)
        matches = await _scoped_games_played(session, player_id, season_id, scope)
        catches = _n(pg.get("total_catches")) + _n(r.get("total_catches"))
        run_outs = _n(pg.get("total_run_outs")) + _n(r.get("total_run_outs"))
        stumpings = _n(pg.get("total_stumpings")) + _n(r.get("total_stumpings"))
        catches_wk = _n(pg.get("total_catches_wk")) + _n(r.get("total_catches_wk"))
        return {
            **await _career_identity(session, player_id),
            "total_catches": catches,
            "total_catches_wk": catches_wk,
            "total_catches_non_wk": max(catches - catches_wk, 0),
            "total_run_outs": run_outs,
            # See the NULL columns in get_career_fielding_from_stats: the
            # per-game table holds one run-out count and never splits assisted
            # from unassisted, so a blended split would be part real, part guess.
            "total_assisted_run_outs": None,
            "total_unassisted_run_outs": None,
            "total_stumpings": stumpings,
            "total_dismissals": catches + run_outs + stumpings,
            "games": matches + _n(r.get("games")),
        }
    season_ids = await resolve_season_filter_no_org(session, season_id)
    season_clause = " AND pss.season_id = ANY(:sids)" if season_ids else ""
    params: dict = {"pid": player_id}
    if season_ids:
        params["sids"] = season_ids
    result = await session.execute(
        text(f"""
            SELECT
                p.id AS player_id,
                COALESCE(p.display_name_override, p.name) AS name,
                p.organisation_id,
                COALESCE(SUM(pss.matches), 0) AS games,
                COALESCE(SUM(pss.catches), 0) AS total_catches,
                COALESCE(SUM(pss.catches_wk), 0) AS total_catches_wk,
                COALESCE(SUM(pss.catches_non_wk), 0) AS total_catches_non_wk,
                COALESCE(SUM(pss.run_outs), 0) AS total_run_outs,
                COALESCE(SUM(pss.assisted_run_outs), 0) AS total_assisted_run_outs,
                COALESCE(SUM(pss.unassisted_run_outs), 0) AS total_unassisted_run_outs,
                COALESCE(SUM(pss.stumpings), 0) AS total_stumpings,
                COALESCE(SUM(pss.catches + pss.run_outs + pss.stumpings), 0) AS total_dismissals
            FROM players p
            LEFT JOIN v_effective_player_season_stats pss ON pss.player_id = p.id{season_clause}
            WHERE p.id = :pid
            GROUP BY p.id, p.name, p.organisation_id
        """),
        params,
    )
    row = result.mappings().first()
    if not row:
        return None
    career = dict(row)
    topped = held_topup.add_to_fielding(
        career, await held_topup.season_topups(session, player_id, row["organisation_id"], season_ids))
    if topped:
        career["topped_up"] = topped
    return career


def _build_recent_games_cte(
    player_id_param: str, n_param: str, club_clause: str = ""
) -> str:
    # UNION (not UNION ALL) already deduplicates game_ids; the JOIN with games
    # is 1:1 on the PK, so no DISTINCT is needed — and PostgreSQL requires
    # ORDER BY columns to appear in the SELECT list when DISTINCT is used.
    return f"""recent_games AS (
        SELECT g.id AS game_id
        FROM (
            SELECT bi.game_id FROM v_effective_batting_innings bi WHERE bi.player_id = CAST(:{player_id_param} AS UUID)
            UNION
            SELECT bs.game_id FROM v_effective_bowling_spells bs WHERE bs.player_id = CAST(:{player_id_param} AS UUID)
            UNION
            SELECT fs.game_id FROM v_effective_fielding_stats fs WHERE fs.player_id = CAST(:{player_id_param} AS UUID) AND NOT fs.sub_only
            UNION
            SELECT ga.game_id FROM game_appearances ga WHERE ga.player_id = CAST(:{player_id_param} AS UUID)
              AND {_KEPT_GA}
        ) ap
        JOIN v_effective_games g ON g.id = ap.game_id
        WHERE TRUE{club_clause}
        ORDER BY g.played_at DESC NULLS LAST
        LIMIT :{n_param}
    )"""


def _build_date_filtered_games_cte(
    player_id_param: str, start_date: Optional[str], end_date: Optional[str],
    club_clause: str = "",
) -> str:
    """CTE: the player's games filtered to a date window.

    Uses g.played_at when present; falls back to season-window overlap
    (Oct s.year → Apr s.year+1) for games where played_at is NULL.
    Games whose seasons have no year (s.year IS NULL) are excluded from
    the fallback path — they can only match via played_at.
    """
    date_conds = []
    season_conds = []
    if start_date:
        date_conds.append("g.played_at >= CAST(:start_date AS DATE)")
        season_conds.append("MAKE_DATE(s.year + 1, 4, 30) >= CAST(:start_date AS DATE)")
    if end_date:
        date_conds.append("g.played_at <= CAST(:end_date AS DATE)")
        season_conds.append("MAKE_DATE(s.year, 10, 1) <= CAST(:end_date AS DATE)")

    date_clause = " AND ".join(date_conds) if date_conds else "TRUE"
    season_clause = " AND ".join(season_conds) if season_conds else "TRUE"

    where_clause = f"""WHERE (
            (g.played_at IS NOT NULL AND {date_clause})
            OR (g.played_at IS NULL AND s.year IS NOT NULL AND {season_clause})
        ){club_clause}"""

    return f"""date_filtered_games AS (
        SELECT g.id AS game_id
        FROM (
            SELECT bi.game_id FROM v_effective_batting_innings bi WHERE bi.player_id = CAST(:{player_id_param} AS UUID)
            UNION
            SELECT bs.game_id FROM v_effective_bowling_spells bs WHERE bs.player_id = CAST(:{player_id_param} AS UUID)
            UNION
            SELECT fs.game_id FROM v_effective_fielding_stats fs WHERE fs.player_id = CAST(:{player_id_param} AS UUID) AND NOT fs.sub_only
            UNION
            SELECT ga.game_id FROM game_appearances ga WHERE ga.player_id = CAST(:{player_id_param} AS UUID)
              AND {_KEPT_GA}
        ) ap
        JOIN v_effective_games g ON g.id = ap.game_id
        LEFT JOIN grades gr ON gr.id = g.grade_id
        LEFT JOIN seasons s ON s.id = gr.season_id
        {where_clause}
    )"""


async def get_career_batting_from_innings(
    session: AsyncSession,
    player_id: str,
    last_n_games: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    season_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> Optional[dict]:
    params: dict = {"pid": player_id}
    ctes = []
    game_filter = ""
    season_clause = await _game_season_clause(session, season_id, params)
    club_clause = await _club_game_clause(session, player_id, params)
    scope_clause = (scope.clause("g.grade_id") if _scoped(scope) else "") \
        + club_clause
    if _scoped(scope):
        scope.bind(params)

    if last_n_games:
        params["n"] = last_n_games
        ctes.append(_build_recent_games_cte("pid", "n", club_clause))
        game_filter = "AND bi.game_id IN (SELECT game_id FROM recent_games)"
    elif start_date or end_date:
        if start_date:
            params["start_date"] = date_cls.fromisoformat(start_date)
        if end_date:
            params["end_date"] = date_cls.fromisoformat(end_date)
        ctes.append(_build_date_filtered_games_cte(
            "pid", start_date, end_date, club_clause))
        game_filter = "AND bi.game_id IN (SELECT game_id FROM date_filtered_games)"

    ctes.append(f"""qualifying AS (
        SELECT bi.runs, bi.balls, bi.fours, bi.sixes, bi.not_out, bi.game_id
        FROM v_effective_batting_innings bi
        JOIN v_effective_games g ON g.id = bi.game_id
        WHERE bi.player_id = CAST(:pid AS UUID)
          AND NOT COALESCE(bi.did_not_bat, FALSE)
          AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
          {game_filter}{season_clause}{scope_clause}
    )""")

    sql = f"""
        WITH {', '.join(ctes)}
        SELECT
            COALESCE(COUNT(*), 0) AS innings,
            COALESCE(SUM(runs), 0) AS total_runs,
            MAX(runs) AS high_score,
            ROUND(SUM(runs)::numeric / NULLIF(COUNT(*) - SUM(not_out::int), 0), 2) AS average,
            {rc.strike_rate_sql('q')} AS strike_rate,
            {rc.batting_rate_columns('q')},
            COALESCE(SUM(CASE WHEN runs >= 50 AND runs < 100 THEN 1 ELSE 0 END), 0) AS fifties,
            COALESCE(SUM(CASE WHEN runs >= 100 THEN 1 ELSE 0 END), 0) AS hundreds,
            COALESCE(SUM(CASE WHEN runs = 0 AND NOT not_out THEN 1 ELSE 0 END), 0) AS ducks,
            COALESCE(SUM(fours), 0) AS total_fours,
            COALESCE(SUM(sixes), 0) AS total_sixes,
            COUNT(DISTINCT game_id) AS games,
            -- Exposed so a caller blending this with the aggregate-only
            -- residuals below can recompute the average from summed counts
            -- rather than trying to average two averages.
            COALESCE(SUM(not_out::int), 0) AS not_outs,
            COALESCE(SUM(balls), 0) AS total_balls
        FROM qualifying q
    """
    result = await session.execute(text(sql), params)
    row = result.mappings().first()
    if not row:
        return None
    d = dict(row)
    d["player_id"] = player_id
    return d


async def get_career_bowling_from_spells(
    session: AsyncSession,
    player_id: str,
    last_n_games: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    season_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> Optional[dict]:
    params: dict = {"pid": player_id}
    ctes = []
    game_filter = ""
    season_clause = await _game_season_clause(session, season_id, params)
    club_clause = await _club_game_clause(session, player_id, params)
    scope_clause = (scope.clause("g.grade_id") if _scoped(scope) else "") \
        + club_clause
    if _scoped(scope):
        scope.bind(params)

    if last_n_games:
        params["n"] = last_n_games
        ctes.append(_build_recent_games_cte("pid", "n", club_clause))
        game_filter = "AND bs.game_id IN (SELECT game_id FROM recent_games)"
    elif start_date or end_date:
        if start_date:
            params["start_date"] = date_cls.fromisoformat(start_date)
        if end_date:
            params["end_date"] = date_cls.fromisoformat(end_date)
        ctes.append(_build_date_filtered_games_cte(
            "pid", start_date, end_date, club_clause))
        game_filter = "AND bs.game_id IN (SELECT game_id FROM date_filtered_games)"

    ctes.append(f"""qualifying AS (
        SELECT bs.wickets, bs.runs, bs.maidens, bs.overs, bs.game_id, bs.wides, bs.no_balls
        FROM v_effective_bowling_spells bs
        JOIN v_effective_games g ON g.id = bs.game_id
        WHERE bs.player_id = CAST(:pid AS UUID)
          {game_filter}{season_clause}{scope_clause}
    )""")

    sql = f"""
        WITH {', '.join(ctes)}
        SELECT
            COALESCE(SUM(wickets), 0) AS total_wickets,
            ROUND(SUM(runs)::numeric / NULLIF(SUM(wickets), 0), 2) AS average,
            {rc.economy_sql('q')} AS economy,
            {rc.bowling_rate_columns('q')},
            (SELECT wickets FROM qualifying ORDER BY wickets DESC, runs ASC LIMIT 1) AS best_figures_wickets,
            (SELECT wickets::text || '/' || runs::text FROM qualifying ORDER BY wickets DESC, runs ASC LIMIT 1) AS best_bowling_figures,
            COALESCE(SUM(maidens), 0) AS total_maidens,
            COALESCE(SUM(overs), 0) AS total_overs,
            -- Runs conceded. The season-aggregate path calls this `total_runs`
            -- too; a caller switching between the two must not have to rename it.
            COALESCE(SUM(runs), 0) AS total_runs,
            COALESCE(SUM(CASE WHEN wickets >= 5 THEN 1 ELSE 0 END), 0) AS five_fors,
            -- NULL (not 0) when no spell in the window recorded the count: a
            -- manual spell's NULL means the scorer did not track it.
            SUM(wides) AS total_wides,
            SUM(no_balls) AS total_no_balls,
            COUNT(DISTINCT game_id) AS games,
            COUNT(*) AS spells,
            {rc.bowling_strike_rate_sql('q')} AS bowling_strike_rate,
            -- Balls bowled, from cricket's own overs notation (10.2 = 10 overs
            -- and 2 balls, not 10.2 overs). Exposed for the same blending reason
            -- as batting's not_outs.
            COALESCE(SUM(FLOOR(overs) * 6 + ROUND((overs - FLOOR(overs)) * 10)), 0) AS total_balls
        FROM qualifying q
    """
    result = await session.execute(text(sql), params)
    row = result.mappings().first()
    if not row:
        return None
    d = dict(row)
    d["player_id"] = player_id
    return d


async def get_career_fielding_from_stats(
    session: AsyncSession,
    player_id: str,
    last_n_games: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    season_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> Optional[dict]:
    params: dict = {"pid": player_id}
    ctes = []
    game_filter = ""
    season_clause = await _game_season_clause(session, season_id, params)
    club_clause = await _club_game_clause(session, player_id, params)
    scope_clause = (scope.clause("g.grade_id") if _scoped(scope) else "") \
        + club_clause
    if _scoped(scope):
        scope.bind(params)

    if last_n_games:
        params["n"] = last_n_games
        ctes.append(_build_recent_games_cte("pid", "n", club_clause))
        game_filter = "AND fs.game_id IN (SELECT game_id FROM recent_games)"
    elif start_date or end_date:
        if start_date:
            params["start_date"] = date_cls.fromisoformat(start_date)
        if end_date:
            params["end_date"] = date_cls.fromisoformat(end_date)
        ctes.append(_build_date_filtered_games_cte(
            "pid", start_date, end_date, club_clause))
        game_filter = "AND fs.game_id IN (SELECT game_id FROM date_filtered_games)"

    ctes.append(f"""qualifying AS (
        SELECT fs.catches, fs.catches_wk, fs.run_outs, fs.stumpings, fs.game_id, fs.sub_only
        FROM v_effective_fielding_stats fs
        JOIN v_effective_games g ON g.id = fs.game_id
        WHERE fs.player_id = CAST(:pid AS UUID)
          {game_filter}{season_clause}{scope_clause}
    )""")

    sql = f"""
        WITH {', '.join(ctes)}
        SELECT
            COALESCE(SUM(catches), 0) AS total_catches,
            COALESCE(SUM(catches_wk), 0) AS total_catches_wk,
            COALESCE(SUM(catches - catches_wk), 0) AS total_catches_non_wk,
            COALESCE(SUM(run_outs), 0) AS total_run_outs,
            -- `fielding_stats` holds one run-out count per game and never splits
            -- assisted from unassisted (only CA's season aggregate does), so a
            -- scoped total genuinely cannot answer this. NULL says "not known
            -- for this view", which the profile renders as a dash — reporting 0
            -- would read as "never assisted a run-out".
            NULL::bigint AS total_assisted_run_outs,
            NULL::bigint AS total_unassisted_run_outs,
            COALESCE(SUM(stumpings), 0) AS total_stumpings,
            COALESCE(SUM(catches + run_outs + stumpings), 0) AS total_dismissals,
            COUNT(DISTINCT game_id) FILTER (WHERE NOT sub_only) AS games
        FROM qualifying
    """
    result = await session.execute(text(sql), params)
    row = result.mappings().first()
    if not row:
        return None
    d = dict(row)
    d["player_id"] = player_id
    return d


async def get_batting_leaderboard(
    session: AsyncSession,
    org_id: str,
    season_id: Optional[str] = None,
    grade_id: Optional[str] = None,
    limit: int = 20,
    finals_only: Optional[bool] = None,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    return await get_batting_leaderboard_extended(session, org_id, season_id, grade_id, "total_runs", limit, finals_only=finals_only, scope=scope)


async def get_bowling_leaderboard(
    session: AsyncSession,
    org_id: str,
    season_id: Optional[str] = None,
    grade_id: Optional[str] = None,
    limit: int = 20,
    finals_only: Optional[bool] = None,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    return await get_bowling_leaderboard_extended(session, org_id, season_id, grade_id, "total_wickets", limit, finals_only=finals_only, scope=scope)


async def get_fielding_leaderboard(
    session: AsyncSession,
    org_id: str,
    season_id: Optional[str] = None,
    grade_id: Optional[str] = None,
    sort_by: str = "total_dismissals",
    limit: int = 20,
    grade_name: Optional[str] = None,
    finals_only: Optional[bool] = None,
    captain_only: Optional[bool] = None,
    gender: Optional[str] = None,
    overseas: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    ALLOWED_SORTS = {"total_catches", "total_catches_non_wk", "total_catches_wk", "total_run_outs", "total_stumpings", "total_dismissals", "games"}
    if sort_by not in ALLOWED_SORTS:
        sort_by = "total_dismissals"
    # An explicitly picked grade beats the CATEGORY default, but not the match
    # type: 4th Grade AND Two Day is the combination this filter exists for.
    if grade_id or grade_name:
        scope = scope.formats_only() if scope is not None else None

    season_ids = await resolve_season_filter(session, org_id, season_id, include_shared=True)

    finals_clause = " AND g.is_final = TRUE" if finals_only else ""
    scope_clause = scope.clause("g.grade_id") if _scoped(scope) else ""
    captain_join = (" JOIN v_game_roles gap ON gap.game_id = fs.game_id AND gap.player_id = fs.player_id AND gap.is_captain = TRUE" if captain_only else "")
    gender_clause = f" AND p.gender = :gender" if gender else ""
    if overseas == "only":
        overseas_clause = " AND p.is_overseas = TRUE"
    elif overseas == "exclude":
        overseas_clause = " AND (p.is_overseas IS NULL OR p.is_overseas = FALSE)"
    else:
        overseas_clause = ""
    params: dict = {"org_id": org_id, "limit": limit}
    if _scoped(scope):
        # Bound once for every branch below: the finals and captain branches
        # interpolate scope_clause directly, and a clause whose parameter was
        # never bound fails at execute time, not at import. The SIRS queries
        # bind their own inside _sirs_base_clauses.
        scope.bind(params)
    if gender:
        params["gender"] = gender
    if season_ids:
        params["season_ids"] = season_ids

    # See the equivalent note in get_batting_leaderboard_extended: import residuals
    # can't be attributed to a final or a captain's game, so are only blended in
    # for the plain grade view.
    include_import = not captain_only and not finals_only

    if grade_id:
        params["grade_id"] = grade_id
        import_cte = _NO_IMPORT_FIELD_CTE
        import_join = _NO_IMPORT_FIELD_JOIN
        qualify_clause = "fs.player_id IS NOT NULL"
        if include_import:
            import_grade_name = await _resolve_grade_name(session, org_id, grade_id)
            if import_grade_name:
                params["grade_name"] = import_grade_name
                import_season_clause = " AND ied.season_id = ANY(:season_ids)" if season_ids else ""
                qualify_clause = "fs.player_id IS NOT NULL OR it.player_id IS NOT NULL"
                import_cte = f"""
                , import_totals AS (
                    SELECT ied.player_id,
                        COALESCE(SUM(ied.matches), 0) AS games,
                        COALESCE(SUM(ied.catches), 0) AS total_catches,
                        COALESCE(SUM(ied.catches_wk), 0) AS total_catches_wk,
                        COALESCE(SUM(ied.run_outs), 0) AS total_run_outs,
                        COALESCE(SUM(ied.stumpings), 0) AS total_stumpings
                    FROM import_effective_deltas ied
                    WHERE ied.organisation_id = :org_id AND {_IMPORT_GRADE_MATCH}{import_season_clause}
                    GROUP BY ied.player_id
                )
                """
                import_join = "LEFT JOIN import_totals it ON it.player_id = p.id"
        mp_cte, mp_join, games_expr = _grade_matches_played(
            by_name=False, season_clause="", finals_clause=finals_clause,
            scope_clause=scope_clause, captain_only=captain_only, finals_only=finals_only,
            own_games="COUNT(DISTINCT fs.game_id) FILTER (WHERE NOT fs.sub_only)")
        base = f"""
            WITH fielding_qualifying AS (
                SELECT fs.player_id, fs.game_id, fs.catches, fs.catches_wk, fs.run_outs, fs.stumpings, fs.sub_only
                FROM v_effective_fielding_stats fs
                JOIN v_effective_games g ON g.id = fs.game_id{captain_join}
                WHERE g.grade_id = :grade_id{finals_clause}{scope_clause}
            ){import_cte}{mp_cte}
            SELECT * FROM (
                SELECT
                    p.id AS player_id,
                    COALESCE(p.display_name_override, p.name) AS name,
                    {games_expr} + COALESCE(MAX(it.games), 0) AS games,
                    COALESCE(SUM(fs.catches), 0) + COALESCE(MAX(it.total_catches), 0) AS total_catches,
                    COALESCE(SUM(fs.catches_wk), 0) + COALESCE(MAX(it.total_catches_wk), 0) AS total_catches_wk,
                    COALESCE(SUM(fs.catches - fs.catches_wk), 0) + COALESCE(MAX(it.total_catches), 0) - COALESCE(MAX(it.total_catches_wk), 0) AS total_catches_non_wk,
                    COALESCE(SUM(fs.run_outs), 0) + COALESCE(MAX(it.total_run_outs), 0) AS total_run_outs,
                    COALESCE(SUM(fs.stumpings), 0) + COALESCE(MAX(it.total_stumpings), 0) AS total_stumpings,
                    COALESCE(SUM(fs.catches + fs.run_outs + fs.stumpings), 0)
                        + COALESCE(MAX(it.total_catches), 0) + COALESCE(MAX(it.total_run_outs), 0) + COALESCE(MAX(it.total_stumpings), 0) AS total_dismissals
                FROM players p
                LEFT JOIN fielding_qualifying fs ON fs.player_id = p.id
                {mp_join}
                {import_join}
                WHERE p.organisation_id = :org_id{gender_clause}{overseas_clause}
                  AND ({qualify_clause})
                GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ) t
            ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit
        """
        result = await session.execute(text(base), params)
        return [dict(r) for r in result.mappings()]

    if grade_name:
        params["grade_name"] = grade_name
        season_clause = " AND gr.season_id = ANY(:season_ids)" if season_ids else ""
        import_cte = _NO_IMPORT_FIELD_CTE
        import_join = _NO_IMPORT_FIELD_JOIN
        qualify_clause = "fs.player_id IS NOT NULL"
        if include_import:
            qualify_clause = "fs.player_id IS NOT NULL OR it.player_id IS NOT NULL"
            import_season_clause = " AND ied.season_id = ANY(:season_ids)" if season_ids else ""
            import_cte = f"""
            , import_totals AS (
                SELECT ied.player_id,
                    COALESCE(SUM(ied.matches), 0) AS games,
                    COALESCE(SUM(ied.catches), 0) AS total_catches,
                    COALESCE(SUM(ied.catches_wk), 0) AS total_catches_wk,
                    COALESCE(SUM(ied.run_outs), 0) AS total_run_outs,
                    COALESCE(SUM(ied.stumpings), 0) AS total_stumpings
                FROM import_effective_deltas ied
                WHERE ied.organisation_id = :org_id AND {_IMPORT_GRADE_MATCH}{import_season_clause}
                GROUP BY ied.player_id
            )
            """
            import_join = "LEFT JOIN import_totals it ON it.player_id = p.id"
        mp_cte, mp_join, games_expr = _grade_matches_played(
            by_name=True, season_clause=season_clause, finals_clause=finals_clause,
            scope_clause=scope_clause, captain_only=captain_only, finals_only=finals_only,
            own_games="COUNT(DISTINCT fs.game_id) FILTER (WHERE NOT fs.sub_only)")
        base = f"""
            WITH fielding_qualifying AS (
                SELECT fs.player_id, fs.game_id, fs.catches, fs.catches_wk, fs.run_outs, fs.stumpings, fs.sub_only
                FROM v_effective_fielding_stats fs
                JOIN v_effective_games g ON g.id = fs.game_id
                JOIN grades gr ON gr.id = g.grade_id{captain_join}
                WHERE {_GRADE_MATCH}{season_clause}{finals_clause}{scope_clause}
            ){import_cte}{mp_cte}
            SELECT * FROM (
                SELECT
                    p.id AS player_id,
                    COALESCE(p.display_name_override, p.name) AS name,
                    {games_expr} + COALESCE(MAX(it.games), 0) AS games,
                    COALESCE(SUM(fs.catches), 0) + COALESCE(MAX(it.total_catches), 0) AS total_catches,
                    COALESCE(SUM(fs.catches_wk), 0) + COALESCE(MAX(it.total_catches_wk), 0) AS total_catches_wk,
                    COALESCE(SUM(fs.catches - fs.catches_wk), 0) + COALESCE(MAX(it.total_catches), 0) - COALESCE(MAX(it.total_catches_wk), 0) AS total_catches_non_wk,
                    COALESCE(SUM(fs.run_outs), 0) + COALESCE(MAX(it.total_run_outs), 0) AS total_run_outs,
                    COALESCE(SUM(fs.stumpings), 0) + COALESCE(MAX(it.total_stumpings), 0) AS total_stumpings,
                    COALESCE(SUM(fs.catches + fs.run_outs + fs.stumpings), 0)
                        + COALESCE(MAX(it.total_catches), 0) + COALESCE(MAX(it.total_run_outs), 0) + COALESCE(MAX(it.total_stumpings), 0) AS total_dismissals
                FROM players p
                LEFT JOIN fielding_qualifying fs ON fs.player_id = p.id
                {mp_join}
                {import_join}
                WHERE p.organisation_id = :org_id{gender_clause}{overseas_clause}
                  AND ({qualify_clause})
                GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ) t
            ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit
        """
        result = await session.execute(text(base), params)
        return [dict(r) for r in result.mappings()]

    if finals_only:
        # When finals_only=True with no grade filter, switch to per-game query
        season_clause = " AND s.id = ANY(:season_ids)" if season_ids else ""
        base = f"""
            SELECT
                p.id AS player_id,
                COALESCE(p.display_name_override, p.name) AS name,
                COUNT(DISTINCT fs.game_id) FILTER (WHERE NOT fs.sub_only) AS games,
                COALESCE(SUM(fs.catches), 0) AS total_catches,
                COALESCE(SUM(fs.catches_wk), 0) AS total_catches_wk,
                COALESCE(SUM(fs.catches - fs.catches_wk), 0) AS total_catches_non_wk,
                COALESCE(SUM(fs.run_outs), 0) AS total_run_outs,
                COALESCE(SUM(fs.stumpings), 0) AS total_stumpings,
                COALESCE(SUM(fs.catches + fs.run_outs + fs.stumpings), 0) AS total_dismissals
            FROM v_effective_fielding_stats fs
            JOIN v_effective_games g ON g.id = fs.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id{captain_join}
            -- Scope the PLAYER as well as the season. A fixture between two
            -- synced clubs is a single `games` row carrying BOTH clubs' fielding
            -- rows, so scoping the game alone puts the opposition on our board.
            JOIN players p ON p.id = fs.player_id AND p.organisation_id = CAST(:org_id AS UUID)
            WHERE {_OURS_GAMES}
              AND g.is_final = TRUE{season_clause}{scope_clause}{gender_clause}{overseas_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit
        """
        result = await session.execute(text(base), params)
        return [dict(r) for r in result.mappings()]

    elif captain_only:
        season_clause = " AND s.id = ANY(:season_ids)" if season_ids else ""
        base = f"""
            SELECT
                p.id AS player_id,
                COALESCE(p.display_name_override, p.name) AS name,
                COUNT(DISTINCT fs.game_id) FILTER (WHERE NOT fs.sub_only) AS games,
                COALESCE(SUM(fs.catches), 0) AS total_catches,
                COALESCE(SUM(fs.catches_wk), 0) AS total_catches_wk,
                COALESCE(SUM(fs.catches - fs.catches_wk), 0) AS total_catches_non_wk,
                COALESCE(SUM(fs.run_outs), 0) AS total_run_outs,
                COALESCE(SUM(fs.stumpings), 0) AS total_stumpings,
                COALESCE(SUM(fs.catches + fs.run_outs + fs.stumpings), 0) AS total_dismissals
            FROM v_effective_fielding_stats fs
            JOIN v_effective_games g ON g.id = fs.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            JOIN v_game_roles gap ON gap.game_id = fs.game_id AND gap.player_id = fs.player_id AND gap.is_captain = TRUE
            -- Player-scoped for the same reason as the finals branch above.
            JOIN players p ON p.id = fs.player_id AND p.organisation_id = CAST(:org_id AS UUID)
            WHERE {_OURS_GAMES}{season_clause}{scope_clause}{gender_clause}{overseas_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit
        """
        result = await session.execute(text(base), params)
        return [dict(r) for r in result.mappings()]

    if _scoped(scope):
        # See get_batting_leaderboard_extended's equivalent branch: the plain
        # board reads grade-blind season aggregates, so a category filter has to
        # be answered from per-game rows plus the aggregate-only residuals.
        season_clause = " AND g.season_id = ANY(:season_ids)" if season_ids else ""
        params["club_player_ids"] = await _club_player_ids(session, org_id)
        residual_cte = _residual_totals_cte(scope, season_ids, params)
        matches_cte = _matches_played_cte(season_clause, scope_clause)
        base = f"""
            WITH {residual_cte}, qualifying AS (
                SELECT fs.player_id, fs.game_id, fs.catches, fs.catches_wk, fs.run_outs, fs.stumpings, fs.sub_only
                FROM v_effective_fielding_stats fs
                JOIN v_effective_games g ON g.id = fs.game_id
                JOIN seasons s ON s.id = g.season_id
                WHERE {_OURS_GAMES}{season_clause}{scope_clause}
            ), {matches_cte}
            SELECT * FROM (
                SELECT
                    p.id AS player_id,
                    COALESCE(p.display_name_override, p.name) AS name,
                    -- Matches PLAYED, not matches fielded in: see _matches_played_cte.
                    COALESCE(MAX(mp.games), 0) + COALESCE(MAX(rt.games), 0) AS games,
                    COALESCE(SUM(q.catches), 0) + COALESCE(MAX(rt.total_catches), 0) AS total_catches,
                    COALESCE(SUM(q.catches_wk), 0) + COALESCE(MAX(rt.total_catches_wk), 0) AS total_catches_wk,
                    COALESCE(SUM(q.catches - q.catches_wk), 0) + COALESCE(MAX(rt.total_catches_non_wk), 0) AS total_catches_non_wk,
                    COALESCE(SUM(q.run_outs), 0) + COALESCE(MAX(rt.total_run_outs), 0) AS total_run_outs,
                    COALESCE(SUM(q.stumpings), 0) + COALESCE(MAX(rt.total_stumpings), 0) AS total_stumpings,
                    COALESCE(SUM(q.catches + q.run_outs + q.stumpings), 0)
                        + COALESCE(MAX(rt.total_catches), 0) + COALESCE(MAX(rt.total_run_outs), 0)
                        + COALESCE(MAX(rt.total_stumpings), 0) AS total_dismissals
                FROM players p
                LEFT JOIN qualifying q ON q.player_id = p.id
                LEFT JOIN matches_played mp ON mp.player_id = p.id
                LEFT JOIN residual_totals rt ON rt.player_id = p.id
                WHERE p.organisation_id = :org_id{gender_clause}{overseas_clause}
                  AND (q.player_id IS NOT NULL OR rt.player_id IS NOT NULL)
                GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ) t
            ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit
        """
        result = await session.execute(text(base), params)
        return [dict(r) for r in result.mappings()]

    base = """
        SELECT
            p.id AS player_id,
            COALESCE(p.display_name_override, p.name) AS name,
            SUM(pss.matches) AS games,
            SUM(pss.catches) AS total_catches,
            SUM(pss.catches_wk) AS total_catches_wk,
            SUM(pss.catches_non_wk) AS total_catches_non_wk,
            SUM(pss.run_outs) AS total_run_outs,
            SUM(pss.stumpings) AS total_stumpings,
            SUM(pss.catches + pss.run_outs + pss.stumpings) AS total_dismissals
        FROM v_effective_player_season_stats pss
        JOIN players p ON p.id = pss.player_id
        -- No seasons join: career-level (NULL-season) import / manual-career rows
        -- (the "Prior Seasons & Adjustments" bucket) belong in the all-seasons
        -- total. A specific-season filter below still excludes them (a NULL
        -- season never matches the season filter). Org scope is the player join.
        -- Narrowed to the club's own players as a bound array, so the planner
        -- narrows the season view up front. A bare join to `players` built the
        -- view for every club on the platform and kept the club's 1.5%.
        WHERE p.organisation_id = :org_id
          AND pss.player_id = ANY(CAST(:club_player_ids AS uuid[]))
    """
    if season_ids:
        base += " AND pss.season_id = ANY(:season_ids)"
    if gender:
        base += " AND p.gender = :gender"
    if overseas == "only":
        base += " AND p.is_overseas = TRUE"
    elif overseas == "exclude":
        base += " AND (p.is_overseas IS NULL OR p.is_overseas = FALSE)"
    base += f" GROUP BY p.id, COALESCE(p.display_name_override, p.name) ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit"

    params["club_player_ids"] = await _club_player_ids(session, org_id)
    result = await session.execute(text(base), params)
    return [dict(r) for r in result.mappings()]


async def get_player_batting_innings(
    session: AsyncSession,
    player_id: str,
    season_id: Optional[str] = None,
    grade_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    season_ids = await resolve_season_filter_no_org(session, season_id, include_shared=True)
    clauses = ["bi.player_id = :pid"]
    params: dict = {"pid": player_id}
    clauses.append(
        (await _club_game_clause(session, player_id, params))
        .removeprefix(" AND ").strip())
    if _scoped(scope):
        # Leading AND already; strip it, the clause list re-joins them.
        clauses.append(scope.clause("g.grade_id").removeprefix(" AND ").strip())
        scope.bind(params)
    if season_ids:
        clauses.append("s.id = ANY(:sids)")
        params["sids"] = season_ids
    if grade_id:
        clauses.append("gr.id = :gid")
        params["gid"] = grade_id
    where = " AND ".join(clauses)
    result = await session.execute(
        text(f"""
            SELECT
                bi.runs,
                bi.balls,
                bi.fours,
                bi.sixes,
                -- Derived from this innings' own runs and balls. Nothing
                -- writes batting_innings.strike_rate for a synced innings, so
                -- reading the column drew a dash on every row. See
                -- services/rate_coverage.py.
                {rc.innings_strike_rate_sql('bi')} AS strike_rate,
                bi.dismissal_type,
                bi.not_out,
                bi.batting_position,
                bi.innings_number,
                g.id::text AS game_id,
                {_SIDES},
                g.played_at::text,
                g.result,
                COALESCE(gr.display_name_override, gr.name) AS grade_name,
                s.name AS season_name,
                s.year AS season_year
            FROM v_effective_batting_innings bi
            JOIN v_effective_games g ON g.id = bi.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            WHERE {where}
              AND (bi.did_not_bat IS NOT TRUE)
            ORDER BY g.played_at DESC
        """),
        params,
    )
    return [dict(r) for r in result.mappings()]


async def get_player_bowling_spells(
    session: AsyncSession,
    player_id: str,
    season_id: Optional[str] = None,
    grade_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    season_ids = await resolve_season_filter_no_org(session, season_id, include_shared=True)
    clauses = ["bs.player_id = :pid"]
    params: dict = {"pid": player_id}
    clauses.append(
        (await _club_game_clause(session, player_id, params))
        .removeprefix(" AND ").strip())
    if _scoped(scope):
        # Leading AND already; strip it, the clause list re-joins them.
        clauses.append(scope.clause("g.grade_id").removeprefix(" AND ").strip())
        scope.bind(params)
    if season_ids:
        clauses.append("s.id = ANY(:sids)")
        params["sids"] = season_ids
    if grade_id:
        clauses.append("gr.id = :gid")
        params["gid"] = grade_id
    where = " AND ".join(clauses)
    result = await session.execute(
        text(f"""
            SELECT
                bs.overs,
                bs.maidens,
                bs.runs,
                bs.wickets,
                bs.wides,
                bs.no_balls,
                bs.economy,
                bs.innings_number,
                g.id::text AS game_id,
                {_SIDES},
                g.played_at::text,
                g.result,
                COALESCE(gr.display_name_override, gr.name) AS grade_name,
                s.name AS season_name,
                s.year AS season_year
            FROM v_effective_bowling_spells bs
            JOIN v_effective_games g ON g.id = bs.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            WHERE {where}
            ORDER BY g.played_at DESC
        """),
        params,
    )
    return [dict(r) for r in result.mappings()]


async def get_dismissal_breakdown(
    session: AsyncSession, player_id: str, scope: Optional[GradeScope] = None
) -> list[dict]:
    scope_clause = scope.clause("g.grade_id") if _scoped(scope) else ""
    params: dict = {"pid": player_id}
    scope_clause += await _club_game_clause(session, player_id, params)
    if _scoped(scope):
        scope.bind(params)
    result = await session.execute(
        text(f"""
            SELECT
                CASE
                    WHEN bi.not_out THEN 'not out'
                    WHEN bi.dismissal_type IS NULL THEN 'unknown'
                    WHEN bi.dismissal_type = 'b' OR bi.dismissal_type LIKE 'b %' THEN 'bowled'
                    WHEN (bi.dismissal_type = 'c' OR bi.dismissal_type LIKE 'c %')
                         AND bi.caught_behind IS TRUE THEN 'caught behind'
                    WHEN bi.dismissal_type = 'c' OR bi.dismissal_type LIKE 'c %' THEN 'caught'
                    WHEN bi.dismissal_type = 'lbw' OR bi.dismissal_type LIKE 'lbw %'
                         OR bi.dismissal_type = 'leg before wicket'
                         OR bi.dismissal_type LIKE 'leg before wicket%' THEN 'lbw'
                    WHEN bi.dismissal_type = 'st' OR bi.dismissal_type LIKE 'st %' THEN 'stumped'
                    WHEN bi.dismissal_type LIKE 'run out%' THEN 'run out'
                    WHEN bi.dismissal_type = 'hit wicket' OR bi.dismissal_type LIKE 'hit wicket%' THEN 'hit wicket'
                    WHEN bi.dismissal_type LIKE 'ret%' THEN 'retired'
                    ELSE bi.dismissal_type
                END AS dismissal_type,
                COUNT(*) AS count
            FROM v_effective_batting_innings bi
            JOIN v_effective_games g ON g.id = bi.game_id
            WHERE bi.player_id = :pid
              AND bi.runs IS NOT NULL
              AND (bi.did_not_bat IS NOT TRUE)
              {scope_clause}
            GROUP BY 1
            ORDER BY COUNT(*) DESC
        """),
        params,
    )
    return [dict(r) for r in result.mappings()]


async def get_bowling_dismissal_breakdown(
    session: AsyncSession, player_id: str, scope: Optional[GradeScope] = None
) -> list[dict]:
    """Breakdown of HOW this bowler dismisses batters (bowled/caught/lbw/etc).

    Counts bowler_wickets rows where bowler_id = player. caught-and-bowled is
    its own slice. Excludes non-credit dismissal types (run-outs etc.) — they
    aren't recorded in bowler_wickets in the first place.
    """
    scope_clause = scope.clause("g.grade_id") if _scoped(scope) else ""
    params: dict = {"pid": player_id}
    scope_clause += await _club_game_clause(session, player_id, params)
    if _scoped(scope):
        scope.bind(params)
    result = await session.execute(
        text(f"""
            SELECT
                CASE
                    WHEN bw.dismissal_type = 'caught' AND bw.caught_behind IS TRUE
                        THEN 'caught behind'
                    ELSE COALESCE(bw.dismissal_type, 'unknown')
                END AS dismissal_type,
                COUNT(*) AS count
            FROM v_effective_bowler_wickets bw
            JOIN v_effective_games g ON g.id = bw.game_id
            WHERE bw.bowler_id = :pid
              {scope_clause}
            GROUP BY 1
            ORDER BY COUNT(*) DESC
        """),
        params,
    )
    return [dict(r) for r in result.mappings()]


async def get_bowling_by_batter_position(
    session: AsyncSession, player_id: str, scope: Optional[GradeScope] = None
) -> list[dict]:
    """How many batters at each batting position (1-13) this bowler has dismissed.

    Returns one row per position with a wicket count. Positions with zero
    wickets are still returned so the chart shows the full spread. 12-13
    cover the rare cases of substitutes / forfeits where CA assigns a higher
    batting order than the standard 1-11.
    """
    scope_clause = scope.clause("g.grade_id") if _scoped(scope) else ""
    params: dict = {"pid": player_id}
    scope_clause += await _club_game_clause(session, player_id, params)
    if _scoped(scope):
        scope.bind(params)
    result = await session.execute(
        text(f"""
            WITH positions AS (
                SELECT generate_series(1, 13) AS batting_position
            )
            SELECT
                p.batting_position,
                COALESCE(COUNT(bw.id), 0) AS wickets
            FROM positions p
            LEFT JOIN v_effective_bowler_wickets bw
              ON bw.batter_position = p.batting_position
             AND bw.bowler_id = :pid
            LEFT JOIN v_effective_games g ON g.id = bw.game_id
            WHERE TRUE{scope_clause}
            GROUP BY p.batting_position
            ORDER BY p.batting_position
        """),
        params,
    )
    return [dict(r) for r in result.mappings()]


async def get_batting_by_position(
    session: AsyncSession, player_id: str, scope: Optional[GradeScope] = None
) -> list[dict]:
    scope_clause = scope.clause("g.grade_id") if _scoped(scope) else ""
    params: dict = {"pid": player_id}
    scope_clause += await _club_game_clause(session, player_id, params)
    if _scoped(scope):
        scope.bind(params)
    result = await session.execute(
        text(f"""
            SELECT
                bi.batting_position,
                COUNT(*) AS innings,
                SUM(bi.runs) AS runs,
                ROUND(
                    -- innings - not outs, the one formula. An innings whose
                    -- dismissal was never read (an uploaded card with the
                    -- column left blank) used to drop out of the denominator
                    -- here and stay in it on the career header, so a player
                    -- had two averages on one profile.
                    SUM(bi.runs)::numeric /
                    NULLIF(COUNT(*) FILTER (WHERE NOT bi.not_out), 0),
                    2
                ) AS average,
                MAX(bi.runs) AS high_score,
                -- Was AVG(bi.strike_rate): an average of per-innings rates,
                -- which weights a four-ball cameo the same as a hundred-ball
                -- innings — and over a column nothing writes, so it read blank
                -- on every row anyway. The rate is the covered runs over the
                -- covered balls, and rides with a coverage pair like every
                -- other rate in the app.
                {rc.strike_rate_sql('bi')} AS avg_strike_rate,
                {rc.batting_covered_count_sql('bi')} AS sr_counted,
                COUNT(*) AS sr_of
            FROM v_effective_batting_innings bi
            JOIN v_effective_games g ON g.id = bi.game_id
            WHERE bi.player_id = :pid
              AND bi.batting_position IS NOT NULL
              AND bi.runs IS NOT NULL
              AND (bi.did_not_bat IS NOT TRUE)
              {scope_clause}
            GROUP BY bi.batting_position
            ORDER BY bi.batting_position
        """),
        params,
    )
    return [_with_rate_coverage(dict(r)) for r in result.mappings()]


async def get_batting_by_grade(
    session: AsyncSession,
    player_id: str,
    org_id: Optional[str] = None,
    public_only: bool = False,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    # Public views drop grades a club has opted out of sharing; admin/internal
    # callers (public_only=False) still see every grade.
    public_clause = " AND gr.is_public IS NOT FALSE" if public_only else ""
    # Category is expressed against the joined grades row, but the FORMAT is
    # still per fixture: `g` is in scope here, and a grade that sometimes
    # plays two-day cricket must not make every innings in it two-day.
    scope_clause = scope.clause("gr.id", game_alias="g") if _scoped(scope) else ""
    params: dict = {"pid": player_id, "org_id": org_id}
    if _scoped(scope):
        scope.bind(params)
    result = await session.execute(
        text(f"""
            SELECT
                COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name)) AS grade_name,
                MAX(gr.category) AS category,
                COUNT(*) AS innings,
                SUM(bi.runs) AS runs,
                ROUND(
                    -- innings - not outs, the one formula. An innings whose
                    -- dismissal was never read (an uploaded card with the
                    -- column left blank) used to drop out of the denominator
                    -- here and stay in it on the career header, so a player
                    -- had two averages on one profile.
                    SUM(bi.runs)::numeric /
                    NULLIF(COUNT(*) FILTER (WHERE NOT bi.not_out), 0),
                    2
                ) AS average,
                MAX(bi.runs) AS high_score
            FROM v_effective_batting_innings bi
            JOIN v_effective_games g ON g.id = bi.game_id
            JOIN grades gr ON gr.id = g.grade_id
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
            WHERE bi.player_id = :pid
              AND bi.runs IS NOT NULL
              AND (bi.did_not_bat IS NOT TRUE)
              {public_clause}{scope_clause}
            GROUP BY COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name))
            ORDER BY SUM(bi.runs) DESC
        """),
        params,
    )
    return [dict(r) for r in result.mappings()]


async def _org_grade_display_orders(
    session: AsyncSession, org_id: Optional[str]
) -> dict[str, Optional[int]]:
    """``{folded grade name -> display_order}`` for the club's own reading
    order, set on Admin → Manage Grades.

    Keyed on the SAME folded name the per-grade queries in this module group
    by — the club's rename of a grade if it has one, else the canonical name of
    whatever merge group it belongs to. A guid-keyed lookup (what
    `social_rounds._grade_display_orders` does, where every row already carries
    the raw CA guid) can't be used here: these rows are already folded, and two
    guids can land on one name.

    `MIN` because the reorder endpoint stamps the position onto the canonical
    grade AND every alias merged into it, so a merge group's rows all carry the
    same number; MIN ignores a NULL left on an alias the club never ordered.
    """
    if not org_id:
        return {}
    res = await session.execute(
        text("""
            SELECT
                COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name)) AS grade_name,
                MIN(gr.display_order) AS display_order
            FROM grades gr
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
            WHERE s.organisation_id = CAST(:org_id AS UUID)
            GROUP BY 1
        """),
        {"org_id": org_id},
    )
    return {r["grade_name"]: r["display_order"] for r in res.mappings()}


async def _season_labels(session: AsyncSession, season_ids: list[str]) -> dict[str, dict]:
    """``{season_id -> {name, year}}`` for the seasons named, so a caller
    holding season ids can label them without a second round trip per row."""
    if not season_ids:
        return {}
    res = await session.execute(
        text("SELECT id, name, year FROM seasons WHERE id = ANY(CAST(:ids AS UUID[]))"),
        {"ids": [str(s) for s in season_ids]},
    )
    return {str(r["id"]): {"name": r["name"], "year": r["year"]} for r in res.mappings()}


async def _grid_clauses(session: AsyncSession, org_id, season_id, scope: Optional[GradeScope]) -> dict:
    """The scope, club and season clauses every by-grade grid read shares.

    Built once and handed to `_grid_inputs`, so the profile's grid
    (`get_player_team_breakdown`) and the boards' M column
    (`grid_matches_for_players`) filter on exactly the same predicates. The
    params dict is bound here, beside the clauses, so a clause never reaches a
    query whose parameter was bound somewhere else.
    """
    season_clause_gr = ""
    season_clause_pss = ""
    params: dict = {"org_id": org_id}
    scope_active = bool(scope and scope.active)
    game_scope_clause = ""
    grade_agg_clause = ""
    skipped_clause = ""
    uncounted_clause = None
    if scope_active:
        scope.bind(params)
        # The category half is expressed against the joined `grades` row while
        # the format is still read off each game's own match_format, so the
        # games alias has to be named explicitly.
        game_scope_clause = scope.clause("gr.id", game_alias="g")
        # The games of an in-scope grade that were a match type the club does
        # not count towards its senior tally. Empty when it leaves none out.
        if scope.skip_formats:
            uncounted_clause = scope.clause("gr.id", "aggregate")
            skipped_clause = uncounted_clause + scope.skipped_format_clause("g")
        grade_agg_clause = scope.clause("gr.id", "aggregate")
    # A game is this club's when it owns the fixture or is one of the two sides
    # — the same predicate `_club_game_clause` and `iq_trends._ours_clause` use,
    # so a shared fixture the other club synced first is still counted as ours.
    club_games_clause = ""
    if org_id:
        club_games_clause = (
            " AND (g.organisation_id = CAST(:org_id AS UUID)"
            " OR g.home_org_id = CAST(:org_id AS UUID)"
            " OR g.away_org_id = CAST(:org_id AS UUID))")
    season_ids = await resolve_season_filter(session, org_id, season_id, include_shared=True) if season_id else None
    if season_ids:
        season_clause_gr = " AND gr.season_id = ANY(:sids)"
        season_clause_pss = " AND pss.season_id = ANY(:sids)"
        params["sids"] = season_ids
    # Judged by the filter exactly as the profile header judges its career-level residuals
    # (`_career_residuals`): kept under the club default and any pick that includes senior
    # cricket, left out under Juniors, Women's or Masters, gone under a format, competition
    # or grade filter, and left out when a season is named.
    without_season_clause = (
        scope.clause("pss.grade_id", "aggregate", label_column="pss.grade_label") if scope_active else "")
    return {
        "params": params, "scope_active": scope_active, "without_season_clause": without_season_clause,
        "game_scope_clause": game_scope_clause, "skipped_clause": skipped_clause,
        # Named-not-played games come off CA's claim whatever match type they were.
        "uncounted_clause": game_scope_clause if uncounted_clause is None else uncounted_clause,
        "grade_agg_clause": grade_agg_clause,
        "club_games_clause": club_games_clause, "season_clause_gr": season_clause_gr,
        "season_clause_pss": season_clause_pss, "season_ids": season_ids,
    }


def _empty_grid_inputs() -> dict:
    return {"season_grade_games": {}, "exact": {}, "season_aggregate": {},
            "manual_by_season": {}, "mixed_seasons": set(), "without_season": 0,
            "uncounted": {}, "skipped": {}}


# The relations the grid reads, by default the effective views. A caller that has already
# copied the club's rows out (the Records request keeps `_club_bi` and friends for exactly this
# reason: a bound array of players straight against the per-innings views was measured turning a
# 0.8s board into 20s) passes its own names. Every copy is `SELECT *` of the same relation, so the
# columns are the same.
_GRID_RELS_DEFAULT = {
    "bi": "v_effective_batting_innings", "bs": "v_effective_bowling_spells",
    "fs": "v_effective_fielding_stats", "ga": "game_appearances",
    "games": "v_effective_games", "pss": "v_effective_player_season_stats",
}


def _grid_appearances(rels: dict) -> str:
    """Appearances of the players in `:pids`, by every way we know somebody was in a game."""
    return f"""
            WITH appearances AS (
                SELECT bi.player_id, bi.game_id FROM {rels['bi']} bi
                WHERE bi.player_id = ANY(CAST(:pids AS uuid[]))
                UNION
                SELECT bs.player_id, bs.game_id FROM {rels['bs']} bs
                WHERE bs.player_id = ANY(CAST(:pids AS uuid[]))
                UNION
                SELECT fs.player_id, fs.game_id FROM {rels['fs']} fs
                WHERE fs.player_id = ANY(CAST(:pids AS uuid[])) AND NOT fs.sub_only
                UNION
                SELECT ga.player_id, ga.game_id FROM {rels['ga']} ga
                WHERE ga.player_id = ANY(CAST(:pids AS uuid[]))
                  AND """ + _APPEARANCE_PLAYED + """
            )""" + _grid_shadow_cte("= ANY(CAST(:pids AS uuid[]))")


def _grid_shadow_cte(player_cond: str) -> str:
    """Games a player is named in that a card without them has displaced.

    A fixture between two sides of the same club is ONE synced game holding one side, and
    the club holds a card for each side. Only one card can link to the game, so the other
    side's players lose it from the views and their own side's card is left with no twin.
    `shadow` lists, per player, the hidden game, its grade and the card that hides it, only
    where that card does not contain the player. A card of the player's within a few days
    is then the same match (see `_GRID_SHADOW_JOIN`). Small: only displaced games.
    Needs the `appearances` CTE ahead of it.

    MATERIALIZED, and that is load-bearing. `shadow` is read once, from the correlated LATERAL in
    `_GRID_SHADOW_JOIN`, so Postgres 12+ folds a plain CTE into that subquery and runs the whole
    thing (a scan of `games`, joins to `manual_games` and `game_appearances`, an anti-join against
    `appearances`) once per appearance row: `loops=12307` in the plan, 4.5 s for 400 players on the
    perf database, 258 s for Shoalwater Bay's Records page. Materialised, it runs once.

    The grade and season joins that keep only the club's own seasons are inside the CTE for the same
    reason. Left in the LATERAL they were hash-joined on every one of those loops even when `shadow`
    was empty (a Records request runs with nested loops off, so there is no index probe to fall back
    on), and that cost grows with the size of `grades` and `seasons`. Same rows either way: the
    joins were inner."""
    return f""",
            shadow AS MATERIALIZED (
                SELECT DISTINCT gas.player_id, sh.id AS game_id, sh.grade_id,
                       sh.played_at::date AS d, sc.id AS card_id
                FROM games sh
                JOIN manual_games sc ON sc.superseded_by_game_id = sh.id AND sc.pair_prefers_import
                JOIN game_appearances gas ON gas.game_id = sh.id AND gas.player_id {player_cond}
                                         AND gas.is_reserve IS NOT TRUE
                JOIN grades sdg ON sdg.id = sh.grade_id
                JOIN seasons sds ON sds.id = sdg.season_id
                                AND sds.organisation_id = CAST(:org_id AS UUID)
                WHERE NOT EXISTS (SELECT 1 FROM appearances a2
                                  WHERE a2.player_id = gas.player_id AND a2.game_id = sc.id)
            ),
            shadow_pick AS MATERIALIZED (
                SELECT DISTINCT ON (ap2.player_id, mg2.id) ap2.player_id, mg2.id AS game_id, sd.grade_id
                FROM appearances ap2
                JOIN manual_games mg2 ON mg2.id = ap2.game_id
                JOIN shadow sd ON sd.player_id = ap2.player_id AND sd.card_id <> mg2.id
                              AND ABS(sd.d - mg2.played_at::date) <= 3
                ORDER BY ap2.player_id, mg2.id, ABS(sd.d - mg2.played_at::date), sd.game_id
            )"""


# A club card that is the SHOWN copy of a linked pair stands in for the Cricket
# Australia game it is linked to, and CA's per-grade claim is filed under that
# game's grade. Filing the card under its own grade name (a renamed or
# age-group grade) put the same match in two cells and the totals added.
# Only a twin in one of THIS club's own seasons is followed.
_GRID_TWIN_JOINS = """
            LEFT JOIN manual_games pm_tw ON g.source = 'manual' AND pm_tw.id = g.id
            LEFT JOIN games sg_tw ON sg_tw.id = pm_tw.superseded_by_game_id
            LEFT JOIN grades tg_tw ON tg_tw.id = sg_tw.grade_id
            LEFT JOIN seasons ts_tw ON ts_tw.id = tg_tw.season_id
                                   AND ts_tw.organisation_id = CAST(:org_id AS UUID)"""
_GRID_GR_JOIN = (_GRID_TWIN_JOINS
                 + "\n            JOIN grades gr ON gr.id = CASE WHEN ts_tw.id IS NOT NULL"
                 " THEN tg_tw.id ELSE g.grade_id END")

# Where the player's own side of a same-club fixture has no link (its game is hidden behind
# the other side's card), the card is still that game: a card of theirs within three days of a
# game in `shadow` is filed under that game's grade, ahead of its own link. `shadow_pick` has
# already chosen, once per (player, card), the nearest such game (closest date, then game id),
# so this is a keyed join; it used to be a correlated LATERAL over `shadow`, run for every
# appearance row. Reads `ap` and `shadow_pick`, so only the queries built on the appearances CTE
# use it.
_GRID_SHADOW_JOIN = """
            LEFT JOIN shadow_pick sh_tw ON sh_tw.player_id = ap.player_id AND sh_tw.game_id = g.id"""
_GRID_GR_JOIN_AP = (_GRID_TWIN_JOINS + _GRID_SHADOW_JOIN
                    + "\n            JOIN grades gr ON gr.id = CASE WHEN sh_tw.grade_id IS NOT NULL"
                    " THEN sh_tw.grade_id WHEN ts_tw.id IS NOT NULL THEN tg_tw.id ELSE g.grade_id END")


# The canonical grade name: the club's merge, then its own display name.
_GRID_GRADE_NAME_JOINS = """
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
            ) gdn ON TRUE"""
_GRID_GRADE_NAME = "COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name))"


async def _grid_inputs(session: AsyncSession, player_ids: list, org_id, gc: dict,
                       rels: Optional[dict] = None) -> dict:
    """Everything the by-grade attribution reads, for several players at once.

    ``{player_id: {season_grade_games, exact, season_aggregate, manual_by_season,
    mixed_seasons}}``, every season already folded onto the club's own row for
    its (year, kind) and through any merge. One bounded array of ids
    (`= ANY(CAST(:pids AS uuid[]))`), so the views push the predicate down and a
    board asking for thirty players costs about what the profile's grid does for one.

    Moved out of `get_player_team_breakdown` unchanged in meaning: the profile
    passes one id, a leaderboard passes the rows it is about to return, and the
    two cannot disagree about how many matches a player has because there is
    one loader and one `_attribute_cells`.
    """
    rels = {**_GRID_RELS_DEFAULT, **(rels or {})}
    appearances = _grid_appearances(rels)
    params = {**gc["params"], "pids": [str(p) for p in player_ids]}
    club_games_clause = gc["club_games_clause"]
    season_clause_gr = gc["season_clause_gr"]
    season_clause_pss = gc["season_clause_pss"]
    game_scope_clause = gc["game_scope_clause"]
    grade_agg_clause = gc["grade_agg_clause"]
    season_ids = gc["season_ids"]
    out: dict = {str(p): _empty_grid_inputs() for p in player_ids}
    if not out:
        return out

    # Seasons are folded onto ONE row per (year, kind) before anything is counted
    # (see the note on `_SEASON_FOLD_CTE`). Alias first, then the club's own row
    # for the year, then back through any merge on that row: the same rule
    # `resolve_season_filter` applies to every season filter in the app.
    alias_rev = await load_reverse_alias_map(session, org_id) if org_id else {}
    amalgamate = await _club_amalgamates(session, org_id)
    all_seasons = await session.execute(
        text("SELECT id, year, name, organisation_id FROM seasons WHERE year IS NOT NULL"))
    year_by_season: dict[str, tuple] = {}
    season_by_year: dict[tuple, tuple] = {}
    for r in all_seasons.mappings():
        sid = str(r["id"])
        key = (r["year"], "" if amalgamate else season_kind(r["name"]))
        year_by_season[sid] = key
        if org_id and str(r["organisation_id"]) == str(org_id):
            # Deterministic pick, so the row a year folds onto is stable across requests.
            rank = (season_kind(r["name"]) != "", sid)
            if key not in season_by_year or rank < season_by_year[key][0]:
                season_by_year[key] = (rank, sid)

    def _canonical_season(raw) -> str:
        sid = alias_rev.get(str(raw), str(raw))
        key = year_by_season.get(sid)
        if key is not None:
            sid = season_by_year[key][1] if key in season_by_year else sid
        return alias_rev.get(sid, sid)

    # Per-(season, grade) per-game counts: the scorecards we hold.
    per_season_grade = await session.execute(
        text(f"""{appearances}
            SELECT
                ap.player_id,
                gr.season_id AS season_id,
                {_GRID_GRADE_NAME} AS grade_name,
                COUNT(DISTINCT ap.game_id) AS games
            FROM appearances ap
            JOIN {rels['games']} g  ON g.id = ap.game_id{_GRID_GR_JOIN_AP}{_GRID_GRADE_NAME_JOINS}
            WHERE TRUE {club_games_clause}{season_clause_gr}{game_scope_clause}
            GROUP BY ap.player_id, gr.season_id, {_GRID_GRADE_NAME}
        """),
        params,
    )
    for r in per_season_grade.mappings():
        by_grade = out[str(r["player_id"])]["season_grade_games"].setdefault(
            _canonical_season(r["season_id"]), {})
        gn = r["grade_name"]
        by_grade[gn] = by_grade.get(gn, 0) + int(r["games"] or 0)

    # Per-season CA aggregate match counts (for the heuristic fallback).
    season_totals = await session.execute(
        text(f"""
            SELECT pss.player_id, pss.season_id, COALESCE(pss.matches, 0) AS matches
            FROM {rels['pss']} pss
            WHERE pss.player_id = ANY(CAST(:pids AS uuid[]))
              -- A correction the club typed against a specific grade is applied
              -- to that cell below; leaving it in here too would count it twice
              -- on the gap heuristic. A grade-less one has no cell to go to and
              -- still belongs to the season as a whole.
              AND NOT (pss.source = 'manual_aggregate' AND pss.grade_id IS NOT NULL)
              {season_clause_pss}
        """),
        params,
    )
    for r in season_totals.mappings():
        # A NULL season (an import's career-level adjustment) belongs to no season cell: it is
        # counted below as `without_season`, and reaching the season lookup as the string 'None'
        # made Postgres refuse it as a UUID and 500 the whole Team tab.
        if r["season_id"] is None:
            continue
        agg = out[str(r["player_id"])]["season_aggregate"]
        sid = _canonical_season(r["season_id"])
        agg[sid] = agg.get(sid, 0) + int(r["matches"] or 0)

    if not season_ids:
        ws = await session.execute(
            text(f"""
                SELECT pss.player_id, COALESCE(SUM(pss.matches), 0) AS matches
                  FROM {rels['pss']} pss
                 WHERE pss.player_id = ANY(CAST(:pids AS uuid[])) AND pss.season_id IS NULL
                   AND pss.source = ANY(:resid_sources)
                   {gc["without_season_clause"]}
                 GROUP BY pss.player_id
            """),
            {**params, "resid_sources": list(_RESIDUAL_SOURCES)},
        )
        for r in ws.mappings():
            out[str(r["player_id"])]["without_season"] = int(r["matches"] or 0)

    # WHICH SEASONS THE FILTER ACTUALLY NARROWED. CA's per-season total covers
    # every grade, so under a filter it counts matches the filter has just
    # excluded, and the gap heuristic would hand that difference to an in-scope
    # grade. A season in which EVERY match the player played is inside the filter
    # is described exactly by the total, so the heuristic is gated per season,
    # not switched off: it runs where the filter excluded nothing and is skipped
    # where it did.
    if gc["scope_active"]:
        unscoped = await session.execute(
            text(f"""{appearances}
                SELECT ap.player_id, gr.season_id AS season_id, COUNT(DISTINCT ap.game_id) AS games
                FROM appearances ap
                JOIN {rels['games']} g  ON g.id = ap.game_id{_GRID_GR_JOIN_AP}
                WHERE TRUE {club_games_clause}{season_clause_gr}
                GROUP BY ap.player_id, gr.season_id
            """),
            params,
        )
        all_by_season: dict = {}
        for r in unscoped.mappings():
            per = all_by_season.setdefault(str(r["player_id"]), {})
            sid = _canonical_season(r["season_id"])
            per[sid] = per.get(sid, 0) + int(r["games"] or 0)
        for pid, per in all_by_season.items():
            held = out[pid]["season_grade_games"]
            for sid, total in per.items():
                if total > sum(held.get(sid, {}).values()):
                    out[pid]["mixed_seasons"].add(sid)

    # Exact per-(season,grade) aggregate from CA (when synced). Source of truth.
    # ALWAYS COUNTED, even for a club that has also imported its CricketStatz
    # history: it covers Cricket Australia's own matches and nothing else, and
    # a CricketStatz match that is the same match is paired away before its
    # scorecard reaches the `held` side of this grid.
    per_grade_agg = await session.execute(
        text(f"""
            SELECT
                psgs.player_id,
                psgs.season_id,
                {_GRID_GRADE_NAME} AS grade_name,
                COALESCE(psgs.matches, 0) AS matches
            FROM player_season_grade_stats psgs
            JOIN grades gr ON gr.id = psgs.grade_id
            JOIN seasons sc ON sc.id = gr.season_id
                           AND sc.organisation_id = CAST(:org_id AS UUID){_GRID_GRADE_NAME_JOINS}
            WHERE psgs.player_id = ANY(CAST(:pids AS uuid[]))
              {(" AND psgs.season_id = ANY(:sids)") if season_ids else ""}
              {grade_agg_clause}
        """),
        params,
    )
    # Roll up per-(season, canonical-grade-name): sum because merged grades
    # could resolve to the same canonical name within a season.
    for r in per_grade_agg.mappings():
        by_grade = out[str(r["player_id"])]["exact"].setdefault(_canonical_season(r["season_id"]), {})
        gn = r["grade_name"]
        by_grade[gn] = by_grade.get(gn, 0) + int(r["matches"] or 0)

    # NAMED, NOT PLAYED: games the player was only named in and that do not count, per season and
    # grade. Two kinds: a RESERVE (`game_appearances.is_reserve`: a 12th man or substitute fielder,
    # no row of their own) and a CALLED-OFF fixture (status ABANDONED or CANCELLED, no row of their
    # own, which `v_effective_player_season_stats` already takes off CA's season total). CA's
    # per-grade claim counts some of both, so `_attribute_cells` takes them back off it, but only
    # as far as the claim runs past the games we can show were played. Without the called-off half
    # the grid put a washed-out round straight back (Leederville: the season table read 7, the
    # grid 8 with a D Grade cell of 1 and no scorecard held, and the header was raised to the grid).
    # One bound array of players and one read of the per-innings views for them: never a per-row
    # probe, which was measured at 38s on 40,000 appearances.
    uncounted_rows = await session.execute(
        text(f"""
            WITH rows AS (
                SELECT bi.player_id, bi.game_id FROM {rels['bi']} bi
                 WHERE bi.player_id = ANY(CAST(:pids AS uuid[]))
                UNION SELECT bs.player_id, bs.game_id FROM {rels['bs']} bs
                 WHERE bs.player_id = ANY(CAST(:pids AS uuid[]))
                UNION SELECT fs.player_id, fs.game_id FROM {rels['fs']} fs
                 WHERE fs.player_id = ANY(CAST(:pids AS uuid[])) AND NOT fs.sub_only
            )
            SELECT ga.player_id, gr.season_id AS season_id,
                   {_GRID_GRADE_NAME} AS grade_name,
                   COUNT(DISTINCT ga.game_id) AS games
            FROM {rels['ga']} ga
            LEFT JOIN rows ON rows.player_id = ga.player_id AND rows.game_id = ga.game_id
            JOIN {rels['games']} g ON g.id = ga.game_id{_GRID_GR_JOIN}{_GRID_GRADE_NAME_JOINS}
            WHERE ga.player_id = ANY(CAST(:pids AS uuid[]))
              AND rows.game_id IS NULL
              AND (ga.is_reserve IS TRUE OR {called_off_sql('g')})
              {club_games_clause}{season_clause_gr}{gc["uncounted_clause"]}
            GROUP BY ga.player_id, gr.season_id, {_GRID_GRADE_NAME}
        """),
        params,
    )
    for r in uncounted_rows.mappings():
        per = out[str(r["player_id"])]["uncounted"].setdefault(_canonical_season(r["season_id"]), {})
        gn = r["grade_name"]
        per[gn] = per.get(gn, 0) + int(r["games"] or 0)

    # LEFT OUT OF THE SENIOR TALLY: matches of an in-scope grade played in a match type the club does
    # not count (services/senior_tally.py). CA's per-grade claim counts them, so they come off it.
    if gc.get("skipped_clause"):
        skipped_rows = await session.execute(
            text(f"""{appearances}
                SELECT ap.player_id, gr.season_id AS season_id, {_GRID_GRADE_NAME} AS grade_name,
                       COUNT(DISTINCT ap.game_id) AS games
                FROM appearances ap
                JOIN {rels['games']} g ON g.id = ap.game_id{_GRID_GR_JOIN_AP}{_GRID_GRADE_NAME_JOINS}
                WHERE TRUE {club_games_clause}{season_clause_gr}{gc["skipped_clause"]}
                GROUP BY ap.player_id, gr.season_id, {_GRID_GRADE_NAME}
            """),
            params,
        )
        for r in skipped_rows.mappings():
            per = out[str(r["player_id"])]["skipped"].setdefault(_canonical_season(r["season_id"]), {})
            per[r["grade_name"]] = per.get(r["grade_name"], 0) + int(r["games"] or 0)

    # The club's own corrections, entered against one season and one grade
    # (Manual Entries -> Adjustments). Additive, so a -1 takes a match off the
    # cell — CA counts a player as having played the moment they are named on
    # the team sheet, so a club correcting for a match nobody actually played
    # has nowhere else to say so.
    manual_grade_adj = await session.execute(
        text(f"""
            SELECT
                pss.player_id,
                pss.season_id,
                {_GRID_GRADE_NAME} AS grade_name,
                SUM(COALESCE(pss.matches, 0)) AS matches
            FROM {rels['pss']} pss
            JOIN grades gr ON gr.id = pss.grade_id
            JOIN seasons sc ON sc.id = gr.season_id
                           AND sc.organisation_id = CAST(:org_id AS UUID){_GRID_GRADE_NAME_JOINS}
            WHERE pss.player_id = ANY(CAST(:pids AS uuid[]))
              AND pss.source = 'manual_aggregate'
              {season_clause_pss}
              {grade_agg_clause}
            GROUP BY pss.player_id, pss.season_id, {_GRID_GRADE_NAME}
        """),
        params,
    )
    manual_cells: dict = {}  # (player, season_id, grade_name) -> matches delta
    for r in manual_grade_adj.mappings():
        key = (str(r["player_id"]), _canonical_season(r["season_id"]), r["grade_name"])
        manual_cells[key] = manual_cells.get(key, 0) + int(r["matches"] or 0)
    for (pid, msid, mgn), mval in manual_cells.items():
        out[pid]["manual_by_season"].setdefault(msid, {})[mgn] = mval
    return out


def _attribute_cells(gi: dict) -> tuple:
    """Attribution, once per (season, grade): ``(cells, cell_unknown, season_unattributed, seasons_left)``.

    `gi` is one player's entry from `_grid_inputs`. Doing it per season rather
    than per whole career is what makes a mixed history add up: a player with
    CA's exact per-grade rows for one season and scorecards only for another
    used to have the two compared against each other career-wide, so the second
    season's matches were swallowed by the first season's aggregate rather than
    added to it.
    """
    season_grade_games = gi["season_grade_games"]
    exact_per_season_grade = gi["exact"]
    season_aggregate = gi["season_aggregate"]
    manual_by_season = gi["manual_by_season"]
    mixed_seasons = gi["mixed_seasons"]

    cells: dict = {}              # season_id -> {grade_name: matches}
    cell_unknown: dict = {}       # (season_id, grade_name) -> matches with no scorecard
    season_unattributed: dict = {}  # season_id -> matches we can't place in a grade
    seasons_left_to_scorecards = 0  # gap skipped: the filter excluded matches

    for sid in (set(season_grade_games) | set(exact_per_season_grade)
                | set(season_aggregate) | set(manual_by_season)):
        scorecards = season_grade_games.get(sid, {})
        exact = exact_per_season_grade.get(sid)
        row_cells: dict = {}
        if exact:
            # CA's own per-grade count is the source of truth, but never below
            # the number of scorecards we actually hold for that grade.
            uncounted = gi.get("uncounted", {}).get(sid, {})
            skipped = gi.get("skipped", {}).get(sid, {})
            for gn in set(scorecards) | set(exact):
                held = scorecards.get(gn, 0)
                claimed = max(exact.get(gn, 0) - skipped.get(gn, 0), 0)
                # CA counts a 12th man, and a washed-out fixture, about as often as it leaves one
                # out. Whatever its claim runs past the games we can show were played, up to the
                # games that do not count, is one of them: take it off, never below what we hold.
                r = uncounted.get(gn, 0)
                if r:
                    claimed -= min(r, max(claimed - held, 0))
                if max(held, claimed) > 0:
                    row_cells[gn] = max(held, claimed)
                if claimed > held:
                    cell_unknown[(sid, gn)] = claimed - held
            # A season CA has broken down by grade is taken at its word: if its
            # per-grade rows come to less than its own season total, the
            # shortfall is left alone rather than guessed at, since the grade
            # breakdown is the more specific of the two answers.
        else:
            # No per-grade aggregate for this season yet: count the scorecards
            # and hand any shortfall against CA's season total to the one grade
            # it can only have come from.
            row_cells = {gn: ct for gn, ct in scorecards.items() if ct > 0}
            gap = (season_aggregate.get(sid) or 0) - sum(scorecards.values())
            if gap > 0 and sid in mixed_seasons:
                # The total covers matches the filter excluded, so the gap is
                # not this filter's to place. The scorecards stand alone.
                seasons_left_to_scorecards += 1
            elif gap > 0:
                if len(row_cells) == 1:
                    gn = next(iter(row_cells))
                    row_cells[gn] += gap
                    cell_unknown[(sid, gn)] = cell_unknown.get((sid, gn), 0) + gap
                else:
                    season_unattributed[sid] = gap
        # The club's own correction lands last, on top of whatever CA and the
        # scorecards came to. Clamped at zero — a cell cannot hold fewer than no
        # matches — and a cell corrected away entirely stops being drawn.
        for gn, delta in manual_by_season.get(sid, {}).items():
            if not delta:
                continue
            have = row_cells.get(gn, 0)
            row_cells[gn] = max(have + delta, 0)
            if have + delta < 0 and season_unattributed.get(sid):
                # The grade holds fewer matches than the correction takes off (none, when CA only
                # gives the season as a total and no scorecard places a match in it). The rest comes
                # off the matches we could not place in a grade; clamping it away here lost a
                # downward correction altogether, so a player the club took from 100 matches to 98
                # still read 100 on the grid, the profile header and the milestones.
                season_unattributed[sid] = max(season_unattributed[sid] - (-(have + delta)), 0)
                if not season_unattributed[sid]:
                    season_unattributed.pop(sid)
            if row_cells[gn] == 0:
                row_cells.pop(gn)
                cell_unknown.pop((sid, gn), None)
            elif delta < 0:
                # Fewer matches than we hold scorecards for is no longer a gap.
                cell_unknown[(sid, gn)] = max(
                    cell_unknown.get((sid, gn), 0) + delta, 0)
        if row_cells or season_unattributed.get(sid):
            cells[sid] = row_cells
    return cells, cell_unknown, season_unattributed, seasons_left_to_scorecards


_GRID_CHUNK = 300
# A whole roster (the Players page, StatLab's player table, the IQ pickers) asks about hundreds
# of players on every visit, and the answer only changes when a sync lands. So a request for
# this many players or more is remembered for a couple of minutes, per club, season and scope.
# A small request (a leaderboard's 30 rows, one profile) is never cached and always fresh.
_GRID_CACHE_MIN_IDS = 100
_GRID_CACHE_TTL = 120.0
_GRID_CACHE_MAX_KEYS = 40
_GRID_CACHE: dict = {}


def forget_grid_cache(org_id=None) -> None:
    """Drop the remembered roster grid totals, for one club or all.

    The two-minute memory assumes the answer only changes when a sync lands. A
    write that changes a career in-process (an import's deltas rebuilt, then the
    milestones measured straight after) must forget it, or the second read is
    the first read again.
    """
    if org_id is None:
        _GRID_CACHE.clear()
        return
    for k in [k for k in _GRID_CACHE if k and k[0] == str(org_id)]:
        _GRID_CACHE.pop(k, None)


def _scope_cache_key(scope: Optional[GradeScope]) -> tuple:
    if scope is None:
        return ("none",)
    # The senior tally joins the key only where a club uses it, so every other
    # club's kept answers keep the key they were stored under.
    tally = ("tally_active", "skip_formats", "tally_format_ids", "tally_grade_ids",
             "tally_labels", "tally_names", "_base_excluded_ids")
    base = tuple(repr(getattr(scope, a, None)) for a in GradeScope.__slots__ if a not in tally)
    return base + (tuple(repr(getattr(scope, a)) for a in tally) if scope.tally_active else ())


async def grid_matches_for_players(
    session: AsyncSession,
    org_id: str,
    player_ids: list,
    season_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
    rels: Optional[dict] = None,
    chunk: Optional[int] = None,
) -> dict:
    """``{player_id: the by-grade grid's matches total}`` for several players.

    The number a profile's Analysis grid adds up to and its header is raised to
    (`raise_games_to_grid_total`), for the players a board is about to return, so
    the board's M column and the profile's MATCHES cannot disagree. Same loader
    and same attribution as `get_player_team_breakdown`.

    Done in chunks of `_GRID_CHUNK` ids (or `chunk`, for a caller that measured a better size), and for a
    roster-sized request remembered briefly (see `_GRID_CACHE_TTL`). Each chunk carries a fixed cost from
    the views it reads: the player cards read a whole club in one pass (Applecross, 1,671 players: 12 s in
    one chunk against 23 s in chunks of 300, same totals).
    """
    ids = list(dict.fromkeys(str(p) for p in (player_ids or [])))
    if not org_id or not ids:
        return {}
    cache = None
    key = None
    if len(ids) >= _GRID_CACHE_MIN_IDS:
        import time as _time
        now = _time.monotonic()
        key = (str(org_id), str(season_id or ""), _scope_cache_key(scope))
        for k in [k for k, (exp, _) in _GRID_CACHE.items() if exp < now]:
            _GRID_CACHE.pop(k, None)
        cache = _GRID_CACHE.get(key, (0, {}))[1]
    totals: dict = dict(cache) if cache else {}
    missing = [i for i in ids if i not in totals]
    if missing:
        gc = await _grid_clauses(session, org_id, season_id, scope)
        size = max(1, int(chunk or _GRID_CHUNK))
        for i in range(0, len(missing), size):
            inputs = await _grid_inputs(session, missing[i:i + size], org_id, gc, rels)
            for pid, gi in inputs.items():
                cells, _unknown, unattributed, _left = _attribute_cells(gi)
                totals[pid] = (sum(sum(c.values()) for c in cells.values()) + sum(unattributed.values())
                               + gi["without_season"])
        if key is not None:
            import time as _time
            if len(_GRID_CACHE) >= _GRID_CACHE_MAX_KEYS:
                _GRID_CACHE.pop(next(iter(_GRID_CACHE)), None)
            _GRID_CACHE[key] = (_time.monotonic() + _GRID_CACHE_TTL, dict(totals))
    return {i: totals[i] for i in ids if i in totals}


# A board asking for more rows than this is left on its own count: the grid loader's cost
# grows with the players asked about, and the views it reads are far heavier on a real club
# than a test database shows. The Players roster asks for 5,000, so it is covered; the grid
# is read in chunks and a roster-sized answer is cached for a couple of minutes.
BOARD_GRID_MAX_ROWS = 5000


async def raise_board_games_to_grid(
    session: AsyncSession,
    org_id: str,
    rows: list,
    season_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
    games_key: str = "games",
    max_rows: int = BOARD_GRID_MAX_ROWS,
    rels: Optional[dict] = None,
) -> list:
    """Raise each leaderboard row's games to the profile's grid total, never lower.

    A board's M column is the scorecards we hold (plus imports and the seasons we
    hold none for), while the profile's MATCHES is raised to the by-grade grid,
    which also counts the matches Cricket Australia's per-grade totals claim and
    we hold no scorecard for. Raise-only, like the profile: a board never reads
    lower than before, so a club whose figures already agree sees no change.
    Mutates and returns `rows`. A failure leaves the rows as they were.
    """
    ids = [str(r["player_id"]) for r in rows if r.get("player_id")]
    if not ids or len(ids) > max_rows:
        return rows
    totals = await grid_matches_for_players(session, org_id, ids, season_id, scope, rels)
    for r in rows:
        grid = totals.get(str(r.get("player_id")))
        if grid is not None and grid > _n(r.get(games_key)):
            r[games_key] = grid
    return rows


async def get_player_team_breakdown(
    session: AsyncSession,
    player_id: str,
    org_id: Optional[str] = None,
    season_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> dict:
    """Per-grade match breakdown for a single player.

    Returns ``{rows, season_rows, unattributed, total_aggregate_matches}``.
    Each ``rows`` entry is a canonical (merge-aware) grade with matches,
    seasons, won/lost/drawn, win_pct, a ``scorecard_matches`` count for the
    per-game source, and the club's own ``display_order`` for it (Manage
    Grades → Order; NULL for a grade the club has not placed).

    ``season_rows`` is the same figures laid out season by season — one entry
    per season with a ``grades`` map of {grade name: matches} — so a screen can
    draw seasons down one axis and grades across the other. **Both come from
    one per-(season, grade) attribution pass**, so the grid's column totals are
    the ``rows`` matches by construction and the two can never disagree on
    screen.

    ``player_season_stats.matches`` is the CA aggregate count and is the source
    of truth for "how many games did this player play". Per-game scorecard
    coverage can be incomplete, so we attribute any per-season gap to a grade
    when only one grade has per-game appearances that season (the unambiguous
    case). Truly ambiguous seasons accumulate into ``unattributed``.

    **Every read here is scoped to the club's OWN seasons and grades, and that
    is load-bearing.** CA issues one participant GUID per person across every
    club they turn out for, so a player's rows can sit under another club's
    grade — and both the scorecard counts and CA's own per-grade aggregate
    (`player_season_grade_stats`) joined `grades` with no organisation filter,
    so a second club's matches were added on top of this club's. Reported case:
    a player's 1st Grade read 66 where CA's own figure for the club is 61,
    with all 24 excess matches across the grid sitting on other clubs' season
    rows. Scoping both sides keeps `max(held, claimed)` self-healing — a shared
    fixture the other club synced first drops off the scorecard side but is
    still claimed by CA's per-grade row, so nothing is lost.

    **The grade-type, match-type and competition scope applies here too, and the
    three halves of it reach different parts of this function.** The filter bar
    sits above every tab, so a grid that ignored it showed a club the women's
    grades it had just filtered out of the Batting tab one click away.

    - The scorecard side is per-game, so it takes the whole scope.
    - CA's per-grade aggregate (`player_season_grade_stats`) and the club's own
      per-grade corrections carry a GRADE, so a category or competition filter
      is answerable against them — but a FORMAT is recorded per fixture, so it
      is not. `kind='aggregate'` emits `AND FALSE`, and under a match-type
      filter the grid becomes what we hold scorecards for and nothing else.
    - CA's per-SEASON total has no grade at all. For a season in which the
      filter excluded nothing it describes the player exactly and the gap
      heuristic runs as ever; for a season where it did, the total covers
      matches the filter removed and the heuristic is skipped for that season
      alone, or it would hand out-of-scope matches to an in-scope grade.
    """
    gc = await _grid_clauses(session, org_id, season_id, scope)
    params: dict = {**gc["params"], "pid": player_id}
    scope_active = gc["scope_active"]
    game_scope_clause = gc["game_scope_clause"]
    grade_agg_clause = gc["grade_agg_clause"]
    club_games_clause = gc["club_games_clause"]
    season_clause_gr = gc["season_clause_gr"]
    season_clause_pss = gc["season_clause_pss"]
    season_ids = gc["season_ids"]

    # Per-grade summary: roll up appearances to the canonical grade name.
    summary = await session.execute(
        text(f"""
            WITH appearances AS (
                SELECT bi.player_id, bi.game_id FROM v_effective_batting_innings bi
                WHERE bi.player_id = CAST(:pid AS UUID)
                UNION
                SELECT bs.player_id, bs.game_id FROM v_effective_bowling_spells bs
                WHERE bs.player_id = CAST(:pid AS UUID)
                UNION
                SELECT fs.player_id, fs.game_id FROM v_effective_fielding_stats fs
                WHERE fs.player_id = CAST(:pid AS UUID) AND NOT fs.sub_only
                UNION
                SELECT ga.player_id, ga.game_id FROM game_appearances ga
                WHERE ga.player_id = CAST(:pid AS UUID)
                  AND {_APPEARANCE_PLAYED}
            ){_grid_shadow_cte("= CAST(:pid AS UUID)")}
            SELECT
                COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name)) AS grade_name,
                COUNT(DISTINCT ap.game_id) AS matches,
                COUNT(DISTINCT gr.season_id) AS seasons,
                COUNT(*) FILTER (WHERE g.result = 'WIN')  AS won,
                COUNT(*) FILTER (WHERE g.result = 'LOSS') AS lost,
                COUNT(*) FILTER (WHERE g.result IN ('DRAW', 'TIE')) AS drawn
            FROM appearances ap
            JOIN v_effective_games g  ON g.id = ap.game_id{_GRID_GR_JOIN_AP}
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
            WHERE TRUE {club_games_clause}{season_clause_gr}{game_scope_clause}
            GROUP BY COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name))
            ORDER BY matches DESC, grade_name
        """),
        params,
    )
    rows: list[dict] = []
    rows_by_name: dict[str, dict] = {}
    for r in summary.mappings():
        d = dict(r)
        matches = int(d.get("matches") or 0)
        won = int(d.get("won") or 0)
        lost = int(d.get("lost") or 0)
        drawn = int(d.get("drawn") or 0)
        row = {
            "grade_name": d.get("grade_name"),
            "scorecard_matches": matches,
            "matches": matches,
            "seasons": int(d.get("seasons") or 0),
            "won": won,
            "lost": lost,
            "drawn": drawn,
            "win_pct": None,
            "attributed_unknown": 0,
        }
        rows.append(row)
        rows_by_name[row["grade_name"]] = row

    # The inputs and the attribution are shared with the leaderboards
    # (`grid_matches_for_players`), so a player's grid total and a board's M
    # column come from one loader and one rule. See `_grid_inputs`.
    gi = (await _grid_inputs(session, [player_id], org_id, gc)).get(str(player_id)) or _empty_grid_inputs()
    season_aggregate = gi["season_aggregate"]
    # Matches recorded against no season at all (an import's career-level adjustment, a
    # hand-typed career figure): no season cell, no grade, reported as unattributed.
    without_season = gi["without_season"]
    cells, cell_unknown, season_unattributed, seasons_left_to_scorecards = _attribute_cells(gi)

    # Fold the cells up into the per-grade rows.
    grade_totals: dict = {}
    grade_unknown: dict = {}
    grade_seasons: dict = {}
    for sid, row_cells in cells.items():
        for gn, val in row_cells.items():
            grade_totals[gn] = grade_totals.get(gn, 0) + val
            grade_seasons[gn] = grade_seasons.get(gn, 0) + 1
            grade_unknown[gn] = grade_unknown.get(gn, 0) + cell_unknown.get((sid, gn), 0)

    for grade_name, total in grade_totals.items():
        row = rows_by_name.get(grade_name)
        if row is None:
            # A grade CA counts matches in but we hold no scorecard for at all.
            row = {
                "grade_name": grade_name,
                "scorecard_matches": 0,
                "matches": 0,
                "seasons": 0,
                "won": 0,
                "lost": 0,
                "drawn": 0,
                "win_pct": None,
                "attributed_unknown": 0,
            }
            rows.append(row)
            rows_by_name[grade_name] = row
        row["matches"] = total
        row["attributed_unknown"] = grade_unknown.get(grade_name, 0)
        row["seasons"] = grade_seasons.get(grade_name, 0)

    # Season-less matches have no grade either, so they are reported the same way
    # ("recorded without a grade, not counted above") instead of vanishing.
    unattributed = sum(season_unattributed.values()) + without_season

    # The club's own reading order for its grades (Manage Grades → Order),
    # keyed on the same folded name every query above groups by, so a merged
    # grade carries one position rather than one per spelling.
    order_by_grade = await _org_grade_display_orders(session, org_id)
    for row in rows:
        row["display_order"] = order_by_grade.get(row["grade_name"])

    rows.sort(key=lambda r: (-(r.get("matches") or 0), r.get("grade_name") or ""))
    for row in rows:
        decided = row["won"] + row["lost"] + row["drawn"]
        row["win_pct"] = round(row["won"] / decided * 100, 1) if decided > 0 else None

    # Season rows, newest first. The total is the cells plus that season's own
    # unplaceable matches, so a row reads across to its own figures rather than
    # to a career number computed somewhere else.
    season_meta = await _season_labels(session, list(cells.keys()))
    season_rows = []
    for sid, row_cells in cells.items():
        meta = season_meta.get(sid) or {}
        unplaced = season_unattributed.get(sid, 0)
        season_rows.append({
            "season_id": sid,
            "season_name": meta.get("name"),
            "year": meta.get("year"),
            "grades": row_cells,
            "unattributed": unplaced,
            "matches": sum(row_cells.values()) + unplaced,
        })
    season_rows.sort(key=lambda r: ((r["year"] is None), -(r["year"] or 0), r["season_name"] or ""))

    total_aggregate = sum(season_aggregate.values()) + without_season
    return {
        "rows": rows,
        "season_rows": season_rows,
        # The seasons plus the club's season-less adjustments (an import's career-level
        # line), so the header, which carries those, is raised to a total that does too.
        "grid_matches": sum(s["matches"] for s in season_rows) + without_season,
        "unattributed": unattributed,
        "total_aggregate_matches": total_aggregate,
        # What the active filter could and could not reach, so the screen can
        # say why the asterisked matches have gone rather than leaving a
        # shorter grid to be read as data going missing. Presence-aware: a
        # request with no filter keeps the payload's exact shape.
        **({"scope": {
            "active": True,
            # A match type is recorded on a FIXTURE, so Cricket Australia's own
            # per-grade figures cannot answer it and drop out entirely.
            "aggregate_excluded": bool(scope.format_active),
            # Seasons whose CA total covers matches the filter excluded, so
            # the shortfall could not be placed and the scorecards stand alone.
            "seasons_left_to_scorecards": seasons_left_to_scorecards,
        }} if scope_active else {}),
    }


async def raise_games_to_grid_total(
    session: AsyncSession,
    player_id: str,
    org_id: str,
    season_id: Optional[str],
    scope: Optional[GradeScope],
    *careers: Optional[dict],
) -> int:
    """Lift a profile header's matches to the Analysis grid's total when that is higher.

    The header reads CA's season totals (or, under a scope, the scorecards we
    hold), while the Analysis grid reconciles per season AND grade with
    `max(held, claimed)`. A player CA undercounted by one game read 95 in the
    header and 96 in the grid, which is two answers to "how many games". The
    grid is the more specific of the two, so the header never reads below it.

    RAISE-ONLY ON PURPOSE. Where the grid is lower than the header (CA claims a
    shortfall the grid will not place) the header keeps its figure: lowering it
    would rewrite far more careers than this corrects. Returns the grid total.
    """
    breakdown = await get_player_team_breakdown(
        session, player_id, org_id, season_id, scope=scope)
    grid_total = _n(breakdown.get("grid_matches"))
    for career in careers:
        if career is not None and grid_total > _n(career.get("games")):
            career["games"] = grid_total
    return grid_total


async def raise_season_rows_to_grid(
    session: AsyncSession,
    player_id: str,
    org_id: str,
    scope: Optional[GradeScope],
    rows: list[dict],
) -> list[dict]:
    """Lift each season table row's matches to that season's figure on the Analysis grid.

    The header is raised to the grid's total (`raise_games_to_grid_total`), so a season table
    that stayed on CA's season totals could add up to less than the header beside it. Roy Marsh
    (Piara Waters) read 297 in the header and 295 down the table: in 2012/13 and 2015/16 CA's
    per-grade rows count a game we hold no scorecard for, and the season view's reserve rule
    (`LEAST(R, CA - N)`) took that game off CA's season total as if it were his 12th man game.
    The grid, working per grade, kept it. Raising each row to the grid's row for the same season
    makes the table add up to the header.

    Raise-only, for the same reason as the header. Matched on the grid's folded season id, which
    is the id the season table folds onto too; a row the grid has no season for (a prior-seasons
    lump, another club's year) is left as it was. Sets ``matches_from_grid`` on a raised row.
    """
    if not rows or not org_id:
        return rows
    breakdown = await get_player_team_breakdown(session, player_id, org_id, None, scope=scope)
    by_id = {str(s.get("season_id")): _n(s.get("matches"))
             for s in breakdown.get("season_rows") or [] if s.get("season_id")}
    by_name = {(s.get("year"), s.get("season_name")): _n(s.get("matches"))
               for s in breakdown.get("season_rows") or []}
    for row in rows:
        grid = by_id.get(str(row.get("season_id")))
        if grid is None:
            grid = by_name.get((row.get("year"), row.get("season_name")))
        if grid is not None and grid > _n(row.get("matches")):
            row["matches"] = grid
            row["matches_from_grid"] = True
    return rows


# ── Folding a real season back into one row ──────────────────────────────────
# A club's real-world season can be split across several `seasons` rows, and a
# player's rows can land on ANOTHER CLUB'S row entirely. A fixture between two
# synced clubs is a single `games` row, and its grade — and therefore its season
# — belongs to whichever club synced it first. So a Gosnells batter's innings in
# a Gosnells fixture that Willetton happened to sync first is filed under
# Willetton's "Summer 2025/26", and the season table draws it as a second,
# identically-named row beside the club's own. (Reported case: one player's
# 2022/23 drawn as three "2022/23" rows of 15, 2 and 1 matches.)
#
# So fold every season onto the VIEWING CLUB'S OWN row for that year, then
# through any active merge. This is the rule `resolve_season_filter` already
# applies to every season FILTER in the app — picking "2025/26" from the
# dropdown has always returned the whole year — so the table is catching up
# with the filter rather than inventing a second definition of a season.
#
# Nothing is dropped and no figure moves: the same rows are added up, under one
# heading instead of several. A season the club has no row of its own for (an
# unknown year, or a year it never played) folds to itself and still draws its
# own row, so a player's record can never go missing for want of a club season
# to file it under.
#
# "Per year" means per (year, kind): a club's "Winter 2026" and "Summer 2026/27"
# both carry year 2026 and are two seasons (services/season_kind.py), unless the
# club has switched on `organisations.amalgamate_seasons`, which makes the kind
# '' for every row and so restores one season per year.
_SEASON_FOLD_CTE = """
    fold_cfg AS (
        SELECT COALESCE(
            (SELECT amalgamate_seasons FROM organisations
              WHERE id = CAST(:fold_org AS UUID)), FALSE) AS amalgamate
    ),
    club_season_by_year AS (
        SELECT DISTINCT ON (x.year, x.kind) x.year, x.kind, x.id
        FROM (
            SELECT se.year, se.id,
                   """ + season_kind_sql("se.name") + """ AS real_kind,
                   CASE WHEN (SELECT amalgamate FROM fold_cfg) THEN ''
                        ELSE """ + season_kind_sql("se.name") + """ END AS kind
            FROM seasons se
            WHERE se.organisation_id = CAST(:fold_org AS UUID) AND se.year IS NOT NULL
        ) x
        -- Amalgamated, the summer row stands for the year (as the season list does).
        ORDER BY x.year, x.kind, (x.real_kind <> ''), x.id
    ),
    season_fold AS (
        SELECT
            s.id AS raw_id,
            COALESCE(sa2.canonical_season_id, base.id) AS fold_id
        FROM seasons s
        LEFT JOIN season_aliases sa
          ON sa.alias_season_id = s.id AND sa.undone_at IS NULL
        LEFT JOIN club_season_by_year cs ON cs.year = s.year
          AND cs.kind = CASE WHEN (SELECT amalgamate FROM fold_cfg) THEN ''
                             ELSE """ + season_kind_sql("s.name") + """ END
        CROSS JOIN LATERAL (
            SELECT COALESCE(cs.id, sa.canonical_season_id, s.id) AS id
        ) base
        LEFT JOIN season_aliases sa2
          ON sa2.alias_season_id = base.id AND sa2.undone_at IS NULL
    )
"""


# No player plays anywhere near this many games in one real season. Cricket
# Australia bundles a club's whole pre-migration history into its earliest season
# as cumulative career-to-date totals, so that one "season" shows 100+ matches for
# a player (Keith London: 256, David Cohen: 119). A season row above this cap is a
# historical bundle, not a season — it's folded into "Prior Seasons & Adjustments"
# rather than shown as a dated season.
_HISTORICAL_BUNDLE_MATCH_CAP = HISTORICAL_BUNDLE_MATCH_CAP


async def _season_by_season_scoped(
    session: AsyncSession, player_id: str, scope: GradeScope
) -> list[dict]:
    """Season-by-season built from scorecards, with out-of-scope grades left out.

    The ordinary path reads CA's season aggregates, which carry no grade at all,
    so the only way to answer "this season, but not the juniors" is to add the
    innings up ourselves. It exists so the per-season rows still reconcile with
    the scoped career header above them — a profile whose total says 1,400 runs
    over a table summing to 2,050 reads as a broken page, not as a filter.

    Season aliasing is applied first (`season_aliases`), so a club that merged
    Summer and Winter 25/26 gets the same single row it gets unfiltered.

    Season-keyed residual rows (a BetterImport season delta, a manual season
    adjustment — `_RESIDUAL_SOURCES`) are added per season on top of the
    per-game figures, exactly as `_career_residuals` adds them to the scoped
    career header. Without this a player whose only record for a season is an
    imported total has no row here at all, and the table stops reconciling
    with the header right above it (the reported 1970/71 case: header says
    338 runs, season table and every chart built from it say nothing).
    """
    params: dict = {
        "pid": player_id,
        "residual_sources": list(_RESIDUAL_SOURCES),
        "fold_org": await _player_org_id(session, player_id),
    }
    scope.bind(params)
    clause = (scope.clause("g.grade_id")
              + await _club_game_clause(session, player_id, params))
    resid_clause = scope.clause("pss.grade_id", "aggregate", label_column="pss.grade_label")
    held = _held_years_cte(
        "TRUE" + scope.held_clause("g.grade_id") + club_game_clause("g"),
        lambda a: f"{a}.player_id = CAST(:pid AS UUID)")
    params["club_org"] = await _player_org_id(session, player_id)
    fold = _SEASON_FOLD_CTE.rstrip() + ",\n"
    res = await session.execute(
        text(f"""
            WITH{fold}
            scoped_games AS (
                SELECT g.id AS game_id,
                       COALESCE(sf.fold_id, g.season_id) AS sid
                FROM v_effective_games g
                LEFT JOIN season_fold sf ON sf.raw_id = g.season_id
                WHERE g.season_id IS NOT NULL{clause}
            ),
            bat AS (
                SELECT sg.sid,
                    COUNT(*) AS batting_innings,
                    SUM(bi.runs) AS total_runs,
                    MAX(bi.runs) AS high_score,
                    SUM(bi.not_out::int) AS not_outs,
                    SUM(bi.balls) AS balls_faced,
                    SUM(CASE WHEN bi.runs >= 50 AND bi.runs < 100 THEN 1 ELSE 0 END) AS fifties,
                    SUM(CASE WHEN bi.runs >= 100 THEN 1 ELSE 0 END) AS hundreds,
                    SUM(CASE WHEN bi.runs = 0 AND NOT bi.not_out THEN 1 ELSE 0 END) AS ducks,
                    SUM(bi.fours) AS total_fours,
                    SUM(bi.sixes) AS total_sixes,
                    {rc.batting_rate_columns('bi')}
                FROM v_effective_batting_innings bi
                JOIN scoped_games sg ON sg.game_id = bi.game_id
                WHERE bi.player_id = CAST(:pid AS UUID)
                  AND NOT COALESCE(bi.did_not_bat, FALSE)
                  AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
                GROUP BY sg.sid
            ),
            bowl AS (
                SELECT sg.sid,
                    SUM(bs.wickets) AS total_wickets,
                    SUM(bs.runs) AS bowling_runs_conceded,
                    SUM(bs.overs) AS total_overs,
                    SUM(FLOOR(bs.overs) * 6 + ROUND((bs.overs - FLOOR(bs.overs)) * 10)) AS bowling_balls,
                    SUM(bs.maidens) AS total_maidens,
                    COUNT(*) AS spells,
                    {rc.bowling_rate_columns('bs')},
                    MAX(bs.wickets) AS best_bowling_wickets,
                    SUM(CASE WHEN bs.wickets >= 5 THEN 1 ELSE 0 END) AS five_fors,
                    (ARRAY_AGG(bs.wickets::text || '-' || bs.runs::text
                        ORDER BY bs.wickets DESC, bs.runs ASC))[1] AS best_bowling_figures
                FROM v_effective_bowling_spells bs
                JOIN scoped_games sg ON sg.game_id = bs.game_id
                WHERE bs.player_id = CAST(:pid AS UUID)
                GROUP BY sg.sid
            ),
            field AS (
                SELECT sg.sid,
                    SUM(fs.catches) AS total_catches,
                    SUM(fs.catches_wk) AS total_catches_wk,
                    SUM(GREATEST(fs.catches - fs.catches_wk, 0)) AS total_catches_non_wk,
                    SUM(fs.run_outs) AS total_run_outs,
                    SUM(fs.stumpings) AS total_stumpings
                FROM v_effective_fielding_stats fs
                JOIN scoped_games sg ON sg.game_id = fs.game_id
                WHERE fs.player_id = CAST(:pid AS UUID)
                GROUP BY sg.sid
            ),
            -- Matches is every game the player turned out in, whether or not he
            -- batted, bowled or took a catch. UNION (not UNION ALL) across the
            -- four sources so a game he did all four in still counts once. The
            -- roster branch drops a fixture CA says was called off, same rule
            -- as _scoped_games_played — see the comment there.
            played AS (
                SELECT sg.sid, COUNT(DISTINCT t.game_id) AS matches
                FROM (
                    SELECT game_id FROM v_effective_batting_innings WHERE player_id = CAST(:pid AS UUID)
                    UNION SELECT game_id FROM v_effective_bowling_spells WHERE player_id = CAST(:pid AS UUID)
                    UNION SELECT game_id FROM v_effective_fielding_stats WHERE player_id = CAST(:pid AS UUID) AND NOT sub_only
                    UNION SELECT ga.game_id FROM game_appearances ga
                          JOIN games ag ON ag.id = ga.game_id
                          WHERE ga.player_id = CAST(:pid AS UUID)
                            AND NOT {not_played_game_sql('ag')}
                            AND {_KEPT_GA}
                ) t
                JOIN scoped_games sg ON sg.game_id = t.game_id
                GROUP BY sg.sid
            ),
            -- Aggregate-only rows with no scorecards behind them (an imported
            -- season, a manual season adjustment). Filtered by grade_id where
            -- one is set; exclusion semantics keep the usual grade-less rows.
            {held}, resid AS (
                SELECT COALESCE(sf.fold_id, pss.season_id) AS sid,
                    SUM(pss.matches) AS matches,
                    SUM(pss.batting_innings) AS batting_innings,
                    SUM(pss.runs) AS total_runs,
                    MAX(pss.high_score) AS high_score,
                    SUM(pss.not_outs) AS not_outs,
                    SUM(pss.balls_faced) AS balls_faced,
                    SUM(pss.fifties) AS fifties,
                    SUM(pss.hundreds) AS hundreds,
                    SUM(pss.ducks) AS ducks,
                    SUM(pss.fours) AS total_fours,
                    SUM(pss.sixes) AS total_sixes,
                    SUM(pss.wickets) AS total_wickets,
                    SUM(pss.bowling_innings) AS bowling_innings,
                    SUM(pss.runs_conceded) AS bowling_runs_conceded,
                    SUM(pss.overs) AS total_overs,
                    SUM(pss.bowling_balls) AS bowling_balls,
                    SUM(pss.maidens) AS total_maidens,
                    MAX(pss.best_bowling_wickets) AS best_bowling_wickets,
                    (ARRAY_AGG(pss.best_bowling_figures
                        ORDER BY pss.best_bowling_wickets DESC NULLS LAST
                     ) FILTER (WHERE pss.best_bowling_figures IS NOT NULL))[1] AS best_bowling_figures,
                    SUM(pss.five_wicket_innings) AS five_fors,
                    SUM(pss.catches) AS total_catches,
                    SUM(pss.catches_wk) AS total_catches_wk,
                    SUM(pss.catches_non_wk) AS total_catches_non_wk,
                    SUM(pss.run_outs) AS total_run_outs,
                    SUM(pss.stumpings) AS total_stumpings
                FROM v_effective_player_season_stats pss
                LEFT JOIN season_fold sf ON sf.raw_id = pss.season_id
                WHERE pss.player_id = CAST(:pid AS UUID)
                  AND pss.season_id IS NOT NULL
                  AND ((pss.source = ANY(:residual_sources){resid_clause})
                       OR {_summary_only_seasons_clause(scope)})
                GROUP BY COALESCE(sf.fold_id, pss.season_id)
            )
            SELECT
                s.id AS season_id,
                s.name AS season_name,
                s.year,
                COALESCE(played.matches, 0) + COALESCE(resid.matches, 0) AS matches,
                COALESCE(bat.batting_innings, 0) + COALESCE(resid.batting_innings, 0) AS batting_innings,
                COALESCE(bat.total_runs, 0) + COALESCE(resid.total_runs, 0) AS total_runs,
                GREATEST(bat.high_score, resid.high_score) AS high_score,
                ROUND((COALESCE(bat.total_runs, 0) + COALESCE(resid.total_runs, 0))::numeric
                    / NULLIF((COALESCE(bat.batting_innings, 0) + COALESCE(resid.batting_innings, 0))
                             - (COALESCE(bat.not_outs, 0) + COALESCE(resid.not_outs, 0)), 0), 2) AS batting_average,
                -- Only the innings that carry a ball count. A residual has no
                -- innings behind it, so it adds runs above and no coverage here.
                CASE WHEN COALESCE(bat.covered_innings, 0) > 0
                     THEN ROUND(bat.covered_runs::numeric
                                / NULLIF(bat.covered_balls, 0) * 100, 2)
                     -- Nothing to re-derive from: an imported season with no
                     -- scorecards keeps its own figure rather than reading
                     -- blank, and says where it came from.
                     ELSE ROUND((COALESCE(bat.total_runs, 0) + COALESCE(resid.total_runs, 0))::numeric
                                / NULLIF(COALESCE(bat.balls_faced, 0)
                                         + COALESCE(resid.balls_faced, 0), 0) * 100, 2)
                END AS strike_rate,
                COALESCE(bat.covered_innings, 0) AS sr_counted,
                COALESCE(bat.batting_innings, 0) + COALESCE(resid.batting_innings, 0) AS sr_of,
                COALESCE(bat.fifties, 0) + COALESCE(resid.fifties, 0) AS fifties,
                COALESCE(bat.hundreds, 0) + COALESCE(resid.hundreds, 0) AS hundreds,
                COALESCE(bat.not_outs, 0) + COALESCE(resid.not_outs, 0) AS not_outs,
                COALESCE(bat.ducks, 0) + COALESCE(resid.ducks, 0) AS ducks,
                COALESCE(bat.total_fours, 0) + COALESCE(resid.total_fours, 0) AS total_fours,
                COALESCE(bat.total_sixes, 0) + COALESCE(resid.total_sixes, 0) AS total_sixes,
                COALESCE(bowl.total_wickets, 0) + COALESCE(resid.total_wickets, 0) AS total_wickets,
                COALESCE(bowl.bowling_runs_conceded, 0) + COALESCE(resid.bowling_runs_conceded, 0) AS bowling_runs_conceded,
                COALESCE(bowl.total_overs, 0) + COALESCE(resid.total_overs, 0) AS total_overs,
                ROUND((COALESCE(bowl.bowling_runs_conceded, 0) + COALESCE(resid.bowling_runs_conceded, 0))::numeric
                    / NULLIF(COALESCE(bowl.total_wickets, 0) + COALESCE(resid.total_wickets, 0), 0), 2) AS bowling_average,
                CASE WHEN COALESCE(bowl.covered_spells, 0) > 0
                     THEN ROUND(bowl.covered_conceded::numeric
                                / NULLIF(bowl.covered_bowl_balls, 0) * 6, 2)
                     ELSE ROUND((COALESCE(bowl.bowling_runs_conceded, 0)
                                 + COALESCE(resid.bowling_runs_conceded, 0))::numeric
                                / NULLIF(COALESCE(bowl.bowling_balls, 0)
                                         + COALESCE(resid.bowling_balls, 0), 0) * 6, 2)
                END AS economy,
                COALESCE(bowl.covered_spells, 0) AS econ_counted,
                COALESCE(bowl.spells, 0) + COALESCE(resid.bowling_innings, 0) AS econ_of,
                GREATEST(bowl.best_bowling_wickets, resid.best_bowling_wickets) AS best_bowling_wickets,
                -- The figures string follows whichever side holds the better
                -- wicket count; a residual's figures are the club's own book
                -- for this season, so they're safe at season scope.
                CASE WHEN resid.best_bowling_wickets IS NOT NULL
                          AND (bowl.best_bowling_wickets IS NULL
                               OR resid.best_bowling_wickets > bowl.best_bowling_wickets)
                          AND resid.best_bowling_figures IS NOT NULL
                     THEN resid.best_bowling_figures
                     ELSE bowl.best_bowling_figures END AS best_bowling_figures,
                COALESCE(bowl.five_fors, 0) + COALESCE(resid.five_fors, 0) AS five_fors,
                COALESCE(bowl.total_maidens, 0) + COALESCE(resid.total_maidens, 0) AS total_maidens,
                COALESCE(field.total_catches, 0) + COALESCE(resid.total_catches, 0) AS total_catches,
                COALESCE(field.total_catches_wk, 0) + COALESCE(resid.total_catches_wk, 0) AS total_catches_wk,
                COALESCE(field.total_catches_non_wk, 0) + COALESCE(resid.total_catches_non_wk, 0) AS total_catches_non_wk,
                COALESCE(field.total_run_outs, 0) + COALESCE(resid.total_run_outs, 0) AS total_run_outs,
                COALESCE(field.total_stumpings, 0) + COALESCE(resid.total_stumpings, 0) AS total_stumpings
            FROM seasons s
            LEFT JOIN played ON played.sid = s.id
            LEFT JOIN bat ON bat.sid = s.id
            LEFT JOIN bowl ON bowl.sid = s.id
            LEFT JOIN field ON field.sid = s.id
            LEFT JOIN resid ON resid.sid = s.id
            WHERE played.sid IS NOT NULL OR bat.sid IS NOT NULL
               OR bowl.sid IS NOT NULL OR field.sid IS NOT NULL
               OR resid.sid IS NOT NULL
            ORDER BY s.year DESC NULLS LAST, s.name
        """),
        params,
    )
    return [_with_rate_coverage(dict(r)) for r in res.mappings()]


def _with_rate_coverage(row: dict) -> dict:
    """The one rule lives in services/rate_coverage.py; this is the local name.

    Two copies of "what a coverage pair looks like" is how a leaderboard and a
    router start disagreeing about whether a figure is short.
    """
    return rc.with_coverage(row)


_BLANK_SEASON_ROW = {
    "matches": 0, "batting_innings": 0, "total_runs": 0, "high_score": None,
    "batting_average": None, "strike_rate": None, "sr_counted": 0, "sr_of": 0,
    "fifties": 0, "hundreds": 0, "not_outs": 0, "ducks": 0, "total_fours": 0,
    "total_sixes": 0, "total_wickets": 0, "bowling_runs_conceded": 0,
    "total_overs": 0, "bowling_average": None, "economy": None, "econ_counted": 0,
    "econ_of": 0, "best_bowling_wickets": None, "best_bowling_figures": None,
    "five_fors": 0, "total_maidens": 0, "total_catches": 0, "total_catches_wk": 0,
    "total_catches_non_wk": 0, "total_run_outs": 0, "total_stumpings": 0,
}


async def _topped_up_season_rows(session: AsyncSession, player_id: str, rows: list[dict]) -> list[dict]:
    """Raise season rows to the scorecards we hold where CA's season total is behind.

    See services/held_topup.py. A season CA has no row for yet (a player's first
    game of a new season, before CA's totals catch up) gets a row of its own, so
    the table keeps adding up to the career header above it.
    """
    org_id = await _player_org_id(session, player_id)
    topups = await held_topup.season_topups(session, player_id, org_id)
    if not topups:
        return rows
    by_sid = {str(r["season_id"]): r for r in rows}
    added = False
    for sid, t in topups.items():
        row = by_sid.get(sid)
        if row is None:
            row = {"season_id": uuid.UUID(sid), "season_name": t["season_name"], "year": t["year"],
                   **_BLANK_SEASON_ROW, "matches": t.get("held_matches") or 0}
            rows.append(row)
            by_sid[sid] = row
            added = True
        held_topup.add_to_season_row(row, t)
        row["topped_up"] = {k: v for k, v in t.items() if k in ("bat", "bowl", "field")}
        _with_rate_coverage(row)
    if added:
        rows.sort(key=lambda r: (r.get("year") is None, -(r.get("year") or 0), r.get("season_name") or ""))
    return rows


async def get_season_by_season(
    session: AsyncSession,
    player_id: str,
    include_prior: bool = False,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    if _scoped(scope):
        # No "Prior Seasons & Adjustments" row on the scoped path: that lump is
        # the NULL-season career residual, which by definition belongs to no
        # season and so has no row to sit in here. It is still counted in the
        # scoped career header (see _career_residuals), which is where it has
        # always actually mattered.
        return await _season_by_season_scoped(session, player_id, scope)
    # Fold-aware: a merge (Summer 25/26 + Winter 25/26 aliased together) and a
    # year split across several of the club's own season rows both collapse to
    # one row here, via `_SEASON_FOLD_CTE`. A season that needs neither maps to
    # itself, so the GROUP BY yields one row per real season either way.
    #
    # A historical bundle is deliberately left UNFOLDED. It carries a whole
    # pre-migration career (100+ matches) on one season row, and the block below
    # lifts it out into "Prior Seasons & Adjustments" by matching on its own
    # season id; folding a real season into it would send that real season into
    # the lump with it, which is the one way this could lose a row.
    result = await session.execute(
        text("""
            WITH""" + _SEASON_FOLD_CTE.rstrip() + """,
            per_pss AS (
                SELECT
                    pss.*,
                    CASE
                        WHEN SUM(pss.matches) OVER (PARTITION BY pss.season_id)
                             > :bundle_cap THEN pss.season_id
                        ELSE COALESCE(sf.fold_id, pss.season_id)
                    END AS canonical_season_id
                FROM v_effective_player_season_stats pss
                LEFT JOIN season_fold sf ON sf.raw_id = pss.season_id
                WHERE pss.player_id = :pid
            ),
            -- CA's season row carries every run and only the balls somebody
            -- typed in, and nothing in that one row can separate the two. So
            -- the rates below are re-derived from the scorecards we hold,
            -- where runs and balls stay together. See rate_coverage.py.
            covered_bat AS (
                SELECT COALESCE(sf.fold_id, g.season_id) AS sid,
                    """ + rc.batting_rate_columns("bi") + """
                FROM v_effective_batting_innings bi
                JOIN v_effective_games g ON g.id = bi.game_id
                LEFT JOIN season_fold sf ON sf.raw_id = g.season_id
                WHERE bi.player_id = :pid
                  AND g.season_id IS NOT NULL
                  AND NOT COALESCE(bi.did_not_bat, FALSE)
                  AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
                GROUP BY 1
            ),
            covered_bowl AS (
                SELECT COALESCE(sf.fold_id, g.season_id) AS sid,
                    """ + rc.bowling_rate_columns("bs") + """
                FROM v_effective_bowling_spells bs
                JOIN v_effective_games g ON g.id = bs.game_id
                LEFT JOIN season_fold sf ON sf.raw_id = g.season_id
                WHERE bs.player_id = :pid
                  AND g.season_id IS NOT NULL
                GROUP BY 1
            )
            SELECT
                s.id AS season_id,
                s.name AS season_name,
                s.year,
                SUM(p.matches) AS matches,
                SUM(p.batting_innings) AS batting_innings,
                SUM(p.runs) AS total_runs,
                MAX(p.high_score) AS high_score,
                ROUND(SUM(p.runs)::numeric / NULLIF(SUM(p.batting_innings) - SUM(p.not_outs), 0), 2) AS batting_average,
                CASE WHEN COALESCE(MAX(cb.covered_innings), 0) > 0
                     THEN ROUND(MAX(cb.covered_runs)::numeric
                                / NULLIF(MAX(cb.covered_balls), 0) * 100, 2)
                     ELSE ROUND(SUM(p.runs)::numeric
                                / NULLIF(SUM(p.balls_faced), 0) * 100, 2)
                END AS strike_rate,
                COALESCE(MAX(cb.covered_innings), 0) AS sr_counted,
                SUM(p.batting_innings) AS sr_of,
                SUM(p.fifties) AS fifties,
                SUM(p.hundreds) AS hundreds,
                SUM(p.not_outs) AS not_outs,
                SUM(p.ducks) AS ducks,
                SUM(p.fours) AS total_fours,
                SUM(p.sixes) AS total_sixes,
                SUM(p.wickets) AS total_wickets,
                SUM(p.runs_conceded) AS bowling_runs_conceded,
                SUM(p.overs) AS total_overs,
                ROUND(SUM(p.runs_conceded)::numeric / NULLIF(SUM(p.wickets), 0), 2) AS bowling_average,
                CASE WHEN COALESCE(MAX(cw.covered_spells), 0) > 0
                     THEN ROUND(MAX(cw.covered_conceded)::numeric
                                / NULLIF(MAX(cw.covered_bowl_balls), 0) * 6, 2)
                     ELSE ROUND(SUM(p.runs_conceded)::numeric
                                / NULLIF(SUM(p.bowling_balls), 0) * 6, 2)
                END AS economy,
                COALESCE(MAX(cw.covered_spells), 0) AS econ_counted,
                SUM(p.bowling_innings) AS econ_of,
                MAX(p.best_bowling_wickets) AS best_bowling_wickets,
                (ARRAY_AGG(p.best_bowling_figures
                    ORDER BY p.best_bowling_wickets DESC NULLS LAST,
                             NULLIF(SPLIT_PART(p.best_bowling_figures, '-', 2), '')::integer ASC NULLS LAST
                 ) FILTER (WHERE p.best_bowling_figures IS NOT NULL AND p.best_bowling_figures ~ '^[0-9]+-[0-9]+$'))[1] AS best_bowling_figures,
                SUM(p.five_wicket_innings) AS five_fors,
                SUM(p.maidens) AS total_maidens,
                SUM(p.catches) AS total_catches,
                SUM(p.catches_wk) AS total_catches_wk,
                SUM(p.catches_non_wk) AS total_catches_non_wk,
                SUM(p.run_outs) AS total_run_outs,
                SUM(p.stumpings) AS total_stumpings
            FROM per_pss p
            JOIN seasons s ON s.id = p.canonical_season_id
            LEFT JOIN covered_bat cb ON cb.sid = p.canonical_season_id
            LEFT JOIN covered_bowl cw ON cw.sid = p.canonical_season_id
            GROUP BY s.id, s.name, s.year
            ORDER BY s.year DESC NULLS LAST, s.name
        """),
        {
            "pid": player_id,
            "fold_org": await _player_org_id(session, player_id),
            "bundle_cap": _HISTORICAL_BUNDLE_MATCH_CAP,
        },
    )
    rows = [_with_rate_coverage(dict(r)) for r in result.mappings()]
    rows = await _topped_up_season_rows(session, player_id, rows)

    # Pull out CA's pre-migration "bundle" seasons (cumulative career totals dumped
    # on the earliest season — see _HISTORICAL_BUNDLE_MATCH_CAP). They aren't real
    # seasons, so they're dropped from the per-season list (and the charts, which
    # key on season_id) and folded into the "Prior Seasons & Adjustments" lump
    # below, keeping the career header reconciled.
    bundle_ids = [str(r["season_id"]) for r in rows
                  if (r.get("matches") or 0) > _HISTORICAL_BUNDLE_MATCH_CAP]
    if bundle_ids:
        _bundle_set = set(bundle_ids)
        rows = [r for r in rows if str(r["season_id"]) not in _bundle_set]

    # Career-level (NULL-season) import / manual-career rows can't be attached to
    # a season, so the JOIN above drops them. On the player profile (include_prior)
    # surface them — with any historical bundle folded in — as a single "Prior
    # Seasons & Adjustments" row at the bottom, so the per-season rows + this row
    # reconcile to the career totals in the header. Off by default so
    # season-trajectory consumers (BetterIQ) get real seasons only.
    if not include_prior:
        return rows

    prior_where = "player_id = :pid AND season_id IS NULL"
    prior_params: dict = {"pid": player_id}
    if bundle_ids:
        prior_where = ("player_id = :pid AND (season_id IS NULL "
                       "OR season_id::text = ANY(:bundle_ids))")
        prior_params["bundle_ids"] = bundle_ids

    prior_res = await session.execute(
        text(f"""
            SELECT
                SUM(matches) AS matches,
                SUM(batting_innings) AS batting_innings,
                SUM(runs) AS total_runs,
                MAX(high_score) AS high_score,
                ROUND(SUM(runs)::numeric / NULLIF(SUM(batting_innings) - SUM(not_outs), 0), 2) AS batting_average,
                ROUND(SUM(runs)::numeric / NULLIF(SUM(balls_faced), 0) * 100, 2) AS strike_rate,
                SUM(fifties) AS fifties,
                SUM(hundreds) AS hundreds,
                SUM(not_outs) AS not_outs,
                SUM(ducks) AS ducks,
                SUM(fours) AS total_fours,
                SUM(sixes) AS total_sixes,
                SUM(wickets) AS total_wickets,
                SUM(runs_conceded) AS bowling_runs_conceded,
                SUM(overs) AS total_overs,
                ROUND(SUM(runs_conceded)::numeric / NULLIF(SUM(wickets), 0), 2) AS bowling_average,
                ROUND(SUM(runs_conceded)::numeric / NULLIF(SUM(bowling_balls), 0) * 6, 2) AS economy,
                MAX(best_bowling_wickets) AS best_bowling_wickets,
                (ARRAY_AGG(best_bowling_figures
                    ORDER BY best_bowling_wickets DESC NULLS LAST,
                             NULLIF(SPLIT_PART(best_bowling_figures, '-', 2), '')::integer ASC NULLS LAST
                 ) FILTER (WHERE best_bowling_figures IS NOT NULL AND best_bowling_figures ~ '^[0-9]+-[0-9]+$'))[1] AS best_bowling_figures,
                SUM(five_wicket_innings) AS five_fors,
                SUM(maidens) AS total_maidens,
                SUM(catches) AS total_catches,
                SUM(catches_wk) AS total_catches_wk,
                SUM(catches_non_wk) AS total_catches_non_wk,
                SUM(run_outs) AS total_run_outs,
                SUM(stumpings) AS total_stumpings
            FROM v_effective_player_season_stats
            WHERE {prior_where}
        """),
        prior_params
    )
    prior = dict(prior_res.mappings().first() or {})
    if (prior.get("matches") or prior.get("total_runs") or prior.get("total_wickets")
            or prior.get("total_catches")):
        # No scorecards sit behind this lump by construction, so its rate can
        # only ever be the aggregate one and says so.
        prior["sr_counted"] = prior["econ_counted"] = 0
        prior["sr_of"] = _n(prior.get("batting_innings"))
        prior["econ_of"] = 0
        _with_rate_coverage(prior)
        prior["season_id"] = None
        prior["season_name"] = "Prior Seasons & Adjustments"
        prior["year"] = None
        rows.append(prior)

    return rows


async def get_player_milestones(session: AsyncSession, player_id: str) -> list[dict]:
    result = await session.execute(
        text("""
            SELECT
                m.id, m.milestone_type, m.milestone_value, m.achieved_at, m.detail,
                m.game_id
            FROM milestones m
            WHERE m.player_id = :pid
            ORDER BY
                CASE m.milestone_type
                    WHEN 'runs' THEN 1
                    WHEN 'wickets' THEN 2
                    WHEN 'matches' THEN 3
                    WHEN 'catches' THEN 4
                    ELSE 5
                END,
                m.milestone_value DESC
        """),
        {"pid": player_id}
    )
    return [dict(r) for r in result.mappings()]


async def get_player_partnerships(
    session: AsyncSession, player_id: str, scope: Optional[GradeScope] = None
) -> list[dict]:
    scope_clause = scope.clause("g.grade_id") if _scoped(scope) else ""
    params: dict = {"pid": player_id}
    scope_clause += await _club_game_clause(session, player_id, params)
    if _scoped(scope):
        scope.bind(params)
    result = await session.execute(
        text(f"""
            SELECT
                CASE WHEN pt.batter1_id = :pid THEN pt.batter2_id::text ELSE pt.batter1_id::text END AS partner_id,
                CASE WHEN pt.batter1_id = :pid
                     THEN COALESCE(p2.display_name_override, p2.name)
                     ELSE COALESCE(p1.display_name_override, p1.name)
                END AS partner_name,
                COUNT(*) AS partnership_count,
                COALESCE(SUM(pt.runs), 0) AS total_runs,
                MAX(pt.runs) AS best_runs,
                MAX(g.played_at)::text AS last_played
            FROM v_effective_partnerships pt
            JOIN v_effective_games g ON g.id = pt.game_id
            LEFT JOIN players p1 ON p1.id = pt.batter1_id
            LEFT JOIN players p2 ON p2.id = pt.batter2_id
            WHERE (pt.batter1_id = :pid OR pt.batter2_id = :pid)
              AND pt.runs IS NOT NULL AND pt.runs > 0
              {scope_clause}
            GROUP BY
                CASE WHEN pt.batter1_id = :pid THEN pt.batter2_id::text ELSE pt.batter1_id::text END,
                CASE WHEN pt.batter1_id = :pid
                     THEN COALESCE(p2.display_name_override, p2.name)
                     ELSE COALESCE(p1.display_name_override, p1.name)
                END
            ORDER BY total_runs DESC
            LIMIT 20
        """),
        params,
    )
    return [dict(r) for r in result.mappings()]


async def get_game_fall_of_wickets(session: AsyncSession, game_id: str, org_id: str | None = None) -> list[dict]:
    # p.organisation_id scoping (when org_id is known) stops a player_id that
    # belongs to ANOTHER club's roster from rendering as if the fall of
    # wicket were ours — e.g. an opposition batter who, under a shared
    # participant GUID, also has (or once had) a `players` row in our own
    # org: a real reported case had 8 of an opponent's 10 wickets rendering
    # under the names of our own past/unrelated players. `:org_id IS NULL`
    # keeps the join unscoped for a caller with no org context.
    result = await session.execute(
        text("""
            SELECT
                fow.wicket_number,
                fow.innings_number,
                fow.score_at_fall,
                fow.overs_at_fall,
                COALESCE(p.display_name_override, p.name, fow.batter_name) AS player_name,
                p.id::text AS player_id,
                fow.batter_name
            -- The card copy: a match the club left out of its stats still shows whole (migration 401).
            FROM v_card_fall_of_wickets fow
            LEFT JOIN players p ON p.id = fow.player_id
                AND (CAST(:org_id AS uuid) IS NULL OR p.organisation_id = CAST(:org_id AS uuid))
            WHERE fow.game_id = :gid
            ORDER BY fow.innings_number, fow.wicket_number
        """),
        {"gid": game_id, "org_id": org_id},
    )
    rows = [dict(r) for r in result.mappings()]

    # A game shared between two both-synced clubs can carry two physical rows
    # for the same wicket in the base table — one from each club's own sync.
    # Org-scoping the join above stops a cross-club row from being MISLINKED
    # to one of our players, but the duplicate itself still needs collapsing
    # to one row per wicket; keep whichever has the most useful info.
    best: dict[tuple, dict] = {}
    for r in rows:
        key = (r["innings_number"], r["wicket_number"])
        score = (2 if r["player_id"] else 0) + (1 if (r["player_name"] or r["batter_name"]) else 0)
        if key not in best or score > best[key][1]:
            best[key] = (r, score)
    out = [r for r, _ in best.values()]
    for r in out:
        r.pop("batter_name", None)
    out.sort(key=lambda r: (r["innings_number"], r["wicket_number"]))
    return out


async def get_upcoming_milestones_for_org(
    session: AsyncSession,
    org_id: str,
    limit: int = 20,
) -> list[dict]:
    """The club's in-reach career milestones, biggest-milestone first.

    Reads ``milestone_scan``, the one definition the Records page and the
    admin report also read, so the three surfaces cannot disagree about who
    is close to what. This used to run its own query over
    ``v_effective_player_season_stats`` joined on ``player_id`` alone, which
    built the whole five-branch view on every request and timed out at
    nginx's 60s ``/api/`` limit for at least one club — where the panel then
    rendered "No upcoming milestones" rather than an error. See that module.
    """
    # Kept per club and rebuilt after each sync (`milestone_cache`); the figures are the same ones.
    rows = await milestone_cache.upcoming_career_milestones(session, org_id)

    # Score formula: milestone_value² / needed.
    # Heavily weights milestone size so 500-from-9000 beats 1-from-100.
    def importance_score(target, needed):
        return (target ** 2) / (needed + 1)

    upcoming = [
        {
            "player_id": r["player_id"],
            # This payload has always named the player ``name``; the reports
            # call the same field ``player_name``. Renaming it here would
            # blank the dashboard rows and the notification bell.
            "name": r["player_name"],
            "type": r["type"],
            "category": r["category"],
            "current": r["current"],
            "target": r["target"],
            "needed": r["needed"],
            "score": importance_score(r["target"], r["needed"]),
            # Both figures for a player with junior and open-age records, so
            # the panel can name the one the headline is not. Presence-aware.
            **{k: r[k] for k in ("junior_split", "counts", "variant") if k in r},
        }
        for r in rows
    ]
    upcoming.sort(key=lambda x: x["score"], reverse=True)

    # Cap per category so one busy category can't crowd the others out of a
    # column-per-category layout, then honour the caller's own limit.
    per_cat = 50
    counts: dict = {}
    result = []
    for item in upcoming:
        cat = item["category"]
        if counts.get(cat, 0) < per_cat:
            result.append(item)
            counts[cat] = counts.get(cat, 0) + 1
    return result[:limit] if limit and limit > 0 else result


async def get_recently_achieved_milestones_for_org(
    session: AsyncSession,
    org_id: str,
) -> list[dict]:
    # Fetch the 3 most recent non-Winter seasons, returned oldest-first so we can
    # simulate cumulative totals season-by-season to pinpoint when each milestone crossed.
    seasons_result = await session.execute(
        text("""
            SELECT sub.id, sub.year, sub.name
            FROM (
                SELECT s.id, s.year, s.name
                FROM seasons s
                JOIN v_effective_player_season_stats pss ON pss.season_id = s.id
                JOIN players p ON p.id = pss.player_id
                WHERE p.organisation_id = :org_id
                  AND s.name NOT ILIKE '%winter%'
                GROUP BY s.id, s.year, s.name
                ORDER BY s.year DESC NULLS LAST, s.name DESC
                LIMIT 3
            ) sub
            ORDER BY sub.year ASC NULLS LAST, sub.name ASC
        """),
        {"org_id": org_id}
    )
    recent_seasons = [dict(r) for r in seasons_result.mappings()]
    if not recent_seasons:
        return []

    # Safe to interpolate — IDs are UUIDs from our own DB query
    sid_list = ", ".join(f"'{s['id']}'" for s in recent_seasons)

    # Fetch recorded milestone dates for active players (set by sync when first detected)
    dates_result = await session.execute(
        text(f"""
            SELECT player_id, milestone_type, milestone_value, achieved_at
            FROM milestones
            WHERE player_id IN (
                SELECT DISTINCT pss.player_id FROM v_effective_player_season_stats pss
                WHERE pss.season_id IN ({sid_list})
            ) AND achieved_at IS NOT NULL
        """)
    )
    milestone_date_map = {
        (str(r["player_id"]), r["milestone_type"], int(r["milestone_value"])): r["achieved_at"]
        for r in dates_result.mappings()
    }

    data_result = await session.execute(
        text(f"""
            WITH active_players AS (
                SELECT DISTINCT pss.player_id
                FROM v_effective_player_season_stats pss
                WHERE pss.season_id IN ({sid_list})
            ),
            prior_totals AS (
                SELECT
                    p.id AS player_id,
                    COALESCE(p.display_name_override, p.name) AS name,
                    COALESCE(SUM(pss.runs), 0) AS prior_runs,
                    COALESCE(SUM(pss.wickets), 0) AS prior_wickets,
                    COALESCE(SUM(pss.matches), 0) AS prior_matches,
                    COALESCE(SUM(pss.catches), 0) AS prior_catches
                FROM players p
                LEFT JOIN v_effective_player_season_stats pss ON pss.player_id = p.id
                    AND pss.season_id NOT IN ({sid_list})
                WHERE p.organisation_id = :org_id
                  AND p.id IN (SELECT player_id FROM active_players)
                GROUP BY p.id, p.name, p.display_name_override
            )
            SELECT
                pt.player_id,
                pt.name,
                pt.prior_runs, pt.prior_wickets, pt.prior_matches, pt.prior_catches,
                pss.season_id,
                COALESCE(pss.runs, 0) AS season_runs,
                COALESCE(pss.wickets, 0) AS season_wickets,
                COALESCE(pss.matches, 0) AS season_matches,
                COALESCE(pss.catches, 0) AS season_catches
            FROM prior_totals pt
            LEFT JOIN v_effective_player_season_stats pss ON pss.player_id = pt.player_id
                AND pss.season_id IN ({sid_list})
        """),
        {"org_id": org_id}
    )
    rows = [dict(r) for r in data_result.mappings()]

    # Group per-season stats by player
    player_data: dict = {}
    for row in rows:
        pid = str(row["player_id"])
        if pid not in player_data:
            player_data[pid] = {
                "name": row["name"],
                "prior": {
                    "runs": int(row["prior_runs"] or 0),
                    "wickets": int(row["prior_wickets"] or 0),
                    "matches": int(row["prior_matches"] or 0),
                    "catches": int(row["prior_catches"] or 0),
                },
                "seasons": {},
            }
        if row["season_id"]:
            player_data[pid]["seasons"][str(row["season_id"])] = {
                "runs": int(row["season_runs"] or 0),
                "wickets": int(row["season_wickets"] or 0),
                "matches": int(row["season_matches"] or 0),
                "catches": int(row["season_catches"] or 0),
            }

    RUN_MILESTONES = [
        50, 100, 250, 500, 750, 1000, 1500, 2000, 3000, 4000, 5000,
        6000, 7000, 8000, 9000, 10000, 12500, 15000, 17500, 20000,
        25000, 30000, 35000, 40000, 45000, 50000,
    ]
    WICKET_MILESTONES = [
        10, 25, 50, 75, 100, 150, 200, 250, 300, 400, 500,
        600, 700, 800, 900, 1000, 1500, 2000, 2500, 3000, 4000, 5000,
    ]
    # A club that picked its own increments (Milestones screen) sees those
    # rungs here too. A club on the default keeps the list above, which carries
    # smaller rungs the other screens hide; changing it would change every
    # default club's recent list on deploy.
    _scheme = await milestone_rules.load_scheme(session, org_id)
    if _scheme.runs_step != milestone_rules.DEFAULT_RUNS_STEP:
        RUN_MILESTONES = list(range(_scheme.runs_step, 50001, _scheme.runs_step))
    if _scheme.wickets_step != milestone_rules.DEFAULT_WICKETS_STEP:
        WICKET_MILESTONES = list(range(_scheme.wickets_step, 5001, _scheme.wickets_step))
    MATCH_MILESTONES = [10, 25, 50, 100, 150, 200, 250, 300, 400, 500, 750, 1000]
    CATCH_MILESTONES = [10, 25, 50, 100, 150, 200, 300, 400, 500, 750, 1000, 1500, 2000]
    if _scheme.matches_step != milestone_rules.DEFAULT_MATCHES_STEP:
        MATCH_MILESTONES = list(range(_scheme.matches_step, 5001, _scheme.matches_step))
    if _scheme.catches_step != milestone_rules.DEFAULT_CATCHES_STEP:
        CATCH_MILESTONES = list(range(_scheme.catches_step, 5001, _scheme.catches_step))

    CATEGORY_MAP = {
        "runs": "batting",
        "wickets": "bowling",
        "matches": "matches",
        "catches": "fielding",
    }
    MILESTONE_LISTS = {
        "runs": RUN_MILESTONES,
        "wickets": WICKET_MILESTONES,
        "matches": MATCH_MILESTONES,
        "catches": CATCH_MILESTONES,
    }

    achieved = []
    for pid, pdata in player_data.items():
        # Pre-compute all-time career total for display
        career_total = dict(pdata["prior"])
        for s in recent_seasons:
            ss = pdata["seasons"].get(str(s["id"]), {})
            for stat in career_total:
                career_total[stat] += ss.get(stat, 0)

        # Simulate cumulative totals oldest→newest to find which season each milestone crossed
        running = dict(pdata["prior"])
        for season in recent_seasons:
            ss = pdata["seasons"].get(str(season["id"]), {})
            for stat, milestones in MILESTONE_LISTS.items():
                before = running[stat]
                after = before + ss.get(stat, 0)
                for m in milestones:
                    if before < m <= after:
                        achieved_at = milestone_date_map.get((pid, stat, m))
                        achieved.append({
                            "player_id": pid,
                            "name": pdata["name"],
                            "type": stat,
                            "category": CATEGORY_MAP[stat],
                            "milestone": m,
                            "current": career_total[stat],
                            "season_year": season["year"] or 0,
                            "season_name": season["name"],
                            "achieved_at": achieved_at.isoformat() if achieved_at else None,
                        })
            for stat in running:
                running[stat] += ss.get(stat, 0)

    # Dated entries first (most recent date first), then undated by season year desc
    achieved.sort(key=lambda x: (
        0 if x["achieved_at"] else 1,
        -(int(x["achieved_at"].replace("-", "")) if x["achieved_at"] else 0),
        -x["season_year"],
        -x["milestone"],
    ))
    return achieved


async def get_player_activity(
    session: AsyncSession, player_id: str, scope: Optional[GradeScope] = None
) -> dict:
    if scope is not None and scope.active:
        # A scope (in practice: junior grades a club hides from its public
        # Stats) can only be answered from the per-innings rows, because CA's
        # season totals below carry no grade. The two sources agree wherever
        # the club holds every scorecard, which is the same trade every other
        # scoped figure here makes.
        bat = await get_career_batting_from_innings(
            session, player_id, None, None, None, scope=scope) or {}
        bowl = await get_career_bowling_from_spells(
            session, player_id, None, None, None, scope=scope) or {}
        figures = bowl.get("best_bowling_figures")
        return {
            "last_game_date": None,
            "last_bat_date": None,
            "last_bowl_date": None,
            "last_wicket_date": None,
            "last_duck_date": None,
            "total_innings": int(bat.get("innings") or 0),
            "total_ducks": int(bat.get("ducks") or 0),
            "total_sixes": int(bat.get("total_sixes") or 0),
            "total_fours": int(bat.get("total_fours") or 0),
            "total_wickets": int(bowl.get("total_wickets") or 0),
            "best_spell_wickets": int(bowl.get("best_figures_wickets") or 0),
            # The season aggregate writes "5-23"; the spell rows write "5/23".
            "best_bowling_figures": str(figures).replace("/", "-") if figures else None,
            "wicketless_spells": 0,
        }
    result = await session.execute(
        text("""
            SELECT
                COALESCE(SUM(pss.matches), 0) AS total_matches,
                COALESCE(SUM(pss.batting_innings), 0) AS total_innings,
                COALESCE(SUM(pss.ducks), 0) AS total_ducks,
                COALESCE(SUM(pss.sixes), 0) AS total_sixes,
                COALESCE(SUM(pss.fours), 0) AS total_fours,
                COALESCE(SUM(pss.wickets), 0) AS total_wickets,
                MAX(pss.best_bowling_wickets) AS best_spell_wickets,
                (ARRAY_AGG(pss.best_bowling_figures
                    ORDER BY pss.best_bowling_wickets DESC NULLS LAST,
                             NULLIF(SPLIT_PART(pss.best_bowling_figures, '-', 2), '')::integer ASC NULLS LAST
                 ) FILTER (WHERE pss.best_bowling_figures IS NOT NULL AND pss.best_bowling_figures ~ '^[0-9]+-[0-9]+$'))[1] AS best_bowling_figures
            FROM v_effective_player_season_stats pss
            WHERE pss.player_id = :pid
        """),
        {"pid": player_id}
    )
    row = dict(result.mappings().first() or {})
    return {
        "last_game_date": None,
        "last_bat_date": None,
        "last_bowl_date": None,
        "last_wicket_date": None,
        "last_duck_date": None,
        "total_innings": int(row.get("total_innings") or 0),
        "total_ducks": int(row.get("total_ducks") or 0),
        "total_sixes": int(row.get("total_sixes") or 0),
        "total_fours": int(row.get("total_fours") or 0),
        "total_wickets": int(row.get("total_wickets") or 0),
        "best_spell_wickets": int(row.get("best_spell_wickets") or 0),
        "best_bowling_figures": row.get("best_bowling_figures"),
        "wicketless_spells": 0,
    }


def _board_minimums(params: dict, rules, keyword: str = "WHERE") -> str:
    """Build a leaderboard's minimum-qualification clause.

    Each rule is (expression, operator, placeholder, param name, value); a value
    of 0 or less drops the rule entirely, so a board nobody has set a minimum on
    is byte-for-byte the query it always was.

    The rate minimums are deliberately counted on COVERED innings and spells,
    never on innings in scope. A player with ten innings and three ball counts
    has a three-innings strike rate, and letting that clear a ten-innings bar is
    exactly what the bar exists to stop.
    """
    parts = []
    for expr, op, placeholder, name, value in rules:
        if not value or int(value) <= 0:
            continue
        parts.append(f"{expr} {op} {placeholder}")
        params[name] = int(value)
    return (" " + keyword + " " + " AND ".join(parts)) if parts else ""


async def get_batting_leaderboard_extended(
    session: AsyncSession,
    org_id: str,
    season_id: Optional[str] = None,
    grade_id: Optional[str] = None,
    sort_by: str = "total_runs",
    limit: int = 20,
    min_runs: int = 0,
    min_rate_innings: int = 0,
    grade_name: Optional[str] = None,
    finals_only: Optional[bool] = None,
    captain_only: Optional[bool] = None,
    gender: Optional[str] = None,
    overseas: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    ALLOWED_SORTS = {
        "total_runs", "average", "strike_rate", "total_sixes",
        "total_fours", "ducks", "high_score", "fifties", "hundreds", "innings",
    }
    if sort_by not in ALLOWED_SORTS:
        sort_by = "total_runs"

    season_ids = await resolve_season_filter(session, org_id, season_id, include_shared=True)

    # A grade the viewer picked by name beats the CATEGORY default. Someone who
    # has chosen "Under 14s" from the grade dropdown plainly wants the juniors,
    # and silently returning an empty board would read as broken. The MATCH TYPE
    # half survives: a grade routinely plays more than one format, so filtering
    # within a picked grade is the whole point.
    if grade_id or grade_name:
        scope = scope.formats_only() if scope is not None else None

    finals_clause = " AND g.is_final = TRUE" if finals_only else ""
    scope_clause = scope.clause("g.grade_id") if _scoped(scope) else ""
    captain_join = (" JOIN v_game_roles gap ON gap.game_id = bi.game_id AND gap.player_id = bi.player_id AND gap.is_captain = TRUE" if captain_only else "")
    gender_clause = f" AND p.gender = :gender" if gender else ""
    if overseas == "only":
        overseas_clause = " AND p.is_overseas = TRUE"
    elif overseas == "exclude":
        overseas_clause = " AND (p.is_overseas IS NULL OR p.is_overseas = FALSE)"
    else:
        overseas_clause = ""
    params: dict = {"org_id": org_id, "limit": limit}
    if _scoped(scope):
        # Bound once for every branch below: the finals and captain branches
        # interpolate scope_clause directly, and a clause whose parameter was
        # never bound fails at execute time, not at import. The SIRS queries
        # bind their own inside _sirs_base_clauses.
        scope.bind(params)
    if gender:
        params["gender"] = gender
    if season_ids:
        params["season_ids"] = season_ids

    # Import residuals (BetterImport historical CSVs) are career/season aggregate
    # counts, not per-innings detail — they can't say whether an innings was a
    # captain's or a final, so they're only blended into the plain grade view.
    include_import = not captain_only and not finals_only

    if grade_id:
        params["grade_id"] = grade_id
        import_cte = _NO_IMPORT_BAT_CTE
        import_join = _NO_IMPORT_BAT_JOIN
        qualify_clause = "q.player_id IS NOT NULL"
        if include_import:
            import_grade_name = await _resolve_grade_name(session, org_id, grade_id)
            if import_grade_name:
                params["grade_name"] = import_grade_name
                import_season_clause = " AND ied.season_id = ANY(:season_ids)" if season_ids else ""
                qualify_clause = "q.player_id IS NOT NULL OR it.player_id IS NOT NULL"
                import_cte = f"""
                , import_totals AS (
                    SELECT ied.player_id,
                        COALESCE(SUM(ied.matches), 0) AS games,
                        COALESCE(SUM(ied.batting_innings), 0) AS innings,
                        COALESCE(SUM(ied.runs), 0) AS total_runs,
                        MAX(ied.high_score) AS high_score,
                        COALESCE(SUM(ied.fifties), 0) AS fifties,
                        COALESCE(SUM(ied.hundreds), 0) AS hundreds,
                        COALESCE(SUM(ied.ducks), 0) AS ducks,
                        COALESCE(SUM(ied.fours), 0) AS total_fours,
                        COALESCE(SUM(ied.sixes), 0) AS total_sixes,
                        COALESCE(SUM(ied.balls_faced), 0) AS total_balls,
                        COALESCE(SUM(ied.not_outs), 0) AS not_outs
                    FROM import_effective_deltas ied
                    WHERE ied.organisation_id = :org_id AND {_IMPORT_GRADE_MATCH}{import_season_clause}
                    GROUP BY ied.player_id
                )
                """
                import_join = "LEFT JOIN import_totals it ON it.player_id = p.id"
        mp_cte, mp_join, games_expr = _grade_matches_played(
            by_name=False, season_clause="", finals_clause=finals_clause,
            scope_clause=scope_clause, captain_only=captain_only, finals_only=finals_only,
            own_games="COUNT(DISTINCT q.game_id)")
        base = f"""
            WITH qualifying AS (
                SELECT bi.player_id, bi.game_id, bi.runs, bi.balls, bi.fours, bi.sixes, bi.not_out
                FROM v_effective_batting_innings bi
                JOIN v_effective_games g ON g.id = bi.game_id{captain_join}
                WHERE g.grade_id = :grade_id{scope_clause}
                  AND NOT COALESCE(bi.did_not_bat, FALSE)
                  AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb'){finals_clause}
            ){import_cte}{mp_cte}
            SELECT * FROM (
                SELECT
                    p.id AS player_id,
                    COALESCE(p.display_name_override, p.name) AS name,
                    COUNT(q.player_id) + COALESCE(MAX(it.innings), 0) AS innings,
                    COALESCE(SUM(q.runs), 0) + COALESCE(MAX(it.total_runs), 0) AS total_runs,
                    GREATEST(MAX(q.runs), MAX(it.high_score)) AS high_score,
                    ROUND((COALESCE(SUM(q.runs), 0) + COALESCE(MAX(it.total_runs), 0))::numeric
                        / NULLIF((COUNT(q.player_id) + COALESCE(MAX(it.innings), 0))
                                 - (COALESCE(SUM(q.not_out::int), 0) + COALESCE(MAX(it.not_outs), 0)), 0), 2) AS average,
                    -- The residual is an aggregate: its runs and its balls need
                    -- not describe the same innings, so it adds runs above and
                    -- nothing here. See services/rate_coverage.py.
                    {rc.strike_rate_sql('q')} AS strike_rate,
                    {rc.batting_covered_count_sql('q')} AS sr_counted,
                    COUNT(q.player_id) + COALESCE(MAX(it.innings), 0) AS sr_of,
                    SUM(CASE WHEN q.runs >= 50 AND q.runs < 100 THEN 1 ELSE 0 END) + COALESCE(MAX(it.fifties), 0) AS fifties,
                    SUM(CASE WHEN q.runs >= 100 THEN 1 ELSE 0 END) + COALESCE(MAX(it.hundreds), 0) AS hundreds,
                    SUM(CASE WHEN q.runs = 0 AND NOT q.not_out THEN 1 ELSE 0 END) + COALESCE(MAX(it.ducks), 0) AS ducks,
                    {games_expr} + COALESCE(MAX(it.games), 0) AS games,
                    COALESCE(SUM(q.fours), 0) + COALESCE(MAX(it.total_fours), 0) AS total_fours,
                    COALESCE(SUM(q.sixes), 0) + COALESCE(MAX(it.total_sixes), 0) AS total_sixes
                FROM players p
                LEFT JOIN qualifying q ON q.player_id = p.id
                {mp_join}
                {import_join}
                WHERE p.organisation_id = :org_id{gender_clause}{overseas_clause}
                  AND ({qualify_clause})
                GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ) t
        """
        base += _board_minimums(
            params, [("total_runs", ">=", ":min_runs", "min_runs", min_runs),
                     ("sr_counted", ">=", ":min_rate_innings",
                      "min_rate_innings", min_rate_innings)])
        base += f" ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit"
        result = await session.execute(text(base), params)
        return [_with_rate_coverage(dict(r)) for r in result.mappings()]

    if grade_name:
        params["grade_name"] = grade_name
        season_clause = " AND gr.season_id = ANY(:season_ids)" if season_ids else ""
        import_cte = _NO_IMPORT_BAT_CTE
        import_join = _NO_IMPORT_BAT_JOIN
        qualify_clause = "q.player_id IS NOT NULL"
        if include_import:
            qualify_clause = "q.player_id IS NOT NULL OR it.player_id IS NOT NULL"
            import_season_clause = " AND ied.season_id = ANY(:season_ids)" if season_ids else ""
            import_cte = f"""
            , import_totals AS (
                SELECT ied.player_id,
                    COALESCE(SUM(ied.matches), 0) AS games,
                    COALESCE(SUM(ied.batting_innings), 0) AS innings,
                    COALESCE(SUM(ied.runs), 0) AS total_runs,
                    MAX(ied.high_score) AS high_score,
                    COALESCE(SUM(ied.fifties), 0) AS fifties,
                    COALESCE(SUM(ied.hundreds), 0) AS hundreds,
                    COALESCE(SUM(ied.ducks), 0) AS ducks,
                    COALESCE(SUM(ied.fours), 0) AS total_fours,
                    COALESCE(SUM(ied.sixes), 0) AS total_sixes,
                    COALESCE(SUM(ied.balls_faced), 0) AS total_balls,
                    COALESCE(SUM(ied.not_outs), 0) AS not_outs
                FROM import_effective_deltas ied
                WHERE ied.organisation_id = :org_id AND {_IMPORT_GRADE_MATCH}{import_season_clause}
                GROUP BY ied.player_id
            )
            """
            import_join = "LEFT JOIN import_totals it ON it.player_id = p.id"
        mp_cte, mp_join, games_expr = _grade_matches_played(
            by_name=True, season_clause=season_clause, finals_clause=finals_clause,
            scope_clause=scope_clause, captain_only=captain_only, finals_only=finals_only,
            own_games="COUNT(DISTINCT q.game_id)")
        base = f"""
            WITH qualifying AS (
                SELECT bi.player_id, bi.game_id, bi.runs, bi.balls, bi.fours, bi.sixes, bi.not_out
                FROM v_effective_batting_innings bi
                JOIN v_effective_games g ON g.id = bi.game_id
                JOIN grades gr ON gr.id = g.grade_id{captain_join}
                WHERE {_GRADE_MATCH}{season_clause}{scope_clause}
                  AND NOT COALESCE(bi.did_not_bat, FALSE)
                  AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb'){finals_clause}
            ){import_cte}{mp_cte}
            SELECT * FROM (
                SELECT
                    p.id AS player_id,
                    COALESCE(p.display_name_override, p.name) AS name,
                    COUNT(q.player_id) + COALESCE(MAX(it.innings), 0) AS innings,
                    COALESCE(SUM(q.runs), 0) + COALESCE(MAX(it.total_runs), 0) AS total_runs,
                    GREATEST(MAX(q.runs), MAX(it.high_score)) AS high_score,
                    ROUND((COALESCE(SUM(q.runs), 0) + COALESCE(MAX(it.total_runs), 0))::numeric
                        / NULLIF((COUNT(q.player_id) + COALESCE(MAX(it.innings), 0))
                                 - (COALESCE(SUM(q.not_out::int), 0) + COALESCE(MAX(it.not_outs), 0)), 0), 2) AS average,
                    -- The residual is an aggregate: its runs and its balls need
                    -- not describe the same innings, so it adds runs above and
                    -- nothing here. See services/rate_coverage.py.
                    {rc.strike_rate_sql('q')} AS strike_rate,
                    {rc.batting_covered_count_sql('q')} AS sr_counted,
                    COUNT(q.player_id) + COALESCE(MAX(it.innings), 0) AS sr_of,
                    SUM(CASE WHEN q.runs >= 50 AND q.runs < 100 THEN 1 ELSE 0 END) + COALESCE(MAX(it.fifties), 0) AS fifties,
                    SUM(CASE WHEN q.runs >= 100 THEN 1 ELSE 0 END) + COALESCE(MAX(it.hundreds), 0) AS hundreds,
                    SUM(CASE WHEN q.runs = 0 AND NOT q.not_out THEN 1 ELSE 0 END) + COALESCE(MAX(it.ducks), 0) AS ducks,
                    {games_expr} + COALESCE(MAX(it.games), 0) AS games,
                    COALESCE(SUM(q.fours), 0) + COALESCE(MAX(it.total_fours), 0) AS total_fours,
                    COALESCE(SUM(q.sixes), 0) + COALESCE(MAX(it.total_sixes), 0) AS total_sixes
                FROM players p
                LEFT JOIN qualifying q ON q.player_id = p.id
                {mp_join}
                {import_join}
                WHERE p.organisation_id = :org_id{gender_clause}{overseas_clause}
                  AND ({qualify_clause})
                GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ) t
        """
        base += _board_minimums(
            params, [("total_runs", ">=", ":min_runs", "min_runs", min_runs),
                     ("sr_counted", ">=", ":min_rate_innings",
                      "min_rate_innings", min_rate_innings)])
        base += f" ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit"
        result = await session.execute(text(base), params)
        return [_with_rate_coverage(dict(r)) for r in result.mappings()]

    if finals_only:
        # When finals_only=True with no grade filter, switch to per-game query
        season_clause = " AND s.id = ANY(:season_ids)" if season_ids else ""
        base = f"""
            WITH qualifying AS (
                SELECT bi.player_id, bi.game_id, bi.runs, bi.balls, bi.fours, bi.sixes, bi.not_out
                FROM v_effective_batting_innings bi
                JOIN v_effective_games g ON g.id = bi.game_id
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons s ON s.id = gr.season_id{captain_join}
                WHERE {_OURS_GAMES}
                  AND g.is_final = TRUE{season_clause}{scope_clause}
                  AND NOT COALESCE(bi.did_not_bat, FALSE)
                  AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
            )
            SELECT
                p.id AS player_id,
                COALESCE(p.display_name_override, p.name) AS name,
                COUNT(*) AS innings,
                COALESCE(SUM(q.runs), 0) AS total_runs,
                MAX(q.runs) AS high_score,
                ROUND(SUM(q.runs)::numeric / NULLIF(COUNT(*) - SUM(q.not_out::int), 0), 2) AS average,
                {rc.strike_rate_sql('q')} AS strike_rate,
                {rc.batting_covered_count_sql('q')} AS sr_counted,
                COUNT(*) AS sr_of,
                SUM(CASE WHEN q.runs >= 50 AND q.runs < 100 THEN 1 ELSE 0 END) AS fifties,
                SUM(CASE WHEN q.runs >= 100 THEN 1 ELSE 0 END) AS hundreds,
                SUM(CASE WHEN q.runs = 0 AND NOT q.not_out THEN 1 ELSE 0 END) AS ducks,
                COUNT(DISTINCT q.game_id) AS games,
                COALESCE(SUM(q.fours), 0) AS total_fours,
                COALESCE(SUM(q.sixes), 0) AS total_sixes
            FROM qualifying q
            JOIN players p ON p.id = q.player_id
            WHERE p.organisation_id = :org_id{gender_clause}{overseas_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
        """
        base += _board_minimums(
            params, [("SUM(q.runs)", ">=", ":min_runs", "min_runs", min_runs),
                     (rc.batting_covered_count_sql('q'), ">=", ":min_rate_innings",
                      "min_rate_innings", min_rate_innings)], keyword="HAVING")
        base += f" ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit"
        result = await session.execute(text(base), params)
        return [_with_rate_coverage(dict(r)) for r in result.mappings()]

    elif captain_only:
        season_clause = " AND s.id = ANY(:season_ids)" if season_ids else ""
        base = f"""
            WITH qualifying AS (
                SELECT bi.player_id, bi.game_id, bi.runs, bi.balls, bi.fours, bi.sixes, bi.not_out
                FROM v_effective_batting_innings bi
                JOIN v_effective_games g ON g.id = bi.game_id
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons s ON s.id = gr.season_id
                JOIN v_game_roles gap ON gap.game_id = bi.game_id AND gap.player_id = bi.player_id AND gap.is_captain = TRUE
                WHERE {_OURS_GAMES}{season_clause}{scope_clause}
                  AND NOT COALESCE(bi.did_not_bat, FALSE)
                  AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
            )
            SELECT
                p.id AS player_id,
                COALESCE(p.display_name_override, p.name) AS name,
                COUNT(*) AS innings,
                COALESCE(SUM(q.runs), 0) AS total_runs,
                MAX(q.runs) AS high_score,
                ROUND(SUM(q.runs)::numeric / NULLIF(COUNT(*) - SUM(q.not_out::int), 0), 2) AS average,
                {rc.strike_rate_sql('q')} AS strike_rate,
                {rc.batting_covered_count_sql('q')} AS sr_counted,
                COUNT(*) AS sr_of,
                SUM(CASE WHEN q.runs >= 50 AND q.runs < 100 THEN 1 ELSE 0 END) AS fifties,
                SUM(CASE WHEN q.runs >= 100 THEN 1 ELSE 0 END) AS hundreds,
                SUM(CASE WHEN q.runs = 0 AND NOT q.not_out THEN 1 ELSE 0 END) AS ducks,
                COUNT(DISTINCT q.game_id) AS games,
                COALESCE(SUM(q.fours), 0) AS total_fours,
                COALESCE(SUM(q.sixes), 0) AS total_sixes
            FROM qualifying q
            JOIN players p ON p.id = q.player_id
            WHERE p.organisation_id = :org_id{gender_clause}{overseas_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
        """
        base += _board_minimums(
            params, [("SUM(q.runs)", ">=", ":min_runs", "min_runs", min_runs),
                     (rc.batting_covered_count_sql('q'), ">=", ":min_rate_innings",
                      "min_rate_innings", min_rate_innings)], keyword="HAVING")
        base += f" ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit"
        result = await session.execute(text(base), params)
        return [_with_rate_coverage(dict(r)) for r in result.mappings()]

    if _scoped(scope):
        # The plain all-grades board normally reads CA's season aggregates, which
        # carry no grade at all — so excluding a category means adding the
        # innings up from scorecards instead, then blending back the aggregate-only
        # residuals (imports, adjustments) that have no per-innings rows.
        # Scoped through `v_effective_games.season_id` rather than a grades join,
        # so a manual game entered without a grade is not silently dropped.
        season_clause = " AND g.season_id = ANY(:season_ids)" if season_ids else ""
        params["club_player_ids"] = await _club_player_ids(session, org_id)
        residual_cte = _residual_totals_cte(scope, season_ids, params)
        matches_cte = _matches_played_cte(season_clause, scope_clause)
        base = f"""
            WITH qualifying AS (
                SELECT bi.player_id, bi.game_id, bi.runs, bi.balls, bi.fours, bi.sixes, bi.not_out
                FROM v_effective_batting_innings bi
                JOIN v_effective_games g ON g.id = bi.game_id
                JOIN seasons s ON s.id = g.season_id
                WHERE {_OURS_GAMES}{season_clause}{scope_clause}
                  AND NOT COALESCE(bi.did_not_bat, FALSE)
                  AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
            ), {matches_cte}, {residual_cte}
            SELECT * FROM (
                SELECT
                    p.id AS player_id,
                    COALESCE(p.display_name_override, p.name) AS name,
                    COUNT(q.player_id) + COALESCE(MAX(rt.innings), 0) AS innings,
                    COALESCE(SUM(q.runs), 0) + COALESCE(MAX(rt.total_runs), 0) AS total_runs,
                    GREATEST(MAX(q.runs), MAX(rt.high_score)) AS high_score,
                    ROUND((COALESCE(SUM(q.runs), 0) + COALESCE(MAX(rt.total_runs), 0))::numeric
                        / NULLIF((COUNT(q.player_id) + COALESCE(MAX(rt.innings), 0))
                                 - (COALESCE(SUM(q.not_out::int), 0) + COALESCE(MAX(rt.not_outs), 0)), 0), 2) AS average,
                    -- The residual is an aggregate: its runs and its balls need
                    -- not describe the same innings, so it adds runs above and
                    -- nothing here. See services/rate_coverage.py.
                    {rc.strike_rate_sql('q')} AS strike_rate,
                    {rc.batting_covered_count_sql('q')} AS sr_counted,
                    COUNT(q.player_id) + COALESCE(MAX(rt.innings), 0) AS sr_of,
                    SUM(CASE WHEN q.runs >= 50 AND q.runs < 100 THEN 1 ELSE 0 END) + COALESCE(MAX(rt.fifties), 0) AS fifties,
                    SUM(CASE WHEN q.runs >= 100 THEN 1 ELSE 0 END) + COALESCE(MAX(rt.hundreds), 0) AS hundreds,
                    SUM(CASE WHEN q.runs = 0 AND NOT q.not_out THEN 1 ELSE 0 END) + COALESCE(MAX(rt.ducks), 0) AS ducks,
                    -- Matches PLAYED, not matches batted: see _matches_played_cte.
                    COALESCE(MAX(mp.games), 0) + COALESCE(MAX(rt.games), 0) AS games,
                    COALESCE(SUM(q.fours), 0) + COALESCE(MAX(rt.total_fours), 0) AS total_fours,
                    COALESCE(SUM(q.sixes), 0) + COALESCE(MAX(rt.total_sixes), 0) AS total_sixes
                FROM players p
                LEFT JOIN qualifying q ON q.player_id = p.id
                LEFT JOIN matches_played mp ON mp.player_id = p.id
                LEFT JOIN residual_totals rt ON rt.player_id = p.id
                WHERE p.organisation_id = :org_id{gender_clause}{overseas_clause}
                  AND (q.player_id IS NOT NULL OR rt.player_id IS NOT NULL)
                GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ) t
        """
        base += _board_minimums(
            params, [("total_runs", ">=", ":min_runs", "min_runs", min_runs),
                     ("sr_counted", ">=", ":min_rate_innings",
                      "min_rate_innings", min_rate_innings)])
        base += f" ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit"
        result = await session.execute(text(base), params)
        return [_with_rate_coverage(dict(r)) for r in result.mappings()]

    cov_season = " AND g.season_id = ANY(:season_ids)" if season_ids else ""
    base = "WITH" + _covered_bat_cte(cov_season) + """
        SELECT
            p.id AS player_id,
            COALESCE(p.display_name_override, p.name) AS name,
            SUM(pss.batting_innings) AS innings,
            SUM(pss.runs) AS total_runs,
            MAX(pss.high_score) AS high_score,
            ROUND(SUM(pss.runs)::numeric / NULLIF(SUM(pss.batting_innings) - SUM(pss.not_outs), 0), 2) AS average,
            CASE WHEN COALESCE(MAX(cb.covered_innings), 0) > 0
                 THEN ROUND(MAX(cb.covered_runs)::numeric
                            / NULLIF(MAX(cb.covered_balls), 0) * 100, 2)
                 ELSE ROUND(SUM(pss.runs)::numeric
                            / NULLIF(SUM(pss.balls_faced), 0) * 100, 2)
            END AS strike_rate,
            COALESCE(MAX(cb.covered_innings), 0) AS sr_counted,
            SUM(pss.batting_innings) AS sr_of,
            SUM(pss.fifties) AS fifties,
            SUM(pss.hundreds) AS hundreds,
            COALESCE(SUM(pss.sixes), 0) AS total_sixes,
            COALESCE(SUM(pss.fours), 0) AS total_fours,
            SUM(pss.ducks) AS ducks,
            SUM(pss.matches) AS games
        FROM v_effective_player_season_stats pss
        JOIN players p ON p.id = pss.player_id
        LEFT JOIN covered_bat cb ON cb.player_id = p.id
        -- No seasons join: career-level (NULL-season) import / manual-career rows
        -- (the "Prior Seasons & Adjustments" bucket) belong in the all-seasons
        -- total. A specific-season filter below still excludes them (a NULL
        -- season never matches the season filter). Org scope is the player join.
        -- Narrowed to the club's own players as a bound array, so the planner
        -- narrows the season view up front. A bare join to `players` built the
        -- view for every club on the platform and kept the club's 1.5%.
        WHERE p.organisation_id = :org_id
          AND pss.player_id = ANY(CAST(:club_player_ids AS uuid[]))
    """
    if season_ids:
        base += " AND pss.season_id = ANY(:season_ids)"
    if gender:
        base += " AND p.gender = :gender"
    if overseas == "only":
        base += " AND p.is_overseas = TRUE"
    elif overseas == "exclude":
        base += " AND (p.is_overseas IS NULL OR p.is_overseas = FALSE)"
    base += " GROUP BY p.id, COALESCE(p.display_name_override, p.name)"
    base += _board_minimums(
        params, [("SUM(pss.runs)", ">=", ":min_runs", "min_runs", min_runs),
                 ("COALESCE(MAX(cb.covered_innings), 0)", ">=", ":min_rate_innings",
                  "min_rate_innings", min_rate_innings)], keyword="HAVING")
    base += f" ORDER BY {sort_by} DESC NULLS LAST LIMIT :limit"

    params["club_player_ids"] = await _club_player_ids(session, org_id)
    result = await session.execute(text(base), params)
    return [_with_rate_coverage(dict(r)) for r in result.mappings()]


def _covered_bat_cte(season_clause: str) -> str:
    """Per-player covered batting halves, for a board built on season aggregates.

    CA's season row cannot say which of its runs had a ball count behind them,
    so a board that sorts on strike rate has to re-derive one from the
    scorecards. A player we hold none for keeps the aggregate figure.
    """
    return f"""
        covered_bat AS (
            SELECT bi.player_id,
                {rc.batting_rate_columns('bi')}
            FROM v_effective_batting_innings bi
            JOIN v_effective_games g ON g.id = bi.game_id
            JOIN players cp ON cp.id = bi.player_id AND cp.organisation_id = :org_id
            WHERE NOT COALESCE(bi.did_not_bat, FALSE)
              AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
              {season_clause}
            GROUP BY bi.player_id
        )
    """


def _covered_bowl_cte(season_clause: str) -> str:
    """The bowling twin of :func:`_covered_bat_cte`."""
    return f"""
        covered_bowl AS (
            SELECT bs.player_id,
                {rc.bowling_rate_columns('bs')}
            FROM v_effective_bowling_spells bs
            JOIN v_effective_games g ON g.id = bs.game_id
            JOIN players cp ON cp.id = bs.player_id AND cp.organisation_id = :org_id
            WHERE TRUE{season_clause}
            GROUP BY bs.player_id
        )
    """


async def get_bowling_leaderboard_extended(
    session: AsyncSession,
    org_id: str,
    season_id: Optional[str] = None,
    grade_id: Optional[str] = None,
    sort_by: str = "total_wickets",
    limit: int = 20,
    min_overs: int = 0,
    min_wickets: int = 0,
    min_rate_spells: int = 0,
    grade_name: Optional[str] = None,
    finals_only: Optional[bool] = None,
    captain_only: Optional[bool] = None,
    gender: Optional[str] = None,
    overseas: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    ALLOWED_SORTS = {
        "total_wickets", "average", "economy", "best_figures_wickets",
        "total_maidens", "five_fors",
    }
    if sort_by not in ALLOWED_SORTS:
        sort_by = "total_wickets"

    season_ids = await resolve_season_filter(session, org_id, season_id, include_shared=True)

    # An explicitly picked grade beats the category default, format half kept —
    # see the note in get_batting_leaderboard_extended.
    if grade_id or grade_name:
        scope = scope.formats_only() if scope is not None else None

    finals_clause = " AND g.is_final = TRUE" if finals_only else ""
    scope_clause = scope.clause("g.grade_id") if _scoped(scope) else ""
    captain_join = (" JOIN v_game_roles gap ON gap.game_id = bs.game_id AND gap.player_id = bs.player_id AND gap.is_captain = TRUE" if captain_only else "")
    gender_clause = f" AND p.gender = :gender" if gender else ""
    if overseas == "only":
        overseas_clause = " AND p.is_overseas = TRUE"
    elif overseas == "exclude":
        overseas_clause = " AND (p.is_overseas IS NULL OR p.is_overseas = FALSE)"
    else:
        overseas_clause = ""
    params: dict = {"org_id": org_id, "limit": limit}
    if _scoped(scope):
        # Bound once for every branch below: the finals and captain branches
        # interpolate scope_clause directly, and a clause whose parameter was
        # never bound fails at execute time, not at import. The SIRS queries
        # bind their own inside _sirs_base_clauses.
        scope.bind(params)
    if gender:
        params["gender"] = gender
    if season_ids:
        params["season_ids"] = season_ids
    sort_dir = "ASC" if sort_by in ("economy", "average") else "DESC"
    # When sorting by best figures (wickets DESC), break ties on runs ASC —
    # 9/21 ranks above 9/28 because fewer runs conceded is better.
    if sort_by == "best_figures_wickets":
        order_clause = f"ORDER BY best_figures_wickets {sort_dir} NULLS LAST, best_figures_runs ASC NULLS LAST"
    else:
        order_clause = f"ORDER BY {sort_by} {sort_dir} NULLS LAST"

    # See the equivalent note in get_batting_leaderboard_extended: import residuals
    # are aggregate counts with no per-spell detail, so they can't be attributed
    # to a final or a captain's spell and are only blended into the plain grade view.
    include_import = not captain_only and not finals_only

    def _import_bowling_cte(grade_match_sql, import_season_clause):
        return f"""
        , import_totals AS (
            SELECT ied.player_id,
                COALESCE(SUM(ied.matches), 0) AS games,
                COALESCE(SUM(ied.wickets), 0) AS total_wickets,
                COALESCE(SUM(ied.bowling_innings), 0) AS bowling_innings,
                COALESCE(SUM(ied.runs_conceded), 0) AS total_runs_conceded,
                COALESCE(SUM(ied.overs), 0) AS total_overs,
                COALESCE(SUM(ied.maidens), 0) AS total_maidens,
                COALESCE(SUM(ied.five_wicket_innings), 0) AS five_fors
            FROM import_effective_deltas ied
            WHERE ied.organisation_id = :org_id AND {grade_match_sql}{import_season_clause}
            GROUP BY ied.player_id
        ),
        import_best AS (
            SELECT DISTINCT ON (ied.player_id)
                ied.player_id, ied.best_bowling_wickets, ied.best_bowling_figures
            FROM import_effective_deltas ied
            WHERE ied.organisation_id = :org_id AND {grade_match_sql}{import_season_clause}
              AND ied.best_bowling_wickets IS NOT NULL
            ORDER BY ied.player_id, ied.best_bowling_wickets DESC
        )
        """

    if grade_id:
        params["grade_id"] = grade_id
        import_cte = _NO_IMPORT_BOWL_CTE
        import_join = _NO_IMPORT_BOWL_JOIN
        qualify_clause = "bq.player_id IS NOT NULL"
        if include_import:
            import_grade_name = await _resolve_grade_name(session, org_id, grade_id)
            if import_grade_name:
                params["grade_name"] = import_grade_name
                import_season_clause = " AND ied.season_id = ANY(:season_ids)" if season_ids else ""
                qualify_clause = "bq.player_id IS NOT NULL OR it.player_id IS NOT NULL"
                import_cte = _import_bowling_cte(_IMPORT_GRADE_MATCH, import_season_clause)
                import_join = ("LEFT JOIN import_totals it ON it.player_id = p.id "
                               "LEFT JOIN import_best ib ON ib.player_id = p.id")
        mp_cte, mp_join, games_expr = _grade_matches_played(
            by_name=False, season_clause="", finals_clause=finals_clause,
            scope_clause=scope_clause, captain_only=captain_only, finals_only=finals_only,
            own_games="COUNT(DISTINCT bq.game_id)")
        base = f"""
            WITH bowling_qualifying AS (
                SELECT bs.player_id, bs.game_id, bs.wickets, bs.runs, bs.overs, bs.maidens
                FROM v_effective_bowling_spells bs
                JOIN v_effective_games g ON g.id = bs.game_id{captain_join}
                WHERE g.grade_id = :grade_id{finals_clause}{scope_clause}
            ),
            best_spell AS (
                SELECT DISTINCT ON (bq.player_id)
                    bq.player_id,
                    bq.wickets AS best_figures_wickets,
                    bq.runs AS best_figures_runs,
                    bq.wickets::text || '/' || bq.runs::text AS best_bowling_figures
                FROM bowling_qualifying bq
                ORDER BY bq.player_id, bq.wickets DESC, bq.runs ASC
            ){import_cte}{mp_cte}
            SELECT
                player_id, name, games, total_wickets, average, economy,
                econ_counted, econ_of,
                total_maidens, total_overs, five_fors,
                CASE WHEN COALESCE(sc_wkts, -1) >= COALESCE(im_wkts, -1) THEN sc_wkts ELSE im_wkts END AS best_figures_wickets,
                CASE WHEN COALESCE(sc_wkts, -1) >= COALESCE(im_wkts, -1) THEN sc_runs ELSE NULL END AS best_figures_runs,
                CASE WHEN COALESCE(sc_wkts, -1) >= COALESCE(im_wkts, -1) THEN sc_bb ELSE im_bb END AS best_bowling_figures
            FROM (
                SELECT
                    p.id AS player_id,
                    COALESCE(p.display_name_override, p.name) AS name,
                    {games_expr} + COALESCE(MAX(it.games), 0) AS games,
                    COALESCE(SUM(bq.wickets), 0) + COALESCE(MAX(it.total_wickets), 0) AS total_wickets,
                    ROUND((COALESCE(SUM(bq.runs), 0) + COALESCE(MAX(it.total_runs_conceded), 0))::numeric
                        / NULLIF(COALESCE(SUM(bq.wickets), 0) + COALESCE(MAX(it.total_wickets), 0), 0), 2) AS average,
                    -- An aggregate residual's runs and overs need not describe
                    -- the same spell, so the rate reads only the spells that
                    -- carry an overs figure. See services/rate_coverage.py.
                    {rc.economy_sql('bq')} AS economy,
                    {rc.bowling_covered_count_sql('bq')} AS econ_counted,
                    COUNT(bq.player_id) + COALESCE(MAX(it.bowling_innings), 0) AS econ_of,
                    COALESCE(SUM(bq.maidens), 0) + COALESCE(MAX(it.total_maidens), 0) AS total_maidens,
                    COALESCE(SUM(bq.overs), 0) + COALESCE(MAX(it.total_overs), 0) AS total_overs,
                    COALESCE(SUM(CASE WHEN bq.wickets >= 5 THEN 1 ELSE 0 END), 0) + COALESCE(MAX(it.five_fors), 0) AS five_fors,
                    MAX(bsf.best_figures_wickets) AS sc_wkts,
                    MAX(bsf.best_figures_runs) AS sc_runs,
                    MAX(bsf.best_bowling_figures) AS sc_bb,
                    MAX(ib.best_bowling_wickets) AS im_wkts,
                    MAX(ib.best_bowling_figures) AS im_bb
                FROM players p
                LEFT JOIN bowling_qualifying bq ON bq.player_id = p.id
                LEFT JOIN best_spell bsf ON bsf.player_id = p.id
                {mp_join}
                {import_join}
                WHERE p.organisation_id = :org_id{gender_clause}{overseas_clause}
                  AND ({qualify_clause})
                GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ) t
        """
        having_clauses = []
        if min_overs > 0:
            having_clauses.append("total_overs >= :min_overs")
            params["min_overs"] = min_overs
        if min_wickets > 0:
            having_clauses.append("total_wickets >= :min_wickets")
            params["min_wickets"] = min_wickets
        if min_rate_spells > 0:
            having_clauses.append("econ_counted >= :min_rate_spells")
            params["min_rate_spells"] = min_rate_spells
        if having_clauses:
            base += " WHERE " + " AND ".join(having_clauses)
        base += f" {order_clause} LIMIT :limit"
        result = await session.execute(text(base), params)
        return [_with_rate_coverage(dict(r)) for r in result.mappings()]

    if grade_name:
        params["grade_name"] = grade_name
        season_clause = " AND gr.season_id = ANY(:season_ids)" if season_ids else ""
        import_cte = _NO_IMPORT_BOWL_CTE
        import_join = _NO_IMPORT_BOWL_JOIN
        qualify_clause = "bq.player_id IS NOT NULL"
        if include_import:
            qualify_clause = "bq.player_id IS NOT NULL OR it.player_id IS NOT NULL"
            import_season_clause = " AND ied.season_id = ANY(:season_ids)" if season_ids else ""
            import_cte = _import_bowling_cte(_IMPORT_GRADE_MATCH, import_season_clause)
            import_join = ("LEFT JOIN import_totals it ON it.player_id = p.id "
                           "LEFT JOIN import_best ib ON ib.player_id = p.id")
        mp_cte, mp_join, games_expr = _grade_matches_played(
            by_name=True, season_clause=season_clause, finals_clause=finals_clause,
            scope_clause=scope_clause, captain_only=captain_only, finals_only=finals_only,
            own_games="COUNT(DISTINCT bq.game_id)")
        base = f"""
            WITH bowling_qualifying AS (
                SELECT bs.player_id, bs.game_id, bs.wickets, bs.runs, bs.overs, bs.maidens
                FROM v_effective_bowling_spells bs
                JOIN v_effective_games g ON g.id = bs.game_id
                JOIN grades gr ON gr.id = g.grade_id{captain_join}
                WHERE {_GRADE_MATCH}{season_clause}{finals_clause}{scope_clause}
            ),
            best_spell AS (
                SELECT DISTINCT ON (bq.player_id)
                    bq.player_id,
                    bq.wickets AS best_figures_wickets,
                    bq.runs AS best_figures_runs,
                    bq.wickets::text || '/' || bq.runs::text AS best_bowling_figures
                FROM bowling_qualifying bq
                ORDER BY bq.player_id, bq.wickets DESC, bq.runs ASC
            ){import_cte}{mp_cte}
            SELECT
                player_id, name, games, total_wickets, average, economy,
                econ_counted, econ_of,
                total_maidens, total_overs, five_fors,
                CASE WHEN COALESCE(sc_wkts, -1) >= COALESCE(im_wkts, -1) THEN sc_wkts ELSE im_wkts END AS best_figures_wickets,
                CASE WHEN COALESCE(sc_wkts, -1) >= COALESCE(im_wkts, -1) THEN sc_runs ELSE NULL END AS best_figures_runs,
                CASE WHEN COALESCE(sc_wkts, -1) >= COALESCE(im_wkts, -1) THEN sc_bb ELSE im_bb END AS best_bowling_figures
            FROM (
                SELECT
                    p.id AS player_id,
                    COALESCE(p.display_name_override, p.name) AS name,
                    {games_expr} + COALESCE(MAX(it.games), 0) AS games,
                    COALESCE(SUM(bq.wickets), 0) + COALESCE(MAX(it.total_wickets), 0) AS total_wickets,
                    ROUND((COALESCE(SUM(bq.runs), 0) + COALESCE(MAX(it.total_runs_conceded), 0))::numeric
                        / NULLIF(COALESCE(SUM(bq.wickets), 0) + COALESCE(MAX(it.total_wickets), 0), 0), 2) AS average,
                    -- An aggregate residual's runs and overs need not describe
                    -- the same spell, so the rate reads only the spells that
                    -- carry an overs figure. See services/rate_coverage.py.
                    {rc.economy_sql('bq')} AS economy,
                    {rc.bowling_covered_count_sql('bq')} AS econ_counted,
                    COUNT(bq.player_id) + COALESCE(MAX(it.bowling_innings), 0) AS econ_of,
                    COALESCE(SUM(bq.maidens), 0) + COALESCE(MAX(it.total_maidens), 0) AS total_maidens,
                    COALESCE(SUM(bq.overs), 0) + COALESCE(MAX(it.total_overs), 0) AS total_overs,
                    COALESCE(SUM(CASE WHEN bq.wickets >= 5 THEN 1 ELSE 0 END), 0) + COALESCE(MAX(it.five_fors), 0) AS five_fors,
                    MAX(bsf.best_figures_wickets) AS sc_wkts,
                    MAX(bsf.best_figures_runs) AS sc_runs,
                    MAX(bsf.best_bowling_figures) AS sc_bb,
                    MAX(ib.best_bowling_wickets) AS im_wkts,
                    MAX(ib.best_bowling_figures) AS im_bb
                FROM players p
                LEFT JOIN bowling_qualifying bq ON bq.player_id = p.id
                LEFT JOIN best_spell bsf ON bsf.player_id = p.id
                {mp_join}
                {import_join}
                WHERE p.organisation_id = :org_id{gender_clause}{overseas_clause}
                  AND ({qualify_clause})
                GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ) t
        """
        having_clauses = []
        if min_overs > 0:
            having_clauses.append("total_overs >= :min_overs")
            params["min_overs"] = min_overs
        if min_wickets > 0:
            having_clauses.append("total_wickets >= :min_wickets")
            params["min_wickets"] = min_wickets
        if min_rate_spells > 0:
            having_clauses.append("econ_counted >= :min_rate_spells")
            params["min_rate_spells"] = min_rate_spells
        if having_clauses:
            base += " WHERE " + " AND ".join(having_clauses)
        base += f" {order_clause} LIMIT :limit"
        result = await session.execute(text(base), params)
        return [_with_rate_coverage(dict(r)) for r in result.mappings()]

    if finals_only:
        # When finals_only=True with no grade filter, switch to per-game query
        season_clause = " AND s.id = ANY(:season_ids)" if season_ids else ""
        base = f"""
            WITH best_spell AS (
                SELECT DISTINCT ON (bs.player_id)
                    bs.player_id,
                    bs.wickets AS best_figures_wickets,
                    bs.runs AS best_figures_runs,
                    bs.wickets::text || '/' || bs.runs::text AS best_bowling_figures
                FROM v_effective_bowling_spells bs
                JOIN v_effective_games g ON g.id = bs.game_id
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons s ON s.id = gr.season_id{captain_join}
                WHERE {_OURS_GAMES}
                  AND g.is_final = TRUE{season_clause}
                ORDER BY bs.player_id, bs.wickets DESC, bs.runs ASC
            )
            SELECT
                p.id AS player_id,
                COALESCE(p.display_name_override, p.name) AS name,
                COUNT(DISTINCT bs.game_id) AS games,
                COALESCE(SUM(bs.wickets), 0) AS total_wickets,
                ROUND(SUM(bs.runs)::numeric / NULLIF(SUM(bs.wickets), 0), 2) AS average,
                {rc.economy_sql('bs')} AS economy,
                {rc.bowling_covered_count_sql('bs')} AS econ_counted,
                COUNT(*) AS econ_of,
                bsf.best_figures_wickets,
                bsf.best_figures_runs,
                bsf.best_bowling_figures,
                COALESCE(SUM(bs.maidens), 0) AS total_maidens,
                COALESCE(SUM(bs.overs), 0) AS total_overs,
                COALESCE(SUM(CASE WHEN bs.wickets >= 5 THEN 1 ELSE 0 END), 0) AS five_fors
            FROM v_effective_bowling_spells bs
            JOIN v_effective_games g ON g.id = bs.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id{captain_join}
            JOIN players p ON p.id = bs.player_id
            LEFT JOIN best_spell bsf ON bsf.player_id = p.id
            WHERE {_OURS_GAMES}
              AND g.is_final = TRUE{season_clause}
              AND p.organisation_id = :org_id{gender_clause}{overseas_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name), bsf.best_figures_wickets, bsf.best_figures_runs, bsf.best_bowling_figures
        """
        having_clauses = []
        if min_overs > 0:
            having_clauses.append("COALESCE(SUM(bs.overs), 0) >= :min_overs")
            params["min_overs"] = min_overs
        if min_wickets > 0:
            having_clauses.append("COALESCE(SUM(bs.wickets), 0) >= :min_wickets")
            params["min_wickets"] = min_wickets
        if min_rate_spells > 0:
            having_clauses.append(
                rc.bowling_covered_count_sql('bs') + " >= :min_rate_spells")
            params["min_rate_spells"] = min_rate_spells
        if having_clauses:
            base += " HAVING " + " AND ".join(having_clauses)
        base += f" {order_clause} LIMIT :limit"
        result = await session.execute(text(base), params)
        return [_with_rate_coverage(dict(r)) for r in result.mappings()]

    elif captain_only:
        season_clause = " AND s.id = ANY(:season_ids)" if season_ids else ""
        base = f"""
            WITH best_spell AS (
                SELECT DISTINCT ON (bs.player_id)
                    bs.player_id,
                    bs.wickets AS best_figures_wickets,
                    bs.runs AS best_figures_runs,
                    bs.wickets::text || '/' || bs.runs::text AS best_bowling_figures
                FROM v_effective_bowling_spells bs
                JOIN v_effective_games g ON g.id = bs.game_id
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons s ON s.id = gr.season_id
                JOIN v_game_roles gap ON gap.game_id = bs.game_id AND gap.player_id = bs.player_id AND gap.is_captain = TRUE
                WHERE {_OURS_GAMES}{season_clause}
                ORDER BY bs.player_id, bs.wickets DESC, bs.runs ASC
            )
            SELECT
                p.id AS player_id,
                COALESCE(p.display_name_override, p.name) AS name,
                COUNT(DISTINCT bs.game_id) AS games,
                COALESCE(SUM(bs.wickets), 0) AS total_wickets,
                ROUND(SUM(bs.runs)::numeric / NULLIF(SUM(bs.wickets), 0), 2) AS average,
                {rc.economy_sql('bs')} AS economy,
                {rc.bowling_covered_count_sql('bs')} AS econ_counted,
                COUNT(*) AS econ_of,
                bsf.best_figures_wickets,
                bsf.best_figures_runs,
                bsf.best_bowling_figures,
                COALESCE(SUM(bs.maidens), 0) AS total_maidens,
                COALESCE(SUM(bs.overs), 0) AS total_overs,
                COALESCE(SUM(CASE WHEN bs.wickets >= 5 THEN 1 ELSE 0 END), 0) AS five_fors
            FROM v_effective_bowling_spells bs
            JOIN v_effective_games g ON g.id = bs.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            JOIN v_game_roles gap ON gap.game_id = bs.game_id AND gap.player_id = bs.player_id AND gap.is_captain = TRUE
            JOIN players p ON p.id = bs.player_id
            LEFT JOIN best_spell bsf ON bsf.player_id = p.id
            WHERE {_OURS_GAMES}{season_clause}
              AND p.organisation_id = :org_id{gender_clause}{overseas_clause}
            GROUP BY p.id, COALESCE(p.display_name_override, p.name), bsf.best_figures_wickets, bsf.best_figures_runs, bsf.best_bowling_figures
        """
        having_clauses = []
        if min_overs > 0:
            having_clauses.append("COALESCE(SUM(bs.overs), 0) >= :min_overs")
            params["min_overs"] = min_overs
        if min_wickets > 0:
            having_clauses.append("COALESCE(SUM(bs.wickets), 0) >= :min_wickets")
            params["min_wickets"] = min_wickets
        if min_rate_spells > 0:
            having_clauses.append(
                rc.bowling_covered_count_sql('bs') + " >= :min_rate_spells")
            params["min_rate_spells"] = min_rate_spells
        if having_clauses:
            base += " HAVING " + " AND ".join(having_clauses)
        base += f" {order_clause} LIMIT :limit"
        result = await session.execute(text(base), params)
        return [_with_rate_coverage(dict(r)) for r in result.mappings()]

    if _scoped(scope):
        # See get_batting_leaderboard_extended's equivalent branch.
        season_clause = " AND g.season_id = ANY(:season_ids)" if season_ids else ""
        params["club_player_ids"] = await _club_player_ids(session, org_id)
        residual_cte = _residual_totals_cte(scope, season_ids, params)
        matches_cte = _matches_played_cte(season_clause, scope_clause)
        base = f"""
            WITH {residual_cte}, qualifying AS (
                SELECT bs.player_id, bs.game_id, bs.wickets, bs.runs, bs.maidens, bs.overs,
                    FLOOR(bs.overs) * 6 + ROUND((bs.overs - FLOOR(bs.overs)) * 10) AS balls
                FROM v_effective_bowling_spells bs
                JOIN v_effective_games g ON g.id = bs.game_id
                JOIN seasons s ON s.id = g.season_id
                WHERE {_OURS_GAMES}{season_clause}{scope_clause}
            ), {matches_cte}
            SELECT * FROM (
                SELECT
                    p.id AS player_id,
                    COALESCE(p.display_name_override, p.name) AS name,
                    -- Matches PLAYED, not matches bowled in: see _matches_played_cte.
                    COALESCE(MAX(mp.games), 0) + COALESCE(MAX(rt.games), 0) AS games,
                    COALESCE(SUM(q.wickets), 0) + COALESCE(MAX(rt.total_wickets), 0) AS total_wickets,
                    ROUND((COALESCE(SUM(q.runs), 0) + COALESCE(MAX(rt.bowling_runs), 0))::numeric
                        / NULLIF(COALESCE(SUM(q.wickets), 0) + COALESCE(MAX(rt.total_wickets), 0), 0), 2) AS average,
                    {rc.economy_sql('q')} AS economy,
                    {rc.bowling_covered_count_sql('q')} AS econ_counted,
                    COUNT(q.player_id) + COALESCE(MAX(rt.bowling_innings), 0) AS econ_of,
                    GREATEST(MAX(q.wickets), MAX(rt.best_bowling_wickets)) AS best_figures_wickets,
                    -- Best figures are named from the per-spell rows only: a
                    -- residual branch knows how many wickets but its figures
                    -- string belongs to a spell we hold no scorecard for, so
                    -- pairing it with a blended maximum could print the wrong
                    -- innings' runs against the right wicket count.
                    (ARRAY_AGG(q.wickets::text || '-' || q.runs::text
                        ORDER BY q.wickets DESC NULLS LAST, q.runs ASC NULLS LAST)
                     FILTER (WHERE q.wickets IS NOT NULL))[1] AS best_bowling_figures,
                    (ARRAY_AGG(q.runs ORDER BY q.wickets DESC NULLS LAST, q.runs ASC NULLS LAST)
                     FILTER (WHERE q.wickets IS NOT NULL))[1] AS best_figures_runs,
                    COALESCE(SUM(q.maidens), 0) + COALESCE(MAX(rt.total_maidens), 0) AS total_maidens,
                    COALESCE(SUM(q.overs), 0) + COALESCE(MAX(rt.total_overs), 0) AS total_overs,
                    COALESCE(SUM(CASE WHEN q.wickets >= 5 THEN 1 ELSE 0 END), 0)
                        + COALESCE(MAX(rt.five_fors), 0) AS five_fors,
                    COALESCE(SUM(q.balls), 0) + COALESCE(MAX(rt.bowling_balls), 0) AS total_balls
                FROM players p
                LEFT JOIN qualifying q ON q.player_id = p.id
                LEFT JOIN matches_played mp ON mp.player_id = p.id
                LEFT JOIN residual_totals rt ON rt.player_id = p.id
                WHERE p.organisation_id = :org_id{gender_clause}{overseas_clause}
                  AND (q.player_id IS NOT NULL OR rt.player_id IS NOT NULL)
                GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ) t
        """
        having = []
        if min_wickets > 0:
            having.append("total_wickets >= :min_wickets")
            params["min_wickets"] = min_wickets
        if min_overs > 0:
            having.append("total_balls >= :min_overs * 6")
            params["min_overs"] = min_overs
        if having:
            base += " WHERE " + " AND ".join(having)
        base += f" {order_clause} LIMIT :limit"
        result = await session.execute(text(base), params)
        return [_with_rate_coverage(dict(r)) for r in result.mappings()]

    cov_season = " AND g.season_id = ANY(:season_ids)" if season_ids else ""
    base = "WITH" + _covered_bowl_cte(cov_season) + """
        SELECT
            p.id AS player_id,
            COALESCE(p.display_name_override, p.name) AS name,
            SUM(pss.matches) AS games,
            SUM(pss.wickets) AS total_wickets,
            ROUND(SUM(pss.runs_conceded)::numeric / NULLIF(SUM(pss.wickets), 0), 2) AS average,
            CASE WHEN COALESCE(MAX(cw.covered_spells), 0) > 0
                 THEN ROUND(MAX(cw.covered_conceded)::numeric
                            / NULLIF(MAX(cw.covered_bowl_balls), 0) * 6, 2)
                 ELSE ROUND(SUM(pss.runs_conceded)::numeric
                            / NULLIF(SUM(pss.bowling_balls), 0) * 6, 2)
            END AS economy,
            COALESCE(MAX(cw.covered_spells), 0) AS econ_counted,
            SUM(pss.bowling_innings) AS econ_of,
            MAX(pss.best_bowling_wickets) AS best_figures_wickets,
            (ARRAY_AGG(pss.best_bowling_figures
                ORDER BY pss.best_bowling_wickets DESC NULLS LAST,
                         NULLIF(SPLIT_PART(pss.best_bowling_figures, '-', 2), '')::integer ASC NULLS LAST
             ) FILTER (WHERE pss.best_bowling_figures IS NOT NULL AND pss.best_bowling_figures ~ '^[0-9]+-[0-9]+$'))[1] AS best_bowling_figures,
            (ARRAY_AGG(NULLIF(SPLIT_PART(pss.best_bowling_figures, '-', 2), '')::integer
                ORDER BY pss.best_bowling_wickets DESC NULLS LAST,
                         NULLIF(SPLIT_PART(pss.best_bowling_figures, '-', 2), '')::integer ASC NULLS LAST
             ) FILTER (WHERE pss.best_bowling_figures IS NOT NULL AND pss.best_bowling_figures ~ '^[0-9]+-[0-9]+$'))[1] AS best_figures_runs,
            SUM(pss.maidens) AS total_maidens,
            SUM(pss.overs) AS total_overs,
            COALESCE(SUM(pss.five_wicket_innings), 0) AS five_fors
        FROM v_effective_player_season_stats pss
        JOIN players p ON p.id = pss.player_id
        LEFT JOIN covered_bowl cw ON cw.player_id = p.id
        -- No seasons join: career-level (NULL-season) import / manual-career rows
        -- (the "Prior Seasons & Adjustments" bucket) belong in the all-seasons
        -- total. A specific-season filter below still excludes them (a NULL
        -- season never matches the season filter). Org scope is the player join.
        -- Narrowed to the club's own players as a bound array, so the planner
        -- narrows the season view up front. A bare join to `players` built the
        -- view for every club on the platform and kept the club's 1.5%.
        WHERE p.organisation_id = :org_id
          AND pss.player_id = ANY(CAST(:club_player_ids AS uuid[]))
    """
    if season_ids:
        base += " AND pss.season_id = ANY(:season_ids)"
    if gender:
        base += " AND p.gender = :gender"
    if overseas == "only":
        base += " AND p.is_overseas = TRUE"
    elif overseas == "exclude":
        base += " AND (p.is_overseas IS NULL OR p.is_overseas = FALSE)"
    base += " GROUP BY p.id, COALESCE(p.display_name_override, p.name)"
    having_clauses = []
    if min_overs > 0:
        having_clauses.append("COALESCE(SUM(pss.bowling_balls), 0) / 6.0 >= :min_overs")
        params["min_overs"] = min_overs
    if min_wickets > 0:
        having_clauses.append("SUM(pss.wickets) >= :min_wickets")
        params["min_wickets"] = min_wickets
    if min_rate_spells > 0:
        having_clauses.append("COALESCE(MAX(cw.covered_spells), 0) >= :min_rate_spells")
        params["min_rate_spells"] = min_rate_spells
    if having_clauses:
        base += " HAVING " + " AND ".join(having_clauses)
    base += f" {order_clause} LIMIT :limit"

    params["club_player_ids"] = await _club_player_ids(session, org_id)
    result = await session.execute(text(base), params)
    return [_with_rate_coverage(dict(r)) for r in result.mappings()]


async def get_bowling_by_grade(
    session: AsyncSession,
    player_id: str,
    org_id: Optional[str] = None,
    public_only: bool = False,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    public_clause = " AND gr.is_public IS NOT FALSE" if public_only else ""
    # Category is expressed against the joined grades row, but the FORMAT is
    # still per fixture: `g` is in scope here, and a grade that sometimes
    # plays two-day cricket must not make every innings in it two-day.
    scope_clause = scope.clause("gr.id", game_alias="g") if _scoped(scope) else ""
    params: dict = {"pid": player_id, "org_id": org_id}
    if _scoped(scope):
        scope.bind(params)
    result = await session.execute(
        text(f"""
            WITH grade_spells AS (
                SELECT
                    COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name)) AS grade_name,
                    gr.category AS category,
                    bs.wickets,
                    bs.runs,
                    bs.overs,
                    bs.maidens
                FROM v_effective_bowling_spells bs
                JOIN v_effective_games g ON g.id = bs.game_id
                JOIN grades gr ON gr.id = g.grade_id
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
                WHERE bs.player_id = :pid
                  AND bs.wickets IS NOT NULL
                  {public_clause}{scope_clause}
            ),
            best_per_grade AS (
                SELECT DISTINCT ON (grade_name)
                    grade_name,
                    wickets AS best_wickets,
                    runs AS best_runs
                FROM grade_spells
                ORDER BY grade_name, wickets DESC, runs ASC
            )
            SELECT
                gs.grade_name,
                MAX(gs.category) AS category,
                COUNT(*) AS spells,
                COALESCE(SUM(gs.wickets), 0) AS wickets,
                COALESCE(SUM(gs.runs), 0) AS runs_conceded,
                COALESCE(SUM(gs.overs), 0) AS total_overs,
                COALESCE(SUM(gs.maidens), 0) AS maidens,
                ROUND(SUM(gs.runs)::numeric / NULLIF(SUM(gs.wickets), 0), 2) AS average,
                ROUND(SUM(gs.runs)::numeric / NULLIF(SUM(gs.overs), 0), 2) AS economy,
                bp.best_wickets,
                bp.best_runs
            FROM grade_spells gs
            JOIN best_per_grade bp ON bp.grade_name = gs.grade_name
            GROUP BY gs.grade_name, bp.best_wickets, bp.best_runs
            ORDER BY SUM(gs.wickets) DESC
        """),
        params,
    )
    return [dict(r) for r in result.mappings()]


async def get_player_by_opposition(
    session: AsyncSession, player_id: str, scope: Optional[GradeScope] = None
) -> list[dict]:
    scope_clause = scope.clause("g.grade_id") if _scoped(scope) else ""
    params: dict = {"pid": player_id}
    scope_clause += await _club_game_clause(session, player_id, params)
    if _scoped(scope):
        scope.bind(params)
    result = await session.execute(
        text(f"""
            WITH player_org AS (
                SELECT organisation_id FROM players WHERE id = CAST(:pid AS UUID)
            ),
            player_game_ids AS (
                -- Synced games: player has a roster entry
                SELECT game_id FROM game_appearances WHERE player_id = CAST(:pid AS UUID)
                UNION
                -- Manual games: player appears in any batting/bowling/fielding row
                SELECT manual_game_id AS game_id FROM manual_batting_innings WHERE player_id = CAST(:pid AS UUID)
                UNION
                SELECT manual_game_id AS game_id FROM manual_bowling_spells WHERE player_id = CAST(:pid AS UUID)
                UNION
                SELECT manual_game_id AS game_id FROM manual_fielding_stats WHERE player_id = CAST(:pid AS UUID)
            ),
            excluded_orgs AS (
                -- A game whose opp_key resolves to the player's OWN org, or to
                -- a predecessor club folded into it via the club-merger tool
                -- (services/org_merge.py — e.g. a derby played against a club
                -- before a real-world merger), isn't a real opponent any more.
                -- The predecessor org is soft-archived, not deleted, so its id
                -- stays resolvable in opp_org_id forever unless excluded here.
                SELECT organisation_id::text AS oid FROM player_org
                UNION
                SELECT oml.source_org_id::text
                FROM org_merge_logs oml
                JOIN player_org po ON po.organisation_id = oml.target_org_id
                WHERE oml.source_org_id IS NOT NULL
            ),
            player_games_raw AS (
                -- opp_key/opp_name priority: home_org_id/away_org_id FIRST —
                -- the reliable, per-club signal set at sync time (migration
                -- 167) for which side of a shared games.id row is OUR
                -- player's club, so the opponent is unambiguously the other
                -- side. opp_org_id/opp_club_name are a single pair of columns
                -- stamped once by whichever club's sync created the shared
                -- row first — for a player whose own club synced SECOND,
                -- those columns hold that OTHER club's perspective, which can
                -- literally equal our own org id (showing our own club as
                -- its own opposition). Only fall back to opp_org_id/
                -- opp_club_name, then team-name matching, when home_org_id/
                -- away_org_id haven't been backfilled yet for this row.
                SELECT
                    pgi.game_id,
                    g.played_at,
                    COALESCE(
                        CASE
                            WHEN g.home_org_id = po.organisation_id THEN COALESCE(g.away_org_id::text, g.away_club)
                            WHEN g.away_org_id = po.organisation_id THEN COALESCE(g.home_org_id::text, g.home_club)
                            ELSE NULL
                        END,
                        g.opp_org_id,
                        CASE
                            WHEN ga.team_name = g.home_team THEN g.away_club
                            WHEN ga.team_name = g.away_team THEN g.home_club
                            ELSE g.opp_club_name
                        END
                    ) AS opp_key,
                    COALESCE(
                        CASE
                            WHEN g.home_org_id = po.organisation_id THEN g.away_club
                            WHEN g.away_org_id = po.organisation_id THEN g.home_club
                            ELSE NULL
                        END,
                        g.opp_club_name,
                        CASE
                            WHEN ga.team_name = g.home_team THEN g.away_club
                            WHEN ga.team_name = g.away_team THEN g.home_club
                            ELSE NULL
                        END
                    ) AS opp_name,
                    -- g.result is ALSO relative to whichever club's sync
                    -- wrote it first (classify_match_result computes it
                    -- against that syncing org's own team) — same
                    -- single-column-can't-hold-two-perspectives issue as
                    -- opp_org_id above. g.winning_team is the actual winning
                    -- team's name (neutral), so it's re-derived against THIS
                    -- player's own org/side rather than trusted as stored.
                    CASE
                        WHEN g.winning_team IS NULL THEN g.result
                        WHEN g.home_org_id = po.organisation_id AND g.winning_team = g.home_team THEN 'WIN'
                        WHEN g.home_org_id = po.organisation_id AND g.winning_team = g.away_team THEN 'LOSS'
                        WHEN g.away_org_id = po.organisation_id AND g.winning_team = g.away_team THEN 'WIN'
                        WHEN g.away_org_id = po.organisation_id AND g.winning_team = g.home_team THEN 'LOSS'
                        WHEN ga.team_name = g.home_team AND g.winning_team = g.home_team THEN 'WIN'
                        WHEN ga.team_name = g.home_team AND g.winning_team = g.away_team THEN 'LOSS'
                        WHEN ga.team_name = g.away_team AND g.winning_team = g.away_team THEN 'WIN'
                        WHEN ga.team_name = g.away_team AND g.winning_team = g.home_team THEN 'LOSS'
                        ELSE g.result
                    END AS result
                FROM player_game_ids pgi
                JOIN v_effective_games g ON g.id = pgi.game_id
                CROSS JOIN player_org po
                LEFT JOIN game_appearances ga ON ga.game_id = pgi.game_id AND ga.player_id = CAST(:pid AS UUID)
                WHERE TRUE{scope_clause}
                  -- A match the player's club left out of its stats (migration 401).
                  AND {_kept_sql("pgi.game_id", "CAST(:pid AS UUID)")}
            ),
            player_games AS (
                -- The club's opposition merges (v9.170.8, `opposition_names`): a merged name
                -- reads as the club it was merged into, under that club's key and name. Applied
                -- after the own-club exclusion, so a merge never brings our own games back.
                SELECT pgr.game_id, pgr.played_at, pgr.result,
                       COALESCE(om.canonical_key, pgr.opp_key) AS opp_key,
                       COALESCE(om.canonical_name, pgr.opp_name) AS opp_name
                FROM player_games_raw pgr
                CROSS JOIN player_org po
                LEFT JOIN opposition_merges om
                       ON om.org_id = po.organisation_id AND om.alias_key = pgr.opp_key
                      AND om.undone_at IS NULL
                WHERE pgr.opp_key IS NULL OR pgr.opp_key NOT IN (SELECT oid FROM excluded_orgs)
            ),
            opp_display AS (
                -- Most recently seen display name for each opp_key.
                SELECT DISTINCT ON (opp_key)
                    opp_key,
                    opp_name AS opposition
                FROM player_games
                WHERE opp_key IS NOT NULL AND opp_name IS NOT NULL
                ORDER BY opp_key, played_at DESC NULLS LAST
            ),
            games_by_opposition AS (
                -- Exclude result=NULL games (abandoned / washed-out / mid-day-one
                -- forfeits where no winner was determined) — a W/L split can
                -- say nothing about a game with no winner.
                --
                -- This comment used to claim CA's own
                -- player_season_stats.matches counter excludes these too. It
                -- does NOT: CA counts a player as having played the moment he
                -- is on the team sheet, washout or not, which is the bug
                -- migration 266 exists to correct. Do not lean on that claim.
                -- The two figures still will not reconcile exactly, because a
                -- game abandoned after play started is a match played (266
                -- keeps it counted) and has no result to file it under here.
                SELECT
                    opp_key,
                    COUNT(*) AS games,
                    COUNT(*) FILTER (WHERE result = 'WIN') AS wins,
                    COUNT(*) FILTER (WHERE result = 'LOSS') AS losses
                FROM player_games
                WHERE opp_key IS NOT NULL
                  AND result IS NOT NULL
                GROUP BY opp_key
            ),
            batting_by_opposition AS (
                SELECT
                    pg.opp_key,
                    COUNT(*) FILTER (WHERE bi.did_not_bat IS NOT TRUE AND bi.runs IS NOT NULL) AS innings,
                    COALESCE(SUM(bi.runs) FILTER (WHERE bi.did_not_bat IS NOT TRUE), 0) AS total_runs,
                    MAX(bi.runs) FILTER (WHERE bi.did_not_bat IS NOT TRUE) AS high_score,
                    -- innings - not outs, the one formula every other average in
                    -- the app uses. This used to also require a non-NULL
                    -- dismissal_type, so an uploaded card whose dismissal column
                    -- was left unread dropped out of the denominator here and
                    -- stayed in it everywhere else, giving one player two
                    -- averages on the same profile.
                    COUNT(*) FILTER (WHERE bi.did_not_bat IS NOT TRUE AND bi.runs IS NOT NULL
                                       AND NOT bi.not_out) AS dismissals
                FROM v_effective_batting_innings bi
                JOIN player_games pg ON pg.game_id = bi.game_id
                WHERE bi.player_id = CAST(:pid AS UUID)
                  AND pg.opp_key IS NOT NULL
                GROUP BY pg.opp_key
            ),
            bowling_by_opposition AS (
                SELECT
                    pg.opp_key,
                    COALESCE(SUM(bs.wickets), 0) AS wickets,
                    COALESCE(SUM(bs.runs), 0) AS bowling_runs,
                    COALESCE(SUM(bs.overs), 0) AS bowling_overs
                FROM v_effective_bowling_spells bs
                JOIN player_games pg ON pg.game_id = bs.game_id
                WHERE bs.player_id = CAST(:pid AS UUID)
                  AND pg.opp_key IS NOT NULL
                GROUP BY pg.opp_key
            ),
            fielding_by_opposition AS (
                SELECT
                    pg.opp_key,
                    COALESCE(SUM(fs.catches), 0) AS catches,
                    COALESCE(SUM(fs.catches_wk), 0) AS catches_wk,
                    COALESCE(SUM(fs.stumpings), 0) AS stumpings
                FROM v_effective_fielding_stats fs
                JOIN player_games pg ON pg.game_id = fs.game_id
                WHERE fs.player_id = CAST(:pid AS UUID)
                  AND pg.opp_key IS NOT NULL
                GROUP BY pg.opp_key
            )
            SELECT
                COALESCE(od.opposition, gbo.opp_key) AS opposition,
                gbo.games,
                gbo.wins,
                gbo.losses,
                COALESCE(bao.innings, 0) AS innings,
                COALESCE(bao.total_runs, 0) AS total_runs,
                ROUND(bao.total_runs::numeric / NULLIF(bao.dismissals, 0), 2) AS batting_average,
                bao.high_score,
                COALESCE(boo.wickets, 0) AS wickets,
                ROUND(boo.bowling_runs::numeric / NULLIF(boo.wickets, 0), 2) AS bowling_average,
                ROUND(boo.bowling_runs::numeric / NULLIF(boo.bowling_overs, 0), 2) AS economy,
                COALESCE(fo.catches, 0) AS total_catches,
                COALESCE(fo.catches_wk, 0) AS catches_wk,
                COALESCE(fo.catches - fo.catches_wk, 0) AS catches_non_wk,
                COALESCE(fo.stumpings, 0) AS stumpings
            FROM games_by_opposition gbo
            LEFT JOIN opp_display od ON od.opp_key = gbo.opp_key
            LEFT JOIN batting_by_opposition bao ON bao.opp_key = gbo.opp_key
            LEFT JOIN bowling_by_opposition boo ON boo.opp_key = gbo.opp_key
            LEFT JOIN fielding_by_opposition fo ON fo.opp_key = gbo.opp_key
            ORDER BY gbo.games DESC
        """),
        params,
    )
    return [dict(r) for r in result.mappings()]


async def get_player_by_venue(
    session: AsyncSession, player_id: str, scope: Optional[GradeScope] = None
) -> list[dict]:
    scope_clause = scope.clause("g.grade_id") if _scoped(scope) else ""
    params: dict = {"pid": player_id}
    scope_clause += await _club_game_clause(session, player_id, params)
    if _scoped(scope):
        scope.bind(params)
    # The ground as the player's club reads it (its venue merges, services/venue_names).
    _ORG = "(SELECT p0.organisation_id FROM players p0 WHERE p0.id = CAST(:pid AS UUID))"
    _V = venue_sql("g.venue", _ORG, game_id="g.id")
    _RAW = raw_venue_sql("g.venue", _ORG, game_id="g.id")
    result = await session.execute(
        text(f"""
            WITH player_game_ids AS (
                -- Same union as per-opposition: synced via appearances + manual via per-innings tables.
                SELECT ga.game_id FROM game_appearances ga WHERE ga.player_id = CAST(:pid AS UUID)
                  AND {_APPEARANCE_PLAYED}
                UNION
                SELECT manual_game_id AS game_id FROM manual_batting_innings WHERE player_id = CAST(:pid AS UUID)
                UNION
                SELECT manual_game_id AS game_id FROM manual_bowling_spells WHERE player_id = CAST(:pid AS UUID)
                UNION
                SELECT manual_game_id AS game_id FROM manual_fielding_stats WHERE player_id = CAST(:pid AS UUID)
            ),
            games_by_venue AS (
                -- Same NULL-result exclusion as games_by_opposition: keeps the
                -- venue sum aligned with the career total. Abandoned games are
                -- still recorded but don't show up in venue/opposition counts.
                SELECT
                    {_V} AS venue,
                    COUNT(*) AS games,
                    COUNT(*) FILTER (WHERE g.result = 'WIN') AS wins,
                    COUNT(*) FILTER (WHERE g.result = 'LOSS') AS losses
                FROM player_game_ids pgi
                JOIN v_effective_games g ON g.id = pgi.game_id
                WHERE {_RAW} IS NOT NULL
                  AND g.result IS NOT NULL
                  {scope_clause}
                GROUP BY {_V}
            ),
            batting_by_venue AS (
                SELECT
                    {_V} AS venue,
                    COUNT(*) FILTER (WHERE bi.did_not_bat IS NOT TRUE AND bi.runs IS NOT NULL) AS innings,
                    COALESCE(SUM(bi.runs) FILTER (WHERE bi.did_not_bat IS NOT TRUE), 0) AS total_runs,
                    MAX(bi.runs) FILTER (WHERE bi.did_not_bat IS NOT TRUE) AS high_score,
                    -- innings - not outs, the one formula every other average in
                    -- the app uses. This used to also require a non-NULL
                    -- dismissal_type, so an uploaded card whose dismissal column
                    -- was left unread dropped out of the denominator here and
                    -- stayed in it everywhere else, giving one player two
                    -- averages on the same profile.
                    COUNT(*) FILTER (WHERE bi.did_not_bat IS NOT TRUE AND bi.runs IS NOT NULL
                                       AND NOT bi.not_out) AS dismissals
                FROM v_effective_batting_innings bi
                JOIN v_effective_games g ON g.id = bi.game_id
                WHERE bi.player_id = CAST(:pid AS UUID)
                  AND {_RAW} IS NOT NULL
                  {scope_clause}
                GROUP BY {_V}
            ),
            bowling_by_venue AS (
                SELECT
                    {_V} AS venue,
                    COALESCE(SUM(bs.wickets), 0) AS wickets,
                    COALESCE(SUM(bs.runs), 0) AS bowling_runs,
                    COALESCE(SUM(bs.overs), 0) AS bowling_overs
                FROM v_effective_bowling_spells bs
                JOIN v_effective_games g ON g.id = bs.game_id
                WHERE bs.player_id = CAST(:pid AS UUID)
                  AND {_RAW} IS NOT NULL
                  {scope_clause}
                GROUP BY {_V}
            ),
            fielding_by_venue AS (
                SELECT
                    {_V} AS venue,
                    COALESCE(SUM(fs.catches), 0) AS catches,
                    COALESCE(SUM(fs.catches_wk), 0) AS catches_wk,
                    COALESCE(SUM(fs.stumpings), 0) AS stumpings
                FROM v_effective_fielding_stats fs
                JOIN v_effective_games g ON g.id = fs.game_id
                WHERE fs.player_id = CAST(:pid AS UUID)
                  AND {_RAW} IS NOT NULL
                  {scope_clause}
                GROUP BY {_V}
            )
            SELECT
                gv.venue,
                gv.games,
                gv.wins,
                gv.losses,
                COALESCE(bav.innings, 0) AS innings,
                COALESCE(bav.total_runs, 0) AS total_runs,
                ROUND(bav.total_runs::numeric / NULLIF(bav.dismissals, 0), 2) AS batting_average,
                bav.high_score,
                COALESCE(bov.wickets, 0) AS wickets,
                ROUND(bov.bowling_runs::numeric / NULLIF(bov.wickets, 0), 2) AS bowling_average,
                ROUND(bov.bowling_runs::numeric / NULLIF(bov.bowling_overs, 0), 2) AS economy,
                COALESCE(fv.catches, 0) AS total_catches,
                COALESCE(fv.catches_wk, 0) AS catches_wk,
                COALESCE(fv.catches - fv.catches_wk, 0) AS catches_non_wk,
                COALESCE(fv.stumpings, 0) AS stumpings
            FROM games_by_venue gv
            LEFT JOIN batting_by_venue bav ON bav.venue = gv.venue
            LEFT JOIN bowling_by_venue bov ON bov.venue = gv.venue
            LEFT JOIN fielding_by_venue fv ON fv.venue = gv.venue
            ORDER BY gv.games DESC
        """),
        params,
    )
    return [dict(r) for r in result.mappings()]


async def _club_results(
    session: AsyncSession,
    org_id: str,
    season_ids: Optional[list] = None,
    grade_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> dict:
    """W/L/D and win-rate over the org's own completed games.

    A game is 'ours' if we're recorded as home_org_id/away_org_id on the row
    (the reliable per-club signal for a shared games.id row between two
    both-synced clubs — see migration 167), or the game's own grade belongs
    to our org, or one of our players has a recorded appearance in it, or
    it's a manual game we created (checked via the view's own
    `organisation_id`, migration 169 — a bare `g.source = 'manual'` used to
    mean ANY club's manual game counted as "ours", a cross-club leak in the
    W/L/D headline) — mirrors ``get_org_results`` so the headline matches
    the results list. grades are LEFT JOINed (not INNER) so a shared game
    whose grade_id belongs to the OTHER club (whichever synced it first)
    still counts — an INNER JOIN gated on s.organisation_id would otherwise
    silently exclude it regardless of the appearance check; season is
    likewise joined off the view's own `season_id` rather than via
    grade->season, so a manual game with no grade (the upload form allows
    "— none —" for Grade) still resolves its season for the season_ids
    filter. NOT matching the org's name against the free-text
    home_team/away_team CA supplies, which silently zeroed every game for a
    club whose CA-recorded team text doesn't literally contain the org's
    first name-token (e.g. a hyphenated name like "Bayswater-Postels" where
    CA spells it differently). Reads ``v_effective_games`` (so it
    self-corrects with the cross-club views) and replaces the retired
    PlayHQ Partner win/loss override.
    """
    # The rule above lives in club_grades.club_game_ids: resolved first and bound, so this reads the club's own
    # games and not every game on the platform.
    clauses = [club_game_ids_clause()]
    params: dict = {"org_id": org_id, "club_game_ids": await club_game_ids(session, org_id)}
    if grade_id:
        clauses.append("""(
            gr.id = CAST(:grade_id AS UUID)
            OR (gr.grassroots_id IS NOT NULL AND gr.grassroots_id = (
                SELECT grassroots_id FROM grades WHERE id = CAST(:grade_id AS UUID)
            ))
        )""")
        params["grade_id"] = grade_id
    elif season_ids:
        clauses.append("""(
            s.id = ANY(:sids)
            OR (s.grassroots_id IS NOT NULL AND s.grassroots_id IN (
                SELECT grassroots_id FROM seasons WHERE id = ANY(:sids) AND grassroots_id IS NOT NULL
            ))
        )""")
        params["sids"] = season_ids

    # Grade-type / match-type scope. A picked grade beats the CATEGORY half, the
    # same rule the leaderboards follow, but keeps the match type.
    eff = scope.formats_only() if (scope is not None and grade_id) else scope
    if _scoped(eff):
        clauses.append(eff.clause("g.grade_id").removeprefix(" AND ").strip())
        eff.bind(params)

    # g.result is ALSO relative to whichever club's sync wrote it first
    # (classify_match_result computes it against that syncing org's own
    # team) — the same single-column-can't-hold-two-perspectives issue
    # opp_org_id had. g.winning_team is the actual winning team's name
    # (neutral, not org-relative), so effective_result re-derives WIN/LOSS
    # against OUR home/away side instead of trusting g.result as stored —
    # falling back to g.result when winning_team is NULL (a symmetric
    # draw/tie/no-result, or a row where home_org_id/away_org_id can't place
    # either side, e.g. not yet backfilled).
    row = dict(
        (
            await session.execute(
                text(
                    f"""
            SELECT
                COUNT(*) FILTER (WHERE effective_result IS NOT NULL)         AS total,
                COUNT(*) FILTER (WHERE effective_result = 'WIN')            AS wins,
                COUNT(*) FILTER (WHERE effective_result = 'LOSS')           AS losses,
                COUNT(*) FILTER (WHERE effective_result IN ('DRAW', 'TIE')) AS draws
            FROM (
                SELECT
                    CASE
                        WHEN g.winning_team IS NULL THEN g.result
                        WHEN g.home_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.home_team THEN 'WIN'
                        WHEN g.home_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.away_team THEN 'LOSS'
                        WHEN g.away_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.away_team THEN 'WIN'
                        WHEN g.away_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.home_team THEN 'LOSS'
                        ELSE g.result
                    END AS effective_result
                FROM v_effective_games g
                LEFT JOIN grades gr ON gr.id = g.grade_id
                LEFT JOIN seasons s ON s.id = g.season_id
                WHERE {' AND '.join(clauses)}
            ) sub
        """
                ),
                params,
            )
        ).mappings().first()
        or {}
    )
    total = int(row.get("total") or 0)
    wins = int(row.get("wins") or 0)
    return {
        "total_games": total,
        "wins": wins,
        "losses": int(row.get("losses") or 0),
        "draws": int(row.get("draws") or 0),
        "win_rate": round(wins / total * 100, 1) if total else 0,
    }


async def get_club_summary(
    session: AsyncSession,
    org_id: str,
    season_id: Optional[str] = None,
    grade_id: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> dict:
    base = {
        "total_games": 0,
        "wins": 0,
        "losses": 0,
        "draws": 0,
        "win_rate": 0,
        "total_runs": 0,
        "total_wickets": 0,
        "highest_score": 0,
        "total_players": 0,
        "seasons": 0,
    }

    # When a specific grade is selected, the headline runs/wickets/players must
    # come from the per-game tables (batting_innings / bowling_spells /
    # fielding_stats joined to games.grade_id). The aggregate
    # player_season_stats feed is participant-level / whole-club and carries no
    # grade dimension, so filtering it by grade is impossible — it would just
    # return the whole-club totals unchanged. This mirrors the grade_id branch
    # of the batting / bowling leaderboards (g.grade_id = :grade_id), so the
    # headline matches the Top Batters / Top Bowlers lists shown beside it.
    # A grade is season-specific, so season_id is implied by the grade.
    if grade_id:
        # A picked grade beats the CATEGORY half of the scope, but Match Type
        # still applies inside it — that grade routinely plays more than one
        # format, which is the whole reason the filter is per fixture.
        fmt_scope = scope.formats_only() if scope is not None else None
        fmt_clause = fmt_scope.format_clause("g") if _scoped(fmt_scope) else ""
        fmt_params: dict = {"org_id": org_id, "grade_id": grade_id}
        if _scoped(fmt_scope):
            fmt_scope.bind(fmt_params)
        res = await session.execute(
            text(f"""
                WITH gg AS (
                    SELECT g.id FROM v_effective_games g
                    WHERE g.grade_id = CAST(:grade_id AS UUID){fmt_clause}
                ),
                bat AS (
                    SELECT bi.player_id, bi.runs
                    FROM v_effective_batting_innings bi
                    JOIN gg ON gg.id = bi.game_id
                    JOIN players p ON p.id = bi.player_id
                        AND p.organisation_id = CAST(:org_id AS UUID)
                    WHERE NOT COALESCE(bi.did_not_bat, FALSE)
                      AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
                ),
                bowl AS (
                    SELECT bs.player_id, bs.wickets
                    FROM v_effective_bowling_spells bs
                    JOIN gg ON gg.id = bs.game_id
                    JOIN players p ON p.id = bs.player_id
                        AND p.organisation_id = CAST(:org_id AS UUID)
                ),
                fld AS (
                    SELECT fs.player_id
                    FROM v_effective_fielding_stats fs
                    JOIN gg ON gg.id = fs.game_id
                    JOIN players p ON p.id = fs.player_id
                        AND p.organisation_id = CAST(:org_id AS UUID)
                    WHERE NOT fs.sub_only
                )
                SELECT
                    (SELECT COALESCE(SUM(runs), 0) FROM bat)     AS total_runs,
                    (SELECT MAX(runs) FROM bat)                  AS highest_score,
                    (SELECT COALESCE(SUM(wickets), 0) FROM bowl) AS total_wickets,
                    (SELECT COUNT(*) FROM (
                        SELECT player_id FROM bat
                        UNION SELECT player_id FROM bowl
                        UNION SELECT player_id FROM fld
                     ) u)                                        AS total_players
            """),
            fmt_params,
        )
        row = dict(res.mappings().first() or {})
        base.update({
            "total_runs": int(row.get("total_runs") or 0),
            "total_wickets": int(row.get("total_wickets") or 0),
            "highest_score": int(row.get("highest_score") or 0),
            "total_players": int(row.get("total_players") or 0),
            "seasons": 1,
        })
        base.update(await _club_results(session, org_id, grade_id=grade_id, scope=fmt_scope))
        return base

    season_ids = await resolve_season_filter(session, org_id, season_id, include_shared=True)

    # A grade-type or match-type filter is only answerable from the per-innings
    # scorecards: CA's season aggregates carry no grade at all (the `api` branch
    # of v_effective_player_season_stats hardcodes grade_id NULL), so filtering
    # them by grade would silently return the whole club's totals under a
    # filtered heading. An active scope therefore switches source, the same
    # trade the leaderboards and career totals already make.
    if _scoped(scope):
        params = {"org_id": org_id}
        game_season_clause = ""
        if season_ids:
            game_season_clause = " AND g.season_id = ANY(:season_ids)"
            params["season_ids"] = season_ids
        scope.bind(params)
        res = await session.execute(
            text(f"""
                WITH gg AS (
                    SELECT g.id, g.season_id FROM v_effective_games g
                    WHERE (
                        g.organisation_id = CAST(:org_id AS UUID)
                        OR g.home_org_id = CAST(:org_id AS UUID)
                        OR g.away_org_id = CAST(:org_id AS UUID)
                        OR EXISTS (
                            SELECT 1 FROM grades gr JOIN seasons s ON s.id = gr.season_id
                            WHERE gr.id = g.grade_id AND s.organisation_id = CAST(:org_id AS UUID)
                        )
                    ){game_season_clause}{scope.clause("g.grade_id")}
                ),
                bat AS (
                    SELECT bi.player_id, bi.runs
                    FROM v_effective_batting_innings bi
                    JOIN gg ON gg.id = bi.game_id
                    JOIN players p ON p.id = bi.player_id
                        AND p.organisation_id = CAST(:org_id AS UUID)
                    WHERE NOT COALESCE(bi.did_not_bat, FALSE)
                      AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
                ),
                bowl AS (
                    SELECT bs.player_id, bs.wickets
                    FROM v_effective_bowling_spells bs
                    JOIN gg ON gg.id = bs.game_id
                    JOIN players p ON p.id = bs.player_id
                        AND p.organisation_id = CAST(:org_id AS UUID)
                ),
                fld AS (
                    SELECT fs.player_id
                    FROM v_effective_fielding_stats fs
                    JOIN gg ON gg.id = fs.game_id
                    JOIN players p ON p.id = fs.player_id
                        AND p.organisation_id = CAST(:org_id AS UUID)
                    WHERE NOT fs.sub_only
                )
                SELECT
                    (SELECT COALESCE(SUM(runs), 0) FROM bat)     AS total_runs,
                    (SELECT MAX(runs) FROM bat)                  AS highest_score,
                    (SELECT COALESCE(SUM(wickets), 0) FROM bowl) AS total_wickets,
                    (SELECT COUNT(DISTINCT season_id) FROM gg)   AS seasons,
                    (SELECT COUNT(*) FROM (
                        SELECT player_id FROM bat
                        UNION SELECT player_id FROM bowl
                        UNION SELECT player_id FROM fld
                     ) u)                                        AS total_players
            """),
            params,
        )
        row = dict(res.mappings().first() or {})
        base.update({
            "total_runs": int(row.get("total_runs") or 0),
            "total_wickets": int(row.get("total_wickets") or 0),
            "highest_score": int(row.get("highest_score") or 0),
            "total_players": int(row.get("total_players") or 0),
            "seasons": int(row.get("seasons") or 0),
        })
        base.update(await _club_results(session, org_id, season_ids=season_ids, scope=scope))
        return base

    # The club's own players go in as a bound array so the planner narrows the
    # season view up front. Joined to `players` alone it built the view for every
    # club on the platform (374k rows, 45s for a big club) and kept 1.5% of it.
    where = "WHERE p.organisation_id = :org_id AND pss.player_id = ANY(CAST(:club_player_ids AS uuid[]))"
    params: dict = {"org_id": org_id, "club_player_ids": await _club_player_ids(session, org_id)}
    if season_ids:
        where += " AND pss.season_id = ANY(:season_ids)"
        params["season_ids"] = season_ids

    res = await session.execute(
        text(f"""
            SELECT
                COUNT(DISTINCT pss.season_id) AS seasons,
                COUNT(DISTINCT pss.player_id) AS total_players,
                SUM(pss.runs) AS total_runs,
                SUM(pss.wickets) AS total_wickets,
                MAX(pss.high_score) AS highest_score
            FROM v_effective_player_season_stats pss
            JOIN players p ON p.id = pss.player_id
            {where}
        """),
        params
    )
    row = dict(res.mappings().first() or {})
    base.update({
        "total_runs": int(row.get("total_runs") or 0),
        "total_wickets": int(row.get("total_wickets") or 0),
        "highest_score": int(row.get("highest_score") or 0),
        "total_players": int(row.get("total_players") or 0),
        "seasons": int(row.get("seasons") or 0),
    })
    base.update(await _club_results(session, org_id, season_ids=season_ids))
    return base


async def get_game_partnerships(session: AsyncSession, game_id: str, org_id: str | None = None) -> list[dict]:
    # batterN_name falls through display-override → real name → the raw GR
    # name stored for a fill-in/redacted participant (pt.batterN_name, added
    # migration 147) — same COALESCE chain get_game_fall_of_wickets already
    # uses. The caller (games.py) decides whether to keep or strip that
    # fallback name based on the club's include_fill_ins_in_stats setting.
    # p.organisation_id scoping (same reasoning as get_game_fall_of_wickets,
    # see its own comment) stops an opposition batter from being misattributed
    # to one of our own players who happens to share a participant GUID with
    # them. A row that loses its link this way and has no stored fallback
    # name (an old row that predates the fallback column) shows as "Unknown"
    # on the frontend — a real gap, but a truthful one, unlike showing the
    # wrong person's name.
    result = await session.execute(
        text("""
            SELECT
                pt.wicket_number,
                pt.innings_number,
                pt.runs,
                pt.balls,
                pt.batter1_runs,
                pt.batter2_runs,
                p1.id::text AS batter1_id,
                p2.id::text AS batter2_id,
                COALESCE(p1.display_name_override, p1.name, pt.batter1_name) AS batter1_name,
                COALESCE(p2.display_name_override, p2.name, pt.batter2_name) AS batter2_name,
                -- A stand no wicket ended (a retirement or the end of the innings), migration 389.
                COALESCE(pt.is_unbroken, FALSE) AS is_unbroken
            -- The card copy: a match the club left out of its stats still shows whole (migration 401).
            FROM v_card_partnerships pt
            LEFT JOIN players p1 ON p1.id = pt.batter1_id
                AND (CAST(:org_id AS uuid) IS NULL OR p1.organisation_id = CAST(:org_id AS uuid))
            LEFT JOIN players p2 ON p2.id = pt.batter2_id
                AND (CAST(:org_id AS uuid) IS NULL OR p2.organisation_id = CAST(:org_id AS uuid))
            WHERE pt.game_id = :gid
            ORDER BY pt.innings_number, pt.wicket_number, pt.id
        """),
        {"gid": game_id, "org_id": org_id},
    )
    return [dict(r) for r in result.mappings()]


# A batting or bowling average is only ranked among players with enough innings or wickets behind it,
# the same bar the collectable cards use for their rarity, so one good afternoon cannot top a board.
RANK_MIN_BAT_INNINGS = 10
RANK_MIN_BOWL_WICKETS = 10
RANK_KEYS = ("matches_rank", "runs_rank", "bat_avg_rank", "wickets_rank", "bowl_avg_rank", "dismissals_rank", "catches_rank")


async def get_player_rankings(
    session: AsyncSession,
    player_id: str,
    org_id: str,
    season_id: Optional[str] = None,
) -> dict:
    """The player's club rank for matches, runs, batting average, wickets, bowling average, dismissals and
    catches. A key is None when the player is outside the top 100, has none of that figure, or (an average)
    has not reached the minimum innings or wickets."""
    season_ids = await resolve_season_filter(session, org_id, season_id)
    season_clause = " AND pss.season_id = ANY(:season_ids)" if season_ids else ""
    params: dict = {"org_id": org_id, "player_id": player_id,
                    "min_inn": RANK_MIN_BAT_INNINGS, "min_wk": RANK_MIN_BOWL_WICKETS}
    if season_ids:
        params["season_ids"] = season_ids

    result = await session.execute(
        text(f"""
            WITH agg AS (
                SELECT pss.player_id,
                       COALESCE(SUM(pss.matches), 0) AS m,
                       COALESCE(SUM(pss.runs), 0) AS runs,
                       COALESCE(SUM(pss.batting_innings), 0) AS inn,
                       COALESCE(SUM(pss.not_outs), 0) AS nos,
                       COALESCE(SUM(pss.wickets), 0) AS wk,
                       COALESCE(SUM(pss.runs_conceded), 0) AS conceded,
                       COALESCE(SUM(pss.catches), 0) AS catches,
                       COALESCE(SUM(pss.catches + pss.run_outs + pss.stumpings), 0) AS dism
                FROM v_effective_player_season_stats pss
                JOIN players p ON p.id = pss.player_id
                -- The array is what limits the view to this club's players. The join on its own
                -- cannot: Postgres will not push a join condition into the view's grouped
                -- rollups, so without it every re-sourced and typed game on the platform was
                -- rolled up first and then thrown away (19s against 1.4s on a 6,000-player
                -- test platform). The join stays for the club check and the name columns.
                WHERE pss.player_id = ANY(ARRAY(SELECT id FROM players WHERE organisation_id = :org_id))
                  AND p.organisation_id = :org_id{season_clause}
                GROUP BY pss.player_id
            ),
            flagged AS (
                SELECT *,
                       (inn >= :min_inn AND inn - nos > 0 AND runs > 0) AS bat_ok,
                       (wk >= :min_wk) AS bowl_ok
                FROM agg
            ),
            ranked AS (
                SELECT player_id,
                       m, runs, wk, catches, dism,
                       RANK() OVER (ORDER BY m DESC) AS matches_rank,
                       RANK() OVER (ORDER BY runs DESC) AS runs_rank,
                       RANK() OVER (ORDER BY wk DESC) AS wickets_rank,
                       RANK() OVER (ORDER BY catches DESC) AS catches_rank,
                       RANK() OVER (ORDER BY dism DESC) AS dismissals_rank,
                       bat_ok, bowl_ok,
                       RANK() OVER (PARTITION BY bat_ok
                                    ORDER BY runs::numeric / NULLIF(inn - nos, 0) DESC NULLS LAST) AS bat_avg_rank,
                       RANK() OVER (PARTITION BY bowl_ok
                                    ORDER BY conceded::numeric / NULLIF(wk, 0) ASC NULLS LAST) AS bowl_avg_rank
                FROM flagged
            )
            SELECT
                CASE WHEN m > 0 AND matches_rank <= 100 THEN matches_rank END AS matches_rank,
                CASE WHEN runs > 0 AND runs_rank <= 100 THEN runs_rank END AS runs_rank,
                CASE WHEN bat_ok AND bat_avg_rank <= 100 THEN bat_avg_rank END AS bat_avg_rank,
                CASE WHEN wk > 0 AND wickets_rank <= 100 THEN wickets_rank END AS wickets_rank,
                CASE WHEN bowl_ok AND bowl_avg_rank <= 100 THEN bowl_avg_rank END AS bowl_avg_rank,
                CASE WHEN dism > 0 AND dismissals_rank <= 100 THEN dismissals_rank END AS dismissals_rank,
                CASE WHEN catches > 0 AND catches_rank <= 100 THEN catches_rank END AS catches_rank
            FROM ranked WHERE player_id = :player_id
        """),
        params,
    )
    row = result.mappings().first()
    return {k: (row[k] if row else None) for k in RANK_KEYS}


async def _sirs_base_clauses(session, org_id, season_id, grade_name, finals_only, params, captain_only=False, stat_alias='bi', scope=None):
    """Return (season_clause, finals_clause, grade_clause, captain_join) strings and mutate params.

    The grade-category scope rides along in `grade_clause`, which every SIRS
    query already interpolates — these are all per-game queries, so the filter
    needs no alternate source the way the leaderboards do. A named grade wins
    over the category default, same rule as the leaderboards.
    """
    season_clause = ""
    season_ids = await resolve_season_filter(session, org_id, season_id, include_shared=True) if season_id else None
    if season_ids:
        params["season_ids"] = season_ids
        season_clause = " AND s.id = ANY(:season_ids)"
    finals_clause = " AND g.is_final = TRUE" if finals_only else ""
    grade_clause = ""
    if grade_name:
        params["grade_name"] = grade_name
        grade_clause = f" AND {_GRADE_MATCH}"
    elif _scoped(scope):
        grade_clause = scope.clause("g.grade_id")
        scope.bind(params)
    captain_join = (f" JOIN v_game_roles gap ON gap.game_id = {stat_alias}.game_id AND gap.player_id = {stat_alias}.player_id AND gap.is_captain = TRUE" if captain_only else "")
    return season_clause, finals_clause, grade_clause, captain_join


def _sirs_stringify(rows):
    out = []
    for r in rows:
        d = dict(r)
        d["player_id"] = str(d["player_id"])
        if d.get("performances") is None:
            d["performances"] = []
        out.append(d)
    return out


async def get_sirs_batting(
    session: AsyncSession,
    org_id: str,
    season_id: Optional[str] = None,
    grade_name: Optional[str] = None,
    finals_only: Optional[bool] = None,
    limit: int = 200,
    captain_only: Optional[bool] = None,
    gender: Optional[str] = None,
    overseas: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    params: dict = {"org_id": org_id, "limit": limit}
    season_clause, finals_clause, grade_clause, captain_join = await _sirs_base_clauses(session, org_id, season_id, grade_name, finals_only, params, captain_only=bool(captain_only), stat_alias='bi', scope=scope)
    gender_clause = f" AND p.gender = :gender" if gender else ""
    overseas_clause = " AND p.is_overseas = TRUE" if overseas == "only" else (" AND (p.is_overseas IS NULL OR p.is_overseas = FALSE)" if overseas == "exclude" else "")
    if gender:
        params["gender"] = gender
    result = await session.execute(text(f"""
        SELECT
            p.id AS player_id,
            COALESCE(p.display_name_override, p.name) AS name,
            COUNT(*) AS century_count,
            json_agg(json_build_object(
                'runs', bi.runs,
                'not_out', bi.not_out,
                'game_id', g.id,
                'grade', COALESCE(gr.display_name_override, gr.name),
                'season', s.name,
                'date', g.played_at
            ) ORDER BY bi.runs DESC) AS performances
        FROM v_effective_batting_innings bi
        JOIN v_effective_games g ON g.id = bi.game_id
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        JOIN players p ON p.id = bi.player_id{captain_join}
        WHERE p.organisation_id = CAST(:org_id AS UUID)
          AND {_OURS_GAMES}
          AND bi.runs >= 100
          AND NOT COALESCE(bi.did_not_bat, FALSE)
          AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb'){season_clause}{finals_clause}{grade_clause}{gender_clause}{overseas_clause}
        GROUP BY p.id, COALESCE(p.display_name_override, p.name)
        ORDER BY century_count DESC NULLS LAST
        LIMIT :limit
    """), params)
    return _sirs_stringify(result.mappings())


async def get_sirs_bowling_innings(
    session: AsyncSession,
    org_id: str,
    season_id: Optional[str] = None,
    grade_name: Optional[str] = None,
    finals_only: Optional[bool] = None,
    limit: int = 200,
    captain_only: Optional[bool] = None,
    gender: Optional[str] = None,
    overseas: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    params: dict = {"org_id": org_id, "limit": limit}
    season_clause, finals_clause, grade_clause, captain_join = await _sirs_base_clauses(session, org_id, season_id, grade_name, finals_only, params, captain_only=bool(captain_only), stat_alias='bs', scope=scope)
    gender_clause = f" AND p.gender = :gender" if gender else ""
    overseas_clause = " AND p.is_overseas = TRUE" if overseas == "only" else (" AND (p.is_overseas IS NULL OR p.is_overseas = FALSE)" if overseas == "exclude" else "")
    if gender:
        params["gender"] = gender
    result = await session.execute(text(f"""
        SELECT
            p.id AS player_id,
            COALESCE(p.display_name_override, p.name) AS name,
            COUNT(*) AS haul_count,
            json_agg(json_build_object(
                'wickets', bs.wickets,
                'runs', bs.runs,
                'overs', bs.overs,
                'game_id', g.id,
                'grade', COALESCE(gr.display_name_override, gr.name),
                'season', s.name,
                'date', g.played_at
            ) ORDER BY bs.wickets DESC, bs.runs ASC) AS performances
        FROM v_effective_bowling_spells bs
        JOIN v_effective_games g ON g.id = bs.game_id
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        JOIN players p ON p.id = bs.player_id{captain_join}
        WHERE p.organisation_id = CAST(:org_id AS UUID)
          AND {_OURS_GAMES}
          AND bs.wickets >= 7{season_clause}{finals_clause}{grade_clause}{gender_clause}{overseas_clause}
        GROUP BY p.id, COALESCE(p.display_name_override, p.name)
        ORDER BY haul_count DESC NULLS LAST
        LIMIT :limit
    """), params)
    return _sirs_stringify(result.mappings())


async def get_sirs_bowling_match(
    session: AsyncSession,
    org_id: str,
    season_id: Optional[str] = None,
    grade_name: Optional[str] = None,
    finals_only: Optional[bool] = None,
    limit: int = 200,
    captain_only: Optional[bool] = None,
    gender: Optional[str] = None,
    overseas: Optional[str] = None,
    scope: Optional[GradeScope] = None,
) -> list[dict]:
    params: dict = {"org_id": org_id, "limit": limit}
    season_clause, finals_clause, grade_clause, captain_join = await _sirs_base_clauses(session, org_id, season_id, grade_name, finals_only, params, captain_only=bool(captain_only), stat_alias='bs', scope=scope)
    gender_clause = f" AND p.gender = :gender" if gender else ""
    overseas_clause = " AND p.is_overseas = TRUE" if overseas == "only" else (" AND (p.is_overseas IS NULL OR p.is_overseas = FALSE)" if overseas == "exclude" else "")
    if gender:
        params["gender"] = gender
    result = await session.execute(text(f"""
        WITH match_totals AS (
            SELECT
                bs.player_id,
                bs.game_id,
                SUM(bs.wickets) AS total_wickets,
                SUM(bs.runs)    AS total_runs
            FROM v_effective_bowling_spells bs
            JOIN v_effective_games g ON g.id = bs.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            JOIN players p ON p.id = bs.player_id{captain_join}
            WHERE p.organisation_id = CAST(:org_id AS UUID)
              AND {_OURS_GAMES}{season_clause}{finals_clause}{grade_clause}{gender_clause}{overseas_clause}
            GROUP BY bs.player_id, bs.game_id
            HAVING SUM(bs.wickets) >= 10
        )
        SELECT
            p.id AS player_id,
            COALESCE(p.display_name_override, p.name) AS name,
            COUNT(*) AS haul_count,
            json_agg(json_build_object(
                'wickets', mt.total_wickets,
                'runs', mt.total_runs,
                'game_id', g.id,
                'grade', COALESCE(gr.display_name_override, gr.name),
                'season', s.name,
                'date', g.played_at
            ) ORDER BY mt.total_wickets DESC, mt.total_runs ASC) AS performances
        FROM match_totals mt
        JOIN players p ON p.id = mt.player_id
        JOIN v_effective_games g ON g.id = mt.game_id
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        GROUP BY p.id, COALESCE(p.display_name_override, p.name)
        ORDER BY haul_count DESC NULLS LAST
        LIMIT :limit
    """), params)
    return _sirs_stringify(result.mappings())
