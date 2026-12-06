"""Loader: reference files stop the run on any error; trend rows with an error are left out
and listed as data-quality issues."""

from datetime import datetime

import pytest
from helpers import RATES_CSV, SCHEDULE_CSV, UNITS_CSV, load, texts, trend

from hvac_fdd.loader import InputError, load_text, parse_stamp, read_folder
from hvac_fdd.model import STEP


def _utc_minutes(y, mo, d, h, mi):
    return int((datetime(y, mo, d, h, mi) - datetime(1970, 1, 1)).total_seconds()) // 60


@pytest.mark.parametrize("v,want", [
    ("2026-01-05T06:00-05:00", (_utc_minutes(2026, 1, 5, 11, 0), -300)),
    ("2026-03-08T03:00-04:00", (_utc_minutes(2026, 3, 8, 7, 0), -240)),
    ("2026-07-01T00:15+00:00", (_utc_minutes(2026, 7, 1, 0, 15), 0)),
    ("2026-07-01T05:45+05:30", (_utc_minutes(2026, 7, 1, 0, 15), 330)),
    ("2026-01-05T06:00:00-05:00", (_utc_minutes(2026, 1, 5, 11, 0), -300)),
])
def test_parse_stamp_values(v, want):
    assert parse_stamp(v) == want


@pytest.mark.parametrize("v", ["2026-01-05 06:00", "2026-01-05T06:00", "2026-01-05T06:07-05:00",
                               "2026-02-30T06:00-05:00", "05/01/2026 06:00", "",
                               "2026-01-05T06:00:30-05:00", "2026-01-05T25:00-05:00",
                               "2026-1-5T06:00-05:00", "garbage"])
def test_parse_stamp_rejects(v):
    assert parse_stamp(v) is None


def test_dst_spring_forward_is_continuous_in_utc():
    a = parse_stamp("2026-03-08T01:45-05:00")
    b = parse_stamp("2026-03-08T03:00-04:00")
    assert b[0] - a[0] == STEP


def test_dst_fall_back_repeated_hour_is_two_instants():
    a = parse_stamp("2026-11-01T01:30-04:00")
    b = parse_stamp("2026-11-01T01:30-05:00")
    assert b[0] - a[0] == 60


def test_clean_load():
    inp = load()
    assert set(inp.units) == {"AHU-T", "RTU-T"} and not inp.issues
    assert len(inp.trends["AHU-T"]) == 96 and inp.rows_read["AHU-T"] == 96


def test_unsorted_rows_are_sorted():
    t = trend("AHU")
    head, *rows = t.splitlines()
    shuffled = "\n".join([head, *reversed(rows)]) + "\n"
    inp = load_text(*texts(trends={"AHU-T": shuffled}))
    ts = [s.t for s in inp.trends["AHU-T"]]
    assert ts == sorted(ts)


def test_blank_values_are_missing_not_errors():
    def fn(i, local, row):
        if i == 40:
            row["mat"] = ""
    inp = load(ahu=fn)
    assert not inp.issues and inp.trends["AHU-T"][40].v["mat"] is None


def _bad(col, value, at=30):
    def fn(i, local, row):
        if i == at:
            row[col] = value
    return fn


@pytest.mark.parametrize("col,value", [("oat", "999.9"), ("sat", "-41"), ("rat", "abc"),
                                       ("oa_damper", "101"), ("htg_valve", "-1"),
                                       ("fan_status", "2"), ("fan_speed", "150"),
                                       ("mat", "nan"), ("clg_valve", "x")])
def test_bad_ahu_values_are_dq002(col, value):
    inp = load(ahu=_bad(col, value))
    assert [i.rule for i in inp.issues] == ["DQ002"]
    assert inp.issues[0].file == "trends/AHU-T.csv" and inp.issues[0].line == 32
    assert len(inp.trends["AHU-T"]) == 95


@pytest.mark.parametrize("col,value", [("comp_stage", "1.5"), ("comp_starts", "-1"),
                                       ("heat_stage", "x"), ("fan_status", "0.5")])
