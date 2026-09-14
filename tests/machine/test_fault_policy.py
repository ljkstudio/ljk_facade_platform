# -*- coding: utf-8 -*-
"""이상 시 나머지 축의 거동 — 안전 문제.

한 축이 멈췄는데 나머지가 목표까지 가면 그 축만 남고 판이 기울어 몰드가
뒤틀린다. 기본값이 왜 `stop_all` 이어야 하는지를 **숫자로** 보인다.
"""

from __future__ import annotations

import json

import pytest

from core.machine.export import job_to_json
from core.machine.job import build_job
from core.machine.simulator import simulate_job
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec


def bed_with(policy):
    doc = json.loads(open(DEFAULT_BED_SPEC_PATH, encoding="utf-8").read())
    doc["motion"]["fault_response"] = policy
    from core.machine.spec import bed_spec_from_dict

    return bed_spec_from_dict(doc)


def doc_with(policy, heights):
    return json.loads(job_to_json(build_job(heights, bed_with(policy), created_at="x")))


def _tilted():
    """전 축이 크게 올라가는 자세.

    **이 형태라야 정책 차이가 드러난다.** 한 축만 멀리 가는 자세에서 바로 그
    축이 고장 나면 나머지는 이미 도착해 있어 어느 정책이든 결과가 같다 —
    처음에 그렇게 짰다가 두 정책이 똑같이 나오는 것을 보고 알았다.
    """
    b = bed_with("stop_all")
    lo = b.actuator.fixed_rise_mm
    return [lo + 260.0] * 36


# ── 기본값이 하는 일 ───────────────────────────────────────


def test_stop_all_freezes_every_axis_at_the_fault():
    d = doc_with("stop_all", _tilted())
    r = simulate_job(d, fault_axis=0, fault_at_s=1.0)
    assert r.stopped_at_s == pytest.approx(1.0)
    assert r.fault_response == "stop_all"
    # 멈춘 자세는 출발과 도착 사이다 — 아무도 목표에 못 갔다
    assert r.max_travel_mm > 0.0
    assert not r.reached_target


def test_stopping_mid_move_cannot_be_worse_than_the_endpoints():
    """단조성의 안전상 귀결 — 중간에 세워도 이웃 단차가 끝점 최댓값을 못 넘는다."""
    d = doc_with("stop_all", _tilted())
    r = simulate_job(d, fault_axis=0, fault_at_s=1.0)
    assert r.stopped_max_neighbor_mm <= r.endpoint_max_neighbor_mm + 1e-9


def test_continuing_others_leaves_the_bed_far_worse():
    """이것이 기본값이 아닌 이유 — 이상 축만 남고 나머지가 가버린다.

    전 축이 260 mm 를 올라가는 도중 t=1.0 s 에 축 0 이 멈추면:
      stop_all  → 전부 15 mm 에서 정지, 이웃 단차 0
      계속 진행 → 축 0 만 15 mm 에 남고 이웃은 260 mm, 단차 245 mm
    한계는 60 mm 다.
    """
    heights = _tilted()
    stop = simulate_job(doc_with("stop_all", heights), fault_axis=0, fault_at_s=1.0)
    go = simulate_job(
        doc_with("hold_faulted_continue_others", heights), fault_axis=0, fault_at_s=1.0
    )
    assert stop.stopped_max_neighbor_mm == pytest.approx(0.0, abs=1e-6)
    assert go.stopped_max_neighbor_mm > 200.0
    assert go.stopped_max_neighbor_mm > stop.endpoint_max_neighbor_mm
    # 그 자세가 한계를 넘는다는 사실이 사건으로 남아야 한다
    assert any(e.kind == "stopped_pose_over" for e in go.events)
    assert not any(e.kind == "stopped_pose_over" for e in stop.events)


def test_the_policy_travels_in_the_job_document():
    d = doc_with("continue_all", _tilted())
    assert d["bed"]["motion"]["fault_response"] == "continue_all"
    r = simulate_job(d, fault_axis=0, fault_at_s=1.0)
    assert r.fault_response == "continue_all"


def test_continue_all_pretends_nothing_happened():
    heights = _tilted()
    r = simulate_job(doc_with("continue_all", heights), fault_axis=0, fault_at_s=1.0)
    assert r.reached_target


def test_no_fault_means_no_stop():
    r = simulate_job(doc_with("stop_all", _tilted()))
    assert r.stopped_at_s is None
    assert r.reached_target


# ── 보고 ───────────────────────────────────────────────────


def test_the_fault_becomes_an_event_with_the_policy_named():
    d = doc_with("stop_all", _tilted())
    r = simulate_job(d, fault_axis=0, fault_at_s=1.0)
    kinds = [e.kind for e in r.events]
    assert "axis_fault" in kinds
    detail = [e.detail for e in r.events if e.kind == "axis_fault"][0]
    assert "stop_all" in detail
    assert "축 0" in detail


def test_a_faulted_run_reports_where_each_pin_actually_stopped():
    d = doc_with("stop_all", _tilted())
    r = simulate_job(d, fault_axis=0, fault_at_s=1.0)
    commanded = {int(c["axis"]): c["achieved_pin_height_mm"] for c in d["commands"]}
    assert r.final_pin_top_mm[0] != pytest.approx(commanded[0])
    assert r.final_pin_top_mm[0] > d["bed"]["actuator"]["fixed_rise_mm"]


def test_the_result_document_carries_the_faulted_positions():
    from core.machine.result import reconcile, result_from_simulation

    d = doc_with("stop_all", _tilted())
    r = simulate_job(d, fault_axis=0, fault_at_s=1.0)
    rdoc = result_from_simulation(d, r)
    assert rdoc["status"] == "fault"
    rec = reconcile(d, rdoc)
    assert rec.verdict == "faulted"
    assert rec.max_abs_deviation_mm > 0.0


def test_an_unknown_fault_axis_is_refused():
    from core.machine.simulator import MissingInformation

    d = doc_with("stop_all", _tilted())
    with pytest.raises(MissingInformation):
        simulate_job(d, fault_axis=99, fault_at_s=1.0)
