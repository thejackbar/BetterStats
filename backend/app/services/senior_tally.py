"""What a club does NOT count towards its senior tally.

Some clubs do not recognise T20 games, or a social side, or one competition, in
the number they call a player's senior games. A club says so in three places:
match types on Club Settings, and a switch on each grade and each competition on
Grades & Competitions. Nothing is set by default, so every other club's figures
stay exactly as they were.

**When it applies.** Only to a SENIOR figure, which is any selection of grade
types that leaves juniors out and has men's or women's cricket in it: the
default where juniors are left out, the Men's pill, and the "without juniors"
half of a milestone. A selection with juniors in it is a full career, and a full
career counts everything.

**Naming something always shows it.** A picked match type switches the match
type rule off, and a picked grade or competition switches all of it off: someone
who asks for T20 wants the T20s.

It leaves out only what it KNOWS does not count. A game with no match type on
record is kept, unless its grade plays nothing but a match type that is left out.

The SQL is ``grade_scope.GradeScope``'s; this module reads the setting, decides
when it applies, and words it.
"""
from typing import Iterable, NamedTuple, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.grade_labels import FORMAT_LABELS, MATCH_FORMATS, grade_alias_map, grade_key, normalise_format


class Rules(NamedTuple):
    formats: tuple = ()             # MATCH_FORMATS keys that do not count
    grade_keys: frozenset = frozenset()   # grade_key()s, folded through merges
    grade_names: tuple = ()         # the same grades as the club reads them
    competition_ids: frozenset = frozenset()
    competition_names: tuple = ()

    @property
    def any(self) -> bool:
        return bool(self.formats or self.grade_keys or self.competition_ids)


NONE = Rules()


def clean_formats(value) -> Optional[list[str]]:
    """The stored form of a match type list: valid keys in canonical order, or None for "all count".

    Leaving out every match type would leave a club with no senior cricket at all, which nobody
    can have meant, so that is refused with ValueError rather than saved.
    """
    picked = {f for f in (normalise_format(v) for v in (value or [])) if f}
    if picked >= set(MATCH_FORMATS):
        raise ValueError("At least one match type has to count towards senior figures.")
    return [f for f in MATCH_FORMATS if f in picked] or None


def is_senior_selection(categories: Iterable[str]) -> bool:
    cats = set(categories)
    return "junior" not in cats and bool(cats & {"senior", "womens"})


async def load_rules(session: AsyncSession, org_id) -> Rules:
    if not org_id:
        return NONE
    row = (await session.execute(text("""
        SELECT o.senior_excluded_formats AS formats,
               ARRAY(SELECT DISTINCT gr.name FROM grades gr JOIN seasons s ON s.id = gr.season_id
                      WHERE s.organisation_id = o.id AND gr.counts_senior IS FALSE) AS grades,
               ARRAY(SELECT c.id::text FROM club_competitions c
                      WHERE c.organisation_id = o.id AND c.counts_senior IS FALSE
                      ORDER BY c.name) AS comp_ids,
               ARRAY(SELECT c.name FROM club_competitions c
                      WHERE c.organisation_id = o.id AND c.counts_senior IS FALSE
                      ORDER BY c.name) AS comp_names
          FROM organisations o WHERE o.id = CAST(:org AS uuid)
    """), {"org": str(org_id)})).mappings().first()
    if not row:
        return NONE
    stored = row["formats"] if isinstance(row["formats"], list) else []
    formats = tuple(f for f in MATCH_FORMATS if f in {normalise_format(v) for v in stored})
    keys, names = frozenset(), ()
    if row["grades"]:
        aliases = await grade_alias_map(session, org_id)
        keys = frozenset(aliases.get(grade_key(n), grade_key(n)) for n in row["grades"])
        shown = (await session.execute(text("""
            SELECT DISTINCT COALESCE(gr.display_name_override, gr.name) AS shown, gr.name
              FROM grades gr JOIN seasons s ON s.id = gr.season_id
             WHERE s.organisation_id = CAST(:org AS uuid) AND gr.counts_senior IS FALSE
             ORDER BY 1
        """), {"org": str(org_id)})).all()
        # A name merged into another reads as the one it was merged into.
        names = tuple(dict.fromkeys(
            s for s, n in shown if grade_key(n) not in aliases)) or tuple(dict.fromkeys(s for s, _ in shown))
    return Rules(formats, keys, names, frozenset(row["comp_ids"] or ()), tuple(row["comp_names"] or ()))


def join_words(words: Iterable[str]) -> str:
    items = [w for w in words if w]
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}" if items else ""


def format_words(formats: Iterable[str]) -> list[str]:
    """Match types as they read before "matches": T20, one day, two day."""
    return [FORMAT_LABELS[f] if f == "t20" else FORMAT_LABELS[f].lower() for f in formats if f in FORMAT_LABELS]


def left_out_words(*, junior: bool, formats: Iterable[str] = (), names: Iterable[str] = ()) -> str:
    """What sits before "matches" in "excluding ... matches": "junior and T20"."""
    names = list(names)
    if len(names) > 2:
        names = ["other uncounted"]
    return join_words((["junior"] if junior else []) + format_words(formats) + names)
