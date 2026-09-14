# -*- coding: utf-8 -*-
"""라이노 없이 핀 높이에서 job 을 뽑는다.

    python -m core.machine --heights plugin/fixtures/T3_hemisphere.json --panel T3
    python -m core.machine --heights heights.json --out build/jobs --clamp

`--heights` 는 셋 중 아무 형태나 받는다: 숫자 목록 / `{"pin_heights": [...]}`
/ AMv1 픽스처(`expected.pin_heights`).
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from core.machine.addressing import describe
from core.machine.calibration import load_calibration, save_calibration
from core.machine.commissioning import (
    CommissioningError,
    calibration_from_sheet,
    probe_plan,
    zero_sheet,
)
from core.machine.export import jobs_to_csv, write_job
from core.machine.homing import HomingError, homing_plan
from core.machine.job import DEFAULT_GRID_ORDER, build_job
from core.machine.poses import PoseError, build_sequence
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec
from core.machine.result import ResultError, reconcile, result_from_simulation
from core.machine.simulator import UNSPECIFIED, MissingInformation, simulate_job
from core.machine.validate import validate_job_file


def read_heights(path):
    # type: (str) -> list
    """숫자 목록을 꺼낸다. 형태를 못 알아보면 실패한다 — 추측해서 채우지 않는다."""
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if isinstance(doc, list):
        return [float(v) for v in doc]
    if isinstance(doc, dict):
        if isinstance(doc.get("pin_heights"), list):
            return [float(v) for v in doc["pin_heights"]]
        expected = doc.get("expected")
        if isinstance(expected, dict) and isinstance(expected.get("pin_heights"), list):
            return [float(v) for v in expected["pin_heights"]]
    raise SystemExit("핀 높이를 못 찾았다: %s (목록 / pin_heights / expected.pin_heights)" % path)


def main(argv=None):
    # type: (list) -> int
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser(prog="core.machine", description="핀 높이 → 축 명령")
    ap.add_argument("--heights", help="핀 높이 JSON")
    ap.add_argument(
        "--commission",
        choices=("probe", "sheet", "homing"),
        help="배선 확인(probe) · 영점 측정지(sheet) · 원점 복귀 절차(homing)",
    )
    ap.add_argument("--ingest", metavar="SHEET.CSV", help="채워진 영점 측정지를 보정표로")
    ap.add_argument("--measured-at", default="", help="--ingest 와 함께. 측정 날짜")
    ap.add_argument("--method", default="", help="--ingest 와 함께. 측정 방법")
    ap.add_argument(
        "--simulate",
        nargs="+",
        metavar="JOB.JSON",
        help="job 문서만 읽고 36축을 돌려 본다 (참조 소비자)",
    )
    ap.add_argument(
        "--fault-axis", type=int, default=None, help="--simulate 와 함께. 이상을 흉내낼 축"
    )
    ap.add_argument(
        "--fault-at", type=float, default=None, help="--simulate 와 함께. 이상 시각 (s)"
    )
    ap.add_argument(
        "--emit-result",
        metavar="DIR",
        help="--simulate 와 함께. 시뮬레이션 결과를 완료 보고서로 쓴다",
    )
    ap.add_argument(
        "--reconcile",
        nargs=2,
        metavar=("JOB.JSON", "RESULT.JSON"),
        help="명령과 보고를 맞대어 본다",
    )
    ap.add_argument(
        "--verify",
        nargs="+",
        metavar="JOB.JSON",
        help="이미 만들어진 job 파일을 검증한다 (구조·산술·지문). 다른 인자는 무시",
    )
    ap.add_argument(
        "--envelope",
        action="store_true",
        help="이 베드로 만들 수 있는 곡률 (구면·원통·안장) 과 캡 허용각 민감도",
    )
    ap.add_argument("--spec", default=DEFAULT_BED_SPEC_PATH, help="베드 스펙 JSON")
    ap.add_argument("--calibration", default=None, help="영점 보정표 JSON")
    ap.add_argument("--grid-order", default=DEFAULT_GRID_ORDER, help="입력 목록이 격자를 도는 순서")
    ap.add_argument("--panel", default="", help="패널 이름")
    ap.add_argument("--clamp", action="store_true", help="범위를 넘는 스트로크를 한계로 자른다")
    ap.add_argument("--out", default=None, help="job.json/csv 를 쓸 폴더. 없으면 화면에만")
    ap.add_argument(
        "--receive",
        nargs="?",
        const="mid",
        default=None,
        metavar="MM",
        help="받는 자세를 앞에 붙여 두 벌로 낸다. 값을 생략하면 중간 스트로크",
    )
    args = ap.parse_args(argv)

    if args.reconcile:
        job_path, result_path = args.reconcile
        with open(job_path, encoding="utf-8") as f:
            jdoc = json.load(f)
        with open(result_path, encoding="utf-8") as f:
            rdoc = json.load(f)
        try:
            rec = reconcile(jdoc, rdoc)
        except ResultError as exc:
            raise SystemExit(str(exc))
        print("job     %s" % jdoc["job_hash"])
        print("보고서  %s (%s)" % (rdoc.get("operator") or "-", rdoc["status"]))
        print(rec.summary())
        return 0 if rec.verdict == "ok" else 1

    if args.simulate:
        bad = 0
        for path in args.simulate:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            try:
                result = simulate_job(
                    doc, fault_axis=args.fault_axis, fault_at_s=args.fault_at
                )
            except MissingInformation as exc:
                bad += 1
                print("[STOP] %s" % path)
                print("       %s" % exc)
                continue
            print("%s %s" % ("[OK]  " if result.ok else "[FAIL]", path))
            for line in result.summary().splitlines():
                print("       %s" % line)
            if not result.ok:
                bad += 1
            if args.emit_result:
                if not os.path.isdir(args.emit_result):
                    os.makedirs(args.emit_result)
                rdoc = result_from_simulation(doc, result)
                out_path = os.path.join(
                    args.emit_result, "result_%s.json" % doc["job_hash"]
                )
                with open(out_path, "w", encoding="utf-8", newline="\n") as f:
                    json.dump(rdoc, f, ensure_ascii=False, indent=2, sort_keys=True)
                    f.write("\n")
                print("       wrote %s" % out_path)
        print("")
        print("계약이 아직 말하지 않는 것:")
        for item in UNSPECIFIED:
            print("  - %s" % item)
        return 1 if bad else 0

    if args.verify:
        bad = 0
        for path in args.verify:
            problems = validate_job_file(path)
            if problems:
                bad += 1
                print("[FAIL] %s" % path)
                for p in problems:
                    print("       %s" % p)
            else:
                print("[PASS] %s" % path)
        return 1 if bad else 0

    if args.envelope:
        from core.geometry.envelope import describe as describe_envelope, sensitivity

        bed = load_bed_spec(args.spec)
        print(describe_envelope(bed))
        print("")
        print("캡 허용각을 바꾸면 (구면 최소 반경) — **재료·관절을 고르는 표**")
        for tilt, radius, depth, binding in sensitivity(bed):
            print(
                "  %4.0f°   %7s mm   깊이 %5.1f mm   걸리는 것 %s"
                % (tilt, "%.0f" % radius if radius else "—", depth, binding)
            )
        print("")
        print("관절만 좋게 해도 이웃 단차 한계가 넘겨받는 지점에서 멈춘다 — 둘을 같이 올려야 한다.")
        return 0

    if args.commission:
        bed = load_bed_spec(args.spec)
        if args.commission == "sheet":
            sys.stdout.write(zero_sheet(bed))
            return 0
        if args.commission == "homing":
            try:
                print(homing_plan(bed).summary())
            except HomingError as exc:
                raise SystemExit(str(exc))
            return 0
        try:
            steps = probe_plan(bed)
        except CommissioningError as exc:
            raise SystemExit(str(exc))
        print("배선 확인 — %s" % describe(bed.nx, bed.ny, bed.axis_order, bed.origin_corner))
        for i, step in enumerate(steps, 1):
            print("")
            print("%d. %s" % (i, step.instruction))
            print("   job %s (축 %d 만 움직인다)" % (step.job.job_hash, step.axis))
        return 0

    if args.ingest:
        bed = load_bed_spec(args.spec)
        with open(args.ingest, encoding="utf-8") as f:
            text = f.read()
        try:
            result = calibration_from_sheet(
                bed, text, measured_at=args.measured_at, method=args.method
            )
        except CommissioningError as exc:
            raise SystemExit(str(exc))
        for w in result.warnings:
            print("[경고] %s" % w)
        out = args.out or "."
        path = os.path.join(out, "calibration_%s.json" % bed.fingerprint())
        if not os.path.isdir(out):
            os.makedirs(out)
        save_calibration(result.calibration, path)
        print("wrote %s (축 %d개)" % (path, len(result.calibration.zero_offset_mm)))
        return 0

    if not args.heights:
        ap.error("--heights, --verify, --commission, --ingest 중 하나는 필요하다")

    bed = load_bed_spec(args.spec)
    cal = load_calibration(args.calibration) if args.calibration else None
    heights = read_heights(args.heights)

    if args.receive is None:
        jobs = [
            build_job(
                heights,
                bed,
                calibration=cal,
                grid_order=args.grid_order,
                clamp=args.clamp,
                panel_name=args.panel,
            )
        ]
    else:
        height = None if args.receive == "mid" else float(args.receive)
        try:
            jobs = build_sequence(
                bed,
                heights,
                receive_height_mm=height,
                calibration=cal,
                grid_order=args.grid_order,
                clamp=args.clamp,
                panel_name=args.panel or "panel",
            )
        except PoseError as exc:
            raise SystemExit(str(exc))

    print("베드      %s  (스펙 지문 %s)" % (bed.name, bed.fingerprint()))
    print("배선      %s" % jobs[0].addressing_line())

    total = 0.0
    for job in jobs:
        label = "pass %d %s" % (job.pass_index, job.panel_name) if len(jobs) > 1 else "job"
        print("")
        print("%-9s %s  축 %d개" % (label, job.job_hash, len(job.commands)))
        print(job.checks.summary())
        total += job.checks.move.seconds
        for w in job.warnings:
            print("[경고] %s" % w)
        print("release   %s" % ("예" if job.release else "아니오"))

    if len(jobs) > 1:
        print("")
        print("합계      이동 %.1f s (%d벌)" % (total, len(jobs)))

    if args.out:
        for job in jobs:
            json_path, csv_path = write_job(job, args.out)
            print("wrote     %s" % json_path)
            print("wrote     %s" % csv_path)
    else:
        sys.stdout.write(jobs_to_csv(jobs))

    return 0 if all(j.checks.ok for j in jobs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
