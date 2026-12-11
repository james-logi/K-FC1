"""시뮬레이션 구성(SimConfig)·시나리오 파라미터·CAPEX (부록 A R4~R9, R11 / 기준정보 04·05·06)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pandas as pd

from ..config import OUT_DIR, PACKAGING_TYPES

# ---- 06_운영파라미터 (시간 단위 s)
EXTRACT_S = 3.5        # 빈 반출
STORE_S = 3.5          # 빈 반입
DOCK_S = 3.0
UNDOCK_S = 2.0
N_PORTS = 2
SCAN_S = 0.5           # 새 빈 첫 상품
RETURN_S = 1.0         # 파지 실패 후 복귀
TRANSFER_S = 1.4
PUT_S = 0.8            # bag 투입
MAX_TRIES = 3
BAG_CYCLE_S = 4.5
BATTERY_FULL_S = 3600.0
BATTERY_LOW_S = 600.0
CHARGE_RATIO = 12.0    # 충전 1 s당 가동 12 s
EXCEPTION_MANUAL_S = 180.0
DAY_SHIFT = (8, 20)    # 주간 08~20, 그 외 야간

# ---- S2 (A.8·A.9)
ROLL_CAPACITY = {"S": 2500, "M": 1800, "L": 1200}
SPLICE_SWITCH_S = 30.0
JAM_AUTO_S = 40.0
ARM_AUTO_S = 90.0
ROBOT_AUTO_S = 120.0
PAD_LIFE_TRIES = 30000
# 인력 작업: 종류 → (우선순위, 소요 s, 설명). 우선순위 숫자가 작을수록 먼저.
STAFF_JOBS = {
    "arm_tech":  (1, 720.0, "로봇팔 고장(TECH)"),
    "pad":       (1, 300.0, "흡착 패드 교체"),
    "jam_tech":  (1, 240.0, "잼(TECH)"),
    "roll":      (1, 360.0, "롤 교체"),
    "robot_tech": (2, 900.0, "로봇 고장(TECH)"),
    "reload":    (2, 300.0, "스플라이서 롤 재장전"),
    "exception": (3, 180.0, "예외 주문 수작업 완결"),
    # 선제 교체(정책): 정지 해소 작업 다음, 로봇 TECH보다 앞
    "roll_pre":  (1.5, 360.0, "롤 선제 교체"),
    "pad_pre":   (1.5, 300.0, "패드 선제 교체"),
}

# 벤더 주장(S0): 성공확률 0.99, 비전 1.0 s, 파지 시간(포장형태별)
VENDOR_GRASP_S = {"BOX": 1.5, "BOTTLE": 1.8, "TUBE": 1.7, "POUCH": 2.1,
                  "SOFT_PB": 2.0, "BLISTER": 2.3, "IRREG": 2.4}
VENDOR_P = 0.99
VENDOR_VISION_S = 1.0

GRIPPER_PKGS = ("POUCH", "SOFT_PB", "BLISTER", "IRREG")

# ---- 05_비용단가 (억 원)
COST = {
    "rack_per_loc": 13.0 / 10000,   # 13.0만원/로케이션
    "n_locations": 110_000,
    "robot": 0.85,
    "robot_rent_month": 0.025,
    "workstation": 4.2,
    "arm_cell": 2.6,
    "gripper": 0.45,
    "bagger": 1.5,
    "splicer": 0.38,
    "charger": 0.2,
    "sw_rate": 0.12,
    "maint_rate": 0.05,
    "staff_day": 1.5,
    "staff_night": 2.0,
    "bag_won": {"S": 95, "M": 130, "L": 180},
    "manual_won_per_order": 820,
    "phase1_limit": 470.0,
}


@dataclass
class ArmParams:
    """포장형태별 1회 시도 성공확률·비전·파지 시간."""
    p: dict
    vision: dict
    grasp: dict

    @classmethod
    def vendor(cls) -> "ArmParams":
        return cls({k: VENDOR_P for k in PACKAGING_TYPES},
                   {k: VENDOR_VISION_S for k in PACKAGING_TYPES}, dict(VENDOR_GRASP_S))

    @classmethod
    def from_poc(cls, path: Path = OUT_DIR / "poc_estimates.csv") -> "ArmParams":
        e = pd.read_csv(path, encoding="utf-8-sig").set_index("packaging_type")
        return cls(e["p_success"].to_dict(), e["vision_mean_s"].to_dict(), e["grasp_mean_s"].to_dict())

    def with_gripper(self, extra_grasp_s: float = 0.3, all_pkgs: bool = True) -> "ArmParams":
        """그리퍼 업그레이드: 4개 포장형태 실패확률 50% 감소, 파지 +0.3 s.
        +0.3 s를 어느 포장형태에 적용할지는 문제지가 명시하지 않아 기본은 전 포장형태(보수적)."""
        p = {k: (1 - (1 - v) * 0.5) if k in GRIPPER_PKGS else v for k, v in self.p.items()}
        g = {k: v + extra_grasp_s if (all_pkgs or k in GRIPPER_PKGS) else v for k, v in self.grasp.items()}
        return ArmParams(p, dict(self.vision), g)


B0_STATIONS = {"P02": "S", "P04": "M", "P06": "S", "P08": "L", "P10": "S",
               "P12": "M", "P14": "S", "P16": "L", "P18": "S", "P20": "M"}
B0_CHARGERS = ["C01", "C03", "C04", "C06", "C09", "C11", "C13", "C14",
               "C17", "C19", "C20", "C22", "C24", "C27", "C28", "C30"]


@dataclass
class SimConfig:
    name: str = "B0"
    scenario: str = "S0"                     # S0 | S1 | S2 | G35
    stations: dict = field(default_factory=lambda: dict(B0_STATIONS))   # 슬롯 → bag 크기
    n_robots: int = 180                      # 구매 로봇 (CAPEX)
    rented_robots: int = 0                   # 피크 임차 로봇 (시뮬레이션에는 포함, CAPEX 제외·OPEX 임차료)
    rent_months: int = 1                     # 연간 임차 개월 수(최소 1)
    chargers: list = field(default_factory=lambda: list(B0_CHARGERS))
    wip: int = 6
    staff_day: int = 2
    staff_night: int = 0
    splicer: bool = False
    gripper: bool = False
    seed: int = 20261111
    g35: bool = False
    record_log: bool = True                  # 애니메이션용 작업·상태 로그 저장
    # 운영 정책(④단계 이후). 비어 있으면 표준 규칙.
    #   preempt_hours: [19]      선제 교체 점검 시각(매일, 시)
    #   preempt_roll_frac: 0.5   롤 잔량 비율이 이보다 작으면 선제 교체
    #   preempt_pad_frac: 0.5    패드 사용 비율이 이보다 크면 선제 교체
    #   smaller_wip: 4           작은 bag 주문은 스테이션 WIP가 이 값 미만일 때만 투입(큰 bag 자리 예약)
    #   p_fail_mult: 1.5         [what-if] 파지 1회 실패확률 배수
    #   roll_cap_mult: 0.8       [what-if] 롤당 bag 수 배수
    policy: dict = field(default_factory=dict)

    @property
    def events_on(self) -> bool:
        """S2·G35: 고장·잼 이벤트, 롤·패드 한도, 인력 제약 적용."""
        return self.scenario in ("S2", "G35")

    def arm_params(self) -> ArmParams:
        a = ArmParams.vendor() if self.scenario == "S0" else ArmParams.from_poc()
        return a.with_gripper() if self.gripper else a

    def to_json(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def from_json(cls, path: Path) -> "SimConfig":
        return cls(**json.loads(Path(path).read_text(encoding="utf-8")))


def opex(cfg: SimConfig, weekly_bags: dict | None = None, annual_weeks: float = 52.0,
         bag_week_factor: float = 1.0) -> dict:
    """R11 연간 OPEX (억 원).

    유지보수 = 랙 제외 장비 하드웨어 CAPEX × 5% (SW·통합 12%는 '장비'가 아니라고 보고 제외 — 가정)
    인력 = 주간 포지션 × 1.5 + 야간 포지션 × 2.0
    bag = 시뮬레이션 주간 bag 사용량 × bag_week_factor × 52주 × 단가
          (bag_week_factor: 피크가 낀 측정 주를 평시 주로 환산하는 계수. 1.0이면 측정 주 그대로)
    임차 = 임차 로봇 × 0.025 × 개월
    """
    c = COST
    cx = capex(cfg)
    equip_hw = cx["hw_total"] - cx["rack_bins"]
    maint = equip_hw * c["maint_rate"]
    staff = cfg.staff_day * c["staff_day"] + cfg.staff_night * c["staff_night"]
    bags = 0.0
    if weekly_bags:
        bags = sum(n * c["bag_won"][b] for b, n in weekly_bags.items()) * bag_week_factor * annual_weeks / 1e8
    rent = cfg.rented_robots * c["robot_rent_month"] * max(cfg.rent_months, 1) if cfg.rented_robots else 0.0
    total = maint + staff + bags + rent
    return {"maintenance": round(maint, 2), "staff": round(staff, 2), "bags": round(bags, 2),
            "robot_rent": round(rent, 2), "opex": round(total, 1)}


def capex(cfg: SimConfig) -> dict:
    """R11 CAPEX (억 원). B0 = 428.1."""
    c = COST
    n_st = len(cfg.stations)
    hw = {
        "rack_bins": c["rack_per_loc"] * c["n_locations"],
        "robots": c["robot"] * cfg.n_robots,
        "stations": (c["workstation"] + c["arm_cell"] + c["bagger"]) * n_st,
        "chargers": c["charger"] * len(cfg.chargers),
        "options": (c["splicer"] * n_st if cfg.splicer else 0) + (c["gripper"] * n_st if cfg.gripper else 0),
    }
    hw_total = sum(hw.values())
    total = hw_total * (1 + c["sw_rate"])
    return {**{k: round(v, 2) for k, v in hw.items()}, "hw_total": round(hw_total, 2),
            "sw_integration": round(hw_total * c["sw_rate"], 2), "capex": round(total, 1),
            "within_phase1_limit": total <= c["phase1_limit"]}
