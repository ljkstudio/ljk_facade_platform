# -*- coding: utf-8 -*-
"""선언만 있고 구현이 없던 게이트 — 이제 계산한다.

`FabricabilityCheck` 는 `core/shared/types.py` 에 자료형과 `max_pin_step_mm=50`
까지 있었는데 계산하는 코드가 파이썬에도 C# 에도 없었다(J-018 FACT-02).
여기가 그 구현이고, **한계값은 베드 스펙에서 내려온다** — 상류 게이트와
하류 기계 검사가 서로 다른 숫자를 쓰면 둘 중 하나는 반드시 거짓말이 된다.
"""

from __future__ import annotations

import pytest

from core.geometry.fabricability import (
    FabricabilityLimits,
    check_fabricability,
    limits_from_bed,
)
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec

L = FabricabilityLimits(
    max_pin_step_mm=50.0,
    min_curvature_radius_mm=200.0,
    min_height_mm=0.0,
    max_height_mm=400.0,
)


def flat(n=36, h=100.0):
    return [h] * n


# ── 한계가 한 곳에서 온다 ───────────────────────────────────


def test_limits_come_from_the_bed_spec():
    """상·하류가 같은 숫자를 쓰게 하는 것이 이 함수의 존재 이유다."""
    bed = load_bed_spec(DEFAULT_BED_SPEC_PATH)
    lim = limits_from_bed(bed)
    assert lim.max_pin_step_mm == pytest.approx(bed.max_neighbor_delta_mm)
    assert lim.max_height_mm == pytest.approx(
        bed.actuator.fixed_rise_mm + bed.actuator.stroke_max_mm
    )
    assert lim.min_height_mm == pytest.approx(bed.actuator.fixed_rise_mm)


def test_bed_derived_limit_is_not_the_stale_default():
    """types.py 의 기본값 50 은 아무 장비에서도 온 숫자가 아니다."""
    bed = load_bed_spec(DEFAULT_BED_SPEC_PATH)
    assert limits_from_bed(bed).max_pin_step_mm != 50.0


# ── 핀 단차 ────────────────────────────────────────────────


def test_flat_bed_is_fabricable():
    r = check_fabricability(flat(), 6, 6, 200.0, L)
    assert r.is_fabricable
    assert r.max_pin_step_mm == pytest.approx(0.0)
    assert r.violations == []


def test_step_is_measured_over_four_neighbours():
    h = flat()
    h[0] = 160.0                                  # (0,0) 만 60 높다
    r = check_fabricability(h, 6, 6, 200.0, L)
    assert r.max_pin_step_mm == pytest.approx(60.0)
    assert not r.is_fabricable
    assert any("단차" in v for v in r.violations)


def test_diagonal_neighbours_are_not_counted():
    h = flat()
    h[0] = 160.0
    h[7] = 160.0                                  # (1,1) — (0,0) 의 대각
    r = check_fabricability(h, 6, 6, 200.0, L)
    # 대각쌍(0,0)-(1,1) 은 안 보고, 각각의 4-이웃 단차 60 만 본다
    assert r.max_pin_step_mm == pytest.approx(60.0)


# ── 스트로크 범위 ──────────────────────────────────────────


def test_pins_outside_the_reachable_band_are_counted():
    h = flat()
    h[1] = 500.0                                  # 상한 400 밖
    h[2] = -10.0                                  # 하한 0 밖
    r = check_fabricability(h, 6, 6, 200.0, L)
    assert r.out_of_bounds_pin_count == 2
    assert not r.is_fabricable


def test_clamp_flags_are_counted_and_plateau_edges_found():
    """클램프된 고원의 가장자리가 절벽이다 — T3 가 그렇게 실패했다."""
    h = flat()
    for i in (0, 1, 6, 7):
        h[i] = 400.0                              # 2x2 고원
    flags = [v >= 400.0 for v in h]
    r = check_fabricability(h, 6, 6, 200.0, L, clamp_flags=flags)
    assert r.clamped_pin_count == 4
    assert any("클램프" in w or "고원" in w for w in r.warnings + r.violations)


