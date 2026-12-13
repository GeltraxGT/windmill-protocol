# Windmill Protocol

Energy-harvesting compute, borrowed as a protocol shape. Sails catch
variable wind power, millstones grind batch work (grain sacks -> flour)
only when the wind blows, reefing reduces sail in storms to keep turning
safely, calm means idle, and a flour store decouples grinding from demand.

**Live demo:** https://geltraxgt.github.io/windmill-protocol/
**Spec:** [SPEC.md](SPEC.md) (RFC-style, explicitly not an IETF RFC)
**Contract:** [CONTRACT.md](CONTRACT.md)

![Demo](docs/screenshots/demo.png)
![Sails turning, storm scenario](docs/screenshots/sails.gif)

## How it works

- **Power curve:** below cut-in wind 3, nothing. Quadratic rise to rated
  rate 3 work units/tick at wind 11, capped above.
- **Reefing:** above storm wind 16 a reefing mill caps at half rate and
  keeps turning; an unreefed mill shuts down, takes damage (repair cost
  25) and is down 10 ticks.
- **Grinding:** FIFO queue of sacks (4–12 units), one at a time, fractional
  progress. Completed flour enters a 240-unit store; grinding pauses while
  the store is full and the spilled wind is counted.
- **Demand:** 2.2 units/tick drawn from the store; unmet demand is a
  stockout tick with counted shortfall.
- **Policies:** `windmill` (harvest only, reefs), `windmill_no_reef`
  (ablation), `hybrid` (wind + paid grid top-up to rated rate), `grid`
  (constant rated rate, all energy paid at 1.0/unit; wind policies pay
  0.05/tick amortised mill cost plus repairs).

## Benchmark (real run, `bench/results.json`, 5 seeds x 600 ticks, means)

Completed / ~169 sacks, deadline miss rate, stockout ticks, cost per
completed sack:

| scenario | windmill | no-reef | hybrid | grid |
|---|---|---|---|---|
| steady wind | 126.8, miss 0.68, stockout 188, **0.24** | same | 168.6, miss 0, stockout 8, 3.57 | 168.6, miss 0, stockout 8, 8.01 |
| variable | 128.2, miss 0.63, stockout 153, **0.23** | same | 168.6, miss 0, stockout 8, 3.33 | 168.6, miss 0, stockout 8, 8.01 |
| calm spells | 101.8, miss 0.78, stockout 241, **0.30** | same | 168.6, miss 0, stockout 8, 4.41 | 168.6, miss 0, stockout 8, 8.01 |
| seasonal | 116.0, miss 0.96, stockout 187, **0.26** | same | 168.6, miss 0, stockout 8, 3.24 | 168.6, miss 0, stockout 8, 8.01 |
| stormy | **168.6, miss 0, stockout 8, 0.18** | 98.4, miss 0.83, stockout 260, 8.12 | 168.6, miss 0, stockout 8, 0.91 | 168.6, miss 0, stockout 8, 8.01 |

## Honest reading

- **The mill is undersized for the load in ordinary wind.** Mean demand is
  ~2.25 units/tick of grinding; at wind 9 the sails deliver ~1.7. So in
  steady, variable, calm-spell and seasonal weather the windmill completes
  only 60–76% of sacks, misses 63–96% of deadlines, and the flour store
  stockouts 153–241 of 600 ticks. Cheap per completed sack (0.23–0.30 vs
  grid 8.01) is not the same as fed: cost per *completed* unit flatters a
  policy that abandons the rest of the queue.
- **Stormy is the one regime where wind alone wins outright** — high mean
  wind saturates the mill, reefing (60 ticks) keeps it turning, everything
  completes at 0.18/sack. The no-reef ablation shows why reefing exists:
  29 damage events, 319 idle ticks, 98.4/169 done, and cost per completed
  sack (8.12) *worse than grid* once repairs are paid.
- **Hybrid matches grid completion at 45–89% lower cost** — but that is
  partly by construction: top-up to rated rate whenever the queue is
  non-empty guarantees grid-equivalent throughput. The real question the
  numbers answer is only how much grid energy the wind displaces
  (steady 571 of 1350 units, stormy 123).
- Even grid stockouts ~8 ticks: the store starts empty and demand starts
  immediately. Storage shifts grinding in time; it cannot create flour
  before the first sack is ground.
- Wasted wind is small for the pure mill (queue almost always backlogged)
  and large for hybrid in stormy weather (406 units) — surplus harvest
  with nowhere to go once the queue drains and the store fills.

## Run it

```sh
./bin/windmill demo                 # one real simulation summary
./bin/windmill sim --scenario stormy --policy windmill
./bin/windmill bench                # rewrites bench/results.json
python3 -m unittest discover -s tests -v
```

Python 3.10+, standard library only. Exit codes: 0 ok, 2 usage/refusal
(bench refuses rather than fabricates if the core is absent), 1 error.

## Honest limits

Simulation only: invented wind processes, power curve, costs and demand;
no real turbine, mill, grid tariff or carbon accounting measured. One
mill, one queue, FIFO only, no forecasting, no battery (the flour store
is the only buffer), sack sizes/deadlines trusted as declared. Abuse
cases (forecast gaming, sack splitting, store hoarding, storm insurance
fraud) are discussed in SPEC.md, not defended. The web demo mirrors the
rules in miniature; benchmark numbers here are authoritative.

## Future work

Oversize-the-sails sweep (rated rate vs load), battery vs flour-store
buffer comparison, forecast-aware admission control, deadline-aware
queueing instead of FIFO, second implementation against SPEC.md.

MIT licensed. Crazy slate 8, GeltraxGT.
