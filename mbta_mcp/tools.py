"""The six read-only tools. Each returns plain JSON-able dicts with the data's source and age."""
from __future__ import annotations

from datetime import datetime, timedelta

from .realtime import Realtime
from .store import TZ, Store


def _when(at: str | None, rt: Realtime | None = None) -> datetime:
    if at:
        d = datetime.fromisoformat(at)
        return d if d.tzinfo else d.replace(tzinfo=TZ)
    if rt and rt.clock:
        return datetime.fromtimestamp(rt.clock(), TZ)
    return datetime.now(TZ)


def _place(store: Store, stop: str) -> tuple[dict | None, dict]:
    r = store.find_stop(stop, limit=3)
    if not r.get("confident"):
        return None, r
    return r["candidates"][0], r


def find_stop(store: Store, query: str, limit: int = 5) -> dict:
    return store.find_stop(query, limit)


def route_info(store: Store, route: str, date: str | None = None) -> dict:
    on = datetime.fromisoformat(date).date() if date else None
    return store.route_info(route, on)


def next_departures(store: Store, rt: Realtime, stop: str, route: str | None = None, direction_id: int | None = None,
                    limit: int = 5, at: str | None = None) -> dict:
    place, res = _place(store, stop)
    if not place:
        return {"error": "stop not resolved", "resolution": res}
    route_ids = store.resolve_route(route) if route else None
    if route and not route_ids:
        return {"error": f"No route matches '{route}'."}
    now = _when(at, rt)
    plats = store.platforms(place["stop_id"])
    sched = store.scheduled_departures(plats, now - timedelta(minutes=10), 130, route_ids, direction_id)
    preds, fresh = rt.predictions() if rt and not at else ({}, {"available": False, "reason": "time given: schedule only"})
    use_live = fresh.get("available") and not fresh.get("stale")
    rows = []
    for s in sched:
        p = preds.get((s["trip_id"], s["stop_id"])) if use_live else None
        if p and (p["skipped"] or p["trip_cancelled"]):
            rows.append({**_row(store, s, now), "source": "prediction", "note": "cancelled or skipping this stop"})
            continue
        if p and p["time"]:
            t = datetime.fromtimestamp(p["time"], TZ)
            if t < now - timedelta(minutes=1):
                continue
            rows.append({**_row(store, s, now), "predicted": t.strftime("%H:%M"),
                         "minutes_away": max(0, round((t - now).total_seconds() / 60)), "source": "prediction",
                         "status": p["status"]})
        elif s["scheduled"] >= now:
            rows.append({**_row(store, s, now), "source": "schedule"})
    rows.sort(key=lambda r: r["minutes_away"])
    warnings = []
    if not fresh.get("available"):
        warnings.append(f"No live predictions ({fresh.get('reason')}). Times are scheduled, not live.")
    elif fresh.get("stale"):
        warnings.append(f"Live feed is {fresh['age_seconds']}s old, so it is ignored. Times are scheduled, not live.")
    if res.get("candidates") and res["candidates"][0]["match_score"] < 0.9:
        warnings.append(f"Read '{stop}' as {place['name']}. Confirm if that is wrong.")
    return {"stop": place, "as_of": now.isoformat(timespec="seconds"), "realtime": fresh,
            "schedule_version": store.feed.get("version"), "departures": rows[:limit], "warnings": warnings}


def _row(store: Store, s: dict, now: datetime) -> dict:
    return {"route": store.route_label(s["route_id"]), "route_id": s["route_id"], "headsign": s["headsign"],
            "direction_id": s["direction_id"], "trip_id": s["trip_id"], "scheduled": s["scheduled"].strftime("%H:%M"),
            "minutes_away": max(0, round((s["scheduled"] - now).total_seconds() / 60))}


def vehicles_on_route(store: Store, rt: Realtime, route: str) -> dict:
    ids = store.resolve_route(route)
    if not ids:
        return {"error": f"No route matches '{route}'."}
    vs, fresh = rt.vehicles()
    feed_ts = fresh.get("feed_time_unix")
    out = []
    for v in vs:
        if v["route_id"] in ids:
            out.append({**v, "stop_name": store.stop_name(v["stop_id"]) if v["stop_id"] else None,
                        "seconds_since_update": (feed_ts - v["updated_unix"]) if feed_ts and v["updated_unix"] else None})
            age = out[-1]["seconds_since_update"]
            out[-1]["position_stale"] = bool(age and age > 300)
    warnings = []
    if not fresh.get("available"):
        warnings.append("Vehicle feed unavailable. Do not report vehicle positions.")
    elif fresh.get("stale"):
        warnings.append(f"Vehicle feed is {fresh['age_seconds']}s old. Positions may be out of date.")
    if fresh.get("available") and not out:
        warnings.append("No vehicles reporting on this route right now (outside service hours, or none in service).")
    return {"routes": [store.route_label(i) for i in ids], "realtime": fresh, "vehicles": out, "warnings": warnings}


def trip_status(store: Store, rt: Realtime, trip_id: str) -> dict:
    t = store.trip(trip_id)
    preds, fresh = rt.predictions()
    if not t:
        live = {k[1]: v for k, v in preds.items() if k[0] == trip_id}
        if live:
            return {"trip_id": trip_id, "note": "Not in the published schedule (an added trip).", "realtime": fresh,
                    "stops": [{"stop": store.stop_name(s), "predicted_unix": p["time"]} for s, p in live.items()]}
        return {"error": f"Trip {trip_id} is not in the schedule or the live feed."}
    stops = []
    for s in store.trip_stops(trip_id):
        p = preds.get((trip_id, s["stop_id"]))
        stops.append({"stop": store.stop_name(s["stop_id"]), "scheduled_seconds_after_midnight": s["dep"],
                      "predicted_unix": p["time"] if p else None})
    return {"trip_id": trip_id, "route": store.route_label(t["route_id"]), "headsign": t["headsign"],
            "realtime": fresh, "has_live_updates": any(s["predicted_unix"] for s in stops), "stops": stops}


def feed_status(store: Store, rt: Realtime) -> dict:
    _, fv = rt.vehicles()
    _, fp = rt.predictions()
    return {"schedule": {"version": store.feed.get("version"), "valid_from": store.feed.get("start"),
                         "valid_to": store.feed.get("end")}, "vehicles_feed": fv, "predictions_feed": fp}
