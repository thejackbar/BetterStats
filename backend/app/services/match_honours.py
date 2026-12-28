"""Bowling honours written from scorecards: the hat-trick tick and 10 wickets in a match.

A club typing old scorebooks into the match page should not have to go to Achievements and add each
honour by hand. Both write a normal ``player_achievements`` row (category ``Milestone``), linked to
the match (``linked_game_id``), because the honour board, the player's Honours tab, yearbooks and
StatLab's hat-trick board already read that table. ``source`` says which tool wrote a row, and each
tool only ever removes rows carrying its own source: a club's typed honours are never deleted.

HAT-TRICK (`set_hat_trick`). A hat-trick cannot be worked out from a scorecard (it needs the order
of the balls), so a person ticks it against a bowler on the match page. One per player per match.
Ticking links the player's one typed, unlinked hat-trick of that season if there is exactly one
(so a hat-trick already typed is not counted twice), else adds a row with source ``hat_trick_tick``.
Unticking deletes a row the tick wrote and only unlinks a row a person typed.

10 WICKETS IN A MATCH (`reconcile`). Worked out from the club's own bowling rows: a player of the
club whose spells in one match add up to ten wickets or more. Kept in line after every sync and
after a hand-entered game is saved, the way automatic premierships are (`services/premierships.py`):

* rows written here carry ``auto_created`` TRUE and source ``ten_wicket_match``; only those are
  updated or removed. A person who edits one owns it (the achievements router clears
  ``auto_created``); a person who deletes one leaves a ``match_honour_exclusions`` row, so it is not
  written back;
* a typed "10 Wickets in a Match" honour is respected: per person and season year, a typed row
  linked to the match covers it; unlinked typed rows at least as many as the matches cover them (a
  1:1 pair is linked) and any automatic twin is removed; fewer typed rows than matches and nothing is
  guessed;
* a player who asked to be removed gets nothing, and junior grades a club hides are skipped;
* a reconcile that would remove more than half of its own rows removes none (a damaged read).
"""
from __future__ import annotations

import logging
import re
import uuid
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import async_session_maker
from app.services import honours, junior_hiding
from app.services.club_grades import club_game_sql

logger = logging.getLogger(__name__)

CATEGORY = "Milestone"
HAT_TRICK_SUB, HAT_TRICK = "Hat Tricks", "Hat Trick"
TEN_WM_SUB, TEN_WM = "Bowling", "10 Wickets in a Match"
SRC_HAT_TRICK = "hat_trick_tick"
SRC_TEN_WM = "ten_wicket_match"
TEN = 10

# What a person may have typed for either honour. StatLab's hat-trick board reads the same family.
HAT_TRICK_SQL = ("(LOWER(COALESCE(pa.subcategory, '')) = 'hat tricks' OR LOWER(pa.achievement) = 'hat trick' "
                 "OR LOWER(pa.achievement) LIKE 'hat-trick%' OR LOWER(pa.achievement) LIKE 'hat trick%')")
TEN_WM_SQL = ("(LOWER(pa.achievement) LIKE '10 wicket%' OR LOWER(pa.achievement) LIKE 'ten wicket%' "
              "OR LOWER(REPLACE(pa.achievement, ' ', '')) IN ('10w/m', '10wm', '10wkts/match'))")


class HonourError(ValueError):
    """Something the club asked for that cannot be done. The message is shown to the admin."""


# ─── The match and its season, as the club sees them ─────────────────────────

async def club_match(db: AsyncSession, org_id, game_id) -> Optional[dict]:
    """The club's match (synced or hand-entered), with what an honour row needs, or None."""
    row = (await db.execute(text(f"""
        SELECT g.id, g.played_at, g.grade_id, g.source, g.opp_club_name, g.home_team, g.away_team,
               s.id AS season_id, s.name AS season_name, s.year AS season_year,
               s.organisation_id AS season_org
          FROM v_effective_games g
          LEFT JOIN seasons s ON s.id = g.season_id
         WHERE g.id::text = :g AND {club_game_sql('g', 'org')}
    """), {"g": str(game_id), "org": str(org_id)})).mappings().first()
    return dict(row) if row else None


