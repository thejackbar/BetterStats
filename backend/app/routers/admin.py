from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, text
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel
import uuid
import re
import json
import logging
from difflib import SequenceMatcher

from app.auth.capabilities import (
    MANAGE_MANUAL_ENTRIES, MANAGE_MERGES, MANAGE_PLAYERS, MANAGE_SOCIAL, require_any_cap, require_cap,
)  # route gates added by the access audit
from app.services.session_safety import rollback_keeping

log = logging.getLogger(__name__)

from app.services.grassroots_scores_client import get_match_scorecard

from app.models.db import (
    Player, PlayerSeasonStats, BattingInnings, BowlingSpell,
    FieldingStat, FallOfWicket, Partnership, Milestone, User, Organisation, get_db,
    ImportedStat,
)
from app.routers.auth import get_current_user, get_current_club
from app.auth.capabilities import require_cap, MANAGE_MERGES
from app.services.grade_labels import (
    GRADE_CATEGORIES, MATCH_FORMATS, format_from_match_type, normalise_category,
    normalise_format, suggest_categories, suggest_category, suggest_formats,
)
# The historical-import matcher already knows how to split a name into its parts
# and decide whether two sets of middle initials could belong to one person.
# Reused rather than copied so the two never disagree about what a name is.
from app.services.import_ingest import _name_parts, _middles_compatible, is_short_form
from app.services.player_aliases import seed_alias_on_rename
from app.services import junior_hiding
from app.services import public_cache
from app.services import merge_carry
from app.services import merge_profile
from app.services import merge_safety
from app.services import merge_figures
from app.services import grade_duplicates
from app.services.import_reconcile import reconcile_imported_totals
from app.auth.modules import require_module

router = APIRouter(prefix="/admin", tags=["admin"])


def _normalise(name: str) -> str:
    """Normalise 'Last, First' → 'first last' and strip extra spaces for comparison.

    Splits on a bare comma rather than requiring the literal ", " substring, and
    strips each side before rejoining — a stray space before the comma ("Smith ,
    John") used to leave a trailing space baked into the key, so it silently
    failed to match a correctly-typed "Smith, John" and was missed as a
    duplicate here.
    """
    name = name.strip()
    if "," in name:
        parts = name.split(",", 1)
        name = f"{parts[1].strip()} {parts[0].strip()}".strip()
    return re.sub(r"\s+", " ", name).strip().lower()


_REDACTED_NAME_RE = re.compile(r"^\*+$")


def _is_redacted_name(name: str) -> bool:
    """CA redacts junior players' names in the feed as a run of asterisks
    (e.g. "********") — every redacted junior collapses to the same
    placeholder text, so two of them look like an exact-name duplicate even
    though they're unrelated kids. Never eligible for an automatic merge."""
    return bool(_REDACTED_NAME_RE.match((name or "").strip()))


async def _enrich_player(db: AsyncSession, p: Player) -> dict:
    """The card's identity. Its figures are zero here and filled for the whole list at once by
    `merge_figures.fill_figures`, which every caller runs next.

    This used to read the player's season rows and every synced batting innings (two queries per
    player, whole ORM rows loaded to be counted), and `fill_figures` then overwrote every one of
    those numbers. On a 1,500-player club that was about 1,500 wasted queries per rescan, and the
    Merge Duplicates screen rescans after every merge.
    """
    return {
        "id": str(p.id),
        "name": p.display_name,
        "playhq_id": p.playhq_id,
        "claimed": p.claimed,
        **merge_figures.empty_figures(),
    }


