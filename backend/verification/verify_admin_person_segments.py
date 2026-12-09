"""BetterComms -> Segments -> Active rules: "Is a club admin" and "Is the club's primary admin".

Asked for so a BetterCricket campaign can reach the PEOPLE who run clubs: every admin
at a club (there can be several), and the one Primary Club Admin, who is the person
conducting a trial. The existing "Club primary admin" rule is about the CLUB (does
anybody run it) and cannot pick a person.

Runs the SHIPPED engine against a real Postgres. Run it against the previous commit and
the checks fail on exactly what did not exist: the two fields are unknown there, the
engine DROPS an unknown rule, and every contact comes back.

    python -m verification.verify_admin_person_segments
    VERIFY_CONTROL=nocase python -m verification.verify_admin_person_segments   # control
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
DB_URL = os.environ.get("VERIFY_DATABASE_URL",
                        "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/verify_admin_person_segments")
os.environ["DATABASE_URL"] = DB_URL
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import (
    Base, ClubMembership, CommsContact, MarketingClub, OrgModuleSubscription, Organisation, User,
)
from app.services import comms_segments as seg

PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(name if ok else f"{name} ({detail})")
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


ADMIN = lambda v: {"field": "is_club_admin", "op": "eq", "value": v}               # noqa: E731
PRIMARY = lambda v: {"field": "is_primary_club_admin", "op": "eq", "value": v}     # noqa: E731
TRIAL = {"field": "trial_status", "op": "eq", "value": "in_trial"}
CLUB_PRIMARY = lambda v: {"field": "primary_admin", "op": "eq", "value": v}        # noqa: E731


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)

    async with Session() as db:
        outreach = Organisation(id=uuid.uuid4(), name="BetterCricket", slug="bettercricket", is_marketing_outreach=True)
        alpha = Organisation(id=uuid.uuid4(), name="Alpha CC", slug="alpha-cc")      # trial, three admins
        bravo = Organisation(id=uuid.uuid4(), name="Bravo CC", slug="bravo-cc")      # no trial, two admins
        charlie = Organisation(id=uuid.uuid4(), name="Charlie CC", slug="charlie-cc")  # trial, no primary assigned
        db.add_all([outreach, alpha, bravo, charlie])
        await db.flush()

        users: dict[str, User] = {}

        def user(key, org, *, role="club_admin", primary=False, email=None):
            u = User(id=uuid.uuid4(), username=key, email=email or f"{key}@example.com", display_name=key)
            db.add(u)
            users[key] = u
            return u, org, role, primary

        pending = [
            user("alice", alpha, primary=True),            # Alpha's Primary Club Admin
            user("adam", alpha),                           # a second admin at Alpha
            user("anna", alpha),                           # a third
            user("bob", bravo, primary=True),
            user("bea", bravo),
            user("chris", charlie),                        # admin, nobody primary
            user("dora", alpha),                           # an admin whose contact is not filed on a club yet
            user("coach", alpha, role="club_member"),      # a member, not an admin
            user("super", alpha, role="super_admin"),      # staff, not a club admin
        ]
        await db.flush()
        for u, org, role, primary in pending:
            db.add(ClubMembership(club_id=org.id, user_id=u.id, role=role, is_primary_admin=primary))

        mcs = {}
        for key, org in (("alpha", alpha), ("bravo", bravo), ("charlie", charlie)):
            mc = MarketingClub(id=uuid.uuid4(), name=f"{key.title()} CC", grassroots_guid=f"g-{key}",
                               utm_code=f"{key}-cc", state="VIC", kind="club", existing_org_id=org.id)
            db.add(mc)
            mcs[key] = mc
        await db.flush()
        for key, org in (("alpha", alpha), ("charlie", charlie)):
            db.add(OrgModuleSubscription(organisation_id=org.id, module_key="select", status="trial",
                                      trial_ends_at=now + timedelta(days=14)))

        contacts: dict[str, CommsContact] = {}

        def contact(key, club, email=None):
            c = CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=email,
                             name=key, marketing_club_id=mcs[club].id if club else None, source="directory")
            db.add(c)
            contacts[key] = c

        # One contact per account, filed on its club (what admin_contact_list does) ...
        for key, club in (("alice", "alpha"), ("adam", "alpha"), ("anna", "alpha"), ("bob", "bravo"),
                          ("bea", "bravo"), ("chris", "charlie"), ("coach", "alpha"), ("super", "alpha")):
            contact(key, club, f"{key}@example.com")
        contact("alice_caps", "alpha", "ALICE@Example.COM")      # same person, different case
        contact("alpha_treasurer", "alpha", "treasurer@alphacc.org")    # an ordinary officer, no account
        contact("no_email", "alpha", "")
        contact("loner", None, "loner@example.com")             # hand-added, no club, no account
        contact("dora", None, "dora@example.com")                # admin of Alpha, contact not linked to a club
        await db.commit()

    async def emails(rules, org=None):
        async with Session() as db:
            o = org or await db.get(Organisation, outreach.id)
            return {c.name for c in await seg.resolve_contacts(db, o, {"match": "all", "rules": rules})}

    async def counted(rules):
        async with Session() as db:
            return await seg.count(db, await db.get(Organisation, outreach.id), {"match": "all", "rules": rules})

    everyone = {c.name for c in contacts.values()}
    admins = {"alice", "adam", "anna", "bob", "bea", "chris", "dora", "alice_caps"}
    primaries = {"alice", "bob", "alice_caps"}

    print("the rules are part of the directory field set")
    for f in ("is_club_admin", "is_primary_club_admin"):
        check(f"the engine knows {f}", f in getattr(seg, "DIRECTORY_FIELDS", set()) and f in seg.ALL_FIELDS,
              "unknown field: the engine DROPS an unknown rule, which widens the audience to everyone")

    print("Is a club admin = yes")
    yes = await emails([ADMIN("yes")])
    check("yes reaches every admin account's contact, however many a club has", yes == admins, f"got {sorted(yes)}")
    check("all three Alpha admins are in it (a club can have several)", {"alice", "adam", "anna"} <= yes)
    check("a member and a super admin are NOT club admins", not ({"coach", "super"} & yes))
    check("an ordinary officer with no account is NOT in it", "alpha_treasurer" not in yes)
    check("a contact with no address is NOT in it", "no_email" not in yes)
    check("an admin whose contact is not filed on any club is still a club admin (it is about the person)", "dora" in yes)
    check("the address match ignores case (ALICE@Example.COM is alice)", "alice_caps" in yes)

    print("Is a club admin = no is everyone else")
    no = await emails([ADMIN("no")])
    check("no is every contact not in yes, nobody in both and nobody lost",
          no == everyone - yes and not (no & yes), f"missing {sorted(everyone - yes - no)}")
    check("a contact with no address is in no", "no_email" in no)

    print("Is the club's primary admin = yes")
    pyes = await emails([PRIMARY("yes")])
    check("yes reaches only the Primary Club Admin of each club", pyes == primaries, f"got {sorted(pyes)}")
    check("the other admins at a club with a primary are NOT in it", not ({"adam", "anna", "bea"} & pyes))
    check("a club with no primary assigned has nobody in it", "chris" not in pyes)
    check("primary is a subset of admin", pyes <= yes)
    pno = await emails([PRIMARY("no")])
    check("no is every contact not in yes, nobody in both and nobody lost",
          pno == everyone - pyes and not (pno & pyes), f"missing {sorted(everyone - pyes - pno)}")
    check("a non-primary admin IS in primary = no (they are not the trial's person)", {"adam", "anna", "bea", "chris"} <= pno)

    print("together with the club's trial: the person running a trial")
    trial_primary = await emails([TRIAL, PRIMARY("yes")])
    check("a running trial AND primary admin reaches only Alpha's primary (Bravo has no trial, Charlie has no primary)",
          trial_primary == {"alice", "alice_caps"}, f"got {sorted(trial_primary)}")
    trial_admin = await emails([TRIAL, ADMIN("yes")])
    check("a running trial AND club admin reaches every admin at the two trialing clubs and none at Bravo",
          trial_admin == {"alice", "adam", "anna", "alice_caps", "chris"}, f"got {sorted(trial_admin)}")
    check("an admin whose contact has no club cannot be placed in a trial, so a trial rule leaves them out",
          "dora" not in trial_admin)
    check("the club-level rule is a different question: Charlie has no primary, so 'Nobody assigned' still finds its contacts",
          "chris" in await emails([CLUB_PRIMARY(["unassigned"])]))

    print("reassigning the primary admin moves the audience (nothing is stored)")
    async with Session() as db:
        await db.execute(text("UPDATE club_memberships SET is_primary_admin = false WHERE user_id = "
                              "(SELECT id FROM users WHERE username = 'alice')"))
        await db.execute(text("UPDATE club_memberships SET is_primary_admin = true WHERE user_id = "
                              "(SELECT id FROM users WHERE username = 'adam')"))
        await db.commit()
    moved = await emails([PRIMARY("yes")])
    check("after a reassignment the new primary is reached and the old one is not",
          moved == {"adam", "bob"},
          f"got {sorted(moved)}")
    check("and the trial audience follows it", await emails([TRIAL, PRIMARY("yes")]) == {"adam"})

    print("count() agrees with the resolved audience")
    check("counts match", await counted([ADMIN("yes")]) == len(admins) and await counted([PRIMARY("yes")]) == len(moved))

    print("directory only")
    jsx = (Path(__file__).resolve().parents[2] / "frontend/src/pages/admin/bettercomms/segmentFields.jsx").read_text()
    club_part, _, dir_part = jsx.partition("export const DIRECTORY_FIELD_DEFS")
    check("the picker offers both in the directory field set", "is_club_admin:" in dir_part and "is_primary_club_admin:" in dir_part)
    check("and in the club field set not at all", "is_club_admin" not in club_part and "is_primary_club_admin" not in club_part)
    async with Session() as db:
        ordinary = Organisation(id=uuid.uuid4(), name="Ordinary CC", slug="ordinary-cc")
        db.add(ordinary)
        await db.commit()
        await db.refresh(ordinary)
    check("a club build that names either gets nobody, not everybody",
          await emails([ADMIN("yes")], org=ordinary) == set() and await emails([PRIMARY("yes")], org=ordinary) == set())

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("FAILED:\n  " + "\n  ".join(FAIL))
    await engine.dispose()
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