async def _own_season_by_name(db: AsyncSession, org_id) -> dict:
    rows = (await db.execute(text(
        "SELECT id, name FROM seasons WHERE organisation_id = CAST(:o AS UUID)"), {"o": str(org_id)})).all()
    return {(n or "").strip().lower(): str(i) for i, n in rows}


def season_value(m: dict, org_id, own_by_name: dict) -> Optional[str]:
    """What an honour's `season` holds: the club's own season id where the match sits in it or in
    one of the same name; otherwise the season's name. A shared fixture's grade (so its season) can
    be the other club's, and an honour must never point the club at another club's season."""
    if m.get("season_id") is None:
        return None
    if str(m.get("season_org")) == str(org_id):
        return str(m["season_id"])
    own = own_by_name.get((m.get("season_name") or "").strip().lower())
    return own or honours.season_label(m.get("season_name"))


def _year(m: dict) -> Optional[int]:
    return honours.year_of(honours.season_label(m.get("season_name")), m.get("season_year"))


def _opp(m: dict) -> Optional[str]:
    return m.get("opp_club_name") or None


def _when(m: dict) -> str:
    d = m.get("played_at")
    return d.strftime("%-d %b %Y") if d is not None and hasattr(d, "strftime") else ""


# ─── Hat-tricks ──────────────────────────────────────────────────────────────

async def hat_trick_state(db: AsyncSession, org_id, game_id) -> Optional[dict]:
    """The club's bowlers in this match who took three wickets or more in an innings, each with
    whether a hat-trick is recorded against them for it. None when the match is not the club's."""
    m = await club_match(db, org_id, game_id)
    if m is None:
        return None
    bowlers = (await db.execute(text("""
        SELECT bs.player_id::text AS player_id, COALESCE(p.display_name_override, p.name) AS name,
               MAX(bs.wickets) AS best, SUM(bs.wickets) AS wickets
          FROM v_effective_bowling_spells bs
          JOIN players p ON p.id = bs.player_id AND p.organisation_id = CAST(:o AS UUID)
         WHERE bs.game_id = CAST(:g AS UUID)
         GROUP BY bs.player_id, COALESCE(p.display_name_override, p.name)
        HAVING MAX(bs.wickets) >= 3
         ORDER BY MAX(bs.wickets) DESC, 2
    """),
        {"o": str(org_id), "g": str(m["id"])})).mappings().all()
    ticked = await hat_trick_players(db, org_id, m["id"])
    return {"game_id": str(m["id"]),
            "bowlers": [{**dict(b), "best": int(b["best"] or 0), "wickets": int(b["wickets"] or 0),
                         "hat_trick": b["player_id"] in ticked} for b in bowlers]}


async def hat_trick_players(db: AsyncSession, org_id, game_id) -> set[str]:
    """Players of the club with a hat-trick recorded against this match."""
    rows = (await db.execute(text(f"""
        SELECT DISTINCT pa.player_id::text FROM player_achievements pa
         WHERE pa.org_id = CAST(:o AS UUID) AND pa.linked_game_id = CAST(:g AS UUID)
           AND pa.player_id IS NOT NULL AND {HAT_TRICK_SQL}
    """), {"o": str(org_id), "g": str(game_id)})).all()
    return {r[0] for r in rows}


