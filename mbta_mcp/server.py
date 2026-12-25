"""MCP server (stdio). Read-only: nothing here changes anything at the MBTA or anywhere else.

  mbta-mcp-server                     live (downloads the schedule index once, about 20 s)
  MBTA_RT_DIR=tests/fixtures/rt mbta-mcp-server   replay recorded realtime files
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

from pydantic import Field

from mcp.server.mcpserver import MCPServer

from . import tools as T
from .gtfs import ensure_index
from .realtime import Realtime
from .store import Store

mcp = MCPServer("mbta")
_store = Store(os.environ.get("MBTA_GTFS_DB") or ensure_index())
_rt = Realtime()


@mcp.tool()
def find_stop(
    query: Annotated[str, Field(description="What the rider typed, such as 'harvard sq' or 'Mass Ave & Beacon'.")],
    limit: Annotated[int, Field(description="Most candidates to return (default 5).")] = 5,
) -> dict:
    """Resolve what a rider typed ('porter', 'harvard sq', 'Mass Ave & Beacon', 'back bay commuter rail') to MBTA
    stops. Returns ranked candidates with ids, routes and accessibility. If 'ambiguous' is true, ask the rider."""
    return T.find_stop(_store, query, limit)


@mcp.tool()
def route_info(
    route: Annotated[str, Field(description="MBTA route id, such as 'Red', '1', 'CR-Fitchburg' or 'Green-D'.")],
    date: Annotated[str | None, Field(description="Service date as YYYY-MM-DD. Leave empty for today.")] = None,
) -> dict:
    """Route facts for a service date (YYYY-MM-DD, default today): mode, directions and destinations,
    first and last departures, number of scheduled trips, ordered stop list. Route: 'Red', '1', 'CR-Fitchburg', 'Green-D'."""
    return T.route_info(_store, route, date)


@mcp.tool()
def next_departures(
    stop: Annotated[str, Field(description="Stop id from find_stop, such as 'place-harsq', or a stop name.")],
    route: Annotated[str | None, Field(description="Only this route, such as 'Red' or '1'. Leave empty for all routes.")] = None,
    direction_id: Annotated[int | None, Field(description="0 or 1, as listed by route_info. Leave empty for both directions.")] = None,
    limit: Annotated[int, Field(description="Most departures to return (default 5).")] = 5,
    at: Annotated[str | None, Field(description="ISO time such as '2026-12-25T08:00' for a schedule question. Leave empty for now.")] = None,
) -> dict:
    """Next departures from a stop. Uses live predictions when the feed is fresh, else the schedule, and labels
    each row's source. 'at' (ISO time) answers a schedule question for another time. Read 'warnings' to the rider."""
    return T.next_departures(_store, _rt, stop, route, direction_id, limit, at)


@mcp.tool()
def vehicles_on_route(
    route: Annotated[str, Field(description="MBTA route id, such as 'Red', '1' or 'Green-D'.")],
) -> dict:
    """Vehicles currently reporting on a route: label, position, current stop, status, seconds since update."""
    return T.vehicles_on_route(_store, _rt, route)


@mcp.tool()
def trip_status(
    trip_id: Annotated[str, Field(description="Trip id from next_departures or vehicles_on_route, such as '79360569'.")],
) -> dict:
    """One trip's stops with scheduled and predicted times."""
    return T.trip_status(_store, _rt, trip_id)


@mcp.tool()
def feed_status() -> dict:
    """Which schedule version is loaded and how old the live feeds are. Call when data looks wrong."""
    return T.feed_status(_store, _rt)


def main():
    mcp.run()


if __name__ == "__main__":
    main()
