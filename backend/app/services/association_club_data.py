"""Player Spotlight on a club that is ON BetterCricket: its own records, not
Cricket Australia's.

A club that subscribes has the better version of its players: profiles it has
merged, history it has imported (CricketStatz, scorebooks), games typed by hand
and its own corrections. So where an association club is one of ours, the
spotlight reads that club's figures the way its own public player profile does
(``aggregations.get_career_*`` under the club's default grade scope, raised to
the Analysis grid), and Cricket Australia's public record only for the clubs
that are not.

The association sees what the PUBLIC sees, never what the club's admins see:
a player the club hides (``is_public`` false), a person who asked to be removed
(``privacy_hidden_at``) and, for a club that hides its juniors, its junior-only
players and junior grades, are all left out (``junior_hiding.resolve`` with no
viewer, the same object the public profile reads).

Nothing here writes. A profile at a subscribing club is ``club_ca_id:player_id``
(the club's own player id); a Cricket Australia participant id, or the id of a
profile the club has since merged away, resolves to the player who holds it
now (``resolve``).

  subscriber_orgs(db, ca_ids)       CA club id -> our organisation id
  roster(db, org_id)                the club's public players with career totals
  resolve(db, org_id, pid)          a profile id to the club's visible player
  identity_ids(db, org_id, pid)     the CA participant ids a player carries
  record(db, org_id, pid, seasons)  the player's figures as a spotlight record
  season_years(db, org_id, ca)      the club's seasons with their cricket year
  find(db, org_ids, ids, tails)     players at these clubs by CA id or surname
"""
from __future__ import annotations

import logging
import re
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ca_player_stats as cps

log = logging.getLogger(__name__)

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MERGE_HOPS = 10


def is_uuid(v) -> bool:
    return bool(_UUID.match(str(v or "").lower()))


