"""Pull the `v_effective_*` view definitions straight out of the migrations.

Retyping a view into a harness is how a suite ends up proving something about
SQL the app doesn't run. Each view is taken from the LAST migration that
defines it, applied in migration order, and then the views the lifespan builds
in Python (`services/superseded_ddl.STATEMENTS`, re-run on every boot after
every migration copy) replace those definitions, so a harness reads the views
production reads. See `_with_shipped_views`.
"""
from __future__ import annotations

import re
from pathlib import Path

VERSIONS = Path(__file__).resolve().parent.parent / "alembic" / "versions"

# The migrations that define a `v_effective_*` view, DISCOVERED rather than
# listed. A hand-kept list goes stale the moment somebody adds a migration that
# redefines one, and the failure is silent in the worst way: every suite keeps
# passing while testing SQL the app no longer runs. Migration 291 was exactly
# that - it moved `caught_behind` onto the manual branch, the list did not know,
# and the harness went on serving the hardcoded NULL.
#
# Ordered by the numeric prefix, so a later file supersedes the views it
# redefines. A file whose only CREATE sits in downgrade() carries the PRIOR
# definition and is dropped by `view_statements` below, not here.
_CREATE = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+(v_effective_\w+)\s+AS", re.I)


def _upgrade_src(src: str) -> str:
    """Only the upgrade() body — a downgrade holds the PRIOR definition."""
    i = src.find("def upgrade()")
    j = src.find("def downgrade()")
    if i == -1:
        return src
    return src[i:j] if j > i else src[i:]


def _view_migrations() -> list[str]:
    """Every migration filename mentioning a `v_effective_*` CREATE, in order."""
    hits = []
    for f in VERSIONS.glob("*.py"):
        prefix = f.name.split("_", 1)[0]
        if not prefix.isdigit():
            continue
        if _CREATE.search(f.read_text()):
            hits.append((int(prefix), f.name))
    return [n for _, n in sorted(hits)]


def view_statements() -> list[tuple[str, str]]:
    """[(view_name, create_sql)] — the LAST definition of each view, in order.

    Only the newest definition is applied: an earlier one is superseded by
    construction, and applying it first would test SQL the app never runs.
    """
    out: list[tuple[str, str]] = []
    for name in _view_migrations():
        src = (VERSIONS / name).read_text()
        body = _upgrade_src(src)
        # Every triple-quoted string in the upgrade path, whether inlined in an
        # op.execute(...) or hoisted into a module-level constant it references.
        blocks = re.findall(r'"""(.*?)"""', src, re.S)
        constants = {
            cm.group(2): cm.group(1)
            for cm in re.finditer(r'^([A-Z_0-9]+)\s*=\s*"""(.*?)"""', src, re.S | re.M)
        }
        # Names the upgrade path reaches, following one constant to another:
        # a migration that collects its DDL into a STATEMENTS list and loops
        # over it never mentions the view constant in upgrade() at all. That
        # is the shape migration 291 uses, and without this the harness keeps
        # the SUPERSEDED definition and every check about the new one fails
        # while the code is correct.
        reachable = set(re.findall(r"\b([A-Z_0-9]{2,})\b", body))
        assigns = dict(re.findall(r"^([A-Z_0-9]+)\s*=\s*(.+?)$", src, re.M))
        for _ in range(5):        # bounded: a chain this long is pathological
            grew = False
            for lhs, rhs in assigns.items():
                if lhs in reachable:
                    continue
                if any(r in reachable for r in re.findall(r"\b([A-Z_0-9]{2,})\b", rhs)):
                    reachable.add(lhs)
                    grew = True
            # a list built across lines: STATEMENTS = [ ... VIEW, ]
            for lhs in list(constants.values()):
                if lhs in reachable:
                    continue
                blk = re.search(rf"^([A-Z_0-9]+)\s*=\s*\[(.*?)^\]", src, re.S | re.M)
                if blk and blk.group(1) in reachable and re.search(rf"\b{lhs}\b", blk.group(2)):
                    reachable.add(lhs)
                    grew = True
            if not grew:
                break
        for block in blocks:
            m = _CREATE.search(block)
            if not m:
                continue
            # Keep a block if it sits inline in upgrade(), or is a module
            # constant the upgrade path executes by name. A block that only
            # appears in downgrade() is the PRIOR definition — skip it.
            const = constants.get(block)
            if block in body or (const and const in reachable):
                out.append((m.group(1), block))
    latest: dict[str, str] = {}
    for name, sql in out:
        latest[name] = sql
    views = [(n, latest[n]) for n in dict.fromkeys(n for n, _ in out)]
    # Migration 401: `game_stat_exclusions`, a table, not a view, but `game_status.appearance_counts_as_match`
    # and the effective views read it, and the lifespan creates it on every boot (services/stat_exclusion_ddl,
    # through superseded_ddl). FIRST, so anything after can read it. The name is a placeholder no relation
    # carries, because every harness runs `DROP VIEW IF EXISTS <name>` before the statement.
    try:
        from app.services.stat_exclusion_ddl import STATEMENTS as _SX
    except ImportError:          # a control run on a commit before the table existed
        _SX = []
    views = [(f"_harness_stat_exclusions_{i}", st) for i, st in enumerate(_SX)] + views
    # `v_game_roles` (migration 382) is not a `v_effective_*` view, but the captain and keeper lenses join it, so a
    # harness that builds the effective views needs it too. Read from the one list the migration and the lifespan
    # run. It needs `manual_game_roles`, which `Base.metadata.create_all` makes before any harness builds views.
    try:
        from app.services.manual_game_roles_ddl import VIEW_STATEMENTS
    except ImportError:          # a control run on a commit before the view existed
        VIEW_STATEMENTS = []
    for stmt in VIEW_STATEMENTS:
        m = re.search(r"CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+(\w+)\s+AS", stmt, re.I)
        if m:
            views.append((m.group(1), stmt))
    return _with_shipped_views(views)


