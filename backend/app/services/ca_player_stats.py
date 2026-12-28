"""One player's figures as Cricket Australia publishes them, in one shape.

Cricket Australia's statistics lists (``/participants/{organisations|grades}/
{id}/{batting|bowling|fielding}-statistics``) give each participant three rows,
one a list. ``from_rows`` reads the three into one flat record with the keys in
``KEYS``; ``pack``/``unpack`` turn it into a short list for a cache that holds
thousands of players (``ca_club_careers``), in ``KEYS`` order.

``merge`` adds several records into one: counting figures are summed, the high
score and best bowling are the best of them. It is what a temporary player merge
in BetterAssociation does with a player's two or three profiles, and nothing is
written anywhere when it does.

``rates`` derives the averages, strike rates and economy on read (a stored rate
is wrong the moment a total behind it is corrected). A rate that cannot be
worked out (no dismissals, no balls) is None, never 0.

Field names are the ones ``services/sync.py`` reads into ``player_season_stats``.
Boundary counts go through ``boundary_counts.clean``: a count the runs cannot
hold reads as not recorded (None), never as zero.
"""
from __future__ import annotations

from app.services.boundary_counts import clean as _bounds

# The packed order. Append only: a cached list is read by position.
KEYS = (
    "matches", "inns", "runs", "not_outs", "balls_faced", "hs", "hs_not_out", "fifties", "hundreds",
    "ducks", "fours", "sixes", "bowl_inns", "balls", "maidens", "wickets", "bowl_runs", "best_w",
    "best_r", "five_fors", "catches", "stumpings", "run_outs",
)
# Figures that add up across profiles. fours and sixes add only where every
# record has them (None anywhere means the total is not known).
SUMMED = (
    "matches", "inns", "runs", "not_outs", "balls_faced", "fifties", "hundreds", "ducks",
    "bowl_inns", "balls", "maidens", "wickets", "bowl_runs", "five_fors", "catches", "stumpings", "run_outs",
)
NULLABLE_SUMS = ("fours", "sixes")


