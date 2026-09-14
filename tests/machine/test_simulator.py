# -*- coding: utf-8 -*-
"""참조 소비자 — **job 문서만 읽고** 36축을 돌려 본다.

형식 명세(`docs/job-format-v1.md`)가 충분한지 확인하는 방법은 하나다:
그 문서만 보고 장비를 움직여 보는 것. 시뮬레이터는 `BedSpec` 객체도
`core.machine.job` 도 쓰지 않는다 — **dict 하나만 받는다.** 그래서 부족한
항목이 현장이 아니라 여기서 드러난다.
"""

from __future__ import annotations

import json

import pytest

from core.machine.export import job_to_json
from core.machine.job import build_job
from core.machine.poses import build_sequence, home_pose
from core.machine.simulator import MissingInformation, simulate_job
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


def doc(heights=None, **kw):
    b = bed()
    heights = heights if heights is not None else [200.0] * 36
    return json.loads(job_to_json(build_job(heights, b, created_at="x", **kw)))


# ── 문서만으로 돈다 ─────────────────────────────────────────


def test_simulator_takes_only_a_dict():
    """우리 자료형을 안 쓴다 — 남이 다른 언어로 다시 쓸 수 있어야 한다."""
    r = simulate_job(doc())
    assert r.ok
    assert r.axes == 36


def test_final_positions_match_what_the_job_promised():
    d = doc([200.0 + (i % 6) * 11.0 for i in range(36)])
    r = simulate_job(d)
    for row in d["commands"]:
        got = r.final_pin_top_mm[row["axis"]]
        assert got == pytest.approx(row["achieved_pin_height_mm"], abs=1e-6)


def test_move_time_matches_the_declared_check():
    """가장 오래 걸리는 축이 시간을 정한다 — 시뮬레이터와 검사가 같은 답을 내야 한다."""
    b = bed()
    d = doc([b.actuator.fixed_rise_mm + 200.0] * 36)
    r = simulate_job(d)
    declared = build_job([b.actuator.fixed_rise_mm + 200.0] * 36, b).checks.move
    assert r.seconds == pytest.approx(declared.seconds, rel=1e-9)


def test_starts_from_the_declared_pose_not_from_zero():
    b = bed()
    jobs = build_sequence(b, [250.0] * 36, receive_height_mm=200.0)
    d = json.loads(job_to_json(jobs[1]))
    r = simulate_job(d)
    # 200 → 250 이므로 50 mm 만 간다. 수축에서 출발했다면 218.5 였다.
    assert r.max_travel_mm == pytest.approx(50.0, abs=1e-6)


def test_first_pass_starts_retracted():
    b = bed()
    jobs = build_sequence(b, [250.0] * 36, receive_height_mm=200.0)
    r = simulate_job(json.loads(job_to_json(jobs[0])))
    assert r.max_travel_mm == pytest.approx(200.0 - b.actuator.fixed_rise_mm, abs=1e-6)


# ── 실행 중에 무엇이 일어나는가 ────────────────────────────


def test_monotonicity_holds_when_actually_executed():
    """DECISION-02 의 증명을 실행으로 확인한다 — 경로 최댓값이 끝점 최댓값과 같다."""
    import random

    rng = random.Random(7)
    b = bed()
    lo = b.actuator.fixed_rise_mm
    d = doc([lo + rng.uniform(0.0, 380.0) for _ in range(36)])
    r = simulate_job(d, samples=400)
    assert r.path_max_neighbor_mm == pytest.approx(r.endpoint_max_neighbor_mm, abs=1e-6)


def test_a_neighbour_violation_is_reported_as_an_event():
    b = bed()
    lo = b.actuator.fixed_rise_mm
    heights = [lo + 10.0] * 36
    heights[0] = lo + 300.0                     # 이웃과 290 차이
    r = simulate_job(doc(heights))
    assert not r.ok
    assert any(e.kind == "neighbor_over" for e in r.events)
    assert any("0" in e.detail for e in r.events)


