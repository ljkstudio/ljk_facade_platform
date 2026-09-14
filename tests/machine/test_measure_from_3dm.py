# -*- coding: utf-8 -*-
"""저장된 `.3dm` 에서 읽은 값 — 라이노를 띄우지 않고.

이 숫자들이 `hardware/amv1_bed.json` 의 `model` 출처 필드의 근거다.
모델이 바뀌면 여기서 깨져서 스펙을 같이 고치게 한다.
"""

from __future__ import annotations

import os
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "adaptive_mold", "tools"))

rhino3dm = pytest.importorskip("rhino3dm")

from measure_bed_from_3dm import DEFAULT_FILE, measure  # noqa: E402


@pytest.fixture(scope="module")
def data():
    return measure(DEFAULT_FILE)


def test_bed_is_six_by_six_at_200mm(data):
    g = data["grid"]
    assert (g["nx"], g["ny"], g["cells"]) == (6, 6, 36)
    assert g["spacing_x_mm"] == pytest.approx(200.0)
    assert g["spacing_y_mm"] == pytest.approx(200.0)


def test_grid_comes_from_instance_origins_not_bounding_boxes(data):
    """몸체 블록은 모터 브래킷 때문에 비대칭이라 bbox 중심이 격자점에서 밀린다."""
    g = data["grid"]
    assert g["x_range"] == [0.0, 1000.0]
    assert g["y_range"] == [0.0, 1000.0]


def test_actuator_as_drawn_puts_the_pin_top_at_31_5(data):
    a = data["actuator"]
    assert a["pin_top_z_mm"] == pytest.approx(31.5)


def test_cylinder_and_rod_lengths_bound_the_stroke(data):
    a = data["actuator"]
    assert a["tube_length_mm"] == pytest.approx(612.0)
    assert a["rod_length_mm"] == pytest.approx(516.0)
    # 그려진 자세에서 로드는 튜브 위로 35 mm 만 나와 있다 — 거의 수축이다
    assert a["rod_exposed_above_tube_mm"] == pytest.approx(35.0)


def test_spec_json_agrees_with_the_model():
    from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec

    spec = load_bed_spec(DEFAULT_BED_SPEC_PATH)
    d = measure(DEFAULT_FILE)
    assert spec.nx == d["grid"]["nx"]
    assert spec.ny == d["grid"]["ny"]
    assert spec.spacing_mm == pytest.approx(d["grid"]["spacing_x_mm"])
    assert spec.actuator.fixed_rise_mm == pytest.approx(d["actuator"]["pin_top_z_mm"])
