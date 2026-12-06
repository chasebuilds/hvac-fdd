"""README claims are backed by real output: demo numbers, stories, counts and the rule table."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import demo_run

from hvac_fdd import demo
from hvac_fdd.loader import FILES
from hvac_fdd.model import AHU_COLUMNS, RATE_COLUMNS, RTU_COLUMNS, SCHEDULE_COLUMNS, UNIT_COLUMNS
from hvac_fdd.policy import default_policy
from hvac_fdd.rules import RULES
from hvac_fdd.values import money

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
FLAT = " ".join(README.split())
POLICY = default_policy()
D, AN = demo_run()
T = AN.totals
STORY = {s["unit"]: s for s in AN.stories}


def test_first_line():
    assert README.splitlines()[0] == "# hvac-fdd"


def test_badge_line_is_second_block():
    badge = README.split("\n\n")[1]
    assert badge.startswith("[![ci](https://github.com/chasebuilds/hvac-fdd/actions/"
                            "workflows/ci.yml/badge.svg)](https://github.com/chasebuilds/"
                            "hvac-fdd/actions)")


def test_top_section_order():
    order = ["**Who it's for:**", "**All data in this repository is synthetic.**",
             "**This is a review queue, not a verdict.**",
             "![Overview of the hvac-fdd report, light theme](docs/overview-light.png)",
             "(docs/trends-dark.png)",
             "[Live example report](https://chasebuilds.github.io/hvac-fdd/"
             "example-report.html)", "## What it answers"]
    at = [README.index(s) for s in order]
    assert at == sorted(at)


def test_who_its_for():
    who = README.split("**Who it's for:**")[1].split("\n\n")[0].lower()
    assert "facilities technician" in who and "building engineer" in who


def test_related_repo_line():
    assert ("[utility-audit](https://chasebuilds.github.io/utility-audit/example-report.html)"
            in README)


def test_framing():
    assert "A finding is a pattern in the trends with likely causes to check" in FLAT
    assert "nothing here claims compliance with it" in FLAT
    assert "not guaranteed savings" in FLAT


def test_fictional_site_and_units():
    assert "Synthetic Office Park (fictional)" in FLAT
    kinds = [u[1] for u in demo.UNITS]
    assert kinds.count("AHU") == 4 and kinds.count("RTU") == 2
    assert "four air handlers serving four office floors and two rooftop units" in FLAT


def test_window_claim():
    assert (f"{T['days']} days from {T['start']} to {T['end']}, 4 air handlers and 2 rooftop "
            f"units, with the daylight saving change on {demo.DST_DAY} inside the window") in FLAT


def test_rows_claim():
    assert (f"{T['rows_read']:,} rows read; {T['samples']:,} samples kept of "
            f"{T['expected']:,} expected, so {T['missing']} are missing. "
            f"{T['data_issues']} rows have a data-quality error") in FLAT
    assert T["rows_read"] - T["samples"] == T["data_issues"]
    assert T["expected"] - T["samples"] == T["missing"]


def test_findings_claim():
    assert f"{T['findings']} findings on {T['units_with_findings']} units" in FLAT


def test_top_three_claim():
    top = AN.findings[:3]
    assert [(f.unit, f.rule) for f in top] == [("AHU-4", "HV006"), ("AHU-2", "HV003"),
                                                ("AHU-2", "HV002")]
    for f in top:
        assert f"{f.unit} {f.title[0].lower()}{f.title[1:]} ({money(f.cents)})" in FLAT \
            or f"({money(f.cents)})" in FLAT


def test_cost_claim():
    assert (f"Estimated {money(T['cents'])}, {T['kwh']:,.0f} kWh and {T['therms']:,.0f} therms, "
            "deduplicated") in FLAT
    assert (f"gives {money(T['cents_sum'])}; {money(T['cents_overlap'])} of that is the same "
            "15-minute intervals on AHU-1") in FLAT
    assert f"({T['overlap_hours']:,.2f} unit-hours of overlap)" in FLAT
    assert T["cents_sum"] - T["cents_overlap"] == T["cents"]


def test_overlap_is_only_on_one_unit():
    assert [u["unit"] for u in AN.units if u["cents_overlap"]] == ["AHU-1"]


def test_fault_hours_claim():
    assert (f"{T['fault_hours']:,.2f} unit-hours with at least one finding "
            f"({T['finding_hours']:,.2f} if each finding's hours were added") in FLAT
    assert T["fault_hours"] < T["finding_hours"]


@pytest.mark.parametrize("unit", ["AHU-4", "AHU-2", "RTU-2", "AHU-3"])
def test_story_claims(unit):
    s = STORY[unit]
    assert (f"from {s['first_day']}, on {s['days']} of the {s['running_days']} days the fan "
            f"ran after that ({s['share_pct']:.0f}%)") in FLAT


def test_story_count_claim():
    assert "It finds four, from the trends alone" in FLAT and len(AN.stories) == 4


def test_schedule_story_claim_matches_file():
    assert "from Mon-Fri 00:00-24:00 to Mon-Fri 06:00-18:00 on that same day" in FLAT
    assert f"{demo.NIGHT_UNIT},{demo.SCHEDULE_CHANGE}" in D.schedule


def test_damper_story_numbers_match_story_text():
    m = re.search(r"damper averaged (\d+)% before \S+ and (\d+)% from then on, and the heating "
                  r"valve (\d+)% and (\d+)%", STORY["AHU-2"]["text"])
    assert m
    assert (f"the damper averaged {m.group(1)}% before and {m.group(2)}% after, and the heating "
            f"valve {m.group(3)}% and {m.group(4)}%") in FLAT


def test_cycling_story_numbers_match_story_text():
    m = re.search(r"Starts reached (\d+) in a rolling hour", STORY["RTU-2"]["text"])
    assert m and f"up to {m.group(1)} compressor starts in a rolling hour" in FLAT


def test_drift_story_numbers_match_story_text():
    m = re.search(r"was (-?[\d.]+) F over the first (\d+) days with data and (-?[\d.]+) F over "
                  r"the last (\d+)", STORY["AHU-3"]["text"])
    assert m
    assert (f"from {m.group(1)} F over the first {m.group(2)} days with data to {m.group(3)} F "
            f"over the last {m.group(4)}") in FLAT


def test_smaller_items_claim():
    gaps = {f.unit: f.hours for f in AN.findings if f.rule == "HV010"}
    assert gaps == {"AHU-1": 6.5, "RTU-1": 27.0}
    assert "six and a half hour gap" in FLAT and "RTU-1 has a 27-hour gap" in FLAT
    fight = next(f for f in AN.findings if (f.unit, f.rule) == ("AHU-1", "HV001"))
    assert len(fight.days) == 4 and "four mornings of heating and cooling at once" in FLAT


def test_planted_sentence_matches_generator():
    assert demo.STICK_DATE.isoformat() == "2026-03-16"
    assert "sticks between 48% and 64% from 2026-03-16" in FLAT
    assert f"short cycles on hot afternoons from {demo.SHORT_CYCLE_FROM}" in FLAT
    assert (f"drifts {demo.DRIFT_F_PER_DAY} F a day from {demo.DRIFT_FROM}") in FLAT
    assert f"{demo.DROP_SHARE * 100:.1f}% of samples dropped one at a time" in FLAT


def test_data_quality_claim():
    assert dict(demo.PLANTED_DQ) == {"DQ001": 2, "DQ002": 2, "DQ003": 2}
    assert ("two unreadable timestamps, two sensor error codes (`999.9`) and two duplicate rows"
            in FLAT)


def test_hv004_quiet_is_honest():
    assert T["rule_counts"]["HV004"] == 0


def _collected():
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (str(ROOT / "src"), os.environ.get("PYTHONPATH")) if p)}
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p",
                        "no:cacheprovider", str(ROOT / "tests")], capture_output=True, text=True,
                       cwd=ROOT, check=False, env=env)
    m = re.search(r"(\d+) tests? collected", r.stdout)
    assert m, r.stdout[-500:]
    return int(m.group(1))


def test_test_count_line_form_and_truth():
    m = re.search(r"- (\d+) tests \(the suite collects (\d+) when this was written\), ruff "
                  r"clean\.", README)
    assert m and m.group(1) == m.group(2)
    stated = int(m.group(1))
    assert stated >= 900 and abs(_collected() - stated) <= 25


@pytest.mark.parametrize("rid", list(RULES))
def test_rule_table_matches_rules(rid):
    m = re.search(rf"\| {rid} \| (\w+) \| (.+?) \|", README)
    assert m and m.group(1) == RULES[rid].severity


def test_rule_ranges_stated():
    assert "`HV001` to `HV010`" in FLAT and "`DQ001` to `DQ003`" in FLAT


@pytest.mark.parametrize("rid,minutes", [("HV001", 60), ("HV005", 120), ("HV006", 60),
                                         ("HV007", 90)])
def test_rule_table_quotes_persistence(rid, minutes):
    row = re.search(rf"\| {rid} \| \w+ \| (.+?) \|", README).group(1)
    assert POLICY.min_minutes[rid] == minutes and f"for {minutes} minutes" in row


def test_flatline_hours_quoted():
    assert POLICY.min_minutes["HV008"] == 360 and "unchanged for 6 hours" in FLAT


@pytest.mark.parametrize("cmd", ["demo", "check", "report", "policy", "rules"])
def test_quickstart_commands_exist(cmd):
    assert f"hvac-fdd {cmd}" in README


@pytest.mark.parametrize("name", [*FILES, "policy.toml", "trends/AHU-1.csv", "trends/RTU-2.csv",
                                  "out/report.html", "out/findings.csv"])
def test_committed_example_paths_exist(name):
    assert (ROOT / "examples" / "demo" / name).exists()


SECTION = " ".join(README.split("## Input")[1].split("## Definitions")[0].split())


@pytest.mark.parametrize("col", sorted(set(UNIT_COLUMNS + SCHEDULE_COLUMNS + RATE_COLUMNS
                                           + AHU_COLUMNS + RTU_COLUMNS)))
def test_readme_input_columns_match_the_loader(col):
    assert re.search(rf"\b{col}\b", SECTION), col


@pytest.mark.parametrize("name", [*FILES, "trends/<unit>.csv"])
def test_readme_describes_every_file(name):
    assert f"`{name}`" in SECTION


@pytest.mark.parametrize("term", [
    "sample", "running", "episode", "occurrences", "hours", "first and last seen",
    "scheduled hours", "fault hours", "peer median", "estimate", "deduplicated", "story"])
def test_definitions_table_has_term(term):
    assert f"| {term} |" in README


@pytest.mark.parametrize("key,val", [
    ("settle_minutes", 30), ("valve_open_pct", "5%"), ("econ_high_limit_f", "65 F"),
    ("econ_open_pct", "80%"), ("excess_damper_pct", 15), ("mat_tolerance_f", "2.5 F"),
    ("mat_min_spread_f", "6 F"), ("sat_tolerance_f", "3 F"), ("warmup_minutes", 120),
    ("cooldown_minutes", 30), ("max_starts_per_hour", 4), ("drift_limit_f", "2.0 F"),
    ("drift_min_days", 5), ("drift_baseline_days", 14), ("gap_minutes", 60),
    ("start_loss_kwh", "0.25 kWh"), ("quiet_days", 14), ("min_days", 5)])
def test_definitions_quote_policy_defaults(key, val):
    assert f"`{key}` ({val})" in FLAT
    got = getattr(POLICY, key, None)
    if got is None:
        got = getattr(POLICY, f"story_{key}")
    assert float(got) == float(str(val).split()[0].strip("%"))


def test_assumptions_listed_match_reports():
    from hvac_fdd.reports import ASSUMPTIONS

    section = README.split("Estimate assumptions")[1].split("## Rules")[0]
    assert section.count("\n- ") == len(ASSUMPTIONS) - 1
    assert "1.08 Btu/h per cfm per degree F" in section and "cube of speed" in section


def test_definitions_match_code_behaviour():
    assert "it bridges one missing sample and stops at any present sample that is not marked" \
        in FLAT
    assert "the largest electricity estimate and the largest gas estimate" in FLAT
    assert "money is whole cents rounded half up once per finding" in FLAT


def test_limits_section():
    lim = " ".join(README.split("## Limits")[1].split("## Scope")[0].split())
    assert "Gaps are reported, never filled" in lim and "Drift is relative to peers" in lim
