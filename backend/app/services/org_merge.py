"""Club merger — bulk-reassign one organisation's synced history onto another.

Built for a real-world club merger where the BetterCricket target org only
carries ONE of the merged clubs' PlayHQ/CA identities and the other club's
history sits under its own, still-separately-synced CA organisation (e.g.
Hilton Bicton ⟵ Hilton Palmyra + Bicton Attadale — Hilton Bicton's org is
Hilton Palmyra's identity; Bicton Attadale still exists as its own club in
PlayHQ). The flow:

  1. Sync the second club as its own temporary BetterCricket org — ordinary
     onboarding, no new code needed for that half.
  2. Call `merge_organisation(source=temp org, target=real club org)` — this
     module — to bulk-reassign every player/season/grade/game/leaf-stat row
     from the temp org onto the target, then archive the temp org (reversible
     via the existing club archive/restore flow).

Mirrors the existing per-row merge tools at org scale: a season/grade/player
that's genuinely the SAME real entity in both orgs (same `grassroots_id` — a
competition both clubs already independently synced, or a player who turned
out for both clubs historically) is MERGED onto the target's existing row,
exactly like a live sync's `_resolve_org_grade`/`_resolve_org_player` would
treat it. Anything with no counterpart in the target org is MOVED onto it
directly (organisation_id updated in place, same row id) — the common case
for a club whose history the target has never seen before.

Player merges are done via the real `admin._merge_players_core` (temporarily
re-homing the source player into the target org first, since that function
requires both players to already share an org) — so a colliding player gets
the SAME de-duplication and `merge_logs` audit trail, and the SAME real
`undo_merge`, as an ordinary same-club player merge.

Reversibility is PARTIAL — see `org_merge_logs`. Un-archiving the source org
does NOT undo the reassignment; season/grade/game moves and redirects have
no built-in undo in this first cut. A merged (collided) player DOES have a
real undo via the existing per-player `undo_merge`.

The source club's side of each game (`home_org_id`/`away_org_id`) moves to the
target too (`move_game_sides`), or a fixture a third club synced first stops
counting for the merged players. NOT handled: a match where the two merging
clubs played EACH OTHER. It counts through the target's own side; the source's
side keeps the source id, so the row never says one club was both teams.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Organisation, User


# Which side of a synced game each club was on. A game another BetterCricket club synced
# first hangs off THAT club's grade, so these two columns are the only thing saying the
# merged club played in it (`club_grades.club_game_sql`). Left on the source club, the game
# drops out of every player's figures (Oak Park St Francis de Sales, Dec 2026: the St
# Francis games Craigieburn had synced first).
#
# A game the two clubs played against EACH OTHER already counts through the target's own
# side. Its other side is left as it is, or the row would say we were both teams.
_SOURCE_SIDE_GAMES = """
    SELECT g.id::text AS id,
           CASE WHEN g.home_org_id = CAST(:src AS UUID) THEN 'home' ELSE 'away' END AS side
      FROM games g
     WHERE (g.home_org_id = CAST(:src AS UUID)
            AND g.away_org_id IS DISTINCT FROM CAST(:tgt AS UUID))
        OR (g.away_org_id = CAST(:src AS UUID)
            AND g.home_org_id IS DISTINCT FROM CAST(:tgt AS UUID))
