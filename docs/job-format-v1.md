# `amv1.moldjob/1` — 몰드 job 파일 형식

> 제어반·PLC 를 만드는 쪽에 넘기는 **계약 문서**다. 이 형식만 알면 AMv1 핀 베드를 움직일 수 있고, 우리 코드를 읽을 필요가 없다.
>
> 만드는 쪽: `python -m core.machine --heights <핀높이.json> --out <폴더>`
> 검증하는 쪽: `python -m core.machine --verify <job.json>`

---

## 1. 무엇이 들어 있나

한 job 은 **핀 36개를 어디에 세울 것인가** 한 벌이다. 축마다 한 행이고, 행은 **스트로크(mm)와 스텝 수**를 둘 다 들고 있다.

파일은 둘로 나온다. **같은 내용이고 같은 `job_hash` 를 쓴다.**

| 파일 | 누가 읽나 |
|---|---|
| `<패널>_<해시>.json` | 기계. 스펙·보정표·검사 결과까지 전부 |
| `<패널>_<해시>.csv` | 사람·엑셀·단순 파서. 축별 명령만 |

## 2. 좌표 사슬 — 이것만 틀리지 않으면 된다

```
pin_height = fixed_rise + zero_offset[축] + stroke[축]
steps      = round(stroke / mm_per_step)
achieved   = steps × mm_per_step
```

- `pin_height` 는 **기하량**이다. 베드 기준면(격자 평면)에서 핀 상단까지.
- `stroke` 는 **기계량**이다. 액추에이터가 수축 상태에서 얼마나 나왔는가.
- `fixed_rise` 는 수축 상태에서 핀 상단이 이미 올라와 있는 높이. **이 값이 틀리면 36핀이 전부 같은 양 어긋난다** — 곡률은 맞고 두께만 틀리므로 가장 늦게 발견된다.
- `zero_offset` 은 축마다 다른 조립 오차(보정표). 보정 전에는 전부 0.

**제어반은 `steps` 를 그대로 쓰면 된다.** `stroke_mm` 은 사람이 확인하기 위한 것이고, 둘이 어긋나면 파일이 깨진 것이다(§6).

## 3. 축 번호 ↔ 격자

`bed.axis_order` 와 `bed.origin_corner` 가 대응을 정한다. 문서의 `addressing` 줄이 사람이 읽을 형태로 같은 말을 한다.

```
6x6, axis_order=row_major, origin_corner=x0y0 — axis 0 은 격자 (0, 0), 마지막 축 35 는 (5, 5)
```

**이것이 배선과 다르면 거울상 패널이 나온다.** 모든 축이 정상 범위에서 움직이고 장비는 멀쩡히 도므로 성형품을 재기 전에는 모른다. 확인 절차는 두 번이면 끝난다 — 축 0 에만 스트로크를 주고 어느 모서리 핀이 올라오는지 보고, 축 1 로 x 방향인지 y 방향인지 가른다.

## 4. JSON 구조

```jsonc
{
  "format": "amv1.moldjob/1",   // 이 문자열이 다르면 읽지 말 것
  "job_hash": "4bc36736dca2fcc7",
  "created_at": "2026-09-14T10:00:00",
  "panel_name": "T2_form",
  "pass_index": 1,              // 공정 순서. 0 = 받는 자세, 1 = 성형 자세
  "grid_order": "row_major",    // pin_heights 배열이 격자를 도는 순서
  "clamp": false,               // 범위를 넘는 스트로크를 잘랐는가
  "release": false,             // 실물에 걸어도 되는가 (§7)
  "addressing": "6x6, axis_order=row_major, …",

  "pin_heights": [ … 36개 … ],  // 입력. 반올림 전 정밀도 (§6)
  "from_pose": [ … 36개 … ],    // 직전 자세. 없으면 null (수축에서 출발)

  "bed":         { … 스펙과 각 값의 출처 … },
  "calibration": { … 축별 영점 오차 … },
  "warnings":    [ … ],
  "checks":      "사람이 읽는 검사 요약 여러 줄",

  "commands": [
    {
      "axis": 0, "ix": 0, "iy": 0,
      "pin_height_mm": 200.0,
      "zero_offset_mm": 0.0,
      "requested_stroke_mm": 168.5,  // 클램프 전
      "stroke_mm": 168.5,            // 실제 명령
      "clamped": false,
      "steps": 53920,
      "achieved_stroke_mm": 168.5,
      "achieved_pin_height_mm": 200.0,
      "error_mm": 0.0                // achieved - 요구. 부호가 있다
    }
  ]
}
```

