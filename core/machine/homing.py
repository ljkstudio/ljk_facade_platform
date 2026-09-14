# -*- coding: utf-8 -*-
"""원점 복귀 절차 — 매 기동마다 돈다.

파라미터만 있고 절차가 없으면 제어반 쪽이 각자 다르게 만든다. 배선 확인
(`commissioning.probe_plan`)과 같은 방식으로 **스펙에서 절차가 나오게** 한다.
`bed.motion` 을 바꾸면 절차와 시간이 따라 바뀐다.

네 걸음이다:

1. **접근** — 수축 방향으로 리밋 스위치를 칠 때까지. 핀이 어디 있는지 모르므로
   최악은 전 스트로크다.
2. **되물림** — 스위치에서 `homing_backoff_mm` 만큼 빠져나온다.
3. **재접근** — 같은 속도로 다시 친다. 접점의 반복도를 쓰기 위한 것이다.
4. **영점 선언** — 그 자리를 `stroke = 0` 으로 삼는다.

**속도를 새로 만들지 않았다.** 흔한 "빠른 접근 → 느린 재접근" 대신 두 번 다
`homing_speed_mm_s`(정격의 1/4)로 간다 — 이미 느리고, 새 상수를 하나 더
지어내지 않는 편이 낫다. 두 단계 속도가 필요해지면 그때 스펙에 넣는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from core.machine.addressing import axis_of
from core.machine.spec import BedSpec


class HomingError(ValueError):
    """절차를 만들 수 없을 때."""


@dataclass(frozen=True)
class HomingStep:
    kind: str              # approach | backoff | reapproach | set_zero
    distance_mm: float
    speed_mm_s: float
    seconds: float
    instruction: str


@dataclass(frozen=True)
class HomingPlan:
    direction: str = "retract"
    order: str = "all_at_once"
    groups: List[List[int]] = field(default_factory=list)
    steps: List[HomingStep] = field(default_factory=list)
    #: 한 그룹이 최악일 때 걸리는 시간 (s).
    worst_case_s: float = 0.0
    #: 그룹을 다 돌았을 때의 시간 (s).
    total_s: float = 0.0

    def summary(self):
        # type: () -> str
        lines = [
            "원점 복귀 — %s, %d그룹, 최악 %.1f s (전체 %.1f s)"
            % (self.order, len(self.groups), self.worst_case_s, self.total_s)
        ]
        for i, step in enumerate(self.steps, 1):
            lines.append("  %d. %s" % (i, step.instruction))
        return "\n".join(lines)


def _groups(bed):
    """`homing_order` 가 정하는 그룹. 행은 **격자 행**이지 축 번호 구간이 아니다."""
    order = bed.motion.homing_order
    n = bed.nx * bed.ny
    if order == "all_at_once":
        return [list(range(n))]
    if order == "one_at_a_time":
        return [[a] for a in range(n)]
    rows = []
    for iy in range(bed.ny):
        rows.append(
            [
                axis_of(ix, iy, bed.nx, bed.ny, bed.axis_order, bed.origin_corner)
                for ix in range(bed.nx)
            ]
        )
    return rows


def homing_plan(bed):
    # type: (BedSpec) -> HomingPlan
    """스펙에서 원점 복귀 절차를 만든다."""
    v = bed.motion.homing_speed_mm_s
    if v <= 0.0:
        raise HomingError(
            "원점 복귀 속도가 0 이다 — 정격 속도 제원이 없으면 절차를 못 만든다"
        )
    stroke = bed.actuator.stroke_max_mm
    backoff = bed.motion.homing_backoff_mm

    steps = [
        HomingStep(
            "approach",
            stroke,
            v,
            stroke / v,
            "전 축을 수축 방향으로 %.1f mm/s 로 보낸다. 리밋 스위치가 닫힐 때까지 — "
            "핀이 어디 있는지 모르므로 최악은 전 스트로크 %.0f mm 다." % (v, stroke),
        ),
        HomingStep(
            "backoff",
            backoff,
            v,
            backoff / v,
            "스위치에서 %.1f mm 되물러난다 (신장 방향)." % backoff,
        ),
        HomingStep(
            "reapproach",
            backoff,
            v,
            backoff / v,
            "같은 속도로 다시 수축해 스위치를 친다. 접점의 반복도를 쓰기 위한 것이다.",
        ),
        HomingStep(
            "set_zero",
            0.0,
            0.0,
            0.0,
            "그 자리를 stroke = 0 으로 삼는다. 이 높이가 스펙의 "
            "fixed_rise_mm(%.1f mm)여야 하고, 축마다의 차이가 영점 보정표가 된다."
            % bed.actuator.fixed_rise_mm,
        ),
    ]
    worst = sum(s.seconds for s in steps)
    groups = _groups(bed)
    return HomingPlan(
        direction="retract",
        order=bed.motion.homing_order,
        groups=groups,
        steps=steps,
        worst_case_s=worst,
        total_s=worst * len(groups),
    )
