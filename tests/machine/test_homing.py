# -*- coding: utf-8 -*-
"""원점 복귀 절차 — 매 기동마다 돈다.

파라미터만 있고 절차가 없으면 제어반 쪽이 각자 다르게 만든다. 배선 확인과
같은 방식으로 **스펙에서 절차가 나오게** 한다.
"""

from __future__ import annotations

import json

import pytest

from core.machine.homing import HomingError, homing_plan
from core.machine.spec import DEFAULT_BED_SPEC_PATH, bed_spec_from_dict, load_bed_spec


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


def _raw():
    with open(DEFAULT_BED_SPEC_PATH, encoding="utf-8") as f:
        return json.load(f)


def bed_with(**motion):
    doc = _raw()
    doc["motion"].update(motion)
    return bed_spec_from_dict(doc)


# ── 절차 ────────────────────────────────────────────────────


def test_the_plan_is_four_steps():
    """접근 → 되물림 → 재접근 → 영점 선언."""
    plan = homing_plan(bed())
    assert [s.kind for s in plan.steps] == [
        "approach",
        "backoff",
        "reapproach",
        "set_zero",
    ]


def test_every_step_says_what_to_do_and_how_fast():
    b = bed()
    for step in homing_plan(b).steps:
        assert step.instruction
        if step.kind != "set_zero":
            assert step.speed_mm_s == pytest.approx(b.motion.homing_speed_mm_s)


def test_it_goes_towards_the_retract_end():
    """`stroke = 0` 이 수축단이라는 약속이 절차에 드러나야 한다."""
    plan = homing_plan(bed())
    assert "수축" in plan.steps[0].instruction
    assert plan.direction == "retract"


def test_the_last_step_ties_zero_to_the_spec():
    """영점이 곧 `fixed_rise_mm` 이고, 축마다의 차이가 보정표가 된다."""
    text = homing_plan(bed()).steps[-1].instruction
    assert "fixed_rise_mm" in text
    assert "보정표" in text


def test_backoff_distance_comes_from_the_spec():
    plan = homing_plan(bed_with(homing_backoff_mm=5.0))
    backoff = [s for s in plan.steps if s.kind == "backoff"][0]
    assert backoff.distance_mm == pytest.approx(5.0)


def test_the_first_approach_covers_the_whole_stroke():
    """핀이 어디 있는지 모르므로 최악은 전 스트로크다."""
    b = bed()
    assert homing_plan(b).steps[0].distance_mm == pytest.approx(b.actuator.stroke_max_mm)


# ── 시간 ────────────────────────────────────────────────────


def test_worst_case_time_is_stroke_plus_two_backoffs():
    b = bed()
    v = b.motion.homing_speed_mm_s
    expect = (b.actuator.stroke_max_mm + 2 * b.motion.homing_backoff_mm) / v
    assert homing_plan(b).worst_case_s == pytest.approx(expect, rel=1e-9)


def test_slower_homing_takes_longer():
    fast = homing_plan(bed_with(homing_speed_ratio=0.5)).worst_case_s
    slow = homing_plan(bed_with(homing_speed_ratio=0.1)).worst_case_s
    assert slow > fast


def test_homing_is_slower_than_a_full_stroke_run():
    """정격의 1/4 로 가므로 원점 복귀가 공정 한 벌보다 오래 걸린다 — 알고 있어야 한다."""
    b = bed()
    run = b.actuator.stroke_max_mm / b.actuator.effective_speed_mm_s
    assert homing_plan(b).worst_case_s > run * 3


# ── 순서 ────────────────────────────────────────────────────


def test_all_at_once_is_one_group_of_every_axis():
    assert homing_plan(bed()).groups == [list(range(36))]


def test_row_by_row_splits_into_grid_rows():
    b = bed_with(homing_order="row_by_row")
    plan = homing_plan(b)
    assert len(plan.groups) == b.ny
    assert sorted(a for g in plan.groups for a in g) == list(range(36))


def test_one_at_a_time_is_thirty_six_groups():
    assert len(homing_plan(bed_with(homing_order="one_at_a_time")).groups) == 36


def test_serial_orders_multiply_the_time():
    b = bed()
    once = homing_plan(b).total_s
    rows = homing_plan(bed_with(homing_order="row_by_row")).total_s
    assert rows == pytest.approx(once * b.ny)


def test_groups_follow_the_bed_addressing_not_axis_ranges():
    """행 단위는 **격자 행**이지 축 번호 구간이 아니다."""
    doc = _raw()
    doc["motion"]["homing_order"] = "row_by_row"
    plain = homing_plan(bed_spec_from_dict(doc)).groups
    doc["origin_corner"] = "x1y0"
    mirrored = homing_plan(bed_spec_from_dict(doc)).groups
    assert mirrored != plain
    assert sorted(a for g in mirrored for a in g) == list(range(36))


# ── 거부 ────────────────────────────────────────────────────


def test_zero_homing_speed_is_refused():
    doc = _raw()
    doc["actuator"].pop("rated_speed_mm_s")
    doc["actuator"].pop("max_rpm")
    for key in ("actuator.rated_speed_mm_s", "actuator.max_rpm"):
        doc["_sources"].pop(key, None)
        doc["_notes"].pop(key, None)
    with pytest.raises(HomingError):
        homing_plan(bed_spec_from_dict(doc))