**`bed` 블록의 모든 값은 출처를 달고 다닌다** — `measured`(실물 실측) · `datasheet`(제조사 문서) · `model`(설계 모델에서 읽음) · `assumed`(미검증). `bed.sources` 를 볼 것.

## 5. CSV 열

열 순서는 고정이다. **늘릴 때는 뒤에만 붙인다** — 받는 쪽이 조용히 틀린 열을 읽지 않게.

```
job_hash,axis,ix,iy,pin_height_mm,zero_offset_mm,requested_stroke_mm,
stroke_mm,clamped,steps,achieved_stroke_mm,achieved_pin_height_mm,error_mm,pass_index
```

- `clamped` 는 `0`/`1`.
- **모든 행에 `job_hash` 가 있다.** 떠돌던 CSV 한 장만 주워도 어느 job 인지 알기 위해서다.
- 여러 벌은 **표 하나**로 나온다. 머리글은 한 번이고, 벌 구분은 `pass_index` **열**이 한다. 벌마다 CSV 를 만들어 이어 붙이면 머리글이 중간에 또 나와 파서가 깨진다.
- 주석 줄은 없다. 순수 표다.

## 6. 자기검증 — 파일이 깨졌는지 파일만 보고 안다

`job_hash` 는 **스펙 지문 + 보정표 지문 + 입력 핀 높이 + `grid_order` + `clamp` + `panel_name` + `pass_index` + `from_pose`** 의 SHA-256 앞 16자리다. 그래서 문서만으로 다시 계산된다.

```bash
python -m core.machine --verify job.json
```

세 겹으로 본다:

1. **구조** — 필수 키, `format`, 명령 개수, 축 번호의 유일성, 격자 셀이 `axis_order`·`origin_corner` 와 맞는가.
2. **산술** — 행마다 §2 의 사슬을 다시 계산해 대조.
3. **지문** — `job_hash` 재계산.

**입력 핀 높이가 `pin_heights` 에 반올림 전 정밀도로 따로 실려 있는 이유가 3번이다.** 명령 행의 `pin_height_mm` 은 4자리로 줄여 쓰므로 그 값으로는 해시가 안 맞는다.

**산술 검증의 기준은 행이 아니라 입력이다.** 명령 행의 `stroke_mm` 도 4자리로 저장되므로 그것으로 `steps` 를 재계산하면 반올림 경계에서 1 어긋난다(§7-1). `pin_heights` 와 `calibration.zero_offset_mm` 에서 다시 계산한다.

실측: 명령 한 행의 `steps` 를 2 늘렸더니 두 줄로 걸렸다.

```
[FAIL] T1_3ae3857cdbcd43e6.json
       축 5: steps 와 achieved_stroke_mm 이 안 맞는다
       축 5: steps 가 입력에서 계산한 값과 다르다 (문서 53922, 계산 53920)
```

## 7. `release` 를 믿지 말 것 — 지금은 항상 `false` 다

```
release = 스펙이 전부 measured·datasheet  AND  영점 보정을 쟀다  AND  검사 위반 0
```

