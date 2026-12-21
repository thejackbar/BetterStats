"""The one copy of the two-source DDL, run by alembic and the lifespan.

A club that syncs from Cricket Australia and also imports its CricketStatz
history holds many of the same matches twice, and every career total, average
and record board counted them twice (reported live: a batter reading 14,966
runs where CricketStatz has 10,444, and a career of 527 matches).

**THE TWO SOURCES COMPLEMENT EACH OTHER. IT IS AN AND, NEVER AN OR.** Each
holds matches the other does not — measured across five of one club's seasons,
Cricket Australia had 401 and CricketStatz 473, each with matches missing from
the other. So the rule is a UNION with the duplicates removed, decided **per
MATCH**, not a winner chosen per season:

* a CricketStatz match paired to a synced game is counted once, from whichever
  side actually holds the scorecard,
* a match only one source has is counted, from that source,
* nothing is deleted, the sync keeps running, and unpairing a match brings its
  imported copy straight back.

`manual_games.superseded_by_game_id` is the pair and
`manual_games.pair_prefers_import` says which half of it counts, both written
by `services/match_pairing.py` and applied **on read**, the way migration 060's
org scoping and 266's washout correction are. `pair_prefers_import` is FALSE
almost always — Cricket Australia is the live source and keeps its copy
current — and TRUE only where the synced game carries no scorecard of ours and
the imported one does, which is the "if PlayHQ is incomplete, use CricketStatz
to complete" case.

**THE EARLIER DESIGN CHOSE A WINNER PER SEASON AND THAT LOST MATCHES.**
`seasons.stats_source` hid one whole source for a season the two shared, so a
season where Cricket Australia held five matches CricketStatz lacked lost all
five. The column is left in place and **nothing reads it now** — the call
migration 267 made for `vote_settings` — because a second rule about which
source counts could only ever drift from the pairing.

**EVERY DEFINITION IS TAKEN FROM THE MIGRATION THAT LAST DEFINED IT, and that
is not a detail.** `CREATE OR REPLACE VIEW` cannot drop a column, so re-issuing
an OLDER definition of a view aborts — an early cut took `v_effective_games`
from 169, which predates the `status` column 266 added, and the migration
failed on every boot and took the API down with it. When changing a view here,
start from the newest definition and diff it.
"""
from __future__ import annotations

from app.services.game_exclusion_ddl import STATEMENTS as _GX_STATEMENTS  # noqa: E402

_GX_TABLE = _GX_STATEMENTS[0]

# A WHOLE MATCH a club left out of its players' figures (migration 401, services/stat_exclusions.py):
# a friendly or pre-season cup Cricket Australia lists like any other fixture. The views below read
# the table, so it is created here first, as `game_exclusions` is above.
from app.services.stat_exclusion_ddl import (  # noqa: E402
    STATEMENTS as _SX_STATEMENTS, kept_sql as _sx_kept, kept_for_org_sql as _sx_kept_org,
)
# A SUBSTITUTE FIELDER the club marked as not having played (services/game_exclusions.py): their
# catch, stumping or run out in that game is a sub's ("c sub") and is not theirs, so the row leaves
# the fielding view, and with it the game from every count that reads a fielding line as played.
# A club that counts substitute fielder games (organisations.count_sub_fielder_games) keeps the row:
# `in_force_sql` is the one copy of that rule.
from app.services.game_exclusion_ddl import (  # noqa: E402
    ORG_COLUMN as _GX_ORG_COLUMN, in_force_sql as _gx_in_force, sub_only_sql as _gx_sub_only,
    takes_fielding_sql as _gx_takes_fielding,
)

_NOT_A_SUB = ("NOT EXISTS (SELECT 1 FROM game_exclusions _gx "
              "WHERE _gx.game_id = {t}.game_id AND _gx.player_id = {t}.player_id AND "
              + _gx_in_force("_gx").replace("{", "{{").replace("}", "}}") + ")")
# The fielding VIEW keeps a substitute fielder's line (the catch is theirs) and flags it `sub_only`, so
# readers that count a fielding line as a game played can leave it out (game_exclusion_ddl.fielded_game_sql).
# Any other mark still takes the line off. `_NOT_A_SUB` above stays the test for "did they play" probes.
_KEEPS_FIELDING = ("NOT EXISTS (SELECT 1 FROM game_exclusions _gx "
                   "WHERE _gx.game_id = t.game_id AND _gx.player_id = t.player_id AND "
                   + _gx_takes_fielding("_gx") + ")")
_SUB_ONLY_COL = {"synced": ", " + _gx_sub_only("t") + " AS sub_only", "manual": ", FALSE AS sub_only"}

