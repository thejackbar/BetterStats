"""BetterImport reconciler — derive the non-GR remainder of a club's upload.

A club uploads its own historical summaries (``imported_stats``). Those overlap
with the Grassroots (GR) data we already hold, so we must never simply add them.
This module derives, per player, only the part of the club's figures that GR
does NOT already provide, and writes it to ``import_effective_deltas`` (read by
the effective view's ``'import'`` branch).

The rule the user chose: **GR wins per season, a career-level residual catches
the gap.**

  * For each season the club gives: if GR already has that (player, season), the
    imported season is dropped (GR's richer per-game detail wins). Otherwise it's
    emitted as a season delta.
  * One career residual per player = ``max(0, club_total − GR − emitted)``.

Because the only thing ever added to GR is ``max(0, club − GR)``, the career sum
is pinned to the club's stated total and can't exceed it (Wayne Giles → 473, not
698). ``reconcile_imported_totals`` runs on commit AND as the final pass of every
org sync, so the residual auto-shrinks as GR coverage grows — no re-import.

A sheet can also say it STOPS at a season (a club history book that ends with
2004/05): ``import_batches.through_year``. Such a sheet is a career as at that
season, not as at today, so it is compared only against the online data up to
and including that season, and whatever the online sources hold after it is
added on top untouched. Without that, a player whose online record starts in
2012 would swallow a 2004/05 book whole (online total > book total, residual 0).

The arithmetic core (``reconcile_player`` and friends) is pure and DB-free so it
can be exercised headless — see ``scripts/verify_import_reconcile.py``.
"""

from decimal import Decimal
from typing import Optional


# Count metrics reconciled by ``max(0, club − gr − emitted)``. High score and
# best bowling are carried (not summed) so the view's MAX() surfaces them;
# averages/SR/economy are derived on read and never stored here.
COUNT_METRICS = (
    "matches", "batting_innings", "runs", "not_outs", "balls_faced",
    "fifties", "hundreds", "ducks", "fours", "sixes",
    "bowling_innings", "wickets", "bowling_balls", "runs_conceded", "maidens",
    "five_wicket_innings", "wides", "no_balls",
    "catches", "catches_wk", "run_outs", "stumpings",
)

# A career residual is only worth emitting if one of these is positive.
_MEANINGFUL = ("matches", "runs", "batting_innings", "wickets", "bowling_innings", "catches")


# ── pure arithmetic core (no DB) ─────────────────────────────────────────────


def balls_to_overs(balls) -> Decimal:
    """62 balls → Decimal('10.2') (cricket notation: 10 overs, 2 balls)."""
    balls = max(0, int(balls or 0))
    o, b = divmod(balls, 6)
    return Decimal(f"{o}.{b}")


def _max_opt(a, b):
    """Larger of two optionals, ignoring None."""
    if a is None:
        return b
    if b is None:
        return a
    return a if a >= b else b


def _blank():
    acc = {k: 0 for k in COUNT_METRICS}
    acc["high_score"] = None
    acc["is_hs_not_out"] = False
    acc["best_bowling_wickets"] = None
    acc["best_bowling_figures"] = None
    return acc


def accumulate(acc: Optional[dict], m: dict) -> dict:
    """Sum count metrics; keep the max high-score / best-bowling (with its flag).

    The 'club total' for a player is the accumulation of all their import rows;
    GR totals accumulate the player's GR season rows the same way.
    """
    if acc is None:
        acc = _blank()
    for k in COUNT_METRICS:
        acc[k] = (acc.get(k, 0) or 0) + (m.get(k, 0) or 0)
    hs = m.get("high_score")
    if hs is not None and (acc["high_score"] is None or hs > acc["high_score"]):
        acc["high_score"] = hs
        acc["is_hs_not_out"] = bool(m.get("is_hs_not_out") or False)
    bw = m.get("best_bowling_wickets")
    if bw is not None and (acc["best_bowling_wickets"] is None or bw > acc["best_bowling_wickets"]):
        acc["best_bowling_wickets"] = bw
        acc["best_bowling_figures"] = m.get("best_bowling_figures")
    return acc


def resolve_club_totals(career_metrics: Optional[dict], detail_sum: Optional[dict]) -> dict:
    """The club's authoritative career totals.

    ``career_metrics`` = an explicit whole-career total the club gave (or None).
    ``detail_sum`` = the sum of their per-season rows + any explicit "Prior"
    bucket. If both are present we take the per-metric **larger** (reconcile to
    the more complete figure — the conflict is flagged to the admin at import).
    """
    if career_metrics is None:
        return detail_sum if detail_sum is not None else _blank()
    if detail_sum is None:
        return career_metrics
    out = _blank()
    for k in COUNT_METRICS:
        out[k] = max(career_metrics.get(k, 0) or 0, detail_sum.get(k, 0) or 0)
    if (career_metrics.get("high_score") or -1) >= (detail_sum.get("high_score") or -1):
        out["high_score"] = career_metrics.get("high_score")
        out["is_hs_not_out"] = career_metrics.get("is_hs_not_out", False)
    else:
        out["high_score"] = detail_sum.get("high_score")
        out["is_hs_not_out"] = detail_sum.get("is_hs_not_out", False)
    if (career_metrics.get("best_bowling_wickets") or -1) >= (detail_sum.get("best_bowling_wickets") or -1):
        out["best_bowling_wickets"] = career_metrics.get("best_bowling_wickets")
        out["best_bowling_figures"] = career_metrics.get("best_bowling_figures")
    else:
        out["best_bowling_wickets"] = detail_sum.get("best_bowling_wickets")
        out["best_bowling_figures"] = detail_sum.get("best_bowling_figures")
    return out


def assemble_club_inputs(items) -> tuple:
    """Group a player's import rows into (club_totals, import_seasons).

    Each item: {"scope", "season_id", "is_prior_bucket", "metrics"}. Shared by
    the commit-time reconciler and the read-only preview so they agree exactly.
    A prior-bucket row (or a 'season' row with no matched season) is additive
    disjoint truth → it counts toward the club total but emits no season delta.
    """
    season_rows: dict = {}
    detail_sum: Optional[dict] = None
    career_metrics: Optional[dict] = None
    for it in items:
        m = it["metrics"]
        if it.get("is_prior_bucket"):
            detail_sum = accumulate(detail_sum, m)
        elif it.get("scope") == "season" and it.get("season_id") is not None:
            sid = it["season_id"]
            season_rows[sid] = accumulate(season_rows.get(sid), m)
            detail_sum = accumulate(detail_sum, m)
        elif it.get("scope") == "career":
            career_metrics = accumulate(career_metrics, m)
        else:
            detail_sum = accumulate(detail_sum, m)
    club = resolve_club_totals(career_metrics, detail_sum)
    return club, list(season_rows.items())


