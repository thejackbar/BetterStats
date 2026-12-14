-- Did the two Hamilton Veterans hand edits in Manual Games go in? Reads only. Nothing here writes.
--
-- Warrandyte, 27 Oct 2019: the opposition innings should read 180 runs, 2 wickets, 32 overs
--   (the total had been typed into the wickets box).
-- Vic Country, 13 Dec 2020: the opposition innings should read 167 runs, 4 wickets, 40 overs.
--
--   cd /srv/docker && COMPOSE_PROJECT_NAME=bltbox_docker_app \
--     docker compose exec -T betterstats-db \
--     psql -q -U cricket -d betterstats -v club="'%Hamilton Veterans%'" \
--     -f - < /srv/docker/betterstats/ops/diagnostics/check_hamilton_hand_edits.sql
--
-- STATUS is OK when all three figures match, STILL WRONG when the game is found but a figure differs,
-- and NO GAME FOUND when no typed game of the club fits the date and team. The last columns show what
-- the bowling lines add up to against the innings, because once a total is stored the audit
-- (app.scripts.audit_manual_game_totals) checks the bowlers against it for the first time.

\set ON_ERROR_STOP on
SET jit = off;

WITH want(played, team, runs, wkts, overs) AS (
  VALUES (DATE '2019-10-27', '%Warrandyte%', 180, 2, 32::numeric),
         (DATE '2020-12-13', '%Vic Country%', 167, 4, 40::numeric)
), club AS (
  SELECT id FROM organisations WHERE name ILIKE :club
)
SELECT w.played AS date,
       COALESCE(g.home_team, '?') || ' v ' || COALESCE(g.away_team, g.opposition, '?') AS match,
       w.runs || '/' || w.wkts || ' in ' || w.overs AS should_be,
       COALESCE(i.total_runs::text, 'blank') || '/' || COALESCE(i.total_wickets::text, 'blank')
         || ' in ' || COALESCE(i.overs::text, 'blank') AS is_now,
       CASE WHEN g.id IS NULL OR i.manual_game_id IS NULL THEN 'NO GAME FOUND'
            WHEN i.total_runs = w.runs AND i.total_wickets = w.wkts AND i.overs = w.overs THEN 'OK'
            ELSE 'STILL WRONG' END AS status,
       CASE WHEN b.balls IS NULL THEN 'no bowling lines'
            ELSE (b.balls / 6) || CASE WHEN b.balls % 6 > 0 THEN '.' || (b.balls % 6) ELSE '' END || ' overs, '
                 || b.runs || ' runs + ' || (COALESCE(i.byes, 0) + COALESCE(i.leg_byes, 0)) || ' byes and leg byes'
       END AS bowlers_add_to
  FROM want w
  LEFT JOIN manual_games g
         ON g.organisation_id IN (SELECT id FROM club)
        AND g.played_at::date = w.played
        AND (g.away_team ILIKE w.team OR g.opposition ILIKE w.team OR g.home_team ILIKE w.team)
  LEFT JOIN manual_innings i
         ON i.manual_game_id = g.id AND i.batting_side = 'opposition'
  LEFT JOIN LATERAL (
        SELECT SUM(FLOOR(s.overs) * 6 + ROUND((s.overs - FLOOR(s.overs)) * 10))::int AS balls,
               SUM(s.runs)::int AS runs
          FROM manual_bowling_spells s
         WHERE s.manual_game_id = g.id AND s.innings_number = i.innings_number) b ON TRUE
 ORDER BY w.played;
