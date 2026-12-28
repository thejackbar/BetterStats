"""Who was only a 12th man or substitute fielder: read from the SHAPE of CA's scorecard.

Cricket Australia's scorecard has no substitute marker. A team-sheet player is
`participantId`, `name`, `shortName`, `roles` and nothing else; `nonPlayingMembers` holds a
coach. A reserve who never took the field for a batting or bowling or catching line is on the
sheet and nowhere else. CA's own match list shows the game and CA's season total sometimes
leaves it out and sometimes counts it, so neither is a marker.

A named player is a RESERVE when all of these hold:
  1. their side has a batting card, meaning it batted
  2. they are not on that card at all, not even as "Did Not Bat"
  3. they have no bowling or fielding row anywhere in the game
  4. they sit beyond slot 11 on the team sheet

Everything else that is "named and nothing recorded" is a player who played, or a game that
was never going to be a match, and is NOT a reserve:
  ON_CARD_DNB        on the batting card as Did Not Bat: in the side, just did not bat
  SIDE_DID_NOT_BAT   the side never batted (rain, forfeit): there is no card to be missing from
  INSIDE_XI          off the card but in slots 1 to 11: CA counts these as often as not
  HAS_STATS          the card carries a line for them
  NOT_ON_SHEET       the id is not on the sheet (a stale team list, or a different participant)
  NO_CARD            CA returned nothing

Evidence for the rule (Applecross and Across The Waves, 121 flagged games, 98 player-seasons):
the whole gap to CA's total explained in 77 of them. In the four Applecross cases where CA's total
counted a flagged game, the club believes the players were injury substitutes. See
docs/dev-notes/archive/data-sources-and-sync.md ("The 12th man audit") and
docs/dev-notes/archive/stats-figures-records-and-filters.md ("A 12th man who did not play").
`app.scripts.audit_twelfth_man` re-runs the test against any club.

A LATE WITHDRAWAL is the other way a named player never played: the sync stores an appearance for
everyone on the sheet when it first reads a game, and a sheet read before the game can still name
somebody CA drops later. Nothing used to remove that row, so the game counted for a player CA does not
list (Applecross, Nuwani Jayaweera: 51 against CA's 50). `classify_withdrawal` and
`services/withdrawn_appearances.py` handle it; the mark is `is_reserve` TRUE with `sheet_slot` NULL.

Pure functions: no I/O, no database.
"""
from __future__ import annotations

from app.services import participant_names

XI = 11  # the side is 11; a name past this slot is a reserve

TWELFTH_MAN = "TWELFTH_MAN"
CODES = (TWELFTH_MAN, "ON_CARD_DNB", "SIDE_DID_NOT_BAT", "INSIDE_XI", "HAS_STATS", "NOT_ON_SHEET", "NO_CARD")
_DNB_TEXT = {"did not bat", "dnb", "absent"}

# A WITHDRAWAL is a different thing from a reserve and shares the flag. We stored the player as named
# (a team sheet read before the game) and CA's final sheet no longer names them: a late withdrawal.
# `is_reserve` TRUE with `sheet_slot` NULL is that mark. A real reserve always carries the slot it held
# (`reserve_flags` and the backfill both write it), so the pair cannot be mistaken for one, and every
# reader that already skips a reserve skips a withdrawal with no change.
WITHDRAWN = "WITHDRAWN"
SAME_NAME_ON_SHEET = "SAME_NAME_ON_SHEET"
# More than this share of a side's stored appearances missing from the final sheet reads as a damaged or
# partial sheet, not as that many people pulling out. Nothing is marked, and a person is told.
WITHDRAWN_MAX_SHARE = 0.5


def _lower(v) -> str:
    return str(v or "").lower()


def _judge(card: dict, team: dict, slot: int, guids: set[str]) -> str:
    """The class for one player (any id in `guids`) at 1-based `slot` of `team`'s sheet."""
    tid = team.get("id")
    side_batted = False
    on_card = None  # the player's own batting row on their side's card
    has_bowl_or_field = False
    for inn in card.get("innings") or []:
        if inn.get("battingTeamId") == tid and inn.get("batting"):
            side_batted = True
            for b in inn["batting"]:
                if _lower(b.get("participantId")) in guids:
                    on_card = b
        for row in (inn.get("bowling") or []) + (inn.get("fielding") or []):
            if _lower(row.get("participantId")) in guids:
                has_bowl_or_field = True
    if has_bowl_or_field:
        return "HAS_STATS"
    if on_card is not None:
        return "ON_CARD_DNB" if _lower(on_card.get("dismissalType")) in _DNB_TEXT else "HAS_STATS"
    if not side_batted:
        return "SIDE_DID_NOT_BAT"
    return "INSIDE_XI" if slot <= XI else TWELFTH_MAN


