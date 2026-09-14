# -*- coding: utf-8 -*-
"""사다리꼴 이동 프로파일.

가속도를 모르면(0) 등속으로 본다 — 그때의 시간은 **아래 어림**이다.
값이 있으면 시간이 늘어난다. 사이클 타임을 낙관하지 않는 쪽이다.
"""

from __future__ import annotations

import math

import pytest

from core.machine.profile import move_duration, position_at

V = 20.0
A = 40.0


# ── 시간 ────────────────────────────────────────────────────


def test_no_accel_means_constant_velocity():
    assert move_duration(100.0, V, 0.0) == pytest.approx(5.0)


def test_accel_makes_the_move_longer_never_shorter():
    for d in (1.0, 10.0, 100.0, 400.0):
        assert move_duration(d, V, A) >= move_duration(d, V, 0.0) - 1e-12


def test_long_move_is_trapezoidal():
    """가속 0.5 s(5 mm) + 등속 + 감속 0.5 s(5 mm)."""
    d = 100.0
    expect = 2 * (V / A) + (d - 2 * (V * V / (2 * A))) / V
    assert move_duration(d, V, A) == pytest.approx(expect)


def test_short_move_never_reaches_rated_speed():
    """삼각 프로파일. 2·sqrt(d/a)."""
    d = 1.0
    assert d < V * V / A                      # 사다리꼴이 안 되는 거리
    assert move_duration(d, V, A) == pytest.approx(2 * math.sqrt(d / A))


def test_zero_distance_takes_no_time():
    assert move_duration(0.0, V, A) == 0.0


def test_duration_grows_with_distance():
    prev = -1.0
    for d in range(0, 400, 20):
        now = move_duration(float(d), V, A)
        assert now >= prev
        prev = now


# ── 위치 ────────────────────────────────────────────────────


@pytest.mark.parametrize("d", [1.0, 10.0, 100.0, 400.0])
def test_position_starts_at_zero_and_ends_at_the_distance(d):
    T = move_duration(d, V, A)
    assert position_at(0.0, d, V, A) == pytest.approx(0.0)
    assert position_at(T, d, V, A) == pytest.approx(d, abs=1e-9)
    assert position_at(T * 2, d, V, A) == pytest.approx(d, abs=1e-9)


@pytest.mark.parametrize("d", [1.0, 10.0, 100.0, 400.0])
def test_position_never_goes_backwards(d):
    T = move_duration(d, V, A)
    prev = -1.0
    for k in range(201):
        now = position_at(T * k / 200.0, d, V, A)
        assert now >= prev - 1e-12
        prev = now


def test_position_never_exceeds_the_distance():
    d = 100.0
    T = move_duration(d, V, A)
    for k in range(201):
        assert position_at(T * k / 200.0, d, V, A) <= d + 1e-9


def test_speed_never_exceeds_the_rating():
    d = 400.0
    T = move_duration(d, V, A)
    dt = T / 2000.0
    for k in range(2000):
        t = T * k / 2000.0
        v = (position_at(t + dt, d, V, A) - position_at(t, d, V, A)) / dt
        assert v <= V + 1e-6


def test_constant_velocity_matches_the_old_model():
    d = 100.0
    for k in range(11):
        t = 5.0 * k / 10.0
        assert position_at(t, d, V, 0.0) == pytest.approx(min(V * t, d))