@router.get("/player-info", dependencies=[Depends(require_cap(MANAGE_MERGES))])
async def get_player_info(player_id: str, org_id: str, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    """Return enriched stats for a single player (used by manual merge UI)."""
    p = await db.get(Player, uuid.UUID(player_id))
    if not p or str(p.organisation_id) != org_id:
        raise HTTPException(status_code=404, detail="Player not found")
    card = await _enrich_player(db, p)
    await merge_figures.fill_figures(db, [card])
    return card


FUZZY_MERGE_THRESHOLD = 0.90
MAX_FUZZY_PAIRS = 500
MAX_VARIANT_PAIRS = 300


def _name_keys(p: Player) -> list[str]:
    """Every normalised name this player is known by — the raw synced ``name``
    plus, when it differs, the admin's ``display_name_override``.

    Detection used to group on ``name`` alone while the screen renders
    ``display_name``, so a renamed player was only ever compared under the name
    the sync wrote. Their duplicate then read as unlisted even though the two
    cards on screen said the same thing.
    """
    keys: list[str] = []
    for raw in (p.name, p.display_name_override):
        k = _normalise(raw or "")
        if k and k not in keys:
            keys.append(k)
    return keys


def _fuzzy_name_pairs(players: list, ignored: set) -> list:
    """Near-miss spelling pairs the exact-name grouping above can't see — e.g. a
    club's hand-kept 50-year stats sheet has "Taylor, Malcolm" in one season and
    a typo'd "Taylor, Malcom" in another, minting two player records that never
    share an exact normalised-name key. Blocked by the first character of the
    normalised name (same trick ``import_ingest.match_players`` uses) so this
    stays fast on a large roster. Returned separately from the exact-match pairs
    above and never bulk-mergeable — a spelling guess always needs a human to
    confirm it's the same person, not two genuinely different club members
    (e.g. "Steve"/"Steven" or "Brendan"/"Brendon" are often two different people).
    """
    blocks: dict[str, list] = {}
    for p in players:
        if _is_redacted_name(p.name):
            continue
        for key in _name_keys(p):
            blocks.setdefault(key[:1], []).append((p, key))

    # A player carrying a display-name override enters more than one block, so
    # the same pair can be scored twice under different spellings — keep the
    # strongest reading of the two rather than whichever was reached first.
    best: dict[tuple, tuple] = {}
    for block in blocks.values():
        for i in range(len(block)):
            p1, k1 = block[i]
            for j in range(i + 1, len(block)):
                p2, k2 = block[j]
                if p1.id == p2.id or k1 == k2 or abs(len(k1) - len(k2)) > 3:
                    continue
                # real_quick_ratio and quick_ratio are cheap upper bounds on ratio(), so a pair they
                # rule out could never have passed. Same pairs, a fraction of the full comparisons.
                sm = SequenceMatcher(None, k1, k2)
                if (sm.real_quick_ratio() < FUZZY_MERGE_THRESHOLD
                        or sm.quick_ratio() < FUZZY_MERGE_THRESHOLD):
                    continue
                ratio = sm.ratio()
                if ratio < FUZZY_MERGE_THRESHOLD:
                    continue
                pair_key = tuple(sorted([str(p1.id), str(p2.id)]))
                if pair_key in ignored:
                    continue
                if pair_key not in best or ratio > best[pair_key][0]:
                    best[pair_key] = (ratio, p1, p2)
    scored = sorted(best.values(), key=lambda t: t[0], reverse=True)
    return scored[:MAX_FUZZY_PAIRS]


def _first_name_link(f1: str, f2: str):
    """``(confidence, reason)`` when two given names could be one person's, else
    ``None``. Both names are assumed to already share a first letter.

    Deliberately narrow: a bare initial, or a short form that is a genuine
    prefix of the longer name. A nickname that is not a prefix ("Bob"/"Robert",
    "Bill"/"William") is NOT claimed here — it would need a curated list, and
    every entry on such a list is a judgement call that produces a confident
    wrong pair when it misses.
    """
    if f1 == f2:
        return (0.9, "same first name, middle initial differs")
    if len(f1) == 1 or len(f2) == 1:
        return (0.7, "one record has only an initial")
    # One rule for "short form", shared with the importers' pre-selection
    # (import_ingest.is_short_form), so the two screens cannot disagree.
    if is_short_form(f1, f2):
        return (0.8, "short form of the same first name")
    return None


def _name_variant_pairs(players: list, ignored: set, already: set) -> list:
    """Same surname, compatible first name and compatible middle initials —
    the duplicates full-string similarity structurally cannot see.

    "Brad K Mant" and "Mant, Bradley" are one person, but two differences stack
    (a short form AND a middle initial), and edit-distance degrades
    multiplicatively: each difference alone scores 0.86 and 0.90, together only
    0.78, well under ``FUZZY_MERGE_THRESHOLD``. Dropping that threshold far
    enough to catch it floods a 1,500-player roster with genuinely different
    people, so this compares the name's PARTS instead of the whole string.

    Blocked on (surname, first initial), which costs nothing: every rule in
    ``_first_name_link`` already requires the first letter to agree.

    Never bulk-mergeable. A surname and one initial is not a unique identity —
    two brothers, or a father and son, are exactly this shape.
    """
    groups: dict[tuple, list] = {}
    for p in players:
        if _is_redacted_name(p.name):
            continue
        for key in _name_keys(p):
            parts = _name_parts(key)
            if not parts:
                continue
            first, last, middles = parts
            if len(last) < 2:
                continue
            groups.setdefault((last, first[0]), []).append((p, key, first, middles))

    best: dict[tuple, tuple] = {}
    for group in groups.values():
        for i in range(len(group)):
            p1, k1, f1, m1 = group[i]
            for j in range(i + 1, len(group)):
                p2, k2, f2, m2 = group[j]
                if p1.id == p2.id or k1 == k2:
                    continue
                pair_key = tuple(sorted([str(p1.id), str(p2.id)]))
                if pair_key in ignored or pair_key in already:
                    continue
                link = _first_name_link(f1, f2)
                if not link or not _middles_compatible(m1, m2):
                    continue
                conf, reason = link
                if pair_key not in best or conf > best[pair_key][0]:
                    best[pair_key] = (conf, reason, p1, p2)
    scored = sorted(best.values(), key=lambda t: t[0], reverse=True)
    return scored[:MAX_VARIANT_PAIRS]


@router.get("/merge-candidates", dependencies=[Depends(require_cap(MANAGE_MERGES))])
async def get_merge_candidates(org_id: str, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    """Return pairs of players within an org that look like duplicates.

    Three tiers, tagged so the screen can treat them differently:
    ``exact`` (identical normalised names, safe for Bulk Approve), ``fuzzy``
    (a near-miss spelling, e.g. Malcolm/Malcom) and ``name_variant`` (same
    surname, a short form or initial standing in for the first name). Only
    ``exact`` is ever bulk-mergeable; the other two always need a human to
    confirm it is one person.
    """
    result = await db.execute(
        select(Player).where(Player.organisation_id == uuid.UUID(org_id))
    )
    players = result.scalars().all()

    # Load permanently ignored pairs for this org
    ignored_res = await db.execute(
        text("SELECT player_a_id::text, player_b_id::text FROM merge_pair_ignores WHERE org_id = :org_id"),
        {"org_id": org_id},
    )
    ignored = {(r.player_a_id, r.player_b_id) for r in ignored_res.mappings().all()}

    # Enriching a player costs two queries, and the tiers below overlap on the
    # same people — cache per player so a player in several pairs is read once.
    enriched_cache: dict = {}

    async def enrich(p: Player) -> dict:
        if p.id not in enriched_cache:
            enriched_cache[p.id] = await _enrich_player(db, p)
        return enriched_cache[p.id]

    # Group by normalised name. A player with a display-name override is filed
    # under both spellings, so `emitted` stops one pair being listed twice.
    groups: dict[str, list[Player]] = {}
    for p in players:
        for key in _name_keys(p):
            groups.setdefault(key, []).append(p)

    candidate_pairs = []
    emitted: set = set()
    for key, group in groups.items():
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                p1, p2 = group[i], group[j]
                if p1.id == p2.id:
                    continue
                pair_key = tuple(sorted([str(p1.id), str(p2.id)]))
                if pair_key in ignored or pair_key in emitted:
                    continue
                emitted.add(pair_key)
                a, b = await enrich(p1), await enrich(p2)
                # Both records have a game on the same date, in different games: two people who
                # share a name, not one person twice (services/merge_safety). Never Bulk Approve.
                clash = await merge_safety.same_day_clash_dates(db, p1.id, p2.id)
                candidate_pairs.append({
                    "kind": "exact",
                    "normalised_name": key,
                    "redacted": _is_redacted_name(p1.name) or _is_redacted_name(p2.name),
                    "same_day_clash": len(clash),
                    "same_day_clash_message": merge_safety.clash_message(clash) if clash else None,
                    "player_a": a,
                    "player_b": b,
                })

    for ratio, p1, p2 in _fuzzy_name_pairs(players, ignored):
        pair_key = tuple(sorted([str(p1.id), str(p2.id)]))
        if pair_key in emitted:
            continue
        emitted.add(pair_key)
        a, b = await enrich(p1), await enrich(p2)
        candidate_pairs.append({
            "kind": "fuzzy",
            "confidence": round(ratio, 2),
            "normalised_name": None,
            "redacted": False,
            "player_a": a,
            "player_b": b,
        })

    for conf, reason, p1, p2 in _name_variant_pairs(players, ignored, emitted):
        pair_key = tuple(sorted([str(p1.id), str(p2.id)]))
        emitted.add(pair_key)
        a, b = await enrich(p1), await enrich(p2)
        candidate_pairs.append({
            "kind": "name_variant",
            "confidence": conf,
            "reason": reason,
            "normalised_name": None,
            "redacted": False,
            "player_a": a,
            "player_b": b,
        })

    # The cards count what the profile counts (scorebook games included), for the whole list in a few
    # queries. A player in several pairs is one dict, so it is filled once.
    await merge_figures.fill_figures(db, enriched_cache.values())
    return candidate_pairs


class IgnorePairRequest(BaseModel):
    player_a_id: str
    player_b_id: str
    org_id: str


@router.post("/ignore-pair")
async def ignore_pair(req: IgnorePairRequest, db: AsyncSession = Depends(get_db), _: User = Depends(require_cap(MANAGE_MERGES))):
    """Permanently suppress a suggested duplicate pair."""
    a, b = sorted([req.player_a_id, req.player_b_id])
    await db.execute(
        text("""
            INSERT INTO merge_pair_ignores (org_id, player_a_id, player_b_id)
            VALUES (:org_id, :a, :b)
            ON CONFLICT (org_id, player_a_id, player_b_id) DO NOTHING
        """),
        {"org_id": req.org_id, "a": a, "b": b},
    )
    await db.commit()
    return {"status": "ignored"}


@router.get("/merge-history", dependencies=[Depends(require_cap(MANAGE_MERGES))])
async def get_merge_history(org_id: str, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    """Return recent merges for an org that can be undone."""
    rows = await db.execute(
        text("""
            SELECT id, merged_at, keep_player_id, keep_player_name,
                   removed_player_id, removed_player_name, undone_at
            FROM merge_logs
            WHERE org_id = :org_id
            ORDER BY merged_at DESC
            LIMIT 2000
        """),
        {"org_id": org_id},
    )
    return [
        {
            "id": r.id,
            "merged_at": r.merged_at.isoformat() if r.merged_at else None,
            "keep_player_id": str(r.keep_player_id),
            "keep_player_name": r.keep_player_name,
            "removed_player_id": str(r.removed_player_id),
            "removed_player_name": r.removed_player_name,
            "undone": r.undone_at is not None,
        }
        for r in rows.mappings().all()
    ]


class MergeRequest(BaseModel):
    keep_player_id: str
    remove_player_id: str
    org_id: str
    # Set by the screen after the admin has read the same-day warning (services/merge_safety).
    confirm_same_day_clash: bool = False


async def _merge_players_core(
    db: AsyncSession, keep_id: uuid.UUID, remove_id: uuid.UUID, org_id: uuid.UUID, current_user: User,
) -> dict:
    """Merge remove_player into keep_player, reassigning all records. Shared by
    the single-pair endpoint and the bulk-approve endpoint below."""
    keep = await db.get(Player, keep_id)
    remove = await db.get(Player, remove_id)

    if not keep or not remove:
        raise HTTPException(status_code=404, detail="Player not found")
    if keep.organisation_id != org_id or remove.organisation_id != org_id:
        raise HTTPException(status_code=400, detail="Players must belong to the specified organisation")
    if keep_id == remove_id:
        raise HTTPException(status_code=400, detail="Cannot merge a player with itself")

    # A person's request to be removed from the public site (migration 316) is
    # on the row that is about to be deleted. Carry it to the keeper first, or
    # merging a duplicate quietly puts them back on the site. The keeper's own
    # photos go too: they may be the same person's.
    from app.services import player_privacy
    if player_privacy.is_privacy_hidden(remove) and not player_privacy.is_privacy_hidden(keep):
        await player_privacy.hide_at_request(
            db, keep,
            by=remove.privacy_hidden_by or "merge",
            reason=(remove.privacy_hidden_reason or "") + " (carried over from a merged duplicate)",
        )

    # --- Collect IDs before making changes (for undo log) ---
    def _ids(rows) -> list:
        return [r.id for r in rows]

    try:
        batting_rows = (await db.execute(select(BattingInnings).where(BattingInnings.player_id == remove_id))).scalars().all()
        bowling_rows = (await db.execute(select(BowlingSpell).where(BowlingSpell.player_id == remove_id))).scalars().all()
        fielding_rows = (await db.execute(select(FieldingStat).where(FieldingStat.player_id == remove_id))).scalars().all()
        fow_rows = (await db.execute(select(FallOfWicket).where(FallOfWicket.player_id == remove_id))).scalars().all()
        batter1_rows = (await db.execute(select(Partnership).where(Partnership.batter1_id == remove_id))).scalars().all()
        batter2_rows = (await db.execute(select(Partnership).where(Partnership.batter2_id == remove_id))).scalars().all()
        milestone_rows = (await db.execute(select(Milestone).where(Milestone.player_id == remove_id))).scalars().all()

        # imported_stats (BetterImport's uploaded truth) FKs to players with
        # ON DELETE CASCADE. It was never reassigned here, so merging a player
        # created by a historical stats import (see routers/imports.py::commit
        # — a name that didn't match the existing roster mints a brand-new
        # Player) silently destroyed their entire imported career the moment
        # the removed player row was deleted, with nothing logged for undo.
        # Same class of bug this function already fixed once for
        # bowler_wickets/grade_stats/appearances — see the merge_logs comment
        # in main.py's lifespan.
        remove_imported_res = await db.execute(select(ImportedStat).where(ImportedStat.player_id == remove_id))
        remove_imported = remove_imported_res.scalars().all()
        keep_imported_res = await db.execute(select(ImportedStat).where(ImportedStat.player_id == keep_id))
        keep_imported_keys = {
            (s.scope, s.season_id, s.grade_label, s.is_prior_bucket) for s in keep_imported_res.scalars().all()
        }
        moved_imported_ids = []
        for s in remove_imported:
            key = (s.scope, s.season_id, s.grade_label, s.is_prior_bucket)
            if key in keep_imported_keys:
                # Same (scope, season, grade) cell already imported for keep —
                # a genuine duplicate upload. Drop the removed side rather than
                # risk double-counting; mirrors the PlayerSeasonStats collision
                # rule below.
                await db.execute(delete(ImportedStat).where(ImportedStat.id == s.id))
            else:
                await db.execute(update(ImportedStat).where(ImportedStat.id == s.id).values(player_id=keep_id))
                moved_imported_ids.append(s.id)

        # bowler_wickets is keyed on bowler_id (wicket-taker) and fielder_id
        # (catcher / run-out fielder). Both must follow the player or they're lost:
        # the FK is ON DELETE CASCADE / SET NULL, so deleting the removed player
        # used to silently drop these rows (the removed player's whole wicket-
        # dismissal record). Capture the surrogate ids for the undo log.
        bowler_wkt_ids = (await db.execute(
            text("SELECT id FROM bowler_wickets WHERE bowler_id = :rid"), {"rid": str(remove_id)}
        )).scalars().all()
        fielder_wkt_ids = (await db.execute(
            text("SELECT id FROM bowler_wickets WHERE fielder_id = :rid"), {"rid": str(remove_id)}
        )).scalars().all()

        remove_stats_res = await db.execute(select(PlayerSeasonStats).where(PlayerSeasonStats.player_id == remove_id))
        remove_stats = remove_stats_res.scalars().all()
        keep_stats_res = await db.execute(select(PlayerSeasonStats).where(PlayerSeasonStats.player_id == keep_id))
        keep_season_ids = {s.season_id for s in keep_stats_res.scalars().all()}

        moved_pss_ids = [s.id for s in remove_stats if s.season_id not in keep_season_ids]

        # --- batting_innings: de-duplicate before reassigning ----------------------
        # batting_innings has UNIQUE(game_id, innings_number, player_id) (migration
        # 030). When the two records are the same physical player (the cross-club
        # shared-GUID case — e.g. a uuid5 per-club id and the raw CA GUID), both can
        # hold a row for the same (game, innings). Blindly moving them onto keep
        # would violate that constraint → IntegrityError → a bare 500. So delete the
        # removed player's duplicate rows first, then move what's left. Mirrors the
        # player_season_stats handling below.
        colliding_bat_ids = (await db.execute(
            text(
                "SELECT r.id FROM batting_innings r "
                "JOIN batting_innings k "
                "  ON k.game_id = r.game_id AND k.innings_number = r.innings_number "
                "WHERE r.player_id = :rid AND k.player_id = :kid"
            ),
            {"rid": str(remove_id), "kid": str(keep_id)},
        )).scalars().all()
        if colliding_bat_ids:
            await db.execute(
                text("DELETE FROM batting_innings WHERE id = ANY(:ids)"),
                {"ids": list(colliding_bat_ids)},
            )
        _coll_bat = set(colliding_bat_ids)
        moved_bat_ids = [i for i in _ids(batting_rows) if i not in _coll_bat]

        # --- player_season_grade_stats: de-dup then reassign -----------------------
        # UNIQUE(player_id, season_id, grade_id); same collision shape. (Also
        # previously cascade-deleted with the removed player.)
        all_grade_stat_ids = (await db.execute(
            text("SELECT id FROM player_season_grade_stats WHERE player_id = :rid"), {"rid": str(remove_id)}
        )).scalars().all()
        colliding_grade_ids = (await db.execute(
            text(
                "SELECT r.id FROM player_season_grade_stats r "
                "JOIN player_season_grade_stats k "
                "  ON k.season_id = r.season_id AND k.grade_id = r.grade_id "
                "WHERE r.player_id = :rid AND k.player_id = :kid"
            ),
            {"rid": str(remove_id), "kid": str(keep_id)},
        )).scalars().all()
        if colliding_grade_ids:
            await db.execute(
                text("DELETE FROM player_season_grade_stats WHERE id = ANY(:ids)"),
                {"ids": list(colliding_grade_ids)},
            )
        _coll_grade = set(colliding_grade_ids)
        moved_grade_stat_ids = [i for i in all_grade_stat_ids if i not in _coll_grade]

        # --- game_appearances: de-dup (composite PK game_id, player_id) ------------
        # Record only the game_ids actually moved (where keep has no appearance yet)
        # so the undo can put them back, then drop the removed player's duplicates.
        moved_appearance_game_ids = (await db.execute(
            text(
                "SELECT ga.game_id FROM game_appearances ga "
                "WHERE ga.player_id = :rid AND NOT EXISTS ("
                "  SELECT 1 FROM game_appearances k WHERE k.player_id = :kid AND k.game_id = ga.game_id)"
            ),
            {"rid": str(remove_id), "kid": str(keep_id)},
        )).scalars().all()
        await db.execute(
            text(
                "DELETE FROM game_appearances ga USING game_appearances k "
                "WHERE ga.player_id = :rid AND k.player_id = :kid AND k.game_id = ga.game_id"
            ),
            {"rid": str(remove_id), "kid": str(keep_id)},
        )

        # --- Reassign game-level records ---
        await db.execute(update(BattingInnings).where(BattingInnings.player_id == remove_id).values(player_id=keep_id))
        await db.execute(update(BowlingSpell).where(BowlingSpell.player_id == remove_id).values(player_id=keep_id))
        await db.execute(update(FieldingStat).where(FieldingStat.player_id == remove_id).values(player_id=keep_id))
        await db.execute(update(FallOfWicket).where(FallOfWicket.player_id == remove_id).values(player_id=keep_id))
        await db.execute(update(Partnership).where(Partnership.batter1_id == remove_id).values(batter1_id=keep_id))
        await db.execute(update(Partnership).where(Partnership.batter2_id == remove_id).values(batter2_id=keep_id))
        await db.execute(update(Milestone).where(Milestone.player_id == remove_id).values(player_id=keep_id))
        await db.execute(text("UPDATE bowler_wickets SET bowler_id = :kid WHERE bowler_id = :rid"), {"kid": str(keep_id), "rid": str(remove_id)})
        await db.execute(text("UPDATE bowler_wickets SET fielder_id = :kid WHERE fielder_id = :rid"), {"kid": str(keep_id), "rid": str(remove_id)})
        await db.execute(text("UPDATE player_season_grade_stats SET player_id = :kid WHERE player_id = :rid"), {"kid": str(keep_id), "rid": str(remove_id)})
        await db.execute(text("UPDATE game_appearances SET player_id = :kid WHERE player_id = :rid"), {"kid": str(keep_id), "rid": str(remove_id)})

        # --- Vote collection rows (migrations 193, 267) ---
        # Both FKs are ON DELETE CASCADE, so without this reassignment deleting
        # the removed player would silently destroy their ballots and every vote
        # cast FOR them. De-dup first (one ballot per voter per fixture PER
        # MEDAL; one pick per player per ballot — both records are the same
        # physical person, so keep's row wins), then move the rest. Not recorded
        # in the undo log — an undone merge leaves votes attributed to the kept
        # player, which is still the same human and never loses a vote.
        #
        # The medal must be in the de-dup key or this drops a real ballot: the
        # same person voting for the Club Champion AND the Colts Medal on one
        # fixture holds two legitimate ballots, and matching on fixture alone
        # would delete one of them.
        await db.execute(
            text(
                "DELETE FROM vote_ballots r USING vote_ballots k "
                "WHERE r.voter_player_id = :rid AND k.voter_player_id = :kid "
                "AND k.fixture_id = r.fixture_id AND k.medal_id = r.medal_id"
            ),
            {"rid": str(remove_id), "kid": str(keep_id)},
        )
        await db.execute(
            text("UPDATE vote_ballots SET voter_player_id = :kid WHERE voter_player_id = :rid"),
            {"kid": str(keep_id), "rid": str(remove_id)},
        )
        await db.execute(
            text(
                "DELETE FROM vote_ballot_picks r USING vote_ballot_picks k "
                "WHERE r.player_id = :rid AND k.player_id = :kid AND k.ballot_id = r.ballot_id"
            ),
            {"rid": str(remove_id), "kid": str(keep_id)},
        )
        await db.execute(
            text("UPDATE vote_ballot_picks SET player_id = :kid WHERE player_id = :rid"),
            {"kid": str(keep_id), "rid": str(remove_id)},
        )

        # --- Handle PlayerSeasonStats ---
        for stat in remove_stats:
            if stat.season_id not in keep_season_ids:
                await db.execute(
                    update(PlayerSeasonStats).where(PlayerSeasonStats.id == stat.id).values(player_id=keep_id)
                )
            else:
                await db.execute(delete(PlayerSeasonStats).where(PlayerSeasonStats.id == stat.id))

        # --- Every other table that records what this player DID ---------------
        # The manual per-game tables (an uploaded scorecard, and every match a
        # CricketStatz import wrote), the manual adjustments, and the honour
        # board. All but the honour board are ON DELETE CASCADE, so before this
        # the removal below DELETED them outright — a merge silently destroyed
        # the removed record's whole imported career. See services/merge_carry.
        carried = await merge_carry.carry_rows(db, keep_id, remove_id, org_id)
        # A game the club marked as not played for the removed record is now the keeper's mark.
        from app.services import game_exclusions
        await game_exclusions.reapply(db, player_ids=[keep_id])

        # The person's own profile (photos, contact details, date of birth,
        # squad) is on the row about to be deleted. Fill what the keeper lacks.
        # A squad is a team of one club; after a club-to-club merge the removed
        # player's can be the other club's, which must not be pointed at.
        squad_is_ours = remove.squad_team_id is None or bool((await db.execute(
            text("SELECT 1 FROM teams WHERE id = :t AND organisation_id = :o"),
            {"t": str(remove.squad_team_id), "o": str(org_id)},
        )).scalar())
        profile_filled = merge_profile.carry_profile(
            keep, remove, skip=() if squad_is_ours else ("squad_team_id",))

        # Save data needed for undo log before player is deleted
        keep_original_playhq_id = keep.playhq_id
        removed_playhq_id = remove.playhq_id
        removed_cricketstatz_id = getattr(remove, "cricketstatz_player_id", None)
        removed_grassroots_id = remove.grassroots_id
        removed_name = remove.name
        removed_display_name = remove.display_name_override or remove.name

        # A merge is a rename in disguise from a live feed's point of view: the
        # removed player's name no longer has ANY row to resolve to once
        # they're gone, so a Play.Cricket team list or a scorecard still using
        # it would go from "matched via the normal fallback" to "unresolved"
        # the moment this merge lands. Seed it as an alias onto the kept
        # player — same mechanism a plain rename uses (services/player_aliases.py).
        await seed_alias_on_rename(db, org_id, keep_id, removed_display_name)

        # --- Delete remove player FIRST (avoids unique constraint violation on playhq_id) ---
        await db.execute(delete(Player).where(Player.id == remove_id))

        # --- Now safe to copy playhq_id to keep (remove is deleted in this transaction) ---
        if not keep.playhq_id and removed_playhq_id:
            keep.playhq_id = removed_playhq_id
        # A club's own player merged with an imported one takes the import's
        # identity, so a later CricketStatz run matches on the id rather than
        # the spelling. Only when the keeper has none — the column is uniquely
        # indexed per club, and two identities cannot sit on one row.
        if removed_cricketstatz_id and not getattr(keep, "cricketstatz_player_id", None):
            keep.cricketstatz_player_id = removed_cricketstatz_id

        # --- Write merge log ---
        await db.execute(
            text("""
                INSERT INTO merge_logs (
                    org_id, keep_player_id, keep_player_name,
                    removed_player_id, removed_player_name, removed_player_playhq_id,
                    keep_original_playhq_id,
                    moved_season_stat_ids, batting_innings_ids, bowling_spell_ids,
                    fielding_stat_ids, fall_of_wicket_ids,
                    batter1_partnership_ids, batter2_partnership_ids, milestone_ids,
                    bowler_wicket_ids, fielder_wicket_ids, grade_stat_ids, appearance_game_ids,
                    imported_stat_ids, carried_row_ids, removed_cricketstatz_player_id,
                    removed_player_grassroots_id
                ) VALUES (
                    :org_id, :keep_id, :keep_name,
                    :remove_id, :remove_name, :remove_playhq_id,
                    :keep_orig_playhq_id,
                    :pss_ids, :bat_ids, :bowl_ids,
                    :field_ids, :fow_ids,
                    :b1_ids, :b2_ids, :mil_ids,
                    :bw_ids, :fw_ids, :grade_ids, :appear_ids,
                    :imported_ids, CAST(:carried AS JSONB), :removed_cs_id,
                    :removed_gr_id
                )
            """),
            {
                "org_id": str(org_id),
                "keep_id": str(keep_id),
                "keep_name": keep.name,
                "remove_id": str(remove_id),
                "remove_name": removed_name,
                "remove_playhq_id": removed_playhq_id,
                "keep_orig_playhq_id": keep_original_playhq_id,
                "pss_ids": json.dumps(moved_pss_ids),
                "bat_ids": json.dumps(moved_bat_ids),
                "bowl_ids": json.dumps(_ids(bowling_rows)),
                "field_ids": json.dumps(_ids(fielding_rows)),
                "fow_ids": json.dumps(_ids(fow_rows)),
                "b1_ids": json.dumps(_ids(batter1_rows)),
                "b2_ids": json.dumps(_ids(batter2_rows)),
                "mil_ids": json.dumps(_ids(milestone_rows)),
                "bw_ids": json.dumps(list(bowler_wkt_ids)),
                "fw_ids": json.dumps(list(fielder_wkt_ids)),
                "grade_ids": json.dumps(moved_grade_stat_ids),
                "appear_ids": json.dumps([str(g) for g in moved_appearance_game_ids]),
                "imported_ids": json.dumps(moved_imported_ids),
                "carried": json.dumps(carried),
                "removed_cs_id": removed_cricketstatz_id,
                # '' says "it had none"; NULL is left for a merge from before the column.
                "removed_gr_id": removed_grassroots_id or "",
            },
        )

        from app.services.audit_log import log_activity
        await log_activity(
            db, org_id=org_id, user_id=current_user.id,
            action="merge_players", target_type="player", target_id=str(keep_id),
            details={
                "kept_player": {"id": str(keep_id), "name": keep.name},
                "removed_player": {"id": str(remove_id), "name": removed_name},
                "rows_moved": {
                    "season_stats": len(moved_pss_ids),
                    "batting": len(moved_bat_ids),
                    "bowling": len(_ids(bowling_rows)),
                    "fielding": len(_ids(fielding_rows)),
                    "bowler_wickets": len(bowler_wkt_ids),
                    "appearances": len(moved_appearance_game_ids),
                    "milestones": len(_ids(milestone_rows)),
                    "imported_stats": len(moved_imported_ids),
                    **merge_carry.carried_summary(carried),
                },
                "profile_filled": profile_filled,
            },
        )

        await db.commit()
    except IntegrityError as e:
        # A data conflict (e.g. both records hold the same physical row under a
        # unique constraint) — surface a clear 409 instead of a bare 500 so the
        # operator knows the merge was blocked, not silently corrupted.
        await db.rollback()
        log.warning("merge_players conflict org=%s keep=%s remove=%s: %s", org_id, keep_id, remove_id, getattr(e, "orig", e))
        raise HTTPException(
            status_code=409,
            detail=f"Couldn't merge these players — a data conflict blocked it: {getattr(e, 'orig', e)}",
        )

    if moved_imported_ids:
        # import_effective_deltas (the blended-into-the-dashboard totals) is
        # fully derived from imported_stats and rebuilt wholesale on every
        # call — regenerate it now so the kept player's effective stats
        # reflect the moved rows immediately, not just after the next sync.
        # Best-effort: a hiccup here must not turn an already-committed merge
        # into a 500 (the next sync/import self-heals it regardless).
        try:
            await reconcile_imported_totals(str(org_id))
        except Exception:
            log.exception("merge_players: post-merge reconcile_imported_totals failed org=%s", org_id)

    return {"status": "merged", "kept_player_id": str(keep_id),
            "removed_player_id": str(remove_id),
            "carried": merge_carry.carried_summary(carried)}


@router.post("/merge-players")
async def merge_players(req: MergeRequest, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_cap(MANAGE_MERGES))):
    if not req.confirm_same_day_clash:
        dates = await merge_safety.same_day_clash_dates(db, req.keep_player_id, req.remove_player_id)
        if dates:
            raise HTTPException(status_code=409, detail={
                "code": "same_day_clash", "dates": len(dates), "message": merge_safety.clash_message(dates)})
    return await _merge_players_core(
        db, uuid.UUID(req.keep_player_id), uuid.UUID(req.remove_player_id), uuid.UUID(req.org_id), current_user,
    )


class UndoMergeRequest(BaseModel):
    merge_log_id: int
    org_id: str


# ─── Grade merge ─────────────────────────────────────────

def _resolve_canonical_grade(canonical_chain: dict[str, str], name: str) -> str:
    seen = set()
    current = name
    while current in canonical_chain and current not in seen:
        seen.add(current)
        current = canonical_chain[current]
    return current


@router.get("/grades-with-stats")
async def list_grades_with_stats(org_id: str, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    """List distinct grade names in an org with aggregate stats, applying active merges."""
    raw = await db.execute(
        text("""
            SELECT
                gr.name AS grade_name,
                COALESCE(MAX(gr.display_name_override), gr.name) AS display_name,
                MAX(gr.category) AS category,
                bool_and(COALESCE(gr.is_public, true)) AS is_public,
                MAX(gr.display_order) AS display_order,
                COUNT(DISTINCT g.id) AS games,
                COUNT(DISTINCT bi.player_id) AS players,
                COALESCE(SUM(bi.runs), 0) AS runs
            FROM grades gr
            JOIN seasons s ON s.id = gr.season_id
            LEFT JOIN v_effective_games g ON g.grade_id = gr.id
            LEFT JOIN v_effective_batting_innings bi ON bi.game_id = g.id
            WHERE s.organisation_id = :org_id
            GROUP BY gr.name
            ORDER BY gr.name
        """),
        {"org_id": org_id},
    )
    raw_rows = [dict(r) for r in raw.mappings().all()]

    # Classification is its own query on purpose. Unnesting the two array
    # columns into the aggregate above would multiply every batting row by the
    # number of tags on the grade and silently inflate the runs column.
    class_rows = await db.execute(
        text("""
            SELECT gr.name AS grade_name,
                   ARRAY_REMOVE(ARRAY_AGG(DISTINCT c), NULL)  AS categories,
                   ARRAY_REMOVE(ARRAY_AGG(DISTINCT f), NULL)  AS match_formats,
                   BOOL_AND(gr.counts_senior IS NOT FALSE)    AS counts_senior,
                   ARRAY_REMOVE(ARRAY_AGG(DISTINCT mf), NULL) AS seen_formats
            FROM grades gr
            JOIN seasons s ON s.id = gr.season_id
            LEFT JOIN LATERAL unnest(COALESCE(gr.categories, '{}'::text[])) AS c ON TRUE
            LEFT JOIN LATERAL unnest(COALESCE(gr.match_formats, '{}'::text[])) AS f ON TRUE
            LEFT JOIN LATERAL (
                SELECT DISTINCT g2.match_format AS mf
                FROM v_effective_games g2
                WHERE g2.grade_id = gr.id AND g2.match_format IS NOT NULL
            ) obs ON TRUE
            WHERE s.organisation_id = :org_id
            GROUP BY gr.name
        """),
        {"org_id": org_id},
    )
    classification = {r["grade_name"]: dict(r) for r in class_rows.mappings().all()}

    log_rows = await db.execute(
        text("""
            SELECT alias_name, canonical_name
            FROM grade_merge_logs
            WHERE org_id = :org_id AND undone_at IS NULL
        """),
        {"org_id": org_id},
    )
    alias_to_canonical = {r["alias_name"]: r["canonical_name"] for r in log_rows.mappings().all()}

    # Map original name -> display_name for lookup after merge resolution
    display_name_map = {row["grade_name"]: row["display_name"] for row in raw_rows}

    # A row's own confirmed category (keyed by raw grade name) so a merged group
    # can prefer the canonical's category over an alias's.
    category_by_name = {row["grade_name"]: normalise_category(row["category"]) for row in raw_rows}

    bucket: dict[str, dict] = {}
    aliases_by_canonical: dict[str, list[str]] = {}
    for row in raw_rows:
        name = row["grade_name"]
        canonical = _resolve_canonical_grade(alias_to_canonical, name)
        slot = bucket.setdefault(canonical, {
            "grade_name": canonical,
            "display_name": display_name_map.get(canonical, canonical),
            "games": 0,
            "players": 0,
            "runs": 0,
            "aliases": [],
            "category": None,
            "categories": set(),
            "match_formats": set(),
            "seen_formats": set(),
            "is_public": True,
            "counts_senior": True,
            "display_order": None,
        })
        cls = classification.get(name) or {}
        slot["categories"].update(
            c for c in (normalise_category(v) for v in (cls.get("categories") or [])) if c
        )
        slot["match_formats"].update(
            f for f in (normalise_format(v) for v in (cls.get("match_formats") or [])) if f
        )
        slot["seen_formats"].update(
            f for f in (format_from_match_type(v) for v in (cls.get("seen_formats") or [])) if f
        )
        slot["games"] += int(row["games"] or 0)
        slot["runs"] += int(row["runs"] or 0)
        slot["players"] = max(slot["players"], int(row["players"] or 0))
        # Category: prefer the canonical's own, else any confirmed value in the group.
        if slot["category"] is None:
            slot["category"] = normalise_category(row["category"])
        # A merged group is public only if every grade in it is public.
        slot["is_public"] = slot["is_public"] and bool(row["is_public"])
        # As services/senior_tally reads it: one season's row saying no is the
        # answer for the name, so a new season's row cannot undo it.
        slot["counts_senior"] = slot["counts_senior"] and cls.get("counts_senior") is not False
        # display_order is written identically across a merged group, but take
        # the lowest seen defensively rather than assume that always holds.
        if row["display_order"] is not None and (
                slot["display_order"] is None or row["display_order"] < slot["display_order"]):
            slot["display_order"] = row["display_order"]
        if name != canonical:
            slot["aliases"].append(name)
            aliases_by_canonical.setdefault(canonical, []).append(name)

    # Prefer the canonical row's own confirmed category if it has one.
    for canonical, slot in bucket.items():
        if category_by_name.get(canonical):
            slot["category"] = category_by_name[canonical]
        label = slot["display_name"] or canonical
        slot["suggested_category"] = suggest_category(label)
        slot["category_confirmed"] = slot["category"] is not None
        # Effective category readers/UI use when nothing is confirmed yet.
        slot["category"] = slot["category"] or slot["suggested_category"]

        # The two multi-valued axes. Each reports what is CONFIRMED, what would
        # be suggested, and which of the two the effective answer came from, so
        # the screen can mark a row as a guess rather than pass one off as the
        # club's own decision.
        suggested_cats = list(suggest_categories(label))
        confirmed_cats = [c for c in GRADE_CATEGORIES if c in slot["categories"]]
        if not confirmed_cats and slot["category_confirmed"]:
            # A club that only ever used the single-value dropdown.
            confirmed_cats = [slot["category"]]
        slot["categories"] = confirmed_cats or suggested_cats
        slot["suggested_categories"] = suggested_cats
        slot["categories_confirmed"] = bool(confirmed_cats)

        # Format falls back the same way grade_scope reads it: what the club
        # ticked, else what this grade's games actually were, else the name.
        suggested_fmts = [
            f for f in MATCH_FORMATS
            if f in (set(suggest_formats(label)) | slot["seen_formats"])
        ]
        confirmed_fmts = [f for f in MATCH_FORMATS if f in slot["match_formats"]]
        slot["match_formats"] = confirmed_fmts or suggested_fmts
        slot["suggested_formats"] = suggested_fmts
        slot["formats_confirmed"] = bool(confirmed_fmts)
        slot.pop("seen_formats", None)

    out = list(bucket.values())
    # The club's own reading order first (unordered sorts after every ordered
    # grade, not interleaved at position 0), alphabetical within that — same
    # shown-order rule as the AFL Merge Grades screen.
    out.sort(key=lambda r: (r["display_order"] is None, r["display_order"] or 0, r["display_name"].lower()))
    return out


@router.get("/grade-merge-candidates", dependencies=[Depends(require_cap(MANAGE_MERGES))])
async def get_grade_merge_candidates(
    org_id: str, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)
):
    """Grade names that look like one grade written two ways.

    Reads exactly what the Manage Grades table draws — so a pair can never name
    a grade the screen does not list, and a group already merged is one row and
    therefore never suggested against itself.

    The rules live in `services/grade_duplicates`; see its docstring for why
    this is token-aware rather than the similarity score the player suggestions
    use, and for the measurement that settled it.
    """
    grades = await list_grades_with_stats(org_id, db, _)

    context = await grade_duplicates.grade_context(db, org_id)
    ignored_res = await db.execute(
        text("SELECT name_a, name_b FROM grade_merge_pair_ignores WHERE org_id = CAST(:org_id AS UUID)"),
        {"org_id": org_id},
    )
    ignored = {(r["name_a"], r["name_b"]) for r in ignored_res.mappings().all()}

    enriched = []
    for row in grades:
        # A merged group answers for every name in it: the canonical's own row
        # plus each alias, so a group that already absorbed a spelling carries
        # that spelling's seasons and association too.
        names = [row["grade_name"], *row.get("aliases", [])]
        ctx = {"association_ids": set(), "association_names": set(), "seasons": set(), "categories": set()}
        for name in names:
            got = context.get(name) or {}
            for key in ctx:
                ctx[key].update(v for v in (got.get(key) or []) if v)
        enriched.append({**row, **{k: sorted(v) for k, v in ctx.items()}})

    return grade_duplicates.build_pairs(enriched, ignored)


class IgnoreGradePairRequest(BaseModel):
    org_id: str
    name_a: str
    name_b: str


@router.post("/ignore-grade-pair")
async def ignore_grade_pair(
    req: IgnoreGradePairRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_cap(MANAGE_MERGES)),
):
    """Stop suggesting a grade pair the club has said is two real grades."""
    a, b = sorted([req.name_a, req.name_b])
    if not a or not b or a == b:
        raise HTTPException(status_code=400, detail="Two different grade names are required")
    await db.execute(
        text("""
            INSERT INTO grade_merge_pair_ignores (org_id, name_a, name_b)
            VALUES (CAST(:org_id AS UUID), :a, :b)
            ON CONFLICT (org_id, name_a, name_b) DO NOTHING
        """),
        {"org_id": req.org_id, "a": a, "b": b},
    )
    await db.commit()
    return {"status": "ignored", "name_a": a, "name_b": b}


class MergeGradesRequest(BaseModel):
    org_id: str
    alias_name: str
    canonical_name: str


@router.post("/merge-grades")
async def merge_grades(req: MergeGradesRequest, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_cap(MANAGE_MERGES))):
    """Mark `alias_name` as a variant of `canonical_name` for the given org."""
    alias = req.alias_name.strip()
    canonical = req.canonical_name.strip()
    if not alias or not canonical:
        raise HTTPException(status_code=400, detail="Both grade names are required")
    if alias == canonical:
        raise HTTPException(status_code=400, detail="Alias and canonical grade are the same")

    existing = await db.execute(
        text("""
            SELECT alias_name, canonical_name
            FROM grade_merge_logs
            WHERE org_id = :org_id AND undone_at IS NULL
        """),
        {"org_id": req.org_id},
    )
    chain = {r["alias_name"]: r["canonical_name"] for r in existing.mappings().all()}

    resolved_canonical = _resolve_canonical_grade(chain, canonical)
    if resolved_canonical == alias:
        raise HTTPException(status_code=400, detail="That merge would create a cycle")

    # If alias is itself currently a canonical for other merges, redirect those to the new canonical
    await db.execute(
        text("""
            UPDATE grade_merge_logs
            SET canonical_name = :new_canonical
            WHERE org_id = :org_id
              AND undone_at IS NULL
              AND canonical_name = :alias
        """),
        {"org_id": req.org_id, "new_canonical": resolved_canonical, "alias": alias},
    )

    # If this exact alias already maps, replace with the resolved canonical
    await db.execute(
        text("""
            UPDATE grade_merge_logs
            SET undone_at = NOW()
            WHERE org_id = :org_id
              AND undone_at IS NULL
              AND alias_name = :alias
        """),
        {"org_id": req.org_id, "alias": alias},
    )

    await db.execute(
        text("""
            INSERT INTO grade_merge_logs (org_id, alias_name, canonical_name)
            VALUES (:org_id, :alias, :canonical)
        """),
        {"org_id": req.org_id, "alias": alias, "canonical": resolved_canonical},
    )

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=req.org_id, user_id=current_user.id,
        action="merge_grades", target_type="grade", target_id=resolved_canonical,
        details={"alias_name": alias, "canonical_name": resolved_canonical},
    )

    await db.commit()
    return {"status": "merged", "alias": alias, "canonical": resolved_canonical}


