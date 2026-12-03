"""BetterFantasyCricket engine — round generation, the priced pool, settlement.

The DB-bound half of the scoring/pricing core. It reads the club's real data
through the org-scoped ``v_effective_*`` views (so merges and manual adjustments
are respected) and writes the fantasy spine:

  - ``generate_rounds``  groups the season's games into weekly fantasy rounds
  - ``build_pool``       classifies each eligible player and prices them from
                         their recent record
  - ``settle_round``     computes per-player fantasy points for a round from the
                         scorecards, idempotently (safe to re-run after a re-sync)

Squad-level scoring (best 11, captain, transfer hit) lives with the salary-cap
engine, which has the managers and squads. Price movement after each scored round
is ``fantasy_pricing.recompute_prices``, called from ``settle_round`` and
``unsettle_round``. Pure points and role maths come from ``fantasy_scoring``. Full
design: docs/betterfantasycricket.md.

NOTE: not exercised in the build sandbox (no database). Verify on a deployed
environment after migration 087.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Organisation
from app.services import fantasy_squad, fantasy_draft, fantasy_pricing, fantasy_queue
from app.services import grassroots_scores_client as gr
from app.services import playhq_client
from app.services.club_match import team_is_club
from app.services.club_grades import club_game_sql, club_grade_rows
from app.services.fantasy_scoring import (
    DEFAULT_RULES, DEFAULT_SCORING, classify_role, score_player_round,
)

logger = logging.getLogger(__name__)

# Recent window (in seasons, inclusive of the current year) used to price form.
PRICE_WINDOW_YEARS = 3
# A match longer than this many days between first and last day is treated as bad data.
MAX_MATCH_SPAN_DAYS = 10
# A round is a club weekend, or two when a two day game bridges them. Weeks joined by bridging games
# that stretch past this many days are not one round: every week of a season whose two day games start
# on alternate Saturdays is bridged to the next (Sunbury, Nov 2026: 30 Oct to 20 Dec read as ONE round,
# locked for seven weeks and never scored), so such a chain is cut back into one round per club weekend.
MAX_ROUND_SPAN_DAYS = 14

# A season rule (ISO date) for a competition that starts part way through the cricket season, say
# after Christmas. Every match that starts before it is left out of the draw, so round 1 is the
# first club weekend on or after it and earlier games score for nobody. Absent means the whole
# season. Set through ``PUT /club-admin/fantasy/season/{id}/start``, never while anything a
# manager did hangs off a round (``start_change_blockers``).
START_DATE_RULE = "start_date"


def season_start(rules) -> date | None:
    """The competition's first day from the season rules, or None for the whole season."""
    raw = (rules or {}).get(START_DATE_RULE)
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


async def start_change_blockers(session: AsyncSession, fs) -> list[str]:
    """Why the start date can't be moved now, in plain words; empty means it can.

    Moving the start renumbers every round, so round 1 gets new dates. Only what PEOPLE did blocks it:
    a team's locked lineup or points, a transfer, a head-to-head fixture, a hand-typed score. A round
    the nightly job confirmed with no teams in it, and the player points it wrote, are the engine's
    own output: ``reset_for_new_start`` reopens those (``unsettle_round``) and they are scored again
    from the new rounds. A club that created its season early and launches after Christmas has eight
    such rounds and nobody playing, and must not be told the start is locked."""
    row = (await session.execute(text("""
        SELECT
          (SELECT COUNT(DISTINCT x.squad_id) FROM fantasy_squad_round_scores x JOIN fantasy_rounds r ON r.id = x.round_id
             WHERE r.fantasy_season_id = CAST(:fs AS UUID)) AS teams,
          (SELECT COUNT(*) FROM fantasy_transactions x JOIN fantasy_rounds r ON r.id = x.round_id
             WHERE r.fantasy_season_id = CAST(:fs AS UUID)) AS trades,
          (SELECT COUNT(*) FROM fantasy_queued_transfers x JOIN fantasy_rounds r ON r.id = x.after_round_id
             WHERE r.fantasy_season_id = CAST(:fs AS UUID)) AS queued,
          (SELECT COUNT(*) FROM fantasy_h2h_fixtures x JOIN fantasy_rounds r ON r.id = x.round_id
             WHERE r.fantasy_season_id = CAST(:fs AS UUID)) AS h2h,
          (SELECT COUNT(*) FROM fantasy_player_round_scores x JOIN fantasy_rounds r ON r.id = x.round_id
             WHERE r.fantasy_season_id = CAST(:fs AS UUID) AND x.breakdown->>'manual' IS NOT NULL) AS manual
    """), {"fs": str(fs.id)})).mappings().one()
    out = []
    if row["teams"]:
        out.append(f"{row['teams']} team{' has' if row['teams'] == 1 else 's have'} already played a round (points or a locked lineup)")
    if row["trades"] or row["queued"]:
        out.append("managers have made transfers")
    if row["h2h"]:
        out.append("a head-to-head draft league has its fixtures drawn")
    if row["manual"]:
        out.append(f"{row['manual']} player score{' was' if row['manual'] == 1 else 's were'} typed in by hand")
    return out


async def confirmed_round_count(session: AsyncSession, fs) -> int:
    """Rounds a start change would reopen: every round confirmed so far (with no blockers, nobody played them)."""
    return int((await session.execute(text(
        "SELECT COUNT(*) FROM fantasy_rounds WHERE fantasy_season_id = CAST(:fs AS UUID) AND status = 'scored'"),
        {"fs": str(fs.id)})).scalar_one())


async def reset_for_new_start(session: AsyncSession, fs) -> int:
    """Clear what the engine scored on its own so the rounds can be rebuilt from a new start date.
    Call only when ``start_change_blockers`` is empty. Returns the number of rounds reopened.

    Every confirmed round is reopened through ``unsettle_round`` (latest first), which removes its
    player points, replays prices without it and takes back the free transfer it banked. Squads that
    exist now never played those rounds (a team that did is a blocker), so their free transfers are put
    back as they were, and one that joined mid-season is treated as joining before the competition
    starts: ``joined_round`` and ``catchup_points`` cleared. The season goes back to ``open`` (settling
    made it ``active``), so managers can still build their squads until round 1 locks."""
    from app.models.db import FantasyRound
    rounds = list((await session.execute(text(
        "SELECT id FROM fantasy_rounds WHERE fantasy_season_id = CAST(:fs AS UUID) AND status IN ('scored', 'unsettled') "
        "ORDER BY round_number DESC"), {"fs": str(fs.id)})).scalars())
    kept_ft = {str(r[0]): r[1] for r in (await session.execute(text(
        "SELECT id, free_transfers FROM fantasy_squads WHERE fantasy_season_id = CAST(:fs AS UUID)"),
        {"fs": str(fs.id)})).all()}
    reopened = 0
    for rid in rounds:
        rnd = await session.get(FantasyRound, rid)
        if rnd.status == "scored":
            await unsettle_round(session, fs, rnd)
            reopened += 1
    await session.execute(text(
        "UPDATE fantasy_rounds SET status = 'upcoming', scored_at = NULL, live_checked_at = NULL, updated_at = NOW() "
        "WHERE fantasy_season_id = CAST(:fs AS UUID) AND status = 'unsettled'"), {"fs": str(fs.id)})
    for sid, ft in kept_ft.items():
        await session.execute(text(
            "UPDATE fantasy_squads SET free_transfers = :f, joined_round = NULL, catchup_points = 0 "
            "WHERE id = CAST(:i AS UUID)"), {"f": ft, "i": sid})
    await fantasy_squad.recompute_squad_totals(session, fs)
    if fs.status == "active":
        await session.execute(text(
            "UPDATE fantasy_seasons SET status = 'open', updated_at = NOW() WHERE id = CAST(:fs AS UUID)"),
            {"fs": str(fs.id)})
        fs.status = "open"
    return reopened
# Price band the baseline maps into (defined with the price movement that shares it).
PRICE_MIN, PRICE_MAX, PRICE_FLOOR, PRICE_K = (
    fantasy_pricing.PRICE_MIN, fantasy_pricing.PRICE_MAX, fantasy_pricing.PRICE_FLOOR, fantasy_pricing.PRICE_K)

