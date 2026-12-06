"""Read a folder: units.csv, schedule.csv, rates.csv and trends/<unit>.csv.

Reference files (units, schedule, rates) must be right: any error stops the run with its line
number. Trend rows with an error are left out and listed as data-quality issues DQ001 to
DQ003, so one bad export line never stops the review.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from hvac_fdd.model import (
    DAY_NAMES,
    EPOCH,
    PERCENTS,
    RATE_COLUMNS,
    SCHEDULE_COLUMNS,
    STEP,
    TEMPS,
    TREND_COLUMNS,
    UNIT_COLUMNS,
    Inputs,
    Issue,
    Rate,
    Sample,
    ScheduleRow,
    Unit,
)

FILES = ("units.csv", "schedule.csv", "rates.csv")
REQUIRED = {"units.csv": UNIT_COLUMNS, "schedule.csv": SCHEDULE_COLUMNS,
            "rates.csv": RATE_COLUMNS, **{f"trends ({k})": v for k, v in TREND_COLUMNS.items()}}
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?[+-]\d{2}:\d{2}$")
UNIT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
TEMP_RANGE = (-40.0, 150.0)


class InputError(ValueError):
    pass


def _rows(text: str, name: str, columns: tuple[str, ...]) -> list[tuple[int, dict[str, str]]]:
    text = text.lstrip("﻿")
    reader = csv.DictReader(io.StringIO(text))
    head = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in columns if c not in head]
    if missing:
        raise InputError(f"{name}: missing column {missing[0]}")
    out = []
    for row in reader:
        clean = {(k or "").strip(): (v or "").strip() for k, v in row.items() if k is not None}
        if not any(clean.values()):
            continue
        out.append((reader.line_num, clean))
    return out


def _date(v: str, where: str) -> date:
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError
        return date.fromisoformat(v)
    except ValueError:
        raise InputError(f"{where}: unreadable date {v!r} (use YYYY-MM-DD)") from None


def _float(v: str, where: str, low: float | None = None, high: float | None = None) -> float:
    try:
        x = float(v)
    except ValueError:
        raise InputError(f"{where}: unreadable number {v!r}") from None
    if x != x or (low is not None and x < low) or (high is not None and x > high):
        raise InputError(f"{where}: {v!r} is out of range")
    return x


def parse_units(text: str) -> dict[str, Unit]:
    units: dict[str, Unit] = {}
    for line, r in _rows(text, "units.csv", UNIT_COLUMNS):
        w = f"units.csv line {line}"
        name = r["unit"]
        if not UNIT_NAME.match(name):
            raise InputError(f"{w}: unreadable unit name {name!r}")
        if name in units:
            raise InputError(f"{w}: unit {name} listed twice")
        kind = r["type"].upper()
        if kind not in TREND_COLUMNS:
            raise InputError(f"{w}: type must be AHU or RTU, got {r['type']!r}")
        units[name] = Unit(
            name=name, type=kind, serves=r["serves"],
            airflow_cfm=_float(r["airflow_cfm"], w, 1), fan_kw=_float(r["fan_kw"], w, 0),
            cooling_tons=_float(r["cooling_tons"], w, 0),
            cooling_kw_per_ton=_float(r["cooling_kw_per_ton"], w, 0.1, 5),
            heating_mbh=_float(r["heating_mbh"], w, 0),
            heating_efficiency=_float(r["heating_efficiency"], w, 0.3, 1.0),
            min_oa_pct=_float(r["min_oa_pct"], w, 0, 100), peer_group=r["peer_group"])
    if not units:
        raise InputError("units.csv: no units")
    return units


def _clock(v: str, where: str, end: bool = False) -> int:
    m = re.fullmatch(r"(\d{2}):(\d{2})", v)
    if not m:
        raise InputError(f"{where}: unreadable time {v!r} (use HH:MM)")
    h, mi = int(m.group(1)), int(m.group(2))
    if mi > 59 or h > 24 or (h == 24 and (mi or not end)):
        raise InputError(f"{where}: unreadable time {v!r}")
    return h * 60 + mi


def _days(v: str, where: str) -> frozenset[int]:
    out: set[int] = set()
    for part in v.split(","):
        part = part.strip().title()
        if "-" in part:
            a, _, b = part.partition("-")
            if a not in DAY_NAMES or b not in DAY_NAMES:
                raise InputError(f"{where}: unreadable days {v!r} (use Mon-Fri, Sat, Sun)")
            i, j = DAY_NAMES.index(a), DAY_NAMES.index(b)
            if j < i:
                raise InputError(f"{where}: day range {part!r} runs backwards")
            out.update(range(i, j + 1))
        elif part in DAY_NAMES:
            out.add(DAY_NAMES.index(part))
        else:
            raise InputError(f"{where}: unreadable days {v!r} (use Mon-Fri, Sat, Sun)")
    return frozenset(out)


def parse_schedule(text: str, units: dict[str, Unit]) -> list[ScheduleRow]:
    out = []
    for line, r in _rows(text, "schedule.csv", SCHEDULE_COLUMNS):
        w = f"schedule.csv line {line}"
        if r["unit"] not in units:
            raise InputError(f"{w}: unknown unit {r['unit']!r}")
        start, end = _clock(r["start"], w), _clock(r["end"], w, end=True)
        if end <= start:
            raise InputError(f"{w}: end {r['end']} is not after start {r['start']}")
        out.append(ScheduleRow(r["unit"], _date(r["effective_from"], w), _days(r["days"], w),
                               start, end, f"{r['days']} {r['start']}-{r['end']}"))
    named = {s.unit for s in out}
    for u in units:
        if u not in named:
            raise InputError(f"schedule.csv: no schedule for unit {u}")
    return sorted(out, key=lambda s: (s.unit, s.effective_from, min(s.days), s.start))


def parse_rates(text: str) -> list[Rate]:
    out = []
    for line, r in _rows(text, "rates.csv", RATE_COLUMNS):
        w = f"rates.csv line {line}"
        out.append(Rate(_date(r["effective_from"], w),
                        _float(r["electric_per_kwh"].lstrip("$"), w, 0, 10),
                        _float(r["gas_per_therm"].lstrip("$"), w, 0, 100)))
    if not out:
        raise InputError("rates.csv: no rates")
    out.sort(key=lambda x: x.effective_from)
    for a, b in zip(out, out[1:], strict=False):
        if a.effective_from == b.effective_from:
            raise InputError(f"rates.csv: two rates from {a.effective_from}")
    return out


def parse_stamp(v: str) -> tuple[int, int] | None:
    """(UTC minutes, offset minutes) from an ISO 8601 time with offset, or None."""
    if not STAMP.match(v):
        return None
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        return None
    off = dt.utcoffset()
    if off is None:
        return None
    offset = int(off.total_seconds()) // 60
    local = dt.replace(tzinfo=None)
    t = int((local - EPOCH - timedelta(minutes=offset)).total_seconds()) // 60
    if dt.second or t % STEP:
        return None
    return t, offset


def parse_trend(text: str, unit: Unit) -> tuple[list[Sample], list[Issue], int]:
    name = f"trends/{unit.name}.csv"
    cols = TREND_COLUMNS[unit.type]
    rows = _rows(text, name, cols)
    issues: list[Issue] = []
    seen: set[int] = set()
    out: list[Sample] = []
    for line, r in rows:
        st = parse_stamp(r["timestamp"])
        if st is None:
            issues.append(Issue(name, line, "DQ001", "timestamp",
                                f"unreadable timestamp {r['timestamp']!r}", unit=unit.name))
            continue
        v: dict[str, float | None] = {}
        bad = ""
        for c in cols[1:]:
            raw = r.get(c, "")
            if raw == "":
                v[c] = None
                continue
            try:
                x = float(raw)
            except ValueError:
                bad = f"{c} {raw!r} is not a number"
                break
            if x != x:
                bad = f"{c} {raw!r} is not a number"
            elif c in TEMPS and not TEMP_RANGE[0] <= x <= TEMP_RANGE[1]:
                bad = f"{c} {raw} F is outside -40 to 150 F (a sensor error code?)"
            elif c in PERCENTS and not 0 <= x <= 100:
                bad = f"{c} {raw}% is outside 0 to 100"
            elif c in ("fan_status",) and x not in (0, 1):
                bad = f"{c} {raw} is not 0 or 1"
            elif c in ("comp_stage", "heat_stage", "comp_starts") and (x < 0 or x != int(x)):
                bad = f"{c} {raw} is not a whole number of zero or more"
            if bad:
                break
            v[c] = x
        if bad:
            issues.append(Issue(name, line, "DQ002", bad.split()[0], bad, unit=unit.name))
            continue
        t, off = st
        if t in seen:
            issues.append(Issue(name, line, "DQ003", "timestamp",
                                f"duplicate timestamp {r['timestamp']}", unit=unit.name))
            continue
        seen.add(t)
        out.append(Sample(t, off, v, line))
    out.sort(key=lambda s: s.t)
    return out, issues, len(rows)


def load_text(units_text: str, schedule_text: str, rates_text: str,
              trends: dict[str, str]) -> Inputs:
    units = parse_units(units_text)
    schedule = parse_schedule(schedule_text, units)
    rates = parse_rates(rates_text)
    inp = Inputs(units, schedule, rates, {})
    for name, unit in units.items():
        if name not in trends:
            raise InputError(f"trends/{name}.csv: missing trend file for unit {name}")
        samples, issues, n = parse_trend(trends[name], unit)
        inp.trends[name] = samples
        inp.issues.extend(issues)
        inp.rows_read[name] = n
    extra = sorted(set(trends) - set(units))
    if extra:
        raise InputError(f"trends/{extra[0]}.csv: unit {extra[0]} is not in units.csv")
    return inp


def read_folder(folder: str | Path) -> tuple[str, str, str, dict[str, str]]:
    root = Path(folder)
    if not root.is_dir():
        raise InputError(f"not a folder: {root}")
    texts = []
    for f in FILES:
        p = root / f
        if not p.is_file():
            raise InputError(f"{f}: file not found in {root}")
        texts.append(p.read_text(encoding="utf-8"))
    tdir = root / "trends"
    if not tdir.is_dir():
        raise InputError(f"trends: folder not found in {root}")
    trends = {p.stem: p.read_text(encoding="utf-8") for p in sorted(tdir.glob("*.csv"))}
    return texts[0], texts[1], texts[2], trends


def load(folder: str | Path) -> Inputs:
    return load_text(*read_folder(folder))
