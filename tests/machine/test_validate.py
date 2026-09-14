# -*- coding: utf-8 -*-
"""job 파일 자기검증 — 제어반 쪽에 넘기는 계약.

job 파일은 우리 손을 떠나 제어반·PLC·엑셀을 돈다. 도중에 손으로 고쳐지거나
깨져도 **알 방법이 있어야** 한다. 그래서 `job_hash` 가 문서만으로 다시
계산되도록 입력 핀 높이를 원래 정밀도로 싣는다.
"""

from __future__ import annotations

import json

import pytest

from core.machine.export import job_to_csv, job_to_json
from core.machine.job import build_job
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec
from core.machine.validate import (
    JOB_FORMAT,
    validate_csv_against_document,
    validate_job_document,
)


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


def doc(**kw):
    args = dict(panel_name="P", created_at="2026-09-14T00:00:00")
    args.update(kw)
    heights = args.pop("heights", [200.0 + (i % 7) * 13.3 for i in range(36)])
    return json.loads(job_to_json(build_job(heights, bed(), **args)))


# ── 자기검증 ────────────────────────────────────────────────


def test_a_freshly_written_job_validates_clean():
    assert validate_job_document(doc()) == []


def test_the_document_carries_its_own_input():
    """해시를 다시 계산하려면 입력이 문서 안에 있어야 한다."""
    d = doc()
    assert len(d["pin_heights"]) == 36
    assert d["clamp"] is False
    assert d["format"] == JOB_FORMAT


def test_input_is_stored_at_full_precision_not_rounded():
    """명령 행은 4자리로 반올림된다 — 그 값으로는 해시가 안 맞는다."""
    h = [163.91805956398036] + [200.0] * 35
    d = doc(heights=h)
    assert d["pin_heights"][0] == pytest.approx(163.91805956398036, abs=1e-12)
    assert validate_job_document(d) == []


def test_editing_a_command_by_hand_is_caught():
    d = doc()
    d["commands"][3]["steps"] += 1
    problems = validate_job_document(d)
    assert problems
    assert any("steps" in p for p in problems)


def test_editing_the_input_breaks_the_hash():
    d = doc()
    d["pin_heights"][0] += 0.5
    problems = validate_job_document(d)
    assert any("job_hash" in p for p in problems)


def test_editing_the_spec_breaks_the_hash():
    d = doc()
    d["bed"]["spacing_mm"] = 250.0
    assert any("job_hash" in p for p in validate_job_document(d))


def test_swapping_two_axes_is_caught():
    """배선 실수를 흉내낸 것 — 축과 격자 셀의 대응이 스펙과 달라진다."""
    d = doc()
    d["commands"][0]["ix"], d["commands"][1]["ix"] = (
        d["commands"][1]["ix"],
        d["commands"][0]["ix"],
    )
    assert any("격자" in p or "ix" in p for p in validate_job_document(d))


# ── 구조 ────────────────────────────────────────────────────


def test_unknown_format_is_refused():
    d = doc()
    d["format"] = "amv1.moldjob/9"
    assert any("format" in p for p in validate_job_document(d))


def test_missing_key_is_named():
    d = doc()
    del d["calibration"]
    assert any("calibration" in p for p in validate_job_document(d))


def test_wrong_command_count_is_caught():
    d = doc()
    d["commands"].pop()
    assert any("개수" in p for p in validate_job_document(d))


def test_duplicate_axis_is_caught():
    d = doc()
    d["commands"][1]["axis"] = d["commands"][0]["axis"]
    assert any("축" in p for p in validate_job_document(d))


def test_stroke_outside_the_band_without_a_clamp_flag_is_caught():
    d = doc()
    d["commands"][0]["stroke_mm"] = 999.0
    problems = validate_job_document(d)
    assert any("스트로크" in p for p in problems)


# ── CSV 와 JSON 이 같은 말을 하는가 ─────────────────────────


def test_csv_agrees_with_the_document():
    job = build_job([250.0] * 36, bed(), panel_name="P", created_at="x")
    d = json.loads(job_to_json(job))
    assert validate_csv_against_document(d, job_to_csv(job)) == []


def test_a_csv_from_another_job_is_caught():
    a = build_job([250.0] * 36, bed(), panel_name="A", created_at="x")
    b = build_job([260.0] * 36, bed(), panel_name="B", created_at="x")
    problems = validate_csv_against_document(json.loads(job_to_json(a)), job_to_csv(b))
    assert problems
    assert any("job_hash" in p for p in problems)


def test_a_truncated_csv_is_caught():
    job = build_job([250.0] * 36, bed(), panel_name="P", created_at="x")
    text = job_to_csv(job)
    short = "\n".join(text.splitlines()[:10]) + "\n"
    assert validate_csv_against_document(json.loads(job_to_json(job)), short)


def test_steps_are_checked_against_full_precision_not_the_rounded_row():
    """행의 `stroke_mm` 은 4자리로 줄여 저장된다 — 그것으로 재계산하면 1 스텝이 어긋난다.

    실측으로 걸렸던 경우: 문서 7248 vs 반올림 기반 재계산 7247. 기준은
    `pin_heights` 와 `calibration` 의 원래 정밀도 값이어야 한다.
    """
    import random

    rng = random.Random(7)
    b = bed()
    lo = b.actuator.fixed_rise_mm
    heights = [lo + rng.uniform(0.0, 380.0) for _ in range(36)]
    d = doc(heights=heights)

    # 이 job 에는 반올림 기준으로 재계산하면 어긋나는 축이 실제로 있다.
    step = b.actuator.mm_per_step
    naive_mismatch = [
        row["axis"]
        for row in d["commands"]
        if row["steps"] != int(round(float(row["stroke_mm"]) / step))
    ]
    assert naive_mismatch, "이 시드에서는 반올림 경계 사례가 안 나온다"
    assert validate_job_document(d) == []


def test_a_clamped_job_validates_too():
    b = bed()
    tall = [b.actuator.fixed_rise_mm + b.actuator.stroke_max_mm + 50.0] * 36
    d = doc(heights=tall, clamp=True)
    assert validate_job_document(d) == []