async def hat_tricks_on_card(db: AsyncSession, game_id, player_ids) -> set[str]:
    """Of the players shown on a scorecard, those whose own club recorded a hat-trick against this
    match. A fixture between two BetterCricket clubs is read from either side, and each side's players
    carry their own club's ids, so the honour is read from the player's club (``pa.org_id`` is the
    club the player belongs to), not from the club the card happens to be read from. Only ids already
    on the card are asked about, so a player the card leaves unlinked (hidden) is never named."""
    ids = sorted({str(p) for p in player_ids if p})
    if not ids:
        return set()
    rows = (await db.execute(text(f"""
        SELECT DISTINCT pa.player_id::text FROM player_achievements pa
          JOIN players p ON p.id = pa.player_id AND p.organisation_id = pa.org_id
         WHERE pa.linked_game_id = CAST(:g AS UUID)
           AND pa.player_id = ANY(CAST(:ids AS uuid[])) AND {HAT_TRICK_SQL}
    """), {"g": str(game_id), "ids": ids})).all()
    return {r[0] for r in rows}


async def set_hat_trick(db: AsyncSession, org_id, game_id, player_id, on: bool) -> dict:
    """Tick or untick a hat-trick for one of the club's bowlers in one of its matches. Commits.
    Returns ``{"hat_trick": bool, "action": created|linked|deleted|unlinked|unchanged}``."""
    m = await club_match(db, org_id, game_id)
    if m is None:
        raise HonourError("That match is not one of this club's.")
    pid = str(player_id)
    player = (await db.execute(text("""
        SELECT COALESCE(p.display_name_override, p.name) AS name,
               (SELECT MAX(bs.wickets) FROM v_effective_bowling_spells bs
                 WHERE bs.game_id = CAST(:g AS UUID) AND bs.player_id = p.id) AS best
          FROM players p WHERE p.id::text = :p AND p.organisation_id = CAST(:o AS UUID)
    """), {"p": pid, "o": str(org_id), "g": str(m["id"])})).mappings().first()
    if player is None:
        raise HonourError("That player is not one of this club's.")
    args = {"o": str(org_id), "g": str(m["id"]), "p": pid}
    linked = (await db.execute(text(f"""
        SELECT pa.id, pa.source FROM player_achievements pa
         WHERE pa.org_id = CAST(:o AS UUID) AND pa.linked_game_id = CAST(:g AS UUID)
           AND pa.player_id = CAST(:p AS UUID) AND {HAT_TRICK_SQL}
         ORDER BY pa.id
    """), args)).mappings().all()

    if not on:
        if not linked:
            return {"hat_trick": False, "action": "unchanged"}
        ours = [r["id"] for r in linked if r["source"] == SRC_HAT_TRICK]
        theirs = [r["id"] for r in linked if r["source"] != SRC_HAT_TRICK]
        if ours:
            await db.execute(text(
                "DELETE FROM player_achievements WHERE id = ANY(:ids) AND org_id = CAST(:o AS UUID) "
                "AND source = :src"), {"ids": ours, "o": str(org_id), "src": SRC_HAT_TRICK})
        if theirs:
            # Typed by a person: the honour stays theirs, only the link to this match goes.
            await db.execute(text(
                "UPDATE player_achievements SET linked_game_id = NULL "
                "WHERE id = ANY(:ids) AND org_id = CAST(:o AS UUID)"), {"ids": theirs, "o": str(org_id)})
        await db.commit()
        return {"hat_trick": False, "action": "deleted" if ours else "unlinked"}

    if linked:
        return {"hat_trick": True, "action": "unchanged"}
    if (player["best"] or 0) < 3:
        raise HonourError(f"{player['name']} did not take three wickets in an innings in this match.")
    # A hat-trick the club already typed for that season, unlinked: link it rather than count it twice.
    year = _year(m)
    typed = (await db.execute(text(f"""
        SELECT pa.id, COALESCE(s.name, pa.season) AS season_name, s.year AS season_year
          FROM player_achievements pa
          {honours._SEASON_JOIN}
         WHERE pa.org_id = CAST(:o AS UUID) AND pa.player_id = CAST(:p AS UUID)
           AND pa.linked_game_id IS NULL AND {HAT_TRICK_SQL}
    """), args)).mappings().all()
    same_year = [r for r in typed
                 if year is not None and honours.year_of(honours.season_label(r["season_name"]), r["season_year"]) == year]
    if len(same_year) == 1:
        await db.execute(text(
            "UPDATE player_achievements SET linked_game_id = CAST(:g AS UUID) "
            "WHERE id = :id AND org_id = CAST(:o AS UUID) AND linked_game_id IS NULL"),
            {"g": str(m["id"]), "id": same_year[0]["id"], "o": str(org_id)})
        await db.commit()
        return {"hat_trick": True, "action": "linked"}
    own = await _own_season_by_name(db, org_id)
    detail = " ".join(x for x in (f"v {_opp(m)}" if _opp(m) else "", _when(m)) if x) or None
    await db.execute(text("""
        INSERT INTO player_achievements
            (org_id, player_id, player_name, season, category, subcategory, achievement, detail,
             linked_game_id, auto_created, source)
        VALUES (CAST(:o AS UUID), CAST(:p AS UUID), :name, :season, :cat, :sub, :ach, :detail,
                CAST(:g AS UUID), FALSE, :src)
    """), {**args, "name": player["name"], "season": season_value(m, org_id, own), "cat": CATEGORY,
           "sub": HAT_TRICK_SUB, "ach": HAT_TRICK, "detail": detail, "src": SRC_HAT_TRICK})
    await db.commit()
    return {"hat_trick": True, "action": "created"}


