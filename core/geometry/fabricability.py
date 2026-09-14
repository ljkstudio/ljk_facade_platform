# -*- coding: utf-8 -*-
"""이 곡면을 이 베드로 만들 수 있는가 — 상류 게이트.

`FabricabilityCheck` 는 `core/shared/types.py` 에 자료형과 한계값까지 선언돼
있었지만 **계산하는 코드가 파이썬에도 C# 에도 없었다**(J-018 FACT-02).
여기가 그 구현이다.

──────────────────────────────────────────────────────────
한계값은 지어내지 않고 베드 스펙에서 내려받는다
──────────────────────────────────────────────────────────

`types.py` 의 기본값 `max_pin_step_mm = 50.0` 은 **어느 장비에서도 온 숫자가
아니다.** 상류 게이트와 하류 기계 검사가 서로 다른 숫자를 쓰면 둘 중 하나는
반드시 거짓말이 된다 — 곡면이 게이트를 통과하고 job 에서 반려되거나, 그 반대다.
`limits_from_bed()` 가 그 두 곳을 한 출처로 묶는다.

──────────────────────────────────────────────────────────
라이노가 필요 없다
──────────────────────────────────────────────────────────

입력이 곡면이 아니라 **핀 높이 목록**이다. 그래서 순수 파이썬이고
`pytest` 로 돈다. 곡면에서 핀 높이를 뽑는 일(투영)은 여전히 라이노 몫이지만,
**뽑힌 뒤의 판정은 여기서 끝난다.**
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional

from core.shared.types import FabricabilityCheck

#: 세 점이 거의 일직선일 때 반경을 무한으로 보는 기준 (mm²). 넓이가 이보다
#: 작으면 원을 못 그린다 — 0 으로 나누지 않기 위한 것이지 물리량이 아니다.
_COLLINEAR_AREA_MM2 = 1e-9


@dataclass(frozen=True)
class FabricabilityLimits:
    """판정 기준. 전부 장비에서 와야 하는 값이다."""

    #: 이웃 핀끼리 허용하는 높이 차 (mm).
    max_pin_step_mm: float
    #: 핀 열을 따라 허용하는 최소 곡률 반경 (mm).
    min_curvature_radius_mm: float
    #: 핀 상단이 설 수 있는 최저 높이 (mm, 격자 기준면에서).
    min_height_mm: float
    #: 최고 높이 (mm).
    max_height_mm: float


def limits_from_bed(bed):
    """`BedSpec` 에서 판정 기준을 만든다 — 상·하류가 같은 숫자를 쓰게 한다.

    높이 범위는 **기계량이 아니라 기하량으로** 환산한다. 핀 상단이 설 수 있는
    높이는 `fixed_rise` 에서 `fixed_rise + stroke_max` 까지다.
    """
    a = bed.actuator
    return FabricabilityLimits(
        max_pin_step_mm=bed.max_neighbor_delta_mm,
        # 캡 허용각과 간격이 정하는 반경. 이웃 두 칸에 걸친 최대 꺾임에서 온다.
        min_curvature_radius_mm=_radius_from_tilt(bed.spacing_mm, a.max_tilt_deg),
        min_height_mm=a.fixed_rise_mm,
        max_height_mm=a.fixed_rise_mm + a.stroke_max_mm,
    )


def _radius_from_tilt(spacing_mm, max_tilt_deg):
    """이웃 사이가 최대 허용각만큼 꺾일 때의 곡률 반경.

    두 변이 `spacing` 이고 사이각이 `180 - 2*tilt` 인 이등변삼각형의 외접원.
    """
    tilt = math.radians(max_tilt_deg)
    if tilt <= 0.0:
        return float("inf")
    return spacing_mm / (2.0 * math.sin(tilt))


def _circumradius(p0, p1, p2):
    """세 점 (x, z) 의 외접원 반경. 거의 일직선이면 무한."""
    ax, az = p0
    bx, bz = p1
    cx, cz = p2
    a = math.hypot(bx - ax, bz - az)
    b = math.hypot(cx - bx, cz - bz)
    c = math.hypot(cx - ax, cz - az)
    area2 = abs((bx - ax) * (cz - az) - (cx - ax) * (bz - az))
    if area2 < _COLLINEAR_AREA_MM2:
        return float("inf")
    return (a * b * c) / (2.0 * area2)


def check_fabricability(
    pin_heights,
    nx,
    ny,
    spacing_mm,
    limits,
    clamp_flags=None,
):
    # type: (List[float], int, int, float, FabricabilityLimits, Optional[List[bool]]) -> FabricabilityCheck
    """핀 높이 목록이 이 베드로 만들어지는가.

    Args:
        pin_heights: 격자 행 우선(ix 가 빠름) 순서의 핀 상단 높이 (mm).
        clamp_flags: 상류에서 클램프된 핀 표시. 있으면 **고원 가장자리**를 본다.

    Returns:
        `core.shared.types.FabricabilityCheck` — 선언돼 있던 그 자료형.
    """
    n = nx * ny
    heights = [float(v) for v in pin_heights]
    if len(heights) != n:
        raise ValueError(
            "핀 높이 개수가 격자와 다르다: %d 개, 격자는 %dx%d=%d" % (len(heights), nx, ny, n)
        )
    if clamp_flags is not None and len(clamp_flags) != n:
        raise ValueError(
            "clamp_flags 개수가 격자와 다르다: %d vs %d" % (len(clamp_flags), n)
        )

    def at(ix, iy):
        return heights[iy * nx + ix]

    violations = []
    warnings = []

    # ── 이웃 단차 (4-이웃) ──────────────────────────────
    max_step = 0.0
    step_pairs = 0
    plateau_edges = 0
    for iy in range(ny):
        for ix in range(nx):
            for dx, dy in ((1, 0), (0, 1)):
                jx, jy = ix + dx, iy + dy
                if jx >= nx or jy >= ny:
                    continue
                step = abs(at(ix, iy) - at(jx, jy))
                if step > max_step:
                    max_step = step
                if step > limits.max_pin_step_mm:
                    step_pairs += 1
                    if clamp_flags is not None:
                        a = clamp_flags[iy * nx + ix]
                        b = clamp_flags[jy * nx + jx]
                        if a != b:
                            plateau_edges += 1
    if step_pairs:
        violations.append(
            "이웃 핀 단차가 한계를 넘는다: 최대 %.1f mm / 한계 %.1f mm, %d쌍"
            % (max_step, limits.max_pin_step_mm, step_pairs)
        )

    # ── 도달 범위 ──────────────────────────────────────
    out_of_bounds = 0
    for v in heights:
        if v < limits.min_height_mm or v > limits.max_height_mm:
            out_of_bounds += 1
    if out_of_bounds:
        violations.append(
            "핀 %d개가 도달 범위 밖이다 (%.1f .. %.1f mm)"
            % (out_of_bounds, limits.min_height_mm, limits.max_height_mm)
        )

    # ── 클램프 고원 ────────────────────────────────────
    clamped = sum(1 for f in (clamp_flags or []) if f)
    if clamped:
        warnings.append("상류에서 클램프된 핀 %d개" % clamped)
    if plateau_edges:
        violations.append(
            "클램프 고원의 가장자리가 절벽이다: 한계를 넘는 단차 %d쌍이 "
            "클램프된 핀과 안 된 핀 사이에 있다. 곡면을 내리거나 스트로크가 더 필요하다"
            % plateau_edges
        )

    # ── 곡률 (행·열 각각 연속 3점) ─────────────────────
    min_radius = float("inf")
    for iy in range(ny):
        for ix in range(nx - 2):
            r = _circumradius(
                (0.0, at(ix, iy)),
                (spacing_mm, at(ix + 1, iy)),
                (2.0 * spacing_mm, at(ix + 2, iy)),
            )
            min_radius = min(min_radius, r)
    for ix in range(nx):
        for iy in range(ny - 2):
            r = _circumradius(
                (0.0, at(ix, iy)),
                (spacing_mm, at(ix, iy + 1)),
                (2.0 * spacing_mm, at(ix, iy + 2)),
            )
            min_radius = min(min_radius, r)
    if min_radius < limits.min_curvature_radius_mm:
        violations.append(
            "곡률 반경이 한계보다 작다: %.1f mm / 한계 %.1f mm"
            % (min_radius, limits.min_curvature_radius_mm)
        )

    return FabricabilityCheck(
        is_fabricable=not violations,
        violations=violations,
        warnings=warnings,
        max_pin_step_mm=max_step,
        max_pin_step_limit_mm=limits.max_pin_step_mm,
        min_curvature_radius_mm=min_radius,
        out_of_bounds_pin_count=out_of_bounds,
        clamped_pin_count=clamped,
    )
