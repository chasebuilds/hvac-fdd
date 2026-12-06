"""Repo hygiene: HVAC domain only, no compliance claims, no em dash, packaging, screenshots."""

import re
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "build", "dist", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv"}
TEXT_EXT = {".py", ".md", ".toml", ".csv", ".json", ".txt", ".html", ".yml", ".yaml", ".cfg", ""}
EM_DASH = chr(0x2014)
LOCAL_PATH = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]|[\\/](Users|home)[\\/]")


def text_files():
    out = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or any(part in SKIP_DIRS or part.endswith(".egg-info")
                                  for part in p.relative_to(ROOT).parts):
            continue
        if p.suffix in TEXT_EXT or p.name in {"LICENSE", ".gitignore", ".gitattributes"}:
            out.append(p)
    return sorted(out)


FILES = text_files()
SMALL = [p for p in FILES if "trends" not in p.parts]
TRENDS = [p for p in FILES if "trends" in p.parts]
ID = {"ids": lambda p: p.relative_to(ROOT).as_posix()}


def test_found_text_files():
    names = {p.name for p in FILES}
    assert {"README.md", "pyproject.toml", "LICENSE", "ci.yml", "findings.csv", "units.csv",
            "schedule.csv", "rates.csv", "AHU-1.csv", "RTU-2.csv", "policy.toml",
            "report.html", "report.json", "report.txt", "example-report.html",
            "_style.py"} <= names


def test_build_and_cache_leftovers_are_gitignored():
    # A venv, egg-info and caches exist after `pip install -e .`; never commit them.
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").split()
    for pattern in (".venv/", "*.egg-info/", ".pytest_cache/", "build/", "dist/", "__pycache__/"):
        assert pattern in ignored, pattern


@pytest.mark.parametrize("path", FILES, **ID)
def test_no_em_dash(path):
    assert EM_DASH not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", FILES, **ID)
def test_unix_line_endings(path):
    assert b"\r" not in path.read_bytes()


# Words from the project this repo was cut from. Built in pieces so this file does not trip
# its own check.
OLD_WORDS = [re.compile(x, re.I) for x in (
    "rec" + "ipe", r"\bme" + r"nus?\b", r"\bpla" + r"tes?\b", "ingred" + "ient",
    "resta" + "urant", "fo" + "od cost", "kit" + "chen", r"\bch" + r"efs?\b", "bis" + "tro",
    "me" + "nu-cost", "me" + "nu_cost")]
DOMAIN = [p for p in FILES if p.relative_to(ROOT).parts[0] in ("src", "tests", "docs",
                                                                "examples")
          or p.name in ("README.md", "pyproject.toml")]


@pytest.mark.parametrize("path", DOMAIN, **ID)
def test_no_words_from_the_old_domain(path):
    text = path.read_text(encoding="utf-8")
    for rx in OLD_WORDS:
        m = rx.search(text)
        assert not m, (rx.pattern, path.name, text[max(m.start() - 30, 0):m.end() + 30])


def test_old_word_check_catches_them():
    sample = ("the " + "Rec" + "ipe and " + "me" + "nu for the " + "resta" + "urant, "
              + "fo" + "od cost per " + "pla" + "te, " + "ingred" + "ient list, " + "ch" + "ef")
    assert sum(bool(rx.search(sample)) for rx in OLD_WORDS) >= 7


def test_old_word_check_allows_hvac_words():
    sample = ("template, platen, plateau, mischief, chief engineer, dampers, setpoint, "
              "economizer, compressor, air handler, return air")
    assert not any(rx.search(sample) for rx in OLD_WORDS)


def test_css_is_free_of_the_old_domain():
    from hvac_fdd._style import CSS

    for rx in OLD_WORDS:
        assert not rx.search(CSS)


# Never claim compliance, certification or guaranteed results. Built in pieces.
CLAIMS = re.compile("|".join((
    r"apar[- ]comp" + "liant", r"comp" + r"liant with (nist|apar|ashrae)",
    r"certif" + r"ied by", r"nist[- ]appro" + "ved", r"guaran" + r"teed (savings|to)",
    r"savings (are )?guaran" + "teed", r"ashrae[- ]comp" + "liant")), re.I)
SPEAKS = [p for p in SMALL if p.relative_to(ROOT).parts[0] in ("src", "docs", "examples")
          or p.name in ("README.md", "pyproject.toml")]


@pytest.mark.parametrize("path", SPEAKS, **ID)
def test_no_compliance_or_guarantee_claims(path):
    text = " ".join(path.read_text(encoding="utf-8").split())
    text = re.sub(r"not guaran" + r"teed savings", "", text, flags=re.I)
    m = CLAIMS.search(text)
    assert not m, (m.group(0) if m else "", path.name)


@pytest.mark.parametrize("phrase", ["APAR " + "compliant", "APAR-" + "compliant",
                                    "guaran" + "teed savings", "savings guaran" + "teed",
                                    "comp" + "liant with NIST", "NIST-appro" + "ved"])
