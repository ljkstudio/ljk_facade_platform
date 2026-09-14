# -*- coding: utf-8 -*-
"""job 문서 검증 — **문서 하나만으로** 참·거짓을 가린다.

job 파일은 우리 손을 떠나 제어반·PLC·엑셀을 돈다. 도중에 손으로 고쳐지거나
잘리거나 다른 job 의 CSV 와 섞여도 **알 방법이 있어야** 한다.

세 겹으로 본다:

1. **구조** — 필수 키, 형식 문자열, 명령 개수, 축 번호의 유일성.
2. **산술** — `stroke = pin_height - fixed_rise - zero_offset`,
   `steps = round(stroke / mm_per_step)`, `achieved = steps * mm_per_step`.
   행마다 다시 계산해 대조한다.
3. **지문** — `job_hash` 를 문서만으로 다시 만들어 본다. 스펙·보정표·입력
   핀 높이 중 **무엇이 바뀌어도** 해시가 달라진다.

3번이 성립하려면 입력 핀 높이가 **반올림 전 정밀도로** 문서에 있어야 한다.
명령 행의 `pin_height_mm` 은 4자리로 줄여 쓰므로 그것으로는 안 된다 —
그래서 `pin_heights` 배열이 따로 있다.

판정은 예외가 아니라 **문제 목록**으로 돌려준다. 첫 문제에서 멈추면 파일을
고칠 때마다 다시 돌려야 한다.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, List

from core.machine.addressing import AddressingError, cell_of
from core.machine.export import CSV_COLUMNS
from core.machine.spec import SpecError, bed_spec_from_dict

#: 이 모듈이 아는 형식. 올릴 때는 읽는 쪽도 같이 고쳐야 한다.
JOB_FORMAT = "amv1.moldjob/1"

_REQUIRED = (
    "format",
    "job_hash",
    "grid_order",
    "pass_index",
    "clamp",
    "panel_name",
    "pin_heights",
    "bed",
    "calibration",
    "commands",
)

#: mm 비교 허용오차. 명령 행이 4자리로 저장되므로 그 반올림보다 커야 한다.
_TOL_MM = 5e-4


def _num(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(v) or math.isinf(v)) else v


def block_fingerprint(block):
    # type: (Dict[str, Any]) -> str
    """문서 안의 한 블록(`bed`·`calibration`)의 지문.

    `BedSpec.fingerprint()` 와 **같은 값이 나와야 한다** — job 문서의 `bed`
    블록이 곧 `BedSpec.as_dict()` 이기 때문이다. 지문을 두 군데서 따로 계산하기
    시작하면 두 계산은 반드시 갈라지므로 여기 하나만 둔다.
    """
    blob = json.dumps(block, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


#: 옛 이름. 모듈 안에서만 쓴다.
_fingerprint = block_fingerprint


def recompute_job_hash(doc):
    # type: (Dict[str, Any]) -> str
    """문서만으로 `job_hash` 를 다시 만든다. `job.build_job` 과 같은 재료다."""
    from_pose = doc.get("from_pose")
    payload = {
        "spec": _fingerprint(doc["bed"]),
        "calibration": _fingerprint(doc["calibration"]),
        "grid_order": doc["grid_order"],
        "clamp": bool(doc["clamp"]),
        "panel_name": doc["panel_name"],
        "heights": ["%.6f" % float(h) for h in doc["pin_heights"]],
        "pass_index": int(doc["pass_index"]),
        "from_pose": None if from_pose is None else ["%.6f" % float(v) for v in from_pose],
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def validate_job_document(doc):
    # type: (Dict[str, Any]) -> List[str]
    """문제 목록. 비어 있으면 이 문서는 스스로 참이다."""
    problems = []
    if not isinstance(doc, dict):
        return ["job 문서가 객체가 아니다"]

    for key in _REQUIRED:
        if key not in doc:
            problems.append("필수 키가 없다: %s" % key)
    if problems:
        return problems

    if doc["format"] != JOB_FORMAT:
        problems.append(
            "모르는 format: %r (이 모듈은 %r 만 읽는다)" % (doc["format"], JOB_FORMAT)
        )
        return problems

    # ── 스펙 ────────────────────────────────────────────
    try:
        bed = bed_spec_from_dict(_bed_input(doc["bed"]))
    except SpecError as exc:
        return problems + ["bed 블록을 스펙으로 읽을 수 없다: %s" % exc]

    n = bed.nx * bed.ny
    commands = doc["commands"]
    if not isinstance(commands, list):
        return problems + ["commands 가 목록이 아니다"]
    if len(commands) != n:
        problems.append("명령 개수가 격자와 다르다: %d, 격자는 %d" % (len(commands), n))
    if len(doc["pin_heights"]) != n:
        problems.append(
            "pin_heights 개수가 격자와 다르다: %d, 격자는 %d" % (len(doc["pin_heights"]), n)
        )

    # ── 축 번호와 격자 ─────────────────────────────────
    seen = set()
    for row in commands:
        axis = row.get("axis")
        if not isinstance(axis, int) or not (0 <= axis < n):
            problems.append("축 번호가 격자 밖이다: %r" % (axis,))
            continue
        if axis in seen:
            problems.append("축 번호가 겹친다: %d" % axis)
        seen.add(axis)
        try:
            ix, iy = cell_of(axis, bed.nx, bed.ny, bed.axis_order, bed.origin_corner)
        except AddressingError as exc:
            problems.append(str(exc))
            continue
        if (row.get("ix"), row.get("iy")) != (ix, iy):
            problems.append(
                "축 %d 의 격자 셀이 스펙과 다르다: 문서 (%r, %r), 스펙 (%d, %d)"
                % (axis, row.get("ix"), row.get("iy"), ix, iy)
            )

    # ── 산술 ───────────────────────────────────────────
    # **반올림된 칸으로 다시 계산하지 않는다.** 명령 행의 `stroke_mm` 은 4자리로
    # 줄여 저장되므로 `round(stroke_mm / step)` 이 원래 `steps` 와 1 차이가 날 수
    # 있다(실측: 문서 7248 vs 재계산 7247). 기준은 **원래 정밀도가 남아 있는 곳**
    # 이어야 한다 — `pin_heights` 배열과 `calibration.zero_offset_mm`.
    step = bed.actuator.mm_per_step
    fixed = bed.actuator.fixed_rise_mm
    smax = bed.actuator.stroke_max_mm
    clamped_job = bool(doc["clamp"])
    cal_offsets = {}
    for key, value in (doc["calibration"].get("zero_offset_mm") or {}).items():
        try:
            cal_offsets[int(key)] = float(value)
        except (TypeError, ValueError):
            problems.append("보정표의 축 번호나 값을 못 읽는다: %r" % (key,))

    def _expected_stroke(axis):
        """축의 정확한 스트로크. 문서의 원래 정밀도 값만 쓴다."""
        ix, iy = cell_of(axis, bed.nx, bed.ny, bed.axis_order, bed.origin_corner)
        try:
            index = _grid_index(ix, iy, bed.nx, bed.ny, doc["grid_order"])
        except AddressingError:
            return None
        if not (0 <= index < len(doc["pin_heights"])):
            return None
        height = _num(doc["pin_heights"][index])
        if height is None:
            return None
        raw = height - fixed - cal_offsets.get(axis, 0.0)
        return max(0.0, min(smax, raw)) if clamped_job else raw

    for row in commands:
        axis = row.get("axis")
        height = _num(row.get("pin_height_mm"))
        offset = _num(row.get("zero_offset_mm"))
        requested = _num(row.get("requested_stroke_mm"))
        stroke = _num(row.get("stroke_mm"))
        steps = row.get("steps")
        achieved = _num(row.get("achieved_stroke_mm"))
        top = _num(row.get("achieved_pin_height_mm"))
        if None in (height, offset, requested, stroke, achieved, top) or not isinstance(steps, int):
            problems.append("축 %r 의 숫자가 비었거나 유한하지 않다" % (axis,))
            continue

        if abs(requested - (height - fixed - offset)) > 1e-3:
            problems.append(
                "축 %r: requested_stroke_mm 이 pin_height - fixed_rise - zero_offset 과 다르다"
                % (axis,)
            )
        if abs(steps * step - achieved) > _TOL_MM:
            problems.append("축 %r: steps 와 achieved_stroke_mm 이 안 맞는다" % (axis,))

        exact = _expected_stroke(axis) if isinstance(axis, int) else None
        if exact is None:
            problems.append("축 %r: pin_heights 에서 이 축의 입력을 못 찾는다" % (axis,))
        else:
            if abs(stroke - exact) > _TOL_MM:
                problems.append(
                    "축 %r: 스트로크가 입력과 안 맞는다 (행 %.4f, 입력에서 계산 %.4f)"
                    % (axis, stroke, exact)
                )
            if steps != int(round(exact / step)):
                problems.append(
                    "축 %r: steps 가 입력에서 계산한 값과 다르다 (문서 %d, 계산 %d)"
                    % (axis, steps, int(round(exact / step)))
                )
        if abs(top - (fixed + offset + achieved)) > _TOL_MM:
            problems.append("축 %r: achieved_pin_height_mm 이 사슬과 안 맞는다" % (axis,))
        if not row.get("clamped") and not (-_TOL_MM <= stroke <= smax + _TOL_MM):
            problems.append(
                "축 %r: 스트로크 %.3f 가 범위 밖인데 clamped 표시가 없다" % (axis, stroke)
            )

    # ── 지문 ───────────────────────────────────────────
    try:
        expected = recompute_job_hash(doc)
    except (KeyError, TypeError, ValueError) as exc:
        problems.append("job_hash 를 다시 계산할 수 없다: %s" % exc)
    else:
        if expected != doc["job_hash"]:
            problems.append(
                "job_hash 가 내용과 안 맞는다: 문서 %s, 계산 %s — 스펙·보정표·핀 높이 중 "
                "무언가가 손으로 고쳐졌거나 파일이 깨졌다" % (doc["job_hash"], expected)
            )

    return problems


def _grid_index(ix, iy, nx, ny, grid_order):
    """격자 셀을 입력 배열의 자리로. `job.build_job` 과 같은 규칙이다."""
    from core.machine.addressing import axis_of

    return axis_of(ix, iy, nx, ny, grid_order, "x0y0")


def _bed_input(block):
    """`BedSpec.as_dict()` 산출물을 로더가 먹는 형태로 되돌린다."""
    actuator = dict(block.get("actuator", {}))
    actuator.pop("mm_per_step", None)          # 파생값이라 로더가 안 받는다
    actuator.pop("effective_speed_mm_s", None)
    out = {k: v for k, v in block.items() if k not in ("sources", "notes", "actuator")}
    out["actuator"] = actuator
    out["_sources"] = block.get("sources", {})
    out["_notes"] = block.get("notes", {})
    return out


def validate_csv_against_document(doc, csv_text):
    # type: (Dict[str, Any], str) -> List[str]
    """CSV 가 같은 job 의 같은 내용인가. 섞이거나 잘린 것을 잡는다."""
    problems = []
    lines = (csv_text or "").strip().splitlines()
    if not lines:
        return ["CSV 가 비었다"]
    if tuple(lines[0].split(",")) != CSV_COLUMNS:
        return ["CSV 머리글이 다르다: %s" % lines[0]]

    rows = [ln.split(",") for ln in lines[1:]]
    idx = {name: i for i, name in enumerate(CSV_COLUMNS)}
    mine = [r for r in rows if r[idx["job_hash"]] == doc["job_hash"]]
    if not mine:
        found = sorted({r[idx["job_hash"]] for r in rows})
        return [
            "CSV 에 이 job 의 행이 없다 — job_hash 가 다르다: 문서 %s, CSV %s"
            % (doc["job_hash"], ", ".join(found) or "(없음)")
        ]
    if len(mine) != len(doc["commands"]):
        problems.append(
            "CSV 행 수가 명령 수와 다르다: %d vs %d" % (len(mine), len(doc["commands"]))
        )

    by_axis = {int(c["axis"]): c for c in doc["commands"]}
    for row in mine:
        try:
            axis = int(row[idx["axis"]])
        except ValueError:
            problems.append("CSV 축 번호를 못 읽는다: %r" % row[idx["axis"]])
            continue
        cmd = by_axis.get(axis)
        if cmd is None:
            problems.append("CSV 에 문서에 없는 축이 있다: %d" % axis)
            continue
        if int(row[idx["steps"]]) != int(cmd["steps"]):
            problems.append("축 %d: CSV 와 문서의 steps 가 다르다" % axis)
        csv_stroke = _num(row[idx["stroke_mm"]])
        if csv_stroke is None or abs(csv_stroke - float(cmd["stroke_mm"])) > _TOL_MM:
            problems.append("축 %d: CSV 와 문서의 stroke_mm 이 다르다" % axis)
    return problems


def validate_job_file(path):
    # type: (str) -> List[str]
    """파일 하나를 검증한다."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, IOError) as exc:
        return ["파일을 못 읽는다: %s" % exc]
    except ValueError as exc:
        return ["JSON 이 아니다: %s" % exc]
    return validate_job_document(doc)
