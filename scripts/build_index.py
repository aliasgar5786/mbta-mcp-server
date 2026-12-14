"""Download the official MBTA GTFS feed and build the SQLite index (about 20 seconds, 350 MB on disk)."""
from mbta_mcp.gtfs import ensure_index

print(ensure_index())