# When a round locks if an admin has not set the time: LOCK_LEAD_MINUTES before the first
# match of the round, in the club's own timezone. The Play-Cricket draw gives each match a
# start time, read in generate_rounds and kept on ``fantasy_rounds.first_start`` as the
# club's local wall-clock "HH:MM". Where the draw gives no time for the first day (or the
# round comes from stored games, which hold dates only) the fallback is DEFAULT_LOCK_TIME
# on that day. A club can change the fallback with the season rules ``lock_time`` ("HH:MM")
# and force a timezone with ``lock_timezone`` (an IANA name); an admin sets an exact time
# per round (``lock_manual``) and that always wins.
LOCK_LEAD_MINUTES = 60
DEFAULT_LOCK_TIME = "09:00"
DEFAULT_LOCK_TZ = "Australia/Melbourne"

# A club's timezone from its state. Used when the season rules name none. A club with no
# state on file keeps DEFAULT_LOCK_TZ.
_STATE_TZ = {
    "WA": "Australia/Perth", "SA": "Australia/Adelaide", "NT": "Australia/Darwin",
    "QLD": "Australia/Brisbane", "NSW": "Australia/Sydney", "ACT": "Australia/Sydney",
    "VIC": "Australia/Melbourne", "TAS": "Australia/Hobart",
}
_STATE_NAMES = {
    "WESTERN AUSTRALIA": "WA", "SOUTH AUSTRALIA": "SA", "NORTHERN TERRITORY": "NT",
    "QUEENSLAND": "QLD", "NEW SOUTH WALES": "NSW", "AUSTRALIAN CAPITAL TERRITORY": "ACT",
    "VICTORIA": "VIC", "TASMANIA": "TAS",
}


def lock_timezone_name(rules: dict | None = None, state: str | None = None) -> str:
    """The IANA timezone a club's round times are read in: the season rule
    ``lock_timezone`` if it names a real zone, else the one for the club's state, else
    DEFAULT_LOCK_TZ."""
    rules = rules or {}
    forced = rules.get("lock_timezone")
    if forced:
        try:
            ZoneInfo(str(forced))
            return str(forced)
        except Exception:
            pass
    key = (state or "").strip().upper()
    key = _STATE_NAMES.get(key, key)
    return _STATE_TZ.get(key, DEFAULT_LOCK_TZ)


def parse_first_start(value: str | None) -> time | None:
    """``fantasy_rounds.first_start`` ("HH:MM") as a time, or None when it is unset or
    unreadable."""
    try:
        hh, mm = (int(x) for x in str(value).split(":")[:2])
        return time(hh, mm)
    except (TypeError, ValueError):
        return None


def default_lock_at(first_day: date, rules: dict | None = None, first_start: str | None = None,
                    state: str | None = None) -> datetime:
    """The lock time for a round whose first game day is ``first_day``, as an aware
    datetime: LOCK_LEAD_MINUTES before ``first_start`` (the first match's local
    kick-off, "HH:MM") in the club's timezone, or DEFAULT_LOCK_TIME that day when the
    draw gave no start. A bad rule value falls back rather than failing the round
    refresh."""
    rules = rules or {}
    tz = ZoneInfo(lock_timezone_name(rules, state))
    kick = parse_first_start(first_start)
    if kick is not None:
        start = datetime.combine(first_day, kick, tzinfo=tz)
        # Subtract in UTC, so the hour is a real hour across a daylight-saving change.
        return (start.astimezone(timezone.utc) - timedelta(minutes=LOCK_LEAD_MINUTES)).astimezone(tz)
    try:
        hh, mm = (int(x) for x in str(rules.get("lock_time") or DEFAULT_LOCK_TIME).split(":")[:2])
        at = time(hh, mm)
    except Exception:
        at = time(9, 0)
    return datetime.combine(first_day, at, tzinfo=tz)


async def club_state(session: AsyncSession, org_id) -> str | None:
    """The club's state: its own, else the directory record linked to it."""
    row = (await session.execute(
        text("""
            SELECT COALESCE(NULLIF(TRIM(o.state), ''),
                            (SELECT NULLIF(TRIM(mc.state), '') FROM marketing_clubs mc
                             WHERE mc.existing_org_id = o.id AND mc.state IS NOT NULL LIMIT 1))
            FROM organisations o WHERE o.id = CAST(:org AS UUID)
        """),
        {"org": str(org_id)},
    )).first()
    return row[0] if row else None


# A round an admin has taken back out of settlement. It reads as not scored
# everywhere (public pages, ladders), but the automatic settlers skip it so the
# daily job doesn't put the points straight back; the admin's Settle button does.
ROUND_UNSETTLED = "unsettled"
AUTO_SETTLE_SKIP = ("scored", ROUND_UNSETTLED)


def excluded_grade_keys(fs) -> set[str]:
    """The grades an admin switched off for this season, as name keys (see
    ``_grade_scope``). Kept in the season's rules so no migration is needed."""
    return set((fs.rules or {}).get("excluded_grade_keys") or [])


async def _grade_scope(session: AsyncSession, fs) -> list | None:
    """The grade ids a game may sit in to count, or None for every grade.

    Two things narrow it, and both are by grade NAME KEY rather than by id:

    * ``rules.excluded_grade_keys``: grades an admin switched off for the season.
      Everything else stays on, so a grade that turns up mid-season counts.
    * ``included_grade_ids`` (older, the club's own grade ids): only those count.

    A fixture between two clubs that both sync is one ``games`` row whose
    ``grade_id`` is whichever club's row it was first synced under, so matching on
    our ids alone would drop it the moment the other club had synced it first.
    Each decision is therefore made on the grade's name key and applied to every
    grade row of that key the club's games sit in (``club_grade_rows``).

    The result can be an EMPTY list (every grade switched off): that means nothing
    counts, which is not the same as None."""
    ids = fs.included_grade_ids or None
    excluded = excluded_grade_keys(fs)
    if not ids and not excluded:
        return None
    rows = await club_grade_rows(session, fs.organisation_id)
    allowed = rows
    if ids:
        want = {str(i) for i in ids}
        keep = {c.key for c in rows if str(c.id) in want}
        allowed = [c for c in allowed if c.key in keep]
    if excluded:
        allowed = [c for c in allowed if c.key not in excluded]
    return sorted({str(c.id) for c in allowed})


def _grade_clause(included_grade_ids, alias: str = "g") -> str:
    """Optional ``AND <alias>.grade_id = ANY(:grades)`` when the season restricts
    which grades count. None means every grade; an empty list means none do."""
    return f" AND {alias}.grade_id = ANY(:grades)" if included_grade_ids is not None else ""


# ── Round generation ───────────────────────────────────────────────────────────

async def _discover_grade_guids(org_guid: str, year: int) -> list[str]:
    """Raw CA grade GUIDs the club fields in the season that starts in ``year``,
    straight from Grassroots: the club's season list (one call), then the teams
    of each matching season. Mirrors how ``sync.py`` seeds grades, without
    writing anything. ``sync`` stamps ``seasons.year`` from the season's start
    date, so the same rule picks the season here."""
    seasons = await playhq_client.get_seasons(org_guid)
    season_ids = [
        s["id"] for s in seasons
        if isinstance(s, dict) and s.get("id") and (s.get("startDate") or "")[:4] == str(year)
    ]
    found: list[str] = []
    for sid in season_ids:
        for t in await playhq_client.get_teams(org_guid, sid):
            grade_objs = list((t or {}).get("grades") or [])
            if (t or {}).get("grade"):
                grade_objs.append(t["grade"])
            for gd in grade_objs:
                gid = ((gd or {}).get("id") or "").strip()
                if gid and gid not in found:
                    found.append(gid)
    return found


