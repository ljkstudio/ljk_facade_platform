# -*- coding: utf-8 -*-
"""핀 높이를 축 명령으로 — 기하량과 기계량의 분리.

    pin_height[i]  = fixed_rise + zero_offset[i] + stroke[i]      (기하 → 기계)
    steps[i]       = round(stroke[i] / mm_per_step)               (기계 → 명령)
    achieved[i]    = steps[i] * mm_per_step                       (명령 → 실제)

`fixed_rise` 가 틀리면 36핀이 **전부 같은 양만큼** 어긋난다. 곡률은 맞고
두께만 틀리므로 검사에서 가장 늦게 발견된다 — 그래서 이 값의 출처를
`spec.py` 가 따로 들고 다닌다.

**입력 순서와 축 순서는 다른 것이다.** 기하 파이프라인은 `grid.py:67` 의
`for j: for i:` 순서(행 우선, ix 가 빠름)로 핀 높이를 내놓고, 축 번호는
배선이 정한다. 둘을 같다고 가정하면 **거울상 패널**이 나온다.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.machine.addressing import AddressingError, axis_of, cell_of, describe
from core.machine.calibration import Calibration, identity_calibration
from core.machine.checks import CheckReport, run_checks
from core.machine.spec import BedSpec

#: 기하 파이프라인이 핀 높이를 내놓는 순서 (adaptive_mold/src/grid.py:67 실측).
DEFAULT_GRID_ORDER = "row_major"


class JobError(ValueError):
    """job 을 만들 수 없을 때. 조용히 채워 넣지 않는다."""


@dataclass(frozen=True)
class AxisCommand:
    """축 하나가 받는 명령과 그 결과."""

    axis: int
    ix: int
    iy: int
    #: 기하가 요구한 높이 (base_plane 격자점 기준, mm).
    pin_height_mm: float
    zero_offset_mm: float
    #: 클램프 전 스트로크. 범위 검사는 이것으로 한다.
    requested_stroke_mm: float
    #: 실제로 내보내는 스트로크 (클램프 후).
    stroke_mm: float
    clamped: bool
    steps: int
    #: 스텝으로 표현 가능한 스트로크.
    achieved_stroke_mm: float
    #: 그 스텝에서 핀 상단이 실제로 서는 높이.
    achieved_pin_height_mm: float
    #: achieved - 요구. 부호가 있다 (양수면 목표보다 높다).
    error_mm: float

    def as_row(self):
        # type: () -> Dict[str, Any]
        return {
            "axis": self.axis,
            "ix": self.ix,
            "iy": self.iy,
            "pin_height_mm": round(self.pin_height_mm, 4),
            "zero_offset_mm": round(self.zero_offset_mm, 4),
            "requested_stroke_mm": round(self.requested_stroke_mm, 4),
            "stroke_mm": round(self.stroke_mm, 4),
            "clamped": self.clamped,
            "steps": self.steps,
            "achieved_stroke_mm": round(self.achieved_stroke_mm, 4),
            "achieved_pin_height_mm": round(self.achieved_pin_height_mm, 4),
            "error_mm": round(self.error_mm, 4),
        }


@dataclass(frozen=True)
class MoldJob:
    """한 패널 한 벌의 축 명령."""

    bed: BedSpec
    calibration: Calibration
    commands: List[AxisCommand]
    checks: CheckReport
    warnings: List[str] = field(default_factory=list)
    panel_name: str = ""
    grid_order: str = DEFAULT_GRID_ORDER
    created_at: str = ""
    job_hash: str = ""
    #: 공정 순서에서 몇 번째 벌인가. 단독 job 은 0.
    pass_index: int = 0
    #: 이 벌이 출발하는 자세 (핀 높이 mm). 없으면 수축에서 출발한 것으로 본다.
    from_pose_mm: Optional[List[float]] = None
    #: 입력 핀 높이 (mm), `grid_order` 순서, **반올림 전** 원래 정밀도.
    #: 명령 행은 4자리로 줄여 쓰므로 그 값으로는 `job_hash` 를 다시 못 만든다.
    pin_heights_mm: List[float] = field(default_factory=list)
    #: 범위를 넘는 스트로크를 잘랐는가. 해시 입력의 일부다.
    clamp: bool = False

    @property
    def release(self):
        # type: () -> bool
        """실물에 걸어도 되는가 — 스펙·보정·검사 셋이 다 서야 한다."""
        return (
            self.bed.is_release_ready()
            and self.calibration.is_measured()
            and self.checks.ok
        )

    def addressing_line(self):
        # type: () -> str
        return describe(self.bed.nx, self.bed.ny, self.bed.axis_order, self.bed.origin_corner)

    def as_dict(self):
        # type: () -> Dict[str, Any]
        return {
            "format": "amv1.moldjob/1",
            "panel_name": self.panel_name,
            "created_at": self.created_at,
            "job_hash": self.job_hash,
            "release": self.release,
            "grid_order": self.grid_order,
            "pass_index": self.pass_index,
            "addressing": self.addressing_line(),
            "clamp": self.clamp,
            "pin_heights": list(self.pin_heights_mm),
            "from_pose": None if self.from_pose_mm is None else list(self.from_pose_mm),
            "bed": self.bed.as_dict(),
            "calibration": self.calibration.as_dict(),
            "warnings": list(self.warnings),
            "checks": self.checks.summary(),
            "commands": [c.as_row() for c in self.commands],
        }


def _finite(value, where):
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise JobError("%s 가 숫자가 아니다: %r" % (where, value))
    if math.isnan(v) or math.isinf(v):
        raise JobError("%s 가 유한하지 않다: %r" % (where, value))
    return v


def build_job(
    pin_heights,
    bed,
    calibration=None,
    grid_order=DEFAULT_GRID_ORDER,
    clamp=False,
    panel_name="",
    created_at=None,
    from_pose=None,
    pass_index=0,
):
    # type: (List[float], BedSpec, Optional[Calibration], str, bool, str, Optional[str], Optional[List[float]], int) -> MoldJob
    """핀 높이 목록에서 job 을 만든다.

    Args:
        pin_heights: base_plane 격자점 기준 높이 (mm), `grid_order` 순서.
        bed: 베드 스펙.
        calibration: 축별 영점 보정. 없으면 전 축 0 으로 보되 release 는 아니다.
        grid_order: 입력 목록이 격자를 도는 순서. 축 순서와 **다른 것**이다.
        clamp: 범위를 넘는 스트로크를 한계로 자를지. 자르더라도 위반은 남는다.
        from_pose: 직전 자세의 핀 높이 (mm), `grid_order` 순서. 이동 시간을
            여기서부터 잰다. 없으면 수축 상태에서 출발한 것으로 본다.
        pass_index: 공정 순서에서 몇 번째 벌인가.
    """
    n = bed.nx * bed.ny
    heights = list(pin_heights)
    if len(heights) != n:
        raise JobError(
            "핀 높이 개수가 격자와 다르다: %d 개, 격자는 %dx%d=%d"
            % (len(heights), bed.nx, bed.ny, n)
        )

    cal = calibration if calibration is not None else identity_calibration(bed.name)
    if cal.bed_name and bed.name and cal.bed_name != bed.name:
        raise JobError(
            "보정표가 다른 베드 것이다: %r vs %r" % (cal.bed_name, bed.name)
        )
    for axis in cal.zero_offset_mm:
        if not (0 <= axis < n):
            raise JobError("보정표의 축 번호가 격자 밖이다: %r (0..%d)" % (axis, n - 1))

    step = bed.actuator.mm_per_step
    fixed = bed.actuator.fixed_rise_mm
    smax = bed.actuator.stroke_max_mm

    commands = []
    clamped_axes = []
    for index, raw in enumerate(heights):
        height = _finite(raw, "pin_heights[%d]" % index)
        try:
            ix, iy = cell_of(index, bed.nx, bed.ny, grid_order, "x0y0")
            axis = axis_of(ix, iy, bed.nx, bed.ny, bed.axis_order, bed.origin_corner)
        except AddressingError as exc:
            raise JobError(str(exc))

        offset = cal.offset(axis)
        requested = height - fixed - offset
        stroke = requested
        was_clamped = False
        if clamp:
            stroke = max(0.0, min(smax, requested))
            was_clamped = stroke != requested
            if was_clamped:
                clamped_axes.append(axis)

        steps = int(round(stroke / step))
        achieved = steps * step
        commands.append(
            AxisCommand(
                axis=axis,
                ix=ix,
                iy=iy,
                pin_height_mm=height,
                zero_offset_mm=offset,
                requested_stroke_mm=requested,
                stroke_mm=stroke,
                clamped=was_clamped,
                steps=steps,
                achieved_stroke_mm=achieved,
                achieved_pin_height_mm=fixed + offset + achieved,
                error_mm=(fixed + offset + achieved) - height,
            )
        )

    commands.sort(key=lambda c: c.axis)

    from_strokes = None
    from_list = None
    if from_pose is not None:
        from_list = [_finite(v, "from_pose[%d]" % i) for i, v in enumerate(from_pose)]
        if len(from_list) != n:
            raise JobError(
                "from_pose 개수가 격자와 다르다: %d vs %d" % (len(from_list), n)
            )
        from_strokes = {}
        for index, height in enumerate(from_list):
            ix, iy = cell_of(index, bed.nx, bed.ny, grid_order, "x0y0")
            axis = axis_of(ix, iy, bed.nx, bed.ny, bed.axis_order, bed.origin_corner)
            from_strokes[axis] = height - fixed - cal.offset(axis)

    checks = run_checks(commands, bed, from_strokes)

    warnings = []
    unverified = bed.unverified_fields()
    if unverified:
        warnings.append(
            "스펙 미검증 필드 %d개 — 실물에 걸기 전에 실측해야 한다: %s"
            % (
                len(unverified),
                ", ".join("%s(%s)" % (f, bed.source_of(f)) for f in unverified),
            )
        )
    if bed.actuator.front_joint == "fork_hinge":
        warnings.append(
            "로드 앞단이 U자 포크 힌지다 — **한 축으로만** 돈다. 캡 기울기 검사는 "
            "허용각을 등방으로 쓰므로 실제보다 관대하다. 2축 기울기가 필요하면 "
            "핀 캡 쪽에 볼조인트나 짐벌이 따로 있어야 한다"
        )
    elif bed.actuator.front_joint == "unknown":
        warnings.append("로드 앞단 관절 방식을 모른다 — 캡 기울기 검사의 뜻이 불확실하다")
    if not cal.is_measured():
        warnings.append("영점 보정을 안 했다 (measured_at 이 비어 있다) — 전 축 0 mm 로 계산했다")
    if clamped_axes:
        warnings.append(
            "스트로크 클램프 %d개 축: %s — 그 핀은 목표 높이에 못 선다"
            % (len(clamped_axes), ", ".join(str(a) for a in sorted(clamped_axes)))
        )
    if not checks.ok:
        warnings.append(
            "검사 위반: 스트로크 %d, 단차 %d, 기울기 %d"
            % (
                len(checks.stroke.violations),
                len(checks.neighbor.violations),
                len(checks.tilt.violations),
            )
        )

    payload = {
        "spec": bed.fingerprint(),
        "calibration": cal.fingerprint(),
        "grid_order": grid_order,
        "clamp": bool(clamp),
        "panel_name": panel_name,
        "pass_index": int(pass_index),
        "from_pose": None if from_list is None else ["%.6f" % v for v in from_list],
        "heights": ["%.6f" % h for h in heights],
    }
    job_hash = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:16]

    return MoldJob(
        bed=bed,
        calibration=cal,
        commands=commands,
        checks=checks,
        warnings=warnings,
        panel_name=panel_name,
        grid_order=grid_order,
        created_at=created_at
        if created_at is not None
        else datetime.datetime.now().replace(microsecond=0).isoformat(),
        job_hash=job_hash,
        pass_index=int(pass_index),
        from_pose_mm=from_list,
        pin_heights_mm=heights,
        clamp=bool(clamp),
    )
