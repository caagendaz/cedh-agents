"""Seats in the files of a league. They are numbered from 1 to 4, and P1 goes first.

They used to be P0 to P3. A league from then keeps its files as they are and can go on, so its tables
can have both kinds of rows. These functions tell them apart, and always give the seats as 1 to 4."""

from __future__ import annotations  # for the Python 3.9 of macOS, because share.py needs this

import re


def winner(result: str) -> tuple[int, str] | None:
    """The seat and the name of the winner in a row of results.csv or pilot_results.csv. None if nobody won."""
    if new := re.fullmatch(r"seat ([1-4]) (\S+)", result):
        return int(new[1]), new[2]
    if old := re.fullmatch(r"P([0-3]) (\S+)", result):
        return int(old[1]) + 1, old[2]
    return None


def models(row: dict) -> list[str]:
    """Who played, in the order of the seats, in a row of pilot_results.csv."""
    first = 0 if "p0_model" in row else 1
    return [row.get(f"p{i}_model") or "" for i in range(first, first + 4)]


def in_order(seats: list) -> list | None:
    """The four seats of a pilots.json in the order of the seats. None if they are not the four seats of a game."""
    found = {str(x.get("seat", "")).upper(): x for x in seats if isinstance(x, dict)}
    for first in (1, 0):
        names = [f"P{i}" for i in range(first, first + 4)]
        if len(seats) == 4 and sorted(found) == names:
            return [found[name] for name in names]
    return None