async def _live_calendar_spans(
    session: AsyncSession, fs, refresh: bool,
) -> tuple[list[tuple[date, date]], int, dict[date, str]]:
    """Spans (first day, last day) of the club's matches in the fantasy season-year, read straight from the
    Play-Cricket (Grassroots) season calendar: every match in each of the
    season's grades that involves the club, whatever its status.

    This is why generating rounds needs no BetterSelect fixture sync and no
    played games: before a ball is bowled the stored ``games`` table is empty
    for the new season and upcoming fixtures are never persisted there.

    A match is a SPAN, not a date: a two-day match carries one ``matchSchedule``
    entry per day (``matchDay`` 1 and 2, a week apart) and the entries are not
    reliably in day order. Reading only the first one split one match across two
    rounds, or put it on day 2 in one grade and day 1 in another. Returns
    ``(spans, grades_checked, starts)``; ``starts`` maps a match day to the earliest start
    ("HH:MM", club-local as the draw gives it) of any club match playing that day. A
    midnight time is a date with no time and is left out. A grade whose fetch fails contributes nothing
    (the client already swallows and logs), so a Play-Cricket blip degrades to
    "fewer dates", never an error. ``refresh`` bypasses the in-process cache so
    an admin pressing the button sees a newly published draw."""
    grades = await _grade_scope(session, fs)
    params = {"org": str(fs.organisation_id), "year": fs.season_year}
    if grades is not None:
        params["grades"] = grades
    rows = (await session.execute(
        text(f"""
            SELECT DISTINCT COALESCE(g.grassroots_id, g.id::text) AS guid
            FROM grades g
            JOIN seasons s ON s.id = g.season_id
            WHERE s.organisation_id = CAST(:org AS UUID) AND s.year = :year
              {"AND g.id = ANY(:grades)" if grades is not None else ""}
        """),
        params,
    )).all()
    guids = [r[0] for r in rows if r[0]]
    if grades is None:
        # Always add the grades Play-Cricket lists for the year to the ones on
        # file, never only when none are. A club can have SOME of its grades
        # synced (Leederville had its women's grade but not its men's), and the
        # rounds then silently covered one program. Discovery is read-only and
        # mirrors how sync seeds grades: the season list, then each season's
        # teams carry the grade ids. Skipped when the admin restricted the
        # season to chosen grades: those are our own ids, so already on file.
        try:
            for g in await _discover_grade_guids(str(fs.organisation_id), fs.season_year):
                if g not in guids:
                    guids.append(g)
        except Exception:
            logger.exception("fantasy: grade discovery failed for season %s", fs.id)
    if not guids:
        return [], 0, {}

    org = await session.get(Organisation, fs.organisation_id)
    batches = await asyncio.gather(
        *[gr.get_grade_matches(g, force=refresh) for g in guids], return_exceptions=True,
    )
    spans: list[tuple[date, date]] = []
    starts: dict[date, str] = {}
    for matches in batches:
        if not isinstance(matches, list):
            continue
        for m in matches:
            teams = m.get("teams") or []
            ours = org is not None and any(team_is_club(org, t) for t in teams)
            if not ours:
                continue
            days: list[date] = []
            for entry in m.get("matchSchedule") or []:
                stamp = ((entry or {}).get("startDateTime") or "").strip()
                try:
                    day = date.fromisoformat(stamp[:10])
                except ValueError:
                    continue   # a bye has no schedule at all
                days.append(day)
                hhmm = stamp[11:16]
                if len(hhmm) == 5 and hhmm[2] == ":" and hhmm != "00:00":
                    if day not in starts or hhmm < starts[day]:
                        starts[day] = hhmm
            if days:
                spans.append((min(days), max(days)))
    return spans, len(guids), starts


def _group_rounds(spans: list[tuple[date, date]],
                  frozen: list[tuple[date, date]] | None = None) -> list[tuple[date, date]]:
    """Turn match spans into fantasy rounds: ``[(first_day, last_day)]`` in order.

    A round is a club weekend (one ISO week). A match that runs across weeks (a
    two-day game, a week apart) bridges them, so the weeks it touches are ONE
    round and its scorecard stays in one round. Weeks are joined transitively.
    The window runs from the earliest to the latest actual match day in the
    round, which also covers a stored game whose ``played_at`` is either day.
    A span longer than ``MAX_MATCH_SPAN_DAYS`` is bad data, so only its end days
    count as single days rather than gluing a stretch of the season together.

    Joining is transitive, so a club whose two day games start on alternate weekends chains every
    week of the season into one group. A group that stretches past ``MAX_ROUND_SPAN_DAYS`` is not a
    round, so ``_split_chain`` cuts it back into one round per club weekend.

    ``frozen`` is the stored window of every round already SCORED. A scored round is never re-dated,
    so a long group that runs through one keeps everything up to that round's end as ONE round (exactly
    what it was scored as) and only what starts after it is cut. Without this the unscored round after
    it would be given dates inside the scored one, and those games would count twice."""
    def monday(d: date) -> date:
        return d - timedelta(days=d.weekday())

    parent: dict[date, date] = {}

    def find(x: date) -> date:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    days_by_root: dict[date, set[date]] = defaultdict(set)
    clean: list[tuple[date, date]] = []
    for a, b in spans:
        if b < a:
            a, b = b, a
        if (b - a).days > MAX_MATCH_SPAN_DAYS:
            clean += [(a, a), (b, b)]
        else:
            clean.append((a, b))
    for a, b in clean:
        w, last = monday(a), monday(b)
        find(w)
        while w < last:
            w += timedelta(days=7)
            parent[find(w)] = find(monday(a))
    spans_by_root: dict[date, list[tuple[date, date]]] = defaultdict(list)
    for a, b in clean:
        days_by_root[find(monday(a))].update((a, b))
        spans_by_root[find(monday(a))].append((a, b))
    rounds: list[tuple[date, date]] = []
    for root, days in days_by_root.items():
        lo, hi = min(days), max(days)
        if (hi - lo).days > MAX_ROUND_SPAN_DAYS:
            over = [f for f in (frozen or []) if f[0] <= hi and lo <= f[1]]
            if over:
                cut = max(f[1] for f in over)
                rounds.append((lo, max(d for d in days if d <= cut) if any(d <= cut for d in days) else lo))
                rest = [sp for sp in spans_by_root[root] if sp[0] > cut]
                if rest:
                    rounds.extend(_split_chain(rest))
            else:
                rounds.extend(_split_chain(spans_by_root[root]))
        else:
            rounds.append((lo, hi))
    rounds.sort()
    return rounds


def _split_chain(spans: list[tuple[date, date]]) -> list[tuple[date, date]]:
    """Cut one over-long chain of bridged weeks into a round per club weekend.

    A match belongs to the week it STARTS in. A round runs from the first day any match starts that
    week to the day before the next round starts (the last one to the chain's last day), so the
    windows tile with no gap: whichever of its two days a game is stored under, its date falls in
    exactly one round. Scoring reads games by their date, so a two day game's figures land in one
    round whichever the scorecard lists first, and each round ends when the next one begins, the
    point ``fantasy_live.round_states`` already treats as the end of a round."""
    def monday(d: date) -> date:
        return d - timedelta(days=d.weekday())

    first_days: dict[date, date] = {}
    for a, _b in spans:
        w = monday(a)
        first_days[w] = min(first_days.get(w, a), a)
    starts = sorted(first_days.values())
    last_day = max(b for _a, b in spans)
    out: list[tuple[date, date]] = []
    for i, start in enumerate(starts):
        end = starts[i + 1] - timedelta(days=1) if i + 1 < len(starts) else last_day
        out.append((start, max(end, start)))
    return out


