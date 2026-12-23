"""Which grade categories count towards a club's stats.

A club's grades already carry a category — Senior / Junior / Women's / Masters /
Mixed (``grades.category``, migration 123, guessed by
``grade_labels.suggest_category`` until an admin confirms it on /admin/grades).
Until now nothing in the stats layer read it: a 14-year-old's Under-14 runs and
a first-grade century landed in one career total, and there was no way to pull
them apart.

This module is the one place that turns "which categories should count" into
something SQL can use, and every stats surface routes through it.

**It works by EXCLUSION, and that is load-bearing.** The obvious shape is an
include-list — "give me the senior grade ids and filter to those" — and it is
wrong twice over:

- A manual game may legitimately have no grade at all (Grade is optional on
  Upload Scorecard, see the v8.76.1 note), and a career-scope import residual
  has no ``grade_id`` either. An include-list drops both; an exclude-list keeps
  them, because a row we cannot categorise is not a row we know to be junior.
- An empty exclusion set emits **no SQL clause at all**, so a club with no
  junior grades runs byte-for-byte the queries it ran before. That is what
  makes shipping a default that excludes junior safe for the ~50 senior-only
  clubs: nothing about their numbers can move, because their queries do not
  change.

The category is resolved per grade NAME, not per row: a category attaches to a
grade name club-wide across every season (the same rule
``admin.py::list_grades_with_stats`` and ``grade_labels.org_grade_categories``
already use), and it may be an unconfirmed suggestion rather than a stored
column — so it cannot go straight into a WHERE clause. We resolve names to
categories in Python and hand SQL a plain list of grade ids, which is the same
approach the public lineups endpoint takes for its own category filter.

A THIRD AXIS: THE COMPETITION (migration 283)
---------------------------------------------
A club does not play one competition. Applecross's 2025/26 spans three
associations at once (WASTCA, Perth Scorchers Women's League, WA Integrated
Cricket League), and Hamilton Veterans field one side in several competitions
of the SAME association in one season. ``services/competitions.py`` owns what a
competition is; this module only turns a selection of them into SQL.

It rides on the same object as the other two, so adding it changed no query —
every call site already routes through :meth:`GradeScope.clause` and
:meth:`GradeScope.bind`.

**It is an INCLUSION, not an exclusion, and that is the one place it differs
from the category axis.** A category filter has a club-wide DEFAULT, so it has
to be expressed as "leave these out" or a club with nothing to exclude would
still get a clause. A competition filter is only ever something a person asked
for, so "show me only these" is what it means — which also settles the two
cases an exclusion could not:

  * a grade in NO competition drops out, because it is not in the one asked
    for; and
  * a career residual with no grade at all drops out for the same reason,
    which is the same call the format axis makes. Counting an import residual
    towards a competition would invent a figure rather than filter one, and
    the per-competition figures would then not add up to the career total.

It is expressed as a subquery on ``grades.competition_id`` rather than a list
of grade ids: an established club has hundreds of grade rows and only a
handful of competitions, so this binds 1-5 uuids instead of 800 and reads the
``ix_grades_competition`` index.
"""
from typing import Iterable, Optional, Sequence
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.club_grades import club_grade_rows
from app.services.grade_labels import (
    GRADE_CATEGORIES,
    MATCH_FORMATS,
    categories_for_name,
    format_sql_case,
    formats_for_name,
    normalise_category,
    grade_alias_map,
    grade_key,
    normalise_formats,
    org_grade_category_sets,
    org_grade_format_sets,
)
from app.services import senior_tally as senior

# What counts when nobody has said otherwise: everything except junior.
#
# Junior is the split clubs actually ask for — an Under-14 season sitting inside
# a senior career average is the reported problem. Women's, Masters and Mixed
# each get their own toggle, but they stay ON by default: a women's grade is
# senior cricket, and defaulting it off would empty out the stats of a club whose
# whole programme is women's.
DEFAULT_CATEGORIES: tuple[str, ...] = tuple(c for c in GRADE_CATEGORIES if c != "junior")

# The wire value meaning "no filter at all" — every category, including junior.
ALL = "all"


def normalise_categories(value) -> Optional[tuple[str, ...]]:
    """Coerce a category selection to a sorted tuple of valid keys.

    Accepts the comma-separated string the API takes on the wire, a list (what
    the club-default column stores), or None. Returns None for "not specified",
    which callers read as "use the club's default" — distinct from an empty
    selection, which is a real (if useless) choice and comes back as ().
    """
    if value is None:
        return None
    if isinstance(value, str):
        raw: Iterable = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        return None
    if ALL in {str(v).strip().lower() for v in raw}:
        return tuple(GRADE_CATEGORIES)
    return tuple(sorted({c for c in (normalise_category(v) for v in raw) if c}))


def normalise_competitions(value) -> Optional[tuple[str, ...]]:
    """Coerce a competition selection to a tuple of uuid strings.

    Accepts the comma-separated string the API takes on the wire, a list, or
    None. Returns None for "no competition filter", which is the default —
    a competition is something a person asks for, never something applied on
    their behalf. ``"all"`` also means no filter, matching the category axis.

    Junk is DROPPED here and the survivors are then checked against the club's
    own competitions in :func:`resolve_scope`. An all-junk selection therefore
    comes back as an empty tuple, which is an ACTIVE filter matching nothing —
    never an inactive one matching everything. Failing open on a bad id would
    quietly hand back figures nobody asked for.
    """
    if value is None:
        return None
    if isinstance(value, str):
        raw: Iterable = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        return None
    cleaned = [str(v).strip() for v in raw]
    if any(v.lower() == ALL for v in cleaned):
        return None
    out: list[str] = []
    for item in cleaned:
        if not item:
            continue
        try:
            out.append(str(UUID(item)))
        except (ValueError, AttributeError, TypeError):
            continue
    # Order-stable de-dup: a doubled id must not bind twice.
    return tuple(dict.fromkeys(out))


