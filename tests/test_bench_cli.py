"""Slice B tests: SPEC, bench, CLI.

Must pass without windmill.core present (usage/refusal paths) and with it
(core-dependent tests skip if the import fails).
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "bin", "windmill")
BENCH = os.path.join(ROOT, "bench", "bench.py")
RESULTS = os.path.join(ROOT, "bench", "results.json")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    from windmill.core import POLICIES  # noqa: F401

    HAS_CORE = True
except ImportError:
    HAS_CORE = False


def run_cli(*args):
    return subprocess.run(
        [sys.executable, CLI, *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=120,
    )


def run_bench(*args):
    return subprocess.run(
        [sys.executable, BENCH, *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=300,
    )


def load_bench_module():
    spec = importlib.util.spec_from_file_location("windmill_bench", BENCH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestSpec(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "SPEC.md")) as fh:
            cls.spec = fh.read()

    def test_spec_disclaims_ietf(self):
        self.assertIn("NOT an IETF", self.spec)

    def test_spec_covers_model(self):
        for term in (
            "cut_in",
            "rated_wind",
            "storm_wind",
            "reef",
            "millstone",
            "flour store",
            "hybrid",
            "grid",
            "stockout",
        ):
            self.assertIn(term, self.spec.lower(), term)

    def test_spec_covers_abuse_unimplemented(self):
        for term in (
            "forecast gaming",
            "sack splitting",
            "store hoarding",
            "insurance fraud",
            "not implemented",
        ):
            self.assertIn(term, self.spec.lower(), term)

    def test_spec_covers_measurement_and_limits(self):
        for term in ("measurement", "honest limits", "simulation only"):
            self.assertIn(term, self.spec.lower(), term)


class TestCliUsage(unittest.TestCase):
    def test_no_args_is_usage_error(self):
        result = run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("usage", result.stderr.lower())

    def test_unknown_command_is_usage_error(self):
        self.assertEqual(run_cli("frobnicate").returncode, 2)

    def test_unknown_scenario_is_usage_error(self):
        result = run_cli("sim", "--scenario", "hurricane")
        self.assertEqual(result.returncode, 2)

    def test_unknown_policy_is_usage_error(self):
        result = run_cli("sim", "--policy", "solar")
        self.assertEqual(result.returncode, 2)

    def test_unknown_option_is_usage_error(self):
        self.assertEqual(run_cli("demo", "--fast").returncode, 2)

    def test_missing_option_value_is_usage_error(self):
        self.assertEqual(run_cli("sim", "--scenario").returncode, 2)

    def test_help_exits_zero(self):
        result = run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("demo", result.stdout)
        self.assertIn("bench", result.stdout)
        self.assertIn("sim", result.stdout)

    def test_cli_has_shebang(self):
        # Note: no exec-bit assertion here. The API push path strips the
        # executable mode (remote tree shows 100644), so CI checkouts are
        # not executable until the coordinator's mode-fix at integration.
        # Asserting X_OK would make CI red for a transport artefact.
        self.assertTrue(os.path.isfile(CLI))
        with open(CLI) as fh:
            self.assertTrue(fh.readline().startswith("#!"))


class TestBenchHelpers(unittest.TestCase):
    def test_compute_means(self):
        bench = load_bench_module()
        means = bench.compute_means(
            [
                {"policy": "windmill", "completed": 10, "total_cost": 2.0},
                {"policy": "windmill", "completed": 20, "total_cost": 4.0},
            ]
        )
        self.assertEqual(means["completed"], 15.0)
        self.assertEqual(means["total_cost"], 3.0)
        self.assertNotIn("policy", means)

    def test_compute_means_empty(self):
        self.assertEqual(load_bench_module().compute_means([]), {})

    def test_bench_constants(self):
        bench = load_bench_module()
        self.assertEqual(
            bench.SCENARIOS,
            ("steady_wind", "variable", "calm_spells", "stormy", "seasonal"),
        )
        self.assertEqual(bench.SEEDS, (42, 43, 44, 45, 46))


@unittest.skipIf(HAS_CORE, "core present; refusal paths not applicable")
class TestRefusalWithoutCore(unittest.TestCase):
    def test_demo_refuses(self):
        result = run_cli("demo")
        self.assertEqual(result.returncode, 2)
        self.assertIn("refusing", result.stderr.lower())

    def test_sim_refuses(self):
        result = run_cli("sim", "--scenario", "stormy", "--policy", "grid")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout.strip(), "")

    def test_bench_refuses_and_writes_nothing(self):
        before = None
        if os.path.exists(RESULTS):
            with open(RESULTS, "rb") as fh:
                before = fh.read()
        result = run_bench()
        self.assertEqual(result.returncode, 2)
        if before is None:
            self.assertFalse(os.path.exists(RESULTS))
        else:
            with open(RESULTS, "rb") as fh:
                self.assertEqual(fh.read(), before)

    def test_cli_bench_refuses(self):
        self.assertEqual(run_cli("bench").returncode, 2)


@unittest.skipUnless(HAS_CORE, "windmill.core not present")
class TestWithCore(unittest.TestCase):
    def test_demo_prints_summary(self):
        result = run_cli("demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("completed", result.stdout.lower())
        self.assertIn("simulation only", result.stdout.lower())

    def test_sim_prints_metrics_json(self):
        result = run_cli("sim", "--scenario", "steady_wind", "--policy", "grid")
        self.assertEqual(result.returncode, 0, result.stderr)
        metrics = json.loads(result.stdout)
        self.assertEqual(metrics["policy"], "grid")
        for key in ("completed", "total", "total_cost", "stockout_ticks"):
            self.assertIn(key, metrics)

    def test_bench_writes_means(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = os.path.join(tmp, "results.json")
            result = run_bench("--output", output)
            self.assertEqual(result.returncode, 0, result.stderr)
            with open(output) as fh:
                data = json.load(fh)
        self.assertEqual(data["seeds"], [42, 43, 44, 45, 46])
        self.assertEqual(len(data["scenarios"]), 5)
        for scenario in data["scenarios"]:
            for policy in data["policies"]:
                entry = data["means"][scenario][policy]
                self.assertEqual(entry["runs"], 5)
                self.assertIn("completed", entry)

    def test_cli_bench_delegates(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = os.path.join(tmp, "results.json")
            result = run_cli("bench", "--output", output)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(os.path.exists(output))


if __name__ == "__main__":
    unittest.main()
