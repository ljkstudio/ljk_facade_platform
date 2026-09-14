# -*- coding: utf-8 -*-
"""문서에 손으로 적은 숫자를 막는 게이트.

스펙 JSON 은 측정이 들어올 때마다 바뀌는데 문서에 적어 둔 "13개 중 4개가
model" 같은 문장은 아무도 안 고친다. **틀린 문서는 없는 문서보다 나쁘다** —
읽은 사람이 그것을 근거로 판단한다.
"""

from __future__ import annotations

import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "adaptive_mold", "tools"))

from sync_spec_docs import BEGIN, END, TARGETS, main, render  # noqa: E402

from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec  # noqa: E402


def test_docs_match_the_spec_file():
    """어긋나면 여기서 깨진다 — `--write` 로 고친다."""
    assert main([]) == 0, "python adaptive_mold/tools/sync_spec_docs.py --write"


def test_generated_block_carries_every_spec_field():
    spec = load_bed_spec(DEFAULT_BED_SPEC_PATH)
    block = render(spec)
    for f in spec.spec_fields():
        assert spec.source_of(f) in block
    assert spec.fingerprint() in block


def test_counts_in_the_block_come_from_the_spec_not_from_prose():
    spec = load_bed_spec(DEFAULT_BED_SPEC_PATH)
    block = render(spec)
    n = len(spec.spec_fields())
    verified = n - len(spec.unverified_fields())
    assert "필드 %d개 중 **실물 근거 %d개**" % (n, verified) in block


def test_markers_are_present_in_every_target():
    for path in TARGETS:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        assert BEGIN in text and END in text
        assert text.index(BEGIN) < text.index(END)


def test_a_changed_spec_makes_the_gate_fail(tmp_path):
    """게이트가 실제로 무언가를 잡는지 본다 — 항상 통과하는 검사는 검사가 아니다."""
    import json

    doc = json.loads(open(DEFAULT_BED_SPEC_PATH, encoding="utf-8").read())
    doc["spacing_mm"] = 250.0
    p = tmp_path / "other.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    assert main(["--spec", str(p)]) == 1
