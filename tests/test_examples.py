"""The committed examples are exactly what the generator writes, byte for byte."""

import csv
import hashlib
import json
import re
from pathlib import Path

import pytest

from hvac_fdd import demo
from hvac_fdd.cli import main

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples" / "demo"
COMMITTED = sorted(p.relative_to(EX).as_posix() for p in EX.rglob("*") if p.is_file())
JSON = json.loads((EX / "out" / "report.json").read_text(encoding="utf-8"))
INPUTS = ["units.csv", "schedule.csv", "rates.csv", "policy.toml",
          *(f"trends/{u[0]}.csv" for u in demo.UNITS)]
OUTPUTS = ["out/findings.csv", "out/report.html", "out/report.json", "out/report.txt"]


def test_expected_files_are_committed():
    assert COMMITTED == sorted(INPUTS + OUTPUTS)


@pytest.fixture(scope="module")
def fresh(tmp_path_factory):
    d = tmp_path_factory.mktemp("fresh") / "demo"
    assert main(["demo", str(d)]) == 0
    return d


@pytest.mark.parametrize("name", COMMITTED)
def test_committed_file_matches_regenerated_bytes(fresh, name):
    assert (EX / name).read_bytes() == (fresh / name).read_bytes()


@pytest.mark.parametrize("name", COMMITTED)
def test_no_carriage_returns_in_committed_files(name):
    assert b"\r" not in (EX / name).read_bytes()


@pytest.mark.parametrize("name", COMMITTED)
def test_committed_files_end_with_newline(name):
    assert (EX / name).read_bytes().endswith(b"\n")


def test_docs_report_is_byte_identical_to_the_demo_report():
    assert (ROOT / "docs" / "example-report.html").read_bytes() == \
        (EX / "out" / "report.html").read_bytes()


def test_docs_report_matches_a_fresh_demo(fresh):
    a = hashlib.sha256((ROOT / "docs" / "example-report.html").read_bytes()).hexdigest()
    b = hashlib.sha256((fresh / "out" / "report.html").read_bytes()).hexdigest()
    assert a == b


def test_inputs_only(tmp_path):
    assert main(["demo", str(tmp_path / "d"), "--inputs-only"]) == 0
    got = sorted(p.relative_to(tmp_path / "d").as_posix() for p in (tmp_path / "d").rglob("*")
                 if p.is_file())
    assert got == sorted(INPUTS)


def test_report_json_matches_findings():
    counts = {r: v["count"] for r, v in JSON["rules"].items()}
    assert counts["DQ001"] == counts["DQ002"] == counts["DQ003"] == 2
    assert JSON["tool"] == "hvac-fdd" and "synthetic" in JSON["note"].lower()
    assert len(JSON["findings"]) == JSON["totals"]["findings"] == 13
    assert {s["unit"] for s in JSON["stories"]} == set(demo.STORY_UNITS)


def test_json_dedup_adds_up():
    t = JSON["totals"]
    assert round(t["est_cost_sum"] - t["est_cost_overlap"], 2) == t["est_cost"]
    assert round(t["kwh_sum"] - t["kwh_overlap"], 1) == round(t["kwh"], 1)
    assert sum(f["est_cost"] for f in JSON["findings"]) == pytest.approx(t["est_cost_sum"])


def test_json_units_add_up():
    t = JSON["totals"]
    assert sum(u["est_cost"] for u in JSON["units"]) == pytest.approx(t["est_cost"])
    assert sum(u["fault_hours"] for u in JSON["units"]) == pytest.approx(t["fault_hours"])


def test_json_findings_sorted_by_cost_with_ranks():
    costs = [f["est_cost"] for f in JSON["findings"]]
    assert costs == sorted(costs, reverse=True)
    assert [f["rank"] for f in JSON["findings"]] == list(range(1, len(costs) + 1))


def test_json_findings_have_causes_and_hours_by_day():
    for f in JSON["findings"]:
        assert f["likely_causes"] and sum(f["hours_by_day"].values()) == pytest.approx(f["hours"])


def test_json_states_assumptions_and_dedup():
    e = JSON["estimates"]
    assert len(e["assumptions"]) >= 6 and "largest electricity estimate" in e["dedup"]


def _floats(v):
    if isinstance(v, dict):
        for x in v.values():
            yield from _floats(x)
    elif isinstance(v, list):
        for x in v:
            yield from _floats(x)
    elif isinstance(v, float):
        yield v


def test_json_numbers_have_no_float_noise():
    n = 0
    for v in _floats(JSON):
        n += 1
        assert round(v, 2) == v, v
    assert n > 200


NEG_ZERO = re.compile(r"-\$?0(\.0+)?(?![\d.:])")


@pytest.mark.parametrize("name", OUTPUTS)
def test_no_negative_zero_anywhere(name):
    text = (EX / name).read_text(encoding="utf-8")
    text = re.sub(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}( ?[+-]\d{2}:\d{2})?", "", text)
    m = NEG_ZERO.search(text)
    assert not m, text[max(m.start() - 40, 0):m.end() + 20] if m else ""


def test_negative_zero_regex_works():
    assert NEG_ZERO.search("x -0.0 y") and NEG_ZERO.search("-$0.00,") and NEG_ZERO.search("-0%")
    assert not NEG_ZERO.search("-0.05 -$0.01 -10 rgba(0,0,0,.4)")


def test_findings_csv_lists_every_finding_and_issue():
    with (EX / "out" / "findings.csv").open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 13 + 6
    assert list(rows[0]) == ["rank", "unit", "rule", "severity", "point", "title", "occurrences",
                             "hours", "first_seen", "last_seen", "est_kwh", "est_therms",
                             "est_cost", "detail", "likely_causes"]
    assert sum(r["severity"] == "error" for r in rows) == 6


def test_policy_example_is_the_built_in_policy():
    from hvac_fdd.policy import POLICY_TOML

    assert (EX / "policy.toml").read_text(encoding="utf-8") == POLICY_TOML


def test_check_on_committed_files(capsys):
    assert main(["check", str(EX), "--policy", str(EX / "policy.toml")]) == 1
    assert capsys.readouterr().out == (EX / "out" / "findings.csv").read_text(encoding="utf-8")


def test_text_report_on_committed_files(capsys):
    assert main(["report", str(EX)]) == 0
    assert capsys.readouterr().out == (EX / "out" / "report.txt").read_text(encoding="utf-8")


def test_text_report_framing():
    text = " ".join((EX / "out" / "report.txt").read_text(encoding="utf-8").split())
    assert "not guaranteed savings" in text and "Synthetic Office Park (fictional)" in text
    assert "modeled on NIST APAR" in text.replace("Modeled", "modeled")
    assert "Likely causes to check" in text


def test_gitattributes_forces_lf():
    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "* text=auto eol=lf" in attrs and "*.png binary" in attrs
