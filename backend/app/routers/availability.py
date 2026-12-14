"""BetterSelect — availability (Phase 2).

Admin-recorded player availability, keyed on (player, playing-date). One answer
for a date covers every fixture that day. The matrix is all active players x
playing dates; a two-day game contributes both its dates (week 1 = played_on,
week 2 = end_on). No player-facing input — recorded_by/at track the admin.

All endpoints are scoped to the caller's club via get_current_club.
"""
from __future__ import annotations

import calendar
import re
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, func, text, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.natural_order import natural_key
from app.auth.capabilities import (
    MANAGE_SELECTIONS, SELECT_ANY, SELECT_AVAILABILITY, SELECT_SQUADS, require_any_cap,
)  # BetterSelect item permissions
from app.auth.capabilities import (
    MANAGE_SELECTIONS, require_cap,
)  # route gates added by the access audit
from app.auth.capabilities import MANAGE_SELECTIONS, require_cap
from app.models.db import (
    Fixture, PlayerAvailability, PlayerAvailabilityPeriod, Organisation, Player, User, get_db,
)
from app.routers.auth import get_current_club, get_current_user
from app.services import player_dashboard, squad_sides
from app.services import dormancy
from app.services.club_grades import club_grade_competitions
from app.services.grade_labels import categories_for_name, grade_key, org_grade_category_sets
from app.services.junior_fixtures import junior_fixture_ids
from app.services.name_format import name_sort_key
from app.services.squad_next_game import fixture_has_started, squad_next_games

router = APIRouter(prefix="/availability", tags=["availability"])


def phone_last4(phone: Optional[str]) -> Optional[str]:
    """Last 4 digits of a phone number, ignoring formatting (+61 / 0 / spaces).

    The self-service PIN. Returns None when there aren't 4 digits to compare —
    such a player can't self-verify and the admin sets them manually.
    """
    digits = re.sub(r"\D", "", phone or "")
    return digits[-4:] if len(digits) >= 4 else None


def phone_coverage(players) -> dict:
    """How many of these players can pass the last-4 PIN, and who cannot.

    `missing` names each player with no usable mobile (id and name, roster
    order) so the admin screen can list them and open each one to add a number.
    """
    missing = [{"id": str(p.id), "name": p.display_name} for p in players if not phone_last4(p.phone)]
    return {"with_phone": len(players) - len(missing), "total": len(players), "missing": missing}


async def dormant_player_ids(db: AsyncSession, club: Organisation) -> set[uuid.UUID]:
    """The club's players who last appeared before its dormancy window opened.

    Never-played players are NOT dormant — a name added last week has no
    appearance to be old, and treating "no games yet" as "long gone" would hide
    every new signing. Extracted so the roster screens that want to SHOW dormant
    players (the Net Manager's check-in list) and the ones that want them gone
    (the self-service name list) work off one definition rather than two.
    """
    months = club.dormancy_months if club.dormancy_months else DEFAULT_DORMANCY_MONTHS
    cutoff = months_ago(date.today(), months)
    lp_res = await db.execute(
        text(
            "SELECT ga.player_id, MAX(g.played_at) AS last_played "
            "FROM game_appearances ga "
            "JOIN games g ON ga.game_id = g.id "
            "JOIN players p ON ga.player_id = p.id "
            "WHERE p.organisation_id = :org "
            "GROUP BY ga.player_id"
        ),
        {"org": club.id},
    )
    last = {pid: lp for pid, lp in lp_res.fetchall()}
    # Football writes no game_appearances: who played is afl_player_game_lines,
    # our side only. The table exists only in a football database, so the
    # cricket read above is all a cricket club ever runs.
    if (await db.execute(text("SELECT to_regclass('afl_player_game_lines')"))).scalar():
        fb = await db.execute(
            text(
                "SELECT l.player_id, MAX(g.played_at) FROM afl_player_game_lines l "
                "JOIN afl_game_details d ON d.game_id = l.game_id AND l.side = d.our_side "
                "JOIN games g ON g.id = l.game_id "
                "JOIN players p ON p.id = l.player_id "
                "WHERE p.organisation_id = :org AND l.played GROUP BY l.player_id"
            ),
            {"org": club.id},
        )
        for pid, lp in fb.fetchall():
            if lp and (last.get(pid) is None or lp > last[pid]):
                last[pid] = lp
    cleared = await dormancy.cleared_map(db, club.id)
    return {pid for pid, lp in last.items() if dormancy.is_dormant(lp, cleared.get(pid), cutoff)}


async def club_player_roster(db: AsyncSession, club: Organisation) -> list[Player]:
    """Every real player on the club's books, by name — whatever their status.

    The list Admin → Players shows. Callers narrow it themselves; nothing is
    dropped here, so a screen that reads this can never leave a name a club
    admin can plainly see somewhere else unreachable.
    """
    res = await db.execute(
        select(Player)
        .where(Player.organisation_id == club.id, Player.is_player.is_(True))
        .order_by(func.coalesce(Player.display_name_override, Player.name))
    )
    # Surname order: a free-text "First Last" override sorts by first name in SQL.
    return sorted(res.scalars().all(), key=lambda p: name_sort_key(p.display_name))


