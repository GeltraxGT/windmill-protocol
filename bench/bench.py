#!/usr/bin/env python3
"""Benchmark the Windmill Protocol core.

Runs every scenario x every policy x seeds 42..46 against the real
``windmill.core`` simulation and writes means per scenario/policy to
``bench/results.json``.

If the core is absent this refuses (exit 2) and writes nothing: benchmark
numbers are never fabricated (SPEC.md section 11, rule 5).
"""

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

SCENARIOS = ("steady_wind", "variable", "calm_spells", "stormy", "seasonal")
SEEDS = tuple(range(42, 47))
DEFAULT_OUTPUT = os.path.join(ROOT, "bench", "results.json")


class CoreAbsentError(RuntimeError):
    """Raised when windmill.core cannot be imported."""


def load_core():
    """Import the real simulation core, or raise CoreAbsentError."""
    try:
        from windmill.core import POLICIES, generate_scenario, simulate
    except ImportError as exc:
        raise CoreAbsentError(
            "windmill.core is not available (%s); refusing to fabricate "
            "benchmark results" % exc
        ) from exc
    return generate_scenario, simulate, POLICIES


def compute_means(runs):
    """Mean of every numeric metric across a list of metrics dicts."""
    if not runs:
        return {}
    keys = [
        key
        for key, value in runs[0].items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    ]
    return {
        key: sum(float(run[key]) for run in runs) / len(runs) for key in keys
    }


def run_benchmark(generate_scenario, simulate, policies,
                  scenarios=SCENARIOS, seeds=SEEDS):
    """Run all scenarios x policies x seeds; return the results dict."""
    results = {}
    for scenario in scenarios:
        results[scenario] = {}
        # Generate each seed's scenario once so every policy sees
        # identical jobs and wind (SPEC.md section 11, rule 1).
        generated = [generate_scenario(scenario, seed=seed) for seed in seeds]
        for policy in policies:
            runs = [
                simulate(policy, data["jobs"], data["wind"])
                for data in generated
            ]
            entry = compute_means(runs)
            entry["runs"] = len(runs)
            results[scenario][policy] = entry
    return {
        "scenarios": list(scenarios),
        "policies": list(policies),
        "seeds": list(seeds),
        "means": results,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="bench.py",
        description="Run the Windmill Protocol benchmark against the real core.",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help="where to write results JSON (default: bench/results.json)",
    )
    args = parser.parse_args(argv)

    try:
        generate_scenario, simulate, policies = load_core()
    except CoreAbsentError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2

    try:
        results = run_benchmark(generate_scenario, simulate, policies)
        output_dir = os.path.dirname(os.path.abspath(args.output))
        os.makedirs(output_dir, exist_ok=True)
        with open(args.output, "w") as fh:
            json.dump(results, fh, indent=2, sort_keys=True)
            fh.write("\n")
    except Exception as exc:  # real failure, not a refusal
        print("error: benchmark failed: %s" % exc, file=sys.stderr)
        return 1

    print(
        "wrote %s (%d scenarios x %d policies x %d seeds)"
        % (args.output, len(SCENARIOS), len(policies), len(SEEDS))
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
