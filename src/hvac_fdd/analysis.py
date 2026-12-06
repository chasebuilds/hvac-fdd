"""Findings, totals without double counting, fault hours by day, unit summaries and stories.

A finding is one rule on one unit (and one sensor, for the sensor rules), with every
qualifying episode: occurrences, hours, first and last seen. Its energy is the sum of its
intervals. The headline total does not add findings that overlap in time on one unit: for
each unit and 15-minute interval, it keeps the largest electricity estimate and the largest
gas estimate among the findings active then, and the overlap removed is shown on its own.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from hvac_fdd.detect import Hit, UnitView, detect
from hvac_fdd.energy import dollars_of, rate_on
from hvac_fdd.model import POINT_NAMES, STEP, Inputs, local_of, stamp
from hvac_fdd.policy import Policy
from hvac_fdd.rules import ESTIMATED, REVIEW_RULES, RULES
from hvac_fdd.values import hours, num, to_cents


@dataclass
class Finding:
    unit: str
    unit_type: str
    rule: str
    point: str
    occurrences: int
    intervals: int
    first: str
    last: str
    first_day: date
    last_day: date
    days: dict[date, float]
    kwh: float
    therms: float
    cents: int
    text: str
    causes: tuple[str, ...]
    estimated: bool

    @property
    def hours(self) -> float:
        return hours(self.intervals)

    @property
    def title(self) -> str:
        return RULES[self.rule].title

    @property
    def subject(self) -> str:
        return f"{self.unit} {POINT_NAMES[self.point]}" if self.point else self.unit


@dataclass
class Analysis:
    inputs: Inputs
    policy: Policy
    findings: list[Finding]
    hits: list[Hit]
    views: dict[str, UnitView]
    drift: dict[str, dict]
    totals: dict[str, Any]
    units: list[dict[str, Any]]
    heat: dict[str, dict[date, float]]
    matrix: dict[str, dict[str, float]]
    stories: list[dict[str, Any]] = field(default_factory=list)

    @property
    def issues(self) -> list:
        return self.inputs.issues


def describe(h: Hit, pol: Policy, n_eps: int) -> str:
    """One plain sentence on what was seen, from the hit and the policy."""
    ep = f"{n_eps} episode{'s' if n_eps != 1 else ''}"
    r = h.rule
    if r == "HV001":
        return (f"heating and cooling both on (each valve or stage above "
                f"{num(pol.valve_open_pct, 0)}%) for at least "
                f"{num(pol.min_minutes[r], 0)} minutes, {ep}")
    if r == "HV002":
        return (f"mechanical cooling running with outdoor air below "
                f"{num(pol.econ_high_limit_f, 0)} F and cooler than return air, damper under "
                f"{num(pol.econ_open_pct, 0)}% open, {ep}")
    if r == "HV003":
        return (f"outdoor air damper more than {num(pol.excess_damper_pct, 0)} points above "
                f"its minimum while heating, or while cooling with outdoor air warmer than "
                f"return air or above {num(pol.econ_high_limit_f, 0)} F, {ep}")
    if r == "HV004":
        return (f"mixed air more than {num(pol.mat_tolerance_f)} F outside the range between "
                f"outdoor and return air, {ep}")
    if r == "HV005":
        return (f"supply air more than {num(pol.sat_tolerance_f, 0)} F from its setpoint for "
                f"at least {num(pol.min_minutes[r], 0)} minutes, {ep}")
    if r == "HV006":
        return (f"fan running outside scheduled hours (after a {num(pol.warmup_minutes, 0)}"
                f"-minute early start and a {num(pol.cooldown_minutes, 0)}-minute run-on "
                f"allowance), {ep}")
    if r == "HV007":
        peak = h.detail.get("max_starts_per_hour", 0)
        return (f"more than {num(pol.max_starts_per_hour, 0)} compressor starts in a rolling "
                f"hour for at least {num(pol.min_minutes[r], 0)} minutes, up to "
                f"{num(float(peak), 0)} starts an hour, {ep}")
    if r == "HV008":
        return (f"{POINT_NAMES[h.point]} held at {h.detail.get('value')} F for at least "
                f"{num(pol.min_minutes[r] / 60, 0)} hours, {ep}")
    if r == "HV009":
        b, x = float(h.detail["baseline_f"]), float(h.detail["latest_f"])
        return (f"return air offset from the peer median moved from {num(b)} F to {num(x)} F, "
                f"beyond {num(pol.drift_limit_f)} F for at least {pol.drift_min_days} days "
                f"with data, {ep}")
    gap_h = sum(len(e) for e in h.episodes) * STEP / 60
    return (f"{num(gap_h)} hours of trend missing in gaps of at least "
            f"{num(pol.gap_minutes, 0)} minutes, {ep}")


def analyze(inp: Inputs, pol: Policy) -> Analysis:
    hits, views, drift = detect(inp, pol)
    findings: list[Finding] = []
    unit_energy: dict[str, dict[int, list[tuple[float, float]]]] = {}
    union: dict[str, set[int]] = {}
    offsets: dict[str, dict[int, int]] = {}
    for h in hits:
        unit = inp.units[h.unit]
        times = h.times
        offs = h.offsets
        days: Counter[date] = Counter(local_of(t, offs[t]).date() for t in times)
        dollars = 0.0
        kwh = therms = 0.0
        for t, (k, g) in sorted(h.energy.items()):
            kwh += k
            therms += g
            dollars += dollars_of(k, g, rate_on(inp.rates, local_of(t, offs[t]).date()))
            unit_energy.setdefault(h.unit, {}).setdefault(t, []).append((k, g))
        union.setdefault(h.unit, set()).update(times)
        offsets.setdefault(h.unit, {}).update(offs)
        first, last = times[0], times[-1]
        findings.append(Finding(
            h.unit, unit.type, h.rule, h.point, len(h.episodes), len(times),
            stamp(first, offs[first]), stamp(last, offs[last]),
            local_of(first, offs[first]).date(), local_of(last, offs[last]).date(),
            {d: hours(n) for d, n in sorted(days.items())}, kwh, therms, to_cents(dollars),
            describe(h, pol, len(h.episodes)), RULES[h.rule].causes, h.rule in ESTIMATED))
    findings.sort(key=lambda f: (-f.cents, -f.intervals, f.unit, f.rule, f.point))

    # overlap: intervals on one unit where two or more findings carry an estimate
    over_k: dict[str, float] = {}
    over_g: dict[str, float] = {}
    over_d: dict[str, float] = {}
    over_n: dict[str, int] = {}
    for u, per in unit_energy.items():
        for t, es in per.items():
            if len(es) < 2:
                continue
            k = sum(e[0] for e in es) - max(e[0] for e in es)
            g = sum(e[1] for e in es) - max(e[1] for e in es)
            r = rate_on(inp.rates, local_of(t, offsets[u][t]).date())
            over_k[u] = over_k.get(u, 0.0) + k
            over_g[u] = over_g.get(u, 0.0) + g
            over_d[u] = over_d.get(u, 0.0) + dollars_of(k, g, r)
            over_n[u] = over_n.get(u, 0) + 1

    heat: dict[str, dict[date, float]] = {}
    for u in inp.units:
        c: Counter[date] = Counter(local_of(t, offsets[u][t]).date() for t in union.get(u, ()))
        heat[u] = {d: hours(n) for d, n in sorted(c.items())}

    matrix: dict[str, dict[str, float]] = {u: {r: 0.0 for r in REVIEW_RULES} for u in inp.units}
    for f in findings:
        matrix[f.unit][f.rule] += f.hours

    present = [s.t for ss in inp.trends.values() for s in ss]
    start_t, end_t = (min(present), max(present)) if present else (0, 0)
    expected = (end_t - start_t) // STEP + 1 if present else 0
    units_rows = []
    for u, unit in inp.units.items():
        fs = [f for f in findings if f.unit == u]
        sum_c = sum(f.cents for f in fs)
        oc = to_cents(over_d.get(u, 0.0))
        units_rows.append({
            "unit": u, "type": unit.type, "serves": unit.serves,
            "samples": len(inp.trends[u]), "expected": expected,
            "missing": expected - len(inp.trends[u]),
            "rows_left_out": sum(1 for i in inp.issues if i.unit == u),
            "findings": len(fs), "fault_hours": hours(len(union.get(u, ()))),
            "fault_days": len(heat[u]),
            "kwh": sum(f.kwh for f in fs) - over_k.get(u, 0.0),
            "therms": sum(f.therms for f in fs) - over_g.get(u, 0.0),
            "cents_sum": sum_c, "cents_overlap": oc, "cents": sum_c - oc,
            "overlap_hours": hours(over_n.get(u, 0)),
        })
    units_rows.sort(key=lambda r: (-r["cents"], r["unit"]))

    all_days = sorted({s.day for ss in inp.trends.values() for s in ss})
    sum_c = sum(f.cents for f in findings)
    over_c = sum(r["cents_overlap"] for r in units_rows)
    counts = rule_counts_of(findings, inp)
    totals: dict[str, Any] = {
        "units": len(inp.units),
        "ahus": sum(1 for u in inp.units.values() if u.type == "AHU"),
        "rtus": sum(1 for u in inp.units.values() if u.type == "RTU"),
        "start": all_days[0].isoformat() if all_days else "",
        "end": all_days[-1].isoformat() if all_days else "",
        "days": len(all_days),
        "rows_read": sum(inp.rows_read.values()),
        "samples": sum(len(ss) for ss in inp.trends.values()),
        "expected": expected * len(inp.units),
        "missing": expected * len(inp.units) - sum(len(ss) for ss in inp.trends.values()),
        "data_issues": len(inp.issues),
        "findings": len(findings),
        "findings_estimated": sum(1 for f in findings if f.cents or f.kwh or f.therms),
        "units_with_findings": len({f.unit for f in findings}),
        "fault_hours": sum(r["fault_hours"] for r in units_rows),
        "finding_hours": sum(f.hours for f in findings),
        "kwh_sum": sum(f.kwh for f in findings),
        "therms_sum": sum(f.therms for f in findings),
        "kwh": sum(f.kwh for f in findings) - sum(over_k.values()),
        "therms": sum(f.therms for f in findings) - sum(over_g.values()),
        "kwh_overlap": sum(over_k.values()), "therms_overlap": sum(over_g.values()),
        "cents_sum": sum_c, "cents_overlap": over_c, "cents": sum_c - over_c,
        "overlap_hours": sum(r["overlap_hours"] for r in units_rows),
        "rule_counts": counts,
    }
    an = Analysis(inp, pol, findings, hits, views, drift, totals, units_rows, heat, matrix)
    from hvac_fdd.story import find_stories

    an.stories = find_stories(an)
    return an


def rule_counts_of(findings: list[Finding], inp: Inputs) -> dict[str, int]:
    c = Counter(f.rule for f in findings) + Counter(i.rule for i in inp.issues)
    return {r: c.get(r, 0) for r in RULES}


def rule_counts(an: Analysis) -> dict[str, int]:
    return an.totals["rule_counts"]