async def draw_windows(session: AsyncSession, fs, refresh: bool = False, from_start: bool = True):
    """What the club's games and the live Play-Cricket draw say the rounds are, read only:
    ``(windows, game_dates, cal_days, grades_checked, cal_starts)`` where ``windows`` is
    ``[(first_day, last_day)]`` in order (see ``_group_rounds``). Shared by ``generate_rounds`` and
    the realign plan (``services/fantasy_realign``), so the two cannot disagree.

    A match that starts before the season's ``start_date`` rule is left out before grouping, so a
    two day game straddling the start belongs to no round rather than dragging round 1 back over
    it. ``from_start=False`` reads the whole draw (the start date picker lists it)."""
    grades = await _grade_scope(session, fs)
    rows = await session.execute(
        text(f"""
            SELECT g.played_at
            FROM v_effective_games g
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            WHERE {club_game_sql("g", "org")} AND s.year = :year
              AND g.played_at IS NOT NULL{_grade_clause(grades)}
            ORDER BY g.played_at
        """),
        {"org": str(fs.organisation_id), "year": fs.season_year, "grades": grades},
    )
    game_dates = {r[0] for r in rows.all()}
    try:
        cal_spans, grades_checked, cal_starts = await _live_calendar_spans(session, fs, refresh)
    except Exception:
        logger.exception("fantasy: live calendar read failed for season %s", fs.id)
        cal_spans, grades_checked, cal_starts = [], 0, {}
    start = season_start(fs.rules) if from_start else None
    if start is not None:
        game_dates = {d for d in game_dates if d >= start}
        cal_spans = [sp for sp in cal_spans if min(sp) >= start]
        cal_starts = {d: t for d, t in cal_starts.items() if d >= start}
    cal_days = {d for a, b in cal_spans for d in (a, b)}
    frozen = [(r[0], r[1]) for r in (await session.execute(
        text("""SELECT start_date, end_date FROM fantasy_rounds
                WHERE fantasy_season_id = CAST(:fs AS UUID) AND status = 'scored'
                  AND start_date IS NOT NULL AND end_date IS NOT NULL"""),
        {"fs": str(fs.id)})).all()]
    windows = _group_rounds(cal_spans + [(d, d) for d in game_dates], frozen)
    return windows, game_dates, cal_days, grades_checked, cal_starts


async def generate_rounds(session: AsyncSession, fs, refresh: bool = False) -> dict:
    """Group the season-year's matches into rounds (a club weekend = one ISO
    week; a two-day match spanning two weeks is ONE round, see ``_group_rounds``)
    and upsert ``fantasy_rounds``. Idempotent on round_number; never rewrites a
    round already marked ``scored``. Rounds beyond the new count that nobody has
    scored, picked for or drawn against are removed, so a regenerate that merges
    weeks does not leave stale rounds behind.

    Dates come from two places, merged: games already stored (played, synced,
    manual) and the live Play-Cricket calendar for the season's grades (upcoming
    and just-played matches not synced yet). Returns ``{rounds, from_games,
    from_calendar, grades_checked, detail}``; ``detail`` is a plain sentence the
    admin screen shows, and explains a zero."""
    windows, game_dates, cal_days, grades_checked, cal_starts = await draw_windows(session, fs, refresh)
    result = {
        "rounds": len(windows), "from_games": len(game_dates),
        "from_calendar": len(cal_days), "grades_checked": grades_checked,
    }
    start = season_start(fs.rules)
    if not windows:
        if start is not None and (cal_days or game_dates or grades_checked):
            result["detail"] = (
                f"No rounds yet: the draw has no matches on or after the competition's start date "
                f"({start.day} {start.strftime('%b %Y')}). Pick an earlier start, or try again once "
                f"the rest of the draw is out."
            )
        elif grades_checked:
            result["detail"] = (
                f"No rounds yet: Play-Cricket has no matches published for the club in "
                f"the {fs.season_year}/{(fs.season_year + 1) % 100:02d} grades. Try again once the draw is out."
            )
        else:
            result["detail"] = (
                f"No rounds yet: Play-Cricket lists no {fs.season_year}/{(fs.season_year + 1) % 100:02d} "
                f"season or grades for the club, so there is no draw to read. Check the season year "
                f"matches the one the competition runs under."
            )
        return result

    existing = await session.execute(
        text("SELECT round_number, status, start_date, first_start FROM fantasy_rounds WHERE fantasy_season_id = CAST(:fs AS UUID)"),
        {"fs": str(fs.id)},
    )
    existing_rows = existing.mappings().all()
    scored = {r["round_number"] for r in existing_rows if r["status"] == "scored"}
    stored_start = {r["round_number"]: (r["start_date"], r["first_start"]) for r in existing_rows}

    state = await club_state(session, fs.organisation_id)
    for n, (first, last) in enumerate(windows, start=1):
        if n in scored:
            continue  # leave settled rounds untouched
        # Stored games hold dates only, so the first match's kick-off comes from the draw
        # (``cal_starts``). The lock is ``LOCK_LEAD_MINUTES`` before it, or a set time on
        # the round's first day when the draw gave none (``default_lock_at``), unless an
        # admin has set it (``lock_manual``). A time already stored for the same first
        # day is kept when the draw gives none this run, so a Play-Cricket blip does not
        # push the lock back to the fallback.
        first_start = cal_starts.get(first)
        if first_start is None and stored_start.get(n, (None, None))[0] == first:
            first_start = stored_start[n][1]
        await session.execute(
            text("""
                INSERT INTO fantasy_rounds
                    (fantasy_season_id, organisation_id, round_number, name, lock_at, first_start, start_date, end_date, status)
                VALUES (CAST(:fs AS UUID), CAST(:org AS UUID), :n, :name, :lock_at, :first_start, :start, :end, 'upcoming')
                ON CONFLICT (fantasy_season_id, round_number) DO UPDATE
                SET name = EXCLUDED.name,
                    lock_at = CASE WHEN fantasy_rounds.lock_manual THEN fantasy_rounds.lock_at
                                   ELSE EXCLUDED.lock_at END,
                    first_start = EXCLUDED.first_start,
                    start_date = EXCLUDED.start_date, end_date = EXCLUDED.end_date,
                    updated_at = NOW()
            """),
            {
                "fs": str(fs.id), "org": str(fs.organisation_id), "n": n,
                "name": f"Round {n}", "lock_at": default_lock_at(first, fs.rules, first_start, state),
                "first_start": first_start, "start": first, "end": last,
            },
        )
    # Merging weeks can leave fewer rounds than an earlier run made. Drop the
    # surplus only when nothing at all hangs off it (no scores, squad lineups or
    # chips, draws or transfers): those rows record what somebody did.
    await session.execute(
        text("""
            DELETE FROM fantasy_rounds r
            WHERE r.fantasy_season_id = CAST(:fs AS UUID) AND r.round_number > :n
              AND r.status <> 'scored'
              AND NOT EXISTS (SELECT 1 FROM fantasy_player_round_scores x WHERE x.round_id = r.id)
              AND NOT EXISTS (SELECT 1 FROM fantasy_squad_round_scores x WHERE x.round_id = r.id)
              AND NOT EXISTS (SELECT 1 FROM fantasy_transactions x WHERE x.round_id = r.id)
              AND NOT EXISTS (SELECT 1 FROM fantasy_queued_transfers x WHERE x.after_round_id = r.id)
              AND NOT EXISTS (SELECT 1 FROM fantasy_h2h_fixtures x WHERE x.round_id = r.id)
        """),
        {"fs": str(fs.id), "n": len(windows)},
    )
    result["detail"] = f"Generated {len(windows)} round{'' if len(windows) == 1 else 's'} from the {fs.season_year}/{(fs.season_year + 1) % 100:02d} draw."
    if start is not None:
        result["detail"] += f" Round 1 is the first weekend on or after {start.day} {start.strftime('%b %Y')}."
    return result


# ── Pool build (role + price) ──────────────────────────────────────────────────

