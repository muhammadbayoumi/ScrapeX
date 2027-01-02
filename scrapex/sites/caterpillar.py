"""Host-free parser for Caterpillar machine specification text lines (#2275).

The site may be read only under a recorded consent (`CONSENT_HOSTS` in
`scrapex/config.py`), and every model and figure in the tests is invented.

This module makes no request, reads no file, and touches no database or window.
It turns the cleaned text lines of a machine specification table into checked
`SpecLine` records, failing loud when the layout does not match the expected
section / label / US-value / metric-value sequence.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

_NUMBER = r"-?[0-9]+(?:,[0-9]+)*(?:\.[0-9]+)?"
_MEASURE_RE = re.compile(rf"{_NUMBER}(?: ?- ?{_NUMBER})? \S+")


@dataclass(frozen=True)
class SpecLine:
    section: str
    label: str
    us: str
    metric: str


def _clean(line: str) -> str:
    return " ".join(line.split())


def _is_measure(text: str) -> bool:
    return _MEASURE_RE.fullmatch(text) is not None


def _is_value_pair(us: str, metric: str) -> bool:
    return us == metric or (_is_measure(us) and _is_measure(metric))


def _layout_error(pos: int, text: str) -> ValueError:
    return ValueError(f"line {pos} ({text!r}): the page layout has changed")


def spec_lines(lines: Iterable[str]) -> tuple[SpecLine, ...]:
    """Parse cleaned specification lines into `(section, label, us, metric)` records."""
    cleaned = [text for raw in lines if (text := _clean(raw))]
    records: list[SpecLine] = []
    section: str | None = None
    i = 0
    total = len(cleaned)

    while i < total:
        if i + 2 < total and _is_value_pair(cleaned[i + 1], cleaned[i + 2]):
            if section is None:
                raise _layout_error(i + 1, cleaned[i])
            records.append(SpecLine(
                section=section,
                label=cleaned[i],
                us=cleaned[i + 1],
                metric=cleaned[i + 2],
            ))
            i += 3
        elif i + 3 < total and _is_value_pair(cleaned[i + 2], cleaned[i + 3]):
            section = cleaned[i]
            i += 1
        else:
            raise _layout_error(i + 1, cleaned[i])

    return tuple(records)