def _i(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _opt(v):
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def blank() -> dict:
    out = {k: 0 for k in KEYS}
    out.update(hs_not_out=False, best_w=None, best_r=None, fours=None, sixes=None)
    return out


def _best(text) -> tuple[int | None, int | None]:
    s = str(text or "")
    if "-" in s:
        a, b = s.split("-", 1)
        if a.strip().isdigit() and b.strip().isdigit():
            return int(a), int(b)
    if "/" in s:
        a, b = s.split("/", 1)
        if a.strip().isdigit() and b.strip().isdigit():
            return int(a), int(b)
    return None, None


def add_batting(rec: dict, s: dict) -> None:
    rec["matches"] = max(rec["matches"], _i(s.get("matches")))
    runs = _i(s.get("battingAggregate"))
    fours, sixes = _bounds(runs, _opt(s.get("battingFours")), _opt(s.get("battingSixes")))
    rec.update(
        inns=_i(s.get("battingInnings")), runs=runs, not_outs=_i(s.get("battingNotOuts")),
        balls_faced=_i(s.get("battingBallsFaced")), hs=_i(s.get("battingHighScore")),
        hs_not_out=bool(s.get("isBattingHSNotOut")), fifties=_i(s.get("batting50s")),
        hundreds=_i(s.get("batting100s")), ducks=_i(s.get("batting0s")), fours=fours, sixes=sixes,
    )


def add_bowling(rec: dict, s: dict) -> None:
    rec["matches"] = max(rec["matches"], _i(s.get("matches")))
    bw, br = _best(s.get("bowlingBestInnings"))
    rec.update(
        bowl_inns=_i(s.get("bowlingInnings")), balls=_i(s.get("bowlingBalls")),
        maidens=_i(s.get("bowlingMaidens")), wickets=_i(s.get("bowlingWickets")),
        bowl_runs=_i(s.get("bowlingRuns")), best_w=bw, best_r=br, five_fors=_i(s.get("bowling5WIs")),
    )


def add_fielding(rec: dict, s: dict) -> None:
    rec["matches"] = max(rec["matches"], _i(s.get("matches")))
    rec.update(catches=_i(s.get("fieldingTotalCatches")), stumpings=_i(s.get("fieldingStumpings")),
               run_outs=_i(s.get("fieldingRunOuts")))


def from_rows(bat: list[dict], bowl: list[dict], fld: list[dict], person=lambda n: n) -> dict[str, dict]:
    """participant id -> ``{name, club_id, club, **KEYS}`` from the three lists."""
    out: dict[str, dict] = {}

    def slot(row):
        pid = str(row.get("id") or "").lower()
        if not pid:
            return None
        org = row.get("organisation") or {}
        rec = out.get(pid)
        if rec is None:
            rec = out[pid] = {"pid": pid, "name": person(row.get("name") or ""),
                              "club_id": (org.get("id") or "").lower() or None, "club_name": org.get("name") or "",
                              **blank()}
        return rec

    for rows, fn in ((bat, add_batting), (bowl, add_bowling), (fld, add_fielding)):
        for row in rows or []:
            rec = slot(row)
            if rec is not None:
                fn(rec, row.get("statistics") or {})
    return out


def pack(rec: dict) -> list:
    return [(int(rec[k]) if k == "hs_not_out" else rec.get(k)) for k in KEYS]


def unpack(values) -> dict | None:
    if not isinstance(values, list) or len(values) < len(KEYS):
        return None
    rec = dict(zip(KEYS, values))
    rec["hs_not_out"] = bool(rec["hs_not_out"])
    return rec


def merge(records: list[dict]) -> dict:
    """Several profiles' records as one: sums, and the best high score and best
    bowling of them. A boundary total is known only if every profile has it."""
    out = blank()
    have = [r for r in records if r]
    if not have:
        return out
    for k in SUMMED:
        out[k] = sum(_i(r.get(k)) for r in have)
    # Runs with no balls beside them were scored where balls were not counted:
    # the merged balls faced (and so the strike rate) cannot be known.
    if any(_i(r.get("runs")) > 0 and not _i(r.get("balls_faced")) for r in have):
        out["balls_faced"] = None
    for k in NULLABLE_SUMS:
        vals = [r.get(k) for r in have]
        out[k] = None if any(v is None for v in vals) else sum(vals)
    top = max(have, key=lambda r: (_i(r.get("hs")), bool(r.get("hs_not_out"))))
    out["hs"], out["hs_not_out"] = _i(top.get("hs")), bool(top.get("hs_not_out"))
    bests = [r for r in have if r.get("best_w") is not None]
    if bests:
        b = min(bests, key=lambda r: (-r["best_w"], r.get("best_r") if r.get("best_r") is not None else 999))
        out["best_w"], out["best_r"] = b["best_w"], b.get("best_r")
    return out


def overs(balls: int) -> str:
    """Balls bowled as cricket overs: 45 -> '7.3'."""
    b = _i(balls)
    return f"{b // 6}.{b % 6}" if b % 6 else str(b // 6)


def rates(rec: dict) -> dict:
    """Averages, strike rates and economy, worked out from the totals. None
    wherever the totals cannot give one."""
    outs = _i(rec.get("inns")) - _i(rec.get("not_outs"))
    bf, balls, wk = _i(rec.get("balls_faced")), _i(rec.get("balls")), _i(rec.get("wickets"))
    runs, conceded = _i(rec.get("runs")), _i(rec.get("bowl_runs"))
    return {
        "bat_avg": round(runs / outs, 2) if outs > 0 else None,
        "bat_sr": round(runs * 100 / bf, 2) if bf > 0 else None,
        "bowl_avg": round(conceded / wk, 2) if wk > 0 else None,
        "bowl_sr": round(balls / wk, 2) if wk > 0 and balls > 0 else None,
        "econ": round(conceded * 6 / balls, 2) if balls > 0 else None,
        "overs": overs(balls) if balls > 0 else None,
        "hs_text": (f"{_i(rec.get('hs'))}{'*' if rec.get('hs_not_out') else ''}" if _i(rec.get("inns")) else None),
        "best_text": (f"{rec['best_w']}/{rec['best_r']}" if rec.get("best_w") is not None and rec.get("best_r") is not None
                      else None),
    }


def with_rates(rec: dict) -> dict:
    """The record and its rates. A club's own record (``club_rates``, see
    ``association_club_data.record``) keeps the club's strike rate and economy,
    which count only the innings and spells that carry balls; a merge has none
    and works them out from its totals."""
    out = {**{k: rec.get(k) for k in KEYS}, **rates(rec)}
    for k, v in (rec.get("club_rates") or {}).items():
        if k in out and v is not None:
            out[k] = v
    return out
