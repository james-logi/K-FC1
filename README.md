# K-AFC 1호 투자판단 시뮬레이션 — 웹 배포본

24시간 무인 풀필먼트센터 투자판단 시뮬레이션 웹(Streamlit).
홈 · 3D 시뮬레이션·스카다 · F1 데이터 · F2·F3 설정·실행 · F4 애니메이션 · F5 KPI · F6 비교 · F7 보고서 · 투자 판단 기준.

- 교육용 가상·가공 데이터. 실제 기업·장비 제조사의 계획·성능과 무관.
- 이 폴더는 원본 프로젝트의 `deploy_sync.py`가 자동 생성 — 직접 수정 금지(원본 수정 후 재동기화).

## 실행 (로컬)

```
pip install -r requirements.txt
streamlit run webapp/app.py
```

## 배포 (Streamlit Community Cloud)

1. 이 폴더를 GitHub 저장소로 업로드 (비공개 저장소 권장 — 대회 데이터 포함)
2. share.streamlit.io → Create app → 저장소 선택
   - Branch: `main` · Main file path: `webapp/app.py`
   - Advanced settings → Python 3.12 이상
3. 생성된 `https://<이름>.streamlit.app` 링크 공유 (앱 공개 범위는 Streamlit 설정에서 지정)

## 구성

| 폴더 | 내용 |
|---|---|
| `webapp/` | 웹 화면 · 3D(three.js) |
| `kafc/` | 정제 · 이산사건 시뮬레이션 엔진 · 판단 로직 |
| `alternatives/` | 대안 배치 정의 · 리스크 정의 |
| `K-AFC_데이터패키지/` | 원천 데이터 |
| `out/clean` | 정제 결과 (F1 · F2 실행 입력) |
| `out/runs` | 실행 결과 104건 (KPI · 시간대별 · 정지 · 인력, 애니메이션 로그 7건) |
| `out/compare` · `out/report` | 대안 비교표 · 리스크 · 투자 권고 보고서 |
| `out/fc` | 3D 상세 시나리오 입력 캐시 |

제외: 실행별 주문 단위 결과 `orders_result.csv` (웹 미사용, 4.4GB)

## 참고

- 무료 클라우드는 메모리가 작아 F2 1주 시뮬레이션 실행이 로컬보다 느림. 결과 화면(F5~F7 · 투자 판단 · 3D 재생)은 저장된 결과로 즉시 표시.
- 클라우드에서 새로 실행한 결과는 앱 재시작 시 사라짐.
