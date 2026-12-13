"""Windmill Protocol: energy-harvesting compute (simulation only)."""

from .core import (
    POLICIES,
    SCENARIOS,
    Job,
    WindmillConfig,
    generate_scenario,
    simulate,
    wind_power,
)

__all__ = [
    "POLICIES",
    "SCENARIOS",
    "Job",
    "WindmillConfig",
    "generate_scenario",
    "simulate",
    "wind_power",
]
