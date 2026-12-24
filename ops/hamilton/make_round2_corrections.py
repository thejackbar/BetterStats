"""Hamilton's second set of answers (December 2026 reply) as a workbook in the layout apply_scorecard_corrections reads."""
import sys, datetime
import openpyxl
D = datetime.datetime
out = sys.argv[1]
wb = openpyxl.Workbook()
ws1 = wb.active; ws1.title = "Indivual Performace Updates"
ws1["E1"], ws1["I1"], ws1["M1"], ws1["R1"] = ("Correct Batting Records", "Current Stats Data  Base Record", "Correct Bowling Records", "Current Stats Database Record")
ws2 = wb.create_sheet("Team Total Updates"); ws2["F1"], ws2["N1"] = "Correct Innings Score", "Current Database Record"

def bowl(ctx, name, new, old):
    r = dict(ctx); r.update({"M": name, "R": name})
    for c, v in zip("NOPQ", new): r[c] = v
    for c, v in zip("STUV", old): r[c] = v
    return r
def bat(ctx, name, new, old):
    r = dict(ctx); r.update({"E": name, "I": name, "F": new[0], "G": new[1], "H": new[2], "J": old[0], "K": old[1], "L": old[2]}); return r
def ctx(match, d, comp="Hamilton Veterans", season=""): return {"A": season, "B": comp, "C": match, "D": d}

players = [
    # 06/03/2019 Geelong: the bowlers add to 166, the total is 165
    bowl(ctx("Hamilton v Geelong", D(2019, 3, 6)), "Forsyth, Phil", (5, 0, 20, 1), (5, 0, 19, 1)),
    bowl({}, "Jenkinson, Jim", (2, 0, 3, 0), (2, 0, 5, 0)),
    # 23/09/2019 Geelong v Hamilton: Barker 4-1-11-1 (cards had 8-1-24-1)
    bowl(ctx("Geelong v Hamilton", D(2019, 9, 23)), "Barker, Geoffrey", (4, 1, 11, 1), (8, 1, 24, 1)),
    # 05/02/2020 Border Cup v SAVCA Adelaide: Payne 9 not out off 16 balls (card has 8)
    bat(ctx("Hamilton v SAVCA Adelaide", D(2020, 2, 5)), "Payne, Les", (9, 16, "N"), (8, 16, "N")),
    # 16/02/2020 Glen Waverley: Oakley st Webb b Doherty 2 (12), Jenkinson st Webb b Zyden 3 (11); both were typed not out
    bat(ctx("Hamilton v Glen Waverley", D(2020, 2, 16)), "Oakley, Lyndon", (2, 12, "Y"), (2, 12, "N")),
    bat({}, "Jenkinson, Jim", (3, 11, "Y"), (3, 11, "N")),
    # 28/11/2021 Essendon: Hutchins 4.3-1-28-0 (card has 6.3), so the bowlers add to 40 overs
    bowl(ctx("Hamilton v Essendon", D(2021, 11, 28)), "Hutchins, Christopher", (4.3, 1, 28, 0), (6.3, 1, 28, 0)),
]
teams = [
    # K total, L wkts, M overs; S, T, U the database's. G wides, H nb, I lb, J byes, F off the bat
    dict(ctx("Hamilton v Geelong", D(2017, 3, 7)), E="Geelong", I=1, Q=2, J=1, R=2, M=40, U=39),
    dict(ctx("Hamilton v Vic Country", D(2019, 2, 17)), E="Vic Country", K=115, S=116),
    dict(E="Hamilton", L=7, T=6),
    dict(ctx("Vic Country v Hamilton", D(2019, 12, 1)), E="Hamilton", G=6, O=5),
    dict(ctx("Barly St Maribyrnong v Hamilton", D(2021, 1, 10)), E="Barly St./Maribyrnong", I=0, Q=3),
    dict(ctx("Geelong White v Hamilton", D(2022, 1, 30)), E="Geelong White", K=136, S=135),
    dict(ctx("Vic Country v Hamilton", D(2022, 3, 6)), E="Vic Country", M=39.3, U=40),
    dict(ctx("SAVCA Adelaide v Hamilton", D(2023, 2, 8)), E="SAVCA Adelaide", M=33, U=32),
]
def put(ws, rows):
    carry = {}
    for i, row in enumerate(rows, start=3):
        full = dict(row)
        if "C" not in row: full.update({k: carry[k] for k in "ABCD" if k in carry})      # a row under the same game
        else: carry = {k: row[k] for k in "ABCD" if k in row}
        for col, v in full.items():
            if v in (None, ""): continue
            ws[f"{col}{i}"] = v
            if isinstance(v, D): ws[f"{col}{i}"].number_format = "yyyy-mm-dd"
put(ws1, players); put(ws2, teams)
wb.save(out); print("wrote", out)
