# -*- coding: utf-8 -*-
"""**멈춘 뒤에 무엇을 해도 되는가** — 계약이 말하지 않던 자리.

`stop_all` 은 사고를 한 번 막는다. 그런데 그 다음 명령이 같은 사고를 다시
낼 수 있다 — 멈춘 자세를 안다고 믿고 `from_pose` 가 틀린 job 을 보내면
36축이 각자 틀린 거리를 움직인다.

여기 테스트는 전부 **거절이 실제로 일어나는지**를 본다. 거절 코드가 있는
것과 그 거절이 걸리는 것은 다른 일이다.
"""

from __future__ import annotations

import copy
import json

import pytest

from core.machine.export import job_to_json
from core.machine.job import build_job
from core.machine.poses import build_sequence, home_pose, receive_pose
from core.machine.runstate import Machine, RunStateError
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


def doc_for(heights, b=None, **kw):
    b = b or bed()
    return json.loads(job_to_json(build_job(heights, b, created_at="x", **kw)))


def ready_machine(b=None):
    """원점 복귀를 마친 기계."""
    b = b or bed()
    m = Machine(bed=b)
    m.homed()
    return m


# ── 위치를 모르면 안 움직인다 ──────────────────────────────


def test_a_machine_that_was_just_powered_on_refuses_to_move():
    b = bed()
    m = Machine(bed=b)
    assert m.state == "position_unknown"
    with pytest.raises(RunStateError) as e:
        m.accept(doc_for(home_pose(b)))
    assert "원점 복귀" in str(e.value)


def test_homing_is_the_only_way_to_get_the_position_back():
    b = bed()
    m = Machine(bed=b)
    m.homed()
    assert m.state == "ready"
    assert m.pose_mm == home_pose(b)


def test_after_a_fault_the_shipped_bed_forgets_where_it_is():
    """출하 정책이 `require_homing` 이다 — 되읽기가 아니라 **거동**으로 본다."""
    b = bed()
    m = ready_machine(b)
    m.faulted("축 3 추력 초과")
    assert m.position_known is False
    with pytest.raises(RunStateError) as e:
        m.accept(doc_for(home_pose(b)))
    assert "축 3 추력 초과" in str(e.value)


def test_trusting_the_stopped_pose_is_a_different_answer():
    """두 정책이 **갈리는 것까지** 단언한다. 같은 답이면 분기를 안 건드린 것이다."""
    import dataclasses

    b = bed()
    loose = dataclasses.replace(
        b, motion=dataclasses.replace(b.motion, after_fault="trust_stopped_pose")
    )

    strict_m, loose_m = ready_machine(b), ready_machine(loose)
    strict_m.faulted()
    loose_m.faulted()

    assert strict_m.position_known is False
    assert loose_m.position_known is True, "두 정책이 같은 답을 내면 분기가 안 갈린 것이다"

    # 느슨한 쪽은 바로 다음 벌을 받는다.
    assert loose_m.accept(doc_for(home_pose(loose), b=loose)) is not None
    with pytest.raises(RunStateError):
        strict_m.accept(doc_for(home_pose(b)))


# ── 출발 자세 대조 ─────────────────────────────────────────


def test_a_job_that_starts_from_somewhere_else_is_refused():
    """기계는 수축에 있는데 job 은 중간에서 출발한다고 주장한다."""
    b = bed()
    m = ready_machine(b)
    target = [b.actuator.fixed_rise_mm + 200.0] * 36
    doc = doc_for(target, from_pose=receive_pose(b))
    with pytest.raises(RunStateError) as e:
        m.accept(doc)
    assert "출발 자세" in str(e.value)


def test_one_axis_off_by_a_millimetre_is_enough_to_refuse():
    """전 축이 맞고 **한 축만** 틀려도 거절한다 — 그 축만 조용히 어긋난다."""
    b = bed()
    m = ready_machine(b)
    wrong = home_pose(b)
    wrong[17] += 1.0
    doc = doc_for([b.actuator.fixed_rise_mm + 50.0] * 36, from_pose=wrong)
    with pytest.raises(RunStateError) as e:
        m.accept(doc)
    assert "축 17" in str(e.value)


def test_the_tolerance_comes_from_the_spec_not_from_a_round_number():
    """한 칸 + 위치정밀도. 지어낸 숫자가 아니다."""
    b = bed()
    m = ready_machine(b)
    assert m.pose_tolerance_mm == pytest.approx(0.003125 + 0.01, rel=1e-9)

    ok = home_pose(b)
    ok[0] += m.pose_tolerance_mm * 0.9
    m.accept(doc_for([b.actuator.fixed_rise_mm + 50.0] * 36, from_pose=ok))

    over = home_pose(b)
    over[0] += m.pose_tolerance_mm * 1.1
    with pytest.raises(RunStateError):
        m.accept(doc_for([b.actuator.fixed_rise_mm + 50.0] * 36, from_pose=over))


def test_a_job_without_a_from_pose_means_fully_retracted():
    b = bed()
    m = ready_machine(b)
    notes = m.accept(doc_for([b.actuator.fixed_rise_mm + 50.0] * 36))
    assert any("수축" in n for n in notes)

    m.pose_mm = receive_pose(b)
    with pytest.raises(RunStateError):
        m.accept(doc_for([b.actuator.fixed_rise_mm + 50.0] * 36))


# ── 순서 ───────────────────────────────────────────────────


