"""Machine job endpoints — 핀 높이를 축 명령으로.

`core/machine` 을 그대로 부른다. 여기에는 계산이 없다 — 어댑터다.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from api.schemas.machine import (
    AxisCommandSchema,
    BedSpecResponse,
    CheckReportSchema,
    MoldJobRequest,
    MoldJobResponse,
    PairViolationSchema,
    SequenceRequest,
    SequenceResponse,
    StrokeViolationSchema,
)
from core.machine.addressing import describe
from core.machine.calibration import Calibration, CalibrationError
from core.machine.export import job_to_csv, jobs_to_csv
from core.machine.job import JobError, build_job
from core.machine.poses import PoseError, build_sequence
from core.machine.spec import DEFAULT_BED_SPEC_PATH, SpecError, load_bed_spec

router = APIRouter(prefix="/api/machine", tags=["machine"])


def _load_bed(path: str | None):
    try:
        return load_bed_spec(path or DEFAULT_BED_SPEC_PATH)
    except (SpecError, OSError) as exc:
        raise HTTPException(status_code=400, detail="베드 스펙을 읽을 수 없다: %s" % exc)


def _checks_schema(checks) -> CheckReportSchema:
    return CheckReportSchema(
        ok=checks.ok,
        summary=checks.summary(),
        stroke_min_margin_mm=checks.stroke.min_margin_mm,
        stroke_violations=[
            StrokeViolationSchema(
                axis=v.axis, ix=v.ix, iy=v.iy, stroke_mm=v.stroke_mm, end=v.end, over_mm=v.over_mm
            )
            for v in checks.stroke.violations
        ],
        neighbor_max_delta_mm=checks.neighbor.max_delta_mm,
        neighbor_margin_mm=checks.neighbor.margin_mm,
        neighbor_violations=[
            PairViolationSchema(
                axis_a=v.axis_a, axis_b=v.axis_b, delta_mm=v.delta_mm, tilt_deg=v.tilt_deg, over=v.over
            )
            for v in checks.neighbor.violations
        ],
        tilt_max_deg=checks.tilt.max_tilt_deg,
        tilt_margin_deg=checks.tilt.margin_deg,
        tilt_violations=[
            PairViolationSchema(
                axis_a=v.axis_a, axis_b=v.axis_b, delta_mm=v.delta_mm, tilt_deg=v.tilt_deg, over=v.over
            )
            for v in checks.tilt.violations
        ],
        quantization_step_mm=checks.quantization.step_mm,
        quantization_max_abs_err_mm=checks.quantization.max_abs_err_mm,
    )


@router.get("/bed", response_model=BedSpecResponse)
def get_bed_spec(spec_path: str | None = None) -> BedSpecResponse:
    """지금 쓰는 베드 스펙과 **각 숫자의 출처**."""
    bed = _load_bed(spec_path)
    doc = bed.as_dict()
    return BedSpecResponse(
        name=bed.name,
        fingerprint=bed.fingerprint(),
        nx=bed.nx,
        ny=bed.ny,
        spacing_mm=bed.spacing_mm,
        max_neighbor_delta_mm=bed.max_neighbor_delta_mm,
        origin_corner=bed.origin_corner,
        axis_order=bed.axis_order,
        addressing=describe(bed.nx, bed.ny, bed.axis_order, bed.origin_corner),
        mm_per_step=bed.actuator.mm_per_step,
        release_ready=bed.is_release_ready(),
        assumed_fields=bed.assumed_fields(),
        sources=doc["sources"],
        notes=doc.get("notes", {}),
        actuator=doc["actuator"],
    )


def _calibration(req, bed):
    if req.calibration is None:
        return None
    try:
        return Calibration(
            bed_name=req.calibration.bed_name or bed.name,
            zero_offset_mm={int(k): float(v) for k, v in req.calibration.zero_offset_mm.items()},
            measured_at=req.calibration.measured_at,
            method=req.calibration.method,
        )
    except (ValueError, CalibrationError) as exc:
        raise HTTPException(status_code=400, detail="보정표가 말이 안 된다: %s" % exc)


def _job_response(job, bed) -> MoldJobResponse:
    return MoldJobResponse(
        job_hash=job.job_hash,
        created_at=job.created_at,
        panel_name=job.panel_name,
        grid_order=job.grid_order,
        pass_index=job.pass_index,
        release=job.release,
        addressing=job.addressing_line(),
        bed_name=bed.name,
        bed_fingerprint=bed.fingerprint(),
        assumed_fields=bed.assumed_fields(),
        warnings=job.warnings,
        checks=_checks_schema(job.checks),
        commands=[AxisCommandSchema(**c.as_row()) for c in job.commands],
        csv=job_to_csv(job),
    )


@router.post("/sequence", response_model=SequenceResponse)
def create_sequence(req: SequenceRequest) -> SequenceResponse:
    """받는 자세(pass 0) → 성형 자세(pass 1). 이동 시간은 직전 자세에서 잰다."""
    bed = _load_bed(req.bed_spec_path)
    try:
        jobs = build_sequence(
            bed,
            req.pin_heights,
            receive_height_mm=req.receive_height_mm,
            calibration=_calibration(req, bed),
            grid_order=req.grid_order,
            clamp=req.clamp,
            panel_name=req.panel_name or "panel",
        )
    except (JobError, PoseError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return SequenceResponse(
        passes=[_job_response(j, bed) for j in jobs],
        total_seconds=sum(j.checks.move.seconds for j in jobs),
        csv=jobs_to_csv(jobs),
    )


@router.post("/job", response_model=MoldJobResponse)
def create_job(req: MoldJobRequest) -> MoldJobResponse:
    """핀 높이에서 job 을 만든다. 저장하지 않는다 — 순수 변환이다."""
    bed = _load_bed(req.bed_spec_path)
    calibration = _calibration(req, bed)

    try:
        job = build_job(
            req.pin_heights,
            bed,
            calibration=calibration,
            grid_order=req.grid_order,
            clamp=req.clamp,
            panel_name=req.panel_name,
        )
    except JobError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return _job_response(job, bed)