async def build_pool(session: AsyncSession, fs, reset: bool | None = None) -> int:
    """Classify and price every eligible player and upsert ``fantasy_pool_players``.

    Eligible = an active player who has turned out in the recent window (this
    season-year or the prior ``PRICE_WINDOW_YEARS - 1``). The recent window
    matters: a fantasy season is usually set up BEFORE the games begin, so a
    current-year-only gate would leave the pool empty pre-season; seeding from
    the last couple of seasons gives the squad you'd expect, and a rebuild once
    the season is underway naturally picks up anyone new. An admin role override
    (role_source = 'admin') is preserved on rebuild; once the season is live the
    live price (``base_price`` and everything the rounds moved off it) is kept,
    but while the season is still in setup both reset to the new baseline, so
    changing the pricing window updates the visible prices. ``reset`` overrides
    that default: the admin's explicit "recalculate prices" passes ``reset=True``
    so a window change moves prices even mid-season (the rounds scored so far are
    then replayed on the new baseline) and hands a hand-typed price back to auto.
    Returns the pool size."""
    window = max(1, int((fs.rules or {}).get("price_window_years", PRICE_WINDOW_YEARS)))
    recent_from = fs.season_year - (window - 1)
    reset_price = (fs.status in ("setup", "open")) if reset is None else bool(reset)
    rows = await session.execute(
        text("""
            SELECT p.id AS player_id, p.player_role, p.skill_positions,
                   COALESCE(SUM(pss.batting_innings), 0) AS bat_inns,
                   COALESCE(SUM(pss.bowling_innings), 0) AS bowl_inns,
                   COALESCE(SUM(pss.wickets), 0) AS wickets,
                   COALESCE(SUM(pss.catches_wk), 0) + COALESCE(SUM(pss.stumpings), 0) AS keeper_dis,
                   -- recent (form) window for pricing
                   COALESCE(SUM(pss.matches) FILTER (WHERE s.year >= :rfrom), 0) AS r_matches,
                   COALESCE(SUM(pss.runs) FILTER (WHERE s.year >= :rfrom), 0) AS r_runs,
                   COALESCE(SUM(pss.fours) FILTER (WHERE s.year >= :rfrom), 0) AS r_fours,
                   COALESCE(SUM(pss.sixes) FILTER (WHERE s.year >= :rfrom), 0) AS r_sixes,
                   COALESCE(SUM(pss.fifties) FILTER (WHERE s.year >= :rfrom), 0) AS r_fifties,
                   COALESCE(SUM(pss.hundreds) FILTER (WHERE s.year >= :rfrom), 0) AS r_hundreds,
                   COALESCE(SUM(pss.wickets) FILTER (WHERE s.year >= :rfrom), 0) AS r_wickets,
                   COALESCE(SUM(pss.maidens) FILTER (WHERE s.year >= :rfrom), 0) AS r_maidens,
                   COALESCE(SUM(pss.five_wicket_innings) FILTER (WHERE s.year >= :rfrom), 0) AS r_fivefor,
                   COALESCE(SUM(pss.catches) FILTER (WHERE s.year >= :rfrom), 0) AS r_catches,
                   COALESCE(SUM(pss.catches_wk) FILTER (WHERE s.year >= :rfrom), 0) AS r_catches_wk,
                   COALESCE(SUM(pss.stumpings) FILTER (WHERE s.year >= :rfrom), 0) AS r_stumpings,
                   COALESCE(SUM(pss.run_outs) FILTER (WHERE s.year >= :rfrom), 0) AS r_run_outs
            FROM players p
            JOIN v_effective_player_season_stats pss ON pss.player_id = p.id
            JOIN seasons s ON s.id = pss.season_id AND s.organisation_id = CAST(:org AS UUID)
            WHERE p.organisation_id = CAST(:org AS UUID)
              AND p.status = 'active' AND COALESCE(p.is_player, true)
            GROUP BY p.id, p.player_role, p.skill_positions
            HAVING BOOL_OR(s.year >= :rfrom)
        """),
        {"org": str(fs.organisation_id), "year": fs.season_year, "rfrom": recent_from},
    )

    count = 0
    for r in rows.mappings():
        role, source = classify_role(
            player_role=r["player_role"], skill_positions=r["skill_positions"],
            bat_innings=int(r["bat_inns"]), wickets=int(r["wickets"]),
            bowl_innings=int(r["bowl_inns"]), keeper_dismissals=int(r["keeper_dis"]),
        )
        price = _baseline_price(r, role)
        await session.execute(
            text("""
                INSERT INTO fantasy_pool_players
                    (fantasy_season_id, organisation_id, player_id, role, role_source,
                     base_price, current_price)
                VALUES (CAST(:fs AS UUID), CAST(:org AS UUID), CAST(:pid AS UUID), :role, :source,
                        :price, :price)
                ON CONFLICT (fantasy_season_id, player_id) DO UPDATE SET
                    base_price = CASE WHEN :reset THEN EXCLUDED.base_price
                                ELSE fantasy_pool_players.base_price END,
                    current_price = CASE WHEN :reset THEN EXCLUDED.base_price
                                ELSE fantasy_pool_players.current_price END,
                    price_locked = CASE WHEN :reset THEN false
                                ELSE fantasy_pool_players.price_locked END,
                    role = CASE WHEN fantasy_pool_players.role_source = 'admin'
                                THEN fantasy_pool_players.role ELSE EXCLUDED.role END,
                    role_source = CASE WHEN fantasy_pool_players.role_source = 'admin'
                                THEN 'admin' ELSE EXCLUDED.role_source END,
                    updated_at = NOW()
            """),
            {
                "fs": str(fs.id), "org": str(fs.organisation_id), "pid": str(r["player_id"]),
                "role": role, "source": source, "price": price, "reset": reset_price,
            },
        )
        count += 1
    if reset_price:
        # The rounds already scored move the new baseline the same way they moved
        # the old one (a no-op while none are scored).
        await fantasy_pricing.recompute_prices(session, fs)
    return count


def _baseline_price(r, role: str) -> float:
    """Map a player's recent record to a starting price. Approximate fantasy
    points per game from season aggregates (per-innings milestones aren't in the
    aggregates, so fifties/hundreds/five-fors stand in), role-weighted, then
    scaled into the price band."""
    s = DEFAULT_SCORING
    m = float(s["off_role_multiplier"])
    bat_mult, bowl_mult, keep_mult = (
        (m, 1.0, 1.0) if role == "bowler" else
        (m, 1.0, m) if role == "keeper" else
        (1.0, 1.0, 1.0) if role == "allrounder" else
        (1.0, m, 1.0)
    )
    bat = (r["r_runs"] * s["run"] + r["r_fours"] * s["four"] + r["r_sixes"] * s["six"]
           + r["r_fifties"] * s["fifty"] + r["r_hundreds"] * s["hundred"])
    bowl = r["r_wickets"] * s["wicket"] + r["r_maidens"] * s["maiden"] + r["r_fivefor"] * s["five_wickets"]
    keep = r["r_catches_wk"] * s["catch"] + r["r_stumpings"] * s["stumping"]
    field = (r["r_catches"] - r["r_catches_wk"]) * s["catch"] + r["r_run_outs"] * s["run_out"]
    matches = max(int(r["r_matches"]), 1)
    weighted = bat * bat_mult + bowl * bowl_mult + keep * keep_mult + field + matches * s["appearance"]
    ppg = weighted / matches
    return round(min(max(PRICE_FLOOR + ppg * PRICE_K, PRICE_MIN), PRICE_MAX), 1)


async def classify_and_price_one(session: AsyncSession, fs, player_id) -> tuple[str, float]:
    """Role + baseline price for a single player, used when an admin adds a
    returning player to the pool by hand. Falls back to a batter at the floor
    price when there's no usable history."""
    window = max(1, int((fs.rules or {}).get("price_window_years", PRICE_WINDOW_YEARS)))
    recent_from = fs.season_year - (window - 1)
    row = (await session.execute(
        text("""
            SELECT p.player_role, p.skill_positions,
                   COALESCE(SUM(pss.batting_innings), 0) AS bat_inns,
                   COALESCE(SUM(pss.bowling_innings), 0) AS bowl_inns,
                   COALESCE(SUM(pss.wickets), 0) AS wickets,
                   COALESCE(SUM(pss.catches_wk), 0) + COALESCE(SUM(pss.stumpings), 0) AS keeper_dis,
                   COALESCE(SUM(pss.matches) FILTER (WHERE s.year >= :rfrom), 0) AS r_matches,
                   COALESCE(SUM(pss.runs) FILTER (WHERE s.year >= :rfrom), 0) AS r_runs,
                   COALESCE(SUM(pss.fours) FILTER (WHERE s.year >= :rfrom), 0) AS r_fours,
                   COALESCE(SUM(pss.sixes) FILTER (WHERE s.year >= :rfrom), 0) AS r_sixes,
                   COALESCE(SUM(pss.fifties) FILTER (WHERE s.year >= :rfrom), 0) AS r_fifties,
                   COALESCE(SUM(pss.hundreds) FILTER (WHERE s.year >= :rfrom), 0) AS r_hundreds,
                   COALESCE(SUM(pss.wickets) FILTER (WHERE s.year >= :rfrom), 0) AS r_wickets,
                   COALESCE(SUM(pss.maidens) FILTER (WHERE s.year >= :rfrom), 0) AS r_maidens,
                   COALESCE(SUM(pss.five_wicket_innings) FILTER (WHERE s.year >= :rfrom), 0) AS r_fivefor,
                   COALESCE(SUM(pss.catches) FILTER (WHERE s.year >= :rfrom), 0) AS r_catches,
                   COALESCE(SUM(pss.catches_wk) FILTER (WHERE s.year >= :rfrom), 0) AS r_catches_wk,
                   COALESCE(SUM(pss.stumpings) FILTER (WHERE s.year >= :rfrom), 0) AS r_stumpings,
                   COALESCE(SUM(pss.run_outs) FILTER (WHERE s.year >= :rfrom), 0) AS r_run_outs
            FROM players p
            LEFT JOIN v_effective_player_season_stats pss ON pss.player_id = p.id
            LEFT JOIN seasons s ON s.id = pss.season_id AND s.organisation_id = CAST(:org AS UUID)
            WHERE p.id = CAST(:pid AS UUID)
            GROUP BY p.id, p.player_role, p.skill_positions
        """),
        {"org": str(fs.organisation_id), "pid": str(player_id), "rfrom": recent_from},
    )).mappings().first()
    if not row:
        return "batter", PRICE_MIN
    role, _src = classify_role(
        player_role=row["player_role"], skill_positions=row["skill_positions"],
        bat_innings=int(row["bat_inns"]), wickets=int(row["wickets"]),
        bowl_innings=int(row["bowl_inns"]), keeper_dismissals=int(row["keeper_dis"]),
    )
    return role, _baseline_price(row, role)