def normalise_grade_names(value) -> Optional[tuple[str, ...]]:
    """Coerce a picked-grade selection to a tuple of grade NAMES.

    The profile's Grade picker is fed by ``/organisations/{org}/grades``, which
    lists each grade under the name Manage Grades gives it (the club's rename,
    else the merge's canonical name, else the grade's own). That is what arrives
    here, so it is the one input that can contain a comma: a grade called
    "Division 1, North". The wire form therefore repeats the parameter
    (``?grades=A&grades=B``) and a list is taken as it comes. A bare string is
    split on the pipe character, which no grade name carries, never on a comma.

    None (or ``"all"``) means no grade filter, which is the default: a grade is
    something a person asks for, never something applied on their behalf. A
    selection that is present but empty after cleaning is an ACTIVE filter
    matching nothing, for the same reason ``normalise_competitions`` fails
    closed.
    """
    if value is None:
        return None
    if isinstance(value, str):
        raw: Iterable = value.split("|")
    elif isinstance(value, (list, tuple, set)):
        raw = []
        for v in value:
            raw.extend(str(v).split("|"))
    else:
        return None
    cleaned = [str(v).strip() for v in raw]
    if any(v.lower() == ALL for v in cleaned):
        return None
    return tuple(dict.fromkeys(v for v in cleaned if v))


def primary_category(categories) -> str:
    """The one-answer view of a grade's categories.

    Same precedence ``grade_labels.suggest_category`` uses — junior first, so a
    girls' age-group side reads as a junior grade — and the same answer the
    single ``grades.category`` column holds, since that is written as the first
    entry in canonical order.
    """
    cats = set(categories or ())
    for key in ("junior", "womens", "masters", "mixed"):
        if key in cats:
            return key
    return "senior"


async def club_default_categories(session: AsyncSession, org_id) -> tuple[str, ...]:
    """The club's own default selection, else the platform default.

    ``organisations.stats_grade_categories`` is NULL for every club until an
    admin sets it, so upgrading changes nothing about where the default comes
    from — only what the default itself is.
    """
    if not org_id:
        return DEFAULT_CATEGORIES
    res = await session.execute(
        text("SELECT stats_grade_categories FROM organisations WHERE id = CAST(:org AS UUID)"),
        {"org": str(org_id)},
    )
    row = res.first()
    stored = normalise_categories(row[0]) if row else None
    # An empty stored list would hide every stat the club has. Treat it as unset
    # rather than honouring a selection nobody can have meant.
    return stored if stored else DEFAULT_CATEGORIES


