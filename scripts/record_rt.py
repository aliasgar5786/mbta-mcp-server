"""Save the two live MBTA realtime feeds to a timestamped folder, for offline demos and regression tests.

  python scripts/record_rt.py recordings/       then   MBTA_RT_DIR=recordings/<stamp> mbta-mcp-server
"""
import sys
import time
import urllib.request
from pathlib import Path

from mbta_mcp.realtime import FEEDS, RT_BASE

out = Path(sys.argv[1] if len(sys.argv) > 1 else "recordings") / time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
out.mkdir(parents=True)
for name in FEEDS.values():
    urllib.request.urlretrieve(RT_BASE + name, out / name)
print(out)
