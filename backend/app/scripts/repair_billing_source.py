"""Un-stamp modules marked as billed through Stripe that Stripe does not bill.

Until v9.177.2.2 every backend restart set ``billing_source = 'stripe'`` on any paid
module with no source, for any club holding a Stripe subscription. A module a Super
Admin had set Active by hand (a bank transfer, or free) is meant to have no source.
Stamped, it would be written into the subscription's billing_keys the next time the
club added a module, and every Stripe renewal after that would roll its renewal
date forward unpaid.

The lines on the Stripe subscription itself decide. A module stamped 'stripe' that is
not one of them goes back to NULL ("set by hand"). Nothing else on the row changes:
the club keeps the module, its status and its renewal date. A club whose
subscription cannot be read, has a line this script does not recognise, or is no
longer live is reported and left alone. Nothing is ever written to Stripe.

    python -m app.scripts.repair_billing_source all            # dry run
    python -m app.scripts.repair_billing_source all --apply
    python -m app.scripts.repair_billing_source <org id or slug> [--apply]
"""
from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import select, text
from sqlalchemy.orm import selectinload

from app.auth.modules import BILLABLE_MODULE_NAMES, BILLABLE_MODULES, billing_key_for
from app.models.db import Organisation, async_session_maker
from app.services import module_subscriptions, stripe_client
from app.services.audit_log import log_activity

LIVE = ("active", "trialing", "past_due", "unpaid")
# "BetterCricket — BetterSocials" is what checkout names a line. BetterAdmin was
# sold as BetterClubhouse for a while.
_BY_NAME = {name.lower(): key for key, name in BILLABLE_MODULE_NAMES.items()} | {"betterclubhouse": "admin"}


def _key_for_item(item: dict, product_keys: dict[str, str]) -> str | None:
    product = (item.get("price") or {}).get("product")
    if isinstance(product, str):
        return product_keys.get(product)
    product = product or {}
    key = (product.get("metadata") or {}).get("billing_key") or product_keys.get(product.get("id"))
    if key in BILLABLE_MODULES:
        return key
    return _BY_NAME.get((product.get("name") or "").split("—")[-1].strip().lower())


def billed_modules(sub: dict, product_keys: dict[str, str]) -> tuple[set[str], str | None]:
    """(modules the subscription bills, None) or (empty, why that is unknown)."""
    if sub.get("status") not in LIVE:
        return set(), f"the Stripe subscription is {sub.get('status') or 'in an unknown state'}"
    page = sub.get("items") or {}
    items = page.get("data") or []
    if not items or page.get("has_more"):
        return set(), "could not read every line on the Stripe subscription"
    keys = [_key_for_item(i, product_keys) for i in items]
    if None in keys:
        return set(), "the Stripe subscription has a line that is not a known module"
    return set(keys), None


async def run(target: str, apply: bool) -> int:
    async with async_session_maker() as session:
        query = (
            select(Organisation).where(Organisation.stripe_subscription_id.isnot(None))
            .options(selectinload(Organisation.module_subscriptions)).order_by(Organisation.name)
        )
        orgs = [o for o in (await session.execute(query)).scalars().all()
                if target == "all" or target in (str(o.id), o.slug)]
        if not orgs:
            print("No club with a Stripe subscription matches.")
            return 0
        product_keys = {r[0]: r[1] for r in (await session.execute(
            text("SELECT stripe_product_id, billing_key FROM stripe_products")
        )).all()}

        changed = skipped = 0
        for org in orgs:
            stamped = {billing_key_for(r.module_key) for r in org.module_subscriptions if r.billing_source == "stripe"}
            try:
                sub = await stripe_client.retrieve_subscription_with_products(org.stripe_subscription_id)
                billed, problem = billed_modules(sub, product_keys)
            except Exception as exc:  # noqa: BLE001 - one unreadable subscription can't stop the rest
                billed, problem = set(), f"could not read the Stripe subscription: {exc}"
            if problem:
                skipped += 1
                print(f"  SKIPPED  {org.name}: {problem}")
                continue
            # Metadata, not the lines, is what a renewal grants from. This script does
            # not edit Stripe, so say it loudly instead.
            meta = {k for k in ((sub.get("metadata") or {}).get("billing_keys") or "").split(",") if k}
            if meta - billed:
                print(f"  CHECK    {org.name}: the subscription's billing_keys metadata in Stripe lists "
                      f"{', '.join(sorted(meta - billed))}, which it does not bill. Correct it in the Stripe "
                      "dashboard, or the next renewal extends that module unpaid.")
            wrong = [k for k in BILLABLE_MODULES if k in stamped - billed]
            if not wrong:
                continue
            changed += len(wrong)
            print(f"  FIX      {org.name}: {', '.join(BILLABLE_MODULE_NAMES[k] for k in wrong)} "
                  "is not on the Stripe subscription, back to set by hand")
            for key in wrong:
                module_subscriptions.set_billing_source(org, key, None)
            if apply:
                await log_activity(session, org_id=org.id, action="billing_source_repair",
                                   target_type="organisation", target_id=org.id,
                                   details={"modules": wrong, "from": "stripe", "to": None})

        if apply:
            await session.commit()
        print(f"\n{len(orgs)} club(s) checked, {changed} module(s) {'corrected' if apply else 'to correct'}, "
              f"{skipped} club(s) skipped.")
        if not apply:
            await session.rollback()
            print("Dry run: nothing written. Re-run with --apply to write it.")
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", help="an org id, a club slug, or 'all'")
    parser.add_argument("--apply", action="store_true", help="write the corrections")
    args = parser.parse_args()
    asyncio.run(run(args.target, args.apply))


if __name__ == "__main__":
    main()
