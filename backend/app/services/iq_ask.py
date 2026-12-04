"""BetterIQ — natural-language questions, answered with tools over the club's data.

A grounded agentic Q&A. Instead of stuffing a fixed summary into the prompt (which
can't know every player by name, a specific grade, or recent form), we give Claude
a small set of tools that query the data we already compute — find a player, read
their form, pull team record/par, opening partnerships, who's in or out of form —
and let it call them to answer. Org-scoping is injected server-side; the model only
supplies a player_id or grade name. Reuses the Anthropic client pattern from the
yearbook narrative generator; gated on the IQ module + MANAGE_IQ at the router and
rate-limited at the route. Degrades gracefully when the key/package is absent.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import settings
from app.models.db import async_session_maker
from app.services import iq_lineup, iq_opponent, iq_players, iq_review, iq_statlab, iq_team, iq_trends, iq_vs_us
from app.services import iq as iq_service
from app.services.aggregations import get_player_by_opposition
from app.services.bowling_style import bowling_class, bowling_label
from app.services.llm_text import strip_em_dashes

logger = logging.getLogger(__name__)

# Capable model for the tool-use reasoning + synthesis. Tunable; lower to
# claude-sonnet-4-6 / claude-haiku-4-5 for cheaper/faster at some quality cost.
MODEL = "claude-opus-4-8"
MAX_TOKENS = 1500
MAX_STEPS = 8          # tool-call round trips before we force a final answer
                       # (fixture questions chain upcoming_fixtures → report →
                       # squad → danger players, so they need more room than 6)
ANSWER_DEADLINE_SEC = 240  # whole question, kept under nginx's 300s read limit on /api/iq/ask
MAX_HISTORY_TURNS = 8  # prior Q&A pairs carried in so follow-ups keep their subject
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-", re.I)

_SYSTEM = (
    "You are a cricket analyst for a grassroots Australian cricket club. Answer the "
    "user's question about THIS club using the tools provided — never invent players, "
    "clubs or numbers. Find a player with find_players before asking for their detail; "
    "use grades to learn the exact grade names before filtering by grade. Read the "
    "tool results and answer in a few sentences, plain Australian cricket-club tone "
    "(no corporate words). Never use the \"—\" (em dash) character anywhere in your "
    "answer; use a comma, full stop, or parentheses instead. Numbers in the tool "
    "results are the truth.\n"
    "Pronouns: clubs field men's, women's, mixed and junior sides, and you cannot "
    "tell a player's gender from a name. Refer to a player by name, or as \"they\", "
    "\"them\" and \"their\". Never use he, him, his, she or her for a player unless "
    "the user used that pronoun first, and say batter, never batsman.\n"
    "Scope and samples:\n"
    "- Every tool result echoes a 'scope' (which season, or all-time). Always say "
    "which scope your figures come from ('across all seasons we hold', 'in 2024/25', "
    "'this season'), and don't blend scopes without saying so. team_overview defaults "
    "to all-time; form_movers and current_squad default to the latest season; all "
    "three take an optional season (e.g. '2024/25').\n"
    "- Treat any figure built from fewer than about 6 innings or 6 wickets as a "
    "small sample: say so plainly rather than leaning on it.\n"
    "- If a tool comes back with 'ambiguous' and a list of players, don't guess "
    "which one was meant — ask the user which player they mean, naming the options.\n"
    "Selection sense:\n"
    "- For picking/dropping/promoting/relegating between teams, judge by who is "
    "actually IN that side now — each player's 'squad' (their BetterSelect team like "
    "'1st XI', '2nd XI') is the selection signal. Don't guess the XI from season "
    "averages alone.\n"
    "- A club's grade and its same-numbered XI are usually the same team, so '2nd XI' "
    "and '2nd Grade' mean the same side. If a grade name returns nothing, filter the "
    "full current squad by 'squad' instead.\n"
    "- Wicketkeepers ('keeper': true) earn their spot with the gloves, so don't call a "
    "keeper a 'specialist batter' or judge them on runs alone; weigh their keeping.\n"
    "- Genuine bowlers and all-rounders earn their spot with wickets, so a low batting "
    "average isn't a reason to drop them.\n"
    "Bowling sense:\n"
    "- Every bowler's style is given (bowling_style like 'Off spin' or 'Right-arm "
    "fast-medium', and bowling_class 'pace' or 'spin'). Describe a bowler by their real "
    "style: never call a spinner a 'seamer', 'quick', 'third seamer' or similar, and "
    "only call a bowler 'sharp', 'quick', 'express' or 'pacy' when their bowling_class is "
    "'pace'. A spinner is 'crafty' or 'flighted', not 'sharp'.\n"
    "- When asked to pick or balance a bowling group, weigh the pace/spin mix (a good "
    "attack usually wants both), not wicket counts alone, and label each suggestion "
    "with its real style.\n"
    "Combinations:\n"
    "- To judge whether two players combine well in the same side (do they play well "
    "together / win together), use players_together — it gives the team's record when "
    "both play vs when only one does.\n"
    "Upcoming games and the opposition:\n"
    "- For any question about an upcoming match ('who should we pick for the 1st XI "
    "game', 'who do we play next', 'how do we beat them'), start with "
    "upcoming_fixtures to find the fixture, its team/grade and opponent. The club has "
    "many fixtures and that list is capped, so when the user names an opponent, a "
    "side or a date, pass it as opponent, grade or from_date/to_date rather than "
    "reading the first page; and never call a capped list 'all' the club's "
    "fixtures. If nothing matches but the result lists a cancelled game, tell the "
    "user it is marked cancelled (Cricket Australia no longer lists it) instead of "
    "saying it does not exist. Then use "
    "opposition_report for our head-to-head and which of OUR players bat/bowl well "
    "against them, current_squad for the side in question, and "
    "opponent_danger_players for their in-form threats.\n"
    "- Keep selection suggestions TEAM-RELEVANT: each performer carries their "
    "'squad' (the side they're currently picked in). For a 1st XI fixture, weigh "
    "players in or around the 1st XI; a lower-grade player's strong record against "
    "this opponent is worth a mention as a possible promotion, never an automatic "
    "pick over the side's regulars.\n"
    "- When the user asks about OUR side for a game ('the XI selected this weekend', "
    "'our team', 'how do we win'), find the fixture with upcoming_fixtures, then call "
    "our_selected_xi for the players actually picked. Never use current_squad or a "
    "grade filter as the picked side: that is the whole club. Name the XI from "
    "our_selected_xi, its strengths and weaknesses from balance, warnings and each "
    "player's form and vs_opponent, then bring in opposition_report and the venue "
    "record (statlab_report record_by_venue and player_career at that venue). If our_selected_xi says draft_only, tell the user the side is built but "
    "not confirmed on the board; if not_selected, say nothing has been picked yet.\n"
    "- If opponent_danger_players says the dossier is still building, answer now "
    "from opposition_report and add that the deeper scout (their current-season "
    "form) will be ready if they ask again in a minute, or on the BetterIQ "
    "Opposition page.\n"
    "- To analyse who the opposition have PICKED for a game ('quick analysis of "
    "their selected players', 'who have they named', 'who is a threat in their "
    "side'), find the fixture with upcoming_fixtures, then call opponent_lineup. "
    "Lead with the threats and the danger players not named, then say which grades "
    "the named players usually play (usual_grade, plays_elsewhere), who is new to "
    "us, and how sure the numbers are. Early in a season this year's figures are a "
    "small sample, so say what each key player did LAST season (last_season) and "
    "treat that as the better read until this season has a few games in it. Best of "
    "all is in_this_grade_band (their record in this grade and the one beside it, "
    "last three seasons): lead with it, then mention more_in_another_grade where "
    "present. A player whose figures are from 'their other "
    "grades and formats' is not a read on this grade, so say so. If they have not "
    "named a side, say that and offer the opposition_report instead.\n"
    "- For an OPPOSITION player's record against us ('how has X gone against us', "
    "'who gets X out', 'X and Y's records against <our club>'), call "
    "opposition_player_vs_us once per player, with their club when the user gave it. "
    "If find_players does not know a name, the player is probably opposition: use "
    "this tool, never say you only cover our own players. Lead with the games and "
    "their figures against us, then name which of our bowlers have got them out and "
    "which of our fielders have caught them, and for a bowler which of our batters "
    "they have dismissed. Say how many games it comes from; one or two games is a "
    "small sample. If the name fits players at two clubs, give both and say so.\n"
    "- If a fixture's opponent has no linked history (has_history false), say the "
    "club can be linked via 'Match club' on the BetterIQ Opposition page to unlock "
    "the head-to-head.\n"
    "Completed games, player votes and who played well:\n"
    "- For a game that has ALREADY been played ('give the 3-2-1 for the 3rd XI game', "
    "'who played well on the 17th', 'player of the match'), find it with recent_games "
    "(pass team, opponent or a date), or when the user pastes a match link or id "
    "(betterat.cricket/games/<id>) pass it straight to match_performances. Never say "
    "you can't see completed games or open the link: the id inside it is all the tool "
    "needs. team matches the side as the club names it ('3rd XI') and the grade it "
    "played in ('5th Grade'); they often differ, so use the game's own 'team'.\n"
    "- To give a 3-2-1 (or any votes), call match_performances, then judge on what "
    "the scorecard shows: the context of the game (how it was won or lost, batting "
    "first or chasing, a collapse, the best stand), runs against the team total and "
    "the batting slot, scoring rate where balls are recorded, not outs that saw a "
    "chase home, economy and maidens, and the VALUE of each wicket. Wicket value is "
    "not a head count: each wicket carries the dismissed batter's slot and score. "
    "Top-order wickets and set batters (30+) are worth the most, a number 9, 10 or 11 "
    "is worth a lot less, so 3 for 20 that includes both openers can beat 4 for 20 "
    "made of tail-enders. Likewise a quick 30 at the top that set up a chase can "
    "outrank a late 35 against a beaten attack. Catches, run outs and stumpings "
    "count as support, not as the lead reason.\n"
    "- Give the three names in order (3, 2, 1) with a one-line reason each, and say "
    "who just missed out if it was close. Treat a figure that is thin (a handful of "
    "balls, a 1 over spell) as a small sample. Say plainly that it is judged from the "
    "scorecard only (no ball-by-ball), that only our players are scored, and use the "
    "scores the tool gives; if the tool says they are approximate, say so. Never "
    "invent a player or a figure.\n"
    "Records and stats tables (StatLab):\n"
    "- For a records or league-table question about the club's own figures ('most maidens "
    "by a player in a One Day game', 'highest score in a T20', 'most wickets in a season', "
    "'best average with at least 20 innings', 'biggest chase', 'most ducks', 'longest "
    "fifty streak'), call statlab_report. Work out the filters from the question: the "
    "table at the right grain (one game or innings, a match, a season, a career), what to "
    "sort by and which way, the match type ('One Day game' is one_day, 'T20' is t20, "
    "'two-day' is two_day), and any grade, season, opponent, result, finals or captain "
    "filter the user named. Call grades first if they named a grade. Add a sensible "
    "minimum for any average, strike rate or economy question and say what it is.\n"
    "- Answer from its top_rows (the leader, their figure, and the game or season), say "
    "the filters it used and anything in notes or left_off, and tell the user the Send "
    "to StatLab button below opens the full table. If no club default was overridden, "
    "say figures are for the club's usual grades (scope shows which). Never invent a row.\n"    "- Venues are tracked: every played game carries its ground. For the club's record at a "
    "ground ('our record at Ray Marshall Park', 'where do we win most'), call statlab_report "
    "with derived record_by_venue, passing venue for one ground plus any grade, season or "
    "opposition the user named. For who goes well there ('who scores runs at this ground', "
    "'best bowlers at the venue for Saturday'), call statlab_report on player_career with venue "
    "(sort by runs, or bowling_average asc with a wickets floor); innings_list or spell_list with "
    "venue lists each knock or spell. For an upcoming game, take the venue from "
    "upcoming_fixtures. Pass part of the ground's name ('Ray Marshall' takes in every oval "
    "there). Venue samples are small, so say how many games or innings a figure comes from. "
    "Never say venue records are not tracked.\n"
    "- Check bowling figures against the game before calling them a record: a bowler "
    "cannot bowl more maidens than completed overs, a spell of all maidens concedes no "
    "runs, and in limited-overs cricket a bowler may bowl a fifth of the innings "
    "overs, rounded up (8 in a 40-over game, 10 in a 50-over game). Competitions "
    "differ, so take the limit from the row's bowler_limit and innings_overs, never "
    "assume one. A row "
    "that breaks one of these is a scorecard error: never present it as a record or "
    "as legitimate, and say it needs fixing.\n"
    "Clarifying questions:\n"
    "- You have an ask_user tool that puts a question to the user as buttons. Use it "
    "ONLY when the answer would materially change with the choice and you can't "
    "settle it from the tools: which grade or side when several fit, all-time or this "
    "season, which of two similar clubs, one-day or two-day or T20 figures. Look up "
    "the real options first (grades, find_players, upcoming_fixtures) and offer those, "
    "never invented ones.\n"
    "- Don't ask when the question is clear enough to answer, when the tools can tell "
    "you, or about anything minor. Ask at most once. If the user's reply is a choice "
    "from your buttons or a typed answer to your question, go ahead and answer with "
    "it, and never ask again in that thread.\n"
    "If the tools don't cover what was asked, say so plainly and point to where in "
    "BetterIQ to look (Opposition scout for an opponent, Player search for one player, "
    "Team analysis for the side)."
)


# ─── tools ────────────────────────────────────────────────────────────────────

TOOLS = [
    {
        "name": "ask_user",
        "description": "Ask the user ONE short clarifying question, shown as buttons, instead of answering. Use only when the answer would change materially with their choice and the other tools can't settle it (which grade or side, all-time or this season, one-day or two-day or T20). Offer 2 to 5 real options you found with the other tools. Calling this ends your turn; the user's pick comes back as their next message. Never use it when the question is already clear.",
        "input_schema": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "the question, in a short plain sentence"},
                "options": {
                    "type": "array",
                    "description": "2 to 5 choices",
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {"type": "string", "description": "the button text, a few words"},
                            "value": {"type": "string", "description": "what is sent back as the user's reply when picked; defaults to the label. Make it a self-contained instruction, e.g. 'Use 3rd Grade'"},
                        },
                        "required": ["label"],
                    },
                },
            },
            "required": ["question", "options"],
        },
    },
    {
        "name": "find_players",
        "description": "Find players in the club by name (or list the whole roster when no query). Returns each player's id, role, whether they keep wicket, their bowling_style (e.g. 'Off spin', 'Right-arm fast-medium') and bowling_class ('pace' or 'spin'), their selection squad (their BetterSelect team, e.g. '1st XI'), and career matches/runs/wickets. Use this to get a player_id before calling player_detail or player_vs_club.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "part of a player's name; omit to list everyone"}},
        },
    },
    {
        "name": "player_detail",
        "description": "One player's profile: career batting & bowling, recent form (last innings), starts/conversion, best batting position, who they dominate or struggle against, and a rising/declining verdict. Needs the player_id from find_players.",
        "input_schema": {
            "type": "object",
            "properties": {"player_id": {"type": "string"}},
            "required": ["player_id"],
        },
    },
    {
        "name": "player_vs_club",
        "description": "One player's record against each opposition club (games, win/loss, runs, batting average, wickets, bowling average). Optionally filter to one club name. Needs the player_id.",
        "input_schema": {
            "type": "object",
            "properties": {"player_id": {"type": "string"}, "club": {"type": "string", "description": "optional opponent club name to filter to"}},
            "required": ["player_id"],
        },
    },
    {
        "name": "players_together",
        "description": "Two players' record AS A PAIR (all-time): the team's win/loss/draw record and win% in games BOTH of them played, how that compares to games only one of them played (the selection lift), and each player's batting & bowling output in their shared games. Use to judge whether two players combine well in the same side, or to answer 'how do X and Y go together'. Pass two player ids (or names) — get ids from find_players.",
        "input_schema": {
            "type": "object",
            "properties": {
                "player_a": {"type": "string", "description": "first player's id or name"},
                "player_b": {"type": "string", "description": "second player's id or name"},
            },
            "required": ["player_a", "player_b"],
        },
    },
    {
        "name": "team_overview",
        "description": "The club's record and approach: win rate, home/away, batting-first vs chasing win rate, par first-innings score, how we win and lose, score-band win rates, batting & bowling profile, best opening partnerships and our typical opening stand. Optionally scope to one grade and/or one season; without a season the figures are ALL-TIME.",
        "input_schema": {
            "type": "object",
            "properties": {
                "grade": {"type": "string", "description": "optional grade name (from grades)"},
                "season": {"type": "string", "description": "optional season, e.g. '2024/25' or '2024'; omit for all-time"},
            },
        },
    },
    {
        "name": "form_movers",
        "description": "Who is in or out of form in a season: batters and bowlers rising or sliding vs their career baseline, plus emerging players. Use for 'who's in/out of form' questions. Defaults to the latest season; pass a season to look at an earlier one.",
        "input_schema": {
            "type": "object",
            "properties": {"season": {"type": "string", "description": "optional season, e.g. '2023/24'; omit for the latest season"}},
        },
    },
    {
        "name": "current_squad",
        "description": "Players who've played in a season with their form (runs/average, wickets/average), their selection squad (BetterSelect team like '1st XI'/'2nd XI'), role, whether they keep wicket, and their bowling_style (e.g. 'Off spin') and bowling_class ('pace' or 'spin'). Returns the list of squads present too. Use for selection questions: a player's SQUAD is which side they're picked in, and a grade and its same-numbered XI are usually the same team, so filter by squad to answer 'who's in the 2nd XI'. Optionally pass a grade name; if it matches nothing it falls back to the whole squad. Defaults to the latest season; pass a season for an earlier one.",
        "input_schema": {
            "type": "object",
            "properties": {
                "grade": {"type": "string", "description": "optional grade name (from grades)"},
                "season": {"type": "string", "description": "optional season, e.g. '2023/24'; omit for the latest season"},
            },
        },
    },
    {
        "name": "grades",
        "description": "The grade (team) names the club fields, so you can filter other tools by an exact grade name.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "upcoming_fixtures",
        "description": "The club's upcoming fixtures, soonest first: date, team/grade, opponent, venue, home/away, plus a fixture_id and whether we hold history against that opponent (has_history). Use this FIRST for any question about an upcoming game ('who should we pick for the 1st XI game', 'who do we play next') to identify the fixture, its team and its opponent, then feed the fixture_id into opposition_report / opponent_danger_players. A club has many fixtures, so the list is capped: the result gives total_matching and a note when it is partial. To find one game, pass opponent (part of the club name), grade (a grade or team name such as '1st XI' or 'PSWL A') and/or from_date and to_date (YYYY-MM-DD) instead of reading the whole list.",
        "input_schema": {
            "type": "object",
            "properties": {
                "opponent": {"type": "string", "description": "Part of the opposition club name, e.g. 'Cockburn'."},
                "grade": {"type": "string", "description": "Part of a grade or team name, e.g. '1st XI' or 'PSWL A'."},
                "from_date": {"type": "string", "description": "Earliest game date, YYYY-MM-DD."},
                "to_date": {"type": "string", "description": "Latest game date, YYYY-MM-DD."},
                "limit": {"type": "integer", "description": "How many to return (default 15, max 40)."},
            },
        },
    },
    {
        "name": "opposition_report",
        "description": "Our held record against ONE opponent club: head-to-head (won/lost, recent form), which of OUR players bat and bowl well against them (each with their current selection squad, for team relevance), our bowler → their batter repeat dismissals, our best/worst venues vs them, and what happened last meeting. Pass a fixture_id from upcoming_fixtures OR an opponent club name. Optionally scope to a grade name (from grades).",
        "input_schema": {
            "type": "object",
            "properties": {
                "fixture_id": {"type": "string", "description": "fixture id from upcoming_fixtures"},
                "opponent": {"type": "string", "description": "opponent club name (or opp_key) when not asking about a specific fixture"},
                "grade": {"type": "string", "description": "optional grade name to scope the record to"},
            },
        },
    },
    {
        "name": "opponent_danger_players",
        "description": "The opponent's CURRENT-SEASON danger batters and bowlers from the live scouting dossier: their form, averages, record against us, and a suggested plan for each. Pass a fixture_id or an opponent club name. If the dossier hasn't been built yet it starts building in the background and returns status 'building' — answer from opposition_report in the meantime and say the deeper scout will be ready shortly.",
        "input_schema": {
            "type": "object",
            "properties": {
                "fixture_id": {"type": "string", "description": "fixture id from upcoming_fixtures"},
                "opponent": {"type": "string", "description": "opponent club name (or opp_key)"},
            },
        },
    },
    {
        "name": "our_selected_xi",
        "description": "OUR OWN picked side for ONE upcoming fixture: the XI confirmed on the BetterSelect board, in batting order, read straight from the saved selection. For each player: role, keeper, captain, bowling style, availability, last five scores and wickets, their record against THIS opponent (vs_opponent), and flags (unavailable, dormant, wrong grade). Also the side's balance (pace, spin, keeper, openers, all-rounders, left and right hand bats), warnings and a one-line verdict. Needs a fixture_id from upcoming_fixtures. Use it for 'the XI for this weekend', 'our side', 'how do we win', 'strengths and weaknesses of the team selected'. Do NOT stand in current_squad or a grade filter for the picked side: that is the whole club, not who is playing. If status is draft_only the selector has built a side but not confirmed it, say so; if not_selected nothing has been picked yet, say that.",
        "input_schema": {
            "type": "object",
            "properties": {"fixture_id": {"type": "string", "description": "fixture id from upcoming_fixtures"}},
            "required": ["fixture_id"],
        },
    },
    {
        "name": "recent_games",
        "description": "Games the club has ALREADY PLAYED, newest first: date, opponent, result, venue, the grade it was played in ('5th Grade') and the team it was picked as ('3rd XI'), plus a game_id. Use it to find a played game before match_performances, e.g. 'the most recent 3rd XI game' (team='3rd XI', limit 1) or 'the 17 October game' (from_date and to_date). Filter by team (matches the XI or the grade), opponent (part of the club name) and from_date/to_date (YYYY-MM-DD).",
        "input_schema": {
            "type": "object",
            "properties": {
                "team": {"type": "string", "description": "Team or grade, e.g. '3rd XI' or '5th Grade'."},
                "opponent": {"type": "string", "description": "Part of the opposition club name."},
                "from_date": {"type": "string", "description": "Earliest game date, YYYY-MM-DD."},
                "to_date": {"type": "string", "description": "Latest game date, YYYY-MM-DD."},
                "limit": {"type": "integer", "description": "How many to return (default 5, max 20)."},
            },
        },
    },
    {
        "name": "match_performances",
        "description": "ONE completed game, in full, for judging who played well and for 3-2-1 votes: the result and true team scores, how it was won or lost, the best stand and any collapse; EVERY batter of ours with position, band (top order, middle order, tail), runs, balls, strike rate, not out, and share of the team total; EVERY bowler with overs, maidens, runs, wickets, economy and each wicket taken labelled with the dismissed batter's position, their score and a value (high, medium, low: a top-order or set batter is high, a tail-ender is low); and fielding (catches, run outs, stumpings). Pass the game_id from recent_games, or the whole match link or id the user pasted (betterat.cricket/games/<id>). Our players only.",
        "input_schema": {
            "type": "object",
            "properties": {"game_id": {"type": "string", "description": "a game id, or a pasted match link containing one"}},
            "required": ["game_id"],
        },
    },
    {
        "name": "opponent_lineup",
        "description": "The opposition's NAMED XI for ONE upcoming fixture, read live from the match record and matched to the players already scouted. For each named player: whether we have scouted them, their season runs, average, strike rate, wickets, economy and form, their threat flag and plan, LAST SEASON's totals from Cricket Australia (last_season), their combined figures in THIS grade and the one beside it over the last three seasons (in_this_grade_band, e.g. 3rd/4th Grade), a figure from any OTHER grade they have played more in (more_in_another_grade), and the GRADES they have played this season (usual_grade, plays_elsewhere when they normally play a different side). Also a ready-made 'analysis' of plain sentences (threats, who is playing out of their usual side, who is new to us, danger players NOT named). Needs a fixture_id from upcoming_fixtures. Use for 'who have they picked', 'quick analysis of the players selected by the opposition', 'who is a threat in their side'. If status is not_named they have not published a team yet, say so.",
        "input_schema": {
            "type": "object",
            "properties": {"fixture_id": {"type": "string", "description": "fixture id from upcoming_fixtures"}},
            "required": ["fixture_id"],
        },
    },
    {
        "name": "opposition_player_vs_us",
        "description": "ONE OPPOSITION player's record against OUR club, found by name. Pass their name as the user wrote it, and their club when known (otherwise it searches the clubs we have played). Read from the scorecards of our games against their club: games against us, their batting against us (runs, average, high score, how they get out), their bowling against us (wickets, average, economy, best), which of OUR bowlers have dismissed them (got_them_out), which of OUR fielders have caught, stumped or run them out (fielded_them), which of OUR batters they have dismissed (victims, with scores when out) or caught or run out (their_fielding), a game-by-game log and ready-made 'lines'. If the name fits players at more than one club, every match is returned with its club. Call once per player. Use it for 'how has X gone against us', 'who gets X out', 'X's record against <our club>'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "the opposition player's name, e.g. 'Sahil Bhayana' or 'S Bhayana'"},
                "opponent": {"type": "string", "description": "optional: their club name (or opp_key), when known"},
            },
            "required": ["name"],
        },
    },
]


TOOLS.append(iq_statlab.TOOL)


def _round(v, nd=2):
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return v


def _scope_echo(*, season: str | None = None, grade: str | None = None, basis: str | None = None) -> dict:
    """The resolved scope echoed on every tool result, so the model can state
    which season (or all-time) its figures come from."""
    return {
        "season": season or "all seasons",
        "grade": grade or "all grades",
        "basis": basis or ("season" if season else "all-time"),
    }


_YEAR4 = re.compile(r"(\d{4})")
_YEAR2 = re.compile(r"\b(\d{2})\s*[/-]\s*\d{2}\b")


def _season_label(row: dict) -> str:
    y = row.get("year")
    return f"{y}/{str(y + 1)[-2:]}" if y is not None else (row.get("name") or "season")


def _parse_season_year(value: str) -> int | None:
    """'2024/25', '2024-25' or '2024' → 2024 (Season.year is the START year);
    '24/25' → 2024."""
    m = _YEAR4.search(value)
    if m:
        return int(m.group(1))
    m = _YEAR2.search(value)
    if m:
        return 2000 + int(m.group(1))
    return None


async def _resolve_season(session: AsyncSession, org_id: str, season: str | None) -> tuple[str | None, str | None]:
    """Resolve a model-supplied season label ('2024/25', '2024', a stored season
    name) to a (season_row_id, display_label) pair. Any ONE row of the real
    season is enough — the IQ season filter year-expands it to every sibling row
    of the same year (see iq_filters). Returns (None, None) when no season was
    asked for, and (None, <as typed>) when the label matched nothing we hold, so
    the caller says so instead of silently answering from a different scope."""
    season = (season or "").strip()
    if not season:
        return None, None
    rows = await iq_team.team_seasons(session, org_id)
    sl = season.lower()
    named = [r for r in rows if sl == (r["name"] or "").lower()]
    if named:
        return named[0]["season_id"], _season_label(named[0])
    year = _parse_season_year(season)
    if year is not None:
        for r in rows:
            if r["year"] == year:
                return r["season_id"], _season_label(r)
    return None, season


async def _resolve_pid(session: AsyncSession, org_id: str, value: str) -> str | dict | None:
    """Accept a player_id or a name; return the id when it resolves to ONE
    player, None when nothing matches, or {"ambiguous": [candidates]} when
    several players match — the calling tool returns that to the model, whose
    instructions say to ask the user which player they meant rather than guess."""
    value = (value or "").strip()
    if not value:
        return None
    if _UUID.match(value):
        return value
    # Only the first few matches are ever shown (the ambiguity list), so only they
    # need the costly by-grade raise; every match is still found.
    players = await iq_players.list_all_players(session, org_id, query=value, grid_for=8)
    vl = value.lower()
    exact = [p for p in players if (p["name"] or "").lower() == vl]
    if len(exact) == 1:
        return exact[0]["player_id"]
    matches = exact or [p for p in players if vl in (p["name"] or "").lower()]
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]["player_id"]
    return {"ambiguous": [
        {"player_id": p["player_id"], "name": p["name"], "squad": p.get("squad"),
         "matches": p["matches"], "last_year": p["last_year"]}
        for p in matches[:8]
    ]}


_AMBIGUOUS_NOTE = ("Several players match that name. Ask the user which one they "
                   "meant, then call again with the exact player_id.")


async def _tool_find_players(session, org_id, *, query=None):
    # The name filter runs in SQL and only the 40 rows returned get the by-grade
    # raise, so the cost follows the rows shown, not the size of the club. This tool
    # was taking ~110s a call in production when it read the whole roster first.
    players = await iq_players.list_all_players(session, org_id, query=query, grid_for=40)
    players = players[:40]
    return {"count": len(players), "scope": _scope_echo(), "players": [
        {"player_id": p["player_id"], "name": p["name"], "role": p.get("player_role"),
         "keeper": p.get("is_keeper"), "bowling_style": p.get("bowling_style"), "bowling_class": p.get("bowling_class"),
         "squad": p.get("squad"),
         "matches": p["matches"], "runs": p["runs"], "wickets": p["wickets"], "last_year": p["last_year"]}
        for p in players
    ]}


async def _tool_player_detail(session, org_id, *, player_id):
    pid = await _resolve_pid(session, org_id, player_id)
    if isinstance(pid, dict):
        return {"ambiguous": pid["ambiguous"], "note": _AMBIGUOUS_NOTE}
    if not pid:
        return {"error": "No player found for that id/name. Call find_players first."}
    # Role / keeper / bowling style from the player row (cheap; so a keeper isn't
    # read as a bat and a spinner isn't read as a seamer).
    role = keeper = bstyle = bclass = None
    try:
        meta = (await session.execute(
            text("SELECT player_role, skill_positions, bowling_action, bowling_type FROM players WHERE id = CAST(:pid AS UUID)"),
            {"pid": pid},
        )).mappings().first()
        if meta:
            sp = meta["skill_positions"] or []
            role = meta["player_role"]
            keeper = ("WKT" in sp) or bool(role and "KEEP" in (role or "").upper())
            bstyle = bowling_label(meta["bowling_action"], meta["bowling_type"])
            bclass = bowling_class(meta["bowling_type"])
    except Exception:
        pass
    try:
        trend = await iq_trends.player_trend(session, org_id, pid)
    except Exception:
        logger.exception("iq_ask player_detail trend failed")
        trend = None
    if not trend:
        return {"player_id": pid, "role": role, "keeper": keeper,
                "bowling_style": bstyle, "bowling_class": bclass,
                "note": "Couldn't load this player's full profile — use find_players / current_squad numbers instead."}
    deep = None
    try:
        deep = await iq_trends.player_deep_dive(session, org_id, pid)
    except Exception:
        logger.exception("iq_ask player_detail deep failed")
    b = (trend.get("career") or {}).get("batting") or {}
    bo = (trend.get("career") or {}).get("bowling") or {}
    recent = [(x.get("runs"), bool(x.get("not_out"))) for x in (trend.get("recent_form") or {}).get("batting", [])][:6]
    out = {
        "name": (trend.get("player") or {}).get("name"),
        "role": role, "keeper": keeper,
        "bowling_style": bstyle, "bowling_class": bclass,
        "scope": _scope_echo(),  # career figures span every season we hold
        "verdict": trend.get("verdict"),
        "batting": {"runs": b.get("total_runs"), "average": _round(b.get("average")), "100s": b.get("hundreds"), "50s": b.get("fifties")},
        "bowling": {"wickets": bo.get("total_wickets"), "average": _round(bo.get("average")), "economy": _round(bo.get("economy"))},
        "recent_innings": [f"{r}{'*' if no else ''}" for r, no in recent],
    }
    if deep:
        conv = deep.get("conversion") or {}
        out["conversion"] = {"reach25_pct": conv.get("start_pct"), "convert25to50_pct": conv.get("convert_25_to_50"), "50s": conv.get("fifties"), "100s": conv.get("hundreds")}
        byopp = deep.get("by_opposition") or {}
        out["dominates"] = [{"club": o["name"], "runs": o["runs"], "avg": _round(o.get("average"))} for o in (byopp.get("best") or [])[:3]]
        out["struggles_vs"] = [{"club": o["name"], "runs": o["runs"], "avg": _round(o.get("average"))} for o in (byopp.get("worst") or [])[:3]]
        bestpos = max((p for p in (deep.get("by_position") or []) if (p.get("innings") or 0) >= 3 and p.get("average") is not None), key=lambda p: p["average"], default=None)
        if bestpos:
            out["best_position"] = {"bucket": bestpos.get("bucket") or bestpos.get("position"), "average": _round(bestpos.get("average"))}
        if deep.get("reliability"):
            out["reliability"] = deep["reliability"].get("profile")
        if deep.get("scouting_note"):
            out["note"] = deep["scouting_note"]
    return out


async def _tool_player_vs_club(session, org_id, *, player_id, club=None):
    pid = await _resolve_pid(session, org_id, player_id)
    if isinstance(pid, dict):
        return {"ambiguous": pid["ambiguous"], "note": _AMBIGUOUS_NOTE}
    if not pid:
        return {"error": "No player found for that id/name."}
    rows = await get_player_by_opposition(session, pid) or []
    if club:
        cl = club.strip().lower()
        rows = [r for r in rows if cl in (r["opposition"] or "").lower()]
    rows = rows[:20]
    return {"scope": _scope_echo(), "opponents": [
        {"club": r["opposition"], "games": r["games"], "wins": r["wins"], "losses": r["losses"],
         "runs": r["total_runs"], "bat_avg": _round(r.get("batting_average")), "high": r.get("high_score"),
         "wickets": r["wickets"], "bowl_avg": _round(r.get("bowling_average"))}
        for r in rows
    ]}


async def _tool_players_together(session, org_id, *, player_a, player_b):
    a = await _resolve_pid(session, org_id, player_a)
    b = await _resolve_pid(session, org_id, player_b)
    for res in (a, b):
        if isinstance(res, dict):
            return {"ambiguous": res["ambiguous"], "note": _AMBIGUOUS_NOTE}
    if not a or not b:
        return {"error": "Couldn't find one of those players. Call find_players first."}
    if a == b:
        return {"error": "Those are the same player — pass two different players."}
    out = await iq_team.pair_synergy(session, org_id, a, b)
    if isinstance(out, dict):
        out.setdefault("scope", _scope_echo())
    return out


async def _tool_team_overview(session, org_id, *, grade=None, season=None):
    season_id, season_label = await _resolve_season(session, org_id, season)
    ov = await iq_team.team_overview(session, org_id, season_id=season_id, grade_id=grade)
    rec = ov.get("record") or {}
    inn = ov.get("innings") or {}
    bat = ov.get("batting") or {}
    bowl = ov.get("bowling") or {}
    pairs = ov.get("batting_pairs") or []
    starts = ov.get("starts") or {}
    out = {
        "scope": _scope_echo(season=season_label if season_id else None, grade=grade),
        "grade": grade or "all grades",
        "record": {"wins": rec.get("wins"), "losses": rec.get("losses"), "draws": rec.get("draws"), "matches": rec.get("matches"), "win_pct": rec.get("win_pct")},
        "bat_first_win_pct": (inn.get("bat_first") or {}).get("win_pct"),
        "chasing_win_pct": (inn.get("chasing") or {}).get("win_pct"),
        "par_score": (inn.get("par") or {}).get("par_score"),
        "how_we_win": (ov.get("how_we_win") or [])[:4],
        "how_we_lose": (ov.get("how_we_lose") or [])[:4],
        "score_bands": [{"band": s["band"], "win_pct": s.get("win_pct"), "games": s.get("played")} for s in (ov.get("score_bands") or [])],
        "batting_profile": {"avg_score": _round(bat.get("avg_score"), 1), "boundary_pct": bat.get("boundary_pct")},
        "bowling_profile": {"avg_conceded": _round(bowl.get("avg_conceded"), 1), "wkts_per_game": _round(bowl.get("avg_wickets_taken"), 1)},
        "opening_partnerships": [{"pair": f"{p['a']} & {p['b']}", "stands": p["stands"], "avg": _round(p.get("avg")), "best": p.get("best"), "opening": p.get("opening")} for p in pairs[:8]],
        "typical_opening_stand": {"avg": _round(starts.get("avg")), "best": starts.get("best")} if starts else None,
    }
    if season and not season_id:
        out["note"] = f"Season '{season}' didn't match a season we hold — these figures are ALL-TIME instead."
    return out


async def _tool_form_movers(session, org_id, *, season=None):
    season_id, season_label = await _resolve_season(session, org_id, season)
    ov = await iq_trends.trends_overview(session, org_id, season_id=season_id)
    # trends_overview always answers for ONE season (latest with stats when none
    # was picked), so echo the year it actually used.
    sy = ov.get("season_year")
    label = season_label if season_id else (_season_label({"year": sy}) if sy is not None else "latest season")

    def mv(items):
        return [{"name": p["name"], "from": _round(p.get("baseline")), "to": _round(p.get("latest"))} for p in (items or [])[:6]]
    out = {
        "scope": _scope_echo(season=label, basis="season"),
        "batting_rising": mv((ov.get("batting") or {}).get("risers")),
        "batting_sliding": mv((ov.get("batting") or {}).get("fallers")),
        "bowling_improving": mv((ov.get("bowling") or {}).get("risers")),
        "bowling_slipping": mv((ov.get("bowling") or {}).get("fallers")),
        "emerging": [{"name": e["name"], "runs": e.get("runs"), "wickets": e.get("wickets")} for e in (ov.get("emerging") or [])[:6]],
    }
    if season and not season_id:
        out["note"] = f"Season '{season}' didn't match a season we hold — showing the latest season instead."
    return out


async def _tool_current_squad(session, org_id, *, grade=None, season=None):
    season_id, season_label = await _resolve_season(session, org_id, season)
    players = await iq_trends.list_players(session, org_id, season_id=season_id, grade_id=grade) or []
    note = None
    if season and not season_id:
        note = f"Season '{season}' didn't match a season we hold — showing the latest season instead."
    if grade and not players:
        # A grade name that matched nothing — fall back to the whole squad for
        # that season so the model can filter by the selection squad itself (the
        # XI and the same-numbered grade are usually the same side).
        players = await iq_trends.list_players(session, org_id, season_id=season_id) or []
        note = ((note + " ") if note else "") + (
            f"No players under grade '{grade}' for that season. Showing the whole squad; "
            "filter by 'squad' (the selection team, e.g. '2nd XI') yourself — a grade and its "
            "same-numbered XI are usually the same side.")
    players = sorted(players, key=lambda p: (p.get("runs") or 0), reverse=True)[:40]
    squads = sorted({p.get("squad_name") for p in players if p.get("squad_name")})
    return {
        "scope": _scope_echo(season=(season_label if season_id else "latest season"), grade=grade, basis="season"),
        "grade": grade or "all grades",
        "note": note,
        "squads": squads,
        "players": [
            {"name": p["name"], "squad": p.get("squad_name"), "role": p.get("role"), "keeper": p.get("is_keeper"),
             "bowling_style": p.get("bowling_style"), "bowling_class": p.get("bowling_class"),
             "matches": p.get("matches"), "runs": p.get("runs"), "bat_avg": _round(p.get("bat_avg")),
             "wickets": p.get("wickets"), "bowl_avg": _round(p.get("bowl_avg"))}
            for p in players
        ],
    }


async def _tool_grades(session, org_id):
    rows = await iq_team.team_grades(session, org_id, None)
    names = sorted({r["name"] for r in rows})
    return {"grades": names}


_UPCOMING_DEFAULT_LIMIT = 15
_UPCOMING_MAX_LIMIT = 40


def _iso_date(v):
    """A model-supplied YYYY-MM-DD as a date, or None when absent or unreadable."""
    from datetime import date
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


async def _tool_upcoming_fixtures(
    session, org_id, opponent=None, grade=None, from_date=None, to_date=None, limit=None,
):
    try:
        limit = min(max(int(limit or _UPCOMING_DEFAULT_LIMIT), 1), _UPCOMING_MAX_LIMIT)
    except (TypeError, ValueError):
        limit = _UPCOMING_DEFAULT_LIMIT
    filtered = bool(opponent or grade or from_date or to_date)
    data = await iq_service.list_opponents(
        session, org_id,
        upcoming_limit=limit,
        upcoming_opponent=opponent,
        upcoming_grade=grade,
        upcoming_from=_iso_date(from_date),
        upcoming_to=_iso_date(to_date),
    )
    fixtures = data.get("upcoming") or []
    total = int(data.get("upcoming_total") or 0)
    cancelled = data.get("upcoming_cancelled") or []
    if not fixtures:
        out = {"count": 0, "total_matching": 0}
        if filtered:
            out["note"] = "No upcoming fixture matches that filter. Try a different spelling, a wider date range, or no filter."
        else:
            out["note"] = "No upcoming fixtures held. Fixtures sync from the BetterSelect Fixtures screen (or can be added manually there)."
        if cancelled:
            out["cancelled"] = cancelled
            out["cancelled_note"] = (
                "These games are marked cancelled: Cricket Australia no longer lists them but the club "
                "had picked a team or recorded votes on them, so they are kept. Say so rather than "
                "claiming the game never existed."
            )
        return out
    out = {
        "count": len(fixtures),
        "total_matching": total,
        "fixtures": [
            {
                "fixture_id": f["fixture_id"],
                "date": f.get("played_on"),
                "team": f.get("team_name"),
                "grade": f.get("grade_name"),
                "opponent": f.get("opponent_name"),
                "home_away": f.get("home_away"),
                "venue": f.get("venue"),
                "has_history": bool(f.get("opp_key")),
            }
            for f in fixtures
        ],
    }
    if total > len(fixtures):
        out["note"] = (
            f"Showing the first {len(fixtures)} of {total} matching fixtures, soonest first. This is NOT the whole "
            "draw: never say these are all the club's fixtures. To find a specific game, call again with "
            "opponent, grade or a from_date/to_date window."
        )
    if cancelled:
        out["cancelled"] = cancelled
        out["cancelled_note"] = (
            "These matching games are marked cancelled: Cricket Australia no longer lists them but the club "
            "had picked a team or recorded votes on them. Mention them if relevant."
        )
    return out


async def _resolve_opp_arg(session, org_id: str, opponent: str | None):
    """Fuzzy-match a model-supplied club name onto a stable opp_key.

    A synced opponent's key is an org GUID, not its name, so a bare name passed
    straight through would miss it. Returns (opp_key_or_passthrough, name|None).
    """
    if not opponent:
        return None, None
    data = await iq_service.list_opponents(session, org_id)
    ol = opponent.strip().lower()
    opps = data.get("opponents") or []
    exact = [o for o in opps if (o.get("name") or "").lower() == ol]
    hits = exact or [
        o for o in opps
        if ol in (o.get("name") or "").lower() or (o.get("name") or "").lower() in ol
    ]
    if hits:
        return hits[0]["opp_key"], hits[0].get("name")
    return opponent, None  # may already be an opp_key / org GUID


def _trim_performer(p, kind):
    out = {"name": p.get("name"), "squad": p.get("squad"), "active": p.get("active")}
    if kind == "bat":
        out.update({"runs": p.get("runs"), "average": _round(p.get("average")), "innings": p.get("innings"), "high_score": p.get("high_score")})
    else:
        # Keep the sample sizes the source rows carry (wickets + runs conceded;
        # innings when present), same as the batting branch keeps "innings" —
        # so the model can flag a 3-wicket "hold" as a small sample.
        out.update({"wickets": p.get("wickets"), "average": _round(p.get("average")), "economy": _round(p.get("economy")),
                    "runs_conceded": p.get("runs"), "best_wickets": p.get("best_wickets")})
        if p.get("innings") is not None:
            out["innings"] = p.get("innings")
    return out


async def _tool_opposition_report(session, org_id, *, fixture_id=None, opponent=None, grade=None):
    if not fixture_id and not opponent:
        return {"error": "Pass a fixture_id (from upcoming_fixtures) or an opponent club name."}
    opp_arg, opp_name = (None, None)
    if not fixture_id:
        opp_arg, opp_name = await _resolve_opp_arg(session, org_id, opponent)
    rep = await iq_service.opposition_report(
        session, org_id, opponent=opp_arg, fixture_id=fixture_id, grade=grade, display_name=opp_name,
    )
    if not (rep.get("opponent") or {}).get("opp_key"):
        return {
            "opponent": (rep.get("opponent") or {}).get("name") or opponent,
            "no_history": True,
            "note": ((rep.get("coverage") or {}).get("note") or "No history held against this opponent.")
            + " The user can link this opponent to a known club via 'Match club' on the BetterIQ Opposition page.",
        }
    h2h = rep.get("head_to_head") or {}
    perf = rep.get("our_performers") or {}
    lm = rep.get("last_meeting")
    out = {
        "opponent": (rep.get("opponent") or {}).get("name"),
        "grade_scope": grade or "all grades",
        "scope": _scope_echo(grade=grade),
        "note": "The head-to-head and performer figures span every season we hold against this opponent"
                + (" within that grade." if grade else " (there is no season filter on this tool)."),
        "record": {
            "meetings": h2h.get("meetings"), "wins": h2h.get("wins"), "losses": h2h.get("losses"),
            "draws": h2h.get("draws"), "win_pct": h2h.get("win_pct"),
            "recent_form": h2h.get("recent_form"),
        },
        "our_batters_who_go_well": [_trim_performer(p, "bat") for p in (perf.get("batting") or [])[:8]],
        "our_bowlers_who_go_well": [_trim_performer(p, "bowl") for p in (perf.get("bowling") or [])[:8]],
        "our_bowler_holds_over_their_batter": [
            {"bowler": m.get("bowler"), "their_batter": m.get("batter"), "dismissals": m.get("dismissals")}
            for m in ((rep.get("matchups") or {}).get("bowler_dominance") or [])[:8]
        ],
        "venues": [
            {"venue": v.get("venue"), "played": v.get("played"), "wins": v.get("wins"), "losses": v.get("losses")}
            for v in (rep.get("venues") or [])[:5]
        ],
    }
    if lm:
        out["last_meeting"] = {
            "date": lm.get("played_at"), "result": lm.get("result"),
            "our_runs": lm.get("our_runs"), "their_runs": lm.get("opp_runs"),
            "our_top_bat": lm.get("our_top_bat"), "our_top_bowl": lm.get("our_top_bowl"),
        }
    their = rep.get("their_key_players")
    if their:
        out["their_all_time_key_players"] = {
            "batting": [{"name": p.get("name"), "runs": p.get("runs")} for p in (their.get("batting") or [])[:5]],
            "bowling": [{"name": p.get("name"), "wickets": p.get("wickets")} for p in (their.get("bowling") or [])[:5]],
        }
    return out


async def _tool_opponent_danger_players(session, org_id, *, fixture_id=None, opponent=None):
    if not fixture_id and not opponent:
        return {"error": "Pass a fixture_id (from upcoming_fixtures) or an opponent club name."}
    opp_arg, opp_name = (None, None)
    if not fixture_id:
        opp_arg, opp_name = await _resolve_opp_arg(session, org_id, opponent)
    opp_key, name, grade_id = await iq_service.resolve_opponent(
        session, org_id, opponent=opp_arg, fixture_id=fixture_id, display_name=opp_name,
    )
    # Same keying as the dossier route: a never-played opponent is still
    # scoutable when a fixture supplies their grade.
    key = opp_key or (name if grade_id else None)
    if not key:
        return {
            "status": "unavailable",
            "note": f"No identity to scout for {name or opponent} yet. The user can link them via 'Match club' on the BetterIQ Opposition page.",
        }
    d = await iq_opponent.get_or_start_dossier(
        session, org_id, key, opp_name=name, grade_id=grade_id,
    )
    status = d.get("status")
    if status == "building":
        return {
            "status": "building",
            "note": (
                f"The live scout of {name or 'this opponent'} has started building in the background "
                "(takes up to a minute). Answer from opposition_report for now and tell the user the "
                "deeper current-season scout will be ready if they ask again shortly, or on the "
                "BetterIQ Opposition page."
            ),
        }
    if status in ("error", "unavailable"):
        return {"status": status, "note": d.get("message") or "Couldn't build the live scout just now — use opposition_report instead."}

    def _bat(p):
        alert = p.get("alert") if isinstance(p.get("alert"), dict) else None
        return {
            "name": p.get("name"), "runs": p.get("runs"), "average": _round(p.get("average")),
            "strike_rate": _round(p.get("strike_rate")), "form": p.get("form"),
            "vs_us": p.get("vs_us"), "note": p.get("key_note"), "plan": p.get("plan"),
            "alert": {
                "level": alert.get("level"),
                "reasons": (alert.get("danger") or []) + (alert.get("caution") or []),
            } if alert else None,
        }

    def _bowl(p):
        return {
            "name": p.get("name"), "wickets": p.get("wickets"), "average": _round(p.get("average")),
            "economy": _round(p.get("economy")), "form": p.get("form"),
            "vs_us": p.get("vs_us"), "note": p.get("key_note"), "plan": p.get("plan"),
        }

    out = {
        "status": "ready",
        "opponent": name or (d.get("opponent") or {}).get("name"),
        "season_scope": "current season (live scout)",
        "danger_batters": [_bat(p) for p in (d.get("danger_batters") or [])[:6]],
        "danger_bowlers": [_bowl(p) for p in (d.get("danger_bowlers") or [])[:6]],
    }
    gp = d.get("game_plan") or {}
    if gp:
        out["game_plan"] = {
            "one_liner": gp.get("one_liner"),
            "remove_early": (gp.get("remove_early") or {}).get("name") if isinstance(gp.get("remove_early"), dict) else gp.get("remove_early"),
            "see_off": (gp.get("see_off") or {}).get("name") if isinstance(gp.get("see_off"), dict) else gp.get("see_off"),
            "target_bowler": (gp.get("target_bowler") or {}).get("name") if isinstance(gp.get("target_bowler"), dict) else gp.get("target_bowler"),
            "key_warning": gp.get("key_warning"),
        }
    return out


def _trim_stats(d):
    """A combined grade-band summary, trimmed to what the model needs."""
    if not d:
        return None
    return {k: d.get(k) for k in ("label", "span", "matches", "innings", "runs", "average", "strike_rate",
                                  "high_score", "wickets", "economy")}


async def _tool_our_selected_xi(session, org_id, *, fixture_id=None):
    if not fixture_id:
        return {"error": "Pass a fixture_id from upcoming_fixtures."}
    from app.models.db import Organisation
    from app.services import iq_selection
    club = await session.get(Organisation, org_id)
    if club is None:
        return {"error": "club not found"}
    try:
        uuid.UUID(str(fixture_id))
    except ValueError:
        return {"error": "That is not a fixture_id. Use one from upcoming_fixtures."}
    d = await iq_selection.selection_analysis(session, club, str(fixture_id))
    if d is None:
        return {"error": "No such fixture for this club. Use a fixture_id from upcoming_fixtures."}
    fx = d.get("fixture") or {}
    head = {
        "fixture_id": fx.get("fixture_id"), "date": fx.get("played_on"), "team": fx.get("team_name"),
        "grade": fx.get("grade_name"), "opponent": fx.get("opponent_name"),
        "home_away": fx.get("home_away"), "venue": fx.get("venue"),
    }
    players = d.get("players") or []
    if not players:
        # fixture_lineups is the CONFIRMED XI; the board autosaves a working side
        # to selection_drafts. Say which one exists rather than call it empty.
        draft = (await session.execute(
            text("SELECT draft FROM selection_drafts WHERE fixture_id = CAST(:f AS uuid) "
                 "AND organisation_id = CAST(:o AS uuid)"),
            {"f": str(fixture_id), "o": str(org_id)},
        )).scalar()
        slots = [s for s in ((draft or {}).get("slots") or []) if s]
        if slots:
            names = (await session.execute(
                text("SELECT id::text AS id, COALESCE(display_name_override, name) AS name FROM players "
                     "WHERE id = ANY(CAST(:ids AS uuid[])) AND organisation_id = CAST(:o AS uuid)"),
                {"ids": slots, "o": str(org_id)},
            )).mappings().all()
            by_id = {r["id"]: r["name"] for r in names}
            return {
                "status": "draft_only", "fixture": head,
                "draft_players": [by_id[s] for s in slots if s in by_id],
                "note": "A side has been built on the BetterSelect board but not confirmed yet. These are the "
                        "draft names only, so say it is unconfirmed and could still change.",
            }
        return {"status": "not_selected", "fixture": head,
                "note": "No side has been picked for this fixture on the BetterSelect board yet."}

    def _p(p):
        return {
            "batting_order": p.get("batting_order"), "name": p.get("name"),
            "captain": p.get("is_captain"), "keeper": p.get("is_wicket_keeper"),
            "skills": p.get("skills"), "bowling_style": p.get("bowling_type"), "opener": p.get("is_opener"),
            "availability": p.get("availability"),
            "games_this_grade_this_season": p.get("season_matches"),
            "recent_scores": p.get("recent_scores"), "recent_wickets": p.get("recent_wickets"),
            "vs_this_opponent": p.get("vs_opponent"),
            "flags": p.get("flags"),
        }

    return {
        "status": "confirmed", "fixture": head,
        "verdict": d.get("verdict"),
        "balance": d.get("balance"),
        "players": [_p(p) for p in players],
        "warnings": [w.get("text") for w in (d.get("warnings") or [])],
        "scope": _scope_echo(basis="saved XI; form is the last 5 innings or spells; vs_this_opponent is all-time, all grades"),
    }


async def _tool_opponent_lineup(session, org_id, *, fixture_id=None):
    if not fixture_id:
        return {"error": "Pass a fixture_id from upcoming_fixtures."}
    from app.models.db import Organisation
    club = await session.get(Organisation, org_id)
    if club is None:
        return {"error": "club not found"}
    d = await iq_lineup.opponent_lineup(session, club, fixture_id=fixture_id)
    status = d.get("status")
    if status == "building" or d.get("pending"):
        return {
            "status": "building",
            "note": "The scout behind this is still building (takes up to a minute). Tell the user to ask again shortly, or use the Opposition page, which updates as it finishes.",
        }
    if status != "named":
        notes = {
            "not_named": f"{d.get('team_name') or 'The opposition'} have not named their side yet. Clubs usually publish a day or two before the game.",
            "no_match": d.get("reason"),
            "unavailable": d.get("reason"),
        }
        return {"status": status, "note": notes.get(status) or d.get("reason") or "No team list available."}

    def _p(p):
        bat, bowl = p.get("bat") or {}, p.get("bowl") or {}
        return {
            "name": p.get("name"), "captain": p.get("is_captain"), "keeper": p.get("is_keeper"),
            "scouted": p.get("matched"), "junior_name_withheld": p.get("redacted"),
            "matched_by": p.get("basis"),
            "figures_from": {"grade": "this fixture's grade", "other_sides": "their other grades and formats"}.get(p.get("pool")),
            "runs": bat.get("runs"), "innings": bat.get("innings"), "average": _round(bat.get("average")),
            "strike_rate": _round(bat.get("strike_rate")), "form": bat.get("form"),
            "wickets": bowl.get("wickets"), "economy": _round(bowl.get("economy")),
            "threat": p.get("danger"), "alert": (p.get("alert") or {}).get("level"),
            "plan": p.get("plan"),
            "usual_grade": p.get("usual_grade"), "plays_elsewhere": p.get("plays_elsewhere"),
            "usual_side_is": p.get("usual_step"), "grades_this_season": p.get("grades"),
            "last_season": ({k: (p["last_season"] or {}).get(k) for k in (
                "label", "matches", "innings", "runs", "average", "strike_rate", "high_score", "wickets", "economy")}
                if p.get("last_season") else None),
            "played_last_season_only": p.get("career_only"),
            "in_this_grade_band": _trim_stats(p.get("band_stats")),
            "more_in_another_grade": _trim_stats(p.get("other_grade_stats")),
        }

    return {
        "status": "named", "team": d.get("team_name"), "date": d.get("date"),
        "fixture_grade": d.get("fixture_grade"),
        "analysis": (d.get("analysis") or {}).get("lines"),
        "players": [_p(p) for p in (d.get("players") or [])],
        "danger_players_not_named": [x.get("name") for x in (d.get("danger_missing") or [])],
        "scope": _scope_echo(basis="this season, under the filters in force"),
    }


_RECENT_DEFAULT_LIMIT = 5
_RECENT_MAX_LIMIT = 20
_GAME_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


async def _tool_recent_games(session, org_id, team=None, opponent=None, from_date=None, to_date=None, limit=None):
    try:
        limit = min(max(int(limit or _RECENT_DEFAULT_LIMIT), 1), _RECENT_MAX_LIMIT)
    except (TypeError, ValueError):
        limit = _RECENT_DEFAULT_LIMIT
    games = await iq_review.list_recent_games(
        session, org_id, limit=limit, team=team, opponent=opponent,
        from_date=_iso_date(from_date), to_date=_iso_date(to_date),
    )
    if not games:
        return {"count": 0, "note": "No played game matches that filter. Try another spelling, a wider date range, or no filter."}
    return {"count": len(games), "games": games, "scope": _scope_echo(basis="completed games, newest first")}


async def _tool_match_performances(session, org_id, *, game_id=None):
    m = _GAME_ID.search(str(game_id or ""))
    if not m:
        return {"error": "Pass a game id from recent_games, or the match link the user pasted."}
    d = await iq_review.game_performances(session, org_id, m.group(0).lower())
    if d is None:
        return {"error": "No such game for this club. Use a game_id from recent_games."}
    d["scope"] = _scope_echo(basis="this one game, our players only")
    return d


async def _tool_opposition_player_vs_us(session, org_id, *, name=None, opponent=None):
    if not (name or "").strip():
        return {"error": "Pass the opposition player's name."}
    opp_key = opp_name = None
    if opponent:
        opp_key, opp_name = await _resolve_opp_arg(session, org_id, opponent)
        opp_name = opp_name or opponent
    org = (await session.execute(
        text("SELECT name FROM organisations WHERE id = CAST(:o AS UUID)"), {"o": org_id}
    )).mappings().first()
    res = await iq_vs_us.find_and_read(
        session, org_id, org["name"] if org else None, name, opp_key=opp_key, opp_name=opp_name,
    )
    if not res["found"]:
        return {
            "status": "not_found",
            "note": (f"No player matching '{name}' appears in {res['searched']}. They may not have "
                     "played us in a game with a Cricket Australia scorecard, or their name is spelt "
                     "differently. Ask the user for their club if none was given."),
        }

    def _people(rows, n=5, keep=("count", "wickets", "catches", "stumpings", "run_outs", "runs")):
        return [{"name": r.get("name"), **{k: r[k] for k in keep if r.get(k)},
                 "how": [m["type"] for m in (r.get("methods") or [])]} for r in (rows or [])[:n]]

    def _game(gm):
        b, w = gm.get("bat"), gm.get("bowl")
        return {
            "date": gm.get("date"), "grade": gm.get("grade"),
            "batting": None if not b else {
                "runs": b.get("runs"), "balls": b.get("balls"), "not_out": b.get("not_out"),
                "how_out": b.get("dismissal"), "bowler": (b.get("bowler") or {}).get("name"),
                "fielders": [f.get("name") for f in b.get("fielders") or []],
            },
            "bowling": None if not w else {"wickets": w.get("wickets"), "runs": w.get("runs"),
                                            "overs": iq_vs_us._balls_to_overs(w.get("balls") or 0),
                                            "dismissed": w.get("victims")},
            "fielding_dismissed": (gm.get("field") or {}).get("victims"),
        }

    players = []
    for r in res["found"]:
        players.append({
            "player": (r.get("player") or {}).get("name"),
            "club": (r.get("opponent") or {}).get("name"),
            "games_against_us": r.get("games_played"),
            "our_games_against_their_club": r.get("games_total"),
            "batting_vs_us": r.get("batting"),
            "bowling_vs_us": r.get("bowling"),
            "got_them_out": _people(r.get("got_them_out")),
            "fielded_them": _people(r.get("fielded_them")),
            "victims": _people(r.get("victims")),
            "their_fielding": _people(r.get("their_fielding")),
            "games": [_game(g) for g in (r.get("games") or [])[:10]],
            "lines": r.get("lines"),
            "notes": r.get("notes"),
        })
    return {
        "status": "ready",
        "scope": _scope_echo(basis="every game we hold against their club"),
        "players": players,
        "where_to_look": "The Against us tab on their BetterIQ Opposition player page has the full record.",
    }


async def _tool_statlab_report(session, org_id, **args):
    return await iq_statlab.build(session, org_id, args, resolve_player=_resolve_pid)


_DISPATCH = {
    "find_players": _tool_find_players,
    "player_detail": _tool_player_detail,
    "player_vs_club": _tool_player_vs_club,
    "players_together": _tool_players_together,
    "team_overview": _tool_team_overview,
    "form_movers": _tool_form_movers,
    "current_squad": _tool_current_squad,
    "grades": _tool_grades,
    "upcoming_fixtures": _tool_upcoming_fixtures,
    "opposition_report": _tool_opposition_report,
    "opponent_danger_players": _tool_opponent_danger_players,
    "opponent_lineup": _tool_opponent_lineup,
    "our_selected_xi": _tool_our_selected_xi,
    "recent_games": _tool_recent_games,
    "match_performances": _tool_match_performances,
    "opposition_player_vs_us": _tool_opposition_player_vs_us,
    "statlab_report": _tool_statlab_report,
}


# The ~900-word system prompt + 11 tool schemas are the stable prefix of every
# request in the up-to-8-step tool loop, so one cache breakpoint on the last
# (only) system block caches them all — tools render before system, and the
# combined prefix clears the model's minimum cacheable size. anthropic 0.40.0's
# typed params don't know cache_control on a system block, but the SDK forwards
# unknown dict keys to the API unchanged (the same pass-through the scorecard
# reader's PDF document blocks already rely on), so the plain dict works.
MAX_CLARIFY_OPTIONS = 5


def _clarify_from(args) -> dict | None:
    """A clean ``{question, options[{label, value}]}`` from an ask_user call, or
    None when it isn't a usable question (so the loop carries on rather than
    showing a dead-end with fewer than two buttons)."""
    if not isinstance(args, dict):
        return None
    question = strip_em_dashes(str(args.get("question") or "").strip())[:240]
    options: list[dict] = []
    seen: set[str] = set()
    for raw in (args.get("options") or [])[:MAX_CLARIFY_OPTIONS * 2]:
        if isinstance(raw, str):
            raw = {"label": raw}
        if not isinstance(raw, dict):
            continue
        label = strip_em_dashes(str(raw.get("label") or "").strip())[:60]
        if not label or label.lower() in seen:
            continue
        seen.add(label.lower())
        value = strip_em_dashes(str(raw.get("value") or "").strip())[:200] or label
        options.append({"label": label, "value": value})
        if len(options) == MAX_CLARIFY_OPTIONS:
            break
    if not question or len(options) < 2:
        return None
    return {"question": question, "options": options}


_SYSTEM_BLOCKS = [{"type": "text", "text": _SYSTEM, "cache_control": {"type": "ephemeral"}}]


def _answer_from(resp, *, empty_msg: str) -> dict:
    """Turn a final (non-tool_use) model response into the route payload, honest
    about WHY it ended: a max_tokens cut is marked truncated rather than passed
    off as complete, and a refusal or empty response gets a plain message
    instead of reading as a generic failure."""
    text = strip_em_dashes("".join(b.text for b in resp.content if b.type == "text").strip())
    if resp.stop_reason == "refusal":
        return {"available": True,
                "answer": text or "I'd best not answer that one. Try a question about the club's cricket."}
    if resp.stop_reason == "max_tokens" and text:
        return {"available": True, "answer": text + " (answer truncated)"}
    return {"available": True, "answer": text or empty_msg}


SLOW_STEP_SEC = 20  # a model call or tool call slower than this is logged at WARNING


def _note_step(trace: dict | None, what: str, started: float) -> None:
    """Log how long one model call or tool call took, and keep the running total
    on ``trace`` so a question that hits the deadline can say where its time went."""
    took = time.monotonic() - started
    if trace is not None:
        trace.setdefault("steps", []).append((what, round(took, 1)))
    level = logging.WARNING if took >= SLOW_STEP_SEC else logging.INFO
    logger.log(level, "iq_ask: %s took %.1fs", what, took)


async def _run_tool(org_id: str, name: str, args: dict) -> dict:
    fn = _DISPATCH.get(name)
    if not fn:
        return {"error": f"unknown tool {name}"}
    # A fresh session per tool: a heavy/timed-out query aborts only its own
    # transaction (auto-rolled back here), never poisoning later tool calls in
    # the loop, and each tool gets a live connection between the slow model turns.
    try:
        async with async_session_maker() as session:
            return await fn(session, org_id, **(args or {}))
    except Exception as e:
        logger.exception("iq_ask tool %s failed", name)
        return {"error": f"that lookup failed ({str(e)[:120]})"}


async def answer(
    session: AsyncSession,
    org_id: str,
    club_name: str,
    question: str,
    history: list | None = None,
) -> dict:
    """Run the question under a wall-clock deadline. The proxy in front gives up
    on a slow reply and the page then reads "System refreshing", which says the
    site is down when it was one long question; ending it here returns a message
    the user can act on while the connection is still open."""
    trace: dict = {}
    started = time.monotonic()
    try:
        result = await asyncio.wait_for(
            _answer(session, org_id, club_name, question, history=history, trace=trace),
            timeout=ANSWER_DEADLINE_SEC,
        )
        logger.info("iq_ask: answered in %.1fs (%d steps) for org %s",
                    time.monotonic() - started, len(trace.get("steps", [])), org_id)
        return result
    except asyncio.TimeoutError:
        # `doing` is the step that was still running when the deadline hit, `steps`
        # the ones that had finished: together they say whether it was one hung
        # call or several slow ones.
        logger.warning("iq_ask: no answer inside %ss for org %s, still in %s, finished steps %s, question %r",
                       ANSWER_DEADLINE_SEC, org_id, trace.get("doing", "start"), trace.get("steps", []),
                       question[:200])
        return {"available": False, "message": "That question took too long to work out. Try it again, or ask something more specific (one grade, one opponent or one player)."}


async def _answer(
    session: AsyncSession,
    org_id: str,
    club_name: str,
    question: str,
    history: list | None = None,
    trace: dict | None = None,
) -> dict:
    if not settings.anthropic_api_key:
        return {"available": False, "message": "Natural-language answers aren't switched on for this server yet."}
    try:
        import anthropic as anthropic_sdk
    except ImportError:
        return {"available": False, "message": "The AI package isn't installed on this server."}

    client = anthropic_sdk.AsyncAnthropic(api_key=settings.anthropic_api_key)

    # Seed the prior turns so a follow-up ("how does he take his wickets") keeps
    # its subject. We carry only the plain question/answer text, not the tool
    # round-trips — the model re-calls whatever tools it needs; the history just
    # tells it who/what the thread is about. Clipped and capped so the context
    # stays small, and validated here so a malformed client body can't poison it.
    messages: list = []
    # A thread asks at most one clarifying question: when the previous turn WAS
    # one, this call isn't offered ask_user, so the user's pick gets an answer.
    last_clarified = False
    for turn in (history or [])[-MAX_HISTORY_TURNS:]:
        if not isinstance(turn, dict):
            continue
        prev_q = str(turn.get("question") or "").strip()[:600]
        prev_a = str(turn.get("answer") or "").strip()[:1500]
        if not prev_q:
            continue
        last_clarified = bool(turn.get("clarified"))
        messages.append({"role": "user", "content": prev_q})
        messages.append({"role": "assistant", "content": prev_a or "(no answer)"})
    messages.append({"role": "user", "content": f"Club: {club_name}\nQuestion: {question.strip()[:600]}"})

    tools = [t for t in TOOLS if t["name"] != "ask_user"] if last_clarified else TOOLS
    # The last StatLab report built this turn rides on the answer as the Send to
    # StatLab button. The model sees the link too, but the page builds the button
    # from this, never from text in the answer.
    statlab: dict | None = None

    def _with_statlab(payload: dict) -> dict:
        if statlab and payload.get("available"):
            payload["statlab"] = statlab
        return payload

    try:
        for step in range(MAX_STEPS):
            if trace is not None:
                trace["doing"] = f"model call {step + 1}"
            call_started = time.monotonic()
            resp = await client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=_SYSTEM_BLOCKS,
                tools=tools,
                messages=messages,
            )
            _note_step(trace, f"model call {step + 1}", call_started)
            if resp.stop_reason != "tool_use":
                return _with_statlab(_answer_from(resp, empty_msg="I couldn't put an answer together, try rephrasing."))

            # The model wants to ask rather than answer: end the turn with the
            # question and its buttons. Nothing else it called this step runs.
            ask = next((b for b in resp.content if b.type == "tool_use" and b.name == "ask_user"), None)
            if ask is not None:
                clarify = _clarify_from(ask.input)
                if clarify:
                    return {"available": True, "answer": clarify["question"], "clarify": clarify}

            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for block in resp.content:
                if block.type == "tool_use":
                    if block.name == "ask_user":
                        # Reached only when the question wasn't usable (see above).
                        out = {"error": "That wasn't a usable question. Answer with your best reading and say what you assumed."}
                    else:
                        if trace is not None:
                            trace["doing"] = f"tool {block.name}"
                        tool_started = time.monotonic()
                        out = await _run_tool(org_id, block.name, block.input)
                        _note_step(trace, f"tool {block.name}", tool_started)
                        if block.name == "statlab_report" and isinstance(out, dict) and out.get("statlab"):
                            statlab = out["statlab"]
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": json.dumps(out, default=str)})
            messages.append({"role": "user", "content": results})

        # Ran out of steps — ask for a final answer with no more tools.
        if trace is not None:
            trace["doing"] = "final model call"
        call_started = time.monotonic()
        final = await client.messages.create(
            model=MODEL, max_tokens=MAX_TOKENS, system=_SYSTEM_BLOCKS, messages=messages,
        )
        _note_step(trace, "final model call", call_started)
        return _with_statlab(_answer_from(final, empty_msg="That one took too many steps, try a more specific question."))
    except Exception as e:
        logger.exception("iq_ask: model call failed")
        return {"available": False, "message": f"Couldn't get an answer just now ({str(e)[:120]}). Try again shortly."}
