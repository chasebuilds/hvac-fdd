"""Text, JSON and CSV outputs. Money stays in whole cents until it is printed."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from hvac_fdd import __version__
from hvac_fdd.analysis import Analysis, Finding, rule_counts
from hvac_fdd.model import POINT_NAMES
from hvac_fdd.policy import THRESHOLD_KEYS
from hvac_fdd.rules import DATA_RULES, REVIEW_RULES, RULES
from hvac_fdd.values import dollars, fixed, money, num, plain

COMPANY = "Synthetic Office Park (fictional)"
NOTE = (f"All data is synthetic: {COMPANY} and its units are invented. This is a review "
        "queue for a facilities technician: each finding lists likely causes to check, not "
        "a conclusion about equipment or anyone who runs it. Rules are modeled on NIST APAR "
        "(Air handler Performance Assessment Rules); this is not APAR and makes no "
        "compliance claim. Energy and cost figures are estimates, not guaranteed savings. "
        "Thresholds are local policy examples.")
DEDUP = ("The headline does not add findings that overlap in time on one unit: for each unit "
         "and 15-minute interval it keeps the largest electricity estimate and the largest gas "
         "estimate among the findings active then. The overlap removed is shown on its own.")
ASSUMPTIONS = (
    "Sensible heat only: 1.08 Btu/h per cfm per degree F (standard air); no humidity or "
    "latent load.",
    "Airflow is the design cfm in units.csv times fan speed (100% when a unit has no speed "
    "point); fan power is the nameplate kW times the cube of speed.",
    "Coil output is proportional to valve position (or stage over two stages): the heating "
    "capacity in MBH and the cooling capacity in tons.",
    "Gas is heat over the heating efficiency in units.csv, at 100,000 Btu a therm; "
    "electricity for cooling is tons times the kW per ton in units.csv.",
    "In a flagged 15-minute interval, each compressor start beyond a quarter of the hourly "
    "limit costs a fixed start_loss_kwh from the policy.",
    "Cost uses the rates.csv row in effect on each interval's local date; no demand charges.",
    "Each finding's cost is rounded half up to the cent once; overlap is removed before the "
    "headline.",
)
LIMITS = (
    "Estimates are sized for review, not measured; a real saving needs metering or "
    "a measurement and verification plan.",
    "Rules read only trended points: a sensor that reads wrong can raise or hide a finding, "
    "which is why the sensor findings (HV004, HV008, HV009) are worth clearing first.",
    "The schedule file is taken as the intended hours; a holiday or event that is not in it "
    "shows up as after-hours running.",
    "Sensor drift compares a unit with its peers; when the peers move together it cannot be "
    "seen, and it says which unit moved against the others, not which reading is right.",
    "Data gaps are reported, never filled; rules skip missing samples and a persistence run "
    "bridges at most one missing sample.",
)


def _round(v: Any) -> Any:
    if isinstance(v, dict):
        return {str(k): _round(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_round(x) for x in v]
    if isinstance(v, float):
        return fixed(v, 2)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def finding_dict(f: Finding, rank: int) -> dict[str, Any]:
    return {"rank": rank, "unit": f.unit, "unit_type": f.unit_type, "rule": f.rule,
            "title": f.title, "point": f.point, "occurrences": f.occurrences,
            "hours": f.hours, "first_seen": f.first, "last_seen": f.last,
            "days": len(f.days), "est_kwh": f.kwh, "est_therms": f.therms,
            "est_cost": dollars(f.cents), "estimated": f.estimated, "text": f.text,
            "likely_causes": list(f.causes), "hours_by_day": f.days}


def findings_csv(an: Analysis) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["rank", "unit", "rule", "severity", "point", "title", "occurrences", "hours",
                "first_seen", "last_seen", "est_kwh", "est_therms", "est_cost", "detail",
                "likely_causes"])
    for k, f in enumerate(an.findings, 1):
        w.writerow([k, f.unit, f.rule, "review", f.point, f.title, f.occurrences,
                    num(f.hours, 2).replace(",", ""), f.first, f.last,
                    num(f.kwh, 1).replace(",", ""), num(f.therms, 1).replace(",", ""),
                    plain(f.cents), f.text, "; ".join(f.causes)])
    for i in an.issues:
        w.writerow(["", i.unit, i.rule, i.severity, i.field, RULES[i.rule].title, 1, "0.00", "",
                    "", "0.0", "0.0", "0.00", f"{i.file} line {i.line}: {i.text}", ""])
    return buf.getvalue()


def to_json(an: Analysis) -> str:
    counts = rule_counts(an)
    t = an.totals
    pol = an.policy
    data: dict[str, Any] = {
        "tool": "hvac-fdd", "version": __version__, "note": NOTE, "site": COMPANY,
        "policy": pol.name,
        "thresholds": {k: getattr(pol, k) for k in THRESHOLD_KEYS},
        "min_minutes": pol.min_minutes,
        "estimates": {"sensible_factor": pol.sensible_factor,
                      "start_loss_kwh": pol.start_loss_kwh, "therm_btu": pol.therm_btu,
                      "assumptions": list(ASSUMPTIONS), "dedup": DEDUP},
        "totals": {**{k: v for k, v in t.items() if not k.startswith("cents")
                      and k != "rule_counts"},
                   "est_cost_sum": dollars(t["cents_sum"]),
                   "est_cost_overlap": dollars(t["cents_overlap"]),
                   "est_cost": dollars(t["cents"])},
        "rules": {r: {"severity": RULES[r].severity, "title": RULES[r].title,
                      "count": counts[r]} for r in RULES},
        "units": [{**{k: v for k, v in u.items() if not k.startswith("cents")},
                   "est_cost_sum": dollars(u["cents_sum"]),
                   "est_cost_overlap": dollars(u["cents_overlap"]),
                   "est_cost": dollars(u["cents"])} for u in an.units],
        "findings": [finding_dict(f, k) for k, f in enumerate(an.findings, 1)],
        "fault_hours_by_day": an.heat,
        "stories": [{k: v for k, v in s.items() if k != "charts"} for s in an.stories],
        "data_issues": [{"file": i.file, "line": i.line, "rule": i.rule, "unit": i.unit,
                         "field": i.field, "text": i.text} for i in an.issues],
    }
    return json.dumps(_round(data), indent=2, ensure_ascii=False) + "\n"


def _table(headers: list[str], rows: list[list[object]]) -> list[str]:
    cells = [[str(c) for c in r] for r in rows]
    widths = [max(len(h), *(len(r[i]) for r in cells)) if cells else len(h)
              for i, h in enumerate(headers)]
    out = ["  ".join(h.ljust(w) for h, w in zip(headers, widths, strict=True)).rstrip()]
    for r in cells:
        out.append("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip())
    return out


def headline(an: Analysis) -> list[str]:
    t = an.totals
    return [
        f"Units: {t['units']} ({t['ahus']} air handlers, {t['rtus']} rooftop units), "
        f"{t['days']} days from {t['start']} to {t['end']}.",
        f"Samples kept: {t['samples']:,} of {t['expected']:,} expected 15-minute samples "
        f"({t['missing']:,} missing); {t['data_issues']} rows had a data-quality error and "
        "were left out.",
        f"Findings to review: {t['findings']} on {t['units_with_findings']} units; fault hours "
        f"(unit-hours with at least one finding): {num(t['fault_hours'], 2)}.",
        f"Estimated cost, deduplicated: {money(t['cents'])} ({num(t['kwh'], 0)} kWh and "
        f"{num(t['therms'], 0)} therms). Sum of findings {money(t['cents_sum'])}, overlap "
        f"removed {money(t['cents_overlap'])} over {num(t['overlap_hours'], 2)} unit-hours. "
        "Estimates, not guaranteed savings.",
    ]


def to_text(an: Analysis) -> str:
    counts = rule_counts(an)
    out = [f"hvac-fdd report, {COMPANY}, hvac-fdd {__version__}", "", *headline(an), "",
           DEDUP, "", "Stories found"]
    if an.stories:
        out += [f"- {s['text']}" for s in an.stories]
    else:
        out.append("- No story found by the story finder.")
    out += ["", "Units"]
    out += _table(["Unit", "Type", "Serves", "Findings", "Fault hours", "Est. kWh",
                   "Est. therms", "Est. cost"],
                  [[u["unit"], u["type"], u["serves"], u["findings"], num(u["fault_hours"], 2),
                    num(u["kwh"], 0), num(u["therms"], 0), money(u["cents"])]
                   for u in an.units])
    out += ["", "Review queue (sorted by estimated cost)"]
    out += _table(["#", "Unit", "Rule", "Point", "Episodes", "Hours", "First seen",
                   "Last seen", "Est. kWh", "Est. therms", "Est. cost"],
                  [[k, f.unit, f.rule, POINT_NAMES[f.point] if f.point else "-", f.occurrences,
                    num(f.hours, 2), f.first, f.last, num(f.kwh, 0), num(f.therms, 0),
                    money(f.cents) if f.estimated else "not estimated"]
                   for k, f in enumerate(an.findings, 1)])
    out += ["", "Likely causes to check"]
    for k, f in enumerate(an.findings, 1):
        out.append(f"{k}. {f.subject}, {f.rule} {f.title}: {f.text}. "
                   f"Check: {'; '.join(f.causes)}.")
    out += ["", "Rules (modeled on NIST APAR, not APAR itself)"]
    out += _table(["Rule", "Title", "Findings"],
                  [[r, RULES[r].title, counts[r]] for r in REVIEW_RULES])
    out += ["", "Data quality"]
    out += _table(["Rule", "Title", "Rows"], [[r, RULES[r].title, counts[r]] for r in DATA_RULES])
    for i in an.issues:
        out.append(f"- {i.file} line {i.line}, {i.rule}: {i.text}")
    out += ["", "Estimate assumptions"] + [f"- {a}" for a in ASSUMPTIONS]
    out += ["", "Limits"] + [f"- {a}" for a in LIMITS]
    out += ["", NOTE, ""]
    return "\n".join(out)
