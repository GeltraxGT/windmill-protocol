import json
import math
import unittest

from windmill import (
    POLICIES,
    SCENARIOS,
    Job,
    WindmillConfig,
    generate_scenario,
    simulate,
    wind_power,
)

METRIC_KEYS = {
    "policy",
    "completed",
    "total",
    "deadline_misses",
    "miss_rate",
    "mean_latency",
    "p95_latency",
    "max_latency",
    "flour_delivered",
    "stockout_ticks",
    "shortfall",
    "final_store",
    "energy_harvested",
    "energy_wasted",
    "grid_energy",
    "total_cost",
    "cost_per_completed",
    "idle_ticks",
    "reefed_ticks",
    "damage_events",
    "downtime_ticks",
    "makespan",
}


def job(jid=0, size=6.0, arrival=0, deadline=100):
    return Job(id=jid, size=size, arrival=arrival, deadline=deadline)


class TestPowerCurve(unittest.TestCase):
    def test_endpoints(self):
        self.assertEqual(wind_power(0.0), 0.0)
        self.assertEqual(wind_power(2.99), 0.0)  # below cut-in
        self.assertEqual(wind_power(3.0), 0.0)  # at cut-in
        self.assertEqual(wind_power(11.0), 3.0)  # at rated
        self.assertEqual(wind_power(16.0), 3.0)  # above rated
        self.assertEqual(wind_power(25.0), 3.0)  # raw curve; storm in simulate

    def test_quadratic_midpoint(self):
        # Halfway in wind (7.0) -> quarter of rated rate.
        self.assertAlmostEqual(wind_power(7.0), 3.0 * 0.25)
        self.assertAlmostEqual(wind_power(9.0), 3.0 * (6.0 / 8.0) ** 2)

    def test_custom_config(self):
        cfg = WindmillConfig(cut_in=2.0, rated_wind=10.0, rated_rate=4.0)
        self.assertEqual(wind_power(10.0, cfg), 4.0)
        self.assertAlmostEqual(wind_power(6.0, cfg), 1.0)


class TestPolicies(unittest.TestCase):
    def test_policies_tuple(self):
        self.assertEqual(
            POLICIES, ("windmill", "windmill_no_reef", "hybrid", "grid")
        )

    def test_calm_no_completion(self):
        m = simulate("windmill", [job()], [1.0] * 20)
        self.assertEqual(m["completed"], 0)
        self.assertEqual(m["energy_harvested"], 0.0)
        self.assertEqual(m["idle_ticks"], 20)
        self.assertEqual(m["makespan"], 20)
        self.assertEqual(m["mean_latency"], 0.0)
        self.assertEqual(m["p95_latency"], 0.0)
        self.assertEqual(m["max_latency"], 0.0)

    def test_grid_completes_regardless_of_wind(self):
        m = simulate("grid", [job(size=6.0)], [0.0] * 10)
        self.assertEqual(m["completed"], 1)
        self.assertEqual(m["makespan"], 1)  # 3/tick: ticks 0 and 1
        self.assertEqual(m["grid_energy"], 6.0)
        self.assertEqual(m["energy_harvested"], 0.0)
        self.assertEqual(m["energy_wasted"], 0.0)
        self.assertEqual(m["idle_ticks"], 0)

    def test_hybrid_tops_up_in_calm(self):
        m = simulate("hybrid", [job(size=6.0)], [0.0] * 10)
        self.assertEqual(m["completed"], 1)
        self.assertEqual(m["makespan"], 1)
        self.assertEqual(m["grid_energy"], 6.0)  # all ground from grid

    def test_hybrid_uses_wind_first(self):
        # Wind 9 -> 1.6875/tick wind; hybrid tops up to 3/tick, so a
        # 6-unit job takes 2 ticks and only the shortfall is grid-paid.
        m = simulate("hybrid", [job(size=6.0)], [9.0] * 10)
        self.assertEqual(m["completed"], 1)
        self.assertEqual(m["makespan"], 1)
        self.assertAlmostEqual(m["grid_energy"], 6.0 - 2 * 1.6875)
        self.assertAlmostEqual(m["energy_wasted"], 8 * 1.6875)  # queue empty

    def test_fifo_and_latency(self):
        jobs = [job(0, 3.0, 0), job(1, 3.0, 0), job(2, 3.0, 5)]
        m = simulate("grid", jobs, [0.0] * 10)
        self.assertEqual(m["completed"], 3)
        # Completions at ticks 0, 1, 5 -> latencies 0, 1, 0.
        self.assertAlmostEqual(m["mean_latency"], 1.0 / 3.0)
        self.assertEqual(m["max_latency"], 1.0)
        self.assertEqual(m["makespan"], 5)

    def test_deadline_misses_completed_late_and_uncompleted(self):
        jobs = [job(0, 30.0, 0, deadline=2), job(1, 3.0, 0, deadline=3)]
        m = simulate("windmill", jobs, [1.0] * 10)  # calm: none complete
        self.assertEqual(m["deadline_misses"], 2)
        self.assertEqual(m["miss_rate"], 1.0)
        late = simulate("grid", [job(0, 9.0, 0, deadline=1)], [0.0] * 10)
        self.assertEqual(late["completed"], 1)  # completes tick 2 > deadline 1
        self.assertEqual(late["deadline_misses"], 1)


