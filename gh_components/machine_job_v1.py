# -*- coding: utf-8 -*-
"""MachineJob v1 — 핀 높이를 축 명령으로, Grasshopper 어댑터.

GhPython RunScript:

    import sys
    ROOT = r"C:\\Users\\leeja\\Documents\\dev\\26_AdaptiveMold_development"
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)

    from gh_components.machine_job_v1 import ghpython_run

    out = ghpython_run(pin_heights, bed_spec_path, calibration_path,
                       grid_order, panel_name, receive_height, clamp,
                       out_dir, compute, ghenv.Component)
    axes, strokes_mm, steps, csv = out.axes, out.strokes_mm, out.steps, out.csv
    job_hash, info, ok, release = out.job_hash, out.info, out.ok, out.release

──────────────────────────────────────────────────────────
라이노가 없어도 돈다
──────────────────────────────────────────────────────────

`core/machine` 과 `core/geometry/fabricability` 는 RhinoCommon 을 안 쓴다.
그래서 이 어댑터는 **캔버스 없이 pytest 로 검증된다** — 라이노를 기다리는
것은 컴포넌트를 얹는 일뿐이다.

**예외로 죽지 않는다.** GH 안에서 예외가 나면 컴포넌트가 빨개지고 이유는
말풍선 안에 숨는다. 여기서는 실패도 `info` 와 `ok` 로 돌려준다 — 출력이
비어 있고 이유가 글로 나오는 편이 낫다.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from typing import List, Optional

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core.geometry.fabricability import check_fabricability, limits_from_bed  # noqa: E402
from core.machine.calibration import CalibrationError, load_calibration  # noqa: E402
from core.machine.export import jobs_to_csv, write_job  # noqa: E402
from core.machine.job import JobError, build_job  # noqa: E402
from core.machine.poses import PoseError, build_sequence  # noqa: E402
from core.machine.spec import DEFAULT_BED_SPEC_PATH, SpecError, load_bed_spec  # noqa: E402
from gh_components.gh_utils import add_remark, add_warning  # noqa: E402


@dataclass
class MachineJobOutputs:
    """GH 출력 한 벌. 전부 평평한 값이다 — 캔버스가 dataclass 를 못 받는다."""

    axes: List[int] = field(default_factory=list)
    strokes_mm: List[float] = field(default_factory=list)
    steps: List[int] = field(default_factory=list)
    achieved_mm: List[float] = field(default_factory=list)
    csv: str = ""
    job_hash: str = ""
    info: str = ""
    warnings: List[str] = field(default_factory=list)
    ok: bool = False
    release: bool = False
    pass_count: int = 0
    total_seconds: float = 0.0
    files: List[str] = field(default_factory=list)
    fabricable: bool = True
    gate_violations: List[str] = field(default_factory=list)


def _fail(component, message):
    add_warning(component, message)
    return MachineJobOutputs(info=message, ok=False)


def ghpython_run(
    pin_heights=None,
    bed_spec_path=None,
    calibration_path=None,
    grid_order="row_major",
    panel_name="",
    receive_height=None,
    clamp=False,
    out_dir=None,
    compute=False,
    component=None,
):
    # type: (...) -> MachineJobOutputs
    """캔버스에서 부르는 진입점.

    Args:
        pin_heights: `AMv1 Pins` 의 `pin_heights` 출력을 그대로 꽂는다.
        receive_height: 값이 있으면 받는 자세를 앞에 붙여 두 벌로 낸다.
        compute: False 면 아무것도 안 한다 — 무거운 계산을 실수로 돌리지 않기 위해.
    """
    if not compute:
        return MachineJobOutputs(info="compute 가 False 다 — 켜면 계산한다.")

    heights = list(pin_heights or [])
    if not heights:
        return _fail(component, "pin_heights 가 비었다.")

    try:
        bed = load_bed_spec(bed_spec_path or DEFAULT_BED_SPEC_PATH)
    except (SpecError, OSError, IOError) as exc:
        return _fail(component, "베드 스펙을 읽을 수 없다: %s" % exc)

    calibration = None
    if calibration_path:
        try:
            calibration = load_calibration(calibration_path)
        except (CalibrationError, OSError, IOError) as exc:
            return _fail(component, "보정표를 읽을 수 없다: %s" % exc)

    # 상류 게이트를 먼저 본다 — 만들 수 없는 곡면이면 명령을 내도 소용없다.
    gate_violations = []
    fabricable = True
    try:
        gate = check_fabricability(
            heights, bed.nx, bed.ny, bed.spacing_mm, limits_from_bed(bed)
        )
        fabricable = gate.is_fabricable
        gate_violations = list(gate.violations)
    except ValueError as exc:
        return _fail(component, str(exc))

    try:
        if receive_height is None:
            jobs = [
                build_job(
                    heights,
                    bed,
                    calibration=calibration,
                    grid_order=grid_order,
                    clamp=bool(clamp),
                    panel_name=panel_name,
                )
            ]
        else:
            jobs = build_sequence(
                bed,
                heights,
                receive_height_mm=float(receive_height),
                calibration=calibration,
                grid_order=grid_order,
                clamp=bool(clamp),
                panel_name=panel_name or "panel",
            )
    except (JobError, PoseError) as exc:
        return _fail(component, str(exc))

    last = jobs[-1]
    lines = ["베드 %s (지문 %s)" % (bed.name, bed.fingerprint()), last.addressing_line()]
    if not fabricable:
        lines.append("상류 게이트 불통과: " + " / ".join(gate_violations))
    for job in jobs:
        if len(jobs) > 1:
            lines.append("pass %d — %s (%s)" % (job.pass_index, job.panel_name, job.job_hash))
        lines.append(job.checks.summary())

    warnings = []
    for job in jobs:
        for w in job.warnings:
            if w not in warnings:
                warnings.append(w)
    for w in warnings:
        add_warning(component, w)

    files = []
    if out_dir:
        try:
            for job in jobs:
                files.extend(write_job(job, out_dir))
        except (OSError, IOError) as exc:
            return _fail(component, "파일을 쓸 수 없다: %s" % exc)
        lines.append("wrote %d files → %s" % (len(files), out_dir))

    ok = all(j.checks.ok for j in jobs) and fabricable
    add_remark(component, "MachineJob v1 계산 완료. 축 %d개, %d벌." % (len(last.commands), len(jobs)))

    return MachineJobOutputs(
        axes=[c.axis for c in last.commands],
        strokes_mm=[float(c.stroke_mm) for c in last.commands],
        steps=[int(c.steps) for c in last.commands],
        achieved_mm=[float(c.achieved_pin_height_mm) for c in last.commands],
        csv=jobs_to_csv(jobs),
        job_hash=last.job_hash,
        info="\n".join(lines),
        warnings=warnings,
        ok=ok,
        release=all(j.release for j in jobs),
        pass_count=len(jobs),
        total_seconds=sum(j.checks.move.seconds for j in jobs),
        files=files,
        fabricable=fabricable,
        gate_violations=gate_violations,
    )