def reconcile_player(club: dict, gr: dict, import_seasons, gr_season_ids) -> tuple:
    """The core of the guarantee. Returns (season_deltas, career_residual).

    ``club`` — the player's authoritative career totals (from resolve_club_totals).
    ``gr``   — the sum of the player's GR (player_season_stats) rows for this org.
    ``import_seasons`` — list of (season_id, metrics) the club gave per season.
    ``gr_season_ids``  — the set of season_ids GR already covers for this player.

    season_deltas: list of (season_id, metrics) to add (GR-missing seasons only).
    career_residual: metrics dict for the single career catch-all, or None.
    """
    emitted = {k: 0 for k in COUNT_METRICS}
    season_deltas = []
    for season_id, metrics in import_seasons:
        if season_id is None or season_id in gr_season_ids:
            # GR wins (or the season couldn't be matched). It still counts toward
            # the club total, so the residual below absorbs it — never dropped.
            continue
        season_deltas.append((season_id, metrics))
        for k in COUNT_METRICS:
            emitted[k] += metrics.get(k, 0) or 0

    residual = {
        k: max(0, (club.get(k, 0) or 0) - (gr.get(k, 0) or 0) - emitted[k])
        for k in COUNT_METRICS
    }
    career = None
    if any(residual[k] > 0 for k in _MEANINGFUL):
        career = dict(residual)
        # Carry the club's career-best so the view's MAX() can surface them even
        # though the residual has no per-innings detail of its own.
        career["high_score"] = club.get("high_score")
        career["is_hs_not_out"] = club.get("is_hs_not_out", False)
        career["best_bowling_wickets"] = club.get("best_bowling_wickets")
        career["best_bowling_figures"] = club.get("best_bowling_figures")
    return season_deltas, career


def summarize(club: dict, gr: dict, import_seasons, gr_season_ids) -> dict:
    """Read-only preview of what a commit would produce — powers the wizard's
    "GR + residual = final" review without writing anything.

    Returns the season deltas, the career residual, and the effective career
    total the view would show (``final`` = GR + emitted + residual). A
    ``gr_exceeds`` flag marks where GR already holds more than the club's book
    (residual clamps to 0, GR wins, final > club).
    """
    season_deltas, career = reconcile_player(club, gr, import_seasons, gr_season_ids)
    emitted = {k: sum((m.get(k, 0) or 0) for _s, m in season_deltas) for k in COUNT_METRICS}
    final = {k: (gr.get(k, 0) or 0) + emitted[k] + ((career or {}).get(k, 0) or 0) for k in COUNT_METRICS}
    gr_exceeds = any((gr.get(k, 0) or 0) > (club.get(k, 0) or 0) for k in _MEANINGFUL)
    return {
        "gr": {k: (gr.get(k, 0) or 0) for k in COUNT_METRICS},
        "emitted": emitted,
        "residual": career,
        "final": final,
        "season_delta_count": len(season_deltas),
        "gr_exceeds": gr_exceeds,
    }


async def seasons_after_upload(session, org_uuid, uploaded_at) -> set:
    """The club's own season rows a whole-career sheet uploaded at ``uploaded_at`` cannot hold.

    An ordinary import (no cut-off) is the career as at the day it was uploaded,
    not as at today. Compared against the WHOLE online record, every game synced
    after the upload took one game off the residual, so the career total sat
    still while runs and wickets kept moving (Kalamunda, Brian Smith on 249 for
    weeks: the club had to add +1 by hand after each round).

    A season is after the upload when the club's first game in it (any club game
    filed under a season of the same year and kind, since a shared fixture sits
    under whichever club synced first) is on or after the upload date. A season
    the club holds no games for at all (an aggregate-only year) is after the
    upload only when its year is the upload's year or later. A season that cannot
    be judged (no year, no upload date) is never returned, so it stays inside:
    that is how every ordinary import was reconciled before.

    A season already under way at the upload counts as inside, so the rest of
    that one season is still read against the sheet. Nothing finer is possible:
    the online season totals carry no per-game dates.
    """
    from app.models.db import Season
    from app.services.season_kind import season_kind
    from app.services.season_resolve import season_of
    from sqlalchemy import select, text

    if uploaded_at is None:
        return set()
    upload_day = uploaded_at.date() if hasattr(uploaded_at, "date") else uploaded_at
    # Only "had the club started this season by then", never who a game belongs
    # to: a game in one of our seasons, or one we were either side of.
    first_rows = (await session.execute(text("""
        SELECT gr.season_id, MIN(g.played_at) AS first_played
        FROM games g
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        WHERE g.played_at IS NOT NULL
          AND (s.organisation_id = CAST(:org AS UUID)
               OR g.home_org_id = CAST(:org AS UUID) OR g.away_org_id = CAST(:org AS UUID))
        GROUP BY gr.season_id
    """), {"org": str(org_uuid)})).all()
    first_by_season = {r[0]: r[1] for r in first_rows}
    wanted = set(first_by_season)
    own = (await session.execute(select(Season).where(Season.organisation_id == org_uuid))).scalars().all()
    others = (await session.execute(select(Season).where(Season.id.in_(list(wanted - {s.id for s in own})))
                                    )).scalars().all() if wanted else []

    def key(s):
        year = season_of(s)
        return (year, season_kind(s.name)) if year is not None else None

    first_by_key: dict = {}
    for s in list(own) + list(others):
        k, first = key(s), first_by_season.get(s.id)
        if k is None or first is None:
            continue
        if k not in first_by_key or first < first_by_key[k]:
            first_by_key[k] = first

    after = set()
    for s in own:
        k = key(s)
        if k is None:
            continue
        if k in first_by_key:
            if first_by_key[k] >= upload_day:
                after.add(s.id)
        elif k[0] >= upload_day.year:
            after.add(s.id)
    return after


