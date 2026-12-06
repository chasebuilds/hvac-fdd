"""The generator: deterministic, realistic enough to be noisy, and its planted behaviour is
found by the rules without being perfect."""

import csv
import io
from datetime import date, datetime, timedelta

import pytest
from helpers import demo_run

from hvac_fdd import demo
from hvac_fdd.model import AHU_COLUMNS, RTU_COLUMNS

D, AN = demo_run()
UNITS = [u[0] for u in demo.UNITS]
KIND = {u[0]: u[1] for u in demo.UNITS}
FOUND = {(f.unit, f.rule, f.point) for f in AN.findings}


def rows(unit):
    return list(csv.DictReader(io.StringIO(D.trends[unit])))


ROWS = {u: rows(u) for u in UNITS}


def test_generate_is_deterministic():
    again = demo.generate()
    assert again.trends == D.trends and again.units == D.units


def test_another_seed_differs():
    other = demo.generate(7)
    assert other.trends["AHU-1"] != D.trends["AHU-1"] and other.units == D.units


def test_window_and_dst_constants():
    assert demo.START.weekday() == 0 and demo.DAYS == 140
    assert demo.START + timedelta(days=demo.DAYS - 1) == date(2026, 6, 28)
    assert demo.DST_DAY == date(2026, 3, 8) and demo.DST_DAY.weekday() == 6


@pytest.mark.parametrize("unit", UNITS)
def test_columns(unit):
    head = D.trends[unit].splitlines()[0].split(",")
    assert tuple(head) == (AHU_COLUMNS if KIND[unit] == "AHU" else RTU_COLUMNS)


@pytest.mark.parametrize("unit", UNITS)
def test_first_and_last_timestamps(unit):
    r = ROWS[unit]
    assert r[0]["timestamp"].startswith("2026-02-09T00:")
    assert r[-1]["timestamp"].startswith("2026-06-28T23:")


@pytest.mark.parametrize("unit", UNITS)
def test_offsets_follow_daylight_saving(unit):
    for r in ROWS[unit]:
        ts = r["timestamp"]
        if not ts[:4].isdigit() or ts[4] != "-" or "T" not in ts:
            continue
        day = ts[:10]
        if day < "2026-03-08":
            assert ts.endswith("-05:00"), ts
        elif day > "2026-03-08":
            assert ts.endswith("-04:00"), ts


@pytest.mark.parametrize("unit", UNITS)
def test_spring_forward_day_has_no_two_oclock(unit):
    on_day = [r["timestamp"] for r in ROWS[unit] if r["timestamp"].startswith("2026-03-08")]
    assert not any(t[11:13] == "02" for t in on_day)
    assert 85 <= len(on_day) <= 92


@pytest.mark.parametrize("unit", UNITS)
@pytest.mark.parametrize("col", ["oat", "rat", "sat"])
def test_trends_are_not_straight_lines(unit, col):
    vals = [float(r[col]) for r in ROWS[unit][:2000] if r[col] not in ("", "999.9")]
    same = sum(1 for a, b in zip(vals, vals[1:], strict=False) if a == b)
    assert len(set(vals)) > 100 and same / len(vals) < 0.25


@pytest.mark.parametrize("unit", UNITS)
def test_single_samples_are_missing(unit):
    n = len(AN.inputs.trends[unit])
    assert 0 < AN.totals["expected"] // len(UNITS) - n < 300


@pytest.mark.parametrize("unit", [u for u in UNITS if KIND[u] == "AHU"])
def test_ahu_valves_and_damper_move(unit):
    damper = {r["oa_damper"] for r in ROWS[unit]}
    clg = {r["clg_valve"] for r in ROWS[unit]}
    assert len(damper) > 30 and len(clg) > 30


def test_weather_spans_a_season():
    oat = [float(r["oat"]) for r in ROWS["AHU-1"]]
    feb = [float(r["oat"]) for r in ROWS["AHU-1"] if r["timestamp"].startswith("2026-02")]
    jun = [float(r["oat"]) for r in ROWS["AHU-1"] if r["timestamp"].startswith("2026-06")]
    assert min(oat) < 25 and max(oat) > 85
    assert sum(jun) / len(jun) - sum(feb) / len(feb) > 30


def test_weather_days_differ():
    wx = demo.Weather(demo.SEED)
    highs = [max(wx.at(datetime(2026, 4, 1) + timedelta(days=k, hours=h)) for h in range(24))
             for k in range(14)]
    assert max(highs) - min(highs) > 8


def test_rtu_compressor_cycles_normally():
    starts = [int(r["comp_starts"]) for r in ROWS["RTU-1"]]
    assert sum(starts) > 100 and max(starts) <= 1


