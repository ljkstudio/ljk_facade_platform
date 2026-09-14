# -*- coding: utf-8 -*-
"""핀 높이 → 스트로크 → 스텝. 기하량과 기계량의 분리."""

from __future__ import annotations

import pytest

from core.machine.calibration import Calibration, identity_calibration
from core.machine.job import JobError, build_job
from core.machine.spec import ActuatorSpec, BedSpec


def bed(nx=2, ny=2, **kw):
    a = dict(
        model="M",
        stroke_max_mm=400.0,
        fixed_rise_mm=100.0,
        lead_mm=8.0,
        steps_per_rev=200,
        microsteps=1,
        gear_ratio=1.0,
        max_tilt_deg=12.0,
    )
    a.update({k[2:]: v for k, v in kw.items() if k.startswith("a_")})
    b = dict(
        name="T",
        nx=nx,
        ny=ny,
        spacing_mm=200.0,
        max_neighbor_delta_mm=60.0,
        origin_corner="x0y0",
        axis_order="row_major",
    )
    b.update({k: v for k, v in kw.items() if not k.startswith("a_")})
    return BedSpec(actuator=ActuatorSpec(**a), **b)


# ── 사슬 ────────────────────────────────────────────────────


def test_stroke_is_pin_height_minus_fixed_rise():
    """pin_height 는 기하량이고 stroke 는 기계량이다. 둘은 fixed_rise 만큼 다르다."""
    job = build_job([150.0] * 4, bed())
    assert all(c.stroke_mm == pytest.approx(50.0) for c in job.commands)


def test_zero_offset_is_subtracted_per_axis():
    cal = Calibration(bed_name="T", zero_offset_mm={0: 2.0, 3: -1.5})
    job = build_job([150.0] * 4, bed(), calibration=cal)
    by_axis = {c.axis: c for c in job.commands}
    assert by_axis[0].stroke_mm == pytest.approx(48.0)
    assert by_axis[1].stroke_mm == pytest.approx(50.0)
    assert by_axis[3].stroke_mm == pytest.approx(51.5)


def test_steps_are_rounded_and_achieved_height_reported():
    """mm_per_step = 8/200 = 0.04. 50.03 은 정확히 안 떨어진다."""
    job = build_job([150.03] * 4, bed())
    c = job.commands[0]
    assert c.steps == 1251                      # round(50.03 / 0.04) = 1250.75 → 1251
    assert c.achieved_stroke_mm == pytest.approx(50.04)
    assert c.achieved_pin_height_mm == pytest.approx(150.04)
    assert c.error_mm == pytest.approx(0.01)


def test_error_is_signed_so_direction_is_readable():
    job = build_job([150.01] * 4, bed())
    assert job.commands[0].error_mm < 0          # 내림되어 목표보다 낮다


def test_zero_offset_does_not_leak_into_achieved_height():
    """보정은 명령을 바꾸지 그 축이 실제 도달하는 높이를 바꾸지 않는다."""
    cal = Calibration(bed_name="T", zero_offset_mm={0: 2.0})
    job = build_job([150.0] * 4, bed(), calibration=cal)
    a0 = [c for c in job.commands if c.axis == 0][0]
    assert a0.stroke_mm == pytest.approx(48.0)
    assert a0.achieved_pin_height_mm == pytest.approx(150.0)


# ── 순서 ────────────────────────────────────────────────────


def test_grid_order_and_axis_order_are_different_things():
    """기하가 내놓는 순서와 배선 순서는 별개다. 섞으면 거울상이 나온다."""
    heights = [100.0, 110.0, 120.0, 130.0]       # 격자 (0,0) (1,0) (0,1) (1,1)
    job = build_job(heights, bed(origin_corner="x1y0"))
    by_cell = {(c.ix, c.iy): c for c in job.commands}
    assert by_cell[(0, 0)].pin_height_mm == pytest.approx(100.0)
    assert by_cell[(1, 0)].pin_height_mm == pytest.approx(110.0)
    # 그런데 축 번호는 뒤집혀 있다
    assert by_cell[(1, 0)].axis == 0
    assert by_cell[(0, 0)].axis == 1


def test_commands_come_out_in_axis_order():
    job = build_job([100.0, 110.0, 120.0, 130.0], bed(origin_corner="x1y0"))
    assert [c.axis for c in job.commands] == [0, 1, 2, 3]


def test_column_major_grid_input_is_accepted():
    """입력이 열 우선으로 들어오는 경우도 있다 — 가정하지 않고 받는다."""
    job = build_job([100.0, 120.0, 110.0, 130.0], bed(), grid_order="column_major")
    by_cell = {(c.ix, c.iy): c for c in job.commands}
    assert by_cell[(0, 0)].pin_height_mm == pytest.approx(100.0)
    assert by_cell[(0, 1)].pin_height_mm == pytest.approx(120.0)
    assert by_cell[(1, 0)].pin_height_mm == pytest.approx(110.0)


# ── 거부 ────────────────────────────────────────────────────


def test_wrong_count_is_an_error():
    with pytest.raises(JobError):
        build_job([100.0] * 3, bed())


def test_non_finite_height_is_an_error():
    with pytest.raises(JobError):
        build_job([100.0, float("nan"), 100.0, 100.0], bed())


def test_calibration_for_another_bed_is_an_error():
    cal = Calibration(bed_name="OTHER", zero_offset_mm={})
    with pytest.raises(JobError):
        build_job([150.0] * 4, bed(), calibration=cal)


def test_calibration_axis_out_of_range_is_an_error():
    cal = Calibration(bed_name="T", zero_offset_mm={99: 1.0})
    with pytest.raises(JobError):
        build_job([150.0] * 4, bed(), calibration=cal)


# ── 산출물 ──────────────────────────────────────────────────


def test_job_is_not_release_when_spec_has_assumptions():
    job = build_job([150.0] * 4, bed())
    assert not job.release
    assert any("assumed" in w or "미검증" in w for w in job.warnings)


def test_job_hash_covers_heights_spec_and_calibration():
    b = bed()
    h = [150.0] * 4
    base = build_job(h, b).job_hash
    assert build_job([150.0, 150.0, 150.0, 151.0], b).job_hash != base
    assert build_job(h, bed(spacing_mm=201.0)).job_hash != base
    cal = Calibration(bed_name="T", zero_offset_mm={0: 0.5})
    assert build_job(h, b, calibration=cal).job_hash != base


def test_identity_calibration_is_a_noop():
    b = bed()
    a = build_job([150.0] * 4, b).job_hash
    c = build_job([150.0] * 4, b, calibration=identity_calibration("T")).job_hash
    assert a == c