async def fetch_gr_by_player(session, org_uuid, pids, through_year: Optional[int] = None,
                             exclude_season_ids: Optional[set] = None) -> dict:
    """Per-player GR coverage for an org: {pid: {"season_ids": set, "totals": dict}}.

    Scoped exactly like the effective view's ``api`` branch (player's org ==
    season's org, or a NULL-org player), so the preview and the commit agree
    with what the profile actually reads. Used for ungraded uploads (no
    ``grade_label``) — reconciled against the player's whole GR history across
    every grade, same as always.

    ``through_year`` (a historical summary that stops at a season): ``totals``
    then holds only the seasons that START in or before that year, which is
    what the sheet can overlap with. ``season_ids`` still lists EVERY season GR
    holds, because it answers a different question (is this season already
    covered online, so a sheet row for it must be dropped) and a sheet row that
    strays past its own cut-off must not be added on top of a season GR has. A
    season whose year cannot be read counts as inside the cut-off: GR wins, so
    the book never adds to something online might already hold.

    ``exclude_season_ids`` (an ordinary sheet's seasons after its upload, from
    ``seasons_after_upload``) leaves those seasons out of ``totals`` the same way,
    and for the same reason keeps them in ``season_ids``.
    """
    from sqlalchemy import select, or_
    from app.models.db import Player, Season, PlayerSeasonStats

    if not pids:
        return {}
    rows = (
        await session.execute(
            select(PlayerSeasonStats)
            .join(Season, Season.id == PlayerSeasonStats.season_id)
            .join(Player, Player.id == PlayerSeasonStats.player_id)
            .where(Season.organisation_id == org_uuid)
            .where(or_(Player.organisation_id.is_(None), Player.organisation_id == Season.organisation_id))
            .where(PlayerSeasonStats.player_id.in_(list(pids)))
        )
    ).scalars().all()
    year_by_season = await season_years(session, org_uuid)
    out: dict = {}
    for pss in rows:
        g = out.setdefault(pss.player_id, {"season_ids": set(), "totals": None})
        g["season_ids"].add(pss.season_id)
        if exclude_season_ids and pss.season_id in exclude_season_ids:
            continue
        if within_cutoff(year_by_season.get(pss.season_id), through_year):
            g["totals"] = accumulate(g["totals"], pss_to_metrics(pss))
    await _add_held_scorecards(session, org_uuid, pids, out, year_by_season,
                               through_year, exclude_season_ids)
    return out


async def _add_held_scorecards(session, org_uuid, pids, out: dict, year_by_season: dict,
                               through_year: Optional[int], exclude_season_ids: Optional[set]) -> None:
    """Add the synced scorecards Cricket Australia's season totals leave out, in place.

    "What online already holds" used to be ``player_season_stats`` alone. A club
    can hold years of synced scorecards for seasons CA keeps no season total for,
    and the profile counts them (``held_topup``), so a career sheet compared with
    CA's totals alone was added on top of games the profile already shows.
    Oak Park St Francis de Sales (Dec 2026): one player's sheet said 117 games
    to 2023/24, CA's season totals covered three seasons (about 30 games), the
    profile held about 180 scorecards for the other years, and the import added
    90 games on top: 300 on a career of about 210, and a "300 matches" email.

    The figures are the profile's own top-up (``held_topup.season_topups_for_players``):
    for each season, what the scorecards hold beyond CA's total. A season CA has
    no total for also gets its games counted as matches and counts as covered, so
    a sheet row for it is dropped (GR wins per season). A season CA does have a
    total for keeps CA's match count, as the profile does. The same cut-off and
    upload-date rules apply as to CA's rows. Read inside the reconcile's own
    transaction, after the club's import deltas are cleared, so the import never
    reads itself back.
    """
    import uuid as _uuid
    from app.services import held_topup

    ids = [str(p) for p in (pids or []) if p]
    if not ids:
        return
    topups = await held_topup.season_topups_for_players(session, ids, str(org_uuid))
    if not topups:
        return
    by_str = {str(k): k for k in out}
    for pid_str, seasons in topups.items():
        key = by_str.get(pid_str)
        if key is None:
            key = next((p for p in pids if str(p) == pid_str), pid_str)
            by_str[pid_str] = key
        g = out.setdefault(key, {"season_ids": set(), "totals": None})
        for sid_str, t in seasons.items():
            sid = _uuid.UUID(sid_str)
            g["season_ids"].add(sid)
            if exclude_season_ids and sid in exclude_season_ids:
                continue
            year = year_by_season.get(sid)
            if year is None:
                year = t.get("year")
            if not within_cutoff(year, through_year):
                continue
            g["totals"] = accumulate(g["totals"], held_to_metrics(t))


def held_to_metrics(t: dict) -> dict:
    """One season's ``held_topup`` entry -> canonical metric dict (the deltas only)."""
    m = _blank()
    if not t.get("ca_has_row"):
        m["matches"] = int(t.get("held_matches") or 0)
    bat = t.get("bat") or {}
    if bat:
        m["batting_innings"] = bat.get("innings", 0)
        for k in ("runs", "not_outs", "fifties", "hundreds", "ducks", "fours", "sixes"):
            m[k] = bat.get(k, 0)
        m["high_score"] = bat.get("high_score")
    bowl = t.get("bowl") or {}
    if bowl:
        m["bowling_innings"] = bowl.get("innings", 0)
        m["wickets"] = bowl.get("wickets", 0)
        m["runs_conceded"] = bowl.get("runs", 0)
        m["maidens"] = bowl.get("maidens", 0)
        m["bowling_balls"] = bowl.get("balls", 0)
        m["five_wicket_innings"] = bowl.get("five_fors", 0)
        m["wides"] = bowl.get("wides", 0)
        m["no_balls"] = bowl.get("no_balls", 0)
    for k in ("catches", "catches_wk", "run_outs", "stumpings"):
        m[k] = (t.get("field") or {}).get(k, 0)
    return m


def within_cutoff(season_year, through_year) -> bool:
    """True when a season (by start year) is inside a sheet's cut-off.

    No cut-off means everything is inside. A season whose year is unknown is
    treated as inside (see ``fetch_gr_by_player``).
    """
    if through_year is None or season_year is None:
        return True
    return int(season_year) <= int(through_year)


def through_label_for(year: Optional[int]) -> Optional[str]:
    """2004 -> "2004/05": the season a cut-off year ends."""
    if year is None:
        return None
    return f"{int(year)}/{(int(year) + 1) % 100:02d}"


def _psgs_to_metrics(row) -> dict:
    """PlayerSeasonGradeStats ORM row -> canonical metric dict.

    The per-grade aggregate carries a narrower column set than the season
    (all-grades) aggregate — no fifties/hundreds/ducks/balls/fours/sixes/
    maidens/five-fors/wides/no-balls/catches_wk breakdown, since CA's
    per-grade endpoints don't return them. Those metrics are filled in
    separately from per-game scorecards (``_scorecard_narrow_metrics``) — see
    the caller, ``fetch_gr_by_player_for_grade``. Leaving them at 0 here (as
    an earlier version of this function did) double-counted: the leaderboard
    computes fifties/hundreds/etc directly from the same scorecards, so a
    residual calculated against a false "GR has zero of this" baseline added
    the club's full figure on top of what the scorecards already show.
    """
    m = _blank()
    m["matches"] = row.matches or 0
    m["batting_innings"] = row.batting_innings or 0
    m["runs"] = row.runs or 0
    m["not_outs"] = row.not_outs or 0
    m["high_score"] = row.high_score
    m["bowling_innings"] = row.bowling_innings or 0
    m["wickets"] = row.wickets or 0
    m["runs_conceded"] = row.runs_conceded or 0
    m["catches"] = row.catches or 0
    m["run_outs"] = row.run_outs or 0
    m["stumpings"] = row.stumpings or 0
    return m


