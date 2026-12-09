"""Apply a club's own list of scorecard corrections to its typed games. Dry run unless --apply.

Written for Hamilton Veterans (Dec 2026). The club went through the figures its database shows,
game by game, and sent a workbook ("Database error tracking") with two sheets:

  * Individual Performance Updates: per game, a batting record and a bowling record, each as the
    CORRECT figures beside the figures the database holds now.
  * Team Total Updates: per game and team, the correct innings (runs off the bat, extras, total,
    wickets, overs) beside the database's.

This reads that workbook and edits only the typed-game rows it names. Safeguards:

  * Compare and set. A figure is changed only if the row holds exactly what the club says the
    database holds. If it does not (a different game matched, or someone already edited it) the
    line is skipped and listed, never guessed at. A line whose corrected figures are already in
    place is reported as already done, so a run can be repeated.
  * A game is found by its date and the names of the two sides. No game, or more than one that fits,
    skips every line for that game.
  * A player is found by name among the people on that game's card, or (only to add a line) among
    the club's roster. No match, or two, skips the line.
  * Removing a line the club typed (a spell or an innings the club now says never happened) is held
    back unless --allow-removals is given, so a first run can add and correct, and the removals are
    read separately.
  * Our own innings is totalled from its batters, so a total, wickets or overs is set on our
    innings only where the innings already carries a stored total. Otherwise the line says what the
    card adds up to, and the batters are the thing to correct.
  * Names are never changed. A name the club spells differently is listed for the club to answer.
  * Each game written gets one Manual Games audit entry (before and after, the same shape the edit
    screen writes), tagged with the run id, so the club can undo a game from the Audit tab. The
    totals are rebuilt straight after, as an edit on screen does.
  * Dry run by default. `--apply` needs `--expect N` (the number of changes the plan makes) and
    `--by "name"`. One club per run. Database only.

Usage, from the server (the workbook has to be inside the container, for example `docker compose cp`):
  cd /srv/docker && export COMPOSE_PROJECT_NAME=bltbox_docker_app
  docker compose cp "Database_error_tracking.xlsx" betterstats-backend:/tmp/errors.xlsx
  docker compose exec -T betterstats-backend python -u -m app.scripts.apply_scorecard_corrections <org_id_or_slug> --xlsx /tmp/errors.xlsx
  docker compose exec -T betterstats-backend python -u -m app.scripts.apply_scorecard_corrections <org> --xlsx /tmp/errors.xlsx --apply --expect N --by "your name"
  docker compose exec -T betterstats-backend python -u -m app.scripts.apply_scorecard_corrections <org> --restore RUN_ID --by "your name"
Add --allow-removals to the dry run and the apply to include the lines the club says never happened.
"""
from __future__ import annotations

import argparse
import asyncio
import difflib
import re
import uuid
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Optional

from sqlalchemy import select, text

from app.models.db import (
    ManualBattingInnings, ManualBowlingSpell, ManualEditLog, ManualFieldingStat, ManualGame,
    ManualInnings, Organisation, Player, async_session_maker,
)
from app.scripts.audit_twelfth_man import _resolve_org, say

ACTION = "update"                      # the Manual Games audit action the Audit tab already undoes
GENERIC = {"o60s", "060s", "over", "60s", "60", "o", "cricket", "club", "cc", "the", "and", "v", "vs",
           "mixed", "of", "oval"}
TEAM_FIELDS = {"bat": ("F", "N"), "wides": ("G", "O"), "nb": ("H", "P"), "lb": ("I", "Q"),
               "byes": ("J", "R"), "total": ("K", "S"), "wkts": ("L", "T"), "overs": ("M", "U")}
ITEMISED = {"wides": "wides", "nb": "no_balls", "lb": "leg_byes", "byes": "byes"}   # sheet field -> column


# ─── the workbook ────────────────────────────────────────────────────────────

