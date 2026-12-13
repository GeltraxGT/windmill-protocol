# Windmill Protocol — binding contract

Energy-harvesting compute. Sails catch variable wind power, millstones grind
batch work (grain sacks -> flour) only when the wind blows, reefing reduces
sail in storms to keep turning safely, calm means idle, and a flour store
decouples grinding from demand. Simulation only, labelled as such.

## Model (Slice A implements exactly this)
Discrete ticks, horizon = len(wind). A `Job` has: `id:int, size:float
(work units), arrival:int, deadline:int`. FIFO queue, one sack ground at a
time, fractional progress accumulates; completion tick recorded when
progress >= size. Completed flour enters a store (capacity
`store_capacity=240` units; grinding pauses while the store is full —
spilled wind is counted, never silent). Demand draws `demand_rate=2.2`
units/tick from the store when available; a tick where demand cannot be
fully met is a stockout tick (partial draw allowed, shortfall counted).

Wind power curve (`WindmillConfig`): `cut_in=3.0`, `rated_wind=11.0`,
`rated_rate=3.0` work units/tick, `storm_wind=16.0`.
Below cut-in: 0. Between cut-in and rated: `rated_rate * ((w-cut_in)/
(rated_wind-cut_in))**2`. At/above rated: `rated_rate`.
Storm (w > storm_wind): a reefing mill caps power at `0.5*rated_rate` and
keeps turning (reefed ticks counted); an unreefed mill shuts down that tick,
takes damage (`repair_cost=25` per event), and is down for the next
`damage_downtime=10` ticks (further storm ticks while down do not re-damage).

Policies on identical jobs+wind (`POLICIES = ("windmill",
"windmill_no_reef", "hybrid", "grid")`):
- `windmill`: harvest only, reefs in storms.
- `windmill_no_reef`: harvest only, never reefs (storm damage ablation).
- `hybrid`: windmill + grid top-up: grid supplies the shortfall up to
  `rated_rate` whenever the queue is non-empty, paid per unit.
- `grid`: constant `rated_rate` every tick, all energy paid, wind ignored.
Costs: wind policies pay `fixed_cost_per_tick=0.05` (amortised mill) plus
repair costs; grid energy `grid_price=1.0` per work unit ground from grid.
Wasted power = harvested capacity unused (queue empty, store full, or
downtime does not count as harvested). Metrics dict from
`simulate(policy, jobs, wind, config=None) -> dict`: policy, completed,
total, deadline_misses, miss_rate, mean_latency, p95_latency, max_latency
(latency = completion - arrival, completed jobs only; 0.0 if none),
flour_delivered, stockout_ticks, shortfall, final_store, energy_harvested,
energy_wasted, grid_energy, total_cost, cost_per_completed (inf-safe: use
total_cost if completed==0 and say so), idle_ticks (queue non-empty but
zero grind rate), reefed_ticks, damage_events, downtime_ticks, makespan
(last completion tick or horizon). All JSON-serialisable (no inf/nan).
`generate_scenario(scenario, seed=42) -> dict` with keys jobs, wind,
horizon=600. Jobs arrive over ticks 0..499, sizes 4..12, mean arrival
rate ~0.35/tick, deadlines arrival + 60..120. Wind scenarios:
`steady_wind` (~9 +/- small noise), `variable` (sine + noise around 9),
`calm_spells` (alternating windy/calm blocks), `stormy` (high mean with
spikes above storm_wind), `seasonal` (long sine between calm and windy).
Deterministic per seed, wind clamped >= 0.
Files: `windmill/__init__.py`, `windmill/core.py`, `tests/test_core.py`
(unittest, stdlib only, Python 3.10+). Tests must cover: power curve
endpoints, calm = no completion, reefing vs damage, store-full pause,
stockout accounting, grid completes regardless of wind, cost accounting,
determinism, JSON serialisability.

## Slice B — SPEC + bench + CLI
`SPEC.md` RFC-style (explicitly not IETF): sail/power curve, reefing,
millstone grinding, flour store, hybrid top-up, abuse (wind forecast
gaming, sack splitting, store hoarding, storm insurance fraud — mitigations
noted as not implemented), measurement rules, honest limits.
`bench/bench.py` runs all scenarios x policies x seeds 42..46 against the
real core, writes `bench/results.json` (means per scenario/policy); if core
is absent it must refuse (exit 2), never fabricate. `bin/windmill` CLI:
`demo|bench|sim [--scenario X] [--policy Y]`, exit 0 ok / 2 usage-or-
refusal / 1 error. Tests `tests/test_bench_cli.py` must pass without core
present (skip/refusal paths) and with it.

## Slice C — demo
`web/index.html` + `web/windmill.js` (+ inline CSS ok), root `index.html`
redirect to `web/`. Self-contained, zero external resources. Animated
windmill: sails turning with wind speed, reefing in storm, idle in calm,
grain queue, flour store level, policy toggle (windmill vs hybrid vs grid
counters), scenario selector, status in words, honest "in-browser
simulation" label, loading state, keyboard + reduced-motion support.
Tests `tests/test_demo.py`: files exist, no external URLs, label present.

## Integration (coordinator)
Merge PRs only after green CI (3.10 + 3.12). Run real benchmark, commit
results.json, screenshots/GIF via headless Chromium + ffmpeg, full README
with honest losses, exec-bit fix if API push drops it, fresh-clone
verification, Pages 200. No backdating, no credentials, Geltrax69 untouched.
