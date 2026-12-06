"""Findings, totals and the headline without double counting overlapping findings."""

import pytest
from helpers import finding, run, set_in

from hvac_fdd.analysis import rule_counts
from hvac_fdd.rules import RULES


def overlap_fn(i, local, row):
    # simultaneous heating and cooling 08:00 to 10:00, supply air below setpoint 09:00 to 11:00
    if 8 <= local.hour < 10:
        row.update(htg_valve=20, clg_valve=30)
    if 9 <= local.hour < 11:
        row.update(sat=50.0, clg_valve=30)


@pytest.fixture(scope="module")
def ov():
    return run(ahu=overlap_fn)


def test_overlap_case_has_two_estimated_findings(ov):
    assert sorted(f.rule for f in ov.findings) == ["HV001", "HV005"]


def test_overlap_sum_and_dedup(ov):
    t = ov.totals
    hv1, hv5 = finding(ov, "AHU-T", "HV001"), finding(ov, "AHU-T", "HV005")
    assert t["cents_sum"] == hv1.cents + hv5.cents
    assert t["cents"] == t["cents_sum"] - t["cents_overlap"]
    assert t["cents_overlap"] > 0 and t["cents"] < t["cents_sum"]


def test_overlap_is_exactly_the_smaller_estimate_in_shared_intervals(ov):
    # 09:00 to 10:00: HV001 is 1.5 kWh and 0.25 therms per interval; HV005 is
    # 1.08 x 6000 cfm x 5 F x 0.25 / 12000 = 0.675 kWh. The headline keeps the larger of each,
    # so 4 x 0.675 kWh comes off: 2.7 kWh at $0.10 = $0.27.
    t = ov.totals
    assert round(t["kwh_overlap"], 6) == 2.7 and round(t["therms_overlap"], 6) == 0
    assert t["cents_overlap"] == 27 and t["overlap_hours"] == 1.0


def test_dedup_never_below_the_largest_finding(ov):
    assert ov.totals["cents"] >= max(f.cents for f in ov.findings)


def test_fault_hours_count_each_interval_once(ov):
    t = ov.totals
    assert t["finding_hours"] == 4.0 and t["fault_hours"] == 3.0


def test_no_overlap_means_dedup_equals_sum():
    def fn(i, local, row):
        if 8 <= local.hour < 10:
            row.update(htg_valve=20, clg_valve=30)
        if 13 <= local.hour < 15:
            row.update(sat=50.0, clg_valve=30)
    t = run(ahu=fn).totals
    assert t["cents_overlap"] == 0 and t["cents"] == t["cents_sum"]
    assert t["fault_hours"] == t["finding_hours"] == 4.0


def test_overlap_on_different_units_is_not_removed():
    an = run(ahu=set_in(8, 0, 10, 0, fan_status=1, htg_valve=20, clg_valve=30),
             rtu=set_in(8, 0, 10, 0, heat_stage=1, comp_stage=1))
    t = an.totals
    assert len(an.findings) == 2 and t["cents_overlap"] == 0


def test_unit_rows_dedup_per_unit(ov):
    u = next(r for r in ov.units if r["unit"] == "AHU-T")
    assert u["cents"] == u["cents_sum"] - u["cents_overlap"] == ov.totals["cents"]
    assert u["fault_hours"] == 3.0 and u["findings"] == 2 and u["fault_days"] == 1


def test_heat_is_fault_hours_by_local_day(ov):
    assert list(ov.heat["AHU-T"].values()) == [3.0] and ov.heat["RTU-T"] == {}


def test_matrix_holds_hours_by_rule(ov):
    m = ov.matrix["AHU-T"]
    assert m["HV001"] == 2.0 and m["HV005"] == 2.0 and m["HV006"] == 0


def test_findings_sorted_by_cost(ov):
    cents = [f.cents for f in ov.findings]
    assert cents == sorted(cents, reverse=True)


def test_rule_counts_cover_every_rule(ov):
    c = rule_counts(ov)
    assert set(c) == set(RULES) and c["HV001"] == 1 and c["DQ001"] == 0


def test_totals_samples_and_expected():
    t = run().totals
    assert t["samples"] == 192 and t["expected"] == 192 and t["missing"] == 0
    assert t["units"] == 2 and t["ahus"] == 1 and t["rtus"] == 1 and t["days"] == 1


def test_missing_samples_counted():
    t = run(ahu=lambda i, local, row: False if i in (10, 20) else None).totals
    assert t["missing"] == 2 and t["findings"] == 0


def test_clean_totals_are_zero():
    t = run().totals
    assert t["cents"] == t["cents_sum"] == 0 and t["fault_hours"] == 0 and t["findings"] == 0


def test_finding_subject_and_title():
    an = run(ahu=set_in(8, 0, 16, 0, oat=41.0))
    f = finding(an, "AHU-T", "HV008", "oat")
    assert f.subject == "AHU-T outdoor air temp" and f.title == "Sensor flatline"
    assert finding(run(ahu=overlap_fn), "AHU-T", "HV001").subject == "AHU-T"


def test_causes_attached():
    f = finding(run(ahu=overlap_fn), "AHU-T", "HV001")
    assert f.causes == RULES["HV001"].causes and len(f.causes) == 3