class GradeScope:
    """The resolved answer: which grade ids to leave out, and of what.

    ``excluded_ids`` empty means "nothing to do" — every caller checks
    :attr:`active` and skips emitting SQL entirely, which is what keeps a
    senior-only club's queries identical to what they were before this shipped.

    Both axes — the grade TYPE (men's / juniors / women's / masters) and the
    FORMAT played (two day / one day / T20) — resolve into this one object and
    one exclusion list, so adding the second filter changed no query. A grade
    failing either test is simply out of scope.
    """

    __slots__ = (
        "categories", "formats", "excluded_ids", "excluded_categories",
        "excluded_labels", "format_fallback_ids", "param", "competitions",
        "competition_names", "competition_extra_ids", "hidden_grade_ids",
        "grades", "grade_names", "grade_pick_ids", "explicit_categories",
        "competitions_all", "tally_active", "skip_formats", "tally_format_ids",
        "tally_grade_ids", "tally_labels", "tally_names", "_base_excluded_ids",
    )

    def __init__(
        self,
        categories: Sequence[str],
        excluded_ids: Sequence,
        excluded_categories: Sequence[str],
        param: str = "gs_excluded_grade_ids",
        formats: Optional[Sequence[str]] = None,
        format_fallback_ids: Sequence = (),
        competitions: Optional[Sequence] = None,
        competition_names: Sequence[str] = (),
        competition_extra_ids: Sequence = (),
        excluded_labels: Sequence[str] = (),
        hidden_grade_ids: Sequence = (),
        grades: Optional[Sequence] = None,
        grade_names: Sequence[str] = (),
        grade_pick_ids: Sequence = (),
        explicit_categories: bool = False,
        competitions_all: bool = False,
        tally_active: bool = False,
        skip_formats: Sequence[str] = (),
        tally_format_ids: Sequence = (),
        tally_grade_ids: Sequence = (),
        tally_labels: Sequence[str] = (),
        tally_names: Sequence[str] = (),
    ):
        self.categories = tuple(categories)
        # What the club does not count towards its senior tally
        # (services/senior_tally.py), already decided to apply to this
        # selection. A grade that is flagged, or that plays nothing but a match
        # type that does not count, is left out by id like any other excluded
        # grade; `skip_formats` leaves out the T20s of a grade that plays both.
        self.tally_active = bool(tally_active)
        self.skip_formats = tuple(skip_formats)
        self.tally_format_ids = list(tally_format_ids)
        self.tally_grade_ids = list(tally_grade_ids)
        self.tally_labels = tuple(tally_labels)
        self.tally_names = tuple(tally_names)
        # True when a person PICKED the categories (Juniors, Masters...) rather
        # than the club default applying. Decides what a residual with no grade
        # at all is shown under: see `clause`.
        self.explicit_categories = bool(explicit_categories)
        self.formats = tuple(formats) if formats is not None else None
        # Junior grades a club has hidden from its PUBLIC Stats (migration 315,
        # services/junior_hiding.py). They are folded into `excluded_ids`, so
        # every existing consumer of the scope leaves them out without knowing
        # they are there, and they are ALSO kept here so `formats_only()` can
        # put them back: picking a grade (or "all categories") is a choice
        # between what a club shows, never a way past what it hides.
        self.hidden_grade_ids = list(hidden_grade_ids)
        self._base_excluded_ids = list(dict.fromkeys([*excluded_ids, *self.hidden_grade_ids]))
        self.excluded_ids = list(dict.fromkeys(
            [*self._base_excluded_ids, *self.tally_format_ids, *self.tally_grade_ids]))
        self.excluded_categories = tuple(excluded_categories)
        # Import residual grade_labels (free text, e.g. "Division 3") whose
        # category is out of scope. An import residual carries no grade_id, so
        # the category exclusion above (keyed on grade_id) can never name it and
        # keeps it under EVERY category pick — that is how a senior season
        # imported before Cricket Australia's per-grade data reads as juniors,
        # women's and masters all at once. Classified by its own label instead;
        # see `resolve_scope` and the `label_column` branch of `clause`.
        self.excluded_labels = tuple(dict.fromkeys([*excluded_labels, *self.tally_labels]))
        # Grades whose format is unambiguous, for a game whose own match_format
        # was never recorded. See :meth:`format_clause`.
        self.format_fallback_ids = list(format_fallback_ids)
        self.param = param
        # The club's own competition ids to narrow to, already validated as
        # this club's. None means no competition filter at all; an EMPTY tuple
        # is a real (if empty-handed) filter — someone asked for competitions
        # and none of them resolved — and matches nothing rather than
        # everything. Failing open on an id a browser got wrong would silently
        # show a club figures it did not ask for.
        self.competitions = tuple(competitions) if competitions is not None else None
        self.competition_names = tuple(competition_names)
        # True when the pick is EVERY competition the club offers, which is what
        # the stats pages' "All" sends once the club's competition row is drawn
        # (see useGradeFilters). That is not a person narrowing to some
        # competitions, so an aggregate with no grade (a BetterImport book, a
        # career lump) has to stay in it: such a row can belong to no
        # competition and is still part of "All". A pick of some competitions
        # leaves it out as before. See `competition_clause`.
        self.competitions_all = bool(competitions_all) and bool(self.competitions)
        # Grade rows belonging to ANOTHER club that our own games sit in and
        # that resolve into one of the wanted competitions. They cannot be
        # reached by the subquery below (their own `competition_id` is that
        # club's, never ours), so a shared fixture would otherwise drop out of
        # its own competition. Kept as an explicit list because there are only
        # ever a handful, which is what lets the main test stay a subquery.
        self.competition_extra_ids = list(competition_extra_ids)
        # The grades a person picked by name (the profile's Grade filter). None
        # means no grade filter; an EMPTY tuple is a real filter that matched
        # none of this club's grades and so matches nothing. `grade_pick_ids`
        # is every grade row (our own and a shared fixture's foreign one) whose
        # name resolves to a picked grade, worked out once in `resolve_scope`.
        self.grades = tuple(grades) if grades is not None else None
        self.grade_names = tuple(grade_names)
        self.grade_pick_ids = list(grade_pick_ids)

    @property
    def category_active(self) -> bool:
        return bool(self.excluded_ids or self.tally_labels)

    @property
    def format_active(self) -> bool:
        return self.formats is not None

    @property
    def competition_active(self) -> bool:
        return self.competitions is not None

    @property
    def grade_active(self) -> bool:
        return self.grades is not None

    @property
    def active(self) -> bool:
        """Is this scope doing anything at all?

        Includes the format, competition and grade axes, neither of which emits grade
        exclusions of its own — every caller gates the switch to per-game
        sources on this, and both are only answerable from per-game rows
        (Cricket Australia's season aggregates carry no grade, so they can say
        nothing about which competition a run was scored in).
        """
        return (self.category_active or self.format_active or bool(self.skip_formats)
                or self.competition_active or self.grade_active)

    @property
    def _keeps_unlabelled(self) -> bool:
        """Is a residual with neither a grade nor a grade label shown here?

        Yes under the club default and under any pick that includes senior
        cricket. No under a person's pick that leaves senior out: nothing says
        such a figure belongs to Juniors, Women's or Masters.
        """
        return not (self.explicit_categories and "senior" not in self.categories)

    @property
    def _label_param(self) -> str:
        return f"{self.param}_labels"

    @property
    def _fmt_param(self) -> str:
        return f"{self.param}_formats"

    @property
    def _fmt_fallback_param(self) -> str:
        return f"{self.param}_fmt_grades"

    @property
    def _comp_param(self) -> str:
        return f"{self.param}_competitions"

    @property
    def _comp_extra_param(self) -> str:
        return f"{self.param}_comp_grades"

    @property
    def _grade_param(self) -> str:
        return f"{self.param}_picked_grades"

    @property
    def _skip_param(self) -> str:
        return f"{self.param}_skip_formats"

    @property
    def _base_param(self) -> str:
        return f"{self.param}_base"

    def skipped_format_clause(self, alias: str = "g") -> str:
        """The games a mixed grade played in a match type that does not count (leading AND)."""
        return f" AND ({format_sql_case(alias)}) = ANY(:{self._skip_param})" if self.skip_formats else ""

    def held_clause(self, column: str = "g.grade_id", *, game_alias: Optional[str] = None) -> str:
        """``clause`` for "do we hold this player's scorecards for that year at all".

        A Cricket Australia season total is added back for a year the club holds
        no scorecards for (services/summary_only_seasons). A year whose only
        scorecards are games left out of the senior tally IS held: judging it by
        the tally would call it empty and bring the whole season total back, the
        left-out games in it.
        """
        if not self.tally_active:
            return self.clause(column, game_alias=game_alias)
        out = self.competition_clause(column) + self.grade_clause(column)
        if self._base_excluded_ids:
            out += f" AND ({column} IS NULL OR NOT ({column} = ANY(:{self._base_param})))"
        return out + self.format_clause(game_alias or column.split(".")[0])

    def clause(
        self,
        column: str = "g.grade_id",
        kind: str = "game",
        *,
        game_alias: Optional[str] = None,
        label_column: Optional[str] = None,
        ungrouped_ok: bool = False,
    ) -> str:
        """A WHERE fragment (leading AND) narrowing to what is in scope.

        ``column IS NULL OR NOT (...)`` rather than a bare ``NOT (...)``: with a
        NULL grade_id the ANY(...) comparison is NULL and NOT NULL is NULL, so a
        grade-less manual game would be dropped by a filter that has no opinion
        about it.

        ``kind`` says what the row is, because the FORMAT half of a scope can
        only be asked of a row that has a format:

        - ``'game'`` (the default, and what all ~22 per-game call sites pass
          implicitly): the row is a game, so the per-fixture format condition is
          appended. The games alias is taken from ``column`` unless
          ``game_alias`` names a different one — which two call sites need,
          because they express the CATEGORY exclusion against the joined
          ``grades`` row (``gr.id``) while the format still has to be read off
          each game's own ``match_format``.
        - ``'aggregate'``: a ``player_season_stats`` residual. It has no game
          behind it and so no format at all — under a format filter it drops out
          rather than being counted as whichever format is being asked for.
        - ``'grade'``: a genuine grade LISTING, with no game in the query at all.
          A grade is in scope if it has at least one game of a wanted format.
          Do NOT use this for a per-innings query that merely joins grades: it
          would let every innings in a grade that sometimes plays two-day cricket
          count as two-day, which is the whole bug this design exists to avoid.

        The COMPETITION half is appended for every ``kind``, because unlike a
        format it is a property of the GRADE and so is answerable wherever a
        grade column is. A row with no grade — a career-scope import residual,
        a grade-less manual game — carries no competition and drops out; see
        the module docstring for why that is the right way round.
        """
        # A residual (it carries a label_column) or a CA season total
        # (`ungrouped_ok`) has no grade to place in a competition, so "All"
        # keeps it; see `competitions_all`.
        keep_ungrouped = kind == "aggregate" and (label_column is not None or ungrouped_ok)
        out = self.competition_clause(column, keep_ungrouped=keep_ungrouped) + self.grade_clause(column)
        if self.category_active:
            if label_column is not None:
                # A residual that carries a classifiable grade_label (an import
                # row) is judged by that label, not by its NULL grade_id — the
                # bare `column IS NULL OR ...` above keeps every import residual
                # under every category pick, which is how a senior season
                # imported before CA's per-grade data shows up under Juniors,
                # Women's and Masters alike. A residual with a real grade_id (a
                # season adjustment) is still judged by it; a truly label-less
                # career lump is kept under the club default and under any pick that
                # includes senior cricket, since it cannot be classified. Under a
                # pick that leaves senior out (Juniors, Women's, Masters) it has no
                # claim to be in that category either: a club's history book with
                # no grades showed 42 matches under Juniors for a player with none.
                keep_unlabelled = "TRUE" if self._keeps_unlabelled else "FALSE"
                out += (
                    f" AND (CASE WHEN {column} IS NOT NULL"
                    f" THEN NOT ({column} = ANY(:{self.param}))"
                    f" WHEN {label_column} IS NULL THEN {keep_unlabelled}"
                    f" ELSE NOT ({label_column} = ANY(CAST(:{self._label_param} AS text[]))) END)"
                )
            else:
                out += f" AND ({column} IS NULL OR NOT ({column} = ANY(:{self.param})))"
        if self.skip_formats and kind == "game":
            # An EXCLUSION of games known to be one of these, never an include
            # list: a game nobody recorded a match type for is kept.
            alias = game_alias or column.split(".")[0]
            out += f" AND COALESCE(NOT (({format_sql_case(alias)}) = ANY(:{self._skip_param})), TRUE)"
        if not self.format_active:
            return out
        if kind == "game":
            out += self.format_clause(game_alias or column.split(".")[0])
        elif kind == "aggregate":
            out += " AND FALSE"
        elif kind == "grade":
            out += (
                " AND EXISTS (SELECT 1 FROM v_effective_games gsf"
                f" WHERE gsf.grade_id = {column}{self.format_clause('gsf')})"
            )
        return out

    def format_clause(self, alias: str = "g") -> str:
        """The per-fixture format condition for a games row.

        A grade is NOT the unit here, and that is the whole point: Applecross
        1st Grade plays 32 one-day and 26 two-day games inside one season, so
        asking for the two-day figures has to read each fixture's own
        ``match_format``.

        A game whose format was never recorded (every game synced before that
        column had a writer) falls back to its GRADE'S format, but only when the
        grade plays exactly one format — an unrecorded game in a mixed grade
        genuinely cannot be placed, and guessing would put one-day runs in the
        two-day column.
        """
        if not self.format_active:
            return ""
        expr = format_sql_case(alias)
        cond = f"({expr}) = ANY(:{self._fmt_param})"
        if self.format_fallback_ids:
            cond += (
                f" OR (({expr}) IS NULL AND {alias}.grade_id ="
                f" ANY(:{self._fmt_fallback_param}))"
            )
        return f" AND ({cond})"

    def competition_clause(self, column: str = "g.grade_id", *, keep_ungrouped: bool = False) -> str:
        """The competition condition for a grade column (leading AND).

        A plain inclusion with NO ``IS NULL`` tolerance, which is the opposite
        of the category clause above and deliberate: a grade in no competition,
        or a row with no grade at all, is not in the competition being asked
        for. See the module docstring.

        A subquery rather than a resolved list of grade ids — an established
        club has hundreds of grade rows against a handful of competitions, so
        this binds a few uuids and reads ``ix_grades_competition``.
        """
        if not self.competition_active:
            return ""
        if not self.competitions:
            # Competitions were asked for and none of them are this club's.
            # Nothing matches — never everything.
            return " AND FALSE"
        extra = (f" OR {column} = ANY(:{self._comp_extra_param})"
                 if self.competition_extra_ids else "")
        # `keep_ungrouped` is asked for by the residual readers only, and only
        # an "All" pick honours it: a row with no grade is in All and in no
        # single competition.
        ungrouped = f"{column} IS NULL OR " if keep_ungrouped and self.competitions_all else ""
        return (
            f" AND ({ungrouped}{column} IN (SELECT gsc.id FROM grades gsc"
            f" WHERE gsc.competition_id = ANY(:{self._comp_param})){extra})"
        )

    def grade_clause(self, column: str = "g.grade_id") -> str:
        """The picked-grade condition for a grade column (leading AND).

        An INCLUSION with no ``IS NULL`` tolerance, like the competition clause:
        a grade-less manual game, or a career residual with no grade, is not in
        the grade being asked for. A list of grade ids rather than a subquery,
        because a grade NAME spans a row per season (plus another club's row on
        a shared fixture) and is resolved to ids once in Python, which keeps the
        SQL a bound array that pushes down into the ``v_effective_*`` views.
        """
        if not self.grade_active:
            return ""
        if not self.grade_pick_ids:
            # Grades were asked for and none of them are this club's.
            return " AND FALSE"
        return f" AND ({column} = ANY(:{self._grade_param}))"

    def bind(self, params: dict) -> dict:
        """Add this scope's bind parameters to a params dict, in place."""
        if self.category_active:
            params[self.param] = self.excluded_ids
            params[self._label_param] = list(self.excluded_labels)
        if self.skip_formats:
            params[self._skip_param] = list(self.skip_formats)
        if self.tally_active and self._base_excluded_ids:
            params[self._base_param] = self._base_excluded_ids
        if self.format_active:
            params[self._fmt_param] = list(self.formats)
            if self.format_fallback_ids:
                params[self._fmt_fallback_param] = self.format_fallback_ids
        if self.grade_active and self.grade_pick_ids:
            params[self._grade_param] = list(self.grade_pick_ids)
        if self.competitions:
            params[self._comp_param] = list(self.competitions)
            if self.competition_extra_ids:
                params[self._comp_extra_param] = self.competition_extra_ids
        return params

    def formats_only(self) -> "GradeScope":
        """This scope with the CATEGORY half dropped and the format half kept.

        The senior tally goes with it: naming a grade shows the grade.

        For the call sites where an explicitly picked grade beats the category
        default: someone who chose "Under 14s" from the dropdown plainly wants
        the juniors, so the category exclusion has to go. The FORMAT filter must
        NOT go with it — picking 4th Grade and Two Day is the single most useful
        combination this filter has, and a grade that plays both formats is
        exactly the case it exists for. Dropping both is what left the Match Type
        pills doing nothing whenever a grade was selected.

        The COMPETITION filter is kept for the same reason as the format one:
        a grade picked inside a competition is not a contradiction. (The page's
        "All" sends every competition, so it can now be there without anyone
        narrowing; `competitions_all` is what tells the two apart.)
        """
        return GradeScope(
            self.categories, [], (), self.param,
            formats=self.formats, format_fallback_ids=self.format_fallback_ids,
            competitions=self.competitions, competition_names=self.competition_names,
            competition_extra_ids=self.competition_extra_ids,
            hidden_grade_ids=self.hidden_grade_ids,
            grades=self.grades, grade_names=self.grade_names,
            grade_pick_ids=self.grade_pick_ids,
            competitions_all=self.competitions_all,
        )

    def as_meta(self) -> dict:
        """What the API reports back so a page can label a filtered figure."""
        return {
            "categories": list(self.categories),
            "excluded_categories": list(self.excluded_categories),
            "formats": list(self.formats) if self.formats is not None else None,
            "competitions": list(self.competitions) if self.competitions is not None else None,
            "competition_names": list(self.competition_names),
            "grades": list(self.grade_names) if self.grades is not None else None,
            "grade_active": self.grade_active,
            "active": self.active,
            "category_active": self.category_active,
            "juniors_hidden": bool(self.hidden_grade_ids),
            "format_active": self.format_active,
            "competition_active": self.competition_active,
            # What the club leaves out of its senior tally, only while it is
            # being left out of these figures, so a page can say so.
            "not_senior": ({"formats": list(self.skip_formats), "names": list(self.tally_names)}
                           if self.tally_active else None),
        }

    def left_out_scopes(self) -> list[tuple[str, "GradeScope"]]:
        """The games this scope's senior tally leaves out, as scopes of their own.

        One for the match types and one for the flagged grades, with no overlap
        (a T20 in a flagged grade is the grade's), so a profile can show each on
        its own line.
        """
        def make(extra_ids=(), **kw):
            return GradeScope(
                self.categories, [*(i for i in self._base_excluded_ids), *extra_ids],
                self.excluded_categories, self.param, hidden_grade_ids=self.hidden_grade_ids,
                competitions=self.competitions, competition_names=self.competition_names,
                competition_extra_ids=self.competition_extra_ids,
                competitions_all=self.competitions_all, **kw)
        out = []
        if self.skip_formats:
            out.append(("formats", make(self.tally_grade_ids, formats=self.skip_formats,
                                        format_fallback_ids=self.tally_format_ids)))
        if self.tally_grade_ids:
            out.append(("grades", make(grades=self.tally_names or ("",), grade_names=self.tally_names,
                                       grade_pick_ids=self.tally_grade_ids)))
        return out


