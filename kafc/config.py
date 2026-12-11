"""경로·표준 상수·정제 정책.

표준 상수는 문제지 부록 A / 기준정보 06_운영파라미터·08_bag규격과 같은 값이다.
정제 정책(CleanPolicy)은 참여자 판단 영역이므로 값을 바꿔 민감도를 볼 수 있게 분리했다.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "K-AFC_데이터패키지"
OUT_DIR = ROOT / "out" / "clean"

# 시뮬레이션 시각 0 (KST)
T0 = "2026-11-09 00:00:00"

# ---- R1 웨이브: (이름, 접수 시작 시, 접수 종료 시, 마감 = 접수일 0시 기준 경과 시간[h])
WAVES = [
    ("W1", 0, 9, 11.5),
    ("W2", 9, 15, 17.5),
    ("W3", 15, 21, 24.0),
    ("W4", 21, 24, 27.5),  # 익일 03:30 (도착보장 마감편)
]

# ---- R2 자동화 적합성
ITEM_MAX_WEIGHT_G = 3000
ITEM_MAX_D1_MM = 450
ORDER_MAX_WEIGHT_G = 5000
# bag: (이름, max d1, max d2, Σ(d3×qty), 롤당 bag 수)  — 작은 것부터
BAGS = [
    ("S", 340, 260, 70, 2500),
    ("M", 440, 340, 110, 1800),
    ("L", 540, 420, 170, 1200),
]

# ---- R3 레이아웃·이동
FLOOR_V, FLOOR_A = 4.0, 2.0
LIFT_V, LIFT_A = 2.0, 1.0
TURN_S = 1.5
MOUNT_S = 1.0

PACKAGING_TYPES = ["BOX", "BOTTLE", "TUBE", "POUCH", "SOFT_PB", "BLISTER", "IRREG"]
PACKAGING_ALIASES = {
    "박스": "BOX", "병": "BOTTLE", "튜브": "TUBE", "파우치": "POUCH",
    "의류폴리백": "SOFT_PB", "SOFT-PB": "SOFT_PB", "블리스터": "BLISTER", "비정형": "IRREG",
}

# 판정 불가 사유 (우선순위 순: 한 주문에 여러 사유가 있으면 앞의 것으로 집계)
NA_REASONS = [
    "SKU미등록",
    "마스터결측",
    "가용빈없음",
    "파손주의",
    "상품중량>3kg",
    "최장변>450mm",
    "상품 L bag 초과",
    "주문중량>5kg",
    "bag 초과(적층)",
]


@dataclass
class CleanPolicy:
    """정제 규칙. 보고서에 그대로 옮길 수 있도록 한 곳에 모았다."""

    # SKU 마스터
    sku_keep: str = "latest"              # 중복 sku_id → updated_at 최신 행 유지
    cm_max_dim_mm: float = 60.0           # 최장변 < 60 → cm 입력으로 보고 ×10
    kg_max_weight: float = 5.0            # 0 < 무게 < 5 → kg 입력으로 보고 ×1000
    fragile_blank_as: str = "Y"           # 파손주의 공란 → 보수적으로 Y(자동화 불가)
    # 주문
    zero_qty: str = "drop_line"           # qty ≤ 0 라인: drop_line | drop_order
    require_usable_bin: bool = True       # 가용 빈이 없는 SKU를 포함한 주문 → NA(가용빈없음)
    # 빈
    dup_location_keep: str = "first"      # 같은 로케이션 두 빈 → bin_id 작은 쪽 유지
    # PoC
    poc_exclude_windows: list = field(default_factory=lambda: [
        ("2026-10-14", "00:00", "14:00"),  # 천창 조명 간섭 → 14:00 재보정 전 구간 제외
    ])
    poc_recover_blank_result: bool = True  # 결과 공란: transfer_s 있으면 SUCCESS, fail_mode 있으면 FAIL
    poc_time_min_s: float = 0.05          # 파지 시간 0 → 기록 오류(시간 통계에서만 제외)
    poc_time_max_s: float = 10.0          # 파지 시간 > 10 s → 기록 오류(시간 통계에서만 제외)

    def as_dict(self) -> dict:
        return asdict(self)
