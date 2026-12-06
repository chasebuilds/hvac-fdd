"""The HTML report: tabs by query string, themes, accessible tables and charts, no assets."""

import re
from datetime import date
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path

import pytest
from helpers import run, set_in

from hvac_fdd.html_report import TABS, hbar, heatmap, lines, to_html

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "examples" / "demo" / "out" / "report.html").read_text(encoding="utf-8")
TAB_IDS = [k for k, _ in TABS]
VOID = ("meta", "line", "rect", "circle", "path", "br", "input")


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.svgs, self.ths, self.sections, self.links = [], [], [], [], []
        self.ok = True

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "svg":
            self.svgs.append((list(self.stack), a))
        if tag == "th":
            self.ths.append(a)
        if tag == "section":
            self.sections.append(a)
        if tag == "a":
            self.links.append(a.get("href", ""))
        if tag not in VOID:
            self.stack.append((tag, a.get("class", "")))

    def handle_startendtag(self, tag, attrs):
        if tag == "svg":
            self.svgs.append((list(self.stack), dict(attrs)))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        while self.stack:
            t, _ = self.stack.pop()
            if t == tag:
                return
        self.ok = False


@lru_cache(maxsize=1)
def parsed():
    p = Tags()
    p.feed(HTML)
    return p


def test_doctype_and_title():
    assert HTML.startswith("<!doctype html>") and "<title>hvac-fdd report</title>" in HTML


def test_tabs():
    assert TAB_IDS == ["overview", "units", "findings", "trends", "method"]


@pytest.mark.parametrize("tab", TAB_IDS)
def test_every_tab_has_a_section_and_a_query_link(tab):
    assert f'<section id="{tab}"' in HTML and f'href="?tab={tab}"' in HTML


def test_only_overview_is_shown_by_default():
    secs = {s["id"]: s for s in parsed().sections}
    assert "hidden" not in secs["overview"] and all("hidden" in secs[t] for t in TAB_IDS[1:])


def test_tabs_use_query_string_not_hash():
    assert "location.hash" not in HTML and "URLSearchParams" in HTML and "p.get('tab')" in HTML
    assert 'href="#' not in HTML


def test_theme_query_and_toggle():
    assert "p.get('theme')" in HTML and 'id="theme"' in HTML
    assert ":root[data-theme=dark]" in HTML and "prefers-color-scheme:dark" in HTML
    assert ':root:not([data-theme=light])' in HTML


def test_every_th_has_scope_col():
    assert len(parsed().ths) > 60 and all(t.get("scope") == "col" for t in parsed().ths)


def test_every_svg_sits_in_its_own_horizontal_scroller():
    svgs = parsed().svgs
    assert len(svgs) >= 20
    for stack, attrs in svgs:
        assert stack[-1] == ("div", "chart"), stack[-1]
        assert attrs.get("role") == "img" and attrs.get("aria-label")
    assert ".chart{overflow-x:auto" in HTML


def test_one_svg_per_scroller():
    assert HTML.count('<div class="chart">') == HTML.count("<svg")


def test_html_is_well_nested():
    assert parsed().ok


def test_no_external_assets():
    assert not re.search(r"""src=["']https?://""", HTML)
    assert "@import" not in HTML and "<link" not in HTML and "<script src" not in HTML


def test_only_link_out_is_the_related_report():
    ext = [h for h in parsed().links if h.startswith("http")]
    assert ext == ["https://chasebuilds.github.io/utility-audit/example-report.html"]


def test_body_has_background():
    assert "html{background:var(--bg)" in HTML and "body{" in HTML


def test_numbers_print_beside_bars():
    n = 0
    for m in re.finditer(r'<rect class="bar[^"]*"[^>]*><title>([^<]*)</title></rect><text[^>]*>'
                         r"([^<]+)</text>", HTML):
        n += 1
        assert m.group(2).strip() and m.group(2) in m.group(1)
    assert n == HTML.count('<rect class="bar') > 15


def test_lines_use_dash_patterns_and_names():
    for style in ("dash", "dot", "dashdot"):
        assert 'class="ln l' in HTML and f" {style}\"" in HTML
    assert "solid, " in HTML or ": solid" in HTML


def test_heatmap_cells_print_hours():
    cells = re.findall(r'<rect class="hm([1-4])"[^>]*><title>[^<]*</title></rect><text '
                       r'class="small"[^>]*>([^<]+)</text>', HTML)
    assert len(cells) > 100
    assert all(t == "<1" or t.replace("&lt;", "<") == "<1" or t.isdigit() for _, t in cells) or \
        all(re.fullmatch(r"(&lt;1|\d+)", t) for _, t in cells)