def test_bad_rtu_values_are_dq002(col, value):
    inp = load(rtu=_bad(col, value))
    assert [i.rule for i in inp.issues] == ["DQ002"] and inp.issues[0].unit == "RTU-T"


@pytest.mark.parametrize("stamp", ["2026-04-31T10:00-04:00", "04/02/2026 10:15",
                                   "2026-01-05T06:05-05:00", "2026-01-05 06:00"])
def test_bad_timestamps_are_dq001(stamp):
    t = trend("AHU")
    lines = t.splitlines()
    first = lines[5].split(",", 1)
    lines[5] = stamp + "," + first[1]
    inp = load_text(*texts(trends={"AHU-T": "\n".join(lines) + "\n"}))
    assert [(i.rule, i.line) for i in inp.issues] == [("DQ001", 6)]


def test_duplicate_timestamp_is_dq003_and_later_row_dropped():
    lines = trend("AHU").splitlines()
    lines.insert(11, lines[10])
    inp = load_text(*texts(trends={"AHU-T": "\n".join(lines) + "\n"}))
    assert [(i.rule, i.line) for i in inp.issues] == [("DQ003", 12)]
    assert len(inp.trends["AHU-T"]) == 96


def test_same_local_time_different_offset_is_not_duplicate():
    lines = trend("AHU").splitlines()
    head = "\n".join(lines) + "\n"
    extra = "2026-01-06T01:00-04:00," + lines[5].split(",", 1)[1] + "\n"
    inp = load_text(*texts(trends={"AHU-T": head + extra}))
    assert not inp.issues and len(inp.trends["AHU-T"]) == 97


def test_bom_and_blank_lines_are_fine():
    t = "﻿" + trend("AHU").replace("\n", "\n\n", 3)
    inp = load_text(*texts(trends={"AHU-T": t}))
    assert not inp.issues and len(inp.trends["AHU-T"]) == 96


UNIT_HEAD = UNITS_CSV.splitlines()[0]


@pytest.mark.parametrize("row,msg", [
    ("AHU-X,XYZ,a,1,1,1,1,1,0.8,20,", "type must be AHU or RTU"),
    ("AHU X,AHU,a,1,1,1,1,1,0.8,20,", "unreadable unit name"),
    ("AHU-T,AHU,a,1,1,1,1,1,0.8,20,", "listed twice"),
    ("AHU-X,AHU,a,0,1,1,1,1,0.8,20,", "out of range"),
    ("AHU-X,AHU,a,abc,1,1,1,1,0.8,20,", "unreadable number"),
    ("AHU-X,AHU,a,1,1,1,1,1,1.5,20,", "out of range"),
    ("AHU-X,AHU,a,1,1,1,1,1,0.8,120,", "out of range"),
    ("AHU-X,AHU,a,1,1,1,9,1,0.8,20,", "out of range"),
])
def test_unit_errors(row, msg):
    with pytest.raises(InputError, match=msg):
        load_text(UNITS_CSV + row + "\n", SCHEDULE_CSV, RATES_CSV, texts()[3])


def test_units_missing_column():
    with pytest.raises(InputError, match="missing column peer_group"):
        load_text(UNITS_CSV.replace(",peer_group", ""), SCHEDULE_CSV, RATES_CSV, texts()[3])


def test_no_units():
    with pytest.raises(InputError, match="no units"):
        load_text(UNIT_HEAD + "\n", SCHEDULE_CSV, RATES_CSV, {})


@pytest.mark.parametrize("row,msg", [
    ("NOPE,2026-01-01,Mon-Fri,06:00,18:00", "unknown unit"),
    ("AHU-T,2026-13-01,Mon-Fri,06:00,18:00", "unreadable date"),
    ("AHU-T,01/01/2026,Mon-Fri,06:00,18:00", "unreadable date"),
    ("AHU-T,2026-01-01,Mon-Funday,06:00,18:00", "unreadable days"),
    ("AHU-T,2026-01-01,Fri-Mon,06:00,18:00", "runs backwards"),
    ("AHU-T,2026-01-01,Mon,6am,18:00", "unreadable time"),
    ("AHU-T,2026-01-01,Mon,24:00,24:00", "unreadable time"),
    ("AHU-T,2026-01-01,Mon,06:61,18:00", "unreadable time"),
    ("AHU-T,2026-01-01,Mon,18:00,06:00", "not after start"),
    ("AHU-T,2026-01-01,Mon,06:00,24:30", "unreadable time"),
])
def test_schedule_errors(row, msg):
    with pytest.raises(InputError, match=msg):
        load_text(UNITS_CSV, SCHEDULE_CSV + row + "\n", RATES_CSV, texts()[3])


