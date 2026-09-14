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
    #: 가속도 (mm/s²). 0 이면 모름 — `seconds` 는 등속 가정의 **아래 어림**이다.
    accel_mm_s2: float = 0.0
    #: 가감속을 무시했을 때의 시간. 비교용.
    constant_velocity_s: float = 0.0


@dataclass(frozen=True)
class TransitionCheck:
    """직전 자세에서 목표까지 **가는 동안** 이웃 단차가 한계를 넘는가.

    모든 축이 **같은 속도로 동시에** 출발하면 이웃 두 핀의 높이 차는 시간에
    대해 단조다 — 둘 다 움직이는 동안 변화율이 `0`(같은 방향) 또는 `±2v`
    (반대 방향)이고, 한 축이 먼저 끝나면 `±v` 가 되는데 **부호가 안 바뀐다**
    (각 축의 진행 방향이 도중에 안 바뀌므로). 그래서 **끝점 둘만 보면 된다.**

    이 성질은 "같은 속도"에 기대고 있다. 축마다 속도가 다르면 깨지므로
    (실측: 10배 차이면 끝점 어느 쪽보다도 큰 단차가 중간에 생긴다) 그때는
    경로를 표본으로 훑는다.
    """

    start_max_delta_mm: float = 0.0
    end_max_delta_mm: float = 0.0
    path_max_delta_mm: float = 0.0
    limit_mm: float = 0.0
    margin_mm: float = 0.0
    equal_speed: bool = True
    sampled: bool = False
    violations: List[PairViolation] = field(default_factory=list)

    def summary(self):
        # type: () -> str
        return (
            "이동 중 단차  출발 %.1f · 도착 %.1f · 경로 최대 %.1f mm / 한계 %.1f mm"
            " (여유 %.1f, %s) — 초과 %d"
            % (
                self.start_max_delta_mm,
                self.end_max_delta_mm,
                self.path_max_delta_mm,
                self.limit_mm,
                self.margin_mm,
                "경로 표본" if self.sampled else "끝점만(같은 속도)",
                len(self.violations),
            )
        )


@dataclass(frozen=True)
class CheckReport:
    stroke: StrokeCheck
    neighbor: NeighborCheck
    tilt: TiltCheck
    quantization: QuantizationCheck
    move: MoveCheck = field(default_factory=MoveCheck)
    #: 출발 자세를 알 때만 채워진다 (`from_pose`).
    transition: Optional[TransitionCheck] = None

    @property
    def ok(self):
        # type: () -> bool
        return not (
            self.stroke.violations
            or self.neighbor.violations
            or self.tilt.violations
            or (self.transition.violations if self.transition else [])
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
                "이송시간  최장 %.1f mm, %.1f s (축 %s) — %s"
                % (
                    self.move.max_travel_mm,
                    self.move.seconds,
                    self.move.slowest_axis,
                    (
                        "가감속 %.0f mm/s² 반영, 등속 추정 %.1f s"
                        % (self.move.accel_mm_s2, self.move.constant_velocity_s)
                    )
                    if self.move.accel_mm_s2 > 0
                    else "가감속 미상 — 등속 가정이라 실제는 더 길다",
                )
                if self.move.speed_mm_s > 0
                else "이송시간  속도 제원이 없어 못 잰다",
            ]
            + ([self.transition.summary()] if self.transition else [])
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


def _grid_pairs(nx, ny):
    """4-이웃 축 쌍. 축 번호가 아니라 격자 좌표로 짝을 짓는다."""
    for iy in range(ny):
        for ix in range(nx):
            for dx, dy in ((1, 0), (0, 1)):
                jx, jy = ix + dx, iy + dy
                if jx < nx and jy < ny:
                    yield (ix, iy), (jx, jy)


def _pose_max_delta(pose, nx, ny, axis_of_cell):
    worst, pair = 0.0, None
    for a_cell, b_cell in _grid_pairs(nx, ny):
        a, b = axis_of_cell(a_cell), axis_of_cell(b_cell)
        if a not in pose or b not in pose:
            continue
        d = abs(pose[a] - pose[b])
        if d > worst:
            worst, pair = d, (a, b)
    return worst, pair


def _default_cell_axis(nx, ny):
    """기본 매핑 = row_major · x0y0. **베드가 다르면 반드시 넘겨줄 것.**"""

    def f(cell):
        ix, iy = cell
        return iy * nx + ix

    return f