def test_heatmap_legend_explains_levels():
    assert "Each cell prints its hours" in HTML and "over 12 h" in HTML


def test_stories_callouts_and_trend_panels():
    assert HTML.count('<p class="callout">') == 8  # overview and trends
    for unit in ("AHU-2", "AHU-3", "AHU-4", "RTU-2"):
        assert f"<b>{unit}, HV" in HTML


def test_review_queue_rows_and_filters():
    assert 'id="funit"' in HTML and 'id="frule"' in HTML and 'id="queue"' in HTML
    assert len(re.findall(r'<tr data-unit="[^"]+" data-rule="HV\d{3}"', HTML)) == 13


def test_queue_is_sorted_by_cost_first_row():
    first = re.search(r'<tr data-unit="([^"]+)" data-rule="(HV\d{3})"', HTML)
    assert first.groups() == ("AHU-4", "HV006")


def test_framing_text():
    text = " ".join(HTML.split())
    assert "not guaranteed savings" in text and "Synthetic Office Park (fictional)" in text
    assert "Modeled on NIST APAR (Air handler Performance Assessment Rules)" in text
    assert "claims compliance" in text and "likely causes to check" in text.lower()


def test_never_claims_compliance():
    low = HTML.lower()
    assert "apar compliant" not in low and "apar-compliant" not in low
    assert "savings guaranteed" not in low and "guaranteed savings" in low


def test_dedup_method_is_shown_with_numbers():
    assert "Overlap removed" in HTML and "Headline, deduplicated" in HTML
    assert "$18.00" in HTML and "$956.11" in HTML and "$974.11" in HTML


def test_tiles_have_precise_labels():
    for k in ("Units trended", "Trend days", "Samples kept", "Findings to review",
              "Fault hours, deduplicated", "Estimated cost, deduplicated",
              "Estimated electricity, deduplicated", "Estimated gas, deduplicated"):
        assert f'<div class="k">{k}</div>' in HTML


def test_method_tab_has_thresholds_assumptions_limits():
    for h in ("Definitions", "Rules", "Thresholds and persistence",
              "Estimates and double counting", "Limits", "Data quality", "Related"):
        assert f"<h2>{h}</h2>" in HTML


def test_no_em_dash_in_report():
    assert chr(0x2014) not in HTML


def test_hbar_empty_and_values():
    assert "Nothing to show" in hbar([], "x")
    assert "Nothing to show" in hbar([("a", 0, 0, "0")], "x")
    out = hbar([("a", 2, 0, "two"), ("b", 1, 1, "one")], "x")
    assert ">two</text>" in out and ">one</text>" in out and 'aria-label="x"' in out


def test_lines_chart_gaps_and_end_labels():
    assert "Nothing to show" in lines([], [], "x")
    assert "Nothing to show" in lines(["a"], [("s", [None])], "x")
    out = lines(["01", "", "03"], [("One", [1.0, None, 3.0]), ("Two", [2.0, 2.5, None])], "l",
                " F")
    assert "One, last 3.0 F</text>" in out and "Two, last 2.5 F</text>" in out
    assert out.count("M") >= 3  # the gap starts a new segment


def test_lines_end_values_can_be_left_off():
    out = lines(["01", "02"], [("Share", [100.0, 0.0])], "l", "%", end_values=False)
    assert ">Share</text>" in out and "0.0%" not in out


def test_demo_schedule_chart_legend_is_not_a_bare_last_value():
    html = (ROOT / "docs" / "example-report.html").read_text(encoding="utf-8")
    assert ">Scheduled 0.0%<" not in html and ">Fan running 0.0%<" not in html
    assert "h this week)</text>" in html


def test_heatmap_function():
    out = heatmap("U", {date(2026, 1, 6): 3.0, date(2026, 1, 7): 0.5}, date(2026, 1, 5),
                  date(2026, 1, 18))
    assert 'class="hm2"' in out and ">3</text>" in out and ">&lt;1</text>" in out
    assert out.count("<rect") == 14


def test_escaping():
    out = hbar([("<b>", 1, 0, "&")], "a<b")
    assert "<b>" not in out and "&lt;b&gt;" in out and "&amp;" in out


def test_small_report_renders():
    h = to_html(run())
    assert h.endswith("</html>\n") and "No story found" in h
    for tab in TAB_IDS:
        assert f'<section id="{tab}"' in h


def test_small_report_with_findings():
    h = to_html(run(ahu=set_in(8, 0, 10, 0, htg_valve=20, clg_valve=30)))
    assert 'data-rule="HV001"' in h and "$3.20" in h


def test_unestimated_shows_words_not_zero_dollars():
    h = to_html(run(ahu=set_in(8, 0, 16, 0, oat=41.0)))
    assert "not estimated" in h
