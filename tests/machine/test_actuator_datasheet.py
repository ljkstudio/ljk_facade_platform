# -*- coding: utf-8 -*-
"""카탈로그에서 온 제원 — 추력·속도·정밀도·앞단 관절.

출처: DGR 견적서 DGR-TM20260521 / DGR-TM20260513 (Shenzhen DGR Electric
Cylinder Technology Co., Ltd), 조립도 `DGRHT63-T5-L300-I-S20-F5-N86HB250-156B`.
"""

from __future__ import annotations

import pytest

from core.machine.job import build_job
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec
from tests.machine.test_job import bed


def amv1():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


# ── 스펙이 카탈로그를 담는가 ────────────────────────────────


def test_stroke_lead_and_step_angle_are_datasheet_now():
    spec = amv1()
    assert spec.source_of("actuator.stroke_max_mm") == "datasheet"
    assert spec.source_of("actuator.lead_mm") == "datasheet"
    assert spec.source_of("actuator.steps_per_rev") == "datasheet"
    assert spec.actuator.stroke_max_mm == pytest.approx(400.0)
    assert spec.actuator.lead_mm == pytest.approx(5.0)
    assert spec.actuator.steps_per_rev == 200


def test_thrust_speed_and_accuracy_came_from_the_quotation():
    a = amv1().actuator
    assert a.rated_thrust_n == pytest.approx(5000.0)
    assert a.rated_speed_mm_s == pytest.approx(20.0)
    assert a.position_accuracy_mm == pytest.approx(0.01)
    assert a.max_rpm == pytest.approx(500.0)


def test_front_joint_is_a_fork_hinge_not_a_ball():
    """U자 포크 힌지는 한 축으로만 돈다. 볼조인트가 아니다."""
    assert amv1().actuator.front_joint == "fork_hinge"


def test_optional_datasheet_fields_may_be_absent(tmp_path):
    """예전 스펙 파일도 계속 읽혀야 한다 — 없으면 0 이고 검사가 그것을 안다."""
    import json

    from core.machine.spec import load_bed_spec as load

    doc = json.loads(open(DEFAULT_BED_SPEC_PATH, encoding="utf-8").read())
    for k in ("rated_thrust_n", "rated_speed_mm_s", "max_rpm", "position_accuracy_mm", "front_joint"):
        doc["actuator"].pop(k, None)
    doc["_sources"] = {}
    doc["_notes"] = {}
    p = tmp_path / "old.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    spec = load(str(p))
    assert spec.actuator.rated_thrust_n == 0.0
    assert spec.actuator.front_joint == "unknown"


def test_zero_is_rejected_when_the_field_is_present(tmp_path):
    import json

    from core.machine.spec import SpecError, load_bed_spec as load

    doc = json.loads(open(DEFAULT_BED_SPEC_PATH, encoding="utf-8").read())
    doc["actuator"]["rated_thrust_n"] = 0.0
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(SpecError):
        load(str(p))


# ── 속도가 사이클 타임이 된다 ───────────────────────────────


def test_move_time_comes_from_the_longest_travel():
    """전 축이 동시에 움직이므로 가장 먼 축이 시간을 정한다.

    사다리꼴 구간에서는 `T = d/v + v/a` 다 — 가감속이 더하는 시간은 거리와
    무관하게 `v/a` 하나다(여기서는 0.5 s).
    """
    spec = amv1()
    job = build_job([31.5] * 35 + [231.5], spec)     # 한 축만 200 mm
    mv = job.checks.move
    assert mv.max_travel_mm == pytest.approx(200.0)
    assert mv.speed_mm_s == pytest.approx(20.0)
    assert mv.constant_velocity_s == pytest.approx(10.0)
    assert mv.seconds == pytest.approx(10.0 + 20.0 / mv.accel_mm_s2)
    assert mv.seconds == pytest.approx(10.5)
    assert mv.slowest_axis == 35


def test_rpm_limit_can_govern_instead_of_rated_speed():
    """리드 5 mm 에 500 rpm 이면 41.7 mm/s — 정격 20 이 더 낮으므로 20 이 이긴다."""
    spec = amv1()
    assert spec.actuator.effective_speed_mm_s == pytest.approx(20.0)
    slow = bed(a_lead_mm=1.0)                        # 1 mm 리드, rpm 한계 없음
    assert slow.actuator.effective_speed_mm_s == 0.0  # 속도 정보가 없으면 0


def test_move_time_is_absent_when_speed_is_unknown():
    job = build_job([150.0] * 4, bed())
    assert job.checks.move.seconds == 0.0
    assert job.checks.move.speed_mm_s == 0.0


# ── 앞단 관절이 기울기 검사의 뜻을 바꾼다 ───────────────────


def test_fork_hinge_earns_a_warning_on_the_tilt_check():
    """포크 힌지는 두 축으로 못 기운다 — 등방 허용각을 그대로 믿으면 안 된다."""
    job = build_job([31.5] * 36, amv1())
    assert any("포크 힌지" in w or "fork_hinge" in w for w in job.warnings)


def test_ball_joint_gets_no_such_warning(tmp_path):
    import json

    doc = json.loads(open(DEFAULT_BED_SPEC_PATH, encoding="utf-8").read())
    doc["actuator"]["front_joint"] = "ball"
    p = tmp_path / "ball.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    job = build_job([31.5] * 36, load_bed_spec(str(p)))
    assert not any("포크 힌지" in w for w in job.warnings)


# ── 오차 예산 ───────────────────────────────────────────────


def test_position_accuracy_dwarfs_the_microstep_quantisation():
    """분해능이 아니라 위치정밀도(±0.01)가 오차 예산이다."""
    job = build_job([200.0] * 36, amv1())
    q = job.checks.quantization
    assert q.position_accuracy_mm == pytest.approx(0.01)
    assert q.max_abs_err_mm < q.position_accuracy_mm
    assert q.dominant == "position_accuracy"