# ── Round settlement (player points) ───────────────────────────────────────────

async def _round_player_scores(session: AsyncSession, fs, rnd) -> dict[str, dict]:
    """Read-only: compute each player's fantasy points for a round's window from
    the scorecards, with no writes. Returns ``{player_id: {base, total,
    breakdown, games}}``. Shared by round settlement (which then persists) and the
    live preview (which doesn't), so the two can never disagree."""
    grades = await _grade_scope(session, fs)
    base = {"org": str(fs.organisation_id), "year": fs.season_year,
            "start": rnd.start_date, "end": rnd.end_date, "grades": grades}

    # A game is the club's when it is its own fixture or it is one of the two
    # sides; never decided by who owns the season row it happens to hang off.
    games = await session.execute(
        text(f"""
            SELECT g.id
            FROM v_effective_games g
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            WHERE {club_game_sql("g", "org")} AND s.year = :year
              AND g.played_at::date BETWEEN :start AND :end{_grade_clause(grades)}
        """),
        base,
    )
    game_ids = [row[0] for row in games.all()]
    if not game_ids:
        return {}
    # A shared fixture carries BOTH clubs' rows, so only our own players count.
    gp = {"gids": game_ids, "org": str(fs.organisation_id)}

    batting = await session.execute(
        text("""
            SELECT bi.player_id, bi.game_id, bi.runs,
                   COALESCE(bi.fours, 0) AS fours, COALESCE(bi.sixes, 0) AS sixes,
                   (bi.did_not_bat IS NOT TRUE AND NOT bi.not_out AND bi.dismissal_type IS NOT NULL) AS out
            FROM v_effective_batting_innings bi
            JOIN players pl ON pl.id = bi.player_id AND pl.organisation_id = CAST(:org AS UUID)
            WHERE bi.game_id = ANY(:gids) AND bi.did_not_bat IS NOT TRUE
        """), gp,
    )
    bowling = await session.execute(
        text("""
            SELECT bs.player_id, bs.game_id, bs.wickets, COALESCE(bs.maidens, 0) AS maidens
            FROM v_effective_bowling_spells bs
            JOIN players pl ON pl.id = bs.player_id AND pl.organisation_id = CAST(:org AS UUID)
            WHERE bs.game_id = ANY(:gids)
        """), gp,
    )
    fielding = await session.execute(
        text("""
            SELECT fs.player_id, fs.game_id,
                   COALESCE(fs.catches, 0) AS catches, COALESCE(fs.catches_wk, 0) AS catches_wk,
                   COALESCE(fs.run_outs, 0) AS run_outs, COALESCE(fs.stumpings, 0) AS stumpings
            FROM v_effective_fielding_stats fs
            JOIN players pl ON pl.id = fs.player_id AND pl.organisation_id = CAST(:org AS UUID)
            WHERE fs.game_id = ANY(:gids)
        """), gp,
    )
    # The +4 for taking the field. A 12th man named on the sheet and nowhere on the card, and a late
    # withdrawal, carry ``is_reserve`` (services/reserve_players.py): they did not play, so the sheet
    # alone gives them nothing. One with a row of their own (a substitute who took a catch) still gets
    # a cell from the batting, bowling or fielding read above. NULL (not judged) reads as played.
    appearances = await session.execute(
        text("""SELECT ga.player_id, ga.game_id FROM game_appearances ga
                JOIN players pl ON pl.id = ga.player_id AND pl.organisation_id = CAST(:org AS UUID)
                WHERE ga.game_id = ANY(:gids) AND ga.is_reserve IS NOT TRUE"""), gp,
    )
    roles = await session.execute(
        text("SELECT player_id, role FROM fantasy_pool_players WHERE fantasy_season_id = CAST(:fs AS UUID)"),
        {"fs": str(fs.id)},
    )
    role_by_player = {str(r["player_id"]): r["role"] for r in roles.mappings()}

    # Assemble per (player, game): batting innings list, bowling list, fielding, played.
    games_by_player: dict[str, dict] = defaultdict(dict)

    def _cell(pid: str, gid) -> dict:
        g = games_by_player[pid].setdefault(gid, {
            "batting": [], "bowling": [], "catches_wk": 0, "stumpings": 0,
            "catches_nonwk": 0, "run_outs": 0, "played": True,
        })
        return g

    for b in batting.mappings():
        _cell(str(b["player_id"]), b["game_id"])["batting"].append(
            {"runs": b["runs"] or 0, "fours": b["fours"], "sixes": b["sixes"], "out": bool(b["out"])}
        )
    for w in bowling.mappings():
        _cell(str(w["player_id"]), w["game_id"])["bowling"].append(
            {"wickets": w["wickets"] or 0, "maidens": w["maidens"]}
        )
    for f in fielding.mappings():
        # One row per innings the player fielded in (a two-day game gives two), so
        # these add up; assigning kept only the last innings.
        c = _cell(str(f["player_id"]), f["game_id"])
        c["catches_wk"] += f["catches_wk"] or 0
        c["stumpings"] += f["stumpings"] or 0
        c["catches_nonwk"] += max((f["catches"] or 0) - (f["catches_wk"] or 0), 0)
        c["run_outs"] += f["run_outs"] or 0
    for a in appearances.mappings():
        _cell(str(a["player_id"]), a["game_id"])  # ensures the appearance point

    out: dict[str, dict] = {}
    for pid, by_game in games_by_player.items():
        role = role_by_player.get(pid, "batter")
        base_pts, total_pts, breakdown = score_player_round(list(by_game.values()), role, fs.scoring or DEFAULT_SCORING)
        out[pid] = {"base": base_pts, "total": total_pts, "breakdown": breakdown, "games": len(by_game)}
    return out


async def _write_player_scores(session: AsyncSession, fs, rnd, by_player: dict[str, dict]) -> int:
    """Upsert each player's round score. Idempotent on (round, player). A score an
    admin typed in by hand (``breakdown.manual``) is theirs and is left as it is."""
    scored = 0
    for pid, sc in by_player.items():
        await session.execute(
            text("""
                INSERT INTO fantasy_player_round_scores
                    (fantasy_season_id, round_id, player_id, base_points, total_points, breakdown, games_counted, computed_at)
                VALUES (CAST(:fs AS UUID), CAST(:rid AS UUID), CAST(:pid AS UUID), :base, :total, CAST(:bd AS JSONB), :games, NOW())
                ON CONFLICT (round_id, player_id) DO UPDATE SET
                    base_points = EXCLUDED.base_points, total_points = EXCLUDED.total_points,
                    breakdown = EXCLUDED.breakdown, games_counted = EXCLUDED.games_counted,
                    computed_at = NOW()
                WHERE fantasy_player_round_scores.breakdown->>'manual' IS NULL
            """),
            {
                "fs": str(fs.id), "rid": str(rnd.id), "pid": pid,
                "base": sc["base"], "total": sc["total"],
                "bd": json.dumps(sc["breakdown"]), "games": sc["games"],
            },
        )
        scored += 1
    return scored