@dataclass
class Edit:
    row: int
    sheet: str                          # 'player' | 'team'
    kind: str                           # 'bat' | 'bowl' | 'team'
    action: str                         # 'change' | 'add' | 'remove'
    when: date
    match: str
    comp: str
    season: str
    name_old: Optional[str]             # the player (or team) as the database holds it
    name_new: Optional[str]             # as the club writes it
    old: dict = field(default_factory=dict)
    new: dict = field(default_factory=dict)

    def label(self) -> str:
        who = self.name_old or self.name_new or "?"
        return f"{who} {self.kind}"


@dataclass
class Result:
    edit: Edit
    status: str                         # apply | already | skip | held | info
    detail: str = ""


def _dash(v) -> bool:
    return isinstance(v, str) and v.strip() in ("-", "–", "—")


def _num(v) -> Optional[float]:
    if v is None or _dash(v):
        return None
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return float(v)


def _blank(v) -> bool:
    return v is None or _dash(v) or (isinstance(v, str) and not v.strip())


def _as_date(v) -> Optional[date]:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return None


def parse_workbook(path: str) -> list[Edit]:
    """The club's two sheets as one flat list of edits. Refuses a workbook that is not that shape."""
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    if len(wb.worksheets) < 2:
        raise SystemExit("The workbook needs two sheets: Individual Performance Updates, then Team Total Updates.")
    ws1, ws2 = wb.worksheets[0], wb.worksheets[1]
    if "batting" not in str(ws1["E1"].value or "").lower() or "bowling" not in str(ws1["M1"].value or "").lower():
        raise SystemExit("The first sheet does not look like Individual Performance Updates (E1 and M1 should read "
                         "'Correct Batting Records' and 'Correct Bowling Records').")
    if "innings" not in str(ws2["F1"].value or "").lower():
        raise SystemExit("The second sheet does not look like Team Total Updates (F1 should read 'Correct Innings Score').")

    edits: list[Edit] = []
    season = comp = match = when = None
    for r in range(3, (ws1.max_row or 0) + 1):
        g = lambda c: ws1[f"{c}{r}"].value  # noqa: E731
        if g("A"):
            season = str(g("A")).strip()
        if g("B"):
            comp = str(g("B")).strip()
        if g("C"):
            match, when = str(g("C")).strip(), _as_date(g("D"))
        if when is None or not match:
            continue
        ctx = dict(row=r, sheet="player", when=when, match=match, comp=comp or "", season=season or "")
        # Batting: correct E..H, database I..L
        if not _blank(g("E")) or not _blank(g("I")):
            old = {"runs": _num(g("J")), "balls": _num(g("K")), "out": (g("L") or "").strip().upper() or None}
            new = {"runs": _num(g("F")), "balls": _num(g("G")), "out": (g("H") or "").strip().upper() or None}
            old_none, new_none = old["runs"] is None, new["runs"] is None
            if old_none and new_none:
                pass
            elif new_none:
                edits.append(Edit(kind="bat", action="remove", name_old=g("I"), name_new=g("E"), old=old, new={}, **ctx))
            elif old_none:
                edits.append(Edit(kind="bat", action="add", name_old=g("I"), name_new=g("E"), old={}, new=new, **ctx))
            else:
                diff = {k: v for k, v in new.items() if v is not None and old.get(k) != v}
                if diff:
                    edits.append(Edit(kind="bat", action="change", name_old=g("I"), name_new=g("E"),
                                      old={k: v for k, v in old.items() if v is not None}, new=diff, **ctx))
        # Bowling: correct M..Q, database R..V
        if not _blank(g("M")) or not _blank(g("R")):
            old = {k: _num(g(c)) for k, c in (("overs", "S"), ("maidens", "T"), ("runs", "U"), ("wickets", "V"))}
            new = {k: _num(g(c)) for k, c in (("overs", "N"), ("maidens", "O"), ("runs", "P"), ("wickets", "Q"))}
            old_none = all(v is None for v in old.values())
            new_none = all(v is None for v in new.values())
            new_zero = not new_none and all((v or 0) == 0 for v in new.values())
            old_zero = all((v or 0) == 0 for v in old.values())
            who_old, who_new = g("R"), g("M")
            if old_none and new_none:
                continue
            if new_none or (new_zero and not old_none and not old_zero):
                edits.append(Edit(kind="bowl", action="remove", name_old=who_old, name_new=who_new, old=old, new={}, **ctx))
            elif old_none:
                edits.append(Edit(kind="bowl", action="add", name_old=who_old, name_new=who_new, old={}, new=new, **ctx))
            else:
                diff = {k: v for k, v in new.items() if v is not None and old.get(k) != v}
                if diff:
                    edits.append(Edit(kind="bowl", action="change", name_old=who_old, name_new=who_new,
                                      old={k: v for k, v in old.items() if v is not None}, new=diff, **ctx))

    season = comp = match = when = None
    for r in range(3, (ws2.max_row or 0) + 1):
        g = lambda c: ws2[f"{c}{r}"].value  # noqa: E731
        if g("A"):
            season = str(g("A")).strip()
        if g("B"):
            comp = str(g("B")).strip()
        if g("C"):
            match, when = str(g("C")).strip(), _as_date(g("D"))
        if not g("E") or when is None or not match:
            continue
        old, new = {}, {}
        for fld, (c_new, c_old) in TEAM_FIELDS.items():
            o, n = _num(g(c_old)), _num(g(c_new))
            if o is not None and n is not None and o != n:
                old[fld], new[fld] = o, n
        if new:
            edits.append(Edit(row=r, sheet="team", kind="team", action="change", when=when, match=match,
                              comp=comp or "", season=season or "", name_old=str(g("E")).strip(),
                              name_new=str(g("E")).strip(), old=old, new=new))
    return edits


