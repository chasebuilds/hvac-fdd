"""Policy TOML: defaults, overrides and errors that name the bad key."""

import tomllib

import pytest

from hvac_fdd.policy import (
    POLICY_TOML,
    RULE_IDS,
    THRESHOLD_KEYS,
    Policy,
    PolicyError,
    default_policy,
    load_policy,
    parse_policy,
)


def test_default_matches_dataclass_defaults():
    assert default_policy() == Policy()


def test_policy_toml_is_valid_and_complete():
    data = tomllib.loads(POLICY_TOML)
    assert set(data["thresholds"]) == set(THRESHOLD_KEYS) | {"flatline_points"}
    assert set(data["min_minutes"]) == set(RULE_IDS)
    assert set(data["estimates"]) == {"sensible_factor", "start_loss_kwh", "therm_btu"}
    assert set(data["story"]) == {"min_days", "quiet_days", "cold_f"}


@pytest.mark.parametrize("key", THRESHOLD_KEYS)
def test_every_threshold_is_overridable(key):
    p = parse_policy(f"[thresholds]\n{key} = 7\n")
    assert getattr(p, key) == 7


@pytest.mark.parametrize("rule", RULE_IDS)
def test_every_persistence_is_overridable(rule):
    p = parse_policy(f"[min_minutes]\n{rule} = 45\n")
    assert p.min_minutes[rule] == 45
    others = {k: v for k, v in p.min_minutes.items() if k != rule}
    assert others == {k: v for k, v in Policy().min_minutes.items() if k != rule}


def test_policy_says_it_is_not_a_standard():
    assert "not a standard" in POLICY_TOML and "not a standard" in Policy().name


@pytest.mark.parametrize("text,msg", [
    ("[thresholds]\nnope = 1\n", "unknown threshold"),
    ("[thresholds]\nsat_tolerance_f = 0\n", "above zero"),
    ("[thresholds]\nsat_tolerance_f = -1\n", "above zero"),
    ("[thresholds]\nsat_tolerance_f = 'x'\n", "expected a number"),
    ("[thresholds]\nsat_tolerance_f = true\n", "expected a number"),
    ("[thresholds]\ndrift_min_days = 2.5\n", "whole number"),
    ("[thresholds]\nflatline_points = ['oat', 'nope']\n", "flatline_points"),
    ("[min_minutes]\nHV999 = 10\n", "unknown rule"),
    ("[min_minutes]\nHV001 = 0\n", "above zero"),
    ("[estimates]\nnope = 1\n", "unknown estimate"),
    ("[estimates]\nsensible_factor = 0\n", "above zero"),
    ("[story]\nnope = 1\n", "unknown story"),
    ("[story]\nmin_days = 0\n", "above zero"),
    ("[story]\ncold_f = 'x'\n", "expected a number"),
    ("bogus = 1\n", "unknown policy key"),
    ("name = 3\n", "expected text"),
    ("[thresholds\n", "not valid TOML"),
])
def test_policy_errors(text, msg):
    with pytest.raises(PolicyError, match=msg):
        parse_policy(text)


def test_zero_settle_and_start_loss_are_allowed():
    p = parse_policy("[thresholds]\nsettle_minutes = 0\n[estimates]\nstart_loss_kwh = 0\n")
    assert p.settle_minutes == 0 and p.start_loss_kwh == 0


def test_flatline_points_subset():
    assert parse_policy("[thresholds]\nflatline_points = ['sat']\n").flatline_points == ("sat",)


def test_negative_cold_is_allowed():
    assert parse_policy("[story]\ncold_f = -5\n").story_cold_f == -5


def test_load_policy_none_and_missing(tmp_path):
    assert load_policy(None) == default_policy()
    with pytest.raises(PolicyError, match="not found"):
        load_policy(tmp_path / "nope.toml")


def test_load_policy_file(tmp_path):
    p = tmp_path / "p.toml"
    p.write_text('name = "mine"\n[thresholds]\ngap_minutes = 30\n', encoding="utf-8")
    pol = load_policy(p)
    assert pol.name == "mine" and pol.gap_minutes == 30