2026-09-14 기준 첫째부터 안 선다 — 베드가 아직 실물로 없다. **몇 개가 미검증인지는 여기 적지 않는다**(손으로 적은 수는 측정이 들어와도 안 고쳐진다). 수는 job 문서가 들고 다닌다 — `bed.sources` 가 필드마다 출처를 달고, 미검증이 있으면 `warnings` 가 그 목록을 싣는다. **`release: false` 인 job 으로 실물을 움직이지 말 것** — 형상을 확인하는 용도다.

## 7-1. 참조 소비자 — 이 문서만 읽고 도는 것

계약이 충분한지 확인하는 방법은 하나다. **그 문서만 보고 장비를 움직여 보는 것.**

```bash
python -m core.machine --simulate job.json
```

`core/machine/simulator.py` 는 `dict` 하나만 받는다. 우리 자료형을 쓰지 않으므로 다른 언어로 다시 써도 된다. 필요한 값이 문서에 없으면 **추측하지 않고 멈춘다** — 그 멈춤 하나하나가 계약의 구멍이다.

실측(T3 반구, 받는 자세 → 성형 자세):

```
[FAIL] T3_form_….json
       축 36개, 10.0 s, 최장 이동 200.0 mm
       이웃 단차  끝점 최대 243.1 mm · 경로 최대 243.1 mm
       사건 4개:
         [neighbor_over] t=1.52 s — 축 1·7 단차 60.9 mm (한계 60.0) — 기울기 16.9도
         [tilt_over]     t=1.52 s — 축 1·7 기울기 16.9도 (한계 12.0)
[OK]   T3_receive_….json
       축 36개, 8.4 s, 최장 이동 168.5 mm — 사건 없음
```

이 연습이 실제로 찾아낸 것 둘:

- **검증기가 반올림된 칸으로 `steps` 를 재계산하고 있었다.** 행의 `stroke_mm` 은 4자리로 저장되므로 `round(stroke_mm / step)` 이 원래 값과 1 어긋날 수 있다(실측: 7248 vs 7247). 기준은 `pin_heights` 와 `calibration` 의 **원래 정밀도** 값이어야 한다.
- **`from_pose` 의 범위를 아무도 안 보고 있었다.** 검증기는 명령 행만 봤다. 출발 자세가 스트로크 밖이면 시뮬레이터가 `limit_over` 로 잡는다.

## 8. `bed.motion` — 홈잉·가감속·이상 시 거동

정해 두지 않으면 실물에서 사고가 나는 셋이다. **값을 지어내지 않고 파라미터로 두되 기본값마다 근거를 달았다** — 근거는 `bed.notes` 에 필드별로 실려 있다.

```jsonc
"motion": {
  "fault_response": "stop_all",     // ← 안전. §8-1
  "homing_speed_ratio": 0.25,       // 정격 × 이 비율 = 5.0 mm/s
  "homing_speed_mm_s": 5.0,         // 파생값
  "homing_backoff_mm": 2.0,
  "homing_order": "all_at_once",
  "accel_time_s": 0.5,              // 정격 속도까지. 0 이면 모름
  "accel_mm_s2": 40.0               // 파생값
}
```

**절대값 대신 비율·시간으로 둔 것 둘.** 원점 복귀 속도는 `mm/s` 가 아니라 **정격의 비율**이다 — 정격이 바뀌어도 "천천히 간다"는 뜻이 유지된다. 가속도는 `mm/s²` 가 아니라 **정격 속도까지 걸리는 시간**이다 — 가속도를 직접 적으면 정격이 바뀔 때 같은 숫자의 뜻이 달라진다.

`accel_time_s` 가 `0` 이면 **모름**이고, 그때 이동 시간은 등속 가정의 **아래 어림**이다. 값이 있으면 시간이 늘어난다. 사다리꼴 구간에서는 `T = d/v + v/a` 이므로 가감속이 더하는 시간은 거리와 무관하게 `v/a` 하나다(지금 스펙에서 0.5 s).

### 8-1. 이상 시 거동 — 기본은 전 축 정지

