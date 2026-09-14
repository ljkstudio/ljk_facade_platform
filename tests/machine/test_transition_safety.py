# -*- coding: utf-8 -*-
"""동시 이동 중에 이웃 단차가 한계를 넘는가.

끝점 둘만 봐도 되는지, 아니면 경로를 훑어야 하는지가 **속도가 같은가**에
달려 있다. 그 성질을 증명이 아니라 **표본으로 확인**한다.
"""

from __future__ import annotations

import pytest

from core.machine.checks import check_transition, sample_path_max_delta
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


def strokes(over=None):
    base = {a: 100.0 for a in range(36)}
    base.update(over or {})
    return base


# ── 같은 속도면 끝점이 곧 최댓값이다 ───────────────────────


@pytest.mark.parametrize("seed", range(8))
def test_equal_speed_path_never_exceeds_the_endpoints(seed):
    """부호가 안 바뀌므로 차가 시간에 대해 단조다 — 표본으로 확인한다."""
    import random

    rng = random.Random(seed)
    b = bed()
    a = {ax: rng.uniform(0.0, 380.0) for ax in range(36)}
    z = {ax: rng.uniform(0.0, 380.0) for ax in range(36)}

    path = sample_path_max_delta(a, z, b.nx, b.ny, samples=200)
    ends = max(
        sample_path_max_delta(a, a, b.nx, b.ny, samples=1),
        sample_path_max_delta(z, z, b.nx, b.ny, samples=1),
    )
    assert path <= ends + 1e-9


def test_check_uses_the_endpoints_when_speed_is_shared():
    b = bed()
    a = strokes()
    z = strokes({0: 180.0})
    r = check_transition(a, z, b.nx, b.ny, b.spacing_mm, b.max_neighbor_delta_mm)
    assert r.sampled is False
    assert r.equal_speed is True
    assert r.end_max_delta_mm == pytest.approx(80.0)
    assert r.path_max_delta_mm == pytest.approx(80.0)
    assert r.violations


def test_a_violating_start_pose_is_flagged_even_if_the_end_is_clean():
    """출발 자세가 이미 한계를 넘으면 도착만 봐서는 못 잡는다."""
    b = bed()
    a = strokes({0: 200.0})        # 이웃과 100 차이
    z = strokes()                    # 도착은 평평
    r = check_transition(a, z, b.nx, b.ny, b.spacing_mm, b.max_neighbor_delta_mm)
    assert r.end_max_delta_mm == pytest.approx(0.0)
    assert r.start_max_delta_mm == pytest.approx(100.0)
    assert r.violations


# ── 속도가 다르면 중간이 더 나쁠 수 있다 ───────────────────


def test_unequal_speed_can_exceed_both_endpoints():
    """축마다 속도가 다르면 단조성이 깨진다 — 축 A 가 늦게 따라온다."""
    b = bed()
    a = strokes({0: 0.0, 1: 0.0})
    z = strokes({0: 100.0, 1: 100.0})
    speeds = {0: 10.0, 1: 100.0}     # 축 1 이 10배 빠르다
    r = check_transition(
        a, z, b.nx, b.ny, b.spacing_mm, b.max_neighbor_delta_mm, speeds=speeds
    )
    assert r.sampled is True
    assert r.equal_speed is False
    assert r.start_max_delta_mm == pytest.approx(100.0)   # 축 0·1 이 0, 나머지 100
    assert r.path_max_delta_mm > r.end_max_delta_mm


def test_sampling_is_skipped_when_every_speed_is_the_same():
    b = bed()
    a = strokes()
    z = strokes({0: 150.0})
    same = {ax: 20.0 for ax in range(36)}
    r = check_transition(
        a, z, b.nx, b.ny, b.spacing_mm, b.max_neighbor_delta_mm, speeds=same
    )
    assert r.equal_speed is True
    assert r.sampled is False


def test_summary_names_which_side_is_worst():
    b = bed()
    r = check_transition(
        strokes({0: 200.0}), strokes(), b.nx, b.ny, b.spacing_mm, b.max_neighbor_delta_mm
    )
    text = r.summary()
    assert "출발" in text and "도착" in text


def test_axis_mapping_follows_the_bed_not_row_major():
    """배선이 다른 베드에서 기본 매핑을 쓰면 **틀린 쌍**을 비교한다."""
    import json

    from core.machine.checks import _bed_cell_axis
    from core.machine.spec import load_bed_spec as load

    doc = json.loads(open(DEFAULT_BED_SPEC_PATH, encoding="utf-8").read())
    doc["axis_order"] = "serpentine"
    import tempfile, os

    path = os.path.join(tempfile.mkdtemp(), "serp.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    b = load(path)

    # 첫 줄은 그대로, 둘째 줄은 뒤집힌다
    f = _bed_cell_axis(b)
    assert f((0, 0)) == 0
    assert f((5, 1)) == 6
    assert f((0, 1)) == 11


def test_serpentine_bed_pairs_differ_from_the_default():
    import json, os, tempfile

    from core.machine.checks import _bed_cell_axis, _default_cell_axis
    from core.machine.spec import load_bed_spec as load

    doc = json.loads(open(DEFAULT_BED_SPEC_PATH, encoding="utf-8").read())
    doc["axis_order"] = "serpentine"
    path = os.path.join(tempfile.mkdtemp(), "serp.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    b = load(path)

    bed_map = [_bed_cell_axis(b)((ix, 1)) for ix in range(6)]
    default = [_default_cell_axis(6, 6)((ix, 1)) for ix in range(6)]
    assert bed_map != default
