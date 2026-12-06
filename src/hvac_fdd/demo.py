"""Seeded generator for the synthetic demo: Synthetic Office Park (fictional).

Twenty weeks of 15-minute BAS trends, Monday 2026-02-09 to Sunday 2026-06-28, for four air
handlers and two rooftop units, with the daylight saving change on 2026-03-08 written into the
UTC offsets. The weather is a made-up climate: a seasonal curve from late winter into early
summer, fronts that come and go over days, and a daily swing that differs from day to day.
The generator runs each unit through its own control sequence every 15 minutes (optimal start,
economizer, supply air reset, night low limit, compressor staging) and writes what its sensors
read, with sensor bias, noise, single dropped samples and a few rows a real export would
garble.

The stories are planted as behaviour, not as answers. From STICK_DATE the AHU-2 outdoor air
damper sticks partly open on most days (some days it frees up); the AHU-4 hours in the
schedule file shorten from SCHEDULE_CHANGE but the BAS keeps running the old hours, apart
from nights someone switches it off; RTU-2 short cycles on hot afternoons from
SHORT_CYCLE_FROM, but not on every hot day; and the AHU-3 return air sensor drifts slowly from
DRIFT_FROM. The detection code and the story finder in story.py have to find them from the
files.
"""

from __future__ import annotations

import csv
import io
import math
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from hvac_fdd.model import AHU_COLUMNS, EPOCH, RTU_COLUMNS, STEP, UNIT_COLUMNS

SEED = 20260628
COMPANY = "Synthetic Office Park (fictional)"
START = date(2026, 2, 9)  # a Monday
DAYS = 140
DST_UTC = datetime(2026, 3, 8, 7, 0)  # 02:00 EST becomes 03:00 EDT
DST_DAY = date(2026, 3, 8)
STD, SUMMER = -300, -240

STUCK_UNIT, STICK_DATE = "AHU-2", date(2026, 3, 16)
NIGHT_UNIT, SCHEDULE_CHANGE = "AHU-4", date(2026, 4, 13)
CYCLE_UNIT, SHORT_CYCLE_FROM = "RTU-2", date(2026, 6, 1)
DRIFT_UNIT, DRIFT_FROM, DRIFT_F_PER_DAY = "AHU-3", date(2026, 3, 2), 0.03
DRIFT_NOISE_F = 1.0
STORY_UNITS = {STUCK_UNIT: ("HV002", "HV003"), NIGHT_UNIT: ("HV006",),
               CYCLE_UNIT: ("HV007",), DRIFT_UNIT: ("HV009",)}

# Smaller planted faults that must be found but are too short to be stories.
FIGHT_UNIT, FIGHT_DAYS = "AHU-1", (date(2026, 4, 7), date(2026, 4, 8), date(2026, 4, 9),
                                   date(2026, 4, 14))
FLAT_UNIT, FLAT_POINT = "AHU-1", "mat"
FLAT_FROM, FLAT_TO = datetime(2026, 5, 12, 10, 0), datetime(2026, 5, 14, 15, 0)
GAPS = (("AHU-1", datetime(2026, 3, 24, 13, 0), datetime(2026, 3, 24, 19, 30)),
        ("RTU-1", datetime(2026, 5, 4, 8, 0), datetime(2026, 5, 5, 11, 0)))
BAD_VALUE = ("AHU-3", "sat", "999.9")  # a sensor error code, twice
DROP_SHARE = 0.003  # single samples the BAS missed