async def _resolve_competitions(session: AsyncSession, org_id, wanted):
    """Narrow a competition selection to the ones this club actually holds.

    The ids arrive from a browser, so an id belonging to another club is
    dropped here rather than being allowed anywhere near a WHERE clause. The
    names come back with them so a page can label a filtered figure without a
    second request.
    """
    if not wanted:
        return tuple(wanted or ()), ()
    res = await session.execute(
        text(
            "SELECT id, name FROM club_competitions"
            " WHERE organisation_id = CAST(:org AS UUID) AND id = ANY(:ids)"
        ),
        {"org": str(org_id), "ids": [str(w) for w in wanted]},
    )
    rows = {str(row[0]): row[1] for row in res.fetchall()}
    kept = tuple(w for w in wanted if w in rows)
    return kept, tuple(rows[w] for w in kept)


async def _resolve_picked_grades(session: AsyncSession, org_id, wanted, club_grades):
    """Turn picked grade names into the grade rows they stand for.

    Returns ``(grade ids, picked names)``. The names are the ones this club
    actually lists; a name nobody here holds (a stale link, another club's
    grade, a typo) is dropped, so an all-junk pick is an active filter matching
    nothing and never one matching everything.

    A picked value can be either spelling the picker has used: the DISPLAY name
    ``/organisations/{org}/grades`` lists (Manage Grades' rename, else the merge's
    canonical name, else the grade's own) or the canonical name a saved link
    carries. Both resolve to a grade KEY (sponsor suffix off, lowercased, folded
    through the club's merges, exactly as ``club_grade_rows`` keys every row), so
    a grade renamed on Manage Grades, merged under another name, or renamed by
    Cricket Australia between seasons still lands on every season's row, and on
    the other club's row when a shared fixture sits in it.
    """
    aliases = await grade_alias_map(session, org_id)
    # The club's own renames: display name -> the canonical grade it renames.
    res = await session.execute(
        text(
            "SELECT DISTINCT gr.name, gr.display_name_override FROM grades gr"
            " JOIN seasons s ON s.id = gr.season_id"
            " WHERE s.organisation_id = CAST(:org AS UUID)"
            " AND gr.display_name_override IS NOT NULL"
        ),
        {"org": str(org_id)},
    )
    rename_key: dict[str, str] = {}
    for name, override in res.fetchall():
        key = grade_key(name)
        rename_key[grade_key(override)] = aliases.get(key, key)
    held = {row.key for row in club_grades}
    keys: set[str] = set()
    names: list[str] = []
    for picked in wanted:
        key = grade_key(picked)
        key = rename_key.get(key) or aliases.get(key, key)
        if key in held:
            keys.add(key)
            names.append(picked)
    ids = [row.id for row in club_grades if row.key in keys]
    return ids, tuple(names)


