#! /usr/bin/env python3
# -*- coding: utf-8 -*-
"""**과거에 실제로 났던 결함을 되살려, 지금 잡히는지 잰다.**

    python adaptive_mold/tools/replay_bugs.py            # 전부
    python adaptive_mold/tools/replay_bugs.py --list
    python adaptive_mold/tools/replay_bugs.py --only phase_b_rotation

──────────────────────────────────────────────────────────
돌연변이보다 근거가 분명하다
──────────────────────────────────────────────────────────

돌연변이(`mutate_spec.py`)는 **내가 생각해 낸** 틀린 값을 넣는다. 그래서
점수가 좋아도 "내가 상상한 종류의 실수는 잡힌다"까지밖에 못 말한다.

여기는 다르다. **커밋 이력의 `fix(...)` 커밋을 골라 소스 쪽 변경만 되돌린다.**
그 코드는 실제로 이 저장소에서 틀렸던 코드다 — 상상이 아니라 이력이다.

핵심은 **되돌리는 범위**다:

    소스만 되돌린다.  테스트·픽스처·문서는 지금 것을 그대로 둔다.

그 수정 커밋이 같이 넣은 테스트까지 되돌리면 "잡는 것을 지우고 안 잡힌다고
말하는" 셈이라 아무 정보가 없다. 골든 픽스처도 마찬가지다 — 옛 값으로
되돌리면 결함과 픽스처가 **같이** 옛날로 가서 대조가 통과해 버린다.

──────────────────────────────────────────────────────────
세 가지 결과를 구별한다
──────────────────────────────────────────────────────────

    CAUGHT        되살렸더니 테스트가 깨졌다 — 지금 그물이 이 결함을 막는다
    MISSED        되살렸는데 전부 통과한다 — **이 결함은 지금 다시 나도 조용하다**
    NOT-APPLIED   코드가 그때와 달라져 패치가 안 붙는다 — 점수에서 뺀다

`NOT-APPLIED` 를 실패로 세면 안 된다(그 코드는 이미 없다). 대신 **몇 개가
그렇게 빠졌는지 같이 적는다** — 빠진 것이 많으면 점수의 표본이 작다는 뜻이다.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: 되돌리지 않는 경로. **여기가 이 도구의 핵심이다.**
#: 테스트를 되돌리면 잡는 것을 지우는 것이고, 픽스처를 되돌리면 결함과 기대값이
#: 같이 옛날로 가서 대조가 통과한다. 둘 다 "안 잡혔다"를 조용히 만든다.
KEEP_TODAY = (
    "tests/",
    "test_",
    "docs/",
    "plugin/fixtures/",
    ".gitignore",
    "_build_log",
    ".gh",
    ".json",
    ".md",
    ".csproj",
    ".cs",
)

#: 되살릴 결함. **전부 이 저장소의 `fix(...)` 커밋이다** — 무엇이 틀렸었는지는
#: 그 커밋 메시지와 저널에 남아 있다.
CASES = (
    ("rayshoot", "71763e5",
     "RayShoot 반환값을 Ray3d.PointAt 에 넘긴다 — 레이가 맞는 즉시 TypeError"),
    ("encoding", "5e1a545",
     "소스에 utf-8 선언이 없다 — IronPython 2.7 에서 첫 import 실패"),
    ("phase_b_rotation", "cf388bb",
     "Phase B 가 기울기를 없애는 대신 정확히 2배로 키운다"),
    ("gh_type_hints", "6f4dc42",
     "GhPython 입력 힌트 미지정 — 지오메트리가 Guid 로 들어온다"),
    ("toolpath_gap", "c1e7d83",
     "툴패스가 공중 구간에서 끊긴다"),
    ("play_hidden", "f0e5b5b",
     "재생 전에는 로봇이 안 보인다 — 컨듀잇이 꺼져 있다"),
    ("play_unreachable", "a92cde0",
     "못 가는 위치를 화면에 안 드러낸다"),
    ("balancer_sign", "f233343",
     "밸런서 리깅 부호가 반대다"),
    ("unfold_none_penalty", "1701ee0",
     "describe() 가 wrinkle_penalty=None 에서 죽는다"),
    ("unfold_verdict", "cb1acd4",
     "미판정을 통과로 친다 — 전부 뒤집힌 경우가 통과로 나온다"),
    ("unfold_cg", "61cb1fa",
     "CG 준정부호 붕괴를 maxiter 로 신호하지 않는다 (contract 위반)"),
    ("unfold_miter", "65c0f74",
     "뾰족한 꼭짓점에서 마이터 제한이 여유 보증을 조용히 깬다"),
    ("unfold_magic", "93d8443",
     "flatten.py 의 매직 넘버"),
    ("unfold_rhino_io", "8ef0b93",
     "rhino_io 매직 넘버와 검사 상수 불일치"),
    ("invariance_cp949", "b0303c5",
     "불변 검사가 [NEW] 경로에서 cp949 em dash 로 죽는다"),
    ("csharp_alc_once", "e29f4b5",
     "C# 테스트가 세션당 한 번만 돈다 — ALC 이름 충돌"),
    ("csharp_alc_folder", "1e0d963",
     "새 Rhino 세션에서 C# 테스트가 0개 — ALC 가 폴더를 안 본다"),
    ("gh_subcategory", "4b0965e",
     "GH 서브카테고리가 흩어져 있다"),
    ("gh_tab", "25b5798",
     "GH 탭이 흩어져 있고 LoadExternalFiles 경고가 없다"),
)

#: 라이노·닷넷이 있어야만 도는 코드. 헤드리스 suite 가 **구조적으로** 못 잡는다.
#: MISSED 로 세되 따로 표시한다 — 그물이 성긴 것과 그물이 닿지 않는 것은 다르다.
NEEDS_RHINO = {
    "rayshoot", "phase_b_rotation", "gh_type_hints", "toolpath_gap",
    "play_hidden", "play_unreachable", "balancer_sign", "unfold_rhino_io",
    "csharp_alc_once", "csharp_alc_folder", "gh_subcategory", "gh_tab",
}


#: ──────────────────────────────────────────────────────────
#: 근거 둘째 — 저널에 기록된 결함
#: ──────────────────────────────────────────────────────────
#:
#: `fix(...)` 커밋으로 남은 것은 대부분 라이노 의존 코드이고 그 코드는 그 뒤
#: 다시 쓰여서 패치가 안 붙는다(실측: 19건 중 15건). 그래서 표본이 너무 작다.
#:
#: 여기는 **J-018~J-023 의 TRAP 항목**을 그 자리에 되돌린다. 전부 이 저장소에서
#: 실제로 틀렸던 코드이고 — 내가 그렇게 썼다가 고쳤다 — 고친 자리가 아직 있다.
#: 커밋 되돌리기보다 근거가 한 칸 약하다(내가 손으로 되살린다). 그래서 **점수를
#: 따로 낸다.** 섞으면 어느 쪽 근거인지 안 보인다.
#:
#: (이름, 파일, 지금 코드, 옛 결함, 저널, 무엇이 틀렸었나)
JOURNAL_DEFECTS = (
    ("steps_from_rounded", "core/machine/validate.py",
     "if steps != int(round(exact / step)):",
     "if steps != int(round(stroke / step)):",
     "J-021",
     "검증기가 4자리로 반올림된 stroke_mm 으로 steps 를 재계산한다 (문서 7248 vs 7247)"),

    ("axis_count_from_max", "core/machine/result.py",
     'count = doc["axis_count"]',
     "count = (max(seen) + 1) if seen else 0",
     "J-021",
     "축 개수를 축 번호 최댓값에서 유도한다 — 마지막 축이 빠진 것을 못 잡는다"),

    ("transition_default_axis_map", "core/machine/checks.py",
     "axis_of_cell=_bed_cell_axis(bed),",
     "axis_of_cell=None,",
     "J-020",
     "전이 검사가 베드의 축 매핑 대신 기본 row_major 로 떨어진다"),

    ("vacuous_curvature", "core/geometry/fabricability.py",
     "min_curvature_radius_mm=_radius_from_tilt(bed.spacing_mm, a.max_tilt_deg),",
     "min_curvature_radius_mm=bed.spacing_mm,",
     "J-019",
     "곡률 한계를 핀 간격으로 둔다 — 아무것도 안 거르는 공허한 한계"),

    ("missing_source_is_measured", "core/machine/spec.py",
     'UNKNOWN_SOURCE = "assumed"',
     'UNKNOWN_SOURCE = "measured"',
     "J-018",
     "출처 미기재가 measured 로 떨어진다 — 모르는 것이 실측으로 승격된다"),

    ("calibration_zero_fill", "core/machine/commissioning.py",
     """        if not raw:
            raise CommissioningError(
                "축 %d 의 measured_pin_top_mm 이 비었다 — 0 으로 채우지 않는다" % axis
            )""",
     """        if not raw:
            raw = "0" """,
     "J-020",
     "영점 측정지의 빈 칸을 0 으로 채운다 — 그 축만 조용히 보정이 안 된다"),

    ("reconcile_ignores_hash", "core/machine/result.py",
     '    if result_doc["job_hash"] != job_doc["job_hash"]:',
     "    if False:",
     "J-021",
     "다른 job 의 보고서를 붙여도 받는다 — 추적이 거짓이 된다"),

    ("csv_header_per_pass", "core/machine/export.py",
     """    lines = [",".join(CSV_COLUMNS)]
    for job in jobs:
        lines.extend(_rows(job))""",
     """    lines = []
    for job in jobs:
        lines.append(",".join(CSV_COLUMNS))
        lines.extend(_rows(job))""",
     "J-018",
     "벌마다 머리글을 또 쓴다 — 표 중간에 머리글이 나와 파서가 깨진다"),

    ("receive_pose_clamps", "core/machine/poses.py",
     """    if z < lo or z > hi:
        raise PoseError(
            "받는 높이 %.1f mm 는 도달 범위 밖이다 (%.1f .. %.1f)" % (z, lo, hi)
        )""",
     "    z = max(lo, min(hi, z))",
     "J-020",
     "도달 못 하는 받는 높이를 조용히 자른다 — 시트가 다른 높이에서 떨어진다"),

    ("homing_full_speed", "core/machine/homing.py",
     "    v = bed.motion.homing_speed_mm_s",
     "    v = bed.actuator.effective_speed_mm_s",
     "J-022",
     "원점 복귀를 정격 속도로 돈다 — 리밋 스위치를 전속으로 친다"),
)


def replay_journal(name, path, now, old, ref, why):
    """저널에 적힌 결함을 그 자리에 되돌린다."""
    full = os.path.join(REPO, path)
    clean, dirty = _tree_is_clean([path])
    if not clean:
        raise SystemExit("작업 트리가 더럽다: %s" % dirty)

    with io.open(full, encoding="utf-8") as f:
        text = f.read()
    if text.count(now) != 1:
        return {"name": name, "sha": ref, "why": why, "status": "NOT-APPLIED",
                "detail": "그 코드가 %d번 나온다 (1번이어야 한다)" % text.count(now),
                "failures": []}

    try:
        with io.open(full, "w", encoding="utf-8", newline="\n") as f:
            f.write(text.replace(now, old))
        failures = _run_pytest()
    finally:
        _git("checkout", "--", path)

    return {"name": name, "sha": ref, "why": why, "failures": failures,
            "status": "CAUGHT" if failures else "MISSED", "detail": path}


_FAIL = re.compile(r"^(FAILED|ERROR) (\S+)")


def _git(*args, **kw):
    return subprocess.run(
        ["git"] + list(args), cwd=REPO, capture_output=True, text=True,
        encoding="utf-8", errors="replace", **kw
    )


def source_files(sha):
    """그 커밋이 건드린 파일 중 **되돌릴 소스**만."""
    out = _git("show", "--name-only", "--format=", sha).stdout
    files = [f.strip() for f in out.splitlines() if f.strip()]
    keep = []
    for f in files:
        if any(bad in f for bad in KEEP_TODAY):
            continue
        keep.append(f)
    return keep


def _apply(sha, files, reverse=True):
    patch = _git("show", sha, "--", *files).stdout
    if not patch.strip():
        return False, "패치가 비었다"
    args = ["apply", "-R" if reverse else "--", "--whitespace=nowarn"]
    if reverse:
        args.append("--whitespace=nowarn")
    proc = subprocess.run(
        ["git", "apply", "-R", "--whitespace=nowarn", "-"] if reverse
        else ["git", "apply", "--whitespace=nowarn", "-"],
        cwd=REPO, input=patch, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    return proc.returncode == 0, (proc.stderr or "").strip()


def _run_pytest():
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    return [
        m.group(2).replace("\\", "/")
        for m in (_FAIL.match(line.strip()) for line in out.splitlines())
        if m
    ]


def _tree_is_clean(files):
    out = _git("status", "--porcelain", "--", *files).stdout.strip()
    return out == "", out


def replay(name, sha, why):
    files = source_files(sha)
    if not files:
        return {"name": name, "sha": sha, "why": why, "status": "NOT-APPLIED",
                "detail": "되돌릴 소스 파일이 없다 (문서·테스트·픽스처뿐)", "failures": []}

    clean, dirty = _tree_is_clean(files)
    if not clean:
        raise SystemExit("작업 트리가 더럽다 — 되돌리기 전에 커밋하라:\n%s" % dirty)

    ok, err = _apply(sha, files)
    if not ok:
        return {"name": name, "sha": sha, "why": why, "status": "NOT-APPLIED",
                "detail": "패치가 안 붙는다 (코드가 그때와 다르다)", "failures": []}

    try:
        failures = _run_pytest()
    finally:
        _git("checkout", "--", *files)

    return {
        "name": name, "sha": sha, "why": why, "failures": failures,
        "status": "CAUGHT" if failures else "MISSED",
        "detail": "%d개 파일" % len(files),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="과거 결함을 되살려 지금 잡히는지 잰다")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--show", type=int, default=3)
    ap.add_argument("--journal-only", action="store_true",
                    help="저널 결함만 (커밋 되돌리기는 건너뛴다 — 빠르다)")
    args = ap.parse_args(argv)

    chosen = [] if args.journal_only else [
        c for c in CASES if not args.only or c[0] in args.only
    ]
    journal = [d for d in JOURNAL_DEFECTS if not args.only or d[0] in args.only]
    if args.list:
        for d in journal:
            print("%-26s %-6s %s" % (d[0], d[4], d[5]))
            print("%27s %s" % ("", d[1]))
        for name, sha, why in chosen:
            print("%-20s %s  %s" % (name, sha, why))
            for f in source_files(sha):
                print("%22s %s" % ("", f))
        return 0

    print("과거 결함 %d건을 되살린다 — 소스만 되돌리고 테스트·픽스처는 오늘 것을 쓴다" % len(chosen))
    print("")

    rows = []
    for name, sha, why in chosen:
        r = replay(name, sha, why)
        rows.append(r)
        tag = "라이노 필요" if name in NEEDS_RHINO else ""
        print("[%-11s] %-20s %s  %s %s" % (r["status"], name, sha, why, tag))
        if r["status"] == "NOT-APPLIED":
            print("%15s %s" % ("", r["detail"]))
        else:
            print("%15s 실패 %d개" % ("", len(r["failures"])))
            for node in r["failures"][: args.show]:
                print("%15s · %s" % ("", node))
            if len(r["failures"]) > args.show:
                print("%15s · … 외 %d개" % ("", len(r["failures"]) - args.show))
        print("")

    jrows = []
    if journal:
        print("─" * 62)
        print("저널에 적힌 결함 %d건 — 고친 자리가 아직 있어서 그 자리에 되돌린다" % len(journal))
        print("")
        for name, path, now, old, ref, why in journal:
            r = replay_journal(name, path, now, old, ref, why)
            jrows.append(r)
            print("[%-11s] %-26s %-6s %s" % (r["status"], name, ref, why))
            if r["status"] == "NOT-APPLIED":
                print("%15s %s" % ("", r["detail"]))
            else:
                print("%15s 실패 %d개" % ("", len(r["failures"])))
                for node in r["failures"][: args.show]:
                    print("%15s · %s" % ("", node))
                if len(r["failures"]) > args.show:
                    print("%15s · … 외 %d개" % ("", len(r["failures"]) - args.show))
            print("")

    def score(items, title, note=""):
        applied = [r for r in items if r["status"] != "NOT-APPLIED"]
        caught = [r for r in applied if r["status"] == "CAUGHT"]
        if not items:
            return []
        print("%s: %d건 중 %d건이 붙었고 **검출률 %s**%s"
              % (title, len(items), len(applied),
                 ("%d/%d = %.0f%%" % (len(caught), len(applied),
                                      100.0 * len(caught) / len(applied)))
                 if applied else "잴 수 없다 (붙은 것이 0)",
                 note))
        return [r for r in applied if r["status"] == "MISSED"]

    print("═" * 62)
    print("검출률 — **근거가 다른 둘을 섞지 않는다**")
    print("")
    missed_a = score(rows, "A 수정 커밋을 되돌림 (이력 그대로)")
    pure = [r for r in rows if r["name"] not in NEEDS_RHINO]
    if pure:
        score(pure, "  그중 라이노 없이 검증 가능한 것만")
    missed_b = score(jrows, "B 저널 결함을 되살림 (손으로 되돌림)")

    missed = missed_a + missed_b
    if missed:
        print("")
        print("안 잡히는 %d건 — **이 결함이 지금 다시 나도 조용하다:**" % len(missed))
        for r in missed:
            tag = " (라이노 필요 — 그물이 성긴 게 아니라 안 닿는다)" if r["name"] in NEEDS_RHINO else ""
            print("  - %-26s %s%s" % (r["name"], r["why"], tag))

    headless_missed = [r for r in missed if r["name"] not in NEEDS_RHINO]
    return 1 if headless_missed else 0


if __name__ == "__main__":
    raise SystemExit(main())