def test_schedule_must_cover_every_unit():
    sched = "\n".join(SCHEDULE_CSV.splitlines()[:2]) + "\n"
    with pytest.raises(InputError, match="no schedule for unit RTU-T"):
        load_text(UNITS_CSV, sched, RATES_CSV, texts()[3])


def test_schedule_accepts_lists_and_24():
    s = SCHEDULE_CSV + "AHU-T,2026-02-01,\"Mon,Wed,Sat\",00:00,24:00\n"
    inp = load_text(UNITS_CSV, s, RATES_CSV, texts()[3])
    row = [r for r in inp.schedule if r.days == frozenset({0, 2, 5})][0]
    assert (row.start, row.end) == (0, 1440)


@pytest.mark.parametrize("text,msg", [
    ("effective_from,electric_per_kwh,gas_per_therm\n", "no rates"),
    ("effective_from,electric_per_kwh,gas_per_therm\n2026-01-01,x,1\n", "unreadable number"),
    ("effective_from,electric_per_kwh,gas_per_therm\n2026-01-01,-1,1\n", "out of range"),
    ("effective_from,electric_per_kwh,gas_per_therm\n2026-01-01,0.1,1\n2026-01-01,0.2,1\n",
     "two rates"),
    ("effective_from,electric_per_kwh\n2026-01-01,0.1\n", "missing column gas_per_therm"),
])
def test_rate_errors(text, msg):
    with pytest.raises(InputError, match=msg):
        load_text(UNITS_CSV, SCHEDULE_CSV, text, texts()[3])


def test_rates_accept_dollar_sign_and_sort():
    text = ("effective_from,electric_per_kwh,gas_per_therm\n2026-06-01,$0.20,$1.10\n"
            "2026-01-01,0.10,1.00\n")
    inp = load_text(UNITS_CSV, SCHEDULE_CSV, text, texts()[3])
    assert [r.electric_per_kwh for r in inp.rates] == [0.10, 0.20]


def test_missing_trend_file():
    t = texts()[3]
    del t["RTU-T"]
    with pytest.raises(InputError, match="missing trend file for unit RTU-T"):
        load_text(UNITS_CSV, SCHEDULE_CSV, RATES_CSV, t)


def test_trend_for_unknown_unit():
    t = texts()[3]
    t["AHU-Z"] = trend("AHU")
    with pytest.raises(InputError, match="AHU-Z is not in units.csv"):
        load_text(UNITS_CSV, SCHEDULE_CSV, RATES_CSV, t)


def test_trend_missing_column():
    t = texts()[3]
    t["AHU-T"] = t["AHU-T"].replace(",oa_damper", ",damper")
    with pytest.raises(InputError, match="missing column oa_damper"):
        load_text(UNITS_CSV, SCHEDULE_CSV, RATES_CSV, t)


def test_read_folder_errors(tmp_path):
    with pytest.raises(InputError, match="not a folder"):
        read_folder(tmp_path / "nope")
    with pytest.raises(InputError, match="units.csv: file not found"):
        read_folder(tmp_path)
    for name, text in zip(("units.csv", "schedule.csv", "rates.csv"),
                          (UNITS_CSV, SCHEDULE_CSV, RATES_CSV), strict=True):
        (tmp_path / name).write_text(text, encoding="utf-8")
    with pytest.raises(InputError, match="trends: folder not found"):
        read_folder(tmp_path)
    (tmp_path / "trends").mkdir()
    for k, v in texts()[3].items():
        (tmp_path / "trends" / f"{k}.csv").write_text(v, encoding="utf-8")
    u, s, r, t = read_folder(tmp_path)
    assert set(t) == {"AHU-T", "RTU-T"} and u == UNITS_CSV