async def active_self_service_players(db: AsyncSession, club: Organisation) -> list[Player]:
    """Active (non-dormant) real players for the club — the self-service name
    list and the admin phone-coverage denominator.

    "Active" = a real player not manually marked inactive and not dormant (last
    appeared inside the club's dormancy window). Never-played players (freshly
    added) are kept — they're current additions, not dormant history. Mirrors
    the matrix's recency rule so the public name list matches the admin roster.
    """
    dormant = await dormant_player_ids(db, club)
    return [
        p for p in await club_player_roster(db, club)
        if p.status != "inactive" and p.id not in dormant
    ]

VALID_STATUSES = {"AVAILABLE", "UNAVAILABLE", "MAYBE", "NO_RESPONSE"}
# A period asserts a state, so NO_RESPONSE (the absence of an answer) isn't valid.
PERIOD_STATUSES = {"AVAILABLE", "UNAVAILABLE", "MAYBE"}

# Fallback dormancy window (months) if a club hasn't set one. A player who last
# appeared more than this long ago is "dormant": surfaced behind a toggle so
# selection works off the current squad, not the entire historical roster.
# Distinct from the manual status='inactive' flag.
DEFAULT_DORMANCY_MONTHS = 24


def months_ago(d: date, months: int) -> date:
    """The date `months` calendar months before `d`, clamped to month length
    (e.g. 31 Mar minus 1 month -> 28/29 Feb). Avoids a python-dateutil dep."""
    total = (d.year * 12 + (d.month - 1)) - months
    year, month = divmod(total, 12)
    month += 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


class AvailabilitySet(BaseModel):
    player_id: str
    date: date
    status: str
    note: Optional[str] = None


class AvailabilityBulk(BaseModel):
    items: list[AvailabilitySet]


class PeriodCreate(BaseModel):
    player_id: str
    start_date: date
    end_date: Optional[date] = None  # None = open-ended
    status: str = "UNAVAILABLE"
    reason: Optional[str] = None


async def _owned_player_ids(db: AsyncSession, club_id) -> set:
    res = await db.execute(select(Player.id).where(Player.organisation_id == club_id))
    return {r[0] for r in res.fetchall()}


def local_now(tz: Optional[str]) -> Optional[datetime]:
    """Naive local time in the viewer's IANA timezone, or None when none was
    given or it is not one. None keeps today's behaviour (date only)."""
    if not tz or len(tz) > 64:
        return None
    try:
        return datetime.now(ZoneInfo(tz)).replace(tzinfo=None)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


async def upcoming_fixtures_by_date(
    db: AsyncSession, club_id, with_scope: bool = False, with_detail: bool = False,
    now_local: Optional[datetime] = None, hide_juniors: bool = False,
) -> dict[str, list[dict]]:
    """{date_iso: [fixture entries]} for every upcoming club fixture.

    Dates are the union of each fixture's played_on and end_on; a two-day game
    appears under both its dates (role 'day1'/'day2'), a one-day game under its
    single date ('single'). Shared by the admin matrix and the player-facing
    self-service page so both agree on which dates are collectable.

    `with_scope` adds the fixture's `team_id` and `grade_id`. Only the admin
    matrix asks: the self-service page is unauthenticated and has no use for
    them. `with_detail` adds `start_time` and `venue` for the self-service page.

    `now_local` (the viewer's local time, from `local_now`) drops every game that
    has started or whose start time has passed, so availability moves on to the
    next game. Left None, only whole past dates drop, as before.

    `hide_juniors` drops every fixture whose grade Manage Grades calls junior
    (services/junior_fixtures.py), and with it any date that only juniors play.
    """
    fx_res = await db.execute(
        select(Fixture)
        .where(
            Fixture.organisation_id == club_id,
            # A two-day game whose first day has gone still has its second to answer.
            or_(
                Fixture.played_on >= (now_local.date() if now_local else date.today()),
                Fixture.end_on >= (now_local.date() if now_local else date.today()),
            ),
            Fixture.status != "CANCELLED",
        )
        .order_by(Fixture.played_on.asc().nullslast(), Fixture.start_time.asc().nullslast())
    )
    fixtures = fx_res.scalars().all()
    junior_ids = await junior_fixture_ids(db, club_id, fixtures) if hide_juniors else set()
    by_date: dict[str, list[dict]] = {}
    today = now_local.date() if now_local else date.today()
    for f in fixtures:
        if str(f.id) in junior_ids:
            continue
        two_day = bool(f.played_on and f.end_on and f.end_on > f.played_on)
        spans = []
        if f.played_on:
            spans.append((f.played_on, "day1" if two_day else "single"))
        if two_day:
            spans.append((f.end_on, "day2"))
        for d, role in spans:
            if d < today:
                continue
            # Each day is judged on its own clock: a game's status says it is
            # under way, which is true of day 1 and says nothing about day 2.
            if role == "day2":
                if fixture_has_started(None, d, f.start_time, now_local):
                    continue
            elif fixture_has_started(f.status, f.played_on, f.start_time, now_local):
                continue
            entry = {
                "id": str(f.id),
                "label": f.label,
                "opponent_name": f.opponent_name,
                "home_away": f.home_away,
                "role": role,
                "two_day": role in ("day1", "day2"),
            }
            if role in ("day1", "day2"):
                # Both days, so a screen can say "week 1 of 2" and link the pair.
                entry["day1"] = f.played_on.isoformat()
                entry["day2"] = f.end_on.isoformat()
            if with_scope:
                entry["team_id"] = str(f.team_id) if f.team_id else None
                entry["grade_id"] = str(f.grade_id) if f.grade_id else None
            if with_detail:
                entry["start_time"] = f.start_time
                entry["venue"] = f.venue
            by_date.setdefault(d.isoformat(), []).append(entry)
    return by_date


