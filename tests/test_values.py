"""Formatting: money from whole cents, half-up rounding, and never a negative zero."""

import pytest

from hvac_fdd.values import dollars, fixed, hours, money, num, pct, plain, round_half_up, to_cents


@pytest.mark.parametrize("x,want", [(0.5, 1), (1.5, 2), (2.5, 3), (-0.5, -1), (-1.5, -2),
                                    (0.49, 0), (-0.49, 0), (2.4999999999, 3), (0.0, 0),
                                    (1234.5, 1235), (-2.5, -3), (7.0, 7)])
def test_round_half_up(x, want):
    assert round_half_up(x) == want


@pytest.mark.parametrize("d,want", [(2.675, 268), (0.005, 1), (0.004, 0), (1.0, 100),
                                    (-0.005, -1), (123.456, 12346), (0.1 + 0.2, 30)])
def test_to_cents(d, want):
    assert to_cents(d) == want


@pytest.mark.parametrize("c,want", [(0, "$0.00"), (5, "$0.05"), (100, "$1.00"),
                                    (123456, "$1,234.56"), (-5, "-$0.05"),
                                    (-123456, "-$1,234.56"), (100000000, "$1,000,000.00")])
def test_money(c, want):
    assert money(c) == want


@pytest.mark.parametrize("c,want", [(0, "0.00"), (5, "0.05"), (-5, "-0.05"), (123456, "1234.56")])
def test_plain(c, want):
    assert plain(c) == want


@pytest.mark.parametrize("x,d,want", [(-0.0, 1, "0.0"), (-0.04, 1, "0.0"), (-0.4, 0, "0"),
                                      (-0.6, 0, "-1"), (1234.56, 1, "1,234.6"), (2.0, 2, "2.00"),
                                      (-1e-12, 2, "0.00"), (-12.34, 1, "-12.3"), (0.05, 1, "0.1"),
                                      (99.95, 1, "100.0")])
def test_num_never_negative_zero(x, d, want):
    assert num(x, d) == want


@pytest.mark.parametrize("x", [-0.0, -0.001, -1e-9])
def test_fixed_turns_negative_zero_into_zero(x):
    v = fixed(x, 2)
    assert v == 0 and str(v) == "0.0"


def test_fixed_keeps_value():
    assert fixed(1.23456, 2) == 1.23 and fixed(-1.235, 1) == -1.2


def test_dollars_and_hours_and_pct():
    assert dollars(12345) == 123.45 and hours(6) == 1.5 and pct(1, 4) == 25 and pct(1, 0) == 0