async def resolve_scope(
    session: AsyncSession,
    org_id,
    categories=None,
    *,
    formats=None,
    competitions=None,
    grades=None,
    param: str = "gs_excluded_grade_ids",
    judge_primary: bool = False,
    hidden_grade_ids: Sequence = (),
    senior_tally: bool = False,
) -> GradeScope:
    """Turn a category and/or format selection into the grade ids it leaves out.

    ``senior_tally`` applies what the club does not count towards senior
    figures (services/senior_tally.py, which says when it applies). OPT-IN: it is for a
    reader of players' or the club's FIGURES. A fixture list, a match list or
    BetterIQ's analysis must still see a T20 the club played.

    ``judge_primary`` reads an explicit selection the way the club DEFAULT is
    read — on each grade's primary category — rather than as an inclusion that
    matches any category. It is how the milestone scan asks "this career
    without its junior matches": an explicit all-but-junior selection would
    otherwise keep a Girls Under 16 grade on its women's half, which is junior
    cricket by any reading.

    ``categories`` None falls back to the club's default. A selection covering
    every category (or an org with no grades outside it) yields an inactive
    scope, and therefore no SQL change at all.

    ``formats`` None means no format filter at all, which is the default — a
    format is something someone asks for, never something applied on their
    behalf. ``competitions`` behaves the same way, and its ids are checked
    against the club's own rows before they reach any SQL.

    **The two axes work at different granularities, and that is deliberate.**
    A CATEGORY belongs to a grade: every game in "Under 14s" is junior cricket,
    so the category filter resolves to a list of grade ids and stays out of the
    per-game rows. A FORMAT belongs to a FIXTURE: Applecross 1st Grade plays 32
    one-day and 26 two-day games inside one season, so a grade-level answer
    would be wrong for most of them. The format half is therefore a condition on
    each game's own ``match_format`` (see :meth:`GradeScope.format_clause`), and
    the grade's declared format only stands in for a game whose own was never
    recorded — and then only when the grade plays exactly one format.

    ``hidden_grade_ids`` are the junior grades a club hides from its public
    Stats (``services/junior_hiding.JuniorHiding.grade_ids``, passed only for a
    public viewer of a club that has the switch on). They are left out
    whatever else was picked, so the scope is ACTIVE whenever any exist.

    ``grades`` are grade NAMES as the public Grade picker lists them (Manage
    Grades' rename, else the merge's canonical name, else the grade's own; see
    :func:`_resolve_picked_grades`). It is an INCLUSION like the competition
    axis. **A picked grade beats the CATEGORY half**, the same call
    :meth:`GradeScope.formats_only` makes for the leaderboards: someone who chose
    "Under 14s" plainly wants the juniors, so no category exclusion is built at
    all. The format and competition halves are kept, and a hidden junior grade
    stays hidden whatever was picked.
    """
    # An explicit selection is an INCLUSION ("show me the women's grades") and
    # matches on any of a grade's categories. The club default is an EXCLUSION
    # ("don't count juniors") and matches on the grade's primary category only,
    # which is exactly what it did before grades could carry more than one — so
    # a Girls Under 16 grade stays out of a default that leaves junior out,
    # rather than sneaking back in on its women's half, while someone asking for
    # women's still finds it.
    explicit = normalise_categories(categories) is not None and not judge_primary
    wanted = normalise_categories(categories)
    if wanted is None:
        wanted = await club_default_categories(session, org_id)
    wanted_formats = normalise_formats(formats)
    if wanted_formats is not None and set(wanted_formats) >= set(MATCH_FORMATS):
        # "every format" is the same question as "no format filter", and asking
        # it as a filter would needlessly drop the grades we can't classify.
        wanted_formats = None

    wanted_competitions = normalise_competitions(competitions)
    comp_ids: Optional[tuple] = None
    comp_names: tuple = ()
    if wanted_competitions is not None and org_id:
        comp_ids, comp_names = await _resolve_competitions(
            session, org_id, wanted_competitions
        )
    elif wanted_competitions is not None:
        comp_ids = ()

    wanted_grades = normalise_grade_names(grades)
    category_filter = set(wanted) < set(GRADE_CATEGORIES)
    if wanted_grades is not None:
        # Picking a grade is a choice between what the club shows, never a way
        # to be told "nothing" because the default leaves that category out.
        category_filter = False
        wanted = GRADE_CATEGORIES
    # Decided on the selection as it stands, so a picked grade (which sets
    # `wanted` to everything just above) switches it off. The check on a picked
    # competition waits until we know whether it is the page's own "All".
    rules = senior.NONE
    if senior_tally and org_id and senior.is_senior_selection(wanted):
        rules = await senior.load_rules(session, org_id)
        if wanted_formats is not None:
            rules = rules._replace(formats=())
    # The grade walk below is also what finds the shared fixtures a competition
    # filter has to reach, so a competition-only scope runs it too.
    if not org_id or (not category_filter and wanted_formats is None
                      and not comp_ids and wanted_grades is None and not rules.any):
        return GradeScope(
            wanted, [], [], param, formats=wanted_formats,
            competitions=comp_ids, competition_names=comp_names,
            hidden_grade_ids=hidden_grade_ids,
            grades=() if wanted_grades is not None else None,
        )

    name_categories = (
        await org_grade_category_sets(session, org_id)
        if category_filter else {}
    )
    name_formats = (
        await org_grade_format_sets(session, org_id)
        if wanted_formats is not None or rules.formats else {}
    )
    # EVERY grade this club's games can land in, not just the ones it owns.
    # A fixture between two synced clubs is one `games` row pointing at
    # whichever club synced it first, so our own match can sit in THEIR grade
    # row — and a grade missing from this list is a grade the exclusion below
    # can never name, which (the filter being an exclusion) means it is KEPT by
    # every category at once. That is how 28 senior matches read as juniors as
    # well as seniors. See services/club_grades.py.
    club_grades = await club_grade_rows(session, org_id)
    pick_ids: list = []
    pick_names: tuple = ()
    if wanted_grades is not None:
        pick_ids, pick_names = await _resolve_picked_grades(
            session, org_id, wanted_grades, club_grades)
    # "All competitions" is every one the club offers, selected together. The
    # pills are single-select, so only the page's own "All" can send the lot.
    comps_all = False
    if comp_ids:
        offered = {str(c["id"]) for c in await org_available_competitions(session, org_id)}
        comps_all = bool(offered) and offered <= {str(c) for c in comp_ids}
    if wanted_competitions is not None and not comps_all:
        rules = senior.NONE  # a named competition shows everything in it
    tally_format_ids: list = []
    tally_grade_ids: list = []
    excluded_ids = []
    excluded_categories = set()
    fallback_ids = []
    comp_ids_set = set(comp_ids or ())
    comp_grade_ids = []
    for row in club_grades:
        grade_id, name = row.id, row.name
        if (comp_ids and not row.is_own and row.competition_id is not None
                and str(row.competition_id) in comp_ids_set):
            comp_grade_ids.append(grade_id)
        if not category_filter and wanted_formats is None and not rules.any:
            continue
        cats = categories_for_name(name_categories, name)
        # A grade carrying several categories is in scope if ANY of them is
        # wanted: a Girls Under 14 grade belongs to a club's juniors AND to its
        # women's cricket, and asking for either should find it. Under the
        # default that collapses to the primary category — see `explicit` above.
        judged = cats if explicit else {primary_category(cats)}
        if category_filter and not (judged & set(wanted)):
            excluded_ids.append(grade_id)
            excluded_categories.update(cats)
            continue
        if row.key in rules.grade_keys or (
                row.competition_id is not None and str(row.competition_id) in rules.competition_ids):
            tally_grade_ids.append(grade_id)
            continue
        if rules.formats:
            plays = formats_for_name(name_formats, name)
            if plays and plays <= set(rules.formats):
                tally_format_ids.append(grade_id)
                continue
        if wanted_formats is not None:
            # Only a single-format grade can stand in for a game whose own
            # match_format was never recorded. A mixed grade (Applecross 1st
            # Grade: 32 one-day, 26 two-day) says nothing useful about one
            # unlabelled fixture in it, so that game stays out.
            fmts = formats_for_name(name_formats, name)
            if len(fmts) == 1 and (fmts & set(wanted_formats)):
                fallback_ids.append(grade_id)

    # A BetterImport (or hand-entered) season residual carries no grade_id, only
    # a free-text grade_label ("Division 3"). The exclusion above is keyed on
    # grade_id, so it can never name such a row and keeps it under every
    # category — a senior season imported before Cricket Australia's per-grade
    # data then reads as junior/women's/masters as well. Classify each distinct
    # label exactly as a grade name is classified (its stored categories, else
    # `suggest_categories`) and exclude the ones out of scope. Only when a
    # category filter is active, and only the labels themselves — no per-row
    # cost. See `GradeScope.clause`'s `label_column` branch.
    excluded_labels: list[str] = []
    tally_labels: list[str] = []
    label_aliases = await grade_alias_map(session, org_id) if rules.grade_keys else {}
    if category_filter or rules.any:
        label_rows = await session.execute(
            text(
                "SELECT DISTINCT grade_label FROM import_effective_deltas"
                " WHERE organisation_id = CAST(:org AS UUID)"
                " AND grade_label IS NOT NULL"
            ),
            {"org": str(org_id)},
        )
        for (label,) in label_rows.fetchall():
            cats = categories_for_name(name_categories, label)
            judged = cats if explicit else {primary_category(cats)}
            if category_filter and not (judged & set(wanted)):
                excluded_labels.append(label)
                continue
            plays = formats_for_name(name_formats, label) if rules.formats else set()
            if (label_aliases.get(grade_key(label), grade_key(label)) in rules.grade_keys
                    or (plays and plays <= set(rules.formats))):
                tally_labels.append(label)

    return GradeScope(
        wanted,
        excluded_ids,
        tuple(c for c in GRADE_CATEGORIES if c in excluded_categories),
        param,
        formats=wanted_formats,
        format_fallback_ids=fallback_ids,
        competitions=comp_ids,
        competition_names=comp_names,
        competition_extra_ids=comp_grade_ids,
        excluded_labels=excluded_labels,
        hidden_grade_ids=hidden_grade_ids,
        grades=pick_names if wanted_grades is not None else None,
        grade_names=pick_names,
        grade_pick_ids=pick_ids,
        explicit_categories=explicit,
        competitions_all=comps_all,
        tally_active=rules.any,
        skip_formats=rules.formats,
        tally_format_ids=tally_format_ids,
        tally_grade_ids=tally_grade_ids,
        tally_labels=tally_labels,
        tally_names=(*rules.competition_names, *rules.grade_names),
    )