# ─── finding the game and the player ─────────────────────────────────────────

def _key(s) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _tokens(name) -> set:
    words = re.sub(r"[^a-z0-9 ]+", " ", (name or "").lower().replace("&", " ")).split()
    return {w for w in words if w not in GENERIC}


def _split(name) -> tuple[str, str]:
    n = (name or "").strip()
    if "," in n:
        last, first = n.split(",", 1)
    else:
        parts = n.split()
        first, last = " ".join(parts[:-1]), (parts[-1] if parts else "")
    return _key(last), _key(first)


def _forms(name) -> set:
    n = (name or "").strip()
    if not n:
        return set()
    last, first = _split(n)
    out = {_key(n)}
    if first and last:
        out |= {first + last, last + first}
    return out


def _names(p) -> list:
    return [x for x in (p.name, p.display_name_override) if x]


def resolve_player(name: str, pool: list) -> tuple[Optional[object], str]:
    """(player, why not). Exact name first, in either order; then surname plus a first initial."""
    want = _forms(name)
    exact = [p for p in pool if want & set().union(*[_forms(n) for n in _names(p)])]
    if len(exact) == 1:
        return exact[0], ""
    if len(exact) > 1:
        return None, f"{len(exact)} people are called {name!r}"
    last, first = _split(name)
    close = []
    for p in pool:
        for n in _names(p):
            pl, pf = _split(n)
            if pl == last and first and pf and (pf.startswith(first) or first.startswith(pf)):
                close.append(p)
                break
    if len(close) == 1:
        return close[0], ""
    if len(close) > 1:
        return None, f"{len(close)} people fit {name!r}"
    return None, f"no one is called {name!r}"


async def find_game(db, org_id, when: date, match: str) -> tuple[Optional[ManualGame], str]:
    games = (await db.execute(select(ManualGame).where(
        ManualGame.organisation_id == org_id, ManualGame.played_at == when))).scalars().all()
    if not games:
        return None, f"no typed game on {when.isoformat()}"
    sheet = _tokens(match)
    scored = []
    for g in games:
        theirs = _tokens(g.home_team) | _tokens(g.away_team) | _tokens(g.opposition)
        scored.append((len(sheet & theirs), g))
    scored.sort(key=lambda t: -t[0])
    best = scored[0][0]
    if best == 0:
        names = "; ".join(f"{g.home_team} v {g.away_team}" for _, g in scored)
        return None, f"the typed game(s) on {when.isoformat()} ({names}) do not share a team name with {match!r}"
    top = [g for s, g in scored if s == best]
    if len(top) > 1:
        return None, f"{len(top)} typed games on {when.isoformat()} fit {match!r}"
    return top[0], ""


