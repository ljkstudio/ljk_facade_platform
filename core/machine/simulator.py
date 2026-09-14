# -*- coding: utf-8 -*-
"""참조 소비자 — job 문서 **하나만** 읽고 36축을 돌려 본다.

형식 명세(`docs/job-format-v1.md`)가 충분한지 확인하는 방법은 하나다:
**그 문서만 보고 장비를 움직여 보는 것.**

그래서 이 모듈은 `BedSpec` 도 `MoldJob` 도 안 쓴다. 받는 것은 `dict` 하나이고,
필요한 값이 문서에 없으면 **추측하지 않고 `MissingInformation` 을 던진다.**
그 예외 하나하나가 계약의 구멍이다 — 현장이 아니라 여기서 드러나라고 있다.

제어반을 만드는 쪽이 다른 언어로 다시 쓸 수 있는 분량으로 유지한다.

──────────────────────────────────────────────────────────
무엇을 흉내내나
──────────────────────────────────────────────────────────

- 36축이 **같은 속도로 동시에** 출발해 각자 목표에서 멈춘다(등속, 가감속 없음).
- 매 시각 축 위치에서 **이웃 단차**를 재고 한계를 넘으면 사건으로 남긴다.
- 스트로크 범위를 벗어나는 명령은 리밋으로 잡는다.

흉내내지 않는 것은 `SimResult.unspecified` 에 적어 돌려준다 — 계약이 아직
말하지 않는 것들이다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.machine.profile import move_duration, position_at
from core.machine.validate import JOB_FORMAT, validate_job_document

#: 계약이 아직 다루지 않는 것. 제어반 쪽이 스스로 정해야 하는 부분이다.
#: (홈잉·가감속·이상 시 거동은 `bed.motion` 으로 계약에 들어왔다.)
UNSPECIFIED = (
    "저크(S-커브) — 사다리꼴로 본다. S-커브를 쓰면 실제 시간은 조금 더 길다",
    "축별 속도 — 지금은 전 축이 같은 속도라고 가정한다",
    "이상 검출 방법 — 무엇을 이상으로 볼지(추력 초과·탈조·엔코더 편차)는 제어반 몫이다",
    "정지 거리 — `stop_all` 이 얼마 만에 서는지. 비상정지 감속도를 모른다",
)


class MissingInformation(ValueError):
    """문서만으로는 돌릴 수 없을 때. **계약의 구멍이다.**"""


@dataclass(frozen=True)
class SimEvent:
    kind: str           # neighbor_over | tilt_over | limit_over
    at_s: float
    detail: str


@dataclass(frozen=True)
class SimResult:
    ok: bool = True
    axes: int = 0
    seconds: float = 0.0
    max_travel_mm: float = 0.0
    endpoint_max_neighbor_mm: float = 0.0
    path_max_neighbor_mm: float = 0.0
    final_pin_top_mm: Dict[int, float] = field(default_factory=dict)
    events: List[SimEvent] = field(default_factory=list)
    unspecified: List[str] = field(default_factory=list)
    #: 이상이 났을 때의 거동. 문서의 `bed.motion.fault_response`.
    fault_response: str = ""
    #: 이상이 난 시각. 없으면 None.
    stopped_at_s: Optional[float] = None
    #: 전 축이 목표에 닿았는가.
    reached_target: bool = True
    #: 실제로 멈춘 자세에서의 이웃 단차 최댓값.
    stopped_max_neighbor_mm: float = 0.0

    def summary(self):
        # type: () -> str
        lines = [
            "축 %d개, %.1f s, 최장 이동 %.1f mm" % (self.axes, self.seconds, self.max_travel_mm),
            "이웃 단차  끝점 최대 %.1f mm · 경로 최대 %.1f mm"
            % (self.endpoint_max_neighbor_mm, self.path_max_neighbor_mm),
        ]
        if self.events:
            lines.append("사건 %d개:" % len(self.events))
            for e in self.events[:10]:
                lines.append("  [%s] t=%.2f s — %s" % (e.kind, e.at_s, e.detail))
            if len(self.events) > 10:
                lines.append("  … 외 %d개" % (len(self.events) - 10))
        else:
            lines.append("사건 없음")
        return "\n".join(lines)


def _need(doc, path, why):
    """문서에서 값을 꺼낸다. 없으면 계약의 구멍으로 보고한다."""
    node = doc
    for key in path:
        if not isinstance(node, dict) or key not in node:
            raise MissingInformation(
                "문서에 %s 가 없다 — %s" % (".".join(path), why)
            )
        node = node[key]
    return node


def simulate_job(doc, samples=256, max_events=200, fault_axis=None, fault_at_s=None):
    # type: (Dict[str, Any], int, int, Optional[int], Optional[float]) -> SimResult
    """job 문서를 실행해 본다.

    Args:
        doc: `amv1.moldjob/1` 문서. **이것 말고는 아무것도 안 본다.**
        samples: 경로를 몇 점으로 훑을지.
        fault_axis, fault_at_s: 이상을 흉내낸다. 그때 나머지 축이 어떻게 되는지는
            문서의 `bed.motion.fault_response` 가 정한다 — 시뮬레이터가 고르지 않는다.
    """
    if not isinstance(doc, dict):
        raise MissingInformation("job 문서가 객체가 아니다")
    if doc.get("format") != JOB_FORMAT:
        raise MissingInformation(
            "모르는 format: %r (이 소비자는 %r 만 읽는다)" % (doc.get("format"), JOB_FORMAT)
        )

    problems = validate_job_document(doc)
    if problems:
        raise MissingInformation(
            "검증을 통과하지 못한 문서는 돌리지 않는다: %s" % "; ".join(problems[:3])
        )

    nx = int(_need(doc, ("bed", "nx"), "격자 없이는 이웃을 못 찾는다"))
    ny = int(_need(doc, ("bed", "ny"), "격자 없이는 이웃을 못 찾는다"))
    spacing = float(_need(doc, ("bed", "spacing_mm"), "기울기를 못 잰다"))
    limit_mm = float(
        _need(doc, ("bed", "max_neighbor_delta_mm"), "이웃 단차 한계를 모른다")
    )
    actuator = _need(doc, ("bed", "actuator"), "액추에이터 제원이 없다")
    fixed = float(actuator.get("fixed_rise_mm", 0.0))
    stroke_max = float(actuator.get("stroke_max_mm", 0.0))
    tilt_limit = float(actuator.get("max_tilt_deg", 0.0))

    motion = doc["bed"].get("motion") or {}
    fault_response = str(motion.get("fault_response") or "stop_all")
    accel = float(motion.get("accel_mm_s2") or 0.0)

    speed = float(actuator.get("effective_speed_mm_s") or 0.0)
    if speed <= 0.0:
        raise MissingInformation(
            "이송 속도 제원이 없다 (bed.actuator.effective_speed_mm_s) — "
            "시간을 지어내지 않는다"
        )

    # ── 출발·도착 ───────────────────────────────────────
    by_axis = {int(c["axis"]): c for c in doc["commands"]}
    cell_of_axis = {a: (int(c["ix"]), int(c["iy"])) for a, c in by_axis.items()}
    axis_of_cell = {cell: a for a, cell in cell_of_axis.items()}

    from_pose = doc.get("from_pose")
    start = {}
    for axis, cmd in by_axis.items():
        if from_pose is None:
            start[axis] = 0.0                       # 수축에서 출발
        else:
            ix, iy = cell_of_axis[axis]
            height = float(from_pose[iy * nx + ix])
            start[axis] = height - fixed - float(cmd["zero_offset_mm"])
    target = {a: float(c["achieved_stroke_mm"]) for a, c in by_axis.items()}

    if fault_axis is not None and int(fault_axis) not in by_axis:
        raise MissingInformation(
            "이상을 낼 축 %r 이 이 job 에 없다 (0..%d)" % (fault_axis, len(by_axis) - 1)
        )

    travel = {a: abs(target[a] - start[a]) for a in by_axis}
    max_travel = max(travel.values()) if travel else 0.0
    durations = {a: move_duration(travel[a], speed, accel) for a in by_axis}
    seconds = max(durations.values()) if durations else 0.0

    events = []

    def note(kind, at_s, detail):
        if len(events) < max_events:
            events.append(SimEvent(kind, at_s, detail))

    # ── 리밋 ───────────────────────────────────────────
    for axis in sorted(by_axis):
        for label, value in (("출발", start[axis]), ("도착", target[axis])):
            if value < -1e-6 or value > stroke_max + 1e-6:
                note(
                    "limit_over",
                    0.0 if label == "출발" else seconds,
                    "축 %d 의 %s 스트로크 %.1f mm 가 범위 밖이다 (0 .. %.0f)"
                    % (axis, label, value, stroke_max),
                )

    # ── 경로를 훑는다 ──────────────────────────────────
    pairs = []
    for iy in range(ny):
        for ix in range(nx):
            for dx, dy in ((1, 0), (0, 1)):
                a = axis_of_cell.get((ix, iy))
                b = axis_of_cell.get((ix + dx, iy + dy))
                if a is not None and b is not None:
                    pairs.append((a, b))

    def pose_at(t, moving=None):
        """시각 t 의 축 위치. `moving` 이 주어지면 그 축만 움직인다."""
        out = {}
        for axis in by_axis:
            if moving is not None and axis not in moving:
                out[axis] = _frozen[axis]
                continue
            gone = position_at(t, travel[axis], speed, accel)
            direction = 1.0 if target[axis] >= start[axis] else -1.0
            out[axis] = start[axis] + direction * gone
        return out

    _frozen = {}

    def max_delta(pose):
        worst, who = 0.0, None
        for a, b in pairs:
            d = abs(pose[a] - pose[b])
            if d > worst:
                worst, who = d, (a, b)
        return worst, who

    endpoint_max = max(max_delta(pose_at(0.0))[0], max_delta(pose_at(seconds))[0])

    # ── 이상 거동 ──────────────────────────────────────
    stopped_at = None
    reached = True
    final_strokes = dict(target)
    if fault_axis is not None:
        axis = int(fault_axis)
        at = float(fault_at_s if fault_at_s is not None else seconds / 2.0)
        at = max(0.0, min(seconds, at))
        stopped_at = at
        frozen_pose = pose_at(at)
        note(
            "axis_fault",
            at,
            "축 %d 이상 — 문서의 fault_response=%s 를 따른다" % (axis, fault_response),
        )
        if fault_response == "stop_all":
            final_strokes = dict(frozen_pose)
            reached = False
        elif fault_response == "hold_faulted_continue_others":
            final_strokes = dict(target)
            final_strokes[axis] = frozen_pose[axis]
            reached = False
            note(
                "fault_continue",
                at,
                "축 %d 만 %.1f mm 에 남고 나머지는 목표까지 간다 — 판이 기운다"
                % (axis, frozen_pose[axis]),
            )
        else:  # continue_all
            note("fault_ignored", at, "이상을 무시하고 전 축이 목표까지 간다")

    stopped_max = max_delta(final_strokes)[0]
    if stopped_at is not None and stopped_max > limit_mm:
        note(
            "stopped_pose_over",
            stopped_at,
            "멈춘 자세의 이웃 단차 %.1f mm 가 한계 %.1f mm 를 넘는다"
            % (stopped_max, limit_mm),
        )

    path_max, reported = 0.0, set()
    steps = max(1, int(samples))
    for k in range(steps + 1):
        t = seconds * k / float(steps)
        pose = pose_at(t)
        worst, who = max_delta(pose)
        if worst > path_max:
            path_max = worst
        if who and worst > limit_mm and who not in reported:
            reported.add(who)
            tilt = math.degrees(math.atan2(worst, spacing))
            note(
                "neighbor_over",
                t,
                "축 %d·%d 단차 %.1f mm (한계 %.1f) — 기울기 %.1f도"
                % (who[0], who[1], worst, limit_mm, tilt),
            )
            if tilt_limit > 0 and tilt > tilt_limit:
                note(
                    "tilt_over",
                    t,
                    "축 %d·%d 기울기 %.1f도 (한계 %.1f)" % (who[0], who[1], tilt, tilt_limit),
                )

    final = {
        a: fixed + float(by_axis[a]["zero_offset_mm"]) + final_strokes[a] for a in by_axis
    }

    return SimResult(
        ok=not events,
        axes=len(by_axis),
        seconds=seconds,
        max_travel_mm=max_travel,
        endpoint_max_neighbor_mm=endpoint_max,
        path_max_neighbor_mm=path_max,
        final_pin_top_mm=final,
        events=events,
        unspecified=list(UNSPECIFIED),
        fault_response=fault_response,
        stopped_at_s=stopped_at,
        reached_target=reached,
        stopped_max_neighbor_mm=stopped_max,
    )