async def player_categories(session: AsyncSession, player_id, org_id) -> set[str]:
    """The grade categories a player has actually turned out in.

    Reads the grades behind their per-game rows and any grade-attributable
    aggregate residual. A career-level residual carries no grade and so says
    nothing about categories — it is left out here rather than counted as
    senior, since it is equally likely to be junior.
    """
    if not player_id or not org_id:
        return set()
    # ONE PASS FROM THE PLAYER OUTWARDS, never a probe per grade. The first
    # cut asked, for EVERY grade row the club holds, "does this player have a
    # row in a game of yours" — a correlated EXISTS over `v_effective_games`
    # per grade, hundreds of them for an established club, and this runs on
    # every profile endpoint the moment the club's default leaves a category
    # out. Measured live at ~5s of a 6s response, on every club. Start from
    # the player's own rows (indexed on player_id), collect the grades those
    # games sit in, and only then name them.
    res = await session.execute(
        text(
            """
            WITH player_games AS (
                SELECT bi.game_id FROM v_effective_batting_innings bi
                 WHERE bi.player_id = CAST(:pid AS UUID)
                UNION
                SELECT bs.game_id FROM v_effective_bowling_spells bs
                 WHERE bs.player_id = CAST(:pid AS UUID)
                UNION
                SELECT fs.game_id FROM v_effective_fielding_stats fs
                 WHERE fs.player_id = CAST(:pid AS UUID) AND NOT fs.sub_only
                UNION
                SELECT ga.game_id FROM game_appearances ga
                 WHERE ga.player_id = CAST(:pid AS UUID)
            ),
            played_grades AS (
                SELECT g.grade_id
                FROM v_effective_games g
                JOIN player_games pg ON pg.game_id = g.id
                WHERE g.grade_id IS NOT NULL
                UNION
                SELECT pss.grade_id
                FROM v_effective_player_season_stats pss
                WHERE pss.player_id = CAST(:pid AS UUID)
                  AND pss.grade_id IS NOT NULL
            )
            SELECT DISTINCT gr.name
            FROM grades gr
            JOIN seasons s ON s.id = gr.season_id
            JOIN played_grades pg ON pg.grade_id = gr.id
            WHERE s.organisation_id = CAST(:org AS UUID)
            """
        ),
        {"pid": str(player_id), "org": str(org_id)},
    )
    names = await org_grade_category_sets(session, org_id)
    played: set[str] = set()
    for row in res.fetchall():
        played |= categories_for_name(names, row[0])
    return played


