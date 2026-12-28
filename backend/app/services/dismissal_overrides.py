"""How a batter was out, typed by a club for its own innings of a synced match.

Reported by Piara Waters, typing ten years of scorebooks against their synced matches: on some older
cards the how-out is blank, though the catches are recorded under fielding. Whoever scored the game in
MyCricket or PlayHQ never filled it in, and the association will not unlock those games. A blank
how-out also cost the batter stats: every duck count in StatLab needs a dismissal recorded, so an out
for 0 with nothing typed was never a duck.

What the club can change, and what it cannot:

* the METHOD of a dismissal (caught, bowled, lbw, ...) and the names that go with it, for a batter the
  card has as OUT. Whether the batter was out is Cricket Australia's call and stays as the card has it:
  a not out, a retired hurt and a did-not-bat are not offered, because flipping one would move the
  batter's average away from CA's own season figures;
* only the club's own batters. A typed fielder or bowler is a name and nothing more: the catches and
  wickets the card credits stay as they are, so nothing is counted twice.

Where it lives and how it is read:

* one row per club, game, innings and batting spot in ``batting_dismissal_overrides`` (migration 425),
  with no foreign key to `games` or `players` (see the DDL module);
* `apply` writes the typed method onto the club's stored ``batting_innings`` row for that spot
  (``dismissal_type``, ``caught_behind``), so every figure reads it through the effective views as it
  reads a synced dismissal. Sync stores a game's rows again on a re-read and a Full Rebuild, so it calls
  `apply_in_sync` after storing them, as it does for a typed fall of wickets. Reset puts back what sync
  writes from the card;
* the match page shows the typed line in place of the card's, for the club that typed it
  (`overlay_scorecard`). Another club reading the same fixture sees the card as it is;
* every save and reset writes an ``audit_events`` row (area ``scorecard``).
"""
from __future__ import annotations

import logging
import re
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import dismissal

logger = logging.getLogger(__name__)

# key -> (label, the short form sync stores and every reader matches on, takes a fielder, takes a bowler)
METHODS: dict[str, tuple[str, str, bool, bool]] = {
    "c": ("Caught", "c", True, True),
    "c&b": ("Caught and bowled", "c", False, True),
    "b": ("Bowled", "b", False, True),
    "lbw": ("LBW", "lbw", False, True),
    "st": ("Stumped", "st", True, True),
    "run out": ("Run out", "run out", True, False),
    "hit wicket": ("Hit wicket", "hit wicket", False, True),
    "retired": ("Retired out", "retired", False, False),
    "obstructing": ("Obstructing the field", "obstructing", False, False),
    "handled the ball": ("Handled the ball", "handled the ball", False, False),
    "hit the ball twice": ("Hit the ball twice", "hit the ball twice", False, False),
    "timed out": ("Timed out", "timed out", False, False),
}
MAX_NAME = 60
_DNB = ("absent", "did not bat", "dnb")


def innings_number(inn: dict) -> int:
    return inn.get("inningsOrder") or inn.get("inningsNumber") or 1


def _name(v) -> Optional[str]:
    s = " ".join(str(v or "").split())
    return s or None


def line(method: str, fielder: Optional[str], bowler: Optional[str], caught_behind: Optional[bool] = None) -> str:
    """The how-out line the match page shows, in scorebook shorthand where the names allow it."""
    f, b = _name(fielder), _name(bowler)
    if method == "c":
        f = f"†{f}" if (f and caught_behind) else f
        if f and b:
            return f"c {f} b {b}"
        if f:
            return f"c {f}"
        return f"caught b {b}" if b else "caught"
    if method == "c&b":
        return f"c & b {b}" if b else "caught and bowled"
    if method == "b":
        return f"b {b}" if b else "bowled"
    if method == "lbw":
        return f"lbw b {b}" if b else "lbw"
    if method == "st":
        if f and b:
            return f"st {f} b {b}"
        if f:
            return f"st {f}"
        return f"stumped b {b}" if b else "stumped"
    if method == "run out":
        return f"run out ({f})" if f else "run out"
    if method == "hit wicket":
        return f"hit wicket b {b}" if b else "hit wicket"
    label = METHODS.get(method, (method,))[0]
    return label.lower() if method != "retired" else "retired out"


