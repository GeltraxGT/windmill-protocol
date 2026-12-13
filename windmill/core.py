"""Core simulation for the Windmill Protocol.

Energy-harvesting compute, modelled as a windmill: sails harvest variable
wind power, millstones grind batch jobs (grain sacks -> flour) FIFO, one
sack at a time with fractional progress, reefing caps power in storms,
an unreefed mill takes storm damage and downtime, and a flour store
decouples grinding from demand.

This is a simulation only; every number it produces is a model output,
not a measurement of any real mill or machine.

Ambiguities in CONTRACT.md resolved here (and pinned by tests):

* Tick order: arrivals join the queue, grinding happens, then demand
  draws from the store. A job arriving at tick ``t`` can be ground (and
  complete) at tick ``t``; latency is ``completion - arrival``.
* Leftover grind capacity in a tick carries to the next sack in the same
  tick (sacks are still ground strictly one at a time, in FIFO order),
  unless the flour store has just filled, in which case grinding pauses
  for the rest of the tick and the unused wind capacity is wasted.
* Flour enters the store only on completion, capped at
  ``store_capacity``; any overflow flour is spilled (the store never
  exceeds capacity). Grinding pauses on any tick that starts with a
  full store; demand still draws that tick.
* ``deadline_misses`` counts jobs completed after their deadline plus
  jobs still uncompleted whose deadline passed within the horizon
  (``deadline < horizon``). ``miss_rate`` is misses / total (0 if none).
* ``downtime_ticks`` counts the ticks spent down after a storm-damage
  event (``damage_downtime`` per event, clipped by the horizon), not
  the triggering storm tick itself. Storm ticks while down neither
  re-damage nor extend the downtime.
* ``energy_harvested`` is wind capacity made available (after reefing);
  ``energy_wasted`` is the unused part of it (queue empty, store full,
  or capacity left over). Downtime and storm-shutdown ticks harvest
  nothing. The ``grid`` policy ignores wind entirely (harvested and
  wasted are 0). Grid energy is charged only for work actually ground
  from the grid, wind capacity being used first under ``hybrid``.
* ``idle_ticks`` counts ticks with a non-empty queue but zero grinding
  (calm, storm shutdown, downtime, or a full store).
* ``cost_per_completed`` is ``total_cost / completed``; when nothing
  completed it is ``total_cost`` itself (never inf/nan).
* ``makespan`` is the last completion tick, or the horizon if no job
  completed. ``p95_latency`` uses the nearest-rank method.
"""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass

__all__ = [
    "Job",
    "WindmillConfig",
    "POLICIES",
    "SCENARIOS",
    "wind_power",
    "simulate",
    "generate_scenario",
]

POLICIES = ("windmill", "windmill_no_reef", "hybrid", "grid")
SCENARIOS = ("steady_wind", "variable", "calm_spells", "stormy", "seasonal")

_EPS = 1e-9


@dataclass(frozen=True)
class Job:
    """One grain sack: ``size`` work units, arriving and due by tick."""

    id: int
    size: float
    arrival: int
    deadline: int


@dataclass(frozen=True)
class WindmillConfig:
    """Mill, store, demand and cost parameters (contract defaults)."""

    cut_in: float = 3.0
    rated_wind: float = 11.0
    rated_rate: float = 3.0
    storm_wind: float = 16.0
    store_capacity: float = 240.0
    demand_rate: float = 2.2
    repair_cost: float = 25.0
    damage_downtime: int = 10
    fixed_cost_per_tick: float = 0.05
    grid_price: float = 1.0
    initial_store: float = 0.0


def _validate_config(cfg: WindmillConfig) -> None:
    for name in (
        "cut_in",
        "rated_wind",
        "rated_rate",
        "storm_wind",
        "store_capacity",
        "demand_rate",
        "repair_cost",
        "fixed_cost_per_tick",
        "grid_price",
        "initial_store",
    ):
        value = getattr(cfg, name)
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"config {name} must be finite and >= 0, got {value!r}")
    if cfg.rated_wind <= cfg.cut_in:
        raise ValueError("config rated_wind must exceed cut_in")
    if cfg.rated_rate <= 0:
        raise ValueError("config rated_rate must be > 0")
    if cfg.damage_downtime < 0:
        raise ValueError("config damage_downtime must be >= 0")
    if cfg.initial_store > cfg.store_capacity:
        raise ValueError("config initial_store must not exceed store_capacity")