def allow_maybe(club) -> bool:
    """Whether the club records "Maybe". True unless the club switched it off."""
    return getattr(club, "availability_allow_maybe", True) is not False


MAYBE_OFF = "Maybe is switched off for this club. Record Available or Unavailable."


# ─── How far ahead a player may answer for themselves ───────────────────────
# A club can stop players saying Available (or Maybe) more than N weeks out while
# still letting them flag Unavailable further ahead (holidays, work). NULL is no
# limit. Only the player's own page is bound: selectors record anything, and an
# answer already stored past a window is kept and still shows. Taking an answer
# back (NO_RESPONSE) is always allowed.

WINDOW_MAX_WEEKS = 52
# Which window binds which answer. Maybe is a soft yes, so it sits with Available.
_WINDOW_FOR = {"AVAILABLE": "available", "MAYBE": "available", "UNAVAILABLE": "unavailable"}


def clean_window_weeks(raw) -> Optional[int]:
    """A stored window: None (no limit) or a whole number of weeks, 1 to 52."""
    if raw is None or raw == "":
        return None
    try:
        n = int(raw)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Weeks ahead must be a whole number, or blank for no limit.")
    if n < 1 or n > WINDOW_MAX_WEEKS:
        raise HTTPException(status_code=400, detail=f"Weeks ahead must be between 1 and {WINDOW_MAX_WEEKS}, or blank for no limit.")
    return n


def answer_window(club, today: date) -> dict:
    """The club's windows as weeks and as the last date each answer can be given
    for, counted from `today` (the player's local day). None means no limit."""
    out = {}
    for key, col in (("available", "availability_weeks_available"), ("unavailable", "availability_weeks_unavailable")):
        weeks = getattr(club, col, None)
        weeks = int(weeks) if weeks else None
        out[f"{key}_weeks"] = weeks
        out[f"{key}_until"] = (today + timedelta(days=7 * weeks)).isoformat() if weeks else None
    return out


def window_refusal(club, status: str, on: date, today: date) -> Optional[str]:
    """Why the player may not give `status` for `on` yet, or None when they may."""
    key = _WINDOW_FOR.get(status)
    if key is None:
        return None
    weeks = getattr(club, f"availability_weeks_{key}", None)
    if not weeks or on <= today + timedelta(days=7 * int(weeks)):
        return None
    opens = on - timedelta(days=7 * int(weeks))
    word = "Unavailable" if key == "unavailable" else ("Maybe" if status == "MAYBE" else "Available")
    return (f"Your club takes {word} answers up to {int(weeks)} week{'s' if int(weeks) != 1 else ''} ahead. "
            f"You can answer for this date from {opens.strftime('%a %-d %b')}.")


@router.get("/config", dependencies=[Depends(require_any_cap(*SELECT_ANY))])
async def availability_config(
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    user: User = Depends(get_current_user),
):
    """The few club settings every BetterSelect screen needs: whether Maybe is
    offered, the half-available colours, how far back the pools reach, the
    per-team starting filters, and the club's squads in XI order (so "top 3
    squads" can be worked out where the pool is)."""
    from app.services import selection_rules as rules_svc
    cfg = rules_svc.club_config(club)
    rows = (await db.execute(
        text("SELECT id, name, sequence FROM teams WHERE organisation_id = :org AND is_active "
             "ORDER BY (sequence IS NULL OR sequence <= 0), sequence, name"),
        {"org": club.id},
    )).fetchall()
    return {
        "allow_maybe": allow_maybe(club),
        "half_colours": cfg["half_colours"],
        "week_names": cfg["week_names"],
        "played_years": cfg["played_years"],
        "team_defaults": cfg["team_defaults"],
        "squads": [{"id": str(i), "name": (n or "").strip(), "sequence": q} for i, n, q in rows],
    }


_AVAIL_WORD = {"AVAILABLE": "Available", "UNAVAILABLE": "Unavailable", "MAYBE": "Maybe", "NO_RESPONSE": "No response"}


async def audit_availability(db: AsyncSession, club_id, player_id, on_date, old, new, note, self_service: bool = False,
                             captain: Optional[str] = None) -> None:
    """One audit_events row for a recorded answer: who, which player, which date, from what to what."""
    from app.services import player_audit
    if (old or "NO_RESPONSE") == new and not note:
        return
    pname = await player_audit.player_name(db, player_id)
    when = on_date.strftime("%a %-d %b")
    was = f" (was {_AVAIL_WORD.get(old or 'NO_RESPONSE', old)})" if old and old != new else ""
    tail = f" - {note}" if note else ""
    # A captain marking a teammate after the game: the trail names the captain (their own page
    # link), not a user, so the club can see who answered for whom.
    by_captain = f" by captain {captain}" if captain else ""
    await player_audit.record(
        db, club_id=club_id, area="availability", action="availability_set",
        summary=f"{pname} marked {_AVAIL_WORD.get(new, new)} for {when}{was}{tail}{by_captain}",
        player_id=player_id, player_name_=pname,
        detail={"date": on_date.isoformat(), "from": old, "to": new, "note": note},
        # The player's own answer through their link names the player, not a user.
        **({"user": None, "via": "player link", "by": pname} if self_service else {}),
        **({"user": None, "via": "captain", "by": captain} if captain else {}),
    )


