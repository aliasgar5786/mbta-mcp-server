# MBTA MCP server

A read-only [Model Context Protocol](https://modelcontextprotocol.io) server that lets Claude (or any MCP client)
answer transit questions from the **official MBTA schedule and live feeds**: "when is the next Red Line train at
Park Street?", "where are the C branch trains right now?", "what time does the 1 bus start tomorrow?".

The hard part is not calling an API. It is knowing **which stop the person means** and **whether the data is fresh
enough to say out loud**. Riders type "harvard sq", "dtx", "Mass Ave & Beacon" or "Chestnut Hill D line"; the feed
has 10,000+ stops with names like "Massachusetts Ave @ Beacon St". So this server ships a stop resolver that was
tested blind, and every answer carries its data source and age.

## Results in plain English

- **Headline:** on 120 stop names written blind by a separate agent from the raw MBTA data, the resolver named the
  right stop **109 times**, asked the rider to confirm **10 times**, and was **confidently wrong once**.
- **What it means:** an assistant using it will almost never send someone to the wrong stop. When it is unsure (a
  corner that exists in five towns, a place outside the network, a town name it cannot place) it says so and asks.
- **Baseline:** a closest-name match (what most quick builds do) got 75 right but was **confidently wrong 36 times**.
  Plain substring search got 25 right and 20 wrong.
- **Caveat:** the resolver's rules were fixed using a first blind set (75 right, 42 asked, 3 wrong before the fixes),
  so that set became a dev set. The 109/120 comes from a second, fresh set written after the fixes were frozen.
  Ten "asked" answers are safe but slow; commuter rail stations typed with a town name are the weakest spot (5 of 10).

| 120 fresh blind queries | Right | Asked to confirm | Confidently wrong |
|---|---|---|---|
| Substring search (first hit) | 25 | 75 (no match) | 20 |
| Closest name (difflib) | 75 | 9 (no match) | 36 |
| **Resolver (this repo)** | **109** | **10** | **1** |

By query type (resolver): stations by casual name 28/30, typos 14/15, with a line hint 15/15, ferries 5/5,
bus corners 22/25, commuter rail 5/10, ambiguous names correctly declined 10/10, places outside the MBTA correctly
declined 10/10. Details: [evals/RESULTS.md](evals/RESULTS.md).

## Tools (all read-only)

| Tool | What it answers |
|---|---|
| `find_stop` | What the rider typed -> ranked stops, routes, accessibility, and `confident` / `ambiguous` flags |
| `next_departures` | Next departures from a stop, optionally by route and direction; live predictions if the feed is fresh, else the schedule, each row labelled |
| `route_info` | Mode, directions, destinations, first and last departure, number of trips, stop list for a date |
| `vehicles_on_route` | Vehicles reporting now: position, current stop, status, seconds since each one updated |
| `trip_status` | One trip's stops with scheduled and predicted times (added trips included) |
| `feed_status` | Which schedule version is loaded and how old the live feeds are |

Design choices that matter in a control room or a rider chat:

- **Never present stale data as live.** Each response has `realtime.age_seconds`. Predictions older than 120 s are
  ignored and the answer falls back to the schedule with a warning. Vehicles that have not reported in 5 minutes are
  marked `position_stale`.
- **Never guess a stop.** Below a confidence threshold (set before the blind test) `next_departures` returns the
  candidates instead of an answer, so the assistant asks.
- **Service-day logic done right.** GTFS times past midnight (`24:40:00`) belong to the previous service day;
  holidays and added or removed service come from `calendar_dates`.
- **Every parameter is described.** v0.1 had good tool descriptions but no parameter descriptions, so an agent saw only `stop: string`. A linter I wrote later (agent-tool-lint) flagged 11 undocumented parameters; v0.2 adds a description with an example format to each. Lint errors went from 11 to 0. I have not measured whether this changes which tool calls an agent makes.
- **No API key needed.** Data comes from the MBTA's public GTFS bucket and its "enhanced" GTFS-realtime JSON feeds.

## Quick start

```bash
pip install -e ".[dev]"
python scripts/build_index.py          # downloads the official MBTA GTFS (~37 MB) and indexes it (~20 s)
python -m pytest -q                    # 14 tests on a small bundled subset + a recorded realtime snapshot
mbta-mcp-server                        # stdio MCP server
```

Claude Desktop / Claude Code config:

```json
{ "mcpServers": { "mbta": { "command": "mbta-mcp-server" } } }
```

Offline replay: `python scripts/record_rt.py recordings/` saves the live feeds; run with
`MBTA_RT_DIR=recordings/<stamp>` to replay them.

## Data

- Schedule: official MBTA GTFS, `Winter 2027, 2026-12-11 version D` (valid 2026-12-04 to 2027-04-03), from
  `mbta-gtfs-s3.s3.amazonaws.com/MBTA_GTFS.zip`.
- Live: `VehiclePositions_enhanced.json` and `TripUpdates_enhanced.json` from the same public bucket.
- `tests/fixtures/` holds a 5-route subset of that feed and one realtime snapshot recorded 2026-12-14 06:57 UTC
  (overnight, so only a few vehicles).

Use of MBTA data follows the MBTA's developer terms (mbta.com/developers). This project is not affiliated with or
endorsed by the MBTA. I worked in MBTA bus operations; this was built independently, on public data only.

## What failed, and what I would do next

- **First version asked too often.** v0 asked on 42 of 120 dev queries, mostly bus corners: both sides of a street
  have the same name, so they "tied". v1 groups same-name stops within 400 m in the same town as one place, splits
  "A & B" into two streets that must both match, and lets riders drop "St"/"Ave". It also stopped treating "Blue"
  in "Blue Hill Ave" as the Blue Line.
- **The one confident miss:** "BU central" went to Central (Cambridge) instead of Boston University Central.
  An alias list helps only for nicknames someone thought of.
- **Commuter rail with a town** ("ballardvale andover", "montello brockton") asks instead of answering: extra town
  words drag the score under the threshold. Next: use `municipality` as a soft match.
- **Next:** an end-to-end eval of Claude choosing tools for 100 rider and dispatcher questions; headway and bunching
  analytics (`headways_on_route`) as v2; service alerts are covered by the sibling project
  [mbta-alertdesk](https://github.com/aliasgar5786/mbta-alertdesk).
