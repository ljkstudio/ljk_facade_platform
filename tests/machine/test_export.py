# -*- coding: utf-8 -*-
"""산출물 — 기계가 읽는 JSON, 사람이 읽는 CSV."""

from __future__ import annotations

import json
import os

import pytest

from core.machine.calibration import Calibration
from core.machine.export import (
    CSV_COLUMNS,
    job_stem,
    job_to_csv,
    job_to_json,
    read_job_csv,
    write_job,
)
from core.machine.job import build_job
from tests.machine.test_job import bed


def _job(**kw):
    return build_job([150.0, 160.0, 170.0, 180.0], bed(), created_at="2026-09-14T00:00:00", **kw)


def test_csv_has_one_row_per_axis_in_axis_order():
    rows = job_to_csv(_job()).strip().splitlines()
    assert rows[0] == ",".join(CSV_COLUMNS)
    assert len(rows) == 5
    assert [r.split(",")[1] for r in rows[1:]] == ["0", "1", "2", "3"]


def test_every_csv_row_carries_the_job_hash():
    """떠돌던 CSV 한 장만 주워도 어느 job 인지 알아야 한다."""
    job = _job()
    for row in job_to_csv(job).strip().splitlines()[1:]:
        assert row.split(",")[0] == job.job_hash


def test_csv_has_no_comment_lines():
    """주석은 사람에게 편하고 파서마다 다르게 깨진다."""
    for line in job_to_csv(_job()).splitlines():
        assert not line.startswith("#")


def test_booleans_are_written_as_0_and_1():
    job = build_job([150.0, 150.0, 150.0, 560.0], bed(), clamp=True)
    cells = [r.split(",") for r in job_to_csv(job).strip().splitlines()[1:]]
    flags = {c[1]: c[CSV_COLUMNS.index("clamped")] for c in cells}
    assert flags["3"] == "1"
    assert flags["0"] == "0"


def test_json_carries_spec_calibration_warnings_and_addressing():
    doc = json.loads(job_to_json(_job()))
    assert doc["format"] == "amv1.moldjob/1"
    assert doc["bed"]["sources"]["actuator.fixed_rise_mm"] == "assumed"
    assert doc["calibration"]["zero_offset_mm"] == {}
    assert doc["warnings"]
    assert "axis_order=row_major" in doc["addressing"]
    assert len(doc["commands"]) == 4


def test_json_is_stable_for_the_same_inputs():
    assert job_to_json(_job()) == job_to_json(_job())


def test_stem_carries_panel_name_and_hash():
    job = _job(panel_name="panel dome/2")
    stem = job_stem(job)
    assert stem.startswith("panel_dome_2_")
    assert stem.endswith(job.job_hash)
    assert "/" not in stem


def test_write_then_read_roundtrips(tmp_path):
    job = _job(panel_name="T")
    json_path, csv_path = write_job(job, str(tmp_path))
    assert os.path.basename(json_path).endswith(".json")
    rows = read_job_csv(csv_path)
    assert len(rows) == 4
    assert rows[0]["axis"] == "0"
    assert float(rows[0]["pin_height_mm"]) == pytest.approx(150.0)
    with open(json_path, encoding="utf-8") as f:
        assert json.load(f)["job_hash"] == job.job_hash


def test_reading_a_csv_with_shuffled_columns_fails(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("axis,job_hash\n0,x\n", encoding="utf-8")
    with pytest.raises(ValueError):
        read_job_csv(str(p))


def test_measured_calibration_reaches_the_file(tmp_path):
    cal = Calibration(
        bed_name="T",
        zero_offset_mm={0: 0.4, 2: -0.25},
        measured_at="2026-09-14",
        method="dial gauge",
    )
    job = build_job([150.0] * 4, bed(), calibration=cal, created_at="x")
    doc = json.loads(job_to_json(job))
    assert doc["calibration"]["measured_at"] == "2026-09-14"
    assert doc["calibration"]["zero_offset_mm"]["0"] == pytest.approx(0.4)
