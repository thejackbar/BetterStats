"""A club types how one of its batters was out where the synced card is blank. Real Postgres.

Reported by Piara Waters, typing ten years of scorebooks against their synced matches: on some older
cards the how-out is blank though the catches are recorded, because whoever scored it in MyCricket or
PlayHQ never filled it in. A blank how-out also cost the batter: every StatLab duck count needs a
dismissal recorded, so an out for 0 with nothing typed was never a duck.

Drives the SHIPPED route bodies (`routers/match_corrections`: dismissals_editor, save_dismissal,
reset_dismissal), the shipped `games.get_scorecard`, `participant_relink.attach` (what a re-read
runs) and `dismissal_overrides.apply_in_sync` (what sync runs after storing a game), with the
Cricket Australia fetch stubbed:

  1. the editor opens on the club's own innings only, lists the batters the card has as out (not the
     not out), and flags the blank lines;
  2. a not out, the opposition's innings, a spot nobody batted in and a method that is not one are
     refused, and nothing is stored;
  3. saving Hall (out for 0, blank) as caught by the keeper: the stored row reads `c`, the club's
     scorecard reads "c †O1 b O3" marked as the club's, the other club reading the fixture sees the
     card's blank, the stats views read a duck, and the save is on the audit trail (StatLab's own
     duck and caught counts are proved in verify_dismissal_overrides_statlab.py);
  4. a Full Rebuild (the batting rows deleted and stored again, by the re-read and by sync) keeps
     the typed line; another club's row at the same spot and the not out are never touched;
  5. reset puts the card's blank back on the stored row and the scorecard, and a second reset 409s.

Control: on the commit before, the module is absent and every check fails.

Run:  DATABASE_URL=postgresql+asyncpg://root@/dismissals?host=/var/run/postgresql \
      python verification/verify_dismissal_overrides.py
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
os.environ.setdefault("BETTERSTATS_RECORDS_CACHE_TTL", "0")

from fastapi import HTTPException
from sqlalchemy import text

import verify_fow_overrides as fx   # its schema, seed and ids; main() is guarded

base = fx.base
Session, engine, check = base.Session, base.engine, base.check
OURS, THEIRS = base.OURS, base.THEIRS
GAME, USER, GUIDS, PIDS = fx.GAME, fx.USER, fx.GUIDS, fx.PIDS

MISSING: list[str] = []
try:
    from app.routers import match_corrections as mc
    from app.services import dismissal_overrides as do
    from app.services.dismissal_overrides_ddl import STATEMENTS as DO_DDL
    mc.DismissalIn  # noqa: B018
except Exception as exc:   # a control run on the commit before
    MISSING.append(str(exc))

from app.services import grassroots_scores_client as gr
from app.services import participant_relink as relink

OPP = {k: uuid.uuid4() for k in ("O1", "O2", "O3")}


def bat(n, order, runs, dt_id, dt, txt):
    return {"participantId": str(GUIDS[n]), "batOrder": order, "runsScored": runs, "ballsFaced": runs + 3,
            "foursScored": 0, "sixesScored": 0, "dismissalTypeId": dt_id, "dismissalType": dt,
            "dismissalText": txt, "playerShortName": f"{n[0]} {n}"}


def card() -> dict:
    """Our innings: Payne caught (the card says so), Hall out for 0 with the how-out blank, Bivens out
    with it blank, Sweet not out, Menezes bowled for 0 (a duck the card already records)."""
    return {
        "status": "COMPLETED",
        "teams": [
            {"id": str(fx.T_US), "displayName": "Our 1sts", "owningOrganisation": {"id": str(OURS)},
             "players": [{"participantId": str(GUIDS[n]), "playerShortName": f"{n[0]} {n}"} for n in fx.NAMES]},
            {"id": str(fx.T_OPP), "displayName": "Their 1sts", "owningOrganisation": {"id": str(THEIRS)},
             "players": [{"participantId": str(g), "playerShortName": k} for k, g in OPP.items()]},
        ],
        "innings": [
            {"inningsOrder": 1, "battingTeamId": str(fx.T_US), "numberOfWicketsFallen": 4, "totalExtras": 0,
             "runsScored": 52,
             "batting": [bat("Payne", 1, 40, 2, "Caught", "c: O1 b: O2"),
                         bat("Hall", 2, 0, 2, "", ""),
                         bat("Bivens", 3, 12, 2, "", ""),
                         bat("Sweet", 4, 0, 1, "Not Out", "not out"),
                         bat("Menezes", 5, 0, 4, "Bowled", "b: O3")],
             "bowling": [{"participantId": str(OPP["O2"]), "playerShortName": "O2", "oversBowled": 5,
                          "wicketsTaken": 1, "runsConceded": 20},
                         {"participantId": str(OPP["O3"]), "playerShortName": "O3", "oversBowled": 5,
                          "wicketsTaken": 1, "runsConceded": 20}],
             "fielding": [{"participantId": str(OPP["O1"]), "playerShortName": "O1", "catches": 1,
                           "wicketKeeperCatches": 1, "totalCatches": 2}],
             "fallOfWickets": []},
            {"inningsOrder": 2, "battingTeamId": str(fx.T_OPP), "numberOfWicketsFallen": 1,
             "batting": [{"participantId": str(OPP["O1"]), "batOrder": 1, "runsScored": 3, "dismissalTypeId": 2,
                          "dismissalType": "", "dismissalText": "", "playerShortName": "O1"}],
             "bowling": [], "fielding": [], "fallOfWickets": []},
        ],
    }


WANTED = {str(GUIDS[n]): PIDS[n] for n in ("Payne", "Hall", "Bivens", "Sweet", "Menezes")}


async def store_batting() -> None:
    """What a re-read stores for the game: the club's batting rows from the card."""
    async with Session() as s:
        await relink.attach(s, OURS, GAME, card(), WANTED)
        await s.commit()