| 값 | 뜻 |
|---|---|
| **`stop_all`** (기본) | 전 축 즉시 정지 |
| `hold_faulted_continue_others` | 이상 축만 세우고 나머지는 목표까지 |
| `continue_all` | 무시하고 전부 진행 |

**기본이 아닌 것을 고르려면 스펙에 명시해야 한다.** 왜 그런지는 숫자로 나온다 — 전 축이 260 mm 를 올라가는 도중 `t = 1.0 s` 에 축 0 이 멈추면:

```
stop_all                       이웃 단차 0 mm   (전부 15 mm 에서 정지)
hold_faulted_continue_others   이웃 단차 245 mm (축 0 만 15 mm, 이웃은 260 mm)
                               한계는 60 mm 다
```

`python -m core.machine --simulate job.json --fault-axis 0 --fault-at 1.0` 로 재현된다.

**`stop_all` 은 중간에 세워도 안전하다**는 것이 §9 의 단조성에서 따라온다 — 멈춘 자세의 이웃 단차는 출발·도착 중 큰 쪽을 넘지 못한다. 그래서 "달리다 세운 자세가 더 나쁠까"를 따로 걱정하지 않아도 된다.

### 8-2. 원점 복귀 절차는 스펙에서 나온다

```bash
python -m core.machine --commission homing
```

```
원점 복귀 — all_at_once, 1그룹, 최악 80.8 s (전체 80.8 s)
  1. 전 축을 수축 방향으로 5.0 mm/s 로 보낸다. 리밋 스위치가 닫힐 때까지 —
     핀이 어디 있는지 모르므로 최악은 전 스트로크 400 mm 다.
  2. 스위치에서 2.0 mm 되물러난다 (신장 방향).
  3. 같은 속도로 다시 수축해 스위치를 친다. 접점의 반복도를 쓰기 위한 것이다.
  4. 그 자리를 stroke = 0 으로 삼는다. 이 높이가 스펙의 fixed_rise_mm(31.5 mm)여야
     하고, 축마다의 차이가 영점 보정표가 된다.
```

**원점 복귀가 성형 한 벌보다 오래 걸린다.** 최악 80.8 s 대 공정 13.5 s — 정격의 1/4 로 전 스트로크를 훑기 때문이다. 기동할 때마다 돌릴 것인지, 브레이크로 위치를 들고 있다가 생략할 것인지는 운용 결정이고, 그 결정에 필요한 숫자가 이것이다.

`homing_order` 를 `row_by_row` 로 내리면 이 시간이 `ny` 배가 된다. 전원 용량이 모자랄 때만 고를 것.

**4번이 영점 보정과 이어진다.** 스위치가 잡은 자리가 스펙의 `fixed_rise_mm` 여야 하고, 축마다의 차이가 그대로 `calibration.zero_offset_mm` 다 — `--commission sheet` 가 그 측정지를 낸다.

### 8-3. 아직 형식에 없는 것

- **모션 순서.** v1 은 절대 명령 한 벌이다. 축을 순차로 보내야 하면 `pass_index` 를 늘려 표현한다.
- **저크(S-커브).** 사다리꼴로 본다. S-커브를 쓰면 실제 시간은 조금 더 길다.
- **축별 속도.** 전 축이 같은 속도라고 가정한다. 이것이 §9 의 전제다.
- **이상 검출 방법.** 무엇을 이상으로 볼지(추력 초과·탈조·엔코더 편차)는 제어반 몫이다.
- **정지 거리.** `stop_all` 이 얼마 만에 서는지 — 비상정지 감속도를 모른다.
- **힘·토크.** 정격 추력은 `bed.actuator.rated_thrust_n` 에 있지만, 성형에 필요한 힘은 아직 아무도 모른다.

## 9. 동시 이동의 안전 — 끝점만 봐도 되는 이유

