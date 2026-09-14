# -*- coding: utf-8 -*-
"""**한글을 찍는 도구는 cp949 콘솔에서 죽으면 안 된다.**

과거 결함 되살리기(`tools/replay_bugs.py`)에서 헤드리스로 유일하게 안 잡히던
것이 이것이었다(`b0303c5`). 되살려도 pytest 는 아무 말이 없다 — **pytest 의
stdout 은 이미 utf-8 이라 결함이 나타날 수 없기 때문이다.** 사람이 한국어
Windows 콘솔에서 도구를 돌릴 때만 터진다:

    UnicodeEncodeError: 'cp949' codec can't encode character '\\u2014'

검사 자체는 멀쩡한데 **출력 한 줄 때문에 결과를 못 보는** 종류라 더 나쁘다.
게이트가 죽으면 사람은 게이트를 건너뛴다.

그래서 여기 둘을 본다:

1. 한글을 찍는 실행 진입점은 전부 stdout 을 utf-8 로 돌려놓았는가 (정적)
2. 실제로 cp949 stdout 을 주고 돌려도 안 죽는가 (동작)

1번을 찾다가 `run_csharp_tests.py` 가 같은 결함을 그대로 들고 있는 것을
발견했다 — 한글 12줄을 찍는데 아무도 안 돌려놓았다.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KOREAN = re.compile(r"[가-힣]")
RECONFIGURE = "sys.stdout.reconfigure"

#: 콘솔 인코딩을 안 돌려도 되는 것 → 사유. **한글을 안 찍는 것만 여기 온다.**
EXCUSED = {
    "core/machine/__main__.py": "cli.py 를 부르기만 한다 — 거기서 돌린다",
    "adaptive_mold/tools/make_icons.py": "한글을 안 찍는다",
}


def entry_points():
    """`__main__` 진입점이 있는 파이썬 파일 전부."""
    out = []
    for base in ("adaptive_mold/tools", "core", "api"):
        for root, _dirs, files in os.walk(os.path.join(REPO, base)):
            if "__pycache__" in root:
                continue
            for fn in sorted(files):
                if not fn.endswith(".py"):
                    continue
                path = os.path.join(root, fn)
                with io.open(path, encoding="utf-8") as f:
                    text = f.read()
                if "__main__" in text:
                    out.append((os.path.relpath(path, REPO).replace("\\", "/"), text))
    return out


def test_every_tool_that_prints_korean_reconfigures_stdout():
    """정적 — 진입점 목록이 자라면 여기서 걸린다."""
    offenders = []
    for rel, text in entry_points():
        prints_korean = any(
            "print(" in line and KOREAN.search(line) for line in text.splitlines()
        )
        if not prints_korean or RECONFIGURE in text:
            continue
        if rel in EXCUSED:
            offenders.append("%s — 한글을 찍는데 면제 목록에 있다 (%s)" % (rel, EXCUSED[rel]))
            continue
        offenders.append(rel)
    assert offenders == [], (
        "cp949 콘솔에서 죽는다 — sys.stdout.reconfigure(encoding='utf-8') 를 넣어라: %s"
        % ", ".join(offenders)
    )


def test_the_excuse_list_has_no_leftovers():
    """면제 사유가 낡으면 조용히 구멍이 된다."""
    known = {rel for rel, _ in entry_points()}
    for rel in EXCUSED:
        assert rel in known, "없어진 파일을 계속 면제하고 있다: %s" % rel


@pytest.mark.parametrize(
    "argv",
    [
        ["adaptive_mold/tools/mutate_spec.py", "--check"],
        ["adaptive_mold/tools/sync_spec_docs.py"],
        ["adaptive_mold/tools/replay_bugs.py", "--list"],
    ],
)
def test_a_cp949_console_does_not_kill_the_tool(argv):
    """동작 — **결함이 실제로 나타나는 조건을 만들어 준다.**

    pytest 의 stdout 이 이미 utf-8 이라 그냥 부르면 이 결함은 못 본다.
    `PYTHONIOENCODING` 으로 자식 프로세스에 cp949 를 주어 재현한다.
    """
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "cp949"
    proc = subprocess.run(
        [sys.executable, os.path.join(REPO, *argv[0].split("/"))] + argv[1:],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env,
    )
    assert "UnicodeEncodeError" not in (proc.stderr or ""), proc.stderr[-400:]