UNITS = (
    # unit, type, serves, cfm, fan kW, tons, kW/ton, MBH, eff, min OA %, peer group
    ("AHU-1", "AHU", "Floor 1 offices", 14000, 15, 40, 0.9, 560, 0.82, 20, "office-tower"),
    ("AHU-2", "AHU", "Floor 2 offices", 14000, 15, 40, 0.9, 560, 0.82, 20, "office-tower"),
    ("AHU-3", "AHU", "Floor 3 offices", 12000, 11, 32, 0.9, 480, 0.82, 20, "office-tower"),
    ("AHU-4", "AHU", "Floor 4 operations room", 10000, 7.5, 28, 0.9, 400, 0.82, 20,
     "office-tower"),
    ("RTU-1", "RTU", "Lobby and atrium", 4000, 3, 10, 1.25, 200, 0.8, 15, ""),
    ("RTU-2", "RTU", "Training rooms", 3200, 2.2, 8, 1.25, 160, 0.8, 15, ""),
)
SCHEDULE = (
    ("AHU-1", "2026-01-01", "Mon-Fri", "06:00", "18:00"),
    ("AHU-1", "2026-01-01", "Sat", "08:00", "12:00"),
    ("AHU-2", "2026-01-01", "Mon-Fri", "06:00", "18:00"),
    ("AHU-3", "2026-01-01", "Mon-Fri", "06:30", "18:30"),
    ("AHU-4", "2026-01-01", "Mon-Fri", "00:00", "24:00"),
    ("AHU-4", SCHEDULE_CHANGE.isoformat(), "Mon-Fri", "06:00", "18:00"),
    ("RTU-1", "2026-01-01", "Mon-Sat", "07:00", "21:00"),
    ("RTU-2", "2026-01-01", "Mon-Fri", "07:00", "19:00"),
)
RATES = (("2026-01-01", "0.118", "1.06"), ("2026-06-01", "0.142", "0.94"))

# What each unit's own controller runs: (days, start minute, end minute). AHU-4 keeps the
# old hours: the change in the schedule file never reached the BAS.
BAS_HOURS = {
    "AHU-1": (((0, 1, 2, 3, 4), 360, 1080), ((5,), 480, 720)),
    "AHU-2": (((0, 1, 2, 3, 4), 360, 1080),),
    "AHU-3": (((0, 1, 2, 3, 4), 390, 1110),),
    "AHU-4": (((0, 1, 2, 3, 4), 0, 1440),),
    "RTU-1": (((0, 1, 2, 3, 4, 5), 420, 1260),),
    "RTU-2": (((0, 1, 2, 3, 4), 420, 1140),),
}
SPACE = {"AHU-1": 72.0, "AHU-2": 72.6, "AHU-3": 71.4, "AHU-4": 73.0, "RTU-1": 73.5,
         "RTU-2": 72.5}
COOL_MAX = {"AHU-1": 26.0, "AHU-2": 26.0, "AHU-3": 22.0, "AHU-4": 26.0}
HEAT_MAX = 38.0


def offset_of(utc: datetime) -> int:
    return SUMMER if utc >= DST_UTC else STD


def iso(utc: datetime) -> str:
    off = offset_of(utc)
    local = utc + timedelta(minutes=off)
    return local.strftime("%Y-%m-%dT%H:%M") + f"-{-off // 60:02d}:00"


def utc_of_local(local: datetime) -> datetime:
    """UTC of a local wall time (standard time before the change, summer time after)."""
    guess = local - timedelta(minutes=STD)
    return local - timedelta(minutes=offset_of(guess))


@dataclass
class Weather:
    seed: int

    def __post_init__(self) -> None:
        rng = random.Random(self.seed * 7 + 1)
        self.anom: list[float] = []
        self.swing: list[float] = []
        a = 0.0
        for _ in range(DAYS + 2):
            a = 0.72 * a + rng.gauss(0, 4.2)
            self.anom.append(a)
            self.swing.append(7.5 + rng.random() * 6.0)

    def at(self, local: datetime) -> float:
        k = (local.date() - START).days
        frac = (local.hour * 60 + local.minute) / 1440
        doy = local.timetuple().tm_yday + frac
        seasonal = 55 - 22 * math.cos(2 * math.pi * (doy - 20) / 365)
        i = min(max(k, 0), DAYS)
        a = self.anom[i] * (1 - frac) + self.anom[i + 1] * frac
        sw = self.swing[i]
        return seasonal + a + sw * math.cos(2 * math.pi * (frac * 24 - 15) / 24)


def _in_hours(unit: str, local: datetime) -> bool:
    m = local.hour * 60 + local.minute
    return any(local.weekday() in days and a <= m < b for days, a, b in BAS_HOURS[unit])


def _next_start(unit: str, local: datetime) -> int | None:
    """Minutes until the controller's next start today, or None."""
    m = local.hour * 60 + local.minute
    starts = [a - m for days, a, _ in BAS_HOURS[unit] if local.weekday() in days and a > m]
    return min(starts) if starts else None


def _f(x: float) -> str:
    s = f"{x:.1f}"
    return "0.0" if s == "-0.0" else s


