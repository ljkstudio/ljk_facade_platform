# -*- coding: utf-8 -*-
"""커미셔닝 — 베드가 생긴 날 그날 해야 하는 일 둘.

⑴ **배선이 스펙과 같은가** (`origin_corner`·`axis_order`). 틀리면 거울상
   패널이 나오는데 모든 축이 정상 범위에서 움직여 성형품을 재기 전에는 모른다.
⑵ **축별 영점 오차** (`zero_offset_mm`). 안 재면 job 이 `release` 가 안 된다.

둘 다 지금 코드로 만들어 두고 **측정값만 나중에 꽂는다.**
"""

from __future__ import annotations

import pytest

from core.machine.commissioning import (
    CommissioningError,
    calibration_from_sheet,
    probe_plan,
    zero_sheet,
)
from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec


def bed():
    return load_bed_spec(DEFAULT_BED_SPEC_PATH)


# ── 배선 확인 ───────────────────────────────────────────────


def test_probe_plan_is_two_moves():
    """축 0 으로 모서리를, 축 1 로 방향을 가른다. 두 번이면 끝난다."""
    steps = probe_plan(bed(), lift_mm=100.0)
    assert len(steps) == 2
    assert [s.axis for s in steps] == [0, 1]


def test_each_probe_names_the_cell_to_watch():
    b = bed()
    steps = probe_plan(b, lift_mm=100.0)
    assert steps[0].expect_cell == (0, 0)
    assert steps[1].expect_cell == (1, 0)
    assert "(0, 0)" in steps[0].instruction
    assert "올라" in steps[0].instruction


def test_probe_job_lifts_exactly_one_axis():
    b = bed()
    job = probe_plan(b, lift_mm=100.0)[0].job
    lifted = [c for c in job.commands if c.stroke_mm > 0.5]
    assert len(lifted) == 1
    assert lifted[0].axis == 0
    assert lifted[0].stroke_mm == pytest.approx(100.0)


def test_probe_respects_a_mirrored_bed(tmp_path):
    """모서리가 바뀌면 봐야 할 셀도 바뀐다 — 절차가 스펙을 따라간다."""
    import json

    doc = json.loads(open(DEFAULT_BED_SPEC_PATH, encoding="utf-8").read())
    doc["origin_corner"] = "x1y1"
    p = tmp_path / "m.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    steps = probe_plan(load_bed_spec(str(p)), lift_mm=100.0)
    assert steps[0].expect_cell == (5, 5)


def test_lift_outside_the_stroke_is_refused():
    with pytest.raises(CommissioningError):
        probe_plan(bed(), lift_mm=9999.0)


# ── 영점 측정지 ────────────────────────────────────────────


def test_zero_sheet_has_one_row_per_axis():
    text = zero_sheet(bed())
    lines = text.strip().splitlines()
    assert lines[0].startswith("axis,ix,iy,expected_pin_top_mm,measured_pin_top_mm")
    assert len(lines) == 37


def test_zero_sheet_expects_the_retracted_height():
    b = bed()
    rows = zero_sheet(b).strip().splitlines()[1:]
    for row in rows:
        assert float(row.split(",")[3]) == pytest.approx(b.actuator.fixed_rise_mm)


def test_measured_column_is_left_blank_for_the_operator():
    rows = zero_sheet(bed()).strip().splitlines()[1:]
    assert all(row.split(",")[4] == "" for row in rows)


# ── 측정값 되받기 ──────────────────────────────────────────


def _filled(b, offsets):
    lines = zero_sheet(b).strip().splitlines()
    out = [lines[0]]
    for row in lines[1:]:
        cells = row.split(",")
        axis = int(cells[0])
        cells[4] = "%.3f" % (float(cells[3]) + offsets.get(axis, 0.0))
        out.append(",".join(cells))
    return "\n".join(out) + "\n"


def test_offsets_are_measured_minus_expected():
    b = bed()
    cal = calibration_from_sheet(
        b, _filled(b, {0: 0.4, 7: -0.25}), measured_at="2026-09-14", method="dial gauge"
    ).calibration
    assert cal.offset(0) == pytest.approx(0.4, abs=1e-3)
    assert cal.offset(7) == pytest.approx(-0.25, abs=1e-3)
    assert cal.offset(3) == pytest.approx(0.0)
    assert cal.is_measured()
    assert cal.bed_name == b.name


def test_a_blank_row_is_refused_not_guessed():
    b = bed()
    text = _filled(b, {})
    lines = text.strip().splitlines()
    cells = lines[3].split(",")
    cells[4] = ""
    lines[3] = ",".join(cells)
    with pytest.raises(CommissioningError):
        calibration_from_sheet(b, "\n".join(lines), measured_at="x", method="y")


def test_a_missing_axis_is_refused():
    b = bed()
    lines = _filled(b, {}).strip().splitlines()
    with pytest.raises(CommissioningError):
        calibration_from_sheet(b, "\n".join(lines[:-1]), measured_at="x", method="y")


def test_measured_at_is_required():
    b = bed()
    with pytest.raises(CommissioningError):
        calibration_from_sheet(b, _filled(b, {}), measured_at="", method="y")


def test_an_outlier_offset_is_flagged_as_a_wiring_suspect():
    """한 축만 동떨어지면 오기이거나 **배선이 바뀐 것**이다 — 값은 살리고 경고한다."""
    b = bed()
    offsets = {a: 0.1 for a in range(36)}
    offsets[9] = 45.0
    sheet = calibration_from_sheet(
        b, _filled(b, offsets), measured_at="x", method="y", max_offset_mm=10.0
    )
    assert sheet.calibration.offset(9) == pytest.approx(45.0, abs=1e-3)
    assert sheet.outliers == [9]
    assert any("배선" in w for w in sheet.warnings)


def test_a_clean_sheet_has_no_warnings():
    b = bed()
    sheet = calibration_from_sheet(b, _filled(b, {0: 0.2}), measured_at="x", method="y")
    assert sheet.outliers == []
    assert sheet.warnings == []


def test_an_offset_bigger_than_the_stroke_is_physically_impossible():
    """스트로크보다 큰 영점 오차는 측정이 아니라 오기다 — 거부한다."""
    b = bed()
    with pytest.raises(CommissioningError):
        calibration_from_sheet(
            b,
            _filled(b, {9: b.actuator.stroke_max_mm + 1.0}),
            measured_at="x",
            method="y",
        )
