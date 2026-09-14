# `core/machine` — 핀 높이를 축 명령으로

기하 파이프라인이 내놓는 `pin_heights` 는 **base_plane 격자점에서 곡면까지의 높이**다. 장비가 받는 것은 **축별 스트로크와 스텝**이다. 둘은 같은 숫자가 아니다.

```
pin_height[i] = fixed_rise + zero_offset[i] + stroke[i]
steps[i]      = round(stroke[i] / mm_per_step)
achieved[i]   = steps[i] * mm_per_step
```

`fixed_rise` 가 틀리면 36핀이 **전부 같은 양만큼** 어긋난다. 곡률은 맞고 두께만 틀리므로 검사에서 가장 늦게 발견된다. 그래서 이 값은 출처와 함께 다닌다.

라이노·Grasshopper 에 의존하지 않는다. `pytest` 로 전부 돈다.

## 5분 안에 돌려보기

```bash
python -m core.machine --heights plugin/fixtures/T3_hemisphere.json --panel T3
python -m core.machine --heights heights.json --out build/jobs --clamp
```

REST 로 같은 것:

```
GET  /api/machine/bed    지금 쓰는 스펙과 각 숫자의 출처
POST /api/machine/job    핀 높이 → 축 명령 + 검사 + CSV
```

## 파일

| 파일 | 하는 일 |
|---|---|
| `spec.py` | 베드·액추에이터 제원. **모든 필드가 출처를 단다** |
| `hardware/amv1_bed.json` | AMv1 6×6 베드. 지금은 13개 중 10개가 `assumed` |
| `addressing.py` | 격자 (ix, iy) ↔ 축 번호. 순서 3가지 × 원점 모서리 4가지 |
| `calibration.py` | 축별 영점 오차표 |
| `job.py` | 변환과 job 생성 |
| `checks.py` | 검사 넷 — 전부 여유(margin)로 답한다 |
| `export.py` | `job.json` · `job.csv` |
| `cli.py` | `python -m core.machine` |

## 알아야 막지 않는 것 다섯

1. **출처를 안 적은 필드는 `assumed` 로 떨어진다.** 모르는 것을 아는 것으로 승격시키지 않는 방향이다. `_sources` 에 오타 난 필드명을 쓰면 로더가 오류를 낸다 — 조용히 넘기면 그 필드는 영원히 `assumed` 로 남는다.

2. **입력 순서와 축 순서는 다른 것이다.** 기하는 `grid.py:67` 의 `for j: for i:`(행 우선, ix 가 빠름)로 내놓고, 축 번호는 배선이 정한다. 섞으면 **거울상 패널**이 나오는데 모든 축이 정상 범위에서 움직이므로 성형품을 재기 전에는 모른다.

3. **클램프는 명령을 고치는 것이지 문제를 없애는 것이 아니다.** `--clamp` 를 줘도 위반은 그대로 남고 경고가 붙는다. 범위 검사는 클램프 **전** 값으로, 단차·기울기는 클램프 **후** 값으로 한다.

4. **단차와 기울기는 다른 제약이다.** 간격 200 mm 에서 단차 40 mm 는 11.3°(통과)지만 간격 100 mm 면 21.8°로 볼조인트 한계를 넘는다.

5. **`release` 는 셋이 다 서야 True 다** — 스펙에 `assumed` 가 없고, 영점 보정을 쟀고(`measured_at`), 검사 위반이 없을 때. 지금은 첫째부터 안 선다.

## 지금 상태 (2026-09-14)

`hardware/amv1_bed.json` 의 13개 필드 중 **`nx`·`ny`·`spacing_mm` 만 `measured`**(`test_panels.3dm` 의 `Bake` 레이어, 200 mm 피치 36기)이고 나머지는 전부 `assumed` 다. 특히:

- `actuator.stroke_max_mm = 400` 은 **HT63 제원이 아니라** `adaptive_mold_v1` 의 소프트 클램프 기본값을 가져온 것이다.
- `actuator.fixed_rise_mm = 150` 은 **안 쟀다.**
- `origin_corner`·`axis_order` 는 제어반 배선 전이라 선언만 해 둔 것이다.

측정이 들어오면 JSON 만 고치면 된다. 코드는 그대로다.

자세한 근거와 기각한 대안은 [`J-018`](../../docs/journal/J-018-M4-machine-job.md).
