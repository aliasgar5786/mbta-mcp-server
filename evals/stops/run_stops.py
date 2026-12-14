"""Blind stop-resolution eval: 120 queries written by a separate agent from the raw GTFS, never tuned on.

Outcomes per query:
  right       confident answer in the accept list (or, for AMBIGUOUS/NONE gold, the tool declined to pick)
  asked       the tool asked the rider to confirm when a single right answer existed (safe, but slower)
  wrong       a confident answer that is not acceptable (the dangerous case)
Baselines always answer when they find anything, so they never "ask".
"""
from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
from mbta_mcp.store import Store  # noqa: E402
from baselines import fuzzy_best, substring_first  # noqa: E402


def grade(gold: str, accept: list[str], answer: str | None) -> str:
    if gold in ("AMBIGUOUS", "NONE"):
        return "right" if answer is None else "wrong"
    if answer is None:
        return "asked"
    return "right" if answer in accept or answer == gold else "wrong"


def main(db: str, set_name: str = "blind_stops.jsonl"):
    store = Store(db)
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    stops = [dict(r) for r in con.execute("SELECT stop_id, name, parent FROM stops ORDER BY rowid")]
    items = [json.loads(l) for l in open(HERE / set_name)]
    systems = {
        "substring (first hit)": lambda q: substring_first(stops, q),
        "fuzzy (closest name)": lambda q: fuzzy_best(stops, q),
        "resolver (this repo)": lambda q: (lambda r: r["candidates"][0]["stop_id"] if r["confident"] else None)(
            store.find_stop(q)),
    }
    table, per_cat, rows = {}, defaultdict(dict), []
    for name, fn in systems.items():
        c = Counter()
        for it in items:
            ans = fn(it["query"])
            g = grade(it["gold"], it["accept"], ans)
            c[g] += 1
            per_cat[it["category"]].setdefault(name, Counter())[g] += 1
            if name.startswith("resolver"):
                rows.append({**it, "answer": ans, "outcome": g})
        table[name] = c
    n = len(items)
    out = {"n": n, "overall": {k: dict(v) for k, v in table.items()},
           "by_category": {cat: {k: dict(v) for k, v in d.items()} for cat, d in per_cat.items()}}
    tag = Path(set_name).stem
    (HERE / f"results_{tag}.json").write_text(json.dumps(out, indent=1))
    (HERE / f"resolver_rows_{tag}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    for k, v in table.items():
        print(f"{k:24s} right {v['right']:3d}/{n}  asked {v['asked']:3d}  wrong {v['wrong']:3d}")
    for cat, d in sorted(per_cat.items()):
        print(f"  {cat:18s}", "  ".join(f"{k.split()[0]} {v['right']}/{sum(v.values())} w{v['wrong']}" for k, v in d.items()))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(Path.home() / ".cache/mbta-mcp/mbta_gtfs.sqlite"),
         sys.argv[2] if len(sys.argv) > 2 else "blind_stops.jsonl")
