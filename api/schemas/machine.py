"""Machine job REST 계약 — 핀 높이를 축 명령으로.

대시보드·GH·외부 에이전트가 **같은 계약**으로 job 을 받는다. 기하 결과를
그대로 던지면 서버가 스펙·보정·검사를 붙여 돌려준다.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class CalibrationSchema(BaseModel):
    """축별 영점 보정. 비어 있으면 전 축 0 mm 로 보되 release 는 아니다."""

    bed_name: str = ""
    zero_offset_mm: dict[str, float] = Field(default_factory=dict)
    measured_at: str = ""
    method: str = ""


class MoldJobRequest(BaseModel):
    """job 요청."""

    pin_heights: list[float] = Field(default_factory=list, description="base_plane 기준 핀 높이 mm")
    grid_order: str = Field("row_major", description="입력 목록이 격자를 도는 순서 (축 순서와 다른 것)")
    panel_name: str = ""
    clamp: bool = Field(False, description="범위를 넘는 스트로크를 한계로 자를지")
    bed_spec_path: Optional[str] = Field(None, description="베드 스펙 JSON 경로. 없으면 기본 AMv1")
    calibration: Optional[CalibrationSchema] = None


class AxisCommandSchema(BaseModel):
    """축 하나의 명령."""

    axis: int
    ix: int
    iy: int
    pin_height_mm: float
    zero_offset_mm: float
    requested_stroke_mm: float
    stroke_mm: float
    clamped: bool
    steps: int
    achieved_stroke_mm: float
    achieved_pin_height_mm: float
    error_mm: float


class StrokeViolationSchema(BaseModel):
    axis: int
    ix: int
    iy: int
    stroke_mm: float
    end: str
    over_mm: float


class PairViolationSchema(BaseModel):
    axis_a: int
    axis_b: int
    delta_mm: float
    tilt_deg: float
    over: float


class CheckReportSchema(BaseModel):
    """검사 넷. 전부 여유(margin)로 답한다."""

    ok: bool = True
    summary: str = ""
    stroke_min_margin_mm: float = 0.0
    stroke_violations: list[StrokeViolationSchema] = Field(default_factory=list)
    neighbor_max_delta_mm: float = 0.0
    neighbor_margin_mm: float = 0.0
    neighbor_violations: list[PairViolationSchema] = Field(default_factory=list)
    tilt_max_deg: float = 0.0
    tilt_margin_deg: float = 0.0
    tilt_violations: list[PairViolationSchema] = Field(default_factory=list)
    quantization_step_mm: float = 0.0
    quantization_max_abs_err_mm: float = 0.0


class MoldJobResponse(BaseModel):
    """job 응답."""

    job_hash: str = ""
    created_at: str = ""
    panel_name: str = ""
    grid_order: str = "row_major"
    pass_index: int = 0
    release: bool = False
    addressing: str = ""
    bed_name: str = ""
    bed_fingerprint: str = ""
    assumed_fields: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    checks: CheckReportSchema = Field(default_factory=CheckReportSchema)
    commands: list[AxisCommandSchema] = Field(default_factory=list)
    csv: str = Field("", description="같은 내용의 CSV. 장비 쪽이 그대로 저장한다")


class BedSpecResponse(BaseModel):
    """지금 쓰는 베드 스펙과 그 출처."""

    name: str = ""
    fingerprint: str = ""
    nx: int = 0
    ny: int = 0
    spacing_mm: float = 0.0
    max_neighbor_delta_mm: float = 0.0
    origin_corner: str = ""
    axis_order: str = ""
    addressing: str = ""
    mm_per_step: float = 0.0
    release_ready: bool = False
    assumed_fields: list[str] = Field(default_factory=list)
    sources: dict[str, str] = Field(default_factory=dict)
    notes: dict[str, str] = Field(default_factory=dict)
    actuator: dict = Field(default_factory=dict)


class SequenceRequest(MoldJobRequest):
    """공정 순서 요청 — 받는 자세를 앞에 붙여 두 벌로."""

    receive_height_mm: Optional[float] = Field(
        None, description="받는 자세의 핀 높이 mm. 생략하면 중간 스트로크"
    )


class SequenceResponse(BaseModel):
    """벌 목록 + 합계."""

    passes: list[MoldJobResponse] = Field(default_factory=list)
    total_seconds: float = 0.0
    csv: str = Field("", description="전 벌을 표 하나로. 벌 구분은 pass_index 열")


class FabricabilityRequest(BaseModel):
    """상류 게이트 요청 — 핀 높이가 이 베드로 만들어지는가."""

    pin_heights: list[float] = Field(default_factory=list)
    clamp_flags: list[bool] = Field(default_factory=list, description="상류에서 클램프된 핀")
    bed_spec_path: Optional[str] = None


class FabricabilityResponse(BaseModel):
    """`core.shared.types.FabricabilityCheck` + 어떤 한계로 쟀는지."""

    is_fabricable: bool = True
    violations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    max_pin_step_mm: float = 0.0
    max_pin_step_limit_mm: float = 0.0
    #: 평평하면 null (무한대는 JSON 에 못 싣는다).
    min_curvature_radius_mm: Optional[float] = None
    min_curvature_radius_limit_mm: float = 0.0
    out_of_bounds_pin_count: int = 0
    clamped_pin_count: int = 0
    height_band_mm: list[float] = Field(default_factory=list)
    bed_fingerprint: str = ""
