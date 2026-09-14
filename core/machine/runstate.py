# -*- coding: utf-8 -*-
"""**기계가 지금 어디에 있는가** — 한 벌을 받아도 되는지 판단하는 자리.

계약(`docs/job-format-v1.md` §8)은 "한 축이 이상이면 전 축을 세운다"까지
말하고 **그 다음**을 말하지 않는다. 그런데 사고는 거기서 난다:

    이상 → 전 축 정지 → (사람이 원인을 고침) → 다음 벌을 그대로 보냄
                                                 ↑ 여기서 몰드가 뒤틀린다

멈춘 뒤의 자세는 아무도 모른다. 그 상태에서 `from_pose` 가 틀린 job 을 보내면
36축이 **각자 틀린 거리를** 움직인다. `stop_all` 이 막아 준 사고를 그 다음
명령이 다시 내는 셈이다.

──────────────────────────────────────────────────────────
지금까지 아무도 이것을 들고 있지 않았다
──────────────────────────────────────────────────────────

job 문서는 `from_pose` 를 **자기가 주장**한다. 검증기는 그 값이 도달 범위
안인지만 본다(`validate.py`). 기계가 실제로 거기 있는지는 아무도 대조하지
않았다 — 대조할 상대가 없었기 때문이다. 이 모듈이 그 상대다.

거절하는 것 다섯. 전부 **정상 범위 안에서 조용히 틀리는** 종류다:

1. **위치를 모르는데 움직이라고 한다** — 전원 직후, 또는 이상 정지 뒤
2. **주장한 출발 자세가 기계가 아는 자세와 다르다** — 스트로크가 통째로 어긋난다
3. **다른 스펙으로 만든 job** — 베드 지문이 다르면 축 번호부터 다를 수 있다
4. **받는 자세를 건너뛰고 성형 자세로 간다** — 시트가 아직 안 올라왔다
5. **움직이는 중에 다음 벌이 들어온다**

──────────────────────────────────────────────────────────
공차는 지어내지 않고 스펙에서 나온다
──────────────────────────────────────────────────────────

`from_pose` 대조 공차 = **양자화 한 칸 + 위치정밀도**. 지금 스펙에서
0.003125 + 0.01 = **0.013125 mm**. 새 숫자를 하나도 안 만든다 — 기계가
자기 자세를 이보다 정확히 알 수 없고, 이보다 큰 차이는 기계가 아는 곳과
job 이 믿는 곳이 **다르다**는 뜻이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from core.machine.poses import home_pose
from core.machine.spec import BedSpec
from core.machine.validate import block_fingerprint

#: 위치를 모르는 상태. `None` 과 빈 리스트를 헷갈리지 않도록 이름을 붙여 둔다.
UNKNOWN_POSE = None


class RunStateError(ValueError):
    """지금 상태에서 그 일을 하면 안 된다. **조용히 보정하지 않는다.**"""


@dataclass
class Machine:
    """제어반이 들고 있어야 하는 최소한의 상태.

    시뮬레이터와 같은 규율을 따른다 — job 은 **dict 로만** 받는다. 프로젝트
    자료형을 요구하기 시작하면 제어반 쪽이 이 판단을 다시 구현하게 되고,
    두 벌의 판단은 반드시 갈라진다.
    """

    bed: BedSpec
    #: 기계가 믿는 현재 핀 높이 (mm). `None` 이면 **모른다.**
    pose_mm: Optional[List[float]] = UNKNOWN_POSE
    #: 지금 움직이고 있는가.
    busy: bool = False
    #: 마지막으로 끝낸 `(패널 이름, pass_index)`. 순서 검사에 쓴다.
    last_pass: Optional[Tuple[str, int]] = None
    #: 왜 위치를 모르게 됐는지 한 줄. 거절 사유에 실어 보낸다.
    lost_because: str = "전원을 켠 뒤 원점 복귀를 안 했다"

    # ── 상태 ─────────────────────────────────────────────

    @property
    def position_known(self):
        # type: () -> bool
        return self.pose_mm is not None

    @property
    def state(self):
        # type: () -> str
        if self.busy:
            return "moving"
        return "ready" if self.position_known else "position_unknown"

    @property
    def pose_tolerance_mm(self):
        # type: () -> float
        """`from_pose` 대조 공차. **스펙에서 나오고 지어낸 값이 없다.**

        한 칸(양자화) + 위치정밀도. 기계가 자기 자세를 이보다 정확히 알 수
        없다. 정밀도를 모르면(0) 한 칸만 쓴다 — 모르는 쪽을 0 으로 읽는 것이
        공차를 넓히는 방향이 아니라 좁히는 방향이라 안전하다.
        """
        a = self.bed.actuator
        return a.mm_per_step + max(0.0, a.position_accuracy_mm)

    # ── 전이 ─────────────────────────────────────────────

    def homed(self):
        # type: () -> None
        """원점 복귀를 마쳤다. **위치를 되찾는 유일한 길이다.**"""
        self.pose_mm = home_pose(self.bed)
        self.busy = False
        self.last_pass = None
        self.lost_because = ""

    def faulted(self, reason="이상 정지"):
        # type: (str) -> None
        """이상으로 섰다.

        **기본은 위치를 잃는 것이다.** 급정지에서 탈조하면 스텝으로 센 위치가
        틀리고, 시뮬레이터가 내는 '멈춘 자세'는 **모델이지 측정이 아니다.**

        발주품 모터는 엔코더 내장 폐루프라 실제로는 위치를 들고 있을 수 있다 —
        그것은 제어반이 정지 뒤 엔코더 위치를 보고하느냐에 달렸고 아직 모른다
        (`docs/need-from-you.md` C). 확인되면 스펙에
        `motion.after_fault = "trust_stopped_pose"` 로 **명시**한다.
        """
        self.busy = False
        # 이상이 난 뒤에는 어느 쪽이든 순서가 끊긴 것으로 본다 — 받는 자세까지
        # 다시 간다. 시트가 그대로 올라앉아 있다는 보장이 없다.
        self.last_pass = None
        if self.bed.motion.after_fault == "trust_stopped_pose":
            return
        self.pose_mm = UNKNOWN_POSE
        self.lost_because = "%s — 급정지 뒤 위치를 신뢰하지 않는다" % reason

    def started(self, doc):
        # type: (Dict[str, Any]) -> List[str]
        """한 벌을 시작한다. 받아도 되는지 먼저 본다."""
        notes = self.accept(doc)
        self.busy = True
        return notes

    def finished(self, doc):
        # type: (Dict[str, Any]) -> None
        """한 벌을 끝냈다. 믿는 자세가 그 벌의 목표로 옮겨간다."""
        if not self.busy:
            raise RunStateError("시작하지 않은 벌을 끝냈다고 한다")
        self.busy = False
        self.pose_mm = [float(v) for v in doc["pin_heights"]]
        self.last_pass = (doc.get("panel_name") or "", int(doc.get("pass_index", 0)))
        self.lost_because = ""

    # ── 판정 ─────────────────────────────────────────────

    def accept(self, doc):
        # type: (Dict[str, Any]) -> List[str]
        """이 job 을 지금 보내도 되는가. 안 되면 **이유와 함께** 거절한다.

        경고는 돌려주고 거절은 던진다 — 부르는 쪽이 경고를 못 보고 지나갈
        수는 있어도, 거절을 못 보고 지나갈 수는 없게.
        """
        notes = []  # type: List[str]

        if self.busy:
            raise RunStateError("이미 한 벌이 움직이는 중이다")

        expected = self.bed.fingerprint()
        # job 문서의 `bed` 블록이 곧 `BedSpec.as_dict()` 라서 지문이 같아야 한다.
        got = block_fingerprint(doc["bed"]) if isinstance(doc.get("bed"), dict) else None
        if got is not None and got != expected:
            raise RunStateError(
                "다른 베드 스펙으로 만든 job 이다 (job %s ≠ 기계 %s) — "
                "축 번호부터 다를 수 있다" % (got, expected)
            )

        n = self.bed.nx * self.bed.ny
        heights = doc.get("pin_heights")
        if not isinstance(heights, list) or len(heights) != n:
            raise RunStateError(
                "핀 높이가 %d개여야 하는데 %s 이다"
                % (n, "없음" if heights is None else "%d개" % len(heights))
            )

        if not self.position_known:
            raise RunStateError(
                "기계가 위치를 모른다 (%s). 원점 복귀부터 하라"
                % (self.lost_because or "이유 미상")
            )

        # **순서 검사가 자세 대조보다 앞에 온다.** 받는 벌을 건너뛰면 자세도
        # 당연히 안 맞아서 두 검사가 다 걸리는데, 그때 사람에게 쓸모 있는 말은
        # "자세가 200 mm 다르다" 가 아니라 **"앞 벌을 건너뛰었다"** 다.
        # 먼저 거는 쪽이 곧 사람이 읽는 이유가 된다.
        pass_index = int(doc.get("pass_index", 0))
        panel = doc.get("panel_name") or ""
        if pass_index > 0:
            if self.last_pass is None:
                raise RunStateError(
                    "pass %d 을 먼저 보낸다 — 앞 벌(받는 자세)을 건너뛰면 "
                    "시트가 아직 안 올라와 있다" % pass_index
                )
            last_panel, last_index = self.last_pass
            if last_index != pass_index - 1:
                raise RunStateError(
                    "앞 벌이 pass %d 인데 이번은 pass %d 이다 — 순서가 끊겼다"
                    % (last_index, pass_index)
                )
            if last_panel != panel:
                # **이름이 다르다고 거절하지 않는다.** `poses.build_sequence` 가
                # 한 패널의 두 벌을 `X_receive`·`X_form` 으로 **다르게** 이름
                # 짓는다 — 이름을 맞추라고 하면 이 저장소가 만드는 바로 그
                # 순서를 거절하게 된다. 맞는 입력을 거절하는 검사는 검사가
                # 없는 것보다 나쁘다. 기하의 연속은 `from_pose` 대조가 이미
                # 본다. 여기서는 사람에게 알리기만 한다.
                notes.append(
                    "앞 벌은 %s 인데 이번은 %s 이다 — 다른 패널의 벌이 섞였을 수 있다"
                    % (last_panel or "(이름없음)", panel or "(이름없음)")
                )

        believed = list(self.pose_mm or [])
        claimed = doc.get("from_pose")
        if claimed is None:
            # 출발 자세를 안 적은 job 은 **완전 수축에서 출발한다**는 뜻이다
            # (`docs/job-format-v1.md` §4). 기계가 다른 곳에 있으면 아래에서 걸린다.
            claimed = home_pose(self.bed)
            notes.append("job 이 출발 자세를 안 적었다 — 완전 수축에서 출발하는 것으로 본다")
        if not isinstance(claimed, list) or len(claimed) != n:
            raise RunStateError(
                "출발 자세가 %d개여야 하는데 %s 이다"
                % (n, "목록이 아님" if not isinstance(claimed, list) else "%d개" % len(claimed))
            )

        tol = self.pose_tolerance_mm
        worst, worst_axis = 0.0, -1
        for axis, (c, b) in enumerate(zip(claimed, believed)):
            gap = abs(float(c) - float(b))
            if gap > worst:
                worst, worst_axis = gap, axis
        if worst > tol:
            raise RunStateError(
                "job 이 믿는 출발 자세가 기계와 다르다 — 축 %d 에서 %.4f mm "
                "(공차 %.4f mm). 스트로크가 통째로 어긋난다"
                % (worst_axis, worst, tol)
            )

        if doc.get("release") is False:
            notes.append("release=false 인 job 이다 — 형상 확인용이지 실물용이 아니다")

        return notes

    def as_dict(self):
        # type: () -> Dict[str, Any]
        return {
            "state": self.state,
            "position_known": self.position_known,
            "pose_mm": None if self.pose_mm is None else list(self.pose_mm),
            "last_pass": None if self.last_pass is None else list(self.last_pass),
            "lost_because": self.lost_because,
            "pose_tolerance_mm": self.pose_tolerance_mm,
            "after_fault": self.bed.motion.after_fault,
        }
