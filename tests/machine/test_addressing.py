# -*- coding: utf-8 -*-
"""격자 (ix, iy) ↔ 축 번호. 틀려도 장비는 멀쩡히 돌고 거울상이 나온다."""

from __future__ import annotations

import pytest

from core.machine.addressing import (
    AXIS_ORDERS,
    ORIGIN_CORNERS,
    AddressingError,
    axis_of,
    cell_of,
    describe,
)


@pytest.mark.parametrize("order", AXIS_ORDERS)
@pytest.mark.parametrize("corner", ORIGIN_CORNERS)
def test_roundtrip_is_a_bijection(order, corner):
    nx, ny = 4, 3
    seen = set()
    for iy in range(ny):
        for ix in range(nx):
            a = axis_of(ix, iy, nx, ny, order, corner)
            assert 0 <= a < nx * ny
            assert a not in seen, "두 셀이 같은 축을 가리킨다"
            seen.add(a)
            assert cell_of(a, nx, ny, order, corner) == (ix, iy)
    assert len(seen) == nx * ny


def test_row_major_at_origin_corner():
    assert axis_of(0, 0, 4, 3, "row_major", "x0y0") == 0
    assert axis_of(3, 0, 4, 3, "row_major", "x0y0") == 3
    assert axis_of(0, 1, 4, 3, "row_major", "x0y0") == 4


def test_column_major_walks_up_first():
    assert axis_of(0, 0, 4, 3, "column_major", "x0y0") == 0
    assert axis_of(0, 1, 4, 3, "column_major", "x0y0") == 1
    assert axis_of(1, 0, 4, 3, "column_major", "x0y0") == 3


def test_serpentine_reverses_every_other_row():
    assert axis_of(0, 0, 4, 3, "serpentine", "x0y0") == 0
    assert axis_of(3, 0, 4, 3, "serpentine", "x0y0") == 3
    # 두 번째 줄은 반대로 돈다 — 케이블이 되돌아오지 않는다
    assert axis_of(3, 1, 4, 3, "serpentine", "x0y0") == 4
    assert axis_of(0, 1, 4, 3, "serpentine", "x0y0") == 7


def test_origin_corner_mirrors_the_grid():
    # x1y0 이면 축 0 이 ix = nx-1 에 있다
    assert axis_of(3, 0, 4, 3, "row_major", "x1y0") == 0
    assert axis_of(0, 0, 4, 3, "row_major", "x1y0") == 3
    # x0y1 이면 축 0 이 iy = ny-1 에 있다
    assert axis_of(0, 2, 4, 3, "row_major", "x0y1") == 0
    # x1y1 은 양쪽 다
    assert axis_of(3, 2, 4, 3, "row_major", "x1y1") == 0


def test_mirrored_addressing_is_not_the_same_map():
    """거울상 사고를 잡아내려면 두 설정이 실제로 달라야 한다."""
    a = [axis_of(ix, 0, 4, 3, "row_major", "x0y0") for ix in range(4)]
    b = [axis_of(ix, 0, 4, 3, "row_major", "x1y0") for ix in range(4)]
    assert a != b


def test_out_of_range_inputs_raise():
    with pytest.raises(AddressingError):
        axis_of(4, 0, 4, 3, "row_major", "x0y0")
    with pytest.raises(AddressingError):
        axis_of(0, -1, 4, 3, "row_major", "x0y0")
    with pytest.raises(AddressingError):
        cell_of(12, 4, 3, "row_major", "x0y0")


def test_unknown_order_or_corner_raises():
    with pytest.raises(AddressingError):
        axis_of(0, 0, 4, 3, "zigzag", "x0y0")
    with pytest.raises(AddressingError):
        axis_of(0, 0, 4, 3, "row_major", "middle")


def test_describe_names_the_origin_pin():
    text = describe(6, 6, "row_major", "x1y1")
    assert "row_major" in text
    assert "x1y1" in text
    assert "(5, 5)" in text
