# kafc — 데이터 정제·판정 모듈 (①·②단계, F1 백엔드)

## 실행

```powershell
python -m kafc            # 정제·판정·검증 후 out/clean/ 저장
python -m kafc --g35      # G35 복제 주문까지 생성·판정
python -m kafc --zero-qty drop_order --fragile-blank N   # 정책 민감도
```

프로젝트 루트(`K-AFC_무인풀필먼트_투자판단`)에서 실행합니다. 1회 실행 약 20초.

## 시뮬레이션 엔진 (`kafc.sim`, F3)

```powershell
python tests/test_engine.py                      # A.12 예제·R3·B0 CAPEX 검산
python -m kafc.sim --scenario S0                 # B0·S0 1주 실행 → out/runs/B0_S0/
python -m kafc.sim --scenario S1 --name B0_S1    # PoC 추정치 반영
python -m kafc.sim --wip 10 --name B0_S0_wip10   # 정책 what-if
```

- `sim/config.py` SimConfig(구성·정책·시나리오), ArmParams(벤더/PoC/그리퍼), `capex()`
- `sim/data.py` 정제 결과 → 엔진 입력 배열 / `sim/engine.py` DES 엔진(R4~R9) / `sim/stats.py` KPI·저장
- 산출: `kpi.json`(답안 3-x 요약), `daily.csv`, `hourly.csv`, `orders_result.csv`, `stations.csv`,
  애니메이션용 `tasks.parquet`·`arm_log.parquet`·`charge_log.parquet`
- 해석 가정: 3회째 실패 시 언도킹은 실패 시점, 로봇팔은 복귀 1.0 s 후 다음 상품. 난수 시드 고정(`seed`)
- S2·G35: 고장·잼 이벤트표, 롤(스플라이서)·패드 한도, 근무조 인력과 작업 우선순위(A.9) 반영.
  `--splicer`, `--staff-night 1`, `--preempt "19:0.5:0.5"`(매일 19시 롤 잔량 50% 미만·패드 50% 초과 선제 교체)
- S2 추가 산출: `stops.csv`(설비 정지 구간·원인·주야), `staff_jobs.csv`(인적 개입 발생·대기·처리), `kpi.json`의 `s2`(답안 4-3, 4-4)
- S2 해석 가정: 정지 사유가 겹치면 원인별로 각각 집계 / 배터리는 작업 중(스테이션 대기 포함) 계속 소모되며 0 아래로도 내려갈 수 있음(작업 중단 규칙이 없으므로) → 다음 충전이 그만큼 길어짐

## 대안 비교·스트레스 테스트·리스크 (F6·F7)

```powershell
python -m kafc.sim.batch alternatives/round4.json --workers 5   # 대안 병렬 실행 → out/compare/round4.csv
python -m kafc.sim.risk                                          # alternatives/risks.json → out/compare/risk_register.md/.csv
```

- `alternatives/*.json`: 대안·what-if 정의(SimConfig 필드 + policy). 최종안 = `round4.json`의 `R4_wip10`
- what-if 정책 스위치: `p_fail_mult`(파지 실패확률 배수), `roll_cap_mult`(롤 용량 배수), `smaller_wip`(큰 bag 자리 예약)
- 피크 임차 로봇: `rented_robots`, `rent_months` (시뮬레이션 포함, CAPEX 제외, OPEX 임차료)
- 리스크 레지스터의 정량 영향은 kpi.json에서 읽은 값만 쓴다(기준 → 스트레스 → 대응 실행)

## 구성

| 파일 | 역할 |
|---|---|
| `config.py` | 경로, 부록 A 표준 상수(웨이브·bag·이동), **CleanPolicy**(정제 규칙 한곳 관리) |
| `loader.py` | 원천 CSV 적재(모든 열 문자열, BOM 처리) |
| `defects.py` | DefectLog — 결함 유형·건수·처리 규칙·샘플 기록(답안 1-6) |
| `clean.py` | `clean_sku` · `clean_orders` · `check_locations` · `clean_bins` · `clean_poc` · `estimate_poc` · `expand_g35` |
| `rules.py` | R1 `assign_wave` · R2 `judge_orders` · R3 `travel_time` / `travel_time_vec`(엔진 빈·로봇 선택용 벡터 버전) |
| `verify.py` | 검증 파일 대조(답안 2-1, 2-2) |
| `pipeline.py` | `run()` → `save()` / 엔진에서 다시 읽을 때 `load_clean()` |

## 코드에서 사용

```python
from kafc import CleanPolicy
from kafc.pipeline import run, load_clean
from kafc.rules import travel_time_vec, station_point

res = run(CleanPolicy(fragile_blank_as="N"), verbose=False)   # 메모리에서 바로 사용
res.summary["1-2_automatable_pct"]

orders = load_clean("orders_judged")                            # 저장본 사용(bag='NA' 보존)
```

## 주요 정제 정책(기본값) — 보고서 '모델과 가정'에 명시할 것

- SKU 중복 → updated_at 최신 / 최장변 < 60 mm → cm로 보고 ×10 / 0 < 무게 < 5 → kg로 보고 ×1000
- 치수 결측·무게 ≤ 0 → 자동화 불가(마스터결측) / 파손주의 공란 → Y(보수적)
- 주문: (order_id, line_no) 중복 제거 → 취소 주문 단위 제외 → qty ≤ 0 라인 제외
- 마스터 미등록 SKU 주문은 유효 주문에 포함하되 NA(SKU미등록), 가용 빈 없는 SKU 주문은 NA(가용빈없음)
- 빈: 위치 중복 시 bin_id 작은 빈 유지, 미등록 SKU·재고 ≤ 0 빈 제외
- PoC: 10/14 00:00~14:00 제외, 결과 공란은 이송시간/실패유형으로 복원, 파지시간 0 s·> 10 s는 시간 통계에서만 제외
- 불가 사유가 여럿이면 `NA_REASONS` 순서상 앞의 것으로 집계
- G35: 취소된 원 주문의 복제분 제외, 웨이브·일자는 이동된 접수 시각 기준(11/16로 넘어가는 주문 발생)

