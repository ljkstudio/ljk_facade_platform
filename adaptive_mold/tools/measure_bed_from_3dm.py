#! /usr/bin/env python3
# -*- coding: utf-8 -*-
"""저장된 `.3dm` 에서 베드 스펙 후보값을 읽는다 — **라이노를 띄우지 않고.**

`rhino3dm`(순수 파이썬 휠)로 파일을 직접 연다. 라이노 인스턴스가 다른
프로젝트에 잡혀 있어도 되고, 브리지도 필요 없다.

    python adaptive_mold/tools/measure_bed_from_3dm.py
    python adaptive_mold/tools/measure_bed_from_3dm.py --file <경로> --json

**여기서 나온 값의 출처는 `measured` 가 아니라 `model` 이다.** 저장된 설계
모델을 읽은 것이지 실물을 잰 것이 아니다. 둘을 같은 낱말로 부르면 조립 뒤에
어느 쪽이었는지 알 수 없다 — 실물 실측은 조립 후에 `measured` 로 덮는다.

주의: **미저장 상태의 라이노 문서와 이 파일은 다르다.** 화면에서 무언가를
옮기고 저장하지 않았다면 여기에는 없다.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_FILE = os.path.join(REPO, "adaptive_mold", "grasshopper", "test_panels.3dm")

#: 액추에이터 부품을 이름이 아니라 **형상으로** 고른다. CAD 에서 들어온
#: 부품명이 인코딩이 깨진 중국어라 이름 매칭은 못 믿는다.
#: (반지름 하한 mm, 설명)
ROD_MIN_R = 25.0
TUBE_MIN_R = 40.0


def _bbox(obj):
    bb = obj.Geometry.GetBoundingBox()
    return bb


def measure(path):
    """`.3dm` 에서 베드·액추에이터 치수를 읽어 dict 로."""
    import rhino3dm as r3

    f = r3.File3dm.Read(path)
    if f is None:
        raise SystemExit("파일을 못 읽었다: %s" % path)

    layers = {i: l.FullPath for i, l in enumerate(f.Layers)}
    by_layer = defaultdict(list)
    for o in f.Objects:
        by_layer[o.Attributes.LayerIndex].append(o)

    def layer_objs(full_path):
        for i, name in layers.items():
            if name == full_path:
                return by_layer.get(i, [])
        return []

    out = {"file": os.path.basename(path), "objects": len(f.Objects)}

    # ── 격자: Bake 레이어의 블록 인스턴스 위치 ──────────────
    # 바운딩박스 중심을 쓰면 안 된다 — 몸체 블록은 모터 브래킷 때문에
    # 좌우가 비대칭이라 중심이 격자점에서 밀린다(실측: 피치가 200 이 아니라
    # 14.7 로 나왔다). 인스턴스의 **변환 원점**을 쓴다.
    idef_name = {}
    for d in f.InstanceDefinitions:
        idef_name[str(d.Id)] = d.Name

    bake = layer_objs("Bake")
    body_xy, pole_xyz, loose = [], [], 0
    for o in bake:
        g = o.Geometry
        if type(g).__name__ != "InstanceReference":
            loose += 1
            continue
        x, y, z = g.Xform.M03, g.Xform.M13, g.Xform.M23
        name = idef_name.get(str(g.ParentIdefId), "")
        if "Pole" in name:
            pole_xyz.append((round(x, 3), round(y, 3), z))
        else:
            body_xy.append((round(x, 3), round(y, 3)))

    if body_xy:
        xs = sorted({p[0] for p in body_xy})
        ys = sorted({p[1] for p in body_xy})
        pitches_x = sorted({round(b - a, 3) for a, b in zip(xs, xs[1:])})
        pitches_y = sorted({round(b - a, 3) for a, b in zip(ys, ys[1:])})
        out["grid"] = {
            "nx": len(xs),
            "ny": len(ys),
            "cells": len(set(body_xy)),
            "spacing_x_mm": pitches_x[0] if len(pitches_x) == 1 else pitches_x,
            "spacing_y_mm": pitches_y[0] if len(pitches_y) == 1 else pitches_y,
            "x_range": [xs[0], xs[-1]],
            "y_range": [ys[0], ys[-1]],
            "loose_objects": loose,
        }
        if pole_xyz:
            zs = [p[2] for p in pole_xyz]
            out["grid"]["pin_top_z_mm"] = [round(min(zs), 2), round(max(zs), 2)]
            out["grid"]["poles"] = len(pole_xyz)

    # ── 액추에이터 한 기: LinearActuator 레이어 ─────────────
    pole = layer_objs("LinearActuator::Pole")
    plate = layer_objs("LinearActuator::BasePlate")
    motor = layer_objs("LinearActuator::StepMotor")
    parts = pole + plate + motor
    if parts:
        zmin = min(_bbox(o).Min.Z for o in parts)
        zmax = max(_bbox(o).Max.Z for o in parts)
        act = {"z_min_mm": round(zmin, 2), "z_max_mm": round(zmax, 2),
               "overall_height_mm": round(zmax - zmin, 2)}

        # 로드: Pole 레이어에서 가장 긴 것
        if pole:
            rod = max(pole, key=lambda o: _bbox(o).Max.Z - _bbox(o).Min.Z)
            rb = _bbox(rod)
            act["rod_z_mm"] = [round(rb.Min.Z, 2), round(rb.Max.Z, 2)]
            act["rod_length_mm"] = round(rb.Max.Z - rb.Min.Z, 2)
            cap_top = max(_bbox(o).Max.Z for o in pole)
            act["pin_top_z_mm"] = round(cap_top, 2)

        # 실린더 튜브: BasePlate 레이어에서 반지름이 큰 긴 원통
        tubes = []
        for o in plate:
            bb = _bbox(o)
            r = max(bb.Max.X - bb.Min.X, bb.Max.Y - bb.Min.Y) / 2.0
            h = bb.Max.Z - bb.Min.Z
            if r >= TUBE_MIN_R and h > 200.0:
                tubes.append((h, bb, r))
        if tubes:
            h, bb, r = max(tubes)
            act["tube_z_mm"] = [round(bb.Min.Z, 2), round(bb.Max.Z, 2)]
            act["tube_length_mm"] = round(h, 2)
            act["tube_radius_mm"] = round(r, 2)
            if "rod_z_mm" in act:
                act["rod_exposed_above_tube_mm"] = round(act["rod_z_mm"][1] - bb.Max.Z, 2)
        if motor:
            mb_min = min(_bbox(o).Min.Z for o in motor)
            mb_max = max(_bbox(o).Max.Z for o in motor)
            act["motor_z_mm"] = [round(mb_min, 2), round(mb_max, 2)]
        out["actuator"] = act

    return out


def report(data):
    lines = ["파일 %s — 객체 %d개" % (data["file"], data["objects"])]
    g = data.get("grid")
    if g:
        lines.append(
            "격자   %dx%d, 피치 %s x %s mm, 셀 %d개  (x %s..%s, y %s..%s)"
            % (g["nx"], g["ny"], g["spacing_x_mm"], g["spacing_y_mm"], g["cells"],
               g["x_range"][0], g["x_range"][1], g["y_range"][0], g["y_range"][1])
        )
        if g.get("pin_top_z_mm"):
            lines.append("       베이크된 핀 상단 z %.1f .. %.1f mm (폴 %d기)"
                         % (g["pin_top_z_mm"][0], g["pin_top_z_mm"][1], g.get("poles", 0)))
        if g.get("loose_objects"):
            lines.append("       블록이 아닌 객체 %d개는 셈에서 제외했다" % g["loose_objects"])
    a = data.get("actuator")
    if a:
        lines.append("액추에이터 (as-drawn 자세)")
        lines.append("       전체 z %.1f .. %.1f  (높이 %.1f mm)"
                     % (a["z_min_mm"], a["z_max_mm"], a["overall_height_mm"]))
        if "tube_length_mm" in a:
            lines.append("       실린더 튜브 z %.1f .. %.1f  길이 %.1f  반지름 %.1f"
                         % (a["tube_z_mm"][0], a["tube_z_mm"][1],
                            a["tube_length_mm"], a["tube_radius_mm"]))
        if "rod_length_mm" in a:
            lines.append("       로드 z %.1f .. %.1f  길이 %.1f"
                         % (a["rod_z_mm"][0], a["rod_z_mm"][1], a["rod_length_mm"]))
        if "rod_exposed_above_tube_mm" in a:
            lines.append("       튜브 위로 나온 로드 %.1f mm  ← 이 자세가 완전 수축인지는 미확인"
                         % a["rod_exposed_above_tube_mm"])
        if "pin_top_z_mm" in a:
            lines.append("       핀 상단(캡) z %.1f mm  ← fixed_rise_mm 후보"
                         % a["pin_top_z_mm"])
        if "motor_z_mm" in a:
            lines.append("       모터 z %.1f .. %.1f" % tuple(a["motor_z_mm"]))
    lines.append("")
    lines.append("이 값의 출처는 `model` 이다 — 저장된 설계 모델이지 실물 실측이 아니다.")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="저장된 .3dm 에서 베드 스펙 후보값 읽기")
    ap.add_argument("--file", default=DEFAULT_FILE)
    ap.add_argument("--json", action="store_true", help="사람이 읽는 표 대신 JSON")
    args = ap.parse_args(argv)

    data = measure(args.file)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(report(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