# ─── 10 wickets in a match ───────────────────────────────────────────────────

async def ten_wicket_matches(db: AsyncSession, org_id) -> list[dict]:
    """Every (match, player) where one of the club's players took ten wickets or more, from the
    effective views (so a match the club left out of its stats is left out here too)."""
    rows = (await db.execute(text(f"""
        WITH hauls AS (
            SELECT bs.game_id, bs.player_id, SUM(bs.wickets)::int AS wickets, SUM(bs.runs)::int AS runs,
                   STRING_AGG(bs.wickets::text || '/' || COALESCE(bs.runs::text, '?'), ' & '
                              ORDER BY bs.innings_number) AS figures,
                   COUNT(*) AS spells
              FROM v_effective_bowling_spells bs
              JOIN players p ON p.id = bs.player_id AND p.organisation_id = CAST(:org AS UUID)
                            AND p.privacy_hidden_at IS NULL
             GROUP BY bs.game_id, bs.player_id
            HAVING SUM(bs.wickets) >= {TEN}
        )
        SELECT h.game_id::text AS game_id, h.player_id::text AS player_id,
               COALESCE(p.display_name_override, p.name) AS player_name,
               h.wickets, h.runs, h.figures, h.spells,
               g.played_at, g.grade_id::text AS grade_id, g.opp_club_name,
               s.id AS season_id, s.name AS season_name, s.year AS season_year,
               s.organisation_id AS season_org
          FROM hauls h
          JOIN players p ON p.id = h.player_id
          JOIN v_effective_games g ON g.id = h.game_id
          LEFT JOIN seasons s ON s.id = g.season_id
         WHERE {club_game_sql('g', 'org')}
         ORDER BY g.played_at, h.game_id
    """), {"org": str(org_id)})).mappings().all()
    hiding = await junior_hiding.resolve(db, org_id, with_players=False)
    hidden = {str(g) for g in hiding.grade_ids} if hiding.active else set()
    return [dict(r) for r in rows if not (r["grade_id"] and r["grade_id"] in hidden)]


def _ten_wm_detail(h: dict) -> str:
    figs = f"{h['wickets']}/{h['runs']}" if h.get("runs") is not None else f"{h['wickets']} wickets"
    if (h.get("spells") or 0) > 1 and h.get("figures"):
        figs += f" ({h['figures']})"
    opp = h.get("opp_club_name")
    return f"{figs} v {opp}" if opp else figs