async def _scorecard_narrow_metrics(session, org_uuid, pids, grade_label: str) -> dict:
    """Per-player {fifties, hundreds, ducks, fours, sixes, balls_faced, bowling_balls,
    maidens, five_wicket_innings, wides, no_balls, catches_wk}, computed straight
    from per-game scorecards for the grade — the exact same source and formula
    the grade-filtered leaderboard itself uses (aggregations.py's ``qualifying``
    CTEs), so reconciling against this can never double-count what's already on
    screen there. player_season_grade_stats has no columns for these metrics at
    all (see ``_psgs_to_metrics``), so there is no aggregate-API alternative.

    Scoping matches the leaderboard's qualifying CTE EXACTLY: grade matched by
    name via ``_GRADE_MATCH``, gated on the player ids — deliberately NOT
    org-scoped through the grade's season. A CA grade is competition-wide and
    owned by whichever club synced it first (see the grade-collision-fix notes),
    so a club's own games can sit under grade rows whose season belongs to a
    sibling org. The leaderboard counts those innings (they're the player's own
    games, gated by player_id); an org-scoped baseline here missed them,
    inflating the residual by exactly what the leaderboard already shows —
    verified live on Scarborough (Clint Heron: 33 scorecard fifties under
    "1st Grade"-named grades, only 21 of them under Scarborough-owned grade
    rows, so the residual was 12 fifties too fat and the ladder read 51 not 39).
    The pid gate is the effective org scope: player ids are per-club.
    """
    from sqlalchemy import text
    from app.services.aggregations import _GRADE_MATCH

    if not pids or not grade_label:
        return {}
    params = {"org_id": str(org_uuid), "pids": [str(p) for p in pids], "grade_name": grade_label}

    bat_rows = (
        await session.execute(
            text(f"""
                SELECT bi.player_id,
                    COALESCE(SUM(CASE WHEN bi.runs >= 50 AND bi.runs < 100 THEN 1 ELSE 0 END), 0) AS fifties,
                    COALESCE(SUM(CASE WHEN bi.runs >= 100 THEN 1 ELSE 0 END), 0) AS hundreds,
                    COALESCE(SUM(CASE WHEN bi.runs = 0 AND NOT bi.not_out THEN 1 ELSE 0 END), 0) AS ducks,
                    COALESCE(SUM(bi.fours), 0) AS fours,
                    COALESCE(SUM(bi.sixes), 0) AS sixes,
                    COALESCE(SUM(bi.balls), 0) AS balls_faced
                FROM v_effective_batting_innings bi
                JOIN v_effective_games g ON g.id = bi.game_id
                JOIN grades gr ON gr.id = g.grade_id
                WHERE bi.player_id = ANY(CAST(:pids AS uuid[]))
                  AND NOT COALESCE(bi.did_not_bat, FALSE)
                  AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
                  AND {_GRADE_MATCH}
                GROUP BY bi.player_id
            """),
            params,
        )
    ).mappings().all()

    bowl_rows = (
        await session.execute(
            text(f"""
                SELECT bs.player_id,
                    COALESCE(SUM(FLOOR(bs.overs)::integer * 6
                                 + ROUND((bs.overs - FLOOR(bs.overs)) * 10)::integer), 0) AS bowling_balls,
                    COALESCE(SUM(bs.maidens), 0) AS maidens,
                    COALESCE(SUM(CASE WHEN bs.wickets >= 5 THEN 1 ELSE 0 END), 0) AS five_wicket_innings,
                    COALESCE(SUM(bs.wides), 0) AS wides,
                    COALESCE(SUM(bs.no_balls), 0) AS no_balls
                FROM v_effective_bowling_spells bs
                JOIN v_effective_games g ON g.id = bs.game_id
                JOIN grades gr ON gr.id = g.grade_id
                WHERE bs.player_id = ANY(CAST(:pids AS uuid[]))
                  AND {_GRADE_MATCH}
                GROUP BY bs.player_id
            """),
            params,
        )
    ).mappings().all()

    field_rows = (
        await session.execute(
            text(f"""
                SELECT fs.player_id, COALESCE(SUM(fs.catches_wk), 0) AS catches_wk
                FROM v_effective_fielding_stats fs
                JOIN v_effective_games g ON g.id = fs.game_id
                JOIN grades gr ON gr.id = g.grade_id
                WHERE fs.player_id = ANY(CAST(:pids AS uuid[]))
                  AND {_GRADE_MATCH}
                GROUP BY fs.player_id
            """),
            params,
        )
    ).mappings().all()

    out: dict = {}
    for row in bat_rows:
        d = out.setdefault(row["player_id"], {})
        d.update({k: row[k] for k in ("fifties", "hundreds", "ducks", "fours", "sixes", "balls_faced")})
    for row in bowl_rows:
        d = out.setdefault(row["player_id"], {})
        d.update({k: row[k] for k in ("bowling_balls", "maidens", "five_wicket_innings", "wides", "no_balls")})
    for row in field_rows:
        out.setdefault(row["player_id"], {})["catches_wk"] = row["catches_wk"]
    return out


