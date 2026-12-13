# Windmill Protocol Specification

```
Windmill Protocol                                  Crazy Slate 8
Category: Experimental (simulation only)           GeltraxGT
Status: This document is written in RFC style for readability.
        It is NOT an IETF RFC, was not produced by the IETF, and
        carries no IETF endorsement or standards status.
```

## Abstract

The Windmill Protocol is a simulation model for energy-harvesting batch
compute. Sails catch variable wind power; millstones grind queued work
("grain sacks") into completed output ("flour") only as fast as the wind
allows; reefing reduces sail area in storms so the mill keeps turning
safely instead of breaking; calm weather means the mill idles; and a flour
store decouples the time of grinding from the time of demand. A hybrid
variant tops up wind power with paid grid energy, and a pure-grid baseline
ignores the wind entirely. Everything in this document describes a
discrete-time simulation. No real windmill, millstone, grid connection, or
physical energy is involved.

## 1. Introduction

Batch work is often deferrable: it must finish by a deadline, but not
necessarily the moment it arrives. That slack makes it a candidate for
running on intermittent harvested energy instead of constant grid power.
The trade is explicit in this model: wind power is cheap but variable,
sometimes absent (calm), sometimes dangerous (storm), while grid power is
constant but paid per unit. A store (the flour store) buffers completed
work against steady demand, so grinding can happen when the wind blows
even if demand arrives later.

This specification defines the model precisely enough that independent
implementations produce identical metrics for identical inputs, and defines
how those metrics must be measured and reported so comparisons between
policies stay honest.

## 2. Terminology

The key words "MUST", "MUST NOT", "SHOULD", and "MAY" in this document are
to be interpreted as in RFC 2119, for style only; this is not an IETF
document (see the header).

- **Tick**: one discrete time step. The simulation horizon is the length
  of the wind series.
- **Job / sack**: a unit of batch work with an integer `id`, a `size` in
  work units, an `arrival` tick, and a `deadline` tick.
- **Grinding**: applying power to the head-of-queue sack. Fractional
  progress accumulates across ticks.
- **Flour**: completed work. On completion, a sack's size enters the flour
  store.
- **Store**: a bounded buffer of completed flour, capacity
  `store_capacity = 240` units by default.
- **Demand**: a steady draw of `demand_rate = 2.2` units per tick from the
  store.
- **Reefing**: reducing effective sail in a storm, capping power instead
  of shutting down.
- **Spilled / wasted power**: harvested capacity that could not be used
  because the queue was empty or the store was full.

## 3. Sail and Power Curve

Wind speed `w` (per tick, clamped to `>= 0`) maps to grinding rate
(work units per tick) via `WindmillConfig`:

| Parameter      | Default | Meaning                                   |
|----------------|---------|-------------------------------------------|
| `cut_in`       | 3.0     | Below this wind speed, rate is zero       |
| `rated_wind`   | 11.0    | Wind speed at which full rate is reached  |
| `rated_rate`   | 3.0     | Maximum grinding rate (work units/tick)   |
| `storm_wind`   | 16.0    | Above this, storm rules apply (Section 4) |

The curve is:

- `w < cut_in`: rate = 0. The mill does not turn usefully; queued work
  waits. These ticks count toward `idle_ticks` when the queue is
  non-empty.
- `cut_in <= w < rated_wind`:
  rate = `rated_rate * ((w - cut_in) / (rated_wind - cut_in)) ** 2`.
  The quadratic rise means light wind yields disproportionately little:
  halfway (in wind speed) between cut-in and rated gives only a quarter
  of rated rate.
- `rated_wind <= w <= storm_wind`: rate = `rated_rate`. Extra wind above
  rated is not harvested; the mill is capped by its machinery, not the
  weather.

Implementations MUST use exactly this curve with these defaults unless a
configuration explicitly overrides them, and MUST report any override
alongside results.

## 4. Reefing and Storm Damage

When `w > storm_wind`, the mill is in a storm tick and one of two things
happens, depending on policy:

- **Reefing mill** (`windmill`, `hybrid`): sails are reefed, power is
  capped at `0.5 * rated_rate`, and the mill keeps turning. Each such
  tick is counted in `reefed_ticks`. Reefing trades throughput for
  survival: half rate now instead of zero rate plus repairs later.
- **Unreefed mill** (`windmill_no_reef`): the mill shuts down for that
  tick, takes damage costing `repair_cost = 25` per damage event, and is
  down for the next `damage_downtime = 10` ticks. Further storm ticks
  while already down MUST NOT re-damage the mill or extend downtime
  beyond the original event's window; `damage_events` counts events, and
  `downtime_ticks` counts ticks lost.

Downtime does not count as harvested energy: a broken mill harvests
nothing, and that absence is reported through `downtime_ticks` and
`idle_ticks`, not hidden inside `energy_wasted`.

## 5. Millstone Grinding