# ─── applying one game ───────────────────────────────────────────────────────

def _same(a, b, tol=0.05) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) < tol


def _balls(overs) -> int:
    o = float(overs or 0)
    whole = int(o)
    return whole * 6 + int(round((o - whole) * 10))


def _economy(runs, overs) -> Optional[float]:
    b = _balls(overs)
    return round(float(runs or 0) * 6 / b, 2) if b else None


def _extras_of(inn) -> int:
    parts = [inn.byes, inn.leg_byes, inn.wides, inn.no_balls, inn.penalty]
    if any(p is not None for p in parts):
        return sum(p or 0 for p in parts)
    return inn.extras_total or 0


def _fmt(v) -> str:
    if v is None:
        return "none"
    f = float(v) if not isinstance(v, str) else None
    return str(int(f)) if f is not None and f == int(f) else (str(f) if f is not None else str(v))


class _Card:
    """A game's rows, kept in step with the edits applied to them."""

    def __init__(self, game, bats, bowls, inns, fielding):
        self.game, self.bats, self.bowls, self.inns, self.fielding = game, bats, bowls, inns, fielding
        self.people = {r.player_id for r in (*bats, *bowls, *fielding)}

    def rows_for(self, kind: str, pid):
        return [r for r in (self.bats if kind == "bat" else self.bowls) if r.player_id == pid]

    def innings_number(self, kind: str) -> Optional[int]:
        """Which innings a new line belongs in: where the game's other lines are, else from the innings rows."""
        rows = self.bats if kind == "bat" else self.bowls
        seen = defaultdict(int)
        for r in rows:
            seen[r.innings_number or 1] += 1
        if seen:
            return max(seen, key=seen.get)
        want = "us" if kind == "bat" else "opposition"
        match = [i for i in self.inns if i.batting_side == want]
        if len(match) == 1:
            return match[0].innings_number
        return None


