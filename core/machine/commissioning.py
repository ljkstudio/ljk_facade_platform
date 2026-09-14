# -*- coding: utf-8 -*-
"""커미셔닝 — 베드가 생긴 날 그날 해야 하는 일 둘.

⑴ **배선이 스펙과 같은가.** `origin_corner`·`axis_order` 는 지금 선언만 돼
   있다. 틀리면 **거울상 패널**이 나오는데 모든 축이 정상 범위에서 움직이고
   장비는 멀쩡히 돈다 — 성형품을 재기 전에는 모른다. 확인은 두 번이면 끝난다:
   축 0 만 올려 **어느 모서리 핀이 올라오는지** 보고, 축 1 로 x 방향인지
   y 방향인지 가른다.

⑵ **축별 영점 오차.** `fixed_rise` 는 설계값이고 36기를 조립하면 축마다
   조금씩 어긋난다. 그 차이를 안 재면 job 이 `release` 가 안 된다.

**둘 다 지금 만들어 두고 측정값만 나중에 꽂는다.** 베드가 없어도 절차·서식·
검증은 오늘 끝낼 수 있다 — 그날 사람이 할 일은 숫자를 적는 것뿐이어야 한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from core.machine.addressing import cell_of
from core.machine.calibration import Calibration
from core.machine.job import build_job
from core.machine.poses import home_pose
from core.machine.spec import BedSpec

#: 이보다 큰 영점 오차는 경고한다 (mm). 조립 오차의 상식적인 상한.
DEFAULT_MAX_OFFSET_MM = 10.0

SHEET_COLUMNS = ("axis", "ix", "iy", "expected_pin_top_mm", "measured_pin_top_mm")


class CommissioningError(ValueError):
    """절차를 만들 수 없거나 측정지가 말이 안 될 때."""


# ── ⑴ 배선 확인 ────────────────────────────────────────────


@dataclass(frozen=True)
class ProbeStep:
    """한 번의 확인 동작."""

    axis: int
    expect_cell: Tuple[int, int]
    instruction: str
    job: object


def probe_plan(bed, lift_mm=100.0):
    # type: (BedSpec, float) -> List[ProbeStep]
    """배선을 두 번에 가른다.

    축 0 은 **어느 모서리인가**를, 축 1 은 **어느 방향으로 세는가**를 가른다.
    화면에 나온 셀과 실제로 올라온 핀이 다르면 `origin_corner` 또는
    `axis_order` 가 틀린 것이다.
    """
    lo = bed.actuator.fixed_rise_mm
    if not (0.0 < lift_mm <= bed.actuator.stroke_max_mm):
        raise CommissioningError(
            "확인용 상승량 %.1f mm 가 스트로크 범위 밖이다 (0 .. %.1f)"
            % (lift_mm, bed.actuator.stroke_max_mm)
        )

    steps = []
    n = bed.nx * bed.ny
    for axis, why in ((0, "축 0 이 어느 모서리인지"), (1, "축 번호가 어느 방향으로 느는지")):
        if axis >= n:
            break
        ix, iy = cell_of(axis, bed.nx, bed.ny, bed.axis_order, bed.origin_corner)
        heights = home_pose(bed)
        heights[iy * bed.nx + ix] = lo + lift_mm
        job = build_job(
            heights,
            bed,
            panel_name="probe_axis%d" % axis,
            from_pose=home_pose(bed),
        )
        steps.append(
            ProbeStep(
                axis=axis,
                expect_cell=(ix, iy),
                instruction=(
                    "%s 를 본다. 축 %d 만 %.0f mm 올린다 — 격자 (%d, %d) 의 핀이 "
                    "올라와야 한다. 다른 핀이 올라오면 스펙의 origin_corner(%s)·"
                    "axis_order(%s) 가 배선과 다르다."
                    % (why, axis, lift_mm, ix, iy, bed.origin_corner, bed.axis_order)
                ),
                job=job,
            )
        )
    return steps


# ── ⑵ 영점 측정 ───────────────────────────────────────────


def zero_sheet(bed):
    # type: (BedSpec) -> str
    """전 축을 수축(스트로크 0)으로 보낸 상태에서 핀 상단을 재는 측정지.

    `measured_pin_top_mm` 열은 **비워 둔다.** 사람이 채운 뒤
    `calibration_from_sheet()` 로 되돌린다.
    """
    lines = [",".join(SHEET_COLUMNS)]
    n = bed.nx * bed.ny
    for axis in range(n):
        ix, iy = cell_of(axis, bed.nx, bed.ny, bed.axis_order, bed.origin_corner)
        lines.append(
            "%d,%d,%d,%.4f," % (axis, ix, iy, bed.actuator.fixed_rise_mm)
        )
    return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class SheetResult:
    """측정지를 되받은 결과."""

    calibration: Calibration
    warnings: List[str] = field(default_factory=list)
    outliers: List[int] = field(default_factory=list)


def calibration_from_sheet(
    bed, csv_text, measured_at, method="", max_offset_mm=DEFAULT_MAX_OFFSET_MM
):
    # type: (BedSpec, str, str, str, float) -> SheetResult
    """채워진 측정지를 보정표로.

    `zero_offset = measured - expected`. 빈 칸이나 빠진 축은 **추측하지 않고
    거부한다** — 0 으로 채우면 그 축만 조용히 보정이 안 된다.
    """
    if not measured_at:
        raise CommissioningError("measured_at 이 비었다 — 언제 쟀는지가 보정표의 절반이다")

    lines = (csv_text or "").strip().splitlines()
    if not lines:
        raise CommissioningError("측정지가 비었다")
    if tuple(lines[0].split(",")[: len(SHEET_COLUMNS)]) != SHEET_COLUMNS:
        raise CommissioningError("측정지 머리글이 다르다: %s" % lines[0])

    n = bed.nx * bed.ny
    offsets = {}  # type: Dict[int, float]
    stroke_max = bed.actuator.stroke_max_mm
    for line in lines[1:]:
        cells = line.split(",")
        if len(cells) < len(SHEET_COLUMNS):
            raise CommissioningError("열이 모자란 행: %r" % line)
        try:
            axis = int(cells[0])
            expected = float(cells[3])
        except ValueError:
            raise CommissioningError("숫자가 아닌 칸이 있다: %r" % line)
        if not (0 <= axis < n):
            raise CommissioningError("축 번호가 격자 밖이다: %d" % axis)
        raw = cells[4].strip()
        if not raw:
            raise CommissioningError(
                "축 %d 의 measured_pin_top_mm 이 비었다 — 0 으로 채우지 않는다" % axis
            )
        try:
            measured = float(raw)
        except ValueError:
            raise CommissioningError("축 %d 의 측정값이 숫자가 아니다: %r" % (axis, raw))
        offset = measured - expected
        if abs(offset) >= stroke_max:
            raise CommissioningError(
                "축 %d 의 영점 오차 %.1f mm 가 스트로크(%.0f)보다 크다 — 측정이 아니라 오기다"
                % (axis, offset, stroke_max)
            )
        offsets[axis] = offset

    missing = sorted(set(range(n)) - set(offsets))
    if missing:
        raise CommissioningError(
            "측정지에 없는 축 %d개: %s" % (len(missing), ", ".join(str(a) for a in missing))
        )

    outliers = sorted(a for a, v in offsets.items() if abs(v) > max_offset_mm)
    warnings = []
    if outliers:
        warnings.append(
            "영점 오차가 %.1f mm 를 넘는 축 %d개: %s — 오기이거나 **배선이 스펙과 다른 것**이다. "
            "probe_plan() 으로 먼저 확인할 것"
            % (max_offset_mm, len(outliers), ", ".join(str(a) for a in outliers))
        )

    return SheetResult(
        calibration=Calibration(
            bed_name=bed.name,
            zero_offset_mm=offsets,
            measured_at=measured_at,
            method=method,
        ),
        warnings=warnings,
        outliers=outliers,
    )
