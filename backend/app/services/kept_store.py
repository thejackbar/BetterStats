"""Where `milestone_cache` and `leaderboard_cache` keep their lists between restarts.

The two caches hold their lists in memory for speed. This module is the copy on disk (table
`kept_stats_cache`, services/kept_cache_ddl.py), so a deploy or a restart does not send every club back to a
cold, several-second build. It is a plain store and nothing more: the caches decide what is fresh.

  * NEVER RAISES. A cache that cannot read or write its copy behaves as it did before this existed (it builds,
    and keeps the result in memory). Every failure is logged and returned as "nothing there".
  * WRITES ARE FIRE-AND-FORGET (`spawn`): a build never waits for, or fails on, the write behind it.
  * A WRITE NEVER REPLACES A NEWER ROW. Two builds can finish out of order; the older one loses.
  * TAGGED JSON. Rows hold UUIDs and Decimals as well as plain values, and the router and FastAPI treat those
    differently from strings, so they are written as `{"__t": "uuid", "v": ...}` and read back as the same type.
    A value the codec does not know raises at write time, the row is skipped and the cache stays in memory only.
  * VERSIONED. Each cache passes a `VERSION` it bumps when the shape of a row changes (stats guide rule 17); a
    row of another version is ignored. A row is deleted with its club (ON DELETE CASCADE).
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import math
import uuid
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import text

logger = logging.getLogger(__name__)

_tasks: set[asyncio.Task] = set()   # a task nobody holds can be collected mid-run


def spawn(coro) -> bool:
    """Run a store write in the background. No running loop (a script): drop it, the cache stays in memory."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        return False
    task = loop.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True


# ── codec ───────────────────────────────────────────────────────────────────────────────────────

def _enc(o: Any) -> Any:
    if o is None or isinstance(o, (bool, int, str)):
        return o
    if isinstance(o, float):
        return o if math.isfinite(o) else {"__t": "float", "v": repr(o)}
    if isinstance(o, uuid.UUID):
        return {"__t": "uuid", "v": str(o)}
    if isinstance(o, Decimal):
        return {"__t": "decimal", "v": str(o)}
    if isinstance(o, datetime.datetime):      # before date: a datetime is a date
        return {"__t": "datetime", "v": o.isoformat()}
    if isinstance(o, datetime.date):
        return {"__t": "date", "v": o.isoformat()}
    if isinstance(o, tuple):
        return {"__t": "tuple", "v": [_enc(x) for x in o]}
    if isinstance(o, list):
        return [_enc(x) for x in o]
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if not isinstance(k, str):
                raise TypeError(f"non-string key {k!r}")
            if k == "__t":
                raise TypeError("a row may not use the key '__t'")
            out[k] = _enc(v)
        return out
    raise TypeError(f"cannot keep a {type(o).__name__}")


def _dec(o: Any) -> Any:
    if isinstance(o, list):
        return [_dec(x) for x in o]
    if isinstance(o, dict):
        if set(o) == {"__t", "v"}:
            t, v = o["__t"], o["v"]
            if t == "uuid":
                return uuid.UUID(v)
            if t == "decimal":
                return Decimal(v)
            if t == "datetime":
                return datetime.datetime.fromisoformat(v)
            if t == "date":
                return datetime.date.fromisoformat(v)
            if t == "tuple":
                return tuple(_dec(x) for x in v)
            if t == "float":
                return float(v)
        return {k: _dec(v) for k, v in o.items()}
    return o


def encode(obj: Any) -> str:
    return json.dumps(_enc(obj), separators=(",", ":"), allow_nan=False)


def decode(blob: str) -> Any:
    return _dec(json.loads(blob))


# ── the table ───────────────────────────────────────────────────────────────────────────────────

async def load(cache: str, key: str, version: int) -> Optional[tuple[float, Any, Any]]:
    """`(built_epoch, payload, meta)` for one kept list, or None if there is none, it is another version or
    it cannot be read."""
    from app.models.db import async_session_maker  # lazy: the verification suites never open a database
    try:
        async with async_session_maker() as session:
            row = (await session.execute(text(
                "SELECT built_epoch, payload::text, meta::text FROM kept_stats_cache "
                "WHERE cache = :c AND cache_key = :k AND version = :v"),
                {"c": cache, "k": key, "v": version})).first()
        if row is None:
            return None
        return float(row[0]), decode(row[1]), (json.loads(row[2]) if row[2] else {})
    except Exception:
        logger.exception("kept cache: could not read %s %s", cache, key)
        return None


