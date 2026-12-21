"""Automated emails to a club that is on a trial are STOPPED, except the ones inside BetterAdmin Campaigns.

Asked for: a club admin who signed up for a trial received the daily notification digest ("Here is what has come up
at the club", a long list of milestones), and the same club can receive the trial lifecycle emails. Nothing automated
should reach a trial club unless it is a BetterAdmin Campaign, which is where BetterCricket now talks to trial clubs
on purpose, with the segment, template and timing chosen by a person.

What is stopped, and where (the full wording of each is in docs/dev-notes/trial-emails-stopped.md):

* the six trial lifecycle emails (``services/trial_lifecycle``): stopped outright, for every club. Not a setting: the
  daily job is not scheduled and the scan refuses to run (``LIFECYCLE_EMAILS_STOPPED``).
* the club notification digest and the "What's new in BetterCricket" note (``services/notification_scan``): not emailed
  to a TRIAL CLUB. The bell inside the app carries on, so nothing is lost, and a club that subscribes is emailed as
  normal from that day. Notifications queued for email before this change are marked skipped, never left pending,
  so the first digest after a club subscribes is not a flood of old news.

A trial club is one that has been on a trial and holds no paid subscription: any module row with ``trial_started_at`` set
or status ``trial``, and no module row that is ``active`` or ``past_due``. A club that never trialled, and a club that
converted, is not one.

Never loosen this by adding an exception inside a sender. Add a Campaign instead.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

#: The six trial lifecycle emails are off for good. A constant rather than a platform setting, on purpose: the old
#: setting (``trial_nudges_enabled``) could be switched back on by accident from the Clubs screen.
LIFECYCLE_EMAILS_STOPPED = True

#: What a stopped notification delivery is marked, so "why did the club never get it" is answerable from the row.
SKIPPED_REASON = "Not emailed: the club is on a trial. It stays in the app."

#: Every automated email that is stopped, for the readout and the tests. (key, who receives it, subject, source)
STOPPED_EMAILS: tuple[tuple[str, str, str, str], ...] = (
    ("notification_digest", "Every admin and delegate of a trial club who has email on",
     "{club}: {n} things to know  (or  {club}: {the one notification}  when there is only one)",
     "services/notification_scan.dispatch_emails"),
    ("trial_started", "The club's primary admin", "Your {module} trial is live", "services/trial_lifecycle"),
    ("trial_ending_soon", "The club's primary admin", "{module} trial ends {d Month}", "services/trial_lifecycle"),
    ("trial_ended", "The club's primary admin", "{module} trial has ended", "services/trial_lifecycle"),
    ("trial_converted", "The club's primary admin", "Welcome aboard, {module} is now live", "services/trial_lifecycle"),
    ("no_historical_data", "The club's primary admin", "Got older stats for {club}?", "services/trial_lifecycle"),
    ("module_unopened", "The club's primary admin", "Haven't tried {module} yet?", "services/trial_lifecycle"),
)

_IS_TRIAL_CLUB_SQL = text("""
    SELECT
      EXISTS (SELECT 1 FROM org_module_subscriptions s
               WHERE s.organisation_id = :org AND (s.status = 'trial' OR s.trial_started_at IS NOT NULL))
      AND NOT EXISTS (SELECT 1 FROM org_module_subscriptions s
               WHERE s.organisation_id = :org AND s.status IN ('active', 'past_due'))
""")


async def is_trial_club(session: AsyncSession, org_id) -> bool:
    """True for a club that has been on a trial and has not subscribed (see the module docstring)."""
    return bool((await session.execute(_IS_TRIAL_CLUB_SQL, {"org": str(org_id)})).scalar())
