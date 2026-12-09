"""Ask BetterIQ → StatLab: turn a stats question into a filtered StatLab report.

Ask IQ's `statlab_report` tool lands here. The model picks a StatLab table (or a
derived report), what to sort by and which filters apply; this module checks
every piece against StatLab's own registries (`statlab.TARGETS`,
`statlab.DERIVED_QUERIES`, the club's real seasons, grades and players), drops
what the chosen table cannot read (the same rules as `TARGET_GUIDE` in
`StatLab.jsx`), runs the report for a short preview so the answer can name the
top rows, and builds the `/{club}/statlab?...&run=1` link the Ask page shows as
"Send to StatLab".

The link is the StatLab page's own URL format (`encodeQueryToParams` in
`StatLab.jsx`): `target`, `sort`, `dir`, `ft` (filter tree JSON) and `c_<key>`
context params, plus `derived`, `run` and `title`, which the page reads once on
arrival. Nothing here is stored.

The preview runs through `statlab.run_query` / `run_derived` with the scope
built by `grade_scope.resolve_scope`, the same path as the StatLab routes, so the
figures IQ quotes are the figures the page shows. Ask IQ is a signed-in,
MANAGE_IQ route, so a club's public junior hiding does not apply (its admins see
the club whole, `routers.auth.public_junior_hiding`).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import grade_scope
from app.services import statlab as svc
from app.services.grade_labels import GRADE_CATEGORIES, MATCH_FORMATS
from app.services.llm_text import strip_em_dashes
from app.services import spell_check

logger = logging.getLogger(__name__)

PREVIEW_ROWS = 5
PREVIEW_TIMEOUT_SEC = 45
MAX_FILTERS = 6

TARGET_LABELS = {
    "player_career": "Player career (one row per player, whole career)",
    "player_season": "Player season (one row per player per season: best single seasons)",
    "player_grade": "Player by grade (one row per player per grade)",
    "family_career": "Family career (one row per family)",
    "family_season": "Family by season",
    "family_grade": "Family by grade",
    "innings_list": "Innings list (every batting innings: best single innings)",
    "spell_list": "Bowling spells (every bowling spell: best single spell in a game)",
    "match_list": "Match list (one row per club match, both sides' totals)",
    "team_innings_list": "Team innings (every team innings, ours and the opposition's)",
    "partnership_list": "Partnerships (one row per stand)",
}

# Which context each table can use. Mirrors TARGET_GUIDE / DERIVED_GUIDE /
# FULL_GUIDE in StatLab.jsx; keep the two in step (the page prunes the same way
# when a tab is switched, so a filter dropped here would be dropped there too).
_GUIDE = {
    "player_career":     {"player": True,  "attrs": True,  "innings": True,  "match": "all"},
    "player_season":     {"player": True,  "attrs": True,  "innings": True,  "match": "all", "per_player": True},
    "player_grade":      {"player": True,  "attrs": True,  "innings": True,  "match": "all", "per_player": True},
    "family_career":     {"player": False, "attrs": False, "innings": False, "match": "scope"},
    "family_season":     {"player": False, "attrs": False, "innings": False, "match": "season_scope"},
    "family_grade":      {"player": False, "attrs": True,  "innings": True,  "match": "all"},
    "innings_list":      {"player": True,  "attrs": True,  "innings": True,  "match": "all", "per_player": True},
    "spell_list":        {"player": True,  "attrs": True,  "innings": False, "match": "all", "per_player": True},
    "match_list":        {"player": True,  "attrs": False, "innings": False, "match": "all"},
    "team_innings_list": {"player": False, "attrs": False, "innings": False, "match": "all"},
    "partnership_list":  {"player": True,  "attrs": False, "innings": False, "match": "all"},
}
_FULL_GUIDE = {"player": False, "attrs": True, "innings": True, "match": "all"}
_PAIR_GUIDE = {"player": True, "attrs": False, "innings": False, "match": "all"}
_PAIR_DERIVED = {"games_together", "win_rate_together", "bowler_fielder_dismissals",
                 "opening_bowling_pairs", "opening_batting_pairs"}
# Derived reports with a guide of their own (DERIVED_GUIDE in StatLab.jsx).
# Record by venue reads match filters and one player, like the pair reports.
_DERIVED_GUIDE = {"record_by_venue": _PAIR_GUIDE}

_PLAYER_KEYS = ("player_id", "player_name")
_ATTR_KEYS = ("captain_only", "keeper_only")
_INNINGS_KEYS = ("dismissals", "position_min", "position_max")
_SCOPE_KEYS = ("categories", "formats")
_SEASON_KEYS = ("season_ids",)

# Plain words for what got dropped, so the answer can say what the table ignored.
_KEY_WORDS = {
    "player_id": "the player", "captain_only": "as captain", "keeper_only": "as keeper",
    "dismissals": "the dismissal", "position_min": "the batting position",
    "position_max": "the batting position", "season_ids": "the season",
    "grade_names": "the grade", "opposition": "the opposition", "venue": "the venue",
    "results": "the result",
    "finals_only": "finals only", "date_from": "the dates", "date_to": "the dates",
    "min_year": "the years", "max_year": "the years", "on_this_day": "on this day",
    "first_n_matches": "first N matches", "milestone_runs": "the runs milestone",
    "per_player": "a limit per player",
}

RESULTS = ("won", "lost", "drawn", "tied")
DISMISSALS = ("bowled", "caught", "caught behind", "lbw", "run out", "stumped", "hit wicket", "not out")
OPERATORS = tuple(svc.OPERATOR_MAP.keys())
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def guide_for(target: str | None, derived: str | None) -> dict:
    if derived:
        if derived in _DERIVED_GUIDE:
            return _DERIVED_GUIDE[derived]
        return _PAIR_GUIDE if derived in _PAIR_DERIVED else _FULL_GUIDE
    return _GUIDE.get(target or "", _FULL_GUIDE)


def prune_context(ctx: dict, guide: dict) -> tuple[dict, list[str]]:
    """Drop the context the chosen table cannot read (pruneContext in
    StatLab.jsx). Returns the kept context and the keys dropped."""
    out = dict(ctx)
    drop: set[str] = set()
    if not guide["player"]:
        drop.update(_PLAYER_KEYS)
    if not guide["attrs"]:
        drop.update(_ATTR_KEYS)
    if not guide["innings"]:
        drop.update(_INNINGS_KEYS)
    if not guide.get("per_player"):
        drop.add("per_player")
    if guide["match"] != "all":
        keep = set(_SCOPE_KEYS) | set(_PLAYER_KEYS) | set(_ATTR_KEYS) | set(_INNINGS_KEYS)
        if guide["match"] == "season_scope":
            keep |= set(_SEASON_KEYS)
        drop.update(k for k in out if k not in keep)
    dropped = [k for k in out if k in drop]
    for k in dropped:
        out.pop(k, None)
    if "player_id" not in out:
        out.pop("player_name", None)
    return out, [k for k in dropped if k != "player_name"]


def _derived_catalogue() -> str:
    return "; ".join(f"{k} ({v['label']})" for k, v in svc.DERIVED_QUERIES.items())


def _metric_catalogue() -> str:
    return "; ".join(
        f"{t}: {', '.join(m['metrics'].keys())}"
        + (f" (also sortable, not filterable: {', '.join(m['sort_extra'])})" if m.get("sort_extra") else "")
        for t, m in svc.TARGETS.items())


TOOL = {
    "name": "statlab_report",
    "description": (
        "Build a StatLab report for a club records or stats-table question ('most maidens by a player "
        "in a One Day game', 'highest score in a T20', 'most wickets in a season for the 2nd XI', "
        "'best bowling average with at least 20 wickets', 'biggest successful chase', 'most games "
        "played together'). It checks the filters against the club's data, runs the report and returns "
        "the top rows plus a 'Send to StatLab' button the user can press to open the full table. Pick "
        "EITHER a target (a table) with sort_by and sort_dir, OR one derived report. "
        "Tables: " + "; ".join(f"{k} = {v}" for k, v in TARGET_LABELS.items()) + ". "
        "Sortable/filterable metrics per table: " + _metric_catalogue() + ". "
        "Derived reports (streaks, in-a-match records, pairs, debuts, dismissal counts): " + _derived_catalogue() + ". "
        "Pick the grain the question asks for: 'in a game/innings' (one bowler, one game) is spell_list "
        "or innings_list; 'in a match' across both innings of a two-day game is the matching derived "
        "report (most_wickets_in_match, most_runs_in_match); 'in a season' is player_season; 'career' "
        "or 'most ever' is player_career. Use filters for minimums on rate tables (an average needs a "
        "floor like wickets >= 20 or batting_innings >= 20). per_player keeps each player's top N rows "
        "under the sort, after the filters (player_season, player_grade, innings_list, spell_list): "
        "each player's first hundred is innings_list, runs >= 100, sort_by played_at asc, per_player 1; "
        "each player's highest score is innings_list sorted by runs with per_player 1. "
        "Venues: the club's won/lost record at each ground is the record_by_venue derived report "
        "(pass venue for one ground, player for the side's record there with them in it). Who "
        "performs at a ground is player_career (or innings_list, spell_list) with venue set, e.g. "
        "most runs at a ground is player_career sorted by runs with venue; best bowling average there "
        "adds a wickets floor."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "a short report title in plain words, e.g. 'Most maidens in a One Day game'"},
            "target": {"type": "string", "enum": list(svc.TARGETS.keys()), "description": "the table; leave out when using derived"},
            "sort_by": {"type": "string", "description": "a metric of the chosen table, e.g. 'maidens'"},
            "sort_dir": {"type": "string", "enum": ["desc", "asc"], "description": "desc for most/highest, asc for lowest/best average/economy"},
            "derived": {"type": "string", "enum": list(svc.DERIVED_QUERIES.keys()), "description": "a derived report instead of a table"},
            "filters": {
                "type": "array",
                "description": "metric conditions, all must hold, e.g. [{field:'wickets', op:'gte', value:20}]",
                "items": {
                    "type": "object",
                    "properties": {
                        "field": {"type": "string"},
                        "op": {"type": "string", "enum": list(OPERATORS)},
                        "value": {"type": "number"},
                    },
                    "required": ["field", "op", "value"],
                },
            },
            "match_types": {"type": "array", "items": {"type": "string", "enum": list(MATCH_FORMATS)},
                            "description": "one_day, two_day, t20. 'One Day game' is one_day."},
            "grade_types": {"type": "array", "items": {"type": "string", "enum": list(GRADE_CATEGORIES)},
                            "description": "senior (men's), junior, womens, masters, mixed. Leave out for the club's default."},
            "seasons": {"type": "array", "items": {"type": "string"}, "description": "season labels like '2024/25'"},
            "grades": {"type": "array", "items": {"type": "string"}, "description": "grade names exactly as the grades tool gives them"},
            "opposition": {"type": "string", "description": "part of an opponent's name"},
            "venue": {"type": "string", "description": "part of a ground's name as the scorecard gives it, "
                      "e.g. 'Ray Marshall' takes in every oval there"},
            "results": {"type": "array", "items": {"type": "string", "enum": list(RESULTS)}},
            "finals_only": {"type": "boolean"},
            "captain_only": {"type": "boolean"},
            "keeper_only": {"type": "boolean"},
            "player": {"type": "string", "description": "one of our players, by name or player_id, to narrow the table to them"},
            "date_from": {"type": "string", "description": "YYYY-MM-DD"},
            "date_to": {"type": "string", "description": "YYYY-MM-DD"},
            "min_year": {"type": "integer", "description": "earliest season start year"},
            "max_year": {"type": "integer", "description": "latest season start year"},
            "dismissals": {"type": "array", "items": {"type": "string", "enum": list(DISMISSALS)}},
            "position_min": {"type": "integer", "description": "batting position from (1 to 11)"},
            "position_max": {"type": "integer", "description": "batting position to (1 to 11)"},
            "first_n_matches": {"type": "integer", "description": "for most_runs_first_n"},
            "milestone_runs": {"type": "integer", "description": "for milestone_runs"},
            "per_player": {"type": "integer", "description": "at most this many rows per player (1 to 50), "
                           "taken in the sort order; for player_season, player_grade, innings_list, spell_list"},
        },
        "required": ["title"],
    },
}


# ─── resolving the model's words to the club's real values ───────────────────

async def club_slug(session: AsyncSession, org_id: str) -> str | None:
    row = (await session.execute(
        text("SELECT slug FROM organisations WHERE id = CAST(:o AS uuid)"), {"o": org_id},
    )).first()
    return (row[0] or None) if row else None


async def club_grade_names(session: AsyncSession, org_id: str) -> list[str]:
    """The names StatLab's Grade picker offers (and its grade-name filter
    matches): the club's rename, else the merge canonical, else the raw name.
    Same expression as `routers.organisations.get_org_grades`, without the
    public-only clause (Ask IQ is the club's own admins)."""
    res = await session.execute(text("""
        SELECT DISTINCT COALESCE(gdn.display_name_override, am.canonical_name, g.name) AS n
        FROM grades g
        JOIN seasons s ON s.id = g.season_id
        LEFT JOIN LATERAL (
            SELECT canonical_name FROM grade_merge_logs gml
            WHERE gml.org_id = CAST(:o AS uuid) AND gml.alias_name = g.name AND gml.undone_at IS NULL
            LIMIT 1
        ) am ON TRUE
        LEFT JOIN LATERAL (
            SELECT g2.display_name_override FROM grades g2
            JOIN seasons s2 ON s2.id = g2.season_id
            WHERE s2.organisation_id = CAST(:o AS uuid)
              AND g2.name = COALESCE(am.canonical_name, g.name)
              AND g2.display_name_override IS NOT NULL
            LIMIT 1
        ) gdn ON TRUE
        WHERE s.organisation_id = CAST(:o AS uuid)
    """), {"o": org_id})
    return sorted({r[0] for r in res.all() if r[0]})


def _season_year(value: str) -> int | None:
    m = re.search(r"\b(19|20)(\d{2})\b", value)
    if m:
        return int(m.group(1) + m.group(2))
    m = re.search(r"\b(\d{2})\s*[/-]\s*\d{2}\b", value)
    if m:
        return 2000 + int(m.group(1))
    return None


async def resolve_seasons(session: AsyncSession, org_id: str, labels: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Season labels to the club's own season row ids (what StatLab's Season
    picker sends; `statlab.with_season_scope` widens each to the same
    real-world season everywhere). Returns (ids, labels matched, labels unknown)."""
    rows = (await session.execute(
        text("SELECT id, name, year FROM seasons WHERE organisation_id = CAST(:o AS uuid)"), {"o": org_id},
    )).all()
    ids: list[str] = []
    matched: list[str] = []
    unknown: list[str] = []
    for raw in labels:
        label = str(raw or "").strip()
        if not label:
            continue
        hit = [r for r in rows if (r.name or "").strip().lower() == label.lower()]
        if not hit:
            year = _season_year(label)
            hit = [r for r in rows if year is not None and r.year == year]
        if not hit:
            unknown.append(label)
            continue
        matched.append(label)
        for r in hit:
            if str(r.id) not in ids:
                ids.append(str(r.id))
    return ids, matched, unknown


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else f


def _int(v):
    n = _num(v)
    return int(n) if n is not None else None


def _clean(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (UUID,)):
        return str(v)
    if isinstance(v, date):
        return v.isoformat()
    return v


def _trim_row(row: dict, sort_key: str | None, keep: tuple = ()) -> dict:
    """A preview row the model can read: no ids, no blanks, and the figures that
    matter first (the sort metric, the filtered metrics, then names, dates and
    teams), so a long career row is cut from the tail, not the head."""
    out = {k: _clean(v) for k, v in row.items()
           if v is not None and not k.endswith("_id") and k != "id"}
    first = [k for k in (sort_key, *keep) if k and k in out]
    words = [k for k, v in out.items() if k not in first and isinstance(v, str)]
    rest = [k for k in out if k not in first and k not in words]
    order = list(dict.fromkeys(first + words + rest))
    return {k: out[k] for k in order[:18]}


# ─── building the report ─────────────────────────────────────────────────────

async def build(session: AsyncSession, org_id: str, args: dict, *, resolve_player=None) -> dict:
    """Validate the model's pick, run it for a preview and build the link.

    Returns a payload for the model. On success it carries ``statlab``
    ({url, title, summary}) which `iq_ask` lifts out onto the route response for
    the Send to StatLab button. ``resolve_player`` is iq_ask's name resolver
    (id, None, or {"ambiguous": [...]})."""
    args = args or {}
    problems: list[str] = []
    notes: list[str] = []

    derived = (args.get("derived") or "").strip() or None
    target = (args.get("target") or "").strip() or None
    if derived and derived not in svc.DERIVED_QUERIES:
        return {"error": f"'{derived}' is not a StatLab derived report. Pick one from the list, or a target table."}
    if derived:
        target = None
    elif not target:
        return {"error": "Pick a target table (and sort_by) or a derived report."}
    elif target not in svc.TARGETS:
        return {"error": f"'{target}' is not a StatLab table."}

    sort_by = sort_dir = None
    filter_tree = None
    if target:
        metrics = svc.TARGETS[target]["metrics"]
        sortable = list(metrics) + list(svc.TARGETS[target].get("sort_extra", ()))
        sort_by = (args.get("sort_by") or "").strip() or svc.TARGETS[target]["default_sort"]
        if sort_by not in sortable:
            return {"error": f"'{sort_by}' is not a metric on {target}. It sorts by: {', '.join(sortable)}."}
        sort_dir = "asc" if str(args.get("sort_dir") or "").lower() == "asc" else "desc"
        leaves = []
        for f in (args.get("filters") or [])[:MAX_FILTERS]:
            if not isinstance(f, dict):
                continue
            field, op, value = f.get("field"), f.get("op"), _num(f.get("value"))
            if field not in metrics:
                problems.append(f"filter field '{field}' is not on {target}, so it was left off")
                continue
            if op not in OPERATORS or value is None:
                problems.append(f"filter on {field} was not a usable condition, so it was left off")
                continue
            leaves.append({"type": "leaf", "field": field, "op": op, "value": str(value)})
        if leaves:
            filter_tree = {"type": "group", "op": "AND", "clauses": leaves}
    elif args.get("filters"):
        notes.append("derived reports take no metric filters, so those were left off")

    # Context, in the StatLab page's own keys.
    ctx: dict = {}
    fmts = [f for f in MATCH_FORMATS if f in set(args.get("match_types") or [])]
    if fmts and len(fmts) < len(MATCH_FORMATS):
        ctx["formats"] = ",".join(fmts)
    cats = [c for c in GRADE_CATEGORIES if c in set(args.get("grade_types") or [])]
    if cats:
        ctx["categories"] = ",".join(cats) if len(cats) < len(GRADE_CATEGORIES) else "all"

    season_words: list[str] = []
    if args.get("seasons"):
        ids, matched, unknown = await resolve_seasons(session, org_id, list(args["seasons"])[:10])
        if unknown:
            return {"error": f"No season matches {', '.join(unknown)}. Ask without it, or use a season the club holds."}
        if ids:
            ctx["season_ids"] = ids
            season_words = matched

    if args.get("grades"):
        known = await club_grade_names(session, org_id)
        by_lower = {g.lower(): g for g in known}
        picked, unknown = [], []
        for g in list(args["grades"])[:10]:
            name = by_lower.get(str(g or "").strip().lower())
            (picked if name else unknown).append(name or str(g))
        if unknown:
            return {"error": f"No grade is called {', '.join(unknown)}.", "grades": known}
        if picked:
            ctx["grade_names"] = picked

    opp = strip_em_dashes(str(args.get("opposition") or "").strip())[:80]
    if opp:
        ctx["opposition"] = opp
    venue = strip_em_dashes(str(args.get("venue") or "").strip())[:80]
    if venue:
        ctx["venue"] = venue
    results = [r for r in RESULTS if r in set(args.get("results") or [])]
    if results:
        ctx["results"] = results
    for flag in ("finals_only", "captain_only", "keeper_only"):
        if args.get(flag) is True:
            ctx[flag] = True
    for k in ("date_from", "date_to"):
        v = str(args.get(k) or "").strip()
        if v:
            if _DATE.match(v):
                ctx[k] = v
            else:
                problems.append(f"{k} '{v}' is not a YYYY-MM-DD date, so it was left off")
    for k in ("min_year", "max_year", "position_min", "position_max", "first_n_matches", "milestone_runs",
              "per_player"):
        n = _int(args.get(k))
        if n is not None:
            ctx[k] = n
    dism = [d for d in DISMISSALS if d in set(args.get("dismissals") or [])]
    if dism:
        ctx["dismissals"] = dism

    player = str(args.get("player") or "").strip()
    if player:
        if resolve_player is None:
            return {"error": "Player lookup is not available here."}
        pid = await resolve_player(session, org_id, player)
        if isinstance(pid, dict):
            return {**pid, "note": "Several players match that name. Ask the user which one they meant, then call again with the exact player_id."}
        if not pid:
            return {"error": f"No player in the club matches '{player}'."}
        name_row = (await session.execute(text(
            "SELECT COALESCE(display_name_override, name) FROM players WHERE id = CAST(:p AS uuid) "
            "AND organisation_id = CAST(:o AS uuid)"), {"p": pid, "o": org_id})).first()
        if not name_row:
            return {"error": f"No player in the club matches '{player}'."}
        ctx["player_id"] = str(pid)
        ctx["player_name"] = name_row[0]

    ctx, dropped = prune_context(ctx, guide_for(target, derived))
    if dropped:
        words = sorted({_KEY_WORDS.get(k, k) for k in dropped})
        what = derived or target
        notes.append(f"the {what} report cannot filter by {', '.join(words)}, so that was left off")
    if target in ("family_career", "family_season") and ctx.get("formats"):
        notes.append("family career and season totals come from season aggregates, which cannot be split by match type")

    # A spell whose figures break a rule of the game (9 maidens off 7 overs, a
    # 20-over spell in a One Day game) is never the answer to a records question.
    # The link asks StatLab to leave those out too, so the table the button opens
    # leads with the same row the answer names.
    if target == "spell_list":
        ctx["plausible_only"] = True

    title = strip_em_dashes(str(args.get("title") or "").strip())[:90] or (
        svc.DERIVED_QUERIES[derived]["label"] if derived else "StatLab report")

    slug = await club_slug(session, org_id)
    url = _link(slug, target=target, sort_by=sort_by, sort_dir=sort_dir, derived=derived,
                filter_tree=filter_tree, context=ctx, title=title) if slug else None

    keep = tuple(leaf["field"] for leaf in (filter_tree or {}).get("clauses", []))
    preview = await _preview(session, org_id, target=target, sort_by=sort_by, sort_dir=sort_dir,
                             derived=derived, filter_tree=filter_tree, context=ctx, keep=keep)

    impossible: list[dict] = []
    if ctx.get("plausible_only") and preview.get("rows") is not None:
        # What the plain table would have put first and why it was left out, so the
        # answer can say so instead of the user finding it themselves.
        raw = await _preview(session, org_id, target=target, sort_by=sort_by, sort_dir=sort_dir,
                             derived=derived, filter_tree=filter_tree,
                             context={k: v for k, v in ctx.items() if k != "plausible_only"},
                             keep=keep, limit=20)
        # Only those that would have ranked among the rows shown, judged on the sort
        # figure: a flagged spell that merely ties the last row (0 maidens) is noise.
        last = (preview["rows"][-1].get(sort_by) if preview["rows"] else None)

        def _ahead(v) -> bool:
            if v is None:
                return False
            if last is None:
                return True
            return v < last if sort_dir == "asc" else v > last

        for r in raw.get("rows") or []:
            if r.get("figures_check") and _ahead(r.get(sort_by)):
                impossible.append({
                    "player_name": r.get("player_name"), "played_at": r.get("played_at"),
                    "season_name": r.get("season_name"), "grade_name": r.get("grade_name"),
                    "opposition": r.get("opposition"),
                    "why": spell_check.describe(r["figures_check"], overs=r.get("overs"),
                                                maidens=r.get("maidens"), runs=r.get("runs"),
                                                fmt=r.get("match_type"), limit=r.get("bowler_limit"),
                                                innings_overs=r.get("innings_overs")),
                })

    summary = describe(target=target, derived=derived, sort_by=sort_by, sort_dir=sort_dir,
                       filter_tree=filter_tree, context=ctx, seasons=season_words)
    out: dict = {
        "report": {"title": title, "table": derived or target, "sorted_by": sort_by, "direction": sort_dir,
                   "filters": summary},
    }
    if preview.get("rows") is not None:
        out["top_rows"] = preview["rows"]
        out["scope"] = preview.get("scope")
        if not preview["rows"]:
            notes.append("the report found no rows under these filters")
    else:
        out["preview"] = preview.get("error") or "the preview did not run"
    if impossible:
        out["left_out_figures_that_do_not_add_up"] = impossible[:8]
        notes.append(
            "spells whose figures break a rule of the game were left out of top_rows and the StatLab "
            "link (left_out_figures_that_do_not_add_up says which and why). Name the leader from "
            "top_rows, then say briefly that those entries look like scorecard errors worth fixing. "
            "Never present one of them as a record or as legitimate")
    if problems:
        out["left_off"] = problems
    if notes:
        out["notes"] = notes
    if url:
        out["statlab"] = {"url": url, "title": title, "summary": summary}
        out["button"] = ("A 'Send to StatLab' button with this report is shown under your answer. Give the "
                         "headline from top_rows (name, figure, and the game or season where the row has one), "
                         "say which filters it used, and tell the user the button opens the full table.")
    else:
        out["button"] = "This club has no web address set, so StatLab cannot be opened from here. Answer from top_rows."
    return out


async def _preview(session, org_id, *, target, sort_by, sort_dir, derived, filter_tree, context, keep=(),
                   limit=PREVIEW_ROWS) -> dict:
    """Run the report as the StatLab route would, top rows only."""
    run_ctx = {k: v for k, v in context.items() if k not in ("categories", "formats", "player_name")}
    try:
        scope = await grade_scope.resolve_scope(
            session, org_id, context.get("categories"), formats=context.get("formats"))
        run_ctx[svc._SCOPE_KEY] = scope
        if derived:
            coro = svc.run_derived(session, name=derived, org_id=org_id, limit=limit, page=1, context=run_ctx)
        else:
            coro = svc.run_query(session, org_id=org_id, target=target, sort_by=sort_by, sort_dir=sort_dir,
                                 limit=limit, page=1, metric_filters=None, filter_tree=filter_tree,
                                 context=run_ctx)
        result = await asyncio.wait_for(coro, timeout=PREVIEW_TIMEOUT_SEC)
    except asyncio.TimeoutError:
        logger.warning("iq_statlab: preview over %ss for org %s (%s)", PREVIEW_TIMEOUT_SEC, org_id, derived or target)
        return {"error": "the report is slow to run, so there is no preview; the button still opens it"}
    except Exception as e:  # the link still stands without a preview
        logger.exception("iq_statlab: preview failed for org %s (%s)", org_id, derived or target)
        try:
            await session.rollback()
        except Exception:
            pass
        return {"error": f"the preview failed ({str(e)[:120]})"}
    meta = scope.as_meta()
    return {
        "rows": [_trim_row(r, sort_by, keep) for r in result["rows"]],
        "scope": {
            "grade_types_counted": meta.get("categories"),
            "grade_types_left_out": meta.get("excluded_categories"),
            "match_types": meta.get("formats") or "all",
        },
    }


def _link(slug, *, target, sort_by, sort_dir, derived, filter_tree, context, title) -> str:
    """The StatLab page URL (encodeQueryToParams in StatLab.jsx), plus the
    arrival keys `derived`, `run` and `title`."""
    params: list[tuple[str, str]] = []
    params.append(("target", target or "player_career"))
    if sort_by:
        params.append(("sort", sort_by))
    params.append(("dir", sort_dir or "desc"))
    if filter_tree:
        params.append(("ft", json.dumps(filter_tree, separators=(",", ":"))))
    for k, v in context.items():
        if v in (None, "", False):
            continue
        if isinstance(v, list):
            params.extend((f"c_{k}", str(x)) for x in v if x not in (None, ""))
        else:
            params.append((f"c_{k}", "1" if v is True else str(v)))
    if derived:
        params.append(("derived", derived))
    params.append(("run", "1"))
    params.append(("title", title))
    return f"/{slug}/statlab?{urlencode(params)}"


_OP_WORDS = {"gte": "at least", "gt": "more than", "eq": "exactly", "lte": "at most", "lt": "less than", "ne": "not"}
_FORMAT_WORDS = {"one_day": "One Day", "two_day": "Two Day", "t20": "T20"}
_CAT_WORDS = {"senior": "Men's", "junior": "Juniors", "womens": "Women's", "masters": "Masters", "mixed": "Mixed"}


def describe(*, target, derived, sort_by, sort_dir, filter_tree, context, seasons=()) -> list[str]:
    """The report's filters in plain words, for the answer and the button."""
    out: list[str] = []
    if sort_by == "played_at":
        out.append(f"sorted by date ({'oldest' if sort_dir == 'asc' else 'newest'} first)")
    elif sort_by:
        out.append(f"sorted by {sort_by.replace('_', ' ')} ({'lowest' if sort_dir == 'asc' else 'highest'} first)")
    for leaf in (filter_tree or {}).get("clauses", []):
        out.append(f"{leaf['field'].replace('_', ' ')} {_OP_WORDS.get(leaf['op'], leaf['op'])} {leaf['value']}")
    if context.get("formats"):
        out.append("match type: " + ", ".join(_FORMAT_WORDS.get(f, f) for f in context["formats"].split(",")))
    if context.get("categories"):
        cats = context["categories"]
        out.append("grade type: " + ("all" if cats == "all" else ", ".join(_CAT_WORDS.get(c, c) for c in cats.split(","))))
    if context.get("grade_names"):
        out.append("grade: " + ", ".join(context["grade_names"]))
    if context.get("season_ids"):
        out.append("season: " + (", ".join(seasons) if seasons else f"{len(context['season_ids'])} picked"))
    if context.get("opposition"):
        out.append(f"against {context['opposition']}")
    if context.get("venue"):
        out.append(f"at grounds matching '{context['venue']}'")
    if context.get("results"):
        out.append("result: " + ", ".join(context["results"]))
    for flag, word in (("finals_only", "finals only"), ("captain_only", "as captain"), ("keeper_only", "as keeper")):
        if context.get(flag):
            out.append(word)
    if context.get("player_name"):
        out.append(f"player: {context['player_name']}")
    if context.get("date_from") or context.get("date_to"):
        out.append(f"dates {context.get('date_from') or 'start'} to {context.get('date_to') or 'now'}")
    if context.get("min_year") or context.get("max_year"):
        out.append(f"seasons {context.get('min_year') or 'first'} to {context.get('max_year') or 'latest'}")
    if context.get("dismissals"):
        out.append("dismissal: " + ", ".join(context["dismissals"]))
    if context.get("position_min") or context.get("position_max"):
        out.append(f"batting position {context.get('position_min') or 1} to {context.get('position_max') or 11}")
    if context.get("plausible_only"):
        out.append("figures that add up only")
    if context.get("first_n_matches"):
        out.append(f"first {context['first_n_matches']} matches")
    if context.get("milestone_runs"):
        out.append(f"milestone {context['milestone_runs']} runs")
    if context.get("per_player"):
        n = context["per_player"]
        out.append("one row per player" if str(n) == "1" else f"at most {n} rows per player")
    return out
