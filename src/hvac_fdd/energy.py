"""Simple energy estimates for one 15-minute interval of a finding, and their cost.

These are estimates from nameplate values in units.csv and the trended valve, damper and fan
positions, with stated simplifications: sensible heat only (1.08 x cfm x degrees F), airflow
proportional to fan speed, fan power by the cube of speed, coil output proportional to valve
position, heating efficiency and cooling kW per ton taken as constant. They size a problem
for review; they are not a measurement and not a guaranteed saving.
"""

from __future__ import annotations

from datetime import date

from hvac_fdd.model import STEP, Rate, Sample, Unit
from hvac_fdd.policy import Policy

H = STEP / 60  # hours in one interval
STAGES = 2  # rooftop units are taken as two-stage for cooling and heating


def _cfm(unit: Unit, s: Sample) -> float:
    speed = s.v.get("fan_speed")
    return unit.airflow_cfm * (100.0 if speed is None else speed) / 100


def _gas(unit: Unit, btuh: float, pol: Policy) -> float:
    return max(btuh, 0.0) * H / (pol.therm_btu * unit.heating_efficiency)


def _cool_kwh(unit: Unit, btuh: float) -> float:
    return max(btuh, 0.0) * H * unit.cooling_kw_per_ton / 12000


def _coil(unit: Unit, s: Sample) -> tuple[float, float]:
    """Heating Btu/h and cooling Btu/h the valves or stages show."""
    if unit.type == "AHU":
        htg = (s.v.get("htg_valve") or 0) / 100
        clg = (s.v.get("clg_valve") or 0) / 100
    else:
        htg = min((s.v.get("heat_stage") or 0) / STAGES, 1.0)
        clg = min((s.v.get("comp_stage") or 0) / STAGES, 1.0)
    return htg * unit.heating_mbh * 1000, clg * unit.cooling_tons * 12000


def interval_energy(rule: str, unit: Unit, samples: list[Sample], i: int,
                    pol: Policy) -> tuple[float, float]:
    """(kWh, therms) for one marked interval of a rule; (0, 0) where the rule has no
    estimate."""
    s = samples[i]
    v = s.v
    k = pol.sensible_factor
    if rule == "HV001":
        if unit.type == "AHU":
            share = min(v.get("htg_valve") or 0, v.get("clg_valve") or 0) / 100
        else:
            share = min(v.get("heat_stage") or 0, v.get("comp_stage") or 0) / STAGES
        return (_cool_kwh(unit, share * unit.cooling_tons * 12000),
                _gas(unit, share * unit.heating_mbh * 1000, pol))
    if rule == "HV002":
        oat, rat, damper = v["oat"], v["rat"], v["oa_damper"]
        missed = k * _cfm(unit, s) * (1 - damper / 100) * (rat - oat)  # type: ignore[operator]
        _, cooling = _coil(unit, s)
        return _cool_kwh(unit, min(missed, cooling)), 0.0
    if rule == "HV003":
        oat, rat, damper = v["oat"], v["rat"], v["oa_damper"]
        excess = max(damper - unit.min_oa_pct, 0.0) / 100  # type: ignore[operator]
        load = k * _cfm(unit, s) * excess * abs(rat - oat)  # type: ignore[operator]
        if oat < rat:  # type: ignore[operator]
            return 0.0, _gas(unit, load, pol)
        return _cool_kwh(unit, load), 0.0
    if rule == "HV005":
        sat, sp = v["sat"], v["sat_sp"]
        heating, cooling = _coil(unit, s)
        if sat < sp and cooling > 0:  # type: ignore[operator]
            return _cool_kwh(unit, k * _cfm(unit, s) * (sp - sat)), 0.0  # type: ignore
        if sat > sp and heating > 0:  # type: ignore[operator]
            return 0.0, _gas(unit, k * _cfm(unit, s) * (sat - sp), pol)  # type: ignore
        return 0.0, 0.0
    if rule == "HV006":
        speed = v.get("fan_speed")
        fan = unit.fan_kw * ((100.0 if speed is None else speed) / 100) ** 3 * H
        heating, cooling = _coil(unit, s)
        return fan + _cool_kwh(unit, cooling), _gas(unit, heating, pol)
    if rule == "HV007":
        extra = max((v.get("comp_starts") or 0) - pol.max_starts_per_hour * STEP / 60, 0.0)
        return extra * pol.start_loss_kwh, 0.0
    return 0.0, 0.0


def rate_on(rates: list[Rate], day: date) -> Rate:
    """The rate in effect on a day; before the first row, the first row."""
    cur = rates[0]
    for r in rates:
        if r.effective_from <= day:
            cur = r
    return cur


def dollars_of(kwh: float, therms: float, rate: Rate) -> float:
    return kwh * rate.electric_per_kwh + therms * rate.gas_per_therm