def wind_power(wind_speed: float, config: WindmillConfig | None = None) -> float:
    """Raw (unreefed) grind rate for a wind speed, per the power curve.

    Below ``cut_in``: 0. Between cut-in and rated: quadratic ramp to
    ``rated_rate``. At/above ``rated_wind``: ``rated_rate``. Storm
    handling (reefing cap / shutdown) is applied by :func:`simulate`,
    not here.
    """
    cfg = config if config is not None else WindmillConfig()
    if not math.isfinite(wind_speed):
        raise ValueError(f"wind speed must be finite, got {wind_speed!r}")
    if wind_speed < cfg.cut_in:
        return 0.0
    if wind_speed >= cfg.rated_wind:
        return float(cfg.rated_rate)
    frac = (wind_speed - cfg.cut_in) / (cfg.rated_wind - cfg.cut_in)
    return float(cfg.rated_rate * frac * frac)


def simulate(
    policy: str,
    jobs: list[Job],
    wind: list[float],
    config: WindmillConfig | None = None,
) -> dict:
    """Simulate one policy on identical jobs+wind; return a metrics dict.

    All values are JSON-serialisable; no inf/nan is ever produced.
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}; expected one of {POLICIES}")
    cfg = config if config is not None else WindmillConfig()
    _validate_config(cfg)
    for job in jobs:
        if not math.isfinite(job.size) or job.size <= 0:
            raise ValueError(f"job {job.id!r} size must be finite and > 0")
    for w in wind:
        if not math.isfinite(w):
            raise ValueError(f"wind speeds must be finite, got {w!r}")

    horizon = len(wind)
    # FIFO by arrival, ties by id; never mutate the caller's list.
    pending = sorted(jobs, key=lambda j: (j.arrival, j.id))
    next_arrival = 0
    queue: deque[Job] = deque()
    # Key progress by position in `pending` so duplicate job ids are safe.
    progress: dict[int, float] = {}
    queue_idx: deque[int] = deque()

    store = float(cfg.initial_store)
    completed = 0
    latencies: list[float] = []
    deadline_misses = 0
    last_completion: int | None = None
    flour_delivered = 0.0
    stockout_ticks = 0
    shortfall = 0.0
    energy_harvested = 0.0
    energy_wasted = 0.0
    grid_energy = 0.0
    idle_ticks = 0
    reefed_ticks = 0
    damage_events = 0
    downtime_ticks = 0
    downtime_remaining = 0

    for tick in range(horizon):
        w = float(wind[tick])
        while next_arrival < len(pending) and pending[next_arrival].arrival <= tick:
            queue.append(pending[next_arrival])
            queue_idx.append(next_arrival)
            progress[next_arrival] = 0.0
            next_arrival += 1

        # --- available grind capacity this tick ---
        wind_cap = 0.0
        total_cap = 0.0
        if policy == "grid":
            total_cap = float(cfg.rated_rate)
        elif downtime_remaining > 0:
            downtime_ticks += 1
            downtime_remaining -= 1
            # Down: harvests nothing; storm ticks while down do not
            # re-damage or extend downtime.
        elif w > cfg.storm_wind and policy == "windmill_no_reef":
            damage_events += 1
            downtime_remaining = int(cfg.damage_downtime)
            # Shut down this tick; harvests nothing.
        elif w > cfg.storm_wind:
            reefed_ticks += 1
            wind_cap = 0.5 * cfg.rated_rate
            total_cap = wind_cap
            if policy == "hybrid" and queue:
                total_cap = float(cfg.rated_rate)
        else:
            wind_cap = wind_power(w, cfg)
            total_cap = wind_cap
            if policy == "hybrid" and queue:
                total_cap = float(cfg.rated_rate)

        energy_harvested += wind_cap

        # --- grinding ---
        ground = 0.0
        if queue and total_cap > 0 and store < cfg.store_capacity - _EPS:
            capacity_left = total_cap
            while capacity_left > _EPS and queue:
                if store >= cfg.store_capacity - _EPS:
                    break  # store filled mid-tick: pause, rest is wasted
                idx = queue_idx[0]
                job = queue[0]
                need = job.size - progress[idx]
                applied = min(capacity_left, need)
                progress[idx] += applied
                ground += applied
                capacity_left -= applied
                if progress[idx] >= job.size - _EPS:
                    queue.popleft()
                    queue_idx.popleft()
                    completed += 1
                    latencies.append(float(tick - job.arrival))
                    if tick > job.deadline:
                        deadline_misses += 1
                    last_completion = tick
                    store = min(cfg.store_capacity, store + job.size)
        if queue and ground <= _EPS:
            idle_ticks += 1

        wind_used = min(ground, wind_cap)
        energy_wasted += wind_cap - wind_used
        if policy == "grid":
            grid_energy += ground
        elif policy == "hybrid":
            grid_energy += ground - wind_used

        # --- demand draws from the store ---
        if cfg.demand_rate > 0:
            delivered = min(store, cfg.demand_rate)
            store -= delivered
            flour_delivered += delivered
            missing = cfg.demand_rate - delivered
            if missing > _EPS:
                stockout_ticks += 1
                shortfall += missing

    # Jobs never completed whose deadline passed inside the horizon.
    # Uncompleted jobs are either still queued or never arrived.
    uncompleted = list(queue)
    uncompleted.extend(pending[next_arrival:])
    for job in uncompleted:
        if job.deadline < horizon:
            deadline_misses += 1

    total = len(jobs)
    if latencies:
        ordered = sorted(latencies)
        mean_latency = sum(ordered) / len(ordered)
        rank = max(1, math.ceil(0.95 * len(ordered)))
        p95_latency = ordered[rank - 1]
        max_latency = ordered[-1]
    else:
        mean_latency = p95_latency = max_latency = 0.0

    fixed_cost = 0.0 if policy == "grid" else cfg.fixed_cost_per_tick * horizon
    total_cost = (
        fixed_cost
        + damage_events * cfg.repair_cost
        + grid_energy * cfg.grid_price
    )
    cost_per_completed = total_cost / completed if completed else total_cost

    return {
        "policy": policy,
        "completed": completed,
        "total": total,
        "deadline_misses": deadline_misses,
        "miss_rate": (deadline_misses / total) if total else 0.0,
        "mean_latency": float(mean_latency),
        "p95_latency": float(p95_latency),
        "max_latency": float(max_latency),
        "flour_delivered": float(flour_delivered),
        "stockout_ticks": stockout_ticks,
        "shortfall": float(shortfall),
        "final_store": float(store),
        "energy_harvested": float(energy_harvested),
        "energy_wasted": float(energy_wasted),
        "grid_energy": float(grid_energy),
        "total_cost": float(total_cost),
        "cost_per_completed": float(cost_per_completed),
        "idle_ticks": idle_ticks,
        "reefed_ticks": reefed_ticks,
        "damage_events": damage_events,
        "downtime_ticks": downtime_ticks,
        "makespan": last_completion if last_completion is not None else horizon,
    }


def generate_scenario(scenario: str, seed: int = 42) -> dict:
    """Deterministic scenario: ``{jobs, wind, horizon=600}``.

    Jobs are identical across scenarios for a given seed (separate RNG
    stream), so scenario comparisons differ only in wind. Jobs arrive
    over ticks 0..499 at mean rate ~0.35/tick, sizes 4..12, deadlines
    arrival + 60..120. Wind is clamped >= 0.
    """
    if scenario not in SCENARIOS:
        raise ValueError(
            f"unknown scenario {scenario!r}; expected one of {SCENARIOS}"
        )
    horizon = 600

    job_rng = random.Random(seed * 1_000_003 + 17)
    jobs: list[Job] = []
    for tick in range(500):
        if job_rng.random() < 0.35:
            size = job_rng.uniform(4.0, 12.0)
            deadline = tick + job_rng.randint(60, 120)
            jobs.append(
                Job(id=len(jobs), size=size, arrival=tick, deadline=deadline)
            )

    wind_rng = random.Random(seed * 1_000_003 + 99_991)
    wind: list[float] = []
    for tick in range(horizon):
        if scenario == "steady_wind":
            w = 9.0 + wind_rng.gauss(0.0, 0.5)
        elif scenario == "variable":
            w = (
                9.0
                + 3.0 * math.sin(2.0 * math.pi * tick / 120.0)
                + wind_rng.gauss(0.0, 0.8)
            )
        elif scenario == "calm_spells":
            # 100-tick cycle: 60 windy, then 40 calm.
            if tick % 100 < 60:
                w = 10.0 + wind_rng.gauss(0.0, 0.7)
            else:
                w = 1.5 + wind_rng.gauss(0.0, 0.7)
        elif scenario == "stormy":
            w = (
                12.5
                + 2.0 * math.sin(2.0 * math.pi * tick / 90.0)
                + wind_rng.gauss(0.0, 1.2)
            )
            if wind_rng.random() < 0.08:
                w += wind_rng.uniform(5.0, 9.0)
        else:  # seasonal: one long sine, calm -> windy -> calm
            w = (
                8.5
                + 5.5 * math.sin(2.0 * math.pi * tick / horizon - math.pi / 2.0)
                + wind_rng.gauss(0.0, 0.5)
            )
        wind.append(max(0.0, w))

    return {"jobs": jobs, "wind": wind, "horizon": horizon}
