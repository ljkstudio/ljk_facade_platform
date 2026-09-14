"""Geometry gate endpoints — 이 곡면을 이 베드로 만들 수 있는가.

`core/geometry/fabricability` 를 그대로 부른다. 계산은 여기 없다.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from api.schemas.machine import FabricabilityRequest, FabricabilityResponse
from core.geometry.fabricability import check_fabricability, limits_from_bed
from core.machine.spec import DEFAULT_BED_SPEC_PATH, SpecError, load_bed_spec

router = APIRouter(prefix="/api/geometry", tags=["geometry"])


@router.post("/fabricability", response_model=FabricabilityResponse)
def fabricability(req: FabricabilityRequest) -> FabricabilityResponse:
    """핀 높이가 베드 한계 안인가. 한계는 베드 스펙에서 내려온다."""
    try:
        bed = load_bed_spec(req.bed_spec_path or DEFAULT_BED_SPEC_PATH)
    except (SpecError, OSError) as exc:
        raise HTTPException(status_code=400, detail="베드 스펙을 읽을 수 없다: %s" % exc)

    limits = limits_from_bed(bed)
    try:
        result = check_fabricability(
            req.pin_heights,
            bed.nx,
            bed.ny,
            bed.spacing_mm,
            limits,
            clamp_flags=req.clamp_flags or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    radius = result.min_curvature_radius_mm
    return FabricabilityResponse(
        is_fabricable=result.is_fabricable,
        violations=result.violations,
        warnings=result.warnings,
        max_pin_step_mm=result.max_pin_step_mm,
        max_pin_step_limit_mm=result.max_pin_step_limit_mm,
        # JSON 에 inf 를 실을 수 없다 — 평평하면 null 로 내보낸다.
        min_curvature_radius_mm=None if radius == float("inf") else radius,
        min_curvature_radius_limit_mm=limits.min_curvature_radius_mm,
        out_of_bounds_pin_count=result.out_of_bounds_pin_count,
        clamped_pin_count=result.clamped_pin_count,
        height_band_mm=[limits.min_height_mm, limits.max_height_mm],
        bed_fingerprint=bed.fingerprint(),
    )
