# -*- coding: utf-8 -*-
"""`motion` 블록 — 홈잉·가감속·이상 시 거동.

정해 두지 않으면 실물에서 사고가 나는 셋이다. 값을 지어내는 대신
**파라미터로 빼고 기본값에 근거를 단다.** 안전 거동은 보수적인 쪽이 기본이고
다른 선택은 명시해야 한다.
"""

from __future__ import annotations

import json

import pytest

from core.machine.spec import (
    FAULT_RESPONSES,
    HOMING_ORDERS,
    RELEASE_SOURCES,
    SOURCE_WORDS,
    DEFAULT_BED_SPEC_PATH,
    SpecError,
    load_bed_spec,
)


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


def _doc(**motion):
    doc = json.loads(open(DEFAULT_BED_SPEC_PATH, encoding="utf-8").read())
    doc["motion"].update(motion)
    return doc


def _write(tmp_path, doc):
    p = tmp_path / "bed.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    return str(p)


# ── 안전 기본값 ─────────────────────────────────────────────


def test_fault_response_defaults_to_stopping_everything():
    """한 축이 멈췄는데 나머지가 가면 몰드가 뒤틀린다."""
    assert bed().motion.fault_response == "stop_all"


def test_stop_all_is_the_first_choice_listed():
    assert FAULT_RESPONSES[0] == "stop_all"


def test_other_fault_responses_must_be_named_explicitly(tmp_path):
    b = load_bed_spec(_write(tmp_path, _doc(fault_response="continue_all")))
    assert b.motion.fault_response == "continue_all"


def test_an_unknown_fault_response_is_refused(tmp_path):
    with pytest.raises(SpecError):
        load_bed_spec(_write(tmp_path, _doc(fault_response="keep_going_probably")))


# ── 홈잉 ───────────────────────────────────────────────────


def test_homing_is_a_ratio_of_rated_speed_not_an_invented_number():
    """정격이 바뀌어도 뜻이 유지되는 형태로 둔다."""
    b = bed()
    assert 0.0 < b.motion.homing_speed_ratio <= 1.0
    assert b.motion.homing_speed_mm_s == pytest.approx(
        b.actuator.effective_speed_mm_s * b.motion.homing_speed_ratio
    )


def test_homing_order_defaults_to_all_at_once():
    assert bed().motion.homing_order == "all_at_once"
    assert "all_at_once" in HOMING_ORDERS


def test_homing_ratio_above_one_is_refused(tmp_path):
    with pytest.raises(SpecError):
        load_bed_spec(_write(tmp_path, _doc(homing_speed_ratio=1.5)))


def test_homing_backoff_is_declared():
    assert bed().motion.homing_backoff_mm > 0.0


# ── 가감속 ─────────────────────────────────────────────────


def test_accel_is_declared_as_a_time_to_reach_rated_speed():
    """가속도를 직접 적으면 정격이 바뀔 때 뜻이 흔들린다."""
    b = bed()
    assert b.motion.accel_time_s > 0.0
    assert b.motion.accel_mm_s2 == pytest.approx(
        b.actuator.effective_speed_mm_s / b.motion.accel_time_s
    )


def test_accel_can_be_declared_unknown(tmp_path):
    """모르면 0 이고, 그때는 등속으로 본다 — 지어내지 않는다."""
    doc = _doc()
    doc["motion"]["accel_time_s"] = None
    b = load_bed_spec(_write(tmp_path, doc))
    assert b.motion.accel_time_s == 0.0
    assert b.motion.accel_mm_s2 == 0.0


# ── 출처 ───────────────────────────────────────────────────


def test_policy_is_a_source_word():
    """안전 거동은 측정 대상이 아니다 — assumed 로 두면 영원히 미검증이다."""
    assert "policy" in SOURCE_WORDS
    assert "policy" in RELEASE_SOURCES


def test_the_safety_policy_is_declared_as_policy_not_assumed():
    b = bed()
    assert b.source_of("motion.fault_response") == "policy"
    assert "motion.fault_response" not in b.unverified_fields()


def test_the_unknown_numbers_are_still_assumed():
    b = bed()
    assert b.source_of("motion.accel_time_s") == "assumed"
    assert "motion.accel_time_s" in b.unverified_fields()


def test_every_motion_field_carries_a_note():
    b = bed()
    for field_name in b.spec_fields():
        if field_name.startswith("motion."):
            assert b.note_of(field_name), field_name


def test_motion_is_in_the_fingerprint(tmp_path):
    a = bed().fingerprint()
    other = load_bed_spec(_write(tmp_path, _doc(fault_response="continue_all")))
    assert other.fingerprint() != a


def test_motion_reaches_the_job_document():
    from core.machine.job import build_job

    d = build_job([200.0] * 36, bed()).as_dict()
    assert d["bed"]["motion"]["fault_response"] == "stop_all"
    assert d["bed"]["motion"]["accel_mm_s2"] >= 0.0


def test_an_old_spec_without_motion_still_loads(tmp_path):
    doc = json.loads(open(DEFAULT_BED_SPEC_PATH, encoding="utf-8").read())
    doc.pop("motion")
    doc["_sources"] = {}
    doc["_notes"] = {}
    b = load_bed_spec(_write(tmp_path, doc))
    assert b.motion.fault_response == "stop_all"     # 보수적 기본값으로 떨어진다
