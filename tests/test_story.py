"""The story finder finds stories from the data; nothing in it names a unit, date or cause."""

import re
from pathlib import Path

import pytest
from helpers import POLICY, demo_run, peer_texts, policy, run, set_in

from hvac_fdd.analysis import analyze
from hvac_fdd.loader import load_text

ROOT = Path(__file__).resolve().parents[1]
SRC = (ROOT / "src" / "hvac_fdd" / "story.py").read_text(encoding="utf-8")
_, AN = demo_run()
BY_UNIT = {s["unit"]: s for s in AN.stories}


@pytest.mark.parametrize("pattern", [r"AHU-\d", r"RTU-\d", r"2026-", r"damper stuck",
                                     r"never loaded", r"Floor \d", r"Synthetic Office"])
def test_story_finder_hard_codes_nothing(pattern):
    assert not re.search(pattern, SRC)


def test_four_stories_one_per_unit():
    assert len(AN.stories) == 4 and len(BY_UNIT) == 4


@pytest.mark.parametrize("unit", ["AHU-2", "AHU-3", "AHU-4", "RTU-2"])
def test_story_text_parts(unit):
    s = BY_UNIT[unit]
    assert s["text"].startswith(f"{unit} (")
    assert "first seen" in s["text"] and "Likely causes to check:" in s["text"]
    assert f"{s['days']} of the {s['running_days']} days the fan ran" in s["text"]


def test_schedule_story_names_the_change():
    t = BY_UNIT["AHU-4"]["text"]
    assert "schedule.csv changes the hours for AHU-4 from 2026-04-13" in t
    assert "(before: Mon-Fri 00:00-24:00)" in t and "starts the same day" in t


def test_damper_story_compares_cold_hours():
    t = BY_UNIT["AHU-2"]["text"]
    m = re.search(r"damper averaged (\d+)% before \S+ and (\d+)% from then on, and the "
                  r"heating valve (\d+)% and (\d+)%", t)
    assert m and int(m.group(2)) > int(m.group(1)) + 5 and int(m.group(4)) > int(m.group(3))
    assert "Also on AHU-2 from the same week: HV002" in t


def test_cycling_story_mentions_outdoor_air():
    t = BY_UNIT["RTU-2"]["text"]
    m = re.search(r"outdoor air averaged ([\d.]+) F in the flagged intervals and ([\d.]+) F", t)
    assert m and float(m.group(1)) > float(m.group(2)) + 15


def test_drift_story_has_baseline_and_trend():
    t = BY_UNIT["AHU-3"]["text"]
    assert "offset from the peer median was" in t and "per 30 days" in t


def test_estimate_wording_only_for_estimated_rules():
    assert "Estimated" in BY_UNIT["AHU-4"]["text"]
    assert "Estimated" not in BY_UNIT["AHU-3"]["text"]


@pytest.mark.parametrize("unit", ["AHU-2", "AHU-3", "AHU-4", "RTU-2"])
def test_story_charts_are_consistent(unit):
    charts = BY_UNIT[unit]["charts"]
    assert charts
    for c in charts:
        assert c["title"] and c["series"]
        for _, vals in c["series"]:
            assert len(vals) == len(c["labels"])
            assert any(v is not None for v in vals)


def test_damper_story_has_before_and_after_small_multiples():
    titles = [c["title"] for c in BY_UNIT["AHU-2"]["charts"]]
    assert len(titles) == 4 and sum("(before)" in t for t in titles) == 2


def test_stories_sorted_by_cost():
    cents = [s["cents"] for s in AN.stories]
    assert cents == sorted(cents, reverse=True)


def test_no_story_on_clean_site():
    assert run().stories == []


def test_no_story_for_a_short_fault():
    def fn(i, local, row):
        if local.weekday() == 2 and 8 <= local.hour < 10:
            row.update(htg_valve=20, clg_valve=30)
    an = run(ahu=fn, days=28)
    assert [f.rule for f in an.findings] == ["HV001"] and an.stories == []


def test_story_for_a_late_recurring_fault():
    def fn(i, local, row):
        if (local - local.replace(month=1, day=5, hour=0, minute=0)).days >= 15 \
                and 8 <= local.hour < 10:
            row.update(htg_valve=20, clg_valve=30)
    an = run(ahu=fn, days=28)
    assert [s["rule"] for s in an.stories] == ["HV001"]
    assert an.stories[0]["first_day"].isoformat() == "2026-01-20"


def test_no_story_for_a_fault_from_day_one():
    an = run(ahu=set_in(8, 0, 10, 0, htg_valve=20, clg_valve=30), days=28)
    assert an.findings and an.stories == []


def test_story_settings_are_configurable():
    an = run(policy(story_quiet_days=0), ahu=set_in(8, 0, 10, 0, htg_valve=20, clg_valve=30),
             days=28)
    assert [s["rule"] for s in an.stories] == ["HV001"]


def test_drift_story_on_peers():
    an = analyze(load_text(*peer_texts(drift=lambda d: max(0, d - 14) * 0.2)), POLICY)
    assert [(s["unit"], s["rule"]) for s in an.stories] == [("AHU-D", "HV009")]
    assert an.stories[0]["charts"][0]["title"].startswith("Return air less the peer median")
