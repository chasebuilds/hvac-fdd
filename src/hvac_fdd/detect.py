"""The rules. Each one marks 15-minute samples, and only runs of marked samples that last at
least the rule's minimum duration become episodes, so a single odd reading never alarms.

A run continues across one missing sample (30 minutes between marked samples) but stops at
any present sample that is not marked. Durations are measured in UTC minutes, so a daylight
saving change neither creates a gap nor stretches an episode.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from statistics import median

from hvac_fdd.energy import interval_energy
from hvac_fdd.model import STEP, Inputs, Sample, Unit
from hvac_fdd.policy import Policy
from hvac_fdd.schedule import Schedule

BRIDGE = 2 * STEP


@dataclass
class Hit:
    """One rule on one unit (and one point, for sensor rules): every qualifying episode."""

    unit: str
    rule: str
    point: str
    episodes: list[list[int]]  # UTC minutes of the marked intervals, per episode
    offsets: dict[int, int]  # UTC minute -> local offset, for every marked interval
    energy: dict[int, tuple[float, float]] = field(default_factory=dict)  # kWh, therms
    detail: dict[str, float | str] = field(default_factory=dict)

    @property
    def times(self) -> list[int]:
        return sorted(t for ep in self.episodes for t in ep)


def runs(samples: list[Sample], marks: list[bool], min_minutes: float,
         bridge: int = BRIDGE) -> list[list[int]]:
    """Indices of marked samples grouped into runs that last at least min_minutes."""
    out: list[list[int]] = []
    cur: list[int] = []

    def close() -> None:
        if cur and samples[cur[-1]].t - samples[cur[0]].t + STEP >= min_minutes:
            out.append(list(cur))
        cur.clear()

    for i, s in enumerate(samples):
        if marks[i]:
            if cur and s.t - samples[cur[-1]].t > bridge:
                close()
            cur.append(i)
        elif cur:
            close()
    close()
    return out


@dataclass
class UnitView:
    """A unit's samples with the flags every rule needs."""

    unit: Unit
    samples: list[Sample]
    on: list[bool]
    settled: list[bool]
    allowed: list[bool]
    occupied: list[bool]


def view(unit: Unit, samples: list[Sample], sched: Schedule, pol: Policy) -> UnitView:
    on, settled, allowed, occupied = [], [], [], []
    since: int | None = None
    prev_t: int | None = None
    for s in samples:
        is_on = s.v.get("fan_status") == 1
        if not is_on:
            since = None
        elif since is None or (prev_t is not None and s.t - prev_t > BRIDGE):
            since = s.t
        prev_t = s.t
        on.append(is_on)
        settled.append(is_on and since is not None and s.t - since >= pol.settle_minutes)
        loc = s.local
        occupied.append(sched.occupied(unit.name, loc))
        allowed.append(sched.allowed(unit.name, loc, pol.warmup_minutes, pol.cooldown_minutes))
    return UnitView(unit, samples, on, settled, allowed, occupied)


def _get(s: Sample, *keys: str) -> list[float] | None:
    vals = [s.v.get(k) for k in keys]
    return None if any(x is None for x in vals) else vals  # type: ignore[return-value]


def mark_hv001(uv: UnitView, pol: Policy) -> list[bool]:
    out = []
    for i, s in enumerate(uv.samples):
        if not uv.settled[i]:
            out.append(False)
            continue
        if uv.unit.type == "AHU":
            g = _get(s, "htg_valve", "clg_valve")
            out.append(bool(g) and g[0] > pol.valve_open_pct and g[1] > pol.valve_open_pct)
        else:
            g = _get(s, "heat_stage", "comp_stage")
            out.append(bool(g) and g[0] > 0 and g[1] > 0)
    return out


def mark_hv002(uv: UnitView, pol: Policy) -> list[bool]:
    out = []
    for i, s in enumerate(uv.samples):
        g = _get(s, "oat", "rat", "clg_valve", "oa_damper") if uv.settled[i] else None
        out.append(bool(g) and g[0] < pol.econ_high_limit_f and g[0] < g[1] - pol.econ_delta_f
                   and g[2] > pol.econ_cooling_valve_pct and g[3] < pol.econ_open_pct)
    return out


def hv003_mode(uv: UnitView, s: Sample, pol: Policy) -> str:
    """'heating' or 'cooling' when the damper is open past minimum and should not be."""
    g = _get(s, "oat", "rat", "htg_valve", "clg_valve", "oa_damper")
    if not g or g[4] <= uv.unit.min_oa_pct + pol.excess_damper_pct:
        return ""
    oat, rat, htg, clg = g[0], g[1], g[2], g[3]
    if oat < rat - pol.econ_delta_f and htg > pol.heating_valve_pct:
        return "heating"
    if (oat > rat + pol.econ_delta_f or oat > pol.econ_high_limit_f) \
            and clg > pol.econ_cooling_valve_pct:
        return "cooling"
    return ""


