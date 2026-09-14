# -*- coding: utf-8 -*-
"""실제 AMv1 픽스처를 기계 좌표로 밀어 본다.

여기서 나온 숫자가 M4 의 존재 이유다: **기하 파이프라인이 계산에 성공한
곡면이 기계 좌표에서는 성형 불가일 수 있다.** 그것을 잡는 게이트가
`FabricabilityCheck` 인데 자료형만 있고 계산이 없었다(J-018 FACT-02).
구현은 이제 `core/geometry/fabricability.py` 에 있고 한계값은 베드 스펙에서
내려온다. 라이노 파이프라인(`adaptive_mold/src`)에 배선하는 일만 남았다.
"""

from __future__ import annotations

import glob
import json
import os

import pytest

from core.machine.cli import read_heights
from core.machine.job import build_job
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURES = os.path.join(REPO, "plugin", "fixtures")


def _bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


def _fixture(name):
    return os.path.join(FIXTURES, name + ".json")


def test_every_36_pin_fixture_becomes_a_job():
    """6x6 픽스처는 전부 job 으로 떨어져야 한다 — 계산이 막히면 안 된다."""
    bed = _bed()
    seen = 0
    for path in sorted(glob.glob(os.path.join(FIXTURES, "T*.json"))):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        heights = doc.get("expected", {}).get("pin_heights")
        if not heights or len(heights) != bed.nx * bed.ny:
            continue
        job = build_job(heights, bed, panel_name=os.path.basename(path))
        assert len(job.commands) == 36
        assert sorted(c.axis for c in job.commands) == list(range(36))
        seen += 1
    assert seen >= 5, "6x6 픽스처를 하나도 못 찾았다"


def test_flat_fixture_is_clean_in_machine_coordinates():
    heights = read_heights(_fixture("T1_flat_parallel"))
    job = build_job(heights, _bed(), panel_name="T1")
    assert job.checks.neighbor.violations == []
    assert job.checks.tilt.violations == []
    assert job.checks.stroke.violations == []


def test_hemisphere_clamp_plateau_is_unformable_and_nothing_else_catches_it():
    """T3 은 기하 쪽에서 20핀이 400 에 클램프된다. 그 고원 가장자리가 절벽이다."""
    heights = read_heights(_fixture("T3_hemisphere"))
    job = build_job(heights, _bed(), panel_name="T3")

    assert job.checks.stroke.violations == []          # 스트로크는 멀쩡하다
    assert len(job.checks.neighbor.violations) == 24   # 이웃 단차가 아니다
    assert job.checks.neighbor.max_delta_mm > 200.0
    assert job.checks.tilt.max_tilt_deg > 45.0
    assert not job.release


def test_fabricability_gate_now_exists_and_shares_the_bed_limits():
    """J-018 FACT-02 는 해소됐다 — 구현이 `core/geometry/fabricability.py` 에 있다."""
    from core.geometry.fabricability import check_fabricability, limits_from_bed

    bed = _bed()
    lim = limits_from_bed(bed)
    # 한계가 베드에서 내려온다. types.py 의 박제된 50.0 이 아니다.
    assert lim.max_pin_step_mm == pytest.approx(bed.max_neighbor_delta_mm)
    r = check_fabricability(read_heights(_fixture("T1_flat_parallel")), 6, 6, bed.spacing_mm, lim)
    assert r.is_fabricable


def test_gate_is_still_not_wired_into_the_rhino_pipeline():
    """`adaptive_mold/src` 는 아직 게이트를 안 부른다 — 배선에 라이노가 필요하다.

    배선하는 날 이 테스트가 깨져서 한계값이 두 곳에 생기지 않았는지 보게 한다.
    """
    src = os.path.join(REPO, "adaptive_mold", "src")
    hits = []
    for path in glob.glob(os.path.join(src, "*.py")):
        with open(path, encoding="utf-8") as f:
            if "fabricability" in f.read():
                hits.append(os.path.basename(path))
    assert hits == [], "상류에 배선됐다 — 한계값이 limits_from_bed 한 곳에서만 오는지 확인할 것: %s" % hits


def test_quantization_is_not_the_error_budget():
    """마이크로스텝 분해능은 성형 공차(2 mm 가정)에 비하면 없는 것과 같다."""
    heights = read_heights(_fixture("T3_hemisphere"))
    job = build_job(heights, _bed())
    assert job.checks.quantization.max_abs_err_mm < 0.01


def test_grid_order_mistake_changes_the_job(tmp_path):
    """행/열을 바꿔 읽으면 다른 job 이 된다 — 조용히 같아 보이면 안 된다."""
    heights = read_heights(_fixture("T2_tilted"))
    bed = _bed()
    a = build_job(heights, bed, grid_order="row_major")
    b = build_job(heights, bed, grid_order="column_major")
    assert a.job_hash != b.job_hash
    by_axis_a = {c.axis: c.pin_height_mm for c in a.commands}
    by_axis_b = {c.axis: c.pin_height_mm for c in b.commands}
    assert by_axis_a != by_axis_b


@pytest.mark.parametrize("case", ["T1_flat_parallel", "T3_hemisphere", "T6_flat_150"])
def test_achieved_height_is_within_half_a_step_of_the_request(case):
    heights = read_heights(_fixture(case))
    bed = _bed()
    job = build_job(heights, bed)
    half = bed.actuator.mm_per_step / 2.0 + 1e-9
    for c in job.commands:
        assert abs(c.error_mm) <= half
