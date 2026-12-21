-- trial_restart_entry_check.sql
--
-- Does a club whose trial was RESTARTED meet a campaign's entry criteria? Written for "Wonga Park Cricket Club" and the
-- "Trial Nurturing" campaign, whose entry segment is "Started a Trial from 11.12.2026":
--   "Started a trial" is any of Self-serve trial, Super-admin trial    (organisations.onboarding_method)
--   "Days left in trial" equals 14                                     (calendar days in Perth, see query 2)
-- If a campaign's segment has other rules, they are not covered here.
--
-- READ ONLY. Every statement is a SELECT, and the session is set read only, so a write would fail.
--
--   ops/diagnostics/trial_restart_entry_check.sh                                  (the defaults below)
--   ops/diagnostics/trial_restart_entry_check.sh some-club-slug "Campaign name"
-- or by hand, from /srv/docker with COMPOSE_PROJECT_NAME=bltbox_docker_app:
--   docker compose exec -T betterstats-db psql -U cricket -d betterstats -X -v ON_ERROR_STOP=1 \
--     -v club_slug=wonga-park-cricket-club -v campaign_name='Trial Nurturing' < trial_restart_entry_check.sql
--
-- club_slug is the last part of the club's public address (https://betterat.cricket/<club_slug>).
-- campaign_name is matched as a contains, ignoring case.

SET default_transaction_read_only = on;
\if :{?club_slug}
\else
  \set club_slug wonga-park-cricket-club
\endif
\if :{?campaign_name}
\else
  \set campaign_name 'Trial Nurturing'
\endif


\echo
\echo === 1. The club, its directory row(s) and EVERY trial row it holds ===
-- Look for: a trial row with a blank trial_ends_at (an "open-ended" trial). The segment gives such a
-- club NO day count, so "Days left equals 14" cannot match it, even if its Core trial was just restarted.
SELECT o.name AS club, o.slug, o.onboarding_method, o.is_active, o.archived_at, o.subscription_status,
       o.stripe_subscription_id IS NOT NULL AS has_stripe_subscription,
       mc.id AS directory_club_id, mc.name AS directory_name,
       s.module_key, s.status AS module_status, s.trial_started_at, s.trial_ends_at,
       s.trial_ends_at IS NULL AND s.status = 'trial' AS open_ended_trial_row,
       s.billing_source
FROM organisations o
LEFT JOIN marketing_clubs mc ON mc.existing_org_id = o.id
LEFT JOIN org_module_subscriptions s ON s.organisation_id = o.id
WHERE o.slug = :'club_slug'
ORDER BY s.module_key;


\echo
\echo === 2. The two entry rules, worked out exactly as the campaign works them out ===
-- trial_window = the club's trial rows, latest end date (MAX), and whether ANY of them has no end date.
-- days_left    = whole calendar days between today and that end date in Perth while the trial runs.
-- on_day_it_equalled_14 = the one Perth date on which "equals 14" was true (the end date minus 14 days).
--   The segment only matches on that single day. The next day the same club reads 13 and drops out.
WITH club AS (
  SELECT o.* FROM organisations o WHERE o.slug = :'club_slug'
), win AS (
  SELECT s.organisation_id,
         MAX(s.trial_ends_at)                    AS ends_at,
         BOOL_OR(s.trial_ends_at IS NULL)        AS open_ended,
         COUNT(*)                                AS trial_rows
  FROM org_module_subscriptions s
  WHERE s.status = 'trial' AND s.organisation_id IN (SELECT id FROM club)
  GROUP BY s.organisation_id
)
SELECT c.name AS club,
       c.onboarding_method,
       c.onboarding_method IN ('self_serve_trial', 'super_admin_trial')           AS rule_started_a_trial_ok,
       w.trial_rows, w.ends_at, w.open_ended,
       CASE WHEN w.ends_at IS NULL THEN NULL
            WHEN w.ends_at >= now()
              THEN (w.ends_at AT TIME ZONE 'Australia/Perth')::date - (now() AT TIME ZONE 'Australia/Perth')::date
            ELSE floor(extract(epoch FROM (w.ends_at - now())) / 86400)::int
       END                                                                         AS days_left_today,
       (w.ends_at AT TIME ZONE 'Australia/Perth')::date - 14                        AS on_day_it_equalled_14,
       (now() AT TIME ZONE 'Australia/Perth')::date                                 AS today_perth,
       (w.ends_at IS NOT NULL AND NOT COALESCE(w.open_ended, false) AND w.ends_at >= now()
         AND (w.ends_at AT TIME ZONE 'Australia/Perth')::date - (now() AT TIME ZONE 'Australia/Perth')::date = 14)
                                                                                    AS rule_days_left_equals_14_ok_today,
       CASE WHEN w.ends_at IS NULL           THEN 'no trial row at all'
            WHEN COALESCE(w.open_ended, false) THEN 'BLOCKED: an open-ended trial row means no day count'
            WHEN w.ends_at < now()           THEN 'trial has expired'
            ELSE 'ok' END                                                           AS why
