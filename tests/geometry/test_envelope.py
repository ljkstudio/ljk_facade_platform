# -*- coding: utf-8 -*-
"""**이 베드로 무엇을 만들 수 있는가** — 포락선 숫자를 박는다.

이 숫자들은 문서가 인용하고, 재료·관절을 고르는 근거가 된다. 한계 둘이
바뀌면 여기가 깨지는 것이 맞고, 조용히 달라지는 것이 틀리다.
"""

from __future__ import annotations

import dataclasses
import math

import pytest

from core.geometry.envelope import (
    FAMILIES,
    envelope_for,
    envelopes,
    heights_for,
    sensitivity,
    sphere,
)
from core.geometry.fabricability import check_fabricability, limits_from_bed
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


# ── 이분법이 서려면 판정이 반경에 대해 단조여야 한다 ────────


@pytest.mark.parametrize("name,family", FAMILIES)
def test_the_verdict_is_monotone_in_radius(name, family):
    """**증명을 믿지 않고 훑어서 확인한다.**

    반경이 커질수록 평평해지므로 한 번 통과로 바뀌면 다시 거부로 안 돌아가야
    한다. 안 그러면 `envelope_for` 의 이분법이 엉뚱한 답을 낸다.
    """
    b = bed()
    limits = limits_from_bed(b)
    seen_ok = False
    for R in [300.0 * 1.15 ** k for k in range(45)]:
        ok = check_fabricability(
            heights_for(b, family(R)), b.nx, b.ny, b.spacing_mm, limits
        ).is_fabricable
        if ok:
            seen_ok = True
        else:
            assert not seen_ok, "%s R=%.0f 에서 판정이 되돌아갔다 — 이분법이 못 선다" % (name, R)


@pytest.mark.parametrize("name,family", FAMILIES)
def test_just_inside_passes_and_just_outside_fails(name, family):
    """찾은 경계가 진짜 경계인가 — 양쪽을 다 찔러 본다."""
    b = bed()
    limits = limits_from_bed(b)
    e = envelope_for(b, name, family)
    assert e.min_radius_mm is not None

    def ok(R):
        return check_fabricability(
            heights_for(b, family(R)), b.nx, b.ny, b.spacing_mm, limits
        ).is_fabricable

    assert ok(e.min_radius_mm * 1.02) is True
    assert ok(e.min_radius_mm * 0.98) is False


# ── 숫자 — 문서가 인용하는 것들 ────────────────────────────


def test_the_shipped_bed_needs_two_metre_radii():
    """구면 약 1990 mm. **T3 반구(반경 500)가 왜 안 되는지가 여기서 나온다.**"""
    got = {e.family: e for e in envelopes(bed())}
    assert got["구면"].min_radius_mm == pytest.approx(1990.0, rel=0.02)
    assert got["원통"].min_radius_mm == pytest.approx(1927.0, rel=0.02)
    assert got["안장"].min_radius_mm == pytest.approx(1882.0, rel=0.02)
    for e in got.values():
        assert e.binding == "tilt", "지금 걸리는 것은 캡 기울기 하나뿐이어야 한다"


def test_the_stroke_is_nowhere_near_binding():
    """**400 mm 스트로크 중 실제로 쓰는 것은 1/3 도 안 된다.**

    곡률이 먼저 막아서 깊이 125 mm 에서 끝난다. 스트로크를 늘려도 만들 수 있는
    곡면이 안 늘어난다 — 늘리려면 캡 관절과 중간층이다.
    """
    b = bed()
    got = {e.family: e for e in envelopes(b)}
    assert got["구면"].depth_mm == pytest.approx(124.8, abs=2.0)
    assert got["구면"].depth_mm < b.actuator.stroke_max_mm / 3.0


def test_the_hemisphere_fixture_is_far_outside_the_envelope():
    """J-018 이 잰 24쌍 위반의 이유를 반경 하나로 말한다."""
    got = {e.family: e for e in envelopes(bed())}
    assert got["구면"].min_radius_mm > 3.0 * 500.0


# ── 민감도 — 재료·관절을 고르는 표 ─────────────────────────


def test_a_better_joint_stops_helping_once_the_interlayer_binds():
    """**둘을 같이 올려야 한다.** 관절만 좋게 해도 60 mm 에서 멈춘다.

    12° 에서는 기울기가 걸리고, 18° 를 넘어가면 이웃 단차 60 mm 가 넘겨받아
    최소 반경이 더 안 줄어든다. 관절만 사면 돈이 그냥 멈춘다.
    """
    rows = {t: (r, why) for t, r, _d, why in sensitivity(bed())}
    assert rows[6.0][0] > rows[9.0][0] > rows[12.0][0] > rows[18.0][0]
    assert rows[12.0][1] == "tilt"
    assert rows[18.0][1] == "step"
    assert rows[18.0][0] == pytest.approx(rows[24.0][0], rel=1e-6), (
        "18° 와 24° 가 다르면 중간층 한계가 안 걸리고 있다"
    )


def test_halving_the_tilt_roughly_doubles_the_radius():
    """작은 각에서 R ∝ 1/tan(tilt) — 표가 물리와 맞는지 본다."""
    rows = {t: r for t, r, _d, _w in sensitivity(bed(), tilts=(6.0, 12.0))}
    ratio = rows[6.0] / rows[12.0]
    assert ratio == pytest.approx(
        math.tan(math.radians(12.0)) / math.tan(math.radians(6.0)), rel=0.05
    )


def test_the_envelope_moves_when_the_interlayer_limit_moves():
    """한계가 장식이 아니라 실제로 쓰인다는 것 — 값을 흔들어 확인한다."""
    b = bed()
    loose = dataclasses.replace(
        b,
        max_neighbor_delta_mm=20.0,
        actuator=dataclasses.replace(b.actuator, max_tilt_deg=45.0),
    )
    assert envelope_for(loose, "구면", sphere).min_radius_mm > envelope_for(
        b, "구면", sphere
    ).min_radius_mm, "중간층 한계를 조였는데 포락선이 그대로다"
