#! /usr/bin/env python3
# -*- coding: utf-8 -*-
"""돌연변이 — 스펙·정책 값을 일부러 틀리게 바꾸고 **몇 개가 실패하는지** 잰다.

    python adaptive_mold/tools/mutate_spec.py            # 전부 (~3분)
    python adaptive_mold/tools/mutate_spec.py --quick    # 분기만 (~40초)
    python adaptive_mold/tools/mutate_spec.py --check    # 목록 점검만 (즉시)
    python adaptive_mold/tools/mutate_spec.py --only fault_continue
    python adaptive_mold/tools/mutate_spec.py --list

──────────────────────────────────────────────────────────
언제 돌리나 — 규칙
──────────────────────────────────────────────────────────

전체 suite 를 돌연변이 수만큼 돌기 때문에 매 커밋에 넣을 수 없다. 대신:

1. **`--check` 는 게이트에 들어가 있다** (`tests/machine/test_mutation_coverage.py`).
   스펙에 필드를 더하거나 낱말을 더하면 **돌연변이를 안 만든 것이 그 자리에서
   깨진다.** 즉 목록이 낡는 것은 자동으로 막힌다 — 느린 것은 실행뿐이다.
2. **`--quick` 은 정책·모드·안전 거동을 건드렸을 때.** 분기를 가진 값만 흔든다.
3. **전체는 스펙 구조가 바뀌었을 때와 릴리스 전에.** 필드 추가/삭제, 계산식
   변경, 검사 추가.

게이트가 잡아 주는 것은 **"흔들 목록이 빠짐없는가"** 이고, 실제로 흔들어
**"흔들었을 때 깨지는가"** 를 보는 것은 여전히 사람이 돌려야 한다. 둘은 다른
질문이다.

안 잡히는 돌연변이가 곧 **거짓 통과**다. 테스트가 통과한 것이 아니라
시나리오가 그 분기를 안 건드린 것이다.

──────────────────────────────────────────────────────────
두 가지 잡힘을 구별한다
──────────────────────────────────────────────────────────

값을 바꾸면 **그 값을 되읽는 테스트**는 당연히 깨진다. 그것은 "파일을
읽는다"는 증명이지 "그 값이 무언가를 바꾼다"는 증명이 아니다. 그래서:

- **echo kill** — 스펙 값을 그대로 단언하는 테스트, 그리고 스펙이 바뀌면
  무조건 깨지는 문서 게이트.
- **behaviour kill** — 계산·판정·경로가 달라져서 깨진 테스트.

**behaviour kill 이 0 이면 그 값은 아무것도 안 바꾸고 있다는 뜻이다** —
코드가 안 쓰거나, 쓰는데 테스트가 그 분기를 안 지난다.

원본 스펙 파일을 잠시 바꿔치기하므로 **반드시 `finally` 로 되돌린다.**
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SPEC = os.path.join(REPO, "core", "machine", "hardware", "amv1_bed.json")
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from core.machine.addressing import AXIS_ORDERS, ORIGIN_CORNERS  # noqa: E402
from core.machine.spec import (  # noqa: E402
    AFTER_FAULT_POLICIES,
    FAULT_RESPONSES,
    FRONT_JOINTS,
    HOMING_ORDERS,
    load_bed_spec,
)

#: 스펙 값을 되읽기만 하는 테스트. 여기서 깨지는 것은 "파일을 읽는다"의 증명이다.
#: 문서 게이트는 스펙이 바뀌면 무조건 깨지므로 같이 넣는다.
ECHO_TESTS = (
    "tests/machine/test_doc_sync.py",
    "tests/machine/test_motion_spec.py",
    "tests/machine/test_spec.py::test_repo_ships_an_amv1_bed_spec",
    "tests/machine/test_spec.py::test_amv1_grid_is_from_the_model_not_from_a_ruler",
    "tests/machine/test_actuator_datasheet.py::test_stroke_lead_and_step_angle_are_datasheet_now",
    "tests/machine/test_actuator_datasheet.py::test_thrust_speed_and_accuracy_came_from_the_quotation",
    "tests/machine/test_actuator_datasheet.py::test_front_joint_is_a_fork_hinge_not_a_ball",
    "tests/machine/test_measure_from_3dm.py::test_spec_json_agrees_with_the_model",
    "tests/api/test_machine.py::test_bed_endpoint_reports_sources_not_just_numbers",
    "tests/api/test_machine.py::test_bed_notes_explain_why_a_field_is_unverified",
)

#: (이름, 점 표기 경로, 바꿀 값, 무엇을 흔드는가)
MUTANTS = (
    ("fault_continue", "motion.fault_response", "hold_faulted_continue_others",
     "이상 시 나머지 축을 계속 보낸다 — 안전 분기"),
    ("fault_ignore", "motion.fault_response", "continue_all",
     "이상을 무시한다 — 안전 분기"),
    ("trust_stopped", "motion.after_fault", "trust_stopped_pose",
     "이상 정지 뒤 멈춘 자세를 믿는다 — 안전 분기"),
    ("homing_rows", "motion.homing_order", "row_by_row",
     "원점 복귀를 행 단위로 — 절차 분기"),
    ("homing_one", "motion.homing_order", "one_at_a_time",
     "원점 복귀를 한 축씩 — 절차 분기"),
    ("accel_unknown", "motion.accel_time_s", None,
     "가속도를 모름으로 — 등속 분기"),
    ("accel_slow", "motion.accel_time_s", 2.0,
     "가속을 4배 느리게 — 시간 계산"),
    ("homing_fast", "motion.homing_speed_ratio", 1.0,
     "원점 복귀를 정격 속도로 — 절차 시간"),
    ("homing_backoff", "motion.homing_backoff_mm", 20.0,
     "되물림을 10배로 — 절차 시간"),
    ("axis_serpentine", "axis_order", "serpentine",
     "축 번호를 지그재그로 — 배선 분기"),
    ("axis_columns", "axis_order", "column_major",
     "축 번호를 열 우선으로 — 배선 분기"),
    ("origin_mirror", "origin_corner", "x1y1",
     "축 0 을 반대 모서리로 — 거울상"),
    ("origin_flip_x", "origin_corner", "x1y0",
     "축 0 을 X 반대편으로 — 좌우 거울상"),
    ("origin_flip_y", "origin_corner", "x0y1",
     "축 0 을 Y 반대편으로 — 상하 거울상"),
    ("front_ball", "actuator.front_joint", "ball",
     "앞단을 볼조인트로 — 경고 분기"),
    ("front_rigid", "actuator.front_joint", "rigid",
     "앞단을 고정으로 — 기울기 경고 분기"),
    ("front_unknown", "actuator.front_joint", "unknown",
     "앞단을 모름으로 — 경고 분기"),
    ("neighbor_loose", "max_neighbor_delta_mm", 600.0,
     "이웃 단차 한계를 10배로 — 판정이 전부 통과로"),
    ("tilt_loose", "actuator.max_tilt_deg", 89.0,
     "캡 허용각을 거의 직각으로 — 기울기 판정 무력화"),
    ("stroke_huge", "actuator.stroke_max_mm", 2000.0,
     "스트로크를 5배로 — 범위 검사 무력화"),
    ("datum_shift", "actuator.fixed_rise_mm", 131.5,
     "수축 시 핀 상단을 100 mm 올림 — 좌표 사슬 전체"),
    ("accuracy_loose", "actuator.position_accuracy_mm", 10.0,
     "위치 정밀도를 1000배로 — 대조 공차"),
    ("microsteps", "actuator.microsteps", 16,
     "마이크로스텝을 2배로 — 스텝 수 전체"),
    ("spacing_half", "spacing_mm", 100.0,
     "핀 간격을 반으로 — 기울기 계산"),
    ("speed_half", "actuator.rated_speed_mm_s", 10.0,
     "정격 속도를 반으로 — 시간 전체"),
    ("grid_5x5", "nx", 5, "격자를 5열로 — 개수 검사 전체"),
    ("grid_5_rows", "ny", 5, "격자를 5행으로 — 개수 검사 전체"),
    ("lead_double", "actuator.lead_mm", 10.0, "리드를 2배로 — 스텝 수"),
    ("steps_per_rev", "actuator.steps_per_rev", 400, "스텝각을 0.9도로 — 스텝 수"),
    ("gear_ratio", "actuator.gear_ratio", 2.0, "감속비 2 — 스텝 수"),
    ("rpm_limit", "actuator.max_rpm", 60.0, "회전수 한계를 낮춰 그쪽이 속도를 지배하게"),
    ("thrust_zero", "actuator.rated_thrust_n", 1.0, "정격 추력을 1 N 으로 — 아무도 안 보는가"),
    ("source_downgrade", "_sources.actuator.stroke_max_mm", "assumed",
     "datasheet 를 assumed 로 — 출처가 판정에 쓰이는가"),
    ("policy_downgrade", "_sources.motion.fault_response", "assumed",
     "policy 를 assumed 로 — release 조건이 반응하는가"),
)


#: 분기를 가진 값 — 정책·모드·안전 거동. `--quick` 이 이것만 흔든다.
#: **여기부터 본다.** 숫자가 틀리면 결과가 이상해지지만, 분기가 틀리면
#: 결과가 **멀쩡해 보이면서** 틀린다(거울상 패널, 이상 무시).
BRANCH_FIELDS = (
    "motion.fault_response",
    "motion.after_fault",
    "motion.homing_order",
    "axis_order",
    "origin_corner",
    "actuator.front_joint",
)

#: 낱말이 정해져 있는 필드 → 가능한 값 전부.
#: 출하값 말고 **나머지를 전부 한 번씩** 흔들어야 한다 — 한 번도 안 흔든 낱말은
#: 아무 시나리오도 그 갈래를 안 지난다는 뜻이고, 거기 버그가 있으면 조용히 통과한다.
ENUM_VALUES = {
    "motion.fault_response": FAULT_RESPONSES,
    "motion.after_fault": AFTER_FAULT_POLICIES,
    "motion.homing_order": HOMING_ORDERS,
    "axis_order": AXIS_ORDERS,
    "origin_corner": ORIGIN_CORNERS,
    "actuator.front_joint": FRONT_JOINTS,
}

#: 일부러 안 흔드는 필드 → 그 사유. **비어 있는 것이 정상이다.**
#: 여기 넣는 것은 "검사를 껐다"는 선언이므로 사유를 적게 강제한다.
NOT_MUTATED = {}


def coverage_gaps(fields=None):
    """돌연변이도 없고 면제 사유도 없는 스펙 필드.

    스펙에 필드를 더하고 돌연변이를 안 만들면 여기에 걸린다. 게이트가 보는 것은
    **"흔들 목록이 빠짐없는가"** 이지 "흔들었을 때 깨지는가" 가 아니다 — 뒤쪽은
    여전히 사람이 이 도구를 돌려야 안다.
    """
    if fields is None:
        fields = load_bed_spec(SPEC).spec_fields()
    shaken = set(m[1] for m in MUTANTS)
    return [f for f in fields if f not in shaken and f not in NOT_MUTATED]


def enum_gaps():
    """한 번도 안 흔들어 본 낱말. `(필드, 값)` 목록.

    출하값 하나는 흔들 수 없으므로 **값 개수 − 1** 이 요구치다. 어느 것이
    출하값인지는 보지 않는다 — 돌연변이 중에 스펙 파일이 바뀌어 있어도 답이
    같아야 게이트가 흔들리지 않는다.
    """
    by_field = {}
    for _name, dotted, value, _why in MUTANTS:
        by_field.setdefault(dotted, set()).add(value)
    out = []
    for field_name, values in sorted(ENUM_VALUES.items()):
        shaken = by_field.get(field_name, set())
        for bad in sorted(shaken - set(values)):
            out.append((field_name, "%r 은 가능한 값이 아니다" % (bad,)))
        if len(shaken & set(values)) < len(values) - 1:
            missing = sorted(set(values) - shaken)
            out.append(
                (field_name, "%d개 중 %d개만 흔든다 (후보: %s)"
                 % (len(values), len(shaken & set(values)), ", ".join(missing)))
            )
    return out


def check():
    """돌린 적 없어도 즉시 답하는 점검. 게이트는 이것을 본다."""
    problems = []
    for f in coverage_gaps():
        problems.append("돌연변이 없음: %s" % f)
    for f, why in enum_gaps():
        problems.append("낱말 미검: %s — %s" % (f, why))
    for f, why in sorted(NOT_MUTATED.items()):
        if not why:
            problems.append("면제 사유 없음: %s" % f)
    return problems


#: 문서에 실어 나르기만 하고 아직 **계산에 안 쓰는** 필드. 여기서 살아남는 것은
#: 테스트의 구멍이 아니라 "아직 쓸 데가 없다"는 사실이다. 쓰기 시작하면 빼야 한다.
CARRIED_ONLY = {
    "actuator.rated_thrust_n": "성형에 필요한 힘을 아직 모른다 — 소재 시험 뒤에 여유를 계산한다",
}


def _set(doc, dotted, value):
    # `_sources`/`_notes` 의 키는 그 자체가 점을 품은 한 덩어리다.
    if dotted.startswith("_sources.") or dotted.startswith("_notes."):
        head, key = dotted.split(".", 1)
        doc[head][key] = value
        return
    node = doc
    parts = dotted.split(".")
    for key in parts[:-1]:
        node = node[key]
    if value is None:
        node[parts[-1]] = None
    else:
        node[parts[-1]] = value


def _is_echo(node_id):
    return any(node_id.startswith(e) or node_id == e for e in ECHO_TESTS)


_FAIL = re.compile(r"^(FAILED|ERROR) (\S+)")
_TOTAL = re.compile(r"(\d+) failed[,;] (\d+) passed|(\d+) passed")


def _run_pytest():
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider"],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    failures = []
    for line in out.splitlines():
        m = _FAIL.match(line.strip())
        if m:
            failures.append(m.group(2).replace("\\", "/"))
    return failures, out


def run_mutant(name, dotted, value, why, keep_going=True):
    with io.open(SPEC, encoding="utf-8") as f:
        original = f.read()
    doc = json.loads(original)
    _set(doc, dotted, value)

    backup = tempfile.mktemp(suffix=".json")
    shutil.copy2(SPEC, backup)
    try:
        with io.open(SPEC, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        failures, _ = _run_pytest()
    finally:
        shutil.copy2(backup, SPEC)
        os.remove(backup)

    behaviour = [f for f in failures if not _is_echo(f)]
    echo = [f for f in failures if _is_echo(f)]
    return {
        "name": name,
        "field": dotted,
        "value": value,
        "why": why,
        "failures": failures,
        "behaviour": behaviour,
        "echo": echo,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="스펙 값을 흔들어 테스트가 잡는지 본다")
    ap.add_argument("--only", nargs="*", help="이 이름들만")
    ap.add_argument("--quick", action="store_true",
                    help="분기를 가진 값만 (정책·모드·안전 거동)")
    ap.add_argument("--check", action="store_true",
                    help="흔들 목록이 빠짐없는지만 즉시 점검 (테스트도 이것을 본다)")
    ap.add_argument("--list", action="store_true", help="목록만 보여준다")
    ap.add_argument("--show", type=int, default=4, help="실패 테스트를 몇 개까지 보여줄지")
    args = ap.parse_args(argv)

    if args.check:
        problems = check()
        for line in problems:
            print("  - %s" % line)
        print("돌연변이 %d개 · 스펙 필드 %d개 · 빠진 것 %d개"
              % (len(MUTANTS), len(load_bed_spec(SPEC).spec_fields()), len(problems)))
        return 1 if problems else 0

    chosen = [m for m in MUTANTS if not args.only or m[0] in args.only]
    if args.quick:
        chosen = [m for m in chosen if m[1] in BRANCH_FIELDS]
    if args.list:
        for name, dotted, value, why in chosen:
            print("%-16s %-32s → %-28s %s" % (name, dotted, value, why))
        return 0

    print("스펙 돌연변이 %d개 — 안 잡히면 그 값은 아무것도 안 바꾸고 있다" % len(chosen))
    print("")
    survivors = []
    for name, dotted, value, why in chosen:
        r = run_mutant(name, dotted, value, why)
        mark = (
            "OK  "
            if r["behaviour"]
            else ("CARRY" if r["field"] in CARRIED_ONLY else "SURVIVED")
        )
        print(
            "[%s] %-16s %s = %s"
            % (mark, name, dotted, value)
        )
        print(
            "           행동 %d개 · 되읽기 %d개 — %s"
            % (len(r["behaviour"]), len(r["echo"]), why)
        )
        for node in r["behaviour"][: args.show]:
            print("           · %s" % node)
        if len(r["behaviour"]) > args.show:
            print("           · … 외 %d개" % (len(r["behaviour"]) - args.show))
        if not r["behaviour"]:
            if r["field"] in CARRIED_ONLY:
                print("           (실어 나르기만 하는 필드 — %s)" % CARRIED_ONLY[r["field"]])
            else:
                survivors.append(r)
        print("")

    print("살아남은 돌연변이 %d개 / %d개" % (len(survivors), len(chosen)))
    for r in survivors:
        print("  - %s (%s = %s) — %s" % (r["name"], r["field"], r["value"], r["why"]))
    return 1 if survivors else 0


if __name__ == "__main__":
    raise SystemExit(main())
