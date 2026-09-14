# -*- coding: utf-8 -*-
"""job 을 파일로 — 기계가 읽는 JSON 과 사람이 읽는 CSV.

CSV 에 주석 줄을 붙이지 않는다. 사람은 편하지만 PLC·엑셀·파서마다 다르게
깨진다. 대신 **모든 행에 `job_hash` 를 넣는다** — 열이 하나 느는 대신
떠돌던 CSV 한 장만 주워도 어느 job 의 것인지 알 수 있다.

파일명에도 해시를 넣는다. 같은 패널을 두 번 뽑으면 스펙·보정·핀높이가
전부 같을 때만 같은 이름이 된다.
"""

from __future__ import annotations

import io
import json
import os
from typing import Dict, List, Tuple

#: CSV 열 순서. 바꾸면 받는 쪽이 조용히 틀린 열을 읽는다 — 늘릴 때는 뒤에 붙인다.
CSV_COLUMNS = (
    "job_hash",
    "axis",
    "ix",
    "iy",
    "pin_height_mm",
    "zero_offset_mm",
    "requested_stroke_mm",
    "stroke_mm",
    "clamped",
    "steps",
    "achieved_stroke_mm",
    "achieved_pin_height_mm",
    "error_mm",
    "pass_index",
)


def job_to_json(job, indent=2):
    # type: (object, int) -> str
    return json.dumps(job.as_dict(), ensure_ascii=False, indent=indent, sort_keys=True) + "\n"


def _rows(job):
    for command in job.commands:
        row = command.as_row()
        row["job_hash"] = job.job_hash
        row["pass_index"] = job.pass_index
        cells = []
        for key in CSV_COLUMNS:
            value = row[key]
            if isinstance(value, bool):
                cells.append("1" if value else "0")
            elif isinstance(value, float):
                cells.append("%.4f" % value)
            else:
                cells.append(str(value))
        yield ",".join(cells)


def job_to_csv(job):
    # type: (object) -> str
    return jobs_to_csv([job])


def jobs_to_csv(jobs):
    # type: (list) -> str
    """여러 벌을 **표 하나**로. 머리글은 한 번만 나온다.

    벌마다 CSV 를 만들어 이어 붙이면 머리글이 중간에 또 나와 파서가 깨진다.
    그래서 벌 구분은 줄이 아니라 `pass_index` **열**이 한다.
    """
    lines = [",".join(CSV_COLUMNS)]
    for job in jobs:
        lines.extend(_rows(job))
    return "\n".join(lines) + "\n"


def job_stem(job):
    # type: (object) -> str
    """파일 이름의 몸통. 패널 이름 + 해시."""
    name = "".join(
        ch if (ch.isalnum() or ch in "-_") else "_" for ch in (job.panel_name or "job")
    )
    return "%s_%s" % (name, job.job_hash)


def write_job(job, out_dir, stem=None):
    # type: (object, str, str) -> Tuple[str, str]
    """`<stem>.json` 과 `<stem>.csv` 를 쓴다. 경로 둘을 돌려준다."""
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    stem = stem or job_stem(job)
    json_path = os.path.join(out_dir, stem + ".json")
    csv_path = os.path.join(out_dir, stem + ".csv")
    with io.open(json_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(job_to_json(job))
    with io.open(csv_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(job_to_csv(job))
    return json_path, csv_path


def read_job_csv(path):
    # type: (str) -> List[Dict[str, str]]
    """쓴 것을 되읽는다. 열 순서가 어긋나면 여기서 걸린다."""
    with io.open(path, encoding="utf-8") as f:
        raw = f.read().strip().splitlines()
    if not raw:
        raise ValueError("빈 CSV: %s" % path)
    header = raw[0].split(",")
    if tuple(header) != CSV_COLUMNS:
        raise ValueError("CSV 열이 다르다: %s" % (header,))
    out = []
    for line in raw[1:]:
        cells = line.split(",")
        if len(cells) != len(CSV_COLUMNS):
            raise ValueError("열 개수가 다르다: %r" % (line,))
        out.append(dict(zip(CSV_COLUMNS, cells)))
    return out
