"""/api/geometry/fabricability — 상류 게이트를 REST 로."""

from __future__ import annotations

import json
import os

from fastapi.testclient import TestClient

from api.server import app

client = TestClient(app)
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _t3():
    with open(os.path.join(REPO, "plugin", "fixtures", "T3_hemisphere.json"), encoding="utf-8") as f:
        return json.load(f)["expected"]


def test_flat_bed_passes_the_gate():
    r = client.post("/api/geometry/fabricability", json={"pin_heights": [150.0] * 36})
    assert r.status_code == 200
    body = r.json()
    assert body["is_fabricable"] is True
    assert body["violations"] == []
    assert body["height_band_mm"] == [31.5, 431.5]


def test_flat_bed_reports_null_radius_not_infinity():
    """무한대는 JSON 에 못 싣는다 — null 로 나와야 파서가 안 깨진다."""
    body = client.post("/api/geometry/fabricability", json={"pin_heights": [150.0] * 36}).json()
    assert body["min_curvature_radius_mm"] is None
    raw = client.post("/api/geometry/fabricability", json={"pin_heights": [150.0] * 36}).text
    assert "Infinity" not in raw


def test_hemisphere_is_rejected_with_the_plateau_named():
    exp = _t3()
    body = client.post(
        "/api/geometry/fabricability",
        json={"pin_heights": exp["pin_heights"], "clamp_flags": exp["clamp_flags"]},
    ).json()
    assert body["is_fabricable"] is False
    assert body["clamped_pin_count"] == 20
    assert any("고원" in v for v in body["violations"])


def test_limits_are_reported_next_to_the_measurement():
    """한계를 같이 안 주면 받는 쪽이 자기 숫자로 다시 판정한다."""
    body = client.post("/api/geometry/fabricability", json={"pin_heights": [150.0] * 36}).json()
    assert body["max_pin_step_limit_mm"] == 60.0
    assert body["min_curvature_radius_limit_mm"] > 400.0
    assert body["bed_fingerprint"]


def test_wrong_count_is_a_400():
    r = client.post("/api/geometry/fabricability", json={"pin_heights": [150.0] * 20})
    assert r.status_code == 400


def test_root_lists_the_gate():
    assert "fabricability" in client.get("/").json()