def classify(card: dict | None, guids: set[str]) -> dict:
    """Judge one named-only appearance from CA's scorecard.

    `guids` is every participant id the player can carry on a card (their own raw GUID plus
    any merged into them), lower-case. Returns {code, slot, sheet}: slot is 1-based, sheet is
    the size of the player's team list.
    """
    out = {"code": "NO_CARD", "slot": None, "sheet": None}
    if not card or not card.get("teams"):
        return out
    for t in card["teams"]:
        for i, p in enumerate(t.get("players") or []):
            if _lower(p.get("participantId")) in guids:
                out.update(slot=i + 1, sheet=len(t.get("players") or []))
                out["code"] = _judge(card, t, i + 1, guids)
                return out
    out["code"] = "NOT_ON_SHEET"
    return out


# ── Extras CA leaves out, read from the card's shape (`extra_shape`) ─────────────────────────────
#
# `_judge` above is what the sync and the backfill apply BY THEMSELVES, so it stays narrow. Three more
# shapes name a player who was an extra, and each misses it (Tristram Fletcher, Applecross, read 318
# against CA's 315; all three games are his, and CA's per-grade totals leave each one out):
#
#   SUB_FIELDER_EXTRA  beyond the XI and the only line is fielding: a substitute fielder who took a
#                      catch (2009 T20, 12th of 12, Did Not Bat at 12; 2013 3rd Grade, 13th of 13, off a
#                      12-name card). `_judge` reads any fielding row as HAS_STATS.
#   OFF_CARD_EXTRA     off a batting card that already holds 11 or more names. The team sheet is not in
#                      batting order, so the sheet slot says nothing (2022: 3rd of 13 on the sheet, off a
#                      12-name card); `_judge` reads that as INSIDE_XI.
#   DNB_BEYOND_XI      Did Not Bat at order 12 or later. CA counts this one as often as not (a 2017 10th
#                      Grade game of his is counted), so it is never acted on without CA's own total.
#
# None of these is applied on shape alone: `services/ca_matched_extras` marks a game only where CA's
# per-grade total is below the games we hold in that grade, so CA itself agrees a game is extra.
SUB_FIELDER_EXTRA = "SUB_FIELDER_EXTRA"
OFF_CARD_EXTRA = "OFF_CARD_EXTRA"
DNB_BEYOND_XI = "DNB_BEYOND_XI"
EXTRA_CODES = (SUB_FIELDER_EXTRA, OFF_CARD_EXTRA, DNB_BEYOND_XI)

_FIELD_KEYS = ("totalCatches", "catches", "wicketKeeperCatches", "runOuts", "unassistedRunOuts",
               "assistedRunOuts", "stumpings")


def _counts(row: dict) -> bool:
    """A fielding row with something in it. CA lists fielders with all zeros too."""
    for k in _FIELD_KEYS:
        try:
            if int(row.get(k) or 0) > 0:
                return True
        except (TypeError, ValueError):
            continue
    return False


# CA writes 99 as the batting order of a Did Not Bat with no order of its own, so when a side loses few
# wickets eight names can sit at 99. That is "no order", not "99th": fall back to the row's place in the list.
_NO_ORDER = 99


def _card_order(row: dict, index: int) -> int:
    try:
        order = int(row.get("batOrder") or 0)
    except (TypeError, ValueError):
        order = 0
    return order if 0 < order < _NO_ORDER else index


def extra_shape(card: dict | None, guids: set[str]) -> dict:
    """Is the player (any id in `guids`, lower-case) an extra beyond the XI on CA's card?

    Returns {code, position, slot, sheet}. `code` is one of `EXTRA_CODES`, or None for anything else
    (they batted or bowled, they are inside the XI, their side never batted, no card). `position` is
    where they sit past the XI: their batting order if they are on the card, else one past the card,
    else their sheet slot; 12 reads as a 12th man and 13 or later as a 13th man.
    """
    out = {"code": None, "position": None, "slot": None, "sheet": None}
    if not card or not card.get("teams"):
        return out
    team, slot = None, None
    for t in card["teams"]:
        for i, p in enumerate(t.get("players") or []):
            if _lower(p.get("participantId")) in guids:
                team, slot = t, i + 1
                break
        if team is not None:
            break
    if team is None:
        return out
    out.update(slot=slot, sheet=len(team.get("players") or []))
    tid = team.get("id")
    card_len = 0          # the most names on one of this side's batting cards, the player left out
    on_card = []          # the player's own rows on those cards
    fielded = False
    side_batted = False
    for inn in card.get("innings") or []:
        if inn.get("battingTeamId") == tid and inn.get("batting"):
            side_batted = True
            others = {_lower(b.get("participantId")) for b in inn["batting"]
                      if _lower(b.get("participantId")) not in guids}
            card_len = max(card_len, len(others))
            on_card += [(b, i + 1) for i, b in enumerate(inn["batting"])
                        if _lower(b.get("participantId")) in guids]
        for row in inn.get("bowling") or []:
            if _lower(row.get("participantId")) in guids:
                return out          # they bowled: they played
        for row in inn.get("fielding") or []:
            if _lower(row.get("participantId")) in guids and _counts(row):
                fielded = True
    if not side_batted:
        return out
    if any(_lower(b.get("dismissalType")) not in _DNB_TEXT for b, _ in on_card):
        return out                  # they batted: they played
    if on_card:
        position = max(_card_order(b, i) for b, i in on_card)
        if position <= XI:
            return out
        code = SUB_FIELDER_EXTRA if fielded else DNB_BEYOND_XI
    else:
        if card_len >= XI:
            position = card_len + 1
        elif slot > XI:
            position = slot
        else:
            return out
        code = SUB_FIELDER_EXTRA if fielded else OFF_CARD_EXTRA
    out.update(code=code, position=position)
    return out


