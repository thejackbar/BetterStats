"""BetterImport — overlap-safe historical CSV/XLSX import (onboarding tool).

Flow (stateless until commit):
  1. POST /preview        — upload a file → parsed grid + auto column mapping.
  2. POST /resolve        — {rows, mapping, overrides} → matched players/seasons
                            + the "GR + residual = final" reconciliation preview.
                            Called repeatedly as the user adjusts mapping/matches.
  3. POST /commit         — writes imported_stats (the club's truth) and runs the
                            reconciler so the non-GR remainder shows. Audit-logged.
  4. GET  /               — list past imports.   POST /{batch}/undo — reverse one.

The guarantee lives in services/import_reconcile (GR wins per season, a career
residual catches the gap). This router only parses, matches, and persists truth;
it never adds a club's total to GR directly.

Gated by MANAGE_MANUAL_ENTRIES — a free, core onboarding capability (the import
is a historical-data tool and reuses the manual-entries audit/undo log).
"""

from __future__ import annotations

import io
import csv
import uuid
from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select, delete as sa_delete, func, text, update as sa_update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.capabilities import (
    MANAGE_MANUAL_ENTRIES, require_cap,
)  # route gates added by the access audit
from app.auth.capabilities import MANAGE_MANUAL_ENTRIES, require_cap
from app.models.db import (
    Grade, ImportBatch, ImportedStat, Organisation, Player, Season, User, get_db,
)
from app.routers.auth import get_current_club, get_current_user
from app.routers.manual_entries import _log_edit, _recompute_milestones
from app.services import import_cleanup as cleanup
from app.services import public_cache
from app.services import import_ingest as ingest
from app.services import import_reconcile as recon
from app.services.grade_labels import suggest_categories, suggest_category
from app.services.season_resolve import season_start_year, season_year_for_date

# A committed import (and the undo of one) changes what the club's public pages show: rebuild their kept
# answers after it (services/public_cache.py). The preview and resolve steps are skipped there.
router = APIRouter(prefix="/club-admin/imports", tags=["imports"],
                   dependencies=[Depends(public_cache.rebuild_after("import"))])

MAX_UPLOAD_BYTES = 8 * 1024 * 1024


# ── request bodies ────────────────────────────────────────────────────────────

class ResolveRequest(BaseModel):
    rows: list[dict] = []
    mapping: dict = {}                  # field -> column header (or {"column": ...})
    granularity: str = "career"         # career | season
    # Only used when the name arrives as one combined column (mapping.player_name) —
    # ignored once mapping.player_first_name/player_last_name are mapped instead,
    # since separate columns need no word-order guess. See ingest.resolve_row_name.
    name_format: str = "auto"           # auto | first_last | last_first
    player_overrides: dict = {}         # raw_name -> player_id | "__new__" | "__skip__"
    season_overrides: dict = {}         # raw_label -> season_id | "__prior__"
    grade_overrides: dict = {}          # raw_label -> grade_name | "__none__"
    # A historical summary that stops at a season: the LAST season the sheet
    # covers, written as the club writes it ("2004/05"). Empty = the sheet is
    # the whole career as at today (the ordinary import). See _through().
    through_season: Optional[str] = None


class CommitRequest(ResolveRequest):
    filename: Optional[str] = None


# ── helpers ───────────────────────────────────────────────────────────────────

def _col(mapping: dict, field: str) -> Optional[str]:
    v = mapping.get(field)
    if isinstance(v, dict):
        return v.get("column")
    return v or None


def _row_values(row: dict, mapping: dict) -> dict:
    """{field: raw_cell} for every mapped field that has a column in this row."""
    out = {}
    for field in ingest.ALL_FIELDS:
        col = _col(mapping, field)
        if col is not None and col in row:
            out[field] = row[col]
    return out


def _through(req: ResolveRequest) -> tuple:
    """(start year, label) of the last season a historical summary covers, or
    (None, None) for an ordinary import.

    Only a consecutive pair ("2004/05") is read: a bare year is ambiguous (the
    book that ends "2005" may mean the season that finished in 2005, or the
    one that began in it), and a wrong guess either drops a season of the
    book or adds one the online data already holds. The preview echoes the
    label back so the person importing can see what was understood.
    """
    raw = (req.through_season or "").strip()
    if not raw:
        return None, None
    year = season_start_year(raw)
    if year is None or not (1850 <= year <= date.today().year + 1):
        raise HTTPException(
            422,
            f"“{raw}” is not a season. Write the last season your book covers as two years, like 2004/05.")
    return year, recon.through_label_for(year)


def _label_start_year(label: str) -> Optional[int]:
    """The year a sheet's season label starts in ("2004/05" -> 2004, "2005" -> 2005)."""
    year = season_start_year(label)
    if year is not None:
        return year
    years = ingest._season_years(label)
    return min(years) if years else None


def _truth_metrics(truth: dict) -> dict:
    """Canonical metric dict from a parsed truth dict (reuses the GR mapper)."""
    return recon.imported_to_metrics(SimpleNamespace(**truth))


async def _org_players(db: AsyncSession, org_id) -> list:
    rows = (await db.execute(select(Player).where(Player.organisation_id == org_id))).scalars().all()
    return [(str(p.id), (p.display_name_override or p.name or "")) for p in rows]


async def _org_seasons(db: AsyncSession, org_id) -> list:
    rows = (await db.execute(select(Season).where(Season.organisation_id == org_id))).scalars().all()
    return [(str(s.id), s.name or "", s.year) for s in rows]