async def _apply_player_edit(db, card: _Card, e: Edit, pool: list, allow_removals: bool) -> Result:
    sheet_name = e.name_old or e.name_new
    in_game = [p for p in pool if p.id in card.people]
    player, why = resolve_player(sheet_name, in_game)
    if player is None and e.action == "add":
        player, why = resolve_player(e.name_new or sheet_name, pool)
    if player is None:
        return Result(e, "skip", why)
    rows = card.rows_for(e.kind, player.id)

    if e.action == "add":
        if rows:
            if _row_matches(e.kind, rows[0], e.new):
                return Result(e, "already", f"{player.display_name_override or player.name} already has that line")
            return Result(e, "skip", "the player already has a line in this game, so it is a correction to make by hand")
        inn = card.innings_number(e.kind)
        if inn is None:
            return Result(e, "skip", "cannot tell which innings the new line belongs in")
        if e.kind == "bowl":
            n = e.new
            row = ManualBowlingSpell(
                manual_game_id=card.game.id, player_id=player.id, innings_number=inn, overs=n.get("overs"),
                maidens=int(n.get("maidens") or 0), runs=int(n.get("runs") or 0), wickets=int(n.get("wickets") or 0),
                wides=0, no_balls=0, economy=_economy(n.get("runs"), n.get("overs")))
            db.add(row)
            card.bowls.append(row)
        else:
            n = e.new
            runs, balls = int(n["runs"]), (int(n["balls"]) if n.get("balls") is not None else None)
            # The sheet gives no fours or sixes; the column default (0) is what the edit screen stores for a blank.
            row = ManualBattingInnings(
                manual_game_id=card.game.id, player_id=player.id, innings_number=inn, runs=runs, balls=balls,
                strike_rate=(round(runs * 100 / balls, 2) if balls else None),
                dismissal_type=None, not_out=(n.get("out") == "N"), did_not_bat=False)
            db.add(row)
            card.bats.append(row)
        card.people.add(player.id)
        return Result(e, "apply", _describe(e, player))

    if not rows:
        if e.action == "remove":
            return Result(e, "already", "there is no such line on the card")
        return Result(e, "skip", f"{player.display_name_override or player.name} has no {e.kind} line in this game")
    if len(rows) > 1:
        return Result(e, "skip", f"{len(rows)} {e.kind} lines for the player in one game")
    row = rows[0]

    if e.action == "remove":
        if not _row_matches(e.kind, row, {k: v for k, v in e.old.items() if v is not None}):
            return Result(e, "skip", f"the line holds {_describe_row(e.kind, row)}, not what the club says")
        if not allow_removals:
            return Result(e, "held", "removal held back (add --allow-removals)")
        (card.bats if e.kind == "bat" else card.bowls).remove(row)
        await db.delete(row)
        return Result(e, "apply", _describe(e, player))

    # change
    if _row_matches(e.kind, row, e.new):
        return Result(e, "already", "already holds the corrected figures")
    if not _row_matches(e.kind, row, {k: v for k, v in e.old.items() if v is not None}):
        return Result(e, "skip", f"the line holds {_describe_row(e.kind, row)}, not what the club says it does")
    for fld, val in e.new.items():
        if e.kind == "bat" and fld == "out":
            row.not_out = (val == "N")
        elif val is not None:
            setattr(row, fld, int(val) if fld != "overs" else val)
    if e.kind == "bowl" and row.economy is not None:
        row.economy = _economy(row.runs, row.overs)
    if e.kind == "bat" and row.strike_rate is not None and row.balls:
        row.strike_rate = round((row.runs or 0) * 100 / row.balls, 2)
    return Result(e, "apply", _describe(e, player))


def _row_matches(kind: str, row, want: dict) -> bool:
    for fld, val in want.items():
        if val is None:
            continue
        if kind == "bat" and fld == "out":
            if val != ("N" if row.not_out else "Y"):
                return False
        elif fld in ("maidens",):
            if int(getattr(row, fld) or 0) != int(val):
                return False
        elif not _same(getattr(row, fld, None), val):
            return False
    return True


def _describe_row(kind: str, row) -> str:
    if kind == "bowl":
        return f"{_fmt(row.overs)}-{_fmt(row.maidens or 0)}-{_fmt(row.runs)}-{_fmt(row.wickets)}"
    return f"{_fmt(row.runs)} ({_fmt(row.balls)} balls), {'not out' if row.not_out else 'out'}"


def _describe(e: Edit, player) -> str:
    name = player.display_name_override or player.name
    if e.action == "add":
        n = e.new
        fig = (f"{_fmt(n.get('overs'))}-{_fmt(n.get('maidens') or 0)}-{_fmt(n.get('runs'))}-{_fmt(n.get('wickets'))}"
               if e.kind == "bowl" else f"{_fmt(n.get('runs'))} ({_fmt(n.get('balls'))} balls)")
        return f"{name}: add {e.kind} line {fig}"
    if e.action == "remove":
        return f"{name}: remove the {e.kind} line"
    bits = [f"{k} {_fmt(e.old.get(k))} -> {_fmt(v)}" for k, v in e.new.items()]
    return f"{name} {e.kind}: " + ", ".join(bits)