async def rows(sql: str, **kw):
    async with Session() as s:
        return [dict(r) for r in (await s.execute(text(sql), kw)).mappings().all()]


async def stored(name):
    r = await rows("SELECT dismissal_type, caught_behind, not_out FROM batting_innings "
                   "WHERE game_id = :g AND player_id = :p", g=GAME, p=PIDS[name])
    return r[0] if r else None


async def call(fn, **kw):
    async with Session() as s:
        try:
            return await fn(db=s, **kw), None
        except HTTPException as e:
            await s.rollback()
            return None, e


async def scorecard_row(org, name):
    import app.routers.games as games
    async with Session() as s:
        sc = await games.get_scorecard(str(GAME), db=s, viewer=None, org_param=str(org))
    rows_ = [r for r in (sc.get("batting") or []) + (sc.get("opp_batting") or [])
             if (r.get("player_name") or "").endswith(name) and r.get("innings_number") == 1]
    return rows_[0] if rows_ else None


async def effective(name):
    """What every stats reader sees for the batter: the effective view, with StatLab's duck rule."""
    r = await rows("""SELECT dismissal_type,
                             (runs = 0 AND not_out = FALSE AND dismissal_type IS NOT NULL
                              AND LOWER(dismissal_type) NOT IN ('absent', 'did not bat', 'dnb')
                              AND did_not_bat IS NOT TRUE) AS duck
                        FROM v_effective_batting_innings WHERE game_id = :g AND player_id = :p""",
                   g=GAME, p=PIDS[name])
    return r[0] if r else None