async def _org_grade_options(db: AsyncSession, org_id) -> list:
    """This org's distinct, merge-resolved grade names — the same name-space
    ``aggregations._GRADE_MATCH`` groups by — with rough games/players/runs so
    the matching step can show "does this look right" context. Mirrors the
    canonical-resolution walk ``admin.py::list_grades_with_stats`` already does
    for the (unrelated) grade-merge admin tool; kept as its own small copy here
    rather than a shared import so the two features stay decoupled.
    """
    raw = (await db.execute(
        text("""
            SELECT gr.name AS grade_name,
                   COALESCE(MAX(gr.display_name_override), gr.name) AS display_name,
                   COUNT(DISTINCT g.id) AS games,
                   COUNT(DISTINCT bi.player_id) AS players,
                   COALESCE(SUM(bi.runs), 0) AS runs
            FROM grades gr
            JOIN seasons s ON s.id = gr.season_id
            LEFT JOIN v_effective_games g ON g.grade_id = gr.id
            LEFT JOIN v_effective_batting_innings bi ON bi.game_id = g.id
            WHERE s.organisation_id = :org_id
            GROUP BY gr.name
        """),
        {"org_id": str(org_id)},
    )).mappings().all()
    if not raw:
        return []

    log_rows = (await db.execute(
        text("SELECT alias_name, canonical_name FROM grade_merge_logs WHERE org_id = :org_id AND undone_at IS NULL"),
        {"org_id": str(org_id)},
    )).mappings().all()
    alias_to_canonical = {r["alias_name"]: r["canonical_name"] for r in log_rows}

    def _resolve_canonical(name):
        seen = set()
        cur = name
        while cur in alias_to_canonical and cur not in seen:
            seen.add(cur)
            cur = alias_to_canonical[cur]
        return cur

    display_name_by_raw = {row["grade_name"]: row["display_name"] for row in raw}
    bucket: dict = {}
    for row in raw:
        canonical = _resolve_canonical(row["grade_name"])
        slot = bucket.setdefault(canonical, {
            "name": display_name_by_raw.get(canonical, canonical),
            "games": 0, "players": 0, "runs": 0,
        })
        slot["games"] += int(row["games"] or 0)
        slot["players"] = max(slot["players"], int(row["players"] or 0))
        slot["runs"] += int(row["runs"] or 0)

    return sorted(bucket.values(), key=lambda d: (d["name"] or "").lower())


def _apply_player_overrides(matches: dict, overrides: dict) -> None:
    for name, choice in (overrides or {}).items():
        if name not in matches:
            matches[name] = {"candidates": []}
        if choice == "__skip__":
            matches[name].update(player_id=None, status="skip")
        elif choice == "__new__":
            matches[name].update(player_id=None, status="new")
        elif choice:
            matches[name].update(player_id=str(choice), status="manual", confidence=1.0)


def _apply_season_overrides(matches: dict, overrides: dict) -> None:
    for label, choice in (overrides or {}).items():
        if label not in matches:
            matches[label] = {"candidates": []}
        if choice == "__prior__":
            matches[label].update(season_id=None, is_prior=True, status="prior")
        elif choice:
            matches[label].update(season_id=str(choice), is_prior=False, status="manual")


def _apply_grade_overrides(matches: dict, overrides: dict) -> None:
    for label, choice in (overrides or {}).items():
        if label not in matches:
            matches[label] = {"candidates": []}
        if choice == "__none__":
            # Explicit confirm: no matching online grade — group under the
            # sheet's own literal label (the pre-fix behaviour), now opt-in.
            matches[label].update(grade_name=label, status="own")
        elif choice:
            matches[label].update(grade_name=str(choice), status="manual")


def _resolved_grade_label(raw_label: Optional[str], gmatch: dict) -> Optional[str]:
    """The canonical grade name to group/store for a raw sheet label, or None.

    None means "leave ungraded" — the row folds into the safe whole-career GR
    comparison instead of being scoped to a grade GR has no matched coverage
    under (the exact failure mode this matching step exists to close).
    """
    if not raw_label:
        return None
    info = gmatch.get(raw_label) or {}
    return info.get("grade_name")


