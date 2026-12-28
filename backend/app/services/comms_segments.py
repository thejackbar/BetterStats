"""BetterComms dynamic segments — evaluate a saved query into a contact set.

A segment ``definition`` is ``{"match": "all", "rules": [{field, op, value}, ...]}``.
Rules are ANDed (``match: all``). Every rule maps to a safe, whitelisted column —
there is no raw SQL from the client. Fields span three layers:

  * contact   — tag, source (on comms_contacts)
  * player    — role, gender, squad_team (on the linked players row)
  * stat      — matches / runs / wickets / catches THIS SEASON (summed from
                player_season_stats for the club's latest season)

A player/stat rule implies the contact must be a linked player with stats, so it
naturally narrows to the squad. The send gate (sendable_where) is always applied,
so a segment can never reach an unsubscribed / bounced / suppressed address.
See docs/bettercomms-architecture.md.
"""
from __future__ import annotations

import logging
import uuid
from typing import Optional

from sqlalchemy import select, func, exists, and_, or_, text, cast, String, Integer, column, false
from sqlalchemy.orm import aliased
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import (
    CommsContact, CommsSegment, CommsSegmentMember, EmailSuppression, FeeMember, Player,
    PlayerSeasonStats, PlayerAvailability, Season,
    MarketingClub, Organisation, CommsRecipient, EmailEvent, ClubOnboardingRequest,
    ClubMembership, CrmDeal, CrmPipeline, CrmStage, User,
)
from app.services.club_directory import _RESOLVED_VISITS
from app.services import club_trial_window
from app.services.marketing_org import org_is_outreach

logger = logging.getLogger(__name__)

# Field groups decide which joins a definition needs.
CONTACT_FIELDS = {"tag", "source"}
PLAYER_FIELDS = {"role", "gender", "squad_team"}
STAT_FIELDS = {
    "matches_this_season", "runs_this_season", "wickets_this_season", "catches_this_season",
    "fifties_this_season", "hundreds_this_season", "five_wickets_this_season",
}
# availability correlates on the contact's player_id, so it needs no join.
# `owes_money` also keys on player_id, but its value can't be expressed in SQL:
# a balance is derived from the rate card, days played and payments, never
# stored. build_query resolves the owing set in Python first (one call to the
# same fees calculation the Accounts screen uses) and the rule becomes a plain
# `player_id IN (...)`, so an audience can never disagree with the balance a
# treasurer is looking at.
SPECIAL_FIELDS = {"availability", "owes_money"}

# ─── Club directory-attribute fields (the Lists→Segments merge) ──────────────
# What kind of member someone is, resolved from the SAME directory.list_people
# read the old List filters used, so an Active rule and the retired List filter
# can never disagree. There is no SQL for these — the person's membership type /
# tier / squad / role / honour / status lives across half a dozen tables — so
# build_query resolves the matching people in Python (one list_people call) and
# the rule becomes a plain `player_id IN (…) OR member_id IN (…)`, the exact
# `owes_money` precedent one field group up. A directory-minted contact carries
# BOTH ids (a read-through player has only player_id, a non-player only
# member_id), so matching either covers every person shape.
MEMBER_MULTI_FIELDS = {
    "mem_membership_type", "mem_membership_tier", "mem_squad", "mem_gender",
    "mem_club_role", "mem_honour",
}
MEMBER_FIELDS = MEMBER_MULTI_FIELDS | {"mem_is_playing", "mem_player_status"}
# The Directory role segments (services/directory.py) a `mem_club_role` key maps
# to. Kept in step with list_people's own labels.
_CLUB_ROLE_SEG = {
    "volunteer": "Volunteer", "committee": "Committee",
    "official": "Official", "office_bearer": "Office Bearer",
}

# ─── Directory (BetterCricket outreach) fields ───────────────────────────────
# These describe a prospect club / its officer rather than a player, so they only
# appear in the BetterCricket Clubs Directory comms context. They let a segment
# track who has DONE something (was emailed, opened, clicked, enquired) or where
# the club sits (its state, association, our outreach pipeline status, and whether
# the club is already a customer). All read data we already hold — no new tracking.
DIR_YESNO_FIELDS = {"exported", "emailed", "opened", "clicked", "enquired",
                    "is_club_admin", "is_primary_club_admin"}
# ``is_club_admin`` / ``is_primary_club_admin`` are facts about the PERSON, where
# ``primary_admin`` below is a fact about the CLUB (does anybody run it). They pick
# out the people who hold the role, so a campaign can reach "the person conducting
# the trial" (the club's Primary Club Admin) or every admin at a club (there can be
# several). Both are read live off the account (users + club_memberships), matched to
# the contact by email, never stored as a tag: who the primary admin is can be
# reassigned at any time and a stored tag would then email the old one.
# Where the club sits on BetterCricket's OWN sales pipeline. Won / not won is a
# clean partition of every directory club, so one single-select answers both
# directions: pick Won to reach the clubs that bought, pick the other to reach
# everyone else.
DIR_DEAL_FIELDS = {"deal_won"}
# Whether the contact's club has a marketing teaser snapshot, and what state it
# is in (services/club_teaser.py). A contact-level rule like club_is: it reads the
# contact's own marketing_club_id, so it needs no MarketingClub join and a contact
# with no directory club simply has no snapshot.
DIR_TEASER_FIELDS = {"teaser_snapshot", "teaser_pictures"}
# ``teaser_pictures`` (yes / no) is the stricter question: does the contact's club
# have EVERY teaser picture on the media volume right now (the email dashboard,
# the share card and both ad sizes), so {{teaser_image_url}} renders in the
# email. ``image_ready`` above is only the database's claim that the club was
# drawn, which a restore, an unmounted volume or a format added later makes
# false; this rule reads the files (club_teaser_images.complete_tokens).
# ``image_ready`` is not a status: it is a good snapshot whose picture has been
# drawn, i.e. a club that can be sent {{teaser_image_url}} without a broken box.
TEASER_STATES = ("ok", "empty", "junior_only", "error", "none", "image_ready")
# Naming a club or a person outright, rather than describing them. Both are
# ORDINARY RULES and are ANDed with everything else like any other, so "is any
# of" NARROWS the audience to those clubs/people — it does not add them on top
# of what the other rules matched. "is none of" is the counterpart and is what
# takes a test club or one person out of a send.
#
# Neither needs the MarketingClub join: the club rule reads the contact's own
# ``marketing_club_id`` and the contact rule its id. That is not a shortcut — an
# inner join would drop every contact with no directory club, so "is none of
# club X" would quietly lose the hand-added contacts too.
DIR_PICK_FIELDS = {"club_is", "contact_is"}
# Multi-value (the rule value is a list of keys; match = ANY).
DIR_MULTI_FIELDS = {"is_trialing", "requested_trial", "had_demo", "visited_page",
                    "primary_admin", "teaser_snapshot"}
DIR_CLUB_FIELDS = {"club_state", "association", "country", "directory_status", "customer_status",
                   "is_subscriber", "trial_kind", "is_trialing", "requested_trial", "had_demo",
                   "visited_page", "primary_admin"} | DIR_DEAL_FIELDS
# Where the club's own trial actually stands, read off its subscription rows via
# services/club_trial_window.py — the SAME definition the {{trial_days_left}} /
# {{trial_days_since_expiry}} merge variables resolve from, so the number an
# email prints is the number the audience was picked on. `trial_status` answers
# in-a-trial / expired outright; the two numeric fields narrow it ("ends within
# 7 days", "expired in the last month"). A club with no tracked trial has no
# number, so it can never be swept into either by a bound alone.
DIR_TRIAL_FIELDS = {"trial_status", "trial_days_left", "trial_days_since_expiry"}
# Where ONE module's trial stands at the club, read live off that module's own subscription
# rows. ``trial_status`` answers for the club as a whole (its latest end date across every
# module), so it cannot see a club whose BetterStats trial was ended while the others run on.
# The rule value is "<billable module>:<state>", e.g. "core:in_trial".
DIR_MODULE_TRIAL_FIELDS = {"module_trial"}
MODULE_TRIAL_STATES = ("in_trial", "expired", "none", "ended_early")
# Pick-one club fields that take "is not" (op ``neq``) as well as "is". Every one is a fact
# about the club, so the negation is "every other club": see ``_negate``. A yes/no field
# already has its opposite as a value and a multi-select is "any of", so neither is here.
DIR_NEGATABLE_FIELDS = {"trial_status", "module_trial", "customer_status",
                        "directory_status", "club_state", "association", "country"}