def _apply_team_edits(card: _Card, edits: list[Edit], club) -> list[Result]:
    """Innings corrections. Itemised extras are stored on both sides. A total, wickets or overs is stored
    for the opposition, and for our own innings only where it carries a stored total (otherwise our innings
    is worked out from its batters, and the line says what they come to)."""
    from app.routers.games import _manual_side_names

    ours, theirs = _manual_side_names(card.game, club)
    out: list[Result] = []
    for e in edits:
        mine, other = len(_tokens(e.name_old) & _tokens(ours)), len(_tokens(e.name_old) & _tokens(theirs))
        side = "us" if mine > other else ("opposition" if other > mine else None)
        if side is None:
            out.append(Result(e, "skip", f"cannot tell whether {e.name_old!r} is {ours!r} or {theirs!r}"))
            continue
        rows = [i for i in card.inns if i.batting_side == side]
        if len(rows) != 1:
            out.append(Result(e, "skip", f"{e.name_old}: the game has {len(rows)} innings rows for the {side} side"))
            continue
        inn = rows[0]
        changes: list[tuple[str, str, object, object]] = []        # (column, label, was, now)
        derived: list[str] = []
        bad = None
        for fld, col in ITEMISED.items():
            if bad or fld not in e.new:
                continue
            cur = getattr(inn, col) or 0          # an unitemised extra reads as 0 on the card, so the club's "0" matches it
            label = col.replace("_", " ")
            if int(cur) == int(e.new[fld]):
                continue
            elif int(cur) != int(e.old[fld]):
                bad = f"the {label} are {cur}, not {int(e.old[fld])} as the club says"
            else:
                changes.append((col, label, int(cur), int(e.new[fld])))
        stored = inn.total_runs is not None
        for fld, col, label in (("total", "total_runs", "total"), ("wkts", "total_wickets", "wickets"),
                                ("overs", "overs", "overs")):
            if bad or fld not in e.new:
                continue
            if side == "opposition" or stored:
                cur = getattr(inn, col)
                if cur is None:
                    bad = f"no {label} is stored on this innings"
                elif _same(cur, e.new[fld]):
                    continue
                elif not _same(cur, e.old[fld]):
                    bad = f"the {label} is {_fmt(cur)}, not {_fmt(e.old[fld])} as the club says"
                else:
                    changes.append((col, label, cur, e.new[fld]))
            else:
                derived.append(fld)
        if bad:
            out.append(Result(e, "skip", f"{e.name_old}: {bad}"))
            continue
        for col, _label, _was, now in changes:
            setattr(inn, col, now if col == "overs" else int(now))
        notes = []
        if derived:
            mine_rows = [b for b in card.bats if (b.innings_number or 1) == inn.innings_number and not b.did_not_bat]
            runs = sum(b.runs or 0 for b in mine_rows) + _extras_of(inn)
            outs = sum(1 for b in mine_rows if not b.not_out)
            if "total" in derived:
                notes.append(f"the batting card adds to {runs} (club says {_fmt(e.new['total'])})")
            if "wkts" in derived:
                notes.append(f"{outs} dismissals on the card (club says {_fmt(e.new['wkts'])})")
            if "overs" in derived:
                notes.append("overs are not stored on our innings")
        agrees = ("total" not in derived or runs == int(e.new["total"])) and \
                 ("wkts" not in derived or outs == int(e.new["wkts"])) if derived else True
        tail = ("; " + "; ".join(notes)) if notes else ""
        if changes:
            body = ", ".join(f"{label} {_fmt(was)} -> {_fmt(now)}" for _c, label, was, now in changes)
            out.append(Result(e, "apply", f"{e.name_old}: {body}{tail}"))
        elif derived:
            out.append(Result(e, "already" if agrees and "overs" not in derived else "info",
                              f"{e.name_old}: worked out from the batters, not set{tail}"))
        elif set(e.new) == {"bat"}:
            out.append(Result(e, "info", f"{e.name_old}: runs off the bat is the total less extras, so it is not stored"))
        else:
            out.append(Result(e, "already", f"{e.name_old}: already holds the corrected figures"))
    return out


# ─── the run ─────────────────────────────────────────────────────────────────

async def _load_card(db, game) -> _Card:
    q = lambda m: select(m).where(m.manual_game_id == game.id).order_by(m.id)  # noqa: E731
    bats = list((await db.execute(q(ManualBattingInnings))).scalars().all())
    bowls = list((await db.execute(q(ManualBowlingSpell))).scalars().all())
    inns = list((await db.execute(q(ManualInnings))).scalars().all())
    fld = list((await db.execute(q(ManualFieldingStat))).scalars().all())
    return _Card(game, bats, bowls, inns, fld)


