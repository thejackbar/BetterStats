"""An overwrite import over a PlayHQ game that already has the club's own paired card.

Payneham (Dec 2026): two Under 16 games had a CSFW card paired to the PlayHQ game, and a person had
chosen Cricket Australia's scorecard in Card review, so the PlayHQ game (with Amy's lines under her
father's registration) was the one showing. Importing a corrected card for them failed with
"Nothing imported - every game had a row that failed", and the real cause (the one-to-one pair index
`uq_manual_games_superseded_by_game`) was hidden from the person.

Runs the SHIPPED import route bodies (preview, resolve, commit) and the audit undo against a real
Postgres, over the app's own effective views. Checks:

  * the starting state is the reported one: the card is paired but NOT preferred, PlayHQ shows,
    Peter holds the lines;
  * the import now lands: ONE manual game for the match, paired, preferred and locked, and the old
    card is gone from the live tables;
  * Amy holds the lines, Peter none, teammates unchanged, the season is counted from scorecards;
  * the replaced card is snapshotted, and the audit undo puts it back exactly (paired, not
    preferred, review_choice 'ca') with PlayHQ showing again;
  * importing the same file twice leaves one card and no error;
  * a card belonging to ANOTHER club on the same fixture is never replaced: the import says so and
    the other club's card is untouched;
  * when every game fails, the message names the first error.

Run:
  DATABASE_URL=postgresql+asyncpg://postgres@/betterstats_verify?host=/tmp&port=5439 \
  python verification/verify_import_over_paired_card.py

CONTROL: on the code before the fix the import check fails with the unique violation, and the
message check fails because no error is named.
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verify_export_games_to_import_csv as v  # noqa: E402  (its helpers, seeded the same way)
from sqlalchemy import text  # noqa: E402

import app.routers.manual_entries as me  # noqa: E402
from app.models.db import Organisation, User  # noqa: E402

check, Session = v.check, v.Session
G1, ORG, SEASON, GRADE = v.G1, v.ORG, v.SEASON, v.GRADE
PETER, AMY, SAM, KIM = v.PETER, v.AMY, v.SAM, v.KIM


async def add_card(org, card_id=None, prefers=False, choice="ca") -> uuid.UUID:
    cid = card_id or uuid.uuid4()
    async with Session() as s:
        await s.execute(text(
            "INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, home_team, away_team, "
            "opposition, superseded_by_game_id, pair_prefers_import, pairing_locked, review_choice) "
            "VALUES (:id, :o, :s, :g, '2020-12-06', 'Payneham', 'Reynella', 'Reynella', :pg, :pi, TRUE, :rc)"),
            {"id": cid, "o": org, "s": SEASON, "g": GRADE, "pg": G1, "pi": prefers, "rc": choice})
        await s.commit()
    return cid


async def cards() -> list:
    async with Session() as s:
        return [tuple(r) for r in (await s.execute(text(
            "SELECT id::text, organisation_id::text, superseded_by_game_id::text, pair_prefers_import, "
            "pairing_locked, review_choice FROM manual_games WHERE superseded_by_game_id = :g ORDER BY id"),
            {"g": G1})).all()]


async def shown_game_ids() -> list:
    async with Session() as s:
        return [r[0] for r in (await s.execute(text(
            "SELECT source FROM v_effective_games WHERE played_at = '2020-12-06' AND organisation_id = :o"),
            {"o": ORG})).all()]


async def undo(log_id: int):
    async with Session() as s:
        c, u = await s.get(Organisation, ORG), await s.get(User, v.USER)
        return await me.undo_edit(log_id=log_id, current_user=u, club=c, db=s)


async def main() -> int:
    await v.setup()
    async with Session() as s:
        rows, _summ, _warn = await v.exp.export_rows(s, str(ORG), [str(G1)])
    sheet = v.exp.to_csv(rows).replace("Freeman, Peter", "Freeman, Amy")
    base = {p: await v.effective([G1], p) for p in (PETER, SAM, KIM)}

    print("\n-- the reported state: a card is paired to the PlayHQ game, and PlayHQ is the one showing")
    old = await add_card(ORG)
    c0 = await cards()
    check("one card paired, NOT preferred, review_choice 'ca'",
          len(c0) == 1 and c0[0][3] is False and c0[0][5] == "ca", str(c0))
    check("the PlayHQ game is the match showing", await shown_game_ids() == ["api"], str(await shown_game_ids()))
    before_amy = await v.effective([G1], AMY)

    print("\n-- the corrected card imports over it")
    res, done, err = await v.run_import(sheet)
    check("the import lands (no unique violation, no 'every game had a row that failed')",
          err is None and done is not None, str(err))
    c1 = await cards()
    check("exactly one card is paired to the game, preferred and locked", len(c1) == 1 and c1[0][3] is True and c1[0][4] is True, str(c1))
    check("it is the new card; the old one is gone from the live tables", c1 and c1[0][0] != str(old), str(c1))
    check("the match now shows as the imported card", await shown_game_ids() == ["manual"], str(await shown_game_ids()))
    amy, pet = await v.effective([G1], AMY), await v.effective([G1], PETER)
    check("Amy holds the lines Peter held", amy["bat"] == base[PETER]["bat"] and amy["bowl"] == base[PETER]["bowl"] and amy["bat"] != before_amy["bat"], f"{amy} vs {base[PETER]}")
    check("Peter holds none of them", pet["bat"] == [] and pet["bowl"] == [] and pet["fld"] == [], str(pet))
    for pid in (SAM, KIM):
        check(f"{v.NAMES[pid]} is unchanged", await v.effective([G1], pid) == base[pid])
    async with Session() as s:
        auth = (await s.execute(text("SELECT import_authoritative FROM seasons WHERE id = :s"), {"s": SEASON})).scalar()
        log_id = (await s.execute(text(
            "SELECT id FROM manual_edit_logs WHERE organisation_id = :o AND action = 'import' ORDER BY id DESC LIMIT 1"),
            {"o": ORG})).scalar()
        snap = (await s.execute(text("SELECT after_json->'overwritten_games' FROM manual_edit_logs WHERE id = :i"), {"i": log_id})).scalar()
    check("the season is counted from scorecards (the old card's choice no longer holds it)", auth is True, str(auth))
    check("the replaced card is snapshotted on the audit entry", bool(snap) and snap[0].get("id") == str(old), str(snap)[:200])

    print("\n-- undo puts the replaced card back exactly")
    try:
        await undo(log_id)
        undo_err = None
    except Exception as e:  # noqa: BLE001
        undo_err = f"{type(e).__name__}: {getattr(e, 'detail', e)}"
    check("the undo runs", undo_err is None, str(undo_err))
    c2 = await cards()
    check("the old card is back: paired, not preferred, review_choice 'ca'",
          len(c2) == 1 and c2[0][0] == str(old) and c2[0][3] is False and c2[0][5] == "ca", str(c2))
    check("the PlayHQ game shows again and Peter holds his lines again",
          await shown_game_ids() == ["api"] and (await v.effective([G1], PETER))["bat"] == base[PETER]["bat"])

    print("\n-- the same file twice")
    res, done, err = await v.run_import(sheet)
    res2, done2, err2 = await v.run_import(sheet)
    c3 = await cards()
    check("a second import of the same file is accepted and leaves ONE card, still preferred",
          err is None and err2 is None and len(c3) == 1 and c3[0][3] is True, f"{err} {err2} {c3}")
    check("Amy's lines are not doubled", (await v.effective([G1], AMY))["bat"] == base[PETER]["bat"])

    print("\n-- another club's card on the same fixture is never replaced")
    await v.wipe_manual()
    other = uuid.uuid4()
    async with Session() as s:
        from app.models.db import Organisation as Org, Season, Grade
        s.add(Org(id=other, name="Reynella CC", slug="rey-export"))
        oseason, ograde = uuid.uuid4(), uuid.uuid4()
        s.add(Season(id=oseason, organisation_id=other, name="Summer 2020/21", year=2020))
        await s.flush()
        s.add(Grade(id=ograde, season_id=oseason, name="Womens 1st Grade"))
        await s.flush()
        await s.execute(text(
            "INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, opposition, "
            "superseded_by_game_id, pair_prefers_import, pairing_locked, review_choice) "
            "VALUES (:id, :o, :s, :g, '2020-12-06', 'Payneham', :pg, FALSE, TRUE, 'ca')"),
            {"id": uuid.UUID(int=77), "o": other, "s": oseason, "g": ograde, "pg": G1})
        await s.commit()
    res, done, err = await v.run_import(sheet)
    c4 = await cards()
    check("nothing is imported, and the message names another club's scorecard",
          done is None and err is not None and "another club" in err, str(err))
    check("the other club's card is untouched",
          len(c4) == 1 and c4[0][0] == str(uuid.UUID(int=77)) and c4[0][1] == str(other), str(c4))

    print("\n-- when every game fails the message says why")
    check("the message carries the first error (not only 'a row failed')",
          err is not None and "First error:" in err, str(err))

    print(f"\n{v.PASS} passed, {v.FAIL} failed")
    return 0 if v.FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