_ANY_VIEW = re.compile(r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+(\w+)\s+AS", re.I)


def _with_shipped_views(views: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Put the views the lifespan builds in Python over the migration literals.

    `main.py`'s lifespan runs `services/superseded_ddl.STATEMENTS` on every boot, after every migration-era copy of
    the eight `v_effective_*` views, so what the app reads is THAT definition, not the last migration literal. A
    column the module adds without a literal (`is_unbroken` in 389, `sub_only` in 424, the club's stat exclusion in
    401) was missing here, and every reader of it failed in a harness while working in production: StatLab's
    `column fs.sub_only does not exist`.

    So the module's statements go in, in its own order:
      * its tables, columns and indexes FIRST, under placeholder names (no relation carries them, and every harness
        runs `DROP VIEW IF EXISTS <name>` before the statement), so every view after can read them;
      * each view it owns REPLACES the migration definition where that view already sits in the list, so a view
        that depends on it (`v_game_roles`, a suite's own) is still built after it;
      * a view only it defines (`v_club_sourced_seasons`, `v_stat_excluded_seasons`) goes in after the tables,
        before the views that read it.
    A control run on a commit without the module keeps the migration list as it is.
    """
    try:
        from app.services.superseded_ddl import STATEMENTS as shipped
    except ImportError:
        return views
    owned: dict[str, str] = {}
    prereq: list[str] = []
    for stmt in shipped:
        m = _ANY_VIEW.match(stmt)
        if m:
            owned[m.group(1)] = stmt
        else:
            prereq.append(stmt)
    placed = {n for n, _ in views}
    already = {sql for _, sql in views}
    head = [(f"_harness_superseded_{i}", st) for i, st in enumerate(prereq) if st not in already]
    head += [(n, sql) for n, sql in owned.items() if n not in placed]
    body = [(n, owned.get(n, sql)) for n, sql in views]
    # Keep the stat-exclusion table placeholders (already first) ahead of everything.
    lead = [(n, sql) for n, sql in body if n.startswith("_harness_")]
    rest = [(n, sql) for n, sql in body if not n.startswith("_harness_")]
    return lead + head + rest