def _name_notes(edits: list[Edit]) -> list[str]:
    seen, out = set(), []
    for e in edits:
        if e.sheet != "player" or not e.name_old or not e.name_new:
            continue
        if _forms(e.name_old) & _forms(e.name_new):
            continue
        if difflib.SequenceMatcher(None, _key(e.name_old), _key(e.name_new)).ratio() >= 0.8:
            continue
        if (e.name_old, e.name_new) in seen:
            continue
        seen.add((e.name_old, e.name_new))
        out.append(f"{e.when.isoformat()} {e.match}: the club writes {e.name_new!r} where the database has "
                   f"{e.name_old!r}. Names are not changed here.")
    return out


async def run(org_ref: str, edits: list[Edit], *, apply: bool, allow_removals: bool = False,
              expect: Optional[int] = None, by: Optional[str] = None) -> dict:
    """Plan (and with apply, write) the corrections. Returns the results, the run id and what was written."""
    from app.routers.manual_entries import _log_edit, _recompute_milestones, _snapshot_manual_game
    from app.services import manual_result

    org = uuid.UUID(await _resolve_org(org_ref))
    run_id = uuid.uuid4().hex[:8]
    results: list[Result] = []
    games_written: list[dict] = []
    winners: list[str] = []
    touched: set = set()
    async with async_session_maker() as db:
        club = await db.get(Organisation, org)
        pool = list((await db.execute(select(Player).where(Player.organisation_id == org))).scalars().all())
        groups: "OrderedDict[tuple, list[Edit]]" = OrderedDict()
        for e in edits:
            groups.setdefault((e.when, e.match), []).append(e)
        for (when, match), group in groups.items():
            game, why = await find_game(db, org, when, match)
            if game is None:
                results += [Result(e, "skip", why) for e in group]
                continue
            try:
                async with db.begin_nested():
                    card = await _load_card(db, game)
                    before = await _snapshot_manual_game(db, game.id, org)
                    part = [await _apply_player_edit(db, card, e, pool, allow_removals)
                            for e in group if e.sheet == "player"]
                    # a removed row is deleted only once the card has stopped counting it
                    part += _apply_team_edits(card, [e for e in group if e.sheet == "team"], club)
                    n = sum(1 for r in part if r.status == "apply")
                    if n:
                        game.updated_at = datetime.now(timezone.utc)
                        await db.flush()
                        try:
                            async with db.begin_nested():
                                settled = await manual_result.settle_manual_game(db, game, club)
                            if settled:
                                winners.append(f"{when.isoformat()} {match}: {manual_result.describe(settled)}")
                                await db.flush()
                        except Exception as exc:        # a failed winner check must not lose the corrections
                            winners.append(f"{when.isoformat()} {match}: winner not re-checked ({exc.__class__.__name__})")
                        after = await _snapshot_manual_game(db, game.id, org)
                        after["corrections_run"] = run_id
                        after["corrected_by"] = by
                        await _log_edit(
                            db, org_id=org, user_id=None, action=ACTION, target_table="manual_games",
                            target_id=str(game.id),
                            summary=(f"Scorecard corrections from the club's tracking sheet, {n} change(s) "
                                     f"({when.isoformat()} {game.home_team} v {game.away_team}), run {run_id}"),
                            before=before, after=after)
                        games_written.append({"game_id": str(game.id), "when": when.isoformat(),
                                              "match": match, "changes": n})
                        touched |= {p.id for p in pool if p.id in card.people}
                    results += part
            except Exception as exc:
                results += [Result(e, "skip", f"could not be written: {exc.__class__.__name__}: {exc}") for e in group]
                games_written = [g for g in games_written if g["game_id"] != str(game.id)]
        planned = sum(1 for r in results if r.status == "apply")
        out = {"run_id": run_id, "results": results, "planned": planned, "games": games_written,
               "winners": winners, "notes": _name_notes(edits), "applied": False}
        if not apply:
            await db.rollback()
            return out
        if expect != planned:
            await db.rollback()
            raise SystemExit(f"\nRefusing: --expect {expect} but the plan makes {planned} change(s). Re-read the plan.")
        if not by:
            await db.rollback()
            raise SystemExit('\nRefusing: --by "your name" is required, it goes in the audit entries.')
        await db.commit()
        out["applied"] = True
        await _recompute_milestones(db, org, touched)
    return out


