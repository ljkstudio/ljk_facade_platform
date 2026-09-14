"""/api/machine — 핀 높이를 축 명령으로."""

from __future__ import annotations

import json
import os

from fastapi.testclient import TestClient

from api.server import app

client = TestClient(app)

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _hemisphere_heights() -> list[float]:
    path = os.path.join(REPO, "plugin", "fixtures", "T3_hemisphere.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)["expected"]["pin_heights"]


def test_bed_endpoint_reports_sources_not_just_numbers():
    r = client.get("/api/machine/bed")
    assert r.status_code == 200
    body = r.json()
    assert body["nx"] == 6 and body["ny"] == 6
    # 베드가 아직 실물로 없다 — 격자는 저장된 모델에서 읽은 설계값이다
    assert body["sources"]["spacing_mm"] == "model"
    assert body["sources"]["actuator.fixed_rise_mm"] == "model"
    assert body["sources"]["actuator.lead_mm"] == "datasheet"
    assert body["sources"]["actuator.microsteps"] == "assumed"
    assert body["release_ready"] is False
    assert body["assumed_fields"]
    assert "axis 0" in body["addressing"]


def test_bed_notes_explain_why_a_field_is_unverified():
    body = client.get("/api/machine/bed").json()
    assert "미검증" in body["notes"]["actuator.microsteps"]
    # model 인 필드는 왜 measured 가 아닌지가 적혀 있어야 한다
    assert "미확인" in body["notes"]["actuator.fixed_rise_mm"]


def test_job_endpoint_returns_one_command_per_axis():
    r = client.post("/api/machine/job", json={"pin_heights": [150.0] * 36, "panel_name": "flat"})
    assert r.status_code == 200
    body = r.json()
    assert len(body["commands"]) == 36
    assert [c["axis"] for c in body["commands"]] == list(range(36))
    assert body["checks"]["ok"] is True
    assert body["job_hash"]


def test_job_endpoint_carries_the_csv():
    body = client.post("/api/machine/job", json={"pin_heights": [150.0] * 36}).json()
    lines = body["csv"].strip().splitlines()
    assert lines[0].startswith("job_hash,axis,ix,iy")
    assert len(lines) == 37


def test_hemisphere_fails_the_neighbour_step_through_rest():
    body = client.post(
        "/api/machine/job", json={"pin_heights": _hemisphere_heights(), "panel_name": "T3"}
    ).json()
    assert body["checks"]["ok"] is False
    assert body["checks"]["neighbor_max_delta_mm"] > 200.0
    assert body["checks"]["neighbor_violations"]
    assert body["checks"]["stroke_violations"] == []
    assert body["release"] is False


def test_wrong_pin_count_is_a_400_not_a_500():
    r = client.post("/api/machine/job", json={"pin_heights": [150.0] * 35})
    assert r.status_code == 400
    assert "격자" in r.json()["detail"]


def test_calibration_reaches_the_commands():
    r = client.post(
        "/api/machine/job",
        json={
            "pin_heights": [131.5] * 36,
            "calibration": {
                "zero_offset_mm": {"0": 2.0},
                "measured_at": "2026-09-14",
                "method": "dial gauge",
            },
        },
    )
    body = r.json()
    a0 = body["commands"][0]
    assert a0["zero_offset_mm"] == 2.0
    assert a0["requested_stroke_mm"] == 98.0   # 131.5 - fixed_rise 31.5 - offset 2
    # 스펙이 아직 미검증이라 보정을 해도 release 는 아니다
    assert body["release"] is False


def test_unknown_grid_order_is_a_400():
    r = client.post(
        "/api/machine/job", json={"pin_heights": [150.0] * 36, "grid_order": "zigzag"}
    )
    assert r.status_code == 400


def test_root_lists_the_machine_endpoint():
    assert "machine" in client.get("/").json()


def test_sequence_returns_two_passes_with_a_single_csv_header():
    r = client.post(
        "/api/machine/sequence",
        json={"pin_heights": [250.0] * 36, "receive_height_mm": 200.0, "panel_name": "P"},
    )
    assert r.status_code == 200
    body = r.json()
    assert [p["pass_index"] for p in body["passes"]] == [0, 1]
    lines = body["csv"].strip().splitlines()
    assert sum(1 for ln in lines if ln.startswith("job_hash,")) == 1
    assert len(lines) == 1 + 72
    assert body["total_seconds"] > 0.0


def test_sequence_refuses_an_unreachable_receive_height():
    r = client.post(
        "/api/machine/sequence",
        json={"pin_heights": [250.0] * 36, "receive_height_mm": 5.0},
    )
    assert r.status_code == 400
    assert "도달" in r.json()["detail"]