def test_an_out_of_band_from_pose_is_caught_by_the_simulator():
    """검증기는 `from_pose` 의 범위를 안 본다 — 시뮬레이터가 잡는 구멍이다."""
    b = bed()
    jobs = build_sequence(b, [250.0] * 36, receive_height_mm=200.0)
    d = json.loads(job_to_json(jobs[1]))
    d["from_pose"][0] = b.actuator.fixed_rise_mm + b.actuator.stroke_max_mm + 80.0
    d["job_hash"] = __import__("core.machine.validate", fromlist=["x"]).recompute_job_hash(d)
    r = simulate_job(d)
    assert any(e.kind == "limit_over" for e in r.events)
    assert not r.ok


def test_events_carry_the_time_they_happened():
    b = bed()
    lo = b.actuator.fixed_rise_mm
    heights = [lo + 10.0] * 36
    heights[0] = lo + 300.0
    r = simulate_job(doc(heights))
    over = [e for e in r.events if e.kind == "neighbor_over"][0]
    assert over.at_s >= 0.0
    assert over.at_s <= r.seconds + 1e-9


# ── 형식에 빠진 것이 있으면 말한다 ─────────────────────────


def test_missing_speed_is_reported_not_guessed():
    """속도 제원이 없으면 시간을 못 잰다 — 지어내지 않는다."""
    d = doc()
    a = d["bed"]["actuator"]
    a["effective_speed_mm_s"] = 0.0
    a.pop("rated_speed_mm_s", None)
    a.pop("max_rpm", None)
    d["bed"]["sources"].pop("actuator.rated_speed_mm_s", None)
    d["bed"]["sources"].pop("actuator.max_rpm", None)
    d["bed"]["notes"].pop("actuator.rated_speed_mm_s", None)
    d["bed"]["notes"].pop("actuator.max_rpm", None)
    from core.machine.validate import recompute_job_hash

    d["job_hash"] = recompute_job_hash(d)
    with pytest.raises(MissingInformation) as exc:
        simulate_job(d)
    assert "속도" in str(exc.value)


def test_a_broken_document_is_refused_before_simulating():
    d = doc()
    d["commands"][0]["steps"] += 3
    with pytest.raises(MissingInformation) as exc:
        simulate_job(d)
    assert "검증" in str(exc.value)


def test_unknown_format_is_refused():
    d = doc()
    d["format"] = "something/2"
    with pytest.raises(MissingInformation):
        simulate_job(d)


def test_homing_accel_and_fault_response_are_no_longer_unspecified():
    """셋은 `bed.motion` 으로 계약에 들어왔다 — 목록에서 빠져야 한다."""
    r = simulate_job(doc())
    joined = " ".join(r.unspecified)
    assert "원점 복귀(홈잉) 절차" not in joined
    assert "가감속 프로파일" not in joined
    assert "이상 시 거동" not in joined


def test_report_still_names_what_the_format_does_not_cover():
    """남은 구멍은 계속 들고 다닌다 — 넘기는 쪽이 알아야 한다."""
    r = simulate_job(doc())
    assert r.unspecified
    joined = " ".join(r.unspecified)
    assert "저크" in joined
    assert "축별 속도" in joined
    assert "정지 거리" in joined


def test_monotonicity_survives_trapezoidal_acceleration():
    """가감속이 붙어도 이웃 단차는 여전히 단조다 — 증명이 아니라 실행으로 본다.

    같은 가속도·같은 정격이면 먼 축의 속도가 매 순간 가까운 축 이상이라
    차의 부호가 안 바뀐다. 무작위 자세로 확인한다.
    """
    import random

    rng = random.Random(11)
    b = bed()
    lo = b.actuator.fixed_rise_mm
    assert b.motion.accel_mm_s2 > 0.0, "가속도가 0 이면 이 테스트가 등속을 보는 것이다"
    for _ in range(6):
        d = doc([lo + rng.uniform(0.0, 380.0) for _ in range(36)])
        r = simulate_job(d, samples=400)
        assert r.path_max_neighbor_mm == pytest.approx(
            r.endpoint_max_neighbor_mm, abs=1e-6
        )


def test_accel_makes_the_run_longer_than_constant_velocity():
    b = bed()
    d = doc([b.actuator.fixed_rise_mm + 200.0] * 36)
    r = simulate_job(d)
    assert r.seconds == pytest.approx(200.0 / 20.0 + 20.0 / b.motion.accel_mm_s2)
    assert r.seconds > 200.0 / 20.0