async def _ten_wm_rows(db: AsyncSession, org_id) -> list[dict]:
    res = await db.execute(text(f"""
        SELECT pa.id, pa.player_id::text AS player_id, pa.player_name,
               COALESCE(s.name, pa.season) AS season_name, s.year AS season_year,
               pa.detail, pa.linked_game_id::text AS linked_game_id, pa.auto_created, pa.source
          FROM player_achievements pa
          {honours._SEASON_JOIN}
         WHERE pa.org_id = CAST(:o AS UUID) AND {TEN_WM_SQL}
    """), {"o": str(org_id)})
    return [dict(r) for r in res.mappings().all()]


def _ours(r: dict) -> bool:
    return bool(r["auto_created"]) and r["source"] == SRC_TEN_WM


async def plan(db: AsyncSession, org_id) -> dict:
    """What `reconcile` would do, as data. Reads only."""
    hauls = await ten_wicket_matches(db, org_id)
    rows = await _ten_wm_rows(db, org_id)
    excluded = {(str(g), str(p)) for g, p in (await db.execute(text(
        "SELECT game_id, player_id FROM match_honour_exclusions "
        "WHERE org_id = CAST(:o AS UUID) AND source = :src"), {"o": str(org_id), "src": SRC_TEN_WM})).all()}
    own = await _own_season_by_name(db, org_id)

    want = {(h["game_id"], h["player_id"]): h for h in hauls}
    out = {"create": [], "link": [], "update_detail": [], "delete": [], "supersede": [],
           "ambiguous": 0, "matches": len(hauls)}

    auto_for: dict[tuple, int] = {}
    typed_linked: set[tuple] = set()
    for r in rows:
        g = r["linked_game_id"]
        if _ours(r):
            key = (g, r["player_id"])
            if g and key in want and key not in auto_for:
                auto_for[key] = r["id"]
                d = _ten_wm_detail(want[key])
                if (r["detail"] or None) != d:
                    out["update_detail"].append({"id": r["id"], "detail": d})
            else:
                out["delete"].append(r["id"])   # ours, and no longer true (or a duplicate of ours)
        elif g and r["player_id"]:
            typed_linked.add((g, r["player_id"]))

    typed_open: dict[tuple, list[dict]] = {}
    for r in rows:
        if _ours(r) or r["linked_game_id"]:
            continue
        year = honours.year_of(honours.season_label(r["season_name"]), r["season_year"])
        typed_open.setdefault((honours._person_key(r["player_id"], r["player_name"]), year), []).append(r)

    by_person: dict[tuple, list[tuple]] = {}
    for key, h in want.items():
        if key in typed_linked:
            if key in auto_for:
                out["supersede"].append(auto_for[key])
            continue
        by_person.setdefault((h["player_id"], h["player_name"], _year(h)), []).append(key)

    for (pid, name, year), keys in by_person.items():
        typed = (typed_open.get((honours._person_key(pid, name), year))
                 or typed_open.get((honours._person_key(None, name), year)) or [])
        if not typed:
            for key in keys:
                if key in auto_for or key in excluded:
                    continue
                h = want[key]
                out["create"].append({"game_id": key[0], "player_id": pid, "player_name": name,
                                      "season": season_value(h, org_id, own), "detail": _ten_wm_detail(h)})
            continue
        if len(typed) >= len(keys):
            # The club typed these: ours go, and a single pair is linked.
            for key in keys:
                if key in auto_for:
                    out["supersede"].append(auto_for[key])
            if len(typed) == 1 and len(keys) == 1:
                out["link"].append({"id": typed[0]["id"], "game_id": keys[0][0]})
        else:
            out["ambiguous"] += len(keys)
    return out