async def _has_table(db: AsyncSession, name: str) -> bool:
    return bool((await db.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": name})).scalar())


def person(name: str) -> str:
    from app.services.performance_season import _person
    return _person(name)


# ── Which association clubs are ours ─────────────────────────────────────────

async def subscriber_orgs(db: AsyncSession, ca_ids: list[str]) -> dict[str, str]:
    """``{ca club id: organisation id}`` for the clubs on BetterCricket with
    players on file. A synced club's row IS keyed by its Cricket Australia id;
    a club whose row predates that is found through the Club Directory's link
    (``marketing_clubs.existing_org_id``). Archived clubs and association
    workspaces are not clubs here."""
    ids = sorted({str(c).lower() for c in ca_ids if is_uuid(c)})
    if not ids:
        return {}
    keep = ("o.archived_at IS NULL AND COALESCE(o.workspace_kind, '') <> 'association' "
            "AND EXISTS (SELECT 1 FROM players p WHERE p.organisation_id = o.id)")
    rows = (await db.execute(text(
        f"SELECT lower(o.id::text) AS ca, o.id::text AS org FROM organisations o "
        f"WHERE lower(o.id::text) = ANY(CAST(:ids AS text[])) AND {keep}"), {"ids": ids})).mappings().all()
    out = {r["ca"]: r["org"] for r in rows}
    missing = [c for c in ids if c not in out]
    if missing and await _has_table(db, "marketing_clubs"):
        rows = (await db.execute(text(
            f"SELECT lower(mc.grassroots_guid) AS ca, o.id::text AS org FROM marketing_clubs mc "
            f"JOIN organisations o ON o.id = mc.existing_org_id "
            f"WHERE lower(mc.grassroots_guid) = ANY(CAST(:ids AS text[])) AND {keep}"),
            {"ids": missing})).mappings().all()
        for r in rows:
            out.setdefault(r["ca"], r["org"])
    return out


# ── What the public may see of a club ─────────────────────────────────────────

async def _hiding(db: AsyncSession, org_id: str):
    """The club's junior hiding as the PUBLIC gets it (no viewer)."""
    from app.services import junior_hiding
    try:
        return await junior_hiding.resolve(db, org_id, with_players=True)
    except Exception:  # noqa: BLE001 - a club without the feature's tables hides nothing
        log.exception("junior hiding failed for %s", org_id)
        from app.services.session_safety import rollback_keeping
        await rollback_keeping(db)
        return junior_hiding.OFF


_VISIBLE = ("p.organisation_id = CAST(:org AS uuid) AND p.is_public IS NOT FALSE "
            "AND p.privacy_hidden_at IS NULL")


async def _visible_ids(db: AsyncSession, org_id: str) -> list[str]:
    hiding = await _hiding(db, org_id)
    rows = (await db.execute(text(f"SELECT p.id::text FROM players p WHERE {_VISIBLE}"),
                             {"org": org_id})).scalars().all()
    hidden = hiding.player_ids if hiding.enabled else frozenset()
    return [r for r in rows if r.lower() not in hidden]


# ── A club's players ──────────────────────────────────────────────────────────

async def roster(db: AsyncSession, org_id: str) -> list[dict]:
    """The club's public players with their whole-record totals (every grade
    the public may see), for the picker. The player page itself reads the
    profile's figures (``record``); this is the list's guide."""
    ids = await _visible_ids(db, org_id)
    if not ids:
        return []
    rows = (await db.execute(text(
        "SELECT p.id::text AS pid, COALESCE(p.display_name_override, p.name) AS name, "
        "lower(p.grassroots_id) AS ca_id, "
        "COALESCE(SUM(e.matches), 0)::int AS matches, COALESCE(SUM(e.runs), 0)::int AS runs, "
        "COALESCE(SUM(e.wickets), 0)::int AS wickets, COALESCE(SUM(e.catches), 0)::int AS catches "
        "FROM players p LEFT JOIN v_effective_player_season_stats e "
        "  ON e.player_id = p.id AND e.player_id = ANY(CAST(:ids AS uuid[])) "
        "WHERE p.id = ANY(CAST(:ids AS uuid[])) AND COALESCE(p.is_player, TRUE) "
        "GROUP BY p.id, p.display_name_override, p.name, p.grassroots_id"), {"ids": ids})).mappings().all()
    return [{**dict(r), "name": person(r["name"])} for r in rows if r["matches"] or r["runs"] or r["wickets"] or r["catches"]]


async def _merged_into(db: AsyncSession, org_id: str, pid: str) -> str | None:
    """The player a merged-away profile now lives in, following merge after
    merge (undone merges are not followed)."""
    if not await _has_table(db, "merge_logs"):
        return None
    cur, seen = pid.lower(), set()
    for _ in range(MERGE_HOPS):
        if cur in seen:
            return None
        seen.add(cur)
        row = (await db.execute(text(
            "SELECT keep_player_id::text FROM merge_logs WHERE org_id = CAST(:org AS uuid) AND undone_at IS NULL "
            "AND (lower(removed_player_id::text) = :p OR lower(removed_player_playhq_id) = :p) "
            "ORDER BY merged_at DESC LIMIT 1"), {"org": org_id, "p": cur})).scalar()
        if not row:
            return cur if cur != pid.lower() else None
        cur = row.lower()
    return None


async def resolve(db: AsyncSession, org_id: str, pid: str) -> dict | None:
    """``{id, name}`` of the club's player behind a profile id: the club's own
    player id, a Cricket Australia participant id the club holds, or a profile
    the club has merged into another. None when nobody visible holds it (a
    hidden player reads as absent, as on the public site)."""
    pid = (pid or "").lower()
    if not is_uuid(pid):
        return None

    async def find(p: str):
        return (await db.execute(text(
            "SELECT p.id::text AS id, COALESCE(p.display_name_override, p.name) AS name FROM players p "
            f"WHERE {_VISIBLE} AND (p.id = CAST(:u AS uuid) OR lower(p.grassroots_id) = :p OR lower(p.playhq_id) = :p) "
            "ORDER BY (p.id = CAST(:u AS uuid)) DESC LIMIT 1"), {"org": org_id, "p": p, "u": p})).mappings().first()

    row = await find(pid)
    if row is None:
        kept = await _merged_into(db, org_id, pid)
        row = await find(kept) if kept else None
    if row is None:
        return None
    hiding = await _hiding(db, org_id)
    if hiding.enabled and row["id"].lower() in hiding.player_ids:
        return None
    return {"id": row["id"].lower(), "name": person(row["name"])}


async def identity_ids(db: AsyncSession, org_id: str, player_id: str) -> set[str]:
    """Every Cricket Australia participant id this player stands for at the
    club: their own, and those of profiles the club merged into them."""
    out: set[str] = set()
    row = (await db.execute(text(
        "SELECT lower(grassroots_id) AS g, lower(playhq_id) AS h FROM players WHERE id = CAST(:p AS uuid)"),
        {"p": player_id})).mappings().first()
    if row:
        out.update(v for v in (row["g"], row["h"]) if is_uuid(v))
    if await _has_table(db, "merge_logs"):
        frontier, seen = {player_id.lower()}, set()
        for _ in range(MERGE_HOPS):
            frontier -= seen
            if not frontier:
                break
            seen |= frontier
            rows = (await db.execute(text(
                "SELECT lower(removed_player_id::text) AS r, lower(removed_player_playhq_id) AS h FROM merge_logs "
                "WHERE org_id = CAST(:org AS uuid) AND undone_at IS NULL "
                "AND lower(keep_player_id::text) = ANY(CAST(:ids AS text[]))"),
                {"org": org_id, "ids": sorted(frontier)})).mappings().all()
            frontier = set()
            for r in rows:
                out.update(v for v in (r["r"], r["h"]) if is_uuid(v))
                if r["r"]:
                    frontier.add(r["r"])
    from app.services import participant_names as pnames
    return {v for v in out if not pnames.is_placeholder_id(v)}


# ── A player's figures ────────────────────────────────────────────────────────

def _n(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


async def _hs_not_out(db: AsyncSession, player_id: str, hs, season_ids) -> bool:
    if hs is None:
        return False
    clause = " AND season_id = ANY(CAST(:sids AS uuid[]))" if season_ids else ""
    try:
        return bool((await db.execute(text(
            "SELECT bool_or(COALESCE(is_hs_not_out, FALSE)) FROM v_effective_player_season_stats "
            f"WHERE player_id = CAST(:p AS uuid) AND high_score = :hs{clause}"),
            {"p": player_id, "hs": int(hs), **({"sids": season_ids} if season_ids else {})})).scalar())
    except Exception:  # noqa: BLE001 - the star is a nicety, the figures are not
        from app.services.session_safety import rollback_keeping
        await rollback_keeping(db)
        return False


async def record(db: AsyncSession, org_id: str, player_id: str, season_id: str | None = None) -> dict | None:
    """The player's figures as their club's public profile shows them (the
    club's default grade scope, junior grades the club hides left out, games
    raised to the Analysis grid), in the spotlight's record shape plus
    ``club_rates``: the club's own strike rate and economy, which count only
    the innings and spells that carry balls. None when the club holds nothing."""
    from app.models.db import Organisation
    from app.services import grade_scope
    from app.services.aggregations import (
        get_career_batting, get_career_bowling, get_career_fielding, raise_games_to_grid_total,
    )
    from app.services.session_safety import rollback_keeping

    org = await db.get(Organisation, uuid.UUID(org_id))
    hiding = await _hiding(db, org_id)
    scope, _ = await grade_scope.resolve_scope_for_player(
        db, uuid.UUID(org_id), player_id, None,
        auto_widen=bool(getattr(org, "stats_auto_show_played_grades", True)) if org else True,
        hidden_grade_ids=hiding.grade_ids if hiding.enabled else (), senior_tally=True,
    )
    bat = await get_career_batting(db, player_id, season_id, scope=scope)
    bowl = await get_career_bowling(db, player_id, season_id, scope=scope)
    fld = await get_career_fielding(db, player_id, season_id, scope=scope)
    if not (bat or bowl or fld):
        return None
    try:
        await raise_games_to_grid_total(db, player_id, org_id, season_id, scope, bat, bowl, fld)
    except Exception:  # noqa: BLE001 - as the profile does: the figures stand without the raise
        await rollback_keeping(db, *(x for x in (org,) if x is not None))
        log.exception("grid match total failed for %s", player_id)
    bat, bowl, fld = bat or {}, bowl or {}, fld or {}
    games = max(_n(bat.get("games")), _n(bowl.get("games")), _n(fld.get("games")))
    if not games and not _n(bat.get("innings")) and not _n(bowl.get("total_wickets")):
        return None
    inns, runs = _n(bat.get("innings")), _n(bat.get("total_runs"))
    cov = bat.get("strike_rate_coverage") or {}
    # Balls faced only where every innings carries them, so a merge works a
    # strike rate out over the same innings as its runs, or not at all.
    full = bool(cov.get("complete")) and cov.get("basis") != "aggregate" and inns > 0
    sr = bat.get("strike_rate")
    balls_faced = round(runs * 100 / float(sr)) if full and sr else (0 if not runs else None)
    best_w, best_r = cps._best(bowl.get("best_bowling_figures"))
    if best_w is None and bowl.get("best_figures_wickets") is not None:
        best_w = _n(bowl.get("best_figures_wickets"))
    balls = bowl.get("total_balls")
    if balls is None:
        o = float(bowl.get("total_overs") or 0)
        balls = int(o) * 6 + round((o - int(o)) * 10)
    season_ids = [season_id] if season_id else None
    rec = {
        **cps.blank(),
        "matches": games, "inns": inns, "runs": runs, "not_outs": _n(bat.get("not_outs")),
        "balls_faced": balls_faced, "hs": _n(bat.get("high_score")),
        "hs_not_out": await _hs_not_out(db, player_id, bat.get("high_score"), season_ids),
        "fifties": _n(bat.get("fifties")), "hundreds": _n(bat.get("hundreds")), "ducks": _n(bat.get("ducks")),
        "fours": bat.get("total_fours") if bat.get("total_fours") else None,
        "sixes": bat.get("total_sixes") if bat.get("total_sixes") else None,
        "bowl_inns": _n(bowl.get("bowling_innings")), "balls": _n(balls), "maidens": _n(bowl.get("total_maidens")),
        "wickets": _n(bowl.get("total_wickets")), "bowl_runs": _n(bowl.get("total_runs")),
        "best_w": best_w, "best_r": best_r, "five_fors": _n(bowl.get("five_fors")),
        "catches": _n(fld.get("total_catches")), "stumpings": _n(fld.get("total_stumpings")),
        "run_outs": _n(fld.get("total_run_outs")),
    }
    rec["club_rates"] = {
        "bat_sr": float(sr) if sr is not None else None,
        "econ": float(bowl["economy"]) if bowl.get("economy") is not None else None,
        "bowl_sr": float(bowl["bowling_strike_rate"]) if bowl.get("bowling_strike_rate") is not None else None,
    }
    return rec


# ── Seasons ───────────────────────────────────────────────────────────────────

async def season_years(db: AsyncSession, org_id: str, ca_seasons: list[dict]) -> list[dict]:
    """The club's seasons, newest first: ``[{id, name, year}]``, ``year`` the
    cricket year (July to June). A synced season takes Cricket Australia's
    start date (``ca_seasons``, matched on ``grassroots_id``); an imported or
    hand-made season takes its name, then its year column
    (``season_resolve.season_of``)."""
    from app.services.season_resolve import season_start_year

    by_ca = {s["id"]: s for s in ca_seasons or []}
    rows = (await db.execute(text(
        "SELECT id::text AS id, name, year, lower(grassroots_id) AS g FROM seasons "
        "WHERE organisation_id = CAST(:org AS uuid)"), {"org": org_id})).mappings().all()
    out = []
    for r in rows:
        ca = by_ca.get(r["g"] or "")
        year = ca["year"] if ca and ca.get("year") else None
        if not year:
            start = season_start_year(r["name"] or "") or r["year"]
            year = f"{start}-{str(start + 1)[-2:]}" if start else None
        out.append({"id": r["id"].lower(), "name": r["name"] or "", "year": year,
                    "start": (ca or {}).get("start") or ""})
    out.sort(key=lambda s: (s["year"] or "", s["start"]), reverse=True)
    return out


# ── Finding a player at other clubs ───────────────────────────────────────────

async def find(db: AsyncSession, org_by_ca: dict[str, str], ids: list[str], tails: list[str]) -> list[dict]:
    """Visible players at these clubs whose Cricket Australia id is one of
    ``ids`` (their own, or a profile merged into them), or whose name ends in
    one of ``tails``. ``[{ca_club, pid, name, match_ids, matches, runs,
    wickets, catches}]``, totals as the roster gives them."""
    out = []
    for ca_club, org_id in org_by_ca.items():
        roster_rows = {r["pid"]: r for r in await roster(db, org_id)}
        if not roster_rows:
            continue
        hits: dict[str, dict] = {}
        if ids:
            rows = (await db.execute(text(
                "SELECT p.id::text AS pid FROM players p "
                "WHERE p.id = ANY(CAST(:vis AS uuid[])) AND (lower(p.grassroots_id) = ANY(CAST(:ids AS text[])) "
                "OR lower(p.playhq_id) = ANY(CAST(:ids AS text[])))"),
                {"vis": list(roster_rows), "ids": ids})).scalars().all()
            for pid in rows:
                hits.setdefault(pid.lower(), {"by": "id"})
            for cid in ids:
                kept = await _merged_into(db, org_id, cid)
                if kept and kept in roster_rows:
                    hits.setdefault(kept, {"by": "id"})
        if tails:
            for pid, r in roster_rows.items():
                low = (r["name"] or "").lower()
                if any(low.endswith(t) for t in tails):
                    hits.setdefault(pid.lower(), {"by": "name"})
        for pid, h in hits.items():
            r = roster_rows.get(pid)
            if r:
                out.append({"ca_club": ca_club, "pid": pid, "name": r["name"], "by": h["by"],
                            "matches": r["matches"], "runs": r["runs"], "wickets": r["wickets"],
                            "catches": r["catches"]})
    return out