Jobs form a single FIFO queue. One sack is ground at a time; fractional
progress accumulates; the completion tick is recorded when accumulated
progress reaches the sack's `size`. A job cannot be ground before its
`arrival` tick. Latency is `completion - arrival` for completed jobs.
A job completing after its `deadline` is a deadline miss; jobs still
unfinished at the horizon are incomplete and also count against
completion (they are not silently dropped from `total`).

There is no preemption, parallelism, or priority in this model: the
millstone is a single server, and head-of-line blocking is part of the
behaviour being measured, not a bug to optimise away.

## 6. Flour Store and Demand

Completed flour enters the store up to `store_capacity = 240` units.
While the store is full, grinding pauses: there is nowhere to put new
flour. Wind capacity that goes unused for this reason is counted as
`energy_wasted` (spilled wind), never silently discarded.

Demand draws `demand_rate = 2.2` units per tick from the store when
available. Partial draws are allowed: if the store holds less than the
demand, what exists is delivered and the remainder is `shortfall`. A tick
where demand cannot be fully met is a `stockout_ticks` increment.
`flour_delivered` is the total actually delivered; `final_store` is what
remains at the horizon.

Note the tension this creates: grinding early builds a buffer against
calm spells, but a full store wastes windy ticks. The store size and
demand rate are part of the model, not tuning knobs to adjust per policy.

## 7. Policies

All policies run on identical jobs and identical wind. `POLICIES` is
exactly `("windmill", "windmill_no_reef", "hybrid", "grid")`:

- **`windmill`**: harvest only; reefs in storms. The protocol proper.
- **`windmill_no_reef`**: harvest only; never reefs. This is an ablation
  that prices storm damage: any difference from `windmill` is the value
  of reefing, nothing else.
- **`hybrid`**: windmill plus grid top-up. Whenever the queue is
  non-empty, grid energy supplies the shortfall between current wind rate
  and `rated_rate`, paid per unit ground from grid. Hybrid never exceeds
  `rated_rate` total; it buys constancy, not speed beyond the millstone.
- **`grid`**: the baseline. Constant `rated_rate` every tick, all energy
  paid, wind ignored entirely. Grid is what the wind policies must beat
  on cost, and what they will typically lose to on latency and misses.

## 8. Costs

- Wind policies (`windmill`, `windmill_no_reef`, `hybrid`) pay
  `fixed_cost_per_tick = 0.05` for every tick of the horizon (the
  amortised mill), plus any repair costs from storm damage.
- Grid energy costs `grid_price = 1.0` per work unit ground from grid,
  for both `hybrid` top-up and the `grid` baseline.
- `total_cost` is the sum of fixed, repair, and grid costs.
- `cost_per_completed` is `total_cost / completed`; if `completed == 0`
  it MUST be reported as `total_cost` itself (infinity is not a metric),
  and reports MUST say so when this fallback is in effect.

## 9. Metrics

`simulate(policy, jobs, wind, config=None)` returns a JSON-serialisable
dict (no infinity, no NaN) with exactly these fields: `policy`,
`completed`, `total`, `deadline_misses`, `miss_rate`, `mean_latency`,
`p95_latency`, `max_latency` (latency statistics over completed jobs only,
`0.0` if none completed), `flour_delivered`, `stockout_ticks`,
`shortfall`, `final_store`, `energy_harvested`, `energy_wasted`,
`grid_energy`, `total_cost`, `cost_per_completed`, `idle_ticks` (queue
non-empty but zero grind rate), `reefed_ticks`, `damage_events`,
`downtime_ticks`, and `makespan` (last completion tick, or the horizon if
nothing completed).

Wasted power is harvested capacity unused because the queue was empty or
the store was full. Capacity lost to downtime is not harvested and not
wasted; it is downtime.

## 10. Scenarios

`generate_scenario(scenario, seed=42)` returns `jobs`, `wind`, and
`horizon = 600`, deterministically per seed. Jobs arrive over ticks
0..499 with sizes 4..12, mean arrival rate about 0.35 per tick, and
deadlines of arrival + 60..120 ticks. Wind scenarios:

- `steady_wind`: about 9, plus small noise. The kind case.
- `variable`: sine plus noise around 9. Ordinary weather.
- `calm_spells`: alternating windy and calm blocks. Tests the store.
- `stormy`: high mean with spikes above `storm_wind`. Tests reefing.
- `seasonal`: a long sine between calm and windy. Tests long-horizon
  buffering.

Wind is clamped to `>= 0`. The same seed MUST produce the same scenario
on every run and every supported Python version.

## 11. Measurement Rules

Comparisons under this specification MUST observe the following, so that
a "win" is a property of the policy and not of the measurement:

1. **Identical inputs.** Every policy in a comparison runs on the same
   jobs and the same wind series, generated from the same seed.
