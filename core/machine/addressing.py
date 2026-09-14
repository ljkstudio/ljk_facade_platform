# -*- coding: utf-8 -*-
"""격자 셀 ↔ 축 번호.

36축을 필드버스에 물리면 **격자 (ix, iy) 와 축 번호의 대응**이 어딘가 정해져야
한다. 안 정하면 각자 다르게 가정하는데, 틀려도 장비는 멀쩡히 돌고 모든 축이
정상 범위 안에서 움직인다 — **거울상 패널이 나온 다음에야 안다.** 그래서
대응을 선언하고 왕복으로 검사한다.

두 축으로 갈린다:

- `axis_order`  축 번호가 격자를 도는 순서
- `origin_corner`  축 0 이 어느 모서리에 있는가

`origin_corner` 를 먼저 적용해 격자를 뒤집고(거울), 그 다음 `axis_order` 로
번호를 매긴다. 뒤집기는 좌표 반전이지 회전이 아니다 — 90° 돌려 놓은 베드는
`column_major` 로 표현한다.
"""

from __future__ import annotations

from typing import Tuple

#: 축 번호가 격자를 도는 순서.
AXIS_ORDERS = ("row_major", "column_major", "serpentine")

#: 축 0 이 놓인 모서리. x1 은 ix 가 큰 쪽, y1 은 iy 가 큰 쪽.
ORIGIN_CORNERS = ("x0y0", "x1y0", "x0y1", "x1y1")


class AddressingError(ValueError):
    """격자·순서·모서리가 말이 안 될 때."""


def _check(nx, ny, order, corner):
    # type: (int, int, str, str) -> None
    if nx < 1 or ny < 1:
        raise AddressingError("격자가 비었다: nx=%r ny=%r" % (nx, ny))
    if order not in AXIS_ORDERS:
        raise AddressingError(
            "모르는 axis_order=%r (가능: %s)" % (order, ", ".join(AXIS_ORDERS))
        )
    if corner not in ORIGIN_CORNERS:
        raise AddressingError(
            "모르는 origin_corner=%r (가능: %s)" % (corner, ", ".join(ORIGIN_CORNERS))
        )


def _mirror(ix, iy, nx, ny, corner):
    # type: (int, int, int, int, str) -> Tuple[int, int]
    """모서리 선택을 격자 좌표 반전으로 바꾼다. 자기 자신의 역함수다."""
    jx = nx - 1 - ix if corner in ("x1y0", "x1y1") else ix
    jy = ny - 1 - iy if corner in ("x0y1", "x1y1") else iy
    return jx, jy


def axis_of(ix, iy, nx, ny, order, corner):
    # type: (int, int, int, int, str, str) -> int
    """격자 셀 (ix, iy) 를 축 번호로."""
    _check(nx, ny, order, corner)
    if not (0 <= ix < nx and 0 <= iy < ny):
        raise AddressingError(
            "격자 밖: (ix=%r, iy=%r) not in %dx%d" % (ix, iy, nx, ny)
        )
    jx, jy = _mirror(ix, iy, nx, ny, corner)
    if order == "row_major":
        return jy * nx + jx
    if order == "column_major":
        return jx * ny + jy
    # serpentine: 홀수 줄은 반대로 돈다
    run = jx if jy % 2 == 0 else nx - 1 - jx
    return jy * nx + run


def cell_of(axis, nx, ny, order, corner):
    # type: (int, int, int, str, str) -> Tuple[int, int]
    """축 번호를 격자 셀 (ix, iy) 로. `axis_of` 의 역함수."""
    _check(nx, ny, order, corner)
    if not (0 <= axis < nx * ny):
        raise AddressingError("축 번호 밖: %r not in 0..%d" % (axis, nx * ny - 1))
    if order == "row_major":
        jy, jx = divmod(axis, nx)
    elif order == "column_major":
        jx, jy = divmod(axis, ny)
    else:
        jy, run = divmod(axis, nx)
        jx = run if jy % 2 == 0 else nx - 1 - run
    return _mirror(jx, jy, nx, ny, corner)


def describe(nx, ny, order, corner):
    # type: (int, int, str, str) -> str
    """사람이 읽고 배선과 대조할 한 줄."""
    _check(nx, ny, order, corner)
    ox, oy = cell_of(0, nx, ny, order, corner)
    lx, ly = cell_of(nx * ny - 1, nx, ny, order, corner)
    return (
        "%dx%d, axis_order=%s, origin_corner=%s "
        "— axis 0 은 격자 (%d, %d), 마지막 축 %d 는 (%d, %d)"
        % (nx, ny, order, corner, ox, oy, nx * ny - 1, lx, ly)
    )