async def _upsert(db: AsyncSession, item: AvailabilitySet, club_id, user_id, player_ids: set, club=None) -> None:
    if item.status not in VALID_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status: {item.status}")
    if item.status == "MAYBE" and club is not None and not allow_maybe(club):
        raise HTTPException(status_code=400, detail=MAYBE_OFF)
    pid = uuid.UUID(item.player_id)
    if pid not in player_ids:
        raise HTTPException(status_code=404, detail="Player not found")
    res = await db.execute(
        select(PlayerAvailability).where(
            PlayerAvailability.player_id == pid,
            PlayerAvailability.avail_date == item.date,
        )
    )
    row = res.scalar_one_or_none()
    old_status = row.status if row else None
    await audit_availability(db, club_id, pid, item.date, old_status, item.status, item.note)
    if row:
        row.status = item.status
        row.note = item.note
        row.source = "admin"  # an admin override re-stamps a self-reported row
        row.recorded_by = user_id
        row.recorded_at = datetime.now(timezone.utc)
    else:
        db.add(PlayerAvailability(
            organisation_id=club_id,
            player_id=pid,
            avail_date=item.date,
            status=item.status,
            note=item.note,
            source="admin",
            recorded_by=user_id,
        ))


async def resolve_period_statuses(
    db: AsyncSession, club_id, dates: list[date],
) -> dict[str, dict[str, dict]]:
    """{date_iso: {player_id_str: {status, reason, period_id, start, end}}} from
    covering availability periods.

    When several periods overlap a date, the most recently-starting one wins
    (tie-break: later created_at). Callers layer explicit per-date availability
    rows on top — an explicit answer always takes precedence over a period.
    """
    if not dates:
        return {}
    dmin, dmax = min(dates), max(dates)
    res = await db.execute(
        select(PlayerAvailabilityPeriod)
        .where(
            PlayerAvailabilityPeriod.organisation_id == club_id,
            PlayerAvailabilityPeriod.start_date <= dmax,
            or_(
                PlayerAvailabilityPeriod.end_date.is_(None),
                PlayerAvailabilityPeriod.end_date >= dmin,
            ),
        )
        .order_by(
            PlayerAvailabilityPeriod.start_date.asc(),
            PlayerAvailabilityPeriod.created_at.asc(),
        )
    )
    periods = res.scalars().all()
    out: dict[str, dict[str, dict]] = {}
    for d in dates:
        di = d.isoformat()
        for p in periods:
            if p.start_date <= d and (p.end_date is None or p.end_date >= d):
                # asc order => the last matching write wins (most recent period).
                out.setdefault(di, {})[str(p.player_id)] = {
                    "status": p.status,
                    "reason": p.reason,
                    "period_id": p.id,
                    "start": p.start_date.isoformat(),
                    "end": p.end_date.isoformat() if p.end_date else None,
                }
    return out


