# -*- coding: utf-8 -*-
"""**이 베드로 무엇을 만들 수 있는가** — 곡률 포락선.

지금까지는 "이 곡면이 되는가"를 한 장씩 답했다(T3 반구는 안 된다). 그런데
**무엇이 되는지**는 아무도 안 적었다. 발주는 끝났고 베드는 아직 없으므로,
지금 답해 두면 바꿀 수 있는 것이 남아 있다.

──────────────────────────────────────────────────────────
지어낸 곡면이 아니라 해석적 곡면을 쓴다
──────────────────────────────────────────────────────────

`.3dm` 의 시험 곡면은 코드를 굴리려고 만든 것이라 곡률이 임의다. 대신 곡률
반경 하나로 규정되는 곡면 셋을 쓴다 — **답이 정확하고 재현된다.**

    구면   z = R − √(R² − x² − y²)     두 방향 곡률 (가장 불리)
    원통   z = R − √(R² − x²)          한 방향 곡률
    안장   z = (x² − y²) / 2R          양음 곡률

──────────────────────────────────────────────────────────
포락선은 **가정 둘**에 달려 있다
──────────────────────────────────────────────────────────

`max_neighbor_delta_mm`(60) 과 `actuator.max_tilt_deg`(12) 는 둘 다 `assumed`
다. 탄성 중간층 재료가 정해져야 나오는 값이고, **그 둘이 포락선을 통째로
바꾼다.** 그래서 이 모듈은 값 하나가 아니라 **민감도**를 낸다 — 재료를 고르는
사람이 "이만큼 좋아지면 이만큼 만들 수 있다"를 보고 고르게.

지금 스펙에서 걸리는 것은 **기울기 하나뿐**이다(200·tan 12° = 42.5 mm <
60 mm). 즉 이웃 단차 한계 60 은 아무것도 안 하고 있고, 포락선을 넓히려면
**중간층이 아니라 캡 관절**을 봐야 한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, List, Optional

from core.geometry.fabricability import check_fabricability, limits_from_bed

#: 곡률 반경을 훑는 범위 (mm). 아래로는 베드를 못 덮고 위로는 거의 평면이다.
_LO, _HI = 200.0, 100000.0
#: 이분법 반복. 반경 해상도 1 mm 이하로 떨어진다.
_STEPS = 60


def sphere(R):
    """두 방향 곡률 — 같은 반경에서 가장 불리하다."""
    return lambda x, y: R - math.sqrt(max(0.0, R * R - x * x - y * y))


def cylinder(R):
    return lambda x, y: R - math.sqrt(max(0.0, R * R - x * x))


def saddle(R):
    return lambda x, y: (x * x - y * y) / (2.0 * R)


FAMILIES = (("구면", sphere), ("원통", cylinder), ("안장", saddle))


@dataclass(frozen=True)
class Envelope:
    """한 곡면군에 대한 한계."""

    family: str
    #: 만들 수 있는 **가장 작은** 곡률 반경 (mm). 못 찾으면 None.
    min_radius_mm: Optional[float]
    #: 그 반경에서의 골 깊이 (mm) — 스트로크를 얼마나 쓰는가.
    depth_mm: float
    #: 그 반경에서 실제로 걸린 것: `tilt` | `step` | `range` | `curvature`.
    binding: str

    def line(self):
        if self.min_radius_mm is None:
            return "%s: 이 베드로는 어떤 반경도 못 만든다" % self.family
        return "%-4s 최소 반경 %7.0f mm   깊이 %5.1f mm   걸리는 것 %s" % (
            self.family, self.min_radius_mm, self.depth_mm, self.binding
        )


def heights_for(bed, f):
    # type: (object, Callable[[float, float], float]) -> List[float]
    """격자 행 우선 순서의 핀 상단 높이 (mm). 곡면의 최저점을 수축 높이에 놓는다."""
    s, nx, ny = bed.spacing_mm, bed.nx, bed.ny
    raw = []
    for iy in range(ny):
        for ix in range(nx):
            x = (ix - (nx - 1) / 2.0) * s
            y = (iy - (ny - 1) / 2.0) * s
            raw.append(f(x, y))
    lo = min(raw)
    return [bed.actuator.fixed_rise_mm + (v - lo) for v in raw]


def _binding_reason(check):
    """무엇 때문에 떨어졌나. 위반 문구가 아니라 **무엇이 쥐었나**를 돌려준다."""
    for v in check.violations:
        if "이웃 핀 단차" in v:
            return check.binding_limit          # tilt | step
        if "도달 범위" in v:
            return "range"
        if "곡률 반경" in v:
            return "curvature"
        if "고원" in v:
            return "plateau"
    return "none"


def envelope_for(bed, family_name, family):
    # type: (object, str, Callable[[float], Callable]) -> Envelope
    """이 곡면군에서 만들 수 있는 **가장 작은** 반경을 이분법으로 찾는다.

    반경이 커질수록 평평해지므로 판정은 반경에 대해 단조다 — 그래서 이분법이
    선다. 단조가 아니면 이 답은 틀린다. `tests/` 가 훑어서 확인한다.
    """
    limits = limits_from_bed(bed)

    def ok(R):
        h = heights_for(bed, family(R))
        return check_fabricability(h, bed.nx, bed.ny, bed.spacing_mm, limits)

    if not ok(_HI).is_fabricable:
        return Envelope(family_name, None, 0.0, _binding_reason(ok(_HI)))

    lo, hi = _LO, _HI
    if ok(lo).is_fabricable:
        hi = lo
    else:
        for _ in range(_STEPS):
            mid = (lo + hi) / 2.0
            if ok(mid).is_fabricable:
                hi = mid
            else:
                lo = mid

    h = heights_for(bed, family(hi))
    just_under = ok(lo) if lo < hi else ok(hi)
    return Envelope(
        family=family_name,
        min_radius_mm=hi,
        depth_mm=max(h) - min(h),
        binding=_binding_reason(just_under),
    )


def envelopes(bed):
    # type: (object) -> List[Envelope]
    return [envelope_for(bed, name, fam) for name, fam in FAMILIES]


def describe(bed):
    # type: (object) -> str
    limits = limits_from_bed(bed)
    lines = [
        "성형 가능 곡률 — %dx%d, 간격 %.0f mm, 스트로크 %.0f mm"
        % (bed.nx, bed.ny, bed.spacing_mm, bed.actuator.stroke_max_mm),
        "걸리는 단차 한계 %.1f mm (%s) — 이웃 단차 %.0f mm 와 캡 기울기 %.0f°(=%.1f mm) 중 작은 쪽"
        % (
            limits.binding_pin_step_mm,
            limits.binding_limit,
            limits.max_pin_step_mm,
            limits.max_tilt_deg,
            limits.tilt_as_step_mm,
        ),
        "",
    ]
    lines += [e.line() for e in envelopes(bed)]
    return "\n".join(lines)


def sensitivity(bed, tilts=(6.0, 9.0, 12.0, 18.0, 24.0)):
    # type: (object, tuple) -> List[tuple]
    """캡 허용각을 바꾸면 구면 최소 반경이 어떻게 움직이나.

    **재료·관절을 고르는 사람이 보는 표다.** 지금 12° 는 `assumed` 이고, 이
    표가 "이만큼 좋아지면 이만큼 만들 수 있다"를 말해 준다.
    """
    import dataclasses

    out = []
    for t in tilts:
        b = dataclasses.replace(
            bed, actuator=dataclasses.replace(bed.actuator, max_tilt_deg=t)
        )
        e = envelope_for(b, "구면", sphere)
        out.append((t, e.min_radius_mm, e.depth_mm, e.binding))
    return out
