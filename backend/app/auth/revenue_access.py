"""Who may see BetterCricket's revenue (Better HQ > CRM > Revenues).

Named people, by direct instruction: a super admin who is not on this list is refused by the
API and never shown the menu tile. Kept free of imports so /auth/me can read it.
"""

# Usernames, in the lower case every login is stored in.
REVENUE_VIEWERS = frozenset({"elton", "eltonb", "jack"})


def may_view_revenues(username: str | None, role: str | None) -> bool:
    return role == "super_admin" and (username or "").lower() in REVENUE_VIEWERS