class TestStorm(unittest.TestCase):
    def test_reefing_keeps_turning(self):
        m = simulate("windmill", [job(size=6.0)], [20.0] * 10)
        self.assertEqual(m["reefed_ticks"], 10)
        self.assertEqual(m["damage_events"], 0)
        self.assertEqual(m["downtime_ticks"], 0)
        self.assertEqual(m["completed"], 1)
        self.assertEqual(m["makespan"], 3)  # 1.5/tick reefed
        self.assertAlmostEqual(m["energy_harvested"], 15.0)

    def test_no_reef_damage_and_downtime(self):
        wind = [20.0] + [9.0] * 30
        m = simulate("windmill_no_reef", [job(size=3.0)], wind)
        self.assertEqual(m["damage_events"], 1)
        self.assertEqual(m["downtime_ticks"], 10)
        self.assertEqual(m["reefed_ticks"], 0)
        self.assertEqual(m["completed"], 1)
        # Storm tick 0, down ticks 1..10, resumes tick 11 at 1.6875/tick,
        # so 3 units complete on tick 12.
        self.assertEqual(m["makespan"], 12)

    def test_storm_while_down_does_not_redamage(self):
        wind = [20.0] * 5 + [9.0] * 20  # storm ticks 1..4 fall in downtime
        m = simulate("windmill_no_reef", [job(size=3.0)], wind)
        self.assertEqual(m["damage_events"], 1)
        self.assertEqual(m["downtime_ticks"], 10)

    def test_hybrid_reefs_and_tops_up(self):
        m = simulate("hybrid", [job(size=6.0)], [20.0] * 10)
        self.assertEqual(m["reefed_ticks"], 10)
        self.assertEqual(m["damage_events"], 0)
        self.assertEqual(m["completed"], 1)
        self.assertEqual(m["makespan"], 1)  # topped up to rated 3/tick
        self.assertAlmostEqual(m["grid_energy"], 3.0)  # 1.5/tick x 2 ticks


class TestStoreAndDemand(unittest.TestCase):
    def test_store_full_pauses_grinding(self):
        cfg = WindmillConfig(store_capacity=8.0, demand_rate=0.0)
        jobs = [job(0, 8.0), job(1, 8.0)]
        m = simulate("windmill", jobs, [11.0] * 10, cfg)
        self.assertEqual(m["completed"], 1)
        self.assertEqual(m["final_store"], 8.0)
        self.assertGreater(m["energy_wasted"], 0.0)  # spilled wind counted
        self.assertGreater(m["idle_ticks"], 0)

    def test_initially_full_store_never_grinds(self):
        cfg = WindmillConfig(
            store_capacity=10.0, demand_rate=0.0, initial_store=10.0
        )
        m = simulate("windmill", [job()], [11.0] * 5, cfg)
        self.assertEqual(m["completed"], 0)
        self.assertAlmostEqual(m["energy_wasted"], 15.0)
        self.assertEqual(m["idle_ticks"], 5)

    def test_stockout_accounting(self):
        cfg = WindmillConfig(demand_rate=2.2, initial_store=3.0)
        m = simulate("windmill", [], [1.0] * 3, cfg)
        # Tick 0: draw 2.2 (store 0.8). Tick 1: draw 0.8, short 1.4.
        # Tick 2: draw 0, short 2.2.
        self.assertAlmostEqual(m["flour_delivered"], 3.0)
        self.assertEqual(m["stockout_ticks"], 2)
        self.assertAlmostEqual(m["shortfall"], 1.4 + 2.2)
        self.assertAlmostEqual(m["final_store"], 0.0)

    def test_no_stockout_when_store_covers_demand(self):
        cfg = WindmillConfig(demand_rate=1.0, initial_store=10.0)
        m = simulate("windmill", [], [1.0] * 5, cfg)
        self.assertEqual(m["stockout_ticks"], 0)
        self.assertAlmostEqual(m["flour_delivered"], 5.0)
        self.assertAlmostEqual(m["final_store"], 5.0)