def sample_path_max_delta(
    from_strokes, to_strokes, nx, ny, speeds=None, samples=128, axis_of_cell=None
):
    """이동 경로에서 이웃 단차의 최댓값.

    `axis_of_cell` 은 격자 셀을 축 번호로 바꾸는 함수다. 안 넘기면
    row_major·x0y0 으로 본다 — **배선이 다른 베드에서는 틀린 쌍을 비교하게
    된다.** `run_checks` 는 베드 스펙에서 만든 함수를 넘긴다.

    `speeds` 가 없거나 전부 같으면 축들이 함께 움직이므로 결과가 끝점의
    최댓값과 같다 — 테스트가 그 성질을 확인한다.
    """
    cell_axis = axis_of_cell or _default_cell_axis(nx, ny)

    if not from_strokes or not to_strokes:
        return 0.0

    if speeds:
        finish = {}
        for axis in to_strokes:
            v = float(speeds.get(axis, 0.0))
            travel = abs(to_strokes[axis] - from_strokes.get(axis, 0.0))
            finish[axis] = (travel / v) if v > 0 else 0.0
        horizon = max(finish.values()) if finish else 0.0
    else:
        horizon = 1.0
        finish = {axis: 1.0 for axis in to_strokes}

    worst = 0.0
    for k in range(samples + 1):
        t = horizon * k / float(samples) if samples else 0.0
        pose = {}
        for axis, end in to_strokes.items():
            start = from_strokes.get(axis, 0.0)
            span = finish.get(axis, 0.0)
            frac = 1.0 if span <= 0 else min(1.0, t / span)
            pose[axis] = start + (end - start) * frac
        d, _ = _pose_max_delta(pose, nx, ny, cell_axis)
        worst = max(worst, d)
    return worst


def check_transition(
    from_strokes,
    to_strokes,
    nx,
    ny,
    spacing_mm,
    max_delta_mm,
    speeds=None,
    samples=128,
    axis_of_cell=None,
):
    """이동 중 이웃 단차. 속도가 같으면 끝점만, 다르면 경로를 훑는다.

    `axis_of_cell` 을 안 넘기면 row_major·x0y0 으로 본다.
    """
    cell_axis = axis_of_cell or _default_cell_axis(nx, ny)

    values = [float(v) for v in (speeds or {}).values()]
    equal_speed = (not values) or (max(values) - min(values) <= 1e-12)

    start_max, start_pair = _pose_max_delta(from_strokes, nx, ny, cell_axis)
    end_max, end_pair = _pose_max_delta(to_strokes, nx, ny, cell_axis)

    if equal_speed:
        path_max = max(start_max, end_max)
        sampled = False
    else:
        path_max = max(
            start_max,
            end_max,
            sample_path_max_delta(
                from_strokes, to_strokes, nx, ny, speeds, samples, cell_axis
            ),
        )
        sampled = True

    violations = []
    if path_max > max_delta_mm:
        pair = end_pair if end_max >= start_max else start_pair
        a, b = pair if pair else (-1, -1)
        tilt = math.degrees(math.atan2(path_max, spacing_mm))
        violations.append(PairViolation(a, b, path_max, tilt, path_max - max_delta_mm))

    return TransitionCheck(
        start_max_delta_mm=start_max,
        end_max_delta_mm=end_max,
        path_max_delta_mm=path_max,
        limit_mm=max_delta_mm,
        margin_mm=max_delta_mm - path_max,
        equal_speed=equal_speed,
        sampled=sampled,
        violations=violations,
    )


def check_move(commands, speed_mm_s, from_strokes=None, accel_mm_s2=0.0):
    """직전 자세에서 목표까지, **가장 오래 걸리는 축**이 정하는 시간.

    가감속이 있으면 가장 먼 축이 곧 가장 느린 축이다(같은 프로파일이므로
    거리에 대해 시간이 단조). 그래도 시간으로 고르는 편이 안전하다 — 축마다
    다른 프로파일을 쓰게 되면 거리 순서와 시간 순서가 갈린다.
    """
    from core.machine.profile import move_duration

    worst_travel, worst_axis, worst_seconds = 0.0, None, 0.0
    for c in commands:
        start = 0.0 if from_strokes is None else float(from_strokes.get(c.axis, 0.0))
        travel = abs(c.achieved_stroke_mm - start)
        seconds = move_duration(travel, speed_mm_s, accel_mm_s2)
        if seconds > worst_seconds or (seconds == worst_seconds and travel > worst_travel):
            worst_travel, worst_axis, worst_seconds = travel, c.axis, seconds
    return MoveCheck(
        max_travel_mm=worst_travel,
        speed_mm_s=speed_mm_s,
        seconds=worst_seconds,
        slowest_axis=worst_axis,
        accel_mm_s2=accel_mm_s2,
        constant_velocity_s=(worst_travel / speed_mm_s) if speed_mm_s > 0 else 0.0,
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


def _bed_cell_axis(bed):
    """베드의 `axis_order`·`origin_corner` 를 따르는 셀 → 축 번호 함수."""
    from core.machine.addressing import axis_of

    def f(cell):
        ix, iy = cell
        return axis_of(ix, iy, bed.nx, bed.ny, bed.axis_order, bed.origin_corner)

    return f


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
        move=check_move(
            commands,
            bed.actuator.effective_speed_mm_s,
            from_strokes,
            bed.motion.accel_mm_s2,
        ),
        transition=(
            None
            if from_strokes is None
            else check_transition(
                from_strokes,
                {c.axis: c.achieved_stroke_mm for c in commands},
                bed.nx,
                bed.ny,
                bed.spacing_mm,
                bed.max_neighbor_delta_mm,
                axis_of_cell=_bed_cell_axis(bed),
            )
        ),
    )