async def fetch_gr_by_player_for_grade(session, org_uuid, pids, grade_label: str) -> dict:
    """Per-player GR coverage scoped to ONE grade **name**, for a grade-scoped upload.

    A CA grade is a per-season row (a new "1st Grade" row is minted every
    season — see the grade-collision-fix era notes), so "GR's 1st Grade
    coverage" isn't one row to join to; it's every grade row across every
    season whose name matches, fuzzy/merge-alias-aware exactly like a
    grade-filtered leaderboard already matches (``aggregations._GRADE_MATCH``).
    Reads ``player_season_grade_stats`` — CA's own per-grade aggregate, synced
    alongside the season totals (``sync.py``'s "per-grade aggregate sync") —
    not per-game scorecards, so a grade with thin scorecard coverage still
    reconciles correctly against CA's real per-grade numbers for the metrics
    it carries. The metrics it doesn't carry (fifties/hundreds/etc — see
    ``_psgs_to_metrics``) are filled in from the scorecards directly
    (``_scorecard_narrow_metrics``) so they can't be double-counted against
    what the grade-filtered leaderboard already shows for those.
    """
    from sqlalchemy import text
    from app.services.aggregations import _GRADE_MATCH

    if not pids or not grade_label:
        return {}
    rows = (
        await session.execute(
            text(f"""
                SELECT psgs.player_id, psgs.season_id, psgs.matches, psgs.batting_innings,
                       psgs.runs, psgs.not_outs, psgs.high_score, psgs.bowling_innings,
                       psgs.wickets, psgs.runs_conceded, psgs.catches, psgs.run_outs, psgs.stumpings
                FROM player_season_grade_stats psgs
                JOIN grades gr ON gr.id = psgs.grade_id
                JOIN seasons s ON s.id = gr.season_id
                JOIN players p ON p.id = psgs.player_id
                WHERE s.organisation_id = CAST(:org_id AS UUID)
                  AND (p.organisation_id IS NULL OR p.organisation_id = s.organisation_id)
                  AND psgs.player_id = ANY(CAST(:pids AS uuid[]))
                  AND {_GRADE_MATCH}
            """),
            {"org_id": str(org_uuid), "pids": [str(p) for p in pids],
             "grade_name": grade_label},
        )
    ).mappings().all()
    out: dict = {}
    for row in rows:
        pid = row["player_id"]
        g = out.setdefault(pid, {"season_ids": set(), "totals": None})
        g["season_ids"].add(row["season_id"])
        g["totals"] = accumulate(g["totals"], _psgs_to_metrics(row))

    narrow = await _scorecard_narrow_metrics(session, org_uuid, pids, grade_label)
    for pid, narrow_metrics in narrow.items():
        g = out.setdefault(pid, {"season_ids": set(), "totals": None})
        if g["totals"] is None:
            g["totals"] = _blank()
        g["totals"].update(narrow_metrics)
    return out


def is_team_labelled(grade_labels) -> bool:
    """True when an org's upload names MORE THAN ONE grade.

    Grade-scoped reconciliation (migration 154) compares a labelled group
    against the player's GR coverage for that one grade NAME. That is right for
    a club that uploads a single competition's book ("1st Grade" only), and
    wrong the moment the sheet is the club's whole book broken down by its own
    TEAMS ("1XI", "2XI", "3XI"): Cricket Australia files the same side under a
    different grade name most seasons ("Division 3" one year, "4 Norm Reeves
    Shield Reserve" the next), so a label maps to one of them and every season
    the player spent under another reads as missing online and is added on top
    of what is already there. Reported off The Basin: Leigh Cook's sheet says
    240 and matches the online data season for season, and the import read 355.

    A sheet listing several teams is the player's whole book, so it is
    reconciled against their whole GR record, season by season. The labels are
    still stored on every row; only the comparison changes.
    """
    return len({g for g in grade_labels if g is not None}) >= 2


def covered_by_year(gr_season_ids, year_by_season: dict) -> set:
    """Widen GR's covered season ids to every season row of the same YEAR.

    A club can hold two season rows for one year (a hand-made "1996/97" beside
    the synced "Summer 1996/97"), and the sheet's season can be matched to
    either. An id-only test then reads a season GR already covers as missing
    and adds the club's figures for it on top.
    """
    ids = set(gr_season_ids or ())
    years = {year_by_season.get(s) for s in ids} - {None}
    if not years:
        return ids
    return ids | {s for s, y in year_by_season.items() if y in years}


_TYPED_COLUMNS = COUNT_METRICS + ("high_score", "is_hs_not_out", "best_bowling_wickets", "best_bowling_figures")


async def fetch_typed_by_player(session, org_uuid, pids, by_grade: bool = False) -> dict:
    """{pid: {season_id: metrics}} the club's own typed or imported GAMES roll up to.

    ``by_grade=True`` keeps each grade apart for a sheet that names ONE team:
    {pid: {season_id: {frozenset of the grade's name keys: metrics}}}, read by `typed_for_label`.

    A season-totals sheet and the same matches typed in as games are one body of
    figures counted twice, and the reconciler used to subtract only Cricket
    Australia's record, never the club's own games. Hamilton Veterans (Oct 2026):
    a season-by-season sheet committed in August, every game typed in from the
    same records in September and October, and 2016/17 to 2022/23 read exactly
    double for 26 player-seasons. Reads ``source = 'manual_game'`` of the
    effective view only, so the import's own deltas are never read back (no
    circle) and a game paired to a synced twin, which already counts from that
    twin, is not counted twice here.
    """
    from sqlalchemy import text

    if not pids:
        return {}
    cols = ", ".join(f"v.{c}" for c in _TYPED_COLUMNS)
    rows = (await session.execute(
        text(f"""
            SELECT v.player_id, v.season_id, gr.name AS grade_name,
                   gr.display_name_override AS grade_display, {cols}
              FROM v_effective_player_season_stats v
              JOIN seasons s ON s.id = v.season_id
              LEFT JOIN grades gr ON gr.id = v.grade_id
             WHERE v.source = 'manual_game'
               AND s.organisation_id = CAST(:org AS UUID)
               AND v.player_id = ANY(CAST(:pids AS uuid[]))
        """),
        {"org": str(org_uuid), "pids": [str(p) for p in pids]},
    )).mappings().all()
    out: dict = {}
    for r in rows:
        by_season = out.setdefault(r["player_id"], {})
        if by_grade:
            from app.services.grade_labels import grade_key
            keys = frozenset(k for k in (grade_key(r["grade_name"]), grade_key(r["grade_display"])) if k)
            groups = by_season.setdefault(r["season_id"], {})
            groups[keys] = accumulate(groups.get(keys), dict(r))
        else:
            by_season[r["season_id"]] = accumulate(by_season.get(r["season_id"]), dict(r))
    return out


async def known_grade_keys(session, org_uuid) -> set:
    """Every grade name key (`grade_labels.grade_key`) the club has, under its own name or its rename."""
    from sqlalchemy import text
    from app.services.grade_labels import grade_key

    rows = (await session.execute(
        text("""SELECT DISTINCT gr.name, gr.display_name_override
                  FROM grades gr JOIN seasons s ON s.id = gr.season_id
                 WHERE s.organisation_id = CAST(:org AS UUID)"""),
        {"org": str(org_uuid)},
    )).all()
    return {k for name, shown in rows for k in (grade_key(name), grade_key(shown)) if k}