class GradeClassifyRequest(BaseModel):
    grade_name: str                 # canonical grade name (as shown in grades-with-stats)
    category: str | None = None     # omit to leave unchanged; one of GRADE_CATEGORIES
    # Every category this grade belongs to — a grade can be more than one
    # ("Girls Under 14" is junior AND women's). Omit to leave unchanged; an
    # empty list clears back to the name-based suggestion. `category` is kept in
    # step with the first entry so every reader of the single column is
    # unaffected, and sending `category` alone still works.
    categories: list[str] | None = None
    # Which format(s) this grade plays — two_day / one_day / t20. Omit to leave
    # unchanged; an empty list clears back to what the games themselves say.
    match_formats: list[str] | None = None
    is_public: bool | None = None   # omit to leave unchanged
    # Whether this grade counts towards the club's senior tally
    # (services/senior_tally.py). Omit to leave unchanged.
    counts_senior: bool | None = None
    # The club's reading order for this grade — 1 = first. Pass -1 to clear it
    # back to unordered (a plain None can't mean "clear" here, since None is
    # already what "leave unchanged" means for every other field on this model).
    display_order: int | None = None


def _grade_name_group(chain: dict[str, str], target: str) -> set[str]:
    """All raw grade names that roll up to ``target`` (canonical + its aliases)."""
    names = {target}
    for alias in chain:
        if _resolve_canonical_grade(chain, alias) == target:
            names.add(alias)
    return names