def mark_hv003(uv: UnitView, pol: Policy) -> list[bool]:
    return [uv.settled[i] and bool(hv003_mode(uv, s, pol)) for i, s in enumerate(uv.samples)]


def mark_hv004(uv: UnitView, pol: Policy) -> list[bool]:
    out = []
    for i, s in enumerate(uv.samples):
        g = _get(s, "oat", "rat", "mat") if uv.settled[i] else None
        if not g or abs(g[0] - g[1]) < pol.mat_min_spread_f:
            out.append(False)
            continue
        lo, hi = min(g[0], g[1]), max(g[0], g[1])
        out.append(g[2] < lo - pol.mat_tolerance_f or g[2] > hi + pol.mat_tolerance_f)
    return out


def mark_hv005(uv: UnitView, pol: Policy) -> list[bool]:
    out = []
    for i, s in enumerate(uv.samples):
        g = _get(s, "sat", "sat_sp") if uv.settled[i] else None
        out.append(bool(g) and abs(g[0] - g[1]) > pol.sat_tolerance_f)
    return out


def mark_hv006(uv: UnitView, pol: Policy) -> list[bool]:
    return [uv.on[i] and not uv.allowed[i] for i in range(len(uv.samples))]


def starts_last_hour(samples: list[Sample]) -> list[float]:
    """Compressor starts in the rolling hour ending with each sample (present samples only)."""
    out = []
    j = 0
    total = 0.0
    for s in samples:
        total += s.v.get("comp_starts") or 0
        while samples[j].t <= s.t - 60:
            total -= samples[j].v.get("comp_starts") or 0
            j += 1
        out.append(total)
    return out


def mark_hv007(uv: UnitView, pol: Policy) -> list[bool]:
    per_hour = starts_last_hour(uv.samples)
    return [uv.on[i] and per_hour[i] > pol.max_starts_per_hour
            for i in range(len(uv.samples))]


def mark_hv008(uv: UnitView, point: str) -> list[bool]:
    out = []
    prev: Sample | None = None
    for s in uv.samples:
        x = s.v.get(point)
        out.append(prev is not None and x is not None and s.t - prev.t == STEP
                   and prev.v.get(point) == x)
        prev = s
    return out


MARKERS: dict[str, Callable[[UnitView, Policy], list[bool]]] = {
    "HV001": mark_hv001, "HV002": mark_hv002, "HV003": mark_hv003, "HV004": mark_hv004,
    "HV005": mark_hv005, "HV006": mark_hv006, "HV007": mark_hv007,
}
NEEDS = {"HV001": ("fan_status",), "HV002": ("oa_damper",), "HV003": ("oa_damper",),
         "HV004": ("mat",), "HV005": ("sat_sp",), "HV006": ("fan_status",),
         "HV007": ("comp_starts",)}
COLUMNS_BY_TYPE = {"AHU": {"fan_status", "oa_damper", "mat", "sat_sp"},
                   "RTU": {"fan_status", "comp_starts"}}


def _hit(uv: UnitView, rule: str, point: str, idx_runs: list[list[int]],
         pol: Policy) -> Hit | None:
    if not idx_runs:
        return None
    eps = [[uv.samples[i].t for i in r] for r in idx_runs]
    offsets = {uv.samples[i].t: uv.samples[i].offset for r in idx_runs for i in r}
    h = Hit(uv.unit.name, rule, point, eps, offsets)
    for r in idx_runs:
        for i in r:
            e = interval_energy(rule, uv.unit, uv.samples, i, pol)
            if e != (0.0, 0.0):
                h.energy[uv.samples[i].t] = e
    return h


def detect_unit(uv: UnitView, pol: Policy) -> list[Hit]:
    hits: list[Hit] = []
    cols = COLUMNS_BY_TYPE[uv.unit.type]
    for rule, fn in MARKERS.items():
        if not set(NEEDS[rule]) <= cols:
            continue
        idx = runs(uv.samples, fn(uv, pol), pol.min_minutes[rule])
        h = _hit(uv, rule, "", idx, pol)
        if h:
            if rule == "HV007":
                per_hour = starts_last_hour(uv.samples)
                h.detail["max_starts_per_hour"] = max(
                    per_hour[i] for r in idx for i in r)
            hits.append(h)
    for point in pol.flatline_points:
        if point == "mat" and uv.unit.type != "AHU":
            continue
        idx = runs(uv.samples, mark_hv008(uv, point), pol.min_minutes["HV008"], bridge=STEP)
        h = _hit(uv, "HV008", point, idx, pol)
        if h:
            vals = {uv.samples[r[0]].v.get(point) for r in idx}
            h.detail["value"] = ", ".join(f"{v:.1f}" for v in sorted(vals))  # type: ignore
            hits.append(h)
    return hits