async def resolve_scope_for_player(
    session: AsyncSession,
    org_id,
    player_id,
    categories=None,
    *,
    formats=None,
    competitions=None,
    grades=None,
    auto_widen: bool = True,
    param: str = "gs_excluded_grade_ids",
    hidden_grade_ids: Sequence = (),
    senior_tally: bool = False,
) -> tuple[GradeScope, bool]:
    """A scope for one player's own page, widened if the default would empty it.

    A junior who has never played a senior game would otherwise open on a page of
    zeroes, which reads as broken rather than as a filter doing its job. When the
    club's default leaves out every category this player has actually played, the
    categories they DID play are added back and the caller is told, so the page
    can say why it is showing junior figures.

    Only ever applies to the default. An explicit `categories` selection is a
    choice someone made and is honoured even when it comes back empty — otherwise
    switching juniors off for a junior-only player would silently switch them on
    again, and the toggle would look broken instead.

    **Widening is a CATEGORY question only.** A format filter is never widened:
    a player with no T20 matches asking for T20 should see an empty T20 page,
    because that IS the answer. Widening it would quietly show them their two-day
    record under a T20 heading. The same holds for a COMPETITION — a player who
    never turned out in the Border Cup asking for the Border Cup is being told
    something true. The `scope.category_active` gate is what keeps them apart:
    a format-only or competition-only scope is `active` but has nothing to widen.
    """
    explicit = normalise_categories(categories) is not None
    scope = await resolve_scope(
        session, org_id, categories, formats=formats,
        competitions=competitions, grades=grades, param=param,
        hidden_grade_ids=hidden_grade_ids, senior_tally=senior_tally,
    )
    if explicit or not auto_widen or not scope.category_active:
        return scope, False
    played = await player_categories(session, player_id, org_id)
    if not played or played & set(scope.categories):
        return scope, False
    widened = await resolve_scope(
        session, org_id, sorted(set(scope.categories) | played),
        formats=formats, competitions=competitions, grades=grades, param=param,
        hidden_grade_ids=hidden_grade_ids, senior_tally=senior_tally,
    )
    return widened, True