@router.get("/matrix", dependencies=[Depends(require_any_cap(SELECT_AVAILABILITY, MANAGE_SELECTIONS))])
async def availability_matrix(
    tz: Optional[str] = None,
    juniors: bool = False,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
):
    """All active players x upcoming playing dates, with recorded availability.

    Dates are the union of every upcoming fixture's played_on and end_on. Each
    date lists the fixtures occurring that day; a two-day game appears under
    both its dates (role 'day1'/'day2'), a one-day game under its single date.

    `squad_next` is each squad's own next game ({team_id: {date, scope, ...}}),
    so the Squads board reads a squad's availability against ITS next game and
    not the club's first date. See services/squad_next_game.py.

    Junior grades (per Manage Grades) are left out unless `juniors=true`.
    """
    by_date = await upcoming_fixtures_by_date(
        db, club.id, with_scope=True, now_local=local_now(tz), hide_juniors=not juniors,
    )
    # A squad may cover several teams (migration 336): its next game is the
    # earliest of any of their grades.
    sq_sides = await squad_sides.load(db, club.id)
    squad_next = squad_next_games(
        by_date, [(tid, (sq_sides.grade_ids(tid) or None)) for tid in sq_sides.squads],
    )

    # All real players (not just status=active): the frontend filter bar decides
    # what to show. We hand back enough per-player signal — manual status, plus
    # derived recency — for it to default to the "current squad" (~150) instead
    # of every historical name (~1500).
    pl_res = await db.execute(
        select(Player)
        .where(
            Player.organisation_id == club.id,
            Player.is_player.is_(True),
        )
        .order_by(func.coalesce(Player.display_name_override, Player.name))
    )
    players = sorted(pl_res.scalars().all(), key=lambda p: name_sort_key(p.display_name))

    # Recency + squad derivation from appearance history (no schema needed).
    # "dormant" = has played before but not within the club's dormancy window —
    # the auto-archive bucket (KlubPro-style) so selection works off current
    # players. Window is the club setting (months), defaulting to 24.
    months = club.dormancy_months if club.dormancy_months else DEFAULT_DORMANCY_MONTHS
    cutoff = months_ago(date.today(), months)

    last_played_map: dict[uuid.UUID, date] = {}
    lp_res = await db.execute(
        text(
            "SELECT ga.player_id, MAX(g.played_at) AS last_played "
            "FROM game_appearances ga "
            "JOIN games g ON ga.game_id = g.id "
            "JOIN players p ON ga.player_id = p.id "
            "WHERE p.organisation_id = :org "
            "GROUP BY ga.player_id"
        ),
        {"org": club.id},
    )
    for pid, lp in lp_res.fetchall():
        last_played_map[pid] = lp

    # Recent squads = team names a player appeared for inside the dormancy
    # window, i.e. the squads they currently belong to (not decades of history).
    squads_map: dict[uuid.UUID, set] = {}
    sq_res = await db.execute(
        text(
            "SELECT DISTINCT ga.player_id, ga.team_name "
            "FROM game_appearances ga "
            "JOIN games g ON ga.game_id = g.id "
            "JOIN players p ON ga.player_id = p.id "
            "WHERE p.organisation_id = :org "
            "AND ga.team_name IS NOT NULL AND ga.team_name <> '' "
            "AND g.played_at >= :cutoff"
        ),
        {"org": club.id, "cutoff": cutoff},
    )
    for pid, name in sq_res.fetchall():
        squads_map.setdefault(pid, set()).add(name.strip())

    # Manual squad assignments (team_members) — the admin's source of truth —
    # unioned in so the squad filter reflects hand-picked members too, not just
    # recent appearance history.
    mem_res = await db.execute(
        text(
            "SELECT tm.player_id, t.name FROM team_members tm "
            "JOIN teams t ON tm.team_id = t.id "
            "WHERE tm.organisation_id = :org AND t.name IS NOT NULL AND t.name <> ''"
        ),
        {"org": club.id},
    )
    for pid, name in mem_res.fetchall():
        squads_map.setdefault(pid, set()).add(name.strip())

    avail_map: dict[str, dict[str, dict]] = {}
    date_keys = list(by_date.keys())
    if date_keys:
        av_res = await db.execute(
            select(PlayerAvailability).where(
                PlayerAvailability.organisation_id == club.id,
                PlayerAvailability.avail_date.in_([date.fromisoformat(d) for d in date_keys]),
            )
        )
        for a in av_res.scalars().all():
            avail_map.setdefault(str(a.player_id), {})[a.avail_date.isoformat()] = {
                "status": a.status,
                "note": a.note,
                # 'admin' | 'self' — so the matrix can badge player-reported cells.
                "source": a.source or "admin",
            }

        # Layer covering availability periods UNDER the explicit answers above: a
        # period supplies a date's status only where no per-date row exists.
        # Period-derived cells carry source='period' + reason/range so the UI can
        # mark them distinctly (and a click still writes an explicit override).
        period_map = await resolve_period_statuses(
            db, club.id, [date.fromisoformat(d) for d in date_keys]
        )
        for di, players_d in period_map.items():
            for pid, info in players_d.items():
                if avail_map.get(pid, {}).get(di) is not None:
                    continue  # explicit answer wins
                avail_map.setdefault(pid, {})[di] = {
                    "status": info["status"],
                    "note": info["reason"],
                    "source": "period",
                    "reason": info["reason"],
                    "period_start": info["start"],
                    "period_end": info["end"],
                }

    # The club's association rules, as they stand for a player with no
    # particular match in mind — fees, registration, training, an age limit
    # written across the whole club. A rule scoped to one grade has no grade to
    # compare with here and stays out of it, as does anything that only means
    # something against a fixture; the selection board answers those.
    # Imported here, not at module scope: selection_pool imports this module,
    # and a module-level import back would close the circle.
    from app.services.selection_pool import club_rule_context
    rules = await club_rule_context(db, club, players)

    all_squads = sorted({s for names in squads_map.values() for s in names}, key=natural_key)
    squad_meta = await _squad_meta(db, club.id, sq_sides, all_squads)
    competitions, comp_by_squad = await _current_competitions(db, club.id, by_date, sq_sides, all_squads)

    return {
        "dates": [
            {"date": d, "fixtures": by_date[d]}
            for d in sorted(by_date.keys())
        ],
        "players": [
            _player_entry(p, last_played_map.get(p.id), squads_map.get(p.id), cutoff, rules,
                          competitions=sorted({c for n in squads_map.get(p.id, ()) for c in comp_by_squad.get(n, ())}))
            for p in players
        ],
        "availability": avail_map,
        "all_squads": all_squads,
        # Per squad name: is it switched off, is it a junior side. Lets the
        # Squad filter offer only the squads worth picking.
        "squad_meta": squad_meta,
        # The competitions the club has games in from here on, in the club's own
        # order: [{id, name}]. Each player carries the ids of those their squads
        # play in. Lets the Competition filter offer today's competitions only.
        "competitions": competitions,
        "dormancy_months": months,
        "squad_next": squad_next,
        # Empty for a club that has written no rules, which is what keeps the
        # roster and the matrix looking exactly as they did.
        "rules": {"active": rules.active, "applied": rules.rules},
    }


async def _squad_meta(db: AsyncSession, club_id, sq_sides, names: list[str]) -> dict[str, dict]:
    """``{squad name: {active, junior}}`` for the names the Squad filter lists.

    A name is either one of the club's squads (a team) or a team name read off
    appearance history. A switched-off team is not active. Junior is Manage
    Grades' answer (as for fixtures, services/junior_fixtures.py): a squad's own
    grades first, else its name. It fails open: a name that does not read as
    junior is not junior.
    """
    categories = await org_grade_category_sets(db, club_id)
    by_name = {sq.name.strip(): sq for sq in sq_sides.squads.values()}
    out: dict[str, dict] = {}
    for name in names:
        sq = by_name.get(name)
        out[name] = {
            "active": sq.is_active if sq else True,
            "junior": squad_sides.squad_is_junior(sq_sides, categories, name),
        }
    return out


