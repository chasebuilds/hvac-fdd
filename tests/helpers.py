"""A small clean site for the tests: one air handler and one rooftop unit, one Monday.

The default world fires no rule: every sensor moves a little each sample, the fan runs only
inside scheduled hours, valves are closed and the damper sits at minimum. Each builder takes
a function that changes rows, so a test changes one thing and looks for one finding.
"""

import csv
import io
from datetime import datetime, timedelta
from functools import lru_cache

from hvac_fdd.analysis import analyze
from hvac_fdd.loader import load_text
from hvac_fdd.model import AHU_COLUMNS, RTU_COLUMNS
from hvac_fdd.policy import default_policy

POLICY = default_policy()
START = datetime(2026, 1, 5)  # a Monday, standard time
UNITS_CSV = (
    "unit,type,serves,airflow_cfm,fan_kw,cooling_tons,cooling_kw_per_ton,heating_mbh,"
    "heating_efficiency,min_oa_pct,peer_group\n"
    "AHU-T,AHU,Test floor,10000,10,30,1.0,400,0.8,20,\n"
    "RTU-T,RTU,Test room,4000,4,10,1.2,200,0.8,15,\n")
SCHEDULE_CSV = ("unit,effective_from,days,start,end\n"
                "AHU-T,2026-01-01,Mon-Fri,06:00,18:00\n"
                "RTU-T,2026-01-01,Mon-Fri,06:00,18:00\n")
RATES_CSV = "effective_from,electric_per_kwh,gas_per_therm\n2026-01-01,0.10,1.00\n"


@lru_cache(maxsize=8)
def demo_run(seed=None):
    """The demo generated and analyzed once per seed for the whole session."""
    from hvac_fdd import demo

    d = demo.generate(demo.SEED if seed is None else seed)
    return d, analyze(load_text(*d.texts()), POLICY)


def iso(local, offset=-300):
    sign = "-" if offset < 0 else "+"
    hh, mm = divmod(abs(offset), 60)
    return local.strftime("%Y-%m-%dT%H:%M") + f"{sign}{hh:02d}:{mm:02d}"


def occupied(local):
    return local.weekday() < 5 and 6 <= local.hour < 18


def ahu_row(i, local):
    w = 0.1 * (i % 2)
    if occupied(local):
        return {"oat": 70 + w, "rat": 72 - w, "mat": 71.6 + w, "sat": 55 + w, "sat_sp": 55,
                "htg_valve": 0, "clg_valve": 0, "oa_damper": 20, "fan_status": 1,
                "fan_speed": 60}
    return {"oat": 45 + w, "rat": 68 - w, "mat": 66 + w, "sat": 66 - w, "sat_sp": 55,
            "htg_valve": 0, "clg_valve": 0, "oa_damper": 0, "fan_status": 0, "fan_speed": 0}


def rtu_row(i, local):
    w = 0.1 * (i % 2)
    on = occupied(local)
    return {"oat": 70 + w, "rat": 72 - w, "sat": 73 + w, "fan_status": 1 if on else 0,
            "comp_stage": 0, "comp_starts": 0, "heat_stage": 0}


def fmt(v):
    if isinstance(v, float):
        return f"{v:.1f}"
    return str(v)


def trend(kind="AHU", days=1, fn=None, start=START, offset=-300, step=15):
    """Trend CSV text. fn(i, local, row) may change row in place, or return False to drop
    the sample."""
    cols = AHU_COLUMNS if kind == "AHU" else RTU_COLUMNS
    base = ahu_row if kind == "AHU" else rtu_row
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols)
    for i in range(days * 24 * 60 // step):
        local = start + timedelta(minutes=step * i)
        row = base(i, local)
        if fn and fn(i, local, row) is False:
            continue
        w.writerow([iso(local, offset)] + [fmt(row[c]) for c in cols[1:]])
    return buf.getvalue()


def texts(ahu=None, rtu=None, units=UNITS_CSV, schedule=SCHEDULE_CSV, rates=RATES_CSV,
          days=1, trends=None):
    t = {"AHU-T": trend("AHU", days, ahu), "RTU-T": trend("RTU", days, rtu)}
    if trends:
        t.update(trends)
    return units, schedule, rates, t


def load(**kw):
    return load_text(*texts(**kw))


def run(policy=POLICY, **kw):
    return analyze(load(**kw), policy)


def found(policy=POLICY, **kw):
    """(unit, rule, point) of every finding, plus data-quality rules."""
    an = run(policy, **kw)
    return {(f.unit, f.rule, f.point) for f in an.findings} | {
        (i.unit, i.rule, "") for i in an.inputs.issues}


def rules_of(policy=POLICY, **kw):
    return sorted({r for _, r, _ in found(policy, **kw)})


def finding(an, unit, rule, point=""):
    return next(f for f in an.findings if (f.unit, f.rule, f.point) == (unit, rule, point))


def window(h0, m0, h1, m1):
    """True between two local clock times on any day."""
    def inside(local):
        m = local.hour * 60 + local.minute
        return h0 * 60 + m0 <= m < h1 * 60 + m1
    return inside


def set_in(h0, m0, h1, m1, **values):
    """A row function setting values between two clock times."""
    inside = window(h0, m0, h1, m1)

    def fn(i, local, row):
        if inside(local):
            row.update(values)
    return fn


def policy(**kw):
    p = default_policy()
    mm = kw.pop("min_minutes", None)
    from dataclasses import replace

    p = replace(p, **kw)
    if mm:
        p = replace(p, min_minutes={**p.min_minutes, **mm})
    return p


PEER_UNITS = (
    "unit,type,serves,airflow_cfm,fan_kw,cooling_tons,cooling_kw_per_ton,heating_mbh,"
    "heating_efficiency,min_oa_pct,peer_group\n"
    + "".join(f"AHU-{c},AHU,Floor {c},10000,10,30,1.0,400,0.8,20,tower\n" for c in "ABCD"))
PEER_SCHEDULE = "unit,effective_from,days,start,end\n" + "".join(
    f"AHU-{c},2026-01-01,Mon-Fri,06:00,18:00\n" for c in "ABCD")


def peer_texts(days=42, drift=None, offsets=None):
    """Four peer air handlers over six weeks. drift(day_index) adds to AHU-D return air."""
    offsets = offsets or {"A": 0.0, "B": 0.6, "C": -0.4, "D": 0.3}
    out = {}
    for c in "ABCD":
        def fn(i, local, row, c=c):
            day = (local - START).days
            row["rat"] = row["rat"] + offsets[c] + 0.1 * ((i // 4 + day) % 3)
            if c == "D" and drift:
                row["rat"] += drift(day)
        out[f"AHU-{c}"] = trend("AHU", days, fn)
    return PEER_UNITS, PEER_SCHEDULE, RATES_CSV, out