STATEMENTS: tuple[str, ...] = (
    # A RESERVE: named on the team sheet and only that, a 12th man or substitute fielder who
    # did not play. Judged from the shape of CA's scorecard (services/reserve_players.py) by
    # the sync when it writes the appearance, and by scripts/backfill_reserve_flags.py for
    # games already stored. NULL means "not judged", which every reader treats as a player who
    # played, so nothing changes for a row until it has been read. `sheet_slot` is the 1-based
    # place on the sheet, kept so the call can be audited. These come FIRST: the views below
    # read `is_reserve`, and the lifespan runs this whole list in order.
    "ALTER TABLE game_appearances ADD COLUMN IF NOT EXISTS is_reserve BOOLEAN",
    "ALTER TABLE game_appearances ADD COLUMN IF NOT EXISTS sheet_slot INTEGER",
    "CREATE INDEX IF NOT EXISTS ix_game_appearances_reserve "
    "ON game_appearances (player_id) WHERE is_reserve IS TRUE",
    # A club's mark that a named player did not play a synced game (migration 391,
    # services/game_exclusion_ddl). Created here as well because the fielding view below reads
    # it, and migrations 287 to 389 replay this list before 391 exists. Same statement, so the
    # two cannot drift; idempotent.
    _GX_TABLE,
    _GX_ORG_COLUMN,
    # Migration 401's table and its two indexes, for the same reason (services/stat_exclusion_ddl).
    *_SX_STATEMENTS,
    # Left in place and read by nothing since the per-match pairing replaced
    # it; kept so a club's own earlier choice is not silently destroyed.
    "ALTER TABLE seasons ADD COLUMN IF NOT EXISTS stats_source TEXT",
    # THE PAIR. A CricketStatz match that is the same match as a synced game.
    # ON DELETE SET NULL: removing a synced game unpairs its imported twin and
    # brings it back into the count rather than taking the match with it.
    "ALTER TABLE manual_games ADD COLUMN IF NOT EXISTS "
    "superseded_by_game_id UUID",
    "ALTER TABLE manual_games ADD COLUMN IF NOT EXISTS "
    "pair_prefers_import BOOLEAN NOT NULL DEFAULT FALSE",
    # A HUMAN DELIBERATELY SET THIS PAIR, via an overwrite import that replaced
    # an incorrect Cricket Australia match with the club's own correct record.
    # `match_pairing.reconcile_org` leaves a locked row and its synced game
    # alone — the automatic matcher must never flip a person's decision back to
    # preferring the synced copy, which is the whole point of the lock. Set
    # together with superseded_by_game_id + pair_prefers_import = TRUE.
    "ALTER TABLE manual_games ADD COLUMN IF NOT EXISTS "
    "pairing_locked BOOLEAN NOT NULL DEFAULT FALSE",
    # A SEASON THE CLUB HAS RE-SOURCED FROM ITS OWN IMPORT, because Cricket
    # Australia's records for it are wrong. Set by an overwrite import told the
    # file holds the WHOLE season. Where TRUE, v_effective_player_season_stats
    # counts the import's own matches and steps CA's season summary aside, so
    # the profile and leaderboard TOTALS match the corrected scorecards rather
    # than PlayHQ's figure. Distinct from the retired `stats_source`: that was
    # set automatically per season and hid the losing source's unique matches;
    # this is human-set and only for a season the club has stated is complete.
    "ALTER TABLE seasons ADD COLUMN IF NOT EXISTS "
    "import_authoritative BOOLEAN NOT NULL DEFAULT FALSE",
    "CREATE INDEX IF NOT EXISTS ix_seasons_import_authoritative "
    "ON seasons (id) WHERE import_authoritative",
    """DO $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_constraint
                        WHERE conname = 'fk_manual_games_superseded_by_game') THEN
            ALTER TABLE manual_games
                ADD CONSTRAINT fk_manual_games_superseded_by_game
                FOREIGN KEY (superseded_by_game_id) REFERENCES games(id)
                ON DELETE SET NULL;
        END IF;
    END $$""",
    # ONE SYNCED GAME IS PAIRED TO AT MOST ONE IMPORTED MATCH. The matcher
    # assigns one-to-one; the index is what stops a bug making it many-to-one,
    # which would fan the views' LEFT JOIN out and multiply every figure.
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_manual_games_superseded_by_game "
    "ON manual_games (superseded_by_game_id) "
    "WHERE superseded_by_game_id IS NOT NULL",
    # Migration 291's column, guarded here too: this module re-issues
    # v_effective_batting_innings, which reads it, and a view cannot be
    # created against a column that is not there yet.
    "ALTER TABLE manual_batting_innings ADD COLUMN IF NOT EXISTS "
    "caught_behind BOOLEAN",
    # A PERSON'S CHOICE OF CARD, from Card review (migration 349, guarded here for the reason the
    # columns above are: the view below reads it, and this module runs before that mirror).
    "ALTER TABLE manual_games ADD COLUMN IF NOT EXISTS review_choice TEXT",
    # Tiny by construction: only the matches a person chose a card for.
    "CREATE INDEX IF NOT EXISTS ix_manual_games_chosen_pair ON manual_games (season_id) "
    "WHERE superseded_by_game_id IS NOT NULL AND pair_prefers_import AND review_choice IS NOT NULL",
    # A SEASON THE CLUB COUNTS MATCH BY MATCH, derived on read and never stored. Two ways in: the
    # season was re-sourced by an overwrite import (`import_authoritative`), or a person chose the
    # club's own card over Cricket Australia's for any match in it (Card review). Cricket
    # Australia's season total has no per-match granularity, so it cannot step aside for one match:
    # the moment a club's card is preferred anywhere in a season, the season has to be counted from
    # its matches, or the profile, the leaderboard and every record would keep printing PlayHQ's
    # figure beside the scorecard the club chose. Derived, so a choice undone, a pair unlinked or a
    # game deleted takes the season straight back to CA's total with nothing to tidy. An automatic
    # pair nobody decided (`review_choice` NULL, a CricketStatz match completing a PlayHQ one)
    # does not count here: those seasons keep the rule the views always had.
    """CREATE OR REPLACE VIEW v_club_sourced_seasons AS
    SELECT s.id AS season_id FROM seasons s WHERE s.import_authoritative
    UNION
    SELECT mg.season_id FROM manual_games mg
     WHERE mg.superseded_by_game_id IS NOT NULL
       AND mg.pair_prefers_import
       AND mg.review_choice IS NOT NULL""",
    # THE CLUB'S OWN SEASON FOR EACH MATCH IT LEFT OUT OF ITS STATS (migration 401,
    # services/stat_exclusions.py). The season view takes the match off Cricket Australia's season
    # total for that season. The game's own season when the club holds it, else the club's season for
    # the same CA season, else the same year, and exactly one of them: a shared fixture can hang off
    # the other club's season row, the rule the 'api_scorecard' branch's shared arm already keeps.
    """CREATE OR REPLACE VIEW v_stat_excluded_seasons AS
    SELECT DISTINCT ON (x.id)
           x.id AS exclusion_id, x.game_id, x.organisation_id, s.id AS season_id
    FROM game_stat_exclusions x
    JOIN games g ON g.id = x.game_id
    JOIN grades gr ON gr.id = g.grade_id
    JOIN seasons gs ON gs.id = gr.season_id
    JOIN seasons s ON s.organisation_id = x.organisation_id
                  AND (s.id = gs.id
                       OR (s.grassroots_id IS NOT NULL AND s.grassroots_id = gs.grassroots_id)
                       OR (s.year IS NOT NULL AND s.year = gs.year))
    WHERE x.restored_at IS NULL
    ORDER BY x.id, (s.id = gs.id) DESC,
             (s.grassroots_id IS NOT NULL AND s.grassroots_id = gs.grassroots_id) DESC,
             s.id""",
    # Migration 266's column, guarded for the same reason: this module owns
    # v_effective_games and v_effective_player_season_stats, both of which read
    # `games.status`, and it runs BEFORE the 266 mirror further down the boot.
    "ALTER TABLE games ADD COLUMN IF NOT EXISTS status TEXT",
    # Migration 350's column (services/game_status.card_called_off): CA left the fixture
    # COMPLETED but both teams' resultType read ABANDONED. Guarded here for the same reason as
    # `status`: the views below read it.
    "ALTER TABLE games ADD COLUMN IF NOT EXISTS ca_called_off BOOLEAN",
    "CREATE INDEX IF NOT EXISTS ix_games_ca_called_off "
    "ON games (ca_called_off) WHERE ca_called_off IS TRUE",
    "CREATE INDEX IF NOT EXISTS ix_games_status_not_played "
    "ON games (status) WHERE status IN ('ABANDONED', 'CANCELLED')",
    # Tiny by construction — only the seasons a club has re-sourced — so the
    # views' own test is an index lookup rather than a scan.
    "CREATE INDEX IF NOT EXISTS ix_seasons_stats_source "
    "ON seasons (organisation_id) WHERE stats_source IS NOT NULL",
    """CREATE OR REPLACE VIEW v_effective_games AS
    SELECT
        g.id, g.grade_id, g.played_at, g.home_team, g.away_team,
        g.home_club, g.away_club, g.opp_org_id, g.opp_club_name,
        g.result, g.winning_team, g.is_final,
        g.raw_payload, g.venue, g.match_format,
        'api'::text AS source,
        g.home_org_id, g.away_org_id,
        gr.season_id AS season_id,
        s.organisation_id AS organisation_id,
        g.status AS status
    FROM games g
    LEFT JOIN grades gr ON gr.id = g.grade_id
    LEFT JOIN seasons s ON s.id = gr.season_id
    -- A synced game steps aside ONLY for the imported twin of the same match,
    -- and only where that twin holds the scorecard this one is missing. Every
    -- other synced game counts, whatever the club has imported. Filtered on
    -- READ: nothing is deleted and unpairing brings it straight back.
    LEFT JOIN manual_games pm
        ON pm.superseded_by_game_id = g.id AND pm.pair_prefers_import
    WHERE pm.id IS NULL
    UNION ALL
    SELECT
        mg.id, mg.grade_id, mg.played_at, mg.home_team, mg.away_team,
        NULL::text AS home_club,
        NULL::text AS away_club,
        NULL::text AS opp_org_id,
        mg.opposition AS opp_club_name,
        mg.result, mg.winning_team, mg.is_final,
        NULL::jsonb AS raw_payload,
        mg.venue, mg.match_format,
        'manual'::text AS source,
        NULL::uuid AS home_org_id,
        NULL::uuid AS away_org_id,
        mg.season_id AS season_id,
        mg.organisation_id AS organisation_id,
        NULL::text AS status
    FROM manual_games mg
    -- An imported match paired to a synced game is the SAME match, so it is
    -- counted once. Everything unpaired counts — including every game a club
    -- typed in by hand, which the matcher never touches.
    WHERE mg.superseded_by_game_id IS NULL OR mg.pair_prefers_import""",
    """CREATE OR REPLACE VIEW v_effective_player_season_stats AS
    SELECT
        player_id, season_id,
        NULL::uuid AS grade_id,
        'api'::text AS source,
        -- Abandoned and cancelled fixtures the player was named in but
        -- never actually played come off CA's own counter. See the
        -- migration docstring for why they are in it in the first place.
        GREATEST(matches - COALESCE(unplayed.unplayed_matches, 0)
                 - COALESCE(LEAST(rsv.reserve_games,
                                  GREATEST(matches - COALESCE(unplayed.unplayed_matches, 0)
                                           - rsv.held_games, 0)), 0)
                 -- A match the club left out of its stats (migration 401), see `sx` below.
                 - COALESCE(sx.x_matches, 0), 0) AS matches,
        -- EVERY FIGURE BELOW IS CA'S OWN, LESS THE MATCHES THE CLUB LEFT OUT (`sx`, all zero and
        -- NULL for a season with none, so the figure is CA's untouched). Counts subtract; a rate is
        -- worked again from what is left; a season best that came in an excluded match is replaced
        -- by the best of the season's other scorecards.
        GREATEST(pss.batting_innings - COALESCE(sx.x_inn, 0), 0) AS batting_innings,
        GREATEST(pss.runs - COALESCE(sx.x_runs, 0), 0) AS runs,
        GREATEST(pss.not_outs - COALESCE(sx.x_no, 0), 0) AS not_outs,
        GREATEST(pss.balls_faced - COALESCE(sx.x_bf, 0), 0) AS balls_faced,
        GREATEST(pss.fifties - COALESCE(sx.x_50, 0), 0) AS fifties,
        GREATEST(pss.hundreds - COALESCE(sx.x_100, 0), 0) AS hundreds,
        GREATEST(pss.ducks - COALESCE(sx.x_ducks, 0), 0) AS ducks,
        CASE WHEN sx.x_hs IS NOT NULL AND sx.x_hs >= COALESCE(pss.high_score, -1)
             THEN sx.r_hs ELSE pss.high_score END AS high_score,
        CASE WHEN sx.x_hs IS NOT NULL AND sx.x_hs >= COALESCE(pss.high_score, -1)
             THEN COALESCE(sx.r_hs_no, FALSE) ELSE pss.is_hs_not_out END AS is_hs_not_out,
        CASE WHEN sx.x_any IS NULL THEN pss.batting_average
             WHEN (pss.batting_innings - COALESCE(sx.x_inn, 0)) - (pss.not_outs - COALESCE(sx.x_no, 0)) > 0
             THEN ROUND((pss.runs - COALESCE(sx.x_runs, 0))::numeric
                        / ((pss.batting_innings - COALESCE(sx.x_inn, 0)) - (pss.not_outs - COALESCE(sx.x_no, 0))), 2)
        END AS batting_average,
        CASE WHEN sx.x_any IS NULL THEN pss.batting_strike_rate
             WHEN pss.balls_faced - COALESCE(sx.x_bf, 0) > 0
             THEN ROUND((pss.runs - COALESCE(sx.x_runs, 0)) * 100.0 / (pss.balls_faced - COALESCE(sx.x_bf, 0)), 2)
        END AS batting_strike_rate,
        GREATEST(pss.fours - COALESCE(sx.x_4, 0), 0) AS fours,
        GREATEST(pss.sixes - COALESCE(sx.x_6, 0), 0) AS sixes,
        pss.batting_minutes,
        GREATEST(pss.bowling_innings - COALESCE(sx.x_binn, 0), 0) AS bowling_innings,
        GREATEST(pss.wickets - COALESCE(sx.x_wk, 0), 0) AS wickets,
        CASE WHEN sx.x_any IS NULL THEN pss.overs
             ELSE (FLOOR(sx.balls_left / 6) + MOD(sx.balls_left, 6) / 10.0)::numeric END AS overs,
        CASE WHEN sx.x_any IS NULL THEN pss.bowling_balls ELSE sx.balls_left END AS bowling_balls,
        GREATEST(pss.runs_conceded - COALESCE(sx.x_rc, 0), 0) AS runs_conceded,
        GREATEST(pss.maidens - COALESCE(sx.x_md, 0), 0) AS maidens,
        CASE WHEN sx.x_any IS NULL THEN pss.bowling_economy
             WHEN sx.balls_left > 0
             THEN ROUND((pss.runs_conceded - COALESCE(sx.x_rc, 0)) * 6.0 / sx.balls_left, 2)
        END AS bowling_economy,
        CASE WHEN sx.x_any IS NULL THEN pss.bowling_average
             WHEN pss.wickets - COALESCE(sx.x_wk, 0) > 0
             THEN ROUND((pss.runs_conceded - COALESCE(sx.x_rc, 0))::numeric / (pss.wickets - COALESCE(sx.x_wk, 0)), 2)
        END AS bowling_average,
        CASE WHEN sx.x_any IS NULL THEN pss.bowling_strike_rate
             WHEN pss.wickets - COALESCE(sx.x_wk, 0) > 0
             THEN ROUND(sx.balls_left::numeric / (pss.wickets - COALESCE(sx.x_wk, 0)), 2)
        END AS bowling_strike_rate,
        CASE WHEN sx.x_bbw > 0 AND sx.x_bbw >= COALESCE(pss.best_bowling_wickets, 0)
             THEN sx.r_bbw ELSE pss.best_bowling_wickets END AS best_bowling_wickets,
        CASE WHEN sx.x_bbw > 0 AND sx.x_bbw >= COALESCE(pss.best_bowling_wickets, 0)
             THEN sx.r_bbf ELSE pss.best_bowling_figures END AS best_bowling_figures,
        GREATEST(pss.five_wicket_innings - COALESCE(sx.x_5w, 0), 0) AS five_wicket_innings,
        GREATEST(pss.wides - COALESCE(sx.x_wd, 0), 0) AS wides,
        GREATEST(pss.no_balls - COALESCE(sx.x_nb, 0), 0) AS no_balls,
        GREATEST(pss.catches - COALESCE(sx.x_ct, 0), 0) AS catches,
        GREATEST(pss.catches_wk - COALESCE(sx.x_ctwk, 0), 0) AS catches_wk,
        GREATEST(pss.catches_non_wk - COALESCE(sx.x_ct - sx.x_ctwk, 0), 0) AS catches_non_wk,
        GREATEST(pss.run_outs - COALESCE(sx.x_ro, 0), 0) AS run_outs,
        pss.assisted_run_outs,
        GREATEST(pss.unassisted_run_outs - COALESCE(sx.x_ro, 0), 0) AS unassisted_run_outs,
        GREATEST(pss.stumpings - COALESCE(sx.x_st, 0), 0) AS stumpings,
        NULL::text AS grade_label
    FROM player_season_stats pss
    LEFT JOIN (
        -- One row per (player, season): how many abandoned or cancelled
        -- fixtures that player was NAMED in and recorded nothing at all in.
        -- Named-but-nothing-recorded is the whole test. A game abandoned
        -- after play started leaves real batting/bowling/fielding rows behind
        -- and the club counts it as played, so it must stay counted; a washout
        -- leaves a team sheet and nothing else, and that is the one CA counts
        -- and the club does not.
        SELECT
            ga.player_id AS unplayed_player_id,
            gr.season_id AS unplayed_season_id,
            COUNT(DISTINCT ga.game_id)::integer AS unplayed_matches
        FROM game_appearances ga
        JOIN games g ON g.id = ga.game_id
        JOIN grades gr ON gr.id = g.grade_id
        WHERE g.status IN ('ABANDONED', 'CANCELLED')
          AND __OFF_g__
          AND NOT EXISTS (
              SELECT 1 FROM batting_innings bi
              WHERE bi.game_id = ga.game_id AND bi.player_id = ga.player_id
          )
          AND NOT EXISTS (
              SELECT 1 FROM bowling_spells bs
              WHERE bs.game_id = ga.game_id AND bs.player_id = ga.player_id
          )
          AND NOT EXISTS (
              SELECT 1 FROM fielding_stats fs
              WHERE fs.game_id = ga.game_id AND fs.player_id = ga.player_id
                AND """ + _NOT_A_SUB.format(t="fs") + """
          )
        GROUP BY ga.player_id, gr.season_id
    ) unplayed
        ON unplayed.unplayed_player_id = pss.player_id
       AND unplayed.unplayed_season_id = pss.season_id
    LEFT JOIN LATERAL (
        -- A RESERVE (`game_appearances.is_reserve`: a 12th man or substitute fielder, named on
        -- the sheet and nowhere on the card) is not a match played, and CA's own total COUNTS
        -- one about as often as it leaves one out, so this cannot subtract blindly: a total CA
        -- already kept the game out of must not lose it twice.
        --
        --   R = the player's reserve games that season with no row of their own, plus the named-only
        --       games CA called off but left COMPLETED (`games.ca_called_off`; CA leaves a named-only
        --       player out of those, so `CA - N` is 0 for them and nothing is taken off a total that
        --       was already right, and a total that did count one loses it once)
        --   N = the games we hold for them that DO count, in that calendar year
        --   CA counted `LEAST(R, GREATEST(CA - N, 0))` of the reserve games, because anything
        --   CA counts beyond the games we can show the player played is the reserve (or a
        --   scorecard we do not hold, which the grid's raise puts back).
        --
        -- N is keyed by year and R by the exact season: a shared fixture can hang off the other
        -- club's season row, so N must reach it (a miss there would over-deduct) and R need not
        -- (a miss there only leaves CA's figure alone, which is where this started).
        --
        -- LATERAL, one probe of the partial index per season row actually read, and not a derived
        -- table over every reserve on the platform: a filter on `pss.player_id = ANY(...)` does not
        -- reach into a derived table, and that version took a 200-player board from 27ms to 5.6s.
        SELECT r.reserve_games,
               (SELECT COUNT(*)::integer FROM (
                    SELECT x.game_id
                    FROM (
                        SELECT bi.game_id, TRUE AS has_row FROM batting_innings bi
                         WHERE bi.player_id = pss.player_id
                        UNION ALL
                        SELECT bs.game_id, TRUE FROM bowling_spells bs
                         WHERE bs.player_id = pss.player_id
                        UNION ALL
                        SELECT fs.game_id, TRUE FROM fielding_stats fs
                         WHERE fs.player_id = pss.player_id
                           AND """ + _NOT_A_SUB.format(t="fs") + """
                        UNION ALL
                        SELECT ga2.game_id, FALSE FROM game_appearances ga2
                         WHERE ga2.player_id = pss.player_id AND ga2.is_reserve IS NOT TRUE
                        -- OFFSET 0 keeps the player's own ~60 games as the OUTER side. Without it
                        -- the planner hashed every game on the platform for each reserve season.
                        OFFSET 0
                    ) x
                    JOIN games xg ON xg.id = x.game_id
                    JOIN grades xgr ON xgr.id = xg.grade_id
                    JOIN seasons xs ON xs.id = xgr.season_id
                    WHERE xs.year = rs.year
                      AND (x.has_row OR (NOT __OFF_xg__
                                          AND xg.ca_called_off IS NOT TRUE))
                    GROUP BY x.game_id
               ) z) AS held_games
        FROM (
            SELECT COUNT(DISTINCT ga.game_id)::integer AS reserve_games
            -- The candidates, as two arms that each start from something rare: the player's own
            -- reserve rows (partial index `ix_game_appearances_reserve`) and the season's called-off
            -- games. One `(ga.is_reserve IS TRUE OR g.ca_called_off IS TRUE)` over a join made the
            -- planner walk every game of the season and probe the team sheet for each, 134,000
            -- probes and 3.2s for one club's 5,600 season rows, almost always to find nothing.
            -- OFFSET 0 plans the called-off list on its own, so no sheet is read before it is known.
            FROM (
                SELECT ga1.game_id, ga1.player_id
                FROM game_appearances ga1
                WHERE ga1.player_id = pss.player_id AND ga1.is_reserve IS TRUE
                UNION
                SELECT ga2.game_id, ga2.player_id
                FROM (SELECT cg.id
                      FROM grades cgr
                      JOIN games cg ON cg.grade_id = cgr.id
                      WHERE cgr.season_id = pss.season_id AND cg.ca_called_off IS TRUE
                      OFFSET 0) called_off
                JOIN game_appearances ga2 ON ga2.game_id = called_off.id
                                         AND ga2.player_id = pss.player_id
            ) ga
            JOIN games g ON g.id = ga.game_id
            JOIN grades gr ON gr.id = g.grade_id
            WHERE gr.season_id = pss.season_id
              AND NOT __OFF_g__
              AND NOT EXISTS (
                  SELECT 1 FROM batting_innings bi
                  WHERE bi.game_id = ga.game_id AND bi.player_id = ga.player_id
              )
              AND NOT EXISTS (
                  SELECT 1 FROM bowling_spells bs
                  WHERE bs.game_id = ga.game_id AND bs.player_id = ga.player_id
              )
              AND NOT EXISTS (
                  SELECT 1 FROM fielding_stats fs
                  WHERE fs.game_id = ga.game_id AND fs.player_id = ga.player_id
                    AND """ + _NOT_A_SUB.format(t="fs") + """
              )
        ) r
        JOIN seasons rs ON rs.id = pss.season_id
        WHERE r.reserve_games > 0
    ) rsv ON TRUE
    LEFT JOIN LATERAL (
        -- WHAT THE MATCHES THE CLUB LEFT OUT OF ITS STATS PUT INTO THIS TOTAL (migration 401,
        -- `game_stat_exclusions` through `v_stat_excluded_seasons`), read off their own scorecards,
        -- which the club always holds: only a match we hold can be excluded. No row at all for a
        -- season with nothing excluded, the WHERE at the foot, so every figure above is CA's.
        -- Subtracting keeps every other match in CA's total, including the ones we hold no card for.
        SELECT TRUE AS x_any,
               xm.x_matches,
               xb.x_inn, xb.x_runs, xb.x_no, xb.x_bf, xb.x_50, xb.x_100, xb.x_ducks, xb.x_4, xb.x_6,
               xb.x_hs, hs.r_hs, hs.r_hs_no,
               xw.x_binn, xw.x_wk, xw.x_rc, xw.x_md, xw.x_5w, xw.x_wd, xw.x_nb, xw.x_bbw, bb.r_bbw, bb.r_bbf,
               GREATEST(COALESCE(pss.bowling_balls,
                                 (FLOOR(pss.overs) * 6 + ROUND((pss.overs - FLOOR(pss.overs)) * 10))::integer, 0)
                        - COALESCE(xw.x_balls, 0), 0) AS balls_left,
               xf.x_ct, xf.x_ctwk, xf.x_ro, xf.x_st
        FROM (
            -- The season's excluded matches, read ONCE per row. Every lateral below used to ask
            -- `v_stat_excluded_seasons` again (six reads of a DISTINCT ON view per season row).
            -- OFFSET 0 keeps it a subquery, so the array is built once and not copied into each use.
            SELECT ARRAY(SELECT xs.game_id FROM v_stat_excluded_seasons xs
                          WHERE xs.season_id = pss.season_id) AS game_ids
            OFFSET 0
        ) ex
        CROSS JOIN LATERAL (
            -- A match counts for the player as it would anywhere: a line of their own, or named in the
            -- side for a fixture that went ahead and not as a reserve.
            SELECT COUNT(*)::integer AS x_matches
            FROM unnest(ex.game_ids) AS xs(game_id)
            WHERE (EXISTS (SELECT 1 FROM batting_innings bi
                            WHERE bi.game_id = xs.game_id AND bi.player_id = pss.player_id)
                   OR EXISTS (SELECT 1 FROM bowling_spells bs
                               WHERE bs.game_id = xs.game_id AND bs.player_id = pss.player_id)
                   OR EXISTS (SELECT 1 FROM fielding_stats fs
                               WHERE fs.game_id = xs.game_id AND fs.player_id = pss.player_id
                                 AND """ + _NOT_A_SUB.format(t="fs") + """)
                   OR EXISTS (SELECT 1 FROM game_appearances ga JOIN games g ON g.id = ga.game_id
                               WHERE ga.game_id = xs.game_id AND ga.player_id = pss.player_id
                                 AND ga.is_reserve IS NOT TRUE AND g.ca_called_off IS NOT TRUE
                                 AND NOT __OFF_g__))
        ) xm
        CROSS JOIN LATERAL (
            SELECT COUNT(*) FILTER (WHERE NOT COALESCE(bi.did_not_bat, FALSE))::integer AS x_inn,
                   COALESCE(SUM(bi.runs) FILTER (WHERE NOT COALESCE(bi.did_not_bat, FALSE)), 0)::integer AS x_runs,
                   COUNT(*) FILTER (WHERE COALESCE(bi.not_out, FALSE)
                                      AND NOT COALESCE(bi.did_not_bat, FALSE))::integer AS x_no,
                   COALESCE(SUM(bi.balls) FILTER (WHERE NOT COALESCE(bi.did_not_bat, FALSE)), 0)::integer AS x_bf,
                   COUNT(*) FILTER (WHERE bi.runs >= 50 AND bi.runs < 100
                                      AND NOT COALESCE(bi.did_not_bat, FALSE))::integer AS x_50,
                   COUNT(*) FILTER (WHERE bi.runs >= 100 AND NOT COALESCE(bi.did_not_bat, FALSE))::integer AS x_100,
                   COUNT(*) FILTER (WHERE bi.runs = 0 AND NOT COALESCE(bi.not_out, FALSE)
                                      AND NOT COALESCE(bi.did_not_bat, FALSE))::integer AS x_ducks,
                   COALESCE(SUM(bi.fours) FILTER (WHERE NOT COALESCE(bi.did_not_bat, FALSE)), 0)::integer AS x_4,
                   COALESCE(SUM(bi.sixes) FILTER (WHERE NOT COALESCE(bi.did_not_bat, FALSE)), 0)::integer AS x_6,
                   MAX(bi.runs) FILTER (WHERE NOT COALESCE(bi.did_not_bat, FALSE)) AS x_hs
            FROM batting_innings bi
            WHERE bi.player_id = pss.player_id
              AND bi.game_id = ANY(ex.game_ids)
        ) xb
        CROSS JOIN LATERAL (
            SELECT COUNT(*)::integer AS x_binn,
                   COALESCE(SUM(bs.wickets), 0)::integer AS x_wk,
                   COALESCE(SUM(FLOOR(bs.overs)::integer * 6
                                + ((bs.overs - FLOOR(bs.overs)) * 10)::integer), 0)::integer AS x_balls,
                   COALESCE(SUM(bs.runs), 0)::integer AS x_rc,
                   COALESCE(SUM(bs.maidens), 0)::integer AS x_md,
                   COUNT(*) FILTER (WHERE bs.wickets >= 5)::integer AS x_5w,
                   COALESCE(SUM(bs.wides), 0)::integer AS x_wd,
                   COALESCE(SUM(bs.no_balls), 0)::integer AS x_nb,
                   MAX(bs.wickets) AS x_bbw
            FROM bowling_spells bs
            WHERE bs.player_id = pss.player_id
              AND bs.game_id = ANY(ex.game_ids)
        ) xw
        CROSS JOIN LATERAL (
            SELECT COALESCE(SUM(fs.catches), 0)::integer AS x_ct,
                   COALESCE(SUM(fs.catches_wk), 0)::integer AS x_ctwk,
                   COALESCE(SUM(fs.run_outs), 0)::integer AS x_ro,
                   COALESCE(SUM(fs.stumpings), 0)::integer AS x_st
            FROM fielding_stats fs
            WHERE fs.player_id = pss.player_id
              AND """ + _NOT_A_SUB.format(t="fs") + """
              AND fs.game_id = ANY(ex.game_ids)
        ) xf
        -- A SEASON BEST THAT CAME IN AN EXCLUDED MATCH: the best of the season's other scorecards.
        -- Only read when the excluded match held it (the CASEs above); a game we hold no card for
        -- cannot be seen here, the one figure subtraction cannot answer exactly.
        CROSS JOIN LATERAL (
            SELECT MAX(bi.runs) AS r_hs,
                   (ARRAY_AGG(COALESCE(bi.not_out, FALSE) ORDER BY bi.runs DESC NULLS LAST,
                              COALESCE(bi.not_out, FALSE) DESC))[1] AS r_hs_no
            FROM batting_innings bi
            JOIN games g ON g.id = bi.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons gs ON gs.id = gr.season_id
            JOIN seasons ps ON ps.id = pss.season_id
            WHERE bi.player_id = pss.player_id
              AND NOT COALESCE(bi.did_not_bat, FALSE)
              AND (gs.id = ps.id OR (ps.grassroots_id IS NOT NULL AND gs.grassroots_id = ps.grassroots_id)
                   OR (ps.year IS NOT NULL AND gs.year = ps.year))
              AND bi.game_id <> ALL(ex.game_ids)
              -- Read only when the CASE above will use it: the excluded match held the season best.
              -- This refers to nothing in this subquery, so it is a one-time filter and the history
              -- scan is skipped otherwise (it cost ~0.8ms for each season row of a club with any
              -- exclusion, almost always to be thrown away).
              AND xb.x_hs IS NOT NULL AND xb.x_hs >= COALESCE(pss.high_score, -1)
        ) hs
        CROSS JOIN LATERAL (
            SELECT MAX(bs.wickets) AS r_bbw,
                   (ARRAY_AGG(bs.wickets::text || '-' || bs.runs::text ORDER BY bs.wickets DESC, bs.runs ASC)
                    FILTER (WHERE bs.wickets > 0))[1] AS r_bbf
            FROM bowling_spells bs
            JOIN games g ON g.id = bs.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons gs ON gs.id = gr.season_id
            JOIN seasons ps ON ps.id = pss.season_id
            WHERE bs.player_id = pss.player_id
              AND (gs.id = ps.id OR (ps.grassroots_id IS NOT NULL AND gs.grassroots_id = ps.grassroots_id)
                   OR (ps.year IS NOT NULL AND gs.year = ps.year))
              AND bs.game_id <> ALL(ex.game_ids)
              -- As for `hs`: only when the excluded match held the season's best figures.
              AND xw.x_bbw > 0 AND xw.x_bbw >= COALESCE(pss.best_bowling_wickets, 0)
        ) bb
        -- THE GATE, and it must stay a CASE. A bare `WHERE EXISTS (...)` here is pulled up into a
        -- semi-join, planned beside the laterals above, and every one of them (two of which read the
        -- player's whole batting and bowling history) ran for every season row before the filter
        -- threw the result away: 1.8ms a row, a club's record book from 3.7s to 12s on a platform
        -- with no exclusion at all. A CASE is not pulled up; it refers only to `pss`, so (with the
        -- OFFSET 0 below) Postgres makes it a one-time filter that runs FIRST and leaves the laterals
        -- unexecuted. The first arm asks only whether the season's own club has an exclusion in
        -- force (two index probes); `v_stat_excluded_seasons` is read only when it does.
        WHERE CASE WHEN EXISTS (SELECT 1 FROM seasons _xs0
                                  JOIN game_stat_exclusions _xx0
                                    ON _xx0.organisation_id = _xs0.organisation_id
                                   AND _xx0.restored_at IS NULL
                                 WHERE _xs0.id = pss.season_id)
                   THEN EXISTS (SELECT 1 FROM v_stat_excluded_seasons xs WHERE xs.season_id = pss.season_id)
                   ELSE FALSE END
        -- OFFSET 0 keeps this subquery whole. Without it Postgres flattens it into the outer query
        -- and the gate becomes a join filter on the LEFT JOIN, tested after the laterals have run.
        OFFSET 0
    ) sx ON TRUE
    -- Only surface a season-stats row when its season belongs to the same
    -- organisation as the player. Filters out cross-club rows that CA's shared
    -- participant GUID lets a second club's sync attach to a player owned by
    -- the first club. NULL-org players are kept (can't be scoped).
    WHERE EXISTS (
        SELECT 1
        FROM players pl
        JOIN seasons s ON s.id = pss.season_id
        WHERE pl.id = pss.player_id
          AND (pl.organisation_id IS NULL OR pl.organisation_id = s.organisation_id)
          -- CRICKET AUSTRALIA'S OWN SEASON TOTALS ARE ALWAYS COUNTED, and
          -- that is what makes the union work at this level. They cover CA's
          -- matches and nothing else; the 'manual_game' branch below counts
          -- only the imported matches CA does NOT have, since a paired one is
          -- filtered out there. Neither half can reach the other's matches,
          -- so the season is counted once.
          --
          -- THE EXCEPTION IS A SEASON THE CLUB HAS RE-SOURCED. Where a club has
          -- declared its own import authoritative for a season (PlayHQ was
          -- wrong for it), CA's summary is stepped aside — but NOT the
          -- matches behind it. A season total has no per-match granularity,
          -- so the only way to replace SOME of a season's matches is to count
          -- the whole season from scorecards: the import's own rollup below
          -- carries every match the file held, and the 'api_scorecard' branch
          -- carries every synced game the file did NOT hold, from CA's own
          -- per-innings rows. The two are disjoint by construction (a synced
          -- game with a preferred imported twin is in the second, never the
          -- first), so the season is the union of both sources counted once.
          -- Everywhere else this is FALSE and nothing changes.
          AND NOT EXISTS (SELECT 1 FROM v_club_sourced_seasons cs WHERE cs.season_id = s.id)
    )

    UNION ALL

    SELECT
        player_id, season_id, grade_id,
        'manual_aggregate'::text AS source,
        games_played AS matches,
        batting_innings,
        batting_runs AS runs,
        batting_not_outs AS not_outs,
        batting_balls AS balls_faced,
        batting_fifties AS fifties,
        batting_hundreds AS hundreds,
        batting_ducks AS ducks,
        batting_high_score AS high_score,
        batting_high_score_not_out AS is_hs_not_out,
        NULL::numeric AS batting_average,
        NULL::numeric AS batting_strike_rate,
        batting_fours AS fours,
        batting_sixes AS sixes,
        NULL::integer AS batting_minutes,
        bowling_innings,
        bowling_wickets AS wickets,
        bowling_overs AS overs,
        bowling_balls,
        bowling_runs AS runs_conceded,
        bowling_maidens AS maidens,
        NULL::numeric AS bowling_economy,
        NULL::numeric AS bowling_average,
        NULL::numeric AS bowling_strike_rate,
        -- The wickets are read off the figures when the figures are a real "4-13": one entry
        -- carries both, and a row saved with figures and no wickets (the old adjustment form allowed
        -- it) must not read as having no best at all. Figures win over a stale wickets box.
        COALESCE(CASE WHEN bowling_best_figures ~ '^[0-9]+-[0-9]+$'
                      THEN SPLIT_PART(bowling_best_figures, '-', 1)::integer END,
                 bowling_best_wickets) AS best_bowling_wickets,
        bowling_best_figures AS best_bowling_figures,
        bowling_five_wicket_innings AS five_wicket_innings,
        bowling_wides AS wides,
        bowling_no_balls AS no_balls,
        fielding_catches AS catches,
        fielding_catches_wk AS catches_wk,
        GREATEST(fielding_catches - fielding_catches_wk, 0) AS catches_non_wk,
        fielding_run_outs AS run_outs,
        0 AS assisted_run_outs,
        fielding_run_outs AS unassisted_run_outs,
        fielding_stumpings AS stumpings,
        NULL::text AS grade_label
    FROM manual_season_adjustments

    UNION ALL

    -- Career-only adjustments (NULL season_id so they're invisible
    -- to season-keyed leaderboards but flow into career profile views).
    SELECT
        player_id,
        NULL::uuid AS season_id,
        NULL::uuid AS grade_id,
        'manual_career'::text AS source,
        games_played AS matches,
        batting_innings,
        batting_runs AS runs,
        batting_not_outs AS not_outs,
        batting_balls AS balls_faced,
        batting_fifties AS fifties,
        batting_hundreds AS hundreds,
        batting_ducks AS ducks,
        batting_high_score AS high_score,
        batting_high_score_not_out AS is_hs_not_out,
        NULL::numeric AS batting_average,
        NULL::numeric AS batting_strike_rate,
        batting_fours AS fours,
        batting_sixes AS sixes,
        NULL::integer AS batting_minutes,
        bowling_innings,
        bowling_wickets AS wickets,
        bowling_overs AS overs,
        bowling_balls,
        bowling_runs AS runs_conceded,
        bowling_maidens AS maidens,
        NULL::numeric AS bowling_economy,
        NULL::numeric AS bowling_average,
        NULL::numeric AS bowling_strike_rate,
        -- The wickets are read off the figures when the figures are a real "4-13": one entry
        -- carries both, and a row saved with figures and no wickets (the old adjustment form allowed
        -- it) must not read as having no best at all. Figures win over a stale wickets box.
        COALESCE(CASE WHEN bowling_best_figures ~ '^[0-9]+-[0-9]+$'
                      THEN SPLIT_PART(bowling_best_figures, '-', 1)::integer END,
                 bowling_best_wickets) AS best_bowling_wickets,
        bowling_best_figures AS best_bowling_figures,
        bowling_five_wicket_innings AS five_wicket_innings,
        0 AS wides,
        0 AS no_balls,
        fielding_catches AS catches,
        fielding_catches_wk AS catches_wk,
        GREATEST(fielding_catches - fielding_catches_wk, 0) AS catches_non_wk,
        fielding_run_outs AS run_outs,
        0 AS assisted_run_outs,
        fielding_run_outs AS unassisted_run_outs,
        fielding_stumpings AS stumpings,
        NULL::text AS grade_label
    FROM manual_career_adjustments

    UNION ALL

    -- Manual games rolled up per (player, season, grade) — unchanged
    -- from migration 037.
    SELECT
        mg_agg.player_id,
        mg_agg.season_id,
        mg_agg.grade_id,
        'manual_game'::text AS source,
        mg_agg.matches,
        mg_agg.batting_innings,
        mg_agg.runs,
        mg_agg.not_outs,
        mg_agg.balls_faced,
        mg_agg.fifties,
        mg_agg.hundreds,
        mg_agg.ducks,
        mg_agg.high_score,
        mg_agg.is_hs_not_out,
        NULL::numeric AS batting_average,
        NULL::numeric AS batting_strike_rate,
        mg_agg.fours,
        mg_agg.sixes,
        NULL::integer AS batting_minutes,
        mg_agg.bowling_innings,
        mg_agg.wickets,
        mg_agg.overs,
        mg_agg.bowling_balls,
        mg_agg.runs_conceded,
        mg_agg.maidens,
        NULL::numeric AS bowling_economy,
        NULL::numeric AS bowling_average,
        NULL::numeric AS bowling_strike_rate,
        mg_agg.best_bowling_wickets,
        mg_agg.best_bowling_figures,
        mg_agg.five_wicket_innings,
        mg_agg.wides,
        mg_agg.no_balls,
        mg_agg.catches,
        mg_agg.catches_wk,
        GREATEST(mg_agg.catches - mg_agg.catches_wk, 0) AS catches_non_wk,
        mg_agg.run_outs,
        0 AS assisted_run_outs,
        mg_agg.run_outs AS unassisted_run_outs,
        mg_agg.stumpings,
        NULL::text AS grade_label
    FROM (
        -- A PAIRED IMPORTED MATCH IS NEVER COUNTED HERE, `pair_prefers_import`
        -- OR NOT, AND THAT IS THE ONE PLACE THIS RULE DIFFERS FROM THE VIEWS
        -- BESIDE IT. Those are per-match, so a paired synced game can step
        -- aside and let the imported copy answer. `player_season_stats` is a
        -- SEASON TOTAL with no per-match granularity: there is no row to drop,
        -- so Cricket Australia's own figure carries that match whatever we do.
        -- Counting the imported copy as well is the same match twice —
        -- reported off a live profile as a career reading 15,333 runs and 28
        -- hundreds beside an innings list of 9,914 and 16, every shared season
        -- exactly double the innings beneath it.
        --
        -- So at this level the rule is Cricket Australia's totals PLUS the
        -- imported matches CA does not have at all. Preferring the imported
        -- copy is a decision about which scorecard to SHOW, and it stays
        -- per-innings, where there is a row to drop.
        -- `counts_here` is the one rule for whether a manual game feeds the
        -- season aggregate: an UNPAIRED match always does; a paired (superseded)
        -- match does ONLY where it is the PREFERRED half of its pair AND its
        -- season is one the club has re-sourced, where CA's own summary is
        -- stepped aside above and the synced twin is left out of the
        -- 'api_scorecard' branch beside this one. Everywhere else a paired
        -- match stays out, so the season is counted once — per MATCH, from
        -- whichever side the pair prefers, never per season.
        -- EVERY CTE HERE IS `NOT MATERIALIZED`, and that is what makes a
        -- single player's read of this view cheap. A CTE referenced more
        -- than once is materialised by default, and a materialised CTE is a
        -- wall the outer `WHERE player_id = X` cannot pass through: the whole
        -- club's imported history was being rolled up for every profile
        -- load, then thrown away. Inlined, the planner pushes the player's id
        -- into each table scan. The `api_scorecard` branch beside this one
        -- had the same wall, and it is what made a player page take seconds.
        WITH counts_here AS NOT MATERIALIZED (
            SELECT mg.id AS manual_game_id, mg.season_id, mg.grade_id
            FROM manual_games mg
            WHERE (mg.superseded_by_game_id IS NULL
                   OR (mg.pair_prefers_import
                       AND EXISTS (SELECT 1 FROM v_club_sourced_seasons cs
                                   WHERE cs.season_id = mg.season_id)))
              -- An uploaded or imported card the club left out of its figures (migration 401).
              AND """ + _sx_kept_org("mg.id", "mg.organisation_id") + """
        ),
        player_games AS NOT MATERIALIZED (
            SELECT ch.manual_game_id, ch.season_id, ch.grade_id, mbi.player_id
            FROM counts_here ch JOIN manual_batting_innings mbi ON mbi.manual_game_id = ch.manual_game_id
            UNION
            SELECT ch.manual_game_id, ch.season_id, ch.grade_id, mbs.player_id
            FROM counts_here ch JOIN manual_bowling_spells mbs ON mbs.manual_game_id = ch.manual_game_id
            UNION
            SELECT ch.manual_game_id, ch.season_id, ch.grade_id, mfs.player_id
            FROM counts_here ch JOIN manual_fielding_stats mfs ON mfs.manual_game_id = ch.manual_game_id
        ),
        -- ONE PASS, NOT FOUR CTEs JOINED BACK TOGETHER (v9.169.5). The old `keys`, `bat`, `bowl` and
        -- `field` were each a GROUP BY over `player_games`, LEFT JOINed on (player, season, grade). A
        -- reader's `player_id = ANY(array)` reaches `keys` only: it cannot cross a LEFT JOIN, so the
        -- other three rolled up every typed and imported game on the platform on every read. Now the
        -- four are one relation, a row per match ('k') and per innings, spell or fielding line, grouped
        -- once, so a qual on `player_id` reaches every arm whatever its form. The aggregates are the
        -- old ones, each guarded by its kind (the `api_scorecard` rollup below does the same).
        rolled AS NOT MATERIALIZED (
            SELECT 'k'::text AS kind, pg.player_id, pg.season_id, pg.grade_id, pg.manual_game_id,
                   NULL::boolean AS b_dnb, NULL::boolean AS b_not_out, NULL::integer AS b_runs,
                   NULL::integer AS b_balls, NULL::integer AS b_fours, NULL::integer AS b_sixes,
                   NULL::integer AS w_wickets, NULL::numeric AS w_overs, NULL::integer AS w_runs,
                   NULL::integer AS w_maidens, NULL::integer AS w_wides, NULL::integer AS w_no_balls,
                   NULL::integer AS f_catches, NULL::integer AS f_catches_wk,
                   NULL::integer AS f_run_outs, NULL::integer AS f_stumpings
            FROM player_games pg
            UNION ALL
            SELECT 'b', pg.player_id, pg.season_id, pg.grade_id, pg.manual_game_id,
                   mbi.did_not_bat, mbi.not_out, mbi.runs, mbi.balls, mbi.fours, mbi.sixes,
                   NULL, NULL, NULL, NULL, NULL, NULL,
                   NULL, NULL, NULL, NULL
            FROM player_games pg
            JOIN manual_batting_innings mbi
                ON mbi.manual_game_id = pg.manual_game_id AND mbi.player_id = pg.player_id
            UNION ALL
            SELECT 'w', pg.player_id, pg.season_id, pg.grade_id, pg.manual_game_id,
                   NULL, NULL, NULL, NULL, NULL, NULL,
                   mbs.wickets, mbs.overs, mbs.runs, mbs.maidens, mbs.wides, mbs.no_balls,
                   NULL, NULL, NULL, NULL
            FROM player_games pg
            JOIN manual_bowling_spells mbs
                ON mbs.manual_game_id = pg.manual_game_id AND mbs.player_id = pg.player_id
            UNION ALL
            SELECT 'f', pg.player_id, pg.season_id, pg.grade_id, pg.manual_game_id,
                   NULL, NULL, NULL, NULL, NULL, NULL,
                   NULL, NULL, NULL, NULL, NULL, NULL,
                   mfs.catches, mfs.catches_wk, mfs.run_outs, mfs.stumpings
            FROM player_games pg
            JOIN manual_fielding_stats mfs
                ON mfs.manual_game_id = pg.manual_game_id AND mfs.player_id = pg.player_id
        )
        SELECT
            r.player_id, r.season_id, r.grade_id,
            COUNT(DISTINCT r.manual_game_id) FILTER (WHERE r.kind = 'k')::integer AS matches,
            COUNT(*) FILTER (WHERE r.kind = 'b' AND NOT r.b_dnb)::integer AS batting_innings,
            COALESCE(SUM(r.b_runs) FILTER (WHERE r.kind = 'b' AND NOT r.b_dnb), 0)::integer AS runs,
            COUNT(*) FILTER (WHERE r.kind = 'b' AND r.b_not_out)::integer AS not_outs,
            COALESCE(SUM(r.b_balls) FILTER (WHERE r.kind = 'b' AND NOT r.b_dnb), 0)::integer AS balls_faced,
            COUNT(*) FILTER (WHERE r.kind = 'b' AND r.b_runs >= 50 AND r.b_runs < 100)::integer AS fifties,
            COUNT(*) FILTER (WHERE r.kind = 'b' AND r.b_runs >= 100)::integer AS hundreds,
            COUNT(*) FILTER (WHERE r.kind = 'b' AND r.b_runs = 0 AND NOT r.b_not_out AND NOT r.b_dnb)::integer AS ducks,
            MAX(r.b_runs) FILTER (WHERE r.kind = 'b' AND NOT r.b_dnb) AS high_score,
            -- The not-out flag of the highest score; a tie at the top
            -- reads not out if any of them was.
            COALESCE((ARRAY_AGG(r.b_not_out
                                ORDER BY r.b_runs DESC NULLS LAST, r.b_not_out DESC)
                      FILTER (WHERE r.kind = 'b' AND NOT r.b_dnb))[1],
                     false) AS is_hs_not_out,
            COALESCE(SUM(r.b_fours) FILTER (WHERE r.kind = 'b' AND NOT r.b_dnb), 0)::integer AS fours,
            COALESCE(SUM(r.b_sixes) FILTER (WHERE r.kind = 'b' AND NOT r.b_dnb), 0)::integer AS sixes,
            COUNT(*) FILTER (WHERE r.kind = 'w')::integer AS bowling_innings,
            COALESCE(SUM(r.w_wickets) FILTER (WHERE r.kind = 'w'), 0)::integer AS wickets,
            COALESCE(SUM(r.w_overs) FILTER (WHERE r.kind = 'w'), 0)::numeric AS overs,
            COALESCE(SUM(FLOOR(r.w_overs)::integer * 6
                         + ((r.w_overs - FLOOR(r.w_overs)) * 10)::integer) FILTER (WHERE r.kind = 'w'), 0)::integer AS bowling_balls,
            COALESCE(SUM(r.w_runs) FILTER (WHERE r.kind = 'w'), 0)::integer AS runs_conceded,
            COALESCE(SUM(r.w_maidens) FILTER (WHERE r.kind = 'w'), 0)::integer AS maidens,
            MAX(r.w_wickets) FILTER (WHERE r.kind = 'w') AS best_bowling_wickets,
            -- The figures of that best spell as `wickets-runs`, fewest runs
            -- winning a tie on wickets. Without them every reader fell back
            -- to printing the bare wicket count ("5 wickets") for a club
            -- whose bowling is all hand-entered. Nothing for a spell with no
            -- wicket in it: a best of 0-20 is not a figure.
            (ARRAY_AGG(r.w_wickets::text || '-' || r.w_runs::text
                       ORDER BY r.w_wickets DESC, r.w_runs ASC)
             FILTER (WHERE r.kind = 'w' AND r.w_wickets > 0))[1] AS best_bowling_figures,
            COUNT(*) FILTER (WHERE r.kind = 'w' AND r.w_wickets >= 5)::integer AS five_wicket_innings,
            COALESCE(SUM(r.w_wides) FILTER (WHERE r.kind = 'w'), 0)::integer AS wides,
            COALESCE(SUM(r.w_no_balls) FILTER (WHERE r.kind = 'w'), 0)::integer AS no_balls,
            COALESCE(SUM(r.f_catches) FILTER (WHERE r.kind = 'f'), 0)::integer AS catches,
            COALESCE(SUM(r.f_catches_wk) FILTER (WHERE r.kind = 'f'), 0)::integer AS catches_wk,
            COALESCE(SUM(r.f_run_outs) FILTER (WHERE r.kind = 'f'), 0)::integer AS run_outs,
            COALESCE(SUM(r.f_stumpings) FILTER (WHERE r.kind = 'f'), 0)::integer AS stumpings
        FROM rolled r
        GROUP BY r.player_id, r.season_id, r.grade_id
    ) mg_agg

    UNION ALL

    -- THE SYNCED GAMES A RE-SOURCED SEASON STILL COUNTS, from their own
    -- scorecards. A club's import rarely holds EVERY match Cricket Australia
    -- does — a junior grade the old program never tracked, a fixture the
    -- other club synced first — and stepping CA's whole season summary aside
    -- used to drop every one of those from the totals while the per-innings
    -- views (which every filtered read uses) kept them. That is how a
    -- player's "Men's" figure came to read HIGHER than their "All". So a
    -- synced game in a re-sourced season with no preferred imported twin is
    -- rolled up here, per (player, season, grade), from batting_innings /
    -- bowling_spells / fielding_stats / game_appearances — the same four
    -- sources `_scoped_games_played` unions — org-scoped through `players`
    -- so a shared fixture's opposition rows never count as ours.
    --
    -- Two ways a game belongs to a re-sourced season: it sits in one of the
    -- club's own grades, or it is a shared fixture the OTHER club synced
    -- first (filed under THEIR season, ours by `home_org_id`/`away_org_id`
    -- — the rule club_game_sql already keeps). The second is keyed onto our
    -- own season for the same real season, CA season guid first, year second,
    -- and onto exactly one of ours, so a year with two season rows cannot
    -- count the game twice.
    --
    -- Empty for every club that has re-sourced nothing: the partial index on
    -- `seasons.import_authoritative` is the first thing each arm reads.
    SELECT
        ca_agg.player_id,
        ca_agg.season_id,
        ca_agg.grade_id,
        'api_scorecard'::text AS source,
        ca_agg.matches,
        ca_agg.batting_innings,
        ca_agg.runs,
        ca_agg.not_outs,
        ca_agg.balls_faced,
        ca_agg.fifties,
        ca_agg.hundreds,
        ca_agg.ducks,
        ca_agg.high_score,
        ca_agg.is_hs_not_out,
        NULL::numeric AS batting_average,
        NULL::numeric AS batting_strike_rate,
        ca_agg.fours,
        ca_agg.sixes,
        NULL::integer AS batting_minutes,
        ca_agg.bowling_innings,
        ca_agg.wickets,
        ca_agg.overs,
        ca_agg.bowling_balls,
        ca_agg.runs_conceded,
        ca_agg.maidens,
        NULL::numeric AS bowling_economy,
        NULL::numeric AS bowling_average,
        NULL::numeric AS bowling_strike_rate,
        ca_agg.best_bowling_wickets,
        ca_agg.best_bowling_figures,
        ca_agg.five_wicket_innings,
        ca_agg.wides,
        ca_agg.no_balls,
        ca_agg.catches,
        ca_agg.catches_wk,
        GREATEST(ca_agg.catches - ca_agg.catches_wk, 0) AS catches_non_wk,
        ca_agg.run_outs,
        0 AS assisted_run_outs,
        ca_agg.run_outs AS unassisted_run_outs,
        ca_agg.stumpings,
        NULL::text AS grade_label
    FROM (
        -- `auth_games` IS THE ONE CTE HERE THAT STAYS MATERIALISED. It does
        -- not depend on the player, so there is nothing to push into it, and
        -- inlined it was evaluated once per reference: four arms of
        -- `player_games` times four readers of `ours` is sixteen scans per
        -- view read, which took a player page from slow to 45 seconds
        -- (measured live). Materialised it runs once per read and is small —
        -- only the games of seasons a club has re-sourced.
        --
        -- The second arm is driven FROM those seasons, never from every game
        -- on the platform: for each re-sourced season, the fixtures where
        -- that club is one of the two sides (both columns indexed, migration
        -- 167) but the game sits under the OTHER club's season row. DISTINCT
        -- ON the game keeps the "exactly one of ours" rule — a year with two
        -- season rows cannot count a game twice — CA season guid first.
        WITH auth_games AS MATERIALIZED (
            SELECT g.id AS game_id, s.id AS season_id, g.grade_id,
                   s.organisation_id, g.status, g.ca_called_off
            FROM seasons s
            JOIN v_club_sourced_seasons cs ON cs.season_id = s.id
            JOIN grades gr ON gr.season_id = s.id
            JOIN games g ON g.grade_id = gr.id
            WHERE NOT EXISTS (SELECT 1 FROM manual_games pm
                               WHERE pm.superseded_by_game_id = g.id
                                 AND pm.pair_prefers_import)
              -- A match the club left out of its figures (migration 401).
              AND """ + _sx_kept_org("g.id", "s.organisation_id") + """
            UNION
            SELECT game_id, season_id, grade_id, organisation_id, status, ca_called_off
            FROM (
                SELECT DISTINCT ON (g.id)
                       g.id AS game_id, s.id AS season_id, g.grade_id,
                       s.organisation_id, g.status, g.ca_called_off
                FROM seasons s
                JOIN v_club_sourced_seasons cs ON cs.season_id = s.id
                JOIN games g ON (g.home_org_id = s.organisation_id
                                 OR g.away_org_id = s.organisation_id)
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons theirs ON theirs.id = gr.season_id
                                   AND theirs.organisation_id <> s.organisation_id
                WHERE ((s.grassroots_id IS NOT NULL
                        AND s.grassroots_id = theirs.grassroots_id)
                       OR (s.year IS NOT NULL AND s.year = theirs.year))
                  AND NOT EXISTS (SELECT 1 FROM manual_games pm
                                   WHERE pm.superseded_by_game_id = g.id
                                     AND pm.pair_prefers_import)
                  AND """ + _sx_kept_org("g.id", "s.organisation_id") + """
                ORDER BY g.id,
                         (s.grassroots_id IS NOT NULL
                          AND s.grassroots_id = theirs.grassroots_id) DESC,
                         s.id
            ) shared
        ),
        -- `NOT MATERIALIZED` on every CTE from here down, for the reason the
        -- 'manual_game' branch above gives: a materialised CTE stops a single
        -- player's id reaching these scans, and every profile load then
        -- rolled up every re-sourced season on the platform.
        -- Every (player, game) that is a match played, from the four sources.
        -- A player named in the side who recorded nothing counts a match
        -- unless the fixture never went ahead — migration 266's rule.
        player_games AS NOT MATERIALIZED (
            SELECT ag.game_id, ag.season_id, ag.grade_id, ag.organisation_id, bi.player_id
            FROM auth_games ag JOIN batting_innings bi ON bi.game_id = ag.game_id
            UNION
            SELECT ag.game_id, ag.season_id, ag.grade_id, ag.organisation_id, bs.player_id
            FROM auth_games ag JOIN bowling_spells bs ON bs.game_id = ag.game_id
            UNION
            SELECT ag.game_id, ag.season_id, ag.grade_id, ag.organisation_id, fs.player_id
            FROM auth_games ag JOIN fielding_stats fs ON fs.game_id = ag.game_id
            WHERE fs.player_id IS NOT NULL
            UNION
            SELECT ag.game_id, ag.season_id, ag.grade_id, ag.organisation_id, ga.player_id
            FROM auth_games ag
            JOIN game_appearances ga ON ga.game_id = ag.game_id
            JOIN games eg ON eg.id = ag.game_id
            WHERE NOT __OFF_ag__
              AND ag.ca_called_off IS NOT TRUE
              -- A fixture with nothing recorded is not a match played, as every other reader says
              -- (`appearance_counts_as_match`). Payneham: a no-status no-result game counted for each
              -- player named in it, 6 games over four seasons for one player.
              -- Tested HERE, on the team-sheet rows this read reaches, and not in `auth_games`: that CTE
              -- is the whole platform's re-sourced games, so a probe there ran for every one of them on
              -- every read (v9.167.4 added it; the profile and milestone reads slowed with the platform).
              -- A reader's player filter reaches this arm, so the probes follow the players asked for.
              AND NOT __EMPTY_eg__
              AND ga.is_reserve IS NOT TRUE
        ),
        -- OUR OWN PLAYERS ONLY. A shared fixture carries both clubs' rows on
        -- one game; a NULL-org player is kept, as the api branch keeps it.
        ours AS NOT MATERIALIZED (
            SELECT DISTINCT pg.game_id, pg.season_id, pg.grade_id, pg.player_id
            FROM player_games pg
            JOIN players pl ON pl.id = pg.player_id
             AND (pl.organisation_id IS NULL OR pl.organisation_id = pg.organisation_id)
        ),
        -- ONE PASS, NOT FOUR CTEs JOINED BACK TOGETHER (v9.169.5).
        -- The rollup used to be `keys`, `bat`, `bowl` and `field`, each its own GROUP BY over
        -- `ours`, LEFT JOINed on (player, season, grade). A reader's `player_id = ANY(array)`
        -- reaches `keys`, but Postgres cannot carry it across a LEFT JOIN to the other three (only a
        -- plain constant is an equivalence class), so those three rolled up EVERY re-sourced game on
        -- the platform on every read and the join threw all but the asked-for players away: ~0.7s for
        -- one player on 6,000 games, however few players were asked for. Every array reader paid it
        -- (milestones, Records, leaderboards, StatLab, the profile's milestone card).
        -- Now the four are ONE relation, a row per (match, player) for the match itself ('k') and one
        -- per innings, spell or fielding line ('b', 'w', 'f'), grouped once. A qual on `player_id`
        -- goes through GROUP BY and UNION ALL into every arm, constant or array, so the cost follows
        -- the players asked for. The aggregates are the old ones, each guarded by its kind, so a
        -- player who batted twice and bowled twice is still counted once per innings and spell.
        rolled AS NOT MATERIALIZED (
            SELECT 'k'::text AS kind, o.player_id, o.season_id, o.grade_id, o.game_id,
                   NULL::boolean AS b_dnb, NULL::boolean AS b_not_out, NULL::integer AS b_runs,
                   NULL::integer AS b_balls, NULL::integer AS b_fours, NULL::integer AS b_sixes,
                   NULL::integer AS w_wickets, NULL::numeric AS w_overs, NULL::integer AS w_runs,
                   NULL::integer AS w_maidens, NULL::integer AS w_wides, NULL::integer AS w_no_balls,
                   NULL::integer AS f_catches, NULL::integer AS f_catches_wk,
                   NULL::integer AS f_run_outs, NULL::integer AS f_stumpings
            FROM ours o
            UNION ALL
            SELECT 'b', o.player_id, o.season_id, o.grade_id, o.game_id,
                   bi.did_not_bat, bi.not_out, bi.runs, bi.balls, bi.fours, bi.sixes,
                   NULL, NULL, NULL, NULL, NULL, NULL,
                   NULL, NULL, NULL, NULL
            FROM ours o
            JOIN batting_innings bi ON bi.game_id = o.game_id AND bi.player_id = o.player_id
            UNION ALL
            SELECT 'w', o.player_id, o.season_id, o.grade_id, o.game_id,
                   NULL, NULL, NULL, NULL, NULL, NULL,
                   bs.wickets, bs.overs, bs.runs, bs.maidens, bs.wides, bs.no_balls,
                   NULL, NULL, NULL, NULL
            FROM ours o
            JOIN bowling_spells bs ON bs.game_id = o.game_id AND bs.player_id = o.player_id
            UNION ALL
            SELECT 'f', o.player_id, o.season_id, o.grade_id, o.game_id,
                   NULL, NULL, NULL, NULL, NULL, NULL,
                   NULL, NULL, NULL, NULL, NULL, NULL,
                   fs.catches, fs.catches_wk, fs.run_outs, fs.stumpings
            FROM ours o
            JOIN fielding_stats fs ON fs.game_id = o.game_id AND fs.player_id = o.player_id
        )
        SELECT
            r.player_id, r.season_id, r.grade_id,
            COUNT(DISTINCT r.game_id) FILTER (WHERE r.kind = 'k')::integer AS matches,
            COUNT(*) FILTER (WHERE r.kind = 'b' AND NOT COALESCE(r.b_dnb, false))::integer AS batting_innings,
            COALESCE(SUM(r.b_runs) FILTER (WHERE r.kind = 'b' AND NOT COALESCE(r.b_dnb, false)), 0)::integer AS runs,
            COUNT(*) FILTER (WHERE r.kind = 'b' AND COALESCE(r.b_not_out, false)
                               AND NOT COALESCE(r.b_dnb, false))::integer AS not_outs,
            COALESCE(SUM(r.b_balls) FILTER (WHERE r.kind = 'b' AND NOT COALESCE(r.b_dnb, false)), 0)::integer AS balls_faced,
            COUNT(*) FILTER (WHERE r.kind = 'b' AND r.b_runs >= 50 AND r.b_runs < 100
                               AND NOT COALESCE(r.b_dnb, false))::integer AS fifties,
            COUNT(*) FILTER (WHERE r.kind = 'b' AND r.b_runs >= 100
                               AND NOT COALESCE(r.b_dnb, false))::integer AS hundreds,
            COUNT(*) FILTER (WHERE r.kind = 'b' AND r.b_runs = 0 AND NOT COALESCE(r.b_not_out, false)
                               AND NOT COALESCE(r.b_dnb, false))::integer AS ducks,
            MAX(r.b_runs) FILTER (WHERE r.kind = 'b' AND NOT COALESCE(r.b_dnb, false)) AS high_score,
            -- The not-out flag of the highest score; a tie at the top
            -- reads not out if any of them was, as the manual rollup does.
            COALESCE((ARRAY_AGG(COALESCE(r.b_not_out, false)
                                ORDER BY r.b_runs DESC NULLS LAST,
                                         COALESCE(r.b_not_out, false) DESC)
                      FILTER (WHERE r.kind = 'b' AND NOT COALESCE(r.b_dnb, false)))[1],
                     false) AS is_hs_not_out,
            COALESCE(SUM(r.b_fours) FILTER (WHERE r.kind = 'b' AND NOT COALESCE(r.b_dnb, false)), 0)::integer AS fours,
            COALESCE(SUM(r.b_sixes) FILTER (WHERE r.kind = 'b' AND NOT COALESCE(r.b_dnb, false)), 0)::integer AS sixes,
            COUNT(*) FILTER (WHERE r.kind = 'w')::integer AS bowling_innings,
            COALESCE(SUM(r.w_wickets) FILTER (WHERE r.kind = 'w'), 0)::integer AS wickets,
            COALESCE(SUM(r.w_overs) FILTER (WHERE r.kind = 'w'), 0)::numeric AS overs,
            COALESCE(SUM(FLOOR(r.w_overs)::integer * 6
                         + ((r.w_overs - FLOOR(r.w_overs)) * 10)::integer) FILTER (WHERE r.kind = 'w'), 0)::integer AS bowling_balls,
            COALESCE(SUM(r.w_runs) FILTER (WHERE r.kind = 'w'), 0)::integer AS runs_conceded,
            COALESCE(SUM(r.w_maidens) FILTER (WHERE r.kind = 'w'), 0)::integer AS maidens,
            MAX(r.w_wickets) FILTER (WHERE r.kind = 'w') AS best_bowling_wickets,
            -- The figures of that best spell as `wickets-runs`, fewest runs
            -- winning a tie on wickets. Without them every reader fell back
            -- to printing the bare wicket count ("5 wickets") for a club
            -- whose bowling is all hand-entered. Nothing for a spell with no
            -- wicket in it: a best of 0-20 is not a figure.
            (ARRAY_AGG(r.w_wickets::text || '-' || r.w_runs::text
                       ORDER BY r.w_wickets DESC, r.w_runs ASC)
             FILTER (WHERE r.kind = 'w' AND r.w_wickets > 0))[1] AS best_bowling_figures,
            COUNT(*) FILTER (WHERE r.kind = 'w' AND r.w_wickets >= 5)::integer AS five_wicket_innings,
            COALESCE(SUM(r.w_wides) FILTER (WHERE r.kind = 'w'), 0)::integer AS wides,
            COALESCE(SUM(r.w_no_balls) FILTER (WHERE r.kind = 'w'), 0)::integer AS no_balls,
            COALESCE(SUM(r.f_catches) FILTER (WHERE r.kind = 'f'), 0)::integer AS catches,
            COALESCE(SUM(r.f_catches_wk) FILTER (WHERE r.kind = 'f'), 0)::integer AS catches_wk,
            COALESCE(SUM(r.f_run_outs) FILTER (WHERE r.kind = 'f'), 0)::integer AS run_outs,
            COALESCE(SUM(r.f_stumpings) FILTER (WHERE r.kind = 'f'), 0)::integer AS stumpings
        FROM rolled r
        GROUP BY r.player_id, r.season_id, r.grade_id
    ) ca_agg

    UNION ALL

    SELECT
        player_id, season_id,
        grade_id,
        'import'::text AS source,
        matches, batting_innings, runs, not_outs, balls_faced,
        fifties, hundreds, ducks,
        high_score, is_hs_not_out,
        NULL::numeric AS batting_average,
        NULL::numeric AS batting_strike_rate,
        fours, sixes,
        NULL::integer AS batting_minutes,
        bowling_innings, wickets, overs, bowling_balls, runs_conceded, maidens,
        NULL::numeric AS bowling_economy,
        NULL::numeric AS bowling_average,
        NULL::numeric AS bowling_strike_rate,
        best_bowling_wickets, best_bowling_figures, five_wicket_innings,
        wides, no_balls,
        catches, catches_wk,
        GREATEST(catches - catches_wk, 0) AS catches_non_wk,
        run_outs,
        0 AS assisted_run_outs,
        run_outs AS unassisted_run_outs,
        stumpings,
        grade_label
    FROM import_effective_deltas""",
)

