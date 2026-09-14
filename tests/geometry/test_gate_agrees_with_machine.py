# -*- coding: utf-8 -*-
"""**상류 게이트와 하류 기계 검사가 같은 답을 내는가.**

게이트의 존재 이유는 하나다 — 기계가 떨어뜨릴 곡면을 **상류에서** 막는 것.
그러니 둘이 다른 답을 내면 게이트는 있으나 마나가 아니라 **해롭다.** 통과를
보고 다음 단계로 넘어갔다가 뒤에서 떨어진다.

실측(고치기 전): 구면 `R = 1500` 에서 게이트는 통과, 기계 검사는 거부.
원인은 숫자가 아니라 **기준**이었다 — 게이트가 캡 기울기를 아예 안 봤다.
그리고 한계 둘이 서로 모순이었다:

    이웃 단차 한계   60 mm
    캡 기울기 한계   12° → 200 · tan 12° = 42.5 mm   ← 이쪽이 항상 먼저 걸린다

**60 은 영원히 안 걸린다.** 장식인 줄 모르면 상류가 하류보다 관대해진다.

여기 테스트는 곡면군을 훑으면서 두 판정을 대조한다. 한쪽 기준만 고치면
반드시 깨진다.
"""

from __future__ import annotations

import math

import pytest

from core.geometry.fabricability import check_fabricability, limits_from_bed
from core.machine.job import build_job
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


def _field(b, f):
    """격자 행 우선 순서의 핀 상단 높이."""
    s, nx, ny = b.spacing_mm, b.nx, b.ny
    out = []
    for iy in range(ny):
        for ix in range(nx):
            x = (ix - (nx - 1) / 2.0) * s
            y = (iy - (ny - 1) / 2.0) * s
            out.append(b.actuator.fixed_rise_mm + f(x, y))
    return out


def sphere(R):
    return lambda x, y: R - math.sqrt(max(0.0, R * R - x * x - y * y))


def cylinder(R):
    return lambda x, y: R - math.sqrt(max(0.0, R * R - x * x))


def saddle(R):
    return lambda x, y: (x * x - y * y) / (2.0 * R)


FAMILIES = (("구면", sphere), ("원통", cylinder), ("안장", saddle))
RADII = (800.0, 1000.0, 1200.0, 1500.0, 1800.0, 2000.0, 2500.0, 3000.0, 5000.0)


@pytest.mark.parametrize("name,family", FAMILIES)
@pytest.mark.parametrize("R", RADII)
def test_the_gate_and_the_machine_give_the_same_verdict(name, family, R):
    b = bed()
    heights = _field(b, family(R))
    gate = check_fabricability(heights, b.nx, b.ny, b.spacing_mm, limits_from_bed(b))
    machine = build_job(heights, b)
    assert gate.is_fabricable == machine.checks.ok, (
        "%s R=%.0f — 게이트 %s, 기계 %s. 통과시킨 것을 뒤에서 떨어뜨리면 게이트가 해롭다"
        % (name, R, gate.is_fabricable, machine.checks.ok)
    )


def test_the_sweep_actually_covers_both_answers():
    """전부 통과하거나 전부 거부면 위 대조는 공허하다."""
    b = bed()
    verdicts = {
        check_fabricability(
            _field(b, family(R)), b.nx, b.ny, b.spacing_mm, limits_from_bed(b)
        ).is_fabricable
        for _name, family in FAMILIES
        for R in RADII
    }
    assert verdicts == {True, False}, "훑는 범위가 한쪽에 몰려 있다"


# ── 어느 한계가 실제로 거는가 ──────────────────────────────


def test_the_tilt_limit_binds_and_the_step_limit_never_does():
    """**한계가 둘인데 걸리는 것은 하나다.** 그 사실을 코드가 말하게 한다."""
    lim = limits_from_bed(bed())
    assert lim.tilt_as_step_mm == pytest.approx(200.0 * math.tan(math.radians(12.0)))
    assert lim.tilt_as_step_mm == pytest.approx(42.52, abs=0.01)
    assert lim.max_pin_step_mm == 60.0
    assert lim.binding_pin_step_mm == pytest.approx(lim.tilt_as_step_mm)
    assert lim.binding_limit == "tilt"


def test_a_step_between_the_two_limits_is_refused_by_both_layers():
    """42.5 와 60 사이 — 옛 게이트는 통과시키고 기계는 떨어뜨리던 구간이다."""
    b = bed()
    heights = [b.actuator.fixed_rise_mm] * (b.nx * b.ny)
    for ix in range(b.nx):
        heights[b.nx + ix] += 50.0  # 42.5 < 50 < 60

    gate = check_fabricability(heights, b.nx, b.ny, b.spacing_mm, limits_from_bed(b))
    machine = build_job(heights, b)
    assert machine.checks.ok is False
    assert gate.is_fabricable is False, "게이트가 기계보다 관대하다"
    assert any("기울기" in v for v in gate.violations), gate.violations


def test_the_gate_reports_the_tilt_it_measured_not_just_the_step():
    b = bed()
    heights = [b.actuator.fixed_rise_mm] * (b.nx * b.ny)
    heights[7] += 100.0
    gate = check_fabricability(heights, b.nx, b.ny, b.spacing_mm, limits_from_bed(b))
    assert gate.max_tilt_deg == pytest.approx(math.degrees(math.atan(100.0 / 200.0)))
    assert gate.max_tilt_limit_deg == 12.0
    assert gate.binding_limit == "tilt"
