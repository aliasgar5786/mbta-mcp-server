"""Read-only queries over the SQLite GTFS index."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import resolve as R

TZ = ZoneInfo("America/New_York")
CONFIDENT = 0.75  # set before the blind eval was run; below this the tool asks the rider to confirm
ROUTE_TYPES = {0: "light rail", 1: "subway", 2: "commuter rail", 3: "bus", 4: "ferry"}


class Store:
    def __init__(self, db_path: Path | str):
        self.db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.feed = {r["key"]: r["value"] for r in self.db.execute("SELECT * FROM feed")}
        self.routes = {r["route_id"]: dict(r) for r in self.db.execute("SELECT * FROM routes")}
        self.place_routes: dict[str, set[str]] = {}
        for r in self.db.execute("SELECT place, route_id FROM stop_routes"):
            self.place_routes.setdefault(r["place"], set()).add(r["route_id"])
        self.places = []  # stations and standalone stops that have service
        for r in self.db.execute("SELECT * FROM stops WHERE location_type=1 OR (location_type=0 AND parent='')"):
            if r["stop_id"] in self.place_routes:
                routes = self.place_routes[r["stop_id"]]
                is_bus = all(self.routes.get(x, {}).get("route_type") == 3 for x in routes)
                self.places.append(dict(r, n=R.norm(r["name"]), station=r["location_type"] == 1, is_bus=is_bus))
        self.by_id = {p["stop_id"]: p for p in self.places}
        self.line_hints = dict(R.LINE_HINTS)
        for rid, r in self.routes.items():  # 'fairmount line', 'framingham/worcester line', 'haverhill'
            if r["route_type"] in (2, 4) and r["long_name"]:
                ln = r["long_name"].lower()
                self.line_hints.setdefault(ln, [rid])
                self.line_hints.setdefault(ln.replace(" line", ""), [rid])
        self.aliases = {R.norm(k): v for k, v in R.ALIASES.items()}

    # ---------- stops ----------
    def find_stop(self, query: str, limit: int = 5) -> dict:
        if query in self.by_id:
            return {"query": query, "ambiguous": False, "confident": True,
                    "candidates": [self._place_out(self.by_id[query], 1.0)]}
        rest, filt, hint = R.split_hint(query, self.line_hints)
        rest = self.aliases.get(R.norm(rest), rest)
        qn = R.norm(rest)
        is_xing = len(R.streets(R.norm_keep_at(rest))) >= 2
        scored = []
        for p in self.places:
            if not R.matches_filter(self.place_routes[p["stop_id"]], filt, p["is_bus"]):
                continue
            s = R.score_place(qn, p["n"], p["station"])
            if p["station"] and is_xing:
                s = min(s, 0.8)  # 'Mass Ave & Beacon' is a corner, not the Massachusetts Avenue station
            if not p["station"] and ("@" in p["name"] or " opp " in p["name"]):
                s = min(s, 0.7)  # one street of a corner is not enough ('State St' alone)
            if not p["station"]:
                xs = R.intersection_score(rest, p["name"])
                if xs is not None:
                    s = max(s, 0.6 + 0.35 * xs)
            if s <= 0.3:
                continue
            scored.append((s, p))
        scored.sort(key=lambda x: (-x[0], not x[1]["station"], x[1]["name"]))
        cands = [self._place_out(p, s) for s, p in scored[:limit]]
        top = scored[0][1] if scored else None
        rivals = [x for x in scored[1:] if not same_place(top, x[1])]
        ambiguous = bool(rivals) and scored[0][0] - rivals[0][0] < 0.05 and scored[0][0] < 1.0
        confident = bool(scored) and not ambiguous and scored[0][0] >= CONFIDENT
        out = {"query": query, "line_hint": hint, "ambiguous": ambiguous or not scored, "confident": confident,
               "candidates": cands}
        if not scored:
            out["note"] = "No stop matched. Ask the rider for a nearby street or the line."
        elif ambiguous:
            out["note"] = "Two or more stops match about equally. Confirm with the rider before answering."
        elif not confident:
            out["note"] = "Weak match. Confirm the stop with the rider before answering."
        return out

    def _place_out(self, p: dict, s: float) -> dict:
        routes = sorted(self.place_routes.get(p["stop_id"], ()), key=lambda r: self.routes[r]["sort_order"])
        return {"stop_id": p["stop_id"], "name": p["name"], "kind": "station" if p["station"] else "stop",
                "municipality": p["municipality"], "routes": [self.route_label(r) for r in routes][:12],
                "wheelchair_accessible": p["wheelchair"] == 1, "match_score": round(s, 2)}

    def platforms(self, place_id: str) -> list[str]:
        rows = self.db.execute("SELECT stop_id FROM stops WHERE parent=? AND location_type=0", (place_id,)).fetchall()
        return [r[0] for r in rows] or [place_id]

    def stop_name(self, stop_id: str) -> str:
        r = self.db.execute("SELECT name, platform FROM stops WHERE stop_id=?", (stop_id,)).fetchone()
        return r["name"] if r else stop_id

    # ---------- routes ----------
    def route_label(self, rid: str) -> str:
        r = self.routes[rid]
        if r["route_type"] in (0, 1):  # "Red Line", "Green Line C", "Mattapan Trolley"
            return r["long_name"] or rid
        return r["short_name"] or r["long_name"] or rid

    def resolve_route(self, text: str) -> list[str]:
        t = text.strip().lower().replace(" line", "").replace("route ", "").replace("bus ", "")
        if text in self.routes:
            return [text]
        exact = [rid for rid, r in self.routes.items()
                 if t in (rid.lower(), (r["short_name"] or "").lower(), (r["long_name"] or "").lower(),
                          (r["long_name"] or "").lower().replace(" line", ""))]
        if exact:
            return exact
        if t in ("green",):
            return [r for r in self.routes if r.startswith("Green-")]
        tn = R.norm(t)
        best = sorted(((R.score(tn, R.norm(r["long_name"] or "")), rid) for rid, r in self.routes.items()), reverse=True)
        return [best[0][1]] if best and best[0][0] >= 0.75 else []

    def active_services(self, d: date) -> set[str]:
        ds, dow = d.strftime("%Y%m%d"), d.weekday()
        act = {r["service_id"] for r in self.db.execute(
            "SELECT service_id, days FROM calendar WHERE start_date<=? AND end_date>=?", (ds, ds)) if r["days"][dow] == "1"}
        for r in self.db.execute("SELECT service_id, exception_type FROM calendar_dates WHERE date=?", (ds,)):
            (act.add if r["exception_type"] == 1 else act.discard)(r["service_id"])
        return act

    def route_info(self, route: str, on: date | None = None) -> dict:
        ids = self.resolve_route(route)
        if not ids:
            return {"error": f"No route matches '{route}'. Try an id like 'Red', '1', 'CR-Fitchburg' or 'Green-D'."}
        on = on or datetime.now(TZ).date()
        svc = self.active_services(on)
        out = []
        for rid in ids:
            r = self.routes[rid]
            dirs = {d["direction_id"]: d for d in map(dict, self.db.execute(
                "SELECT * FROM directions WHERE route_id=?", (rid,)))}
            info = {"route_id": rid, "name": self.route_label(rid), "long_name": r["long_name"],
                    "mode": ROUTE_TYPES.get(r["route_type"], str(r["route_type"])), "service_date": on.isoformat(),
                    "directions": []}
            for did in (0, 1):
                trips = [t for t in self.db.execute(
                    "SELECT trip_id, service_id, headsign FROM trips WHERE route_id=? AND direction_id=?", (rid, did))
                    if t["service_id"] in svc]
                d = dirs.get(did, {})
                entry = {"direction_id": did, "direction": d.get("direction"), "destination": d.get("destination"),
                         "trips_scheduled": len(trips)}
                if trips:
                    ids_ = [t["trip_id"] for t in trips]
                    q = f"SELECT trip_id, MIN(dep) first, COUNT(*) n FROM stop_times WHERE trip_id IN ({','.join('?' * len(ids_))}) GROUP BY trip_id"
                    rows = self.db.execute(q, ids_).fetchall()
                    entry["first_departure"] = hhmm(min(r["first"] for r in rows))
                    entry["last_departure"] = hhmm(max(r["first"] for r in rows))
                    longest = max(rows, key=lambda r: r["n"])["trip_id"]
                    entry["stops"] = [self.stop_name(s["stop_id"]) for s in self.db.execute(
                        "SELECT stop_id FROM stop_times WHERE trip_id=? ORDER BY seq", (longest,))]
                info["directions"].append(entry)
            out.append(info)
        return {"routes": out, "schedule_version": self.feed.get("version")}

    # ---------- schedules ----------
    def scheduled_departures(self, stop_ids: list[str], at: datetime, window_min: int = 120,
                             route_ids: list[str] | None = None, direction: int | None = None) -> list[dict]:
        """Scheduled departures in [at, at+window). Includes after-midnight trips of yesterday's service day."""
        res = []
        for back in (0, 1):
            sd = at.date() - timedelta(days=back)
            base = datetime(sd.year, sd.month, sd.day, tzinfo=TZ)
            lo = int((at - base).total_seconds())
            hi = lo + window_min * 60
            svc = self.active_services(sd)
            q = (f"SELECT st.trip_id, st.stop_id, st.dep, st.seq, t.route_id, t.headsign, t.direction_id, t.service_id "
                 f"FROM stop_times st JOIN trips t USING(trip_id) WHERE st.stop_id IN ({','.join('?' * len(stop_ids))}) "
                 f"AND st.dep>=? AND st.dep<? AND st.pickup!=1")
            for r in self.db.execute(q, (*stop_ids, lo, hi)):
                if r["service_id"] not in svc:
                    continue
                if route_ids and r["route_id"] not in route_ids:
                    continue
                if direction is not None and r["direction_id"] != direction:
                    continue
                # skip the last stop of a trip: nobody departs from there
                last = self.db.execute("SELECT MAX(seq) FROM stop_times WHERE trip_id=?", (r["trip_id"],)).fetchone()[0]
                if r["seq"] == last:
                    continue
                res.append({"trip_id": r["trip_id"], "stop_id": r["stop_id"], "route_id": r["route_id"],
                            "headsign": r["headsign"], "direction_id": r["direction_id"],
                            "scheduled": base + timedelta(seconds=r["dep"]), "service_date": sd.isoformat()})
        res.sort(key=lambda x: x["scheduled"])
        return res

    def trip_stops(self, trip_id: str) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT stop_id, seq, arr, dep FROM stop_times WHERE trip_id=? ORDER BY seq", (trip_id,))]

    def trip(self, trip_id: str) -> dict | None:
        r = self.db.execute("SELECT * FROM trips WHERE trip_id=?", (trip_id,)).fetchone()
        return dict(r) if r else None