# Numeric club-level metrics: page views / distinct visitors (from the same
# UTM-resolved usage_events attribution the Club Directory + engagement score
# use) and the cached engagement score. gte/lte only (no strict < / >
# — mirrors the Club Directory's own engagement-score filter).
DIR_METRIC_FIELDS = {"page_views", "distinct_visitors", "engagement_score"}
DIRECTORY_FIELDS = (DIR_YESNO_FIELDS | DIR_CLUB_FIELDS | DIR_METRIC_FIELDS
                    | DIR_TRIAL_FIELDS | DIR_PICK_FIELDS | DIR_TEASER_FIELDS | DIR_MODULE_TRIAL_FIELDS)
# Directory fields that need the linked MarketingClub joined in (visited_page
# correlates a usage_events row on marketing_clubs.utm_code; the trial/demo
# fields read marketing_clubs columns; the metric fields read/join off it too).
_DIR_MC_FIELDS = {"club_state", "association", "country", "directory_status", "customer_status",
                  "is_subscriber", "trial_kind", "is_trialing", "requested_trial", "had_demo",
                  "visited_page", "primary_admin"} | DIR_METRIC_FIELDS | DIR_TRIAL_FIELDS | DIR_DEAL_FIELDS \
    | DIR_MODULE_TRIAL_FIELDS
# Directory fields that read the CUSTOMER Organisation the prospect converted
# into (joined via marketing_clubs.existing_org_id): customer_status reads its
# subscription_status, is_subscriber its live Stripe subscription id, trial_kind
# its onboarding_method (how the club started a trial).
_DIR_CUST_FIELDS = {"customer_status", "is_subscriber", "trial_kind"}
# The two onboarding_method values that mean "the club started a trial", by how
# it began. The same grouping crm_targets uses for its trial deals.
_TRIAL_KINDS = ("self_serve_trial", "super_admin_trial")
# The two visit-count fields need the extra usage_events aggregate join;
# engagement_score reads straight off marketing_clubs.engagement_score.
_DIR_VISIT_FIELDS = {"page_views", "distinct_visitors"}

# Tracked public pages a prospect can be matched on (key → path filter). A
# BetterCricket outreach email tags its links with the club's utm_code (as
# ?utm_id=… or ?utm_source=…), captured into usage_events.utm_id / utm_source,
# so a visit maps back to the club.
_VISIT_PATH_SQL = {
    "stats": "split_part(ue.path, '?', 1) ~* '^/modules/betterstats(/|$)'",
    "select": "split_part(ue.path, '?', 1) ~* '^/modules/betterselect(/|$)'",
    "socials": "split_part(ue.path, '?', 1) ~* '^/modules/bettersocials(/|$)'",
    "admin": "split_part(ue.path, '?', 1) ~* '^/modules/betteradmin(/|$)'",
    "betteriq": "split_part(ue.path, '?', 1) ~* '^/modules/betteriq(/|$)'",
    "fantasy": "split_part(ue.path, '?', 1) ~* '^/modules/betterfantasy(/|$)'",
    "pricing": "split_part(ue.path, '?', 1) ~* '^/pricing(/|$)'",
    "compare": "split_part(ue.path, '?', 1) ~* '^/compare(/|$)'",
    "about": "split_part(ue.path, '?', 1) ~* '^/about(/|$)'",
    "faq": "split_part(ue.path, '?', 1) ~* '^/faq(/|$)'",
    "contact": "split_part(ue.path, '?', 1) ~* '^/contact(/|$)'",
}
_DEMO_STATUSES = ("in_trial", "trial_expired", "customer")

# Where a club stands on having somebody at the club actually running it. The
# three states PARTITION every directory row, which is what lets one rule both
# include and exclude: picking `unassigned` targets the test clubs, picking the
# other two leaves them out.
#
#   assigned       — somebody at the club is its Primary Club Admin
#   unassigned     — the club is on the platform, but nobody ever was. A super
#                    admin created or synced it and no real contact took it
#                    over: in practice, a test club.
#   not_onboarded  — there is no club record at all, so there is nobody to be
#                    its admin. An ordinary prospect, NOT a test club — which is
#                    the whole reason this is three states and not a yes/no.
#                    Lumping these in with `unassigned` would make "exclude the
#                    clubs with no primary admin" quietly drop every prospect in
#                    the directory, i.e. almost the entire audience.
_PRIMARY_ADMIN_STATES = ("assigned", "unassigned", "not_onboarded")


def _has_primary_admin_clause():
    """Correlated EXISTS: this directory club's org has a Primary Club Admin.
    The same two conditions ``trial_engagement.org_has_primary_admin`` uses —
    the primary flag is only ever set on a club_admin, and the suite asserts the
    two agree row for row rather than taking that on trust."""
    return exists().where(
        ClubMembership.club_id == MarketingClub.existing_org_id,
        ClubMembership.role == "club_admin",
        ClubMembership.is_primary_admin.is_(True),
    )


def _admin_person_clause(*, primary: bool):
    """Correlated EXISTS: this contact IS a club admin (``primary``: the club's Primary
    Club Admin). Matched on the address, case-folded. A contact with no address, or whose
    address is not any account's, is not one. The same two facts as
    ``_has_primary_admin_clause`` (``role = 'club_admin'``, ``is_primary_admin``), read per
    person instead of per club."""
    conds = [
        func.lower(User.email) == func.lower(CommsContact.email),
        ClubMembership.user_id == User.id,
        ClubMembership.role == "club_admin",
    ]
    if primary:
        conds.append(ClubMembership.is_primary_admin.is_(True))
    return exists().where(*conds)


def _uuid_list(val) -> list:
    """The ids in a rule value, junk dropped. A rule can arrive from a saved
    segment or a hand-made request, so a value that is not a uuid is ignored
    rather than raising — but see _pick_clause for why an ALL-junk value must
    not then read as "no filter"."""
    out = []
    for raw in _as_list(val):
        try:
            out.append(uuid.UUID(str(raw)))
        except (ValueError, TypeError, AttributeError):
            continue
    return out


def _pick_clause(col, val, op, *, nullable: bool):
    """``col IN (ids)`` / ``col NOT IN (ids)`` for a rule that names rows outright.

    An empty selection drops the rule, the same as every other multi-value field
    — a picker nobody has chosen from yet must not empty the audience.

    ``nullable`` matters for the exclude side: ``marketing_club_id NOT IN (…)``
    is NULL for a contact that has no club, which SQL treats as not-matching, so
    "is none of club X" would silently drop every contact with no directory club
    at all. They are exactly the people an exclusion should LEAVE ALONE.
    """
    ids = _uuid_list(val)
    if not ids:
        return None
    if op == "not_in":
        clause = ~col.in_(ids)
        return or_(col.is_(None), clause) if nullable else clause
    return col.in_(ids)


def _won_deal_clause():
    """Correlated EXISTS: this directory club has a deal sitting in a WON stage
    on BetterCricket's own sales pipeline.

    WON-NESS COMES FROM THE STAGE, not ``crm_deals.status`` — the same rule
    ``sales_commissions.deal_state`` follows, and for the same reason: the two
    normally agree because every writer derives status from the stage, but the
    live data has rows where they disagree, and the stage is what a reader sees
    on the board.

    Scoped through the STAGE'S OWN PIPELINE rather than ``crm_deals.scope``, so
    a club's own CRM deal (a sponsorship renewal, a grant) can never read as
    BetterCricket having sold them something. Archived deals are excluded, which
    is what every other CRM read does (the commission report included): the
    question is where the club sits on the pipeline, and an archived deal is off
    it.
    """
    return (
        select(CrmDeal.id)
        .join(CrmStage, CrmStage.id == CrmDeal.stage_id)
        .join(CrmPipeline, CrmPipeline.id == CrmStage.pipeline_id)
        .where(
            CrmDeal.marketing_club_id == MarketingClub.id,
            CrmDeal.archived_at.is_(None),
            CrmPipeline.scope == "platform",
            CrmStage.is_won.is_(True),
        )
        .exists()
    )