async def restore(run_id: str, org_ref: str, by: Optional[str]) -> int:
    """Undo every game a run wrote, through the same undo the Audit tab uses."""
    from app.routers.manual_entries import undo_edit
    if not by:
        raise SystemExit('Refusing: --by "your name" is required.')
    org = uuid.UUID(await _resolve_org(org_ref))
    done = 0
    async with async_session_maker() as db:
        club = await db.get(Organisation, org)
        ids = [r[0] for r in (await db.execute(text(
            "SELECT id FROM manual_edit_logs WHERE organisation_id = CAST(:o AS UUID) AND action = 'update' "
            "AND target_table = 'manual_games' AND undone_at IS NULL AND after_json->>'corrections_run' = :r "
            "ORDER BY id DESC"), {"o": str(org), "r": run_id})).all()]
        if not ids:
            raise SystemExit(f"No un-undone entries for run {run_id!r} in this club.")
        for i in ids:
            await undo_edit(i, current_user=SimpleNamespace(id=None), club=club, db=db)
            done += 1
    say(f"RESTORED {done} game(s) from run {run_id}.")
    return done


def show(out: dict, allow_removals: bool) -> None:
    by_status = defaultdict(list)
    for r in out["results"]:
        by_status[r.status].append(r)
    last = None
    order = {"apply": 0, "held": 1, "skip": 2, "info": 3, "already": 4}
    for r in sorted(out["results"], key=lambda r: (r.edit.when, r.edit.match, order[r.status], r.edit.row)):
        head = f"{r.edit.when.strftime('%d/%m/%Y')}  {r.edit.match}"
        if head != last:
            say(f"\n{head}")
            last = head
        say(f"  {r.status.upper():8} {r.detail or r.edit.label()}   [sheet row {r.edit.row}]")
    for n in out["notes"]:
        say(f"\nNAME: {n}")
    for w in out["winners"]:
        say(f"\nWINNER: {w}")
    held = len(by_status["held"])
    say(f"\n{out['planned']} change(s) in {len(out['games'])} game(s) "
        f"{'written' if out['applied'] else 'would be made'}; {len(by_status['already'])} already done; "
        f"{len(by_status['skip'])} skipped; {len(by_status['info'])} to check by hand"
        + (f"; {held} removal(s) held back" if held and not allow_removals else "") + ".")


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("org", help="club id or slug")
    ap.add_argument("--xlsx", help="the club's Database error tracking workbook")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--expect", type=int)
    ap.add_argument("--by")
    ap.add_argument("--allow-removals", action="store_true",
                    help="also remove lines the club says never happened (held back otherwise)")
    ap.add_argument("--restore", metavar="RUN_ID", help="undo every game a run wrote")
    a = ap.parse_args()
    if a.restore:
        await restore(a.restore, a.org, a.by)
        return
    if not a.xlsx:
        raise SystemExit("Give --xlsx (or --restore RUN_ID).")
    edits = parse_workbook(a.xlsx)
    out = await run(a.org, edits, apply=a.apply, allow_removals=a.allow_removals, expect=a.expect, by=a.by)
    show(out, a.allow_removals)
    if out["applied"]:
        say(f"\nRun {out['run_id']}. To undo: --restore {out['run_id']} --by \"your name\"")
        say("Next: run ops/diagnostics/sheet_vs_cards_decide.sql again to see what still differs.")
    else:
        say(f"\nDry run (run id {out['run_id']}). Nothing was changed. Add --apply --expect {out['planned']} "
            f"--by \"your name\" to write these.")


if __name__ == "__main__":
    asyncio.run(main())