"""


async def move_game_sides(db: AsyncSession, source_org_id, target_org_id) -> list[dict]:
    """Put the target club on the side of every game the source club played.

    Returns ``[{"id", "side"}]`` for the games moved, which is what
    :func:`restore_game_sides` needs to put them back. Never commits.
    """
    rows = [dict(r) for r in (await db.execute(
        text(_SOURCE_SIDE_GAMES),
        {"src": str(source_org_id), "tgt": str(target_org_id)})).mappings()]
    await _set_sides(db, rows, source_org_id, target_org_id)
    return rows


async def restore_game_sides(db: AsyncSession, rows: list[dict], source_org_id, target_org_id) -> int:
    """Undo :func:`move_game_sides`. A side something else has since changed is left alone."""
    return await _set_sides(db, rows, target_org_id, source_org_id)


async def _set_sides(db: AsyncSession, rows: list[dict], old, new) -> int:
    moved = 0
    for side in ("home", "away"):
        ids = [r["id"] for r in rows if r["side"] == side]
        if ids:
            res = await db.execute(text(
                f"UPDATE games SET {side}_org_id = CAST(:new AS UUID)"
                f" WHERE id = ANY(CAST(:ids AS uuid[])) AND {side}_org_id = CAST(:old AS UUID)"),
                {"new": str(new), "old": str(old), "ids": ids})
            moved += res.rowcount or 0
    return moved


async def merge_organisation(
    db: AsyncSession,
    source_org_id: uuid.UUID,
    target_org_id: uuid.UUID,
    current_user: User,
) -> dict:
    if source_org_id == target_org_id:
        raise ValueError("Cannot merge an organisation into itself")

    source_org = await db.get(Organisation, source_org_id)
    target_org = await db.get(Organisation, target_org_id)
    if not source_org or not target_org:
        raise ValueError("Both organisations must exist")
    # Read once, up front. A refused player merge below rolls the session
    # back, which expires every loaded object, and reading an expired
    # attribute afterwards is lazy IO (MissingGreenlet, a bare 500).
    source_org_name = source_org.name
    user_id = current_user.id

    counts = {
        "seasons_moved": 0, "seasons_merged": 0,
        "grades_moved": 0, "grades_merged": 0,
        "games_repointed": 0, "game_sides_moved": 0,
        "players_moved": 0, "players_merged": 0,
        "season_stats_repointed": 0, "grade_stats_repointed": 0,
        "manual_games_moved": 0,
        "members_unlinked": 0,
    }

    # ── Seasons ──────────────────────────────────────────────────────────
    # season_redirect[source_season_id] = target_season_id, only populated
    # when the season was MERGED (collision) rather than moved in place.
    season_redirect: dict[uuid.UUID, uuid.UUID] = {}
    source_seasons = (await db.execute(
        text("SELECT id, grassroots_id FROM seasons WHERE organisation_id = :oid"),
        {"oid": str(source_org_id)},
    )).all()
    for sid, grassroots_id in source_seasons:
        target_match = None
        if grassroots_id:
            target_match = (await db.execute(
                text(
                    "SELECT id FROM seasons WHERE organisation_id = :oid AND grassroots_id = :gid LIMIT 1"
                ),
                {"oid": str(target_org_id), "gid": grassroots_id},
            )).scalar_one_or_none()
        if target_match:
            season_redirect[sid] = target_match
            counts["seasons_merged"] += 1
        else:
            await db.execute(
                text("UPDATE seasons SET organisation_id = :tid WHERE id = :sid"),
                {"tid": str(target_org_id), "sid": str(sid)},
            )
            counts["seasons_moved"] += 1

    # ── Grades ───────────────────────────────────────────────────────────
    # grade_redirect[source_grade_id] = target_grade_id, only populated when
    # the grade was MERGED (collision) rather than moved in place.
    grade_redirect: dict[uuid.UUID, uuid.UUID] = {}
    source_grades = (await db.execute(
        text("SELECT id, season_id, grassroots_id FROM grades WHERE season_id = ANY(:sids)"),
        {"sids": [sid for sid, _ in source_seasons]},
    )).all()
    for gid, season_id, grassroots_id in source_grades:
        effective_season_id = season_redirect.get(season_id, season_id)
        target_match = None
        if grassroots_id:
            target_match = (await db.execute(
                text(
                    "SELECT id FROM grades WHERE season_id = :sid AND grassroots_id = :gid LIMIT 1"
                ),
                {"sid": str(effective_season_id), "gid": grassroots_id},
            )).scalar_one_or_none()
        if target_match:
            grade_redirect[gid] = target_match
            counts["grades_merged"] += 1
        else:
            await db.execute(
                text("UPDATE grades SET season_id = :sid WHERE id = :gid"),
                {"sid": str(effective_season_id), "gid": str(gid)},
            )
            counts["grades_moved"] += 1

    # ── Games ────────────────────────────────────────────────────────────
    # Only grades that were MERGED (collision) need their games repointed —
    # a MOVED grade keeps its own id, so games under it are already
    # correctly parented via the grade's now-updated season_id chain.
    # games.id is a global PK (the raw CA match GUID); this UPDATEs the
    # EXISTING row's grade_id in place, it never creates or collides a row.
    for source_grade_id, target_grade_id in grade_redirect.items():
        result = await db.execute(
            text("UPDATE games SET grade_id = :tgid WHERE grade_id = :sgid"),
            {"tgid": str(target_grade_id), "sgid": str(source_grade_id)},
        )
        counts["games_repointed"] += result.rowcount or 0

    counts["game_sides_moved"] = len(await move_game_sides(db, source_org_id, target_org_id))

    # ── Leaf per-player-season stats ────────────────────────────────────────
    # player_season_stats / player_season_grade_stats reference season_id (and
    # grade_id) directly by FK — NOT via the game/grade chain — so a MERGED
    # (collided) season or grade leaves these rows silently pointing at the
    # OLD source-org season/grade row forever: it's never deleted (only a
    # MOVED season/grade updates its own organisation_id in place; a MERGED
    # one is left as-is, only recorded in season_redirect/grade_redirect for
    # the games repoint above). A player whose stats hang off a merged season
    # then has an org mismatch (their own organisation_id is now the target,
    # but their season's organisation_id is still the archived source) that
    # the cross-club-safety view (v_effective_player_season_stats) uses to
    # decide what's "theirs" — so the player's whole season of stats vanishes
    # from every view-based summary while remaining visible to any reader
    # that queries player_season_stats directly without checking the season's
    # org (e.g. a raw per-player analysis query). Must run before the Players
    # section below, since _merge_players_core reads/merges these rows by
    # season_id and needs the corrected value to detect a genuine same-season
    # collision (rather than silently duplicating a season under a stale id).
    if season_redirect:
        for source_season_id, target_season_id in season_redirect.items():
            result = await db.execute(
                text("""
                    UPDATE player_season_stats pss
                    SET season_id = :tid
                    FROM players p
                    WHERE pss.player_id = p.id
                      AND p.organisation_id = :source_org_id
                      AND pss.season_id = :sid
                """),
                {"tid": str(target_season_id), "sid": str(source_season_id), "source_org_id": str(source_org_id)},
            )
            counts["season_stats_repointed"] += result.rowcount or 0
            await db.execute(
                text("""
                    UPDATE player_season_grade_stats pgs
                    SET season_id = :tid
                    FROM players p
                    WHERE pgs.player_id = p.id
                      AND p.organisation_id = :source_org_id
                      AND pgs.season_id = :sid
                """),
                {"tid": str(target_season_id), "sid": str(source_season_id), "source_org_id": str(source_org_id)},
            )
    if grade_redirect:
        for source_grade_id, target_grade_id in grade_redirect.items():
            result = await db.execute(
                text("""
                    UPDATE player_season_grade_stats pgs
                    SET grade_id = :tid
                    FROM players p
                    WHERE pgs.player_id = p.id
                      AND p.organisation_id = :source_org_id
                      AND pgs.grade_id = :gid
                """),
                {"tid": str(target_grade_id), "gid": str(source_grade_id), "source_org_id": str(source_org_id)},
            )
            counts["grade_stats_repointed"] += result.rowcount or 0

    # ── Manual (photo-upload / hand-typed) games ─────────────────────────────
    # manual_games carries organisation_id/season_id/grade_id directly (it
    # isn't reached via grades → games at all), so it needs the same move +
    # redirect treatment as the synced Games above or it's silently orphaned
    # under the archived source org forever.
    source_manual_games = (await db.execute(
        text("SELECT id, season_id, grade_id FROM manual_games WHERE organisation_id = :oid"),
        {"oid": str(source_org_id)},
    )).all()
    for mgid, season_id, grade_id in source_manual_games:
        effective_season_id = season_redirect.get(season_id, season_id)
        effective_grade_id = grade_redirect.get(grade_id, grade_id) if grade_id else None
        await db.execute(
            text(
                "UPDATE manual_games SET organisation_id = :tid, season_id = :sid, grade_id = :gid WHERE id = :mgid"
            ),
            {"tid": str(target_org_id), "sid": str(effective_season_id), "gid": str(effective_grade_id) if effective_grade_id else None, "mgid": str(mgid)},
        )
        counts["manual_games_moved"] += 1

    # ── The source club's member rows ───────────────────────────────────
    # fee_members has a same-club foreign key, (organisation_id, player_id)
    # onto players (organisation_id, id), with no ON UPDATE action. Moving a
    # linked player to the target club therefore fails while the source
    # club's member row still points at it: the second 500 on Monash into
    # Monash Morrow. The member rows (fees, contacts, notes) are the source
    # club's own and stay on it, untouched but for the player link, which
    # is cleared here. Each cleared pair goes into the audit entry below so
    # it can be put back.
    unlinked_members = [
        {"member_id": str(mid), "player_id": str(pid)}
        for mid, pid in (await db.execute(
            text("""
                UPDATE fee_members fm SET player_id = NULL
                FROM players p
                WHERE fm.player_id = p.id
                  AND fm.organisation_id = :oid
                  AND p.organisation_id = :oid
                RETURNING fm.id, p.id
            """),
            {"oid": str(source_org_id)},
        )).all()
    ]
    counts["members_unlinked"] = len(unlinked_members)

    # Make the season, grade and game work durable before the player loop.
    # _merge_players_core commits on success and rolls back on a conflict, so
    # without this the first refused pair threw all of the above away.
    await db.commit()

    # ── Players ──────────────────────────────────────────────────────────
    from app.routers import admin as admin_router

    # _merge_players_core commits internally on every call (existing
    # behaviour, unchanged here) — so a club merge with several colliding
    # players is NOT one atomic transaction; the season/grade/game work above
    # is committed just before this loop. That's an accepted
    # trade-off for reusing the real, already-battle-tested dedup/undo logic
    # rather than re-deriving it (see module docstring). To stop one bad
    # pair from aborting the WHOLE merge, a per-player conflict is caught and
    # skipped (left re-homed under the target org, unmerged, for manual
    # reconciliation via the ordinary Merge Players tool) rather than raising.
    skipped_player_conflicts: list[dict] = []

    # A player of the source club can share an identity with a player of the
    # target club three ways, and each is unique per club:
    #   grassroots_id           the Cricket Australia participant GUID
    #   playhq_id               the PlayHQ participant id
    #   cricketstatz_player_id  an id from a CricketStatz file
    # The first two name the same real person, so either one is a match and
    # the pair is merged. A CricketStatz id is local to the file it came from,
    # so it is not a match; a clash only means the moved player cannot keep it.
    # Moving a row into the target with any of these still set to a value the
    # target holds breaks the unique constraint, which is what made merging two
    # clubs with shared players (Monash into Monash Morrow) a bare 500.
    rehome_sql = text("""
        UPDATE players p SET
            organisation_id = :tid,
            grassroots_id = CASE WHEN :null_gid THEN NULL ELSE p.grassroots_id END,
            playhq_id = CASE WHEN EXISTS (
                SELECT 1 FROM players t
                WHERE t.organisation_id = :tid AND t.playhq_id = p.playhq_id AND t.id <> p.id
            ) THEN NULL ELSE p.playhq_id END,
            cricketstatz_player_id = CASE WHEN EXISTS (
                SELECT 1 FROM players t
                WHERE t.organisation_id = :tid
                  AND t.cricketstatz_player_id = p.cricketstatz_player_id AND t.id <> p.id
            ) THEN NULL ELSE p.cricketstatz_player_id END
        WHERE p.id = :pid
    """)

    source_players = (await db.execute(
        text("SELECT id, grassroots_id, playhq_id FROM players WHERE organisation_id = :oid"),
        {"oid": str(source_org_id)},
    )).all()
    for pid, grassroots_id, playhq_id in source_players:
        target_match = None
        if grassroots_id:
            target_match = (await db.execute(
                text(
                    "SELECT id FROM players WHERE organisation_id = :oid AND grassroots_id = :gid LIMIT 1"
                ),
                {"oid": str(target_org_id), "gid": grassroots_id},
            )).scalar_one_or_none()
        if not target_match and playhq_id:
            target_match = (await db.execute(
                text(
                    "SELECT id FROM players WHERE organisation_id = :oid AND playhq_id = :phq LIMIT 1"
                ),
                {"oid": str(target_org_id), "phq": playhq_id},
            )).scalar_one_or_none()
        if target_match:
            # Commit the plain moves made so far: a refused pair below rolls
            # the session back, and would put those players back under the
            # source club too.
            await db.commit()
            # _merge_players_core requires both players already in the SAME
            # org, so re-home the source player into the target org first.
            # grassroots_id is cleared (the keeper holds it), and the PlayHQ and
            # CricketStatz ids are cleared where the target already holds them,
            # so the move can't trip a per-club unique key against the very row
            # it is about to be merged into.
            await db.execute(rehome_sql, {"tid": str(target_org_id), "pid": str(pid), "null_gid": True})
            try:
                await admin_router._merge_players_core(db, target_match, pid, target_org_id, current_user)
                counts["players_merged"] += 1
            except HTTPException as exc:
                # The pair merge rolled the session back, re-home included.
                # Re-home again and commit, so the player is left under the
                # target club, unmerged, for the ordinary Merge Players tool,
                # rather than stranded under a club that is about to be archived.
                await db.execute(rehome_sql, {"tid": str(target_org_id), "pid": str(pid), "null_gid": True})
                await db.commit()
                # The next pair merge reads current_user.id, expired by that rollback.
                await db.refresh(current_user)
                skipped_player_conflicts.append({
                    "source_player_id": str(pid),
                    "target_player_id": str(target_match),
                    "detail": exc.detail,
                })
        else:
            await db.execute(rehome_sql, {"tid": str(target_org_id), "pid": str(pid), "null_gid": False})
            counts["players_moved"] += 1

    # ── Archive the source org ──────────────────────────────────────────
    await db.execute(
        text("UPDATE organisations SET archived_at = :at WHERE id = :oid"),
        {"at": datetime.now(timezone.utc), "oid": str(source_org_id)},
    )
    await db.execute(
        text("UPDATE users SET active_club_id = NULL WHERE active_club_id = :oid"),
        {"oid": str(source_org_id)},
    )

    await db.execute(
        text("""
            INSERT INTO org_merge_logs (
                source_org_id, source_org_name, target_org_id, performed_by_user_id,
                seasons_moved, seasons_merged, grades_moved, grades_merged,
                games_repointed, players_moved, players_merged
            ) VALUES (
                :source_org_id, :source_org_name, :target_org_id, :performed_by_user_id,
                :seasons_moved, :seasons_merged, :grades_moved, :grades_merged,
                :games_repointed, :players_moved, :players_merged
            )
        """),
        {
            "source_org_id": str(source_org_id),
            "source_org_name": source_org_name,
            "target_org_id": str(target_org_id),
            "performed_by_user_id": str(user_id),
            **counts,
        },
    )

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=target_org_id, user_id=user_id,
        action="merge_organisation", target_type="organisation", target_id=str(target_org_id),
        details={
            "source_org": {"id": str(source_org_id), "name": source_org_name}, **counts,
            "unlinked_members": unlinked_members,
        },
    )

    await db.commit()
    return {
        "source_org_id": str(source_org_id),
        "source_org_name": source_org_name,
        "target_org_id": str(target_org_id),
        **counts,
        "skipped_player_conflicts": skipped_player_conflicts,
    }


async def repair_organisation_merge_stats(
    db: AsyncSession, org_id: uuid.UUID, current_user: User,
) -> dict:
    """Retroactively fix the orphaned-season/grade-stats bug for a club that
    was already merged via `merge_organisation` before that repoint existed
    (or for any other reason ended up with this exact shape of stale row).

    Finds every `player_season_stats` / `player_season_grade_stats` row for a
    player CURRENTLY in `org_id` whose season (or grade) belongs to a
    DIFFERENT organisation — the state `merge_organisation` used to leave
    behind for a MERGED (collided) season/grade, since only the games repoint
    used the redirect; these per-player stat rows were never touched, so they
    silently point at the old, now-archived source org's season/grade forever
    and vanish from every view that checks the season's own org (while
    remaining visible to a raw, non-scoped reader — the exact "stats show in
    one tab but not another" symptom this repairs).

    Repointed via `grassroots_id` (the shared CA season/grade GUID) — the
    same identity `merge_organisation`/a live sync already use. A row with no
    same-GUID counterpart under `org_id` is left alone and reported (nothing
    to redirect it onto; needs a manual look). Idempotent — running it again
    finds nothing left to fix. Safe on a club that was never merged (no-op).
    """
    counts = {"season_stats_repointed": 0, "season_stats_deduped": 0,
              "grade_stats_repointed": 0, "grade_stats_deduped": 0}
    unresolved: list[dict] = []

    # ── player_season_stats ─────────────────────────────────────────────────
    orphan_pss = (await db.execute(
        text("""
            SELECT pss.id, pss.player_id, pss.season_id, s.grassroots_id
            FROM player_season_stats pss
            JOIN players p ON p.id = pss.player_id
            JOIN seasons s ON s.id = pss.season_id
            WHERE p.organisation_id = :oid AND s.organisation_id <> :oid
        """),
        {"oid": str(org_id)},
    )).all()
    for pss_id, player_id, old_season_id, grassroots_id in orphan_pss:
        target_season_id = None
        if grassroots_id:
            target_season_id = (await db.execute(
                text("SELECT id FROM seasons WHERE organisation_id = :oid AND grassroots_id = :gid LIMIT 1"),
                {"oid": str(org_id), "gid": grassroots_id},
            )).scalar_one_or_none()
        if not target_season_id:
            unresolved.append({"table": "player_season_stats", "id": pss_id, "player_id": str(player_id)})
            continue
        clash = (await db.execute(
            text("SELECT 1 FROM player_season_stats WHERE player_id = :pid AND season_id = :sid"),
            {"pid": str(player_id), "sid": str(target_season_id)},
        )).scalar_one_or_none()
        if clash:
            # A proper row for the corrected season already exists (e.g. a
            # regular sync since re-created it) — the orphan is now a stale
            # duplicate of already-correct data, not new information.
            await db.execute(text("DELETE FROM player_season_stats WHERE id = :id"), {"id": pss_id})
            counts["season_stats_deduped"] += 1
        else:
            await db.execute(
                text("UPDATE player_season_stats SET season_id = :sid WHERE id = :id"),
                {"sid": str(target_season_id), "id": pss_id},
            )
            counts["season_stats_repointed"] += 1

    # ── player_season_grade_stats ───────────────────────────────────────────
    orphan_pgs = (await db.execute(
        text("""
            SELECT pgs.id, pgs.player_id, pgs.season_id, pgs.grade_id,
                   s.grassroots_id AS season_gid, gr.grassroots_id AS grade_gid,
                   (s.organisation_id <> :oid) AS season_wrong,
                   (grs.organisation_id <> :oid) AS grade_wrong
            FROM player_season_grade_stats pgs
            JOIN players p ON p.id = pgs.player_id
            JOIN seasons s ON s.id = pgs.season_id
            JOIN grades gr ON gr.id = pgs.grade_id
            JOIN seasons grs ON grs.id = gr.season_id
            WHERE p.organisation_id = :oid
              AND (s.organisation_id <> :oid OR grs.organisation_id <> :oid)
        """),
        {"oid": str(org_id)},
    )).all()
    for pgs_id, player_id, old_season_id, old_grade_id, season_gid, grade_gid, season_wrong, grade_wrong in orphan_pgs:
        target_season_id = old_season_id
        if season_wrong:
            target_season_id = None
            if season_gid:
                target_season_id = (await db.execute(
                    text("SELECT id FROM seasons WHERE organisation_id = :oid AND grassroots_id = :gid LIMIT 1"),
                    {"oid": str(org_id), "gid": season_gid},
                )).scalar_one_or_none()
        target_grade_id = old_grade_id
        if grade_wrong and target_season_id:
            target_grade_id = None
            if grade_gid:
                target_grade_id = (await db.execute(
                    text("SELECT id FROM grades WHERE season_id = :sid AND grassroots_id = :gid LIMIT 1"),
                    {"sid": str(target_season_id), "gid": grade_gid},
                )).scalar_one_or_none()
        if not target_season_id or not target_grade_id:
            unresolved.append({"table": "player_season_grade_stats", "id": pgs_id, "player_id": str(player_id)})
            continue
        clash = (await db.execute(
            text(
                "SELECT 1 FROM player_season_grade_stats "
                "WHERE player_id = :pid AND season_id = :sid AND grade_id = :gid"
            ),
            {"pid": str(player_id), "sid": str(target_season_id), "gid": str(target_grade_id)},
        )).scalar_one_or_none()
        if clash:
            await db.execute(text("DELETE FROM player_season_grade_stats WHERE id = :id"), {"id": pgs_id})
            counts["grade_stats_deduped"] += 1
        else:
            await db.execute(
                text("UPDATE player_season_grade_stats SET season_id = :sid, grade_id = :gid WHERE id = :id"),
                {"sid": str(target_season_id), "gid": str(target_grade_id), "id": pgs_id},
            )
            counts["grade_stats_repointed"] += 1

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=org_id, user_id=current_user.id,
        action="repair_organisation_merge_stats", target_type="organisation", target_id=str(org_id),
        details={**counts, "unresolved": len(unresolved)},
    )

    await db.commit()
    return {"organisation_id": str(org_id), **counts, "unresolved": unresolved}