async def _resolve(db: AsyncSession, org_id, req: ResolveRequest) -> dict:
    """Shared core of /resolve and /commit: match + build the reconciliation
    preview. Returns everything the wizard's review screen needs, plus an
    internal ``_assignments`` list the commit step writes from."""
    name_col = _col(req.mapping, "player_name")
    first_col = _col(req.mapping, "player_first_name")
    last_col = _col(req.mapping, "player_last_name")
    season_col = _col(req.mapping, "season_label")
    grade_col = _col(req.mapping, "grade_label")
    if not name_col and not (first_col or last_col):
        raise HTTPException(422, "No column is mapped to the player name.")

    def row_name(r):
        return ingest.resolve_row_name(r, name_col=name_col, first_col=first_col,
                                        last_col=last_col, name_format=req.name_format)

    names = []
    labels = []
    raw_grade_labels = []
    for r in req.rows:
        nm = row_name(r)
        if nm and nm not in names:
            names.append(nm)
        if season_col:
            lb = str(r.get(season_col, "")).strip()
            if lb and lb not in labels:
                labels.append(lb)
        if grade_col:
            gl = str(r.get(grade_col, "")).strip()
            if gl and gl not in raw_grade_labels:
                raw_grade_labels.append(gl)

    players = await _org_players(db, org_id)
    seasons = await _org_seasons(db, org_id)
    grade_options = await _org_grade_options(db, org_id) if grade_col else []
    pmatch = ingest.match_players(names, players)
    # A short form of a club player's first name ("Steve" for "Steven") is
    # proposed and pre-selected, never written silently — import_ingest's note
    # on short forms says why each guard is there.
    suggestions = ingest.short_form_suggestions(names, players, pmatch)
    if suggestions:
        years_by_name: dict = {}
        if season_col:
            for r in req.rows:
                nm = row_name(r)
                if nm in suggestions:
                    years_by_name.setdefault(nm, set()).update(
                        ingest._season_years(str(r.get(season_col, ""))))
        ingest.apply_short_form_suggestions(
            pmatch, suggestions, req.player_overrides,
            {n: (min(v), max(v)) for n, v in years_by_name.items() if v},
            await recon.career_years(db, org_id, [s["player_id"] for s in suggestions.values()]))
    _apply_player_overrides(pmatch, req.player_overrides)
    smatch = ingest.match_seasons(labels, seasons) if season_col else {}
    _apply_season_overrides(smatch, req.season_overrides)
    gmatch = ingest.match_grades(raw_grade_labels, [g["name"] for g in grade_options]) if grade_col else {}
    _apply_grade_overrides(gmatch, req.grade_overrides)

    # Columns + names we'll summarise straight from the sheet, so the close-review
    # can show "this is what your sheet holds for this name" next to each
    # candidate's existing career (era + totals) and tell two same-surname players
    # apart (e.g. "Ferris, Mitchell" vs "Ferris, Martyn").
    games_col = _col(req.mapping, "games_played")
    sheet_runs_col = _col(req.mapping, "batting_runs")
    sheet_wkts_col = _col(req.mapping, "bowling_wickets")
    need_sheet = {n for n, m in pmatch.items() if m.get("status") in ("fuzzy", "ambiguous", "none", "suggested")}
    sheet_by_name: dict = {}

    is_season = req.granularity == "season" and bool(season_col)
    rounding = set()
    skipped_rows = 0
    items_by_player: dict = {}       # matched-player id -> reconcile items
    new_items_by_name: dict = {}     # create-new name  -> reconcile items
    name_by_pid: dict = {}

    def build_item(r, nm):
        truth, notes = ingest.row_to_truth(_row_values(r, req.mapping))
        for nt in notes:
            rounding.add(f"{nm}: {nt}")
        scope, season_id, is_prior = "career", None, False
        if is_season:
            lb = str(r.get(season_col, "")).strip()
            sm = smatch.get(lb) or {}
            if sm.get("is_prior"):
                scope, is_prior = "career", True
            elif sm.get("season_id"):
                scope, season_id = "season", sm["season_id"]
            else:
                scope, season_id = "season", None  # unmatched → folds into residual
        raw_grade = str(r.get(grade_col, "")).strip() if grade_col else None
        return {
            "scope": scope, "season_id": (uuid.UUID(season_id) if season_id else None),
            "is_prior_bucket": is_prior, "metrics": _truth_metrics(truth),
            "season_label": (str(r.get(season_col, "")).strip() if season_col else None),
            "grade_label": _resolved_grade_label(raw_grade, gmatch),
            "raw_grade_label": raw_grade,
            "truth": truth,
        }

    for r in req.rows:
        nm = row_name(r)
        if not nm:
            continue
        if nm in need_sheet:
            sm = sheet_by_name.setdefault(nm, {"games": 0, "runs": 0, "wickets": 0, "years": set()})
            if games_col:
                sm["games"] += ingest.to_int(r.get(games_col)) or 0
            if sheet_runs_col:
                sm["runs"] += ingest.to_int(r.get(sheet_runs_col)) or 0
            if sheet_wkts_col:
                sm["wickets"] += ingest.to_int(r.get(sheet_wkts_col)) or 0
            if season_col:
                sm["years"] |= ingest._season_years(str(r.get(season_col, "")))
        pm = pmatch.get(nm) or {}
        pid = pm.get("player_id")
        if pid:
            items_by_player.setdefault(pid, []).append(build_item(r, nm))
            name_by_pid[pid] = nm
        elif pm.get("status") == "new":
            new_items_by_name.setdefault(nm, []).append(build_item(r, nm))
        else:
            skipped_rows += 1

    # Grade-scope the preview exactly like the commit-time reconciler does
    # (services/import_reconcile.reconcile_imported_totals, migration 154):
    # a grade-labelled group's "what GR already has" must be that grade's own
    # coverage, not the player's whole cross-grade history, or the preview
    # would show a residual the commit wouldn't actually produce.
    # A sheet naming several teams is the players' whole book and is compared
    # against their whole GR record (recon.is_team_labelled) — the same call
    # the commit makes, or the preview would promise figures the commit won't
    # write. The club's EARLIER uploads count too, since the commit reconciles
    # every imported row the club holds, not just this sheet's.
    prior_labels = (await db.execute(
        select(ImportedStat.grade_label).where(ImportedStat.organisation_id == org_id).distinct()
    )).scalars().all()
    team_labelled = recon.is_team_labelled(
        [recon._grade_key(g) for g in prior_labels]
        + [recon._grade_key(it.get("grade_label"))
           for its in list(items_by_player.values()) + list(new_items_by_name.values()) for it in its]
    )
    # A sheet that stops at a season is compared against the online record up
    # to that season only, and as a whole book (the commit does the same: see
    # recon.reconcile_imported_totals), so a grade label never narrows it.
    cut, cut_label = _through(req)
    items_by_player_grade: dict = {}
    for pid_str, items in items_by_player.items():
        for it in items:
            grade = None if (team_labelled or cut is not None) else recon._grade_key(it.get("grade_label"))
            items_by_player_grade.setdefault((pid_str, grade), []).append(it)
    year_by_season = await recon.season_years(db, org_id)

    ungraded_pids = [uuid.UUID(pid) for pid, grade in items_by_player_grade if grade is None]
    grade_labels = sorted({grade for _pid, grade in items_by_player_grade if grade is not None})
    # An ordinary sheet is the career as at today's upload, as the commit will
    # read it (recon.seasons_after_upload): a season the club has not started yet
    # is not in it.
    after_upload = (await recon.seasons_after_upload(db, org_id, date.today())
                    if cut is None else None)
    gr_by_player = await recon.fetch_gr_by_player(db, org_id, ungraded_pids, through_year=cut,
                                                  exclude_season_ids=after_upload)
    # Everything the online sources hold, for the part after the cut-off.
    gr_all_by_player = (await recon.fetch_gr_by_player(db, org_id, ungraded_pids)
                        if cut is not None else gr_by_player)
    gr_by_grade: dict = {}
    for grade in grade_labels:
        grade_pids = [uuid.UUID(pid) for pid, g in items_by_player_grade if g == grade]
        gr_by_grade[grade] = await recon.fetch_gr_by_player_for_grade(db, org_id, grade_pids, grade)
    # The club's own typed games are settled against the sheet season by season, as in the commit.
    typed_by_player = await recon.fetch_typed_by_player(db, org_id, ungraded_pids)
    labelled_pids = [uuid.UUID(pid) for pid, g in items_by_player_grade if g is not None]
    typed_by_label = await recon.fetch_typed_by_player(db, org_id, labelled_pids, by_grade=True)
    known_keys = await recon.known_grade_keys(db, org_id) if labelled_pids else set()

    preview_by_player: dict = {}
    for (pid_str, grade), items in items_by_player_grade.items():
        club, import_seasons = recon.assemble_club_inputs(items)
        gr_pool = gr_by_grade[grade] if grade is not None else gr_by_player
        gr = gr_pool.get(uuid.UUID(pid_str), {"season_ids": set(), "totals": None})
        gr_tot = gr["totals"] if gr["totals"] is not None else recon._blank()
        covered = gr["season_ids"] if grade is not None else recon.covered_by_year(gr["season_ids"], year_by_season)
        if grade is None:
            s = recon.summarize_typed(
                club, gr_tot, import_seasons, covered, typed_by_player.get(uuid.UUID(pid_str)), year_by_season)
        else:
            s = recon.summarize_typed(
                club, gr_tot, import_seasons, covered,
                recon.typed_for_label(typed_by_label.get(uuid.UUID(pid_str)), grade, known_keys), year_by_season)
        agg = preview_by_player.setdefault(pid_str, {
            "player_id": pid_str, "player_name": name_by_pid.get(pid_str), "new": False,
            "club_games": 0, "club_runs": 0, "gr_games": 0, "gr_runs": 0,
            "residual_games": 0, "residual_runs": 0, "final_games": 0, "final_runs": 0,
            "online_after_games": 0, "online_after_runs": 0,
            "season_deltas": 0, "gr_exceeds": False,
        })
        # What online holds beyond the sheet's cut-off is added to the final
        # untouched (the reconciler never subtracts from it).
        gr_all = (gr_all_by_player.get(uuid.UUID(pid_str)) or {}).get("totals") or recon._blank()
        after_games = max(0, gr_all["matches"] - s["gr"]["matches"]) if cut is not None else 0
        after_runs = max(0, gr_all["runs"] - s["gr"]["runs"]) if cut is not None else 0
        agg["club_games"] += club.get("matches", 0)
        agg["club_runs"] += club.get("runs", 0)
        agg["gr_games"] += s["gr"]["matches"]
        agg["gr_runs"] += s["gr"]["runs"]
        agg["residual_games"] += (s["residual"] or {}).get("matches", 0)
        agg["residual_runs"] += (s["residual"] or {}).get("runs", 0)
        agg["online_after_games"] += after_games
        agg["online_after_runs"] += after_runs
        agg["final_games"] += s["final"]["matches"] + after_games
        agg["final_runs"] += s["final"]["runs"] + after_runs
        agg["season_deltas"] += s["season_delta_count"]
        agg["gr_exceeds"] = agg["gr_exceeds"] or s["gr_exceeds"]

    preview = list(preview_by_player.values())
    # Create-new players have no GR — their full club totals are added as-is.
    for nm, items in new_items_by_name.items():
        club, import_seasons = recon.assemble_club_inputs(items)
        preview.append({
            "player_id": None, "player_name": nm, "new": True,
            "club_games": club.get("matches", 0), "club_runs": club.get("runs", 0),
            "gr_games": 0, "gr_runs": 0,
            "residual_games": club.get("matches", 0), "residual_runs": club.get("runs", 0),
            "online_after_games": 0, "online_after_runs": 0,
            "final_games": club.get("matches", 0), "final_runs": club.get("runs", 0),
            "season_deltas": len(import_seasons), "gr_exceeds": False,
        })
    preview.sort(key=lambda x: x["final_games"], reverse=True)

    # Enrich every candidate with its career-at-this-club (seasons span + totals)
    # and attach the sheet's own summary per unresolved name — the raw material the
    # review screen shows so you can pick the right player from just "Ferris M".
    cand_ids = {c["player_id"] for m in pmatch.values()
                for c in (m.get("candidates") or []) if c.get("player_id")}
    cand_stats = await recon.fetch_gr_by_player(db, org_id, [uuid.UUID(i) for i in cand_ids]) if cand_ids else {}
    year_by_season = {sid: yr for sid, _n, yr in seasons}

    def _cand_summary(pid_str):
        g = cand_stats.get(uuid.UUID(pid_str))
        tot = g["totals"] if (g and g["totals"]) else {}
        yrs = sorted(y for y in (year_by_season.get(str(s)) for s in (g["season_ids"] if g else ())) if y)
        return {
            "seasons": len(g["season_ids"]) if g else 0,
            "matches": tot.get("matches", 0), "runs": tot.get("runs", 0), "wickets": tot.get("wickets", 0),
            "first_year": (yrs[0] if yrs else None), "last_year": (yrs[-1] if yrs else None),
        }

    for m in pmatch.values():
        for c in (m.get("candidates") or []):
            if c.get("player_id"):
                c["stats"] = _cand_summary(c["player_id"])
    for n in need_sheet:
        sm = sheet_by_name.get(n)
        if sm:
            pmatch[n]["sheet"] = {
                "games": sm["games"], "runs": sm["runs"], "wickets": sm["wickets"],
                "first_year": (min(sm["years"]) if sm["years"] else None),
                "last_year": (max(sm["years"]) if sm["years"] else None),
            }

    warnings = []
    unresolved = [n for n, m in pmatch.items()
                  if not m.get("player_id") and m.get("status") not in ("skip", "new")]
    if unresolved:
        warnings.append(f"{len(unresolved)} player name(s) need a match before import: "
                        + ", ".join(unresolved[:8]) + ("…" if len(unresolved) > 8 else ""))
    ambiguous = [n for n, m in pmatch.items() if m.get("status") == "ambiguous"]
    if ambiguous:
        warnings.append(f"{len(ambiguous)} name(s) match two players — merge those first: "
                        + ", ".join(ambiguous[:5]))
    exceed = [p["player_name"] for p in preview if p["gr_exceeds"]]
    if exceed:
        warnings.append("Online (GR) data already shows more than your sheet for: "
                        + ", ".join(exceed[:5]) + " — we'll show the higher online figure.")
    # An unmatched season is not an error — its figures still count towards the
    # career — but they stop being a season, so the season-by-season table goes
    # quiet about years the club can see in its own book. Reported live by a
    # club whose sheet ran back to 2010/11 while only three seasons existed.
    season_unmatched = [lb for lb, m in smatch.items()
                        if not m.get("season_id") and not m.get("is_prior")]
    if season_unmatched:
        warnings.append(
            f"{len(season_unmatched)} season(s) in your sheet don't exist yet: "
            + ", ".join(season_unmatched[:8]) + ("…" if len(season_unmatched) > 8 else "")
            + " — create them on the Seasons step to keep those years on the season-by-season "
              "table. Left as they are, their figures still count towards each player's career "
              "but arrive as one 'Prior Seasons & Adjustments' line instead of their own seasons."
        )
    grade_unresolved = [lb for lb, m in gmatch.items() if m.get("status") in ("fuzzy", "none")]
    if grade_unresolved:
        warnings.append(
            f"{len(grade_unresolved)} grade/team label(s) aren't matched to an online grade: "
            + ", ".join(grade_unresolved[:8]) + ("…" if len(grade_unresolved) > 8 else "")
            + " — for now that part is compared against the player's whole career instead of just "
              "that grade (safe, but can under-count). Match them on the Grades step, or confirm "
              "‘no online equivalent’ if the grade genuinely predates online records."
        )

    if cut is not None:
        if cut >= season_year_for_date(date.today()):
            warnings.append(
                f"{cut_label} is the current season. A summary that runs up to today is an ordinary "
                "import: leave the cut-off blank so the online data is not compared against a book that has no end.")
        if season_col:
            past = sorted({lb for lb in labels if (_label_start_year(lb) or 0) > cut})
            if past:
                warnings.append(
                    f"{len(past)} season(s) in your sheet come after {cut_label}: " + ", ".join(past[:8])
                    + ("…" if len(past) > 8 else "")
                    + ". A summary that stops at "
                      f"{cut_label} should not hold them. Any the online data already has are dropped; the rest are added as they stand.")
        # An earlier ordinary (whole-career) import for the same player is a
        # second claim on the same career. Each kind is reconciled on its own,
        # so both would add their share: say so, and let a person decide which
        # one to undo.
        pids_in_sheet = [uuid.UUID(p) for p in items_by_player]
        if pids_in_sheet:
            plain = (await db.execute(
                select(ImportedStat.player_id).join(ImportBatch, ImportBatch.id == ImportedStat.import_batch_id)
                .where(ImportedStat.organisation_id == org_id, ImportedStat.player_id.in_(pids_in_sheet),
                       ImportBatch.through_year.is_(None)).distinct()
            )).scalars().all()
            doubled = sorted(name_by_pid.get(str(p)) or str(p) for p in plain)
            if doubled:
                warnings.append(
                    f"{len(doubled)} player(s) already have an earlier whole-career import: "
                    + ", ".join(doubled[:8]) + ("…" if len(doubled) > 8 else "")
                    + f". That import and this one up to {cut_label} are reconciled separately and both add their "
                      "share, so a figure can be counted twice. If this sheet replaces the earlier one, undo it for "
                      "those players first (Past imports, then Undo just this player).")
        if grade_col:
            warnings.append(
                f"A summary that stops at {cut_label} is compared against each player's whole online record "
                "up to that season, so its grade labels are kept on the rows but never narrow the comparison.")

    return {
        "through": ({"year": cut, "label": cut_label} if cut is not None else None),
        "granularity": "season" if is_season else "career",
        "columns_used": {f: _col(req.mapping, f) for f in ingest.ALL_FIELDS if _col(req.mapping, f)},
        "players": [{"raw_name": n, **m} for n, m in pmatch.items()],
        "seasons": [{"raw_label": lb, **m} for lb, m in smatch.items()],
        "grades": [{"raw_label": lb, **m} for lb, m in gmatch.items()],
        "grade_options": grade_options,
        "preview": preview,
        "rounding_notes": sorted(rounding)[:50],
        "warnings": warnings,
        "totals": {
            "rows": len(req.rows),
            "players_matched": len(items_by_player),
            "players_new": len(new_items_by_name),
            "players_unresolved": len(unresolved),
            "rows_skipped": skipped_rows,
        },
        "_items_by_player": items_by_player,
        "_new_names": [n for n, m in pmatch.items() if m.get("status") == "new"],
        "_grade_matches": gmatch,
    }