async def org_available_categories(session: AsyncSession, org_id) -> list[str]:
    """The categories this club's grades actually fall into, in canonical order.

    A club with no Masters grade should not be offered a Masters toggle — the
    same rule the lineups endpoint's own `categories` field follows.
    """
    if not org_id:
        return []
    name_categories = await org_grade_category_sets(session, org_id)
    present: set[str] = set()
    for cats in name_categories.values():
        present |= cats
    return [c for c in GRADE_CATEGORIES if c in present]


async def org_available_competitions(session: AsyncSession, org_id) -> list[dict]:
    """The competitions this club can actually be filtered by, in its own order.

    Only competitions that hold at least one grade: a club should not be
    offered a filter that can only ever answer "nobody", which is the same call
    :func:`org_available_categories` and ``ageFilterOptions`` make. A club with
    fewer than two is offered none at all by the callers — a single-competition
    club filtering to its only competition is a control that does nothing.
    """
    if not org_id:
        return []
    from app.services.competitions import list_competitions
    return [c for c in await list_competitions(session, org_id) if c["grade_count"]]


async def org_show_competition_filters(session: AsyncSession, org_id) -> bool:
    """Whether the club has switched its public Competition surfaces on.

    Off by default (migration 305). One switch for everything competition-based
    on the public site: the filter pill row on every stats page AND the
    Competitions breakdown tab on the player profile. It also decides what "All"
    means on those pills — see useGradeFilters on the frontend.
    """
    if not org_id:
        return False
    val = await session.scalar(
        text(
            "SELECT COALESCE(show_competition_filters, false)"
            " FROM organisations WHERE id = CAST(:id AS UUID)"
        ),
        {"id": str(org_id)},
    )
    return bool(val)


async def org_available_formats(session: AsyncSession, org_id) -> list[str]:
    """The formats this club's grades actually play, in canonical order.

    Same rule as :func:`org_available_categories` — a club that has never played
    a two-day game should not be offered a Two Day filter. Empty when nothing
    can be classified at all, which is the honest answer for a club whose games
    predate ``games.match_format`` being written and whose grade names say
    nothing; the filter then simply doesn't render.
    """
    if not org_id:
        return []
    name_formats = await org_grade_format_sets(session, org_id)
    present: set[str] = set()
    for fmts in name_formats.values():
        present |= fmts
    return [f for f in MATCH_FORMATS if f in present]