def _primary_admin_clause(val):
    states = [v for v in _vocab_list(val) if v in _PRIMARY_ADMIN_STATES]
    if not states:
        return None
    onboarded = MarketingClub.existing_org_id.isnot(None)
    has_admin = _has_primary_admin_clause()
    parts = []
    if "assigned" in states:
        parts.append(and_(onboarded, has_admin))
    if "unassigned" in states:
        parts.append(and_(onboarded, ~has_admin))
    if "not_onboarded" in states:
        parts.append(MarketingClub.existing_org_id.is_(None))
    return or_(*parts) if len(parts) > 1 else parts[0]


def _teaser_clause(val):
    """The contact's club has a teaser snapshot in any of the picked states.

    ``none`` means no snapshot row at all. Unrecognised values are dropped, and
    a selection with none left drops the rule, like the other multi-selects.
    """
    states = [s for s in _vocab_list(val) if s in TEASER_STATES]
    if not states:
        return None
    from sqlalchemy import table as _table, column as _column
    t = _table("club_teaser_snapshots", _column("marketing_club_id"), _column("status"),
               _column("image_version"))
    real = [s for s in states if s not in ("none", "image_ready")]
    parts = []
    if real:
        parts.append(exists().where(t.c.marketing_club_id == CommsContact.marketing_club_id,
                                    t.c.status.in_(real)))
    if "image_ready" in states:
        parts.append(exists().where(t.c.marketing_club_id == CommsContact.marketing_club_id,
                                    t.c.status == "ok", t.c.image_version.isnot(None)))
    if "none" in states:
        parts.append(~exists().where(t.c.marketing_club_id == CommsContact.marketing_club_id))
    return or_(*parts) if len(parts) > 1 else parts[0]


def _teaser_pictures_clause(val, tokens):
    """yes: the contact's club has a good snapshot AND every picture file is on
    disk (``tokens`` is that set, read from the volume). no: everyone else,
    including a contact with no directory club and a club that was never drawn.

    A value that is not yes or no fails CLOSED to nobody: this decides who an
    email with a picture in it goes to, and widening on a typo would send it to
    clubs whose picture is a broken box. An unfilled rule returns None like the
    other selects (the editor strips those before saving).
    """
    v = _vocab(val)
    if not v:
        return None
    if v not in ("yes", "no"):
        return false()
    from sqlalchemy import table as _table, column as _column, any_, literal
    from sqlalchemy import Text
    from sqlalchemy.dialects.postgresql import ARRAY
    t = _table("club_teaser_snapshots", _column("marketing_club_id"), _column("status"),
               _column("image_version"), _column("snapshot"), _column("token"))
    # One bound text[] (not a thousand IN literals): the same shape as the
    # `= ANY(CAST(:ids AS uuid[]))` rule for reads over a big set of ids.
    on_disk = t.c.token == any_(literal(sorted(tokens or ()), type_=ARRAY(Text)))
    drawn_and_served = exists().where(
        t.c.marketing_club_id == CommsContact.marketing_club_id,
        # The same three facts the picture route checks before it serves a file
        # (public_teaser.get_teaser_image), plus the files themselves.
        t.c.status == "ok", t.c.snapshot.isnot(None), t.c.image_version.isnot(None), on_disk)
    return drawn_and_served if v == "yes" else ~drawn_and_served


def _vocab(val) -> str:
    """One value from a fixed vocabulary, matched case-insensitively.

    The picker only ever writes the lowercase key, but a rule can also arrive
    from a saved segment or a hand-made request, and "WON" meaning something
    different from "won" is a trap: an unrecognised value drops the CONDITION,
    which WIDENS the segment to everyone rather than narrowing it. Failing open
    on a typo is the worst direction for an email audience.
    """
    return str(val or "").strip().lower()


def _vocab_list(val) -> list:
    """:func:`_vocab` over a multi-select's list of values."""
    return [v.strip().lower() for v in _as_list(val)]


def _as_list(val):
    """A rule value that may be a list, a single scalar, or a comma string."""
    if isinstance(val, (list, tuple)):
        return [str(v).strip() for v in val if str(v).strip()]
    s = str(val or "").strip()
    if not s:
        return []
    return [p.strip() for p in s.split(",") if p.strip()]


def _visited_clause(val):
    """Correlated EXISTS over usage_events for a visit attributable to this
    contact's club, matching ANY of the selected pages. The club's UTM code lands
    in usage_events.utm_id OR usage_events.utm_source depending on how the campaign
    tagged the link (utm_source={{utm_code}} is how outreach is sent in practice),
    so a visit matches on either. Safe SQL: page filters come from a fixed map and
    the club code is a column, never interpolated."""
    pages = _as_list(val)
    extra = ""
    if pages and "any" not in pages:
        frags = [_VISIT_PATH_SQL[p] for p in pages if p in _VISIT_PATH_SQL]
        if not frags:
            return None
        extra = " AND (" + " OR ".join(frags) + ")"
    # A visit resolves to the club via its utm_code (in utm_id or utm_source), a
    # manual alias (marketing_utm_aliases) an operator mapped to the club, OR by
    # landing on the club's own page (first path segment == utm_code).
    path_code = "split_part(split_part(ue.path, '?', 1), '/', 2)"
    return text(
        "EXISTS (SELECT 1 FROM usage_events ue "
        "LEFT JOIN marketing_utm_aliases ua_i ON ua_i.utm_value = ue.utm_id "
        "                                    AND ua_i.marketing_club_id IS NOT NULL "
        "LEFT JOIN marketing_utm_aliases ua_s ON ua_s.utm_value = ue.utm_source "
        "                                    AND ua_s.marketing_club_id IS NOT NULL "
        f"LEFT JOIN marketing_utm_aliases ua_p ON ua_p.utm_value = {path_code} "
        "                                    AND ua_p.marketing_club_id IS NOT NULL "
        "WHERE ue.event_type = 'page_view' "
        # A stale UTM captured once in a browser tab keeps riding along on every
        # later page view from that tab, including a staff member's own
        # authenticated admin browsing — exclude that from "this prospect
        # visited our marketing pages" the same way the Club Directory /
        # engagement score now do.
        "AND ue.user_id IS NULL AND split_part(ue.path, '?', 1) !~* '^/admin' AND ("
        "ue.utm_id = marketing_clubs.utm_code OR ue.utm_source = marketing_clubs.utm_code "
        "OR ua_i.marketing_club_id = marketing_clubs.id "
        "OR ua_s.marketing_club_id = marketing_clubs.id "
        "OR ua_p.marketing_club_id = marketing_clubs.id "
        f"OR ({path_code} <> '' AND {path_code} = marketing_clubs.utm_code) "
        f"OR ({path_code} <> '' AND EXISTS (SELECT 1 FROM organisations o "
        f"     WHERE o.id = marketing_clubs.existing_org_id AND o.slug = {path_code})))"
        + extra + ")")

ALL_FIELDS = CONTACT_FIELDS | PLAYER_FIELDS | STAT_FIELDS | SPECIAL_FIELDS | MEMBER_FIELDS | DIRECTORY_FIELDS

_STAT_COLUMN = {
    "matches_this_season": "matches",
    "runs_this_season": "runs",
    "wickets_this_season": "wickets",
    "catches_this_season": "catches",
    "fifties_this_season": "fifties",
    "hundreds_this_season": "hundreds",
    "five_wickets_this_season": "five_wickets",
}


def matching_where(club_id):
    """Who MATCHES, for showing a segment on screen: every contact of the club except people who asked to be
    taken off the public site. Unlike ``sendable_where`` it keeps the unsubscribed, bounced, complained and
    suppressed, so a segment still lists a person after they opted out and the screen can say they will not be
    emailed. NEVER use it to decide who to send to: every send, campaign and entry segment keeps
    ``sendable_where`` (the default of every function below)."""
    return [CommsContact.organisation_id == club_id, *_not_removed_person()]


