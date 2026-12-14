# Stop resolution eval

## Results in plain English

- **Headline:** 109/120 right, 10 asked, 1 confidently wrong on a fresh blind set.
- **What it means:** wrong-stop answers are rare; unsure cases come back as a question.
- **Baseline:** closest name 75 right / 36 wrong; substring 25 right / 20 wrong.
- **Caveat:** `dev_stops.jsonl` was used to tune v1; only `blind_stops.jsonl` is a clean test.

Files: `dev_stops.jsonl` and `blind_stops.jsonl` (each written by a separate agent from the raw GTFS, without
seeing the code), `baselines.py`, `run_stops.py`, per-query outputs in `resolver_rows_*.jsonl`, totals in
`results_*.json`, frozen printouts `v0_first_run.txt`, `v1_dev_after_fixes.txt`, `blind_v1.txt`.
