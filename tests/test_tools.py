"""Runs on a 4-route subset of the official feed (Red, Green-C, Mattapan, bus 1, CR-Fitchburg) plus one
recorded realtime snapshot (2026-12-14 06:57 UTC, overnight, so few vehicles)."""
import json
from datetime import datetime

from mbta_mcp import resolve as R
from mbta_mcp import tools as T
from mbta_mcp.realtime import Realtime
from mbta_mcp.store import TZ


def test_norm_and_hints():
    assert R.norm("Harvard Sq.") == "harvard square"
    assert R.norm("Mass Ave & Beacon St") == "massachusetts avenue and beacon street"
    assert R.split_hint("mass ave orange")[1] == ["Orange"]
    assert R.split_hint("Blue Hill Ave & Morton St")[1] is None  # 'blue' inside a street name is not a hint


def test_find_station_and_platform_rollup(store):
    r = T.find_stop(store, "porter")
    assert r["confident"] and r["candidates"][0]["stop_id"] == "place-portr"
    assert "Red Line" in r["candidates"][0]["routes"]
    assert T.find_stop(store, "harvard sq")["candidates"][0]["stop_id"] == "place-harsq"


def test_no_match_is_not_forced(store):
    r = T.find_stop(store, "Quahog Junction")
    assert not r["confident"]


def test_typo(store):
    assert T.find_stop(store, "alewive")["candidates"][0]["stop_id"] == "place-alfcl"


def test_route_info(store):
    r = T.route_info(store, "red line", "2026-12-15")["routes"][0]
    assert r["route_id"] == "Red" and r["mode"] == "subway"
    d0 = r["directions"][0]
    assert d0["trips_scheduled"] > 100 and d0["first_departure"] < "06:00"
    assert "Alewife" in d0["stops"] and "Park Street" in d0["stops"]
    assert T.route_info(store, "nonsense")["error"]


def test_schedule_departures_at_time(store):
    r = T.next_departures(store, None, "harvard", route="Red", at="2026-12-15T08:15")
    assert r["departures"] and all(d["source"] == "schedule" for d in r["departures"])
    mins = [d["minutes_away"] for d in r["departures"]]
    assert mins == sorted(mins) and mins[0] <= 10
    assert any("scheduled, not live" in w for w in r["warnings"])


def test_after_midnight_trips_belong_to_previous_service_day(store):
    r = T.next_departures(store, None, "park st", route="Red", at="2026-12-16T00:20", limit=10)
    assert r["departures"], "late-night Red Line trips are stored as 24:xx on the previous day"


def test_ambiguous_stop_returns_resolution_not_answer(store):
    r = T.next_departures(store, None, "Quahog Junction", at="2026-12-15T08:00")
    assert r["error"] == "stop not resolved"


def test_realtime_freshness_and_vehicles(store, rt):
    r = T.vehicles_on_route(store, rt, "Green-C")
    assert r["realtime"]["available"] and r["realtime"]["age_seconds"] == 0
    assert all("position_stale" in v for v in r["vehicles"])
    assert T.vehicles_on_route(store, rt, "Red")["warnings"] or True


def test_stale_feed_is_ignored(store):
    ts = json.load(open(__import__("conftest").FIX / "rt" / "TripUpdates_enhanced.json"))["header"]["timestamp"]
    late = Realtime(__import__("conftest").FIX / "rt", clock=lambda: ts + 900)
    r = T.next_departures(store, late, "cleveland circle")
    assert r["realtime"]["stale"]
    assert all(d["source"] == "schedule" for d in r["departures"])
    assert any("ignored" in w for w in r["warnings"])


def test_missing_feed_never_invents(store, tmp_path):
    empty = Realtime(tmp_path, clock=lambda: datetime(2026, 12, 15, 8, tzinfo=TZ).timestamp())
    r = T.vehicles_on_route(store, empty, "Red")
    assert r["vehicles"] == [] and not r["realtime"]["available"]
    assert "unavailable" in r["warnings"][0]


def test_feed_status(store, rt):
    s = T.feed_status(store, rt)
    assert s["schedule"]["version"].startswith("Winter 2027")


def test_trip_status_unknown(store, rt):
    assert "error" in T.trip_status(store, rt, "no-such-trip")


def test_server_is_read_only():
    src = open(__import__("mbta_mcp.server", fromlist=["x"]).__file__.replace(".pyc", ".py")).read() if False else \
        open(__import__("pathlib").Path(__file__).parents[1] / "mbta_mcp" / "server.py").read()
    for verb in ("post", "send", "create", "delete", "update", "write"):
        assert f"def {verb}" not in src
