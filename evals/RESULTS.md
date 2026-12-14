## Results in plain English

- **Headline:** 109 of 120 fresh, blind stop names resolved to the right stop; 10 asked the rider to confirm; 1 was
  confidently wrong.
- **What it means:** the assistant will rarely send anyone to the wrong stop, and when unsure it asks.
- **Baseline:** closest-name matching: 75 right, 36 confidently wrong. Substring search: 25 right, 20 wrong.
- **Caveat:** rules were fixed on a first blind set (now `stops/dev_stops.jsonl`; v0 scored 75 / 42 asked / 3 wrong
  there). The headline is from a second set written by a different agent after the rules were frozen. 120 queries
  is small: the 95% interval for 109/120 is about 84% to 95%.

## Stop resolution, fresh blind set (120 queries, `stops/blind_stops.jsonl`)

Outcomes: **right** = confident answer in the accept list, or, for AMBIGUOUS / NONE gold, declining to pick.
**Asked** = no confident answer when one right answer existed (the tool hands candidates back). **Wrong** = a
confident answer that is not acceptable. Baselines answer whenever they find anything.

```
substring (first hit)    right  25/120  asked  75  wrong  20
fuzzy (closest name)     right  75/120  asked   9  wrong  36
resolver (this repo)     right 109/120  asked  10  wrong   1
  ambiguous          substring 10/10 w0  fuzzy 0/10 w10  resolver 10/10 w0
  bus_intersection   substring 0/25 w0  fuzzy 25/25 w0  resolver 22/25 w0
  commuter_rail      substring 1/10 w0  fuzzy 8/10 w0  resolver 5/10 w0
  ferry              substring 0/5 w0  fuzzy 3/5 w0  resolver 5/5 w0
  line_hint          substring 0/15 w0  fuzzy 4/15 w10  resolver 15/15 w0
  none               substring 10/10 w0  fuzzy 4/10 w6  resolver 10/10 w0
  station_casual     substring 4/30 w20  fuzzy 19/30 w7  resolver 28/30 w1
  typo               substring 0/15 w0  fuzzy 12/15 w3  resolver 14/15 w0
```

Confidently wrong rate: resolver 1/120 (95% CI 0.0% to 4.6%); closest name 36/120 (22.5% to 38.7%).

The single miss: "BU central" -> Central (Cambridge); gold Boston University Central.
Asked (10): 5 commuter rail stations typed with a town or "train station"; 3 bus corners with a town name;
"chinatwon"; "college ave".

## Dev set history (`stops/dev_stops.jsonl`, first blind set, then used for fixes)

```
substring (first hit)    right  25/120  asked  77  wrong  18
fuzzy (closest name)     right  68/120  asked   6  wrong  46
resolver v0              right  75/120  asked  42  wrong   3
  ambiguous          resolver 8/10 w2
  bus_intersection   resolver 3/25 w0
  commuter_rail      resolver 5/10 w0
  ferry              resolver 5/5 w0
  line_hint          resolver 9/15 w0
  none               resolver 10/10 w0
  station_casual     resolver 22/30 w1
  typo               resolver 13/15 w0

After v1 fixes (tuned on this set, so optimistic):
substring (first hit)    right  25/120  asked  77  wrong  18
fuzzy (closest name)     right  68/120  asked   6  wrong  46
resolver (this repo)     right 110/120  asked   9  wrong   1
```

v1 changes, all made after looking at v0 misses on the dev set:
1. Both sides of a street (same name, same town, within 400 m) count as one place, so they no longer tie.
2. "A & B" / "A at B" / "A / B" queries are split into two streets; both must match. Street types can be dropped.
3. A single street of a corner ("State St") can no longer confidently pick "State St @ Washington Mall".
4. Bare colour words count as a line hint only at the end ("mass ave orange", not "Blue Hill Ave").
5. Commuter rail and ferry line names become hints ("Fairmount line"); "B/C/D/E line" added.
6. "Square" is stripped only if the rider typed it (v0 matched "washington" to Washington Square).
7. A 27-entry nickname list (dtx, BC, the pru, dudley). Written after seeing misses; it is the part most likely to
   flatter the dev score, which is why the headline uses the second blind set.

## Tool behaviour (tests/)

14 pytest checks on a 5-route subset of the official feed and one recorded realtime snapshot: schedule answers at a
given time, after-midnight trips, stale feed ignored (900 s old), missing feed never invents vehicles, unknown trip,
no write verbs in the server.