모든 축이 **같은 속도로 동시에** 출발하면, 이웃 두 핀의 높이 차는 시간에 대해 **단조**다. 따라서 중간에 한계를 넘는 일이 없고 **출발 자세와 도착 자세만 검사하면 충분하다.**

증명은 짧다. 두 축이 다 움직이는 동안 차의 변화율은 `0`(같은 방향) 또는 `±2v`(반대 방향)이고, 한 축이 먼저 끝나면 `±v` 가 되는데 **부호가 바뀌지 않는다**. 각 축의 진행 방향이 도중에 안 바뀌기 때문이다.

**가감속이 붙어도 성립한다.** 같은 가속도·같은 정격이면 멀리 가는 축의 속도가 매 순간 가까이 가는 축 이상이라(프로파일이 포개진다) 부호가 여전히 안 바뀐다. 증명을 믿지 않고 무작위 자세로 실행해 확인했다 — 경로 최댓값이 끝점 최댓값과 일치한다.

**이 성질은 "같은 속도"에 기대고 있다.** 제어반이 축마다 다른 속도를 쓰거나 일부만 먼저 보내면 깨진다 — 그때는 경로를 표본으로 검사해야 한다. 지금 구현은 그 가정이 깨지는 경우를 따로 잡아낸다(`core/machine/checks.py`).

## 10. 완료 보고 `amv1.moldresult/1` — 장비가 돌려주는 것

job 을 보내는 쪽은 **끝났는지, 그리고 실제로 그 자리에 섰는지** 알아야 한다. 보고서는 job 과 `job_hash` 로 묶인다. 엉뚱한 job 에 붙이면 거부된다 — **추적이 거짓이 되는 것이 기록이 없는 것보다 나쁘다.**

```jsonc
{
  "format": "amv1.moldresult/1",
  "job_hash": "b3176aaa44c6d3f0",   // 어느 job 에 대한 보고인가
  "bed_fingerprint": "0c14c04f…",   // 어느 스펙으로 돌렸나
  "status": "ok",                   // ok | fault | aborted
  "started_at": "", "finished_at": "", "elapsed_s": 8.4,
  "operator": "", "note": "",
  "axis_count": 36,                 // 이 보고서가 덮는 축 수 (§10-1)
  "axes": [
    { "axis": 0, "reached_pin_top_mm": 200.0, "steps_done": 53920, "fault": "" }
  ],
  "faults": [
    { "axis": 3, "kind": "limit", "at_s": 1.2, "detail": "…" }
  ]
}
```

### 10-1. `axis_count` 가 따로 있는 이유

**축 번호의 최댓값으로 개수를 추정하면 마지막 축이 통째로 빠진 것을 못 잡는다.** 35번이 없으면 최댓값이 34가 되고 "0..34 가 다 있다"로 통과한다. 문서가 스스로 몇 축을 덮는지 말해야 한다.

### 10-2. 대조

```bash
python -m core.machine --reconcile job.json result.json
```

```
job     b3176aaa44c6d3f0
보고서  simulator (ok)
판정  ok (허용 ±0.0100 mm)
편차  최대 0.0000 mm (전 축 일치) — 초과 0개
이상  0건
```

허용오차는 **카탈로그 위치 정밀도**(`bed.actuator.position_accuracy_mm`)다. 없으면 스텝 하나를 쓴다 — 지어내지 않고 문서에서 가져온다. 판정은 셋: `ok` · `out_of_tolerance` · `faulted`(이상이 있으면 공차 판정보다 우선한다).

시뮬레이터가 보고서를 낼 수 있으므로 **하드웨어 없이 한 바퀴가 돈다**: job → 실행 → 보고 → 대조.

```bash
python -m core.machine --simulate job.json --emit-result out/
```

---

**버전 규칙:** `format` 의 숫자는 **읽는 쪽이 깨질 때만** 올린다. 열이나 키가 뒤에 늘어나는 것은 올리지 않는다.