async def refresh_live_round(session: AsyncSession, fs, rnd) -> int:
    """Provisional scoring for a round that has started but isn't over, so points
    show on the ladder and the player list while a long round is still running
    (a two-week round otherwise shows nothing until the end).

    Writes the same player, squad and ladder rows settlement does, from the games
    in the window so far, but leaves the round unscored, grants no free transfer
    and fills no head-to-head result; settlement later recomputes it all and does
    those. A no-op unless the round has started and is not scored. Returns the
    number of players with points."""
    if rnd.status == "scored" or not rnd.start_date or rnd.start_date > date.today():
        return 0
    by_player = await _round_player_scores(session, fs, rnd)
    # Provisional rows are ours to replace, so a corrected scorecard that no
    # longer scores a player drops them rather than leaving a stale figure.
    await session.execute(
        text("""DELETE FROM fantasy_player_round_scores
                WHERE round_id = CAST(:rid AS UUID) AND player_id <> ALL(CAST(:pids AS UUID[]))
                  AND breakdown->>'manual' IS NULL"""),
        {"rid": str(rnd.id), "pids": list(by_player)},
    )
    n = await _write_player_scores(session, fs, rnd, by_player)
    await _refresh_pool_totals(session, fs, rnd)
    await fantasy_squad.score_squads_for_round(session, fs, rnd, rollover=False)
    return n


async def settle_round(session: AsyncSession, fs, rnd, live_picks: bool = False) -> int:
    """Compute each player's fantasy points for a round from the scorecards of the
    games in the round window, and upsert ``fantasy_player_round_scores``.
    Idempotent on (round, player). Marks the round ``scored`` and refreshes the
    pool's season totals. Returns the number of players scored.

    Settling a round that is already scored (a late scorecard, a corrected one, a
    scoring change) scores each squad with the lineup it was settled with, so a
    transfer made since does not rewrite the round. ``live_picks=True`` is for an
    admin edit of the picks themselves, which is meant to change history."""
    by_player = await _round_player_scores(session, fs, rnd)
    has_manual = bool((await session.execute(
        text("SELECT 1 FROM fantasy_player_round_scores WHERE round_id = CAST(:rid AS UUID) "
             "AND breakdown->>'manual' IS NOT NULL LIMIT 1"), {"rid": str(rnd.id)},
    )).scalar())
    if not by_player and not has_manual and rnd.status != "scored":
        await _mark_scored(session, rnd, 0)
        await fantasy_pricing.recompute_prices(session, fs)
        await fantasy_queue.apply_pending(session, fs)
        return 0
    # Settling a round that is already scored (to pick up a corrected scorecard or
    # an admin edit) must not bank another free transfer; only the first does.
    first_settle = rnd.status != "scored"
    from_snapshot = (not first_settle) and not live_picks

    # A figure the data no longer gives (a grade switched off, a scorecard corrected)
    # must not linger: only what was typed in by hand is kept regardless.
    await session.execute(
        text("""DELETE FROM fantasy_player_round_scores
                WHERE round_id = CAST(:rid AS UUID) AND player_id <> ALL(CAST(:pids AS UUID[]))
                  AND breakdown->>'manual' IS NULL"""),
        {"rid": str(rnd.id), "pids": list(by_player)},
    )
    scored = await _write_player_scores(session, fs, rnd, by_player)

    await _refresh_pool_totals(session, fs, rnd)
    # Roll the per-player points up into each squad's best-11 round score + ladder.
    await fantasy_squad.score_squads_for_round(session, fs, rnd, rollover=first_settle, from_snapshot=from_snapshot)
    # Fill any head-to-head draft fixtures for this round.
    await fantasy_draft.settle_h2h(session, fs, rnd)
    # The season is live once the first round settles — squad changes now go
    # through transfers, not a full rebuild.
    if fs.status in ("setup", "open"):
        await session.execute(
            text("UPDATE fantasy_seasons SET status = 'active', updated_at = NOW() WHERE id = CAST(:fs AS UUID)"),
            {"fs": str(fs.id)},
        )
        fs.status = "active"
    await _mark_scored(session, rnd, scored)
    # Prices move once the round is scored (and are replayed, not added to, when a
    # scored round is settled again).
    await fantasy_pricing.recompute_prices(session, fs)
    # Transfers managers queued while this round was locked happen now, at the prices
    # just set. The round above was scored with the XI that was locked.
    await fantasy_queue.apply_pending(session, fs)
    return scored


async def set_manual_score(session: AsyncSession, fs, rnd, player_id, points: float, note: str | None, by) -> None:
    """Type in a player's fantasy points for a round, for someone whose games are
    not in the data (a new player, an unsynced match). Settlement and the live
    refresh leave it alone; ``clear_manual_score`` hands the round back to the
    scorecards. ``points`` is the final figure, after any role multiplier."""
    await session.execute(
        text("""
            INSERT INTO fantasy_player_round_scores
                (fantasy_season_id, round_id, player_id, base_points, total_points, breakdown, games_counted, computed_at)
            VALUES (CAST(:fs AS UUID), CAST(:rid AS UUID), CAST(:pid AS UUID), :pts, :pts,
                    CAST(:bd AS JSONB), 1, NOW())
            ON CONFLICT (round_id, player_id) DO UPDATE SET
                base_points = EXCLUDED.base_points, total_points = EXCLUDED.total_points,
                breakdown = EXCLUDED.breakdown, games_counted = EXCLUDED.games_counted,
                computed_at = NOW()
        """),
        {"fs": str(fs.id), "rid": str(rnd.id), "pid": str(player_id), "pts": round(float(points), 2),
         "bd": json.dumps({"manual": True, "note": note or None, "by": str(by) if by else None,
                           "at": datetime.utcnow().isoformat()})},
    )


async def clear_manual_score(session: AsyncSession, rnd, player_id) -> bool:
    """Remove a hand-typed score. Returns whether there was one. The next settle
    of the round computes the player from the scorecards again."""
    res = await session.execute(
        text("DELETE FROM fantasy_player_round_scores WHERE round_id = CAST(:rid AS UUID) "
             "AND player_id = CAST(:pid AS UUID) AND breakdown->>'manual' IS NOT NULL"),
        {"rid": str(rnd.id), "pid": str(player_id)},
    )
    return bool(res.rowcount)


async def rescore_round(session: AsyncSession, fs, rnd, live_picks: bool = False) -> str:
    """Bring one round's points in line with the data and picks as they now stand.
    A scored round is settled again (no second free transfer); a round still being
    played gets its provisional points; anything else is left for its own settle.
    Returns what was done."""
    if rnd.status == "scored":
        await settle_round(session, fs, rnd, live_picks=live_picks)
        return "settled"
    if rnd.status != ROUND_UNSETTLED and rnd.start_date and rnd.start_date <= date.today():
        await refresh_live_round(session, fs, rnd)
        return "refreshed"
    return "skipped"


async def rescore_from_round(session: AsyncSession, fs, from_round: int = 1, live_picks: bool = False) -> dict:
    """``rescore_round`` for every round from ``from_round`` on, in order.
    ``live_picks`` is for edits to the picks themselves (see ``settle_round``)."""
    rows = (await session.execute(
        text("SELECT id FROM fantasy_rounds WHERE fantasy_season_id = CAST(:fs AS UUID) "
             "AND round_number >= :n ORDER BY round_number"),
        {"fs": str(fs.id), "n": int(from_round)},
    )).scalars().all()
    done = {"settled": 0, "refreshed": 0, "skipped": 0}
    from app.models.db import FantasyRound
    for rid in rows:
        rnd = await session.get(FantasyRound, rid)
        done[await rescore_round(session, fs, rnd, live_picks=live_picks)] += 1
    return done