2. **Multiple seeds.** Benchmarks run seeds 42..46 inclusive and report
   means per scenario/policy. Single-seed results MAY be shown for
   debugging but MUST be labelled as such.
3. **All scenarios, all policies.** A benchmark report MUST include every
   scenario in Section 10 and every policy in Section 7. Cherry-picking
   `steady_wind` for the windmill or `calm_spells` for grid is
   non-conformant reporting.
4. **Losses are reported.** Where a wind policy loses to grid (latency,
   misses, stockouts), the report MUST show it with the same prominence
   as where it wins (cost).
5. **No fabricated numbers.** If the simulation core is unavailable, a
   benchmark MUST refuse to run (exit code 2) and MUST NOT write results.
   Estimated, interpolated, or remembered numbers are not results.
6. **Configuration disclosure.** Any deviation from the defaults in
   Sections 3, 4, 6, and 8 MUST be stated next to the numbers it
   produced.
7. **JSON-serialisable output.** Results files contain only finite
   numbers, strings, and nested structures thereof.

## 12. Abuse Considerations

The following attacks are known against a deployed system resembling this
model. **None of the mitigations below are implemented.** This simulation
has no adversaries, no accounts, and no money; the section exists so the
gap between the model and a real deployment is explicit, not discovered
later.

### 12.1 Wind forecast gaming

If scheduling, pricing, or admission depends on forecast wind, an operator
who can influence or selectively report forecasts can book cheap "windy"
slots that never materialise, or inflate expected harvest to win work and
quietly top up from grid. Mitigations (not implemented): settle accounts
on metered actual wind, not forecasts; commit forecasts before the fact
with signed timestamps; penalise systematic forecast error.

### 12.2 Sack splitting

If pricing, fairness, or deadline accounting is per job, a submitter can
split one large sack into many small ones to jump FIFO fairness, game
per-job fees or rounding, or manufacture a high completion count while
total work is unchanged. Mitigations (not implemented): account and price
by work units, not job count; minimum sack size; per-submitter queue
shares instead of a single global FIFO.

### 12.3 Store hoarding

If stored flour can be reserved, traded, or drawn preferentially, an
actor can grind during cheap wind and hoard store capacity, starving
others' demand during calm spells and manufacturing stockouts they then
sell relief from. In the model the store is a single shared buffer with
no ownership, so this attack has no surface — which is precisely the
simplification a real deployment would have to revisit. Mitigations (not
implemented): per-tenant store quotas, expiry or carrying cost on stored
flour, demand-side priority rules.

### 12.4 Storm insurance fraud

If storm damage is insured or compensated, an operator can run unreefed
through storms — or claim damage from storms that did not occur — to
collect repair payouts exceeding the value of the lost grinding.
Mitigations (not implemented): require reefing as a condition of cover,
verify storm ticks against independent weather records, cap payouts at
demonstrated repair cost, and audit `damage_events` against metered wind.

### 12.5 General note

Any real version of this system would also need authenticated job
submission, metered energy accounting, and protection against simply
lying about wind, work, or completion. The simulation assumes all inputs
are honest; Section 13 lists this among its limits.

## 13. Honest Limits

- **Simulation only.** No physical mill, weather feed, or energy market
  is modelled or measured. Numbers are properties of this model, not
  predictions about real wind-powered computing.
- **Single millstone.** One server, FIFO, no parallelism, no migration of
  work between sites, no geographic diversity to smooth calm spells.
- **Stylised wind.** Scenarios are synthetic curves with noise, not
  meteorological data; real wind has autocorrelation, gusts, and
  seasonal structure this model only gestures at.
- **Stylised costs.** One fixed cost, one grid price, one repair cost.
  No capital cost curve, maintenance schedule, land, labour, carbon
  accounting, or price variation over time.
- **No forecast.** Policies react to current wind only. A real scheduler
  with even a mediocre forecast would do better, especially around the
  store-full and calm-spell edges.
- **Demand is rigid.** Constant `demand_rate`, no deferrable demand, no
  price signal to shift consumption into windy ticks.
- **Abuse is unmitigated.** Section 12 is a list of known holes, not a
  defence. Nothing here is safe to deploy against adversarial users.
- **Deadlines are soft in effect.** A missed deadline is counted, but the
  job still grinds and still delivers flour; there is no cancellation,
  penalty payment, or abandonment.
- **Where it loses.** In calm-heavy scenarios the wind policies will
  idle, miss deadlines, and stock out while grid completes everything at
  a price. Hybrid buys its way out of most of that at grid prices. These
  losses are expected results of the model, and reports MUST NOT hide
  them (Section 11, rule 4).

## 14. IANA Considerations

None. This document registers nothing, anywhere. It is not an IETF RFC.

## 15. References

- `CONTRACT.md` in this repository: the binding implementation contract
  this specification expands.
- RFC 2119 (Bradner, 1997): key words for requirement levels, borrowed
  for style.
