"""Self-contained HTML report: inline SVG charts, tabs, light and dark, no external assets.

Tabs are chosen with a ?tab= query (and ?theme=light or dark), never a #hash, so a link or a
headless screenshot can open any tab directly. Every chart sits in its own horizontal
scroller and never uses colour alone: bars print their values, lines differ in dash pattern
and carry their name at the end, and heatmap cells print their hours.
"""

from __future__ import annotations

from datetime import date, timedelta
from html import escape
from typing import Any

from hvac_fdd import __version__
from hvac_fdd._style import CSS
from hvac_fdd.analysis import Analysis, rule_counts
from hvac_fdd.model import POINT_NAMES
from hvac_fdd.policy import THRESHOLD_KEYS
from hvac_fdd.reports import ASSUMPTIONS, COMPANY, DEDUP, LIMITS, NOTE
from hvac_fdd.rules import DATA_RULES, ESTIMATED, REVIEW_RULES, RULES
from hvac_fdd.values import money, num

TABS = (("overview", "Overview"), ("units", "Units"), ("findings", "Findings"),
        ("trends", "Trends"), ("method", "Method"))
STYLES = ("", "dash", "dot", "dashdot")
SHAPES = ("circle", "square", "triangle", "diamond")
STYLE_WORDS = ("solid", "dashed", "dotted", "dash-dot")
RELATED = (("utility-audit", "https://chasebuilds.github.io/utility-audit/example-report.html",
            "utility bill audit with weather-normalized usage, built the same way"),)

JS = """
(function(){
var p=new URLSearchParams(location.search),t=p.get('theme');
if(t==='dark'||t==='light'){document.documentElement.setAttribute('data-theme',t);}
var tabs=%TABS%;
function show(id){if(tabs.indexOf(id)<0)id='overview';
tabs.forEach(function(x){var s=document.getElementById(x);if(s)s.hidden=(x!==id);
var a=document.querySelector('nav a[data-tab="'+x+'"]');if(a)a.classList.toggle('on',x===id);});}
document.querySelectorAll('nav a[data-tab]').forEach(function(a){
a.addEventListener('click',function(ev){ev.preventDefault();var id=a.getAttribute('data-tab');
var q=new URLSearchParams(location.search);q.set('tab',id);
history.replaceState(null,'','?'+q.toString());show(id);window.scrollTo(0,0);});});
show(p.get('tab')||'overview');window.scrollTo(0,0);
setTimeout(function(){window.scrollTo(0,0);},0);
document.getElementById('theme').addEventListener('click',function(){
var r=document.documentElement,d=r.getAttribute('data-theme');
var dark=d?d==='dark':matchMedia('(prefers-color-scheme: dark)').matches;
r.setAttribute('data-theme',dark?'light':'dark');});
var f={unit:'all',rule:'all'};
function apply(){var n=0;document.querySelectorAll('#queue tbody tr').forEach(function(tr){
var ok=(f.unit==='all'||tr.getAttribute('data-unit')===f.unit)&&
(f.rule==='all'||tr.getAttribute('data-rule')===f.rule);tr.hidden=!ok;if(ok)n++;});
var c=document.getElementById('shown');if(c)c.textContent=n;}
['unit','rule'].forEach(function(k){document.querySelectorAll('#f'+k+' button').forEach(
function(b){b.addEventListener('click',function(){f[k]=b.getAttribute('data-k');
document.querySelectorAll('#f'+k+' button').forEach(function(x){
x.classList.toggle('on',x===b);});apply();});});});
})();
""".replace("%TABS%", "[" + ",".join(f"'{k}'" for k, _ in TABS) + "]")


def _e(v: object) -> str:
    return escape(str(v), quote=True)


def _tile(k: str, v: str, note: str = "", hi: bool = False) -> str:
    n = f'<div class="n">{_e(note)}</div>' if note else ""
    return (f'<div class="tile{" hi" if hi else ""}"><div class="k">{_e(k)}</div>'
            f'<div class="v">{_e(v)}</div>{n}</div>')


