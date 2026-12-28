"""Two repairs to stored rows that put a club's senior and career figures wrong.

JUNIOR GRADES STORED AS SENIOR. A grade's category is written once, from its name,
when it is first synced (``sync._resolve_org_grade``). Names like "U 14 B", "16 B" and
"McCabe Shield 16 A" were read as senior until ``grade_labels.is_junior_name`` learned
them, and a stored answer beats the name, so teaching the name rule alone changes
nothing for a grade already held. :func:`junior_grades_to_fix` finds rows that still
hold exactly what the old rule wrote; any other answer is the club's own and is kept.

GAMES LEFT ON A MERGED-AWAY CLUB. ``org_merge`` did not move a game's
``home_org_id``/``away_org_id``, so a fixture a third club synced first stopped counting.
New merges move them; :func:`move_merged_games` does it for merges already made, read
from ``org_merge_logs``.

Each writes one ``manual_edit_logs`` entry the club can undo from the audit page.
Nothing here commits, so a dry run can roll it all back.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import ManualEditLog
from app.services import org_merge
from app.services.grade_labels import GRADE_CATEGORIES, normalise_category, suggest_categories

GRADES_ACTION = "reclassify_junior_grades"
GAMES_ACTION = "move_merged_club_games"
ACTIONS = {GRADES_ACTION: "grades", GAMES_ACTION: "games"}

# The junior rule as it stood when these rows were written. Frozen: it only identifies
# what the old code wrote, so it must never follow later changes to `grade_labels`.
_OLD_JUNIOR = re.compile(
    r"\b(?:under[\s-]?\d+s?|u\d+s?|colts?|juniors?|youth|year[\s-]?\d+s?|yr[\s-]?\d+s?"
    r"|milo|blaster|master[\s-]?blaster|kanga|in2cricket|woolworths)\b", re.I)


class Refused(Exception):
    """An undo that cannot be made, with the reason a person can read."""


def old_suggestion(name) -> list[str]:
    """What the old rule wrote for this name: today's answer, less a junior it could not see."""
    now = suggest_categories(name)
    if "junior" not in now or _OLD_JUNIOR.search(str(name or "")):
        return list(now)
    return [c for c in now if c != "junior"] or ["senior"]


async def junior_grades_to_fix(session: AsyncSession, org_id, skip=()) -> list[dict]:
    """The club's grade rows still holding the old rule's answer for a junior name.

    ``skip`` is grade names the club says really are senior.
    """
    skipped = {str(s).strip().lower() for s in skip}
    rows = (await session.execute(text("""
        SELECT gr.id::text AS id, gr.name, gr.category, gr.categories, s.name AS season,
               (SELECT COUNT(*) FROM games g WHERE g.grade_id = gr.id) AS games
          FROM grades gr JOIN seasons s ON s.id = gr.season_id
         WHERE s.organisation_id = CAST(:o AS UUID)
         ORDER BY gr.name, s.year
    """), {"o": str(org_id)})).mappings().all()
    out = []
    for r in rows:
        if (r["name"] or "").strip().lower() in skipped:
            continue
        stored = [c for c in (normalise_category(c) for c in (r["categories"] or [])) if c]
        if not stored and normalise_category(r["category"]):
            stored = [normalise_category(r["category"])]
        want = list(suggest_categories(r["name"]))
        old = old_suggestion(r["name"])
        # Nothing stored already reads the name, so the new rule reaches it by itself.
        if stored and want != old and [c for c in GRADE_CATEGORIES if c in stored] == old:
            out.append({"id": r["id"], "name": r["name"], "season": r["season"], "games": int(r["games"]),
                        "category": r["category"], "categories": r["categories"], "to": want})
    return out


def _primary(cats: list[str]) -> str:
    # As sync writes it: junior first, whatever else the name says.
    return "junior" if "junior" in cats else cats[0]


