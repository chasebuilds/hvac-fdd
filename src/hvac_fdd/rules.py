"""Rule catalogue: what each rule flags, which units it reads, how energy is estimated, and
the likely causes a technician can check. The HV rules are modeled on NIST APAR (Air handler
Performance Assessment Rules); they are not APAR itself and claim no compliance with it."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    id: str
    severity: str  # "review" for HV rules, "error" for data-quality rules
    title: str
    applies: tuple[str, ...]  # unit types
    estimate: str  # how energy is estimated, or why it is not
    causes: tuple[str, ...] = ()


HV = (
    Rule("HV001", "review", "Simultaneous heating and cooling", ("AHU", "RTU"),
         "the overlap of the two coils: the smaller valve (or stage) share times the heating "
         "capacity as gas and times the cooling capacity as electricity",
         ("heating and cooling control loops overlap with no deadband",
          "a valve that leaks by or an actuator that does not close fully",
          "a supply air setpoint changed by hand while the other loop is still active")),
    Rule("HV002", "review", "Economizer should be open but is not", ("AHU",),
         "free cooling missed: airflow times the closed share of the damper times the return "
         "less outdoor temperature, capped at the cooling the valve shows, as electricity",
         ("outdoor air damper actuator or linkage stuck",
          "economizer disabled or its changeover setpoint set too low",
          "outdoor air temperature sensor reading high")),
    Rule("HV003", "review", "Economizer open when it should be at minimum", ("AHU",),
         "the outdoor air above the minimum position, times airflow and the outdoor to return "
         "temperature difference: gas when heating, electricity when cooling",
         ("outdoor air damper stuck partly open or its linkage slipped",
          "minimum outdoor air position set higher than the design",
          "economizer changeover setpoint or outdoor air sensor reading wrong")),
    Rule("HV004", "review", "Mixed air temperature outside outdoor and return bounds", ("AHU",),
         "not estimated: a sensor or damper problem to fix before trusting other rules",
         ("mixed air sensor out of calibration, badly placed or stratified air",
          "return or outdoor air sensor reading wrong",
          "damper position not what the BAS reports")),
    Rule("HV005", "review", "Supply air temperature persistently off setpoint", ("AHU",),
         "overcooling below setpoint as electricity, overheating above it as gas, from "
         "airflow and the distance from setpoint; a shortfall with the valve wide open is not "
         "costed",
         ("control loop poorly tuned or valve actuator failed",
          "coil capacity short on extreme days, or a coil or strainer fouled",
          "chilled or hot water supply temperature not what the sequence expects")),
    Rule("HV006", "review", "Fan running outside scheduled hours", ("AHU", "RTU"),
         "fan power by the cube of speed, plus the heating and cooling the valves or stages "
         "show while running",
         ("a schedule change that was never loaded in the BAS",
          "an operator override left in hand",
          "night setback or low limit setpoints set too close to occupied setpoints")),
    Rule("HV007", "review", "Compressor short cycling", ("RTU",),
         "a fixed loss per compressor start in a flagged interval beyond a quarter of the "
         "hourly limit, from the policy",
         ("thermostat or staging differential set too narrow",
          "unit oversized for the load at part load",
          "low refrigerant charge or a pressure switch tripping")),
    Rule("HV008", "review", "Sensor flatline", ("AHU", "RTU"),
         "not estimated: a reading that does not change cannot be trusted",
         ("sensor failed or disconnected with the last value held",
          "BAS point overridden to a fixed value",
          "controller or trend collection stuck")),
    Rule("HV009", "review", "Sensor drift against peer units", ("AHU", "RTU"),
         "not estimated: a drifting sensor moves every decision that reads it",
         ("sensor drifting out of calibration",
          "sensor moved, or a damaged or loose wire",
          "a real change in the space served, worth checking against a reference")),
    Rule("HV010", "review", "Trend data gap", ("AHU", "RTU"),
         "not estimated: no data, nothing measured",
         ("controller or network offline", "trend log full or collection paused",
          "BAS server restarted or the export window missed")),
)
DQ = (
    Rule("DQ001", "error", "Unreadable timestamp (not ISO 8601 with a UTC offset, or not on "
         "a 15-minute step)", ("AHU", "RTU"), "row left out"),
    Rule("DQ002", "error", "Unreadable value (not a number, a status other than 0 or 1, a "
         "percent outside 0 to 100, or a temperature outside -40 to 150 F)", ("AHU", "RTU"),
         "row left out"),
    Rule("DQ003", "error", "Duplicate timestamp (the same instant twice; the later row)",
         ("AHU", "RTU"), "row left out"),
)
RULES = {r.id: r for r in HV + DQ}
REVIEW_RULES = tuple(r.id for r in HV)
DATA_RULES = tuple(r.id for r in DQ)
ESTIMATED = ("HV001", "HV002", "HV003", "HV005", "HV006", "HV007")
