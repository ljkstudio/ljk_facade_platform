# -*- coding: utf-8 -*-
"""공정 자세와 순서 — 받는 자세 → 성형 자세.

가열된 시트를 핀 위에 올리려면 핀이 **평평해야** 한다. 드라이어 벨트에서
시트가 밀려 오는 높이에 핀 상단을 맞춰 놓고, 시트가 올라앉은 뒤에 성형
자세로 간다. 이 두 단계가 GH 에도 Core 에도 없었다 — 라이노 모델에서만
"핀 위 Z 200" 으로 그려져 있었다.

`job.py` 가 비워 두었던 `pass_index` 가 여기서 처음 쓰인다.

──────────────────────────────────────────────────────────
이동 시간은 합이 아니라 최댓값이다
──────────────────────────────────────────────────────────

36축이 동시에 움직인다. 그래서 한 단계의 시간은 **가장 멀리 가는 축**이
정한다. 축을 하나씩 보내는 순차 구동이 되면 그때 합으로 바뀌고, 그건
`pass_index` 를 늘려 표현한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from core.machine.job import build_job
from core.machine.spec import BedSpec


class PoseError(ValueError):
    """자세를 만들 수 없을 때. 조용히 클램프하지 않는다."""


def _band(bed):
    a = bed.actuator
    return a.fixed_rise_mm, a.fixed_rise_mm + a.stroke_max_mm


def home_pose(bed):
    # type: (BedSpec) -> List[float]
    """완전 수축. 전 축 스트로크 0."""
    lo, _ = _band(bed)
    return [lo] * (bed.nx * bed.ny)


def receive_pose(bed, height_mm=None):
    # type: (BedSpec, Optional[float]) -> List[float]
    """시트를 받는 평탄 자세.

    기본값은 **중간 스트로크**다 — 어느 쪽으로든 같은 거리를 갈 수 있어서
    다음 성형 자세가 무엇이든 이동량의 최댓값이 가장 작다.
    """
    lo, hi = _band(bed)
    z = (lo + hi) / 2.0 if height_mm is None else float(height_mm)
    if z < lo or z > hi:
        raise PoseError(
            "받는 높이 %.1f mm 는 도달 범위 밖이다 (%.1f .. %.1f)" % (z, lo, hi)
        )
    return [z] * (bed.nx * bed.ny)


@dataclass(frozen=True)
class Transition:
    """한 자세에서 다음 자세로."""

    travel_mm: List[float] = field(default_factory=list)
    max_travel_mm: float = 0.0
    seconds: float = 0.0
    speed_mm_s: float = 0.0
    rising: int = 0
    falling: int = 0
    holding: int = 0

    def summary(self):
        # type: () -> str
        return (
            "전이  최장 %.1f mm, %.1f s (%.1f mm/s) — 올라감 %d · 내려감 %d · 그대로 %d"
            % (
                self.max_travel_mm,
                self.seconds,
                self.speed_mm_s,
                self.rising,
                self.falling,
                self.holding,
            )
        )


def transition(bed, from_heights, to_heights):
    # type: (BedSpec, List[float], List[float]) -> Transition
    """두 자세 사이의 축별 이동량과 시간."""
    n = bed.nx * bed.ny
    if len(from_heights) != n or len(to_heights) != n:
        raise PoseError(
            "자세 길이가 격자와 다르다: %d, %d (격자 %d)"
            % (len(from_heights), len(to_heights), n)
        )
    travel = []
    rising = falling = holding = 0
    for a, b in zip(from_heights, to_heights):
        d = float(b) - float(a)
        travel.append(abs(d))
        if d > 0:
            rising += 1
        elif d < 0:
            falling += 1
        else:
            holding += 1
    speed = bed.actuator.effective_speed_mm_s
    longest = max(travel) if travel else 0.0
    return Transition(
        travel_mm=travel,
        max_travel_mm=longest,
        seconds=(longest / speed) if speed > 0 else 0.0,
        speed_mm_s=speed,
        rising=rising,
        falling=falling,
        holding=holding,
    )


def build_sequence(
    bed,
    panel_heights,
    receive_height_mm=None,
    calibration=None,
    grid_order=None,
    clamp=False,
    panel_name="",
    created_at=None,
):
    # type: (BedSpec, List[float], Optional[float], object, Optional[str], bool, str, Optional[str]) -> List[object]
    """한 패널을 만드는 job 두 벌 — 받는 자세(pass 0), 성형 자세(pass 1).

    두 job 모두 **직전 자세에서 출발한** 이동 시간을 들고 있다. pass 0 은
    수축 상태에서, pass 1 은 받는 자세에서 출발한다.
    """
    from core.machine.job import DEFAULT_GRID_ORDER

    order = grid_order or DEFAULT_GRID_ORDER
    name = panel_name or "panel"
    receive = receive_pose(bed, receive_height_mm)

    common = dict(
        bed=bed,
        calibration=calibration,
        grid_order=order,
        clamp=clamp,
        created_at=created_at,
    )
    first = build_job(
        receive, panel_name="%s_receive" % name, from_pose=home_pose(bed), pass_index=0, **common
    )
    second = build_job(
        list(panel_heights),
        panel_name="%s_form" % name,
        from_pose=receive,
        pass_index=1,
        **common
    )
    return [first, second]
