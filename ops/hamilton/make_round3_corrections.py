"""Hamilton's third set of answers (December 2026): the missing over in Geelong v Hamilton, 23/09/2019.

Their bowling list for that innings adds to 40 overs and 138 runs (+ 3 byes and 3 leg byes = 144, with 6
wickets and a run out). Barker's line was fixed in round 2. The one line left is Scott: the card has 4-1-11-1
and the club says 5-1-18-2. The club also says 1 wide in the total (the card has 2).

Bowling wides are not part of the workbook layout, so Scott's own wides (the card has 1, the club says 0) are
cleared on the Manual Games edit screen.
"""
import datetime
import sys

import openpyxl

out = sys.argv[1]
wb = openpyxl.Workbook()
ws1 = wb.active
ws1.title = "Indivual Performace Updates"
ws1["E1"], ws1["I1"], ws1["M1"], ws1["R1"] = ("Correct Batting Records", "Current Stats Data  Base Record",
                                              "Correct Bowling Records", "Current Stats Database Record")
ws2 = wb.create_sheet("Team Total Updates")
ws2["F1"], ws2["N1"] = "Correct Innings Score", "Current Database Record"
when = datetime.datetime(2019, 9, 23)
for col, v in {"A": "", "B": "Hamilton Veterans", "C": "Geelong v Hamilton", "D": when, "M": "Scott, Robert", "R": "Scott, Robert",
               "N": 5, "O": 1, "P": 18, "Q": 2, "S": 4, "T": 1, "U": 11, "V": 1}.items():
    if v != "":
        ws1[f"{col}3"] = v
ws1["D3"].number_format = "yyyy-mm-dd"
for col, v in {"B": "Hamilton Veterans", "C": "Geelong v Hamilton", "D": when, "E": "Geelong", "G": 1, "O": 2}.items():
    ws2[f"{col}3"] = v
ws2["D3"].number_format = "yyyy-mm-dd"
wb.save(out)
print("wrote", out)
