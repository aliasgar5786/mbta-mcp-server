"""Two baselines a team might ship first. Both read stops.txt-shaped rows from the same index."""
from __future__ import annotations

import difflib


def substring_first(stops: list[dict], query: str):
    """Case-insensitive substring search, first hit in file order, rolled up to its station."""
    q = query.lower().strip()
    for s in stops:
        if q in s["name"].lower():
            return s["parent"] or s["stop_id"]
    return None


def fuzzy_best(stops: list[dict], query: str, cutoff: float = 0.6):
    """Closest name by difflib ratio over all stop names, rolled up to its station."""
    names = {}
    for s in stops:
        names.setdefault(s["name"].lower(), s["parent"] or s["stop_id"])
    hit = difflib.get_close_matches(query.lower().strip(), list(names), n=1, cutoff=cutoff)
    return names[hit[0]] if hit else None