def test_the_forming_pass_cannot_jump_ahead_of_the_receiving_pass():
    """시트가 아직 안 올라왔는데 성형 자세로 가면 안 된다."""
    b = bed()
    m = ready_machine(b)
    passes = build_sequence(b, [b.actuator.fixed_rise_mm + 200.0] * 36, created_at="x")
    forming = json.loads(job_to_json(passes[1]))
    assert forming["pass_index"] == 1
    with pytest.raises(RunStateError) as e:
        m.accept(forming)
    assert "건너뛰" in str(e.value)


def test_the_two_passes_go_through_in_order():
    b = bed()
    m = ready_machine(b)
    for job in build_sequence(b, [b.actuator.fixed_rise_mm + 200.0] * 36, created_at="x"):
        doc = json.loads(job_to_json(job))
        m.started(doc)
        m.finished(doc)
    assert m.last_pass == (m.last_pass[0], 1)
    assert m.state == "ready"


def test_a_fault_sends_the_sequence_back_to_the_start():
    """이상 뒤에 시트가 그대로 올라앉아 있다는 보장이 없다."""
    b = bed()
    m = ready_machine(b)
    passes = build_sequence(b, [b.actuator.fixed_rise_mm + 200.0] * 36, created_at="x")
    receiving = json.loads(job_to_json(passes[0]))
    m.started(receiving)
    m.finished(receiving)
    assert m.last_pass[1] == 0

    m.faulted()
    m.homed()
    with pytest.raises(RunStateError):
        m.accept(json.loads(job_to_json(passes[1])))


# ── 남의 스펙으로 만든 job ─────────────────────────────────


def test_a_job_built_for_another_bed_is_refused():
    """지문이 다르면 축 번호부터 다를 수 있다 — 거울상 패널의 자리다."""
    import dataclasses

    b = bed()
    other = dataclasses.replace(b, origin_corner="x1y1")
    m = ready_machine(b)
    doc = doc_for(home_pose(other), b=other)
    with pytest.raises(RunStateError) as e:
        m.accept(doc)
    assert "다른 베드 스펙" in str(e.value)


def test_a_doc_with_the_wrong_number_of_pins_is_refused():
    b = bed()
    m = ready_machine(b)
    doc = doc_for(home_pose(b))
    doc = copy.deepcopy(doc)
    doc["pin_heights"] = doc["pin_heights"][:-1]
    with pytest.raises(RunStateError) as e:
        m.accept(doc)
    assert "35개" in str(e.value)


# ── 움직이는 중 ────────────────────────────────────────────


def test_a_second_job_cannot_start_while_one_is_moving():
    b = bed()
    m = ready_machine(b)
    doc = doc_for([b.actuator.fixed_rise_mm + 50.0] * 36)
    m.started(doc)
    assert m.state == "moving"
    with pytest.raises(RunStateError) as e:
        m.accept(doc)
    assert "움직이는 중" in str(e.value)


def test_finishing_something_that_never_started_is_refused():
    b = bed()
    m = ready_machine(b)
    with pytest.raises(RunStateError):
        m.finished(doc_for(home_pose(b)))


def test_finishing_moves_the_believed_pose_to_the_target():
    b = bed()
    m = ready_machine(b)
    target = [b.actuator.fixed_rise_mm + 120.0] * 36
    doc = doc_for(target)
    m.started(doc)
    m.finished(doc)
    assert m.pose_mm == pytest.approx(target)
    # 그래서 다음 벌은 거기서 출발한다고 적어야 한다.
    m.accept(doc_for([b.actuator.fixed_rise_mm + 200.0] * 36, from_pose=target))


def test_the_state_dict_says_why_the_position_is_unknown():
    b = bed()
    m = ready_machine(b)
    m.faulted("엔코더 편차")
    d = m.as_dict()
    assert d["state"] == "position_unknown"
    assert "엔코더 편차" in d["lost_because"]
    assert d["after_fault"] == "require_homing"


def test_a_different_panel_in_the_second_pass_warns_but_does_not_refuse():
    """**맞는 입력을 거절하는 검사는 검사가 없는 것보다 나쁘다.**

    `build_sequence` 는 한 패널의 두 벌을 `X_receive`·`X_form` 으로 **다르게**
    이름 짓는다. 이름이 같아야 한다고 했다가는 이 저장소가 만드는 바로 그
    순서를 거절한다. 그래서 이름 차이는 경고로 내리고, 기하의 연속은
    `from_pose` 대조가 본다.
    """
    b = bed()
    m = ready_machine(b)
    first = json.loads(job_to_json(build_sequence(b, [b.actuator.fixed_rise_mm + 200.0] * 36,
                                                  panel_name="A", created_at="x")[0]))
    m.started(first)
    m.finished(first)

    other = json.loads(job_to_json(build_sequence(b, [b.actuator.fixed_rise_mm + 300.0] * 36,
                                                  panel_name="B", created_at="x")[1]))
    notes = m.accept(other)
    assert any("섞였을 수" in n for n in notes)


def test_skipping_the_receiving_pass_says_so_rather_than_talking_about_millimetres():
    """두 검사가 같이 걸릴 때 **먼저 거는 쪽이 사람이 읽는 이유**가 된다."""
    b = bed()
    m = ready_machine(b)
    forming = json.loads(job_to_json(build_sequence(b, [b.actuator.fixed_rise_mm + 200.0] * 36,
                                                    created_at="x")[1]))
    with pytest.raises(RunStateError) as e:
        m.accept(forming)
    assert "건너뛰" in str(e.value)
    assert "mm" not in str(e.value), "자세 차이를 먼저 말하면 원인이 가려진다"
