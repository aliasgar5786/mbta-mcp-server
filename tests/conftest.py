import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest

from mbta_mcp.gtfs import build_index
from mbta_mcp.realtime import Realtime
from mbta_mcp.store import Store

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def store(tmp_path_factory):
    db = tmp_path_factory.mktemp("gtfs") / "subset.sqlite"
    build_index(FIX / "mbta_gtfs_subset.zip", db)
    return Store(db)


@pytest.fixture()
def rt():
    return Realtime(FIX / "rt")
