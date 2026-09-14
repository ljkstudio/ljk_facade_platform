# -*- coding: utf-8 -*-
"""검사 넷. 판정이 아니라 여유를 돌려준다."""

from __future__ import annotations

import math

import pytest

from core.machine.job import build_job
from tests.machine.test_job import bed


def _checks(heights, **kw):
    return build_job(heights, bed(**kw)).checks


# ── 스트로크 범위 ───────────────────────────────────────────


def test_stroke_margin_is_distance_to_the_nearer_end():
    ch = _checks([150.0] * 4)                    # stroke 50, 범위 0..400
    assert ch.stroke.min_margin_mm == pytest.approx(50.0)
    assert ch.stroke.worst_axis == 0
    assert ch.stroke.violations == []


def test_stroke_above_max_is_reported_with_the_overshoot():
    ch = _checks([150.0, 150.0, 150.0, 560.0])   # stroke 460 > 400
    assert ch.stroke.min_margin_mm == pytest.approx(-60.0)
    assert len(ch.stroke.violations) == 1
    v = ch.stroke.violations[0]
    assert v.axis == 3 and v.over_mm == pytest.approx(60.0) and v.end == "max"


def test_stroke_below_zero_is_reported():
    """곡면이 베드 고정높이보다 아래면 액추에이터가 내려갈 수 없다."""
    ch = _checks([150.0, 150.0, 150.0, 80.0])    # stroke -20
    assert ch.stroke.violations[0].end == "min"
    assert ch.stroke.violations[0].over_mm == pytest.approx(20.0)


def test_clamping_is_not_silent():
    """클램프는 값을 고치는 것이지 문제를 없애는 것이 아니다."""
    job = build_job([150.0, 150.0, 150.0, 560.0], bed(), clamp=True)
    a3 = [c for c in job.commands if c.axis == 3][0]
    assert a3.stroke_mm == pytest.approx(400.0)
    assert a3.clamped is True
    assert a3.error_mm == pytest.approx(-60.0, abs=0.05)
    assert any("클램프" in w for w in job.warnings)


# ── 이웃 단차 ───────────────────────────────────────────────


def test_neighbor_delta_uses_four_neighbours_only():
    # (0,0)=100 (1,0)=100 (0,1)=100 (1,1)=140 → 이웃 단차 40, 대각 40 은 안 본다
    ch = _checks([100.0, 100.0, 100.0, 140.0])
    assert ch.neighbor.max_delta_mm == pytest.approx(40.0)
    assert ch.neighbor.margin_mm == pytest.approx(20.0)      # 한계 60
    assert ch.neighbor.violations == []


def test_neighbor_delta_violation_names_both_axes():
    ch = _checks([100.0, 100.0, 100.0, 200.0])   # 단차 100 > 60
    assert ch.neighbor.margin_mm == pytest.approx(-40.0)
    v = ch.neighbor.violations[0]
    assert {v.axis_a, v.axis_b} == {1, 3} or {v.axis_a, v.axis_b} == {2, 3}
    assert v.delta_mm == pytest.approx(100.0)


def test_flat_bed_has_zero_delta():
    ch = _checks([150.0] * 4)
    assert ch.neighbor.max_delta_mm == pytest.approx(0.0)


# ── 캡 기울기 ───────────────────────────────────────────────


def test_tilt_is_the_angle_of_the_neighbour_step_over_spacing():
    ch = _checks([100.0, 100.0, 100.0, 140.0])   # 40 mm / 200 mm
    expect = math.degrees(math.atan2(40.0, 200.0))
    assert ch.tilt.max_tilt_deg == pytest.approx(expect)
    assert ch.tilt.margin_deg == pytest.approx(12.0 - expect)


def test_tilt_can_fail_while_neighbour_step_passes():
    """단차 한계와 기울기 한계는 서로 다른 제약이다 — 간격이 좁으면 갈린다."""
    ch = _checks([100.0, 100.0, 100.0, 140.0], spacing_mm=100.0)
    assert ch.neighbor.violations == []           # 40 < 60
    assert ch.tilt.violations                     # atan(40/100)=21.8deg > 12


# ── 양자화 ──────────────────────────────────────────────────


def test_quantization_error_is_bounded_by_half_a_step():
    ch = _checks([150.03, 150.017, 149.99, 150.0])
    assert ch.quantization.max_abs_err_mm <= 0.04 / 2 + 1e-9
    assert ch.quantization.step_mm == pytest.approx(0.04)


def test_coarse_resolution_shows_up_as_a_bigger_error():
    fine = _checks([150.03] * 4)
    coarse = _checks([150.03] * 4, a_lead_mm=40.0)   # 0.2 mm/step
    assert coarse.quantization.max_abs_err_mm > fine.quantization.max_abs_err_mm


# ── 종합 ────────────────────────────────────────────────────


def test_ok_is_true_only_when_nothing_violates():
    assert _checks([150.0] * 4).ok
    assert not _checks([150.0, 150.0, 150.0, 560.0]).ok


def test_summary_lines_name_the_numbers():
    text = _checks([100.0, 100.0, 100.0, 140.0]).summary()
    assert "40.0" in text
    assert "mm" in text