async def reconcile(db: AsyncSession, org_id, apply: bool = True) -> dict:
    """Bring a club's automatic 10 wickets in a match honours in line with its bowling. Commits
    when ``apply``. Returns counts."""
    if apply:
        got = (await db.execute(text("SELECT pg_try_advisory_xact_lock(hashtext(:k))"),
                                {"k": f"ten_wicket_match:{org_id}"})).scalar()
        if not got:
            return {"skipped": "another run is in progress"}
    p = await plan(db, org_id)
    report = {k: (len(v) if isinstance(v, list) else v) for k, v in p.items()}
    report["applied"] = bool(apply)
    if not apply:
        report["preview"] = {"create": p["create"][:200], "delete": p["delete"][:200]}
        return report
    o = str(org_id)
    for c in p["create"]:
        await db.execute(text("""
            INSERT INTO player_achievements
                (org_id, player_id, player_name, season, category, subcategory, achievement, detail,
                 linked_game_id, auto_created, source)
            SELECT CAST(:o AS UUID), CAST(:p AS UUID), :name, :season, :cat, :sub, :ach, :detail,
                   CAST(:g AS UUID), TRUE, :src
            WHERE NOT EXISTS (
                SELECT 1 FROM player_achievements x
                 WHERE x.org_id = CAST(:o AS UUID) AND x.player_id = CAST(:p AS UUID)
                   AND x.linked_game_id = CAST(:g AS UUID) AND x.source = :src)
        """), {"o": o, "p": c["player_id"], "name": c["player_name"], "season": c["season"],
               "cat": CATEGORY, "sub": TEN_WM_SUB, "ach": TEN_WM, "detail": c["detail"],
               "g": c["game_id"], "src": SRC_TEN_WM})
    for l in p["link"]:
        await db.execute(text(
            "UPDATE player_achievements SET linked_game_id = CAST(:g AS UUID) "
            "WHERE id = :id AND org_id = CAST(:o AS UUID) AND linked_game_id IS NULL"),
            {"g": l["game_id"], "id": l["id"], "o": o})
    for u in p["update_detail"]:
        await db.execute(text(
            "UPDATE player_achievements SET detail = :d WHERE id = :id AND org_id = CAST(:o AS UUID) "
            "AND auto_created = TRUE AND source = :src"), {"d": u["detail"], "id": u["id"], "o": o, "src": SRC_TEN_WM})
    total = (await db.execute(text(
        "SELECT COUNT(*) FROM player_achievements WHERE org_id = CAST(:o AS UUID) "
        "AND auto_created = TRUE AND source = :src"), {"o": o, "src": SRC_TEN_WM})).scalar() or 0
    if p["delete"] and len(p["delete"]) > max(5, total // 2):
        report["delete_blocked"] = len(p["delete"])
        p["delete"] = []
    gone = p["delete"] + p["supersede"]
    if gone:
        # Only what this module wrote: the predicate is the guarantee.
        await db.execute(text(
            "DELETE FROM player_achievements WHERE id = ANY(:ids) AND org_id = CAST(:o AS UUID) "
            "AND auto_created = TRUE AND source = :src"), {"ids": gone, "o": o, "src": SRC_TEN_WM})
    await db.commit()
    return report


async def maybe_reconcile(org_id) -> dict:
    """After a sync or a hand-entered game is saved: reconcile on its own session. Never raises,
    because an honours failure must not read as a sync or save failure."""
    try:
        async with async_session_maker() as db:
            return {"ran": True, **(await reconcile(db, org_id, apply=True))}
    except Exception as e:
        logger.warning("10 wickets in a match reconcile failed for %s: %s", org_id, e)
        return {"ran": False, "reason": "error"}


async def exclude_auto_honour(db: AsyncSession, org_id, achievement_id: int) -> None:
    """Called before an achievement is deleted: if it is an automatic 10 wickets in a match honour,
    remember that a person removed it, so the next reconcile does not write it back."""
    await db.execute(text("""
        INSERT INTO match_honour_exclusions (org_id, game_id, player_id, source)
        SELECT org_id, linked_game_id, player_id, source FROM player_achievements
         WHERE id = :id AND org_id = CAST(:o AS UUID) AND auto_created = TRUE AND source = :src
           AND linked_game_id IS NOT NULL AND player_id IS NOT NULL
        ON CONFLICT DO NOTHING
    """), {"id": achievement_id, "o": str(org_id), "src": SRC_TEN_WM})