@router.patch("/grades/classify")
async def classify_grade(
    req: GradeClassifyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Set a grade's public category and/or visibility.

    Applies to every grade row that rolls up to this name (the canonical name
    plus any merged aliases), so a merged grade stays consistent, and across all
    seasons — the label attaches to the grade name club-wide, like the rename.
    """
    org_id = str(club.id)
    logs = await db.execute(
        text("""
            SELECT alias_name, canonical_name FROM grade_merge_logs
            WHERE org_id = :org AND undone_at IS NULL
        """),
        {"org": org_id},
    )
    chain = {r["alias_name"]: r["canonical_name"] for r in logs.mappings().all()}
    names = list(_grade_name_group(chain, req.grade_name))

    sets: list[str] = []
    params: dict = {"org": org_id, "names": names}
    if req.categories is not None:
        picked = {c for c in (normalise_category(c) for c in req.categories) if c}
        if req.categories and not picked:
            raise HTTPException(status_code=400, detail="Invalid grade category")
        ordered = [c for c in GRADE_CATEGORIES if c in picked]
        sets.append("categories = :categories")
        params["categories"] = ordered or None
        # `category` is the one-answer view of the same decision and stays in
        # step, so the public grade grouping, the AFL-style single-label readers
        # and grade_labels.org_grade_categories all keep working. Cleared to
        # NULL when the selection is cleared, which is what puts the row back on
        # its name-based suggestion rather than stranding a stale label.
        sets.append("category = :category")
        params["category"] = ordered[0] if ordered else None
    elif req.category is not None:
        cat = normalise_category(req.category)
        if cat is None:
            raise HTTPException(status_code=400, detail="Invalid grade category")
        sets.append("category = :category")
        params["category"] = cat
        sets.append("categories = :categories")
        params["categories"] = [cat]
    if req.match_formats is not None:
        picked_f = {f for f in (normalise_format(f) for f in req.match_formats) if f}
        if req.match_formats and not picked_f:
            raise HTTPException(status_code=400, detail="Invalid match format")
        ordered_f = [f for f in MATCH_FORMATS if f in picked_f]
        sets.append("match_formats = :match_formats")
        params["match_formats"] = ordered_f or None
    if req.is_public is not None:
        sets.append("is_public = :is_public")
        params["is_public"] = req.is_public
    if req.counts_senior is not None:
        sets.append("counts_senior = :counts_senior")
        params["counts_senior"] = req.counts_senior
    if req.display_order is not None:
        sets.append("display_order = :display_order")
        params["display_order"] = None if req.display_order < 0 else req.display_order
    if not sets:
        return {"updated": 0, "grade_name": req.grade_name}

    result = await db.execute(
        text(f"""
            UPDATE grades gr
            SET {", ".join(sets)}
            FROM seasons s
            WHERE gr.season_id = s.id
              AND s.organisation_id = :org
              AND gr.name = ANY(:names)
        """),
        params,
    )
    if req.counts_senior is not None:
        from app.services.audit_log import log_activity
        await log_activity(
            db, org_id=org_id, user_id=current_user.id,
            action="grade_counts_senior", target_type="grade", target_id=req.grade_name,
            details={"counts_senior": req.counts_senior},
        )
    await db.commit()
    if req.counts_senior is not None:
        public_cache.schedule(org_id, "senior_tally", reset=True)
    return {
        "updated": result.rowcount,
        "grade_name": req.grade_name,
        "counts_senior": params.get("counts_senior"),
        "category": params.get("category"),
        "categories": params.get("categories"),
        "match_formats": params.get("match_formats"),
        "is_public": params.get("is_public"),
    }


class GradeReorderRequest(BaseModel):
    # Canonical grade names, in the order the club wants them read.
    grade_names: list[str]


@router.post("/grades/reorder")
async def reorder_grades(
    req: GradeReorderRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Set the whole reading order in one write — Seniors 1, Reserves 2,
    Under 19s 3 — rather than one number at a time.

    Numbering is assigned from the submitted order (1..N) instead of trusting
    numbers from the browser, so the stored orders can never collide or leave
    gaps however the list was dragged about. A name that isn't a grade in this
    club is skipped without consuming a position, rather than failing the save:
    the list comes from a browser and may be a page-load behind a merge.

    The submitted list is the WHOLE ordering, so a grade left out of it is
    reset to unordered rather than keeping a stale number. The admin screen
    always submits every grade it is showing, so "left out" in practice means
    a grade created since the page loaded — and letting that one keep an old
    position is how two grades end up both claiming position 1.
    """
    org_id = str(club.id)
    logs = await db.execute(
        text("""
            SELECT alias_name, canonical_name FROM grade_merge_logs
            WHERE org_id = :org AND undone_at IS NULL
        """),
        {"org": org_id},
    )
    chain = {r["alias_name"]: r["canonical_name"] for r in logs.mappings().all()}

    updated = 0
    seen: set[str] = set()
    position = 0
    for raw_name in req.grade_names:
        canonical = _resolve_canonical_grade(chain, (raw_name or "").strip())
        if not canonical or canonical in seen:
            continue
        seen.add(canonical)
        # Applies to the canonical name AND every alias merged into it, so a
        # merged grade orders as one competition however its rows are spelt.
        names = list(_grade_name_group(chain, canonical))
        res = await db.execute(
            text("""
                UPDATE grades gr SET display_order = :pos
                FROM seasons s
                WHERE gr.season_id = s.id AND s.organisation_id = :org AND gr.name = ANY(:names)
            """),
            {"pos": position + 1, "org": org_id, "names": names},
        )
        # The position is only consumed once a real grade has taken it — a
        # name that matched nothing would otherwise burn a number and leave a
        # gap in the sequence.
        if res.rowcount:
            position += 1
            updated += res.rowcount

    # Anything the list didn't name goes back to unordered, so the stored
    # sequence is exactly 1..N with nothing stale alongside it.
    if seen:
        all_named: set[str] = set()
        for canonical in seen:
            all_named |= _grade_name_group(chain, canonical)
        await db.execute(
            text("""
                UPDATE grades gr SET display_order = NULL
                FROM seasons s
                WHERE gr.season_id = s.id AND s.organisation_id = :org
                  AND gr.display_order IS NOT NULL AND NOT (gr.name = ANY(:names))
            """),
            {"org": org_id, "names": list(all_named)},
        )

    await db.commit()
    return {"updated": updated, "ordered": position}


@router.post("/grades/clear-order")
async def clear_grade_order(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Drop the club's ordering entirely, back to the app's own default
    (alphabetical)."""
    res = await db.execute(
        text("""
            UPDATE grades gr SET display_order = NULL
            FROM seasons s
            WHERE gr.season_id = s.id AND s.organisation_id = :org AND gr.display_order IS NOT NULL
        """),
        {"org": str(club.id)},
    )
    await db.commit()
    return {"updated": res.rowcount or 0}


@router.post("/grades/apply-suggestions")
async def apply_grade_suggestions(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Persist the suggested classification for every not-yet-classified grade.

    One-click starting point; admins can still correct any. Covers both axes:
    the category comes from the grade name, the format from the formats actually
    recorded on that grade's games (``games.match_format``) falling back to the
    name. A grade whose format still can't be told is left alone rather than
    given a guess — an unclassified grade drops out of a match-type filter,
    and a wrong tag would put it in the wrong one instead.
    """
    org_id = str(club.id)
    rows = await db.execute(
        text("""
            SELECT gr.name,
                   bool_or(gr.category IS NULL)      AS needs_category,
                   bool_or(gr.match_formats IS NULL) AS needs_formats,
                   ARRAY_REMOVE(ARRAY_AGG(DISTINCT g.match_format), NULL) AS seen
            FROM grades gr
            JOIN seasons s ON s.id = gr.season_id
            LEFT JOIN v_effective_games g ON g.grade_id = gr.id
            WHERE s.organisation_id = :org
              AND (gr.category IS NULL OR gr.match_formats IS NULL)
            GROUP BY gr.name
        """),
        {"org": org_id},
    )
    pending = rows.mappings().all()
    updated = 0
    for row in pending:
        name = row["name"]
        if row["needs_category"]:
            cats = list(suggest_categories(name))
            res = await db.execute(
                text("""
                    UPDATE grades gr
                    SET category = :cat, categories = :cats
                    FROM seasons s
                    WHERE gr.season_id = s.id
                      AND s.organisation_id = :org
                      AND gr.name = :name
                      AND gr.category IS NULL
                """),
                {"cat": cats[0], "cats": cats, "org": org_id, "name": name},
            )
            updated += res.rowcount or 0
        seen = {f for f in (format_from_match_type(v) for v in (row["seen"] or [])) if f}
        fmts = [f for f in MATCH_FORMATS if f in (seen | set(suggest_formats(name)))]
        if row["needs_formats"] and fmts:
            res = await db.execute(
                text("""
                    UPDATE grades gr
                    SET match_formats = :fmts
                    FROM seasons s
                    WHERE gr.season_id = s.id
                      AND s.organisation_id = :org
                      AND gr.name = :name
                      AND gr.match_formats IS NULL
                """),
                {"fmts": fmts, "org": org_id, "name": name},
            )
            updated += res.rowcount or 0
    await db.commit()
    return {"updated": updated, "grades": len(pending)}


# ---------------------------------------------------------------------------
# Competitions (migration 282)
#
# A club plays across several competitions, sometimes several run by ONE
# association and sometimes across associations in the same season. Cricket
# Australia publishes the association on every grade and no competition at
# all, so the association is synced and the competition is the club's own
# named group of grades — see services/competitions.py for the evidence.
#
# These sit on the Manage Grades capability (MANAGE_MERGES) because that is
# the screen that already owns "what is this grade, and how does the club
# read it": its name, its category, its formats and its order. A competition
# is the same kind of decision.
# ---------------------------------------------------------------------------


class CompetitionCreate(BaseModel):
    name: str
    # Optional: the association this competition belongs to, so a competition
    # a club adds by hand under an association it already plays is recognised
    # as that association's rather than reading as unaffiliated.
    association_id: str | None = None


class CompetitionRename(BaseModel):
    name: str


class CompetitionAssign(BaseModel):
    # The grade NAME, not an id: a grade is one thing to a club across every
    # season it ran, so assigning it moves all of its season rows at once —
    # the same rule the category and display-order editors on this screen
    # already follow.
    grade_name: str
    # None un-groups the grade rather than deleting anything.
    competition_id: str | None = None


class CompetitionReorder(BaseModel):
    competition_ids: list[str]


@router.get("/competitions")
async def list_club_competitions(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
):
    """The club's competitions, its grades and which competition each is in.

    One request for the whole screen: the competitions with what they hold,
    every grade name with its current competition, and the associations CA
    reports — which is what the "group these for me" button is built from.
    """
    from app.services import competitions as comp_svc
    return {
        "competitions": await comp_svc.list_competitions(db, club.id),
        "grades": await comp_svc.competition_grades(db, club.id),
        "associations": await comp_svc.org_associations(db, club.id),
    }


@router.post("/competitions")
async def create_club_competition(
    req: CompetitionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    from app.services import competitions as comp_svc
    try:
        created = await comp_svc.create_competition(
            db, club.id, req.name, req.association_id
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=str(club.id), user_id=current_user.id,
        action="create_competition", target_type="competition",
        target_id=created["id"], details={"name": created["name"]},
    )
    await db.commit()
    return created


@router.patch("/competitions/{competition_id}")
async def rename_club_competition(
    competition_id: str,
    req: CompetitionRename,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    from app.services import competitions as comp_svc
    try:
        await comp_svc.rename_competition(db, club.id, competition_id, req.name)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=str(club.id), user_id=current_user.id,
        action="rename_competition", target_type="competition",
        target_id=competition_id, details={"name": req.name},
    )
    await db.commit()
    return {"status": "renamed"}


@router.delete("/competitions/{competition_id}")
async def delete_club_competition(
    competition_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Delete a competition. Its grades are un-grouped, never deleted.

    Nothing about a game, a stat or a grade's own name changes — the grades
    simply stop being grouped, and can be put in another competition.
    """
    from app.services import competitions as comp_svc
    try:
        await comp_svc.delete_competition(db, club.id, competition_id)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=str(club.id), user_id=current_user.id,
        action="delete_competition", target_type="competition",
        target_id=competition_id, details={},
    )
    await db.commit()
    junior_hiding.forget(club.id)
    return {"status": "deleted"}


@router.post("/competitions/assign")
async def assign_grade_to_competition(
    req: CompetitionAssign,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    from app.services import competitions as comp_svc
    try:
        moved = await comp_svc.assign_grade(
            db, club.id, req.grade_name, req.competition_id
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    await db.commit()
    junior_hiding.forget(club.id)
    return {"status": "assigned", "season_rows": moved}


@router.post("/competitions/reorder")
async def reorder_club_competitions(
    req: CompetitionReorder,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    from app.services import competitions as comp_svc
    await comp_svc.reorder_competitions(db, club.id, req.competition_ids)
    await db.commit()
    return {"status": "reordered"}


class CompetitionJunior(BaseModel):
    # True = junior cricket, False = senior, null = back to the name-based guess.
    # Read through `model_fields_set` so an absent key is not a reset.
    is_junior: bool | None = None


@router.patch("/competitions/{competition_id}/junior")
async def tag_competition_junior(
    competition_id: str,
    req: CompetitionJunior,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Tag a competition as junior or senior cricket (migration 315).

    Only ever changes what a club that has switched "hide juniors" on shows its
    public. A person's tag is never overwritten by sync.
    """
    if "is_junior" not in req.model_fields_set:
        raise HTTPException(status_code=422, detail="is_junior is required (true, false or null)")
    from app.services import competitions as comp_svc
    try:
        await comp_svc.set_competition_junior(db, club.id, competition_id, req.is_junior)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=str(club.id), user_id=current_user.id,
        action="tag_competition_junior", target_type="competition",
        target_id=competition_id, details={"is_junior": req.is_junior},
    )
    await db.commit()
    junior_hiding.forget(club.id)
    return {"status": "tagged", "is_junior_tag": req.is_junior}


class CompetitionCountsSenior(BaseModel):
    counts_senior: bool


@router.patch("/competitions/{competition_id}/counts-senior")
async def set_competition_counts_senior(
    competition_id: str,
    req: CompetitionCountsSenior,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Whether a competition's games count towards the senior tally (services/senior_tally.py)."""
    from app.services import competitions as comp_svc
    club_id = str(club.id)
    try:
        await comp_svc.set_competition_counts_senior(db, club_id, competition_id, req.counts_senior)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=club_id, user_id=current_user.id,
        action="competition_counts_senior", target_type="competition",
        target_id=competition_id, details={"counts_senior": req.counts_senior},
    )
    await db.commit()
    public_cache.schedule(club_id, "senior_tally", reset=True)
    return {"status": "saved", "counts_senior": req.counts_senior}


@router.get("/juniors/preview")
async def hide_juniors_preview(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
):
    """What "hide juniors" would hide, whether or not the switch is on.

    So a club can check the tags before it turns the switch on: which
    competitions count as junior, how many grades that takes with it, and every
    player who would disappear from the public site (with how many games sit in
    junior grades). A club admin always sees the club whole regardless.
    """
    comps = await junior_hiding.competition_tags(db, club.id)
    grade_ids = await junior_hiding.junior_grade_ids(db, club.id)
    hidden = await junior_hiding.junior_only_player_ids(db, club.id, grade_ids)
    names = []
    if hidden:
        rows = await db.execute(
            select(Player.id, Player.name, Player.display_name_override)
            .where(Player.id.in_([uuid.UUID(h) for h in hidden]))
        )
        names = sorted(
            ({"id": str(pid), "name": override or name} for pid, name, override in rows.all()),
            key=lambda r: (r["name"] or "").lower(),
        )
    return {
        "enabled": await junior_hiding.org_hides_juniors(db, club.id),
        "junior_competitions": [c for c in comps if c["is_junior"]],
        "junior_grade_count": len(grade_ids),
        "hidden_player_count": len(names),
        "hidden_players": names[:300],
    }


@router.get("/competitions/grouping")
async def competition_grouping_state(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
):
    """Is anything still outside this club's competitions, and is a job running.

    Read on every visit to Manage Grades, which is what turns the prompt on
    the moment an admin finishes naming their competitions. A club with
    nothing to fetch reports `needs_grouping: false` and the screen offers
    nothing, because a button that would write nothing is worse than no
    button.
    """
    from app.services import competition_grouping as grouping
    state = await grouping.grouping_gap(db, club.id)
    state["running_run_id"] = await grouping.running_run_id(db, club.id)
    return state


@router.post("/competitions/grouping")
async def start_competition_grouping(
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Fetch the missing associations and group what that unlocks.

    One Cricket Australia call per season, so it runs in the background and
    the screen polls `GET /club-admin/sync-runs/{id}` for the bar. Returns the
    run id either way: a club that already has one in flight is handed THAT
    run rather than a second one, so two admins pressing the button at the
    same moment watch the same job instead of racing each other's writes.

    Safe to run twice by construction, so there is no confirm on it: only a
    grade with no association is written, and the seeder never renames or
    re-points a competition the club has edited.
    """
    from app.services import competition_grouping as grouping
    from app.services.sync import start_sync_run

    existing = await grouping.running_run_id(db, club.id)
    if existing:
        return {"run_id": existing, "status": "already_running"}

    run_id = await start_sync_run(
        club.id, grouping.RUN_KIND, triggered_by_user_id=current_user.id,
    )
    background.add_task(grouping.run_grouping_job, club.id, run_id)
    return {"run_id": str(run_id), "status": "started"}


@router.post("/competitions/seed")
async def seed_club_competitions(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Group every un-grouped grade, one competition per association.

    SKIP, NEVER REPLACE — a competition the club has renamed or split is left
    exactly as it is, so pressing this twice cannot undo anyone's work. It is
    the same function every sync runs, offered as a button for a club that
    wants its grades grouped now rather than after the next sync.
    """
    from app.services import competitions as comp_svc
    result = await comp_svc.seed_competitions_for_org(db, club.id)
    await db.commit()
    junior_hiding.forget(club.id)
    return result


@router.get("/grade-merge-history", dependencies=[Depends(require_cap(MANAGE_MERGES))])
async def grade_merge_history(org_id: str, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    rows = await db.execute(
        text("""
            SELECT id, merged_at, alias_name, canonical_name, undone_at
            FROM grade_merge_logs
            WHERE org_id = :org_id
            ORDER BY merged_at DESC
            LIMIT 100
        """),
        {"org_id": org_id},
    )
    return [
        {
            "id": r["id"],
            "merged_at": r["merged_at"].isoformat() if r["merged_at"] else None,
            "alias_name": r["alias_name"],
            "canonical_name": r["canonical_name"],
            "undone": r["undone_at"] is not None,
        }
        for r in rows.mappings().all()
    ]


class UndoGradeMergeRequest(BaseModel):
    merge_log_id: int
    org_id: str


@router.post("/undo-grade-merge")
async def undo_grade_merge(req: UndoGradeMergeRequest, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_cap(MANAGE_MERGES))):
    result = await db.execute(
        text("""
            UPDATE grade_merge_logs
            SET undone_at = NOW()
            WHERE id = :id AND org_id = :org_id AND undone_at IS NULL
            RETURNING id
        """),
        {"id": req.merge_log_id, "org_id": req.org_id},
    )
    if result.first() is None:
        raise HTTPException(status_code=404, detail="Merge log not found or already undone")

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=req.org_id, user_id=current_user.id,
        action="undo_merge_grades", target_type="grade_merge_log",
        target_id=str(req.merge_log_id),
    )
    await db.commit()
    return {"status": "undone"}


@router.post("/undo-merge")
async def undo_merge(req: UndoMergeRequest, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_cap(MANAGE_MERGES))):
    """Reverse a previous merge: re-create removed player and reassign records back."""
    log_row = await db.execute(
        text("SELECT * FROM merge_logs WHERE id = :id AND org_id = :org_id"),
        {"id": req.merge_log_id, "org_id": req.org_id},
    )
    log = log_row.mappings().first()
    if not log:
        raise HTTPException(status_code=404, detail="Merge log not found")
    if log["undone_at"] is not None:
        raise HTTPException(status_code=400, detail="This merge has already been undone")

    keep_id = log["keep_player_id"]
    remove_id = log["removed_player_id"]

    keep = await db.get(Player, keep_id)
    if not keep:
        raise HTTPException(status_code=404, detail="Keep player no longer exists")

    # Reverse playhq_id copy on keep player FIRST, before re-creating the removed player,
    # to avoid unique constraint violation (organisation_id, playhq_id).
    if log["keep_original_playhq_id"] is None and log["removed_player_playhq_id"]:
        keep.playhq_id = None
        await db.flush()

    # Re-create removed player. grassroots_id (raw CA participant GUID) must be
    # restored or the next sync won't find this row by (org, grassroots_id). It
    # is the row's own id only at the first club to see the person: writing that
    # for everyone else left a row sync could neither find nor insert, and every
    # sync of that club died on it (services/player_identity.py).
    from app.services import player_identity
    restored_gid = await player_identity.restored_grassroots_id(
        db, req.org_id, remove_id, log.get("removed_player_grassroots_id"))
    await db.execute(
        text("""
            INSERT INTO players (id, name, organisation_id, playhq_id, grassroots_id, claimed)
            VALUES (:id, :name, :org_id, :playhq_id, :grassroots_id, false)
            ON CONFLICT (id) DO NOTHING
        """),
        {
            "id": str(remove_id),
            "name": log["removed_player_name"],
            "org_id": req.org_id,
            "playhq_id": log["removed_player_playhq_id"],
            "grassroots_id": restored_gid,
        },
    )
    # The raw INSERT above skips the create-time guard. A person who asked to be
    # removed must not come back visible because somebody undid a merge.
    from app.services import player_privacy
    restored = await db.get(Player, remove_id)
    if restored is not None:
        await player_privacy.protect_restored_player(db, restored, keep)

    # asyncpg returns JSONB columns as Python lists already; guard against
    # legacy string-encoded rows just in case.
    def _jlist(val):
        if isinstance(val, list):
            return val
        return json.loads(val or "[]")

    # Reassign game-level records back
    bat_ids = _jlist(log["batting_innings_ids"])
    if bat_ids:
        await db.execute(
            text("UPDATE batting_innings SET player_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": bat_ids},
        )
    bowl_ids = _jlist(log["bowling_spell_ids"])
    if bowl_ids:
        await db.execute(
            text("UPDATE bowling_spells SET player_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": bowl_ids},
        )
    field_ids = _jlist(log["fielding_stat_ids"])
    if field_ids:
        await db.execute(
            text("UPDATE fielding_stats SET player_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": field_ids},
        )
    fow_ids = _jlist(log["fall_of_wicket_ids"])
    if fow_ids:
        await db.execute(
            text("UPDATE fall_of_wickets SET player_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": fow_ids},
        )
    b1_ids = _jlist(log["batter1_partnership_ids"])
    if b1_ids:
        await db.execute(
            text("UPDATE partnerships SET batter1_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": b1_ids},
        )
    b2_ids = _jlist(log["batter2_partnership_ids"])
    if b2_ids:
        await db.execute(
            text("UPDATE partnerships SET batter2_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": b2_ids},
        )
    mil_ids = _jlist(log["milestone_ids"])
    if mil_ids:
        await db.execute(
            text("UPDATE milestones SET player_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": mil_ids},
        )

    pss_ids = _jlist(log["moved_season_stat_ids"])
    if pss_ids:
        await db.execute(
            text("UPDATE player_season_stats SET player_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": pss_ids},
        )

    # Newer merges also reassign bowler_wickets, player_season_grade_stats and
    # game_appearances. Older merge logs predate these columns; the idempotent
    # ALTERs in main.py backfill them to '[]', so _jlist yields an empty list and
    # these are no-ops for legacy rows. (.get guards the rare un-migrated case.)
    bw_ids = _jlist(log.get("bowler_wicket_ids"))
    if bw_ids:
        await db.execute(
            text("UPDATE bowler_wickets SET bowler_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": bw_ids},
        )
    fw_ids = _jlist(log.get("fielder_wicket_ids"))
    if fw_ids:
        await db.execute(
            text("UPDATE bowler_wickets SET fielder_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": fw_ids},
        )
    grade_ids = _jlist(log.get("grade_stat_ids"))
    if grade_ids:
        await db.execute(
            text("UPDATE player_season_grade_stats SET player_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": grade_ids},
        )
    appear_ids = _jlist(log.get("appearance_game_ids"))
    if appear_ids:
        # Only the rows that were genuinely moved (keep had no appearance for that
        # game at merge time) are recorded, so moving them back off keep is safe.
        await db.execute(
            text(
                "UPDATE game_appearances SET player_id = :pid "
                "WHERE player_id = :kid AND game_id::text = ANY(:ids)"
            ),
            {"pid": str(remove_id), "kid": str(keep_id), "ids": appear_ids},
        )
    # The manual per-game tables, the manual adjustments and the honour board —
    # everything the merge carried across rather than letting the delete cascade
    # take it. One definition shared with the merge (services/merge_carry), so
    # the two cannot disagree about what moved.
    carried = log.get("carried_row_ids")
    if isinstance(carried, str):
        carried = json.loads(carried or "{}")
    await merge_carry.restore_rows(db, remove_id, carried or {}, keep_id=keep_id)
    if log.get("removed_cricketstatz_player_id"):
        # The keeper only took it because it had none of its own, so handing it
        # back cannot collide with one it already held.
        await db.execute(text("""
            UPDATE players SET cricketstatz_player_id = NULL
             WHERE id = :kid AND cricketstatz_player_id = :cs
        """), {"kid": str(keep_id), "cs": log["removed_cricketstatz_player_id"]})
        await db.flush()
        await db.execute(text(
            "UPDATE players SET cricketstatz_player_id = :cs WHERE id = :rid"),
            {"cs": log["removed_cricketstatz_player_id"], "rid": str(remove_id)})

    imported_ids = _jlist(log.get("imported_stat_ids"))
    if imported_ids:
        await db.execute(
            text("UPDATE imported_stats SET player_id = :pid WHERE id = ANY(:ids)"),
            {"pid": str(remove_id), "ids": imported_ids},
        )

    await db.execute(
        text("UPDATE merge_logs SET undone_at = NOW() WHERE id = :id"),
        {"id": req.merge_log_id},
    )

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=req.org_id, user_id=current_user.id,
        action="undo_merge_players", target_type="player", target_id=str(remove_id),
        details={
            "merge_log_id": req.merge_log_id,
            "restored_player": {"id": str(remove_id), "name": log["removed_player_name"]},
            "kept_player": {"id": str(keep_id), "name": log["keep_player_name"]},
        },
    )

    await db.commit()

    if imported_ids:
        try:
            await reconcile_imported_totals(req.org_id)
        except Exception:
            log.exception("undo_merge: post-undo reconcile_imported_totals failed org=%s", req.org_id)

    return {"status": "undone", "restored_player_id": str(remove_id)}


# ─── Social: fetch Grassroots scorecard for social image builder ──────────────

_DNB_TYPES = {"did not bat", "dnb", "absent", "absent hurt"}
_NOT_OUT_ID = 1  # dismissalTypeId == 1 means "not out" in GR API


def _how_out_text(dismissal_text) -> str:
    """Cricket Australia's ``dismissalText`` ("c: C Cecchi b: A Ricci") as a scorebook
    writes it ("c C Cecchi b A Ricci"): the colon after each dismissal word goes, the
    rest is left alone. Empty when the payload carries none (a not-out or a game that
    was never scored ball by ball), so the caller falls back to the dismissal type."""
    text = str(dismissal_text or "").strip()
    if not text:
        return ""
    text = re.sub(r"\b([A-Za-z]+)\s*:\s*", r"\1 ", text)
    return re.sub(r"\s+", " ", text).strip()


def _overs_str(overs_raw) -> str:
    """Convert oversBowled string/float or balls int to 'X.Y' display string."""
    if overs_raw is None:
        return "0"
    if isinstance(overs_raw, str) and "." in overs_raw:
        return overs_raw
    try:
        balls = int(float(str(overs_raw)) * 6) if "." not in str(overs_raw) else None
        if balls is not None:
            return f"{balls // 6}.{balls % 6}"
        # already X.Y format
        return str(overs_raw)
    except (TypeError, ValueError):
        return str(overs_raw)


def _org_logo_url(org) -> str | None:
    """An org's crest, uploaded bytes or hosted URL — same precedence
    ``social_rounds._club_dict`` uses."""
    if org is None:
        return None
    if org.logo_url:
        return org.logo_url
    if org.logo_data:
        return f"/api/images/organisations/{org.id}/logo"
    return None


def _org_colour(org) -> str | None:
    """An org's own brand colour for a post.

    Same fallback chain the frontend's ``orgAccent`` walks — theme_config's
    accent (what the branding page actually edits) before the mirrored
    accent_color column and the legacy primary_color. Reading primary_color
    first leaves most clubs on the platform's default green, since nothing
    edits that column any more.
    """
    if org is None:
        return None
    theme = org.theme_config if isinstance(org.theme_config, dict) else {}
    return theme.get("accent") or org.accent_color or org.primary_color or None


# Words every club name carries. They say nothing about WHICH club, so a match on
# one of them alone is not a match: "KARDINYA LAKES CRICKET CLUB" shares CRICKET and
# CLUB with "Leeming Spartan Cricket Club", and used to be taken for it.
_GENERIC_CLUB_WORDS = frozenset({
    "CRICKET", "CLUB", "CLUBS", "ASSOCIATION", "ASSOC", "JUNIOR", "JUNIORS", "SENIOR", "SENIORS",
    "DISTRICT", "SPORTS", "SPORT", "SOCIAL", "UNITED", "CITY", "THE", "FOOTBALL", "COLTS",
    "MENS", "WOMENS", "GIRLS", "BOYS", "FIRST", "SECOND", "THIRD", "FOURTH", "FIFTH", "SIXTH",
    "SEVENTH", "EIGHTH", "GRADE", "DIVISION", "TEAM",
})


def _club_words(text: str | None) -> list[str]:
    """The distinctive words of a club or team name (generic ones dropped)."""
    return [w for w in re.split(r"\W+", (text or "").upper())
            if len(w) > 3 and w not in _GENERIC_CLUB_WORDS]


async def _org_for_team(team_raw: dict, team_name: str, db: AsyncSession, club=None):
    """Which club in our own data is this side of the match?

    In priority order:

    1. The viewing club, when the match names it. Our own crest and colours
       are the ones we control and can vouch for, and a post a club builds
       about its own game should plainly be in its own colours.
    2. The Grassroots ``owningOrganisation.id``, which IS ``organisations.id``
       for a club we hold — the strongest link there is, and free.
    3. The team name against our org names, which is all a never-synced
       opponent leaves us.

    The name step is deliberately the last resort and deliberately strict.
    The old version matched on ANY word over three characters, unscoped, so
    "CVPCC Fifth XI" could pick up whichever club in the whole database
    happened to have "Fifth" in its name — and a grade-level team name is
    routinely a sponsor's name rather than a club's.
    """
    from sqlalchemy import or_, func

    own = (team_raw.get("owningOrganisation") or {}) if isinstance(team_raw, dict) else {}
    own_id = own.get("id") or own.get("organisationId")
    club_id = str(club.id).lower() if club is not None and getattr(club, "id", None) else None

    if club_id and own_id and str(own_id).lower() == club_id:
        return club
    if own_id:
        try:
            hit = await db.get(Organisation, uuid.UUID(str(own_id)))
            if hit:
                return hit
        except (ValueError, TypeError):
            pass

    # An owning organisation with a name of its own beats the grade-level
    # team name, which carries the sponsor ("A Grade (Gatorade)").
    for candidate in (own.get("name"), team_name):
        words = _club_words(candidate)
        if not words:
            continue
        if club is not None and club.name:
            if set(_club_words(club.name)) & set(words):
                return club
        # Every meaningful word has to appear, not just one of them — a
        # single shared word is how an unrelated club gets picked.
        conditions = [func.upper(Organisation.name).contains(w) for w in words[:3]]
        res = await db.execute(
            select(Organisation).where(*conditions).limit(2)
        )
        hits = res.scalars().all()
        # Two clubs fitting is not an answer. Better a monogram than the
        # wrong club's crest on a post about somebody else's game.
        if len(hits) == 1:
            return hits[0]
    return None


async def _org_logo_for_team(team_name: str, db: AsyncSession) -> str | None:
    """Back-compat wrapper: an org's crest matched from a team name alone."""
    return _org_logo_url(await _org_for_team({}, team_name, db))


async def _rollback_keeping(db: AsyncSession, *instances) -> None:
    """Roll back a best-effort read without stranding the caller's ORM objects.

    Thin alias for the one definition in ``services/session_safety.py`` — the
    rule is the same wherever a router swallows a database error, so it lives in
    one place rather than as a copy per router.
    """
    await rollback_keeping(db, *instances)


def _team_id_from_inn(inn: dict) -> str | None:
    for k in ("battingTeamId", "teamId"):
        v = inn.get(k)
        if v:
            return str(v).lower()
    for k in ("battingTeam", "team"):
        obj = inn.get(k)
        if isinstance(obj, dict) and obj.get("id"):
            return str(obj["id"]).lower()
    return None


@router.get("/social/scorecard/{match_id}", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_scorecard(match_id: str, db: AsyncSession = Depends(get_db),
                               _user=Depends(get_current_user), club=Depends(get_current_club)):
    """Fetch a Grassroots scorecard and return it in the social template format.

    Gated behind the BetterSocials module (require_module).
    """
    try:
        from app.services.social_competition import is_association
        if is_association(club):
            return await _get_social_scorecard_inner(match_id, db, None, workspace=club)
        return await _get_social_scorecard_inner(match_id, db, club)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("social scorecard %s failed", match_id)
        raise HTTPException(500, f"Scorecard parse error: {exc}") from exc


@router.get("/social/match-lookup", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def social_match_lookup(q: str = "", db: AsyncSession = Depends(get_db), club=Depends(get_current_club)):
    """Work out which match an admin means from whatever they pasted.

    A play.cricket.com.au link (or a bare match ID) carries the Grassroots GUID
    the scorecard import needs and resolves straight through. A playhq.com
    game-centre link carries PlayHQ's own eight-character code instead, which
    maps to nothing on the Grassroots side — so it comes back as a short list
    of the club's own recent matches for the admin to pick from, narrowed by
    the grade in the URL. See services/social_match_lookup for why there is no
    direct translation.
    """
    from app.services.social_match_lookup import resolve_match_reference
    from app.services.social_competition import is_association, competition_match_reference
    try:
        if is_association(club):
            return await competition_match_reference(q)
        return await resolve_match_reference(db, club, q)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("social match lookup failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Match lookup error: {exc}") from exc


@router.get("/social/fixtures", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_fixtures(q: str = "", db: AsyncSession = Depends(get_db), club=Depends(get_current_club)):
    """Upcoming/live fixtures across the club's grades, grouped by match-day, for
    the BetterSocials Fixtures roundup posts (the multi-match analogue of the
    single-scorecard import).

    ``q`` (optional) is a pasted match link/ID that anchors the pull on that
    match's round instead — every club grade's match that weekend, whatever
    its status, so an off-season or already-started round is still buildable."""
    from app.services.social_rounds import social_fixtures, social_fixtures_for_reference
    from app.services.social_competition import is_association, competition_fixtures, needs_link
    try:
        if is_association(club):
            return await competition_fixtures(db, club, q) if q.strip() else needs_link()
        if q.strip():
            return await social_fixtures_for_reference(db, club, q)
        return await social_fixtures(db, club)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("social fixtures import failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Fixtures import error: {exc}") from exc


@router.get("/social/head-to-head", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_head_to_head(opponent: str = "", grade: str = "", db: AsyncSession = Depends(get_db), club=Depends(get_current_club)):
    """Our past results against one opponent (matched by club name), for the
    BetterPosts Head to Head post and the match-day layouts' last-meetings
    strip. ``grade`` (a grade name) narrows it to that grade. An association
    workspace has no games of its own, so it gets an empty answer that says so."""
    from app.services.social_head_to_head import head_to_head
    from app.services.social_competition import is_association
    if is_association(club):
        return {"found": False, "opponent": opponent or None, "reason": "an association workspace has no games of its own",
                "meetings": 0, "wins": 0, "losses": 0, "draws": 0, "ties": 0, "no_result": 0, "form": [], "recent": []}
    try:
        return await head_to_head(db, club, opponent, grade or None)
    except Exception as exc:
        log.exception("social head to head failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Head to head error: {exc}") from exc


@router.get("/social/head-to-head/batch", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_head_to_head_batch(
    o: list[str] = Query(default=[]), g: list[str] = Query(default=[]),
    db: AsyncSession = Depends(get_db), club=Depends(get_current_club),
):
    """Past results against several opponents at once, for the Fixtures and
    Results roundups (a row each). ``o`` is each opponent, ``g`` the grade for
    the same position ('' for every grade); one answer per ``o``, in order, up
    to 40. A GET: it only reads, and a capability held at View may read."""
    from app.services.social_head_to_head import head_to_head_many, MAX_BATCH
    from app.services.social_competition import is_association
    items = [{"opponent": opp, "grade": (g[i] if i < len(g) else "")} for i, opp in enumerate(o[:MAX_BATCH])]
    if is_association(club):
        return {"results": [{"found": False, "opponent": it["opponent"] or None, "reason": "an association workspace has no games of its own",
                             "meetings": 0, "wins": 0, "losses": 0, "draws": 0, "ties": 0, "no_result": 0, "form": [], "recent": []} for it in items]}
    try:
        return {"results": await head_to_head_many(db, club, items)}
    except Exception as exc:
        log.exception("social head to head batch failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Head to head error: {exc}") from exc


@router.get("/social/recent-form/batch", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_recent_form_batch(
    g: list[str] = Query(default=[]), on: list[str] = Query(default=[]),
    o: list[str] = Query(default=[]), r: list[str] = Query(default=[]),
    db: AsyncSession = Depends(get_db), club=Depends(get_current_club),
):
    """Each roundup row's team form: the last five results in that grade,
    against anyone, for the Fixtures and Results roundups. ``g`` is each row's
    grade; ``on``, ``o`` and ``r`` (same position) are the round day, the
    opponent and, on a Results post, the row's own W or L, which stands in as
    the newest result. One answer per ``g``, in order, up to 40. A GET: it
    only reads, and a capability held at View may read."""
    from app.services.social_head_to_head import recent_form_many, MAX_BATCH
    from app.services.social_competition import is_association
    pick = lambda lst, i: lst[i] if i < len(lst) else ""  # noqa: E731
    items = [{"grade": grade, "on": pick(on, i), "opponent": pick(o, i), "outcome": pick(r, i)} for i, grade in enumerate(g[:MAX_BATCH])]
    if is_association(club):
        return {"results": [{"found": False, "kind": "form", "opponent": None, "grade": it["grade"] or None,
                             "reason": "an association workspace has no games of its own",
                             "meetings": 0, "wins": 0, "losses": 0, "draws": 0, "ties": 0, "no_result": 0, "form": [], "recent": []} for it in items]}
    try:
        return {"results": await recent_form_many(db, club, items)}
    except Exception as exc:
        log.exception("social recent form batch failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Recent form error: {exc}") from exc


@router.get("/social/results", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_results(
    q: str = "", live: bool = False, db: AsyncSession = Depends(get_db), club=Depends(get_current_club),
):
    """Recent completed results across the club's grades, grouped by match-day,
    for the BetterSocials Results roundup posts. Scores come from each match's
    scorecard — the same Grassroots source as the single-scorecard import.

    ``q`` (optional) is a pasted match link/ID that anchors the pull on that
    match's round instead — the whole round's completed club matches, however
    far back, not just the last 90 days.

    ``live`` also returns the matches still in play, as rows whose outcome is
    ``LIVE`` and whose margin reads ``IN PROGRESS``."""
    from app.services.social_rounds import social_results, social_results_for_reference
    from app.services.social_competition import is_association, competition_results, needs_link
    try:
        if is_association(club):
            return await competition_results(db, club, q, include_live=live) if q.strip() else needs_link()
        if q.strip():
            return await social_results_for_reference(db, club, q, include_live=live)
        return await social_results(db, club, include_live=live)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("social results import failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Results import error: {exc}") from exc


@router.get("/social/potm/{match_id}", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_potm(match_id: str, db: AsyncSession = Depends(get_db), club=Depends(get_current_club)):
    """Player-of-the-match shortlist for one match — our side's batting, bowling
    and fielding lines from the Grassroots scorecard, ranked by a simple points
    blend, for the BetterSocials POTM post."""
    from app.services.social_rounds import social_potm
    from app.services.social_competition import is_association, competition_potm
    try:
        if is_association(club):
            return await competition_potm(db, club, match_id)
        return await social_potm(db, club, match_id)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("social potm %s failed for %s", match_id, getattr(club, "id", "?"))
        raise HTTPException(500, f"Player of the match error: {exc}") from exc


@router.get("/social/totw", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_totw(
    q: str = "", db: AsyncSession = Depends(get_db), club=Depends(get_current_club),
    date_from: str = "", date_to: str = "", scope: str = "all", mode: str = "week",
    cap: int = Query(0, ge=0, le=11),
):
    """Team-of-the-week pool for the BetterSocials post: every completed club
    match in one round, each performance scored with the same points as the
    player of the match, pooled across grades and ranked best first.

    ``date_from`` and ``date_to`` (ISO days) name the round as a period, for a
    club whose round runs Tuesday to Sunday. Otherwise ``q`` (optional) is a
    pasted match link/ID naming the round, and with none it is the club's latest
    match-day and the games within a weekend of it. ``scope`` is ``all``,
    ``junior`` or ``senior``. ``mode`` is ``week`` (finished matches only) or
    ``round`` (also matches still in play, flagged ``live``). The post takes its
    team off the front of the list.

    In an association workspace the pool is every club in the linked grade's
    round, and ``cap`` (0 for none) is the most players one club may have in
    the team: anyone past it is moved below everyone who fits."""
    from app.services.social_rounds import social_totw
    from app.services.social_competition import is_association, competition_totw
    try:
        if is_association(club):
            return await competition_totw(db, club, q, mode, cap)
        return await social_totw(db, club, q, date_from, date_to, scope, mode)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("social totw failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Team of the week error: {exc}") from exc


@router.get("/social/competition/lineups", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_competition_lineups(q: str = "", db: AsyncSession = Depends(get_db), club=Depends(get_current_club)):
    """Both published sides of every match in a linked grade round, for a lineup
    post in an association workspace. Refused for a club: a club's lineups come
    from BetterSelect or its own Lineups list."""
    from app.services.social_competition import is_association, competition_lineups, needs_link
    if not is_association(club):
        raise HTTPException(404, "Only an association workspace reads a whole grade")
    if not q.strip():
        return needs_link()
    try:
        return await competition_lineups(db, club, q)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("social competition lineups failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Lineups import error: {exc}") from exc


@router.get("/social/crests", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_crests(db: AsyncSession = Depends(get_db), club=Depends(get_current_club)):
    """An association workspace's crest library: every club a pull has named,
    with the crest a post draws, the versions it was made from and its colours."""
    from app.services.social_competition import is_association
    from app.services.association_crests import list_crests
    if not is_association(club):
        raise HTTPException(404, "Only an association workspace keeps a crest library")
    return {"crests": await list_crests(db, club.id)}


class CrestUpdate(BaseModel):
    use_cleaned: bool | None = None
    cut_style: str | None = None   # auto, plain (background off) or edge (on a white die-cut edge)
    colour: str | None = None
    drop_upload: bool | None = None


@router.patch("/social/crests/{ca_org_id}", dependencies=[Depends(require_module("socials"))])
async def patch_social_crest(
    ca_org_id: str, req: CrestUpdate, db: AsyncSession = Depends(get_db), club=Depends(get_current_club),
    current_user: User = Depends(require_cap(MANAGE_SOCIAL)),
):
    """Choose the cleaned or original crest, set its colour by hand (null hands
    it back to the crest) or go back from an upload to Cricket Australia's crest.
    Only the keys sent change."""
    from app.services.social_competition import is_association
    from app.services.association_crests import update_crest, list_crests
    if not is_association(club):
        raise HTTPException(404, "Only an association workspace keeps a crest library")
    if req.cut_style is not None and req.cut_style not in ("auto", "plain", "edge"):
        raise HTTPException(422, "Cut style must be auto, plain or edge")
    if req.colour and not re.fullmatch(r"#[0-9a-fA-F]{6}", req.colour):
        raise HTTPException(422, "Colour must be a hex like #1a4eb8")
    fields = {k: getattr(req, k) for k in req.model_fields_set}
    if not await update_crest(db, club.id, ca_org_id, fields):
        raise HTTPException(404, "That club is not in the crest library")
    return {"crests": await list_crests(db, club.id)}


@router.post("/social/crests/{ca_org_id}/upload", dependencies=[Depends(require_module("socials"))])
async def upload_social_crest(
    ca_org_id: str, file: UploadFile = File(...), db: AsyncSession = Depends(get_db),
    club=Depends(get_current_club), current_user: User = Depends(require_cap(MANAGE_SOCIAL)),
):
    """A person's own crest for a club in the library (for example one cut out
    in the image editor). Kept until they go back to Cricket Australia's."""
    from app.services.social_competition import is_association
    from app.services.association_crests import upload_crest, list_crests
    if not is_association(club):
        raise HTTPException(404, "Only an association workspace keeps a crest library")
    data = await file.read(5_000_001)
    if len(data) > 5_000_000:
        raise HTTPException(413, "That picture is over 5MB")
    if not await upload_crest(db, club.id, ca_org_id, data, getattr(current_user, "id", None)):
        raise HTTPException(422, "That is not a picture we can read, or the club is not in the library")
    return {"crests": await list_crests(db, club.id)}


@router.get("/social/competition/matches", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_competition_matches(q: str = "", club=Depends(get_current_club)):
    """The matches in a linked grade round, to pick one for a scorecard, a match
    summary or a player of the match post in an association workspace."""
    from app.services.social_competition import is_association, competition_matches, needs_link
    if not is_association(club):
        raise HTTPException(404, "Only an association workspace reads a whole grade")
    if not q.strip():
        return needs_link()
    try:
        return await competition_matches(q)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("social competition matches failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Match list error: {exc}") from exc


@router.get("/social/debuts", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_debuts(
    player_ids: str = "", before: str = "",
    db: AsyncSession = Depends(get_db), club=Depends(get_current_club),
):
    """Which of a lineup's players have nothing on record before the match date,
    so the BetterSocials lineup posts can tag them as debutants.

    ``player_ids`` is a comma separated list of this club's player ids and
    ``before`` an optional ISO date (the match day; today when absent). The
    answer is a suggestion: the editor lets the admin flip any tag by hand."""
    from datetime import date as _date
    from app.services.social_debuts import parse_ids, social_debuts
    on = None
    if before.strip():
        try:
            on = _date.fromisoformat(before.strip()[:10])
        except ValueError:
            raise HTTPException(400, "before must be an ISO date (YYYY-MM-DD)")
    try:
        return await social_debuts(db, club, parse_ids(player_ids), on)
    except Exception as exc:
        log.exception("social debuts failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Debut check error: {exc}") from exc


@router.get("/social/milestone-watch", dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials"))])
async def get_social_milestone_watch(
    player_ids: str = "", on: str = "",
    db: AsyncSession = Depends(get_db), club=Depends(get_current_club),
):
    """Upcoming club milestones for a lineup's players, for the BetterSocials
    lineup posts: a gold badge beside a name and a "Milestone watch" strip.

    ``player_ids`` is a comma separated list of this club's player ids and ``on``
    the match day (ISO, today when absent). The figures and the thresholds are
    the Milestones page's own, read through the club's increments. The answer
    carries ``freshness`` (``fresh``, ``stale`` or ``unknown``): ``stale`` means
    the last round has not been pulled yet, and the editor will not make the post
    until it has been."""
    from datetime import date as _date
    from app.services.social_milestones import parse_ids, social_milestones
    day = None
    if on.strip():
        try:
            day = _date.fromisoformat(on.strip()[:10])
        except ValueError:
            raise HTTPException(400, "on must be an ISO date (YYYY-MM-DD)")
    try:
        return await social_milestones(db, club, parse_ids(player_ids), day)
    except Exception as exc:
        log.exception("social milestone watch failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Milestone watch error: {exc}") from exc


async def _get_social_scorecard_inner(match_id: str, db: AsyncSession, club=None, workspace=None):
    raw = await get_match_scorecard(match_id)
    if raw is None:
        raise HTTPException(404, "Scorecard not found — match may be PlayHQ-only or not yet completed")

    match_summary = raw.get("matchSummary") or {}
    teams_raw = raw.get("teams") or []
    innings_list = raw.get("innings") or []

    def find_team(tid, exclude=None):
        if tid:
            t = next((t for t in teams_raw if str(t.get("id", "")).lower() == tid), None)
            if t:
                return t
        # Unresolvable id (or none at all, e.g. an innings that carries no
        # battingTeamId) — fall back to a team, but never the one already
        # claimed by the other side. Without `exclude`, a failure to resolve
        # BOTH sides' ids used to make this return the exact same object
        # twice, rendering one team's name on both cards with the other
        # side's data silently dropped.
        return next((t for t in teams_raw if t is not exclude), (teams_raw[0] if teams_raw else {}))

    # "home"/"away" below means "batted first" / "batted second", not the
    # ground's literal home/away designation — which side has home ground is
    # unrelated to who bats first (a team can win the toss and bat first away
    # from home; the reported match had the away side batting first), and a
    # proper scorebook reads left to right in batting order regardless of
    # whose home ground it was. The frontend template already renders `home`
    # on the left labelled "1ST INNINGS" and `away` on the right labelled
    # "2ND INNINGS", so this is the one place that mapping has to be correct.
    sorted_innings = sorted(
        innings_list, key=lambda i: i.get("inningsOrder") or i.get("inningsNumber") or 1
    )
    home_inn = sorted_innings[0] if sorted_innings else {}
    away_inn = sorted_innings[1] if len(sorted_innings) > 1 else {}
    home_id = _team_id_from_inn(home_inn)
    away_id = _team_id_from_inn(away_inn)
    # Cross-fill from whichever side DID resolve, so a one-sided miss (the
    # common case — one innings object missing battingTeamId) still lands the
    # other side on the correct, different team rather than the `find_team`
    # exclude fallback's blunter "just pick a different team" guess below.
    if not home_id and away_id:
        home_id = next(
            (str(t.get("id", "")).lower() for t in teams_raw if str(t.get("id", "")).lower() != away_id), None
        )
    if not away_id and home_id:
        away_id = next(
            (str(t.get("id", "")).lower() for t in teams_raw if str(t.get("id", "")).lower() != home_id), None
        )
    home_team_raw = find_team(home_id)
    away_team_raw = find_team(away_id, exclude=home_team_raw)

    # Collect all participantIds to look up names from DB
    all_pids: set[str] = set()
    for inn in [home_inn, away_inn]:
        for row in (inn.get("batting") or []):
            if row.get("participantId"):
                all_pids.add(row["participantId"])
        for row in (inn.get("bowling") or []):
            if row.get("participantId"):
                all_pids.add(row["participantId"])

    # Build merge-redirect map: removed player UUID → kept player UUID (transitive, no cycles)
    try:
        merge_res = await db.execute(
            text("SELECT removed_player_id::text AS r, keep_player_id::text AS k "
                 "FROM merge_logs WHERE undone_at IS NULL")
        )
        raw_merge = {row.r: row.k for row in merge_res.mappings().all()}
    except Exception:
        log.exception("merge_logs lookup failed for scorecard %s", match_id)
        await _rollback_keeping(db, club, workspace)
        raw_merge = {}

    def _resolve_merge(rid, seen=None):
        seen = seen or set()
        if rid in seen or rid not in raw_merge:
            return rid
        seen.add(rid)
        return _resolve_merge(raw_merge[rid], seen)

    merged_away: dict[str, str] = {k: _resolve_merge(k) for k in raw_merge}

    # Include kept-player IDs in the DB query so redirected lookups succeed
    for removed_id in list(all_pids):
        kept = merged_away.get(removed_id.lower())
        if kept:
            all_pids.add(kept)

    name_map: dict[str, tuple[str, str]] = {}  # participantId -> (first, last)
    if all_pids:
        pid_uuids = []
        for p in all_pids:
            try:
                pid_uuids.append(uuid.UUID(p))
            except (ValueError, AttributeError, TypeError):
                continue
        if pid_uuids:
            try:
                res = await db.execute(select(Player).where(Player.id.in_(pid_uuids)))
                for p in res.scalars().all():
                    raw_name = (p.display_name or p.name or "").strip()
                    if ", " in raw_name:
                        # "Surname, Firstname" → last="SURNAME", first="Firstname"
                        last_part, first_part = raw_name.split(", ", 1)
                        first = first_part.strip()
                        last = last_part.strip().upper()
                    else:
                        parts = raw_name.split()
                        if len(parts) >= 2:
                            first = " ".join(parts[1:])
                            last = parts[0].upper()
                        else:
                            first = ""
                            last = parts[0].upper() if parts else ""
                    last = last.rstrip(".,;:")
                    name_map[str(p.id).lower()] = (first, last)
            except Exception:
                log.exception("player name lookup failed for scorecard %s", match_id)
                await _rollback_keeping(db, club, workspace)

    # Build roster name map from team player lists (covers opposition players not in our DB)
    roster_name_map: dict[str, tuple[str, str]] = {}
    # Authoritative short name ("Initial Surname", e.g. "J Barendse") for every
    # roster member — the basis for the consistent "F. Surname" performer label.
    short_name_map: dict[str, str] = {}
    for team_r in teams_raw:
        for rp in ((team_r.get("players") or []) + (team_r.get("nonPlayingMembers") or [])):
            pid = (rp.get("participantId") or "").lower()
            if not pid:
                continue
            nm = rp.get("playerShortName") or rp.get("displayName") or rp.get("name")
            if nm and pid not in short_name_map:
                short_name_map[pid] = nm.strip()
            dn = rp.get("displayName") or rp.get("name") or ""
            if dn and pid not in roster_name_map:
                dn = dn.strip()
                if ", " in dn:
                    lp, fp = dn.split(", ", 1)
                    roster_name_map[pid] = (fp.strip(), lp.strip().upper().rstrip(".,;:"))
                else:
                    pts = dn.split()
                    if len(pts) >= 2:
                        # Roster displayName is "First Last": the first token is the
                        # given name, the rest the surname (the old code had this
                        # reversed, so opponents showed their first name).
                        roster_name_map[pid] = (pts[0], " ".join(pts[1:]).upper().rstrip(".,;:"))
                    else:
                        roster_name_map[pid] = ("", dn.upper().rstrip(".,;:"))

    def get_name(pid: str) -> tuple[str, str]:
        key = str(pid).lower()
        if key in name_map:
            return name_map[key]
        kept_id = merged_away.get(key)
        if kept_id and kept_id.lower() in name_map:
            return name_map[kept_id.lower()]
        return roster_name_map.get(key) or ("", "")

    def get_pid(pid: str) -> str | None:
        """The BetterStats player id for this participant (merge-resolved) when the
        player is one of ours, else None — lets the social designer match a top
        performer to their profile photo. Opposition players (roster-only) → None."""
        key = str(pid).lower()
        if key in name_map:
            return key
        kept_id = merged_away.get(key)
        if kept_id and kept_id.lower() in name_map:
            return kept_id.lower()
        return None

    def short_display(pid: str, row_name: str | None) -> str:
        """'F. SURNAME' for a performer label, derived from GR's 'Initial Surname'
        short name (per-row first, roster fallback, DB name last). Consistent for
        our players and the opposition alike — fixes the first/last-name mix-up."""
        raw = (row_name or short_name_map.get(str(pid).lower()) or "").strip()
        if not raw:
            f, l = get_name(pid)
            raw = f"{f} {l}".strip()
        if not raw:
            return ""
        if "," in raw:
            last, first = (x.strip() for x in raw.split(",", 1))
        else:
            parts = raw.split()
            if len(parts) == 1:
                return parts[0].upper().rstrip(".,;:")
            first, last = parts[0], " ".join(parts[1:])
        fi = first[:1].upper()
        last = last.strip().upper().rstrip(".,;:")
        return f"{fi}. {last}" if fi and last else (last or first.upper())

    def parse_batting(batting_rows: list) -> list:
        rows = sorted(batting_rows, key=lambda b: b.get("batOrder") or 99)
        result = []
        for i, b in enumerate(rows):
            dt = (b.get("dismissalType") or "").lower()
            dt_id = b.get("dismissalTypeId") or 0
            dnb = dt in _DNB_TYPES
            not_out = (dt_id == _NOT_OUT_ID or dt == "not out") and not dnb
            pid = b.get("participantId") or ""
            first, last = get_name(pid)
            runs = int(b.get("runsScored") or 0)
            balls = int(b.get("ballsFaced") or 0)
            result.append({
                "num": i + 1,
                "first": first,
                "last": last,
                "short": short_display(pid, b.get("playerShortName")),
                "r": runs,
                "b": balls,
                "fours": int(b.get("foursScored") or 0),
                "sixes": int(b.get("sixesScored") or 0),
                "sr": round(runs / balls * 100, 2) if balls > 0 else 0,
                "out": dt if not dnb and not not_out else ("not out" if not_out else "did not bat"),
                # "c C Cecchi b A Ricci", the way PlayCricket and a scorebook print it.
                "howOut": "" if dnb or not_out else _how_out_text(b.get("dismissalText")),
                "notOut": not_out,
                "didNotBat": dnb,
                "role": None,
                "pid": get_pid(pid),
            })
        return result

    def parse_bowling(bowling_rows: list) -> list:
        result = []
        for bw in bowling_rows:
            pid = bw.get("participantId") or ""
            first, last = get_name(pid)
            overs_raw = bw.get("oversBowled")
            overs = _overs_str(overs_raw)
            runs = int(bw.get("runsConceded") or 0)
            try:
                o_float = float(str(overs_raw or 0).replace(",", "."))
                whole = int(o_float)
                part = round((o_float - whole) * 10)
                o_float_real = whole + part / 6
            except (TypeError, ValueError):
                o_float_real = 0
            result.append({
                "first": first,
                "last": last,
                "short": short_display(pid, bw.get("playerShortName")),
                "o": overs,
                "m": int(bw.get("maidensBowled") or 0),
                "r": runs,
                "w": int(bw.get("wicketsTaken") or 0),
                "econ": round(runs / o_float_real, 2) if o_float_real > 0 else 0,
                "pid": get_pid(pid),
            })
        return result

    def parse_extras(inn: dict) -> dict:
        # GR top-level fields confirmed live off the /scores/* payload. The
        # breakdown (byes/leg-byes/no-balls/wides/penalties) sums to
        # totalExtras; penalties (PR) is real and non-trivial in junior grades
        # (a U10 game carried 24/32 of them), so it must be carried too or the
        # parts visibly fall short of the total on the scorecard.
        return {
            "total": inn.get("totalExtras") or 0,
            "b": inn.get("byesRuns") or 0,
            "lb": inn.get("legByesRuns") or 0,
            "nb": inn.get("noBalls") or 0,
            "wd": inn.get("wideBalls") or 0,
            "pr": inn.get("penalties") or 0,
        }

    def team_totals(inn: dict, batting: list):
        # GR authoritative fields (confirmed from games router)
        rs_raw = inn.get("runsScored")
        total_runs = int(rs_raw) if rs_raw is not None else (
            sum(b["r"] for b in batting if not b["didNotBat"])
            + int(inn.get("totalExtras") or 0)
        )
        wkts_raw = inn.get("numberOfWicketsFallen")
        total_wkts = int(wkts_raw) if wkts_raw is not None else sum(
            1 for b in batting if not b["notOut"] and not b["didNotBat"]
        )
        # The innings' own total-overs field is "oversBowled" (confirmed live:
        # 39.3 / 39.0) — "totalOvers"/"overs" don't exist on this payload at
        # all, so this always fell back to "0". Same field the overs-allotment
        # guess below already reads correctly off each innings.
        overs_raw = inn.get("oversBowled")
        overs = _overs_str(overs_raw) if overs_raw is not None else "0"
        try:
            o_float = float(str(overs_raw or 0))
            whole = int(o_float)
            part = round((o_float - whole) * 10)
            o_real = whole + part / 6
        except (TypeError, ValueError):
            o_real = 0
        rr = round(total_runs / o_real, 2) if o_real > 0 else 0
        return str(total_runs), total_wkts, overs, str(rr)

    def build_team(team_raw: dict, inn: dict, default_color: str) -> dict:
        # inn = the innings THIS team batted — its own "batting" array is this
        # team's card; its "bowling" array records whoever bowled THAT
        # innings, i.e. the OPPONENT, which is exactly what a proper
        # scorebook nests directly below a team's batting: not their own
        # figures from the other innings, but the bowling that dismissed
        # them. (Previously each side's card carried its OWN bowling from the
        # innings it bowled, contradicting the "{OPPONENT} BOWLING" heading
        # the template already renders above it.)
        batting = parse_batting(inn.get("batting") or [])
        bowling = parse_bowling(inn.get("bowling") or [])
        name = (team_raw.get("displayName") or team_raw.get("name") or "TEAM").upper()
        short = "".join(w[0] for w in name.split()[:3])
        total, wickets, overs, rr = team_totals(inn, batting)
        # A scorecard's team carries its crest on the owning club, not on the
        # team itself, so without this read every side drew its monogram.
        logo_url = (team_raw.get("logoUrl") or team_raw.get("logo") or
                    team_raw.get("imageUrl") or team_raw.get("image") or
                    (team_raw.get("owningOrganisation") or {}).get("logoUrl") or None)
        return {
            "name": name,
            "short": short,
            "color": default_color,
            "logo": logo_url,
            "monogram": short,
            "total": total,
            "wickets": wickets,
            "overs": overs,
            "runRate": rr,
            "batting": batting,
            "bowling": bowling,
            "extras": parse_extras(inn),
        }

    home = build_team(home_team_raw, inn=home_inn, default_color="#1a4eb8")
    away = build_team(away_team_raw, inn=away_inn, default_color="#cc1f2c")

    # Each side's real club, so the post carries that club's own crest and
    # colour instead of the generic blue/red the two cards used to get
    # regardless of who was playing. Our own club wins where the match names
    # it — a club posting about its own game should be in its own colours.
    home_org = await _org_for_team(home_team_raw, home["name"], db, club)
    away_org = await _org_for_team(away_team_raw, away["name"], db, club)
    # Two sides can't both be us. If the name match claimed our club twice,
    # keep it for whichever side the owning-organisation id actually named.
    if club is not None and home_org is club and away_org is club:
        home_own = ((home_team_raw.get("owningOrganisation") or {}).get("id") or "")
        if str(home_own).lower() != str(club.id).lower():
            home_org = None
        else:
            away_org = None
    for side, org in ((home, home_org), (away, away_org)):
        # An archived club's stored crest and colour are an old upload: take Cricket
        # Australia's own instead (our own club is never treated this way).
        if org is not None and org is not club and getattr(org, "archived_at", None) is not None:
            org = None
        if org is not None:
            side["color"] = _org_colour(org) or side["color"]
            # A crest the club uploaded to us beats whatever Grassroots has:
            # it's the one they chose, and it's served from our own domain
            # rather than a hotlink that can 404 mid-render.
            side["logo"] = _org_logo_url(org) or side.get("logo")

    # An association workspace owns neither side: each prints its crest from the
    # workspace's library (background taken off) in the colour read from it.
    if workspace is not None:
        from app.services.association_crests import resolve_crests
        entries = []
        for team_raw in (home_team_raw, away_team_raw):
            own = team_raw.get("owningOrganisation") or {}
            entries.append(((own.get("id") or "").lower() or None, own.get("logoUrl"), own.get("name")))
        crests = await resolve_crests(db, workspace, entries, [home.get("logo"), away.get("logo")])
        for side, c in zip((home, away), crests):
            if c["logo"]:
                side["logo"] = c["logo"]
            if c["colour"]:
                side["color"] = c["colour"]
            if c["colour2"]:
                side["color2"] = c["colour2"]

    # Result, venue, date and match type live at the TOP level of a /scores/*
    # match, not on matchSummary (which only carries `resultText` + `teams`) —
    # reading them off matchSummary alone silently produced a post with no
    # date, no venue and a bare "RESULT". The matchSummary lookups are kept
    # first so an upstream shape that does carry them still wins.
    result_text = (
        match_summary.get("result")
        or match_summary.get("resultText")
        or match_summary.get("statusText")
        or raw.get("resultText")
        or "RESULT"
    ).upper()
    venue = ((match_summary.get("venue") or raw.get("venue")) or {}).get("name") or ""
    date_raw = (
        match_summary.get("dateTimeUTC")
        or match_summary.get("startDateTime")
        or ((raw.get("matchSchedule") or [{}])[0] or {}).get("startDateTime")
        or ""
    )
    date_str = date_raw[:10] if date_raw else ""
    grade_obj = raw.get("grade") or match_summary.get("grade") or {}
    grade_name = (grade_obj.get("name") or "").upper()
    round_raw = match_summary.get("round") or raw.get("round") or ""
    if isinstance(round_raw, dict):
        round_name = round_raw.get("name") or round_raw.get("shortName") or ""
    else:
        round_name = str(round_raw)
    # "Round 7" needs the prefix; "Semi Finals" and "Grand Final" already read
    # as the round they are, so don't turn them into "ROUND Semi Finals".
    round_label = round_name.strip()
    if round_label and not re.search(r"[a-z]", round_label, re.I):
        round_label = f"ROUND {round_label}"
    match_type = (raw.get("matchType") or "").strip()
    # Nothing upstream states the allotment, so take the longest innings bowled
    # — right for any innings that went the distance, and a far better guess
    # than a flat 20 on a 50-over game. It stays editable on the form.
    bowled = [
        int(float(i.get("oversBowled") or 0))
        for i in innings_list
        if i.get("oversBowled")
    ]

    meta = {
        "competition": grade_name,
        "round": round_label or "ROUND",
        "format": (match_type or "T20").upper(),
        "overs": max(bowled) if bowled else 20,
        "venue": venue,
        "date": date_str,
        "toss": "",
        "result": result_text,
        "series": "",
        "motm": {"first": "", "last": "", "team": "", "line": ""},
    }

    return {"meta": meta, "home": home, "away": away}


# ─── Venue merges ──────────────────────────────────────────────────────────────
# Cricket Australia's cards can spell one ground two ways ("WACA", "W.A.C.A. Ground"). A club
# merges them here into one name; every venue read (StatLab, the player profile, BetterIQ) folds
# the spellings through `venue_names.venue_sql`. The games keep the card's own spelling. Undo
# marks the row, never deletes it.

def _venue_universe_sql() -> str:
    """Every game the club was a side in, with its ground before any merge (the card's, else the
    one the club typed): the same "one of the two sides" test StatLab and the venue picker use."""
    from app.services.venue_names import raw_venue_sql
    raw = raw_venue_sql("g.venue", "CAST(:org AS UUID)", game_id="g.id")
    return f"""
        SELECT spelling FROM (
            SELECT {raw} AS spelling
            FROM v_effective_games g
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            WHERE (s.organisation_id = CAST(:org AS UUID)
                   OR g.home_org_id = CAST(:org AS UUID)
                   OR g.away_org_id = CAST(:org AS UUID))
        ) x WHERE spelling IS NOT NULL
    """


@router.get("/venues")
async def list_venues(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """The club's grounds as the cards spell them, with games, and the name each reads as.

    One row per written spelling (trimmed), since that is what the site shows apart until it is
    merged. A merge is keyed on the spelling's key (case and runs of spaces ignored,
    `venue_names.venue_key`), so it also covers spellings that differ only that way. `name` is
    what the site shows; `merge_id` is the live merge that renames it, if any."""
    from app.services.venue_names import venue_key_sql
    org = str(club.id)
    rows = (await db.execute(text(f"""
        WITH u AS ({_venue_universe_sql()}),
        k AS (SELECT {venue_key_sql('spelling')} AS key, spelling, COUNT(*)::int AS games
              FROM u GROUP BY 1, 2)
        SELECT k.key, k.spelling, k.games, va.id AS merge_id, va.canonical_name
        FROM k
        LEFT JOIN venue_aliases va
               ON va.org_id = CAST(:org AS UUID) AND va.alias_key = k.key AND va.undone_at IS NULL
        ORDER BY LOWER(COALESCE(va.canonical_name, k.spelling)), k.games DESC, k.spelling
    """), {"org": org})).mappings().all()
    return [
        {
            "key": r["key"], "spelling": r["spelling"], "games": r["games"],
            "name": r["canonical_name"] or r["spelling"],
            "merge_id": r["merge_id"],
        }
        for r in rows
    ]


class MergeVenuesRequest(BaseModel):
    spellings: list[str]
    name: str


@router.post("/merge-venues")
async def merge_venues(
    req: MergeVenuesRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Read every spelling in `spellings` as `name` from now on. One spelling with a new name is a
    rename. A spelling already merged elsewhere moves to this name (the old merge is marked
    undone), and spellings that were merged INTO one of these follow it to the new name."""
    from app.services.venue_names import venue_key
    org = str(club.id)
    name = re.sub(r"\s+", " ", (req.name or "").strip())
    if not name:
        raise HTTPException(status_code=400, detail="Give the ground a name")
    if len(name) > 200:
        raise HTTPException(status_code=400, detail="That name is too long")
    # key -> every written form given for it. One merge row covers the key.
    spellings: dict[str, list[str]] = {}
    for sp in req.spellings or []:
        k = venue_key(sp)
        if k:
            spellings.setdefault(k, []).append(re.sub(r"\s+", " ", sp.strip()))
    if not spellings:
        raise HTTPException(status_code=400, detail="Pick at least one venue")
    if len(spellings) > 50:
        raise HTTPException(status_code=400, detail="Merge at most 50 venues at once")

    # Merges that point at one of these spellings follow it to the new name, so nothing is left
    # pointing at a name that no longer shows anywhere.
    live = (await db.execute(text(
        "SELECT id, alias_key, canonical_name FROM venue_aliases "
        "WHERE org_id = CAST(:org AS UUID) AND undone_at IS NULL"), {"org": org})).mappings().all()
    followers = [r["id"] for r in live
                 if venue_key(r["canonical_name"]) in spellings and r["alias_key"] not in spellings]
    if followers:
        await db.execute(text(
            "UPDATE venue_aliases SET canonical_name = :name WHERE id = ANY(:ids)"),
            {"name": name, "ids": followers})

    await db.execute(text(
        "UPDATE venue_aliases SET undone_at = NOW() "
        "WHERE org_id = CAST(:org AS UUID) AND undone_at IS NULL AND alias_key = ANY(:keys)"),
        {"org": org, "keys": list(spellings)})
    written = []
    for k, forms in spellings.items():
        if all(f == name for f in forms) and venue_key(name) == k and len(forms) == 1:
            # The one spelling given already reads as this name. Spellings of the same key
            # written another way still need the row, so only a lone exact match is skipped.
            continue
        sp = forms[0]
        row = (await db.execute(text(
            "INSERT INTO venue_aliases (org_id, alias_key, alias_name, canonical_name, merged_by) "
            "VALUES (CAST(:org AS UUID), :k, :sp, :name, :by) RETURNING id"),
            {"org": org, "k": k, "sp": sp, "name": name, "by": current_user.id})).first()
        written.append({"id": row[0], "spelling": sp})

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=org, user_id=current_user.id,
        action="merge_venues", target_type="venue", target_id=name[:120],
        details={"name": name, "spellings": [f for fs in spellings.values() for f in fs],
                 "merge_ids": [w["id"] for w in written], "followed": followers},
    )
    await db.commit()
    _refresh_after_venue_change(club.id)
    return {"status": "merged", "name": name, "merged": written, "followed": len(followers)}


@router.get("/venue-merges")
async def venue_merge_history(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    rows = (await db.execute(text("""
        SELECT id, merged_at, alias_name, canonical_name, undone_at
        FROM venue_aliases WHERE org_id = CAST(:org AS UUID)
        ORDER BY merged_at DESC, id DESC LIMIT 200
    """), {"org": str(club.id)})).mappings().all()
    return [
        {"id": r["id"], "merged_at": r["merged_at"].isoformat() if r["merged_at"] else None,
         "spelling": r["alias_name"], "name": r["canonical_name"], "undone": r["undone_at"] is not None}
        for r in rows
    ]


class UndoVenueMergeRequest(BaseModel):
    merge_id: int


@router.post("/undo-venue-merge")
async def undo_venue_merge(
    req: UndoVenueMergeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """The spelling reads as the card has it again. The row is kept, marked undone."""
    row = (await db.execute(text("""
        UPDATE venue_aliases SET undone_at = NOW()
        WHERE id = :id AND org_id = CAST(:org AS UUID) AND undone_at IS NULL
        RETURNING alias_name, canonical_name
    """), {"id": req.merge_id, "org": str(club.id)})).first()
    if row is None:
        raise HTTPException(status_code=404, detail="That merge was not found or is already undone")
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=str(club.id), user_id=current_user.id,
        action="undo_merge_venues", target_type="venue_merge", target_id=str(req.merge_id),
        details={"spelling": row[0], "name": row[1]},
    )
    await db.commit()
    _refresh_after_venue_change(club.id)
    return {"status": "undone", "spelling": row[0]}


# ─── Typed venues for games whose card names none ─────────────────────────────
# A source can drop a game's ground (Play-Cricket wiped many old ones). The club types it here.
# Stored in `game_venue_fills`, never on the game row, so a resync or Full Rebuild cannot wipe it,
# and it only fills a blank: when the card has a ground again, the card wins.

_CLUB_GAME = """(s.organisation_id = CAST(:org AS UUID)
                 OR g.home_org_id = CAST(:org AS UUID)
                 OR g.away_org_id = CAST(:org AS UUID))"""


@router.get("/venues/games")
async def games_missing_venue(
    season_id: str | None = Query(None),
    include_filled: bool = Query(True),
    # Up to 10,000 so the screen can filter a club's whole history in the browser (1,943 games
    # with no ground on one club). Each row is a few short strings.
    limit: int = Query(200, ge=1, le=10000),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """The club's games whose card names no ground, newest first, each with the venue the club
    typed for it (if any). `season_id` narrows to one of the club's seasons."""
    org = str(club.id)
    params: dict = {"org": org, "limit": limit}
    season_clause = ""
    if season_id:
        try:
            uuid.UUID(season_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Unknown season")
        params["season"] = season_id
        season_clause = "AND s.id = CAST(:season AS UUID)"
    filled_clause = "" if include_filled else "AND f.id IS NULL"
    rows = (await db.execute(text(f"""
        SELECT g.id::text AS game_id, g.played_at, g.home_team, g.away_team,
               COALESCE(gr.display_name_override, gr.name) AS grade, s.name AS season,
               f.id AS fill_id, f.venue AS typed_venue
        FROM v_effective_games g
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        LEFT JOIN game_venue_fills f
               ON f.org_id = CAST(:org AS UUID) AND f.game_id = g.id AND f.cleared_at IS NULL
        WHERE {_CLUB_GAME}
          AND COALESCE(TRIM(g.venue), '') = ''
          {season_clause} {filled_clause}
        ORDER BY g.played_at DESC NULLS LAST, g.id
        LIMIT :limit
    """), params)).mappings().all()
    counts = (await db.execute(text(f"""
        SELECT COUNT(*)::int AS missing, COUNT(f.id)::int AS filled
        FROM v_effective_games g
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        LEFT JOIN game_venue_fills f
               ON f.org_id = CAST(:org AS UUID) AND f.game_id = g.id AND f.cleared_at IS NULL
        WHERE {_CLUB_GAME} AND COALESCE(TRIM(g.venue), '') = '' {season_clause}
    """), params)).mappings().first()
    return {
        "games": [
            {"game_id": r["game_id"], "played_at": r["played_at"].isoformat() if r["played_at"] else None,
             "home_team": r["home_team"], "away_team": r["away_team"], "grade": r["grade"],
             "season": r["season"], "fill_id": r["fill_id"], "venue": r["typed_venue"]}
            for r in rows
        ],
        "no_venue_on_card": counts["missing"],
        "typed": counts["filled"],
    }


class FillVenuesRequest(BaseModel):
    game_ids: list[str]
    venue: str
    # Also set games whose card names a ground (the club is correcting the card). Off for the list's
    # bulk fill, which only fills blanks; on for the one game found from a pasted link.
    override: bool = False


@router.post("/venues/fill")
async def fill_venues(
    req: FillVenuesRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Type the ground for one or more games. A game the club was not a side in is refused. A game
    whose card names a ground is skipped and listed, unless `override` is set: then the typed ground
    wins for the club, and the card is kept as it is, so clearing it puts the card's ground back."""
    org = str(club.id)
    venue = re.sub(r"\s+", " ", (req.venue or "").strip())
    if not venue:
        raise HTTPException(status_code=400, detail="Type the ground's name")
    if len(venue) > 200:
        raise HTTPException(status_code=400, detail="That name is too long")
    ids: list[str] = []
    for gid in req.game_ids or []:
        try:
            ids.append(str(uuid.UUID(str(gid))))
        except ValueError:
            continue
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise HTTPException(status_code=400, detail="Pick at least one game")
    if len(ids) > 500:
        raise HTTPException(status_code=400, detail="Set at most 500 games at once")
    found = (await db.execute(text(f"""
        SELECT g.id::text AS id, COALESCE(TRIM(g.venue), '') <> '' AS has_card_venue
        FROM v_effective_games g
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        WHERE g.id = ANY(CAST(:ids AS uuid[])) AND {_CLUB_GAME}
    """), {"ids": ids, "org": org})).mappings().all()
    ours = {r["id"]: r["has_card_venue"] for r in found}
    unknown = [i for i in ids if i not in ours]
    if unknown:
        raise HTTPException(status_code=404, detail=f"{len(unknown)} of those games are not your club's")
    skipped = [] if req.override else [i for i in ids if ours[i]]
    todo = [i for i in ids if req.override or not ours[i]]
    if todo:
        await db.execute(text(
            "UPDATE game_venue_fills SET cleared_at = NOW() "
            "WHERE org_id = CAST(:org AS UUID) AND game_id = ANY(CAST(:ids AS uuid[])) AND cleared_at IS NULL"),
            {"org": org, "ids": todo})
        await db.execute(text(
            "INSERT INTO game_venue_fills (org_id, game_id, venue, set_by) "
            "SELECT CAST(:org AS UUID), x, :venue, :by FROM unnest(CAST(:ids AS uuid[])) AS x"),
            {"org": org, "ids": todo, "venue": venue, "by": current_user.id})
        from app.services.audit_log import log_activity
        await log_activity(
            db, org_id=org, user_id=current_user.id,
            action="fill_game_venues", target_type="venue", target_id=venue[:120],
            details={"venue": venue, "game_ids": todo},
        )
    await db.commit()
    if todo:
        _refresh_after_venue_change(club.id)
    return {"status": "saved", "venue": venue, "saved": len(todo), "skipped_card_has_venue": skipped}


class ClearVenueFillRequest(BaseModel):
    game_id: str


@router.post("/venues/clear")
async def clear_venue_fill(
    req: ClearVenueFillRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Take back a typed venue: the game reads as having no ground again. The row is kept."""
    try:
        gid = str(uuid.UUID(req.game_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Unknown game")
    row = (await db.execute(text("""
        UPDATE game_venue_fills SET cleared_at = NOW()
        WHERE org_id = CAST(:org AS UUID) AND game_id = CAST(:g AS UUID) AND cleared_at IS NULL
        RETURNING venue
    """), {"org": str(club.id), "g": gid})).first()
    if row is None:
        raise HTTPException(status_code=404, detail="That game has no typed venue")
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=str(club.id), user_id=current_user.id,
        action="clear_game_venue", target_type="game", target_id=gid, details={"venue": row[0]},
    )
    await db.commit()
    _refresh_after_venue_change(club.id)
    return {"status": "cleared"}


def _refresh_after_venue_change(org_id) -> None:
    """Kept StatLab and public payloads name grounds, so rebuild them (in the background)."""
    try:
        from app.services import public_cache
        public_cache.schedule(org_id, "venue_merge", delay=0.0)
    except Exception:  # a cache refresh never fails the merge itself
        logging.getLogger(__name__).exception("venue merge: cache refresh not scheduled")


# ─── Typed captains for games whose card names none ───────────────────────────
# Older cards (and some sources) carry no captain flag, so captain records, the captain filter in
# StatLab and BetterIQ's captaincy figures miss those games. The club picks the captain here, one
# game at a time, from the players on that game's card.
#
# A synced game's pick goes in `game_captain_fills`, never on the game, so a resync or Full Rebuild
# keeps it, and `v_game_roles` counts it only while the card names no captain for the club: the card
# wins when it has one. A hand-entered game's pick is set on the game itself (`manual_game_roles`),
# the same field its editor sets.

def _our_card_captain_sql(game: str) -> str:
    """True when the card (or a manual game's own roles) names a captain from the club's side."""
    return f"""(
        EXISTS (SELECT 1 FROM game_appearances ga
                JOIN players cp ON cp.id = ga.player_id AND cp.organisation_id = CAST(:org AS UUID)
                WHERE ga.game_id = {game} AND ga.is_captain)
        OR EXISTS (SELECT 1 FROM manual_game_roles mr
                   JOIN players cp ON cp.id = mr.player_id AND cp.organisation_id = CAST(:org AS UUID)
                   WHERE mr.manual_game_id = {game} AND mr.is_captain))"""


async def _our_players_in_games(db: AsyncSession, org: str, game_ids: list[str]) -> dict[str, list[dict]]:
    """{game id: [{id, name}]} for the club's players on each game's card: anyone named on the team
    sheet, or who batted, bowled or fielded. Scoped to the club's own players, so a shared fixture's
    other side never appears."""
    if not game_ids:
        return {}
    rows = (await db.execute(text("""
        SELECT src.game_id::text AS game_id, p.id::text AS id,
               COALESCE(p.display_name_override, p.name) AS name
        FROM (
            SELECT game_id, player_id FROM game_appearances WHERE game_id = ANY(CAST(:ids AS uuid[]))
            UNION SELECT game_id, player_id FROM v_effective_batting_innings WHERE game_id = ANY(CAST(:ids AS uuid[]))
            UNION SELECT game_id, player_id FROM v_effective_bowling_spells WHERE game_id = ANY(CAST(:ids AS uuid[]))
            UNION SELECT game_id, player_id FROM v_effective_fielding_stats WHERE game_id = ANY(CAST(:ids AS uuid[]))
        ) src
        JOIN players p ON p.id = src.player_id AND p.organisation_id = CAST(:org AS UUID)
        ORDER BY 3
    """), {"ids": game_ids, "org": org})).mappings().all()
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["game_id"], []).append({"id": r["id"], "name": r["name"]})
    return out


async def _captain_rows(db: AsyncSession, org: str, game_id: str | None = None) -> list[dict]:
    """The rows of the Captains screen. With no `game_id`: every club game whose card names no
    captain for the club, newest first. With one: just that game (if it is the club's), whatever its
    card says, carrying `card_captain` so the screen can say the card already names one."""
    one = game_id is not None
    params: dict = {"org": org}
    if one:
        params["gid"] = game_id
        where = "AND g.id = CAST(:gid AS UUID)"
    else:
        where = f"AND NOT {_our_card_captain_sql('g.id')}"
    card_col = """, (SELECT COALESCE(cp.display_name_override, cp.name)
                     FROM (SELECT ga.player_id FROM game_appearances ga WHERE ga.game_id = g.id AND ga.is_captain
                           UNION SELECT mr.player_id FROM manual_game_roles mr
                                 WHERE mr.manual_game_id = g.id AND mr.is_captain) c
                     JOIN players cp ON cp.id = c.player_id AND cp.organisation_id = CAST(:org AS UUID)
                     ORDER BY 1 LIMIT 1) AS card_captain""" if one else ", NULL AS card_captain"
    rows = (await db.execute(text(f"""
        SELECT g.id::text AS game_id, g.source, g.played_at, g.home_team, g.away_team,
               COALESCE(gr.display_name_override, gr.name) AS grade, s.name AS season, s.year AS season_year,
               f.id AS fill_id, f.player_id::text AS fill_player_id,
               COALESCE(fp.display_name_override, fp.name) AS fill_name {card_col}
        FROM v_effective_games g
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        LEFT JOIN game_captain_fills f
               ON f.org_id = CAST(:org AS UUID) AND f.game_id = g.id AND f.cleared_at IS NULL
        LEFT JOIN players fp ON fp.id = f.player_id
        WHERE {_CLUB_GAME} {where}
        ORDER BY g.played_at DESC NULLS LAST, g.id
    """), params)).mappings().all()
    ids = [r["game_id"] for r in rows]
    players = await _our_players_in_games(db, org, ids)
    # The BetterSelect team sheet's captain for the same fixture, when the club saved one.
    sheet = {}
    if ids:
        for r in (await db.execute(text("""
            SELECT DISTINCT ON (COALESCE(fx.playhq_id, fx.id::text))
                   COALESCE(fx.playhq_id, fx.id::text) AS game_id, fl.player_id::text AS player_id
            FROM fixtures fx
            JOIN fixture_lineups fl ON fl.fixture_id = fx.id AND fl.is_captain
            WHERE fx.organisation_id = CAST(:org AS UUID)
              AND (fx.playhq_id = ANY(CAST(:tids AS text[])) OR fx.id = ANY(CAST(:ids AS uuid[])))
        """), {"org": org, "ids": ids, "tids": ids})).mappings().all():
            sheet[r["game_id"]] = r["player_id"]
    out = []
    for r in rows:
        ours = players.get(r["game_id"]) or []
        names = {p["id"]: p["name"] for p in ours}
        sug = sheet.get(r["game_id"])
        out.append({
            "game_id": r["game_id"],
            "source": r["source"],
            "played_at": r["played_at"].isoformat() if r["played_at"] else None,
            "home_team": r["home_team"], "away_team": r["away_team"],
            "grade": r["grade"], "season": r["season"], "season_year": r["season_year"],
            "fill_id": r["fill_id"],
            "captain": ({"id": r["fill_player_id"], "name": r["fill_name"]} if r["fill_id"] else None),
            # Only offered when that player is on the card, so picking it can never be refused.
            "suggested": ({"id": sug, "name": names[sug], "from": "team_sheet"} if sug in names else None),
            "players": ours,
            "card_captain": r["card_captain"],
        })
    return out


@router.get("/captains/games")
async def games_missing_captain(
    limit: int = Query(2000, ge=1, le=5000),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """The club's games whose card names no captain for the club's side, newest first.

    Each carries the captain the club typed (if any), the captain on the BetterSelect team sheet for
    that fixture (a suggestion, if one was saved), and how many of the club's players are on the card.
    A game with none of the club's players on its card (a washout with no team sheet) is left out, as
    there is nobody to pick; `no_players` counts those."""
    games, no_players = [], 0
    for g in await _captain_rows(db, str(club.id)):
        if not g["players"]:
            no_players += 1
            continue
        games.append(g)
    return {
        "games": games[:limit],
        "missing": len(games),
        "typed": sum(1 for g in games if g["captain"]),
        "no_players": no_players,
    }


class SetCaptainRequest(BaseModel):
    game_id: str
    player_id: str


@router.post("/captains/set")
async def set_game_captain(
    req: SetCaptainRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Name the captain of one game for the club. The player must be one of the club's own on that
    game's card. When the card names a different captain, this pick wins for the club (the card is
    kept as it is). A game the club was not a side in is refused."""
    org = str(club.id)
    try:
        gid = str(uuid.UUID(req.game_id))
        pid = str(uuid.UUID(req.player_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Unknown game or player")
    game = (await db.execute(text(f"""
        SELECT g.source, {_our_card_captain_sql('g.id')} AS has_card_captain
        FROM v_effective_games g
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        WHERE g.id = CAST(:g AS UUID) AND {_CLUB_GAME}
    """), {"g": gid, "org": org})).mappings().first()
    if game is None:
        raise HTTPException(status_code=404, detail="That game is not your club's")
    # A card that names a captain can be wrong: the club's pick wins for the club (v9.170.12). The card
    # is never changed, so clearing the pick puts the card's captain back.
    card_captain = None
    if game["has_card_captain"]:
        card_captain = (await _captain_rows(db, org, game_id=gid) or [{}])[0].get("card_captain")
    ours = (await _our_players_in_games(db, org, [gid])).get(gid) or []
    pick = next((p for p in ours if p["id"] == pid), None)
    if pick is None:
        raise HTTPException(status_code=400, detail="That player is not on this game's scorecard")

    if game["source"] == "manual":
        # A hand-entered game's captain is a field of the game: set it where its editor does, keeping
        # the wicket keeper as it is.
        from app.routers.manual_entries import _set_roles
        await _set_roles(db, uuid.UUID(gid), club.id, captains=[pid], keepers=None)
        previous = None
    else:
        previous = (await db.execute(text(
            "UPDATE game_captain_fills SET cleared_at = NOW() "
            "WHERE org_id = CAST(:org AS UUID) AND game_id = CAST(:g AS UUID) AND cleared_at IS NULL "
            "RETURNING player_id::text"), {"org": org, "g": gid})).scalar()
        await db.execute(text(
            "INSERT INTO game_captain_fills (org_id, game_id, player_id, set_by) "
            "VALUES (CAST(:org AS UUID), CAST(:g AS UUID), CAST(:p AS UUID), :by)"),
            {"org": org, "g": gid, "p": pid, "by": current_user.id})
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=org, user_id=current_user.id,
        action="set_game_captain", target_type="game", target_id=gid,
        details={"player_id": pid, "name": pick["name"], "source": game["source"], "previous_player_id": previous,
                 "card_captain": card_captain},
    )
    await db.commit()
    _refresh_after_captain_change(club.id)
    return {"status": "saved", "game_id": gid, "captain": pick, "source": game["source"]}


class ClearCaptainRequest(BaseModel):
    game_id: str


@router.post("/captains/clear")
async def clear_game_captain(
    req: ClearCaptainRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Take back a typed captain: the game reads as having no captain again. The row is kept."""
    try:
        gid = str(uuid.UUID(req.game_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Unknown game")
    row = (await db.execute(text("""
        UPDATE game_captain_fills SET cleared_at = NOW()
        WHERE org_id = CAST(:org AS UUID) AND game_id = CAST(:g AS UUID) AND cleared_at IS NULL
        RETURNING player_id::text
    """), {"org": str(club.id), "g": gid})).first()
    if row is None:
        raise HTTPException(status_code=404, detail="That game has no typed captain")
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=str(club.id), user_id=current_user.id,
        action="clear_game_captain", target_type="game", target_id=gid, details={"player_id": row[0]},
    )
    await db.commit()
    _refresh_after_captain_change(club.id)
    return {"status": "cleared"}


def _refresh_after_captain_change(org_id) -> None:
    """Captain records and kept StatLab answers count captains, so rebuild them (in the background)."""
    try:
        from app.services import public_cache
        public_cache.schedule(org_id, "captain_fill")
    except Exception:  # a cache refresh never fails the save itself
        logging.getLogger(__name__).exception("captain fill: cache refresh not scheduled")


# ── Find one game from a pasted match link (v9.170.11) ──────────────────────
# The Captains and Venues screens list every game that needs fixing, which is a long scroll for a
# club with years of history. A pasted match link jumps straight to one game. A play.cricket.com.au
# or BetterCricket link carries the match id; a PlayHQ game-centre link does not (a different id
# namespace, see services/social_match_lookup), so it offers the club's games in that grade and
# season to pick from. Read from games we hold only: no call to Cricket Australia or PlayHQ.

_LOOKUP_CHOICES = 60


async def _venue_row(db: AsyncSession, org: str, game_id: str) -> dict | None:
    """One club game as a Venues screen row, with the ground its card names (`card_venue`)."""
    r = (await db.execute(text(f"""
        SELECT g.id::text AS game_id, g.played_at, g.home_team, g.away_team, g.venue AS card_venue,
               COALESCE(gr.display_name_override, gr.name) AS grade, s.name AS season,
               f.id AS fill_id, f.venue AS typed_venue
        FROM v_effective_games g
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        LEFT JOIN game_venue_fills f
               ON f.org_id = CAST(:org AS UUID) AND f.game_id = g.id AND f.cleared_at IS NULL
        WHERE g.id = CAST(:gid AS UUID) AND {_CLUB_GAME}
    """), {"org": org, "gid": game_id})).mappings().first()
    if r is None:
        return None
    return {"game_id": r["game_id"], "played_at": r["played_at"].isoformat() if r["played_at"] else None,
            "home_team": r["home_team"], "away_team": r["away_team"], "grade": r["grade"],
            "season": r["season"], "fill_id": r["fill_id"], "venue": r["typed_venue"],
            "card_venue": (r["card_venue"] or "").strip() or None}


async def _playhq_choices(db: AsyncSession, org: str, ref: dict) -> list[dict]:
    """The club's games that fit a PlayHQ link's grade and season slugs, newest first."""
    from app.services.social_match_lookup import _slug
    years = [int(y) for y in re.findall(r"(?<!\d)(20\d\d)(?!\d)", ref.get("season_slug") or "")]
    params: dict = {"org": org}
    year_clause = ""
    if years:
        # PlayHQ names a summer "2025-26" or by its calendar year; a season's `year` is the year it
        # starts, so either year in the slug may be it.
        params["years"] = years
        year_clause = "AND s.year = ANY(CAST(:years AS int[]))"
    rows = (await db.execute(text(f"""
        SELECT g.id::text AS game_id, g.played_at, g.home_team, g.away_team, g.venue,
               gr.name AS raw_grade, gr.display_name_override AS grade_override, s.name AS season
        FROM v_effective_games g
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        WHERE {_CLUB_GAME} {year_clause}
        ORDER BY g.played_at DESC NULLS LAST, g.id
    """), params)).mappings().all()
    want = ref.get("grade_slug") or ""

    def fits(r, loose: bool) -> bool:
        if not want:
            return True
        for name in (r["raw_grade"], r["grade_override"]):
            sl = _slug(name or "")
            if not sl:
                continue
            if sl == want or (loose and (want.startswith(sl) or sl.startswith(want))):
                return True
        return False

    picked = [r for r in rows if fits(r, False)] or [r for r in rows if fits(r, True)]
    return [{"game_id": r["game_id"], "played_at": r["played_at"].isoformat() if r["played_at"] else None,
             "home_team": r["home_team"], "away_team": r["away_team"],
             "grade": r["grade_override"] or r["raw_grade"], "season": r["season"],
             "venue": (r["venue"] or "").strip() or None}
            for r in picked[:_LOOKUP_CHOICES]]


@router.get("/match-lookup")
async def match_lookup(
    link: str = Query(..., max_length=1000),
    purpose: str = Query(..., pattern="^(captain|venue)$"),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Find the club game a pasted match link points at, as a row of the Captains or Venues screen.

    ``{"kind": "game", "game": {...}}``: the game, whatever its card says (the row says when the
    card already names a captain or a ground). ``{"kind": "choose", "matches": [...]}``: a PlayHQ
    link, with the club's games in that grade and season to pick from. ``{"kind": "unknown"}``:
    nothing found, with a message saying why."""
    from app.services.social_match_lookup import parse_reference
    org = str(club.id)
    ref = parse_reference(link)
    if not ref:
        return {"kind": "unknown", "message": "That doesn't look like a match link. Paste the address of the "
                "match from play.cricket.com.au, PlayHQ or your BetterCricket site."}
    if ref.get("match_id"):
        gid = ref["match_id"].lower()
        game = None
        if purpose == "captain":
            found = await _captain_rows(db, org, game_id=gid)
            game = found[0] if found else None
        else:
            game = await _venue_row(db, org, gid)
        if game is not None:
            return {"kind": "game", "game": game}
        held = (await db.execute(text("SELECT 1 FROM v_effective_games WHERE id = CAST(:g AS UUID)"),
                                 {"g": gid})).first()
        return {"kind": "unknown", "message": (
            "That match isn't one of your club's games." if held else
            "We don't hold that match yet. If it was played recently, it comes in with the next sync.")}

    choices = await _playhq_choices(db, org, ref)
    if not choices:
        return {"kind": "unknown", "message": "That's a PlayHQ link, which uses a different match id to "
                "play.cricket.com.au, and none of your club's games fit its grade and season. Open the same "
                "match on play.cricket.com.au and paste that link instead."}
    return {"kind": "choose", "message": "That's a PlayHQ link, which uses a different match id to "
            "play.cricket.com.au. Pick the game from your club's games in that grade and season.",
            "matches": choices}


# ── Fill-in players: add one person's figures from one synced game ──────────
# A fill-in (on the club's team sheet, no player record) shows on the match page from the live
# card, but sync stores rows only for players the club holds. A pasted match link finds the game,
# the live card lists the club's side, and Add makes the record (or links it to a player the club
# holds) and stores that person's rows. See services/fill_in_stats.

async def _fill_in_game(db: AsyncSession, org: str, game_id: str) -> dict:
    from app.services import fill_in_stats
    game = await fill_in_stats.game_row(db, org, game_id)
    if game is None:
        return {"kind": "unknown", "message": "That match isn't one of your club's games."}
    if (game["source"] or "api") != "api":
        return {"kind": "unknown", "message": "That game was typed in, uploaded or imported, so everyone on "
                "it is already one of your players. Change it in its own editor."}
    sc = await get_match_scorecard(game_id)
    if not sc:
        return {"kind": "unknown", "message": "Cricket Australia didn't send this game's scorecard just now. "
                "Try again in a minute."}
    if not fill_in_stats.club_teams(sc, org):
        return {"kind": "unknown", "message": "Your club isn't named as one of the sides on this game's "
                "scorecard, so there is no team sheet to read."}
    game["players"] = await fill_in_stats.sheet(db, org, game_id, sc)
    return {"kind": "game", "game": game}


@router.get("/fill-ins/lookup")
async def fill_ins_lookup(
    link: str = Query(..., max_length=1000),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_cap(MANAGE_PLAYERS)),
    club: Organisation = Depends(get_current_club),
):
    """The club's side of the game a pasted match link points at, read from the live card, with each
    person's figures and whether they are counted (`stored`), held but missing from the game
    (`missing`), a fill-in (`fill_in`) or hidden for privacy (`hidden`). A PlayHQ link offers the
    club's games in that grade and season to pick from, as `/match-lookup` does. One request to
    Cricket Australia per game (cached by the client)."""
    from app.services.social_match_lookup import parse_reference
    org = str(club.id)
    ref = parse_reference(link)
    if not ref:
        return {"kind": "unknown", "message": "That doesn't look like a match link. Paste the address of the "
                "match from play.cricket.com.au, PlayHQ or your BetterCricket site."}
    if ref.get("match_id"):
        gid = ref["match_id"].lower()
        found = await _fill_in_game(db, org, gid)
        if found["kind"] == "unknown" and found["message"].startswith("That match isn't"):
            held = (await db.execute(text("SELECT 1 FROM v_effective_games WHERE id = CAST(:g AS UUID)"),
                                     {"g": gid})).first()
            if not held:
                found["message"] = "We don't hold that match yet. If it was played recently, it comes in with the next sync."
        return found
    choices = await _playhq_choices(db, org, ref)
    if not choices:
        return {"kind": "unknown", "message": "That's a PlayHQ link, which uses a different match id to "
                "play.cricket.com.au, and none of your club's games fit its grade and season. Open the same "
                "match on play.cricket.com.au and paste that link instead."}
    return {"kind": "choose", "message": "That's a PlayHQ link, which uses a different match id to "
            "play.cricket.com.au. Pick the game from your club's games in that grade and season.",
            "matches": choices}


class FillInAddRequest(BaseModel):
    game_id: str
    participant_id: str
    name: str | None = None
    existing_player_id: str | None = None
    confirm_same_day_clash: bool = False


@router.post("/fill-ins/add")
async def fill_ins_add(
    body: FillInAddRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_PLAYERS)),
    club: Organisation = Depends(get_current_club),
):
    """Store one person's appearance, batting, bowling and fielding on a synced game: a fill-in becomes
    a player of the club (or, with `existing_player_id`, is merged into one), a held player missing
    from the game is attached. 409 with `code: same_day_clash` when the picked player already has a
    different game that day; send again with `confirm_same_day_clash`."""
    from app.services import fill_in_stats
    try:
        game_uuid = uuid.UUID(body.game_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="game_id is not a valid id")
    sc = await get_match_scorecard(str(game_uuid))
    if not sc:
        raise HTTPException(status_code=503, detail="Cricket Australia didn't send this game's scorecard just now. "
                            "Try again in a minute.")
    try:
        return await fill_in_stats.add_stats(
            db, club.id, str(game_uuid), sc, (body.participant_id or "").strip(),
            name=body.name, existing_player_id=body.existing_player_id,
            confirm_same_day_clash=body.confirm_same_day_clash, user=current_user)
    except fill_in_stats.FillInError as e:
        detail = {"code": e.code, "message": e.message} if e.code else e.message
        raise HTTPException(status_code=e.status, detail=detail)


class FillInLinkRequest(BaseModel):
    game_id: str
    slot: str
    player_id: str
    confirm_same_day_clash: bool = False
    # Hidden bowling / fielding lines the club says were this player's (keys from the lookup's
    # `extra_choices`); only used when the side had two or more hidden players.
    extras: list[str] = []


@router.post("/fill-ins/link-hidden")
async def fill_ins_link_hidden(
    body: FillInLinkRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_PLAYERS)),
    club: Organisation = Depends(get_current_club),
):
    """Link a hidden (********) player, picked by batting spot (`slot` "innings:bat_order"), to one of
    the club's players and store their rows. Re-applied by sync after a Full Rebuild; undone with
    `/fill-ins/links/{id}/remove`. 409 `same_day_clash` as `/fill-ins/add`."""
    from app.services import fill_in_stats
    try:
        game_uuid = uuid.UUID(body.game_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="game_id is not a valid id")
    sc = await get_match_scorecard(str(game_uuid))
    if not sc:
        raise HTTPException(status_code=503, detail="Cricket Australia didn't send this game's scorecard just now. "
                            "Try again in a minute.")
    try:
        return await fill_in_stats.link_hidden(db, club.id, str(game_uuid), sc, body.slot, body.player_id,
                                               confirm_same_day_clash=body.confirm_same_day_clash, user=current_user,
                                               extras=body.extras)
    except fill_in_stats.FillInError as e:
        raise HTTPException(status_code=e.status, detail={"code": e.code, "message": e.message} if e.code else e.message)


@router.get("/fill-ins/links")
async def fill_ins_links(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_cap(MANAGE_PLAYERS)),
    club: Organisation = Depends(get_current_club),
):
    """The club's hidden players linked to a player, newest game first."""
    from app.services import fill_in_stats
    return {"links": await fill_in_stats.list_links(db, club.id)}


@router.get("/fill-ins/records")
async def fill_ins_records(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_any_cap(MANAGE_PLAYERS, MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
):
    """Every game where the club added a fill-in's figures (Manual Entries lists them): adds and hidden
    links, removed links included and marked."""
    from app.services import fill_in_stats
    return {"records": await fill_in_stats.records(db, club.id)}


@router.post("/fill-ins/links/{link_id}/remove")
async def fill_ins_link_remove(
    link_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_PLAYERS)),
    club: Organisation = Depends(get_current_club),
):
    """Take a hidden link off: the rows it stored go, the link is kept marked removed."""
    from app.services import fill_in_stats
    try:
        return await fill_in_stats.remove_link(db, club.id, link_id, user=current_user)
    except fill_in_stats.FillInError as e:
        raise HTTPException(status_code=e.status, detail=e.message)


@router.get("/fill-ins/game-links")
async def fill_ins_game_links(
    game_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_cap(MANAGE_PLAYERS)),
    club: Organisation = Depends(get_current_club),
):
    """The club's live hidden links on one game, for the match page's Show name switch."""
    from app.services import fill_in_stats
    try:
        game_uuid = uuid.UUID(str(game_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="game_id is not a valid id")
    return {"links": await fill_in_stats.game_links(db, club.id, game_uuid)}


class FillInShowNameRequest(BaseModel):
    show: bool


@router.post("/fill-ins/links/{link_id}/show-name")
async def fill_ins_link_show_name(
    link_id: int,
    body: FillInShowNameRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_PLAYERS)),
    club: Organisation = Depends(get_current_club),
):
    """Show the linked player's own name on the match page in place of ********, or hide it again.
    Refused (409 `privacy_hidden`) for a person who asked to be hidden."""
    from app.services import fill_in_stats
    try:
        return await fill_in_stats.set_show_name(db, club.id, link_id, body.show, user=current_user)
    except fill_in_stats.FillInError as e:
        raise HTTPException(status_code=e.status, detail={"code": e.code, "message": e.message} if e.code else e.message)


# ── Opposition merges (v9.170.8) ─────────────────────────────────────────────
# One opposition club can reach us under two names ("Curtin Victoria Park" and "Curtin Victoria
# Park CC 5th XI (OD3 Red)"), so the player profile's by-opposition table and BetterIQ list it
# twice. Ticked rows are merged into one club. Games are never rewritten: `opposition_merges` maps
# each row's keys onto the kept row's key, read through `services/opposition_names`.

def _is_uuid_text(v: str | None) -> bool:
    try:
        uuid.UUID(str(v))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


async def _opposition_rows(db: AsyncSession, org: str) -> list[dict]:
    """The club's opponents, one row per key the player profile groups by (the other side's org,
    else the stamped opponent org, else the club name), with the BetterIQ key(s) the same games
    carry, games, last met, the name the cards give and the merge it reads through, if any. Our
    own club and clubs folded into it are left out, as both readers leave them out."""
    from app.services.club_grades import club_game_sql
    from app.services.iq import _self_and_absorbed_org_ids
    from app.services.opposition_names import IQ_RAW_KEY, profile_key_sql, profile_name_sql
    excluded = sorted(await _self_and_absorbed_org_ids(db, org))
    o = "CAST(:org AS UUID)"
    rows = (await db.execute(text(f"""
        WITH g0 AS (
            SELECT {profile_key_sql(o)} AS pkey, NULLIF(TRIM({profile_name_sql(o)}), '') AS pname,
                   {IQ_RAW_KEY} AS ikey, g.played_at
            FROM v_effective_games g
            WHERE {club_game_sql('g', 'org')}
        )
        SELECT g0.pkey,
               (ARRAY_AGG(g0.pname ORDER BY g0.played_at DESC NULLS LAST)
                    FILTER (WHERE g0.pname IS NOT NULL))[1] AS pname,
               COUNT(*)::int AS games, MAX(g0.played_at) AS last_played,
               ARRAY_REMOVE(ARRAY_AGG(DISTINCT g0.ikey), NULL) AS ikeys,
               MAX(om.id) AS merge_id, MAX(om.canonical_key) AS canonical_key,
               MAX(om.canonical_name) AS canonical_name, MAX(o2.name) AS org_name
        FROM g0
        LEFT JOIN opposition_merges om
               ON om.org_id = {o} AND om.alias_key = g0.pkey AND om.undone_at IS NULL
        LEFT JOIN organisations o2 ON o2.id::text = g0.pkey
        WHERE g0.pkey IS NOT NULL AND TRIM(g0.pkey) <> ''
          AND g0.pkey <> ALL(CAST(:excluded AS text[]))
        GROUP BY g0.pkey
    """), {"org": org, "excluded": excluded})).mappings().all()
    out = []
    for r in rows:
        name = r["pname"] or r["org_name"] or r["pkey"]
        out.append({
            "key": r["pkey"], "name": name, "games": r["games"],
            "last_played": r["last_played"].isoformat() if r["last_played"] else None,
            "iq_keys": [k for k in (r["ikeys"] or []) if k not in excluded and k != r["pkey"]],
            "shows_as": r["canonical_name"] or name,
            "merge_id": r["merge_id"],
            "merged_into": r["canonical_key"] if r["merge_id"] else None,
            "kept": bool(r["merge_id"]) and r["canonical_key"] == r["pkey"],
        })
    out.sort(key=lambda x: (x["shows_as"].lower(), not x["kept"], -x["games"], x["name"].lower()))
    return out


@router.get("/opposition")
async def list_opposition(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Every opposition name the club's games carry, with games and what it shows as."""
    return await _opposition_rows(db, str(club.id))


class MergeOppositionRequest(BaseModel):
    keys: list[str]
    name: str


@router.post("/merge-opposition")
async def merge_opposition(
    body: MergeOppositionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Read the ticked opposition rows as one club, shown under `name`.

    The club kept is the ticked row with a Cricket Australia club id (so BetterIQ can still scout
    their current squad), else the one with the most games. One ticked row is a rename. Rows that
    an earlier merge pointed at any ticked row follow it to the new club. Nothing is deleted:
    earlier merges of the ticked rows are marked undone and new ones written."""
    org = str(club.id)
    name = " ".join((body.name or "").split())
    if not name:
        raise HTTPException(status_code=400, detail="Give the club a name")
    if len(name) > 200:
        raise HTTPException(status_code=400, detail="That name is too long")
    keys = list(dict.fromkeys(k for k in (body.keys or []) if k))
    if not keys:
        raise HTTPException(status_code=400, detail="Pick at least one opposition")
    if len(keys) > 50:
        raise HTTPException(status_code=400, detail="Merge at most 50 at once")
    by_key = {r["key"]: r for r in await _opposition_rows(db, org)}
    unknown = [k for k in keys if k not in by_key]
    if unknown:
        raise HTTPException(status_code=404, detail="One of those is not an opposition in your games")
    picked = [by_key[k] for k in keys]
    keep = sorted(picked, key=lambda r: (not _is_uuid_text(r["key"]), -r["games"]))[0]
    canonical = keep["key"]
    # Each row's own key plus the BetterIQ key(s) its games carry, so both readers move.
    alias_rows = [(r["key"], ak, r["name"]) for r in picked for ak in [r["key"], *r["iq_keys"]]]
    alias_keys = list(dict.fromkeys(ak for _, ak, _ in alias_rows))

    followers = [dict(m) for m in (await db.execute(text("""
        UPDATE opposition_merges SET canonical_key = :ck, canonical_name = :cn
        WHERE org_id = CAST(:org AS UUID) AND undone_at IS NULL
          AND canonical_key = ANY(CAST(:keys AS text[])) AND NOT (alias_key = ANY(CAST(:keys AS text[])))
        RETURNING id, alias_name
    """), {"org": org, "ck": canonical, "cn": name, "keys": alias_keys})).mappings().all()]
    await db.execute(text("""
        UPDATE opposition_merges SET undone_at = NOW()
        WHERE org_id = CAST(:org AS UUID) AND undone_at IS NULL AND alias_key = ANY(CAST(:keys AS text[]))
    """), {"org": org, "keys": alias_keys})
    written, seen = [], set()
    for row_key, ak, alias_name in alias_rows:
        if ak in seen:
            continue
        seen.add(ak)
        rid = (await db.execute(text("""
            INSERT INTO opposition_merges
                (org_id, row_key, alias_key, alias_name, canonical_key, canonical_name, merged_by)
            VALUES (CAST(:org AS UUID), :rk, :ak, :an, :ck, :cn, :by) RETURNING id
        """), {"org": org, "rk": row_key, "ak": ak, "an": alias_name, "ck": canonical,
               "cn": name, "by": current_user.id})).scalar()
        written.append({"id": rid, "key": ak, "row_key": row_key})

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=org, user_id=current_user.id,
        action="merge_opposition", target_type="opposition", target_id=name[:120],
        details={"name": name, "kept": canonical, "names": [r["name"] for r in picked],
                 "keys": alias_keys, "merge_ids": [w["id"] for w in written],
                 "followed": [f["id"] for f in followers]},
    )
    await _expire_opposition_caches(db, org)
    await db.commit()
    _refresh_after_opposition_change(club.id)
    return {"status": "merged", "name": name, "kept": canonical,
            "merged": written, "followed": len(followers)}


@router.get("/opposition-merges")
async def opposition_merge_history(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Every opposition merge the club made, newest first, undone ones included (one line per
    row merged, not per key behind it)."""
    rows = (await db.execute(text("""
        SELECT id, merged_at, alias_name, canonical_name, undone_at
        FROM opposition_merges
        WHERE org_id = CAST(:org AS UUID) AND alias_key = row_key
        ORDER BY merged_at DESC, id DESC
        LIMIT 200
    """), {"org": str(club.id)})).mappings().all()
    return [{"id": r["id"], "merged_at": r["merged_at"].isoformat() if r["merged_at"] else None,
             "name": r["alias_name"], "shows_as": r["canonical_name"], "undone": r["undone_at"] is not None}
            for r in rows]


class UndoOppositionMergeRequest(BaseModel):
    key: str


@router.post("/undo-opposition-merge")
async def undo_opposition_merge(
    body: UndoOppositionMergeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
):
    """Put one opposition row back as its cards name it. Undoing the club the others were merged
    into undoes the whole merge, so no row is left pointing at a club that no longer reads as
    one. Rows are marked undone, never deleted."""
    org = str(club.id)
    live = (await db.execute(text("""
        SELECT canonical_key FROM opposition_merges
        WHERE org_id = CAST(:org AS UUID) AND undone_at IS NULL AND row_key = :k AND alias_key = :k
    """), {"org": org, "k": body.key})).first()
    if not live:
        raise HTTPException(status_code=404, detail="That opposition is not merged")
    whole = live[0] == body.key
    sql = ("canonical_key = :k" if whole else "row_key = :k")
    undone = (await db.execute(text(f"""
        UPDATE opposition_merges SET undone_at = NOW()
        WHERE org_id = CAST(:org AS UUID) AND undone_at IS NULL AND {sql}
        RETURNING id
    """), {"org": org, "k": body.key})).scalars().all()
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=org, user_id=current_user.id,
        action="undo_merge_opposition", target_type="opposition", target_id=body.key[:120],
        details={"key": body.key, "whole_merge": whole, "merge_ids": list(undone)},
    )
    await _expire_opposition_caches(db, org)
    await db.commit()
    _refresh_after_opposition_change(club.id)
    return {"status": "undone", "undone": len(undone), "whole_merge": whole}


async def _expire_opposition_caches(db: AsyncSession, org: str) -> None:
    """A scouting dossier is keyed by opponent, so after a merge the kept club's one is missing
    the merged games. Expire the club's dossiers (a cache, rebuilt on next view)."""
    await db.execute(text(
        "UPDATE opposition_dossiers SET built_at = NULL WHERE organisation_id = CAST(:org AS UUID)"),
        {"org": org})


def _refresh_after_opposition_change(org_id) -> None:
    try:
        from app.services import public_cache
        public_cache.schedule(org_id, "opposition_merge", delay=0.0)
    except Exception:  # a cache refresh never fails the merge itself
        logging.getLogger(__name__).exception("opposition merge: cache refresh not scheduled")
