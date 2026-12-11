"""센터 전체(6개 공정 영역) 설비 카탈로그.

근거 구분
  [데이터] 데이터 패키지·정밀 엔진 결과에서 온 값 (보관·포장의 현행 유형)
  [가정]   데이터가 없어 둔 가정값 — 화면에서 수정 가능, 보고서에 '가정'으로 명시

모든 영역은 '설비 유형 × 대수 × 근무조별 인원'으로 설정한다.

상세 운영 시나리오(기본, flow="tote")
  ① 입고   트럭 → 팔레트 AMR이 하역해 디팔레타이저 앞 투입 위치에 내려놓음
  ② 소분   디팔레타이징 로봇이 케이스를 1개씩 컨베이어에 → 피스피킹 로봇이 케이스 윗면 제거 후
           보관 로봇(AGV) 위 블루 토트에 상품 투입 → 토트가 차면 AGV가 랙으로 적치. 빈 케이스는 배출 라인
  ③ 보관   큐브형 랙 + 보관 로봇(블루 토트 운반)
  ④ 포장   주문을 bag 크기(S/M/L)가 맞는 포장 셀에 배정 → AGV가 블루 토트를 셀로 →
           피스피킹 로봇이 상품을 오토배거(폴리백)에 직접 투입 → 주문의 상품이 다 담기면 실링·송장 부착
           → 폴리백이 출고 컨베이어로 (무인 — 레드 토트·작업자 포장대 없음, 2026-12-11 변경)
  ⑤ 출고 처리  출고 컨베이어 → 권역별 로봇 팔레타이징(폴리백) → 랩핑
  ⑥ 출고   팔레트 AMR이 차량에 상차 → 출차
legacy=True 유형은 경진대회 기준 흐름(로봇팔 + 폴리배거 → 소터 → 롤케이지)으로, 정밀 엔진 보정(calibrate.py)에 쓴다.
  servers(시각) = min(대수, floor(해당 근무조 인원 / 대당 필요 인원))   (무인 설비는 인원 무관)
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

ZONES = ["inbound", "decant", "storage", "packing", "sortation", "shipping"]
ZONE_NAMES = {
    "inbound": "① 입고", "decant": "② 입고 처리·소분", "storage": "③ 보관",
    "packing": "④ 포장", "sortation": "⑤ 출고 처리·팔레트", "shipping": "⑥ 출고",
}
ZONE_UNIT = {  # 처리 단위
    "inbound": "팔레트", "decant": "케이스", "storage": "토트 작업", "packing": "주문",
    "sortation": "폴리백", "shipping": "팔레트",
}

# --------------------------------------------------------------------------- 설비 유형
# rate: 대당 시간당 처리량(처리 단위) — storage·packing은 별도 시간 모델
# staff: 대당 필요 인원 (0 = 무인) / capex: 대당 억원 / src: 근거
TYPES: dict[str, dict[str, dict]] = {
    "inbound": {
        "amr": {"name": "팔레트 AMR 하역 (차량→디팔 투입)", "rate": 24, "staff": 0, "capex": 1.2, "src": "가정"},
        "forklift": {"name": "지게차 하역 (차량→디팔 투입)", "rate": 20, "staff": 1, "capex": 0.6, "src": "가정"},
        "manual": {"name": "수동 하역 (파렛트잭)", "rate": 12, "staff": 2, "capex": 0.3, "src": "가정", "legacy": True},
        "auto": {"name": "자동 하역 컨베이어", "rate": 30, "staff": 0.5, "capex": 2.5, "src": "가정", "legacy": True},
    },
    "decant": {
        # decap_s: 케이스 윗면 제거(+스캔) / unit_s: 상품 1개 피스피킹·토트 투입 (대수 = 소분 셀 수)
        "robot_cell": {"name": "피스피킹 로봇 소분 셀 (디캡+피킹)", "decap_s": 10.0, "unit_s": 4.0, "staff": 0,
                       "capex": 3.2, "src": "가정"},
        "worker_cell": {"name": "작업자 소분 셀 (커터+피킹)", "decap_s": 15.0, "unit_s": 4.5, "staff": 1,
                        "capex": 0.3, "src": "가정"},
        "manual": {"name": "수동 소분대", "rate": 90, "staff": 1, "capex": 0.2, "src": "가정", "legacy": True},
        "semi": {"name": "반자동 소분 (스캔·컨베이어)", "rate": 150, "staff": 1, "capex": 1.2, "src": "가정", "legacy": True},
        "robot": {"name": "로봇 소분 셀", "rate": 220, "staff": 0, "capex": 3.0, "src": "가정", "legacy": True},
    },
    "storage": {
        # fetch_mult/return_mult: 정밀 엔진(큐브형) 이동시간 분포 대비 배수 / battery: 충전 필요 여부
        "cube": {"name": "큐브형 랙 + 보관 로봇(AGV, 블루 토트)", "fetch_mult": 1.0, "return_mult": 1.0,
                 "battery": True, "staff": 0, "capex": 0.85, "src": "데이터(정밀 엔진 이동시간 분포)"},
        "shuttle": {"name": "셔틀 AS/RS (통로별 셔틀+리프트)", "fetch_mult": 0.8, "return_mult": 0.8,
                    "battery": False, "staff": 0, "capex": 1.6, "src": "가정"},
        "amr": {"name": "AMR 선반 이동 (G2P)", "fetch_mult": 1.8, "return_mult": 1.8,
                "battery": True, "staff": 0, "capex": 0.35, "src": "가정"},
    },
    "packing": {
        # pick_bag: 피스피킹 로봇 + 오토배거(폴리백) 무인 포장 셀 — 데이터 패키지 장비사양(CMES 셀 + PAC Rollbag)
        "pick_bag": {"name": "피스피킹 로봇 + 오토배거 (폴리백 무인 포장)", "model": "arm", "bag": True, "staff": 0,
                     "capex": 8.3, "src": "데이터(장비사양·PoC 파지 성공률·시간, 규칙 R7·R8)"},
        # pick_robot: 이전 상세 시나리오(블루 → 레드 토트 → 작업자 포장대 박스 포장) / 포장대는 CenterCfg.pack_*
        "pick_robot": {"name": "피스피킹 로봇 (블루→레드 토트 합포장)", "model": "arm", "staff": 0, "capex": 6.5,
                       "src": "데이터(PoC 파지 성공률·시간)", "legacy": True},
        "pick_worker": {"name": "작업자 피킹 (블루→레드 토트 합포장)", "model": "fixed", "unit_s": 7.0, "order_s": 0.0,
                        "staff": 1, "capex": 0.3, "src": "가정", "legacy": True},
        "arm": {"name": "로봇팔 + 폴리배거 (경진대회 기준)", "model": "arm", "bag": True, "staff": 0, "capex": 8.3,
                "src": "데이터(PoC 파지 성공률·시간, 규칙 R7·R8)", "legacy": True},
        "auto_box": {"name": "자동 박싱기 + 작업자 피킹", "model": "fixed", "bag": True, "unit_s": 8.0, "order_s": 6.0,
                     "staff": 1, "capex": 3.5, "src": "가정", "legacy": True},
        "manual": {"name": "수작업 포장대", "model": "fixed", "bag": True, "unit_s": 12.0, "order_s": 25.0,
                   "staff": 1, "capex": 0.3, "src": "가정", "legacy": True},
    },
    "sortation": {
        # box_s: 폴리백 1개 적재(S 기준, M ×1.2, L ×1.5) / 대수 = 팔레타이징 셀 수(권역을 나눠 담당)
        # tote_s: 만재 출고 토트 1개를 팔레트에 적층 / chute_s: 소터 본선에서 셀 분기 슈트로 폴리백 1개 투하
        "tote_pal": {"name": "폴리백 소터 → 권역 출고 토트 → 토트 팔레타이징 로봇", "tote_s": 10.0, "chute_s": 1.5,
                     "staff": 0, "capex": 2.6, "src": "가정(쿠팡식: 폴리백은 권역 토트에 담아 토트 단위로 적재)"},
        "pal_robot": {"name": "로봇 팔레타이저 (폴리백 직접 적재, 이전 흐름)", "legacy": True, "box_s": 5.0, "staff": 0, "capex": 2.6, "src": "가정"},
        "pal_worker": {"name": "작업자 팔레타이징", "box_s": 11.0, "staff": 1, "capex": 0.1, "src": "가정"},
        "manual": {"name": "수동 분류 (작업자)", "rate": 400, "staff": 1, "capex": 0.05, "src": "가정", "legacy": True},
        "slide": {"name": "슬라이딩 슈 소터", "rate": 3000, "staff": 1, "capex": 6.0, "src": "가정", "legacy": True},
        "robot": {"name": "분류 로봇 (소형 AMR)", "rate": 120, "staff": 0, "capex": 0.3, "src": "가정", "legacy": True},
    },
    "shipping": {
        "amr": {"name": "팔레트 AMR 상차", "rate": 36, "staff": 0, "capex": 1.2, "src": "가정"},
        "forklift": {"name": "지게차 상차", "rate": 30, "staff": 1, "capex": 0.6, "src": "가정"},
        "manual": {"name": "수동 상차 도크", "rate": 40, "staff": 1, "capex": 0.3, "src": "가정", "legacy": True},
        "agv": {"name": "AGV 견인 상차 도크", "rate": 60, "staff": 0, "capex": 1.5, "src": "가정", "legacy": True},
    },
}

# 영역별 보조 자원(케이지 이송 / 팔레트 랩핑) 유형
CAGE_MOVERS = {
    "wrapper": {"name": "자동 랩핑기 (팔레트)", "move_s": 45, "staff": 0, "capex": 0.8, "src": "가정"},
    "manual": {"name": "작업자 (파렛트잭)", "move_s": 90, "staff": 1, "capex": 0.02, "src": "가정", "legacy": True},
    "agv": {"name": "케이지 이송 AGV", "move_s": 70, "staff": 0, "capex": 0.6, "src": "가정", "legacy": True},
}


@dataclass
class ZoneCfg:
    type: str
    units: int
    staff_day: float = 0
    staff_night: float = 0


@dataclass
class CenterCfg:
    name: str = "center"
    zones: dict = field(default_factory=dict)       # zone → ZoneCfg(dict)
    # ---- 보관·포장 세부 (데이터 영역)
    chargers: int = 16
    wip: int = 10
    station_bags: str = "SSSSMMMLLL"             # 자동 포장 스테이션별 bag 크기 (units 길이와 동기화)
    gripper: bool = True
    p_fail_mult: float = 1.0
    calib_mult: float = 1.05                     # 포장 상품당 시간 보정 계수(정밀 엔진 대비, calibrate.py)
    putaway_priority: str = "low"               # low = 출고 작업 우선
    # ---- 자동화 불가 주문 수작업 라인 [가정]
    na_line: bool = True
    na_stations: int = 40
    na_staff_day: int = 40
    na_staff_night: int = 20
    na_order_s: float = 40.0
    na_unit_s: float = 15.0
    # ---- 포장대: 레드 토트 검수·박스 포장 (작업자) [가정]
    pack_desks: int = 40
    pack_staff_day: int = 40
    pack_staff_night: int = 30
    pack_order_s: float = 30.0                   # 주문당(검수 스캔·박스 접기·테이핑·라벨)
    pack_unit_s: float = 4.0                     # 상품당(검수·투입)
    red_totes: int = 300                         # 순환 레드 토트 수 (= 동시에 피킹 중인 주문 상한)
    tote_transit_s: float = 90.0                 # 피킹 라인 → 포장대 컨베이어 이동
    box_conveyor_s: float = 120.0                # 포장대 → 팔레타이저 출고 컨베이어 이동
    depal_lines: int = 2                         # 디팔레타이징 로봇(라인) 수
    depal_case_s: float = 9.0                    # 케이스 1개 디팔레타이징
    in_docks: int = 4
    out_docks: int = 6
    pallets_per_truck: int = 6                   # 소형 트럭(공급사별 다빈도 입고) — 06~18시 약 20대/일, 36분 간격
    # ---- 출고 처리 [가정]
    routes: int = 12                             # 배송 권역 수(팔레트·케이지 분리 단위)
    cage_capacity: int = 48                      # 팔레트(케이지)당 박스·bag 수 (S 환산; M=1.5, L=2.5)
    tote_capacity: float = 10.0                  # [tote_pal] 출고 토트 1개당 폴리백 (S 환산) — 600×400×320 토트 [가정]
    totes_per_pallet: int = 20                   # [tote_pal] 팔레트 1개당 토트 (1200×1000: 층당 4 × 5단) [가정]
    cage_mover: str = "wrapper"
    cage_movers: int = 2
    cage_movers_staff_night: int = 0
    pal_peak: int = 0                            # 피크 시간대 증설 모듈 수(팔레타이징 셀마다 2번째 로봇 + 투입 컨베이어 + 스테이션)
    pal_peak_hours: tuple = (9, 23)              # 피크 모듈 가동 시간대 [시작, 끝) 시 — 출고 처리 물량이 몰리는 시간
    # ---- 출고 [가정]
    depart_offset_min: float = 60.0              # 출차 = 웨이브 마감 + offset
    dock_open_min: float = 480.0                 # 출차 전 상차 시작 가능 시점 — 8h(출차 간격 최대)면 랩핑 직후 상시 상차
    # ---- 입고 [가정]
    inbound_factor: float = 1.0                  # 일 입고 상품 수 = 주간 일평균 출고 상품 × factor
    inbound_hours: tuple = (6, 18)
    units_per_case: int = 12
    cases_per_pallet: int = 40
    units_per_bin: int = 36                      # 소분 시 빈 1개에 채우는 상품 수
    # ---- 시뮬레이션 창
    start: str = "11/10 12:00"
    end: str = "11/12 08:00"
    report_day: str = "11/11"
    seed: int = 20261111

    def zone(self, z: str) -> ZoneCfg:
        v = self.zones[z]
        return v if isinstance(v, ZoneCfg) else ZoneCfg(**v)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["zones"] = {k: (asdict(v) if isinstance(v, ZoneCfg) else dict(v)) for k, v in self.zones.items()}
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "CenterCfg":
        d = copy.deepcopy(d)
        d["zones"] = {k: ZoneCfg(**v) for k, v in d["zones"].items()}
        if "inbound_hours" in d:
            d["inbound_hours"] = tuple(d["inbound_hours"])
        if "pal_peak_hours" in d:
            d["pal_peak_hours"] = tuple(d["pal_peak_hours"])
        return cls(**d)


def default_center() -> CenterCfg:
    """상세 운영 시나리오 — 설비 가동률 80% 기준 산정(improve.size_to_util, 2026-12-10).

    평가일(11/11) 시간대별 평균 가동률의 최댓값이 모든 설비에서 80% 이하가 되도록 늘린 구성.
    가동률 100%는 대기열이 끝없이 길어지는 지점이므로 20% 여유를 둔다.
    2026-12-11: 포장을 무인 폴리백 셀(피스피킹 로봇 + 오토배거)로 변경 — 레드 토트·작업자 포장대 제거.
    셀 14대(bag S6/M4/L4)·셀당 WIP 5에서 피크 가동률 로봇팔 ≤ 80.6%·보관 로봇 69%·팔레타이저 78% (시드 4회 정시율 100%).
    자동화 불가 주문(11/11 주문의 21%)만 예외 처리 수작업 라인 16대(주 16/야 12명)에서 폴리백 포장 — 주문당 20 s + 상품당 8 s
    [가정, 박스 대신 폴리백 봉함]. 70대 → 16대: 마감(웨이브) 여유 안에서 줄을 세워 처리하므로 피크 시간 포화(100%)여도 정시율 100%
    (14대 이하부터 지연, 12대 93.9%).
    출고 처리(쿠팡식): 폴리백은 팔레트에 직접 쌓지 않는다 — 소터 본선 → 셀별 분기 슈트 → 권역 출고 토트(S 환산 10개)
    → 만재·마감 시 팔레타이징 로봇이 토트를 팔레트에 적층(층당 4 × 5단 = 20토트). 토트 단위라 로봇 작업이 1/6로 줄고
    규격 파지라 단순해져 로봇 25대(13 + 피크 12) → 4대(로봇 1대가 권역 팔레트 6개, 권역 24), 피크 가동률 60~66%
    (시드 4회 정시율 100%). 팔레트 수가 줄어 상차 AMR 25 → 3(47%), 랩핑기 4 → 2(34%).
    """
    return CenterCfg(
        name="상세 시나리오 — 가동률 80% 설비 (AMR·디팔·피스피킹+오토배거 폴리백·권역 토트 팔레타이징)",
        zones={
            "inbound": ZoneCfg("amr", 3),
            "decant": ZoneCfg("robot_cell", 20),
            "storage": ZoneCfg("cube", 201),
            "packing": ZoneCfg("pick_bag", 14),
            "sortation": ZoneCfg("tote_pal", 4),
            "shipping": ZoneCfg("amr", 3),
        },
        station_bags="SMLSMLSMLSSMLS", wip=5, routes=24, pal_peak=0, pal_peak_hours=(9, 23), depal_lines=3, cage_movers=2,
        pack_desks=0, pack_staff_day=0, pack_staff_night=0, na_stations=16, na_staff_day=16, na_staff_night=12,
        na_order_s=20.0, na_unit_s=8.0,
    )


def legacy_center() -> CenterCfg:
    """경진대회 기준 흐름: ⑤ 최종안(로봇팔 + 폴리배거) + 소터·롤케이지 (정밀 엔진 보정용)."""
    return CenterCfg(
        name="최종안 + 기본 주변설비 (기준 흐름)", cage_capacity=60, cage_mover="agv", cage_movers=6, routes=12,
        zones={
            "inbound": ZoneCfg("forklift", 3, 3, 0),
            "decant": ZoneCfg("manual", 8, 8, 0),
            "storage": ZoneCfg("cube", 180),
            "packing": ZoneCfg("arm", 10),
            "sortation": ZoneCfg("slide", 2, 2, 2),
            "shipping": ZoneCfg("manual", 6, 6, 4),
        },
        station_bags="SSSSMMMLLL",
    )


def capex_center(cfg: CenterCfg) -> dict:
    """영역별 CAPEX(억원). 보관에는 랙(143억)·충전기, 포장에는 옵션, SW·통합 12%를 별도 합산."""
    out = {}
    r11 = 0.0     # 경진대회 R11 범위(랙·보관 로봇·충전기·스테이션·로봇팔·폴리배거·옵션)
    for z in ZONES:
        zc = cfg.zone(z)
        t = TYPES[z][zc.type]
        c = t["capex"] * zc.units
        if z == "storage":
            c += 143.0 + (0.2 * cfg.chargers if t.get("battery") else 0)
        if z == "packing" and zc.type in ("arm", "pick_bag"):
            c += zc.units * (0.45 * cfg.gripper + 0.38)  # 그리퍼·스플라이서 옵션
        if z in ("storage", "packing"):
            r11 += c
        if z == "packing" and cfg.na_line:
            c += cfg.na_stations * 0.3
        if z == "packing" and not t.get("bag"):
            c += cfg.pack_desks * 0.15 + cfg.red_totes * 0.001 + 4.0      # 포장대·레드 토트·토트 순환 컨베이어
        if z == "decant" and "decap_s" in t:
            c += cfg.depal_lines * 3.5 + 2.0                                  # 디팔레타이저·케이스/빈 케이스 컨베이어
        if z == "sortation" and "box_s" in t:
            c += 3.0                                                          # 출고 컨베이어
            c += min(cfg.pal_peak, zc.units) * (t["capex"] + 0.4)              # 피크 모듈: 로봇 + 투입 컨베이어·스테이션
        if z == "sortation" and "tote_s" in t:
            c += 6.0 + cfg.routes * 0.08                                      # 폴리백 소터 본선 + 권역 분기 슈트·토트 스테이션
        if z == "sortation":
            c += CAGE_MOVERS[cfg.cage_mover]["capex"] * cfg.cage_movers
        out[z] = round(c, 1)
    hw = sum(out.values())
    out["sw_integration"] = round(hw * 0.12, 1)
    out["total"] = round(hw * 1.12, 1)
    out["r11_scope"] = round(r11 * 1.12, 1)
    return out


def staff_cost(cfg: CenterCfg) -> float:
    """연간 인건비(억원): 주간 1포지션 1.5억, 야간 2.0억 (R11 단가를 현장 인력에도 적용 — 가정)."""
    d = n = 0.0
    for z in ZONES:
        zc = cfg.zone(z)
        d += zc.staff_day
        n += zc.staff_night
    if cfg.na_line:
        d += cfg.na_staff_day
        n += cfg.na_staff_night
    if not TYPES["packing"][cfg.zone("packing").type].get("bag"):
        d += cfg.pack_staff_day
        n += cfg.pack_staff_night
    if CAGE_MOVERS[cfg.cage_mover]["staff"]:
        d += cfg.cage_movers
        n += cfg.cage_movers_staff_night
    return round(d * 1.5 + n * 2.0, 1)
