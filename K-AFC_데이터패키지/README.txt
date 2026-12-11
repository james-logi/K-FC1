데이터 패키지
과제: 24시간 무인 풀필먼트센터, 투자해도 되는가 (카이버 K-AFC 1호, 가상 시나리오)

[구성]
  orders_2026W46.csv        주문 로그 11/9~11/15 (1행 = 주문 라인)
  sku_master.csv            SKU 마스터
  bins_inventory.csv        빈(토트)별 보관 SKU·재고·위치
  locations.csv             랙 로케이션 110,000개 좌표
  poc_grip_trials.csv       로봇팔 PoC 파지 시험 (1행 = 시도 1회)
  poc_test_log.csv          PoC 일자별 시험 메모
  event_robot_faults.csv    로봇 고장 이벤트표 (S2 이상)
  event_arm_faults.csv      로봇팔 고장 이벤트표 (S2 이상)
  event_bagger_jams.csv     폴리배거 잼 이벤트표 (S2 이상)
  growth_G35_replicas.csv   2028년 물량 +35% 시나리오용 주문 복제표
  check_travel_time.csv     이동시간 검증 샘플 (정답 포함)
  check_bag_fit.csv         bag 판정 검증 샘플 (정답 포함)
  N-AFC_기준정보.xlsx        장비 사양, 슬롯, 기준안 B0, 비용, 표준 파라미터, 웨이브, bag 규격, 시나리오
  ref_*.csv                 기준정보 엑셀 각 시트의 CSV 사본

[공통]
  - 문자 인코딩 UTF-8 (기준정보 사본과 원천 CSV 일부는 BOM 포함 UTF-8)
  - 시각은 KST, 시뮬레이션 시각 0 = 2026-11-09 00:00:00
  - 원천 데이터는 현업 시스템에서 받은 그대로이며 결함이 있을 수 있음
  - 모든 수치는 교육용 가상·가공 데이터. 네이버 및 장비 제조사의 실제 계획·성능과 무관

규칙과 제출 방법은 문제지(docx)를 따른다.
