# -*- coding: utf-8 -*-
"""축별 영점 보정표.

`fixed_rise_mm` 은 설계값이고, 36기를 조립하면 축마다 그 값에서 조금씩
어긋난다. 그 차이가 `zero_offset_mm` 이다 — **그 축의 핀 상단이 스트로크 0
에서 설계값보다 얼마나 높이 있는가**(양수면 높다).

    stroke = pin_height - fixed_rise - zero_offset

보정표가 없으면 전부 0 으로 두고 job 은 나온다. 다만 **보정을 안 한 job 은
`release` 가 아니다** — 돌아가지만 정밀도를 주장할 수 없다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Dict


class CalibrationError(ValueError):
    """보정표가 말이 안 될 때."""


@dataclass(frozen=True)
class Calibration:
    """한 베드의 축별 영점 오차."""

    bed_name: str
    #: 축 번호 → 영점 오차 (mm). 없는 축은 0.0.
    zero_offset_mm: Dict[int, float] = field(default_factory=dict)
    #: 언제 쟀는가. 비어 있으면 '아직 안 쟀다'는 뜻이다.
    measured_at: str = ""
    method: str = ""

    def offset(self, axis):
        # type: (int) -> float
        return float(self.zero_offset_mm.get(axis, 0.0))

    def is_measured(self):
        # type: () -> bool
        return bool(self.measured_at)

    def as_dict(self):
        return {
            "bed_name": self.bed_name,
            "measured_at": self.measured_at,
            "method": self.method,
            "zero_offset_mm": {
                str(k): float(v) for k, v in sorted(self.zero_offset_mm.items())
            },
        }

    def fingerprint(self):
        # type: () -> str
        blob = json.dumps(self.as_dict(), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def identity_calibration(bed_name):
    # type: (str) -> Calibration
    """보정 안 한 상태. 전 축 0 mm."""
    return Calibration(bed_name=bed_name, zero_offset_mm={})


def calibration_from_dict(doc):
    # type: (Dict) -> Calibration
    if not isinstance(doc, dict):
        raise CalibrationError("보정표는 객체여야 한다")
    raw = doc.get("zero_offset_mm", {}) or {}
    if not isinstance(raw, dict):
        raise CalibrationError("zero_offset_mm 는 객체여야 한다")
    offsets = {}
    for key, value in raw.items():
        try:
            axis = int(key)
        except (TypeError, ValueError):
            raise CalibrationError("축 번호가 정수가 아니다: %r" % (key,))
        try:
            mm = float(value)
        except (TypeError, ValueError):
            raise CalibrationError("보정값이 숫자가 아니다: axis %d → %r" % (axis, value))
        if mm != mm or mm in (float("inf"), float("-inf")):
            raise CalibrationError("보정값이 유한하지 않다: axis %d" % (axis,))
        if axis < 0:
            raise CalibrationError("축 번호가 음수다: %r" % (axis,))
        offsets[axis] = mm
    return Calibration(
        bed_name=str(doc.get("bed_name", "")),
        zero_offset_mm=offsets,
        measured_at=str(doc.get("measured_at", "")),
        method=str(doc.get("method", "")),
    )


def load_calibration(path):
    # type: (str) -> Calibration
    with open(path, encoding="utf-8") as f:
        try:
            doc = json.load(f)
        except ValueError as exc:
            raise CalibrationError("%s 를 읽을 수 없다: %s" % (path, exc))
    return calibration_from_dict(doc)


def save_calibration(cal, path):
    # type: (Calibration, str) -> None
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cal.as_dict(), f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