def card_is_settled(card: dict | None) -> bool:
    """Can this card say who was NOT in the match?

    CA calls it COMPLETED, both team sheets name somebody and a side batted. A card read mid-game, a
    sheet CA has not filled in, or a game nobody batted in cannot rule a name out, so absence from it
    is not evidence of anything.
    """
    if not card or (card.get("status") or "").upper() != "COMPLETED":
        return False
    teams = card.get("teams") or []
    if len(teams) < 2 or any(not (t.get("players") or []) for t in teams):
        return False
    return any(inn.get("batting") for inn in (card.get("innings") or []))


def _sheet_name(p: dict) -> str | None:
    # The same three fields `participant_names.resolve_roster_by_name` reads, so "same name" means one thing.
    return p.get("playerShortName") or p.get("displayName") or p.get("name")


def classify_withdrawal(card: dict | None, guids: set[str], name: str | None = None) -> dict:
    """`classify`, with a `NOT_ON_SHEET` verdict taken further.

    `NOT_ON_SHEET` alone cannot tell a person who pulled out from one CA lists under another id (a new id
    per registration: the sync attaches those by full name). Taking the second kind off would delete a
    match somebody played, so:

      SAME_NAME_ON_SHEET  a player on a sheet carries this player's full name under an id we do not hold.
                          Left alone: very likely the same person.
      WITHDRAWN           not on either sheet by id or by name, and the card is settled: a late withdrawal.
      NOT_ON_SHEET        the card cannot rule anyone out (see `card_is_settled`). Left alone.

    Every other code is `classify`'s, unchanged.
    """
    out = classify(card, guids)
    if out["code"] != "NOT_ON_SHEET":
        return out
    if participant_names.looks_full(name):
        key = participant_names.full_name_key(name)
        for t in (card or {}).get("teams") or []:
            for p in t.get("players") or []:
                if participant_names.full_name_key(_sheet_name(p)) == key:
                    out["code"] = SAME_NAME_ON_SHEET
                    return out
    if card_is_settled(card):
        out["code"] = WITHDRAWN
    return out


def reserve_flags(card: dict | None, team: dict | None) -> dict[str, dict]:
    """Every name on `team`'s sheet: {participantId (lower): {"slot": n, "is_reserve": bool}}.

    For the sync, which has the card in hand and writes one `game_appearances` row per name.
    Nothing is returned for a missing card or team, so the caller leaves `is_reserve` NULL
    ("not judged") and never guesses. A player with their own bowling or fielding row is never
    a reserve here, and the readers also let any stored row override the flag.
    """
    if not card or not team:
        return {}
    out: dict[str, dict] = {}
    for i, p in enumerate(team.get("players") or []):
        pid = _lower(p.get("participantId"))
        if not pid or pid in out:
            continue
        out[pid] = {"slot": i + 1, "is_reserve": _judge(card, team, i + 1, {pid}) == TWELFTH_MAN}
    return out


def sync_flags(card: dict | None, team: dict | None) -> dict[str, dict]:
    """`reserve_flags` for the sync: nothing unless CA calls the game COMPLETED.

    A card read mid-game has no batting yet, which reads as "the side never batted" and would
    stamp a judgement the sync never revisits (it does not rewrite an appearance it already
    holds). Returning nothing leaves `is_reserve` NULL, "not judged", for the backfill to read
    once the game is over.
    """
    if not card or (card.get("status") or "").upper() != "COMPLETED":
        return {}
    return reserve_flags(card, team)
