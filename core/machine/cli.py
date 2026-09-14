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
import sys

from core.machine.calibration import load_calibration
from core.machine.export import job_to_csv, write_job
from core.machine.job import DEFAULT_GRID_ORDER, build_job
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec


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
    ap.add_argument("--heights", required=True, help="핀 높이 JSON")
    ap.add_argument("--spec", default=DEFAULT_BED_SPEC_PATH, help="베드 스펙 JSON")
    ap.add_argument("--calibration", default=None, help="영점 보정표 JSON")
    ap.add_argument("--grid-order", default=DEFAULT_GRID_ORDER, help="입력 목록이 격자를 도는 순서")
    ap.add_argument("--panel", default="", help="패널 이름")
    ap.add_argument("--clamp", action="store_true", help="범위를 넘는 스트로크를 한계로 자른다")
    ap.add_argument("--out", default=None, help="job.json/csv 를 쓸 폴더. 없으면 화면에만")
    args = ap.parse_args(argv)

    bed = load_bed_spec(args.spec)
    cal = load_calibration(args.calibration) if args.calibration else None
    job = build_job(
        read_heights(args.heights),
        bed,
        calibration=cal,
        grid_order=args.grid_order,
        clamp=args.clamp,
        panel_name=args.panel,
    )

    print("베드      %s  (스펙 지문 %s)" % (bed.name, bed.fingerprint()))
    print("배선      %s" % job.addressing_line())
    print("job       %s  축 %d개" % (job.job_hash, len(job.commands)))
    print(job.checks.summary())
    for w in job.warnings:
        print("[경고] %s" % w)
    print("release   %s" % ("예" if job.release else "아니오"))

    if args.out:
        json_path, csv_path = write_job(job, args.out)
        print("wrote     %s" % json_path)
        print("wrote     %s" % csv_path)
    else:
        sys.stdout.write(job_to_csv(job))

    return 0 if job.checks.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
