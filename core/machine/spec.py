# -*- coding: utf-8 -*-
"""장비 스펙 — 숫자와 **그 숫자의 출처**를 같이 들고 다닌다.

HT63 전동실린더·86 스테퍼의 데이터시트가 아직 없다. 그런 상태에서 코드에
숫자를 박으면 그것이 실측인지 가정인지 3주 뒤에 아무도 모른다. 그래서
스펙은 코드가 아니라 JSON 에 두고, 모든 필드가 `_sources` 에 출처를 단다.

    measured    실물에서 쟀다
    datasheet   제조사 문서에 있다
    model       저장된 설계 모델에서 읽었다 (`tools/measure_bed_from_3dm.py`).
                설계 의도이지 실물이 아니다 — 조립 뒤 measured 로 덮는다
    assumed     미검증. 형상을 굴리려고 넣은 값

**출처를 안 적은 필드는 `assumed` 로 떨어진다** — 모르는 것을 아는 것으로
승격시키지 않는 방향이다. 실물에 걸어도 되는 것은 `measured`·`datasheet`
뿐이고, 나머지가 하나라도 있으면 `is_release_ready()` 가 False 이며 job
산출물이 그 목록을 싣고 다닌다.

지문(`fingerprint`)은 값뿐 아니라 **출처까지** 먹는다. 같은 400 mm 라도
"카탈로그에서 봤다"와 "그냥 그럴 것이다"는 다른 근거이고, 그 차이로 만든
job 은 다른 job 이다.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List

from core.machine.addressing import AXIS_ORDERS, ORIGIN_CORNERS

#: 출처로 인정하는 낱말. 이 밖의 낱말은 오타이거나 새 개념이다 — 둘 다 오류.
SOURCE_WORDS = ("measured", "datasheet", "model", "assumed")

#: 실물에 걸어도 되는 출처. 나머지는 release 를 막는다.
RELEASE_SOURCES = ("measured", "datasheet")

#: 출처를 안 적었을 때 떨어지는 자리.
UNKNOWN_SOURCE = "assumed"

DEFAULT_BED_SPEC_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "hardware", "amv1_bed.json"
)

_ACTUATOR_NUMBERS = (
    "stroke_max_mm",
    "fixed_rise_mm",
    "lead_mm",
    "steps_per_rev",
    "microsteps",
    "gear_ratio",
    "max_tilt_deg",
)

#: 없어도 되는 제원. 없으면 0.0(모름)이고, 있으면 양수여야 한다.
#: 검사 쪽이 0 을 "정보 없음"으로 읽는다 — 조용히 기본값을 지어내지 않는다.
_ACTUATOR_OPTIONAL = (
    "rated_thrust_n",
    "rated_speed_mm_s",
    "max_rpm",
    "position_accuracy_mm",
)

#: 로드 앞단이 핀 캡에 물리는 방식. 기울기 검사의 뜻이 여기서 갈린다.
FRONT_JOINTS = ("fork_hinge", "ball", "rigid", "unknown")
_BED_NUMBERS = ("nx", "ny", "spacing_mm", "max_neighbor_delta_mm")


class SpecError(ValueError):
    """스펙 파일이 말이 안 될 때. 조용히 기본값으로 때우지 않는다."""


@dataclass(frozen=True)
class ActuatorSpec:
    """액추에이터 한 기의 기구·구동 제원."""

    model: str
    #: 최대 스트로크 (mm). 명령 가능한 상한.
    stroke_max_mm: float
    #: 완전 수축 상태에서 핀 상단이 이미 올라와 있는 높이 (mm).
    #: 베드 상면 → 하우징 → 로드엔드 → 캡/볼 상면까지 전부 포함한다.
    fixed_rise_mm: float
    #: 스크루 리드 (mm/rev).
    lead_mm: float
    #: 모터 1회전 기본 스텝 수 (1.8° → 200).
    steps_per_rev: int
    #: 드라이버 마이크로스텝 분주.
    microsteps: int
    #: 모터 : 스크루 감속비. 1.0 이면 직결.
    gear_ratio: float
    #: 핀 캡이 기울 수 있는 최대각 (deg). `front_joint` 가 무엇이냐에 따라
    #: 이 각이 한 축에만 해당할 수도 있다 — 아래 주석 참고.
    max_tilt_deg: float

    #: 정격 추력 (N). 0 이면 모름.
    rated_thrust_n: float = 0.0
    #: 정격 이송 속도 (mm/s). 0 이면 모름.
    rated_speed_mm_s: float = 0.0
    #: 권장 최고 회전수 (rpm). 0 이면 모름.
    max_rpm: float = 0.0
    #: 카탈로그 위치 정밀도 (mm, ±). 0 이면 모름.
    position_accuracy_mm: float = 0.0
    #: 로드 앞단 관절. `fork_hinge` 는 **한 축으로만** 돈다 — 핀 베드가 요구하는
    #: 2축 기울기를 못 낸다. 이 구분이 없으면 기울기 검사가 등방이라고 거짓말한다.
    front_joint: str = "unknown"

    @property
    def effective_speed_mm_s(self):
        # type: () -> float
        """실제로 낼 수 있는 이송 속도 (mm/s). 정격과 회전수 한계 중 낮은 쪽.

        둘 다 모르면 0 — 검사 쪽이 "시간을 못 잰다"로 읽는다.
        """
        limits = []
        if self.rated_speed_mm_s > 0:
            limits.append(self.rated_speed_mm_s)
        if self.max_rpm > 0:
            limits.append(self.lead_mm * self.max_rpm / 60.0)
        return min(limits) if limits else 0.0

    @property
    def mm_per_step(self):
        # type: () -> float
        """한 스텝이 올리는 높이 (mm). 양자화 오차의 크기를 결정한다."""
        return self.lead_mm / (self.steps_per_rev * self.microsteps * self.gear_ratio)


@dataclass(frozen=True)
class BedSpec:
    """핀 베드 한 대."""

    name: str
    nx: int
    ny: int
    spacing_mm: float
    #: 이웃 핀끼리 허용하는 스트로크 단차 (mm). 탄성 중간층이 버티는 한계.
    max_neighbor_delta_mm: float
    origin_corner: str
    axis_order: str
    actuator: ActuatorSpec
    sources: Dict[str, str] = field(default_factory=dict)
    #: 필드별 근거 한 줄 (어느 문서·어느 모델에서 왔는가). 지문에 들어간다.
    notes: Dict[str, str] = field(default_factory=dict)

    # ── 출처 ────────────────────────────────────────────────
    def spec_fields(self):
        # type: () -> List[str]
        """출처를 달 수 있는 필드 이름 전부 (점 표기)."""
        out = list(_BED_NUMBERS) + ["origin_corner", "axis_order"]
        out += ["actuator." + n for n in _ACTUATOR_NUMBERS]
        out += ["actuator." + n for n in _ACTUATOR_OPTIONAL]
        out += ["actuator.front_joint"]
        return out

    def source_of(self, field_name):
        # type: (str) -> str
        """그 필드의 출처. 안 적혔으면 `assumed`."""
        if field_name not in self.spec_fields():
            raise SpecError("스펙 필드가 아니다: %r" % (field_name,))
        return self.sources.get(field_name, UNKNOWN_SOURCE)

    def note_of(self, field_name):
        # type: (str) -> str
        """그 필드의 근거 한 줄. 없으면 빈 문자열."""
        if field_name not in self.spec_fields():
            raise SpecError("스펙 필드가 아니다: %r" % (field_name,))
        return self.notes.get(field_name, "")

    def assumed_fields(self):
        # type: () -> List[str]
        """아직 미검증인 필드 목록. 비어야 실물에 쓸 수 있다."""
        return [f for f in self.spec_fields() if self.source_of(f) == UNKNOWN_SOURCE]

    def unverified_fields(self):
        # type: () -> List[str]
        """실물 근거가 없는 필드 목록 (`assumed` + `model`)."""
        return [
            f for f in self.spec_fields() if self.source_of(f) not in RELEASE_SOURCES
        ]

    def is_release_ready(self):
        # type: () -> bool
        """실물 근거 없는 필드가 하나도 없는가."""
        return not self.unverified_fields()

    # ── 지문 ────────────────────────────────────────────────
    def as_dict(self):
        # type: () -> Dict[str, Any]
        a = self.actuator
        return {
            "name": self.name,
            "nx": self.nx,
            "ny": self.ny,
            "spacing_mm": self.spacing_mm,
            "max_neighbor_delta_mm": self.max_neighbor_delta_mm,
            "origin_corner": self.origin_corner,
            "axis_order": self.axis_order,
            "actuator": {
                "model": a.model,
                "stroke_max_mm": a.stroke_max_mm,
                "fixed_rise_mm": a.fixed_rise_mm,
                "lead_mm": a.lead_mm,
                "steps_per_rev": a.steps_per_rev,
                "microsteps": a.microsteps,
                "gear_ratio": a.gear_ratio,
                "max_tilt_deg": a.max_tilt_deg,
                "rated_thrust_n": a.rated_thrust_n,
                "rated_speed_mm_s": a.rated_speed_mm_s,
                "max_rpm": a.max_rpm,
                "position_accuracy_mm": a.position_accuracy_mm,
                "front_joint": a.front_joint,
                "mm_per_step": a.mm_per_step,
                "effective_speed_mm_s": a.effective_speed_mm_s,
            },
            "sources": {f: self.source_of(f) for f in self.spec_fields()},
            "notes": {f: self.note_of(f) for f in self.spec_fields() if self.note_of(f)},
        }

    def fingerprint(self):
        # type: () -> str
        """값 + 출처의 SHA-256 앞 16자리."""
        blob = json.dumps(self.as_dict(), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


# ── 로더 ────────────────────────────────────────────────────


def _req(doc, key, where):
    if key not in doc:
        raise SpecError("%s 에 %r 가 없다" % (where, key))
    return doc[key]


def _positive(value, key, where, integer=False):
    try:
        v = int(value) if integer else float(value)
    except (TypeError, ValueError):
        raise SpecError("%s.%s 가 숫자가 아니다: %r" % (where, key, value))
    if v <= 0:
        raise SpecError("%s.%s 는 양수여야 한다: %r" % (where, key, value))
    if integer and float(value) != v:
        raise SpecError("%s.%s 는 정수여야 한다: %r" % (where, key, value))
    return v


def _optional_positive(adoc, key):
    """없으면 0.0(모름). 있으면 양수여야 한다 — 0 을 적어 넣는 것은 거부한다."""
    if key not in adoc or adoc[key] is None:
        return 0.0
    return _positive(adoc[key], key, "actuator")


def _front_joint(adoc):
    word = str(adoc.get("front_joint", "unknown"))
    if word not in FRONT_JOINTS:
        raise SpecError(
            "actuator.front_joint=%r (가능: %s)" % (word, ", ".join(FRONT_JOINTS))
        )
    return word


def bed_spec_from_dict(doc):
    # type: (Dict[str, Any]) -> BedSpec
    """dict 에서 BedSpec 을 만든다. 어긋나면 SpecError."""
    if not isinstance(doc, dict):
        raise SpecError("스펙은 객체여야 한다")

    adoc = _req(doc, "actuator", "spec")
    if not isinstance(adoc, dict):
        raise SpecError("spec.actuator 는 객체여야 한다")

    actuator = ActuatorSpec(
        model=str(_req(adoc, "model", "actuator")),
        stroke_max_mm=_positive(_req(adoc, "stroke_max_mm", "actuator"), "stroke_max_mm", "actuator"),
        fixed_rise_mm=_positive(_req(adoc, "fixed_rise_mm", "actuator"), "fixed_rise_mm", "actuator"),
        lead_mm=_positive(_req(adoc, "lead_mm", "actuator"), "lead_mm", "actuator"),
        steps_per_rev=_positive(_req(adoc, "steps_per_rev", "actuator"), "steps_per_rev", "actuator", integer=True),
        microsteps=_positive(_req(adoc, "microsteps", "actuator"), "microsteps", "actuator", integer=True),
        gear_ratio=_positive(_req(adoc, "gear_ratio", "actuator"), "gear_ratio", "actuator"),
        max_tilt_deg=_positive(_req(adoc, "max_tilt_deg", "actuator"), "max_tilt_deg", "actuator"),
        rated_thrust_n=_optional_positive(adoc, "rated_thrust_n"),
        rated_speed_mm_s=_optional_positive(adoc, "rated_speed_mm_s"),
        max_rpm=_optional_positive(adoc, "max_rpm"),
        position_accuracy_mm=_optional_positive(adoc, "position_accuracy_mm"),
        front_joint=_front_joint(adoc),
    )

    corner = str(_req(doc, "origin_corner", "spec"))
    if corner not in ORIGIN_CORNERS:
        raise SpecError(
            "origin_corner=%r (가능: %s)" % (corner, ", ".join(ORIGIN_CORNERS))
        )
    order = str(_req(doc, "axis_order", "spec"))
    if order not in AXIS_ORDERS:
        raise SpecError("axis_order=%r (가능: %s)" % (order, ", ".join(AXIS_ORDERS)))

    spec = BedSpec(
        name=str(doc.get("name", "")),
        nx=_positive(_req(doc, "nx", "spec"), "nx", "spec", integer=True),
        ny=_positive(_req(doc, "ny", "spec"), "ny", "spec", integer=True),
        spacing_mm=_positive(_req(doc, "spacing_mm", "spec"), "spacing_mm", "spec"),
        max_neighbor_delta_mm=_positive(
            _req(doc, "max_neighbor_delta_mm", "spec"), "max_neighbor_delta_mm", "spec"
        ),
        origin_corner=corner,
        axis_order=order,
        actuator=actuator,
        sources={},
    )

    raw = doc.get("_sources", {}) or {}
    if not isinstance(raw, dict):
        raise SpecError("_sources 는 객체여야 한다")
    known = set(spec.spec_fields())
    clean = {}
    for key, word in raw.items():
        if key not in known:
            # 오타에 출처를 달면 그 필드는 영원히 assumed 로 남는다 — 조용히 넘기지 않는다.
            raise SpecError("_sources 에 모르는 필드: %r" % (key,))
        if word not in SOURCE_WORDS:
            raise SpecError(
                "_sources[%r] = %r (가능: %s)" % (key, word, ", ".join(SOURCE_WORDS))
            )
        clean[key] = word
    object.__setattr__(spec, "sources", clean)

    raw_notes = doc.get("_notes", {}) or {}
    if not isinstance(raw_notes, dict):
        raise SpecError("_notes 는 객체여야 한다")
    notes = {}
    for key, text in raw_notes.items():
        if key not in known:
            raise SpecError("_notes 에 모르는 필드: %r" % (key,))
        notes[key] = str(text)
    object.__setattr__(spec, "notes", notes)
    return spec


def load_bed_spec(path=DEFAULT_BED_SPEC_PATH):
    # type: (str) -> BedSpec
    """JSON 파일에서 BedSpec 을 읽는다."""
    with open(path, encoding="utf-8") as f:
        try:
            doc = json.load(f)
        except ValueError as exc:
            raise SpecError("%s 를 읽을 수 없다: %s" % (path, exc))
    return bed_spec_from_dict(doc)