def gaps(samples: list[Sample], start: int, end: int, min_minutes: float
         ) -> list[tuple[list[int], int]]:
    """Missing intervals between start and end (UTC minutes, inclusive), as runs of at
    least min_minutes, each with the offset of the sample before it."""
    out = []
    prev_t, prev_off = start - STEP, samples[0].offset if samples else 0
    for s in [*samples, None]:
        t = end + STEP if s is None else s.t
        missing = list(range(prev_t + STEP, t, STEP))
        if missing and len(missing) * STEP >= min_minutes:
            out.append((missing, prev_off))
        if s is not None:
            prev_t, prev_off = s.t, s.offset
    return out


def drift_days(uvs: dict[str, UnitView], pol: Policy) -> dict[str, list[tuple]]:
    """Daily mean of return air temp less the median of its running peers, per unit.

    Only samples where the unit and at least two peers are running and settled count, and a
    day counts with at least drift_min_samples of them. Returns unit -> [(day, offset, n,
    times)] in day order."""
    groups: dict[str, list[str]] = {}
    for name, uv in uvs.items():
        if uv.unit.peer_group:
            groups.setdefault(uv.unit.peer_group, []).append(name)
    out: dict[str, list[tuple]] = {}
    for members in groups.values():
        if len(members) < 3:
            continue
        index = {m: {s.t: (i, s) for i, s in enumerate(uvs[m].samples)} for m in members}
        for m in members:
            uv = uvs[m]
            days: dict = {}
            for i, s in enumerate(uv.samples):
                rat = s.v.get("rat")
                if not uv.settled[i] or rat is None or not uv.occupied[i]:
                    continue
                peers = []
                for p in members:
                    if p == m:
                        continue
                    hit = index[p].get(s.t)
                    if hit and uvs[p].settled[hit[0]] and hit[1].v.get("rat") is not None:
                        peers.append(hit[1].v["rat"])
                if len(peers) < 2:
                    continue
                days.setdefault(s.day, []).append((rat - median(peers), s.t, s.offset))
            out[m] = [(d, sum(x[0] for x in v) / len(v), len(v), [(x[1], x[2]) for x in v])
                      for d, v in sorted(days.items()) if len(v) >= pol.drift_min_samples]
    return out


def detect_drift(uvs: dict[str, UnitView], pol: Policy) -> tuple[list[Hit], dict]:
    """HV009. A unit's normal offset from its peers is the mean of its first
    drift_baseline_days days with data; a day is marked when the rolling mean over
    drift_window_days days moves more than drift_limit_f from it, and drift_min_days
    marked days in a row (days with data) make an episode."""
    hits: list[Hit] = []
    series: dict[str, dict] = {}
    for unit, days in drift_days(uvs, pol).items():
        if len(days) <= pol.drift_baseline_days:
            continue
        base = sum(d[1] for d in days[:pol.drift_baseline_days]) / pol.drift_baseline_days
        rolling, marks = [], []
        for k in range(len(days)):
            w = days[max(0, k - pol.drift_window_days + 1):k + 1]
            r = sum(d[1] for d in w) / len(w)
            rolling.append(r)
            marks.append(k >= pol.drift_baseline_days and abs(r - base) > pol.drift_limit_f)
        series[unit] = {"days": [d[0] for d in days], "offset": [d[1] for d in days],
                        "rolling": rolling, "baseline": base}
        eps: list[list[int]] = []
        cur: list[int] = []
        for k, mk in enumerate([*marks, False]):
            if mk:
                cur.append(k)
            else:
                if len(cur) >= pol.drift_min_days:
                    eps.append(list(cur))
                cur = []
        if not eps:
            continue
        h = Hit(unit, "HV009", "rat", [], {})
        for ep in eps:
            ts = []
            for k in ep:
                for t, off in days[k][3]:
                    ts.append(t)
                    h.offsets[t] = off
            h.episodes.append(ts)
        last = max(k for ep in eps for k in ep)
        h.detail = {"baseline_f": base, "latest_f": rolling[last],
                    "days": sum(len(ep) for ep in eps)}
        hits.append(h)
    return hits, series


def detect(inp: Inputs, pol: Policy) -> tuple[list[Hit], dict[str, UnitView], dict]:
    sched = Schedule(inp.schedule)
    uvs = {n: view(u, inp.trends[n], sched, pol) for n, u in inp.units.items()}
    hits: list[Hit] = []
    for uv in uvs.values():
        hits.extend(detect_unit(uv, pol))
    drift, series = detect_drift(uvs, pol)
    hits.extend(drift)
    present = [s.t for ss in inp.trends.values() for s in ss]
    if present:
        start, end = min(present), max(present)
        for name, ss in inp.trends.items():
            found = gaps(ss, start, end, pol.gap_minutes)
            if found:
                h = Hit(name, "HV010", "", [m for m, _ in found],
                        {t: off for m, off in found for t in m})
                hits.append(h)
    hits.sort(key=lambda h: (h.unit, h.rule, h.point))
    return hits, uvs, series