class TestCosts(unittest.TestCase):
    def test_windmill_fixed_cost_only(self):
        m = simulate("windmill", [job(size=3.0)], [11.0] * 10)
        self.assertEqual(m["completed"], 1)
        self.assertAlmostEqual(m["total_cost"], 0.05 * 10)
        self.assertAlmostEqual(m["cost_per_completed"], 0.5)
        self.assertEqual(m["grid_energy"], 0.0)

    def test_repair_cost(self):
        wind = [20.0] + [9.0] * 9
        m = simulate("windmill_no_reef", [job()], wind)
        self.assertAlmostEqual(m["total_cost"], 0.05 * 10 + 25.0)

    def test_grid_cost_no_fixed(self):
        m = simulate("grid", [job(size=6.0)], [0.0] * 10)
        self.assertAlmostEqual(m["total_cost"], 6.0 * 1.0)
        self.assertAlmostEqual(m["cost_per_completed"], 6.0)

    def test_hybrid_cost_fixed_plus_grid(self):
        m = simulate("hybrid", [job(size=6.0)], [0.0] * 10)
        self.assertAlmostEqual(m["total_cost"], 0.05 * 10 + 6.0)

    def test_cost_per_completed_inf_safe(self):
        m = simulate("windmill", [job()], [1.0] * 10)
        self.assertEqual(m["completed"], 0)
        self.assertAlmostEqual(m["cost_per_completed"], m["total_cost"])
        self.assertTrue(math.isfinite(m["cost_per_completed"]))


class TestMetricsShape(unittest.TestCase):
    def test_all_keys_and_json_serialisable(self):
        for scenario in SCENARIOS:
            data = generate_scenario(scenario)
            for policy in POLICIES:
                m = simulate(policy, data["jobs"], data["wind"])
                self.assertEqual(set(m), METRIC_KEYS, (scenario, policy))
                self.assertEqual(m["policy"], policy)
                encoded = json.dumps(m, allow_nan=False)  # raises on inf/nan
                self.assertEqual(json.loads(encoded), m)

    def test_empty_inputs(self):
        m = simulate("windmill", [], [])
        self.assertEqual(m["total"], 0)
        self.assertEqual(m["miss_rate"], 0.0)
        self.assertEqual(m["makespan"], 0)
        json.dumps(m, allow_nan=False)

    def test_unknown_policy_and_scenario_raise(self):
        with self.assertRaises(ValueError):
            simulate("diesel", [], [])
        with self.assertRaises(ValueError):
            generate_scenario("hurricane")


class TestScenarios(unittest.TestCase):
    def test_shape_and_bounds(self):
        for scenario in SCENARIOS:
            data = generate_scenario(scenario)
            self.assertEqual(set(data), {"jobs", "wind", "horizon"})
            self.assertEqual(data["horizon"], 600)
            self.assertEqual(len(data["wind"]), 600)
            self.assertTrue(all(w >= 0.0 for w in data["wind"]))
            self.assertTrue(100 < len(data["jobs"]) < 300)  # ~0.35 x 500
            for j in data["jobs"]:
                self.assertTrue(0 <= j.arrival <= 499)
                self.assertTrue(4.0 <= j.size <= 12.0)
                self.assertTrue(60 <= j.deadline - j.arrival <= 120)

    def test_determinism(self):
        a = generate_scenario("stormy", seed=42)
        b = generate_scenario("stormy", seed=42)
        self.assertEqual(a["wind"], b["wind"])
        self.assertEqual(a["jobs"], b["jobs"])
        c = generate_scenario("stormy", seed=43)
        self.assertNotEqual(a["wind"], c["wind"])
        # Simulate determinism on identical inputs.
        m1 = simulate("windmill", a["jobs"], a["wind"])
        m2 = simulate("windmill", a["jobs"], a["wind"])
        self.assertEqual(m1, m2)

    def test_jobs_identical_across_scenarios_same_seed(self):
        base = generate_scenario("steady_wind", seed=7)["jobs"]
        for scenario in SCENARIOS:
            self.assertEqual(generate_scenario(scenario, seed=7)["jobs"], base)

    def test_scenario_character(self):
        steady = generate_scenario("steady_wind")["wind"]
        self.assertAlmostEqual(sum(steady) / len(steady), 9.0, delta=0.5)
        stormy = generate_scenario("stormy")["wind"]
        self.assertTrue(any(w > 16.0 for w in stormy))
        calm = generate_scenario("calm_spells")["wind"]
        self.assertTrue(any(w < 3.0 for w in calm))
        self.assertTrue(any(w > 8.0 for w in calm))
        seasonal = generate_scenario("seasonal")["wind"]
        self.assertLess(min(seasonal), 5.0)
        self.assertGreater(max(seasonal), 12.0)
        variable = generate_scenario("variable")["wind"]
        self.assertGreater(max(variable) - min(variable), 4.0)


if __name__ == "__main__":
    unittest.main()
