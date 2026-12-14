"""Turn what a rider types ("porter", "harvard sq", "JFK", "mass ave orange") into MBTA stops.

Riders type short names, abbreviations and line hints. GTFS has 10,000+ stops, most of them bus stops
named like "Massachusetts Ave @ Beacon St". A plain substring search returns the first hit, which is
often a bus stop when the rider meant the station. This resolver:
  1. normalizes both sides the same way (sq -> square, st -> street, & -> and, drops "station"/"stop"),
  2. pulls out a line or mode hint ("red", "orange line", "bus", "commuter rail") and filters on it,
  3. scores stations and standalone stops with exact, prefix, token and fuzzy matches, preferring stations,
  4. says when it is not sure (two close candidates) instead of silently picking one.
"""
from __future__ import annotations

import difflib
import re

ABBR = {
    "sq": "square", "st": "street", "ave": "avenue", "av": "avenue", "rd": "road", "ctr": "center", "cntr": "center",
    "sta": "station", "stn": "station", "blvd": "boulevard", "pl": "place", "pk": "park", "hwy": "highway",
    "pkwy": "parkway", "ct": "court", "dr": "drive", "ln": "lane", "mt": "mount", "n": "north", "s": "south",
    "e": "east", "w": "west", "opp": "opposite", "univ": "university", "hosp": "hospital", "mass": "massachusetts",
    "cent": "center", "gov": "government", "govt": "government", "intl": "international", "ft": "fort", "jct": "junction",
}
DROP = {"station", "stop", "the", "t", "mbta", "please", "at", "train", "trolley", "line", "branch", "bus", "stops"}
LINE_HINTS = {  # phrase -> route ids (or mode prefix) to filter on
    "red line": ["Red"], "red": ["Red"], "orange line": ["Orange"], "orange": ["Orange"], "blue line": ["Blue"],
    "blue": ["Blue"], "green line b": ["Green-B"], "green line c": ["Green-C"], "green line d": ["Green-D"],
    "green line e": ["Green-E"], "b line": ["Green-B"], "c line": ["Green-C"], "d line": ["Green-D"],
    "e line": ["Green-E"], "b branch": ["Green-B"], "c branch": ["Green-C"], "d branch": ["Green-D"],
    "e branch": ["Green-E"], "green line": ["Green-B", "Green-C", "Green-D", "Green-E"],
    "green": ["Green-B", "Green-C", "Green-D", "Green-E"], "mattapan": ["Mattapan"],
    "commuter rail": ["CR-"], "cr": ["CR-"], "silver line": ["741", "742", "743", "746", "749", "751"],
    "ferry": ["Boat-"], "bus": ["BUS"],
}


BARE_COLORS = {"red", "orange", "blue", "green", "cr"}


def norm(text: str) -> str:
    t = text.lower().replace("&", " and ").replace("@", " at ").replace("/", " ").replace("-", " ")
    t = re.sub(r"[^a-z0-9' ]+", " ", t).replace("'", "")
    toks = [ABBR.get(w, w) for w in t.split()]
    return " ".join(w for w in toks if w not in DROP)


# Nicknames riders use that no fuzzy matcher can recover. Added in v1 after the first blind run
# showed them (see evals/stops/README.md); a second blind set was then written to test v1 fairly.
ALIASES = {
    "dtx": "Downtown Crossing", "dtc": "Downtown Crossing", "gov center": "Government Center",
    "bc": "Boston College", "bu": "Boston University East", "mfa": "Museum of Fine Arts", "the pru": "Prudential",
    "pru": "Prudential", "dudley": "Nubian", "dudley square": "Nubian", "dudley sq": "Nubian",
    "comm college": "Community College", "jfk": "JFK/UMass", "umass": "JFK/UMass", "logan": "Airport",
    "logan airport": "Airport", "the airport": "Airport", "sci museum": "Science Park/West End",
    "science museum": "Science Park/West End", "td garden": "North Station", "the garden": "North Station",
    "nubian square": "Nubian", "southie": "Broadway", "lmc": "Longwood Medical Area", "lma": "Longwood Medical Area",
    "assembly row": "Assembly", "hynes": "Hynes Convention Center", "copley square": "Copley",
}


def split_hint(query: str, hints: dict | None = None) -> tuple[str, list[str] | None, str | None]:
    """Return (query without the hint, route filters, the hint phrase)."""
    hints = hints or LINE_HINTS
    q = " " + query.lower().replace("-", " ") + " "
    for phrase in sorted(hints, key=len, reverse=True):
        pat = rf"(?<![a-z]){re.escape(phrase)}(?![a-z])"
        if phrase in BARE_COLORS:  # 'mass ave orange' yes, 'Blue Hill Ave' no: bare colors only at the end
            pat += r"\s*$"
        if re.search(pat, q):
            rest = re.sub(pat, " ", q)
            if norm(rest):  # never strip the whole query ("Mattapan" is also a station)
                return rest.strip(), hints[phrase], phrase
    return query, None, None


