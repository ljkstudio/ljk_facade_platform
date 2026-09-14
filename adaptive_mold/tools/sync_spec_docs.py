#! /usr/bin/env python3
# -*- coding: utf-8 -*-
"""문서에 손으로 적은 숫자를 막는다 — 스펙 표를 코드에서 생성한다.

    python adaptive_mold/tools/sync_spec_docs.py            # 대조 (CI·테스트용)
    python adaptive_mold/tools/sync_spec_docs.py --write    # 갱신

`core/machine/README.md` 의 표는 `core/machine/hardware/amv1_bed.json` 에서
자동 생성된다. 문서와 스펙이 어긋나면 이 도구가 실패한다.

왜 필요한가: 스펙 JSON 은 측정이 들어올 때마다 바뀌는데, 문서에 적어 둔
"13개 중 4개가 model" 같은 문장은 **아무도 안 고친다.** 그리고 틀린 문서는
없는 문서보다 나쁘다 — 읽은 사람이 그것을 근거로 판단한다.

문서 전체를 생성하지는 않는다. 표시된 구간만 바꾼다:

    <!-- spec-table:begin -->
    ... 생성된 내용 ...
    <!-- spec-table:end -->
"""

from __future__ import annotations

import argparse
import io
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from core.machine.spec import (  # noqa: E402
    DEFAULT_BED_SPEC_PATH,
    RELEASE_SOURCES,
    SOURCE_WORDS,
    load_bed_spec,
)

BEGIN = "<!-- spec-table:begin -->"
END = "<!-- spec-table:end -->"

TARGETS = (os.path.join(REPO, "core", "machine", "README.md"),)

#: 사람이 읽는 이름. 없으면 필드명을 그대로 쓴다.
_LABEL = {
    "nx": "격자 nx",
    "ny": "격자 ny",
    "spacing_mm": "핀 간격 (mm)",
    "max_neighbor_delta_mm": "이웃 단차 한계 (mm)",
    "origin_corner": "축 0 모서리",
    "axis_order": "축 번호 순서",
    "actuator.stroke_max_mm": "스트로크 (mm)",
    "actuator.fixed_rise_mm": "수축 시 핀 상단 (mm)",
    "actuator.lead_mm": "볼스크루 리드 (mm)",
    "actuator.steps_per_rev": "1회전 스텝",
    "actuator.microsteps": "마이크로스텝",
    "actuator.gear_ratio": "감속비",
    "actuator.max_tilt_deg": "캡 허용각 (deg)",
    "actuator.rated_thrust_n": "정격 추력 (N)",
    "actuator.rated_speed_mm_s": "정격 속도 (mm/s)",
    "actuator.max_rpm": "권장 최고 회전수 (rpm)",
    "actuator.position_accuracy_mm": "위치 정밀도 (± mm)",
    "actuator.front_joint": "로드 앞단 관절",
    "motion.fault_response": "이상 시 나머지 축",
    "motion.homing_speed_ratio": "원점 복귀 속도 비율",
    "motion.homing_backoff_mm": "원점 되물림 (mm)",
    "motion.homing_order": "원점 복귀 단위",
    "motion.accel_time_s": "정격 속도까지 (s)",
}


def _value(spec, field_name):
    if "." in field_name:
        group, leaf = field_name.split(".", 1)
        return getattr(getattr(spec, group), leaf)
    return getattr(spec, field_name)


def _fmt(value):
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, float):
        return ("%.4f" % value).rstrip("0").rstrip(".")
    return str(value)


def render(spec):
    """스펙에서 표와 요약 문장을 만든다."""
    fields = spec.spec_fields()
    counts = {w: 0 for w in SOURCE_WORDS}
    for f in fields:
        counts[spec.source_of(f)] += 1
    verified = sum(counts[w] for w in RELEASE_SOURCES)

    lines = [
        BEGIN,
        "",
        "장비 **%s** — 베드 스펙 지문 `%s`." % (spec.actuator.model, spec.fingerprint()),
        "",
        "필드 %d개 중 **실물 근거 %d개**(%s), 나머지 %d개(%s)."
        % (
            len(fields),
            verified,
            " · ".join("%s %d" % (w, counts[w]) for w in RELEASE_SOURCES),
            len(fields) - verified,
            " · ".join(
                "%s %d" % (w, counts[w]) for w in SOURCE_WORDS if w not in RELEASE_SOURCES
            ),
        ),
        "`release` 가능: **%s**" % ("예" if spec.is_release_ready() else "아니오"),
        "",
        "| 필드 | 값 | 출처 | 근거 |",
        "|---|---|---|---|",
    ]
    for f in fields:
        note = spec.note_of(f).replace("|", "\\|")
        if len(note) > 90:
            note = note[:88] + "…"
        lines.append(
            "| `%s` | %s | `%s` | %s |"
            % (_LABEL.get(f, f), _fmt(_value(spec, f)), spec.source_of(f), note or "—")
        )
    lines += [
        "",
        "파생값: 스텝당 **%.6g mm**, 실효 이송 속도 **%s**."
        % (
            spec.actuator.mm_per_step,
            ("%.1f mm/s" % spec.actuator.effective_speed_mm_s)
            if spec.actuator.effective_speed_mm_s
            else "모름",
        ),
        "",
        "> 이 구간은 `adaptive_mold/tools/sync_spec_docs.py` 가 생성한다. 손으로 고치지 말 것.",
        "",
        END,
    ]
    return "\n".join(lines)


def _splice(text, block):
    if BEGIN not in text or END not in text:
        raise SystemExit("표시 구간이 없다: %s / %s" % (BEGIN, END))
    head = text.split(BEGIN)[0]
    tail = text.split(END, 1)[1]
    return head + block + tail


def main(argv=None):
    ap = argparse.ArgumentParser(description="스펙 표를 문서에 동기화")
    ap.add_argument("--write", action="store_true", help="문서를 갱신한다")
    ap.add_argument("--spec", default=DEFAULT_BED_SPEC_PATH)
    args = ap.parse_args(argv)

    spec = load_bed_spec(args.spec)
    block = render(spec)

    stale = []
    for path in TARGETS:
        with io.open(path, encoding="utf-8") as f:
            text = f.read()
        updated = _splice(text, block)
        if updated == text:
            continue
        stale.append(path)
        if args.write:
            with io.open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(updated)

    if not stale:
        print("[PASS] 문서의 스펙 표가 스펙 파일과 같다")
        return 0
    if args.write:
        print("updated: %s" % ", ".join(os.path.relpath(p, REPO) for p in stale))
        return 0
    print("[FAIL] 문서가 스펙과 다르다: %s" % ", ".join(os.path.relpath(p, REPO) for p in stale))
    print("       python adaptive_mold/tools/sync_spec_docs.py --write")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
