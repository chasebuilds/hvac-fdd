"""Plain data: units, trend samples, schedule rows, rates, data-quality issues, findings."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

STEP = 15  # minutes between trend samples
EPOCH = datetime(1970, 1, 1)

UNIT_COLUMNS = ("unit", "type", "serves", "airflow_cfm", "fan_kw", "cooling_tons",
                "cooling_kw_per_ton", "heating_mbh", "heating_efficiency", "min_oa_pct",
                "peer_group")
SCHEDULE_COLUMNS = ("unit", "effective_from", "days", "start", "end")
RATE_COLUMNS = ("effective_from", "electric_per_kwh", "gas_per_therm")
AHU_COLUMNS = ("timestamp", "oat", "rat", "mat", "sat", "sat_sp", "htg_valve", "clg_valve",
               "oa_damper", "fan_status", "fan_speed")
RTU_COLUMNS = ("timestamp", "oat", "rat", "sat", "fan_status", "comp_stage", "comp_starts",
               "heat_stage")
TREND_COLUMNS = {"AHU": AHU_COLUMNS, "RTU": RTU_COLUMNS}

TEMPS = ("oat", "rat", "mat", "sat", "sat_sp")
PERCENTS = ("htg_valve", "clg_valve", "oa_damper", "fan_speed")
POINT_NAMES = {
    "oat": "outdoor air temp", "rat": "return air temp", "mat": "mixed air temp",
    "sat": "supply air temp", "sat_sp": "supply air temp setpoint",
    "htg_valve": "heating valve", "clg_valve": "cooling valve",
    "oa_damper": "outdoor air damper", "fan_status": "fan status", "fan_speed": "fan speed",
    "comp_stage": "compressor stage", "comp_starts": "compressor starts",
    "heat_stage": "heating stage",
}
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass(frozen=True)
class Unit:
    name: str
    type: str  # AHU or RTU
    serves: str
    airflow_cfm: float
    fan_kw: float
    cooling_tons: float
    cooling_kw_per_ton: float
    heating_mbh: float
    heating_efficiency: float
    min_oa_pct: float
    peer_group: str


@dataclass
class Sample:
    t: int  # minutes since 1970-01-01 UTC
    offset: int  # minutes from UTC of the local wall clock
    v: dict[str, float | None]
    line: int

    @property
    def local(self) -> datetime:
        return EPOCH + timedelta(minutes=self.t + self.offset)

    @property
    def day(self) -> date:
        return self.local.date()


@dataclass(frozen=True)
class ScheduleRow:
    unit: str
    effective_from: date
    days: frozenset[int]  # Monday is 0
    start: int  # minutes after local midnight
    end: int  # may be 1440
    text: str


@dataclass(frozen=True)
class Rate:
    effective_from: date
    electric_per_kwh: float
    gas_per_therm: float


@dataclass(frozen=True)
class Issue:
    file: str
    line: int
    rule: str
    field: str
    text: str
    severity: str = "error"
    unit: str = ""


@dataclass
class Inputs:
    units: dict[str, Unit]
    schedule: list[ScheduleRow]
    rates: list[Rate]
    trends: dict[str, list[Sample]]
    issues: list[Issue] = field(default_factory=list)
    rows_read: dict[str, int] = field(default_factory=dict)


def local_of(t: int, offset: int) -> datetime:
    return EPOCH + timedelta(minutes=t + offset)


def stamp(t: int, offset: int) -> str:
    """Local wall clock with its UTC offset, as in the trend files."""
    sign = "-" if offset < 0 else "+"
    o = abs(offset)
    return local_of(t, offset).strftime("%Y-%m-%d %H:%M") + f" {sign}{o // 60:02d}:{o % 60:02d}"
