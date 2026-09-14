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
python -m core.machine --verify build/jobs/*.json              # 파일이 깨졌는지 파일만 보고
python -m core.machine --simulate build/jobs/*.json            # 문서만 읽고 돌려 본다
python -m core.machine --simulate job.json --emit-result out/  # 보고서까지
python -m core.machine --reconcile job.json result.json        # 시킨 대로 했는가
```

베드가 생긴 날:

```bash
python -m core.machine --commission homing        # 원점 복귀 절차 (최악 80.8 s)
python -m core.machine --commission probe          # 배선 확인 두 번
python -m core.machine --commission sheet > zero.csv
#   전 축을 수축으로 보내고 핀 상단을 재어 measured 열을 채운 뒤
python -m core.machine --ingest zero.csv --measured-at 2026-09-14 --method "dial gauge" --out cal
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
| `hardware/amv1_bed.json` | AMv1 6×6 베드. **개수는 아래 생성 표가 말한다** |
| `addressing.py` | 격자 (ix, iy) ↔ 축 번호. 순서 3가지 × 원점 모서리 4가지 |
| `calibration.py` | 축별 영점 오차표 |
| `job.py` | 변환과 job 생성 |
| `checks.py` | 검사 넷 — 전부 여유(margin)로 답한다 |
| `export.py` | `job.json` · `job.csv` |
| `poses.py` | 받는 자세·수축 자세·전이. 공정 순서 두 벌을 만든다 |
| `validate.py` | job 문서 자기검증 (구조·산술·지문) |
| `simulator.py` | 참조 소비자 — 문서만 읽고 36축을 돌려 본다 |
| `result.py` | 완료 보고 `amv1.moldresult/1` 과 명령·실제 대조 |
| `commissioning.py` | 배선 확인 절차와 영점 측정지 |
| `runstate.py` | **기계가 지금 어디 있는가** — 한 벌을 받아도 되는지 판단한다 |
| `homing.py` | 원점 복귀 절차 — 스펙에서 나온다 |
| `profile.py` | 사다리꼴 이동 프로파일 |
| `cli.py` | `python -m core.machine` |

## 알아야 막지 않는 것 다섯

1. **출처를 안 적은 필드는 `assumed` 로 떨어진다.** 모르는 것을 아는 것으로 승격시키지 않는 방향이다. `_sources` 에 오타 난 필드명을 쓰면 로더가 오류를 낸다 — 조용히 넘기면 그 필드는 영원히 `assumed` 로 남는다.

2. **입력 순서와 축 순서는 다른 것이다.** 기하는 `grid.py:67` 의 `for j: for i:`(행 우선, ix 가 빠름)로 내놓고, 축 번호는 배선이 정한다. 섞으면 **거울상 패널**이 나오는데 모든 축이 정상 범위에서 움직이므로 성형품을 재기 전에는 모른다.

3. **클램프는 명령을 고치는 것이지 문제를 없애는 것이 아니다.** `--clamp` 를 줘도 위반은 그대로 남고 경고가 붙는다. 범위 검사는 클램프 **전** 값으로, 단차·기울기는 클램프 **후** 값으로 한다.

4. **단차와 기울기는 다른 제약인데, 지금 스펙에서는 기울기만 걸린다.** 간격 200 mm 에서 허용각 12° 는 **42.5 mm** 라 이웃 단차 한계 60 mm 보다 항상 먼저 걸린다 — **60 은 장식이다.** 한계를 둘 두면 *지금 걸리는 것이 무엇인가*를 같이 내놓아야 한다(`binding_limit`). 안 그러면 큰 쪽이 장식인 줄 모른 채 그 값을 근거로 판단하고, 실제로 상류 게이트가 그렇게 **하류보다 관대해져 있었다**(J-024). 만들 수 있는 곡률은 `python -m core.machine --envelope`.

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

## 지금 상태

<!-- spec-table:begin -->

장비 **DGRHT63-T5-L400-U-S20-F5-TLC86E-48V-12-LP** — 베드 스펙 지문 `6f9cbf868a91ed4f`.

필드 24개 중 **실물 근거 13개**(measured 0 · datasheet 9 · policy 4), 나머지 11개(model 4 · assumed 7).
`release` 가능: **아니오**

| 필드 | 값 | 출처 | 근거 |
|---|---|---|---|
| `격자 nx` | 6 | `model` | test_panels.3dm 의 Bake 레이어 블록 인스턴스 36기. tools/measure_bed_from_3dm.py 로 재현 가능 |
| `격자 ny` | 6 | `model` | 같음 |
| `핀 간격 (mm)` | 200 | `model` | 같음 — 인스턴스 변환 원점의 x·y 간격이 전부 200.0 (바운딩박스 중심으로 재면 안 된다, 몸체가 비대칭이다) |
| `이웃 단차 한계 (mm)` | 60 | `assumed` | 미검증. 탄성 중간층이 아직 안 정해졌다 — J-004 의 V 방향 처짐과 같이 결정할 값 |
| `축 0 모서리` | x0y0 | `assumed` | 미검증. 제어반 배선 전이라 선언만 해 둔 것이다 |
| `축 번호 순서` | row_major | `assumed` | 미검증. 같음 |
| `스트로크 (mm)` | 400 | `datasheet` | DGR 견적 DGR-TM20260521 p.1 'Stroke: 400mm'. 앞선 DGR-TM20260513 은 L300 이었고 라이노 모델은 그 L300 도… |
| `수축 시 핀 상단 (mm)` | 31.5 | `model` | 모델의 as-drawn 자세에서 캡 상단이 z=+31.5 (격자 기준면 z=0). 같은 자세에서 로드가 튜브 위로 35.0 나와 있다. 그 자세가 완전 수축인… |
| `볼스크루 리드 (mm)` | 5 | `datasheet` | DGR-TM20260521 p.1 'Ball Screw lead: 5mm, diameter 20mm'. 모델코드 T5 와 일치 |
| `1회전 스텝` | 200 | `datasheet` | DGR-TM20260513 p.1 'Step degree: 1.8도±5%/step' → 360/1.8 = 200 |
| `마이크로스텝` | 8 | `assumed` | 미검증. 드라이버 DIP/파라미터를 아직 안 봤다. CL86 계열은 200~51200 pulse/rev 범위라 8(1600)은 그 안의 한 점일 뿐이다. 그리… |
| `감속비` | 1 | `datasheet` | DGR-TM20260521 p.1 'Inline type' — 모터가 볼스크루와 동축 직결이라 감속 없음 |
| `캡 허용각 (deg)` | 12 | `assumed` | 미검증. 게다가 앞단이 볼조인트가 아니라 U자 포크 힌지다(actuator.front_joint) — 이 각을 등방으로 쓰면 안 된다 |
| `정격 추력 (N)` | 5000 | `datasheet` | DGR-TM20260521 p.1 'Rated thrust: 5kN' |
| `정격 속도 (mm/s)` | 20 | `datasheet` | DGR-TM20260521 p.1 'Rated speed: 20mm/s' |
| `권장 최고 회전수 (rpm)` | 500 | `datasheet` | DGR-TM20260513 p.1 'Suggest use rotation speed: under 500rpm' → 리드 5 mm 로 41.7 mm/s. 정격 … |
| `위치 정밀도 (± mm)` | 0.01 | `datasheet` | DGR-TM20260521 p.1 'Position accuracy: ±0.01mm'. 인코더 1000ppr(DGR-TM20260513) |
| `로드 앞단 관절` | fork_hinge | `datasheet` | DGR-TM20260521 p.1 'Front end: U-shaped fork hinge, front flange' — 포크 힌지는 한 축으로만 돈다 |
| `이상 시 나머지 축` | stop_all | `policy` | 정한 값(policy). 가장 보수적인 쪽을 기본으로 둔다 — 한 축이 멈췄는데 나머지가 목표까지 가면 그 축만 남고 판이 기울어 중간층과 시트가 뒤틀린다. … |
| `원점 복귀 속도 비율` | 0.25 | `policy` | 정한 값(policy). 정격의 1/4. 절대값이 아니라 비율로 두어 정격이 바뀌어도 '천천히 간다'는 뜻이 유지되게 했다. 스토퍼를 치는 동작이므로 정격으로… |
| `원점 되물림 (mm)` | 2 | `assumed` | 미검증. 리밋 스위치를 친 뒤 되물러나는 거리. 스위치 히스테리시스를 모르므로 2 mm 는 가정이다 — 드라이버 설정을 볼 때 같이 확인할 것 |
| `원점 복귀 단위` | all_at_once | `policy` | 정한 값(policy). 전 축 동시. 리밋 스위치가 축마다 따로 있으므로(견적 0521 'With limit switches x 2') 나눠 돌 이유가 없다… |
| `motion.after_fault` | require_homing | `policy` | 우리가 정한 것. 이상으로 선 뒤에는 위치를 **잃은 것으로 본다** — 급정지에서 탈조하면 스텝으로 센 위치가 틀리고, 그 자세를 from_pose 로 믿고… |
| `정격 속도까지 (s)` | 0.5 | `assumed` | 미검증. 정격 속도(20 mm/s)까지 0.5 s → 40 mm/s². 카탈로그에 가감속이 없어 넣은 자리표시다. **가속도를 직접 적지 않고 시간으로 둔 이… |

파생값: 스텝당 **0.003125 mm**, 실효 이송 속도 **20.0 mm/s**.

> 이 구간은 `adaptive_mold/tools/sync_spec_docs.py` 가 생성한다. 손으로 고치지 말 것.

<!-- spec-table:end -->

**카탈로그가 바꾼 것 셋:**
1. **앞단이 포크 힌지다** — 한 축으로만 돈다. 캡 기울기 검사는 허용각을 등방으로 쓰므로 실제보다 관대하고, job 이 그 경고를 싣는다. 2축 기울기가 필요하면 핀 캡 쪽에 볼조인트나 짐벌이 따로 있어야 한다.
2. **오차 예산은 분해능이 아니라 위치정밀도다** — 마이크로스텝 양자화 0.0008 mm vs 카탈로그 ±0.01 mm. 분해능을 높여도 소용없다.
3. **사이클 타임이 생겼다** — 정격 20 mm/s(회전수 한계 500 rpm → 41.7 mm/s 보다 낮아 이쪽이 지배). 수축에서 T3 반구까지 **18.4 s**.

**모델과 발주품이 다르다.** 라이노 모델은 `L300` 도면으로 만들어졌는데 발주는 `L400` 이다 — 100 mm 차이라 `fixed_rise_mm` 도 다시 재야 한다.

측정이 들어오면 JSON 만 고치면 된다. 코드는 그대로다.

받을 것 목록은 [`docs/need-from-you.md`](../../docs/need-from-you.md).
제어반 쪽에 넘기는 형식 명세는 [`docs/job-format-v1.md`](../../docs/job-format-v1.md).
자세한 근거와 기각한 대안은 [`J-018`](../../docs/journal/J-018-M4-machine-job.md) · [`J-019`](../../docs/journal/J-019-M4-datasheet-and-gate.md).

---

## 값을 흔들어 본다 — 언제 돌리나

숫자를 고쳤는데 아무 테스트도 안 깨지면 둘 중 하나다: **그 값이 아무것도 안
바꾸고 있거나, 바꾸는데 아무도 안 보고 있거나.** `tools/mutate_spec.py` 가
스펙 값을 하나씩 일부러 틀리게 바꿔 실패 개수를 센다. 첫 측정에서 26개 중
**5개가 안 잡혔고 둘이 안전 분기**였다 — `fault_response` 를 `continue_all` 로
바꿔도 434개 중 0개가 실패했다(정책 테스트가 전부 자기 손으로 베드를 만들어 써서,
**출하본이 분기의 어느 쪽에 서 있는지**는 아무도 안 봤다).

| 언제 | 무엇을 | 얼마나 |
|---|---|---|
| **항상** (게이트) | `tests/machine/test_mutation_coverage.py` — 흔들 목록이 빠짐없는가 | ms |
| **정책·모드·안전 거동을 건드렸을 때** | `mutate_spec.py --quick` | ~40 s |
| **스펙 구조가 바뀌었을 때·릴리스 전** | `mutate_spec.py` | ~3 분 |

게이트가 답하는 것은 "흔들 목록이 빠짐없는가"이고, "흔들었을 때 깨지는가"는
여전히 사람이 돌려야 안다. **둘은 다른 질문이고, 앞쪽만 자동화된다.**

되읽기 실패(`echo`)와 행동 실패(`behaviour`)를 나눠 센다 — 값을 되읽는 테스트가
깨지는 것은 "파일을 읽는다"의 증명이지 "그 값이 무언가를 바꾼다"의 증명이 아니다.