async def _current_competitions(
    db: AsyncSession, club_id, by_date: dict, sq_sides, names: list[str],
) -> tuple[list[dict], dict[str, set]]:
    """``([{id, name}], {squad name: {competition id}})`` for the Competition filter.

    "Current" means a competition one of the club's upcoming games is in: the
    competition of the fixture's grade (else its squad's grade), through the
    club's own answer (``club_grade_competitions``), never a shared fixture's
    foreign ``competition_id``. A squad is in a competition when any grade of
    its teams is: a club squad by its teams, a name read off appearance history
    by the grade of that name. A grade nobody has grouped into a competition
    counts for nothing, so a squad with no grouped grade is in none (the screen
    says so rather than guessing).
    """
    grade_comp = await club_grade_competitions(db, club_id)

    def grade_of(entry) -> Optional[str]:
        if entry.get("grade_id"):
            return entry["grade_id"]
        sq = sq_sides.squads.get(entry.get("team_id") or "")
        return sq.grade_id if sq else None

    current: set[str] = set()
    for entries in by_date.values():
        for e in entries:
            c = grade_comp.get(grade_of(e) or "")
            if c:
                current.add(str(c))
    if not current:
        return [], {}

    rows = (await db.execute(
        text(
            "SELECT id, name FROM club_competitions "
            "WHERE organisation_id = :org AND id = ANY(CAST(:ids AS uuid[])) "
            "ORDER BY display_order NULLS LAST, name"
        ),
        {"org": club_id, "ids": [uuid.UUID(c) for c in current]},
    )).fetchall()
    competitions = [{"id": str(r[0]), "name": r[1]} for r in rows]

    by_name = {sq.name.strip(): sq for sq in sq_sides.squads.values()}
    out: dict[str, set] = {}
    for name in names:
        sq = by_name.get(name)
        grade_ids = sq_sides.grade_ids(sq.id) if sq else sq_sides.grade_ids_by_key.get(grade_key(name), set())
        comps = {str(grade_comp[g]) for g in grade_ids if grade_comp.get(g)} & current
        if comps:
            out[name] = comps
    return competitions, out


class DormancyBody(BaseModel):
    # True: "no longer dormant" (the player is back). False: dormant again.
    active: bool


