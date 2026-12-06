"""Thresholds, persistence and estimate settings, read from a small TOML file.

Every number here is a local example to tune, not a standard. The rules are modeled on NIST
APAR (Air handler Performance Assessment Rules); the values are not copied from it.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

POLICY_TOML = """\
# hvac-fdd policy. Every value is a local example to tune, not a standard.
name = "Example policy (local thresholds, not a standard)"

[thresholds]
settle_minutes = 30            # ignore this long after a fan start
valve_open_pct = 5             # HV001: both valves above this
econ_high_limit_f = 65         # HV002/HV003: economizer allowed below this outdoor air temp
econ_delta_f = 2               # outdoor air must be this much cooler (or warmer) than return
econ_cooling_valve_pct = 10    # HV002: mechanical cooling running above this
econ_open_pct = 80             # HV002: damper should be at least this open
excess_damper_pct = 15         # HV003: damper above minimum outdoor air plus this
heating_valve_pct = 10         # HV003: heating running above this
mat_min_spread_f = 6           # HV004: only when outdoor and return differ by this much
mat_tolerance_f = 2.5          # HV004: allowed reading outside the bounds
sat_tolerance_f = 3            # HV005: allowed distance from setpoint
warmup_minutes = 120           # HV006: early start allowed before scheduled hours
cooldown_minutes = 30          # HV006: run-on allowed after scheduled hours
max_starts_per_hour = 4        # HV007: compressor starts in any rolling hour
flatline_points = ["oat", "rat", "mat", "sat"]
drift_baseline_days = 14       # HV009: first days that set each unit's normal offset
drift_window_days = 7          # HV009: rolling window of daily offsets
drift_limit_f = 2.0            # HV009: change in offset from the peer median
drift_min_days = 5             # HV009: flagged days in a row
drift_min_samples = 8          # HV009: matched samples for a day to count
gap_minutes = 60               # HV010: missing trend time to report

[min_minutes]                  # persistence: shortest episode that becomes a finding
HV001 = 60
HV002 = 60
HV003 = 60
HV004 = 60
HV005 = 120
HV006 = 60
HV007 = 90
HV008 = 360

[estimates]
sensible_factor = 1.08         # Btu/h per cfm per degree F, standard air
start_loss_kwh = 0.25          # electricity lost per compressor start above the limit
therm_btu = 100000

