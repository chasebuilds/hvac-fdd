# hvac-fdd

[![ci](https://github.com/chasebuilds/hvac-fdd/actions/workflows/ci.yml/badge.svg)](https://github.com/chasebuilds/hvac-fdd/actions) ![python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue) ![license MIT](https://img.shields.io/badge/license-MIT-green)

Building HVAC fault detection and diagnostics (FDD) run on the trend logs a building
automation system (BAS) already keeps: 15-minute samples of outdoor, return, mixed and supply
air temperatures, the supply air temperature setpoint, heating and cooling valve positions, the
outdoor air damper and fan status and speed for each air handler (AHU), compressor and heating
stages for each rooftop unit (RTU), plus the occupancy schedule and the utility rates. Ten
review rules `HV001` to `HV010`, modeled on NIST APAR (Air handler Performance Assessment
Rules), look for simultaneous heating and cooling, economizer faults both ways, mixed air
temperature outside its bounds, supply air temperature off setpoint, fans running outside
scheduled hours, short cycling, sensor flatline, sensor drift against peer units and data
gaps. Every rule has a persistence threshold so a single odd reading never alarms. Each finding
reports occurrences, hours, first and last seen, an estimated waste in kWh and therms, its cost
at the rates file, and likely causes to check. Three data-quality rules `DQ001` to `DQ003` list
export rows that cannot be read. Output is text, JSON, CSV and a single-file HTML report with
inline SVG charts, tabs, and light and dark themes.

**Who it's for:** a facilities technician or building engineer with a stack of BAS trends and
no time to scroll them, who wants a review queue: which unit to walk to first, what the trend
shows, and what to check when they get there.

**All data in this repository is synthetic.** The demo comes from a seeded generator in the
repo and describes Synthetic Office Park (fictional): four air handlers serving four office
floors and two rooftop units serving a lobby and training rooms, in a made-up climate. There
are no real buildings, vendors, staff or people anywhere in the files. Do not put a real
building's trends into the demo folders, an issue or a pull request.

**This is a review queue, not a verdict.** A finding is a pattern in the trends with likely
causes to check, not a judgment about the equipment or anyone who runs it: a damper reading
open can be a stuck actuator or a sensor, a fan running at night can be a schedule that never
reached the BAS or an override someone needed. The rules are modeled on NIST APAR; this is not
APAR, the thresholds are not taken from it and nothing here claims compliance with it. Energy
and cost figures are estimates with the simple assumptions listed below, not guaranteed
savings. Every threshold in `policy.toml` is a local example, not a standard.

![Overview of the hvac-fdd report, light theme](docs/overview-light.png)

![Trends tab with the stories in context, dark theme](docs/trends-dark.png)

[Live example report](https://chasebuilds.github.io/hvac-fdd/example-report.html) (the committed demo, rendered from synthetic data).

## What it answers

Numbers below are from the committed synthetic demo (`examples/demo`, 140 days from 2026-02-09
to 2026-06-28, 4 air handlers and 2 rooftop units, with the daylight saving change on
2026-03-08 inside the window).

- How clean are the trends? 80,240 rows read; 80,234 samples kept of 80,616 expected, so 382 are missing. 6 rows have a data-quality error and leave the analysis: two unreadable timestamps, two sensor error codes (`999.9`) and two duplicate rows from an export window read twice. Most missing samples are single dropped readings that no rule reports; two real outages are reported as data gaps.
- What should be reviewed first? 13 findings on 6 units, sorted by estimated cost. The top three: AHU-4 running outside scheduled hours ($660.30), AHU-2 outdoor air damper open when it should be at minimum ($127.99) and AHU-2 economizer not open when it should be ($114.40).
- How much does it cost? Estimated $956.11, 6,593 kWh and 81 therms, deduplicated. Adding the findings one by one gives $974.11; $18.00 of that is the same 15-minute intervals on AHU-1 counted under two rules (12.50 unit-hours of overlap), so the headline leaves it out and shows it on its own. These are estimates, not guaranteed savings.
- How many hours are in fault? 1,661.75 unit-hours with at least one finding (1,703.75 if each finding's hours were added, which would count shared intervals twice).
- What changed, and when? The story finder picks, for each unit, the finding that starts after the first two weeks and keeps coming back. It finds four, from the trends alone:
  - AHU-4 runs outside scheduled hours from 2026-04-13, on 55 of the 60 days the fan ran after that (92%). `schedule.csv` changes the hours for AHU-4 from Mon-Fri 00:00-24:00 to Mon-Fri 06:00-18:00 on that same day, so the first thing to check is whether the change ever reached the BAS.
  - AHU-2 has its outdoor air damper open when it should be at minimum from 2026-03-17, on 45 of the 74 days the fan ran after that (61%), and its economizer not open when it should be from the same week. In cold hours the damper averaged 38% before and 51% after, and the heating valve 0% and 9%: a damper stuck partly open that costs heat in cold weather. On the days it frees up, nothing fires.
  - RTU-2 short cycles from 2026-06-04, on 14 of the 17 days the fan ran after that (82%), up to 11 compressor starts in a rolling hour, on hot afternoons.
  - AHU-3 return air drifts against the median of its three peers: its offset moved from -1.2 F over the first 14 days with data to 2.0 F over the last 7. It is flagged from 2026-04-22, on 34 of the 48 days the fan ran after that (71%).
- Anything smaller? AHU-1 shows four mornings of heating and cooling at once (with supply air below setpoint at the same time, which is the overlap above), a mixed air sensor held at one value for two days, and a six and a half hour gap in its trend; RTU-1 has a 27-hour gap.

Planted in the demo (in `src/hvac_fdd/demo.py`, as behaviour, not answers): the AHU-2 damper sticks between 48% and 64% from 2026-03-16 on four days in five; the AHU-4 schedule change in the file never reaches its controller and someone switches it off on about one night in seven; RTU-2 short cycles on hot afternoons from 2026-06-01, but not on every hot day; the AHU-3 return air sensor drifts 0.03 F a day from 2026-03-02 and reads less steadily as it goes. Noise that must not fire is planted too: sensor bias and noise on every point, weather fronts and a daily swing that changes from day to day, optimal start up to 105 minutes early, a 0 or 15 minute run-on after hours, night low limit cycles on cold nights, a supply air setpoint reset, 0.3% of samples dropped one at a time, and the daylight saving change.

- Stdlib only at runtime (Python 3.11+). No dependencies.
- 1166 tests (the suite collects 1166 when this was written), ruff clean.
- Everything is deterministic: the generator is seeded with `random.Random(int)`, times are read with their UTC offsets, money is whole cents rounded half up once per finding, and every rule is plain code.
- Related: [utility-audit](https://chasebuilds.github.io/utility-audit/example-report.html), a utility bill audit with weather-normalized usage, built the same way.

## Quickstart

```text
pip install -e ".[dev]"
hvac-fdd demo examples/demo
hvac-fdd check examples/demo
hvac-fdd check examples/demo --rule HV003 --unit AHU-2
hvac-fdd report examples/demo
hvac-fdd report examples/demo --format html -o report.html
hvac-fdd report examples/demo --format json
hvac-fdd report examples/demo --format csv
hvac-fdd policy -o my-policy.toml
hvac-fdd report my-building --policy my-policy.toml
hvac-fdd rules
```

`python -m hvac_fdd` works the same without installing the script. `check` writes every finding
as CSV and exits 1 when any data-quality error exists; review findings alone exit 0. The HTML
report opens a tab from the query string, such as `report.html?tab=trends&theme=dark`.

## Input

A folder with three reference files and one trend file per unit. Reference files must be
right: any error stops the run with its line number. A trend row with an error is left out and
listed under `DQ001` to `DQ003`; a blank value means the point did not report and is skipped.

`units.csv`: `unit, type, serves, airflow_cfm, fan_kw, cooling_tons, cooling_kw_per_ton,
heating_mbh, heating_efficiency, min_oa_pct, peer_group`. Type is AHU or RTU. Units with the
same `peer_group` (three or more) are compared for sensor drift.

`schedule.csv`: `unit, effective_from, days, start, end`, the intended occupied hours on the
local clock, such as `Mon-Fri, 06:00, 18:00` (end may be `24:00`). The rows with the latest
`effective_from` on or before a date apply on that date, so a schedule change is a new set of
rows.

`rates.csv`: `effective_from, electric_per_kwh, gas_per_therm`.

`trends/<unit>.csv` for an air handler: `timestamp, oat, rat, mat, sat, sat_sp, htg_valve,
clg_valve, oa_damper, fan_status, fan_speed`; for a rooftop unit: `timestamp, oat, rat, sat,
fan_status, comp_stage, comp_starts, heat_stage`. Timestamps are ISO 8601 with the UTC offset
(`2026-03-08T03:00-04:00`) on a 15-minute step, so the daylight saving change is neither a gap
nor a duplicate. Temperatures are F, positions are percent, `comp_starts` is the number of
compressor starts in the interval.

## Definitions

| Term | Meaning |
| --- | --- |
| sample | one 15-minute row of a unit's trend |
| running | fan status 1; settled once it has run `settle_minutes` (30), and most rules skip samples before that |
| episode | a run of marked samples lasting at least the rule's minimum duration in `[min_minutes]`; it bridges one missing sample and stops at any present sample that is not marked. Durations are UTC minutes |
| occurrences | episodes of one rule on one unit (one sensor, for the sensor rules) |
| hours | marked samples in qualifying episodes times 15 minutes |
| first and last seen | the first and last marked sample, local time with its offset |
| scheduled hours | `schedule.csv` on the local clock, plus an early start of `warmup_minutes` (120) and a run-on of `cooldown_minutes` (30) |
| fault hours | unit-hours with at least one finding; one interval counts once per unit however many rules mark it |
| peer median | for `HV009`, the median return air of the other running units in the same peer group at the same instant; a unit's normal offset is its mean over the first `drift_baseline_days` (14) days with data |
| estimate | energy and cost sized from units.csv and the trended positions with the assumptions below; never a measured or guaranteed saving |
| deduplicated | for each unit and 15-minute interval, the largest electricity estimate and the largest gas estimate among the findings active then, instead of their sum; the overlap removed is reported on its own |
| story | a finding first seen after the first `quiet_days` (14) days that shows on at least `min_days` (5) days; one per unit, the one with the most days |

Estimate assumptions, stated once and printed in every report:

- Sensible heat only: 1.08 Btu/h per cfm per degree F (standard air), no humidity or latent load.
- Airflow is the design cfm times fan speed (100% when a unit has no speed point); fan power is the nameplate kW times the cube of speed.
- Coil output is proportional to valve position (or stage over two stages) of the heating capacity in MBH and the cooling capacity in tons.
- Gas is heat over the heating efficiency at 100,000 Btu a therm; cooling electricity is tons times the kW per ton in `units.csv`.
- In a flagged 15-minute interval, each compressor start beyond a quarter of the hourly limit costs `start_loss_kwh` (0.25 kWh).
- Cost uses the `rates.csv` row in effect on each interval's local date; no demand charges.

## Rules

| Rule | Severity | What it flags |
| --- | --- | --- |
| HV001 | review | Simultaneous heating and cooling: both valves above `valve_open_pct` (5%), or a heating and a compressor stage on, for 60 minutes |
| HV002 | review | Economizer should be open but is not: cooling valve above 10% with outdoor air below `econ_high_limit_f` (65 F) and 2 F cooler than return, damper under `econ_open_pct` (80%) |
| HV003 | review | Economizer open when it should be at minimum: damper more than `excess_damper_pct` (15) points above the unit's minimum while heating, or while cooling with outdoor air warmer than return or above 65 F |
| HV004 | review | Mixed air temperature more than `mat_tolerance_f` (2.5 F) outside the range between outdoor and return air, when they differ by `mat_min_spread_f` (6 F) |
| HV005 | review | Supply air temperature more than `sat_tolerance_f` (3 F) from its setpoint for 120 minutes |
| HV006 | review | Fan running outside scheduled hours for 60 minutes |
| HV007 | review | Compressor short cycling: more than `max_starts_per_hour` (4) starts in a rolling hour for 90 minutes |
| HV008 | review | Sensor flatline: a temperature reading unchanged for 6 hours |
| HV009 | review | Sensor drift against peer units: the 7-day mean offset from the peer median moves more than `drift_limit_f` (2.0 F) from the unit's normal offset for `drift_min_days` (5) days with data |
| HV010 | review | Trend data gap of `gap_minutes` (60) or more |
| DQ001 | error | Unreadable timestamp: not ISO 8601 with a UTC offset, or not on a 15-minute step |
| DQ002 | error | Unreadable value: not a number, a status other than 0 or 1, a percent outside 0 to 100, or a temperature outside -40 to 150 F |
| DQ003 | error | Duplicate timestamp: the same instant twice (the later row is left out) |

## Limits

Estimates are sized for review, not measured. Rules read only trended points, so a sensor that
reads wrong can raise or hide a finding; the sensor findings are worth clearing first. The
schedule file is taken as the intended hours, so a holiday that is not in it shows up as
after-hours running. Drift is relative to peers: when all the peers move together it cannot be
seen, and it says which unit moved against the others, not which reading is right. Gaps are
reported, never filled.

## Scope

This is an analytics sketch built from general knowledge of how air handlers and rooftop units
are sequenced and how rule-based FDD such as APAR is described in public literature. It is not
a BAS, not a commissioning report, not engineering advice and not a judgment about any person.
It reads a folder of trends and points at patterns; people with the context decide what they
mean.

## Development

```text
python -m venv .venv
.venv/bin/pip install -e ".[dev]"     # on Windows: .venv\Scripts\pip
ruff check .
python -m pytest
```

The tests also run without installing: `pyproject.toml` puts `src` on the path, and the tests
that start `python -m hvac_fdd` set `PYTHONPATH` for the child. The demo is regenerated byte for
byte by `hvac-fdd demo examples/demo`; a test compares it with the committed files, and
`docs/example-report.html` is the same file as `examples/demo/out/report.html`.
