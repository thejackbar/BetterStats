"""Three 2013/14 Border Cup games from the club's newspaper report, as a manual-games import CSV.

Hamilton Veterans (December 2026). The report gives team totals, a few batting scores and two or three
bowling lines per game, and no dates. The club suspects Labour Day weekend (8, 9 and 10 March 2014) and says
the games were played in this order: South East Coasters, Geelong, SAVCA Adelaide. The dates below are that
guess, so the club should confirm them (a game's date is editable on the Match Info tab).

What is not entered, on purpose:
  * Bowling lines that are only a wicket count (Thompson 2, Healy 2, Milich 2, McLeod 2). A spell needs its
    runs, and storing 0 would flatter the bowler's average.
  * Wickets lost, where the report does not give them.
  * Les Payne (games 1 and 2), Lyndon Oakley, Daryl Barr and Leigh Watmuff, who the club says played all three
    games with no figures. A typed game has no "played, no figures" mark: a fielding line of 0 catches is not
    stored, and "did not bat" would say something the report does not. They need a line from the club's book.

Usage: python make_2013_14_border_cup.py OUT.csv   (run from anywhere, needs the backend importable)
"""
import csv
import sys

sys.path.insert(0, "/home/user/BetterStats/backend")
from app.routers.manual_entries import GAME_CSV_COLUMNS  # noqa: E402

US = "Portland/Hamilton Over 60s"
BASE = {"season_name": "Summer 2013/14", "grade_name": "Border Cup", "is_final": "false",
        "is_grand_final": "false", "match_format": "40-over"}


def game(key, when, opp, venue, winner, result):
    return {**BASE, "game_key": key, "played_at": when, "opposition": opp, "venue": venue,
            "home_team": US, "away_team": opp, "winning_team": winner, "result": result}


def bat(m, name, runs, not_out, how, ours, theirs):
    return {**m, "player_name": name, "innings_number": ours, "opp_innings_number": theirs, "batting_runs": runs,
            "batting_not_out": "true" if not_out else "false", "did_not_bat": "false", "dismissal_type": how}


def rows():
    out = []
    # 1. South East Coasters. Portland/Hamilton batted first.
    m = game("BC-SEC-2014", "2014-03-08", "South East Coasters", "", "South East Coasters", "South East Coasters won by 24 Runs")
    figs = {"innings_total": 156, "innings_overs": 40, "opp_total": 180, "opp_overs": 40}
    out.append({**bat(m, "Barker, Geoffrey", 42, True, "retired not out", 1, 2), **figs})
    out.append(bat(m, "Phyland, Peter", 31, True, "retired not out", 1, 2))
    out.append({**m, "player_name": "Forsyth, Phil", "innings_number": 1, "opp_innings_number": 2,
                "bowling_overs": 4, "bowling_maidens": 0, "bowling_runs": 11, "bowling_wickets": 3})
    # 2. Geelong. Geelong batted first.
    m = game("BC-GEE-2014", "2014-03-09", "Geelong", "Marist Park, Mount Gambier", "Geelong", "Geelong won by 30 Runs")
    figs = {"innings_total": 200, "opp_total": 230, "opp_overs": 40}
    out.append({**bat(m, "Barker, Geoffrey", 60, True, "not out", 2, 1), **figs})
    out.append(bat(m, "Tonkin, John", 24, False, "", 2, 1))
    # 3. SAVCA Adelaide. Adelaide batted first; Portland/Hamilton passed 185 (wickets lost not reported).
    m = game("BC-ADE-2014", "2014-03-10", "SAVCA Adelaide Over 60s", "", US, f"{US} won (wickets lost not reported)")
    figs = {"innings_total": 186, "innings_overs": "39.4", "opp_total": 185, "opp_overs": 40}
    out.append({**bat(m, "Dodson, Bill", 31, False, "", 2, 1), **figs})
    out.append(bat(m, "Payne, Les", 26, False, "", 2, 1))
    out.append(bat(m, "Milich, Gary", 29, True, "not out", 2, 1))
    out.append(bat(m, "McLeod, Ron", 20, True, "not out", 2, 1))
    return out


if __name__ == "__main__":
    with open(sys.argv[1], "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=GAME_CSV_COLUMNS, restval="")
        w.writeheader()
        w.writerows(rows())
    print("wrote", sys.argv[1], len(rows()), "rows")