[story]
min_days = 5                   # a story needs this many days with the finding
quiet_days = 14                # and must start after this many days of the trend
cold_f = 45                    # cold hours for the before and after comparison
"""

RULE_IDS = ("HV001", "HV002", "HV003", "HV004", "HV005", "HV006", "HV007", "HV008")
POINTS = ("oat", "rat", "mat", "sat")


class PolicyError(ValueError):
    pass


@dataclass(frozen=True)
class Policy:
    name: str = "Example policy (local thresholds, not a standard)"
    settle_minutes: float = 30
    valve_open_pct: float = 5
    econ_high_limit_f: float = 65
    econ_delta_f: float = 2
    econ_cooling_valve_pct: float = 10
    econ_open_pct: float = 80
    excess_damper_pct: float = 15
    heating_valve_pct: float = 10
    mat_min_spread_f: float = 6
    mat_tolerance_f: float = 2.5
    sat_tolerance_f: float = 3
    warmup_minutes: float = 120
    cooldown_minutes: float = 30
    max_starts_per_hour: float = 4
    flatline_points: tuple[str, ...] = POINTS
    drift_baseline_days: int = 14
    drift_window_days: int = 7
    drift_limit_f: float = 2.0
    drift_min_days: int = 5
    drift_min_samples: int = 8
    gap_minutes: float = 60
    min_minutes: dict[str, float] = field(default_factory=lambda: {
        "HV001": 60, "HV002": 60, "HV003": 60, "HV004": 60, "HV005": 120, "HV006": 60,
        "HV007": 90, "HV008": 360})
    sensible_factor: float = 1.08
    start_loss_kwh: float = 0.25
    therm_btu: float = 100000
    story_min_days: int = 5
    story_quiet_days: int = 14
    story_cold_f: float = 45


THRESHOLD_KEYS = ("settle_minutes", "valve_open_pct", "econ_high_limit_f", "econ_delta_f",
                  "econ_cooling_valve_pct", "econ_open_pct", "excess_damper_pct",
                  "heating_valve_pct", "mat_min_spread_f", "mat_tolerance_f", "sat_tolerance_f",
                  "warmup_minutes", "cooldown_minutes", "max_starts_per_hour",
                  "drift_baseline_days", "drift_window_days", "drift_limit_f",
                  "drift_min_days", "drift_min_samples", "gap_minutes")
INT_KEYS = {"drift_baseline_days", "drift_window_days", "drift_min_days", "drift_min_samples"}


def _number(where: str, v: Any, positive: bool = True) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise PolicyError(f"{where}: expected a number, got {v!r}")
    if v < 0 or (positive and v == 0):
        raise PolicyError(f"{where}: must be above zero, got {v!r}")
    return float(v)


def parse_policy(text: str) -> Policy:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise PolicyError(f"policy is not valid TOML: {e}") from e
    known = {"name", "thresholds", "min_minutes", "estimates", "story"}
    extra = set(data) - known
    if extra:
        raise PolicyError(f"unknown policy key: {sorted(extra)[0]}")
    kw: dict[str, Any] = {}
    if "name" in data:
        if not isinstance(data["name"], str) or not data["name"].strip():
            raise PolicyError("name: expected text")
        kw["name"] = data["name"]
    th = data.get("thresholds", {})
    for k, v in th.items():
        if k == "flatline_points":
            if not isinstance(v, list) or any(p not in POINTS for p in v):
                raise PolicyError(f"thresholds.flatline_points: use any of {list(POINTS)}")
            kw[k] = tuple(v)
            continue
        if k not in THRESHOLD_KEYS:
            raise PolicyError(f"unknown threshold: {k}")
        n = _number(f"thresholds.{k}", v, positive=k not in ("settle_minutes",
                                                              "cooldown_minutes",
                                                              "warmup_minutes"))
        if k in INT_KEYS:
            if n != int(n):
                raise PolicyError(f"thresholds.{k}: expected a whole number")
            kw[k] = int(n)
        else:
            kw[k] = n
    if "min_minutes" in data:
        mm = dict(Policy().min_minutes)
        for k, v in data["min_minutes"].items():
            if k not in RULE_IDS:
                raise PolicyError(f"min_minutes: unknown rule {k}")
            mm[k] = _number(f"min_minutes.{k}", v)
        kw["min_minutes"] = mm
    est = data.get("estimates", {})
    for k in est:
        if k not in ("sensible_factor", "start_loss_kwh", "therm_btu"):
            raise PolicyError(f"unknown estimate setting: {k}")
        kw[k] = _number(f"estimates.{k}", est[k], positive=k != "start_loss_kwh")
    st = data.get("story", {})
    for k, v in st.items():
        name = {"min_days": "story_min_days", "quiet_days": "story_quiet_days",
                "cold_f": "story_cold_f"}.get(k)
        if not name:
            raise PolicyError(f"unknown story setting: {k}")
        if name == "story_cold_f":
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise PolicyError(f"story.{k}: expected a number")
            kw[name] = float(v)
        else:
            n = _number(f"story.{k}", v, positive=k == "min_days")
            if n != int(n):
                raise PolicyError(f"story.{k}: expected a whole number")
            kw[name] = int(n)
    return Policy(**kw)


def default_policy() -> Policy:
    return parse_policy(POLICY_TOML)


def load_policy(path: str | Path | None) -> Policy:
    if path is None:
        return default_policy()
    p = Path(path)
    if not p.is_file():
        raise PolicyError(f"policy file not found: {p}")
    return parse_policy(p.read_text(encoding="utf-8"))
