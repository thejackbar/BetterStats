"""Extras a club types for one innings of a synced match whose Cricket Australia card has them wrong.

Reported by a club typing old scorebooks: the book says 125, the card says 96, and the 29 extras are
missing from Cricket Australia's card altogether. The scorecard shows the batters' runs plus the
card's `totalExtras`, so the innings read 29 short and the fall of wickets did not add up.

What is stored and how it is read:

* one row per club, game and innings in ``innings_extras_overrides`` (migration 419), with no
  foreign key to `games` so a Full Rebuild keeps it. Only a synced match: an uploaded or imported
  card already carries the club's own extras (Manual entries);
* the scorecard route puts the typed extras (and the itemised split where one was typed) in place of
  the card's for that innings, for the club that typed them. Nothing about a player changes: extras
  belong to no batter or bowler;
* the team records read ``total_runs``, the batters' runs on the card when the club saved plus the
  typed extras, in place of Cricket Australia's innings total. ``bat_runs`` is kept beside it, so a
  card whose batting changed afterwards can be spotted (the editor shows it);
* every save and reset writes an ``audit_events`` row (area ``scorecard``).
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

PARTS = ("byes", "leg_byes", "wides", "no_balls", "penalties")
MAX_EXTRAS = 500


def innings_number(inn: dict) -> int:
    return inn.get("inningsOrder") or inn.get("inningsNumber") or 1


def bat_runs(inn: dict) -> int:
    """The batters' runs on one innings of the card."""
    return sum(int(b.get("runsScored") or 0) for b in inn.get("batting") or [])


def card_breakdown(inn: dict) -> dict:
    """Cricket Australia's own split for an innings (the same fields `games._extras_breakdown` reads)."""
    return {"wides": inn.get("wideBalls"), "no_balls": inn.get("noBalls"), "byes": inn.get("byesRuns"),
            "leg_byes": inn.get("legByesRuns"), "penalties": inn.get("penalties")}


async def load(db: AsyncSession, org_id, game_id) -> dict[int, dict]:
    rows = (await db.execute(text("""
        SELECT innings_number, extras_total, byes, leg_byes, wides, no_balls, penalties,
               bat_runs, total_runs, updated_at
          FROM innings_extras_overrides
         WHERE org_id = CAST(:o AS UUID) AND game_id = CAST(:g AS UUID)
    """), {"o": str(org_id), "g": str(game_id)})).mappings().all()
    return {r["innings_number"]: dict(r) for r in rows}


def overlay(innings_totals: dict, typed: dict[int, dict]) -> dict:
    """The scorecard's per-innings totals with the club's typed extras in place. Changes the dict
    in place and returns it. `runs` is the batters' runs and is left alone: the page adds extras."""
    for num, t in typed.items():
        meta = innings_totals.get(num)
        if meta is None:
            continue
        meta["extras"] = t["extras_total"]
        split = {k: t.get(k) for k in PARTS}
        if any(v is not None for v in split.values()):
            meta["extras_breakdown"] = {"byes": split["byes"], "leg_byes": split["leg_byes"],
                                        "wides": split["wides"], "no_balls": split["no_balls"],
                                        "penalties": split["penalties"]}
        meta["extras_corrected"] = True
    return innings_totals


def clean(body: dict) -> tuple[Optional[dict], list[str]]:
    """Check what a person typed. Returns (row, errors). The total is the sum of the split when a
    split is typed; a typed total that disagrees with it is refused."""
    errors: list[str] = []
    split = {}
    for k in PARTS:
        v = body.get(k)
        if v is None or v == "":
            split[k] = None
            continue
        try:
            v = int(v)
        except (TypeError, ValueError):
            errors.append(f"{k.replace('_', ' ').capitalize()} has to be a whole number.")
            continue
        if v < 0 or v > MAX_EXTRAS:
            errors.append(f"{k.replace('_', ' ').capitalize()} has to be between 0 and {MAX_EXTRAS}.")
            continue
        split[k] = v
    total = body.get("extras_total")
    if total is not None and total != "":
        try:
            total = int(total)
        except (TypeError, ValueError):
            errors.append("Extras has to be a whole number.")
            total = None
        else:
            if total < 0 or total > MAX_EXTRAS:
                errors.append(f"Extras has to be between 0 and {MAX_EXTRAS}.")
    else:
        total = None
    if errors:
        return None, errors
    parts = [v for v in split.values() if v is not None]
    if parts:
        s = sum(parts)
        if total is not None and total != s:
            return None, [f"The extras typed add up to {s}, not {total}. Fix one or leave the total blank."]
        total = s
    if total is None:
        return None, ["Type the innings' extras, as a total or split into byes, leg byes, wides, no balls and penalties."]
    return {"extras_total": total, **split}, []


async def save(db: AsyncSession, org_id, user_id, game_id, num: int, row: dict, card_inn: dict) -> dict:
    b = bat_runs(card_inn)
    await db.execute(text("""
        INSERT INTO innings_extras_overrides
            (org_id, game_id, innings_number, extras_total, byes, leg_byes, wides, no_balls, penalties,
             bat_runs, total_runs, entered_by)
        VALUES (CAST(:o AS UUID), CAST(:g AS UUID), :i, :t, :b1, :lb, :wd, :nb, :pen, :br, :tr, :u)
        ON CONFLICT (org_id, game_id, innings_number) DO UPDATE SET
            extras_total = EXCLUDED.extras_total, byes = EXCLUDED.byes, leg_byes = EXCLUDED.leg_byes,
            wides = EXCLUDED.wides, no_balls = EXCLUDED.no_balls, penalties = EXCLUDED.penalties,
            bat_runs = EXCLUDED.bat_runs, total_runs = EXCLUDED.total_runs,
            entered_by = EXCLUDED.entered_by, updated_at = NOW()
    """), {"o": str(org_id), "g": str(game_id), "i": num, "t": row["extras_total"],
           "b1": row["byes"], "lb": row["leg_byes"], "wd": row["wides"], "nb": row["no_balls"],
           "pen": row["penalties"], "br": b, "tr": b + row["extras_total"], "u": user_id})
    return {"bat_runs": b, "total_runs": b + row["extras_total"]}


async def remove(db: AsyncSession, org_id, game_id, num: int) -> int:
    res = await db.execute(text(
        "DELETE FROM innings_extras_overrides WHERE org_id = CAST(:o AS UUID) "
        "AND game_id = CAST(:g AS UUID) AND innings_number = :i"),
        {"o": str(org_id), "g": str(game_id), "i": num})
    return res.rowcount or 0


def editor(card: dict, typed: dict[int, dict], team_names: dict) -> list[dict]:
    """Each innings of the card: Cricket Australia's extras and total, and the club's typed figure."""
    out = []
    for inn in card.get("innings") or []:
        num = innings_number(inn)
        t = typed.get(num)
        b = bat_runs(inn)
        out.append({
            "innings_number": num,
            "batting_team": team_names.get(str(inn.get("battingTeamId") or "").lower()),
            "bat_runs": b,
            "card_extras": inn.get("totalExtras"),
            "card_breakdown": card_breakdown(inn),
            "card_total": inn.get("runsScored"),
            "typed": ({"extras_total": t["extras_total"], **{k: t.get(k) for k in PARTS},
                       "total_runs": t["total_runs"], "saved_bat_runs": t["bat_runs"],
                       "batting_changed": t["bat_runs"] is not None and t["bat_runs"] != b}
                      if t else None),
        })
    return out
