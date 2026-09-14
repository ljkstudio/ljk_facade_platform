# -*- coding: utf-8 -*-
"""검사 넷 — 판정이 아니라 여유를 돌려준다.

`mechanics.py` 와 같은 원칙이다. "된다/안 된다"는 스펙을 한 번 바꾸면
뒤집히는 이진값이고, 설계 중에 필요한 것은 **얼마나 아슬아슬한가**다.

| 검사 | 재는 것 | 왜 별개인가 |
|---|---|---|
| 스트로크 | `[0, stroke_max]` 까지의 여유 | 초과량을 알아야 곡면을 얼마나 올릴지 정한다 |
| 이웃 단차 | 4-이웃 스트로크 차 | 탄성 중간층이 견디는 한계 (J-004 가 다루는 층) |
| 캡 기울기 | `atan(단차 / 간격)` | 간격이 좁으면 단차는 통과해도 볼조인트가 안 돈다 |
| 양자화 | `achieved - 명령` | 스텝 분해능이 성형 공차를 먹는가 |

**범위 검사는 클램프 전 값(요청)으로** 한다 — 클램프는 명령을 고치는 것이지
문제를 없애는 것이 아니다. **단차·기울기는 클램프 후 값(실제 도달)으로** 한다
— 핀 사이에 실제로 생기는 단차는 그쪽이다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class StrokeViolation:
    axis: int
    ix: int
    iy: int
    stroke_mm: float
    end: str          # "min" | "max"
    over_mm: float    # 한계를 넘은 양 (양수)


@dataclass(frozen=True)
class StrokeCheck:
    min_margin_mm: float = 0.0
    worst_axis: Optional[int] = None
    limit_min_mm: float = 0.0
    limit_max_mm: float = 0.0
    violations: List[StrokeViolation] = field(default_factory=list)


@dataclass(frozen=True)
class PairViolation:
    axis_a: int
    axis_b: int
    delta_mm: float
    tilt_deg: float
    over: float       # 단차 검사면 mm, 기울기 검사면 deg


@dataclass(frozen=True)
class NeighborCheck:
    max_delta_mm: float = 0.0
    limit_mm: float = 0.0
    margin_mm: float = 0.0
    worst_pair: Optional[Tuple[int, int]] = None
    violations: List[PairViolation] = field(default_factory=list)


@dataclass(frozen=True)
class TiltCheck:
    max_tilt_deg: float = 0.0
    limit_deg: float = 0.0
    margin_deg: float = 0.0
    worst_pair: Optional[Tuple[int, int]] = None
    violations: List[PairViolation] = field(default_factory=list)


@dataclass(frozen=True)
class QuantizationCheck:
    step_mm: float = 0.0
    max_abs_err_mm: float = 0.0
    rms_err_mm: float = 0.0
    worst_axis: Optional[int] = None
    #: 카탈로그 위치 정밀도 (mm, ±). 0 이면 모름.
    position_accuracy_mm: float = 0.0

    @property
    def dominant(self):
        # type: () -> str
        """오차 예산을 누가 쥐고 있는가. 분해능을 고쳐도 소용없는지 알려 준다."""
        if self.position_accuracy_mm <= 0.0:
            return "unknown"
        return (
            "position_accuracy"
            if self.position_accuracy_mm >= self.max_abs_err_mm
            else "quantization"
        )


@dataclass(frozen=True)
class MoveCheck:
    """전 축을 수축 상태에서 목표까지 보내는 데 걸리는 시간.

    36축이 동시에 움직이므로 **가장 먼 축**이 시간을 정한다. 속도를 모르면
    (`speed_mm_s == 0`) 시간도 0 이다 — 지어내지 않는다.
    """

    max_travel_mm: float = 0.0
    speed_mm_s: float = 0.0
    seconds: float = 0.0
    slowest_axis: Optional[int] = None


@dataclass(frozen=True)
class CheckReport:
    stroke: StrokeCheck
    neighbor: NeighborCheck
    tilt: TiltCheck
    quantization: QuantizationCheck
    move: MoveCheck = field(default_factory=MoveCheck)

    @property
    def ok(self):
        # type: () -> bool
        return not (
            self.stroke.violations or self.neighbor.violations or self.tilt.violations
        )

    def summary(self):
        # type: () -> str
        s, n, t, q = self.stroke, self.neighbor, self.tilt, self.quantization
        return "\n".join(
            [
                "스트로크  여유 %.1f mm (한계 %.0f..%.0f, 최악 축 %s) — 초과 %d"
                % (s.min_margin_mm, s.limit_min_mm, s.limit_max_mm, s.worst_axis, len(s.violations)),
                "이웃 단차  최대 %.1f mm / 한계 %.1f mm, 여유 %.1f mm — 초과 %d"
                % (n.max_delta_mm, n.limit_mm, n.margin_mm, len(n.violations)),
                "캡 기울기  최대 %.2f deg / 한계 %.2f deg, 여유 %.2f deg — 초과 %d"
                % (t.max_tilt_deg, t.limit_deg, t.margin_deg, len(t.violations)),
                "양자화    스텝 %.4f mm, 최대오차 %.4f mm (rms %.4f, 최악 축 %s)"
                % (q.step_mm, q.max_abs_err_mm, q.rms_err_mm, q.worst_axis),
                "오차예산  위치정밀도 ±%.4f mm — 지배하는 쪽: %s"
                % (q.position_accuracy_mm, q.dominant),
                "이송시간  최장 %.1f mm / %.1f mm/s = %.1f s (축 %s)"
                % (
                    self.move.max_travel_mm,
                    self.move.speed_mm_s,
                    self.move.seconds,
                    self.move.slowest_axis,
                )
                if self.move.speed_mm_s > 0
                else "이송시간  속도 제원이 없어 못 잰다",
            ]
        )


def check_stroke(commands, stroke_max_mm, stroke_min_mm=0.0):
    """요청 스트로크가 장비 범위 안인가. 여유는 가까운 쪽 끝까지의 거리."""
    worst = None
    worst_axis = None
    violations = []
    for c in commands:
        v = c.requested_stroke_mm
        margin = min(v - stroke_min_mm, stroke_max_mm - v)
        if worst is None or margin < worst:
            worst, worst_axis = margin, c.axis
        if v < stroke_min_mm:
            violations.append(
                StrokeViolation(c.axis, c.ix, c.iy, v, "min", stroke_min_mm - v)
            )
        elif v > stroke_max_mm:
            violations.append(
                StrokeViolation(c.axis, c.ix, c.iy, v, "max", v - stroke_max_mm)
            )
    return StrokeCheck(
        min_margin_mm=worst if worst is not None else 0.0,
        worst_axis=worst_axis,
        limit_min_mm=stroke_min_mm,
        limit_max_mm=stroke_max_mm,
        violations=violations,
    )


def _pairs(commands, nx, ny):
    """4-이웃 쌍. 대각은 보지 않는다 — 중간층이 걸리는 것은 인접 지지점 사이다."""
    by_cell = {(c.ix, c.iy): c for c in commands}
    for iy in range(ny):
        for ix in range(nx):
            a = by_cell.get((ix, iy))
            if a is None:
                continue
            for dx, dy in ((1, 0), (0, 1)):
                b = by_cell.get((ix + dx, iy + dy))
                if b is not None:
                    yield a, b


def check_neighbors(commands, nx, ny, spacing_mm, max_delta_mm, max_tilt_deg):
    """이웃 단차와 캡 기울기. 같은 쌍을 두 잣대로 잰다."""
    max_delta, delta_pair = 0.0, None
    max_tilt, tilt_pair = 0.0, None
    delta_bad, tilt_bad = [], []

    for a, b in _pairs(commands, nx, ny):
        delta = abs(a.achieved_stroke_mm - b.achieved_stroke_mm)
        tilt = math.degrees(math.atan2(delta, spacing_mm))
        if delta > max_delta:
            max_delta, delta_pair = delta, (a.axis, b.axis)
        if tilt > max_tilt:
            max_tilt, tilt_pair = tilt, (a.axis, b.axis)
        if delta > max_delta_mm:
            delta_bad.append(
                PairViolation(a.axis, b.axis, delta, tilt, delta - max_delta_mm)
            )
        if tilt > max_tilt_deg:
            tilt_bad.append(
                PairViolation(a.axis, b.axis, delta, tilt, tilt - max_tilt_deg)
            )

    return (
        NeighborCheck(
            max_delta_mm=max_delta,
            limit_mm=max_delta_mm,
            margin_mm=max_delta_mm - max_delta,
            worst_pair=delta_pair,
            violations=delta_bad,
        ),
        TiltCheck(
            max_tilt_deg=max_tilt,
            limit_deg=max_tilt_deg,
            margin_deg=max_tilt_deg - max_tilt,
            worst_pair=tilt_pair,
            violations=tilt_bad,
        ),
    )


def check_move(commands, speed_mm_s, from_strokes=None):
    """직전 자세에서 목표까지, 가장 먼 축이 정하는 시간.

    `from_strokes` 는 축 → 출발 스트로크 (mm). 없으면 수축(0)에서 출발한다.
    """
    worst, worst_axis = 0.0, None
    for c in commands:
        start = 0.0 if from_strokes is None else float(from_strokes.get(c.axis, 0.0))
        travel = abs(c.achieved_stroke_mm - start)
        if travel > worst:
            worst, worst_axis = travel, c.axis
    return MoveCheck(
        max_travel_mm=worst,
        speed_mm_s=speed_mm_s,
        seconds=(worst / speed_mm_s) if speed_mm_s > 0 else 0.0,
        slowest_axis=worst_axis,
    )


def check_quantization(commands, step_mm, position_accuracy_mm=0.0):
    """명령과 실제 도달 높이의 차. 클램프된 축은 빼고 본다 — 그건 분해능 탓이 아니다."""
    worst, worst_axis, acc, n = 0.0, None, 0.0, 0
    for c in commands:
        if c.clamped:
            continue
        err = abs(c.achieved_stroke_mm - c.stroke_mm)
        acc += err * err
        n += 1
        if err > worst:
            worst, worst_axis = err, c.axis
    return QuantizationCheck(
        step_mm=step_mm,
        max_abs_err_mm=worst,
        rms_err_mm=math.sqrt(acc / n) if n else 0.0,
        worst_axis=worst_axis,
        position_accuracy_mm=position_accuracy_mm,
    )


def run_checks(commands, bed, from_strokes=None):
    # type: (List, object, Optional[dict]) -> CheckReport
    neighbor, tilt = check_neighbors(
        commands,
        bed.nx,
        bed.ny,
        bed.spacing_mm,
        bed.max_neighbor_delta_mm,
        bed.actuator.max_tilt_deg,
    )
    return CheckReport(
        stroke=check_stroke(commands, bed.actuator.stroke_max_mm),
        neighbor=neighbor,
        tilt=tilt,
        quantization=check_quantization(
            commands, bed.actuator.mm_per_step, bed.actuator.position_accuracy_mm
        ),
        move=check_move(commands, bed.actuator.effective_speed_mm_s, from_strokes),
    )