def typed_for_label(typed_grades: Optional[dict], label, known_keys) -> Optional[dict]:
    """{season_id: metrics} of the typed games a sheet that names ONE team can be settled against.

    A label that is one of the club's grades is compared with that grade's games only, so a 1st XI
    sheet is never netted off 2nd XI games. A label that names no grade of the club at all ("1XI"
    where the club's grade is "1st XI", Payneham Dec 2026) says nothing about the team, so it is
    compared with the season's games in every grade, as a whole-book sheet is. The sheet then
    cannot count a season twice, at the price of reading a 1st XI game the club never typed as
    covered when its 2nd XI games hold the same figures.
    """
    if not typed_grades:
        return None
    from app.services.grade_labels import grade_key

    want = grade_key(label)
    matched = bool(want) and want in (known_keys or ())
    out: dict = {}
    for season_id, groups in typed_grades.items():
        total = None
        for keys, metrics in groups.items():
            if not matched or want in keys:
                total = accumulate(total, metrics)
        if total is not None:
            out[season_id] = total
    return out or None


# The figures a typed game and a totals sheet can honestly be compared on. Balls faced, fours, sixes,
# wides, no-balls and keeper catches are columns a typed game often leaves unrecorded (NULL, which reads
# as 0), so a sheet that carries them would always look "more" than the games and add detail that is
# not a duplicate of anything. They are never part of a shortfall.
SHORTFALL_METRICS = (
    "matches", "batting_innings", "runs", "not_outs", "fifties", "hundreds", "ducks",
    "bowling_innings", "wickets", "bowling_balls", "runs_conceded", "maidens", "five_wicket_innings",
    "catches", "run_outs", "stumpings",
)


def shortfall(sheet: dict, held: dict) -> Optional[dict]:
    """What a season's sheet figures hold beyond the same season's typed games, or None.

    Per figure, never below zero: a figure the games hold more of than the sheet is not taken off
    another figure, and a season is never pulled below what the games say.
    """
    out = _blank()
    any_more = False
    for k in SHORTFALL_METRICS:
        d = max(0, (sheet.get(k, 0) or 0) - (held.get(k, 0) or 0))
        out[k] = d
        any_more = any_more or d > 0
    if not any_more:
        return None
    if sheet.get("high_score") is not None and sheet["high_score"] > (held.get("high_score") or -1):
        out["high_score"] = sheet["high_score"]
        out["is_hs_not_out"] = bool(sheet.get("is_hs_not_out"))
    if (sheet.get("best_bowling_wickets") or -1) > (held.get("best_bowling_wickets") or -1):
        out["best_bowling_wickets"] = sheet.get("best_bowling_wickets")
        out["best_bowling_figures"] = sheet.get("best_bowling_figures")
    return out


class Settled:
    """The sheet after the club's typed games have been settled against it, season by season."""

    def __init__(self, club, import_seasons, deltas, held):
        self.club = club                      # the club's totals without the seasons settled here
        self.import_seasons = import_seasons  # the seasons still to reconcile against Cricket Australia
        self.deltas = deltas                  # [(season_id, metrics)]: what the sheet holds beyond the games
        self.held = held                      # metrics of the typed games in those seasons, or None


def settle_typed(club: dict, import_seasons, typed_by_season: Optional[dict], year_by_season: dict) -> Settled:
    """Settle a sheet against the club's own typed games ONE SEASON AT A TIME.

    A season the club typed games for is decided on its own: the sheet's row for it is replaced by
    whatever the sheet holds BEYOND that season's games (`shortfall`), kept on that season. It no
    longer reaches the career-wide leftover, which is what made it unreliable: a season where the
    games held MORE than the sheet cancelled a season where they held less (Hamilton's Forsyth: five
    games typed against the sheet's four in 2012/13 hid his missing 2013/14 game), and a player with a
    big Cricket Australia record absorbed a shortfall whole (Barker 2020/21). Seasons the club typed
    nothing for go on to the Cricket Australia comparison exactly as before, with the club total
    reduced by the seasons settled here so nothing is counted against two rules.

    Only seasons the sheet itself names count, and a year held under two season rows is one season
    (the same widening Cricket Australia's rows get).
    """
    if not typed_by_season:
        return Settled(club, list(import_seasons), [], None)

    def key(sid):
        y = year_by_season.get(sid)
        return ("year", y) if y is not None else ("season", sid)

    typed_groups: dict = {}
    for tsid, m in typed_by_season.items():
        typed_groups[key(tsid)] = accumulate(typed_groups.get(key(tsid)), m)

    grouped: dict = {}
    rest = []
    for sid, m in import_seasons:
        if sid is not None and key(sid) in typed_groups:
            grouped.setdefault(key(sid), []).append((sid, m))
        else:
            rest.append((sid, m))
    if not grouped:
        return Settled(club, rest, [], None)

    deltas, removed, held_total = [], None, None
    for k, rows in grouped.items():
        sheet = None
        for _sid, m in rows:
            sheet = accumulate(sheet, m)
        removed = accumulate(removed, sheet)
        held_total = accumulate(held_total, typed_groups[k])
        extra = shortfall(sheet, typed_groups[k])
        if extra:
            deltas.append((rows[0][0], extra))

    club_rest = dict(club)
    for k in COUNT_METRICS:
        club_rest[k] = max(0, (club.get(k, 0) or 0) - (removed.get(k, 0) or 0))
    return Settled(club_rest, rest, deltas, held_total)


def summarize_typed(club: dict, gr: dict, import_seasons, gr_season_ids, typed_by_season: Optional[dict],
                    year_by_season: dict) -> dict:
    """`summarize` for a whole-book sheet, with the typed games settled first: the preview the
    wizard shows must be the commit's own answer (`reconcile_imported_totals`)."""
    st = settle_typed(club, import_seasons, typed_by_season, year_by_season)
    out = summarize(st.club, gr, st.import_seasons, gr_season_ids)
    held = st.held or {}
    extra = {k: sum((m.get(k, 0) or 0) for _s, m in st.deltas) for k in COUNT_METRICS}
    for k in COUNT_METRICS:
        out["gr"][k] += held.get(k, 0) or 0
        out["emitted"][k] += extra[k]
        out["final"][k] += (held.get(k, 0) or 0) + extra[k]
    out["season_delta_count"] += len(st.deltas)
    return out


def season_rows_by_grade(items, season_ids) -> list:
    """(season_id, grade_label, metrics) for the given seasons, one per grade,
    so a season delta written for a team-labelled sheet keeps the grade its
    own row named."""
    wanted = set(season_ids)
    acc: dict = {}
    for it in items:
        sid = it.get("season_id")
        if it.get("scope") != "season" or sid is None or sid not in wanted or it.get("is_prior_bucket"):
            continue
        key = (sid, _grade_key(it.get("grade_label")))
        acc[key] = accumulate(acc.get(key), it["metrics"])
    return [(sid, g, m) for (sid, g), m in acc.items()]