# The views have to stop referencing the column before it can be dropped, so
# the downgrade puts migration 266's own definitions back rather than dropping
# the views and leaving every reader broken.

# ── the per-innings views ────────────────────────────────────────────────────
# Reported live: a record board listing the same 270 twice and a career at
# 14,806 runs. `v_effective_games` and `v_effective_player_season_stats` were
# filtered; these six were not, so for a superseded season BOTH the synced
# innings and the imported innings were present — every century, every wicket
# and every catch counted from two sources.
#
# Each is taken from the migration that LAST defined it (075, 038, 147, 092,
# 147, 093), with the column list untouched and every column qualified — a
# `CREATE OR REPLACE VIEW` cannot change the output columns, and joining
# `games` makes a bare `id` ambiguous. The joins are all on primary keys, so
# they add no rows; LEFT JOIN throughout, so an innings whose game has no
# grade (a manual upload with no grade is ordinary) is KEPT rather than
# silently dropped, exactly as `v_effective_games` does it.
_SYNCED_SOURCE_JOIN = """
    LEFT JOIN manual_games pm
        ON pm.superseded_by_game_id = {t}.game_id AND pm.pair_prefers_import
    WHERE pm.id IS NULL
"""

_MANUAL_SOURCE_JOIN = """
    LEFT JOIN manual_games mg ON mg.id = {t}.manual_game_id
    WHERE mg.superseded_by_game_id IS NULL OR mg.pair_prefers_import
"""


