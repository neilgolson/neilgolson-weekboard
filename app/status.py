"""How a cell's two layers turn into one display status and one grid class.

Rule (spec 4.2): the confirmed layer wins. When it's empty, the display status is
derived from the holder plus the observed layer. The grid classes are the
artifact's own CSS classes, so the page matches it cell for cell.
"""
from __future__ import annotations

from dataclasses import dataclass

HOA_HOLDERS = frozenset({"hoa", "hoa_ar", "hoa_foreclosed_pending"})

# Confirmed status -> artifact CSS class. None means "use the observed-layer class".
CONFIRMED_CLASS = {
    "rented": "rented",
    "exchange": "exch",
    "maintenance": "maint",
    "owner_use": "owner",
    "for_sale": "sale",
    "back_up_for_rent": "up",
    "not_answered": "nab",
    "transferred": "xfer",
    "for_rent": None,
    "partly_rented": None,
    "owner_rental": None,
    "hold_unconfirmed": None,
}

STATUS_LABEL = {
    "owner_use": "Owner week",
    "owner_rental": "Owner week in the rental program",
    "for_rent": "HOA week, for rent",
    "partly_rented": "HOA week, partly booked",
    "rented": "Rented",
    "hold_unconfirmed": "HOA week held, status not confirmed",
    "exchange": "Week exchange",
    "maintenance": "Deep clean",
    "back_up_for_rent": "Going back up for rent",
    "not_answered": "Asked CGL, no answer yet",
    "for_sale": "Unit to be sold",
    "transferred": "Left HOA ownership",
}

HOLDER_LABEL = {
    "owner": "Individual owner",
    "hoa": "HOA",
    "hoa_ar": "HOA, delinquent (AR)",
    "hoa_foreclosed_pending": "HOA, foreclosure pending",
}

SOURCE_LABEL = {
    "cgl_email": "CGL Reservations",
    "airbnb_calendar": "Airbnb calendar",
    "manual": "Neil",
    "cgl_flag": "CGL flag",
    "heritage_site": "Heritage site",
}

# Display statuses that count as "for rent" in the bottom row (any holder).
FOR_RENT = frozenset({"for_rent", "partly_rented", "owner_rental", "back_up_for_rent"})


def is_hoa(holder: str) -> bool:
    return holder in HOA_HOLDERS


def observed_state(open_nights: int | None, listed: bool | None) -> str:
    """'open' (all 7 nights), 'part' (1 to 6) or 'closed'."""
    n = open_nights or 0
    if n >= 7:
        return "open"
    if n > 0:
        return "part"
    return "open" if listed and open_nights is None else "closed"


def derived_status(holder: str, open_nights: int | None, listed: bool | None) -> str:
    obs = observed_state(open_nights, listed)
    if is_hoa(holder):
        return {"open": "for_rent", "part": "partly_rented", "closed": "hold_unconfirmed"}[obs]
    return {"open": "owner_rental", "part": "owner_rental", "closed": "owner_use"}[obs]


def base_class(holder: str, open_nights: int | None, listed: bool | None) -> str:
    """The artifact's observed-layer class: hoa_open, own_part, and so on."""
    return f"{'hoa' if is_hoa(holder) else 'own'}_{observed_state(open_nights, listed)}"


@dataclass(frozen=True)
class Display:
    status: str          # display status, from the enum
    confirmed: bool      # True when it came from the confirmed layer
    css: str             # artifact grid class
    ar_dot: bool         # delinquent marker
    disagree: bool       # layers disagree: a question for the next CGL email


def display(holder: str, status: str | None, open_nights: int | None, listed: bool | None) -> Display:
    base = base_class(holder, open_nights, listed)
    obs = observed_state(open_nights, listed)
    if status:
        css = CONFIRMED_CLASS.get(status) or _layer_class(status, holder, base)
        return Display(status, True, css, False, _disagrees(status, obs))
    return Display(derived_status(holder, open_nights, listed), False, base, holder == "hoa_ar", False)


def _layer_class(status: str, holder: str, base: str) -> str:
    prefix = "hoa" if is_hoa(holder) else "own"
    return {
        "for_rent": f"{prefix}_open",
        "partly_rented": f"{prefix}_part",
        "owner_rental": "own_open",
        "hold_unconfirmed": "hoa_closed",
    }.get(status, base)


def _disagrees(status: str, obs: str) -> bool:
    """CGL says it's for rent but the site doesn't list it, or the reverse."""
    if status in ("for_rent", "back_up_for_rent", "owner_rental"):
        return obs == "closed"
    if status in ("rented", "hold_unconfirmed", "exchange", "maintenance", "owner_use", "transferred"):
        return obs == "open"
    return False