# ── endpoints ─────────────────────────────────────────────────────────────────

@router.post("/preview")
async def preview_upload(
    file: UploadFile = File(...),
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
):
    """Parse an uploaded CSV/XLSX → headers, sample rows, auto column mapping,
    and a granularity guess. No DB writes; the client holds the parsed rows."""
    data = await file.read()
    if not data:
        raise HTTPException(422, "Empty file.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large (max 8 MB).")
    parsed = ingest.parse_upload(file.filename or "upload.csv", data)
    if not parsed["headers"]:
        raise HTTPException(422, "Could not find a header row in the file.")
    mapping = ingest.suggest_column_mapping(parsed["headers"])
    return {
        "filename": file.filename,
        "headers": parsed["headers"],
        "field_options": list(ingest.ALL_FIELDS),
        "mapping_suggestions": mapping,
        "granularity_guess": ingest.detect_granularity(mapping, parsed["rows"]),
        "row_count": len(parsed["rows"]),
        "sample_rows": parsed["rows"][:10],
        "rows": parsed["rows"],
    }


@router.post("/resolve")
async def resolve(
    req: ResolveRequest,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Match players/seasons and return the reconciliation preview. Idempotent —
    call repeatedly as the user adjusts the column mapping or fixes matches."""
    out = await _resolve(db, club.id, req)
    out.pop("_items_by_player", None)
    out.pop("_new_names", None)
    out.pop("_grade_matches", None)
    return out


@router.post("/commit")
async def commit(
    req: CommitRequest,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Persist the club's uploaded truth, then run the reconciler. Re-importing a
    player replaces that player's prior imported truth (latest upload wins);
    other players are untouched. Audit-logged + reversible via /undo."""
    resolved = await _resolve(db, club.id, req)
    items_by_player = resolved["_items_by_player"]
    new_names = set(resolved["_new_names"])
    gmatch = resolved["_grade_matches"]

    batch = ImportBatch(
        id=uuid.uuid4(), organisation_id=club.id,
        filename=req.filename, status="committed",
        granularity=resolved["granularity"],
        column_mapping={f: _col(req.mapping, f) for f in ingest.ALL_FIELDS if _col(req.mapping, f)},
        row_count=len(req.rows), created_by_user_id=current_user.id,
        committed_at=datetime.now(timezone.utc),
        through_year=(resolved["through"] or {}).get("year"),
        through_label=(resolved["through"] or {}).get("label"),
    )
    db.add(batch)
    await db.flush()

    # Create manual-only players the user chose to add (no GR id).
    created_players = 0
    if new_names:
        name_col = _col(req.mapping, "player_name")
        first_col = _col(req.mapping, "player_first_name")
        last_col = _col(req.mapping, "player_last_name")
        # map raw name → new player id, then redirect its items
        new_pid_by_name: dict = {}
        for nm in new_names:
            # import_batch_id marks the player as minted by THIS import
            # (migration 234) — it's what lets /undo delete them again when
            # the undo leaves them with nothing attached.
            p = Player(id=uuid.uuid4(), name=nm, organisation_id=club.id,
                       import_batch_id=batch.id)
            db.add(p)
            new_pid_by_name[nm] = str(p.id)
            created_players += 1
        await db.flush()
        # _resolve skipped 'new' players (no player_id yet) — re-bucket their rows.
        for r in req.rows:
            nm = ingest.resolve_row_name(r, name_col=name_col, first_col=first_col,
                                          last_col=last_col, name_format=req.name_format)
            if nm not in new_pid_by_name:
                continue
            truth, _notes = ingest.row_to_truth(_row_values(r, req.mapping))
            metrics = _truth_metrics(truth)
            scope, season_id, is_prior = "career", None, False
            season_col = _col(req.mapping, "season_label")
            grade_col = _col(req.mapping, "grade_label")
            if resolved["granularity"] == "season" and season_col:
                lb = str(r.get(season_col, "")).strip()
                sm = next((s for s in resolved["seasons"] if s["raw_label"] == lb), {})
                if sm.get("is_prior"):
                    scope, is_prior = "career", True
                elif sm.get("season_id"):
                    scope, season_id = "season", sm["season_id"]
                else:
                    scope, season_id = "season", None
            raw_grade = str(r.get(grade_col, "")).strip() if grade_col else None
            items_by_player.setdefault(new_pid_by_name[nm], []).append(
                {"scope": scope, "season_id": (uuid.UUID(season_id) if season_id else None),
                 "is_prior_bucket": is_prior, "metrics": metrics,
                 "season_label": (str(r.get(season_col, "")).strip() if season_col else None),
                 "grade_label": _resolved_grade_label(raw_grade, gmatch),
                 "truth": truth})

    if not items_by_player:
        raise HTTPException(422, "Nothing to import — no rows matched a player. "
                                 "Resolve the player matches and try again.")

    # Latest-upload-wins: replace prior imported truth for the exact
    # (player, scope, season, grade) cells THIS batch is about to write —
    # never a player's entire imported history. A player who turns out
    # across several seasons has each season written by a different
    # upload (one file per season is the normal shape for a historical
    # import); deleting by player_id alone wiped every OTHER season's rows
    # for that player each time a new season file was committed — reported
    # live as a multi-season import silently losing most of its earlier
    # seasons for any player who also appeared in a later file.
    pids = [uuid.UUID(p) for p in items_by_player.keys()]
    delete_groups: dict = {}
    for pid_str, items in items_by_player.items():
        for it in items:
            key = (it["scope"], it["season_id"], it.get("grade_label"), it["is_prior_bucket"])
            delete_groups.setdefault(key, set()).add(uuid.UUID(pid_str))
    for (scope, season_id, grade_label, is_prior), group_pids in delete_groups.items():
        conds = [
            ImportedStat.organisation_id == club.id,
            ImportedStat.player_id.in_(group_pids),
            ImportedStat.scope == scope,
            ImportedStat.is_prior_bucket == is_prior,
            (ImportedStat.season_id == season_id) if season_id is not None
            else ImportedStat.season_id.is_(None),
            (ImportedStat.grade_label == grade_label) if grade_label is not None
            else ImportedStat.grade_label.is_(None),
        ]
        await db.execute(sa_delete(ImportedStat).where(*conds))
    # A player minted by an EARLIER batch that this batch also touches gets
    # its created-by marker moved forward, so an undo of the batch that most
    # recently wrote to them is the one that reconsiders deleting them (the
    # emptiness check itself looks at all their data, not just this batch's —
    # see BLOCKING_REFS — so this is about which batch's /undo bothers to
    # check at all, not about data safety). Players the import didn't create
    # (marker NULL: synced or hand-added) are never stamped.
    await db.execute(
        sa_update(Player).where(
            Player.organisation_id == club.id, Player.id.in_(pids),
            Player.import_batch_id.isnot(None),
        ).values(import_batch_id=batch.id)
    )

    inserted = 0
    for pid_str, items in items_by_player.items():
        for it in items:
            db.add(ImportedStat(
                organisation_id=club.id, import_batch_id=batch.id,
                player_id=uuid.UUID(pid_str), scope=it["scope"],
                season_id=it["season_id"], season_label=it.get("season_label"),
                grade_label=it.get("grade_label"), is_prior_bucket=it["is_prior_bucket"],
                **it["truth"],
            ))
            inserted += 1
    await db.flush()

    await _log_edit(
        db, org_id=club.id, user_id=current_user.id, action="import",
        target_table="imported_stats",
        target_id=f"batch:{batch.id}",
        summary=f"BetterImport — {len(items_by_player)} players, {inserted} rows "
                f"({created_players} new players created)"
                + (f", historical summary to {batch.through_label}" if batch.through_label else ""),
        before=None,
        after={"batch_id": str(batch.id), "players": len(items_by_player), "rows": inserted,
               "through": batch.through_label},
    )
    await db.commit()

    written = await recon.reconcile_imported_totals(str(club.id))
    await _recompute_milestones(db, club.id, pids)

    return {
        "batch_id": str(batch.id),
        "players_imported": len(items_by_player),
        "rows_written": inserted,
        "players_created": created_players,
        "deltas_written": written,
        "rows_skipped": resolved["totals"]["rows_skipped"],
        "through": resolved["through"],
        "preview": resolved["preview"][:50],
    }


class GradeCreateIn(BaseModel):
    name: str
    # The seasons this grade should exist in. A grade row is per season (CA
    # mints a fresh "1st Grade" row every year), so a historical grade the
    # club played across a decade needs one row per season for a grade filter
    # to reach all of it. The wizard sends the seasons the upload's own rows
    # carry for this label; an empty list means "every season this club holds"
    # — the right answer for a career-totals sheet, which has no season column
    # to narrow it with.
    season_ids: list[str] = []


@router.post("/grades")
async def create_import_grade(
    data: GradeCreateIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Mint a historical grade the club played but nothing online holds.

    The match-grades step could previously only point a sheet label at a grade
    the CA sync already created, or park it as a free-text bucket. A veterans or
    social club whose whole history is competitions CA never carried (VCV, a
    country carnival, an invitational cup) had no third answer, so its figures
    could never be filtered by the competition they were actually scored in.

    Mirrors ``manual_entries.create_manual_grade`` — same table, same
    capability, same suggested categories, and deletable from Manual Entries
    the same way — but takes several seasons at once, since one sheet label
    spans every season the club played that competition. A season that already
    holds a grade of this name is left alone, so pressing this twice is safe.
    """
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(422, "Grade name is required.")
    if len(name) > 120:
        raise HTTPException(422, "Grade name is too long (120 characters max).")

    seasons = (await db.execute(
        select(Season).where(Season.organisation_id == club.id)
    )).scalars().all()
    if not seasons:
        raise HTTPException(422, "This club has no seasons yet — add one on the previous step first.")
    if data.season_ids:
        wanted = set()
        for raw in data.season_ids:
            try:
                wanted.add(uuid.UUID(str(raw)))
            except (ValueError, AttributeError, TypeError):
                continue
        chosen = [s for s in seasons if s.id in wanted]
        if not chosen:
            raise HTTPException(422, "None of those seasons belong to this club.")
    else:
        chosen = list(seasons)

    existing = {
        (row.season_id, (row.name or "").lower())
        for row in (await db.execute(
            select(Grade).where(Grade.season_id.in_([s.id for s in chosen]))
        )).scalars().all()
    }
    created_ids = []
    for season in chosen:
        if (season.id, name.lower()) in existing:
            continue
        grade = Grade(
            id=uuid.uuid4(),
            season_id=season.id,
            grassroots_id=None,          # the documented "not from a sync" marker
            name=name,
            category=suggest_category(name),
            categories=list(suggest_categories(name)),
        )
        db.add(grade)
        created_ids.append(str(grade.id))
    created = len(created_ids)
    if created:
        await db.flush()
        await _log_edit(
            db, org_id=club.id, user_id=current_user.id, action="create",
            target_table="grades", target_id=created_ids[0],
            summary=f"Added historical grade '{name}' to {created} season(s) from the stats import",
            before=None, after={"name": name, "seasons": created, "grade_ids": created_ids},
        )
    await db.commit()
    return {
        "name": name,
        "created": created,
        "seasons": len(chosen),
        "already_existed": len(chosen) - created,
        # Same shape as an entry in the resolve response's grade_options, so the
        # wizard can offer it immediately instead of waiting on a re-resolve.
        "option": {"name": name, "games": 0, "players": 0, "runs": 0},
    }


@router.get("")
async def list_imports(
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(
        select(ImportBatch).where(ImportBatch.organisation_id == club.id)
        .order_by(ImportBatch.created_at.desc())
    )).scalars().all()
    out = []
    for b in rows:
        n = (await db.execute(
            select(ImportedStat.id).where(ImportedStat.import_batch_id == b.id)
        )).scalars().all()
        out.append({
            "id": str(b.id), "filename": b.filename, "status": b.status,
            "granularity": b.granularity, "row_count": b.row_count,
            "through_label": b.through_label,
            "stats_rows": len(n),
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "undone_at": b.undone_at.isoformat() if b.undone_at else None,
        })
    return {"imports": out}


@router.get("/{batch_id}/players")
async def list_import_players(
    batch_id: str,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Per-player breakdown of a batch's still-live rows, so a batch can be
    expanded in the history list and one player's import undone without
    touching the rest — see /undo-player."""
    try:
        bid = uuid.UUID(batch_id)
    except ValueError:
        raise HTTPException(404, "Import not found.")
    batch = (await db.execute(
        select(ImportBatch).where(ImportBatch.id == bid, ImportBatch.organisation_id == club.id)
    )).scalar_one_or_none()
    if not batch:
        raise HTTPException(404, "Import not found.")

    rows = (await db.execute(
        select(Player.id, Player.name, func.count(ImportedStat.id))
        .join(ImportedStat, ImportedStat.player_id == Player.id)
        .where(ImportedStat.import_batch_id == bid)
        .group_by(Player.id, Player.name)
        .order_by(Player.name)
    )).all()
    return {
        "players": [
            {"player_id": str(pid), "name": name, "rows": count}
            for pid, name, count in rows
        ]
    }


@router.post("/{batch_id}/undo")
async def undo_import(
    batch_id: str,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Remove a batch's uploaded truth and re-reconcile. Players THIS batch
    created (``players.import_batch_id``) are deleted too when the undo leaves
    them with nothing attached — a mis-mapped upload (e.g. surname-only names
    imported as new players) must not survive its own undo and clog the
    Players page. A created player who has since gained anything real (another
    batch's rows, synced or manual stats, a membership, votes, an edited
    profile…) is kept, with the reasons audit-logged."""
    try:
        bid = uuid.UUID(batch_id)
    except ValueError:
        raise HTTPException(404, "Import not found.")
    batch = (await db.execute(
        select(ImportBatch).where(ImportBatch.id == bid, ImportBatch.organisation_id == club.id)
    )).scalar_one_or_none()
    if not batch:
        raise HTTPException(404, "Import not found.")
    if batch.undone_at:
        raise HTTPException(409, "This import has already been undone.")

    removed = (await db.execute(
        select(ImportedStat.id).where(ImportedStat.import_batch_id == bid)
    )).scalars().all()
    await db.execute(sa_delete(ImportedStat).where(ImportedStat.import_batch_id == bid))
    await db.flush()  # the emptiness check below must not see the rows just deleted

    candidates = (await db.execute(
        select(Player.id, Player.name).where(
            Player.organisation_id == club.id, Player.import_batch_id == bid)
    )).all()
    name_by_pid = {pid: name for pid, name in candidates}
    deletable, kept = await cleanup.deletable_players(db, club.id, list(name_by_pid))
    if deletable:
        await cleanup.delete_players(db, club.id, deletable)

    batch.undone_at = datetime.now(timezone.utc)
    batch.status = "undone"
    await _log_edit(
        db, org_id=club.id, user_id=current_user.id, action="undo",
        target_table="imported_stats", target_id=f"batch:{bid}",
        summary=f"Undo BetterImport — removed {len(removed)} imported rows"
                + (f", deleted {len(deletable)} players this import created" if deletable else ""),
        before={
            "batch_id": str(bid), "rows": len(removed),
            "players_deleted": sorted(name_by_pid[p] for p in deletable),
            "players_kept": {name_by_pid[p]: why for p, why in kept.items() if p in name_by_pid},
        },
        after=None,
    )
    await db.commit()

    written = await recon.reconcile_imported_totals(str(club.id))
    return {
        "undone": True, "rows_removed": len(removed), "deltas_rebuilt": written,
        "players_deleted": len(deletable), "players_kept": len(kept),
    }


@router.post("/{batch_id}/undo-player/{player_id}")
async def undo_import_for_player(
    batch_id: str,
    player_id: str,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Remove JUST one player's rows from a batch, leaving every other
    player's imported truth untouched. `/undo` above only ever removed the
    WHOLE batch — every player in it — which meant a single mismatched name
    (e.g. a historical import that accidentally attached one player's rows
    to the wrong, similarly-named record) could only be fixed by undoing the
    entire club's import and starting over. `ImportedStat` already carries
    `player_id` per row, so this is a WHERE-clause scoping of the same
    delete-then-reconcile shape `/undo` uses, not a new data model.

    If this was the last player still holding rows in the batch, the batch
    itself flips to undone too (so it reads correctly in the imports list —
    a batch showing "committed" with zero rows left would be confusing).
    """
    try:
        bid = uuid.UUID(batch_id)
        pid = uuid.UUID(player_id)
    except ValueError:
        raise HTTPException(404, "Import or player not found.")
    batch = (await db.execute(
        select(ImportBatch).where(ImportBatch.id == bid, ImportBatch.organisation_id == club.id)
    )).scalar_one_or_none()
    if not batch:
        raise HTTPException(404, "Import not found.")
    if batch.undone_at:
        raise HTTPException(409, "This import has already been undone.")

    player = (await db.execute(
        select(Player).where(Player.id == pid, Player.organisation_id == club.id)
    )).scalar_one_or_none()
    if not player:
        raise HTTPException(404, "Player not found.")

    removed = (await db.execute(
        select(ImportedStat.id).where(
            ImportedStat.import_batch_id == bid, ImportedStat.player_id == pid,
        )
    )).scalars().all()
    if not removed:
        raise HTTPException(404, "No imported stats found for this player in this import.")

    await db.execute(sa_delete(ImportedStat).where(
        ImportedStat.import_batch_id == bid, ImportedStat.player_id == pid,
    ))
    await db.flush()  # the emptiness check below must not see the rows just deleted

    # If this batch minted the player, deleting their rows may leave an empty
    # record — remove it too, same rule as the whole-batch undo above.
    player_name = player.name
    player_deleted = False
    if player.import_batch_id == bid:
        deletable, _kept = await cleanup.deletable_players(db, club.id, [pid])
        if deletable:
            db.expunge(player)  # the ORM instance is about to be a dead row
            await cleanup.delete_players(db, club.id, deletable)
            player_deleted = True

    remaining = (await db.execute(
        select(ImportedStat.id).where(ImportedStat.import_batch_id == bid)
    )).scalars().first()
    batch_fully_undone = remaining is None
    if batch_fully_undone:
        batch.undone_at = datetime.now(timezone.utc)
        batch.status = "undone"

    await _log_edit(
        db, org_id=club.id, user_id=current_user.id, action="undo",
        target_table="imported_stats", target_id=f"batch:{bid}:player:{pid}",
        summary=f"Undo BetterImport for {player_name} — removed {len(removed)} imported rows"
                + (", deleted the player record this import created" if player_deleted else "")
                + (" (batch now fully undone)" if batch_fully_undone else ""),
        before={"batch_id": str(bid), "player_id": str(pid), "rows": len(removed),
                "player_deleted": player_deleted}, after=None,
    )
    await db.commit()

    written = await recon.reconcile_imported_totals(str(club.id))
    return {
        "undone": True,
        "player_id": str(pid),
        "rows_removed": len(removed),
        "player_deleted": player_deleted,
        "batch_fully_undone": batch_fully_undone,
        "deltas_rebuilt": written,
    }


@router.get("/template.csv", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def template(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
):
    """A starter template. The wizard maps any headers — this is just a hint."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Player", "Season", "Grade", "Games", "Innings", "Runs", "NO", "HS",
                "Avg", "Wickets", "Overs", "Runs Conceded", "Bowl Avg", "Catches", "Stumpings"])
    w.writerow(["Giles, Wayne", "Prior Seasons & Adjustments", "", 248, "", 6635, "", "186*",
                "", 186, 1173.5, "", 18.41, 182, ""])
    w.writerow(["Giles, Wayne", "2002/03", "9th Grade", 17, 18, 638, "", 122,
                37.53, 31, 169.4, "", 14.03, 4, ""])
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8-sig")),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="betterimport_template.csv"'},
    )


@router.get("/summary-template.csv", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def summary_template(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
):
    """A starter sheet for a club history book: one row per player, career
    figures up to the season the book stops at. The headings are the ones a
    printed record book uses, so what is typed from the page maps on its own.
    Bowling runs get their own heading because the page prints "Total Runs"
    twice. Leave a cell empty when the book does not give it."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Name", "Games Played", "No Innings", "Total Runs", "NO", "Highest Score", "No 50's",
                "No 100's", "Overs Bowled", "Maidens", "Bowling Runs", "Total Wickets", "No 5wkt Inns",
                "Best Bowling Inn", "Catches"])
    w.writerow(["SMITH J", 120, 150, 3210, 14, "112*", 18, 2, 640.2, 95, 2100, 88, 1, "5-31", 60])
    w.writerow(["JONES R", 35, 40, 410, 9, 48, 0, 0, "", "", "", "", "", "", 12])
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8-sig")),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="betterimport_history_book_template.csv"'},
    )