def _per_innings(view: str, synced_table: str, manual_table: str,
                 synced_cols: str, manual_cols: str, *,
                 filtered: bool = True, synced_where: str = "",
                 excluded_by: tuple[str, ...] = (), extra_cols: dict | None = None) -> str:
    """One per-innings view, with the source rule or without it.

    `filtered=False` is what DOWNGRADE emits — the same column list with the
    joins removed, so undoing 287 leaves nothing referencing `stats_source`
    and the column can actually be dropped.

    `excluded_by` names the player id columns whose club can leave the row's
    match out of its figures (migration 401, `game_stat_exclusions`). Empty
    for the `v_card_*` copies the scorecard reads, which show the match whole.
    """
    synced_tail = _SYNCED_SOURCE_JOIN.format(t="t") if filtered else "\n"
    manual_tail = _MANUAL_SOURCE_JOIN.format(t="t") if filtered else "\n"
    synced_extra = [synced_where] if (filtered and synced_where) else []
    manual_extra: list[str] = []
    if filtered and excluded_by:
        cols = tuple(f"t.{c}" for c in excluded_by)
        synced_extra.append(_sx_kept("t.game_id", *cols))
        manual_extra.append(_sx_kept("t.manual_game_id", *cols))
    if synced_extra:
        synced_tail = synced_tail.rstrip("\n") + "".join(f"\n      AND {w}" for w in synced_extra) + "\n"
    if manual_extra:
        # The source rule is an OR, so it is bracketed before anything is ANDed onto it.
        manual_tail = (manual_tail.replace("WHERE mg.superseded_by_game_id IS NULL OR mg.pair_prefers_import",
                                           "WHERE (mg.superseded_by_game_id IS NULL OR mg.pair_prefers_import)")
                       .rstrip("\n") + "".join(f"\n      AND {w}" for w in manual_extra) + "\n")
    if extra_cols:
        # Appended LAST: CREATE OR REPLACE VIEW can only add columns at the end.
        synced_cols, manual_cols = synced_cols + extra_cols["synced"], manual_cols + extra_cols["manual"]
    return (
        f"CREATE OR REPLACE VIEW {view} AS\n"
        f"    SELECT {synced_cols}\n"
        f"    FROM {synced_table} t"
        + synced_tail
        + "    UNION ALL\n"
        f"    SELECT {manual_cols}\n"
        f"    FROM {manual_table} t"
        + manual_tail
    )