def _pct(x: float) -> str:
    return str(int(min(max(round(x), 0), 100)))


@dataclass
class Demo:
    units: str
    schedule: str
    rates: str
    trends: dict[str, str]

    def texts(self) -> tuple[str, str, str, dict[str, str]]:
        return self.units, self.schedule, self.rates, self.trends


def _csv(header: tuple[str, ...], rows: list[tuple]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def _times() -> list[datetime]:
    first = utc_of_local(datetime.combine(START, datetime.min.time()))
    last = utc_of_local(datetime.combine(START + timedelta(days=DAYS - 1),
                                         datetime.min.time()) + timedelta(hours=23, minutes=45))
    n = int((last - first).total_seconds() // 60) // STEP + 1
    return [first + timedelta(minutes=STEP * k) for k in range(n)]


def _ahu(unit: str, rng: random.Random, wx: Weather, times: list[datetime]) -> list[tuple]:
    rows: list[tuple] = []
    space = SPACE[unit]
    oat_bias = rng.uniform(-0.6, 0.6)
    rat_bias = rng.uniform(-0.4, 0.4)
    mat_bias = rng.uniform(-0.8, 0.8)
    htg = clg = 0.0
    night_on = False
    run_until: datetime | None = None
    day_state: dict[date, tuple] = {}
    for utc in times:
        local = utc + timedelta(minutes=offset_of(utc))
        d = local.date()
        if d not in day_state:
            stuck = unit == STUCK_UNIT and d >= STICK_DATE and rng.random() > 0.2
            off_tonight = rng.random() < 0.15
            day_state[d] = (stuck, rng.uniform(48, 64), off_tonight, rng.gauss(0, 0.35),
                            rng.choice((0, 15)), rng.gauss(0, DRIFT_NOISE_F))
        stuck, stuck_pos, off_tonight, wobble, runon, drift_noise = day_state[d]
        oat_true = wx.at(local)
        oat = oat_true + oat_bias + rng.gauss(0, 0.25)
        occupied = _in_hours(unit, local)
        if unit == NIGHT_UNIT and d >= SCHEDULE_CHANGE and occupied and off_tonight \
                and not 360 <= local.hour * 60 + local.minute < 1080:
            occupied = False  # someone switched it off for the night
        nxt = _next_start(unit, local)
        warmup = min(max(30 + (60 - oat) * 1.5, 15), 105)
        early = nxt is not None and nxt <= warmup
        if occupied:
            run_until = None
        elif run_until is None and rows and rows[-1][9] == "1" and not night_on:
            run_until = local + timedelta(minutes=runon)
        late = run_until is not None and local < run_until
        if night_on:
            night_on = space < 63.0
        elif not (occupied or early or late) and space < 60.0:
            night_on = True
        on = occupied or early or late or night_on
        target = SPACE[unit] + wobble + 0.03 * max(oat_true - 55, 0)
        if on:
            space += 0.25 * (target - space) + rng.gauss(0, 0.12)
            if night_on:
                space += 1.1
        else:
            space += 0.035 * ((0.25 * oat_true + 0.75 * 70) - space) + rng.gauss(0, 0.05)
        rat_true = space + 1.0
        rat = rat_true + rat_bias + rng.gauss(0, 0.2)
        if unit == DRIFT_UNIT and d >= DRIFT_FROM:
            # a failing sensor drifts and also reads less steadily from day to day
            rat += DRIFT_F_PER_DAY * ((d - DRIFT_FROM).days + local.hour / 24) + drift_noise
        sp = round(min(max(60 - (oat - 40) * 5 / 30, 55), 60) * 2) / 2
        if on:
            minf = 0.2 if not night_on else 0.0
            if oat < 65 and oat < rat - 1 and not night_on:
                f = (rat - sp) / (rat - oat) if rat > oat else 1.0
                f = min(max(f, minf), 1.0)
            else:
                f = minf
            damper = f * 100
            if stuck:
                damper = stuck_pos + rng.gauss(0, 0.8)
            damper = min(max(damper + rng.gauss(0, 0.8), 0), 100)
            frac = damper / 100
            mat_true = frac * oat_true + (1 - frac) * rat_true + rng.gauss(0, 0.3)
            need = sp - mat_true - 1.0
            if unit == FIGHT_UNIT and d in FIGHT_DAYS and 7 <= local.hour < 10:
                h_t, c_t = rng.uniform(22, 34), rng.uniform(26, 40)
                need_sat = sp - rng.uniform(3.6, 4.6)
            else:
                h_t = min(max(need / HEAT_MAX * 100, 0), 100)
                c_t = min(max(-need / COOL_MAX[unit] * 100, 0), 100)
                need_sat = None
            htg += 0.6 * (h_t - htg)
            clg += 0.6 * (c_t - clg)
            h_read = max(htg + rng.gauss(0, 0.8), 0) if htg > 0.5 else 0.0
            c_read = max(clg + rng.gauss(0, 0.8), 0) if clg > 0.5 else 0.0
            sat = mat_true + 1.0 + htg / 100 * HEAT_MAX - clg / 100 * COOL_MAX[unit] \
                + rng.gauss(0, 0.3)
            if need_sat is not None:
                sat = need_sat + rng.gauss(0, 0.3)
            speed = 45 + 10 * abs(space - target) + 0.9 * max(oat_true - 60, 0) \
                + rng.gauss(0, 2)
            speed = min(max(speed if not night_on else 40 + rng.gauss(0, 2), 35), 95)
            fan, spd = "1", _pct(speed)
        else:
            htg = clg = 0.0
            h_read = c_read = 0.0
            damper = stuck_pos if (stuck and unit == STUCK_UNIT) else 0.0
            mat_true = 0.92 * space + 0.08 * oat_true + rng.gauss(0, 0.2)
            sat = mat_true + rng.gauss(0, 0.25)
            fan, spd = "0", "0"
        mat = mat_true + mat_bias + rng.gauss(0, 0.2)
        rows.append([utc, _f(oat), _f(rat), _f(mat), _f(sat + rng.gauss(0, 0.1)), _f(sp),
                     _pct(h_read), _pct(c_read), _pct(damper), fan, spd])
    if unit == FLAT_UNIT:
        held = None
        col = AHU_COLUMNS.index(FLAT_POINT)
        for r in rows:
            loc = r[0] + timedelta(minutes=offset_of(r[0]))
            if FLAT_FROM <= loc < FLAT_TO:
                held = held or r[col]
                r[col] = held
    return [tuple(r) for r in rows]


def _rtu(unit: str, rng: random.Random, wx: Weather, times: list[datetime]) -> list[tuple]:
    rows: list[tuple] = []
    space = SPACE[unit]
    oat_bias = rng.uniform(-0.6, 0.6)
    rat_bias = rng.uniform(-0.4, 0.4)
    stage = heat = 0
    night_on = False
    day_state: dict[date, tuple] = {}
    for utc in times:
        local = utc + timedelta(minutes=offset_of(utc))
        d = local.date()
        if d not in day_state:
            peak = max(wx.at(datetime.combine(d, datetime.min.time()) + timedelta(hours=h))
                       for h in range(24))
            cycling = (unit == CYCLE_UNIT and d >= SHORT_CYCLE_FROM and peak >= 80
                       and rng.random() > 0.2)
            day_state[d] = (cycling, rng.gauss(0, 0.3))
        cycling, wobble = day_state[d]
        oat_true = wx.at(local)
        oat = oat_true + oat_bias + rng.gauss(0, 0.3)
        occupied = _in_hours(unit, local)
        nxt = _next_start(unit, local)
        early = nxt is not None and nxt <= min(max(30 + (60 - oat) * 1.2, 15), 90)
        if night_on:
            night_on = space < 62.5
        elif not (occupied or early) and space < 60.0:
            night_on = True
        on = occupied or early or night_on
        target = SPACE[unit] + wobble
        starts = 0
        if on:
            space += 0.3 * (target - space) + rng.gauss(0, 0.15)
            cool = (oat_true - 60) / 26 + rng.gauss(0, 0.08)
            warm = (52 - oat_true) / 30 + rng.gauss(0, 0.08)
            if night_on:
                warm = 1.0
                space += 1.2
            prev = stage
            if cool > 0.75:
                stage = 2
            elif cool > 0.12:
                stage = 1 if rng.random() < 0.55 + cool * 0.4 else 0
            else:
                stage = 0
            if cycling and 11 <= local.hour < 19 and cool > 0.12:
                starts = rng.choice((1, 2, 2, 2, 3))
                stage = rng.choice((0, 1, 1))
            elif stage and not prev:
                starts = 1
            elif stage and 0.12 < cool < 0.6 and rng.random() < 0.18:
                starts = 1
            heat = 0 if stage else (2 if warm > 0.75 else 1 if warm > 0.15 else 0)
        else:
            stage = heat = 0
            space += 0.035 * ((0.25 * oat_true + 0.75 * 70) - space) + rng.gauss(0, 0.05)
        rat_true = space + 0.8
        rat = rat_true + rat_bias + rng.gauss(0, 0.2)
        if stage:
            sat = rat_true - 8.5 * stage + rng.gauss(0, 0.6)
        elif heat:
            sat = rat_true + 14 * heat + rng.gauss(0, 0.8)
        else:
            sat = rat_true + (0.8 if on else 0) + rng.gauss(0, 0.3)
        rows.append((utc, _f(oat), _f(rat), _f(sat), "1" if on else "0", str(stage),
                     str(starts), str(heat)))
    return rows


def _render(unit: str, kind: str, rows: list[tuple], rng: random.Random) -> str:
    header = AHU_COLUMNS if kind == "AHU" else RTU_COLUMNS
    drop_windows = [(a, b) for u, a, b in GAPS if u == unit]
    out: list[tuple] = []
    for r in rows:
        utc = r[0]
        local = utc + timedelta(minutes=offset_of(utc))
        if any(a <= local < b for a, b in drop_windows):
            continue
        if rng.random() < DROP_SHARE:
            continue
        out.append((iso(utc), *r[1:]))
    if unit == BAD_VALUE[0]:
        col = header.index(BAD_VALUE[1])
        for k in (1203, 7411):
            row = list(out[k])
            row[col] = BAD_VALUE[2]
            out[k] = tuple(row)
    if unit == "RTU-2":
        for k, bad in ((4021, "2026-04-31T10:00-04:00"), (4022, "04/02/2026 10:15")):
            out[k] = (bad, *out[k][1:])
    if unit == "AHU-1":
        for k in (9000, 2500):  # an export window read twice
            out.insert(k + 1, out[k])
    return _csv(header, out)


def generate(seed: int = SEED) -> Demo:
    rng = random.Random(seed)
    wx = Weather(seed)
    times = _times()
    units = _csv(UNIT_COLUMNS, [tuple(str(x) for x in u) for u in UNITS])
    schedule = _csv(("unit", "effective_from", "days", "start", "end"), list(SCHEDULE))
    rates = _csv(("effective_from", "electric_per_kwh", "gas_per_therm"), list(RATES))
    trends = {}
    for u in UNITS:
        name, kind = u[0], u[1]
        urng = random.Random(seed * 1000 + UNITS.index(u))
        rows = _ahu(name, urng, wx, times) if kind == "AHU" else _rtu(name, urng, wx, times)
        trends[name] = _render(name, kind, rows, random.Random(seed * 31 + UNITS.index(u)))
    del rng
    return Demo(units, schedule, rates, trends)


PLANTED_DQ = {"DQ001": 2, "DQ002": 2, "DQ003": 2}


def write_demo(folder: str | Path, inputs_only: bool = False, seed: int = SEED) -> list[Path]:
    from hvac_fdd.analysis import analyze
    from hvac_fdd.html_report import to_html
    from hvac_fdd.loader import load_text
    from hvac_fdd.policy import POLICY_TOML, default_policy
    from hvac_fdd.reports import findings_csv, to_json, to_text

    d = generate(seed)
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=True)
    files = {"units.csv": d.units, "schedule.csv": d.schedule, "rates.csv": d.rates}
    files.update({f"trends/{k}.csv": v for k, v in d.trends.items()})
    files["policy.toml"] = POLICY_TOML
    if not inputs_only:
        an = analyze(load_text(*d.texts()), default_policy())
        files.update({"out/findings.csv": findings_csv(an), "out/report.txt": to_text(an),
                      "out/report.json": to_json(an), "out/report.html": to_html(an)})
    out = []
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
        out.append(p)
    return out


def epoch_minutes(utc: datetime) -> int:
    return int((utc - EPOCH).total_seconds()) // 60
