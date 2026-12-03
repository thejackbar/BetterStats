"""Live progress of one club's public-page rebuild, for the All Clubs panel.

The panel's bar used to move once per CLUB, so a single large club sat at 0% for minutes. Every cache now reports the
units it works through (a kept request, a StatLab report, a player page) and Records also reports each query inside a
build, so the bar moves every few seconds while a club is building.

  begin(org, kind, total)   the cache knows how many units it has
  tick(org, kind)           one unit done
  end(org, kind)            the part is finished (whether or not it ran every unit)
  unit(org, kind)           context manager: the code inside is ONE unit, and may call `hint(done, expected)`
  hint(done, expected)      sub-progress of the unit being worked on, from deep inside a builder
  snapshot(org)             what the panel shows

Nothing here raises, and nothing here changes what a cache builds: it only counts. A part that never reports stays at 0
until the job moves past it (`public_cache._job` calls `end`), so a cache that skipped its work cannot hold the bar back.
"""
from __future__ import annotations

import contextvars
import time
from contextlib import contextmanager

# kind -> (label, share of the club's bar). The shares are a judgement, not a measure of time. One real rebuild (v9.170.3.1,
# Bannockburn) took about 30 s for the four stores together and over 3 minutes for the default pages, so those carry the
# most weight after the player pages. Revisit when a few clubs' timings are in the log.
PARTS = {
    "milestone": ("Milestones in reach", 0.02),
    "board": ("Leaderboard", 0.06),
    "records": ("Records", 0.10),
    "statlab": ("StatLab reports", 0.05),
    "defaults": ("Default filter pages", 0.30),
    "players": ("Player pages", 0.47),
}

_parts: dict[tuple, dict] = {}
_last_tick: dict[str, float] = {}
_current: contextvars.ContextVar = contextvars.ContextVar("rebuild_progress_unit", default=None)


def _touch(org: str) -> None:
    _last_tick[org] = time.monotonic()


def forget(org) -> None:
    org = str(org)
    for k in [k for k in _parts if k[0] == org]:
        _parts.pop(k, None)
    _last_tick.pop(org, None)


def begin(org, kind: str, total: int) -> None:
    try:
        org = str(org)
        _parts[(org, kind)] = {"done": 0, "total": max(int(total), 0), "partial": 0.0, "finished": False}
        _touch(org)
    except Exception:
        pass


def tick(org, kind: str, n: int = 1) -> None:
    try:
        p = _parts.get((str(org), kind))
        if p is None:
            return
        p["done"] = min(p["done"] + n, p["total"]) if p["total"] else p["done"] + n
        p["partial"] = 0.0
        _touch(str(org))
    except Exception:
        pass


def end(org, kind: str) -> None:
    try:
        org = str(org)
        p = _parts.setdefault((org, kind), {"done": 0, "total": 0, "partial": 0.0, "finished": True})
        p["finished"] = True
        p["partial"] = 0.0
        _touch(org)
    except Exception:
        pass


@contextmanager
def unit(org, kind: str):
    token = _current.set((str(org), kind))
    try:
        yield
    finally:
        _current.reset(token)


def hint(done: int, expected: int) -> None:
    """Sub-progress of the unit being worked on (queries run so far of those expected). Capped below a whole unit:
    only `tick` completes one."""
    try:
        cur = _current.get()
        if cur is None or expected <= 0:
            return
        p = _parts.get(cur)
        if p is None:
            return
        frac = min(max(done / expected, 0.0), 0.95)
        if frac > p["partial"]:
            p["partial"] = frac
            _touch(cur[0])
    except Exception:
        pass


def part_fraction(p: dict | None) -> float:
    if p is None:
        return 0.0
    if p["finished"]:
        return 1.0
    if p["total"] <= 0:
        return 0.0
    return min((p["done"] + p["partial"]) / p["total"], 1.0)


def snapshot(org) -> dict:
    """`{"parts": [{key, label, done, total, state}], "fraction": 0..1, "since_progress": seconds}` for one club."""
    org = str(org)
    parts, fraction = [], 0.0
    for kind, (label, share) in PARTS.items():
        p = _parts.get((org, kind))
        f = part_fraction(p)
        fraction += share * f
        state = "waiting" if p is None else "done" if p["finished"] else "building"
        parts.append({"key": kind, "label": label, "state": state,
                      "done": 0 if p is None else p["done"], "total": 0 if p is None else p["total"]})
    since = None if org not in _last_tick else round(max(0.0, time.monotonic() - _last_tick[org]), 1)
    return {"parts": parts, "fraction": round(min(fraction, 1.0), 4), "since_progress": since}