def test_clamp_flags_length_must_match():
    with pytest.raises(ValueError):
        check_fabricability(flat(), 6, 6, 200.0, L, clamp_flags=[True])


# ── 곡률 ───────────────────────────────────────────────────


def test_flat_row_has_infinite_radius():
    r = check_fabricability(flat(), 6, 6, 200.0, L)
    assert r.min_curvature_radius_mm == pytest.approx(float("inf"))


def test_tight_curvature_is_reported():
    """한 줄을 V 자로 꺾으면 가운데 반경이 작아진다."""
    h = flat()
    for ix in range(6):
        h[ix] = 100.0 + abs(ix - 2) * 40.0         # 첫 줄만 꺾음
    r = check_fabricability(h, 6, 6, 200.0, L)
    assert r.min_curvature_radius_mm < 1000.0
    assert r.min_curvature_radius_mm > 0.0


def test_three_point_radius_can_never_be_smaller_than_the_pitch():
    """대칭 봉우리의 외접반경은 `(s²+d²)/(2d)` 라 `d = s` 에서 최소값 `s` 를 갖는다.

    즉 **간격 200 mm 격자에서 곡률 반경 200 mm 한계는 아무것도 안 거른다.**
    `types.py` 의 기본값 계열을 그대로 쓰면 이 검사는 항상 통과한다.
    """
    worst = float("inf")
    for d in range(10, 600, 10):
        h = flat()
        h[0], h[1], h[2] = 100.0, 100.0 + d, 100.0
        worst = min(worst, check_fabricability(h, 6, 6, 200.0, L).min_curvature_radius_mm)
    assert worst == pytest.approx(200.0, abs=1.0)      # = 간격
    assert worst >= 200.0


def test_curvature_below_the_bed_derived_limit_is_a_violation():
    """베드에서 내려온 한계(간격 200·허용각 12° → 481 mm)는 실제로 거른다."""
    bed = load_bed_spec(DEFAULT_BED_SPEC_PATH)
    lim = limits_from_bed(bed)
    assert lim.min_curvature_radius_mm == pytest.approx(481.0, abs=1.0)

    h = [bed.actuator.fixed_rise_mm + 100.0] * 36
    h[1] += 120.0                                      # 200 간격에 120 봉우리 → R=283
    r = check_fabricability(h, 6, 6, 200.0, lim)
    assert r.min_curvature_radius_mm < lim.min_curvature_radius_mm
    assert any("곡률" in v for v in r.violations)


# ── 계약 ───────────────────────────────────────────────────


def test_returns_the_declared_dataclass():
    from core.shared.types import FabricabilityCheck

    r = check_fabricability(flat(), 6, 6, 200.0, L)
    assert isinstance(r, FabricabilityCheck)
    assert r.max_pin_step_limit_mm == pytest.approx(L.max_pin_step_mm)


def test_wrong_pin_count_raises():
    with pytest.raises(ValueError):
        check_fabricability(flat(35), 6, 6, 200.0, L)


def test_hemisphere_fixture_is_rejected_upstream_too():
    """T3 가 기계 좌표에서 실패한다면 기하 게이트에서도 실패해야 한다."""
    import json
    import os

    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    with open(os.path.join(repo, "plugin", "fixtures", "T3_hemisphere.json"), encoding="utf-8") as f:
        doc = json.load(f)
    bed = load_bed_spec(DEFAULT_BED_SPEC_PATH)
    r = check_fabricability(
        doc["expected"]["pin_heights"],
        bed.nx,
        bed.ny,
        bed.spacing_mm,
        limits_from_bed(bed),
        clamp_flags=doc["expected"]["clamp_flags"],
    )
    assert not r.is_fabricable
    assert r.max_pin_step_mm > 200.0
    assert r.clamped_pin_count == 20