async def round_drift(session: AsyncSession, fs, rnd) -> list[dict]:
    """Players whose stored points for a scored round no longer match the scorecards.

    A round is settled once its window has ended, but scorers finish and correct
    scorecards afterwards and a sync can land a game late, so a player who played
    can be sitting on 0 (or a stale figure) in a round that is already scored.
    Read only. A hand-typed score is never reported: it is the club's own."""
    now = await _round_player_scores(session, fs, rnd)
    stored = {str(r["player_id"]): float(r["total_points"]) for r in (await session.execute(
        text("""SELECT player_id, total_points FROM fantasy_player_round_scores
                WHERE round_id = CAST(:rid AS UUID) AND breakdown->>'manual' IS NULL"""),
        {"rid": str(rnd.id)})).mappings().all()}
    manual = {str(r[0]) for r in (await session.execute(
        text("""SELECT player_id FROM fantasy_player_round_scores
                WHERE round_id = CAST(:rid AS UUID) AND breakdown->>'manual' IS NOT NULL"""),
        {"rid": str(rnd.id)})).all()}
    out = []
    for pid in sorted(set(now) | set(stored)):
        if pid in manual:
            continue
        a, b = stored.get(pid, 0.0), float(now[pid]["total"]) if pid in now else 0.0
        if abs(a - b) > 1e-6:
            out.append({"player_id": pid, "stored": a, "now": b})
    if out:
        names = {str(r[0]): r[1] for r in (await session.execute(
            text("SELECT id, name FROM players WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": [d["player_id"] for d in out]})).all()}
        for d in out:
            d["name"] = names.get(d["player_id"], "?")
    return out


RECENT_ROUND_DAYS = 14


async def refresh_recent_rounds(session: AsyncSession, fs, days: int = RECENT_ROUND_DAYS) -> int:
    """Settle again any round scored within the last ``days`` days whose points no
    longer match the scorecards (a late or corrected scorecard). Squads keep the
    lineup they were settled with, and no free transfer is banked. Returns how many
    rounds were refreshed."""
    cutoff = date.today() - timedelta(days=days)
    rows = (await session.execute(
        text("SELECT id FROM fantasy_rounds WHERE fantasy_season_id = CAST(:fs AS UUID) "
             "AND status = 'scored' AND end_date >= :c ORDER BY round_number"),
        {"fs": str(fs.id), "c": cutoff},
    )).scalars().all()
    from app.models.db import FantasyRound
    n = 0
    for rid in rows:
        rnd = await session.get(FantasyRound, rid)
        if await round_drift(session, fs, rnd):
            await settle_round(session, fs, rnd)
            n += 1
    return n


async def unsettle_round(session: AsyncSession, fs, rnd) -> int:
    """Undo ``settle_round`` for a round that was settled by mistake. Returns the
    number of player scores removed (0 when the round wasn't scored).

    Only what settlement wrote is touched: a score an admin typed in by hand stays.
    Each squad's round row also carries
    what its manager did before the round locked (chip played, transfers made,
    points hit), so a row with any of that is kept and just has its scoring
    cleared, and a row with none of it is removed. The round goes to
    ``unsettled``, which the automatic settlers skip, until it is settled again.
    A round still inside its window goes back to ``upcoming`` instead, so it
    carries on as an in-progress round (provisional points, settled when it ends)."""
    if rnd.status != "scored":
        return 0
    p = {"rid": str(rnd.id), "fs": str(fs.id)}

    removed = (await session.execute(
        text("DELETE FROM fantasy_player_round_scores WHERE round_id = CAST(:rid AS UUID) "
             "AND breakdown->>'manual' IS NULL"), p,
    )).rowcount or 0
    await session.execute(
        text("""DELETE FROM fantasy_squad_round_scores
                WHERE round_id = CAST(:rid AS UUID)
                  AND chip_used IS NULL AND transfers_made = 0 AND transfer_hit = 0"""), p,
    )
    await session.execute(
        text("""UPDATE fantasy_squad_round_scores
                SET points = 0, raw_points = 0, captain_player_id = NULL,
                    dropped_player_id = NULL, lineup = '[]'::jsonb
                WHERE round_id = CAST(:rid AS UUID)"""), p,
    )
    await session.execute(
        text("""UPDATE fantasy_h2h_fixtures
                SET home_points = NULL, away_points = NULL, result = NULL
                WHERE round_id = CAST(:rid AS UUID)"""), p,
    )
    in_progress = bool(rnd.end_date and rnd.end_date >= date.today())
    new_status = "upcoming" if in_progress else ROUND_UNSETTLED
    await session.execute(
        text("""UPDATE fantasy_rounds SET status = :st, scored_at = NULL, updated_at = NOW()
                WHERE id = CAST(:rid AS UUID)"""),
        {**p, "st": new_status},
    )
    rnd.status, rnd.scored_at = new_status, None
    # Transfers carried out when this round was scored go back to waiting, so it is
    # scored again with the XI it had (a transfer that cannot safely be put back stays).
    await fantasy_queue.revert_applied(session, fs, rnd)

    # Totals follow the rows that are left. Last-round points show the latest
    # round that is still scored.
    await session.execute(
        text("""
            UPDATE fantasy_pool_players pp SET
                total_points = COALESCE((
                    SELECT SUM(prs.total_points) FROM fantasy_player_round_scores prs
                    WHERE prs.fantasy_season_id = CAST(:fs AS UUID) AND prs.player_id = pp.player_id
                ), 0),
                last_round_points = COALESCE((
                    SELECT prs.total_points FROM fantasy_player_round_scores prs
                    WHERE prs.player_id = pp.player_id AND prs.round_id = (
                        SELECT r.id FROM fantasy_rounds r
                        WHERE r.fantasy_season_id = CAST(:fs AS UUID) AND r.status = 'scored'
                        ORDER BY r.round_number DESC LIMIT 1)
                ), 0),
                updated_at = NOW()
            WHERE pp.fantasy_season_id = CAST(:fs AS UUID)
        """), p,
    )
    await fantasy_squad.recompute_squad_totals(session, fs)
    # The round no longer counts, so the prices it moved are replayed without it.
    await fantasy_pricing.recompute_prices(session, fs)

    # Take back the free transfer settlement banked. A squad with a wildcard or
    # free hit armed (a huge bank) is left alone.
    per = int((fs.rules or DEFAULT_RULES).get("free_transfers_per_round", 1))
    await session.execute(
        text("""UPDATE fantasy_squads SET free_transfers = GREATEST(free_transfers - :per, 0)
                WHERE fantasy_season_id = CAST(:fs AS UUID) AND free_transfers < 100"""),
        {"per": per, "fs": p["fs"]},
    )
    if in_progress:
        await refresh_live_round(session, fs, rnd)
    return removed


async def _refresh_pool_totals(session: AsyncSession, fs, rnd) -> None:
    """Recompute each pool player's season total and this-round points from the
    per-round scores (so re-settling a corrected round self-heals the totals). A
    player left with no score rows at all goes back to 0."""
    await session.execute(
        text("""
            UPDATE fantasy_pool_players pp SET
                total_points = COALESCE((
                    SELECT SUM(prs.total_points) FROM fantasy_player_round_scores prs
                    WHERE prs.fantasy_season_id = CAST(:fs AS UUID) AND prs.player_id = pp.player_id), 0),
                last_round_points = COALESCE((
                    SELECT prs.total_points FROM fantasy_player_round_scores prs
                    WHERE prs.round_id = CAST(:rid AS UUID) AND prs.player_id = pp.player_id), 0),
                updated_at = NOW()
            WHERE pp.fantasy_season_id = CAST(:fs AS UUID)
        """),
        {"fs": str(fs.id), "rid": str(rnd.id)},
    )


async def _mark_scored(session: AsyncSession, rnd, _count: int) -> None:
    await session.execute(
        text("UPDATE fantasy_rounds SET status = 'scored', scored_at = NOW(), updated_at = NOW() WHERE id = CAST(:rid AS UUID)"),
        {"rid": str(rnd.id)},
    )
    rnd.status = "scored"   # keep the loaded row in step, so a second settle in this session isn't "first"