async def season_years(session, org_uuid) -> dict:
    """{season_id: start year} for an org, name first then the year column —
    the same reading ``season_resolve.season_of`` gives every other screen."""
    from sqlalchemy import select
    from app.models.db import Season
    from app.services.season_resolve import season_of

    rows = (await session.execute(select(Season).where(Season.organisation_id == org_uuid))).scalars().all()
    return {s.id: season_of(s) for s in rows}


async def career_years(session, org_uuid, pids) -> dict:
    """{player id (str): (first, last) season start year} across every source a
    profile reads (``v_effective_player_season_stats``: synced, imported,
    hand-entered). Used to tell a short-form name match that could be the same
    person from one twenty years away that is probably a son.

    The player ids are bound as an array, never a subquery (the record book's
    note on why a bound list reaches the index and ``= ANY (SELECT ...)`` does
    not).
    """
    from sqlalchemy import text
    from app.services.season_resolve import season_start_year

    ids = [str(p) for p in (pids or []) if p]
    if not ids:
        return {}
    rows = (await session.execute(text("""
        SELECT DISTINCT e.player_id, s.name, s.year
          FROM v_effective_player_season_stats e
          JOIN seasons s ON s.id = e.season_id
         WHERE e.player_id = ANY(CAST(:ids AS UUID[]))
           AND s.organisation_id = :org
    """), {"ids": ids, "org": str(org_uuid)})).all()
    years: dict = {}
    for pid, name, yr in rows:
        y = season_start_year(name or "") or yr
        if y:
            years.setdefault(str(pid), []).append(y)
    return {pid: (min(v), max(v)) for pid, v in years.items()}


# ── column maps between the stored tables and the canonical metric dict ───────

# imported_stats (truth) column  →  canonical metric key
_IMPORTED_COUNTS = {
    "games_played": "matches",
    "batting_innings": "batting_innings",
    "batting_runs": "runs",
    "batting_not_outs": "not_outs",
    "batting_balls": "balls_faced",
    "batting_fifties": "fifties",
    "batting_hundreds": "hundreds",
    "batting_ducks": "ducks",
    "batting_fours": "fours",
    "batting_sixes": "sixes",
    "bowling_innings": "bowling_innings",
    "bowling_wickets": "wickets",
    "bowling_balls": "bowling_balls",
    "bowling_runs": "runs_conceded",
    "bowling_maidens": "maidens",
    "bowling_five_wicket_innings": "five_wicket_innings",
    "bowling_wides": "wides",
    "bowling_no_balls": "no_balls",
    "fielding_catches": "catches",
    "fielding_catches_wk": "catches_wk",
    "fielding_run_outs": "run_outs",
    "fielding_stumpings": "stumpings",
}


def imported_to_metrics(row) -> dict:
    """ImportedStat ORM row → canonical metric dict."""
    m = {canon: getattr(row, col) or 0 for col, canon in _IMPORTED_COUNTS.items()}
    m["high_score"] = row.batting_high_score
    m["is_hs_not_out"] = bool(row.batting_high_score_not_out)
    m["best_bowling_wickets"] = row.bowling_best_wickets
    m["best_bowling_figures"] = row.bowling_best_figures
    return m


def pss_to_metrics(row) -> dict:
    """PlayerSeasonStats ORM row → canonical metric dict (names already match)."""
    m = {k: (getattr(row, k, 0) or 0) for k in COUNT_METRICS}
    m["high_score"] = row.high_score
    m["is_hs_not_out"] = bool(row.is_hs_not_out)
    m["best_bowling_wickets"] = row.best_bowling_wickets
    m["best_bowling_figures"] = row.best_bowling_figures
    return m


def delta_kwargs(m: dict) -> dict:
    """Canonical metric dict → ImportEffectiveDelta column kwargs."""
    balls = max(0, int(m.get("bowling_balls", 0) or 0))
    out = {k: (m.get(k, 0) or 0) for k in COUNT_METRICS}
    out["bowling_balls"] = balls
    out["overs"] = balls_to_overs(balls)
    out["high_score"] = m.get("high_score")
    out["is_hs_not_out"] = bool(m.get("is_hs_not_out") or False)
    out["best_bowling_wickets"] = m.get("best_bowling_wickets")
    out["best_bowling_figures"] = m.get("best_bowling_figures")
    return out


# ── DB orchestrator ──────────────────────────────────────────────────────────


def _grade_key(label) -> Optional[str]:
    """Normalise a row's grade_label to a comparison key, or None (ungraded)."""
    label = (label or "").strip()
    return label or None


async def reconcile_imported_totals(org_id_str: str) -> int:
    """Regenerate ``import_effective_deltas`` for an org from ``imported_stats``.

    Idempotent and self-healing: wipes the org's derived rows and recomputes them
    against current GR coverage. A no-op (returns 0) for orgs with no imports, so
    it's safe to call unconditionally at the end of every sync. Returns the number
    of delta rows written.

    Reconciles **per (player, grade)**, not just per player: a club's upload
    can carry a ``grade_label`` (e.g. every row says "1st Grade"), and that
    portion of the club's book must only be compared against the player's GR
    coverage for that same grade — never diluted by subtracting their GR
    history in other grades the sheet never claimed to cover (see migration
    152). Rows with no grade_label keep the original all-grades comparison
    unchanged, so ungraded imports (every existing club) are unaffected.
    """
    import uuid as _uuid

    from app.models.db import async_session_maker

    try:
        org_uuid = _uuid.UUID(str(org_id_str))
    except (ValueError, TypeError, AttributeError):
        return 0

    async with async_session_maker() as session:
        written = await reconcile_in_session(session, org_uuid)
        await session.commit()
        return written


