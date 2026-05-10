from __future__ import annotations

import re
from dataclasses import dataclass


_UNIT_TO_PS = {
    "fs": 0.001,
    "ps": 1.0,
    "ns": 1_000.0,
    "us": 1_000_000.0,
    "ms": 1_000_000_000.0,
    "s": 1_000_000_000_000.0,
}


@dataclass(frozen=True)
class TimeValue:
    ps: int

    @classmethod
    def parse(cls, value: str | int | float | None, default_unit: str = "ns") -> "TimeValue":
        if value is None:
            return cls(0)
        if isinstance(value, (int, float)):
            return cls(int(round(float(value) * _UNIT_TO_PS[default_unit])))
        text = str(value).strip()
        if not text:
            return cls(0)
        match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)\s*([a-zA-Z]+)?", text)
        if not match:
            raise ValueError(f"Cannot parse time value: {value!r}")
        number = float(match.group(1))
        unit = (match.group(2) or default_unit).lower()
        if unit not in _UNIT_TO_PS:
            raise ValueError(f"Unsupported time unit {unit!r} in {value!r}")
        return cls(max(0, int(round(number * _UNIT_TO_PS[unit]))))

    def minus(self, other: "TimeValue") -> "TimeValue":
        return TimeValue(max(0, self.ps - other.ps))

    def plus(self, other: "TimeValue") -> "TimeValue":
        return TimeValue(self.ps + other.ps)

    def format(self, unit: str = "ns") -> str:
        scale = _UNIT_TO_PS[unit]
        value = self.ps / scale
        if value.is_integer():
            rendered = str(int(value))
        else:
            rendered = f"{value:.3f}".rstrip("0").rstrip(".")
        return f"{rendered}{unit}"


def parse_time(value: str | int | float | None, default_unit: str = "ns") -> TimeValue:
    return TimeValue.parse(value, default_unit=default_unit)