async def main() -> None:
    if MISSING:
        check("the dismissal overrides exist", False, MISSING[0])
        return
    await base.build_schema()
    async with engine.begin() as conn:
        from app.services.audit_ddl import STATEMENTS as AUDIT
        for stmt in list(fx.FOW_DDL) + list(AUDIT) + list(DO_DDL):
            await conn.execute(text(stmt))
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS merge_logs (
            id SERIAL PRIMARY KEY, org_id UUID, keep_player_id UUID, removed_player_id UUID, undone_at TIMESTAMPTZ)"""))
    await fx.seed()
    async with engine.begin() as conn:
        # Their club is the other side of this fixture, so it can read the card as its own.
        await conn.execute(text("UPDATE games SET away_org_id = :t WHERE id = :g"), {"t": THEIRS, "g": GAME})
        from app.services.match_corrections_ddl import STATEMENTS as MC_DDL
        from app.services import fill_in_link_ddl as fil
        FIL_DDL = list(fil.STATEMENTS) + list(fil.NAME_STATEMENTS) + list(fil.EXTRA_STATEMENTS)
        # Only the extras table: the rest of 419 alters player_achievements, which this schema lacks.
        for stmt in [x for x in MC_DDL if "innings_extras_overrides" in x] + list(FIL_DDL):
            await conn.execute(text(stmt))
    await store_batting()

    async def fake(match_id, *a, **k):
        return card() if match_id == str(GAME) else None
    gr.get_match_scorecard = fake
    user = await fx.as_scorer()
    kw = dict(current_user=user, club=fx._Club())

    print("\n0. Before")
    h = await stored("Hall")
    check("Hall is stored out for 0 with no dismissal (the card's blank)",
          h is not None and h["dismissal_type"] is None and h["not_out"] is False, str(h))
    row = await scorecard_row(OURS, "Hall")
    check("the scorecard shows no how-out for Hall", row is not None and not row.get("dismissal_type"), str(row))
    e0 = await effective("Hall")
    check("the stats views see no dismissal, so no duck", e0 == {"dismissal_type": None, "duck": False}, str(e0))

    print("\n1. The editor")
    res, err = await call(mc.dismissals_editor, game_id=str(GAME), **kw)
    inns = (res or {}).get("innings", [])
    check("it opens on the club's own innings only", [i["innings_number"] for i in inns] == [1], str(res or err))
    bats = {b["name"]: b for b in (inns[0]["batters"] if inns else [])}
    check("it lists the batters the card has as out, not the not out",
          set(bats) == {"P Payne", "H Hall", "B Bivens", "M Menezes"}, str(sorted(bats)))
    check("Hall and Bivens are flagged blank, Payne shows the card's line",
          bats.get("H Hall", {}).get("card_blank") is True and bats.get("B Bivens", {}).get("card_blank") is True
          and bats.get("P Payne", {}).get("card_text") == "c: O1 b: O2", str(bats.get("P Payne")))
    check("the fielding side's names are offered", {"O1", "O2", "O3"} <= set(inns[0]["names"] if inns else []),
          str(inns[0]["names"] if inns else None))

    print("\n2. Refusals")
    for label, kwargs, code in (
        ("the not out (Sweet) is refused (409)", dict(innings_number=1, position=4), 409),
        ("the opposition's innings is refused (404)", dict(innings_number=2, position=1), 404),
        ("a spot nobody batted in is refused (404)", dict(innings_number=1, position=9), 404),
    ):
        res, err = await call(mc.save_dismissal, game_id=str(GAME), data=mc.DismissalIn(method="b"), **kwargs, **kw)
        check(label, err is not None and err.status_code == code, getattr(err, "detail", res))
    res, err = await call(mc.save_dismissal, game_id=str(GAME), innings_number=1, position=2,
                          data=mc.DismissalIn(method="bowled over"), **kw)
    check("a method that is not one is refused (422)", err is not None and err.status_code == 422,
          getattr(err, "detail", res))
    check("and nothing is stored", not await rows("SELECT 1 FROM batting_dismissal_overrides"))
    s = await stored("Sweet")
    check("Sweet is still not out", s and s["not_out"] is True and s["dismissal_type"] == "not out", str(s))

    print("\n3. Saving")
    res, err = await call(mc.save_dismissal, game_id=str(GAME), innings_number=1, position=2,
                          data=mc.DismissalIn(method="c", fielder_name=" O1 ", bowler_name="O3", caught_behind=True), **kw)
    check("Hall caught by the keeper O1 off O3 saves", err is None, getattr(err, "detail", ""))
    check("the summary says what changed",
          (res or {}).get("summary") == 'Innings 1: H Hall now reads "c †O1 b O3" (the card had nothing).',
          (res or {}).get("summary"))
    h = await stored("Hall")
    check("the stored row reads c, caught behind, still out", h == {"dismissal_type": "c", "caught_behind": True,
                                                                     "not_out": False}, str(h))
    row = await scorecard_row(OURS, "Hall")
    check("our scorecard reads \"c †O1 b O3\", marked as the club's",
          row and row.get("dismissal_type") == "c †O1 b O3" and row.get("dismissal_corrected") is True, str(row))
    theirs = await scorecard_row(THEIRS, "Hall")
    check("the other club reading the fixture sees the card's blank",
          theirs is not None and not theirs.get("dismissal_type") and not theirs.get("dismissal_corrected"), str(theirs))
    res, err = await call(mc.save_dismissal, game_id=str(GAME), innings_number=1, position=3,
                          data=mc.DismissalIn(method="b", bowler_name="O2", fielder_name="ignored"), **kw)
    check("Bivens bowled O2 saves, and a fielder on a bowled is dropped", err is None, getattr(err, "detail", ""))
    b = await rows("SELECT method, fielder_name, bowler_name, caught_behind FROM batting_dismissal_overrides "
                   "WHERE batting_position = 3")
    check("stored as bowled O2 with no fielder", b == [{"method": "b", "fielder_name": None, "bowler_name": "O2",
                                                        "caught_behind": None}], str(b))
    e1 = await effective("Hall")
    check("the stats views now read c, so Hall's 0 is a duck (StatLab's own read: "
          "verify_dismissal_overrides_statlab.py)", e1 == {"dismissal_type": "c", "duck": True}, str(e1))
    eds = (res or {}).get("innings", [{}])[0].get("batters", [])
    check("the editor shows the typed lines", {b["name"]: (b["typed"] or {}).get("line") for b in eds}.get("B Bivens")
          == "b O2", str(eds))
    audits = await rows("SELECT action FROM audit_events WHERE fixture_id = :g ORDER BY id", g=GAME)
    check("both saves are on the audit trail", sorted(a["action"] for a in audits) == ["dismissal_edit", "dismissal_edit"],
          str(audits))

    print("\n4. Re-stored rows")
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM batting_innings WHERE game_id = :g"), {"g": GAME})
    await store_batting()
    h = await stored("Hall")
    check("a re-read stores the rows again and Hall keeps the typed c", h and h["dismissal_type"] == "c", str(h))
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE batting_innings SET dismissal_type = NULL, caught_behind = false "
                                "WHERE game_id = :g AND batting_position IN (2, 3)"), {"g": GAME})
        # Another club's player stored at the same spot (a shared fixture read from their side).
        await conn.execute(text(
            "INSERT INTO batting_innings (game_id, player_id, innings_number, runs, not_out, batting_position, "
            " did_not_bat) VALUES (:g, :p, 1, 0, false, 2, false)"), {"g": GAME, "p": base.P_THEIRS[0]})
    async with Session() as s:
        n = await do.apply_in_sync(s, OURS, GAME)
        await s.commit()
    h, b = await stored("Hall"), await stored("Bivens")
    check("sync's re-apply puts both typed lines back (2 rows)",
          n == 2 and h["dismissal_type"] == "c" and h["caught_behind"] is True and b["dismissal_type"] == "b",
          f"{n} {h} {b}")
    other = await rows("SELECT dismissal_type FROM batting_innings WHERE player_id = :p", p=base.P_THEIRS[0])
    check("another club's row at the same spot is untouched", other == [{"dismissal_type": None}], str(other))
    s_ = await stored("Sweet")
    check("the not out is untouched", s_["not_out"] is True and s_["dismissal_type"] == "not out", str(s_))
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM batting_innings WHERE player_id = :p"), {"p": base.P_THEIRS[0]})

    print("\n5. Reset")
    res, err = await call(mc.reset_dismissal, game_id=str(GAME), innings_number=1, position=2, **kw)
    check("reset Hall", err is None, getattr(err, "detail", ""))
    h = await stored("Hall")
    check("the stored row is the card's again (no dismissal, not caught behind)",
          h == {"dismissal_type": None, "caught_behind": False, "not_out": False}, str(h))
    row = await scorecard_row(OURS, "Hall")
    check("and the scorecard's blank is back", row and not row.get("dismissal_type")
          and not row.get("dismissal_corrected"), str(row))
    b = await stored("Bivens")
    check("Bivens keeps his typed line", b["dismissal_type"] == "b", str(b))
    res, err = await call(mc.reset_dismissal, game_id=str(GAME), innings_number=1, position=2, **kw)
    check("a second reset says there is nothing to reset (409)", err is not None and err.status_code == 409)
    audits = await rows("SELECT action FROM audit_events WHERE fixture_id = :g ORDER BY id", g=GAME)
    check("the reset is on the audit trail", sorted(a["action"] for a in audits) == ["dismissal_edit", "dismissal_edit", "dismissal_reset"], str(audits))

    print("\n6. Lifespan mirror")
    src = (Path(__file__).resolve().parent.parent / "app/main.py").read_text()
    check("main.py's lifespan runs the same DDL list", "dismissal_overrides_ddl import STATEMENTS" in src)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    sys.exit(1 if base.FAIL else 0)