async def sendable_ids(session: AsyncSession, contacts) -> set:
    """Of these contacts, the ids that ``sendable_where`` would let through. Evaluated from the rows themselves plus
    one batched look at the global suppression list and at archived clubs, so it agrees with the SQL gate for the
    same people."""
    ok = [c for c in contacts if c.subscribed and not c.bounced and not c.complained and not c.excluded]
    if not ok:
        return set()
    suppressed: set = set()
    emails = sorted({(c.email or "").lower() for c in ok if c.email})
    for i in range(0, len(emails), 5000):
        suppressed.update((await session.execute(
            select(func.lower(EmailSuppression.email)).where(func.lower(EmailSuppression.email).in_(emails[i:i + 5000])))).scalars().all())
    club_ids = sorted({c.marketing_club_id for c in ok if c.marketing_club_id}, key=str)
    archived: set = set()
    if club_ids:
        mc = aliased(MarketingClub)
        archived = set((await session.execute(
            select(mc.id).where(mc.id.in_(archived_club_ids()), mc.id.in_(club_ids)))).scalars().all())
    return {c.id for c in ok if (c.email or "").lower() not in suppressed and c.marketing_club_id not in archived}


def service_where(club_id):
    """The send gate for a SERVICE campaign: functional emails about a person's account and trial, with no promotion.

    It is ``sendable_where`` minus the marketing unsubscribe (``subscribed``): a person who unsubscribed from marketing
    can still be sent a purely functional email. Everything that means the address is not safe to write to still stops
    it: a hard bounce, a spam complaint, an exclusion, the global suppression list, and a person hidden at their own
    request. Only a campaign a person has marked Service uses this; every other send uses ``sendable_where``."""
    return [
        CommsContact.organisation_id == club_id,
        CommsContact.bounced.is_(False),
        CommsContact.complained.is_(False),
        CommsContact.excluded.is_(False),
        ~exists().where(func.lower(EmailSuppression.email) == func.lower(CommsContact.email)),
        *_not_removed_person(),
        *_club_not_archived(),
    ]


def _gate(club_id, sendable_only: bool, service: bool):
    if not sendable_only:
        return matching_where(club_id)
    return service_where(club_id) if service else sendable_where(club_id)


def sendable_where(club_id):
    """The always-on send gate shared with routers/comms.py: subscribed, not
    bounced / complained / excluded per club, and not on the global suppression
    list."""
    return [
        CommsContact.organisation_id == club_id,
        CommsContact.subscribed.is_(True),
        CommsContact.bounced.is_(False),
        CommsContact.complained.is_(False),
        CommsContact.excluded.is_(False),
        ~exists().where(func.lower(EmailSuppression.email) == func.lower(CommsContact.email)),
        *_not_removed_person(),
        *_club_not_archived(),
    ]


def archived_club_ids():
    """The Clubs Directory rows whose BetterCricket club has been archived, as a sub-query of ids.

    Archiving is how a club is taken off the platform, usually because it asked to be, so it is the one place
    "this club is gone" is recorded. Read live, never stored: restoring the club (or the club registering again,
    which un-archives it) makes its people sendable again with nothing to undo."""
    mc, o = aliased(MarketingClub), aliased(Organisation)
    return select(mc.id).join(o, o.id == mc.existing_org_id).where(o.archived_at.is_not(None))


def _club_not_archived():
    """Nobody at an archived club is sent anything: a campaign, a one-off email or a service email. A contact with
    no club (a club's own members, a club-less outreach contact) is untouched. Aliased sub-query for the same
    reason as ``_not_removed_person``."""
    return [or_(CommsContact.marketing_club_id.is_(None),
                CommsContact.marketing_club_id.not_in(archived_club_ids()))]


def _not_removed_person():
    """A contact linked to a person who asked to be removed (migration 316) is
    never in an audience, even when the address on file is new.

    Independent sub-queries over ALIASED tables, on purpose: the outer query often
    joins Player already, and a correlated EXISTS over the same table is correlated
    away by SQLAlchemy and left with no FROM clause. The hidden set is tiny, and
    the NULL tests keep an unlinked contact (the usual case) in the audience."""
    hp, hp2, hf = aliased(Player), aliased(Player), aliased(FeeMember)
    hidden_players = select(hp.id).where(hp.privacy_hidden_at.is_not(None))
    hidden_members = select(hf.id).join(hp2, hp2.id == hf.player_id).where(hp2.privacy_hidden_at.is_not(None))
    return [
        or_(CommsContact.player_id.is_(None), CommsContact.player_id.not_in(hidden_players)),
        or_(CommsContact.member_id.is_(None), CommsContact.member_id.not_in(hidden_members)),
    ]


