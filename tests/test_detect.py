"""Every rule fires on a crafted case and stays quiet on the clean one; persistence and
settling keep short blips quiet; DST and missing data behave."""

from datetime import datetime, timedelta

import pytest
from helpers import (
    POLICY,
    RATES_CSV,
    SCHEDULE_CSV,
    UNITS_CSV,
    finding,
    found,
    iso,
    peer_texts,
    policy,
    rtu_row,
    run,
    set_in,
)

from hvac_fdd.analysis import analyze
from hvac_fdd.detect import gaps, runs, starts_last_hour
from hvac_fdd.loader import load_text
from hvac_fdd.model import AHU_COLUMNS, RTU_COLUMNS, Sample


def test_clean_site_fires_nothing():
    assert found() == set()


@pytest.mark.parametrize("days", [1, 2, 5, 7, 14])
def test_clean_site_fires_nothing_over_days(days):
    assert found(days=days) == set()


# ---- runs ----

def _samples(ts):
    return [Sample(t, -300, {}, i) for i, t in enumerate(ts)]


@pytest.mark.parametrize("marks,minimum,want", [
    ([1, 1, 1, 1], 60, [[0, 1, 2, 3]]),
    ([1, 1, 1], 60, []),
    ([1, 1, 1], 45, [[0, 1, 2]]),
    ([1, 1, 0, 1, 1], 30, [[0, 1], [3, 4]]),
    ([1, 1, 0, 1, 1], 45, []),
    ([0, 0, 0], 15, []),
    ([1], 15, [[0]]),
    ([0, 1, 1, 1, 1, 0], 60, [[1, 2, 3, 4]]),
])
def test_runs_on_consecutive_samples(marks, minimum, want):
    s = _samples([15 * i for i in range(len(marks))])
    assert runs(s, [bool(m) for m in marks], minimum) == want


def test_runs_bridge_one_missing_sample():
    s = _samples([0, 15, 45, 60])  # 30 is missing
    assert runs(s, [True] * 4, 60) == [[0, 1, 2, 3]]


def test_runs_do_not_bridge_two_missing_samples():
    s = _samples([0, 15, 60, 75])  # 30 and 45 missing
    assert runs(s, [True] * 4, 30) == [[0, 1], [2, 3]]


def test_runs_custom_bridge():
    s = _samples([0, 15, 45, 60])
    assert runs(s, [True] * 4, 30, bridge=15) == [[0, 1], [2, 3]]


# ---- HV001 simultaneous heating and cooling ----

def test_hv001_fires():
    assert found(ahu=set_in(8, 0, 10, 0, htg_valve=20, clg_valve=30)) == {("AHU-T", "HV001", "")}


@pytest.mark.parametrize("h,c", [(5, 30), (30, 5), (0, 0), (100, 0)])
def test_hv001_quiet_when_one_valve_closed(h, c):
    assert found(ahu=set_in(8, 0, 10, 0, htg_valve=h, clg_valve=c)) == set()


