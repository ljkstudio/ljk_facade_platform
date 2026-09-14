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
python -m core.machine --heights heights.json --receive 200    # 받는 자세 + 성형 자세 두 벌
```

REST 로 같은 것:

```
GET  /api/machine/bed             지금 쓰는 스펙과 각 숫자의 출처
POST /api/machine/job             핀 높이 → 축 명령 + 검사 + CSV
POST /api/geometry/fabricability  상류 게이트 — 이 곡면을 이 베드로 만들 수 있는가
```

상류 게이트의 한계값은 `core/geometry/fabricability.py` 의 `limits_from_bed()` 가 **이 스펙에서** 내려받는다. 게이트와 기계 검사가 서로 다른 숫자를 쓰면 둘 중 하나는 반드시 거짓말이 된다.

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
| `poses.py` | 받는 자세·수축 자세·전이. 공정 순서 두 벌을 만든다 |
| `cli.py` | `python -m core.machine` |

## 알아야 막지 않는 것 다섯

1. **출처를 안 적은 필드는 `assumed` 로 떨어진다.** 모르는 것을 아는 것으로 승격시키지 않는 방향이다. `_sources` 에 오타 난 필드명을 쓰면 로더가 오류를 낸다 — 조용히 넘기면 그 필드는 영원히 `assumed` 로 남는다.

2. **입력 순서와 축 순서는 다른 것이다.** 기하는 `grid.py:67` 의 `for j: for i:`(행 우선, ix 가 빠름)로 내놓고, 축 번호는 배선이 정한다. 섞으면 **거울상 패널**이 나오는데 모든 축이 정상 범위에서 움직이므로 성형품을 재기 전에는 모른다.

3. **클램프는 명령을 고치는 것이지 문제를 없애는 것이 아니다.** `--clamp` 를 줘도 위반은 그대로 남고 경고가 붙는다. 범위 검사는 클램프 **전** 값으로, 단차·기울기는 클램프 **후** 값으로 한다.

4. **단차와 기울기는 다른 제약이다.** 간격 200 mm 에서 단차 40 mm 는 11.3°(통과)지만 간격 100 mm 면 21.8°로 볼조인트 한계를 넘는다.

5. **`release` 는 셋이 다 서야 True 다** — 스펙 필드가 전부 `measured`·`datasheet` 이고, 영점 보정을 쟀고(`measured_at`), 검사 위반이 없을 때. 지금은 첫째부터 안 선다.

## 출처 네 낱말

| 낱말 | 뜻 | release 가능 |
|---|---|---|
| `measured` | 실물에서 쟀다 | ○ |
| `datasheet` | 제조사 문서에 있다 | ○ |
| `model` | 저장된 설계 모델에서 읽었다 | ✕ |
| `assumed` | 미검증. 형상을 굴리려고 넣은 값 | ✕ |

`model` 이 따로 있는 이유: **설계 의도와 실물은 다르고, 조립 뒤에 어느 쪽이었는지 알아야 한다.** 모델에서 읽는 것은 라이노 없이 된다:

```bash
python adaptive_mold/tools/measure_bed_from_3dm.py
```

## 지금 상태 (2026-09-14, 카탈로그 반영 후)

18개 필드 중 **9개 `datasheet`**, 4개 `model`, 5개 `assumed`. `measured` 는 아직 0개다 — 베드가 실물로 없다.

장비는 **Shenzhen DGR `DGRHT63-T5-L400-U-S20-F5-TLC86E-48V-12-LP`** 다. 근거 문서는 스펙 JSON 의 `_provenance` 에 적어 두었다.

| 필드 | 값 | 출처 |
|---|---|---|
| `actuator.stroke_max_mm` | 400.0 | `datasheet` — 견적 DGR-TM20260521 |
| `actuator.lead_mm` · `steps_per_rev` · `gear_ratio` | 5.0 · 200 · 1.0 | `datasheet` — 볼스크루 리드 5 / 1.8°·5% / Inline 직결 |
| `rated_thrust_n` · `rated_speed_mm_s` · `max_rpm` | 5000 · 20.0 · 500 | `datasheet` |
| `position_accuracy_mm` | 0.01 | `datasheet` — 인코더 1000 ppr |
| `front_joint` | `fork_hinge` | `datasheet` — **U자 포크 힌지. 볼조인트가 아니다** |
| `nx`·`ny`·`spacing_mm` | 6 · 6 · 200.0 | `model` |
| `actuator.fixed_rise_mm` | 31.5 | `model` — as-drawn 캡 상단 z. **완전 수축인지 미확인** |
| `microsteps` · `max_tilt_deg` · `max_neighbor_delta_mm` · `origin_corner` · `axis_order` | | `assumed` |

**카탈로그가 바꾼 것 셋:**
1. **앞단이 포크 힌지다** — 한 축으로만 돈다. 캡 기울기 검사는 허용각을 등방으로 쓰므로 실제보다 관대하고, job 이 그 경고를 싣는다. 2축 기울기가 필요하면 핀 캡 쪽에 볼조인트나 짐벌이 따로 있어야 한다.
2. **오차 예산은 분해능이 아니라 위치정밀도다** — 마이크로스텝 양자화 0.0008 mm vs 카탈로그 ±0.01 mm. 분해능을 높여도 소용없다.
3. **사이클 타임이 생겼다** — 정격 20 mm/s(회전수 한계 500 rpm → 41.7 mm/s 보다 낮아 이쪽이 지배). 수축에서 T3 반구까지 **18.4 s**.

**모델과 발주품이 다르다.** 라이노 모델은 `L300` 도면으로 만들어졌는데 발주는 `L400` 이다 — 100 mm 차이라 `fixed_rise_mm` 도 다시 재야 한다.

측정이 들어오면 JSON 만 고치면 된다. 코드는 그대로다.

자세한 근거와 기각한 대안은 [`J-018`](../../docs/journal/J-018-M4-machine-job.md).
