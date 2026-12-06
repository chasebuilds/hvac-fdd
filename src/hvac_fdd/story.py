"""Story finder: the findings that start partway through the trend and keep coming back.

Nothing here names a unit, a date or a cause. A story is the finding on a unit with the most
days, among findings that are first seen after the first story_quiet_days days and show on at
least story_min_days days. The sentence is built from what the data shows: when it started,
on how many of the following running days it shows (rarely all of them), the estimate, a
before and after comparison or schedule check that fits the rule, and the rule's likely
causes to check. Each story also carries the series for its small multiples.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from hvac_fdd.detect import UnitView, starts_last_hour
from hvac_fdd.model import POINT_NAMES
from hvac_fdd.schedule import Schedule
from hvac_fdd.values import money, num

if TYPE_CHECKING:
    from hvac_fdd.analysis import Analysis, Finding

CONTEXT_POINTS = {"HV001": ("htg_valve", "clg_valve"), "HV004": ("oat", "rat", "mat"),
                  "HV005": ("sat", "sat_sp")}


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def running_days(uv: UnitView, since: date) -> set[date]:
    return {s.day for i, s in enumerate(uv.samples) if uv.on[i] and s.day >= since}


def hourly(uv: UnitView, start: date, days: int, key: str, running: bool = True
           ) -> list[float | None]:
    """Hourly mean of one point (fan running only, unless running is False)."""
    buckets: dict[tuple[date, int], list[float]] = {}
    end = start + timedelta(days=days)
    for i, s in enumerate(uv.samples):
        d = s.day
        if not start <= d < end or (running and not uv.on[i]):
            continue
        x = s.v.get(key)
        if x is not None:
            buckets.setdefault((d, s.local.hour), []).append(x)
    return [_mean(buckets.get((start + timedelta(days=k), h), []))
            for k in range(days) for h in range(24)]


def hour_labels(start: date, days: int) -> list[str]:
    return [(start + timedelta(days=k)).strftime("%m-%d") if h == 0 else ""
            for k in range(days) for h in range(24)]


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _also(an: Analysis, f: Finding) -> str:
    near = [g for g in an.findings if g.unit == f.unit and g is not f
            and abs((g.first_day - f.first_day).days) <= 7 and g.rule != "HV010"]
    if not near:
        return ""
    parts = [f"{g.rule} {g.title.lower()} (first seen {g.first}, on {len(g.days)} days)"
             for g in sorted(near, key=lambda g: g.first)]
    return f" Also on {f.unit} from the same week: {_join(parts)}."


def _damper_context(an: Analysis, f: Finding, uv: UnitView) -> str:
    cold = an.policy.story_cold_f
    before: dict[str, list[float]] = {"oa_damper": [], "htg_valve": []}
    after: dict[str, list[float]] = {"oa_damper": [], "htg_valve": []}
    for i, s in enumerate(uv.samples):
        oat = s.v.get("oat")
        if not uv.settled[i] or oat is None or oat >= cold:
            continue
        side = before if s.day < f.first_day else after
        for k in side:
            if s.v.get(k) is not None:
                side[k].append(s.v[k])  # type: ignore[arg-type]
    if min(len(before["oa_damper"]), len(after["oa_damper"])) < 8:
        return ""
    b = {k: _mean(v) or 0.0 for k, v in before.items()}
    a = {k: _mean(v) or 0.0 for k, v in after.items()}
    return (f" In cold hours (outdoor air below {num(cold, 0)} F, fan running) the outdoor air "
            f"damper averaged {num(b['oa_damper'], 0)}% before {f.first_day} and "
            f"{num(a['oa_damper'], 0)}% from then on, and the heating valve "
            f"{num(b['htg_valve'], 0)}% and {num(a['htg_valve'], 0)}%.")


def _schedule_context(an: Analysis, f: Finding) -> str:
    sched = Schedule(an.inputs.schedule)
    near = [d for d in sched.changes(f.unit) if -7 <= (f.first_day - d).days <= 7
            and d > min(sched.changes(f.unit))]
    if not near:
        return " No schedule change in schedule.csv falls within a week of the start."
    d = near[-1]
    lag = (f.first_day - d).days
    when = "the same day" if lag == 0 else (f"{lag} day{'s' if abs(lag) != 1 else ''} later"
                                            if lag > 0 else f"{-lag} days earlier")
    return (f" schedule.csv changes the hours for {f.unit} from {d} to "
            f"{sched.text_on(f.unit, d)} (before: "
            f"{sched.text_on(f.unit, d - timedelta(days=1))}); running outside the new hours "
            f"starts {when}.")


def _cycling_context(f: Finding, uv: UnitView, an: Analysis) -> str:
    per_hour = starts_last_hour(uv.samples)
    hit = next(h for h in an.hits if (h.unit, h.rule) == (f.unit, f.rule))
    marked = set(hit.times)
    inside = [s.v["oat"] for s in uv.samples if s.t in marked and s.v.get("oat") is not None]
    outside = [s.v["oat"] for i, s in enumerate(uv.samples)
               if uv.on[i] and s.t not in marked and s.v.get("oat") is not None]
    peak = max(per_hour[i] for i, s in enumerate(uv.samples) if s.t in marked)
    return (f" Starts reached {num(peak, 0)} in a rolling hour; outdoor air averaged "
            f"{num(_mean(inside) or 0.0)} F in the flagged intervals and "  # type: ignore[arg-type]
            f"{num(_mean(outside) or 0.0)} F in the unit's other running hours.")  # type: ignore


def _drift_context(an: Analysis, f: Finding) -> str:
    s = an.drift.get(f.unit)
    if not s:
        return ""
    xs = [(d - s["days"][0]).days for d in s["days"]]
    ys = s["offset"]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / den if den else 0
    return (f" Its offset from the peer median was {num(s['baseline'])} F over the first "
            f"{an.policy.drift_baseline_days} days with data and {num(s['rolling'][-1])} F "
            f"over the last {an.policy.drift_window_days}, a trend of about "
            f"{num(slope * 30)} F per 30 days.")


def _charts(an: Analysis, f: Finding, uv: UnitView) -> list[dict[str, Any]]:
    """Small multiples for one story: (title, labels, series, unit) panels."""
    start = date.fromisoformat(an.totals["start"])
    end = date.fromisoformat(an.totals["end"])
    on_monday = monday(f.first_day)
    before = max(on_monday - timedelta(days=7), start)
    if f.rule in ("HV002", "HV003"):
        weeks = [monday(f.first_day) + timedelta(days=7 * k) for k in range(5)]
        weeks = [w for w in weeks if w + timedelta(days=6) <= end] or [on_monday]

        def week_oat(w: date) -> float:
            vals = [x for x in hourly(uv, w, 7, "oat", running=False) if x is not None]
            return _mean(vals) or 99.0  # type: ignore[arg-type]

        after = min(weeks, key=week_oat)
        out = []
        for label, w in (("before", before), ("after", after)):
            lab = hour_labels(w, 7)
            out.append({"title": f"Temperatures, week of {w} ({label})", "labels": lab,
                        "unit": " F", "series": [
                            ("Outdoor air", hourly(uv, w, 7, "oat", running=False)),
                            ("Return air", hourly(uv, w, 7, "rat")),
                            ("Mixed air", hourly(uv, w, 7, "mat"))]})
            out.append({"title": f"Damper and heating valve, week of {w} ({label})",
                        "labels": lab, "unit": "%", "series": [
                            ("Outdoor air damper", hourly(uv, w, 7, "oa_damper")),
                            ("Heating valve", hourly(uv, w, 7, "htg_valve")),
                            ("Cooling valve", hourly(uv, w, 7, "clg_valve"))]})
        return out
    if f.rule == "HV006":
        sched = Schedule(an.inputs.schedule)
        out = []
        for label, w in (("before", before), ("first week", on_monday)):
            on: dict[tuple[date, int], list[float]] = {}
            for i, s in enumerate(uv.samples):
                if w <= s.day < w + timedelta(days=7):
                    on.setdefault((s.day, s.local.hour), []).append(100.0 if uv.on[i] else 0)
            fan = [_mean(on.get((w + timedelta(days=k), h), [])) for k in range(7)
                   for h in range(24)]
            occ: list[float | None] = []
            for k in range(7):
                d = w + timedelta(days=k)
                for h in range(24):
                    m = h * 60 + 30
                    occ.append(100.0 if any(a <= m < b for a, b in sched.windows(f.unit, d))
                               else 0.0)
            fan_h = sum(0.25 for i, s in enumerate(uv.samples)
                        if uv.on[i] and w <= s.day < w + timedelta(days=7))
            occ_h = sum(b - a for k in range(7)
                        for a, b in sched.windows(f.unit, w + timedelta(days=k))) / 60
            out.append({"title": f"Fan running against scheduled hours, week of {w} ({label})",
                        "labels": hour_labels(w, 7), "unit": "%", "end_values": False,
                        "series": [(f"Fan running ({num(fan_h)} h this week)", fan),
                                   (f"Scheduled ({num(occ_h)} h this week)", occ)]})
        return out
    if f.rule == "HV007":
        per_hour = starts_last_hour(uv.samples)
        peak: dict[date, float] = {}
        hot: dict[date, float] = {}
        for i, s in enumerate(uv.samples):
            peak[s.day] = max(peak.get(s.day, 0.0), per_hour[i])
            if s.v.get("oat") is not None:
                hot[s.day] = max(hot.get(s.day, -99.0), s.v["oat"])  # type: ignore[arg-type]
        days = sorted(peak)
        lab = [d.strftime("%m-%d") for d in days]
        return [{"title": "Most compressor starts in a rolling hour, by day", "labels": lab,
                 "unit": "", "series": [("Starts per hour", [peak[d] for d in days]),
                                        ("Limit", [an.policy.max_starts_per_hour] * len(days))]},
                {"title": "Highest outdoor air temperature, by day", "labels": lab,
                 "unit": " F", "series": [("Outdoor air high", [hot.get(d) for d in days])]}]
    if f.rule == "HV009":
        s = an.drift[f.unit]
        lab = [d.strftime("%m-%d") for d in s["days"]]
        b, lim = s["baseline"], an.policy.drift_limit_f
        return [{"title": "Return air less the peer median, by day with data", "labels": lab,
                 "unit": " F", "series": [
                     ("Daily offset", s["offset"]), ("7-day mean", s["rolling"]),
                     ("Baseline", [b] * len(lab)),
                     ("Limit", [b + lim if s["rolling"][-1] >= b else b - lim] * len(lab))]}]
    keys = CONTEXT_POINTS.get(f.rule, (f.point,) if f.point else ("sat",))
    return [{"title": f"{', '.join(POINT_NAMES[k] for k in keys)}, week of {on_monday}",
             "labels": hour_labels(on_monday, 7), "unit": "",
             "series": [(POINT_NAMES[k], hourly(uv, on_monday, 7, k, running=k == "sat"))
                        for k in keys]}]


def find_stories(an: Analysis) -> list[dict[str, Any]]:
    pol = an.policy
    if not an.totals["start"]:
        return []
    start = date.fromisoformat(an.totals["start"])
    best: dict[str, Finding] = {}
    for f in an.findings:
        if f.rule == "HV010" or len(f.days) < pol.story_min_days:
            continue
        if (f.first_day - start).days < pol.story_quiet_days:
            continue
        cur = best.get(f.unit)
        if cur is None or (len(f.days), f.cents) > (len(cur.days), cur.cents):
            best[f.unit] = f
    stories = []
    for f in best.values():
        uv = an.views[f.unit]
        ran = running_days(uv, f.first_day)
        shown = sum(1 for d in f.days if d in ran)
        share = 100 * shown / len(ran) if ran else 0.0
        unit = an.inputs.units[f.unit]
        text = (f"{f.unit} ({unit.serves}): {f.title.lower()} ({f.rule}"
                f"{', ' + POINT_NAMES[f.point] if f.point else ''}), first seen {f.first}. "
                f"From then on it shows on {shown} of the {len(ran)} days the fan ran "
                f"({num(share, 0)}%).")
        if f.estimated:
            text += (f" Estimated {num(f.kwh, 0)} kWh and {num(f.therms, 0)} therms, "
                     f"{money(f.cents)} at the rates file, before overlap is removed.")
        if f.rule in ("HV002", "HV003"):
            text += _damper_context(an, f, uv)
        elif f.rule == "HV006":
            text += _schedule_context(an, f)
        elif f.rule == "HV007":
            text += _cycling_context(f, uv, an)
        elif f.rule == "HV009":
            text += _drift_context(an, f)
        text += _also(an, f)
        text += " Likely causes to check: " + "; ".join(f.causes) + "."
        stories.append({"unit": f.unit, "rule": f.rule, "point": f.point,
                        "title": f.title, "first_seen": f.first, "first_day": f.first_day,
                        "days": shown, "running_days": len(ran), "share_pct": share,
                        "cents": f.cents, "text": text, "charts": _charts(an, f, uv)})
    stories.sort(key=lambda s: (-s["cents"], -s["days"], s["unit"]))
    return stories