def test_utc_of_local_and_iso():
    assert demo.iso(datetime(2026, 3, 8, 7, 0)) == "2026-03-08T03:00-04:00"
    assert demo.iso(datetime(2026, 3, 8, 6, 45)) == "2026-03-08T01:45-05:00"
    assert demo.utc_of_local(datetime(2026, 2, 9)) == datetime(2026, 2, 9, 5)
    assert demo.utc_of_local(datetime(2026, 6, 1)) == datetime(2026, 6, 1, 4)


# ---- planted behaviour is found ----

EXPECTED = {("AHU-1", "HV001", ""), ("AHU-1", "HV002", ""), ("AHU-1", "HV003", ""),
            ("AHU-1", "HV005", ""), ("AHU-1", "HV008", "mat"), ("AHU-1", "HV010", ""),
            ("AHU-2", "HV002", ""), ("AHU-2", "HV003", ""), ("AHU-2", "HV005", ""),
            ("AHU-3", "HV009", "rat"), ("AHU-4", "HV006", ""), ("RTU-1", "HV010", ""),
            ("RTU-2", "HV007", "")}


def test_main_seed_findings_are_exactly_the_planted_ones():
    assert FOUND == EXPECTED


def test_data_quality_rows_are_planted():
    from collections import Counter

    assert Counter(i.rule for i in AN.inputs.issues) == demo.PLANTED_DQ


def test_story_units_and_rules():
    got = {s["unit"]: s["rule"] for s in AN.stories}
    assert set(got) == set(demo.STORY_UNITS)
    for unit, rules in demo.STORY_UNITS.items():
        assert got[unit] in rules


@pytest.mark.parametrize("unit", list(demo.STORY_UNITS))
def test_story_faults_do_not_fire_every_day(unit):
    s = next(x for x in AN.stories if x["unit"] == unit)
    assert 40 <= s["share_pct"] < 100 and s["days"] < s["running_days"]


def test_damper_story_starts_with_the_stick():
    s = next(x for x in AN.stories if x["unit"] == demo.STUCK_UNIT)
    assert 0 <= (s["first_day"] - demo.STICK_DATE).days <= 7


def test_after_hours_story_starts_with_the_schedule_change():
    s = next(x for x in AN.stories if x["unit"] == demo.NIGHT_UNIT)
    assert s["first_day"] == demo.SCHEDULE_CHANGE


def test_short_cycle_story_starts_in_summer():
    s = next(x for x in AN.stories if x["unit"] == demo.CYCLE_UNIT)
    assert 0 <= (s["first_day"] - demo.SHORT_CYCLE_FROM).days <= 14


def test_drift_story_starts_after_the_drift_builds():
    s = next(x for x in AN.stories if x["unit"] == demo.DRIFT_UNIT)
    assert (s["first_day"] - demo.DRIFT_FROM).days > 30


def test_no_after_hours_before_the_change():
    f = next(f for f in AN.findings if (f.unit, f.rule) == (demo.NIGHT_UNIT, "HV006"))
    assert min(f.days) >= demo.SCHEDULE_CHANGE


def test_fight_days_found():
    f = next(f for f in AN.findings if (f.unit, f.rule) == (demo.FIGHT_UNIT, "HV001"))
    assert sorted(f.days) == sorted(demo.FIGHT_DAYS)


def test_flatline_found():
    f = next(f for f in AN.findings if (f.unit, f.rule) == (demo.FLAT_UNIT, "HV008"))
    assert f.point == demo.FLAT_POINT and f.occurrences == 1
    assert f.first.startswith(demo.FLAT_FROM.strftime("%Y-%m-%d"))


@pytest.mark.parametrize("unit,start,end", demo.GAPS)
def test_gaps_found(unit, start, end):
    f = next(f for f in AN.findings if (f.unit, f.rule) == (unit, "HV010"))
    assert f.first.startswith(start.strftime("%Y-%m-%d %H:%M"))
    assert f.hours == (end - start).total_seconds() / 3600


def test_dst_is_not_a_gap():
    assert not any(f.rule == "HV010" and date(2026, 3, 8) in f.days for f in AN.findings)


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_stories_hold_on_other_seeds(seed):
    _, an = demo_run(seed)
    got = {s["unit"]: s["rule"] for s in an.stories}
    assert set(got) == set(demo.STORY_UNITS), got
    for unit, rules in demo.STORY_UNITS.items():
        assert got[unit] in rules
    assert all(s["share_pct"] < 100 or s["unit"] == demo.DRIFT_UNIT for s in an.stories)