_PER_INNINGS_SPECS = (
    (
        "v_effective_batting_innings", "batting_innings", "manual_batting_innings",
        "t.id, t.game_id, t.player_id, t.innings_number, t.runs, t.balls, "
        "t.fours, t.sixes, t.strike_rate, t.dismissal_type, t.not_out, "
        "t.batting_position, t.did_not_bat, 'api'::text AS source, t.caught_behind",
        "t.id, t.manual_game_id AS game_id, t.player_id, t.innings_number, "
        "t.runs, t.balls, t.fours, t.sixes, t.strike_rate, t.dismissal_type, "
        "t.not_out, t.batting_position, t.did_not_bat, 'manual'::text AS source, "
        # Migration 291 gave manual_batting_innings its own caught_behind, and
        # this module re-issues the view LAST in the lifespan — selecting NULL
        # here would silently revert that feature on every boot.
        "t.caught_behind",
    ),
    (
        "v_effective_bowling_spells", "bowling_spells", "manual_bowling_spells",
        "t.id, t.game_id, t.player_id, t.innings_number, t.overs, t.maidens, "
        "t.runs, t.wickets, t.wides, t.no_balls, t.economy, 'api'::text AS source",
        "t.id, t.manual_game_id AS game_id, t.player_id, t.innings_number, "
        "t.overs, t.maidens, t.runs, t.wickets, t.wides, t.no_balls, t.economy, "
        "'manual'::text AS source",
    ),
    (
        "v_effective_fielding_stats", "fielding_stats", "manual_fielding_stats",
        "t.id, t.game_id, t.player_id, t.catches, t.catches_wk, t.run_outs, "
        "t.stumpings, 'api'::text AS source, t.player_name",
        "t.id, t.manual_game_id AS game_id, t.player_id, t.catches, "
        "t.catches_wk, t.run_outs, t.stumpings, 'manual'::text AS source, "
        "t.player_name",
    ),
    (
        "v_effective_fall_of_wickets", "fall_of_wickets", "manual_fall_of_wickets",
        "t.id, t.game_id, t.innings_number, t.wicket_number, t.score_at_fall, "
        "t.overs_at_fall, t.player_id, t.batter_name, 'api'::text AS source",
        "t.id, t.manual_game_id AS game_id, t.innings_number, t.wicket_number, "
        "t.score_at_fall, t.overs_at_fall, t.player_id, t.batter_name, "
        "'manual'::text AS source",
    ),
    (
        "v_effective_partnerships", "partnerships", "manual_partnerships",
        "t.id, t.game_id, t.innings_number, t.wicket_number, t.batter1_id, "
        "t.batter2_id, t.runs, t.balls, t.batter1_runs, t.batter2_runs, "
        "t.is_club_innings, 'api'::text AS source, t.batter1_name, t.batter2_name, "
        # Migration 389 (services/stand_breaks_ddl): a stand no wicket ended. Appended LAST, since
        # CREATE OR REPLACE VIEW can only add columns at the end; main.py's early copy matches.
        "t.is_unbroken",
        "t.id, t.manual_game_id AS game_id, t.innings_number, t.wicket_number, "
        "t.batter1_id, t.batter2_id, t.runs, t.balls, t.batter1_runs, "
        "t.batter2_runs, t.is_club_innings, 'manual'::text AS source, "
        "t.batter1_name, t.batter2_name, t.is_unbroken",
    ),
    (
        "v_effective_bowler_wickets", "bowler_wickets", "manual_bowler_wickets",
        "t.id, t.game_id, t.innings_number, t.bowler_id, t.fielder_id, "
        "t.batter_name, t.batter_position, t.batter_runs, t.batter_balls, "
        "t.dismissal_type, t.caught_behind, 'api'::text AS source",
        "t.id, t.manual_game_id AS game_id, t.innings_number, t.bowler_id, "
        "t.fielder_id, t.batter_name, t.batter_position, t.batter_runs, "
        "t.batter_balls, t.dismissal_type, t.caught_behind, 'manual'::text AS source",
    ),
)