def hhmm(s: int) -> str:
    h, m = divmod(s // 60, 60)
    return f"{h:02d}:{m:02d}" + (" (next day)" if h >= 24 else "")


def same_place(a: dict, b: dict) -> bool:
    """Both sides of the same intersection: identical names, or 'A @ B' and 'B @ A'."""
    if a.get("municipality") != b.get("municipality") or _meters(a, b) > 400:
        return False  # 'Main St @ Pleasant St' exists in five towns: those are different places
    if a["n"] == b["n"]:
        return True
    sa, sb = R.streets(R.norm_keep_at(a["name"])), R.streets(R.norm_keep_at(b["name"]))
    if len(sa) != 2 or len(sb) != 2:
        return False
    import difflib
    r = lambda x, y: difflib.SequenceMatcher(None, x, y).ratio()  # noqa: E731  ('Cummins' vs 'Cummings')
    return max(min(r(sa[0], sb[0]), r(sa[1], sb[1])), min(r(sa[0], sb[1]), r(sa[1], sb[0]))) >= 0.85


def _meters(a: dict, b: dict) -> float:
    import math
    dy = (a["lat"] - b["lat"]) * 111_000
    dx = (a["lon"] - b["lon"]) * 111_000 * math.cos(math.radians(a["lat"]))
    return math.hypot(dx, dy)
