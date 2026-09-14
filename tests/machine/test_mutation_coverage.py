# -*- coding: utf-8 -*-
"""**흔들 목록이 빠짐없는가** — 돌연변이 시험의 게이트.

돌연변이 시험(`tools/mutate_spec.py`)은 전체 suite 를 돌연변이 수만큼 돌아
3분 걸린다. 매 커밋에 넣을 수 없다. 그런데 **낡는 것은 실행이 아니라 목록**이다
— 스펙에 필드를 더하고 돌연변이를 안 만들면 다음 사람이 돌려도 그 필드는
안 흔들리고, 화면에는 여전히 "살아남은 돌연변이 0개" 가 찍힌다.

그래서 **목록 점검만 게이트에 넣는다.** 즉시 끝나고, 스펙이 자라면 여기서 깨진다.

두 질문은 다르다:

    이 게이트           흔들 목록이 빠짐없는가      (ms, 항상)
    mutate_spec.py      흔들었을 때 깨지는가        (3분, 사람이)
"""

from __future__ import annotations

import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "adaptive_mold", "tools"))

from mutate_spec import (  # noqa: E402
    BRANCH_FIELDS,
    ENUM_VALUES,
    MUTANTS,
    NOT_MUTATED,
    check,
    coverage_gaps,
    enum_gaps,
)

from core.machine.spec import DEFAULT_BED_SPEC_PATH, load_bed_spec  # noqa: E402


def test_every_spec_field_has_a_mutant():
    """필드를 더했으면 흔드는 법도 같이 정해야 한다."""
    gaps = coverage_gaps()
    assert gaps == [], (
        "돌연변이가 없는 스펙 필드: %s — "
        "MUTANTS 에 넣거나 NOT_MUTATED 에 사유와 함께 넣어라" % ", ".join(gaps)
    )


def test_every_policy_word_gets_shaken():
    """한 번도 안 흔든 낱말은 아무 시나리오도 그 갈래를 안 지난다는 뜻이다."""
    gaps = enum_gaps()
    assert gaps == [], "; ".join("%s — %s" % g for g in gaps)


def test_excused_fields_carry_a_reason():
    assert all(NOT_MUTATED.values()), "면제에는 사유를 적는다"
    fields = load_bed_spec(DEFAULT_BED_SPEC_PATH).spec_fields()
    for f in NOT_MUTATED:
        assert f in fields, "없어진 필드를 계속 면제하고 있다: %s" % f


def test_branch_fields_are_real_fields_and_all_enumerated():
    """분기 목록이 스펙과 어긋나면 `--quick` 이 조용히 아무것도 안 돈다."""
    fields = load_bed_spec(DEFAULT_BED_SPEC_PATH).spec_fields()
    for f in BRANCH_FIELDS:
        assert f in fields, f
        assert f in ENUM_VALUES, "낱말 목록이 없는 분기 필드: %s" % f
    shaken = set(m[1] for m in MUTANTS)
    for f in BRANCH_FIELDS:
        assert f in shaken, "--quick 이 %s 를 안 흔든다" % f


def test_the_check_command_agrees_with_the_pieces():
    assert (check() == []) == (coverage_gaps() == [] and enum_gaps() == [])