async def reconcile_in_session(session, org_uuid) -> int:
    """``reconcile_imported_totals`` inside the caller's transaction, without committing.

    A dry run (``scripts/import_sheet_cut_off``) rebuilds the deltas, reads the
    careers they produce, and rolls the lot back.
    """
    from sqlalchemy import select, delete, func
    from app.models.db import ImportBatch, ImportedStat, ImportEffectiveDelta

    # Load this org's uploaded truth, grouped by player.
    # Each row carries its batch's cut-off (None = an ordinary import).
    truth_pairs = (
        await session.execute(
            select(ImportedStat, ImportBatch.through_year,
                   func.coalesce(ImportBatch.committed_at, ImportBatch.created_at))
            .join(ImportBatch, ImportBatch.id == ImportedStat.import_batch_id)
            .where(ImportedStat.organisation_id == org_uuid)
        )
    ).all()
    truth_rows = [r for r, _cut, _at in truth_pairs]
    cut_by_row = {r.id: cut for r, cut, _at in truth_pairs}
    uploaded_by_row = {r.id: at for r, _cut, at in truth_pairs}

    # Always clear the org's derived deltas first (so undoing the last import
    # leaves a clean slate).
    await session.execute(
        delete(ImportEffectiveDelta).where(ImportEffectiveDelta.organisation_id == org_uuid)
    )

    if not truth_rows:
        return 0

    # Group by (player, grade_key) — a player may have rows for more than
    # one grade (a future club could upload both a 1sts and a 2nds sheet).
    team_labelled = is_team_labelled(_grade_key(r.grade_label) for r in truth_rows)
    by_group: dict = {}
    for r in truth_rows:
        cut = cut_by_row.get(r.id)
        # A sheet that stops at a season is a whole-book summary, so it is
        # compared against the player's whole online record up to that
        # season, never one grade's coverage of it (a grade-scoped fetch
        # cannot be cut off by year).
        grade = None if (team_labelled or cut is not None) else _grade_key(r.grade_label)
        by_group.setdefault((r.player_id, grade, cut), []).append(r)
    year_by_season = await season_years(session, org_uuid)

    ungraded_pids = sorted({pid for pid, grade, cut in by_group.keys() if grade is None and cut is None})
    grade_labels = sorted({grade for _pid, grade, _cut in by_group.keys() if grade is not None})

    # Ungraded GR fetch (the all-grades comparison), only for players who
    # actually have an ungraded group. The sheet is the career as at its
    # upload, so it is compared only against the online seasons the club had
    # started by then (`seasons_after_upload`); games synced later add on top
    # instead of being absorbed into the residual. The player's latest upload
    # is the snapshot (a re-import replaces the player's earlier rows anyway).
    upload_by_pid: dict = {}
    for (pid, grade, cut), rows in by_group.items():
        if grade is None and cut is None:
            times = [uploaded_by_row.get(r.id) for r in rows if uploaded_by_row.get(r.id) is not None]
            upload_by_pid[pid] = max(times) if times else None
    pids_by_day: dict = {}
    for pid in ungraded_pids:
        at = upload_by_pid.get(pid)
        pids_by_day.setdefault(at.date() if at is not None else None, []).append(pid)
    gr_by_player: dict = {}
    for day, day_pids in pids_by_day.items():
        after = await seasons_after_upload(session, org_uuid, day) if day is not None else set()
        gr_by_player.update(await fetch_gr_by_player(session, org_uuid, day_pids, exclude_season_ids=after))
    # The club's own typed games, for the same players (whole-book comparisons only: a
    # sheet scoped to one grade cannot be compared to a season's games across grades).
    typed_by_player = await fetch_typed_by_player(session, org_uuid, ungraded_pids)
    # A sheet that names ONE team is settled against that team's typed games (`typed_for_label`).
    labelled_pids = sorted({pid for pid, grade, cut in by_group.keys() if grade is not None and cut is None})
    typed_by_label = await fetch_typed_by_player(session, org_uuid, labelled_pids, by_grade=True)
    known_keys = await known_grade_keys(session, org_uuid) if labelled_pids else set()
    # One fetch per distinct cut-off, covering the players whose book stops there.
    gr_by_cut: dict = {}
    for cut in sorted({c for _pid, _g, c in by_group.keys() if c is not None}):
        cut_pids = sorted({pid for pid, _g, c in by_group.keys() if c == cut})
        gr_by_cut[cut] = await fetch_gr_by_player(session, org_uuid, cut_pids, through_year=cut)

    # One grade-scoped GR fetch per distinct grade label, each covering
    # every player that has a row under that label.
    gr_by_grade: dict = {}
    for grade in grade_labels:
        grade_pids = [pid for pid, g, _c in by_group.keys() if g == grade]
        gr_by_grade[grade] = await fetch_gr_by_player_for_grade(
            session, org_uuid, grade_pids, grade
        )

    written = 0
    for (pid, grade, cut), rows in by_group.items():
        items = [
            {"scope": r.scope, "season_id": r.season_id, "grade_label": r.grade_label,
             "is_prior_bucket": r.is_prior_bucket, "metrics": imported_to_metrics(r)}
            for r in rows
        ]
        club, import_seasons = assemble_club_inputs(items)
        if cut is not None:
            gr_pool = gr_by_cut[cut]
        else:
            gr_pool = gr_by_grade[grade] if grade is not None else gr_by_player
        gr = gr_pool.get(pid, {"season_ids": set(), "totals": None})
        gr_totals = gr["totals"] if gr["totals"] is not None else _blank()
        covered = gr["season_ids"] if grade is not None else covered_by_year(gr["season_ids"], year_by_season)
        typed_deltas: list = []
        if grade is None:
            # Whole-book sheets: settle the club's typed games season by season first.
            settled = settle_typed(club, import_seasons, typed_by_player.get(pid), year_by_season)
            club, import_seasons, typed_deltas = settled.club, settled.import_seasons, settled.deltas
        else:
            # A sheet naming one team: the same, against that team's typed games.
            settled = settle_typed(
                club, import_seasons,
                typed_for_label(typed_by_label.get(pid), grade, known_keys), year_by_season)
            club, import_seasons, typed_deltas = settled.club, settled.import_seasons, settled.deltas

        season_deltas, career = reconcile_player(
            club, gr_totals, import_seasons, covered
        )

        if team_labelled or cut is not None:
            # One row per grade the sheet named, so a grade-filtered board
            # still finds an imported season under the team it was.
            emitted_rows = season_rows_by_grade(items, [sid for sid, _m in season_deltas])
        else:
            emitted_rows = [(sid, grade, m) for sid, m in season_deltas]
        # What the sheet holds beyond the typed games of a season stays ON that season. A whole-book
        # sheet cannot split it by team (the games, not the sheet, are the baseline), so it carries
        # no grade; a sheet that names one team keeps that team's label.
        emitted_rows = list(emitted_rows) + [(sid, grade, m) for sid, m in typed_deltas]
        for season_id, label, metrics in emitted_rows:
            session.add(ImportEffectiveDelta(
                organisation_id=org_uuid, player_id=pid,
                scope="season", season_id=season_id, grade_id=None,
                grade_label=label,
                **delta_kwargs(metrics),
            ))
            written += 1

        if career is not None:
            session.add(ImportEffectiveDelta(
                organisation_id=org_uuid, player_id=pid,
                scope="career", season_id=None, grade_id=None,
                grade_label=grade,
                **delta_kwargs(career),
            ))
            written += 1

    await session.flush()
    # The roster grid totals are remembered for a couple of minutes; the careers
    # just changed, so anything measuring them next (the milestones) reads afresh.
    from app.services.aggregations import forget_grid_cache  # lazy: aggregations imports a lot
    forget_grid_cache(org_uuid)
    return written
