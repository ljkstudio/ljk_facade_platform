# -*- coding: utf-8 -*-
"""완료 보고와 대조 — 장비가 시킨 대로 했는가.

job 을 보내는 쪽은 **끝났는지, 그리고 실제로 그 자리에 섰는지** 알 방법이
있어야 한다. 그것이 없으면 추적이 안 되고(어느 job 이 어느 패널을 만들었나),
영점 드리프트도 못 잡고, 품질 기록도 안 남는다.

형식은 `amv1.moldresult/1`. **job 문서와 짝이다** — `job_hash` 로 묶인다.
엉뚱한 job 에 붙이면 거부한다. 추적이 거짓이 되는 것이 기록이 없는 것보다 나쁘다.

시뮬레이터가 보고서를 낼 수 있으므로 **하드웨어 없이 한 바퀴가 돈다**:
job → 실행 → 보고 → 대조.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

RESULT_FORMAT = "amv1.moldresult/1"

#: 보고서가 쓸 수 있는 상태.
STATUSES = ("ok", "fault", "aborted")

_REQUIRED = ("format", "job_hash", "status", "axis_count", "axes")


class ResultError(ValueError):
    """보고서를 못 읽거나 엉뚱한 job 에 붙였을 때."""


def result_from_simulation(job_doc, sim, operator="simulator", note=""):
    # type: (Dict[str, Any], Any, str, str) -> Dict[str, Any]
    """시뮬레이션 결과를 보고서 문서로. 실기 제어반이 낼 것과 같은 형식이다."""
    axes = []
    for row in sorted(job_doc["commands"], key=lambda r: r["axis"]):
        axis = int(row["axis"])
        axes.append(
            {
                "axis": axis,
                "reached_pin_top_mm": float(sim.final_pin_top_mm[axis]),
                "steps_done": int(row["steps"]),
                "fault": "",
            }
        )
    faults = [
        {"axis": None, "kind": e.kind, "at_s": e.at_s, "detail": e.detail}
        for e in sim.events
    ]
    return {
        "format": RESULT_FORMAT,
        "job_hash": job_doc["job_hash"],
        "bed_fingerprint": _bed_fingerprint(job_doc),
        "started_at": "",
        "finished_at": "",
        "elapsed_s": float(sim.seconds),
        "status": "ok" if sim.ok else "fault",
        "axis_count": len(axes),
        "operator": operator,
        "note": note,
        "axes": axes,
        "faults": faults,
    }


def _bed_fingerprint(job_doc):
    from core.machine.validate import _fingerprint

    return _fingerprint(job_doc["bed"])


def validate_result_document(doc):
    # type: (Dict[str, Any]) -> List[str]
    """문제 목록. 비어 있으면 읽을 수 있는 보고서다."""
    problems = []
    if not isinstance(doc, dict):
        return ["보고서가 객체가 아니다"]
    for key in _REQUIRED:
        if key not in doc:
            problems.append("필수 키가 없다: %s" % key)
    if problems:
        return problems
    if doc["format"] != RESULT_FORMAT:
        return problems + [
            "모르는 format: %r (이 모듈은 %r 만 읽는다)" % (doc["format"], RESULT_FORMAT)
        ]
    if doc["status"] not in STATUSES:
        problems.append(
            "모르는 status: %r (가능: %s)" % (doc["status"], ", ".join(STATUSES))
        )
    axes = doc["axes"]
    if not isinstance(axes, list) or not axes:
        return problems + ["axes 가 비었다"]

    seen = set()
    for entry in axes:
        axis = entry.get("axis")
        if not isinstance(axis, int):
            problems.append("축 번호가 정수가 아니다: %r" % (axis,))
            continue
        if axis in seen:
            problems.append("축 %d 이 두 번 나온다" % axis)
        seen.add(axis)
        if not isinstance(entry.get("reached_pin_top_mm"), (int, float)):
            problems.append("축 %d 의 reached_pin_top_mm 이 숫자가 아니다" % axis)

    # **개수를 문서가 스스로 말해야 한다.** 축 번호 최댓값으로 추정하면
    # 마지막 축이 통째로 빠진 것을 못 잡는다.
    count = doc["axis_count"]
    if not isinstance(count, int) or count <= 0:
        problems.append("axis_count 가 양의 정수가 아니다: %r" % (count,))
        return problems
    if len(axes) != count:
        problems.append("axes 개수가 axis_count 와 다르다: %d vs %d" % (len(axes), count))
    missing = sorted(set(range(count)) - seen)
    if missing:
        problems.append(
            "보고서에 없는 축 %d개: %s" % (len(missing), ", ".join(str(a) for a in missing))
        )
    extra = sorted(seen - set(range(count)))
    if extra:
        problems.append("axis_count 밖의 축: %s" % ", ".join(str(a) for a in extra))
    return problems


@dataclass(frozen=True)
class Reconciliation:
    """명령과 실제의 차이."""

    verdict: str = "ok"          # ok | out_of_tolerance | faulted
    tolerance_mm: float = 0.0
    deviation_mm: Dict[int, float] = field(default_factory=dict)
    max_abs_deviation_mm: float = 0.0
    worst_axis: int = -1
    out_of_tolerance: List[int] = field(default_factory=list)
    faults: List[Dict[str, Any]] = field(default_factory=list)

    def summary(self):
        # type: () -> str
        return "\n".join(
            [
                "판정  %s (허용 ±%.4f mm)" % (self.verdict, self.tolerance_mm),
                "편차  최대 %.4f mm (%s) — 초과 %d개%s"
                % (
                    self.max_abs_deviation_mm,
                    ("축 %d" % self.worst_axis) if self.worst_axis >= 0 else "전 축 일치",
                    len(self.out_of_tolerance),
                    (": " + ", ".join(str(a) for a in self.out_of_tolerance))
                    if self.out_of_tolerance
                    else "",
                ),
                "이상  %d건" % len(self.faults),
            ]
        )


def reconcile(job_doc, result_doc):
    # type: (Dict[str, Any], Dict[str, Any]) -> Reconciliation
    """명령과 보고를 맞대어 본다.

    허용오차는 카탈로그 위치 정밀도(`bed.actuator.position_accuracy_mm`)다.
    그 값이 없으면 스텝 하나를 쓴다 — **지어내지 않고 문서에서 가져온다.**
    """
    problems = validate_result_document(result_doc)
    if problems:
        raise ResultError("보고서를 읽을 수 없다: %s" % "; ".join(problems[:3]))

    if result_doc["job_hash"] != job_doc["job_hash"]:
        raise ResultError(
            "다른 job 의 보고서다: job %s, 보고서 %s — 붙이면 추적이 거짓이 된다"
            % (job_doc["job_hash"], result_doc["job_hash"])
        )

    actuator = job_doc["bed"]["actuator"]
    tolerance = float(actuator.get("position_accuracy_mm") or 0.0)
    if tolerance <= 0.0:
        tolerance = float(actuator.get("mm_per_step") or 0.0)

    commanded = {int(r["axis"]): float(r["achieved_pin_height_mm"]) for r in job_doc["commands"]}
    reported = {int(a["axis"]): float(a["reached_pin_top_mm"]) for a in result_doc["axes"]}
    missing = sorted(set(commanded) - set(reported))
    if missing:
        raise ResultError(
            "보고서에 없는 축 %d개: %s" % (len(missing), ", ".join(str(a) for a in missing))
        )

    deviation = {a: reported[a] - commanded[a] for a in commanded}
    worst_axis, worst = -1, 0.0
    for axis, value in sorted(deviation.items()):
        if abs(value) > worst:
            worst, worst_axis = abs(value), axis
    out = sorted(a for a, v in deviation.items() if abs(v) > tolerance)

    faults = list(result_doc.get("faults") or [])
    if faults or result_doc["status"] != "ok":
        verdict = "faulted"
    elif out:
        verdict = "out_of_tolerance"
    else:
        verdict = "ok"

    return Reconciliation(
        verdict=verdict,
        tolerance_mm=tolerance,
        deviation_mm=deviation,
        max_abs_deviation_mm=worst,
        worst_axis=worst_axis,
        out_of_tolerance=out,
        faults=faults,
    )