async def reclassify_junior_grades(session: AsyncSession, org_id, rows: list[dict]) -> ManualEditLog | None:
    if not rows:
        return None
    for r in rows:
        await session.execute(text(
            "UPDATE grades SET category = :c, categories = CAST(:cs AS text[]) WHERE id = CAST(:i AS UUID)"),
            {"c": _primary(r["to"]), "cs": r["to"], "i": r["id"]})
    names = sorted({r["name"] for r in rows})
    return await _log(session, org_id, GRADES_ACTION,
                      f"{len(names)} junior grade(s) stored as senior now read as junior: {', '.join(names)}",
                      {"grades": [{k: r[k] for k in ("id", "name", "category", "categories")} for r in rows]},
                      {"grades": [{"id": r["id"], "category": _primary(r["to"]), "categories": r["to"]}
                                  for r in rows]})


async def merged_away_clubs(session: AsyncSession, org_id) -> list[dict]:
    """Archived clubs folded into this one, including through a club that was itself folded in."""
    rows = (await session.execute(text("""
        WITH RECURSIVE folded AS (
            SELECT source_org_id AS id FROM org_merge_logs WHERE target_org_id = CAST(:o AS UUID)
            UNION
            SELECT l.source_org_id FROM org_merge_logs l JOIN folded f ON l.target_org_id = f.id
        )
        SELECT o.id::text AS id, o.name FROM folded f JOIN organisations o ON o.id = f.id
         WHERE o.archived_at IS NOT NULL AND o.id <> CAST(:o AS UUID)
         ORDER BY o.name
    """), {"o": str(org_id)})).mappings().all()
    return [dict(r) for r in rows]


async def move_merged_games(session: AsyncSession, org_id) -> tuple[ManualEditLog | None, list[dict]]:
    """Move every merged-away club's side of its games onto this club."""
    moved = []
    for club in await merged_away_clubs(session, org_id):
        games = await org_merge.move_game_sides(session, club["id"], org_id)
        if games:
            moved.append({"source_org_id": club["id"], "source": club["name"], "games": games})
    if not moved:
        return None, []
    total = sum(len(m["games"]) for m in moved)
    entry = await _log(session, org_id, GAMES_ACTION,
                       f"{total} game(s) played as {', '.join(m['source'] for m in moved)} now count for this club",
                       {"moved": moved}, {"target_org_id": str(org_id), "games": total})
    return entry, moved


async def _log(session, org_id, action, summary, before, after) -> ManualEditLog:
    entry = ManualEditLog(organisation_id=org_id, user_id=None, action=action, target_table=ACTIONS[action],
                          target_id=str(org_id), summary=summary, before_json=before, after_json=after)
    session.add(entry)
    await session.flush()
    return entry


async def undo(session: AsyncSession, org_id, log: ManualEditLog, user_id=None) -> int:
    """Put back what an entry changed. A row changed again since is left as it now is."""
    if log.organisation_id != org_id or ACTIONS.get(log.action) != log.target_table:
        raise Refused("That audit entry is not one of these repairs at this club.")
    if log.undone_at is not None:
        raise Refused("That change has already been undone.")
    before, after, n = log.before_json or {}, log.after_json or {}, 0
    if log.action == GRADES_ACTION:
        wrote = {g["id"]: g["categories"] for g in after.get("grades") or []}
        for g in before.get("grades") or []:
            res = await session.execute(text(
                "UPDATE grades SET category = :c, categories = CAST(:cs AS text[])"
                " WHERE id = CAST(:i AS UUID) AND categories = CAST(:w AS text[])"),
                {"c": g["category"], "cs": g["categories"], "i": g["id"], "w": wrote.get(g["id"])})
            n += res.rowcount or 0
    else:
        for m in before.get("moved") or []:
            n += await org_merge.restore_game_sides(session, m["games"], m["source_org_id"], org_id)
    if not n:
        raise Refused("Everything that change touched has been changed again since, so there is nothing to put back.")
    log.undone_at = datetime.now(timezone.utc)
    log.undone_by_user_id = user_id
    await session.flush()
    return n
