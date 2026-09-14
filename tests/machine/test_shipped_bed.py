# -*- coding: utf-8 -*-
"""**출하되는 스펙 파일 자체**가 시키는 대로 도는가.

돌연변이 시험(`tools/mutate_spec.py`)이 찾아낸 구멍을 메운다. 안전 거동 테스트가
전부 **자기 손으로 만든 베드**를 써서, `hardware/amv1_bed.json` 의
`fault_response` 를 `continue_all` 로 바꿔도 **아무 테스트도 안 깨졌다.**

분기를 덮는 것과 **출하본이 그 분기의 어느 쪽에 서 있는지** 확인하는 것은 다른
일이다. 여기는 뒤쪽이다.

아래 숫자들은 출하 스펙에서 **파생된** 값이고 문서·저널이 인용하는 것들이다.
스펙이 바뀌면 여기가 깨진다 — 그때 숫자를 고치는 것이 맞고, 조용히 달라지는
것이 틀리다.
"""

from __future__ import annotations

import json

import pytest

from core.machine.export import job_to_json
from core.machine.homing import homing_plan
from core.machine.job import build_job
from core.machine.simulator import simulate_job
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


def tall_job_doc():
    """전 축이 함께 260 mm 올라가는 자세 — 정책 분기가 갈리는 지점."""
    b = bed()
    heights = [b.actuator.fixed_rise_mm + 260.0] * (b.nx * b.ny)
    return json.loads(job_to_json(build_job(heights, b, created_at="x")))


# ── 안전: 출하본이 실제로 전 축을 세우는가 ─────────────────


def test_the_shipped_bed_stops_every_axis_on_a_fault():
    """정책을 되읽는 것이 아니라 **그 정책대로 도는지**를 본다."""
    r = simulate_job(tall_job_doc(), fault_axis=0, fault_at_s=1.0)
    assert r.reached_target is False, "출하 정책이 이상을 무시하고 있다"
    assert r.stopped_max_neighbor_mm == pytest.approx(0.0, abs=1e-6), (
        "전 축이 같이 서지 않았다 — 한 축만 남으면 판이 기운다"
    )


def test_the_shipped_bed_never_leaves_one_axis_behind():
    kinds = [e.kind for e in simulate_job(tall_job_doc(), fault_axis=0, fault_at_s=1.0).events]
    assert "fault_continue" not in kinds
    assert "fault_ignored" not in kinds
    assert "stopped_pose_over" not in kinds


def test_stopping_the_shipped_bed_stays_inside_the_neighbour_limit():
    b = bed()
    r = simulate_job(tall_job_doc(), fault_axis=0, fault_at_s=1.0)
    assert r.stopped_max_neighbor_mm <= b.max_neighbor_delta_mm


# ── 파생 숫자 — 문서가 인용하는 값들 ───────────────────────


def test_homing_worst_case_is_eighty_point_eight_seconds():
    """문서 §8-2 와 J-022 가 인용하는 숫자. 되물림·속도·스트로크가 다 들어간다."""
    assert homing_plan(bed()).worst_case_s == pytest.approx(80.8, abs=0.05)


def test_a_full_forming_run_is_thirteen_point_five_seconds():
    """260 mm 상승. 가감속 0.5 s 포함."""
    b = bed()
    job = build_job([b.actuator.fixed_rise_mm + 260.0] * 36, b)
    assert job.checks.move.seconds == pytest.approx(13.5, abs=0.05)


def test_homing_is_six_times_a_forming_run():
    """J-022 FACT-04 — 운용 결정(기동마다 홈잉할지)이 이 비율에 달려 있다."""
    b = bed()
    run = build_job([b.actuator.fixed_rise_mm + 260.0] * 36, b).checks.move.seconds
    assert homing_plan(b).worst_case_s / run == pytest.approx(6.0, abs=0.3)


def test_step_resolution_is_three_microns():
    assert bed().actuator.mm_per_step == pytest.approx(0.003125, rel=1e-9)


def test_the_curvature_limit_is_four_hundred_eighty_one():
    """간격/(2·sin 허용각). 간격 200 mm 에서 '반경 200 mm 한계'는 공허하다."""
    from core.geometry.fabricability import limits_from_bed

    lim = limits_from_bed(bed())
    assert lim.min_curvature_radius_mm == pytest.approx(481.0, abs=1.0)
    assert lim.min_curvature_radius_mm > bed().spacing_mm


def test_the_reachable_band_is_thirty_one_to_four_thirty_one():
    from core.geometry.fabricability import limits_from_bed

    lim = limits_from_bed(bed())
    assert (lim.min_height_mm, lim.max_height_mm) == (
        pytest.approx(31.5),
        pytest.approx(431.5),
    )


def test_the_hemisphere_fixture_violates_twenty_four_pairs():
    """J-018 FACT-03. 한계값이 바뀌면 이 개수도 바뀐다 — 그때 저널도 고쳐야 한다."""
    from core.machine.cli import read_heights
    import os

    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    heights = read_heights(os.path.join(repo, "plugin", "fixtures", "T3_hemisphere.json"))
    job = build_job(heights, bed())
    assert len(job.checks.neighbor.violations) == 24
    assert job.checks.neighbor.max_delta_mm == pytest.approx(243.1, abs=0.1)


# ── 근거 회계 — 출처가 판정에 실제로 쓰이는가 ──────────────


def test_the_shipped_bed_declares_exactly_this_much_evidence():
    """출처 낱말을 하나 낮춰도 아무것도 안 바뀌면 그 낱말은 장식이다.

    돌연변이 시험에서 `datasheet` → `assumed` 가 **행동으로는 안 잡혔다.**
    개수를 고정해 release 게이트가 실제로 그 값을 본다는 것을 박는다.
    측정이 들어와 숫자가 바뀌면 여기가 깨지는 것이 맞다.
    """
    b = bed()
    counts = {}
    for f in b.spec_fields():
        counts[b.source_of(f)] = counts.get(b.source_of(f), 0) + 1
    assert counts.get("datasheet") == 9
    assert counts.get("policy") == 3
    assert counts.get("model") == 4
    assert counts.get("assumed") == 7
    assert counts.get("measured") is None, "베드가 아직 실물로 없다"
    assert len(b.spec_fields()) == 23


def test_unverified_fields_are_exactly_model_plus_assumed():
    b = bed()
    assert len(b.unverified_fields()) == 11
    assert b.is_release_ready() is False


def test_the_job_warning_names_every_unverified_field():
    """경고가 목록을 들고 다녀야 한 칸이 조용히 미검증으로 내려가는 것을 본다."""
    b = bed()
    job = build_job([200.0] * 36, b)
    warning = [w for w in job.warnings if "미검증" in w][0]
    for f in b.unverified_fields():
        assert f in warning, f
    assert "%d개" % len(b.unverified_fields()) in warning


def test_a_datasheet_field_is_not_in_the_warning():
    b = bed()
    warning = [w for w in build_job([200.0] * 36, b).warnings if "미검증" in w][0]
    assert "actuator.stroke_max_mm" not in warning
    assert "motion.fault_response" not in warning