def test_claims_check_catches_them(phrase):
    assert CLAIMS.search(f"this is {phrase} here")


def test_claims_check_allows_the_disclaimers():
    assert not CLAIMS.search("modeled on NIST APAR, makes no compliance claim, estimates")


@pytest.mark.parametrize("path", ["README.md", "examples/demo/out/report.txt",
                                  "examples/demo/out/report.html", "docs/example-report.html"])
def test_apar_named_with_modeled_on(path):
    text = " ".join((ROOT / path).read_text(encoding="utf-8").split())
    assert "odeled on NIST APAR (Air handler Performance Assessment Rules)" in text
    assert "not guaranteed savings" in text


@pytest.mark.parametrize("path", SPEAKS, **ID)
def test_every_apar_mention_is_modeled_on_or_a_disclaimer(path):
    text = " ".join(path.read_text(encoding="utf-8").split())
    for m in re.finditer(r"APAR", text):
        around = text[max(m.start() - 160, 0):m.end() + 120].lower()
        assert any(w in around for w in ("modeled on", "not apar", "no compliance", "such as apar",
                                         "claims compliance")), around


# Findings describe equipment, never people. Built in pieces.
BLAME = re.compile(r"\b(" + "|".join((
    "negl" + "ig\\w*", "incom" + "petent", "la" + "zy", "fau" + "lt of", "bla" + "me\\w*",
    "care" + "less")) + r")\b", re.I)


@pytest.mark.parametrize("path", SPEAKS, **ID)
def test_no_words_that_blame_anyone(path):
    m = BLAME.search(path.read_text(encoding="utf-8"))
    assert not m, (m.group(0) if m else "", path.name)


def test_blame_check_catches_them():
    assert BLAME.search("a negl" + "igent tech") and BLAME.search("the fau" + "lt of staff")
    assert not BLAME.search("fault detection, sensor fault, default, faults")


PUBLIC = [p for p in SMALL
          if p.relative_to(ROOT).parts[0] in ("docs", "examples") or p.name == "README.md"]


@pytest.mark.parametrize("path", PUBLIC, **ID)
def test_no_local_paths_in_public_files(path):
    assert not LOCAL_PATH.search(path.read_text(encoding="utf-8"))


def test_local_path_regex_works():
    assert LOCAL_PATH.search("C:" + chr(92) + "x") and LOCAL_PATH.search("/" + "home" + "/x")
    assert not LOCAL_PATH.search("https://github.com/chasebuilds/hvac-fdd")


@pytest.mark.parametrize("path", TRENDS, **ID)
def test_trend_files_hold_only_trend_columns(path):
    head = path.read_text(encoding="utf-8").splitlines()[0].split(",")
    from hvac_fdd.model import AHU_COLUMNS, RTU_COLUMNS

    assert tuple(head) in (AHU_COLUMNS, RTU_COLUMNS)


SRC = sorted((ROOT / "src" / "hvac_fdd").glob("*.py"))


def test_source_files():
    assert [p.name for p in SRC] == [
        "__init__.py", "__main__.py", "_style.py", "analysis.py", "cli.py", "demo.py",
        "detect.py", "energy.py", "html_report.py", "loader.py", "model.py", "policy.py",
        "reports.py", "rules.py", "schedule.py", "story.py", "values.py"]


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_no_builtin_hash_or_global_seed(path):
    text = path.read_text(encoding="utf-8")
    assert "hash" + "(" not in text and "random.seed(" not in text


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_stdlib_only_imports(path):
    allowed = set(sys.stdlib_module_names) | {"hvac_fdd", "__future__"}
    found = 0
    for m in re.finditer(r"^\s*(?:from\s+([A-Za-z_]\w*)[\w.]*\s+import\b|import\s+([A-Za-z_]\w*))",
                         path.read_text(encoding="utf-8"), re.M):
        found += 1
        name = m.group(1) or m.group(2)
        assert name in allowed, name
    assert found or path.name in ("__init__.py", "_style.py")


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_no_zoneinfo_or_naive_now(path):
    text = path.read_text(encoding="utf-8")
    assert "zoneinfo" not in text and "datetime.now" not in text and "today(" not in text


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_source_is_typed_with_future_annotations(path):
    if path.name in ("__init__.py", "__main__.py", "_style.py"):
        pytest.skip("no annotations here")
    assert "from __future__ import annotations" in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_functions_have_return_annotations(path):
    text = path.read_text(encoding="utf-8")
    for m in re.finditer(r"^\s*def \w+\((?:[^()]|\([^()]*\))*\)(\s*->)?", text, re.M):
        assert m.group(1), m.group(0)[:60]


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_source_has_a_docstring_or_is_tiny(path):
    text = path.read_text(encoding="utf-8")
    assert text.startswith('"""') or len(text) < 100


def test_generator_uses_an_explicit_seeded_random():
    text = (ROOT / "src" / "hvac_fdd" / "demo.py").read_text(encoding="utf-8")
    assert "random.Random(seed)" in text
    assert "import time" not in text