def _table(headers: list[str], rows: list[list[Any]], left: int = 1,
           attrs: list[str] | None = None, table_id: str = "",
           cls: list[str] | None = None) -> str:
    """A table; columns before `left` are text, the rest numbers, unless `cls` gives each
    column's class ("" text, "n" number, "w" wide text)."""
    cls = cls or ["" if i < left else "n" for i in range(len(headers))]
    head = "".join(f'<th scope="col" class="{cls[i]}">{_e(h)}</th>'
                   for i, h in enumerate(headers))
    body = []
    for k, r in enumerate(rows):
        cells = "".join(f'<td class="{cls[i]}">{_e(c)}</td>' for i, c in enumerate(r))
        body.append(f"<tr{attrs[k] if attrs else ''}>{cells}</tr>")
    tid = f' id="{table_id}"' if table_id else ""
    return (f'<div class="scroll"><table{tid}><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def _svg(w: int, h: int, aria: str, body: str) -> str:
    return (f'<div class="chart"><svg viewBox="0 0 {w} {h}" width="{w}" role="img" '
            f'aria-label="{_e(aria)}" xmlns="http://www.w3.org/2000/svg">{body}</svg></div>')


def hbar(items: list[tuple[str, float, int, str]], aria: str, left: int = 140,
         right: int = 170, w: int = 680) -> str:
    """Horizontal bars from zero; each item is (label, value, colour index, value text), and
    the value text is printed beside every bar."""
    if not items or max(v for _, v, _, _ in items) <= 0:
        return '<p class="note">Nothing to show.</p>'
    row = 24
    top = max(v for _, v, _, _ in items)
    p = []
    for i, (label, v, c, text) in enumerate(items):
        y = 4 + row * i
        bw = (w - left - right) * max(v, 0) / top
        p.append(f'<text class="muted" x="{left - 8}" y="{y + 15}" text-anchor="end">'
                 f'{_e(label)}</text><rect class="bar b{c}" x="{left}" y="{y + 3}" '
                 f'width="{max(bw, 1.5):.1f}" height="{row - 8}" rx="4"><title>{_e(label)}: '
                 f'{_e(text)}</title></rect><text x="{left + bw + 6:.1f}" y="{y + 15}">'
                 f'{_e(text)}</text>')
    return _svg(w, 8 + row * len(items), aria, "".join(p))


def _marker(shape: str, cls: str, x: float, y: float) -> str:
    if shape == "square":
        return f'<rect class="{cls}" x="{x - 4:.1f}" y="{y - 4:.1f}" width="8" height="8"/>'
    if shape == "triangle":
        return (f'<path class="{cls}" d="M{x:.1f},{y - 5:.1f}L{x + 5:.1f},{y + 4:.1f}'
                f'L{x - 5:.1f},{y + 4:.1f}Z"/>')
    if shape == "diamond":
        return (f'<path class="{cls}" d="M{x:.1f},{y - 5:.1f}L{x + 5:.1f},{y:.1f}'
                f'L{x:.1f},{y + 5:.1f}L{x - 5:.1f},{y:.1f}Z"/>')
    return f'<circle class="{cls}" cx="{x:.1f}" cy="{y:.1f}" r="4"/>'


def lines(labels: list[str], series: list[tuple[str, list[float | None]]], aria: str,
          unit: str = "", w: int = 1080, h: int = 210, end_values: bool = True) -> str:
    """Line chart with gaps where a value is missing. Each series has its own dash pattern
    and marker shape, and its name is printed at the right end, with its last value marked
    as "last" unless end_values is False (for series where the last hour means nothing)."""
    vals = [v for _, vs in series for v in vs if v is not None]
    if not labels or not vals:
        return '<p class="note">Nothing to show.</p>'
    left, right, top_pad, bottom = 50, 200, 12, 26
    lo, hi = min(vals), max(vals)
    pad = max((hi - lo) * 0.1, 1.0)
    ymin, ymax = lo - pad, hi + pad
    plot = h - top_pad - bottom
    step = (w - left - right) / max(len(labels) - 1, 1)

    def y(v: float) -> float:
        return top_pad + plot * (1 - (v - ymin) / (ymax - ymin))

    p = []
    span = ymax - ymin
    tick_step = next(s for s in (0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000, 5000)
                     if span / s <= 5)
    tick = (int(ymin // tick_step) + 1) * tick_step
    while tick < ymax:
        p.append(f'<line class="axis" x1="{left}" x2="{w - right}" y1="{y(tick):.1f}" '
                 f'y2="{y(tick):.1f}"/><text class="muted" x="{left - 6}" '
                 f'y="{y(tick) + 4:.1f}" text-anchor="end">{num(tick, 0 if tick_step >= 1 else 1)}'
                 f'{_e(unit)}</text>')
        tick += tick_step
    shown = [i for i, lab in enumerate(labels) if lab]
    every = max(1, len(shown) // 8)
    for k, i in enumerate(shown):
        if k % every == 0:
            p.append(f'<line class="axis" x1="{left + i * step:.1f}" x2="{left + i * step:.1f}" '
                     f'y1="{top_pad}" y2="{h - bottom}"/><text class="muted" '
                     f'x="{left + i * step:.1f}" y="{h - 8}" text-anchor="middle">'
                     f'{_e(labels[i])}</text>')
    ends: list[float] = []
    for k, (name, vs) in enumerate(series):
        c = k % 4
        parts, pen = [], "M"
        for i, v in enumerate(vs):
            if v is None:
                pen = "M"
                continue
            parts.append(f"{pen}{left + i * step:.1f},{y(v):.1f}")
            pen = "L"
        if not parts:
            continue
        p.append(f'<path class="ln l{c} {STYLES[c]}" d="{"".join(parts)}"><title>{_e(name)}'
                 f"</title></path>")
        last = next((v for v in reversed(vs) if v is not None), None)
        ly = y(last) + 4 if last is not None else top_pad + 10
        while any(abs(ly - e) < 14 for e in ends):
            ly += 14
        ends.append(ly)
        lv = "" if last is None or not end_values else f", last {num(last)}{unit}"
        p.append(f'<line class="ln l{c} {STYLES[c]}" x1="{w - right + 6}" x2="{w - right + 24}" '
                 f'y1="{ly - 4:.1f}" y2="{ly - 4:.1f}"/>'
                 + _marker(SHAPES[c], f"mk{c}", w - right + 15, ly - 4)
                 + f'<text x="{w - right + 30}" y="{ly:.1f}">{_e(name)}{_e(lv)}</text>')
    return _svg(w, h, aria, "".join(p))


def _level(hrs: float) -> int:
    return 0 if hrs <= 0 else 1 if hrs <= 2 else 2 if hrs <= 6 else 3 if hrs <= 12 else 4


def heatmap(unit: str, heat: dict[date, float], start: date, end: date) -> str:
    """Calendar of fault hours by day: one column per week, Monday at the top. Each cell
    prints its hours, so the shading is never the only signal."""
    first = start - timedelta(days=start.weekday())
    weeks = (end - first).days // 7 + 1
    cw, ch, left, top = 30, 20, 40, 22
    w, h = left + cw * weeks + 10, top + ch * 7 + 8
    p = []
    for r, name in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")):
        p.append(f'<text class="muted" x="{left - 6}" y="{top + r * ch + 14}" '
                 f'text-anchor="end">{name}</text>')
    for k in range(weeks):
        d0 = first + timedelta(days=7 * k)
        if k % 2 == 0:
            p.append(f'<text class="muted small" x="{left + k * cw + 2}" y="{top - 8}">'
                     f'{d0.strftime("%m-%d")}</text>')
        for r in range(7):
            d = d0 + timedelta(days=r)
            if d < start or d > end:
                continue
            hrs = heat.get(d, 0.0)
            lv = _level(hrs)
            x, yy = left + k * cw, top + r * ch
            txt = "" if hrs <= 0 else ("<1" if hrs < 1 else num(hrs, 0))
            p.append(f'<rect class="hm{lv}" x="{x + 1}" y="{yy + 1}" width="{cw - 2}" '
                     f'height="{ch - 2}" rx="3"><title>{unit} {d}: {num(hrs, 2)} fault hours'
                     f'</title></rect>')
            if txt:
                p.append(f'<text class="small" x="{x + cw / 2:.0f}" y="{yy + 14}" '
                         f'text-anchor="middle">{_e(txt)}</text>')
    return _svg(w, h, f"Fault hours by day for {unit}, weeks across, Monday at the top", "".join(p))


def _legend_heat() -> str:
    items = [("hm1", "up to 2 h"), ("hm2", "2 to 6 h"), ("hm3", "6 to 12 h"),
             ("hm4", "over 12 h")]
    return ('<div class="legend">' + "".join(f'<span><span class="sw {c}"></span>{t}</span>'
                                             for c, t in items)
            + "<span>Each cell prints its hours; blank means no finding that day.</span></div>")


def _cost(f: Any) -> str:
    return money(f.cents) if f.estimated else "not estimated"


def _story_panels(an: Analysis) -> str:
    if not an.stories:
        return '<div class="panel"><p class="note">No story found by the story finder.</p></div>'
    out = []
    for s in an.stories:
        charts = []
        for c in s["charts"]:
            styles = ", ".join(f"{name}: {STYLE_WORDS[k % 4]}"
                               for k, (name, _) in enumerate(c["series"]))
            charts.append(f'<div><h3>{_e(c["title"])}</h3><p class="note">{_e(styles)}.</p>'
                          + lines(c["labels"], c["series"], f'{s["unit"]}: {c["title"]}',
                                  c["unit"], end_values=c.get("end_values", True))
                          + "</div>")
        out.append(f'<div class="panel"><h2>{_e(s["unit"])}: {_e(s["title"])} '
                   f'<span class="tag">{_e(s["rule"])}</span></h2><p class="callout">'
                   f'{_e(s["text"])}</p><div class="multi">{"".join(charts)}</div></div>')
    return "".join(out)


def to_html(an: Analysis) -> str:
    t, pol = an.totals, an.policy
    counts = rule_counts(an)
    start, end = date.fromisoformat(t["start"]), date.fromisoformat(t["end"])
    tiles = "".join([
        _tile("Units trended", str(t["units"]),
              f"{t['ahus']} air handlers, {t['rtus']} rooftop units"),
        _tile("Trend days", str(t["days"]), f"{t['start']} to {t['end']}, 15-minute samples"),
        _tile("Samples kept", f"{t['samples']:,}",
              f"of {t['expected']:,} expected; {t['missing']:,} missing, "
              f"{t['data_issues']} rows with a data error left out"),
        _tile("Findings to review", str(t["findings"]),
              f"rule and unit pairs on {t['units_with_findings']} units", hi=True),
        _tile("Fault hours, deduplicated", num(t["fault_hours"], 2),
              "unit-hours with at least one finding; "
              f"{num(t['finding_hours'], 2)} if every finding is counted"),
        _tile("Estimated cost, deduplicated", money(t["cents"]),
              f"estimate, not a guaranteed saving; {money(t['cents_sum'])} summed by finding, "
              f"{money(t['cents_overlap'])} overlap removed", hi=True),
        _tile("Estimated electricity, deduplicated", f"{num(t['kwh'], 0)} kWh",
              f"{num(t['kwh_overlap'], 0)} kWh overlap removed"),
        _tile("Estimated gas, deduplicated", f"{num(t['therms'], 0)} therms",
              f"{num(t['therms_overlap'], 0)} therms overlap removed"),
    ])
    stories = "".join(f'<p class="callout"><b>{_e(s["unit"])}, {_e(s["rule"])}.</b> '
                      f'{_e(s["text"])}</p>' for s in an.stories) or \
        '<p class="note">No story found by the story finder.</p>'
    active = [r for r in REVIEW_RULES if counts[r]]
    matrix = _table(["Unit", *active, "Total hours"],
                    [[u["unit"], *(num(an.matrix[u["unit"]][r], 2) if an.matrix[u["unit"]][r]
                                   else "-" for r in active),
                      num(sum(an.matrix[u["unit"]].values()), 2)] for u in an.units], 1)
    unit_bars = hbar([(u["unit"], u["cents"] / 100, 0,
                       f"{money(u['cents'])}, {num(u['fault_hours'], 0)} fault h")
                      for u in an.units], "Estimated cost by unit, deduplicated", 70, 200)
    rule_bars = hbar([(f"{r} {RULES[r].title[:34]}", counts[r], 1,
                       f"{counts[r]} finding{'s' if counts[r] != 1 else ''}")
                      for r in REVIEW_RULES], "Findings by rule", 300, 90)
    # units tab
    unit_panels = []
    for u in sorted(an.units, key=lambda r: r["unit"]):
        name = u["unit"]
        by_rule = hbar([(f"{r} {RULES[r].title[:28]}", an.matrix[name][r], 1,
                         f"{num(an.matrix[name][r], 2)} h") for r in REVIEW_RULES
                        if an.matrix[name][r]], f"Fault hours by rule for {name}", 260, 90)
        unit_panels.append(
            f'<div class="panel"><h2>{_e(name)} <span class="tag">{_e(u["type"])}</span> '
            f'{_e(u["serves"])}</h2><p class="note">{u["findings"]} findings, '
            f'{num(u["fault_hours"], 2)} fault hours on {u["fault_days"]} days, '
            f'estimated {_e(money(u["cents"]))} deduplicated; {u["samples"]:,} of '
            f'{u["expected"]:,} samples kept.</p>'
            f"<h3>Fault hours by day</h3>{heatmap(name, an.heat[name], start, end)}"
            f"<h3>Fault hours by rule</h3>{by_rule}</div>")
    unit_rows = [[u["unit"], u["type"], u["serves"], f"{u['samples']:,}", u["missing"],
                  u["findings"], num(u["fault_hours"], 2), u["fault_days"], num(u["kwh"], 0),
                  num(u["therms"], 0), money(u["cents_sum"]), money(u["cents_overlap"]),
                  money(u["cents"])] for u in an.units]
    # findings tab
    q_rows, q_attrs = [], []
    for k, f in enumerate(an.findings, 1):
        q_rows.append([k, f.unit, f.rule, f.title, _cost(f), num(f.hours, 2), f.occurrences,
                       len(f.days), f.first, f.last, num(f.kwh, 0), num(f.therms, 0),
                       POINT_NAMES[f.point] if f.point else "-", f.text, "; ".join(f.causes)])
        q_attrs.append(f' data-unit="{_e(f.unit)}" data-rule="{_e(f.rule)}"')
    fu = '<span>Unit</span><button class="on" data-k="all">all</button>' + "".join(
        f'<button data-k="{_e(u)}">{_e(u)}</button>' for u in sorted({f.unit for f in an.findings}))
    fr = '<span>Rule</span><button class="on" data-k="all">all</button>' + "".join(
        f'<button data-k="{r}">{r}</button>' for r in active)
    # method tab
    defs = [
        ["Sample", "one 15-minute row of a unit's trend; times carry their UTC offset, so a "
         "daylight saving change is neither a gap nor a duplicate"],
        ["Running, settled", "fan status 1; settled once it has run "
         f"{num(pol.settle_minutes, 0)} minutes, and most rules wait for that"],
        ["Episode", "a run of marked samples lasting at least the rule's minimum duration; it "
         "bridges one missing sample and stops at any present sample that is not marked"],
        ["Occurrences", "episodes of one rule on one unit (one sensor, for sensor rules)"],
        ["Hours", "marked samples in qualifying episodes times 15 minutes"],
        ["First and last seen", "the first and last marked sample, local time with offset"],
        ["Fault hours", "unit-hours with at least one finding, each 15-minute interval "
         "counted once per unit however many rules mark it"],
        ["Scheduled hours", "schedule.csv on the local clock, plus an early start of "
         f"{num(pol.warmup_minutes, 0)} minutes and a run-on of "
         f"{num(pol.cooldown_minutes, 0)} minutes"],
        ["Peer median", "for HV009, the median return air of the other running units in the "
         "same peer_group at the same instant; a unit's normal offset is its mean over the "
         f"first {pol.drift_baseline_days} days with data"],
        ["Estimate", "energy and cost sized from nameplate data and trended positions; "
         "never a measured or guaranteed saving"],
        ["Deduplicated", DEDUP],
        ["Story", f"a finding first seen after the first {pol.story_quiet_days} days that "
         f"shows on at least {pol.story_min_days} days; one per unit, the one with most days"],
    ]
    th_rows = [[k, num(float(getattr(pol, k)), 1)] for k in THRESHOLD_KEYS]
    mm_rows = [[r, RULES[r].title, num(pol.min_minutes[r], 0)] for r in pol.min_minutes]
    rule_rows = [[r, RULES[r].title, ", ".join(RULES[r].applies), RULES[r].estimate,
                  counts[r]] for r in REVIEW_RULES]
    dq_rows = [[r, RULES[r].title, counts[r]] for r in DATA_RULES]
    dq_list = [[i.file, i.line, i.rule, i.text] for i in an.issues]
    dedup_rows = [["Sum of findings", num(t["kwh_sum"], 0), num(t["therms_sum"], 0),
                   money(t["cents_sum"])],
                  ["Overlap removed", num(t["kwh_overlap"], 0), num(t["therms_overlap"], 0),
                   money(t["cents_overlap"])],
                  ["Headline, deduplicated", num(t["kwh"], 0), num(t["therms"], 0),
                   money(t["cents"])]]
    related = "".join(f'<li><a href="{_e(u)}">{_e(n)}</a>: {_e(d)}</li>' for n, u, d in RELATED)
    nav = "".join(f'<a href="?tab={k}" data-tab="{k}">{v}</a>' for k, v in TABS)
    head = ('<header><div><h1>hvac-fdd report</h1><div class="sub">'
            f'{_e(COMPANY)}, {_e(t["start"])} to {_e(t["end"])}, {_e(pol.name)}, hvac-fdd '
            f'{__version__}</div></div><nav>{nav}<button id="theme" type="button">Theme'
            "</button></nav></header>")
    est_rules = ", ".join(ESTIMATED)
    sections = f"""
<section id="overview"><div class="panel"><h2>Overview</h2><p class="note">A review queue for a
facilities technician. Each finding is a pattern in the trends with likely causes to check, not
a verdict on the equipment or anyone who runs it. Counts of units, samples, findings and hours
are different things and are never added together; dollars are estimates for {est_rules}
only.</p><div class="tiles">{tiles}</div></div>
<div class="panel"><h2>Stories found</h2>{stories}</div>
<div class="panel"><h2>Findings by unit and rule</h2><p class="note">Hours in qualifying
episodes; a dash means the rule did not fire. One interval can sit under two rules, so a row's
total can be more than the unit's fault hours.</p>{matrix}</div>
<div class="panel"><h2>Estimated cost by unit</h2><p class="note">Deduplicated within each unit,
with fault hours printed beside each bar.</p>{unit_bars}</div>
<div class="panel"><h2>Findings by rule</h2>{rule_bars}</div></section>
<section id="units" hidden><div class="panel"><h2>Every unit</h2>
{_table(["Unit", "Type", "Serves", "Samples", "Missing", "Findings", "Fault hours",
         "Fault days", "Est. kWh", "Est. therms", "Sum of findings", "Overlap", "Est. cost"],
        unit_rows, 3)}{_legend_heat()}</div>{"".join(unit_panels)}</section>
<section id="findings" hidden><div class="panel"><h2>Review queue</h2><p class="note">Sorted by
estimated cost, then hours. Costs are per finding before overlap is removed; findings without
an energy estimate (sensor and data rules) say so. Showing <span id="shown">{len(q_rows)}
</span> of {len(q_rows)}.</p><div class="filters" id="funit">{fu}</div>
<div class="filters" id="frule">{fr}</div>
{_table(["#", "Unit", "Rule", "Title", "Est. cost", "Hours", "Episodes", "Days",
         "First seen", "Last seen", "Est. kWh", "Est. therms", "Point", "What was seen",
         "Likely causes to check"], q_rows, 4, q_attrs, "queue",
        ["n", "t", "", "w", "n", "n", "n", "n", "t", "t", "n", "n", "", "w", "w"])}</div>
</section>
<section id="trends" hidden><div class="panel"><h2>Stories in context</h2><p class="note">Each
story's points around its start, hourly means while the fan runs (outdoor air always). Lines
differ by dash pattern and name, not only colour.</p></div>{_story_panels(an)}</section>
<section id="method" hidden><div class="panel"><h2>Definitions</h2>
{_table(["Term", "Meaning"], defs, 2)}</div>
<div class="panel"><h2>Rules</h2><p class="note">Modeled on NIST APAR (Air handler Performance
Assessment Rules). This is not APAR, the thresholds are not taken from it, and nothing here
claims compliance with it.</p>
{_table(["Rule", "Title", "Units", "Energy estimate", "Findings"], rule_rows, 4)}</div>
<div class="panel"><h2>Thresholds and persistence</h2><p class="note">Local policy examples
from policy.toml, not standards.</p>{_table(["Threshold", "Value"], th_rows, 1)}
{_table(["Rule", "Title", "Minimum episode, minutes"], mm_rows, 2)}</div>
<div class="panel"><h2>Estimates and double counting</h2><p class="note">{_e(DEDUP)}</p>
{_table(["Total", "kWh", "Therms", "Cost"], dedup_rows, 1)}
<ul>{"".join(f"<li>{_e(a)}</li>" for a in ASSUMPTIONS)}</ul></div>
<div class="panel"><h2>Limits</h2><ul>{"".join(f"<li>{_e(a)}</li>" for a in LIMITS)}</ul></div>
<div class="panel"><h2>Data quality</h2><p class="note">A row with one of these errors is left
out of every rule.</p>{_table(["Rule", "Title", "Rows"], dq_rows, 2)}
{_table(["File", "Line", "Rule", "Text"], dq_list, 4)}</div>
<div class="panel"><h2>Related</h2><ul>{related}</ul></div></section>"""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>hvac-fdd report</title><style>{CSS}</style></head><body>"
            f'<div class="wrap">{head}{sections}<footer>{_e(NOTE)}</footer></div>'
            f"<script>{JS}</script></body></html>\n")