# WHOSE CLUB CAN LEAVE EACH VIEW'S ROWS OUT (migration 401, services/stat_exclusions.py). The player
# the row belongs to: the batter, the bowler, the fielder, the batter who fell, either batter in a
# stand, the bowler or fielder behind a wicket. A row of the other club's on the same match has a
# player of theirs and stays.
_EXCLUDED_BY: dict[str, tuple[str, ...]] = {
    "v_effective_batting_innings": ("player_id",),
    "v_effective_bowling_spells": ("player_id",),
    "v_effective_fielding_stats": ("player_id",),
    "v_effective_fall_of_wickets": ("player_id",),
    "v_effective_partnerships": ("batter1_id", "batter2_id"),
    "v_effective_bowler_wickets": ("bowler_id", "fielder_id"),
}

PER_INNINGS_VIEWS: tuple[str, ...] = tuple(
    _per_innings(*spec, synced_where=_KEEPS_FIELDING if spec[0] == "v_effective_fielding_stats" else "",
                 excluded_by=_EXCLUDED_BY.get(spec[0], ()),
                 extra_cols=_SUB_ONLY_COL if spec[0] == "v_effective_fielding_stats" else None)
    for spec in _PER_INNINGS_SPECS)
PER_INNINGS_ORIGINALS: tuple[str, ...] = tuple(
    _per_innings(*spec, filtered=False) for spec in _PER_INNINGS_SPECS)

