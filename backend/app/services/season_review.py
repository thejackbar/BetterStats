"""Mid Season Review: the club's season so far, for the review page and its posts.

One read of the club's games between two dates, and of its own players' batting,
bowling and fielding lines in those games. Everything is derived on read; only the
club's typed words are stored (``season_review_notes``, services/season_review_ddl).

Rules this follows (CLAUDE.md):

* A game is ours by ``club_game_sql`` (we own the fixture or are one of the two sides),
  never by the season owner. A player's line counts only when ``players.organisation_id``
  is ours, so the other side of a shared fixture is never read as ours.
* Which side is ours is ``club_match.fixture_side`` (org ids, then names), and a win or a
  loss is re-read from ``winning_team`` against our side (``social_head_to_head._outcome``),
  never from ``games.result``, which is written from the first-syncing club's side.
* Grades are grouped by the club's own key (``club_grade_rows``: merges folded, a shared
  fixture's foreign grade row named by our own grade of that name).
* A not out is ``dismissal.not_out_sql`` and rates use only innings whose balls can carry
  their runs (``rate_coverage``).
* The posts are public, so players the club hides from its public site are left off every
  list, and a club that hides juniors has its junior grades left out.

Pure read. Nothing is written here.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import junior_hiding, player_visibility
from app.services.club_grades import club_game_sql, club_grade_rows
from app.services.club_match import fixture_side
from app.services.dismissal import not_out_sql
from app.services.rate_coverage import batting_covered_sql, bowling_covered_sql, overs_to_balls
from app.services.social_head_to_head import _outcome

TOP_ROWS = 20
FORM_LEN = 6
NO_GRADE = "__none__"


def cricket_season_start(today: date) -> date:
    """1 September of the cricket season ``today`` sits in (Australian season, Sep to Apr)."""
    return date(today.year if today.month >= 7 else today.year - 1, 9, 1)


def period_key(start: date, end: Optional[date]) -> str:
    """What the club's saved words are filed under. An open end ("up to today") stays
    the same key from day to day, so the notes follow the review as the season goes on."""
    return f"{start.isoformat()}:{end.isoformat() if end else 'now'}"


def _name(r) -> str:
    return (r["display_name_override"] or r["name"] or "").strip()


def _overs_text(balls: int) -> str:
    return f"{balls // 6}.{balls % 6}" if balls % 6 else str(balls // 6)


async def season_review(db: AsyncSession, club, start: date, end: Optional[date] = None,
                        grades: Optional[list[str]] = None, today: Optional[date] = None) -> dict:
    today = today or date.today()
    last = min(end or today, today)
    org = str(club.id)
    hiding = await junior_hiding.resolve(db, org, with_players=False)

    # ── Grades as the club sees them ──────────────────────────────────────
    rows = await club_grade_rows(db, org)
    key_of: dict[str, str] = {}
    name_of: dict[str, str] = {}
    for g in rows:
        key_of[str(g.id)] = g.key
        # The club's own row names the grade; a foreign row only when we hold none.
        if g.is_own or g.key not in name_of:
            name_of[g.key] = g.name
    junior_ids = {str(x) for x in hiding.grade_ids} if hiding.active else set()
    # The club's own reading order (Merge Grades, Order) for the grades slide's
    # "by grade" sort. A grade with none set sorts by name after the ordered ones.
    order_of: dict[str, int] = {}
    for gid, o in (await db.execute(text("""
        SELECT g.id::text, g.display_order FROM grades g JOIN seasons s ON s.id = g.season_id
        WHERE s.organisation_id = CAST(:org AS UUID) AND g.display_order IS NOT NULL
    """), {"org": org})).all():
        k = key_of.get(gid)
        if k is not None:
            order_of[k] = min(order_of.get(k, o), o)

    params = {"club_org": org, "start": start, "last": last}
    jh = junior_hiding.game_clause(hiding, "g.grade_id")
    junior_hiding.bind(hiding, params)

    games = (await db.execute(text(f"""
        SELECT g.id::text AS id, g.grade_id::text AS grade_id, g.played_at, g.home_team, g.away_team,
               g.home_org_id::text AS home_org_id, g.away_org_id::text AS away_org_id,
               g.opp_club_name, g.winning_team, g.result, g.status, g.source, g.venue
        FROM v_effective_games g
        WHERE {club_game_sql('g', 'club_org')}
          AND g.played_at IS NOT NULL
          AND g.played_at >= CAST(:start AS DATE) AND g.played_at <= CAST(:last AS DATE)
          {jh}
        ORDER BY g.played_at, g.id
    """), params)).mappings().all()

    # ── Results by grade ──────────────────────────────────────────────────
    all_keys: dict[str, dict] = {}
    game_info: dict[str, dict] = {}
    for r in games:
        if r["home_org_id"] and r["away_org_id"] and r["home_org_id"] == r["away_org_id"]:
            side = "home"  # both sides ours: count it once, no winner of our own
        else:
            side = fixture_side(club, r["home_team"], r["away_team"], r["home_org_id"], r["away_org_id"])
        gk = key_of.get(r["grade_id"] or "", NO_GRADE)
        ours = (r["home_team"] if side == "home" else r["away_team"]) if side else None
        theirs = (r["away_team"] if side == "home" else r["home_team"]) if side else None
        if r["source"] == "manual" and r["opp_club_name"] and not theirs:
            theirs = r["opp_club_name"]
        oc = _outcome(r, ours or "", theirs or "", club) if side else None
        game_info[r["id"]] = {"grade": gk, "opp": theirs or r["opp_club_name"] or "", "date": r["played_at"]}
        g = all_keys.setdefault(gk, {
            "key": gk, "name": name_of.get(gk, "Other games") if gk != NO_GRADE else "Other games",
            "order": order_of.get(gk),
            "junior": any(gid in junior_ids for gid, k in key_of.items() if k == gk),
            "played": 0, "won": 0, "lost": 0, "drawn": 0, "tied": 0, "no_result": 0, "undecided": 0, "form": [],
        })
        g["played"] += 1
        tally = {"W": "won", "L": "lost", "D": "drawn", "T": "tied", "NR": "no_result"}
        g[tally.get(oc, "undecided")] += 1
        if oc in ("W", "L", "D", "T"):
            g["form"].append(oc)
    for g in all_keys.values():
        g["form"] = g["form"][-FORM_LEN:]  # oldest left, latest right
        decided = g["won"] + g["lost"]
        g["win_pct"] = round(100 * g["won"] / decided) if decided else None

    picked = [k for k in (grades or []) if k in all_keys]
    in_scope = set(picked) if picked else set(all_keys)
    scope_ids = [gid for gid, info in game_info.items() if info["grade"] in in_scope]

    out = {
        "period": {"start": start.isoformat(), "end": end.isoformat() if end else None, "last": last.isoformat(),
                   "key": period_key(start, end), "season_start": cricket_season_start(today).isoformat()},
        "grades": sorted(all_keys.values(), key=lambda g: (g["key"] == NO_GRADE, g["junior"], -g["played"], g["name"])),
        "picked": picked,
        "juniors_hidden": bool(hiding.active),
    }
    if not scope_ids:
        out.update({"club": _club_totals([], [], [], [], {}), "batting": [], "bowling": [], "fielding": [],
                    "top_scores": [], "best_bowling": [], "months": [], "players": 0, "milestones": []})
        return out

    p = {"org": org, "ids": scope_ids}
    bat = (await db.execute(text(f"""
        SELECT bi.game_id::text AS game_id, bi.player_id::text AS player_id, p.name, p.display_name_override,
               COALESCE(bi.runs, 0) AS runs, bi.balls, COALESCE(bi.fours, 0) AS fours, COALESCE(bi.sixes, 0) AS sixes,
               ({not_out_sql('bi.dismissal_type')} OR COALESCE(bi.not_out, FALSE)) AS not_out,
               {batting_covered_sql('bi')} AS covered
        FROM v_effective_batting_innings bi
        JOIN players p ON p.id = bi.player_id
        WHERE bi.game_id = ANY(CAST(:ids AS uuid[])) AND p.organisation_id = CAST(:org AS UUID)
          AND NOT COALESCE(bi.did_not_bat, FALSE)
    """), p)).mappings().all()
    bowl = (await db.execute(text(f"""
        SELECT bs.game_id::text AS game_id, bs.player_id::text AS player_id, p.name, p.display_name_override,
               COALESCE(bs.wickets, 0) AS wickets, COALESCE(bs.runs, 0) AS runs, bs.overs,
               COALESCE(bs.maidens, 0) AS maidens, {bowling_covered_sql('bs')} AS covered
        FROM v_effective_bowling_spells bs
        JOIN players p ON p.id = bs.player_id
        WHERE bs.game_id = ANY(CAST(:ids AS uuid[])) AND p.organisation_id = CAST(:org AS UUID)
    """), p)).mappings().all()
    field = (await db.execute(text("""
        SELECT fs.game_id::text AS game_id, fs.player_id::text AS player_id, p.name, p.display_name_override,
               COALESCE(fs.catches, 0) AS catches, COALESCE(fs.catches_wk, 0) AS catches_wk,
               COALESCE(fs.stumpings, 0) AS stumpings, COALESCE(fs.run_outs, 0) AS run_outs
        FROM v_effective_fielding_stats fs
        JOIN players p ON p.id = fs.player_id
        WHERE fs.game_id = ANY(CAST(:ids AS uuid[])) AND p.organisation_id = CAST(:org AS UUID)
    """), p)).mappings().all()

    hidden = await player_visibility.hidden_player_ids(db, org)
    hidden = {str(h).lower() for h in (hidden or [])}
    bat = [r for r in bat if r["player_id"].lower() not in hidden]
    bowl = [r for r in bowl if r["player_id"].lower() not in hidden]
    field = [r for r in field if r["player_id"].lower() not in hidden]

    def gname(gid):
        k = game_info[gid]["grade"]
        return name_of.get(k, "") if k != NO_GRADE else ""

    # ── Per player ────────────────────────────────────────────────────────
    B: dict[str, dict] = {}
    top_scores = []
    for r in bat:
        b = B.setdefault(r["player_id"], {"player_id": r["player_id"], "name": _name(r), "innings": 0, "runs": 0,
                                          "not_outs": 0, "hs": 0, "hs_not_out": False, "fours": 0, "sixes": 0,
                                          "fifties": 0, "hundreds": 0, "ducks": 0, "cov_runs": 0, "cov_balls": 0})
        b["innings"] += 1
        b["runs"] += r["runs"]
        b["fours"] += r["fours"]
        b["sixes"] += r["sixes"]
        b["not_outs"] += 1 if r["not_out"] else 0
        if r["runs"] >= 100:
            b["hundreds"] += 1
        elif r["runs"] >= 50:
            b["fifties"] += 1
        if r["runs"] == 0 and not r["not_out"]:
            b["ducks"] += 1
        if (r["runs"], r["not_out"]) > (b["hs"], b["hs_not_out"]):
            b["hs"], b["hs_not_out"] = r["runs"], bool(r["not_out"])
        if r["covered"]:
            b["cov_runs"] += r["runs"]
            b["cov_balls"] += r["balls"] or 0
        info = game_info[r["game_id"]]
        top_scores.append({"player_id": r["player_id"], "name": _name(r), "runs": r["runs"], "balls": r["balls"] or None,
                           "not_out": bool(r["not_out"]), "fours": r["fours"], "sixes": r["sixes"],
                           "grade": gname(r["game_id"]), "opp": info["opp"],
                           "date": info["date"].isoformat() if info["date"] else None})
    for b in B.values():
        outs = b["innings"] - b["not_outs"]
        b["average"] = round(b["runs"] / outs, 2) if outs else None
        b["strike_rate"] = round(100 * b["cov_runs"] / b["cov_balls"], 1) if b["cov_balls"] else None
        del b["cov_runs"], b["cov_balls"]

    W: dict[str, dict] = {}
    best_bowling = []
    for r in bowl:
        balls = overs_to_balls(r["overs"]) if r["overs"] is not None else 0
        w = W.setdefault(r["player_id"], {"player_id": r["player_id"], "name": _name(r), "spells": 0, "wickets": 0,
                                          "runs": 0, "balls": 0, "maidens": 0, "best_w": -1, "best_r": 0,
                                          "five_fors": 0, "cov_runs": 0, "cov_balls": 0})
        w["spells"] += 1
        w["wickets"] += r["wickets"]
        w["runs"] += r["runs"]
        w["balls"] += balls
        w["maidens"] += r["maidens"]
        if r["wickets"] >= 5:
            w["five_fors"] += 1
        if (r["wickets"], -r["runs"]) > (w["best_w"], -w["best_r"]):
            w["best_w"], w["best_r"] = r["wickets"], r["runs"]
        if r["covered"]:
            w["cov_runs"] += r["runs"]
            w["cov_balls"] += balls
        if r["wickets"] > 0:
            info = game_info[r["game_id"]]
            best_bowling.append({"player_id": r["player_id"], "name": _name(r), "wickets": r["wickets"], "runs": r["runs"],
                                 "overs": _overs_text(balls) if balls else None, "grade": gname(r["game_id"]),
                                 "opp": info["opp"], "date": info["date"].isoformat() if info["date"] else None})
    for w in W.values():
        w["average"] = round(w["runs"] / w["wickets"], 2) if w["wickets"] else None
        w["economy"] = round(6 * w["cov_runs"] / w["cov_balls"], 2) if w["cov_balls"] else None
        w["overs"] = _overs_text(w["balls"])
        w["best"] = f"{w['best_w']}/{w['best_r']}" if w["best_w"] >= 0 else None
        del w["cov_runs"], w["cov_balls"], w["best_w"], w["best_r"]

    F: dict[str, dict] = {}
    for r in field:
        f = F.setdefault(r["player_id"], {"player_id": r["player_id"], "name": _name(r), "catches": 0, "catches_wk": 0,
                                          "stumpings": 0, "run_outs": 0})
        for k in ("catches", "catches_wk", "stumpings", "run_outs"):
            f[k] += r[k]
    for f in F.values():
        f["dismissals"] = f["catches"] + f["stumpings"] + f["run_outs"]

    batting = sorted(B.values(), key=lambda b: (-b["runs"], b["name"]))
    bowling = sorted((w for w in W.values() if w["spells"]), key=lambda w: (-w["wickets"], w["average"] or 999, w["name"]))
    fielding = sorted((f for f in F.values() if f["dismissals"]), key=lambda f: (-f["dismissals"], f["name"]))
    top_scores.sort(key=lambda s: (-s["runs"], not s["not_out"], s["balls"] or 9999, s["name"]))
    best_bowling.sort(key=lambda s: (-s["wickets"], s["runs"], s["name"]))

    # ── Month by month ────────────────────────────────────────────────────
    months: dict[str, dict] = {}
    for gid in scope_ids:
        d = game_info[gid]["date"]
        if d:
            months.setdefault(d.strftime("%Y-%m"), {"month": d.strftime("%Y-%m"), "games": 0, "runs": 0, "wickets": 0})["games"] += 1
    for r in bat:
        d = game_info[r["game_id"]]["date"]
        if d:
            months[d.strftime("%Y-%m")]["runs"] += r["runs"]
    for r in bowl:
        d = game_info[r["game_id"]]["date"]
        if d:
            months[d.strftime("%Y-%m")]["wickets"] += r["wickets"]

    players = {r["player_id"] for r in bat} | {r["player_id"] for r in bowl} | {r["player_id"] for r in field}
    out["milestones"] = await _milestones(db, org, start, last, hidden)
    out.update({
        "club": _club_totals(bat, bowl, field, scope_ids, {k: all_keys[k] for k in in_scope}),
        "batting": batting, "bowling": bowling, "fielding": fielding,
        "top_scores": top_scores[:TOP_ROWS], "best_bowling": best_bowling[:TOP_ROWS],
        "months": [months[k] for k in sorted(months)],
        "players": len(players),
    })
    return out


async def _milestones(db: AsyncSession, org: str, start: date, last: date, hidden: set) -> list[dict]:
    """Career milestones the club's players reached in the window: the stored rows the
    Milestones report lists (``milestones``), under the club's own increments
    (``milestone_rules.is_displayable``), less anyone hidden from the public site.
    Games-in-a-grade milestones are left to the Milestones post. The milestones are
    whole-career marks, so a grade pick does not narrow them; the page says so."""
    from app.services.milestone_rules import is_displayable, load_scheme
    scheme = await load_scheme(db, org)
    rows = (await db.execute(text("""
        SELECT m.milestone_type, m.milestone_value, m.achieved_at, m.detail,
               p.id::text AS player_id, p.name, p.display_name_override
        FROM milestones m JOIN players p ON p.id = m.player_id
        WHERE p.organisation_id = CAST(:org AS UUID) AND COALESCE(p.is_player, TRUE)
          AND m.achieved_at >= CAST(:start AS DATE) AND m.achieved_at <= CAST(:last AS DATE)
        ORDER BY m.achieved_at DESC, m.milestone_value DESC
    """), {"org": org, "start": start, "last": last})).mappings().all()
    out = []
    for r in rows:
        if r["player_id"].lower() in hidden or not is_displayable(r["milestone_type"], r["milestone_value"], scheme):
            continue
        out.append({"player_id": r["player_id"], "name": _name(r), "type": r["milestone_type"],
                    "value": r["milestone_value"], "date": r["achieved_at"].isoformat(), "detail": r["detail"]})
    return out


def _club_totals(bat, bowl, field, game_ids, grades: dict) -> dict:
    won = sum(g["won"] for g in grades.values())
    lost = sum(g["lost"] for g in grades.values())
    return {
        "games": len(game_ids),
        "won": won, "lost": lost,
        "drawn": sum(g["drawn"] for g in grades.values()),
        "tied": sum(g["tied"] for g in grades.values()),
        "no_result": sum(g["no_result"] for g in grades.values()),
        "win_pct": round(100 * won / (won + lost)) if (won + lost) else None,
        "runs": sum(r["runs"] for r in bat),
        "fours": sum(r["fours"] for r in bat),
        "sixes": sum(r["sixes"] for r in bat),
        "fifties": sum(1 for r in bat if 50 <= r["runs"] < 100),
        "hundreds": sum(1 for r in bat if r["runs"] >= 100),
        "wickets": sum(r["wickets"] for r in bowl),
        "maidens": sum(r["maidens"] for r in bowl),
        "five_fors": sum(1 for r in bowl if r["wickets"] >= 5),
        "catches": sum(r["catches"] for r in field),
        "stumpings": sum(r["stumpings"] for r in field),
        "run_outs": sum(r["run_outs"] for r in field),
    }


# ── The club's saved words ────────────────────────────────────────────────
MAX_NOTE_BYTES = 200_000


async def load_notes(db: AsyncSession, org_id, key: str) -> dict:
    row = (await db.execute(text(
        "SELECT data, updated_at FROM season_review_notes WHERE organisation_id = CAST(:o AS UUID) AND period_key = :k"
    ), {"o": str(org_id), "k": key})).first()
    if not row:
        return {"key": key, "data": {}, "updated_at": None}
    return {"key": key, "data": row[0] or {}, "updated_at": row[1].isoformat() if row[1] else None}


async def save_notes(db: AsyncSession, org_id, key: str, patch: dict, user_id=None) -> dict:
    """Merge ``patch`` over what is saved: a key absent from the patch is left alone,
    an explicit null takes it off (CLAUDE.md rule 5)."""
    import json
    cur = (await load_notes(db, org_id, key))["data"]
    merged = {**cur}
    for k, v in (patch or {}).items():
        if v is None:
            merged.pop(k, None)
        else:
            merged[k] = v
    blob = json.dumps(merged)
    if len(blob.encode()) > MAX_NOTE_BYTES:
        raise ValueError("That is more than a review can hold.")
    await db.execute(text("""
        INSERT INTO season_review_notes (organisation_id, period_key, data, updated_by)
        VALUES (CAST(:o AS UUID), :k, CAST(:d AS JSONB), CAST(:u AS UUID))
        ON CONFLICT (organisation_id, period_key)
        DO UPDATE SET data = EXCLUDED.data, updated_by = EXCLUDED.updated_by, updated_at = NOW()
    """), {"o": str(org_id), "k": key, "d": blob, "u": str(user_id) if user_id else None})
    await db.commit()
    return await load_notes(db, org_id, key)