FROM club c LEFT JOIN win w ON w.organisation_id = c.id;


\echo
\echo === 3. The contacts of this club in the BetterCricket outreach list, and whether each can be emailed ===
-- The segment is built from contacts, so the club only counts if it has a contact that is linked to its
-- directory row AND passes the send gate (subscribed, not bounced, not a complaint, not excluded, not on
-- the global suppression list, not hidden at the person's own request).
SELECT mc.name AS directory_club, c.email, c.name, c.role, c.source,
       c.marketing_club_id IS NOT NULL                          AS linked_to_club,
       c.subscribed, c.unsubscribed_at, c.unsubscribe_reason,
       c.bounced, c.complained, c.excluded,
       EXISTS (SELECT 1 FROM email_suppressions x WHERE lower(x.email) = lower(c.email)) AS on_suppression_list,
       EXISTS (SELECT 1 FROM players p WHERE p.id = c.player_id AND p.privacy_hidden_at IS NOT NULL) AS hidden_person,
       (c.subscribed AND NOT c.bounced AND NOT c.complained AND NOT c.excluded
        AND NOT EXISTS (SELECT 1 FROM email_suppressions x WHERE lower(x.email) = lower(c.email))
        AND NOT EXISTS (SELECT 1 FROM players p WHERE p.id = c.player_id AND p.privacy_hidden_at IS NOT NULL)) AS can_be_emailed
FROM organisations o
JOIN marketing_clubs mc ON mc.existing_org_id = o.id
JOIN comms_contacts c   ON c.marketing_club_id = mc.id
JOIN organisations outreach ON outreach.id = c.organisation_id AND outreach.is_marketing_outreach
WHERE o.slug = :'club_slug'
ORDER BY can_be_emailed DESC, c.email;
-- No rows at all means no outreach contact is linked to this club, so it can never be a unit in a segment.


\echo
\echo === 4. What the campaign itself has done with the club ===
-- enrolled     : a row here means the club is (or was) in the campaign. A club joins a campaign once.
-- left_alone   : a "baseline" row means it already qualified when the campaign was activated with
--                "only new clubs", so it is not enrolled while it keeps qualifying.
SELECT q.name AS campaign, q.status AS campaign_status, q.activated_at, q.goal_kind, q.send_time, q.timezone,
       e.status AS enrolment_status, e.enrolled_at, e.next_step, e.next_due_at, e.end_reason,
       (b.unit_key IS NOT NULL) AS left_alone_at_activation, b.created_at AS baseline_since
FROM comms_sequences q
CROSS JOIN (SELECT mc.id FROM organisations o JOIN marketing_clubs mc ON mc.existing_org_id = o.id
            WHERE o.slug = :'club_slug') club
LEFT JOIN comms_sequence_enrolments e ON e.sequence_id = q.id AND e.unit_key = 'club:' || club.id AND e.cycle = ''
LEFT JOIN comms_sequence_baseline  b ON b.sequence_id = q.id AND b.unit_key = 'club:' || club.id
WHERE q.name ILIKE '%' || :'campaign_name' || '%'
ORDER BY q.created_at;


\echo
\echo === 5. When the second registration happened, and whether the campaign could have seen it that day ===
-- "Registered 2 times" comes from these rows. The campaign looks for new qualifiers about every 30 minutes,
-- but "Days left equals 14" is only true on the registration day itself, in Perth.
SELECT k.created_at AS registered_at,
       (k.created_at AT TIME ZONE 'Australia/Perth')::date AS registered_day_perth,
       k.status
FROM self_serve_idempotency_keys k
JOIN organisations o ON o.id = k.org_id
WHERE o.slug = :'club_slug' AND k.status = 'completed'
ORDER BY k.created_at;