def _num(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _avail_exists(club_id, *, available_only: bool):
    """A correlated EXISTS over future availability rows for the contact's player.
    available_only ⇒ status AVAILABLE; otherwise any future response row."""
    conds = [
        PlayerAvailability.player_id == CommsContact.player_id,
        PlayerAvailability.organisation_id == club_id,
        PlayerAvailability.avail_date >= func.current_date(),
    ]
    if available_only:
        conds.append(PlayerAvailability.status == "AVAILABLE")
    return exists().where(*conds)


def _yes(val) -> bool:
    return str(val).strip().lower() in ("yes", "true", "1", "y")


def _event_exists(event_type: str):
    """Correlated EXISTS: this contact has an email event of the given type
    (matched by contact_id or, as a fallback, by address)."""
    return exists().where(or_(
        EmailEvent.contact_id == CommsContact.id,
        func.lower(EmailEvent.email) == func.lower(CommsContact.email),
    )).where(EmailEvent.event_type == event_type)


_LAPSED_STATUSES = ("cancelled", "paused", "past_due")

# Per-club page-view / distinct-visitor counts, aggregated once and joined in —
# the same UTM/alias/path resolution as club_directory.club_visit_stats, just
# expressed as a joinable subquery instead of a standalone query.
_VISIT_STATS_SQL = (
    "SELECT v.cid AS cid, COUNT(*) AS views, COUNT(DISTINCT v.vk) AS visitors "
    f"FROM ({_RESOLVED_VISITS}) v WHERE v.cid IS NOT NULL GROUP BY v.cid"
)


def _visit_stats_subquery():
    return text(_VISIT_STATS_SQL).columns(
        column("cid", String), column("views", Integer), column("visitors", Integer)
    ).subquery()


def _compare(col, op, n):
    """One numeric comparison for a "number" rule: ``lte`` is at most, ``eq`` is equal to, and
    anything else (``gte`` or no op at all) is at least."""
    if op == "lte":
        return col <= n
    if op == "eq":
        return col == n
    return col >= n


def _trial_condition(rule: dict, trials):
    """A WHERE clause for one club-trial field, off the joined trial window.

    ``trials`` is the outer-joined per-org window (see
    club_trial_window.trial_window_subquery), so a contact whose club has no
    tracked trial reads NULL in every column here.

    The day count is ``club_trial_window.days_left_sql``, the SQL twin of the Python
    ``days_left``: calendar days in Perth while the trial runs, so a club that signed up
    today for 14 days reads 14, and "at most 7 days left" matches precisely the clubs
    whose email will print ``{{trial_days_left}}`` as 7 or fewer.

    An OPEN-ENDED trial (a trial row with no end date) is excluded from both
    numeric answers and never reads as expired — it has no countdown, and
    telling a club whose trial is still running that it has finished is the one
    thing this must not do.
    """
    field = (rule or {}).get("field")
    val = (rule or {}).get("value")
    if trials is None:
        return None

    ends = trials.c.ends_at
    open_ended = func.coalesce(trials.c.open_ended, false())
    # Non-NULL for every club the subquery emitted. ``ends_at`` cannot stand in
    # for this: it is NULL both for a club with no trial and for one whose only
    # trial has no end date, and those are opposite answers.
    has_trial = trials.c.has_trial.isnot(None)
    days = club_trial_window.days_left_sql(ends)
    # A live, dated trial: an end date that has not passed, with no open-ended
    # row alongside it to muddy the countdown.
    live = and_(has_trial, ends.isnot(None), ~open_ended, days >= 0)
    # Expired: every trial row the club holds has run out.
    gone = and_(has_trial, ends.isnot(None), ~open_ended, days < 0)

    if field == "trial_status":
        v = _vocab(val)
        if v == "in_trial":
            # Open-ended counts as in a trial; it just has no countdown.
            return and_(has_trial, or_(open_ended, days >= 0))
        if v == "expired":
            return gone
        if v == "none":
            # No trial row at all (never onboarded, or converted / removed).
            return ~has_trial
        if v == "ended_early":
            # No trial running at the club now, and at least one module's trial was cut short
            # and not given back since. Overlaps "expired" and "none"; see _module_trial_condition.
            from app.services import trial_early_end
            return and_(~func.coalesce(and_(has_trial, or_(open_ended, days >= 0)), false()),
                        trial_early_end.early_end_exists(MarketingClub.existing_org_id))
        return None

    n = _num(val)
    if n is None:
        return None
    if field == "trial_days_left":
        # "at most N" is the scenario this exists for: the trial finishes within
        # N days. "at least N" is the mirror, for holding fire on a club that has
        # only just started.
        return and_(live, _compare(days, (rule or {}).get("op"), n))
    if field == "trial_days_since_expiry":
        # Its own FLOOR, never the negation of days-left — see
        # club_trial_window.days_since for why that is off by one.
        since = club_trial_window.days_since_sql(ends)
        return and_(gone, _compare(since, (rule or {}).get("op"), n))
    return None


def _module_trial_condition(rule: dict):
    """A WHERE clause for "Module trial": where ONE billable module's trial stands at the club.

    The value is ``"<module>:<state>"``. The module is a billable key (``core``, ``select``, ``socials``,
    ``admin``, ``iq``, ``fantasy``); BetterAdmin is several entitlement keys that trial together, and it is
    running if any of them is. The state is the same three ``trial_status`` has, by the same reading
    (``club_trial_window.days_left_sql``; a trial row with no end date is running):

      in_trial   a trial row for the module whose end has not passed
      expired    a trial row for the module, and none of them still running
      none       no trial row for the module at all (never trialled it, bought it, or it was removed)

    Correlated EXISTS on the club's organisation, so it needs the MarketingClub join and nothing else. An
    unknown module or state returns None, like every other vocabulary field."""
    from app.auth.modules import BILLABLE_MODULES, STATUS_TRIAL, expand_billing_module
    from app.models.db import OrgModuleSubscription
    module, _, state = _vocab((rule or {}).get("value")).partition(":")
    if module not in BILLABLE_MODULES or state not in MODULE_TRIAL_STATES:
        return None
    keys = list(expand_billing_module(module))
    m = aliased(OrgModuleSubscription)
    mine = [m.organisation_id == MarketingClub.existing_org_id, m.module_key.in_(keys), m.status == STATUS_TRIAL]
    on_record = exists().where(*mine)
    running = exists().where(*mine, or_(m.trial_ends_at.is_(None),
                                         club_trial_window.days_left_sql(m.trial_ends_at) >= 0))
    if state == "in_trial":
        return running
    if state == "expired":
        return and_(on_record, ~running)
    if state == "ended_early":
        # Not one of the three that split every club: it overlaps "expired" (the end date was
        # moved back) and "none" (the module was removed). It is the only state that says the
        # trial was CUT SHORT, read off the record services/trial_early_end keeps.
        from app.services import trial_early_end
        return and_(~running, trial_early_end.early_end_exists(MarketingClub.existing_org_id, keys))
    return ~on_record


def _negate(rule: dict, cond):
    """Apply "is not" (op ``neq``) to a pick-one club field's condition: every club the "is" form does
    NOT match. NULL-safe, so a club the "is" form cannot answer for (no trial row, no customer org) counts
    as not matching and is therefore IN the "is not" audience. A condition that resolved to nothing (an
    unpicked or unknown value) stays nothing: it is never turned into "everyone"."""
    if cond is None or (rule or {}).get("op") != "neq" or (rule or {}).get("field") not in DIR_NEGATABLE_FIELDS:
        return cond
    return ~func.coalesce(cond, false())


def _directory_condition(rule: dict, cust, visits=None, trials=None, teaser_tokens=None):
    """A WHERE clause for one directory (outreach) field. ``cust`` is the aliased
    customer Organisation (joined via the marketing club's existing_org_id), only
    set when a customer_status rule is present. ``visits`` is the joined
    per-club page-view/visitor subquery, only set when a page_views /
    distinct_visitors rule is present. ``trials`` is the joined per-org trial
    window, only set when a trial_* rule is present. ``teaser_tokens`` is the set
    of clubs with every picture on disk, only read when a teaser_pictures rule is
    present."""
    field = (rule or {}).get("field")
    val = (rule or {}).get("value")
    op = (rule or {}).get("op")
    if field in DIR_TRIAL_FIELDS:
        return _trial_condition(rule, trials)
    if field in DIR_MODULE_TRIAL_FIELDS:
        return _module_trial_condition(rule)

    if field == "exported":
        return CommsContact.marketing_club_id.isnot(None) if _yes(val) else CommsContact.marketing_club_id.is_(None)
    if field == "emailed":
        ex = exists().where(or_(
            CommsRecipient.contact_id == CommsContact.id,
            func.lower(CommsRecipient.email) == func.lower(CommsContact.email),
        )).where(CommsRecipient.status == "sent")
        return ex if _yes(val) else ~ex
    if field == "opened":
        ex = _event_exists("open")
        return ex if _yes(val) else ~ex
    if field == "clicked":
        ex = _event_exists("click")
        return ex if _yes(val) else ~ex
    if field == "enquired":
        ex = exists().where(func.lower(ClubOnboardingRequest.email) == func.lower(CommsContact.email))
        return ex if _yes(val) else ~ex
    if field in ("is_club_admin", "is_primary_club_admin"):
        ex = _admin_person_clause(primary=(field == "is_primary_club_admin"))
        return ex if _yes(val) else ~ex

    if field == "club_state":
        return MarketingClub.state == str(val) if val else None
    if field == "association":
        return MarketingClub.association_name == str(val) if val else None
    if field == "country":
        return MarketingClub.country == str(val) if val else None
    if field == "directory_status":
        return MarketingClub.status == str(val) if val else None
    if field == "visited_page":
        return _visited_clause(val)
    if field == "is_trialing":
        keys = _as_list(val)
        return or_(*[MarketingClub.trial_modules.contains([k]) for k in keys]) if keys else None
    if field == "requested_trial":
        keys = _as_list(val)
        return or_(*[MarketingClub.requested_trial_modules.contains([k]) for k in keys]) if keys else None
    if field == "club_is":
        return _pick_clause(CommsContact.marketing_club_id, val, op, nullable=True)
    if field == "contact_is":
        return _pick_clause(CommsContact.id, val, op, nullable=False)
    if field == "deal_won":
        v = _vocab(val)
        if v == "won":
            return _won_deal_clause()
        if v == "not_won":
            # Everything else: an open deal, a lost one, or no deal at all. The
            # two states partition every directory club, so this one select
            # answers both "who bought" and "who hasn't".
            return ~_won_deal_clause()
        return None
    if field == "primary_admin":
        return _primary_admin_clause(val)
    if field == "teaser_snapshot":
        return _teaser_clause(val)
    if field == "teaser_pictures":
        return _teaser_pictures_clause(val, teaser_tokens)
    if field == "had_demo":
        states = [s for s in _as_list(val) if s in _DEMO_STATUSES]
        return MarketingClub.demo_status.in_(states) if states else None
    if field == "customer_status":
        if val == "none":
            return MarketingClub.existing_org_id.is_(None)
        if cust is None:
            return None
        if val == "trial":
            return cust.subscription_status == "trial"
        if val == "active":
            return cust.subscription_status == "active"
        if val == "lapsed":
            return cust.subscription_status.in_(_LAPSED_STATUSES)
        return None
    if field == "is_subscriber":
        # The DEFINITIVE paying-subscriber signal, distinct from customer_status
        # above. subscription_status is unreliable: it was ALSO set on clubs a
        # super admin created purely for an internal trial, so it does not prove
        # a real subscription. A live Stripe subscription
        # (organisations.stripe_subscription_id) is set only by a completed
        # checkout and cleared when the subscription is cancelled
        # (stripe_billing.handle_subscription_deleted), so its presence means the
        # club is paying for at least one module RIGHT NOW. A prospect that never
        # onboarded has no customer org, so cust is NULL via the outer join and
        # it reads as not a subscriber — which is correct.
        #
        # NOTE: a club subscribed by a manual super-admin approval with no Stripe
        # checkout behind it (an invoice arrangement) carries no
        # stripe_subscription_id, so it reads as NOT a Stripe subscriber. That is
        # the deliberate meaning of this field — "has a live Stripe subscription"
        # — and is exactly what separates a real self-serve subscriber from an
        # internal trial set-up. customer_status is the field for the broader
        # "on the books somehow" question.
        if cust is None:
            return None
        return cust.stripe_subscription_id.isnot(None) if _yes(val) else cust.stripe_subscription_id.is_(None)
    if field == "trial_kind":
        # Whether the club STARTED a trial, and by which path — a self-serve
        # registration (/trial) or a super-admin set-up. organisations.
        # onboarding_method records the origin permanently (migration 225), so
        # this catches a club that has since converted or lapsed too — "has
        # already started a trial" is a historical fact, not a current state.
        # Multi-value, so picking both kinds is "either or both" in one rule; the
        # `is none of` op excludes the clubs that started one of the picked kinds
        # (a prospect with no org, or a club onboarded some other way, is kept —
        # it did not start one of these trials).
        if cust is None:
            return None
        # Case-folded to the stored value, so a hand-made request with the wrong
        # case does not silently drop the rule and widen the audience — the
        # fail-open direction is the dangerous one for a send.
        kinds = [k for k in (str(x).strip().lower() for x in _as_list(val)) if k in _TRIAL_KINDS]
        if not kinds:
            return None
        clause = cust.onboarding_method.in_(kinds)
        if op == "not_in":
            return or_(cust.onboarding_method.is_(None), ~clause)
        return clause

    if field == "engagement_score":
        n = _num(val)
        if n is None:
            return None
        return _compare(MarketingClub.engagement_score, (rule or {}).get("op"), n)
    if field in _DIR_VISIT_FIELDS and visits is not None:
        n = _num(val)
        if n is None:
            return None
        col = func.coalesce(visits.c.views if field == "page_views" else visits.c.visitors, 0)
        return _compare(col, (rule or {}).get("op"), n)
    return None


def _person_matches_member(field, value, p) -> bool:
    """Does one directory.list_people person satisfy one member-field rule?

    Ids are matched (types / tier / squad) rather than names, so a rename never
    silently drops a rule; gender / role / honour / status read the same
    computed fields the Directory filters on."""
    if field == "mem_membership_type":
        want = set(_as_list(value))
        return any(t.get("id") in want for t in (p.get("membership_types") or []))
    if field == "mem_membership_tier":
        want = set(_as_list(value)); tier = p.get("tier")
        return bool(tier and tier.get("id") in want)
    if field == "mem_squad":
        want = set(_as_list(value)); sq = p.get("squad")
        return bool(sq and sq.get("id") in want)
    if field == "mem_gender":
        want = {v.lower() for v in _as_list(value)}
        return (p.get("gender") or "").lower() in want
    if field == "mem_club_role":
        want = {v.lower() for v in _as_list(value)}
        segs = set(p.get("segs") or [])
        return any(_CLUB_ROLE_SEG[v] in segs for v in want if v in _CLUB_ROLE_SEG)
    if field == "mem_honour":
        want = {v.lower() for v in _as_list(value)}
        return (("life_member" in want and bool(p.get("is_life_member")))
                or ("honorary" in want and bool(p.get("is_honorary"))))
    if field == "mem_is_playing":
        return bool(p.get("player_id")) == _yes(value)
    if field == "mem_player_status":
        v = _vocab(value); st = p.get("player_status")
        if v == "active":
            return st == "active"
        if v == "former":
            return st == "inactive"
    return False


def _member_condition(rule: dict, people):
    """One directory-attribute rule → a `player_id IN (…) OR member_id IN (…)`
    clause over the people list_people returned.

    Empty multi-select value drops the rule (widen), like every other multi
    field. A real value matching NOBODY narrows to nobody (`false()`), never
    widens — the fail-closed direction an email audience must take."""
    field = (rule or {}).get("field")
    value = (rule or {}).get("value")
    if field in MEMBER_MULTI_FIELDS and not _as_list(value):
        return None
    if field == "mem_is_playing" and str(value).strip() == "":
        return None
    if field == "mem_player_status" and _vocab(value) not in ("active", "former"):
        return None
    pids, mids = [], []
    for p in people:
        if not _person_matches_member(field, value, p):
            continue
        if p.get("player_id"):
            try:
                pids.append(uuid.UUID(str(p["player_id"])))
            except (ValueError, TypeError):
                pass
        if p.get("member_id"):
            try:
                mids.append(uuid.UUID(str(p["member_id"])))
            except (ValueError, TypeError):
                pass
    if not pids and not mids:
        return false()
    parts = []
    if pids:
        parts.append(CommsContact.player_id.in_(pids))
    if mids:
        parts.append(CommsContact.member_id.in_(mids))
    return or_(*parts) if len(parts) > 1 else parts[0]


def _condition(rule: dict, stats, club_id, owing_ids=None):
    field = (rule or {}).get("field")
    op = (rule or {}).get("op")
    val = (rule or {}).get("value")
    if field == "tag":
        return CommsContact.tags.contains([str(val)]) if val else None
    if field == "source":
        return CommsContact.source == str(val)
    if field == "role":
        return Player.player_role == str(val)
    if field == "gender":
        return Player.gender == str(val)
    if field == "squad_team":
        try:
            return Player.squad_team_id == uuid.UUID(str(val))
        except (ValueError, TypeError):
            return None
    if field == "owes_money":
        # owing_ids is None when the club has no season to price against, which
        # is not the same as "nobody owes" — drop the rule rather than assert an
        # empty audience.
        if owing_ids is None:
            return None
        wants_owing = _yes(val)
        clause = CommsContact.player_id.in_(owing_ids) if owing_ids else false()
        return clause if wants_owing else ~clause
    if field == "availability":
        if val == "available":
            return _avail_exists(club_id, available_only=True)
        if val == "not_set":
            return ~_avail_exists(club_id, available_only=False)
        return None
    if field in STAT_FIELDS and stats is not None:
        col = stats.c[_STAT_COLUMN[field]]
        n = _num(val)
        if n is None:
            return None
        return _compare(col, op, n)
    return None


async def _owing_player_ids(session: AsyncSession, org_id):
    """Players whose member record still owes money in the club's newest
    season. Returns None when there is no season to price against, so the rule
    can be dropped rather than resolving to nobody."""
    from app.services import fees as fees_svc

    season_id = (await session.execute(
        select(Season.id).where(Season.organisation_id == org_id)
        .order_by(Season.year.desc().nullslast(), Season.name.desc()).limit(1)
    )).scalar_one_or_none()
    if not season_id:
        return None
    return await fees_svc.owing_player_ids(session, org_id, season_id)


async def _current_year(session: AsyncSession, org_id) -> Optional[int]:
    return await session.scalar(
        select(func.max(Season.year)).where(
            Season.organisation_id == org_id, Season.year.isnot(None)))


def directory_rules_allowed(club) -> bool:
    """Only BetterCricket's own outreach org may build on the directory fields.

    They describe a PROSPECT club and its trial / pipeline state — BetterCricket's
    sales data, not a club's own — and in a club's context they answer nothing
    anyway, since every one of its contacts belongs to the single sending club.
    This is the same boundary SegmentsRoute.jsx picks the internal builder on
    (``org_is_outreach``, via /auth/me's ``is_marketing_org``), so the screen and
    the engine cannot disagree about who may ask.
    """
    return org_is_outreach(club)


async def build_query(session: AsyncSession, club, definition: dict, *, sendable_only: bool = True, service: bool = False):
    """A SELECT of the matching CommsContact rows for this club: the sendable ones by default (every send path),
    or everyone who matches when ``sendable_only`` is False (screens that show a segment)."""
    rules = [r for r in ((definition or {}).get("rules") or []) if r and r.get("field") in ALL_FIELDS]
    q = select(CommsContact).where(*_gate(club.id, sendable_only, service))

    # A directory rule reaching a club's own audience can only be a hand-made
    # request — no club-facing screen can build one. FAIL CLOSED rather than
    # dropping the rule: dropping it would WIDEN the audience to everyone, and
    # silently emailing a club's whole list is the worse direction by far. It
    # returns nothing today because the MarketingClub join is empty for a club's
    # own contacts, but that is incidental; this makes it deliberate and
    # independent of how the joins happen to be built.
    foreign = sorted({r["field"] for r in rules if r["field"] in DIRECTORY_FIELDS})
    if foreign and not directory_rules_allowed(club):
        # Logged rather than swallowed: an empty audience nobody can explain is
        # the worst way to find out this fired, and only a hand-made request (or
        # a segment saved before the two field sets were split apart) can reach
        # it at all.
        logger.warning("BetterComms: dropping segment for club %s — directory-only "
                       "rules in a club context: %s", club.id, ", ".join(foreign))
        return q.where(false())

    # The mirror boundary: the club directory-attribute fields (membership type,
    # tier, squad, role, honour, playing, status) answer nothing in the outreach
    # context — a prospect club has no members — and a segment saved in a club
    # and opened as outreach could carry one. Fail closed, the same reason
    # directory rules do in a club: widening to the whole outreach list is the
    # far worse direction.
    member = sorted({r["field"] for r in rules if r["field"] in MEMBER_FIELDS})
    if member and org_is_outreach(club):
        logger.warning("BetterComms: dropping segment for outreach org %s — club "
                       "member-attribute rules in an outreach context: %s",
                       club.id, ", ".join(member))
        return q.where(false())

    # A join is INNER for a pure-AND definition and LEFT OUTER once an OR is
    # present, and the difference is load-bearing both ways:
    #   * AND (inner) — an attribute rule narrows the audience to the contacts
    #     that HAVE the joined row, even when its own condition resolves to
    #     nothing (an empty multi-select): a directory rule narrows to
    #     directory-linked contacts, a player rule to players. That is the
    #     established, tested behaviour (see verify_primary_admin_segment).
    #   * OR (outer) — `role = batter OR tag = vip` must keep a non-player
    #     contact so the tag branch can match it; an inner Player join would
    #     delete it before the OR is evaluated. A _DIR_MC_FIELDS condition is
    #     then guarded with `MarketingClub.id IS NOT NULL` below so a NEGATION
    #     (not-won, not-onboarded, page_views <= n) does not read TRUE for a
    #     contact with no club — the outer join keeps such a contact only for
    #     the sake of a contact-level OR branch.
    has_or = any((r.get("conj") or "and") == "or" for r in rules[1:])
    join = (lambda *a: q.outerjoin(*a)) if has_or else (lambda *a: q.join(*a))

    if any(r["field"] in (PLAYER_FIELDS | STAT_FIELDS) for r in rules):
        q = join(Player, Player.id == CommsContact.player_id)

    # Directory (outreach) joins: the linked prospect club, and — for customer
    # status — the org it converted into.
    cust = None
    visits = None
    if any(r["field"] in _DIR_MC_FIELDS for r in rules):
        q = join(MarketingClub, MarketingClub.id == CommsContact.marketing_club_id)
    if any(r["field"] in _DIR_CUST_FIELDS for r in rules):
        cust = aliased(Organisation)
        q = q.outerjoin(cust, cust.id == MarketingClub.existing_org_id)
    if any(r["field"] in _DIR_VISIT_FIELDS for r in rules):
        visits = _visit_stats_subquery()
        q = q.outerjoin(visits, visits.c.cid == cast(MarketingClub.id, String))
    # The club's trial window, keyed on the org the prospect was onboarded into.
    # OUTER joined: a directory club that never became an org still has to reach
    # the WHERE, so "no tracked trial" can be answered rather than silently
    # dropping the contact.
    trials = None
    if any(r["field"] in DIR_TRIAL_FIELDS for r in rules):
        trials = club_trial_window.trial_window_subquery()
        q = q.outerjoin(trials, trials.c.org_id == MarketingClub.existing_org_id)

    # Which clubs have every teaser picture on disk, read once from the volume.
    teaser_tokens = None
    if any(r["field"] == "teaser_pictures" for r in rules):
        from app.services import club_teaser_images
        teaser_tokens = await club_teaser_images.complete_tokens()

    # Who owes, resolved once against the club's newest season.
    owing_ids = None
    if any(r["field"] == "owes_money" for r in rules):
        owing_ids = await _owing_player_ids(session, club.id)

    # The directory people, resolved ONCE (lazy import — the same posture
    # _owing_player_ids takes), reused by every member-attribute rule so a
    # multi-condition segment reads the directory a single time.
    people = None
    if any(r["field"] in MEMBER_FIELDS for r in rules):
        from app.services import directory
        people = await directory.list_people(session, club.id)

    stats = None
    if any(r["field"] in STAT_FIELDS for r in rules):
        year = await _current_year(session, club.id)
        stats = (
            select(
                PlayerSeasonStats.player_id.label("pid"),
                func.coalesce(func.sum(PlayerSeasonStats.matches), 0).label("matches"),
                func.coalesce(func.sum(PlayerSeasonStats.runs), 0).label("runs"),
                func.coalesce(func.sum(PlayerSeasonStats.wickets), 0).label("wickets"),
                func.coalesce(func.sum(PlayerSeasonStats.catches), 0).label("catches"),
                func.coalesce(func.sum(PlayerSeasonStats.fifties), 0).label("fifties"),
                func.coalesce(func.sum(PlayerSeasonStats.hundreds), 0).label("hundreds"),
                func.coalesce(func.sum(PlayerSeasonStats.five_wicket_innings), 0).label("five_wickets"),
            )
            .join(Season, Season.id == PlayerSeasonStats.season_id)
            .where(Season.organisation_id == club.id, Season.year == year)
            .group_by(PlayerSeasonStats.player_id)
            .subquery()
        )
        q = join(stats, stats.c.pid == CommsContact.player_id)

    pairs = []
    for rule in rules:
        if rule["field"] in DIRECTORY_FIELDS:
            cond = _negate(rule, _directory_condition(rule, cust, visits, trials, teaser_tokens))
            # A _DIR_MC_FIELDS condition is a fact about a PROSPECT CLUB. The
            # MarketingClub join is LEFT OUTER (so an OR branch on a contact-level
            # field — emailed, contact_is — still sees a contact with no linked
            # club), but a NEGATION condition (not-won, not-onboarded,
            # page_views <= n) would then read TRUE for a contact with no club at
            # all. Require the club to exist: a no-op under the old inner join,
            # semantics-preserving under the outer one.
            if cond is not None and rule["field"] in _DIR_MC_FIELDS:
                cond = and_(MarketingClub.id.isnot(None), cond)
        elif rule["field"] in MEMBER_FIELDS:
            cond = _member_condition(rule, people or [])
        else:
            cond = _condition(rule, stats, club.id, owing_ids)
        # Each rule joins to the PREVIOUS with its own connector; the first is
        # always AND (its stored conj, if any, is ignored). Missing = AND, so a
        # segment saved before AND/OR existed is unchanged.
        pairs.append((rule.get("conj") or "and", cond))
    combined = _combine_conditions(pairs)
    if combined is not None:
        q = q.where(combined)
    return q


def _combine_conditions(pairs):
    """Combine ``(conj, condition)`` pairs into one predicate with STANDARD
    boolean precedence — AND binds tighter than OR, exactly as SQL evaluates an
    unparenthesised ``A AND B OR C`` as ``(A AND B) OR C``. Consecutive ANDs form
    a group; an ``or`` starts a new group; the groups are then ORed. The first
    pair always opens the first group (its conj is immaterial), and a None
    condition (a rule that resolved to nothing to filter on) is skipped."""
    groups, current = [], []
    for conj, cond in pairs:
        if cond is None:
            continue
        if conj == "or" and current:
            groups.append(current)
            current = [cond]
        else:
            current.append(cond)
    if current:
        groups.append(current)
    if not groups:
        return None
    if len(groups) == 1:
        return and_(*groups[0])
    return or_(*[and_(*g) for g in groups])


def _has_active_rules(definition: dict) -> bool:
    """Whether a definition carries the RULE side at all — i.e. at least one rule
    object naming a known field.

    The value is deliberately NOT inspected here. build_query already drops a
    rule with an empty value and widens (an unfilled or empty-multi rule matches
    everyone, the documented multi-select semantics), so gating on the value
    would turn "rule present but empty" into "nobody", which is wrong — the
    frontend strips empty-value rules before sending, so a definition that still
    carries one is a direct/hand-made call that expects the widen.

    What this exists to catch is the PURE-STATIC segment: ``rules: []`` (what
    /segments/from-directory writes, and what the editor sends once its one
    seeded blank rule is filtered out). That must resolve to its hand-picked set
    alone, never to build_query's no-rule "everyone sendable" path."""
    for r in ((definition or {}).get("rules") or []):
        if r and r.get("field") in ALL_FIELDS:
            return True
    return False


def _ref_segment_ids(definition: dict, key: str) -> list:
    """The segment ids under ``definition[key]`` (``include_segments`` or
    ``exclude_segments``) — OTHER saved segments whose audience is unioned into or
    subtracted from this one. Junk / non-uuid values are dropped, so a definition
    from a browser or a hand-made request can never raise here."""
    out = []
    for raw in (definition or {}).get(key) or []:
        try:
            out.append(uuid.UUID(str(raw)))
        except (ValueError, TypeError, AttributeError):
            continue
    return out


def _include_segment_ids(definition: dict) -> list:
    return _ref_segment_ids(definition, "include_segments")


def _exclude_segment_ids(definition: dict) -> list:
    return _ref_segment_ids(definition, "exclude_segments")


async def _segment_member_ids(session: AsyncSession, segment_id) -> list:
    return list((await session.execute(
        select(CommsSegmentMember.contact_id).where(CommsSegmentMember.segment_id == segment_id)
    )).scalars().all())


async def _resolve_segment_union(session: AsyncSession, club, ids, seen, sendable_only: bool = True, service: bool = False) -> list[CommsContact]:
    """The union of the audiences of the given segments, as contact ROWS, resolved
    RECURSIVELY (each referenced segment carries its own rules, static set AND its
    own include/exclude refs) with a cycle guard: an id already being resolved in
    this chain contributes nothing rather than looping. A missing id, or one
    belonging to another club, is skipped — a reference that no longer resolves
    simply adds / subtracts nobody. Returns rows (not just ids) so an INCLUDE can
    union real contacts into the audience while an EXCLUDE reads their ids."""
    by_email: dict = {}
    for sid in ids:
        if sid in seen:
            continue
        seg = await session.get(CommsSegment, sid)
        if seg is None or seg.organisation_id != club.id:
            continue
        static = await _segment_member_ids(session, seg.id)
        rows = await resolve_contacts(session, club, seg.definition or {},
                                      static_ids=static, _seen=seen | {sid}, sendable_only=sendable_only, service=service)
        for c in rows:
            by_email.setdefault(c.email, c)
    return list(by_email.values())


async def resolve_contacts(session: AsyncSession, club, definition: dict,
                           *, static_ids=None, _seen=frozenset(), sendable_only: bool = True, service: bool = False) -> list[CommsContact]:
    """The audience: the UNION of the rule matches, the frozen hand-picked (static)
    set AND the audiences of any INCLUDED segments, MINUS the audiences of any
    EXCLUDED segments.

    Every source passes sendable_where by default, so a suppressed contact can never leak. A screen that SHOWS
    a segment passes ``sendable_only=False`` to see everyone who matches, flagged unsubscribed or not; nothing
    that sends ever does.
    Exclusion wins over inclusion — a contact in both an included and an excluded
    segment is removed — because exclusions are applied last. A pure-static segment
    resolves to its static set alone; a definition with no rules, no static set and
    no included segments resolves to everyone sendable (the legacy widen) — so a
    segment with only a couple of exclusions is "everyone MINUS those", which is
    exactly the difference the exclusions are for. A definition whose only source is
    included segments resolves to their union, NOT everyone."""
    incl = [i for i in _include_segment_ids(definition) if i not in _seen]
    excl = [e for e in _exclude_segment_ids(definition) if e not in _seen]

    # Run the rule side when there ARE rules, OR when there is no OTHER audience
    # source at all — a definition with no rules, no members and no included
    # segments is a pure-RULE segment whose empty rule list means "everyone
    # sendable" (the legacy contract). A static set OR an included segment is such
    # a source, so a from-directory / hand-picked / include-only segment resolves
    # to those alone rather than to everyone ∪ them.
    by_email: dict = {}
    if _has_active_rules(definition) or not (static_ids or incl):
        q = await build_query(session, club, definition, sendable_only=sendable_only, service=service)
        for c in (await session.execute(q.order_by(CommsContact.email))).scalars().all():
            by_email.setdefault(c.email, c)
    if static_ids:
        sq = (select(CommsContact)
              .where(*_gate(club.id, sendable_only, service), CommsContact.id.in_(list(static_ids)))
              .order_by(CommsContact.email))
        for c in (await session.execute(sq)).scalars().all():
            by_email.setdefault(c.email, c)

    if incl:
        for c in await _resolve_segment_union(session, club, incl, _seen, sendable_only, service):
            by_email.setdefault(c.email, c)

    if excl and by_email:
        excluded = {c.id for c in await _resolve_segment_union(session, club, excl, _seen, sendable_only, service)}
        if excluded:
            by_email = {e: c for e, c in by_email.items() if c.id not in excluded}
    return sorted(by_email.values(), key=lambda c: (c.email or ""))


async def count(session: AsyncSession, club, definition: dict, *, static_ids=None,
                _seen=frozenset(), sendable_only: bool = True, service: bool = False) -> int:
    """The size of the audience, counted distinctly. Contacts are unique per
    (org, email), so a distinct id count is the contact count.

    Include / exclude references are resolved in Python (a recursive union, then a
    set subtraction), so a definition that carries either is counted through
    resolve_contacts; the common no-reference case keeps the fast SQL union path."""
    if _include_segment_ids(definition) or _exclude_segment_ids(definition):
        return len(await resolve_contacts(session, club, definition,
                                          static_ids=static_ids, _seen=_seen, sendable_only=sendable_only, service=service))
    subs = []
    if _has_active_rules(definition) or not static_ids:
        q = await build_query(session, club, definition, sendable_only=sendable_only, service=service)
        subs.append(select(q.subquery().c.id))
    if static_ids:
        subs.append(select(CommsContact.id)
                    .where(*_gate(club.id, sendable_only, service),
                           CommsContact.id.in_(list(static_ids))))
    if not subs:
        return 0
    unioned = subs[0] if len(subs) == 1 else subs[0].union(*subs[1:])
    n = await session.scalar(select(func.count()).select_from(unioned.subquery()))
    return int(n or 0)


async def sendable_universe(session: AsyncSession, club) -> int:
    """How many sendable contacts the club has in total — the denominator behind
    the "not in this segment" tile, which shows universe − (in the segment). Uses
    the same sendable_where gate as every audience, so the two numbers are drawn
    from one population and always add up."""
    q = select(func.count()).select_from(
        select(CommsContact.id).where(*sendable_where(club.id)).subquery())
    return int(await session.scalar(q) or 0)