# ─── Reading the card ─────────────────────────────────────────────────────────

def _is_out_row(row: dict) -> bool:
    """A batter the card has as out: batted, not a not-out, not a did-not-bat. The same reading sync
    applies when it stores the row."""
    dt_id = row.get("dismissalTypeId") or 0
    dt_long = row.get("dismissalType") or ""
    if dt_id == 0 or dt_long.lower() in _DNB:
        return False
    return not dismissal.is_not_out(dt_id, dt_long)


def card_text(row: dict) -> Optional[str]:
    """What the card says, as the match page shows it; None when it says nothing."""
    return _name(row.get("dismissalText")) or _name((row.get("dismissalType") or "").lower())


def card_values(row: dict, inn: dict) -> tuple[Optional[str], bool]:
    """(dismissal_type, caught_behind) as sync stores them from this card row. A reset writes these."""
    from app.services.sync import _GR_DISMISSAL_SHORT, _caught_by_keeper, _innings_keeper_names
    dt_long = row.get("dismissalType") or ""
    short = _GR_DISMISSAL_SHORT.get(dt_long, dt_long.lower()) or None
    cb = dt_long == "Caught" and _caught_by_keeper(row.get("dismissalText") or "",
                                                   _innings_keeper_names(inn.get("fielding") or []))
    return short, cb


def club_innings(card: dict, org_id, resolve) -> list[dict]:
    """The innings the club batted in, as the fall-of-wickets editor finds them."""
    from app.services import participant_relink as relink
    team = relink._our_team(card, org_id)
    if not team:
        return []
    our_pids = {resolve(p.get("participantId")) for p in team.get("players") or [] if p.get("participantId")}
    our_pids.discard(None)
    return [inn for inn in sorted(card.get("innings") or [], key=innings_number)
            if relink.is_club_innings_of(inn, team, resolve, our_pids)]


def find_batter(card: dict, org_id, resolve, num: int, position: int) -> tuple[Optional[dict], Optional[dict]]:
    """(innings, batting row) for one of the club's batting spots, or (None, None)."""
    for inn in club_innings(card, org_id, resolve):
        if innings_number(inn) != num:
            continue
        for row in inn.get("batting") or []:
            if row.get("batOrder") == position:
                return inn, row
        return inn, None
    return None, None


def _opposition_names(card: dict, inn: dict) -> list[str]:
    """Names to offer for a fielder or bowler: the side in the field for this innings."""
    names: list[str] = []
    for r in (inn.get("bowling") or []) + (inn.get("fielding") or []):
        n = _name(r.get("playerShortName"))
        if n and n not in names:
            names.append(n)
    bt = str(inn.get("battingTeamId") or "").lower()
    for t in card.get("teams") or []:
        if bt and str(t.get("id") or "").lower() == bt:
            continue
        for p in t.get("players") or []:
            n = _name(p.get("playerShortName") or p.get("displayName"))
            if n and n not in names:
                names.append(n)
    return names


# ─── Stored rows ──────────────────────────────────────────────────────────────

async def load(db: AsyncSession, org_id, game_id) -> dict[tuple[int, int], dict]:
    rows = (await db.execute(text("""
        SELECT innings_number, batting_position, player_id, batter_name, method, dismissal_type,
               fielder_name, bowler_name, caught_behind, card_text, updated_at
          FROM batting_dismissal_overrides
         WHERE org_id = CAST(:o AS UUID) AND game_id = CAST(:g AS UUID)
    """), {"o": str(org_id), "g": str(game_id)})).mappings().all()
    return {(r["innings_number"], r["batting_position"]): dict(r) for r in rows}


