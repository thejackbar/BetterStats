"""A girls' grade is not the boys' grade with a bracket on the end.

Reported by Payneham: Dean Roocke (and other boys) showed in StatLab's Women's list and on a
profile under the Women's filter, all from the 2012/13 U15 Red side. The club had ticked "U15 Red"
as Men's and Juniors and "U15 Red (Girls)" as Juniors and Women's. A grade is identified by its
name with the season sponsor's bracket removed ("B Grade (DXC Technology)" is "B Grade"), and that
rule removed ANY bracket, so "(Girls)" went too. Both grades then shared the key "u15 red", their
answers were pooled, and each grade read as Men's, Juniors AND Women's.

Runs the SHIPPED `strip_sponsor_suffix`, `org_grade_category_sets`, `resolve_scope`, the SQL
`iq_filters.grade_base` and the association backfill's `_GRADE_KEY` against a real Postgres.

    DATABASE_URL=postgresql+asyncpg://postgres@/betterstats_verify?host=/tmp&port=5439 \
      python verification/verify_grade_identity_key.py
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
DB_URL = os.environ.get("VERIFY_DATABASE_URL") or os.environ.get(
    "DATABASE_URL", "postgresql+asyncpg://postgres@/betterstats_verify?host=/tmp&port=5439")
os.environ["DATABASE_URL"] = DB_URL

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models.db import Base  # noqa: E402
from app.services import grade_labels as gl  # noqa: E402
from app.services.grade_scope import resolve_scope  # noqa: E402
from app.services import iq_filters  # noqa: E402

engine = create_async_engine(DB_URL, echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)
PASS = FAIL = 0


def check(label, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}" + (f"  -- {detail}" if detail else ""))


ORG = uuid.uuid4()
S12, S13 = uuid.uuid4(), uuid.uuid4()
G_RED12, G_GIRLS12, G_B12 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
G_RED13, G_B13 = uuid.uuid4(), uuid.uuid4()


async def build():
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS grade_merge_logs (
                id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(),
                org_id UUID NOT NULL, canonical_name TEXT NOT NULL,
                alias_name TEXT NOT NULL, undone_at TIMESTAMPTZ)"""))


async def seed():
    async with Session() as s:
        await s.execute(text("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i,'Payneham','payneham-gik',true)"), {"i": ORG})
        for sid, nm, yr in ((S12, "Summer 2012/13", 2012), (S13, "Summer 2013/14", 2013)):
            await s.execute(text("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i,:o,:n,:y)"),
                            {"i": sid, "o": ORG, "n": nm, "y": yr})
        rows = ((G_RED12, S12, "U15 Red", ["senior", "junior"]),
                (G_GIRLS12, S12, "U15 Red (Girls)", ["junior", "womens"]),
                (G_B12, S12, "B Grade (DXC Technology)", ["senior"]),
                (G_RED13, S13, "U15 Red", ["senior", "junior"]),
                (G_B13, S13, "B Grade (Solo Energy)", ["senior"]))
        for gid, sid, nm, cats in rows:
            await s.execute(text(
                "INSERT INTO grades (id, season_id, name, grassroots_id, category, categories) "
                "VALUES (:i,:s,:n,:g,:c, CAST(:cs AS text[]))"),
                {"i": gid, "s": sid, "n": nm, "g": str(gid), "c": cats[0], "cs": cats})
        await s.commit()


NAMES = ["B Grade (DXC Technology)", "B Grade (Solo Energy)", "B Grade", "U15 Red (Girls)", "U15 Red (Women's)",
         "U15 Red (Boys)", "U15 Red", "A Grade (Div 1)", "C1 (boys)", "Under 14 (GIRLS)", "Ladies (Mixed)",
         "Masters (Over 40s)", "Premier (Cricket Australia)", "Div 2 (Hoppers Crossing)", "X (Womens Premier)"]


async def main():
    print("\n-- the rule on names")
    f = getattr(gl, "strip_sponsor_suffix")
    check("a sponsor's bracket still comes off", f("B Grade (DXC Technology)") == "B Grade")
    check("a different sponsor reads as the same grade", f("B Grade (Solo Energy)") == f("B Grade (DXC Technology)"))
    for n in ("U15 Red (Girls)", "U15 Red (Women's)", "U15 Red (Boys)", "C1 (boys)", "Under 14 (GIRLS)",
              "Ladies (Mixed)", "X (Womens Premier)"):
        check(f"{n!r} keeps its bracket (it says who plays)", f(n) == n, f(n))
    check("U15 Red and U15 Red (Girls) are two grades", gl.grade_key("U15 Red") != gl.grade_key("U15 Red (Girls)"))

    await build()
    await seed()
    async with Session() as s:
        print("\n-- the categories each grade reads as")
        sets = await gl.org_grade_category_sets(s, ORG)
        red = gl.categories_for_name(sets, "U15 Red")
        girls = gl.categories_for_name(sets, "U15 Red (Girls)")
        check("U15 Red is Men's and Juniors, nothing else", set(red) == {"senior", "junior"}, str(set(red)))
        check("U15 Red (Girls) is Juniors and Women's, nothing else", set(girls) == {"junior", "womens"}, str(set(girls)))
        check("two seasons of one sponsored grade still pool to one", gl.categories_for_name(sets, "B Grade") == frozenset({"senior"}))

        print("\n-- what each filter leaves out")
        wom = await resolve_scope(s, str(ORG), categories="womens")
        men = await resolve_scope(s, str(ORG), categories="senior")
        jun = await resolve_scope(s, str(ORG), categories="junior")
        ex = lambda sc: {str(x) for x in sc.excluded_ids}
        check("Women's leaves out the boys' U15 Red, both seasons", {str(G_RED12), str(G_RED13)} <= ex(wom), str(ex(wom)))
        check("Women's keeps U15 Red (Girls)", str(G_GIRLS12) not in ex(wom))
        check("Women's leaves out the senior B Grade", {str(G_B12), str(G_B13)} <= ex(wom))
        check("Men's keeps the boys' U15 Red", str(G_RED12) not in ex(men) and str(G_RED13) not in ex(men))
        check("Men's leaves out U15 Red (Girls)", str(G_GIRLS12) in ex(men), str(ex(men)))
        check("Juniors keeps both U15 Red grades", not ({str(G_RED12), str(G_GIRLS12)} & ex(jun)))

        print("\n-- SQL reads a grade the same way Python does")
        sql_base = iq_filters.grade_base("n")
        for n in NAMES:
            got = (await s.execute(text(f"SELECT {sql_base} FROM (SELECT CAST(:n AS text) AS n) t"), {"n": n})).scalar()
            check(f"grade_base({n!r})", got == f(n), f"sql {got!r} python {f(n)!r}")
        from app.services import association_backfill as ab
        for n in NAMES:
            sql = ab._GRADE_KEY.replace("COALESCE(gml.canonical_name, gr.name)", "CAST(:n AS text)")
            got = (await s.execute(text(f"SELECT {sql}"), {"n": n})).scalar()
            check(f"backfill key({n!r})", got == gl.grade_key(n), f"sql {got!r} python {gl.grade_key(n)!r}")

    await engine.dispose()
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