SEP = re.compile(r"\s(?:and|at|opposite|opp)\s")


def streets(name_n: str) -> list[str]:
    """'massachusetts avenue at beacon street' -> ['massachusetts avenue', 'beacon street']."""
    return [p.strip() for p in SEP.split(f" {name_n} ") if p.strip()]


def norm_keep_at(text: str) -> str:
    """Like norm() but keeps 'at'/'and' so an intersection's two streets can be split."""
    t = text.lower().replace("&", " and ").replace("@", " at ").replace("/", " and ").replace("-", " ")
    t = re.sub(r"[^a-z0-9' ]+", " ", t).replace("'", "")
    toks = [ABBR.get(w, w) for w in t.split()]
    return " ".join(w for w in toks if w not in DROP - {"at"})


STREET_TYPES = {"street", "avenue", "road", "boulevard", "place", "drive", "lane", "court", "highway", "parkway",
                "way", "terrace", "circle", "square"}


def strip_types(t: str) -> str:
    return " ".join(w for w in t.split() if w not in STREET_TYPES)


def intersection_score(q_raw: str, name_raw: str) -> float | None:
    """Both streets of a rider's 'A & B' must match the stop's 'A @ B' (either order)."""
    qs, ns = streets(norm_keep_at(q_raw)), streets(norm_keep_at(name_raw))
    if len(ns) != 2 or len(qs) < 2:
        return None
    a, b = qs[0], " ".join(qs[1:])

    def m(x, y):
        if x == y:
            return 1.0
        # 'beacon' vs 'beacon street': riders drop the street type
        x2, y2 = strip_types(x), strip_types(y)
        if x2 and x2 == y2:
            return 0.97
        return difflib.SequenceMatcher(None, x2 or x, y2 or y).ratio()
    # both streets must match: take the weaker of the two, not the average
    best = max(min(m(a, ns[0]), m(b, ns[1])), min(m(a, ns[1]), m(b, ns[0])))
    if best < 0.75 and len(b.split()) > 2:  # trailing town or neighborhood: 'main street waltham'
        b2 = " ".join(b.split()[:-1])
        best = max(best, min(m(a, ns[0]), m(b2, ns[1])), min(m(a, ns[1]), m(b2, ns[0])))
    # a trailing town or neighborhood ("... somerville") lowers the ratio a little; that is fine
    return best if best >= 0.75 else None


def score(qn: str, name_n: str) -> float:
    if not qn or not name_n:
        return 0.0
    if qn == name_n:
        return 1.0
    qt, nt = qn.split(), name_n.split()
    one_street = " at " in f" {name_n} " or " opposite " in f" {name_n} "
    s = difflib.SequenceMatcher(None, qn, name_n).ratio() * 0.6
    if name_n.startswith(qn + " "):
        s = max(s, 0.9 if len(qn) >= 4 else 0.6)
    elif name_n.startswith(qn):
        s = max(s, 0.8 if len(qn) >= 4 else 0.55)
    overlap = len(set(qt) & set(nt)) / len(set(qt))
    s = max(s, 0.5 * overlap + 0.3 * (len(set(qt) & set(nt)) / len(set(nt))))
    # typo tolerance on whole words ("alewive", "kenmor")
    fuzzy = sum(1 for w in qt if difflib.get_close_matches(w, nt, n=1, cutoff=0.8)) / len(qt)
    s = max(s, 0.75 * fuzzy if len(nt) <= len(qt) + 1 else 0.6 * fuzzy)
    # the whole place name appears in the query, plus a word or two ("lowell train", "salem depot")
    if set(nt) <= set(qt) and len(qt) - len(nt) <= 2:
        s = max(s, 0.85)
    if one_street:  # 'State St' alone should not confidently pick 'State St @ Washington Mall'
        s = min(s, 0.7)
    return min(s, 0.99)


def matches_filter(routes: set[str], filt: list[str] | None, place_is_bus: bool) -> bool:
    if not filt:
        return True
    if filt == ["BUS"]:
        return place_is_bus
    return any(r == f or (f.endswith("-") and r.startswith(f)) for f in filt for r in routes)


def strip_square(t: str) -> str:
    """MBTA names many stations without 'Square' (Harvard, Davis, Central), riders add it."""
    return " ".join(w for w in t.split() if w != "square")


def score_place(qn: str, name_n: str, station: bool) -> float:
    s = score(qn, name_n)
    if station and "square" in qn.split():  # only when the rider typed 'square'
        a, b = strip_square(qn), strip_square(name_n)
        if a and b:
            s = max(s, score(a, b))
        s = min(1.0, s + 0.05)
    return s