def clean(body: dict) -> tuple[Optional[dict], list[str]]:
    """Check what a person typed. Returns (row, errors)."""
    method = str(body.get("method") or "").strip().lower()
    if method not in METHODS:
        return None, ["Pick how the batter was out."]
    label, short, takes_fielder, takes_bowler = METHODS[method]
    errors = []
    fielder = _name(body.get("fielder_name")) if takes_fielder else None
    bowler = _name(body.get("bowler_name")) if takes_bowler else None
    for who, v in (("fielder", fielder), ("bowler", bowler)):
        if v and len(v) > MAX_NAME:
            errors.append(f"The {who}'s name is longer than {MAX_NAME} characters.")
    if errors:
        return None, errors
    caught_behind = bool(body.get("caught_behind")) if method == "c" else None
    return {"method": method, "dismissal_type": short, "fielder_name": fielder, "bowler_name": bowler,
            "caught_behind": caught_behind}, []


async def save(db: AsyncSession, org_id, user_id, game_id, num: int, position: int, row: dict,
               batter: dict, player_id) -> None:
    await db.execute(text("""
        INSERT INTO batting_dismissal_overrides
            (org_id, game_id, innings_number, batting_position, player_id, batter_name, method,
             dismissal_type, fielder_name, bowler_name, caught_behind, card_text, entered_by)
        VALUES (CAST(:o AS UUID), CAST(:g AS UUID), :i, :pos, CAST(:p AS UUID), :bn, :m, :dt, :f, :b,
                :cb, :ct, CAST(:u AS UUID))
        ON CONFLICT (org_id, game_id, innings_number, batting_position) DO UPDATE SET
            player_id = EXCLUDED.player_id, batter_name = EXCLUDED.batter_name, method = EXCLUDED.method,
            dismissal_type = EXCLUDED.dismissal_type, fielder_name = EXCLUDED.fielder_name,
            bowler_name = EXCLUDED.bowler_name, caught_behind = EXCLUDED.caught_behind,
            card_text = EXCLUDED.card_text, entered_by = EXCLUDED.entered_by, updated_at = NOW()
    """), {"o": str(org_id), "g": str(game_id), "i": num, "pos": position,
           "p": str(player_id) if player_id else None, "bn": _name(batter.get("playerShortName")),
           "m": row["method"], "dt": row["dismissal_type"], "f": row["fielder_name"], "b": row["bowler_name"],
           "cb": row["caught_behind"], "ct": card_text(batter), "u": str(user_id) if user_id else None})


async def remove(db: AsyncSession, org_id, game_id, num: int, position: int) -> int:
    res = await db.execute(text(
        "DELETE FROM batting_dismissal_overrides WHERE org_id = CAST(:o AS UUID) "
        "AND game_id = CAST(:g AS UUID) AND innings_number = :i AND batting_position = :pos"),
        {"o": str(org_id), "g": str(game_id), "i": num, "pos": position})
    return res.rowcount or 0


# ─── Onto the stored rows ─────────────────────────────────────────────────────

_SLOT = """
       bi.game_id = CAST(:g AS UUID)
   AND bi.player_id IN (SELECT id FROM players WHERE organisation_id = CAST(:o AS UUID))
   AND bi.not_out IS NOT TRUE
   AND bi.did_not_bat IS NOT TRUE
"""


async def apply(db: AsyncSession, org_id, game_id) -> int:
    """Write every typed how-out of this club and game onto its stored batting rows. Only the club's
    own players' rows, only a batter stored as out. Returns the rows changed. Does not commit."""
    res = await db.execute(text(f"""
        UPDATE batting_innings bi
           SET dismissal_type = o.dismissal_type, caught_behind = o.caught_behind
          FROM batting_dismissal_overrides o
         WHERE o.org_id = CAST(:o AS UUID) AND o.game_id = bi.game_id
           AND o.innings_number = bi.innings_number AND o.batting_position = bi.batting_position
           AND {_SLOT}
           AND (bi.dismissal_type IS DISTINCT FROM o.dismissal_type
                OR bi.caught_behind IS DISTINCT FROM o.caught_behind)
    """), {"o": str(org_id), "g": str(game_id)})
    return res.rowcount or 0


