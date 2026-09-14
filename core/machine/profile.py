# -*- coding: utf-8 -*-
"""사다리꼴 이동 프로파일 — 한 축이 한 구간을 가는 데 걸리는 시간과 그 사이의 위치.

가속도를 **모르면 0** 이고, 그때는 등속으로 본다. 그 시간은 실제보다 짧은
**아래 어림**이다. 값이 있으면 시간이 늘어난다 — 사이클 타임을 낙관하지 않는 쪽.

거리가 짧으면 정격 속도에 닿기 전에 감속해야 하므로 삼각 프로파일이 된다.
그 갈림을 식 하나로 뭉개지 않는다 — 짧은 이동이 대부분인 공정이라 여기서
시간이 크게 갈린다.

저크는 보지 않는다. 제어반이 S-커브를 쓰면 실제 시간은 여기보다 조금 더 길다.
"""

from __future__ import annotations

import math


def _phase(distance_mm, speed_mm_s, accel_mm_s2):
    """(가속 시간, 가속 거리, 사다리꼴인가)."""
    t_a = speed_mm_s / accel_mm_s2
    d_a = speed_mm_s * speed_mm_s / (2.0 * accel_mm_s2)
    return t_a, d_a, distance_mm >= 2.0 * d_a


def move_duration(distance_mm, speed_mm_s, accel_mm_s2):
    # type: (float, float, float) -> float
    """한 축이 `distance_mm` 를 가는 데 걸리는 시간 (s)."""
    d = abs(float(distance_mm))
    v = float(speed_mm_s)
    a = float(accel_mm_s2)
    if d <= 0.0 or v <= 0.0:
        return 0.0
    if a <= 0.0:
        return d / v
    t_a, d_a, trapezoid = _phase(d, v, a)
    if trapezoid:
        return 2.0 * t_a + (d - 2.0 * d_a) / v
    return 2.0 * math.sqrt(d / a)


def position_at(t_s, distance_mm, speed_mm_s, accel_mm_s2):
    # type: (float, float, float, float) -> float
    """출발점에서 잰 이동량 (mm). `0 .. distance_mm` 안에 머문다."""
    d = abs(float(distance_mm))
    v = float(speed_mm_s)
    a = float(accel_mm_s2)
    t = max(0.0, float(t_s))
    if d <= 0.0 or v <= 0.0:
        return d if t > 0 else 0.0
    if a <= 0.0:
        return min(v * t, d)

    total = move_duration(d, v, a)
    if t >= total:
        return d

    t_a, d_a, trapezoid = _phase(d, v, a)
    if trapezoid:
        if t <= t_a:
            return 0.5 * a * t * t
        t_cruise = (d - 2.0 * d_a) / v
        if t <= t_a + t_cruise:
            return d_a + v * (t - t_a)
        t_left = total - t
        return d - 0.5 * a * t_left * t_left

    # 삼각 — 꼭짓점에서 바로 감속으로 넘어간다
    t_peak = total / 2.0
    if t <= t_peak:
        return 0.5 * a * t * t
    t_left = total - t
    return d - 0.5 * a * t_left * t_left
