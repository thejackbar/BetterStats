-- BetterCricket Wrapped: read-only stats. Nothing here writes.
-- Run on the server from /srv/docker:
--   export COMPOSE_PROJECT_NAME=bltbox_docker_app
--   docker compose exec -T betterstats-db psql -U cricket -d betterstats -P pager=off < wrapped-stats.sql
-- (swap -U / -d for the real user and database name if they differ)
-- Each query stands alone, so one failure does not stop the rest.
-- No transaction on purpose: a failed query inside one would abort every query after it.
-- The only object created is a TEMP view, which disappears when psql exits.

-- "Registered" = not archived and not a lapsed trial (running trial, paying, Stripe, or hand-arranged).
CREATE TEMP VIEW wr_clubs AS
SELECT o.id FROM organisations o
WHERE o.archived_at IS NULL
  AND NOT (o.stripe_subscription_id IS NULL
    AND EXISTS (SELECT 1 FROM org_module_subscriptions s WHERE s.organisation_id = o.id
                AND s.status = 'trial' AND s.trial_ends_at IS NOT NULL AND s.trial_ends_at < now())
    AND NOT EXISTS (SELECT 1 FROM org_module_subscriptions s WHERE s.organisation_id = o.id
                AND (s.status IN ('active','past_due')
                     OR (s.status = 'trial' AND (s.trial_ends_at IS NULL OR s.trial_ends_at >= now())))));

\echo '== clubs'
SELECT (SELECT count(*) FROM wr_clubs) AS registered_clubs,
       (SELECT count(*) FROM players p JOIN wr_clubs c ON c.id = p.organisation_id) AS players_on_registered_clubs;

\echo '== trials (clubs that started a free trial)'
SELECT count(DISTINCT organisation_id) FILTER (WHERE trial_started_at >= '2026-01-01') AS trial_clubs_2026,
       count(DISTINCT organisation_id) AS trial_clubs_all_time
FROM org_module_subscriptions WHERE trial_started_at IS NOT NULL;

\echo '== self-serve trial registrations (completed sign-ups)'
SELECT count(*) FILTER (WHERE created_at >= '2026-01-01') AS signups_2026, count(*) AS signups_all_time
FROM self_serve_idempotency_keys WHERE status = 'completed';

\echo '== page views'
SELECT count(*) FILTER (WHERE created_at >= '2026-01-01') AS page_views_2026,
       count(*) AS page_views_all_time,
       count(DISTINCT visitor_id) FILTER (WHERE created_at >= '2026-01-01') AS visitors_2026
FROM usage_events WHERE event_type = 'page_view';

\echo '== matches, runs, wickets on registered clubs (synced + hand-typed)'
-- A shared fixture is one games row, and both clubs may hold a copy of the same
-- player's line, so lines are de-duplicated on (game, CA player id, innings).
WITH bat AS (
  SELECT DISTINCT ON (b.game_id, COALESCE(p.grassroots_id, p.id::text), b.innings_number)
         b.game_id, g.played_at, b.runs
  FROM batting_innings b JOIN players p ON p.id = b.player_id
  JOIN wr_clubs c ON c.id = p.organisation_id JOIN games g ON g.id = b.game_id
), bowl AS (
  SELECT DISTINCT ON (s.game_id, COALESCE(p.grassroots_id, p.id::text), s.innings_number)
         s.game_id, g.played_at, s.wickets
  FROM bowling_spells s JOIN players p ON p.id = s.player_id
  JOIN wr_clubs c ON c.id = p.organisation_id JOIN games g ON g.id = s.game_id
), mg AS (
  SELECT m.id, m.played_at FROM manual_games m JOIN wr_clubs c ON c.id = m.organisation_id
), games_all AS (
  SELECT game_id AS id, played_at FROM bat UNION SELECT game_id, played_at FROM bowl
  UNION SELECT id, played_at FROM mg
)
SELECT
  (SELECT count(*) FROM games_all WHERE played_at >= '2026-01-01') AS matches_2026,
  (SELECT count(*) FROM games_all) AS matches_all_time,
  (SELECT COALESCE(sum(runs),0) FROM bat WHERE played_at >= '2026-01-01')
   + (SELECT COALESCE(sum(mb.runs),0) FROM manual_batting_innings mb JOIN mg ON mg.id = mb.manual_game_id WHERE mg.played_at >= '2026-01-01') AS runs_2026,
  (SELECT COALESCE(sum(runs),0) FROM bat)
   + (SELECT COALESCE(sum(mb.runs),0) FROM manual_batting_innings mb JOIN mg ON mg.id = mb.manual_game_id) AS runs_all_time,
  (SELECT COALESCE(sum(wickets),0) FROM bowl WHERE played_at >= '2026-01-01')
   + (SELECT COALESCE(sum(ms.wickets),0) FROM manual_bowling_spells ms JOIN mg ON mg.id = ms.manual_game_id WHERE mg.played_at >= '2026-01-01') AS wickets_2026,
  (SELECT COALESCE(sum(wickets),0) FROM bowl)
   + (SELECT COALESCE(sum(ms.wickets),0) FROM manual_bowling_spells ms JOIN mg ON mg.id = ms.manual_game_id) AS wickets_all_time;

\echo '== feature shout-outs (2026 and all time)'
SELECT count(*) FILTER (WHERE sent_at >= '2026-01-01') AS emails_sent_2026, count(*) AS emails_sent_all_time
FROM comms_recipients WHERE status = 'sent';
SELECT count(*) FILTER (WHERE created_at >= '2026-01-01') AS fee_payments_2026, count(*) AS fee_payments_all_time,
       COALESCE(sum(amount) FILTER (WHERE created_at >= '2026-01-01'),0) AS fee_dollars_2026
FROM fee_payments;
SELECT count(*) FILTER (WHERE created_at >= '2026-01-01') AS vote_ballots_2026, count(*) AS vote_ballots_all_time FROM vote_ballots;
SELECT count(*) FILTER (WHERE created_at >= '2026-01-01') AS availability_replies_2026 FROM player_availability;
SELECT count(*) AS merch_products FROM merch_products;
SELECT count(*) FILTER (WHERE created_at >= '2026-01-01') AS merch_stock_moves_2026 FROM merch_movements;
SELECT count(*) FILTER (WHERE created_at >= '2026-01-01') AS socials_page_views_2026
FROM usage_events WHERE event_type = 'page_view' AND path ~* '(social|posts)';


