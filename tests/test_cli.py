"""Command line, in process and as `python -m hvac_fdd` in a child with PYTHONPATH=src."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import texts

from hvac_fdd import __version__
from hvac_fdd.cli import main

ROOT = Path(__file__).resolve().parents[1]


def child(*args, cwd=None):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (str(ROOT / "src"), os.environ.get("PYTHONPATH")) if p)}
    return subprocess.run([sys.executable, "-m", "hvac_fdd", *args], capture_output=True,
                          text=True, encoding="utf-8", env=env, cwd=cwd or ROOT, check=False)


def write_site(folder, **kw):
    u, s, r, t = texts(**kw)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "units.csv").write_text(u, encoding="utf-8")
    (folder / "schedule.csv").write_text(s, encoding="utf-8")
    (folder / "rates.csv").write_text(r, encoding="utf-8")
    (folder / "trends").mkdir(exist_ok=True)
    for k, v in t.items():
        (folder / "trends" / f"{k}.csv").write_text(v, encoding="utf-8")
    return folder


def fight(i, local, row):
    if 8 <= local.hour < 10:
        row.update(htg_valve=20, clg_valve=30)


def test_child_version():
    r = child("--version")
    assert r.returncode == 0 and r.stdout.strip() == f"hvac-fdd {__version__}"


def test_child_rules():
    r = child("rules")
    assert r.returncode == 0
    lines = r.stdout.splitlines()
    assert len(lines) == 13 and lines[0].startswith("HV001") and lines[-1].startswith("DQ003")


def test_child_policy():
    from hvac_fdd.policy import POLICY_TOML

    r = child("policy")
    assert r.returncode == 0 and r.stdout == POLICY_TOML


def test_child_report_on_site(tmp_path):
    site = write_site(tmp_path / "s", ahu=fight)
    r = child("report", str(site))
    assert r.returncode == 0 and "HV001" in r.stdout and "$3.20" in r.stdout


def test_child_missing_folder(tmp_path):
    r = child("report", str(tmp_path / "nope"))
    assert r.returncode == 2 and "error: not a folder" in r.stderr


def test_child_no_args():
    assert child().returncode == 2


@pytest.mark.parametrize("fmt,needle", [("text", "Review queue"), ("json", '"tool": "hvac-fdd"'),
                                        ("html", "<!doctype html>"), ("csv", "rank,unit,rule")])
def test_report_formats(tmp_path, capsys, fmt, needle):
    site = write_site(tmp_path / "s", ahu=fight)
    assert main(["report", str(site), "--format", fmt]) == 0
    assert needle in capsys.readouterr().out


def test_report_to_file(tmp_path):
    site = write_site(tmp_path / "s", ahu=fight)
    out = tmp_path / "r.json"
    assert main(["report", str(site), "--format", "json", "-o", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["totals"]["findings"] == 1
    assert b"\r\n" not in out.read_bytes()


def test_check_exit_codes(tmp_path, capsys):
    clean = write_site(tmp_path / "clean")
    assert main(["check", str(clean)]) == 0
    review = write_site(tmp_path / "rev", ahu=fight)
    assert main(["check", str(review)]) == 0
    bad = write_site(tmp_path / "bad", ahu=lambda i, local, row: row.update(oat="999.9")
                     if i == 3 else None)
    assert main(["check", str(bad)]) == 1
    capsys.readouterr()


def test_check_filters(tmp_path, capsys):
    site = write_site(tmp_path / "s", ahu=fight, rtu=lambda i, local, row: row.update(
        fan_status=1) if 20 <= local.hour < 23 else None)
    assert main(["check", str(site), "--rule", "hv006"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 2 and ",HV006," in out[1]
    assert main(["check", str(site), "--unit", "AHU-T"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 2 and ",HV001," in out[1]


def test_check_unknown_rule_and_unit(tmp_path, capsys):
    site = write_site(tmp_path / "s")
    assert main(["check", str(site), "--rule", "HV999"]) == 2
    assert main(["check", str(site), "--unit", "NOPE"]) == 2
    err = capsys.readouterr().err
    assert "unknown rule HV999" in err and "unknown unit NOPE" in err


def test_bad_policy(tmp_path, capsys):
    site = write_site(tmp_path / "s")
    p = tmp_path / "p.toml"
    p.write_text("[thresholds]\nnope = 1\n", encoding="utf-8")
    assert main(["report", str(site), "--policy", str(p)]) == 2
    assert "unknown threshold" in capsys.readouterr().err


def test_policy_override_changes_result(tmp_path, capsys):
    site = write_site(tmp_path / "s", ahu=fight)
    p = tmp_path / "p.toml"
    p.write_text("[min_minutes]\nHV001 = 180\n", encoding="utf-8")
    assert main(["check", str(site), "--policy", str(p)]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 1


def test_policy_to_file(tmp_path):
    out = tmp_path / "p.toml"
    assert main(["policy", "-o", str(out)]) == 0
    from hvac_fdd.policy import load_policy

    assert load_policy(out).name.startswith("Example policy")


def test_demo_with_seed(tmp_path, capsys):
    assert main(["demo", str(tmp_path / "d"), "--inputs-only", "--seed", "3"]) == 0
    assert "wrote 10 files" in capsys.readouterr().out