@router.put("/players/{player_id}/dormancy")
async def set_dormancy(
    player_id: str,
    body: DormancyBody,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    user: User = Depends(require_any_cap(SELECT_AVAILABILITY, SELECT_SQUADS, MANAGE_SELECTIONS)),
):
    """Mark a long-absent player "no longer dormant", or undo it.

    Sets ``players.dormancy_cleared_on`` to today (None to undo), which counts as
    a last-active date for the dormancy test and nothing else
    (services/dormancy.py): the player shows in availability, the squads board,
    selection and the self-service list in the weeks before their first game, and
    goes dormant again by itself if they never play. Their last-played date is
    never touched. Audited, and a person can reverse it.
    """
    from app.services import player_audit  # as set_availability does
    try:
        pid = uuid.UUID(player_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Player not found")
    player = await db.get(Player, pid)
    if not player or player.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Player not found")
    before = player.dormancy_cleared_on
    player.dormancy_cleared_on = date.today() if body.active else None
    # A swallowed audit error is rolled back inside record(); read what the
    # reply needs first so nothing is a lazy load afterwards.
    name = player.display_name
    cleared_on = player.dormancy_cleared_on
    await player_audit.record(
        db, club_id=club.id, area="availability",
        action="dormancy_cleared" if body.active else "dormancy_restored",
        summary=f"{name} marked no longer dormant" if body.active else f"{name} marked dormant again",
        player_id=pid, player_name_=name,
        detail={"before": before.isoformat() if before else None,
                "after": cleared_on.isoformat() if cleared_on else None},
    )
    await db.commit()
    return {"player_id": str(pid), "dormancy_cleared_on": cleared_on.isoformat() if cleared_on else None}


def _player_entry(p: Player, last_played: Optional[date], squads: Optional[set], cutoff: date,
                  rules=None, competitions: Optional[list] = None) -> dict:
    # Derived recency. inactive (manual) takes precedence; otherwise dormant if
    # they've played but not since the cutoff. Never-played players are neither
    # (e.g. a freshly-added manual player with no appearance history yet).
    manual_inactive = p.status == "inactive"
    dormant = dormancy.is_dormant(last_played, p.dormancy_cleared_on, cutoff)
    return {
        "id": str(p.id),
        "display_name": p.display_name,
        "photo_url": p.photo_url,
        "skill_positions": p.skill_positions or [],
        "player_role": p.player_role,
        "gender": p.gender,
        "status": p.status,
        "last_played": last_played.isoformat() if last_played else None,
        # The day a club said this player is back (services/dormancy.py). The
        # screens judge "still around" on the later of this and last_played.
        "dormancy_cleared_on": p.dormancy_cleared_on.isoformat() if p.dormancy_cleared_on else None,
        "squads": sorted(squads) if squads else [],
        # Ids from the matrix's `competitions`: those this player's squads play in.
        "competitions": competitions or [],
        "is_inactive": manual_inactive,
        "is_dormant": dormant and not manual_inactive,
        # Convenience flag the UI defaults its filter on: a "current" player is
        # neither manually inactive nor dormant.
        "is_current": not manual_inactive and not dormant,
        # Club rules this player falls foul of whatever the match. Same shape
        # the selection pool sends, so one component draws both.
        "rule_flags": (rules.player_flags.get(str(p.id), []) if rules else []),
        "rule_notes": (rules.player_notes.get(str(p.id), []) if rules else []),
        "rule_state": _rule_state(rules.player_flags.get(str(p.id), []) if rules else []),
    }


def _rule_state(flags: list) -> str:
    if any(f["severity"] == "block" for f in flags):
        return "block"
    return "warn" if any(f["severity"] == "warn" for f in flags) else "ok"


@router.post("")
async def set_availability(
    body: AvailabilitySet,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    user: User = Depends(require_any_cap(SELECT_AVAILABILITY, MANAGE_SELECTIONS)),
):
    player_ids = await _owned_player_ids(db, club.id)
    await _upsert(db, body, club.id, user.id, player_ids, club)
    await db.commit()
    return {"status": "ok"}


@router.post("/bulk")
async def set_availability_bulk(
    body: AvailabilityBulk,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    user: User = Depends(require_any_cap(SELECT_AVAILABILITY, MANAGE_SELECTIONS)),
):
    player_ids = await _owned_player_ids(db, club.id)
    for item in body.items:
        await _upsert(db, item, club.id, user.id, player_ids, club)
    await db.commit()
    return {"status": "ok", "count": len(body.items)}


@router.get("", dependencies=[Depends(require_any_cap(SELECT_AVAILABILITY, MANAGE_SELECTIONS))])
async def list_for_date(
    on: date,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
):
    """All recorded availability for the caller's club on a given date —
    explicit per-date answers plus any covering period (explicit wins)."""
    res = await db.execute(
        select(PlayerAvailability).where(
            PlayerAvailability.organisation_id == club.id,
            PlayerAvailability.avail_date == on,
        )
    )
    rows = res.scalars().all()
    out = [
        {"player_id": str(a.player_id), "status": a.status, "note": a.note, "source": a.source or "admin"}
        for a in rows
    ]
    seen = {str(a.player_id) for a in rows}
    period_map = await resolve_period_statuses(db, club.id, [on])
    for pid, info in period_map.get(on.isoformat(), {}).items():
        if pid in seen:
            continue
        out.append({
            "player_id": pid,
            "status": info["status"],
            "note": info["reason"],
            "source": "period",
            "reason": info["reason"],
            "period_start": info["start"],
            "period_end": info["end"],
        })
    return out


@router.get("/periods", dependencies=[Depends(require_any_cap(SELECT_AVAILABILITY, MANAGE_SELECTIONS))])
async def list_periods(
    include_past: bool = False,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
):
    """Availability periods for the club. Active/upcoming only by default; pass
    include_past=true for the full history."""
    name_col = func.coalesce(Player.display_name_override, Player.name)
    q = (
        select(PlayerAvailabilityPeriod, name_col)
        .join(Player, Player.id == PlayerAvailabilityPeriod.player_id)
        .where(PlayerAvailabilityPeriod.organisation_id == club.id)
    )
    if not include_past:
        q = q.where(or_(
            PlayerAvailabilityPeriod.end_date.is_(None),
            PlayerAvailabilityPeriod.end_date >= date.today(),
        ))
    q = q.order_by(PlayerAvailabilityPeriod.start_date.asc(), name_col.asc())
    res = await db.execute(q)
    return [
        {
            "id": p.id,
            "player_id": str(p.player_id),
            "player_name": name,
            "start_date": p.start_date.isoformat(),
            "end_date": p.end_date.isoformat() if p.end_date else None,
            "status": p.status,
            "reason": p.reason,
        }
        for p, name in res.all()
    ]


@router.post("/periods")
async def create_period(
    body: PeriodCreate,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    user: User = Depends(require_any_cap(SELECT_AVAILABILITY, MANAGE_SELECTIONS)),
):
    if body.status not in PERIOD_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status: {body.status}")
    if body.status == "MAYBE" and not allow_maybe(club):
        raise HTTPException(status_code=400, detail=MAYBE_OFF)
    if body.end_date and body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="End date is before start date")
    try:
        pid = uuid.UUID(body.player_id)
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Invalid player_id")
    if pid not in await _owned_player_ids(db, club.id):
        raise HTTPException(status_code=404, detail="Player not found")
    period = PlayerAvailabilityPeriod(
        organisation_id=club.id,
        player_id=pid,
        start_date=body.start_date,
        end_date=body.end_date,
        status=body.status,
        reason=(body.reason or "").strip() or None,
        recorded_by=user.id,
    )
    db.add(period)
    from app.services import player_audit
    pname = await player_audit.player_name(db, pid)
    rng = body.start_date.strftime("%-d %b") + (f" to {body.end_date.strftime('%-d %b')}" if body.end_date else " onwards")
    await player_audit.record(
        db, club_id=club.id, area="availability", action="availability_period_added",
        summary=f"{pname} marked {_AVAIL_WORD.get(body.status, body.status)} {rng}" + (f" - {period.reason}" if period.reason else ""),
        player_id=pid, player_name_=pname,
        detail={"start": body.start_date.isoformat(), "end": body.end_date.isoformat() if body.end_date else None, "status": body.status})
    await db.commit()
    await db.refresh(period)
    return {"status": "ok", "id": period.id}


