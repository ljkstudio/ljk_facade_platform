# -*- coding: utf-8 -*-
"""공정 자세와 순서 — 받는 자세 → 성형 자세.

가열된 시트를 핀 위에 올리려면 핀이 **평평해야** 한다. 그 자세가 GH·Core
어디에도 없었다(J-018 미해결 5). 여기가 그것이고, 예약해 두었던
`pass_index` 가 여기서 처음 쓰인다.
"""

from __future__ import annotations

import pytest

from core.machine.poses import (
    PoseError,
    build_sequence,
    home_pose,
    receive_pose,
    transition,
)
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


# ── 자세 ────────────────────────────────────────────────────


def test_home_pose_is_fully_retracted():
    b = bed()
    h = home_pose(b)
    assert len(h) == 36
    assert all(v == pytest.approx(b.actuator.fixed_rise_mm) for v in h)


def test_receive_pose_defaults_to_mid_stroke():
    """중간 스트로크면 어느 쪽으로든 같은 거리를 갈 수 있다."""
    b = bed()
    h = receive_pose(b)
    expect = b.actuator.fixed_rise_mm + b.actuator.stroke_max_mm / 2.0
    assert all(v == pytest.approx(expect) for v in h)


def test_receive_pose_takes_an_explicit_height():
    h = receive_pose(bed(), height_mm=200.0)
    assert all(v == pytest.approx(200.0) for v in h)


def test_receive_pose_outside_the_band_is_refused():
    """도달 못 하는 높이를 자세로 주면 조용히 클램프하지 않고 거부한다."""
    with pytest.raises(PoseError):
        receive_pose(bed(), height_mm=10.0)      # fixed_rise 31.5 아래
    with pytest.raises(PoseError):
        receive_pose(bed(), height_mm=999.0)


def test_receive_pose_is_flat_so_the_gate_passes_it():
    from core.geometry.fabricability import check_fabricability, limits_from_bed

    b = bed()
    r = check_fabricability(receive_pose(b), b.nx, b.ny, b.spacing_mm, limits_from_bed(b))
    assert r.is_fabricable
    assert r.max_pin_step_mm == pytest.approx(0.0)


# ── 전이 ────────────────────────────────────────────────────


def test_transition_reports_per_axis_travel_and_direction():
    b = bed()
    start = receive_pose(b, height_mm=200.0)
    end = list(start)
    end[0] += 50.0
    end[1] -= 30.0
    t = transition(b, start, end)
    assert t.travel_mm[0] == pytest.approx(50.0)
    assert t.travel_mm[1] == pytest.approx(30.0)
    assert t.max_travel_mm == pytest.approx(50.0)
    assert t.rising == 1 and t.falling == 1 and t.holding == 34


def test_transition_time_uses_the_longest_axis():
    """36축이 동시에 움직인다 — 합이 아니라 최댓값이다."""
    b = bed()
    start = receive_pose(b, height_mm=200.0)
    end = [v + 100.0 for v in start]
    t = transition(b, start, end)
    assert t.seconds == pytest.approx(100.0 / b.actuator.effective_speed_mm_s)


def test_transition_refuses_mismatched_lengths():
    b = bed()
    with pytest.raises(PoseError):
        transition(b, home_pose(b), [0.0] * 35)


# ── 순서 ────────────────────────────────────────────────────


def test_sequence_is_receive_then_form_and_pass_index_counts():
    b = bed()
    panel = [200.0 + (i % 5) * 10.0 for i in range(36)]
    jobs = build_sequence(b, panel, receive_height_mm=200.0)
    assert [j.pass_index for j in jobs] == [0, 1]
    assert jobs[0].panel_name.endswith("receive")
    assert jobs[1].panel_name.endswith("form")


def test_sequence_first_pass_is_flat_at_the_receive_height():
    b = bed()
    jobs = build_sequence(b, [250.0] * 36, receive_height_mm=200.0)
    heights = sorted({round(c.pin_height_mm, 6) for c in jobs[0].commands})
    assert heights == [pytest.approx(200.0)]


def test_sequence_second_pass_is_the_panel():
    b = bed()
    panel = [200.0 + i for i in range(36)]
    jobs = build_sequence(b, panel, receive_height_mm=200.0)
    by_axis = {c.axis: c.pin_height_mm for c in jobs[1].commands}
    assert by_axis[0] == pytest.approx(200.0)
    assert by_axis[35] == pytest.approx(235.0)


def test_sequence_jobs_have_different_hashes():
    b = bed()
    jobs = build_sequence(b, [300.0] * 36, receive_height_mm=200.0)
    assert jobs[0].job_hash != jobs[1].job_hash


def test_sequence_carries_the_forming_transition_time():
    b = bed()
    panel = [200.0] * 35 + [300.0]
    jobs = build_sequence(b, panel, receive_height_mm=200.0)
    # 두 번째 pass 는 받는 자세에서 출발하므로 이동량이 100 이다
    assert jobs[1].from_pose_mm is not None
    mv = jobs[1].checks.move
    assert mv.max_travel_mm == pytest.approx(100.0)
    assert mv.constant_velocity_s == pytest.approx(5.0)
    assert mv.seconds == pytest.approx(5.0 + 20.0 / mv.accel_mm_s2)   # 가감속 0.5 s


def test_first_pass_travels_from_home():
    b = bed()
    jobs = build_sequence(b, [200.0] * 36, receive_height_mm=200.0)
    assert jobs[0].checks.move.max_travel_mm == pytest.approx(200.0 - b.actuator.fixed_rise_mm)
