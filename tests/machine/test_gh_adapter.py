# -*- coding: utf-8 -*-
"""GH 어댑터 — 라이노 없이 테스트된다.

`core/machine` 이 라이노에 의존하지 않으므로 이 어댑터도 그렇다. 캔버스에
얹는 일만 라이노를 기다리고, **로직은 지금 검증된다.** GH 컴포넌트를 캔버스
에서만 고칠 수 있다는 통념이 이 계층에서는 성립하지 않는다.
"""

from __future__ import annotations

import json
import os

import pytest

from gh_components.machine_job_v1 import ghpython_run


def _heights(name="T2_tilted"):
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    with open(os.path.join(repo, "plugin", "fixtures", name + ".json"), encoding="utf-8") as f:
        return json.load(f)["expected"]["pin_heights"]


def run(**kw):
    args = dict(
        pin_heights=_heights(),
        bed_spec_path=None,
        calibration_path=None,
        grid_order="row_major",
        panel_name="T2",
        receive_height=None,
        clamp=False,
        out_dir=None,
        compute=True,
        component=None,
    )
    args.update(kw)
    return ghpython_run(**args)


def test_does_nothing_until_compute_is_true():
    out = run(compute=False)
    assert out.job_hash == ""
    assert out.axes == []
    assert "compute" in out.info


def test_returns_flat_lists_gh_can_wire():
    """GH 는 dataclass 를 못 받는다 — 출력은 평평한 목록이어야 한다."""
    out = run()
    assert out.axes == list(range(36))
    assert len(out.strokes_mm) == 36
    assert len(out.steps) == 36
    assert all(isinstance(v, float) for v in out.strokes_mm)
    assert all(isinstance(v, int) for v in out.steps)


def test_csv_and_hash_come_out():
    out = run()
    assert out.job_hash
    assert out.csv.splitlines()[0].startswith("job_hash,axis")
    assert len(out.csv.strip().splitlines()) == 37


def test_info_names_the_spec_and_the_checks():
    out = run()
    assert "지문" in out.info
    assert "이웃 단차" in out.info


def test_warnings_are_surfaced_not_swallowed():
    out = run()
    assert out.warnings
    assert any("미검증" in w for w in out.warnings)
    assert out.release is False


def test_bad_pin_count_is_reported_not_raised():
    """GH 안에서 예외로 죽으면 캔버스가 빨개지고 이유가 안 보인다."""
    out = run(pin_heights=[100.0] * 10)
    assert out.job_hash == ""
    assert out.ok is False
    assert "격자" in out.info


def test_receive_height_produces_two_passes():
    out = run(receive_height=200.0)
    assert out.pass_count == 2
    assert len(out.axes) == 36            # 마지막 벌 기준
    assert "pass 0" in out.info and "pass 1" in out.info
    assert out.total_seconds > 0.0


def test_out_dir_writes_files(tmp_path):
    out = run(out_dir=str(tmp_path))
    written = sorted(os.listdir(str(tmp_path)))
    assert any(f.endswith(".csv") for f in written)
    assert any(f.endswith(".json") for f in written)
    assert out.files and all(os.path.exists(p) for p in out.files)


def test_unknown_spec_path_is_an_error_message():
    out = run(bed_spec_path="no/such/bed.json")
    assert out.ok is False
    assert out.job_hash == ""
    assert "스펙" in out.info


def test_gate_result_travels_with_the_job():
    """어댑터 하나로 상류 게이트와 하류 명령을 같이 본다."""
    out = run(pin_heights=_heights("T3_hemisphere"))
    assert out.fabricable is False
    assert any("단차" in v or "고원" in v for v in out.gate_violations)