@pytest.mark.parametrize("end_min,fires", [(45, False), (60, True), (75, True)])
def test_hv001_persistence(end_min, fires):
    end = 8 * 60 + end_min
    fn = set_in(8, 0, end // 60, end % 60, htg_valve=20, clg_valve=30)
    assert (("AHU-T", "HV001", "") in found(ahu=fn)) is fires


def test_hv001_persistence_is_configurable():
    fn = set_in(8, 0, 8, 30, htg_valve=20, clg_valve=30)
    assert found(ahu=fn) == set()
    assert found(policy(min_minutes={"HV001": 30}), ahu=fn) == {("AHU-T", "HV001", "")}


def test_hv001_waits_for_the_fan_to_settle():
    assert found(ahu=set_in(6, 0, 6, 45, htg_valve=20, clg_valve=30)) == set()
    assert found(policy(settle_minutes=0), ahu=set_in(6, 0, 7, 0, htg_valve=20,
                                                      clg_valve=30)) == {("AHU-T", "HV001", "")}


def test_hv001_rtu_stages():
    assert found(rtu=set_in(9, 0, 11, 0, heat_stage=1, comp_stage=1)) == {("RTU-T", "HV001", "")}
    assert found(rtu=set_in(9, 0, 11, 0, heat_stage=1, comp_stage=0)) == set()


def test_hv001_threshold_is_configurable():
    fn = set_in(8, 0, 10, 0, htg_valve=8, clg_valve=8)
    assert found(ahu=fn) == {("AHU-T", "HV001", "")}
    assert found(policy(valve_open_pct=10), ahu=fn) == set()


def test_hv001_hours_occurrences_and_seen():
    def fn(i, local, row):
        if 8 <= local.hour < 10 or 13 <= local.hour < 14:
            row.update(htg_valve=20, clg_valve=30)
    f = finding(run(ahu=fn), "AHU-T", "HV001")
    assert f.occurrences == 2 and f.hours == 3.0
    assert f.first == "2026-01-05 08:00 -05:00" and f.last == "2026-01-05 13:45 -05:00"


def test_hv001_missing_row_is_bridged_but_not_counted():
    def fn(i, local, row):
        if 8 <= local.hour < 10:
            row.update(htg_valve=20, clg_valve=30)
        if local.hour == 9 and local.minute == 0:
            return False
    f = finding(run(ahu=fn), "AHU-T", "HV001")
    assert f.occurrences == 1 and f.hours == 1.75


def test_hv001_blank_value_breaks_the_run():
    def fn(i, local, row):
        if 8 <= local.hour < 10:
            row.update(htg_valve=20, clg_valve=30)
        if (local.hour, local.minute) == (8, 45):
            row["clg_valve"] = ""
    f = finding(run(ahu=fn), "AHU-T", "HV001")
    assert f.occurrences == 1 and f.hours == 1.0  # 09:00 to 09:45 only


# ---- HV002 economizer should be open ----

def test_hv002_fires():
    assert found(ahu=set_in(9, 0, 11, 0, oat=55.0, clg_valve=30)) == {("AHU-T", "HV002", "")}


@pytest.mark.parametrize("kw", [{"oa_damper": 90}, {"oat": 66.0}, {"clg_valve": 8},
                                {"oat": 71.0}, {"oa_damper": 80}])
def test_hv002_quiet(kw):
    values = {"oat": 55.0, "clg_valve": 30, **kw}
    assert ("AHU-T", "HV002", "") not in found(ahu=set_in(9, 0, 11, 0, **values))


def test_hv002_high_limit_is_configurable():
    fn = set_in(9, 0, 11, 0, oat=62.0, clg_valve=30)
    assert ("AHU-T", "HV002", "") in found(ahu=fn)
    assert ("AHU-T", "HV002", "") not in found(policy(econ_high_limit_f=60), ahu=fn)


def test_hv002_not_for_rtu():
    assert found(rtu=set_in(9, 0, 11, 0, oat=55.0, comp_stage=1)) == set()


# ---- HV003 economizer open when it should be at minimum ----

def test_hv003_fires_heating():
    fn = set_in(9, 0, 11, 0, oat=30.0, htg_valve=30, oa_damper=60, mat=55.0)
    assert found(ahu=fn) == {("AHU-T", "HV003", "")}


def test_hv003_fires_cooling_with_hot_outdoor_air():
    fn = set_in(9, 0, 11, 0, oat=85.0, clg_valve=40, oa_damper=60, mat=77.0)
    assert found(ahu=fn) == {("AHU-T", "HV003", "")}


@pytest.mark.parametrize("kw", [{"oa_damper": 35}, {"htg_valve": 10}, {"oat": 71.0}])
def test_hv003_quiet_heating(kw):
    values = {"oat": 30.0, "htg_valve": 30, "oa_damper": 60, "mat": 55.0, **kw}
    assert ("AHU-T", "HV003", "") not in found(ahu=set_in(9, 0, 11, 0, **values))


def test_hv003_quiet_when_economizing_without_heat():
    fn = set_in(9, 0, 11, 0, oat=55.0, oa_damper=100, clg_valve=20, mat=55.0)
    assert found(ahu=fn) == set()


def test_hv003_uses_unit_minimum():
    fn = set_in(9, 0, 11, 0, oat=30.0, htg_valve=30, oa_damper=40, mat=55.0)
    assert ("AHU-T", "HV003", "") in found(ahu=fn)
    units = UNITS_CSV.replace("0.8,20,\nRTU", "0.8,30,\nRTU")
    assert ("AHU-T", "HV003", "") not in found(ahu=fn, units=units)


# ---- HV004 mixed air bounds ----

@pytest.mark.parametrize("mat,fires", [(40.0, True), (47.4, True), (47.6, False), (74.4, False),
                                       (74.6, True), (60.0, False)])
def test_hv004_bounds(mat, fires):
    fn = set_in(9, 0, 11, 0, oat=50.0, mat=mat)
    assert (("AHU-T", "HV004", "") in found(ahu=fn)) is fires


def test_hv004_needs_spread_between_outdoor_and_return():
    assert found(ahu=set_in(9, 0, 11, 0, oat=68.0, mat=60.0)) == set()
    assert ("AHU-T", "HV004", "") in found(ahu=set_in(9, 0, 11, 0, oat=65.0, mat=58.0))


def test_hv004_quiet_with_fan_off():
    assert found(ahu=set_in(20, 0, 23, 0, mat=20.0)) == set()


# ---- HV005 supply air off setpoint ----

@pytest.mark.parametrize("sat,fires", [(58.5, True), (51.5, True), (57.9, False), (52.1, False)])
def test_hv005_tolerance(sat, fires):
    assert (("AHU-T", "HV005", "") in found(ahu=set_in(9, 0, 11, 0, sat=sat))) is fires


@pytest.mark.parametrize("minutes,fires", [(105, False), (120, True), (180, True)])
def test_hv005_persistence(minutes, fires):
    end = 9 * 60 + minutes
    fn = set_in(9, 0, end // 60, end % 60, sat=60.0)
    assert (("AHU-T", "HV005", "") in found(ahu=fn)) is fires


def test_hv005_not_for_rtu():
    assert found(rtu=set_in(9, 0, 12, 0, sat=50.0)) == set()


# ---- HV006 after hours ----

@pytest.mark.parametrize("start,end,fires", [
    ((20, 0), (22, 0), True), ((20, 0), (20, 45), False), ((20, 0), (21, 0), True),
    ((4, 0), (6, 0), False), ((3, 30), (6, 0), False), ((3, 0), (6, 0), True),
    ((18, 0), (18, 30), False), ((18, 0), (19, 15), False), ((18, 0), (19, 30), True),
])
def test_hv006_windows(start, end, fires):
    fn = set_in(*start, *end, fan_status=1, fan_speed=50)
    assert (("AHU-T", "HV006", "") in found(ahu=fn)) is fires


def test_hv006_rtu():
    assert found(rtu=set_in(21, 0, 23, 0, fan_status=1)) == {("RTU-T", "HV006", "")}


def test_hv006_weekend_runtime():
    def fn(i, local, row):
        if local.weekday() == 5 and 10 <= local.hour < 12:
            row.update(fan_status=1, fan_speed=50)
    f = finding(run(ahu=fn, days=7), "AHU-T", "HV006")
    assert f.hours == 2.0 and f.first.startswith("2026-01-10 10:00")


def test_hv006_grace_is_configurable():
    fn = set_in(4, 0, 6, 0, fan_status=1, fan_speed=50)
    assert found(ahu=fn) == set()
    assert ("AHU-T", "HV006", "") in found(policy(warmup_minutes=30), ahu=fn)


def test_hv006_follows_a_schedule_change():
    sched = SCHEDULE_CSV + "AHU-T,2026-01-07,Mon-Fri,06:00,12:00\n"

    def fn(i, local, row):
        if local.weekday() < 5 and 6 <= local.hour < 18:
            row.update(fan_status=1, fan_speed=60, oat=50 + 0.1 * (i % 2), mat=67.6)
    f = finding(run(ahu=fn, days=5, schedule=sched), "AHU-T", "HV006")
    assert f.first.startswith("2026-01-07 12:30") and f.occurrences == 3


# ---- HV007 short cycling ----

@pytest.mark.parametrize("per_interval,fires", [(1, False), (2, True), (3, True)])
def test_hv007_starts(per_interval, fires):
    fn = set_in(12, 0, 14, 0, comp_starts=per_interval, comp_stage=1)
    assert (("RTU-T", "HV007", "") in found(rtu=fn)) is fires


@pytest.mark.parametrize("minutes,fires", [(45, False), (60, False), (90, True), (120, True)])
def test_hv007_persistence(minutes, fires):
    end = 12 * 60 + minutes
    fn = set_in(12, 0, end // 60, end % 60, comp_starts=3, comp_stage=1)
    assert (("RTU-T", "HV007", "") in found(rtu=fn)) is fires


def test_hv007_limit_is_configurable():
    fn = set_in(12, 0, 14, 0, comp_starts=2, comp_stage=1)
    assert ("RTU-T", "HV007", "") not in found(policy(max_starts_per_hour=8), rtu=fn)


def test_hv007_records_peak():
    an = run(rtu=set_in(12, 0, 14, 0, comp_starts=3, comp_stage=1))
    assert "up to 12 starts an hour" in finding(an, "RTU-T", "HV007").text


def test_starts_last_hour_rolls():
    s = [Sample(15 * i, 0, {"comp_starts": x}, i) for i, x in enumerate([1, 2, 0, 1, 3, 0])]
    assert starts_last_hour(s) == [1, 3, 3, 4, 6, 4]


def test_starts_last_hour_with_missing_sample():
    s = [Sample(t, 0, {"comp_starts": 2}, i) for i, t in enumerate([0, 15, 60, 75])]
    assert starts_last_hour(s) == [2, 4, 4, 4]


# ---- HV008 flatline ----

@pytest.mark.parametrize("point", ["oat", "rat", "mat", "sat"])
def test_hv008_ahu_points(point):
    fn = set_in(8, 0, 15, 0, **{point: 61.3})
    assert ("AHU-T", "HV008", point) in found(ahu=fn)


@pytest.mark.parametrize("point", ["oat", "rat", "sat"])
def test_hv008_rtu_points(point):
    fn = set_in(8, 0, 15, 0, **{point: 61.3})
    assert ("RTU-T", "HV008", point) in found(rtu=fn)


@pytest.mark.parametrize("hours,fires", [(5, False), (6, False), (7, True)])
def test_hv008_persistence(hours, fires):
    fn = set_in(8, 0, 8 + hours, 0, oat=41.0)
    assert (("AHU-T", "HV008", "oat") in found(ahu=fn)) is fires


def test_hv008_value_in_text():
    an = run(ahu=set_in(8, 0, 16, 0, oat=41.0))
    assert "held at 41.0 F" in finding(an, "AHU-T", "HV008", "oat").text


def test_hv008_points_are_configurable():
    fn = set_in(8, 0, 16, 0, oat=41.0)
    assert ("AHU-T", "HV008", "oat") not in found(policy(flatline_points=("sat",)), ahu=fn)


def test_hv008_does_not_bridge_a_gap():
    def fn(i, local, row):
        if 8 <= local.hour < 16:
            row["oat"] = 41.0
        if (local.hour, local.minute) == (12, 0):
            return False
    assert ("AHU-T", "HV008", "oat") not in found(ahu=fn)


# ---- HV009 drift ----

def _peer(drift=None, pol=POLICY, **kw):
    return analyze(load_text(*peer_texts(drift=drift, **kw)), pol)


def test_hv009_quiet_with_steady_offsets():
    assert _peer().findings == []


def test_hv009_fires_on_the_drifting_unit_only():
    an = _peer(lambda d: max(0, d - 14) * 0.2)
    assert [(f.unit, f.rule, f.point) for f in an.findings] == [("AHU-D", "HV009", "rat")]


def test_hv009_negative_drift():
    an = _peer(lambda d: -max(0, d - 14) * 0.2)
    f = finding(an, "AHU-D", "HV009", "rat")
    assert "moved from" in f.text and "-" in f.text.split("to ")[1]


def test_hv009_small_drift_is_quiet():
    assert _peer(lambda d: max(0, d - 14) * 0.03).findings == []


def test_hv009_limit_is_configurable():
    assert _peer(lambda d: max(0, d - 14) * 0.08).findings == []
    assert _peer(lambda d: max(0, d - 14) * 0.08, policy(drift_limit_f=0.8)).findings


def test_hv009_step_change_needs_min_days():
    an = _peer(lambda d: 5.0 if 30 <= d < 33 else 0.0, policy(drift_window_days=1))
    assert an.findings == []
    an = _peer(lambda d: 5.0 if 30 <= d < 40 else 0.0, policy(drift_window_days=1))
    assert [f.rule for f in an.findings] == ["HV009"]


def test_hv009_needs_three_peers():
    units, sched, rates, t = peer_texts(drift=lambda d: max(0, d - 14) * 0.3)
    units = "\n".join(units.splitlines()[:3]) + "\n"
    sched = "\n".join(sched.splitlines()[:3]) + "\n"
    del t["AHU-C"], t["AHU-D"]
    assert analyze(load_text(units, sched, rates, t), POLICY).findings == []


# ---- HV010 gaps ----

@pytest.mark.parametrize("minutes,fires", [(15, False), (45, False), (60, True), (180, True)])
def test_hv010_gap_length(minutes, fires):
    def fn(i, local, row):
        m = local.hour * 60 + local.minute
        return False if 600 <= m < 600 + minutes else None
    assert (("AHU-T", "HV010", "") in found(ahu=fn)) is fires


def test_hv010_hours_and_seen():
    def fn(i, local, row):
        return False if 10 <= local.hour < 13 else None
    f = finding(run(ahu=fn), "AHU-T", "HV010")
    assert f.hours == 3.0 and f.first.startswith("2026-01-05 10:00")
    assert f.last.startswith("2026-01-05 12:45")


def test_hv010_missing_end_of_file():
    def fn(i, local, row):
        return False if local.hour >= 22 else None
    f = finding(run(ahu=fn), "AHU-T", "HV010")
    assert f.hours == 2.0


def test_gaps_function():
    s = [Sample(t, -300, {}, 0) for t in (0, 15, 90, 105)]
    assert gaps(s, 0, 150, 60) == [([30, 45, 60, 75], -300)]
    assert gaps(s, 0, 105, 75) == []
    assert gaps([], 0, 45, 15) == [([0, 15, 30, 45], 0)]


def test_gap_threshold_configurable():
    def fn(i, local, row):
        return False if (local.hour, local.minute) in ((10, 0), (10, 15)) else None
    assert found(ahu=fn) == set()
    assert ("AHU-T", "HV010", "") in found(policy(gap_minutes=30), ahu=fn)


# ---- daylight saving ----

def _dst_trend(kind, start_utc, hours, fn=None):
    cols = AHU_COLUMNS if kind == "AHU" else RTU_COLUMNS
    from helpers import ahu_row
    base = ahu_row if kind == "AHU" else rtu_row
    lines = [",".join(cols)]
    for i in range(hours * 4):
        utc = start_utc + timedelta(minutes=15 * i)
        off = -240 if datetime(2026, 3, 8, 7) <= utc < datetime(2026, 11, 1, 6) else -300
        local = utc + timedelta(minutes=off)
        row = base(i, local)
        if fn:
            fn(i, local, row)
        lines.append(",".join([iso(local, off)] + [
            f"{row[c]:.1f}" if isinstance(row[c], float) else str(row[c]) for c in cols[1:]]))
    return "\n".join(lines) + "\n"


def _dst_run(start_utc, hours, ahu=None):
    t = {"AHU-T": _dst_trend("AHU", start_utc, hours, ahu),
         "RTU-T": _dst_trend("RTU", start_utc, hours)}
    return analyze(load_text(UNITS_CSV, SCHEDULE_CSV, RATES_CSV, t), POLICY)


def test_spring_forward_is_not_a_gap_or_duplicate():
    an = _dst_run(datetime(2026, 3, 7, 5), 72)
    assert an.findings == [] and an.inputs.issues == []
    assert len(an.inputs.trends["AHU-T"]) == 288


def test_fall_back_is_not_a_gap_or_duplicate():
    an = _dst_run(datetime(2026, 10, 31, 4), 72)
    assert an.findings == [] and an.inputs.issues == []
    assert an.totals["days"] == 3


def test_spring_forward_night_runtime_counts_real_hours():
    def fn(i, local, row):
        if local.date() == datetime(2026, 3, 8).date() and 1 <= local.hour < 4:
            row.update(fan_status=1, fan_speed=50)
    f = finding(_dst_run(datetime(2026, 3, 7, 5), 72, fn), "AHU-T", "HV006")
    assert f.hours == 2.0 and f.occurrences == 1
    assert f.first == "2026-03-08 01:00 -05:00" and f.last == "2026-03-08 03:45 -04:00"


def test_fall_back_night_runtime_counts_real_hours():
    def fn(i, local, row):
        if local.date() == datetime(2026, 11, 1).date() and 0 <= local.hour < 3:
            row.update(fan_status=1, fan_speed=50)
    f = finding(_dst_run(datetime(2026, 10, 31, 4), 72, fn), "AHU-T", "HV006")
    assert f.hours == 4.0 and f.occurrences == 1
    assert f.days == {datetime(2026, 11, 1).date(): 4.0}


def test_schedule_is_local_after_spring_forward():
    an = _dst_run(datetime(2026, 3, 7, 5), 96)
    assert an.findings == []  # Monday 06:00 local start is in hours on both offsets
