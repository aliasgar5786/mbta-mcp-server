"""Download the official MBTA GTFS feed and build a compact SQLite index.

The feed is about 37 MB zipped and 270 MB unzipped (stop_times.txt is most of it).
The index keeps only what the tools need and is built once, then reused.
"""
from __future__ import annotations

import csv
import io
import os
import sqlite3
import urllib.request
import zipfile
from pathlib import Path

GTFS_URL = os.environ.get("MBTA_GTFS_URL", "https://mbta-gtfs-s3.s3.amazonaws.com/MBTA_GTFS.zip")
DEFAULT_HOME = Path(os.environ.get("MBTA_MCP_HOME", Path.home() / ".cache" / "mbta-mcp"))

SCHEMA = """
CREATE TABLE feed(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE stops(stop_id TEXT PRIMARY KEY, name TEXT, desc TEXT, platform TEXT, lat REAL, lon REAL,
  location_type INTEGER, parent TEXT, municipality TEXT, vehicle_type TEXT, wheelchair INTEGER);
CREATE TABLE routes(route_id TEXT PRIMARY KEY, short_name TEXT, long_name TEXT, route_type INTEGER,
  route_desc TEXT, color TEXT, sort_order INTEGER, line_id TEXT);
CREATE TABLE directions(route_id TEXT, direction_id INTEGER, direction TEXT, destination TEXT);
CREATE TABLE trips(trip_id TEXT PRIMARY KEY, route_id TEXT, service_id TEXT, headsign TEXT,
  short_name TEXT, direction_id INTEGER);
CREATE TABLE stop_times(trip_id TEXT, stop_id TEXT, seq INTEGER, arr INTEGER, dep INTEGER, pickup INTEGER);
CREATE TABLE calendar(service_id TEXT PRIMARY KEY, days TEXT, start_date TEXT, end_date TEXT);
CREATE TABLE calendar_dates(service_id TEXT, date TEXT, exception_type INTEGER);
"""
INDEXES = """
CREATE INDEX st_stop ON stop_times(stop_id, dep);
CREATE INDEX st_trip ON stop_times(trip_id, seq);
CREATE INDEX trips_route ON trips(route_id);
CREATE INDEX stops_parent ON stops(parent);
CREATE INDEX cd_date ON calendar_dates(date);
"""


def secs(hms: str) -> int | None:
    """GTFS time ('25:10:00' is allowed: past midnight on the same service day) to seconds."""
    if not hms:
        return None
    h, m, s = hms.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def download(dest: Path, url: str = GTFS_URL) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, dest)
    return dest


def _rows(z: zipfile.ZipFile, name: str):
    with z.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))


def build_index(zip_path: Path, db_path: Path, routes: set[str] | None = None) -> Path:
    """Build the SQLite index. `routes` limits trips/stop_times to some routes (used for test fixtures)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    z = zipfile.ZipFile(zip_path)
    for r in _rows(z, "feed_info.txt"):
        con.executemany("INSERT INTO feed VALUES(?,?)", [("version", r["feed_version"]), ("start", r["feed_start_date"]),
                                                          ("end", r["feed_end_date"])])
    con.executemany("INSERT INTO routes VALUES(?,?,?,?,?,?,?,?)", (
        (r["route_id"], r["route_short_name"], r["route_long_name"], int(r["route_type"]), r["route_desc"],
         r["route_color"], int(r["route_sort_order"] or 0), r["line_id"])
        for r in _rows(z, "routes.txt") if routes is None or r["route_id"] in routes))
    if "directions.txt" in z.namelist():
        con.executemany("INSERT INTO directions VALUES(?,?,?,?)", (
            (r["route_id"], int(r["direction_id"]), r["direction"], r["direction_destination"])
            for r in _rows(z, "directions.txt") if routes is None or r["route_id"] in routes))
    keep_trips: set[str] = set()
    trips = []
    for r in _rows(z, "trips.txt"):
        if routes is None or r["route_id"] in routes:
            keep_trips.add(r["trip_id"])
            trips.append((r["trip_id"], r["route_id"], r["service_id"], r["trip_headsign"], r["trip_short_name"],
                          int(r["direction_id"] or 0)))
    con.executemany("INSERT INTO trips VALUES(?,?,?,?,?,?)", trips)
    used_stops: set[str] = set()

    def st():
        for r in _rows(z, "stop_times.txt"):
            if r["trip_id"] in keep_trips:
                used_stops.add(r["stop_id"])
                yield (r["trip_id"], r["stop_id"], int(r["stop_sequence"]), secs(r["arrival_time"]),
                       secs(r["departure_time"]), int(r["pickup_type"] or 0))
    con.executemany("INSERT INTO stop_times VALUES(?,?,?,?,?,?)", st())
    stops = list(_rows(z, "stops.txt"))
    if routes is not None:  # keep used platforms plus their parent stations
        parents = {s["parent_station"] for s in stops if s["stop_id"] in used_stops and s["parent_station"]}
        stops = [s for s in stops if s["stop_id"] in used_stops or s["stop_id"] in parents]
    con.executemany("INSERT INTO stops VALUES(?,?,?,?,?,?,?,?,?,?,?)", (
        (s["stop_id"], s["stop_name"], s["stop_desc"], s["platform_name"], float(s["stop_lat"] or 0),
         float(s["stop_lon"] or 0), int(s["location_type"] or 0), s["parent_station"], s["municipality"],
         s["vehicle_type"], int(s["wheelchair_boarding"] or 0)) for s in stops if s["location_type"] in ("0", "1", "")))
    con.executemany("INSERT INTO calendar VALUES(?,?,?,?)", (
        (r["service_id"], "".join(r[d] for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
                                                 "sunday")), r["start_date"], r["end_date"])
        for r in _rows(z, "calendar.txt")))
    con.executemany("INSERT INTO calendar_dates VALUES(?,?,?)", (
        (r["service_id"], r["date"], int(r["exception_type"])) for r in _rows(z, "calendar_dates.txt")))
    # which routes serve each station (or standalone stop): powers mode hints and route filters
    con.execute("""CREATE TABLE stop_routes AS SELECT DISTINCT COALESCE(NULLIF(s.parent,''), s.stop_id) AS place,
                   t.route_id FROM stop_times st JOIN trips t USING(trip_id) JOIN stops s ON s.stop_id=st.stop_id""")
    con.execute("CREATE INDEX sr_place ON stop_routes(place)")
    con.executescript(INDEXES)
    con.commit()
    con.execute("VACUUM")
    con.close()
    tmp.replace(db_path)
    return db_path


def ensure_index(home: Path = DEFAULT_HOME) -> Path:
    db = home / "mbta_gtfs.sqlite"
    if not db.exists():
        z = home / "MBTA_GTFS.zip"
        if not z.exists():
            download(z)
        build_index(z, db)
    return db