@router.delete("/periods/{period_id}")
async def delete_period(
    period_id: int,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    user: User = Depends(require_any_cap(SELECT_AVAILABILITY, MANAGE_SELECTIONS)),
):
    res = await db.execute(
        select(PlayerAvailabilityPeriod).where(
            PlayerAvailabilityPeriod.id == period_id,
            PlayerAvailabilityPeriod.organisation_id == club.id,  # cross-tenant guard
        )
    )
    period = res.scalar_one_or_none()
    if not period:
        raise HTTPException(status_code=404, detail="Period not found")
    from app.services import player_audit
    pname = await player_audit.player_name(db, period.player_id)
    await player_audit.record(
        db, club_id=club.id, area="availability", action="availability_period_removed",
        summary=f"{pname}: {_AVAIL_WORD.get(period.status, period.status)} period from {period.start_date.strftime('%-d %b')} removed",
        player_id=period.player_id, player_name_=pname)
    await db.delete(period)
    await db.commit()
    return {"status": "ok"}


# ─── Self-service availability link (admin side) ─────────────────────────────
# The player-facing public endpoints live in routers/public_availability.py.
# These admin endpoints manage the per-club link: enable/disable, the optional
# PIN toggle, the rotatable token, and a phone-coverage nudge (how many active
# players can actually self-serve).

class SelfServiceUpdate(BaseModel):
    enabled: Optional[bool] = None
    require_pin: Optional[bool] = None
    show_squad: Optional[bool] = None
    allow_maybe: Optional[bool] = None
    # How many weeks ahead players may answer on their own page. null clears the
    # limit, so these are read through model_fields_set: not sent leaves it alone.
    weeks_available: Optional[int] = None
    weeks_unavailable: Optional[int] = None
    # Show a Player Page button on the club's public site.
    show_on_site: Optional[bool] = None
    # The modules on a player's own page, in order. An empty list is a real
    # choice (everything off); only None means "not sent".
    dashboard_modules: Optional[list[str]] = None


async def _self_service_payload(db: AsyncSession, club: Organisation) -> dict:
    players = await active_self_service_players(db, club)
    return {
        "enabled": bool(club.availability_self_service_enabled),
        "require_pin": bool(club.availability_require_pin),
        "show_squad": bool(club.availability_show_squad),
        "allow_maybe": allow_maybe(club),
        "weeks_available": club.availability_weeks_available,
        "weeks_unavailable": club.availability_weeks_unavailable,
        "show_on_site": club.availability_show_on_site is not False,
        # Every module the page can show, with whether this club has it on and
        # why it cannot be (a missing module, or a switch it depends on).
        "dashboard_modules": player_dashboard.catalogue_for(club),
        "token": club.availability_link_token,
        # The link is a frontend route; the admin UI prefixes its own origin.
        "path": f"/playerdash/{club.availability_link_token}" if club.availability_link_token else None,
        "phone_coverage": phone_coverage(players),
    }


@router.get("/self-service", dependencies=[Depends(require_any_cap(SELECT_AVAILABILITY, MANAGE_SELECTIONS))])
async def get_self_service(
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    user: User = Depends(get_current_user),
):
    """Current self-service link config + a phone-coverage count."""
    return await _self_service_payload(db, club)


@router.post("/self-service")
async def update_self_service(
    body: SelfServiceUpdate,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    user: User = Depends(require_any_cap(SELECT_AVAILABILITY, MANAGE_SELECTIONS)),
):
    """Enable/disable the link, flip the PIN requirement and/or whether players
    are shown their squad. A key that is not sent leaves its setting alone.
    Enabling for the first time mints a token if the club doesn't have one yet."""
    if body.require_pin is not None:
        club.availability_require_pin = bool(body.require_pin)
    if body.show_squad is not None:
        club.availability_show_squad = bool(body.show_squad)
    if body.allow_maybe is not None:
        club.availability_allow_maybe = bool(body.allow_maybe)
    if body.show_on_site is not None:
        club.availability_show_on_site = bool(body.show_on_site)
    sent = body.model_fields_set
    if "weeks_available" in sent:
        club.availability_weeks_available = clean_window_weeks(body.weeks_available)
    if "weeks_unavailable" in sent:
        club.availability_weeks_unavailable = clean_window_weeks(body.weeks_unavailable)
    if body.dashboard_modules is not None:
        club.player_dashboard_modules = player_dashboard.store(body.dashboard_modules)
    if body.enabled is not None:
        club.availability_self_service_enabled = bool(body.enabled)
        if body.enabled and not club.availability_link_token:
            club.availability_link_token = secrets.token_urlsafe(24)
    await db.commit()
    await db.refresh(club)
    return await _self_service_payload(db, club)


@router.post("/self-service/regenerate")
async def regenerate_self_service(
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    user: User = Depends(require_any_cap(SELECT_AVAILABILITY, MANAGE_SELECTIONS)),
):
    """Rotate the token — the old link/QR stops working immediately."""
    club.availability_link_token = secrets.token_urlsafe(24)
    await db.commit()
    await db.refresh(club)
    return await _self_service_payload(db, club)
