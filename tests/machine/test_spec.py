# -*- coding: utf-8 -*-
"""하드웨어 스펙: 출처가 값과 함께 다니는가."""

from __future__ import annotations

import json

import pytest

from core.machine.spec import (
    DEFAULT_BED_SPEC_PATH,
    ActuatorSpec,
    BedSpec,
    SpecError,
    load_bed_spec,
)


def _minimal(tmp_path, **overrides):
    doc = {
        "name": "T",
        "nx": 2,
        "ny": 2,
        "spacing_mm": 200.0,
        "max_neighbor_delta_mm": 60.0,
        "origin_corner": "x0y0",
        "axis_order": "row_major",
        "actuator": {
            "model": "M",
            "stroke_max_mm": 400.0,
            "fixed_rise_mm": 100.0,
            "lead_mm": 5.0,
            "steps_per_rev": 200,
            "microsteps": 8,
            "gear_ratio": 1.0,
            "max_tilt_deg": 12.0,
        },
        "_sources": {},
    }
    doc.update(overrides)
    p = tmp_path / "bed.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def test_mm_per_step_is_lead_over_total_steps():
    a = ActuatorSpec(
        model="M",
        stroke_max_mm=400.0,
        fixed_rise_mm=100.0,
        lead_mm=5.0,
        steps_per_rev=200,
        microsteps=8,
        gear_ratio=1.0,
        max_tilt_deg=12.0,
    )
    assert a.mm_per_step == pytest.approx(5.0 / 1600.0)


def test_gear_ratio_divides_travel_per_step():
    a = ActuatorSpec(
        model="M",
        stroke_max_mm=400.0,
        fixed_rise_mm=100.0,
        lead_mm=10.0,
        steps_per_rev=200,
        microsteps=1,
        gear_ratio=4.0,
        max_tilt_deg=12.0,
    )
    assert a.mm_per_step == pytest.approx(10.0 / 800.0)


def test_missing_source_is_assumed_not_verified(tmp_path):
    """출처를 안 적은 필드는 '검증됨'이 아니라 '가정'으로 떨어져야 한다."""
    spec = load_bed_spec(_minimal(tmp_path))
    assert spec.source_of("spacing_mm") == "assumed"
    assert "spacing_mm" in spec.assumed_fields()


def test_declared_sources_are_kept(tmp_path):
    p = _minimal(
        tmp_path,
        _sources={"spacing_mm": "measured", "actuator.stroke_max_mm": "datasheet"},
    )
    spec = load_bed_spec(p)
    assert spec.source_of("spacing_mm") == "measured"
    assert spec.source_of("actuator.stroke_max_mm") == "datasheet"
    assert "spacing_mm" not in spec.assumed_fields()
    assert "actuator.stroke_max_mm" not in spec.assumed_fields()


def test_unknown_source_word_is_an_error(tmp_path):
    p = _minimal(tmp_path, _sources={"spacing_mm": "probably"})
    with pytest.raises(SpecError):
        load_bed_spec(p)


def test_source_for_unknown_field_is_an_error(tmp_path):
    """오타 난 필드명에 출처를 달면 그 필드는 영원히 assumed 로 남는다."""
    p = _minimal(tmp_path, _sources={"spaceing_mm": "measured"})
    with pytest.raises(SpecError):
        load_bed_spec(p)


def test_is_release_ready_only_when_nothing_is_assumed(tmp_path):
    spec = load_bed_spec(_minimal(tmp_path))
    assert not spec.is_release_ready()

    every = {}
    for f in spec.spec_fields():
        every[f] = "measured"
    spec2 = load_bed_spec(_minimal(tmp_path, _sources=every))
    assert spec2.assumed_fields() == []
    assert spec2.is_release_ready()


def test_bad_enum_values_are_rejected(tmp_path):
    with pytest.raises(SpecError):
        load_bed_spec(_minimal(tmp_path, origin_corner="middle"))
    with pytest.raises(SpecError):
        load_bed_spec(_minimal(tmp_path, axis_order="zigzag"))


def test_non_positive_numbers_are_rejected(tmp_path):
    with pytest.raises(SpecError):
        load_bed_spec(_minimal(tmp_path, spacing_mm=0.0))
    with pytest.raises(SpecError):
        load_bed_spec(_minimal(tmp_path, nx=0))


def test_fingerprint_changes_with_any_value(tmp_path):
    a = load_bed_spec(_minimal(tmp_path))
    b = load_bed_spec(_minimal(tmp_path, spacing_mm=200.5))
    assert a.fingerprint() != b.fingerprint()


def test_fingerprint_changes_with_source_only(tmp_path):
    """출처가 바뀌면 같은 숫자라도 다른 근거다 — 지문이 달라져야 한다."""
    a = load_bed_spec(_minimal(tmp_path))
    b = load_bed_spec(_minimal(tmp_path, _sources={"spacing_mm": "measured"}))
    assert a.fingerprint() != b.fingerprint()


def test_repo_ships_an_amv1_bed_spec():
    spec = load_bed_spec(DEFAULT_BED_SPEC_PATH)
    assert isinstance(spec, BedSpec)
    assert spec.nx == 6 and spec.ny == 6
    assert spec.spacing_mm == pytest.approx(200.0)
    # 데이터시트가 아직 없다. 그 사실이 파일에 남아 있어야 한다.
    assert spec.assumed_fields(), "미검증 필드가 없다고 주장하려면 출처를 적어야 한다"
    assert not spec.is_release_ready()


def test_model_source_is_not_release_worthy(tmp_path):
    """설계 모델에서 읽은 값은 가정보다는 낫지만 실물 근거는 아니다."""
    every = {f: "model" for f in load_bed_spec(_minimal(tmp_path)).spec_fields()}
    spec = load_bed_spec(_minimal(tmp_path, _sources=every))
    assert spec.assumed_fields() == []          # 지어낸 값은 하나도 없고
    assert spec.unverified_fields()             # 그래도 실물 근거는 없다
    assert not spec.is_release_ready()


def test_datasheet_counts_as_verified(tmp_path):
    every = {f: "datasheet" for f in load_bed_spec(_minimal(tmp_path)).spec_fields()}
    spec = load_bed_spec(_minimal(tmp_path, _sources=every))
    assert spec.unverified_fields() == []
    assert spec.is_release_ready()


def test_amv1_grid_is_from_the_model_not_from_a_ruler():
    """베드가 아직 실물로 없다. 격자를 measured 라고 부르면 거짓말이다."""
    spec = load_bed_spec(DEFAULT_BED_SPEC_PATH)
    assert spec.source_of("spacing_mm") == "model"
    assert spec.source_of("actuator.fixed_rise_mm") == "model"
    # 카탈로그가 온 뒤로 스트로크는 datasheet 다. 아직 안 본 것은 드라이버 설정이다.
    assert spec.source_of("actuator.stroke_max_mm") == "datasheet"
    assert spec.source_of("actuator.microsteps") == "assumed"
