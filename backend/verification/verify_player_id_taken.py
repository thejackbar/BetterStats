"""A sync, or a fill-in claim, must not die when the per-club player id is taken.

Reported: Melville Cricket Club came back for another trial and Sync Now failed
with `duplicate key value violates unique constraint "players_pkey"` on
`INSERT INTO players`. The id it tried was `uuid5(Melville, participant id)`.

A new player's id is the raw Cricket Australia participant id while nobody
holds it, else `uuid5(org, guid)`. Sync only checked the raw id, then inserted
the derived one blind. Two ways the derived id is already a row that the
club's `(org, grassroots_id)` lookup does not see:

  1. Merge Clubs moved this club's player into another club (and the club is
     now registered again). The row is the other club's now.
  2. A player merge was undone. `undo_merge` re-creates the removed player with
     `grassroots_id = id::text`, which for a per-club player is its uuid5, not
     the participant id.

Runs the SHIPPED `sync._resolve_org_player`, `fill_in_stats.claim_participant`,
the `players.claim_fill_in` route body, and `_merge_players_core` + `undo_merge`
to make shape 2 for real, against a real Postgres.

CONTROL: against the previous commit 17 of 26 fail. Every collision check fails
(the sync and the service raise IntegrityError on players_pkey, the route dies
with MissingGreenlet after its rollback); the four ordinary-id controls and
the two set-up checks pass. The three that also pass ("left exactly as it
was", "no second row", "other club's row untouched") hold because the old code
wrote nothing, and each sits next to a check that fails.

Run:  DATABASE_URL=postgresql+asyncpg://postgres@/uuid5_clash?host=/var/run/postgresql \
      python verification/verify_player_id_taken.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import Base, Organisation, Player
import app.models.scout  # noqa: F401
from app.routers.admin import _merge_players_core, undo_merge, UndoMergeRequest
from app.services import fill_in_stats, sync
from app.services.player_privacy_ddl import STATEMENTS as PRIVACY_DDL
from verify_merge_carry import EXTRA_DDL, FakeUser

DB_URL = os.environ.get("DATABASE_URL", "postgresql+asyncpg://postgres@/uuid5_clash?host=/var/run/postgresql")
PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  - {detail}" if detail and not ok else ""))


MEL = uuid.UUID("cccccccc-0000-4000-8000-000000000001")    # the returning club
MUM = uuid.UUID("cccccccc-0000-4000-8000-000000000002")    # the club it was once merged into
OTH = uuid.UUID("cccccccc-0000-4000-8000-000000000003")    # a third club the person also plays for


def g(n: int) -> str:
    return f"dddddddd-0000-4000-8000-{n:012d}"


def u5(org: uuid.UUID, guid: str) -> uuid.UUID:
    return uuid.uuid5(org, guid)


async def insert_player(maker, pid, org, name, gid):
    async with maker() as db:
        await db.execute(text(
            "INSERT INTO players (id, organisation_id, name, grassroots_id) VALUES (:p, :o, :n, :g)"),
            {"p": str(pid), "o": str(org), "n": name, "g": gid})
        await db.commit()


async def row(maker, pid):
    async with maker() as db:
        r = (await db.execute(text(
            "SELECT organisation_id, grassroots_id, name FROM players WHERE id = :p"), {"p": str(pid)})).first()
    return None if r is None else (r[0], r[1], r[2])


async def club_rows_for(maker, org, guid):
    async with maker() as db:
        return (await db.execute(text(
            "SELECT id FROM players WHERE organisation_id = :o AND grassroots_id = :g"),
            {"o": str(org), "g": guid})).scalars().all()


async def club_count(maker, org):
    async with maker() as db:
        return (await db.execute(text(
            "SELECT COUNT(*) FROM players WHERE organisation_id = :o"), {"o": str(org)})).scalar()


async def sync_resolve(maker, org, guid, name):
    """One sync pass for one participant: the org map exactly as sync builds it, then the
    resolver and the commit. Returns (player id or None, error text or None)."""
    async with maker() as db:
        org_map = {}
        res = await db.execute(select(Player.grassroots_id, Player.id).where(Player.organisation_id == org))
        for gid, pid in res.all():
            if gid:
                org_map[str(gid)] = pid
        try:
            pid = await sync._resolve_org_player(db, org, org_map, guid, name, {})
            await db.commit()
            return pid, None
        except Exception as exc:  # the reported failure: IntegrityError on players_pkey
            await db.rollback()
            return None, f"{type(exc).__name__}: {str(exc).splitlines()[0][:120]}"


async def main() -> int:
    engine = create_async_engine(DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        for st in EXTRA_DDL:
            await conn.execute(text(st))
        for st in PRIVACY_DDL:
            await conn.execute(text(st))
        await conn.execute(text("TRUNCATE players, organisations CASCADE"))
        await conn.execute(text("TRUNCATE merge_logs"))
    async with maker() as db:
        for org, slug in ((MEL, "melville"), (MUM, "merged-into"), (OTH, "third-club")):
            await db.execute(text("INSERT INTO organisations (id, name, slug, is_active) VALUES (:o, :n, :s, true)"),
                             {"o": str(org), "n": slug, "s": slug})
        await db.commit()

    # ── Controls: the ordinary id rules are unchanged ──────────────────────
    print("\nControls: ordinary new players")
    pid, err = await sync_resolve(maker, MEL, g(1), "Nobody, Else")
    check("a participant nobody holds gets the raw participant id", pid == uuid.UUID(g(1)), err or str(pid))
    await insert_player(maker, uuid.UUID(g(2)), OTH, "Shared, Sam", g(2))
    pid, err = await sync_resolve(maker, MEL, g(2), "Shared, Sam")
    check("a participant another club holds gets uuid5(club, id)", pid == u5(MEL, g(2)), err or str(pid))
    check("and that row carries the participant id", (await row(maker, pid) or (None, None))[1] == g(2))
    pid2, err = await sync_resolve(maker, MEL, g(2), "Shared, Sam")
    check("a second sync finds the same row", pid is not None and pid2 == pid, err or str(pid2))

    # ── Shape 1: the club's player was moved into another club by a club merge ──
    print("\nShape 1: Merge Clubs moved the club's player into another club")
    await insert_player(maker, uuid.UUID(g(10)), OTH, "McLeod, Duncan", g(10))
    taken = u5(MEL, g(10))
    await insert_player(maker, taken, MUM, "McLeod, Duncan", g(10))
    before_mum = await row(maker, taken)
    pid, err = await sync_resolve(maker, MEL, g(10), "McLeod, Duncan")
    check("the sync does not fail", err is None, err or "")
    check("the club gets a row of its own", pid is not None and pid not in (uuid.UUID(g(10)), taken), str(pid))
    check("that row is the club's and carries the participant id",
          await row(maker, pid) == (MEL, g(10), "McLeod, Duncan") if pid else False)
    check("the other club's row is left exactly as it was", await row(maker, taken) == before_mum)
    pid2, err = await sync_resolve(maker, MEL, g(10), "McLeod, Duncan")
    check("a second sync finds that same row", pid is not None and pid2 == pid, err or str(pid2))
    check("and the club holds the person once", len(await club_rows_for(maker, MEL, g(10))) == 1)

    print("\nShape 1, the merged row lost its participant id in the move")
    await insert_player(maker, uuid.UUID(g(11)), OTH, "Hall, Kim", g(11))
    taken = u5(MEL, g(11))
    await insert_player(maker, taken, MUM, "Hall, Kim", None)
    pid, err = await sync_resolve(maker, MEL, g(11), "Hall, Kim")
    check("the sync does not fail", err is None, err or "")
    check("another club's row is never taken over, even with no participant id",
          pid is not None and pid != taken and await row(maker, taken) == (MUM, None, "Hall, Kim"), str(pid))

    # ── Shape 2: an undone player merge ───────────────────────────────────
    print("\nShape 2: a per-club player merged, then the merge undone")
    await insert_player(maker, uuid.UUID(g(20)), OTH, "Ward, Lee", g(20))
    dup, err = await sync_resolve(maker, MEL, g(20), "Ward, Lee")
    check("set-up: the club's row is the per-club id", dup == u5(MEL, g(20)), err or str(dup))
    keep = uuid.uuid4()
    await insert_player(maker, keep, MEL, "Ward, L", g(21))
    async with maker() as db:
        await _merge_players_core(db, keep, dup, MEL, FakeUser())
    async with maker() as db:
        log_id = (await db.execute(text(
            "SELECT id FROM merge_logs WHERE removed_player_id = :r"), {"r": str(dup)})).scalar()
        await undo_merge(UndoMergeRequest(merge_log_id=log_id, org_id=str(MEL)), db=db, current_user=FakeUser())
    restored = await row(maker, dup)
    check("set-up: the undo brings the row back with its own id as the participant id",
          restored is not None and restored[1] == str(dup), str(restored))
    n_before = await club_count(maker, MEL)
    pid, err = await sync_resolve(maker, MEL, g(20), "Ward, Lee")
    check("the sync does not fail", err is None, err or "")
    check("the sync uses the restored row", pid == dup, str(pid))
    check("which has its participant id back", (await row(maker, dup) or (None, None))[1] == g(20))
    check("and no second row is made", await club_count(maker, MEL) == n_before)
    pid2, err = await sync_resolve(maker, MEL, g(20), "Ward, Lee")
    check("a second sync finds it through the ordinary lookup", pid2 == dup, err or str(pid2))

    print("\nA club row on the per-club id that holds a different participant id is not taken over")
    await insert_player(maker, uuid.UUID(g(30)), OTH, "Lane, Jo", g(30))
    odd = u5(MEL, g(30))
    await insert_player(maker, odd, MEL, "Somebody, Else", g(31))
    pid, err = await sync_resolve(maker, MEL, g(30), "Lane, Jo")
    check("the sync does not fail", err is None, err or "")
    check("it mints a fresh id rather than re-labelling that row",
          pid is not None and pid != odd and await row(maker, odd) == (MEL, g(31), "Somebody, Else"), str(pid))

    # ── The fill-in claim paths share the rule ─────────────────────────────
    print("\nFill-in claim (services/fill_in_stats.claim_participant), shape 1")
    await insert_player(maker, uuid.UUID(g(40)), OTH, "Fill, In", g(40))
    taken = u5(MEL, g(40))
    await insert_player(maker, taken, MUM, "Fill, In", g(40))
    got, err = None, None
    async with maker() as db:
        try:
            p = await fill_in_stats.claim_participant(db, MEL, g(40), "Fill, In")
            await db.commit()
            got = p.id
        except Exception as exc:
            await db.rollback()
            err = f"{type(exc).__name__}: {str(exc).splitlines()[0][:120]}"
    check("the claim does not fail", err is None, err or "")
    check("it makes a row of the club's own", got is not None and got != taken
          and await row(maker, got) == (MEL, g(40), "Fill, In"), str(got))

    print("\nClaim fill-in route (routers/players.claim_fill_in), shape 1")
    from app.routers.players import ClaimFillInRequest, claim_fill_in
    await insert_player(maker, uuid.UUID(g(50)), OTH, "Route, Claim", g(50))
    taken = u5(MEL, g(50))
    await insert_player(maker, taken, MUM, "Route, Claim", g(50))
    out, err = None, None
    async with maker() as db:
        club = await db.get(Organisation, MEL)
        try:
            out = await claim_fill_in(ClaimFillInRequest(grassroots_participant_id=g(50), name="Route, Claim"),
                                      db=db, current_user=FakeUser(), club=club)
        except Exception as exc:
            err = f"{type(exc).__name__}: {getattr(exc, 'detail', None) or str(exc).splitlines()[0][:120]}"
    check("the route answers created", (out or {}).get("status") == "created", err or str(out))
    new_pid = uuid.UUID(out["player_id"]) if out and out.get("player_id") else None
    check("with a row of the club's own", new_pid is not None and new_pid != taken
          and await row(maker, new_pid) == (MEL, g(50), "Route, Claim"), str(new_pid))
    check("and the other club's row untouched", await row(maker, taken) == (MUM, g(50), "Route, Claim"))

    await engine.dispose()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
