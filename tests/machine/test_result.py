# -*- coding: utf-8 -*-
"""완료 보고와 대조 — 장비가 시킨 대로 했는가.

job 을 보내는 쪽은 **끝났는지, 그리고 실제로 그 자리에 섰는지** 알 방법이
있어야 한다. 형식 문서가 스스로 "이쪽이 다음에 정할 것"이라고 꼽은 구멍이다.

시뮬레이터가 보고서를 낼 수 있으므로 **하드웨어 없이 한 바퀴가 돈다** —
job → 실행 → 보고 → 대조.
"""

from __future__ import annotations

import json

import pytest

from core.machine.export import job_to_json
from core.machine.job import build_job
from core.machine.result import (
    RESULT_FORMAT,
    ResultError,
    reconcile,
    result_from_simulation,
    validate_result_document,
)
from core.machine.simulator import simulate_job
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


def job_doc(heights=None):
    h = heights if heights is not None else [200.0 + (i % 5) * 9.0 for i in range(36)]
    return json.loads(job_to_json(build_job(h, bed(), panel_name="P", created_at="x")))


def clean_pair():
    d = job_doc()
    return d, result_from_simulation(d, simulate_job(d))


# ── 보고서 ──────────────────────────────────────────────────


def test_a_simulated_run_produces_a_valid_report():
    d, r = clean_pair()
    assert r["format"] == RESULT_FORMAT
    assert r["job_hash"] == d["job_hash"]
    assert validate_result_document(r) == []


def test_the_report_names_every_axis():
    _, r = clean_pair()
    assert sorted(a["axis"] for a in r["axes"]) == list(range(36))


def test_the_report_says_where_each_pin_actually_stood():
    d, r = clean_pair()
    by_axis = {a["axis"]: a for a in r["axes"]}
    for row in d["commands"]:
        assert by_axis[row["axis"]]["reached_pin_top_mm"] == pytest.approx(
            row["achieved_pin_height_mm"], abs=1e-6
        )


def test_a_faulted_run_is_reported_as_such():
    b = bed()
    lo = b.actuator.fixed_rise_mm
    heights = [lo + 10.0] * 36
    heights[0] = lo + 300.0
    d = job_doc(heights)
    r = result_from_simulation(d, simulate_job(d))
    assert r["status"] == "fault"
    assert r["faults"]


def test_report_carries_the_bed_fingerprint():
    """어느 스펙으로 돌렸는지가 보고서에 남아야 나중에 대조가 된다."""
    d, r = clean_pair()
    assert r["bed_fingerprint"] == bed().fingerprint()


def test_validation_catches_a_missing_axis():
    _, r = clean_pair()
    r["axes"].pop()
    assert any("축" in p for p in validate_result_document(r))


def test_validation_refuses_an_unknown_format():
    _, r = clean_pair()
    r["format"] = "amv1.moldresult/9"
    assert any("format" in p for p in validate_result_document(r))


def test_validation_refuses_an_unknown_status():
    _, r = clean_pair()
    r["status"] = "maybe"
    assert any("status" in p for p in validate_result_document(r))


# ── 대조 ────────────────────────────────────────────────────


def test_a_perfect_run_reconciles_clean():
    d, r = clean_pair()
    rec = reconcile(d, r)
    assert rec.verdict == "ok"
    assert rec.max_abs_deviation_mm == pytest.approx(0.0, abs=1e-9)
    assert rec.out_of_tolerance == []


def test_deviation_is_reported_per_axis():
    d, r = clean_pair()
    r["axes"][3]["reached_pin_top_mm"] += 0.004     # 정밀도(±0.01) 안
    rec = reconcile(d, r)
    axis = r["axes"][3]["axis"]
    assert rec.deviation_mm[axis] == pytest.approx(0.004, abs=1e-9)
    assert rec.verdict == "ok"


def test_beyond_the_catalogue_accuracy_is_out_of_tolerance():
    d, r = clean_pair()
    r["axes"][3]["reached_pin_top_mm"] += 0.5
    rec = reconcile(d, r)
    assert rec.verdict == "out_of_tolerance"
    assert r["axes"][3]["axis"] in rec.out_of_tolerance
    assert rec.tolerance_mm == pytest.approx(0.01)


def test_a_fault_beats_a_tolerance_verdict():
    b = bed()
    lo = b.actuator.fixed_rise_mm
    heights = [lo + 10.0] * 36
    heights[0] = lo + 300.0
    d = job_doc(heights)
    rec = reconcile(d, result_from_simulation(d, simulate_job(d)))
    assert rec.verdict == "faulted"


def test_reconciling_a_report_for_another_job_is_refused():
    """보고서를 엉뚱한 job 에 붙이면 추적이 거짓이 된다."""
    a, ra = clean_pair()
    b_doc = job_doc([250.0] * 36)
    with pytest.raises(ResultError):
        reconcile(b_doc, ra)


def test_a_report_missing_an_axis_is_refused_at_reconcile():
    d, r = clean_pair()
    r["axes"] = [a for a in r["axes"] if a["axis"] != 7]
    with pytest.raises(ResultError):
        reconcile(d, r)


def test_summary_names_the_worst_axis():
    d, r = clean_pair()
    r["axes"][9]["reached_pin_top_mm"] += 0.3
    text = reconcile(d, r).summary()
    assert "0.3" in text
    assert str(r["axes"][9]["axis"]) in text


def test_the_report_declares_how_many_axes_it_covers():
    """개수를 문서가 스스로 말해야 마지막 축이 빠진 것을 잡는다."""
    _, r = clean_pair()
    assert r["axis_count"] == 36
    r["axes"].pop()
    problems = validate_result_document(r)
    assert any("axis_count" in p for p in problems)
    assert any("35" in p for p in problems)


def test_an_extra_axis_is_caught():
    _, r = clean_pair()
    r["axes"].append({"axis": 99, "reached_pin_top_mm": 0.0, "steps_done": 0, "fault": ""})
    assert any("99" in p for p in validate_result_document(r))