## 투자 권고·답안표 (⑦)

```powershell
python -m kafc.sim.decision   # → out/report/decision.md, answer_sheet.md/.csv, guarantees.csv, benefit.csv
```

- 권고 문구(조건부 승인, 핵심 조건)는 판단이므로 코드에 고정하고, 그 안의 수치는 모두 kpi.json·정제 결과·이벤트표·PoC에서 채운다.
- 보증 하한은 PoC 성공률의 95% Wilson 신뢰하한, 고장·잼 목표는 시뮬레이션 입력 이벤트표 수준이다.
- 기대효과는 평시 주 환산 × 52주, 할인·감가상각 미반영 단순 회수기간이다.

## 웹 서비스 (F1~F7)

```powershell
python -m streamlit run webapp/app.py
```

브라우저에서 http://localhost:8501 을 연다(설정: `.streamlit/config.toml`, localhost 전용·밝은 테마).

| 화면 | 기능 | 읽는/쓰는 산출물 |
|---|---|---|
| F1 데이터 적재·검증 | 정제 정책 선택 → 정제 재실행, 1-1~2-4 지표·결함표·검증표 | `out/clean/` |
| F2·F3 설정·실행 | 스테이션 슬롯·bag·로봇·충전기·WIP·인력·옵션·정책·what-if 설정, CAPEX 즉시 계산, 엔진 백그라운드 실행·로그 | `out/web_jobs/`, `out/runs/<이름>/` |
| F4 레이아웃 애니메이션 | 선택 시각부터 5~30분 구간의 로봇 위치·상태, 로봇팔 상태, 스테이션 대기열 재생 | `tasks/arm_log/charge_log/robot_fault_log.parquet` |
| F5 KPI 대시보드 | 정시출고율·UPH·CAPEX/OPEX·예외·개입, 시간대별 유입/처리·백로그·로봇팔·로봇·충전기, 정지·인력 작업 | `kpi.json`, `daily/hourly/stations/stops/staff_jobs.csv` |
| F6 시나리오 비교 | 대안 비교표, CAPEX × 11/11 정시출고율 산점도(470억 한도선), 실행별 백로그·일별 정시출고율 | `out/compare/all_rounds.csv` + 개별 실행 |
| F7 병목·리스크 보고서 | 피크 구간 규칙 기반 병목 진단, 리스크 Top 5, 투자 권고, 부록 C 답안표(재생성·내려받기) | `out/compare/risk_register.md`, `out/report/` |

- F4 위치는 엔진 로그의 구간 시각(배정·빈 도착·스테이션 도착·도킹·언도킹·반납)을 ㄱ자 경로로 보간한 표시용이다. 애니메이션 로그가 있는 최종안 실행: `FINAL_S2`, `FINAL_G35_P2`.

## 센터 전체 6개 영역 모델 (빠른 모드, `kafc/fc`)

웹 첫 화면 **센터 3D·스카다 (6개 영역)**. 1회 약 5초(11/10 12:00~11/12 08:00, 평가일 11/11).

| 영역 | 설비 유형(선택) | 근거 |
|---|---|---|
| ① 입고 | 수동 하역 / 지게차 / 자동 하역 컨베이어 | 가정 |
| ② 입고 처리·소분 | 수동 소분대 / 반자동 / 로봇 소분 셀 | 가정 |
| ③ 보관 | 큐브형 로봇(현행) / 셔틀 AS/RS / AMR G2P | 큐브형 = 정밀 엔진 이동시간 분포, 나머지 가정 |
| ④ 포장 | 로봇팔+폴리배거(현행) / 자동 박싱기 / 수작업 포장대 (+자동화 불가 주문 수작업 라인) | 로봇팔 = PoC·R7·R8, 나머지 가정 |
| ⑤ 출고 처리·팔레트 | 수동 분류 / 슬라이딩 슈 소터 / 분류 로봇 + 케이지 이송(작업자/AGV) | 가정 |
| ⑥ 출고 | 수동 상차 도크 / AGV 상차 도크, 출차 = 웨이브 마감 + 60분 | 가정 |

- 주문(접수 시각·상품 수·bag·자동화 여부)은 실데이터. 가정값은 `kafc/fc/catalog.py`와 화면에서 수정.
- 보정 검증: `python -m kafc.fc.calibrate` → `out/fc/calibration.csv` (정밀 엔진 S1 대비 11/11 정시율 ±1%p, 피크 UPH ±1%, 보정 계수 1.05).
- 고장·잼·소모품·야간 정지는 빠른 모델에 없음 → 정밀 모드(F2·F3) 사용.
- 지표: 포장 정시율(bag ≤ 웨이브 마감 — 답안 정의와 동일), 출고 정시율(예정 출차 트럭에 상차, 확장 지표).
- 병목: 영역별 시간대 평균 대기(미시작 작업 포함). 자동 해소 = ‘모든 설비 +1 병렬 시험 → 지연 최대 감소 채택’ 반복(`kafc/fc/improve.py`).
- CAPEX: R11 범위(보관·포장, 한도 470억)와 센터 전체(가정 포함)를 따로 표시.
- 3D 뷰는 Three.js를 jsDelivr CDN에서 불러온다(인터넷 필요). 로봇·케이지 위치는 상태별 대수로 배치한 표시용이다.
