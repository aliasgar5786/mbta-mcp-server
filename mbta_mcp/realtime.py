"""Official MBTA GTFS-realtime feeds (the "enhanced" JSON versions, no API key needed).

Every response carries the feed timestamp so the assistant can say how fresh the data is and
refuse to present stale predictions as live.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path

RT_BASE = os.environ.get("MBTA_RT_BASE", "https://mbta-gtfs-s3.s3.amazonaws.com/rtr/")
FEEDS = {"vehicles": "VehiclePositions_enhanced.json", "trip_updates": "TripUpdates_enhanced.json"}
STALE_AFTER_S = 120


class Realtime:
    """Loads feeds from the MBTA bucket, or from a folder of recorded files (tests, offline demos).

    `clock` returns the current unix time; recorded mode defaults to the feed's own timestamp so
    replayed snapshots are judged fresh relative to when they were captured.
    """

    def __init__(self, folder: str | Path | None = None, ttl: float = 15, clock=None):
        self.folder = Path(folder) if folder else (Path(os.environ["MBTA_RT_DIR"]) if os.environ.get("MBTA_RT_DIR") else None)
        self.ttl, self._cache = ttl, {}
        self.clock = clock

    def now(self, feed_ts: int | None = None) -> float:
        if self.clock:
            return self.clock()
        if self.folder and feed_ts:
            return feed_ts
        return time.time()

    def _load(self, kind: str) -> dict:
        hit = self._cache.get(kind)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        try:
            if self.folder:
                data = json.loads((self.folder / FEEDS[kind]).read_text())
            else:
                with urllib.request.urlopen(RT_BASE + FEEDS[kind], timeout=10) as r:
                    data = json.load(r)
        except Exception as e:  # network down, feed missing: say so, never invent
            data = {"header": {}, "entity": [], "error": f"{type(e).__name__}: {e}"}
        self._cache[kind] = (time.monotonic(), data)
        return data

    def freshness(self, data: dict) -> dict:
        ts = data.get("header", {}).get("timestamp")
        if not ts:
            return {"available": False, "reason": data.get("error", "feed empty")}
        age = int(self.now(ts) - ts)
        return {"available": True, "feed_time_unix": ts, "age_seconds": age, "stale": age > STALE_AFTER_S}

    def vehicles(self) -> tuple[list[dict], dict]:
        d = self._load("vehicles")
        out = []
        for e in d.get("entity", []):
            v = e.get("vehicle") or {}
            trip, pos = v.get("trip") or {}, v.get("position") or {}
            out.append({"vehicle_label": (v.get("vehicle") or {}).get("label"), "route_id": trip.get("route_id"),
                        "trip_id": trip.get("trip_id"), "direction_id": trip.get("direction_id"),
                        "stop_id": v.get("stop_id"), "status": v.get("current_status"),
                        "lat": pos.get("latitude"), "lon": pos.get("longitude"), "updated_unix": v.get("timestamp"),
                        "occupancy": v.get("occupancy_status")})
        return out, self.freshness(d)

    def predictions(self) -> tuple[dict, dict]:
        """{(trip_id, stop_id): {"time": unix, "status": ..., "skipped": bool}} plus freshness."""
        d = self._load("trip_updates")
        out = {}
        for e in d.get("entity", []):
            tu = e.get("trip_update") or {}
            trip = tu.get("trip") or {}
            for u in tu.get("stop_time_update", []):
                t = (u.get("departure") or {}).get("time") or (u.get("arrival") or {}).get("time")
                out[(trip.get("trip_id"), u.get("stop_id"))] = {
                    "time": t, "status": u.get("boarding_status"), "route_id": trip.get("route_id"),
                    "skipped": u.get("schedule_relationship") == "SKIPPED",
                    "trip_cancelled": trip.get("schedule_relationship") == "CANCELED",
                    "added_trip": trip.get("schedule_relationship") == "ADDED",
                    "direction_id": trip.get("direction_id")}
        return out, self.freshness(d)