# THE SCORECARD SHOWS AN EXCLUDED MATCH WHOLE. Its fall of wickets and partnerships are read
# through views (an uploaded card has them too), and the effective views above now leave out the
# rows of a match the club excluded, so the card reads these copies: the same definition, the same
# source rule, without the exclusion. Built from the same spec, so the two cannot drift.
CARD_VIEWS: tuple[str, ...] = tuple(
    _per_innings(spec[0].replace("v_effective_", "v_card_"), *spec[1:])
    for spec in _PER_INNINGS_SPECS
    if spec[0] in ("v_effective_fall_of_wickets", "v_effective_partnerships"))

STATEMENTS = STATEMENTS + PER_INNINGS_VIEWS + CARD_VIEWS

# "CA's status says this fixture did not happen", written once in services/game_status.py
# (an ABANDONED game with play in it still counts) and dropped into the views here. Only the
# live definitions carry these placeholders; DOWNGRADE keeps the older text on purpose.
from app.services.game_status import abandoned_without_play_sql as _awp  # noqa: E402
from app.services.game_status import looks_unplayed_sql as _lus  # noqa: E402

STATEMENTS = tuple(
    st.replace("__EMPTY_eg__", _lus("eg"))
      .replace("__OFF_g__", _awp("g.status", "g.id"))
      .replace("__OFF_xg__", _awp("xg.status", "xg.id"))
      .replace("__OFF_ag__", _awp("ag.status", "ag.game_id"))
    for st in STATEMENTS
)

# NOTHING MARKS A SEASON ANY MORE. The earlier rule set
# `seasons.stats_source = 'cricketstatz'` for every season holding an imported
# match, which hid that season's whole synced side — and with it every match
# Cricket Australia had and CricketStatz did not. The pairing replaces it, so
# there is no backfill here and no statement writing that column. Rows already
# carrying a value are left exactly as they are: nothing reads them, and
# destroying a club's own earlier choice to tidy up would be its own bug.

_DROP_PAIR: tuple[str, ...] = (
    # Reads import_authoritative, pair_prefers_import and review_choice, so it goes first. The
    # DOWNGRADE views above reference nothing of it.
    "DROP VIEW IF EXISTS v_club_sourced_seasons",
    "DROP INDEX IF EXISTS ix_manual_games_chosen_pair",
    "DROP INDEX IF EXISTS uq_manual_games_superseded_by_game",
    "ALTER TABLE manual_games DROP CONSTRAINT IF EXISTS "
    "fk_manual_games_superseded_by_game",
    "ALTER TABLE manual_games DROP COLUMN IF EXISTS pair_prefers_import",
    "ALTER TABLE manual_games DROP COLUMN IF EXISTS superseded_by_game_id",
    # The overwrite-import lock and per-season re-source flag. The DOWNGRADE
    # views above are the pre-pairing ones, which reference neither, so both
    # drop cleanly here.
    "ALTER TABLE manual_games DROP COLUMN IF EXISTS pairing_locked",
    "DROP INDEX IF EXISTS ix_seasons_import_authoritative",
    "ALTER TABLE seasons DROP COLUMN IF EXISTS import_authoritative",
)

