"""Energy estimates per interval, worked by hand from the stated assumptions, and their cost."""

from datetime import date

import pytest
from helpers import POLICY, finding, policy, run, set_in

from hvac_fdd.energy import dollars_of, interval_energy, rate_on
from hvac_fdd.model import Rate, Sample, Unit

AHU = Unit("A", "AHU", "x", 10000, 10, 30, 1.0, 400, 0.8, 20, "")
RTU = Unit("R", "RTU", "x", 4000, 4, 10, 1.2, 200, 0.8, 15, "")


def s(**v):
    return [Sample(0, -300, v, 1)]


def e(rule, unit=AHU, pol=POLICY, **v):
    k, g = interval_energy(rule, unit, s(**v), 0, pol)
    return round(k, 6), round(g, 6)


def test_hv001_ahu():
    # overlap 20%: cooling 0.2 x 30 t x 1.0 kW/t x 0.25 h; heating 0.2 x 400k / (1e5 x 0.8) x 0.25
    assert e("HV001", htg_valve=20, clg_valve=30) == (1.5, 0.25)


def test_hv001_rtu_stages():
    # one stage of two: 0.5 x 10 t x 1.2 x 0.25 = 1.5 kWh; 0.5 x 200k / 80k x 0.25 = 0.3125
    assert e("HV001", RTU, heat_stage=1, comp_stage=1) == (1.5, 0.3125)


def test_hv002_free_cooling_missed():
    # 1.08 x 6000 cfm x 0.8 closed x 17 F = 88,128 Btu/h, under the 270,000 the valve shows
    # 88,128 x 0.25 h x 1.0 / 12000 = 1.836 kWh
    assert e("HV002", oat=55.0, rat=72.0, oa_damper=20, clg_valve=75, fan_speed=60) == (1.836, 0)


def test_hv002_capped_at_cooling_shown():
    # valve 10% = 36,000 Btu/h, so 36,000 x 0.25 / 12000 = 0.75 kWh
    assert e("HV002", oat=40.0, rat=72.0, oa_damper=20, clg_valve=10, fan_speed=100) == (0.75, 0)


def test_hv003_heating_is_gas():
    # 1.08 x 10000 x 0.4 excess x 40 F = 172,800 Btu/h; x 0.25 / 80,000 = 0.54 therms
    assert e("HV003", oat=32.0, rat=72.0, oa_damper=60, htg_valve=40, fan_speed=100) == (0, 0.54)


def test_hv003_cooling_is_electricity():
    # 1.08 x 10000 x 0.4 x 13 F = 56,160 Btu/h; x 0.25 / 12000 = 1.17 kWh
    assert e("HV003", oat=85.0, rat=72.0, oa_damper=60, clg_valve=40, fan_speed=100) == (1.17, 0)


@pytest.mark.parametrize("sat,want", [(51.0, (0.9, 0)), (59.0, (0, 0.135)), (55.0, (0, 0))])
def test_hv005(sat, want):
    # 1.08 x 10000 x 4 F = 43,200 Btu/h: overcooling 43,200 x 0.25 / 12000 = 0.9 kWh,
    # overheating 43,200 x 0.25 / 80,000 = 0.135 therms
    got = e("HV005", sat=sat, sat_sp=55.0, clg_valve=50 if sat < 55 else 0,
            htg_valve=50 if sat > 55 else 0, fan_speed=100)
    assert got == want


def test_hv005_shortfall_with_valve_closed_is_not_costed():
    assert e("HV005", sat=60.0, sat_sp=55.0, clg_valve=100, htg_valve=0, fan_speed=100) == (0, 0)


def test_hv006_fan_by_cube_of_speed_plus_coils():
    # 10 kW x 0.5^3 x 0.25 = 0.3125 kWh; heating 10% of 400 MBH = 40k x 0.25 / 80k = 0.125
    assert e("HV006", fan_speed=50, htg_valve=10, clg_valve=0) == (0.3125, 0.125)


def test_hv006_rtu_without_speed_runs_full():
    # 4 kW x 0.25 = 1.0 kWh, plus one cooling stage 0.5 x 10 x 1.2 x 0.25 = 1.5
    assert e("HV006", RTU, comp_stage=1, heat_stage=0) == (2.5, 0)


def test_hv007_start_loss():
    # limit 4 an hour is 1 an interval; 3 starts is 2 extra x 0.25 kWh
    assert e("HV007", RTU, comp_starts=3) == (0.5, 0)
    assert e("HV007", RTU, comp_starts=1) == (0, 0)
    assert e("HV007", RTU, policy(start_loss_kwh=1.0), comp_starts=3) == (2.0, 0)


@pytest.mark.parametrize("rule", ["HV004", "HV008", "HV009", "HV010"])
def test_unestimated_rules(rule):
    assert e(rule, oat=1.0, rat=2.0, mat=3.0) == (0, 0)


def test_sensible_factor_is_configurable():
    k, _ = interval_energy("HV003", AHU, s(oat=85.0, rat=72.0, oa_damper=60, clg_valve=40,
                                            fan_speed=100), 0, policy(sensible_factor=1.1))
    assert round(k, 4) == round(1.17 * 1.1 / 1.08, 4)


RATES = [Rate(date(2026, 1, 1), 0.10, 1.00), Rate(date(2026, 6, 1), 0.20, 0.50)]


@pytest.mark.parametrize("day,want", [(date(2025, 12, 1), 0.10), (date(2026, 1, 1), 0.10),
                                      (date(2026, 5, 31), 0.10), (date(2026, 6, 1), 0.20),
                                      (date(2027, 1, 1), 0.20)])
def test_rate_on(day, want):
    assert rate_on(RATES, day).electric_per_kwh == want


def test_dollars_of():
    assert dollars_of(10, 2, RATES[1]) == pytest.approx(3.0)


def test_finding_cost_end_to_end():
    an = run(ahu=set_in(8, 0, 10, 0, htg_valve=20, clg_valve=30))
    f = finding(an, "AHU-T", "HV001")
    # 8 intervals x (1.5 kWh, 0.25 therms) at $0.10 and $1.00 = 12 x 0.10 + 2 x 1.00
    assert round(f.kwh, 6) == 12 and round(f.therms, 6) == 2 and f.cents == 320


def test_finding_cost_uses_rate_in_effect():
    rates = "effective_from,electric_per_kwh,gas_per_therm\n2026-01-01,0.10,1.00\n" \
            "2026-01-06,0.20,2.00\n"

    def fn(i, local, row):
        if 8 <= local.hour < 10:
            row.update(htg_valve=20, clg_valve=30)
    an = run(ahu=fn, days=2, rates=rates)
    f = finding(an, "AHU-T", "HV001")
    assert f.cents == 320 + 640 and f.occurrences == 2


def test_unestimated_finding_has_no_cost():
    an = run(ahu=set_in(8, 0, 16, 0, oat=41.0))
    f = finding(an, "AHU-T", "HV008", "oat")
    assert f.cents == 0 and not f.estimated and f.kwh == 0


def test_hv007_assumption_text_matches_the_per_interval_formula():
    # 3 starts in one interval with a limit of 4 an hour: 3 - 4/4 = 2 starts costed
    from hvac_fdd.reports import ASSUMPTIONS
    from hvac_fdd.rules import RULES

    assert e("HV007", RTU, comp_starts=3) == (2 * POLICY.start_loss_kwh, 0)
    text = " ".join(ASSUMPTIONS)
    assert "quarter of the hourly limit" in text and "quarter of the" in RULES["HV007"].estimate