async def save(cache: str, org_id, key: str, version: int, built_epoch: float, payload: Any, meta: Any) -> bool:
    """Write one kept list. An older build never replaces a newer row. Returns False when nothing was written."""
    from app.models.db import async_session_maker
    try:
        blob = encode(payload)
        meta_blob = json.dumps(meta, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        logger.exception("kept cache: %s %s holds a value that cannot be kept; staying in memory only", cache, key)
        return False
    try:
        async with async_session_maker() as session:
            await session.execute(text("""
                INSERT INTO kept_stats_cache
                    (cache, cache_key, organisation_id, version, built_epoch, built_at, meta, payload)
                VALUES (:c, :k, CAST(:o AS uuid), :v, :e, to_timestamp(:e), CAST(:m AS jsonb), CAST(:p AS jsonb))
                ON CONFLICT (cache, cache_key) DO UPDATE SET
                    organisation_id = EXCLUDED.organisation_id, version = EXCLUDED.version,
                    built_epoch = EXCLUDED.built_epoch, built_at = EXCLUDED.built_at,
                    meta = EXCLUDED.meta, payload = EXCLUDED.payload
                WHERE kept_stats_cache.built_epoch <= EXCLUDED.built_epoch
            """), {"c": cache, "k": key, "o": str(org_id), "v": version, "e": built_epoch,
                   "m": meta_blob, "p": blob})
            await session.commit()
        return True
    except Exception:
        logger.exception("kept cache: could not write %s %s", cache, key)
        return False


async def load_meta(cache: str, org_id, version: int) -> list[tuple[str, Any]]:
    """`(cache_key, meta)` for every kept list of one club, most recently built first. Used to find which
    boards a club has been asked for after a restart."""
    from app.models.db import async_session_maker
    try:
        async with async_session_maker() as session:
            rows = (await session.execute(text(
                "SELECT cache_key, meta::text FROM kept_stats_cache "
                "WHERE cache = :c AND organisation_id = CAST(:o AS uuid) AND version = :v "
                "ORDER BY built_epoch DESC"),
                {"c": cache, "o": str(org_id), "v": version})).all()
        return [(r[0], json.loads(r[1]) if r[1] else {}) for r in rows]
    except Exception:
        logger.exception("kept cache: could not list %s for org %s", cache, org_id)
        return []


async def forget(cache: str, key: str) -> None:
    """Delete one kept list. Never raises."""
    from app.models.db import async_session_maker
    try:
        async with async_session_maker() as session:
            await session.execute(text("DELETE FROM kept_stats_cache WHERE cache = :c AND cache_key = :k"),
                                  {"c": cache, "k": key})
            await session.commit()
    except Exception:
        logger.exception("kept cache: could not delete %s %s", cache, key)


# ── player pages (table kept_player_pages) ───────────────────────────────────────────────────────

async def save_page(page_key: str, org_id, player_id, template: str, query: str, hidden: str, version: int,
                    built_epoch: float, media_type: str, body: bytes) -> bool:
    """Write one kept response (`body` already compressed). An older build never replaces a newer row."""
    from app.models.db import async_session_maker
    try:
        async with async_session_maker() as session:
            await session.execute(text("""
                INSERT INTO kept_player_pages
                    (page_key, organisation_id, player_id, template, query, hidden, version, built_epoch,
                     media_type, body)
                VALUES (:k, CAST(:o AS uuid), CAST(:p AS uuid), :t, :q, :h, :v, :e, :m, :b)
                ON CONFLICT (page_key) DO UPDATE SET
                    version = EXCLUDED.version, built_epoch = EXCLUDED.built_epoch,
                    media_type = EXCLUDED.media_type, body = EXCLUDED.body
                WHERE kept_player_pages.built_epoch <= EXCLUDED.built_epoch
            """), {"k": page_key, "o": str(org_id), "p": str(player_id), "t": template, "q": query, "h": hidden,
                   "v": version, "e": built_epoch, "m": media_type, "b": body})
            await session.commit()
        return True
    except Exception:
        logger.exception("kept cache: could not write player page %s", template)
        return False


async def load_page(page_key: str, version: int) -> Optional[tuple[float, str, bytes]]:
    """`(built_epoch, media_type, compressed body)`, or None if there is none, it is another version or it
    cannot be read."""
    from app.models.db import async_session_maker
    try:
        async with async_session_maker() as session:
            row = (await session.execute(text(
                "SELECT built_epoch, media_type, body FROM kept_player_pages WHERE page_key = :k AND version = :v"),
                {"k": page_key, "v": version})).first()
        if row is None:
            return None
        return float(row[0]), row[1], bytes(row[2])
    except Exception:
        logger.exception("kept cache: could not read a player page")
        return None


async def prune_pages(org_id, keep_player_ids: list[str]) -> int:
    """Delete a club's kept responses for every player not in `keep_player_ids`. Returns rows removed (0 on a
    failure). Never raises."""
    from app.models.db import async_session_maker
    try:
        async with async_session_maker() as session:
            res = await session.execute(text(
                "DELETE FROM kept_player_pages WHERE organisation_id = CAST(:o AS uuid) "
                "AND NOT (player_id = ANY(CAST(:ids AS uuid[])))"),
                {"o": str(org_id), "ids": list(keep_player_ids)})
            await session.commit()
            return res.rowcount or 0
    except Exception:
        logger.exception("kept cache: could not prune player pages for org %s", org_id)
        return 0


__all__ = ["spawn", "encode", "decode", "load", "save", "load_meta", "forget", "save_page", "load_page",
           "prune_pages"]
