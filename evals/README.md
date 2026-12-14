# Evals

## Results in plain English

- **Headline:** 109 of 120 fresh, blind stop names resolved to the right stop; 10 asked the rider to confirm; 1 was
  confidently wrong.
- **What it means:** the assistant will rarely send anyone to the wrong stop, and when unsure it asks.
- **Baseline:** closest-name matching: 75 right, 36 confidently wrong. Substring search: 25 right, 20 wrong.
- **Caveat:** rules were fixed on a first blind set (now `stops/dev_stops.jsonl`; v0 scored 75 / 42 asked / 3 wrong
  there). The headline is from a second set written by a different agent after the rules were frozen. 120 queries
  is small: the 95% interval for 109/120 is about 84% to 95%.

Run: `python evals/stops/run_stops.py ~/.cache/mbta-mcp/mbta_gtfs.sqlite blind_stops.jsonl`