def test_story_finder_has_no_planted_names():
    text = (ROOT / "src" / "hvac_fdd" / "story.py").read_text(encoding="utf-8")
    assert "demo" not in text and "STUCK" not in text and "SCHEDULE_CHANGE" not in text


@pytest.mark.parametrize("path", PUBLIC + SRC, **ID)
def test_no_street_addresses_emails_or_phones(path):
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"\b\d{1,5} [A-Z][a-z]+ (Street|St|Avenue|Ave|Road|Rd|Drive|Dr|Lane|"
                         r"Ln|Boulevard|Blvd|Court|Ct|Way|Hwy|Place|Pl)\b", text)
    assert not re.search(r"[\w.+-]+@[\w-]+\.(com|org|net|edu)\b", text)
    assert not re.search(r"\b\d{3}[-.]\d{3}[-.]\d{4}\b", text)


def test_demo_units_have_no_personal_columns():
    head = (ROOT / "examples" / "demo" / "units.csv").read_text(
        encoding="utf-8").splitlines()[0].lower().split(",")
    for word in ("name", "tech", "staff", "owner", "address", "phone", "email", "tenant"):
        assert not any(word in h for h in head), word


def test_fictional_site_named_plainly():
    assert "Synthetic Office Park (fictional)" in (ROOT / "README.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def pyproject():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_pyproject_script_and_python(pyproject):
    assert pyproject["project"]["scripts"]["hvac-fdd"] == "hvac_fdd.cli:main"
    assert pyproject["project"]["requires-python"] == ">=3.11"
    assert pyproject["project"]["dependencies"] == []


def test_pyproject_identity(pyproject):
    assert pyproject["project"]["authors"] == [{"name": "chasebuilds"}]
    assert pyproject["project"]["name"] == "hvac-fdd"
    assert pyproject["project"]["urls"]["Homepage"] == "https://github.com/chasebuilds/hvac-fdd"


@pytest.mark.parametrize("word", ["HVAC", "fault detection", "BAS", "trend", "air handler",
                                  "rooftop unit", "modeled on NIST APAR",
                                  "Air handler Performance Assessment Rules", "Estimates",
                                  "not guaranteed savings"])
def test_pyproject_description_is_hvac_domain(pyproject, word):
    d = pyproject["project"]["description"]
    assert word.lower() in d.lower()
    assert not any(rx.search(d) for rx in OLD_WORDS)
    assert not CLAIMS.search(re.sub("not guaranteed savings", "", d, flags=re.I))


def test_pyproject_keywords_are_hvac_domain(pyproject):
    kw = pyproject["project"]["keywords"]
    assert {"hvac", "fault-detection", "fdd", "building-automation", "bas", "air-handler",
            "economizer", "energy"} <= set(kw)
    assert not any(rx.search(" ".join(kw)) for rx in OLD_WORDS)


@pytest.mark.parametrize("word", ["hvac", "fault detection", "building automation system",
                                  "trend logs", "air handler", "rooftop unit", "economizer",
                                  "simultaneous heating and cooling", "short cycl",
                                  "sensor drift", "outdoor air damper", "supply air temperature",
                                  "occupancy schedule", "review queue", "likely causes to check"])
def test_readme_is_hvac_domain(word):
    text = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split()).lower()
    assert text.startswith("# hvac-fdd") and word in text


def test_pytest_config(pyproject):
    ini = pyproject["tool"]["pytest"]["ini_options"]
    assert ini["pythonpath"] == ["src"] and ini["testpaths"] == ["tests"]


def test_ruff_config(pyproject):
    assert {"build", "dist"} <= set(pyproject["tool"]["ruff"]["extend-exclude"])
    assert pyproject["tool"]["ruff"]["target-version"] == "py311"


def test_license_text():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License") and "Copyright (c) 2026 chasebuilds" in text


def test_ci_workflow():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for s in ("ubuntu-latest", "windows-latest", '"3.11"', '"3.14"', "actions/checkout@v7",
              "actions/setup-python@v7", "contents: read", "ruff check .", "pytest"):
        assert s in ci, s


def test_gitignore_covers_caches():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for s in (".venv/", "__pycache__/", ".pytest_cache/", ".ruff_cache/", "*.egg-info/"):
        assert s in text


def test_version_matches(pyproject):
    from hvac_fdd import __version__

    assert pyproject["project"]["version"] == __version__


def test_readme_urls_are_allowlisted():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for url in re.findall(r"https?://[^\s)\]>\"'`]+", text):
        assert url.startswith(("https://github.com/chasebuilds/", "https://img.shields.io/",
                               "https://chasebuilds.github.io/")), url


def test_docs_folder_contents():
    names = sorted(p.name for p in (ROOT / "docs").iterdir())
    assert names == ["example-report.html", "overview-light.png", "trends-dark.png"]


@pytest.mark.parametrize("name", ["overview-light.png", "trends-dark.png"])
def test_screenshots_are_real_pngs(name):
    data = (ROOT / "docs" / name).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 20000
    assert int.from_bytes(data[16:20], "big") == 1280
    assert int.from_bytes(data[20:24], "big") == 900