async def apply_in_sync(session: AsyncSession, org_id, game_id) -> int:
    """`apply` for sync's per-game session, behind a savepoint so a failure here never takes the
    game's own rows with it."""
    try:
        async with session.begin_nested():
            await session.flush()
            return await apply(session, org_id, game_id)
    except Exception as exc:
        logger.warning("dismissal_overrides: could not apply to %s: %s", game_id, exc)
        return 0


async def restore(db: AsyncSession, org_id, game_id, num: int, position: int, row: dict, inn: dict) -> int:
    """Put back on the stored row what sync writes from the card, after a reset."""
    short, cb = card_values(row, inn)
    res = await db.execute(text(f"""
        UPDATE batting_innings bi SET dismissal_type = :dt, caught_behind = :cb
         WHERE bi.innings_number = :i AND bi.batting_position = :pos AND {_SLOT}
    """), {"o": str(org_id), "g": str(game_id), "i": num, "pos": position, "dt": short, "cb": cb})
    return res.rowcount or 0


# ─── The match page ───────────────────────────────────────────────────────────

def overlay_scorecard(batting: list[dict], typed: dict[tuple[int, int], dict]) -> list[dict]:
    """The club's typed how-out in place of the card's on its own batting rows. Changes the rows in
    place. A row the card has as not out or did not bat is left alone, as `apply` leaves it."""
    if not typed:
        return batting
    for r in batting:
        t = typed.get((r.get("innings_number"), r.get("batting_position")))
        if t is None or r.get("not_out") or r.get("did_not_bat"):
            continue
        r["dismissal_type"] = line(t["method"], t["fielder_name"], t["bowler_name"], t["caught_behind"])
        r["caught_behind"] = bool(t["caught_behind"])
        r["dismissal_corrected"] = True
    return batting


# ─── The editor ───────────────────────────────────────────────────────────────

def editor(card: dict, org_id, resolve, typed: dict[tuple[int, int], dict], team_names: dict) -> list[dict]:
    """Each innings the club batted: the batters the card has as out, what the card says, and what the
    club typed. A blank how-out is flagged so the page can lead with it."""
    out = []
    for inn in club_innings(card, org_id, resolve):
        num = innings_number(inn)
        batters = []
        for row in sorted(inn.get("batting") or [], key=lambda r: r.get("batOrder") or 99):
            pos = row.get("batOrder")
            if pos is None or not _is_out_row(row):
                continue
            t = typed.get((num, pos))
            pid = resolve(row.get("participantId"))
            batters.append({
                "batting_position": pos,
                "name": _name(row.get("playerShortName")) or "Unknown",
                "player_id": str(pid) if pid else None,
                "runs": row.get("runsScored"),
                "balls": row.get("ballsFaced"),
                "card_text": card_text(row),
                "card_blank": card_text(row) is None,
                "typed": ({"method": t["method"], "fielder_name": t["fielder_name"],
                           "bowler_name": t["bowler_name"], "caught_behind": t["caught_behind"],
                           "line": line(t["method"], t["fielder_name"], t["bowler_name"], t["caught_behind"])}
                          if t else None),
            })
        out.append({
            "innings_number": num,
            "batting_team": team_names.get(str(inn.get("battingTeamId") or "").lower()),
            "batters": batters,
            "names": _opposition_names(card, inn),
        })
    return out


def methods() -> list[dict]:
    return [{"key": k, "label": v[0], "fielder": v[2], "bowler": v[3]} for k, v in METHODS.items()]


_SAFE = re.compile(r"[\x00-\x1f]")


def summary(batter: str, num: int, row: dict, was: Optional[str]) -> str:
    now = _SAFE.sub("", line(row["method"], row["fielder_name"], row["bowler_name"], row["caught_behind"]))
    had = f'"{was}"' if was else "nothing"
    return f'Innings {num}: {batter} now reads "{now}" (the card had {had}).'