# The views have to stop reading the pair columns BEFORE they can be dropped,
# so the originals go back first and the drops come last. Found by running it:
# dropping first fails while six views still reference them.
DOWNGRADE: tuple[str, ...] = PER_INNINGS_ORIGINALS + (
    """CREATE OR REPLACE VIEW v_effective_games AS
    SELECT
        g.id, g.grade_id, g.played_at, g.home_team, g.away_team,
        g.home_club, g.away_club, g.opp_org_id, g.opp_club_name,
        g.result, g.winning_team, g.is_final,
        g.raw_payload, g.venue, g.match_format,
        'api'::text AS source,
        g.home_org_id, g.away_org_id,
        gr.season_id AS season_id,
        s.organisation_id AS organisation_id,
        g.status AS status
    FROM games g
    LEFT JOIN grades gr ON gr.id = g.grade_id
    LEFT JOIN seasons s ON s.id = gr.season_id
    UNION ALL
    SELECT
        mg.id, mg.grade_id, mg.played_at, mg.home_team, mg.away_team,
        NULL::text AS home_club,
        NULL::text AS away_club,
        NULL::text AS opp_org_id,
        mg.opposition AS opp_club_name,
        mg.result, mg.winning_team, mg.is_final,
        NULL::jsonb AS raw_payload,
        mg.venue, mg.match_format,
        'manual'::text AS source,
        NULL::uuid AS home_org_id,
        NULL::uuid AS away_org_id,
        mg.season_id AS season_id,
        mg.organisation_id AS organisation_id,
        NULL::text AS status
    FROM manual_games mg""",
    """CREATE OR REPLACE VIEW v_effective_player_season_stats AS
    SELECT
        player_id, season_id,
        NULL::uuid AS grade_id,
        'api'::text AS source,
        -- Abandoned and cancelled fixtures the player was named in but
        -- never actually played come off CA's own counter. See the
        -- migration docstring for why they are in it in the first place.
        GREATEST(matches - COALESCE(unplayed.unplayed_matches, 0), 0) AS matches,
        batting_innings, runs, not_outs, balls_faced,
        fifties, hundreds, ducks,
        high_score, is_hs_not_out, batting_average, batting_strike_rate,
        fours, sixes, batting_minutes,
        bowling_innings, wickets, overs, bowling_balls, runs_conceded, maidens,
        bowling_economy, bowling_average, bowling_strike_rate,
        best_bowling_wickets, best_bowling_figures, five_wicket_innings,
        wides, no_balls,
        catches, catches_wk, catches_non_wk, run_outs,
        assisted_run_outs, unassisted_run_outs, stumpings,
        NULL::text AS grade_label
    FROM player_season_stats pss
    LEFT JOIN (
        -- One row per (player, season): how many abandoned or cancelled
        -- fixtures that player was NAMED in and recorded nothing at all in.
        -- Named-but-nothing-recorded is the whole test. A game abandoned
        -- after play started leaves real batting/bowling/fielding rows behind
        -- and the club counts it as played, so it must stay counted; a washout
        -- leaves a team sheet and nothing else, and that is the one CA counts
        -- and the club does not.
        SELECT
            ga.player_id AS unplayed_player_id,
            gr.season_id AS unplayed_season_id,
            COUNT(DISTINCT ga.game_id)::integer AS unplayed_matches
        FROM game_appearances ga
        JOIN games g ON g.id = ga.game_id
        JOIN grades gr ON gr.id = g.grade_id
        WHERE g.status IN ('ABANDONED', 'CANCELLED')
          AND NOT EXISTS (
              SELECT 1 FROM batting_innings bi
              WHERE bi.game_id = ga.game_id AND bi.player_id = ga.player_id
          )
          AND NOT EXISTS (
              SELECT 1 FROM bowling_spells bs
              WHERE bs.game_id = ga.game_id AND bs.player_id = ga.player_id
          )
          AND NOT EXISTS (
              SELECT 1 FROM fielding_stats fs
              WHERE fs.game_id = ga.game_id AND fs.player_id = ga.player_id
          )
        GROUP BY ga.player_id, gr.season_id
    ) unplayed
        ON unplayed.unplayed_player_id = pss.player_id
       AND unplayed.unplayed_season_id = pss.season_id
    -- Only surface a season-stats row when its season belongs to the same
    -- organisation as the player. Filters out cross-club rows that CA's shared
    -- participant GUID lets a second club's sync attach to a player owned by
    -- the first club. NULL-org players are kept (can't be scoped).
    WHERE EXISTS (
        SELECT 1
        FROM players pl
        JOIN seasons s ON s.id = pss.season_id
        WHERE pl.id = pss.player_id
          AND (pl.organisation_id IS NULL OR pl.organisation_id = s.organisation_id)
    )

    UNION ALL

    SELECT
        player_id, season_id, grade_id,
        'manual_aggregate'::text AS source,
        games_played AS matches,
        batting_innings,
        batting_runs AS runs,
        batting_not_outs AS not_outs,
        batting_balls AS balls_faced,
        batting_fifties AS fifties,
        batting_hundreds AS hundreds,
        batting_ducks AS ducks,
        batting_high_score AS high_score,
        batting_high_score_not_out AS is_hs_not_out,
        NULL::numeric AS batting_average,
        NULL::numeric AS batting_strike_rate,
        batting_fours AS fours,
        batting_sixes AS sixes,
        NULL::integer AS batting_minutes,
        bowling_innings,
        bowling_wickets AS wickets,
        bowling_overs AS overs,
        bowling_balls,
        bowling_runs AS runs_conceded,
        bowling_maidens AS maidens,
        NULL::numeric AS bowling_economy,
        NULL::numeric AS bowling_average,
        NULL::numeric AS bowling_strike_rate,
        bowling_best_wickets AS best_bowling_wickets,
        bowling_best_figures AS best_bowling_figures,
        bowling_five_wicket_innings AS five_wicket_innings,
        bowling_wides AS wides,
        bowling_no_balls AS no_balls,
        fielding_catches AS catches,
        fielding_catches_wk AS catches_wk,
        GREATEST(fielding_catches - fielding_catches_wk, 0) AS catches_non_wk,
        fielding_run_outs AS run_outs,
        0 AS assisted_run_outs,
        fielding_run_outs AS unassisted_run_outs,
        fielding_stumpings AS stumpings,
        NULL::text AS grade_label
    FROM manual_season_adjustments

    UNION ALL

    -- Career-only adjustments (NULL season_id so they're invisible
    -- to season-keyed leaderboards but flow into career profile views).
    SELECT
        player_id,
        NULL::uuid AS season_id,
        NULL::uuid AS grade_id,
        'manual_career'::text AS source,
        games_played AS matches,
        batting_innings,
        batting_runs AS runs,
        batting_not_outs AS not_outs,
        batting_balls AS balls_faced,
        batting_fifties AS fifties,
        batting_hundreds AS hundreds,
        batting_ducks AS ducks,
        batting_high_score AS high_score,
        batting_high_score_not_out AS is_hs_not_out,
        NULL::numeric AS batting_average,
        NULL::numeric AS batting_strike_rate,
        batting_fours AS fours,
        batting_sixes AS sixes,
        NULL::integer AS batting_minutes,
        bowling_innings,
        bowling_wickets AS wickets,
        bowling_overs AS overs,
        bowling_balls,
        bowling_runs AS runs_conceded,
        bowling_maidens AS maidens,
        NULL::numeric AS bowling_economy,
        NULL::numeric AS bowling_average,
        NULL::numeric AS bowling_strike_rate,
        bowling_best_wickets AS best_bowling_wickets,
        bowling_best_figures AS best_bowling_figures,
        bowling_five_wicket_innings AS five_wicket_innings,
        0 AS wides,
        0 AS no_balls,
        fielding_catches AS catches,
        fielding_catches_wk AS catches_wk,
        GREATEST(fielding_catches - fielding_catches_wk, 0) AS catches_non_wk,
        fielding_run_outs AS run_outs,
        0 AS assisted_run_outs,
        fielding_run_outs AS unassisted_run_outs,
        fielding_stumpings AS stumpings,
        NULL::text AS grade_label
    FROM manual_career_adjustments

    UNION ALL

    -- Manual games rolled up per (player, season, grade) — unchanged
    -- from migration 037.
    SELECT
        mg_agg.player_id,
        mg_agg.season_id,
        mg_agg.grade_id,
        'manual_game'::text AS source,
        mg_agg.matches,
        mg_agg.batting_innings,
        mg_agg.runs,
        mg_agg.not_outs,
        mg_agg.balls_faced,
        mg_agg.fifties,
        mg_agg.hundreds,
        mg_agg.ducks,
        mg_agg.high_score,
        mg_agg.is_hs_not_out,
        NULL::numeric AS batting_average,
        NULL::numeric AS batting_strike_rate,
        mg_agg.fours,
        mg_agg.sixes,
        NULL::integer AS batting_minutes,
        mg_agg.bowling_innings,
        mg_agg.wickets,
        mg_agg.overs,
        mg_agg.bowling_balls,
        mg_agg.runs_conceded,
        mg_agg.maidens,
        NULL::numeric AS bowling_economy,
        NULL::numeric AS bowling_average,
        NULL::numeric AS bowling_strike_rate,
        mg_agg.best_bowling_wickets,
        mg_agg.best_bowling_figures,
        mg_agg.five_wicket_innings,
        mg_agg.wides,
        mg_agg.no_balls,
        mg_agg.catches,
        mg_agg.catches_wk,
        GREATEST(mg_agg.catches - mg_agg.catches_wk, 0) AS catches_non_wk,
        mg_agg.run_outs,
        0 AS assisted_run_outs,
        mg_agg.run_outs AS unassisted_run_outs,
        mg_agg.stumpings,
        NULL::text AS grade_label
    FROM (
        WITH player_games AS (
            SELECT mg.id AS manual_game_id, mg.season_id, mg.grade_id, mbi.player_id
            FROM manual_games mg JOIN manual_batting_innings mbi ON mbi.manual_game_id = mg.id
            UNION
            SELECT mg.id, mg.season_id, mg.grade_id, mbs.player_id
            FROM manual_games mg JOIN manual_bowling_spells mbs ON mbs.manual_game_id = mg.id
            UNION
            SELECT mg.id, mg.season_id, mg.grade_id, mfs.player_id
            FROM manual_games mg JOIN manual_fielding_stats mfs ON mfs.manual_game_id = mg.id
        )
        SELECT
            pg.player_id,
            pg.season_id,
            pg.grade_id,
            COUNT(DISTINCT pg.manual_game_id)::integer AS matches,
            COUNT(*) FILTER (WHERE mbi.id IS NOT NULL AND NOT mbi.did_not_bat)::integer AS batting_innings,
            COALESCE(SUM(mbi.runs) FILTER (WHERE NOT mbi.did_not_bat), 0)::integer AS runs,
            COUNT(*) FILTER (WHERE mbi.not_out)::integer AS not_outs,
            COALESCE(SUM(mbi.balls) FILTER (WHERE NOT mbi.did_not_bat), 0)::integer AS balls_faced,
            COUNT(*) FILTER (WHERE mbi.runs >= 50 AND mbi.runs < 100)::integer AS fifties,
            COUNT(*) FILTER (WHERE mbi.runs >= 100)::integer AS hundreds,
            COUNT(*) FILTER (WHERE mbi.runs = 0 AND NOT mbi.not_out AND NOT mbi.did_not_bat)::integer AS ducks,
            MAX(mbi.runs) FILTER (WHERE NOT mbi.did_not_bat) AS high_score,
            COALESCE(BOOL_OR(mbi.not_out) FILTER (
                WHERE mbi.runs = (
                    SELECT MAX(mbi2.runs)
                    FROM manual_batting_innings mbi2
                    JOIN manual_games mg2 ON mg2.id = mbi2.manual_game_id
                    WHERE mbi2.player_id = pg.player_id
                      AND mg2.season_id = pg.season_id
                      AND COALESCE(mg2.grade_id, '00000000-0000-0000-0000-000000000000'::uuid)
                          = COALESCE(pg.grade_id, '00000000-0000-0000-0000-000000000000'::uuid)
                      AND NOT mbi2.did_not_bat
                )
            ), false) AS is_hs_not_out,
            COALESCE(SUM(mbi.fours) FILTER (WHERE NOT mbi.did_not_bat), 0)::integer AS fours,
            COALESCE(SUM(mbi.sixes) FILTER (WHERE NOT mbi.did_not_bat), 0)::integer AS sixes,
            COUNT(*) FILTER (WHERE mbs.id IS NOT NULL)::integer AS bowling_innings,
            COALESCE(SUM(mbs.wickets), 0)::integer AS wickets,
            COALESCE(SUM(mbs.overs), 0)::numeric AS overs,
            COALESCE(SUM(FLOOR(mbs.overs)::integer * 6
                         + ((mbs.overs - FLOOR(mbs.overs)) * 10)::integer), 0)::integer AS bowling_balls,
            COALESCE(SUM(mbs.runs), 0)::integer AS runs_conceded,
            COALESCE(SUM(mbs.maidens), 0)::integer AS maidens,
            MAX(mbs.wickets) AS best_bowling_wickets,
            NULL::text AS best_bowling_figures,
            COUNT(*) FILTER (WHERE mbs.wickets >= 5)::integer AS five_wicket_innings,
            COALESCE(SUM(mbs.wides), 0)::integer AS wides,
            COALESCE(SUM(mbs.no_balls), 0)::integer AS no_balls,
            COALESCE(SUM(mfs.catches), 0)::integer AS catches,
            COALESCE(SUM(mfs.catches_wk), 0)::integer AS catches_wk,
            COALESCE(SUM(mfs.run_outs), 0)::integer AS run_outs,
            COALESCE(SUM(mfs.stumpings), 0)::integer AS stumpings
        FROM player_games pg
        LEFT JOIN manual_batting_innings mbi
            ON mbi.manual_game_id = pg.manual_game_id AND mbi.player_id = pg.player_id
        LEFT JOIN manual_bowling_spells mbs
            ON mbs.manual_game_id = pg.manual_game_id AND mbs.player_id = pg.player_id
        LEFT JOIN manual_fielding_stats mfs
            ON mfs.manual_game_id = pg.manual_game_id AND mfs.player_id = pg.player_id
        GROUP BY pg.player_id, pg.season_id, pg.grade_id
    ) mg_agg

    UNION ALL

    SELECT
        player_id, season_id,
        grade_id,
        'import'::text AS source,
        matches, batting_innings, runs, not_outs, balls_faced,
        fifties, hundreds, ducks,
        high_score, is_hs_not_out,
        NULL::numeric AS batting_average,
        NULL::numeric AS batting_strike_rate,
        fours, sixes,
        NULL::integer AS batting_minutes,
        bowling_innings, wickets, overs, bowling_balls, runs_conceded, maidens,
        NULL::numeric AS bowling_economy,
        NULL::numeric AS bowling_average,
        NULL::numeric AS bowling_strike_rate,
        best_bowling_wickets, best_bowling_figures, five_wicket_innings,
        wides, no_balls,
        catches, catches_wk,
        GREATEST(catches - catches_wk, 0) AS catches_non_wk,
        run_outs,
        0 AS assisted_run_outs,
        run_outs AS unassisted_run_outs,
        stumpings,
        grade_label
    FROM import_effective_deltas""",
    "DROP INDEX IF EXISTS ix_seasons_stats_source",
    "ALTER TABLE seasons DROP COLUMN IF EXISTS stats_source",
) + _DROP_PAIR


# ── the schema must actually match the code ──────────────────────────────────
# Cost a whole afternoon to find, so it is checked from now on. `stats_source`
# was set on 73 of a club's seasons and `v_effective_games` carried no clause
# to act on it — the marker was live, the view was not, and every screen
# counted both sources with nothing anywhere reporting a problem. The
# statements above apply cleanly when run by hand, so the DDL was never wrong;
# the boot path simply had not run them, and alembic's own version table said
# otherwise. A migration recorded as applied is not evidence that its effect is
# in the database.
# What each view's body must contain for the pairing to be in force. A
# migration recorded as applied is not evidence its effect is there — a live
# database once carried `stats_source` on 73 seasons with `v_effective_games`
# holding no clause to act on, and nothing anywhere reported it.
VERIFIED_VIEWS: tuple[tuple[str, str], ...] = (
    ("v_effective_games", "superseded_by_game_id"),
    ("v_effective_player_season_stats", "superseded_by_game_id"),
    ("v_effective_batting_innings", "superseded_by_game_id"),
    ("v_effective_bowling_spells", "superseded_by_game_id"),
    ("v_effective_fielding_stats", "superseded_by_game_id"),
    ("v_effective_fall_of_wickets", "superseded_by_game_id"),
    ("v_effective_partnerships", "superseded_by_game_id"),
    ("v_effective_bowler_wickets", "superseded_by_game_id"),
)


async def verify(conn) -> dict[str, bool]:
    """Which of the effective views actually carry their source clause.

    Read back out of `pg_get_viewdef`, so it reports what Postgres holds rather
    than what the code says it should. A view missing from the database at all
    reads as False rather than raising — a boot check must report, never be the
    thing that stops the app.
    """
    from sqlalchemy import text as _text

    found: dict[str, bool] = {}
    for view, needle in VERIFIED_VIEWS:
        try:
            body = (await conn.execute(_text(
                "SELECT pg_get_viewdef(to_regclass(:v))"), {"v": view})).scalar()
        except Exception:
            body = None
        found[view] = bool(body) and needle in body
    return found
